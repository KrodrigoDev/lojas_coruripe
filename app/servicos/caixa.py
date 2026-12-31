"""Caixa do dia: da abertura à contagem."""
from flask import g

from .. import db
from ..util import ErroNegocio


def abertos(loja_id):
    return db.todos("SELECT s.*, c.nome caixa, u.nome aberto_por_nome FROM caixa_sessao s"
                    " JOIN caixa c ON c.id = s.caixa_id JOIN usuario u ON u.id = s.aberto_por"
                    " WHERE c.loja_id = :l AND s.fechado_em IS NULL AND s.apagado_em IS NULL ORDER BY c.nome", l=loja_id)


def travar_aberta(sessao_id=None):
    """Sessão aberta desta loja. Trava para ninguém fechar o caixa no meio da venda."""
    linhas = db.todos("SELECT s.* FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id"
                      " WHERE c.loja_id = :l AND s.fechado_em IS NULL AND s.apagado_em IS NULL"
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
        if not db.valor("SELECT 1 FROM caixa WHERE id = :c AND loja_id = :l AND apagado_em IS NULL FOR SHARE", c=caixa_id, l=g.loja["id"]):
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
        if not s or s["fechado_em"] or s["apagado_em"]:
            raise ErroNegocio("Este caixa já foi fechado ou apagado.")
        return db.valor("UPDATE caixa_sessao SET fechado_em = now(), fechado_por = :u, valor_esperado = :e,"
                        " valor_contado = :c WHERE id = :s RETURNING diferenca",
                        u=g.usuario["id"], e=resumo(sessao_id)["esperado"], c=contado, s=sessao_id)


def vendas_de(sessao_id):
    """Quantas vendas valendo há nesta abertura: a tela avisa antes de apagar."""
    return db.valor("SELECT count(*) FROM venda WHERE caixa_sessao_id = :s AND situacao = 'concluida'", s=sessao_id)


def _apagar_sessao(sessao_id, motivo):
    """Cancela as vendas, devolve as peças e tira a abertura das telas. Devolve quantas vendas cancelou."""
    from . import vendas            # vendas usa caixa; aqui é o caminho de volta
    if db.valor("SELECT 1 FROM recebimento WHERE caixa_sessao_id = :s", s=sessao_id):
        raise ErroNegocio("Este caixa recebeu parcelas de clientes e não pode ser apagado.")
    if db.valor("SELECT 1 FROM caixa_movimento WHERE sessao_id = :s AND tipo = 'despesa' AND motivo LIKE 'Conta: %'", s=sessao_id):
        raise ErroNegocio("Este caixa pagou uma conta e não pode ser apagado.")
    if db.valor("SELECT 1 FROM caixa_movimento m WHERE m.sessao_id = :s AND m.tipo = 'estorno' AND NOT EXISTS (SELECT 1 FROM venda v"
                " WHERE v.caixa_sessao_id = :s AND v.tipo = 'venda' AND m.motivo = 'Cancelamento da venda ' || v.numero)", s=sessao_id):
        raise ErroNegocio("Este caixa devolveu dinheiro de venda feita em outro caixa e não pode ser apagado.")
    linhas = db.todos("SELECT * FROM venda WHERE caixa_sessao_id = :s AND situacao = 'concluida' ORDER BY id FOR UPDATE", s=sessao_id)
    for v in linhas:
        vendas.desfazer(v, f"Caixa apagado: {motivo}"[:200], estornar=False)
    db.executar("UPDATE caixa_sessao SET apagado_em = now(), apagado_por = :u, motivo_apagado = :m WHERE id = :s",
                u=g.usuario["id"], m=motivo, s=sessao_id)
    return len(linhas)


def apagar_sessao(sessao_id, motivo):
    with db.tx():
        if not db.um("SELECT s.id FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id WHERE s.id = :s AND c.loja_id = :l"
                     " AND s.apagado_em IS NULL FOR UPDATE OF s", s=sessao_id, l=g.loja["id"]):
            raise ErroNegocio("Este caixa já foi apagado.")
        return _apagar_sessao(sessao_id, motivo)


def apagar(caixa_id, motivo):
    """Apaga o caixa e tudo o que foi feito nele. Devolve (caixa, aberturas, vendas canceladas)."""
    with db.tx():
        c = db.um("SELECT * FROM caixa WHERE id = :c AND apagado_em IS NULL FOR UPDATE", c=caixa_id)
        if not c:
            raise ErroNegocio("Este caixa já foi apagado.")
        db.executar("SELECT 1 FROM loja WHERE id = :l FOR UPDATE", l=c["loja_id"])
        if db.valor("SELECT count(*) FROM caixa WHERE loja_id = :l AND apagado_em IS NULL", l=c["loja_id"]) < 2:
            raise ErroNegocio("A loja precisa de pelo menos um caixa. Crie outro antes de apagar este.")
        sessoes = db.todos("SELECT id FROM caixa_sessao WHERE caixa_id = :c AND apagado_em IS NULL ORDER BY id FOR UPDATE", c=caixa_id)
        n = sum(_apagar_sessao(s["id"], motivo) for s in sessoes)
        db.executar("UPDATE caixa SET apagado_em = now() WHERE id = :c", c=caixa_id)
    return c, len(sessoes), n
