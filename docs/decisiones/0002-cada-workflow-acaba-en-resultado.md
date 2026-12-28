# 0002 — Cada *workflow* acaba en un *job* `Resultado`

- **Estado:** aceptada
- **Fecha:** 2026-12-28

## Contexto y problema

Para fusionar en `main`, GitHub exige *checks* por su nombre, y el de un *workflow*
reutilizable es `<job que llama> / <job de dentro>`. Si aquí se renombra, se añade o se
parte un *job*, en los demás repos el *check* que se exige deja de llegar, y ningún PR se
puede fusionar. O peor: el *check* nuevo corre, falla, y nadie lo exige.

## Opciones consideradas

1. **Exigir cada *job* por su nombre**: cada cambio de aquí obliga a tocar la protección
   de `main` en todos los repos.
2. **Un último *job*, `Resultado`, que espera a los demás** y sale en verde solo si todos
   salieron en verde. Es el único que se exige.

## Decisión

La 2. `Resultado` corre siempre (`if: always()`): si un *job* anterior falla, GitHub se
lo saltaría, y un *check* saltado cuenta como bueno. En un *workflow* de un solo *job*, ese
*job* es `Resultado`.

## Consecuencias

- Una comprobación nueva llega a todos los repos al subir la versión, sin tocar su `main`.
- `tests/test_contrato.py` falla si un *workflow* no acaba así, o si `Resultado` no espera
  a alguno de los demás.
- Donde hay varios *jobs*, uno más: unos segundos de máquina en cada PR.
- La puerta `checks` avisa, en cada repo, si su `main` exige un nombre que no existe.
