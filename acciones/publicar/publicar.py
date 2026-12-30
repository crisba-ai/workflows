#!/usr/bin/env python3
"""Sube a GHCR la imagen de un commit: las dos arquitecturas, bajo un mismo digest.

Solo sube
    La imagen la construyo y la probo otro job (empaquetar.py): aqui no se corre nada del
    proyecto. Por eso este es el unico sitio con permiso de escritura.

Sabe que es la misma
    La imagen llega en un artefacto, y su digest por otro camino: las salidas de aquel job. Si
    no cuadran, no se sube.

Una imagen por commit
    La etiqueta es el commit, y no se mueve: si ya tiene su imagen, no se sube otra. Asi la que
    este desplegada no pierde nunca su etiqueta, y la limpieza (limpiar.py) no se la lleva.

Uso, con ``GH_TOKEN``::

    publicar.py --repo DUENO/REPO --commit SHA [--nombre NOMBRE] CARPETA@DIGEST...

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import argparse
import datetime as dt
import hashlib
import itertools
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "empaquetar"))

from empaquetar import REGISTRO, Imagen, ImagenError, apuntar, comprobar, en_el_registro, leer

PLATAFORMAS = ["linux/amd64", "linux/arm64"]
POR_PAGINA = 100


class NoExisteError(ImagenError):
    """GitHub contesta que eso no existe. Tambien lo dice de lo que no deja ver o tocar."""


@dataclass(frozen=True)
class Version:
    """Lo que GHCR llama una version: una imagen, o una pieza de una imagen."""

    id: int
    digest: str
    fecha: dt.datetime
    etiquetas: frozenset[str]


def entrar(registro: str) -> None:
    """Entra en el registro con el token del job, que no sale en la orden.

    Args:
        registro: como ``ghcr.io``.
    """
    subprocess.run(
        ["docker", "login", registro, "--username", os.environ["GITHUB_ACTOR"], "--password-stdin"],
        input=os.environ["GH_TOKEN"],
        text=True,
        check=True,
    )


# ---------------------------------------------------------------- lo que hay publicado


def api(ruta: str, *mas: str) -> Any:  # noqa: ANN401 -- lo que conteste GitHub
    """Pregunta a la API de GitHub.

    Args:
        ruta: la ruta, sin el servidor.
        *mas: otros argumentos de ``gh api``.

    Returns:
        Lo que contesta. Al borrar, nada.

    Raises:
        NoExisteError: si contesta que no existe. Lo que eso signifique lo decide quien pregunta.
        ImagenError: si falla por otra cosa.
    """
    linea = ["gh", "api", ruta, *mas]
    hecho = subprocess.run(linea, capture_output=True, text=True, check=False)
    if hecho.returncode == 0:
        return json.loads(hecho.stdout or "null")
    msg = f"GitHub no contesta a {ruta}: {hecho.stderr.strip()}"
    if "(HTTP 404)" in hecho.stderr:
        raise NoExisteError(msg)
    raise ImagenError(msg)


def ruta_de(imagen: str) -> str:
    """Donde estan las versiones de una imagen en la API.

    Args:
        imagen: como ``ghcr.io/dueno/repo/nombre``.

    Returns:
        La ruta. Vale tambien si el dueno es una organizacion.
    """
    _, dueno, nombre = imagen.split("/", 2)
    return f"users/{dueno}/packages/container/{quote(nombre, safe='')}/versions"


def versiones(imagen: str) -> list[Version]:
    """Todo lo que hay publicado de una imagen.

    Args:
        imagen: como ``ghcr.io/dueno/repo``.

    Returns:
        Las versiones. Ninguna, si todavia no se ha publicado nunca.
    """
    todas: list[Version] = []
    for pagina in itertools.count(1):
        try:
            lote = api(f"{ruta_de(imagen)}?per_page={POR_PAGINA}&page={pagina}")
        except NoExisteError:
            break
        todas += [
            Version(
                id=v["id"],
                digest=v["name"],
                fecha=dt.datetime.fromisoformat(v["created_at"]),
                etiquetas=frozenset(v["metadata"]["container"]["tags"]),
            )
            for v in lote
        ]
        if len(lote) < POR_PAGINA:
            break
    return todas


def piezas(imagen: str, digest: str) -> set[str]:
    """De que esta hecha una imagen publicada: cada arquitectura y cada certificado.

    Args:
        imagen: como ``ghcr.io/dueno/repo``.
        digest: el suyo.

    Returns:
        Los digests de sus piezas.

    Raises:
        ImagenError: si lo que contesta el registro no es eso.
    """
    linea = ["docker", "buildx", "imagetools", "inspect", "--raw", f"{imagen}@{digest}"]
    crudo = subprocess.run(linea, check=True, stdout=subprocess.PIPE).stdout
    if f"sha256:{hashlib.sha256(crudo).hexdigest()}" != digest:
        msg = f"el registro contesta otra cosa cuando se le pide {digest}"
        raise ImagenError(msg)
    return {manifiesto["digest"] for manifiesto in json.loads(crudo).get("manifests", [])}


# ---------------------------------------------------------------- subirla


def subir(destino: str, repo: str, commit: str, imagenes: list[Imagen]) -> str:
    """Sube las dos arquitecturas, y las junta en un indice con la etiqueta del commit.

    Args:
        destino: como ``ghcr.io/dueno/repo``.
        repo: el repo del que salen.
        commit: el commit.
        imagenes: una por arquitectura.

    Returns:
        El digest de todo junto: el que se despliega.

    Raises:
        ImagenError: si en el registro no queda lo que se ha subido.
    """
    with tempfile.TemporaryDirectory() as temporal:
        ficha = Path(temporal, "ficha.json")
        linea = ["docker", "buildx", "imagetools", "create", f"--metadata-file={ficha}"]
        linea.append(f"--tag={destino}:{commit}")
        anotar = "--annotation=index:org.opencontainers.image"
        linea.append(f"{anotar}.source=https://github.com/{repo}")
        linea.append(f"{anotar}.revision={commit}")
        linea += [f"oci-layout://{imagen.carpeta}@{imagen.digest}" for imagen in imagenes]
        subprocess.run(linea, check=True)
        digest = str(json.loads(ficha.read_bytes())["containerimage.descriptor"]["digest"])
    if piezas(destino, digest) != {pieza for imagen in imagenes for pieza in imagen.manifiestos}:
        msg = f"en el registro no esta todo lo que se ha subido: {destino}@{digest}"
        raise ImagenError(msg)
    return digest


def publicar(destino: str, repo: str, commit: str, donde: list[str]) -> str:
    """Publica la imagen de un commit, si no lo estaba ya.

    Args:
        destino: como ``ghcr.io/dueno/repo``.
        repo: el repo del que sale.
        commit: el commit.
        donde: la carpeta y el digest de cada arquitectura, como ``carpeta@digest``.

    Returns:
        Su digest.

    Raises:
        ImagenError: si lo que hay en las carpetas no es lo que se construyo.
    """
    for version in versiones(destino):
        if commit in version.etiquetas:
            print(f"El commit {commit[:7]} ya tenia su imagen: no se sube otra.")
            return version.digest
    imagenes = []
    for carpeta, _, digest in (sitio.rpartition("@") for sitio in donde):
        imagen = leer(Path(carpeta), digest)
        paquetes = comprobar(imagen, repo, commit)
        print(f"{imagen.plataforma}: {imagen.digest} (paquetes en su SBOM: {paquetes})")
        imagenes.append(imagen)
    if sorted(imagen.plataforma for imagen in imagenes) != PLATAFORMAS:
        msg = f"hacen falta {' y '.join(PLATAFORMAS)}, una de cada"
        raise ImagenError(msg)
    return subir(destino, repo, commit, imagenes)


# ---------------------------------------------------------------- todo junto


def main(argv: list[str]) -> int:
    """Publica la imagen y dice con que digest se despliega.

    Args:
        argv: los argumentos.

    Returns:
        0 si esta publicada.
    """
    parser = argparse.ArgumentParser(description="Publica la imagen de un commit.")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--nombre", default="", help="si el repo publica mas de una")
    parser.add_argument("--registro", default=REGISTRO)
    parser.add_argument("donde", nargs="+", metavar="CARPETA@DIGEST")
    args = parser.parse_args(argv)
    destino = en_el_registro(args.repo, args.nombre, args.registro)
    try:
        entrar(args.registro)
        digest = publicar(destino, args.repo, args.commit, args.donde)
    except ImagenError as error:
        print(f"::error title=Publicar::{error}")
        return 1
    except subprocess.CalledProcessError as error:
        return int(error.returncode)  # lo que ha pasado ya lo ha dicho docker
    print(f"\nPublicada: {destino}@{digest}")
    apuntar(nombre=destino, imagen=f"{destino}@{digest}")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as resumen:
        resumen.write(f"### Imagen publicada\n\n```text\n{destino}@{digest}\n```\n\n")
        resumen.write(f"Del commit `{args.commit}`, para {' y '.join(PLATAFORMAS)}.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
