/* Painel Diário e Parciais: atualização sozinha (D0 "ao vivo") e filtros que se aplicam ao trocar. */
(() => {
  "use strict";
  const app = document.getElementById("pnApp");
  if (!app) return;
  const intervalo = (Number(app.dataset.intervalo) || 60) * 1000;
  let ocupado = false;

  async function atualizar() {
    if (ocupado || document.hidden) return;
    ocupado = true;
    try {
      const r = await fetch(location.href, { headers: { "X-Painel-Parcial": "1" }, credentials: "same-origin" });
      if (!r.ok) return;
      const html = await r.text();
      const caixa = document.createElement("div");
      caixa.innerHTML = html;
      const novo = caixa.querySelector("#pnConteudo");
      const atual = document.getElementById("pnConteudo");
      if (!novo || !atual) return;
      const rolagem = [...atual.querySelectorAll(".pn-scroll")].map(el => el.scrollLeft);
      // o que a pessoa abriu ("Ver detalhes", "Ver todas as linhas") continua aberto depois de atualizar
      const abertos = new Set([...atual.querySelectorAll("details[data-det][open]")].map(el => el.dataset.det));
      const tabelas = new Set([...atual.querySelectorAll(".pn-tabela.aberta[data-tab]")].map(el => el.dataset.tab));
      const lojas = new Map([...atual.querySelectorAll("[data-abre]")].map(el => [el.dataset.abre, el.getAttribute("aria-expanded") === "true"]));
      atual.replaceWith(novo);
      novo.querySelectorAll("[data-abre]").forEach(el => { if (lojas.has(el.dataset.abre)) abrirLoja(el, lojas.get(el.dataset.abre)); });
      novo.querySelectorAll("[data-abre-todas]").forEach(contarAbertas);
      [...novo.querySelectorAll(".pn-scroll")].forEach((el, i) => { el.scrollLeft = rolagem[i] || 0; });
      novo.querySelectorAll("details[data-det]").forEach(el => { if (abertos.has(el.dataset.det)) el.open = true; });
      novo.querySelectorAll(".pn-tabela[data-tab]").forEach(el => { if (tabelas.has(el.dataset.tab)) el.classList.add("aberta"); });
      const hora = document.getElementById("pnHora");
      if (hora && novo.dataset.atualizado) hora.textContent = novo.dataset.atualizado;
    } catch (e) {
      /* sem rede: tenta de novo no próximo ciclo */
    } finally {
      ocupado = false;
    }
  }
  setInterval(atualizar, intervalo);

  // Detalhado: o + da loja mostra os CNs dela (e o botão do título, os de todas)
  function abrirLoja(botao, aberta) {
    botao.setAttribute("aria-expanded", aberta);
    botao.closest("tbody").querySelectorAll("tr[data-pai]").forEach(tr => {
      if (tr.dataset.pai === botao.dataset.abre) tr.hidden = !aberta;
    });
  }
  function contarAbertas(todas) {
    const bs = [...todas.closest(".pn-tabela").querySelectorAll("[data-abre]")];
    todas.setAttribute("aria-expanded", bs.length > 0 && bs.every(b => b.getAttribute("aria-expanded") === "true"));
  }

  // Exportar PDF: o servidor monta o arquivo; o botão avisa que está fazendo e não deixa pedir duas vezes
  async function exportar(a) {
    if (a.classList.contains("ocupado")) return;
    const rot = a.querySelector("span"), antes = rot.textContent;
    a.classList.add("ocupado");
    rot.textContent = "Gerando o PDF…";
    try {
      const r = await fetch(a.href, { credentials: "same-origin" });
      if (!r.ok || !(r.headers.get("Content-Type") || "").includes("pdf")) throw new Error("sem pdf");
      const nome = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "");
      const url = URL.createObjectURL(await r.blob());
      const baixar = document.createElement("a");
      baixar.href = url;
      baixar.download = nome ? nome[1] : "painel.pdf";
      document.body.appendChild(baixar);
      baixar.click();
      baixar.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      rot.textContent = antes;
    } catch (e) {
      rot.textContent = "Não saiu. Tentar de novo";
    } finally {
      a.classList.remove("ocupado");
    }
  }

  // tabela longa: mostra as 15 primeiras linhas; o botão abre/fecha o resto
  app.addEventListener("click", e => {
    const pdf = e.target.closest("[data-pdf]");
    if (pdf && !e.ctrlKey && !e.metaKey) { e.preventDefault(); exportar(pdf); return; }
    const loja = e.target.closest("[data-abre]");
    if (loja) {
      abrirLoja(loja, loja.getAttribute("aria-expanded") !== "true");
      const t = loja.closest(".pn-tabela").querySelector("[data-abre-todas]");
      if (t) contarAbertas(t);
      return;
    }
    const todas = e.target.closest("[data-abre-todas]");
    if (todas) {
      const abrir = todas.getAttribute("aria-expanded") !== "true";
      todas.closest(".pn-tabela").querySelectorAll("[data-abre]").forEach(b => abrirLoja(b, abrir));
      todas.setAttribute("aria-expanded", abrir);
      return;
    }
    const btn = e.target.closest("[data-ver-todas]");
    if (!btn) return;
    const tab = btn.closest(".pn-tabela");
    if (tab) tab.classList.toggle("aberta");
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) atualizar(); });

  // trocar um filtro de lista já aplica (data e campos de texto esperam o "Aplicar")
  const form = document.getElementById("pnFiltros");
  if (form) {
    form.addEventListener("change", e => {
      if (e.target.tagName !== "SELECT") return;
      if (e.target.name === "coord") {  // loja e CN dependem da coordenação
        const loja = form.querySelector("[name=loja]");
        const cn = form.querySelector("[name=cn]");
        if (loja) loja.value = "";
        if (cn) cn.value = "";
      }
      if (e.target.name === "loja") {
        const cn = form.querySelector("[name=cn]");
        if (cn) cn.value = "";
      }
      form.requestSubmit ? form.requestSubmit() : form.submit();
    });
  }
})();
