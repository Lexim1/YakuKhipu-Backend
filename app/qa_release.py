"""Identificador público de la versión de pruebas; no contiene configuración privada."""
from pathlib import Path
import os
import re

from fastapi import FastAPI, Response

from .core.errores import ServicioNoDisponible


def version_qa() -> dict:
    backend = os.environ.get("RENDER_GIT_COMMIT", "")
    archivo = Path(__file__).resolve().parent.parent / "frontend_commit.txt"
    frontend = archivo.read_text(encoding="utf-8").strip() if archivo.is_file() else ""
    if not all(re.fullmatch(r"[a-f0-9]{40}", valor) for valor in (backend, frontend)):
        raise ServicioNoDisponible("La versión de QA aún no está identificada.")
    return {"entorno": "qa", "backend_commit": backend, "frontend_commit": frontend}


def registrar(app: FastAPI, entorno: str):
    if entorno == "qa":
        def consultar(response: Response):
            response.headers["Cache-Control"] = "no-store"
            return version_qa()

        app.add_api_route("/qa/version", consultar, methods=["GET"], include_in_schema=False)
