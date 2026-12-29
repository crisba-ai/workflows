"""Como se construye una imagen para publicarla, y que tiene que llevar (acciones/empaquetar).

Docker es de mentira (registro_de_mentira.py). Con el BuildKit de verdad lo prueba la CI, en
test_contenedores.py.
"""

import json
from pathlib import Path
from typing import Any

import empaquetar
import pytest
from fabrica import COMMIT, LA_IMAGEN, REPO, Fabrica, Registro, fabricar, origen

QUIEN = "https://github.com/x/y/.github/workflows/publicar.yml@refs/heads/main"


def correr(salida: Path, *mas: str) -> int:
    """Lo mismo que corre la accion."""
    fijos = ["--repo", REPO, "--commit", COMMIT, "--constructor", QUIEN]
    return empaquetar.main([*fijos, *mas, str(salida), "imagen:ci"])


def test_se_construye_una_vez_y_se_prueba_la_misma(registro: Registro, tmp_path: Path) -> None:
    digest = fabricar(registro.casa / "construida")
    salida = tmp_path / "imagen"
    assert correr(salida, "--carpeta", "servicio", "--etapa", "cpu", "--nombre", "api") == 0
    crear, construir, tirar, cargar = registro.ordenes()
    assert "--driver-opt image=moby/buildkit:v" in crear
    assert "@sha256:" in crear
    # Sin esto, el correo de quien hace el push acabaria dentro de la imagen.
    assert "--driver-opt provenance-add-gha=false" in crear
    assert construir.endswith(" servicio [BUILDX_GIT_CHECK_DIRTY=true]")
    assert "--builder un_buildkit --target cpu" in construir
    assert f"--provenance=mode=max,version=v1,builder-id={QUIEN}" in construir
    assert "--sbom=generator=docker/buildkit-syft-scanner:" in construir
    assert f",name=ghcr.io/duena/proyecto/api:{COMMIT} " in construir
    assert tirar == "docker buildx rm un_buildkit"
    assert cargar.startswith("docker load --input ")
    assert registro.salidas() == {"carpeta": str(salida), "digest": digest}


def test_de_la_raiz_y_sin_nombre(registro: Registro, tmp_path: Path) -> None:
    fabricar(registro.casa / "construida")
    assert correr(tmp_path / "imagen") == 0
    [construir] = registro.ordenes("buildx build")
    assert construir.endswith(" . [BUILDX_GIT_CHECK_DIRTY=true]")
    assert f",name=ghcr.io/duena/proyecto:{COMMIT} " in construir


@pytest.mark.parametrize(
    ("cambio", "dicho"),
    [
        ({"de": origen(commit="d" * 40)}, "su provenance dice que sale de"),
        ({"de": origen(repo="Duena/Proyecto2")}, "su provenance dice que sale de"),
        ({"de": origen(commit=f"{COMMIT}-dirty")}, "su provenance dice que sale de"),
        ({"de": {}}, "su provenance dice que sale de ? en ?, y tenia que"),
        ({"paquetes": []}, "su SBOM esta vacio"),
        ({"paquetes": [LA_IMAGEN]}, "su SBOM esta vacio"),
    ],
    ids=["otro commit", "otro repo", "no es tal cual", "sin repo", "sin paquetes", "solo ella"],
)
def test_unos_certificados_que_no_valen(
    registro: Registro,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    cambio: dict[str, Any],
    dicho: str,
) -> None:
    fabricar(registro.casa / "construida", **cambio)
    assert correr(tmp_path / "imagen") == 1
    assert f"::error title=Empaquetar::{dicho}" in capsys.readouterr().out
    assert not registro.ordenes("load")
    assert not (registro.casa / "salidas").exists()


def test_falta_un_certificado_o_es_de_otra(tmp_path: Path) -> None:
    fabrica = Fabrica(tmp_path)
    imagen, otra = fabrica.imagen("arm64"), fabrica.imagen("amd64")
    solo_uno = fabrica.certificados(imagen["digest"], {empaquetar.SBOM: {}})
    fabrica.indice([imagen, solo_uno])
    with pytest.raises(empaquetar.ImagenError, match=r"le falta https://slsa\.dev/provenance/v1$"):
        empaquetar.leer(tmp_path)

    # El manifiesto dice que son de esta, y por dentro hablan de otra.
    dos: dict[str, Any] = {empaquetar.SBOM: {}, empaquetar.PROVENANCE: {}}
    ajenos = fabrica.certificados(otra["digest"], dos)
    ajenos["annotations"]["vnd.docker.reference.digest"] = imagen["digest"]
    fabrica.indice([imagen, ajenos])
    with pytest.raises(empaquetar.ImagenError, match="le falta"):
        empaquetar.leer(tmp_path)

    suyos = fabrica.certificados(imagen["digest"], dos)
    for lleva in ([imagen], [suyos], [imagen, otra, suyos], [otra, suyos]):
        fabrica.indice(lleva)
        with pytest.raises(empaquetar.ImagenError, match="de una arquitectura, y llevar sus"):
            empaquetar.leer(tmp_path)


def test_una_pieza_cambiada_se_nota(tmp_path: Path) -> None:
    digest = fabricar(tmp_path)
    imagen = empaquetar.leer(tmp_path, digest)
    assert imagen.plataforma == "linux/arm64"
    for pieza in sorted(imagen.manifiestos | {digest}):
        archivo = tmp_path / "blobs" / pieza.replace(":", "/")
        bien = archivo.read_bytes()
        archivo.write_bytes(bien + b" ")
        with pytest.raises(empaquetar.ImagenError, match=f"no esta entera: {pieza}"):
            empaquetar.leer(tmp_path)
        archivo.write_bytes(bien)
    with pytest.raises(empaquetar.ImagenError, match="no es la imagen que se construyo"):
        empaquetar.leer(tmp_path, f"sha256:{'0' * 64}")


def test_un_digest_no_puede_ser_una_ruta(tmp_path: Path) -> None:
    fabricar(tmp_path)
    (tmp_path / "fuera").write_text("{}", encoding="utf-8")
    indice = {"manifests": [{"digest": "sha256:../../fuera"}]}
    (tmp_path / "index.json").write_text(json.dumps(indice), encoding="utf-8")
    with pytest.raises(empaquetar.ImagenError, match="no esta entera"):
        empaquetar.leer(tmp_path)


def test_si_no_se_construye_no_se_sigue(
    registro: Registro, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FALLA", "buildx build")
    assert correr(tmp_path / "imagen") == 1
    assert registro.ordenes("buildx rm"), "el BuildKit se tira tambien si algo falla"
    assert not registro.ordenes("load")
