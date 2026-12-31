from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import seguranca
from ..servicos import acerto
from ..util import ler_decimal

bp = Blueprint("acerto", __name__, url_prefix="/acerto")


@bp.get("")
def inicio():
    return render_template("acerto/inicio.html", pares=acerto.situacao())


@bp.post("/<int:outra_id>")
def pagar(outra_id):
    limite = ler_decimal("9999999")
    pid, saldo = acerto.pagar(outra_id, ler_decimal(request.form.get("saldo"), "o valor", -limite))
    seguranca.auditar("ACERTO_PAGO", "acerto_pagamento", pid, {"valor": abs(saldo)})
    flash("Acerto registrado. A conta entre as lojas está zerada.", "ok")
    return redirect(url_for("acerto.inicio"))
