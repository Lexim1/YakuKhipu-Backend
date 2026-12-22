# Plazos implementados desde el expediente y el RGT

Fuentes: Expediente General del Desafío 3 v1.0 noviembre de 2026 (páginas 3–4 y
flujogramas 9–11), RGT aprobado por RCD 028-2021, compendio publicado por SUNASS
y RCD 124-2025 publicada el 26/10/2025. Las reglas generales de 2025 se registran
desde el 27/10/2025. No se reescriben fechas ni reglas de expedientes antiguos.

## Catálogo programado

| Procedimiento / hito | Días | Hecho inicial / fuente |
|---|---:|---|
| CPI total | 30 hábiles | Ingreso, RGT 93.8 |
| UFI total | 30 hábiles | Ingreso, RGT 89.7 |
| CPI / UFI información adicional | Hasta 10 hábiles | Notificación y días concretos del oficio, 93.7 / 89.6 |
| RP inicio | 30 hábiles | Presentación de solicitud, 45.1 |
| RP observaciones | Dentro de los primeros 10 hábiles | Presentación, 45.2 |
| RP subsanación | Hasta 10 hábiles | Notificación y días concedidos, 45.2 |
| RP evaluación ordinaria | 60 hábiles | Resolución de inicio, 46.3 |
| RP evaluación con consulta del art. 44.2 | 120 hábiles | Resolución de inicio y sustento de variante, 46.4 |
| RP difusión | 45 hábiles | Publicación de resolución de difusión, 47.5 modificado en 2025 |
| RP audiencia | Hasta 30 hábiles | Inicio de difusión, 47.2 modificado en 2025 |
| RP comentarios | 15 hábiles | Audiencia, 47.4 modificado en 2025 |
| RP antelación de convocatoria | Mínimo 10 calendario | Publicación del aviso, 48.2 modificado en 2025 |
| RP aprobación | 60 hábiles | Término de difusión acreditado, 49.3 modificado en 2025 |

El catálogo tiene 14 reglas normativas. Las 17 metas internas de los flujogramas
se identifican como gestión: CPI/UFI derivación 1, subsanación 2, información 10,
evaluación 24 y firma/decisión 5; RP derivación 1, revisión inicial 7, decisión
de inicio 17, evaluación 50, decisión de difusión 10, informe final 50 y decisión
final 10. No se suman las metas internas para sustituir plazos legales.

## Funcionamiento en el backend y portal

- El ingreso nuevo de CPI/UFI/RP crea en la misma transacción el plazo total o de
  inicio con su solicitud, fecha de ingreso y regla vigente. No altera expedientes
  existentes ni calcula efectos de silencio administrativo.
- Jefatura registra otros hechos mediante `POST /api/tramites/{id}/plazos`:
  regla_id, documento_id, fecha_evento, version y, cuando corresponda, días del
  oficio o sustento de la variante de 120 días. Un documento ajeno se rechaza.
- La aprobación RP exige primero el plazo de difusión acreditado y que el hecho
  inicial coincida con su término; no se usa simplemente la fecha de comentarios.
- `PUT /api/seguimiento/calendario` acredita hasta 366 fechas con su fuente.
  Es exclusivo de configuracion.gestionar; el lote conserva quién y qué registró.
  El calendario se escribe por lote y el reloj limita su horizonte a diez años.
  No se declara laborable un fin de semana por esta operación.
- `POST /api/tramites/{id}/plazos/{plazo_id}/excepciones` registra suspensión o
  prórroga con documento y versión. La prórroga de información CPI/UFI se admite
  una sola vez, con solicitud oportuna y notificación acreditada.
- La ficha interna recibe el cómputo y la vista EPS muestra el vencimiento del
  oficio notificado, incluyendo su prórroga. Las metas de gestión solo se muestran
  en la consulta institucional de plazos.

Sin un hecho inicial, documento o calendario de días hábiles, se conserva fecha
nula y se identifica el dato faltante. Eso no significa que falte una matriz nueva
de reglas SUNASS: la regla ya está implementada y citada. No se usa la fecha de
hoy ni la fecha de emisión como sustituto de una notificación o publicación.

## Alcance y aceptación

Se implementan las etapas ordinarias descritas. Los reinicios, disposiciones
transitorias, ampliaciones extraordinarias de presentación y normas individuales
de una EPS no se activan por una predicción ni por el solo tipo RP. Deben quedar
identificados en el acto de cada expediente; no son una ampliación automática
de todos los plazos del portal. Tampoco se infiere la moneda/escala de un campo
financiero ni un periodo de destrucción documental a partir de los diagramas.
La conservación mantiene originales y procedencia; el RGT 87 exige archivos
mensualizados del fondo, pero no fija allí una cantidad de años para borrarlos.

La revisión institucional puede ratificar la implementación; no es una condición
inventada para programar las cifras documentadas. La integración a QA y el
despliegue del commit siguen el flujo del equipo. Se preservan los cambios del
PR 52 en esta rama para evitar discordancias; puede integrarse el PR 52 primero.

## Instalación y reversión

En base existente se aplica únicamente `20261222_reglas_rgt.sql` tras las
migraciones anteriores y con respaldo. Es aditiva e idempotente: inserta IDs
versionados sin sobrescribir reglas editadas. La instalación nueva y el exportador
QA incluyen el mismo catálogo. La auditoría de actualización distingue esas 14
altas previstas de las filas anteriores que deben conservarse íntegramente.

El backend previo admite las filas nuevas; se puede volver a su imagen dejando
catálogo y fuentes. No borrar reglas con plazos referenciados. La retirada de
los grants nuevos requiere primero comprobar compatibilidad con el backend que
quede ejecutándose. No se migran ni recalifican datos de producción automáticamente.
