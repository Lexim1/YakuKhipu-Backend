"""Vista SUNASS: expedientes, flujo, eventos, acciones, recepción y alertas."""
from __future__ import annotations

from datetime import date
from collections import Counter
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.db import get_db
from ..auth.sesion import actor_institucional, actor_sunass
from ..repositories import tramites as repo
from ..models import Documento, Eps, Usuario
from ..schemas.comun import Actor
from ..schemas.comun import ListaPaginada
from ..schemas.salidas import ResumenTramite,Expediente,Accion,PublicarDecision,NuevaRecepcion,DecisionPublica
from ..schemas.salidas import Evento,Recepcion,Flujo,Alerta
from ..schemas.tramite import (
    AnulacionDocumento,
    AnulacionTramite,
    ConfirmarVinculo,
    DescarteRecepcion,
    EdicionDocumento,
    EdicionRecepcion,
    EdicionTramite,
    Incorporacion,
    NuevaActuacion,
    NuevoExpedienteRecepcion,
    RevisionVisibilidad,
)
from ..modules import tramites as servicio
from ..modules.datos import contexto
from ..auth.permisos import exigir

router = APIRouter(prefix="/api", tags=["SUNASS"])


class RevisionPropuesta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str = Field(pattern="^(aceptada|rechazada)$")
    motivo: str = Field(min_length=3, max_length=1000)


@router.get('/tramites/{tramite_id}/contexto', summary='Inversiones, fondos, finanzas y metas con procedencia')
def datos_contexto(tramite_id: str, actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    exigir(actor, 'ficha360.consultar')
    return contexto(db, repo.obtener_tramite(db, actor, tramite_id))


@router.get("/tramites", response_model=ListaPaginada[ResumenTramite], summary="Expedientes visibles para SUNASS")
def listar(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    items = [servicio.resumen(db, t, settings.hoy()) for t in repo.listar_tramites(db, actor)]
    return {"items": items, "total": len(items)}


@router.get("/tramites/{tramite_id}", response_model=Expediente, summary="Ficha interna con responsable, etapa y plazos")
def detalle(tramite_id: str, actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    return servicio.expediente(db, repo.obtener_tramite(db, actor, tramite_id), settings.hoy())


@router.get("/tramites/{tramite_id}/propuestas", summary="Propuestas automáticas para revisión SUNASS")
def propuestas(tramite_id: str, actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    from ..modules import propuestas as servicio_propuestas
    items = servicio_propuestas.listar(db, actor, tramite_id)
    return {"items": items, "total":len(items)}


@router.post("/tramites/{tramite_id}/propuestas/{documento_id}/revision",
             summary="Aceptar o rechazar una propuesta sin alterar el procedimiento")
def revisar_propuesta(tramite_id: str, documento_id: str, datos: RevisionPropuesta,
                     actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    from ..modules import propuestas as servicio_propuestas
    estado = servicio_propuestas.revisar(db, actor, tramite_id, documento_id, datos.decision, datos.motivo)
    return {"documento_id": documento_id, "estado": estado}


@router.get("/tramites/{tramite_id}/flujo", response_model=Flujo, summary="Pasos del proceso con su estado")
def flujo(tramite_id: str, actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    return servicio.expediente(db, repo.obtener_tramite(db, actor, tramite_id), settings.hoy())["flujo"]


@router.get("/tramites/{tramite_id}/eventos", response_model=ListaPaginada[Evento], summary="Historial autorizado")
def eventos(tramite_id: str, actor: Actor = Depends(actor_institucional), db: Session = Depends(get_db)) -> dict:
    exigir(actor, "trazabilidad.consultar")
    items = servicio.eventos(db, repo.obtener_tramite(db, actor, tramite_id))
    if actor.perfil == "eps":  # la EPS no ve las notas internas ni documentos anulados
        visibles = set(db.scalars(select(Documento.id).where(
            Documento.tramite_id == tramite_id,
            Documento.visibilidad.in_(repo.VISIBLES['eps']),
            Documento.estado_validacion.notin_(repo.ESTADOS_DOC_ANULADO),
        )))
        items = [e for e in items if e.get('documento_id') in visibles]
        items = [{k: v for k, v in e.items() if k != "detalle"} for e in items]
    return {"items": items, "total": len(items)}


@router.get("/tramites/{tramite_id}/acciones", response_model=ListaPaginada[Accion], summary="Acciones permitidas al usuario actual")
def acciones(tramite_id: str, actor: Actor = Depends(actor_institucional), db: Session = Depends(get_db)) -> dict:
    items = servicio.acciones(db, actor, repo.obtener_tramite(db, actor, tramite_id))
    return {"items": items, "total": len(items)}


@router.post("/tramites/{tramite_id}/eventos", response_model=Expediente, summary="Registrar una actuación y aplicar la transición")
def registrar(tramite_id: str, datos: NuevaActuacion, actor: Actor = Depends(actor_sunass),
              db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None, max_length=80)) -> dict:
    return servicio.registrar(db, actor, tramite_id, datos.model_dump(), idempotency_key, settings.hoy())


@router.post("/tramites/{tramite_id}/vinculos", summary="Confirmar el vínculo que propuso el agente")
def confirmar_vinculo(tramite_id: str, datos: ConfirmarVinculo, actor: Actor = Depends(actor_sunass),
                      db: Session = Depends(get_db)) -> dict:
    return servicio.registrar(db, actor, tramite_id, {"tipo": "confirmar_vinculo", "documento_id": datos.documento, "version":datos.version},
                              None, settings.hoy())


@router.patch("/tramites/{tramite_id}", response_model=Expediente,
              summary="Corregir metadatos de un expediente abierto (solo Jefatura DRE)")
def editar_tramite(tramite_id: str, datos: EdicionTramite, actor: Actor = Depends(actor_sunass),
                   db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import editar_tramite as editar
    return editar(db, actor, tramite_id, datos.model_dump(), settings.hoy())


@router.post("/tramites/{tramite_id}/anular-registro",
             summary="Anular lógicamente un expediente creado por error (solo Jefatura DRE)")
def anular_tramite(tramite_id: str, datos: AnulacionTramite, actor: Actor = Depends(actor_sunass),
                   db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import anular_tramite_error
    return anular_tramite_error(db, actor, tramite_id, datos.model_dump(), settings.hoy())


@router.get("/recepcion", response_model=ListaPaginada[Recepcion], summary="Documentos recibidos por incorporar")
def recepcion(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    exigir(actor, "recepcion.gestionar")
    items = servicio.listar_recepcion(db)
    return {"items": items, "total": len(items)}


@router.get("/recepcion/catalogos", summary="EPS y analistas activos para recibir y derivar documentos")
def catalogos_recepcion(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    exigir(actor, "recepcion.gestionar")
    eps = db.scalars(repo.empresas_operativas().order_by(Eps.nombre, Eps.id))
    usuarios_eps = Counter(db.scalars(select(Usuario.eps_id).where(
        Usuario.perfil == "eps", Usuario.activo.is_(True))))
    empresas = [{"id": e.id, "nombre": e.nombre, "usuarios_activos": usuarios_eps[e.id]} for e in eps]
    analistas = []
    if "asignacion.gestionar" in actor.permisos:
        from ..modules.carga_analistas import consultar
        analistas = consultar(db,actor)
    return {"empresas": empresas, "analistas": analistas}


@router.post("/recepcion/expedientes", status_code=201, summary="Registrar ingreso manual y derivar a un analista")
def crear_expediente(datos: NuevoExpedienteRecepcion, actor: Actor = Depends(actor_sunass),
                    db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import registrar_expediente
    return registrar_expediente(db, actor, datos.model_dump(), settings.hoy())


@router.get("/recepcion/destinos", summary="Expedientes abiertos habilitados para incorporar documentos")
def destinos_recepcion(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    from ..models import Eps
    exigir(actor, "recepcion.gestionar")
    expedientes = [t for t in repo.listar_tramites(db, actor) if t.estado not in servicio.FINALES]
    nombres = dict(db.execute(select(Eps.id, Eps.nombre).where(Eps.id.in_({t.eps_id for t in expedientes}))).all())
    return {"items": [{"id": t.id, "titulo": t.titulo, "eps_id": t.eps_id, "eps": nombres[t.eps_id],
                       "version": t.version} for t in expedientes]}


async def validar_campos_pdf(request: Request) -> None:
    from ..core.errores import DatosInvalidos
    if "simulado" in await request.form():
        raise DatosInvalidos("El formulario contiene un campo de recepción retirado.")


@router.post("/recepcion/pdf", status_code=202, summary="Recibir y encolar un PDF",
             dependencies=[Depends(validar_campos_pdf)])
def recibir_pdf(titulo: str = Form(min_length=3,max_length=200), referencia: str = Form(min_length=2,max_length=120),
                fecha_documento: date = Form(), eps_id: str = Form(min_length=3,max_length=80),
                confirmar_duplicado: bool = Form(default=False),
                archivo: UploadFile = File(),
                idempotency_key: str | None = Header(default=None, min_length=3, max_length=80),
                actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)):
    from ..core.errores import Conflicto, DatosInvalidos
    from ..modules import archivos_pdf
    from ..modules.operaciones import id_recepcion, recibir_documento, verificar_idempotencia_recepcion
    exigir(actor, "recepcion.gestionar")
    if not db.scalars(repo.empresas_operativas().where(Eps.id == eps_id)).first() or fecha_documento > settings.hoy() or len(titulo.strip()) < 3 or len(referencia.strip()) < 2:
        raise DatosInvalidos("Revisa la EPS, el título, la referencia y la fecha del documento.")
    info = archivos_pdf.inspeccionar(archivo.file)
    datos = dict(titulo=titulo.strip(), referencia=referencia.strip(), fecha_documento=fecha_documento,
                 eps_id=eps_id, texto="")
    clave = idempotency_key or uuid4().hex
    if idempotency_key:
        rid = id_recepcion(actor.usuario_id, clave)
        payload = {**datos, "fecha_documento": fecha_documento.isoformat(), "id": rid,
                   "registrado_por": actor.usuario_id, "tiene_pdf": True}
        if settings.app_env == "qa":
            payload["simulado"] = True
        repetida = verificar_idempotencia_recepcion(db, rid, payload, info["sha256"])
        if repetida is not None:
            trabajo = archivos_pdf.estado(db, rid) or {"estado": "pendiente", "error": None, "paginas": None}
            return {**repetida, "procesamiento_pdf": trabajo}
    coincidencias = archivos_pdf.duplicados_sha256(db, info["sha256"], eps_id)
    if coincidencias and not confirmar_duplicado:
        raise Conflicto(
            "Ya existe un PDF idéntico cargado para esta EPS. Revisa las coincidencias o confirma el reenvío si corresponde a otro trámite.",
            coincidencias=coincidencias,
        )
    pdf = archivos_pdf.almacenar(archivo.file)
    try:
        recibido = recibir_documento(db, actor, datos, settings.hoy(), clave, pdf=pdf)
    except Exception:
        archivos_pdf.eliminar_objeto(pdf["clave"])
        raise
    trabajo = archivos_pdf.estado(db, recibido["id"]) or {"estado": "pendiente", "error": None, "paginas": None}
    return {**recibido, "procesamiento_pdf": trabajo}


@router.post('/recepcion',status_code=201,response_model=Recepcion,summary='Registrar metadatos y texto recibido por Mesa de Partes')
def recibir(datos: NuevaRecepcion, actor: Actor = Depends(actor_sunass),db: Session = Depends(get_db),
            idempotency_key: str=Header(min_length=3,max_length=80)) -> dict:
    from ..modules.operaciones import recibir_documento
    return recibir_documento(db,actor,datos.model_dump(),settings.hoy(),idempotency_key)


@router.patch('/recepcion/{documento_id}', summary='Corregir metadatos de un documento pendiente en recepción')
def editar_recepcion(documento_id: str, datos: EdicionRecepcion, actor: Actor = Depends(actor_sunass),
                     db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import editar_recepcion as editar
    return editar(db, actor, documento_id, datos.model_dump(), settings.hoy())


@router.post('/recepcion/{documento_id}/descartar',
             summary='Descartar lógicamente un documento subido por error antes de incorporarlo')
def descartar_recepcion(documento_id: str, datos: DescarteRecepcion, actor: Actor = Depends(actor_sunass),
                        db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import descartar_recepcion as descartar
    return descartar(db, actor, documento_id, datos.model_dump())


@router.put('/tramites/{tramite_id}/publicacion',response_model=DecisionPublica,summary='Publicar una decisión y sus documentos revisados')
def publicar(tramite_id: str,datos: PublicarDecision,actor: Actor=Depends(actor_sunass),db: Session=Depends(get_db)) -> dict:
    from ..modules.operaciones import publicar_decision
    return publicar_decision(db,actor,tramite_id,datos.model_dump(),settings.hoy())


@router.delete('/tramites/{tramite_id}/publicacion',status_code=204,summary='Retirar una decisión de la consulta pública')
def retirar(tramite_id: str, version: int | None = Query(default=None, ge=1),
            actor: Actor=Depends(actor_sunass),db: Session=Depends(get_db)) -> None:
    from ..modules.operaciones import retirar_publicacion
    retirar_publicacion(db,actor,tramite_id,version=version)


@router.get('/tramites/{tramite_id}/plazos',summary='Plazos con regla, fuente y estado de validación')
def plazos(tramite_id: str,actor: Actor=Depends(actor_institucional),db: Session=Depends(get_db)) -> list[dict]:
    from ..modules.fuentes import FuentesBD
    repo.obtener_tramite(db,actor,tramite_id)
    return FuentesBD(db).consultar_plazo(actor,tramite_id)


from datetime import date
from pydantic import BaseModel,ConfigDict,Field


class AcreditarPlazo(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    regla_id:str=Field(min_length=3,max_length=100)
    documento_id:str=Field(min_length=3,max_length=120)
    fecha_evento:date
    dias:int|None=Field(default=None,ge=1,le=120)
    sustento_condicion:str|None=Field(default=None,min_length=10,max_length=1000)
    version:int=Field(ge=1)


@router.post('/tramites/{tramite_id}/plazos',summary='Acreditar el hecho inicial con una regla RGT versionada')
def acreditar_plazo(tramite_id:str,datos:AcreditarPlazo,actor:Actor=Depends(actor_sunass),db:Session=Depends(get_db)):
    from ..modules.registro_plazos import registrar
    return registrar(db,actor,tramite_id,datos.model_dump(),settings.hoy())


from typing import Literal


class ExcepcionPlazo(BaseModel):
    model_config=ConfigDict(extra='forbid')
    tipo:Literal['suspension','prorroga']
    documento_id:str=Field(min_length=3,max_length=120)
    inicio:date|None=None
    fin:date|None=None
    fecha_solicitud:date|None=None
    fecha_notificacion:date|None=None
    dias:int|None=Field(default=None,ge=1,le=120)
    version:int=Field(ge=1)


@router.post('/tramites/{tramite_id}/plazos/{plazo_id}/excepciones',summary='Registrar suspensión o prórroga con sustento documental')
def excepcion_plazo(tramite_id:str,plazo_id:str,datos:ExcepcionPlazo,actor:Actor=Depends(actor_sunass),db:Session=Depends(get_db)):
    from ..modules.registro_plazos import excepcion
    return excepcion(db,actor,tramite_id,plazo_id,datos.model_dump(),settings.hoy())


@router.get('/tramites/{tramite_id}/documentos',summary='Documentos visibles para la persona autenticada')
def documentos(tramite_id: str,actor: Actor=Depends(actor_institucional),db: Session=Depends(get_db)) -> dict:
    from ..modules.documentos import pdf_disponible
    repo.obtener_tramite(db,actor,tramite_id)
    rows=repo.documentos_visibles(db,actor,tramite_id)
    items=[{'id':d.id,'titulo':d.titulo,'referencia':d.referencia,'paginas':d.paginas,'visibilidad':d.visibilidad,
            'estado_validacion':d.estado_validacion,'reemplazado_por':getattr(d,'reemplazado_por',None),
            'pdf_disponible': d.archivo == 'bucket:original' or pdf_disponible(d)} for d in rows]
    return {'items':items,'total':len(items)}


@router.put('/tramites/{tramite_id}/documentos/{documento_id}/visibilidad',
            summary='Revisar el acceso de la EPS a un documento sin publicarlo')
def revisar_visibilidad(tramite_id: str, documento_id: str, datos: RevisionVisibilidad,
                        actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import revisar_visibilidad as revisar
    return revisar(db, actor, tramite_id, documento_id, datos.model_dump(), settings.hoy())


@router.patch('/tramites/{tramite_id}/documentos/{documento_id}',
              summary='Corregir título o referencia de un documento incorporado (solo Jefatura DRE)')
def editar_documento(tramite_id: str, documento_id: str, datos: EdicionDocumento,
                     actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import editar_documento as editar
    return editar(db, actor, tramite_id, documento_id, datos.model_dump(), settings.hoy())


@router.post('/tramites/{tramite_id}/documentos/{documento_id}/anular',
             summary='Anular o marcar como reemplazado un documento incorporado por error (solo Jefatura DRE)')
def anular_documento(tramite_id: str, documento_id: str, datos: AnulacionDocumento,
                     actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    from ..modules.operaciones import anular_documento as anular
    return anular(db, actor, tramite_id, documento_id, datos.model_dump(), settings.hoy())


@router.post("/recepcion/incorporaciones", status_code=204, summary="Incorporar un documento a un expediente")
def incorporar(datos: Incorporacion, actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> None:
    servicio.incorporar(db, actor, datos.model_dump(), settings.hoy())


@router.get("/alertas", response_model=ListaPaginada[Alerta], summary="Alertas de plazo y de documentos")
def alertas(actor: Actor = Depends(actor_sunass), db: Session = Depends(get_db)) -> dict:
    exigir(actor, "alerta.consultar")
    items = servicio.listar_alertas(db, settings.hoy(), actor)
    return {"items": items, "total": len(items)}
