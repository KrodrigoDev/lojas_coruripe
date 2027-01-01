/* Tela de venda. O servidor confere preço, estoque e limites; aqui é só a montagem. */
"use strict";
(() => {
  const D = JSON.parse($("#dados").textContent), O = D.origem;
  const guarda = `erp-venda-${D.loja}-${D.usuario}-${D.tipo}`;
  const VERBO = { venda: "Concluir venda", pedido: "Salvar pedido", orcamento: "Salvar orçamento" }[D.tipo];
  const nova = () => ({ chave: novoId(), itens: [], desconto: 0, cliente: null, vendedor_id: D.usuario, entrega: null, validade: "", observacao: "", pagamentos: [], origem_id: null });
  let v = nova(), categoria = "", vendo = true, revisando = false, ultimos = [];

  const paraItem = (i) => ({ id: i.variacao_id, loja: i.loja, loja_nome: i.loja_nome, outras: i.outras, rotulo: i.rotulo, sku: i.sku, q: i.quantidade, preco: cent(i.preco), desc: cent(i.desconto), obs: i.observacao, disp: i.disponivel });
  if (O) Object.assign(v, { origem_id: O.id, itens: O.itens.map(paraItem), desconto: cent(O.desconto), cliente: O.cliente, vendedor_id: O.vendedor_id, observacao: O.observacao, entrega: O.entrega && { ...O.entrega, taxa: cent(O.entrega.taxa) } });
  else { try { const s = JSON.parse(localStorage.getItem(guarda)); if (s && s.itens && s.chave) v = { ...nova(), ...s, itens: s.itens.map((i) => ({ loja: D.loja, loja_nome: D.loja_nome, outras: [], ...i })), pagamentos: [] }; } catch { /* sem rascunho */ } }
  const salvar = () => { if (O) return; try { localStorage.setItem(guarda, JSON.stringify(v)); } catch { /* segue sem rascunho */ } };

  /* Reparte um valor na proporção de cada peça, em centavos, sem passar do que ela vale. */
  function repartir(valor, bases) {
    const base = bases.reduce((s, b) => s + b, 0), partes = bases.map((b) => base ? Math.floor(valor * b / base) : 0);
    let resta = Math.min(valor, base) - partes.reduce((s, p) => s + p, 0);
    for (let n = 0; resta > 0; n = (n + 1) % bases.length) if (partes[n] < bases[n]) { partes[n]++; resta--; }
    return partes;
  }
  if (v.desconto) { repartir(v.desconto, v.itens.map((i) => i.q * i.preco - i.desc)).forEach((d, n) => { v.itens[n].desc += d; }); }
  v.desconto = 0;              // o desconto fica sempre nas peças: assim cada loja sabe o que é dela
  const daCasa = (i) => i.loja === D.loja, temOutra = () => v.itens.some((i) => !daCasa(i));
  /* Quanto vai para cada loja. desc: descontos ainda não aplicados, na janela de desconto. */
  function divisao(desc = v.itens.map((i) => i.desc)) {
    const lojas = new Map([[D.loja, { nome: D.loja_nome, casa: true, pecas: 0, valor: 0, desc: 0 }]]);
    v.itens.forEach((i, n) => { const l = lojas.get(i.loja) || { nome: i.loja_nome, pecas: 0, valor: 0, desc: 0 }; l.pecas += i.q; l.valor += i.q * i.preco - desc[n]; l.desc += desc[n]; lojas.set(i.loja, l); });
    return [...lojas.values()].filter((l) => l.pecas);
  }
  const quadroDivisao = (desc) => el("div", { classe: "divisao" }, divisao(desc).map((l) => el("div", { classe: l.casa ? "" : "outra" }, el("b", {}, l.nome), el("b", { classe: "num" }, brl(l.valor)),
    el("span", { classe: "p" }, `${l.pecas} peça${l.pecas > 1 ? "s" : ""}${l.desc ? `, com ${brl(l.desc)} de desconto` : ""}`))));
  const subtotal = () => v.itens.reduce((s, i) => s + i.q * i.preco - i.desc, 0);
  const total = () => subtotal() + (v.entrega ? v.entrega.taxa : 0);
  const pago = () => v.pagamentos.reduce((s, p) => s + p.valor, 0);
  const pecas = () => v.itens.reduce((s, i) => s + i.q, 0);

  /* --- janela genérica --- */
  function janela(titulo, ...conteudo) {
    const d = el("dialog", { "aria-label": titulo });
    d.append(el("div", { classe: "cab" }, el("h2", {}, titulo), el("button", { classe: "btn redondo limpo", type: "button", "aria-label": "Fechar", clique: () => d.close() }, icone("fechar"))), ...conteudo.filter(Boolean));
    d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal(); return d;
  }
  const aviso = (t) => { const p = $("#recado"); p.textContent = t || ""; p.hidden = !t; if (t) p.scrollIntoView({ block: "nearest" }); };
  /* Teclado de valor: digita-se só números, como na maquininha. */
  function teclado(entrada, mudou) {
    let c = cent(entrada.value), limpo = true;
    const por = (n) => { c = Math.min(n, 99999999); entrada.value = virg(c); mudou(c); };
    entrada.addEventListener("beforeinput", (e) => { e.preventDefault(); if (e.data && /^\d+$/.test(e.data)) digito(e.data); else if (e.inputType.startsWith("delete")) { por(Math.floor(c / 10)); limpo = false; } });
    const digito = (t) => { por((limpo ? 0 : c) * 10 ** t.length + Number(t)); limpo = false; };
    const t = el("div", { classe: "teclado" }, ["1", "2", "3", "4", "5", "6", "7", "8", "9", "00", "0"].map((n) => el("button", { type: "button", clique: () => digito(n) }, n)),
      el("button", { type: "button", "aria-label": "Apagar", clique: () => { por(Math.floor(c / 10)); limpo = false; } }, "⌫"));
    return { t, por: (n) => { por(n); limpo = true; } };
  }

  /* --- itens --- */
  /* de: a loja de onde a peça sai; sem ela, é a loja da venda. */
  function incluir(x, de) {
    aviso();
    const loja = de ? de.id : D.loja, disp = de ? de.disponivel : x.disponivel, i = v.itens.find((k) => k.id === x.id && k.loja === loja);
    const falta = D.tipo !== "orcamento" ? disp <= (i ? i.q : 0) : !de && !i && disp < 1 && x.outras.length;
    if (falta) {
      if (!de && x.outras.length) return oferecer(x);
      return aviso(i ? `Só há ${disp} de ${x.rotulo}${de ? ` na ${de.nome}` : ""}.` : x.separado > 0 ? `${x.rotulo} está separado para um pedido.` : `${x.rotulo} está sem estoque.`);
    }
    if (i) { i.q++; i.disp = disp; i.outras = x.outras; }
    else v.itens.push({ id: x.id, loja, loja_nome: de ? de.nome : D.loja_nome, outras: x.outras, rotulo: x.rotulo, sku: x.sku, q: 1, preco: cent(x.preco), desc: 0, obs: "", disp });
    v.pagamentos = []; vendo = false; busca.value = ""; desenhar();
  }
  /* A peça acabou aqui, mas há em outra loja: a pessoa confirma de onde ela sai. */
  function oferecer(x) {
    const d = janela(x.rotulo, el("p", {}, x.disponivel > 0 ? `Na ${D.loja_nome} só há ${x.disponivel}.` : `Não há esta peça na ${D.loja_nome}.`), ...x.outras.map((o) => el("div", { classe: "da-outra" },
      el("b", {}, `${o.nome} tem ${o.disponivel}`), el("p", {}, `A peça sai do estoque da ${o.nome}, e o valor dela vai para a ${o.nome}.`), el("button", { classe: "btn azul largo", type: "button", clique: () => { d.close(); incluir(x, o); } }, `Vender a peça da ${o.nome}`))),
      el("button", { classe: "btn largo", type: "button", clique: () => d.close() }, "Escolher outra"));
  }
  function mudarQtd(i, n) {
    if (n < 1) v.itens.splice(v.itens.indexOf(i), 1);
    else if (n > i.q && D.tipo !== "orcamento" && n > i.disp) {
      if (daCasa(i) && i.outras.length) return oferecer({ id: i.id, rotulo: i.rotulo, sku: i.sku, preco: dec(i.preco), disponivel: i.disp, separado: 0, outras: i.outras });
      return aviso(`Só há ${i.disp} de ${i.rotulo}${daCasa(i) ? "" : ` na ${i.loja_nome}`}.`);
    }
    else { i.q = n; i.desc = Math.min(i.desc, i.q * i.preco); }
    v.pagamentos = []; aviso(); if (!v.itens.length) vendo = true; desenhar();
  }
  /* Desconto em R$ ou em %, um preenchendo o outro. */
  function camposDesconto(base, atual) {
    const r = el("input", { value: virg(atual), inputmode: "decimal" }), p = el("input", { value: base ? (atual * 100 / base).toFixed(1).replace(".", ",") : "0", inputmode: "decimal" });
    r.addEventListener("input", () => { p.value = base ? (cent(r.value) * 100 / base).toFixed(1).replace(".", ",") : "0"; });
    p.addEventListener("input", () => { r.value = virg(Math.round(base * (parseFloat(p.value.replace(",", ".")) || 0) / 100)); });
    [r, p].forEach((x) => x.addEventListener("focus", () => x.select()));
    return { r, html: el("div", { classe: "dupla" }, el("label", { classe: "campo" }, el("span", {}, "Desconto em R$"), r), el("label", { classe: "campo" }, el("span", {}, "ou em %"), p)) };
  }
  function abrirItem(i) {
    const c = camposDesconto(i.q * i.preco, i.desc), obs = el("input", { value: i.obs, maxlength: 200 }), erro = el("p", { classe: "aviso-campo", role: "alert" });
    const d = janela(i.rotulo, el("div", { classe: "form" }, el("p", { classe: "suave" }, `${i.q} × ${brl(i.preco)} = ${brl(i.q * i.preco)}`), c.html, el("label", { classe: "campo" }, el("span", {}, "Observação do item"), obs), erro,
      el("div", { classe: "acoes" }, el("button", { classe: "btn azul", clique: () => { const x = cent(c.r.value); if (x < 0 || x > i.q * i.preco) { erro.textContent = "O desconto é maior que o preço."; return; } i.desc = x; i.obs = obs.value.trim(); v.pagamentos = []; d.close(); desenhar(); } }, "Aplicar"),
        el("button", { classe: "btn perigo", clique: () => { d.close(); mudarQtd(i, 0); } }, icone("lixo"), "Tirar da lista"))));
  }

  /* --- busca de produtos --- */
  const busca = $("#busca"), meio = $("#meio");
  async function procurar(forcar) {
    const q = busca.value.trim();
    try {
      const d = await api(`/api/produtos?q=${encodeURIComponent(q)}&categoria=${categoria}`);
      if (q !== busca.value.trim()) return;
      if (d.exato) for (const p of d.produtos) { const x = p.variacoes.find((k) => k.id === d.exato); if (x) { busca.value = ""; incluir(x); return; } }
      ultimos = d.produtos; if (forcar || q) vendo = true; desenhar();
    } catch (e) { aviso(e.message); }
  }
  busca.addEventListener("input", esperar(() => procurar(), 250));
  busca.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); procurar(true); } });
  $("#ver-produtos").addEventListener("click", () => { vendo = !vendo; if (vendo) procurar(true); else { busca.value = ""; desenhar(); } });

  /* "Praia: 9": o que há nas outras lojas, somando os tamanhos. */
  const fora = (p) => { const n = new Map(); for (const x of p.variacoes) for (const o of x.outras) n.set(o.nome, (n.get(o.nome) || 0) + o.disponivel); return [...n].map(([k, q]) => `${curto(k)}:\u00a0${q}`).join(" · "); };
  function vitrine() {
    const chip = (id, nome) => el("button", { classe: "chip", type: "button", "aria-pressed": String(categoria === id), clique: () => { categoria = id; procurar(true); } }, nome);
    return [D.categorias.length > 0 && el("div", { classe: "chips" }, chip("", "Tudo"), D.categorias.map((c) => chip(String(c.id), c.nome))), el("p", {}, "\u00a0"),
      ultimos.length ? el("div", { classe: "vitrine" }, ultimos.map((p) => el("button", { classe: `peca${p.disponivel < 1 && !fora(p) ? " fora" : ""}`, type: "button", clique: () => p.variacoes.length === 1 ? incluir(p.variacoes[0]) : janelaGrade(p, (x) => incluir(x), D.tipo === "orcamento", oferecer) },
        p.foto ? el("img", { classe: "foto", src: p.foto, alt: "", loading: "lazy" }) : el("span", { classe: "foto" }, icone("produtos")),
        el("span", { classe: "txt" }, el("span", { classe: "nome" }, p.nome), el("span", { classe: "forte" }, brl(Math.min(...p.variacoes.map((x) => cent(x.preco))))), el("span", { classe: "p suave" }, [(p.disponivel > 0 || !fora(p)) && quanto(p), fora(p)].filter(Boolean).join(" · "))))))
        : el("div", { classe: "vazio" }, icone("buscar"), el("p", {}, busca.value ? "Nenhum produto com esse nome ou código." : "Nenhum produto à venda ainda."))].filter(Boolean);
  }
  const listaItens = () => v.itens.map((i) => el("div", { classe: "item" },
    el("button", { classe: "abre", type: "button", clique: () => abrirItem(i) }, el("b", {}, i.rotulo), el("span", { classe: "p suave" }, `${brl(i.preco)} cada${i.desc ? ` · desconto ${brl(i.desc)}` : ""}${i.obs ? ` · ${i.obs}` : ""}`), temOutra() && el("span", { classe: `selo ${daCasa(i) ? "pedido" : "aviso"}` }, `Sai da ${i.loja_nome}`)),
    el("div", { classe: "passo" }, el("button", { type: "button", "aria-label": `Menos um ${i.rotulo}`, clique: () => mudarQtd(i, i.q - 1) }, icone(i.q === 1 ? "lixo" : "menos")), el("b", {}, i.q), el("button", { type: "button", "aria-label": `Mais um ${i.rotulo}`, clique: () => mudarQtd(i, i.q + 1) }, icone("soma"))),
    el("div", { classe: "num forte" }, brl(i.q * i.preco - i.desc))));

  /* --- lado --- */
  function escolherCliente() {
    const q = el("input", { classe: "entrada", placeholder: "Nome, celular ou CPF", autocomplete: "off", "aria-label": "Buscar cliente" }), res = el("div"), erro = el("p", { classe: "aviso-campo", role: "alert" });
    const usar = (c) => { v.cliente = c; v.pagamentos = []; d.close(); desenhar(); };
    const nome = el("input", { maxlength: 200 }), cel = el("input", { inputmode: "tel", maxlength: 30 });
    const buscar = async () => { try { const r = await api(`/api/clientes?q=${encodeURIComponent(q.value)}`); res.replaceChildren(...r.clientes.map((c) => el("button", { classe: "resultado", type: "button", clique: () => usar(c) }, el("b", {}, c.nome), el("span", { classe: "p suave" }, [c.celular, cent(c.vale) > 0 && `vale-troca ${brl(cent(c.vale))}`].filter(Boolean).join(" · ") || "Sem celular")))); } catch (e) { erro.textContent = e.message; } };
    q.addEventListener("input", esperar(buscar, 250));
    const d = janela("Cliente", q, res, erro, v.cliente && el("button", { classe: "btn", type: "button", clique: () => usar(null) }, "Deixar sem cliente"),
      el("details", {}, el("summary", {}, icone("soma"), "Cadastrar cliente novo"), el("div", { classe: "form" }, el("label", { classe: "campo" }, el("span", {}, "Nome"), nome), el("label", { classe: "campo" }, el("span", {}, "Celular"), cel),
        el("button", { classe: "btn azul", type: "button", clique: async (e) => { const b = e.currentTarget; b.disabled = true; try { usar(await api("/api/clientes", { nome: nome.value, celular: cel.value })); } catch (x) { erro.textContent = x.message; b.disabled = false; } } }, "Salvar e usar"))));
    buscar();
  }
  function escolherEntrega() {
    const e = v.entrega || { endereco: v.cliente?.endereco || "", entregador: "", taxa: 0 }, a = el("input", { value: e.endereco, maxlength: 300 }), q = el("input", { value: e.entregador, maxlength: 200 }), t = el("input", { value: virg(e.taxa), inputmode: "decimal" }), erro = el("p", { classe: "aviso-campo", role: "alert" });
    const d = janela("Entrega", el("div", { classe: "form" }, el("label", { classe: "campo" }, el("span", {}, "Endereço"), a), el("div", { classe: "dupla" }, el("label", { classe: "campo" }, el("span", {}, "Entregador"), q), el("label", { classe: "campo" }, el("span", {}, "Taxa de entrega"), t)), erro,
      el("div", { classe: "acoes" }, el("button", { classe: "btn azul", clique: () => { if (!a.value.trim()) { erro.textContent = "Informe o endereço."; return; } v.entrega = { endereco: a.value.trim(), entregador: q.value.trim(), taxa: Math.max(cent(t.value), 0) }; v.pagamentos = []; d.close(); desenhar(); } }, "Aplicar"),
        v.entrega && el("button", { classe: "btn", clique: () => { v.entrega = null; v.pagamentos = []; d.close(); desenhar(); } }, "Sem entrega"))));
  }
  function escolherTexto() {
    const t = el("textarea", { rows: 4, maxlength: 500, "aria-label": "Observação", classe: "entrada" }); t.value = v.observacao;
    const d = janela("Observação", el("div", { classe: "form" }, t, el("button", { classe: "btn azul", clique: () => { v.observacao = t.value.trim(); d.close(); desenhar(); } }, "Aplicar")));
  }
  /* Desconto em R$ ou %, nas peças marcadas. */
  function escolherDesconto() {
    const antes = v.itens.map((i) => i.desc), cheio = v.itens.map((i) => i.q * i.preco), tinha = antes.reduce((s, x) => s + x, 0);
    const marcas = v.itens.map((i, n) => v.itens.length === 1 || antes[n] > 0); let pct = false, mexeu = false, novo = antes;
    const campo = el("input", { value: virg(tinha), inputmode: "decimal", "aria-label": "Valor do desconto" }), nota = el("p", { classe: "suave", role: "status" }), quadro = el("div"), linhas = el("div", { classe: "marcar" });
    const emReais = el("button", { classe: "chip", type: "button", clique: () => trocar(false) }, "R$"), emPct = el("button", { classe: "chip", type: "button", clique: () => trocar(true) }, "%"), ok = el("button", { classe: "btn azul", type: "button" });
    const itens = v.itens.map((i, n) => {
      const c = el("input", { type: "checkbox", checked: marcas[n] }), de = el("span", { classe: "p suave" }), por = el("b");
      c.addEventListener("change", () => { marcas[n] = c.checked; mexeu = true; conta(); });
      linhas.append(el("label", {}, c, el("span", {}, el("b", {}, i.q > 1 ? `${i.q}x ${i.rotulo}` : i.rotulo), temOutra() && el("span", { classe: "p suave" }, i.loja_nome)), el("span", { classe: "num" }, de, por)));
      return { de, por };
    });
    const trocar = (p) => { if (p !== pct) { pct = p; mexeu = true; campo.value = p ? "10" : "0,00"; } campo.focus(); campo.select(); conta(); };
    function conta() {
      const bases = cheio.map((x, n) => marcas[n] ? x : 0), base = bases.reduce((s, x) => s + x, 0), n = marcas.filter(Boolean).length;
      const valor = pct ? Math.round(base * (parseFloat(campo.value.replace(",", ".")) || 0) / 100) : cent(campo.value);
      const erro = valor > 0 && !n ? "Marque pelo menos uma peça." : valor > base ? "O desconto é maior que o valor das peças marcadas." : valor < 0 ? "Confira o valor do desconto." : "";
      novo = !mexeu ? antes : erro ? v.itens.map(() => 0) : repartir(valor, bases);
      itens.forEach((x, k) => { x.de.textContent = novo[k] ? `De ${brl(cheio[k])}` : "Sem desconto"; x.por.textContent = brl(cheio[k] - novo[k]); });
      if (temOutra()) quadro.replaceChildren(quadroDivisao(novo));
      const donas = new Set(v.itens.filter((_, k) => novo[k]).map((i) => i.loja_nome));
      nota.className = erro ? "aviso-campo" : "suave"; nota.textContent = erro || (n > 1 && valor ? "O desconto é repartido entre as peças marcadas, na proporção do preço." : temOutra() && donas.size === 1 ? `Só a ${[...donas][0]} recebe menos.` : "\u00a0");
      emReais.setAttribute("aria-pressed", String(!pct)); emPct.setAttribute("aria-pressed", String(pct));
      ok.disabled = !!erro; ok.textContent = erro ? "Aplicar" : `Aplicar, total ${brl(cheio.reduce((s, x, k) => s + x - novo[k], 0) + (v.entrega ? v.entrega.taxa : 0))}`;
    }
    campo.addEventListener("input", () => { mexeu = true; conta(); }); campo.addEventListener("focus", () => campo.select());
    ok.addEventListener("click", () => { v.itens.forEach((i, n) => { i.desc = novo[n]; }); v.pagamentos = []; d.close(); desenhar(); });
    const d = janela("Desconto", el("div", { classe: "form" }, el("div", { classe: "campo" }, el("span", {}, "De quanto?"), el("div", { classe: "com-botao" }, campo, emReais, emPct)),
      el("fieldset", {}, el("legend", {}, "Em quais peças?"), linhas), quadro, nota, ok));
    conta();
  }
  function lado() {
    const acao = (ic, nome, valor, f) => el("button", { classe: "linha-acao", type: "button", clique: f }, icone(ic), nome, el("span", {}, valor));
    const opcoes = (lista, valor, mudou, nome) => { const s = el("select", {}, lista.map((x) => el("option", { value: x.id, selected: x.id === valor }, x.nome))); s.addEventListener("change", () => mudou(Number(s.value))); return el("label", { classe: "campo" }, el("span", {}, nome), s); };
    const val = D.tipo === "orcamento" && el("input", { type: "date", value: v.validade }); if (val) val.addEventListener("change", () => { v.validade = val.value; salvar(); });
    if (D.caixas.length && !D.caixas.some((c) => c.id === v.caixa_sessao_id)) v.caixa_sessao_id = D.caixas[0].id;
    $("#lado").replaceChildren(...[el("div", {}, el("h2", {}, v.itens.length ? `${pecas()} peça${pecas() > 1 ? "s" : ""}` : "Nenhuma peça"), O && el("p", { classe: "p suave" }, `Do ${O.tipo === "pedido" ? "pedido" : "orçamento"} ${O.numero}`)),
      el("div", { classe: "escolhas" }, acao("clientes", "Cliente", v.cliente ? v.cliente.nome : D.tipo === "orcamento" ? "Obrigatório" : "Avulso", escolherCliente), acao("porcento", "Desconto", v.itens.some((i) => i.desc) ? `- ${brl(v.itens.reduce((s, i) => s + i.desc, 0))}` : "Nenhum", () => v.itens.length ? escolherDesconto() : aviso("Adicione uma peça antes.")),
        acao("caminhao", "Entrega", v.entrega ? `${v.entrega.endereco}${v.entrega.taxa ? ` · ${brl(v.entrega.taxa)}` : ""}` : "Leva na hora", escolherEntrega), acao("nota", "Observação", v.observacao || "Nenhuma", escolherTexto)),
      temOutra() && el("div", {}, el("h2", {}, "Divisão entre lojas"), quadroDivisao()),
      val && el("label", { classe: "campo" }, el("span", {}, "Válido até"), val), opcoes(D.vendedores, v.vendedor_id, (x) => { v.vendedor_id = x; salvar(); }, "Vendedor"),
      D.tipo === "venda" && D.caixas.length > 1 && opcoes(D.caixas, v.caixa_sessao_id, (x) => { v.caixa_sessao_id = x; salvar(); }, "Caixa")].filter(Boolean));
  }

  /* --- pagamento em passos --- */
  function pagar() {
    const d = janela("Pagamento", el("div", { id: "passo" })), corpo = $("#passo", d);
    const passo1 = () => {
      const falta = total() - pago();
      if (falta <= 0 && v.pagamentos.length) return enviar(d);
      corpo.replaceChildren(el("div", { classe: "falta" }, el("span", { classe: "suave" }, v.pagamentos.length ? "Falta receber" : "Total"), el("strong", {}, brl(falta))),
        temOutra() ? el("div", { classe: "antes-pagar" }, quadroDivisao(), el("p", { classe: "p suave" }, `O cliente paga tudo aqui. A parte da outra loja fica anotada no acerto entre lojas.`)) : "",
        el("div", { classe: "pagos" }, v.pagamentos.map((p, n) => el("div", {}, p.nome, el("span", { classe: "num" }, brl(p.valor)), el("button", { classe: "btn redondo limpo", type: "button", "aria-label": `Tirar ${p.nome}`, clique: () => { v.pagamentos.splice(n, 1); passo1(); } }, icone("fechar"))))),
        el("div", { classe: "formas" }, D.formas.filter((f) => f.tipo !== "credito_loja" || (v.cliente && cent(v.cliente.vale) > 0)).filter((f) => f.tipo !== "crediario" || v.cliente).filter((f) => !["credito_loja", "crediario"].includes(f.tipo) || !v.pagamentos.some((p) => p.forma_id === f.id)).map((f) => el("button", { classe: "btn", type: "button", clique: () => passo2(f) }, f.nome))));
      if (total() === 0) corpo.append(el("button", { classe: "btn azul largo grande", clique: () => enviar(d) }, "Concluir venda"));
    };
    const passo2 = (f) => {
      const falta = total() - pago(), max = f.tipo === "credito_loja" ? Math.min(falta, cent(v.cliente.vale)) : f.tipo === "crediario" ? Math.min(falta, cent(v.cliente.crediario)) : falta;
      const campo = el("input", { classe: "entrada visor", value: virg(max), inputmode: "none", "aria-label": `Valor recebido em ${f.nome}` }), nota = el("p", { classe: "falta forte", role: "status" }), ok = el("button", { classe: "btn azul largo grande", type: "button" });
      const mudou = (c) => {
        const passou = c > max && f.tipo !== "dinheiro";
        nota.className = passou ? "aviso-campo" : "falta forte";
        nota.textContent = passou ? (f.tipo === "credito_loja" ? `O vale-troca cobre até ${brl(max)}.` : f.tipo === "crediario" ? `O limite do cliente permite ${brl(max)}.` : "O valor não pode passar do total.") : c > falta ? `Troco: ${brl(c - falta)}` : c < falta ? `Vai faltar ${brl(falta - c)}` : "\u00a0";
        ok.disabled = passou || c < 1; ok.textContent = c >= falta ? "Concluir venda" : "Receber e continuar";
      };
      const k = teclado(campo, mudou);
      const notas = f.tipo === "dinheiro" && [...new Set([falta, ...[2000, 5000, 10000, 20000].map((n) => Math.ceil(falta / n) * n)])].slice(0, 4);
      const parc = f.max > 1 && el("select", {}, Array.from({ length: f.max }, (_, n) => el("option", { value: n + 1 }, n ? `${n + 1} vezes` : "À vista"))); 
      ok.addEventListener("click", () => { const c = cent(campo.value); v.pagamentos.push({ forma_id: f.id, nome: f.nome, valor: Math.min(c, falta), recebido: c, parcelas: parc ? Number(parc.value) : 1 }); passo1(); });
      corpo.replaceChildren(el("p", { classe: "falta" }, `Valor recebido em ${f.nome}`), campo, nota, ...(notas ? [el("div", { classe: "chips" }, notas.map((n) => el("button", { classe: "chip", type: "button", clique: () => k.por(n) }, brl(n))))] : []),
        ...(parc ? [el("label", { classe: "campo" }, el("span", {}, f.tipo === "crediario" ? "Parcelas (a primeira vence em um mês)" : "Parcelas"), parc)] : []), k.t, ok, el("button", { classe: "btn limpo largo", type: "button", clique: passo1 }, "Escolher outra forma"));
      mudou(max);
    };
    passo1();
  }

  async function enviar(d, autorizacao) {
    const corpo = { tipo: D.tipo, chave: v.chave, itens: v.itens.map((i) => ({ variacao_id: i.id, loja_id: i.loja, quantidade: i.q, desconto: dec(i.desc), observacao: i.obs })), total: dec(total()), cliente_id: v.cliente?.id, vendedor_id: v.vendedor_id,
      entrega: v.entrega && { ...v.entrega, taxa: dec(v.entrega.taxa) }, validade: v.validade, observacao: v.observacao, origem_id: v.origem_id, caixa_sessao_id: v.caixa_sessao_id, autorizacao,
      pagamentos: v.pagamentos.map((p) => ({ forma_id: p.forma_id, valor: dec(p.valor), recebido: dec(p.recebido), parcelas: p.parcelas })) };
    const b = $("#concluir"); b.disabled = true; $$("button", d || document.createElement("i")).forEach((x) => { x.disabled = true; });
    try {
      const r = await api("/api/vendas", corpo);
      try { localStorage.removeItem(guarda); } catch { /* nada a limpar */ }
      d?.close(); pronto(r);
    } catch (e) {
      d?.close(); b.disabled = false;
      if (e.message.startsWith("AUTORIZAR:")) return autorizar(e.message.slice(11).replace(/^./, (c) => c.toUpperCase()));
      if (e.message.startsWith("PRECO:")) { await atualizarPrecos(); return aviso(e.message.slice(7).replace(/^./, (c) => c.toUpperCase())); }
      if (autorizacao) return autorizar(e.message);
      v.pagamentos = []; aviso(e.message);
    }
  }
  async function atualizarPrecos() {
    for (const i of v.itens) { try { const r = await api(`/api/produtos?q=${encodeURIComponent(i.sku)}`); for (const p of r.produtos) { const x = p.variacoes.find((k) => k.id === i.id); if (x) { i.preco = cent(x.preco); i.outras = x.outras; i.disp = daCasa(i) ? x.disponivel : x.outras.find((o) => o.id === i.loja)?.disponivel || 0; i.desc = Math.min(i.desc, i.q * i.preco); } } } catch { /* tenta no próximo envio */ } }
    v.pagamentos = []; desenhar();
  }
  function autorizar(motivo) {
    const e = el("input", { type: "email", autocomplete: "off" }), s = el("input", { type: "password", autocomplete: "off" });
    const f = el("form", { classe: "form" }, el("p", {}, motivo), el("label", { classe: "campo" }, el("span", {}, "E-mail do gerente"), e), el("label", { classe: "campo" }, el("span", {}, "Senha do gerente"), s), el("button", { classe: "btn azul" }, "Autorizar desconto"));
    const d = janela("Autorização do gerente", f); f.addEventListener("submit", (ev) => { ev.preventDefault(); enviar(d, { email: e.value, senha: s.value }); }); e.focus();
  }
  function pronto(r) {
    const novo = () => location.assign(D.tipo === "venda" ? "/vender" : `/vender?tipo=${D.tipo}`);
    const d = janela({ venda: "Venda concluída", pedido: "Pedido salvo", orcamento: "Orçamento salvo" }[D.tipo], el("div", { classe: "pronto" }, (() => { const i = icone("ok"); i.classList.add("grande"); return i; })(), el("p", { classe: "suave" }, `Número ${r.numero}`), el("strong", { classe: "v" }, brl(cent(r.total))),
      cent(r.troco) > 0 && el("p", { classe: "recado aviso" }, `Troco: ${brl(cent(r.troco))}`), temOutra() && quadroDivisao(), el("div", { classe: "formas" }, el("a", { classe: "btn", href: r.recibo, target: "_blank", rel: "noopener" }, icone("imprimir"), D.tipo === "venda" ? "Recibo" : "Imprimir"), el("a", { classe: "btn", href: r.ver }, icone("olho"), "Ver detalhes")), el("p", {}, "\u00a0"),
      el("button", { classe: "btn azul largo grande", clique: () => d.close() }, { venda: "Nova venda", pedido: "Novo pedido", orcamento: "Novo orçamento" }[D.tipo])));
    d.addEventListener("close", novo);
  }

  /* No celular a venda tem duas etapas: primeiro as peças, depois cliente, desconto, entrega e vendedor.
     A revisão entra no histórico para o botão de voltar do aparelho levar às peças, e não para fora da venda. */
  const celular = matchMedia("(max-width: 620px), (max-width: 900px) and (max-height: 520px)"), titulo = $("#titulo").textContent;
  function revisar(sim) { revisando = sim; aviso(); desenhar(); if (sim) { $("#lado").scrollTop = 0; $("#voltar").focus({ preventScroll: true }); } }
  $("#voltar").addEventListener("click", () => history.back());
  window.addEventListener("popstate", () => { if (revisando) { $$("dialog[open]").forEach((d) => d.close()); revisar(false); } });
  celular.addEventListener("change", () => { if (revisando) history.back(); else desenhar(); });

  $("#concluir").addEventListener("click", () => {
    aviso();
    if (D.tipo === "venda" && !D.caixas.length) return $("#sem-caixa").showModal();
    if (celular.matches && !revisando) { history.pushState({ revisar: 1 }, ""); return revisar(true); }
    if (D.tipo === "orcamento" && !v.cliente) return escolherCliente();
    if (D.tipo === "venda") pagar(); else enviar();
  });
  $("#limpar").addEventListener("click", () => { if (O) return location.assign(`/vendas/${O.id}`); v = nova(); vendo = true; aviso(); desenhar(); });
  function desenhar() {
    meio.replaceChildren(...(vendo ? vitrine() : listaItens()));
    $("#ver-produtos").textContent = vendo && v.itens.length ? `Ver a lista (${pecas()})` : "Ver produtos"; $("#ver-produtos").hidden = vendo && !v.itens.length;
    lado(); $("#total").textContent = brl(total()); $("#concluir").disabled = !v.itens.length; $("#limpar").hidden = revisando || (!v.itens.length && !O); salvar();
    const duas = celular.matches;
    $(".pdv").classList.toggle("revisando", revisando); $(".pdv").classList.toggle("sem-pecas", !v.itens.length);
    $("#titulo").textContent = revisando ? "Revisar" : titulo; $("#voltar").hidden = !revisando; $(".pdv .busca").hidden = revisando;
    $("#concluir").textContent = duas && !revisando ? "Continuar" : duas && D.tipo === "venda" ? "Receber" : VERBO;
    $("#rotulo-total").textContent = duas && v.itens.length ? `${pecas()} peça${pecas() > 1 ? "s" : ""}` : "Total";
  }
  vendo = !v.itens.length; desenhar(); procurar();
})();
