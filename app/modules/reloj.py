"""Reloj sobre días de calendario acreditados; no infiere feriados."""
from datetime import timedelta
from sqlalchemy import text
from ..models import Documento


def contar(inicio, fin, dias, calendario, suspensiones=(), unidad='habiles'):
    usados=0
    limite=None
    d=inicio
    for _ in range(3660):
        if d>=fin and limite is not None: return usados,limite
        d+=timedelta(days=1)
        if unidad=='habiles' and d not in calendario: raise ValueError(f'Falta calendario validado para {d}.')
        computa=(unidad=='calendario' or calendario[d]) and not any(a<=d<=b for a,b in suspensiones)
        if computa and d<=fin: usados+=1
        if computa: dias-=1
        if dias==0 and limite is None: limite=d
    raise ValueError('Calendario insuficiente o plazo sin horizonte verificable.')


def calcular(db, tramite, hoy, etapa=None, tipo='normativo'):
    pending={'situacion':'pendiente_de_validacion','dias_usados':None,'dias_totales':None,
             'etapa':etapa,'fecha_limite':None,'regla':None,'fuente':None,
             'validacion':'pendiente_de_validacion','motivo':'Faltan regla, notificación o calendario validados.'}
    rows=db.execute(text('''SELECT p.*, r.fuente AS fuente_normativa,
        r.calendario AS unidad,
        (r.validada AND r.procedimiento=t.procedimiento AND r.etapa IS NOT DISTINCT FROM p.etapa
         AND r.calendario IN ('habiles','calendario')
         AND (r.dias=p.dias OR (p.tipo='oficio' AND p.dias BETWEEN 1 AND r.dias)) AND r.evento_inicial=p.evento_inicial
         AND p.fecha_inicio >= r.vigente_desde
         AND (r.vigente_hasta IS NULL OR p.fecha_inicio <= r.vigente_hasta)
         AND btrim(r.fuente) <> '') AS regla_aplicable
        FROM plazo p JOIN tramite t ON t.id=p.tramite_id LEFT JOIN regla_plazo r ON r.id=p.regla_id
        WHERE p.tramite_id=:id AND p.tipo=:tipo
        AND p.etapa IS NOT DISTINCT FROM :etapa'''),{'id':tramite.id,'etapa':etapa,'tipo':tipo}).mappings().all()
    if len(rows)!=1: return pending
    p=rows[0]
    if not p['validado'] or not p['fecha_inicio'] or not p['dias']: return {**pending,'motivo':p['motivo'] or pending['motivo']}
    if not p['regla_aplicable'] or not p['documento_id']:
        return {**pending,'motivo':'Falta una regla vigente aplicable o el documento del evento inicial.'}
    if p['evento_inicial'] == 'notificacion' and p['fecha_notificacion'] != p['fecha_inicio']:
        return {**pending,'motivo':'La fecha inicial debe coincidir con la notificación acreditada.'}
    if p['evento_inicial'] == 'ingreso' and p['fecha_inicio'] != tramite.fecha_inicio:
        return {**pending,'motivo':'La regla requiere la fecha de ingreso registrada en el expediente.'}
    if p['fecha_inicio']>(tramite.fecha_fin or hoy):
        return {**pending,'motivo':'El inicio acreditado es posterior a la fecha de evaluación.'}
    susp=db.execute(text('SELECT * FROM suspension WHERE plazo_id=:id'),{'id':p['id']}).mappings().all()
    extensions=db.execute(text('SELECT * FROM prorroga WHERE plazo_id=:id'),{'id':p['id']}).mappings().all()
    if p['regla_id']=='rgt-rp-inicio':
        requerimientos=db.execute(text("""SELECT documento_id FROM actuacion WHERE tramite_id=:id
            AND tipo='requerir_subsanacion'"""),{'id':tramite.id}).scalars().all()
        if requerimientos and (tramite.estado=='requiere_subsanacion' or db.scalar(text("""SELECT EXISTS(
            SELECT FROM actuacion WHERE tramite_id=:id AND tipo='informar_presentacion' AND NOT verificada)"""),{'id':tramite.id})):
            return {**pending,'motivo':'La subsanación RP sigue pendiente de respuesta verificada; el plazo de inicio no se presenta como vencido (art. 45.2).'}
        if any(not any(s['validada'] and s['documento_id']==doc for s in susp) for doc in requerimientos):
            return {**pending,'motivo':'Hay subsanación RP registrada: acredita su notificación e intervalo de suspensión (art. 45.2) antes de calcular el vencimiento.'}
    if any(not x['validada'] for x in [*susp,*extensions]):
        return {**pending,'motivo':'Hay suspensiones o prórrogas pendientes de validación.'}
    for row in [p,*susp,*extensions]:
        if row.get('documento_id'):
            doc=db.get(Documento,row['documento_id'])
            if not doc or doc.tramite_id!=tramite.id:
                return {**pending,'motivo':'Una evidencia del plazo no pertenece al expediente.'}
    calendar=dict(db.execute(text('''SELECT fecha,laborable FROM calendario_dia WHERE validado AND fecha>:inicio
        AND fecha<=:horizonte ORDER BY fecha'''),{'inicio':p['fecha_inicio'],'horizonte':p['fecha_inicio']+timedelta(days=3660)}).all())
    corte = tramite.fecha_fin or hoy
    dias=p['dias']+sum(x['dias'] for x in extensions if x['fecha_notificacion'] <= corte)
    try: used,deadline=contar(p['fecha_inicio'],tramite.fecha_fin or hoy,dias,calendar,[(x['inicio'],x['fin']) for x in susp],p['unidad'])
    except ValueError as exc: return {**pending,'motivo':str(exc)}
    situation='concluido' if tramite.fecha_fin else 'vencido' if used>dias else 'por_vencer' if used>=dias*.75 else 'en_plazo'
    from .reglas_rgt import POR_ID
    limite=POR_ID.get(p['regla_id'],{}).get('limite','maximo')
    if limite=='minimo': situation='minimo_cumplido' if used>=dias else 'no_antes_de'
    return {**pending,'situacion':situation,'dias_usados':used,'dias_totales':dias,'fecha_limite':deadline.isoformat(),
            'limite':limite,'calendario':p['unidad'],'naturaleza':tipo,
            'regla':p['fuente_normativa'],'fuente':p['fuente_id'],'validacion':'validado','motivo':None}
