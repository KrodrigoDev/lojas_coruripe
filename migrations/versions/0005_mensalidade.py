"""Mensalidade das lojas, administrador principal e exclusão de caixa.

O administrador principal é quem cobra as lojas. Vira principal o administrador ativo mais antigo.
Para trocar: python -m app.scripts.admin_principal pessoa@email.com
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE erp.usuario ADD COLUMN principal boolean NOT NULL DEFAULT false;
        UPDATE erp.usuario SET principal = true
         WHERE id = (SELECT min(id) FROM erp.usuario WHERE perfil = 'admin' AND ativo);
        ALTER TABLE erp.usuario ADD CONSTRAINT principal_e_admin CHECK (NOT principal OR (perfil = 'admin' AND ativo));
        CREATE UNIQUE INDEX um_principal ON erp.usuario (principal) WHERE principal;

        ALTER TABLE erp.loja ADD COLUMN bloqueada_em timestamptz, ADD COLUMN bloqueada_por bigint REFERENCES erp.usuario;

        CREATE TABLE erp.cobranca (             -- uma linha só: como o administrador principal recebe
          id        smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
          pix_chave text NOT NULL,
          pix_nome  text NOT NULL,
          contato   text
        );
        CREATE TABLE erp.mensalidade (
          id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          loja_id       bigint NOT NULL REFERENCES erp.loja,
          referencia    date NOT NULL CHECK (extract(day FROM referencia) = 1),   -- o mês cobrado
          valor         numeric(12,2) NOT NULL CHECK (valor > 0),
          vencimento    date NOT NULL,                                            -- último dia para pagar
          pago_em       date,
          pago_por      bigint REFERENCES erp.usuario,                            -- quem registrou o recebimento
          cancelada_em  timestamptz,
          criado_por    bigint NOT NULL REFERENCES erp.usuario,
          criado_em     timestamptz NOT NULL DEFAULT now(),
          CHECK (pago_em IS NULL OR cancelada_em IS NULL)
        );
        CREATE UNIQUE INDEX uma_mensalidade_por_mes ON erp.mensalidade (loja_id, referencia) WHERE cancelada_em IS NULL;

        -- Caixa apagado some das telas; a linha fica para a auditoria e para as vendas canceladas.
        ALTER TABLE erp.caixa ADD COLUMN apagado_em timestamptz;
        ALTER TABLE erp.caixa DROP CONSTRAINT caixa_loja_id_nome_key;
        CREATE UNIQUE INDEX caixa_nome ON erp.caixa (loja_id, nome) WHERE apagado_em IS NULL;
        ALTER TABLE erp.caixa_sessao ADD COLUMN apagado_em timestamptz, ADD COLUMN apagado_por bigint REFERENCES erp.usuario,
          ADD COLUMN motivo_apagado text;
        DROP INDEX erp.uma_sessao_aberta;
        CREATE UNIQUE INDEX uma_sessao_aberta ON erp.caixa_sessao (caixa_id) WHERE fechado_em IS NULL AND apagado_em IS NULL;
    """)


def downgrade():
    raise RuntimeError("Restaure um backup para voltar.")
