"""Acesso ao banco. Todo SQL usa parâmetros (:nome)."""
from contextlib import contextmanager

from flask import current_app, g
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from .util import ErroNegocio

# Restrição do banco -> frase que a pessoa entende.
MENSAGENS = {
    "estoque_nao_negativo": "Não há peças suficientes no estoque. Confira a quantidade.",
    "reserva_respeitada": "Essas peças estão separadas para um pedido.",
    "uma_sessao_aberta": "Este caixa já está aberto.",
    "produto_variacao_sku_key": "Já existe uma etiqueta com esse código.",
    "produto_variacao_ean_key": "Esse código de barras já está em outra peça.",
    "produto_codigo_key": "Já existe um produto com esse código.",
    "cliente_cpf_cnpj_key": "Já existe um cliente com esse CPF/CNPJ.",
    "fornecedor_cnpj_cpf_key": "Já existe um fornecedor com esse CNPJ/CPF.",
    "caixa_nome": "Esta loja já tem um caixa com esse nome.",
    "uma_mensalidade_por_mes": "Esta loja já tem mensalidade nesse mês.",
    "usuario_email_key": "Já existe um usuário com esse e-mail.",
    "loja_nome_key": "Já existe uma loja com esse nome.",
    "loja_cnpj_key": "Já existe uma loja com esse CNPJ.",
}


def iniciar(app):
    app.extensions["engine"] = create_engine(
        app.config["DATABASE_URL"], pool_pre_ping=True, pool_size=5, max_overflow=10,
        connect_args={"options": "-c search_path=erp -c statement_timeout=15000 -c timezone=UTC"},
    )

    @app.teardown_appcontext
    def fechar(_erro):
        con = g.pop("con", None)
        if con is not None:
            con.close()          # o que não foi confirmado é desfeito


def conexao():
    if "con" not in g:
        g.con = current_app.extensions["engine"].connect()
    return g.con


def executar(sql, **p):
    return conexao().execute(text(sql), p)


def todos(sql, **p):
    return [dict(r) for r in executar(sql, **p).mappings()]


def um(sql, **p):
    linha = executar(sql, **p).mappings().first()
    return dict(linha) if linha else None


def valor(sql, **p):
    return executar(sql, **p).scalar()


def traduzir(erro):
    diag = getattr(erro.orig, "diag", None)
    if diag is None:
        return None
    if diag.constraint_name in MENSAGENS:
        return MENSAGENS[diag.constraint_name]
    if diag.sqlstate == "P0001":                      # RAISE dos nossos gatilhos
        frase = diag.message_primary or ""
        return frase[:1].upper() + frase[1:] + "."
    if diag.sqlstate == "23505":
        return "Esse registro já existe."
    if diag.sqlstate == "23503":
        return "Uma das opções escolhidas não existe mais. Atualize a página."
    if diag.sqlstate in ("22003", "23514"):
        return "Algum valor está fora do permitido. Confira os campos."
    if diag.sqlstate in ("40P01", "40001"):
        return "Outra pessoa gravou ao mesmo tempo. Tente de novo."
    return None


@contextmanager
def tx():
    """Grava tudo ou nada. Erro de regra do banco vira ErroNegocio."""
    con = conexao()
    try:
        yield con
        con.commit()
    except DBAPIError as erro:
        con.rollback()
        frase = traduzir(erro)
        if frase:
            raise ErroNegocio(frase) from erro
        raise
    except BaseException:
        con.rollback()
        raise
