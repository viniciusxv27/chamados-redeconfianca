/* Resultados (23/12/2026): "Ver detalhes" abre a janela do pilar. Ela cresce a partir do cartão, troca de pilar sem fechar
   (setas do teclado, botões ou deslizando no celular) e tem abas: visão geral com o "e se", dia a dia, quem vendeu e o que
   vendeu. Sem rede, o detalhe abre no próprio cartão, como antes. */
(() => {
  "use strict";
  const app = document.getElementById("pnApp"), cx = document.getElementById("pnJanela");
  if (!app || !cx || !cx.showModal) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const guardados = new Map();   // pilar → html; vale enquanto a janela está aberta
  let pedido = 0, origem = null, aba = "geral", fechando = false;

  const q = s => cx.querySelector(s), qs = s => [...cx.querySelectorAll(s)];
  const NUM = /^(\D*?)(\d[\d.]*(?:,\d+)?)(.*)$/;
  function contar(el) {
    // o valor certo fica guardado: voltar à aba no meio da contagem não pode partir do número pela metade
    const fim = el.dataset.num || (el.dataset.num = el.textContent.trim()), m = NUM.exec(fim), vez = el.vez = (el.vez || 0) + 1;
    if (calmo || !m) return;
    const alvo = parseFloat(m[2].replace(/\./g, "").replace(",", ".")), casas = (m[2].split(",")[1] || "").length, t0 = performance.now();
    if (!alvo) return;
    const passo = agora => {
      if (el.vez !== vez) return;
      const k = Math.max(0, Math.min(1, (agora - t0) / 900)), e = 1 - Math.pow(1 - k, 3);
      if (k >= 1 || !el.isConnected) { el.textContent = fim; return; }
      el.textContent = m[1] + (alvo * e).toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas }) + m[3];
      requestAnimationFrame(passo);
    };
    requestAnimationFrame(passo);
  }

  // ── abas ──────────────────────────────────────────────────────────
  function mostrar(nome, foco) {
    const bt = q(`[data-aba="${nome}"]`) || q('[data-aba="geral"]');
    if (!bt) return;
    aba = bt.dataset.aba;
    qs("[data-aba]").forEach(b => { const on = b === bt; b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
    qs("[data-painel]").forEach(p => {
      p.hidden = p.dataset.painel !== aba;
      p.classList.remove("entrou");
      if (!p.hidden) { void p.offsetWidth; p.classList.add("entrou"); }
    });
    q(".pj-corpo").scrollTop = 0;
    if (aba === "geral") { qs(".pj-topo [data-num]").forEach(contar); }
    if (foco) bt.focus();
  }

  // ── "e se vender por dia…" ────────────────────────────────────────
  function ese() {
    const c = q(".pj-ese");
    if (!c) return;
    const d = c.dataset, x = Number(c.querySelector("input").value), qtd = d.qtd === "1", real = Number(d.real), meta = Number(d.meta);
    const f = (v, casas) => (qtd ? "" : "R$ ") + v.toLocaleString("pt-BR", { minimumFractionDigits: qtd ? 0 : casas, maximumFractionDigits: qtd ? 1 : casas });
    const fecha = real + x * Number(d.rest), p = fecha / meta, cor = p >= .9999 ? "ok" : p >= .7 ? "atencao" : "ruim", dif = fecha - meta;
    c.querySelector('[data-ese="dia"]').textContent = f(x, 2);
    const forte = document.createElement("b"), pc = document.createElement("b");
    forte.textContent = f(fecha, 2);
    pc.textContent = `${Math.round(p * 100)}% da meta`;
    pc.className = cor;
    c.querySelector('[data-ese="frase"]').replaceChildren("Fecha o mês em ", forte, ", ", pc,
      Math.abs(dif) < meta * .0001 ? ": bate a meta em cima." : dif > 0 ? `: passa ${f(dif, 2)}.` : `: ainda faltam ${f(-dif, 2)}.`);
    const r = c.querySelector("input");
    r.style.setProperty("--p", `${x / Number(r.max) * 100}%`);
    c.dataset.cor = cor;
  }
  function usar(qual) {
    const c = q(".pj-ese"), r = c.querySelector("input"), de = Number(r.value), ate = Number(c.dataset[qual]), t0 = performance.now();
    r.step = "any";   // o valor exato, não o do passo
    if (calmo) { r.value = ate; ese(); return; }
    const passo = agora => {
      const k = Math.max(0, Math.min(1, (agora - t0) / 450));
      if (!r.isConnected) return;
      r.value = de + (ate - de) * (1 - Math.pow(1 - k, 3));
      ese();
      if (k < 1) requestAnimationFrame(passo);
    };
    requestAnimationFrame(passo);
  }

  // ── dia a dia ─────────────────────────────────────────────────────
  function lerDia(bt) {
    if (!bt) return;
    qs(".pj-dia.on").forEach(b => b.classList.remove("on"));
    bt.classList.add("on");
    const [dia, v, m, p, ac, mac, pac] = bt.dataset.dia.split("|"), acum = q(".pj-dias").classList.contains("ac"), b = document.createElement("b");
    b.textContent = acum ? ac : v;
    const meta = acum ? mac : m;
    q(".pj-leitura").replaceChildren(acum ? `Até ${dia}: ` : `${dia}: `, b, meta ? ` · ${acum ? pac : p} da meta de ${meta}` : "");
  }

  // ── quem vendeu ───────────────────────────────────────────────────
  const limpo = t => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  function ordenar(qual) {
    const ol = q(".pj-quem"), li = [...ol.children], n = (e, k) => Number(e.dataset[k]);
    const antes = new Map(li.map(e => [e, e.getBoundingClientRect().top]));
    li.sort((a, b) => qual === "real" ? n(b, "real") - n(a, "real") : qual === "longe" ? (n(a, "at") < 0) - (n(b, "at") < 0) || n(a, "at") - n(b, "at") : n(b, "at") - n(a, "at"));
    li.forEach((e, i) => { e.querySelector(".pj-pos").textContent = i + 1; ol.append(e); });
    if (calmo) return;
    li.slice(0, 40).forEach(e => {
      const dy = antes.get(e) - e.getBoundingClientRect().top;
      if (dy && e.animate) e.animate([{ transform: `translateY(${Math.max(-600, Math.min(600, dy))}px)` }, { transform: "none" }], { duration: 420, easing: "cubic-bezier(.22,1,.36,1)" });
    });
  }

  // ── abrir, trocar e fechar ────────────────────────────────────────
  function pintar(html, lado) {
    const c = q(".pj-miolo");
    c.innerHTML = html;
    if (lado && !calmo && c.animate) c.animate([{ opacity: 0, transform: `translateX(${lado * 46}px)` }, { opacity: 1, transform: "none" }], { duration: 300, easing: "cubic-bezier(.22,1,.36,1)" });
    mostrar(aba);
    ese();
    lerDia(qs(".pj-dia").pop());
    const at = q(".pj-pilares .ativo");
    if (at) at.parentElement.scrollLeft = at.offsetLeft - at.parentElement.clientWidth / 2 + at.offsetWidth / 2;
  }
  async function carregar(p, lado) {
    const meu = ++pedido;
    if (!guardados.has(p)) {
      cx.classList.add("carregando");
      try {
        const u = new URLSearchParams(location.search);
        ["formato", "janela"].forEach(k => u.delete(k));
        u.set("janela", p);
        const r = await fetch(`${location.pathname}?${u}`, { credentials: "same-origin", headers: { "X-Painel-Parcial": "1" } });
        const html = r.ok ? await r.text() : "";
        if (!html.includes('class="pj"')) throw new Error(r.status);
        guardados.set(p, html);
      } catch (e) {
        if (meu === pedido) falhou(p);
        return;
      } finally {
        if (meu === pedido) cx.classList.remove("carregando");
      }
    }
    if (meu !== pedido || !cx.open || fechando) return;
    const tinha = q(".pj"), foco = document.activeElement && cx.contains(document.activeElement) ? document.activeElement.dataset : {};
    pintar(guardados.get(p), tinha ? lado : 0);
    origem = document.querySelector(`#pnConteudo [data-det="pilar-${p}"]`) || origem;
    const volta = foco.lado ? q(`.pj-cab [data-lado="${foco.lado}"]`) : foco.ir ? q(".pj-pilares .ativo") : null;
    (volta || q("[data-fechar]")).focus({ preventScroll: true });
  }
  function falhou(p) {
    if (!q(".pj") && origem) {   // nem abriu: mostra no cartão, como era antes
      const d = origem;
      fechar(true);
      d.open = true;
      return;
    }
    const v = document.createElement("p");
    v.className = "pj-vazio";
    v.setAttribute("role", "alert");
    v.textContent = "Não deu para abrir este pilar agora. Tente de novo.";
    qs(".pj-corpo > [role=alert]").forEach(e => e.remove());
    q(".pj-corpo").prepend(v);
  }
  function doCartao(volta) {
    const card = origem && origem.closest(".pn-card");
    if (calmo || !card || !cx.animate) return null;
    const a = card.getBoundingClientRect(), b = cx.getBoundingClientRect();
    if (!b.width || a.bottom < 0 || a.top > innerHeight) return null;
    const de = { transform: `translate(${a.left + a.width / 2 - b.left - b.width / 2}px, ${a.top + a.height / 2 - b.top - b.height / 2}px) scale(${a.width / b.width}, ${a.height / b.height})`, opacity: .15 };
    const quadros = [de, { transform: "none", opacity: 1 }];
    return cx.animate(volta ? quadros.reverse() : quadros, { duration: volta ? 240 : 460, easing: volta ? "cubic-bezier(.5,0,.75,0)" : "cubic-bezier(.2,1.05,.3,1)" });
  }
  function abrir(det) {
    origem = det;
    aba = "geral";
    fechando = false;
    guardados.clear();
    cx.innerHTML = '<div class="pj-miolo"><div class="pj-espera"><button type="button" class="pj-bt pj-x" data-fechar aria-label="Fechar"><i class="fas fa-xmark"></i></button><i></i><i></i><i></i></div></div>';
    cx.dataset.seguraAtualizacao = "1";   // a página atrás espera a janela fechar para se atualizar
    cx.showModal();
    document.documentElement.classList.add("pj-aberta");
    doCartao(false);
    carregar(det.dataset.det.slice(6), 0);
  }
  function fechar(ja) {
    if (fechando) return;
    fechando = true;
    pedido++;
    const fim = () => {
      cx.close();
      cx.innerHTML = "";
      cx.classList.remove("saindo", "carregando");
      delete cx.dataset.seguraAtualizacao;
      document.documentElement.classList.remove("pj-aberta");
      const s = origem && origem.isConnected && origem.querySelector("summary");
      if (s) s.focus({ preventScroll: true });
      fechando = false;
    };
    const an = ja ? null : doCartao(true);
    cx.classList.add("saindo");
    if (an) { an.onfinish = fim; an.oncancel = fim; } else fim();
  }

  document.addEventListener("click", e => {
    const s = e.target.closest('details[data-det^="pilar-"] > summary');
    if (!s || e.ctrlKey || e.metaKey) return;
    const d = s.parentElement;
    if (d.open) return;   // aberto no cartão (ficou sem rede): fecha ali mesmo
    e.preventDefault();
    abrir(d);
  });
  cx.addEventListener("cancel", e => { e.preventDefault(); fechar(); });
  cx.addEventListener("click", e => {
    if (e.target === cx || e.target.closest("[data-fechar]")) { fechar(); return; }
    const ir = e.target.closest("[data-ir]");
    if (ir) {
      const ps = qs(".pj-pilares [data-ir]").map(b => b.dataset.ir), lado = Number(ir.dataset.lado) || (ps.indexOf(ir.dataset.ir) > ps.indexOf(q(".pj").dataset.pilar) ? 1 : -1);
      if (ir.dataset.ir !== q(".pj").dataset.pilar) carregar(ir.dataset.ir, lado);
      return;
    }
    const a = e.target.closest("[data-aba]");
    if (a) { mostrar(a.dataset.aba); return; }
    const usa = e.target.closest("[data-ese-usa]");
    if (usa) { usar(usa.dataset.eseUsa); return; }
    const dia = e.target.closest(".pj-dia");
    if (dia) { lerDia(dia); return; }
    const modo = e.target.closest("[data-modo-dias], [data-ordem]");
    if (modo) {
      [...modo.parentElement.children].forEach(b => b.setAttribute("aria-pressed", b === modo));
      if (modo.dataset.ordem) ordenar(modo.dataset.ordem);
      else { q(".pj-dias").classList.toggle("ac", modo.dataset.modoDias === "ac"); lerDia(q(".pj-dia.on")); }
    }
  });
  cx.addEventListener("pointerover", e => { if (e.pointerType === "mouse") lerDia(e.target.closest(".pj-dia")); });
  cx.addEventListener("focusin", e => lerDia(e.target.closest(".pj-dia")));
  cx.addEventListener("input", e => {
    if (e.target.type === "range") { ese(); return; }
    if (!e.target.matches("[data-busca-quem]")) return;
    const t = limpo(e.target.value.trim());
    let n = 0;
    qs(".pj-quem > li").forEach(li => { li.hidden = !!t && !limpo(li.dataset.nome).includes(t); n += !li.hidden; });
    q("[data-quem-vazio]").hidden = n > 0;
  });
  cx.addEventListener("keydown", e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight" || e.target.matches("input") || !q(".pj")) return;
    const lado = e.key === "ArrowRight" ? 1 : -1;
    e.preventDefault();
    for (const s of ["[data-aba]", ".pj-dia"]) {
      if (!e.target.matches(s)) continue;
      const l = qs(s), i = l.indexOf(e.target) + lado;
      if (s === ".pj-dia") { if (l[i]) l[i].focus(); } else mostrar(l[(i + l.length) % l.length].dataset.aba, true);
      return;
    }
    carregar(q(".pj").dataset[lado > 0 ? "depois" : "antes"], lado);
  });
  // no celular, deslizar o cabeçalho para o lado troca de pilar (no corpo há listas e a barra do "e se")
  let toque = null;
  cx.addEventListener("touchstart", e => { toque = e.target.closest(".pj-cab") ? e.touches[0].clientX : null; }, { passive: true });
  cx.addEventListener("touchend", e => {
    if (toque === null || !q(".pj")) return;
    const dx = e.changedTouches[0].clientX - toque;
    toque = null;
    if (Math.abs(dx) > 60) carregar(q(".pj").dataset[dx < 0 ? "depois" : "antes"], dx < 0 ? 1 : -1);
  }, { passive: true });
})();
