def painel(w, **p):
    from app.servicos import estoque
    with w.app.test_request_context():
        from flask import g
        g.loja = {"id": 1, "fuso": "America/Maceio"}
        return estoque.painel(1, **p)


def cat(w, nome):
    return w.um("SELECT id FROM categoria WHERE nome = :n AND (pai_id IS NULL OR :n <> 'Conjunto')", n=nome)


def test_totais_por_categoria(w):
    w.form(w.gil, "/produtos/novo", nome="Birken Nuvem", preco_venda="85", custo="39,90", qtd_0_0="4", categoria_id=cat(w, "Sandália"))
    w.venda(tipo="pedido", pagamentos=[])
    d = painel(w)
    assert (d["total"]["atual"], d["total"]["separado"], d["total"]["disponivel"]) == (17, 1, 16)
    assert str(d["total"]["custo"]) == "809.6000" and d["total"]["venda"] == 1640
    assert [(c["nome"], c["disponivel"]) for c in d["categorias"]] == [("Partes de cima", 12), ("Calçados", 4)]
    so = painel(w, categoria=cat(w, "Calçados"))
    assert so["total"]["disponivel"] == 4 and [s["nome"] for s in so["subs"]] == ["Sandália"] and len(so["categorias"]) == 2


def test_grade_situacao_e_busca(w):
    w.form(w.gil, f"/estoque/{w.m}/ajustar", novo=0, motivo="x")
    w.form(w.gil, f"/estoque/{w.p}/ajustar", acao="minimo", minimo="10")
    d = painel(w)
    assert d["contagem"] == {"acabou": 1, "acabando": 1, "nunca": 0, "pedido": 0}
    g = d["produtos"][0]["grade"]
    assert g["tamanhos"] == ["P", "M"] and [c["disponivel"] for c in g["cores"][0]["celulas"]] == [10, 0]
    assert len(painel(w, situacao="acabou")["produtos"]) == 1 and len(painel(w, q="camisá preto")["produtos"]) == 1 and not painel(w, q="xyz")["produtos"]
    w.sql("UPDATE produto SET ativo = false")
    assert painel(w)["total"]["atual"] == 10                       # saiu de linha, mas ainda está na loja


def test_tela_por_perfil(w):
    g, v = w.gil.get("/estoque").text, w.vera.get("/estoque").text
    assert "R$ 650,00" in g and "Valor em estoque" in g
    assert "R$" not in v and "Custo" not in v and "Disponível para vender" in v
    for q in ("situacao=acabou", "situacao=acabando", "categoria=0", "categoria=1&sub=2", "q=camisa", "pagina=9", "situacao=x"):
        assert w.gil.get(f"/estoque?{q}").status_code == 200, q
    assert "Custo de cada" in w.gil.get("/estoque?exportar=1").text and w.vera.get("/estoque?exportar=1").status_code == 302


def test_corrigir_custo(w):
    w.venda()
    w.form(w.vera, "/produtos/1/custo", custo="1")
    assert w.um("SELECT min(custo_medio) FROM produto_variacao") == 50
    w.form(w.gil, "/produtos/1/custo", custo="39,90")
    assert str(w.um("SELECT DISTINCT custo_medio FROM produto_variacao")) == "39.9000" and w.um("SELECT custo_unitario FROM venda_item") == 50
    w.form(w.gil, "/produtos/1/custo", custo="45", variacao_id=w.m)
    assert w.um("SELECT custo_medio FROM produto_variacao WHERE id=:v", v=w.p) < 40 and w.um("SELECT custo_medio FROM produto_variacao WHERE id=:v", v=w.m) == 45
    w.form(w.gil, "/fornecedores", nome="Malhas")
    w.form(w.gil, "/compras/nova", fornecedor_id=1, variacao_id=[w.m], quantidade=["3"], custo=["55"], receber="1")
    t = w.gil.get("/produtos/1").text
    assert w.um("SELECT custo_medio FROM produto_variacao WHERE id=:v", v=w.m) == 50        # 3 a 45 + 3 a 55
    assert "Compra de Malhas" in t and "Cadastro" in t and t.count("Correção") == 2
    outro = w.form(w.gil, "/produtos/novo", nome="Y", preco_venda="1") and w.um("SELECT max(id) FROM produto_variacao")
    w.form(w.gil, "/produtos/1/custo", custo="1", variacao_id=outro)                        # peça de outro produto
    assert w.um("SELECT custo_medio FROM produto_variacao WHERE id=:v", v=outro) == 0


def test_fornecedor_na_edicao(w):
    w.form(w.gil, "/fornecedores", nome="A"), w.form(w.gil, "/fornecedores", nome="B")
    c = w.um("SELECT categoria_id FROM produto")
    for f in (1, 2, 1):
        w.form(w.gil, "/produtos/1", nome="Camisa Polo", preco_venda="100", categoria_id=c, ativo="1", fornecedor_id=f)
        assert w.sql("SELECT fornecedor_id FROM produto_fornecedor WHERE principal") == [(f,)]
    w.form(w.gil, "/produtos/1", nome="Camisa Polo", preco_venda="100", categoria_id=c, ativo="1", fornecedor_id="")
    assert w.um("SELECT count(*) FROM produto_fornecedor") == 0


def test_numeracao_de_calcados(w):
    assert w.um("SELECT count(*) FROM tamanho WHERE grade='Calçados' AND nome IN ('37','39','41')") == 3


def test_nunca_teve_nao_e_acabou(w):
    """Camisa em 2 cores e 2 tamanhos, só com Azul P: o resto é espaço da grade."""
    w.form(w.gil, "/produtos/novo", nome="Calça", preco_venda="135", custo="60", cor=["1", "4"], tamanho=["2", "3"], qtd_4_2="1", qtd_1_2="0")
    pid = w.um("SELECT max(id) FROM produto")
    cheia = w.um("SELECT variacao_id FROM estoque_movimento ORDER BY id DESC LIMIT 1")
    d = painel(w, q="calça")
    assert d["contagem"] == {"acabou": 0, "acabando": 0, "nunca": 3, "pedido": 0} and d["produtos"][0]["tiveram"] == 1
    t = w.gil.get("/estoque?q=calça").text
    assert "acabaram" not in t and "Nunca teve peça nesta loja" in t and "Nunca teve (3)" in t
    w.venda(itens=[{"variacao_id": cheia, "quantidade": 1}], total="135.00")
    assert painel(w, q="calça")["contagem"] == {"acabou": 1, "acabando": 0, "nunca": 3, "pedido": 0}       # esta sim acabou
    assert len(painel(w, situacao="nunca")["produtos"]) == 1

    w.form(w.vera, f"/produtos/{pid}/limpar-grade")
    assert w.um("SELECT count(*) FROM produto_variacao WHERE produto_id=:p AND ativo", p=pid) == 4
    w.form(w.gil, f"/produtos/{pid}/limpar-grade")
    assert w.um("SELECT count(*) FROM produto_variacao WHERE produto_id=:p AND ativo", p=pid) == 1
    w.form(w.gil, f"/produtos/{pid}/variacoes", cor_id=1, tamanho_id=2, quantidade=2)            # chegou: volta para a grade
    assert painel(w, q="calça")["total"]["disponivel"] == 2 and w.um("SELECT count(*) FROM produto_variacao WHERE produto_id=:p", p=pid) == 4


def test_nao_limpa_produto_sem_nenhuma_peca(w):
    w.form(w.gil, "/produtos/novo", nome="Vazio", preco_venda="10", cor=["1", "4"])
    pid = w.um("SELECT max(id) FROM produto")
    w.form(w.gil, f"/produtos/{pid}/limpar-grade")
    assert w.um("SELECT count(*) FROM produto_variacao WHERE produto_id=:p AND ativo", p=pid) == 2


def test_filtro_em_pedido_mostra_para_quem(w):
    c = w.cliente()
    pid = w.venda(tipo="pedido", pagamentos=[], cliente_id=c, itens=[{"variacao_id": w.m, "quantidade": 3}], total="300.00").json["id"]
    w.form(w.gil, "/produtos/novo", nome="Cinto", preco_venda="10", qtd_0_0="5")
    d = painel(w, situacao="pedido")
    assert [p["produto"] for p in d["produtos"]] == ["Camisa Polo"] and d["contagem"]["pedido"] == 1
    assert d["contagem"]["acabou"] == 0 and d["produtos"][0]["grade"]["cores"][0]["celulas"][1]["situacao"] == "separada"
    t = w.vera.get("/estoque?situacao=pedido").text
    assert "Pedido 1" in t and "José" in t and "3x Preto M" in t and "Em pedido (1)" in t
    assert "José" in w.vera.get(f"/estoque/{w.m}").text and "José" not in w.vera.get(f"/estoque/{w.p}").text
    assert "3 em pedido" in w.vera.get("/produtos").text and "3 em pedido" in w.vera.get("/produtos/1").text
    # Todas as M estão separadas: a venda é recusada e a tela diz por quê.
    peca = next(v for v in w.vera.get("/api/produtos?q=camisa").json["produtos"][0]["variacoes"] if v["id"] == w.m)
    assert (peca["disponivel"], peca["separado"]) == (0, 3)
    assert "separadas" in w.venda(itens=[{"variacao_id": w.m, "quantidade": 1}]).json["erro"]
    w.form(w.vera, f"/vendas/{pid}/cancelar", motivo="desistiu")
    assert not painel(w, situacao="pedido")["produtos"]
    assert w.venda(itens=[{"variacao_id": w.m, "quantidade": 1}]).status_code == 200
