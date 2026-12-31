"""Configuração vinda do .env (no computador) ou das variáveis do servidor."""
import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")


def _ligado(nome):
    return os.getenv(nome, "").strip().lower() in ("1", "true", "sim")


def url_do_banco():
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("Preencha DATABASE_URL no arquivo .env (veja o .env.example).")
    for antigo in ("postgresql://", "postgres://"):
        if url.startswith(antigo):
            url = "postgresql+psycopg://" + url[len(antigo):]
    return url


def carregar():
    chave = os.getenv("SECRET_KEY", "").strip()
    if len(chave) < 32:
        raise RuntimeError("Preencha SECRET_KEY no .env com pelo menos 32 caracteres (veja o .env.example).")
    proxy = _ligado("ATRAS_DE_PROXY")
    return {
        "DATABASE_URL": url_do_banco(),
        "SECRET_KEY": chave,
        "SESSAO_HORAS": int(os.getenv("SESSAO_HORAS") or 12),
        "ATRAS_DE_PROXY": proxy,
        "ATRAS_DO_CLOUDFLARE": _ligado("ATRAS_DO_CLOUDFLARE"),
        "TURNSTILE_SITE_KEY": os.getenv("TURNSTILE_SITE_KEY", "").strip(),
        "TURNSTILE_SECRET": os.getenv("TURNSTILE_SECRET", "").strip(),
        "PASTA_FOTOS": os.getenv("PASTA_FOTOS", "").strip() or str(RAIZ / "data" / "fotos"),
        "SESSION_COOKIE_NAME": "erp_sessao",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": _ligado("COOKIE_SEGURO") or proxy,
        "MAX_CONTENT_LENGTH": 8 * 1024 * 1024,
        "ALERTA_EMAIL": os.getenv("ALERTA_EMAIL", "").strip(),
        "SMTP_HOST": os.getenv("SMTP_HOST", "").strip(),
        "SMTP_PORTA": int(os.getenv("SMTP_PORTA") or 587),
        "SMTP_USUARIO": os.getenv("SMTP_USUARIO", "").strip(),
        "SMTP_SENHA": os.getenv("SMTP_SENHA", ""),
    }
