"""La retirada del chat se exige en API, sin depender de ocultar los botones."""
import pytest
from app.core.config import Settings, settings
from test_api_actores import entorno, entrar


def test_chat_retirado_por_defecto():
    assert Settings(_env_file=None).chat_enabled is False


def test_chat_retirado_no_consulta_modelo_ni_crea_conversacion(entorno):
    entorno.monkeypatch.setattr(settings, 'chat_enabled', False)
    entorno.monkeypatch.setattr(settings, 'llm_enabled', True)
    entrar(entorno)
    antes = entorno.db.commits
    r = entorno.client.post('/api/agente/chat', json={
        'tramite_id': 'caso-a', 'pregunta': '¿Cuál es el estado?'})
    assert r.status_code == 503
    assert not entorno.calls and not entorno.db.tablas['conversacion']
    assert entorno.db.commits == antes
    assert entorno.client.get('/api/tramites').status_code == 200
    assert entorno.client.get('/api/sesion').json()['asistente_habilitado'] is False


def test_eps_accede_al_chat_solo_si_habilitado_y_aislado(entorno):
    entorno.monkeypatch.setattr(settings, 'chat_enabled', False)
    entorno.monkeypatch.setattr(settings, 'llm_enabled', True)
    entrar(entorno, 'empresa-a')
    assert entorno.client.get('/api/sesion').json()['asistente_habilitado'] is False
    r = entorno.client.post('/api/agente/chat', json={
        'tramite_id': 'caso-a', 'pregunta': '¿Qué dice el documento de los medidores?'})
    assert r.status_code == 503 and not entorno.calls

    entorno.monkeypatch.setattr(settings, 'chat_enabled', True)
    assert entorno.client.get('/api/sesion').json()['asistente_habilitado'] is True
    ok = entorno.client.post('/api/agente/chat', json={
        'tramite_id': 'caso-a', 'pregunta': '¿Qué dice el documento de los medidores?'})
    assert ok.status_code == 200, ok.text
    assert ok.json()['fuentes']
    assert 'Nota interna reservada' not in str(entorno.calls)

    entrar(entorno, 'empresa-b')
    ajeno = entorno.client.post('/api/agente/chat', json={
        'tramite_id': 'caso-a', 'pregunta': '¿Qué dice el documento de los medidores?'})
    assert ajeno.status_code == 404


def test_capacidad_futura_requiere_bandera_proveedor_y_permiso(entorno):
    entrar(entorno)
    entorno.monkeypatch.setattr(settings, 'llm_enabled', True)
    assert entorno.client.get('/api/sesion').json()['asistente_habilitado'] is True
    entorno.monkeypatch.setattr(settings, 'llm_enabled', False)
    assert entorno.client.get('/api/sesion').json()['asistente_habilitado'] is False
