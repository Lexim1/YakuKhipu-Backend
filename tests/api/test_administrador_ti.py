"""Pruebas HTTP de Administrador TI: operación técnica y segregación estricta de funciones."""
from app.models import RespuestaCache, Usuario
from app.models.seguridad import RolPermiso, SesionPersistente
from test_api_actores import entorno, entrar


def _crear_admin_ti(entorno, uid: str = "ti-admin"):
    entorno.db.add(Usuario(
        id=uid, nombre_visible="Admin TI", perfil="sunass", eps_id=None,
        activo=True, rol_id="administracion_ti", credenciales_version=1,
    ))
    existentes = {r.permiso_id for r in entorno.db.tablas["rol_permiso"].values() if r.rol_id == "administracion_ti"}
    for i, permiso in enumerate(("operacion_ti.consultar", "usuarios.gestionar")):
        if permiso not in existentes:
            row = RolPermiso(rol_id="administracion_ti", permiso_id=permiso)
            row.id = f"administracion_ti-{i}"
            entorno.db.add(row)


def test_segregacion_bidireccional_entre_admin_ti_y_roles_operativos(entorno):
    _crear_admin_ti(entorno)

    # Jefatura DRE y EPS NO pueden acceder a endpoints técnicos de Administración TI
    for uid in ("operador", "empresa-a"):
        entrar(entorno, uid)
        assert entorno.client.get("/api/admin-ti/estado").status_code == 403
        assert entorno.client.get("/api/admin-ti/usuarios").status_code == 403
        assert entorno.client.get("/api/admin-ti/cola-pdf").status_code == 403
        assert entorno.client.get("/api/admin-ti/sesiones").status_code == 403

    # Administrador TI NO ve expedientes, PDFs, recepción, alertas, finanzas ni chat/propuestas IA
    entrar(entorno, "ti-admin")
    assert entorno.client.get("/api/tramites").json()["items"] == []
    assert entorno.client.get("/api/tramites/caso-a").status_code == 404
    assert entorno.client.get("/api/documentos/caso-a-interno/contenido").status_code == 404
    assert entorno.client.get("/api/documentos/caso-a-publico/contenido").status_code == 404
    assert entorno.client.get("/api/recepcion").status_code == 403
    assert entorno.client.get("/api/alertas").status_code == 403
    assert entorno.client.get("/api/finanzas/resumen").status_code == 403
    assert entorno.client.post("/api/agente/chat", json={"tramite_id": "caso-a", "pregunta": "Estado"}).status_code == 403
    assert entorno.client.post(
        "/api/tramites/caso-a/propuestas/caso-a-interno/revision",
        json={"decision": "aceptada", "motivo": "Intento TI"},
    ).status_code == 403


def test_admin_ti_consulta_estado_reencola_pdf_y_limpia_cache(entorno):
    _crear_admin_ti(entorno)
    entorno.db.tablas["procesamiento_pdf"]["pdf-fallido"] = {
        "recepcion_id": "pdf-fallido", "clave": "originales/f.pdf", "sha256": "a" * 64,
        "bytes": 1024, "estado": "fallido", "intentos": 3, "error": "OCR timeout",
        "creado": "2026-11-20T10:00:00+00:00", "tomado": "2026-11-20T10:01:00+00:00", "paginas": None,
    }
    entorno.db.tablas["procesamiento_pdf"]["pdf-listo"] = {
        "recepcion_id": "pdf-listo", "clave": "originales/ok.pdf", "sha256": "b" * 64,
        "bytes": 2048, "estado": "listo", "intentos": 1, "error": None,
        "creado": "2026-11-20T09:00:00+00:00", "tomado": None, "paginas": [{"texto": "secreto"}],
    }
    entorno.db.add(RespuestaCache(clave="k1", tramite_id="caso-a", salida={"ok": True}))

    entrar(entorno, "ti-admin")
    estado = entorno.client.get("/api/admin-ti/estado")
    assert estado.status_code == 200, estado.text
    cuerpo = estado.json()
    assert cuerpo["base_de_datos"] == "ok"
    assert cuerpo["cola_pdf"]["fallido"] == 1
    assert cuerpo["cola_pdf"]["listo"] == 1
    assert cuerpo["cache_respuestas_total"] == 1

    cola = entorno.client.get("/api/admin-ti/cola-pdf")
    assert cola.status_code == 200
    items = cola.json()["items"]
    assert items[0]["recepcion_id"] == "pdf-fallido"
    assert "paginas" not in items[0] and "texto" not in items[0]

    # Solo trabajos fallidos se pueden reencolar
    assert entorno.client.post(
        "/api/admin-ti/cola-pdf/pdf-listo/reencolar", json={"motivo": "Reintentar listo"},
    ).status_code == 409
    reenc = entorno.client.post(
        "/api/admin-ti/cola-pdf/pdf-fallido/reencolar", json={"motivo": "Worker recuperado tras timeout"},
    )
    assert reenc.status_code == 200, reenc.text
    assert reenc.json()["estado"] == "pendiente"
    assert entorno.db.tablas["procesamiento_pdf"]["pdf-fallido"]["estado"] == "pendiente"

    limpiar = entorno.client.delete("/api/admin-ti/cache-respuestas")
    assert limpiar.status_code == 200 and limpiar.json()["eliminadas"] == 1
    assert not entorno.db.tablas["respuesta_cache"]


def test_admin_ti_gestiona_cuentas_y_revoca_sesiones(entorno):
    _crear_admin_ti(entorno)
    # Abre sesión para operador para comprobar revocación
    entrar(entorno, "operador")
    sesion_operador = next(
        s for s in entorno.db.tablas["sesion"].values() if s.usuario_id == "operador" and s.revocada_en is None
    )

    entrar(entorno, "ti-admin")
    lista = entorno.client.get("/api/admin-ti/usuarios")
    assert lista.status_code == 200
    assert {u["id"] for u in lista.json()["items"]} >= {"ti-admin", "operador", "empresa-a"}

    # No puede desactivarse a sí mismo ni quitarse el rol
    assert entorno.client.patch(
        "/api/admin-ti/usuarios/ti-admin", json={"activo": False, "motivo": "Auto bloqueo"},
    ).status_code == 409
    assert entorno.client.patch(
        "/api/admin-ti/usuarios/ti-admin", json={"rol_id": "analista_srt", "motivo": "Auto cambio"},
    ).status_code == 409

    # No puede asignar rol SUNASS a una cuenta EPS ni rol EPS a una cuenta SUNASS
    assert entorno.client.patch(
        "/api/admin-ti/usuarios/empresa-a", json={"rol_id": "analista_srt", "motivo": "Cruce indebido"},
    ).status_code == 422
    assert entorno.client.patch(
        "/api/admin-ti/usuarios/operador", json={"rol_id": "eps", "motivo": "Cruce indebido"},
    ).status_code == 422

    # Revocación manual de una sesión activa
    sesiones = entorno.client.get("/api/admin-ti/sesiones")
    assert sesiones.status_code == 200
    assert any(s["id"] == sesion_operador.id for s in sesiones.json()["items"])
    rev = entorno.client.post(
        f"/api/admin-ti/sesiones/{sesion_operador.id}/revocar",
        json={"motivo": "Incidencia reportada por mesa de ayuda"},
    )
    assert rev.status_code == 200 and rev.json()["revocada"] is True
    assert entorno.db.get(SesionPersistente, sesion_operador.id).revocada_en is not None

    # Cambio de rol y desactivación de otra cuenta SUNASS
    upd = entorno.client.patch(
        "/api/admin-ti/usuarios/operador",
        json={"rol_id": "coordinacion_dre", "activo": False, "motivo": "Rotación temporal de cuenta"},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["rol_id"] == "coordinacion_dre" and upd.json()["activo"] is False
