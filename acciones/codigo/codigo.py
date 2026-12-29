#!/usr/bin/env python3
"""El codigo de un repo: fallos de seguridad, con Semgrep.

Que se busca
    Con las reglas de la comunidad de Semgrep, solo las de seguridad y de confianza
    media o alta. Las de confianza baja senalan todo lo que podria estar mal (cada
    ``subprocess.run``, por ejemplo): darian trabajo en cada PR, y se acabaria callando
    todo sin mirar.

De donde salen las reglas
    De github.com/semgrep/semgrep-rules, en la revision que fija este repo como
    submodulo, en ``acciones/codigo/reglas``. No se copian aqui, y se bajan al
    correr: su licencia deja usarlas dentro de casa, pero no repartirlas.

Que no se mira
    Lo que Semgrep se salta de fabrica (pruebas, dependencias...) o lo que diga el
    ``.semgrepignore`` del repo.

Excepciones
    En la linea que se senala, o en un comentario justo encima:
    ``nosemgrep: regla -- motivo``.

Uso, en la raiz del repo::

    codigo.py

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AQUI = Path(__file__).resolve().parent
HERRAMIENTA = AQUI.parents[1] / "herramientas" / "herramienta.sh"
SUBMODULO = "acciones/codigo/reglas"
GITHUB = "https://github.com/"
# Cada una tiene que dar alguna regla: si semgrep-rules cambia de sitio o de formato, esto
# falla en vez de no encontrar nunca nada.
ELEGIDAS = (
    "python/**/*.yaml",
    "bash/**/*.yaml",
    "dockerfile/**/*.yaml",
    # De las de IA, las que valen con cualquier modelo. Las demas piden parametros de la
    # API de un proveedor, o toman por un "hook" cualquier script de shell.
    "ai/**/agent-*.yaml",
    "ai/**/ai-config-*.yaml",
    "ai/**/claude-settings-*.yaml",
    "ai/**/ide-settings-*.yaml",
    "ai/**/langchain-*.yaml",
    "ai/**/llm-output-*.yaml",
    "ai/**/mcp-*.yaml",
    "ai/**/skill-md-*.yaml",
)
CONFIANZA = {"MEDIUM", "HIGH"}
RE_SEGURIDAD = re.compile(r"^\s*category: security\b", re.MULTILINE)
RE_CONFIANZA = re.compile(r"^\s*confidence: (?:MEDIUM|HIGH)\b", re.MULTILINE)
# Con esto se calla Semgrep, en cualquier parte de la linea; y la forma que se admite.
RE_CALLADO = re.compile(r"\snosem(?:grep)?\b.*", re.IGNORECASE)
RE_CON_MOTIVO = re.compile(r"\snosemgrep: [\w.-]+(?:, ?[\w.-]+)* -- \S")
INTENTOS = 3
ESPERA = 10  # segundos entre un intento y otro de bajar las reglas
LARGO = 300  # hasta donde se copia la explicacion de la regla


class SinRespuestaError(Exception):
    """No se pudo mirar el codigo; el texto dice por que."""


@dataclass(frozen=True)
class Hallazgo:
    """Un sitio del codigo, con todas las reglas que lo senalan."""

    archivo: str
    linea: int
    reglas: tuple[str, ...]
    explicacion: str


# ---------------------------------------------------------------- las reglas


def git(carpeta: Path, *args: str) -> str:
    """Corre git en una carpeta y devuelve su salida.

    Args:
        carpeta: la carpeta.
        *args: los argumentos de git.

    Returns:
        La salida estandar, sin el salto final.
    """
    orden = ["git", "-C", str(carpeta), *args]
    return subprocess.run(orden, check=True, capture_output=True, text=True).stdout.strip()


def bajar(carpeta: Path, direccion: str, commit: str) -> None:
    """Trae un solo commit, y repite si la red falla.

    Args:
        carpeta: un repo de git.
        direccion: de donde.
        commit: el SHA; queda en ``FETCH_HEAD``.

    Raises:
        SinRespuestaError: si no se pudo traer.
    """
    for intento in range(1, INTENTOS + 1):
        try:
            git(carpeta, "fetch", "--quiet", "--depth=1", direccion, commit)
        except subprocess.CalledProcessError as error:
            print(f"{direccion}: {error.stderr.strip()} (intento {intento} de {INTENTOS})")
            time.sleep(ESPERA if intento < INTENTOS else 0)
        else:
            return
    msg = f"no se pudo bajar {commit[:12]} de {direccion}"
    raise SinRespuestaError(msg)


def reglas_fijadas(carpeta: Path) -> Path:
    """Las reglas, en la revision que fija este repo.

    GitHub entrega las acciones sin sus submodulos. Por eso se pregunta al propio repo,
    en el commit que esta corriendo, que revision fija.

    Args:
        carpeta: una carpeta vacia donde dejarlas.

    Returns:
        La carpeta de las reglas.

    Raises:
        SinRespuestaError: si no se sabe que commit corre, o no se pudieron bajar.
    """
    if any(AQUI.glob("reglas/*")):  # un clon con sus submodulos
        return AQUI / "reglas"
    repo, commit = os.environ.get("REPO", ""), os.environ.get("COMMIT", "")
    if not repo or not commit:
        msg = (
            "no estan las reglas. En un clon, 'git submodule update --init'; "
            "en la CI, falta saber que commit de que repo corre (REPO y COMMIT)"
        )
        raise SinRespuestaError(msg)
    git(carpeta, "init", "--quiet")
    bajar(carpeta, GITHUB + repo, commit)
    revision = git(carpeta, "rev-parse", f"FETCH_HEAD:{SUBMODULO}")
    direccion = git(
        carpeta, "config", "--blob", "FETCH_HEAD:.gitmodules", f"submodule.{SUBMODULO}.url"
    )
    bajar(carpeta, direccion, revision)
    git(carpeta, "checkout", "--quiet", "FETCH_HEAD")
    print(f"Reglas: {direccion}, revision {revision[:12]}")
    return carpeta


def elegir(reglas: Path, destino: Path) -> int:
    """Copia a una carpeta solo las reglas que se usan.

    Args:
        reglas: todas las de semgrep-rules.
        destino: donde dejarlas.

    Returns:
        Cuantos archivos de reglas quedan.

    Raises:
        SinRespuestaError: si alguna de las ``ELEGIDAS`` no da ninguna.
    """
    copiadas = 0
    for patron in ELEGIDAS:
        antes = copiadas
        for archivo in sorted(reglas.glob(patron)):
            texto = archivo.read_text(encoding="utf-8")
            if ".test." in archivo.name or not (
                RE_SEGURIDAD.search(texto) and RE_CONFIANZA.search(texto)
            ):
                continue
            copia = destino / archivo.relative_to(reglas)
            copia.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(archivo, copia)
            copiadas += 1
        if copiadas == antes:
            msg = f"semgrep-rules ya no trae ninguna regla en {patron}"
            raise SinRespuestaError(msg)
    return copiadas


# ---------------------------------------------------------------- semgrep


def escanear(reglas: Path) -> dict[str, Any]:
    """Corre Semgrep sobre la carpeta actual.

    Args:
        reglas: la carpeta con las reglas elegidas.

    Returns:
        Su informe.

    Raises:
        SinRespuestaError: si no pudo mirar.
    """
    # Su imagen solo se fia de un repo en /src, y su carpeta personal es de solo lectura.
    entorno = ["env", "HOME=/tmp", "GIT_CONFIG_COUNT=1"]
    entorno += ["GIT_CONFIG_KEY_0=safe.directory", "GIT_CONFIG_VALUE_0=/repo"]
    orden = ["bash", str(HERRAMIENTA), "--datos", str(reglas), "semgrep", *entorno]
    orden += ["semgrep", "scan", "--config=/datos", "--json", "--quiet"]
    orden += ["--metrics=off", "--disable-version-check", "."]
    resultado = subprocess.run(orden, stdout=subprocess.PIPE, text=True, check=False)
    informe: dict[str, Any] = {}
    if resultado.stdout.startswith("{"):
        informe = json.loads(resultado.stdout)
    graves = [e.get("message", "") for e in informe.get("errors", []) if e["level"] == "error"]
    if resultado.returncode != 0 or graves or not informe:
        msg = f"semgrep acaba con {resultado.returncode}: {'; '.join(graves) or 'mira arriba'}"
        raise SinRespuestaError(msg)
    return informe


def hallazgos_de(informe: dict[str, Any]) -> list[Hallazgo]:
    """Los hallazgos que cuentan, uno por linea de codigo.

    Args:
        informe: el informe de Semgrep.

    Returns:
        Los hallazgos, por archivo y linea.
    """
    sitios: dict[tuple[str, int], list[tuple[str, str]]] = {}
    for resultado in informe["results"]:
        datos = resultado["extra"]["metadata"]
        # En un mismo archivo puede haber reglas de otra clase.
        if datos.get("category") != "security" or datos.get("confidence") not in CONFIANZA:
            continue
        # Llega con la ruta de su archivo delante: datos.python.lang.security.la-regla
        regla = str(resultado["check_id"]).rpartition(".")[2]
        sitio = (str(resultado["path"]), int(resultado["start"]["line"]))
        sitios.setdefault(sitio, []).append(
            (regla, " ".join(resultado["extra"]["message"].split()))
        )
    return [
        Hallazgo(
            archivo=archivo,
            linea=linea,
            reglas=tuple(sorted({regla for regla, _ in vistas})),
            explicacion=min(vistas)[1][:LARGO],
        )
        for (archivo, linea), vistas in sorted(sitios.items())
    ]


def sin_motivo(archivos: list[str]) -> Iterator[tuple[str, int]]:
    """Busca comentarios que callan a Semgrep sin decir que regla ni por que.

    Args:
        archivos: los que ha mirado Semgrep.

    Yields:
        El archivo y la linea de cada uno.
    """
    for archivo in archivos:
        texto = Path(archivo).read_text(encoding="utf-8", errors="replace")
        for numero, linea in enumerate(texto.splitlines(), start=1):
            callado = RE_CALLADO.search(linea)
            if callado and not RE_CON_MOTIVO.match(callado.group()):
                yield archivo, numero


# ---------------------------------------------------------------- todo junto


def decir(archivo: str, linea: int, texto: str) -> None:
    """Escribe un error en el registro, que GitHub pone tambien en su linea del PR.

    Args:
        archivo: el archivo del que habla.
        linea: la linea.
        texto: lo que se dice.
    """
    # En una anotacion, el salto de linea y el "%" van con su codigo; y en la ruta, tambien
    # los signos que separan sus partes.
    ruta, texto = (
        parte.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        for parte in (archivo, f"{archivo}:{linea}: {texto}")
    )
    ruta = ruta.replace(":", "%3A").replace(",", "%2C")
    print(f"::error file={ruta},line={linea},title=Codigo::{texto}")


def comprobar(carpeta: Path) -> int:
    """Comprueba el codigo de la carpeta actual.

    Args:
        carpeta: una carpeta vacia para las reglas.

    Returns:
        Cuantos sitios hay que arreglar.
    """
    todas, elegidas = carpeta / "todas", carpeta / "elegidas"
    todas.mkdir()
    elegidas.mkdir()
    cuantas = elegir(reglas_fijadas(todas), elegidas)
    informe = escanear(elegidas)
    for error in informe["errors"]:
        if "path" in error:  # un trozo que no entiende, o que le lleva demasiado
            dicho = " ".join(error["message"].split())
            print(f"{error['path']}: semgrep no lo ha mirado entero ({dicho[:LARGO]})")
    fallos = 0
    for hallazgo in hallazgos_de(informe):
        fallos += 1
        texto = f"{', '.join(hallazgo.reglas)}. {hallazgo.explicacion}"
        decir(hallazgo.archivo, hallazgo.linea, texto)
    mirados = informe["paths"]["scanned"]
    for archivo, linea in sin_motivo(mirados):
        fallos += 1
        decir(archivo, linea, "una excepcion dice que regla calla y por que")
    print(f"\nArchivos mirados: {len(mirados)}. Archivos de reglas: {cuantas}")
    return fallos


def main() -> int:
    """Comprueba el repo.

    Returns:
        0 si no hay nada que arreglar, 1 si lo hay y 2 si no se pudo mirar.
    """
    with tempfile.TemporaryDirectory() as carpeta:
        # Dentro del contenedor corre otro usuario, y sin permisos especiales.
        Path(carpeta).chmod(0o755)
        try:
            fallos = comprobar(Path(carpeta))
        except SinRespuestaError as error:
            print(f"::error title=Codigo::{error}")
            return 2
    if fallos:
        print(
            "\nSi al mirarlo resulta que no es un problema, una excepcion en esa linea o justo "
            "encima, con su motivo: https://github.com/crisba-ai/workflows#excepciones"
        )
        return 1
    print("Nada que arreglar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
