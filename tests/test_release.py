"""La etiqueta y la release de una version (acciones/release), con un GitHub de mentira."""

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import release
from ayudas import RAIZ

COMMIT, OTRO = "c" * 40, "d" * 40
NOTAS = 'Con "comillas", tildes en las sesiones y $(nada) que correr.\n\n- Un cambio.'


@dataclass
class GitHub:
    """El de mentira: lo que tiene y lo que se le ha pedido."""

    casa: Path

    def leer(self, nombre: str) -> dict[str, Any]:
        """Lo que guarda con ese nombre."""
        archivo = self.casa / f"{nombre}.json"
        datos: dict[str, Any] = json.loads(archivo.read_text("utf-8")) if archivo.is_file() else {}
        return datos

    def poner(self, nombre: str, datos: dict[str, Any]) -> None:
        """Lo que ya habia."""
        (self.casa / f"{nombre}.json").write_text(json.dumps(datos), "utf-8")

    def creadas(self) -> int:
        """Cuantas veces se le ha pedido escribir."""
        apuntes = self.casa / "ordenes.jsonl"
        lineas = apuntes.read_text("utf-8").splitlines() if apuntes.is_file() else []
        return sum("POST" in json.loads(linea) for linea in lineas)


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    """Un gh de mentira delante en el PATH, y el entorno que da GitHub."""
    casa, binarios = tmp_path / "github", tmp_path / "bin"
    casa.mkdir()
    binarios.mkdir()
    guion = RAIZ / "tests/github_de_mentira.py"
    (binarios / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{guion}" "$@"\n', "utf-8")
    (binarios / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binarios}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GITHUB_DE_MENTIRA", str(casa))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(casa / "resumen.md"))
    monkeypatch.setenv("NOTAS", NOTAS)
    monkeypatch.setattr(release, "ESPERA", 0)
    return GitHub(casa)


def correr(version: str = "v0.5.0", commit: str = COMMIT) -> int:
    """Lo que hace la accion."""
    return release.main(["--repo", "duena/proyecto", "--commit", commit, version])


def test_pone_la_etiqueta_en_ese_commit_y_la_release_con_sus_notas(github: GitHub) -> None:
    assert correr() == 0
    assert github.leer("etiquetas") == {"v0.5.0": {"type": "commit", "sha": COMMIT}}
    hecha = github.leer("releases")["v0.5.0"]
    assert (hecha["name"], hecha["body"], hecha["target_commitish"]) == ("v0.5.0", NOTAS, COMMIT)
    assert hecha["html_url"] in (github.casa / "resumen.md").read_text("utf-8")


def test_repetirlo_no_cambia_nada(github: GitHub, capsys: pytest.CaptureFixture[str]) -> None:
    assert correr() == 0
    assert correr() == 0
    assert github.creadas() == 1
    assert "La v0.5.0 ya estaba publicada" in capsys.readouterr().out


@pytest.mark.parametrize("anotada", [False, True])
def test_con_la_etiqueta_ya_puesta_en_su_commit_solo_falta_la_release(
    github: GitHub, *, anotada: bool
) -> None:
    # La de una persona, con git tag -a, apunta a una ficha, y la ficha al commit.
    suya = {"type": "tag", "sha": "f" * 40} if anotada else {"type": "commit", "sha": COMMIT}
    github.poner("etiquetas", {"v0.5.0": suya})
    github.poner("anotadas", {"f" * 40: {"object": {"type": "commit", "sha": COMMIT}}})
    assert correr() == 0
    assert list(github.leer("releases")) == ["v0.5.0"]
    assert github.leer("etiquetas") == {"v0.5.0": suya}


@pytest.mark.parametrize("con_release", [False, True])
def test_una_etiqueta_en_otro_commit_no_se_toca(
    github: GitHub, capsys: pytest.CaptureFixture[str], *, con_release: bool
) -> None:
    github.poner("etiquetas", {"v0.5.0": {"type": "commit", "sha": OTRO}})
    if con_release:
        github.poner("releases", {"v0.5.0": {"html_url": "https://x", "immutable": True}})
    assert correr() == 1
    assert github.creadas() == 0
    assert "::error title=Version::la etiqueta v0.5.0 ya esta en otro commit (ddddddd" in (
        capsys.readouterr().out
    )


@pytest.mark.parametrize("codigo", ["403", "404"])
def test_si_github_no_deja_se_dice_que_hacer(
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    codigo: str,
) -> None:
    monkeypatch.setenv("FALLA", "--method POST")
    monkeypatch.setenv("CODIGO", codigo)
    assert correr() == 1
    dicho = capsys.readouterr().out
    assert (
        f"::error title=Version::GitHub no publica la v0.5.0: gh: Algo ha ido mal (HTTP {codigo})"
        in dicho
    )
    assert "publica la siguiente" in dicho
    assert not github.leer("etiquetas")


@pytest.mark.parametrize("orden", ["git/ref/tags", "releases/tags"])
def test_si_no_contesta_no_se_publica_a_ciegas(
    github: GitHub, monkeypatch: pytest.MonkeyPatch, orden: str
) -> None:
    # Un fallo de GitHub no es que no exista.
    monkeypatch.setenv("FALLA", orden)
    assert correr() == 1
    assert github.creadas() == 0


def test_espera_a_que_github_ensene_la_etiqueta(
    github: GitHub, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PEREZOSO", "3")
    assert correr() == 0
    monkeypatch.setenv("PEREZOSO", "99")
    assert correr("v0.6.0") == 1
    assert "GitHub no ensena la v0.6.0 en ccccccc" in capsys.readouterr().out
    assert github.creadas() == 2


def test_avisa_si_la_release_se_puede_cambiar(
    github: GitHub, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert correr() == 0
    assert "::warning" not in capsys.readouterr().out
    monkeypatch.setenv("INMUTABLES", "no")
    assert correr("v0.6.0") == 0
    assert "::warning title=Version::la release v0.6.0 se puede cambiar" in capsys.readouterr().out
    # Publicada esta igual, y repetirlo no la cambia.
    assert correr("v0.6.0") == 0
    assert github.creadas() == 2
