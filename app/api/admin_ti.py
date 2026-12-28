"""Endpoints técnicos exclusivos para el perfil Administrador TI (sin acceso a expedientes)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from ..auth.sesion import actor_sunass
from ..core.db import get_db
from ..modules import admin_ti as servicio
from ..schemas.comun import Actor

router = APIRouter(prefix="/api/admin-ti", tags=["Administración TI"])


class MotivoTecnico(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    motivo: str = Field(min_length=3, max_length=1000)


class ActualizarUsuarioTi(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    activo: bool | None = None
    rol_id: Literal["analista_srt", "coordinacion_dre", "jefatura_dre", "administracion_ti", "eps"] | None = None
    motivo: str = Field(min_length=3, max_length=1000)

    @model_validator(mode="after")
    def al_menos_un_cambio(self):
        if self.activo is None and self.rol_id is None:
            raise ValueError("Indica si deseas cambiar el estado activo o el rol de la cuenta.")
        return self


@router.get("/estado", summary="Salud técnica del servicio, colas, sesiones y calendario")
def estado(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    return servicio.estado(db, actor)


@router.get("/cola-pdf", summary="Cola técnica de procesamiento PDF/OCR (sin contenido documental)")
def cola_pdf(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    items = servicio.listar_cola_pdf(db, actor)
    return {"items": items, "total": len(items)}


@router.post("/cola-pdf/{recepcion_id}/reencolar", summary="Reencolar un trabajo PDF fallido para reintento del worker")
def reencolar_pdf(recepcion_id: str, datos: MotivoTecnico, actor: Actor = Depends(actor_sunass),
                  db: Session = Depends(get_db)) -> dict:
    return servicio.reencolar_pdf(db, actor, recepcion_id, datos.motivo)


@router.delete("/cache-respuestas", summary="Limpiar caché técnico de respuestas del asistente")
def limpiar_cache(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    return servicio.limpiar_cache_respuestas(db, actor)


@router.get("/usuarios", summary="Cuentas registradas del portal y su estado de acceso")
def listar_usuarios(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    items = servicio.listar_usuarios(db, actor)
    return {"items": items, "total": len(items)}


@router.patch("/usuarios/{usuario_id}", summary="Activar, desactivar o actualizar el rol operativo de una cuenta")
def actualizar_usuario(usuario_id: str, datos: ActualizarUsuarioTi, actor: Actor = Depends(actor_sunass),
                       db: Session = Depends(get_db)) -> dict:
    return servicio.actualizar_usuario(db, actor, usuario_id, datos.model_dump())


@router.get("/sesiones", summary="Sesiones activas del portal")
def listar_sesiones(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    items = servicio.listar_sesiones(db, actor)
    return {"items": items, "total": len(items)}


@router.post("/sesiones/{sesion_id}/revocar", summary="Revocar inmediatamente una sesión activa")
def revocar_sesion(sesion_id: str, datos: MotivoTecnico, actor: Actor = Depends(actor_sunass),
                   db: Session = Depends(get_db)) -> dict:
    return servicio.revocar_sesion(db, actor, sesion_id, datos.motivo)
