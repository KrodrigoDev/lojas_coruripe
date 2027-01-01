"""Cabide, ERP para lojas de roupa."""
import logging

from flask import Flask, g, jsonify, render_template
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import config, db, seguranca, util


def create_app(extra=None):
    logging.basicConfig(level=logging.INFO)
    app = Flask(__name__)
    app.config.update(config.carregar())
    app.config.update(extra or {})
    if app.config["ATRAS_DE_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    db.iniciar(app)

    from .rotas import acerto, acesso, admin, ajuda, caixa, clientes, compras, estoque, financeiro, mensalidades, produtos, relatorios, vendas
    for m in (acerto, acesso, admin, ajuda, caixa, clientes, compras, estoque, financeiro, mensalidades, produtos, relatorios, vendas):
        app.register_blueprint(m.bp)

    @app.get("/saude")
    def saude():
        try:
            db.valor("SELECT 1")
            return jsonify(situacao="ok")
        except Exception:
            app.logger.exception("banco fora do ar")
            return jsonify(situacao="sem banco"), 503

    from .servicos.mensalidades import aviso
    app.before_request(seguranca.antes)
    app.after_request(seguranca.depois)
    for nome in ("brl", "numero", "pct", "dh", "hora", "dia", "negrito"):
        app.add_template_filter(getattr(util, nome))
    app.jinja_env.globals.update(pode=seguranca.pode, hoje=util.hoje, aviso_mensalidade=aviso, sistema=app.config["NOME_SISTEMA"])
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True

    app.register_error_handler(util.ErroNegocio, seguranca.erro_na_tela)

    @app.errorhandler(Exception)
    def falha(e):
        codigo = e.code if isinstance(e, HTTPException) else 500
        if codigo is not None and codigo < 400:
            return e
        if codigo == 500:
            app.logger.exception("erro interno")
            seguranca.auditar("ERRO_INTERNO", detalhe={"tipo": type(e).__name__})
        frase = {403: "Você não tem acesso a esta área.", 404: "Esta página não existe.",
                 413: "O arquivo é grande demais. Use uma foto de até 8 MB."}.get(
                     codigo, "Algo deu errado. Tente de novo em instantes.")
        if seguranca.quer_json():
            return jsonify(erro=frase), codigo
        g.setdefault("usuario", None)
        g.setdefault("loja", None)
        g.setdefault("lojas", [])
        return render_template("erro.html", frase=frase, codigo=codigo), codigo

    return app
