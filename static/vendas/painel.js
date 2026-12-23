/* Painel Diário e Parciais: atualização sozinha (D0 "ao vivo") e filtros que se aplicam ao trocar.
   17/12/2026: animações e efeitos — os blocos entram ao aparecer na tela, barras e donuts enchem, os números contam,
   a luz segue o mouse nos cartões, o pódio sobe com confete (clique no troféu para repetir) e, na atualização sozinha,
   o número que mudou pisca e conta do valor antigo para o novo. Quem pede menos movimento no sistema não vê nada disso.
   18/12/2026: modo foco — o botão no canto do visual abre em tela cheia (Esc ou clique fora fecha). */
(() => {
  "use strict";
  const app = document.getElementById("pnApp");
  if (!app) return;
  const intervalo = (Number(app.dataset.intervalo) || 60) * 1000;
  let ocupado = false;

  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const ALVOS = ".pn-bloco, .pn-secao, .pn-home-card";
  const NUMEROS = ".pn-kpi b, [data-contar], .pn-donut b, .pn-card-num b, .pn-bscl-nota > b, .pn-degrau em, .pn-mini-grade b, .pcx .u-resumo-vals strong, .pcx .card-vals strong";
  const NUM = /^([^\d-]*?)(-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|-?\d+(?:,\d+)?)([\s\S]*)$/;
  app.classList.add("pn-js");

  // "R$ 1.234,56" → {antes: "R$ ", n: 1234.56, casas: 2, depois: ""}; texto sem número → null
  function partes(txt) {
    const m = NUM.exec((txt || "").trim());
    if (!m) return null;
    const n = parseFloat(m[2].replace(/\./g, "").replace(",", "."));
    return isFinite(n) ? { antes: m[1], n, casas: (m[2].split(",")[1] || "").length, depois: m[3] } : null;
  }
  function contar(el, de) {
    if (calmo || el.dataset.contando) return;
    const final = el.textContent, p = partes(final);
    if (!p || (de === undefined && p.n === 0) || /^[a-zç]{3}\/\d\d/i.test(final)) return;   // "out/26 a dez/26" é período, não conta
    const inicio = de === undefined ? 0 : de, dur = 1100, t0 = performance.now();
    const fmt = v => p.antes + v.toLocaleString("pt-BR", { minimumFractionDigits: p.casas, maximumFractionDigits: p.casas }) + p.depois;
    el.dataset.contando = "1";
    const passo = agora => {
      const k = Math.max(0, Math.min(1, (agora - t0) / dur)), e = 1 - Math.pow(1 - k, 3);   // o 1º quadro pode vir antes de t0
      if (k < 1) { el.textContent = fmt(inicio + (p.n - inicio) * e); requestAnimationFrame(passo); }
      else { el.textContent = final; delete el.dataset.contando; }
    };
    requestAnimationFrame(passo);
  }
  function confete(podio) {
    if (calmo || !podio) return;
    const cores = ["#fbbf24", "#f472b6", "#a78bfa", "#34d399", "#60a5fa", "#ffffff", "#fb923c"];
    for (let i = 0; i < 48; i++) {
      const c = document.createElement("i"), ang = Math.random() * Math.PI * 2, dist = 110 + Math.random() * 260;
      c.className = "pn-confete";
      c.style.setProperty("--dx", `${Math.cos(ang) * dist}px`);
      c.style.setProperty("--dy", `${Math.sin(ang) * dist * .6 + 150}px`);
      c.style.setProperty("--rot", `${Math.random() * 720 - 360}deg`);
      c.style.background = cores[i % cores.length];
      c.style.animationDelay = `${(podio.dataset.festa ? 0 : .75) + Math.random() * .25}s`;
      podio.appendChild(c);
      setTimeout(() => c.remove(), 3400);
    }
    podio.dataset.festa = "1";
  }
  // cada bloco entra quando aparece na tela; ``quieto`` (atualização sozinha) só mostra, sem repetir a entrada
  function revelar(raiz, quieto) {
    if (!raiz) return;
    const itens = [...raiz.querySelectorAll(ALVOS)];
    if (quieto || calmo || !("IntersectionObserver" in window)) { itens.forEach(el => el.classList.add("pn-visto")); return; }
    let lote = 0, zera = null;
    const io = new IntersectionObserver(entradas => {
      entradas.forEach(e => {
        if (!e.isIntersecting) return;
        const el = e.target;
        io.unobserve(el);
        el.style.setProperty("--n", Math.min(lote++, 8));
        clearTimeout(zera);
        zera = setTimeout(() => { lote = 0; }, 150);
        el.querySelectorAll("tbody tr").forEach((tr, i) => { if (i < 15) tr.style.setProperty("--r", i); });
        el.classList.add("pn-visto");
        el.querySelectorAll(NUMEROS).forEach(n => contar(n));
        if (el.classList.contains("pn-podio")) confete(el);
      });
    }, { rootMargin: "0px 0px -6% 0px", threshold: .06 });
    itens.forEach(el => io.observe(el));
  }
  // modo foco (18/12/2026): como no Power BI, o visual grande abre em tela cheia e volta para o lugar ao fechar
  const COM_FOCO = ".pn-bloco.pn-tabela, .pn-bloco.pn-grafico, .pn-bloco.pn-barras, .pn-bloco.pn-donuts, .pn-bloco.pn-pilares, .pn-bloco.pn-semaforo";
  function focos(raiz) {
    if (!raiz) return;
    raiz.querySelectorAll(COM_FOCO).forEach(b => {
      if (b.querySelector(":scope > .pn-foco")) return;
      const bt = document.createElement("button");
      bt.type = "button";
      bt.className = "pn-foco";
      bt.title = "Ver em tela cheia (Esc fecha)";
      bt.setAttribute("aria-label", "Ver em tela cheia");
      bt.innerHTML = '<i class="fas fa-expand" aria-hidden="true"></i>';
      b.prepend(bt);
      b.classList.add("pn-tem-foco");
    });
  }
  let foco = null;   // {bloco, lugar, camada}
  function fecharFoco() {
    if (!foco) return;
    const { bloco, lugar, camada } = foco;
    if (lugar.isConnected) lugar.replaceWith(bloco); else bloco.remove();
    camada.remove();
    document.documentElement.classList.remove("pn-foco-aberto");
    const bt = bloco.querySelector(":scope > .pn-foco");
    if (bt) { bt.innerHTML = '<i class="fas fa-expand" aria-hidden="true"></i>'; bt.title = "Ver em tela cheia (Esc fecha)"; bt.focus(); }
    foco = null;
  }
  function abrirFoco(bloco) {
    fecharFoco();
    const lugar = document.createComment("pn-foco");
    const camada = document.createElement("div");
    camada.className = app.className.replace(/\bpn-js\b/, "") + " pn-foco-camada pn-js" + (app.classList.contains("pbi") ? " pbi-canvas" : "");
    camada.setAttribute("role", "dialog");
    camada.setAttribute("aria-modal", "true");
    bloco.replaceWith(lugar);
    camada.appendChild(bloco);
    document.body.appendChild(camada);
    document.documentElement.classList.add("pn-foco-aberto");
    camada.addEventListener("click", e => { if (e.target === camada) { fecharFoco(); return; } aoClicar(e); });
    const bt = bloco.querySelector(":scope > .pn-foco");
    if (bt) { bt.innerHTML = '<i class="fas fa-compress" aria-hidden="true"></i>'; bt.title = "Sair da tela cheia (Esc)"; bt.focus(); }
    foco = { bloco, lugar, camada };
  }
  document.addEventListener("keydown", e => { if (e.key === "Escape" && foco) fecharFoco(); });

  revelar(document.getElementById("pnConteudo"));
  focos(document.getElementById("pnConteudo"));

  // luz que segue o mouse nos cartões
  const LUZ = ".pn-kpi, .pn-card, .pn-home-card, .pn-sem-lin, .pn-mini, .pn-bscl-nota";
  if (!calmo) {
    app.addEventListener("pointermove", e => {
      const c = e.target.closest(LUZ);
      if (!c) return;
      const r = c.getBoundingClientRect();
      c.classList.add("pn-luz");
      c.style.setProperty("--mx", `${e.clientX - r.left}px`);
      c.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
    app.addEventListener("pointerout", e => {
      const c = e.target.closest(LUZ);
      if (c && !c.contains(e.relatedTarget)) c.classList.remove("pn-luz");
    });
  }

  async function atualizar() {
    // com um visual em tela cheia, uma janela aberta ou alguém digitando, espera a pessoa terminar
    const mexendo = document.activeElement && document.activeElement.closest("#pnConteudo form, #pnConteudo [data-busca]");
    if (ocupado || document.hidden || foco || mexendo || document.querySelector(".pcx-janela, .pcx-troca[open], [data-segura-atualizacao]")) return;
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
      const rolagem = [...atual.querySelectorAll(".pn-scroll, [data-rola]")].map(el => [el.scrollLeft, el.scrollTop]);
      // o que a pessoa abriu ("Ver detalhes", "Ver todas as linhas") continua aberto depois de atualizar
      const abertos = new Set([...atual.querySelectorAll("details[data-det][open]")].map(el => el.dataset.det));
      const tabelas = new Set([...atual.querySelectorAll(".pn-tabela.aberta[data-tab]")].map(el => el.dataset.tab));
      const lojas = new Map([...atual.querySelectorAll("[data-abre]")].map(el => [el.dataset.abre, el.getAttribute("aria-expanded") === "true"]));
      const detalhes = new Set([...atual.querySelectorAll('[data-abre-det][aria-expanded="true"]')].map(chaveDet));
      const antes = [...atual.querySelectorAll(NUMEROS)].map(el => el.textContent.trim());
      novo.classList.add("pn-quieto");
      atual.replaceWith(novo);
      revelar(novo, true);
      focos(novo);
      // o número que mudou desde o último minuto pisca e conta do valor antigo para o novo
      [...novo.querySelectorAll(NUMEROS)].forEach((el, i) => {
        const a = antes[i];
        if (a === undefined || a === el.textContent.trim()) return;
        el.classList.remove("pn-mudou");
        void el.offsetWidth;
        el.classList.add("pn-mudou");
        const pa = partes(a);
        if (pa) contar(el, pa.n);
      });
      novo.querySelectorAll("[data-abre]").forEach(el => { if (lojas.has(el.dataset.abre)) abrirLoja(el, lojas.get(el.dataset.abre)); });
      novo.querySelectorAll("[data-abre-todas]").forEach(contarAbertas);
      novo.querySelectorAll("[data-abre-det]").forEach(el => { if (detalhes.has(chaveDet(el))) abrirDetalhe(el, true); });
      [...novo.querySelectorAll(".pn-scroll, [data-rola]")].forEach((el, i) => { [el.scrollLeft, el.scrollTop] = rolagem[i] || [0, 0]; });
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

  // BSC: clicar na linha abre a meta, o realizado e a meta com GAP de cada pilar
  function chaveDet(botao) {
    const t = botao.closest(".pn-tabela");
    return `${t ? t.dataset.tab : ""}|${botao.dataset.abreDet}`;
  }
  function abrirDetalhe(botao, aberta) {
    const det = botao.closest("tr").nextElementSibling;
    if (!det || !det.classList.contains("pn-det-lin")) return;
    botao.setAttribute("aria-expanded", aberta);
    det.hidden = !aberta;
  }

  // Conferência D-1: clicar na linha abre a contestação (um chamado para a Ilha de Qualidade)
  const caixa = document.getElementById("pnContestar");
  function contestar(tr) {
    if (!caixa) return;
    if (tr.dataset.chamado) { window.open(`/tickets/${tr.dataset.chamado}/`, "_blank", "noopener"); return; }
    const f = caixa.querySelector("form"), cel = [...tr.cells].map(c => c.textContent.trim());
    f.reset();
    f.venda.value = tr.dataset.contestar;
    f.item.value = tr.dataset.item;
    caixa.querySelector("[data-resumo]").textContent = `Venda ${cel[0]} · ${cel[2]} · ${cel[3]} · ${cel[4]} · ${cel[5]} · ${cel[7]}`;
    caixa.querySelector(".pn-dialogo-msg").textContent = "";
    f.querySelector("[type=submit]").disabled = false;
    caixa.showModal();
    f.motivo.focus();
  }
  if (caixa) {
    caixa.addEventListener("click", e => { if (e.target === caixa || e.target.closest("[data-fechar]")) caixa.close(); });
    caixa.querySelector("form").addEventListener("submit", async e => {
      e.preventDefault();
      const f = e.target, msg = caixa.querySelector(".pn-dialogo-msg"), bt = f.querySelector("[type=submit]");
      bt.disabled = true;
      msg.className = "pn-dialogo-msg";
      msg.textContent = "Abrindo o chamado…";
      let j = {};
      try {
        const r = await fetch(f.action, { method: "POST", body: new FormData(f), credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" } });
        j = await r.json();
      } catch (erro) { j = {}; }
      if (!j.ok) {
        msg.classList.add("ruim");
        msg.textContent = j.erro || "Não deu para confirmar se o chamado abriu. Atualize a página antes de tentar de novo.";
        bt.disabled = false;
        return;
      }
      const a = document.createElement("a");
      a.href = j.url; a.target = "_blank"; a.rel = "noopener"; a.textContent = `chamado #${j.chamado}`;
      msg.classList.add("ok");
      msg.replaceChildren(j.ja ? "Esta venda já tinha o " : "Pronto: ", a, j.ja ? " aberto." : " aberto para a Ilha de Qualidade.");
      document.querySelectorAll(`#pnConteudo tr[data-contestar="${f.venda.value}"]`).forEach(tr => {
        tr.dataset.chamado = j.chamado;
        const l = a.cloneNode(true);
        l.textContent = `#${j.chamado} · Aberto`;
        tr.cells[tr.cells.length - 1].replaceChildren(l);
      });
    });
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
  function aoClicar(e) {
    const bfoco = e.target.closest(".pn-foco");
    if (bfoco) { const b = bfoco.closest(".pn-bloco"); if (foco && foco.bloco === b) fecharFoco(); else abrirFoco(b); return; }
    const trofeu = e.target.closest("img.pn-trofeu");
    if (trofeu) { confete(trofeu.closest(".pn-podio")); return; }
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
    const linha = e.target.closest("tr.pn-clica");
    if (linha && !e.target.closest("a") && !String(window.getSelection())) {
      const det = linha.querySelector("[data-abre-det]");
      if (det) abrirDetalhe(det, det.getAttribute("aria-expanded") !== "true"); else contestar(linha);
      return;
    }
    const btn = e.target.closest("[data-ver-todas]");
    if (!btn) return;
    const tab = btn.closest(".pn-tabela");
    if (tab) tab.classList.toggle("aberta");
  }
  app.addEventListener("click", aoClicar);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) atualizar(); });

  // trocar um filtro de lista já aplica (data e campos de texto esperam o "Aplicar")
  const form = document.getElementById("pnFiltros");
  if (form && !app.classList.contains("pcx")) {   // nas Parciais o formulário fica no miolo e o parciais.js cuida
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
