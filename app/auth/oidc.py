"""Cliente OIDC confidencial y transacciones de inicio de un solo uso."""
import base64
import hashlib
import re
import secrets
import time
from functools import lru_cache
from threading import Lock
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from httpx import Timeout, TransportError
from sqlalchemy import text

from ..core.config import settings
from ..core.errores import ServicioNoDisponible, SinSesion
from ..models import Usuario
from .sesion import ROLES

TRANSACCION = "yakukhipu_oidc"
CALLBACK = "/api/auth/callback"
BACKCHANNEL = "/api/auth/backchannel-logout"
EVENTO_SALIDA = "http://schemas.openid.net/event/backchannel-logout"
_bloqueo_claves_salida = Lock()

# Metadatos y claves públicas del proveedor se recuerdan unos minutos: el ingreso no debe
# depender de tres consultas seguidas a un Keycloak que puede estar despertando.
VIGENCIA_CACHE = 600
_ESTADOS_TRANSITORIOS = (502, 503, 504)
_cache = {}
_bloqueo_cache = Lock()


def limpiar_cache():
    with _bloqueo_cache:
        _cache.clear()
    _claves_salida.cache_clear()


def _plazo():
    return Timeout(settings.oidc_timeout, connect=settings.oidc_connect_timeout)


def _recordar(clave, obtener, refrescar=False):
    """Devuelve el valor vigente; si el proveedor falla, conserva el último válido."""
    with _bloqueo_cache:
        previo = _cache.get(clave)
    if previo and not refrescar and previo[0] > time.monotonic():
        return previo[1]
    try:
        valor = obtener()
    except (httpx.HTTPError, TransportError):
        if previo:
            return previo[1]
        raise
    with _bloqueo_cache:
        _cache[clave] = (time.monotonic() + VIGENCIA_CACHE, valor)
    return valor


def _obtener_json(http, url):
    """GET idempotente con un reintento ante cortes o estados transitorios (502/503/504)."""
    for intento in (1, 2):
        try:
            response = http.get(url)
            if response.status_code in _ESTADOS_TRANSITORIOS and intento == 1:
                time.sleep(1)
                continue
            response.raise_for_status()
            return response.json()
        except TransportError:
            if intento == 2:
                raise


def huella(valor):
    return hashlib.sha256(valor.encode()).hexdigest()


def cliente_configurado():
    if not (settings.cookie_secure and len(settings.secret_key) >= 32
            and settings.oidc_client_id and settings.oidc_client_secret):
        raise ServicioNoDisponible("El inicio de sesión OIDC no está configurado.")
    for url in (settings.oidc_issuer, settings.portal_origin):
        segura(url)
    origen = urlsplit(settings.portal_origin)
    if origen.path not in ('', '/') or origen.query or origen.fragment:
        raise ServicioNoDisponible("Configura PORTAL_ORIGIN como un origen HTTPS.")


def segura(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.fragment:
        raise ServicioNoDisponible("La configuración OIDC requiere direcciones HTTPS válidas.")
    return url


def metadata(http, refrescar=False):
    issuer = settings.oidc_issuer

    def cargar():
        data = _obtener_json(http, issuer.rstrip("/") + "/.well-known/openid-configuration")
        if data["issuer"] != issuer:
            raise ValueError("Emisor inesperado")
        return data
    return _recordar(("metadata", issuer), cargar, refrescar)


def claves_publicas(http, data, refrescar=False):
    uri = segura(data["jwks_uri"])
    return _recordar(("jwks", uri), lambda: _obtener_json(http, uri), refrescar)


def _validar_con_claves(http, data, token, nonce):
    """Valida con las claves recordadas; si Keycloak rotó claves, las vuelve a pedir una vez."""
    try:
        return validar(token, claves_publicas(http, data), nonce)
    except jwt.InvalidSignatureError:
        pass
    except ValueError as error:
        if str(error) != "Clave de firma desconocida":
            raise
    return validar(token, claves_publicas(http, data, refrescar=True), nonce)


def _endpoint_autorizacion():
    if settings.oidc_provider == "keycloak":
        issuer = settings.oidc_issuer
        realm = urlsplit(issuer)
        if realm.query or not re.search(r"/realms/[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z", realm.path):
            raise ServicioNoDisponible("Configura OIDC_ISSUER con la URL HTTPS del realm de Keycloak.")
        # La navegación del usuario inicia el arranque de Keycloak sin esperar discovery.
        return issuer + "/protocol/openid-connect/auth"

    try:
        with httpx.Client(timeout=_plazo()) as http:
            data = metadata(http)
            endpoint = segura(data["authorization_endpoint"])
            try:
                claves_publicas(http, data)  # deja listas las claves para el retorno
            except (httpx.HTTPError, TransportError, ValueError, KeyError, TypeError):
                pass
    except (httpx.HTTPError, TransportError, ValueError, KeyError, TypeError):
        raise ServicioNoDisponible("El proveedor de acceso no está disponible.") from None
    return endpoint


def iniciar(db, respuesta):
    cliente_configurado()
    endpoint = _endpoint_autorizacion()
    state, navegador, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    db.execute(text("DELETE FROM seguridad.oidc_transaccion WHERE vence <= now()"))
    db.execute(text("""INSERT INTO seguridad.oidc_transaccion (estado_hash, navegador_hash, nonce, verifier)
        VALUES (:estado, :navegador, :nonce, :verifier)"""),
        dict(estado=huella(state), navegador=huella(navegador), nonce=nonce, verifier=verifier))
    db.commit()
    respuesta.set_cookie(TRANSACCION, navegador, max_age=600, httponly=True, secure=True,
                         samesite="lax", path=CALLBACK)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode(dict(client_id=settings.oidc_client_id, response_type="code",
                           scope="openid", redirect_uri=settings.portal_origin.rstrip("/") + CALLBACK,
                           state=state, nonce=nonce, code_challenge=challenge, code_challenge_method="S256"))
    respuesta.headers["location"] = endpoint + "?" + query


def procesar(db, state, navegador, code):
    cliente_configurado()
    if not (state and navegador and code and len(state) <= 100 and len(navegador) <= 100 and len(code) <= 4096):
        raise SinSesion("No se pudo completar el inicio de sesión.")
    fila = db.execute(text("""DELETE FROM seguridad.oidc_transaccion
        WHERE estado_hash=:estado AND navegador_hash=:navegador AND vence>now()
        RETURNING nonce, verifier"""), dict(estado=huella(state), navegador=huella(navegador))).one_or_none()
    db.commit()
    if not fila:
        raise SinSesion("El inicio de sesión venció. Vuelve a intentarlo.")
    try:
        with httpx.Client(timeout=_plazo()) as http:
            data = metadata(http)
            # El código de autorización es de un solo uso: este POST no se reintenta.
            response = http.post(segura(data["token_endpoint"]), auth=(settings.oidc_client_id,
                                 settings.oidc_client_secret), data=dict(grant_type="authorization_code",
                                 code=code, redirect_uri=settings.portal_origin.rstrip("/") + CALLBACK,
                                 code_verifier=fila.verifier))
            response.raise_for_status()
            token = response.json()["id_token"]
            claims = _validar_con_claves(http, data, token, fila.nonce)
    except (httpx.HTTPError, TransportError):
        raise ServicioNoDisponible("No se pudo contactar al proveedor de acceso.") from None
    except (jwt.PyJWTError, ValueError, KeyError, TypeError):
        raise SinSesion("El proveedor no devolvió una identidad válida.") from None
    uid = db.execute(text("""SELECT usuario_id FROM seguridad.identidad_oidc
        WHERE issuer=:issuer AND subject=:subject"""), dict(issuer=claims["iss"], subject=claims["sub"])).scalar()
    usuario = db.get(Usuario, uid) if uid else None
    if not usuario or not usuario.activo or ROLES.get(usuario.rol_id) != usuario.perfil:
        raise SinSesion("Tu cuenta todavía no está habilitada en YakuKhipu.")
    if not identificador(claims.get("sid")):
        raise SinSesion("El proveedor no devolvió una sesión válida.")
    return usuario, claims["iss"], claims["sid"]


def _decodificar(token, jwks, requeridos):
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    claves = [k for k in jwks["keys"] if kid and k.get("kid") == kid
              and k.get("kty") == "RSA" and k.get("use", "sig") == "sig"
              and k.get("alg", "RS256") == "RS256"]
    if len(claves) != 1:
        raise ValueError("Clave de firma desconocida")
    claims = jwt.decode(token, jwt.PyJWK.from_dict(claves[0], algorithm="RS256").key,
                        algorithms=["RS256"], audience=settings.oidc_client_id, issuer=settings.oidc_issuer,
                        options={"require": ["exp", "iat", "iss", "aud", *requeridos]}, leeway=30)
    multiple = isinstance(claims["aud"], list) and len(claims["aud"]) > 1
    if (multiple or "azp" in claims) and claims.get("azp") != settings.oidc_client_id:
        raise ValueError("Identidad no vinculada a esta transacción")
    return claims


def identificador(valor):
    return isinstance(valor, str) and 0 < len(valor) <= 255 and valor.isascii() and valor.isprintable()


def validar(token, jwks, nonce):
    claims = _decodificar(token, jwks, ["sub", "nonce"])
    if claims["nonce"] != nonce or not claims["sub"] or "events" in claims:
        raise ValueError("Identidad no vinculada a esta transacción")
    return claims


@lru_cache(maxsize=2)
def _claves_salida(issuer, intervalo):
    # Limita las consultas repetidas a Keycloak y permite rotar las claves.
    try:
        with httpx.Client(timeout=5, trust_env=False) as http:
            response = http.get(segura(metadata(http)["jwks_uri"]))
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        # Durante una falla del proveedor, evita que cada aviso dispare otra conexión.
        return None


def validar_salida(token, jwks):
    claims = _decodificar(token, jwks, ["sid", "jti"])
    eventos = claims.get("events")
    if ("nonce" in claims or not isinstance(eventos, dict) or eventos.get(EVENTO_SALIDA) != {}
            or not identificador(claims["sid"]) or not identificador(claims["jti"])
            or int(claims["iat"]) < time.time() - 300):
        raise ValueError("Notificación OIDC no válida")
    return claims


def comprobar_salida(token):
    cliente_configurado()
    if jwt.get_unverified_header(token).get("alg") != "RS256":
        raise ValueError("Algoritmo no permitido")
    with _bloqueo_claves_salida:
        keys = _claves_salida(settings.oidc_issuer, int(time.monotonic() // 60))
    if keys is None:
        raise ServicioNoDisponible("No se pudo verificar la notificación de salida.")
    return validar_salida(token, keys)


def destino_logout():
    cliente_configurado()
    with httpx.Client(timeout=5) as http:
        endpoint = metadata(http).get("end_session_endpoint")
    if not endpoint:
        return None
    return segura(endpoint) + "?" + urlencode(dict(client_id=settings.oidc_client_id,
                          post_logout_redirect_uri=settings.portal_origin.rstrip("/") + "/"))
