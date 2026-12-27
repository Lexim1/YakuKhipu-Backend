"""Pruebas HTTP de endurecimiento CRUD, notificaciones EPS y edición/anulación lógica."""
from datetime import date, datetime, timezone

from app.models import Alerta, Documento, Publicacion, Tramite, Usuario
from app.models.seguridad import Asignacion, RolPermiso
from app.modules import archivos_pdf
from test_api_actores import entorno, entrar, publicar


def _agregar_usuario(entorno, uid: str, rol: str, permisos: list[str], *, eps_id: str | None = None):
    perfil = "eps" if rol == "eps" else "sunass"
    entorno.db.add(Usuario(
        id=uid, nombre_visible=uid, perfil=perfil, eps_id=eps_id,
        activo=True, rol_id=rol, credenciales_version=1,
    ))
    existentes = {r.permiso_id for r in entorno.db.tablas["rol_permiso"].values() if r.rol_id == rol}
    for i, permiso in enumerate(permisos):
        if permiso not in existentes:
            row = RolPermiso(rol_id=rol, permiso_id=permiso)
            row.id = f"{rol}-{permiso}-{i}"
            entorno.db.add(row)


def test_contexto_y_resumen_financiero_respetan_permisos(entorno):
    _agregar_usuario(
        entorno, "analista-1", "analista_srt",
        ["expediente.consultar", "ficha360.consultar", "alerta.consultar", "trazabilidad.consultar"],
    )
    entorno.db.add(Asignacion(
        tramite_id="caso-a", usuario_id="analista-1", asignado_por="operador",
        inicio=datetime.now(timezone.utc), fin=None,
    ))
    # H1: EPS no puede consultar el contexto D3 interno del expediente
    entrar(entorno, "empresa-a")
    assert entorno.client.get("/api/tramites/caso-a/contexto").status_code == 403

    # Analista SRT con ficha360.consultar sí ve contexto del expediente asignado, pero NO /api/finanzas/resumen
    entrar(entorno, "analista-1")
    assert entorno.client.get("/api/tramites/caso-a/contexto").status_code == 200
    assert entorno.client.get("/api/finanzas/resumen").status_code == 403

    # SUNASS sin ficha360.consultar tampoco accede a /contexto
    _agregar_usuario(entorno, "sin-ficha", "coordinacion_dre", ["expediente.consultar"])
    entrar(entorno, "sin-ficha")
    assert entorno.client.get("/api/tramites/caso-a/contexto").status_code == 403


def test_publicacion_conserva_partes_y_retiro_valida_version(entorno):
    cid = publicar(entorno)
    t = entorno.db.get(Tramite, "caso-a")
    assert entorno.db.get(Documento, "caso-a-publico").visibilidad == "publica"

    # Al republicar seleccionando otro documento, el que sale vuelve a 'partes' y no a 'interna'
    r = entorno.client.put("/api/tramites/caso-a/publicacion", json={
        "version": t.version,
        "titulo": "Decisión actualizada",
        "localidad": "Localidad",
        "resumen_ciudadano": "Se actualiza la resolución publicada para ciudadanía.",
        "documentos_publicos": ["caso-a-partes"],
    })
    assert r.status_code == 200, r.text
    assert entorno.db.get(Documento, "caso-a-publico").visibilidad == "partes"
    assert entorno.db.get(Documento, "caso-a-partes").visibilidad == "publica"

    # Retirar publicación con versión desactualizada responde 409; con versión vigente responde 204
    stale = entorno.client.delete(f"/api/tramites/caso-a/publicacion?version={t.version - 1}")
    assert stale.status_code == 409
    ok = entorno.client.delete(f"/api/tramites/caso-a/publicacion?version={t.version}")
    assert ok.status_code == 204
    assert entorno.client.get(f"/api/publico/decisiones/{cid}").status_code == 404


def test_aviso_eps_actualiza_linea_tiempo_y_genera_alerta_inmediata(entorno):
    _agregar_usuario(
        entorno, "analista-asignado", "analista_srt",
        ["expediente.consultar", "alerta.consultar", "respuesta.verificar", "trazabilidad.consultar"],
    )
    _agregar_usuario(
        entorno, "analista-otro", "analista_srt",
        ["expediente.consultar", "alerta.consultar", "respuesta.verificar", "trazabilidad.consultar"],
    )
    entorno.db.add(Asignacion(
        tramite_id="caso-a", usuario_id="analista-asignado", asignado_por="operador",
        inicio=datetime.now(timezone.utc), fin=None,
    ))
    entrar(entorno, "operador")
    req = entorno.client.post("/api/tramites/caso-a/eventos", json={
        "tipo": "requerir_informacion", "version": 1, "documento_id": "caso-a-partes",
        "fecha_acreditada": "2026-11-20", "plazo_dias": 3, "requisitos": ["Adjuntar sustento"],
    })
    assert req.status_code == 200, req.text
    version = req.json()["version"]

    # EPS informa su respuesta con referencia presentada por Mesa de Partes
    entrar(entorno, "empresa-a")
    resp = entorno.client.post("/api/eps/tramites/caso-a/respuestas", json={
        "version": version,
        "referencia_presentada": "OFICIO-EPS-901-2026",
        "fecha_presentacion": "2026-11-21",
        "canal": "Mesa de Partes Virtual",
        "cargo": "CARGO-MP-901",
    }, headers={"Idempotency-Key": "aviso-eps-1"})
    assert resp.status_code == 200, resp.text
    titulos_seg = [s["titulo"] for s in resp.json()["seguimiento"]]
    assert any("✓ EPS subió respuesta" in titulo and "OFICIO-EPS-901-2026" in titulo for titulo in titulos_seg)

    # Alerta inmediata visible para el analista asignado y para Jefatura/Coordinación DRE
    entrar(entorno, "analista-asignado")
    alertas_asignado = entorno.client.get("/api/alertas").json()["items"]
    assert any(a["tipo"] == "respuesta_eps" and "✓ EPS subió respuesta" in a["titulo"] for a in alertas_asignado)

    # Un analista NO asignado al expediente NO ve la alerta
    entrar(entorno, "analista-otro")
    alertas_otro = entorno.client.get("/api/alertas").json()["items"]
    assert not any(a["tipo"] == "respuesta_eps" for a in alertas_otro)

    # Jefatura DRE también la ve
    entrar(entorno, "operador")
    alertas_jefe = entorno.client.get("/api/alertas").json()["items"]
    assert any(a["tipo"] == "respuesta_eps" for a in alertas_jefe)

    # Cuando SUNASS verifica la respuesta con el documento incorporado, la alerta pasa a atendida
    t = entorno.db.get(Tramite, "caso-a")
    ver = entorno.client.post("/api/tramites/caso-a/eventos", json={
        "tipo": "verificar_respuesta", "version": t.version,
        "documento_id": "caso-a-publico", "fecha_acreditada": "2026-11-21",
    })
    assert ver.status_code == 200, ver.text
    alertas_despues = entorno.client.get("/api/alertas").json()["items"]
    assert not any(a["tipo"] == "respuesta_eps" for a in alertas_despues)


def test_recepcion_edicion_y_descarte_logico_permite_resubir_pdf(entorno, monkeypatch):
    _agregar_usuario(entorno, "coor-1", "coordinacion_dre", ["expediente.consultar", "recepcion.gestionar"])
    _agregar_usuario(entorno, "analista-1", "analista_srt", ["expediente.consultar"])

    contador = {"n": 0}
    def almacenar_falso(archivo):
        contador["n"] += 1
        contenido = archivo.read()
        return {"clave": f"originales/pdf-{contador['n']}.pdf", "sha256": "b" * 64, "bytes": len(contenido)}
    monkeypatch.setattr(archivos_pdf, "almacenar", almacenar_falso)

    entrar(entorno, "coor-1")
    carga = entorno.client.post(
        "/api/recepcion/pdf",
        data={"titulo": "Oficio con error tipeo", "referencia": "OF-001", "fecha_documento": "2026-11-20", "eps_id": "eps-a"},
        files={"archivo": ("doc.pdf", b"%PDF-1.4 contenido", "application/pdf")},
    )
    assert carga.status_code == 202, carga.text
    rid = carga.json()["id"]

    # Analista y EPS no pueden editar ni descartar en recepción
    for uid in ("analista-1", "empresa-a"):
        entrar(entorno, uid)
        assert entorno.client.patch(f"/api/recepcion/{rid}", json={"titulo": "Cambio", "motivo": "Intento"}).status_code == 403
        assert entorno.client.post(f"/api/recepcion/{rid}/descartar", json={"motivo": "Intento"}).status_code == 403

    # Coordinación DRE corrige metadatos con auditoría
    entrar(entorno, "coor-1")
    edit = entorno.client.patch(f"/api/recepcion/{rid}", json={
        "titulo": "Oficio corregido", "referencia": "OF-001-CORR", "motivo": "Corrección de tipeo en mesa",
    })
    assert edit.status_code == 200, edit.text
    assert edit.json()["titulo"] == "Oficio corregido"
    assert len(entorno.db.tablas["documento_recibido"][rid].datos["historial_ediciones"]) == 1

    # Descarta lógicamente: desaparece de bandeja y permite volver a subir el mismo PDF sin conflicto duplicado
    desc = entorno.client.post(f"/api/recepcion/{rid}/descartar", json={"motivo": "Se cargó en la EPS equivocada"})
    assert desc.status_code == 200, desc.text
    assert desc.json()["estado"] == "descartado"
    assert all(item["id"] != rid for item in entorno.client.get("/api/recepcion").json()["items"])
    assert entorno.client.post("/api/recepcion/incorporaciones", json={
        "documento_id": rid, "tramite_id": "caso-a", "tipo_actuacion": "oficio", "version": 1,
    }).status_code == 404

    recarga = entorno.client.post(
        "/api/recepcion/pdf",
        data={"titulo": "Oficio bueno", "referencia": "OF-002", "fecha_documento": "2026-11-20", "eps_id": "eps-a"},
        files={"archivo": ("doc.pdf", b"%PDF-1.4 contenido", "application/pdf")},
    )
    assert recarga.status_code == 202, recarga.text


def test_documento_incorporado_edicion_y_anulacion_solo_jefatura(entorno):
    _agregar_usuario(entorno, "coor-1", "coordinacion_dre", ["expediente.consultar", "recepcion.gestionar"])
    _agregar_usuario(entorno, "analista-1", "analista_srt", ["expediente.consultar"])

    # Solo Jefatura DRE (configuracion.gestionar) puede editar o anular documentos ya incorporados
    for uid in ("coor-1", "analista-1", "empresa-a"):
        entrar(entorno, uid)
        assert entorno.client.patch("/api/tramites/caso-a/documentos/caso-a-partes", json={
            "titulo": "Intento", "motivo": "Corrección no autorizada", "version": 1,
        }).status_code == 403
        assert entorno.client.post("/api/tramites/caso-a/documentos/caso-a-partes/anular", json={
            "motivo": "Anulación no autorizada", "version": 1,
        }).status_code == 403

    entrar(entorno, "operador")
    # Edición de metadatos con versión correcta
    ed = entorno.client.patch("/api/tramites/caso-a/documentos/caso-a-partes", json={
        "titulo": "Oficio corregido", "referencia": "OF-CORR-10", "motivo": "Error de tipeo en registro", "version": 1,
    })
    assert ed.status_code == 200, ed.text
    v = ed.json()["version"]
    assert entorno.db.get(Documento, "caso-a-partes").titulo == "Oficio corregido"

    # No permite anular un documento que está público
    assert entorno.client.post("/api/tramites/caso-a/documentos/caso-a-publico/anular", json={
        "motivo": "Intento sobre documento público", "version": v,
    }).status_code == 409

    # Anula y reemplaza caso-a-partes con caso-a-interno (mismo expediente)
    an = entorno.client.post("/api/tramites/caso-a/documentos/caso-a-partes/anular", json={
        "motivo": "Se incorporó borrador equivocado", "documento_reemplazo_id": "caso-a-interno", "version": v,
    })
    assert an.status_code == 200, an.text
    assert an.json()["estado_validacion"] == "reemplazado"
    assert an.json()["visibilidad"] == "interna"
    assert an.json()["reemplazado_por"] == "caso-a-interno"
    v2 = an.json()["version"]

    # No puede volver a usarse como sustento ni compartirse con la EPS
    assert entorno.client.put("/api/tramites/caso-a/documentos/caso-a-partes/visibilidad", json={
        "visibilidad": "partes", "motivo": "Reintentar", "version": v2,
    }).status_code == 409
    assert entorno.client.post("/api/tramites/caso-a/eventos", json={
        "tipo": "avanzar_paso", "documento_id": "caso-a-partes", "fecha_acreditada": "2026-11-20", "version": v2,
    }).status_code == 422

    # La EPS ya no ve el documento anulado ni en /documentos ni en /contenido; SUNASS sí lo conserva para auditoría
    assert entorno.client.get("/api/documentos/caso-a-partes/contenido").status_code == 200
    entrar(entorno, "empresa-a")
    assert entorno.client.get("/api/documentos/caso-a-partes/contenido").status_code == 404
    docs_eps = [d["id"] for d in entorno.client.get("/api/tramites/caso-a/documentos").json()["items"]]
    assert "caso-a-partes" not in docs_eps


def test_expediente_edicion_y_anulacion_por_error_solo_jefatura(entorno):
    _agregar_usuario(entorno, "coor-1", "coordinacion_dre", ["expediente.consultar", "recepcion.gestionar"])
    _agregar_usuario(entorno, "analista-1", "analista_srt", ["expediente.consultar", "alerta.consultar"])
    entorno.db.add(Asignacion(
        tramite_id="caso-a", usuario_id="analista-1", asignado_por="operador",
        inicio=datetime.now(timezone.utc), fin=None,
    ))
    entorno.db.add(Alerta(
        id="alerta-caso-a", tramite_id="caso-a", atendida=False,
        datos={"id": "alerta-caso-a", "tipo": "aviso", "titulo": "Pendiente", "detalle": "Detalle"},
    ))

    # Solo Jefatura DRE puede editar o anular un expediente por error
    for uid in ("coor-1", "analista-1", "empresa-a"):
        entrar(entorno, uid)
        assert entorno.client.patch("/api/tramites/caso-a", json={
            "titulo": "Cambio indebido", "motivo": "No autorizado", "version": 1,
        }).status_code == 403
        assert entorno.client.post("/api/tramites/caso-a/anular-registro", json={
            "motivo": "No autorizado", "version": 1,
        }).status_code == 403

    entrar(entorno, "operador")
    # Campos inmutables (eps_id, procedimiento) rechazados con 422
    assert entorno.client.patch("/api/tramites/caso-a", json={
        "eps_id": "eps-b", "motivo": "Intento cambiar EPS", "version": 1,
    }).status_code == 422

    # Edición de expediente abierto con auditoría
    ed = entorno.client.patch("/api/tramites/caso-a", json={
        "titulo": "Expediente con título corregido", "fecha_inicio": "2026-11-15",
        "motivo": "Corrección de fecha y título inicial", "version": 1,
    })
    assert ed.status_code == 200, ed.text
    assert ed.json()["tema"] == "Expediente con título corregido"
    v = ed.json()["version"]

    # Un expediente resuelto formalmente no puede anularse como error de registro
    t_b = entorno.db.get(Tramite, "caso-b")
    t_b.estado = "autorizado"
    assert entorno.client.post("/api/tramites/caso-b/anular-registro", json={
        "motivo": "Intento sobre expediente resuelto", "version": t_b.version,
    }).status_code == 409

    # Anulación lógica por error cierra asignación y alertas, y lo oculta de listas, EPS y Coordinación
    an = entorno.client.post("/api/tramites/caso-a/anular-registro", json={
        "motivo": "Expediente duplicado al registrar solicitud", "version": v,
    })
    assert an.status_code == 200, an.text
    assert an.json()["anulado_por_error"] is True
    assert an.json()["estado"] == "concluido"
    asig = next(a for a in entorno.db.tablas["asignacion_tramite"].values() if a.tramite_id == "caso-a")
    assert asig.fin is not None
    assert entorno.db.get(Alerta, "alerta-caso-a").atendida is True

    # Jefatura no lo ve en lista operativa por defecto, pero sí puede auditarlo directamente por ID
    assert "caso-a" not in {t["id"] for t in entorno.client.get("/api/tramites").json()["items"]}
    assert entorno.client.get("/api/tramites/caso-a").status_code == 200

    # EPS, Coordinación y Analista reciben 404
    for uid, ruta in (("empresa-a", "/api/eps/tramites/caso-a"), ("coor-1", "/api/tramites/caso-a"),
                      ("analista-1", "/api/tramites/caso-a")):
        entrar(entorno, uid)
        assert entorno.client.get(ruta).status_code == 404
