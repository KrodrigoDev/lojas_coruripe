"""Venda, pedido e orçamento. Preço, custo e limites vêm sempre do banco."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from flask import g

from .. import db, seguranca
from ..util import (ErroNegocio, centavos, hoje, ler_data, ler_decimal, ler_id, ler_inteiro, ler_texto, ler_uuid)
from . import acerto, caixa, clientes, estoque
from .catalogo import JUNTA, PRECO, ROTULO, outras_lojas

ZERO = Decimal("0.00")


def _somar_meses(d, n):
    m = d.month - 1 + n
    ano, mes = d.year + m // 12, m % 12 + 1
    return date(ano, mes, min(d.day, monthrange(ano, mes)[1]))


def _ler_itens(brutos, origem):
    if not isinstance(brutos, list) or not 1 <= len(brutos) <= 200:
        raise ErroNegocio("Adicione pelo menos um item.")
    pedidos = [(ler_id(b.get("variacao_id")), ler_inteiro(b.get("quantidade"), minimo=1, maximo=9999),
                ler_decimal(b.get("desconto"), "o desconto do item", vazio=ZERO),
                ler_texto(b.get("observacao"), "a observação", False), ler_id(b.get("loja_id"), "a loja da peça", False) or g.loja["id"]) for b in brutos if isinstance(b, dict)]
    if not pedidos:
        raise ErroNegocio("Adicione pelo menos um item.")
    ids = [p[0] for p in pedidos]
    if not {p[4] for p in pedidos} <= {g.loja["id"], *(x["id"] for x in outras_lojas())}:
        raise ErroNegocio("Uma das peças é de uma loja que não está disponível. Tire-a da lista.")
    if len({(p[0], p[4]) for p in pedidos}) != len(ids):
        raise ErroNegocio("O mesmo item aparece duas vezes. Some as quantidades.")
    pecas = {x["id"]: x for x in db.todos(
        f"SELECT va.id, va.custo_medio, {ROTULO} rotulo, {PRECO} preco, coalesce(p.comissao_pct, :com) comissao"
        f" FROM {JUNTA} WHERE va.id = ANY(:ids) AND va.ativo AND p.ativo", ids=ids, hoje=hoje(), com=g.loja["comissao_pct"])}
    # Pedido e orçamento dentro da validade mantêm o preço combinado.
    combinado = {}
    if origem and (origem["tipo"] == "pedido" or not origem["validade"] or origem["validade"] >= hoje()):
        combinado = {i["variacao_id"]: i["preco_unitario"] for i in itens_da(origem["id"])}
    itens = []
    for vid, qtd, desc, obs, dona in pedidos:
        if vid not in pecas:
            raise ErroNegocio("Um dos itens não está mais à venda. Tire-o da lista.")
        x = pecas[vid]
        preco = combinado.get(vid, x["preco"])
        if desc > preco * qtd:
            raise ErroNegocio(f"O desconto de {x['rotulo']} é maior que o preço.")
        itens.append({"v": vid, "descricao": x["rotulo"][:300], "q": qtd, "preco": preco, "desc": desc,
                      "custo": x["custo_medio"], "com": x["comissao"], "obs": obs, "loja": dona})
    return itens


def _autorizar_desconto(bruto, desconto, autorizacao):
    """Dentro do limite da pessoa passa direto; acima, um gerente confirma com a própria senha."""
    if not desconto:
        return None
    pct = desconto * 100 / bruto if bruto else Decimal(100)
    if g.usuario["perfil"] == "admin" or pct <= g.usuario["desconto_max_pct"]:
        return None
    a = autorizacao if isinstance(autorizacao, dict) else {}
    if not a.get("email"):
        raise ErroNegocio("AUTORIZAR: este desconto passa do seu limite e precisa de um gerente.")
    quem = seguranca.conferir_credencial(a.get("email"), a.get("senha"))
    na_loja = quem["perfil"] == "admin" or db.valor(
        "SELECT 1 FROM usuario_loja WHERE usuario_id = :u AND loja_id = :l", u=quem["id"], l=g.loja["id"])
    if quem["perfil"] == "vendedor" or not na_loja or (quem["perfil"] != "admin" and pct > quem["desconto_max_pct"]):
        raise ErroNegocio("Essa pessoa não pode autorizar um desconto desse tamanho.")
    return quem["id"]


def _pagar(venda_id, total, cliente_id, brutos):
    """Grava os pagamentos. O vale-troca e o crediário mexem na conta do cliente."""
    if not isinstance(brutos, list) or len(brutos) > 20 or not all(isinstance(b, dict) for b in brutos):
        raise ErroNegocio("Informe o pagamento.")
    soma = ZERO
    formas = {f["id"]: f for f in db.todos("SELECT * FROM forma_pagamento WHERE ativa")}
    if cliente_id:
        db.executar("SELECT 1 FROM cliente WHERE id = :c FOR UPDATE", c=cliente_id)
    for b in brutos:
        f = formas.get(ler_id(b.get("forma_id"), "a forma de pagamento"))
        if not f:
            raise ErroNegocio("Essa forma de pagamento não está ativa.")
        valor = ler_decimal(b.get("valor"), "o valor recebido", minimo=Decimal("0.01"))
        recebido = ler_decimal(b.get("recebido"), "o valor recebido", vazio=valor)
        parcelas = ler_inteiro(b.get("parcelas"), "as parcelas", 1, vazio=1, maximo=f["max_parcelas"])
        soma += valor
        if f["tipo"] in ("credito_loja", "crediario") and not cliente_id:
            raise ErroNegocio(f"Escolha o cliente para usar {f['nome']}.")
        if f["tipo"] == "credito_loja":
            if valor > clientes.vale(cliente_id):
                raise ErroNegocio("O vale-troca deste cliente não cobre esse valor.")
            clientes.lancar_vale(cliente_id, -valor, venda_id=venda_id)
        if f["tipo"] == "crediario":
            limite = db.valor("SELECT limite_crediario FROM cliente WHERE id = :c", c=cliente_id)
            if clientes.divida(cliente_id) + valor > limite:
                raise ErroNegocio("O valor passa do limite de crediário deste cliente.")
            if db.valor("SELECT 1 FROM conta_receber WHERE venda_id = :v", v=venda_id):
                raise ErroNegocio("Use o crediário uma vez só por venda.")
            cada = centavos(valor / parcelas)
            for n in range(1, parcelas + 1):
                parte = cada if n < parcelas else valor - cada * (parcelas - 1)
                if parte <= 0:
                    raise ErroNegocio("O valor é pequeno demais para tantas parcelas.")
                db.executar("INSERT INTO conta_receber (venda_id, cliente_id, parcela, vencimento, valor)"
                            " VALUES (:v,:c,:n,:d,:x)", v=venda_id, c=cliente_id, n=n, d=_somar_meses(hoje(), n), x=parte)
        db.executar("INSERT INTO venda_pagamento (venda_id, forma_id, valor, recebido, parcelas, taxa_valor)"
                    " VALUES (:v,:f,:x,:r,:p,:t)", v=venda_id, f=f["id"], x=valor, r=recebido, p=parcelas,
                    t=centavos(valor * f["taxa_pct"] / 100))
    if soma != total:
        raise ErroNegocio("Os pagamentos precisam somar o total da venda.")


def gravar(d):
    """Grava venda, pedido ou orçamento vindo do tablet. Devolve (id, criada_agora)."""
    tipo = d.get("tipo")
    if tipo not in ("venda", "pedido", "orcamento"):
        raise ErroNegocio("Atualize a página e tente de novo.")
    chave, loja = ler_uuid(d.get("chave")), g.loja["id"]
    with db.tx():
        # Toque duplo: a segunda chamada espera a primeira e recebe a mesma venda.
        db.executar("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", k=chave)
        ja = db.um("SELECT id, loja_id, numero, total FROM venda WHERE chave_unica = :k", k=chave)
        if ja:
            if ja["loja_id"] != loja:
                raise ErroNegocio("Atualize a página e tente de novo.")
            if ler_decimal(d.get("total"), "o total", vazio=ZERO) != ja["total"]:
                raise ErroNegocio(f"Esta venda já foi gravada com o número {ja['numero']}. Limpe a tela e comece outra.")
            return ja["id"], False

        origem = None
        origem_id = ler_id(d.get("origem_id"), "a origem", False)
        if origem_id:
            origem = db.um("SELECT * FROM venda WHERE id = :o AND loja_id = :l AND tipo <> 'venda' FOR UPDATE", o=origem_id, l=loja)
            if not origem or origem["situacao"] != "aberta":
                raise ErroNegocio("Este pedido ou orçamento já foi encerrado.")

        itens = _ler_itens(d.get("itens"), origem)
        bruto = sum((i["preco"] * i["q"] for i in itens), ZERO)
        subtotal = sum((i["preco"] * i["q"] - i["desc"] for i in itens), ZERO)
        desconto = ler_decimal(d.get("desconto"), "o desconto", vazio=ZERO)
        if desconto > subtotal:
            raise ErroNegocio("O desconto é maior que a venda.")
        entrega = d.get("entrega") if isinstance(d.get("entrega"), dict) else None
        taxa = ler_decimal(entrega.get("taxa"), "a taxa de entrega", vazio=ZERO) if entrega else ZERO
        total = subtotal - desconto + taxa
        if ler_decimal(d.get("total"), "o total", vazio=ZERO) != total:
            raise ErroNegocio("PRECO: o preço de algum item mudou. Confira os valores e conclua de novo.")

        cliente_id = ler_id(d.get("cliente_id"), "o cliente", False)
        if cliente_id and not db.valor("SELECT 1 FROM cliente WHERE id = :c AND ativo", c=cliente_id):
            raise ErroNegocio("Escolha o cliente de novo.")
        if tipo == "orcamento" and not cliente_id:
            raise ErroNegocio("O orçamento precisa de um cliente.")
        vendedor = ler_id(d.get("vendedor_id"), "o vendedor")
        if not any(v["id"] == vendedor for v in vendedores()):
            raise ErroNegocio("Escolha um vendedor desta loja.")
        autorizado = _autorizar_desconto(bruto, bruto - subtotal + desconto, d.get("autorizacao"))
        sessao = caixa.travar_aberta(ler_id(d.get("caixa_sessao_id"), "o caixa", False)) if tipo == "venda" else None

        vid = db.valor(
            "INSERT INTO venda (loja_id, tipo, numero, origem_id, cliente_id, vendedor_id, criado_por, caixa_sessao_id,"
            " validade, subtotal, desconto, taxa_entrega, desconto_autorizado_por, observacao, chave_unica)"
            " VALUES (:l,:t,proximo_numero(:l,:t),:o,:c,:ven,:u,:s,:val,:sub,:d,:tx,:a,:obs,:k) RETURNING id",
            l=loja, t=tipo, o=origem_id, c=cliente_id, ven=vendedor, u=g.usuario["id"], s=sessao and sessao["id"],
            val=ler_data(d.get("validade"), "a validade", False) if tipo == "orcamento" else None, sub=subtotal, d=desconto,
            tx=taxa, a=autorizado, obs=ler_texto(d.get("observacao"), "a observação", False, 500), k=chave)
        if entrega:
            db.executar("INSERT INTO entrega (venda_id, endereco, entregador) VALUES (:v,:e,:q)", v=vid,
                        e=ler_texto(entrega.get("endereco"), "o endereço de entrega", maximo=300),
                        q=ler_texto(entrega.get("entregador"), "o entregador", False))
        if tipo != "orcamento":
            estoque.travar_pares([(i["loja"], i["v"]) for i in itens] + ([(x["loja_id"], x["variacao_id"]) for x in itens_da(origem_id)] if origem else []))
        if origem:
            _encerrar_origem(origem)
        for i in sorted(itens, key=lambda x: (x["loja"], x["v"])):
            iid = db.valor("INSERT INTO venda_item (venda_id, variacao_id, descricao, quantidade, preco_unitario, desconto,"
                           " custo_unitario, comissao_pct, observacao, loja_id) VALUES (:venda,:v,:descricao,:q,:preco,:desc,:custo,:com,:obs,:loja)"
                           " RETURNING id", venda=vid, **i)
            if tipo == "venda":
                estoque.lancar(i["loja"], i["v"], "venda", -i["q"], venda_item_id=iid)
            elif tipo == "pedido":
                estoque.reservar(i["loja"], i["v"], i["q"])
        if tipo == "venda":
            _pagar(vid, total, cliente_id, d.get("pagamentos"))
            acerto.da_venda(vid, loja, [(i["q"], i["descricao"], i["loja"], i["preco"] * i["q"] - i["desc"]) for i in itens], subtotal - desconto)
            db.executar("UPDATE venda SET situacao = 'concluida', concluida_em = now() WHERE id = :v", v=vid)
    if autorizado:
        seguranca.auditar("DESCONTO_AUTORIZADO", "venda", vid, {"por": autorizado, "desconto": bruto - subtotal + desconto})
    return vid, True


def _encerrar_origem(origem):
    if origem["tipo"] == "pedido":
        for i in itens_da(origem["id"]):
            estoque.reservar(i["loja_id"], i["variacao_id"], -i["quantidade"])
    db.executar("UPDATE venda SET situacao = 'concluida', concluida_em = now() WHERE id = :o", o=origem["id"])


def cancelar(venda_id, motivo):
    """Nada é apagado: peças voltam, caixa registra o estorno e a venda fica cancelada."""
    with db.tx():
        v = db.um("SELECT * FROM venda WHERE id = :v AND loja_id = :l FOR UPDATE", v=venda_id, l=g.loja["id"])
        if not v or v["situacao"] == "cancelada" or (v["tipo"] != "venda" and v["situacao"] != "aberta"):
            raise ErroNegocio("Este registro não pode mais ser cancelado.")
        if v["tipo"] == "venda":
            seguranca.exigir("gerente", "cancelar uma venda")
        desfazer(v, motivo)
    seguranca.auditar("CANCELAMENTO", v["tipo"], venda_id, {"motivo": motivo, "total": v["total"]})


def desfazer(v, motivo, estornar=True):
    """Dentro de uma transação, com a venda já travada. Sem estorno quando o caixa inteiro está sendo apagado."""
    itens = itens_da(v["id"])
    if v["tipo"] != "orcamento":
        estoque.travar_pares([(i["loja_id"], i["variacao_id"]) for i in itens])
    if v["tipo"] == "pedido":
        for i in itens:
            estoque.reservar(i["loja_id"], i["variacao_id"], -i["quantidade"])
    if v["tipo"] == "venda":
        if db.valor("SELECT 1 FROM devolucao WHERE venda_id = :v", v=v["id"]):
            raise ErroNegocio(f"A venda {v['numero']} já teve troca ou devolução e não pode ser cancelada.")
        if db.valor("SELECT 1 FROM recebimento r JOIN conta_receber c ON c.id = r.conta_receber_id WHERE c.venda_id = :v", v=v["id"]):
            raise ErroNegocio(f"O cliente já pagou parcelas da venda {v['numero']}. Faça uma devolução.")
        for i in itens:
            estoque.lancar(i["loja_id"], i["variacao_id"], "cancelamento", i["quantidade"], venda_item_id=i["id"], motivo=motivo)
        for p in pagamentos_da(v["id"]):
            if p["tipo"] == "dinheiro" and estornar:
                caixa.lancar(caixa.travar_aberta(_sessao_se_aberta(v["caixa_sessao_id"]))["id"], "estorno", p["valor"], f"Cancelamento da venda {v['numero']}")
            if p["tipo"] == "credito_loja":
                clientes.lancar_vale(v["cliente_id"], p["valor"], venda_id=v["id"])
        db.executar("UPDATE conta_receber SET cancelada = true WHERE venda_id = :v", v=v["id"])
        acerto.desfazer(v["id"])
    db.executar("UPDATE venda SET situacao = 'cancelada', cancelada_em = now(), cancelada_por = :u, motivo_cancelamento = :m"
                " WHERE id = :v", u=g.usuario["id"], m=motivo, v=v["id"])


def _sessao_se_aberta(sessao_id):
    return db.valor("SELECT id FROM caixa_sessao WHERE id = :s AND fechado_em IS NULL AND apagado_em IS NULL", s=sessao_id)


def devolver(venda_id, brutos, destino, forma_id, motivo, chave, volta_estoque):
    """Troca ou devolução. brutos: {venda_item_id: quantidade}. Devolve (id, valor, abatido)."""
    if destino not in ("credito_loja", "reembolso"):
        raise ErroNegocio("Escolha vale-troca ou reembolso.")
    if destino == "reembolso":
        seguranca.exigir("gerente", "devolver dinheiro")
    with db.tx():
        db.executar("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", k=chave)
        if db.valor("SELECT 1 FROM devolucao WHERE chave_unica = :k", k=chave):
            raise ErroNegocio("Esta troca já foi gravada.")
        v = db.um("SELECT v.* FROM venda v WHERE id = :v AND tipo = 'venda' AND situacao = 'concluida' FOR UPDATE", v=venda_id)
        if not v or not any(x["id"] == v["loja_id"] for x in g.lojas):
            raise ErroNegocio("Venda não encontrada.")
        if destino == "credito_loja" and not v["cliente_id"]:
            raise ErroNegocio("Informe o cliente na venda para gerar o vale-troca.")
        forma = None
        if destino == "reembolso":
            forma = db.um("SELECT * FROM forma_pagamento WHERE id = :f AND ativa AND tipo NOT IN ('credito_loja','crediario')", f=forma_id)
            if not forma:
                raise ErroNegocio("Escolha como o dinheiro será devolvido.")
        linhas = []
        for i in itens_da(venda_id):
            q = brutos.get(i["id"], 0)
            if not q:
                continue
            # Proporcional ao que foi pago, já com o desconto final; a última peça leva o centavo que sobrar.
            pago = centavos(i["total"] * (v["subtotal"] - v["desconto"]) / v["subtotal"]) if v["subtotal"] else ZERO
            ate = lambda n: centavos(pago * n / i["quantidade"])  # noqa: E731
            linhas.append((i, q, ate(i["devolvida"] + q) - ate(i["devolvida"])))
        if not linhas:
            raise ErroNegocio("Marque pelo menos uma peça.")
        valor = sum((x[2] for x in linhas), ZERO)
        did = db.valor("INSERT INTO devolucao (loja_id, numero, venda_id, cliente_id, destino, forma_id, motivo, usuario_id, chave_unica)"
                       " VALUES (:l,proximo_numero(:l,'devolucao'),:v,:c,:d,:f,:m,:u,:k) RETURNING id", l=g.loja["id"], v=venda_id,
                       c=v["cliente_id"], d=destino, f=forma and forma["id"], m=motivo, u=g.usuario["id"], k=chave)
        estoque.travar_pares([(x[0]["loja_id"], x[0]["variacao_id"]) for x in linhas])
        for i, q, x in linhas:
            iid = db.valor("INSERT INTO devolucao_item (devolucao_id, venda_item_id, quantidade, valor, volta_estoque)"
                           " VALUES (:d,:i,:q,:x,:e) RETURNING id", d=did, i=i["id"], q=q, x=x, e=volta_estoque)
            if volta_estoque:
                estoque.lancar(i["loja_id"], i["variacao_id"], "devolucao", q, devolucao_item_id=iid)
        # O que ainda é dívida desta venda é abatido antes, da última parcela para a primeira.
        abatido = ZERO
        db.executar("SELECT 1 FROM conta_receber WHERE venda_id = :v ORDER BY id FOR UPDATE", v=venda_id)
        for p in reversed(clientes.parcelas_abertas(venda_id=venda_id)):
            parte = min(p["falta"], valor - abatido)
            if parte > 0:
                db.executar("UPDATE conta_receber SET abatido = abatido + :x WHERE id = :p", x=parte, p=p["id"])
                abatido += parte
        resto = valor - abatido
        acerto.da_devolucao(v, g.loja["id"], [(q, i["descricao"], i["loja_id"], x) for i, q, x in linhas], abatido)
        if resto and destino == "credito_loja":
            clientes.lancar_vale(v["cliente_id"], resto, devolucao_id=did)
        elif resto and forma["tipo"] == "dinheiro":
            caixa.lancar(caixa.travar_aberta()["id"], "estorno", resto, f"Devolução da venda {v['numero']}")
    seguranca.auditar("DEVOLUCAO", "devolucao", did, {"venda": venda_id, "valor": valor, "destino": destino})
    return did, valor, abatido


# --- consultas ---------------------------------------------------------------
def vendedores():
    return db.todos("SELECT u.id, u.nome FROM usuario u WHERE u.ativo AND (u.id = :eu OR EXISTS (SELECT 1 FROM usuario_loja ul"
                    " WHERE ul.usuario_id = u.id AND ul.loja_id = :l)) ORDER BY u.nome", eu=g.usuario["id"], l=g.loja["id"])


def itens_da(venda_id):
    return db.todos("SELECT i.*, va.sku, lj.nome loja_nome, coalesce((SELECT sum(d.quantidade) FROM devolucao_item d WHERE d.venda_item_id = i.id),0) devolvida"
                    " FROM venda_item i JOIN produto_variacao va ON va.id = i.variacao_id JOIN loja lj ON lj.id = i.loja_id WHERE i.venda_id = :v ORDER BY i.id", v=venda_id)


def pagamentos_da(venda_id):
    return db.todos("SELECT p.*, f.nome, f.tipo FROM venda_pagamento p JOIN forma_pagamento f ON f.id = p.forma_id"
                    " WHERE p.venda_id = :v ORDER BY p.id", v=venda_id)


def carregar(venda_id):
    """Só das lojas da pessoa; vendedor vê as da loja em que está."""
    v = db.um("SELECT v.*, l.nome loja_nome, l.cnpj, l.ie, l.endereco loja_endereco, l.telefone loja_telefone, c.nome cliente,"
              " c.celular, u.nome vendedor, uc.nome cancelada_por_nome, ua.nome autorizado_por, o.tipo origem_tipo, o.numero origem_numero,"
              " (SELECT n.id FROM venda n WHERE n.origem_id = v.id LIMIT 1) virou_id"
              " FROM venda v JOIN loja l ON l.id = v.loja_id JOIN usuario u ON u.id = v.vendedor_id LEFT JOIN cliente c ON c.id = v.cliente_id"
              " LEFT JOIN usuario uc ON uc.id = v.cancelada_por LEFT JOIN usuario ua ON ua.id = v.desconto_autorizado_por"
              " LEFT JOIN venda o ON o.id = v.origem_id WHERE v.id = :v AND v.loja_id = ANY(:l)", v=venda_id, l=[x["id"] for x in g.lojas])
    if v:
        v["itens"], v["pagamentos"] = itens_da(venda_id), pagamentos_da(venda_id)
        if any(i["loja_id"] != v["loja_id"] for i in v["itens"]):
            nomes = {i["loja_id"]: i["loja_nome"] for i in v["itens"]}
            partes = acerto.dividir([(i["loja_id"], i["total"]) for i in v["itens"]], v["subtotal"] - v["desconto"])
            v["divisao"] = [{"loja_id": x, "nome": nomes[x], "valor": partes[x], "pecas": sum(i["quantidade"] for i in v["itens"] if i["loja_id"] == x)}
                            for x in sorted(partes, key=lambda x: (x != v["loja_id"], nomes[x]))]
        v["entrega"] = db.um("SELECT * FROM entrega WHERE venda_id = :v", v=venda_id)
        v["devolucoes"] = db.todos("SELECT d.*, f.nome forma, (SELECT sum(valor) FROM devolucao_item WHERE devolucao_id = d.id) valor"
                                   " FROM devolucao d LEFT JOIN forma_pagamento f ON f.id = d.forma_id WHERE d.venda_id = :v ORDER BY d.id", v=venda_id)
        v["parcelas"] = db.todos(f"SELECT * FROM ({clientes.PARCELAS}) x WHERE venda_id = :v ORDER BY parcela", v=venda_id)
    return v
