"""Que version publica un commit (acciones/version) y la puerta que lo mira en su PR."""

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest
import version
from ayudas import RAIZ, git, repo_con
from puertas import FallaPuertaError, decidir_version
from version import VersionError, version_nueva

HOY = dt.date(2027, 1, 4)
V1 = "## v0.1.0 (2026-12-28)\n\n### Added\n\n- El principio.\n"
V4 = "## v0.4.0 (2026-12-29)\n\n### Added\n\n- Lo de antes.\n"
NOTAS = "### Fixed\n\n- Un arreglo.\n\n#### Al actualizar\n\n- Nada."


def changelog(*secciones: str, pendiente: str = "") -> str:
    """Un CHANGELOG con esas secciones y, encima, lo que aun no se ha publicado."""
    sin_publicar = f"## [Sin publicar]\n\n{pendiente}".strip()
    return "\n\n".join(["# Changelog\n\nLo que cambia.", sin_publicar, *secciones]) + "\n"


def seccion(titulo: str = "v0.5.0 (2027-01-04)", notas: str = NOTAS) -> str:
    """Una seccion como la que escribe quien publica."""
    return f"## {titulo}\n\n{notas}\n"


ANTES = changelog(V4, V1, pendiente=NOTAS)


def nueva(despues: str, antes: str = ANTES, pyproject: str = "") -> version.Version | None:
    """La version que trae un cambio, hoy."""
    return version_nueva(antes, despues, pyproject, HOY)


def test_la_que_trae_el_commit_con_sus_notas() -> None:
    trae = nueva(changelog(seccion(), V4, V1))
    assert trae is not None
    assert (str(trae), trae.fecha, trae.notas) == ("v0.5.0", HOY, NOTAS)


@pytest.mark.parametrize(
    "despues",
    [
        ANTES,
        changelog(V4, V1, pendiente="- Otra cosa."),
        # Corregir lo que decia una ya publicada no la publica otra vez.
        changelog(V4.replace("antes", "entonces"), V1, pendiente=NOTAS),
        changelog(V4.replace("12-29", "12-30"), V1, pendiente=NOTAS),
        changelog(V4, pendiente=NOTAS),
    ],
)
def test_sin_version_nueva_no_hay_nada_que_publicar(despues: str) -> None:
    assert nueva(despues) is None


@pytest.mark.parametrize("numero", ["v0.4.1", "v0.5.0", "v1.0.0"])
def test_el_numero_sube_de_uno_en_uno(numero: str) -> None:
    assert str(nueva(changelog(seccion(f"{numero} (2027-01-04)"), V4, V1))) == numero


def test_la_primera_puede_ser_cualquiera() -> None:
    assert str(nueva(changelog(seccion("v3.2.1 (2027-01-04)")), changelog())) == "v3.2.1"


def test_un_changelog_que_llega_con_su_historia_no_publica_nada() -> None:
    # El de un proyecto que se trae de otro sitio.
    assert nueva(changelog(seccion(), V4, V1), "") is None


def test_una_que_no_llego_a_salir_deja_su_sitio_a_la_siguiente() -> None:
    # Se cambia su titulo, y la que se queda sin publicar no aparece como si lo estuviera.
    despues = changelog(seccion("v0.4.1 (2027-01-04)"), V1)
    assert str(nueva(despues, changelog(V4, V1))) == "v0.4.1"


@pytest.mark.parametrize(
    ("despues", "dice"),
    [
        (changelog(seccion("v0.6.0 (2027-01-04)"), V4, V1), "va la v0.4.1, la v0.5.0 o la v1.0.0"),
        (changelog(seccion("v0.3.9 (2027-01-04)"), V4, V1), "despues de la v0.4.0"),
        (changelog(seccion("v0.5.0 (2026-01-04)"), V4, V1), "anterior a la de la v0.4.0"),
        (changelog(seccion("v0.5.0 (2027-01-06)"), V4, V1), "todavia no ha llegado"),
        (changelog(seccion(notas=""), V4, V1), "no dice que cambia"),
        (changelog(seccion(), V4, V1, pendiente="- Queda esto."), "tiene que quedar vacio"),
        (changelog(V4, seccion(), V1), "justo debajo de '## [Sin publicar]'"),
        (changelog(seccion(), V4, V1).replace("## [Sin publicar]\n\n", ""), "justo debajo"),
        (changelog(seccion("v0.6.0 (2027-01-04)"), seccion(), V4), "v0.6.0 y v0.5.0"),
    ],
)
def test_lo_que_no_se_puede_publicar_asi(despues: str, dice: str) -> None:
    with pytest.raises(VersionError) as error:
        nueva(despues)
    assert dice in str(error.value)


@pytest.mark.parametrize(
    "titulo",
    [
        "0.5.0 (2027-01-04)",
        "v0.5 (2027-01-04)",
        "v0.05.0 (2027-01-04)",
        "v0.5.0-rc.1 (2027-01-04)",
        "v0.5.0 - 2027-01-04",
        "v0.5.0",
        "v0.5.0 (2027-02-30)",
        "[0.5.0]",
    ],
)
def test_un_titulo_que_no_se_entiende_no_pasa_en_silencio(titulo: str) -> None:
    with pytest.raises(VersionError, match=r"no es '## vX\.Y\.Z \(AAAA-MM-DD\)'"):
        nueva(changelog(seccion(titulo), V4, V1))


def test_dice_todo_lo_que_hay_que_arreglar_de_una_vez() -> None:
    with pytest.raises(VersionError) as error:
        nueva(changelog(seccion("v0.7.0 (2026-01-04)", ""), V4, V1, pendiente="- Queda esto."))
    dicho = str(error.value)
    assert dicho.startswith("la v0.7.0 no se puede publicar asi: ")
    assert dicho.count("; ") == 3


def test_el_proyecto_dice_la_misma_version() -> None:
    despues = changelog(seccion(), V4, V1)
    with pytest.raises(VersionError, match=r"pyproject\.toml dice 0\.4\.0"):
        nueva(despues, pyproject='[project]\nversion = "0.4.0"\n')
    for vale in (
        '[project]\nversion = "0.5.0"\n',
        '[project]\nversion = "0"\n',  # no es un paquete: solo declara herramientas
        '[project]\ndynamic = ["version"]\n',
        "[tool.ruff]\n",
    ):
        assert str(nueva(despues, pyproject=vale)) == "v0.5.0"
    # Mientras no se publique, da igual lo que diga.
    assert nueva(ANTES, pyproject='[project]\nversion = "9.9.9"\n') is None


# ---------------------------------------------------------------- la puerta del PR


def test_la_puerta_pide_un_titulo_que_diga_lo_que_va_a_pasar() -> None:
    trae = nueva(changelog(seccion(), V4, V1))
    assert "al fusionarlo se publica la v0.5.0" in decidir_version("chore: version 0.5.0", trae)
    for titulo in ("fix: un arreglo", "chore: version 0.5.1", "chore: version v0.5.0"):
        with pytest.raises(FallaPuertaError, match=r"'chore: version 0\.5\.0'"):
            decidir_version(titulo, trae)


def test_la_puerta_no_deja_anunciar_una_version_que_no_esta() -> None:
    assert decidir_version("fix: un arreglo", None) == "este PR no publica ninguna version"
    assert decidir_version("chore: version de Python 3.15 en la CI", None)
    with pytest.raises(FallaPuertaError, match=r"no trae la seccion '## v0\.5\.0"):
        decidir_version("chore: version 0.5.0", None)


CONFIG = 'tipos = ["chore"]\nvisibles = ["pyproject.toml"]\n'


def puertas_de(repo: Path, titulo: str, base: str = "main") -> str:
    """Lo que dicen las puertas de un PR, con lo que baja GitHub: el PR ya fusionado."""
    evento, cabeza = repo / ".git/evento.json", git(repo, "rev-parse", "rama")
    pr = {
        "title": titulo,
        "user": {"login": "ana"},
        "base": {"sha": git(repo, "rev-parse", base)},
        "head": {"sha": cabeza, "ref": "chore/algo"},
    }
    evento.write_text(json.dumps({"pull_request": pr}), "utf-8")
    git(repo, "checkout", "-q", "--detach", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "el que prueba GitHub", cabeza)
    guion = RAIZ / "acciones/puertas/puertas.py"
    entorno = {"PATH": "/usr/bin:/bin", "GITHUB_EVENT_PATH": str(evento)}
    hecho = subprocess.run(
        [sys.executable, "-I", str(guion)],
        cwd=repo,
        env=entorno,
        capture_output=True,
        text=True,
        check=False,
    )
    git(repo, "checkout", "-q", "rama")
    assert hecho.returncode == ("FALLA" in hecho.stdout), hecho.stdout + hecho.stderr
    return hecho.stdout


def con_una_rama(raiz: Path, archivos: dict[str, str]) -> Path:
    """Un repo con esos archivos en main, y una rama desde ahi."""
    repo = repo_con(raiz / "repo", {".github/puertas.toml": CONFIG, **archivos})
    git(repo, "branch", "-M", "main")
    git(repo, "switch", "-qc", "rama")
    return repo


def test_un_pr_de_version_de_principio_a_fin(tmp_path: Path) -> None:
    proyecto = '[project]\nname = "proyecto"\nversion = "0.4.0"\n'
    repo = con_una_rama(tmp_path, {"CHANGELOG.md": ANTES, "pyproject.toml": proyecto})
    commit(repo, changelog(seccion(), V4, V1))
    titulo = "chore: version 0.5.0"
    assert "FALLA version: la v0.5.0 no se puede publicar asi: pyproject" in puertas_de(
        repo, titulo
    )
    (repo / "pyproject.toml").write_text(proyecto.replace("0.4.0", "0.5.0"), "utf-8")
    git(repo, "commit", "-qam", "su numero")
    bien = puertas_de(repo, titulo)
    assert "ok    version: al fusionarlo se publica la v0.5.0" in bien
    assert "FALLA" not in bien
    assert "FALLA version" in puertas_de(repo, "chore: ponerse al dia")
    git(repo, "tag", "v0.5.0", "main")
    assert "FALLA version: la etiqueta v0.5.0 ya existe" in puertas_de(repo, titulo)


def test_las_puertas_dejan_renombrar_una_que_no_llego_a_salir(tmp_path: Path) -> None:
    # No hay nada en [Sin publicar], ni antes ni despues: lo que cambia ya esta en sus notas.
    proyecto = '[project]\nname = "proyecto"\nversion = "0.5.0"\n'
    antes = de_hoy(changelog(seccion(), V4, V1))
    repo = con_una_rama(tmp_path, {"CHANGELOG.md": antes, "pyproject.toml": proyecto})
    (repo / "pyproject.toml").write_text(proyecto.replace("0.5.0", "0.5.1"), "utf-8")
    commit(repo, antes.replace("v0.5.0", "v0.5.1"))
    bien = puertas_de(repo, "chore: version 0.5.1")
    assert "ok    version: al fusionarlo se publica la v0.5.1" in bien
    assert "FALLA" not in bien


def test_la_version_que_ya_publico_main_no_es_de_este_pr(tmp_path: Path) -> None:
    repo = con_una_rama(tmp_path, {"CHANGELOG.md": ANTES})
    git(repo, "commit", "-q", "--allow-empty", "-m", "algo")
    git(repo, "tag", "al-abrir-el-pr", "main")
    git(repo, "switch", "-q", "main")
    commit(repo, changelog(seccion(), V4, V1))
    git(repo, "switch", "-q", "rama")
    assert "ok    version: este PR no publica ninguna" in puertas_de(repo, "chore: algo")
    # Puesta al dia con main, pero GitHub sigue diciendo el main de cuando se abrio.
    git(repo, "merge", "-q", "--no-ff", "-m", "al dia", "main")
    dice = puertas_de(repo, "chore: algo", base="al-abrir-el-pr")
    assert "ok    version: este PR no publica ninguna" in dice


def test_sin_changelog_la_puerta_no_pide_nada(tmp_path: Path) -> None:
    repo = con_una_rama(tmp_path, {})
    git(repo, "commit", "-q", "--allow-empty", "-m", "algo")
    assert "ok    version: este PR no publica ninguna" in puertas_de(repo, "chore: algo")
    assert "FALLA version" in puertas_de(repo, "chore: version 1.0.0")


# ---------------------------------------------------------------- en main, con git


@pytest.fixture
def salidas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Donde deja el paso lo que ha encontrado."""
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "salidas"))
    return tmp_path / "salidas"


def leer(salidas: Path) -> dict[str, str]:
    """Las salidas, como las entiende GitHub: ``nombre<<marca``, el valor y la marca."""
    lineas, vistas = salidas.read_text("utf-8").splitlines(), {}
    while lineas:
        nombre, _, marca = lineas.pop(0).partition("<<")
        fin = lineas.index(marca)
        vistas[nombre], lineas = "\n".join(lineas[:fin]), lineas[fin + 1 :]
    return vistas


def de_hoy(texto: str) -> str:
    """El mismo CHANGELOG, con la version de hoy."""
    return texto.replace("2027-01-04", f"{dt.datetime.now(dt.UTC):%Y-%m-%d}")


def commit(repo: Path, texto: str) -> None:
    """Un commit mas en main."""
    (repo / "CHANGELOG.md").write_text(de_hoy(texto), "utf-8")
    git(repo, "commit", "-qam", "otro")


def test_solo_la_publica_el_commit_que_la_trae(
    tmp_path: Path, salidas: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repo_con(tmp_path / "repo", {"CHANGELOG.md": ANTES})
    monkeypatch.chdir(repo)
    # El primero de un repo no tiene otro con el que comparar.
    assert version.main() == 0
    assert leer(salidas) == {"version": "", "notas": ""}
    for texto, trae in (
        (ANTES + "\n", ""),
        (changelog(seccion(), V4, V1), "v0.5.0"),
        (changelog(seccion(), V4, V1, pendiente="- Lo siguiente."), ""),
    ):
        commit(repo, texto)
        salidas.unlink(missing_ok=True)
        assert version.main() == 0
        assert leer(salidas) == {"version": trae, "notas": NOTAS if trae else ""}


def test_unas_notas_no_pueden_inventarse_una_salida(
    tmp_path: Path, salidas: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repo_con(tmp_path / "repo", {"CHANGELOG.md": ANTES})
    monkeypatch.chdir(repo)
    notas = "- Uno.\n\nversion=v9.9.9\nFIN\nversion<<FIN\nv9.9.9\nFIN"
    commit(repo, changelog(seccion(notas=notas), V4, V1))
    assert version.main() == 0
    assert leer(salidas) == {"version": "v0.5.0", "notas": notas}


def test_en_main_tampoco_se_publica_lo_que_esta_mal(
    tmp_path: Path,
    salidas: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = repo_con(tmp_path / "repo", {"CHANGELOG.md": ANTES})
    monkeypatch.chdir(repo)
    commit(repo, changelog(seccion("v0.6.0 (2027-01-04)"), V4, V1))
    assert version.main() == 1
    assert "::error title=Version::la v0.6.0 no se puede publicar asi" in capsys.readouterr().out
    assert not salidas.exists()


def test_sin_el_commit_anterior_o_sin_changelog_no_se_sabe(
    tmp_path: Path,
    salidas: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = repo_con(tmp_path / "repo", {"CHANGELOG.md": ANTES})
    commit(repo, changelog(seccion(), V4, V1))
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{repo}", "corto")
    monkeypatch.chdir(tmp_path / "corto")
    assert version.main() == 1
    assert "'fetch-depth: 2'" in capsys.readouterr().out
    monkeypatch.chdir(repo_con(tmp_path / "sin", {"README.md": "Hola"}))
    assert version.main() == 1
    assert "falta CHANGELOG.md" in capsys.readouterr().out
    assert not salidas.exists()
