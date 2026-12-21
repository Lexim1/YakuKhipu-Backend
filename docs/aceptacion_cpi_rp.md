# Aceptación de CPI y RP

El alcance es el backend de la rama QA, FastAPI y PostgreSQL. Un registro de actuación deja constancia de un documento presentado. La autorización de un operador del portal para registrar la actuación no sustituye la firma del órgano competente.

## Matriz de aceptación técnica

| Requisito | Datos y tabla | Consulta o resultado observable | Caso reproducible |
|---|---|---|---|
| CPI desde la solicitud hasta la resolución | Recepción, asignación, ocho pasos, oficio, respuesta, informe y resolución; `tramite`, `actuacion`, `documento` | Ficha interna, historial y ficha EPS; siete avances y una resolución con documento | `test_recorrido_documentado[CPI]` |
| RP desde el inicio hasta la resolución tarifaria | Evaluación, difusión, audiencia, comentarios, informe final, firma y resolución | La audiencia y los comentarios conservan el estado de consulta. El analista registra evaluación e informe; coordinación o jefatura registra la firma documentada | `test_recorrido_documentado[RP]` |
| Ámbito y concurrencia | Dos EPS distintas, analista asignado, coordinación y jefatura; versión e idempotencia en el historial | EPS ajena recibe 404. Dos peticiones con igual versión producen 200 y 409. Repetir la aceptada con su clave conserva un único avance | Ambos recorridos |
| Evidencia del mismo trámite | `propuesta_agente`, `plazo`, `suspension`, `prorroga`, `documento` | Una FK compuesta rechaza el cruce incluso con identificadores existentes. En suspensión y prórroga el trámite es el discriminador común derivado del plazo | `test_documentos_y_plazos_del_mismo_expediente` |
| Vencimiento sustentado | Regla versionada por vigencia, plazo individual, documento, calendario y excepciones | `GET /api/tramites/{id}` devuelve `plazo_detalle` con fecha, días y fuente. Si la evidencia resulta insuficiente, la fecha queda nula | `test_api_vencimiento_con_evidencia_y_calendario` para CPI y RP |
| Correspondencia de tipos | Columnas mapeadas, tipos, longitudes y nulabilidad | Introspección del esquema instalado frente a SQLAlchemy | `test_tipos_y_nulabilidad_orm_postgresql` |
| Recuperación | Expedientes aceptados, actuaciones, documentos, fragmentos y asignaciones | Restauración en otra base y comparación de cantidades y huellas por tabla | `tests/integration/estado_restaurado.sql`, flujo `Validar backend sin producción` |

Los casos usan sesiones persistidas, PostgreSQL y el rol técnico del portal. Los operadores y textos son datos de aceptación. Los casos de CPI/RP ejercitan el canal de recepción de texto. La prueba existente de OIDC/PDF utiliza un proveedor y almacenamiento de prueba. La ejecución del frontend en Render, el acceso al Keycloak desplegado, la descarga del objeto desde el bucket remoto y la conformidad funcional del área usuaria requieren evidencia propia.

## Matriz de plazos y evidencia para SUNASS

El expediente del Desafío 3, páginas 3–4 y anexos D y E, describe el proceso y sus metas. El texto aplicable depende del artículo, sus modificatorias y la fecha del hecho. La RCD 124-2025 modifica, entre otros, los artículos 45, 47, 48 y 49. Por eso las cifras de los diagramas por sí solas no bastan para configurar el reloj. [RGT compilado por SUNASS](https://cdn.www.gob.pe/uploads/document/file/4388328/Compendio%20del%20Reglamento%20General%20de%20Tarifas%20de%20los%20Servicios%20de%20Saneamiento%20brindados%20por%20Empresas%20Prestadoras.pdf) · [RCD 124-2025-SUNASS-CD](https://www.gob.pe/institucion/sunass/normas-legales/7325221-124-2025-sunass-cd)

| Caso | Fuente que debe versionarse | Hecho y constancia para el cómputo | Decisión antes de habilitar |
|---|---|---|---|
| CPI, procedimiento | Art. 93.8; el compendio recoge 30 días hábiles y remisiones | Cargo de presentación aplicable, expediente y fecha de ingreso | Verificar versión, alcance de las remisiones, calendario y excepciones |
| CPI, información adicional | Art. 93.7 y oficio individual | Cargo de notificación, días otorgados y constancia de la prórroga, cuando corresponda | Verificar oportunidad y número de prórrogas antes de validar cada registro |
| RP, inicio | Art. 45 y modificatorias | Presentación de la solicitud o resolución de inicio de oficio, según supuesto | Identificar el supuesto; acreditar observación, notificación y subsanación cuando existan |
| RP, evaluación | Art. 46 y remisión al art. 44 | Resolución de inicio y resolución que dispone la difusión | Determinar si aplica la variante por consulta pública; el compendio contempla duraciones diferentes |
| RP, difusión y audiencia | Arts. 47–48 y modificatorias | Publicación de la resolución, convocatoria, acta de audiencia, notificación y plazo de comentarios según el destinatario | Confirmar unidad de días, fecha de cada hecho y si hubo reinicio de etapa |
| RP, aprobación | Art. 49 y modificatorias | Término del periodo de comentarios aplicable y resolución tarifaria final | Verificar vigencia y efectos del último día |

La fecha sugerida por la interfaz corresponde al día de operación. La fecha documental identifica la emisión, la de ingreso identifica la recepción y el cargo acredita la notificación. Una puede coincidir con otra cuando existe el sustento. En el motor, la fecha de inicio es el día del hecho; el primer día computable se busca a partir del siguiente. Solo las reglas de días hábiles con calendario validado están implementadas. Una regla de días calendario requiere otro criterio de cálculo.

**Ejemplo técnico ejecutable.** La regla del caso prevé tres días hábiles desde una notificación del 5 de enero de 2026. El calendario de prueba considera laborables el 6–9 y el 12. Una suspensión cubre el 7 y la prórroga notificada el 8 agrega un día. Se consumen el 6, 8, 9 y 12, con límite el 12. El mismo caso se ejecuta para CPI y RP. Si se retira un día validado, se vence la vigencia de la regla o falta la notificación, la API devuelve fecha nula. Las reglas de este ejemplo existen únicamente durante la prueba. Para la aceptación institucional falta un expediente autorizado por procedimiento y el resultado esperado del área usuaria.

## Contrato de datos y conservación

| Dato | Fuente de verdad y uso | Conservación y reconstrucción |
|---|---|---|
| PDF original | Objeto referenciado por `procesamiento_pdf.clave`, tamaño y SHA-256; el texto OCR puede contener errores | Conservar objeto, referencia y huella juntos. Recuperar desde respaldo del bucket y comprobar la huella. Una copia de PostgreSQL por sí sola recupera solo la referencia |
| Registro importado | `fuente`, `lote_importacion`, `registro_fuente` y `registro_revision` identifican origen, versión y contenido | Conservar manifiesto, huella y versiones; cotejar con la entrega de origen antes de reprocesar |
| Recepción | `documento_recibido.datos` conserva los metadatos de entrada. `eps_id` es una columna calculada con FK. `incorporado_a` liga la recepción al expediente de esa EPS | Una sola escritura para el identificador de EPS. Conservar referencia y fecha documental tal como se recibieron. El ingreso operativo queda en `tramite.fecha_inicio` |
| Extracción y citas | `procesamiento_pdf.paginas` contiene el resultado de lectura por página. La incorporación materializa `fragmento` con documento, trámite y página positiva | El expediente cita el fragmento incorporado. Conservar la extracción que lo originó. Repetir OCR con otra versión puede cambiar el texto; requiere cotejo antes de reemplazar evidencia citada |
| Estado y actuaciones | `tramite.estado/paso_actual/version`, asignación e historial documentado | Restaurar en una instantánea consistente; la actualización de versión y la actuación se confirman en una transacción |
| Vistas SUNASS, EPS y agente | `presentacion` y `ficha_agente` contienen bloques importados; `ficha_eps` también conserva el requerimiento y la respuesta informada. La lectura combina esos datos con el expediente | Conservar los JSON con la base. El repositorio carece de reconstrucción íntegra de sus campos históricos a partir de los eventos. No tratarlos como caché descartable |
| Publicación y respuestas del asistente | La publicación es una proyección revisada y habilitada expresamente. La respuesta en caché depende de ámbito y fuentes | Restaurar la decisión de publicación. La caché puede regenerarse desde fuentes autorizadas; una respuesta regenerada puede diferir |

La vigencia de conservación, el responsable del archivo y el procedimiento autorizado de eliminación dependen de la política documental de la entidad. Esta migración conserva las filas.

## Datos financieros y normalización

Los importes de programa, ejecución y fondo usan `NUMERIC` sin precisión/escala fija en el DDL. Los porcentajes declarados, por ejemplo `avance_fisico_acumulado_pct` y `margen_operativo_pct`, también usan `NUMERIC`. Las columnas `anio`, `anio_trimestre`, `anio_mes` y `fecha_reporte` determinan distintos cortes. Un acumulado y un movimiento del periodo se agregan con criterios diferentes. Un valor ausente conserva `NULL`. El cero requiere una observación explícita.

| Campos | Definición que debe confirmar el dueño de la fuente para habilitar validación financiera |
|---|---|
| `monto_programado_original/vigente`, `monto_solicitado/aprobado` | Moneda, escala de la fuente, redondeo y tratamiento de modificaciones |
| `ejecucion_financiera_trimestre/acumulada`, `saldo_inicial/final`, depósitos, intereses y usos | Moneda, periodicidad, unidad de presentación y signo permitido en ajustes |
| Avances, márgenes, cumplimiento y otros indicadores porcentuales | Base, numerador, denominador, representación 0–1 o 0–100 y rangos posibles; el límite de un avance no es necesariamente el de un margen |
| `depreciacion_amortizacion`, `impuesto_renta` | El DDL conserva texto. Antes de convertir, acordar signo, moneda, formato y significado de blancos, guiones o notas con una muestra autorizada |

Las claves compuestas de expediente/documento, EPS/proyecto y asignación activa hacen cumplir dependencias concretas. Para demostrar 3FN o BCNF en todas las entidades faltan claves candidatas de negocio y dependencias funcionales aprobadas, especialmente por corte y proyecto en las tablas financieras. Una PK sustituta y la verificación del ORM no resuelven esa pregunta.

## Instalación, validación y vuelta atrás

En un clúster local **nuevo**, ejecutar el instalador desde la base de mantenimiento, luego cargar la preparación de integración. El workflow crea un servicio PostgreSQL por ejecución. Los identificadores y credenciales de prueba solo sirven en ese servicio.

```sh
psql -X -v ON_ERROR_STOP=1 -d postgres -f sql/yakukhipu_final.sql
psql -X -v ON_ERROR_STOP=1 -d yakukhipu_final -f tests/integration/base_aislada.sql
VERIFY_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/yakukhipu_final python -m pytest tests/integration -ra
python -m pytest tests/unit tests/api -ra
python -m scripts.exportar_openapi --check
```

En QA existente se aplica exclusivamente `sql/migraciones/20261216_integridad_expediente.sql` como propietario, antes del backend que utiliza las columnas nuevas. Comprobar identidad de la base, punto de recuperación, cruces preexistentes y disponibilidad para bloqueo breve. Ante una incoherencia o un bloqueo mayor al tiempo de espera, la transacción completa se revierte. Después del commit se puede volver al backend anterior conservando las columnas aditivas y las FK. Si se necesita restablecer el esquema anterior, restaurar en una copia al punto previo y conciliar las escrituras posteriores antes de un cambio de conexión. Los casos de aceptación con escrituras se ejecutan solo en el servicio efímero.
