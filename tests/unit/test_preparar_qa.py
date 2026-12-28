"""El instalador QA debe incluir el esquema requerido por el ingreso OIDC."""
import json

from pglast import parse_sql

from scripts.preparar_qa import exportar


def test_instalacion_qa_incluye_revocacion_oidc(tmp_path):
    datos = json.loads(exportar(tmp_path / "qa_instalacion.json").read_text(encoding="utf-8"))
    sentencias = datos["sql_statements"]
    sql = "\n".join(sentencias)

    assert datos["database"] == "yakukhipu_qa"
    assert datos["revocacion_oidc_sha256"]
    assert "ADD COLUMN oidc_issuer" in sql
    assert "CREATE TABLE seguridad.salida_oidc" in sql
    assert "REVOKE SELECT ON TABLE seguridad.evento_acceso" in sql
    assert "CREATE ROLE yakukhipu_pdf_worker" not in sql
    assert "REVOKE DELETE ON TABLE public.tramite, public.documento" in sql
    assert "procesamiento_pdf_sha256" in sql
    assert "anulado_por_error" in sql
    assert "motivo_descarte" in sql
    assert "administracion_ti" in sql
    assert "operacion_ti.consultar" in sql
    assert "operacion_ti.mantener" in sql
    assert "auditoria_ti" in sql
    assert "intentos_totales" in sql
    for sentencia in sentencias:
        parse_sql(sentencia)
