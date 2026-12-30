"""Como se lanza cada escaner, con un docker de mentira que apunta lo que le piden.

Que ademas encuentren los problemas lo prueba test_contenedores.py, con los de verdad.
"""

from pathlib import Path

from ayudas import Lanzador, git, repo_con

WORKFLOW = "on: push\njobs: {}\n"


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


def test_la_red_y_el_token_se_piden_por_separado(lanzar: Lanzador, tmp_path: Path) -> None:
    guion = "herramientas/herramienta.sh"
    assert lanzar(tmp_path, guion, "--con-red", "osv-scanner", ".").returncode == 0
    assert lanzar(tmp_path, guion, "--con-red", "--con-token", "zizmor", ".").returncode == 0
    solo_red, orden = lanzar.ordenes()
    assert "--network" not in solo_red
    assert "GH_TOKEN" not in solo_red
    assert "--network" not in orden
    assert "GH_TOKEN" in orden
    assert not any("de-mentira" in argumento for argumento in orden)
    assert "--read-only" in orden


def test_una_carpeta_mas_de_solo_lectura(lanzar: Lanzador, tmp_path: Path) -> None:
    (tmp_path / "otra").mkdir()
    guion = "herramientas/herramienta.sh"
    assert lanzar(tmp_path, guion, "--datos", "otra", "semgrep", "semgrep").returncode == 0
    [orden] = lanzar.ordenes()
    assert f"{tmp_path}/otra:/datos:ro" in orden
    assert f"{tmp_path}:/repo:ro" in orden
    assert "--network none" in " ".join(orden)
    assert orden[-1] == "semgrep"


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
    assert "GH_TOKEN" in zizmor
    assert "--ignore-lockfile" in zizmor, "con un actions.lock daria por buena una etiqueta"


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
