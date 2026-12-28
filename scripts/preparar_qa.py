"""Exporta una instalación QA vacía a partir del SQL entregable, sin conectar a BD."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from pglast import parse_sql
from pglast.stream import RawStream

ROOT = Path(__file__).resolve().parents[1]
OMITIR = {"local/04_dataset_inserts.sql", "local/05_real_cases_inserts.sql", "local/08_calidad.sql"}
CATALOGOS = {"seguridad.rol", "seguridad.permiso", "seguridad.rol_permiso", "seguridad.vista",
             "public.interviniente_documental", "public.procedimiento_portal"}
DDL = {"CreateStmt", "CreateSchemaStmt", "IndexStmt", "AlterTableStmt", "CreateFunctionStmt",
       "CreateTrigStmt", "ViewStmt", "CommentStmt", "GrantStmt", "DoStmt"}
INCLUDES = ["\\ir migraciones/20261215_revocacion_oidc.sql",
            "\\ir migraciones/20261215_rol_worker.sql",
            "\\ir migraciones/20261216_integridad_expediente.sql",
            "\\ir migraciones/20261220_permisos_expedientes.sql",
            "\\ir migraciones/20261222_reglas_rgt.sql",
            "\\ir migraciones/20261223_importes_ds06.sql",
            "\\ir migraciones/20261224_duplicados_recepcion.sql",
            "\\ir migraciones/20261227_permisos_crud_logicos.sql",
            "\\ir migraciones/20261227_administrador_ti.sql",
            "\\ir migraciones/20261228_oti_alta_eps_y_auditoria.sql"]


def exportar(destino: Path | None = None):
    fuente = (ROOT / "sql/yakukhipu_final.sql").read_text(encoding="utf-8-sig")
    includes = re.findall(r"(?m)^\\ir [^\r\n]+", fuente)
    if includes != INCLUDES:
        raise ValueError("Cambió la lista de migraciones del instalador; revisar el exportador QA.")
    fuente_sql = re.sub(r"(?m)^\\ir [^\r\n]+\r?\n?", "", fuente)
    bloques = re.split(r"(?m)^-- FUENTE: (.+)\r?\n", fuente_sql)
    elegidos = [bloques[i + 1] for i in range(1, len(bloques), 2) if bloques[i].strip() not in OMITIR]
    sentencias = []
    for raw in parse_sql("\n".join(elegidos)):
        stmt = raw.stmt
        tipo = type(stmt).__name__
        if tipo == "InsertStmt":
            tabla = (stmt.relation.schemaname or "public") + "." + stmt.relation.relname
            if tabla not in CATALOGOS:
                continue
        elif tipo not in DDL:
            continue
        sql = RawStream()(stmt)
        sql = sql.replace("ON DATABASE yakukhipu_final ", "ON DATABASE yakukhipu_qa ")
        sentencias.append(sql)
    migracion = (ROOT / "sql/migraciones/20261215_revocacion_oidc.sql").read_text(encoding="utf-8")
    for raw in parse_sql(migracion):
        if type(raw.stmt).__name__ in DDL:
            sentencias.append(RawStream()(raw.stmt))
    integridad = (ROOT / "sql/migraciones/20261216_integridad_expediente.sql").read_text(encoding="utf-8")
    # La instalación vacía no tiene filas que requieran el backfill de la migración.
    for raw in parse_sql(integridad):
        if type(raw.stmt).__name__ in DDL:
            sentencias.append(RawStream()(raw.stmt))
    permisos = (ROOT / "sql/migraciones/20261220_permisos_expedientes.sql").read_text(encoding="utf-8")
    for raw in parse_sql(permisos):
        if type(raw.stmt).__name__ in DDL:
            sentencias.append(RawStream()(raw.stmt))
    catalogo=(ROOT / 'sql/migraciones/20261222_reglas_rgt.sql').read_text(encoding='utf-8')
    for raw in parse_sql(catalogo):
        if type(raw.stmt).__name__ in DDL or type(raw.stmt).__name__=='InsertStmt':
            sentencias.append(RawStream()(raw.stmt))
    importes = (ROOT / 'sql/migraciones/20261223_importes_ds06.sql').read_text(encoding='utf-8')
    for raw in parse_sql(importes):
        if type(raw.stmt).__name__ in DDL:
            sentencias.append(RawStream()(raw.stmt))
    duplicados = (ROOT / 'sql/migraciones/20261224_duplicados_recepcion.sql').read_text(encoding='utf-8')
    for raw in parse_sql(duplicados):
        if type(raw.stmt).__name__ in DDL:
            sentencias.append(RawStream()(raw.stmt))
    crud_logicos = (ROOT / 'sql/migraciones/20261227_permisos_crud_logicos.sql').read_text(encoding='utf-8')
    for raw in parse_sql(crud_logicos):
        if type(raw.stmt).__name__ in DDL:
            sentencias.append(RawStream()(raw.stmt))
    admin_ti = (ROOT / 'sql/migraciones/20261227_administrador_ti.sql').read_text(encoding='utf-8')
    for raw in parse_sql(admin_ti):
        if type(raw.stmt).__name__ in DDL or type(raw.stmt).__name__ == 'InsertStmt':
            sentencias.append(RawStream()(raw.stmt))
    oti_alta = (ROOT / 'sql/migraciones/20261228_oti_alta_eps_y_auditoria.sql').read_text(encoding='utf-8')
    for raw in parse_sql(oti_alta):
        if type(raw.stmt).__name__ in DDL or type(raw.stmt).__name__ in ('InsertStmt', 'UpdateStmt'):
            sentencias.append(RawStream()(raw.stmt))
    destino = destino or ROOT / "sql/local/qa_instalacion.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps({"database": "yakukhipu_qa", "source_sha256": hashlib.sha256(fuente.encode()).hexdigest(),
        "revocacion_oidc_sha256": hashlib.sha256(migracion.encode()).hexdigest(),
        "sql_statements": sentencias}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Exportadas {len(sentencias)} sentencias de estructura y catálogos. Sin expedientes, documentos, personas ni sesiones.", flush=True)
    return destino


if __name__ == "__main__":
    exportar()
