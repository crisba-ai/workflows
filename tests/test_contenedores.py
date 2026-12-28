"""Los escaneres de verdad, en su contenedor: tienen que encontrar lo que se les pone.

Un escaner roto y un repo limpio dicen lo mismo: "nada". Estas pruebas los distinguen.
Necesitan Docker: ``uv run pytest -m contenedores``. Las corre la CI.
"""

import random
import string
import subprocess
from pathlib import Path

import pytest
from ayudas import RAIZ, git, repo_con

pytestmark = pytest.mark.contenedores

BUENO = """name: Bueno
on:
  push:
permissions: {}
concurrency:
  group: ${{ github.workflow }}
  cancel-in-progress: true
jobs:
  uno:
    name: Uno
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - name: Saludar
        run: echo hola
"""


def correr(carpeta: Path, script: str) -> tuple[int, str]:
    """Corre un script de este repo sobre una carpeta: con que codigo acaba y que dice."""
    resultado = subprocess.run(
        ["bash", str(RAIZ / script)],
        cwd=carpeta,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    return resultado.returncode, resultado.stdout


def test_secretos_en_un_repo_limpio(tmp_path: Path) -> None:
    codigo, dicho = correr(
        repo_con(tmp_path / "repo", {"a.txt": "a"}), "acciones/secretos/secretos.sh"
    )
    assert codigo == 0, dicho
    assert "1 commits scanned" in dicho
    assert "no leaks found" in dicho


def test_un_secreto_ya_borrado_sigue_en_el_historial(tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {"a.txt": "a"})
    # Una llave de mentira, distinta cada vez: escrita aqui, saltaria en este repo.
    llave = "ghp_" + "".join(
        random.SystemRandom().choices(string.ascii_letters + "0123456789", k=36)
    )
    (repo / "b.txt").write_text(f'llave = "{llave}"\n', encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "dos")
    git(repo, "rm", "-q", "b.txt")
    git(repo, "commit", "-qm", "tres")
    codigo, dicho = correr(repo, "acciones/secretos/secretos.sh")
    assert codigo != 0, dicho
    assert "github-pat" in dicho
    assert llave not in dicho, "el registro de la CI es publico: no puede ensenar el secreto"


def test_un_workflow_correcto_y_seguro(tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {".github/workflows/bueno.yml": BUENO})
    codigo, dicho = correr(repo, "acciones/validar-workflows/validar.sh")
    assert codigo == 0, dicho


def test_las_excepciones_del_repo_se_respetan(tmp_path: Path) -> None:
    excepcion = "paths:\n  .github/workflows/*.yml:\n    ignore: [timeout-minuts]\n"
    malo = BUENO.replace("timeout-minutes", "timeout-minuts")
    archivos = {".github/workflows/malo.yml": malo, ".github/actionlint.yaml": excepcion}
    codigo, dicho = correr(
        repo_con(tmp_path / "repo", archivos), "acciones/validar-workflows/validar.sh"
    )
    assert codigo == 0, dicho


@pytest.mark.parametrize(
    ("bien", "mal", "aviso"),
    [
        # Lo que caza actionlint, con el shellcheck de su imagen...
        ("    timeout-minutes: 5", "    timeout-minuts: 5", "timeout-minuts"),
        ("run: echo hola", "run: cd /tmp && rm $1", "SC2086"),
        # ... y lo que caza zizmor.
        ("- name: Saludar", "- uses: actions/checkout@v7\n      - name: Saludar", "unpinned-uses"),
    ],
)
def test_un_workflow_con_un_problema(tmp_path: Path, bien: str, mal: str, aviso: str) -> None:
    assert bien in BUENO
    malo = BUENO.replace(bien, mal)
    repo = repo_con(tmp_path / "repo", {".github/workflows/malo.yml": malo})
    codigo, dicho = correr(repo, "acciones/validar-workflows/validar.sh")
    assert codigo != 0, dicho
    assert aviso in dicho
