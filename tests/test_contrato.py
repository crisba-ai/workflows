"""El contrato con quien llama a los workflows (docs/decisiones/0002).

Lo que aqui se rompa, se rompe en todos los repos que los usan, y alli lo primero
que se notaria es un PR que no se puede fusionar.
"""

import json
import re
import subprocess
import sys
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
RE_SALIDA = re.compile(r"\b(needs|steps)\.([\w-]+)\.outputs\.([\w-]+)")
RE_HISTORIAL = re.compile(r"fetch-depth: (\d+)")
RE_FIJADA = re.compile(r"uses: ([\w-]+/[\w.-]+@[0-9a-f]{40}) # (\S+)")
# Los que escriben algo, en que job y donde (docs/decisiones/0006 y 0007).
ESCRIBE = {
    ("publicar.yml", "publicar"): {"packages": "write"},
    ("version.yml", "publicar"): {"contents": "write"},
}


def test_los_que_se_ofrecen() -> None:
    # Quitar uno, o cambiarle el nombre, rompe a quien lo llama: es una version nueva.
    assert REUTILIZABLES == [
        "imagen.yml",
        "publicar.yml",
        "puertas.yml",
        "python.yml",
        "seguridad.yml",
        "version.yml",
    ]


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
    for clave, job in workflow["jobs"].items():
        if (nombre, clave) in ESCRIBE:
            assert job["permissions"] == ESCRIBE[nombre, clave]
        else:
            assert job["permissions"] in ({}, {"contents": "read"})
        assert job["timeout-minutes"] <= 30
    # Quien llama no tiene que pasar nada: ni secretos ni entradas obligatorias.
    llamada = workflow["on"]["workflow_call"] or {}
    assert "secrets" not in llamada
    assert all("default" in entrada for entrada in llamada.get("inputs", {}).values())


def test_donde_se_puede_escribir_no_corre_nada_del_proyecto() -> None:
    # Ni una orden suelta ni el codigo del repo: solo recibir lo que hizo otro job y publicarlo.
    usan = {
        nombre: [
            paso["uses"].partition("@")[0]
            for paso in leer(WORKFLOWS / nombre)["jobs"][job]["steps"]
        ]
        for nombre, job in ESCRIBE
    }
    assert usan == {
        "publicar.yml": [
            "actions/download-artifact",
            "actions/download-artifact",
            "$/acciones/publicar",
            "$/acciones/limpiar",
        ],
        "version.yml": ["$/acciones/release"],
    }


@pytest.mark.parametrize(
    ("resultados", "version", "verde"),
    [
        ("success skipped", "", True),
        ("success success", "v0.5.0", True),
        ("success skipped", "v0.5.0", False),
        ("success failure", "v0.5.0", False),
        ("failure skipped", "", False),
        ("cancelled skipped", "", False),
    ],
)
def test_una_version_que_no_sale_no_pasa_en_silencio(
    resultados: str, version: str, *, verde: bool
) -> None:
    jobs = leer(WORKFLOWS / "version.yml")["jobs"]
    # Sin version nueva no hay nada que publicar, y es lo unico que lo salta.
    assert jobs["publicar"]["if"] == "${{ needs.mirar.outputs.version }}"
    [paso] = jobs["resultado"]["steps"]
    assert paso["env"]["VERSION"] == jobs["publicar"]["if"]
    entorno = {"PATH": "/usr/bin:/bin", "RESULTADOS": resultados, "VERSION": version}
    hecho = subprocess.run(["bash", "-e", "-c", paso["run"]], env=entorno, check=False)
    assert (hecho.returncode == 0) == verde


def test_la_que_se_prueba_es_la_que_se_publica() -> None:
    # Se guarda antes de correr nada del proyecto, que ya no la puede cambiar.
    pasos = leer(WORKFLOWS / "publicar.yml")["jobs"]["construir"]["steps"]
    assert [paso["uses"].partition("@")[0] for paso in pasos] == [
        "actions/checkout",
        "$/acciones/empaquetar",
        "actions/upload-artifact",
        "$/acciones/imagen",
    ]
    assert pasos[-1]["with"]["imagen"] == "imagen:ci"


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


def fijadas(ruta: Path) -> dict[str, str]:
    """Las Actions de fuera que usa un workflow, con su version; tambien las de sus acciones."""
    usa = dict(RE_FIJADA.findall(ruta.read_text(encoding="utf-8")))
    for referencia, _ in referencias(ruta):
        if (accion := RAIZ / referencia[2:] / "action.yml").is_file():
            usa |= fijadas(accion)
    return usa


def test_el_lock_es_el_de_estos_workflows() -> None:
    # Que falte algo se ve ya aqui; si es verdad lo que dice, solo la CI, que pregunta a GitHub.
    rehacer = "se rehace con: gh actions-lock --no-narrow"
    lock = leer(WORKFLOWS / "actions.lock")
    usan = {f".github/workflows/{ruta.name}": fijadas(ruta) for ruta in WORKFLOWS.glob("*.yml")}
    assert lock["workflows"] == {nombre: sorted(usa) for nombre, usa in usan.items()}, rehacer
    fija = {clave: (datos["ref"], datos["commit"]) for clave, datos in lock["dependencies"].items()}
    assert fija == {
        clave: (version, f"sha1-{clave.partition('@')[2]}")
        for usa in usan.values()
        for clave, version in usa.items()
    }, rehacer


def salidas(referencia: str) -> set[str] | None:
    """Las salidas de algo de este repo; de lo ajeno no se sabe."""
    if not referencia.startswith("$/"):
        return None
    destino = RAIZ / referencia[2:]
    if destino.suffix == ".yml":
        return set((leer(destino)["on"]["workflow_call"] or {}).get("outputs", {}))
    return set(leer(destino / "action.yml").get("outputs", {}))


def test_las_salidas_que_se_leen_existen() -> None:
    # Una que no existe no da error: llega vacia.
    leidas = 0
    for ruta in WORKFLOWS.glob("*.yml"):
        jobs = leer(ruta)["jobs"]
        for job in jobs.values():
            dan = {("needs", otro): salidas(jobs[otro].get("uses", "")) for otro in jobs}
            for paso in job.get("steps", []):
                dan["steps", paso.get("id")] = salidas(paso.get("uses", ""))
            for de, quien, cual in RE_SALIDA.findall(json.dumps(job)):
                if (hay := dan[de, quien]) is not None:
                    assert cual in hay, f"{ruta.name}: {de}.{quien}.outputs.{cual}"
                    leidas += 1
    assert leidas


def historial_que_pide(accion: str) -> int | None:
    """Cuantos commits necesita una accion, segun lo que ella misma dice si le faltan (0, todos)."""
    codigo = [r for r in (RAIZ / "acciones" / accion).glob("*.*") if r.suffix in {".py", ".sh"}]
    [*pide] = {int(n) for r in codigo for n in RE_HISTORIAL.findall(r.read_text("utf-8"))}
    assert len(pide) <= 1, accion
    return pide[0] if pide else None


def test_cada_job_baja_el_historial_que_piden_sus_acciones() -> None:
    # Por defecto, checkout baja un solo commit. En un clon entero no se nota que falta el resto.
    miradas = set()
    for ruta in WORKFLOWS.glob("*.yml"):
        for clave, job in leer(ruta)["jobs"].items():
            baja = 1
            for paso in job.get("steps", []):
                que, _, accion = str(paso.get("uses", "")).partition("/acciones/")
                if que.startswith("actions/checkout@"):
                    baja = paso.get("with", {}).get("fetch-depth", 1)
                elif que == "$" and (pide := historial_que_pide(accion)) is not None:
                    assert baja == 0 or 0 < pide <= baja, f"{ruta.name}, {clave}: {accion}"
                    miradas.add(accion)
    assert miradas == {"imagen", "secretos", "version"}


@pytest.mark.parametrize("guion", sorted(RAIZ.glob("acciones/*/*.py")), ids=lambda g: g.name)
def test_cada_guion_arranca_solo(guion: Path) -> None:
    # Como lo lanza su accion: sin las carpetas que pytest pone por su cuenta en el camino.
    cargar = "import runpy, sys; runpy.run_path(sys.argv[1])"
    subprocess.run([sys.executable, "-I", "-c", cargar, str(guion)], check=True)


def test_los_checks_que_exige_main_existen() -> None:
    comprobar_checks(RAIZ)


def test_cada_herramienta_va_por_version_y_digest() -> None:
    lineas = (RAIZ / "herramientas/Dockerfile").read_text(encoding="utf-8").splitlines()
    imagenes = [linea for linea in lineas if linea and not linea.startswith("#")]
    nombres = [linea.split(" AS ")[1] for linea in imagenes]
    assert nombres == [
        *("gitleaks", "actionlint", "zizmor", "osv-scanner", "semgrep"),
        *("buildkit", "syft", "registro"),
    ]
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
        if "uses" in job and "== 'push'" not in job.get("if", "")
    }
    assert nombres == {
        f"{nombre} / Resultado" for nombre in ("Calidad", "Seguridad", "Imagen", "Puertas")
    }
    assert all(f"`{nombre}`" in README for nombre in nombres)
    for nombre in REUTILIZABLES:
        entradas = (leer(WORKFLOWS / nombre)["on"]["workflow_call"] or {}).get("inputs", {})
        assert all(f"`{entrada}`" in README for entrada in entradas), nombre


def test_el_readme_da_permiso_de_escritura_solo_a_los_que_publican() -> None:
    ejemplos = [yaml.safe_load(e) for e in re.findall(r"```yaml\n(.*?)```", README, re.DOTALL)]
    con_permisos = {}
    for ejemplo in ejemplos:
        assert ejemplo["permissions"] == {"contents": "read"}
        for job in ejemplo["jobs"].values():
            if "permissions" in job:
                con_permisos[job["name"]] = (job["if"], job["permissions"])
    # Solo en main: el check de un PR no puede escribir nada.
    en_main = "${{ github.event_name == 'push' }}"
    assert con_permisos == {
        "Publicar": (en_main, {"contents": "read", "packages": "write"}),
        "Version": (en_main, {"contents": "write"}),
    }


def test_la_version_espera_a_todo_lo_demas() -> None:
    # Si no, saldria de un commit con la CI en rojo, y su etiqueta ya no se puede quitar.
    ejemplos = [yaml.safe_load(e) for e in re.findall(r"```yaml\n(.*?)```", README, re.DOTALL)]
    [ejemplo] = [e for e in ejemplos if "version" in e["jobs"]]
    for ci in (leer(WORKFLOWS / "ci.yml"), ejemplo):
        # Un job que en main se salta dejaria sin version: ese no se espera.
        corren = {c for c, job in ci["jobs"].items() if "!= 'push'" not in job.get("if", "")}
        espera, faltan = set(), {"version"}
        while faltan:
            clave = faltan.pop()
            espera.add(clave)
            faltan |= set(ci["jobs"][clave].get("needs", [])) - espera
        assert espera == corren


def test_que_carreras_se_cancelan() -> None:
    # Una puerta cancelada deja al PR sin su check, y una CI de main cancelada, a su commit.
    ejemplos = [yaml.safe_load(e) for e in re.findall(r"```yaml\n(.*?)```", README, re.DOTALL)]
    concurrencia = {ejemplo["name"]: ejemplo.get("concurrency") for ejemplo in ejemplos}
    for nombre, archivo in (("CI", "ci.yml"), ("PR", "pr.yml")):
        assert leer(WORKFLOWS / archivo).get("concurrency") == concurrencia[nombre]
    assert concurrencia["PR"] is None
    assert "github.event.pull_request.number || github.run_id" in concurrencia["CI"]["group"]
