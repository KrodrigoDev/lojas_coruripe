from datetime import date, timedelta

import pytest
from test_vendas import trocar

HOJE = date(2026, 12, 30)


def rel(w, lojas=(1,), **p):
    from app.servicos import relatorios
    with w.app.app_context():
        return relatorios.estoque(list(lojas), "America/Maceio", HOJE, **p)


@pytest.fixture
def v(w):
    """Camisa: P (10 peças) e M (3), custo 50, preço 100, tudo chegou há 200 dias."""
    w.sql("ALTER TABLE estoque_movimento DISABLE TRIGGER so_insercao")     # só para voltar no tempo
    w.atrasar = lambda d, onde="true": w.sql(f"UPDATE estoque_movimento SET criado_em = :quando WHERE {onde}", quando=f"{HOJE - timedelta(d)} 12:00-03")
    w.atrasar(200)
    return w


def test_valor_e_faixas(v):
    r = rel(v)
    assert (r["e"]["pecas"], r["e"]["custo"], r["e"]["venda"], r["e"]["parado"]) == (13, 650, 1300, 650)
    assert [f["pecas"] for f in r["faixas"]] == [0, 0, 0, 0, 13]
    assert r["linhas"][0]["dias"] == 200 and r["categorias"][0]["nome"] == "Partes de cima"


def test_venda_zera_o_tempo_so_da_peca_vendida(v):
    v.venda()
    v.atrasar(5, "tipo = 'venda'")
    r = rel(v)
    assert r["linhas"][0]["dias"] == 5 and r["e"]["parado"] == 150             # sobra parado o M: 3 x 50
    pecas = rel(v, por_peca=True)["linhas"]
    assert [(x["dias"], x["pecas"]) for x in pecas] == [(200, 3), (5, 9)]
    assert len(rel(v, por_peca=True, parado=90)["linhas"]) == 1 and not rel(v, parado=90)["linhas"]


def test_cancelada_e_devolvida_nao_contam(v):
    a, b = v.venda().json["id"], v.venda(cliente_id=v.cliente()).json["id"]
    v.form(v.gil, f"/vendas/{a}/cancelar", motivo="x")
    trocar(v, b, 1)
    assert rel(v)["linhas"][0]["dias"] == 200


def test_acabou_e_repos_conta_da_chegada(v):
    v.venda(itens=[{"variacao_id": v.m, "quantidade": 3}], total="300.00")
    v.atrasar(150, "tipo = 'venda'")
    v.form(v.gil, "/fornecedores", nome="F")
    v.form(v.gil, "/compras/nova", fornecedor_id=1, variacao_id=[v.m, v.p], quantidade=["5", "5"], custo=["50", "50"], receber="1")
    v.atrasar(10, "tipo = 'compra'")
    # M tinha zerado: conta da reposição. P só recebeu mais peças por cima: continua parado.
    assert {x["variacao_id"]: x["dias"] for x in rel(v, por_peca=True)["linhas"]} == {v.m: 10, v.p: 200}


def test_lojas_separadas_e_juntas(v):
    v.form(v.gil, "/estoque/transferencias", destino=2, variacao_id=[v.p], quantidade=["4"])
    v.form(v.gil, "/loja", loja_id=2)
    v.form(v.gil, "/estoque/transferencias/1/receber")
    assert rel(v)["e"]["pecas"] == 9 and rel(v, (2,))["e"]["pecas"] == 4 and rel(v, (1, 2))["e"]["custo"] == 650


def test_tela_planilha_e_acesso(v):
    t = v.gil.get("/relatorios/estoque").text
    assert "R$ 650,00" in t and "R$ 1.300,00" in t and "Fazer promoção" in t
    for q in ("parado=90", "por=peca&parado=30", "lojas=todas", "parado=abc"):
        assert v.gil.get(f"/relatorios/estoque?{q}").status_code == 200
    assert "Dias parado" in v.gil.get("/relatorios/estoque?exportar=1").text
    assert v.vera.get("/relatorios/estoque").status_code == 403
    v.sql("UPDATE produto_variacao SET custo_medio = 0")
    assert "1 produto está sem preço de custo" in v.gil.get("/relatorios/estoque").text
    v.sql("UPDATE estoque_saldo SET quantidade = 0")
    assert "Não há peças em estoque" in v.gil.get("/relatorios/estoque").text
