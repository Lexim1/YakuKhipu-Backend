-- Salida determinista para comparar el original con una restauración local.
-- Un conjunto vacío o sin cierre de CPI/RP no acredita recuperación.
DO $$
BEGIN
    IF (SELECT count(DISTINCT t.procedimiento) FROM tramite t JOIN actuacion a ON a.tramite_id=t.id
        WHERE t.id LIKE '%-MP-%' AND t.procedimiento IN ('CPI','UFI','RP') AND a.tipo='resolver') <> 3 THEN
        RAISE EXCEPTION 'Falta al menos uno de los recorridos de aceptación resueltos';
    END IF;
END $$;
WITH casos AS (
    SELECT * FROM tramite WHERE id LIKE '%-MP-%' AND procedimiento IN ('CPI','UFI','RP')
), contenido AS (
    SELECT 'tramite' AS tabla, t.id AS clave, to_jsonb(t) AS fila FROM casos t
    UNION ALL SELECT 'documento', d.id, to_jsonb(d) FROM documento d JOIN casos t ON t.id=d.tramite_id
    UNION ALL SELECT 'fragmento', f.id, to_jsonb(f) FROM fragmento f JOIN casos t ON t.id=f.tramite_id
    UNION ALL SELECT 'actuacion', a.id::text, to_jsonb(a) FROM actuacion a JOIN casos t ON t.id=a.tramite_id
    UNION ALL SELECT 'asignacion', a.id::text, to_jsonb(a) FROM asignacion_tramite a JOIN casos t ON t.id=a.tramite_id
)
SELECT tabla,count(*),encode(sha256(convert_to(jsonb_agg(fila ORDER BY clave)::text,'UTF8')),'hex')
FROM contenido GROUP BY tabla ORDER BY tabla;
