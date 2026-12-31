"""Mensalidade do sistema: quem cobra é o administrador principal, quem paga é a loja."""
import re
from datetime import date

from flask import g

from .. import db
from ..util import ErroNegocio, hoje

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
CHAVE_PIX = (r"\d{11}", r"\d{3}\.\d{3}\.\d{3}-\d{2}", r"\d{14}", r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", r"\+55\d{10,11}",
             r"[^@\s]+@[^@\s]+\.[^@\s]+", r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def mes(d):
    return f"{MESES[d.month - 1]} de {d.year}"


def somar_meses(d, n):
    m = d.year * 12 + d.month - 1 + n
    return date(m // 12, m % 12 + 1, 1)


def cobranca():
    return db.um("SELECT * FROM cobranca")


def salvar_pix(chave, nome, contato):
    if len(chave) > 77 or not any(re.fullmatch(p, chave) for p in CHAVE_PIX):
        raise ErroNegocio("Confira a chave Pix: use CPF, CNPJ, e-mail, celular com +55 e DDD ou a chave aleatória.")
    with db.tx():
        db.executar("INSERT INTO cobranca (pix_chave, pix_nome, contato) VALUES (:c,:n,:t)"
                    " ON CONFLICT (id) DO UPDATE SET pix_chave = :c, pix_nome = :n, contato = :t", c=chave, n=nome, t=contato)


def gerar(referencia, linhas):
    """linhas: [(loja_id, valor, vencimento)], cada loja com o seu."""
    if not linhas:
        raise ErroNegocio("Marque pelo menos uma loja.")
    if not cobranca():
        raise ErroNegocio("Cadastre a sua chave Pix antes de gerar a mensalidade.")
    with db.tx():
        for loja_id, valor, vencimento in linhas:
            loja = db.um("SELECT nome FROM loja WHERE id = :l AND ativa FOR UPDATE", l=loja_id)
            if not loja:
                raise ErroNegocio("Escolha uma loja ativa.")
            if vencimento < hoje():
                raise ErroNegocio(f"{loja['nome']}: a data limite já passou.")
            if db.valor("SELECT 1 FROM mensalidade WHERE loja_id = :l AND referencia = :r AND cancelada_em IS NULL", l=loja_id, r=referencia):
                raise ErroNegocio(f"{loja['nome']} já tem a mensalidade de {mes(referencia)}. Cancele a anterior para gerar outra.")
            db.executar("INSERT INTO mensalidade (loja_id, referencia, valor, vencimento, criado_por) VALUES (:l,:r,:v,:d,:u)",
                        l=loja_id, r=referencia, v=valor, d=vencimento, u=g.usuario["id"])


def _em_atraso(loja_id):
    return db.valor("SELECT count(*) FROM mensalidade WHERE loja_id = :l AND pago_em IS NULL AND cancelada_em IS NULL AND vencimento < :h",
                    l=loja_id, h=hoje())


def _mudar(mid, sql, **p):
    """Muda uma mensalidade em aberto. Sem atraso, a loja bloqueada é liberada. Devolve (mensalidade, liberou)."""
    with db.tx():
        m = db.um("SELECT m.*, l.nome loja, l.bloqueada_em FROM mensalidade m JOIN loja l ON l.id = m.loja_id WHERE m.id = :m FOR UPDATE", m=mid)
        if not m or m["pago_em"] or m["cancelada_em"]:
            raise ErroNegocio("Esta mensalidade já foi paga ou cancelada.")
        db.executar(f"UPDATE mensalidade SET {sql} WHERE id = :m", m=mid, **p)   # nosec B608 - só os textos fixos abaixo
        liberou = bool(m["bloqueada_em"]) and not _em_atraso(m["loja_id"])
        if liberou:
            db.executar("UPDATE loja SET bloqueada_em = NULL, bloqueada_por = NULL WHERE id = :l", l=m["loja_id"])
    return m, liberou


def receber(mid, quando):
    if quando > hoje():
        raise ErroNegocio("A data do pagamento não pode ser no futuro.")
    return _mudar(mid, "pago_em = :d, pago_por = :u", d=quando, u=g.usuario["id"])


def cancelar(mid):
    return _mudar(mid, "cancelada_em = now()")


def desfazer(mid):
    with db.tx():
        m = db.um("UPDATE mensalidade SET pago_em = NULL, pago_por = NULL WHERE id = :m AND pago_em IS NOT NULL RETURNING *", m=mid)
        if not m:
            raise ErroNegocio("Esta mensalidade não está paga.")
    return m


def bloquear(loja_id):
    with db.tx():
        loja = db.um("SELECT * FROM loja WHERE id = :l FOR UPDATE", l=loja_id)
        if not loja or loja["bloqueada_em"]:
            raise ErroNegocio("Esta loja já está bloqueada.")
        if not _em_atraso(loja_id):
            raise ErroNegocio("Só dá para bloquear loja com mensalidade vencida.")
        db.executar("UPDATE loja SET bloqueada_em = now(), bloqueada_por = :u WHERE id = :l", u=g.usuario["id"], l=loja_id)
    return loja


def liberar(loja_id):
    with db.tx():
        loja = db.um("UPDATE loja SET bloqueada_em = NULL, bloqueada_por = NULL WHERE id = :l AND bloqueada_em IS NOT NULL RETURNING *", l=loja_id)
        if not loja:
            raise ErroNegocio("Esta loja não está bloqueada.")
    return loja


def da_loja(loja_id, limite=12):
    linhas = db.todos("SELECT * FROM mensalidade WHERE loja_id = :l AND cancelada_em IS NULL ORDER BY referencia DESC, id DESC LIMIT :n", l=loja_id, n=limite)
    for m in linhas:
        m["mes"] = mes(m["referencia"])
        m["situacao"] = "paga" if m["pago_em"] else "atrasada" if m["vencimento"] < hoje() else "aberta"
    return linhas


def painel():
    lojas = db.todos("SELECT * FROM loja WHERE ativa OR bloqueada_em IS NOT NULL ORDER BY nome")
    for x in lojas:
        x["mensalidades"] = da_loja(x["id"])
        x["atrasadas"] = _em_atraso(x["id"])
        ultima = x["mensalidades"][0] if x["mensalidades"] else None
        x["sugerido"] = ultima and ultima["valor"]
        x["dia"] = ultima["vencimento"].day if ultima else 10
    totais = db.um("SELECT coalesce(sum(valor) FILTER (WHERE pago_em IS NULL AND vencimento >= :h), 0) a_receber,"
                   " coalesce(sum(valor) FILTER (WHERE pago_em IS NULL AND vencimento < :h), 0) atrasado,"
                   " coalesce(sum(valor) FILTER (WHERE pago_em >= date_trunc('month', CAST(:h AS date))), 0) recebido"
                   " FROM mensalidade WHERE cancelada_em IS NULL", h=hoje())
    return lojas, totais


def aviso():
    """Para o gerente e o administrador da loja: mensalidade vencida ou que vence em até 5 dias."""
    m = db.um("SELECT * FROM mensalidade WHERE loja_id = :l AND pago_em IS NULL AND cancelada_em IS NULL"
              " AND vencimento <= CAST(:h AS date) + 5 ORDER BY vencimento LIMIT 1", l=g.loja["id"], h=hoje())
    if m:
        m["mes"], m["atrasada"] = mes(m["referencia"]), m["vencimento"] < hoje()
    return m
