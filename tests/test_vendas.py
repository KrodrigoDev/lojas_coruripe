import threading
import uuid
from datetime import date, timedelta

from conftest import ORIGEM


def test_venda_igual_a_do_nex(w):
    r = w.venda()
    assert r.status_code == 200, r.json
    assert r.json["numero"] == 1 and w.estoque() == (9, 0)
    t = w.gil.get("/relatorios").text
    assert "R$ 100,00" in t and "R$ 50,00" in t
    assert w.vera.get(r.json["recibo"]).status_code == 200 and w.vera.get(r.json["ver"]).status_code == 200


def test_toque_duplo_grava_uma(w):
    k = str(uuid.uuid4())
    a, b = w.venda(chave=k), w.venda(chave=k)
    assert a.json["id"] == b.json["id"] and w.estoque() == (9, 0)
    outra = w.venda(chave=k, itens=[{"variacao_id": w.p, "quantidade": 2}], total="200.00")
    assert outra.status_code == 400 and "já foi gravada" in outra.json["erro"]


def test_troco_so_em_dinheiro(w):
    r = w.venda(pagamentos=[{"forma_id": 1, "valor": "100", "recebido": "120"}])
    assert r.json["troco"] == "20.00"
    assert w.venda(pagamentos=[{"forma_id": 4, "valor": "100", "recebido": "120"}]).status_code == 400
    assert w.estoque() == (9, 0)


def test_varios_pagamentos_precisam_fechar(w):
    assert w.venda(pagamentos=[{"forma_id": 1, "valor": "40"}, {"forma_id": 4, "valor": "60", "parcelas": 3}]).status_code == 200
    r = w.venda(pagamentos=[{"forma_id": 2, "valor": "60"}])
    assert r.status_code == 400 and "somar o total" in r.json["erro"]


def test_preco_vem_do_banco(w):
    r = w.venda(itens=[{"variacao_id": w.p, "quantidade": 1, "preco": "1.00"}], total="1.00")
    assert r.status_code == 400 and r.json["erro"].startswith("PRECO")
    w.sql("UPDATE produto SET preco_promocional=80, promo_fim=:f", f=date.today() + timedelta(3))
    assert w.venda(total="80.00").status_code == 200


def test_sem_estoque_e_sem_caixa(w):
    r = w.venda(itens=[{"variacao_id": w.m, "quantidade": 4}], total="400.00")
    assert r.status_code == 400 and "peças suficientes" in r.json["erro"] and w.estoque(w.m) == (3, 0)
    w.sql("UPDATE caixa_sessao SET fechado_em=now(), fechado_por=1, valor_esperado=0, valor_contado=0")
    assert "Abra o caixa" in w.venda().json["erro"]


def test_dois_tablets_ultima_peca(w):
    w.sql("INSERT INTO estoque_movimento (loja_id,variacao_id,tipo,quantidade,motivo,usuario_id) VALUES (1,:v,'ajuste',-2,'x',1)", v=w.m)
    res, clientes = [], [w.entrar("vera") for _ in range(4)]
    ts = [threading.Thread(target=lambda c=c: res.append(w.venda(c, itens=[{"variacao_id": w.m, "quantidade": 1}]).status_code)) for c in clientes]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(res) == [200, 400, 400, 400] and w.estoque(w.m) == (0, 0)


def test_desconto_com_autorizacao(w):
    assert w.venda(desconto="10", total="90.00").status_code == 200
    r = w.venda(desconto="20", total="80.00")
    assert r.json["erro"].startswith("AUTORIZAR")
    assert w.venda(desconto="20", total="80.00", autorizacao={"email": "vera@loja.com", "senha": "SenhaForte123"}).status_code == 400
    assert w.venda(desconto="20", total="80.00", autorizacao={"email": "gil@loja.com", "senha": "errada"}).status_code == 400
    ok = w.venda(desconto="20", total="80.00", autorizacao={"email": "gil@loja.com", "senha": "SenhaForte123"})
    assert ok.status_code == 200 and w.um("SELECT desconto_autorizado_por FROM venda ORDER BY id DESC LIMIT 1") == 2
    assert w.venda(desconto="40", total="60.00", autorizacao={"email": "gil@loja.com", "senha": "SenhaForte123"}).status_code == 400
    # Desconto no item conta para o mesmo limite.
    assert w.venda(itens=[{"variacao_id": w.p, "quantidade": 1, "desconto": "15"}], total="85.00").json["erro"].startswith("AUTORIZAR")


def test_pedido_reserva_e_vira_venda(w):
    r = w.venda(tipo="pedido", itens=[{"variacao_id": w.m, "quantidade": 2}], total="200.00", pagamentos=[])
    assert r.status_code == 200 and w.estoque(w.m) == (3, 2)
    assert "separadas" in w.venda(itens=[{"variacao_id": w.m, "quantidade": 2}], total="200.00").json["erro"]
    w.sql("UPDATE produto SET preco_venda=150")
    pid = r.json["id"]
    assert w.vera.get(f"/vender?origem={pid}").status_code == 200
    v = w.venda(itens=[{"variacao_id": w.m, "quantidade": 2}], total="200.00", origem_id=pid)   # preço combinado
    assert v.status_code == 200, v.json
    assert w.estoque(w.m) == (1, 0)
    assert w.venda(itens=[{"variacao_id": w.m, "quantidade": 1}], total="100.00", origem_id=pid).status_code == 400


def test_cancelar_pedido_solta_reserva(w):
    pid = w.venda(tipo="pedido", pagamentos=[]).json["id"]
    assert w.estoque() == (10, 1)
    w.form(w.vera, f"/vendas/{pid}/cancelar", motivo="desistiu")
    assert w.estoque() == (10, 0)


def test_orcamento(w):
    assert w.venda(tipo="orcamento", pagamentos=[]).status_code == 400
    c = w.cliente()
    o = w.venda(tipo="orcamento", pagamentos=[], cliente_id=c, validade=str(date.today() - timedelta(2))).json["id"]
    w.sql("UPDATE produto SET preco_venda=150")
    assert w.estoque() == (10, 0)
    assert w.venda(origem_id=o, total="100.00").json["erro"].startswith("PRECO")     # vencido: vale o preço novo
    assert w.venda(origem_id=o, total="150.00").status_code == 200


def test_cancelamento(w):
    vid = w.venda(pagamentos=[{"forma_id": 1, "valor": "100", "recebido": "150"}]).json["id"]
    w.form(w.vera, f"/vendas/{vid}/cancelar", motivo="x")
    assert w.um("SELECT situacao FROM venda WHERE id=:v", v=vid) == "concluida"
    w.form(w.gil, f"/vendas/{vid}/cancelar", motivo="erro no item")
    w.form(w.gil, f"/vendas/{vid}/cancelar", motivo="de novo")
    assert w.estoque() == (10, 0) and w.um("SELECT count(*) FROM caixa_movimento WHERE tipo='estorno' AND valor=100") == 1
    w.form(w.vera, "/caixa/1/fechar", contado="50,00")
    assert w.um("SELECT diferenca FROM caixa_sessao WHERE id=1") == 0


def trocar(w, vid, q, c=None, **d):
    iid = w.um("SELECT id FROM venda_item WHERE venda_id=:v ORDER BY id LIMIT 1", v=vid)
    return w.form(c or w.vera, f"/vendas/{vid}/trocar", **{f"item_{iid}": q, "destino": "credito_loja", "motivo": "tamanho", "chave": str(uuid.uuid4()), **d})


def test_troca_com_vale(w):
    c = w.cliente()
    vid = w.venda(cliente_id=c, itens=[{"variacao_id": w.p, "quantidade": 3}], desconto="10.00", total="290.00", pagamentos=[{"forma_id": 2, "valor": "290"}]).json["id"]
    trocar(w, vid, 1), trocar(w, vid, 2)
    # 290/3 não é exato: as partes somam o que foi pago.
    assert str(w.um("SELECT sum(valor) FROM credito_cliente_movimento")) == "290.00" and w.estoque() == (10, 0)
    trocar(w, vid, 1)
    assert w.um("SELECT count(*) FROM devolucao") == 2
    r = w.venda(cliente_id=c, itens=[{"variacao_id": w.m, "quantidade": 3}], total="300.00", pagamentos=[{"forma_id": 6, "valor": "290"}, {"forma_id": 1, "valor": "10"}])
    assert r.status_code == 200, r.json
    assert w.venda(cliente_id=c, pagamentos=[{"forma_id": 6, "valor": "100"}]).status_code == 400
    assert w.gil.get("/relatorios/produtos").status_code == 200


def test_troca_de_venda_avulsa_e_defeito(w):
    vid = w.venda().json["id"]
    trocar(w, vid, 1)
    assert w.um("SELECT count(*) FROM devolucao") == 0
    trocar(w, vid, 1, cliente_nome="Maria", cliente_celular="(82) 98888-7777", defeito="1")
    assert w.um("SELECT sum(valor) FROM credito_cliente_movimento") == 100 and w.estoque() == (9, 0)


def test_reembolso_so_gerente(w):
    vid = w.venda(pagamentos=[{"forma_id": 1, "valor": "100"}]).json["id"]
    trocar(w, vid, 1, destino="reembolso", forma_id=1)
    assert w.um("SELECT count(*) FROM devolucao") == 0
    trocar(w, vid, 1, w.gil, destino="reembolso", forma_id=1)
    assert w.um("SELECT sum(valor) FROM caixa_movimento WHERE tipo='estorno'") == 100
    assert w.form(w.gil, f"/vendas/{vid}/cancelar", motivo="x") and w.um("SELECT situacao FROM venda") == "concluida"


def test_crediario(w):
    c = w.cliente(250)
    pag = [{"forma_id": 7, "valor": "200", "parcelas": 3}]
    dois = [{"variacao_id": w.p, "quantidade": 2}]
    assert w.venda(cliente_id=c, itens=dois, total="200.00", pagamentos=pag).status_code == 400          # desligado
    w.sql("UPDATE forma_pagamento SET ativa=true WHERE id=7")
    vid = w.venda(cliente_id=c, itens=dois, total="200.00", pagamentos=pag).json["id"]
    assert [str(x[0]) for x in w.sql("SELECT valor FROM conta_receber ORDER BY parcela")] == ["66.67", "66.67", "66.66"]
    assert "limite" in w.venda(cliente_id=c, pagamentos=[{"forma_id": 7, "valor": "100"}]).json["erro"]
    k = str(uuid.uuid4())
    for _ in range(2):
        w.form(w.vera, "/clientes/receber/1", valor="66,67", forma_id=1, chave=k, cliente_id=c)
    assert w.um("SELECT count(*) FROM recebimento") == 1
    w.form(w.vera, "/clientes/receber/1", valor="1,00", forma_id=1, chave=str(uuid.uuid4()))
    assert w.um("SELECT count(*) FROM recebimento") == 1
    # Devolver uma peça abate da dívida (última parcela primeiro) e não vira vale.
    trocar(w, vid, 1)
    assert w.um("SELECT sum(abatido) FROM conta_receber") == 100 and w.um("SELECT count(*) FROM credito_cliente_movimento") == 0
    assert w.vera.get(f"/clientes/{c}").status_code == 200 and w.vera.get("/crediario").status_code == 200


def test_caixa_dia_completo(w):
    w.venda(pagamentos=[{"forma_id": 1, "valor": "100", "recebido": "200"}])
    w.venda()
    w.form(w.vera, "/caixa/1/movimentar", tipo="sangria", valor="80", motivo="cofre")
    w.form(w.vera, "/caixa/1/movimentar", tipo="sangria", valor="500", motivo="demais")
    assert w.um("SELECT count(*) FROM caixa_movimento") == 1
    w.form(w.vera, "/caixa/abrir", caixa_id=1, valor="0")
    assert w.um("SELECT count(*) FROM caixa_sessao") == 1
    w.form(w.vera, "/caixa/1/fechar", contado="65,00")
    assert w.sql("SELECT valor_esperado, diferenca FROM caixa_sessao")[0] == (70, -5)
    assert w.gil.get("/caixa/1").status_code == 200


def test_dia_da_loja_nao_o_de_londres(w):
    w.venda()
    w.sql("UPDATE venda SET concluida_em='2026-12-30 01:17:34+00', criado_em='2026-12-30 01:17:34+00'")
    assert "29/12/2026 22:17" in w.vera.get("/vendas/1/recibo").text
    t = w.gil.get("/relatorios?de=2026-12-29&ate=2026-12-29").text
    assert "R$ 100,00" in t
    assert "22h" in w.gil.get("/relatorios/horas?de=2026-12-29&ate=2026-12-29").text


def test_entrega(w):
    vid = w.venda(entrega={"endereco": "Rua A, 1", "taxa": "8"}, total="108.00", pagamentos=[{"forma_id": 2, "valor": "108"}]).json["id"]
    w.form(w.vera, f"/vendas/{vid}/entrega", situacao="entregue")
    assert w.um("SELECT situacao FROM entrega") == "entregue"


def test_entradas_malucas_nao_quebram(w):
    for corpo in ({}, {"tipo": "venda"}, {"tipo": "venda", "chave": "x"}, [], {"tipo": "venda", "chave": str(uuid.uuid4()), "itens": "abc"},
                  {"tipo": "venda", "chave": str(uuid.uuid4()), "itens": [1, 2]}, {"tipo": "venda", "chave": str(uuid.uuid4()), "itens": [{"variacao_id": "1;drop", "quantidade": 1}]},
                  {"tipo": "venda", "chave": str(uuid.uuid4()), "itens": [{"variacao_id": w.p, "quantidade": -1}]}):
        assert w.vera.post("/api/vendas", json=corpo, headers=ORIGEM).status_code == 400, corpo
    assert w.venda(pagamentos=["x"]).status_code == 400 and w.venda(pagamentos=[{"forma_id": 2, "valor": "NaN"}]).status_code == 400
    assert w.vera.get("/api/produtos?q=%25&categoria=x").status_code == 400
