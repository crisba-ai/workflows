#!/usr/bin/env python3
"""Publica una version: su etiqueta, en un commit de main, y la release con sus notas.

Aqui no entra nada del proyecto
    El numero y las notas los saco otro job (version.py), que solo puede leer. Este es el unico
    que escribe en el repo.

La etiqueta no se mueve
    GitHub no deja, y aqui no se intenta: si ya esta en este commit se sigue, y si esta en otro
    es un error. Repetirlo no cambia nada.

Uso, con ``GH_TOKEN`` y las notas en ``NOTAS``::

    release.py --repo DUENO/REPO --commit SHA vX.Y.Z

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# GitHub puede tardar un momento en ensenar lo que acaba de hacer.
INTENTOS = 5
ESPERA = 2


class PublicarError(Exception):
    """La version no se ha publicado; el texto dice por que."""


class NoExisteError(PublicarError):
    """GitHub contesta que eso no existe."""


def api(ruta: str, crear: dict[str, str] | None = None) -> Any:  # noqa: ANN401 -- lo que conteste
    """Pregunta a la API de GitHub, o crea algo.

    Args:
        ruta: la ruta, sin el servidor.
        crear: los datos de lo que se crea.

    Returns:
        Lo que contesta.

    Raises:
        NoExisteError: si contesta que no existe.
        PublicarError: si falla por otra cosa.
    """
    linea = ["gh", "api", ruta]
    if crear:
        linea += ["--method", "POST", "--input", "-"]
    hecho = subprocess.run(
        linea, input=json.dumps(crear), capture_output=True, text=True, check=False
    )
    if hecho.returncode == 0:
        return json.loads(hecho.stdout)
    error = NoExisteError if "(HTTP 404)" in hecho.stderr else PublicarError
    raise error(hecho.stderr.strip())


def commit_de(repo: str, version: str) -> str | None:
    """En que commit esta la etiqueta de una version.

    Args:
        repo: el repo.
        version: la etiqueta.

    Returns:
        El commit, o None si todavia no existe.
    """
    try:
        apunta = api(f"repos/{repo}/git/ref/tags/{version}")["object"]
    except NoExisteError:
        return None
    if apunta["type"] == "tag":  # anotada, de una persona: apunta a una ficha, y esa al commit
        apunta = api(f"repos/{repo}/git/tags/{apunta['sha']}")["object"]
    return str(apunta["sha"])


def release_de(repo: str, version: str) -> dict[str, Any] | None:
    """La release de una version.

    Args:
        repo: el repo.
        version: su etiqueta.

    Returns:
        La release, como la da GitHub, o None si todavia no existe.
    """
    try:
        release: dict[str, Any] = api(f"repos/{repo}/releases/tags/{version}")
    except NoExisteError:
        return None
    return release


def crear(repo: str, commit: str, version: str, notas: str) -> None:
    """Crea la release. Si falta la etiqueta, la pone GitHub en ese commit.

    Args:
        repo: el repo.
        commit: el commit de la version.
        version: su etiqueta.
        notas: lo que cambia.

    Raises:
        PublicarError: si GitHub no deja.
    """
    datos = {"tag_name": version, "target_commitish": commit, "name": version, "body": notas}
    try:
        api(f"repos/{repo}/releases", datos)
    except PublicarError as error:
        msg = (
            f"GitHub no publica la {version}: {error}. Vuelve a lanzar este job. Si main ya tiene "
            "un commit posterior que cambia .github/workflows, seguira sin poder: el token de la "
            "CI no puede etiquetar uno anterior. Entonces, en otro PR, publica la siguiente."
        )
        raise PublicarError(msg) from error


def publicar(repo: str, commit: str, version: str, notas: str) -> str:
    """Publica una version, si no lo estaba ya, y comprueba como ha quedado.

    Args:
        repo: el repo.
        commit: el commit de la version.
        version: su etiqueta.
        notas: lo que cambia.

    Returns:
        La direccion de la release.

    Raises:
        PublicarError: si no se publica, o la etiqueta esta en otro commit.
    """
    puesta = commit_de(repo, version)
    if puesta not in {None, commit}:
        msg = (
            f"la etiqueta {version} ya esta en otro commit ({puesta}), y no se puede mover: "
            "publica la siguiente"
        )
        raise PublicarError(msg)
    release = release_de(repo, version)
    if release:
        print(f"La {version} ya estaba publicada.")
    else:
        crear(repo, commit, version, notas)
        print(f"Publicada la {version}, en {commit}.")
    for intento in range(INTENTOS):
        time.sleep(ESPERA if intento else 0)
        puesta, release = commit_de(repo, version), release_de(repo, version)
        if puesta and release and release["immutable"]:
            break
    if puesta != commit or not release:
        msg = f"GitHub no ensena la {version} en {commit}: su etiqueta, {puesta or 'en ninguno'}"
        raise PublicarError(msg)
    if not release["immutable"]:
        print(
            f"::warning title=Version::la release {version} se puede cambiar: en Settings falta "
            "encender las releases inmutables"
        )
    return str(release["html_url"])


def main(argv: list[str]) -> int:
    """Publica la version y dice donde esta.

    Args:
        argv: los argumentos.

    Returns:
        0 si esta publicada.
    """
    parser = argparse.ArgumentParser(description="Publica una version.")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("version", help="como v0.5.0")
    args = parser.parse_args(argv)
    try:
        direccion = publicar(args.repo, args.commit, args.version, os.environ["NOTAS"])
    except PublicarError as error:
        print(f"::error title=Version::{error}")
        return 1
    print(direccion)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as resumen:
        resumen.write(f"### Publicada la {args.version}\n\n<{direccion}>\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
