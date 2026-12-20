-- Una sola aplicación por el propietario. Cualquier incoherencia revierte el lote.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE propuesta_agente ADD CONSTRAINT propuesta_documento_expediente
    FOREIGN KEY (documento_id, tramite_id) REFERENCES documento (id, tramite_id);

ALTER TABLE plazo ADD CONSTRAINT plazo_id_expediente UNIQUE (id, tramite_id);
ALTER TABLE suspension ADD COLUMN tramite_id varchar(80);
ALTER TABLE prorroga ADD COLUMN tramite_id varchar(80);
UPDATE suspension s SET tramite_id=p.tramite_id FROM plazo p WHERE p.id=s.plazo_id;
UPDATE prorroga s SET tramite_id=p.tramite_id FROM plazo p WHERE p.id=s.plazo_id;

-- Los escritores anteriores solo envían plazo_id. Las dos FK verifican la
-- pertenencia incluso ante escrituras concurrentes y cambios en los padres.
CREATE FUNCTION public.expediente_del_plazo() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    SELECT p.tramite_id INTO STRICT NEW.tramite_id FROM public.plazo p WHERE p.id=NEW.plazo_id;
    RETURN NEW;
END
$$;
CREATE TRIGGER suspension_deriva_expediente BEFORE INSERT OR UPDATE OF plazo_id ON suspension
    FOR EACH ROW EXECUTE FUNCTION public.expediente_del_plazo();
CREATE TRIGGER prorroga_deriva_expediente BEFORE INSERT OR UPDATE OF plazo_id ON prorroga
    FOR EACH ROW EXECUTE FUNCTION public.expediente_del_plazo();
ALTER TABLE suspension ALTER COLUMN tramite_id SET NOT NULL,
    ADD CONSTRAINT suspension_plazo_expediente FOREIGN KEY (plazo_id, tramite_id) REFERENCES plazo (id, tramite_id),
    ADD CONSTRAINT suspension_documento_expediente FOREIGN KEY (documento_id, tramite_id) REFERENCES documento (id, tramite_id);
ALTER TABLE prorroga ALTER COLUMN tramite_id SET NOT NULL,
    ADD CONSTRAINT prorroga_plazo_expediente FOREIGN KEY (plazo_id, tramite_id) REFERENCES plazo (id, tramite_id),
    ADD CONSTRAINT prorroga_documento_expediente FOREIGN KEY (documento_id, tramite_id) REFERENCES documento (id, tramite_id);

ALTER TABLE documento_recibido ADD COLUMN eps_id text GENERATED ALWAYS AS (datos->>'eps_id') STORED,
    ADD CONSTRAINT recepcion_eps FOREIGN KEY (eps_id) REFERENCES eps (id),
    ADD CONSTRAINT recepcion_tramite_eps FOREIGN KEY (incorporado_a, eps_id) REFERENCES tramite (id, eps_id),
    ADD CONSTRAINT recepcion_operativa_con_eps CHECK (id NOT LIKE 'sistema-doc:%' OR eps_id IS NOT NULL);

ALTER TABLE regla_plazo ADD COLUMN vigente_desde date, ADD COLUMN vigente_hasta date,
    ADD CONSTRAINT regla_vigencia CHECK (vigente_hasta IS NULL OR vigente_hasta >= vigente_desde);
ALTER TABLE plazo ADD COLUMN regla_id text REFERENCES regla_plazo (id);
COMMIT;
