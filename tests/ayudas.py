"""Lo que comparten las pruebas: git sin la configuracion de quien lo corre."""

import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
AJUSTES = (
    "user.name=Prueba",
    "user.email=prueba@example.invalid",
    "commit.gpgsign=false",
    "core.hooksPath=/dev/null",
)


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
