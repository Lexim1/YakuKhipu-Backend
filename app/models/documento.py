from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base


class Documento(Base):
    """Documento del expediente. visibilidad: interna · publica."""
    __tablename__ = "documento"
    __table_args__ = (UniqueConstraint("id", "tramite_id"),)

    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    tramite_id: Mapped[str] = mapped_column(ForeignKey("tramite.id"), index=True)
    titulo: Mapped[str] = mapped_column(Text)
    referencia: Mapped[str | None] = mapped_column(Text)
    visibilidad: Mapped[str] = mapped_column(Text, default="interna")
    estado_validacion: Mapped[str] = mapped_column(Text, default="por_validar")
    archivo: Mapped[str | None] = mapped_column(Text)
    paginas: Mapped[int | None] = mapped_column(Integer)
    simulado: Mapped[bool] = mapped_column(default=False)
    reemplazado_por: Mapped[str | None] = mapped_column(String(120), ForeignKey("documento.id"))
    motivo_anulacion: Mapped[str | None] = mapped_column(Text)
    anulado_por: Mapped[str | None] = mapped_column(String(80), ForeignKey("usuario.id"))
    anulado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Fragmento(Base):
    """Texto de una página. Conserva documento y página para citar."""
    __tablename__ = "fragmento"
    __table_args__ = (
        ForeignKeyConstraint(["documento_id", "tramite_id"], ["documento.id", "documento.tramite_id"]),
        UniqueConstraint("documento_id", "pagina_pdf"),
    )

    id: Mapped[str] = mapped_column(String(140), primary_key=True)
    documento_id: Mapped[str] = mapped_column(String(120))
    tramite_id: Mapped[str] = mapped_column(String(80))
    pagina_pdf: Mapped[int] = mapped_column(Integer, nullable=False)
    pagina_impresa: Mapped[str | None] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text)
    requiere_ocr: Mapped[bool] = mapped_column(Boolean, default=False)
    metadatos: Mapped[dict | None] = mapped_column(JSON)
