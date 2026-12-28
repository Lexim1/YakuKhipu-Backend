import httpx
import pytest

from app.auth import altas_keycloak as kc
from app.core.errores import Conflicto, ServicioNoDisponible


SUBJECT = "11111111-2222-4333-8444-555555555555"
ALTA = "bb8eef40-f87b-462f-8fd5-99129ef48794"
DATOS = {
    "issuer": kc.ISSUER_QA, "subject": SUBJECT, "alta_id": ALTA,
    "nombre_usuario": "qa.eps.ficticia", "correo": "eps@example.com",
}


@pytest.fixture
def cliente_tecnico(monkeypatch):
    for clave, valor in {
        "app_env": "qa", "oidc_provider": "keycloak", "oidc_issuer": kc.ISSUER_QA,
        "oidc_client_id": "portal-simulado", "keycloak_altas_client_id": "altas-simulado",
        "keycloak_altas_client_secret": "local-simulado",
    }.items():
        monkeypatch.setattr(kc.settings, clave, valor)
    clase_http = httpx.Client

    def simular(responder):
        def cliente(**kwargs):
            assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
            return clase_http(transport=httpx.MockTransport(responder), **kwargs)
        monkeypatch.setattr(kc.httpx, "Client", cliente)

    return simular


@pytest.mark.parametrize("estado,esperado", [
    ("habilitada", None), ("deshabilitada", Conflicto), ("otra_alta", Conflicto),
    ("ausente", Conflicto), ("sin_permiso", ServicioNoDisponible),
])
def test_comprueba_cuenta_real_del_alta_antes_de_activar(cliente_tecnico, estado, esperado):
    def responder(solicitud):
        if solicitud.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "simulado"})
        assert solicitud.method == "GET"
        assert solicitud.url.path == f"/admin/realms/yakukhipu-qa/users/{SUBJECT}"
        if estado == "ausente":
            return httpx.Response(404)
        if estado == "sin_permiso":
            return httpx.Response(403)
        return httpx.Response(200, json={
            "id": SUBJECT, "enabled": estado != "deshabilitada", "username": DATOS["nombre_usuario"],
            "email": DATOS["correo"], "attributes": {kc.ATRIBUTO_ALTA: ["otra" if estado == "otra_alta" else ALTA]},
        })

    cliente_tecnico(responder)
    if esperado:
        with pytest.raises(esperado):
            kc.comprobar_identidad_habilitada(**DATOS)
    else:
        kc.comprobar_identidad_habilitada(**DATOS)


@pytest.mark.parametrize("entorno,cliente", [("production", "altas-simulado"), ("qa", "portal-simulado")])
def test_no_contacta_keycloak_fuera_de_la_configuracion_qa(cliente_tecnico, monkeypatch, entorno, cliente):
    monkeypatch.setattr(kc.settings, "app_env", entorno)
    monkeypatch.setattr(kc.settings, "keycloak_altas_client_id", cliente)
    cliente_tecnico(lambda _: pytest.fail("No debe contactar a Keycloak"))
    with pytest.raises(ServicioNoDisponible):
        kc.comprobar_identidad_habilitada(**DATOS)
