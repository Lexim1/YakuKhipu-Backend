# QA antes de producción

Flujo obligatorio: rama de trabajo → PR a qa → CI + revisión → Render QA → pruebas del equipo → aprobación qa-aprobado → PR qa a master → producción.

Producción continúa en Railway observando master. Este cambio no modifica sus servicios, variables, base ni bucket. El backend tiene como rama predeterminada feature/BK-1: la regla de producción debe apuntar literalmente a master.

## Operación diaria

1. Crear una rama desde qa y abrir un PR hacia qa.
2. Esperar el trabajo validar y la aprobación de otra cuenta. Cada cambio nuevo requiere otra validación y revisión.
3. Integrar a qa y esperar que Render publique ese SHA.
4. Actions comprueba /qa/version y /ready. Una compilación correcta no acredita por sí sola el despliegue ni la aceptación funcional.
5. Probar ingreso, roles, UFI, PDF digital y escaneado/OCR, fechas, asignación, seguimiento y descarga. Comparar los campos extraídos con el documento original.
6. En el run de Actions, abrir Review deployments y aprobar qa-aprobado. Responsables: Lexim1, vAlp092 y CoffeLexus. La cuenta que disparó el run no puede aprobarlo. Lexim1 y CoffeLexus pertenecen a Alexia: coordinar revisión entre Alexia y Aracelly, aunque GitHub distinga sus cuentas.
7. El trabajo comprueba otra vez el SHA después de aprobar. Si QA ya cambió, falla. Otra versión requiere su propia aprobación.
8. Abrir un PR qa → master y obtener revisión. Master exige validar y el despliegue aprobado de ese candidato a qa-aprobado.
9. Fusionar ese PR publica a través del despliegue actual de Railway. Comprobar después salud e ingreso productivos.

Si master avanzó, actualizar qa, resolver conflictos y repetir las pruebas. No incorporar cambios nuevos solo en el PR de producción ni aprobar un run antiguo como aprobación de otra versión.

## Frontend y backend juntos

Los cambios del frontend Lexim1/YakuKhipu también entran por qa. Después del CI, su automatización abre un PR a backend/qa que fija el mismo SHA de React en Dockerfile.qa y Dockerfile. Modificar Dockerfile en qa no publica Railway; prepara el candidato que después se propondrá a master con el frontend probado.

Revisar e integrar ese PR del backend y esperar Render. Si el trabajo del frontend agotó su espera durante la revisión, usar Actions → run de la versión → Re-run failed jobs. No hace falta cambiar código. Aprobar qa-aprobado en ambos repositorios y proponer qa → master en cada uno. La publicación efectiva del portal la produce backend/master.

La sincronización usa el secreto existente BACKEND_PR_TOKEN, limitado al backend con Contents/Pull requests de escritura. No requiere credenciales de Railway, Neon ni del bucket. Si falta o venció, falla; corregirlo o preparar manualmente el mismo PR de pins, manteniendo las reglas de revisión.

## Configuración en ambos repositorios

- Ruleset activo para refs/heads/qa: PR, una aprobación, descartar aprobación al cambiar código, aprobación del último push, conversaciones resueltas, validar de GitHub Actions y rama actualizada con base. Bloquear force push y eliminación; sin bypass.
- Ruleset activo para refs/heads/master: lo anterior más el entorno obligatorio qa-aprobado.
- Entorno qa-aprobado: los tres revisores indicados, impedir autorrevisión, impedir bypass de administradores, permitir exclusivamente la rama qa.

Estas reglas bloquean el atajo normal mientras estén activas. Una administradora puede editar la propia configuración; GitHub Free no hace inmutable la autoridad de la propietaria. No editar reglas ni desplegar manualmente en Railway para saltar la revisión.

## Render QA

Los servicios gratuitos yakukhipu-qa y yakukhipu-qa-acceso deben estar conectados al proveedor GitHub y a la rama qa, conservando sus Dockerfiles, variables privadas, plan y verificaciones de salud.

Usar despliegue automático On Commit: qa ya exige CI antes de integrar. After CI Checks Pass puede esperar al workflow que a su vez espera Render y la aprobación, provocando un bloqueo circular.

Un repositorio añadido como URL pública permite despliegues manuales pero no recibe los cambios de GitHub. Comprobar Source además de Branch.

/qa/version solo se registra con APP_ENV=qa. Muestra únicamente los SHA del backend y del frontend incorporado en la imagen. No muestra secretos, conexiones ni documentos. La disponibilidad no sustituye las pruebas funcionales ni garantiza la calidad del OCR.

Las migraciones se revisan y prueban sobre Neon QA antes de su ejecución deliberada en producción. Estos workflows no ejecutan migraciones ni copian datos entre ambientes.

## Activación inicial

La protección está completa cuando se verifican los rulesets guardados, ambos entornos, Source/Branch de Render y un primer run de QA. Los PR que instalan los workflows deben revisarse e integrarse a qa. Hasta entonces no hay una aprobación verificable para liberar candidatos nuevos. No desactivar el requisito para resolver esa espera.
