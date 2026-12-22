# YK-B01 · Importes DS06

El diccionario original D3 define depreciación y amortización e impuesto a la renta
en soles. El CSV de estados financieros serializa importes enteros como decimales
con cero fraccionario. El generador infería las dos columnas como TEXT porque
sus nombres no coincidían con los prefijos numéricos.

`NUMERIC` sin escala fija conserva el valor decimal exacto. El importador conserva
la ausencia como NULL, el cero como valor y rechaza entradas que no son números
finitos. El dato textual y su huella siguen en el registro de fuente y su historial.
El contrato no atribuye valores oficiales al conjunto de referencia del Desafío 3.

`20261223_importes_ds06.sql` migra juntas las dos columnas. Si encuentra un valor
en texto incompatible, la operación termina con SQLSTATE 22018 y revierte sin
reemplazar el valor ni registrar datos privados en el error. El instalador y
el exportador QA aplican el mismo esquema. La migración es reaplicable cuando
ambas columnas ya son numéricas. En el origen histórico, la auditoría compara
solo estas dos columnas según su valor numérico y exige igualdad de las restantes
columnas, de las tablas de procedencia y de las secuencias.

Para probar el cambio, usar una base desechable: instalar `sql/yakukhipu_final.sql`
y ejecutar `python -m scripts.probar_actualizacion_aislada`. El caso de error
comprueba que un importe textual inválido no deja cambios de esquema ni de datos.
Si se debe volver a la estructura anterior después de aplicar la migración a una
base existente, restaurar la copia previa en otra base y conciliar las escrituras.
