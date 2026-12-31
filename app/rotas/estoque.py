from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db, seguranca
from ..servicos import catalogo, estoque
from ..util import ErroNegocio, hoje, ler_id, ler_inteiro, ler_texto, planilha

bp = Blueprint("estoque", __name__, url_prefix="/estoque")
POR_PAGINA = 40
SITUACAO = {"ok": "Com estoque", "acabando": "Acabando", "acabou": "Acabou", "nunca": "Nunca teve", "separada": "Separada em pedido"}


@bp.get("")
def lista():
    a = request.args
    q, pagina = a.get("q", "").strip()[:80], ler_inteiro(a.get("pagina"), minimo=1, vazio=1)
    categoria, sub = ler_id(a.get("categoria"), "a categoria", False), ler_id(a.get("sub"), "a subcategoria", False)
    situacao = a.get("situacao", "") if a.get("situacao") in ("tem", "acabou", "acabando", "nunca", "pedido") else ""
    d = estoque.painel(g.loja["id"], q, categoria, sub if categoria is not None else None, situacao)
    if a.get("exportar") == "1":
        seguranca.exigir("gerente", "baixar a planilha do estoque")
        seguranca.auditar("EXPORTACAO", detalhe={"o_que": "estoque"})
        ids = {p["id"] for p in d["produtos"]}
        return planilha(f"estoque-{hoje()}", ["Categoria", "Subcategoria", "Produto", "Cor", "Tamanho", "Etiqueta", "Situação", "Atual", "Separado", "Disponível", "Custo de cada", "Custo total", "Preço"],
                        [[x["categoria"], x["sub"], x["produto"], x["cor"], x["tamanho"], x["sku"], SITUACAO[x["situacao"]], x["quantidade"], x["reservado"], x["disponivel"], x["custo_medio"],
                          x["quantidade"] * x["custo_medio"], x["preco"]] for x in sorted(d["pecas"], key=lambda x: (x["categoria"], x["sub"], x["rotulo"])) if x["produto_id"] in ids])
    inicio = (pagina - 1) * POR_PAGINA
    achados = len(d["produtos"])
    d["produtos"] = d["produtos"][inicio:inicio + POR_PAGINA]
    return render_template("estoque/lista.html", q=q, categoria=categoria, sub=sub, situacao=situacao, pagina=pagina, achados=achados,
                           tem_mais=achados > inicio + POR_PAGINA, **d)


def _peca(vid):
    v = db.um(f"SELECT va.id, va.sku, p.id produto_id, {catalogo.ROTULO} rotulo, coalesce(s.quantidade,0) quantidade, coalesce(s.reservado,0) reservado,"
              f" coalesce(s.disponivel,0) disponivel, s.minimo FROM {catalogo.JUNTA} LEFT JOIN estoque_saldo s ON s.variacao_id = va.id AND s.loja_id = :l"
              " WHERE va.id = :v", v=vid, l=g.loja["id"])
    if not v:
        abort(404)
    return v


@bp.get("/<int:variacao_id>")
def extrato(variacao_id):
    return render_template(
        "estoque/extrato.html", v=_peca(variacao_id), pedidos=estoque.pedidos_abertos(g.loja["id"], [variacao_id]),
        movimentos=db.todos("SELECT m.*, u.nome usuario, ve.id venda_id, ve.numero venda_numero, vl.nome venda_loja, ve.loja_id = ANY(:minhas) venda_minha FROM estoque_movimento m JOIN usuario u ON u.id = m.usuario_id"
                            " LEFT JOIN venda_item i ON i.id = m.venda_item_id LEFT JOIN venda ve ON ve.id = i.venda_id LEFT JOIN loja vl ON vl.id = ve.loja_id"
                            " WHERE m.variacao_id = :v AND m.loja_id = :l ORDER BY m.id DESC LIMIT 200", v=variacao_id, l=g.loja["id"], minhas=[x["id"] for x in g.lojas]),
        outras=db.todos("SELECT l.nome, s.disponivel FROM estoque_saldo s JOIN loja l ON l.id = s.loja_id WHERE s.variacao_id = :v AND l.id <> :l AND l.ativa ORDER BY l.nome",
                        v=variacao_id, l=g.loja["id"]))


@bp.post("/<int:variacao_id>/ajustar")
def ajustar(variacao_id):
    f = request.form
    _peca(variacao_id)
    if f.get("acao") == "minimo":
        with db.tx():
            db.executar("INSERT INTO estoque_saldo (loja_id, variacao_id, minimo) VALUES (:l,:v,:m) ON CONFLICT (loja_id, variacao_id) DO UPDATE SET minimo = :m",
                        l=g.loja["id"], v=variacao_id, m=ler_inteiro(f.get("minimo"), "o mínimo") if f.get("minimo", "").strip() else None)
        flash("Estoque mínimo salvo.", "ok")
    else:
        novo, motivo = ler_inteiro(f.get("novo"), "a quantidade contada", maximo=999999), ler_texto(f.get("motivo"), "o motivo")
        antes = estoque.ajustar(g.loja["id"], variacao_id, novo, motivo, f.get("perda") == "1")
        seguranca.auditar("AJUSTE_ESTOQUE", "produto_variacao", variacao_id, {"de": antes, "para": novo, "motivo": motivo})
        flash("Estoque corrigido.", "ok")
    return redirect(url_for("estoque.extrato", variacao_id=variacao_id))


@bp.get("/transferencias")
def transferencias():
    linhas = db.todos("SELECT t.*, o.nome origem, d.nome destino, u.nome enviada_por_nome FROM transferencia t JOIN loja o ON o.id = t.loja_origem_id"
                      " JOIN loja d ON d.id = t.loja_destino_id JOIN usuario u ON u.id = t.enviada_por WHERE :l IN (t.loja_origem_id, t.loja_destino_id)"
                      " ORDER BY (t.situacao = 'enviada') DESC, t.id DESC LIMIT 100", l=g.loja["id"])
    for t in linhas:
        t["itens"] = db.todos(f"SELECT i.quantidade, x.rotulo FROM transferencia_item i JOIN (SELECT va.id, {catalogo.ROTULO} rotulo FROM {catalogo.JUNTA}) x"
                              " ON x.id = i.variacao_id WHERE i.transferencia_id = :t ORDER BY x.rotulo", t=t["id"])
    outras = db.todos("SELECT id, nome FROM loja WHERE ativa AND id <> :l ORDER BY nome", l=g.loja["id"])
    return render_template("estoque/transferencias.html", linhas=linhas, lojas=outras)


def ler_linhas(form, com_custo=False):
    """Linhas montadas pelo seletor de peças: variacao_id[], quantidade[] e custo[]."""
    from ..util import ler_decimal
    ids, qtds, custos = form.getlist("variacao_id"), form.getlist("quantidade"), form.getlist("custo")
    if not ids or len(ids) != len(qtds) or len(ids) > 500 or (com_custo and len(custos) != len(ids)):
        raise ErroNegocio("Adicione pelo menos uma peça.")
    linhas = [(ler_id(v), ler_inteiro(q, "a quantidade", 1), ler_decimal(custos[n], "o custo") if com_custo else None)
              for n, (v, q) in enumerate(zip(ids, qtds))]
    if len({x[0] for x in linhas}) != len(linhas):
        raise ErroNegocio("A mesma peça aparece duas vezes. Some as quantidades.")
    return linhas


@bp.post("/transferencias")
def nova_transferencia():
    destino = ler_id(request.form.get("destino"), "a loja de destino")
    if destino == g.loja["id"] or not db.valor("SELECT 1 FROM loja WHERE id = :l AND ativa", l=destino):
        raise ErroNegocio("Escolha outra loja como destino.")
    tid = estoque.transferir(g.loja["id"], destino, [{"variacao_id": v, "quantidade": q} for v, q, _ in ler_linhas(request.form)])
    seguranca.auditar("TRANSFERENCIA", "transferencia", tid)
    flash("Transferência enviada. As peças entram no destino quando ele confirmar.", "ok")
    return redirect(url_for("estoque.transferencias"))


@bp.post("/transferencias/<int:tid>/receber")
def receber_transferencia(tid):
    estoque.encerrar_transferencia(tid, True)
    flash("Peças recebidas no estoque.", "ok")
    return redirect(url_for("estoque.transferencias"))


@bp.post("/transferencias/<int:tid>/cancelar")
def cancelar_transferencia(tid):
    estoque.encerrar_transferencia(tid, False)
    flash("Transferência cancelada. As peças voltaram.", "ok")
    return redirect(url_for("estoque.transferencias"))
