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
      atual.replaceWith(novo);
      [...novo.querySelectorAll(".pn-scroll")].forEach((el, i) => { el.scrollLeft = rolagem[i] || 0; });
      const hora = document.getElementById("pnHora");
      if (hora && novo.dataset.atualizado) hora.textContent = novo.dataset.atualizado;
    } catch (e) {
      /* sem rede: tenta de novo no próximo ciclo */
    } finally {
      ocupado = false;
    }
  }
  setInterval(atualizar, intervalo);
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
