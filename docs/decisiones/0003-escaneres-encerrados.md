# 0003 — Los escáneres, en su contenedor y sin red

- **Estado:** aceptada
- **Fecha:** 2026-12-28

## Contexto y problema

Un escáner lee todo el código de un repo, que puede ser privado, dentro de la CI. Si una
versión viene manipulada, ese código sale por la red. No es teoría: en marzo de 2026 le
pasó a Trivy, con un binario, sus Actions y varias imágenes
([GHSA-69fq-xp46-6x23](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)).

## Opciones consideradas

1. **La Action oficial de cada escáner**, por SHA. Suma el código de la Action al del
   escáner, y los dos corren con la red y el entorno del *job*.
2. **Bajar el binario**, por versión y suma SHA-256. Se sabe qué corre, pero no se limita
   qué puede hacer, y subirlo de versión es a mano: Dependabot no lo ve.
3. **La imagen oficial, por versión y *digest***, sin red, sin permisos de sistema y con el
   repo de solo lectura.

## Decisión

La 3, con la lista en `herramientas/Dockerfile` y un único sitio que los lanza,
`herramientas/herramienta.sh`. El archivo no se construye: tiene esa forma porque
Dependabot la entiende y sube versión y *digest* en un PR.

zizmor es la excepción: con red y con el token de solo lectura del *job*, porque pregunta
a GitHub si cada SHA es de verdad de su repo y si alguna Action tiene avisos.

Desde la [0008](0008-el-lock-de-las-actions.md) hay otra: el lock de las Actions lo mira la Action de
GitHub, sin contenedor.

## Consecuencias

- Un escáner manipulado no puede cambiar el repo ni sacar el código. zizmor sí podría
  sacarlo: es el que hay que mirar con más cuidado al subirlo.
- La puerta `edad` frena las imágenes con menos de siete días.
- Hace falta Docker para correrlos; en local, la puerta usa los *hooks* de pre-commit.

## Cuándo revisarla

Se revisó al llegar el lock de las Actions ([0008](0008-el-lock-de-las-actions.md)), y sigue igual:
el lock fija qué código corre, pero no limita qué puede hacer.
