import os
from datetime import date
from http.cookies import SimpleCookie
from uuid import uuid4

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import sesion
from app.core.config import settings
from app.core.db import Base, get_db
from app.main import app
from app.models import Usuario
from app.modules.operaciones import registrar_procedencia


@pytest.fixture
def base():
    engine = create_engine(os.environ["VERIFY_DATABASE_URL"])
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
                yield db
        finally:
            tx.rollback()
    engine.dispose()


def test_portal_conserva_escrituras_sin_borrar_expedientes(base):
    for tabla in ('tramite', 'documento', 'fragmento', 'documento_recibido', 'fuente',
                  'lote_importacion', 'registro_fuente', 'publicacion', 'alerta', 'encargo',
                  'conversacion', 'mensaje'):
        assert not base.scalar(text("SELECT has_table_privilege('yakukhipu_final_api', :t, 'DELETE')"), {'t': tabla})
    for tabla in ('tramite', 'documento'):
        for permiso in ('SELECT', 'INSERT', 'UPDATE'):
            assert base.scalar(text("SELECT has_table_privilege('yakukhipu_final_api', :t, :p)"), {'t': tabla, 'p': permiso})
    for tabla in ('fuente', 'lote_importacion'):
        assert not base.scalar(text("SELECT has_table_privilege('yakukhipu_final_api', :t, 'UPDATE')"), {'t': tabla})


def test_documentos_y_plazos_del_mismo_expediente(base):
    documentos = base.execute(text("""SELECT DISTINCT ON (tramite_id) id,tramite_id FROM documento
        ORDER BY tramite_id,id LIMIT 2""")).all()
    (doc, tramite), (ajeno, otro) = documentos
    fuente = base.scalar(text("SELECT fuente_id FROM registro_fuente WHERE canonical_id=:id"), {"id": doc})
    valores = dict(id=uuid4().hex, tramite=tramite, doc=doc, otro=otro, fuente=fuente)
    base.execute(text("""INSERT INTO plazo(id,tramite_id,tipo,fuente_id,regla)
        VALUES (:id,:tramite,'oficio',:fuente,'Control')"""), valores)

    def rechazado(sentencia, parametros, restriccion):
        with pytest.raises(IntegrityError) as error, base.begin_nested():
            base.execute(text(sentencia), parametros)
        assert error.value.orig.sqlstate == "23503"
        assert error.value.orig.diag.constraint_name == restriccion

    for tabla, campos, valores_sql in [
        ("suspension","inicio,fin","CURRENT_DATE,CURRENT_DATE"),
        ("prorroga","fecha_notificacion,dias","CURRENT_DATE,1"),
    ]:
        insertar = f"INSERT INTO {tabla}(id,plazo_id,documento_id,{campos}) VALUES (:id,:id,:doc,{valores_sql})"
        rechazado(insertar, {**valores,"doc":ajeno}, tabla+"_documento_expediente")
        base.execute(text(insertar), valores)
        assert base.scalar(text(f"SELECT tramite_id FROM {tabla} WHERE id=:id"), valores) == tramite
    # Un documento aún sin propuesta permite distinguir la FK del conflicto de PK.
    base.execute(text("DELETE FROM propuesta_agente WHERE documento_id=:doc"), valores)
    rechazado("INSERT INTO propuesta_agente(documento_id,tramite_id) VALUES (:doc,:otro)",
              valores, "propuesta_documento_expediente")
    rechazado("""INSERT INTO documento_recibido(id,datos) VALUES (:id,'{"eps_id":"empresa-inexistente"}')""",
              valores, "recepcion_eps")


def test_tipos_y_nulabilidad_orm_postgresql(base):
    conexion = base.connection()
    inspector = inspect(conexion)
    for tabla in Base.metadata.tables.values():
        fisicas = {c["name"]:c for c in inspector.get_columns(tabla.name,schema=tabla.schema)}
        for columna in tabla.columns:
            fisica = fisicas[columna.name]
            assert columna.nullable == fisica["nullable"], str(columna)
            assert (columna.type.compile(dialect=conexion.dialect)
                    == fisica["type"].compile(dialect=conexion.dialect)), str(columna)


@pytest.mark.parametrize("procedimiento,etapa", [("CPI",None),("RP","inicio")])
def test_api_vencimiento_con_evidencia_y_calendario(base, monkeypatch, procedimiento, etapa):
    monkeypatch.setattr(type(settings), "hoy", lambda self: date(2026,1,12))
    monkeypatch.setattr(settings,"app_env","qa")
    monkeypatch.setattr(settings,"secret_key","sesiones-locales-aisladas-de-integracion")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: base)
    tid, doc, regla = (uuid4().hex for _ in range(3))
    v = dict(id=tid, tramite=tid, doc=doc, fuente=doc, regla=regla, proc=procedimiento, etapa=etapa)
    for clave in (tid, doc):
        registrar_procedencia(base, clave, "b"*64, "{}")
    base.execute(text("""INSERT INTO tramite(id,eps_id,titulo,procedimiento,estado,etapa,fecha_inicio)
        SELECT :id,id,'Caso de cómputo',:proc,'en_evaluacion','Inicio','2026-01-02'
        FROM eps ORDER BY id LIMIT 1"""), v)
    base.execute(text("INSERT INTO documento(id,tramite_id,titulo) VALUES (:doc,:id,'Cargo del caso de prueba')"), v)
    base.execute(text("""INSERT INTO regla_plazo(id,procedimiento,etapa,evento_inicial,dias,fuente,validada,vigente_desde)
        VALUES (:regla,:proc,:etapa,'notificacion',3,'Regla exclusiva del caso de aceptación',true,'2026-01-01')"""), v)
    base.execute(text("""INSERT INTO plazo(id,tramite_id,tipo,fuente_id,documento_id,regla,regla_id,etapa,
        evento_inicial,fecha_inicio,fecha_notificacion,dias,validado)
        VALUES (:id,:tramite,'normativo',:fuente,:doc,'Control',:regla,:etapa,'notificacion','2026-01-05','2026-01-05',3,true)"""), v)
    base.execute(text("""INSERT INTO calendario_dia(fecha,laborable,validado,fuente_id)
        SELECT d::date,extract(isodow FROM d)<=5,true,:doc FROM generate_series(
        date '2026-01-06',date '2026-01-12', interval '1 day') d
        ON CONFLICT (fecha) DO UPDATE SET laborable=excluded.laborable,validado=true,fuente_id=excluded.fuente_id"""), v)
    base.execute(text("""INSERT INTO suspension(id,plazo_id,documento_id,inicio,fin,validada)
        VALUES (:id,:id,:doc,'2026-01-07','2026-01-07',true)"""), v)
    base.execute(text("""INSERT INTO prorroga(id,plazo_id,documento_id,fecha_notificacion,dias,validada)
        VALUES (:id,:id,:doc,'2026-01-08',1,true)"""), v)
    respuesta = Response()
    sesion.abrir(respuesta,base.get(Usuario,"integracion-jefatura"),base)
    cookie = SimpleCookie(respuesta.headers["set-cookie"])
    base.execute(text("SET LOCAL ROLE yakukhipu_final_api"))
    with TestClient(app, base_url="https://portal.test") as cliente:
        cliente.cookies.set(sesion.COOKIE,cookie[sesion.COOKIE].value)
        def reloj():
            r = cliente.get("/api/tramites/"+tid)
            assert r.status_code == 200, r.text[:300]
            return r.json()["plazo_detalle"]

        resultado = reloj()
        assert resultado["validacion"] == "validado"
        assert resultado["dias_totales"] == resultado["dias_usados"] == 4
        assert resultado["fecha_limite"] == "2026-01-12"
        base.execute(text("RESET ROLE"))
        for cambio in [
            "UPDATE regla_plazo SET vigente_hasta='2026-01-04' WHERE id=:regla",
            "UPDATE regla_plazo SET validada=false WHERE id=:regla",
            "UPDATE plazo SET fecha_notificacion=NULL WHERE id=:id",
            "UPDATE calendario_dia SET validado=false WHERE fecha='2026-01-08'",
            "UPDATE suspension SET validada=false WHERE id=:id",
        ]:
            sp = base.begin_nested()
            base.execute(text(cambio), v)
            incompleto = reloj()
            assert incompleto["validacion"] == "pendiente_de_validacion" and incompleto["fecha_limite"] is None
            sp.rollback()
