#!/usr/bin/env python3
"""La puerta local: lo mismo que comprueba la CI, en el mismo orden.

Uso::

    uv run scripts/check.py            # todo, como la CI
    uv run scripts/check.py --rapido   # sin pre-commit

La CI (``.github/workflows/python.yml``) corre exactamente este script, en x64 y
en arm64: si pasa aqui, pasa alli. Se para en el primer paso que falla y dice cual
fue. Lo que necesita Docker (``pytest -m contenedores``) lo corre solo la CI.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Lo que pre-commit no repite aqui: ruff ya corrio en su paso, y gitleaks (que en
# pre-commit solo mira lo preparado para el commit) lo corre la CI sobre todo el
# historial.
YA_CUBIERTOS = "ruff-format,ruff-check,gitleaks"


@dataclass(frozen=True)
class Paso:
    """Un paso de la puerta: que comprueba y con que orden."""

    nombre: str
    orden: list[str]
    entorno: dict[str, str] = field(default_factory=dict)


def pasos(*, rapido: bool) -> list[Paso]:
    """Los pasos de la puerta, en orden.

    Args:
        rapido: sin pre-commit.

    Returns:
        La lista de pasos.
    """
    lista = [
        Paso("uv.lock al dia con pyproject.toml", [os.environ.get("UV", "uv"), "lock", "--check"]),
        Paso("formato (ruff format)", ["ruff", "format", "--check"]),
        Paso("estilo y errores (ruff check)", ["ruff", "check"]),
        Paso("tipos (mypy estricto)", ["mypy"]),
        Paso("pruebas (pytest)", ["pytest"]),
    ]
    if not rapido:
        lista.append(
            Paso(
                "pre-commit: archivos, shell, llaves privadas y el .env",
                ["pre-commit", "run", "--all-files", "--show-diff-on-failure"],
                {"SKIP": YA_CUBIERTOS},
            )
        )
    return lista


def correr(paso: Paso) -> bool:
    """Corre un paso y dice si salio bien.

    Args:
        paso: el paso a correr.

    Returns:
        True si la orden termino con codigo 0.
    """
    print(f"\n==> {paso.nombre}", flush=True)
    ejecutable = shutil.which(paso.orden[0])
    if ejecutable is None:
        print(f"    FALTA {paso.orden[0]}: corre la puerta con 'uv run scripts/check.py'")
        return False
    inicio = time.monotonic()
    resultado = subprocess.run(
        [ejecutable, *paso.orden[1:]],
        cwd=RAIZ,
        env={**os.environ, **paso.entorno},
        check=False,
    )
    estado = "ok" if resultado.returncode == 0 else "FALLA"
    print(f"    {estado} en {time.monotonic() - inicio:.1f} s", flush=True)
    return resultado.returncode == 0


def main() -> int:
    """Corre la puerta y devuelve el codigo de salida."""
    parser = argparse.ArgumentParser(description="La puerta local, igual que la CI.")
    parser.add_argument("--rapido", action="store_true", help="sin pre-commit")
    for paso in pasos(rapido=parser.parse_args().rapido):
        if not correr(paso):
            print(f"\nLa puerta NO pasa: fallo '{paso.nombre}'.")
            return 1
    print("\nLa puerta pasa: todo en verde.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
