# Verificación de QA — 15 de diciembre de 2026

## Recursos creados

| Recurso | Identificador y destino |
| --- | --- |
| Espacio Render Hobby | yakukhipu, tea-dcgmj7afngtc73erfa5g |
| Portal y worker Free | srv-dcgms6rncjis739c1v50, https://yakukhipu-qa.onrender.com |
| Keycloak Free | srv-dcgmsdbl550s73fkahpg, https://yakukhipu-qa-acceso.onrender.com |
| Proyecto Neon Free | yakukhipu-qa, flat-shadow-70683168, AWS Virginia |
| Rama Neon | qa, br-muddy-scene-aq66p909 |
| Base del portal | yakukhipu_qa |
| Base del acceso | yakukhipu_keycloak_qa |
| Bucket privado | yakukhipu-qa-documentos, Neon Object Storage |

Se verificó el estado `live` de ambos servicios. Commit backend desplegado: `e127904491ac182f241357024cc86b27cc6ef7cf`. Frontend fijado: `66d6e3b58f434425b9ad9942a992972687fce2ed`.

La rama de despliegue inicial es `codex/qa-render-neon`. El PR https://github.com/Lexim1/YakuKhipu-Backend/pull/36 espera la revisión requerida para integrarse en `qa`. El primer push correctivo no inició automáticamente un despliegue; se aplicaron los cambios mediante despliegues explícitos al guardar la configuración. Revisar la conexión GitHub–Render y el disparador de publicación antes de depender del despliegue automático. Al aprobar el PR, cambiar la rama de ambos servicios a `qa`.

## Resultados

- Backend local: 145 pruebas, 144 aprobadas, una omitida por falta de herramientas OCR locales. OpenAPI comprobado.
- Frontend: lint, contratos, siete pruebas de sincronización y construcción aprobados.
- GitHub Actions: comprobación del PR backend aprobada para la preparación inicial.
- Instalación sobre una base independiente, sin importar datasets, expedientes ni sesiones anteriores. Exportador final: 155 sentencias de estructura y catálogos.
- Acceso de la aplicación mediante cuenta técnica limitada: escritura de cola PDF permitida; administración de usuarios denegada.
- TLS de PostgreSQL validado con el paquete de autoridades certificadoras certifi. Se conservan verificación de certificado, nombre del servidor y channel binding.
- Almacenamiento privado: escritura y lectura de control aprobadas; objetos transitorios de esa comprobación retirados.
- Recursos institucionales sin sesión responden 401; escritura desde un origen ajeno responde 403.
- Inicio de sesión real por navegador como `qa.jefatura`, redirección OIDC de retorno, bandeja y ficha del expediente comprobados. Cierre de sesión del portal y de Keycloak comprobado.
- Carga de PDF digital y de PDF compuesto por una imagen, lectura por el worker remoto y cifra de control 120 reconocidas. La segunda prueba confirmó origen `ocr`.
- Incorporación UFI, asignación a Analista, consulta por Analista/EPS, denegación de recepción y descarga del original con el mismo SHA-256 aprobadas.
- Chat e inferencia generativa deshabilitados.

Estado al terminar las pruebas: cuatro identidades, una EPS sintética, tres expedientes/documentos, tres PDF listos, ninguna lectura PDF pendiente ni fallida, dos asignaciones activas. La primera prueba quedó incorporada sin asignar; las dos siguientes completaron el recorrido verificado. Todos esos registros son simulados.

## Límites de la comprobación

Los dos PDF de control no estiman la fiabilidad OCR sobre documentos reales. Faltan la campaña de casos CPI/UFI/RP, carga concurrente, documentos grandes, medición de errores por campo y prueba de recuperación después de reinicio. Los plazos permanecen pendientes de reglas y calendario validados por SUNASS; no se introdujeron reglas legales ficticias.

Render Free suspende por inactividad. El primer arranque de Keycloak de esta instalación tomó varios minutos con el cómputo gratuito. Los datos viven en Neon y en su bucket, no en el disco temporal del contenedor ni en la laptop.

Las cuentas y contraseñas son propias de QA y están en las variables privadas de Render. No se copiaron credenciales de producción, no se contrató un plan de pago ni se cambiaron los servicios Railway.
