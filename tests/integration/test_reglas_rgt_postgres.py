import os
from datetime import date,timedelta
from uuid import uuid4
import pytest
from sqlalchemy import create_engine,text

from app.core.config import settings
from tests.integration.test_recorridos_cpi_rp import portal


def preparar(portal,monkeypatch,procedimiento):
    clientes,ids,eps=portal
    monkeypatch.setattr(type(settings),'hoy',lambda self:date(2026,1,12))
    dias=[{'fecha':(date(2026,1,1)+timedelta(days=n)).isoformat(),
           'laborable':(date(2026,1,1)+timedelta(days=n)).weekday()<5} for n in range(181)]
    r=clientes['analista'].put('/api/seguimiento/calendario',json={'fuente':'Calendario controlado exclusivo del caso de aceptación','dias':dias})
    assert r.status_code==403
    r=clientes['jefe'].put('/api/seguimiento/calendario',json={'fuente':'Calendario controlado exclusivo del caso de aceptación','dias':dias})
    assert r.status_code==200,r.text
    ref=uuid4().hex
    r=clientes['coor'].post('/api/recepcion',headers={'Idempotency-Key':ref},json={
        'titulo':'Solicitud con sustento','referencia':ref,'eps_id':eps,'fecha_documento':'2026-01-05','texto':'Sustento del plazo.'})
    assert r.status_code==201,r.text
    doc=r.json()['id']
    r=clientes['coor'].post('/api/recepcion/expedientes',json={'documento_id':doc,'procedimiento':procedimiento,'fecha_ingreso':'2026-01-05'})
    assert r.status_code==201,r.text
    tid=r.json()['tramite_id']
    return clientes,tid,doc


@pytest.mark.parametrize('procedimiento',['CPI','UFI','RP'])
def test_ingreso_activa_regla_real_y_muestra_meta_sin_confundir_norma(portal,monkeypatch,procedimiento):
    c,tid,doc=preparar(portal,monkeypatch,procedimiento)
    ficha=c['jefe'].get('/api/tramites/'+tid).json()
    assert ficha['plazo_detalle']['validacion']=='validado'
    assert ficha['plazo_detalle']['dias_totales']==30
    assert ficha['plazo_detalle']['fecha_limite']=='2026-02-16'
    reglas=c['jefe'].get('/api/tramites/'+tid+'/plazos').json()
    assert any(r.get('naturaleza')=='gestion' for r in reglas)
    ajena=c['otra'].get('/api/tramites/'+tid+'/plazos')
    assert ajena.status_code==404
    propias=c['eps'].get('/api/tramites/'+tid+'/plazos').json()
    assert all(r.get('naturaleza')!='gestion' for r in propias)


def test_rp_comentarios_convocatoria_y_variante120_sustentada(portal,monkeypatch):
    c,tid,doc=preparar(portal,monkeypatch,'RP')
    ruta='/api/tramites/'+tid
    def crear(regla,**extra):
        return c['jefe'].post(ruta+'/plazos',json={'regla_id':regla,'documento_id':doc,
            'fecha_evento':'2026-01-09','version':c['jefe'].get(ruta).json()['version'],**extra})
    assert c['analista'].post(ruta+'/plazos',json={'regla_id':'rgt-rp-comentarios-2025','documento_id':doc,
        'fecha_evento':'2026-01-09','version':c['jefe'].get(ruta).json()['version']}).status_code==403
    assert crear('rgt-cpi-total').status_code==422
    r=crear('rgt-rp-comentarios-2025')
    assert r.status_code==200,r.text
    assert r.json()['fecha_limite']=='2026-01-30'
    r=crear('rgt-rp-convocatoria-2025')
    assert r.status_code==200,r.text
    assert r.json()['fecha_limite']=='2026-01-19' and r.json()['limite']=='minimo'
    assert r.json()['situacion']=='no_antes_de'
    assert crear('rgt-rp-evaluacion-consulta').status_code==422
    r=crear('rgt-rp-evaluacion-consulta',sustento_condicion='Inicio de oficio sin informe de consulta pública, conforme al art. 44.2')
    assert r.status_code==200,r.text
    assert r.json()['dias_totales']==120
    assert crear('rgt-rp-aprobacion-2025').status_code==422
    assert crear('rgt-rp-comentarios-2025',fecha_evento='2024-01-01').status_code==422


def test_no_admite_documento_ajeno_para_acreditar_un_plazo(portal,monkeypatch):
    c,tid,doc=preparar(portal,monkeypatch,'RP')
    owner=create_engine(os.environ['VERIFY_DATABASE_URL'])
    with owner.connect() as db:
        otra=db.scalar(text('SELECT eps_id FROM usuario WHERE id=:id'),{'id':portal[1]['otra']})
    referencia=uuid4().hex
    r=c['coor'].post('/api/recepcion',headers={'Idempotency-Key':referencia},json={
        'titulo':'Evidencia ajena','referencia':referencia,'eps_id':otra,'fecha_documento':'2026-01-05','texto':'Otra EPS.'})
    assert r.status_code==201,r.text
    ajeno=r.json()['id']
    assert c['coor'].post('/api/recepcion/expedientes',json={'documento_id':ajeno,'procedimiento':'RP','fecha_ingreso':'2026-01-05'}).status_code==201
    ruta='/api/tramites/'+tid
    r=c['jefe'].post(ruta+'/plazos',json={'regla_id':'rgt-rp-comentarios-2025','documento_id':ajeno,
        'fecha_evento':'2026-01-09','version':c['jefe'].get(ruta).json()['version']})
    assert r.status_code==422,r.text
    owner.dispose()


def test_subsanacion_rp_no_se_muestra_como_vencimiento_del_inicio(portal,monkeypatch):
    c,tid,doc=preparar(portal,monkeypatch,'RP')
    ruta='/api/tramites/'+tid
    def version():return c['jefe'].get(ruta).json()['version']
    assert c['jefe'].put(ruta+'/documentos/'+doc+'/visibilidad',json={
        'visibilidad':'partes','motivo':'Oficio de subsanación compartido','version':version()}).status_code==200
    r=c['jefe'].post(ruta+'/eventos',json={'tipo':'requerir_subsanacion','documento_id':doc,
        'fecha_acreditada':'2026-01-06','plazo_dias':5,'version':version()})
    assert r.status_code==200,r.text
    plazo=c['jefe'].get(ruta).json()['plazo_detalle']
    assert plazo['fecha_limite'] is None and 'subsanación' in plazo['motivo']


def test_oficio_prorroga_unica_y_suspension_documentada(portal,monkeypatch):
    c,tid,doc=preparar(portal,monkeypatch,'CPI')
    ruta='/api/tramites/'+tid
    def version():return c['jefe'].get(ruta).json()['version']
    r=c['jefe'].put(ruta+'/documentos/'+doc+'/visibilidad',json={'visibilidad':'partes','motivo':'Oficio revisado y compartido','version':version()})
    assert r.status_code==200,r.text
    r=c['jefe'].post(ruta+'/eventos',json={'tipo':'requerir_informacion','documento_id':doc,
        'fecha_acreditada':'2026-01-06','plazo_dias':5,'version':version()})
    assert r.status_code==200,r.text
    datos={'regla_id':'rgt-cpi-informacion','documento_id':doc,'fecha_evento':'2026-01-06','version':version()}
    assert c['jefe'].post(ruta+'/plazos',json=datos).status_code==422
    assert c['jefe'].post(ruta+'/plazos',json={**datos,'dias':11}).status_code==422
    r=c['jefe'].post(ruta+'/plazos',json={**datos,'dias':5})
    assert r.status_code==200,r.text
    assert r.json()['fecha_limite']=='2026-01-13'
    assert c['eps'].get('/api/eps/tramites/'+tid).json()['siguiente_accion']['fecha_limite']=='2026-01-13'
    owner=create_engine(os.environ['VERIFY_DATABASE_URL'])
    with owner.connect() as db:
        oficio=db.scalar(text("SELECT id FROM plazo WHERE tramite_id=:t AND tipo='oficio'"),{'t':tid})
        total=db.scalar(text("SELECT id FROM plazo WHERE tramite_id=:t AND tipo='normativo'"),{'t':tid})
    prorroga={'tipo':'prorroga','documento_id':doc,'fecha_solicitud':'2026-01-08',
              'fecha_notificacion':'2026-01-09','dias':2,'version':version()}
    ruta_oficio=ruta+'/plazos/'+oficio+'/excepciones'
    r=c['jefe'].post(ruta_oficio,json=prorroga)
    assert r.status_code==200,r.text
    assert c['eps'].get('/api/eps/tramites/'+tid).json()['siguiente_accion']['fecha_limite']=='2026-01-15'
    assert c['jefe'].post(ruta_oficio,json={**prorroga,'version':version()}).status_code==409
    r=c['jefe'].post(ruta+'/plazos/'+total+'/excepciones',json={'tipo':'suspension','documento_id':doc,
        'inicio':'2026-01-07','fin':'2026-01-08','version':version()})
    assert r.status_code==200,r.text
    assert c['jefe'].get(ruta).json()['plazo_detalle']['fecha_limite']=='2026-02-18'
    owner.dispose()
