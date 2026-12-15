"""El arranque gratuito de QA no debe usarse con la base ni la IA productivas."""
import pytest

from app.core.config import Settings
from app import runtime_qa


def config(**cambios):
    datos = {"app_env": "qa", "database_url": "postgresql+psycopg://qa:qa@localhost/yakukhipu_qa",
             "secret_key": "clave-de-prueba-de-al-menos-treinta-y-dos", "cookie_secure": True,
             "llm_enabled": False, "chat_enabled": False}
    datos.update(cambios)
    return Settings(_env_file=None, **datos)


@pytest.mark.parametrize("cambios", [
    {"app_env": "production"},
    {"database_url": "postgresql+psycopg://qa:qa@localhost/yakukhipu_final"},
    {"llm_enabled": True}, {"chat_enabled": True},
    {"cookie_secure": False}, {"secret_key": "corta"},
])
def test_qa_rechaza_destino_o_configuracion_inadecuados(monkeypatch, cambios):
    monkeypatch.setattr(runtime_qa, "settings", config(**cambios))
    with pytest.raises(RuntimeError):
        runtime_qa.validar_entorno()


def test_qa_admite_base_independiente_y_cookies_seguras(monkeypatch):
    monkeypatch.setattr(runtime_qa, "settings", config())
    runtime_qa.validar_entorno()
