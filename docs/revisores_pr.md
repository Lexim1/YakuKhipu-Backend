# Revisora para propuestas de Lexim1

El workflow revisores-lexim1 gestiona las solicitudes de revisión de PR internos creados por Lexim1 hacia qa o master. Deja únicamente a CoffeLexus como revisora solicitada y retira solicitudes automáticas a otras personas o equipos. No cambia las propuestas de otras integrantes, los borradores ni los PR desde forks.

Si CoffeLexus ya aprobó el commit actual, no vuelve a solicitar esa revisión. Tras un cambio de código se vuelve a requerir revisión. No se emiten aprobaciones, no se fusionan PR y no se modifican los controles de qa-aprobado.

La tarea solo usa metadatos de GitHub. No realiza checkout ni instala o ejecuta código de la propuesta, y su token solo tiene permiso de escritura sobre pull requests. CODEOWNERS conserva las personas propietarias del código.

Debe integrarse en backend/qa para aplicarse a los PR automáticos de actualización del frontend creados desde esa rama. No requiere cambios en Railway ni variables privadas.
