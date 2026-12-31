"""Produtos e variações."""
from flask import g

from .. import db
from ..util import ErroNegocio, hoje, ler_id
from . import estoque

# Preço de agora: promoção no período; depois o preço da variação; depois o do produto.
PRECO = ("CASE WHEN p.preco_promocional IS NOT NULL AND :hoje BETWEEN coalesce(p.promo_inicio, :hoje)"
         " AND coalesce(p.promo_fim, :hoje) THEN p.preco_promocional ELSE coalesce(va.preco_venda, p.preco_venda) END")
ROTULO = "concat_ws(' ', p.nome, co.nome, nullif(ta.nome,'Único'))"
JUNTA = (" produto_variacao va JOIN produto p ON p.id = va.produto_id"
         " LEFT JOIN cor co ON co.id = va.cor_id LEFT JOIN tamanho ta ON ta.id = va.tamanho_id")
OPCOES = {"marca": "marca", "cor": "cor", "categoria": "categoria", "subcategoria": "categoria", "despesa": "despesa_categoria",
          "fornecedor": "fornecedor"}
# O que conta como vínculo de cada item: (singular, plural, tabela, coluna).
VINCULOS = {
    "categoria": [("subcategoria", "subcategorias", "categoria", "pai_id"), ("produto", "produtos", "produto", "categoria_id")],
    "subcategoria": [("produto", "produtos", "produto", "categoria_id")],
    "marca": [("produto", "produtos", "produto", "marca_id")],
    "cor": [("peça", "peças", "produto_variacao", "cor_id"), ("foto", "fotos", "produto_foto", "cor_id")],
    "despesa": [("conta", "contas", "conta_pagar", "despesa_categoria_id")],
    "fornecedor": [("produto", "produtos", "produto_fornecedor", "fornecedor_id"), ("compra", "compras", "compra", "fornecedor_id"),
                   ("conta", "contas", "conta_pagar", "fornecedor_id")],
}
DESPESA_DO_SISTEMA = "Fornecedor"      # as compras lançam a conta a pagar nesta categoria


def buscar(q="", categoria=None, limite=24, pagina=1, com_saldo_de=None, inativos=False):
    """Produtos por nome, código, etiqueta ou código de barras."""
    q = (q or "").strip()
    return db.todos(f"""
        SELECT p.id, p.codigo, p.nome, p.ativo, p.preco_venda, m.nome marca, c.nome categoria, pai.nome categoria_pai,
          (SELECT f.id FROM produto_foto f JOIN produto_foto_conteudo fc ON fc.foto_id = f.id WHERE f.produto_id = p.id ORDER BY f.ordem, f.id LIMIT 1) foto,
          (SELECT min({PRECO}) FROM produto_variacao va WHERE va.produto_id = p.id AND va.ativo) preco,
          (SELECT count(*) FROM produto_variacao va WHERE va.produto_id = p.id AND va.ativo) variacoes,
          (SELECT coalesce(sum(s.quantidade),0) FROM estoque_saldo s JOIN produto_variacao va ON va.id = s.variacao_id
            WHERE va.produto_id = p.id AND s.loja_id = :loja) quantidade,
          (SELECT coalesce(sum(s.disponivel),0) FROM estoque_saldo s JOIN produto_variacao va ON va.id = s.variacao_id
            WHERE va.produto_id = p.id AND s.loja_id = :loja) disponivel
        FROM produto p LEFT JOIN marca m ON m.id = p.marca_id LEFT JOIN categoria c ON c.id = p.categoria_id
          LEFT JOIN categoria pai ON pai.id = c.pai_id
        WHERE (p.ativo OR :inativos)
          AND (CAST(:cat AS bigint) IS NULL OR c.id = :cat OR c.pai_id = :cat)
          AND (:q = '' OR sem_acento(p.nome) LIKE '%' || sem_acento(:qe) || '%' OR p.codigo = :q
               OR sem_acento(m.nome) LIKE sem_acento(:qe) || '%'
               OR EXISTS (SELECT 1 FROM produto_variacao va WHERE va.produto_id = p.id
                          AND (upper(va.sku) = upper(:q) OR va.ean = :q)))
        ORDER BY p.nome, p.id LIMIT :lim OFFSET :off""",
        q=q, qe=q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"), cat=categoria, inativos=inativos,
        hoje=hoje(), loja=com_saldo_de or g.loja["id"], lim=limite, off=(pagina - 1) * limite)


def variacoes(produto_ids, loja_id, so_ativas=True):
    if not produto_ids:
        return []
    return db.todos(f"""
        SELECT va.id, va.produto_id, va.sku, va.ean, va.preco_venda, va.custo_medio, va.ativo,
          co.id cor_id, co.nome cor, co.hex, ta.nome tamanho, {ROTULO} rotulo, {PRECO} preco,
          coalesce(s.quantidade,0) quantidade, coalesce(s.reservado,0) reservado, coalesce(s.disponivel,0) disponivel,
          s.minimo, s.maximo,
          EXISTS (SELECT 1 FROM estoque_movimento mv WHERE mv.variacao_id = va.id AND mv.loja_id = :l) teve,
          NOT EXISTS (SELECT 1 FROM estoque_movimento mv WHERE mv.variacao_id = va.id) nunca_existiu
        FROM {JUNTA} LEFT JOIN estoque_saldo s ON s.variacao_id = va.id AND s.loja_id = :l
        WHERE va.produto_id = ANY(:p) AND (va.ativo OR NOT :ativas)
        ORDER BY co.nome NULLS FIRST, ta.grade, ta.ordem, va.id""", p=list(produto_ids), l=loja_id, hoje=hoje(), ativas=so_ativas)


def outras_lojas():
    """Lojas de onde também se pode vender: ativas e sem bloqueio."""
    return db.todos("SELECT id, nome FROM loja WHERE id <> :l AND ativa AND bloqueada_em IS NULL ORDER BY nome", l=g.loja["id"])


def em_outras(produto_ids):
    """{variacao_id: [{id, nome, disponivel}]} só com as lojas que têm a peça."""
    achadas = {}
    for x in db.todos("SELECT s.variacao_id, l.id, l.nome, s.disponivel FROM estoque_saldo s JOIN produto_variacao va ON va.id = s.variacao_id JOIN loja l ON l.id = s.loja_id"
                      " WHERE va.produto_id = ANY(:p) AND s.disponivel > 0 AND l.id = ANY(:l) ORDER BY l.nome", p=list(produto_ids), l=[x["id"] for x in outras_lojas()]):
        achadas.setdefault(x.pop("variacao_id"), []).append(x)
    return achadas


def categorias_em_uso():
    """Categorias que têm produto à venda, para os filtros não mostrarem botão vazio."""
    return db.todos("SELECT id, nome FROM categoria c WHERE pai_id IS NULL AND EXISTS (SELECT 1 FROM produto p JOIN categoria s"
                    " ON s.id = p.categoria_id WHERE p.ativo AND (s.id = c.id OR s.pai_id = c.id)) ORDER BY sem_acento(nome)")


def por_codigo(codigo):
    """Leitor de código de barras: etiqueta ou EAN exatos."""
    return db.valor("SELECT va.id FROM produto_variacao va JOIN produto p ON p.id = va.produto_id"
                    " WHERE va.ativo AND p.ativo AND (upper(va.sku) = upper(:q) OR va.ean = :q) LIMIT 1", q=(codigo or "").strip())


def criar_variacao(produto, cor_id, tamanho_id, ean=None, quantidade=0, custo=0, minimo=None):
    """Dentro de uma transação já aberta."""
    cor = db.valor("SELECT nome FROM cor WHERE id = :c", c=cor_id) if cor_id else None
    tam = db.valor("SELECT nome FROM tamanho WHERE id = :t", t=tamanho_id) if tamanho_id else None
    ja = db.um("SELECT id, ativo FROM produto_variacao WHERE produto_id = :p AND cor_id IS NOT DISTINCT FROM CAST(:c AS bigint)"
               " AND tamanho_id IS NOT DISTINCT FROM CAST(:t AS bigint)", p=produto["id"], c=cor_id, t=tamanho_id)
    if ja and not ja["ativo"]:                       # tinha saído da grade: volta com a mesma etiqueta
        db.executar("UPDATE produto_variacao SET ativo = true WHERE id = :v", v=ja["id"])
        if quantidade:
            estoque.lancar(g.loja["id"], ja["id"], "inicial", quantidade, custo_unitario=custo)
        return ja["id"]
    if ja:
        raise ErroNegocio(f"Já existe {' '.join(x for x in (cor, tam) if x) or 'essa peça'} neste produto.")
    seq = db.valor("SELECT count(*) + 1 FROM produto_variacao WHERE produto_id = :p", p=produto["id"])
    vid = db.valor("INSERT INTO produto_variacao (produto_id, cor_id, tamanho_id, sku, ean, custo_medio)"
                   " VALUES (:p,:c,:t,:s,:e,:custo) RETURNING id", p=produto["id"], c=cor_id, t=tamanho_id,
                   s=f"{produto['codigo']}-{seq:02d}", e=ean, custo=custo)
    db.executar("INSERT INTO estoque_saldo (loja_id, variacao_id, minimo) VALUES (:l,:v,:m)", l=g.loja["id"], v=vid, m=minimo)
    if quantidade:
        estoque.lancar(g.loja["id"], vid, "inicial", quantidade, custo_unitario=custo)
    return vid


def criar_produto(dados, grade, custo, minimo):
    """grade: lista de (cor_id, tamanho_id, quantidade, ean)."""
    with db.tx():
        # A trava deixa a numeração em sequência mesmo com dois cadastros ao mesmo tempo.
        db.executar("SELECT pg_advisory_xact_lock(7301)")
        codigo = dados.pop("codigo") or f"{db.valor('SELECT coalesce(max(id),0) + 1 FROM produto'):05d}"
        pid = db.valor("INSERT INTO produto (codigo, nome, descricao, categoria_id, marca_id, preco_venda, preco_promocional,"
                       " promo_inicio, promo_fim, comissao_pct, ncm) VALUES (:codigo,:nome,:descricao,:categoria_id,:marca_id,"
                       ":preco_venda,:preco_promocional,:promo_inicio,:promo_fim,:comissao_pct,:ncm) RETURNING id",
                       codigo=codigo, **dados)
        for cor, tam, qtd, ean in grade:
            criar_variacao({"id": pid, "codigo": codigo}, cor, tam, ean, qtd, custo, minimo)
    return pid


def corrigir_custo(produto_id, novo, variacao_id=None):
    """Troca o custo de agora em diante. Vendas já feitas guardam o custo da época."""
    with db.tx():
        antes = db.todos("SELECT id, custo_medio FROM produto_variacao WHERE produto_id = :p AND (CAST(:v AS bigint) IS NULL OR id = :v) ORDER BY id FOR UPDATE",
                         p=produto_id, v=variacao_id)
        if not antes:
            raise ErroNegocio("Peça não encontrada neste produto.")
        if all(x["custo_medio"] == novo for x in antes):
            raise ErroNegocio("O custo já é esse.")
        db.executar("UPDATE produto_variacao SET custo_medio = :c WHERE id = ANY(:i)", c=novo, i=[x["id"] for x in antes])
    return sorted({x["custo_medio"] for x in antes})


def limpar_grade(produto_id):
    """Tira da grade o que nunca teve peça em nenhuma loja. Nada é apagado: dá para trazer de volta."""
    with db.tx():
        db.executar("SELECT 1 FROM produto_variacao WHERE produto_id = :p ORDER BY id FOR UPDATE", p=produto_id)
        nunca = " AND NOT EXISTS (SELECT 1 FROM estoque_movimento m WHERE m.variacao_id = va.id) AND NOT EXISTS (SELECT 1 FROM venda_item i WHERE i.variacao_id = va.id)"
        n = db.executar("UPDATE produto_variacao va SET ativo = false WHERE va.produto_id = :p AND va.ativo" + nunca, p=produto_id).rowcount
        if not db.valor("SELECT count(*) FROM produto_variacao WHERE produto_id = :p AND ativo", p=produto_id):
            raise ErroNegocio("Este produto ainda não teve nenhuma peça. Dê entrada antes de limpar a grade.")
    return n


def historia_do_custo(produto_id):
    """De onde veio o custo: cadastro, compras e correções, do mais novo para o mais antigo."""
    linhas = db.todos("""
        SELECT max(m.criado_em) quando, m.tipo, sum(m.quantidade) pecas, m.custo_unitario custo, f.nome fornecedor, ci.compra_id
        FROM estoque_movimento m JOIN produto_variacao va ON va.id = m.variacao_id LEFT JOIN compra_item ci ON ci.id = m.compra_item_id
          LEFT JOIN compra c ON c.id = ci.compra_id LEFT JOIN fornecedor f ON f.id = c.fornecedor_id
        WHERE va.produto_id = :p AND m.tipo IN ('inicial','compra')
        GROUP BY m.tipo, m.custo_unitario, f.nome, ci.compra_id, date_trunc('minute', m.criado_em)""", p=produto_id)
    linhas += db.todos("SELECT a.quando, 'correcao' tipo, NULL pecas, CAST(a.detalhe->>'para' AS numeric) custo, a.detalhe->>'peca' peca, u.nome usuario"
                       " FROM auditoria a LEFT JOIN usuario u ON u.id = a.usuario_id WHERE a.acao = 'CUSTO_CORRIGIDO' AND a.entidade = 'produto' AND a.entidade_id = :p", p=produto_id)
    return sorted(linhas, key=lambda x: x["quando"], reverse=True)[:30]


# --- listas: categorias, marcas, cores, despesas e fornecedores --------------
def lista_com_uso(tipo):
    """Itens da lista com `uso`: "3 produtos e 1 compra", ou vazio quando nada depende dele."""
    contas = ", ".join(f"(SELECT count(*) FROM {t} x WHERE x.{c} = i.id) uso{n}" for n, (_, _, t, c) in enumerate(VINCULOS[tipo]))
    onde = {"categoria": "WHERE i.pai_id IS NULL", "subcategoria": "WHERE i.pai_id IS NOT NULL"}.get(tipo, "")
    itens = db.todos(f"SELECT i.*, {contas} FROM {OPCOES[tipo]} i {onde} ORDER BY sem_acento(i.nome)")
    for i in itens:
        i["uso"] = " e ".join(f"{i[f'uso{n}']} {um if i[f'uso{n}'] == 1 else varios}"
                              for n, (um, varios, _, _) in enumerate(VINCULOS[tipo]) if i[f"uso{n}"])
    return itens


def _item(tipo, item_id):
    """Trava o item: nada novo pode ser ligado a ele até o fim da transação."""
    i = db.um(f"SELECT * FROM {OPCOES[tipo]} WHERE id = :i FOR UPDATE", i=item_id)
    if not i or (tipo in ("categoria", "subcategoria") and (i["pai_id"] is None) != (tipo == "categoria")):
        raise ErroNegocio("Este item não existe mais. Atualize a página.")
    if tipo == "despesa" and i["nome"] == DESPESA_DO_SISTEMA:
        raise ErroNegocio(f"{DESPESA_DO_SISTEMA} é usada pelo sistema nas compras e não pode ser mudada nem apagada.")
    return i


def conferir_nome(tipo, nome, pai_id=None, menos=None):
    """Não deixa criar "ouro" quando já existe "Ouro"."""
    filtro = " AND pai_id IS NOT DISTINCT FROM CAST(:p AS bigint)" if OPCOES[tipo] == "categoria" else ""
    p = {"p": pai_id} if filtro else {}
    ja = db.valor(f"SELECT nome FROM {OPCOES[tipo]} WHERE sem_acento(nome) = sem_acento(:n) AND id IS DISTINCT FROM CAST(:m AS bigint){filtro} LIMIT 1",
                  n=nome, m=menos, **p)
    if ja:
        raise ErroNegocio(f"Já existe {ja} nesta lista.")


def conferir_pai(pai_id):
    if not pai_id or not db.valor("SELECT 1 FROM categoria WHERE id = :p AND pai_id IS NULL FOR KEY SHARE", p=pai_id):
        raise ErroNegocio("Escolha a categoria antes de criar a subcategoria.")


def mudar_item(tipo, item_id, nome, pai_id=None, hex_=None):
    with db.tx():
        antes = _item(tipo, item_id)
        if tipo == "subcategoria":
            conferir_pai(pai_id)
        conferir_nome(tipo, nome, pai_id if tipo == "subcategoria" else None, item_id)
        db.executar(f"UPDATE {OPCOES[tipo]} SET nome = :n WHERE id = :i", n=nome, i=item_id)
        if tipo == "subcategoria":
            db.executar("UPDATE categoria SET pai_id = :p WHERE id = :i", p=pai_id, i=item_id)
        if tipo == "cor":
            db.executar("UPDATE cor SET hex = :h WHERE id = :i", h=hex_, i=item_id)
    return antes["nome"]


def apagar_item(tipo, item_id):
    """Só apaga o que não tem nenhum vínculo."""
    with db.tx():
        nome = _item(tipo, item_id)["nome"]
        usos = [(db.valor(f"SELECT count(*) FROM {t} WHERE {c} = :i", i=item_id), um, varios) for um, varios, t, c in VINCULOS[tipo]]
        presos = " e ".join(f"{n} {um if n == 1 else varios}" for n, um, varios in usos if n)
        if presos:
            raise ErroNegocio(f"{nome} não pode ser apagado: há {presos} usando.")
        db.executar(f"DELETE FROM {OPCOES[tipo]} WHERE id = :i", i=item_id)
    return nome


def ler_subcategoria(texto):
    """Todo produto fica numa subcategoria: "Roupas" sozinho é genérico demais."""
    sub = ler_id(texto, "a categoria e a subcategoria")
    if not db.valor("SELECT 1 FROM categoria WHERE id = :s AND pai_id IS NOT NULL", s=sub):
        raise ErroNegocio("Escolha a categoria e a subcategoria.")
    return sub
