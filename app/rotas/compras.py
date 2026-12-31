from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db, seguranca
from ..servicos import compras
from ..util import ErroNegocio, ler_data, ler_decimal, ler_id, ler_texto
from .estoque import ler_linhas

bp = Blueprint("compras", __name__, url_prefix="/compras")
ZERO = ler_decimal("0")


@bp.get("")
def lista():
    return render_template("compras/lista.html", linhas=db.todos(
        "SELECT c.*, f.nome fornecedor, (SELECT coalesce(sum(quantidade * custo_unitario),0) FROM compra_item WHERE compra_id = c.id) + c.frete - c.desconto total,"
        " (SELECT coalesce(sum(quantidade),0) FROM compra_item WHERE compra_id = c.id) pecas FROM compra c JOIN fornecedor f ON f.id = c.fornecedor_id"
        " WHERE c.loja_id = :l ORDER BY c.id DESC LIMIT 100", l=g.loja["id"]))


@bp.route("/nova", methods=["GET", "POST"])
def nova():
    if request.method == "GET":
        return render_template("compras/nova.html", fornecedores=db.todos("SELECT id, nome FROM fornecedor WHERE ativo ORDER BY nome"))
    f = request.form
    itens = ler_linhas(f, com_custo=True)
    agora, venc = f.get("receber") == "1", ler_data(f.get("vencimento"), "o vencimento", False)
    with db.tx():
        cid = compras.criar(ler_id(f.get("fornecedor_id"), "o fornecedor"), ler_texto(f.get("nota"), "a nota", False, 60),
                            ler_decimal(f.get("frete"), "o frete", vazio=ZERO), ler_decimal(f.get("desconto"), "o desconto", vazio=ZERO), itens)
        if agora:
            compras.receber(cid, venc)
    seguranca.auditar("COMPRA", "compra", cid, {"recebida": agora})
    flash("Compra recebida. O estoque e o custo foram atualizados." if agora else "Compra salva como rascunho.", "ok")
    return redirect(url_for("compras.ver", compra_id=cid))


@bp.get("/<int:compra_id>")
def ver(compra_id):
    c = compras.carregar(compra_id)
    if not c:
        abort(404)
    return render_template("compras/ver.html", c=c)


@bp.post("/<int:compra_id>/receber")
def receber(compra_id):
    with db.tx():
        compras.receber(compra_id, ler_data(request.form.get("vencimento"), "o vencimento", False))
    seguranca.auditar("COMPRA_RECEBIDA", "compra", compra_id)
    flash("Compra recebida. O estoque e o custo foram atualizados.", "ok")
    return redirect(url_for("compras.ver", compra_id=compra_id))


@bp.post("/<int:compra_id>/cancelar")
def cancelar(compra_id):
    with db.tx():
        if not db.executar("UPDATE compra SET situacao = 'cancelada' WHERE id = :c AND loja_id = :l AND situacao = 'rascunho'", c=compra_id, l=g.loja["id"]).rowcount:
            raise ErroNegocio("Só rascunho pode ser cancelado.")
    flash("Compra cancelada.", "ok")
    return redirect(url_for("compras.lista"))
