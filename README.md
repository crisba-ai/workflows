# workflows

La CI común de mis proyectos: *workflows* reutilizables de GitHub Actions. Cada
proyecto los llama en unas líneas, y una mejora se escribe aquí una vez en lugar de
copiarse en todos.

## Qué hace cada uno

| *Workflow* | Qué comprueba | Qué espera del repo que lo llama |
|---|---|---|
| [`python.yml`](.github/workflows/python.yml) | La puerta local del proyecto (formato, tipos, pruebas…), en x64 y en arm64 | `uv.lock` y `scripts/check.py`, la misma orden que corre cada persona en su máquina |
| [`seguridad.yml`](.github/workflows/seguridad.yml) | Secretos en todo el historial de git (gitleaks), y los *workflows*: que estén bien escritos (actionlint) y que sean seguros (zizmor) | Nada. Si tiene *workflows* también en otra carpeta, la entrada `carpetas` |
| [`puertas.yml`](.github/workflows/puertas.yml) | Que el PR cumple las reglas del repo: título, rama, crédito a una IA, *changelog*, edad de las imágenes nuevas y *checks* obligatorios ([detalle](acciones/puertas/puertas.py)) | `.github/puertas.toml`; opcionales, `CHANGELOG.md` y `.github/rulesets/main.json` |

Los tres piden solo permiso de lectura, no reciben ningún secreto y acaban en un *job*
que se llama siempre `Resultado`.

## Cómo se usan

`SHA` es el commit completo de la versión que se quiere; están en
[Releases](https://github.com/crisba-ai/workflows/releases). Con la versión en el
comentario, Dependabot propone la siguiente él solo.

`.github/workflows/ci.yml`:

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  calidad:
    name: Calidad
    uses: crisba-ai/workflows/.github/workflows/python.yml@SHA # v0.1.0

  seguridad:
    name: Seguridad
    uses: crisba-ai/workflows/.github/workflows/seguridad.yml@SHA # v0.1.0
```

`.github/workflows/pr.yml`, aparte porque también corre al editar el título o la
descripción del PR:

```yaml
name: PR

on:
  pull_request:
    types: [opened, synchronize, reopened, edited]

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  puertas:
    name: Puertas
    uses: crisba-ai/workflows/.github/workflows/puertas.yml@SHA # v0.1.0
```

Los *checks* que se exigen en `main` son `Calidad / Resultado`, `Seguridad / Resultado`
y `Puertas / Resultado`: el nombre del *job* que llama, una barra y `Resultado`. No
cambian aunque aquí se añadan comprobaciones
([decisión 0002](docs/decisiones/0002-cada-workflow-acaba-en-resultado.md)).

`.github/puertas.toml`:

```toml
# Tipos de Conventional Commits que se aceptan en títulos y ramas.
tipos = ["feat", "fix", "docs", "refactor", "test", "chore", "ci", "build", "revert"]
# Lo que nota quien usa el proyecto: si un PR lo cambia, pide entrada en el CHANGELOG.
visibles = ["src/", "pyproject.toml"]
no_visibles = []
```

## Cómo se cuida

- **Este repo pasa por sus propios *workflows***: cada PR prueba lo que recibirán los
  demás.
- **Cada escáner demuestra que detecta.** La CI le da un problema puesto a propósito,
  y tiene que encontrarlo: uno roto y un repo limpio dicen lo mismo, «nada».
- **Los escáneres corren encerrados**: el código, de solo lectura; sin permisos de
  sistema; y sin red, salvo zizmor, que pregunta a GitHub por las Actions
  ([decisión 0003](docs/decisiones/0003-escaneres-encerrados.md)).
- **Todo fijado**: las Actions, por SHA; las imágenes, por versión y *digest*; las
  dependencias, en `uv.lock`. Lo sube Dependabot, con siete días de espera.

Cómo entra un cambio y qué significa cada versión, en
[`CONTRIBUTING.md`](CONTRIBUTING.md). Por qué es así, en
[`docs/decisiones/`](docs/decisiones/README.md).

## Licencia

Es público para que mis proyectos lo puedan llamar y para que se pueda leer, pero no
tiene una licencia abierta: ver [`LICENSE`](LICENSE).
