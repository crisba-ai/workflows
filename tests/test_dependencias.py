"""Que sale fuera, que para un PR y que excepciones valen (acciones/dependencias).

osv-scanner es de mentira: contesta lo que cada prueba le dice. Que el de verdad
encuentra los problemas lo comprueba test_contenedores.py.
"""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import dependencias
import pytest
from ayudas import Lanzador, git, repo_con

PYPI = '{ registry = "https://pypi.org/simple" }'
PROPIO = '{ editable = "." }'
AVISO = "GHSA-aaaa-bbbb-cccc"
BSD = "License :: OSI Approved :: BSD License"
GPL = "License :: OSI Approved :: GNU General Public License v3 (GPLv3)"
Correr = Callable[..., int]


def lock(*paquetes: tuple[str, str, str]) -> str:
    """Un uv.lock con esos paquetes: nombre, version y origen."""
    cabecera = 'version = 1\nrevision = 3\nrequires-python = ">=3.12"\n'
    return cabecera + "".join(
        f'\n[[package]]\nname = "{nombre}"\nversion = "{version}"\nsource = {origen}\n'
        for nombre, version, origen in paquetes
    )


def visto(nombre: str, version: str, **datos: Any) -> dict[str, Any]:  # noqa: ANN401
    """Un paquete, como sale en el informe de osv-scanner."""
    return {"package": {"name": nombre, "version": version, "ecosystem": "PyPI"}, **datos}


def con_aviso(nombre: str, version: str, *arreglado: str) -> dict[str, Any]:
    """Un paquete con una vulnerabilidad, arreglada en esas versiones."""
    eventos = [{"introduced": "0"}, *({"fixed": version} for version in arreglado)]
    rango = {"type": "ECOSYSTEM", "events": eventos}
    afectado = {"package": {"name": nombre.capitalize(), "ecosystem": "PyPI"}, "ranges": [rango]}
    return visto(
        nombre,
        version,
        groups=[{"ids": ["PYSEC-2026-1", AVISO], "aliases": ["CVE-2026-1"], "max_severity": "8.6"}],
        vulnerabilities=[{"id": AVISO, "affected": [afectado]}],
    )


@pytest.fixture
def correr(lanzar: Lanzador, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Correr:
    """Corre dependencias.py en un repo, con lo que contesta osv-scanner para cada lock."""

    def _correr(
        repo: Path,
        ahora: list[dict[str, Any]],
        antes: list[dict[str, Any]] | None = None,
        salida: int = 0,
        etiquetas: tuple[str, ...] | None = (),
    ) -> int:
        resultados = [{"source": {"path": "/repo/ahora/uv.lock"}, "packages": ahora}]
        if antes is not None:
            resultados.append({"source": {"path": "/repo/antes/uv.lock"}, "packages": antes})
        respuesta = tmp_path / "respuesta.json"
        respuesta.write_text(json.dumps({"results": resultados}), encoding="utf-8")
        monkeypatch.chdir(repo)
        monkeypatch.setenv("PATH", f"{lanzar.binarios}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("APUNTES", str(lanzar.apuntes))
        monkeypatch.setenv("RESPUESTA", str(respuesta))
        monkeypatch.setenv("SALIDA", str(salida))
        monkeypatch.setattr(dependencias, "ESPERA", 0)
        if etiquetas is not None:  # las de licencia de cualquier paquete, en PyPI
            ficha = {"info": {"classifiers": etiquetas}}
            (tmp_path / "ficha.json").write_text(json.dumps(ficha), encoding="utf-8")
        monkeypatch.setattr(dependencias, "FICHA", f"file://{tmp_path}/ficha.json")
        return dependencias.main()

    return _correr


def cambiar(repo: Path, archivos: dict[str, str]) -> None:
    """Otro commit en el repo."""
    for ruta, contenido in archivos.items():
        (repo / ruta).write_text(contenido, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "dos")


# ---------------------------------------------------------------- que sale fuera


def test_el_nombre_de_lo_propio_no_sale(
    correr: Correr, lanzar: Lanzador, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    texto = lock(
        ("jinja2", "3.1.6", PYPI),
        ("proyecto-secreto", "0.1.0", PROPIO),
        ("otra-carpeta", "0.1.0", '{ directory = "../otra" }'),
        ("de-git", "1.0", '{ git = "https://example.invalid/de-git?rev=main#abc" }'),
        ("de-la-empresa", "1.0", '{ registry = "https://pypi.example.invalid/simple" }'),
    )
    repo = repo_con(tmp_path / "repo", {"uv.lock": texto, "codigo.py": "secreto = 1\n"})
    assert correr(repo, [visto("jinja2", "3.1.6")]) == 0
    [orden] = lanzar.ordenes()
    visible = lanzar.apuntes / "0.repo"
    todo = "\n".join(a.read_text(encoding="utf-8") for a in visible.rglob("*") if a.is_file())
    assert "jinja2" in todo
    for privado in ("proyecto-secreto", "otra-carpeta", "de-git", "de-la-empresa", "secreto = 1"):
        assert privado not in todo + "\n".join(orden)
    # El contenedor ve la carpeta temporal, y nada del repo ni del token.
    assert f"{repo}:/repo:ro" not in orden
    assert "GH_TOKEN" not in orden
    assert "sin mirar, no vienen de PyPI: de-git, de-la-empresa" in capsys.readouterr().out


def test_sin_lock_no_se_pregunta_nada(
    correr: Correr, lanzar: Lanzador, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_con(tmp_path / "repo", {"a.txt": "a"})
    # Uno que no esta en git (el de un entorno, o el de otro repo dentro) no cuenta.
    (repo / "uv.lock").write_text(lock(("jinja2", "3.1.6", PYPI)), encoding="utf-8")
    assert correr(repo, []) == 0
    assert lanzar.ordenes() == []
    assert "no tiene ningun uv.lock" in capsys.readouterr().out


def test_un_proyecto_sin_dependencias(correr: Correr, lanzar: Lanzador, tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("mio", "0.1.0", PROPIO))})
    assert correr(repo, []) == 0
    assert lanzar.ordenes() == []


# ---------------------------------------------------------------- que para un PR


def test_una_vulnerabilidad_que_trae_el_pr(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("mio", "0.1.0", PROPIO))})
    cambiar(repo, {"uv.lock": lock(("jinja2", "2.4.1", PYPI))})
    assert correr(repo, [con_aviso("jinja2", "2.4.1", "2.10.1", "2.8.1")], salida=1) == 1
    dicho = capsys.readouterr().out
    assert (
        "::error file=uv.lock,title=Dependencias::uv.lock: jinja2 2.4.1: "
        f"https://osv.dev/{AVISO}, gravedad 8.6 de 10; arreglado en 2.8.1, 2.10.1"
    ) in dicho
    assert "#excepciones" in dicho


def test_lo_que_ya_estaba_avisa_y_no_para(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Una version nueva del mismo paquete, que sigue teniendo la misma: tampoco la trae el PR.
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("jinja2", "2.4.1", PYPI))})
    cambiar(repo, {"uv.lock": lock(("jinja2", "2.5.0", PYPI))})
    ahora, antes = [con_aviso("jinja2", "2.5.0")], [con_aviso("jinja2", "2.4.1")]
    assert correr(repo, ahora, antes, salida=1) == 0
    dicho = capsys.readouterr().out
    assert "::warning file=uv.lock" in dicho
    assert "sin arreglo. Ya estaba en main" in dicho
    assert "::error" not in dicho


def test_la_misma_vulnerabilidad_en_otro_paquete_si_para(correr: Correr, tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("jinja2", "2.4.1", PYPI))})
    cambiar(repo, {"uv.lock": lock(("jinja2", "2.4.1", PYPI), ("otro", "1.0", PYPI))})
    ahora = [con_aviso("jinja2", "2.4.1"), con_aviso("otro", "1.0")]
    assert correr(repo, ahora, [con_aviso("jinja2", "2.4.1")], salida=1) == 1


def test_el_arreglo_de_otro_sistema_no_vale() -> None:
    def rango(tipo: str, version: str) -> dict[str, Any]:
        return {"type": tipo, "events": [{"introduced": "0"}, {"fixed": version}]}

    afectados = [
        ("Debian:12", rango("ECOSYSTEM", "3.0.17-1")),
        ("Debian:13", rango("ECOSYSTEM", "3.5.4-1")),
        ("Debian:13", rango("GIT", "0123abc")),  # un commit no es una version
        ("Ubuntu:24.04:LTS", rango("ECOSYSTEM", "3.0.13-0ubuntu3.7")),
        ("Ubuntu:Pro:24.04:LTS", rango("ECOSYSTEM", "3.0.13-0ubuntu3.7+esm1")),
        ("Alpine:v3.22", rango("ECOSYSTEM", "3.5.0-r1")),
    ]
    aviso = {
        "id": "CVE-1",
        "affected": [
            {"package": {"name": "openssl", "ecosystem": sistema}, "ranges": [suyo]}
            for sistema, suyo in afectados
        ],
    }
    for sistema, arreglos in (
        ("Debian:13", ("3.5.4-1",)),
        ("Ubuntu:24.04", ("3.0.13-0ubuntu3.7",)),  # el aviso dice algo mas que el paquete
        ("Alpine:v3.2", ()),
    ):
        paquete = {
            "package": {"name": "openssl", "version": "1", "ecosystem": sistema},
            "groups": [{"ids": ["CVE-1"], "aliases": None, "max_severity": ""}],
            "vulnerabilities": [aviso],
        }
        [problema] = dependencias.problemas_de([paquete])
        assert problema.arreglos == arreglos, sistema
        assert str(problema).endswith("sin arreglo") == (not arreglos)


def test_el_enlace_es_el_nombre_que_mas_ayuda() -> None:
    def enlace(*ids: str) -> str:
        paquete = visto("a", "1", groups=[{"ids": [ids[0]], "aliases": ids[1:]}])
        return dependencias.problemas_de([paquete])[0].detalle.removeprefix("https://osv.dev/")

    assert enlace("PYSEC-1", "CVE-1", "GHSA-1") == "GHSA-1"
    assert enlace("BIT-python-1", "CVE-1") == "CVE-1"
    assert enlace("DSA-1") == "DSA-1"


@pytest.mark.parametrize(
    ("licencia", "dicho"),
    [
        ("GPL-3.0-only", "licencia GPL-3.0-only, que no esta entre las permitidas"),
        ("UNKNOWN", "deps.dev no sabe su licencia"),
        ("non-standard", "deps.dev no reconoce su licencia"),
    ],
)
def test_una_licencia_que_no_se_permite(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str], licencia: str, dicho: str
) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("raro", "1.0", PYPI))})
    ahora = [visto("raro", "1.0", license_violations=[licencia])]
    assert correr(repo, ahora, salida=1) == 1
    assert f"uv.lock: raro 1.0: {dicho}" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("licencia", "etiquetas", "para"),
    [
        # A deps.dev no le basta con "BSD License", porque hay varias; las dos de la OSI valen.
        ("non-standard", (BSD, "Topic :: Utilities"), 0),
        ("non-standard", (BSD, GPL), 1),
        ("non-standard", (GPL,), 1),
        ("GPL-3.0-only", (BSD,), 1),
    ],
)
def test_una_bsd_que_no_dice_cual(
    correr: Correr, tmp_path: Path, licencia: str, etiquetas: tuple[str, ...], para: int
) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("raro", "1.0", PYPI))})
    ahora = [visto("raro", "1.0", license_violations=[licencia])]
    assert correr(repo, ahora, salida=1, etiquetas=etiquetas) == para


# ---------------------------------------------------------------- las excepciones


@pytest.mark.parametrize(
    ("excepcion", "falta"),
    [
        (f'[[IgnoredVulns]]\nid = "{AVISO}"\neffectiveUntil = 2027-03-01', "falta el motivo"),
        (f'[[IgnoredVulns]]\nid = "{AVISO}"\nreason = "no se usa"', "le falta hasta cuando"),
        ('[[PackageOverrides]]\nignore = true\nreason = "todo"', "nombra un solo paquete"),
        (
            '[[PackageOverrides]]\nname = ".*"\nnameIsRegex = true\nreason = "todo"',
            "nombra un solo paquete",
        ),
        (
            '[[PackageOverrides]]\nname = "x"\nvulnerability.ignore = true\nreason = "no se usa"',
            "le falta hasta cuando",
        ),
        ('[[PackageOverrides]]\nname = "x"\nlicense.override = ["MIT"]', "falta el motivo"),
        ('GoVersionOverride = "1.27"', "no es una excepcion"),
    ],
)
def test_una_excepcion_a_medias_no_vale(
    correr: Correr,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    excepcion: str,
    falta: str,
) -> None:
    archivos = {"uv.lock": lock(("x", "1.0", PYPI)), "osv-scanner.toml": excepcion + "\n"}
    assert correr(repo_con(tmp_path / "repo", archivos), [visto("x", "1.0")]) == 1
    dicho = capsys.readouterr().out
    assert "::error file=osv-scanner.toml" in dicho
    assert falta in dicho


def test_una_excepcion_entera_llega_a_la_herramienta(
    correr: Correr, lanzar: Lanzador, tmp_path: Path
) -> None:
    excepciones = (
        f'[[IgnoredVulns]]\nid = "{AVISO}"\neffectiveUntil = 2027-03-01\nreason = "no se usa"\n\n'
        '[[PackageOverrides]]\nname = "x"\nlicense.override = ["MIT"]\nreason = "su LICENSE"\n'
    )
    antes = {"uv.lock": lock(("y", "1.0", PYPI)), "osv-scanner.toml": excepciones}
    repo = repo_con(tmp_path / "repo", antes)
    cambiar(repo, {"uv.lock": lock(("x", "1.0", PYPI))})
    assert correr(repo, [visto("x", "1.0")], [visto("y", "1.0")]) == 0
    visible = lanzar.apuntes / "0.repo"
    assert (visible / "ahora/osv-scanner.toml").read_text(encoding="utf-8") == excepciones
    # De lo de antes interesa todo lo que habia, tambien lo que esta exceptuado.
    assert not (visible / "antes/osv-scanner.toml").exists()


# ---------------------------------------------------------------- si no se puede mirar


@pytest.mark.parametrize("salida", [127, 128, 2])
def test_si_no_contesta_no_pasa_por_bueno(
    correr: Correr,
    lanzar: Lanzador,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    salida: int,
) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("x", "1.0", PYPI))})
    # Con 127 contesta igual su JSON, sin problemas: es lo que hace sin red.
    assert correr(repo, [visto("x", "1.0")], salida=salida) == 2
    assert len(lanzar.ordenes()) == dependencias.INTENTOS
    assert "no pudo mirar las dependencias" in capsys.readouterr().out


def test_si_pypi_no_contesta_no_pasa_por_bueno(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": lock(("raro", "1.0", PYPI))})
    ahora = [visto("raro", "1.0", license_violations=["non-standard"])]
    assert correr(repo, ahora, salida=1, etiquetas=None) == 2
    assert "PyPI no dice la licencia de raro" in capsys.readouterr().out


def test_un_paquete_que_la_herramienta_no_ve(
    correr: Correr, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dos = lock(("x", "1.0", PYPI), ("y", "2.0", PYPI))
    assert correr(repo_con(tmp_path / "repo", {"uv.lock": dos}), [visto("x", "1.0")]) == 2
    assert "no ha visto 1 de los 2 paquetes: y" in capsys.readouterr().out


def test_un_lock_escrito_de_otra_forma(
    correr: Correr, lanzar: Lanzador, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raro = 'version = 9\npackage = [{ name = "x", version = "1.0" }]\n'
    assert correr(repo_con(tmp_path / "repo", {"uv.lock": raro}), []) == 2
    assert "no tiene la forma que se espera" in capsys.readouterr().out
    assert lanzar.ordenes() == []
