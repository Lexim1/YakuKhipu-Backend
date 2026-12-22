import pytest

from scripts.probar_actualizacion_aislada import exigir, normalizar_esquema


def test_cast_array_literal_equivalente_en_restauracion():
    antes = "SELECT id = ANY ((ARRAY['analista_srt'::character varying, 'eps'::character varying])::text[])"
    despues = "SELECT id = ANY (ARRAY[('analista_srt'::character varying)::text, ('eps'::character varying)::text])"
    assert normalizar_esquema(antes) == normalizar_esquema(despues)
    assert normalizar_esquema(antes) != normalizar_esquema(despues.replace('eps', 'administrador'))


def test_no_se_ocultan_cambios_de_restriccion_o_casts_distintos():
    assert normalizar_esquema('CREATE TABLE x(pagina_pdf int CHECK (pagina_pdf > 0))') != normalizar_esquema('CREATE TABLE x(pagina_pdf int CHECK (pagina_pdf >= 0))')
    expresion = "SELECT (ARRAY[funcion()::character varying])::text[]"
    assert normalizar_esquema(expresion) != normalizar_esquema("SELECT ARRAY[(funcion()::character varying)::text]")
    entero = "SELECT (ARRAY['1'::integer])::text[]"
    assert normalizar_esquema(entero) != normalizar_esquema("SELECT ARRAY[('1'::integer)::text]")


def test_no_normaliza_texto_sql_dentro_de_una_constante():
    a = "SELECT $q$(ARRAY['eps'::character varying])::text[]$q$"
    b = "SELECT $q$ARRAY[('eps'::character varying)::text]$q$"
    assert normalizar_esquema(a) != normalizar_esquema(b)


def test_controles_de_auditoria_no_son_assert():
    with pytest.raises(RuntimeError, match='Diferencia detectada'):
        exigir(False, 'Diferencia detectada')
