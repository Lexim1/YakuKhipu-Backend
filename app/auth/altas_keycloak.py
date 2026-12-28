"""Contrato y adaptador técnico para preparar identidades EPS en Keycloak QA.

Sigue exactamente el acuerdo de alta_eps_keycloak_qa.md:
- Usa cliente dedicado KEYCLOAK_ALTAS_CLIENT_ID / KEYCLOAK_ALTAS_CLIENT_SECRET (nunca el cliente de ingreso).
- Crea la identidad DESHABILITADA (sin contraseña ni roles) con atributo administrado `yakukhipu_alta_eps_id`.
- En reintentos o pérdida de respuesta POST, solo recupera una identidad deshabilitada con el nombre de usuario,
  correo y marcador `yakukhipu_alta_eps_id` exactos. Nunca reasigna una cuenta ajena existente.
- Errores genéricos: nunca transporta secretos ni contraseñas.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from httpx import Timeout, TransportError

from ..core.config import settings
from ..core.errores import Conflicto, ServicioNoDisponible

ATRIBUTO_ALTA = "yakukhipu_alta_eps_id"


@dataclass(frozen=True)
class AltaIdentidadEps:
    alta_id: str
    nombre_usuario: str
    correo: str
    nombres: str
    apellidos: str


@dataclass(frozen=True)
class IdentidadEpsPreparada:
    issuer: str
    id_keycloak: str


def configurado() -> bool:
    return bool(
        settings.app_env == "qa"
        and settings.oidc_provider == "keycloak"
        and settings.oidc_issuer.startswith("https://")
        and settings.keycloak_altas_client_id
        and settings.keycloak_altas_client_secret
    )


def _base_admin_realm() -> tuple[str, str]:
    if not configurado():
        raise ServicioNoDisponible(
            "La integración automática de altas con Keycloak QA aún no está configurada; la cuenta quedó pendiente de vínculo."
        )
    issuer = settings.oidc_issuer.rstrip("/")
    partes = urlsplit(issuer)
    if "/realms/" not in partes.path:
        raise ServicioNoDisponible("La configuración del realm de Keycloak QA no es válida.")
    prefijo, _, realm = partes.path.rpartition("/realms/")
    if not realm or "/" in realm:
        raise ServicioNoDisponible("La configuración del realm de Keycloak QA no es válida.")
    origen = f"{partes.scheme}://{partes.netloc}{prefijo}"
    return issuer, f"{origen}/admin/realms/{realm}"


def _token_servicio(http: httpx.Client, issuer: str) -> str:
    resp = http.post(
        f"{issuer}/protocol/openid-connect/token",
        data={
            "grant_type": "client_credentials",
            "client_id": settings.keycloak_altas_client_id,
            "client_secret": settings.keycloak_altas_client_secret,
        },
    )
    if resp.status_code != 200:
        raise ServicioNoDisponible("No se pudo autenticar el cliente técnico de altas en Keycloak.")
    token = resp.json().get("access_token")
    if not token:
        raise ServicioNoDisponible("No se recibió token de servicio del proveedor de identidad.")
    return token


def _buscar_por_username(http: httpx.Client, base_admin: str, headers: dict, nombre_usuario: str) -> list[dict]:
    resp = http.get(
        f"{base_admin}/users",
        params={"username": nombre_usuario, "exact": "true"},
        headers=headers,
    )
    if resp.status_code != 200:
        raise ServicioNoDisponible("No se pudo consultar el estado de la identidad en Keycloak.")
    filas = resp.json()
    return [u for u in filas if isinstance(u, dict) and u.get("username") == nombre_usuario]


def _coincide_solicitud(usuario_kc: dict, solicitud: AltaIdentidadEps) -> bool:
    if usuario_kc.get("enabled") is not False:
        return False
    if (usuario_kc.get("username") or "") != solicitud.nombre_usuario:
        return False
    if (usuario_kc.get("email") or "").casefold() != solicitud.correo.casefold():
        return False
    attrs = usuario_kc.get("attributes") or {}
    marcas = attrs.get(ATRIBUTO_ALTA)
    if isinstance(marcas, list):
        return marcas == [solicitud.alta_id]
    return marcas == solicitud.alta_id


def preparar_identidad_eps(solicitud: AltaIdentidadEps) -> IdentidadEpsPreparada:
    """Prepara una identidad EPS deshabilitada en Keycloak QA de forma idempotente."""
    issuer, base_admin = _base_admin_realm()
    timeout = Timeout(settings.oidc_timeout, connect=settings.oidc_connect_timeout)
    try:
        with httpx.Client(timeout=timeout) as http:
            token = _token_servicio(http, issuer)
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

            existentes = _buscar_por_username(http, base_admin, headers, solicitud.nombre_usuario)
            if existentes:
                if len(existentes) == 1 and _coincide_solicitud(existentes[0], solicitud) and existentes[0].get("id"):
                    return IdentidadEpsPreparada(issuer=issuer, id_keycloak=str(existentes[0]["id"]))
                raise Conflicto(
                    "Ya existe una identidad en Keycloak con ese nombre de usuario que no corresponde a esta solicitud; requiere revisión de OTI."
                )

            cuerpo = {
                "username": solicitud.nombre_usuario,
                "email": solicitud.correo,
                "firstName": solicitud.nombres,
                "lastName": solicitud.apellidos,
                "enabled": False,
                "emailVerified": False,
                "attributes": {ATRIBUTO_ALTA: [solicitud.alta_id]},
            }
            try:
                creado = http.post(f"{base_admin}/users", json=cuerpo, headers=headers)
            except (httpx.HTTPError, TransportError):
                # Si el POST perdió la respuesta, volver a consultar antes de fallar.
                recuperados = _buscar_por_username(http, base_admin, headers, solicitud.nombre_usuario)
                if len(recuperados) == 1 and _coincide_solicitud(recuperados[0], solicitud) and recuperados[0].get("id"):
                    return IdentidadEpsPreparada(issuer=issuer, id_keycloak=str(recuperados[0]["id"]))
                raise ServicioNoDisponible("No se pudo confirmar la creación de la identidad en Keycloak.") from None

            if creado.status_code not in (201, 409):
                raise ServicioNoDisponible("El proveedor de identidad rechazó la preparación de la cuenta.")

            verificados = _buscar_por_username(http, base_admin, headers, solicitud.nombre_usuario)
            if len(verificados) == 1 and _coincide_solicitud(verificados[0], solicitud) and verificados[0].get("id"):
                return IdentidadEpsPreparada(issuer=issuer, id_keycloak=str(verificados[0]["id"]))
            if creado.status_code == 409:
                raise Conflicto(
                    "Ya existe una identidad en Keycloak con ese nombre de usuario o correo; requiere revisión de OTI."
                )
            raise ServicioNoDisponible(
                "Keycloak no conservó el marcador administrado de alta (yakukhipu_alta_eps_id); requiere revisión de OTI."
            )
    except (Conflicto, ServicioNoDisponible):
        raise
    except (httpx.HTTPError, TransportError, ValueError, KeyError, TypeError):
        raise ServicioNoDisponible("No se pudo completar la comunicación con Keycloak.") from None
