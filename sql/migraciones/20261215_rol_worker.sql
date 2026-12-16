-- Aplicar como dueño de yakukhipu_final. Conceder el rol a un LOGIN dedicado.
BEGIN;
CREATE ROLE yakukhipu_pdf_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CONNECT ON DATABASE yakukhipu_final TO yakukhipu_pdf_worker;
GRANT USAGE ON SCHEMA public TO yakukhipu_pdf_worker;
GRANT SELECT ON tramite, registro_fuente, eps, actuacion, procedimiento_fuente,
    plazo, suspension, prorroga, calendario_dia, documento, fragmento, publicacion
    TO yakukhipu_pdf_worker;
GRANT SELECT ON procesamiento_pdf, propuesta_agente TO yakukhipu_pdf_worker;
GRANT UPDATE (estado, error, tomado, intentos, paginas) ON procesamiento_pdf TO yakukhipu_pdf_worker;
GRANT UPDATE (estado, error, tomada, intentos, actualizada, propuesta, fuentes, advertencias, modelo)
    ON propuesta_agente TO yakukhipu_pdf_worker;
COMMIT;
