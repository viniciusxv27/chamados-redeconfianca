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
  // A vinheta da capa (28/12/2026): os quadros se revezam quando a barrinha da aba enche. Para com o mouse em cima, com o foco dentro
  // e no botão; quem pede menos movimento no sistema troca só pelo clique. A atualização de minuto em minuto mantém o quadro.
  const CHAVE = "vinheta-parada";
  let quadro = "", parada = false, puxou = null;
  try { parada = localStorage.getItem(CHAVE) === "1"; } catch (e) { /* sem armazenamento: começa andando */ }
  const caixaVin = () => document.querySelector("[data-vinheta]");
  function vinheta(k, foco) {
    const v = caixaVin();
    if (!v) return;
    const abas = [...v.querySelectorAll("[data-vin]")], aba = abas.find(b => b.dataset.vin === k) || abas[0];
    if (!aba) return;
    quadro = aba.dataset.vin;
    abas.forEach(b => { b.setAttribute("aria-selected", b === aba); b.tabIndex = b === aba ? 0 : -1; });
    v.querySelectorAll("[data-vin-quadro]").forEach(q => { const on = q.dataset.vinQuadro === quadro; q.classList.toggle("on", on); q.inert = !on; });
    v.classList.toggle("parada", parada);
    const p = v.querySelector("[data-vin-pausa]"), rot = parada ? "Continuar a troca" : "Pausar a troca";
    p.setAttribute("aria-pressed", parada);
    p.setAttribute("aria-label", rot);
    p.title = rot;
    p.firstElementChild.className = `fas ${parada ? "fa-play" : "fa-pause"}`;
    const faixa = aba.parentElement;   // no celular a faixa de abas rola: a aba da vez fica à vista
    if (faixa.scrollWidth > faixa.clientWidth) faixa.scrollTo({ left: aba.offsetLeft - (faixa.clientWidth - aba.offsetWidth) / 2, behavior: "smooth" });
    if (foco) aba.focus({ preventScroll: true });
  }
  function anda(passo, foco) {
    const v = caixaVin(), ks = v ? [...v.querySelectorAll("[data-vin]")].map(b => b.dataset.vin) : [];
    if (ks.length) vinheta(ks[(Math.max(0, ks.indexOf(quadro)) + passo + ks.length) % ks.length], foco);
  }
  if (caixaVin()) {
    vinheta("");
    app.addEventListener("click", e => {
      const aba = e.target.closest("[data-vin]");
      if (aba) { vinheta(aba.dataset.vin); return; }
      if (e.target.closest("[data-vin-pausa]")) {
        parada = !parada;
        try { localStorage.setItem(CHAVE, parada ? "1" : "0"); } catch (er) { /* idem */ }
        vinheta(quadro);
      }
    });
    app.addEventListener("keydown", e => {
      if (!e.target.closest("[data-vin]") || !["ArrowRight", "ArrowLeft"].includes(e.key)) return;
      e.preventDefault();
      anda(e.key === "ArrowRight" ? 1 : -1, true);
    });
    // contínua (uma volta = uma troca): o modulo.js conclui à força, 2,5 s depois de abrir, toda animação que tem fim
    app.addEventListener("animationiteration", e => { if (e.animationName === "bi-vin-tempo") anda(1); });
    app.addEventListener("touchstart", e => { const t = e.touches[0]; puxou = e.target.closest(".bi-vin-palco") ? [t.clientX, t.clientY] : null; }, { passive: true });
    app.addEventListener("touchend", e => {
      if (!puxou) return;
      const t = e.changedTouches[0], dx = t.clientX - puxou[0], dy = t.clientY - puxou[1];
      puxou = null;
      if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.6) anda(dx < 0 ? 1 : -1);
    }, { passive: true });
    new MutationObserver(ms => { if (ms.some(m => [...m.addedNodes].some(n => n.id === "pnConteudo"))) vinheta(quadro); })
      .observe(document.getElementById("pnConteudo").parentElement, { childList: true });
  }
  const troca = document.querySelector(".bi-troca");
  if (troca) {
    document.addEventListener("click", e => { if (troca.open && !troca.contains(e.target)) troca.open = false; });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && troca.open) { troca.open = false; troca.querySelector("summary").focus(); } });
  }
})();
