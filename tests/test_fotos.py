import io
import os
import subprocess
import sys

from conftest import ORIGEM
from PIL import Image


def imagem(cor="red", tam=(1600, 1200), formato="PNG", **k):
    b = io.BytesIO()
    Image.new("RGB", tam, cor).save(b, formato, **k)
    b.seek(0)
    return b


def enviar(w, arquivo, c=None, nome="a.jpg"):
    return (c or w.gil).post("/produtos/1/foto", data={"foto": (arquivo, nome)}, headers=ORIGEM)


def test_foto_no_banco_em_dois_tamanhos(w):
    enviar(w, io.BytesIO(b"<script>oi</script>"))
    assert w.um("SELECT count(*) FROM produto_foto") == 0
    assert enviar(w, imagem(), w.vera).status_code == 403
    enviar(w, imagem())
    g, m = w.vera.get("/fotos/1"), w.vera.get("/fotos/1/1")
    assert g.mimetype == m.mimetype == "image/webp" and "immutable" in g.headers["Cache-Control"] and "private" in g.headers["Cache-Control"]
    assert Image.open(io.BytesIO(g.data)).size == (1000, 750) and Image.open(io.BytesIO(m.data)).size == (480, 360)
    assert w.app.test_client().get("/fotos/1").status_code == 302 and w.vera.get("/fotos/99").status_code == 404
    assert "/fotos/1/1" in w.vera.get("/produtos").text and w.vera.get("/api/produtos").json["produtos"][0]["foto"] == "/fotos/1/1"


def test_trocar_apaga_a_anterior(w):
    enviar(w, imagem())
    enviar(w, imagem("blue"))
    assert w.um("SELECT count(*) FROM produto_foto") == 1 and w.um("SELECT count(*) FROM produto_foto_conteudo") == 1
    assert w.vera.get("/fotos/1").status_code == 404
    assert Image.open(io.BytesIO(w.vera.get("/fotos/2").data)).getpixel((5, 5))[2] > 200


def test_foto_deitada_e_sem_dados_do_original(w):
    ex = Image.Exif()
    ex[0x0112], ex[0x010E] = 6, "endereço secreto"          # girada pelo celular
    enviar(w, imagem(formato="JPEG", tam=(1200, 800), exif=ex))
    dados = w.vera.get("/fotos/1").data
    assert Image.open(io.BytesIO(dados)).size == (667, 1000) and b"secreto" not in dados


def test_foto_ruim_nao_deixa_produto_pela_metade(w):
    w.gil.post("/produtos/novo", data={"nome": "Saia", "preco_venda": "50", "categoria_id": w.um("SELECT id FROM categoria WHERE nome='Saia'"),
                                       "foto": (io.BytesIO(b"nada"), "x.jpg")}, headers=ORIGEM)
    assert w.um("SELECT count(*) FROM produto") == 1


def test_migracao_traz_fotos_da_pasta(app, tmp_path):
    """Quem já tinha foto em pasta não perde; arquivo que sumiu não derruba a migração."""
    from sqlalchemy import text
    (tmp_path / "velha.jpg").write_bytes(imagem(formato="JPEG").read())
    with app.extensions["engine"].begin() as c:
        c.execute(text("DROP TABLE produto_foto_conteudo"))
        c.execute(text("UPDATE alembic_version SET version_num = '0003'"))
        c.execute(text("INSERT INTO produto (codigo, nome, preco_venda) VALUES ('1','A',1),('2','B',1)"))
        c.execute(text("INSERT INTO produto_foto (produto_id, arquivo) VALUES (1,'velha.jpg'),(2,'sumiu.jpg')"))
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "0004"], check=True, capture_output=True, env={**os.environ, "PASTA_FOTOS": str(tmp_path)})
    with app.extensions["engine"].begin() as c:
        assert c.execute(text("SELECT foto_id FROM produto_foto_conteudo")).all() == [(1,)]
        assert c.execute(text("SELECT arquivo FROM produto_foto ORDER BY id")).all() == [(None,), ("sumiu.jpg",)]
