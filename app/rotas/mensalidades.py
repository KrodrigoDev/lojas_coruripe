import calendar
from datetime import date

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import seguranca
from ..servicos import mensalidades
from ..util import ErroNegocio, hoje, ler_data, ler_decimal, ler_id, ler_texto

bp = Blueprint("mensalidades", __name__, url_prefix="/mensalidades")
UM = ler_decimal("0,01")


def _voltar():
    return redirect(url_for("mensalidades.inicio"))


@bp.get("")
def inicio():
    lojas, totais = mensalidades.painel()
    meses = [mensalidades.somar_meses(hoje(), n) for n in range(-1, 4)]
    for x in lojas:       # sugere o mês seguinte ao último gerado, sem data que já passou
        ultima = x["mensalidades"][0]["referencia"] if x["mensalidades"] else None
        proximo = meses[1] if hoje().day <= x["dia"] else meses[2]
        x["mes"] = max(mensalidades.somar_meses(ultima, 1), proximo) if ultima else proximo
    mes = min(min((x["mes"] for x in lojas), default=meses[1]), meses[-1])
    for x in lojas:
        x["vence"] = max(date(mes.year, mes.month, min(x["dia"], calendar.monthrange(mes.year, mes.month)[1])), hoje())
        x["ja_tem"] = any(m["referencia"] == mes for m in x["mensalidades"])
    return render_template("mensalidades/inicio.html", lojas=lojas, totais=totais, cobranca=mensalidades.cobranca(), mes=mes,
                           meses=[(m, mensalidades.mes(m)) for m in meses])


@bp.post("")
def gerar():
    f = request.form
    ref = ler_data(f.get("mes"), "o mês").replace(day=1)
    linhas = [(lid, ler_decimal(f.get(f"valor_{lid}"), "o valor de cada loja marcada", UM), ler_data(f.get(f"vence_{lid}"), "a data limite de cada loja marcada"))
              for lid in dict.fromkeys(ler_id(x) for x in f.getlist("lojas"))]
    mensalidades.gerar(ref, linhas)
    seguranca.auditar("MENSALIDADE_GERADA", detalhe={"mes": ref, "lojas": [{"loja": lid, "valor": v, "limite": d} for lid, v, d in linhas]})
    flash(f"Mensalidade de {mensalidades.mes(ref)} gerada para {len(linhas)} loja{'s' if len(linhas) > 1 else ''}.", "ok")
    return _voltar()


@bp.post("/pix")
def pix():
    f = request.form
    mensalidades.salvar_pix(ler_texto(f.get("pix_chave"), "a chave Pix"), ler_texto(f.get("pix_nome"), "o nome de quem recebe", maximo=80),
                            ler_texto(f.get("contato"), "o contato", False, 80))
    seguranca.auditar("PIX_ALTERADO")
    flash("Chave Pix salva. As lojas já veem a chave nova.", "ok")
    return _voltar()


def _avisar(texto, m, liberou):
    flash(texto + (f" {m['loja']} está com o acesso liberado." if liberou else ""), "ok")
    return _voltar()


@bp.post("/<int:mid>/pago")
def pago(mid):
    quando = ler_data(request.form.get("pago_em"), "a data do pagamento")
    m, liberou = mensalidades.receber(mid, quando)
    seguranca.auditar("MENSALIDADE_PAGA", "mensalidade", mid, {"loja": m["loja"], "valor": m["valor"], "pago_em": quando, "liberou": liberou})
    return _avisar("Pagamento registrado.", m, liberou)


@bp.post("/<int:mid>/cancelar")
def cancelar(mid):
    m, liberou = mensalidades.cancelar(mid)
    seguranca.auditar("MENSALIDADE_CANCELADA", "mensalidade", mid, {"loja": m["loja"], "valor": m["valor"], "liberou": liberou})
    return _avisar("Mensalidade cancelada.", m, liberou)


@bp.post("/<int:mid>/desfazer")
def desfazer(mid):
    mensalidades.desfazer(mid)
    seguranca.auditar("MENSALIDADE_REABERTA", "mensalidade", mid)
    flash("Pagamento desfeito. A mensalidade voltou a ficar em aberto.", "ok")
    return _voltar()


@bp.post("/lojas/<int:lid>/bloquear")
def bloquear(lid):
    loja = mensalidades.bloquear(lid)
    seguranca.auditar("LOJA_BLOQUEADA", "loja", lid)
    flash(f"{loja['nome']} está com o acesso bloqueado.", "ok")
    return _voltar()


@bp.post("/lojas/<int:lid>/liberar")
def liberar(lid):
    loja = mensalidades.liberar(lid)
    seguranca.auditar("LOJA_LIBERADA", "loja", lid)
    flash(f"{loja['nome']} está com o acesso liberado.", "ok")
    return _voltar()


@bp.get("/loja")
def da_loja():
    return render_template("mensalidades/loja.html", linhas=mensalidades.da_loja(g.loja["id"]), cobranca=mensalidades.cobranca())


def tela_bloqueada():
    """Chamada pela segurança: nenhuma outra tela da loja abre."""
    if seguranca.quer_json():
        return {"erro": "O acesso desta loja está bloqueado. Fale com o gerente."}, 403
    abertas = [m for m in mensalidades.da_loja(g.loja["id"], 60) if m["situacao"] == "atrasada"] if seguranca.pode("gerente") else []
    return render_template("mensalidades/bloqueada.html", abertas=abertas, cobranca=mensalidades.cobranca(), usuario_menu=False), 403
