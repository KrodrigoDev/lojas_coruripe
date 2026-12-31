"""Numeração de calçados: a grade Numérica só tinha números pares."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("INSERT INTO erp.tamanho (grade, nome, ordem) SELECT 'Calçados', n::text, n FROM generate_series(33, 46) n ON CONFLICT DO NOTHING")


def downgrade():
    pass   # os tamanhos podem estar em uso
