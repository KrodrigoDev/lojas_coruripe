from conftest import ORIGEM


def criar(w, tipo, c=None, **d):
    return (c or w.gil).post(f"/api/opcoes/{tipo}", json=d, headers=ORIGEM)


def test_carga_padrao(w):
    assert w.um("SELECT count(*) FROM categoria WHERE pai_id IS NULL") == 10
    assert w.um("SELECT min(n) FROM (SELECT count(s.id) n FROM categoria c LEFT JOIN categoria s ON s.pai_id = c.id WHERE c.pai_id IS NULL GROUP BY c.id) x") >= 4


def test_produto_exige_subcategoria(w):
    geral = w.um("SELECT id FROM categoria WHERE nome = 'Partes de cima'")
    for cat in (geral, "", 999999):
        w.form(w.gil, "/produtos/novo", nome="Genérico", preco_venda="10", categoria_id=cat)
        w.form(w.gil, "/produtos/1", nome="Mudou", preco_venda="10", categoria_id=cat, ativo="1")
    assert w.um("SELECT count(*) FROM produto") == 1 and w.um("SELECT nome FROM produto") == "Camisa Polo"


def test_apagar_so_sem_vinculo(w):
    em_uso = w.um("SELECT categoria_id FROM produto")
    pai = w.um("SELECT pai_id FROM categoria WHERE id=:i", i=em_uso)
    vazia = w.um("SELECT id FROM categoria WHERE nome='Sunga'")
    for tipo, i in (("subcategoria", em_uso), ("categoria", pai), ("cor", 1)):
        r = w.gil.post(f"/cadastros/{tipo}/{i}/apagar", headers={**ORIGEM, "Referer": "http://localhost/cadastros"}, follow_redirects=True)
        assert "não pode ser apagado" in r.text, tipo
    w.form(w.gil, f"/cadastros/categoria/{vazia}/apagar")            # tipo trocado não engana
    assert w.um("SELECT count(*) FROM categoria WHERE id=:i", i=vazia) == 1
    w.form(w.vera, f"/cadastros/subcategoria/{vazia}/apagar")        # vendedor não pode
    assert w.um("SELECT count(*) FROM categoria WHERE id=:i", i=vazia) == 1
    w.form(w.gil, f"/cadastros/subcategoria/{vazia}/apagar")
    w.form(w.gil, "/cadastros/cor/2/apagar")
    assert w.um("SELECT count(*) FROM categoria WHERE id=:i", i=vazia) == 0 and w.um("SELECT count(*) FROM cor WHERE id=2") == 0
    assert w.um("SELECT count(*) FROM auditoria WHERE acao='LISTA_APAGADA'") == 2


def test_mudar_item_com_vinculo(w):
    sub, destino = w.um("SELECT categoria_id FROM produto"), w.um("SELECT id FROM categoria WHERE nome='Moda fitness'")
    w.form(w.gil, f"/cadastros/subcategoria/{sub}", nome="Polo", pai_id=destino)
    w.form(w.gil, "/cadastros/cor/1", nome="Preto fosco", hex="#101010", tem_cor="1")
    t = w.gil.get("/produtos/1").text
    assert "Moda fitness › Polo" in t and "Preto fosco" in t
    assert 'data-uso="1 produto"' in w.gil.get("/cadastros").text and 'data-uso="2 peças"' in w.gil.get("/cadastros").text
    w.form(w.gil, "/cadastros/cor/1", nome="AZUL")                   # já existe Azul
    assert w.um("SELECT nome FROM cor WHERE id=1") == "Preto fosco"


def test_criar_sem_repetir(w):
    assert criar(w, "cor", nome="Ouro", hex="#d4af37").status_code == 200
    assert "Já existe Ouro" in criar(w, "cor", nome="ouro").json["erro"]
    assert criar(w, "cor", nome="Prata", hex="url(x)").status_code == 400
    assert criar(w, "subcategoria", nome="Solta").status_code == 400
    sub = w.um("SELECT id FROM categoria WHERE nome='Sunga'")
    assert criar(w, "subcategoria", nome="Neta", pai_id=sub).status_code == 400
    assert criar(w, "categoria", nome="Cama e banho").status_code == 200


def test_fornecedor_e_despesa_do_sistema(w):
    w.form(w.gil, "/fornecedores", nome="A"), w.form(w.gil, "/fornecedores", nome="B")
    w.form(w.gil, "/compras/nova", fornecedor_id=1, variacao_id=[w.p], quantidade=["1"], custo=["5"], receber="0")
    w.form(w.gil, "/cadastros/fornecedor/1/apagar"), w.form(w.gil, "/cadastros/fornecedor/2/apagar")
    assert w.sql("SELECT nome FROM fornecedor") == [("A",)]
    d = w.um("SELECT id FROM despesa_categoria WHERE nome='Fornecedor'")
    w.form(w.gil, f"/cadastros/despesa/{d}/apagar"), w.form(w.gil, f"/cadastros/despesa/{d}", nome="Outra coisa")
    assert w.um("SELECT nome FROM despesa_categoria WHERE id=:d", d=d) == "Fornecedor"
