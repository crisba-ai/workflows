# Cómo entra un cambio

Lo mantiene una persona, y solo ella abre PR. Si encuentras una vulnerabilidad, el
camino está en [`SECURITY.md`](SECURITY.md).

## El camino de un cambio

1. **Rama** `<tipo>/<descripción>` desde `main` al día.
2. **La prueba primero.** Lo que se rompe aquí se rompe en todos los repos que llaman.
3. **La puerta local en verde**: `uv run scripts/check.py`. Los escáneres de verdad
   necesitan Docker y los prueba la CI (`uv run pytest -m contenedores`, con las reglas de
   Semgrep bajadas: `git submodule update --init`).
4. **Commit firmado y PR**, con las secciones de
   [`.github/pull_request_template.md`](.github/pull_request_template.md): el título y
   la descripción son el commit que queda en `main`, sin tildes y a 72 columnas.
5. **Changelog**: lo que nota quien llama a los *workflows* lleva una entrada en
   `## [Sin publicar]`.
6. **Fusión con *squash***, con la CI y las puertas en verde.

Después de clonar: `scripts/instalar-hooks.sh`. La protección de `main`, los permisos
de Actions y lo demás de *Settings* están en `scripts/github-configurar.sh`;
`--comprobar` dice si GitHub sigue como ahí.

## Añadir una comprobación

- **El *job* se llama como sea, y `Resultado` lo espera.** Así llega a todos los repos
  sin tocar los *checks* que exige su `main`.
- **Una herramienta nueva** va en `herramientas/Dockerfile`, por versión y *digest*, con
  build arm64 y al menos siete días, y se lanza con `herramientas/herramienta.sh`. Si la lanza
  otro programa, `herramienta.sh --cual` le dice qué imagen es.
- **Con su control positivo** en `tests/test_contenedores.py`: un problema puesto a
  propósito que tiene que encontrar.
- **Acciones y *workflows* de este repo**, con `$/ruta`: apunta siempre a este mismo
  commit, también cuando llama otro repo. Con `./ruta` se buscaría en el repo que llama.
- **Una Action de fuera**, por SHA y con su versión en el comentario. Al añadirla, quitarla o
  cambiarla a mano se rehace el lock, con `gh actions-lock --no-narrow`
  ([detalle](README.md#el-lock-de-las-actions)). Dependabot lo hace solo.

## Subir una herramienta

Dependabot abre un PR por herramienta, otro para uv y otro para las reglas de Semgrep. Se
lee qué trae la versión, y se fusiona si la CI sale en verde. La puerta `edad` lo frena
hasta que la imagen cumple siete días, y dice cuándo: entonces basta con volver a
lanzarla.

## Versiones

Una versión es una etiqueta `vX.Y.Z` sobre un commit de `main`. No se mueve ni se borra: los
demás repos apuntan a su SHA.

| Sube | Cuándo |
|---|---|
| MAJOR | Quien llama tiene que cambiar algo: un *workflow* que desaparece, otro nombre de *check*, algo nuevo que se espera de su repo |
| MINOR | Una comprobación nueva, que puede sacar problemas que ya estaban |
| PATCH | Un arreglo, o una herramienta más nueva |

Mientras la versión empiece por `0.`, lo que obliga a cambiar algo sube MINOR.

Para publicar, un PR titulado `chore: version X.Y.Z` pasa lo de `## [Sin publicar]` a
`## vX.Y.Z (AAAA-MM-DD)`. Al fusionarlo, la CI pone la etiqueta y hace la *release*
([detalle](README.md#publicar-una-versión)).
