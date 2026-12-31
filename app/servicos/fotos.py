"""Fotos dos produtos, guardadas no banco em dois tamanhos.

Ficam numa tabela só delas: nenhuma busca de produto carrega imagem.
"""
import io

from PIL import Image, ImageOps, UnidentifiedImageError

from .. import db
from ..util import ErroNegocio

Image.MAX_IMAGE_PIXELS = 50_000_000
GRANDE, MINIATURA = 1000, 480           # maior lado, em pixels
TIPO = "image/webp"


def preparar(dados):
    """Confere pelo conteúdo e grava de novo em WebP: nada do arquivo original sobra (nem o local da foto)."""
    try:
        img = Image.open(io.BytesIO(dados), formats=["JPEG", "PNG", "WEBP"])
        img.draft("RGB", (2 * GRANDE, 2 * GRANDE))          # JPEG enorme já abre reduzido: gasta menos memória
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ErroNegocio("Use uma foto JPG, PNG ou WebP.") from None

    def reduzir(lado, qualidade):
        copia, saida = img.copy(), io.BytesIO()
        copia.thumbnail((lado, lado), Image.Resampling.LANCZOS)
        copia.save(saida, "WEBP", quality=qualidade, method=4)
        return saida.getvalue()

    return reduzir(GRANDE, 80), reduzir(MINIATURA, 75)


def trocar(produto_id, foto):
    """Dentro de uma transação já aberta. A foto anterior é apagada."""
    db.executar("SELECT 1 FROM produto WHERE id = :p FOR UPDATE", p=produto_id)
    db.executar("DELETE FROM produto_foto WHERE produto_id = :p AND cor_id IS NULL", p=produto_id)
    fid = db.valor("INSERT INTO produto_foto (produto_id) VALUES (:p) RETURNING id", p=produto_id)
    db.executar("INSERT INTO produto_foto_conteudo (foto_id, grande, miniatura) VALUES (:f,:g,:m)", f=fid, g=foto[0], m=foto[1])


def ler(foto_id, miniatura):
    coluna = "miniatura" if miniatura else "grande"
    return db.valor(f"SELECT {coluna} FROM produto_foto_conteudo WHERE foto_id = :f", f=foto_id)
