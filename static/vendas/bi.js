/* Painel Diário (22/12/2026): a dica dos visuais da capa (dia do mês e anel dos pilares) e o botão "Páginas".
   A atualização de minuto em minuto, o PDF e a tela cheia continuam no painel.js. */
(() => {
  "use strict";
  const app = document.getElementById("pnApp");
  if (!app) return;
  const dica = document.createElement("div");
  dica.className = "bi-dica";
  document.body.append(dica);
  function mostrar(el, x, y) {
    const nativo = el.querySelector("title");   // o ponto do gráfico já tem a dica do navegador: fica só a nossa
    if (nativo) nativo.remove();
    const [cab, val, sub] = el.dataset.biDica.split("|"), b = document.createElement("b"), s = document.createElement("span");
    b.textContent = val;
    s.textContent = sub;
    dica.replaceChildren(cab, b, s);
    dica.style.left = `${Math.max(8, Math.min(x + 14, innerWidth - dica.offsetWidth - 10))}px`;
    dica.style.top = `${Math.max(8, Math.min(y + 16, innerHeight - dica.offsetHeight - 10))}px`;
    dica.classList.add("on");
  }
  const some = () => dica.classList.remove("on");
  app.addEventListener("pointermove", e => { const el = e.target.closest("[data-bi-dica]"); if (el) mostrar(el, e.clientX, e.clientY); else some(); });
  app.addEventListener("pointerleave", some);
  app.addEventListener("focusin", e => { const el = e.target.closest("[data-bi-dica]"); if (el) { const r = el.getBoundingClientRect(); mostrar(el, r.left, r.top + 20); } });
  app.addEventListener("focusout", some);
  // "Um dia | De – até": troca os campos de data; só os da aba escolhida vão no endereço (os outros ficam desligados)
  const modo = document.querySelector(".bi-modo");
  if (modo) modo.addEventListener("click", e => {
    const bt = e.target.closest("[data-modo]");
    if (!bt) return;
    modo.querySelectorAll("[data-modo]").forEach(b => b.setAttribute("aria-selected", b === bt));
    document.querySelectorAll("#pnFiltros [data-do-modo]").forEach(l => {
      l.hidden = l.dataset.doModo !== bt.dataset.modo;
      l.querySelector("input").disabled = l.hidden;
    });
    const campo = document.querySelector("#pnFiltros [data-do-modo]:not([hidden]) input");
    if (campo) campo.focus();
  });
  const troca = document.querySelector(".bi-troca");
  if (troca) {
    document.addEventListener("click", e => { if (troca.open && !troca.contains(e.target)) troca.open = false; });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && troca.open) { troca.open = false; troca.querySelector("summary").focus(); } });
  }
})();
