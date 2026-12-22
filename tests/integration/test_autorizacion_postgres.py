"""Flujo real sobre SQL instalado. Los INSERT de prueba se revierten al finalizar."""
import os
import uuid
from datetime import date
import pytest

def test_login_asignacion_ambitos_y_logout_postgres(monkeypatch):
    url = os.environ.get('VERIFY_DATABASE_URL')
    if not url:
        pytest.skip('Configura VERIFY_DATABASE_URL para integración PostgreSQL.')
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from fastapi.testclient import TestClient
    from fastapi import Response
    from http.cookies import SimpleCookie
    from app.auth import sesion
    from app.models import Usuario
    from app.main import app
    from app.core.db import get_db
    from app.core.config import settings
    from app.modules.operaciones import registrar_procedencia

    hoy=settings.hoy()
    monkeypatch.setattr(type(settings),'hoy',lambda self:hoy)

    engine = create_engine(url.replace('postgresql://','postgresql+psycopg://',1),connect_args={'connect_timeout':5})
    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection,join_transaction_mode='create_savepoint',expire_on_commit=False)
        prefix = 'test-'+uuid.uuid4().hex[:12]
        eid = db.execute(text('SELECT id FROM eps ORDER BY id LIMIT 1')).scalar_one()
        ids = {}
        for role in ('analista_srt','coordinacion_dre','jefatura_dre','eps'):
            ids[role] = prefix+'-'+role
            db.execute(text('INSERT INTO usuario(id,nombre_visible,perfil,eps_id,rol_id) VALUES (:id,:nombre,:perfil,:eps,:rol)'),
                {'id':ids[role],'nombre':ids[role],'perfil':'eps' if role=='eps' else 'sunass','eps':eid if role=='eps' else None,'rol':role})
        empresa_ajena = prefix + '-eps-ajena'
        registrar_procedencia(db, empresa_ajena, '0' * 64, '{}')
        db.execute(text('INSERT INTO eps(id,nombre,simulado) VALUES (:id,:nombre,true)'),
                   {'id': empresa_ajena, 'nombre': 'EPS ficticia de otra empresa'})
        ids['eps_ajena'] = prefix + '-usuario-eps-ajena'
        db.execute(text("INSERT INTO usuario(id,nombre_visible,perfil,eps_id,rol_id) VALUES (:id,:nombre,'eps',:eps,'eps')"),
                   {'id': ids['eps_ajena'], 'nombre': 'Usuario ficticio de otra EPS', 'eps': empresa_ajena})
        tid, otro = prefix + '-propio', prefix + '-ajeno'
        for id_tramite, empresa in ((tid, eid), (otro, empresa_ajena)):
            registrar_procedencia(db, id_tramite, '0' * 64, '{}')
            db.execute(text("""
                INSERT INTO tramite(id,procedimiento,eps_id,titulo,estado,etapa,responsable,fecha_inicio,simulado)
                VALUES (:id,'UFI',:empresa,'Expediente ficticio','en_evaluacion','Solicitud','Jefatura DRE',:hoy,true)
            """), {'id': id_tramite, 'empresa': empresa,'hoy':hoy})
        version = 1
        db.commit()
        # Las peticiones usan el rol técnico sin privilegios de administración.
        db.execute(text('SET LOCAL ROLE yakukhipu_final_api'))
        monkeypatch.setattr(settings,'secret_key','clave-integracion-aislada-de-al-menos-32-caracteres')
        monkeypatch.setattr(settings, 'app_env', 'qa')
        app.dependency_overrides[get_db] = lambda: db
        try:
            with TestClient(app) as client:
                def login(role):
                    respuesta = Response()
                    sesion.abrir(respuesta,db.get(Usuario,ids[role]),db)
                    cookie = SimpleCookie(); cookie.load(respuesta.headers['set-cookie'])
                    client.cookies.set(sesion.COOKIE,cookie[sesion.COOKIE].value)
                    r = client.get('/api/sesion')
                    assert r.status_code == 200, r.text
                    assert r.json()['rol_id'] == ('eps' if role == 'eps_ajena' else role)
                login('analista_srt')
                assert client.get('/api/tramites/'+tid).status_code == 404
                login('coordinacion_dre')
                result = client.post('/api/tramites/'+tid+'/asignaciones',json={
                    'usuario_id':ids['analista_srt'],'version':version,'motivo':'Asignación de integración'})
                assert result.status_code == 201, result.text
                assert client.post('/api/tramites/'+tid+'/eventos',json={'tipo':'validar_expediente','version':result.json()['version']}).status_code == 403
                login('analista_srt')
                assert client.get('/api/tramites/'+tid).status_code == 200
                assert client.get('/api/tramites/'+tid+'/eventos').status_code == 200
                assert client.get('/api/tramites/'+otro).status_code == 404
                assert client.get('/api/recepcion').status_code == 403
                copied = client.cookies.get('yakukhipu_sesion')
                assert client.delete('/api/sesion').status_code == 204
                client.cookies.set('yakukhipu_sesion',copied)
                assert client.get('/api/sesion').status_code == 401
                login('jefatura_dre')
                assert client.get('/api/tramites/'+otro).status_code == 200
                ficha = client.get('/api/tramites/'+tid).json()
                documento = client.post('/api/recepcion', headers={'Idempotency-Key': prefix},
                    json={'titulo': 'Texto ficticio de acceso', 'referencia': prefix, 'eps_id': eid,
                              'fecha_documento': hoy.isoformat(), 'texto': 'Respaldo ficticio'})
                assert documento.status_code == 201, documento.text
                documento_id = documento.json()['id']
                incorporado = client.post('/api/recepcion/incorporaciones',
                    json={'documento_id': documento_id, 'tramite_id': tid, 'tipo_actuacion': 'Prueba de ámbito',
                          'version': ficha['version']})
                assert incorporado.status_code == 204, incorporado.text
                contenido = '/api/documentos/' + documento_id + '/contenido'
                login('eps')
                listing = client.get('/api/eps/tramites')
                assert listing.status_code == 200, listing.text
                assert all(db.execute(text('SELECT eps_id FROM tramite WHERE id=:id'),{'id':t['id']}).scalar() == eid for t in listing.json()['items'])
                assert client.get(contenido).status_code == 404
                login('jefatura_dre')
                version_actual = client.get('/api/tramites/'+tid).json()['version']
                revision = client.put(f'/api/tramites/{tid}/documentos/{documento_id}/visibilidad',
                    json={'visibilidad': 'partes', 'motivo': 'Revisión ficticia', 'version': version_actual})
                assert revision.status_code == 200, revision.text
                login('eps')
                visible = client.get(contenido)
                assert visible.status_code == 200
                assert visible.json()['simulado'] is True
                login('eps_ajena')
                assert client.get('/api/eps/tramites/' + tid).status_code == 404
                assert client.get(contenido).status_code == 404
                assert {t['id'] for t in client.get('/api/eps/tramites').json()['items']} == {otro}
                login('jefatura_dre')
                assert db.execute(text('SELECT source_type FROM fuente WHERE id=:id'),
                                  {'id': documento_id}).scalar_one() == 'sintetico'
                bandeja = client.post('/api/recepcion', headers={'Idempotency-Key': prefix + '-pendiente'},
                    json={'titulo': 'Recepción pendiente de QA', 'referencia': prefix, 'eps_id': eid,
                          'fecha_documento': date.today().isoformat(), 'texto': 'Texto de prueba'})
                assert bandeja.status_code == 201, bandeja.text
                pendiente = bandeja.json()['id']
                assert pendiente in {r['id'] for r in client.get('/api/recepcion').json()['items']}
                monkeypatch.setattr(settings, 'app_env', 'production')
                assert client.get('/api/tramites/' + tid).status_code == 404
                assert client.get(contenido).status_code == 404
                assert pendiente not in {r['id'] for r in client.get('/api/recepcion').json()['items']}
                assert eid not in {e['id'] for e in client.get('/api/recepcion/catalogos').json()['empresas']}
                assert client.post('/api/recepcion/expedientes',
                    json={'documento_id': pendiente, 'procedimiento': 'UFI',
                          'fecha_ingreso': date.today().isoformat()}).status_code == 404
        finally:
            app.dependency_overrides.clear()
            db.close()
            transaction.rollback()
    engine.dispose()
