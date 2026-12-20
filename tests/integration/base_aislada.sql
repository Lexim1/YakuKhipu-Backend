-- Solo para el instalador completo en un clúster local desechable.
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'yakukhipu_final' OR EXISTS (SELECT 1 FROM usuario) THEN
        RAISE EXCEPTION 'La base de integración debe ser una instalación nueva sin cuentas';
    END IF;
END $$;
INSERT INTO usuario (id,nombre_visible,perfil,rol_id) VALUES
    ('integracion-coordinacion','Coordinación de integración','sunass','coordinacion_dre'),
    ('integracion-jefatura','Jefatura de integración','sunass','jefatura_dre');

-- El instalador base acaba en T2. Agregar un reporte controlado de cada
-- periodo siguiente, sin depender de hojas de cálculo externas al repositorio.
INSERT INTO fuente (id,source_type,source_file,source_hash)
VALUES ('integracion-d3','sintetico','control-2026T3',repeat('a',64));
INSERT INTO lote_importacion (id,manifiesto) VALUES ('integracion-d3','{}');
INSERT INTO registro_fuente (canonical_id,fuente_id,source_record_id,source_hash,lote_id,datos)
SELECT id,'integracion-d3',id,repeat('a',64),'integracion-d3','{}'
FROM (VALUES ('integracion-ejecucion'),('integracion-fondo')) v(id);
WITH proyecto AS (
    SELECT p.eps_id,p.cod_proyecto FROM proyecto_inversion p
    JOIN tramite t ON t.eps_id=p.eps_id WHERE t.procedimiento IN ('CPI','RP','UFI')
    ORDER BY p.eps_id,p.cod_proyecto LIMIT 1
)
INSERT INTO ejecucion_inversion (canonical_id,eps_id,cod_proyecto,anio_trimestre,fecha_reporte,ejecucion_financiera_trimestre)
SELECT 'integracion-ejecucion',eps_id,cod_proyecto,'2026-T3','2026-09-30',10.50 FROM proyecto;
INSERT INTO fondo_inversion (canonical_id,eps_id,anio_mes,fecha_reporte,deposito_programado)
SELECT 'integracion-fondo',eps_id,'2026-10','2026-10-31',12.50
FROM ejecucion_inversion WHERE canonical_id='integracion-ejecucion';
COMMIT;
