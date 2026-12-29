"""Pruebas HTTP de Administración TI (OTI): alta EPS, reintento PDF, auditoría y segregación."""
from app.auth import altas_keycloak
from app.core.errores import ServicioNoDisponible
from app.models import RespuestaCache, Usuario
from app.models.seguridad import RolPermiso, SesionPersistente
from test_api_actores import entorno, entrar


def _crear_admin_ti(
    entorno,
    uid: str = "ti-admin",
    permisos: tuple[str, ...] = ("operacion_ti.consultar", "operacion_ti.mantener", "usuarios.gestionar"),
):
    entorno.db.add(Usuario(
        id=uid, nombre_visible="Administración TI", perfil="sunass", eps_id=None,
        activo=True, rol_id="administracion_ti", credenciales_version=1,
    ))
    entorno.db.tablas["rol_permiso"] = {
        k: v for k, v in entorno.db.tablas["rol_permiso"].items() if v.rol_id != "administracion_ti"
    }
    for i, permiso in enumerate(permisos):
        row = RolPermiso(rol_id="administracion_ti", permiso_id=permiso)
        row.id = f"administracion_ti-{i}"
        entorno.db.add(row)


def _vincular_oidc_memoria(entorno, usuario_id: str, subject: str):
    issuer = "https://yakukhipu-qa-acceso.onrender.com/realms/yakukhipu-qa"
    entorno.db.tablas["identidad_oidc"][(issuer, subject)] = {
        "issuer": issuer, "subject": subject, "usuario_id": usuario_id,
    }


def test_segregacion_bidireccional_entre_admin_ti_y_roles_operativos(entorno):
    _crear_admin_ti(entorno)

    for uid in ("operador", "empresa-a"):
        entrar(entorno, uid)
        assert entorno.client.get("/api/admin-ti/estado").status_code == 403
        assert entorno.client.get("/api/admin-ti/usuarios").status_code == 403
        assert entorno.client.get("/api/admin-ti/cola-pdf").status_code == 403
        assert entorno.client.get("/api/admin-ti/sesiones").status_code == 403
        assert entorno.client.get("/api/admin-ti/auditoria").status_code == 403
        assert entorno.client.get("/api/admin-ti/eps").status_code == 403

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


def test_reintento_pdf_reinicia_ciclo_conserva_historial_y_exige_permiso_mantener(entorno):
    _crear_admin_ti(entorno, permisos=("operacion_ti.consultar",))
    entorno.db.tablas["procesamiento_pdf"]["pdf-agotado"] = {
        "recepcion_id": "pdf-agotado", "clave": "originales/f.pdf", "sha256": "a" * 64,
        "bytes": 1024, "estado": "fallido", "intentos": 3, "intentos_totales": 3, "reencolados": 0,
        "error": "Se agotaron los intentos de procesamiento.",
        "creado": "2026-11-20T10:00:00+00:00", "tomado": "2026-11-20T10:01:00+00:00", "paginas": None,
    }
    entorno.db.add(RespuestaCache(clave="k1", tramite_id="caso-a", salida={"ok": True}))

    # Solo consulta: no puede reencolar ni limpiar caché
    entrar(entorno, "ti-admin")
    assert entorno.client.post(
        "/api/admin-ti/cola-pdf/pdf-agotado/reencolar", json={"motivo": "Sin permiso mantener"},
    ).status_code == 403
    assert entorno.client.delete(
        "/api/admin-ti/cache-respuestas?motivo=Sin+permiso&confirmar=true",
    ).status_code == 403

    # Con permiso operacion_ti.mantener
    _crear_admin_ti(entorno)
    reenc = entorno.client.post(
        "/api/admin-ti/cola-pdf/pdf-agotado/reencolar",
        json={"motivo": "Worker recuperado tras caída temporal"},
    )
    assert reenc.status_code == 200, reenc.text
    cuerpo = reenc.json()
    assert cuerpo["estado"] == "pendiente"
    assert cuerpo["intentos"] == 0
    assert cuerpo["intentos_totales"] == 3
    assert cuerpo["reencolados"] == 1

    # Al alcanzar el tope de 3 reencolados, se rechaza con 409
    entorno.db.tablas["procesamiento_pdf"]["pdf-agotado"]["estado"] = "fallido"
    entorno.db.tablas["procesamiento_pdf"]["pdf-agotado"]["reencolados"] = 3
    assert entorno.client.post(
        "/api/admin-ti/cola-pdf/pdf-agotado/reencolar", json={"motivo": "Cuarto intento"},
    ).status_code == 409

    # Limpiar caché exige motivo y confirmar=true, y registra auditoría
    assert entorno.client.delete("/api/admin-ti/cache-respuestas?motivo=Prueba&confirmar=false").status_code == 422
    assert entorno.client.delete("/api/admin-ti/cache-respuestas?confirmar=true").status_code == 422
    limpiar = entorno.client.delete(
        "/api/admin-ti/cache-respuestas?motivo=Depuracion+tras+ajuste+de+reglas&confirmar=true",
    )
    assert limpiar.status_code == 200 and limpiar.json()["eliminadas"] == 1
    assert not entorno.db.tablas["respuesta_cache"]

    aud = entorno.client.get("/api/admin-ti/auditoria?page=1&page_size=10")
    assert aud.status_code == 200
    acciones = [item["accion"] for item in aud.json()["items"]]
    assert "limpiar_cache" in acciones and "reencolar_pdf" in acciones


def test_alta_eps_persistencia_previa_reintento_idempotente_y_duplicados(entorno, monkeypatch):
    _crear_admin_ti(entorno)
    entrar(entorno, "ti-admin")

    # Catálogo operativo de EPS disponible
    eps_resp = entorno.client.get("/api/admin-ti/eps")
    assert eps_resp.status_code == 200
    assert {e["id"] for e in eps_resp.json()["items"]} == {"eps-a", "eps-b"}

    # No permite inyectar perfil ni rol_id en el alta EPS
    assert entorno.client.post("/api/admin-ti/usuarios/eps", json={
        "nombre_usuario": "eps.nueva", "correo": "eps.nueva@ejemplo.pe",
        "nombres": "Ana", "apellidos": "Quispe", "eps_id": "eps-a", "rol_id": "jefatura_dre",
    }).status_code == 422

    # Valida formato de nombre_usuario y existencia de EPS
    assert entorno.client.post("/api/admin-ti/usuarios/eps", json={
        "nombre_usuario": "MayusculaInvalida", "correo": "a@ejemplo.pe",
        "nombres": "Ana", "apellidos": "Quispe", "eps_id": "eps-a",
    }).status_code == 422
    assert entorno.client.post("/api/admin-ti/usuarios/eps", json={
        "nombre_usuario": "eps.nueva", "correo": "a@ejemplo.pe",
        "nombres": "Ana", "apellidos": "Quispe", "eps_id": "eps-inexistente",
    }).status_code == 422

    # 1) Falla Keycloak en el primer intento: la cuenta queda persistida pendiente (activo=False) con alta_id estable
    llamadas = []
    def fallar_keycloak(solicitud):
        llamadas.append(solicitud)
        raise ServicioNoDisponible("Keycloak temporalmente caído")

    monkeypatch.setattr(altas_keycloak, "preparar_identidad_eps", fallar_keycloak)
    payload = {
        "nombre_usuario": "eps.emapa.1",
        "correo": "eps.emapa.1@ejemplo.pe",
        "nombres": "Ana",
        "apellidos": "Quispe",
        "eps_id": "eps-a",
    }
    r1 = entorno.client.post("/api/admin-ti/usuarios/eps", json=payload)
    assert r1.status_code == 503
    cuenta = entorno.db.get(Usuario, "eps.emapa.1")
    assert cuenta is not None and cuenta.activo is False and cuenta.eps_id == "eps-a"
    assert cuenta.perfil == "eps" and cuenta.rol_id == "eps" and cuenta.alta_id is not None
    alta_id_inicial = cuenta.alta_id

    # No se puede activar mientras falte el vínculo OIDC
    assert entorno.client.patch("/api/admin-ti/usuarios/eps.emapa.1", json={
        "activo": True, "motivo": "Activar antes del vínculo",
    }).status_code == 409

    # 2) Reintento cuando Keycloak se recupera: reutiliza el MISMO alta_id sin crear otra cuenta
    def ok_keycloak(solicitud):
        llamadas.append(solicitud)
        return altas_keycloak.IdentidadEpsPreparada(
            issuer="https://yakukhipu-qa-acceso.onrender.com/realms/yakukhipu-qa",
            id_keycloak="11111111-2222-3333-4444-555555555555",
        )

    monkeypatch.setattr(altas_keycloak, "preparar_identidad_eps", ok_keycloak)
    r2 = entorno.client.post("/api/admin-ti/usuarios/eps", json=payload)
    assert r2.status_code == 201, r2.text
    cuerpo = r2.json()
    assert cuerpo["alta_id"] == alta_id_inicial
    assert llamadas[0].alta_id == llamadas[1].alta_id == alta_id_inicial
    assert cuerpo["tiene_oidc"] is True and cuerpo["activo"] is False
    assert cuerpo["estado_alta"] == "vinculada_pendiente"

    # 3) Repetir el alta ya vinculada devuelve idempotentemente sin llamar de nuevo a Keycloak ni duplicar
    n_antes = len(llamadas)
    r3 = entorno.client.post("/api/admin-ti/usuarios/eps", json=payload)
    assert r3.status_code == 201 and r3.json()["reintento"] is True
    assert len(llamadas) == n_antes

    # 4) Intentar registrar el mismo nombre_usuario para OTRA EPS se rechaza con 409
    assert entorno.client.post("/api/admin-ti/usuarios/eps", json={
        **payload, "eps_id": "eps-b",
    }).status_code == 409

    # 5) Una identidad vinculada pero todavía deshabilitada no activa el portal.
    monkeypatch.setattr(altas_keycloak.settings, "app_env", "qa")
    activacion = {"activo": True, "motivo": "Habilitación tras verificar vínculo en Keycloak"}

    def identidad_deshabilitada(**_):
        from app.core.errores import Conflicto
        raise Conflicto("Identidad deshabilitada en Keycloak")

    monkeypatch.setattr(altas_keycloak, "comprobar_identidad_habilitada", identidad_deshabilitada)
    assert entorno.client.patch("/api/admin-ti/usuarios/eps.emapa.1", json=activacion).status_code == 409
    assert entorno.db.get(Usuario, "eps.emapa.1").activo is False

    def identidad_habilitada(**datos):
        assert datos["subject"] == cuerpo["subject"]
        assert datos["alta_id"] == str(alta_id_inicial)

    monkeypatch.setattr(altas_keycloak, "comprobar_identidad_habilitada", identidad_habilitada)
    act = entorno.client.patch("/api/admin-ti/usuarios/eps.emapa.1", json={
        **activacion,
    })
    assert act.status_code == 200 and act.json()["activo"] is True


def test_restriccion_roles_privilegiados_y_paginacion_usuarios_sesiones(entorno):
    _crear_admin_ti(entorno)
    entorno.db.add(Usuario(
        id="analista-1", nombre_visible="Analista 1", perfil="sunass", eps_id=None,
        activo=True, rol_id="analista_srt", credenciales_version=1,
    ))
    _vincular_oidc_memoria(entorno, "analista-1", "sub-analista-1")
    _vincular_oidc_memoria(entorno, "operador", "sub-operador")

    # Abre sesión para analista-1
    entrar(entorno, "analista-1")
    sesion_analista = next(
        s for s in entorno.db.tablas["sesion"].values() if s.usuario_id == "analista-1" and s.revocada_en is None
    )

    entrar(entorno, "ti-admin")

    # OTI-01: NO puede ascender a Jefatura DRE ni a Administración TI, ni degradar a Jefatura DRE
    assert entorno.client.patch("/api/admin-ti/usuarios/analista-1", json={
        "rol_id": "jefatura_dre", "motivo": "Intento ascenso a Jefatura",
    }).status_code == 403
    assert entorno.client.patch("/api/admin-ti/usuarios/analista-1", json={
        "rol_id": "administracion_ti", "motivo": "Intento ascenso a OTI",
    }).status_code == 403
    assert entorno.client.patch("/api/admin-ti/usuarios/operador", json={
        "rol_id": "coordinacion_dre", "motivo": "Intento degradar Jefatura",
    }).status_code == 403

    # Sí puede cambiar entre roles operativos SUNASS (analista_srt -> coordinacion_dre) y revoca sesiones
    ok = entorno.client.patch("/api/admin-ti/usuarios/analista-1", json={
        "rol_id": "coordinacion_dre", "motivo": "Rotación operativa autorizada por Jefatura",
    })
    assert ok.status_code == 200 and ok.json()["rol_id"] == "coordinacion_dre"
    assert entorno.db.get(SesionPersistente, sesion_analista.id).revocada_en is not None

    # Paginación en /usuarios y /sesiones
    p1 = entorno.client.get("/api/admin-ti/usuarios?page=1&page_size=2").json()
    p2 = entorno.client.get("/api/admin-ti/usuarios?page=2&page_size=2").json()
    assert p1["page"] == 1 and p1["page_size"] == 2 and len(p1["items"]) == 2
    assert p1["total"] >= 4
    assert {u["id"] for u in p1["items"]}.isdisjoint({u["id"] for u in p2["items"]})

    ses_p = entorno.client.get("/api/admin-ti/sesiones?page=1&page_size=5").json()
    assert ses_p["page"] == 1 and ses_p["page_size"] == 5 and ses_p["total"] >= 1


def test_estado_tecnico_salud_cola_sondas_externas_y_conciliacion_huerfanos(entorno, monkeypatch):
    from app.modules import admin_ti, archivos_pdf

    _crear_admin_ti(entorno)
    entrar(entorno, "ti-admin")

    # Agrega trabajos para validar detección de estancados y agotados
    entorno.db.tablas["procesamiento_pdf"]["pdf-estancado"] = {
        "recepcion_id": "pdf-estancado", "clave": "originales/estancado.pdf", "sha256": "b" * 64,
        "bytes": 512, "estado": "procesando", "intentos": 1, "intentos_totales": 1, "reencolados": 0,
        "error": None, "creado": "2026-11-20T09:00:00+00:00", "tomado": "2026-11-20T09:05:00+00:00", "paginas": None,
    }
    entorno.db.tablas["procesamiento_pdf"]["pdf-agotado-2"] = {
        "recepcion_id": "pdf-agotado-2", "clave": "originales/agotado.pdf", "sha256": "c" * 64,
        "bytes": 512, "estado": "fallido", "intentos": 3, "intentos_totales": 9, "reencolados": 3,
        "error": "Agotado", "creado": "2026-11-20T09:00:00+00:00", "tomado": "2026-11-20T09:05:00+00:00", "paginas": None,
    }

    # Lectura normal sin sonda externa: disponible=None en servicios externos y métricas reales de cola
    est = entorno.client.get("/api/admin-ti/estado")
    assert est.status_code == 200, est.text
    cuerpo = est.json()
    assert cuerpo["cola_pdf"]["estancados"] == 1
    assert cuerpo["cola_pdf"]["agotados"] == 1
    assert cuerpo["servicios"]["base_de_datos"]["disponible"] is True
    assert cuerpo["servicios"]["almacenamiento_pdf"]["disponible"] is None
    assert cuerpo["servicios"]["oidc"]["disponible"] is None

    # Lectura con sonda activa (?comprobar_externos=true) distingue configurado vs disponible
    monkeypatch.setattr(archivos_pdf, "verificar_disponibilidad", lambda: {
        "configurado": True, "disponible": True, "latencia_ms": 12, "detalle": "Bucket privado accesible.",
    })
    monkeypatch.setattr(admin_ti, "_verificar_oidc_disponible", lambda: {
        "configurado": True, "disponible": False, "latencia_ms": 40, "detalle": "Proveedor OIDC no accesible.",
    })
    est_ext = entorno.client.get("/api/admin-ti/estado?comprobar_externos=true")
    assert est_ext.status_code == 200
    serv = est_ext.json()["servicios"]
    assert serv["almacenamiento_pdf"]["disponible"] is True
    assert serv["oidc"]["configurado"] is True and serv["oidc"]["disponible"] is False

    # Conciliación de huérfanos exige operacion_ti.mantener y queda registrada en auditoria_ti
    monkeypatch.setattr(archivos_pdf, "conciliar_huerfanos", lambda db, **kw: {
        "modo": "limpieza" if kw["eliminar"] else "simulacion",
        "edad_minima_minutos": kw["edad_minima_minutos"],
        "revisados": 3,
        "recientes_omitidos": 1,
        "huerfanos_total": 1,
        "eliminados": 1 if kw["eliminar"] else 0,
        "errores_eliminacion": 0,
        "huerfanos": [{"clave": "originales/huerfano.pdf", "bytes": 123, "modificado": None}],
    })
    conc = entorno.client.post("/api/admin-ti/almacenamiento/conciliar-huerfanos", json={
        "motivo": "Conciliación mensual de objetos sin recepción",
        "eliminar": False,
        "edad_minima_minutos": 30,
        "limite": 100,
    })
    assert conc.status_code == 200, conc.text
    assert conc.json()["modo"] == "simulacion" and conc.json()["huerfanos_total"] == 1

    aud = entorno.client.get("/api/admin-ti/auditoria?page=1&page_size=10").json()
    assert any(item["accion"] == "conciliar_pdf_huerfanos" for item in aud["items"])
