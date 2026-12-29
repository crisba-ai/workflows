# 0005 — La imagen, con osv-scanner, y solo para lo nuevo que tiene arreglo

- **Estado:** aceptada
- **Fecha:** 2026-12-29

## Contexto y problema

Una imagen de contenedor lleva bastante más que las dependencias del proyecto: los paquetes
de su sistema y el propio intérprete de Python. Nadie los miraba. Pero una imagen base trae
siempre decenas de vulnerabilidades que su distribución no ha arreglado, y que quien hace el
PR no puede quitar: parar por todas es acabar callándolas todas.

## Opciones consideradas

Con qué mirarla:

1. **osv-scanner**, que ya se usa para las dependencias
   ([decisión 0004](0004-osv-scanner-y-semgrep.md)): la misma fuente y las mismas
   excepciones. No conoce el Python que no es un paquete del sistema.
2. **Trivy** o **Grype**: hechos para imágenes. Cada uno trae su base de datos, que hay que
   bajar en cada carrera (la de Grype ocupa 4 GB en disco), y su propio formato de
   excepciones.
3. **Docker Scout**: pide una cuenta de Docker y manda fuera la lista de lo que hay dentro.

Qué para un PR:

1. **Todo lo que haya**: rojo casi siempre, y por algo que el PR no ha tocado.
2. **Solo lo grave**: la gravedad la calcula quien no sabe cómo se usa, y muchas no la traen.
3. **Lo que trae el PR y ya tiene arreglo**: siempre hay algo que hacer.

Dónde construirla: en este *workflow*, con el Docker del runner, o en el
[que ofrece Docker](https://docs.docker.com/build/ci/github-actions/github-builder-architecture/),
que además firma y publica. Ese pide a quien lo llama permiso para firmar
(`id-token: write`), y no tiene un paso para probar la imagen antes de publicarla.

## Decisión

osv-scanner, y solo para el PR lo que trae él y ya tiene arreglo.

- **En dos pasos**, como con las dependencias
  ([decisión 0003](0003-escaneres-encerrados.md)): el que lee la imagen no tiene red, y el que
  tiene red solo recibe una lista de nombres y versiones.
- **Se compara con la imagen de antes, construida en el momento.** Así no hace falta guardar
  nada entre carreras, y las dos se miran con los mismos datos. Solo se construye si la de
  ahora lleva algo con arreglo.
- **El Python se busca aparte**, en la cabecera que dice su versión, y se pregunta por él con
  el nombre que le da osv.dev. Solo valen los arreglos de su serie: de la 3.14 a la 3.15 no
  se pasa por una vulnerabilidad.
- **Cómo se usa la imagen lo sabe su proyecto**: `scripts/probar-imagen.sh` es suyo, y es la
  misma prueba que corre cada persona en su máquina.
- **Una línea por paquete**: se arreglan juntas, con otra versión. Un OpenSSL viejo tiene
  más de ochenta.
- **Desde la 2.8.1 de osv-scanner.** La 2.8.0 lee la lista, no reconoce los paquetes de
  Debian, Ubuntu ni Alpine, y contesta que no tienen ningún problema.

Por eso la CI le da en cada PR cuatro imágenes con algo viejo dentro (Debian, Ubuntu, Alpine
y Python) y exige que lo encuentre. Se comprobó además con otra armada con piezas de verdad
(distroless, un Python 3.14.10 y las dependencias de un proyecto entero): dos fallos de ese
Python que arregla la 3.14.11, y treinta y dos sin arreglo que no paran nada.

## Consecuencias

- Un PR que cambia la imagen puede costar dos construcciones. La segunda aprovecha la caché
  de la primera.
- No ve lo que va compilado dentro de un programa, como el OpenSSL del Python de uv.
- No mira licencias: un sistema operativo las lleva de todas clases, y no se mezclan con el
  código del proyecto.
- Una vulnerabilidad que se publica después de fusionar sale como aviso en la siguiente
  carrera, y se va con la siguiente imagen base, que propone Dependabot.
- La lista de lo que lleva la imagen (SBOM) y la de cómo se hizo (*provenance*) llegarán con
  la publicación: sirven a quien la descarga, y aquí nadie la descarga todavía.

## Cuándo revisarla

Si osv-scanner aprende a ver el Python que no es del sistema; o si la segunda construcción
tarda tanto que se nota.
