# QA en Render y Neon

Producción continúa en Railway. QA usa dos servicios Render gratuitos y un proyecto Neon Free independiente. La rama estable prevista es `qa`. No necesita una computadora del equipo encendida.

En la instalación inicial, los servicios apuntan a `codex/qa-render-neon` mientras el PR #36 hacia `qa` espera la aprobación requerida por GitHub. Al integrarlo, cambiar la rama de ambos servicios a `qa` en Render y comprobar los commits desplegados. Mantener la protección de revisión.

## Componentes

- Portal React y API FastAPI: `Dockerfile.qa`. Fija el commit del frontend; muestra un aviso QA.
- Worker PDF: segundo proceso supervisado en la misma instancia del portal. Usa Poppler y Tesseract en español. No ejecuta OmniRoute ni llama a un modelo de IA.
- Acceso: `infra/render/Dockerfile.keycloak.qa`, realm `yakukhipu-qa` y cliente confidencial con PKCE.
- Base del portal: `yakukhipu_qa` en Neon.
- Base de identidades: `yakukhipu_keycloak_qa`, con una cuenta técnica diferente.
- Originales: bucket privado `yakukhipu-qa-documentos` de Neon Object Storage, compatible con el cliente S3 existente.

El arranque combinado solo admite `APP_ENV=qa`, la base `yakukhipu_qa`, cookies HTTPS, una clave de sesión propia y `LLM_ENABLED=false`/`CHAT_ENABLED=false`. La imagen y el arranque Railway no cambian.

## Instalación reproducible

1. Crear un proyecto Neon Free en una región compatible con Object Storage; para esta instalación, Virginia (`aws-us-east-1`). Mantener cuentas y secretos independientes de Railway.
2. Ejecutar `python -m scripts.preparar_qa` localmente. Exporta `sql/local/qa_instalacion.json` a partir del SQL entregable y la migración de revocación OIDC: estructura y catálogos de permisos, sin los datasets, expedientes, documentos o sesiones anteriores. Aplicar las sentencias en una única transacción, solo a una base QA nueva. El rol SQL separado del worker corresponde al despliegue Railway y no se crea en QA.
3. Crear el usuario de ejecución del portal y concederle el rol técnico `yakukhipu_final_api`; crear una cuenta distinta para Keycloak con acceso de creación a su esquema public. La cuenta propietaria de instalación no se configura en el portal.
4. Crear un bucket privado y una credencial limitada a lectura/escritura de almacenamiento. Configurar el endpoint, región y direccionamiento path de Neon.
5. Publicar primero el commit frontend en `qa`; fijar su SHA en `Dockerfile.qa`. Publicar después el backend en `qa`. No actualizar `Dockerfile` ni fusionar a `master` para probar.
6. Crear un servicio web Render **Free** con el repositorio backend, rama `qa` y `Dockerfile.qa`; puerto 10000 y comprobación `/ready`. Completar las variables de `.env.example` con los valores QA.
7. Crear otro servicio web **Free** con `infra/render/Dockerfile.keycloak.qa`. Configurar `KC_DB_URL` JDBC con TLS, `KC_DB_USERNAME`, `KC_DB_PASSWORD`, `KC_HOSTNAME` con el dominio real y `QA_PORTAL_ORIGIN` con el portal real. Configurar una contraseña de administración, el secreto OIDC y las cuatro contraseñas de prueba mediante variables privadas. La comprobación HTTP es `/realms/yakukhipu-qa/.well-known/openid-configuration`.
8. La importación inicial crea el realm y cuentas `qa.jefatura`, `qa.coordinacion`, `qa.analista` y `qa.eps`. Los identificadores del archivo de realm permiten vincularlas al usuario y rol correspondientes en la base del portal. No contiene contraseñas: los valores se obtienen del entorno al importar. Un realm existente se conserva en los reinicios; cambiar las variables iniciales no rota sus credenciales.
9. Registrar el emisor OIDC real y crear una EPS sintética identificada como QA. No copiar identidades, sesiones ni expedientes de producción.
10. Verificar ingreso y salida, permisos por perfil, carga de un PDF, procesamiento, incorporación y descarga. Comprobar que sobreviven a un reinicio antes de dar el entorno por validado.

## Actualizaciones y operación

### Actualización IAM de una base QA existente

Antes de integrar el cambio IAM a `qa`, comprobar con la cuenta propietaria que `current_database()` devuelve `yakukhipu_qa`, que existe `seguridad.sesion` y que todavía no existen la columna `oidc_sid` ni la tabla `seguridad.salida_oidc`. Conservar un punto de recuperación comprobado de QA o preparar su recreación desde datos sintéticos. Aplicar una sola vez `sql/migraciones/20261215_revocacion_oidc.sql` con `psql -X -v ON_ERROR_STOP=1 -f sql/migraciones/20261215_revocacion_oidc.sql`, usando la misma conexión QA verificada para la comprobación anterior; no usar la conexión de producción. La migración se ejecuta en una transacción; si falla, investigar antes de desplegar. Confirmar después la columna, la tabla y los permisos del rol `yakukhipu_final_api`. Solo entonces integrar el PR y comprobar `/ready`, ingreso y cierre de sesión. No ejecutar el instalador de cero sobre la base existente.

### Cierre de sesión iniciado en Keycloak

El archivo del realm configura el cierre por backchannel al crearlo. Keycloak conserva un realm existente al iniciar con `--import-realm`. Para actualizarlo, entrar a la consola de **Keycloak QA** y abrir `yakukhipu-qa` → Clients → `yakukhipu-qa-portal` → Settings → Logout settings.

1. Dejar **Front channel logout** desactivado.
2. Establecer **Backchannel logout URL** en `https://yakukhipu-qa.onrender.com/api/auth/backchannel-logout` y activar **Backchannel logout session required**. Conservar las URI exactas y PKCE S256.
3. Con el candidato de QA desplegado, iniciar sesión con una cuenta de prueba en dos perfiles de navegador distintos. Confirmar que `GET /api/sesion` funciona en ambos. En la consola de Keycloak, cerrar únicamente una de las sesiones de esa cuenta.
4. Consultar de nuevo `GET /api/sesion` en ambos perfiles, antes de volver a iniciar sesión. La sesión cerrada debe recibir HTTP 401 y la otra debe seguir activa. Registrar el SHA del backend que publica `/qa/version` y el resultado.

### Error HTTP 502 en QA

Comprobar por separado [la salud del portal](https://yakukhipu-qa.onrender.com/ready) y [los metadatos OIDC](https://yakukhipu-qa-acceso.onrender.com/realms/yakukhipu-qa/.well-known/openid-configuration). Si ambos devuelven 502, consultar [el estado de Render](https://status.render.com/) y revisar si el incidente afecta el plan Free. Tras la recuperación, repetir ambas comprobaciones y verificar `/qa/version` antes de iniciar las pruebas. Si persiste, el propietario del espacio debe revisar Events y Logs del servicio afectado para distinguir un error de despliegue, puertos, arranque, memoria o conexión con Neon.

Los cambios frontend se prueban y se publican en `qa`. Actualizar el pin de `Dockerfile.qa` mediante un cambio backend también en `qa`; Render reconstruye únicamente QA. El workflow del frontend valida los pushes QA, pero solo abre propuestas de actualización productiva cuando la rama es `master`.

Los dos procesos del portal comparten 512 MB en el plan Free: probar primero documentos pequeños y revisar memoria si hay reinicios. Un trabajo interrumpido conserva su estado en PostgreSQL y puede retomarse después del plazo de recuperación de 20 minutos. La revisión humana de los datos extraídos sigue siendo necesaria.

Render Free se suspende por inactividad y la primera visita puede tardar en despertar portal y acceso. Ambos servicios comparten las horas gratuitas del espacio de trabajo. Neon también tiene límites de cómputo, transferencia y espacio. No se configura tarjeta, plan de pago ni mecanismo para impedir la suspensión. Revisar Usage en ambas plataformas y detener las pruebas si se alcanza una cuota.

`Dockerfile.qa` activa `OIDC_PROVIDER=keycloak`. Con `OIDC_ISSUER` apuntando a la URL HTTPS del realm, el botón entrega al navegador la ruta de autorización de Keycloak. Si Keycloak está inactivo, Render lo inicia al recibir esa navegación. La consulta de metadatos y claves se realiza en el retorno, antes de abrir una sesión del portal. Para probar el arranque en frío, dejar inactivo el servicio de acceso y pulsar «Iniciar sesión» desde un navegador sin sesión. Verificar que la espera ocurre en el dominio de acceso y que aparece el formulario al quedar listo.

Mantener datos ficticios o autorizados para pruebas. Los archivos se conservan en el bucket privado y el texto por páginas en PostgreSQL; esta versión todavía no implementa borrado automático de originales después del OCR.

## Consulta desde DataGrip

DataGrip es el cliente: PostgreSQL se ejecuta en Neon. No requiere instalar Docker ni PostgreSQL local.

Crear una fuente **YakuKhipu QA — Neon**, tipo PostgreSQL, con host, puerto 5432, base `yakukhipu_qa` y una cuenta QA. Usar SSL y verificar el certificado y el nombre del servidor. Obtener los datos de Connect en Neon; guardar la contraseña en el gestor del cliente, nunca en el repositorio. Descargar el controlador desde DataGrip cuando lo solicite.

Para consulta habitual conviene una cuenta de solo lectura. Las migraciones y la administración se ejecutan con la cuenta propietaria y una comprobación previa de que el destino es QA. No reutilizar las credenciales del portal para administrar el esquema.

## Accesos de esta instalación

Portal: https://yakukhipu-qa.onrender.com/ingreso. Espacio Render: `yakukhipu`. Proyecto Neon: `yakukhipu-qa`.

| Perfil de prueba | Usuario | Variable privada de contraseña en el servicio de acceso |
| --- | --- | --- |
| Jefatura | qa.jefatura | QA_PASSWORD_JEFATURA |
| Coordinación | qa.coordinacion | QA_PASSWORD_COORDINACION |
| Analista | qa.analista | QA_PASSWORD_ANALISTA |
| EPS | qa.eps | QA_PASSWORD_EPS |

Las contraseñas se consultan en Render, servicio `yakukhipu-qa-acceso`, Environment. Son cuentas compartidas de prueba; no sustituyen las cuentas individuales de una entrega productiva. Los correos terminados en `.invalid` son ficticios y no reciben mensajes. Guardar las contraseñas en el gestor acordado por el equipo.

## Validación repetible

Los formularios de recepción registran ingresos operativos. El servidor identifica como datos de prueba los ingresos de `APP_ENV=qa`, con procedencia `sintetico`. La consulta pública los excluye y producción también los excluye de expedientes, documentos y bandeja. Las marcas históricas se conservan para no cambiar la procedencia de registros existentes. Este cambio de aplicación no modifica el esquema ni requiere ejecutar el instalador SQL sobre una base instalada.

El recorrido integral de backend usa el portal, Keycloak, el worker y el almacenamiento del QA oficial. Crea un expediente **ficticio y sin publicar**. Usa cuatro sesiones OIDC separadas para recibir, asignar, requerir, responder, verificar, registrar el informe y resolver. Comprueba el OCR de una página, la integridad de las descargas, el rechazo de una versión obsoleta y la ausencia de vencimiento sin notificación y calendario acreditados.

Con las dependencias de `infra/render/requirements-validacion.txt`, ejecutar `python -m scripts.validar_ufi_integral_qa --backend SHA_COMPLETO --evidencia RUTA_LOCAL.json`. El SHA se obtiene de `/qa/version`. Introducir las contraseñas QA de forma interactiva. El archivo de evidencia registra el candidato, el resultado, las actuaciones y las huellas de los PDF. Si el candidato cambia o falla un paso, la prueba devuelve un código distinto de cero y conserva el expediente ficticio para diagnóstico. Guardar la evidencia por fuera del repositorio.

Con la configuración QA en el entorno y dependencias de `infra/render/requirements-validacion.txt`, ejecutar `python -m scripts.validar_qa`. Comprueba la base, el cliente OIDC, escritura/lectura privada de almacenamiento, recursos públicos y restricciones sin sesión. Adapta la ruta de certificados para Windows o Linux y no llama a IA.

`python -m scripts.probar_recorrido_qa` crea dos expedientes sintéticos con PDF digital y PDF de imagen, comprueba la extracción/OCR por el worker desplegado, la cifra de control 120, incorporación, asignación, descarga íntegra y permisos Analista/EPS. Crea sesiones técnicas propias para esa verificación y nuevos registros QA en cada ejecución; no certifica por sí solo el ingreso por navegador ni la precisión OCR general. El ingreso/salida real de Jefatura se comprobó también por navegador el 15/12/2026.

La comprobación del primer arranque está documentada en `validacion_2026-12-15.md`. Las cuotas gratuitas y el arranque lento, especialmente de Keycloak, siguen aplicando.

Fuentes: https://render.com/docs/free, https://neon.com/docs/introduction/plans y https://neon.com/docs/storage/overview.
