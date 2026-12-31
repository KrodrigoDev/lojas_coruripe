"""Aplica as migrações no schema erp, com a mesma DATABASE_URL do sistema."""
from alembic import context
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.config import url_do_banco


def conectar():
    """Conecta ou sai com uma frase que diz o que fazer, sem mostrar a senha."""
    url = make_url(url_do_banco())
    try:
        return create_engine(url).connect()
    except OperationalError as e:
        erro = str(e.orig).strip()
    onde = f"{url.host or 'localhost'}:{url.port or 5432}"
    if f'"{url.database}"' in erro and ("does not exist" in erro or "não existe" in erro):
        ajuda = (f'O banco "{url.database}" ainda não existe em {onde}. No pgAdmin, conecte no banco postgres e rode:\n\n'
                 f'    CREATE DATABASE "{url.database}" OWNER "{url.username}";')
    elif "password" in erro or "senha" in erro:
        ajuda = f'O servidor {onde} recusou o usuário "{url.username}". Confira usuário e senha na DATABASE_URL do .env.'
    else:
        ajuda = f"Não consegui conectar em {onde}. Confira a DATABASE_URL do .env e se o servidor está no ar."
    raise SystemExit(f"\n{ajuda}\n\nMensagem do banco: {erro}\n")


with conectar() as con:
    if not con.execute(text("SELECT 1 FROM pg_namespace WHERE nspname = 'erp'")).first():
        con.execute(text("CREATE SCHEMA erp"))
    con.commit()
    context.configure(connection=con, version_table_schema="erp")
    with context.begin_transaction():
        context.run_migrations()
