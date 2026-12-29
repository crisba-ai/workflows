"""Que se pregunta de una imagen, que para un PR y con que se compara (acciones/imagen).

Docker y osv-scanner son de mentira (docker_de_mentira.py): que los de verdad encuentran los
problemas lo comprueba test_contenedores.py.
"""

import io
import json
import os
import sys
import tarfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import imagen
import pytest
from ayudas import RAIZ, git, repo_con
from dependencias import Problema

ZLIB = ("Debian:13", "zlib", "1:1.3-1")
OPENSSL = ("Debian:13", "openssl", "3.5.0-1")
VULNERABLES = {
    "openssl 3.5.0-1": [
        {"id": "DSA-1", "gravedad": "7.5", "arreglos": ["3.5.9-1"]},
        {"id": "DSA-2", "gravedad": "9.8", "arreglos": ["3.5.10-1"]},
    ],
    "openssl 3.5.4-1": [{"id": "DSA-2", "gravedad": "9.8", "arreglos": ["3.5.10-1"]}],
    "zlib 1:1.3-1": [{"id": "CVE-1", "gravedad": "5.0"}, {"id": "CVE-2", "gravedad": "4.0"}],
    "python 3.14.2": [
        {"id": "BIT-1", "arreglos": ["3.13.12", "3.14.11"]},
        {"id": "BIT-2", "arreglos": ["3.15.0"]},
    ],
}
LOCK = """version = 1

[[package]]
name = "proyecto-secreto"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "de-la-empresa"
version = "1.0"
source = { registry = "https://pypi.example.invalid/simple" }

[[package]]
name = "ruamel-yaml"
version = "0.18.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "pip"
version = "26.0"
source = { registry = "https://pypi.org/simple" }
"""


def lleva(*os_: tuple[str, str, str], **mas: Any) -> str:  # noqa: ANN401
    """Una imagen con esos paquetes del sistema."""
    return json.dumps({"os": os_, **mas})


def patchlevel(version: str) -> str:
    """La cabecera con la que cada Python dice su version."""
    return f'/* Version as a string */\n#define PY_VERSION              "{version}"\n'


@dataclass
class Taller:
    """Un docker de mentira, y lo que se le ha pedido."""

    casa: Path

    def ordenes(self, que: str) -> list[dict[str, Any]]:
        """Lo apuntado de una clase: ``build``, ``image`` o ``source``."""
        apuntes = self.casa / "ordenes.jsonl"
        lineas = apuntes.read_text(encoding="utf-8").splitlines() if apuntes.exists() else []
        return [orden for orden in map(json.loads, lineas) if que in orden["argumentos"]]

    def preguntado(self) -> list[set[tuple[str, str, str]]]:
        """Los paquetes de cada lista que ha salido fuera."""
        return [
            {tuple(p["package"].values()) for p in json.loads(ve)["results"][0]["packages"]}
            for ve in (orden["ve"][imagen.LISTA] for orden in self.ordenes("source"))
        ]


@pytest.fixture
def taller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Taller:
    """El docker de mentira, delante en el PATH."""
    casa, binarios = tmp_path / "docker", tmp_path / "bin"
    casa.mkdir()
    binarios.mkdir()
    (casa / "vulnerables.json").write_text(json.dumps(VULNERABLES), encoding="utf-8")
    programa = binarios / "docker"
    guion = RAIZ / "tests/docker_de_mentira.py"
    programa.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{guion}" "$@"\n', "utf-8")
    programa.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binarios}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DOCKER_DE_MENTIRA", str(casa))
    # Los commits de prueba no pueden depender de la configuracion de quien la corre.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    return Taller(casa)


Correr = Callable[..., int]


@pytest.fixture
def correr(taller: Taller, monkeypatch: pytest.MonkeyPatch) -> Correr:
    """Construye la imagen de una carpeta y la mira, como la accion."""

    def _correr(carpeta: Path) -> int:
        monkeypatch.chdir(carpeta)
        origen = (carpeta / "imagen.json").read_text(encoding="utf-8")
        (taller.casa / "imagen_ci.json").write_text(origen, encoding="utf-8")
        return imagen.main(["imagen:ci", "cpu"])

    return _correr


def cambiar(repo: Path, archivos: dict[str, str]) -> None:
    """Otro commit en el repo."""
    for ruta, contenido in archivos.items():
        (repo / ruta).write_text(contenido, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "dos")


# ---------------------------------------------------------------- que sale fuera


def test_solo_sale_lo_que_no_es_del_proyecto(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    artefactos = [
        ("PyPI", "proyecto_secreto", "0.1.0"),
        ("PyPI", "de-la-empresa", "2.0"),  # otra version de algo privado sigue siendo privado
        ("PyPI", "Ruamel.YAML", "0.18.0"),
        ("PyPI", "pip", "26.3"),  # la del lock es otra: esta es la que trae Python
        ("npm", "interfaz-secreta", "1.0.0"),
    ]
    contenido = lleva(
        ZLIB,
        artifact=artefactos,
        capas=[{"python/include/python3.14/patchlevel.h": patchlevel("3.14.11")}],
    )
    repo = repo_con(tmp_path / "repo", {"imagen.json": contenido, "uv.lock": LOCK})
    assert correr(repo) == 0
    assert taller.preguntado() == [
        {ZLIB, ("PyPI", "pip", "26.3"), ("Bitnami", "python", "3.14.11")}
    ]
    dicho = capsys.readouterr().out
    assert "::notice file=Dockerfile,title=Imagen::" in dicho
    assert "sin mirar, por si su nombre es privado: npm (1)" in dicho


def test_el_que_ve_la_imagen_no_tiene_red_y_el_que_tiene_red_no_la_ve(
    correr: Correr, taller: Taller, tmp_path: Path
) -> None:
    assert correr(repo_con(tmp_path / "repo", {"imagen.json": lleva(ZLIB)})) == 0
    [lee], [pregunta] = taller.ordenes("image"), taller.ordenes("source")
    assert not lee["con_red"]
    assert lee["ve"].keys() == {imagen.ARCHIVO}
    assert pregunta["con_red"]
    assert pregunta["ve"].keys() == {imagen.LISTA}
    # Ni por las licencias: un sistema operativo las lleva de todas.
    assert "--licenses" not in str(pregunta["argumentos"])
    assert "GH_TOKEN" not in str(taller.ordenes("run"))


def test_sin_uv_lock_lo_de_pypi_no_se_pregunta(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # No hay forma de saber cual de esos nombres es del proyecto.
    contenido = lleva(ZLIB, artifact=[("PyPI", "proyecto-secreto", "0.1.0")])
    assert correr(repo_con(tmp_path / "repo", {"imagen.json": contenido})) == 0
    assert taller.preguntado() == [{ZLIB}]
    assert "sin mirar, por si su nombre es privado: PyPI (1)" in capsys.readouterr().out


# ---------------------------------------------------------------- que Python lleva


def guardar(destino: Path, *capas: dict[str, str]) -> Path:
    """Una imagen como la deja ``docker save``, con esas capas."""
    with tarfile.open(destino, "w") as archivo:

        def meter(tar: tarfile.TarFile, nombre: str, contenido: bytes) -> None:
            ficha = tarfile.TarInfo(nombre)
            ficha.size = len(contenido)
            tar.addfile(ficha, io.BytesIO(contenido))

        for numero, capa in enumerate(capas):
            datos = io.BytesIO()
            # Docker las guarda sin comprimir; otros programas, comprimidas.
            with tarfile.open(fileobj=datos, mode="w:gz" if numero % 2 else "w") as dentro:
                for nombre, contenido in capa.items():
                    meter(dentro, nombre, contenido.encode())
            meter(archivo, f"capa{numero}", datos.getvalue())
        manifiesto = [{"Layers": [f"capa{numero}" for numero in range(len(capas))]}]
        meter(archivo, "manifest.json", json.dumps(manifiesto).encode())
    return destino


def test_que_python_lleva_una_imagen(tmp_path: Path) -> None:
    de_uv = "python/cpython-3.14.10-linux-aarch64-gnu/include/python3.14/patchlevel.h"
    encontrados = imagen.pythons(
        guardar(
            tmp_path / "imagen.tar",
            {
                de_uv: patchlevel("3.14.2"),
                "./usr/local/include/python3.13t/patchlevel.h": patchlevel("3.13.9+"),
                # El de Debian: lo arreglan sin cambiarle este numero.
                "usr/include/python3.13/patchlevel.h": patchlevel("3.13.5"),
                "src/patchlevel.h": patchlevel("3.1.0"),
            },
            {de_uv: patchlevel("3.14.10")},
        )
    )
    assert encontrados == {"3.14.10", "3.13.9"}
    assert imagen.pythons(guardar(tmp_path / "sin.tar", {"etc/os-release": "ID=debian\n"})) == set()


# ---------------------------------------------------------------- que para un PR


def test_una_vulnerabilidad_que_trae_el_pr(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_con(tmp_path / "repo", {"imagen.json": lleva(ZLIB)})
    cambiar(repo, {"imagen.json": lleva(ZLIB, OPENSSL)})
    assert correr(repo) == 1
    dicho = capsys.readouterr().out
    # Una linea por paquete: las dos se arreglan con la misma version.
    assert (
        "::error file=Dockerfile,title=Imagen::Dockerfile: openssl 3.5.0-1: 2 vulnerabilidades, "
        "arregladas todas en 3.5.10-1. La peor, https://osv.dev/DSA-2, gravedad 9.8 de 10\n"
    ) in dicho
    assert dicho.count("::error") == 1
    assert "Sin arreglo publicado todavia: zlib (2)" in dicho
    assert "::warning" not in dicho
    [construida] = taller.ordenes("build")
    assert construida["argumentos"][:5] == ["build", "--target", "cpu", "--tag", "imagen:ci-antes"]
    # Lo que se usa para comparar no se queda en el repo.
    assert git(repo, "worktree", "list").count("\n") == 0


def test_lo_que_ya_estaba_avisa_y_no_para(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_con(tmp_path / "repo", {"imagen.json": lleva(OPENSSL)})
    # Una version mas nueva que aun tiene una de las dos: no la trae este cambio.
    cambiar(repo, {"imagen.json": lleva(("Debian:13", "openssl", "3.5.4-1"))})
    assert correr(repo) == 0
    dicho = capsys.readouterr().out
    assert "::warning file=Dockerfile,title=Imagen::Dockerfile: openssl 3.5.4-1: " in dicho
    assert "arreglado en 3.5.10-1. Ya estaba en main: no para este cambio" in dicho
    assert "::error" not in dicho


def test_sin_nada_que_arreglar_no_se_construye_la_de_antes(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_con(tmp_path / "repo", {"a.txt": "a"})
    cambiar(repo, {"imagen.json": lleva(ZLIB)})
    assert correr(repo) == 0
    assert taller.ordenes("build") == []
    dicho = capsys.readouterr().out
    assert "Sin arreglo publicado todavia: zlib (2)" in dicho
    assert "::" not in dicho


def test_de_python_solo_vale_el_arreglo_de_su_serie(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capa = {"python/include/python3.14/patchlevel.h": patchlevel("3.14.2")}
    repo = repo_con(tmp_path / "repo", {"imagen.json": lleva()})
    cambiar(repo, {"imagen.json": lleva(capas=[capa])})
    assert correr(repo) == 1
    dicho = capsys.readouterr().out
    assert "python 3.14.2: https://osv.dev/BIT-1; arreglado en 3.14.11\n" in dicho
    assert "Sin arreglo publicado todavia: python (1)" in dicho


def test_el_primer_commit_solo_avisa(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert correr(repo_con(tmp_path / "repo", {"imagen.json": lleva(OPENSSL)})) == 0
    assert "Es el primer commit: no para este cambio" in capsys.readouterr().out
    assert taller.ordenes("build") == []


@pytest.mark.parametrize("antes", [{"a.txt": "a"}, {"imagen.json": lleva(rara=True)}])
def test_si_no_hay_con_que_comparar_todo_cuenta(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str], antes: dict[str, str]
) -> None:
    # No se puede construir, o no se puede leer.
    repo = repo_con(tmp_path / "repo", antes)
    cambiar(repo, {"imagen.json": lleva(OPENSSL)})
    assert correr(repo) == 1
    dicho = capsys.readouterr().out
    assert "todo cuenta como nuevo" in dicho
    assert "::error" in dicho


def test_un_proyecto_en_una_carpeta(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "repo"
    repo_con(repo, {"servicio/imagen.json": lleva(OPENSSL), "servicio/uv.lock": LOCK})
    cambiar(repo, {"servicio/a.txt": "a"})
    assert correr(repo / "servicio") == 0
    assert "::warning file=servicio/Dockerfile,title=Imagen::" in capsys.readouterr().out
    [construida] = taller.ordenes("build")
    assert construida["argumentos"][-1].endswith("/servicio")


# ---------------------------------------------------------------- las excepciones


def test_una_excepcion_entera_llega_a_la_herramienta(
    correr: Correr, taller: Taller, tmp_path: Path
) -> None:
    excepcion = (
        '[[IgnoredVulns]]\nid = "DSA-2"\neffectiveUntil = 2099-01-01\nreason = "Una prueba."\n'
    )
    archivos = {"imagen.json": lleva(OPENSSL), "osv-scanner.toml": excepcion}
    repo = repo_con(tmp_path / "repo", archivos)
    cambiar(repo, {"a.txt": "a"})
    correr(repo)
    ahora, antes = taller.ordenes("source")
    assert ahora["ve"]["osv-scanner.toml"] == excepcion
    # Lo de antes se mira sin ellas: si no, al quitar una pareceria que lo trae este cambio.
    assert "osv-scanner.toml" not in antes["ve"]


def test_una_excepcion_a_medias_no_vale(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    archivos = {"imagen.json": lleva(ZLIB), "osv-scanner.toml": '[[IgnoredVulns]]\nid = "X"\n'}
    assert correr(repo_con(tmp_path / "repo", archivos)) == 1
    dicho = capsys.readouterr().out
    assert "X: falta el motivo" in dicho
    assert "effectiveUntil" in dicho


# ---------------------------------------------------------------- no pude mirar no es "nada"


def test_una_imagen_que_no_se_entiende_no_pasa_por_buena(
    correr: Correr, taller: Taller, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert correr(repo_con(tmp_path / "repo", {"imagen.json": lleva(ZLIB, rara=True)})) == 2
    assert "::error file=Dockerfile" in capsys.readouterr().out
    assert taller.ordenes("source") == []


def test_sin_el_commit_anterior_no_pasa_por_buena(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entero = repo_con(tmp_path / "entero", {"imagen.json": lleva(OPENSSL)})
    cambiar(entero, {"a.txt": "a"})
    for fondo, codigo in (("1", 2), ("2", 0)):
        corto = tmp_path / f"corto{fondo}"
        git(tmp_path, "clone", "-q", "--depth", fondo, f"file://{entero}", str(corto))
        assert correr(corto) == codigo
        assert ("fetch-depth: 2" in capsys.readouterr().out) == (codigo == 2)


def test_de_cada_paquete_se_dice_como_se_arreglan_todas() -> None:
    def problema(paquete: str, clave: str, gravedad: float, *arreglos: str) -> Problema:
        return Problema(paquete, "1.0", frozenset([clave]), clave, arreglos, gravedad)

    assert imagen.por_paquete(
        [
            problema("b", "uno", 9.1, "1.9"),
            problema("a", "tres", 1.0, "1.2"),
            problema("b", "dos", 3.0, "1.2", "1.10"),
        ]
    ) == [
        "a 1.0: tres; arreglado en 1.2",
        "b 1.0: 2 vulnerabilidades, arregladas todas en 1.10. La peor, uno",
    ]
