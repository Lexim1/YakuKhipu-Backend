"""Inicio, consulta y cierre de sesiones persistentes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response, Request
from sqlalchemy.orm import Session
from urllib.parse import parse_qs
import logging

import httpx
import jwt
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from ..auth import oidc, sesion
from ..core.config import settings
from ..core.db import get_db
from ..core.errores import ErrorNegocio, ServicioNoDisponible
from ..models import Eps, Usuario
from ..schemas.salidas import Sesion

router = APIRouter(prefix="/api/sesion", tags=["Sesión"])
auth_router = APIRouter(prefix="/api/auth", tags=["OIDC"])
LOG = logging.getLogger("uvicorn.error")


@auth_router.get("/login")
def login_oidc(db: Session = Depends(get_db)):
    respuesta = RedirectResponse("/", status_code=303, headers={"Cache-Control":"no-store"})
    try:
        oidc.iniciar(db, respuesta)
    except ServicioNoDisponible:
        # Evita mostrar un JSON 503: vuelve al portal. El motivo no filtra datos y conserva el
        # valor «fallido» que ya interpreta el frontend.
        LOG.warning("Proveedor OIDC no disponible al iniciar el ingreso")
        respuesta.headers["location"] = "/?acceso=fallido&motivo=proveedor"
    return respuesta


@auth_router.get("/callback")
def callback_oidc(request: Request, state: str = "", code: str = "", db: Session = Depends(get_db)):
    respuesta = RedirectResponse("/", status_code=303, headers={"Cache-Control":"no-store",
                                                                "Referrer-Policy":"no-referrer"})
    respuesta.delete_cookie(oidc.TRANSACCION, path=oidc.CALLBACK, secure=True, httponly=True)
    try:
        usuario, issuer, sid = oidc.procesar(db, state, request.cookies.get(oidc.TRANSACCION, ""), code)
        sesion.cerrar(respuesta, request, db)
        sesion.abrir(respuesta, usuario, db, oidc_issuer=issuer, oidc_sid=sid)
    except ServicioNoDisponible:
        # Keycloak no respondió a tiempo: no significa que la cuenta o la clave sean incorrectas.
        db.rollback()
        LOG.warning("Proveedor OIDC no disponible al completar el ingreso")
        respuesta.headers["location"] = "/?acceso=fallido&motivo=proveedor"
    except ErrorNegocio:
        db.rollback()
        # El borde debe limitar la frecuencia. No registrar parámetros ni cookies.
        LOG.info("Ingreso OIDC rechazado")
        respuesta.headers["location"] = "/?acceso=fallido"
    else:
        if usuario.perfil == "eps":
            respuesta.headers["location"] = "/eps/tramites"
        elif usuario.rol_id == "administracion_ti":
            respuesta.headers["location"] = "/sunass/administracion-ti"
        else:
            respuesta.headers["location"] = "/sunass/expedientes"
    return respuesta


@auth_router.post("/backchannel-logout", status_code=204, include_in_schema=False)
async def salida_notificada(request: Request, db: Session = Depends(get_db)):
    invalida = JSONResponse({"error": "invalid_request"}, status_code=400)
    tipo = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if tipo != "application/x-www-form-urlencoded":
        return invalida
    cuerpo = bytearray()
    async for bloque in request.stream():
        if len(cuerpo) + len(bloque) > 8192:
            return Response(status_code=413)
        cuerpo.extend(bloque)
    try:
        valores = parse_qs(cuerpo.decode("ascii"), max_num_fields=8).get("logout_token", [])
        if len(valores) != 1:
            return invalida
        claims = await run_in_threadpool(oidc.comprobar_salida, valores[0])
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        return invalida
    await run_in_threadpool(sesion.revocar_oidc, db, claims["iss"], claims["sid"])
    return Response(status_code=204)


def _vista(db: Session, u: Usuario) -> dict:
    eps = db.get(Eps, u.eps_id) if u.eps_id else None
    permisos = sesion.cargar(db, u.rol_id)
    return {"rol_id": u.rol_id, "permisos": permisos, "usuario_id": u.id, "nombre": u.nombre_visible, "perfil": u.perfil,
            "eps_id": u.eps_id, "eps": eps.nombre if eps else None, "simulado": False,
            "asistente_habilitado": bool(settings.chat_enabled and settings.llm_enabled
                and u.perfil in ("sunass", "eps") and "agente.consultar" in permisos)}


@router.get("", response_model=Sesion, summary="Sesión actual")
def actual(respuesta: Response, u: Usuario = Depends(sesion.usuario_actual), db: Session = Depends(get_db)) -> dict:
    respuesta.headers["Cache-Control"] = "no-store"
    return _vista(db, u)


@router.delete("", summary="Cerrar sesión", status_code=204)
def salir(respuesta: Response, request: Request, db: Session = Depends(get_db)) -> Response:
    sesion.cerrar(respuesta,request,db)
    if settings.oidc_issuer:
        try:
            destino = oidc.destino_logout()
            if destino:
                respuesta.headers["X-Logout-URL"] = destino
        except (httpx.HTTPError, ErrorNegocio, ValueError, TypeError, KeyError):
            pass  # La sesión local ya quedó revocada.
    respuesta.status_code = 204
    return respuesta
