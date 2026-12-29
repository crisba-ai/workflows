#!/usr/bin/env python3
"""Construye la imagen de un proyecto lista para publicar, y la deja en Docker para probarla.

De un commit, tal cual
    Se construye de la carpeta, como en el PR, y Buildx comprueba que es la del commit: con un
    archivo cambiado o de mas, no vale. BuildKit sabe bajar el commit el mismo, pero entonces no
    mira el .dockerignore, y en la imagen entraria lo que el proyecto quiso dejar fuera.

Con que va
    Con su SBOM (que lleva dentro) y su provenance (de que commit sale y como se hizo). Van en
    el mismo indice que la imagen, y aqui se comprueba que estan y que son los suyos.

La que se prueba es la que se publica
    Se exporta a una carpeta en formato OCI, y de ahi se carga en Docker. Construirla otra vez
    daria otra imagen: dos construcciones del mismo commit no salen iguales byte a byte.

Uso, en la raiz del repo::

    empaquetar.py --repo DUENO/REPO --commit SHA --constructor URL CARPETA_DE_SALIDA EN_DOCKER

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERRAMIENTA = Path(__file__).resolve().parents[2] / "herramientas/herramienta.sh"
REGISTRO = "ghcr.io"
SBOM = "https://spdx.dev/Document"
PROVENANCE = "https://slsa.dev/provenance/v1"
RE_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")


class ImagenError(Exception):
    """La imagen no es lo que tiene que ser."""


@dataclass(frozen=True)
class Pedido:
    """La imagen que hay que construir."""

    repo: str  # dueno/repo
    commit: str  # entero
    carpeta: str  # la del Dockerfile; la raiz es "."
    etapa: str  # la del Dockerfile; vacia, la ultima
    nombre: str  # con el que se va a publicar
    constructor: str  # la URL de quien la construye, para la provenance


@dataclass(frozen=True)
class Imagen:
    """La imagen de una arquitectura, en una carpeta OCI y con sus certificados."""

    carpeta: Path
    digest: str  # el del indice, que lo abarca todo
    plataforma: str  # linux/arm64
    manifiesto: dict[str, Any]
    manifiestos: frozenset[str]  # los digests de lo que hay en el indice
    certificados: dict[str, Any]  # por su tipo: SBOM y PROVENANCE


# ---------------------------------------------------------------- construirla


def en_el_registro(repo: str, nombre: str, registro: str = REGISTRO) -> str:
    """Como se llama en el registro la imagen de un repo.

    Args:
        repo: el repo, como ``dueno/repo``.
        nombre: el de la imagen, si el repo publica mas de una; si no, vacio.
        registro: el registro.

    Returns:
        Su nombre, sin etiqueta. En minusculas: un repo de GitHub puede llevar mayusculas, y
        una imagen no.
    """
    return "/".join(filter(None, (registro, repo.lower(), nombre)))


def construir(pedido: Pedido, salida: Path) -> None:
    """Construye la imagen de un commit, con un BuildKit de version fija y de usar y tirar.

    Args:
        pedido: que imagen.
        salida: la carpeta donde queda, que no existe todavia.
    """
    crear = ["docker", "buildx", "create", "--driver", "docker-container"]
    crear += ["--driver-opt", f"image={imagen_de('buildkit')}"]
    # Por su cuenta, Buildx copia en la provenance el evento entero de GitHub: tambien el correo
    # de quien hizo el push, que viajaria con cada copia de la imagen.
    crear += ["--driver-opt", "provenance-add-gha=false"]
    builder = _contesta(crear)

    linea = ["docker", "buildx", "build", "--builder", builder, "--target", pedido.etapa]
    linea.append(f"--provenance=mode=max,version=v1,builder-id={pedido.constructor}")
    linea.append(f"--sbom=generator={imagen_de('syft')}")
    # Sin nombre, BuildKit escribe los certificados sin decir de que imagen son.
    linea.append(f"--output=type=oci,dest={salida},tar=false,name={pedido.nombre}:{pedido.commit}")
    linea.append(pedido.carpeta)
    # Si la carpeta no es el commit tal cual, apunta que sale de "<commit>-dirty".
    try:
        subprocess.run(linea, check=True, env={**os.environ, "BUILDX_GIT_CHECK_DIRTY": "true"})
    finally:
        subprocess.run(["docker", "buildx", "rm", builder], check=False)


def imagen_de(herramienta: str) -> str:
    """La imagen de una herramienta, con la version y el digest que fija este repo."""
    return _contesta(["bash", str(HERRAMIENTA), "--cual", herramienta])


def _contesta(linea: list[str]) -> str:
    return subprocess.run(linea, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


# ---------------------------------------------------------------- leerla


def leer(carpeta: Path, digest: str | None = None) -> Imagen:
    """Lee una imagen de una carpeta OCI. Todo lo que se lee se compara con su digest.

    Args:
        carpeta: la carpeta.
        digest: el que tiene que ser, si se sabe.

    Returns:
        La imagen.

    Raises:
        ImagenError: si no es esa, si no esta entera o si le falta un certificado.
    """
    [entrada] = json.loads((carpeta / "index.json").read_bytes())["manifests"]
    if digest is not None and entrada["digest"] != digest:
        msg = f"no es la imagen que se construyo: es {entrada['digest']}, y tenia que ser {digest}"
        raise ImagenError(msg)
    indice = _json(carpeta, entrada["digest"]).get("manifests", [])
    suyos = {_de_quien(m): m["digest"] for m in indice if _de_quien(m)}
    imagenes = [m for m in indice if not _de_quien(m)]
    if len(imagenes) != 1 or set(suyos) != {imagenes[0]["digest"]}:
        msg = "la imagen tiene que ser de una arquitectura, y llevar sus certificados"
        raise ImagenError(msg)
    [imagen] = imagenes
    return Imagen(
        carpeta=carpeta,
        digest=entrada["digest"],
        plataforma=f"{imagen['platform']['os']}/{imagen['platform']['architecture']}",
        manifiesto=_json(carpeta, imagen["digest"]),
        manifiestos=frozenset(m["digest"] for m in indice),
        certificados=_certificados(carpeta, suyos[imagen["digest"]], imagen["digest"]),
    )


def _de_quien(manifiesto: dict[str, Any]) -> str:
    """El digest de la imagen de la que habla un certificado; vacio, si no es un certificado."""
    return str(manifiesto.get("annotations", {}).get("vnd.docker.reference.digest", ""))


def _certificados(carpeta: Path, digest: str, de: str) -> dict[str, Any]:
    certificados = {}
    for capa in _json(carpeta, digest)["layers"]:
        certificado = _json(carpeta, capa["digest"])
        sujetos = {f"sha256:{s['digest'].get('sha256')}" for s in certificado["subject"]}
        if sujetos == {de}:
            certificados[certificado["predicateType"]] = certificado["predicate"]
    if faltan := {SBOM, PROVENANCE} - set(certificados):
        msg = f"a la imagen le falta {' y '.join(sorted(faltan))}"
        raise ImagenError(msg)
    return certificados


def _json(carpeta: Path, digest: str) -> dict[str, Any]:
    partes = RE_DIGEST.fullmatch(digest)
    contenido = (carpeta / "blobs/sha256" / partes[1]).read_bytes() if partes else b""
    if not partes or hashlib.sha256(contenido).hexdigest() != partes[1]:
        msg = f"la imagen no esta entera: {digest} no es lo que dice su digest"
        raise ImagenError(msg)
    datos: dict[str, Any] = json.loads(contenido)
    return datos


def comprobar(imagen: Imagen, repo: str, commit: str) -> int:
    """Comprueba que los certificados dicen lo que tienen que decir.

    Args:
        imagen: la imagen.
        repo: el repo del que tiene que salir.
        commit: el commit.

    Returns:
        Cuantos paquetes hay en su SBOM.

    Raises:
        ImagenError: si sale de otro sitio, o si el SBOM esta vacio.
    """
    como = imagen.certificados[PROVENANCE]["runDetails"]["metadata"]["buildkit_metadata"]
    # Si Buildx no encuentra el repo de git, no apunta nada.
    de = como.get("vcs", {})
    origen = f"{de.get('source', '?').removesuffix('.git')} en {de.get('revision', '?')}"
    debido = f"https://github.com/{repo} en {commit}"
    if origen != debido:
        msg = f"su provenance dice que sale de {origen}, y tenia que ser de {debido}"
        raise ImagenError(msg)
    # La propia imagen cuenta como un paquete mas, pero sin identificador: esa no vale.
    contados = imagen.certificados[SBOM]["packages"]
    paquetes = sum(bool(paquete.get("externalRefs")) for paquete in contados)
    if not paquetes:
        msg = "su SBOM esta vacio"
        raise ImagenError(msg)
    return paquetes


# ---------------------------------------------------------------- y probarla


def cargar(imagen: Imagen, nombre: str) -> None:
    """Deja la imagen en Docker: las mismas piezas, en el envoltorio que entiende.

    Docker compara cada capa con la configuracion de la imagen, asi que no puede ser otra.

    Args:
        imagen: la imagen.
        nombre: como se va a llamar.
    """
    piezas = [imagen.manifiesto["config"], *imagen.manifiesto["layers"]]
    rutas = [f"blobs/{pieza['digest'].replace(':', '/')}" for pieza in piezas]
    ficha = [{"Config": rutas[0], "RepoTags": [nombre], "Layers": rutas[1:]}]
    texto = json.dumps(ficha).encode()
    with tempfile.TemporaryDirectory() as temporal:
        archivo = Path(temporal, "imagen.tar")
        with tarfile.open(archivo, "w") as tar:
            cabecera = tarfile.TarInfo("manifest.json")
            cabecera.size = len(texto)
            tar.addfile(cabecera, io.BytesIO(texto))
            for ruta in dict.fromkeys(rutas):
                tar.add(imagen.carpeta / ruta, ruta)
        subprocess.run(["docker", "load", "--input", str(archivo)], check=True)


# ---------------------------------------------------------------- todo junto


def apuntar(**salidas: str) -> None:
    """Deja las salidas del paso, para los que vienen despues."""
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as archivo:
        archivo.writelines(f"{nombre}={valor}\n" for nombre, valor in salidas.items())


def main(argv: list[str]) -> int:
    """Construye la imagen, comprueba sus certificados y la carga.

    Args:
        argv: los argumentos.

    Returns:
        0 si esta lista para publicar.
    """
    parser = argparse.ArgumentParser(description="La imagen de un commit, lista para publicar.")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--constructor", required=True, help="quien la construye: una URL")
    parser.add_argument("--carpeta", default=".", help="la del Dockerfile")
    parser.add_argument("--etapa", default="", help="la del Dockerfile; vacia, la ultima")
    parser.add_argument("--nombre", default="", help="si el repo publica mas de una")
    parser.add_argument("salida", type=Path, help="la carpeta donde queda, que no existe todavia")
    parser.add_argument("en_docker", help="el nombre con el que se queda en Docker")
    args = parser.parse_args(argv)
    pedido = Pedido(
        repo=args.repo,
        commit=args.commit,
        carpeta=args.carpeta,
        etapa=args.etapa,
        nombre=en_el_registro(args.repo, args.nombre),
        constructor=args.constructor,
    )
    try:
        construir(pedido, args.salida)
        imagen = leer(args.salida)
        paquetes = comprobar(imagen, pedido.repo, pedido.commit)
        cargar(imagen, args.en_docker)
    except ImagenError as error:
        print(f"::error title=Empaquetar::{error}")
        return 1
    except subprocess.CalledProcessError as error:
        return int(error.returncode)  # lo que ha pasado ya lo ha dicho docker
    print(f"\n{imagen.plataforma}: {imagen.digest} (paquetes en su SBOM: {paquetes})")
    apuntar(carpeta=str(imagen.carpeta), digest=imagen.digest)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
