#!/usr/bin/env python3
"""Que version publica un commit, segun su CHANGELOG.md.

Cuando
    Cuando trae una seccion ``## vX.Y.Z (AAAA-MM-DD)`` que el commit anterior no tenia. Solo ese:
    la etiqueta queda en el commit que la anuncia, y repetirlo da lo mismo.

Por que se mira dos veces
    La etiqueta de una version no se puede mover ni borrar: lo que este mal tiene que verse antes
    de fusionar. En un PR, GitHub baja el commit que quedaria en main, y la puerta ``version``
    (puertas.py) le hace esta misma pregunta.

Uso, en la raiz del repo::

    version.py

Deja las salidas ``version`` (vacia, si no hay nada que publicar) y ``notas``. Corre con Python
3.12 o posterior, sin instalar nada.
"""

import datetime as dt
import os
import re
import subprocess
import sys
import tomllib
import uuid
from dataclasses import dataclass
from pathlib import Path

CHANGELOG = "CHANGELOG.md"
SIN_PUBLICAR = "[Sin publicar]"
RE_SECCION = re.compile(r"^## +(.+?) *$", re.MULTILINE)
RE_NUMERO = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
RE_TITULO = re.compile(rf"v{RE_NUMERO.pattern} \((\d{{4}}-\d\d-\d\d)\)")


class VersionError(Exception):
    """No se puede publicar, o no se puede saber; el texto dice por que."""


@dataclass(frozen=True)
class Version:
    """Una version del CHANGELOG."""

    numero: tuple[int, ...]
    fecha: dt.date
    notas: str

    def __str__(self) -> str:
        """Su etiqueta, como ``v0.5.0``."""
        return etiqueta(self.numero)


def etiqueta(numero: tuple[int, ...]) -> str:
    """La etiqueta de un numero de version.

    Args:
        numero: como ``(0, 5, 0)``.

    Returns:
        Como ``v0.5.0``.
    """
    return f"v{'.'.join(map(str, numero))}"


def secciones(changelog: str) -> dict[str, str]:
    """Las secciones de un CHANGELOG, en su orden.

    Args:
        changelog: su texto.

    Returns:
        Lo que dice cada una, por su titulo.
    """
    _, *partes = RE_SECCION.split(changelog)
    return {t: texto.strip() for t, texto in zip(partes[::2], partes[1::2], strict=True)}


def leer(titulo: str, notas: str) -> Version | None:
    """La version de una seccion.

    Args:
        titulo: el de la seccion.
        notas: lo que dice.

    Returns:
        La version, o None si el titulo no es el de una.
    """
    if not (m := RE_TITULO.fullmatch(titulo)):
        return None
    *numero, dia = m.groups()
    try:
        return Version(tuple(map(int, numero)), dt.date.fromisoformat(dia), notas)
    except ValueError:  # un 30 de febrero
        return None


def siguientes(numero: tuple[int, ...]) -> list[tuple[int, ...]]:
    """Los numeros que pueden ir detras de otro: sube uno de los tres, y lo de su derecha, a cero.

    Args:
        numero: el ultimo.

    Returns:
        Los tres, del que menos sube al que mas.
    """
    mayor, menor, parche = numero
    return [(mayor, menor, parche + 1), (mayor, menor + 1, 0), (mayor + 1, 0, 0)]


def en_su_sitio(titulo: str, ahora: dict[str, str]) -> list[str]:
    """Si una version esta donde tiene que estar, con sus notas y sin dejarse nada.

    Args:
        titulo: el de su seccion.
        ahora: las secciones del CHANGELOG.

    Returns:
        Lo que hay que arreglar.
    """
    mal = []
    if [*ahora][:2] != [SIN_PUBLICAR, titulo]:
        mal.append(f"tiene que ir justo debajo de '## {SIN_PUBLICAR}', que se queda arriba")
    elif ahora[SIN_PUBLICAR]:
        mal.append(f"'## {SIN_PUBLICAR}' tiene que quedar vacio: lo que dice ya va en ella")
    if not ahora[titulo]:
        mal.append("no dice que cambia")
    return mal


def en_su_orden(version: Version, publicadas: dict[tuple[int, ...], Version]) -> list[str]:
    """Si una version va detras de la ultima.

    Args:
        version: la nueva.
        publicadas: las de antes, por su numero. La primera puede ser cualquiera.

    Returns:
        Lo que hay que arreglar.
    """
    if not publicadas:
        return []
    mal, ultima = [], publicadas[max(publicadas)]
    if version.numero not in (pueden := siguientes(ultima.numero)):
        una, otra, mas = map(etiqueta, pueden)
        mal.append(f"despues de la {ultima} va la {una}, la {otra} o la {mas}")
    if version.fecha < ultima.fecha:
        mal.append(f"su fecha es anterior a la de la {ultima}")
    return mal


def version_nueva(antes: str, despues: str, pyproject: str, hoy: dt.date) -> Version | None:
    """La version que un cambio anade a un CHANGELOG.

    Args:
        antes: el CHANGELOG sin el cambio. Vacio, si no habia: entonces no se publica nada.
        despues: el CHANGELOG con el.
        pyproject: el ``pyproject.toml`` con el cambio, o vacio si no hay.
        hoy: la fecha, en UTC.

    Returns:
        La version, o None si no anade ninguna.

    Raises:
        VersionError: si no se puede publicar asi.
    """
    if not antes:
        return None
    viejas, ahora = secciones(antes), secciones(despues)
    for titulo in ahora:
        if titulo not in {SIN_PUBLICAR, *viejas} and not leer(titulo, ""):
            msg = f"en {CHANGELOG}, '## {titulo}' no es '## vX.Y.Z (AAAA-MM-DD)'"
            raise VersionError(msg)
    publicadas = {v.numero: v for t, notas in viejas.items() if (v := leer(t, notas))}
    nuevas = {
        t: v for t, notas in ahora.items() if (v := leer(t, notas)) and v.numero not in publicadas
    }
    if not nuevas:
        return None
    if len(nuevas) > 1:
        juntas = " y ".join(map(str, nuevas.values()))
        msg = f"{CHANGELOG} trae la {juntas}: se publican de una en una"
        raise VersionError(msg)
    [(titulo, version)] = nuevas.items()
    mal = en_su_sitio(titulo, ahora) + en_su_orden(version, publicadas)
    # Un dia de margen: donde se escribe puede ser ya manana.
    if version.fecha > hoy + dt.timedelta(days=1):
        mal.append("su fecha todavia no ha llegado")
    dice = str(tomllib.loads(pyproject).get("project", {}).get("version", ""))
    # Un "0" es de un repo que no es un paquete y solo declara ahi sus herramientas.
    if RE_NUMERO.fullmatch(dice) and f"v{dice}" != str(version):
        mal.append(f"pyproject.toml dice {dice} (se cambia con: uv version {str(version)[1:]})")
    if mal:
        msg = f"la {version} no se puede publicar asi: {'; '.join(mal)}"
        raise VersionError(msg)
    return version


# ---------------------------------------------------------------- en main


def git(*args: str) -> str | None:
    """Pregunta a git.

    Args:
        *args: los argumentos.

    Returns:
        Lo que contesta, o None si falla: ese commit o ese archivo no existe.
    """
    hecho = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    return hecho.stdout if hecho.returncode == 0 else None


def la_de_este_commit() -> Version | None:
    """La version que trae el commit que se ha bajado, frente al anterior de main.

    Returns:
        La version, o None si no trae ninguna.

    Raises:
        VersionError: si no se puede publicar, o falta algo para saberlo.
    """
    despues = git("show", f"HEAD:{CHANGELOG}")
    if despues is None:
        msg = f"falta {CHANGELOG}, que es donde se anuncian las versiones"
        raise VersionError(msg)
    corto = git("rev-parse", "--is-shallow-repository") == "true\n"
    if corto and git("rev-parse", "--verify", "HEAD^1") is None:
        msg = "falta el commit anterior: actions/checkout necesita 'fetch-depth: 2'"
        raise VersionError(msg)
    antes, pyproject = git("show", f"HEAD^1:{CHANGELOG}"), git("show", "HEAD:pyproject.toml")
    return version_nueva(antes or "", despues, pyproject or "", dt.datetime.now(dt.UTC).date())


def apuntar(**salidas: str) -> None:
    """Deja las salidas del paso, que pueden tener varias lineas.

    La marca que cierra cada una es al azar: lo que diga un CHANGELOG no puede cerrarla antes y
    anadir otra por su cuenta.

    Args:
        **salidas: cada una, por su nombre.
    """
    marca = uuid.uuid4().hex
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as archivo:
        archivo.writelines(f"{n}<<{marca}\n{valor}\n{marca}\n" for n, valor in salidas.items())


def main() -> int:
    """Dice que version hay que publicar.

    Returns:
        0 si se sabe, tambien si no hay ninguna.
    """
    try:
        version = la_de_este_commit()
    except VersionError as error:
        print(f"::error title=Version::{error}")
        return 1
    if version:
        print(f"Este commit trae la {version}, del {version.fecha}.")
    else:
        print("Este commit no trae ninguna version nueva: no hay nada que publicar.")
    apuntar(version=str(version or ""), notas=version.notas if version else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
