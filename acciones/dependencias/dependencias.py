#!/usr/bin/env python3
"""Las dependencias de un repo: vulnerabilidades conocidas y licencias.

De cada ``uv.lock`` pregunta, con osv-scanner, a osv.dev por las vulnerabilidades
de sus paquetes y a deps.dev por sus licencias.

Que se pregunta
    Solo el nombre y la version de lo que viene de PyPI. El propio proyecto y lo que
    sale de una carpeta, de git o de otro indice se quitan antes de preguntar: en esas
    bases no estan, y su nombre puede ser privado.

Que para un PR
    Solo lo que trae el. Lo que ya estaba en main sale como aviso: una vulnerabilidad
    que se publica hoy no puede parar un PR que no tiene que ver. De esas avisa
    Dependabot, que mira cada dia lo que hay en main.

Excepciones
    En el ``osv-scanner.toml`` que hay junto al ``uv.lock``, con el formato de la propia
    herramienta. Cada una con su motivo; y las de vulnerabilidades, hasta una fecha.

Uso, en la raiz del repo::

    dependencias.py

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERRAMIENTA = Path(__file__).resolve().parents[2] / "herramientas" / "herramienta.sh"
EXCEPCIONES = "osv-scanner.toml"
PYPI = "https://pypi.org/simple"
FICHA = "https://pypi.org/pypi/{paquete}/{version}/json"
# Lo que se puede usar en un proyecto cerrado sin mas obligacion que citar al autor. La
# MPL solo pide publicar los cambios que se hagan en sus propios archivos. Otra (LGPL,
# GPL, AGPL, "solo uso no comercial"...) puede valer, pero la decide una persona: va
# como excepcion, con su motivo.
PERMITIDAS = (
    "0BSD",
    "Apache-2.0",
    "BlueOak-1.0.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "BSL-1.0",
    "CC0-1.0",
    "CNRI-Python",
    "HPND",
    "ISC",
    "MIT",
    "MIT-0",
    "MIT-CMU",
    "MPL-2.0",
    "PostgreSQL",
    "PSF-2.0",
    "Python-2.0",
    "Python-2.0.1",
    "Unicode-3.0",
    "Unicode-DFS-2016",
    "Unlicense",
    "Zlib",
)
# Lo que dice osv-scanner cuando deps.dev no da una licencia.
SIN_LICENCIA = {
    "UNKNOWN": "deps.dev no sabe su licencia",
    "non-standard": "deps.dev no reconoce su licencia",
}
# La causa mas comun: el paquete solo lleva en PyPI esta etiqueta, y hay varias BSD. Las
# dos que aprueba la OSI, la de 2 clausulas y la de 3, estan permitidas.
ETIQUETA_BSD = "License :: OSI Approved :: BSD License"
# Como acaba osv-scanner: sin problemas, o con alguno. Con cualquier otro codigo no pudo
# mirar, y eso no es "sin problemas".
SALIDAS = {0, 1}
INTENTOS = 3
ESPERA = 20  # segundos entre un intento y otro: son servicios de fuera
RE_PAQUETE = re.compile(r"^(?=\[\[package\]\]$)", re.MULTILINE)


class SinRespuestaError(Exception):
    """No se pudo comprobar; el texto dice por que."""


@dataclass(frozen=True)
class Problema:
    """Un paquete con una vulnerabilidad, o con una licencia que no esta permitida."""

    paquete: str
    version: str
    claves: frozenset[str]  # los nombres de la misma vulnerabilidad, o la licencia
    detalle: str

    def ya_estaba(self, antes: Iterable["Problema"]) -> bool:
        """Dice si ese paquete ya tenia este problema, en esa version o en otra.

        Args:
            antes: los problemas de la base.

        Returns:
            True si no lo trae el PR.
        """
        return any(self.paquete == p.paquete and self.claves & p.claves for p in antes)

    def __str__(self) -> str:
        """El problema, en una linea."""
        return f"{self.paquete} {self.version}: {self.detalle}"


# ---------------------------------------------------------------- uv.lock


def de_pypi(lock: str) -> tuple[str, set[tuple[str, str]], list[str]]:
    """Deja en un uv.lock solo lo que viene de PyPI.

    Args:
        lock: el ``uv.lock``.

    Returns:
        El mismo lock sin lo demas; el nombre y la version de lo que queda; y lo que se
        quita sin ser del propio proyecto, con su origen.

    Raises:
        SinRespuestaError: si el lock no tiene la forma que se espera.
    """
    cabecera, *bloques = RE_PAQUETE.split(lock)
    quedan, paquetes, sin_mirar = [cabecera], set(), []
    for bloque in bloques:
        [paquete] = tomllib.loads(bloque)["package"]
        origen = paquete["source"]
        if str(origen.get("registry", "")).rstrip("/") == PYPI:
            quedan.append(bloque)
            paquetes.add((paquete["name"], paquete["version"]))
        elif not origen.keys() & {"editable", "virtual", "directory", "path"}:
            sin_mirar.append(str(paquete["name"]))
    if len(bloques) != len(tomllib.loads(lock).get("package", [])):
        msg = "uv.lock no tiene la forma que se espera: hay paquetes que no se verian"
        raise SinRespuestaError(msg)
    return "".join(quedan), paquetes, sin_mirar


# ---------------------------------------------------------------- las excepciones


def fallos_en_excepciones(texto: str) -> Iterator[str]:
    """Busca excepciones sin motivo, sin fecha o demasiado anchas.

    Args:
        texto: el ``osv-scanner.toml``.

    Yields:
        Lo que le falta a cada una.
    """
    datos = tomllib.loads(texto)
    for clave in datos.keys() - {"IgnoredVulns", "PackageOverrides"}:
        yield f"{clave}: no es una excepcion de las que se admiten"
    for excepcion in datos.get("IgnoredVulns", []):
        nombre = excepcion.get("id", "una vulnerabilidad sin 'id'")
        yield from _fallos(nombre, excepcion, con_fecha=True)
    for excepcion in datos.get("PackageOverrides", []):
        nombre = excepcion.get("name", "")
        calla = excepcion.get("ignore") or excepcion.get("vulnerability", {}).get("ignore")
        if not nombre or excepcion.get("nameIsRegex"):
            yield "PackageOverrides: cada una nombra un solo paquete, en 'name'"
        yield from _fallos(nombre or "PackageOverrides", excepcion, con_fecha=bool(calla))


def _fallos(nombre: str, excepcion: dict[str, Any], *, con_fecha: bool) -> Iterator[str]:
    if not str(excepcion.get("reason", "")).strip():
        yield f"{nombre}: falta el motivo ('reason')"
    # Una fecha de TOML llega como date o como datetime, que es una clase de date.
    if con_fecha and not isinstance(excepcion.get("effectiveUntil"), dt.date):
        yield f"{nombre}: calla vulnerabilidades, y le falta hasta cuando ('effectiveUntil')"


# ---------------------------------------------------------------- osv-scanner


def problemas_de(paquetes: list[dict[str, Any]]) -> list[Problema]:
    """Los problemas de un lock, del informe de osv-scanner.

    Args:
        paquetes: los paquetes de ese lock, como salen en el JSON.

    Returns:
        Los problemas, por paquete.
    """
    problemas = []
    for paquete in paquetes:
        nombre, version = paquete["package"]["name"], paquete["package"]["version"]
        for grupo in paquete.get("groups", []):
            ids = [*grupo["ids"], *(grupo.get("aliases") or [])]
            # El nombre que mas ayuda: el aviso de GitHub, que lleva el resumen y el arreglo.
            visible = min(ids, key=lambda i: (not i.startswith("GHSA-"), i))
            detalle = f"https://osv.dev/{visible}"
            if grupo.get("max_severity"):
                detalle += f", gravedad {grupo['max_severity']} de 10"
            arreglos = _arreglos(paquete.get("vulnerabilities", []), nombre, set(ids))
            detalle += f"; arreglado en {', '.join(arreglos)}" if arreglos else "; sin arreglo"
            problemas.append(Problema(nombre, version, frozenset(ids), detalle))
        for licencia in paquete.get("license_violations", []):
            detalle = SIN_LICENCIA.get(
                licencia, f"licencia {licencia}, que no esta entre las permitidas"
            )
            problemas.append(Problema(nombre, version, frozenset([licencia]), detalle))
    return sorted(problemas, key=str)


def _arreglos(vulnerabilidades: list[dict[str, Any]], nombre: str, ids: set[str]) -> list[str]:
    """Las versiones que arreglan una vulnerabilidad, de la mas vieja a la mas nueva."""
    return sorted(
        {
            evento["fixed"]
            for vulnerabilidad in vulnerabilidades
            if vulnerabilidad["id"] in ids
            for afectado in vulnerabilidad.get("affected", [])
            if _normal(afectado.get("package", {}).get("name", "")) == nombre
            for rango in afectado.get("ranges", [])
            if rango.get("type") == "ECOSYSTEM"
            for evento in rango.get("events", [])
            if "fixed" in evento
        },
        key=lambda version: [int(numero) for numero in re.findall(r"\d+", version)],
    )


def _normal(nombre: str) -> str:
    """El nombre de un paquete como lo escribe uv.lock: ``Ruamel_Yaml`` es ``ruamel-yaml``."""
    return re.sub(r"[-_.]+", "-", nombre).lower()


def es_bsd(problema: Problema) -> bool:
    """Mira en PyPI la licencia que deps.dev no da.

    Args:
        problema: un problema de licencia.

    Returns:
        True si la unica etiqueta de licencia del paquete es "BSD License".

    Raises:
        SinRespuestaError: si PyPI no contesta.
    """
    if not problema.claves & SIN_LICENCIA.keys():
        return False
    direccion = FICHA.format(paquete=problema.paquete, version=problema.version)
    for intento in range(1, INTENTOS + 1):
        try:
            with urllib.request.urlopen(direccion, timeout=ESPERA) as respuesta:
                etiquetas = json.load(respuesta)["info"]["classifiers"]
        except OSError as error:
            print(f"{direccion}: {error} (intento {intento} de {INTENTOS})")
            time.sleep(ESPERA if intento < INTENTOS else 0)
        else:
            return [e for e in etiquetas if e.startswith("License ::")] == [ETIQUETA_BSD]
    msg = f"PyPI no dice la licencia de {problema.paquete}"
    raise SinRespuestaError(msg)


def escanear(carpeta: Path, locks: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Corre osv-scanner sobre unos locks. Repite si los servicios no contestan.

    Args:
        carpeta: donde estan; el contenedor no ve otra cosa.
        locks: sus rutas dentro de ella.

    Returns:
        Los paquetes de cada lock.

    Raises:
        SinRespuestaError: si no se pudo mirar.
    """
    orden = ["bash", str(HERRAMIENTA), "--con-red", "osv-scanner", "scan", "source"]
    orden += [f"--licenses={','.join(PERMITIDAS)}", "--format=json", "--all-packages"]
    orden += [f"--lockfile={lock}" for lock in locks]
    for intento in range(1, INTENTOS + 1):
        informe = subprocess.run(orden, cwd=carpeta, stdout=subprocess.PIPE, text=True, check=False)
        if informe.returncode in SALIDAS:
            break
        print(f"osv-scanner acaba con {informe.returncode} (intento {intento} de {INTENTOS})")
        time.sleep(ESPERA if intento < INTENTOS else 0)
    else:
        msg = "osv-scanner no pudo mirar las dependencias (arriba, por que)"
        raise SinRespuestaError(msg)
    return {
        str(resultado["source"]["path"]).removeprefix("/repo/"): resultado["packages"]
        for resultado in json.loads(informe.stdout)["results"]
    }


# ---------------------------------------------------------------- git


def git(*args: str) -> str:
    """Corre git y devuelve su salida.

    Args:
        *args: los argumentos de git.

    Returns:
        La salida estandar.
    """
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def en_la_base(ruta: str) -> str:
    """Un archivo como estaba antes de este cambio, o vacio si no existia.

    En un PR, GitHub prueba la fusion: su primer padre es el main de ahora. En main, el
    commit anterior.

    Args:
        ruta: la ruta del archivo.

    Returns:
        Su contenido.
    """
    try:
        return git("show", f"HEAD^1:{ruta}")
    except subprocess.CalledProcessError:
        return ""


# ---------------------------------------------------------------- todo junto


def decir(nivel: str, archivo: str, texto: str) -> None:
    """Escribe una linea en el registro y una anotacion en el PR.

    Args:
        nivel: ``error``, ``warning`` o ``notice``.
        archivo: el archivo del que habla.
        texto: lo que se dice.
    """
    # En una anotacion, el salto de linea y el "%" van con su codigo.
    texto = texto.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{nivel} file={archivo},title=Dependencias::{archivo}: {texto}")


def comprobar(ruta: str, carpeta: Path) -> int:
    """Comprueba un uv.lock.

    Args:
        ruta: la ruta del lock en el repo.
        carpeta: una carpeta vacia, la unica que vera el contenedor.

    Returns:
        Cuantos problemas trae este cambio.

    Raises:
        SinRespuestaError: si no se pudo mirar.
    """
    ahora, paquetes, sin_mirar = de_pypi(Path(ruta).read_text(encoding="utf-8"))
    antes, _, _ = de_pypi(en_la_base(ruta))
    if sin_mirar:
        decir("notice", ruta, f"sin mirar, no vienen de PyPI: {', '.join(sin_mirar)}")
    fallos = 0
    for nombre, lock in (("ahora", ahora), ("antes", antes)):
        (carpeta / nombre).mkdir()
        (carpeta / nombre / "uv.lock").write_text(lock, encoding="utf-8")
    excepciones = Path(ruta).with_name(EXCEPCIONES)
    if excepciones.is_file():
        texto = excepciones.read_text(encoding="utf-8")
        for fallo in fallos_en_excepciones(texto):
            fallos += 1
            decir("error", str(excepciones), fallo)
        # Solo para lo de ahora: de lo de antes interesa todo lo que habia.
        (carpeta / "ahora" / EXCEPCIONES).write_text(texto, encoding="utf-8")
    if not paquetes:
        print(f"{ruta}: ningun paquete viene de PyPI")
        return fallos

    # Los dos en la misma pregunta: asi se comparan con los mismos datos.
    locks = ["ahora/uv.lock"] + (["antes/uv.lock"] if RE_PAQUETE.search(antes) else [])
    informe = escanear(carpeta, locks)
    # Un escaner que no entiende el lock dice "nada", igual que si no hubiera problemas.
    vistos = {
        (p["package"]["name"], p["package"]["version"]) for p in informe.get("ahora/uv.lock", [])
    }
    if faltan := paquetes - vistos:
        msg = f"osv-scanner no ha visto {len(faltan)} de los {len(paquetes)} paquetes: "
        raise SinRespuestaError(msg + ", ".join(sorted(nombre for nombre, _ in faltan)[:4]))
    base = problemas_de(informe.get("antes/uv.lock", []))
    for problema in problemas_de(informe["ahora/uv.lock"]):
        if es_bsd(problema):
            continue
        if problema.ya_estaba(base):
            decir("warning", ruta, f"{problema}. Ya estaba en main: no para este cambio")
        else:
            fallos += 1
            decir("error", ruta, str(problema))
    print(f"{ruta}: paquetes mirados, {len(paquetes)}")
    return fallos


def main() -> int:
    """Comprueba todos los locks del repo.

    Returns:
        0 si nada para este PR, 1 si algo lo para y 2 si no se pudo mirar.
    """
    locks = git("ls-files", "-z", "--", ":(glob)**/uv.lock").split("\0")[:-1]
    if not locks:
        print("Este repo no tiene ningun uv.lock: no hay dependencias que mirar.")
        return 0
    fallos = 0
    for ruta in locks:
        with tempfile.TemporaryDirectory() as carpeta:
            # Dentro del contenedor corre otro usuario, y sin permisos especiales.
            Path(carpeta).chmod(0o755)
            try:
                fallos += comprobar(ruta, Path(carpeta))
            except SinRespuestaError as error:
                decir("error", ruta, str(error))
                return 2
    if fallos:
        print(
            "\nComo se arregla: con otra version ('uv lock --upgrade-package NOMBRE') u otro "
            f"paquete. Si no se puede, una excepcion en {EXCEPCIONES}, con su motivo: "
            "https://github.com/crisba-ai/workflows#excepciones"
        )
        return 1
    print("\nNada que pare este cambio.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
