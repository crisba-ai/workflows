"""Que se sube a GHCR, y que se comprueba antes y despues (acciones/publicar).

Docker, gh y el registro son de mentira (registro_de_mentira.py).
"""

import json
from pathlib import Path

import publicar
import pytest
from empaquetar import ImagenError
from fabrica import COMMIT, REPO, Registro, fabricar, origen

DESTINO = "ghcr.io/duena/proyecto"


def lista(carpeta: Path, commit: str = COMMIT) -> list[str]:
    """Las dos arquitecturas de un commit, como llegan del job que las construye."""
    de = origen(commit=commit)
    return [
        f"{carpeta / arquitectura}@{fabricar(carpeta / arquitectura, arquitectura, de=de)}"
        for arquitectura in ("amd64", "arm64")
    ]


def correr(donde: list[str], *mas: str, commit: str = COMMIT) -> int:
    """Lo mismo que corre la accion."""
    return publicar.main(["--repo", REPO, "--commit", commit, *mas, *donde])


def test_las_dos_arquitecturas_bajo_un_digest(registro: Registro, tmp_path: Path) -> None:
    assert correr(lista(tmp_path)) == 0
    salidas = registro.salidas()
    nombre, _, digest = salidas["imagen"].partition("@")
    assert nombre == salidas["nombre"] == DESTINO
    indice = registro.leer(digest)
    assert indice["annotations"] == {
        "org.opencontainers.image.source": f"https://github.com/{REPO}",
        "org.opencontainers.image.revision": COMMIT,
    }
    # Cada una, y sus certificados.
    plataformas = [m["platform"]["architecture"] for m in indice["manifests"]]
    assert sorted(plataformas) == ["amd64", "arm64", "unknown", "unknown"]
    etiquetas = {v["name"]: v["metadata"]["container"]["tags"] for v in registro.versiones(DESTINO)}
    assert etiquetas == {digest: [COMMIT]} | {m["digest"]: [] for m in indice["manifests"]}
    assert salidas["imagen"] in (registro.casa / "resumen.md").read_text(encoding="utf-8")
    [entrar] = registro.ordenes("docker login")
    assert entrar == "docker login ghcr.io --username alguien --password-stdin"
    assert not registro.ordenes("ficha-secreta")


def test_un_repo_con_mas_de_una_imagen(registro: Registro, tmp_path: Path) -> None:
    assert correr(lista(tmp_path), "--nombre", "api") == 0
    assert registro.salidas()["nombre"] == f"{DESTINO}/api"
    assert registro.ordenes("users/duena/packages/container/proyecto%2Fapi/versions")
    assert registro.versiones(f"{DESTINO}/api")


def test_un_commit_tiene_una_sola_imagen(
    registro: Registro, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert correr(lista(tmp_path / "uno")) == 0
    primera = registro.salidas()["imagen"]
    # Otra carrera del mismo commit la construye otra vez, y sale distinta.
    otra = lista(tmp_path / "dos")
    fabricar(tmp_path / "dos/amd64", "amd64", paquetes=[])
    assert correr(otra) == 0
    assert "ya tenia su imagen: no se sube otra" in capsys.readouterr().out
    assert registro.salidas()["imagen"] == primera
    assert len(registro.ordenes("imagetools create")) == 1


def test_se_busca_en_todas_las_paginas(registro: Registro, tmp_path: Path) -> None:
    suyas = [
        {
            "id": n,
            "name": f"sha256:{n:064}",
            "created_at": "2026-12-01T10:00:00Z",
            "metadata": {"container": {"tags": [COMMIT] if n == 200 else []}},
        }
        for n in range(1, 201)
    ]
    registro.poner(DESTINO, suyas)
    assert correr(lista(tmp_path)) == 0
    assert registro.salidas()["imagen"] == f"{DESTINO}@sha256:{200:064}"
    paginas = [orden.rpartition("page=")[2] for orden in registro.ordenes("gh api")]
    assert paginas == ["1", "2", "3"], "la 2 viene llena: puede haber otra"


def test_lo_que_llega_tiene_que_ser_lo_que_se_construyo(
    registro: Registro, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    donde = lista(tmp_path)
    # Alguien cambia el artefacto entre un job y otro: una imagen buena, pero otra.
    fabricar(tmp_path / "arm64", "arm64", paquetes=[])
    assert correr(donde) == 1
    assert "::error title=Publicar::no es la imagen que se construyo" in capsys.readouterr().out
    assert not registro.ordenes("imagetools create")


def test_ni_de_otro_commit_ni_a_medias(
    registro: Registro, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    amd64, arm64 = lista(tmp_path / "uno")
    assert correr(lista(tmp_path / "dos", commit="d" * 40)) == 1
    assert "su provenance dice que sale de" in capsys.readouterr().out
    for donde in ([amd64], [arm64, arm64]):
        assert correr(donde) == 1
        assert "hacen falta linux/amd64 y linux/arm64, una de cada" in capsys.readouterr().out
    assert not registro.ordenes("imagetools create")


def test_no_poder_preguntar_no_es_que_no_haya(
    registro: Registro,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FALLA", "gh api")
    assert correr(lista(tmp_path)) == 1
    assert "GitHub no contesta a users/duena/packages" in capsys.readouterr().out
    assert not registro.ordenes("imagetools create")


@pytest.mark.parametrize("orden", ["docker login", "imagetools create", "imagetools inspect"])
def test_si_docker_falla_no_queda_como_publicada(
    registro: Registro, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orden: str
) -> None:
    monkeypatch.setenv("FALLA", orden)
    assert correr(lista(tmp_path)) == 1
    assert not (registro.casa / "salidas").exists()


def test_se_comprueba_lo_que_queda_en_el_registro(registro: Registro, tmp_path: Path) -> None:
    assert correr(lista(tmp_path)) == 0
    _, _, digest = registro.salidas()["imagen"].partition("@")
    piezas = {manifiesto["digest"] for manifiesto in registro.leer(digest)["manifests"]}
    assert publicar.piezas(DESTINO, digest) == piezas
    indice = registro.casa / digest
    indice.write_text(json.dumps({"manifests": []}), encoding="utf-8")
    with pytest.raises(ImagenError, match="el registro contesta otra cosa"):
        publicar.piezas(DESTINO, digest)
