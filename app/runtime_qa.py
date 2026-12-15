"""Portal y un worker PDF en una instancia gratuita de QA, sin OmniRoute."""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading

from sqlalchemy.engine import make_url

from .core.config import settings

LOG = logging.getLogger(__name__)


def validar_entorno():
    if settings.app_env != "qa" or make_url(settings.database_url).database != "yakukhipu_qa":
        raise RuntimeError("Este arranque requiere APP_ENV=qa y la base independiente yakukhipu_qa.")
    if settings.llm_enabled or settings.chat_enabled:
        raise RuntimeError("El despliegue QA inicial requiere LLM_ENABLED=false y CHAT_ENABLED=false.")
    if len(settings.secret_key) < 32 or not settings.cookie_secure:
        raise RuntimeError("Configura una clave de sesión propia y cookies HTTPS para QA.")


def main():
    logging.basicConfig(level=logging.INFO)
    validar_entorno()
    detener = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: detener.set())
    procesos = []
    try:
        procesos.append(subprocess.Popen([sys.executable, "-m", "app.worker_pdf"]))
        procesos.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "0.0.0.0", "--port", os.environ.get("PORT", "10000"),
            "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "*"]))
        while not detener.wait(1):
            if any(p.poll() is not None for p in procesos):
                LOG.error("Terminó el portal o el worker QA; se reiniciará la instancia.")
                return 1
        return 0
    finally:
        for proceso in reversed(procesos):
            if proceso.poll() is None:
                proceso.terminate()
        for proceso in procesos:
            try:
                proceso.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proceso.kill()
                proceso.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
