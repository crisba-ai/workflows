# Changelog

Lo que cambia para quien llama a estos *workflows*. El detalle de cada cambio está en su
PR.

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).
Versiones: [SemVer](https://semver.org/lang/es/), con etiquetas `vX.Y.Z` que no se
borran ni se mueven (ver [`CONTRIBUTING.md`](CONTRIBUTING.md#versiones)).

## [Sin publicar]

## v0.6.0 (2026-12-30)

### Added

- `seguridad.yml`: si el repo tiene el lock de las Actions (`.github/workflows/actions.lock`),
  comprueba que esté al día y que diga la verdad ([detalle](README.md#el-lock-de-las-actions)).
- Los *workflows* de este repo llevan el suyo: GitHub comprueba cada Action también al correr.

#### Al actualizar

- El lock es opcional: a quien no lo tenga no le cambia nada.
- Las Actions siguen yendo por su SHA, con lock o sin él. Con el lock, GitHub dejaría usar una
  etiqueta; esta CI, no.

## v0.5.0 (2026-12-30)

### Added

- `version.yml`: publica las versiones. Al fusionar el PR que añade una a `CHANGELOG.md`, pone
  su etiqueta y hace su *release* con esas notas ([detalle](README.md#publicar-una-versión)).
- `puertas.yml`: la puerta `version`, que mira en ese PR que la versión se pueda publicar así.

### Fixed

- `publicar.yml`: al borrar las imágenes viejas ya no da por borrada una que GitHub no le ha
  dejado borrar. Puede contestar 404, como si ya no existiera; ahora se comprueba, y la
  carrera muestra el error ([detalle](README.md#publicar-la-imagen)).

#### Al actualizar

- `version.yml` es opcional, y pide `contents: write`, que se le da solo al *job* que lo llama
  ([ejemplo](README.md#cómo-se-usan)).
- La puerta `version` llega a todos, aunque no usen `version.yml`: un título nuevo en
  `CHANGELOG.md` tiene que ser `## vX.Y.Z (AAAA-MM-DD)`, y el PR que lo trae, llamarse
  `chore: version X.Y.Z`.

## v0.4.0 (2026-12-29)

### Added

- `publicar.yml`: comprueba la imagen de un commit de `main` y publica en GHCR esa misma, para
  x64 y para arm64, con su SBOM y su *provenance*. Se despliega por el *digest* que deja, y
  borra las viejas que ya no usa nadie ([detalle](README.md#publicar-la-imagen)).

#### Al actualizar

- Es opcional, y el único que pide un permiso de escritura: `packages: write`, que se le da
  solo al *job* que lo llama. En ese caso, `imagen.yml` se queda para los PR
  ([ejemplo](README.md#cómo-se-usan)).

## v0.3.0 (2026-12-29)

### Added

- `imagen.yml`: construye la imagen de contenedor de un proyecto, en x64 y en arm64; la
  prueba con su `scripts/probar-imagen.sh`; y mira sus vulnerabilidades (osv-scanner). Para
  un PR solo lo para la que trae él y ya tiene arreglo
  ([detalle](README.md#imagen-qué-para-un-pr)). No la publica.

### Changed

- `puertas.yml`: la puerta `edad` ya sabe cuándo salieron las imágenes sin fecha, como las
  de distroless, y deja de pedir que se mire a mano.

#### Al actualizar

- Quien construía su imagen en un *job* propio lo cambia por este, y su `main` pasa a
  exigir `Imagen / Resultado`.

## v0.2.0 (2026-12-29)

### Added

- `seguridad.yml` mira también las dependencias de cada `uv.lock` (osv-scanner):
  vulnerabilidades conocidas y licencias. Solo para el PR que trae el problema; lo que ya
  estaba en `main` sale como aviso.
- `seguridad.yml` mira también el código (Semgrep): fallos de seguridad como una consulta
  SQL armada con texto del usuario, o una petición a la dirección que él diga.
- Las dos admiten excepciones, siempre con su motivo
  ([cómo](README.md#excepciones)).

### Changed

- El ejemplo del README ya no cancela nada que haga falta: en `main`, cada commit acaba su
  CI, y las puertas de un PR no se cancelan. Conviene copiarlo en quien llama.

#### Al actualizar

- La primera CI con esta versión mira todo el código que ya había. Lo que encuentre se
  arregla en ese mismo PR, o lleva su excepción. De las dependencias de antes, solo avisa.

## v0.1.0 (2026-12-28)

Primera versión.

### Added

- `python.yml`: la puerta local de un proyecto Python (`scripts/check.py`), en x64 y en
  arm64, con la versión de uv que fija este repo.
- `seguridad.yml`: secretos en todo el historial de git, y los *workflows* del repo, bien
  escritos y seguros. Los escáneres corren en su contenedor, sin red y con el código de
  solo lectura.
- `puertas.yml`: título, rama, crédito a una IA, *changelog*, edad de las imágenes de
  contenedor nuevas y *checks* obligatorios de cada PR.
