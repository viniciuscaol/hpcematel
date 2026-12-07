"""Arquivos disponibilizados na Central de Downloads."""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.helpdesk_db import Base


class DownloadArquivo(Base):
    __tablename__ = "download_arquivo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    titulo: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    descricao: Mapped[str | None] = mapped_column(Text)
    categoria: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    plataforma: Mapped[str | None] = mapped_column(String(80))
    versao: Mapped[str | None] = mapped_column(String(40))
    nome_original: Mapped[str] = mapped_column(String(255), nullable=False)
    nome_armazenado: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    tipo_mime: Mapped[str] = mapped_column(String(120), nullable=False)
    tamanho_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    total_downloads: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    criado_por_codigo: Mapped[int] = mapped_column(Integer, nullable=False)
    criado_por_nome: Mapped[str] = mapped_column(String(255), nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
