"""Configuración leída de backend/.env (nunca se sube) o de variables de entorno."""
from __future__ import annotations

from datetime import date,datetime
from zoneinfo import ZoneInfo
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

BACKEND = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND / ".env", extra="ignore", env_ignore_empty=True)

    # Aplicación
    app_env: Literal["development", "qa", "production"] = "production"
    database_url: str = "postgresql+psycopg://yakukhipu:clave@localhost:5432/yakukhipu_final"
    cookie_secure: bool = False  # true en despliegues HTTPS
    sesion_minutos: int = Field(default=60, ge=5, le=120)
    frontend_origin: str = "http://localhost:5173"
    secret_key: str = "cambiar-en-env"
    oidc_issuer: str = ""
    oidc_provider: Literal["discovery", "keycloak"] = "discovery"
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    # Cliente técnico separado para preparar identidades EPS en Keycloak QA (sin reutilizar el cliente de ingreso).
    keycloak_altas_client_id: str = ""
    keycloak_altas_client_secret: str = ""
    # Keycloak en planes gratuitos puede tardar en despertar: se espera más que una API normal.
    oidc_timeout: float = 30.0
    oidc_connect_timeout: float = 10.0
    portal_origin: str = ""
    pdf_bucket: str = ""
    pdf_endpoint: str = ""
    pdf_region: str = "auto"
    pdf_access_key: str = ""
    pdf_secret_key: str = ""
    pdf_addressing_style: str = "virtual"
    # Fecha controlada para desarrollo local.
    fecha_demo: date | None = None
    # Carpeta local con los PDF de los casos (no se sube). Permite abrir el documento citado.
    documentos_dir: Path | None = None

    # Asistente (API compatible con OpenAI: OpenRouter u OmniRoute)
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_api_key: str = ""
    llm_model: str = "openrouter/free"
    llm_enabled: bool = False
    # El chat se publica solo tras su validación, además de configurar el proveedor.
    chat_enabled: bool = False
    llm_timeout: float = 60.0
    llm_max_tokens: int = 2000
    llm_reasoning_effort: str = ""  # vacío conserva la configuración del modelo

    max_fragmentos: int = 5        # fragmentos que recibe el modelo por pregunta
    min_puntaje: float = 1.5       # por debajo no hay evidencia suficiente → sin_fuentes
    turnos_memoria: int = 4        # pares pregunta-respuesta que se recuerdan por conversación
    cache_activa: bool = True
    cache_horas: float = 24.0
    limite_publico_por_hora: int = 30  # preguntas del asistente ciudadano por IP

    def hoy(self) -> date:
        if self.app_env == 'development' and self.fecha_demo is not None:
            return self.fecha_demo
        return datetime.now(ZoneInfo('America/Lima')).date()


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
