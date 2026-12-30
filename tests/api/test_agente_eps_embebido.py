"""Pruebas del Agente IA embebido para EPS y bloqueo total del chat conversacional para EPS."""
from app.core.config import settings
from app.models import Tramite
from test_api_actores import entorno, entrar


def test_agente_eps_embebido_filtra_propuestas_internas_rechazadas_y_notas_sunass(entorno):
    entorno.monkeypatch.setattr(settings, 'llm_enabled', True)
    entorno.monkeypatch.setattr(settings, 'chat_enabled', True)
    entorno.db.tablas['propuesta_agente']['caso-a-interno'] = {
        'documento_id': 'caso-a-interno',
        'tramite_id': 'caso-a',
        'estado': 'lista',
        'propuesta': 'Análisis interno confidencial de SUNASS.',
        'fuentes': [{'documento_id': 'caso-a-interno', 'titulo': 'interno', 'pagina_pdf': 1}],
        'advertencias': [],
        'revisada_por': 'operador',
        'revision_motivo': 'Observación reservada SUNASS',
    }
    entorno.db.tablas['propuesta_agente']['caso-a-partes'] = {
        'documento_id': 'caso-a-partes',
        'tramite_id': 'caso-a',
        'estado': 'aceptada',
        'propuesta': 'El oficio requiere sustento técnico de medidores [Oficio, p. 1].',
        'fuentes': [
            {'documento_id': 'caso-a-partes', 'titulo': 'Oficio partes', 'pagina_pdf': 1, 'extracto': 'Sustento medidores'},
            {'documento_id': 'caso-a-interno', 'titulo': 'Nota interna', 'pagina_pdf': 1},
        ],
        'advertencias': ['Verificar fecha de notificación en el cargo.'],
        'revisada_por': 'operador',
        'revision_motivo': 'Aprobado internamente por Jefatura DRE',
    }
    entorno.db.tablas['propuesta_agente']['caso-a-publico'] = {
        'documento_id': 'caso-a-publico',
        'tramite_id': 'caso-a',
        'estado': 'rechazada',
        'propuesta': 'Propuesta descartada que la EPS no debe ver.',
        'fuentes': [{'documento_id': 'caso-a-publico', 'titulo': 'publico', 'pagina_pdf': 1}],
        'advertencias': [],
    }

    entrar(entorno, 'empresa-a')
    assert entorno.client.get('/api/sesion').json()['asistente_habilitado'] is False
    assert entorno.client.post('/api/agente/chat', json={
        'tramite_id': 'caso-a', 'pregunta': '¿Qué dice el oficio?'}).status_code == 403

    r = entorno.client.get('/api/eps/tramites/caso-a/agente')
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo['tramite_id'] == 'caso-a'
    assert cuerpo['ia_activa'] is True
    ids = [t['id'] for t in cuerpo['tarjetas']]
    assert 'ia-caso-a-partes' in ids
    assert 'ia-caso-a-interno' not in ids
    assert 'ia-caso-a-publico' not in ids

    texto_total = r.text
    assert 'confidencial' not in texto_total
    assert 'Aprobado internamente' not in texto_total
    assert 'Observación reservada' not in texto_total
    assert 'descartada' not in texto_total

    tarjeta_ia = next(t for t in cuerpo['tarjetas'] if t['id'] == 'ia-caso-a-partes')
    assert tarjeta_ia['origen'] == 'ia_documento'
    assert tarjeta_ia['estado'] == 'lista'
    assert [f['documento_id'] for f in tarjeta_ia['fuentes']] == ['caso-a-partes']
    assert tarjeta_ia['fuentes'][0]['enlace'] == '/api/documentos/caso-a-partes/contenido?pagina=1'


def test_agente_eps_embebido_orienta_accion_pendiente_sin_llm_y_aisla_empresas(entorno):
    entorno.monkeypatch.setattr(settings, 'llm_enabled', False)
    t = entorno.db.get(Tramite, 'caso-a')
    t.estado = 'requiere_respuesta'
    t.ficha_eps = {
        'id': 'caso-a', 'eps': 'eps-a', 'procedimiento': 'CPI', 'titulo': 'Expediente de prueba',
        'estado': 'requiere_respuesta', 'estado_texto': 'Necesitamos tu respuesta',
        'resumen': 'Sunass requiere sustento técnico.', 'simulado': False,
        'siguiente_accion': {
            'tipo': 'informar_presentacion', 'etiqueta': 'Respuesta',
            'titulo': 'Responde el Oficio 045', 'texto': 'Preparar respuesta',
            'instrucciones': 'Adjunta el sustento técnico.', 'canal': 'Mesa de Partes',
            'fecha_limite': None, 'fecha_texto': '30 dic', 'fecha_detalle': None,
            'dias_restantes': 4, 'fuente_documento_id': 'caso-a-partes',
            'requisitos': [{'id': 'r1', 'texto': 'Memoria descriptiva', 'preparado': False}],
        },
        'aviso': None, 'documentos': [], 'seguimiento': [], 'respuesta_informada': None,
    }

    entrar(entorno, 'empresa-a')
    r = entorno.client.get('/api/eps/tramites/caso-a/agente')
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo['ia_activa'] is False
    orientacion = next(x for x in cuerpo['tarjetas'] if x['origen'] == 'orientacion_expediente')
    assert orientacion['titulo'] == 'Qué debes preparar ahora'
    assert 'Responde el Oficio 045' in orientacion['resumen']
    assert 'Quedan 4 días hábiles' in orientacion['resumen']
    assert orientacion['fuentes'][0]['documento_id'] == 'caso-a-partes'

    # Aislamiento entre EPS y restricción de perfil SUNASS
    entrar(entorno, 'empresa-b')
    assert entorno.client.get('/api/eps/tramites/caso-a/agente').status_code == 404

    entrar(entorno, 'operador')
    assert entorno.client.get('/api/eps/tramites/caso-a/agente').status_code == 403
