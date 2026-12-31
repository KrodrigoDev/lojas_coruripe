"""Acerto entre lojas: cada loja fica com o valor da sua peça, não importa quem vendeu."""
from decimal import Decimal

from flask import g

from .. import db
from ..util import ErroNegocio, centavos

ZERO = Decimal("0.00")
ABERTO = "pagamento_id IS NULL AND cancelado_em IS NULL"


def dividir(linhas, total):
    """linhas: [(loja_id, valor antes do desconto final)]. Reparte `total` na proporção; a última leva o centavo que sobrar."""
    base = sum((x[1] for x in linhas), ZERO)
    partes, resta = {}, total
    for n, (loja, valor) in enumerate(linhas):
        parte = resta if n == len(linhas) - 1 else centavos(valor * total / base) if base else ZERO
        partes[loja] = partes.get(loja, ZERO) + parte
        resta -= parte
    return partes


def _lancar(tipo, deve, recebe, valor, venda_id, descricao):
    if valor > 0 and deve != recebe:
        db.executar("INSERT INTO acerto (tipo, deve_loja_id, recebe_loja_id, valor, venda_id, descricao) VALUES (:t,:d,:r,:x,:v,:txt)",
                    t=tipo, d=deve, r=recebe, x=valor, v=venda_id, txt=descricao[:500])


def _nomes(itens, loja):
    return ", ".join(f"{q}x {nome}" for q, nome, dona in itens if dona == loja)


def da_venda(venda_id, loja_id, itens, liquido):
    """itens: [(quantidade, descrição, loja dona, total do item)]. Quem vendeu recebeu tudo e deve a parte das outras."""
    for dona, valor in dividir([(i[2], i[3]) for i in itens], liquido).items():
        _lancar("venda", loja_id, dona, valor, venda_id, _nomes([i[:3] for i in itens], dona))


def da_devolucao(v, loja_id, linhas, abatido):
    """linhas: [(quantidade, descrição, loja dona, valor devolvido)].

    A loja dona perde a venda. Ela deve a parte abatida das parcelas a quem vendeu, e o resto a quem devolveu ao cliente.
    """
    total = sum((x[3] for x in linhas), ZERO)
    por_loja = {}
    for x in linhas:
        por_loja[x[2]] = por_loja.get(x[2], ZERO) + x[3]
    parcelas = dividir(list(por_loja.items()), abatido) if total else {}
    for dona, valor in por_loja.items():
        nomes = _nomes([x[:3] for x in linhas], dona)
        _lancar("devolucao", dona, v["loja_id"], parcelas[dona], v["id"], nomes)
        _lancar("devolucao", dona, loja_id, valor - parcelas[dona], v["id"], nomes)


def desfazer(venda_id):
    """Venda cancelada: o que está em aberto cai; o que as lojas já pagaram volta como dívida ao contrário."""
    for a in db.todos("SELECT * FROM acerto WHERE venda_id = :v AND cancelado_em IS NULL ORDER BY id FOR UPDATE", v=venda_id):
        if a["pagamento_id"]:
            _lancar("cancelamento", a["recebe_loja_id"], a["deve_loja_id"], a["valor"], venda_id, a["descricao"])
        else:
            db.executar("UPDATE acerto SET cancelado_em = now() WHERE id = :a", a=a["id"])


def situacao():
    """A loja da pessoa com cada uma das outras: o que está em aberto e os últimos pagamentos."""
    eu = g.loja["id"]
    abertas = db.todos("SELECT a.*, v.numero, l.nome vendeu FROM acerto a JOIN venda v ON v.id = a.venda_id JOIN loja l ON l.id = v.loja_id"
                       " WHERE a.pagamento_id IS NULL AND a.cancelado_em IS NULL AND :l IN (a.deve_loja_id, a.recebe_loja_id) ORDER BY a.id DESC", l=eu)
    pares = []
    for outra in db.todos("SELECT id, nome FROM loja WHERE id <> :l AND (ativa OR EXISTS (SELECT 1 FROM acerto a WHERE loja.id IN (a.deve_loja_id, a.recebe_loja_id)"
                          " AND a.pagamento_id IS NULL AND a.cancelado_em IS NULL)) ORDER BY nome", l=eu):
        linhas = [a for a in abertas if outra["id"] in (a["deve_loja_id"], a["recebe_loja_id"])]
        devo = sum((a["valor"] for a in linhas if a["deve_loja_id"] == eu), ZERO)
        recebo = sum((a["valor"] for a in linhas if a["recebe_loja_id"] == eu), ZERO)
        pares.append({**outra, "linhas": linhas, "devo": devo, "recebo": recebo, "saldo": devo - recebo,
                      "pagamentos": db.todos("SELECT p.*, d.nome de, r.nome para, u.nome usuario FROM acerto_pagamento p JOIN loja d ON d.id = p.de_loja_id"
                                             " JOIN loja r ON r.id = p.para_loja_id JOIN usuario u ON u.id = p.usuario_id WHERE (p.de_loja_id, p.para_loja_id)"
                                             " IN ((:l, :o), (:o, :l)) ORDER BY p.id DESC LIMIT 10", l=eu, o=outra["id"])})
    return pares


def pagar(outra_id, saldo_visto):
    """Fecha tudo o que está em aberto entre as duas. saldo_visto protege de uma venda feita depois que a tela abriu."""
    eu = g.loja["id"]
    with db.tx():
        db.executar("SELECT 1 FROM loja WHERE id IN (:a, :b) ORDER BY id FOR UPDATE", a=eu, b=outra_id)   # um pagamento por vez
        linhas = db.todos(f"SELECT * FROM acerto WHERE {ABERTO} AND (deve_loja_id, recebe_loja_id) IN ((:a, :b), (:b, :a)) FOR UPDATE", a=eu, b=outra_id)
        if not linhas:
            raise ErroNegocio("Não há nada em aberto entre estas lojas.")
        saldo = sum((x["valor"] if x["deve_loja_id"] == eu else -x["valor"] for x in linhas), ZERO)
        if saldo != saldo_visto:
            raise ErroNegocio("O valor mudou enquanto a tela estava aberta. Confira de novo antes de registrar.")
        de, para = (eu, outra_id) if saldo >= 0 else (outra_id, eu)
        pid = db.valor("INSERT INTO acerto_pagamento (de_loja_id, para_loja_id, valor, usuario_id) VALUES (:d,:p,:v,:u) RETURNING id",
                       d=de, p=para, v=abs(saldo), u=g.usuario["id"])
        db.executar("UPDATE acerto SET pagamento_id = :p WHERE id = ANY(:ids)", p=pid, ids=[x["id"] for x in linhas])
    return pid, saldo
