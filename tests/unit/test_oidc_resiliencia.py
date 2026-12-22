"""El ingreso OIDC no debe fallar ni confundirse con credenciales inválidas cuando Keycloak tarda."""
import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth import oidc
from app.core.config import settings
from app.core.db import get_db
from app.core.errores import ServicioNoDisponible
from app.main import app

ISSUER = "https://keycloak.example/realms/yaku"
CLIENTE = "portal"
ORIGEN = "https://portal.example"
DESTINO_PROVEEDOR = "/?acceso=fallido&motivo=proveedor"


@pytest.fixture(autouse=True)
def proveedor_configurado(monkeypatch):
    for clave, valor in dict(oidc_issuer=ISSUER, oidc_provider="discovery",
                             oidc_client_id=CLIENTE, oidc_client_secret="secreto",
                             portal_origin=ORIGEN, cookie_secure=True,
                             secret_key="clave-de-prueba-de-32-caracteres-o-mas").items():
        monkeypatch.setattr(settings, clave, valor)
    monkeypatch.setattr(oidc.time, "sleep", lambda *_: None)
    oidc.limpiar_cache()
    yield
    oidc.limpiar_cache()
    app.dependency_overrides.pop(get_db, None)


def instalar(monkeypatch, manejador):
    """Sustituye el cliente HTTP por un transporte simulado y cuenta cada petición."""
    llamadas = []

    def atender(request):
        llamadas.append(request.url.path)
        return manejador(request, len(llamadas))
    monkeypatch.setattr(oidc, "httpx", SimpleNamespace(HTTPError=httpx.HTTPError,
        Client=lambda **kw: httpx.Client(transport=httpx.MockTransport(atender), **kw)))
    return llamadas


def descubrimiento(request, jwks=None):
    if request.url.path.endswith("openid-configuration"):
        return httpx.Response(200, json={"issuer": ISSUER, "authorization_endpoint": ISSUER + "/auth",
                                         "token_endpoint": ISSUER + "/token", "jwks_uri": ISSUER + "/jwks"})
    return httpx.Response(200, json=jwks or {"keys": []})


def test_metadata_se_recuerda_y_no_repite_la_consulta(monkeypatch):
    llamadas = instalar(monkeypatch, lambda r, n: descubrimiento(r))
    with oidc.httpx.Client() as http:
        assert oidc.metadata(http)["issuer"] == ISSUER
        assert oidc.metadata(http)["issuer"] == ISSUER
    assert llamadas == ["/realms/yaku/.well-known/openid-configuration"]


def test_reintenta_una_vez_si_keycloak_despierta_con_503(monkeypatch):
    def manejador(request, n):
        return httpx.Response(503) if n == 1 else descubrimiento(request)
    llamadas = instalar(monkeypatch, manejador)
    with oidc.httpx.Client() as http:
        assert oidc.metadata(http)["token_endpoint"].endswith("/token")
    assert len(llamadas) == 2


def test_reintenta_una_vez_ante_un_corte_de_conexion(monkeypatch):
    def manejador(request, n):
        if n == 1:
            raise httpx.ConnectTimeout("lento", request=request)
        return descubrimiento(request)
    llamadas = instalar(monkeypatch, manejador)
    with oidc.httpx.Client() as http:
        assert oidc.metadata(http)["issuer"] == ISSUER
    assert len(llamadas) == 2


def test_no_oculta_una_falla_persistente(monkeypatch):
    instalar(monkeypatch, lambda r, n: httpx.Response(503))
    with oidc.httpx.Client() as http, pytest.raises(httpx.HTTPStatusError):
        oidc.metadata(http)


def test_conserva_el_ultimo_valor_valido_si_el_proveedor_cae(monkeypatch):
    estado = {"cae": False}

    def manejador(request, n):
        if estado["cae"]:
            raise httpx.ReadTimeout("sin respuesta", request=request)
        return descubrimiento(request)
    instalar(monkeypatch, manejador)
    with oidc.httpx.Client() as http:
        assert oidc.metadata(http)["issuer"] == ISSUER
        estado["cae"] = True
        assert oidc.metadata(http, refrescar=True)["issuer"] == ISSUER


def test_rechaza_un_emisor_distinto(monkeypatch):
    instalar(monkeypatch, lambda r, n: httpx.Response(200, json={"issuer": "https://otro.example"}))
    with oidc.httpx.Client() as http, pytest.raises(ValueError):
        oidc.metadata(http)


def firmado(nonce="n", kid="nueva"):
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    publica = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(privada.public_key()))
    publica["kid"] = kid
    ahora = int(time.time())
    token = jwt.encode({"iss": ISSUER, "aud": CLIENTE, "sub": "u", "nonce": nonce, "iat": ahora,
                        "exp": ahora + 120}, privada, algorithm="RS256", headers={"kid": kid})
    return token, publica


def test_vuelve_a_pedir_las_claves_si_keycloak_roto_su_firma(monkeypatch):
    token, publica = firmado()
    llamadas = instalar(monkeypatch, lambda r, n: descubrimiento(r, {"keys": [publica]}))
    with oidc.httpx.Client() as http:
        data = oidc.metadata(http)
        # El portal recordaba solo la clave anterior.
        oidc._cache[("jwks", data["jwks_uri"])] = (time.monotonic() + 600, {"keys": []})
        assert oidc._validar_con_claves(http, data, token, "n")["sub"] == "u"
    assert llamadas.count("/realms/yaku/jwks") == 1


def test_no_reintenta_si_el_token_es_invalido_con_claves_vigentes(monkeypatch):
    token, publica = firmado(nonce="otro", kid="k")
    llamadas = instalar(monkeypatch, lambda r, n: descubrimiento(r, {"keys": [publica]}))
    with oidc.httpx.Client() as http:
        data = oidc.metadata(http)
        with pytest.raises(ValueError):
            oidc._validar_con_claves(http, data, token, "n")
    assert llamadas.count("/realms/yaku/jwks") == 1


def web():
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(rollback=lambda: None, commit=lambda: None)
    return TestClient(app, base_url=ORIGEN, follow_redirects=False)


def caido(*_):
    raise ServicioNoDisponible("sin proveedor")


def test_ingreso_con_keycloak_caido_vuelve_al_portal_con_aviso(monkeypatch):
    monkeypatch.setattr(oidc, "iniciar", caido)
    r = web().get("/api/auth/login")
    assert r.status_code == 303 and r.headers["location"] == DESTINO_PROVEEDOR


def test_ingreso_a_keycloak_redirige_sin_esperar_discovery_ni_claves(monkeypatch):
    monkeypatch.setattr(settings, "oidc_provider", "keycloak")
    http = Mock(side_effect=AssertionError("El inicio de Keycloak no debe pedir metadatos"))
    monkeypatch.setattr(oidc, "httpx", SimpleNamespace(Client=http))
    db = Mock()
    cliente = web()
    app.dependency_overrides[get_db] = lambda: db

    r = cliente.get("/api/auth/login")

    assert r.status_code == 303
    destino = urlsplit(r.headers["location"])
    assert destino._replace(query="").geturl() == ISSUER + "/protocol/openid-connect/auth"
    consulta = parse_qs(destino.query)
    assert consulta["client_id"] == [CLIENTE]
    assert consulta["response_type"] == ["code"]
    assert consulta["redirect_uri"] == [ORIGEN + oidc.CALLBACK]
    assert consulta["code_challenge_method"] == ["S256"]
    assert consulta["code_challenge"][0]
    datos = db.execute.call_args.args[1]
    assert datos["estado"] == oidc.huella(consulta["state"][0])
    assert datos["nonce"] == consulta["nonce"][0]
    db.commit.assert_called_once_with()
    http.assert_not_called()
    cookie = r.headers["set-cookie"]
    assert all(atributo in cookie for atributo in ("Secure", "HttpOnly", "SameSite=lax", "Path=" + oidc.CALLBACK))


@pytest.mark.parametrize("issuer", ["https://keycloak.example", ISSUER + "?param=valor"])
def test_ingreso_keycloak_exige_url_de_realm(monkeypatch, issuer):
    monkeypatch.setattr(settings, "oidc_provider", "keycloak")
    monkeypatch.setattr(settings, "oidc_issuer", issuer)
    r = web().get("/api/auth/login")
    assert r.headers["location"] == DESTINO_PROVEEDOR
    assert "set-cookie" not in r.headers


def test_callback_con_keycloak_lento_se_distingue_de_una_credencial_invalida(monkeypatch):
    monkeypatch.setattr(oidc, "procesar", caido)
    r = web().get("/api/auth/callback?state=x&code=y")
    assert r.status_code == 303 and r.headers["location"] == DESTINO_PROVEEDOR
