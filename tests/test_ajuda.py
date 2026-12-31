import re
from pathlib import Path

from app import ajuda

RAIZ = Path(ajuda.__file__).parent


def test_botoes_citados_existem_nas_telas(app):
    telas = "\n".join(p.read_text(encoding="utf-8") for p in [*RAIZ.glob("templates/**/*.html"), *RAIZ.glob("static/js/*.js"), RAIZ / "rotas/relatorios.py",
                                                            RAIZ.parent / "migrations/versions/0001_inicial.sql"] if "ajuda" not in p.parts)
    citados = {b for t in ajuda.TOPICOS for x in (*t["passos"], *t["dicas"]) for b in re.findall(r"\*\*(.+?)\*\*", x)}
    citados -= {"Cancelar venda", "90 dias ou mais"}      # montados na hora pela tela
    faltando = sorted(b for b in citados if not re.search(rf"(?<![\w ]){re.escape(b)}(?![\w])", telas))
    assert not faltando, faltando


def test_icones_e_ids(app):
    icones = (RAIZ / "static/icones.svg").read_text()
    assert len({t["id"] for t in ajuda.TOPICOS}) == len(ajuda.TOPICOS)
    assert all(f'id="{t["icone"]}"' in icones for t in ajuda.TOPICOS)


def test_cada_perfil_ve_o_seu(w):
    niveis = {"vendedor": 1, "gerente": 2, "admin": 3}
    for c, nivel in ((w.vera, 1), (w.gil, 2), (w.ana, 3)):
        inicio = c.get("/ajuda").text
        for t in ajuda.TOPICOS:
            pode = niveis[t["perfil"]] <= nivel
            assert c.get(f"/ajuda/{t['id']}").status_code == (200 if pode else 404), t["id"]
            assert (f'/ajuda/{t["id"]}"' in inicio) == pode
            if pode:      # o botão do tutorial leva a uma tela que a pessoa pode abrir
                from flask import url_for
                with w.app.test_request_context():
                    destino = url_for(t["ir"][0])
                assert c.get(destino).status_code == 200, t["id"]
    assert "Primeiros passos" in w.ana.get("/ajuda").text and "Primeiros passos" not in w.vera.get("/ajuda").text


def test_busca(w):
    assert "Trocar ou devolver uma peça" in w.vera.get("/ajuda?q=DEVOLUCAO peca").text or "Trocar ou devolver uma peça" in w.vera.get("/ajuda?q=vale troca").text
    assert "Pedido e orçamento" in w.vera.get("/ajuda?q=orcamento").text
    assert "Nada encontrado" in w.vera.get("/ajuda?q=xyzabc").text
    assert "<script>alert" not in w.vera.get("/ajuda?q=<script>alert(1)</script>").text


def test_primeiros_passos_acompanham_a_loja(w):
    assert "3 de 6 feitos" in w.ana.get("/ajuda").text
    w.venda()
    assert "4 de 6 feitos" in w.ana.get("/ajuda").text
