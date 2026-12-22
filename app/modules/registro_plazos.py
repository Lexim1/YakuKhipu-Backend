"""Registro autorizado del hecho inicial y su documento; no requiere nueva norma."""
import hashlib
import json
from datetime import date
from uuid import uuid4
from sqlalchemy import text

from ..auth.permisos import exigir
from ..core.errores import DatosInvalidos, Conflicto
from ..repositories import tramites as repo
from .reglas_rgt import POR_ID, vigente


def insertar(db, t, regla, documento, fecha, dias=None):
    fuente = db.scalar(text('SELECT fuente_id FROM registro_fuente WHERE canonical_id=:id'), {'id':documento.id})
    db.execute(text('''INSERT INTO plazo(id,tramite_id,tipo,fuente_id,documento_id,regla,regla_id,etapa,
        evento_inicial,fecha_inicio,fecha_notificacion,dias,validado)
        VALUES (:id,:tramite,:tipo,:fuente,:doc,:nombre,:regla,:etapa,:evento,:fecha,:notificacion,:dias,true)'''),
        dict(id='plazo:'+uuid4().hex, tramite=t.id, tipo='oficio' if regla['limite']=='hasta' else 'normativo',
             fuente=fuente,doc=documento.id,nombre=regla['articulo'],regla=regla['id'],etapa=regla['etapa'],
             evento=regla['evento_inicial'],fecha=fecha,notificacion=fecha if regla['evento_inicial']=='notificacion' else None,
             dias=dias or regla['dias']))


def ingreso(db,t,doc,fecha):
    id = {'CPI':'rgt-cpi-total','UFI':'rgt-ufi-total','RP':'rgt-rp-inicio'}.get(t.procedimiento)
    if id and vigente(POR_ID[id], fecha) and db.scalar(text('SELECT EXISTS(SELECT FROM regla_plazo WHERE id=:id AND validada)'),{'id':id}):
        insertar(db,t,POR_ID[id],doc,fecha)


def registrar(db,actor,tid,datos,hoy):
    exigir(actor,'configuracion.gestionar')
    t=repo.obtener_tramite(db,actor,tid,bloquear=True)
    if t.version!=datos['version']: raise Conflicto('El expediente cambió. Actualiza la ficha.')
    if t.fecha_fin: raise Conflicto('El expediente está concluido.')
    r=POR_ID.get(datos['regla_id'])
    if not r or r['procedimiento']!=t.procedimiento: raise DatosInvalidos('Regla incompatible con el procedimiento.')
    fecha=datos['fecha_evento']
    if fecha>hoy or not vigente(r,fecha) or (t.fecha_inicio and fecha<t.fecha_inicio):
        raise DatosInvalidos('La fecha no corresponde al expediente o a la vigencia de la regla.')
    if r['evento_inicial']=='ingreso' and fecha!=t.fecha_inicio:
        raise DatosInvalidos('El evento debe coincidir con el ingreso acreditado.')
    if r['condicion'] and not datos.get('sustento_condicion'):
        raise DatosInvalidos('Sustenta la variante normativa antes de aplicarla.')
    if r['limite']=='hasta' and datos.get('dias') is None:
        raise DatosInvalidos('Registra los días concedidos en el oficio; el máximo normativo no sustituye ese dato.')
    dias=datos.get('dias') or r['dias']
    if dias!=r['dias'] and not (r['limite']=='hasta' and 1<=dias<=r['dias']):
        raise DatosInvalidos('Los días no corresponden a esta regla; no se puede ampliar por configuración.')
    doc=repo.obtener_documento(db,actor,datos['documento_id'])
    if doc.tramite_id!=t.id: raise DatosInvalidos('La evidencia pertenece a otro expediente.')
    if r['evento_inicial']=='termino_difusion':
        from .reloj import calcular
        difusion=calcular(db,t,hoy,'difusion')
        if difusion['validacion']!='validado' or str(fecha)!=difusion['fecha_limite']:
            raise DatosInvalidos('La aprobación empieza al terminar el plazo acreditado de difusión; registra primero su publicación y calendario.')
    existente=db.scalar(text('''SELECT EXISTS(SELECT FROM plazo WHERE tramite_id=:id
        AND etapa IS NOT DISTINCT FROM :etapa AND tipo=:tipo AND validado)'''),
        {'id':tid,'etapa':r['etapa'],'tipo':'oficio' if r['limite']=='hasta' else 'normativo'})
    if existente: raise Conflicto('Ya existe un plazo validado para esta etapa; revisa su historial antes de sustituirlo.')
    insertar(db,t,r,doc,fecha,dias)
    from .tramites import _guardar,_nueva
    _guardar(db,t,_nueva(t,actor,'acreditar_plazo','Hecho inicial del plazo acreditado',{
        'documento_id':doc.id,'fecha_acreditada':fecha,
        'detalle':r['id']+' · '+(datos.get('sustento_condicion') or r['fuente'])}))
    from .reloj import calcular
    return calcular(db,t,hoy,r['etapa'],'oficio' if r['limite']=='hasta' else 'normativo')


def calendario(db,actor,datos,hoy):
    exigir(actor,'configuracion.gestionar')
    filas=datos['dias']
    if len({r['fecha'] for r in filas})!=len(filas): raise DatosInvalidos('Hay fechas repetidas.')
    if any(r['laborable'] and r['fecha'].weekday()>=5 for r in filas):
        raise DatosInvalidos('Una habilitación de fin de semana requiere un procedimiento específico; no se acepta implícitamente.')
    # La fuente y el usuario que acreditan el calendario quedan preservados en el lote.
    payload=json.dumps(datos,default=str,ensure_ascii=False,sort_keys=True)
    id='calendario:'+uuid4().hex
    digest=hashlib.sha256(payload.encode()).hexdigest()
    db.execute(text("INSERT INTO fuente(id,source_type,source_file,source_hash) VALUES (:id,'sistema',:src,:hash)"),
               {'id':id,'src':datos['fuente'],'hash':digest})
    db.execute(text('INSERT INTO lote_importacion(id,manifiesto) VALUES (:id,CAST(:datos AS jsonb))'),
        {'id':id,'datos':json.dumps({'usuario':actor.usuario_id,'fecha_registro':str(hoy),'fuente':datos['fuente'],'calendario':datos},default=str)})
    for r in sorted(filas,key=lambda r:r['fecha']):
        db.execute(text('''INSERT INTO calendario_dia(fecha,laborable,validado,fuente_id) VALUES (:f,:l,true,:id)
            ON CONFLICT(fecha) DO UPDATE SET laborable=excluded.laborable,validado=true,fuente_id=excluded.fuente_id'''),
            {'f':r['fecha'],'l':r['laborable'],'id':id})
    db.commit()
    return {'dias_registrados':len(filas),'fuente_id':id}


def excepcion(db,actor,tid,plazo_id,datos,hoy):
    exigir(actor,'configuracion.gestionar')
    t=repo.obtener_tramite(db,actor,tid,bloquear=True)
    if datos['version']!=t.version or t.fecha_fin: raise Conflicto('El expediente cambió o está concluido.')
    p=db.execute(text('SELECT * FROM plazo WHERE id=:id AND tramite_id=:t'),{'id':plazo_id,'t':tid}).mappings().first()
    if not p or not p['fecha_inicio']: raise DatosInvalidos('El plazo no pertenece al expediente o no tiene inicio acreditado.')
    doc=repo.obtener_documento(db,actor,datos['documento_id'])
    if doc.tramite_id!=tid: raise DatosInvalidos('La evidencia pertenece a otro expediente.')
    id='excepcion:'+uuid4().hex
    tipo=datos['tipo']
    if tipo=='suspension':
        if not datos.get('inicio') or not datos.get('fin') or datos['fin']<datos['inicio'] or datos['inicio']<p['fecha_inicio'] or datos['inicio']>hoy:
            raise DatosInvalidos('Registra el intervalo de suspensión acreditado, posterior al inicio del plazo.')
        db.execute(text('''INSERT INTO suspension(id,plazo_id,documento_id,inicio,fin,validada)
            VALUES (:id,:plazo,:doc,:inicio,:fin,true)'''),{'id':id,'plazo':plazo_id,'doc':doc.id,'inicio':datos['inicio'],'fin':datos['fin']})
        fecha=datos['inicio']
    else:
        if p['regla_id'] not in ('rgt-cpi-informacion','rgt-ufi-informacion'):
            raise DatosInvalidos('La prórroga de esta operación corresponde a información adicional de CPI/UFI.')
        solicitada,notificada=datos.get('fecha_solicitud'),datos.get('fecha_notificacion')
        if not solicitada or not notificada or not datos.get('dias') or not (p['fecha_inicio']<=solicitada<=notificada<=hoy):
            raise DatosInvalidos('Registra solicitud, notificación y días concedidos en la prórroga.')
        if db.scalar(text('SELECT count(*) FROM prorroga WHERE plazo_id=:id'),{'id':plazo_id}):
            raise Conflicto('El RGT permite una sola prórroga de este requerimiento.')
        from .reloj import calcular
        original=calcular(db,t,hoy,p['etapa'],p['tipo'])
        if original['validacion']!='validado' or str(solicitada)>original['fecha_limite']:
            raise DatosInvalidos('La solicitud debe ser oportuna respecto del vencimiento acreditado.')
        db.execute(text('''INSERT INTO prorroga(id,plazo_id,documento_id,fecha_notificacion,dias,validada)
            VALUES (:id,:plazo,:doc,:fecha,:dias,true)'''),{'id':id,'plazo':plazo_id,'doc':doc.id,'fecha':notificada,'dias':datos['dias']})
        fecha=notificada
    from .tramites import _guardar,_nueva
    _guardar(db,t,_nueva(t,actor,tipo,'Excepción de plazo documentada',{'documento_id':doc.id,'fecha_acreditada':fecha,
        'detalle':json.dumps({**datos,'plazo_id':plazo_id},default=str,ensure_ascii=False)}))
    return {'id':id,'tipo':tipo,'version':t.version}
