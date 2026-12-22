-- Conserva INSERT/UPDATE e historial. El portal no elimina expedientes ni documentos.
-- Aplicar como propietario después de 20261216_integridad_expediente.sql.
BEGIN;
REVOKE DELETE ON public.tramite, public.documento FROM yakukhipu_final_api;
COMMIT;
