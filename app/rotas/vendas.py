from uuid import uuid4

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .. import db
from ..servicos import caixa, catalogo, clientes, vendas
from ..util import ErroNegocio, ler_email, ler_id, ler_inteiro, ler_periodo, ler_texto, ler_uuid, planilha, so_digitos

bp = Blueprint("vendas", __name__)
POR_PAGINA = 50


@bp.get("/")
def inicio():
    return redirect(url_for("vendas.nova"))


@bp.get("/mais")
def mais():
    return render_template("mais.html")


@bp.get("/vender")
def nova():
    tipo = request.args.get("tipo", "venda")
    if tipo not in ("venda", "pedido", "orcamento"):
        abort(404)
    origem = None
    if request.args.get("origem"):
        origem = vendas.carregar(ler_id(request.args["origem"]))
        if not origem or origem["loja_id"] != g.loja["id"] or origem["tipo"] == "venda" or origem["situacao"] != "aberta":
            raise ErroNegocio("Este pedido ou orçamento já foi encerrado.")
    dados = {
        "tipo": tipo, "usuario": g.usuario["id"], "loja": g.loja["id"], "loja_nome": g.loja["nome"], "limite": str(g.usuario["desconto_max_pct"]),
        "admin": g.usuario["perfil"] == "admin", "vendedores": vendas.vendedores(),
        "caixas": [{"id": c["id"], "nome": c["caixa"]} for c in caixa.abertos(g.loja["id"])],
        "formas": [{"id": f["id"], "nome": f["nome"], "tipo": f["tipo"], "max": f["max_parcelas"]}
                   for f in db.todos("SELECT * FROM forma_pagamento WHERE ativa ORDER BY id")],
        "categorias": catalogo.categorias_em_uso(),
        "origem": origem and _para_tela(origem),
    }
    return render_template("vendas/nova.html", dados=dados, tipo=tipo)


def _para_tela(v):
    produtos = [r["produto_id"] for r in db.todos("SELECT DISTINCT produto_id FROM produto_variacao WHERE id = ANY(:i)", i=[i["variacao_id"] for i in v["itens"]])]
    livre, fora = {x["id"]: x for x in catalogo.variacoes(produtos, v["loja_id"])}, catalogo.em_outras(produtos)
    vale_preco = v["tipo"] == "pedido" or not v["validade"] or v["validade"] >= catalogo.hoje()
    itens = []
    for i in v["itens"]:
        x = livre.get(i["variacao_id"])
        if x:
            outras = fora.get(x["id"], [])
            tem = x["disponivel"] if i["loja_id"] == v["loja_id"] else next((o["disponivel"] for o in outras if o["id"] == i["loja_id"]), 0)
            itens.append({"variacao_id": i["variacao_id"], "rotulo": i["descricao"], "sku": i["sku"], "quantidade": i["quantidade"],
                          "preco": str(i["preco_unitario"] if vale_preco else x["preco"]), "desconto": str(i["desconto"]),
                          "observacao": i["observacao"] or "", "loja": i["loja_id"], "loja_nome": i["loja_nome"], "outras": outras,
                          "disponivel": tem + (i["quantidade"] if v["tipo"] == "pedido" else 0)})
    return {"id": v["id"], "tipo": v["tipo"], "numero": v["numero"], "itens": itens, "desconto": str(v["desconto"]),
            "cliente": v["cliente_id"] and _cliente(v["cliente_id"]), "vendedor_id": v["vendedor_id"], "observacao": v["observacao"] or "",
            "entrega": v["entrega"] and {"endereco": v["entrega"]["endereco"], "entregador": v["entrega"]["entregador"] or "", "taxa": str(v["taxa_entrega"])}}


@bp.get("/api/produtos")
def api_produtos():
    q = request.args.get("q", "")
    lista = catalogo.buscar(q, ler_id(request.args.get("categoria"), obrigatorio=False), limite=30)
    grade, fora = {}, catalogo.em_outras([p["id"] for p in lista])
    for v in catalogo.variacoes([p["id"] for p in lista], g.loja["id"]):
        grade.setdefault(v["produto_id"], []).append(
            {"id": v["id"], "sku": v["sku"], "cor": v["cor"], "hex": v["hex"], "tamanho": v["tamanho"], "rotulo": v["rotulo"],
             "preco": str(v["preco"]), "disponivel": v["disponivel"], "separado": v["reservado"], "outras": fora.get(v["id"], [])})
    return jsonify(exato=catalogo.por_codigo(q) if q else None, produtos=[
        {"id": p["id"], "nome": p["nome"], "marca": p["marca"], "codigo": p["codigo"], "disponivel": int(p["disponivel"]), "separado": int(p["quantidade"] - p["disponivel"]),
         "foto": p["foto"] and url_for("produtos.foto", foto_id=p["foto"], mini=1), "variacoes": grade.get(p["id"], [])}
        for p in lista if p["id"] in grade])


def _cliente(cid):
    c = db.um("SELECT id, nome, celular, limite_crediario FROM cliente WHERE id = :c", c=cid)
    fim = db.um("SELECT concat_ws(', ', logradouro, numero, complemento, bairro, cidade) e FROM cliente_endereco"
                " WHERE cliente_id = :c ORDER BY principal DESC, id DESC LIMIT 1", c=cid)
    return {"id": c["id"], "nome": c["nome"], "celular": c["celular"], "vale": str(clientes.vale(cid)),
            "crediario": str(max(c["limite_crediario"] - clientes.divida(cid), 0)), "endereco": fim["e"] if fim else ""}


@bp.get("/api/clientes")
def api_clientes():
    from .clientes import buscar
    return jsonify(clientes=[_cliente(c["id"]) for c in buscar(request.args.get("q", ""), 8)])


@bp.post("/api/clientes")
def api_novo_cliente():
    d = request.get_json(silent=True) or {}
    with db.tx():
        cid = db.valor("INSERT INTO cliente (nome, celular, email) VALUES (:n,:c,:e) RETURNING id", n=ler_texto(d.get("nome"), "o nome"),
                       c=so_digitos(ler_texto(d.get("celular"), "o celular", False, 30)), e=ler_email(d.get("email"), False))
    return jsonify(_cliente(cid))


@bp.post("/api/vendas")
def gravar():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ErroNegocio("Atualize a página e tente de novo.")
    vid, _ = vendas.gravar(d)
    v = vendas.carregar(vid)
    return jsonify(id=vid, numero=v["numero"], total=str(v["total"]), troco=str(sum(p["troco"] for p in v["pagamentos"])),
                   ver=url_for("vendas.ver", venda_id=vid), recibo=url_for("vendas.recibo", venda_id=vid))


@bp.get("/vendas")
def lista():
    aba = request.args.get("aba", "venda")
    if aba not in ("venda", "pedido", "orcamento"):
        abort(404)
    de, ate, p = ler_periodo(request.args)
    q, pagina = request.args.get("q", "").strip(), ler_inteiro(request.args.get("pagina"), minimo=1, vazio=1)
    exportar = request.args.get("exportar") == "1"
    linhas = db.todos("""
        SELECT v.id, v.numero, v.tipo, v.situacao, v.criado_em, v.total, v.validade, coalesce(c.nome,'Cliente avulso') cliente, u.nome vendedor,
          (SELECT string_agg(DISTINCT f.nome, ', ') FROM venda_pagamento p JOIN forma_pagamento f ON f.id = p.forma_id WHERE p.venda_id = v.id) pagamento,
          (SELECT coalesce(sum(i.quantidade),0) FROM venda_item i WHERE i.venda_id = v.id) pecas,
          (SELECT n.numero FROM venda n WHERE n.origem_id = v.id LIMIT 1) virou, e.situacao entrega
        FROM venda v LEFT JOIN cliente c ON c.id = v.cliente_id JOIN usuario u ON u.id = v.vendedor_id LEFT JOIN entrega e ON e.venda_id = v.id
        WHERE v.loja_id = :l AND v.tipo = :t
          AND ((v.criado_em AT TIME ZONE :fuso)::date BETWEEN :de AND :ate OR (v.tipo <> 'venda' AND v.situacao = 'aberta'))
          AND (:q = '' OR v.numero::text = :q OR sem_acento(c.nome) LIKE '%' || sem_acento(:q) || '%')
        ORDER BY v.criado_em DESC, v.id DESC LIMIT :lim OFFSET :off""", l=g.loja["id"], t=aba, fuso=g.loja["fuso"], de=de, ate=ate, q=q,
        lim=5000 if exportar else POR_PAGINA + 1, off=0 if exportar else (pagina - 1) * POR_PAGINA)
    if exportar:
        from ..seguranca import auditar, exigir
        exigir("gerente", "exportar vendas")
        auditar("EXPORTACAO", detalhe={"o_que": aba, "de": de, "ate": ate})
        return planilha(f"{aba}-{de}-a-{ate}", ["Número", "Data", "Situação", "Cliente", "Vendedor", "Peças", "Pagamento", "Total"],
                        [[x["numero"], x["criado_em"], x["situacao"], x["cliente"], x["vendedor"], x["pecas"], x["pagamento"], x["total"]] for x in linhas])
    return render_template("vendas/lista.html", linhas=linhas[:POR_PAGINA], tem_mais=len(linhas) > POR_PAGINA, aba=aba, de=de, ate=ate, p=p, q=q, pagina=pagina)


def _ou_404(venda_id):
    v = vendas.carregar(venda_id)
    if not v:
        abort(404)
    return v


@bp.get("/vendas/<int:venda_id>")
def ver(venda_id):
    v = _ou_404(venda_id)
    formas = db.todos("SELECT id, nome FROM forma_pagamento WHERE ativa AND tipo NOT IN ('credito_loja','crediario') ORDER BY id")
    return render_template("vendas/ver.html", v=v, formas=formas, chave=uuid4())


@bp.get("/vendas/<int:venda_id>/recibo")
def recibo(venda_id):
    return render_template("vendas/recibo.html", v=_ou_404(venda_id))


@bp.post("/vendas/<int:venda_id>/cancelar")
def cancelar(venda_id):
    vendas.cancelar(venda_id, ler_texto(request.form.get("motivo"), "o motivo"))
    flash("Cancelado. As peças voltaram para o estoque.", "ok")
    return redirect(url_for("vendas.ver", venda_id=venda_id))


@bp.post("/vendas/<int:venda_id>/entrega")
def entrega(venda_id):
    s = request.form.get("situacao")
    if s not in ("a_entregar", "em_rota", "entregue"):
        raise ErroNegocio("Escolha a situação da entrega.")
    with db.tx():
        r = db.executar("UPDATE entrega e SET situacao = :s, entregue_em = CASE WHEN :s = 'entregue' THEN now() END FROM venda v"
                        " WHERE v.id = e.venda_id AND v.id = :v AND v.loja_id = :l AND v.situacao <> 'cancelada'", s=s, v=venda_id, l=g.loja["id"])
        if not r.rowcount:
            raise ErroNegocio("Entrega não encontrada nesta loja.")
    flash("Entrega atualizada.", "ok")
    return redirect(url_for("vendas.ver", venda_id=venda_id))


@bp.post("/vendas/<int:venda_id>/trocar")
def trocar(venda_id):
    f = request.form
    # Venda avulsa: o cliente informado aqui recebe o vale-troca.
    if f.get("destino") == "credito_loja" and f.get("cliente_nome", "").strip():
        with db.tx():
            v = db.um("SELECT cliente_id FROM venda WHERE id = :v AND loja_id = ANY(:l) AND tipo = 'venda' AND situacao = 'concluida' FOR UPDATE",
                      v=venda_id, l=[x["id"] for x in g.lojas])
            if v and not v["cliente_id"]:
                cel = so_digitos(ler_texto(f.get("cliente_celular"), "o celular do cliente", maximo=30))
                if not cel or len(cel) < 10:
                    raise ErroNegocio("Informe o celular do cliente com DDD.")
                cid = db.valor("SELECT id FROM cliente WHERE celular = :c AND ativo ORDER BY id LIMIT 1", c=cel) or db.valor(
                    "INSERT INTO cliente (nome, celular) VALUES (:n,:c) RETURNING id", n=ler_texto(f["cliente_nome"], "o nome do cliente"), c=cel)
                db.executar("UPDATE venda SET cliente_id = :c WHERE id = :v", c=cid, v=venda_id)
    qtds = {int(k[5:]): ler_inteiro(x, minimo=0, vazio=0) for k, x in f.items() if k.startswith("item_") and k[5:].isdigit()}
    _, valor, abatido = vendas.devolver(venda_id, qtds, f.get("destino"), ler_id(f.get("forma_id"), "a forma", False),
                                        ler_texto(f.get("motivo"), "o motivo"), ler_uuid(f.get("chave")), f.get("defeito") != "1")
    from ..util import brl
    partes = [f"Abatemos {brl(abatido)} das parcelas em aberto."] if abatido else []
    if valor > abatido:
        partes.append(f"Vale-troca de {brl(valor - abatido)} criado. Use em uma nova venda." if f["destino"] == "credito_loja"
                      else f"Devolva {brl(valor - abatido)} ao cliente.")
    flash("Troca gravada. " + " ".join(partes), "ok")
    return redirect(url_for("vendas.ver", venda_id=venda_id))


@bp.get("/trocas")
def trocas():
    return render_template("vendas/trocas.html", linhas=db.todos(
        "SELECT d.*, v.numero venda_numero, coalesce(c.nome,'Cliente avulso') cliente, (SELECT sum(valor) FROM devolucao_item WHERE devolucao_id = d.id) valor"
        " FROM devolucao d JOIN venda v ON v.id = d.venda_id LEFT JOIN cliente c ON c.id = d.cliente_id WHERE d.loja_id = :l ORDER BY d.id DESC LIMIT 100", l=g.loja["id"]))
