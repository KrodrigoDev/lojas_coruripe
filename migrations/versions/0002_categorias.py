"""Categorias e subcategorias padrão.

Só acrescenta o que falta: o que a loja já cadastrou fica como está.
"""
from alembic import op
from sqlalchemy import text

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

PADRAO = {
    "Partes de cima": ["Blusa", "Body", "Camisa", "Camisa polo", "Camiseta", "Cropped", "Regata", "Top"],
    "Partes de baixo": ["Bermuda", "Calça", "Calça jeans", "Legging", "Saia", "Short"],
    "Vestidos e conjuntos": ["Conjunto", "Macacão", "Macaquinho", "Vestido"],
    "Casacos": ["Blazer", "Cardigã", "Colete", "Jaqueta", "Moletom", "Suéter"],
    "Moda íntima e pijamas": ["Calcinha", "Camisola", "Cueca", "Meia", "Pijama", "Sutiã"],
    "Moda praia": ["Biquíni", "Maiô", "Saída de praia", "Sunga"],
    "Moda fitness": ["Bermuda fitness", "Camiseta fitness", "Conjunto fitness", "Legging fitness", "Top fitness"],
    "Infantil e bebê": ["Blusa infantil", "Body de bebê", "Calça infantil", "Conjunto infantil", "Macacão de bebê", "Short infantil", "Vestido infantil"],
    "Calçados": ["Bota", "Chinelo", "Sandália", "Sapatilha", "Sapato", "Tênis"],
    "Acessórios": ["Bijuteria", "Bolsa", "Boné", "Carteira", "Cinto", "Lenço", "Mochila", "Óculos"],
}


def upgrade():
    con = op.get_bind()
    achar = text("SELECT id FROM erp.categoria WHERE pai_id IS NOT DISTINCT FROM CAST(:p AS bigint)"
                 " AND erp.sem_acento(nome) = erp.sem_acento(:n) LIMIT 1")
    criar = text("INSERT INTO erp.categoria (pai_id, nome) VALUES (:p, :n) RETURNING id")

    def garantir(nome, pai=None):
        p = {"n": nome, "p": pai}
        return con.execute(achar, p).scalar() or con.execute(criar, p).scalar()

    for categoria, subs in PADRAO.items():
        pai = garantir(categoria)
        for sub in subs:
            garantir(sub, pai)


def downgrade():
    pass   # as categorias podem estar em uso; apague pela tela o que não quiser
