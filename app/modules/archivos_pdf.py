"""Acceso privado y cola documental persistente."""
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from functools import lru_cache
from time import monotonic
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from ..core.config import settings
from ..core.errores import DatosInvalidos, ServicioNoDisponible

LIMITE = 20 * 1024 * 1024
LOG = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def cliente():
    if not all((settings.pdf_endpoint.startswith("https://"), settings.pdf_bucket,
                settings.pdf_access_key, settings.pdf_secret_key)):
        raise ServicioNoDisponible("Configura el bucket privado de documentos.")
    return boto3.client("s3", endpoint_url=settings.pdf_endpoint, region_name=settings.pdf_region,
                        aws_access_key_id=settings.pdf_access_key, aws_secret_access_key=settings.pdf_secret_key,
                        config=Config(connect_timeout=5, read_timeout=30,
                                      s3={"addressing_style": settings.pdf_addressing_style}))


def inspeccionar(archivo):
    archivo.seek(0)
    if not archivo.read(8).startswith(b"%PDF-"):
        raise DatosInvalidos("El archivo debe ser un PDF válido.")
    archivo.seek(0, 2)
    tamano = archivo.tell()
    if tamano <= 0:
        raise DatosInvalidos("El archivo PDF está vacío.")
    if tamano > LIMITE:
        raise HTTPException(413, "El PDF supera el límite de 20 MiB.")
    archivo.seek(0)
    huella = hashlib.file_digest(archivo, "sha256").hexdigest()
    archivo.seek(0)
    return {"sha256": huella, "bytes": tamano}


def almacenar(archivo):
    info = inspeccionar(archivo)
    clave = f"originales/{uuid4().hex}.pdf"
    try:
        cliente().put_object(Bucket=settings.pdf_bucket, Key=clave, Body=archivo,
                             ContentLength=info["bytes"], ContentType="application/pdf")
    except (BotoCoreError, ClientError):
        raise ServicioNoDisponible("No se pudo almacenar el PDF.") from None
    return {"clave": clave, "sha256": info["sha256"], "bytes": info["bytes"]}


def eliminar_objeto(clave):
    """Limpia un objeto recién subido si falla el registro SQL o se descarta una carrera idempotente."""
    if not clave:
        return False
    try:
        cliente().delete_object(Bucket=settings.pdf_bucket, Key=clave)
        return True
    except (BotoCoreError, ClientError, ServicioNoDisponible, AttributeError) as exc:
        LOG.warning("No se pudo limpiar el PDF huérfano %s: %s", clave, type(exc).__name__)
        return False


def huella_recepcion(db, id_recepcion):
    return db.execute(text("SELECT sha256 FROM procesamiento_pdf WHERE recepcion_id=:id"),
                      {"id": id_recepcion}).scalar()


def duplicados_sha256(db, sha256, eps_id, *, excluir_id=None):
    filtro_excluir = " AND d.id <> :excluir" if excluir_id else ""
    params = {"sha256": sha256, "eps_id": eps_id}
    if excluir_id:
        params["excluir"] = excluir_id
    filas = db.execute(text(f"""SELECT d.id, d.datos->>'titulo' AS titulo, d.datos->>'referencia' AS referencia,
        d.datos->>'fecha_documento' AS fecha_documento, d.incorporado_a
        FROM procesamiento_pdf p JOIN documento_recibido d ON d.id = p.recepcion_id
        WHERE p.sha256 = :sha256 AND d.datos->>'eps_id' = :eps_id AND d.estado = 'pendiente'{filtro_excluir}
        ORDER BY p.creado DESC LIMIT 5"""), params).mappings().all()
    return [dict(f) for f in filas]


def duplicado_en_tramite(db, tramite_id, sha256):
    fila = db.execute(text("""SELECT d.id, d.titulo, d.referencia
        FROM documento d JOIN procesamiento_pdf p ON p.recepcion_id = d.id
        WHERE d.tramite_id = :tramite_id AND p.sha256 = :sha256
          AND d.estado_validacion NOT IN ('anulado', 'reemplazado')
        LIMIT 1"""), {"tramite_id": tramite_id, "sha256": sha256}).mappings().first()
    return dict(fila) if fila else None


def estado(db, id_recepcion, *, incluir_texto=False):
    consulta = ("""SELECT estado, error, paginas FROM procesamiento_pdf WHERE recepcion_id=:id"""
                if incluir_texto else
                """SELECT estado, error, jsonb_array_length(paginas) AS paginas
                   FROM procesamiento_pdf WHERE recepcion_id=:id""")
    fila = db.execute(text(consulta), {"id": id_recepcion}).mappings().one_or_none()
    return dict(fila) if fila else None


def original(db, id_documento):
    return db.execute(text("""SELECT clave FROM procesamiento_pdf
        WHERE recepcion_id=:id AND estado='listo'"""), {"id": id_documento}).scalar()


def descargar(clave):
    try:
        objeto = cliente().get_object(Bucket=settings.pdf_bucket, Key=clave)
    except (BotoCoreError, ClientError):
        raise ServicioNoDisponible("El PDF no está disponible en el almacenamiento.") from None
    cuerpo = objeto["Body"]

    def bloques():
        try:
            yield from cuerpo.iter_chunks(chunk_size=128 * 1024)
        finally:
            cuerpo.close()

    return StreamingResponse(bloques(), media_type="application/pdf",
                             headers={"Content-Disposition": 'attachment; filename="documento.pdf"',
                                      "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


def verificar_disponibilidad() -> dict:
    """Comprueba conectividad efectiva al bucket privado (head_bucket), sin exponer secretos."""
    configurado = all((settings.pdf_endpoint.startswith("https://"), settings.pdf_bucket,
                       settings.pdf_access_key, settings.pdf_secret_key))
    if not configurado:
        return {"configurado": False, "disponible": False, "latencia_ms": None,
                "detalle": "Bucket privado de PDF no configurado."}
    inicio = monotonic()
    try:
        cliente().head_bucket(Bucket=settings.pdf_bucket)
        ms = int((monotonic() - inicio) * 1000)
        return {"configurado": True, "disponible": True, "latencia_ms": ms,
                "detalle": "Bucket privado accesible."}
    except (BotoCoreError, ClientError, ServicioNoDisponible, OSError):
        ms = int((monotonic() - inicio) * 1000)
        return {"configurado": True, "disponible": False, "latencia_ms": ms,
                "detalle": "Bucket privado no accesible o credenciales rechazadas."}


def conciliar_huerfanos(
    db,
    *,
    edad_minima_minutos: int = 30,
    eliminar: bool = False,
    limite: int = 500,
) -> dict:
    """Detecta (y opcionalmente elimina) objetos PDF bajo originales/ sin registro en procesamiento_pdf."""
    if edad_minima_minutos < 0:
        raise DatosInvalidos("La edad mínima debe ser mayor o igual a 0 minutos.")
    if not 1 <= limite <= 5000:
        raise DatosInvalidos("El límite de objetos a revisar debe estar entre 1 y 5000.")

    corte = datetime.now(timezone.utc) - timedelta(minutes=edad_minima_minutos)
    s3 = cliente()
    candidatos = []
    revisados = 0
    recientes_omitidos = 0
    token = None

    while revisados < limite:
        params = {
            "Bucket": settings.pdf_bucket,
            "Prefix": "originales/",
            "MaxKeys": min(1000, limite - revisados),
        }
        if token:
            params["ContinuationToken"] = token
        try:
            resp = s3.list_objects_v2(**params)
        except (BotoCoreError, ClientError):
            raise ServicioNoDisponible("No se pudo listar el almacenamiento privado de PDF.") from None

        for obj in resp.get("Contents") or []:
            clave = obj.get("Key")
            if not clave or not clave.startswith("originales/"):
                continue
            revisados += 1
            mod = obj.get("LastModified")
            if isinstance(mod, datetime):
                mod_utc = mod.astimezone(timezone.utc) if mod.tzinfo else mod.replace(tzinfo=timezone.utc)
                if mod_utc > corte:
                    recientes_omitidos += 1
                    continue
                mod_iso = mod_utc.isoformat()
            else:
                mod_iso = None
            candidatos.append({
                "clave": clave,
                "bytes": int(obj.get("Size") or 0),
                "modificado": mod_iso,
            })
            if revisados >= limite:
                break

        if not resp.get("IsTruncated") or not resp.get("NextContinuationToken"):
            break
        token = resp["NextContinuationToken"]

    registradas: set[str] = set()
    if candidatos:
        claves = [c["clave"] for c in candidatos]
        filas = db.execute(
            text("SELECT clave FROM procesamiento_pdf WHERE clave = ANY(:claves)"),
            {"claves": claves},
        ).scalars().all()
        registradas = set(filas)

    huerfanos = [c for c in candidatos if c["clave"] not in registradas]
    eliminados = 0
    errores_eliminacion = 0
    if eliminar:
        for item in huerfanos:
            if eliminar_objeto(item["clave"]):
                eliminados += 1
            else:
                errores_eliminacion += 1

    return {
        "modo": "limpieza" if eliminar else "simulacion",
        "edad_minima_minutos": edad_minima_minutos,
        "revisados": revisados,
        "recientes_omitidos": recientes_omitidos,
        "huerfanos_total": len(huerfanos),
        "eliminados": eliminados,
        "errores_eliminacion": errores_eliminacion,
        "huerfanos": huerfanos[:100],
    }
