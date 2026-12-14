/* /ponto/escala/grupos/: o calendário da escala (refeito em 14/12/2026).
 *
 * Mostra a semana de verdade de cada pessoa: o que foi salvo na /ponto/escala/ e, no que ninguém mexeu, o horário do
 * grupo dela. Por isso as duas telas dizem a mesma coisa.
 *
 * Três vistas: Mês (com o painel do dia ao lado), Semana e Dia (linha do tempo). Sem loja escolhida só há o Mês, com
 * quantas pessoas trabalham e folgam na rede; o painel mostra loja por loja.
 *
 * Dados em <script id="euDados"> (tangerino.escala_unificada.com_a_semana): cada grupo traz os horários em minutos do
 * dia, por semana do revezamento, e `gente`: [{n: nome, s: {segunda: [7 dias]}}]. Dia: 0 folga, 1 feriado, null em
 * branco ou {t: [[início, fim]…]}.
 */
(() => {
  "use strict";

  // ── filtro de loja da página (o mês à vista vai junto) ─────────────────────────────────────────────
  let mesNaTela = "";
  const filtro = document.querySelector("[data-gr-loja]");
  if (filtro) filtro.addEventListener("change", () => {
    const q = new URLSearchParams();
    if (filtro.value) q.set("loja", filtro.value);
    if (mesNaTela) q.set("mes", mesNaTela);
    window.location.search = q.toString();
  });

  const raiz = document.getElementById("euApp");
  const fonte = document.getElementById("euDados");
  if (!raiz || !fonte) return;
  const GRUPOS = JSON.parse(fonte.textContent || "[]").sort((a, b) => (!!a.sem_grupo - !!b.sem_grupo) || a.nome.localeCompare(b.nome, "pt-BR", { numeric: true }));
  const corpo = raiz.querySelector("[data-eu-corpo]");
  if (!GRUPOS.length || !corpo) return;

  const DIAS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];
  const DIAS_LONGOS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"];
  const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
  const PASSO = 5;
  const DIA_MS = 86400000;

  const dataDe = iso => { const [a, m, d] = iso.split("-").map(Number); return new Date(a, m - 1, d); };
  const isoDe = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const diaSem = d => (d.getDay() + 6) % 7;
  const somaDias = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
  const segundaDe = d => somaDias(new Date(d.getFullYear(), d.getMonth(), d.getDate()), -diaSem(d));
  const ddmm = d => `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
  const hhmm = m => { m = ((Math.round(m) % 1440) + 1440) % 1440; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  const horas = m => { const h = Math.floor(m / 60), r = Math.round(m % 60); return r ? `${h}h${String(r).padStart(2, "0")}` : `${h}h`; };
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;
  const maiuscula = s => s[0].toUpperCase() + s.slice(1);
  const curto = nome => nome.replace(/^loja\s+/i, "");
  const LIGACAO = /^(d[aeo]s?|e)$/i;
  const partesDe = nome => nome.trim().split(/\s+/).filter(p => !LIGACAO.test(p));
  const nomeProprio = p => p ? p[0].toUpperCase() + p.slice(1).toLowerCase() : "";
  const iniciais = nome => { const p = partesDe(nome); return ((p[0] || "?")[0] + (p.length > 1 ? p[p.length - 1][0] : "")).toUpperCase(); };
  const doisNomes = nome => partesDe(nome).slice(0, 2).map(nomeProprio).join(" ");

  const hoje = dataDe(raiz.dataset.hoje || isoDe(new Date()));
  const desde = raiz.dataset.desde ? dataDe(raiz.dataset.desde) : null;
  const lojas = [...new Map(GRUPOS.map(g => [String(g.loja), g.loja_nome])).entries()].sort((a, b) => a[1].localeCompare(b[1], "pt-BR"));
  const inicial = lojas.some(([id]) => id === raiz.dataset.loja) ? raiz.dataset.loja : (lojas.length === 1 ? lojas[0][0] : "");
  const est = { loja: inicial, dia: hoje, modo: "mes", por: "grupos", ocultos: new Set(), pessoa: "",
    mes: new Date(hoje.getFullYear(), hoje.getMonth(), 1) };
  const pedido = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(new URLSearchParams(window.location.search).get("mes") || "");
  if (pedido) { est.mes = new Date(+pedido[1], +pedido[2] - 1, 1); if (!mesmoMes(est.mes, hoje)) est.dia = est.mes; }

  const FERIADOS = new Map();
  const fonteFer = document.getElementById("euFeriados");
  JSON.parse((fonteFer && fonteFer.textContent) || "[]").forEach(f => FERIADOS.set(f.d, [...(FERIADOS.get(f.d) || []), f]));
  const feriadosDe = d => FERIADOS.get(isoDe(d)) || [];
  // na loja, o feriado do estado dela dispensa a sigla; na rede, "São Jorge (RJ)"
  const nomeFeriado = f => esc(f.n) + (f.uf && !est.loja ? ` (${f.uf})` : "");
  const nomesFeriado = d => feriadosDe(d).map(nomeFeriado).join(", ");
  function mesmoMes(a, b) { return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth(); }

  // ── o que cada pessoa faz no dia ───────────────────────────────────────────────────────────────────
  function semanaDoCiclo(g, segunda) {
    if (g.semanas <= 1) return 1;
    const semanas = Math.floor(Math.round((segunda - dataDe(g.ciclo)) / DIA_MS) / 7);
    return ((semanas % g.semanas) + g.semanas) % g.semanas + 1;
  }
  const FOLGA = { tipo: "folga" }, FERIADO = { tipo: "feriado" }, VAZIO = { tipo: "vazio" };
  function doGrupo(g, data) {
    if (g.sem_grupo) return VAZIO;
    const n = String(semanaDoCiclo(g, segundaDe(data))), d = diaSem(data);
    const dia = (g.dias[n] || {})[String(d)];
    if (dia) return { tipo: "trabalho", t: dia.t, i: dia.i, f: dia.f };
    return (((g.feriados || {})[n]) || []).includes(d) ? FERIADO : FOLGA;
  }
  function daPessoa(g, p, data) {
    const semana = p.s[isoDe(segundaDe(data))];
    if (!semana) return doGrupo(g, data);
    const v = semana[diaSem(data)];
    return v === 0 ? FOLGA : v === 1 ? FERIADO : v ? { tipo: "trabalho", t: v.t } : VAZIO;
  }
  const trabalha = x => x.tipo === "trabalho";
  const faixaDe = x => `${hhmm(x.t[0][0])}–${hhmm(x.t[x.t.length - 1][1])}`;
  const presente = (x, m) => trabalha(x) && !(x.i && m >= x.i[0] && m < x.i[1]) && x.t.some(([a, b]) => m >= a && m < b);
  const minutosDe = x => trabalha(x) ? x.t.reduce((s, [a, b]) => s + (b - a), 0) - (x.i ? x.i[1] - x.i[0] : 0) : 0;
  function pedacos(x) {
    const saida = [];
    x.t.forEach(([a, b], k) => {
      if (k) saida.push({ a: x.t[k - 1][1], b: a, pausa: true });
      if (x.i && x.i[0] >= a && x.i[1] <= b) {
        saida.push({ a, b: x.i[0] }, { a: x.i[0], b: x.i[1], pausa: true }, { a: x.i[1], b });
      } else saida.push({ a, b });
    });
    return saida.filter(p => p.b > p.a);
  }

  const gruposDaLoja = () => GRUPOS.filter(g => !est.loja || String(g.loja) === est.loja);
  const visiveis = () => gruposDaLoja().filter(g => !est.ocultos.has(g.id));
  /** Todo mundo dos grupos no dia: [{g, p, x}], por horário de entrada. */
  const equipeNoDia = (grupos, data) => grupos.flatMap(g => g.gente.map(p => ({ g, p, x: daPessoa(g, p, data) })))
    .sort((a, b) => (trabalha(a.x) ? a.x.t[0][0] : 9999) - (trabalha(b.x) ? b.x.t[0][0] : 9999) || a.p.n.localeCompare(b.p.n, "pt-BR"));
  function contagem(equipe) {
    const c = { trabalho: 0, folga: 0, feriado: 0, vazio: 0 };
    equipe.forEach(e => { c[e.x.tipo]++; });
    return c;
  }
  const parados = c => c.folga + c.feriado;
  /** As linhas da vista: grupo vira uma linha por horário diferente; pessoa é uma linha cada. `porFaixa`: junta quem só
   * muda o almoço (na semana não dá para ver o almoço de cada um). */
  function linhasDoDia(grupos, data, porFaixa) {
    const equipe = equipeNoDia(grupos, data);
    if (est.por === "pessoas") return equipe.map(e => ({ g: e.g, rot: doisNomes(e.p.n), dica: e.p.n, x: e.x, gente: [e.p.n] }));
    const saida = [];
    grupos.forEach(g => {
      const turmas = new Map();
      equipe.filter(e => e.g === g).forEach(e => {
        const chave = !trabalha(e.x) ? e.x.tipo : porFaixa ? faixaDe(e.x) : JSON.stringify([e.x.t, e.x.i || 0]);
        if (!turmas.has(chave)) turmas.set(chave, { g, x: e.x, gente: [] });
        turmas.get(chave).gente.push(e.p.n);
      });
      if (!g.gente.length) turmas.set("", { g, x: doGrupo(g, data), gente: [] });
      turmas.forEach(t => saida.push({ ...t, rot: turmas.size > 1 ? t.gente.map(n => doisNomes(n).split(" ")[0]).join(", ") : g.nome,
        dica: `${g.nome}: ${t.gente.join(", ") || "ninguém ainda"}`, sub: turmas.size > 1 ? "" : plural(t.gente.length, "pessoa", "pessoas") }));
    });
    return saida;
  }

  /** Do começo ao fim do expediente da semana, com meia hora de folga dos dois lados. */
  function eixo(grupos, datas) {
    let ini = Infinity, fim = -Infinity;
    datas.forEach(d => equipeNoDia(grupos, d).forEach(({ x }) => trabalha(x) && x.t.forEach(([a, b]) => { ini = Math.min(ini, a); fim = Math.max(fim, b); })));
    return isFinite(ini) ? [Math.max(0, Math.floor(ini / 60) * 60 - 30), Math.ceil(fim / 60) * 60 + 30] : [480, 1080];
  }
  const semanaDe = d => DIAS.map((_, i) => somaDias(segundaDe(d), i));

  /** Quantas pessoas na loja a cada 5 minutos. */
  function cobertura(grupos, data, ini, fim) {
    const equipe = equipeNoDia(grupos, data).filter(e => trabalha(e.x));
    const slots = [];
    for (let m = ini; m < fim; m += PASSO) {
      const por = {};
      let total = 0;
      equipe.forEach(({ g, x }) => { if (presente(x, m + PASSO / 2)) { por[g.id] = (por[g.id] || 0) + 1; total++; } });
      slots.push({ m, total, por });
    }
    const abertura = Math.min(...equipe.map(e => e.x.t[0][0])), fechamento = Math.max(...equipe.map(e => e.x.t[e.x.t.length - 1][1]));
    return { slots, abertura, fechamento };
  }
  function resumoDoDia(grupos, data, ini, fim) {
    const c = cobertura(grupos, data, ini, fim), equipe = equipeNoDia(grupos, data);
    const abertos = c.slots.filter(s => s.m >= c.abertura && s.m < c.fechamento);
    let pico = null, vale = null;
    abertos.forEach(s => {
      if (!pico || s.total > pico.total) pico = s;
      if (!vale || s.total < vale.total) vale = s;
    });
    const faixa = alvo => {  // a faixa contínua em torno do primeiro momento com aquele total
      if (!alvo) return "";
      let b = alvo.m + PASSO;
      for (let k = c.slots.indexOf(alvo) + 1; k < c.slots.length && c.slots[k].total === alvo.total; k++) b = c.slots[k].m + PASSO;
      return `${hhmm(alvo.m)}–${hhmm(b)}`;
    };
    return { c, equipe, conta: contagem(equipe), pico, vale, faixaPico: faixa(pico), faixaVale: faixa(vale),
      buracos: abertos.filter(s => s.total === 0).length * PASSO, total: equipe.reduce((s, e) => s + minutosDe(e.x), 0) };
  }

  // ── desenho ────────────────────────────────────────────────────────────────────────────────────────
  /** `mover`: -1/1 desliza para o lado; 0 entra suave; null só atualiza, sem animar. */
  function desenhar(mover = null) {
    const todos = gruposDaLoja(), grupos = visiveis(), noMes = est.modo === "mes";
    mesNaTela = isoDe(est.mes).slice(0, 7);
    const segunda = segundaDe(est.dia);
    const titulo = noMes ? `${maiuscula(MESES[est.mes.getMonth()])} <span>${est.mes.getFullYear()}</span>` : `${ddmm(segunda)} <span>a</span> ${ddmm(somaDias(segunda, 6))}`;
    const passo = noMes ? "mês" : "semana";
    const agora = noMes ? mesmoMes(est.mes, hoje) && +est.dia === +hoje : +est.dia === +hoje;
    const primeira = desde && (noMes ? est.mes <= desde : segunda <= desde);
    let html = `<div class="eu-barra">
      <div class="eu-semana"><button type="button" data-passo="-1" aria-label="${passo} anterior" ${primeira ? "disabled" : ""}><i class="fas fa-chevron-left"></i></button>
        <button type="button" data-passo="1" aria-label="próximo ${passo}"><i class="fas fa-chevron-right"></i></button></div>
      <h2 class="eu-titulo-mes" aria-live="polite">${titulo}</h2>
      <button type="button" class="eu-hoje" data-passo="0" ${agora ? "disabled" : ""}>Hoje</button>`;
    if (est.loja) {
      const seg = (attr, atual, itens, rotulo) => `<div class="eu-seg" role="group" aria-label="${rotulo}">${itens.map(([v, r]) => `<button type="button" data-${attr}="${v}" aria-pressed="${atual === v}">${r}</button>`).join("")}</div>`;
      const nomes = [...new Set(todos.flatMap(g => g.gente.map(p => p.n)))].sort((a, b) => a.localeCompare(b, "pt-BR"));
      html += `<div class="eu-controles">
        ${nomes.length > 1 ? `<select class="eu-quem" data-quem aria-label="Ver a escala de uma pessoa só"><option value="">Toda a equipe</option>${nomes.map(n => `<option${n === est.pessoa ? " selected" : ""}>${esc(n)}</option>`).join("")}</select>` : ""}
        ${seg("modo", est.modo, [["mes", "Mês"], ["semana", "Semana"], ["dia", "Dia"]], "Período")}
        ${est.pessoa && noMes ? "" : seg("por", est.por, [["grupos", "Grupos"], ["pessoas", "Pessoas"]], "Linhas")}</div>`;
    }
    html += `</div>`;
    if (est.loja && todos.length > 1 && !est.pessoa) html += `<div class="eu-legenda">${todos.map(g => {
      const sem = g.semanas > 1 && !noMes ? `<em title="Revezamento de ${g.semanas} semanas">sem. ${semanaDoCiclo(g, segunda)}/${g.semanas}</em>` : "";
      return `<button type="button" class="eu-leg" data-grupo="${g.id}" style="--cor:${g.cor}" aria-pressed="${!est.ocultos.has(g.id)}"
        title="${esc(g.membros.join(", ") || "Ninguém no grupo ainda")}"><i></i>${esc(g.nome)}<small>${g.pessoas}</small>${sem}</button>`;
    }).join("")}</div>`;

    const vista = !grupos.length ? `<div class="eu-vazio">Todos os grupos estão escondidos. Toque num grupo acima para mostrar.</div>`
      : noMes ? desenharMes(grupos) : est.modo === "dia" ? desenharDia(grupos) : desenharSemana(grupos);
    const anima = mover === null ? "" : mover < 0 ? " vem-esq" : mover > 0 ? " vem-dir" : " vem";
    corpo.innerHTML = `${html}<div class="eu-vista${anima}">${vista}</div>`;
    if (!grupos.length) return;
    if (est.modo === "dia") ligarMira(grupos);
  }

  // ── mês ────────────────────────────────────────────────────────────────────────────────────────────
  const bolha = (e, k = 0) => `<span class="eu-bolha ${e.x.tipo}" style="--cor:${e.g.cor};--k:${k}" title="${esc(e.p.n)}">${esc(iniciais(e.p.n))}</span>`;

  function mioloDaLoja(equipe, [ini, fim]) {
    const c = contagem(equipe), pos = m => ((m - ini) / (fim - ini)) * 100;
    if (!c.trabalho && !parados(c)) return `<span class="eu-nada">sem escala</span>`;
    if (est.por === "pessoas") {
      const ordem = equipe.filter(e => trabalha(e.x)).concat(equipe.filter(e => e.x.tipo === "folga" || e.x.tipo === "feriado"));
      return `<span class="eu-fichas">${ordem.slice(0, 7).map(e => `<span class="eu-ficha ${e.x.tipo}" style="--cor:${e.g.cor}" title="${esc(e.p.n)}: ${situacao(e.x)}"><b>${esc(nomeProprio(partesDe(e.p.n)[0] || ""))}</b><i>${trabalha(e.x) ? hhmm(e.x.t[0][0]) : e.x.tipo}</i></span>`).join("")}${ordem.length > 7 ? `<span class="eu-mais">mais ${ordem.length - 7}</span>` : ""}</span>`;
    }
    // uma barra por horário: a posição é a hora do dia e a espessura, quantas pessoas
    const barras = new Map();
    equipe.filter(e => trabalha(e.x)).forEach(e => {
      const chave = `${e.g.id}|${faixaDe(e.x)}`;
      if (!barras.has(chave)) barras.set(chave, { e, n: 0 });
      barras.get(chave).n++;
    });
    const lista = [...barras.values()], sobra = Math.max(0, lista.length - 7);
    const fora = equipe.filter(e => e.x.tipo === "folga" || e.x.tipo === "feriado");
    return `<span class="eu-turnos">${lista.slice(0, 7).map(({ e, n }, k) => {
      const a = e.x.t[0][0], b = e.x.t[e.x.t.length - 1][1];
      return `<i style="--cor:${e.g.cor};--k:${k};left:${pos(a)}%;width:${pos(b) - pos(a)}%;height:${Math.min(2 + n * 2, 10)}px;" title="${esc(e.g.nome)}: ${n} de ${faixaDe(e.x)}"></i>`;
    }).join("")}${sobra ? `<em>+${sobra}</em>` : ""}</span>
      ${fora.length ? `<span class="eu-fora">${fora.slice(0, 4).map(bolha).join("")}${fora.length > 4 ? `<em>+${fora.length - 4}</em>` : ""}</span>` : ""}`;
  }
  const situacao = x => trabalha(x) ? faixaDe(x) : x.tipo === "vazio" ? "sem escala" : maiuscula(x.tipo);
  function mioloDaPessoa(equipe) {
    const e = equipe.find(y => y.p.n === est.pessoa);
    if (!e) return "";
    return `<span class="eu-so ${e.x.tipo}" style="--cor:${e.g.cor}">${trabalha(e.x) ? `<b>${hhmm(e.x.t[0][0])}</b><i>às ${hhmm(e.x.t[e.x.t.length - 1][1])}</i>` : `<b>${situacao(e.x)}</b>`}</span>`;
  }

  function desenharMes(grupos) {
    const mes = est.mes.getMonth(), ultimo = new Date(est.mes.getFullYear(), mes + 1, 0);
    const datas = [];
    for (let d = segundaDe(est.mes); d <= ultimo || diaSem(d); d = somaDias(d, 1)) datas.push(d);
    const doMes = datas.filter(d => d.getMonth() === mes);
    const porDia = new Map(doMes.map(d => [+d, equipeNoDia(grupos, d)]));
    const maximo = Math.max(1, ...[...porDia.values()].map(eq => contagem(eq).trabalho));
    const faixa = est.loja ? eixo(grupos, doMes) : null;
    let html = `<div class="eu-palco"><div class="eu-cal${est.loja ? "" : " rede"}${est.pessoa ? " uma" : ""}"><div class="eu-cal-cab" aria-hidden="true">${DIAS.map(d => `<span>${d}</span>`).join("")}</div><div class="eu-cal-grade">`;
    datas.forEach((d, k) => {
      if (d.getMonth() !== mes) { html += `<div class="eu-cel fora" aria-hidden="true"><span class="eu-num">${d.getDate()}</span></div>`; return; }
      const iso = isoDe(d), equipe = porDia.get(+d), c = contagem(equipe), fer = nomesFeriado(d);
      const miolo = !est.loja ? `<span class="eu-conta"><b>${c.trabalho}</b><small>${parados(c)} de folga</small></span>`
        : est.pessoa ? mioloDaPessoa(equipe) : mioloDaLoja(equipe, faixa);
      const so = est.pessoa ? (equipe.find(e => e.p.n === est.pessoa) || { x: VAZIO }).x : null;
      const classes = ["eu-cel", fer && "feriado", +d === +hoje && "hoje", d < hoje && "passou", +d === +est.dia && "aberto", so && !trabalha(so) && "parado"].filter(Boolean).join(" ");
      html += `<button type="button" class="${classes}" data-data="${iso}" style="--k:${Math.floor(k / 7) + diaSem(d)};--cheio:${c.trabalho / maximo}" aria-pressed="${+d === +est.dia}"
        aria-label="${DIAS_LONGOS[diaSem(d)]}, ${ddmm(d)}${fer ? `, feriado: ${fer}` : ""}: ${so ? situacao(so) : `${plural(c.trabalho, "trabalha", "trabalham")}, ${plural(parados(c), "folga", "folgam")}`}">
        <span class="eu-topo-cel"><span class="eu-num">${d.getDate()}</span>${est.loja && !est.pessoa && c.trabalho ? `<span class="eu-n" title="${plural(c.trabalho, "pessoa trabalha", "pessoas trabalham")}">${c.trabalho}<i class="fas fa-user" aria-hidden="true"></i></span>` : ""}</span>
        ${fer ? `<span class="eu-cal-fer" title="${fer}">${fer}</span>` : ""}${miolo}</button>`;
    });
    const feriados = doMes.filter(d => feriadosDe(d).length).map(d => `<span><b>${ddmm(d)}</b> ${nomesFeriado(d)}</span>`).join("");
    html += `</div><p class="eu-cal-pe">${est.pessoa ? totalDaPessoa(doMes, porDia) : ""}<span>${feriados ? "Feriados do mês:" : "Nenhum feriado nacional ou estadual neste mês."}</span>${feriados}</p></div>
      <aside class="eu-painel" data-eu-painel aria-live="polite">${painel(grupos)}</aside></div>`;
    return html;
  }
  function totalDaPessoa(doMes, porDia) {
    const dias = doMes.map(d => porDia.get(+d).find(e => e.p.n === est.pessoa)).filter(Boolean).map(e => e.x);
    const c = contagem(dias.map(x => ({ x })));
    return `<strong class="eu-total">${esc(doisNomes(est.pessoa))}: ${plural(c.trabalho, "dia", "dias")} de trabalho, ${horas(dias.reduce((s, x) => s + minutosDe(x), 0))}, ${plural(c.folga, "folga", "folgas")}${c.feriado ? `, ${plural(c.feriado, "feriado", "feriados")}` : ""}</strong>`;
  }

  // ── painel do dia, ao lado do mês ──────────────────────────────────────────────────────────────────
  function painel(grupos) {
    const d = est.dia, equipe = equipeNoDia(grupos, d), c = contagem(equipe), fer = nomesFeriado(d);
    const escaladas = c.trabalho + parados(c), volta = 2 * Math.PI * 26;
    const cab = `<header class="eu-p-cab"><svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="26"/><circle class="arco" cx="32" cy="32" r="26" style="--volta:${volta};--falta:${volta * (1 - (escaladas ? c.trabalho / escaladas : 0))}"/><text x="32" y="38">${c.trabalho}</text></svg>
      <div><h3>${maiuscula(DIAS_LONGOS[diaSem(d)])}, ${ddmm(d)}${+d === +hoje ? ` <em>hoje</em>` : ""}</h3>
      <p>${plural(c.trabalho, "trabalha", "trabalham")}, ${plural(c.folga, "folga", "folgam")}${c.feriado ? `, ${c.feriado} no feriado` : ""}${c.vazio ? `, ${c.vazio} sem escala` : ""}</p>${fer ? `<p class="eu-p-fer">${fer}</p>` : ""}</div></header>`;
    if (!est.loja) {
      const itens = lojas.map(([id, nome]) => {
        const x = contagem(equipe.filter(e => String(e.g.loja) === id)), total = x.trabalho + parados(x);
        return { x, total, html: k => `<a href="?loja=${id}&mes=${isoDe(d).slice(0, 7)}" class="eu-p-loja${x.trabalho ? "" : " vazia"}" style="--k:${k}"><b>${esc(curto(nome))}</b><span>${total ? `${x.trabalho} de ${total}` : "sem escala"}</span><i style="--p:${total ? x.trabalho / total : 0}"></i></a>` };
      });
      return `${cab}<div class="eu-p-lista" data-eu-rede>${itens.map((x, k) => x.html(Math.min(k, 14))).join("")}</div><p class="eu-p-pe">Toque numa loja para abrir o calendário dela.</p>`;
    }
    const [ini, fim] = eixo(grupos, semanaDe(d)), pos = m => ((m - ini) / (fim - ini)) * 100;
    const pessoa = (e, k) => `<button type="button" class="eu-p-pessoa ${e.x.tipo}${e.p.n === est.pessoa ? " so" : ""}" data-pessoa="${esc(e.p.n)}" style="--cor:${e.g.cor};--k:${Math.min(k, 14)}" title="${e.p.n === est.pessoa ? "Voltar para toda a equipe" : `Ver só ${esc(doisNomes(e.p.n))} no mês`}">
      ${bolha(e)}<span><b>${esc(doisNomes(e.p.n))}</b><small>${esc(e.g.nome)}</small></span><em>${trabalha(e.x) ? faixaDe(e.x) : situacao(e.x)}</em>
      ${trabalha(e.x) ? `<span class="eu-p-trilho">${pedacos(e.x).filter(p => !p.pausa).map(p => `<i style="left:${pos(p.a)}%;width:${pos(p.b) - pos(p.a)}%"></i>`).join("")}</span>` : ""}</button>`;
    const bloco = (titulo, lista) => lista.length ? `<h4>${titulo}</h4>${lista.map(pessoa).join("")}` : "";
    const links = `<button type="button" data-modo="dia"><i class="fas fa-bars-staggered"></i>Linha do tempo</button>${raiz.dataset.escala ? `<a href="${raiz.dataset.escala}?inicio=${isoDe(segundaDe(d))}&setor=${est.loja}"><i class="fas fa-pen"></i>Escala da semana</a>` : ""}`;
    return `${cab}<div class="eu-p-links">${links}</div><div class="eu-p-lista">${bloco("Na loja", equipe.filter(e => trabalha(e.x)))}${bloco("Fora", equipe.filter(e => e.x.tipo === "folga" || e.x.tipo === "feriado"))}${bloco("Sem escala", equipe.filter(e => e.x.tipo === "vazio"))}</div>`;
  }
  /** Troca o dia escolhido sem redesenhar o mês. */
  function escolherDia(data, foco) {
    if (!mesmoMes(data, est.mes)) {
      if (desde && data < desde) return;
      const lado = data < est.mes ? -1 : 1;
      est.mes = new Date(data.getFullYear(), data.getMonth(), 1); est.dia = data;
      desenhar(lado);
    } else {
      est.dia = data;
      corpo.querySelectorAll(".eu-cel[data-data]").forEach(c => {
        const este = c.dataset.data === isoDe(data);
        c.classList.toggle("aberto", este); c.setAttribute("aria-pressed", este);
      });
      const alvo = corpo.querySelector("[data-eu-painel]");
      if (alvo) { alvo.innerHTML = painel(visiveis()); alvo.classList.remove("troca"); void alvo.offsetWidth; alvo.classList.add("troca"); }
      corpo.querySelector('.eu-hoje').disabled = +data === +hoje;
    }
    if (foco) { const c = corpo.querySelector(`[data-data="${isoDe(data)}"]`); if (c) c.focus({ preventScroll: true }); }
  }

  // ── dia: a linha do tempo ──────────────────────────────────────────────────────────────────────────
  const marcaFeriado = d => { const n = nomesFeriado(d); return n ? `<em class="eu-fer" title="${n}">${n}</em>` : ""; };
  const contagemDaSemana = (grupos, datas) => datas.map(d => contagem(equipeNoDia(grupos, d)).trabalho);

  function desenharDia(grupos) {
    const data = est.dia, datas = semanaDe(data), [ini, fim] = eixo(grupos, datas), pos = m => ((m - ini) / (fim - ini)) * 100;
    const r = resumoDoDia(grupos, data, ini, fim), conta = contagemDaSemana(grupos, datas), aberto = r.conta.trabalho > 0;
    let html = `<div class="eu-dias" role="tablist" aria-label="Dia da semana">${datas.map((d, i) => `<button type="button" role="tab" data-dia="${isoDe(d)}" aria-pressed="${+d === +data}" class="${+d === +hoje ? "hoje" : ""}">
        <b>${DIAS[i]} ${ddmm(d)}</b>${marcaFeriado(d)}<small>${conta[i] ? `${conta[i]}<span class="eu-palavra"> ${conta[i] === 1 ? "pessoa" : "pessoas"}</span>` : "—"}</small></button>`).join("")}</div>`;
    const fora = r.equipe.filter(e => e.x.tipo === "folga" || e.x.tipo === "feriado").map(e => doisNomes(e.p.n)).join(", ");
    const kpis = [
      ["Trabalham", plural(r.conta.trabalho, "pessoa", "pessoas"), fora ? `fora: ${fora}` : "ninguém de folga", ""],
      ["Loja com gente", aberto ? `${hhmm(r.c.abertura)}–${hhmm(r.c.fechamento)}` : "—", aberto ? `${horas(r.total)} de trabalho somadas` : "ninguém trabalha", ""],
      ["Pico", r.pico ? plural(r.pico.total, "pessoa", "pessoas") : "—", r.faixaPico, "ok"],
      ["Menor cobertura", r.vale ? plural(r.vale.total, "pessoa", "pessoas") : "—", r.faixaVale, r.vale && r.vale.total === 0 ? "ruim" : (r.vale && r.vale.total === 1 ? "atencao" : "")],
    ];
    if (r.buracos) kpis.push(["Loja sem ninguém", horas(r.buracos), "no meio do expediente", "ruim"]);
    html += `<div class="eu-kpis">${kpis.map(([rot, v, sub, cls]) => `<div class="eu-kpi ${cls}"><span>${rot}</span><b>${esc(v)}</b><small title="${esc(sub)}">${esc(sub)}</small></div>`).join("")}</div>`;

    let ticks = "";
    for (let m = Math.ceil(ini / 60) * 60; m <= fim; m += 60) ticks += `<span class="eu-tick" style="left:${pos(m)}%">${hhmm(m).slice(0, 2)}h</span>`;
    html += `<div class="eu-rolagem overflow-x-auto"><div class="eu-tempo ${est.por}" data-eu-tempo style="--h:${100 / ((fim - ini) / 60)}%">
      <div class="eu-linha eu-eixo"><div class="eu-rotulo"><span>${maiuscula(DIAS_LONGOS[diaSem(data)])}, ${ddmm(data)}</span></div><div class="eu-trilho" data-eu-eixo>${ticks}</div></div>`;
    linhasDoDia(grupos, data).forEach((l, k) => {
      const barras = !trabalha(l.x) ? `<div class="eu-folga">${situacao(l.x).toLowerCase()}</div>` : pedacos(l.x).map(p => {
        const larg = pos(p.b) - pos(p.a);
        return `<div class="eu-bloco${p.pausa ? " pausa" : ""}" style="--cor:${l.g.cor};--i:${Math.min(k, 14)};left:${pos(p.a)}%;width:${larg}%" title="${esc(l.rot)}: ${p.pausa ? "intervalo" : "trabalhando"} ${hhmm(p.a)}–${hhmm(p.b)}">${!p.pausa && larg > 11.5 ? `<span>${hhmm(p.a)}–${hhmm(p.b)}</span>` : ""}</div>`;
      }).join("");
      html += `<div class="eu-linha${est.pessoa && !l.gente.includes(est.pessoa) ? " apagada" : ""}"><div class="eu-rotulo" style="--cor:${l.g.cor}"><i></i><span title="${esc(l.dica)}">${esc(l.rot)}</span><small>${esc(l.sub || "")}</small></div><div class="eu-trilho">${barras}</div></div>`;
    });
    const maximo = Math.max(1, ...datas.flatMap(d => cobertura(grupos, d, ini, fim).slots.map(s => s.total)));
    html += `<div class="eu-linha eu-grafico"><div class="eu-rotulo"><b>Na loja</b><small>pessoas a cada 5 min</small><small>escala até ${maximo}</small></div><div class="eu-trilho">${grafico(grupos, r.c, pos, maximo)}</div></div>`;
    const m = minutoAgora();
    if (+data === +hoje && m >= ini && m <= fim) html += `<div class="eu-agora" data-eu-agora></div>`;
    return html + `<div class="eu-mira" hidden></div><div class="eu-dica" hidden></div></div></div>`;
  }
  const minutoAgora = () => { const a = new Date(); return a.getHours() * 60 + a.getMinutes(); };

  function grafico(grupos, c, pos, maximo) {
    const H = 100, y = v => H - (v / maximo) * (H - 8);
    let svg = `<svg viewBox="0 0 100 ${H}" preserveAspectRatio="none" aria-label="Pessoas na loja ao longo do dia">`;
    c.slots.forEach(s => {  // no expediente: ninguém na loja (vermelho) ou uma pessoa só (amarelo)
      if (s.m < c.abertura || s.m >= c.fechamento || s.total > 1) return;
      svg += `<rect class="${s.total ? "eu-um" : "eu-buraco"}" x="${pos(s.m)}" y="0" width="${pos(s.m + PASSO) - pos(s.m)}" height="${H}"/>`;
    });
    for (let v = 1; v <= maximo; v++) {
      if (maximo > 8 && v % Math.ceil(maximo / 4)) continue;
      svg += `<line x1="0" x2="100" y1="${y(v)}" y2="${y(v)}" stroke="currentColor" stroke-opacity=".08" vector-effect="non-scaling-stroke"/>`;
    }
    const base = c.slots.map(() => 0);
    grupos.forEach((g, k) => {  // áreas empilhadas por grupo, em degraus de 5 min
      const topo = c.slots.map((s, i) => base[i] + (s.por[g.id] || 0));
      if (topo.every((v, i) => v === base[i])) return;
      let d = "";
      c.slots.forEach((s, i) => { d += `${i ? "L" : "M"}${pos(s.m)},${y(topo[i])}L${pos(s.m + PASSO)},${y(topo[i])}`; });
      for (let i = c.slots.length - 1; i >= 0; i--) d += `L${pos(c.slots[i].m + PASSO)},${y(base[i])}L${pos(c.slots[i].m)},${y(base[i])}`;
      svg += `<path class="eu-area" style="animation-delay:${Math.min(k, 8) * 50}ms" d="${d}Z" fill="${g.cor}" fill-opacity=".85"/>`;
      topo.forEach((v, i) => { base[i] = v; });
    });
    return svg + "</svg>";
  }

  // ── semana ─────────────────────────────────────────────────────────────────────────────────────────
  function desenharSemana(grupos) {
    const datas = semanaDe(est.dia), [ini, fim] = eixo(grupos, datas), pos = m => ((m - ini) / (fim - ini)) * 100;
    const conta = contagemDaSemana(grupos, datas);
    let html = `<div class="eu-rolagem overflow-x-auto"><div class="eu-sem ${est.por}"><div></div>`;
    datas.forEach((d, i) => {
      const slots = cobertura(grupos, d, ini, fim).slots, max = Math.max(1, ...slots.map(s => s.total));
      const linha = slots.map((s, k) => `${k ? "L" : "M"}${pos(s.m)},${30 - (s.total / max) * 26}L${pos(s.m + PASSO)},${30 - (s.total / max) * 26}`).join("");
      html += `<button type="button" class="eu-sem-cab ${+d === +hoje ? "hoje" : ""}" data-abrir-dia="${isoDe(d)}" title="Abrir o dia">
        <b>${DIAS[i]} ${ddmm(d)}</b>${marcaFeriado(d)}<small>${conta[i] ? plural(conta[i], "pessoa", "pessoas") : "ninguém"}</small>
        <svg viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden="true"><path d="${linha}L100,32L0,32Z" fill="#0891B2" fill-opacity=".15"/><path d="${linha}" fill="none" stroke="#0891B2" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg></button>`;
    });
    let k = 0;
    const celula = (g, x, dica, quantos) => {
      const i = Math.min(k++, 60);
      if (!trabalha(x)) return `<div class="eu-sem-cel folga ${x.tipo}" style="--i:${i}">${x.tipo === "vazio" ? "—" : x.tipo}</div>`;
      return `<div class="eu-sem-cel" style="--cor:${g.cor};--i:${i}" title="${esc(dica)}: ${pedacos(x).map(p => `${p.pausa ? "intervalo " : ""}${hhmm(p.a)}–${hhmm(p.b)}`).join(", ")}">
        <b>${faixaDe(x)}</b><small>${quantos || horas(minutosDe(x))}</small><div class="eu-mini">${pedacos(x).filter(p => !p.pausa).map(p => `<i style="left:${pos(p.a)}%;width:${pos(p.b) - pos(p.a)}%"></i>`).join("")}</div></div>`;
    };
    if (est.por === "pessoas") {
      grupos.flatMap(g => g.gente.map(p => ({ g, p }))).sort((a, b) => a.p.n.localeCompare(b.p.n, "pt-BR")).forEach(({ g, p }) => {
        if (est.pessoa && p.n !== est.pessoa) return;
        const dias = datas.map(d => daPessoa(g, p, d));
        html += `<div class="eu-sem-rot" style="--cor:${g.cor}"><i></i><span title="${esc(p.n)} (${esc(g.nome)})">${esc(doisNomes(p.n))}</span><small>${horas(dias.reduce((s, x) => s + minutosDe(x), 0))}</small></div>${dias.map(x => celula(g, x, p.n)).join("")}`;
      });
    } else {
      grupos.forEach(g => {
        html += `<div class="eu-sem-rot" style="--cor:${g.cor}"><i></i><span title="${esc(g.membros.join(", ") || g.nome)}">${esc(g.nome)}</span></div>`;
        datas.forEach(d => {
          const turmas = linhasDoDia([g], d, true).sort((a, b) => b.gente.length - a.gente.length);
          html += `<div class="eu-sem-pilha">${turmas.map(t => celula(g, t.x, t.dica, turmas.length > 1 ? t.rot : "")).join("")}</div>`;
        });
      });
    }
    return html + `</div></div><p class="eu-p-pe">Toque num dia para abrir a linha do tempo dele.</p>`;
  }

  // mira: quem está na loja no minuto apontado (mouse ou dedo)
  function posicionar(el, m, [ini, fim]) {
    const rt = corpo.querySelector("[data-eu-tempo]").getBoundingClientRect(), re = corpo.querySelector("[data-eu-eixo]").getBoundingClientRect();
    const px = re.left - rt.left + ((m - ini) / (fim - ini)) * re.width;
    el.style.left = `${px}px`;
    return px;
  }
  function ligarMira(grupos) {
    const tempo = corpo.querySelector("[data-eu-tempo]"), eixoEl = corpo.querySelector("[data-eu-eixo]");
    const faixa = eixo(grupos, semanaDe(est.dia)), [ini, fim] = faixa;
    const mira = tempo.querySelector(".eu-mira"), dica = tempo.querySelector(".eu-dica"), agoraEl = tempo.querySelector("[data-eu-agora]");
    if (agoraEl) posicionar(agoraEl, minutoAgora(), faixa);
    const equipe = equipeNoDia(grupos, est.dia).filter(e => trabalha(e.x));
    const esconder = () => { mira.hidden = true; dica.hidden = true; };
    function mover(x) {
      const re = eixoEl.getBoundingClientRect(), frac = (x - re.left) / re.width;
      if (frac < 0 || frac > 1) { esconder(); return; }
      const m = Math.round((ini + frac * (fim - ini)) / PASSO) * PASSO;
      mira.hidden = false;
      const px = posicionar(mira, m, faixa);
      const dentro = equipe.filter(e => presente(e.x, m + .5));
      const pausa = equipe.filter(e => !presente(e.x, m + .5) && m >= e.x.t[0][0] && m < e.x.t[e.x.t.length - 1][1]);
      const item = (e, nota) => `<li class="${nota ? "fora" : ""}" style="--cor:${e.g.cor}"><i></i>${esc(doisNomes(e.p.n))}<em>${nota}</em></li>`;
      dica.innerHTML = `<b>${hhmm(m)}</b> ${plural(dentro.length, "pessoa", "pessoas")} na loja<ul>${dentro.map(e => item(e, "")).join("")}${pausa.map(e => item(e, "intervalo")).join("")}</ul>`;
      dica.hidden = false;
      const largura = dica.offsetWidth;
      dica.style.left = `${Math.max(0, px + 12 + largura > tempo.offsetWidth ? px - largura - 12 : px + 12)}px`;
      dica.style.top = "1.6rem";
    }
    tempo.addEventListener("mousemove", e => mover(e.clientX));
    tempo.addEventListener("mouseleave", esconder);
    tempo.addEventListener("touchstart", e => mover(e.touches[0].clientX), { passive: true });
    tempo.addEventListener("touchmove", e => mover(e.touches[0].clientX), { passive: true });
    tempo.addEventListener("touchend", () => setTimeout(esconder, 1800));
  }

  // ── interação ──────────────────────────────────────────────────────────────────────────────────────
  function andar(passo) {
    if (!passo) {
      const lado = hoje < est.dia ? -1 : 1, perto = est.modo === "mes" && mesmoMes(est.mes, hoje);
      est.mes = new Date(hoje.getFullYear(), hoje.getMonth(), 1);
      if (perto) { escolherDia(hoje); return; }
      est.dia = hoje; desenhar(lado); return;
    }
    if (est.modo === "mes") {
      const alvo = new Date(est.mes.getFullYear(), est.mes.getMonth() + passo, 1);
      if (passo < 0 && desde && new Date(alvo.getFullYear(), alvo.getMonth() + 1, 0) < desde) return;
      est.mes = alvo;
      est.dia = mesmoMes(alvo, hoje) ? hoje : alvo;
    } else {
      const alvo = somaDias(est.dia, 7 * passo);
      if (passo < 0 && desde && alvo < desde) return;
      est.dia = alvo;
    }
    desenhar(passo);
  }
  const irParaDia = data => { const lado = Math.sign(data - est.dia); est.dia = data; desenhar(lado); };
  corpo.addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b || !corpo.contains(b)) return;
    const v = b.dataset;
    if (v.passo !== undefined) andar(+v.passo);
    else if (v.data) {
      escolherDia(dataDe(v.data));
      // no celular o painel fica embaixo do mês: leva a pessoa até ele
      const alvo = corpo.querySelector("[data-eu-painel]");
      if (window.innerWidth < 1024 && alvo) alvo.scrollIntoView({ block: "nearest", behavior: calmo() ? "auto" : "smooth" });
    } else if (v.modo) { est.modo = v.modo; est.mes = new Date(est.dia.getFullYear(), est.dia.getMonth(), 1); desenhar(0); }
    else if (v.por) { est.por = v.por; desenhar(0); }
    else if (v.pessoa) { est.pessoa = est.pessoa === v.pessoa ? "" : v.pessoa; desenhar(0); }
    else if (v.grupo) { const id = +v.grupo; est.ocultos.has(id) ? est.ocultos.delete(id) : est.ocultos.add(id); desenhar(); }
    else if (v.dia) irParaDia(dataDe(v.dia));
    else if (v.abrirDia) { est.dia = dataDe(v.abrirDia); est.modo = "dia"; desenhar(0); }
  });
  const calmo = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  corpo.addEventListener("change", e => {
    if (!e.target.matches("[data-quem]")) return;
    est.pessoa = e.target.value; est.ocultos.clear();
    if (est.pessoa && est.modo !== "mes") est.por = "pessoas";
    desenhar(0);
  });
  document.addEventListener("keydown", e => {  // setas: andam pelos dias do mês, ou trocam o dia da linha do tempo
    if (/input|textarea|select/i.test(e.target.tagName || "")) return;
    const n = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
    if (!n) return;
    if (est.modo === "mes" && e.target.matches && e.target.matches(".eu-cel")) { e.preventDefault(); escolherDia(somaDias(est.dia, n), true); }
    else if (est.modo === "dia" && Math.abs(n) === 1 && raiz.matches(":hover")) irParaDia(somaDias(est.dia, n));
  });
  let toque = null;  // arrastar para o lado no calendário troca de mês
  corpo.addEventListener("touchstart", e => { toque = e.target.closest(".eu-cal") ? [e.touches[0].clientX, e.touches[0].clientY] : null; }, { passive: true });
  corpo.addEventListener("touchend", e => {
    if (!toque) return;
    const dx = e.changedTouches[0].clientX - toque[0], dy = e.changedTouches[0].clientY - toque[1];
    toque = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) andar(dx < 0 ? 1 : -1);
  });
  const acertarAgora = () => {  // a linha "agora" anda sem redesenhar (as barras não reanimam)
    const el = corpo.querySelector("[data-eu-agora]");
    if (el && !document.hidden) posicionar(el, minutoAgora(), eixo(visiveis(), semanaDe(est.dia)));
  };
  window.addEventListener("resize", acertarAgora);
  setInterval(acertarAgora, 60000);
  desenhar(0);
})();
