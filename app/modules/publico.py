"""Consulta ciudadana: solo la proyección pública de cada caso habilitado."""
from __future__ import annotations

import unicodedata

from sqlalchemy import select,text
from sqlalchemy.orm import Session

from ..models import Documento, Publicacion, Tramite
from ..repositories import tramites as repo
from ..schemas.salidas import DecisionPublica


def proyectar(pub: Publicacion) -> dict:
    return DecisionPublica.model_validate({**pub.resumen,**(pub.ficha or {})}).model_dump(mode='json')


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _publicadas(db: Session) -> list[Publicacion]:
    consulta = (select(Publicacion).join(Tramite, Tramite.id == Publicacion.tramite_id)
                .where(Publicacion.publicada.is_(True), Tramite.publicable.is_(True),
                       text('tramite.id IN (SELECT canonical_id FROM registro_fuente WHERE presente)')).order_by(Publicacion.id))
    publicaciones = []
    for pub in db.scalars(consulta):
        tramite = db.get(Tramite, pub.tramite_id)
        if tramite and tramite.procedimiento in repo.PROCEDIMIENTOS and repo.publicacion_operativa(pub, tramite):
            publicaciones.append(pub)
    return publicaciones


def buscar(db: Session, q: str | None, eps_id: str | None, localidad: str | None, page: int, page_size: int) -> dict:
    items = []
    for pub in _publicadas(db):
        r = proyectar(pub)
        if q and _norm(q) not in _norm(f"{r['eps']} {r['localidad']} {r['titulo']}"):
            continue
        if eps_id and db.get(Tramite, pub.tramite_id).eps_id != eps_id:
            continue
        if localidad and _norm(localidad) not in _norm(r["localidad"]):
            continue
        items.append((pub.tramite_id, r))
    inicio = (page - 1) * page_size
    pagina = items[inicio:inicio + page_size]
    ids = {doc['id'] for _, decision in pagina for doc in decision['documentos']}
    autorizados = set()
    if ids:
        consulta = select(Documento).where(Documento.id.in_(ids), Documento.visibilidad == 'publica',
            Documento.simulado.is_(False),
            text('documento.id IN (SELECT canonical_id FROM registro_fuente WHERE presente)'))
        autorizados = {(doc.tramite_id, doc.id) for doc in db.scalars(consulta)}
    for tramite_id, decision in pagina:
        decision['documentos'] = [doc for doc in decision['documentos'] if (tramite_id, doc['id']) in autorizados]
    return {"items": [decision for _, decision in pagina], "total": len(items), "page": page, "page_size": page_size}


def ficha(db: Session, caso_id: str) -> dict:
    pub = repo.publicacion(db, caso_id)
    from ..schemas.salidas import FichaDecisionPublica
    from ..auth.sesion import ACTOR_PUBLICO
    from .documentos import enlace
    proyeccion = FichaDecisionPublica.model_validate({**pub.resumen,**(pub.ficha or {})})
    salida = proyeccion.model_dump(mode='json')
    for campo in ('solicitado', 'autorizado', 'ejecutado', 'consulta'):
        dato = salida[campo]
        if dato and dato.get('simulado') is True:
            salida[campo] = None
    salida['impacto'] = [dato for dato in salida['impacto']
                        if dato.get('simulado') is not True and dato.get('condicion') != 'simulado']
    documentos=repo.documentos_visibles(db,ACTOR_PUBLICO,pub.tramite_id)
    salida['documentos']=[{'id':d.id,'titulo':d.titulo} for d in documentos]
    salida['fuentes']=[{'id':d.id,'titulo':d.titulo,'pagina':None,'articulo':None,'enlace':enlace(d.id,None,True)} for d in documentos]
    return salida


def cifras(db: Session) -> list[dict]:
    casos=[proyectar(p) for p in _publicadas(db)]
    return [{'concepto':'Decisiones publicadas','valor':len(casos),'fuente':'Publicaciones habilitadas en el portal'},
            *[{'concepto':proc,'valor':sum(r['procedimiento']==proc for r in casos),'fuente':'Publicaciones habilitadas en el portal'} for proc in ('CPI','UFI','RP')]]
