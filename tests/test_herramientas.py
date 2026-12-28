"""Como se lanza cada escaner, con un docker de mentira que apunta lo que le piden.

Que ademas encuentren los problemas lo prueba test_contenedores.py, con los de verdad.
"""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from ayudas import RAIZ, git, repo_con

DOCKER = r"""#!/usr/bin/env bash
n=$(find "$APUNTES" -type f | wc -l)
printf '%s\n' "$@" >"$APUNTES/$n"
exit "${SALIDA:-0}"
"""
WORKFLOW = "on: push\njobs: {}\n"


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
        archivos = sorted(self.apuntes.iterdir(), key=lambda ruta: int(ruta.name))
        return [ruta.read_text(encoding="utf-8").splitlines() for ruta in archivos]


@pytest.fixture
def lanzar(tmp_path: Path) -> Lanzador:
    binarios, apuntes = tmp_path / "bin", tmp_path / "apuntes"
    binarios.mkdir()
    apuntes.mkdir()
    (binarios / "docker").write_text(DOCKER, encoding="utf-8")
    (binarios / "docker").chmod(0o755)
    return Lanzador(binarios, apuntes)


def test_un_escaner_corre_encerrado(lanzar: Lanzador, tmp_path: Path) -> None:
    resultado = lanzar(tmp_path, "herramientas/herramienta.sh", "gitleaks", "git", "dos palabras")
    assert resultado.returncode == 0, resultado.stderr
    [orden] = lanzar.ordenes()
    juntas = " ".join(orden)
    assert "--network none" in juntas
    assert "--read-only" in orden
    assert "--cap-drop ALL" in juntas
    assert "--security-opt no-new-privileges" in juntas
    assert f"{tmp_path}:/repo:ro" in orden
    assert "GH_TOKEN" not in orden
    assert orden[-3].startswith("ghcr.io/gitleaks/gitleaks:v")
    assert "@sha256:" in orden[-3]
    assert orden[-2:] == ["git", "dos palabras"]


def test_con_red_recibe_el_token_sin_que_se_vea(lanzar: Lanzador, tmp_path: Path) -> None:
    lanzar(tmp_path, "herramientas/herramienta.sh", "--con-red", "zizmor", ".")
    [orden] = lanzar.ordenes()
    assert "--network" not in orden
    assert "GH_TOKEN" in orden
    assert not any("de-mentira" in argumento for argumento in orden)
    assert "--read-only" in orden


def test_un_escaner_que_no_esta_en_la_lista(lanzar: Lanzador, tmp_path: Path) -> None:
    for nombre in ("trivy", "git", ".*"):
        resultado = lanzar(tmp_path, "herramientas/herramienta.sh", nombre)
        assert resultado.returncode == 2, nombre
        assert "no esta en herramientas/Dockerfile" in resultado.stdout
    assert lanzar.ordenes() == []


def test_los_workflows_de_todas_las_carpetas(lanzar: Lanzador, tmp_path: Path) -> None:
    repo = repo_con(
        tmp_path / "repo",
        {
            ".github/workflows/a.yml": WORKFLOW,
            ".github/workflows/b.yaml": WORKFLOW,
            "plantilla/.github/workflows/c.yml": WORKFLOW,
        },
    )
    guion = "acciones/validar-workflows/validar.sh"
    # La primera falla y la segunda corre igual: se ve todo de una vez.
    resultado = lanzar(repo, guion, CARPETAS=". plantilla", SALIDA="1")
    assert resultado.returncode == 1
    actionlint, zizmor = lanzar.ordenes()
    assert actionlint[-3:] == [
        ".github/workflows/a.yml",
        ".github/workflows/b.yaml",
        "plantilla/.github/workflows/c.yml",
    ]
    assert zizmor[-2:] == [".", "plantilla"]
    assert "--network" in actionlint
    assert "--network" not in zizmor, "zizmor pregunta a GitHub: sin red no miraria las Actions"


def test_una_carpeta_sin_workflows_no_pasa_por_buena(lanzar: Lanzador, tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {".github/workflows/a.yml": WORKFLOW})
    resultado = lanzar(repo, "acciones/validar-workflows/validar.sh", CARPETAS=". plantila")
    assert resultado.returncode == 1
    assert "no hay workflows en plantila/.github/workflows" in resultado.stdout
    assert lanzar.ordenes() == []


def test_sin_todo_el_historial_no_se_buscan_secretos(lanzar: Lanzador, tmp_path: Path) -> None:
    entero = repo_con(tmp_path / "entero", {"a.txt": "a"})
    git(entero, "commit", "-qm", "dos", "--allow-empty")
    corto = tmp_path / "corto"
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{entero}", str(corto))
    guion = "acciones/secretos/secretos.sh"
    resultado = lanzar(corto, guion)
    assert resultado.returncode == 1
    assert "fetch-depth: 0" in resultado.stdout
    assert lanzar.ordenes() == []
    assert lanzar(entero, guion).returncode == 0
    assert len(lanzar.ordenes()) == 1
