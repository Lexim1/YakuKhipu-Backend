"""Pruebas unitarias de conciliación de PDFs huérfanos y disponibilidad del bucket (YK-A03 / YK-A07)."""
from datetime import datetime, timedelta, timezone

from botocore.exceptions import ClientError

from app.modules import archivos_pdf


class _FakeS3:
    def __init__(self, paginas, *, falla_head=False, falla_delete=None):
        self._paginas = paginas
        self._falla_head = falla_head
        self._falla_delete = set(falla_delete or ())
        self.eliminados = []
        self.llamadas_list = []

    def head_bucket(self, Bucket):
        if self._falla_head:
            raise ClientError({"Error": {"Code": "403", "Message": "Forbidden"}}, "HeadBucket")
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def list_objects_v2(self, **kwargs):
        self.llamadas_list.append(kwargs)
        token = kwargs.get("ContinuationToken")
        indice = int(token) if token is not None else 0
        return self._paginas[indice]

    def delete_object(self, Bucket, Key):
        if Key in self._falla_delete:
            raise ClientError({"Error": {"Code": "500", "Message": "Boom"}}, "DeleteObject")
        self.eliminados.append(Key)


class _FakeDB:
    def __init__(self, registradas):
        self._registradas = set(registradas)

    def execute(self, _sql, params):
        encontradas = [c for c in params["claves"] if c in self._registradas]

        class _Res:
            def scalars(self):
                return self

            def all(self):
                return encontradas

        return _Res()


def test_conciliar_huerfanos_simulacion_y_limpieza(monkeypatch):
    ahora = datetime.now(timezone.utc)
    viejo = ahora - timedelta(hours=2)
    reciente = ahora - timedelta(minutes=5)

    paginas = [
        {
            "Contents": [
                {"Key": "originales/registrado.pdf", "Size": 100, "LastModified": viejo},
                {"Key": "originales/huerfano-1.pdf", "Size": 200, "LastModified": viejo},
                {"Key": "originales/en-curso.pdf", "Size": 300, "LastModified": reciente},
            ],
            "IsTruncated": True,
            "NextContinuationToken": "1",
        },
        {
            "Contents": [
                {"Key": "originales/huerfano-2.pdf", "Size": 400, "LastModified": viejo},
            ],
            "IsTruncated": False,
        },
    ]
    s3 = _FakeS3(paginas, falla_delete={"originales/huerfano-2.pdf"})
    monkeypatch.setattr(archivos_pdf, "cliente", lambda: s3)
    monkeypatch.setattr(archivos_pdf.settings, "pdf_bucket", "bucket-qa")
    db = _FakeDB({"originales/registrado.pdf"})

    # Modo simulación: detecta 2 huérfanos, omite el reciente y no borra nada
    sim = archivos_pdf.conciliar_huerfanos(db, edad_minima_minutos=30, eliminar=False, limite=100)
    assert sim["modo"] == "simulacion"
    assert sim["revisados"] == 4
    assert sim["recientes_omitidos"] == 1
    assert sim["huerfanos_total"] == 2
    assert sim["eliminados"] == 0
    assert {h["clave"] for h in sim["huerfanos"]} == {"originales/huerfano-1.pdf", "originales/huerfano-2.pdf"}
    assert s3.eliminados == []

    # Modo limpieza: elimina el primero y reporta error en el segundo sin abortar
    limp = archivos_pdf.conciliar_huerfanos(db, edad_minima_minutos=30, eliminar=True, limite=100)
    assert limp["modo"] == "limpieza"
    assert limp["eliminados"] == 1
    assert limp["errores_eliminacion"] == 1
    assert s3.eliminados == ["originales/huerfano-1.pdf"]


def test_verificar_disponibilidad_bucket(monkeypatch):
    monkeypatch.setattr(archivos_pdf.settings, "pdf_endpoint", "")
    monkeypatch.setattr(archivos_pdf.settings, "pdf_bucket", "")
    assert archivos_pdf.verificar_disponibilidad()["configurado"] is False

    monkeypatch.setattr(archivos_pdf.settings, "pdf_endpoint", "https://r2.example")
    monkeypatch.setattr(archivos_pdf.settings, "pdf_bucket", "bucket-qa")
    monkeypatch.setattr(archivos_pdf.settings, "pdf_access_key", "k")
    monkeypatch.setattr(archivos_pdf.settings, "pdf_secret_key", "s")

    monkeypatch.setattr(archivos_pdf, "cliente", lambda: _FakeS3([], falla_head=False))
    ok = archivos_pdf.verificar_disponibilidad()
    assert ok["configurado"] is True and ok["disponible"] is True and ok["latencia_ms"] is not None

    monkeypatch.setattr(archivos_pdf, "cliente", lambda: _FakeS3([], falla_head=True))
    caido = archivos_pdf.verificar_disponibilidad()
    assert caido["configurado"] is True and caido["disponible"] is False
