"""Estoque: tudo passa por um lançamento; o gatilho do banco atualiza o saldo."""
from decimal import Decimal

from flask import g

from .. import db
from ..util import ErroNegocio, hoje, simples


def lancar(loja_id, variacao_id, tipo, quantidade, **extra):
    campos = {"custo_unitario": None, "venda_item_id": None, "devolucao_item_id": None,
              "compra_item_id": None, "transferencia_item_id": None, "motivo": None, **extra}
    db.executar(
        "INSERT INTO estoque_movimento (loja_id, variacao_id, tipo, quantidade, custo_unitario, venda_item_id,"
        " devolucao_item_id, compra_item_id, transferencia_item_id, motivo, usuario_id)"
        " VALUES (:l,:v,:t,:q,:custo_unitario,:venda_item_id,:devolucao_item_id,:compra_item_id,"
        " :transferencia_item_id,:motivo,:u)", l=loja_id, v=variacao_id, t=tipo, q=quantidade,
        u=g.usuario["id"], **campos)


def travar(loja_id, variacoes):
    """Trava os saldos sempre na mesma ordem, para dois tablets não se bloquearem."""
    db.executar("SELECT 1 FROM estoque_saldo WHERE loja_id = :l AND variacao_id = ANY(:v)"
                " ORDER BY variacao_id FOR UPDATE", l=loja_id, v=sorted(set(variacoes)))


def travar_pares(pares):
    """O mesmo para peças de mais de uma loja: [(loja_id, variacao_id)]."""
    pares = sorted(set(pares))
    db.executar("SELECT 1 FROM estoque_saldo WHERE (loja_id, variacao_id) IN (SELECT * FROM unnest(CAST(:l AS bigint[]), CAST(:v AS bigint[])))"
                " ORDER BY loja_id, variacao_id FOR UPDATE", l=[p[0] for p in pares], v=[p[1] for p in pares])


def reservar(loja_id, variacao_id, quantidade):
    """Quantidade negativa solta a reserva."""
    r = db.executar("UPDATE estoque_saldo SET reservado = reservado + :q WHERE loja_id = :l AND variacao_id = :v"
                    " AND (:q < 0 OR quantidade - reservado >= :q)", q=quantidade, l=loja_id, v=variacao_id)
    if not r.rowcount:
        raise ErroNegocio("Não há peças disponíveis para separar neste pedido.")


def ajustar(loja_id, variacao_id, novo, motivo, perda=False):
    with db.tx():
        travar(loja_id, [variacao_id])
        atual = db.valor("SELECT quantidade FROM estoque_saldo WHERE loja_id = :l AND variacao_id = :v",
                         l=loja_id, v=variacao_id) or 0
        if novo == atual:
            raise ErroNegocio("O estoque já está com essa quantidade.")
        if perda and novo > atual:
            raise ErroNegocio("Perda só diminui o estoque.")
        lancar(loja_id, variacao_id, "perda" if perda else "ajuste", novo - atual, motivo=motivo)
    return atual


def _itens_transferencia(tid):
    return db.todos("SELECT * FROM transferencia_item WHERE transferencia_id = :t ORDER BY variacao_id", t=tid)


def transferir(origem, destino, itens):
    with db.tx():
        travar(origem, [i["variacao_id"] for i in itens])
        tid = db.valor("INSERT INTO transferencia (loja_origem_id, loja_destino_id, enviada_por)"
                       " VALUES (:o,:d,:u) RETURNING id", o=origem, d=destino, u=g.usuario["id"])
        for i in sorted(itens, key=lambda x: x["variacao_id"]):
            iid = db.valor("INSERT INTO transferencia_item (transferencia_id, variacao_id, quantidade)"
                           " VALUES (:t,:v,:q) RETURNING id", t=tid, v=i["variacao_id"], q=i["quantidade"])
            lancar(origem, i["variacao_id"], "transferencia_saida", -i["quantidade"], transferencia_item_id=iid)
    return tid


def encerrar_transferencia(tid, receber):
    """Receber dá entrada no destino; cancelar devolve para a origem."""
    with db.tx():
        t = db.um("SELECT * FROM transferencia WHERE id = :t FOR UPDATE", t=tid)
        minha = t and t["loja_destino_id" if receber else "loja_origem_id"] == g.loja["id"]
        if not minha:
            raise ErroNegocio("Esta transferência é de outra loja.")
        if t["situacao"] != "enviada":
            raise ErroNegocio("Esta transferência já foi encerrada.")
        for i in _itens_transferencia(tid):
            lancar(g.loja["id"], i["variacao_id"], "transferencia_entrada", i["quantidade"],
                   transferencia_item_id=i["id"], motivo=None if receber else "Transferência cancelada")
        db.executar("UPDATE transferencia SET situacao = :s, recebida_por = :u, recebida_em = now() WHERE id = :t",
                    s="recebida" if receber else "cancelada", u=g.usuario["id"], t=tid)


# --- painel do estoque -------------------------------------------------------
def situacao_da(x):
    if x["disponivel"] <= 0 and x["reservado"]:
        return "separada"                            # está na loja, mas toda guardada para pedidos
    if x["disponivel"] <= 0:
        # Sem nenhum lançamento, a peça nunca entrou nesta loja: é só um espaço da grade, não uma falta.
        return "acabou" if x["teve"] else "nunca"
    return "acabando" if x["minimo"] is not None and x["disponivel"] <= x["minimo"] else "ok"


def _somar(pecas):
    return {"atual": sum(x["quantidade"] for x in pecas), "separado": sum(x["reservado"] for x in pecas),
            "disponivel": sum(x["disponivel"] for x in pecas),
            "custo": sum((x["quantidade"] * x["custo_medio"] for x in pecas), Decimal(0)),
            "venda": sum((x["quantidade"] * x["preco"] for x in pecas), Decimal(0))}


def _agrupar(pecas, chave):
    grupos = {}
    for x in pecas:
        grupos.setdefault(x[chave], []).append(x)
    return grupos


def painel(loja_id, q="", categoria=None, sub=None, situacao=""):
    """Tudo o que a loja tem à venda, somado por categoria e por produto.

    Peça que saiu de linha só entra enquanto houver saldo, para o total bater com o que está na loja.
    """
    from .catalogo import JUNTA, PRECO, ROTULO
    pecas = db.todos(f"""
        SELECT va.id, va.produto_id, va.sku, va.ean, va.custo_medio, va.ativo AND p.ativo ativo, p.nome produto, p.codigo, m.nome marca, {ROTULO} rotulo,
          {PRECO} preco, co.nome cor, co.hex, ta.id tamanho_id, ta.nome tamanho, ta.ordem,
          coalesce(pai.id, c.id, 0) categoria_id, coalesce(pai.nome, c.nome, 'Sem categoria') categoria,
          CASE WHEN c.pai_id IS NULL THEN 0 ELSE c.id END sub_id, CASE WHEN c.pai_id IS NULL THEN 'Sem subcategoria' ELSE c.nome END sub,
          coalesce(s.quantidade,0) quantidade, coalesce(s.reservado,0) reservado, coalesce(s.disponivel,0) disponivel, s.minimo,
          EXISTS (SELECT 1 FROM estoque_movimento mv WHERE mv.variacao_id = va.id AND mv.loja_id = :l) teve
        FROM {JUNTA} LEFT JOIN marca m ON m.id = p.marca_id LEFT JOIN categoria c ON c.id = p.categoria_id LEFT JOIN categoria pai ON pai.id = c.pai_id
          LEFT JOIN estoque_saldo s ON s.variacao_id = va.id AND s.loja_id = :l
        WHERE (va.ativo AND p.ativo) OR s.quantidade > 0""", l=loja_id, hoje=hoje())
    palavras = simples(q).split()
    if palavras:
        pecas = [x for x in pecas if all(w in simples(f"{x['rotulo']} {x['marca'] or ''} {x['categoria']} {x['sub']} {x['sku']} {x['ean'] or ''}") for w in palavras)]
    for x in pecas:
        x["situacao"] = situacao_da(x)

    def resumir(chave, nome, lista):
        return sorted(({"id": i, "nome": xs[0][nome], **_somar(xs)} for i, xs in _agrupar(lista, chave).items()),
                      key=lambda c: (c["id"] == 0, -c["custo"], simples(c["nome"])))

    categorias = resumir("categoria_id", "categoria", pecas)
    subs = []
    if categoria is not None:
        pecas = [x for x in pecas if x["categoria_id"] == categoria]
        subs = resumir("sub_id", "sub", pecas)
        if sub is not None:
            pecas = [x for x in pecas if x["sub_id"] == sub]
    contagem = {s: sum(x["situacao"] == s for x in pecas) for s in ("acabou", "acabando", "nunca")}
    contagem["pedido"] = sum(x["reservado"] > 0 for x in pecas)
    total = _somar(pecas)
    pedidos = _agrupar(pedidos_abertos(loja_id, [x["id"] for x in pecas if x["reservado"]]), "produto_id")
    mostrar = {x["produto_id"] for x in pecas if not situacao or x["situacao"] == situacao or (situacao == "tem" and x["quantidade"] > 0)
               or (situacao == "pedido" and x["reservado"] > 0)}

    produtos = []
    for pid, xs in _agrupar(pecas, "produto_id").items():
        if pid in mostrar:
            produtos.append({**{k: xs[0][k] for k in ("produto", "codigo", "marca", "categoria", "categoria_id", "sub")}, "id": pid, **_somar(xs),
                             "ativo": any(x["ativo"] for x in xs), "tiveram": sum(x["teve"] for x in xs), "nunca": sum(x["situacao"] == "nunca" for x in xs), "grade": _grade(xs), "pedidos": pedidos.get(pid, []),
                             "acabou": sum(x["situacao"] == "acabou" for x in xs), "acabando": sum(x["situacao"] == "acabando" for x in xs)})
    ordem = {c["id"]: n for n, c in enumerate(categorias)}
    produtos.sort(key=lambda p: (ordem[p["categoria_id"]], simples(p["produto"]), p["id"]))
    return {"total": total, "categorias": categorias, "subs": subs, "contagem": contagem, "produtos": produtos, "pecas": pecas}


def pedidos_abertos(loja_id, variacoes):
    """Para quem cada peça está separada, do pedido mais antigo para o mais novo."""
    from .catalogo import JUNTA
    return db.todos(f"""
        SELECT v.id, v.numero, v.criado_em, v.loja_id, l.nome loja, coalesce(c.nome,'Cliente avulso') cliente, u.nome vendedor, i.variacao_id, va.produto_id, i.quantidade,
          coalesce(nullif(concat_ws(' ', co.nome, nullif(ta.nome,'Único')),''), 'Única') peca
        FROM venda v JOIN venda_item i ON i.venda_id = v.id JOIN loja l ON l.id = v.loja_id JOIN usuario u ON u.id = v.vendedor_id LEFT JOIN cliente c ON c.id = v.cliente_id
          JOIN {JUNTA.strip()} ON va.id = i.variacao_id
        WHERE i.loja_id = :l AND v.tipo = 'pedido' AND v.situacao = 'aberta' AND i.variacao_id = ANY(:v) ORDER BY v.criado_em, i.id""", l=loja_id, v=list(variacoes))


def _grade(xs):
    """Linhas de cor por colunas de tamanho. Combinação que não existe fica vazia."""
    colunas = {x["tamanho_id"]: (x["ordem"] or 0, x["tamanho"] or "Peças") for x in xs}
    ids = sorted(colunas, key=lambda i: (colunas[i], i or 0))
    cores = _agrupar(sorted(xs, key=lambda x: simples(x["cor"])), "cor")
    return {"tamanhos": [colunas[i][1] for i in ids],
            "cores": [{"nome": cor or "", "hex": ys[0]["hex"], "celulas": [next((y for y in ys if y["tamanho_id"] == i), None) for i in ids]} for cor, ys in cores.items()]}
