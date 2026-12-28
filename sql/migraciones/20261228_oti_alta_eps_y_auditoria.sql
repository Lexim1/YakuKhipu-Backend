-- Alta EPS idempotente con vínculo OIDC, bitácora append-only de OTI,
-- permiso de mantenimiento separado y corrección del contador de reintentos PDF.
-- Migración aditiva e idempotente.
BEGIN;
UPDATE seguridad.rol
 SET nombre = 'Administración TI (OTI)'
 WHERE id = 'administracion_ti';

INSERT INTO seguridad.permiso(id, descripcion) VALUES
 ('operacion_ti.mantener', 'Reencolar trabajos PDF fallidos y limpiar caché técnico con auditoría')
 ON CONFLICT (id) DO NOTHING;

INSERT INTO seguridad.rol_permiso(rol_id, permiso_id) VALUES
 ('administracion_ti', 'operacion_ti.mantener')
 ON CONFLICT (rol_id, permiso_id) DO NOTHING;

ALTER TABLE public.usuario
 ADD COLUMN IF NOT EXISTS alta_id uuid,
 ADD COLUMN IF NOT EXISTS correo text;

CREATE UNIQUE INDEX IF NOT EXISTS usuario_alta_id_uniq
 ON public.usuario(alta_id) WHERE alta_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS identidad_oidc_usuario_uniq
 ON seguridad.identidad_oidc(usuario_id);

-- Alta controlada de cuentas y vínculo OIDC: nunca concede DELETE ni UPDATE sobre perfil/eps_id/alta_id.
GRANT INSERT (id, nombre_visible, perfil, eps_id, rol_id, activo, credenciales_version, alta_id, correo)
 ON public.usuario TO yakukhipu_final_api;
GRANT INSERT (issuer, subject, usuario_id)
 ON seguridad.identidad_oidc TO yakukhipu_final_api;

-- Separación de intentos del ciclo actual vs. historial acumulado en cola PDF.
ALTER TABLE public.procesamiento_pdf
 ADD COLUMN IF NOT EXISTS intentos_totales integer NOT NULL DEFAULT 0,
 ADD COLUMN IF NOT EXISTS reencolados integer NOT NULL DEFAULT 0;

UPDATE public.procesamiento_pdf
 SET intentos_totales = GREATEST(intentos_totales, intentos)
 WHERE intentos_totales < intentos;

DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'procesamiento_pdf_intentos_totales_chk') THEN
  ALTER TABLE public.procesamiento_pdf
   ADD CONSTRAINT procesamiento_pdf_intentos_totales_chk
   CHECK (intentos_totales >= intentos AND intentos_totales >= 0);
 END IF;
END $$;

DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'procesamiento_pdf_reencolados_chk') THEN
  ALTER TABLE public.procesamiento_pdf
   ADD CONSTRAINT procesamiento_pdf_reencolados_chk
   CHECK (reencolados >= 0);
 END IF;
END $$;

DO $$ BEGIN
 IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'yakukhipu_pdf_worker') THEN
  GRANT UPDATE (intentos_totales) ON public.procesamiento_pdf TO yakukhipu_pdf_worker;
 END IF;
END $$;

-- Bitácora estructurada de solo adición para operaciones técnicas de OTI.
CREATE TABLE IF NOT EXISTS seguridad.auditoria_ti (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 actor_id varchar(80) NOT NULL REFERENCES public.usuario(id),
 accion text NOT NULL,
 objetivo_tipo text NOT NULL,
 objetivo_id text,
 eps_id varchar(80) REFERENCES public.eps(id),
 alta_id uuid,
 motivo text NOT NULL,
 estado_anterior jsonb,
 estado_nuevo jsonb,
 resultado text NOT NULL CHECK (resultado IN ('ok', 'pendiente', 'error', 'rechazado')),
 registrado timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS auditoria_ti_registrado
 ON seguridad.auditoria_ti(registrado DESC, id DESC);
CREATE INDEX IF NOT EXISTS auditoria_ti_alta
 ON seguridad.auditoria_ti(alta_id) WHERE alta_id IS NOT NULL;

REVOKE ALL ON seguridad.auditoria_ti FROM PUBLIC;
GRANT SELECT, INSERT ON seguridad.auditoria_ti TO yakukhipu_final_api;
GRANT USAGE, SELECT ON SEQUENCE seguridad.auditoria_ti_id_seq TO yakukhipu_final_api;
COMMIT;
