#!/usr/bin/env python3
"""Las vulnerabilidades de una imagen de contenedor recien construida.

De la imagen saca que lleva dentro (los paquetes del sistema, el propio Python y lo de
PyPI que no esta en ``uv.lock``) y pregunta por ello a osv.dev, con osv-scanner.

Que se pregunta
    Solo nombres y versiones, y en dos pasos: el que lee la imagen no tiene red, y el que
    tiene red no ve la imagen, solo esa lista. Lo de ``uv.lock`` no se pregunta aqui, que
    ya lo hace dependencias.py; y lo que podria llevar un nombre privado, tampoco.

Que para un PR
    Lo que trae el y ya tiene arreglo. Una imagen base arrastra siempre vulnerabilidades
    que su distribucion no ha arreglado: esas se cuentan, y nada mas. Para saber que trae
    el PR se construye tambien la imagen de antes, y solo si hace falta: cuando la de ahora
    lleva algo que ya tiene arreglo.

Excepciones
    En el ``osv-scanner.toml`` que hay junto al Dockerfile, como las de dependencias.py.

Uso, en la carpeta del Dockerfile y con la imagen ya construida::

    imagen.py NOMBRE [ETAPA]

Corre con Python 3.12 o posterior, sin instalar nada.
"""

import dataclasses
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dependencias"))

from dependencias import (
    EXCEPCIONES,
    HERRAMIENTA,
    Problema,
    SinRespuestaError,
    de_pypi,
    decir,
    escanear,
    exigir_vistos,
    git,
    normal,
    orden,
    pasar_excepciones,
    problemas_de,
)

ARCHIVO = "imagen.tar"
LISTA = "paquetes.json"
# Asi llama osv.dev al interprete de Python: osv-scanner no lo ve en la imagen.
PYTHON = ("Bitnami", "python")
# La cabecera que dice su version va con cada Python completo: el de uv y el de la imagen
# oficial. El de /usr/include es un paquete de Debian o de Ubuntu, que lo arreglan sin
# cambiarle la version: de ese ya habla el paquete.
RE_CABECERA = re.compile(r"^(?!usr/include/)(?:.*/)?include/python3\.\d+t?/patchlevel\.h$")
RE_VERSION = re.compile(r'^#define\s+PY_VERSION\s+"([^"+]+)', re.MULTILINE)


class Paquete(NamedTuple):
    """Algo que lleva la imagen, con el nombre que le da osv.dev."""

    sistema: str  # Debian:13, PyPI...
    nombre: str
    version: str


# ---------------------------------------------------------------- que lleva la imagen


def contenido(imagen: str, lock: Path, carpeta: Path) -> tuple[set[Paquete], Counter[str]]:
    """Lo que lleva una imagen y se puede preguntar.

    Args:
        imagen: su nombre en Docker.
        lock: el ``uv.lock`` del proyecto, que puede no existir.
        carpeta: donde guardarla; el contenedor no ve otra cosa.

    Returns:
        Los paquetes, y de que clase son los que se quedan sin mirar.

    Raises:
        SinRespuestaError: si osv-scanner no la entiende.
    """
    archivo = carpeta / ARCHIVO
    subprocess.run(["docker", "save", f"--output={archivo}", imagen], check=True)
    # Docker la deja solo para quien la guarda, y dentro del contenedor corre otro usuario.
    archivo.chmod(0o644)
    # Con --offline busca los fallos en una base de datos local, que aqui no hay: se quita
    # ese paso, y queda la lista.
    linea = ["bash", str(HERRAMIENTA), "osv-scanner", "scan", "image"]
    linea += ["--offline", "--x-disable-plugins=vulnmatch/osvlocal"]
    linea += ["--format=json", "--all-packages", "--archive", ARCHIVO]
    informe = subprocess.run(linea, cwd=carpeta, stdout=subprocess.PIPE, text=True, check=False)
    if informe.returncode != 0:
        msg = f"osv-scanner no ve que paquetes lleva {imagen} (arriba, por que)"
        raise SinRespuestaError(msg)
    paquetes = {Paquete(*PYTHON, version) for version in pythons(archivo)}
    archivo.unlink()
    aparte = del_lock(lock.read_text(encoding="utf-8")) if lock.is_file() else None
    sin_mirar: Counter[str] = Counter()
    for resultado in json.loads(informe.stdout)["results"]:
        for visto in resultado["packages"]:
            datos = visto["package"]
            paquete = Paquete(datos["ecosystem"], datos["name"], datos["version"])
            if resultado["source"]["type"] == "os":
                paquetes.add(paquete)
            elif paquete.sistema != "PyPI" or aparte is None:
                sin_mirar[paquete.sistema] += 1
            elif not aparte & {(normal(paquete.nombre), v) for v in (paquete.version, "")}:
                paquetes.add(paquete)
    return paquetes, sin_mirar


def del_lock(lock: str) -> set[tuple[str, str]]:
    """Lo de un uv.lock, que no se pregunta aqui.

    Args:
        lock: el ``uv.lock``.

    Returns:
        El nombre y la version de lo que viene de PyPI, que ya lo mira dependencias.py. De
        lo demas, solo el nombre, con cualquier version: puede ser privado.
    """
    _, publicos, _ = de_pypi(lock)
    todos = {paquete["name"] for paquete in tomllib.loads(lock).get("package", [])}
    return publicos | {(nombre, "") for nombre in todos - {nombre for nombre, _ in publicos}}


def pythons(imagen: Path) -> set[str]:
    """Las versiones de Python que lleva una imagen.

    Args:
        imagen: la imagen, guardada con ``docker save``.

    Returns:
        Las versiones, como ``3.14.10``.
    """
    versiones = {}
    with tarfile.open(imagen) as archivo:
        [manifiesto] = json.load(_abrir(archivo, "manifest.json"))
        for capa in manifiesto["Layers"]:
            with tarfile.open(fileobj=_abrir(archivo, capa)) as dentro:
                for miembro in dentro:
                    ruta = miembro.name.removeprefix("./").removeprefix("/")
                    if miembro.isfile() and RE_CABECERA.search(ruta):
                        texto = _abrir(dentro, miembro).read().decode()
                        # Una capa puede cambiar el de otra de mas abajo: vale el ultimo.
                        versiones[ruta] = RE_VERSION.findall(texto)
    return {version for encontradas in versiones.values() for version in encontradas}


def _abrir(archivo: tarfile.TarFile, miembro: str | tarfile.TarInfo) -> IO[bytes]:
    abierto = archivo.extractfile(miembro)
    if abierto is None:
        msg = f"la imagen no tiene la forma que se espera: {miembro}"
        raise SinRespuestaError(msg)
    return abierto


# ---------------------------------------------------------------- sus vulnerabilidades


def vulnerabilidades(paquetes: set[Paquete], carpeta: Path) -> list[Problema]:
    """Pregunta por unos paquetes.

    Args:
        paquetes: los paquetes.
        carpeta: donde se deja la lista; el contenedor no ve otra cosa.

    Returns:
        Sus vulnerabilidades conocidas.
    """
    if not paquetes:
        return []
    lista = [
        {"package": {"ecosystem": p.sistema, "name": p.nombre, "version": p.version}}
        for p in sorted(paquetes)
    ]
    # El mismo formato en el que contesta osv-scanner: tambien lo sabe leer.
    texto = json.dumps({"results": [{"packages": lista}]})
    (carpeta / LISTA).write_text(texto, encoding="utf-8")
    informe = escanear(carpeta, [f"osv-scanner:{LISTA}"], licencias=False).get(LISTA, [])
    exigir_vistos({(p.nombre, p.version) for p in paquetes}, informe)
    return [
        _en_su_serie(problema)
        if (paquete["package"]["ecosystem"], paquete["package"]["name"]) == PYTHON
        else problema
        for paquete in informe
        for problema in problemas_de([paquete])
    ]


def _en_su_serie(problema: Problema) -> Problema:
    """Deja los arreglos de la misma serie: de Python 3.14 a la 3.15 no se pasa por un parche."""
    serie = problema.version.rpartition(".")[0] + "."
    arreglos = tuple(a for a in problema.arreglos or () if a.startswith(serie))
    return dataclasses.replace(problema, arreglos=arreglos)


def por_paquete(problemas: Iterable[Problema]) -> list[str]:
    """Una linea por paquete: sus vulnerabilidades se arreglan juntas, con otra version.

    Args:
        problemas: vulnerabilidades que ya tienen arreglo.

    Returns:
        Las lineas.
    """
    grupos: dict[tuple[str, str], list[Problema]] = defaultdict(list)
    for problema in problemas:
        grupos[problema.paquete, problema.version].append(problema)
    lineas = []
    for (paquete, version), suyas in sorted(grupos.items()):
        if len(suyas) == 1:
            lineas.append(str(suyas[0]))
            continue
        ultima = max((a for p in suyas for a in p.arreglos or ()), key=orden)
        peor = max(suyas, key=lambda p: p.gravedad)
        lineas.append(
            f"{paquete} {version}: {len(suyas)} vulnerabilidades, arregladas todas en {ultima}. "
            f"La peor, {peor.detalle}"
        )
    return lineas


# ---------------------------------------------------------------- la imagen de antes


def anterior() -> str:
    """El commit con el que se compara.

    En un PR, GitHub prueba la fusion: su primer padre es el main de ahora. En main, el
    commit anterior.

    Returns:
        El commit, o vacio si el repo no tiene ninguno antes.

    Raises:
        SinRespuestaError: si lo tiene, pero no esta aqui.
    """
    try:
        return git("rev-parse", "--quiet", "--verify", "HEAD^1").strip()
    except subprocess.CalledProcessError:
        if git("rev-parse", "--is-shallow-repository").strip() == "true":
            msg = "falta el commit anterior: actions/checkout necesita 'fetch-depth: 2'"
            raise SinRespuestaError(msg) from None
        return ""


@contextmanager
def arbol_de(commit: str) -> Iterator[Path]:
    """Los archivos del repo en otro commit, en una carpeta aparte.

    Args:
        commit: el commit.

    Yields:
        La carpeta.
    """
    with tempfile.TemporaryDirectory() as temporal:
        arbol = str(Path(temporal, "antes"))
        git("worktree", "add", "--quiet", "--detach", arbol, commit)
        try:
            yield Path(arbol)
        finally:
            git("worktree", "remove", "--force", arbol)


def vulnerabilidades_de_antes(
    commit: str, imagen: str, etapa: str, carpeta: Path
) -> list[Problema]:
    """Las de la imagen de otro commit, que se construye ahora.

    Args:
        commit: el commit.
        imagen: el nombre de la de ahora.
        etapa: la etapa del Dockerfile.
        carpeta: una carpeta vacia, la unica que vera el contenedor.

    Returns:
        Sus vulnerabilidades. Ninguna, si no se puede construir o leer: puede que no la
        hubiera, o que sea justo lo que arregla este cambio.
    """
    aqui = git("rev-parse", "--show-prefix").strip()
    imagen += "-antes"
    print(f"\nPara comparar, la imagen de antes ({commit[:7]}):")
    with arbol_de(commit) as arbol:
        linea = ["docker", "build", "--target", etapa, "--tag", imagen, str(arbol / aqui)]
        try:
            subprocess.run(linea, check=True)
            paquetes, _ = contenido(imagen, arbol / aqui / "uv.lock", carpeta)
        except (subprocess.CalledProcessError, SinRespuestaError):
            print("No se puede construir o leer: todo cuenta como nuevo.")
            return []
    return vulnerabilidades(paquetes, carpeta)


# ---------------------------------------------------------------- todo junto


def comprobar(imagen: str, etapa: str, carpeta: Path, dice: Callable[[str, str], None]) -> int:
    """Mira una imagen y dice lo que hay.

    Args:
        imagen: su nombre en Docker.
        etapa: la etapa del Dockerfile con la que se construyo; vacia, la ultima.
        carpeta: una carpeta vacia, para lo que veran los contenedores.
        dice: escribe en el PR; recibe el nivel y el texto.

    Returns:
        Cuantos problemas trae este cambio.
    """
    ahora, antes = carpeta / "ahora", carpeta / "antes"
    ahora.mkdir()
    antes.mkdir()
    paquetes, sin_mirar = contenido(imagen, Path("uv.lock"), ahora)
    if sin_mirar:
        clases = ", ".join(f"{clase} ({n})" for clase, n in sorted(sin_mirar.items()))
        dice("notice", f"sin mirar, por si su nombre es privado: {clases}")
    # Las excepciones, solo para la de ahora: de la de antes interesa todo lo que habia.
    fallos = pasar_excepciones(Path(), ahora)
    encontradas = vulnerabilidades(paquetes, ahora)
    con_arreglo = [problema for problema in encontradas if problema.arreglos]
    sin_arreglo = Counter(problema.paquete for problema in encontradas if not problema.arreglos)

    nuevas: list[Problema] = []
    commit = anterior()
    if con_arreglo and commit:
        habia = vulnerabilidades_de_antes(commit, imagen, etapa, antes)
        nuevas = [problema for problema in con_arreglo if not problema.ya_estaba(habia)]
    for linea in por_paquete(nuevas):
        fallos += 1
        dice("error", linea)
    por_que = "Ya estaba en main" if commit else "Es el primer commit"
    for linea in por_paquete(problema for problema in con_arreglo if problema not in nuevas):
        dice("warning", f"{linea}. {por_que}: no para este cambio")
    if sin_arreglo:
        cuales = ", ".join(f"{paquete} ({n})" for paquete, n in sin_arreglo.most_common())
        print(f"Sin arreglo publicado todavia: {cuales}")
    print(f"Paquetes mirados: {len(paquetes)}")
    return fallos


def main(argv: list[str]) -> int:
    """Comprueba una imagen.

    Args:
        argv: su nombre y, si hace falta, su etapa.

    Returns:
        0 si nada para este PR, 1 si algo lo para y 2 si no se pudo mirar.
    """
    imagen, etapa = [*argv, ""][:2]
    archivo = git("rev-parse", "--show-prefix").strip() + "Dockerfile"

    def dice(nivel: str, texto: str) -> None:
        decir(nivel, archivo, texto, "Imagen")

    with tempfile.TemporaryDirectory() as temporal:
        # Dentro del contenedor corre otro usuario, y sin permisos especiales.
        Path(temporal).chmod(0o755)
        try:
            fallos = comprobar(imagen, etapa, Path(temporal), dice)
        except SinRespuestaError as error:
            dice("error", str(error))
            return 2
    if fallos:
        print(
            "\nComo se arregla: con una imagen base mas nueva (otro digest en el FROM) o sin ese "
            f"paquete. Si no se puede, una excepcion en {EXCEPCIONES}, con su motivo: "
            "https://github.com/crisba-ai/workflows#excepciones"
        )
        return 1
    print("\nNada que pare este cambio.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
