from flask import Blueprint, abort, g, render_template, request

from .. import ajuda as textos
from .. import db, seguranca
from ..util import simples

bp = Blueprint("ajuda", __name__, url_prefix="/ajuda")


def _simples(t):
    return simples(t).replace("**", "")


def _tem(busca, *partes):
    alvo = _simples(" ".join(partes))
    return all(p in alvo for p in _simples(busca).split())


def _meus():
    """Só os tutoriais do que a pessoa pode fazer."""
    return [t for t in textos.TOPICOS if seguranca.pode(t["perfil"])]


def _primeiros_passos():
    """O que falta para a loja começar, conferido no banco. Só para o administrador."""
    loja = g.loja["id"]
    return [
        ("Complete os dados da loja", "Nome, CNPJ e endereço saem no recibo.", "admin.lojas", bool(g.loja["endereco"] and g.loja["cnpj"])),
        ("Crie o acesso de cada pessoa", "Vendedor e gerente, com o limite de desconto.", "admin.usuarios",
         db.valor("SELECT count(*) > 1 FROM usuario WHERE ativo")),
        ("Informe as taxas da maquininha", "Assim o relatório mostra quanto fica com ela.", "admin.formas",
         db.valor("SELECT bool_or(taxa_pct > 0) FROM forma_pagamento")),
        ("Cadastre os produtos", "Com cores, tamanhos e quantidades.", "produtos.novo", db.valor("SELECT EXISTS (SELECT 1 FROM produto)")),
        ("Abra o caixa", "Com o troco que está na gaveta.", "caixa.inicio",
         db.valor("SELECT EXISTS (SELECT 1 FROM caixa_sessao s JOIN caixa c ON c.id = s.caixa_id WHERE c.loja_id = :l AND s.apagado_em IS NULL)", l=loja)),
        ("Faça a primeira venda", "Pode ser de teste: depois é só cancelar.", "vendas.nova",
         db.valor("SELECT EXISTS (SELECT 1 FROM venda WHERE loja_id = :l AND tipo = 'venda' AND situacao <> 'aberta')", l=loja)),
    ]


@bp.get("")
def inicio():
    q = request.args.get("q", "").strip()[:80]
    topicos = [t for t in _meus() if not q or _tem(q, t["titulo"], t["resumo"], t["grupo"], *t["passos"], *t["dicas"])]
    grupos = {}
    for t in topicos:
        grupos.setdefault(t["grupo"], []).append(t)
    return render_template("ajuda/inicio.html", q=q, grupos=grupos, dicas=[d for d in textos.DICAS if not q or _tem(q, *d)],
                           duvidas=[d for d in textos.DUVIDAS if not q or _tem(q, *d)],
                           passos=_primeiros_passos() if seguranca.pode("admin") and not q else [])


@bp.get("/<topico>")
def ver(topico):
    meus = _meus()
    t = next((x for x in meus if x["id"] == topico), None)
    if not t:
        abort(404)
    return render_template("ajuda/ver.html", t=t, outros=[x for x in meus if x["grupo"] == t["grupo"] and x is not t])
