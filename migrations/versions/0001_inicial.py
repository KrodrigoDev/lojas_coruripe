"""Estrutura inicial"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    sql = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    # Cursor direto do driver: o arquivo tem vários comandos e sinais de %.
    with op.get_bind().connection.cursor() as cur:
        cur.execute(sql)


def downgrade():
    raise RuntimeError("A estrutura inicial não é desfeita: restaure um backup.")
