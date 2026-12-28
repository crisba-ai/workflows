# Changelog

Lo que cambia para quien llama a estos *workflows*. El detalle de cada cambio está en su
PR.

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).
Versiones: [SemVer](https://semver.org/lang/es/), con etiquetas `vX.Y.Z` que no se
borran ni se mueven (ver [`CONTRIBUTING.md`](CONTRIBUTING.md#versiones)).

## [Sin publicar]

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
