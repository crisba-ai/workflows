"""Las herramientas de verdad, en su contenedor.

Un escaner roto y un repo limpio dicen lo mismo, "nada": aqui cada uno tiene que encontrar lo
que se le pone. Y una imagen se publica entera, en un registro de usar y tirar.
Necesitan Docker: ``uv run pytest -m contenedores``. Las corre la CI.
"""

import json
import os
import random
import re
import string
import subprocess
import tarfile
from collections.abc import Iterator
from pathlib import Path

import empaquetar
import publicar
import pytest
from ayudas import RAIZ, git, repo_con

pytestmark = pytest.mark.contenedores

BUENO = """name: Bueno
on:
  push:
permissions: {}
concurrency:
  group: ${{ github.workflow }}
  cancel-in-progress: true
jobs:
  uno:
    name: Uno
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - name: Saludar
        run: echo hola
"""


# Una Action por etiqueta, y el actions.lock que dice a que commit corresponde.
POR_ETIQUETA = "- uses: actions/checkout@v7\n      - name: Saludar"
LOCK_DE_ACTIONS = """version: 'v0.0.3'
workflows:
    '.github/workflows/malo.yml':
        - 'actions/checkout@v7'
dependencies:
    'actions/checkout@v7':
        ref: 'v7'
        commit: 'sha1-3d3c42e5aac5ba805825da76410c181273ba90b1'
        owner_id: 44036562
        repo_id: 197814629
"""


LOCK = """version = 1
revision = 3
requires-python = ">=3.12"

[[package]]
name = "jinja2"
version = "2.4.1"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "jinja2-ansible-filters"
version = "1.3.2"
source = { registry = "https://pypi.org/simple" }
"""
EXCEPCIONES = """[[PackageOverrides]]
name = "jinja2"
vulnerability.ignore = true
effectiveUntil = 2099-01-01
reason = "Es una prueba."

[[PackageOverrides]]
name = "jinja2-ansible-filters"
license.ignore = true
reason = "Es una prueba."
"""
APP = """import subprocess

from flask import Flask, request

app = Flask(__name__)


@app.get("/")
def ver() -> str:
    return subprocess.run(request.args["orden"], shell=True)
"""


# La imagen minima de este repo, y otras con un OpenSSL viejo, una por sistema.
MINIMA = RAIZ / "tests/imagen/raiz"
LIMPIA = {
    str(ruta.relative_to(MINIMA)): ruta.read_text(encoding="utf-8")
    for ruta in MINIMA.rglob("*")
    if ruta.is_file()
}
DEBIAN = {
    "etc/os-release": 'ID=debian\nVERSION_ID="13"\n',
    # Como en las imagenes distroless: un archivo por paquete.
    "var/lib/dpkg/status.d/libssl3t64": """Package: libssl3t64
Status: install ok installed
Architecture: arm64
Source: openssl
Version: 3.5.0-1
Description: OpenSSL
""",
}
UBUNTU = {
    "etc/os-release": 'ID=ubuntu\nVERSION_ID="24.04"\nVERSION_CODENAME=noble\n',
    "var/lib/dpkg/status": """Package: libssl3t64
Status: install ok installed
Architecture: arm64
Source: openssl
Version: 3.0.13-0ubuntu3
Description: OpenSSL
""",
}
ALPINE = {
    "etc/os-release": "ID=alpine\nVERSION_ID=3.22.0\n",
    "etc/alpine-release": "3.22.0\n",
    "etc/apk/arch": "aarch64\n",
    "etc/apk/repositories": "https://dl-cdn.alpinelinux.org/alpine/v3.22/main\n",
    "lib/apk/db/installed": "P:libssl3\nV:3.5.0-r0\nA:aarch64\no:openssl\n\n",
}
PYTHON = {"python/include/python3.14/patchlevel.h": '#define PY_VERSION "3.14.2"\n'}


def correr(carpeta: Path, script: str, *args: str) -> tuple[int, str]:
    """Corre un script de este repo sobre una carpeta: con que codigo acaba y que dice."""
    con = ["python3", "-I"] if script.endswith(".py") else ["bash"]
    resultado = subprocess.run(
        [*con, str(RAIZ / script), *args],
        cwd=carpeta,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    return resultado.returncode, resultado.stdout


def test_secretos_en_un_repo_limpio(tmp_path: Path) -> None:
    codigo, dicho = correr(
        repo_con(tmp_path / "repo", {"a.txt": "a"}), "acciones/secretos/secretos.sh"
    )
    assert codigo == 0, dicho
    assert "1 commits scanned" in dicho
    assert "no leaks found" in dicho


def test_un_secreto_ya_borrado_sigue_en_el_historial(tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {"a.txt": "a"})
    # Una llave de mentira, distinta cada vez: escrita aqui, saltaria en este repo.
    llave = "ghp_" + "".join(
        random.SystemRandom().choices(string.ascii_letters + "0123456789", k=36)
    )
    (repo / "b.txt").write_text(f'llave = "{llave}"\n', encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "dos")
    git(repo, "rm", "-q", "b.txt")
    git(repo, "commit", "-qm", "tres")
    codigo, dicho = correr(repo, "acciones/secretos/secretos.sh")
    assert codigo != 0, dicho
    assert "github-pat" in dicho
    assert llave not in dicho, "el registro de la CI es publico: no puede ensenar el secreto"


def test_un_workflow_correcto_y_seguro(tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {".github/workflows/bueno.yml": BUENO})
    codigo, dicho = correr(repo, "acciones/validar-workflows/validar.sh")
    assert codigo == 0, dicho


def test_las_excepciones_del_repo_se_respetan(tmp_path: Path) -> None:
    excepcion = "paths:\n  .github/workflows/*.yml:\n    ignore: [timeout-minuts]\n"
    malo = BUENO.replace("timeout-minutes", "timeout-minuts")
    archivos = {".github/workflows/malo.yml": malo, ".github/actionlint.yaml": excepcion}
    codigo, dicho = correr(
        repo_con(tmp_path / "repo", archivos), "acciones/validar-workflows/validar.sh"
    )
    assert codigo == 0, dicho


@pytest.mark.parametrize(
    ("bien", "mal", "aviso"),
    [
        # Lo que caza actionlint, con el shellcheck de su imagen...
        ("    timeout-minutes: 5", "    timeout-minuts: 5", "timeout-minuts"),
        ("run: echo hola", "run: cd /tmp && rm $1", "SC2086"),
        # ... y lo que caza zizmor.
        ("- name: Saludar", POR_ETIQUETA, "unpinned-uses"),
    ],
)
def test_un_workflow_con_un_problema(tmp_path: Path, bien: str, mal: str, aviso: str) -> None:
    assert bien in BUENO
    malo = BUENO.replace(bien, mal)
    repo = repo_con(tmp_path / "repo", {".github/workflows/malo.yml": malo})
    codigo, dicho = correr(repo, "acciones/validar-workflows/validar.sh")
    assert codigo != 0, dicho
    assert aviso in dicho


def test_el_lock_de_las_actions_no_quita_que_vayan_por_sha(tmp_path: Path) -> None:
    archivos = {
        ".github/workflows/malo.yml": BUENO.replace("- name: Saludar", POR_ETIQUETA),
        ".github/workflows/actions.lock": LOCK_DE_ACTIONS,
    }
    repo = repo_con(tmp_path / "repo", archivos)
    codigo, dicho = correr(repo, "acciones/validar-workflows/validar.sh")
    assert codigo != 0, dicho
    assert "unpinned-uses" in dicho


def test_una_dependencia_vulnerable_y_una_licencia_que_no_se_permite(tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", {"uv.lock": LOCK})
    codigo, dicho = correr(repo, "acciones/dependencias/dependencias.py")
    assert codigo == 1, dicho
    assert "jinja2 2.4.1: https://osv.dev/GHSA-8r7q-cvjq-x353" in dicho
    assert "jinja2-ansible-filters 1.3.2: licencia GPL-3.0" in dicho


def test_las_dos_con_su_excepcion(tmp_path: Path) -> None:
    archivos = {"uv.lock": LOCK, "osv-scanner.toml": EXCEPCIONES}
    codigo, dicho = correr(
        repo_con(tmp_path / "repo", archivos), "acciones/dependencias/dependencias.py"
    )
    assert codigo == 0, dicho
    assert "paquetes mirados, 2" in dicho


def test_codigo_con_un_fallo(tmp_path: Path) -> None:
    archivos = {
        "app.py": APP,
        "Dockerfile": 'FROM scratch\nCMD ["app"]\n',
        ".gitignore": "salida/\n",
    }
    repo = repo_con(tmp_path / "repo", archivos)
    # Lo que git ignora no se mira: si dentro del contenedor git no funciona, saldria.
    (repo / "salida").mkdir()
    (repo / "salida/app.py").write_text(APP, encoding="utf-8")
    codigo, dicho = correr(repo, "acciones/codigo/codigo.py")
    assert codigo == 1, dicho
    assert "::error file=app.py,line=10," in dicho
    assert "subprocess-injection" in dicho
    assert "::error file=Dockerfile" in dicho
    assert "salida/app.py" not in dicho


def test_codigo_con_su_excepcion(tmp_path: Path) -> None:
    reglas = "dangerous-subprocess-use, subprocess-injection, subprocess-shell-true"
    app = APP.replace("shell=True)", f"shell=True)  # nosemgrep: {reglas} -- es una prueba")
    codigo, dicho = correr(
        repo_con(tmp_path / "repo", {"app.py": app}), "acciones/codigo/codigo.py"
    )
    assert codigo == 0, dicho
    assert "Archivos mirados: 1." in dicho


def proyecto(raiz: dict[str, str], **mas: str) -> dict[str, str]:
    """Un proyecto cuya imagen lleva esos archivos, y nada mas."""
    archivos = {f"raiz/{ruta}": contenido for ruta, contenido in raiz.items()}
    return {"Dockerfile": "FROM scratch\nCOPY raiz /\n", **archivos, **mas}


def mirar_imagen(repo: Path) -> tuple[int, str]:
    """Construye la imagen de un repo y la mira."""
    subprocess.run(["docker", "build", "--quiet", "--tag", "imagen:prueba", str(repo)], check=True)
    return correr(repo, "acciones/imagen/imagen.py", "imagen:prueba")


def otro_commit(repo: Path, archivos: dict[str, str]) -> Path:
    """Anade archivos al repo, en otro commit."""
    for ruta, contenido in archivos.items():
        (repo / ruta).parent.mkdir(parents=True, exist_ok=True)
        (repo / ruta).write_text(contenido, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "dos")
    return repo


@pytest.mark.parametrize(
    ("sistema", "dicho"),
    [
        (DEBIAN, "openssl 3.5.0-1: "),
        (UBUNTU, "openssl 3.0.13-0ubuntu3: "),
        (ALPINE, "openssl 3.5.0-r0: "),
        (LIMPIA | PYTHON, "python 3.14.2: "),
    ],
    ids=["debian", "ubuntu", "alpine", "python"],
)
def test_una_imagen_con_algo_viejo(tmp_path: Path, sistema: dict[str, str], dicho: str) -> None:
    repo = repo_con(tmp_path / "repo", proyecto(LIMPIA))
    git(repo, "rm", "-qr", "raiz")
    codigo, salida = mirar_imagen(otro_commit(repo, proyecto(sistema)))
    assert codigo == 1, salida
    assert f"::error file=Dockerfile,title=Imagen::Dockerfile: {dicho}" in salida
    assert "arregladas todas en" in salida


def test_una_imagen_que_ya_era_vieja(tmp_path: Path) -> None:
    repo = repo_con(tmp_path / "repo", proyecto(DEBIAN | PYTHON))
    codigo, salida = mirar_imagen(otro_commit(repo, {"raiz/a.txt": "a"}))
    assert codigo == 0, salida
    for que in ("openssl 3.5.0-1", "python 3.14.2"):
        assert f"::warning file=Dockerfile,title=Imagen::Dockerfile: {que}: " in salida
    assert "Ya estaba en main" in salida


def test_una_imagen_vieja_con_su_excepcion(tmp_path: Path) -> None:
    excepcion = """[[PackageOverrides]]
name = "openssl"
ecosystem = "Debian:13"
vulnerability.ignore = true
effectiveUntil = 2099-01-01
reason = "Es una prueba."
"""
    repo = repo_con(tmp_path / "repo", proyecto(LIMPIA))
    nuevo = proyecto(DEBIAN) | {"osv-scanner.toml": excepcion}
    codigo, salida = mirar_imagen(otro_commit(repo, nuevo))
    assert codigo == 0, salida
    assert "Paquetes mirados: 2" in salida


# ---------------------------------------------------------------- publicar una imagen


def docker(*args: str) -> str:
    """Corre docker, y devuelve lo que contesta."""
    hecho = subprocess.run(["docker", *args], check=True, stdout=subprocess.PIPE, text=True)
    return hecho.stdout.strip()


@pytest.fixture
def registro_local() -> Iterator[str]:
    """Un registro de imagenes de usar y tirar, que solo se ve desde esta maquina."""
    imagen = empaquetar.imagen_de("registro")
    contenedor = docker("run", "--detach", "--rm", "--publish", "127.0.0.1::5000", imagen)
    try:
        yield docker("port", contenedor, "5000/tcp")
    finally:
        docker("rm", "--force", contenedor)


def test_de_un_commit_a_una_imagen_que_se_puede_usar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    registro_local: str,
) -> None:
    # Un repo como los que llaman: con algo que su .dockerignore deja fuera de la imagen.
    mas = {"raiz/nota.txt": "Fuera.", ".dockerignore": "raiz/nota.txt\n", ".gitignore": "*.tmp\n"}
    repo = repo_con(tmp_path / "repo", proyecto(LIMPIA, **mas))
    git(repo, "remote", "add", "origin", "https://github.com/Duena/Proyecto")
    commit = git(repo, "rev-parse", "HEAD")
    # GitHub, que dice que ese paquete no existe todavia.
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    gh.write_text('#!/bin/sh\necho "gh: Not Found (HTTP 404)" >&2\nexit 1\n', encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("PATH", f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GITHUB_ACTOR", "alguien")
    monkeypatch.setenv("GH_TOKEN", "no-hace-falta")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "salidas"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "resumen.md"))
    quien = ["--repo", "Duena/Proyecto", "--commit", commit]
    empaquetar_en = [*quien, "--constructor", "https://github.com/prueba"]

    donde = []
    for arquitectura in ("amd64", "arm64"):
        monkeypatch.setenv("DOCKER_DEFAULT_PLATFORM", f"linux/{arquitectura}")
        salida, en_docker = tmp_path / arquitectura, f"imagen:{arquitectura}"
        assert empaquetar.main([*empaquetar_en, str(salida), en_docker]) == 0
        imagen = empaquetar.leer(salida)
        assert imagen.plataforma == f"linux/{arquitectura}"
        donde.append(f"{salida}@{imagen.digest}")
        # En Docker queda esa, con lo que tiene que llevar y nada mas.
        contenedor = docker("create", en_docker, "nada")
        docker("export", "--output", str(tmp_path / "dentro.tar"), contenedor)
        docker("rm", contenedor)
        with tarfile.open(tmp_path / "dentro.tar") as dentro:
            assert {"etc/os-release", "nota.txt"} & set(dentro.getnames()) == {"etc/os-release"}
        como = imagen.certificados[empaquetar.PROVENANCE]
        assert como["runDetails"]["builder"]["id"] == "https://github.com/prueba"
        # Ni el evento de GitHub ni quien lo lanzo: ahi va el correo de quien hace el push.
        assert "github_" not in json.dumps(como["buildDefinition"]["internalParameters"])

    # Con un archivo que no esta en el commit no vale, ni aunque git lo ignore.
    (repo / "algo.tmp").write_text("a", encoding="utf-8")
    assert empaquetar.main([*empaquetar_en, str(tmp_path / "sucia"), "imagen:sucia"]) == 1
    assert f"Proyecto en {commit}-dirty, y tenia que ser de" in capsys.readouterr().out

    monkeypatch.delenv("DOCKER_DEFAULT_PLATFORM")
    assert publicar.main([*quien, "--registro", registro_local, *donde]) == 0
    [publicada] = re.findall(
        r"^imagen=(.*)$", (tmp_path / "salidas").read_text("utf-8"), re.MULTILINE
    )
    codigo, dicho = correr(tmp_path, "tests/usar-imagen.sh", publicada, commit)
    assert codigo == 0, dicho
