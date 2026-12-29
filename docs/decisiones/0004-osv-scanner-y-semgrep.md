# 0004 — Dependencias con osv-scanner y código con Semgrep

- **Estado:** aceptada
- **Fecha:** 2026-12-28

## Contexto y problema

La CI común miraba secretos y *workflows*, pero no lo que más se ataca: las dependencias
y el código propio. Tiene que servir a repos privados sin pagar GitHub Advanced Security,
no mandar código fuera, y no dar trabajo en balde: una comprobación que salta sin motivo
se acaba callando entera.

## Opciones consideradas

Para las dependencias:

1. **osv-scanner**, de Google: vulnerabilidades (osv.dev) y licencias (deps.dev) de una
   vez, con excepciones que llevan motivo y fecha.
2. **`uv audit`**: viene con uv, pero no mira licencias.
3. **La revisión de dependencias de GitHub**: en repos privados es de pago.

Para el código:

1. **Semgrep Community** con las reglas de su comunidad, fijadas por commit.
2. **Las mismas reglas desde el registro de Semgrep** (`p/python`…): cambian sin avisar, y
   un PR puede fallar hoy por algo que ayer pasaba.
3. **Opengrep**, la bifurcación libre: el mismo motor, y habría que escribir las reglas o
   usar las mismas.
4. **CodeQL**: el más profundo; en repos privados es de pago.
5. **Solo las reglas `S` de ruff**, que ya corren en la puerta local.

## Decisión

osv-scanner y Semgrep Community, en `seguridad.yml` y encerrados como los demás
([decisión 0003](0003-escaneres-encerrados.md)).

- **El que sale a la red no ve el código, y el que ve el código no sale a la red.**
  osv-scanner recibe una carpeta aparte, solo con la lista de paquetes de PyPI.
- **Solo para el PR que trae el problema.** Lo que ya estaba en `main` sale como aviso, y
  lo vigilan las alertas de Dependabot, que son diarias.
- **Solo reglas de seguridad con confianza media o alta.** En proyectos reales, las de
  confianza baja y las que no son de seguridad daban sobre todo ruido.
- **Las reglas, en un submódulo** y no copiadas: su
  [licencia](https://semgrep.dev/legal/rules-license) deja usarlas dentro de casa, no
  repartirlas. El submódulo guarda solo la dirección y el commit; se bajan al correr.

Se comprobó antes de elegir, con fallos puestos a propósito. Semgrep encontró 6 (consulta
SQL, petición y ruta que elige el usuario, *shell*, JWT sin verificar, imagen sin
usuario); las reglas `S` de ruff, 3, y uno de ellos no lo vio Semgrep. Se quedan las dos:
ruff avisa además al escribir, en la máquina de cada uno.

## Consecuencias

- Dependen de servicios de fuera (osv.dev, deps.dev, PyPI, GitHub). Si no contestan, se
  repite tres veces y luego falla: «no pude mirar» no es «no hay problemas».
- Una regla nueva puede señalar código que ya estaba. Llega con una versión nueva de este
  repo, en el PR que la sube, y no por sorpresa.
- No sustituyen a la revisión: Semgrep Community mira cada archivo por separado, y en la
  prueba ninguna de las dos vio una petición hecha con httpx a la dirección del usuario.
- Los `compose.yaml` no se miran: esas reglas solo entienden el formato viejo.
- Cada carrera de `seguridad.yml` tarda más, y en un repo privado ese tiempo se paga.

## Cuándo revisarla

Si GitHub incluye CodeQL o la revisión de dependencias en los repos privados sin pagar
aparte; si `uv audit` mira licencias; o si cambia la licencia de las reglas.
