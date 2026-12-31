"""Login, sessão, permissão, auditoria e cabeçalhos.

Quem protege é o servidor: toda rota passa por `antes()`, e rota que não estiver
em PERMISSAO é recusada.
"""
import hashlib
import json
import logging
import re
import secrets
import smtplib
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.parse import urlsplit

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for
from sqlalchemy import text
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .util import ErroNegocio

log = logging.getLogger("erp")
NIVEL = {"vendedor": 1, "gerente": 2, "admin": 3}
LIVRE, LOGADO, VENDEDOR, GERENTE, ADMIN = "livre", "logado", "vendedor", "gerente", "admin"
PRINCIPAL = "principal"        # o único administrador que gera mensalidade e bloqueia loja

# Mapa único de permissão: endpoint -> perfil mínimo.
PERMISSAO = {
    "static": LIVRE, "saude": LIVRE, "acesso.entrar": LIVRE, "acesso.definir_senha": LIVRE,
    "acesso.sair": LOGADO, "acesso.trocar_senha": LOGADO, "acesso.escolher_loja": LOGADO,
    "vendas.inicio": VENDEDOR, "vendas.mais": VENDEDOR,
    "vendas.nova": VENDEDOR, "vendas.gravar": VENDEDOR, "vendas.api_produtos": VENDEDOR,
    "vendas.api_clientes": VENDEDOR, "vendas.api_novo_cliente": VENDEDOR, "vendas.lista": VENDEDOR,
    "vendas.ver": VENDEDOR, "vendas.recibo": VENDEDOR, "vendas.cancelar": VENDEDOR,
    "vendas.entrega": VENDEDOR, "vendas.trocar": VENDEDOR, "vendas.trocas": VENDEDOR,
    "produtos.lista": VENDEDOR, "produtos.ver": VENDEDOR, "produtos.foto": VENDEDOR,
    "produtos.novo": GERENTE, "produtos.editar": GERENTE, "produtos.nova_variacao": GERENTE,
    "produtos.editar_variacao": GERENTE, "produtos.corrigir_custo": GERENTE, "produtos.limpar_grade": GERENTE, "produtos.enviar_foto": GERENTE, "produtos.criar_opcao": GERENTE,
    "produtos.cadastros": GERENTE, "produtos.mudar_item": GERENTE, "produtos.apagar_item": GERENTE, "produtos.fornecedor": GERENTE, "produtos.etiquetas": GERENTE,
    "estoque.lista": VENDEDOR, "estoque.extrato": VENDEDOR, "estoque.ajustar": GERENTE,
    "estoque.transferencias": GERENTE, "estoque.nova_transferencia": GERENTE,
    "estoque.receber_transferencia": GERENTE, "estoque.cancelar_transferencia": GERENTE,
    "clientes.lista": VENDEDOR, "clientes.novo": VENDEDOR, "clientes.ver": VENDEDOR,
    "clientes.salvar": VENDEDOR, "clientes.receber": VENDEDOR, "clientes.crediario": VENDEDOR,
    "caixa.inicio": VENDEDOR, "caixa.abrir": VENDEDOR, "caixa.movimentar": VENDEDOR,
    "caixa.fechar": VENDEDOR, "caixa.ver": GERENTE, "caixa.apagar": ADMIN,
    "compras.lista": GERENTE, "compras.nova": GERENTE, "compras.ver": GERENTE,
    "compras.receber": GERENTE, "compras.cancelar": GERENTE,
    "financeiro.contas": GERENTE, "financeiro.nova_conta": GERENTE, "financeiro.pagar": GERENTE,
    "ajuda.inicio": VENDEDOR, "ajuda.ver": VENDEDOR,
    "relatorios.ver": GERENTE,
    "admin.usuarios": ADMIN, "admin.novo_usuario": ADMIN, "admin.salvar_usuario": ADMIN,
    "admin.link_senha": ADMIN, "admin.lojas": ADMIN, "admin.salvar_loja": ADMIN, "admin.novo_caixa": ADMIN, "admin.apagar_caixa": ADMIN,
    "admin.formas": ADMIN, "admin.salvar_forma": ADMIN, "admin.auditoria": ADMIN,
    "acerto.inicio": GERENTE, "acerto.pagar": GERENTE,
    "mensalidades.da_loja": GERENTE,
    "mensalidades.inicio": PRINCIPAL, "mensalidades.gerar": PRINCIPAL, "mensalidades.pix": PRINCIPAL, "mensalidades.pago": PRINCIPAL,
    "mensalidades.cancelar": PRINCIPAL, "mensalidades.desfazer": PRINCIPAL, "mensalidades.bloquear": PRINCIPAL, "mensalidades.liberar": PRINCIPAL,
}
SENHAS_COMUNS = {"admin12345", "senha12345", "1234567890", "coruripe123", "lojas12345", "abcd123456", "qwerty1234"}
HASH_FALSO = generate_password_hash(secrets.token_hex(16))


# --- quem pede ---------------------------------------------------------------
def ip():
    if current_app.config["ATRAS_DO_CLOUDFLARE"]:
        return request.headers.get("CF-Connecting-IP") or request.remote_addr
    return request.remote_addr


def pode(perfil):
    u = g.get("usuario")
    if perfil == PRINCIPAL:
        return bool(u) and u["principal"]
    return bool(u) and NIVEL[u["perfil"]] >= NIVEL[perfil]


def exigir(perfil, acao):
    if not pode(perfil):
        auditar("ACESSO_NEGADO", detalhe={"acao": acao})
        raise ErroNegocio(f"Só {perfil} pode {acao}. Peça ajuda a quem tem esse acesso.")


def quer_json():
    return request.path.startswith("/api/")


# --- auditoria ---------------------------------------------------------------
def auditar(acao, entidade=None, entidade_id=None, detalhe=None, login=None):
    """Grava em conexão separada e nunca derruba a ação principal."""
    u, loja = g.get("usuario"), g.get("loja")
    try:
        with current_app.extensions["engine"].begin() as con:
            con.execute(text(
                "INSERT INTO auditoria (usuario_id, loja_id, login, ip, acao, entidade, entidade_id, detalhe)"
                " VALUES (:u,:l,:login,CAST(:ip AS inet),:acao,:e,:eid,CAST(:d AS jsonb))"),
                {"u": u and u["id"], "l": loja and loja["id"], "login": (login or (u and u["email"]) or "")[:200],
                 "ip": ip(), "acao": acao, "e": entidade, "eid": entidade_id,
                 "d": json.dumps(detalhe, default=str, ensure_ascii=False) if detalhe else None})
    except Exception:
        log.exception("auditoria falhou: %s", acao)


def alertar(assunto, corpo):
    c = current_app.config
    log.warning("ALERTA %s: %s", assunto, corpo)
    if not (c["SMTP_HOST"] and c["ALERTA_EMAIL"]):
        return
    try:
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = f"[ERP] {assunto}", c["SMTP_USUARIO"] or c["ALERTA_EMAIL"], c["ALERTA_EMAIL"]
        m.set_content(corpo)
        with smtplib.SMTP(c["SMTP_HOST"], c["SMTP_PORTA"], timeout=10) as s:
            s.starttls()
            if c["SMTP_USUARIO"]:
                s.login(c["SMTP_USUARIO"], c["SMTP_SENHA"])
            s.send_message(m)
    except Exception:
        log.exception("alerta por e-mail falhou")


# --- login -------------------------------------------------------------------
def bloqueado(email):
    r = db.um(
        "SELECT count(*) FILTER (WHERE login = :e AND quando > coalesce((SELECT max(quando) FROM auditoria"
        "   WHERE login = :e AND acao IN ('LOGIN','SENHA_DEFINIDA')), '-infinity')) por_email,"
        " count(*) FILTER (WHERE ip = CAST(:ip AS inet)) por_ip"
        " FROM auditoria WHERE acao = 'LOGIN_FALHA' AND quando > now() - interval '15 minutes'", e=email, ip=ip())
    return r["por_email"] >= 5 or r["por_ip"] >= 30


def conferir_credencial(email, senha):
    """Devolve o usuário ou lança ErroNegocio. Usado no login e na autorização do gerente."""
    email = str(email or "").strip().lower()[:200]
    if bloqueado(email):
        auditar("LOGIN_BLOQUEADO", login=email)
        raise ErroNegocio("Muitas tentativas. Espere 15 minutos e tente de novo.")
    u = db.um("SELECT * FROM usuario WHERE email = :e", e=email)
    # O hash roda mesmo sem usuário: o tempo de resposta não revela quem existe.
    ok = check_password_hash((u and u["senha_hash"]) or HASH_FALSO, str(senha or "")[:200])
    if not (u and u["senha_hash"] and ok and u["ativo"]):
        auditar("LOGIN_FALHA", login=email)
        db.conexao().rollback()
        if bloqueado(email):
            alertar("Login bloqueado", f"5 senhas erradas para {email}, do IP {ip()}.")
        raise ErroNegocio("E-mail ou senha inválidos.")
    return u


def captcha_ok(token):
    c = current_app.config
    if not (c["TURNSTILE_SITE_KEY"] and c["TURNSTILE_SECRET"]):
        return True
    if not token:
        return False
    corpo = urllib.parse.urlencode({"secret": c["TURNSTILE_SECRET"], "response": token, "remoteip": ip()}).encode()
    try:
        with urllib.request.urlopen(  # nosec B310 - endereço fixo em https
                "https://challenges.cloudflare.com/turnstile/v0/siteverify", corpo, timeout=6) as r:
            return bool(json.load(r).get("success"))
    except Exception:
        log.exception("Turnstile fora do ar; o login segue com senha e bloqueio")
        return True


def abrir_sessao(u):
    session.clear()
    session.update(uid=u["id"], versao=u["sessao_versao"], em=int(time.time()))


def validar_senha(senha, email):
    s = str(senha or "")
    if len(s) < 10 or not re.search(r"[A-Za-z]", s) or not re.search(r"\d", s):
        raise ErroNegocio("A senha precisa de pelo menos 10 caracteres, com letras e números.")
    if len(s) > 200 or s.lower() in SENHAS_COMUNS or s.lower() == email or email.split("@")[0] == s.lower():
        raise ErroNegocio("Escolha uma senha mais difícil de adivinhar.")
    return generate_password_hash(s)


def definir_senha(usuario_id, senha, email):
    """Troca a senha e derruba as outras sessões. Devolve a nova versão."""
    return db.valor("UPDATE usuario SET senha_hash = :h, trocar_senha = false, sessao_versao = sessao_versao + 1"
                    " WHERE id = :id RETURNING sessao_versao", h=validar_senha(senha, email), id=usuario_id)


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def criar_link(usuario_id, tipo):
    """Link de uso único; no banco fica só o hash."""
    token = secrets.token_urlsafe(32)
    db.executar("UPDATE token_acesso SET usado_em = now() WHERE usuario_id = :u AND usado_em IS NULL", u=usuario_id)
    db.executar("INSERT INTO token_acesso (usuario_id, tipo, token_hash, expira_em) VALUES (:u,:t,:h,:x)",
                u=usuario_id, t=tipo, h=hash_token(token), x=datetime.now(timezone.utc) + timedelta(days=2))
    return url_for("acesso.definir_senha", token=token, _external=True)


# --- cada requisição ---------------------------------------------------------
def _mesma_origem():
    origem = request.headers.get("Origin") or request.headers.get("Referer")
    return bool(origem) and urlsplit(origem).netloc == request.host


def _carregar_sessao():
    g.usuario = g.loja = None
    g.lojas = []
    uid = session.get("uid")
    if not uid:
        return
    u = db.um("SELECT id, nome, email, perfil, principal, desconto_max_pct, sessao_versao, trocar_senha, ativo"
              " FROM usuario WHERE id = :id", id=uid)
    vencida = time.time() - session.get("em", 0) > current_app.config["SESSAO_HORAS"] * 3600
    if not u or not u["ativo"] or u["sessao_versao"] != session.get("versao") or vencida:
        session.clear()
        return
    g.usuario = u
    g.lojas = db.todos("SELECT l.* FROM loja l WHERE l.ativa AND (:adm OR EXISTS (SELECT 1 FROM usuario_loja ul"
                       " WHERE ul.loja_id = l.id AND ul.usuario_id = :u)) ORDER BY l.nome",
                       adm=u["perfil"] == "admin", u=uid)
    g.loja = next((x for x in g.lojas if x["id"] == session.get("loja")), None)
    if not g.loja and len(g.lojas) == 1:
        g.loja = g.lojas[0]


def antes():
    if request.endpoint == "static":
        return None
    if request.endpoint is None:
        g.usuario = g.loja = None
        g.lojas = []
        return None                                   # 404 ou 405 do Flask
    if request.method not in ("GET", "HEAD", "OPTIONS") and not _mesma_origem():
        g.usuario = g.loja = None
        abort(403)
    _carregar_sessao()
    minimo = PERMISSAO.get(request.endpoint)
    if minimo == LIVRE:
        return None
    if not g.usuario:
        if quer_json():
            return jsonify(erro="Sua sessão terminou. Entre de novo."), 401
        proximo = request.full_path.rstrip("?") if request.method == "GET" else None
        return redirect(url_for("acesso.entrar", proximo=proximo))
    if minimo is None or (minimo != LOGADO and not pode(minimo)):
        auditar("ACESSO_NEGADO", detalhe={"rota": request.endpoint})
        abort(403)
    if g.usuario["trocar_senha"] and request.endpoint not in ("acesso.trocar_senha", "acesso.sair"):
        return redirect(url_for("acesso.trocar_senha"))
    if not g.loja and minimo != LOGADO and not request.endpoint.startswith("admin."):
        return redirect(url_for("acesso.escolher_loja"))
    if minimo != LOGADO and not pode(PRINCIPAL):
        if not g.loja and any(x["bloqueada_em"] for x in g.lojas):     # sem loja escolhida não se foge do bloqueio
            return redirect(url_for("acesso.escolher_loja"))
        if g.loja and g.loja["bloqueada_em"]:
            from .rotas.mensalidades import tela_bloqueada
            return tela_bloqueada()
    return None


def depois(r):
    turnstile = " https://challenges.cloudflare.com" if current_app.config["TURNSTILE_SITE_KEY"] else ""
    h = r.headers
    h["Content-Security-Policy"] = (
        f"default-src 'self'; script-src 'self'{turnstile}; frame-src 'self'{turnstile}; img-src 'self' data: blob:;"
        " object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
    h["X-Frame-Options"] = "DENY"
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    if current_app.config["SESSION_COOKIE_SECURE"]:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if request.endpoint != "static":
        h.setdefault("Cache-Control", "no-store")
        r.vary.add("Cookie")
    return r


def proximo_seguro(destino):
    """Só caminhos do próprio sistema."""
    if destino and destino.startswith("/") and not destino.startswith(("//", "/\\")) and "\n" not in destino:
        return destino
    return url_for("vendas.inicio")


def erro_na_tela(e):
    """ErroNegocio em qualquer rota: JSON na API, aviso na tela no resto."""
    if quer_json():
        return jsonify(erro=str(e)), 400
    flash(str(e), "erro")
    volta = urlsplit(request.headers.get("Referer", ""))
    if volta.netloc == request.host and request.method == "POST":
        destino = volta.path + (f"?{volta.query}" if volta.query else "")
        return redirect(proximo_seguro(destino))
    return redirect(url_for("vendas.inicio"))
