from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for

from .. import db, seguranca
from ..util import ErroNegocio, ler_id

bp = Blueprint("acesso", __name__)


@bp.route("/entrar", methods=["GET", "POST"])
def entrar():
    if g.usuario and request.method == "GET":
        return redirect(url_for("vendas.inicio"))
    proximo, email = request.values.get("proximo", ""), request.form.get("email", "")
    if request.method == "POST":
        try:
            if not seguranca.captcha_ok(request.form.get("cf-turnstile-response")):
                raise ErroNegocio("Confirme que você não é um robô.")
            u = seguranca.conferir_credencial(email, request.form.get("senha"))
            seguranca.abrir_sessao(u)
            seguranca.auditar("LOGIN", login=u["email"])
            return redirect(seguranca.proximo_seguro(proximo))
        except ErroNegocio as e:
            flash(str(e), "erro")
    return render_template("acesso/entrar.html", proximo=proximo, email=email,
                           turnstile=current_app.config["TURNSTILE_SITE_KEY"])


@bp.post("/sair")
def sair():
    with db.tx():
        db.executar("UPDATE usuario SET sessao_versao = sessao_versao + 1 WHERE id = :u", u=g.usuario["id"])
    seguranca.auditar("SAIDA")
    session.clear()
    return redirect(url_for("acesso.entrar"))


def _duas_senhas():
    if request.form.get("nova") != request.form.get("repetir"):
        raise ErroNegocio("As duas senhas novas não são iguais.")
    return request.form.get("nova")


@bp.route("/senha", methods=["GET", "POST"])
def trocar_senha():
    if request.method == "POST":
        nova = _duas_senhas()
        seguranca.conferir_credencial(g.usuario["email"], request.form.get("atual"))
        if nova == request.form.get("atual"):
            raise ErroNegocio("A senha nova precisa ser diferente da atual.")
        with db.tx():
            versao = seguranca.definir_senha(g.usuario["id"], nova, g.usuario["email"])
        session["versao"] = versao
        seguranca.auditar("SENHA_DEFINIDA")
        flash("Senha trocada. Os outros aparelhos foram desconectados.", "ok")
        return redirect(url_for("vendas.inicio"))
    return render_template("acesso/senha.html", obrigatoria=g.usuario["trocar_senha"])


@bp.route("/convite/<token>", methods=["GET", "POST"])
def definir_senha(token):
    t = db.um("SELECT t.id, t.usuario_id, u.email, u.nome FROM token_acesso t JOIN usuario u ON u.id = t.usuario_id"
              " WHERE t.token_hash = :h AND t.usado_em IS NULL AND t.expira_em > now() AND u.ativo", h=seguranca.hash_token(token))
    if not t:
        return render_template("erro.html", frase="Este link já foi usado ou venceu. Peça outro ao administrador.", codigo=404), 404
    if request.method == "POST":
        nova = _duas_senhas()
        with db.tx():
            if not db.executar("UPDATE token_acesso SET usado_em = now() WHERE id = :t AND usado_em IS NULL", t=t["id"]).rowcount:
                raise ErroNegocio("Este link já foi usado.")
            seguranca.definir_senha(t["usuario_id"], nova, t["email"])
        session.clear()
        seguranca.auditar("SENHA_DEFINIDA", login=t["email"])
        flash("Senha criada. Agora é só entrar.", "ok")
        return redirect(url_for("acesso.entrar"))
    return render_template("acesso/convite.html", t=t)


@bp.route("/loja", methods=["GET", "POST"])
def escolher_loja():
    if request.method == "POST":
        lid = ler_id(request.form.get("loja_id"), "a loja")
        if not any(x["id"] == lid for x in g.lojas):
            raise ErroNegocio("Escolha uma das suas lojas.")
        session["loja"] = lid
        return redirect(url_for("vendas.inicio"))
    return render_template("acesso/loja.html")
