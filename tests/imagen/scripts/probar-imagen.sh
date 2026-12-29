#!/usr/bin/env bash
# La imagen minima no tiene nada que correr: basta con que sea la que se pidio.
set -euo pipefail
usuario=$(docker image inspect --format '{{.Config.User}}' "$1")
if [ "$2" != buena ] || [ "$usuario" != 65532:65532 ]; then
  echo "FALLA: llega la etapa '$2', con el usuario '$usuario'" >&2
  exit 1
fi
echo "La imagen $1 es la de la etapa $2."
