"""Relatórios: tudo é calculado das vendas, sem tabela própria.

Receita e lucro já descontam as devoluções do período. O dia é o da loja.
"""
from decimal import Decimal

from .. import db
from .catalogo import JUNTA, PRECO, ROTULO

FEITA = "v.tipo = 'venda' AND v.situacao = 'concluida' AND v.loja_id = ANY(:lojas)"
# O valor da peça é da loja dona dela, mesmo que outra tenha vendido.
PECA = "v.tipo = 'venda' AND v.situacao = 'concluida' AND i.loja_id = ANY(:lojas)"
DIA = "(v.concluida_em AT TIME ZONE :fuso)::date"
VENDAS = f"FROM venda v WHERE {FEITA} AND {DIA} BETWEEN :de AND :ate"
# Parte de cada item no total pago, já com o desconto final.
LIQUIDO = "i.total * CASE WHEN v.subtotal > 0 THEN (v.subtotal - v.desconto) / v.subtotal ELSE 0 END"
DEVOLVIDO = "coalesce((SELECT sum(d.quantidade) FROM devolucao_item d WHERE d.venda_item_id = i.id),0)"
DEVOLUCOES = ("FROM devolucao_item di JOIN devolucao d ON d.id = di.devolucao_id JOIN venda_item i ON i.id = di.venda_item_id"
              " WHERE i.loja_id = ANY(:lojas) AND (d.criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate")
# As peças da loja e, para quem vendeu, a taxa de entrega.
VALORES = (f"FROM (SELECT v.id, {DIA} dia, {LIQUIDO} valor FROM venda v JOIN venda_item i ON i.venda_id = v.id WHERE {PECA} AND {DIA} BETWEEN :de AND :ate"
           f" UNION ALL SELECT v.id, {DIA}, v.taxa_entrega FROM venda v WHERE {FEITA} AND v.taxa_entrega > 0 AND {DIA} BETWEEN :de AND :ate) x")


def resumo(**p):
    r = db.um(f"SELECT count(DISTINCT id) vendas, round(coalesce(sum(valor),0),2) faturamento {VALORES}", **p)
    r["lucro_vendas"] = db.valor(f"SELECT coalesce(sum({LIQUIDO} - i.quantidade * i.custo_unitario),0) FROM venda v"
                                 f" JOIN venda_item i ON i.venda_id = v.id WHERE {PECA} AND {DIA} BETWEEN :de AND :ate", **p)
    r.update(db.um(f"SELECT round(coalesce(sum({LIQUIDO}) FILTER (WHERE NOT v.loja_id = ANY(:lojas)),0),2) vendido_fora,"
                   f" round(coalesce(sum({LIQUIDO}) FILTER (WHERE NOT i.loja_id = ANY(:lojas)),0),2) de_outras"
                   " FROM venda v JOIN venda_item i ON i.venda_id = v.id WHERE v.tipo = 'venda' AND v.situacao = 'concluida'"
                   f" AND (v.loja_id = ANY(:lojas) OR i.loja_id = ANY(:lojas)) AND {DIA} BETWEEN :de AND :ate", **p))
    d = db.um("SELECT coalesce(sum(di.valor),0) valor, coalesce(sum(di.valor - CASE WHEN di.volta_estoque THEN"
              f" di.quantidade * i.custo_unitario ELSE 0 END),0) lucro {DEVOLUCOES}", **p)
    r["devolucoes"] = d["valor"]
    r["liquido"] = r["faturamento"] - d["valor"]
    r["lucro"] = r["lucro_vendas"] - d["lucro"]
    r["ticket"] = r["faturamento"] / r["vendas"] if r["vendas"] else Decimal(0)
    return r


def por_dia(**p):
    return db.todos(f"SELECT dia, count(DISTINCT id) vendas, round(sum(valor),2) total {VALORES} GROUP BY 1 ORDER BY 1", **p)


def meios(**p):
    return db.todos("SELECT f.nome, count(*) vezes, sum(p.valor) total, sum(p.taxa_valor) taxas FROM venda v"
                    " JOIN venda_pagamento p ON p.venda_id = v.id JOIN forma_pagamento f ON f.id = p.forma_id"
                    f" WHERE {FEITA} AND {DIA} BETWEEN :de AND :ate GROUP BY f.nome ORDER BY total DESC", **p)


def horas(**p):
    return db.todos(f"SELECT extract(hour FROM v.concluida_em AT TIME ZONE :fuso)::int hora, count(*) vendas, sum(v.total) total"
                    f" {VENDAS} GROUP BY 1 ORDER BY 1", **p)


def produtos(**p):
    """Peças vendidas no período, já sem as que foram devolvidas. O custo é o do dia da venda; lucro = total - custo."""
    return db.todos(f"""SELECT p.codigo, p.nome, sum(q.q) pecas, round(sum(q.valor),2) total, round(sum(q.q * q.custo),2) custo,
          round(sum(q.valor),2) - round(sum(q.q * q.custo),2) lucro, bool_or(q.q > 0 AND q.custo = 0) sem_custo
        FROM (SELECT i.variacao_id, i.quantidade - {DEVOLVIDO} q, i.custo_unitario custo,
                     {LIQUIDO} * (i.quantidade - {DEVOLVIDO}) / i.quantidade valor
              FROM venda v JOIN venda_item i ON i.venda_id = v.id WHERE {PECA} AND {DIA} BETWEEN :de AND :ate) q
        JOIN produto_variacao va ON va.id = q.variacao_id JOIN produto p ON p.id = va.produto_id
        GROUP BY p.id HAVING sum(q.q) > 0 ORDER BY total DESC, p.nome LIMIT 500""", **p)


def comissao(**p):
    return db.todos(f"""SELECT u.nome, count(DISTINCT v.id) vendas,
          round(sum({LIQUIDO} * (i.quantidade - {DEVOLVIDO}) / i.quantidade),2) total,
          round(sum({LIQUIDO} * (i.quantidade - {DEVOLVIDO}) / i.quantidade * i.comissao_pct / 100),2) comissao
        FROM venda v JOIN venda_item i ON i.venda_id = v.id JOIN usuario u ON u.id = v.vendedor_id
        WHERE {FEITA} AND {DIA} BETWEEN :de AND :ate GROUP BY u.id ORDER BY total DESC""", **p)


def clientes(**p):
    return db.todos(f"SELECT coalesce(c.nome,'Cliente avulso') nome, count(*) vendas, sum(v.total) total FROM venda v"
                    f" LEFT JOIN cliente c ON c.id = v.cliente_id WHERE {FEITA} AND {DIA} BETWEEN :de AND :ate"
                    " GROUP BY v.cliente_id, c.nome ORDER BY total DESC LIMIT 100", **p)


def receitas_despesas(**p):
    """O que entrou de fato (o crediário entra quando a parcela é paga) e o que saiu."""
    entradas = db.todos(f"""SELECT nome, sum(valor) total FROM (
          SELECT f.nome, p.valor FROM venda v JOIN venda_pagamento p ON p.venda_id = v.id JOIN forma_pagamento f ON f.id = p.forma_id
           WHERE {FEITA} AND {DIA} BETWEEN :de AND :ate AND f.tipo NOT IN ('crediario','credito_loja')
          UNION ALL SELECT 'Parcelas do crediário', r.valor + r.juros FROM recebimento r JOIN caixa_sessao s ON s.id = r.caixa_sessao_id
           JOIN caixa c ON c.id = s.caixa_id WHERE c.loja_id = ANY(:lojas) AND (r.criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate
          UNION ALL SELECT 'Acerto recebido de outra loja', valor FROM acerto_pagamento WHERE valor > 0 AND para_loja_id = ANY(:lojas)
           AND NOT de_loja_id = ANY(:lojas) AND (criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate) x
        GROUP BY nome ORDER BY total DESC""", **p)
    saidas = db.todos("""SELECT nome, sum(valor) total FROM (
          SELECT coalesce(dc.nome,'Sem categoria') nome, cp.valor_pago valor FROM conta_pagar cp
           LEFT JOIN despesa_categoria dc ON dc.id = cp.despesa_categoria_id
           WHERE cp.loja_id = ANY(:lojas) AND cp.pago_em BETWEEN :de AND :ate
          UNION ALL SELECT 'Despesas pagas no caixa', m.valor FROM caixa_movimento m JOIN caixa_sessao s ON s.id = m.sessao_id
           JOIN caixa c ON c.id = s.caixa_id WHERE m.tipo = 'despesa' AND s.apagado_em IS NULL AND m.motivo NOT LIKE 'Conta: %' AND c.loja_id = ANY(:lojas)
           AND (m.criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate
          UNION ALL SELECT 'Reembolsos a clientes', di.valor FROM devolucao_item di JOIN devolucao d ON d.id = di.devolucao_id
           WHERE d.destino = 'reembolso' AND d.loja_id = ANY(:lojas) AND (d.criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate
          UNION ALL SELECT 'Acerto pago a outra loja', valor FROM acerto_pagamento WHERE valor > 0 AND de_loja_id = ANY(:lojas)
           AND NOT para_loja_id = ANY(:lojas) AND (criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate) x
        GROUP BY nome ORDER BY total DESC""", **p)
    return entradas, saidas


# --- estoque: a foto de agora, sem período -----------------------------------
FAIXAS = [(0, "Até 30 dias"), (31, "31 a 60 dias"), (61, "61 a 90 dias"), (91, "91 a 180 dias"), (181, "Mais de 180 dias")]
PARADO = 90      # a partir de quantos dias o dinheiro conta como parado


def _pecas_em_estoque(lojas, fuso, hoje):
    """Cada cor e tamanho com saldo, em cada loja, e desde quando está parado.

    Parado desde = o que for mais recente entre a última venda e o dia em que a peça chegou com o
    estoque zerado. Assim, quem acabou e foi reposto ontem não aparece como parado há meses.
    Venda cancelada ou toda devolvida não conta como venda.
    """
    return db.todos(f"""
        SELECT s.loja_id, va.id variacao_id, p.id produto_id, p.codigo, p.nome produto, {ROTULO} rotulo, va.sku,
          coalesce(pai.nome, c.nome, 'Sem categoria') categoria, s.quantidade, va.custo_medio, {PRECO} preco,
          p.preco_promocional IS NOT NULL AND :hoje BETWEEN coalesce(p.promo_inicio, :hoje) AND coalesce(p.promo_fim, :hoje) promocao,
          (mv.ultima_venda AT TIME ZONE :fuso)::date ultima_venda, (mv.chegou AT TIME ZONE :fuso)::date chegou,
          greatest(0, :hoje - (greatest(mv.ultima_venda, mv.chegou) AT TIME ZONE :fuso)::date) dias
        FROM estoque_saldo s JOIN {JUNTA.strip()} ON va.id = s.variacao_id
          LEFT JOIN categoria c ON c.id = p.categoria_id LEFT JOIN categoria pai ON pai.id = c.pai_id
          LEFT JOIN (SELECT m.loja_id, m.variacao_id,
                max(m.criado_em) FILTER (WHERE m.tipo = 'venda' AND v.situacao = 'concluida' AND i.quantidade > {DEVOLVIDO}) ultima_venda,
                coalesce(max(m.criado_em) FILTER (WHERE m.saldo_apos = m.quantidade AND m.tipo IN ('inicial','compra','ajuste','transferencia_entrada')),
                         min(m.criado_em)) chegou
              FROM estoque_movimento m LEFT JOIN venda_item i ON i.id = m.venda_item_id LEFT JOIN venda v ON v.id = i.venda_id
              WHERE m.loja_id = ANY(:lojas) GROUP BY m.loja_id, m.variacao_id) mv ON mv.loja_id = s.loja_id AND mv.variacao_id = s.variacao_id
        WHERE s.loja_id = ANY(:lojas) AND s.quantidade > 0""", lojas=lojas, fuso=fuso, hoje=hoje)


def _maior(a, b):
    return max((x for x in (a, b) if x), default=None)


def estoque(lojas, fuso, hoje, por_peca=False, parado=0):
    pecas = _pecas_em_estoque(lojas, fuso, hoje)
    faixas = [{"nome": n, "de": de, "pecas": 0, "total": Decimal(0)} for de, n in FAIXAS]
    categorias, grupos = {}, {}
    for x in pecas:
        x["dias"] = x["dias"] or 0
        custo, venda = x["quantidade"] * x["custo_medio"], x["quantidade"] * x["preco"]
        f = next(f for f in reversed(faixas) if x["dias"] >= f["de"])
        f["pecas"] += x["quantidade"]
        f["total"] += custo
        c = categorias.setdefault(x["categoria"], {"nome": x["categoria"], "pecas": 0, "total": Decimal(0)})
        c["pecas"] += x["quantidade"]
        c["total"] += custo
        g = grupos.setdefault(x["variacao_id"] if por_peca else x["produto_id"], {
            **x, "nome": x["rotulo"] if por_peca else x["produto"], "codigo": x["sku"] if por_peca else x["codigo"],
            "pecas": 0, "custo": Decimal(0), "venda": Decimal(0), "ultima_venda": None})
        g["pecas"] += x["quantidade"]
        g["custo"] += custo
        g["venda"] += venda
        g["dias"] = min(g["dias"], x["dias"])                 # se uma cor vendeu ontem, o produto não está parado
        g["preco"] = min(g["preco"], x["preco"])
        g["ultima_venda"] = _maior(g["ultima_venda"], x["ultima_venda"])
        g["chegou"] = _maior(g["chegou"], x["chegou"])
    return {
        "e": {"pecas": sum(x["quantidade"] for x in pecas), "custo": sum((f["total"] for f in faixas), Decimal(0)),
              "venda": sum((g["venda"] for g in grupos.values()), Decimal(0)),
              "parado": sum((f["total"] for f in faixas if f["de"] > PARADO), Decimal(0)),
              "sem_custo": len({x["produto_id"] for x in pecas if not x["custo_medio"]})},
        "faixas": faixas, "categorias": sorted(categorias.values(), key=lambda c: -c["total"]),
        "linhas": sorted((g for g in grupos.values() if g["dias"] >= parado), key=lambda g: (-g["dias"], -g["custo"], g["nome"])),
    }
