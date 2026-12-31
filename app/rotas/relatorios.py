from flask import Blueprint, abort, g, render_template, request

from .. import seguranca
from ..servicos import relatorios as r
from ..util import hoje, ler_periodo, planilha

bp = Blueprint("relatorios", __name__, url_prefix="/relatorios")
ABAS = {"resumo": "Resumo", "receitas": "Receitas e despesas", "produtos": "Produtos vendidos", "estoque": "Estoque parado", "meios": "Meios de pagamento",
        "comissao": "Comissão", "horas": "Horário de pico", "clientes": "Clientes"}
EXPORTA = {"produtos": (["Código", "Produto", "Peças", "Total vendido", "Custo das peças", "Lucro bruto"], ["codigo", "nome", "pecas", "total", "custo", "lucro"]),
           "meios": (["Meio", "Vezes", "Total", "Taxas"], ["nome", "vezes", "total", "taxas"]),
           "comissao": (["Vendedor", "Vendas", "Total", "Comissão"], ["nome", "vendas", "total", "comissao"]),
           "clientes": (["Cliente", "Vendas", "Total"], ["nome", "vendas", "total"])}


def _estoque(filtro, todas):
    """Foto de agora: o período não se aplica."""
    por_peca = request.args.get("por") == "peca"
    parado = request.args.get("parado", "")
    parado = int(parado) if parado in ("30", "60", "90", "180") else 0
    d = r.estoque(filtro["lojas"], filtro["fuso"], hoje(), por_peca, parado)
    if request.args.get("exportar") == "1":
        seguranca.auditar("EXPORTACAO", detalhe={"o_que": "estoque", "parado": parado})
        return planilha(f"estoque-{hoje()}", ["Código", "Produto", "Categoria", "Dias parado", "Última venda", "Chegou em", "Peças", "Custo total", "Preço", "Total a preço de venda"],
                        [[x[c] for c in ("codigo", "nome", "categoria", "dias", "ultima_venda", "chegou", "pecas", "custo", "preco", "venda")] for x in d["linhas"]])
    d["total_linhas"], d["linhas"] = len(d["linhas"]), d["linhas"][:200]
    return render_template("relatorios/estoque.html", aba="estoque", abas=ABAS, todas=todas, por_peca=por_peca, parado=parado, exporta=True, **d)


@bp.get("")
@bp.get("/<aba>")
def ver(aba="resumo"):
    if aba not in ABAS:
        abort(404)
    de, ate, p = ler_periodo(request.args)
    todas = request.args.get("lojas") == "todas" and len(g.lojas) > 1
    filtro = {"lojas": [x["id"] for x in g.lojas] if todas else [g.loja["id"]], "de": de, "ate": ate, "fuso": g.loja["fuso"]}
    if aba == "estoque":
        return _estoque(filtro, todas)
    d = {}
    if aba == "resumo":
        d = {"r": r.resumo(**filtro), "dias": r.por_dia(**filtro), "meios": r.meios(**filtro)}
    elif aba == "receitas":
        d["entradas"], d["saidas"] = r.receitas_despesas(**filtro)
    else:
        d["linhas"] = getattr(r, aba)(**filtro)
        if request.args.get("exportar") == "1" and aba in EXPORTA:
            seguranca.auditar("EXPORTACAO", detalhe={"o_que": aba, "de": de, "ate": ate})
            cab, campos = EXPORTA[aba]
            return planilha(f"{aba}-{de}-a-{ate}", cab, [[x[c] for c in campos] for x in d["linhas"]])
    return render_template("relatorios/ver.html", aba=aba, abas=ABAS, de=de, ate=ate, p=p, todas=todas, exporta=aba in EXPORTA, **d)
