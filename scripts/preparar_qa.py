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


def exportar():
    fuente = (ROOT / "sql/yakukhipu_final.sql").read_text(encoding="utf-8-sig")
    bloques = re.split(r"(?m)^-- FUENTE: (.+)\r?\n", fuente)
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
    carpeta = ROOT / "sql/local"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / "qa_instalacion.json"
    destino.write_text(json.dumps({"database": "yakukhipu_qa", "source_sha256": hashlib.sha256(fuente.encode()).hexdigest(),
        "sql_statements": sentencias}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Exportadas {len(sentencias)} sentencias de estructura y catálogos. Sin expedientes, documentos, personas ni sesiones.", flush=True)
    return destino


if __name__ == "__main__":
    exportar()
