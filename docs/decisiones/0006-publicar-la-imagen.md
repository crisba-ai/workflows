# 0006 — La imagen se publica desde aquí, y es lo único que escribe

- **Estado:** aceptada. Ya no es lo único que escribe: también la
  [0007](0007-la-version-la-publica-la-ci.md)
- **Fecha:** 2026-12-29

## Contexto y problema

`imagen.yml` comprueba la imagen de un proyecto y la tira. Para desplegarla hay que
publicarla, y eso pide un permiso de escritura, que hasta hoy no se le pedía a nadie. Y quien
la descargue tiene que poder saber qué lleva, de qué commit sale y que es la que pasó las
pruebas.

## Opciones consideradas

Quién publica:

1. **Cada proyecto, en un *job* suyo**: aquí no cambia la regla, pero lo más delicado se copia
   en todos.
2. **Un *workflow* de aquí**, con permiso para escribir paquetes: se escribe y se revisa una
   vez.
3. **El [que ofrece Docker](https://docs.docker.com/build/ci/github-actions/github-builder-architecture/)**:
   firma y publica, pero no deja probar la imagen antes, y pide permiso para firmar.

Cómo se sabe que la publicada es la buena:

1. **Subirla y probarla después**: la que falla ya está publicada.
2. **Probar una y construir otra para subirla**: no es la que se probó. Dos construcciones del
   mismo commit no salen iguales.
3. **Construirla una vez, probarla y subir esa misma.**

Con qué se firma:

1. **Sin firma**: se despliega por el *digest*, apuntado en un commit firmado.
2. **Las [atestaciones de GitHub](https://docs.github.com/en/actions/concepts/security/artifact-attestations)**:
   en repos privados, solo con Enterprise Cloud.
3. **cosign sin llave**: el nombre del repo, aunque sea privado, queda en un registro público
   del que no se borra nada.
4. **cosign con una llave del KMS** de la nube donde se despliegue: sin nada que guardar, y se
   comprueba allí mismo.

## Decisión

Un *workflow* de aquí, `publicar.yml`; una sola construcción; y sin firma hasta que haya dónde
desplegar.

- **Escribe un solo *job*, y no corre nada del proyecto**: solo sube lo que otro construyó y
  probó con permiso de lectura.
- **La que se prueba es la que se sube.** Se guarda antes de correr nada del proyecto, y su
  *digest* llega al *job* que publica por otro camino. Si no cuadran, no se sube.
- **Se construye de la carpeta, y solo vale si es el commit tal cual**: con un archivo cambiado
  o de más, no se publica. BuildKit sabe bajar el commit él mismo, y es lo que recomienda
  Docker; pero entonces no mira el `.dockerignore`, y en la imagen entraría lo que el proyecto
  quiso dejar fuera.
- **El SBOM y la *provenance* los hace BuildKit**, que es quien sabe qué ha construido; el
  SBOM, con Syft. Van en el mismo índice que la imagen: no se separan de ella.
- **Sin el evento de GitHub.** Buildx lo mete por su cuenta en la *provenance*, y con él, el
  correo de quien hace el *push*.
- **La etiqueta es el commit, y no se mueve.** Si el commit ya tiene su imagen, no se sube
  otra.
- **Las viejas se borran al publicar**, y no con un horario: el registro solo crece entonces.
  Lo que lleve otra etiqueta además de la del commit no se borra nunca. El guion es de aquí
  porque en GHCR cada arquitectura y cada certificado cuentan aparte y no llevan etiqueta:
  borrar «lo que no tiene etiqueta» rompe las imágenes que quedan.

## Consecuencias

- Quien llama a `publicar.yml` le da `packages: write`. `tests/test_contrato.py` comprueba que
  es la única excepción, y que en ese *job* no entra nada del proyecto.
- Es el [nivel 1 de SLSA](https://slsa.dev/spec/v1.2/build-requirements): la *provenance*
  existe, pero sin firma no demuestra nada a quien no se fíe del registro. Con la publicación
  en un *job* aparte, firmar será un paso más en él.
- Al SBOM le faltan dos de los
  [datos mínimos de 2026](https://www.ic3.gov/CSA/2026/260729.pdf): la firma de quien lo hace
  y el *hash* de cada paquete.
- No se guarda caché entre carreras: es más lento, y ninguna otra carrera puede dejar algo en
  ella.
- Lo desplegado tiene que llevar una etiqueta propia, o un día se borra.

## Cuándo revisarla

Al elegir dónde se despliega: entonces se firma con la llave de esa nube, y se comprueba la
firma antes de desplegar.
