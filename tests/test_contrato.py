"""El contrato con quien llama a los workflows (docs/decisiones/0002).

Lo que aqui se rompa, se rompe en todos los repos que los usan, y alli lo primero
que se notaria es un PR que no se puede fusionar.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from puertas import comprobar_checks, imagenes_nuevas

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOWS = RAIZ / ".github/workflows"
README = (RAIZ / "README.md").read_text(encoding="utf-8")


def leer(ruta: Path) -> dict[str, Any]:
    """Lee un YAML. PyYAML entiende la clave ``on`` como True: se le devuelve su nombre."""
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    return {"on" if clave is True else str(clave): valor for clave, valor in datos.items()}


def disparadores(workflow: dict[str, Any]) -> set[str]:
    """Los eventos que lo lanzan."""
    return set(workflow["on"])


REUTILIZABLES = sorted(
    ruta.name for ruta in WORKFLOWS.glob("*.yml") if "workflow_call" in disparadores(leer(ruta))
)
ACCIONES = sorted(ruta.parent.name for ruta in RAIZ.glob("acciones/*/action.yml"))


def test_los_que_se_ofrecen() -> None:
    # Quitar uno, o cambiarle el nombre, rompe a quien lo llama: es una version nueva.
    assert REUTILIZABLES == ["imagen.yml", "puertas.yml", "python.yml", "seguridad.yml"]


@pytest.mark.parametrize("nombre", REUTILIZABLES)
def test_acaba_en_un_job_resultado_que_no_se_puede_saltar(nombre: str) -> None:
    workflow = leer(WORKFLOWS / nombre)
    assert disparadores(workflow) == {"workflow_call"}
    jobs = workflow["jobs"]
    resultado = jobs["resultado"]
    assert resultado["name"] == "Resultado"
    demas = set(jobs) - {"resultado"}
    assert set(resultado.get("needs", [])) == demas, "Resultado tiene que esperar a todos los demas"
    if demas:
        assert resultado["if"] == "${{ always() }}"
        assert "needs.*.result" in json.dumps(resultado["steps"])


@pytest.mark.parametrize("nombre", REUTILIZABLES)
def test_pide_lo_minimo_y_no_se_queda_colgado(nombre: str) -> None:
    workflow = leer(WORKFLOWS / nombre)
    assert workflow["permissions"] == {}
    for job in workflow["jobs"].values():
        assert job["permissions"] in ({}, {"contents": "read"})
        assert job["timeout-minutes"] <= 30
    # Quien llama no tiene que pasar nada: ni secretos ni entradas obligatorias.
    llamada = workflow["on"]["workflow_call"] or {}
    assert "secrets" not in llamada
    assert all("default" in entrada for entrada in llamada.get("inputs", {}).values())


def referencias(ruta: Path) -> list[tuple[str, dict[str, Any]]]:
    """Lo que un workflow o una accion usa de este mismo repo, con lo que le pasa."""
    datos = leer(ruta)
    pasos: list[dict[str, Any]] = [*datos.get("runs", {}).get("steps", [])]
    for job in datos.get("jobs", {}).values():
        pasos += [job, *job.get("steps", [])]
    return [
        (str(paso["uses"]), paso.get("with", {}))
        for paso in pasos
        if str(paso.get("uses", "")).startswith(("$", "."))
    ]


def test_lo_propio_existe_y_recibe_sus_entradas() -> None:
    # Es lo que actionlint no mira todavia en las referencias "$/".
    usadas = set()
    for ruta in [*WORKFLOWS.glob("*.yml"), *RAIZ.glob("acciones/*/action.yml")]:
        for referencia, entradas in referencias(ruta):
            assert referencia.startswith("$/"), f"{ruta.name}: {referencia} (usa $/)"
            destino = RAIZ / referencia[2:]
            if destino.suffix == ".yml":
                admite = (leer(destino)["on"]["workflow_call"] or {}).get("inputs", {})
            else:
                admite = leer(destino / "action.yml").get("inputs", {})
                usadas.add(destino.name)
            assert set(entradas) <= set(admite), f"{ruta.name}: {referencia}"
    assert usadas == set(ACCIONES), "hay acciones que nadie usa"


def test_los_checks_que_exige_main_existen() -> None:
    comprobar_checks(RAIZ)


def test_cada_escaner_va_por_version_y_digest() -> None:
    lineas = (RAIZ / "herramientas/Dockerfile").read_text(encoding="utf-8").splitlines()
    imagenes = [linea for linea in lineas if linea and not linea.startswith("#")]
    nombres = [linea.split(" AS ")[1] for linea in imagenes]
    assert nombres == ["gitleaks", "actionlint", "zizmor", "osv-scanner", "semgrep"]
    assert len(imagenes_nuevas("\n".join(f"+{linea}" for linea in imagenes))) == len(imagenes)
    assert all(re.search(r"^FROM \S+:\S+@sha256:", linea) for linea in imagenes)


def test_el_readme_dice_la_verdad() -> None:
    llamados = set(re.findall(r"crisba-ai/workflows/\.github/workflows/([\w-]+\.yml)@", README))
    assert llamados == set(REUTILIZABLES)
    # El ejemplo que se copia: YAML valido, y con los checks que el propio README manda exigir.
    ejemplos = [yaml.safe_load(e) for e in re.findall(r"```yaml\n(.*?)```", README, re.DOTALL)]
    nombres = {
        f"{job['name']} / Resultado"
        for ejemplo in ejemplos
        for job in ejemplo.get("jobs", {}).values()
        if "uses" in job
    }
    assert nombres == {
        f"{nombre} / Resultado" for nombre in ("Calidad", "Seguridad", "Imagen", "Puertas")
    }
    assert all(f"`{nombre}`" in README for nombre in nombres)
    for nombre in REUTILIZABLES:
        entradas = (leer(WORKFLOWS / nombre)["on"]["workflow_call"] or {}).get("inputs", {})
        assert all(f"`{entrada}`" in README for entrada in entradas), nombre


def test_que_carreras_se_cancelan() -> None:
    # Una puerta cancelada deja al PR sin su check, y una CI de main cancelada, a su commit.
    ejemplos = [yaml.safe_load(e) for e in re.findall(r"```yaml\n(.*?)```", README, re.DOTALL)]
    concurrencia = {ejemplo["name"]: ejemplo.get("concurrency") for ejemplo in ejemplos}
    for nombre, archivo in (("CI", "ci.yml"), ("PR", "pr.yml")):
        assert leer(WORKFLOWS / archivo).get("concurrency") == concurrencia[nombre]
    assert concurrencia["PR"] is None
    assert "github.event.pull_request.number || github.run_id" in concurrencia["CI"]["group"]
