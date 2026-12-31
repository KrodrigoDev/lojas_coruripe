from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db, seguranca
from ..servicos import caixa
from ..util import (ErroNegocio, ler_decimal, ler_email, ler_id, ler_inteiro, ler_periodo, ler_texto, planilha, so_digitos)

bp = Blueprint("admin", __name__, url_prefix="/admin")
ZERO, CEM = ler_decimal("0"), ler_decimal("100")


def _mostrar(link=None, para=None):
    return render_template(
        "admin/usuarios.html", link=link, para=para, lojas=db.todos("SELECT id, nome FROM loja WHERE ativa ORDER BY nome"),
        usuarios=db.todos("SELECT u.*, array(SELECT loja_id FROM usuario_loja ul WHERE ul.usuario_id = u.id) lojas FROM usuario u ORDER BY u.ativo DESC, u.nome"))


@bp.get("/usuarios")
def usuarios():
    return _mostrar()


def _ler_usuario():
    f = request.form
    if f.get("perfil") not in seguranca.NIVEL:
        raise ErroNegocio("Escolha o perfil.")
    lojas = [ler_id(x) for x in f.getlist("lojas")]
    if f["perfil"] != "admin" and not lojas:
        raise ErroNegocio("Escolha pelo menos uma loja.")
    return ({"n": ler_texto(f.get("nome"), "o nome"), "p": f["perfil"],
             "d": ler_decimal(f.get("desconto_max_pct"), "o limite de desconto", vazio=ZERO, maximo=CEM)}, lojas)


def _gravar_lojas(uid, lojas):
    db.executar("DELETE FROM usuario_loja WHERE usuario_id = :u", u=uid)
    db.executar("INSERT INTO usuario_loja (usuario_id, loja_id) SELECT :u, id FROM loja WHERE id = ANY(:l)", u=uid, l=lojas)


@bp.post("/usuarios")
def novo_usuario():
    d, lojas = _ler_usuario()
    email = ler_email(request.form.get("email"))
    with db.tx():
        uid = db.valor("INSERT INTO usuario (nome, email, perfil, desconto_max_pct, trocar_senha) VALUES (:n,:e,:p,:d,false) RETURNING id", e=email, **d)
        _gravar_lojas(uid, lojas)
        link = seguranca.criar_link(uid, "convite")
    seguranca.auditar("USUARIO_CRIADO", "usuario", uid, {"email": email, "perfil": d["p"]})
    return _mostrar(link, d["n"])


@bp.post("/usuarios/<int:uid>")
def salvar_usuario(uid):
    d, lojas = _ler_usuario()
    ativo = request.form.get("ativo") == "1"
    with db.tx():
        db.executar("SELECT pg_advisory_xact_lock(7302)")
        u = db.um("SELECT * FROM usuario WHERE id = :u FOR UPDATE", u=uid)
        if not u:
            abort(404)
        if u["principal"] and uid != g.usuario["id"]:
            raise ErroNegocio("Só o administrador principal muda o próprio cadastro.")
        if uid == g.usuario["id"] and (not ativo or d["p"] != "admin"):
            raise ErroNegocio("Você não pode tirar o seu próprio acesso.")
        if u["perfil"] == "admin" and (not ativo or d["p"] != "admin") and db.valor(
                "SELECT count(*) FROM usuario WHERE perfil = 'admin' AND ativo") <= 1:
            raise ErroNegocio("O sistema precisa de pelo menos um administrador.")
        mudou = ativo != u["ativo"] or d["p"] != u["perfil"]
        db.executar("UPDATE usuario SET nome = :n, perfil = :p, desconto_max_pct = :d, ativo = :a, sessao_versao = sessao_versao + :m WHERE id = :u",
                    a=ativo, m=1 if mudou else 0, u=uid, **d)
        _gravar_lojas(uid, lojas)
    seguranca.auditar("USUARIO_ALTERADO", "usuario", uid, {"perfil": d["p"], "ativo": ativo, "desconto": d["d"]})
    flash("Usuário salvo.", "ok")
    return redirect(url_for("admin.usuarios"))


@bp.post("/usuarios/<int:uid>/link")
def link_senha(uid):
    with db.tx():
        u = db.um("SELECT nome, principal FROM usuario WHERE id = :u AND ativo", u=uid)
        if not u:
            raise ErroNegocio("Ative o usuário antes.")
        if u["principal"] and uid != g.usuario["id"]:       # o link daria a conta dele a outra pessoa
            raise ErroNegocio("Só o administrador principal gera link para si mesmo.")
        link = seguranca.criar_link(uid, "redefinicao")
    seguranca.auditar("LINK_DE_SENHA", "usuario", uid)
    return _mostrar(link, u["nome"])


@bp.get("/lojas")
def lojas():
    return render_template("admin/lojas.html", lojas=db.todos(
        "SELECT * FROM loja ORDER BY ativa DESC, nome"), caixas=db.todos(
        "SELECT c.*, (SELECT count(*) FROM caixa_sessao s WHERE s.caixa_id = c.id AND s.apagado_em IS NULL) aberturas,"
        " (SELECT count(*) FROM venda v JOIN caixa_sessao s ON s.id = v.caixa_sessao_id WHERE s.caixa_id = c.id AND v.situacao = 'concluida') vendas"
        " FROM caixa c WHERE c.apagado_em IS NULL ORDER BY c.nome"))


@bp.post("/lojas")
def salvar_loja():
    f = request.form
    lid = ler_id(f.get("id"), "a loja", False)
    d = {"n": ler_texto(f.get("nome"), "o nome da loja", maximo=80), "c": so_digitos(f.get("cnpj")), "ie": ler_texto(f.get("ie"), "a IE", False, 30),
         "e": ler_texto(f.get("endereco"), "o endereço", False), "t": ler_texto(f.get("telefone"), "o telefone", False, 30),
         "p": ler_decimal(f.get("comissao_pct"), "a comissão", vazio=ZERO, maximo=CEM)}
    if d["c"] and len(d["c"]) != 14:
        raise ErroNegocio("Confira o CNPJ: são 14 números.")
    with db.tx():
        if lid:
            db.executar("UPDATE loja SET nome=:n, cnpj=:c, ie=:ie, endereco=:e, telefone=:t, comissao_pct=:p, ativa=:a WHERE id=:id", id=lid, a=f.get("ativa") == "1", **d)
            if not db.valor("SELECT count(*) FROM loja WHERE ativa"):
                raise ErroNegocio("Pelo menos uma loja precisa ficar ativa.")
        else:
            lid = db.valor("INSERT INTO loja (nome, cnpj, ie, endereco, telefone, comissao_pct) VALUES (:n,:c,:ie,:e,:t,:p) RETURNING id", **d)
            db.executar("INSERT INTO caixa (loja_id, nome) VALUES (:l,'Caixa 1')", l=lid)
    seguranca.auditar("LOJA_SALVA", "loja", lid)
    flash("Loja salva.", "ok")
    return redirect(url_for("admin.lojas"))


@bp.post("/lojas/<int:lid>/caixas")
def novo_caixa(lid):
    with db.tx():
        db.executar("INSERT INTO caixa (loja_id, nome) SELECT id, :n FROM loja WHERE id = :l", l=lid, n=ler_texto(request.form.get("nome"), "o nome do caixa", maximo=40))
    flash("Caixa criado.", "ok")
    return redirect(url_for("admin.lojas"))


@bp.post("/caixas/<int:cid>/apagar")
def apagar_caixa(cid):
    if request.form.get("certeza") != "1":
        raise ErroNegocio("Marque que você entendeu antes de apagar.")
    motivo = ler_texto(request.form.get("motivo"), "o motivo")
    c, aberturas, n = caixa.apagar(cid, motivo)
    seguranca.auditar("CAIXA_APAGADO", "caixa", cid, {"nome": c["nome"], "motivo": motivo, "aberturas": aberturas, "vendas_canceladas": n})
    flash(f"{c['nome']} apagado." + (f" {n} venda{'s' if n > 1 else ''} cancelada{'s' if n > 1 else ''}, e as peças voltaram ao estoque." if n else ""), "ok")
    return redirect(url_for("admin.lojas"))


@bp.get("/pagamentos")
def formas():
    return render_template("admin/formas.html", formas=db.todos("SELECT * FROM forma_pagamento ORDER BY id"))


@bp.post("/pagamentos/<int:fid>")
def salvar_forma(fid):
    f = request.form
    with db.tx():
        db.executar("UPDATE forma_pagamento SET ativa = :a, max_parcelas = CASE WHEN tipo IN ('credito','crediario') THEN :m ELSE 1 END, taxa_pct = :t WHERE id = :f",
                    a=f.get("ativa") == "1", m=ler_inteiro(f.get("max_parcelas"), "as parcelas", 1, vazio=1, maximo=24),
                    t=ler_decimal(f.get("taxa_pct"), "a taxa", vazio=ZERO, maximo=CEM), f=fid)
    seguranca.auditar("PAGAMENTO_ALTERADO", "forma_pagamento", fid)
    flash("Forma de pagamento salva.", "ok")
    return redirect(url_for("admin.formas"))


@bp.get("/auditoria")
def auditoria():
    de, ate, p = ler_periodo(request.args)
    acao, q = request.args.get("acao", ""), request.args.get("q", "").strip()
    exportar = request.args.get("exportar") == "1"
    linhas = db.todos("SELECT a.*, host(a.ip) ip, u.nome usuario, l.nome loja FROM auditoria a LEFT JOIN usuario u ON u.id = a.usuario_id LEFT JOIN loja l ON l.id = a.loja_id"
                      " WHERE (a.quando AT TIME ZONE :fuso)::date BETWEEN :de AND :ate AND (:acao = '' OR a.acao = :acao)"
                      " AND (:q = '' OR sem_acento(u.nome) LIKE '%' || sem_acento(:q) || '%' OR a.login LIKE '%' || lower(:q) || '%' OR host(a.ip) = :q)"
                      " ORDER BY a.id DESC LIMIT :lim", fuso=(g.loja or {"fuso": "America/Maceio"})["fuso"], de=de, ate=ate, acao=acao, q=q, lim=10000 if exportar else 300)
    if exportar:
        seguranca.auditar("EXPORTACAO", detalhe={"o_que": "auditoria", "de": de, "ate": ate})
        return planilha(f"auditoria-{de}-a-{ate}", ["Quando", "Usuário", "Login", "IP", "Loja", "Ação", "Registro", "Detalhe"],
                        [[x["quando"], x["usuario"], x["login"], x["ip"], x["loja"], x["acao"], f"{x['entidade'] or ''} {x['entidade_id'] or ''}".strip(), str(x["detalhe"] or "")] for x in linhas])
    return render_template("admin/auditoria.html", linhas=linhas, de=de, ate=ate, p=p, acao=acao, q=q,
                           acoes=[x["acao"] for x in db.todos("SELECT DISTINCT acao FROM auditoria ORDER BY 1")])
