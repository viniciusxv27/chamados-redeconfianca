/* Abertura de /vendas/ (29/12/2026): os cartões que abrem embaixo da linha deles, um de cada vez por grupo, e os botões de
   troca do ranking do dia e do ranking da rede. Sem script os cartões continuam mostrando os números. */
(() => {
  "use strict";
  const inicio = document.getElementById("vdInicio");
  if (!inicio) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);

  function mostra(botao, abre) {
    const painel = document.getElementById(botao.dataset.abre);
    botao.setAttribute("aria-expanded", abre);
    if (painel) painel.hidden = !abre;
    return painel;
  }
  inicio.addEventListener("click", e => {
    const b = e.target.closest("[data-abre]");
    if (!b) return;
    const abre = b.getAttribute("aria-expanded") !== "true";
    b.parentElement.querySelectorAll(":scope > [data-abre][aria-expanded=true]").forEach(x => { if (x !== b) mostra(x, false); });
    const painel = mostra(b, abre);
    if (!abre || !painel) return;
    const r = painel.getBoundingClientRect();   // abriu fora da tela: anda só o que falta para ver o começo dele
    if (r.top > innerHeight - 140) b.scrollIntoView({ behavior: calmo ? "auto" : "smooth", block: "start" });
  });

  function troca(botoes, listas, campo, lista) {
    inicio.querySelectorAll(botoes).forEach(b => b.addEventListener("click", () => {
      inicio.querySelectorAll(botoes).forEach(x => { x.classList.toggle("vd-ativo", x === b); x.setAttribute("aria-pressed", x === b); });
      inicio.querySelectorAll(listas).forEach(l => l.classList.toggle("hidden", l.dataset[lista] !== b.dataset[campo]));
    }));
  }
  troca("[data-dia]", "[data-dia-lista]", "dia", "diaLista");
  troca("[data-ranking]", "[data-ranking-lista]", "ranking", "rankingLista");
})();
