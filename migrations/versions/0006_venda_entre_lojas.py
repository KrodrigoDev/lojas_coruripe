"""Venda com peça de outra loja.

Cada item guarda de qual loja a peça saiu: o estoque e o valor são dela. Quem recebeu o dinheiro
fica devendo, e o acerto entre lojas junta tudo até alguém registrar o pagamento.
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE erp.venda_item ADD COLUMN loja_id bigint REFERENCES erp.loja;
        ALTER TABLE erp.venda_item DISABLE TRIGGER travar;          -- venda fechada não muda; aqui só se preenche a coluna nova
        UPDATE erp.venda_item i SET loja_id = v.loja_id FROM erp.venda v WHERE v.id = i.venda_id;
        ALTER TABLE erp.venda_item ENABLE TRIGGER travar;
        ALTER TABLE erp.venda_item ALTER COLUMN loja_id SET NOT NULL;
        CREATE INDEX ON erp.venda_item (loja_id);

        CREATE TABLE erp.acerto_pagamento (     -- uma loja pagou a diferença à outra
          id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          de_loja_id   bigint NOT NULL REFERENCES erp.loja,
          para_loja_id bigint NOT NULL REFERENCES erp.loja,
          valor        numeric(12,2) NOT NULL CHECK (valor >= 0),   -- zero quando as duas deviam o mesmo
          usuario_id   bigint NOT NULL REFERENCES erp.usuario,
          criado_em    timestamptz NOT NULL DEFAULT now(),
          CHECK (de_loja_id <> para_loja_id)
        );
        CREATE TABLE erp.acerto (               -- cada valor que uma loja deve à outra
          id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          tipo           text NOT NULL CHECK (tipo IN ('venda','devolucao','cancelamento')),
          deve_loja_id   bigint NOT NULL REFERENCES erp.loja,
          recebe_loja_id bigint NOT NULL REFERENCES erp.loja,
          valor          numeric(12,2) NOT NULL CHECK (valor > 0),
          venda_id       bigint NOT NULL REFERENCES erp.venda,
          descricao      text NOT NULL,
          criado_em      timestamptz NOT NULL DEFAULT now(),
          cancelado_em   timestamptz,           -- a venda foi cancelada antes de as lojas acertarem
          pagamento_id   bigint REFERENCES erp.acerto_pagamento,
          CHECK (deve_loja_id <> recebe_loja_id),
          CHECK (cancelado_em IS NULL OR pagamento_id IS NULL)
        );
        CREATE INDEX ON erp.acerto (venda_id);
        CREATE INDEX acerto_aberto ON erp.acerto (deve_loja_id, recebe_loja_id) WHERE pagamento_id IS NULL AND cancelado_em IS NULL;
    """)


def downgrade():
    raise RuntimeError("Restaure um backup para voltar.")
