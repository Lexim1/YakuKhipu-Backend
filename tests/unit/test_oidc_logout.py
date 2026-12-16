import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth import oidc, sesion
from app.core.config import settings
from app.core.db import get_db
from app.main import app


@pytest.fixture
def token_salida(monkeypatch):
    issuer = "https://keycloak.example/realms/yaku"
    cliente = "portal"
    monkeypatch.setattr(settings, "oidc_issuer", issuer)
    monkeypatch.setattr(settings, "oidc_client_id", cliente)
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    publica = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(privada.public_key()))
    publica["kid"] = "prueba"
    ahora = int(time.time())
    claims = {"iss": issuer, "aud": cliente, "iat": ahora, "exp": ahora + 120,
              "sid": "sesion-1", "jti": "notificacion-1", "events": {oidc.EVENTO_SALIDA: {}}}
    return privada, {"keys": [publica]}, claims


def firmar(clave, claims):
    return jwt.encode(claims, clave, algorithm="RS256", headers={"kid": "prueba"})


def test_acepta_notificacion_firmada_para_el_cliente(token_salida):
    privada, jwks, claims = token_salida
    assert oidc.validar_salida(firmar(privada, claims), jwks)["sid"] == "sesion-1"


@pytest.mark.parametrize("cambios", [
    {"sid": ""}, {"jti": ""}, {"events": {}}, {"nonce": None},
    {"aud": "otro-cliente"}, {"iss": "https://otro.example"},
    {"exp": 1}, {"iat": 1}, {"nbf": 9999999999},
])
def test_rechaza_notificacion_no_valida(token_salida, cambios):
    privada, jwks, claims = token_salida
    with pytest.raises((jwt.PyJWTError, ValueError)):
        oidc.validar_salida(firmar(privada, claims | cambios), jwks)


def test_rechaza_firma_de_otra_clave(token_salida):
    _, jwks, claims = token_salida
    otra = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(jwt.InvalidSignatureError):
        oidc.validar_salida(firmar(otra, claims), jwks)


def test_salida_servidor_a_servidor_solo_revoca_con_token_valido(monkeypatch, token_salida):
    privada, jwks, claims = token_salida
    monkeypatch.setattr(settings, "portal_origin", "https://portal.example")
    monkeypatch.setattr(settings, "cookie_secure", True)
    monkeypatch.setattr(settings, "oidc_client_secret", "secreto-solo-pruebas")
    monkeypatch.setattr(settings, "secret_key", "clave-solo-pruebas-sesion-32-caracteres")
    monkeypatch.setattr(oidc, "_claves_salida", lambda *_: jwks)
    db = object()
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    llamadas = []
    monkeypatch.setattr(sesion, "revocar_oidc", lambda *args: llamadas.append(args))
    with TestClient(app, base_url=settings.portal_origin) as web:
        assert web.post(oidc.BACKCHANNEL, data={"logout_token": "sin-firma"}).status_code == 400
        assert web.post(oidc.BACKCHANNEL, json={"logout_token": "sin-firma"}).status_code == 400
        assert web.post(oidc.BACKCHANNEL, data={"logout_token": "x" * 8192}).status_code == 413
        assert not llamadas
        assert web.post(oidc.BACKCHANNEL, data={"logout_token": firmar(privada, claims)}).status_code == 204
        assert llamadas == [(db, claims["iss"], claims["sid"])]
        assert web.delete("/api/sesion").status_code == 403
