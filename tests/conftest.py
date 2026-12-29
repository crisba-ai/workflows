"""El docker de mentira, para todas las pruebas."""

from pathlib import Path

import pytest
from ayudas import DOCKER, Lanzador


@pytest.fixture
def lanzar(tmp_path: Path) -> Lanzador:
    """Un docker de mentira, y donde apunta lo que le piden."""
    binarios, apuntes = tmp_path / "bin", tmp_path / "apuntes"
    binarios.mkdir()
    apuntes.mkdir()
    (binarios / "docker").write_text(DOCKER, encoding="utf-8")
    (binarios / "docker").chmod(0o755)
    # pytest la hace solo para quien la corre, y el docker de mentira se quejaria.
    tmp_path.chmod(0o755)
    return Lanzador(binarios, apuntes)
