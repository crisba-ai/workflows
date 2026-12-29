"""Un docker de mentira para las pruebas de imagen.py, con un osv-scanner dentro.

Una imagen es el ``imagen.json`` de la carpeta de la que se construye: que paquetes lleva y
que archivos. osv-scanner contesta con lo que diga ``vulnerables.json``. Todo lo que se le
pide queda apuntado en ``ordenes.jsonl``, con lo que veia el contenedor.
"""

import io
import json
import os
import sys
import tarfile
from pathlib import Path
from typing import Any

CASA = Path(os.environ["DOCKER_DE_MENTIRA"])


def guardada(imagen: str) -> Path:
    """Donde se guarda una imagen construida."""
    return CASA / f"{imagen.replace(':', '_')}.json"


def tar(archivos: dict[str, bytes]) -> bytes:
    """Un tar con esos archivos."""
    salida = io.BytesIO()
    with tarfile.open(fileobj=salida, mode="w") as destino:
        for nombre, contenido in archivos.items():
            ficha = tarfile.TarInfo(nombre)
            ficha.size = len(contenido)
            destino.addfile(ficha, io.BytesIO(contenido))
    return salida.getvalue()


def construir(imagen: str, carpeta: Path) -> int:
    """``docker build``: falla si la carpeta no tiene imagen."""
    origen = carpeta / "imagen.json"
    if not origen.is_file():
        print(f"ERROR: no hay {origen}", file=sys.stderr)
        return 1
    guardada(imagen).write_bytes(origen.read_bytes())
    return 0


def guardar(imagen: str, destino: Path) -> int:
    """``docker save``: un tar con sus capas, que solo puede leer quien lo pide."""
    datos = json.loads(guardada(imagen).read_text(encoding="utf-8"))
    capas = [{"de-mentira.json": json.dumps(datos).encode()}]
    capas += [{n: c.encode() for n, c in capa.items()} for capa in datos.get("capas", [])]
    nombres = [f"blobs/sha256/{n}" for n in range(len(capas))]
    archivos = {"manifest.json": json.dumps([{"Layers": nombres}]).encode()}
    archivos |= {nombre: tar(capa) for nombre, capa in zip(nombres, capas, strict=True)}
    destino.write_bytes(tar(archivos))
    destino.chmod(0o600)
    return 0


def paquete(sistema: str, nombre: str, version: str) -> dict[str, Any]:
    """Un paquete, como lo escribe osv-scanner."""
    return {"package": {"ecosystem": sistema, "name": nombre, "version": version}}


def mirar_imagen(archivo: Path) -> int:
    """``osv-scanner scan image``: que lleva dentro."""
    if not archivo.stat().st_mode & 0o004:
        print(f"open {archivo.name}: permission denied", file=sys.stderr)
        return 127
    with tarfile.open(archivo) as imagen:
        capa = imagen.extractfile("blobs/sha256/0")
        assert capa is not None
        with tarfile.open(fileobj=capa) as dentro:
            ficha = dentro.extractfile("de-mentira.json")
            assert ficha is not None
            datos = json.load(ficha)
    if datos.get("rara"):
        print("no se entiende", file=sys.stderr)
        return 127
    resultados = [
        {"source": {"path": "/x", "type": tipo}, "packages": [paquete(*p)]}
        for tipo in ("os", "artifact")
        for p in datos.get(tipo, [])
    ]
    print(json.dumps({"results": resultados}))
    return 0


def preguntar(carpeta: Path, lista: str) -> int:
    """``osv-scanner scan source``: las vulnerabilidades de una lista de paquetes."""
    conocidas = json.loads((CASA / "vulnerables.json").read_text(encoding="utf-8"))
    informe = json.loads((carpeta / lista).read_text(encoding="utf-8"))
    for visto in informe["results"][0]["packages"]:
        datos = visto["package"]
        suyas = conocidas.get(f"{datos['name']} {datos['version']}", [])
        visto["groups"] = [
            {"ids": [v["id"]], "aliases": None, "max_severity": v.get("gravedad", "")}
            for v in suyas
        ]
        visto["vulnerabilities"] = [
            {
                "id": v["id"],
                "affected": [
                    {
                        "package": {"name": datos["name"], "ecosystem": datos["ecosystem"]},
                        "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": f}]}],
                    }
                    for f in v.get("arreglos", [])
                ],
            }
            for v in suyas
        ]
    informe["results"][0]["source"] = {"path": f"/repo/{lista}", "type": "lockfile"}
    print(json.dumps(informe))
    return int(any(visto["groups"] for visto in informe["results"][0]["packages"]))


def correr(argv: list[str]) -> int:
    """``docker run``: osv-scanner, que solo ve una carpeta."""
    [carpeta] = [Path(a.removesuffix(":/repo:ro")) for a in argv if a.endswith(":/repo:ro")]
    apuntar(
        argumentos=argv,
        con_red="none" not in argv,
        ve={a.name: "" if a.suffix == ".tar" else a.read_text("utf-8") for a in carpeta.iterdir()},
    )
    if "image" in argv:
        return mirar_imagen(carpeta / argv[-1]) if "--archive" in argv else 127
    return preguntar(carpeta, argv[-1].removeprefix("--lockfile=osv-scanner:"))


def apuntar(**orden: object) -> None:
    """Deja escrito lo que se le ha pedido."""
    with (CASA / "ordenes.jsonl").open("a", encoding="utf-8") as apuntes:
        apuntes.write(json.dumps(orden) + "\n")


def main(argv: list[str]) -> int:
    """Hace lo que se le pide."""
    match argv:
        case ["run", *_]:
            return correr(argv)
        case ["build", "--target", _, "--tag", imagen, carpeta]:
            apuntar(argumentos=argv)
            return construir(imagen, Path(carpeta))
        case ["save", salida, imagen]:
            return guardar(imagen, Path(salida.removeprefix("--output=")))
    print(f"docker de mentira: no se que es {argv}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
