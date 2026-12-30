# 0007 — La versión la publica la CI, desde el CHANGELOG

- **Estado:** aceptada
- **Fecha:** 2026-12-29

## Contexto y problema

Después de fusionar el PR de una versión quedaban tres pasos a mano: la etiqueta firmada, la
*release* y copiar sus notas. Solo se podían hacer desde la máquina que tiene la llave. Y una
etiqueta mal puesta no tiene arreglo: no se puede mover ni borrar.

## Opciones consideradas

Quién pone la etiqueta:

1. **Una persona**, con su firma: dice quién la puso, pero deja el paso a mano.
2. **La CI, con el token de su carrera** (`GITHUB_TOKEN`): caduca al acabar y no hay nada que
   guardar. Es
   [lo que recomienda GitHub](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/making-authenticated-api-requests-with-a-github-app-in-a-github-actions-workflow)
   cuando basta, y como publican [su propio `gh`](https://github.com/cli/cli/releases) y
   [zizmor](https://github.com/zizmorcore/zizmor/releases).
3. **La CI, con una GitHub App**: puede más, como lanzar otros *workflows*, pero hay que guardar
   su llave. Entrar sin llave solo vale si la App es de una organización.
4. **Un robot que prepara el PR** (release-please y parecidos): saca el número y las notas de los
   mensajes de los commits. Aquí las notas se escriben para quien actualiza, y el número lo
   decide una persona.

Con qué permiso sale:

1. **Con una aprobación aparte**, que da otra persona, como hacen
   [uv y Ruff](https://astral.sh/blog/open-source-security-at-astral). Aquí no hay otra, y en un
   repo privado GitHub
   [solo lo ofrece con Enterprise](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments).
2. **Al fusionar el PR que la anuncia**: revisarlo es aprobarla.

## Decisión

`version.yml`: la publica la CI, con el token de su carrera, al fusionar el PR que la anuncia.

- **La anuncia el `CHANGELOG.md`**: sale en el commit que trae una sección nueva, y solo en ese.
- **Lo que esté mal se ve antes de fusionar.** La puerta `version` del PR le hace a ese commit la
  misma pregunta que se le hará en `main`, con la misma función.
- **Va detrás de todo lo demás**: no sale una versión de un commit con la CI en rojo.
- **Escribe un solo *job***, y ahí no entra nada del proyecto: recibe de otro el número y las
  notas.
- **No mueve nada.** Si la etiqueta ya está en otro commit, es un error. Repetirlo no cambia nada.

## Consecuencias

- Quien llama a `version.yml` le da `contents: write`. No hay un permiso más estrecho para hacer
  una *release*.
- La etiqueta ya no lleva la firma de una persona. Lo que se comprueba es la *release*: si no se
  puede cambiar, GitHub
  [firma cuáles son su etiqueta y su commit](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases),
  y `gh release verify` lo mira.
- Ese token
  [no puede etiquetar](https://docs.github.com/en/rest/releases/releases#create-a-release) un
  commit si `main` ya tiene otros *workflows*. Si alguien los cambia antes de que acabe la CI de
  la versión, esa se queda sin salir y hay que publicar la siguiente.
- Lo que hace ese token no lanza otros *workflows*. Lo que tenga que pasar con cada versión va
  detrás, en la misma carrera.

## Cuándo revisarla

Si esto lo mantiene más de una persona, con una aprobación aparte; o si algo tiene que escribir
en otro repo, que el token de la carrera no puede.
