/* Módulo Vendas (22/12/2026): a gaveta de detalhe. Clicar numa venda, num cliente, numa barra do gráfico ou numa linha de
   ranking abre o detalhe do lado, sem sair da tela; "Abrir página" leva para a tela inteira. Ctrl/Cmd + clique abre em outra
   aba, como qualquer link. Se a busca falhar, o link abre normalmente. */
(() => {
  "use strict";
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const DETALHE = [/^\/vendas\/\d+\/$/, /^\/vendas\/clientes\/(?!sincronizar)[^/]+\/$/];
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };
  let g = null;   // {veu, painel, corpo, titulo, sub, acoes, pilha, foco}
  let pedido = 0;

  function montar() {
    const veu = el("div", "vd-gaveta-veu"), painel = el("aside", "vd-gaveta vd-mod"), cab = el("header", "vd-gaveta-cab"), lin = el("div", "vd-gaveta-lin");
    const volta = el("button", "vd-gaveta-bt", '<i class="fas fa-arrow-left"></i>'), abre = el("a", "vd-gaveta-bt", '<i class="fas fa-up-right-from-square"></i>'), solta = el("button", "vd-gaveta-bt", '<i class="fas fa-window-restore"></i>'), x = el("button", "vd-gaveta-bt", '<i class="fas fa-xmark"></i>');
    const tit = el("div", "vd-gaveta-tit"), titulo = el("b"), sub = el("small"), acoes = el("div", "vd-topo-acoes"), corpo = el("div", "vd-gaveta-corpo");
    volta.type = x.type = solta.type = "button"; volta.hidden = solta.hidden = true; x.dataset.g = "x";
    volta.setAttribute("aria-label", "Voltar"); x.setAttribute("aria-label", "Fechar"); abre.setAttribute("aria-label", "Abrir página inteira"); abre.title = "Abrir página inteira"; abre.dataset.pagina = "1";
    solta.setAttribute("aria-label", "Abrir em janela separada"); solta.title = "Abrir em janela separada";
    painel.setAttribute("role", "dialog"); painel.setAttribute("aria-modal", "true");
    tit.append(titulo, sub); lin.append(volta, tit, solta, abre, x); cab.append(lin, acoes); painel.append(cab, corpo);
    veu.addEventListener("click", fechar); x.addEventListener("click", fechar);
    volta.addEventListener("click", () => { g.pilha.pop(); carregar(g.pilha[g.pilha.length - 1]); });
    solta.addEventListener("click", () => {
      const w = Math.min(1180, screen.availWidth - 40), h = Math.min(860, screen.availHeight - 60);
      const j = window.open(abre.href, "vdSimulador", `popup=yes,width=${w},height=${h},left=${Math.max(0, (screen.availWidth - w) / 2)},top=20`);
      if (j) { j.focus(); fechar(); } else location.href = abre.href;   // navegador barrou a janela: abre a página
    });
    document.body.append(veu, painel);
    document.documentElement.classList.add("vd-gaveta-aberta");
    g = { veu, painel, corpo, titulo, sub, acoes, volta, abre, solta, pilha: [], foco: document.activeElement };
    history.pushState({ ...(history.state || {}), vdGaveta: 1 }, "", location.href);   // o "voltar" do celular fecha a gaveta
    x.focus();
  }
  function desmontar() {
    if (!g) return;
    const v = g; g = null; pedido++;
    document.documentElement.classList.remove("vd-gaveta-aberta");
    v.veu.classList.add("fecha"); v.painel.classList.add("fecha");
    setTimeout(() => { v.veu.remove(); v.painel.remove(); }, calmo ? 0 : 250);
    if (v.foco && v.foco.isConnected) v.foco.focus({ preventScroll: true });
  }
  function fechar() {
    // Com uma página dentro (o Simulador), o "voltar" do navegador anda na página de dentro: fecha direto e tira a marca.
    if (g && g.quadro) { history.replaceState({ ...(history.state || {}), vdGaveta: 0 }, "", location.href); desmontar(); return; }
    if (g && history.state && history.state.vdGaveta) history.back(); else desmontar();
  }
  window.addEventListener("popstate", () => desmontar());
  // carregou de novo com a marca antiga no histórico: tira, para o primeiro "voltar" não ficar sem efeito
  if (history.state && history.state.vdGaveta) history.replaceState({ ...history.state, vdGaveta: 0 }, "", location.href);

  async function carregar(item) {
    const meu = ++pedido;
    g.volta.hidden = g.pilha.length < 2;
    g.abre.href = item.url;
    g.titulo.textContent = item.titulo || "Abrindo…";
    g.sub.textContent = ""; g.acoes.textContent = "";
    g.painel.setAttribute("aria-label", item.titulo || "Detalhe");
    g.corpo.replaceChildren(...[92, 200, 140].map(h => { const s = el("div", "vd-skeleton"); s.style.cssText = `height:${h}px;margin-bottom:14px`; return s; }));
    g.corpo.scrollTop = 0;
    g.quadro = !!item.quadro; g.solta.hidden = !item.quadro;
    g.painel.classList.toggle("vd-gaveta-larga", g.quadro);
    if (item.quadro) {
      const q = el("iframe", "vd-gaveta-quadro");
      q.title = item.titulo || "Página"; q.src = item.url;
      q.addEventListener("load", () => {
        if (meu !== pedido || !g) return;
        try {
          g.abre.href = q.contentWindow.location.href;     // trocou a pessoa ou a visão lá dentro: "abrir página" leva junto
          q.contentDocument.addEventListener("keydown", e => { if (e.key === "Escape") fechar(); });
        } catch (er) { /* página de outro endereço: fica o link do começo */ }
        q.classList.add("pronto");
      });
      g.corpo.append(q);
      return;
    }
    try {
      const r = await fetch(item.url, { credentials: "same-origin" });
      if (!r.ok) throw new Error(r.status);
      const doc = new DOMParser().parseFromString(await r.text(), "text/html");
      if (meu !== pedido || !g) return;
      const miolo = item.so ? doc.querySelector(item.so) : doc.getElementById("vdPalco");
      if (!miolo) throw new Error("sem miolo");
      const topo = doc.querySelector(".vd-topo"), acoes = topo && topo.querySelector(".vd-topo-acoes");
      const partes = [miolo, acoes].filter(Boolean);
      partes.forEach(p => {
        p.querySelectorAll("script").forEach(s => s.remove());
        p.querySelectorAll("a[href]").forEach(a => { a.href = new URL(a.getAttribute("href"), r.url).href; });
        p.querySelectorAll("form").forEach(f => { f.action = new URL(f.getAttribute("action") || "", r.url).href; });
      });
      const h1 = topo && topo.querySelector("h1"), sub = topo && topo.querySelector(".vd-topo-sub");
      const cabeca = item.so && miolo.querySelector(".vdx-cab p");
      g.titulo.textContent = item.titulo || (h1 ? h1.textContent.trim() : "Detalhe");
      g.sub.textContent = (item.so ? (cabeca ? cabeca.textContent : "") : (sub ? sub.textContent : "")).replace(/\s+/g, " ").trim();
      if (!item.so && acoes) g.acoes.append(...acoes.childNodes);
      if (item.so) { const c = miolo.querySelector(".vdx-cab"); if (c) c.remove(); miolo.removeAttribute("id"); g.corpo.replaceChildren(miolo); }
      else g.corpo.replaceChildren(...miolo.children);
    } catch (e) {
      if (meu === pedido) location.href = item.url;
    }
  }
  function abrir(item) {
    if (!g) montar();
    g.pilha.push(item);
    carregar(item);
  }

  document.addEventListener("click", e => {
    if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target === "_blank" || a.dataset.pagina || a.hasAttribute("download") || !a.closest("#vdPalco, .vd-gaveta")) return;
    const url = new URL(a.href, location.href);
    if (url.origin !== location.origin) return;
    const naGaveta = !!a.closest(".vd-gaveta"), atual = naGaveta && g ? g.pilha[g.pilha.length - 1] : null;
    if (a.hasAttribute("data-gaveta")) { e.preventDefault(); abrir({ url: url.href, quadro: a.hasAttribute("data-gaveta-quadro"), so: a.dataset.gavetaSo || "", titulo: a.dataset.gavetaTitulo || "" }); return; }
    // página 2, 3… da lista que já está aberta na gaveta
    if (atual && atual.so && url.pathname === new URL(atual.url).pathname) { e.preventDefault(); atual.url = url.href; carregar(atual); return; }
    if (DETALHE.some(d => d.test(url.pathname)) && url.pathname !== location.pathname) { e.preventDefault(); abrir({ url: url.href, so: "", titulo: "" }); }
  });
  document.addEventListener("keydown", e => {
    if (!g) return;
    if (e.key === "Escape") { e.preventDefault(); fechar(); }
    if (e.key === "Tab") {
      const f = [...g.painel.querySelectorAll("button:not([hidden]):not(:disabled), a[href], input:not([type=hidden]), select, textarea, iframe")].filter(n => n.offsetParent);
      const i = f.indexOf(document.activeElement);
      if (f.length && (i < 0 || (e.shiftKey ? i === 0 : i === f.length - 1))) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); }
    }
  });

  // vai até o bloco e destaca (quem clicou enxerga aonde foi parar)
  document.addEventListener("click", e => {
    const a = e.target.closest && e.target.closest("a[data-ir-bloco]"), alvo = a && document.querySelector(a.getAttribute("href"));
    if (!alvo) return;
    e.preventDefault();
    alvo.scrollIntoView({ behavior: calmo ? "auto" : "smooth", block: "start" });
    alvo.focus({ preventScroll: true });
    alvo.classList.remove("vdx-alvo"); void alvo.offsetWidth; alvo.classList.add("vdx-alvo");
  });

  const ativo = document.querySelector(".vd-doca .mm-ativo"), trilho = document.querySelector(".vd-doca-trilho");
  if (ativo && trilho) trilho.scrollLeft = ativo.offsetLeft - (trilho.clientWidth - ativo.offsetWidth) / 2;

  // Tela aberta em segundo plano (app trocado no meio do carregamento) não anda a animação e o conteúdo ficaria no quadro
  // zero, invisível: depois de 2,5 s toda entrada que ainda não terminou é terminada à força.
  setTimeout(() => {
    if (!document.getAnimations) return;
    document.getAnimations().forEach(a => {
      const t = a.effect && a.effect.getComputedTiming && a.effect.getComputedTiming();
      if (t && isFinite(t.endTime) && a.playState !== "finished") { try { a.finish(); } catch (er) { a.cancel(); } }
    });
  }, 2500);
})();
