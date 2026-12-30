# workflows

La CI común de mis proyectos: *workflows* reutilizables de GitHub Actions. Cada
proyecto los llama en unas líneas, y una mejora se escribe aquí una vez en lugar de
copiarse en todos.

## Qué hace cada uno

| *Workflow* | Qué comprueba | Qué espera del repo que lo llama |
|---|---|---|
| [`python.yml`](.github/workflows/python.yml) | La puerta local del proyecto (formato, tipos, pruebas…), en x64 y en arm64 | `uv.lock` y `scripts/check.py`, la misma orden que corre cada persona en su máquina |
| [`seguridad.yml`](.github/workflows/seguridad.yml) | Secretos en todo el historial de git (gitleaks); vulnerabilidades y licencias de las dependencias de cada `uv.lock` (osv-scanner); fallos de seguridad en el código (Semgrep); y los *workflows*: que estén bien escritos (actionlint), que sean seguros (zizmor) y, si las Actions tienen su lock, que diga la verdad ([detalle](#el-lock-de-las-actions)) | Nada. Si tiene *workflows* también en otra carpeta, la entrada `carpetas` |
| [`imagen.yml`](.github/workflows/imagen.yml) | Que la imagen de contenedor se construye, con las comprobaciones de Docker; que hace lo que debe; y que el PR no le trae una vulnerabilidad que ya tiene arreglo (osv-scanner). En x64 y en arm64. No la publica | Un `Dockerfile` y, a su lado, `scripts/probar-imagen.sh`: recibe el nombre de la imagen y la etapa, y falla si algo no va. Si no están en la raíz, la entrada `carpeta`; si no se quiere la última etapa, `etapa` |
| [`publicar.yml`](.github/workflows/publicar.yml) | Lo mismo que `imagen.yml`, en un commit que ya está en `main`; y si todo va bien, publica esa imagen en GHCR, con su SBOM y su *provenance*, y borra las viejas ([detalle](#publicar-la-imagen)) | Lo mismo que `imagen.yml`, y permiso para escribir paquetes. Si publica más de una imagen, la entrada `nombre` |
| [`puertas.yml`](.github/workflows/puertas.yml) | Que el PR cumple las reglas del repo: título, rama, crédito a una IA, *changelog*, versión que publica, edad de las imágenes nuevas y *checks* obligatorios ([detalle](acciones/puertas/puertas.py)) | `.github/puertas.toml`; opcionales, `CHANGELOG.md` y `.github/rulesets/main.json` |
| [`version.yml`](.github/workflows/version.yml) | Si un commit de `main` trae una versión nueva en su `CHANGELOG.md`; y la publica, con su etiqueta y su *release* ([detalle](#publicar-una-versión)) | `CHANGELOG.md`, y permiso para escribir en el repo |

Ninguno recibe secretos, y todos acaban en un *job* que se llama siempre `Resultado`. Solo
piden permiso de lectura, menos los dos que publican, y cada uno solo donde publica:
`publicar.yml`, en el registro de imágenes
([decisión 0006](docs/decisiones/0006-publicar-la-imagen.md)); y `version.yml`, en el repo
([decisión 0007](docs/decisiones/0007-la-version-la-publica-la-ci.md)).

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

# Un push nuevo a un PR cancela la CI del anterior; en main, cada commit acaba la suya.
concurrency:
  group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.run_id }}
  cancel-in-progress: true

jobs:
  calidad:
    name: Calidad
    uses: crisba-ai/workflows/.github/workflows/python.yml@SHA # vX.Y.Z

  seguridad:
    name: Seguridad
    uses: crisba-ai/workflows/.github/workflows/seguridad.yml@SHA # vX.Y.Z

  # Si el proyecto tiene imagen de contenedor: en un PR se comprueba...
  imagen:
    name: Imagen
    if: ${{ github.event_name != 'push' }}
    uses: crisba-ai/workflows/.github/workflows/imagen.yml@SHA # vX.Y.Z

  # ... y al llegar a main se comprueba y se publica.
  publicar:
    name: Publicar
    if: ${{ github.event_name == 'push' }}
    needs: [calidad, seguridad]
    permissions:
      contents: read
      packages: write
    uses: crisba-ai/workflows/.github/workflows/publicar.yml@SHA # vX.Y.Z

  # Si este commit trae una version nueva, su etiqueta y su release.
  version:
    name: Version
    if: ${{ github.event_name == 'push' }}
    needs: [calidad, seguridad, publicar]
    permissions:
      contents: write
    uses: crisba-ai/workflows/.github/workflows/version.yml@SHA # vX.Y.Z
```

Quien tenga imagen y no la publique deja solo el *job* `imagen`, sin su `if`. Y `version`
espera a todos los *jobs* que corren en `main`, y solo a esos: si esperara a uno que allí se
salta, se saltaría con él y no saldría ninguna versión.

`.github/workflows/pr.yml`, aparte porque también corre al editar el título o la
descripción del PR. Sin `concurrency`: una puerta cancelada puede dejar al PR sin el
resultado que exige `main`.

```yaml
name: PR

on:
  pull_request:
    types: [opened, synchronize, reopened, edited]

permissions:
  contents: read

jobs:
  puertas:
    name: Puertas
    uses: crisba-ai/workflows/.github/workflows/puertas.yml@SHA # vX.Y.Z
```

Los *checks* que se exigen en `main` son `Calidad / Resultado`, `Seguridad / Resultado`,
`Puertas / Resultado` y, si hay imagen, `Imagen / Resultado`: el nombre del *job* que
llama, una barra y `Resultado`. No cambian aunque aquí se añadan comprobaciones
([decisión 0002](docs/decisiones/0002-cada-workflow-acaba-en-resultado.md)). `Publicar` y
`Version` no se exigen: no corren en los PR, y se quedarían esperándolos.

`.github/puertas.toml`:

```toml
# Tipos de Conventional Commits que se aceptan en títulos y ramas.
tipos = ["feat", "fix", "docs", "refactor", "test", "chore", "ci", "build", "revert"]
# Lo que nota quien usa el proyecto: si un PR lo cambia, pide entrada en el CHANGELOG.
visibles = ["src/", "pyproject.toml"]
no_visibles = []
```

## Dependencias: qué para un PR

- **Vulnerabilidades y licencias, solo las que trae el PR.** Lo que ya estaba en `main`
  sale como aviso: una vulnerabilidad publicada hoy no puede parar un PR que no tiene
  que ver. De lo que ya está en `main` avisa Dependabot, cada día: hay que tener
  encendidas sus alertas.
- **Licencias permitidas**: las que dejan usar el paquete en un proyecto cerrado sin más
  que citar al autor (MIT, BSD, Apache-2.0…) y la MPL-2.0. La lista está en
  [`dependencias.py`](acciones/dependencias/dependencias.py). Las demás (LGPL, GPL,
  desconocida…) las decide una persona, con una excepción.
- **Qué sale del repo**: el nombre y la versión de los paquetes que vienen de PyPI, que se
  preguntan a osv.dev y deps.dev. El propio proyecto y lo que viene de git, de una carpeta
  o de otro índice se quitan antes; esto último sale en un aviso, porque queda sin mirar.

## Imagen: qué para un PR

- **Las vulnerabilidades que trae el PR y ya tienen arreglo.** Para saber cuáles son, se
  construye también la imagen de antes y se comparan. Las que ya estaban en `main` salen
  como aviso; las que su distribución aún no ha arreglado, que son la mayoría, solo se
  cuentan en el registro. El porqué, en la
  [decisión 0005](docs/decisiones/0005-la-imagen-con-osv-scanner.md).
- **Qué se mira**: los paquetes del sistema, el propio Python y lo de PyPI que no esté en
  el `uv.lock`, que ya lo mira `seguridad.yml`.
- **Qué sale del repo**: el nombre y la versión de esos paquetes, que se preguntan a
  osv.dev. La imagen no sale de la máquina que la construye. Lo que podría llevar un
  nombre privado (los paquetes de npm, o los de PyPI si no hay `uv.lock`) no se pregunta, y
  sale en un aviso, porque queda sin mirar.
- **Qué no ve**: lo que va compilado dentro de un programa, como el OpenSSL que trae el
  Python de uv. Se arregla igual, con una versión más nueva de ese programa.

## Publicar la imagen

Cada commit que llega a `main` deja su imagen en `ghcr.io/DUEÑO/REPO`, para x64 y para
arm64. Es la misma que se acaba de probar: no se construye otra vez.

- **Se despliega por su *digest***, que es la salida `imagen` y está en el resumen de la
  carrera. La etiqueta es el commit y no se mueve. No hay `latest`: hoy sería una imagen, y
  mañana otra.
- **Lleva su SBOM** (qué paquetes tiene) **y su *provenance*** (de qué commit sale y cómo se
  hizo). Se leen sin descargarla:

  ```bash
  IMAGEN=ghcr.io/DUEÑO/REPO@sha256:...
  docker buildx imagetools inspect "$IMAGEN" --format '{{ json (index .SBOM "linux/arm64").SPDX }}'
  docker buildx imagetools inspect "$IMAGEN" --format '{{ json (index .Provenance "linux/arm64").SLSA }}'
  ```

- **Todavía no va firmada.** Lo que dice de sí misma vale tanto como la cuenta que la
  publica. El porqué, y cuándo cambiará, en la
  [decisión 0006](docs/decisiones/0006-publicar-la-imagen.md).
- **Las viejas se borran solas**, después de publicar. Se quedan las de los últimos 30 días,
  las 10 últimas y cualquiera con otra etiqueta además de la de su commit. Por eso **la que
  esté desplegada tiene que llevar una etiqueta propia**: su versión, o el nombre del
  entorno. Lo borrado se puede recuperar en GitHub durante 30 días. Si GitHub no deja
  borrarlas, la nueva queda publicada igual y la carrera muestra el error. Lo primero que hay
  que mirar es si el repo tiene el rol *Admin* en el paquete: está en la configuración del
  paquete, en *Manage Actions access*.

## Publicar una versión

1. **Un PR que solo hace eso**, con el título `chore: version X.Y.Z`. En `CHANGELOG.md`, debajo
   de `## [Sin publicar]`, se escribe el de la versión, y lo que había queda en ella:

   ```markdown
   ## [Sin publicar]

   ## vX.Y.Z (AAAA-MM-DD)

   ### Added

   - Lo que ya estaba escrito.
   ```

   Si el proyecto tiene su versión en `pyproject.toml`, también `uv version X.Y.Z`.
2. **Al fusionarlo**, la CI de `main` pone la etiqueta en ese commit y hace la *release*, con esas
   notas. Lo hace al final, si todo lo demás está en verde. Los demás commits no publican nada.

- **La puerta `version` mira en el PR que se pueda publicar así**: que el número sea uno de los
  tres que siguen al último y no tenga ya su etiqueta, que haya fecha y notas, y que el título del
  PR lo diga. Una etiqueta de versión no se debe mover ni borrar, así que después ya no hay
  arreglo.
- **Cómo se comprueba una versión.** GitHub firma cuáles son la etiqueta y el commit de cada
  *release* que no se puede cambiar (en *Settings*, *Release immutability*). Si no está encendido,
  la carrera avisa:

  ```bash
  gh release verify vX.Y.Z --repo DUEÑO/REPO
  ```

- **Si falla a medias**, se vuelve a lanzar ese *job*: lo que ya esté hecho no se repite. Hay un
  caso que no se arregla así: el token de la CI no puede etiquetar un commit si `main` ya tiene
  otro que cambia los *workflows*. Esa versión se queda sin salir. En otro PR, su sección pasa a
  llamarse como la siguiente.

## El lock de las Actions

Es opcional. Hace con las Actions lo que `uv.lock` con las dependencias:
`.github/workflows/actions.lock` dice el commit de cada una, y el de las que ella usa por dentro.
[GitHub lo comprueba al correr](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles),
y rechaza un commit que no sea del repo y de la versión que dice.

Lo escribe la herramienta oficial, y nunca se edita a mano:

```bash
gh extension install github/gh-actions-lock
gh actions-lock --no-narrow
```

- **Va además del SHA, no en su lugar.** Sin `--no-narrow`, la herramienta cambia cada SHA por su
  etiqueta. Es lo que recomienda GitHub, pero aquí la CI no lo deja pasar: el porqué, en la
  [decisión 0008](docs/decisiones/0008-el-lock-de-las-actions.md).
- **Si el repo lo tiene, `seguridad.yml` lo comprueba.** Hace falta: con un lock mal escrito, GitHub
  corre los *workflows* sin él y no avisa.
- **Dependabot lo actualiza** en el mismo PR en que sube una Action. Si se cambia un `uses:` a mano,
  se rehace con la misma orden.

## Excepciones

Van en el repo que las necesita, y siempre con su motivo: sin él, la CI falla.

**Una dependencia, o un paquete de la imagen**, en un `osv-scanner.toml` junto a su
`uv.lock` o a su `Dockerfile`:

```toml
[[PackageOverrides]]
name = "un-paquete"
ecosystem = "PyPI"
license.ignore = true
reason = "Se usa sin modificar, como biblioteca: la LGPL lo permite."

# Callar una vulnerabilidad pide además hasta cuándo.
[[IgnoredVulns]]
id = "GHSA-xxxx-xxxx-xxxx"
effectiveUntil = 2027-03-01
reason = "Está en una función que no se usa; se revisa con la próxima versión."
```

**Un sitio del código**, con el nombre de la regla, en la línea que señala la CI o en un
comentario justo encima:

```python
subprocess.run(orden)  # nosemgrep: dangerous-subprocess-use -- la orden es fija
```

Lo que Semgrep se salta (pruebas, dependencias copiadas…) se cambia con un
`.semgrepignore`; y las de los *workflows*, en `.github/actionlint.yaml` y
`.github/zizmor.yml`.

## Cómo se cuida

- **Este repo pasa por sus propios *workflows***: cada PR prueba lo que recibirán los
  demás.
- **Cada escáner demuestra que detecta.** La CI le da un problema puesto a propósito,
  y tiene que encontrarlo: uno roto y un repo limpio dicen lo mismo, «nada».
- **Publicar se prueba publicando.** Un PR hace todo menos subir la imagen. Al llegar a
  `main`, una imagen mínima se sube al paquete de prueba de este repo, se borran las de
  hace más de siete minutos y se usa la que queda. Las versiones no tienen dónde ensayarse,
  porque su etiqueta no se podría borrar: las de este repo salen con su propio `version.yml`.
- **Los escáneres corren encerrados**: el código, de solo lectura; sin permisos de
  sistema; y sin red, salvo dos: zizmor, que pregunta a GitHub por las Actions, y
  osv-scanner, que cuando pregunta no ve ni el código ni la imagen, solo la lista de
  paquetes ([decisión 0003](docs/decisiones/0003-escaneres-encerrados.md)). El lock de las Actions
  lo mira la Action de GitHub, que corre fuera del contenedor, con un token de solo lectura.
- **Todo fijado**: las Actions, por SHA y en su lock; las imágenes, por versión y *digest*; las
  dependencias, en `uv.lock`; las reglas de Semgrep, por commit
  ([decisión 0004](docs/decisiones/0004-osv-scanner-y-semgrep.md)). Lo sube Dependabot,
  con siete días de espera.

Cómo entra un cambio y qué significa cada versión, en
[`CONTRIBUTING.md`](CONTRIBUTING.md). Por qué es así, en
[`docs/decisiones/`](docs/decisiones/README.md).

## Licencia

Es público para que mis proyectos lo puedan llamar y para que se pueda leer, pero no
tiene una licencia abierta: ver [`LICENSE`](LICENSE).
