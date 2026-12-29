"""Imagenes fabricadas para las pruebas de publicar, y el taller donde se usan.

Cada una es una carpeta OCI como la que deja BuildKit: una imagen de una arquitectura, con su
SBOM y su provenance en un manifiesto aparte, y un indice que lo junta todo.
"""

import gzip
import hashlib
import io
import json
import tarfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from empaquetar import PROVENANCE, SBOM

REPO = "Duena/Proyecto"
COMMIT = "c" * 40
MANIFIESTO = "application/vnd.oci.image.manifest.v1+json"
PURL = {"referenceType": "purl", "referenceLocator": "pkg:deb/debian/media-types@13.0.0"}
# Syft cuenta tambien la propia imagen, sin identificador.
LA_IMAGEN: dict[str, Any] = {"name": "sbom"}
PAQUETES = ({"name": "media-types", "externalRefs": [PURL]}, LA_IMAGEN)


def origen(repo: str = REPO, commit: str = COMMIT) -> dict[str, str]:
    """De donde dice la provenance que sale la imagen, como lo apunta Buildx."""
    return {"source": f"https://github.com/{repo}", "revision": commit}


@dataclass(frozen=True)
class Fabrica:
    """Escribe piezas en una carpeta OCI."""

    carpeta: Path

    def pieza(self, contenido: bytes | dict[str, Any], **mas: object) -> dict[str, Any]:
        """Guarda una pieza y devuelve su ficha."""
        datos = contenido if isinstance(contenido, bytes) else json.dumps(contenido).encode()
        nombre = hashlib.sha256(datos).hexdigest()
        blobs = self.carpeta / "blobs/sha256"
        blobs.mkdir(parents=True, exist_ok=True)
        (blobs / nombre).write_bytes(datos)
        return {"digest": f"sha256:{nombre}", "size": len(datos), **mas}

    def imagen(self, arquitectura: str) -> dict[str, Any]:
        """Una imagen con una capa repetida, como dos RUN que no cambian nada."""
        capa = io.BytesIO()
        with tarfile.open(fileobj=capa, mode="w") as tar:
            tar.addfile(tarfile.TarInfo(f"es-de-{arquitectura}"))
        sin_comprimir = f"sha256:{hashlib.sha256(capa.getvalue()).hexdigest()}"
        ficha = self.pieza(gzip.compress(capa.getvalue(), mtime=0))
        config = {"architecture": arquitectura, "rootfs": {"diff_ids": [sin_comprimir] * 2}}
        manifiesto = {"config": self.pieza(config), "layers": [ficha, ficha]}
        plataforma = {"os": "linux", "architecture": arquitectura}
        return self.pieza(manifiesto, mediaType=MANIFIESTO, platform=plataforma)

    def certificados(self, de: str, contenidos: dict[str, Any]) -> dict[str, Any]:
        """El manifiesto con los certificados de una imagen."""
        capas = [
            self.pieza(
                {
                    "subject": [{"name": "pkg:docker/x", "digest": {"sha256": de[7:]}}],
                    "predicateType": tipo,
                    "predicate": contenido,
                },
                mediaType="application/vnd.in-toto+json",
                annotations={"in-toto.io/predicate-type": tipo},
            )
            for tipo, contenido in contenidos.items()
        ]
        return self.pieza(
            {"config": self.pieza({}), "layers": capas},
            mediaType=MANIFIESTO,
            annotations={
                "vnd.docker.reference.type": "attestation-manifest",
                "vnd.docker.reference.digest": de,
            },
            platform={"os": "unknown", "architecture": "unknown"},
        )

    def indice(self, manifiestos: Iterable[dict[str, Any]]) -> str:
        """Lo junta todo, y devuelve su digest."""
        ficha = self.pieza({"manifests": list(manifiestos)})
        (self.carpeta / "index.json").write_text(json.dumps({"manifests": [ficha]}), "utf-8")
        return str(ficha["digest"])


def fabricar(
    carpeta: Path,
    arquitectura: str = "arm64",
    *,
    de: dict[str, str] | None = None,
    paquetes: Iterable[dict[str, Any]] = PAQUETES,
) -> str:
    """Una imagen entera, con sus dos certificados.

    Args:
        carpeta: donde queda.
        arquitectura: la suya.
        de: de donde dice su provenance que sale.
        paquetes: lo que dice su SBOM que lleva.

    Returns:
        Su digest.
    """
    fabrica = Fabrica(carpeta)
    imagen = fabrica.imagen(arquitectura)
    vcs = origen() if de is None else de
    # Si Buildx no encuentra el repo de git, no hay "vcs".
    como = {"metadata": {"buildkit_metadata": {"vcs": vcs} if vcs else {}}}
    certificados = {SBOM: {"packages": list(paquetes)}, PROVENANCE: {"runDetails": como}}
    return fabrica.indice([imagen, fabrica.certificados(imagen["digest"], certificados)])


@dataclass
class Registro:
    """El docker y el gh de mentira: lo que se les ha pedido y lo que guardan."""

    casa: Path

    def ordenes(self, que: str = "") -> list[str]:
        """Lo que se ha pedido y lleva ese texto."""
        apuntes = self.casa / "ordenes.jsonl"
        lineas = apuntes.read_text("utf-8").splitlines() if apuntes.is_file() else []
        return [
            orden for orden in (" ".join(json.loads(linea)) for linea in lineas) if que in orden
        ]

    def versiones(self, imagen: str) -> list[dict[str, Any]]:
        """Lo que hay publicado de una imagen."""
        archivo = self.casa / "versiones.json"
        datos = json.loads(archivo.read_text("utf-8")) if archivo.is_file() else {}
        suyas: list[dict[str, Any]] = datos.get(imagen, [])
        return suyas

    def poner(self, imagen: str, versiones: list[dict[str, Any]]) -> None:
        """Cambia lo que hay publicado."""
        (self.casa / "versiones.json").write_text(json.dumps({imagen: versiones}), "utf-8")

    def leer(self, digest: str) -> dict[str, Any]:
        """Un manifiesto publicado."""
        datos: dict[str, Any] = json.loads((self.casa / digest).read_bytes())
        return datos

    def salidas(self) -> dict[str, str]:
        """Lo que el paso le deja a los siguientes."""
        lineas = (self.casa / "salidas").read_text("utf-8").splitlines()
        return dict(linea.split("=", 1) for linea in lineas)
