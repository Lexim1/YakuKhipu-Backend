-- Reglas transcritas del RGT, no fechas particulares de expedientes.
-- El catálogo es versionado; no reemplaza reglas ya editadas por el propietario.
BEGIN;
INSERT INTO regla_plazo(id,procedimiento,etapa,evento_inicial,dias,calendario,fuente,validada,motivo_pendiente,vigente_desde,vigente_hasta)
VALUES
('rgt-ufi-total','UFI',NULL,'ingreso',30,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 89.7',true,NULL,'2021-07-28',NULL),
('rgt-cpi-total','CPI',NULL,'ingreso',30,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 93.8',true,NULL,'2021-07-28',NULL),
('rgt-ufi-informacion','UFI','informacion','notificacion',10,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 89.6',true,NULL,'2021-07-28',NULL),
('rgt-cpi-informacion','CPI','informacion','notificacion',10,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 93.7',true,NULL,'2021-07-28',NULL),
('rgt-rp-inicio','RP','inicio','ingreso',30,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 45.1',true,NULL,'2021-07-28',NULL),
('rgt-rp-observaciones','RP','observaciones','ingreso',10,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 45.2',true,NULL,'2021-07-28',NULL),
('rgt-rp-subsanacion','RP','subsanacion','notificacion',10,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 45.2',true,NULL,'2021-07-28',NULL),
('rgt-rp-evaluacion','RP','evaluacion','resolucion_inicio',60,'habiles','https://www.gob.pe/institucion/sunass/normas-legales/2040084-028-2021-cd · 46.3',true,NULL,'2021-07-28',NULL),
('rgt-rp-evaluacion-consulta','RP','evaluacion','resolucion_inicio',120,'habiles','https://cdn.www.gob.pe/uploads/document/file/4388328/Compendio%20del%20Reglamento%20General%20de%20Tarifas%20de%20los%20Servicios%20de%20Saneamiento%20brindados%20por%20Empresas%20Prestadoras.pdf · 46.4 y 44.2',true,NULL,'2022-05-17',NULL),
('rgt-rp-difusion-2025','RP','difusion','publicacion_difusion',45,'habiles','https://busquedas.elperuano.pe/dispositivo/NL/2451940-1 · 47.5',true,NULL,'2025-10-27',NULL),
('rgt-rp-audiencia-2025','RP','audiencia','publicacion_difusion',30,'habiles','https://busquedas.elperuano.pe/dispositivo/NL/2451940-1 · 47.2',true,NULL,'2025-10-27',NULL),
('rgt-rp-comentarios-2025','RP','comentarios','audiencia',15,'habiles','https://busquedas.elperuano.pe/dispositivo/NL/2451940-1 · 47.4',true,NULL,'2025-10-27',NULL),
('rgt-rp-convocatoria-2025','RP','convocatoria','publicacion_convocatoria',10,'calendario','https://busquedas.elperuano.pe/dispositivo/NL/2451940-1 · 48.2',true,NULL,'2025-10-27',NULL),
('rgt-rp-aprobacion-2025','RP','aprobacion','termino_difusion',60,'habiles','https://busquedas.elperuano.pe/dispositivo/NL/2451940-1 · 49.3',true,NULL,'2025-10-27',NULL)
ON CONFLICT (id) DO NOTHING;
GRANT INSERT ON plazo TO yakukhipu_final_api;
GRANT INSERT ON suspension,prorroga TO yakukhipu_final_api;
GRANT INSERT,UPDATE ON calendario_dia TO yakukhipu_final_api;
DO $$ BEGIN
    IF EXISTS(SELECT FROM pg_roles WHERE rolname='yakukhipu_pdf_worker') THEN
        GRANT SELECT ON regla_plazo TO yakukhipu_pdf_worker;
    END IF;
END $$;
COMMIT;
