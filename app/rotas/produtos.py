import io
import re
import uuid
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, send_from_directory, url_for
from PIL import Image, ImageOps, UnidentifiedImageError

from .. import db, seguranca
from ..servicos import catalogo
from ..util import ErroNegocio, ler_data, ler_decimal, ler_email, ler_id, ler_inteiro, ler_texto, so_digitos

bp = Blueprint("produtos", __name__)
POR_PAGINA = 48
Image.MAX_IMAGE_PIXELS = 50_000_000
CEM = ler_decimal("100")


def _opcoes():
    cats = db.todos("SELECT c.id, c.nome, c.pai_id, p.nome pai FROM categoria c LEFT JOIN categoria p ON p.id = c.pai_id ORDER BY sem_acento(coalesce(p.nome, c.nome)), p.nome NULLS FIRST, sem_acento(c.nome)")
    return {"categorias": cats, "marcas": db.todos("SELECT * FROM marca ORDER BY nome"), "cores": db.todos("SELECT * FROM cor ORDER BY nome"),
            "tamanhos": db.todos("SELECT * FROM tamanho ORDER BY min(id) OVER (PARTITION BY grade), ordem"), "fornecedores": db.todos("SELECT id, nome FROM fornecedor WHERE ativo ORDER BY nome")}


@bp.get("/produtos")
def lista():
    q, cat = request.args.get("q", ""), ler_id(request.args.get("categoria"), "a categoria", False)
    pagina, inativos = ler_inteiro(request.args.get("pagina"), minimo=1, vazio=1), request.args.get("inativos") == "1"
    linhas = catalogo.buscar(q, cat, POR_PAGINA + 1, pagina, inativos=inativos) if pagina == 1 else catalogo.buscar(q, cat, POR_PAGINA, pagina, inativos=inativos)
    return render_template("produtos/lista.html", linhas=linhas[:POR_PAGINA], tem_mais=len(linhas) >= POR_PAGINA + (pagina == 1), q=q, categoria=cat, pagina=pagina,
                           inativos=inativos, categorias=catalogo.categorias_em_uso())


def _ler_produto():
    f = request.form
    inicio, fim = ler_data(f.get("promo_inicio"), "o início", False), ler_data(f.get("promo_fim"), "o fim", False)
    if inicio and fim and fim < inicio:
        raise ErroNegocio("A promoção termina antes de começar. Confira as datas.")
    return {"nome": ler_texto(f.get("nome"), "o nome", maximo=120), "descricao": ler_texto(f.get("descricao"), "a descrição", False, 500),
            "categoria_id": catalogo.ler_subcategoria(f.get("categoria_id")), "marca_id": ler_id(f.get("marca_id"), "a marca", False),
            "preco_venda": ler_decimal(f.get("preco_venda"), "o preço de venda"),
            "preco_promocional": ler_decimal(f["preco_promocional"], "o preço promocional") if f.get("preco_promocional", "").strip() else None,
            "promo_inicio": inicio, "promo_fim": fim, "ncm": so_digitos(f.get("ncm")),
            "comissao_pct": ler_decimal(f["comissao_pct"], "a comissão", maximo=CEM) if f.get("comissao_pct", "").strip() else None}


@bp.route("/produtos/novo", methods=["GET", "POST"])
def novo():
    if request.method == "GET":
        return render_template("produtos/novo.html", **_opcoes())
    f, dados = request.form, _ler_produto()
    dados["codigo"] = ler_texto(f.get("codigo"), "o código", False, 30)
    cores = [ler_id(x) for x in dict.fromkeys(f.getlist("cor"))] or [None]
    tams = [ler_id(x) for x in dict.fromkeys(f.getlist("tamanho"))] or [None]
    if len(cores) * len(tams) > 150:
        raise ErroNegocio("São muitas combinações de uma vez. Cadastre em partes.")
    unica = len(cores) == len(tams) == 1
    grade = [(c, t, ler_inteiro(f.get(f"qtd_{c or 0}_{t or 0}"), "a quantidade", vazio=0, maximo=99999),
              ler_texto(f.get("ean"), "o código de barras", False, 20) if unica else None) for c in cores for t in tams]
    pid = catalogo.criar_produto(dados, grade, ler_decimal(f.get("custo"), "o custo", vazio=ler_decimal("0")),
                                 ler_inteiro(f.get("minimo"), "o mínimo") if f.get("minimo", "").strip() else None)
    if f.get("fornecedor_id"):
        with db.tx():
            db.executar("INSERT INTO produto_fornecedor (produto_id, fornecedor_id, principal) VALUES (:p,:f,true)", p=pid, f=ler_id(f["fornecedor_id"], "o fornecedor"))
    seguranca.auditar("PRODUTO_CRIADO", "produto", pid)
    if request.files.get("foto"):
        _salvar_foto(pid)
    flash("Produto cadastrado.", "ok")
    return redirect(url_for("produtos.ver", produto_id=pid))


def _produto(pid):
    p = db.um("SELECT p.*, m.nome marca, c.nome categoria, pai.nome categoria_pai FROM produto p LEFT JOIN marca m ON m.id = p.marca_id"
              " LEFT JOIN categoria c ON c.id = p.categoria_id LEFT JOIN categoria pai ON pai.id = c.pai_id WHERE p.id = :p", p=pid)
    if not p:
        abort(404)
    return p


@bp.get("/produtos/<int:produto_id>")
def ver(produto_id):
    return render_template(
        "produtos/ver.html", p=_produto(produto_id), variacoes=catalogo.variacoes([produto_id], g.loja["id"], so_ativas=not seguranca.pode("gerente")),
        fotos=db.todos("SELECT id FROM produto_foto WHERE produto_id = :p ORDER BY ordem, id", p=produto_id),
        vinculos=db.todos("SELECT pf.*, f.nome FROM produto_fornecedor pf JOIN fornecedor f ON f.id = pf.fornecedor_id WHERE pf.produto_id = :p ORDER BY pf.principal DESC, f.nome", p=produto_id),
        custos=catalogo.historia_do_custo(produto_id) if seguranca.pode("gerente") else [], **_opcoes())


@bp.post("/produtos/<int:produto_id>/limpar-grade")
def limpar_grade(produto_id):
    _produto(produto_id)
    n = catalogo.limpar_grade(produto_id)
    seguranca.auditar("GRADE_LIMPA", "produto", produto_id, {"pecas": n})
    flash(f"{n} combinaç{'ão saiu' if n == 1 else 'ões saíram'} da grade.", "ok")
    return redirect(url_for("produtos.ver", produto_id=produto_id))


@bp.post("/produtos/<int:produto_id>/custo")
def corrigir_custo(produto_id):
    f = request.form
    _produto(produto_id)
    novo, vid = ler_decimal(f.get("custo"), "o preço de custo"), ler_id(f.get("variacao_id"), "a peça", False)
    antes = catalogo.corrigir_custo(produto_id, novo, vid)
    peca = db.valor("SELECT sku FROM produto_variacao WHERE id = :v", v=vid) if vid else None
    seguranca.auditar("CUSTO_CORRIGIDO", "produto", produto_id, {"de": " / ".join(str(x) for x in antes), "para": novo, "peca": peca})
    flash("Custo corrigido. As vendas já feitas continuam com o custo da época.", "ok")
    return redirect(url_for("produtos.ver", produto_id=produto_id))


@bp.post("/produtos/<int:produto_id>")
def editar(produto_id):
    antes, d = _produto(produto_id), _ler_produto()
    with db.tx():
        db.executar("UPDATE produto SET nome=:nome, descricao=:descricao, categoria_id=:categoria_id, marca_id=:marca_id, preco_venda=:preco_venda,"
                    " preco_promocional=:preco_promocional, promo_inicio=:promo_inicio, promo_fim=:promo_fim, ncm=:ncm, comissao_pct=:comissao_pct, ativo=:ativo WHERE id=:id",
                    id=produto_id, ativo=request.form.get("ativo") == "1", **d)
        if "fornecedor_id" in request.form:
            novo_f = ler_id(request.form["fornecedor_id"], "o fornecedor", False)
            db.executar("DELETE FROM produto_fornecedor WHERE produto_id = :p AND principal", p=produto_id)
            if novo_f:
                db.executar("INSERT INTO produto_fornecedor (produto_id, fornecedor_id, principal) VALUES (:p,:f,true)"
                            " ON CONFLICT (produto_id, fornecedor_id) DO UPDATE SET principal = true", p=produto_id, f=novo_f)
    if antes["preco_venda"] != d["preco_venda"] or antes["preco_promocional"] != d["preco_promocional"]:
        seguranca.auditar("PRECO_ALTERADO", "produto", produto_id, {"de": antes["preco_venda"], "para": d["preco_venda"], "promocao": d["preco_promocional"]})
    flash("Produto salvo.", "ok")
    return redirect(url_for("produtos.ver", produto_id=produto_id))


@bp.post("/produtos/<int:produto_id>/variacoes")
def nova_variacao(produto_id):
    p, f = _produto(produto_id), request.form
    with db.tx():
        db.executar("SELECT 1 FROM produto WHERE id = :p FOR UPDATE", p=produto_id)
        custo = db.valor("SELECT custo_medio FROM produto_variacao WHERE produto_id = :p ORDER BY id DESC LIMIT 1", p=produto_id) or 0
        catalogo.criar_variacao(p, ler_id(f.get("cor_id"), "a cor", False), ler_id(f.get("tamanho_id"), "o tamanho", False), None,
                                ler_inteiro(f.get("quantidade"), vazio=0, maximo=99999), ler_decimal(f.get("custo"), "o custo", vazio=custo))
    flash("Cor e tamanho adicionados.", "ok")
    return redirect(url_for("produtos.ver", produto_id=produto_id))


@bp.post("/variacoes/<int:variacao_id>")
def editar_variacao(variacao_id):
    f = request.form
    with db.tx():
        pid = db.valor("UPDATE produto_variacao SET ean = :e, preco_venda = :p, ativo = :a WHERE id = :v RETURNING produto_id", e=ler_texto(f.get("ean"), "o código de barras", False, 20),
                       p=ler_decimal(f["preco_venda"], "o preço") if f.get("preco_venda", "").strip() else None, a=f.get("ativo") == "1", v=variacao_id)
    if not pid:
        abort(404)
    seguranca.auditar("VARIACAO_ALTERADA", "produto_variacao", variacao_id, {"preco": f.get("preco_venda")})
    flash("Peça salva.", "ok")
    return redirect(url_for("produtos.ver", produto_id=pid))


def _salvar_foto(pid):
    """Confere pelo conteúdo e grava de novo em JPEG: nada do arquivo original sobra."""
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(request.files["foto"].read()), formats=["JPEG", "PNG", "WEBP"])).convert("RGB")
        img.thumbnail((1000, 1000))
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ErroNegocio("Use uma foto JPG, PNG ou WebP.") from None
    pasta = Path(current_app.config["PASTA_FOTOS"])
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"{uuid.uuid4().hex}.jpg"
    img.save(pasta / nome, "JPEG", quality=82)
    with db.tx():
        ordem = db.valor("SELECT coalesce(min(ordem),1) - 1 FROM produto_foto WHERE produto_id = :p", p=pid)
        db.executar("INSERT INTO produto_foto (produto_id, arquivo, ordem) VALUES (:p,:a,:o)", p=pid, a=nome, o=ordem)


@bp.post("/produtos/<int:produto_id>/foto")
def enviar_foto(produto_id):
    _produto(produto_id)
    if not request.files.get("foto"):
        raise ErroNegocio("Escolha uma foto.")
    _salvar_foto(produto_id)
    flash("Foto salva.", "ok")
    return redirect(url_for("produtos.ver", produto_id=produto_id))


@bp.get("/fotos/<int:foto_id>")
def foto(foto_id):
    arquivo = db.valor("SELECT arquivo FROM produto_foto WHERE id = :f", f=foto_id)
    if not arquivo:
        abort(404)
    r = send_from_directory(current_app.config["PASTA_FOTOS"], arquivo)
    r.headers["Cache-Control"] = "private, max-age=604800"
    return r


def _ler_hex(texto):
    t = str(texto or "").strip()
    if t and not re.fullmatch(r"#[0-9A-Fa-f]{6}", t):
        raise ErroNegocio("Escolha a cor de novo.")
    return t or None


@bp.post("/api/opcoes/<tipo>")
def criar_opcao(tipo):
    """Cria marca, cor, categoria ou subcategoria sem sair do cadastro."""
    if tipo not in catalogo.OPCOES or tipo == "fornecedor":
        abort(404)
    d = request.get_json(silent=True) or {}
    nome = ler_texto(d.get("nome"), "o nome", maximo=60)
    with db.tx():
        if tipo in ("categoria", "subcategoria"):
            pai = ler_id(d.get("pai_id"), "a categoria", False) if tipo == "subcategoria" else None
            if tipo == "subcategoria":
                catalogo.conferir_pai(pai)
            catalogo.conferir_nome(tipo, nome, pai)
            novo_id = db.valor("INSERT INTO categoria (nome, pai_id) VALUES (:n,:p) RETURNING id", n=nome, p=pai)
        elif tipo == "cor":
            catalogo.conferir_nome(tipo, nome)
            novo_id = db.valor("INSERT INTO cor (nome, hex) VALUES (:n,:h) RETURNING id", n=nome, h=_ler_hex(d.get("hex")))
        else:
            catalogo.conferir_nome(tipo, nome)
            novo_id = db.valor(f"INSERT INTO {catalogo.OPCOES[tipo]} (nome) VALUES (:n) RETURNING id", n=nome)  # nosec B608 - tabela vem de lista fixa
    return jsonify(id=novo_id, nome=nome)


@bp.get("/cadastros")
def cadastros():
    listas = {t: catalogo.lista_com_uso(t) for t in catalogo.OPCOES}
    subs = {}
    for x in listas["subcategoria"]:
        subs.setdefault(x["pai_id"], []).append(x)
    listas["fornecedor"].sort(key=lambda f: not f["ativo"])
    return render_template("produtos/cadastros.html", listas=listas, subs=subs, fixa=catalogo.DESPESA_DO_SISTEMA)


@bp.post("/cadastros/<tipo>/<int:item_id>")
def mudar_item(tipo, item_id):
    if tipo not in catalogo.OPCOES or tipo == "fornecedor":
        abort(404)
    f, nome = request.form, ler_texto(request.form.get("nome"), "o nome", maximo=60)
    antes = catalogo.mudar_item(tipo, item_id, nome, ler_id(f.get("pai_id"), "a categoria", False), _ler_hex(f.get("hex")) if f.get("tem_cor") == "1" else None)
    seguranca.auditar("LISTA_ALTERADA", tipo, item_id, {"de": antes, "para": nome})
    flash("Alteração salva.", "ok")
    return redirect(url_for("produtos.cadastros"))


@bp.post("/cadastros/<tipo>/<int:item_id>/apagar")
def apagar_item(tipo, item_id):
    if tipo not in catalogo.OPCOES:
        abort(404)
    nome = catalogo.apagar_item(tipo, item_id)
    seguranca.auditar("LISTA_APAGADA", tipo, item_id, {"nome": nome})
    flash(f"Item apagado: {nome}.", "ok")
    return redirect(url_for("produtos.cadastros"))


@bp.post("/fornecedores")
def fornecedor():
    f = request.form
    fid = ler_id(f.get("id"), "o fornecedor", False)
    d = {"n": ler_texto(f.get("nome"), "o nome do fornecedor"), "c": so_digitos(f.get("cnpj_cpf")), "t": ler_texto(f.get("telefone"), "o telefone", False, 30), "e": ler_email(f.get("email"), False)}
    with db.tx():
        if fid:
            db.executar("UPDATE fornecedor SET nome=:n, cnpj_cpf=:c, telefone=:t, email=:e, ativo=:a WHERE id=:id", id=fid, a=f.get("ativo") == "1", **d)
        else:
            db.executar("INSERT INTO fornecedor (nome, cnpj_cpf, telefone, email) VALUES (:n,:c,:t,:e)", **d)
    flash("Fornecedor salvo.", "ok")
    return redirect(url_for("produtos.cadastros"))


@bp.get("/produtos/<int:produto_id>/etiquetas")
def etiquetas(produto_id):
    p = _produto(produto_id)
    pecas = [v for v in catalogo.variacoes([produto_id], g.loja["id"]) for _ in range(min(v["quantidade"], 60))]
    return render_template("produtos/etiquetas.html", p=p, pecas=pecas[:300], barras=_code128)


PADROES = ("212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 "
           "213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 "
           "112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 "
           "111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 "
           "124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 "
           "211232 2331112").split()


def _code128(texto):
    """Code 128 B: devolve (largura total, [(x, largura)]) para desenhar em SVG."""
    cod = [104] + [ord(c) - 32 for c in texto if 32 <= ord(c) < 127]
    cod += [(cod[0] + sum(n * c for n, c in enumerate(cod[1:], 1))) % 103, 106]
    x, barras = 10, []
    for c in cod:
        for n, larg in enumerate(PADROES[c]):
            if n % 2 == 0:
                barras.append((x, int(larg)))
            x += int(larg)
    return x + 10, barras
