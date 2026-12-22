"""Pruebas de idempotencia, limpieza de huérfanos y detección de duplicados en recepción."""
import hashlib
import pytest
from sqlalchemy.exc import OperationalError

from app.modules import archivos_pdf
from app.modules.operaciones import normalizar_referencia
from test_api_actores import entorno, entrar  # noqa: F401


def _fake_storage(monkeypatch):
    subidos = []
    eliminados = []

    def almacenar(archivo):
        info = archivos_pdf.inspeccionar(archivo)
        contenido = archivo.read()
        clave = f"originales/{len(subidos) + 1}.pdf"
        subidos.append((clave, contenido))
        return {"clave": clave, "sha256": info["sha256"], "bytes": info["bytes"]}

    def eliminar_objeto(clave):
        eliminados.append(clave)
        return True

    monkeypatch.setattr(archivos_pdf, "almacenar", almacenar)
    monkeypatch.setattr(archivos_pdf, "eliminar_objeto", eliminar_objeto)
    return subidos, eliminados


def test_normalizar_referencia_unifica_variantes_ceremoniales_sin_corromper_palabras():
    assert normalizar_referencia("OFICIO N.° 006-2026-EPS/GG") == "oficio 006 2026 eps gg"
    assert normalizar_referencia("Oficio N° 006-2026-EPS/GG") == "oficio 006 2026 eps gg"
    assert normalizar_referencia("Oficio Nro. 006 / 2026 - EPS / GG") == "oficio 006 2026 eps gg"
    assert normalizar_referencia("Oficio No. 006-2026-EPS/GG") == "oficio 006 2026 eps gg"
    assert normalizar_referencia("Oficio 006-2026-EPS/GG") == "oficio 006 2026 eps gg"
    assert normalizar_referencia("Nota Técnica 001") == "nota tecnica 001"


def test_pdf_idempotency_key_reutiliza_registro_sin_subir_dos_veces_y_rechaza_cambio(entorno, monkeypatch):
    subidos, eliminados = _fake_storage(monkeypatch)
    entrar(entorno)
    datos = {"titulo": "Oficio CPI", "referencia": "OFICIO N° 010-2026", "fecha_documento": "2026-11-20", "eps_id": "eps-a"}
    pdf_a = b"%PDF-1.4\ncontenido-uno"
    pdf_b = b"%PDF-1.4\ncontenido-distinto"

    primero = entorno.client.post("/api/recepcion/pdf", headers={"Idempotency-Key": "carga-001"},
                                  data=datos, files={"archivo": ("a.pdf", pdf_a, "application/pdf")})
    assert primero.status_code == 202, primero.text
    assert len(subidos) == 1

    # Reintento exacto con la misma clave: no vuelve a subir al bucket y devuelve el mismo ID.
    reintento = entorno.client.post("/api/recepcion/pdf", headers={"Idempotency-Key": "carga-001"},
                                    data=datos, files={"archivo": ("renombrado.pdf", pdf_a, "application/pdf")})
    assert reintento.status_code == 202, reintento.text
    assert reintento.json()["id"] == primero.json()["id"]
    assert len(subidos) == 1

    # Misma clave con archivo PDF distinto: 409 Conflicto sin subir al bucket.
    distinto_pdf = entorno.client.post("/api/recepcion/pdf", headers={"Idempotency-Key": "carga-001"},
                                       data=datos, files={"archivo": ("b.pdf", pdf_b, "application/pdf")})
    assert distinto_pdf.status_code == 409
    assert len(subidos) == 1

    # Misma clave con metadatos distintos: 409 Conflicto sin subir al bucket.
    distinto_meta = entorno.client.post("/api/recepcion/pdf", headers={"Idempotency-Key": "carga-001"},
                                        data={**datos, "titulo": "Otro título"},
                                        files={"archivo": ("a.pdf", pdf_a, "application/pdf")})
    assert distinto_meta.status_code == 409
    assert len(subidos) == 1 and not eliminados


def test_pdf_duplicado_sha256_misma_eps_advierte_y_permite_confirmacion_o_otra_eps(entorno, monkeypatch):
    subidos, _ = _fake_storage(monkeypatch)
    entrar(entorno)
    datos = {"titulo": "Anexo técnico", "referencia": "OFICIO 020-2026", "fecha_documento": "2026-11-20", "eps_id": "eps-a"}
    pdf = b"%PDF-1.4\nanexo-compartido"

    r1 = entorno.client.post("/api/recepcion/pdf", data=datos, files={"archivo": ("anexo.pdf", pdf, "application/pdf")})
    assert r1.status_code == 202
    assert len(subidos) == 1

    # Mismo PDF (incluso con otro nombre/título) en la misma EPS sin confirmar: 409 con coincidencias y sin subir copia.
    r2 = entorno.client.post("/api/recepcion/pdf", data={**datos, "titulo": "Anexo renombrado", "referencia": "OFICIO 021-2026"},
                             files={"archivo": ("copia.pdf", pdf, "application/pdf")})
    assert r2.status_code == 409
    cuerpo = r2.json()
    assert cuerpo["codigo"] == "conflicto"
    assert len(cuerpo["coincidencias"]) == 1
    assert cuerpo["coincidencias"][0]["id"] == r1.json()["id"]
    assert len(subidos) == 1

    # Con confirmar_duplicado=true se permite conservar otra copia (p. ej. anexo válido para otro trámite).
    r3 = entorno.client.post("/api/recepcion/pdf",
                             data={**datos, "titulo": "Anexo para otro trámite", "referencia": "OFICIO 021-2026", "confirmar_duplicado": "true"},
                             files={"archivo": ("copia.pdf", pdf, "application/pdf")})
    assert r3.status_code == 202
    assert len(subidos) == 2

    # La bandeja de recepción expone las coincidencias por SHA-256.
    bandeja = entorno.client.get("/api/recepcion")
    assert bandeja.status_code == 200
    items = {i["id"]: i for i in bandeja.json()["items"]}
    assert any(c["tipo"] == "pdf_identico" and c["id"] == r1.json()["id"] for c in items[r3.json()["id"]]["coincidencias"])

    # Otra EPS con el mismo PDF sí se permite directamente.
    r4 = entorno.client.post("/api/recepcion/pdf", data={**datos, "eps_id": "eps-b"},
                             files={"archivo": ("anexo.pdf", pdf, "application/pdf")})
    assert r4.status_code == 202
    assert len(subidos) == 3


def test_fallo_bd_en_carga_pdf_limpia_archivo_huerfano_en_bucket(entorno, monkeypatch):
    subidos, eliminados = _fake_storage(monkeypatch)
    entrar(entorno)

    def fallar_commit():
        raise OperationalError("INSERT", {}, Exception("bd caída"))

    monkeypatch.setattr(entorno.db, "commit", fallar_commit)
    datos = {"titulo": "Oficio fallido", "referencia": "OFICIO 030-2026", "fecha_documento": "2026-11-20", "eps_id": "eps-a"}
    r = entorno.client.post("/api/recepcion/pdf", data=datos, files={"archivo": ("x.pdf", b"%PDF-1.4\nfalla", "application/pdf")})
    assert r.status_code == 503
    assert len(subidos) == 1
    assert eliminados == [subidos[0][0]]


def test_no_permite_incorporar_mismo_pdf_dos_veces_al_mismo_expediente(entorno, monkeypatch):
    _fake_storage(monkeypatch)
    entrar(entorno)
    datos = {"titulo": "Solicitud CPI", "referencia": "OFICIO 040-2026", "fecha_documento": "2026-11-20", "eps_id": "eps-a"}
    pdf = b"%PDF-1.4\nmismo-documento-expediente"

    r1 = entorno.client.post("/api/recepcion/pdf", data=datos, files={"archivo": ("doc1.pdf", pdf, "application/pdf")})
    r2 = entorno.client.post("/api/recepcion/pdf", data={**datos, "referencia": "OFICIO 041-2026", "confirmar_duplicado": "true"},
                             files={"archivo": ("doc2.pdf", pdf, "application/pdf")})
    assert r1.status_code == 202 and r2.status_code == 202

    # Marcar ambos trabajos OCR como listos en memoria.
    for rid in (r1.json()["id"], r2.json()["id"]):
        entorno.db.tablas["procesamiento_pdf"][rid]["estado"] = "listo"
        entorno.db.tablas["procesamiento_pdf"][rid]["paginas"] = [{"texto": "Texto de prueba", "origen": "pdf"}]

    # Incorporar el primero al expediente CPI existente.
    inc1 = entorno.client.post("/api/recepcion/incorporaciones", json={
        "documento_id": r1.json()["id"], "tramite_id": "caso-a", "version": 1, "tipo_actuacion": "Oficio recibido",
    })
    assert inc1.status_code == 204

    # Intentar incorporar el segundo (mismo SHA-256) al mismo expediente debe devolver 409 Conflicto.
    inc2 = entorno.client.post("/api/recepcion/incorporaciones", json={
        "documento_id": r2.json()["id"], "tramite_id": "caso-a", "version": 2, "tipo_actuacion": "Copia repetida",
    })
    assert inc2.status_code == 409
    assert "ya fue incorporado" in inc2.json()["detail"]


def test_registrar_expediente_bloquea_referencia_equivalente_normalizada(entorno):
    entrar(entorno)
    rec1 = entorno.client.post("/api/recepcion", headers={"Idempotency-Key": "ref-eq-1"}, json={
        "titulo": "Solicitud cambio programa", "referencia": "OFICIO N.° 006-2026-EPS/GG",
        "fecha_documento": "2026-11-20", "eps_id": "eps-a", "texto": "Solicitud CPI",
    })
    assert rec1.status_code == 201
    exp1 = entorno.client.post("/api/recepcion/expedientes", json={
        "documento_id": rec1.json()["id"], "procedimiento": "CPI", "fecha_ingreso": "2026-11-21",
    })
    assert exp1.status_code == 201, exp1.text

    # Segundo documento con referencia equivalente ("Oficio 006-2026-EPS/GG" sin N.°):
    rec2 = entorno.client.post("/api/recepcion", headers={"Idempotency-Key": "ref-eq-2"}, json={
        "titulo": "Solicitud cambio programa repetida", "referencia": "Oficio 006-2026-EPS/GG",
        "fecha_documento": "2026-11-20", "eps_id": "eps-a", "texto": "Solicitud CPI duplicada",
    })
    assert rec2.status_code == 201
    exp2 = entorno.client.post("/api/recepcion/expedientes", json={
        "documento_id": rec2.json()["id"], "procedimiento": "CPI", "fecha_ingreso": "2026-11-21",
    })
    assert exp2.status_code == 409
    assert exp2.json()["coincidencias"][0]["tramite_id"] == exp1.json()["tramite_id"]
