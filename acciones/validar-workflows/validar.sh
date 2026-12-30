#!/usr/bin/env bash
# Comprueba los workflows de CARPETAS (la raiz, si no se dice):
#   - actionlint: que esten bien escritos, tambien el shell de cada "run";
#   - zizmor: que sean seguros (Actions sin fijar por SHA, inyeccion de texto en
#     "run", permisos o credenciales de mas...), y tambien dependabot.yml y las
#     acciones propias. Con red y con el token del job: pregunta a GitHub si cada
#     SHA es de verdad de su repo y si alguna Action tiene avisos de seguridad.
#     --ignore-lockfile: donde hay un actions.lock, zizmor deja de mirar si cada
#     Action va por SHA y si es suyo (docs/decisiones/0008-el-lock-de-las-actions.md).
# Las excepciones de cada repo van en su .github/actionlint.yaml y .github/zizmor.yml.
set -euo pipefail
AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
herramienta() { bash "$AQUI/../../herramientas/herramienta.sh" "$@"; }

read -ra carpetas <<<"${CARPETAS:-.}"
workflows=()
for carpeta in "${carpetas[@]}"; do
  antes=${#workflows[@]}
  for f in "$carpeta"/.github/workflows/*.yml "$carpeta"/.github/workflows/*.yaml; do
    # Sin "./" delante: con el, actionlint no aplica lo que su configuracion dice
    # para ".github/workflows/...".
    [ ! -f "$f" ] || workflows+=("${f#./}")
  done
  # Una carpeta mal escrita no puede pasar por "sin problemas".
  if [ "${#workflows[@]}" -eq "$antes" ]; then
    echo "::error title=Workflows::no hay workflows en $carpeta/.github/workflows"
    exit 1
  fi
done

# Las dos, aunque la primera falle: asi se ve todo de una vez.
fallos=0
herramienta actionlint -color "${workflows[@]}" || fallos=1
herramienta --con-red --con-token zizmor --ignore-lockfile --color always --cache-dir /tmp \
  "${carpetas[@]}" || fallos=1
exit "$fallos"
