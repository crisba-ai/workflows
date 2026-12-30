#!/usr/bin/env python3
"""Puertas de cada PR: lo que pide el CONTRIBUTING.md de cada repo, comprobado.

Las corre ``.github/workflows/puertas.yml``. Leen el evento del PR
(``GITHUB_EVENT_PATH``) y el diff con git: no usan la API de GitHub ni tokens, y
el titulo y la descripcion nunca pasan por el shell.

Puertas:
    titulo      Conventional Commits con los tipos de ``.github/puertas.toml``,
                sin tildes y de 72 caracteres como mucho: es el commit en main.
                A Dependabot solo se le mira el formato.
    rama        ``<tipo>/<descripcion>``. Las de Dependabot van aparte.
    credito-ia  ningun Co-Authored-By de una IA, ni en la descripcion ni en los
                commits.
    changelog   si cambia algo que nota quien usa el proyecto (``visibles`` en
                ``.github/puertas.toml``), una entrada nueva en
                ``## [Sin publicar]`` de CHANGELOG.md.
    version     si publica una version (una seccion ``## vX.Y.Z (AAAA-MM-DD)`` nueva en
                CHANGELOG.md), que se pueda publicar tal cual, porque despues su
                etiqueta no se puede corregir. Y que el titulo del PR lo diga:
                ``chore: version X.Y.Z``.
    edad        cada imagen de contenedor nueva va por digest, tiene build arm64
                y al menos 7 dias. Se mira la fecha de la imagen, no la de la
                etiqueta: la espera de Dependabot no sirve con ghcr.io, y las
                imagenes oficiales se reconstruyen con la misma etiqueta. Si no
                la trae (las de distroless), vale la de cuando se subio.
    checks      cada check que exige ``.github/rulesets/main.json`` existe. Si se
                renombra un job, GitHub esperaria para siempre su resultado.

changelog y edad se saltan con una linea en la descripcion del PR, que queda en
el commit de main: ``Saltar puerta: edad - <motivo>``.

Uso, en la raiz del repo::

    puertas.py                      # todas
    puertas.py titulo changelog     # solo esas
    puertas.py --edad-de IMAGEN     # la fecha de una imagen, sin mirar ningun PR

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "version"))

from version import RE_NUMERO, Version, VersionError, la_de_este_commit

CONFIG = Path(".github/puertas.toml")
RULESET_MAIN = Path(".github/rulesets/main.json")
WORKFLOWS = Path(".github/workflows")
MAX_TITULO = 72
MUESTRA = 4  # cuantos archivos se nombran al fallar la puerta changelog
# El job con el que acaba cada workflow de este repo (docs/decisiones/0002).
RESULTADO = "Resultado"
EDAD_MINIMA = dt.timedelta(days=7)
# Una fecha anterior es de una imagen reproducible (1970) o falta: no vale.
FECHA_FIABLE = dt.datetime(2015, 1, 1, tzinfo=dt.UTC)
SIN_PERMISO = 401
# Donde se nombran imagenes: compose, Dockerfile y los propios workflows.
CON_IMAGENES = (
    ":(glob)**/*compose*.y*ml",
    ":(glob)**/*Dockerfile*",
    ":(glob)**/.github/workflows/*.y*ml",
)

# Vocales con tilde o dieresis, enies y signos de apertura (en minuscula y
# mayuscula), escritos con su codigo para que el script siga sin tildes.
RE_TILDES = re.compile(
    "[\u00e1\u00e9\u00ed\u00f3\u00fa\u00fc\u00f1\u00c1\u00c9\u00cd\u00d3\u00da\u00dc\u00d1\u00bf\u00a1]"
)
# La misma expresion que el hook sin-credito-ia de .pre-commit-config.yaml.
RE_CREDITO_IA = re.compile(
    r"(?im)(^co-authored-by:.*\b(claude|anthropic|openai|chatgpt|copilot|gemini|cursor|devin)\b"
    r"|generated (with|by) \[?(claude|chatgpt|copilot|gemini|cursor)"
    r"|noreply@anthropic\.com)"
)
RE_SALTO = re.compile(r"(?im)^saltar puerta: *([a-z-]+) *- *(\S.*?)\s*$")
RE_TITULO_VERSION = re.compile(rf"chore: version v?({RE_NUMERO.pattern})")
RE_SIN_PUBLICAR = re.compile(
    r"^## \[Sin publicar\][^\n]*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL
)
RE_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
RE_IMAGEN_FIJADA = re.compile(r"[\w.-]+(?:[:/][\w.-]+)*@sha256:[0-9a-f]{64}")
RE_CLAVE_IMAGE = re.compile(r"""^\s*(?:- )?image:\s*["']?([^\s"'#]+)""")
RE_FECHA = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)")
# Los workflows llevan sangria de 2: los jobs a 2 espacios, y sus claves a 4.
RE_INICIO_JOB = re.compile(r"^  (?=[A-Za-z_])", re.MULTILINE)
RE_NOMBRE_JOB = re.compile(r"^    name: *(.+?) *(?: #.*)?$", re.MULTILINE)
RE_USES_JOB = re.compile(r"^    uses: *([^\s#]+)", re.MULTILINE)
RE_BLOQUE_ON = re.compile(r"^on:(.*(?:\n(?:[ #].*)?)*)", re.MULTILINE)
RE_DISPARADOR = re.compile(r"^  ([a-z_]+):", re.MULTILINE)

MANIFIESTOS = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)


class FallaPuertaError(Exception):
    """Una puerta no se cumple; el texto dice por que y como arreglarlo."""


@dataclass(frozen=True)
class Config:
    """Lo propio de cada repo, de ``.github/puertas.toml``."""

    tipos: tuple[str, ...]
    visibles: tuple[str, ...]
    no_visibles: tuple[str, ...] = ()

    @classmethod
    def leer(cls, ruta: Path = CONFIG) -> Self:
        """Lee la configuracion de un archivo TOML.

        Args:
            ruta: el archivo; por defecto, ``.github/puertas.toml``.

        Returns:
            La configuracion.
        """
        datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
        return cls(
            tipos=tuple(datos["tipos"]),
            visibles=tuple(datos["visibles"]),
            no_visibles=tuple(datos.get("no_visibles", [])),
        )

    def patron(self, plantilla: str) -> re.Pattern[str]:
        """Compila ``plantilla`` con ``{tipos}`` sustituido por los tipos.

        Args:
            plantilla: la expresion regular, con el hueco ``{tipos}``.

        Returns:
            La expresion compilada.
        """
        return re.compile(plantilla.replace("{tipos}", "|".join(map(re.escape, self.tipos))))


# ---------------------------------------------------------------- titulo y rama


def comprobar_titulo(titulo: str, config: Config, *, dependabot: bool = False) -> str:
    """Comprueba el titulo del PR, que sera el del commit en main.

    Args:
        titulo: el titulo del PR.
        config: los tipos aceptados.
        dependabot: si el PR es de Dependabot (no se le mira la longitud).

    Returns:
        Lo que se comprobo.

    Raises:
        FallaPuertaError: si el titulo no cumple.
    """
    if RE_TILDES.search(titulo):
        msg = f"el titulo lleva tildes: {titulo!r} (es el commit en main, que va sin tildes)"
        raise FallaPuertaError(msg)
    if len(titulo) > MAX_TITULO and not dependabot:
        msg = f"el titulo tiene {len(titulo)} caracteres; como mucho {MAX_TITULO}"
        raise FallaPuertaError(msg)
    if not config.patron(r"^({tipos})(\([a-z0-9._/-]+\))?!?: \S.*$").match(titulo):
        msg = (
            f"el titulo no es Conventional Commits: {titulo!r}. "
            f"Forma: tipo(ambito): resumen, con tipo en {', '.join(config.tipos)}"
        )
        raise FallaPuertaError(msg)
    return f"titulo valido: {titulo}"


def comprobar_rama(rama: str, config: Config) -> str:
    """Comprueba el nombre de la rama del PR.

    Args:
        rama: la rama del PR.
        config: los tipos aceptados.

    Returns:
        Lo que se comprobo.

    Raises:
        FallaPuertaError: si la rama no sigue ``<tipo>/<descripcion>``.
    """
    if rama.startswith("dependabot/"):
        return f"rama de Dependabot: {rama}"
    if not config.patron(r"^({tipos})/[a-z0-9][a-z0-9._-]*$").match(rama):
        msg = (
            f"la rama {rama!r} no sigue <tipo>/<descripcion> (minusculas, numeros, '.', '_' "
            f"y '-'), con tipo en {', '.join(config.tipos)}"
        )
        raise FallaPuertaError(msg)
    return f"rama valida: {rama}"


def comprobar_credito_ia(cuerpo: str, mensajes: list[str]) -> str:
    """Comprueba que ni la descripcion ni los commits acrediten a una IA como autora.

    Args:
        cuerpo: la descripcion del PR.
        mensajes: los mensajes de sus commits.

    Returns:
        Lo que se comprobo.

    Raises:
        FallaPuertaError: si alguno acredita a una IA.
    """
    textos = [("la descripcion del PR", cuerpo)]
    textos += [(f"el commit {i}", mensaje) for i, mensaje in enumerate(mensajes, start=1)]
    malos = [donde for donde, texto in textos if RE_CREDITO_IA.search(texto)]
    if malos:
        msg = (
            f"acredita a una IA como autora en {', '.join(malos)}. Si ayudo, la ultima linea "
            "es 'Assisted-by: <herramienta>:<modelo>', nunca Co-Authored-By"
        )
        raise FallaPuertaError(msg)
    return f"sin credito a una IA como autora (descripcion y {len(mensajes)} commit(s))"


# ---------------------------------------------------------------- changelog


def saltos(cuerpo: str) -> dict[str, str]:
    """Las puertas que la descripcion pide saltar, con su motivo.

    Args:
        cuerpo: la descripcion del PR.

    Returns:
        ``{'changelog': motivo}`` por cada linea ``Saltar puerta: X - motivo``.
    """
    return {m.group(1).lower(): m.group(2) for m in RE_SALTO.finditer(cuerpo)}


def es_visible(ruta: str, config: Config) -> bool:
    """Dice si un cambio en ``ruta`` lo nota quien usa el proyecto.

    Args:
        ruta: la ruta del archivo, desde la raiz del repo.
        config: las rutas visibles y sus excepciones (``carpeta/`` o archivo).

    Returns:
        True si la ruta es visible.
    """

    def coincide(patron: str) -> bool:
        return ruta == patron or (patron.endswith("/") and ruta.startswith(patron))

    return not any(map(coincide, config.no_visibles)) and any(map(coincide, config.visibles))


def sin_publicar(texto: str) -> str | None:
    """Lo que hay bajo ``## [Sin publicar]`` hasta la siguiente seccion.

    Args:
        texto: el CHANGELOG.

    Returns:
        El contenido, sin espacios a los lados, o None si no hay seccion.
    """
    m = RE_SIN_PUBLICAR.search(texto)
    return m.group(1).strip() if m else None


def decidir_changelog(visibles: list[str], antes: str, despues: str, saltar: dict[str, str]) -> str:
    """Decide la puerta changelog.

    Args:
        visibles: los archivos del PR que nota quien usa el proyecto.
        antes: el CHANGELOG en la base del PR.
        despues: el CHANGELOG en la cabeza del PR.
        saltar: las puertas que la descripcion pide saltar.

    Returns:
        Lo que se decidio.

    Raises:
        FallaPuertaError: si hace falta entrada y no la hay.
    """
    if not visibles:
        return "nada de lo que cambia lo nota quien usa el proyecto: no hace falta entrada"
    if "changelog" in saltar:
        return f"saltada, con motivo: {saltar['changelog']}"
    nueva = sin_publicar(despues)
    if nueva is None:
        msg = "CHANGELOG.md no tiene la seccion '## [Sin publicar]'"
        raise FallaPuertaError(msg)
    if nueva == (sin_publicar(antes) or ""):
        muestra = ", ".join(visibles[:MUESTRA]) + (" y mas" if len(visibles) > MUESTRA else "")
        msg = (
            f"cambian archivos que nota quien usa el proyecto ({muestra}) y '## [Sin publicar]' "
            "de CHANGELOG.md no tiene ninguna entrada nueva. Anade una (ver CONTRIBUTING.md) o, "
            "si de verdad no hace falta, una linea en la descripcion: "
            "'Saltar puerta: changelog - <motivo>'"
        )
        raise FallaPuertaError(msg)
    return f"hay entrada nueva en [Sin publicar] (cambian {len(visibles)} archivo(s) visibles)"


# ---------------------------------------------------------------- version


def decidir_version(titulo: str, version: Version | None) -> str:
    """Decide la puerta version: lo que dice el titulo es lo que va a pasar.

    Args:
        titulo: el titulo del PR.
        version: la que publica, si publica alguna.

    Returns:
        Lo que se decidio.

    Raises:
        FallaPuertaError: si el titulo anuncia otra cosa.
    """
    if version:
        pide = f"chore: version {str(version)[1:]}"
        if titulo != pide:
            msg = f"al fusionarlo se publicaria la {version}: el titulo tiene que ser {pide!r}"
            raise FallaPuertaError(msg)
        return f"al fusionarlo se publica la {version}"
    if m := RE_TITULO_VERSION.fullmatch(titulo):
        msg = (
            f"el titulo anuncia una version, y CHANGELOG.md no trae la seccion "
            f"'## v{m.group(1)} (AAAA-MM-DD)'"
        )
        raise FallaPuertaError(msg)
    return "este PR no publica ninguna version"


# ---------------------------------------------------------------- edad de las imagenes


def imagenes_nuevas(diff: str) -> list[str]:
    """Las imagenes que nombran las lineas anadidas de un diff.

    Args:
        diff: la salida de ``git diff`` sobre los archivos que nombran imagenes.

    Returns:
        Cada referencia una vez. Las de ``image:`` van aunque no tengan digest,
        para que la puerta lo diga; un ``FROM`` sin digest puede ser otra etapa
        del mismo Dockerfile.
    """
    vistas: dict[str, None] = {}
    for linea in diff.splitlines():
        if not linea.startswith("+") or linea.startswith("+++"):
            continue
        texto = linea[1:]
        clave = RE_CLAVE_IMAGE.match(texto)
        for ref in RE_IMAGEN_FIJADA.findall(texto) or ([clave.group(1)] if clave else []):
            vistas.setdefault(ref)
    return list(vistas)


def partir_referencia(ref: str) -> tuple[str, str, str]:
    """Parte una referencia de imagen en registro, repositorio y digest.

    Args:
        ref: la referencia, como ``prom/prometheus:v3@sha256:...``.

    Returns:
        Por ejemplo, ``('registry-1.docker.io', 'prom/prometheus', 'sha256:...')``.

    Raises:
        FallaPuertaError: si no va fijada por digest.
    """
    nombre, _, digest = ref.partition("@")
    if not RE_DIGEST.fullmatch(digest):
        msg = f"{ref}: sin digest (las imagenes van por version y digest)"
        raise FallaPuertaError(msg)
    if nombre.rfind(":") > nombre.rfind("/"):
        nombre = nombre[: nombre.rfind(":")]
    primero, _, resto = nombre.partition("/")
    if resto and ("." in primero or ":" in primero or primero == "localhost"):
        registro = "registry-1.docker.io" if primero == "docker.io" else primero
        return registro, resto, digest
    return "registry-1.docker.io", nombre if "/" in nombre else f"library/{nombre}", digest


def leer_fecha(texto: str) -> dt.datetime | None:
    """Lee una fecha RFC 3339, con o sin fraccion (hasta nanosegundos).

    Args:
        texto: la fecha.

    Returns:
        La fecha en UTC, o None si no lo es.
    """
    m = RE_FECHA.fullmatch(texto)
    if not m:
        return None
    zona = "+00:00" if m.group(3) == "Z" else m.group(3)
    return dt.datetime.fromisoformat(m.group(1) + (m.group(2) or "")[:7] + zona).astimezone(dt.UTC)


def parametros_token(cabecera: str) -> tuple[str, dict[str, str]]:
    """Lee la cabecera con la que un registro dice donde pedir un token anonimo.

    Args:
        cabecera: ``WWW-Authenticate``, como ``Bearer realm="...",service="..."``.

    Returns:
        La direccion y sus parametros.

    Raises:
        FallaPuertaError: si pide otra clase de autenticacion.
    """
    parametros = dict(re.findall(r'(\w+)="([^"]*)"', cabecera))
    direccion = parametros.get("realm", "")
    if not cabecera.lower().startswith("bearer") or not direccion.startswith("https://"):
        msg = f"el registro pide una autenticacion que no se sabe usar: {cabecera!r}"
        raise FallaPuertaError(msg)
    return direccion, {k: v for k, v in parametros.items() if k in {"service", "scope"}}


class Registro:
    """Lectura anonima de un registro de imagenes (Docker Hub, ghcr.io...)."""

    def __init__(self, servidor: str, repo: str) -> None:
        """Prepara la lectura de un repositorio.

        Args:
            servidor: el servidor del registro.
            repo: el repositorio de la imagen.
        """
        self.base = f"https://{servidor}/v2/{repo}"
        self.token = ""

    def _pedir(self, ruta: str, aceptar: str) -> dict[str, Any]:
        peticion = urllib.request.Request(
            f"{self.base}/{ruta}", headers={"Accept": aceptar, "User-Agent": "puertas-del-pr"}
        )
        if self.token:
            # Sin reenvio en las redirecciones: Docker Hub manda los blobs a una
            # URL firmada de otro dominio, que rechaza un segundo token.
            peticion.add_unredirected_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(peticion, timeout=30) as respuesta:
            datos: dict[str, Any] = json.load(respuesta)
        return datos

    def pedir(self, ruta: str, aceptar: str = MANIFIESTOS) -> dict[str, Any]:
        """Pide un JSON al registro, con un token anonimo si hace falta.

        Args:
            ruta: ``manifests/<digest>`` o ``blobs/<digest>``.
            aceptar: los tipos que se aceptan.

        Returns:
            El JSON.
        """
        try:
            return self._pedir(ruta, aceptar)
        except urllib.error.HTTPError as error:
            if error.code != SIN_PERMISO or self.token:
                raise
            direccion, parametros = parametros_token(error.headers.get("WWW-Authenticate", ""))
        url = f"{direccion}?{urllib.parse.urlencode(parametros)}"
        with urllib.request.urlopen(url, timeout=30) as respuesta:
            datos = json.load(respuesta)
        self.token = str(datos.get("token") or datos.get("access_token") or "")
        return self._pedir(ruta, aceptar)


def fecha_de_subida(registro: Registro, digest: str) -> dt.datetime | None:
    """Cuando llego una imagen a su registro. Solo lo dicen los de Google.

    Args:
        registro: el registro.
        digest: el digest de la referencia.

    Returns:
        La fecha, o None si el registro no la dice.
    """
    fichas = registro.pedir("tags/list", "*/*").get("manifest", {})
    milisegundos = int(fichas.get(digest, {}).get("timeUploadedMs", 0))
    return dt.datetime.fromtimestamp(milisegundos / 1000, dt.UTC) if milisegundos else None


def fecha_imagen_arm64(ref: str) -> dt.datetime | None:
    """La fecha de la imagen linux/arm64 de una referencia.

    Es la de creacion. Las imagenes reproducibles, como las de distroless, llevan siempre la
    de 1970: de esas vale la de cuando se subieron, si el registro la dice.

    Args:
        ref: la referencia, con digest.

    Returns:
        La fecha, o None si no se sabe.

    Raises:
        FallaPuertaError: si no hay build arm64.
    """
    servidor, repo, digest = partir_referencia(ref)
    registro = Registro(servidor, repo)
    manifiesto = registro.pedir(f"manifests/{digest}")
    varias = "manifests" in manifiesto
    if varias:
        plataformas = {
            (m.get("platform", {}).get("os"), m.get("platform", {}).get("architecture")): m
            for m in manifiesto["manifests"]
        }
        if ("linux", "arm64") not in plataformas:
            msg = f"{ref}: no tiene build linux/arm64"
            raise FallaPuertaError(msg)
        elegido = plataformas["linux", "arm64"]
        manifiesto = registro.pedir(f"manifests/{elegido['digest']}")
    config = registro.pedir(f"blobs/{manifiesto['config']['digest']}", "*/*")
    if not varias and config.get("architecture") != "arm64":
        msg = f"{ref}: es de una sola arquitectura, y no es arm64"
        raise FallaPuertaError(msg)
    creada = leer_fecha(str(config.get("created", "")))
    if creada is None or creada < FECHA_FIABLE:
        creada = fecha_de_subida(registro, digest)
    return creada


def decidir_edad(
    imagenes: list[str],
    consultar: Callable[[str], dt.datetime | None],
    ahora: dt.datetime,
    saltar: dict[str, str],
) -> str:
    """Decide la puerta edad.

    Args:
        imagenes: las imagenes nuevas del PR.
        consultar: da la fecha de la imagen arm64 de una referencia.
        ahora: la hora de la comprobacion.
        saltar: las puertas que la descripcion pide saltar.

    Returns:
        Lo que se decidio.

    Raises:
        FallaPuertaError: si alguna imagen no cumple, o no se puede saber.
    """
    if not imagenes:
        return "no hay imagenes de contenedor nuevas"
    if "edad" in saltar:
        return f"saltada, con motivo: {saltar['edad']}"
    bien, mal = [], []
    for ref in imagenes:
        corta = ref.partition("@")[0]
        try:
            creada = consultar(ref)
        except FallaPuertaError as error:
            mal.append(str(error))
            continue
        except (OSError, ValueError, KeyError) as error:
            mal.append(f"{corta}: no se pudo leer su fecha en el registro ({error})")
            continue
        if creada is None or creada < FECHA_FIABLE:
            mal.append(f"{corta}: su fecha no es fiable ({creada}): miralo a mano")
        elif ahora - creada < EDAD_MINIMA:
            cumple = creada + EDAD_MINIMA
            mal.append(f"{corta}: cumple 7 dias el {cumple:%Y-%m-%d %H:%M} UTC")
        else:
            bien.append(f"{corta}, del {creada:%Y-%m-%d} ({(ahora - creada).days} dias)")
    if mal:
        msg = f"{'; '.join(mal)}. Para saltarla: 'Saltar puerta: edad - <motivo>'"
        raise FallaPuertaError(msg)
    return "; ".join(bien)


# ---------------------------------------------------------------- checks obligatorios


@dataclass(frozen=True)
class Job:
    """Un job de un workflow."""

    nombre: str
    llama: str = ""  # el workflow reutilizable al que llama, si llama a alguno


def jobs(workflow: str) -> list[Job]:
    """Los jobs de un workflow.

    Args:
        workflow: su YAML, con sangria de 2.

    Returns:
        Cada job con el nombre que se ve en el PR.
    """
    encontrados = []
    for bloque in RE_INICIO_JOB.split(workflow.partition("\njobs:")[2])[1:]:
        nombre, llama = RE_NOMBRE_JOB.search(bloque), RE_USES_JOB.search(bloque)
        encontrados.append(
            Job(
                nombre.group(1).strip("'\"") if nombre else bloque.partition(":")[0],
                llama.group(1).strip("'\"") if llama else "",
            )
        )
    return encontrados


def solo_se_llama(workflow: str) -> bool:
    """Dice si un workflow solo corre cuando otro lo llama.

    Args:
        workflow: su YAML.

    Returns:
        True si su unico disparador es ``workflow_call``.
    """
    bloque = RE_BLOQUE_ON.search(workflow)
    if not bloque:
        return False
    # En varias lineas, o en una: "on: workflow_call", "on: [push, workflow_call]".
    en_linea = bloque.group(1).partition("\n")[0].partition("#")[0]
    disparadores = RE_DISPARADOR.findall(bloque.group(1)) or re.findall(r"[a-z_]+", en_linea)
    return disparadores == ["workflow_call"]


def nombres_de_checks(raiz: Path) -> set[str]:
    """Los checks que salen en un PR del repo, con el nombre que les da GitHub.

    Un job que llama a un workflow reutilizable sale como ``<job> / <job de
    dentro>``. De uno que vive en otro repo solo se sabe su contrato: que acaba
    en el job ``Resultado``.

    Args:
        raiz: la raiz del repo.

    Returns:
        Los nombres.
    """
    nombres = set()
    for archivo in sorted((raiz / WORKFLOWS).glob("*.y*ml")):
        workflow = archivo.read_text(encoding="utf-8")
        if solo_se_llama(workflow):
            continue
        for job in jobs(workflow):
            if not job.llama:
                nombres.add(job.nombre)
            elif job.llama.startswith(("$/", "./")):
                llamado = (raiz / job.llama[2:]).read_text(encoding="utf-8")
                nombres |= {f"{job.nombre} / {dentro.nombre}" for dentro in jobs(llamado)}
            else:
                nombres.add(f"{job.nombre} / {RESULTADO}")
    return nombres


def comprobar_checks(raiz: Path = Path()) -> str:
    """Comprueba que cada check que exige main exista.

    Args:
        raiz: la raiz del repo.

    Returns:
        Lo que se comprobo.

    Raises:
        FallaPuertaError: si main exige un check que no sale en ningun PR.
    """
    if not (raiz / RULESET_MAIN).is_file():
        return f"este repo no versiona {RULESET_MAIN}"
    ruleset = json.loads((raiz / RULESET_MAIN).read_text(encoding="utf-8"))
    exigidos = [
        str(check["context"])
        for regla in ruleset["rules"]
        if regla["type"] == "required_status_checks"
        for check in regla["parameters"]["required_status_checks"]
    ]
    existen = nombres_de_checks(raiz)
    faltan = [check for check in exigidos if check not in existen]
    if faltan:
        msg = (
            f"{RULESET_MAIN} exige {faltan}, que no sale de ningun workflow: ningun PR podria "
            f"fusionarse. Los que hay: {sorted(existen)}"
        )
        raise FallaPuertaError(msg)
    return f"los {len(exigidos)} checks que exige main existen"


# ---------------------------------------------------------------- git y evento


def git(*args: str) -> str:
    """Corre git y devuelve su salida.

    Args:
        *args: los argumentos de git.

    Returns:
        La salida estandar.
    """
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def archivo_en(ref: str, ruta: str) -> str:
    """Un archivo tal como esta en un commit, o vacio si no existe alli.

    Args:
        ref: el commit.
        ruta: la ruta del archivo.

    Returns:
        Su contenido.
    """
    try:
        return git("show", f"{ref}:{ruta}")
    except subprocess.CalledProcessError:
        return ""


def puertas_del_pr(pr: dict[str, Any], config: Config) -> dict[str, Callable[[], str]]:
    """Prepara las puertas de un PR.

    Args:
        pr: el PR, como viene en el evento de GitHub.
        config: la configuracion del repo.

    Returns:
        Cada puerta, por su nombre y en orden.
    """
    base, cabeza = str(pr["base"]["sha"]), str(pr["head"]["sha"])
    cuerpo, rama = str(pr.get("body") or ""), str(pr["head"]["ref"])
    dependabot = pr["user"]["login"] == "dependabot[bot]"
    saltar = saltos(cuerpo)

    def la_que_trae() -> Version | None:
        # GitHub baja el PR ya fusionado: es el commit que tendria main.
        return la_de_este_commit() if archivo_en("HEAD", "CHANGELOG.md") else None

    def changelog() -> str:
        if dependabot:
            return "PR de Dependabot: su entrada la pone quien publica la version"
        with suppress(VersionError):  # lo dira la puerta version
            if la_que_trae():
                return "lo que cambia va en las notas de la version que publica"
        archivos = git("diff", "--name-only", f"{base}...{cabeza}").splitlines()
        visibles = [a for a in archivos if a and es_visible(a, config)]
        antes, despues = archivo_en(base, "CHANGELOG.md"), archivo_en(cabeza, "CHANGELOG.md")
        return decidir_changelog(visibles, antes, despues, saltar)

    def version() -> str:
        try:
            nueva = la_que_trae()
        except VersionError as error:
            raise FallaPuertaError(str(error)) from error
        if nueva and git("tag", "--list", str(nueva)):
            msg = f"la etiqueta {nueva} ya existe, y no se puede mover: publica la siguiente"
            raise FallaPuertaError(msg)
        return decidir_version(str(pr["title"]), nueva)

    def credito_ia() -> str:
        registro = git("log", "--format=%B%x00", f"{base}..{cabeza}")
        return comprobar_credito_ia(
            cuerpo, [m.strip() for m in registro.split("\x00") if m.strip()]
        )

    def edad() -> str:
        diff = git("diff", "-U0", f"{base}...{cabeza}", "--", *CON_IMAGENES)
        ahora = dt.datetime.now(dt.UTC)
        return decidir_edad(imagenes_nuevas(diff), fecha_imagen_arm64, ahora, saltar)

    return {
        "titulo": lambda: comprobar_titulo(str(pr["title"]), config, dependabot=dependabot),
        "rama": lambda: comprobar_rama(rama, config),
        "credito-ia": credito_ia,
        "changelog": changelog,
        "version": version,
        "edad": edad,
        "checks": comprobar_checks,
    }


def correr(pedidas: Iterable[str]) -> int:
    """Corre las puertas sobre el PR del evento de GitHub.

    Args:
        pedidas: los nombres de las puertas; ninguno, para correrlas todas.

    Returns:
        0 si todas pasan, 1 si alguna falla y 2 si no se pueden correr.
    """
    evento = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if "pull_request" not in evento:
        print("::error::las puertas solo tienen sentido en un PR: llamalas en pull_request")
        return 2
    if not CONFIG.is_file():
        print(f"::error::falta {CONFIG}, que dice los tipos y las rutas visibles de este repo")
        return 2
    acciones = puertas_del_pr(evento["pull_request"], Config.leer())
    elegidas = list(pedidas) or list(acciones)
    desconocidas = [puerta for puerta in elegidas if puerta not in acciones]
    if desconocidas:
        print(f"::error::puerta desconocida: {', '.join(desconocidas)}")
        return 2
    fallos = 0
    # Todas, aunque falle una: asi el PR muestra de una vez lo que hay que arreglar.
    for puerta in elegidas:
        try:
            print(f"  ok    {puerta}: {acciones[puerta]()}")
        except FallaPuertaError as error:
            fallos += 1
            print(f"  FALLA {puerta}: {error}")
            print(f"::error title=Puerta {puerta}::{error}")
    return 1 if fallos else 0


def main(argv: list[str]) -> int:
    """Interpreta los argumentos y corre lo pedido.

    Args:
        argv: los argumentos, sin el nombre del script.

    Returns:
        El codigo de salida.
    """
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if argv[:1] == ["--edad-de"]:
        for ref in argv[1:]:
            print(f"{fecha_imagen_arm64(ref)}  {ref}")
        return 0
    return correr(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
