#!/usr/bin/env bash
# Busca secretos en TODOS los commits del repo de la carpeta actual: uno borrado
# en un commit posterior sigue publicado en el historial. Las excepciones de cada
# repo van en su .gitleaks.toml o su .gitleaksignore.
set -euo pipefail
AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# Sin historial, gitleaks contesta "no leaks found" sobre lo unico que ve.
if [ "$(git rev-parse --is-shallow-repository)" != false ]; then
  echo "::error title=Secretos::el clon no trae todo el historial: hace falta fetch-depth: 0"
  exit 1
fi

bash "$AQUI/../../herramientas/herramienta.sh" gitleaks \
  git . --no-banner --redact --verbose
