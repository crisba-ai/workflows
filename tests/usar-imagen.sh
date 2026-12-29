#!/usr/bin/env bash
# Usa una imagen publicada como quien la despliega: la descarga por su digest, en las dos
# arquitecturas, y lee su SBOM y su provenance. Si le falta una pieza, falla.
#
#   usar-imagen.sh NOMBRE@DIGEST COMMIT
set -euo pipefail
IMAGEN=$1
COMMIT=$2

for plataforma in linux/amd64 linux/arm64; do
  docker pull --quiet --platform "$plataforma" "$IMAGEN"
  # Docker no deja que un digest sea dos imagenes: hay que soltar esta para bajar la otra.
  docker image rm "$IMAGEN" >/dev/null
  paquetes=$(docker buildx imagetools inspect "$IMAGEN" \
    --format "{{ json (index .SBOM \"$plataforma\").SPDX }}" | jq -r '.packages[].name')
  commit=$(docker buildx imagetools inspect "$IMAGEN" \
    --format "{{ json (index .Provenance \"$plataforma\").SLSA }}" |
    jq -r '.runDetails.metadata.buildkit_metadata.vcs.revision')
  if ! grep -qx media-types <<<"$paquetes" || [ "$commit" != "$COMMIT" ]; then
    echo "::error::$plataforma: dice que lleva '${paquetes//$'\n'/ }' y que sale de '$commit'"
    exit 1
  fi
done
echo "Se puede usar en las dos arquitecturas, y dice que lleva y de que commit sale."
