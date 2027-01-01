/* Comportamento comum: janelas, linhas que abrem, criação rápida e seletor de peças. */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

/* Monta elementos sem innerHTML: texto de cliente ou produto nunca vira código. */
function el(tag, props = {}, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "clique") e.addEventListener("click", v);
    else if (k === "classe") e.className = v;
    else if (v === true) e.setAttribute(k, "");
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  e.append(...filhos.flat().filter((f) => f != null && f !== false));
  return e;
}
const NS = "http://www.w3.org/2000/svg";
function icone(nome) {
  const s = document.createElementNS(NS, "svg"), u = document.createElementNS(NS, "use");
  s.setAttribute("class", "icone"); s.setAttribute("aria-hidden", "true");
  u.setAttribute("href", `/static/icones.svg#${nome}`); s.append(u); return s;
}
function bolinha(hex) {
  const s = document.createElementNS(NS, "svg"), c = document.createElementNS(NS, "circle");
  s.setAttribute("class", "cor"); s.setAttribute("viewBox", "0 0 18 18"); s.setAttribute("aria-hidden", "true");
  for (const [k, v] of Object.entries({ cx: 9, cy: 9, r: 8, fill: hex || "none" })) c.setAttribute(k, v);
  s.append(c); return s;
}
/* Dinheiro sempre em centavos inteiros. */
const cent = (t) => {
  t = String(t ?? "").replace(/[^\d,.-]/g, "");
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  const n = Math.round(parseFloat(t) * 100); return Number.isFinite(n) ? n : 0;
};
const brl = (c) => (c / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const dec = (c) => (c / 100).toFixed(2);
const virg = (c) => dec(c).replace(".", ",");
const esperar = (f, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); }; };
function novoId() {
  if (crypto.randomUUID) return crypto.randomUUID();          // só existe em HTTPS
  const b = crypto.getRandomValues(new Uint8Array(16)); b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
async function api(url, corpo) {
  let r;
  try {
    r = await fetch(url, corpo ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) } : {});
  } catch { throw new Error("Sem conexão. Confira a internet e toque de novo."); }
  if (r.status === 401) { location.reload(); throw new Error("Sua sessão terminou."); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.erro || "Algo deu errado. Tente de novo.");
  return d;
}

/* "2 disponíveis", "Em pedido" ou "Sem estoque": separado para cliente não é a mesma coisa que acabou. */
const quanto = (x) => x.disponivel > 0 ? `${x.disponivel} disponíve${x.disponivel > 1 ? "is" : "l"}` : x.separado > 0 ? "Em pedido" : "Sem estoque";

/* "Loja Praia" vira "Praia" onde o espaço é curto. */
const curto = (nome) => nome.replace(/^loja\s+/i, "");
/* Janela de escolher cor e tamanho. daOutra: recebe a peça que só há em outra loja (na venda). */
function janelaGrade(p, escolher, semLimite, daOutra) {
  const fora = (v) => !!daOutra && v.disponivel < 1 && v.outras.length > 0;
  const onde = (v) => !fora(v) ? quanto(v) : v.outras.length === 1 ? `${curto(v.outras[0].nome)}: ${v.outras[0].disponivel}` : `${v.outras.reduce((s, o) => s + o.disponivel, 0)} em outras`;
  const d = el("dialog", { "aria-label": p.nome }), grupos = new Map();
  for (const v of p.variacoes) { const k = v.cor || ""; if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(v); }
  d.append(el("div", { classe: "cab" }, el("h2", {}, p.nome), el("button", { classe: "btn redondo limpo", "aria-label": "Fechar", clique: () => d.close() }, icone("fechar"))),
    el("div", { classe: "grade" }, [...grupos].map(([cor, vs]) => el("div", {},
      cor && el("div", { classe: "cor-nome" }, bolinha(vs[0].hex), cor),
      el("div", { classe: "tams" }, vs.map((v) => el("button", { classe: `tam${fora(v) ? " outra" : ""}`, type: "button", disabled: !semLimite && v.disponivel < 1 && !fora(v), clique: () => { d.close(); (fora(v) ? daOutra : escolher)(v); } },
        v.tamanho || "Única", el("small", {}, onde(v)))))))),
    ...(p.variacoes.some(fora) ? [el("p", { classe: "p suave nota-grade" }, "Em amarelo: a peça está em outra loja, e o valor dela vai para lá.")] : []));
  d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal();
}

document.addEventListener("click", (ev) => {
  const abre = ev.target.closest("[data-abre]");
  if (abre) return $(abre.dataset.abre).showModal();
  if (ev.target.closest("[data-fecha]")) return ev.target.closest("dialog").close();
  if (ev.target.closest("[data-imprimir]")) return window.print();
  const copia = ev.target.closest("[data-copia]");
  if (copia) return copiar(copia);
  const linha = ev.target.closest("tr.toca");
  if (linha && !ev.target.closest("a,button,input,select,summary,form")) $("a.linha", linha)?.click();
});
/* Vindo do relatório de estoque: abre a edição já na parte da promoção. */
if (location.hash === "#promocao" && $("#editar")) {
  $("#editar").showModal(); const mais = $("#editar details"); mais.open = true; $("[name=preco_promocional]", mais).focus();
}
/* O captcha precisa de 300 px; em tela muito estreita usa o modelo compacto. Roda antes do script da Cloudflare. */
{ const c = $(".cf-turnstile"); if (c && c.clientWidth < 300) c.dataset.size = "compact"; }
/* Copia a chave Pix. Sem HTTPS o navegador não deixa: o campo fica selecionado para copiar à mão. */
async function copiar(b) {
  const campo = $("input", b.parentElement), nome = b.textContent;
  campo.focus(); campo.select();
  try { await navigator.clipboard.writeText(b.dataset.copia); b.textContent = "Copiada"; } catch { b.textContent = document.execCommand("copy") ? "Copiada" : "Segure para copiar"; }
  setTimeout(() => { b.textContent = nome; }, 2500);
}
/* Mudou o mês da mensalidade: as datas limite acompanham, no mesmo dia. */
$$("[data-mes]").forEach((s) => s.addEventListener("change", () => {
  const [a, m] = s.value.split("-").map(Number), ultimo = new Date(a, m, 0).getDate();
  $$("input[type=date]", s.form).forEach((d) => {
    d.value = `${s.value.slice(0, 8)}${String(Math.min(+d.dataset.dia, ultimo)).padStart(2, "0")}`;
  });
}));
/* Um envio só: segura o segundo toque. */
document.addEventListener("submit", (ev) => {
  if (ev.target.dataset.enviado) { ev.preventDefault(); return; }
  if (ev.target.method === "post") ev.target.dataset.enviado = "1";
});
window.addEventListener("pageshow", (e) => { if (e.persisted) $$("form[data-enviado]").forEach((f) => delete f.dataset.enviado); });
$$("[data-envia]").forEach((s) => s.addEventListener("change", () => s.form.requestSubmit()));

/* Subcategoria mostra só as opções da categoria escolhida. */
$$("[data-depende]").forEach((s) => {
  const pai = $(s.dataset.depende); let todas = $$("option[data-pai]", s);
  const filtrar = () => {
    const atual = s.value, minhas = todas.filter((o) => o.dataset.pai === pai.value);
    s.replaceChildren(el("option", { value: "" }, !pai.value ? "Escolha a categoria antes" : minhas.length ? "Escolha" : "Crie a primeira no +"), ...minhas);
    s.value = minhas.some((o) => o.value === atual) ? atual : "";
  };
  s.incluir = (o) => { todas.push(o); filtrar(); s.value = o.value; };
  pai.addEventListener("change", filtrar); filtrar();
});

/* Campo de cor com a opção de deixar sem amostra. */
function campoCor(hex) {
  const cor = el("input", { type: "color", name: "hex", value: hex || "#888888" }), usa = el("input", { type: "checkbox", name: "tem_cor", value: "1", checked: !!hex });
  cor.addEventListener("input", () => { usa.checked = true; });
  return { valor: () => usa.checked ? cor.value : "", html: el("div", { classe: "com-cor" }, cor, el("label", { classe: "marca" }, usa, "Mostrar esta amostra ao lado do nome")) };
}
const TITULOS = { marca: "marca", cor: "cor", categoria: "categoria", subcategoria: "subcategoria", despesa: "categoria de despesa" };

/* Criar item de lista sem sair do cadastro. */
$$("[data-criar]").forEach((b) => b.addEventListener("click", () => {
  const tipo = b.dataset.criar, titulo = `Nova ${TITULOS[tipo]}`, pai = b.dataset.pai || (b.dataset.paiDe && $(b.dataset.paiDe).value);
  const nome = el("input", { required: true, maxlength: 60, autocomplete: "off" }), erro = el("p", { classe: "aviso-campo", role: "alert" }), cor = tipo === "cor" && campoCor("");
  const d = el("dialog", { "aria-label": titulo }), f = el("form", { classe: "form" }, el("div", { classe: "cab" }, el("h2", {}, titulo)),
    el("label", { classe: "campo" }, el("span", {}, "Nome"), nome), cor && cor.html, erro,
    el("div", { classe: "acoes" }, el("button", { classe: "btn azul" }, "Criar"), el("button", { classe: "btn", type: "button", clique: () => d.close() }, "Voltar")));
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const r = await api(`/api/opcoes/${tipo}`, { nome: nome.value, pai_id: pai, hex: cor ? cor.valor() : undefined });
      if (!b.dataset.alvo) return location.reload();
      const alvo = $(b.dataset.alvo);
      if (alvo.incluir) alvo.incluir(el("option", { value: r.id, "data-pai": pai }, r.nome));
      else if (alvo.tagName === "SELECT") { alvo.append(el("option", { value: r.id, selected: true }, r.nome)); alvo.value = r.id; alvo.dispatchEvent(new Event("change")); }
      else { const i = el("input", { type: "checkbox", name: tipo, value: r.id, "data-nome": r.nome, checked: true }); alvo.append(el("label", { classe: "chip" }, i, cor && cor.valor() && bolinha(cor.valor()), r.nome)); i.dispatchEvent(new Event("change", { bubbles: true })); }
      d.close();
    } catch (e) { erro.textContent = e.message; }
  });
  d.append(f); d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal(); nome.focus();
}));

/* Mudar ou apagar um item de lista. O servidor confere os vínculos de novo. */
$$("[data-item]").forEach((b) => b.addEventListener("click", () => {
  const { item: tipo, id, nome, uso, hex, pai } = b.dataset, url = `/cadastros/${tipo}/${id}`, plural = /^[1] [^ ]+$/.test(uso) ? "usa" : "usam";
  let grupos = null;
  if (tipo === "subcategoria") grupos = el("select", { name: "pai_id" }, $$("[data-item=categoria]").map((c) => el("option", { value: c.dataset.id, selected: c.dataset.id === pai }, c.dataset.nome)));
  const d = el("dialog", { "aria-label": `Mudar ${nome}` });
  d.append(...[el("div", { classe: "cab" }, el("h2", {}, `Mudar ${TITULOS[tipo]}`), el("button", { classe: "btn redondo limpo", type: "button", "aria-label": "Fechar", clique: () => d.close() }, icone("fechar"))),
    uso && el("p", { classe: "recado aviso" }, icone("aviso"), tipo === "categoria" ? `Dentro dela: ${uso}. O nome novo aparece em tudo.` : `${uso} ${plural} este item. A mudança aparece em tudo.`),
    el("form", { method: "post", action: url, classe: "form" }, el("label", { classe: "campo" }, el("span", {}, "Nome"), el("input", { name: "nome", value: nome, required: true, maxlength: 60, autocomplete: "off" })),
      grupos && el("label", { classe: "campo" }, el("span", {}, "Categoria"), grupos), tipo === "cor" && campoCor(hex).html, el("button", { classe: "btn azul" }, "Salvar")),
    el("form", { method: "post", action: `${url}/apagar`, classe: "apagar" }, el("button", { classe: "btn perigo", disabled: !!uso }, icone("lixo"), "Apagar"), el("p", { classe: "p suave" }, uso ? "Só dá para apagar quando nada estiver usando." : "Nada usa este item. Apagar não tem volta."))].filter(Boolean));
  d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal();
}));

/* Cadastro: quantidade de cada cor e tamanho marcados. */
const matriz = $("#matriz");
if (matriz) {
  const desenhar = () => {
    const antes = Object.fromEntries($$("input", matriz).map((i) => [i.name, i.value]));
    const marcadas = (n) => $$(`input[name=${n}]:checked`).map((i) => ({ id: i.value, nome: i.dataset.nome }));
    let cores = marcadas("cor"), tams = marcadas("tamanho");
    $("#ean").hidden = cores.length > 1 || tams.length > 1;
    if (!cores.length) cores = [{ id: 0, nome: "Quantidade" }];
    if (!tams.length) tams = [{ id: 0, nome: "Peças" }];
    matriz.replaceChildren(el("table", { classe: "lista fixa" }, el("thead", {}, el("tr", {}, el("th", {}, ""), tams.map((t) => el("th", {}, t.nome)))),
      el("tbody", {}, cores.map((c) => el("tr", {}, el("th", { scope: "row" }, c.nome), tams.map((t) => { const n = `qtd_${c.id}_${t.id}`;
        return el("td", {}, el("input", { classe: "entrada", name: n, inputmode: "numeric", pattern: "[0-9]*", placeholder: "0", size: 3, value: antes[n] || "", "aria-label": `${c.nome} ${t.nome}` })); }))))));
  };
  document.addEventListener("change", (e) => { if (["cor", "tamanho"].includes(e.target.name)) desenhar(); });
  desenhar();
}

/* Seletor de peças: compras e transferências. */
const seletor = $("#seletor");
if (seletor) {
  const busca = $("#seletor-busca"), res = $("#seletor-resultados"), corpo = $("#seletor-itens"), custo = seletor.dataset.custo === "1", total = $("#seletor-total");
  const somar = () => { if (total) total.textContent = brl($$("tr", corpo).reduce((s, tr) => s + (parseInt($("[name=quantidade]", tr).value, 10) || 0) * cent($("[name=custo]", tr)?.value), 0)); };
  const incluir = (v) => {
    const ja = $(`tr[data-v="${v.id}"]`, corpo);
    if (ja) { const q = $("[name=quantidade]", ja); q.value = (parseInt(q.value, 10) || 0) + 1; somar(); return; }
    corpo.append(el("tr", { "data-v": v.id }, el("td", {}, el("b", {}, v.rotulo), el("div", { classe: "p suave" }, `${v.sku} · ${v.disponivel} na loja`), el("input", { type: "hidden", name: "variacao_id", value: v.id })),
      el("td", {}, el("input", { classe: "entrada", name: "quantidade", value: 1, inputmode: "numeric", pattern: "[0-9]*", size: 4, required: true, "aria-label": `Quantidade de ${v.rotulo}` })),
      custo && el("td", {}, el("input", { classe: "entrada", name: "custo", placeholder: "0,00", inputmode: "decimal", size: 7, required: true, "aria-label": `Custo de ${v.rotulo}` })),
      el("td", {}, el("button", { classe: "btn redondo limpo", type: "button", "aria-label": `Tirar ${v.rotulo}`, clique: (e) => { e.currentTarget.closest("tr").remove(); somar(); } }, icone("lixo")))));
    somar();
  };
  const procurar = async () => {
    const q = busca.value.trim(); if (!q) { res.replaceChildren(); return; }
    try {
      const d = await api(`/api/produtos?q=${encodeURIComponent(q)}`); if (q !== busca.value.trim()) return;
      if (d.exato) { for (const p of d.produtos) { const v = p.variacoes.find((x) => x.id === d.exato); if (v) { incluir(v); busca.value = ""; res.replaceChildren(); return; } } }
      res.replaceChildren(...(d.produtos.length ? d.produtos.map((p) => el("button", { classe: "resultado", type: "button", clique: () => p.variacoes.length === 1 ? incluir(p.variacoes[0]) : janelaGrade(p, incluir, custo) }, el("b", {}, p.nome), el("span", { classe: "p suave" }, `${p.codigo} · ${p.disponivel} na loja`))) : [el("p", { classe: "suave" }, "Nada encontrado.")]));
    } catch (e) { res.textContent = e.message; }
  };
  busca.addEventListener("input", esperar(procurar, 250));
  busca.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); procurar(); } });
  corpo.addEventListener("input", somar);
}
