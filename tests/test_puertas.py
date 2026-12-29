"""Pruebas de acciones/puertas/puertas.py: lo que debe pasar y lo que debe fallar."""

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import puertas
import pytest
from ayudas import git
from puertas import Config, FallaPuertaError, Job, Registro

PUERTAS = Path(puertas.__file__)
CONFIG = Config(
    tipos=("feat", "fix", "docs", "build", "revert"),
    visibles=("src/", "pyproject.toml"),
    no_visibles=("src/notas/",),
)
DIGEST = "sha256:" + "a" * 64
AHORA = dt.datetime(2026, 12, 28, 12, tzinfo=dt.UTC)


@pytest.mark.parametrize(
    "titulo",
    [
        "feat(cli): orden para exportar",
        "fix!: algo que rompe",
        "build(deps): Bump typer from 0.29.3 to 0.29.5",
        "revert: feat: algo",
    ],
)
def test_titulo_valido(titulo: str) -> None:
    assert titulo in puertas.comprobar_titulo(titulo, CONFIG)


@pytest.mark.parametrize(
    "titulo",
    [
        "Update README",
        'Revert "feat: algo"',
        "docs: titulo con tilde en la \N{LATIN SMALL LETTER E WITH ACUTE}",
        "Feat: mayuscula",
        "feat:sin espacio",
        "feat(Ambito): mayuscula en el ambito",
        "style: tipo que no esta en la lista",
        "feat: " + "x" * 70,
    ],
)
def test_titulo_que_no_vale(titulo: str) -> None:
    with pytest.raises(FallaPuertaError):
        puertas.comprobar_titulo(titulo, CONFIG)


def test_a_dependabot_no_se_le_mira_el_largo_del_titulo() -> None:
    largo = "build(deps-dev): Bump una-dependencia-de-nombre-largo from 1.0.0 to 2.0.0 en uv"
    puertas.comprobar_titulo(largo, CONFIG, dependabot=True)
    with pytest.raises(FallaPuertaError, match="caracteres"):
        puertas.comprobar_titulo(largo, CONFIG)


def test_rama() -> None:
    for rama in ("feat/exportar", "fix/zona-horaria", "dependabot/uv/typer-0.29.5"):
        puertas.comprobar_rama(rama, CONFIG)
    for rama in ("main", "mi-rama", "feature/x", "docs/Con-Mayus", "docs/"):
        with pytest.raises(FallaPuertaError):
            puertas.comprobar_rama(rama, CONFIG)


def test_credito_a_una_ia() -> None:
    puertas.comprobar_credito_ia(
        "Assisted-by: Herramienta:modelo", ["feat: x\n\nCo-Authored-By: Ana <a@x>"]
    )
    for cuerpo, mensajes in (
        ("Co-Authored-By: Claude <noreply@anthropic.com>", []),
        ("", ["fix: y\n\nco-authored-by: GitHub Copilot <x@y>"]),
        ("Generated with [Claude Code](https://x)", []),
    ):
        with pytest.raises(FallaPuertaError):
            puertas.comprobar_credito_ia(cuerpo, mensajes)


def test_saltos_solo_con_motivo() -> None:
    cuerpo = "## Que cambia\n\nSaltar puerta: changelog - solo un comentario\n"
    assert puertas.saltos(cuerpo) == {"changelog": "solo un comentario"}
    assert puertas.saltos("Saltar puerta: changelog") == {}


def test_visible() -> None:
    assert puertas.es_visible("src/paquete/cli.py", CONFIG)
    assert puertas.es_visible("pyproject.toml", CONFIG)
    assert not puertas.es_visible("pyproject.toml.bak", CONFIG)
    assert not puertas.es_visible("src/notas/idea.md", CONFIG)


def test_changelog() -> None:
    antes = "# Changelog\n\n## [Sin publicar]\n\n## v1.0.0 (2026-12-13)\n\nalgo\n"
    despues = "# Changelog\n\n## [Sin publicar]\n\n### Added\n\n- una orden\n\n## v1.0.0\n"
    puertas.decidir_changelog([], antes, antes, {})
    puertas.decidir_changelog(["src/x.py"], antes, despues, {})
    puertas.decidir_changelog(["src/x.py"], antes, antes, {"changelog": "un comentario"})
    with pytest.raises(FallaPuertaError, match="ninguna entrada nueva"):
        puertas.decidir_changelog(["src/x.py"], antes, antes, {})
    with pytest.raises(FallaPuertaError, match="no tiene la seccion"):
        puertas.decidir_changelog(["src/x.py"], antes, "# sin seccion\n", {})


# ---------------------------------------------------------------- edad


def test_imagenes_nuevas_de_un_diff() -> None:
    diff = "\n".join(
        [
            "--- a/compose.yaml",
            "+++ b/compose.yaml",
            f"-    image: viejo/viejo:1@{DIGEST}",
            f"+    image: prom/prometheus:v3@{DIGEST}",
            f"+FROM --platform=linux/arm64 ghcr.io/x/uv:0.13@{DIGEST} AS uv",
            "+FROM uv AS otra-etapa",
            f"+          IMAGEN: ghcr.io/x/pasarela:v1.2@{DIGEST}",
            f"+    image: prom/prometheus:v3@{DIGEST}",
            "+    image: 'redis:8' # sin digest",
        ]
    )
    assert puertas.imagenes_nuevas(diff) == [
        f"prom/prometheus:v3@{DIGEST}",
        f"ghcr.io/x/uv:0.13@{DIGEST}",
        f"ghcr.io/x/pasarela:v1.2@{DIGEST}",
        "redis:8",
    ]


def test_partir_referencia() -> None:
    hub = "registry-1.docker.io"
    assert puertas.partir_referencia(f"redis:8@{DIGEST}") == (hub, "library/redis", DIGEST)
    assert puertas.partir_referencia(f"docker.io/a/b:1@{DIGEST}") == (hub, "a/b", DIGEST)
    assert puertas.partir_referencia(f"localhost:5000/b@{DIGEST}") == (
        "localhost:5000",
        "b",
        DIGEST,
    )
    assert puertas.partir_referencia(f"ghcr.io/a/b:1@{DIGEST}") == ("ghcr.io", "a/b", DIGEST)
    with pytest.raises(FallaPuertaError, match="sin digest"):
        puertas.partir_referencia("redis:8")


def test_leer_fecha_con_nanosegundos_y_zona() -> None:
    assert puertas.leer_fecha("2026-12-28T12:00:00.123456789Z") == AHORA.replace(microsecond=123456)
    assert puertas.leer_fecha("2026-12-28T07:00:00-05:00") == AHORA
    assert puertas.leer_fecha("ayer") is None


def test_el_token_solo_se_pide_por_https() -> None:
    bien = 'Bearer realm="https://ghcr.io/token",service="ghcr.io",scope="repository:a/b:pull"'
    assert puertas.parametros_token(bien) == (
        "https://ghcr.io/token",
        {"service": "ghcr.io", "scope": "repository:a/b:pull"},
    )
    for mal in ('Bearer realm="http://ghcr.io/token"', 'Basic realm="https://ghcr.io"', ""):
        with pytest.raises(FallaPuertaError):
            puertas.parametros_token(mal)


def test_edad_de_las_imagenes() -> None:
    fechas = {
        "vieja:1": AHORA - dt.timedelta(days=30),
        "nueva:1": AHORA - dt.timedelta(days=2),
        "rara:1": dt.datetime(1970, 1, 1, tzinfo=dt.UTC),
        "nada:1": None,
    }

    def decidir(*imagenes: str, **saltar: str) -> str:
        return puertas.decidir_edad(list(imagenes), fechas.__getitem__, AHORA, saltar)

    assert "no hay imagenes" in decidir()
    assert "vieja:1, del 2026-11-28 (30 dias)" in decidir("vieja:1")
    assert "saltada" in decidir("nueva:1", edad="arreglo urgente")
    for imagen, por_que in (
        ("nueva:1", "cumple 7 dias el 2027-01-02"),
        ("rara:1", "no es fiable"),
        ("nada:1", "no es fiable"),
        ("no-esta:1", "no se pudo leer"),
    ):
        with pytest.raises(FallaPuertaError, match=por_que):
            decidir("vieja:1", imagen)


def test_una_imagen_sin_build_arm64_no_pasa(monkeypatch: pytest.MonkeyPatch) -> None:
    amd64 = {"digest": DIGEST, "platform": {"os": "linux", "architecture": "amd64"}}
    respuestas: list[dict[str, Any]] = [
        {"manifests": [amd64]},
        {"config": {"digest": DIGEST}},
        {"architecture": "amd64", "created": "2026-01-01T00:00:00Z"},
    ]
    monkeypatch.setattr(Registro, "pedir", lambda *_: respuestas.pop(0))
    with pytest.raises(FallaPuertaError, match="no tiene build"):
        puertas.fecha_imagen_arm64(f"a/b:1@{DIGEST}")
    with pytest.raises(FallaPuertaError, match="una sola arquitectura"):
        puertas.fecha_imagen_arm64(f"a/b:1@{DIGEST}")


def test_una_imagen_sin_fecha_vale_por_cuando_se_subio(monkeypatch: pytest.MonkeyPatch) -> None:
    # Las de distroless salen siempre con la de 1970: el mismo codigo da el mismo digest.
    respuestas: dict[str, dict[str, Any]] = {
        f"manifests/{DIGEST}": {
            "manifests": [{"digest": "arm64", "platform": {"os": "linux", "architecture": "arm64"}}]
        },
        "manifests/arm64": {"config": {"digest": "config"}},
        "blobs/config": {"architecture": "arm64", "created": "1970-01-01T00:00:00Z"},
        "tags/list": {
            "manifest": {
                "sha256:otra": {"timeUploadedMs": "1700000000000", "timeCreatedMs": "0"},
                DIGEST: {"timeUploadedMs": "1798459200000", "timeCreatedMs": "0"},
            }
        },
    }
    monkeypatch.setattr(Registro, "pedir", lambda _, ruta, *__: respuestas[ruta])
    ref = f"gcr.io/distroless/cc-debian13:nonroot@{DIGEST}"
    assert puertas.fecha_imagen_arm64(ref) == AHORA

    # Los demas registros no la dicen, y una fecha que no se sabe no se da por buena.
    respuestas["tags/list"] = {"tags": ["nonroot"]}
    with pytest.raises(FallaPuertaError, match="no es fiable"):
        puertas.decidir_edad([ref], puertas.fecha_imagen_arm64, AHORA, {})

    # Con una fecha de verdad no hace falta preguntar mas.
    respuestas["blobs/config"]["created"] = "2026-12-01T00:00:00Z"
    del respuestas["tags/list"]
    assert puertas.fecha_imagen_arm64(ref) == dt.datetime(2026, 12, 1, tzinfo=dt.UTC)


# ---------------------------------------------------------------- checks

REUTILIZABLE = """name: R
on:
  workflow_call:
    inputs:
      x:
        type: string
jobs:
  uno:
    name: Uno
  fin:
    name: Resultado # el que se exige
"""
CI = """name: CI
on:
  push:
    branches: [main]
  pull_request:
jobs:
  # Un comentario entre medias.
  directo:
    name: 'Job directo'
    steps:
      - name: un paso
  sin-nombre:
    runs-on: x
  propio:
    name: Propio
    uses: $/.github/workflows/r.yml
  ajeno:
    name: Ajeno
    uses: alguien/otro/.github/workflows/r.yml@0123 # v1.0.0
"""


def escribir_repo(raiz: Path, exigidos: list[str]) -> None:
    """Un repo con los dos workflows y un ruleset que exige ``exigidos``."""
    (raiz / ".github/workflows").mkdir(parents=True)
    (raiz / ".github/rulesets").mkdir()
    (raiz / ".github/workflows/r.yml").write_text(REUTILIZABLE, encoding="utf-8")
    (raiz / ".github/workflows/ci.yml").write_text(CI, encoding="utf-8")
    regla = {
        "type": "required_status_checks",
        "parameters": {"required_status_checks": [{"context": c} for c in exigidos]},
    }
    ruleset = {"rules": [{"type": "deletion"}, regla]}
    (raiz / ".github/rulesets/main.json").write_text(json.dumps(ruleset), encoding="utf-8")


def test_jobs_de_un_workflow() -> None:
    assert puertas.jobs(CI) == [
        Job("Job directo"),
        Job("sin-nombre"),
        Job("Propio", "$/.github/workflows/r.yml"),
        Job("Ajeno", "alguien/otro/.github/workflows/r.yml@0123"),
    ]


def test_workflow_que_solo_se_llama() -> None:
    assert puertas.solo_se_llama(REUTILIZABLE)
    assert puertas.solo_se_llama("on: workflow_call # y nada mas\njobs:\n")
    assert puertas.solo_se_llama("on: [workflow_call]\njobs:\n")
    assert not puertas.solo_se_llama(CI)
    assert not puertas.solo_se_llama("on: [push, workflow_call]\njobs:\n")


def test_los_checks_llevan_el_nombre_que_les_da_github(tmp_path: Path) -> None:
    escribir_repo(tmp_path, ["Job directo", "Propio / Resultado", "Ajeno / Resultado"])
    assert puertas.nombres_de_checks(tmp_path) == {
        "Job directo",
        "sin-nombre",
        "Propio / Uno",
        "Propio / Resultado",
        "Ajeno / Resultado",
    }
    assert "3 checks" in puertas.comprobar_checks(tmp_path)


def test_un_check_que_no_existe_bloquearia_main(tmp_path: Path) -> None:
    # "Resultado" a secas es el error facil: el nombre del job, sin el de quien llama.
    escribir_repo(tmp_path, ["Resultado"])
    with pytest.raises(FallaPuertaError, match="ningun PR podria fusionarse"):
        puertas.comprobar_checks(tmp_path)


def test_sin_ruleset_versionado_no_hay_nada_que_comprobar(tmp_path: Path) -> None:
    assert "no versiona" in puertas.comprobar_checks(tmp_path)


# ---------------------------------------------------------------- de principio a fin


def pasar(raiz: Path, pr: dict[str, Any] | None) -> subprocess.CompletedProcess[str]:
    """Corre todas las puertas como en la CI, con el evento de GitHub en un archivo."""
    evento = raiz / ".git" / "evento.json"
    evento.write_text(json.dumps({"pull_request": pr} if pr else {}), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", str(PUERTAS)],
        cwd=raiz,
        env={"PATH": "/usr/bin:/bin", "GITHUB_EVENT_PATH": str(evento)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_un_pr_de_principio_a_fin(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    escribir_repo(tmp_path, ["Job directo"])
    (tmp_path / ".github/puertas.toml").write_text(
        'tipos = ["feat"]\nvisibles = ["src/"]\n', encoding="utf-8"
    )
    (tmp_path / "CHANGELOG.md").write_text("## [Sin publicar]\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "feat: base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/x.py").touch()
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "feat: algo")
    pr = {
        "title": "feat: algo",
        "body": None,
        "user": {"login": "ana"},
        "base": {"sha": base},
        "head": {"sha": git(tmp_path, "rev-parse", "HEAD"), "ref": "feat/algo"},
    }

    sin_entrada = pasar(tmp_path, pr)
    assert sin_entrada.returncode == 1
    assert "FALLA changelog" in sin_entrada.stdout
    # Las demas corren igual: se ve todo de una vez.
    for puerta in ("titulo", "rama", "credito-ia", "edad", "checks"):
        assert f"ok    {puerta}:" in sin_entrada.stdout

    (tmp_path / "CHANGELOG.md").write_text("## [Sin publicar]\n\n- Algo.\n", encoding="utf-8")
    git(tmp_path, "commit", "-qam", "feat: su entrada")
    pr["head"] = {"sha": git(tmp_path, "rev-parse", "HEAD"), "ref": "feat/algo"}
    con_entrada = pasar(tmp_path, pr)
    assert con_entrada.returncode == 0, con_entrada.stdout + con_entrada.stderr
    assert "FALLA" not in con_entrada.stdout


def test_lo_que_falta_para_poder_correr_lo_dice(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    for pr, falta in ((None, "solo tienen sentido en un PR"), ({"title": "x"}, "falta .github")):
        resultado = pasar(tmp_path, pr)
        assert resultado.returncode == 2
        assert falta in resultado.stdout
