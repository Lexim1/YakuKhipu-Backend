# Entrega técnica YK-B01 a YK-B10

Este informe conserva el alcance del PR 52. La implementación posterior de reglas
y metas con las fuentes aportadas se documenta en `plazos_rgt_implementados.md`;
la ausencia de catálogo descrita aquí corresponde al estado anterior de QA.

Base: QA `0d6f7e6347698ea7da9e308526fffa2b1415d6e2`, incorporando el PR 50
(`7e4a336`) todavía abierto al comprobar GitHub. Fecha: 21/12/2026.
La propuesta conserva los commits anteriores; si se integra primero el PR 50,
GitHub descontará ese contenido del diff de esta propuesta.

## Cambios y criterio por tarea

| Tarea | Entrega técnica | Qué impide su cierre definitivo |
|---|---|---|
| B01 | Diccionario de siete entidades generado desde PostgreSQL, diagrama y dependencias en contratos_backend.md; ORM alineado por PR 50 | Semántica de importes TEXT/NUMERIC, claves candidatas y revisión cruzada institucional |
| B02 | FK compuestas del PR 50 probadas con escrituras positivas/negativas; SQLSTATE 23503 cuando cruza expediente | Integración y comprobación de la versión desplegada |
| B03 | Motor con regla/vigencia/calendario/evidencia; falla de forma explícita sin fecha inventada | Reglas y ejemplos institucionales autorizados; QA aún carece de reglas validadas |
| B04 | Recorridos CPI/UFI/RP hasta autorización, rechazo y archivo; conserva ID, evidencia e historial | Conformidad de SUNASS de variantes y prueba del portal desplegado |
| B05 | Instalación desde cero; actualización de estructura anterior con filas y fallo atómico por reaplicación; restauración en otra base | Ejecución del candidato en CI y revisión cruzada |
| B06 | Revoca DELETE de expediente/documento al rol API, conserva INSERT/UPDATE; prueba aislamiento EPS, concurrencia y sesiones independientes | Login/Keycloak y bucket desplegados con versión candidata; cuentas personales de consulta requieren alcance y destinatario autorizados |
| B07 | Contrato de original, extracción, fragmento, historial, ficha y caché; conserva originales | SUNASS debe definir custodia, duración de retención y eliminación |
| B08 | Recomendación determinista por carga/antigüedad; comprobación de asignaciones concurrentes | Acordar especialidad, capacidad y disponibilidad si deben influir en el cálculo |
| B09 | Regresión PostgreSQL real y recuperación por cantidades/huellas; CI ejecutará también actualización aislada | CI del PR y QA desplegada; no equivale a validación institucional |
| B10 | Extrae verificar_evidencia a respuestas.py sin mover el commit ni los permisos | Revisión cruzada e integración del cambio |

## Reproducción local

Resultados ejecutados: **168 unitarias/API correctas, 27 PostgreSQL correctas**.
Una prueba de OCR nativo se omitió por faltar `pdftotext` y Tesseract español en
este equipo; no se acredita ese OCR con esta ejecución. La integración PostgreSQL
no omitió casos. OpenAPI coincide. Instalación, actualización con expedientes,
rechazo de reaplicación y recuperación en otra base pasaron. Las pruebas OIDC/PDF
de integración usan proveedor/bucket de prueba: no demuestran el servicio remoto.

Render `/qa/version` respondió 200 con backend `0d6f7e6` y frontend `372459a`.
Por tanto este candidato aún no está desplegado. Los XML y logs locales de la
sesión están en `../tmp/validacion-backend/`; no contienen datos de producción.

Solo sobre un clúster desechable con PGHOST=127.0.0.1; no utilizar Neon ni Railway.
El instalador crea `yakukhipu_final` y se detiene si ya existe.

```sh
psql -X -v ON_ERROR_STOP=1 -d postgres -f sql/yakukhipu_final.sql
psql -X -v ON_ERROR_STOP=1 -d yakukhipu_final -f tests/integration/base_aislada.sql
python -m pytest tests/unit tests/api -ra
VERIFY_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55439/yakukhipu_final python -m pytest tests/integration -ra
python -m scripts.probar_actualizacion_aislada
python -m scripts.exportar_openapi --check
```

Para exportar el diccionario usar la misma VERIFY_DATABASE_URL y ejecutar
`python -m scripts.exportar_diccionario`. `probar_actualizacion_aislada` crea bases
con nombres únicos desde el commit histórico fijo 0d6f7e6, aplica las migraciones
y compara todas las tablas y secuencias. También comprueba backfill, inconsistencias
previas, timeout de bloqueo y recuperación anterior; véase `auditoria_pruebas_migracion.md`.
Requiere que el clúster ya tenga los roles globales de la instalación inicial;
reutiliza esos roles sin recrearlos. No borra una base existente.

## Despliegue y reversión

La migración `20261220_permisos_expedientes.sql` se aplica como propietario tras
la de integridad del 16/12. No cambia filas ni elimina tablas. La restauración
manual mantiene la retirada de DELETE. Si una integración autorizada demuestra
necesitarlo, el propietario puede restituir exclusivamente el permiso con
`GRANT DELETE ON public.tramite, public.documento TO yakukhipu_final_api`, dejando
registro de la justificación; el portal actual no tiene caminos que lo requieran.

El código anterior es compatible con la extracción del caso de uso y la retirada
de DELETE. Para revertir la migración de integridad se restaura una copia al punto
previo y se concilian escrituras; no se eliminan columnas con datos a ciegas.

La tarea de ClickUp sirve como issue. No se crean issues duplicados. La entrega
de código se revisa por PR a QA; la aceptación del PR no acredita su despliegue.
El pase QA → master corresponde al procedimiento de revisión y aprobación existente.
