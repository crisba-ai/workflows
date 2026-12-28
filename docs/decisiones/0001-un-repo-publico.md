# 0001 — La CI común, en un repo público

- **Estado:** aceptada
- **Fecha:** 2026-12-28

## Contexto y problema

Varios proyectos repiten los mismos *jobs*: la puerta local, la búsqueda de secretos, la
revisión de los *workflows* y las puertas de cada PR. Una mejora hay que copiarla en
todos, y las copias se separan. Hay que ponerlos en un solo sitio, y decidir quién lo
puede ver.

## Opciones consideradas

1. **Un repo privado**, abierto a los demás repos de la cuenta.
2. **Un repo público.**
3. **Seguir copiando**, con la plantilla de la que nacen los proyectos.

## Decisión

La 2. En una cuenta personal, Dependabot no puede leer otro repo privado sin un token de
acceso: con la 1, las versiones nuevas habría que subirlas a mano en cada proyecto, o
guardar en todos un token que abre mucho más. La CI de un repo público, además, no gasta
minutos.

## Consecuencias

- Lo que se escribe aquí y los registros de su CI los ve cualquiera: ni nombres ni
  detalles de los proyectos que lo llaman ([`AGENTS.md`](../../AGENTS.md)).
- Solo abren PR los colaboradores, y la CI de un *fork* espera aprobación.
- Público no es abierto: sin licencia, nadie más puede usarlo ([`LICENSE`](../../LICENSE)).
  Abrirla más adelante es fácil; cerrarla después, no.

## Cuándo revisarla

Si los proyectos pasan a una organización: allí Dependabot sí puede leer repos privados.
