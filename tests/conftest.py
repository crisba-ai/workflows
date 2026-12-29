"""Los programas de mentira, para todas las pruebas."""

import os
import sys
from pathlib import Path

import pytest
from ayudas import DOCKER, RAIZ, Lanzador
from fabrica import Registro


@pytest.fixture
def lanzar(tmp_path: Path) -> Lanzador:
    """Un docker de mentira, y donde apunta lo que le piden."""
    binarios, apuntes = tmp_path / "bin", tmp_path / "apuntes"
    binarios.mkdir()
    apuntes.mkdir()
    (binarios / "docker").write_text(DOCKER, encoding="utf-8")
    (binarios / "docker").chmod(0o755)
    # pytest la hace solo para quien la corre, y el docker de mentira se quejaria.
    tmp_path.chmod(0o755)
    return Lanzador(binarios, apuntes)


@pytest.fixture
def registro(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Registro:
    """Un docker y un gh de mentira delante en el PATH, y el entorno que da GitHub."""
    casa, binarios = tmp_path / "registro", tmp_path / "bin"
    casa.mkdir()
    binarios.mkdir()
    guion = RAIZ / "tests/registro_de_mentira.py"
    for nombre in ("docker", "gh"):
        programa = binarios / nombre
        programa.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -I "{guion}" {nombre} "$@"\n', "utf-8"
        )
        programa.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binarios}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("REGISTRO_DE_MENTIRA", str(casa))
    monkeypatch.setenv("GITHUB_ACTOR", "alguien")
    monkeypatch.setenv("GH_TOKEN", "ficha-secreta")
    monkeypatch.setenv("GITHUB_OUTPUT", str(casa / "salidas"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(casa / "resumen.md"))
    return Registro(casa)
