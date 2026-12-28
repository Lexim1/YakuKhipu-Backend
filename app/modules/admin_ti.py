"""Operación técnica exclusiva de Administración TI (sin acceso a expedientes ni PDFs)."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..auth.permisos import ROLES, exigir
from ..core.config import settings
from ..core.errores import Conflicto, DatosInvalidos, NoEncontrado
from ..models import Eps, RespuestaCache, Usuario
from ..models.seguridad import SesionPersistente
from ..schemas.comun import Actor

ESTADOS_PDF = ("pendiente", "procesando", "listo", "fallido")
ESTADOS_PROPUESTA = ("pendiente", "procesando", "lista", "sin_evidencia", "fallida", "aceptada", "rechazada")


def _auditar_ti(db: Session, usuario_id: str | None, evento: str, detalle: str) -> None:
    db.execute(
        text("INSERT INTO seguridad.evento_acceso(usuario_id, evento, detalle) VALUES (:id, :evento, :detalle)"),
        {"id": usuario_id, "evento": evento, "detalle": detalle[:1000]},
    )


def estado(db: Session, actor: Actor) -> dict:
    exigir(actor, "operacion_ti.consultar")
    db.execute(text("SELECT 1")).scalar()
    usuarios = list(db.scalars(select(Usuario)))
    por_rol = dict(sorted(Counter(u.rol_id for u in usuarios).items()))
    ahora = datetime.now(timezone.utc)
    sesiones_activas = sum(
        1 for s in db.scalars(select(SesionPersistente).where(SesionPersistente.revocada_en.is_(None)))
        if s.vence > ahora
    )

    pdf_rows = db.execute(text("SELECT estado, count(*)::int AS total FROM procesamiento_pdf GROUP BY estado")).mappings().all()
    cola_pdf = {k: 0 for k in ESTADOS_PDF}
    for r in pdf_rows:
        if r["estado"] in cola_pdf:
            cola_pdf[r["estado"]] = int(r["total"])

    prop_rows = db.execute(text("SELECT estado, count(*)::int AS total FROM propuesta_agente GROUP BY estado")).mappings().all()
    cola_propuestas = {k: 0 for k in ESTADOS_PROPUESTA}
    for r in prop_rows:
        if r["estado"] in cola_propuestas:
            cola_propuestas[r["estado"]] = int(r["total"])

    cal = db.execute(text(
        "SELECT count(*)::int AS dias_validados, min(fecha) AS desde, max(fecha) AS hasta FROM calendario_dia WHERE validado"
    )).mappings().first()
    errores_calidad = int(db.execute(text("SELECT count(*)::int FROM error_calidad_datos")).scalar() or 0)
    cache_total = len(list(db.scalars(select(RespuestaCache))))

    return {
        "entorno": settings.app_env,
        "base_de_datos": "ok",
        "oidc_configurado": bool(settings.oidc_issuer),
        "bucket_pdf_configurado": bool(settings.pdf_bucket),
        "ia_habilitada": settings.llm_enabled,
        "chat_habilitado": bool(settings.chat_enabled and settings.llm_enabled),
        "corte": settings.hoy().isoformat(),
        "cola_pdf": {**cola_pdf, "total": sum(cola_pdf.values())},
        "cola_propuestas": {**cola_propuestas, "total": sum(cola_propuestas.values())},
        "sesiones_activas": sesiones_activas,
        "usuarios": {
            "total": len(usuarios),
            "activos": sum(1 for u in usuarios if u.activo),
            "inactivos": sum(1 for u in usuarios if not u.activo),
            "por_rol": por_rol,
        },
        "calendario": {
            "dias_validados": int(cal["dias_validados"]) if cal and cal["dias_validados"] is not None else 0,
            "desde": cal["desde"].isoformat() if cal and cal["desde"] else None,
            "hasta": cal["hasta"].isoformat() if cal and cal["hasta"] else None,
        },
        "errores_calidad_total": errores_calidad,
        "cache_respuestas_total": cache_total,
        "nota": "Vista técnica exclusiva para Administración TI. No expone expedientes, PDFs ni aprobación de propuestas IA.",
    }


def listar_cola_pdf(db: Session, actor: Actor) -> list[dict]:
    exigir(actor, "operacion_ti.consultar")
    filas = db.execute(text("""
        SELECT recepcion_id, estado, intentos, bytes, creado, tomado, error
        FROM procesamiento_pdf
        ORDER BY CASE estado WHEN 'fallido' THEN 0 WHEN 'procesando' THEN 1 WHEN 'pendiente' THEN 2 ELSE 3 END,
                 creado DESC
        LIMIT 50
    """)).mappings().all()
    salida = []
    for f in filas:
        salida.append({
            "recepcion_id": f["recepcion_id"],
            "estado": f["estado"],
            "intentos": int(f["intentos"]),
            "bytes": int(f["bytes"]),
            "creado": f["creado"].isoformat() if hasattr(f["creado"], "isoformat") else f["creado"],
            "tomado": f["tomado"].isoformat() if hasattr(f["tomado"], "isoformat") else f["tomado"],
            "error": f["error"],
        })
    return salida


def reencolar_pdf(db: Session, actor: Actor, recepcion_id: str, motivo: str) -> dict:
    exigir(actor, "operacion_ti.consultar")
    estado_actual = db.execute(
        text("SELECT estado FROM procesamiento_pdf WHERE recepcion_id=:id"),
        {"id": recepcion_id},
    ).scalar()
    if estado_actual is None:
        raise NoEncontrado("No existe ese trabajo de procesamiento PDF.")
    if estado_actual != "fallido":
        raise Conflicto("Solo se pueden reencolar trabajos PDF en estado fallido.")
    db.execute(
        text("UPDATE procesamiento_pdf SET estado='pendiente', error=NULL, tomado=NULL WHERE recepcion_id=:id AND estado='fallido'"),
        {"id": recepcion_id},
    )
    _auditar_ti(db, actor.usuario_id, "renovacion", f"Reencolado PDF {recepcion_id}: {motivo}")
    db.commit()
    return {"recepcion_id": recepcion_id, "estado": "pendiente"}


def limpiar_cache_respuestas(db: Session, actor: Actor) -> dict:
    exigir(actor, "operacion_ti.consultar")
    eliminadas = len(list(db.scalars(select(RespuestaCache))))
    db.execute(text("DELETE FROM respuesta_cache"))
    db.commit()
    return {"eliminadas": eliminadas}


def listar_usuarios(db: Session, actor: Actor) -> list[dict]:
    exigir(actor, "usuarios.gestionar")
    usuarios = list(db.scalars(select(Usuario).order_by(Usuario.perfil, Usuario.rol_id, Usuario.nombre_visible, Usuario.id)))
    eps_ids = {u.eps_id for u in usuarios if u.eps_id}
    empresas = {e.id: e.nombre for e in db.scalars(select(Eps).where(Eps.id.in_(eps_ids)))} if eps_ids else {}
    ahora = datetime.now(timezone.utc)
    sesiones = Counter(
        s.usuario_id for s in db.scalars(select(SesionPersistente).where(SesionPersistente.revocada_en.is_(None)))
        if s.vence > ahora
    )
    con_oidc = set(db.execute(text("SELECT DISTINCT usuario_id FROM seguridad.identidad_oidc")).scalars().all())
    return [{
        "id": u.id,
        "nombre_visible": u.nombre_visible,
        "perfil": u.perfil,
        "rol_id": u.rol_id,
        "eps_id": u.eps_id,
        "eps": empresas.get(u.eps_id) if u.eps_id else None,
        "activo": bool(u.activo),
        "tiene_oidc": u.id in con_oidc,
        "sesiones_activas": sesiones[u.id],
        "es_propia": u.id == actor.usuario_id,
    } for u in usuarios]


def actualizar_usuario(db: Session, actor: Actor, usuario_id: str, datos: dict) -> dict:
    exigir(actor, "usuarios.gestionar")
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise NoEncontrado("La cuenta indicada no existe.")
    nuevo_activo = datos.get("activo")
    nuevo_rol = datos.get("rol_id")
    if usuario.id == actor.usuario_id:
        if nuevo_activo is False or (nuevo_rol is not None and nuevo_rol != usuario.rol_id):
            raise Conflicto("No puedes desactivar tu propia cuenta ni retirar tu propio rol Administrador TI.")
    if nuevo_rol is not None and ROLES.get(nuevo_rol) != usuario.perfil:
        raise DatosInvalidos("El rol indicado no corresponde al perfil de esta cuenta.")

    cambios = []
    cambia_activo = nuevo_activo is not None and bool(usuario.activo) != bool(nuevo_activo)
    cambia_rol = nuevo_rol is not None and usuario.rol_id != nuevo_rol
    if cambia_activo:
        cambios.append(f"activo: {bool(usuario.activo)} -> {bool(nuevo_activo)}")
    if cambia_rol:
        cambios.append(f"rol_id: {usuario.rol_id} -> {nuevo_rol}")

    if cambios:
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
        _auditar_ti(db, usuario.id, "revocacion", f"TI ({actor.usuario_id}): {datos['motivo']} ({'; '.join(cambios)})")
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


def listar_sesiones(db: Session, actor: Actor) -> list[dict]:
    exigir(actor, "operacion_ti.consultar")
    ahora = datetime.now(timezone.utc)
    activas = [
        s for s in db.scalars(select(SesionPersistente).where(SesionPersistente.revocada_en.is_(None)).order_by(SesionPersistente.creada.desc()))
        if s.vence > ahora
    ]
    uids = {s.usuario_id for s in activas}
    usuarios = {u.id: u for u in db.scalars(select(Usuario).where(Usuario.id.in_(uids)))} if uids else {}
    salida = []
    for s in activas:
        u = usuarios.get(s.usuario_id)
        salida.append({
            "id": str(s.id),
            "usuario_id": s.usuario_id,
            "nombre_visible": u.nombre_visible if u else s.usuario_id,
            "perfil": u.perfil if u else None,
            "rol_id": u.rol_id if u else None,
            "creada": s.creada.isoformat(),
            "vence": s.vence.isoformat(),
            "oidc": bool(s.oidc_sid),
        })
    return salida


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
        _auditar_ti(db, reg.usuario_id, "revocacion", f"Sesión {sesion_id} revocada por TI ({actor.usuario_id}): {motivo}")
        db.commit()
    return {"sesion_id": str(reg.id), "revocada": True}
