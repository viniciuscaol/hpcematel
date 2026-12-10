"""Persistir o estado das operadoras para alertas de queda e retorno.

Revision ID: c1d2e3f4a5b6
Revises: a7c4e8f2190b
"""
from alembic import op
import sqlalchemy as sa

revision = "c1d2e3f4a5b6"
down_revision = "a7c4e8f2190b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "monitoramento_link_estado",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("wan", sa.String(40), nullable=False, unique=True),
        sa.Column("estado", sa.String(10), nullable=False),
        sa.Column("estado_pendente", sa.String(10), nullable=True),
        sa.Column("amostras_pendentes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("indisponivel_desde", sa.DateTime(timezone=True), nullable=True),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_monitoramento_link_estado_wan",
        "monitoramento_link_estado",
        ["wan"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_monitoramento_link_estado_wan", table_name="monitoramento_link_estado")
    op.drop_table("monitoramento_link_estado")
