"""Comprueba el SHA desplegado antes y después de la aprobación humana de QA."""
from __future__ import annotations

import argparse
import json
import re
import time
from urllib.request import urlopen

BASE = "https://yakukhipu-qa.onrender.com"


def comprobar(datos: dict, tipo: str, sha: str):
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("Se requiere el SHA completo de la versión candidata.")
    if tipo not in {"backend", "frontend"}:
        raise ValueError("Tipo de repositorio incorrecto.")
    if datos.get("entorno") != "qa" or datos.get(f"{tipo}_commit") != sha:
        raise ValueError("QA todavía no ejecuta la versión candidata.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tipo", choices=["backend", "frontend"])
    parser.add_argument("sha")
    parser.add_argument("--espera", type=int, default=0)
    args = parser.parse_args()
    limite = time.monotonic() + args.espera
    while True:
        try:
            with urlopen(f"{BASE}/qa/version", timeout=30) as respuesta:
                comprobar(json.load(respuesta), args.tipo, args.sha)
            with urlopen(f"{BASE}/ready", timeout=30) as respuesta:
                if json.load(respuesta).get("estado") != "ok":
                    raise ValueError("QA no está disponible.")
            print(f"QA disponible y versión {args.tipo} verificada: {args.sha}")
            return
        except Exception as error:
            if time.monotonic() >= limite:
                raise SystemExit("No se acreditó la versión candidata en QA. No se puede aprobar.") from error
            print("Esperando la publicación de esta versión en QA…", flush=True)
            time.sleep(20)


if __name__ == "__main__":
    main()
