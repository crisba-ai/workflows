#!/usr/bin/env bash
# La configuracion de este repo en GitHub, como codigo:
#   - .github/ajustes-repo.json: solo squash, con el titulo y la descripcion del
#     PR; la rama se borra al fusionar; sin issues, wiki ni proyectos; y solo los
#     colaboradores abren PR;
#   - .github/rulesets/: main solo cambia por PR, con commits firmados y sus checks
#     en verde, y las etiquetas v* no se mueven ni se borran. Nadie se lo salta;
#   - Actions: token de solo lectura; cada Action, por su SHA, y solo las de GitHub
#     y las de la lista ACTIONS; la CI de un fork espera aprobacion;
#   - GitHub busca secretos, y frena el push que lleve uno;
#   - una release publicada ya no cambia;
#   - Dependabot: alertas y PR de arreglos; y avisos privados (SECURITY.md).
#
# Se puede repetir. Lo aplica todo aunque algo falle, y al final le pregunta a
# GitHub como quedo: lo que no este como dice aqui sale como FALLA.
#
#   scripts/github-configurar.sh [dueno/repo]
#   scripts/github-configurar.sh --comprobar [dueno/repo]   # solo pregunta
#
# Lo corre una persona con gh con sesion. Se deshace en Settings.
set -euo pipefail

DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.github" && pwd)
ACTIONS='["astral-sh/setup-uv@*"]'

SOLO_COMPROBAR=0
if [ "${1:-}" = --comprobar ]; then
  SOLO_COMPROBAR=1
  shift
fi
command -v jq >/dev/null || { echo "ERROR: falta jq" >&2; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "ERROR: gh no tiene sesion" >&2; exit 1; }
REPO=${1:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}

# poner metodo ruta [json]: si GitHub dice que no, sigue; lo dira la comprobacion.
poner() {
  if [ $# -gt 2 ]; then
    gh api -X "$1" "repos/$REPO$2" --input - <<<"$3" >/dev/null || echo "   (GitHub no acepto $1 $2)"
  else
    gh api -X "$1" "repos/$REPO$2" >/dev/null || echo "   (GitHub no acepto $1 $2)"
  fi
}

if [ "$SOLO_COMPROBAR" = 0 ]; then
  echo "--- Aplicar a $REPO"
  poner PATCH "" "$(cat "$DIR/ajustes-repo.json")"
  EXISTENTES=$(gh api "repos/$REPO/rulesets")
  for f in "$DIR"/rulesets/*.json; do
    id=$(jq -r --arg n "$(jq -r .name "$f")" '[.[] | select(.name == $n) | .id][0] // ""' <<<"$EXISTENTES")
    if [ -n "$id" ]; then
      poner PUT "/rulesets/$id" "$(cat "$f")"
    else
      poner POST /rulesets "$(cat "$f")"
    fi
  done
  poner PUT /actions/permissions/workflow \
    '{"default_workflow_permissions": "read", "can_approve_pull_request_reviews": false}'
  poner PUT /actions/permissions '{"enabled": true, "allowed_actions": "selected", "sha_pinning_required": true}'
  poner PUT /actions/permissions/selected-actions \
    "{\"github_owned_allowed\": true, \"verified_allowed\": false, \"patterns_allowed\": $ACTIONS}"
  poner PUT /actions/permissions/fork-pr-contributor-approval '{"approval_policy": "all_external_contributors"}'
  poner PATCH "" '{"security_and_analysis": {"secret_scanning": {"status": "enabled"}, "secret_scanning_push_protection": {"status": "enabled"}}}'
  poner PUT /immutable-releases
  poner PUT /vulnerability-alerts
  poner PUT /automated-security-fixes
  poner PUT /private-vulnerability-reporting
fi

echo "--- Como esta $REPO en GitHub"
FALLOS=0
# exigir que esperado ruta consulta
exigir() {
  local valor
  valor=$(gh api "repos/$REPO$3" --jq "$4" 2>/dev/null) || valor="sin respuesta"
  if [ "$valor" = "$2" ]; then
    echo "   ok    $1"
  else
    echo "   FALLA $1: esta en '$valor', y tiene que estar en '$2'"
    FALLOS=$((FALLOS + 1))
  fi
}
exigir "solo squash, con el texto del PR" "true false false PR_TITLE PR_BODY true" "" \
  '"\(.allow_squash_merge) \(.allow_merge_commit) \(.allow_rebase_merge) \(.squash_merge_commit_title) \(.squash_merge_commit_message) \(.delete_branch_on_merge)"'
exigir "sin issues, wiki ni proyectos" "false false false" "" '"\(.has_issues) \(.has_wiki) \(.has_projects)"'
exigir "PR, solo de colaboradores" collaborators_only "" .pull_request_creation_policy
exigir "main protegida" \
  "deletion non_fast_forward pull_request required_linear_history required_signatures required_status_checks" \
  /rules/branches/main '[.[].type] | unique | join(" ")'
exigir "los checks que exige main" \
  "$(jq -r '[.rules[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context] | sort | join(", ")' "$DIR/rulesets/main.json")" \
  /rules/branches/main '[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context] | sort | join(", ")'
exigir "etiquetas de version inmutables" active /rulesets \
  '[.[] | select(.name == "etiquetas de version inmutables") | .enforcement][0] // "no esta"'
exigir "el token de Actions, de solo lectura" "read false" /actions/permissions/workflow \
  '"\(.default_workflow_permissions) \(.can_approve_pull_request_reviews)"'
exigir "cada Action, por su SHA y de la lista" "selected true" /actions/permissions \
  '"\(.allowed_actions) \(.sha_pinning_required)"'
exigir "la lista de Actions" "true false $(jq -c . <<<"$ACTIONS")" /actions/permissions/selected-actions \
  '"\(.github_owned_allowed) \(.verified_allowed) \(.patterns_allowed | tojson)"'
exigir "la CI de un fork, con aprobacion" all_external_contributors \
  /actions/permissions/fork-pr-contributor-approval .approval_policy
exigir "busqueda y freno de secretos" "enabled enabled" "" \
  '"\(.security_and_analysis.secret_scanning.status) \(.security_and_analysis.secret_scanning_push_protection.status)"'
exigir "releases inmutables" true /immutable-releases .enabled
exigir "alertas de Dependabot" "" /vulnerability-alerts .
exigir "arreglos de Dependabot" true /automated-security-fixes .enabled
exigir "avisos privados de vulnerabilidades" true /private-vulnerability-reporting .enabled
[ "$FALLOS" = 0 ] || { echo "ERROR: $FALLOS ajuste(s) no estan como dice .github/" >&2; exit 1; }
echo "--- Todo como dice .github/"
