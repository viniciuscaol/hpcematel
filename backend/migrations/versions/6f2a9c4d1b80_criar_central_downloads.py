"""criar central de downloads

Revision ID: 6f2a9c4d1b80
Revises: e9f3c2a7b611
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa


revision = "6f2a9c4d1b80"
down_revision = ("e9f3c2a7b611", "d4a8c1f6b209")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "download_arquivo",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("titulo", sa.String(length=150), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("categoria", sa.String(length=80), nullable=False),
        sa.Column("plataforma", sa.String(length=80), nullable=True),
        sa.Column("versao", sa.String(length=40), nullable=True),
        sa.Column("nome_original", sa.String(length=255), nullable=False),
        sa.Column("nome_armazenado", sa.String(length=255), nullable=False, unique=True),
        sa.Column("tipo_mime", sa.String(length=120), nullable=False),
        sa.Column("tamanho_bytes", sa.BigInteger(), nullable=False),
        sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("total_downloads", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("criado_por_codigo", sa.Integer(), nullable=False),
        sa.Column("criado_por_nome", sa.String(length=255), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_download_arquivo_titulo", "download_arquivo", ["titulo"])
    op.create_index("ix_download_arquivo_categoria", "download_arquivo", ["categoria"])


def downgrade() -> None:
    op.drop_index("ix_download_arquivo_categoria", table_name="download_arquivo")
    op.drop_index("ix_download_arquivo_titulo", table_name="download_arquivo")
    op.drop_table("download_arquivo")
