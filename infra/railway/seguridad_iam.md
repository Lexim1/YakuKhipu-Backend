# Actualización de seguridad IAM de YakuKhipu

## Migración y cambio de credenciales

1. Restaurar respaldos recientes de KeycloakDB, `yakukhipu_final` y los archivos PDF en un entorno aislado. Comprobar que el emisor esperado y los vínculos `issuer/sub` corresponden a las cuentas de la prueba. Registrar el tiempo de recuperación, la fecha de los respaldos y quién comprobó el resultado.
2. En instalaciones existentes y en restauraciones del dump de instalación anterior a este cambio, aplicar primero `sql/migraciones/20261215_revocacion_oidc.sql` con `psql -v ON_ERROR_STOP=1` como dueño. El instalador de cero ejecuta ambas migraciones. No ejecutar de nuevo el instalador sobre una base existente.
3. Desplegar el portal y el worker con esta revisión. El siguiente acceso institucional exige una sesión con `sid` de Keycloak. Las sesiones anteriores de YakuKhipu requerirán volver a ingresar. `SESION_MINUTOS` vale 60 por defecto y acepta de 5 a 120.
4. En el cliente confidencial `yakukhipu-portal` de Keycloak, desactivar **Front channel logout**, configurar **Backchannel logout URL** con la URL HTTPS exacta del portal terminada en `/api/auth/backchannel-logout` y activar **Backchannel logout session required**. La notificación usa firma RS256, emisor y destinatario del cliente, vigencia y evento de cierre. Mantener Authorization Code con PKCE S256 y URIs de callback y salida exactas. Desactivar autorregistro, Implicit Flow, Direct Access Grants y otros flujos que este cliente no utilice. El BFF no usa refresh ni offline tokens. Verificar esos ajustes efectivos en la consola de la versión desplegada.
5. Aplicar `sql/migraciones/20261215_rol_worker.sql` antes de cambiar el login del worker. Crear un LOGIN dedicado sin permisos administrativos, concederle solo `yakukhipu_pdf_worker` y configurar su secreto y `DATABASE_URL` privada en el worker de Railway. Desplegar y comprobar colas y PDF antes de retirar la credencial anterior del worker. Si antes se compartía con el portal, rotar también la credencial del portal y retirar la anterior tras comprobar ambos procesos. El worker desplegado usa el rol limitado sin permisos en el esquema de seguridad.

La separación de roles no reemplaza el aislamiento de red ni el control de quién puede ver las variables de Railway. Mantener las cuentas de PostgreSQL y el secreto OIDC en el gestor de secretos. Usar una cuenta de administración y migraciones distinta de los procesos. Para KeycloakDB, verificar que el usuario de servicio tiene el DDL que Keycloak requiere solo en su base o esquema, sin privilegios administrativos sobre PostgreSQL.

## Baja de una cuenta

Desactivar la cuenta local en YakuKhipu y la cuenta en Keycloak, y ordenar el cierre de sus sesiones activas en Keycloak. El trigger de `usuario` invalida las sesiones locales incluso si el proveedor no entrega la notificación. No depender de que pulsar «deshabilitar» en Keycloak emita el aviso en todas las versiones o flujos.

Con la notificación configurada, el portal registra la revocación y rechaza un callback pendiente del mismo `sid`. Programar limpieza del registro temporal con una cuenta de mantenimiento: `DELETE FROM seguridad.salida_oidc WHERE vence < now();`. No enviar cuerpos ni consultas del callback a los logs. Configurar en el borde límites de frecuencia y tamaño para las rutas de login y de notificación, con umbrales probados para que un cierre masivo legítimo pueda propagarse.

## Controles de producción

| Control | Evidencia de aceptación |
| --- | --- |
| Administración Keycloak | El proxy rechaza `/admin/` y `/realms/master/` desde Internet y permite el ingreso del realm del portal. La consola solo es accesible desde el canal administrativo autorizado. `KC_HOSTNAME_ADMIN` identifica el dominio administrativo, el proxy aplica la restricción. Mantener fijo el hostname público HTTPS y comprobar que el proxy sobrescribe las cabeceras reenviadas. El puerto de métricas y los puertos de PostgreSQL se mantienen fuera de la entrada pública. |
| Credenciales y auditoría | Administradores nominativos con MFA, sin administrador temporal persistente. Política institucional de contraseña, defensa contra intentos repetidos y auditoría de accesos y administración en el realm. Verificar la retención y las alertas. |
| Conexiones PostgreSQL | Confirmar cifrado y validación del servidor en ambas conexiones. Para psycopg usar `sslmode=verify-full` y la CA correspondiente. Para Keycloak usar `KC_DB_TLS_MODE=verify-server` y la CA configurada si la versión e infraestructura lo admiten. Probar en el servicio y verificar `pg_stat_ssl`; una conexión cifrada por sí sola no prueba la validación de CA y hostname. |
| Respaldo | Restauración aislada reciente de ambas bases y PDF, con cifrado, retención, responsables y resultados registrados. El dump de instalación versionado no cubre las cuentas, sesiones ni los documentos de producción. |
| Flujo de acceso | Entrar con una cuenta de prueba. Cerrar su sesión desde Keycloak y comprobar que `GET /api/sesion` responde 401 sin recargar el navegador. Comprobar que otra sesión independiente no resulta afectada. Repetir con la baja local y con los perfiles SUNASS y EPS. Verificar una carga de PDF y su procesamiento con el usuario SQL del worker. |

Si falla el ingreso después del cambio, conservar los respaldos y corregir el desajuste del cliente o del esquema en el entorno de prueba. El esquema nuevo es aditivo. Para revertir el binario del portal, desactivar primero la URL de salida en Keycloak y mantener activas las bajas locales durante la incidencia.

Referencias: [especificación OIDC](https://openid.net/specs/openid-connect-backchannel-1_0.html), [proxy de Keycloak](https://www.keycloak.org/server/reverseproxy) y [TLS de base de datos](https://www.keycloak.org/server/db).
