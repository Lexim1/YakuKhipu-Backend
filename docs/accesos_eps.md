# Accesos EPS y pruebas de recepción

Una EPS del catálogo no es una cuenta de acceso. Cada persona que utilice el espacio EPS necesita un usuario activo, el perfil y rol EPS, su empresa asociada y una identidad del proveedor de acceso vinculada al usuario del portal. El vínculo de identidad se resuelve por emisor y subject; no se debe sustituir por el correo ni por una selección de empresa en el navegador.

## Comportamiento del portal

- Al crear el expediente se conserva la EPS indicada en el documento recibido. Sus usuarios ven el expediente al ingresar al espacio de su empresa.
- Una cuenta de Tacna no permite comprobar expedientes de otra EPS. Ese aislamiento es intencional.
- Los documentos internos de SUNASS no se muestran a la EPS. La visibilidad de los documentos se revisa por separado.
- Asociar una EPS no crea usuarios, no envía correo y no acredita notificación ni lectura. El portal no debe anunciar esos resultados como si hubieran ocurrido.
- Recepción muestra una advertencia si el catálogo informa cero usuarios EPS activos registrados. Este conteo no verifica si Keycloak habilitó el acceso, si la persona inició sesión ni si leyó el expediente. No expone nombres ni correos de usuarios.

## Habilitación de una EPS

1. Identificar el entorno y la empresa correcta, y confirmar qué personas están autorizadas a representarla.
2. Crear su identidad en el proveedor de acceso del entorno correspondiente, con credenciales individuales entregadas de forma privada.
3. Registrar el usuario del portal con perfil y rol EPS, activo y vinculado al identificador de esa empresa.
4. Vincular su emisor y subject en `seguridad.identidad_oidc` con el usuario del portal.
5. Probar que puede consultar un expediente propio y que no puede abrir expedientes ni documentos reservados de otra EPS.

No se necesita habilitar simultáneamente a todas las empresas del catálogo para empezar un piloto. Sí se necesita acceso para cada persona de las EPS que participen en las pruebas o en la operación. Los accesos de QA y producción se administran por separado.

## Prueba de estas correcciones

### Alta y primer ingreso mediante OTI en QA

1. Jefatura comunica la orden por el canal institucional. OTI registra el alta desde **Administración TI → Cuentas del portal**. La cuenta queda vinculada y pendiente. Repetir la operación con los mismos datos debe conservar el vínculo y crear una sola identidad.
2. En QA sin SMTP, la persona autorizada en Keycloak habilita esa identidad y establece la credencial inicial de prueba. Para una contraseña inicial, usar la opción temporal de Keycloak y un canal privado para su entrega. Los datos de acceso del caso deben ser ficticios.
3. OTI activa la cuenta en el portal. El backend verifica que la identidad vinculada, el marcador del alta y la cuenta coinciden y que Keycloak la tiene habilitada. La comprobación no acredita la entrega de la credencial ni el primer ingreso.
4. Entrar en el portal con la cuenta de prueba. Confirmar el primer ingreso y que sus expedientes y documentos se limitan a su EPS. Probar la misma comprobación con una segunda EPS aislada.

### Recepción de documentos

En QA, usar la EPS de prueba y las cuentas ya existentes. Desde Recepción de documentos, abrir Cargar PDF recibido: la fecha propuesta debe ser hoy en Perú y admitir una fecha anterior. Después de procesar el PDF, seleccionar Incorporar documento y Registrar expediente nuevo: la fecha de ingreso también debe ser editable. Comprobar que el valor elegido se mantiene al cambiar otros campos y queda guardado, sin modificar documentos anteriores. La fecha sugerida debe contrastarse con el documento o cargo antes de confirmar.

Para verificar la advertencia de cuentas, utilizar datos ficticios en una prueba aislada o una EPS autorizada sin usuarios activos. No se deben desactivar usuarios reales para forzar el aviso.

La prueba reportada con Valle de Agua y el acceso de Tacna se realizó en Railway. Estas correcciones deben revisarse e integrarse primero en QA; este cambio no crea cuentas en producción ni modifica sus datos.
