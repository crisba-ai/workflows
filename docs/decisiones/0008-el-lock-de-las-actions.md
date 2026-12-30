# 0008 — Las Actions, por SHA y además en su lock

- **Estado:** aceptada
- **Fecha:** 2026-12-30

## Contexto y problema

Cada Action va por su SHA. Eso fija la que se nombra, pero no las que ella use por dentro; y que
el SHA sea de verdad de su repo, y no de un *fork*, solo lo mira zizmor en el PR.

Desde octubre de 2026 GitHub tiene un
[lock para las Actions](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles),
`actions.lock`. Las fija todas y, al correr, rechaza un commit que no sea del repo y de la versión
que dice.

## Opciones consideradas

1. **Solo el SHA**, como hasta ahora.
2. **El lock, y etiquetas en los *workflows*.** Es lo que recomienda GitHub: con el lock, el SHA ya
   no hace falta.
3. **El lock, y también el SHA.**

## Decisión

La 3. El lock lo escribe la herramienta oficial, con `--no-narrow` para que no toque los SHA, que
se quedan por tres motivos:

- **El lock no llega a todo.** No cubre las
  [llamadas a *workflows* de otro repo](https://github.com/github/gh-actions-lock/issues/179), y para
  las acciones propias quienes lo hacen
  [recomiendan seguir con el SHA](https://github.com/github/gh-actions-lock/issues/183#issuecomment-6294215895).
  Con etiquetas en los pasos habría dos reglas, según el sitio.
- **Si está mal escrito, GitHub corre sin él y
  [no avisa](https://github.com/github/gh-actions-lock/issues/125).** Con el SHA, corre el mismo
  código.
- **Con etiquetas, Dependabot puede proponer
  [una rama sin fusionar](https://github.com/github/gh-actions-lock/issues/273)** que se llame como
  una versión.

`seguridad.yml` comprueba el lock del repo que lo tenga, con la
[Action de GitHub](https://docs.github.com/en/actions/how-tos/administer/enforce-workflow-lockfiles).
Y zizmor corre con `--ignore-lockfile`: donde hay un lock, dejaría de mirar si cada Action va por
SHA y si ese commit es suyo.

No se exige en *Settings* (*Require lockfile*). Pararía a quien no tenga el lock o lo tenga mal, que
aquí ya se ve en el PR; y lo haría dejando al PR
[a la espera de sus *checks*, sin decir por qué](https://github.com/github/gh-actions-lock/issues/125#issuecomment-6426231077).

## Consecuencias

- Hoy se gana poco: ninguna de las Actions que se usan trae otras dentro. Lo que cambia ya es que
  GitHub comprueba cada commit al correr, y no solo la CI en el PR.
- La Action que lo mira corre en el *job*, sin contenedor, con red y con un token de solo lectura.
  Baja su programa y comprueba su suma, que va en el commit fijado.
- Si el autor de una Action borra la etiqueta que dice el lock, GitHub se niega a correrla, también
  en los repos que llaman. Se arregla con una versión nueva.
- Quien cambia un `uses:` a mano tiene que rehacer el lock. `tests/test_contrato.py` lo dice sin red.

## Cuándo revisarla

Cuando el lock cubra también las llamadas a *workflows* y las acciones propias: entonces el SHA
sobra.
