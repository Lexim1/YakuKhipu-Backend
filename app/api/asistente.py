"""Endpoints del asistente. Si el proveedor de IA falla, responden 503 y el resto del portal sigue funcionando."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errores import AccesoDenegado
from ..auth.sesion import actor_institucional, actor_sunass
from ..schemas.agente import PreguntaInstitucional, RespuestaChat
from ..schemas.comun import Actor
from ..modules import asistente

router = APIRouter(tags=["Asistente"])


@router.get('/api/agente/buscar', summary='Localizar expedientes y fuentes visibles, sin inferencia')
def buscar(q: str = Query(min_length=2,max_length=1000), limite: int = Query(default=5,ge=1,le=20),
           actor: Actor = Depends(actor_institucional), db: Session = Depends(get_db)):
    from ..modules.busqueda_agente import buscar as consultar
    return consultar(db,actor,q,limite)


@router.post("/api/agente/chat", response_model=RespuestaChat,
             summary="Asistente institucional (SUNASS y EPS): retirado por defecto hasta validar su calidad")
async def chat(datos: PreguntaInstitucional, actor: Actor = Depends(actor_institucional),
               db: Session = Depends(get_db)) -> RespuestaChat:
    return await asistente.responder(db, actor, datos.tramite_id, datos.pregunta, datos.conversacion_id)


@router.post("/api/publico/asistente/chat", include_in_schema=False)
def chat_publico():
    # Rechazar clientes antiguos antes de consultar datos o invocar al modelo.
    raise AccesoDenegado("El asistente no está disponible para ciudadanía.")
