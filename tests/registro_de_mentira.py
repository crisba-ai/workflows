"""Un docker y un gh de mentira, con un registro de imagenes en una carpeta.

Para las pruebas de empaquetar.py, publicar.py y limpiar.py. Se llama ``registro_de_mentira.py
docker ...`` o ``... gh ...``. El registro guarda cada manifiesto por su digest, como uno de
verdad, y cada uno es una version para GitHub. Lo que se le pide queda en ``ordenes.jsonl``;
con FALLA, falla la orden que lleve ese texto, con el error CODIGO.
"""

import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

CASA = Path(os.environ["REGISTRO_DE_MENTIRA"])
RE_VERSIONES = re.compile(
    r"users/([^/]+)/packages/container/([^/]+)/versions(?:/(\d+)|\?per_page=(\d+)&page=(\d+))"
)


def versiones() -> dict[str, list[dict[str, Any]]]:
    """Las de cada imagen, como las da la API de GitHub."""
    archivo = CASA / "versiones.json"
    datos: dict[str, list[dict[str, Any]]] = (
        json.loads(archivo.read_text("utf-8")) if archivo.is_file() else {}
    )
    return datos


def guardar(imagen: str, contenido: bytes, *etiquetas: str) -> str:
    """Un manifiesto mas en el registro."""
    digest = f"sha256:{hashlib.sha256(contenido).hexdigest()}"
    (CASA / digest).write_bytes(contenido)
    todas = versiones()
    suyas = todas.setdefault(imagen, [])
    if digest not in {version["name"] for version in suyas}:
        suyas.append(
            {
                "id": sum(map(len, todas.values())) + 1,
                "name": digest,
                "created_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "metadata": {"container": {"tags": list(etiquetas)}},
            }
        )
        (CASA / "versiones.json").write_text(json.dumps(todas), "utf-8")
    return digest


def opciones(argv: list[str], nombre: str) -> list[str]:
    """Los valores de una opcion que se escribe ``--nombre=valor``."""
    return [a.removeprefix(f"--{nombre}=") for a in argv if a.startswith(f"--{nombre}=")]


def crear(argv: list[str]) -> int:
    """``docker buildx imagetools create``: un indice con lo que hay en varias carpetas."""
    [etiqueta], [ficha] = opciones(argv, "tag"), opciones(argv, "metadata-file")
    imagen, _, commit = etiqueta.rpartition(":")
    juntos = []
    for sitio in (a.removeprefix("oci-layout://") for a in argv if a.startswith("oci-layout://")):
        carpeta, _, digest = sitio.partition("@sha256:")
        blobs = Path(carpeta, "blobs/sha256")
        for manifiesto in json.loads((blobs / digest).read_bytes())["manifests"]:
            juntos.append(manifiesto)
            guardar(imagen, (blobs / manifiesto["digest"].removeprefix("sha256:")).read_bytes())
    notas = [a.removeprefix("index:").split("=", 1) for a in opciones(argv, "annotation")]
    indice = {"schemaVersion": 2, "manifests": juntos, "annotations": dict(notas)}
    digest = guardar(imagen, json.dumps(indice).encode(), commit)
    Path(ficha).write_text(json.dumps({"containerimage.descriptor": {"digest": digest}}), "utf-8")
    return 0


def cargar(archivo: Path) -> int:
    """``docker load``: como el de verdad, compara cada capa con la configuracion."""
    with tarfile.open(archivo) as tar:
        dentro = {m.name: tar.extractfile(m) for m in tar.getmembers()}
        piezas = {nombre: abierta.read() for nombre, abierta in dentro.items() if abierta}
    [ficha] = json.loads(piezas["manifest.json"])
    capas = [
        f"sha256:{hashlib.sha256(gzip.decompress(piezas[c])).hexdigest()}" for c in ficha["Layers"]
    ]
    if json.loads(piezas[ficha["Config"]])["rootfs"]["diff_ids"] != capas:
        print("invalid diffID for layer", file=sys.stderr)
        return 1
    print(f"Loaded image: {ficha['RepoTags'][0]}")
    return 0


def ver(cual: str) -> int:
    """``docker buildx imagetools inspect --raw``: un manifiesto, tal cual."""
    imagen, _, digest = cual.partition("@")
    if digest not in {version["name"] for version in versiones().get(imagen, [])}:
        print(f"ERROR: {cual}: not found", file=sys.stderr)
        return 1
    sys.stdout.buffer.write((CASA / digest).read_bytes())
    return 0


def docker(argv: list[str]) -> int:
    """Lo que se le pide a docker."""
    codigo = 0
    match argv:
        case ["login", *_]:
            codigo = int(sys.stdin.read() != os.environ["GH_TOKEN"])
        case ["buildx", "create", *_]:
            print("un_buildkit")
        case ["buildx", "rm", "un_buildkit"]:
            pass
        case ["buildx", "build", *_]:
            [salida] = opciones(argv, "output")
            destino = dict(par.split("=", 1) for par in salida.split(","))["dest"]
            shutil.copytree(CASA / "construida", destino)
        case ["buildx", "imagetools", "create", *_]:
            codigo = crear(argv)
        case ["buildx", "imagetools", "inspect", "--raw", cual]:
            codigo = ver(cual)
        case ["load", "--input", archivo]:
            codigo = cargar(Path(archivo))
        case _:
            print(f"docker de mentira: no se que es {argv}", file=sys.stderr)
            codigo = 2
    return codigo


def gh(argv: list[str]) -> int:
    """``gh api``, solo para las versiones de una imagen."""
    partes = RE_VERSIONES.fullmatch(argv[1])
    assert partes is not None, argv
    dueno, nombre, cual, por_pagina, pagina = partes.groups()
    imagen, todas = f"ghcr.io/{dueno}/{unquote(nombre)}", versiones()
    if imagen not in todas:
        print("gh: Package not found. (HTTP 404)", file=sys.stderr)
        return 1
    if not cual:
        desde = int(por_pagina) * (int(pagina) - 1)
        print(json.dumps(todas[imagen][desde : desde + int(por_pagina)]))
        return 0
    borra = argv[2:] == ["--method", "DELETE"]
    assert borra or not argv[2:], argv
    una = next((version for version in todas[imagen] if version["id"] == int(cual)), None)
    if una is None or (borra and "deleted_at" in una):
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        return 1
    if borra:
        todas[imagen].remove(una)
        (CASA / "versiones.json").write_text(json.dumps(todas), "utf-8")
    else:
        print(json.dumps(una))
    return 0


def main(programa: str, argv: list[str]) -> int:
    """Hace lo que se le pide."""
    limpia = [f"[{n}={os.environ[n]}]" for n in ("BUILDX_GIT_CHECK_DIRTY",) if n in os.environ]
    with (CASA / "ordenes.jsonl").open("a", encoding="utf-8") as apuntes:
        apuntes.write(json.dumps([programa, *argv, *limpia]) + "\n")
    if (falla := os.environ.get("FALLA")) and falla in " ".join([programa, *argv]):
        codigo = os.environ.get("CODIGO", "500")
        print(f"{programa}: algo ha ido mal (HTTP {codigo})", file=sys.stderr)
        return 1
    return {"docker": docker, "gh": gh}[programa](argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
