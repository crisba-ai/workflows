"""Lo que comparten las pruebas: git sin la configuracion de nadie, y un docker de mentira."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
AJUSTES = (
    "user.name=Prueba",
    "user.email=prueba@example.invalid",
    "commit.gpgsign=false",
    "tag.gpgsign=false",
    "core.hooksPath=/dev/null",
)
# Apunta lo que le piden y copia lo que veria el contenedor en /repo; contesta con el
# archivo RESPUESTA y acaba con SALIDA. Un contenedor sin permisos no entra en una
# carpeta que solo puede abrir quien la hizo: con una asi, falla.
DOCKER = r"""#!/usr/bin/env bash
n=$(find "$APUNTES" -maxdepth 1 -type f | wc -l)
printf '%s\n' "$@" >"$APUNTES/$n"
[ -z "${RESPUESTA:-}" ] || cp -r "$PWD" "$APUNTES/$n.repo"
for a in "$@"; do
  case "$a" in
    *:ro) [[ $(stat -c %A "${a%%:*}") == *r-x ]] || { echo "sin permiso: $a" >&2; exit 126; } ;;
  esac
done
[ -z "${RESPUESTA:-}" ] || cat "$RESPUESTA"
exit "${SALIDA:-0}"
"""


def git(raiz: Path, *args: str) -> str:
    """Corre git en un repo de prueba.

    Args:
        raiz: la carpeta del repo.
        *args: los argumentos de git.

    Returns:
        Lo que contesta, sin el salto final.
    """
    orden = ["git", "-C", str(raiz)]
    for ajuste in AJUSTES:
        orden += ["-c", ajuste]
    return subprocess.run(
        [*orden, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def repo_con(raiz: Path, archivos: dict[str, str]) -> Path:
    """Crea un repo con un commit.

    Args:
        raiz: la carpeta, que no existe todavia.
        archivos: lo que lleva el commit, por su ruta.

    Returns:
        La carpeta.
    """
    raiz.mkdir()
    git(raiz, "init", "-q", "-b", "main")
    for ruta, contenido in archivos.items():
        (raiz / ruta).parent.mkdir(parents=True, exist_ok=True)
        (raiz / ruta).write_text(contenido, encoding="utf-8")
    git(raiz, "add", ".")
    git(raiz, "commit", "-qm", "uno")
    return raiz


@dataclass
class Lanzador:
    """Corre un script en una carpeta con el docker de mentira delante en el PATH."""

    binarios: Path
    apuntes: Path

    def __call__(
        self, carpeta: Path, script: str, *args: str, **entorno: str
    ) -> subprocess.CompletedProcess[str]:
        """Corre ``script`` (su ruta en este repo) sobre ``carpeta``."""
        return subprocess.run(
            ["bash", str(RAIZ / script), *args],
            cwd=carpeta,
            env={
                "PATH": f"{self.binarios}{os.pathsep}{os.environ['PATH']}",
                "APUNTES": str(self.apuntes),
                "GH_TOKEN": "de-mentira",
                **entorno,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def ordenes(self) -> list[list[str]]:
        """Los argumentos de cada llamada a docker, en orden."""
        archivos = sorted(
            (ruta for ruta in self.apuntes.iterdir() if ruta.is_file()),
            key=lambda ruta: int(ruta.name),
        )
        return [ruta.read_text(encoding="utf-8").splitlines() for ruta in archivos]
