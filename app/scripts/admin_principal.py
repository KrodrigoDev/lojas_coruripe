"""Troca o administrador principal, que gera as mensalidades e bloqueia lojas.

    python -m app.scripts.admin_principal pessoa@email.com
"""
import sys

from .. import create_app, db


def main():
    if len(sys.argv) != 2:
        print("Informe o e-mail do administrador.")
        return 1
    email = sys.argv[1].strip().lower()
    with create_app().app_context(), db.tx():
        uid = db.valor("SELECT id FROM usuario WHERE email = :e AND perfil = 'admin' AND ativo", e=email)
        if not uid:
            print("Não há administrador ativo com esse e-mail.")
            return 1
        db.executar("UPDATE usuario SET principal = false WHERE principal")
        db.executar("UPDATE usuario SET principal = true WHERE id = :u", u=uid)
        db.executar("INSERT INTO auditoria (login, acao) VALUES (:e, 'PRINCIPAL_ALTERADO')", e=email)
    print(f"{email} agora é o administrador principal.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
