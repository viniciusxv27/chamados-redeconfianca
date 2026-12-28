/* "Ver Projeção" (28/12/2026): abre a comissão projetada do pilar. Troca de pilar e de vendedor sem fechar; enquanto o
   Simulador ainda calcula, tenta de novo sozinho. */
(() => {
  "use strict";
  const app = document.getElementById("pnApp"), cx = document.getElementById("pjcJanela");
  if (!app || !cx || !cx.showModal) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  let pedido = 0, origem = null, relogio = 0, veioDaLista = false, atual = { pilar: "", cn: "" };

  function contar(el) {
    const fim = el.textContent.trim(), m = /^(\D*)(\d[\d.]*)(,\d+)?(.*)$/.exec(fim);
    if (calmo || !m) return;
    const alvo = parseFloat(m[2].replace(/\./g, "") + (m[3] || "").replace(",", ".")), t0 = performance.now();
    if (!alvo) return;
    const passo = agora => {
      const k = Math.max(0, Math.min(1, (agora - t0) / 700));
      if (k >= 1 || !el.isConnected) { el.textContent = fim; return; }
      el.textContent = m[1] + (alvo * (1 - Math.pow(1 - k, 3))).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + m[4];
      requestAnimationFrame(passo);
    };
    requestAnimationFrame(passo);
  }

  const casca = txt => `<div class="pjc-caixa"><header class="pjc-cab"><div class="pjc-tit"><small>Projeção de comissão</small><h2 id="pjcTit">${txt}</h2></div>
    <button type="button" class="pjc-x" data-pjc-fechar aria-label="Fechar"><i class="fas fa-xmark"></i></button></header><div class="pjc-corpo"></div></div>`;

  async function carregar(pilar, cn) {
    const meu = ++pedido;
    clearTimeout(relogio);
    atual = { pilar, cn };
    cx.classList.add("carregando");
    const u = new URL(location.href);
    u.searchParams.delete("formato");
    u.searchParams.set("projecao", pilar);
    if (cn) u.searchParams.set("cn", cn);
    let html = "";
    try {
      const r = await fetch(u, { credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" } });
      const txt = r.ok ? await r.text() : "";
      if (txt.includes("pjc-caixa")) html = txt;   // sessão vencida volta a tela de login, que não entra na janela
    } catch (e) { /* sem rede: cai no aviso abaixo */ }
    if (meu !== pedido || !cx.open) return;
    cx.classList.remove("carregando");
    if (!html) {
      cx.innerHTML = casca("Não carregou");
      cx.querySelector(".pjc-corpo").innerHTML = '<div class="pjc-aviso"><i class="fas fa-triangle-exclamation"></i><p>Não deu para carregar a projeção agora.</p></div><button type="button" class="pn-btn pri" data-pjc-denovo>Tentar de novo</button>';
      return;
    }
    cx.innerHTML = html;
    if (cn && veioDaLista) cx.querySelector(".pjc-corpo").insertAdjacentHTML("afterbegin", '<button type="button" class="pjc-volta" data-pjc-todos><i class="fas fa-arrow-left"></i> Todos os vendedores</button>');
    cx.querySelectorAll("[data-pjc-num]").forEach(contar);
    if (cx.querySelector("[data-espera]")) relogio = setTimeout(() => { if (cx.open) carregar(atual.pilar, atual.cn); }, 15000);
  }

  function fechar() { if (cx.open) cx.close(); }
  cx.addEventListener("close", () => {
    pedido++; clearTimeout(relogio); cx.innerHTML = "";
    const volta = origem && document.querySelector(`[data-projecao="${origem}"]`);   // o cartão pode ter sido redesenhado
    if (volta) volta.focus({ preventScroll: true });
  });

  app.addEventListener("click", e => {
    const bt = e.target.closest("[data-projecao]");
    if (!bt) return;
    origem = bt.dataset.projecao;
    veioDaLista = false;
    cx.innerHTML = casca("Carregando…");
    if (!cx.open) cx.showModal();
    carregar(origem, "");
  });
  cx.addEventListener("click", e => {
    if (e.target === cx || e.target.closest("[data-pjc-fechar]")) return fechar();
    const p = e.target.closest("[data-pjc-pilar]"), cn = e.target.closest("[data-pjc-cn]");
    if (p) carregar(p.dataset.pjcPilar, atual.cn);
    else if (cn) { veioDaLista = true; carregar(atual.pilar, cn.dataset.pjcCn); }
    else if (e.target.closest("[data-pjc-todos]")) { veioDaLista = false; carregar(atual.pilar, ""); }
    else if (e.target.closest("[data-pjc-denovo]")) carregar(atual.pilar, atual.cn);
  });
  const limpo = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  cx.addEventListener("input", e => {
    if (!e.target.matches("[data-pjc-busca]")) return;
    const termo = limpo(e.target.value);
    let vistos = 0;
    cx.querySelectorAll(".pjc-lista li").forEach(li => { li.hidden = !limpo(li.dataset.nome).includes(termo); vistos += !li.hidden; });
    cx.querySelector(".pjc-nada").hidden = vistos > 0;
  });
})();
