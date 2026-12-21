from __future__ import annotations

from sqlalchemy import BigInteger, JSON, Computed, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base


class Publicacion(Base):
    """Proyección pública de un trámite: solo los campos habilitados para la ciudadanía."""
    __tablename__ = "publicacion"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    tramite_id: Mapped[str] = mapped_column(ForeignKey("tramite.id"), unique=True)
    resumen: Mapped[dict] = mapped_column(JSON)                         # DecisionResumen
    ficha: Mapped[dict | None] = mapped_column(JSON)                    # DecisionPublica (sin el resumen)
    publicada: Mapped[bool] = mapped_column(default=False, server_default='false')


class DocumentoRecibido(Base):
    """Documento que llegó por Mesa de Partes y todavía no se incorpora a un expediente."""
    __tablename__ = "documento_recibido"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    datos: Mapped[dict] = mapped_column(JSON)
    eps_id: Mapped[str | None] = mapped_column(Text, Computed("datos->>'eps_id'", persisted=True), ForeignKey("eps.id"))
    incorporado_a: Mapped[str | None] = mapped_column(ForeignKey("tramite.id"))


class Alerta(Base):
    __tablename__ = "alerta"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    tramite_id: Mapped[str | None] = mapped_column(ForeignKey("tramite.id"))
    datos: Mapped[dict] = mapped_column(JSON)
    atendida: Mapped[bool] = mapped_column(default=False)


class CifraSector(Base):
    __tablename__ = "cifra_sector"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    datos: Mapped[dict] = mapped_column(JSON)
