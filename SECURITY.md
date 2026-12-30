# Seguridad

## Cómo avisar de una vulnerabilidad

Por el aviso privado de GitHub, nunca en un PR:
<https://github.com/crisba-ai/workflows/security/advisories/new>.

Cuenta qué encontraste, cómo reproducirlo y qué puede hacer quien lo aproveche. Es un
proyecto de una persona: la respuesta es de buena fe, con un primer acuse en unos siete
días.

## Versiones con arreglos

Solo la última. Un arreglo sale como una versión nueva, con su entrada en `### Security`
del [`CHANGELOG.md`](CHANGELOG.md).

## Lo que ya hace este repo

- **Permisos**: los *workflows* piden solo lectura, y no reciben secretos. Los únicos que
  escriben son `publicar.yml`, en el registro de imágenes, y `version.yml`, que pone la etiqueta
  de cada versión. Lo hacen desde un *job* que no corre nada del proyecto.
- **Cadena de suministro**: Actions por SHA y en su lock, imágenes por *digest*, dependencias
  en `uv.lock`, y siete días de espera antes de usar una versión nueva.
- **Las imágenes que publica**: la que se sube es la que pasó las pruebas, con la lista de lo
  que lleva y el commit del que sale. Todavía no van firmadas.
- **Escáneres encerrados**: en su contenedor, sin permisos de sistema, con el código de
  solo lectura y sin red, salvo el que consulta a GitHub.
- **`main` protegida**: solo cambia por PR, con commits firmados y la CI en verde. Las
  etiquetas de versión no se mueven, y las *releases* publicadas no se pueden cambiar: se
  comprueba con `gh release verify vX.Y.Z --repo crisba-ai/workflows`.
