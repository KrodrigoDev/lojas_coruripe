"""Cria o primeiro administrador e a primeira loja.

    python -m app.scripts.criar_admin
No servidor, também aceita ADMIN_EMAIL, ADMIN_SENHA e ADMIN_LOJA (a senha vira provisória).
"""
import getpass
import os
import sys

from .. import create_app, db, seguranca
from ..util import ErroNegocio, ler_email, ler_texto


def main():
    app = create_app()
    with app.app_context():
        if db.valor("SELECT 1 FROM usuario WHERE perfil = 'admin' AND ativo LIMIT 1"):
            print("Já existe um administrador. Nada foi feito.")
            return 0
        por_variavel = bool(os.getenv("ADMIN_SENHA"))
        if not por_variavel and not sys.stdin.isatty():
            print("Sem administrador. Rode: python -m app.scripts.criar_admin")
            return 0
        try:
            email = ler_email(os.getenv("ADMIN_EMAIL") or input("E-mail do administrador: "))
            nome = "Administrador" if por_variavel else ler_texto(input("Nome: "), "o nome")
            loja = ler_texto(os.getenv("ADMIN_LOJA") or ("Loja 1" if por_variavel else input("Nome da loja: ")), "o nome da loja")
            senha = os.getenv("ADMIN_SENHA") or getpass.getpass("Senha (10 ou mais, com letras e números): ")
            if not por_variavel and senha != getpass.getpass("Repita a senha: "):
                raise ErroNegocio("As senhas não são iguais.")
            with db.tx():
                db.executar("INSERT INTO usuario (nome, email, perfil, desconto_max_pct, senha_hash, trocar_senha, principal)"
                            " VALUES (:n,:e,'admin',100,:h,:t, NOT EXISTS (SELECT 1 FROM usuario WHERE principal))",
                            n=nome, e=email, h=seguranca.validar_senha(senha, email), t=por_variavel)
                if not db.valor("SELECT 1 FROM loja LIMIT 1"):
                    lid = db.valor("INSERT INTO loja (nome) VALUES (:n) RETURNING id", n=loja)
                    db.executar("INSERT INTO caixa (loja_id, nome) VALUES (:l,'Caixa 1')", l=lid)
        except ErroNegocio as e:
            print(e)
            return 1
        print(f"Pronto. Entre com {email}.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
