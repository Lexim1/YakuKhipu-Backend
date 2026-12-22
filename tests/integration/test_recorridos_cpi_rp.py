"""Casos de aceptación con peticiones HTTP y transacciones independientes."""
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.cookies import SimpleCookie
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.auth import sesion
from app.core.config import settings
from app.core.db import get_db
from app.main import app
from app.models import Usuario


@pytest.fixture
def portal(monkeypatch):
    url = os.environ["VERIFY_DATABASE_URL"]
    owner = create_engine(url)
    api = create_engine(url, connect_args={"options": "-c role=yakukhipu_final_api"})
    origen = "https://portal.test"
    monkeypatch.setattr(settings, "app_env", "qa")
    monkeypatch.setattr(settings, "portal_origin", origen)
    monkeypatch.setattr(settings, "secret_key", "sesiones-locales-aisladas-de-integracion")

    def peticion_db():
        with Session(api) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, peticion_db)
    try:
        with ExitStack() as stack, Session(owner) as db:
            empresas = list(db.scalars(text("SELECT id FROM eps ORDER BY id LIMIT 2")))
            roles = {"coor": "coordinacion_dre", "jefe": "jefatura_dre", "analista": "analista_srt",
                     "eps": "eps", "otra": "eps"}
            clientes, ids = {}, {}
            for nombre, rol in roles.items():
                usuario = Usuario(id=uuid4().hex, nombre_visible=nombre, perfil="eps" if rol=="eps" else "sunass",
                                  eps_id=empresas[int(nombre=="otra")] if rol=="eps" else None, rol_id=rol)
                db.add(usuario)
                db.flush()
                respuesta = Response()
                sesion.abrir(respuesta, usuario, db)
                ids[nombre] = usuario.id
                cookie = SimpleCookie(respuesta.headers["set-cookie"])
                cliente = stack.enter_context(TestClient(app, base_url=origen, headers={"Origin": origen}))
                cliente.cookies.set(sesion.COOKIE, cookie[sesion.COOKIE].value)
                clientes[nombre] = cliente
            yield clientes, ids, empresas[0]
    finally:
        api.dispose()
        owner.dispose()


RECORRIDOS = {
    "UFI": ["Solicitud", "Deriva a SRT", "Asigna equipo", "Verifica requisitos TUPA", "Evalúa información",
            "Informe único", "Memo a GG", "Eleva al CD", "Resolución"],
    "CPI": ["Solicitud", "Deriva a SRT", "Asigna equipo", "Verifica requisitos TUPA", "Evalúa información",
            "Informe y proyecto de resolución", "Firma SRT y memo a GG", "Resolución"],
    "RP": ["Inicio", "Evaluación", "Difusión aprobada", "Audiencia pública", "Comentarios",
           "Informe, estudio y proyecto final", "Firma SRT y memo a GG", "Resolución tarifaria"],
}


@pytest.mark.parametrize("procedimiento", ["CPI", "UFI", "RP"])
@pytest.mark.parametrize("cierre", ["autorizado", "no_autorizado", "archivo"])
def test_recorrido_documentado(portal, procedimiento, cierre):
    clientes, ids, eps = portal
    fecha = "2026-01-16"

    def enviar(rol, metodo, ruta, codigo=200, **datos):
        r = clientes[rol].request(metodo, ruta, **datos)
        assert r.status_code == codigo, (metodo, ruta, r.status_code, r.text[:400])
        return r.json() if r.content else None

    def recibir(titulo):
        ref = uuid4().hex
        return enviar("coor","POST","/api/recepcion",201,headers={"Idempotency-Key":ref},
                      json={"titulo":titulo,"referencia":ref,"eps_id":eps,"fecha_documento":fecha,
                            "texto":f"Sustento documental del caso de aceptación: {titulo}."})["id"]

    solicitud = recibir(RECORRIDOS[procedimiento][0])
    alta = enviar("coor","POST","/api/recepcion/expedientes",201,
                  json={"documento_id":solicitud,"procedimiento":procedimiento,"fecha_ingreso":fecha})
    tid = alta["tramite_id"]
    ruta = "/api/tramites/" + tid
    externa = "/api/eps/tramites/" + tid

    def ficha():
        return enviar("coor","GET",ruta)

    def incorporar(titulo):
        doc = recibir(titulo)
        enviar("coor","POST","/api/recepcion/incorporaciones",204,json={
            "documento_id":doc,"tramite_id":tid,"tipo_actuacion":titulo,"version":ficha()["version"]})
        return doc

    def compartir(doc):
        enviar("coor","PUT",ruta+"/documentos/"+doc+"/visibilidad",json={
            "visibilidad":"partes","motivo":"Revisión documentada","version":ficha()["version"]})

    def acto(rol, tipo, doc, codigo=200, **extra):
        return enviar(rol,"POST",ruta+"/eventos",codigo,json={
            "tipo":tipo,"documento_id":doc,"fecha_acreditada":fecha,"version":ficha()["version"],**extra})

    assert ficha()["etapa"] == RECORRIDOS[procedimiento][0]
    enviar("analista","GET",ruta,404)
    enviar("otra","GET",externa,404)
    enviar("coor","POST",ruta+"/asignaciones",201,json={
        "usuario_id":ids["analista"],"motivo":"Evaluación técnica","version":ficha()["version"]})
    pasos = RECORRIDOS[procedimiento]
    for numero, titulo in enumerate(pasos[1:], 2):
        doc = incorporar(titulo)
        internos = {"CPI": {4,5,6}, "UFI": {4,5}, "RP": {2,6}}[procedimiento]
        if numero not in internos:
            acto("analista","avanzar_paso",doc,403)
        if numero == 2:
            # Ambas peticiones parten de la misma versión en conexiones distintas.
            cuerpo = {"tipo":"avanzar_paso","documento_id":doc,"fecha_acreditada":fecha,"version":ficha()["version"]}
            barrera = Barrier(2)
            def avanzar(rol):
                barrera.wait(timeout=10)
                return clientes[rol].post(ruta+"/eventos",json=cuerpo,headers={"Idempotency-Key":rol})
            with ThreadPoolExecutor(max_workers=2) as pool:
                resultados = dict(zip(("coor","jefe"),pool.map(avanzar,("coor","jefe"))))
            assert sorted(r.status_code for r in resultados.values()) == [200,409]
            ganador = next(rol for rol,r in resultados.items() if r.status_code==200)
            avance = enviar(ganador,"POST",ruta+"/eventos",json=cuerpo,headers={"Idempotency-Key":ganador})
        else:
            avance = acto("analista" if numero in internos else "coor","avanzar_paso",doc)
        assert avance["etapa"] == titulo
        assert avance["flujo"]["pasos"][numero-1]["estado"] == "actual"
        if cierre == "archivo" and numero == 4:
            compartir(doc)
            acto("analista", "cerrar_expediente", doc, 403, detalle="Archivo documentado")
            archivado = acto("jefe", "cerrar_expediente", doc, detalle="Archivo documentado")
            assert archivado["estado"] == "concluido"
            assert enviar("jefe", "GET", ruta+"/acciones")["items"] == []
            assert enviar("eps", "GET", externa)["siguiente_accion"] is None
            return
        if procedimiento=="RP" and numero in (4,5):
            assert avance["estado"] == "en_consulta"
        if (procedimiento=="CPI" and numero==4) or (procedimiento=="RP" and numero in {2,5}):
            oficio = incorporar("Oficio de requerimiento")
            compartir(oficio)
            tipo = "requerir_subsanacion" if procedimiento=="CPI" else "requerir_informacion"
            acto("analista",tipo,oficio,plazo_dias=3,requisitos=["Precisar sustento"])
            detalle = enviar("eps","GET",externa)
            assert detalle["siguiente_accion"]["fecha_limite"] is None
            enviar("eps","POST",externa+"/respuestas",json={"referencia_presentada":"Cargo de respuesta",
                   "fecha_presentacion":fecha,"canal":"Mesa de Partes","version":detalle["version"]})
            acto("analista","verificar_respuesta",oficio,422)
            respuesta = incorporar("Respuesta de la EPS")
            compartir(respuesta)
            verificada = acto("analista","verificar_respuesta",respuesta)
            if procedimiento=="RP" and numero==5:
                assert verificada["estado"] == "en_consulta"
                assert enviar("eps","GET",externa)["estado"] == "en_consulta"
            assert enviar("eps","GET",externa)["respuesta_informada"]["verificada"]
        if numero == 6:
            assert acto("analista","registrar_informe",doc)["etapa"] == titulo

    acto("jefe","resolver",doc,422,resultado="autorizado")
    compartir(doc)
    acto("analista","resolver",doc,403,resultado="autorizado")
    final = acto("jefe","resolver",doc,resultado=cierre)
    assert final["estado"] == cierre and all(p["estado"]=="hecho" for p in final["flujo"]["pasos"])
    assert enviar("eps","GET",externa)["siguiente_accion"] is None
    enviar("otra","GET","/api/documentos/"+doc+"/contenido",404)
    eventos = enviar("jefe","GET",ruta+"/eventos")["items"]
    assert sum(e["tipo"]=="avanzar_paso" for e in eventos) == len(pasos)-1
    assert [e["documento_id"] for e in eventos if e["tipo"]=="resolver"] == [doc]
    assert enviar("jefe","GET",ruta+"/acciones")["items"] == []


def test_asignacion_concurrente_y_sesion_independiente(portal):
    clientes, ids, eps = portal
    coor = clientes['coor']
    origen = 'https://portal.test'
    ref = uuid4().hex
    recibido = coor.post('/api/recepcion', headers={'Idempotency-Key': ref}, json={
        'titulo': 'Asignación concurrente', 'referencia': ref, 'eps_id': eps,
        'fecha_documento': '2026-01-16', 'texto': 'Sustento de aceptación.'})
    assert recibido.status_code == 201, recibido.text
    alta = coor.post('/api/recepcion/expedientes', json={'documento_id': recibido.json()['id'],
        'procedimiento': 'UFI', 'fecha_ingreso': '2026-01-16'})
    assert alta.status_code == 201, alta.text
    ruta = '/api/tramites/' + alta.json()['tramite_id']
    version = coor.get(ruta).json()['version']
    barrera = Barrier(2)
    def asignar(rol):
        barrera.wait(timeout=10)
        return clientes[rol].post(ruta+'/asignaciones', json={
            'usuario_id': ids['analista'], 'version': version, 'motivo': 'Revisión técnica'})
    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(asignar, ('coor', 'jefe')))
    assert sorted(r.status_code for r in resultados) == [201, 409]
    with Session(create_engine(os.environ['VERIFY_DATABASE_URL'])) as db:
        usuario = db.get(Usuario, ids['coor'])
        respuesta = Response()
        sesion.abrir(respuesta, usuario, db)
        cookie = SimpleCookie(respuesta.headers['set-cookie'])
        with TestClient(app, base_url=origen, headers={'Origin': origen}) as otra:
            otra.cookies.set(sesion.COOKIE, cookie[sesion.COOKIE].value)
            assert otra.get('/api/sesion').status_code == 200
            assert coor.delete('/api/sesion').status_code == 204
            assert coor.get('/api/sesion').status_code == 401
            assert otra.get('/api/sesion').status_code == 200
