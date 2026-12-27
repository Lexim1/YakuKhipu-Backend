"""Registro operativo y publicación explícita; nunca publica durante una importación."""
import copy
import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from sqlalchemy import select,text
from sqlalchemy.exc import IntegrityError
from ..models import Alerta, DocumentoRecibido, Documento, Publicacion, Eps, Tramite
from ..models.seguridad import Asignacion
from ..repositories import tramites as repo
from ..core.errores import DatosInvalidos, Conflicto
from ..core.config import settings
from .tramites import FINALES, PASOS, _nueva, _guardar, expediente, incorporar_en_tramite, recepcion_pendiente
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
    consulta = select(Tramite).where(Tramite.eps_id == eps_id, Tramite.anulado_por_error.is_(False))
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
    for doc in db.scalars(select(Documento).where(
        Documento.tramite_id.in_(tids),
        Documento.estado_validacion.notin_(repo.ESTADOS_DOC_ANULADO),
    )):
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
    if doc.estado_validacion in repo.ESTADOS_DOC_ANULADO:
        raise Conflicto('Un documento anulado o reemplazado no puede compartirse con la EPS.')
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
    if t.anulado_por_error:
        raise Conflicto('Un expediente anulado por error no admite publicación.')
    if t.simulado:
        raise Conflicto('El expediente de QA o de muestra no admite publicación.')
    if t.version!=datos['version']: raise Conflicto('El expediente cambió. Actualiza antes de publicar.')
    if t.estado not in FINALES: raise Conflicto('La decisión debe estar registrada antes de publicarla.')
    selected=[]
    for did in dict.fromkeys(datos['documentos_publicos']):
        doc=repo.obtener_documento(db,actor,did)
        if doc.tramite_id!=t.id: raise DatosInvalidos('Un documento seleccionado pertenece a otro expediente.')
        if doc.simulado: raise Conflicto('Un documento de QA o de muestra no admite publicación.')
        if doc.estado_validacion in repo.ESTADOS_DOC_ANULADO:
            raise DatosInvalidos('Un documento anulado o reemplazado no puede publicarse.')
        selected.append(doc)
    # La selección explícita de SUNASS acredita la revisión de visibilidad.
    # Quitar de consulta ciudadana conserva el acceso de partes de la EPS.
    for doc in db.scalars(select(Documento).where(Documento.tramite_id==t.id)):
        if doc.visibilidad=='publica' and doc.id not in datos['documentos_publicos']: doc.visibilidad='partes'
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


def retirar_publicacion(db,actor,tramite_id,version=None):
    exigir(actor, "publicacion.gestionar")
    t=repo.obtener_tramite(db,actor,tramite_id,bloquear=True)
    if version is not None and t.version != version:
        raise Conflicto('El expediente cambió. Actualiza antes de retirar la publicación.')
    pub=db.scalars(select(Publicacion).where(Publicacion.tramite_id==t.id)).first()
    if pub: pub.publicada=False
    t.publicable=False
    _guardar(db,t,_nueva(t,actor,'retirar_publicacion','SUNASS retira la publicación',{}))


def editar_recepcion(db, actor, documento_id, datos, hoy):
    recibido = recepcion_pendiente(db, actor, documento_id)
    if datos.get('fecha_documento') and datos['fecha_documento'] > hoy:
        raise DatosInvalidos('La fecha del documento no puede ser futura.')
    if datos.get('eps_id') and not db.scalars(repo.empresas_operativas().where(Eps.id == datos['eps_id'])).first():
        raise DatosInvalidos('La EPS indicada no existe en el catálogo operativo.')
    actual = copy.deepcopy(recibido.datos)
    antes, despues = {}, {}
    for campo in ('titulo', 'referencia', 'fecha_documento', 'eps_id'):
        valor = datos.get(campo)
        if valor is None:
            continue
        nuevo = valor.isoformat() if campo == 'fecha_documento' else valor
        if actual.get(campo) != nuevo:
            antes[campo] = actual.get(campo)
            despues[campo] = nuevo
            actual[campo] = nuevo
    historial = list(actual.get('historial_ediciones') or [])
    historial.append({
        'fecha': datetime.now(timezone.utc).isoformat(),
        'usuario_id': actor.usuario_id,
        'motivo': datos['motivo'],
        'antes': antes,
        'despues': despues,
    })
    actual['historial_ediciones'] = historial
    recibido.datos = actual
    db.commit()
    db.refresh(recibido)
    return {k: v for k, v in recibido.datos.items() if k not in ('texto', 'simulado', 'tiene_pdf')}


def descartar_recepcion(db, actor, documento_id, datos):
    recibido = recepcion_pendiente(db, actor, documento_id)
    recibido.estado = 'descartado'
    recibido.descartado_por = actor.usuario_id
    recibido.descartado_en = datetime.now(timezone.utc)
    recibido.motivo_descarte = datos['motivo']
    db.commit()
    db.refresh(recibido)
    return {'id': recibido.id, 'estado': recibido.estado, 'motivo_descarte': recibido.motivo_descarte}


def editar_documento(db, actor, tramite_id, documento_id, datos, hoy):
    exigir(actor, 'configuracion.gestionar')
    t = repo.obtener_tramite(db, actor, tramite_id, bloquear=True)
    if getattr(t, 'anulado_por_error', False):
        raise Conflicto('El expediente fue anulado por error.')
    if t.version != datos['version']:
        raise Conflicto('El expediente cambió. Actualiza antes de editar el documento.')
    doc = repo.obtener_documento(db, actor, documento_id)
    if doc.tramite_id != t.id:
        raise DatosInvalidos('El documento pertenece a otro expediente.')
    if doc.estado_validacion in repo.ESTADOS_DOC_ANULADO:
        raise Conflicto('Un documento anulado o reemplazado no se puede editar.')
    cambios = []
    if datos.get('titulo') and datos['titulo'] != doc.titulo:
        cambios.append(f"título: '{doc.titulo}' -> '{datos['titulo']}'")
        doc.titulo = datos['titulo']
    if datos.get('referencia') and datos['referencia'] != doc.referencia:
        cambios.append(f"referencia: '{doc.referencia}' -> '{datos['referencia']}'")
        doc.referencia = datos['referencia']
    detalle = f"{datos['motivo']} ({'; '.join(cambios)})" if cambios else datos['motivo']
    act = _nueva(t, actor, 'editar_documento_metadatos', 'Corrección de metadatos de documento',
                 {'documento_id': doc.id, 'detalle': detalle, 'fecha_acreditada': hoy})
    _guardar(db, t, act)
    return {'documento_id': doc.id, 'titulo': doc.titulo, 'referencia': doc.referencia, 'version': t.version}


def anular_documento(db, actor, tramite_id, documento_id, datos, hoy):
    exigir(actor, 'configuracion.gestionar')
    t = repo.obtener_tramite(db, actor, tramite_id, bloquear=True)
    if getattr(t, 'anulado_por_error', False):
        raise Conflicto('El expediente fue anulado por error.')
    if t.version != datos['version']:
        raise Conflicto('El expediente cambió. Actualiza antes de anular el documento.')
    doc = repo.obtener_documento(db, actor, documento_id)
    if doc.tramite_id != t.id:
        raise DatosInvalidos('El documento pertenece a otro expediente.')
    if doc.visibilidad == 'publica':
        raise Conflicto('Retira primero la publicación antes de anular un documento público.')
    if doc.estado_validacion in repo.ESTADOS_DOC_ANULADO:
        raise Conflicto('El documento ya fue anulado o reemplazado.')
    reemplazo_id = datos.get('documento_reemplazo_id')
    if reemplazo_id:
        if reemplazo_id == doc.id:
            raise DatosInvalidos('El documento de reemplazo debe ser distinto al anulado.')
        reemplazo = repo.obtener_documento(db, actor, reemplazo_id)
        if reemplazo.tramite_id != t.id:
            raise DatosInvalidos('El documento de reemplazo pertenece a otro expediente.')
        if reemplazo.estado_validacion in repo.ESTADOS_DOC_ANULADO:
            raise DatosInvalidos('El documento de reemplazo también está anulado.')
    doc.estado_validacion = 'reemplazado' if reemplazo_id else 'anulado'
    doc.reemplazado_por = reemplazo_id
    doc.visibilidad = 'interna'
    doc.anulado_por = actor.usuario_id
    doc.anulado_en = datetime.now(timezone.utc)
    doc.motivo_anulacion = datos['motivo']
    detalle = f"{datos['motivo']} · reemplazo: {reemplazo_id}" if reemplazo_id else datos['motivo']
    act = _nueva(t, actor, 'anular_documento',
                 'Documento reemplazado por corrección' if reemplazo_id else 'Documento anulado por error',
                 {'documento_id': doc.id, 'detalle': detalle, 'fecha_acreditada': hoy})
    _guardar(db, t, act)
    return {'documento_id': doc.id, 'estado_validacion': doc.estado_validacion,
            'reemplazado_por': doc.reemplazado_por, 'visibilidad': doc.visibilidad, 'version': t.version}


def editar_tramite(db, actor, tramite_id, datos, hoy):
    exigir(actor, 'configuracion.gestionar')
    t = repo.obtener_tramite(db, actor, tramite_id, bloquear=True)
    if t.estado in FINALES or getattr(t, 'anulado_por_error', False):
        raise Conflicto('Solo se pueden editar expedientes abiertos.')
    if t.version != datos['version']:
        raise Conflicto('El expediente cambió. Actualiza antes de editarlo.')
    if datos.get('fecha_inicio'):
        if datos['fecha_inicio'] > hoy:
            raise DatosInvalidos('La fecha de inicio no puede ser futura.')
        if t.fecha_fin and datos['fecha_inicio'] > t.fecha_fin:
            raise DatosInvalidos('La fecha de inicio no puede ser posterior al cierre.')
    cambios = []
    if datos.get('titulo') and datos['titulo'] != t.titulo:
        cambios.append(f"título: '{t.titulo}' -> '{datos['titulo']}'")
        t.titulo = datos['titulo']
    if datos.get('fecha_inicio') and datos['fecha_inicio'] != t.fecha_inicio:
        cambios.append(f"fecha_inicio: '{t.fecha_inicio}' -> '{datos['fecha_inicio']}'")
        t.fecha_inicio = datos['fecha_inicio']
    detalle = f"{datos['motivo']} ({'; '.join(cambios)})" if cambios else datos['motivo']
    act = _nueva(t, actor, 'editar_expediente_metadatos', 'Corrección de metadatos del expediente',
                 {'detalle': detalle, 'fecha_acreditada': hoy})
    _guardar(db, t, act)
    return expediente(db, t, hoy)


def anular_tramite_error(db, actor, tramite_id, datos, hoy):
    exigir(actor, 'configuracion.gestionar')
    t = repo.obtener_tramite(db, actor, tramite_id, bloquear=True)
    if t.version != datos['version']:
        raise Conflicto('El expediente cambió. Actualiza antes de anular su registro.')
    if getattr(t, 'anulado_por_error', False):
        raise Conflicto('El expediente ya fue anulado por error.')
    if t.estado in ('autorizado', 'no_autorizado'):
        raise Conflicto('Un expediente con resolución emitida no puede anularse como error de registro.')
    pub = db.scalars(select(Publicacion).where(Publicacion.tramite_id == t.id)).first()
    if t.publicable or (pub and pub.publicada):
        raise Conflicto('Retira primero la publicación antes de anular el registro del expediente.')
    correcto_id = datos.get('tramite_correcto_id')
    if correcto_id:
        if correcto_id == t.id:
            raise DatosInvalidos('El expediente correcto debe ser distinto al anulado.')
        correcto = repo.obtener_tramite(db, actor, correcto_id)
        if correcto.eps_id != t.eps_id or getattr(correcto, 'anulado_por_error', False):
            raise DatosInvalidos('El expediente correcto debe corresponder a la misma EPS y estar vigente.')
    ahora = datetime.now(timezone.utc)
    detalle = f"{datos['motivo']} · expediente correcto: {correcto_id}" if correcto_id else datos['motivo']
    act = _nueva(t, actor, 'anular_expediente_error', 'Expediente anulado por error de registro',
                 {'detalle': detalle, 'fecha_acreditada': hoy}, destino='concluido')
    t.anulado_por_error = True
    t.anulado_por = actor.usuario_id
    t.anulado_en = ahora
    t.motivo_anulacion = datos['motivo']
    t.tramite_correcto_id = correcto_id
    t.estado = 'concluido'
    t.fecha_fin = max(hoy, t.fecha_inicio) if t.fecha_inicio else hoy
    t.responsable = None
    for asig in db.scalars(select(Asignacion).where(Asignacion.tramite_id == t.id, Asignacion.fin.is_(None))):
        asig.fin = ahora
    for alerta in db.scalars(select(Alerta).where(Alerta.tramite_id == t.id, Alerta.atendida.is_(False))):
        alerta.atendida = True
    _guardar(db, t, act)
    return {'tramite_id': t.id, 'anulado_por_error': True, 'estado': t.estado,
            'tramite_correcto_id': t.tramite_correcto_id, 'version': t.version}
