"""Saldo do vale-troca e crediário do cliente."""
from decimal import Decimal

from flask import g

from .. import db
from ..util import ErroNegocio
from . import caixa


def vale(cliente_id):
    return db.valor("SELECT coalesce(sum(valor),0) FROM credito_cliente_movimento WHERE cliente_id = :c", c=cliente_id)


def lancar_vale(cliente_id, valor, venda_id=None, devolucao_id=None):
    db.executar("INSERT INTO credito_cliente_movimento (cliente_id, valor, venda_id, devolucao_id, usuario_id)"
                " VALUES (:c,:v,:venda,:dev,:u)", c=cliente_id, v=valor, venda=venda_id, dev=devolucao_id, u=g.usuario["id"])


PARCELAS = """
  SELECT c.*, v.numero venda_numero, v.loja_id, cl.nome cliente,
         c.valor - c.abatido - coalesce((SELECT sum(r.valor) FROM recebimento r WHERE r.conta_receber_id = c.id),0) falta
  FROM conta_receber c JOIN venda v ON v.id = c.venda_id JOIN cliente cl ON cl.id = c.cliente_id
  WHERE NOT c.cancelada"""


def parcelas_abertas(cliente_id=None, venda_id=None, loja_id=None):
    return db.todos(f"SELECT * FROM ({PARCELAS}) x WHERE falta > 0"
                    " AND (CAST(:c AS bigint) IS NULL OR cliente_id = :c)"
                    " AND (CAST(:v AS bigint) IS NULL OR venda_id = :v)"
                    " AND (CAST(:l AS bigint) IS NULL OR loja_id = :l) ORDER BY vencimento, id",
                    c=cliente_id, v=venda_id, l=loja_id)


def divida(cliente_id):
    return sum((p["falta"] for p in parcelas_abertas(cliente_id)), Decimal(0))


def receber(parcela_id, valor, juros, forma_id, chave, sessao_id=None):
    with db.tx():
        if db.valor("SELECT 1 FROM recebimento WHERE chave_unica = :k", k=chave):
            return False
        if not db.valor("SELECT id FROM conta_receber WHERE id = :p AND NOT cancelada FOR UPDATE", p=parcela_id):
            raise ErroNegocio("Parcela não encontrada.")
        falta = db.valor(f"SELECT falta FROM ({PARCELAS}) x WHERE id = :p", p=parcela_id)
        if valor > falta:
            raise ErroNegocio("O valor é maior do que falta pagar nesta parcela.")
        if not db.valor("SELECT 1 FROM forma_pagamento WHERE id = :f AND ativa"
                        " AND tipo NOT IN ('crediario','credito_loja')", f=forma_id):
            raise ErroNegocio("Escolha a forma de pagamento.")
        s = caixa.travar_aberta(sessao_id)
        db.executar("INSERT INTO recebimento (conta_receber_id, forma_id, caixa_sessao_id, valor, juros, usuario_id, chave_unica)"
                    " VALUES (:p,:f,:s,:v,:j,:u,:k)", p=parcela_id, f=forma_id, s=s["id"], v=valor, j=juros,
                    u=g.usuario["id"], k=chave)
    return True
