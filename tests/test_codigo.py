"""De donde salen las reglas, que hallazgos cuentan y que excepciones valen (acciones/codigo).

Semgrep es de mentira: contesta lo que cada prueba le dice. Que el de verdad encuentra
los fallos lo comprueba test_contenedores.py.
"""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import codigo
import pytest
from ayudas import Lanzador, git, repo_con

REGLA = """rules:
  - id: {nombre}
    metadata:
      category: {categoria}
      confidence: {confianza}
"""
Correr = Callable[..., int]


def regla(nombre: str, categoria: str = "security", confianza: str = "HIGH") -> str:
    """Un archivo de semgrep-rules."""
    return REGLA.format(nombre=nombre, categoria=categoria, confianza=confianza)


def una_de_cada() -> dict[str, str]:
    """Un semgrep-rules minimo: una regla para cada patron de los elegidos."""
    return {
        patron.replace("**", "sitio").replace("*", "buena"): regla("buena")
        for patron in codigo.ELEGIDAS
    }


def hallazgo(nombre: str, linea: int, **metadatos: str) -> dict[str, Any]:
    """Un hallazgo, como sale en el informe de Semgrep."""
    return {
        "check_id": f"datos.python.lang.security.{nombre}",
        "path": "app.py",
        "start": {"line": linea},
        "extra": {
            "message": f"Explicacion\n de {nombre}",
            "metadata": {"category": "security", "confidence": "HIGH", **metadatos},
        },
    }


@pytest.fixture
def correr(lanzar: Lanzador, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Correr:
    """Corre codigo.py en un repo con app.py, con lo que contesta Semgrep."""
    aqui = tmp_path / "accion"
    for ruta, texto in una_de_cada().items():
        (aqui / "reglas" / ruta).parent.mkdir(parents=True, exist_ok=True)
        (aqui / "reglas" / ruta).write_text(texto, encoding="utf-8")

    def _correr(
        app: str,
        *hallazgos: dict[str, Any],
        errores: tuple[dict[str, str], ...] = (),
        salida: int = 0,
    ) -> int:
        informe = {
            "results": hallazgos,
            "errors": errores,
            "paths": {"scanned": ["app.py"]},
        }
        respuesta = tmp_path / "respuesta.json"
        respuesta.write_text(json.dumps(informe), encoding="utf-8")
        monkeypatch.chdir(repo_con(tmp_path / "repo", {"app.py": app}))
        monkeypatch.setenv("PATH", f"{lanzar.binarios}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("APUNTES", str(lanzar.apuntes))
        monkeypatch.setenv("RESPUESTA", str(respuesta))
        monkeypatch.setenv("SALIDA", str(salida))
        monkeypatch.setattr(codigo, "AQUI", aqui)
        return codigo.main()

    return _correr


# ---------------------------------------------------------------- las reglas


def test_solo_las_de_seguridad_y_con_confianza(tmp_path: Path) -> None:
    archivos = una_de_cada() | {
        "python/lang/media.yaml": regla("media", confianza="MEDIUM"),
        "python/lang/baja.yaml": regla("baja", confianza="LOW"),
        "python/lang/estilo.yaml": regla("estilo", categoria="best-practice"),
        "python/lang/buena.test.yaml": regla("prueba"),
        "ai/uno/openai-sin-tope.yaml": regla("de-un-proveedor"),
        "ruby/lang/buena.yaml": regla("de-otro-lenguaje"),
    }
    reglas, destino = repo_con(tmp_path / "reglas", archivos), tmp_path / "elegidas"
    assert codigo.elegir(reglas, destino) == len(codigo.ELEGIDAS) + 1
    elegidas = {str(a.relative_to(destino)) for a in destino.rglob("*.yaml")}
    assert elegidas == {*una_de_cada(), "python/lang/media.yaml"}


def test_si_las_reglas_cambian_de_sitio_no_pasa_por_bueno(tmp_path: Path) -> None:
    archivos = una_de_cada()
    archivos.pop("bash/sitio/buena.yaml")
    reglas = repo_con(tmp_path / "reglas", archivos)
    with pytest.raises(codigo.SinRespuestaError, match="ninguna regla en bash/"):
        codigo.elegir(reglas, tmp_path / "elegidas")


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """Un GitHub en una carpeta: este repo, que fija la primera de dos revisiones de reglas."""
    reglas = repo_con(tmp_path / "semgrep-rules", {"python/a.yaml": "la fijada\n"})
    fijada = git(reglas, "rev-parse", "HEAD")
    (reglas / "python/a.yaml").write_text("una posterior\n", encoding="utf-8")
    git(reglas, "commit", "-qam", "dos")
    git(reglas, "config", "uploadpack.allowAnySHA1InWant", "true")
    modulos = (
        f'[submodule "{codigo.SUBMODULO}"]\n\tpath = {codigo.SUBMODULO}\n\turl = file://{reglas}\n'
    )
    (tmp_path / "duenio").mkdir()
    propio = repo_con(tmp_path / "duenio/repo", {".gitmodules": modulos})
    git(propio, "update-index", "--add", "--cacheinfo", f"160000,{fijada},{codigo.SUBMODULO}")
    git(propio, "commit", "-qm", "las reglas")
    commit = git(propio, "rev-parse", "HEAD")
    # Como llega a otro repo: la carpeta del submodulo, vacia.
    (tmp_path / "accion/reglas").mkdir(parents=True)
    monkeypatch.setattr(codigo, "AQUI", tmp_path / "accion")
    monkeypatch.setattr(codigo, "GITHUB", f"file://{tmp_path}/")
    monkeypatch.setattr(codigo, "ESPERA", 0)
    monkeypatch.setenv("REPO", "duenio/repo")
    monkeypatch.setenv("COMMIT", commit)
    return tmp_path, fijada


def test_las_reglas_son_las_de_la_revision_fijada(
    github: tuple[Path, str], capsys: pytest.CaptureFixture[str]
) -> None:
    carpeta, fijada = github
    (carpeta / "todas").mkdir()
    reglas = codigo.reglas_fijadas(carpeta / "todas")
    assert (reglas / "python/a.yaml").read_text(encoding="utf-8") == "la fijada\n"
    assert fijada[:12] in capsys.readouterr().out


def test_sin_poder_bajar_las_reglas_no_pasa_por_bueno(
    github: tuple[Path, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(github[0])
    monkeypatch.setenv("COMMIT", "0" * 40)
    assert codigo.main() == 2
    dicho = capsys.readouterr().out
    assert f"intento {codigo.INTENTOS} de {codigo.INTENTOS}" in dicho
    assert "::error title=Codigo::no se pudo bajar 000000000000" in dicho


def test_sin_saber_que_commit_corre(
    github: tuple[Path, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(github[0])
    monkeypatch.setenv("COMMIT", "")
    assert codigo.main() == 2
    assert "REPO y COMMIT" in capsys.readouterr().out


# ---------------------------------------------------------------- los hallazgos


def test_un_repo_sin_nada_que_arreglar(
    correr: Correr, lanzar: Lanzador, capsys: pytest.CaptureFixture[str]
) -> None:
    assert correr("a = 1\n") == 0
    [orden] = lanzar.ordenes()
    juntas = " ".join(orden)
    assert "--network none" in juntas
    assert "GH_TOKEN" not in orden
    assert "--metrics=off" in orden
    assert any(argumento.endswith("/elegidas:/datos:ro") for argumento in orden)
    assert "Nada que arreglar" in capsys.readouterr().out


def test_cada_sitio_sale_una_vez_con_todas_sus_reglas(
    correr: Correr, capsys: pytest.CaptureFixture[str]
) -> None:
    vistos = [hallazgo("ssrf-b", 2), hallazgo("ssrf-a", 2), hallazgo("sql", 1)]
    assert correr("a = 1\nb = 2\n", *vistos) == 1
    lineas = [li for li in capsys.readouterr().out.splitlines() if li.startswith("::error")]
    assert lineas == [
        "::error file=app.py,line=1,title=Codigo::app.py:1: sql. Explicacion de sql",
        "::error file=app.py,line=2,title=Codigo::app.py:2: ssrf-a, ssrf-b. Explicacion de ssrf-a",
    ]


def test_una_ruta_rara_no_rompe_el_aviso(capsys: pytest.CaptureFixture[str]) -> None:
    # El nombre lo pone quien abre el PR: no puede colar otra orden en el registro.
    codigo.decir("a,b:c\n::d%.py", 3, "al 50 %")
    assert capsys.readouterr().out == (
        "::error file=a%2Cb%3Ac%0A%3A%3Ad%25.py,line=3,title=Codigo::"
        "a,b:c%0A::d%25.py:3: al 50 %25\n"
    )


def test_lo_dudoso_y_lo_que_no_es_seguridad_no_cuenta(correr: Correr) -> None:
    dudosos = [hallazgo("audit", 1, confidence="LOW"), hallazgo("estilo", 1, category="style")]
    assert correr("a = 1\n", *dudosos) == 0


# ---------------------------------------------------------------- las excepciones


@pytest.mark.parametrize(
    ("comentario", "codigo_de_salida"),
    [
        ("# nosemgrep: una-regla -- la orden es fija", 0),
        ("# nosemgrep: una-regla, otra.regla -- la orden es fija", 0),
        ("# noqa: S603  nosemgrep: una-regla -- la orden es fija", 0),
        ("# nosemgrep", 1),
        ("# nosem", 1),
        # Semgrep se calla con la palabra en cualquier parte de la linea.
        ("# noqa: S603 nosemgrep", 1),
        ("# nosemgrep=una-regla -- la orden es fija", 1),
        ("# NOSEMGREP: una-regla", 1),
        ("# nosemgrep: una-regla --", 1),
        ("# nosemgrep -- la orden es fija", 1),
        ("# un comentario cualquiera", 0),
    ],
)
def test_callar_una_regla_pide_su_nombre_y_un_motivo(
    correr: Correr, comentario: str, codigo_de_salida: int
) -> None:
    assert correr(f"a = 1  {comentario}\n") == codigo_de_salida


# ---------------------------------------------------------------- si no se puede mirar


@pytest.mark.parametrize(
    ("salida", "errores"),
    [(7, ()), (2, ()), (0, ({"level": "error", "message": "regla rota"},))],
)
def test_si_semgrep_falla_no_pasa_por_bueno(
    correr: Correr,
    capsys: pytest.CaptureFixture[str],
    salida: int,
    errores: tuple[dict[str, str], ...],
) -> None:
    assert correr("a = 1\n", salida=salida, errores=errores) == 2
    assert "::error title=Codigo::semgrep acaba con" in capsys.readouterr().out


def test_un_trozo_que_no_entiende_se_dice_y_no_para(
    correr: Correr, capsys: pytest.CaptureFixture[str]
) -> None:
    error = {"level": "warn", "message": "Syntax error", "path": "app.py"}
    assert correr("a = 1\n", errores=(error,)) == 0
    dicho = "app.py: semgrep no lo ha mirado entero (Syntax error)"
    assert dicho in capsys.readouterr().out
