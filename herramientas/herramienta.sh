#!/usr/bin/env bash
# Corre un escaner de herramientas/Dockerfile sobre la carpeta actual, encerrado
# en su contenedor: la carpeta, de solo lectura; sin permisos de sistema; y sin
# red. Si una version viniera manipulada, no podria cambiar el repo ni mandar su
# codigo fuera (docs/decisiones/0003).
#
#   herramienta.sh [opciones] nombre [argumentos...]
#
#   --con-red         puede salir a internet
#   --con-token       recibe GH_TOKEN
#   --datos CARPETA   la ve tambien, en /datos, de solo lectura
#   --cual            solo dice que imagen es: para las que lanza otro, como buildkit
set -euo pipefail
AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

RED=(--network none)
MAS=()
CUAL=
while :; do
  case "${1:-}" in
    --con-red) RED=() ;;
    --cual) CUAL=si ;;
    --con-token) MAS+=(--env GH_TOKEN) ;; # el valor lo lee docker del entorno: no sale en la orden
    --datos)
      datos=$(cd "$2" && pwd)
      MAS+=(--volume "$datos:/datos:ro")
      shift
      ;;
    *) break ;;
  esac
  shift
done
NOMBRE=${1:?uso: herramienta.sh [opciones] nombre [argumentos...]}
shift

IMAGEN=$(awk -v nombre="$NOMBRE" '$1 == "FROM" && $4 == nombre { print $2 }' "$AQUI/Dockerfile")
if [ -z "$IMAGEN" ]; then
  echo "::error::$NOMBRE no esta en herramientas/Dockerfile"
  exit 2
fi
if [ -n "$CUAL" ]; then
  echo "$IMAGEN"
  exit 0
fi

echo "== $NOMBRE (${IMAGEN%@*})" >&2 # por stdout, solo lo que diga el escaner
exec docker run --rm --quiet "${RED[@]}" "${MAS[@]}" --read-only --tmpfs /tmp --cap-drop ALL \
  --security-opt no-new-privileges --volume "$PWD:/repo:ro" --workdir /repo \
  "$IMAGEN" "$@"
