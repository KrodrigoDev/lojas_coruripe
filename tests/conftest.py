"""Os testes usam um banco só deles: TEST_DATABASE_URL. O schema erp desse banco é apagado."""
import os
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, text

URL = os.getenv("TEST_DATABASE_URL", "")
if not URL:
    pytest.exit("Defina TEST_DATABASE_URL com um banco só para testes (o schema erp dele é apagado).", 2)
os.environ.update(DATABASE_URL=URL, SECRET_KEY="t" * 40, ATRAS_DE_PROXY="0", ATRAS_DO_CLOUDFLARE="0", COOKIE_SEGURO="0",
                  TURNSTILE_SITE_KEY="", TURNSTILE_SECRET="", SMTP_HOST="")

from werkzeug.security import generate_password_hash  # noqa: E402

from app import create_app  # noqa: E402
from app.config import url_do_banco  # noqa: E402

SENHA = "SenhaForte123"
HASH = generate_password_hash(SENHA)
ORIGEM = {"Origin": "http://localhost"}


@pytest.fixture
def app():
    e = create_engine(url_do_banco())
    with e.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS erp CASCADE"))
    e.dispose()
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, capture_output=True)
    a = create_app()
    yield a
    a.extensions["engine"].dispose()


class Mundo:
    """Duas lojas, três pessoas e uma camisa em P e M."""

    def __init__(self, app):
        self.app = app
        self.sql("INSERT INTO loja (nome, comissao_pct) VALUES ('Centro',5),('Praia',0)")
        self.sql("INSERT INTO caixa (loja_id, nome) VALUES (1,'Caixa 1'),(2,'Caixa 1')")
        for n, p, d in (("ana", "admin", 100), ("gil", "gerente", 30), ("vera", "vendedor", 10)):
            self.sql("INSERT INTO usuario (nome, email, perfil, desconto_max_pct, senha_hash, trocar_senha) VALUES (:n,:e,:p,:d,:h,false)",
                     n=n.title(), e=f"{n}@loja.com", p=p, d=d, h=HASH)
        self.sql("UPDATE usuario SET principal = true WHERE id = 1")      # como o criar_admin faz
        self.sql("INSERT INTO usuario_loja VALUES (2,1),(2,2),(3,1)")
        self.ana, self.gil, self.vera = (self.entrar(x) for x in ("ana", "gil", "vera"))
        for c in (self.ana, self.gil):
            c.post("/loja", data={"loja_id": 1}, headers=ORIGEM)
        r = self.form(self.gil, "/produtos/novo", nome="Camisa Polo", preco_venda="100,00", custo="50", cor="1", tamanho=["2", "3"], qtd_1_2="10", qtd_1_3="3")
        assert r.status_code == 302, r.data
        self.p, self.m = (x[0] for x in self.sql("SELECT id FROM produto_variacao ORDER BY id"))
        self.form(self.vera, "/caixa/abrir", caixa_id=1, valor="50,00")

    def sql(self, q, **p):
        with self.app.extensions["engine"].begin() as c:
            r = c.execute(text(q), p)
            return r.fetchall() if r.returns_rows else r.rowcount

    def um(self, q, **p):
        return self.sql(q, **p)[0][0]

    def entrar(self, nome, senha=SENHA):
        c = self.app.test_client()
        c.post("/entrar", data={"email": f"{nome}@loja.com", "senha": senha}, headers=ORIGEM)
        return c

    def form(self, c, url, **d):
        if url == "/produtos/novo":
            d.setdefault("categoria_id", self.um("SELECT id FROM categoria WHERE nome = 'Camisa polo'"))
        return c.post(url, data=d, headers=ORIGEM)

    def venda(self, c=None, itens=None, pagamentos=None, total="100.00", tipo="venda", **extra):
        corpo = {"tipo": tipo, "chave": str(uuid.uuid4()), "itens": itens or [{"variacao_id": self.p, "quantidade": 1}],
                 "total": total, "vendedor_id": 3, "pagamentos": pagamentos if pagamentos is not None else [{"forma_id": 2, "valor": total}], **extra}
        return (c or self.vera).post("/api/vendas", json=corpo, headers=ORIGEM)

    def estoque(self, v=None, loja=1):
        r = self.sql("SELECT quantidade, reservado FROM estoque_saldo WHERE variacao_id=:v AND loja_id=:l", v=v or self.p, l=loja)
        return tuple(r[0]) if r else (0, 0)

    def cliente(self, limite=0):
        return self.um("INSERT INTO cliente (nome, celular, limite_crediario) VALUES ('José','82999990000',:l) RETURNING id", l=limite)


@pytest.fixture
def w(app):
    return Mundo(app)
