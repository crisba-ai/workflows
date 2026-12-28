#!/usr/bin/env bash
# Instala los hooks de git de este repositorio. Hace falta tras cada
# 'git clone': .git/hooks/ no se versiona.
#   - pre-commit: ruff, gitleaks y los controles de archivos;
#   - commit-msg: que el mensaje no acredite a una IA como autora;
#   - pre-push: que main no se reescriba ni se borre.
set -euo pipefail
cd "$(dirname "$0")/.."

install -m 755 scripts/hooks/pre-push .git/hooks/pre-push
echo "  pre-push instalado (protege main de force-push y borrado)"

# pre-commit es una dependencia de desarrollo: la version del lock.
uv run --frozen pre-commit install >/dev/null
echo "  pre-commit y commit-msg instalados (gitleaks, ruff y sin credito a la IA)"
