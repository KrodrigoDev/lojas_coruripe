from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db, seguranca
from ..servicos import caixa
from ..util import ErroNegocio, brl, ler_decimal, ler_id, ler_texto

bp = Blueprint("caixa", __name__, url_prefix="/caixa")
UM = ler_decimal("0,01")


@bp.get("")
def inicio():
    abertos = caixa.abertos(g.loja["id"])
    for s in abertos:
        s["r"] = caixa.resumo(s["id"])
        s["vendas"] = caixa.vendas_de(s["id"])
        s["movimentos"] = db.todos("SELECT m.*, u.nome usuario FROM caixa_movimento m JOIN usuario u ON u.id = m.usuario_id"
                                   " WHERE m.sessao_id = :s ORDER BY m.id DESC", s=s["id"])
    livres = db.todos("SELECT c.* FROM caixa c WHERE c.loja_id = :l AND c.apagado_em IS NULL AND NOT EXISTS (SELECT 1 FROM caixa_sessao s WHERE s.caixa_id = c.id"
                      " AND s.fechado_em IS NULL AND s.apagado_em IS NULL) ORDER BY c.nome", l=g.loja["id"])
    fechados = db.todos("SELECT s.*, c.nome caixa, u.nome fechado_por_nome FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id"
                        " JOIN usuario u ON u.id = s.fechado_por WHERE c.loja_id = :l AND s.apagado_em IS NULL ORDER BY s.fechado_em DESC LIMIT 30",
                        l=g.loja["id"]) if seguranca.pode("gerente") else []
    return render_template("caixa/inicio.html", abertos=abertos, livres=livres, fechados=fechados)


@bp.post("/abrir")
def abrir():
    sid = caixa.abrir(ler_id(request.form.get("caixa_id"), "o caixa"), ler_decimal(request.form.get("valor"), "o valor de abertura", vazio=ler_decimal("0")))
    seguranca.auditar("CAIXA_ABERTO", "caixa_sessao", sid)
    flash("Caixa aberto. Boas vendas!", "ok")
    return redirect(url_for("vendas.nova"))


@bp.post("/<int:sessao_id>/movimentar")
def movimentar(sessao_id):
    f = request.form
    tipo = f.get("tipo")
    if tipo not in ("suprimento", "sangria", "despesa"):
        raise ErroNegocio("Escolha o que você quer registrar.")
    valor, motivo = ler_decimal(f.get("valor"), "o valor", UM), ler_texto(f.get("motivo"), "o motivo")
    with db.tx():
        caixa.travar_aberta(sessao_id)
        caixa.lancar(sessao_id, tipo, valor, motivo)
    seguranca.auditar(tipo.upper(), "caixa_sessao", sessao_id, {"valor": valor, "motivo": motivo})
    flash("Registrado no caixa.", "ok")
    return redirect(url_for("caixa.inicio"))


@bp.post("/<int:sessao_id>/fechar")
def fechar(sessao_id):
    dif = caixa.fechar(sessao_id, ler_decimal(request.form.get("contado"), "o valor contado"))
    seguranca.auditar("CAIXA_FECHADO", "caixa_sessao", sessao_id, {"diferenca": dif})
    flash("Caixa fechado. " + ("O valor bateu certinho." if not dif else f"{'Sobraram' if dif > 0 else 'Faltaram'} {brl(abs(dif))}."), "ok" if not dif else "aviso")
    return redirect(url_for("caixa.ver", sessao_id=sessao_id) if seguranca.pode("gerente") else url_for("caixa.inicio"))


def frase_canceladas(n):
    return f" {n} venda{'s' if n > 1 else ''} cancelada{'s' if n > 1 else ''}, e as peças voltaram ao estoque." if n else ""


@bp.post("/<int:sessao_id>/apagar")
def apagar(sessao_id):
    if request.form.get("certeza") != "1":
        raise ErroNegocio("Marque que você entendeu antes de apagar.")
    motivo = ler_texto(request.form.get("motivo"), "o motivo")
    n = caixa.apagar_sessao(sessao_id, motivo)
    seguranca.auditar("CAIXA_APAGADO", "caixa_sessao", sessao_id, {"motivo": motivo, "vendas_canceladas": n})
    flash("Caixa apagado." + frase_canceladas(n), "ok")
    return redirect(url_for("caixa.inicio"))


@bp.get("/<int:sessao_id>")
def ver(sessao_id):
    s = db.um("SELECT s.*, c.nome caixa, a.nome aberto_por_nome, f.nome fechado_por_nome FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id"
              " JOIN usuario a ON a.id = s.aberto_por LEFT JOIN usuario f ON f.id = s.fechado_por WHERE s.id = :s AND c.loja_id = :l AND s.apagado_em IS NULL", s=sessao_id, l=g.loja["id"])
    if not s:
        abort(404)
    return render_template(
        "caixa/ver.html", s=s, r=caixa.resumo(sessao_id), vendas=caixa.vendas_de(sessao_id),
        meios=db.todos("SELECT f.nome, count(*) vezes, sum(p.valor) total FROM venda v JOIN venda_pagamento p ON p.venda_id = v.id JOIN forma_pagamento f"
                       " ON f.id = p.forma_id WHERE v.caixa_sessao_id = :s AND v.situacao = 'concluida' GROUP BY f.nome ORDER BY total DESC", s=sessao_id),
        movimentos=db.todos("SELECT m.*, u.nome usuario FROM caixa_movimento m JOIN usuario u ON u.id = m.usuario_id WHERE m.sessao_id = :s ORDER BY m.id", s=sessao_id))
