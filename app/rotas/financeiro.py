from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import db, seguranca
from ..servicos import caixa
from ..util import ErroNegocio, hoje, ler_data, ler_decimal, ler_id, ler_texto

bp = Blueprint("financeiro", __name__, url_prefix="/contas")
UM = ler_decimal("0,01")


@bp.get("")
def contas():
    pagas = request.args.get("aba") == "pagas"
    return render_template(
        "financeiro/contas.html", pagas=pagas,
        linhas=db.todos("SELECT cp.*, dc.nome categoria, f.nome fornecedor FROM conta_pagar cp LEFT JOIN despesa_categoria dc ON dc.id = cp.despesa_categoria_id"
                        " LEFT JOIN fornecedor f ON f.id = cp.fornecedor_id WHERE cp.loja_id = :l AND (cp.pago_em IS NOT NULL) = :p"
                        " ORDER BY CASE WHEN :p THEN cp.pago_em END DESC, cp.vencimento, cp.id LIMIT 300", l=g.loja["id"], p=pagas),
        categorias=db.todos("SELECT * FROM despesa_categoria ORDER BY nome"), fornecedores=db.todos("SELECT id, nome FROM fornecedor WHERE ativo ORDER BY nome"),
        formas=db.todos("SELECT id, nome, tipo FROM forma_pagamento WHERE ativa AND tipo NOT IN ('crediario','credito_loja') ORDER BY id"))


@bp.post("")
def nova_conta():
    f = request.form
    with db.tx():
        db.executar("INSERT INTO conta_pagar (loja_id, despesa_categoria_id, fornecedor_id, descricao, vencimento, valor, usuario_id) VALUES (:l,:c,:f,:d,:v,:x,:u)",
                    l=g.loja["id"], c=ler_id(f.get("categoria_id"), "a categoria", False), f=ler_id(f.get("fornecedor_id"), "o fornecedor", False),
                    d=ler_texto(f.get("descricao"), "a descrição"), v=ler_data(f.get("vencimento"), "o vencimento"), x=ler_decimal(f.get("valor"), "o valor", UM), u=g.usuario["id"])
    flash("Conta salva.", "ok")
    return redirect(url_for("financeiro.contas"))


@bp.post("/<int:conta_id>/pagar")
def pagar(conta_id):
    f = request.form
    valor, quando = ler_decimal(f.get("valor"), "o valor pago", UM), ler_data(f.get("pago_em"), "a data do pagamento")
    if quando > hoje():
        raise ErroNegocio("A data do pagamento não pode ser no futuro.")
    with db.tx():
        c = db.um("SELECT * FROM conta_pagar WHERE id = :c AND loja_id = :l AND pago_em IS NULL FOR UPDATE", c=conta_id, l=g.loja["id"])
        if not c:
            raise ErroNegocio("Esta conta já foi paga.")
        forma = ler_id(f.get("forma_id"), "a forma de pagamento")
        if f.get("do_caixa") == "1":
            forma = db.valor("SELECT id FROM forma_pagamento WHERE tipo = 'dinheiro' ORDER BY id LIMIT 1")
            caixa.lancar(caixa.travar_aberta()["id"], "despesa", valor, f"Conta: {c['descricao']}"[:200])
        db.executar("UPDATE conta_pagar SET pago_em = :d, valor_pago = :v, forma_id = :f WHERE id = :c", d=quando, v=valor, f=forma, c=conta_id)
    seguranca.auditar("CONTA_PAGA", "conta_pagar", conta_id, {"valor": valor})
    flash("Conta marcada como paga.", "ok")
    return redirect(url_for("financeiro.contas"))
