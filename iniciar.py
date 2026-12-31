"""Sobe o ERP neste computador e deixa os tablets da mesma rede entrarem.

    python iniciar.py
"""
import os
import socket
import subprocess  # nosec B404 - só chama o alembic deste projeto
import sys

from waitress import serve


def endereco_na_rede():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


if __name__ == "__main__":
    # Aplica as tabelas que faltam; se não der, a mensagem já saiu na tela.
    if subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"]).returncode:  # nosec B603
        sys.exit(1)
    from wsgi import app
    porta = int(os.getenv("PORTA") or 8080)
    print(f"\n  Neste computador: http://localhost:{porta}\n  No tablet (mesma rede): http://{endereco_na_rede()}:{porta}\n")
    serve(app, host="0.0.0.0", port=porta, threads=8, ident=None)  # nosec B104 - uso na rede da loja
