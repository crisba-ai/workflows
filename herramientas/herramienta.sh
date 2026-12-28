#!/usr/bin/env bash
# Corre un escaner de herramientas/Dockerfile sobre la carpeta actual, encerrado
# en su contenedor: el repo, de solo lectura; sin permisos de sistema; y sin red,
# salvo con --con-red. Si una version viniera manipulada, no podria cambiar el
# repo ni mandar su codigo fuera (docs/decisiones/0003).
#
#   herramienta.sh [--con-red] nombre [argumentos...]
set -euo pipefail
AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

RED=(--network none)
if [ "${1:-}" = --con-red ]; then
  RED=(--env GH_TOKEN) # el valor lo lee docker del entorno: no sale en la orden
  shift
fi
NOMBRE=${1:?uso: herramienta.sh [--con-red] nombre [argumentos...]}
shift

IMAGEN=$(awk -v nombre="$NOMBRE" '$1 == "FROM" && $4 == nombre { print $2 }' "$AQUI/Dockerfile")
if [ -z "$IMAGEN" ]; then
  echo "::error::$NOMBRE no esta en herramientas/Dockerfile"
  exit 2
fi

echo "== $NOMBRE (${IMAGEN%@*})"
exec docker run --rm --quiet "${RED[@]}" --read-only --tmpfs /tmp --cap-drop ALL \
  --security-opt no-new-privileges --volume "$PWD:/repo:ro" --workdir /repo \
  "$IMAGEN" "$@"
