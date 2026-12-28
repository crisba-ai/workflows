"""scripts/github-configurar.sh contra un GitHub de mentira que recuerda lo que le ponen."""

import os
import subprocess
from pathlib import Path

import pytest
from ayudas import RAIZ

# Guarda cada PUT o POST en un archivo con el nombre de su ruta, y los PATCH, juntos en
# repo.json. RECHAZA nombra una ruta que GitHub no acepta.
GH = r"""#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

estado, args = Path(os.environ["ESTADO"]), sys.argv[1:]
if args[0] == "auth":
    sys.exit(0)
metodo = args.pop(args.index("-X") + 1) if "-X" in args else "GET"
ruta = next(a for a in args if a.startswith("repos/")).removeprefix("repos/ana/ci").strip("/")
archivo = estado / ((ruta or "repo").replace("/", "_") + ".json")
if metodo != "GET":
    with (estado / "llamadas").open("a") as f:
        print(metodo, ruta, file=f)
    if ruta and ruta == os.environ.get("RECHAZA"):
        sys.exit("gh: Validation Failed (HTTP 422)")
    datos = json.load(sys.stdin) if "--input" in args else {"enabled": True}
    if metodo == "PATCH":
        datos = {**json.loads(archivo.read_text()), **datos}
    if ruta == "rulesets":
        lista = json.loads(archivo.read_text()) if archivo.exists() else []
        datos = [*lista, {**datos, "id": len(lista) + 1}]
    archivo.write_text(json.dumps(datos))
    sys.exit(0)
if ruta == "rules/branches/main":
    lista = json.loads((estado / "rulesets.json").read_text())
    datos = next(r["rules"] for r in lista if r["target"] == "branch")
elif archivo.exists():
    datos = json.loads(archivo.read_text())
elif ruta == "rulesets":
    datos = []
else:
    sys.exit("gh: Not Found (HTTP 404)")
if ruta == "vulnerability-alerts":
    sys.exit(0)  # contesta 204, sin cuerpo
consulta = args[args.index("--jq") + 1] if "--jq" in args else "."
print(subprocess.run(["jq", "-r", consulta], input=json.dumps(datos), text=True,
                     check=True, capture_output=True).stdout, end="")
"""


def configurar(tmp: Path, *args: str, **entorno: str) -> subprocess.CompletedProcess[str]:
    """Corre el script contra el GitHub de mentira de ``tmp``."""
    return subprocess.run(
        ["bash", str(RAIZ / "scripts/github-configurar.sh"), *args, "ana/ci"],
        env={
            **os.environ,
            "PATH": f"{tmp}/bin:{os.environ['PATH']}",
            "ESTADO": str(tmp),
            **entorno,
        },
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def github(tmp_path: Path) -> Path:
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/gh").write_text(GH, encoding="utf-8")
    (tmp_path / "bin/gh").chmod(0o755)
    (tmp_path / "repo.json").write_text("{}", encoding="utf-8")
    return tmp_path


def llamadas(github: Path) -> list[str]:
    """Lo que se ha cambiado, en orden."""
    archivo = github / "llamadas"
    return archivo.read_text(encoding="utf-8").splitlines() if archivo.exists() else []


def test_comprobar_dice_lo_que_falta_y_no_cambia_nada(github: Path) -> None:
    antes = configurar(github, "--comprobar")
    assert antes.returncode == 1
    assert "ok " not in antes.stdout
    assert llamadas(github) == []

    puesto = configurar(github)
    assert puesto.returncode == 0, puesto.stdout + puesto.stderr
    assert puesto.stdout.count("   ok ") == antes.stdout.count("   FALLA ")
    assert configurar(github, "--comprobar").returncode == 0


def test_repetirlo_no_duplica_los_rulesets(github: Path) -> None:
    assert configurar(github).returncode == 0
    assert configurar(github).returncode == 0
    assert llamadas(github).count("POST rulesets") == 2
    assert "PUT rulesets/1" in llamadas(github)


@pytest.mark.parametrize(
    ("ruta", "ajuste"),
    [
        ("immutable-releases", "releases inmutables"),
        ("actions/permissions/workflow", "el token de Actions, de solo lectura"),
    ],
)
def test_si_github_rechaza_algo_aplica_el_resto_y_falla(
    github: Path, ruta: str, ajuste: str
) -> None:
    resultado = configurar(github, RECHAZA=ruta)
    assert resultado.returncode == 1
    assert f"FALLA {ajuste}" in resultado.stdout
    assert resultado.stdout.count("FALLA") == 1
    assert "PUT private-vulnerability-reporting" in llamadas(github)
