/* Parciais (22/12/2026): clicar numa loja abre os consultores dela; a tabela do pilar abre em tela cheia; as abas e os
   períodos trocam sem recarregar a página; busca de loja, filtro do campeonato e a dica das barras do ranking.
   A atualização de minuto em minuto e o PDF continuam no painel.js. */
(() => {
  "use strict";
  const app = document.getElementById("pnApp");
  if (!app || !app.classList.contains("pcx")) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt) e.textContent = txt; return e; };

  // ── janela ────────────────────────────────────────────────────────
  let janela = null, voltarPara = null;
  function fechar() {
    if (!janela) return;
    const j = janela;
    janela = null;
    document.documentElement.classList.remove("pcx-parado");
    j.classList.add("fechando");
    setTimeout(() => j.remove(), calmo ? 0 : 160);
    if (voltarPara && voltarPara.isConnected) voltarPara.focus();
  }
  function abrir(titulo, sub, cheia) {
    fechar();
    voltarPara = document.activeElement;
    janela = el("div", "pcx pcx-janela" + (cheia ? " cheia" : ""));
    janela.setAttribute("role", "dialog");
    janela.setAttribute("aria-modal", "true");
    janela.setAttribute("aria-label", titulo);
    const caixa = el("div", "micro-modal-content"), cab = el("div", "micro-modal-header"), t = el("div", "micro-modal-heading");
    const ic = el("span", "micro-modal-icon"), txt = el("div", "micro-modal-titles"), x = el("button", "pcx-fechar"), corpo = el("div", "micro-modal-corpo");
    ic.append(el("i", cheia ? "fas fa-expand" : "fas fa-id-badge"));
    txt.append(el("span", "micro-modal-sub", sub), el("h5", "modal-title", titulo));
    x.type = "button";
    x.setAttribute("aria-label", "Fechar");
    x.append(el("i", "fas fa-xmark"));
    x.addEventListener("click", fechar);
    t.append(ic, txt);
    cab.append(t, x);
    caixa.append(cab, corpo);
    janela.append(caixa);
    janela.addEventListener("click", e => { if (e.target === janela) fechar(); });
    document.body.append(janela);
    document.documentElement.classList.add("pcx-parado");
    x.focus();
    return corpo;
  }
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { fechar(); document.querySelectorAll(".pcx-troca[open]").forEach(d => { d.open = false; }); }
    if (e.key === "Tab" && janela) {
      const f = [...janela.querySelectorAll("button, a[href], [tabindex='0']")];
      const i = f.indexOf(document.activeElement);
      if (i < 0 || (e.shiftKey ? i === 0 : i === f.length - 1)) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); }
    }
    if ((e.key === "Enter" || e.key === " ") && e.target.matches && e.target.matches(".res-row-loja")) { e.preventDefault(); consultores(e.target); }
  });

  async function consultores(linha) {
    const cartao = linha.closest("[data-pilar]");
    const q = new URLSearchParams(location.search);
    ["aba", "id", "l", "c", "formato"].forEach(k => q.delete(k));
    q.set("cns", linha.dataset.loja);
    q.set("pilar", cartao.dataset.pilar);
    const corpo = abrir(linha.dataset.lojaNome, `Resultados por consultor · ${cartao.dataset.nome.toUpperCase()}`);
    const minha = janela;
    corpo.append(el("div", "pcx-carregando"));
    try {
      const r = await fetch(`${location.pathname}?${q}`, { credentials: "same-origin" });
      if (!r.ok) throw new Error(r.status);
      const html = await r.text();
      if (janela === minha) corpo.innerHTML = html;
    } catch (e) {
      if (janela !== minha) return;
      corpo.innerHTML = "";
      const v = el("div", "empty-state");
      v.append(el("i", "fas fa-plug"), el("p", "", "Não deu para abrir os consultores agora. Feche e clique na loja de novo."));
      corpo.append(v);
    }
  }
  function expandir(botao) {
    const c = botao.closest("[data-nome]"), tab = c.querySelector("[data-rola]");
    const copia = tab.cloneNode(true);
    copia.classList.remove("u-desktop-only");
    if (c.dataset.pilar) { copia.dataset.pilar = c.dataset.pilar; copia.dataset.nome = c.dataset.nome; }
    abrir(c.dataset.nome, "Todas as lojas", true).append(copia);
  }

  // ── trocar sem recarregar ─────────────────────────────────────────
  let pedido = 0;
  async function ir(url, empilha) {
    const meu = ++pedido, atual = document.getElementById("pnConteudo");
    const aba = atual.querySelector(".pcx-aba");
    if (aba) aba.classList.add("pcx-indo");
    try {
      const r = await fetch(url, { headers: { "X-Painel-Parcial": "1" }, credentials: "same-origin" });
      if (!r.ok) throw new Error(r.status);
      const caixa = document.createElement("div");
      caixa.innerHTML = await r.text();
      const novo = caixa.querySelector("#pnConteudo");
      if (meu !== pedido) return;
      if (!novo) throw new Error("sem miolo");
      if (empilha) history.pushState({ pcx: 1 }, "", url);
      document.getElementById("pnConteudo").replaceWith(novo);
      preparar(novo);
    } catch (e) {
      if (meu === pedido) location.href = url;
    }
  }
  window.addEventListener("popstate", () => ir(location.href, false));

  // ── cliques ───────────────────────────────────────────────────────
  document.addEventListener("click", e => {
    document.querySelectorAll(".pcx-troca[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; });
    const alvo = s => e.target.closest(s);
    if (!alvo(".pcx")) return;
    const loja = alvo(".res-row-loja, .res-card-loja");
    if (loja) { consultores(loja); return; }
    const ex = alvo("[data-expandir]");
    if (ex) { expandir(ex); return; }
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    const vai = alvo("[data-ir]");
    if (vai) {
      const c = document.querySelector(vai.getAttribute("href"));
      if (!c) return;
      e.preventDefault();
      c.scrollIntoView({ behavior: calmo ? "auto" : "smooth", block: "start" });
      c.classList.remove("pcx-alvo");
      void c.offsetWidth;
      c.classList.add("pcx-alvo");
      return;
    }
    const link = alvo("a[data-suave]");
    if (link) { e.preventDefault(); ir(link.href, true); }
  });
  app.addEventListener("submit", e => {
    if (!e.target.matches("[data-form-suave]")) return;
    e.preventDefault();
    ir(`${location.pathname}?${new URLSearchParams(new FormData(e.target))}`, true);
  });
  app.addEventListener("input", e => {
    if (!e.target.matches("[data-busca]")) return;
    const limpo = t => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const q = limpo(e.target.value.trim());
    let n = 0;
    app.querySelectorAll(".gerente-loja-card").forEach(c => { const some = !!q && !limpo(c.dataset.nome).includes(q); c.style.display = some ? "none" : ""; n += !some; });
    app.querySelector("[data-busca-vazia]").hidden = n > 0;
  });
  let quadro = "";
  const filtrarQuadros = () => app.querySelectorAll("[data-quadro]").forEach(q => { (q.closest(".rc-table-scroll") || q).style.display = !quadro || q.dataset.quadro === quadro ? "" : "none"; });
  app.addEventListener("change", e => {
    if (e.target.matches("[data-filtra-quadro]")) { quadro = e.target.value; filtrarQuadros(); }
    else if (e.target.matches("select[data-aplica]")) ir(`${location.pathname}?${new URLSearchParams(new FormData(e.target.form))}`, true);
    else if (e.target.matches("#pnFiltros select")) e.target.form.requestSubmit ? e.target.form.requestSubmit() : e.target.form.submit();
  });
  // a atualização de minuto em minuto troca o miolo: o filtro do campeonato e os filtros fechados no celular continuam
  function preparar(raiz) {
    const s = raiz.querySelector("[data-filtra-quadro]");
    if (s && quadro) { s.value = quadro; if (s.value !== quadro) quadro = s.value = ""; filtrarQuadros(); }
    const f = raiz.querySelector(".pcx-filtros");
    if (f && matchMedia("(max-width: 991.98px)").matches) f.open = false;
  }
  new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => { if (n.id === "pnConteudo") preparar(n); }))).observe(app.querySelector(".pcx-dentro"), { childList: true });
  preparar(document.getElementById("pnConteudo"));

  // ── dica das barras ───────────────────────────────────────────────
  const dica = el("div", "pcx-dica");
  document.body.append(dica);
  app.addEventListener("pointermove", e => {
    const b = e.target.closest("[data-dica]");
    if (!b) { dica.classList.remove("on"); return; }
    const [nome, pilar, valor] = b.dataset.dica.split("|");
    dica.replaceChildren(el("span", "", `${nome} · ${pilar}`), el("b", "", valor));
    dica.style.left = `${Math.min(e.clientX + 14, innerWidth - dica.offsetWidth - 10)}px`;
    dica.style.top = `${e.clientY + 16}px`;
    dica.classList.add("on");
  });
  app.addEventListener("pointerleave", () => dica.classList.remove("on"));
})();
