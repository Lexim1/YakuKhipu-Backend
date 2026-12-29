"""Endpoints técnicos exclusivos para el perfil Administración TI (OTI), sin acceso a expedientes."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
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


class AltaUsuarioEps(BaseModel):
    """Alta de cuenta EPS según contrato alta_eps_keycloak_qa.md (perfil/rol derivados en servidor)."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nombre_usuario: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$")
    correo: str = Field(min_length=5, max_length=180, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    nombres: str = Field(min_length=2, max_length=100)
    apellidos: str = Field(min_length=2, max_length=100)
    eps_id: str = Field(min_length=3, max_length=80)


class VinculoOidcManual(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    issuer: str = Field(min_length=10, max_length=300, pattern=r"^https://")
    subject: str = Field(min_length=3, max_length=255)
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


class ConciliarHuerfanosTi(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    motivo: str = Field(min_length=3, max_length=1000)
    eliminar: bool = False
    edad_minima_minutos: int = Field(default=30, ge=5, le=10080)
    limite: int = Field(default=500, ge=1, le=2000)


@router.get("/estado", summary="Salud técnica del servicio, colas, sesiones y calendario")
def estado(
    comprobar_externos: bool = Query(default=False),
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.estado(db, actor, comprobar_externos=comprobar_externos)


@router.post("/almacenamiento/conciliar-huerfanos", summary="Detectar o limpiar PDFs huérfanos en el bucket privado")
def conciliar_huerfanos(
    datos: ConciliarHuerfanosTi,
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.conciliar_huerfanos_pdf(
        db,
        actor,
        motivo=datos.motivo,
        eliminar=datos.eliminar,
        edad_minima_minutos=datos.edad_minima_minutos,
        limite=datos.limite,
    )


@router.get("/cola-pdf", summary="Cola técnica de procesamiento PDF/OCR paginada (sin contenido documental)")
def cola_pdf(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.listar_cola_pdf(db, actor, page=page, page_size=page_size)


@router.post("/cola-pdf/{recepcion_id}/reencolar", summary="Reencolar un trabajo PDF fallido reiniciando su ciclo")
def reencolar_pdf(
    recepcion_id: str,
    datos: MotivoTecnico,
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.reencolar_pdf(db, actor, recepcion_id, datos.motivo)


@router.delete("/cache-respuestas", summary="Limpiar caché técnico de respuestas con confirmación y auditoría")
def limpiar_cache(
    motivo: str = Query(min_length=3, max_length=1000),
    confirmar: bool = Query(default=False),
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.limpiar_cache_respuestas(db, actor, motivo, confirmar)


@router.get("/eps", summary="Catálogo operativo de EPS para asociar cuentas")
def listar_eps(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    items = servicio.listar_eps_disponibles(db, actor)
    return {"items": items, "total": len(items)}


@router.get("/usuarios", summary="Cuentas registradas del portal paginadas y su estado de acceso")
def listar_usuarios(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.listar_usuarios(db, actor, page=page, page_size=page_size)


@router.post("/usuarios/eps", status_code=201, summary="Registrar cuenta EPS pendiente y preparar identidad en Keycloak QA")
def alta_usuario_eps(
    datos: AltaUsuarioEps,
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.alta_usuario_eps(db, actor, datos.model_dump())


@router.post("/usuarios/{usuario_id}/vincular-oidc", summary="Registrar vínculo OIDC verificado para una cuenta pendiente")
def vincular_oidc(
    usuario_id: str,
    datos: VinculoOidcManual,
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.vincular_identidad_oidc(db, actor, usuario_id, datos.model_dump())


@router.patch("/usuarios/{usuario_id}", summary="Activar, desactivar o actualizar el rol operativo de una cuenta")
def actualizar_usuario(
    usuario_id: str,
    datos: ActualizarUsuarioTi,
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.actualizar_usuario(db, actor, usuario_id, datos.model_dump())


@router.get("/sesiones", summary="Sesiones activas del portal paginadas")
def listar_sesiones(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.listar_sesiones(db, actor, page=page, page_size=page_size)


@router.post("/sesiones/{sesion_id}/revocar", summary="Revocar inmediatamente una sesión activa")
def revocar_sesion(
    sesion_id: str,
    datos: MotivoTecnico,
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.revocar_sesion(db, actor, sesion_id, datos.motivo)


@router.get("/auditoria", summary="Bitácora paginada de operaciones técnicas de OTI (solo lectura)")
def listar_auditoria(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(actor_sunass),
    db: Session = Depends(get_db),
) -> dict:
    return servicio.listar_auditoria(db, actor, page=page, page_size=page_size)
