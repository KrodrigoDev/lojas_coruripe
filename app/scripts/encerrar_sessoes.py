"""Incidente: derruba sessões.

    python -m app.scripts.encerrar_sessoes pessoa@loja.com --desativar
    python -m app.scripts.encerrar_sessoes --todos
"""
import argparse
import sys

from .. import create_app, db


def main():
    a = argparse.ArgumentParser()
    a.add_argument("email", nargs="?")
    a.add_argument("--todos", action="store_true")
    a.add_argument("--desativar", action="store_true")
    o = a.parse_args()
    if bool(o.email) == o.todos or (o.todos and o.desativar):
        a.error("Informe um e-mail ou use --todos.")
    with create_app().app_context(), db.tx():
        n = db.executar("UPDATE usuario SET sessao_versao = sessao_versao + 1, ativo = ativo AND NOT :d WHERE :t OR email = :e",
                        d=o.desativar, t=o.todos, e=(o.email or "").strip().lower()).rowcount
        db.executar("INSERT INTO auditoria (login, acao) VALUES (:l,'SESSOES_ENCERRADAS')", l=o.email or "todos")
    print(f"{n} usuário(s) desconectado(s).")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main())
