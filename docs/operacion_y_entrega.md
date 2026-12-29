# Operación, QA y entrega a mantenimiento

Esta entrega prepara código y documentación. No acredita una aceptación funcional completa ni autoriza una limpieza destructiva en producción.

## Arquitectura que se mantiene

- Portal: React compilado y API FastAPI en un servicio.
- PostgreSQL de YakuKhipu: expedientes, relaciones, actuaciones, fuentes y trabajos.
- Bucket: originales privados, todavía necesarios en la implementación actual.
- Worker: extracción digital y OCR; análisis con IA opcional.
- Keycloak y su PostgreSQL: identidades y acceso.

La base es un servicio PostgreSQL, no un archivo SQL ejecutado por cada consulta. El servidor conserva sus datos en un volumen.
El SQL y el dump del repositorio son medios de instalación. No son respaldos actualizados de Railway.
DataGrip es un cliente y puede consultar tanto PostgreSQL local como remoto; instalarlo no instala el servidor.

## Entornos

Producción permanece en Railway. Desde el 15/12, la preparación de QA utiliza un espacio Render separado, Neon Free para las bases y Neon Object Storage para originales privados.
La configuración reproducible y sus verificaciones están en [QA Render y Neon](../infra/render/README.md).
El portal y un worker PDF comparten la instancia gratuita de QA; el acceso OIDC tiene otro servicio y su propia base. Las cuentas, datos y secretos son independientes de producción.
El equipo puede utilizar QA con la computadora de la desarrolladora apagada. Docker y PostgreSQL locales son opcionales para desarrollo; DataGrip se conecta a Neon.
La disponibilidad y la capacidad dependen de las cuotas gratuitas y de la suspensión por inactividad. Registrar la verificación real del despliegue antes de comunicar que QA está listo.

## Consulta en DataGrip

1. Crear una fuente PostgreSQL y distinguir nombres: PRODUCCIÓN SOLO LECTURA y QA LOCAL.
2. Para producción, obtener por el canal del administrador un acceso existente y una cuenta de lectura. No publicar un puerto nuevo como parte de esta guía.
3. Elegir la base yakukhipu_final. No asumir que la base predeterminada del servicio contiene las tablas de la aplicación.
4. Mantener el modo de lectura del cliente, sin considerarlo sustituto de los permisos de PostgreSQL.
5. Abrir database/diagnostico_solo_lectura.sql y revisar los resultados agregados.
6. Para QA, conectarse al PostgreSQL local preparado para pruebas. No importar el instalador completo sobre una base existente.

No se han guardado contraseñas ni creado nuevas conexiones persistentes en DataGrip durante esta entrega.

## Cambio y despliegue

1. Crear rama de trabajo; mantener un cambio revisable por entrega.
2. Validar backend: python -m pytest tests/unit tests/api y python -m scripts.exportar_openapi --check.
3. Validar frontend: npm run lint, npm run test:contract, npm run test:sync y npm run build.
4. Ejecutar integración PostgreSQL y recorridos por rol en QA con datos ficticios.
5. Registrar commits backend/frontend, migraciones, resultados y responsable de aceptación.
6. Respaldar y comprobar recuperación antes de cambios de datos o esquema en producción.
7. Promover los mismos commits aceptados. El Dockerfile backend fija FRONTEND_COMMIT; actualizarlo al commit frontend aprobado.
8. Verificar ingreso, carga, procesamiento e incorporación después del despliegue.
9. Conservar la versión anterior del programa y un procedimiento de reversión compatible con las migraciones.

El workflow backend añadido comprueba unidades/API y contrato; no despliega, no prueba PostgreSQL real y no certifica el flujo completo.
La protección de ramas y el disparador Railway deben comprobarse en las plataformas: los archivos locales no imponen por sí solos esas políticas.
No volver a ejecutar el SQL instalador para publicar una actualización del portal.

## Limpieza de producción

Antes de retirar datos: inventario de tablas y objetos, dependencias, clasificación por fuente, respaldo recuperable y lista exacta revisada.
simulado=true no es autorización de borrado. Los registros históricos pueden alimentar reportes y contexto financiero.
No eliminar automáticamente documentos sin fragmentos: algunos son índices o metadatos legítimos.
Reconciliar archivos sin referencia y definir retención del texto duplicado de procesamiento; no hay eliminación masiva en esta entrega.
OmniRoute está acoplado al arranque del worker. Revisar la configuración efectiva antes de retirar ese componente.

## Agente operativo y consulta con IA (entregable E09)

Según el plan vigente `PDT-YK-005` v0.3, el agente opera en dos capas separadas (detalle completo en `docs/configuracion_agente_e09.md`):

- **Capa operativa y búsqueda determinista (siempre activa, sin IA generativa):** recomendación explicable de carga y asignación (`GET /api/asignaciones/carga`), búsqueda documental por página (`GET /api/agente/buscar`), OCR y cálculo de plazos/alertas por reglas del portal.
- **Capa generativa (apagada por defecto por seguridad):** `CHAT_ENABLED=false` y `LLM_ENABLED=false` por defecto impiden llamadas a modelos de IA hasta configurar proveedor y completar la validación en QA (`T08`/`T09`).
- El frontend requiere confirmación explícita del backend (`asistente_habilitado=true`) y perfil SUNASS con `agente.consultar`; si no está habilitado, oculta el panel conversacional y lo carga de forma diferida solo cuando se activa.
- No se borran conversaciones ni propuestas existentes al activar o desactivar flags. Antes de habilitar la capa generativa en producción, completar la evaluación definida en `docs/configuracion_agente_e09.md` y `docs/plan_ia_validacion.md`.

## Criterios pendientes para aceptar el producto

- QA reproducible y recorrido CPI/UFI/RP por roles.
- Copias de seguridad de datos e identidades y simulacro de restauración.
- OCR medido por tipo de documento y revisión de campos críticos.
- Fecha de registro automática; fechas documentales sugeridas, confirmadas y con procedencia.
- Reglas de notificación, calendario y plazos validadas con SUNASS.
- Monitoreo y responsables de incidentes, despliegues y acceso institucional.
- Manual operativo, diccionario de datos y transferencia a un ingeniero que no participó en el desarrollo.
- Inventario de versiones, secretos en el gestor correspondiente y procedimiento para sustituir al responsable.
