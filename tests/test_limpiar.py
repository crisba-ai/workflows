"""Que se borra de GHCR y que no se toca (acciones/limpiar)."""

import datetime as dt
from pathlib import Path
from typing import Any

import limpiar
import pytest
from fabrica import Registro
from publicar import Version
from test_publicar import DESTINO, correr, lista

HOY = dt.datetime.now(dt.UTC)


def hace(dias: float) -> dt.datetime:
    """Una fecha."""
    return HOY - dt.timedelta(days=dias)


class Paquete:
    """Un paquete de GHCR inventado: imagenes con dos piezas cada una, y piezas sueltas."""

    def __init__(self) -> None:
        self.versiones: list[Version] = []

    def pieza(self, nombre: str, dias: float, *etiquetas: str) -> None:
        """Anade una version."""
        numero = len(self.versiones) + 1
        self.versiones.append(Version(numero, nombre, hace(dias), frozenset(etiquetas)))

    def imagen(self, nombre: str, dias: float, *etiquetas: str) -> None:
        """Anade una imagen y sus dos piezas."""
        for pieza in ("x", "y"):
            self.pieza(f"{nombre}/{pieza}", dias)
        self.pieza(nombre, dias, *etiquetas)

    def sobran(self, dias: float = 30, ultimas: int = 0) -> list[str]:
        """Lo que se borraria."""

        def piezas(digest: str) -> set[str]:
            return {f"{digest}/x", f"{digest}/y"}

        return [v.digest for v in limpiar.sobran(self.versiones, piezas, hace(dias), ultimas)]


def commit(numero: int) -> str:
    """Un commit inventado."""
    return f"{numero:040x}"


def test_se_borra_lo_viejo_con_sus_piezas_y_por_orden() -> None:
    paquete = Paquete()
    paquete.imagen("nueva", 29, commit(1))
    paquete.imagen("vieja", 31, commit(2))
    paquete.pieza("suelta", 90)
    paquete.pieza("suelta de hoy", 0)
    # Primero la imagen: si se corta ahi, lo que queda son piezas sueltas, y no una rota.
    assert paquete.sobran() == ["vieja", "vieja/x", "vieja/y", "suelta"]


def test_las_ultimas_se_quedan_tengan_la_edad_que_tengan() -> None:
    paquete = Paquete()
    for numero in (3, 1, 2):
        paquete.imagen(f"de hace {numero} anos", 365 * numero, commit(numero))
    assert paquete.sobran(ultimas=2) == [
        "de hace 3 anos",
        "de hace 3 anos/x",
        "de hace 3 anos/y",
    ]
    assert paquete.sobran(ultimas=3) == []


@pytest.mark.parametrize("etiqueta", ["v1.0.0", "produccion", commit(1)[:7], commit(1) + "0"])
def test_lo_que_lleva_otra_etiqueta_no_se_toca(etiqueta: str) -> None:
    paquete = Paquete()
    paquete.imagen("en uso", 400, commit(1), etiqueta)
    paquete.imagen("otra", 400, commit(2))
    assert paquete.sobran() == ["otra", "otra/x", "otra/y"]


def test_una_pieza_que_usan_dos_imagenes_se_queda() -> None:
    paquete = Paquete()
    paquete.pieza("comun", 90)
    paquete.pieza("nueva", 1, commit(1))
    paquete.pieza("vieja", 90, commit(2))
    sobran = limpiar.sobran(paquete.versiones, lambda _: {"comun"}, hace(30), 0)
    assert [version.digest for version in sobran] == ["vieja"]


# ---------------------------------------------------------------- con el registro entero


def envejecer(registro: Registro, dias: int) -> None:
    """Todo lo que hay publicado tiene esos dias mas."""
    versiones: list[dict[str, Any]] = registro.versiones(DESTINO)
    for version in versiones:
        fecha = dt.datetime.fromisoformat(version["created_at"]) - dt.timedelta(days=dias)
        version["created_at"] = fecha.strftime("%Y-%m-%dT%H:%M:%SZ")
    registro.poner(DESTINO, versiones)


def etiquetas(registro: Registro) -> set[str]:
    """Los commits que tienen imagen."""
    return {
        etiqueta
        for version in registro.versiones(DESTINO)
        for etiqueta in version["metadata"]["container"]["tags"]
    }


def publicar_tres(registro: Registro, tmp_path: Path) -> None:
    """Tres commits, con veinte dias entre uno y otro.

    La imagen de los tres es la misma y solo cambian sus certificados: once piezas.
    """
    for numero in (1, 2, 3):
        envejecer(registro, 20)
        assert correr(lista(tmp_path / commit(numero), commit(numero)), commit=commit(numero)) == 0
    assert len(registro.versiones(DESTINO)) == 11


def test_lo_que_queda_sigue_entero(
    registro: Registro, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    publicar_tres(registro, tmp_path)
    # El primero es de hace cuarenta dias, pero esta entre los diez ultimos.
    assert limpiar.main([DESTINO]) == 0
    assert "0 de 11 versiones borradas" in capsys.readouterr().out
    assert limpiar.main(["--ultimas", "1", DESTINO]) == 0
    assert "3 de 11 versiones borradas" in capsys.readouterr().out
    assert etiquetas(registro) == {commit(2), commit(3)}
    quedan = {version["name"] for version in registro.versiones(DESTINO)}
    usadas = set()
    for version in registro.versiones(DESTINO):
        if version["metadata"]["container"]["tags"]:
            piezas = {m["digest"] for m in registro.leer(version["name"])["manifests"]}
            assert len(piezas) == 4
            usadas |= piezas | {version["name"]}
    assert quedan == usadas


@pytest.mark.parametrize("orden", ["docker login", "gh api", "imagetools inspect"])
def test_si_no_se_sabe_que_se_queda_no_se_borra(
    registro: Registro, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orden: str
) -> None:
    publicar_tres(registro, tmp_path)
    monkeypatch.setenv("FALLA", orden)
    assert limpiar.main(["--ultimas", "1", DESTINO]) == 1
    assert not registro.ordenes("--method DELETE")


def test_no_ver_nada_no_es_que_no_sobre_nada(
    registro: Registro, capsys: pytest.CaptureFixture[str]
) -> None:
    assert limpiar.main([DESTINO]) == 1
    assert registro.ordenes("gh api")
    assert "::error title=Limpiar::GitHub no ensena nada publicado" in capsys.readouterr().out


@pytest.mark.parametrize(
    "caso",
    [
        ("403", "GitHub no contesta a users/duena"),
        # A quien no deja borrar, GitHub tambien le puede decir que no existe.
        ("404", "GitHub no deja borrar sha256:"),
    ],
)
def test_si_no_deja_borrar_se_dice(
    registro: Registro,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caso: tuple[str, str],
) -> None:
    codigo, aviso = caso
    publicar_tres(registro, tmp_path)
    monkeypatch.setenv("FALLA", "--method DELETE")
    monkeypatch.setenv("CODIGO", codigo)
    assert limpiar.main(["--ultimas", "1", DESTINO]) == 1
    dicho = capsys.readouterr().out
    assert f"::error title=Limpiar::{aviso}" in dicho
    assert "borrada" not in dicho
    assert len(registro.versiones(DESTINO)) == 11


@pytest.mark.parametrize("como_queda", [[], [{"deleted_at": "2026-12-29T19:12:00Z"}]])
def test_la_que_acaba_de_borrar_otra_carrera_no_cuenta_ni_es_un_error(
    registro: Registro,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    como_queda: list[dict[str, str]],
) -> None:
    publicar_tres(registro, tmp_path)
    sobran = limpiar.sobran

    def sobran_y_otra_borra_la_primera(*args: Any) -> list[Version]:  # noqa: ANN401 -- las suyas
        viejas = sobran(*args)
        quedan: list[dict[str, Any]] = []
        for version in registro.versiones(DESTINO):
            suya = version["id"] == viejas[0].id
            quedan += [version | mas for mas in como_queda] if suya else [version]
        registro.poner(DESTINO, quedan)
        return viejas

    monkeypatch.setattr(limpiar, "sobran", sobran_y_otra_borra_la_primera)
    assert limpiar.main(["--ultimas", "1", DESTINO]) == 0
    dicho = capsys.readouterr().out
    assert dicho.count("ya no estaba, del ") == 1
    assert dicho.count("borrada, del ") == 2
    assert "2 de 11 versiones borradas" in dicho
