"""Registro operativo y publicación explícita; nunca publica durante una importación."""
import hashlib
import json
import re
import unicodedata
import uuid
from sqlalchemy import select,text
from sqlalchemy.exc import IntegrityError
from ..models import DocumentoRecibido,Documento,Publicacion,Eps,Tramite
from ..repositories import tramites as repo
from ..core.errores import DatosInvalidos,Conflicto
from ..core.config import settings
from .tramites import FINALES,PASOS,_nueva,_guardar,incorporar_en_tramite,recepcion_pendiente
from .publico import proyectar
from ..auth.permisos import exigir


def id_recepcion(usuario_id: str, clave: str) -> str:
    return 'sistema-doc:'+hashlib.sha256(f'{usuario_id}:{clave}'.encode()).hexdigest()[:32]


def normalizar_referencia(texto: str | None) -> str:
    """Normaliza símbolos ceremoniales (N°, N.°, Nro.) y puntuación para detectar referencias equivalentes."""
    if not texto:
        return ''
    sin_tildes = ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c))
    limpio = sin_tildes.casefold()
    limpio = re.sub(r'\b(?:n(?:ro|um|o)\.?(?=\s|\d|$)|n\.?\s*[°º])', ' ', limpio)
    limpio = re.sub(r'[^a-z0-9]+', ' ', limpio)
    return ' '.join(limpio.split())


def buscar_coincidencias_referencia(db, eps_id: str, referencia: str, *, procedimiento: str | None = None,
                                    excluir_tramite: str | None = None) -> list[dict]:
    objetivo = normalizar_referencia(referencia)
    if not objetivo:
        return []
    consulta = select(Tramite).where(Tramite.eps_id == eps_id)
    if procedimiento:
        consulta = consulta.where(Tramite.procedimiento == procedimiento)
    tramites = list(db.scalars(consulta))
    if not tramites:
        return []
    tids = [t.id for t in tramites if t.id != excluir_tramite]
    if not tids:
        return []
    por_id = {t.id: t for t in tramites}
    encontrados = {}
    for doc in db.scalars(select(Documento).where(Documento.tramite_id.in_(tids))):
        if normalizar_referencia(doc.referencia) == objetivo and doc.tramite_id not in encontrados:
            t = por_id[doc.tramite_id]
            encontrados[t.id] = {
                'tipo': 'referencia_expediente',
                'tramite_id': t.id,
                'procedimiento': t.procedimiento,
                'estado': t.estado,
                'titulo': t.titulo,
                'referencia': doc.referencia,
            }
    return list(encontrados.values())[:5]


def _datos_comparables(datos: dict) -> dict:
    copia = dict(datos)
    if settings.app_env == 'qa' or copia.get('simulado') is False:
        copia.pop('simulado', None)
    return copia


def verificar_idempotencia_recepcion(db, rid: str, payload: dict, sha256: str | None = None) -> dict | None:
    previa = db.get(DocumentoRecibido, rid)
    if not previa:
        return None
    if _datos_comparables(previa.datos) != _datos_comparables(payload):
        raise Conflicto('La clave de idempotencia ya corresponde a otro documento.')
    if sha256 is not None:
        from .archivos_pdf import huella_recepcion
        previa_sha = huella_recepcion(db, rid)
        if previa_sha and previa_sha != sha256:
            raise Conflicto('La clave de idempotencia ya corresponde a otro archivo PDF.')
    return {k: v for k, v in previa.datos.items() if k not in ('texto', 'simulado')}


def recibir_documento(db,actor,datos,hoy,clave,pdf=None):
    exigir(actor, "recepcion.gestionar")
    if datos['fecha_documento']>hoy: raise DatosInvalidos('La fecha del documento no puede ser futura.')
    if not db.scalars(repo.empresas_operativas().where(Eps.id == datos['eps_id'])).first():
        raise DatosInvalidos('La EPS indicada no existe en el catálogo operativo.')
    rid=id_recepcion(actor.usuario_id, clave)
    payload={k:v for k,v in datos.items() if k != 'simulado'}
    payload.update(fecha_documento=datos['fecha_documento'].isoformat(), id=rid, registrado_por=actor.usuario_id)
    if settings.app_env == 'qa':
        payload['simulado'] = True
    if pdf:
        payload["tiene_pdf"] = True
    serial=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    repetida = verificar_idempotencia_recepcion(db, rid, payload, pdf['sha256'] if pdf else None)
    if repetida is not None:
        return repetida
    digest=pdf["sha256"] if pdf else hashlib.sha256(serial.encode()).hexdigest()
    # Solo DML: conserva la procedencia de lo registrado manualmente.
    try:
        registrar_procedencia(db, rid, digest, serial)
        db.add(DocumentoRecibido(id=rid,datos=payload))
        if pdf:
            db.flush()
            db.execute(text("""INSERT INTO procesamiento_pdf (recepcion_id, clave, sha256, bytes)
                VALUES (:id,:clave,:sha256,:bytes)"""), {"id":rid, **pdf})
        db.commit()
    except IntegrityError:
        db.rollback()
        repetida = verificar_idempotencia_recepcion(db, rid, payload, pdf['sha256'] if pdf else None)
        if repetida is not None:
            if pdf:
                from .archivos_pdf import eliminar_objeto
                eliminar_objeto(pdf['clave'])
            return repetida
        raise
    return {k:v for k,v in payload.items() if k not in ('texto', 'simulado')}


def registrar_procedencia(db, rid, digest, serial):
    tipo = 'sintetico' if settings.app_env == 'qa' else 'sistema'
    db.execute(text("INSERT INTO fuente(id,source_type,source_file,source_hash) VALUES (:id,:tipo,'api/recepcion',:hash)"),
               {'id':rid,'tipo':tipo,'hash':digest})
    db.execute(text('INSERT INTO lote_importacion(id,manifiesto) VALUES (:id,CAST(:datos AS jsonb))'),{'id':rid,'datos':serial})
    db.execute(text('''INSERT INTO registro_fuente(canonical_id,fuente_id,source_record_id,source_hash,lote_id,datos)
        VALUES (:id,:id,:id,:hash,:id,CAST(:datos AS jsonb))'''),{'id':rid,'hash':digest,'datos':serial})


def registrar_expediente(db, actor, datos, hoy):
    exigir(actor, "recepcion.gestionar")
    recibido = recepcion_pendiente(db, actor, datos["documento_id"])
    fecha = datos["fecha_ingreso"]
    if fecha > hoy or fecha.isoformat() < recibido.datos["fecha_documento"]:
        raise DatosInvalidos("La fecha de ingreso debe estar entre la fecha del documento y hoy.")
    procedimiento = datos["procedimiento"]
    eps_id = recibido.datos["eps_id"]
    referencia = recibido.datos["referencia"]
    clave = json.dumps([eps_id, procedimiento, " ".join(referencia.casefold().split())], ensure_ascii=False)
    tid = f"{procedimiento}-MP-{hashlib.sha256(clave.encode()).hexdigest()[:16]}"
    if db.get(Tramite, tid):
        raise Conflicto("Ya se registró ese ingreso. Vincula el documento al expediente existente.")
    equivalentes = buscar_coincidencias_referencia(db, eps_id, referencia, procedimiento=procedimiento)
    if equivalentes:
        raise Conflicto("Ya existe un expediente con una referencia equivalente. Vincula el documento al expediente existente.",
                        coincidencias=equivalentes)
    payload = json.dumps({"canal": "mesa_de_partes_manual", "referencia": referencia,
                          "fecha_ingreso": fecha.isoformat(), "documento_id": recibido.id,
                          "registrado_por": actor.usuario_id}, ensure_ascii=False)
    tramite = Tramite(id=tid, procedimiento=procedimiento, eps_id=eps_id,
                      titulo=recibido.datos["titulo"], estado="en_evaluacion",
                      paso_actual=1, etapa=PASOS[procedimiento][0][0],
                      fecha_inicio=fecha, fecha_inicio_etapa=fecha,
                      responsable='Jefatura DRE', version=1,
                      simulado=bool(recibido.datos.get('simulado')), publicable=False)
    try:
        registrar_procedencia(db, tid, hashlib.sha256(payload.encode()).hexdigest(), payload)
        db.add(tramite)
        db.flush()
        incorporar_en_tramite(db, actor, recibido, tramite, "Registro de solicitud recibida", datos.get("asignado_a"), fecha)
    except IntegrityError as exc:
        db.rollback()
        raise Conflicto("El ingreso ya fue registrado o cambió. Actualiza la bandeja.") from exc
    return {"tramite_id": tramite.id, "version": tramite.version}


def revisar_visibilidad(db, actor, tramite_id, documento_id, datos, hoy):
    exigir(actor, 'recepcion.gestionar')
    t = repo.obtener_tramite(db, actor, tramite_id, bloquear=True)
    doc = repo.obtener_documento(db, actor, documento_id)
    if doc.tramite_id != t.id:
        raise DatosInvalidos('El documento pertenece a otro expediente.')
    if t.version != datos['version']:
        raise Conflicto('El expediente cambió. Actualiza antes de revisar la visibilidad.')
    if doc.visibilidad == 'publica':
        raise Conflicto('Revisa la publicación antes de cambiar un documento público.')
    if doc.visibilidad != datos['visibilidad']:
        doc.visibilidad = datos['visibilidad']
        _guardar(db, t, _nueva(t, actor, 'revisar_visibilidad',
            'Documento compartido con la EPS' if doc.visibilidad == 'partes' else 'Documento reservado al equipo SUNASS',
            {'documento_id': doc.id, 'detalle': datos['motivo'], 'fecha_acreditada': hoy}))
    return {'documento_id': doc.id, 'visibilidad': doc.visibilidad, 'version': t.version}


def publicar_decision(db,actor,tramite_id,datos,hoy):
    exigir(actor, "publicacion.gestionar")
    t=repo.obtener_tramite(db,actor,tramite_id,bloquear=True)
    if t.simulado:
        raise Conflicto('El expediente de QA o de muestra no admite publicación.')
    if t.version!=datos['version']: raise Conflicto('El expediente cambió. Actualiza antes de publicar.')
    if t.estado not in FINALES: raise Conflicto('La decisión debe estar registrada antes de publicarla.')
    selected=[]
    for did in dict.fromkeys(datos['documentos_publicos']):
        doc=repo.obtener_documento(db,actor,did)
        if doc.tramite_id!=t.id: raise DatosInvalidos('Un documento seleccionado pertenece a otro expediente.')
        if doc.simulado: raise Conflicto('Un documento de QA o de muestra no admite publicación.')
        selected.append(doc)
    # La selección explícita de SUNASS acredita la revisión de visibilidad.
    for doc in db.scalars(select(Documento).where(Documento.tramite_id==t.id)):
        if doc.visibilidad=='publica' and doc.id not in datos['documentos_publicos']: doc.visibilidad='interna'
    for doc in selected: doc.visibilidad='publica'
    pub=db.scalars(select(Publicacion).where(Publicacion.tramite_id==t.id)).first()
    if pub is None:
        pub=Publicacion(id='decision-'+hashlib.sha256(t.id.encode()).hexdigest()[:24],tramite_id=t.id)
        db.add(pub)
    pub.resumen={'id':pub.id,'eps':db.get(Eps,t.eps_id).nombre,'localidad':datos['localidad'],
        'procedimiento':t.procedimiento,'titulo':datos['titulo'],'resumen_ciudadano':datos['resumen_ciudadano'],
        'estado_publico':'decision_publicada','fecha_actualizacion':hoy.isoformat(),
        'documentos':[{'id':d.id,'titulo':d.titulo} for d in selected]}
    pub.ficha=None
    pub.publicada=True
    t.publicable=True
    act=_nueva(t,actor,'publicar','SUNASS publica una decisión revisada',{'documento_id':selected[0].id,'fecha_acreditada':hoy})
    _guardar(db,t,act)
    return proyectar(pub)


def retirar_publicacion(db,actor,tramite_id):
    exigir(actor, "publicacion.gestionar")
    t=repo.obtener_tramite(db,actor,tramite_id,bloquear=True)
    pub=db.scalars(select(Publicacion).where(Publicacion.tramite_id==t.id)).first()
    if pub: pub.publicada=False
    t.publicable=False
    _guardar(db,t,_nueva(t,actor,'retirar_publicacion','SUNASS retira la publicación',{}))
