"""Prueba técnica contra QA: sesión de prueba, PDF, worker, expediente y asignación."""
import json
import os
import time
import hashlib
from datetime import date
from io import BytesIO

import certifi
import httpx
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy.engine import make_url


def pdf():
    writer = PdfWriter()
    pagina = writer.add_blank_page(width=595, height=842)
    fuente = DictionaryObject({NameObject('/Type'):NameObject('/Font'),
        NameObject('/Subtype'):NameObject('/Type1'), NameObject('/BaseFont'):NameObject('/Helvetica')})
    pagina[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):fuente})})
    contenido = DecodedStreamObject()
    contenido.set_data(b'BT /F1 14 Tf 50 750 Td (SOLICITUD UFI - PRUEBA QA SINTETICA) Tj 0 -25 Td (EMAPA SAN MARTIN - QA. Documento para comprobar trazabilidad.) Tj 0 -25 Td (Se solicita evaluar el uso del fondo para 120 medidores.) Tj ET')
    pagina[NameObject('/Contents')] = writer._add_object(contenido)
    salida = BytesIO()
    writer.write(salida)
    return salida.getvalue()


def pdf_escaneado():
    from PIL import Image, ImageDraw, ImageFont
    imagen = Image.new('RGB', (1600, 900), 'white')
    dibujar = ImageDraw.Draw(imagen)
    try:
        fuente = ImageFont.truetype('arial.ttf', 48)
    except OSError:
        fuente = ImageFont.load_default(size=48)
    for y, linea in enumerate(['PRUEBA OCR QA', 'SOLICITUD UFI', '120 MEDIDORES', 'DOCUMENTO SINTETICO']):
        dibujar.text((90, 90 + y * 130), linea, font=fuente, fill='black')
    salida = BytesIO(); imagen.save(salida, format='PDF', resolution=150)
    return salida.getvalue()


def main():
    url = make_url(os.environ['DATABASE_URL'])
    if os.environ.get('APP_ENV') != 'qa' or url.database != 'yakukhipu_qa':
        raise SystemExit('Solo se permite ejecutar contra yakukhipu_qa.')
    os.environ['DATABASE_URL'] = url.update_query_dict({'sslmode':'verify-full', 'sslrootcert':certifi.where()}).render_as_string(hide_password=False)
    from fastapi import Response
    from http.cookies import SimpleCookie
    from app.core.config import settings
    from app.core.db import SesionDB
    from app.auth import sesion
    from app.models import Usuario
    from sqlalchemy import text
    origen = settings.portal_origin.rstrip('/')
    if origen != 'https://yakukhipu-qa.onrender.com':
        raise SystemExit('El destino HTTP no coincide con el QA autorizado.')

    def cliente(uid):
        with SesionDB() as db:
            respuesta = Response()
            sesion.abrir(respuesta, db.get(Usuario, uid), db)
            cookies = SimpleCookie(); cookies.load(respuesta.headers['set-cookie'])
        http = httpx.Client(base_url=origen, timeout=45, headers={'Origin':origen})
        http.cookies.set(sesion.COOKIE, cookies[sesion.COOKIE].value, domain='yakukhipu-qa.onrender.com', path='/')
        return http

    with cliente('qa-jefatura') as http:
        r = http.get('/api/sesion'); r.raise_for_status()
        assert r.json()['rol_id'] == 'jefatura_dre'
        r = http.get('/api/recepcion/catalogos'); r.raise_for_status()
        print(json.dumps({'prueba':'sesion_tecnica_jefatura_y_catalogos', 'estado':'ok'}), flush=True)
        for etiqueta, contenido in [('digital', pdf()), ('ocr', pdf_escaneado())]:
            referencia = 'QA-UFI-' + etiqueta.upper() + '-' + str(int(time.time()))
            r = http.post('/api/recepcion/pdf', data={
                'titulo':'Solicitud UFI — prueba técnica ' + etiqueta, 'referencia':referencia,
                'fecha_documento':settings.hoy().isoformat(), 'eps_id':'qa:eps-emapa-san-martin', 'simulado':'true'},
                files={'archivo':('solicitud-qa.pdf', contenido, 'application/pdf')})
            assert r.status_code == 202, (r.status_code, r.text[:500])
            rid = r.json()['id']
            print(json.dumps({'prueba':'carga_' + etiqueta, 'estado':'encolada', 'documento_id':rid}), flush=True)
            limite = time.monotonic() + 240
            while time.monotonic() < limite:
                r = http.get('/api/recepcion'); r.raise_for_status()
                fila = next(x for x in r.json()['items'] if x['id'] == rid)
                estado = fila.get('procesamiento_pdf', {}).get('estado')
                if estado == 'listo': break
                assert estado != 'fallido', fila.get('procesamiento_pdf')
                time.sleep(3)
            else:
                raise RuntimeError('El worker no terminó el PDF dentro del tiempo de prueba.')
            with SesionDB() as db:
                paginas = db.execute(text('SELECT paginas FROM procesamiento_pdf WHERE recepcion_id=:id'), {'id':rid}).scalar_one()
            assert '120' in ' '.join(p['texto'] for p in paginas), 'No se reconoció la cifra de control.'
            if etiqueta == 'ocr': assert paginas[0]['origen'] == 'ocr'
            print(json.dumps({'prueba':'worker_' + etiqueta, 'estado':'ok', 'paginas':len(paginas)}), flush=True)
            r = http.post('/api/recepcion/expedientes', json={
                'documento_id':rid, 'procedimiento':'UFI', 'fecha_ingreso':settings.hoy().isoformat()})
            assert r.status_code == 201, (r.status_code, r.text[:500])
            tid = r.json()['tramite_id']
            r = http.get('/api/tramites/' + tid); r.raise_for_status()
            ficha = r.json()
            assert ficha['simulado'] is True
            r = http.get('/api/documentos/' + rid + '/contenido?formato=pdf'); r.raise_for_status()
            assert hashlib.sha256(r.content).digest() == hashlib.sha256(contenido).digest()
            r = http.post('/api/tramites/' + tid + '/asignaciones', json={
                'usuario_id':'qa-analista', 'version':ficha['version'], 'motivo':'Derivación en prueba técnica QA'})
            assert r.status_code == 201, (r.status_code, r.text[:500])
            with cliente('qa-analista') as analista:
                r = analista.get('/api/tramites/' + tid); r.raise_for_status()
                assert r.json()['id'] == tid
                r = analista.get('/api/recepcion/catalogos')
                assert r.status_code == 403
                analista.delete('/api/sesion')
            with cliente('qa-eps') as eps:
                r = eps.get('/api/eps/tramites/' + tid); r.raise_for_status()
                assert r.json()['id'] == tid
                assert eps.get('/api/recepcion').status_code == 403
                eps.delete('/api/sesion')
            assert http.post('/api/agente/chat', json={'tramite_id':tid,'pregunta':'prueba QA'}).status_code == 503
            print(json.dumps({'prueba':'incorporacion_asignacion_descarga_y_permisos', 'estado':'ok',
                              'expediente_id':tid,'tipo_pdf':etiqueta}), flush=True)
        http.delete('/api/sesion')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
