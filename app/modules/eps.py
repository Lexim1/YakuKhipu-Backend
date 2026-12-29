"""Vista EPS: sus trámites, su siguiente acción y el informe de su presentación.

La EPS informa que presentó; SUNASS verifica la incorporación en una actuación posterior.
"""
from __future__ import annotations

import copy
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.errores import Conflicto, DatosInvalidos
from ..models import Actuacion, Alerta, Documento, Eps, Tramite
from ..repositories import tramites as repo
from ..schemas.comun import Actor
from . import plazos
from ..auth.permisos import exigir
from .tramites import FINALES, TEXTO_ESTADO, _guardar, _nueva, huella_peticion

ESTADO_CORTO = {"requiere_respuesta": "Requiere respuesta", "requiere_subsanacion": "Requiere subsanación",
                "en_evaluacion": "En evaluación"}
ESTADO_EPS = {"en_evaluacion": "en_evaluacion", "requiere_respuesta": "requiere_respuesta",
              "requiere_subsanacion": "requiere_subsanacion", "en_consulta": "en_consulta",
              "autorizado": "autorizado", "no_autorizado": "no_autorizado", "concluido": "concluido"}


def _ficha_generica(db: Session, t: Tramite) -> dict:
    """Ficha de un trámite sin presentación EPS cargada: se arma con sus columnas y documentos."""
    eps = db.get(Eps, t.eps_id)
    docs = db.scalars(select(Documento).where(Documento.tramite_id == t.id,
                                              Documento.visibilidad.in_(repo.VISIBLES["eps"]),
                                              Documento.estado_validacion.notin_(repo.ESTADOS_DOC_ANULADO))
                      .order_by(Documento.id)).all()
    acts = db.scalars(select(Actuacion).where(Actuacion.tramite_id == t.id).order_by(Actuacion.id)).all()
    acts = [a for a in acts if a.documento_id in {d.id for d in docs}]
    seguimiento = [{"titulo": a.titulo, "fecha_texto": plazos.fecha_corta(a.fecha_acreditada) if a.fecha_acreditada
                    else "Fecha por validar", "estado": "hecho"} for a in acts]
    if t.estado not in FINALES:
        seguimiento.append({"titulo": t.etapa, "fecha_texto": "En curso", "estado": "actual"})
    concluido = t.estado in FINALES
    return {"id": t.id, "eps": eps.nombre, "procedimiento": t.procedimiento, "titulo": t.titulo,
            "estado": ESTADO_EPS.get(t.estado, "en_evaluacion"), "estado_texto": TEXTO_ESTADO.get(t.estado, t.estado),
            "resumen": "El procedimiento concluyó." if concluido else "Sunass está evaluando. No tienes tareas pendientes.",
            "simulado": t.simulado, "siguiente_accion": None,
            "aviso": {"tipo": "concluido", "titulo": "Trámite concluido", "etiqueta": "Trámite concluido",
                      "texto": "Revisa la resolución en tus documentos.", "enlace": None} if concluido else None,
            "documentos": [{"id": d.id, "titulo": d.titulo, "pagina": 1} for d in docs],
            "seguimiento": seguimiento, "respuesta_informada": None}


def ficha(db: Session, t: Tramite, hoy: date) -> dict:
    f = copy.deepcopy(t.ficha_eps) if t.ficha_eps else _ficha_generica(db, t)
    f["eps"] = db.get(Eps, t.eps_id).nombre
    f['documentos']=[{'id':d.id,'titulo':d.titulo,'pagina':1} for d in repo.documentos_visibles(db,Actor(perfil='eps',eps_id=t.eps_id,permisos=["expediente.consultar"]),t.id)]
    f.pop("detalle_lista", None)
    accion = f.get("siguiente_accion")
    if accion and accion.get('fuente_documento_id'):
        from sqlalchemy import text
        from .reloj import calcular
        etapas=db.execute(text('''SELECT etapa FROM plazo WHERE tramite_id=:t AND tipo='oficio'
            AND documento_id=:doc AND validado'''),{'t':t.id,'doc':accion['fuente_documento_id']}).all()
        if len(etapas)==1:
            p=calcular(db,t,hoy,etapas[0][0],'oficio')
            if p['validacion']=='validado':
                accion.update(fecha_limite=p['fecha_limite'],fecha_texto=plazos.fecha_corta(date.fromisoformat(p['fecha_limite'])),
                    fecha_detalle=p['regla'],dias_restantes=p['dias_totales']-p['dias_usados'])
    elif accion and accion.get('fecha_limite'):
        accion['dias_restantes']=None  # una fecha importada no acredita cómputo por sí sola
    f["version"] = t.version
    return f


def resumen(db: Session, t: Tramite, hoy: date) -> dict:
    f = ficha(db, t, hoy)
    accion = f.get("siguiente_accion")
    respuesta = f.get("respuesta_informada")
    respuesta = respuesta if respuesta and not respuesta.get("verificada") else None
    detalle = (t.ficha_eps or {}).get("detalle_lista") or f["estado_texto"].lower()
    return {
        "id": f["id"], "eps": f["eps"], "procedimiento": f["procedimiento"], "titulo": f["titulo"],
        "estado": f["estado"], "estado_texto": ESTADO_CORTO.get(f["estado"], f["estado_texto"]),
        "detalle": "Sunass evalúa tu respuesta" if respuesta else detalle, "simulado": f["simulado"],
        "pendiente": {"titulo": accion["titulo"], "fecha_texto": accion["fecha_texto"],
                      "fecha_detalle": accion["fecha_detalle"], "dias_restantes": accion["dias_restantes"],
                      "listos": sum(r["preparado"] for r in accion["requisitos"]),
                      "total": len(accion["requisitos"])} if accion else None,
        "respuesta": {"documento": respuesta["documento"], "fecha_texto": respuesta["fecha_texto"]} if respuesta else None,
    }


def listar(db: Session, actor: Actor, hoy: date) -> list[dict]:
    return [resumen(db, t, hoy) for t in repo.listar_tramites(db, actor)]


def _cita_documento(doc_id: str, titulo: str, pagina: int | None = 1) -> dict:
    from . import documentos as servicio_documentos

    return {
        "documento_id": doc_id,
        "titulo": titulo,
        "pagina_pdf": pagina,
        "extracto": None,
        "enlace": servicio_documentos.enlace(doc_id, pagina, False),
    }


def agente_embebido(db: Session, actor: Actor, tramite_id: str, hoy: date) -> dict:
    """Tarjetas embebidas del Agente IA para EPS con citas verificadas (sin chat conversacional)."""
    from ..core.config import settings
    from . import propuestas as servicio_propuestas

    exigir(actor, "agente.consultar")
    t = repo.obtener_tramite(db, actor, tramite_id)
    f = ficha(db, t, hoy)
    docs_por_id = {d["id"]: d for d in f.get("documentos") or []}
    tarjetas: list[dict] = []

    # 1. Análisis IA de documentos compartidos (propuesta_agente filtrado estrictamente a visibilidad EPS)
    for item in servicio_propuestas.listar_para_eps(db, actor, tramite_id):
        if item["estado"] == "lista" and item["propuesta"]:
            tarjetas.append({
                "id": f"ia-{item['documento_id']}",
                "origen": "ia_documento",
                "estado": "lista",
                "titulo": f"Análisis del documento: {item['documento_titulo']}",
                "resumen": item["propuesta"],
                "accion_sugerida": "Contrasta este resumen con el documento oficial antes de presentar tu respuesta.",
                "documento_id": item["documento_id"],
                "fuentes": item["fuentes"],
                "advertencias": item["advertencias"],
            })
        elif item["estado"] in ("en_cola", "procesando"):
            tarjetas.append({
                "id": f"ia-{item['documento_id']}",
                "origen": "ia_documento",
                "estado": item["estado"],
                "titulo": f"Análisis pendiente: {item['documento_titulo']}",
                "resumen": (
                    "El agente está analizando este documento compartido para extraer los puntos clave y sus citas."
                    if item["estado"] == "procesando"
                    else "Este documento compartido está en cola de análisis automático del agente."
                ),
                "accion_sugerida": "Mientras se procesa, puedes leer el documento directamente desde la cita.",
                "documento_id": item["documento_id"],
                "fuentes": item["fuentes"],
                "advertencias": [],
            })

    # 2. Tarjeta operativa embebida del expediente (siempre disponible, sin depender del proveedor LLM)
    accion = f.get("siguiente_accion")
    respuesta = f.get("respuesta_informada")
    if accion:
        fuentes = []
        doc_fuente = docs_por_id.get(accion.get("fuente_documento_id"))
        if doc_fuente:
            fuentes.append(_cita_documento(doc_fuente["id"], doc_fuente["titulo"], doc_fuente.get("pagina")))
        elif f.get("documentos"):
            primero = f["documentos"][0]
            fuentes.append(_cita_documento(primero["id"], primero["titulo"], primero.get("pagina")))

        requisitos = accion.get("requisitos") or []
        dias = accion.get("dias_restantes")
        fecha_txt = accion.get("fecha_texto")
        if dias is not None:
            plazo_txt = (
                "Vence hoy" if dias == 0 else
                (f"Venció hace {abs(dias)} día hábil" if dias == -1 else f"Venció hace {abs(dias)} días hábiles") if dias < 0 else
                (f"Queda {dias} día hábil" if dias == 1 else f"Quedan {dias} días hábiles")
            )
            if fecha_txt:
                plazo_txt += f" ({fecha_txt})"
        elif fecha_txt and fecha_txt.strip().lower() != "por validar":
            plazo_txt = f"Fecha indicada: {fecha_txt} (por validar en el oficio)"
        else:
            plazo_txt = "Plazo por validar directamente en el oficio recibido"

        partes = [accion.get("titulo") or "Tienes una presentación pendiente ante Sunass."]
        if requisitos:
            partes.append(f"Se registran {len(requisitos)} punto(s) por sustentar.")
        elif accion.get("instrucciones"):
            partes.append(accion["instrucciones"])
        partes.append(f"{plazo_txt}. Canal oficial: {accion.get('canal') or 'Mesa de Partes'}.")

        advertencias = []
        if not fuentes:
            advertencias.append("Todavía no hay un documento compartido vinculado; revisa el oficio recibido por tu canal oficial.")
        if dias is None:
            advertencias.append("Verifica la fecha exacta de vencimiento en el cargo u oficio notificado.")

        tarjetas.append({
            "id": f"orientacion-{t.id}-accion",
            "origen": "orientacion_expediente",
            "estado": "lista",
            "titulo": "Qué debes preparar ahora",
            "resumen": " ".join(partes),
            "accion_sugerida": f"Prepara los sustentos solicitados y regístralos en «{accion.get('texto') or 'Preparar respuesta'}» tras presentarlos por {accion.get('canal') or 'Mesa de Partes'}.",
            "documento_id": fuentes[0]["documento_id"] if fuentes else None,
            "fuentes": fuentes,
            "advertencias": advertencias,
        })
    elif respuesta and not respuesta.get("verificada"):
        fuentes = [_cita_documento(d["id"], d["titulo"], d.get("pagina")) for d in (f.get("documentos") or [])[:2]]
        tarjetas.append({
            "id": f"orientacion-{t.id}-respuesta",
            "origen": "orientacion_expediente",
            "estado": "lista",
            "titulo": "Respuesta informada en verificación",
            "resumen": (
                f"Informaste la presentación de {respuesta.get('documento')} el {respuesta.get('fecha_texto')} "
                f"por {respuesta.get('canal')}. Sunass verificará el documento ingresado por Mesa de Partes."
            ),
            "accion_sugerida": "No necesitas enviar un nuevo aviso; revisa el seguimiento para confirmar la verificación.",
            "documento_id": fuentes[0]["documento_id"] if fuentes else None,
            "fuentes": fuentes,
            "advertencias": [],
        })
    else:
        fuentes = [_cita_documento(d["id"], d["titulo"], d.get("pagina")) for d in (f.get("documentos") or [])[:2]]
        es_final = t.estado in FINALES
        tarjetas.append({
            "id": f"orientacion-{t.id}-estado",
            "origen": "orientacion_expediente",
            "estado": "lista" if fuentes or es_final else "sin_evidencia",
            "titulo": "Resumen del cierre del trámite" if es_final else "Estado actual del trámite",
            "resumen": f"{f.get('estado_texto')}. {f.get('resumen')}",
            "accion_sugerida": (
                "Revisa los documentos finales compartidos para conocer el alcance de la decisión."
                if es_final else
                "Por ahora no tienes acciones pendientes; el agente mostrará nuevas sugerencias cuando Sunass comparta un documento o requerimiento."
            ),
            "documento_id": fuentes[0]["documento_id"] if fuentes else None,
            "fuentes": fuentes,
            "advertencias": [] if fuentes else ["Todavía no hay documentos compartidos por Sunass en este trámite."],
        })

    return {
        "tramite_id": t.id,
        "ia_activa": bool(settings.llm_enabled),
        "nota": "Sugerencias generadas con citas de tus documentos autorizados. No sustituyen la revisión del oficio ni el canal oficial de Mesa de Partes.",
        "tarjetas": tarjetas,
    }


def informar_respuesta(db: Session, actor: Actor, tramite_id: str, datos: dict, clave: str | None, hoy: date) -> dict:
    """La EPS informa que presentó su respuesta. Repetir el mismo envío (misma clave) devuelve el mismo resultado."""
    exigir(actor, "eps.respuesta_informar")
    t = repo.obtener_tramite(db, actor, tramite_id, bloquear=True)
    previa=db.scalars(select(Actuacion).where(Actuacion.tramite_id==t.id,Actuacion.clave_idempotencia==clave)).first() if clave else None
    if previa:
        if previa.peticion_hash!=huella_peticion(datos):
            raise Conflicto('La clave de idempotencia ya corresponde a otra petición.')
        return ficha(db, t, hoy)
    if datos.get('version')!=t.version:
        raise Conflicto('El trámite cambió. Actualiza antes de informar la respuesta.')
    if t.estado in FINALES:
        raise Conflicto('El trámite ya concluyó.')
    f = copy.deepcopy(t.ficha_eps) if t.ficha_eps else None
    if not f or not f.get("siguiente_accion"):
        raise Conflicto("Esta respuesta ya fue informada. Revisa el seguimiento del trámite.")
    presentado = datos["fecha_presentacion"]
    doc = repo.obtener_documento(db, actor, datos['documento']) if datos.get('documento') else None
    if doc and doc.tramite_id != t.id:
        raise DatosInvalidos("El documento pertenece a otro expediente.")
    referencia = datos.get('referencia_presentada') or (doc.referencia or doc.titulo if doc else None)
    if not referencia:
        raise DatosInvalidos('Indica el oficio que presentaste por Mesa de Partes.')
    if presentado > hoy:
        raise DatosInvalidos("La fecha de presentación no puede ser futura.")
    accion = f["siguiente_accion"]
    desde = date.fromisoformat(accion['fecha_requerimiento']) if accion.get('fecha_requerimiento') else t.fecha_inicio
    if desde and presentado < desde:
        raise DatosInvalidos('La presentación no puede ser anterior al requerimiento o al ingreso del expediente.')
    if doc and doc.id == accion.get('fuente_documento_id'):
        raise DatosInvalidos('El oficio que requiere información no es el documento de respuesta de la EPS.')
    fecha_texto = plazos.fecha_corta(presentado)
    pedido = next((i for i, p in enumerate(f["seguimiento"]) if p["estado"] == "actual"), None)
    anteriores = f["seguimiento"][:pedido] if pedido is not None else [p for p in f["seguimiento"] if p["estado"] == "hecho"]
    f.update({
        "estado": "en_evaluacion", "estado_texto": "Sunass evalúa tu respuesta",
        "resumen": "Sunass está evaluando tu respuesta. Por ahora no tienes ninguna tarea pendiente.",
        "siguiente_accion": None, "aviso": None,
        "respuesta_informada": {"documento": referencia, "fecha_presentacion": presentado.isoformat(),
                                "fecha_texto": fecha_texto, "canal": datos["canal"], "cargo": datos.get("cargo"),
                                "requerimiento_documento_id": accion.get('fuente_documento_id'),
                                "verificada": False},
        "seguimiento": anteriores + [
            {"titulo": f"✓ EPS subió respuesta · {referencia}", "fecha_texto": fecha_texto, "estado": "hecho"},
            {"titulo": "Sunass evalúa tu respuesta", "fecha_texto": "Por verificar", "estado": "actual"},
            {"titulo": "Decisión del Consejo Directivo", "fecha_texto": "Te avisaremos cuando se publique",
             "estado": "pendiente"}],
    })
    cargo_txt = datos.get("cargo") or "sin adjuntar"
    act = _nueva(t, actor, "informar_presentacion", f"✓ EPS subió respuesta · {referencia}",
                 {"detalle": f"Presentada por {datos['canal']} · cargo {cargo_txt}",
                  "fecha_acreditada": presentado, "documento_id": doc.id if doc else None},
                 destino="en_evaluacion", verificada=False, clave=clave)
    t.estado, t.ficha_eps = "en_evaluacion", f
    act.peticion_hash=huella_peticion(datos)
    alerta_id = f"resp-eps-{t.id}-v{t.version + 1}"
    db.add(Alerta(
        id=alerta_id,
        tramite_id=t.id,
        atendida=False,
        datos={
            "id": alerta_id,
            "tipo": "respuesta_eps",
            "titulo": f"✓ EPS subió respuesta · {t.id}",
            "detalle": (f"Ref. {referencia} presentada por {datos['canal']} (cargo: {cargo_txt}). "
                        "Ubica el PDF aprobado en Mesa de Partes, incorpóralo y verifica la respuesta."),
            "regla": None,
            "fuente": referencia,
            "destino": {"tipo": "expediente", "id": t.id, "pestana": "documentos"},
            "accion": "Revisar y verificar",
        },
    ))
    if t.presentacion:
        p = copy.deepcopy(t.presentacion)
        p["siguiente"] = {"titulo": "Verificar la respuesta de la EPS",
                          "detalle": f"La EPS informó el {referencia} ({fecha_texto}). Confirma que llegó por "
                                     "Mesa de Partes antes de incorporarlo.",
                          "responsable": t.responsable, "boton": "Ver alertas de plazo", "accion": "alertas",
                          "urgente": True}
        t.presentacion = p
    _guardar(db, t, act)
    return ficha(db, t, hoy)
