-- Endurece permisos CRUD en PostgreSQL (sin DELETE físico en tablas de negocio/evidencia)
-- y añade columnas auditables para descarte/anulación lógica de recepción, documentos y expedientes.
-- Migración aditiva e idempotente.
BEGIN;
REVOKE DELETE ON
 public.fragmento, public.documento_recibido, public.fuente, public.lote_importacion,
 public.registro_fuente, public.publicacion, public.alerta, public.encargo,
 public.conversacion, public.mensaje
 FROM yakukhipu_final_api;
REVOKE UPDATE ON public.fuente, public.lote_importacion FROM yakukhipu_final_api;

ALTER TABLE public.documento_recibido
 ADD COLUMN IF NOT EXISTS estado text NOT NULL DEFAULT 'pendiente',
 ADD COLUMN IF NOT EXISTS descartado_por varchar(80) REFERENCES public.usuario(id),
 ADD COLUMN IF NOT EXISTS descartado_en timestamptz,
 ADD COLUMN IF NOT EXISTS motivo_descarte text;

DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'documento_recibido_estado_chk') THEN
  ALTER TABLE public.documento_recibido
   ADD CONSTRAINT documento_recibido_estado_chk CHECK (estado IN ('pendiente', 'descartado'));
 END IF;
END $$;

ALTER TABLE public.documento
 ADD COLUMN IF NOT EXISTS reemplazado_por varchar(120) REFERENCES public.documento(id),
 ADD COLUMN IF NOT EXISTS motivo_anulacion text,
 ADD COLUMN IF NOT EXISTS anulado_por varchar(80) REFERENCES public.usuario(id),
 ADD COLUMN IF NOT EXISTS anulado_en timestamptz;

DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'documento_reemplazo_distinto_chk') THEN
  ALTER TABLE public.documento
   ADD CONSTRAINT documento_reemplazo_distinto_chk CHECK (reemplazado_por IS NULL OR reemplazado_por <> id);
 END IF;
END $$;

ALTER TABLE public.tramite
 ADD COLUMN IF NOT EXISTS anulado_por_error boolean NOT NULL DEFAULT false,
 ADD COLUMN IF NOT EXISTS anulado_por varchar(80) REFERENCES public.usuario(id),
 ADD COLUMN IF NOT EXISTS anulado_en timestamptz,
 ADD COLUMN IF NOT EXISTS motivo_anulacion text,
 ADD COLUMN IF NOT EXISTS tramite_correcto_id varchar(80) REFERENCES public.tramite(id);

DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'tramite_correcto_distinto_chk') THEN
  ALTER TABLE public.tramite
   ADD CONSTRAINT tramite_correcto_distinto_chk CHECK (tramite_correcto_id IS NULL OR tramite_correcto_id <> id);
 END IF;
END $$;
COMMIT;
