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
from uuid import UUID

import httpx
from httpx import Timeout, TransportError

from ..core.config import settings
from ..core.errores import Conflicto, ServicioNoDisponible

ATRIBUTO_ALTA = "yakukhipu_alta_eps_id"
ISSUER_QA = "https://yakukhipu-qa-acceso.onrender.com/realms/yakukhipu-qa"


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
    cliente = settings.keycloak_altas_client_id.strip()
    return bool(
        settings.app_env == "qa"
        and settings.oidc_provider == "keycloak"
        and settings.oidc_issuer == ISSUER_QA
        and settings.oidc_client_id.strip()
        and cliente
        and cliente != settings.oidc_client_id.strip()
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
            "client_id": settings.keycloak_altas_client_id.strip(),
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
        params={"username": nombre_usuario, "exact": "true", "briefRepresentation": "false", "max": 2},
        headers=headers,
    )
    if resp.status_code != 200:
        raise ServicioNoDisponible("No se pudo consultar el estado de la identidad en Keycloak.")
    filas = resp.json()
    return [u for u in filas if isinstance(u, dict) and u.get("username") == nombre_usuario]


def _misma_alta(usuario_kc: dict, *, alta_id: str, nombre_usuario: str, correo: str) -> bool:
    email = usuario_kc.get("email")
    attrs = usuario_kc.get("attributes")
    if (usuario_kc.get("username") != nombre_usuario or not isinstance(email, str)
            or email.casefold() != correo.casefold() or not isinstance(attrs, dict)):
        return False
    return attrs.get(ATRIBUTO_ALTA) == [alta_id]


def _coincide_solicitud(usuario_kc: dict, solicitud: AltaIdentidadEps) -> bool:
    return usuario_kc.get("enabled") is False and _misma_alta(
        usuario_kc, alta_id=solicitud.alta_id, nombre_usuario=solicitud.nombre_usuario, correo=solicitud.correo,
    )


def preparar_identidad_eps(solicitud: AltaIdentidadEps) -> IdentidadEpsPreparada:
    """Prepara una identidad EPS deshabilitada en Keycloak QA de forma idempotente."""
    issuer, base_admin = _base_admin_realm()
    timeout = Timeout(settings.oidc_timeout, connect=settings.oidc_connect_timeout)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as http:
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


def comprobar_identidad_habilitada(
    *, issuer: str, subject: str, alta_id: str, nombre_usuario: str, correo: str,
) -> None:
    """Comprueba la identidad de un alta EPS antes de activar la cuenta del portal."""
    issuer_qa, base_admin = _base_admin_realm()
    if issuer != issuer_qa:
        raise Conflicto("El vínculo OIDC de esta cuenta no corresponde a Keycloak QA.")
    try:
        id_keycloak = str(UUID(subject))
    except (ValueError, AttributeError, TypeError):
        raise Conflicto("El vínculo de esta cuenta no identifica un usuario de Keycloak QA.") from None

    timeout = Timeout(settings.oidc_timeout, connect=settings.oidc_connect_timeout)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as http:
            token = _token_servicio(http, issuer_qa)
            resp = http.get(f"{base_admin}/users/{id_keycloak}", headers={"Authorization": f"Bearer {token}"})
            if resp.status_code == 404:
                raise Conflicto("La identidad vinculada ya no existe en Keycloak QA.")
            if resp.status_code != 200:
                raise ServicioNoDisponible("No se pudo comprobar la identidad antes de activar la cuenta.")
            identidad = resp.json()
    except (httpx.HTTPError, ValueError, TypeError):
        raise ServicioNoDisponible("No se pudo comprobar la identidad antes de activar la cuenta.") from None

    if (not isinstance(identidad, dict) or identidad.get("id") != id_keycloak
            or not _misma_alta(identidad, alta_id=alta_id, nombre_usuario=nombre_usuario, correo=correo)):
        raise Conflicto("La identidad vinculada no coincide con el alta EPS. Requiere revisión de OTI.")
    if identidad.get("enabled") is not True:
        raise Conflicto("Habilita primero la identidad en Keycloak y luego activa la cuenta en el portal.")
