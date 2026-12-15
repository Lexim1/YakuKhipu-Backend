-- Ejecutar en la base operativa correcta. No muestra personas, secretos ni contenido documental.
-- Compatible con DataGrip; no contiene órdenes propias de psql.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';
SET LOCAL lock_timeout = '2s';
SELECT current_database() AS base,
       current_setting('server_version') AS version,
       pg_size_pretty(pg_database_size(current_database())) AS tamano,
       pg_is_in_recovery() AS replica;
SELECT procedimiento, estado, simulado, count(*) AS cantidad
FROM tramite GROUP BY procedimiento, estado, simulado ORDER BY 1, 2, 3;
SELECT 'documentos' AS entidad, count(*) AS cantidad FROM documento
UNION ALL SELECT 'fragmentos', count(*) FROM fragmento
UNION ALL SELECT 'actuaciones', count(*) FROM actuacion
UNION ALL SELECT 'usuarios_activos', count(*) FROM usuario WHERE activo
UNION ALL SELECT 'asignaciones_activas', count(*) FROM asignacion_tramite WHERE fin IS NULL;
SELECT estado, count(*) AS cantidad FROM procesamiento_pdf GROUP BY estado;
SELECT estado, count(*) AS cantidad FROM propuesta_agente GROUP BY estado;
SELECT count(*) AS documentos_sin_fragmentos FROM documento d
WHERE NOT EXISTS (SELECT 1 FROM fragmento f WHERE f.documento_id = d.id);
SELECT count(*) AS paginas_sin_texto FROM fragmento WHERE length(trim(texto)) = 0;
SELECT count(*) AS indices_invalidos FROM pg_index i
JOIN pg_class t ON t.oid = i.indrelid JOIN pg_namespace n ON n.oid = t.relnamespace
WHERE n.nspname IN ('public', 'seguridad') AND NOT i.indisvalid;
SELECT count(*) AS restricciones_no_validadas FROM pg_constraint c
JOIN pg_namespace n ON n.oid = c.connamespace
WHERE n.nspname IN ('public', 'seguridad') AND NOT c.convalidated;
COMMIT;
