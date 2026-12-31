"""Entrada de mercadoria: receber dá entrada no estoque e refaz o custo médio."""
from decimal import Decimal

from flask import g

from .. import db
from ..util import ErroNegocio
from . import estoque


def itens_da(compra_id):
    from .catalogo import JUNTA, ROTULO
    return db.todos(f"SELECT ci.*, x.rotulo, x.sku FROM compra_item ci JOIN (SELECT va.id, va.sku, {ROTULO} rotulo FROM {JUNTA}) x"
                    " ON x.id = ci.variacao_id WHERE ci.compra_id = :c ORDER BY x.rotulo", c=compra_id)


def carregar(compra_id, travar=False):
    c = db.um("SELECT c.*, f.nome fornecedor, u.nome usuario FROM compra c JOIN fornecedor f ON f.id = c.fornecedor_id"
              " JOIN usuario u ON u.id = c.usuario_id WHERE c.id = :c AND c.loja_id = :l" + (" FOR UPDATE OF c" if travar else ""),
              c=compra_id, l=g.loja["id"])
    if c:
        c["itens"] = itens_da(compra_id)
        c["mercadoria"] = sum((i["quantidade"] * i["custo_unitario"] for i in c["itens"]), Decimal(0))
        c["total"] = c["mercadoria"] + c["frete"] - c["desconto"]
    return c


def criar(fornecedor_id, nota, frete, desconto, itens):
    """Dentro de uma transação já aberta. itens: (variacao_id, quantidade, custo)."""
    if desconto > sum((q * c for _, q, c in itens), Decimal(0)):
        raise ErroNegocio("O desconto é maior que o valor da mercadoria.")
    cid = db.valor("INSERT INTO compra (loja_id, fornecedor_id, nota, frete, desconto, usuario_id) VALUES (:l,:f,:n,:fr,:d,:u) RETURNING id",
                   l=g.loja["id"], f=fornecedor_id, n=nota, fr=frete, d=desconto, u=g.usuario["id"])
    for v, q, c in itens:
        db.executar("INSERT INTO compra_item (compra_id, variacao_id, quantidade, custo_unitario) VALUES (:c,:v,:q,:x)", c=cid, v=v, q=q, x=c)
    return cid


def receber(compra_id, vencimento=None):
    """Dentro de uma transação já aberta. Frete e desconto entram no custo, na proporção do valor."""
    c = carregar(compra_id, travar=True)
    if not c or c["situacao"] != "rascunho":
        raise ErroNegocio("Esta compra já foi encerrada.")
    fator = c["total"] / c["mercadoria"] if c["mercadoria"] else Decimal(1)
    for i in sorted(c["itens"], key=lambda x: x["variacao_id"]):
        estoque.lancar(g.loja["id"], i["variacao_id"], "compra", i["quantidade"],
                       custo_unitario=(i["custo_unitario"] * fator).quantize(Decimal("0.0001")), compra_item_id=i["id"])
    db.executar("UPDATE compra SET situacao = 'recebida', recebida_em = now() WHERE id = :c", c=compra_id)
    if vencimento and c["total"] > 0:
        db.executar("INSERT INTO conta_pagar (loja_id, despesa_categoria_id, fornecedor_id, compra_id, descricao, vencimento, valor, usuario_id)"
                    " VALUES (:l,(SELECT id FROM despesa_categoria WHERE nome = 'Fornecedor'),:f,:c,:d,:v,round(:x,2),:u)",
                    l=g.loja["id"], f=c["fornecedor_id"], c=compra_id, d=f"Compra de {c['fornecedor']}"[:200], v=vencimento, x=c["total"], u=g.usuario["id"])
