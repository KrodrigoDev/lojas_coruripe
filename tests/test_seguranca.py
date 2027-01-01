import time

import pytest
from conftest import ORIGEM, SENHA

from app.seguranca import PERMISSAO


def test_toda_rota_tem_permissao(app):
    assert {r.endpoint for r in app.url_map.iter_rules()} == set(PERMISSAO)


def test_sem_sessao(w):
    c = w.app.test_client()
    assert c.get("/api/produtos").status_code == 401
    assert c.post("/api/vendas", json={}, headers=ORIGEM).status_code == 401
    assert "/entrar" in c.get("/relatorios").location
    assert c.get("/saude").json == {"situacao": "ok"}


def test_vendedor_nao_acessa_gestao(w):
    for u in ("/relatorios", "/compras", "/contas", "/produtos/novo", "/admin/usuarios", "/admin/auditoria", "/estoque/transferencias"):
        assert w.vera.get(u).status_code == 403, u
    assert w.form(w.vera, f"/estoque/{w.p}/ajustar", novo=99, motivo="x").status_code == 403
    assert w.gil.get("/admin/usuarios").status_code == 403
    assert w.um("SELECT count(*) FROM auditoria WHERE acao='ACESSO_NEGADO'") >= 9
    assert w.estoque() == (10, 0)


def test_vendedor_nao_ve_custo(w):
    assert "Custo" not in w.vera.get("/produtos/1").text
    assert "custo" not in w.vera.get("/api/produtos").text


def test_origem_de_outro_site(w):
    assert w.vera.post("/sair", headers={"Origin": "https://mal.com"}).status_code == 403
    assert w.vera.post("/sair").status_code == 403
    assert w.vera.get("/vender").status_code == 200


def test_bloqueio_por_email_e_mesma_mensagem(w):
    c = w.app.test_client()
    a = c.post("/entrar", data={"email": "vera@loja.com", "senha": "errada"}, headers=ORIGEM)
    b = c.post("/entrar", data={"email": "ninguem@loja.com", "senha": "errada"}, headers=ORIGEM)
    assert "E-mail ou senha inválidos." in a.text and "E-mail ou senha inválidos." in b.text
    for _ in range(4):
        c.post("/entrar", data={"email": "vera@loja.com", "senha": "errada"}, headers=ORIGEM)
    r = c.post("/entrar", data={"email": "vera@loja.com", "senha": SENHA}, headers=ORIGEM)
    assert "Espere 15 minutos" in r.text


def test_sair_derruba_cookie_copiado(w):
    copia = w.app.test_client()
    copia.set_cookie("erp_sessao", w.vera.get_cookie("erp_sessao").value)
    assert copia.get("/vender").status_code == 200
    w.form(w.vera, "/sair")
    assert copia.get("/vender").status_code == 302


def test_sessao_vence_e_desativado_sai(w):
    with w.gil.session_transaction() as s:
        s["em"] = int(time.time()) - 13 * 3600
    assert "/entrar" in w.gil.get("/vender").location
    w.form(w.ana, "/admin/usuarios/3", nome="Vera", perfil="vendedor", lojas="1")
    assert "/entrar" in w.vera.get("/vender").location


def test_convite_uma_vez_so(w):
    r = w.form(w.ana, "/admin/usuarios", nome="Novo", email="NOVO@loja.com", perfil="vendedor", lojas="1")
    link = r.text.split('value="http://localhost')[1].split('"')[0]
    c = w.app.test_client()
    assert w.form(c, link, nova="curta1", repetir="curta1").status_code == 302
    assert w.um("SELECT senha_hash FROM usuario WHERE email='novo@loja.com'") is None
    w.form(c, link, nova="OutraSenha99", repetir="OutraSenha99")
    assert c.get(link).status_code == 404
    assert w.entrar("novo", "OutraSenha99").get("/vender").status_code == 200


def test_ultimo_admin_protegido(w):
    w.form(w.ana, "/admin/usuarios/1", nome="Ana", perfil="vendedor", lojas="1", ativo="1")
    assert w.um("SELECT perfil FROM usuario WHERE id=1") == "admin"


def test_senha_provisoria_obriga_troca(w):
    w.sql("UPDATE usuario SET trocar_senha=true WHERE id=3")
    assert w.vera.get("/vender").location.endswith("/senha")
    w.form(w.vera, "/senha", atual=SENHA, nova="NovaSenha456", repetir="NovaSenha456")
    assert w.vera.get("/vender").status_code == 200


def test_loja_dos_outros(w):
    w.form(w.vera, "/loja", loja_id=2)
    assert w.vera.get("/caixa").status_code == 200
    w.sql("INSERT INTO venda (loja_id,tipo,numero,cliente_id,vendedor_id,criado_por,chave_unica) VALUES (2,'pedido',1,NULL,1,1,gen_random_uuid())")
    assert w.vera.get("/vendas/1").status_code == 404
    assert w.gil.get("/vendas/1").status_code == 200


def test_cabecalhos(w):
    h = w.vera.get("/vender").headers
    assert "script-src 'self';" in h["Content-Security-Policy"] and "unsafe" not in h["Content-Security-Policy"]
    assert h["X-Frame-Options"] == "DENY" and h["Cache-Control"] == "no-store" and "Cookie" in h["Vary"]


@pytest.mark.parametrize("destino", ["//mal.com", "https://mal.com", "/\\mal.com"])
def test_redirecionamento_so_interno(w, destino):
    r = w.app.test_client().post("/entrar", data={"email": "ana@loja.com", "senha": SENHA, "proximo": destino}, headers=ORIGEM)
    assert r.location == "/"


def test_exportacao_sem_formula(w):
    w.sql("UPDATE usuario SET nome='=HYPERLINK(1)' WHERE id=3")
    w.venda()
    t = w.gil.get("/relatorios/comissao?exportar=1").text
    assert "'=HYPERLINK(1)" in t
    assert w.vera.get("/vendas?exportar=1").status_code == 302


def test_texto_do_usuario_nao_vira_html(w):
    w.sql("UPDATE produto SET nome='</script><script>alert(1)</script>'")
    w.sql("INSERT INTO categoria (nome) VALUES ('</script><b>x')")
    for u in ("/vender", "/produtos", "/produtos/1", "/estoque"):
        assert "<script>alert" not in w.gil.get(u).text and "</script><b>" not in w.gil.get(u).text


def test_captcha_liberado_so_quando_configurado(w):
    w.app.config["TURNSTILE_SITE_KEY"] = ""
    r = w.app.test_client().get("/entrar")
    assert "cf-turnstile" not in r.text and "cloudflare" not in r.headers["Content-Security-Policy"]
    w.app.config["TURNSTILE_SITE_KEY"] = "chave"
    try:
        r = w.app.test_client().get("/entrar")
        assert 'data-size="flexible"' in r.text and "frame-src 'self' https://challenges.cloudflare.com" in r.headers["Content-Security-Policy"]
    finally:
        w.app.config["TURNSTILE_SITE_KEY"] = ""


def test_nome_do_sistema_vem_da_configuracao(w):
    r = w.app.test_client().get("/entrar").text
    assert "<h1>Cabide</h1>" in r and "Entrar · Cabide</title>" in r and "Coruripe" not in r
