"""Modelos de histórico, estado e auditoria do monitoramento."""
from datetime import datetime
from sqlalchemy import DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column
from app.database.helpdesk_db import Base


class MonitoramentoAmostra(Base):
    __tablename__ = "monitoramento_amostra"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    coletado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    cpu_percentual: Mapped[float] = mapped_column(Float, nullable=False)
    memoria_percentual: Mapped[float] = mapped_column(Float, nullable=False)
    detalhes_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class MonitoramentoAcao(Base):
    __tablename__ = "monitoramento_acao"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_codigo: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    usuario_login: Mapped[str] = mapped_column(String(100), nullable=False)
    usuario_nome: Mapped[str] = mapped_column(String(255), nullable=False)
    acionado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    resultado: Mapped[str] = mapped_column(String(30), nullable=False)
    detalhe: Mapped[str | None] = mapped_column(Text)


class MonitoramentoEstado(Base):
    """Estado singleton; a senha é cifrada com chave externa ao banco."""
    __tablename__ = "monitoramento_estado"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    senha_atual_cifrada: Mapped[str] = mapped_column(Text, nullable=False)
    faixa_cpu: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MonitoramentoLinkEstado(Base):
    """Último estado confirmado de cada WAN, persistido entre reinicializações."""
    __tablename__ = "monitoramento_link_estado"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wan: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    estado: Mapped[str] = mapped_column(String(10), nullable=False)
    estado_pendente: Mapped[str | None] = mapped_column(String(10))
    estado_pendente_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indisponivel_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
