-- Índice aditivo e idempotente para localizar PDFs duplicados por huella SHA-256.
BEGIN;
CREATE INDEX IF NOT EXISTS procesamiento_pdf_sha256 ON public.procesamiento_pdf(sha256);
COMMIT;
