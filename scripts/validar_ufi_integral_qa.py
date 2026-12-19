"""Prueba de aceptación de un expediente UFI ficticio en el QA oficial."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from getpass import getpass
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import httpx
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

PORTAL = 'https://yakukhipu-qa.onrender.com'
ACCESO = 'https://yakukhipu-qa-acceso.onrender.com'
REALM = '/realms/yakukhipu-qa/'
ROLES = {'jefatura': 'jefatura_dre', 'coordinacion': 'coordinacion_dre',
         'analista': 'analista_srt', 'eps': 'eps'}


class FalloQA(Exception):
    """Una comprobación de aceptación no se cumplió."""


def exigir(condicion, mensaje):
    if not condicion:
        raise FalloQA(mensaje)


class Formulario(HTMLParser):
    accion = None

    def handle_starttag(self, tag, atributos):
        campos = dict(atributos)
        if tag == 'form' and campos.get('id') == 'kc-form-login':
            self.accion = campos.get('action')


def origen(url):
    u = urlsplit(url)
    return f'{u.scheme}://{u.netloc}'


def seguir(cliente, respuesta):
    for _ in range(8):
        if not respuesta.is_redirect:
            return respuesta
        destino = urljoin(str(respuesta.url), respuesta.headers['location'])
        exigir(origen(destino) in {PORTAL, ACCESO}, 'Redirección fuera del QA autorizado')
        respuesta = cliente.get(destino)
    raise FalloQA('Demasiadas redirecciones durante el ingreso')


def api(cliente, metodo, ruta, esperado, **datos):
    respuesta = cliente.request(metodo, ruta, **datos)
    if respuesta.status_code != esperado:
        try:
            detalle = respuesta.json().get('detail')
        except (ValueError, AttributeError):
            detalle = None
        raise FalloQA(f'{metodo} {ruta}: HTTP {respuesta.status_code}, esperado {esperado}. '
                      f'{detalle if isinstance(detalle, str) else ""}')
    return respuesta


def entrar(cliente, perfil, clave):
    pantalla = seguir(cliente, cliente.get('/api/auth/login'))
    form = Formulario()
    form.feed(pantalla.text)
    exigir(pantalla.is_success and form.accion, f'Keycloak no mostró el ingreso de {perfil}')
    accion = urljoin(str(pantalla.url), form.accion)
    exigir(origen(accion) == ACCESO and urlsplit(accion).path == REALM + 'login-actions/authenticate',
           'El destino del formulario no corresponde a Keycloak QA')
    vuelta = seguir(cliente, cliente.post(accion, data={'username': 'qa.' + perfil, 'password': clave}))
    exigir(vuelta.is_success and origen(str(vuelta.url)) == PORTAL, f'Keycloak no autenticó a {perfil}')
    sesion = api(cliente, 'GET', '/api/sesion', 200).json()
    exigir(sesion['rol_id'] == ROLES[perfil] and sesion['usuario_id'] == 'qa-' + perfil,
           f'La sesión no corresponde a qa.{perfil}')
    return sesion


def generar_pdf(titulo, cifra, escaneado):
    lineas = ['MATERIAL FICTICIO DE QA', titulo, cifra]
    salida = BytesIO()
    if escaneado:
        imagen = Image.new('RGB', (1700, 800), 'white')
        ImageDraw.Draw(imagen).multiline_text((80, 110), '\n'.join(lineas), fill='black',
                                              font=ImageFont.load_default(size=52), spacing=36)
        imagen.save(salida, format='PDF', resolution=150)
    else:
        escritor = PdfWriter()
        pagina = escritor.add_blank_page(width=595, height=842)
        helvetica = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                      NameObject('/Subtype'): NameObject('/Type1'),
                                      NameObject('/BaseFont'): NameObject('/Helvetica')})
        pagina[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/F1'): helvetica})})
        contenido = DecodedStreamObject()
        instrucciones = 'BT /F1 18 Tf 42 755 Td ' + ' 0 -30 Td '.join(f'({linea}) Tj' for linea in lineas) + ' ET'
        contenido.set_data(instrucciones.encode('ascii'))
        pagina[NameObject('/Contents')] = escritor._add_object(contenido)
        escritor.write(salida)
    return salida.getvalue()


class Recorrido:
    def __init__(self, actores, sesiones, evidencia):
        self.actores, self.sesiones, self.evidencia = actores, sesiones, evidencia
        self.base = datetime.now(timezone(timedelta(hours=-5))).date() - timedelta(days=20)
        self.pdfs = {}
        self.ruta = ''

    def registrar(self, prueba, **datos):
        registro = {'prueba': prueba, **datos}
        self.evidencia['pruebas'].append(registro)
        print(json.dumps(registro, ensure_ascii=False), flush=True)

    def fecha(self, dia):
        return (self.base + timedelta(days=dia)).isoformat()

    def pedir(self, rol, metodo, ruta, estado, **datos):
        return api(self.actores[rol], metodo, ruta, estado, **datos)

    def ficha(self):
        return self.pedir('jefatura', 'GET', self.ruta, 200).json()

    def pdf(self, clave, titulo, dia, escaneo=False, cifra='120 MEDIDORES'):
        referencia = f'{self.evidencia["referencia"]}-{clave}'
        contenido = generar_pdf(titulo, cifra, escaneo)
        respuesta = self.pedir('coordinacion', 'POST', '/api/recepcion/pdf', 202,
                               data={'titulo': titulo, 'referencia': referencia, 'fecha_documento': self.fecha(dia),
                                     'eps_id': self.sesiones['eps']['eps_id'], 'simulado': 'true'},
                               files={'archivo': (clave + '.pdf', contenido, 'application/pdf')})
        did = respuesta.json()['id']
        sha = hashlib.sha256(contenido).hexdigest()
        self.pdfs[did] = sha
        self.evidencia['documentos'][clave] = dict(id=did, referencia=referencia, sha256=sha, escaneo=escaneo)
        limite = time.monotonic() + 180
        while time.monotonic() < limite:
            items = self.pedir('coordinacion', 'GET', '/api/recepcion', 200).json()['items']
            trabajo = next((f.get('procesamiento_pdf') for f in items if f['id'] == did), None)
            if trabajo and trabajo['estado'] == 'listo':
                self.registrar('PDF listo', documento=clave, paginas=trabajo['paginas'])
                return did
            exigir(not trabajo or trabajo['estado'] != 'fallido', f'Falló el PDF {clave}')
            time.sleep(2)
        raise FalloQA(f'El worker no terminó el PDF {clave}')

    def incorporar(self, did, motivo):
        self.pedir('coordinacion', 'POST', '/api/recepcion/incorporaciones', 204,
                  json={'documento_id': did, 'tramite_id': self.evidencia['expediente'],
                        'tipo_actuacion': motivo, 'version': self.ficha()['version']})

    def documento(self, did, rol='eps', formato='texto', estado=200):
        return self.pedir(rol, 'GET', f'/api/documentos/{did}/contenido', estado, params={'formato': formato})

    def compartir(self, did):
        self.documento(did, estado=404)
        self.pedir('coordinacion', 'PUT', f'{self.ruta}/documentos/{did}/visibilidad', 200,
                   json={'visibilidad': 'partes', 'motivo': 'Revisión de un documento ficticio',
                         'version': self.ficha()['version']})
        descarga = self.documento(did, formato='pdf')
        exigir(hashlib.sha256(descarga.content).hexdigest() == self.pdfs[did],
               'El PDF descargado difiere del recibido')
        self.registrar('Documento privado hasta revisión y descarga íntegra', documento=did)

    def acto(self, rol, tipo, did, dia, estado=200, version=None, **extras):
        version = self.ficha()['version'] if version is None else version
        respuesta = self.pedir(rol, 'POST', self.ruta + '/eventos', estado,
                               json={'tipo': tipo, 'documento_id': did, 'fecha_acreditada': self.fecha(dia),
                                     'version': version, **extras})
        self.registrar(tipo, rol=rol, documento=did, http=estado)
        return respuesta.json()

    def avanzar(self, clave, titulo, dia, rol, etapa):
        doc = self.pdf(clave, titulo, dia)
        self.incorporar(doc, titulo)
        actual = self.acto(rol, 'avanzar_paso', doc, dia)
        exigir(actual['etapa'] == etapa, f'Etapa esperada: {etapa}')

    def ejecutar(self):
        exigir(self.sesiones['eps']['eps_id'] == 'qa:eps-emapa-san-martin', 'EPS fuera de la instalación ficticia')
        solicitud = self.pdf('solicitud', 'SOLICITUD UFI FICTICIA', 0, escaneo=True)
        nuevo = self.pedir('jefatura', 'POST', '/api/recepcion/expedientes', 201,
                           json={'documento_id': solicitud, 'procedimiento': 'UFI',
                                 'fecha_ingreso': self.fecha(0)}).json()
        self.evidencia['expediente'] = nuevo['tramite_id']
        self.ruta = '/api/tramites/' + nuevo['tramite_id']
        ruta_eps = '/api/eps/tramites/' + nuevo['tramite_id']
        inicial = self.ficha()
        exigir(inicial['simulado'] and inicial['etapa'] == 'Solicitud', 'El caso no inició como solicitud ficticia')
        texto = self.documento(solicitud, 'jefatura').json()['paginas'][0]['texto']
        exigir(re.search(r'120\s+MEDIDORES', texto, re.I), 'El OCR no recuperó la cifra de control')
        self.registrar('Ingreso y control OCR', expediente=nuevo['tramite_id'])
        self.compartir(solicitud)
        self.pedir('analista', 'GET', self.ruta, 404)
        self.pedir('eps', 'GET', '/api/recepcion/catalogos', 403)
        self.registrar('Denegaciones antes de asignación y para operación interna')

        self.avanzar('derivacion', 'PROVEIDO DRE FICTICIO', 1, 'jefatura', 'Deriva a SRT')
        asignacion = self.pdf('asignacion', 'PROVEIDO SRT FICTICIO', 2)
        self.incorporar(asignacion, 'Asignación de equipo')
        version = self.ficha()['version']
        self.pedir('coordinacion', 'POST', self.ruta + '/asignaciones', 201,
                   json={'usuario_id': self.sesiones['analista']['usuario_id'], 'version': version,
                         'motivo': 'Derivación de práctica'})
        self.pedir('analista', 'GET', self.ruta, 200)
        self.acto('coordinacion', 'avanzar_paso', asignacion, 2, estado=409, version=version)
        self.acto('coordinacion', 'avanzar_paso', asignacion, 2)
        self.avanzar('tupa', 'REVISION DE REQUISITOS FICTICIA', 3, 'analista', 'Verifica requisitos TUPA')

        oficio = self.pdf('oficio', 'REQUERIMIENTO FICTICIO', 4)
        self.incorporar(oficio, 'Oficio de subsanación')
        requerimiento = {'plazo_dias': 10, 'requisitos': ['Costos unitarios de práctica']}
        self.acto('analista', 'requerir_subsanacion', oficio, 4, estado=422, **requerimiento)
        self.compartir(oficio)
        self.acto('analista', 'requerir_subsanacion', oficio, 4, **requerimiento)
        ficha_eps = self.pedir('eps', 'GET', ruta_eps, 200).json()
        accion = ficha_eps['siguiente_accion']
        exigir(accion['fecha_limite'] is None and accion['fecha_texto'] == 'Por validar',
               'Se calculó un vencimiento sin notificación ni calendario')
        self.registrar('Plazo queda pendiente sin evidencia oficial')
        aviso = self.pedir('eps', 'POST', ruta_eps + '/respuestas', 200,
                           json={'referencia_presentada': self.evidencia['referencia'] + '-respuesta',
                                 'fecha_presentacion': self.fecha(5), 'canal': 'Mesa de Partes ficticia',
                                 'version': ficha_eps['version']}).json()
        exigir(aviso['respuesta_informada']['verificada'] is False, 'La respuesta se verificó sin revisión')
        self.acto('analista', 'verificar_respuesta', oficio, 5, estado=422)
        respuesta = self.pdf('respuesta', 'RESPUESTA EPS FICTICIA', 5)
        self.incorporar(respuesta, 'Respuesta de la EPS')
        self.compartir(respuesta)
        self.acto('analista', 'verificar_respuesta', respuesta, 5)
        exigir(self.pedir('eps', 'GET', ruta_eps, 200).json()['respuesta_informada']['verificada'],
               'La EPS no recibió la verificación')
        self.avanzar('evaluacion', 'EVALUACION FICTICIA', 6, 'analista', 'Evalúa información')
        informe = self.pdf('informe', 'INFORME SRT FICTICIO', 7)
        self.incorporar(informe, 'Informe SRT')
        exigir(self.acto('analista', 'registrar_informe', informe, 7)['etapa'] == 'Evalúa información',
               'El informe avanzó una actuación externa')
        self.documento(informe, formato='pdf', estado=404)
        self.avanzar('visado', 'CONSTANCIA FICTICIA DE INFORME UNICO', 8, 'jefatura', 'Informe único')
        self.avanzar('memo', 'MEMORANDO FICTICIO', 9, 'jefatura', 'Memo a GG')
        self.avanzar('elevacion', 'ELEVACION FICTICIA', 10, 'coordinacion', 'Eleva al CD')

        rcd = self.pdf('resolucion', 'RESOLUCION FICTICIA PARCIAL', 11, cifra='80 MEDIDORES')
        self.incorporar(rcd, 'Resolución de práctica')
        self.acto('jefatura', 'avanzar_paso', rcd, 11)
        decision = {'resultado': 'autorizado', 'alcance_autorizacion': 'parcial'}
        self.acto('jefatura', 'resolver', rcd, 11, estado=422, **decision)
        self.compartir(rcd)
        self.acto('analista', 'resolver', rcd, 11, estado=403, **decision)
        final = self.acto('jefatura', 'resolver', rcd, 11, **decision)
        eps_final = self.pedir('eps', 'GET', ruta_eps, 200).json()
        exigir(final['estado'] == 'autorizado' and eps_final['estado_texto'] == 'Autorizado parcialmente'
               and eps_final['siguiente_accion'] is None, 'La resolución no llegó correctamente a EPS')
        exigir('80 MEDIDORES' in self.documento(rcd).json()['paginas'][0]['texto'], 'La cifra resuelta cambió')
        eventos = self.pedir('jefatura', 'GET', self.ruta + '/eventos', 200).json()['items']
        resoluciones = [a for a in eventos if a['tipo'] == 'resolver']
        exigir(len(resoluciones) == 1 and resoluciones[0]['documento_id'] == rcd
               and resoluciones[0]['fecha'] == self.fecha(11) and resoluciones[0]['verificada'],
               'La resolución perdió la fecha o el sustento en el historial')
        exigir(sum(a['tipo'] == 'avanzar_paso' for a in eventos) == 8, 'Faltan transiciones UFI en el historial')
        self.pedir('eps', 'POST', self.ruta + '/eventos', 403,
                  json={'tipo': 'resolver', 'version': final['version']})
        self.evidencia['historial'] = eventos
        self.registrar('Resolución parcial con trazabilidad completa', actuaciones=len(eventos))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', required=True)
    parser.add_argument('--evidencia', required=True, type=Path)
    args = parser.parse_args()
    evidencia = {'entorno': 'qa', 'referencia': 'QA-UFI-' + uuid4().hex[:10].upper(),
                 'fecha_utc': datetime.now(timezone.utc).isoformat(), 'pruebas': [], 'documentos': {}}
    try:
        with ExitStack() as stack:
            anonimo = stack.enter_context(httpx.Client(base_url=PORTAL, timeout=45))
            version = api(anonimo, 'GET', '/qa/version', 200).json()
            evidencia['version'] = version
            exigir(version['entorno'] == 'qa' and version['backend_commit'] == args.backend,
                   'QA no sirve el candidato esperado')
            api(anonimo, 'GET', '/ready', 200)
            api(anonimo, 'GET', '/api/sesion', 401)
            actores, sesiones = {}, {}
            try:
                for rol in ROLES:
                    clave = getpass(f'Contraseña de qa.{rol}: ')
                    exigir(bool(clave), f'Falta la contraseña de qa.{rol}')
                    cliente = stack.enter_context(httpx.Client(
                        base_url=PORTAL, headers={'Origin': PORTAL}, timeout=45))
                    sesiones[rol] = entrar(cliente, rol, clave)
                    actores[rol] = cliente
                    evidencia['pruebas'].append({'prueba': 'Ingreso OIDC', 'rol': rol})
                    del clave
                Recorrido(actores, sesiones, evidencia).ejecutar()
            finally:
                for rol, cliente in actores.items():
                    try:
                        api(cliente, 'DELETE', '/api/sesion', 204)
                        api(cliente, 'GET', '/api/sesion', 401)
                        evidencia['pruebas'].append({'prueba': 'Sesión de portal cerrada', 'rol': rol})
                    except (FalloQA, httpx.HTTPError):
                        evidencia.setdefault('cierres_no_verificados', []).append(rol)
                    finally:
                        cliente.cookies.clear()
            exigir(not evidencia.get('cierres_no_verificados'), 'No se completó el cierre de todas las sesiones')
            exigir(api(anonimo, 'GET', '/qa/version', 200).json() == version,
                   'La versión de QA cambió durante el recorrido')
        evidencia['resultado'] = 'aprobado'
    except FalloQA as exc:
        evidencia.update(resultado='fallo', error=str(exc))
    except httpx.HTTPError as exc:
        evidencia.update(resultado='fallo', error=f'Conexión con QA: {type(exc).__name__}')
    finally:
        args.evidencia.write_text(json.dumps(evidencia, ensure_ascii=False, indent=2), encoding='utf-8')
    print(evidencia.get('error', 'Recorrido aprobado'), flush=True)
    return 0 if evidencia.get('resultado') == 'aprobado' else 1


if __name__ == '__main__':
    raise SystemExit(main())
