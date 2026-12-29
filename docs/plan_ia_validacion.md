# IA y criterios de validación del agente (complemento de E09)

Estado por defecto en código: **capa operativa y búsqueda documental del agente activas sin IA** (`GET /api/asignaciones/carga`, `GET /api/agente/buscar`, OCR y reglas de plazos); **capa generativa desactivada por defecto** (`CHAT_ENABLED=false`, `LLM_ENABLED=false`) hasta su validación en QA conforme a `PDT-YK-005` v0.3 (`T08`–`T09`). No se ha entrenado ni certificado un modelo propio.
El portal de trazabilidad, las recomendaciones deterministas de carga y la extracción OCR funcionan sin depender del proveedor de IA.
La habilitación controlada en QA y, tras aceptación, en producción requiere `LLM_ENABLED=true`, `CHAT_ENABLED=true` y proveedor configurado; el acceso conversacional es solo para personal SUNASS autorizado con `agente.consultar` (véase el detalle completo de reglas, límites y permisos en `docs/configuracion_agente_e09.md`).
La ciudadanía nunca tiene acceso al chat; cualquier restricción por perfil en API/UI se verifica antes de habilitar `CHAT_ENABLED=true`.

## Qué significa preparar la IA

No se entrenará un modelo desde cero. Se evaluará primero un modelo existente con instrucciones y recuperación de fuentes autorizadas.
Un corpus documental sirve para consultar evidencia; un dataset de entrenamiento contiene ejemplos de entradas y salidas correctas.
Agregar documentos al bucket o corregir una respuesta no modifica automáticamente los parámetros del modelo.
El entrenamiento se realizará fuera de producción y solo si mejora una tarea definida frente a la solución sin ajuste fino.
No se presupone un proveedor de entrenamiento: comprobar compatibilidad, disponibilidad, costo y tratamiento de datos antes de elegirlo.

## Tres conjuntos diferentes

| Conjunto | Contenido | Responsable de validar |
| --- | --- | --- |
| OCR | PDF/imagen y transcripción o campos correctos por página | Especialista documental |
| Consulta de fuentes | Documentos vigentes, procedencia y acceso autorizado | Área responsable |
| Evaluación/ajuste de IA | Pregunta/tarea, contexto, respuesta esperada y citas | Especialista SUNASS |

No confundir acierto del OCR, relevancia de búsqueda y corrección de la respuesta.
No usar documentos del mismo expediente en entrenamiento y en la prueba reservada.

## Registro mínimo de un ejemplo revisado

```json
{
  "id": "ejemplo-ficticio-001",
  "procedimiento": "UFI",
  "tarea": "extraer_fecha_documento",
  "caso_grupo": "caso-ficticio-a",
  "documento_id": "fuente-ficticia-001",
  "pagina": 1,
  "pregunta": "¿Cuál es la fecha de emisión?",
  "contexto": "Texto autorizado del documento de ejemplo",
  "respuesta_esperada": {"fecha_documento": "2024-06-10"},
  "requiere_revision": false,
  "estado_revision": "pendiente",
  "version": 1
}
```

El ejemplo ilustra el formato; no constituye un dato de entrenamiento aprobado.
Los campos de fecha, respuesta y revisión se completan a partir de la fuente.
Guardar los documentos y ejemplos privados fuera del repositorio público. Versionar formato, reglas y resultados agregados.

## Secuencia de trabajo

1. Acordar tareas: extracción, clasificación, preguntas documentales o propuestas.
2. Reunir una muestra autorizada y representativa, incluyendo ausencia de datos, contradicciones, tablas y escaneos difíciles.
3. Preparar inicialmente unas 50–100 tareas revisadas como piloto; no es un requisito universal ni garantía de calidad.
4. Reservar expedientes completos para evaluación; separar ajuste, validación y prueba final.
5. Medir el sistema actual con un modelo fijo y registrar versiones de instrucciones, OCR y recuperación.
6. Corregir primero problemas de texto y recuperación. No intentar compensarlos solo con entrenamiento.
7. Comparar instrucciones mejoradas y recuperación de fuentes contra la línea base.
8. Si quedan errores de comportamiento repetidos, evaluar un ajuste fino con un proveedor compatible y volver a medir en casos reservados.
9. Aprobar con SUNASS umbrales por tarea y reglas de revisión humana.
10. Habilitar primero en QA; producción solo después de la aceptación documentada.

## Métricas

- OCR: errores de caracteres/palabras y exactitud de montos, fechas y referencias.
- Recuperación: si la página correcta aparece entre las fuentes recuperadas.
- Respuesta: corrección, sustento real de cada afirmación y detección de información ausente.
- Acceso: cero exposición de expedientes o documentos fuera del ámbito autorizado.
- Operación: tiempo de respuesta y costo por tarea, sin prometer cuotas gratuitas permanentes.

La confianza del motor OCR no equivale a precisión medida. Las citas y las cifras presentes tampoco certifican la interpretación completa.
Las fechas y los plazos se validan mediante reglas del portal y evidencia; no se delega su cómputo al chatbot.

Referencias metodológicas: https://developers.openai.com/api/docs/guides/model-optimization y https://developers.openai.com/api/docs/guides/fine-tuning-best-practices.
Estas referencias no constituyen selección de proveedor ni garantía de disponibilidad de entrenamiento.
