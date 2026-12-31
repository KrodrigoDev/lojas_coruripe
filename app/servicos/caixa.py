"""Caixa do dia: da abertura à contagem."""
from flask import g

from .. import db
from ..util import ErroNegocio


def abertos(loja_id):
    return db.todos("SELECT s.*, c.nome caixa, u.nome aberto_por_nome FROM caixa_sessao s"
                    " JOIN caixa c ON c.id = s.caixa_id JOIN usuario u ON u.id = s.aberto_por"
                    " WHERE c.loja_id = :l AND s.fechado_em IS NULL ORDER BY c.nome", l=loja_id)


def travar_aberta(sessao_id=None):
    """Sessão aberta desta loja. Trava para ninguém fechar o caixa no meio da venda."""
    linhas = db.todos("SELECT s.* FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id"
                      " WHERE c.loja_id = :l AND s.fechado_em IS NULL"
                      " AND (CAST(:s AS bigint) IS NULL OR s.id = :s) FOR SHARE OF s",
                      l=g.loja["id"], s=sessao_id)
    if not linhas:
        raise ErroNegocio("Abra o caixa antes de continuar.")
    if len(linhas) > 1:
        raise ErroNegocio("Há mais de um caixa aberto. Escolha qual usar.")
    return linhas[0]


def resumo(sessao_id):
    """O dinheiro que deveria estar na gaveta e de onde ele veio."""
    r = db.um("""
        SELECT s.valor_abertura abertura,
          (SELECT coalesce(sum(p.valor),0) FROM venda v JOIN venda_pagamento p ON p.venda_id = v.id
             JOIN forma_pagamento f ON f.id = p.forma_id
            WHERE v.caixa_sessao_id = s.id AND v.tipo = 'venda' AND v.situacao <> 'aberta' AND f.tipo = 'dinheiro') vendas,
          (SELECT coalesce(sum(r.valor + r.juros),0) FROM recebimento r JOIN forma_pagamento f ON f.id = r.forma_id
            WHERE r.caixa_sessao_id = s.id AND f.tipo = 'dinheiro') recebimentos,
          (SELECT coalesce(sum(valor),0) FROM caixa_movimento WHERE sessao_id = s.id AND tipo = 'suprimento') suprimentos,
          (SELECT coalesce(sum(valor),0) FROM caixa_movimento WHERE sessao_id = s.id AND tipo = 'sangria') sangrias,
          (SELECT coalesce(sum(valor),0) FROM caixa_movimento WHERE sessao_id = s.id AND tipo = 'despesa') despesas,
          (SELECT coalesce(sum(valor),0) FROM caixa_movimento WHERE sessao_id = s.id AND tipo = 'estorno') estornos
        FROM caixa_sessao s WHERE s.id = :s""", s=sessao_id)
    r["esperado"] = (r["abertura"] + r["vendas"] + r["recebimentos"] + r["suprimentos"]
                     - r["sangrias"] - r["despesas"] - r["estornos"])
    return r


def abrir(caixa_id, valor):
    with db.tx():
        if not db.valor("SELECT 1 FROM caixa WHERE id = :c AND loja_id = :l", c=caixa_id, l=g.loja["id"]):
            raise ErroNegocio("Escolha um caixa desta loja.")
        return db.valor("INSERT INTO caixa_sessao (caixa_id, aberto_por, valor_abertura) VALUES (:c,:u,:v) RETURNING id",
                        c=caixa_id, u=g.usuario["id"], v=valor)


def lancar(sessao_id, tipo, valor, motivo):
    """Dentro de uma transação já aberta."""
    if tipo != "suprimento":
        # Trava a sessão para duas retiradas ao mesmo tempo não passarem do que há na gaveta.
        db.executar("SELECT 1 FROM caixa_sessao WHERE id = :s FOR UPDATE", s=sessao_id)
        if valor > resumo(sessao_id)["esperado"]:
            raise ErroNegocio("Não há esse valor em dinheiro no caixa.")
    db.executar("INSERT INTO caixa_movimento (sessao_id, tipo, valor, motivo, usuario_id) VALUES (:s,:t,:v,:m,:u)",
                s=sessao_id, t=tipo, v=valor, m=motivo, u=g.usuario["id"])


def fechar(sessao_id, contado):
    with db.tx():
        s = db.um("SELECT s.* FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id"
                  " WHERE s.id = :s AND c.loja_id = :l FOR UPDATE OF s", s=sessao_id, l=g.loja["id"])
        if not s or s["fechado_em"]:
            raise ErroNegocio("Este caixa já foi fechado.")
        return db.valor("UPDATE caixa_sessao SET fechado_em = now(), fechado_por = :u, valor_esperado = :e,"
                        " valor_contado = :c WHERE id = :s RETURNING diferenca",
                        u=g.usuario["id"], e=resumo(sessao_id)["esperado"], c=contado, s=sessao_id)
