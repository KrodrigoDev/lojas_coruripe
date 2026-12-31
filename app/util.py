"""Dinheiro, datas, textos e exportação."""
import csv
import io
import re
import unicodedata
import uuid
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from flask import Response, g
from markupsafe import Markup, escape

CENTAVO = Decimal("0.01")


class ErroNegocio(Exception):
    """Erro que a pessoa pode resolver; a mensagem vai para a tela."""


def centavos(v):
    return Decimal(v).quantize(CENTAVO, ROUND_HALF_UP)


def ler_decimal(texto, campo="valor", minimo=Decimal(0), vazio=None, maximo=Decimal("9999999.99")):
    """Aceita 1.234,56 ou 1234.56. Vazio devolve `vazio` (ou erro, se for None)."""
    t = str(texto if texto is not None else "").replace("R$", "").replace("%", "").strip()
    if not t:
        if vazio is None:
            raise ErroNegocio(f"Informe {campo}.")
        return vazio
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        v = Decimal(t)
    except InvalidOperation:
        raise ErroNegocio(f"Confira {campo}: use só números, como 59,90.") from None
    if not v.is_finite() or v < minimo or v > maximo:
        raise ErroNegocio(f"Confira {campo}: o número está fora do permitido.")
    return centavos(v)


def ler_inteiro(texto, campo="quantidade", minimo=0, vazio=None, maximo=1_000_000):
    t = str(texto if texto is not None else "").strip()
    if not t:
        if vazio is None:
            raise ErroNegocio(f"Informe {campo}.")
        return vazio
    if not re.fullmatch(r"-?\d{1,9}", t) or not minimo <= int(t) <= maximo:
        raise ErroNegocio(f"Confira {campo}: use um número inteiro válido.")
    return int(t)


def ler_id(texto, campo="item", obrigatorio=True):
    t = str(texto if texto is not None else "").strip()
    if not t and not obrigatorio:
        return None
    if not re.fullmatch(r"\d{1,18}", t):
        raise ErroNegocio(f"Escolha {campo}.")
    return int(t)


def ler_data(texto, campo="data", obrigatorio=True):
    t = str(texto or "").strip()
    if not t and not obrigatorio:
        return None
    try:
        return date.fromisoformat(t)
    except ValueError:
        raise ErroNegocio(f"Informe {campo}.") from None


def ler_texto(texto, campo="texto", obrigatorio=True, maximo=200):
    t = " ".join(str(texto or "").split())
    if not t:
        if obrigatorio:
            raise ErroNegocio(f"Informe {campo}.")
        return None
    if len(t) > maximo:
        raise ErroNegocio(f"{campo[:1].upper()}{campo[1:]}: use até {maximo} caracteres.")
    return t


def ler_uuid(texto):
    try:
        return str(uuid.UUID(str(texto)))
    except ValueError:
        raise ErroNegocio("Atualize a página e tente de novo.") from None


def ler_email(texto, obrigatorio=True):
    t = str(texto or "").strip().lower()
    if not t and not obrigatorio:
        return None
    if len(t) > 200 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", t):
        raise ErroNegocio("Informe um e-mail válido.")
    return t


def simples(texto):
    """Minúsculas e sem acento, para buscar."""
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if not unicodedata.combining(c))


def so_digitos(texto):
    return re.sub(r"\D", "", str(texto or "")) or None


# --- datas no horário da loja ------------------------------------------------
def fuso():
    loja = getattr(g, "loja", None)
    return ZoneInfo(loja["fuso"] if loja else "America/Maceio")


def hoje():
    return datetime.now(fuso()).date()


def ler_periodo(args, padrao=7):
    """Lê ?de=&ate= ou ?p=hoje|ontem|7|30|90."""
    fim = hoje()
    p = args.get("p", "")
    if p == "ontem":
        return fim - timedelta(1), fim - timedelta(1), p
    if p in ("hoje", "7", "30", "90"):
        return fim - timedelta((1 if p == "hoje" else int(p)) - 1), fim, p
    try:
        de, ate = date.fromisoformat(args.get("de", "")), date.fromisoformat(args.get("ate", ""))
        return min(de, ate), max(de, ate), "escolher"
    except ValueError:
        return fim - timedelta(padrao - 1), fim, str(padrao)


# --- filtros das telas -------------------------------------------------------
def brl(v):
    if v is None:
        return "-"
    v = centavos(v)
    t = f"{abs(v):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{'-' if v < 0 else ''}R$ {t}"


def numero(v):
    """Para preencher campo de valor: 1234,56."""
    return "" if v is None else f"{centavos(v):.2f}".replace(".", ",")


def pct(v):
    return f"{Decimal(v or 0):.1f}%".replace(".", ",")


def dh(v):
    return v.astimezone(fuso()).strftime("%d/%m/%Y %H:%M") if v else "-"


def hora(v):
    return v.astimezone(fuso()).strftime("%H:%M") if v else "-"


def dia(v):
    if not v:
        return "-"
    return (v.astimezone(fuso()) if isinstance(v, datetime) else v).strftime("%d/%m/%Y")


def negrito(t):
    """**palavra** vira negrito; o resto do texto é escapado."""
    return Markup(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", str(escape(t))))   # nosec B704 - escapado antes


# --- exportação --------------------------------------------------------------
def sem_formula(v):
    """Impede que um texto vire fórmula ao abrir no Excel."""
    if isinstance(v, str) and v.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v


def planilha(nome, colunas, linhas):
    """CSV que o Excel em português abre direto."""
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";")
    w.writerow(colunas)
    for linha in linhas:
        w.writerow([numero(v) if isinstance(v, Decimal) else dh(v) if isinstance(v, datetime)
                    else dia(v) if isinstance(v, date) else "" if v is None else sem_formula(v) for v in linha])
    return Response("\ufeff" + saida.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'})
