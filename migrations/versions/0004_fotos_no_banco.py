"""Fotos dos produtos dentro do banco, em dois tamanhos.

As que estavam na pasta são trazidas. Se o arquivo não estiver neste computador, o registro fica
como estava e o produto aparece sem foto.
"""
import os
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE erp.produto_foto ALTER COLUMN arquivo DROP NOT NULL")
    op.execute("""CREATE TABLE erp.produto_foto_conteudo (
        foto_id   bigint PRIMARY KEY REFERENCES erp.produto_foto ON DELETE CASCADE,
        grande    bytea NOT NULL CHECK (octet_length(grande) <= 2000000),
        miniatura bytea NOT NULL CHECK (octet_length(miniatura) <= 500000))""")
    # A imagem já vem comprimida: o banco não perde tempo tentando comprimir de novo.
    op.execute("ALTER TABLE erp.produto_foto_conteudo ALTER COLUMN grande SET STORAGE EXTERNAL, ALTER COLUMN miniatura SET STORAGE EXTERNAL")
    con = op.get_bind()
    antigas = con.execute(text("SELECT DISTINCT ON (produto_id, cor_id) id, arquivo FROM erp.produto_foto WHERE arquivo IS NOT NULL ORDER BY produto_id, cor_id, ordem, id")).all()
    if not antigas:
        return
    from app.servicos.fotos import preparar
    pasta = Path(os.getenv("PASTA_FOTOS", "").strip() or Path(__file__).resolve().parents[2] / "data" / "fotos")
    for foto_id, arquivo in antigas:
        caminho = pasta / Path(arquivo).name
        if not caminho.is_file():
            print(f"Foto {arquivo} não encontrada em {pasta}: o produto fica sem foto.")
            continue
        grande, miniatura = preparar(caminho.read_bytes())
        con.execute(text("INSERT INTO erp.produto_foto_conteudo VALUES (:f, :g, :m)"), {"f": foto_id, "g": grande, "m": miniatura})
        con.execute(text("UPDATE erp.produto_foto SET arquivo = NULL WHERE id = :f"), {"f": foto_id})


def downgrade():
    raise RuntimeError("As fotos estão no banco: restaure um backup para voltar.")
