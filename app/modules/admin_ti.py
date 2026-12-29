"""Operación técnica exclusiva de Administración TI (OTI), sin acceso a expedientes ni PDFs."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from time import monotonic
import uuid

import httpx
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import altas_keycloak
from ..auth.permisos import ROLES, exigir
from ..core.config import settings
from ..core.errores import AccesoDenegado, Conflicto, DatosInvalidos, NoEncontrado, ServicioNoDisponible
from ..models import Eps, Usuario
from ..models.seguridad import SesionPersistente
from ..repositories import tramites as repo
from ..schemas.comun import Actor
from . import archivos_pdf

ESTADOS_PDF = ("pendiente", "procesando", "listo", "fallido")
ESTADOS_PROPUESTA = ("pendiente", "procesando", "lista", "sin_evidencia", "fallida", "aceptada", "rechazada")
ROLES_PRIVILEGIADOS = frozenset({"jefatura_dre", "administracion_ti"})
MAX_REENCOLADOS_PDF = 3


def _auditar_evento_acceso(db: Session, usuario_id: str | None, evento: str, detalle: str) -> None:
    db.execute(
        text("INSERT INTO seguridad.evento_acceso(usuario_id, evento, detalle) VALUES (:id, :evento, :detalle)"),
        {"id": usuario_id, "evento": evento, "detalle": detalle[:1000]},
    )


def _registrar_auditoria(
    db: Session,
    actor: Actor,
    accion: str,
    objetivo_tipo: str,
    objetivo_id: str | None,
    motivo: str,
    *,
    resultado: str = "ok",
    eps_id: str | None = None,
    alta_id: str | None = None,
    estado_anterior: dict | None = None,
    estado_nuevo: dict | None = None,
) -> None:
    db.execute(
        text("""
            INSERT INTO seguridad.auditoria_ti(
                actor_id, accion, objetivo_tipo, objetivo_id, eps_id, alta_id,
                motivo, estado_anterior, estado_nuevo, resultado
            ) VALUES (
                :actor_id, :accion, :objetivo_tipo, :objetivo_id, :eps_id, CAST(NULLIF(:alta_id, '') AS uuid),
                :motivo, CAST(NULLIF(:estado_anterior, '') AS jsonb), CAST(NULLIF(:estado_nuevo, '') AS jsonb), :resultado
            )
        """),
        {
            "actor_id": actor.usuario_id,
            "accion": accion,
            "objetivo_tipo": objetivo_tipo,
            "objetivo_id": objetivo_id,
            "eps_id": eps_id,
            "alta_id": alta_id or "",
            "motivo": motivo[:1000],
            "estado_anterior": json.dumps(estado_anterior, ensure_ascii=False) if estado_anterior is not None else "",
            "estado_nuevo": json.dumps(estado_nuevo, ensure_ascii=False) if estado_nuevo is not None else "",
            "resultado": resultado,
        },
    )


def _verificar_oidc_disponible() -> dict:
    """Sonda rápida de disponibilidad del documento discovery OIDC (sin credenciales ni redirecciones)."""
    issuer = settings.oidc_issuer.strip().rstrip("/")
    if not issuer:
        return {"configurado": False, "disponible": False, "latencia_ms": None,
                "detalle": "Emisor OIDC no configurado."}
    inicio = monotonic()
    try:
        with httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), follow_redirects=False, trust_env=False) as http:
            resp = http.get(f"{issuer}/.well-known/openid-configuration", headers={"Accept": "application/json"})
        ms = int((monotonic() - inicio) * 1000)
        if resp.status_code == 200 and isinstance(resp.json(), dict) and resp.json().get("issuer"):
            return {"configurado": True, "disponible": True, "latencia_ms": ms,
                    "detalle": "Proveedor OIDC accesible."}
        return {"configurado": True, "disponible": False, "latencia_ms": ms,
                "detalle": f"Proveedor OIDC respondió HTTP {resp.status_code}."}
    except (httpx.HTTPError, ValueError, TypeError):
        ms = int((monotonic() - inicio) * 1000)
        return {"configurado": True, "disponible": False, "latencia_ms": ms,
                "detalle": "Proveedor OIDC no accesible en este momento."}


def estado(db: Session, actor: Actor, *, comprobar_externos: bool = False) -> dict:
    exigir(actor, "operacion_ti.consultar")
    inicio_db = monotonic()
    db.execute(text("SELECT 1")).scalar()
    db_ms = int((monotonic() - inicio_db) * 1000)

    usr_rows = db.execute(text("""
        SELECT rol_id,
               count(*)::int AS total,
               count(*) FILTER (WHERE activo)::int AS activos
        FROM usuario
        GROUP BY rol_id
        ORDER BY rol_id
    """)).mappings().all()
    total_usuarios = sum(int(r["total"]) for r in usr_rows)
    activos_usuarios = sum(int(r["activos"]) for r in usr_rows)
    por_rol = {r["rol_id"]: int(r["total"]) for r in usr_rows}

    sesiones_activas = int(db.execute(text("""
        SELECT count(*)::int FROM seguridad.sesion
        WHERE revocada_en IS NULL AND vence > now()
    """)).scalar() or 0)

    pdf_rows = db.execute(text("SELECT estado, count(*)::int AS total FROM procesamiento_pdf GROUP BY estado")).mappings().all()
    cola_pdf = {k: 0 for k in ESTADOS_PDF}
    for r in pdf_rows:
        if r["estado"] in cola_pdf:
            cola_pdf[r["estado"]] = int(r["total"])

    salud_pdf = db.execute(text("""
        SELECT
            count(*) FILTER (WHERE estado = 'procesando' AND tomado < now() - interval '20 minutes')::int AS estancados,
            count(*) FILTER (WHERE estado = 'fallido' AND reencolados >= :max_reenc)::int AS agotados,
            EXTRACT(EPOCH FROM (now() - min(creado) FILTER (WHERE estado = 'pendiente')))::int AS antiguedad_pendiente_seg
        FROM procesamiento_pdf
    """), {"max_reenc": MAX_REENCOLADOS_PDF}).mappings().first() or {}

    prop_rows = db.execute(text("SELECT estado, count(*)::int AS total FROM propuesta_agente GROUP BY estado")).mappings().all()
    cola_propuestas = {k: 0 for k in ESTADOS_PROPUESTA}
    for r in prop_rows:
        if r["estado"] in cola_propuestas:
            cola_propuestas[r["estado"]] = int(r["total"])

    cal = db.execute(text(
        "SELECT count(*)::int AS dias_validados, min(fecha) AS desde, max(fecha) AS hasta FROM calendario_dia WHERE validado"
    )).mappings().first()
    errores_calidad = int(db.execute(text("SELECT count(*)::int FROM error_calidad_datos")).scalar() or 0)
    cache_total = int(db.execute(text("SELECT count(*)::int FROM respuesta_cache")).scalar() or 0)

    if comprobar_externos:
        alm_estado = archivos_pdf.verificar_disponibilidad()
        oidc_estado = _verificar_oidc_disponible()
    else:
        alm_estado = {
            "configurado": bool(settings.pdf_bucket),
            "disponible": None,
            "latencia_ms": None,
            "detalle": "Sonda externa omitida (usa comprobar_externos=true).",
        }
        oidc_estado = {
            "configurado": bool(settings.oidc_issuer),
            "disponible": None,
            "latencia_ms": None,
            "detalle": "Sonda externa omitida (usa comprobar_externos=true).",
        }

    return {
        "entorno": settings.app_env,
        "base_de_datos": "ok",
        "base_de_datos_disponible": True,
        "oidc_configurado": bool(settings.oidc_issuer),
        "altas_keycloak_configurado": altas_keycloak.configurado(),
        "bucket_pdf_configurado": bool(settings.pdf_bucket),
        "servicios": {
            "base_de_datos": {
                "configurado": True,
                "disponible": True,
                "latencia_ms": db_ms,
                "detalle": "PostgreSQL accesible.",
            },
            "almacenamiento_pdf": alm_estado,
            "oidc": oidc_estado,
        },
        "ia_habilitada": settings.llm_enabled,
        "chat_habilitado": bool(settings.chat_enabled and settings.llm_enabled),
        "corte": settings.hoy().isoformat(),
        "cola_pdf": {
            **cola_pdf,
            "total": sum(cola_pdf.values()),
            "estancados": int(salud_pdf.get("estancados") or 0),
            "agotados": int(salud_pdf.get("agotados") or 0),
            "antiguedad_pendiente_seg": salud_pdf.get("antiguedad_pendiente_seg"),
        },
        "cola_propuestas": {**cola_propuestas, "total": sum(cola_propuestas.values())},
        "sesiones_activas": sesiones_activas,
        "usuarios": {
            "total": total_usuarios,
            "activos": activos_usuarios,
            "inactivos": total_usuarios - activos_usuarios,
            "por_rol": por_rol,
        },
        "calendario": {
            "dias_validados": int(cal["dias_validados"]) if cal and cal["dias_validados"] is not None else 0,
            "desde": cal["desde"].isoformat() if cal and cal["desde"] else None,
            "hasta": cal["hasta"].isoformat() if cal and cal["hasta"] else None,
        },
        "errores_calidad_total": errores_calidad,
        "cache_respuestas_total": cache_total,
        "nota": "Vista técnica exclusiva para Administración TI (OTI). Distingue configuración y disponibilidad; no expone expedientes, PDFs ni propuestas IA.",
    }


def conciliar_huerfanos_pdf(
    db: Session,
    actor: Actor,
    *,
    motivo: str,
    eliminar: bool = False,
    edad_minima_minutos: int = 30,
    limite: int = 500,
) -> dict:
    exigir(actor, "operacion_ti.mantener")
    informe = archivos_pdf.conciliar_huerfanos(
        db,
        edad_minima_minutos=edad_minima_minutos,
        eliminar=eliminar,
        limite=limite,
    )
    _registrar_auditoria(
        db, actor, "conciliar_pdf_huerfanos", "almacenamiento_pdf", None, motivo,
        resultado="ok" if informe["errores_eliminacion"] == 0 else "error",
        estado_nuevo={
            "modo": informe["modo"],
            "revisados": informe["revisados"],
            "recientes_omitidos": informe["recientes_omitidos"],
            "huerfanos_total": informe["huerfanos_total"],
            "eliminados": informe["eliminados"],
            "errores_eliminacion": informe["errores_eliminacion"],
        },
    )
    db.commit()
    return informe


def listar_cola_pdf(db: Session, actor: Actor, page: int = 1, page_size: int = 20) -> dict:
    exigir(actor, "operacion_ti.consultar")
    offset = (page - 1) * page_size
    total = int(db.execute(text("SELECT count(*)::int FROM procesamiento_pdf")).scalar() or 0)
    filas = db.execute(text("""
        SELECT recepcion_id, estado, intentos, intentos_totales, reencolados, bytes, creado, tomado, error
        FROM procesamiento_pdf
        ORDER BY CASE estado WHEN 'fallido' THEN 0 WHEN 'procesando' THEN 1 WHEN 'pendiente' THEN 2 ELSE 3 END,
                 creado DESC
        LIMIT :limit OFFSET :offset
    """), {"limit": page_size, "offset": offset}).mappings().all()
    items = [{
        "recepcion_id": f["recepcion_id"],
        "estado": f["estado"],
        "intentos": int(f["intentos"]),
        "intentos_totales": int(f.get("intentos_totales", f["intentos"])),
        "reencolados": int(f.get("reencolados", 0)),
        "max_reencolados": MAX_REENCOLADOS_PDF,
        "bytes": int(f["bytes"]),
        "creado": f["creado"].isoformat() if hasattr(f["creado"], "isoformat") else f["creado"],
        "tomado": f["tomado"].isoformat() if hasattr(f["tomado"], "isoformat") else f["tomado"],
        "error": f["error"],
    } for f in filas]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def reencolar_pdf(db: Session, actor: Actor, recepcion_id: str, motivo: str) -> dict:
    exigir(actor, "operacion_ti.mantener")
    fila = db.execute(
        text("SELECT estado, intentos, intentos_totales, reencolados FROM procesamiento_pdf WHERE recepcion_id=:id"),
        {"id": recepcion_id},
    ).mappings().first()
    if fila is None:
        raise NoEncontrado("No existe ese trabajo de procesamiento PDF.")
    if fila["estado"] != "fallido":
        raise Conflicto("Solo se pueden reencolar trabajos PDF en estado fallido.")
    reencolados = int(fila.get("reencolados", 0))
    if reencolados >= MAX_REENCOLADOS_PDF:
        raise Conflicto(f"El trabajo ya alcanzó el límite de {MAX_REENCOLADOS_PDF} ciclos de reintento.")

    # Reinicia intentos del ciclo actual a 0 para que worker_pdf (WHERE intentos < 3) lo vuelva a tomar,
    # conservando el historial acumulado en intentos_totales y reencolados.
    db.execute(
        text("""
            UPDATE procesamiento_pdf
            SET estado='pendiente', intentos=0, reencolados=reencolados+1, error=NULL, tomado=NULL
            WHERE recepcion_id=:id AND estado='fallido'
        """),
        {"id": recepcion_id},
    )
    nuevo_reencolados = reencolados + 1
    _registrar_auditoria(
        db, actor, "reencolar_pdf", "procesamiento_pdf", recepcion_id, motivo,
        resultado="ok",
        estado_anterior={
            "estado": fila["estado"],
            "intentos": int(fila["intentos"]),
            "intentos_totales": int(fila.get("intentos_totales", fila["intentos"])),
            "reencolados": reencolados,
        },
        estado_nuevo={
            "estado": "pendiente",
            "intentos": 0,
            "intentos_totales": int(fila.get("intentos_totales", fila["intentos"])),
            "reencolados": nuevo_reencolados,
        },
    )
    db.commit()
    return {
        "recepcion_id": recepcion_id,
        "estado": "pendiente",
        "intentos": 0,
        "intentos_totales": int(fila.get("intentos_totales", fila["intentos"])),
        "reencolados": nuevo_reencolados,
    }


def limpiar_cache_respuestas(db: Session, actor: Actor, motivo: str, confirmar: bool) -> dict:
    exigir(actor, "operacion_ti.mantener")
    if not confirmar:
        raise DatosInvalidos("Confirma explícitamente la limpieza del caché técnico (confirmar=true).")
    resultado = db.execute(text("DELETE FROM respuesta_cache"))
    eliminadas = int(resultado.rowcount or 0)
    _registrar_auditoria(
        db, actor, "limpiar_cache", "respuesta_cache", None, motivo,
        resultado="ok",
        estado_nuevo={"eliminadas": eliminadas},
    )
    db.commit()
    return {"eliminadas": eliminadas}


def listar_eps_disponibles(db: Session, actor: Actor) -> list[dict]:
    exigir(actor, "usuarios.gestionar")
    filas = db.scalars(repo.empresas_operativas().order_by(Eps.nombre, Eps.id))
    return [{"id": e.id, "nombre": e.nombre, "region": e.region} for e in filas]


def listar_usuarios(db: Session, actor: Actor, page: int = 1, page_size: int = 20) -> dict:
    exigir(actor, "usuarios.gestionar")
    offset = (page - 1) * page_size
    total = int(db.execute(text("SELECT count(*)::int FROM usuario")).scalar() or 0)
    filas = db.execute(text("""
        SELECT u.id, u.nombre_visible, u.perfil, u.rol_id, u.eps_id, e.nombre AS eps,
               u.activo, u.alta_id::text AS alta_id, u.correo,
               EXISTS(SELECT 1 FROM seguridad.identidad_oidc i WHERE i.usuario_id = u.id) AS tiene_oidc,
               (SELECT count(*)::int FROM seguridad.sesion s
                WHERE s.usuario_id = u.id AND s.revocada_en IS NULL AND s.vence > now()) AS sesiones_activas
        FROM usuario u
        LEFT JOIN eps e ON e.id = u.eps_id
        ORDER BY u.perfil, u.rol_id, u.nombre_visible, u.id
        LIMIT :limit OFFSET :offset
    """), {"limit": page_size, "offset": offset}).mappings().all()
    items = [{
        "id": f["id"],
        "nombre_visible": f["nombre_visible"],
        "perfil": f["perfil"],
        "rol_id": f["rol_id"],
        "eps_id": f["eps_id"],
        "eps": f["eps"],
        "activo": bool(f["activo"]),
        "alta_id": f.get("alta_id"),
        "correo": f.get("correo"),
        "tiene_oidc": bool(f["tiene_oidc"]),
        "sesiones_activas": int(f["sesiones_activas"]),
        "es_propia": f["id"] == actor.usuario_id,
    } for f in filas]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def _identidad_de_usuario(db: Session, usuario_id: str) -> dict | None:
    fila = db.execute(
        text("SELECT issuer, subject FROM seguridad.identidad_oidc WHERE usuario_id = :id"),
        {"id": usuario_id},
    ).mappings().first()
    return dict(fila) if fila else None


def _respuesta_alta_eps(usuario: Usuario, eps_nombre: str, identidad: dict | None, *, reintento: bool = False) -> dict:
    return {
        "id": usuario.id,
        "alta_id": str(usuario.alta_id) if usuario.alta_id else None,
        "nombre_visible": usuario.nombre_visible,
        "correo": usuario.correo,
        "perfil": usuario.perfil,
        "rol_id": usuario.rol_id,
        "eps_id": usuario.eps_id,
        "eps": eps_nombre,
        "activo": bool(usuario.activo),
        "tiene_oidc": identidad is not None,
        "issuer": identidad["issuer"] if identidad else None,
        "subject": identidad["subject"] if identidad else None,
        "estado_alta": "vinculada_pendiente" if identidad else "pendiente_vinculo",
        "reintento": reintento,
    }


def _resolver_o_crear_cuenta_eps(db: Session, actor: Actor, datos: dict, eps_nombre: str) -> tuple[Usuario, dict | None, bool]:
    """Transacción 1: persiste (o reutiliza) la cuenta EPS pendiente con alta_id UUID antes de llamar a Keycloak."""
    nombre_usuario = datos["nombre_usuario"]
    correo = datos["correo"]
    nombre_visible = f"{datos['nombres']} {datos['apellidos']}".strip()
    eps_id = datos["eps_id"]
    motivo = f"Alta EPS {eps_id} para {nombre_usuario}"

    existente = db.get(Usuario, nombre_usuario)
    if existente is not None:
        identidad = _identidad_de_usuario(db, existente.id)
        misma_solicitud = (
            existente.perfil == "eps"
            and existente.rol_id == "eps"
            and existente.eps_id == eps_id
            and (existente.correo or "").casefold() == correo.casefold()
            and not existente.activo
            and existente.alta_id is not None
        )
        if misma_solicitud:
            return existente, identidad, True
        _registrar_auditoria(
            db, actor, "alta_eps_rechazada", "usuario", nombre_usuario, motivo,
            resultado="rechazado", eps_id=eps_id,
            estado_anterior={"perfil": existente.perfil, "rol_id": existente.rol_id, "eps_id": existente.eps_id, "activo": bool(existente.activo)},
        )
        db.commit()
        raise Conflicto("Ya existe una cuenta registrada con ese nombre de usuario.")

    alta_id = str(uuid.uuid4())
    nuevo = Usuario(
        id=nombre_usuario,
        nombre_visible=nombre_visible,
        perfil="eps",
        eps_id=eps_id,
        rol_id="eps",
        activo=False,
        credenciales_version=1,
        alta_id=alta_id,
        correo=correo,
    )
    try:
        db.add(nuevo)
        db.flush()
        _registrar_auditoria(
            db, actor, "alta_eps_iniciada", "usuario", nombre_usuario, motivo,
            resultado="pendiente", eps_id=eps_id, alta_id=alta_id,
            estado_nuevo={"perfil": "eps", "rol_id": "eps", "eps_id": eps_id, "activo": False, "correo": correo},
        )
        db.commit()
        db.refresh(nuevo)
    except IntegrityError:
        db.rollback()
        reintento = db.get(Usuario, nombre_usuario)
        if (reintento is not None and reintento.perfil == "eps" and reintento.eps_id == eps_id
                and (reintento.correo or "").casefold() == correo.casefold() and not reintento.activo and reintento.alta_id):
            return reintento, _identidad_de_usuario(db, reintento.id), True
        raise Conflicto("Ya existe una cuenta registrada con ese nombre de usuario.") from None
    return nuevo, None, False


def alta_usuario_eps(db: Session, actor: Actor, datos: dict) -> dict:
    """Registra una cuenta EPS pendiente en PostgreSQL y prepara su identidad en Keycloak QA."""
    exigir(actor, "usuarios.gestionar")
    eps = db.scalars(repo.empresas_operativas().where(Eps.id == datos["eps_id"])).first()
    if eps is None:
        raise DatosInvalidos("La EPS seleccionada no existe en el catálogo operativo.")

    # Paso 1: confirmar estado persistido y alta_id ANTES de contactar a Keycloak.
    usuario, identidad_existente, es_reintento = _resolver_o_crear_cuenta_eps(db, actor, datos, eps.nombre)
    if identidad_existente is not None:
        return _respuesta_alta_eps(usuario, eps.nombre, identidad_existente, reintento=True)

    # Paso 2: llamar al adaptador de Keycloak fuera de transacción de BD.
    solicitud = altas_keycloak.AltaIdentidadEps(
        alta_id=str(usuario.alta_id),
        nombre_usuario=usuario.id,
        correo=datos["correo"],
        nombres=datos["nombres"],
        apellidos=datos["apellidos"],
    )
    try:
        preparada = altas_keycloak.preparar_identidad_eps(solicitud)
    except (ServicioNoDisponible, Conflicto) as exc:
        _registrar_auditoria(
            db, actor, "alta_eps_vinculo_pendiente", "usuario", usuario.id, str(exc),
            resultado="error", eps_id=eps.id, alta_id=str(usuario.alta_id),
            estado_nuevo={"activo": False, "tiene_oidc": False},
        )
        db.commit()
        raise

    # Paso 3: guardar (issuer, subject) en seguridad.identidad_oidc manteniendo acceso pendiente (activo=False).
    return _persistir_vinculo_oidc(
        db, actor, usuario, eps.nombre, preparada.issuer, preparada.id_keycloak,
        f"Vínculo OIDC preparado para cuenta EPS {usuario.id}",
        reintento=es_reintento,
    )


def _persistir_vinculo_oidc(
    db: Session,
    actor: Actor,
    usuario: Usuario,
    eps_nombre: str,
    issuer: str,
    subject: str,
    motivo: str,
    *,
    reintento: bool = False,
) -> dict:
    ocupado_por = db.execute(
        text("SELECT usuario_id FROM seguridad.identidad_oidc WHERE issuer = :issuer AND subject = :subject"),
        {"issuer": issuer, "subject": subject},
    ).scalar()
    if ocupado_por is not None and ocupado_por != usuario.id:
        _registrar_auditoria(
            db, actor, "alta_eps_vinculo_rechazado", "usuario", usuario.id,
            "La identidad OIDC ya está vinculada a otra cuenta del portal.",
            resultado="rechazado", eps_id=usuario.eps_id,
            alta_id=str(usuario.alta_id) if usuario.alta_id else None,
        )
        db.commit()
        raise Conflicto("Esa identidad OIDC ya está vinculada a otra cuenta del portal.")

    if ocupado_por is None:
        try:
            db.execute(
                text("""
                    INSERT INTO seguridad.identidad_oidc(issuer, subject, usuario_id)
                    VALUES (:issuer, :subject, :usuario_id)
                """),
                {"issuer": issuer, "subject": subject, "usuario_id": usuario.id},
            )
            _registrar_auditoria(
                db, actor, "alta_eps_vinculada", "usuario", usuario.id, motivo,
                resultado="ok", eps_id=usuario.eps_id,
                alta_id=str(usuario.alta_id) if usuario.alta_id else None,
                estado_nuevo={"issuer": issuer, "subject": subject, "activo": bool(usuario.activo)},
            )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise Conflicto("La cuenta o esa identidad OIDC ya cuenta con un vínculo registrado.") from exc

    return _respuesta_alta_eps(
        usuario, eps_nombre, {"issuer": issuer, "subject": subject}, reintento=reintento,
    )


def vincular_identidad_oidc(db: Session, actor: Actor, usuario_id: str, datos: dict) -> dict:
    """Vincula manualmente un (issuer, subject) verificado para una cuenta pendiente de vínculo."""
    exigir(actor, "usuarios.gestionar")
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise NoEncontrado("La cuenta indicada no existe.")
    if usuario.activo:
        raise Conflicto("Solo se pueden vincular identidades OIDC en cuentas pendientes de activación.")
    existente = _identidad_de_usuario(db, usuario.id)
    issuer = datos["issuer"]
    subject = datos["subject"]
    if settings.oidc_issuer and issuer != settings.oidc_issuer:
        raise DatosInvalidos("El emisor OIDC no coincide con el realm configurado en el portal.")
    eps = db.get(Eps, usuario.eps_id) if usuario.eps_id else None
    eps_nombre = eps.nombre if eps else ""
    if existente is not None:
        if existente["issuer"] == issuer and existente["subject"] == subject:
            return _respuesta_alta_eps(usuario, eps_nombre, existente, reintento=True)
        raise Conflicto("La cuenta ya tiene otra identidad OIDC vinculada.")
    return _persistir_vinculo_oidc(db, actor, usuario, eps_nombre, issuer, subject, datos["motivo"])


def actualizar_usuario(db: Session, actor: Actor, usuario_id: str, datos: dict) -> dict:
    exigir(actor, "usuarios.gestionar")
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise NoEncontrado("La cuenta indicada no existe.")
    nuevo_activo = datos.get("activo")
    nuevo_rol = datos.get("rol_id")
    if usuario.id == actor.usuario_id:
        if nuevo_activo is False or (nuevo_rol is not None and nuevo_rol != usuario.rol_id):
            raise Conflicto("No puedes desactivar tu propia cuenta ni retirar tu propio rol.")
    if nuevo_rol is not None and ROLES.get(nuevo_rol) != usuario.perfil:
        raise DatosInvalidos("El rol indicado no corresponde al perfil de esta cuenta.")

    # OTI-01: impedir cambios unilaterales hacia o desde roles privilegiados (Jefatura DRE y OTI).
    if nuevo_rol is not None and nuevo_rol != usuario.rol_id:
        if nuevo_rol in ROLES_PRIVILEGIADOS or usuario.rol_id in ROLES_PRIVILEGIADOS:
            _registrar_auditoria(
                db, actor, "cambiar_rol_restringido", "usuario", usuario.id, datos["motivo"],
                resultado="rechazado", eps_id=usuario.eps_id,
                estado_anterior={"rol_id": usuario.rol_id, "activo": bool(usuario.activo)},
                estado_nuevo={"rol_id": nuevo_rol},
            )
            db.commit()
            raise AccesoDenegado(
                "Cambiar hacia o desde los roles Jefatura DRE o Administración TI (OTI) requiere el procedimiento formal acordado con SUNASS."
            )

    if nuevo_activo is True and not usuario.activo:
        identidad = _identidad_de_usuario(db, usuario.id)
        if identidad is None:
            raise Conflicto("La cuenta aún no tiene identidad OIDC vinculada; completa el vínculo antes de activarla.")
        if settings.app_env == "qa" and usuario.perfil == "eps" and usuario.alta_id is not None:
            altas_keycloak.comprobar_identidad_habilitada(
                issuer=identidad["issuer"], subject=identidad["subject"], alta_id=str(usuario.alta_id),
                nombre_usuario=usuario.id, correo=usuario.correo or "",
            )

    estado_anterior = {"activo": bool(usuario.activo), "rol_id": usuario.rol_id}
    cambia_activo = nuevo_activo is not None and bool(usuario.activo) != bool(nuevo_activo)
    cambia_rol = nuevo_rol is not None and usuario.rol_id != nuevo_rol

    if cambia_activo or cambia_rol:
        # Revocar primero las sesiones activas con marca >= creada antes de disparar usuario_revoca.
        ahora = datetime.now(timezone.utc)
        for ses in db.scalars(select(SesionPersistente).where(
            SesionPersistente.usuario_id == usuario.id,
            SesionPersistente.revocada_en.is_(None),
        )):
            ses.revocada_en = max(ahora, ses.creada)
            ses.motivo_revocacion = f"Cambio de cuenta por Administración TI ({actor.usuario_id})"
        db.flush()
        if cambia_activo:
            usuario.activo = bool(nuevo_activo)
        if cambia_rol:
            usuario.rol_id = nuevo_rol
        estado_nuevo = {"activo": bool(usuario.activo), "rol_id": usuario.rol_id}
        _auditar_evento_acceso(
            db, usuario.id, "revocacion",
            f"OTI ({actor.usuario_id}): {datos['motivo']} ({estado_anterior} -> {estado_nuevo})",
        )
        _registrar_auditoria(
            db, actor, "actualizar_usuario", "usuario", usuario.id, datos["motivo"],
            resultado="ok", eps_id=usuario.eps_id,
            estado_anterior=estado_anterior, estado_nuevo=estado_nuevo,
        )
        db.commit()
        db.refresh(usuario)

    eps = db.get(Eps, usuario.eps_id) if usuario.eps_id else None
    return {
        "id": usuario.id,
        "nombre_visible": usuario.nombre_visible,
        "perfil": usuario.perfil,
        "rol_id": usuario.rol_id,
        "eps_id": usuario.eps_id,
        "eps": eps.nombre if eps else None,
        "activo": bool(usuario.activo),
    }


def listar_sesiones(db: Session, actor: Actor, page: int = 1, page_size: int = 20) -> dict:
    exigir(actor, "operacion_ti.consultar")
    offset = (page - 1) * page_size
    total = int(db.execute(text("""
        SELECT count(*)::int FROM seguridad.sesion
        WHERE revocada_en IS NULL AND vence > now()
    """)).scalar() or 0)
    filas = db.execute(text("""
        SELECT s.id::text AS id, s.usuario_id, u.nombre_visible, u.perfil, u.rol_id,
               s.creada, s.vence, (s.oidc_sid IS NOT NULL) AS oidc
        FROM seguridad.sesion s
        LEFT JOIN usuario u ON u.id = s.usuario_id
        WHERE s.revocada_en IS NULL AND s.vence > now()
        ORDER BY s.creada DESC
        LIMIT :limit OFFSET :offset
    """), {"limit": page_size, "offset": offset}).mappings().all()
    items = [{
        "id": str(f["id"]),
        "usuario_id": f["usuario_id"],
        "nombre_visible": f["nombre_visible"] or f["usuario_id"],
        "perfil": f["perfil"],
        "rol_id": f["rol_id"],
        "creada": f["creada"].isoformat() if hasattr(f["creada"], "isoformat") else f["creada"],
        "vence": f["vence"].isoformat() if hasattr(f["vence"], "isoformat") else f["vence"],
        "oidc": bool(f["oidc"]),
    } for f in filas]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def revocar_sesion(db: Session, actor: Actor, sesion_id: str, motivo: str) -> dict:
    exigir(actor, "usuarios.gestionar")
    try:
        uuid.UUID(sesion_id)
    except ValueError as exc:
        raise NoEncontrado("La sesión no existe.") from exc
    reg = db.get(SesionPersistente, sesion_id)
    if reg is None:
        raise NoEncontrado("La sesión no existe.")
    if reg.revocada_en is None:
        ahora = datetime.now(timezone.utc)
        reg.revocada_en = max(ahora, reg.creada)
        reg.motivo_revocacion = f"Revocada por Administración TI ({actor.usuario_id}): {motivo}"
        _auditar_evento_acceso(db, reg.usuario_id, "revocacion", f"Sesión {sesion_id} revocada por OTI ({actor.usuario_id}): {motivo}")
        _registrar_auditoria(
            db, actor, "revocar_sesion", "sesion", str(reg.id), motivo,
            resultado="ok",
            estado_anterior={"usuario_id": reg.usuario_id, "revocada": False},
            estado_nuevo={"usuario_id": reg.usuario_id, "revocada": True},
        )
        db.commit()
    return {"sesion_id": str(reg.id), "revocada": True}


def listar_auditoria(db: Session, actor: Actor, page: int = 1, page_size: int = 20) -> dict:
    exigir(actor, "operacion_ti.consultar")
    offset = (page - 1) * page_size
    total = int(db.execute(text("SELECT count(*)::int FROM seguridad.auditoria_ti")).scalar() or 0)
    filas = db.execute(text("""
        SELECT a.id, a.actor_id, u.nombre_visible AS actor_nombre, a.accion, a.objetivo_tipo,
               a.objetivo_id, a.eps_id, a.alta_id::text AS alta_id, a.motivo,
               a.estado_anterior, a.estado_nuevo, a.resultado, a.registrado
        FROM seguridad.auditoria_ti a
        LEFT JOIN usuario u ON u.id = a.actor_id
        ORDER BY a.registrado DESC, a.id DESC
        LIMIT :limit OFFSET :offset
    """), {"limit": page_size, "offset": offset}).mappings().all()
    items = [{
        "id": int(f["id"]),
        "actor_id": f["actor_id"],
        "actor_nombre": f["actor_nombre"] or f["actor_id"],
        "accion": f["accion"],
        "objetivo_tipo": f["objetivo_tipo"],
        "objetivo_id": f["objetivo_id"],
        "eps_id": f["eps_id"],
        "alta_id": f["alta_id"],
        "motivo": f["motivo"],
        "estado_anterior": f["estado_anterior"],
        "estado_nuevo": f["estado_nuevo"],
        "resultado": f["resultado"],
        "registrado": f["registrado"].isoformat() if hasattr(f["registrado"], "isoformat") else f["registrado"],
    } for f in filas]
    return {"items": items, "total": total, "page": page, "page_size": page_size}
