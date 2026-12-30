/* Evidências (30/12/2026): o que se mexe em /evidencias/.
   - números que contam e blocos que entram ao rolar;
   - Minhas evidências: filtro e "mostrar mais" dos prints;
   - a evidência: arrastar, colar e enviar com barra de progresso, ampliar o print, motivos prontos e a conversa ao vivo;
   - Quadro: semana, loja, sistema e busca trocam sem recarregar; a evidência abre na gaveta e, ao aprovar, já vem a próxima;
   - Configuração: dias, quantidade, busca de pessoa e a janela do sorteio.
   Sem este arquivo as telas continuam funcionando: os links abrem e os formulários enviam do jeito comum. */
(() => {
  "use strict";
  const pagina = document.querySelector("#rc-conteudo .ev, .ev[data-ev-tela]");
  if (!pagina) return;
  const calmo = !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };
  const guarda = { ler: (k, d = window.localStorage) => { try { return d.getItem(k); } catch (e) { return null; } }, por: (k, v, d = window.localStorage) => { try { d.setItem(k, v); } catch (e) { /* sem armazenamento */ } } };
  const semMiolo = u => { const x = new URL(u, location.href); x.searchParams.delete("miolo"); return x.href; };
  const comMiolo = u => { const x = new URL(u, location.href); x.searchParams.set("miolo", "1"); return x.href; };
  const EVIDENCIA = /^\/evidencias\/\d+\/$/;

  /* ── avisos, confete e números ── */
  let caixa = null;
  function avisar(texto, ruim) {
    if (!texto) return;
    if (!caixa) { caixa = el("div", "ev-avisos"); caixa.setAttribute("role", "status"); document.body.append(caixa); }
    const p = el("p", ruim ? "ruim" : "", `<i class="fas ${ruim ? "fa-triangle-exclamation" : "fa-circle-check"}" aria-hidden="true"></i><span></span>`);
    p.lastElementChild.textContent = texto;
    caixa.append(p);
    setTimeout(() => { p.classList.add("sai"); setTimeout(() => p.remove(), calmo ? 0 : 260); }, ruim ? 7000 : 4600);
  }
  function festa() {
    if (calmo) return;
    const c = el("div", "ev-confete"), cores = ["#2dd4bf", "#ff8a5c", "#fcd34d", "#0f766e", "#7dd3fc"];
    c.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 70; i++) {
      const p = el("i");
      p.style.cssText = `left:${Math.random() * 100}%;background:${cores[i % cores.length]};--t:${2.2 + Math.random() * 1.6}s;--d:${Math.random() * .5}s;--x:${(Math.random() - .5) * 220}px;--g:${(Math.random() - .5) * 1400}deg`;
      c.append(p);
    }
    document.body.append(c);
    setTimeout(() => c.remove(), 4600);
  }
  function contar(raiz) {
    if (calmo || document.visibilityState !== "visible") return;
    raiz.querySelectorAll("[data-ev-conta]").forEach(n => {
      const fim = parseInt(n.dataset.evConta, 10);
      if (!(fim > 1)) return;
      const dura = Math.min(1300, 450 + fim * 9);
      let ini = null;
      const passo = t => {
        if (ini === null) ini = t;
        const p = Math.min(1, (t - ini) / dura);
        n.textContent = Math.round(fim * (1 - Math.pow(1 - p, 3)));
        if (p < 1) requestAnimationFrame(passo);
      };
      requestAnimationFrame(passo);
      setTimeout(() => { n.textContent = fim; }, dura + 400);      // a aba foi para o fundo no meio da conta: fica o número certo
    });
  }
  function revelar(raiz) {
    if (calmo || !("IntersectionObserver" in window)) return;
    const olho = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { olho.unobserve(e.target); e.target.classList.add("ev-chega"); } }));
    raiz.querySelectorAll("[data-ev-revela]").forEach(b => { if (b.getBoundingClientRect().top > innerHeight) olho.observe(b); else b.classList.add("ev-chega"); });
  }

  /* ── foco preso no que está por cima (gaveta, janela e luz) e o Esc ── */
  const camadas = [];      // {no, fechar}
  document.addEventListener("keydown", e => {
    const c = camadas[camadas.length - 1];
    if (!c) return;
    if (e.key === "Escape") { e.preventDefault(); c.fechar(); return; }
    if (c.tecla && c.tecla(e)) return;
    if (e.key !== "Tab") return;
    const f = [...c.no.querySelectorAll("button:not([hidden]):not(:disabled), a[href], input:not([type=hidden]), select, textarea, [tabindex='0']")].filter(n => n.offsetParent);
    const i = f.indexOf(document.activeElement);
    if (f.length && (i < 0 || (e.shiftKey ? i === 0 : i === f.length - 1))) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); }
  });
  const sobe = c => { c.foco = document.activeElement; camadas.push(c); document.documentElement.classList.add("ev-presa"); };
  const desce = c => {
    const i = camadas.indexOf(c);
    if (i >= 0) camadas.splice(i, 1);
    if (!camadas.length) document.documentElement.classList.remove("ev-presa");
    if (c.foco && c.foco.isConnected) c.foco.focus({ preventScroll: true });
  };

  /* ── janela de confirmação ── */
  function janela({ titulo, texto, sim, ruim, extra }) {
    return new Promise(responde => {
      const veu = el("div", "ev-janela"), cx = el("div"), h = el("h2"), p = el("p"), bts = el("div", "bts"), nao = el("button", "ev-bt ev-claro"), vai = el("button", `ev-bt ${ruim ? "ev-ruim" : "ev-pri"}`);
      veu.setAttribute("role", "dialog"); veu.setAttribute("aria-modal", "true"); veu.setAttribute("aria-label", titulo);
      nao.type = vai.type = "button"; h.textContent = titulo; p.textContent = texto; nao.textContent = "Cancelar"; vai.textContent = sim;
      bts.append(nao, vai);
      if (extra) cx.append(extra);
      cx.append(h, p, bts); veu.append(cx);
      const camada = { no: veu, fechar: () => fim(false) };
      const fim = r => { if (r !== "fica") { desce(camada); veu.remove(); } responde(r); };
      nao.addEventListener("click", () => fim(false));
      vai.addEventListener("click", () => { if (!extra) { fim(true); return; } nao.disabled = vai.disabled = true; vai.innerHTML = '<i class="fas fa-spinner fa-spin" aria-hidden="true"></i>Sorteando'; extra.classList.add("gira"); fim("fica"); });
      veu.addEventListener("click", e => { if (e.target === veu && !vai.disabled) fim(false); });
      sobe(camada); document.body.append(veu); vai.focus();
    });
  }
  window.evTirar = f => { janela({ titulo: `Tirar ${f.dataset.nome}?`, texto: "Deixa de aprovar e reprovar evidências. O que já avaliou continua valendo.", sim: "Tirar", ruim: true }).then(r => r && f.submit()); return false; };
  window.evSortear = f => {
    const nomes = [...document.querySelectorAll("#fConfig [name=sistemas]:checked")], r = el("div", "ev-roleta");
    r.setAttribute("aria-hidden", "true");
    if (nomes.length && !calmo) {
      const u = el("ul"); u.style.setProperty("--n", nomes.length);
      [...nomes, ...nomes].forEach(n => { const li = el("li", "", `<i class="fas ${n.dataset.ic}"></i><span></span>`); li.lastElementChild.textContent = n.value; u.append(li); });
      r.append(u);
    } else r.append(el("div", "", "Sorteio da semana"));
    janela({ titulo: "Sortear agora?", texto: "Quem ainda não tem evidência nesta semana recebe um sistema e é avisado no portal e no app.", sim: "Sortear", extra: r }).then(x => x && f.submit());
    return false;
  };

  /* ── o print ampliado ── */
  function luz(itens, qual, titulo) {
    const veu = el("div", "ev-luz"), cab = el("header"), tit = el("div"), nome = el("b"), sub = el("span"), palco = el("div", "ev-luz-palco"), img = el("img");
    const fora = el("a", "", '<i class="fas fa-up-right-from-square" aria-hidden="true"></i>'), x = el("button", "", '<i class="fas fa-xmark" aria-hidden="true"></i>');
    veu.setAttribute("role", "dialog"); veu.setAttribute("aria-modal", "true"); veu.setAttribute("aria-label", `Print do ${titulo}`);
    fora.target = "_blank"; fora.rel = "noopener"; fora.setAttribute("aria-label", "Abrir em outra aba"); x.type = "button"; x.setAttribute("aria-label", "Fechar");
    nome.textContent = titulo; tit.append(nome, sub); cab.append(tit, fora, x); palco.append(img); veu.append(cab, palco);
    let z = 1, px = 0, py = 0, i = qual, moveu = false, dist = 0;
    const dedos = new Map();
    const poe = () => {
      const lx = Math.max(0, (img.offsetWidth * z - palco.clientWidth) / 2 + 40), ly = Math.max(0, (img.offsetHeight * z - palco.clientHeight) / 2 + 40);
      if (z === 1) px = py = 0; else { px = Math.max(-lx, Math.min(lx, px)); py = Math.max(-ly, Math.min(ly, py)); }
      img.style.transform = `translate(${px}px,${py}px) scale(${z})`; palco.classList.toggle("perto", z > 1);
    };
    const amplia = (novo, cx, cy) => {      // o ponto debaixo do dedo ou do mouse fica no lugar
      novo = Math.max(1, Math.min(6, novo));
      const r = palco.getBoundingClientRect(), dx = cx - r.left - r.width / 2, dy = cy - r.top - r.height / 2;
      px = dx - (dx - px) * novo / z; py = dy - (dy - py) * novo / z; z = novo; poe();
    };
    const mostra = n => {
      i = (n + itens.length) % itens.length; z = 1; poe();
      const it = itens[i];
      img.style.animation = "none"; void img.offsetWidth; img.style.animation = "";
      img.src = it.src; img.alt = `Print do ${titulo} de ${it.quando}`; fora.href = it.src;
      sub.textContent = [it.quando, itens.length > 1 ? `${i + 1} de ${itens.length}` : "", it.texto].filter(Boolean).join(" · ");
    };
    if (itens.length > 1) {
      const nav = el("nav"), a = el("button", "", '<i class="fas fa-chevron-left" aria-hidden="true"></i>'), b = el("button", "", '<i class="fas fa-chevron-right" aria-hidden="true"></i>');
      a.type = b.type = "button"; a.setAttribute("aria-label", "Print mais novo"); b.setAttribute("aria-label", "Print mais antigo");
      a.addEventListener("click", () => mostra(i - 1)); b.addEventListener("click", () => mostra(i + 1)); nav.append(a, b); veu.append(nav);
    }
    const camada = { no: veu, fechar: () => { desce(camada); veu.remove(); }, tecla: e => {
      if (itens.length > 1 && (e.key === "ArrowLeft" || e.key === "ArrowRight")) { mostra(i + (e.key === "ArrowRight" ? 1 : -1)); return true; }
      return false;
    } };
    x.addEventListener("click", camada.fechar);
    palco.addEventListener("wheel", e => { e.preventDefault(); amplia(z * (e.deltaY < 0 ? 1.2 : 1 / 1.2), e.clientX, e.clientY); }, { passive: false });
    palco.addEventListener("pointerdown", e => { palco.setPointerCapture(e.pointerId); dedos.set(e.pointerId, [e.clientX, e.clientY]); if (dedos.size === 1) moveu = false; dist = 0; palco.classList.add("puxa"); });
    palco.addEventListener("pointermove", e => {
      const de = dedos.get(e.pointerId);
      if (!de) return;
      const dx = e.clientX - de[0], dy = e.clientY - de[1];
      dedos.set(e.pointerId, [e.clientX, e.clientY]);
      if (Math.abs(dx) + Math.abs(dy) > 2) moveu = true;
      if (dedos.size === 2) {
        const [p, q] = [...dedos.values()], d = Math.hypot(p[0] - q[0], p[1] - q[1]);
        if (dist) amplia(z * d / dist, (p[0] + q[0]) / 2, (p[1] + q[1]) / 2);
        dist = d;
      } else if (z > 1) { px += dx; py += dy; poe(); }
    });
    ["pointerup", "pointercancel"].forEach(t => palco.addEventListener(t, e => {
      if (!dedos.delete(e.pointerId)) return;
      dist = 0;
      if (dedos.size) return;
      palco.classList.remove("puxa");
      if (t === "pointerup" && !moveu) amplia(z > 1 ? 1 : 2.5, e.clientX, e.clientY);
    }));
    sobe(camada); document.body.append(veu); mostra(qual); x.focus();
  }

  /* ── a evidência: na página inteira e dentro da gaveta ── */
  function evidencia(raiz, gaveta) {
    const $ = s => raiz.querySelector(s), quadroEv = $("#evEvidencia");
    if (!quadroEv) return;
    const sair = d => { if (gaveta) { avisar(d.aviso); gaveta.ir(d.ir); } else { guarda.por("ev-aviso", d.aviso, window.sessionStorage); location.reload(); } };

    const pk = quadroEv.dataset.evFesta;
    if (pk && !guarda.ler(`ev-festa-${pk}`)) { guarda.por(`ev-festa-${pk}`, "1"); setTimeout(festa, 350); }

    // reprovar e dispensar abrem embaixo dos botões, um de cada vez
    const abre = [...raiz.querySelectorAll("[data-abre]")];
    abre.forEach(b => b.addEventListener("click", () => {
      const alvo = $(`#${b.dataset.abre}`), vai = alvo.hidden;
      abre.forEach(x => { $(`#${x.dataset.abre}`).hidden = true; x.setAttribute("aria-expanded", "false"); });
      if (!vai) return;
      alvo.hidden = false; b.setAttribute("aria-expanded", "true");
      alvo.querySelector("textarea, input:not([type=hidden])").focus({ preventScroll: true });
      alvo.scrollIntoView({ block: "nearest", behavior: calmo ? "auto" : "smooth" });
    }));
    raiz.querySelectorAll(".ev-motivos button").forEach(b => b.addEventListener("click", () => {
      const m = $("#motivo"), atual = m.value.trim().replace(/[.;]$/, "");
      if (atual.toLowerCase().includes(b.textContent.toLowerCase())) { m.focus(); return; }
      m.value = (atual ? `${atual}; ${b.textContent.toLowerCase()}` : b.textContent).slice(0, 500); m.focus();
    }));

    // o print e os anteriores
    const print = $("#evPrint"), tiras = [...raiz.querySelectorAll(".ev-tira")];
    if (print) {
      const img = print.querySelector("img"), itens = tiras.map(t => ({ src: t.dataset.src, quando: t.dataset.quando, texto: t.dataset.texto }));
      let qual = 0;
      const lendo = () => { print.classList.toggle("lendo", !img.complete); print.classList.toggle("ev-esq", !img.complete); };
      const pronta = () => print.classList.remove("lendo", "ev-esq");
      img.addEventListener("load", pronta); img.addEventListener("error", pronta); lendo();
      print.addEventListener("click", e => { if (e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); luz(itens, qual, raiz.querySelector(".ev-topo h1").textContent.trim()); });
      tiras.forEach((t, n) => t.addEventListener("click", () => {
        qual = n; tiras.forEach(x => x.setAttribute("aria-pressed", x === t));
        img.src = print.href = itens[n].src; lendo();
        $("#printQuando").textContent = itens[n].quando; $("#printTexto").textContent = itens[n].texto; $("#printTexto").hidden = !itens[n].texto;
      }));
    }

    // escolher, arrastar, colar e enviar
    const arq = $("#arquivo");
    if (arq) {
      const solta = $("#solta"), erro = $("#erroArq"), previa = $("#previa"), nome = $("#arqNome"), envia = $("#btEnviar"), anda = $("#andamento"), form = $("#fEnviar");
      let url = "", dentro = 0;
      const falha = m => { erro.textContent = m; erro.hidden = !m; };
      const mostra = () => {
        const f = arq.files[0];
        const ruim = f && (!/^image\/(png|jpeg|webp)$/.test(f.type) ? "Envie uma imagem PNG, JPG ou WEBP." : f.size > 15728640 ? "O print passa de 15 MB. Envie uma imagem menor." : "");
        falha(ruim || "");
        if (ruim) arq.value = "";
        const ok = !!arq.files.length;
        if (url) URL.revokeObjectURL(url);
        url = ok ? URL.createObjectURL(f) : "";
        if (ok) { const im = el("img"); im.alt = "Prévia do print"; im.src = url; previa.replaceChildren(im); nome.querySelector("span").textContent = `${f.name || "print colado"} · ${f.size > 1048576 ? (f.size / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(f.size / 1024)) + " KB"}`; }
        previa.hidden = nome.hidden = !ok; $("#vazio").hidden = ok; solta.classList.toggle("cheia", ok); envia.disabled = !ok;
      };
      const poe = f => { const d = new DataTransfer(); d.items.add(f); arq.files = d.files; mostra(); };
      arq.addEventListener("change", mostra);
      $("#arqTira").addEventListener("click", () => arq.click());
      solta.addEventListener("dragenter", e => { e.preventDefault(); dentro++; solta.classList.add("sobre"); });
      solta.addEventListener("dragover", e => e.preventDefault());
      solta.addEventListener("dragleave", () => { dentro = Math.max(0, dentro - 1); if (!dentro) solta.classList.remove("sobre"); });
      solta.addEventListener("drop", e => { e.preventDefault(); dentro = 0; solta.classList.remove("sobre"); if (e.dataTransfer.files[0]) poe(e.dataTransfer.files[0]); });
      const cola = e => {
        if (!arq.isConnected) { document.removeEventListener("paste", cola); return; }
        const f = [...((e.clipboardData && e.clipboardData.files) || [])].find(x => x.type.startsWith("image/"));
        if (f && !envia.dataset.indo) { e.preventDefault(); poe(f); solta.scrollIntoView({ block: "nearest", behavior: calmo ? "auto" : "smooth" }); }
      };
      document.addEventListener("paste", cola);
      form.addEventListener("submit", e => {
        e.preventDefault();
        if (envia.dataset.indo || !arq.files.length) return;
        const antes = envia.innerHTML, x = new XMLHttpRequest(), pct = anda.querySelector(".ev-num"), barra = anda.querySelector(".ev-barra > i");
        const volta = m => { delete envia.dataset.indo; envia.disabled = false; envia.innerHTML = antes; anda.hidden = true; falha(m); };
        envia.dataset.indo = "1"; envia.disabled = true; envia.innerHTML = '<i class="fas fa-spinner fa-spin" aria-hidden="true"></i>Enviando'; anda.hidden = false; falha("");
        x.open("POST", form.action); x.setRequestHeader("X-Requested-With", "XMLHttpRequest");
        x.upload.addEventListener("progress", v => { if (v.lengthComputable) { const p = v.loaded / v.total; barra.style.setProperty("--p", p); pct.textContent = `${Math.round(p * 100)}%`; } });
        x.addEventListener("error", () => volta("O print não foi enviado. Confira a conexão e tente de novo."));
        x.addEventListener("load", () => {
          let d = null;
          try { d = JSON.parse(x.responseText); } catch (er) { /* resposta de outro lugar: a entrada do portal ou o servidor */ }
          if (d && x.status === 200) { envia.innerHTML = '<i class="fas fa-check" aria-hidden="true"></i>Enviado'; sair(d); }
          else if (d) volta(d.erro);
          else if (x.status === 200) location.reload();      // a sessão acabou: a página leva para a entrada
          else volta(x.status === 413 ? "O print é grande demais. Envie uma imagem menor." : "O print não foi enviado. Tente de novo.");
        });
        x.send(new FormData(form));
      });
      $("#semAcesso").addEventListener("click", () => { if (gaveta) gaveta.fechar(); const j = document.getElementById("supportChatWindow"), t = document.getElementById("accessReqTab"); if (j) { j.style.display = "flex"; if (t) t.click(); } });
    }

    // a conversa: chega sozinha enquanto a tela está à vista
    const chat = $("#chat"), msgs = $("#msgs"), fala = $("#fMsg");
    if (!chat) return;
    const fim = suave => msgs.scrollTo({ top: msgs.scrollHeight, behavior: suave && !calmo ? "smooth" : "auto" });
    fim();
    if (!fala) return;
    const t = $("#texto"), erro = $("#erroMsg");
    let lendo = false;
    async function atualizar() {
      if (document.hidden || lendo || !msgs.isConnected) return;
      lendo = true;
      try {
        const ult = msgs.lastElementChild, r = await fetch(`${chat.dataset.ler}?desde=${ult ? ult.dataset.id : 0}`, { credentials: "same-origin" });
        if (!r.ok) return;
        const d = await r.json();
        d.mensagens.forEach(m => {
          const x = el("div", `ev-msg nova${m.minha ? " minha" : ""}`), b = el("div", "ev-balao"), q = el("p");
          x.dataset.id = m.id; b.textContent = m.texto; q.textContent = (m.minha ? "" : `${m.autor} · `) + m.quando; x.append(b, q); msgs.append(x);
        });
        if (d.mensagens.length) fim(true);
        // O outro lado aprovou, reprovou ou mandou outro print: atualiza, se não houver nada sendo escrito.
        const motivos = [...raiz.querySelectorAll("#motivo, #motivoD, #texto")];
        if (d.status !== quadroEv.dataset.status && !(arq && arq.files.length) && !motivos.some(m => m.value)) { if (gaveta) gaveta.ir(gaveta.url); else location.reload(); }
      } catch (e) { /* sem rede agora: tenta na próxima */ } finally { lendo = false; }
    }
    const rel = setInterval(() => { if (msgs.isConnected) atualizar(); else clearInterval(rel); }, 5000);
    document.addEventListener("visibilitychange", atualizar);
    const cresce = () => { t.style.height = "auto"; t.style.height = `${t.scrollHeight + 3}px`; };
    t.addEventListener("input", cresce);
    fala.addEventListener("submit", async e => {
      e.preventDefault(); e.stopPropagation();
      if (!t.value.trim()) return;
      const b = fala.querySelector("button"); b.disabled = true; erro.hidden = true;
      try {
        const r = await fetch(chat.dataset.mandar, { method: "POST", credentials: "same-origin", body: new FormData(fala) }), d = await r.json();
        if (!r.ok) throw new Error(d.erro);
        t.value = ""; cresce(); await atualizar();
      } catch (x) { erro.textContent = (x instanceof SyntaxError || x instanceof TypeError || !x.message) ? "A mensagem não foi enviada. Tente de novo." : x.message; erro.hidden = false; }
      b.disabled = false; t.focus();
    });
    t.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); fala.requestSubmit(); } });
  }

  /* ── gaveta: a evidência do lado, sem sair do quadro ── */
  let g = null;
  function gaveta(url) {
    const veu = el("div", "ev-veu"), painel = el("aside", "ev-gaveta"), bts = el("div", "ev-gaveta-bts"), corpo = el("div", "ev-gaveta-corpo");
    const abre = el("a", "", '<i class="fas fa-up-right-from-square" aria-hidden="true"></i>'), x = el("button", "x", '<i class="fas fa-xmark" aria-hidden="true"></i>');
    painel.setAttribute("role", "dialog"); painel.setAttribute("aria-modal", "true"); x.type = "button"; x.setAttribute("aria-label", "Fechar"); abre.setAttribute("aria-label", "Abrir a página inteira"); abre.title = "Abrir a página inteira";
    bts.append(abre, x); painel.append(bts, corpo);
    let pedido = 0;
    const eu = g = { no: painel, url,
      fechar() { if (history.state && history.state.evGaveta) history.back(); else eu.desmonta(); },
      desmonta() {
        if (g !== eu) return;
        g = null; pedido++; desce(eu); veu.classList.add("fecha"); painel.classList.add("fecha"); marca("");
        setTimeout(() => { veu.remove(); painel.remove(); }, calmo ? 0 : 250);
        atualiza();
      },
      async ir(destino) {
        const caminho = new URL(destino, location.href);
        if (!EVIDENCIA.test(caminho.pathname)) { eu.fechar(); return; }
        const meu = ++pedido;
        eu.url = abre.href = semMiolo(caminho.href);
        painel.setAttribute("aria-label", "Evidência"); painel.setAttribute("aria-busy", "true");
        corpo.replaceChildren(...[["150px", "0"], ["340px", "18px"], ["120px", "18px"]].map(([h, m], i) => { const s = el("div", "ev-esq"); s.style.cssText = `height:${h};margin:${i ? "14px" : "0"} ${m} 0;border-radius:${i ? 20 : 0}px`; return s; }));
        try {
          const r = await fetch(comMiolo(eu.url), { credentials: "same-origin" });
          if (!r.ok || r.redirected) throw new Error(r.status);
          const html = await r.text();
          if (meu !== pedido || g !== eu) return;
          corpo.innerHTML = html; corpo.scrollTop = 0; painel.removeAttribute("aria-busy");
          const dentro = corpo.firstElementChild, h1 = corpo.querySelector("h1");
          dentro.classList.add("ev-troca");
          painel.setAttribute("aria-label", h1 ? h1.textContent.trim() : "Evidência");
          marca(caminho.pathname.match(/\d+/)[0]);
          evidencia(corpo, eu); contar(corpo);
        } catch (e) { if (meu === pedido && g === eu) location.href = eu.url; }
      } };
    veu.addEventListener("click", eu.fechar); x.addEventListener("click", eu.fechar);
    corpo.addEventListener("click", e => {
      const a = e.target.closest("a[data-ev-gaveta]");
      if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.button) { e.preventDefault(); eu.ir(a.href); }
    });
    corpo.addEventListener("submit", async e => {      // aprovar, reprovar e dispensar
      if (e.defaultPrevented) return;
      e.preventDefault();
      const f = e.target, b = e.submitter || f.querySelector("button"), dados = new FormData(f);
      if (f.dataset.indo) return;
      f.dataset.indo = "1"; corpo.querySelectorAll(".ev-decide button").forEach(q => { q.disabled = true; });
      if (b) b.innerHTML = '<i class="fas fa-spinner fa-spin" aria-hidden="true"></i>Um instante';
      try {
        const r = await fetch(f.action, { method: "POST", credentials: "same-origin", body: dados, headers: { "X-Requested-With": "XMLHttpRequest" } }), d = await r.json();
        avisar(r.ok ? d.aviso : d.erro, !r.ok);
        if (g === eu) eu.ir(r.ok ? d.ir : eu.url);
        atualiza();
      } catch (er) { avisar("Não deu para confirmar. Confira a evidência antes de tentar de novo.", true); if (g === eu) eu.ir(eu.url); }
    });
    history.pushState({ ...(history.state || {}), evGaveta: 1 }, "", location.href);      // o "voltar" do celular fecha a gaveta
    sobe(eu); document.body.append(veu, painel); x.focus({ preventScroll: true }); eu.ir(url);
  }
  const marca = pk => pagina.querySelectorAll(".ev-item").forEach(c => c.classList.toggle("aberta", !!pk && c.dataset.pk === pk));
  let atualiza = () => {};

  /* ── Quadro ── */
  function quadro() {
    const form = document.getElementById("evFiltro"), fala = document.getElementById("evFala"), partes = r => new Map([...r.querySelectorAll("[data-ev-parte]")].map(p => [p.dataset.evParte, p]));
    const visto = new Map([...partes(pagina)].map(([k, p]) => [k, p.outerHTML]));
    let indo = null, visao = guarda.ler("ev-visao") === "lojas" ? "lojas" : "quadro", foco = "";
    const arruma = () => {
      pagina.querySelectorAll("[data-ev-visao]").forEach(v => { v.hidden = v.dataset.evVisao !== visao; });
      pagina.querySelectorAll("[data-ev-ver]").forEach(b => b.setAttribute("aria-pressed", b.dataset.evVer === visao));
      pagina.querySelectorAll("[data-ev-foca]").forEach(b => b.setAttribute("aria-pressed", b.dataset.evFoca === foco));
      const cols = pagina.querySelector(".ev-cols");
      if (cols) { cols.classList.toggle("foca", !!foco); cols.querySelectorAll(".ev-col").forEach(c => c.classList.toggle("foco", c.dataset.evCol === foco)); }
    };
    async function trocar(url, { quieto = false, historia = "" } = {}) {
      if (indo) { if (quieto) return; indo.abort(); }
      const meu = indo = new AbortController(), certo = semMiolo(url);
      if (!quieto) document.getElementById("evCarrega").classList.add("espera");
      try {
        const r = await fetch(comMiolo(certo), { credentials: "same-origin", signal: meu.signal });
        if (!r.ok || r.redirected) throw new Error(r.status);
        const doc = new DOMParser().parseFromString(await r.text(), "text/html"), novas = partes(doc), atuais = partes(pagina), cols = pagina.querySelector(".ev-cols"), rolado = cols ? cols.scrollLeft : 0;
        const focado = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.pk : "";
        if (historia) history[`${historia}State`]({ ...(history.state || {}), evGaveta: 0 }, "", certo);
        atuais.forEach((p, k) => {
          const n = novas.get(k), html = n && n.outerHTML;
          if (!n || (quieto && visto.get(k) === html)) return;
          visto.set(k, html);
          if (p.tagName === "SELECT") { if (p.innerHTML !== n.innerHTML) p.innerHTML = n.innerHTML; return; }
          const novo = document.importNode(n, true);
          if (quieto) novo.classList.add("ev-quieto");
          p.replaceWith(novo);
          if (!quieto) contar(novo);
        });
        document.getElementById("evCarrega").classList.remove("espera");
        arruma();
        if (quieto) { const c = pagina.querySelector(".ev-cols"); if (c) c.scrollLeft = rolado; const f = focado && pagina.querySelector(`.ev-item[data-pk="${focado}"]`); if (f) f.focus({ preventScroll: true }); }
        else { const n = pagina.querySelectorAll(".ev-item").length; fala.textContent = n ? `${n} evidência${n > 1 ? "s" : ""}` : "Nenhuma evidência"; }
      } catch (e) {
        if (e.name === "AbortError" || quieto) return;
        location.href = certo;
      } finally { if (indo === meu) indo = null; }
    }
    const doForm = () => { const p = new URLSearchParams([...new FormData(form)].filter(([, v]) => v.trim())); return `${location.pathname}?${p}`; };
    const filtra = () => trocar(doForm(), { historia: "replace" });
    let espera = 0;
    form.addEventListener("submit", e => { e.preventDefault(); clearTimeout(espera); filtra(); });
    form.addEventListener("input", e => { if (e.target.name !== "q") return; clearTimeout(espera); espera = setTimeout(filtra, 280); });
    form.addEventListener("change", e => { if (e.target.tagName === "SELECT") filtra(); });
    pagina.addEventListener("click", e => {
      if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest("a[data-ev-gaveta], a[data-ev-troca]"), b = e.target.closest("button");
      if (a) { e.preventDefault(); if (a.hasAttribute("data-ev-gaveta")) gaveta(a.href); else { foco = ""; trocar(a.href, { historia: "push" }); } return; }
      if (!b) return;
      if (b.dataset.evVer) { visao = b.dataset.evVer; guarda.por("ev-visao", visao); arruma(); }
      else if (b.dataset.evFoca) {
        foco = foco === b.dataset.evFoca ? "" : b.dataset.evFoca; visao = "quadro"; arruma();
        const c = foco && pagina.querySelector(`[data-ev-col="${foco}"]`);
        if (c) c.scrollIntoView({ behavior: calmo ? "auto" : "smooth", block: "nearest", inline: "start" });
      } else if (b.dataset.evLoja) { form.elements.loja.value = b.dataset.evLoja; visao = "quadro"; filtra(); }
      else if (b.hasAttribute("data-ev-limpa")) { form.elements.q.value = form.elements.loja.value = form.elements.sistema.value = ""; filtra(); }
    });
    window.addEventListener("popstate", () => {
      if (g) { g.desmonta(); return; }
      const u = new URL(location.href);
      form.elements.q.value = u.searchParams.get("q") || "";
      trocar(location.href);
    });
    if (history.state && history.state.evGaveta) history.replaceState({ ...history.state, evGaveta: 0 }, "", location.href);
    atualiza = () => trocar(location.href, { quieto: true });
    setInterval(() => { if (!document.hidden && !g && !indo) atualiza(); }, 45000);      // print que chega aparece sozinho
    arruma();
  }

  /* ── Minhas evidências ── */
  function minhas() {
    const cx = document.getElementById("evQuadros"), sem = pagina.querySelector("[data-ev-fim]"), hora = pagina.querySelector("[data-ev-hora]");
    if (sem) sem.scrollLeft = sem.scrollWidth;
    if (hora) { const anda = () => { hora.textContent = new Date().toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", ""); }; anda(); setInterval(anda, 15000); }
    if (!cx) return;
    const todos = [...cx.children], mais = document.getElementById("evMais"), botoes = [...pagina.querySelectorAll("[data-ev-so]")];
    let so = "", ate = 12;
    const mostra = () => {
      const valem = todos.filter(q => !so || q.dataset.st === so);
      todos.forEach(q => { q.hidden = true; });
      valem.slice(0, ate).forEach((q, i) => { q.hidden = false; q.style.setProperty("--i", i % 12); });
      mais.hidden = valem.length <= ate;
    };
    botoes.forEach(b => b.addEventListener("click", () => { so = b.dataset.evSo; ate = 12; botoes.forEach(x => x.setAttribute("aria-pressed", x === b)); mostra(); }));
    mais.addEventListener("click", () => { const primeiro = ate; ate += 12; mostra(); const v = todos.filter(q => !q.hidden)[primeiro]; if (v) v.focus({ preventScroll: true }); });
    mostra();
  }

  /* ── Configuração ── */
  function configuracao() {
    const f = document.getElementById("fConfig"), frase = document.getElementById("evFrase"), mudou = document.getElementById("evMudou"), n = document.getElementById("porSemana");
    const foto = () => JSON.stringify([...new FormData(f)].filter(([k]) => k !== "csrfmiddlewaretoken")), antes = foto();
    const dia = nome => f.querySelector(`[name=${nome}]:checked`);
    const b = texto => { const x = document.createElement("b"); x.textContent = texto; return x; };
    function pinta() {
      const s = +dia("dia_sorteio").value, l = +dia("dia_limite").value, sis = f.querySelectorAll("[name=sistemas]:checked").length, q = Math.max(1, +n.value || 1);
      f.querySelectorAll(".ev-dia").forEach(d => { const v = +d.firstElementChild.value; d.classList.toggle("meio", v > s && v < l); });
      frase.lastElementChild.replaceChildren(document.createTextNode((f.elements.ativo.checked ? "" : "Desligado. Quando ligar: ") + (s > 4 ? "no " : "na ")), b(dia("dia_sorteio").dataset.nome), " às 8h, cada pessoa recebe ", b(`${q} sistema${q > 1 ? "s" : ""}`), ` sorteado${q > 1 ? "s" : ""} entre `, b(sis), " e tem até ", b(s === l ? "o fim do mesmo dia" : dia("dia_limite").dataset.nome), " para enviar o print.");
      const inicio = frase.lastElementChild.firstChild;
      inicio.textContent = inicio.textContent[0].toUpperCase() + inicio.textContent.slice(1);
      frase.hidden = false;
      f.querySelectorAll("[data-grupo]").forEach(gr => { const t = gr.querySelector("[data-todos]"); if (t) t.textContent = gr.querySelector("input:not(:checked)") ? "Marcar todos" : "Desmarcar todos"; });
      const difere = foto() !== antes;
      mudou.textContent = difere ? "Há mudanças para salvar" : "Tudo salvo"; mudou.parentElement.classList.toggle("mudou", difere);
    }
    f.addEventListener("change", e => {      // o prazo nunca fica antes do sorteio: o outro dia acompanha
      const s = dia("dia_sorteio"), l = dia("dia_limite");
      if (+l.value < +s.value) f.querySelector(e.target.name === "dia_limite" ? `[name=dia_sorteio][value="${l.value}"]` : `[name=dia_limite][value="${s.value}"]`).checked = true;
      pinta();
    });
    f.addEventListener("input", pinta);
    f.querySelectorAll("[data-passo]").forEach(x => x.addEventListener("click", () => { n.value = Math.max(1, Math.min(13, (+n.value || 1) + +x.dataset.passo)); pinta(); }));
    f.querySelectorAll("[data-todos]").forEach(x => x.addEventListener("click", () => { const cs = [...x.closest("[data-grupo]").querySelectorAll("input")], liga = cs.some(c => !c.checked); cs.forEach(c => { c.checked = liga; }); pinta(); }));
    pinta();

    // buscar a pessoa pelo nome, sem acento e em qualquer ordem
    const busca = document.getElementById("busca"), pessoa = document.getElementById("pessoa"), lista = document.getElementById("achados"), poe = document.querySelector("#fGestor > button");
    const limpo = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(), gente = [...document.getElementById("pessoas").content.children].map(li => ({ li, chave: limpo(li.textContent) }));
    let atual = -1;
    const fecha = () => { lista.hidden = true; busca.setAttribute("aria-expanded", "false"); busca.removeAttribute("aria-activedescendant"); atual = -1; };
    const marcaLi = i => { const o = [...lista.querySelectorAll("[role=option]")]; if (!o.length) return; atual = (i + o.length) % o.length; o.forEach((x, k) => x.setAttribute("aria-selected", k === atual)); busca.setAttribute("aria-activedescendant", o[atual].id); o[atual].scrollIntoView({ block: "nearest" }); };
    const escolhe = li => { busca.value = li.dataset.nome; pessoa.value = li.dataset.id; poe.disabled = false; fecha(); poe.focus(); };
    const procura = () => {
      const ps = limpo(busca.value).split(/\s+/).filter(Boolean), achou = gente.filter(x => ps.every(p => x.chave.includes(p))).slice(0, 30).map(x => { const c = document.importNode(x.li, true); c.setAttribute("aria-selected", "false"); return c; });
      if (!achou.length) { const v = el("li", "", "Ninguém com este nome."); v.dataset.nada = ""; achou.push(v); }
      lista.replaceChildren(...achou); lista.hidden = false; busca.setAttribute("aria-expanded", "true"); atual = -1;
    };
    busca.addEventListener("input", () => { pessoa.value = ""; poe.disabled = true; procura(); });
    busca.addEventListener("focus", () => { if (!pessoa.value) procura(); });
    busca.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (lista.hidden) procura(); marcaLi(e.key === "ArrowDown" ? atual + 1 : atual < 0 ? -1 : atual - 1); }
      else if (e.key === "Enter" && !pessoa.value) { e.preventDefault(); const o = lista.querySelectorAll("[role=option]"); if (o.length && (atual >= 0 || o.length === 1)) escolhe(o[Math.max(0, atual)]); }
      else if (e.key === "Escape") fecha();
    });
    lista.addEventListener("mousedown", e => { e.preventDefault(); const li = e.target.closest("[role=option]"); if (li) escolhe(li); });
    busca.addEventListener("blur", () => setTimeout(fecha, 120));
  }

  /* ── começo ── */
  const ativo = pagina.querySelector(".ev-doca .mm-ativo");
  if (ativo) ativo.parentElement.scrollLeft = ativo.offsetLeft - (ativo.parentElement.clientWidth - ativo.offsetWidth) / 2;
  if (document.getElementById("evFiltro")) quadro();
  if (document.getElementById("fConfig")) configuracao();
  if (pagina.dataset.evTela === "inicio" && !document.getElementById("evEvidencia")) minhas();
  evidencia(pagina, null);
  contar(pagina); revelar(pagina);
  const recado = guarda.ler("ev-aviso", window.sessionStorage);
  if (recado) { try { sessionStorage.removeItem("ev-aviso"); } catch (e) { /* idem */ } avisar(recado); }

  // Tela aberta em segundo plano não anda a animação e o conteúdo ficaria no quadro zero, invisível: depois de 2,5 s toda
  // entrada que ainda não terminou é terminada à força (o mesmo cuidado de /vendas/).
  setTimeout(() => {
    if (!document.getAnimations) return;
    document.getAnimations().forEach(a => {
      const t = a.effect && a.effect.getComputedTiming && a.effect.getComputedTiming(), no = a.effect && a.effect.target;
      if (t && isFinite(t.endTime) && a.playState !== "finished" && !(no && no.closest && no.closest(".ev-confete, .ev-avisos"))) { try { a.finish(); } catch (er) { a.cancel(); } }
    });
  }, 2500);
})();
