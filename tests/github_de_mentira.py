"""Un gh de mentira, con las etiquetas y las releases de un repo en una carpeta.

Para las pruebas de release.py. Contesta como la API de GitHub, tambien en lo que no se
espera: al crear una release, la etiqueta que ya existe se queda donde estaba. Lo que se le
pide queda en ``ordenes.jsonl``; con FALLA, falla la orden que lleve ese texto, con el error
CODIGO. PEREZOSO es cuantas veces no ensena todavia una etiqueta recien puesta.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

CASA = Path(os.environ["GITHUB_DE_MENTIRA"])
REPO = "repos/duena/proyecto"


def leer(nombre: str) -> dict[str, Any]:
    """Lo guardado con ese nombre."""
    archivo = CASA / f"{nombre}.json"
    datos: dict[str, Any] = json.loads(archivo.read_text("utf-8")) if archivo.is_file() else {}
    return datos


def guardar(nombre: str, datos: dict[str, Any]) -> None:
    """Guarda algo."""
    (CASA / f"{nombre}.json").write_text(json.dumps(datos), "utf-8")


def etiqueta(cual: str) -> dict[str, Any] | None:
    """``git/ref/tags/X``: adonde apunta una etiqueta."""
    puestas, pendientes = leer("etiquetas"), leer("pendientes")
    if pendientes.get(cual, 0) > 0:
        guardar("pendientes", pendientes | {cual: pendientes[cual] - 1})
        return None
    return {"ref": f"refs/tags/{cual}", "object": puestas[cual]} if cual in puestas else None


def crear(pedida: dict[str, Any]) -> dict[str, Any]:
    """``POST releases``: la release y, si no estaba, su etiqueta."""
    cual, etiquetas = pedida["tag_name"], leer("etiquetas")
    if cual not in etiquetas:
        guardar(
            "etiquetas", etiquetas | {cual: {"type": "commit", "sha": pedida["target_commitish"]}}
        )
        guardar("pendientes", {cual: int(os.environ.get("PEREZOSO", "0"))})
    hecha = pedida | {
        "html_url": f"https://github.com/duena/proyecto/releases/tag/{cual}",
        "immutable": os.environ.get("INMUTABLES", "si") == "si",
    }
    guardar("releases", leer("releases") | {cual: hecha})
    return hecha


def gh(argv: list[str]) -> dict[str, Any] | None:
    """Lo que contesta GitHub, o nada si dice que no existe."""
    match argv:
        case ["api", ruta] if ruta.startswith(f"{REPO}/git/ref/tags/"):
            return etiqueta(ruta.rpartition("/")[2])
        case ["api", ruta] if ruta.startswith(f"{REPO}/git/tags/"):
            return dict(leer("anotadas")[ruta.rpartition("/")[2]])
        case ["api", ruta] if ruta.startswith(f"{REPO}/releases/tags/"):
            return leer("releases").get(ruta.rpartition("/")[2])
        case ["api", ruta, "--method", "POST", "--input", "-"] if ruta == f"{REPO}/releases":
            return crear(json.load(sys.stdin))
    print(f"gh de mentira: no se que es {argv}", file=sys.stderr)
    sys.exit(2)


def main(argv: list[str]) -> int:
    """Hace lo que se le pide."""
    with (CASA / "ordenes.jsonl").open("a", encoding="utf-8") as apuntes:
        apuntes.write(json.dumps(argv) + "\n")
    if (falla := os.environ.get("FALLA")) and falla in " ".join(argv):
        print(f"gh: Algo ha ido mal (HTTP {os.environ.get('CODIGO', '500')})", file=sys.stderr)
        return 1
    if (contesta := gh(argv)) is None:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        return 1
    print(json.dumps(contesta))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
