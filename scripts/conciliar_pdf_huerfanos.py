"""Conciliación de objetos PDF huérfanos en el almacenamiento privado (YK-A03).

Por defecto opera en modo simulación (solo informa). Usar --eliminar para limpiar
objetos en originales/ sin registro en procesamiento_pdf y más antiguos que --edad-minutos.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.core.db import SesionDB
from app.modules import archivos_pdf


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eliminar", action="store_true", help="Eliminar los objetos huérfanos detectados.")
    parser.add_argument("--edad-minutos", type=int, default=30, help="Edad mínima en minutos para evitar cargas activas.")
    parser.add_argument("--limite", type=int, default=500, help="Máximo de objetos a inspeccionar por ejecución.")
    args = parser.parse_args(argv)

    with SesionDB() as db:
        informe = archivos_pdf.conciliar_huerfanos(
            db,
            edad_minima_minutos=args.edad_minutos,
            eliminar=args.eliminar,
            limite=args.limite,
        )
    print(json.dumps(informe, ensure_ascii=False, indent=2))
    return 1 if informe["errores_eliminacion"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
