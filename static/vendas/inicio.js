/* Abertura de /vendas/ (29/12/2026): o quadro principal, que passa sozinho e trava na visão clicada, os cartões que abrem embaixo da linha deles, um de cada vez por grupo, e os botões de
   troca do ranking do dia e do ranking da rede. Sem script os cartões continuam mostrando os números. */
(() => {
  "use strict";
  // Quadro principal. A barrinha do nome conta o tempo em volta contínua (uma volta = uma troca): o modulo.js conclui à força,
  // 2,5 s depois de abrir, toda animação que tem fim. Para com o mouse em cima, com o foco do teclado dentro e quando travada; quem
  // pede menos movimento no sistema troca só pelo clique. Clicar num nome, ou em qualquer ponto da visão que está à vista, trava nela;
  // quem solta é o "Voltar a passar". A trava fica guardada neste navegador.
  const vin = document.getElementById("vdVinheta");
  if (vin) {
    const CHAVE = "vendas-vinheta", nomes = [...vin.querySelectorAll("[data-vdv-nome]")], ks = nomes.map(b => b.dataset.vdvNome), solta = document.getElementById("vdvSolta");
    let atual = ks[0] || "", travada = "", puxou = null;
    const mostra = () => {
      vin.querySelectorAll("[data-vdv]").forEach(q => { const on = q.dataset.vdv === atual; q.classList.toggle("on", on); q.inert = !on; });
      nomes.forEach(b => {
        const k = b.dataset.vdvNome, presa = k === travada, nome = b.textContent.trim();
        b.classList.toggle("on", k === atual);
        b.setAttribute("aria-pressed", presa);
        b.title = presa ? `${nome} está travada` : `Travar em ${nome}`;
        b.firstElementChild.className = presa ? "fas fa-lock" : b.dataset.ic;
      });
      vin.classList.toggle("travada", !!travada);
      solta.hidden = !travada;
    };
    const trava = k => {
      travada = k;
      if (k) atual = k;
      try { localStorage.setItem(CHAVE, travada); } catch (e) { /* sem armazenamento: vale até sair da tela */ }
      mostra();
    };
    const anda = passo => { atual = ks[(ks.indexOf(atual) + passo + ks.length) % ks.length]; if (travada) trava(atual); else mostra(); };
    nomes.forEach(b => { b.dataset.ic = b.firstElementChild.className; b.addEventListener("click", () => trava(b.dataset.vdvNome)); });
    vin.querySelector(".vdv-palco").addEventListener("click", () => { if (travada !== atual) trava(atual); });
    solta.addEventListener("click", () => { const volta = nomes[ks.indexOf(atual)]; trava(""); volta.focus({ preventScroll: true }); });
    let guardada = "";
    try { guardada = localStorage.getItem(CHAVE) || ""; if (guardada === "ranking") guardada = "ranking_servicos"; } catch (e) { /* idem */ }
    if (ks.includes(guardada)) travada = atual = guardada;
    mostra();
    vin.addEventListener("animationiteration", e => { if (e.animationName === "vdv-tempo") anda(1); });
    vin.addEventListener("touchstart", e => { const p = e.touches[0]; puxou = e.target.closest(".vdv-palco") && !e.target.closest(".vdv-tab") ? [p.clientX, p.clientY] : null; }, { passive: true });
    vin.addEventListener("touchend", e => {
      if (!puxou) return;
      const p = e.changedTouches[0], dx = p.clientX - puxou[0], dy = p.clientY - puxou[1];
      puxou = null;
      if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.6) anda(dx < 0 ? 1 : -1);
    }, { passive: true });
    // o quadro ao lado que abre uma visão daqui (crescimento, ou o BSC quando o bloco dele está escondido)
    document.querySelectorAll("[data-vdv-abre]").forEach(b => b.addEventListener("click", () => {
      if (!ks.includes(b.dataset.vdvAbre)) return;
      trava(b.dataset.vdvAbre);
      if (vin.getBoundingClientRect().top < 0) vin.scrollIntoView({ behavior: "smooth", block: "start" });
    }));
    // a dica das barras do evolutivo (o clique abre as vendas do dia na gaveta: modulo.js)
    const dica = document.getElementById("vdDica"), padrao = dica ? dica.textContent : "", dias = [...vin.querySelectorAll(".vdv-dia")];
    dias.forEach(d => {
      d.dataset.url = d.getAttribute("href");
      ["mouseenter", "focus"].forEach(e => d.addEventListener(e, () => { dica.textContent = d.getAttribute("aria-label"); dica.classList.add("vdx-dica-ativa"); }));
      ["mouseleave", "blur"].forEach(e => d.addEventListener(e, () => { dica.textContent = padrao; dica.classList.remove("vdx-dica-ativa"); }));
    });
    // Tudo, só serviços ou só produtos: trocam os números, as barras (na escala do que está à vista), a dica e o que o dia abre
    const evo = [...vin.querySelectorAll("[data-evo]")], graf = document.getElementById("vdGrafico");
    evo.forEach(b => b.addEventListener("click", () => {
      const so = b.dataset.evo, valor = d => (so === "produtos" ? 0 : +d.dataset.vs) + (so === "servicos" ? 0 : +d.dataset.vp), pico = Math.max(...dias.map(valor)) || 1;
      evo.forEach(x => x.setAttribute("aria-pressed", x === b));
      vin.querySelectorAll("[data-evo-nums]").forEach(n => { n.hidden = n.dataset.evoNums !== so; });
      graf.dataset.so = so;
      dias.forEach(d => {
        d.querySelector(".s").style.height = `${+d.dataset.vs / pico * 100}%`;
        d.querySelector(".p").style.height = `${+d.dataset.vp / pico * 100}%`;
        d.setAttribute("aria-label", d.getAttribute(so ? `data-dica-${so}` : "data-dica"));
        d.setAttribute("href", d.dataset.url + (so ? `&pilar=${so}` : ""));
      });
    }));
  }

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
