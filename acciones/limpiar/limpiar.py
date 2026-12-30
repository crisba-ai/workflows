#!/usr/bin/env python3
"""Borra de GHCR las imagenes viejas que ya no usa nadie.

Que se queda
    Lo de los ultimos 30 dias; las 10 ultimas, tengan la edad que tengan; y cualquiera con otra
    etiqueta ademas de la de su commit: una version, o la del sitio donde esta desplegada.

Por que no se borra sin mas lo que no tiene etiqueta
    En GHCR, cada arquitectura y cada certificado cuentan aparte y no llevan etiqueta: son
    piezas de una imagen que si la lleva, y sin ellas no se puede descargar. Aqui se pregunta
    de que esta hecha cada imagen que se queda, y eso no se toca.

Si algo falla antes de saber que se queda, no se borra nada. Y lo borrado se puede recuperar
desde la web de GitHub durante 30 dias.

Por que se mira si se ha borrado
    A quien no deja borrar, GitHub puede contestarle 404, "no existe": lo mismo que si ya no
    estuviera. Entonces se pregunta por ella, y si sigue ahi es un error.

Uso, con ``GH_TOKEN``::

    limpiar.py [--dias 30] [--ultimas 10] ghcr.io/DUENO/REPO

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import argparse
import datetime as dt
import re
import subprocess
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "publicar"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "empaquetar"))

from empaquetar import ImagenError
from publicar import NoExisteError, Version, api, entrar, piezas, ruta_de, versiones

RE_COMMIT = re.compile(r"[0-9a-f]{40}")


def sobran(
    todas: list[Version], piezas_de: Callable[[str], set[str]], limite: dt.datetime, ultimas: int
) -> list[Version]:
    """Lo que se puede borrar.

    Args:
        todas: lo que hay publicado.
        piezas_de: dice de que esta hecha una imagen, por su digest.
        limite: lo posterior a esta fecha se queda.
        ultimas: cuantas se quedan aunque sean anteriores.

    Returns:
        Las versiones que sobran. Primero las imagenes y luego sus piezas: si se corta a medias,
        no queda una imagen con etiqueta a la que le falten.
    """
    imagenes = sorted((v for v in todas if v.etiquetas), key=lambda v: v.fecha, reverse=True)
    solo_commit = [v for v in imagenes if all(map(RE_COMMIT.fullmatch, v.etiquetas))]
    se_quedan = [
        v
        for v in imagenes
        if v not in solo_commit or v in solo_commit[:ultimas] or v.fecha > limite
    ]
    intocables = {v.digest for v in se_quedan}
    for imagen in se_quedan:
        intocables |= piezas_de(imagen.digest)
    viejas = [v for v in todas if v.digest not in intocables and v.fecha <= limite]
    return sorted(viejas, key=lambda v: not v.etiquetas)


def sigue(ruta: str) -> bool:
    """Si una version sigue publicada.

    Args:
        ruta: la suya en la API.

    Returns:
        False si ya no esta, o si GitHub la ensena con la fecha en que se borro.
    """
    try:
        return not api(ruta).get("deleted_at")
    except NoExisteError:
        return False


def borrar(imagen: str, version: Version) -> bool:
    """Borra una version, y no da por hecho que se ha borrado.

    Args:
        imagen: como ``ghcr.io/dueno/repo``.
        version: la que sobra.

    Returns:
        True si la ha borrado. False si ya no estaba: otra carrera se ha adelantado.

    Raises:
        ImagenError: si GitHub no deja.
    """
    ruta = f"{ruta_de(imagen)}/{version.id}"
    try:
        api(ruta, "--method", "DELETE")
    except NoExisteError as error:
        if sigue(ruta):
            msg = (
                f"GitHub no deja borrar {version.digest}: contesta que no existe, y sigue ahi. "
                "El token necesita packages: write, y el repo, el rol Admin en el paquete "
                "(en su configuracion, Manage Actions access)."
            )
            raise ImagenError(msg) from error
        return False
    return True


def limpiar(imagen: str, limite: dt.datetime, ultimas: int) -> None:
    """Borra lo que sobra de una imagen.

    Args:
        imagen: como ``ghcr.io/dueno/repo``.
        limite: lo posterior a esta fecha se queda.
        ultimas: cuantas se quedan aunque sean anteriores.

    Raises:
        ImagenError: si GitHub no dice que hay publicado, o no deja borrar.
    """
    entrar(imagen.partition("/")[0])
    todas = versiones(imagen)
    if not todas:
        # Se limpia despues de publicar: algo hay. Callarlo pareceria "no sobra nada".
        msg = f"GitHub no ensena nada publicado en {imagen}"
        raise ImagenError(msg)
    borradas = 0
    for version in sobran(todas, partial(piezas, imagen), limite, ultimas):
        borrada = borrar(imagen, version)
        borradas += borrada
        como = "borrada" if borrada else "ya no estaba"
        print(f"{como}, del {version.fecha:%Y-%m-%d}: {version.digest}")
    print(f"{imagen}: {borradas} de {len(todas)} versiones borradas.")


def main(argv: list[str]) -> int:
    """Limpia una imagen.

    Args:
        argv: los argumentos.

    Returns:
        0 si no queda nada por borrar.
    """
    parser = argparse.ArgumentParser(description="Borra las imagenes viejas de un repo.")
    parser.add_argument("--dias", type=float, default=30, help="lo mas nuevo se queda")
    parser.add_argument("--ultimas", type=int, default=10, help="estas se quedan siempre")
    parser.add_argument("imagen", help="como ghcr.io/dueno/repo")
    args = parser.parse_args(argv)
    limite = dt.datetime.now(dt.UTC) - dt.timedelta(days=args.dias)
    try:
        limpiar(args.imagen, limite, args.ultimas)
    except ImagenError as error:
        print(f"::error title=Limpiar::{error}")
        return 1
    except subprocess.CalledProcessError as error:
        return int(error.returncode)  # lo que ha pasado ya lo ha dicho docker
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
