from datetime import timedelta

import pytest
from conftest import ORIGEM

from app.util import hoje


@pytest.fixture
def h(app):
    with app.app_context():
        return hoje()


def gerar(w, h, c=None, lojas=((1, "150,00"), (2, "90,50")), dias=5):
    d = {"mes": h.replace(day=1), "lojas": [str(x[0]) for x in lojas]}
    for lid, v in lojas:
        d |= {f"valor_{lid}": v, f"vence_{lid}": str(h + timedelta(dias + lid))}
    return w.form(c or w.ana, "/mensalidades", **d)


def pix(w, c=None):
    return w.form(c or w.ana, "/mensalidades/pix", pix_chave="kaua@exemplo.com", pix_nome="Kauã", contato="82 99999-0000")


def vencer(w, loja=1):
    w.sql("UPDATE mensalidade SET vencimento = CURRENT_DATE - 3 WHERE loja_id = :l", l=loja)


def outro_admin(w):
    w.sql("INSERT INTO usuario (nome, email, perfil, senha_hash, trocar_senha) SELECT 'Dora','dora@loja.com','admin',senha_hash,false FROM usuario WHERE id = 1")
    c = w.entrar("dora")
    c.post("/loja", data={"loja_id": 1}, headers=ORIGEM)
    return c


def test_cada_loja_com_seu_valor_e_data(w, h):
    gerar(w, h)
    assert w.um("SELECT count(*) FROM mensalidade") == 0                 # sem chave Pix não gera
    assert w.form(w.ana, "/mensalidades/pix", pix_chave="123", pix_nome="K").status_code == 302
    assert w.um("SELECT count(*) FROM cobranca") == 0
    pix(w)
    gerar(w, h)
    assert [(str(v), d) for v, d in w.sql("SELECT valor, vencimento FROM mensalidade ORDER BY loja_id")] == [("150.00", h + timedelta(6)), ("90.50", h + timedelta(7))]
    gerar(w, h)                                                           # o mesmo mês não repete
    assert w.um("SELECT count(*) FROM mensalidade") == 2
    gerar(w, h, dias=-20)
    assert w.ana.get("/mensalidades").status_code == 200


def test_so_o_principal_cobra(w, h):
    dora = outro_admin(w)
    for c in (w.vera, w.gil, dora):
        assert c.get("/mensalidades").status_code == 403
        assert pix(w, c).status_code == 403 and gerar(w, h, c).status_code == 403
        assert w.form(c, "/mensalidades/lojas/1/bloquear").status_code == 403
    assert "Gerar mensalidade" in w.ana.get("/mais").text and "Gerar mensalidade" not in dora.get("/mais").text


def test_outro_admin_nao_toma_a_conta_do_principal(w):
    dora = outro_admin(w)
    antes = w.sql("SELECT perfil, ativo, principal, sessao_versao FROM usuario WHERE id = 1")
    w.form(dora, "/admin/usuarios/1", nome="X", perfil="vendedor", lojas="1", desconto_max_pct="0")
    r = dora.post("/admin/usuarios/1/link", headers=ORIGEM)
    assert "/convite/" not in r.text and w.um("SELECT count(*) FROM token_acesso") == 0
    assert w.sql("SELECT perfil, ativo, principal, sessao_versao FROM usuario WHERE id = 1") == antes


def test_loja_ve_aviso_e_pix(w, h):
    pix(w)
    gerar(w, h, dias=2)
    assert "kaua@exemplo.com" in w.gil.get("/mensalidades/loja").text
    assert "Ver a chave Pix" in w.gil.get("/caixa").text and "Ver a chave Pix" not in w.vera.get("/caixa").text
    assert "90,50" not in w.gil.get("/mensalidades/loja").text            # valor da outra loja não aparece
    assert w.vera.get("/mensalidades/loja").status_code == 403


def test_bloqueio_e_liberacao(w, h):
    pix(w)
    gerar(w, h)
    w.form(w.ana, "/mensalidades/lojas/1/bloquear")
    assert w.um("SELECT bloqueada_em IS NULL FROM loja WHERE id = 1")     # nada venceu
    vencer(w)
    w.form(w.ana, "/mensalidades/lojas/1/bloquear")
    dora = outro_admin(w)
    for u in ("/", "/vender", "/caixa", "/produtos", "/ajuda", "/mais"):
        r = w.vera.get(u)
        assert r.status_code == 403 and "bloqueado" in r.text and "kaua@exemplo.com" not in r.text
    assert w.venda().status_code == 403 and w.vera.get("/api/produtos").json["erro"].startswith("O acesso")
    for c in (w.gil, dora):
        r = c.get("/relatorios")
        assert r.status_code == 403 and "kaua@exemplo.com" in r.text and "150,00" in r.text
    for u in ("/admin/usuarios", "/admin/lojas"):
        assert dora.get(u).status_code == 403
    novo = w.entrar("dora")                                               # sem escolher loja também não passa
    assert novo.get("/admin/usuarios").location.endswith("/loja")
    assert w.ana.get("/vendas").status_code == 200                        # o principal continua entrando
    w.gil.post("/loja", data={"loja_id": 2}, headers=ORIGEM)              # a outra loja segue normal
    assert w.gil.get("/vendas").status_code == 200
    mid = w.um("SELECT id FROM mensalidade WHERE loja_id = 1")
    w.form(w.ana, f"/mensalidades/{mid}/pago", pago_em=str(h + timedelta(2)))
    assert w.um("SELECT pago_em IS NULL FROM mensalidade WHERE id = :m", m=mid)
    w.form(w.ana, f"/mensalidades/{mid}/pago", pago_em=str(h))
    assert w.vera.get("/vendas").status_code == 200 and w.venda().status_code == 200
    w.form(w.ana, f"/mensalidades/{mid}/desfazer")
    assert w.um("SELECT pago_em IS NULL FROM mensalidade WHERE id = :m", m=mid)


def test_paga_uma_de_duas_continua_bloqueada(w, h):
    pix(w)
    gerar(w, h, lojas=((1, "100"),))
    w.sql("INSERT INTO mensalidade (loja_id, referencia, valor, vencimento, criado_por) VALUES (1,'2020-01-01',100,'2020-01-10',1)")
    vencer(w)
    w.form(w.ana, "/mensalidades/lojas/1/bloquear")
    a, b = (x[0] for x in w.sql("SELECT id FROM mensalidade ORDER BY id"))
    w.form(w.ana, f"/mensalidades/{a}/pago", pago_em=str(h))
    assert w.vera.get("/vendas").status_code == 403
    w.form(w.ana, f"/mensalidades/{b}/cancelar")
    assert w.vera.get("/vendas").status_code == 200


def test_liberar_a_mao(w, h):
    pix(w)
    gerar(w, h)
    vencer(w)
    w.form(w.ana, "/mensalidades/lojas/1/bloquear")
    w.form(w.ana, "/mensalidades/lojas/1/liberar")
    assert w.vera.get("/vendas").status_code == 200


# --- apagar caixa --------------------------------------------------------------
SIM = {"certeza": "1", "motivo": "Teste"}


def test_apagar_caixa_com_vendas(w):
    w.venda()
    w.venda(pagamentos=[{"forma_id": 1, "valor": "100.00"}])
    assert w.estoque()[0] == 8
    for c in (w.vera, w.gil):
        assert w.form(c, "/caixa/1/apagar", **SIM).status_code == 403
    w.form(w.ana, "/caixa/1/apagar", motivo="Teste")                      # sem confirmar não apaga
    assert w.estoque()[0] == 8
    assert "2 vendas serão canceladas" in w.ana.get("/caixa").text
    w.form(w.ana, "/caixa/1/apagar", **SIM)
    assert w.estoque()[0] == 10
    assert w.um("SELECT count(*) FROM venda WHERE situacao = 'cancelada'") == 2
    assert w.ana.get("/caixa/1").status_code == 404
    assert w.venda().status_code == 400                                   # o caixa apagado não recebe venda
    w.form(w.vera, "/caixa/abrir", caixa_id=1, valor="0")
    assert w.venda().status_code == 200
    assert w.um("SELECT count(*) FROM auditoria WHERE acao = 'CAIXA_APAGADO'") == 1


def test_apagar_caixa_fechado(w):
    w.venda(pagamentos=[{"forma_id": 1, "valor": "100.00"}])
    w.form(w.vera, "/caixa/1/fechar", contado="150")
    w.form(w.ana, "/caixa/1/apagar", **SIM)
    assert w.estoque()[0] == 10 and "Fechamentos" not in w.ana.get("/caixa").text


def test_nao_apaga_caixa_com_dinheiro_de_fora(w):
    w.venda(pagamentos=[{"forma_id": 1, "valor": "100.00"}])
    w.form(w.vera, "/caixa/1/fechar", contado="150")
    w.form(w.vera, "/caixa/abrir", caixa_id=1, valor="200")
    w.form(w.gil, "/vendas/1/cancelar", motivo="erro")                    # estorno cai no caixa 2
    w.form(w.ana, "/caixa/2/apagar", **SIM)
    assert w.um("SELECT apagado_em IS NULL FROM caixa_sessao WHERE id = 2")
    w.form(w.ana, "/caixa/1/apagar", **SIM)
    assert w.um("SELECT apagado_em IS NOT NULL FROM caixa_sessao WHERE id = 1")


def test_nao_apaga_caixa_com_troca(w):
    cid = w.cliente()
    w.venda(cliente_id=cid)
    w.sql("INSERT INTO devolucao (loja_id, numero, venda_id, cliente_id, destino, motivo, usuario_id, chave_unica) VALUES (1,1,1,:c,'credito_loja','x',1,gen_random_uuid())", c=cid)
    w.form(w.ana, "/caixa/1/apagar", **SIM)
    assert w.um("SELECT apagado_em IS NULL FROM caixa_sessao") and w.um("SELECT situacao FROM venda") == "concluida"


def test_apagar_o_caixa_inteiro(w):
    w.venda()
    w.form(w.ana, "/admin/caixas/1/apagar", **SIM)
    assert w.um("SELECT apagado_em IS NULL FROM caixa WHERE id = 1")      # é o único da loja
    w.form(w.ana, "/admin/lojas/1/caixas", nome="Caixa 2")
    assert w.form(w.gil, "/admin/caixas/1/apagar", **SIM).status_code == 403
    w.form(w.ana, "/admin/caixas/1/apagar", **SIM)
    assert w.estoque()[0] == 10 and w.um("SELECT apagado_em IS NOT NULL FROM caixa WHERE id = 1")
    w.form(w.vera, "/caixa/abrir", caixa_id=1, valor="0")
    assert w.um("SELECT count(*) FROM caixa_sessao WHERE apagado_em IS NULL") == 0
    w.form(w.ana, "/admin/lojas/1/caixas", nome="Caixa 1")                # o nome volta a ficar livre
    assert w.um("SELECT count(*) FROM caixa WHERE nome = 'Caixa 1' AND loja_id = 1 AND apagado_em IS NULL") == 1
