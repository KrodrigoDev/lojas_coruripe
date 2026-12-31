from decimal import Decimal as D

import pytest
from test_vendas import trocar


@pytest.fixture
def p2(w):
    """A mesma camisa P também na Praia: 5 peças."""
    w.sql("INSERT INTO estoque_movimento (loja_id, variacao_id, tipo, quantidade, custo_unitario, usuario_id) VALUES (2,:v,'inicial',5,50,1)", v=w.p)
    return w.p


def misto(w, p, total="185.00", desc_centro="15", **k):
    """Uma camisa P da Praia (R$ 100) e uma M do Centro, com desconto só na do Centro."""
    return w.venda(itens=[{"variacao_id": p, "quantidade": 1, "loja_id": 2}, {"variacao_id": w.m, "quantidade": 1, "loja_id": 1, "desconto": desc_centro}], total=total, **{"autorizacao": {"email": "gil@loja.com", "senha": "SenhaForte123"}, **k})


def abertos(w):
    return [(t, d, r, str(v)) for t, d, r, v in w.sql("SELECT tipo, deve_loja_id, recebe_loja_id, valor FROM acerto WHERE pagamento_id IS NULL AND cancelado_em IS NULL ORDER BY id")]


def test_cada_loja_fica_com_a_sua_peca(w, p2):
    r = misto(w, p2)
    assert r.status_code == 200, r.json
    assert w.estoque(p2, 1) == (10, 0) and w.estoque(p2, 2) == (4, 0) and w.estoque(w.m, 1) == (2, 0)
    assert abertos(w) == [("venda", 1, 2, "100.00")]
    ver = w.gil.get(f"/vendas/{r.json['id']}").text
    assert "Divisão entre lojas" in ver and "R$ 85,00" in ver and "Peça da Praia" in ver
    assert "Divisão" not in w.vera.get(f"/vendas/{r.json['id']}/recibo").text      # o cliente não precisa ver


def test_desconto_final_reparte_e_fecha_o_total(w, p2):
    r = w.venda(itens=[{"variacao_id": p2, "quantidade": 2, "loja_id": 2}, {"variacao_id": w.m, "quantidade": 1}], total="290.01", desconto="9.99")
    assert r.status_code == 200, r.json
    praia = w.um("SELECT valor FROM acerto")
    assert praia == D("193.34")


def test_mesma_peca_das_duas_lojas(w, p2):
    assert w.venda(itens=[{"variacao_id": p2, "quantidade": 1}, {"variacao_id": p2, "quantidade": 1, "loja_id": 2}], total="200.00").status_code == 200
    assert w.estoque(p2, 1)[0] == 9 and w.estoque(p2, 2)[0] == 4
    assert w.venda(itens=[{"variacao_id": p2, "quantidade": 1, "loja_id": 2}] * 2, total="200.00").status_code == 400


def test_recusas(w, p2):
    um = lambda loja, q=1: w.venda(itens=[{"variacao_id": p2, "quantidade": q, "loja_id": loja}], total=f"{q}00.00")  # noqa: E731
    assert um(2, 6).status_code == 400                      # mais do que há lá
    assert um(99).status_code == 400
    w.sql("UPDATE loja SET bloqueada_em = now() WHERE id = 2")
    assert um(2).status_code == 400
    assert not any(v["outras"] for p in w.vera.get("/api/produtos").json["produtos"] for v in p["variacoes"])
    assert w.estoque(p2, 2) == (5, 0) and abertos(w) == []


def test_busca_mostra_a_outra_loja(w, p2):
    v = next(v for p in w.vera.get("/api/produtos?q=camisa").json["produtos"] for v in p["variacoes"] if v["id"] == p2)
    assert v["disponivel"] == 10 and v["outras"] == [{"id": 2, "nome": "Praia", "disponivel": 5}]


def test_cancelar_antes_e_depois_do_acerto(w, p2):
    a = misto(w, p2).json["id"]
    w.form(w.gil, f"/vendas/{a}/cancelar", motivo="erro")
    assert w.estoque(p2, 2) == (5, 0) and w.estoque(w.m, 1) == (3, 0) and abertos(w) == []
    b = misto(w, p2).json["id"]
    w.form(w.gil, "/acerto/2", saldo="100.00")
    assert abertos(w) == []
    w.form(w.gil, f"/vendas/{b}/cancelar", motivo="erro")
    assert abertos(w) == [("cancelamento", 2, 1, "100.00")]    # a Praia já recebeu, então devolve


def test_devolucao_volta_para_a_dona(w, p2):
    vid = misto(w, p2, cliente_id=w.cliente()).json["id"]
    iid = w.um("SELECT id FROM venda_item WHERE loja_id = 2")
    r = trocar(w, vid, 0, **{f"item_{iid}": 1})
    assert r.status_code == 302 and w.estoque(p2, 2) == (5, 0) and w.estoque(p2, 1) == (10, 0)
    assert abertos(w) == [("venda", 1, 2, "100.00"), ("devolucao", 2, 1, "100.00")]
    tela = w.gil.get("/acerto").text
    assert "Uma cobre a outra" in tela
    w.form(w.gil, "/acerto/2", saldo="0")
    assert abertos(w) == [] and w.um("SELECT valor FROM acerto_pagamento") == 0


def test_acerto_so_paga_o_que_a_pessoa_viu(w, p2):
    misto(w, p2)
    assert w.vera.get("/acerto").status_code == 403 and w.form(w.vera, "/acerto/2", saldo="100").status_code == 403
    assert "Centro paga à Praia" in w.gil.get("/acerto").text
    misto(w, p2)                                              # vendeu mais uma com a tela aberta
    w.form(w.gil, "/acerto/2", saldo="100.00")
    assert w.um("SELECT count(*) FROM acerto_pagamento") == 0
    w.form(w.gil, "/acerto/2", saldo="200.00")
    w.form(w.gil, "/acerto/2", saldo="200.00")
    assert w.sql("SELECT de_loja_id, para_loja_id, valor FROM acerto_pagamento") == [(1, 2, D("200.00"))]


def test_pedido_separa_na_loja_da_peca(w, p2):
    r = w.venda(tipo="pedido", pagamentos=[], itens=[{"variacao_id": p2, "quantidade": 2, "loja_id": 2}], total="200.00")
    assert r.status_code == 200 and w.estoque(p2, 2) == (5, 2) and w.estoque(p2, 1) == (10, 0) and abertos(w) == []
    assert '"loja": 2' in w.vera.get(f"/vender?origem={r.json['id']}").text
    ok = w.venda(itens=[{"variacao_id": p2, "quantidade": 2, "loja_id": 2}], total="200.00", origem_id=r.json["id"])
    assert ok.status_code == 200 and w.estoque(p2, 2) == (3, 0) and abertos(w) == [("venda", 1, 2, "200.00")]


def test_relatorio_conta_para_a_dona(w, p2):
    from app import create_app
    from app.servicos import relatorios
    misto(w, p2)
    w.form(w.gil, "/acerto/2", saldo="100.00")
    from datetime import date, timedelta
    f = {"de": date.today() - timedelta(2), "ate": date.today() + timedelta(2), "fuso": "America/Maceio"}
    with create_app().app_context():
        c, p, t = (relatorios.resumo(lojas=x, **f) for x in ([1], [2], [1, 2]))
        assert (c["faturamento"], c["lucro"], c["de_outras"], c["vendido_fora"]) == (85, 35, 100, 0)
        assert (p["faturamento"], p["lucro"], p["vendas"], p["vendido_fora"]) == (100, 50, 1, 100)
        assert (t["faturamento"], t["vendas"], t["de_outras"], t["vendido_fora"]) == (185, 1, 0, 0)
        assert sum(x["total"] for x in relatorios.por_dia(lojas=[2], **f)) == 100
        saiu = {x["nome"]: x["total"] for x in relatorios.receitas_despesas(lojas=[1], **f)[1]}
        entrou = {x["nome"]: x["total"] for x in relatorios.receitas_despesas(lojas=[2], **f)[0]}
        assert saiu["Acerto pago a outra loja"] == entrou["Acerto recebido de outra loja"] == 100
    assert "peças desta loja" in w.gil.get("/relatorios").text or "peças de outras lojas" in w.gil.get("/relatorios").text


def test_apagar_caixa_devolve_a_peca_da_outra(w, p2):
    misto(w, p2)
    w.form(w.ana, "/caixa/1/apagar", certeza="1", motivo="Teste")
    assert w.estoque(p2, 2) == (5, 0) and abertos(w) == []
