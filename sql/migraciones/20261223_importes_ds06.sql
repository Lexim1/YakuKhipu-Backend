-- El diccionario DS06 define ambos campos en soles y el CSV serializa ceros decimales.
-- El valor original sigue en registro_fuente/registro_revision.
BEGIN;
SET LOCAL lock_timeout = '5s';
DO $$
DECLARE
    tipos text[];
BEGIN
    SELECT array_agg(data_type::text ORDER BY column_name) INTO tipos
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'estado_financiero'
      AND column_name IN ('depreciacion_amortizacion', 'impuesto_renta');

    IF tipos = ARRAY['numeric', 'numeric'] THEN
        RETURN;
    END IF;
    IF tipos IS DISTINCT FROM ARRAY['text', 'text'] THEN
        RAISE EXCEPTION 'DS06: tipos de origen inesperados';
    END IF;

    LOCK TABLE public.estado_financiero IN ACCESS EXCLUSIVE MODE;
    IF EXISTS (
        SELECT 1 FROM public.estado_financiero
        WHERE depreciacion_amortizacion !~ '^[+-]?[0-9]+(\.[0-9]+)?$'
           OR impuesto_renta !~ '^[+-]?[0-9]+(\.[0-9]+)?$'
    ) THEN
        RAISE EXCEPTION 'DS06: importe histórico sin formato decimal; conservar original y revisar fuente'
            USING ERRCODE = '22018';
    END IF;

    ALTER TABLE public.estado_financiero
      ALTER COLUMN depreciacion_amortizacion TYPE numeric USING depreciacion_amortizacion::numeric,
      ALTER COLUMN impuesto_renta TYPE numeric USING impuesto_renta::numeric;
END
$$;
COMMIT;
