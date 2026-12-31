from uuid import uuid4

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db, seguranca
from ..servicos import caixa, clientes as svc
from ..util import (ErroNegocio, ler_data, ler_decimal, ler_email, ler_id, ler_inteiro, ler_texto, ler_uuid, so_digitos)

bp = Blueprint("clientes", __name__)
POR_PAGINA = 50


def buscar(q, limite, pagina=1):
    q = q.strip()
    return db.todos("SELECT c.*, (SELECT coalesce(sum(valor),0) FROM credito_cliente_movimento m WHERE m.cliente_id = c.id) vale"
                    " FROM cliente c WHERE c.ativo AND (:q = '' OR sem_acento(c.nome) LIKE '%' || sem_acento(:q) || '%'"
                    " OR (:d <> '' AND (c.celular LIKE '%' || :d || '%' OR c.cpf_cnpj = :d))) ORDER BY c.nome, c.id LIMIT :lim OFFSET :off",
                    q=q, d=so_digitos(q) or "", lim=limite, off=(pagina - 1) * POR_PAGINA)


@bp.get("/clientes")
def lista():
    q, pagina = request.args.get("q", ""), ler_inteiro(request.args.get("pagina"), minimo=1, vazio=1)
    linhas = buscar(q, POR_PAGINA + 1, pagina)
    return render_template("clientes/lista.html", linhas=linhas[:POR_PAGINA], tem_mais=len(linhas) > POR_PAGINA, q=q, pagina=pagina)


@bp.get("/clientes/novo")
def novo():
    return render_template("clientes/ver.html", c=None, e=None)


@bp.get("/clientes/<int:cliente_id>")
def ver(cliente_id):
    c = db.um("SELECT * FROM cliente WHERE id = :c", c=cliente_id)
    if not c:
        abort(404)
    return render_template(
        "clientes/ver.html", c=c, vale=svc.vale(cliente_id), parcelas=svc.parcelas_abertas(cliente_id), chave=uuid4(),
        e=db.um("SELECT * FROM cliente_endereco WHERE cliente_id = :c ORDER BY principal DESC, id DESC LIMIT 1", c=cliente_id),
        compras=db.todos("SELECT v.id, v.numero, v.total, v.situacao, v.concluida_em, l.nome loja FROM venda v JOIN loja l ON l.id = v.loja_id"
                         " WHERE v.cliente_id = :c AND v.tipo = 'venda' AND v.loja_id = ANY(:l) ORDER BY v.id DESC LIMIT 20", c=cliente_id, l=[x["id"] for x in g.lojas]),
        formas=_formas(), caixas=caixa.abertos(g.loja["id"]))


def _formas():
    return db.todos("SELECT id, nome FROM forma_pagamento WHERE ativa AND tipo NOT IN ('crediario','credito_loja') ORDER BY id")


@bp.post("/clientes/salvar")
def salvar():
    f = request.form
    cid = ler_id(f.get("id"), "o cliente", False)
    d = {"nome": ler_texto(f.get("nome"), "o nome"), "celular": so_digitos(ler_texto(f.get("celular"), "o celular", False, 30)),
         "email": ler_email(f.get("email"), False), "doc": so_digitos(ler_texto(f.get("cpf_cnpj"), "o CPF/CNPJ", False, 30)),
         "nasc": ler_data(f.get("nascimento"), "o nascimento", False), "obs": ler_texto(f.get("observacao"), "a observação", False, 500),
         "contato": f.get("aceita_contato") == "1"}
    if d["doc"] and len(d["doc"]) not in (11, 14):
        raise ErroNegocio("Confira o CPF (11 números) ou CNPJ (14 números).")
    ender = {k: ler_texto(f.get(k), "o endereço", False, 150) for k in ("logradouro", "numero", "complemento", "bairro", "cidade", "cep")}
    ender["uf"] = (ler_texto(f.get("uf"), "a UF", False, 2) or "").upper() or None
    with db.tx():
        if cid:
            if not db.executar("UPDATE cliente SET nome=:nome, celular=:celular, email=:email, cpf_cnpj=:doc, nascimento=:nasc, observacao=:obs,"
                               " aceita_contato=:contato WHERE id=:id", id=cid, **d).rowcount:
                raise ErroNegocio("Cliente não encontrado.")
        else:
            cid = db.valor("INSERT INTO cliente (nome, celular, email, cpf_cnpj, nascimento, observacao, aceita_contato)"
                           " VALUES (:nome,:celular,:email,:doc,:nasc,:obs,:contato) RETURNING id", **d)
        if "limite_crediario" in f and seguranca.pode("gerente"):
            db.executar("UPDATE cliente SET limite_crediario = :x WHERE id = :id", x=ler_decimal(f["limite_crediario"], "o limite", vazio=0), id=cid)
        if ender["logradouro"]:
            eid = db.valor("SELECT id FROM cliente_endereco WHERE cliente_id = :c ORDER BY principal DESC, id DESC LIMIT 1", c=cid)
            if eid:
                db.executar("UPDATE cliente_endereco SET logradouro=:logradouro, numero=:numero, complemento=:complemento, bairro=:bairro,"
                            " cidade=:cidade, uf=:uf, cep=:cep WHERE id=:id", id=eid, **ender)
            else:
                db.executar("INSERT INTO cliente_endereco (cliente_id, logradouro, numero, complemento, bairro, cidade, uf, cep)"
                            " VALUES (:id,:logradouro,:numero,:complemento,:bairro,:cidade,:uf,:cep)", id=cid, **ender)
    flash("Cliente salvo.", "ok")
    return redirect(url_for("clientes.ver", cliente_id=cid))


@bp.post("/clientes/receber/<int:parcela_id>")
def receber(parcela_id):
    f = request.form
    novo_ = svc.receber(parcela_id, ler_decimal(f.get("valor"), "o valor", minimo=ler_decimal("0,01")), ler_decimal(f.get("juros"), "os juros", vazio=ler_decimal("0")),
                        ler_id(f.get("forma_id"), "a forma de pagamento"), ler_uuid(f.get("chave")), ler_id(f.get("caixa_sessao_id"), "o caixa", False))
    if novo_:
        seguranca.auditar("RECEBIMENTO", "conta_receber", parcela_id, {"valor": f.get("valor")})
    flash("Pagamento recebido.", "ok")
    volta = f.get("cliente_id", "")
    return redirect(url_for("clientes.ver", cliente_id=int(volta)) if volta.isdigit() else url_for("clientes.crediario"))


@bp.get("/crediario")
def crediario():
    return render_template("clientes/crediario.html", parcelas=svc.parcelas_abertas(loja_id=g.loja["id"]))
