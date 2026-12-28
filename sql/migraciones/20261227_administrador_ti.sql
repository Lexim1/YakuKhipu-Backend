-- Alta aditiva e idempotente del perfil técnico Administrador TI (sin acceso a expedientes ni PDFs).
BEGIN;
ALTER TABLE seguridad.rol DROP CONSTRAINT IF EXISTS rol_id_check;
ALTER TABLE seguridad.rol ADD CONSTRAINT rol_id_check
 CHECK (id IN ('analista_srt', 'coordinacion_dre', 'jefatura_dre', 'administracion_ti', 'eps'));

INSERT INTO seguridad.rol(id, nombre, perfil)
 VALUES ('administracion_ti', 'Administrador TI', 'sunass')
 ON CONFLICT (id) DO NOTHING;

INSERT INTO seguridad.permiso(id, descripcion) VALUES
 ('operacion_ti.consultar', 'Consultar salud del sistema, cola PDF/OCR, sesiones y diagnóstico técnico'),
 ('usuarios.gestionar', 'Activar, desactivar o actualizar el rol operativo de cuentas del portal sin acceder a expedientes')
 ON CONFLICT (id) DO NOTHING;

INSERT INTO seguridad.rol_permiso(rol_id, permiso_id) VALUES
 ('administracion_ti', 'operacion_ti.consultar'),
 ('administracion_ti', 'usuarios.gestionar')
 ON CONFLICT (rol_id, permiso_id) DO NOTHING;

INSERT INTO seguridad.vista(id, nombre, permiso_id)
 VALUES ('administracion_ti', 'Administración TI', 'operacion_ti.consultar')
 ON CONFLICT (id) DO NOTHING;

-- Solo permite activar/desactivar cuentas o cambiar su rol operativo; nunca borrar ni alterar perfil/EPS.
GRANT UPDATE (activo, rol_id) ON public.usuario TO yakukhipu_final_api;
COMMIT;
