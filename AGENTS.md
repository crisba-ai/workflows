# AGENTS.md

Instrucciones para cualquier agente de código que trabaje en este repositorio. Es la
fuente única: `CLAUDE.md` solo la importa.

## Qué es

*Workflows* reutilizables de GitHub Actions que llaman otros repos.
[`README.md`](README.md) dice qué hace cada uno, [`CONTRIBUTING.md`](CONTRIBUTING.md)
cómo entra un cambio, y [`docs/decisiones/`](docs/decisiones/README.md) lo que ya se
decidió: no se reabre sin evidencia nueva.

## Lo que no se negocia

- **Este repo es público**, y también los registros de su CI. Nada de nombres de otros
  repos, máquinas o personas, ni de cómo son por dentro los proyectos que lo llaman.
- **Ningún secreto**, tampoco de mentira: las pruebas fabrican los suyos al vuelo.
- **El contrato no cambia sin una versión nueva**: los nombres de los *workflows*, sus
  entradas y el *job* `Resultado`. Lo comprueba `tests/test_contrato.py`.
- **Quien llama no da nada más que lectura**: ni secretos ni permisos de escritura. Las únicas
  excepciones son `publicar.yml`, que escribe en el registro de imágenes
  ([decisión 0006](docs/decisiones/0006-publicar-la-imagen.md)), y `version.yml`, que pone la
  etiqueta y hace la *release*
  ([decisión 0007](docs/decisiones/0007-la-version-la-publica-la-ci.md)): lo hace un *job* que no
  corre nada del proyecto, y ahí no se añade nada que lo haga.
- **Un cero no vale sin su control positivo**: cada escáner tiene una prueba en la que
  encuentra algo.
- **Ni commit ni push** sin que lo pida una persona; todo entra por PR.
- **Sin `Co-Authored-By` de una IA.** Si ayudaste, la última línea del mensaje es
  `Assisted-by: <herramienta>:<modelo>`.

## Órdenes

| Para | Orden |
|---|---|
| Instalar | `uv sync` |
| La puerta local | `uv run scripts/check.py` |
| Los escáneres de verdad (con Docker) | `uv run pytest -m contenedores` |
| La fecha de una imagen | `acciones/puertas/puertas.py --edad-de IMAGEN@sha256:...` |
| Rehacer el lock de las Actions (con `gh`) | `gh actions-lock --no-narrow` |

## Estilo

Comentarios y documentos en español, y explican el porqué. Sin tildes en el código, el
YAML, el shell y los mensajes de commit; los documentos Markdown sí las llevan. Los
scripts, con `set -euo pipefail` y una comprobación real al final. El shell de más de
una línea va en un `.sh`, donde lo revisa shellcheck, y no en el YAML.
