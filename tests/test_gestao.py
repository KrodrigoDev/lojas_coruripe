from datetime import date


def test_compra_atualiza_estoque_custo_e_conta(w):
    w.form(w.gil, "/fornecedores", nome="Malhas SA")
    w.form(w.gil, "/compras/nova", fornecedor_id=1, variacao_id=[w.p], quantidade=["10"], custo=["60,00"], frete="100,00", vencimento=str(date.today()), receber="1")
    # 10 a 50 + 10 a (60 + 10 de frete) = 60
    assert w.estoque() == (20, 0) and w.um("SELECT custo_medio FROM produto_variacao WHERE id=:v", v=w.p) == 60
    assert w.um("SELECT valor FROM conta_pagar") == 700
    w.form(w.gil, "/contas/1/pagar", valor="700", pago_em=str(date.today()), forma_id=2)
    w.form(w.gil, "/contas/1/pagar", valor="700", pago_em=str(date.today()), forma_id=2)
    assert w.um("SELECT count(*) FROM auditoria WHERE acao='CONTA_PAGA'") == 1
    assert "700,00" in w.gil.get("/relatorios/receitas").text


def test_rascunho_e_custo_congelado(w):
    w.venda()
    w.form(w.gil, "/fornecedores", nome="Malhas SA")
    w.form(w.gil, "/compras/nova", fornecedor_id=1, variacao_id=[w.p], quantidade=["5"], custo=["90"], receber="0")
    assert w.estoque() == (9, 0)
    w.form(w.gil, "/compras/1/receber")
    w.form(w.gil, "/compras/1/receber")
    assert w.estoque() == (14, 0) and w.um("SELECT custo_unitario FROM venda_item") == 50


def test_conta_paga_com_dinheiro_do_caixa_conta_uma_vez(w):
    w.form(w.gil, "/contas", descricao="Água", valor="30", vencimento=str(date.today()))
    w.form(w.gil, "/contas/1/pagar", valor="30", pago_em=str(date.today()), forma_id=1, do_caixa="1")
    assert w.um("SELECT valor FROM caixa_movimento") == 30
    from app import db
    from app.servicos import relatorios
    with w.app.app_context():
        _, saidas = relatorios.receitas_despesas(lojas=[1], de=date(2000, 1, 1), ate=date(2100, 1, 1), fuso="America/Maceio")
        assert sum(x["total"] for x in saidas) == 30 and db.valor("SELECT 1") == 1


def test_transferencia(w):
    w.form(w.gil, "/estoque/transferencias", destino=2, variacao_id=[w.p], quantidade=["4"])
    assert w.estoque() == (6, 0) and w.estoque(loja=2) == (0, 0)
    w.form(w.gil, "/estoque/transferencias/1/receber")          # está na origem: não pode
    assert w.estoque(loja=2) == (0, 0)
    w.form(w.gil, "/loja", loja_id=2)
    w.form(w.gil, "/estoque/transferencias/1/receber")
    w.form(w.gil, "/estoque/transferencias/1/receber")
    assert w.estoque(loja=2) == (4, 0)


def test_ajuste_e_extrato(w):
    w.form(w.gil, f"/estoque/{w.p}/ajustar", novo=7)
    assert w.estoque() == (10, 0)
    w.form(w.gil, f"/estoque/{w.p}/ajustar", novo=7, motivo="contagem")
    assert w.estoque() == (7, 0) and w.um("SELECT sum(quantidade) FROM estoque_movimento WHERE variacao_id=:v", v=w.p) == 7


def test_comissao_e_devolucao_nos_relatorios(w):
    c = w.cliente()
    vid = w.venda(cliente_id=c, itens=[{"variacao_id": w.p, "quantidade": 2}], total="200.00", pagamentos=[{"forma_id": 2, "valor": "200"}]).json["id"]
    from test_vendas import trocar
    trocar(w, vid, 1)
    from app.servicos import relatorios
    f = dict(lojas=[1], de=date(2000, 1, 1), ate=date(2100, 1, 1), fuso="America/Maceio")
    with w.app.app_context():
        assert relatorios.comissao(**f)[0]["comissao"] == 5                 # 5% de 100, a outra peça voltou
        r = relatorios.resumo(**f)
        assert (r["faturamento"], r["liquido"], r["lucro"]) == (200, 100, 50)
        x = relatorios.produtos(**f)[0]
        assert (x["pecas"], x["total"], x["custo"], x["lucro"], x["sem_custo"]) == (1, 100, 50, 50, False)
    tela = w.gil.get("/relatorios?aba=produtos").text + w.gil.get("/relatorios/produtos").text
    assert "Custo das peças" in tela and "Sem custo cadastrado" not in tela


def test_todas_as_telas_abrem(w):
    c = w.cliente()
    w.venda(cliente_id=c), w.form(w.gil, "/fornecedores", nome="F"), w.form(w.gil, "/contas", descricao="Luz", valor="10", vencimento="2026-01-01")
    telas = ["/vender", "/vender?tipo=pedido", "/vender?tipo=orcamento", "/mais", "/vendas", "/vendas?aba=pedido", "/vendas?aba=orcamento", "/vendas/1", "/vendas/1/recibo", "/trocas",
             "/produtos", "/produtos/1", "/produtos/novo", "/produtos/1/etiquetas", "/cadastros", "/estoque", "/estoque?baixo=1", f"/estoque/{w.p}", "/estoque/transferencias",
             "/clientes", "/clientes/novo", f"/clientes/{c}", "/crediario", "/caixa", "/caixa/1", "/compras", "/compras/nova", "/contas", "/contas?aba=pagas", "/senha", "/loja",
             "/admin/usuarios", "/admin/lojas", "/admin/pagamentos", "/admin/auditoria", "/admin/auditoria?exportar=1", "/vendas?exportar=1"]
    telas += [f"/relatorios/{a}?p=30&lojas=todas" for a in ("resumo", "receitas", "produtos", "meios", "comissao", "horas", "clientes")]
    for t in telas:
        assert w.ana.get(t).status_code == 200, t
    assert w.um("SELECT count(*) FROM auditoria WHERE acao='ERRO_INTERNO'") == 0


def test_cadastro(w):
    w.form(w.gil, "/produtos/novo", nome="Cinto", preco_venda="39,90", custo="10", qtd_0_0="5", ean="789000")
    vid = w.um("SELECT id FROM produto_variacao WHERE ean='789000'")
    assert w.estoque(vid) == (5, 0) and w.vera.get("/api/produtos?q=789000").json["exato"] == vid
    assert len(w.vera.get("/api/produtos?q=CAMÍSA").json["produtos"]) == 1
    from conftest import ORIGEM
    assert w.gil.post("/api/opcoes/marca", json={"nome": "Leoleo"}, headers=ORIGEM).json["id"] == 1
    assert w.gil.post("/api/opcoes/marca", json={"nome": "Leoleo"}, headers=ORIGEM).status_code == 400
    assert w.vera.post("/api/opcoes/marca", json={"nome": "X"}, headers=ORIGEM).status_code == 403
    w.form(w.gil, "/produtos/1/variacoes", cor_id=1, tamanho_id=2)
    w.form(w.gil, "/produtos/1/variacoes", cor_id=1, tamanho_id=4, quantidade=2)
    assert w.um("SELECT count(*) FROM produto_variacao WHERE produto_id=1") == 3
    w.form(w.vera, "/clientes/salvar", nome="Bia", limite_crediario="999", logradouro="Rua B")
    assert w.um("SELECT limite_crediario FROM cliente WHERE nome='Bia'") == 0
