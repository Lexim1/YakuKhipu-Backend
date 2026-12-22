# Contratos de datos y operación

## Núcleo y normalización

```mermaid
erDiagram
    EPS ||--o{ TRAMITE : posee
    EPS o|--o{ USUARIO : pertenece
    TRAMITE ||--o{ DOCUMENTO : contiene
    DOCUMENTO ||--o{ FRAGMENTO : pagina
    TRAMITE ||--o{ ACTUACION : historial
    DOCUMENTO o|--o{ ACTUACION : sustenta
    TRAMITE ||--o{ ASIGNACION : historial
    USUARIO ||--o{ ASIGNACION : analista
```

El diccionario generado en `diccionario_nucleo.md` enumera tipos, claves, defaults,
identidades, índices y checks. El instalador es la fuente del esquema; SQLAlchemy
solo mapea las columnas utilizadas y no ejecuta DDL. Las identidades de actuación
y asignación son distintas (BY DEFAULT y ALWAYS). Los demás ID del núcleo son
canónicos generados por procedencia/aplicación, no secuencias numéricas.

Dependencias: trámite determina EPS; documento determina trámite; fragmento
determina documento/página; actuación determina su fotografía de origen/destino;
asignación determina usuario, trámite e intervalo. La FK compuesta protege la
redundancia de trámite en fragmento y actuación. La única asignación activa se
impone con índice parcial, sin reemplazar las anteriores.

No se acredita 3FN/BCNF completa: deben acordarse claves candidatas de negocio,
dependencias por corte financiero y semántica de JSON. Los originales importados,
las fotografías históricas y las proyecciones tienen objetivos distintos.

## Fuentes y conservación

| Datos | Autoridad operativa | Reconstrucción y conservación |
|---|---|---|
| PDF | Objeto privado, clave y huella de procesamiento_pdf | Respaldar bucket y BD; cotejar huella tras restaurar |
| Importación | fuente, lote_importacion, registro_fuente y registro_revision | Conservar contenido, huella y versión; no reemplazar el original |
| Recepción | documento_recibido.datos; eps_id generado con FK | JSON de entrada conservado; ingreso en tramite.fecha_inicio |
| Extracción | procesamiento_pdf.paginas | Conservar versión OCR; reprocesar no garantiza texto idéntico |
| Cita | documento y fragmento con página positiva | Conservar texto incorporado y vínculo al original |
| Estado | tramite y actuacion en la misma transacción | Restaurar instantánea consistente |
| Fichas JSON | Campos históricos e importados más presentación | No son caché descartable: falta reconstrucción íntegra |
| Caché | respuesta_cache por ámbito/fuente | Regenerable; su respuesta puede variar |

Política técnica aplicada: ningún cambio de esta entrega elimina originales ni
filas. La duración legal de conservación, custodia y eliminación requiere acuerdo
del archivo institucional de SUNASS. No se inventa un periodo de retención.

## Tipos financieros

Se conservan NUMERIC y NULL; no se reemplaza ausencia por cero. La moneda, escala,
unidad, signo y redondeo deben provenir de la fuente autorizada. Porcentajes
requieren distinguir 0–1 de 0–100 y definir denominador. Depreciación/amortización
e impuesto a la renta permanecen TEXT hasta acordar significado y formatos con
una muestra autorizada. Convertirlos sin ese contrato puede destruir información.

## Fechas y procedimientos

`date` representa el hecho documental; `timestamptz` registra la operación.
Emisión, ingreso y notificación son hechos distintos. Las reglas del reloj requieren
fuente, vigencia, calendario validado y evidencia. Sin eso la API devuelve fecha
nula y pendiente de validación. La matriz técnica de `aceptacion_cpi_rp.md` debe
ser ratificada por SUNASS, incluyendo inicio de oficio, inadmisibilidad,
rectificación y reapertura. Registrar un acto externo no sustituye su firma.

## Recomendación de carga

Se cuentan expedientes abiertos distintos con asignación activa y fuente presente,
para CPI/UFI/RP; solo analistas activos. Empate: última asignación más antigua,
nombre e ID. Todos los empatados en carga mínima quedan señalados. La sugerencia
es informativa y el actual no se recomienda como cambio a sí mismo. La confirmación
comprueba permiso, usuario activo, versión y bloqueo del trámite, y conserva historial.
Dos asignaciones concurrentes del mismo expediente deben producir un éxito y
un conflicto. No existe capacidad, especialidad ni disponibilidad acreditada:
esos criterios requieren acuerdo operativo antes de añadir ponderaciones.

## Separación gradual del código

Los routers conservan HTTP/DTO, repositories el ámbito y SQL, tramites.registrar
el límite transaccional y respuestas.verificar_evidencia la validación de evidencia.
La ficha permanece en sus funciones actuales para preservar contrato. Extender
la separación exige regresión previa; no se reescribe el backend completo.
