/* /ponto/escala/grupos/: calendário do mês (14/12/2026) e escala unida dos grupos da loja (11/12/2026).
 *
 * Três vistas dos mesmos dados: Mês (calendário com feriados; abre nele), Semana e Dia. Sem loja escolhida só há o
 * Mês, com quantas pessoas trabalham e folgam na rede; tocar num dia mostra loja por loja.
 *
 * Os dados vêm do servidor em <script id="euDados"> (tangerino.modelos_escala.dados_visao_unida): horários em
 * minutos do dia, por semana do revezamento. Aqui só se desenha: linha do tempo do dia, cobertura (quantas
 * pessoas na loja a cada 5 min, empilhada por grupo), semana inteira e a mira com quem está na loja.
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
  const GRUPOS = JSON.parse(fonte.textContent || "[]").sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR", { numeric: true }));
  const corpo = raiz.querySelector("[data-eu-corpo]");
  if (!GRUPOS.length || !corpo) return;

  const DIAS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];
  const DIAS_LONGOS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"];
  const PASSO = 5;
  const DIA_MS = 86400000;

  const dataDe = iso => { const [a, m, d] = iso.split("-").map(Number); return new Date(a, m - 1, d); };
  const segundaDe = d => { const x = new Date(d.getFullYear(), d.getMonth(), d.getDate()); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };
  const somaDias = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
  const ddmm = d => `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
  const hhmm = m => { m = ((Math.round(m) % 1440) + 1440) % 1440; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  const horas = m => { const h = m / 60; return (Math.round(h * 10) / 10).toLocaleString("pt-BR") + "h"; };
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;
  const curto = nome => nome.replace(/^loja\s+/i, "");

  const hoje = dataDe(raiz.dataset.hoje || new Date().toISOString().slice(0, 10));
  const lojas = [...new Map(GRUPOS.map(g => [String(g.loja), g.loja_nome])).entries()].sort((a, b) => a[1].localeCompare(b[1], "pt-BR"));
  const inicial = lojas.some(([id]) => id === raiz.dataset.loja) ? raiz.dataset.loja : (lojas.length === 1 ? lojas[0][0] : "");
  const est = { loja: inicial, segunda: segundaDe(hoje), dia: (hoje.getDay() + 6) % 7, modo: "mes", por: "grupos", ocultos: new Set(),
    mes: new Date(hoje.getFullYear(), hoje.getMonth(), 1), detalhe: "" };
  const pedido = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(new URLSearchParams(window.location.search).get("mes") || "");
  if (pedido) est.mes = new Date(+pedido[1], +pedido[2] - 1, 1);
  const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
  const isoDe = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const fonteFer = document.getElementById("euFeriados");
  const FERIADOS = new Map();
  JSON.parse((fonteFer && fonteFer.textContent) || "[]").forEach(f => FERIADOS.set(f.d, [...(FERIADOS.get(f.d) || []), f]));
  const feriadosDe = d => FERIADOS.get(isoDe(d)) || [];
  // na loja, o feriado do estado dela dispensa a sigla; na rede, "São Jorge (RJ)"
  const nomeFeriado = f => esc(f.n) + (f.uf && !est.loja ? ` (${f.uf})` : "");

  // ── regras ─────────────────────────────────────────────────────────────────────────────────────────
  function semanaDoCiclo(g, segunda) {
    if (g.semanas <= 1) return 1;
    const semanas = Math.floor(Math.round((segunda - dataDe(g.ciclo)) / DIA_MS) / 7);
    return ((semanas % g.semanas) + g.semanas) % g.semanas + 1;
  }
  const diaDoGrupo = (g, d) => ((g.dias[String(semanaDoCiclo(g, est.segunda))] || {})[String(d)]) || null;  // null = folga
  const naData = (g, data) => ((g.dias[String(semanaDoCiclo(g, segundaDe(data)))] || {})[String((data.getDay() + 6) % 7)]) || null;
  const folgaDeFeriado = (g, data) => (((g.feriados || {})[String(semanaDoCiclo(g, segundaDe(data)))]) || []).includes((data.getDay() + 6) % 7);
  const presente = (dia, m) => !!dia && !(dia.i && m >= dia.i[0] && m < dia.i[1]) && dia.t.some(([a, b]) => m >= a && m < b);
  const minutosDoDia = dia => {
    if (!dia) return 0;
    let t = dia.t.reduce((s, [a, b]) => s + (b - a), 0);
    if (dia.i) t -= dia.i[1] - dia.i[0];
    return t;
  };
  function pedacos(dia) {
    const saida = [];
    dia.t.forEach(([a, b], k) => {
      if (k) saida.push({ a: dia.t[k - 1][1], b: a, pausa: true });
      if (dia.i && dia.i[0] >= a && dia.i[1] <= b) {
        saida.push({ a, b: dia.i[0] }, { a: dia.i[0], b: dia.i[1], pausa: true }, { a: dia.i[1], b });
      } else saida.push({ a, b });
    });
    return saida.filter(p => p.b > p.a);
  }

  const gruposDaLoja = () => GRUPOS.filter(g => !est.loja || String(g.loja) === est.loja);
  const visiveis = () => gruposDaLoja().filter(g => !est.ocultos.has(g.id));

  function eixo(grupos) {
    let ini = Infinity, fim = -Infinity;
    grupos.forEach(g => Object.values(g.dias).forEach(sem => Object.values(sem).forEach(d => d.t.forEach(([a, b]) => {
      ini = Math.min(ini, a); fim = Math.max(fim, b);
    }))));
    if (!isFinite(ini)) return [8 * 60, 18 * 60];
    ini = Math.max(0, Math.floor(ini / 60) * 60 - 30);
    fim = Math.ceil(fim / 60) * 60 + 30;
    return [ini, fim];
  }

  /** Cobertura do dia d: {slots: [{m, total, por: {id: n}}], ini, fim, abertura, fechamento}. */
  function cobertura(grupos, d, ini, fim) {
    const dias = grupos.map(g => [g, diaDoGrupo(g, d)]);
    const slots = [];
    for (let m = ini; m < fim; m += PASSO) {
      const meio = m + PASSO / 2;
      const por = {};
      let total = 0;
      dias.forEach(([g, dia]) => { if (presente(dia, meio)) { por[g.id] = g.pessoas; total += g.pessoas; } });
      slots.push({ m, total, por });
    }
    let abertura = Infinity, fechamento = -Infinity;
    dias.forEach(([, dia]) => dia && dia.t.forEach(([a, b]) => { abertura = Math.min(abertura, a); fechamento = Math.max(fechamento, b); }));
    return { slots, abertura, fechamento, dias };
  }

  function resumoDoDia(grupos, d, ini, fim) {
    const c = cobertura(grupos, d, ini, fim);
    const trabalham = c.dias.filter(([, dia]) => dia).reduce((s, [g]) => s + g.pessoas, 0);
    const folgam = c.dias.filter(([, dia]) => !dia);
    const abertos = c.slots.filter(s => s.m >= c.abertura && s.m < c.fechamento);
    let pico = null, vale = null;
    abertos.forEach(s => {
      if (!pico || s.total > pico.total) pico = s;
      if (!vale || s.total < vale.total) vale = s;
    });
    const faixa = alvo => {  // a faixa contínua em torno do primeiro slot com aquele total
      if (!alvo) return "";
      let a = alvo.m, b = alvo.m + PASSO;
      const i = c.slots.indexOf(alvo);
      for (let k = i + 1; k < c.slots.length && c.slots[k].total === alvo.total; k++) b = c.slots[k].m + PASSO;
      return `${hhmm(a)}–${hhmm(b)}`;
    };
    const buracos = abertos.filter(s => s.total === 0).length * PASSO;
    const pessoaHoras = c.dias.reduce((s, [g, dia]) => s + minutosDoDia(dia) * g.pessoas, 0);
    return { c, trabalham, folgam, pico, vale, faixaPico: faixa(pico), faixaVale: faixa(vale), buracos, pessoaHoras };
  }

  // ── desenho ────────────────────────────────────────────────────────────────────────────────────────
  function desenhar() {
    const todos = gruposDaLoja();
    const grupos = visiveis();
    const [ini, fim] = eixo(todos);
    const span = fim - ini;
    const pos = m => ((m - ini) / span) * 100;
    const estaSemana = +est.segunda === +segundaDe(hoje);
    const diaHoje = estaSemana ? (hoje.getDay() + 6) % 7 : -1;
    const noMes = est.modo === "mes";
    const esteMes = est.mes.getFullYear() === hoje.getFullYear() && est.mes.getMonth() === hoje.getMonth();
    mesNaTela = isoDe(est.mes).slice(0, 7);

    const titulo = noMes ? `${MESES[est.mes.getMonth()][0].toUpperCase()}${MESES[est.mes.getMonth()].slice(1)} de ${est.mes.getFullYear()}` : `${ddmm(est.segunda)} – ${ddmm(somaDias(est.segunda, 6))}`;
    const passo = noMes ? "mês" : "semana";
    let html = `<div class="eu-barra">
      <div class="eu-semana"><button type="button" data-passo="-1" aria-label="${passo} anterior"><i class="fas fa-chevron-left"></i></button>
        <b class="${noMes ? "eu-mes-nome" : ""}" aria-live="polite">${titulo}</b>
        <button type="button" data-passo="1" aria-label="próximo ${passo}"><i class="fas fa-chevron-right"></i></button></div>
      <button type="button" class="eu-hoje" data-passo="0" ${(noMes ? esteMes : estaSemana) ? "disabled" : ""}>Hoje</button>`;
    if (est.loja) {
      const vista = (modo, rotulo) => `<button type="button" data-modo="${modo}" aria-pressed="${est.modo === modo}">${rotulo}</button>`;
      html += `<div class="eu-seg ml-auto" role="group" aria-label="Período">${vista("mes", "Mês")}${vista("semana", "Semana")}${vista("dia", "Dia")}</div>
      <div class="eu-seg" role="group" aria-label="Linhas">
        <button type="button" data-por="grupos" aria-pressed="${est.por === "grupos"}">Grupos</button>
        <button type="button" data-por="pessoas" aria-pressed="${est.por === "pessoas"}">Pessoas</button></div>`;
    }
    html += `</div>`;
    if (est.loja) html += `<div class="eu-legenda">${todos.map(g => {
      const sem = g.semanas > 1 && !noMes ? `<em title="Revezamento de ${g.semanas} semanas">sem. ${semanaDoCiclo(g, est.segunda)}/${g.semanas}</em>` : "";
      return `<button type="button" class="eu-leg" data-grupo="${g.id}" style="--cor:${g.cor}" aria-pressed="${!est.ocultos.has(g.id)}"
        title="${esc(g.membros.join(", ") || "Ninguém no grupo ainda")}"><i></i>${esc(g.nome)}<small>${plural(g.pessoas, "pessoa", "pessoas")}</small>${sem}</button>`;
    }).join("")}</div>`;

    if (!grupos.length) {
      corpo.innerHTML = html + `<div class="eu-vazio"><i class="fas fa-eye-slash text-2xl mb-2 block"></i>Todos os grupos estão escondidos. Toque num grupo acima para mostrar.</div>`;
      return;
    }
    html += noMes ? desenharMes(grupos) : est.modo === "dia" ? desenharDia(grupos, ini, fim, pos, diaHoje) : desenharSemana(grupos, ini, fim, pos, diaHoje);
    corpo.innerHTML = html;
    if (est.modo === "dia") ligarMira(grupos, ini, fim);
  }

  const marcaFeriado = d => {
    const fer = feriadosDe(somaDias(est.segunda, d));
    return fer.length ? `<em class="eu-fer" title="${fer.map(nomeFeriado).join(", ")}">${fer.map(nomeFeriado).join(", ")}</em>` : "";
  };

  function linhas(grupos) {
    if (est.por === "grupos") return grupos.map(g => ({ g, rot: g.nome, sub: plural(g.pessoas, "pessoa", "pessoas") }));
    const saida = [];
    grupos.forEach(g => g.membros.forEach(nome => saida.push({ g, rot: nome, sub: g.nome })));
    return saida;
  }

  // ── mês: o calendário ──────────────────────────────────────────────────────────────────────────────
  const hCurta = m => { const t = hhmm(m); return t.endsWith(":00") ? t.slice(0, 2) : t; };
  function fichas(grupos, data) {
    const todas = [];  // sempre na mesma ordem: a linha de cada grupo não muda de lugar de um dia para o outro
    linhas(grupos).forEach(l => {
      const dia = naData(l.g, data);
      const rot = est.por === "pessoas" ? l.rot.split(/\s+/).slice(0, 2).join(" ") : (l.rot.replace(/^grupo\s+(?=\D)/i, "") || l.rot);
      if (dia) {
        const faixa = `${hCurta(dia.t[0][0])}–${hCurta(dia.t[dia.t.length - 1][1])}`;
        todas.push(`<span class="eu-ficha" style="--cor:${l.g.cor}" title="${esc(l.rot)}: ${faixa}${dia.f ? " · feriado" : ""}"><b>${esc(rot)}</b><i>${faixa}</i></span>`);
      } else {
        const motivo = folgaDeFeriado(l.g, data) ? "feriado" : "folga";
        todas.push(`<span class="eu-ficha folga" style="--cor:${l.g.cor}" title="${esc(l.rot)}: ${motivo}"><b>${esc(rot)}</b><i>${motivo}</i></span>`);
      }
    });
    const max = est.por === "pessoas" ? 8 : todas.length;
    return todas.slice(0, max).join("") + (todas.length > max ? `<span class="eu-mais">+${todas.length - max}</span>` : "");
  }
  function contagem(grupos, data) {
    let trabalham = 0, folgam = 0;
    grupos.forEach(g => { if (naData(g, data)) trabalham += g.pessoas; else folgam += g.pessoas; });
    return { trabalham, folgam };
  }
  function desenharMes(grupos) {
    const ano = est.mes.getFullYear(), mes = est.mes.getMonth();
    const ultimo = new Date(ano, mes + 1, 0);
    let html = `<div class="eu-cal${est.loja ? "" : " rede"}"><div class="eu-cal-cab" aria-hidden="true">${DIAS.map(d => `<span>${d}</span>`).join("")}</div><div class="eu-cal-grade">`;
    const doMes = [];
    for (let d = segundaDe(est.mes); d <= ultimo || (d.getDay() + 6) % 7; d = somaDias(d, 1)) {
      if (d.getMonth() !== mes) { html += `<div class="eu-cel fora" aria-hidden="true"><span class="eu-num">${d.getDate()}</span></div>`; continue; }
      const iso = isoDe(d), fer = feriadosDe(d), c = contagem(grupos, d);
      fer.forEach(f => doMes.push([d, f]));
      const nomes = fer.map(nomeFeriado).join(", ");
      const miolo = est.loja ? fichas(grupos, d)
        : `<span class="eu-conta"><b>${c.trabalham}</b><span> trabalham</span></span><span class="eu-conta folga"><b>${c.folgam}</b><span> folgam</span></span>`;
      html += `<button type="button" class="eu-cel${fer.length ? " feriado" : ""}${+d === +hoje ? " hoje" : ""}${iso === est.detalhe ? " aberto" : ""}" data-data="${iso}"
        aria-label="${DIAS_LONGOS[(d.getDay() + 6) % 7]}, ${ddmm(d)}${nomes ? `, feriado: ${nomes}` : ""}: ${c.trabalham} trabalham, ${c.folgam} folgam">
        <span class="eu-num">${d.getDate()}</span>${fer.length ? `<span class="eu-cal-fer" title="${nomes}">${nomes}</span>` : ""}${miolo}</button>`;
    }
    html += `</div></div>`;
    const lista = doMes.map(([d, f]) => `<span><b>${ddmm(d)}</b> ${nomeFeriado(f)}</span>`).join("");
    html += `<p class="eu-cal-pe"><i class="fas fa-star" aria-hidden="true"></i>${lista ? `Feriados do mês: ${lista}` : "Nenhum feriado nacional ou estadual neste mês."}</p>`;
    if (!est.loja && est.detalhe) html += detalheDaRede(grupos, dataDe(est.detalhe));
    return html;
  }
  function detalheDaRede(grupos, data) {
    const itens = lojas.map(([id, nome]) => {
      const c = contagem(grupos.filter(g => String(g.loja) === id), data);
      return `<a href="?loja=${id}&mes=${isoDe(data).slice(0, 7)}" class="${c.trabalham ? "" : "vazia"}"><b>${esc(curto(nome))}</b><span>${c.trabalham} ${c.trabalham === 1 ? "trabalha" : "trabalham"} · ${c.folgam} ${c.folgam === 1 ? "folga" : "folgam"}</span></a>`;
    }).join("");
    return `<div class="eu-rede" data-eu-rede><p><strong>${DIAS_LONGOS[(data.getDay() + 6) % 7]}, ${ddmm(data)}</strong> loja por loja. Toque numa loja para abrir o calendário dela.</p><div>${itens}</div></div>`;
  }

  function desenharDia(grupos, ini, fim, pos, diaHoje) {
    const data = somaDias(est.segunda, est.dia);
    const r = resumoDoDia(grupos, est.dia, ini, fim);
    // abas dos dias, com quantas pessoas trabalham em cada um
    let html = `<div class="eu-dias" role="tablist" aria-label="Dia da semana">${DIAS.map((nome, d) => {
      const n = grupos.reduce((s, g) => s + (diaDoGrupo(g, d) ? g.pessoas : 0), 0);
      return `<button type="button" role="tab" data-dia="${d}" aria-pressed="${d === est.dia}" class="${d === diaHoje ? "hoje" : ""}">
        <b>${nome} ${ddmm(somaDias(est.segunda, d))}</b>${marcaFeriado(d)}<small>${n ? `${n}<span class="eu-palavra"> ${n === 1 ? "pessoa" : "pessoas"}</span>` : "—"}</small></button>`;
    }).join("")}</div>`;

    const aberto = isFinite(r.c.abertura);
    const kpis = [
      ["Trabalham", plural(r.trabalham, "pessoa", "pessoas"), r.folgam.length ? `folga: ${r.folgam.map(([g]) => g.nome).join(", ")}` : "ninguém de folga", ""],
      ["Loja com gente", aberto ? `${hhmm(r.c.abertura)}–${hhmm(r.c.fechamento)}` : "—", aberto ? `${horas(r.pessoaHoras)} de trabalho somadas` : "todos de folga", ""],
      ["Pico", r.pico ? plural(r.pico.total, "pessoa", "pessoas") : "—", r.faixaPico, "ok"],
      ["Menor cobertura", r.vale ? plural(r.vale.total, "pessoa", "pessoas") : "—", r.faixaVale,
        r.vale && r.vale.total === 0 ? "ruim" : (r.vale && r.vale.total === 1 ? "atencao" : "")],
    ];
    if (r.buracos) kpis.push(["Loja sem ninguém", horas(r.buracos), "no horário em que a loja tem gente", "ruim"]);
    html += `<div class="eu-kpis">${kpis.map(([rot, v, sub, cls]) => `<div class="eu-kpi ${cls}"><span>${rot}</span><b>${esc(v)}</b><small title="${esc(sub)}">${esc(sub)}</small></div>`).join("")}</div>`;

    const hTick = 100 / ((fim - ini) / 60);
    html += `<div class="eu-rolagem overflow-x-auto"><div class="eu-tempo ${est.por}" data-eu-tempo style="--h:${hTick}%">`;
    let ticks = "";
    for (let m = Math.ceil(ini / 60) * 60; m <= fim; m += 60) ticks += `<span class="eu-tick" style="left:${pos(m)}%">${hhmm(m).slice(0, 2)}h</span>`;
    html += `<div class="eu-linha eu-eixo"><div class="eu-rotulo"><span class="text-[11px] text-gray-400 font-semibold">${DIAS_LONGOS[est.dia]}, ${ddmm(data)}</span></div><div class="eu-trilho" data-eu-eixo>${ticks}</div></div>`;
    const ls = linhas(grupos);
    if (!ls.length) html += `<div class="eu-vazio">Nenhuma pessoa nos grupos visíveis.</div>`;
    ls.forEach((l, k) => {
      const dia = diaDoGrupo(l.g, est.dia);
      let barras = "";
      if (!dia) barras = `<div class="eu-folga">folga</div>`;
      else pedacos(dia).forEach(p => {
        const larg = pos(p.b) - pos(p.a);
        const txt = !p.pausa && larg > 11.5 ? `<span>${hhmm(p.a)}–${hhmm(p.b)}</span>` : "";
        barras += `<div class="eu-bloco${p.pausa ? " pausa" : ""}" style="--cor:${l.g.cor};--i:${k};left:${pos(p.a)}%;width:${larg}%"
          title="${esc(l.rot)} · ${p.pausa ? "intervalo" : "trabalhando"} ${hhmm(p.a)}–${hhmm(p.b)}">${txt}</div>`;
      });
      const fer = dia && dia.f ? ' <em class="eu-fer">feriado</em>' : "";
      html += `<div class="eu-linha"><div class="eu-rotulo" style="--cor:${l.g.cor}"><i></i><span title="${esc(l.rot)}">${esc(l.rot)}</span><small>${esc(est.por === "grupos" ? l.sub : "")}${fer}</small></div><div class="eu-trilho">${barras}</div></div>`;
    });
    html += `<div class="eu-linha eu-grafico"><div class="eu-rotulo"><b>Na loja</b><small>pessoas a cada 5 min</small><small>escala até ${maxDaSemana(grupos, ini, fim)}</small></div><div class="eu-trilho">${grafico(grupos, r.c, ini, fim, pos)}</div></div>`;
    if (diaHoje === est.dia) {
      const agora = new Date();
      const m = agora.getHours() * 60 + agora.getMinutes();
      if (m >= ini && m <= fim) html += `<div class="eu-agora" data-eu-agora="${m}"></div>`;
    }
    html += `<div class="eu-mira" hidden></div><div class="eu-dica" hidden></div></div></div>`;
    html += frase(r, data);
    return html;
  }

  const maxDaSemana = (grupos, ini, fim) => Math.max(1, ...DIAS.map((_, d) => Math.max(0, ...cobertura(grupos, d, ini, fim).slots.map(s => s.total))));

  function grafico(grupos, c, ini, fim, pos) {
    const maxSemana = maxDaSemana(grupos, ini, fim);
    const H = 100;
    const y = v => H - (v / maxSemana) * (H - 8);
    let svg = `<svg viewBox="0 0 100 ${H}" preserveAspectRatio="none" aria-label="Pessoas na loja ao longo do dia">`;
    // faixas de alerta: loja com gente mas ninguém (vermelho) ou uma pessoa só (amarelo)
    c.slots.forEach(s => {
      if (s.m < c.abertura || s.m >= c.fechamento) return;
      if (s.total === 0) svg += `<rect class="eu-buraco" x="${pos(s.m)}" y="0" width="${pos(s.m + PASSO) - pos(s.m)}" height="${H}"/>`;
      else if (s.total === 1) svg += `<rect class="eu-um" x="${pos(s.m)}" y="0" width="${pos(s.m + PASSO) - pos(s.m)}" height="${H}"/>`;
    });
    for (let v = 1; v <= maxSemana; v++) {
      if (maxSemana > 8 && v % Math.ceil(maxSemana / 4)) continue;
      svg += `<line x1="0" x2="100" y1="${y(v)}" y2="${y(v)}" stroke="currentColor" stroke-opacity=".08" vector-effect="non-scaling-stroke"/>`;
    }
    // áreas empilhadas por grupo, em degraus de 5 min
    const base = c.slots.map(() => 0);
    grupos.filter(g => g.pessoas).forEach((g, k) => {
      const topo = c.slots.map((s, i) => base[i] + (s.por[g.id] || 0));
      if (topo.every((v, i) => v === base[i])) return;
      let d = "";
      c.slots.forEach((s, i) => { d += `${i ? "L" : "M"}${pos(s.m)},${y(topo[i])}L${pos(s.m + PASSO)},${y(topo[i])}`; });
      for (let i = c.slots.length - 1; i >= 0; i--) d += `L${pos(c.slots[i].m + PASSO)},${y(base[i])}L${pos(c.slots[i].m)},${y(base[i])}`;
      svg += `<path class="eu-area" style="animation-delay:${k * 60}ms" d="${d}Z" fill="${g.cor}" fill-opacity=".85"/>`;
      topo.forEach((v, i) => { base[i] = v; });
    });
    let contorno = "";
    c.slots.forEach((s, i) => { contorno += `${i ? "L" : "M"}${pos(s.m)},${y(base[i])}L${pos(s.m + PASSO)},${y(base[i])}`; });
    svg += `<path d="${contorno}" fill="none" stroke="#0F172A" stroke-opacity=".55" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`;
    return svg + "</svg>";
  }

  function frase(r, data) {
    if (!isFinite(r.c.abertura)) return `<p class="eu-resumo"><strong>${DIAS_LONGOS[est.dia]}, ${ddmm(data)}:</strong> todos os grupos visíveis estão de folga.</p>`;
    let t = `<strong>${DIAS_LONGOS[est.dia][0].toUpperCase() + DIAS_LONGOS[est.dia].slice(1)}, ${ddmm(data)}:</strong> ${plural(r.trabalham, "pessoa trabalha", "pessoas trabalham")}`;
    if (r.folgam.length) t += ` e ${r.folgam.map(([g]) => `${esc(g.nome)} (${plural(g.pessoas, "pessoa", "pessoas")})`).join(", ")} ${r.folgam.length === 1 ? "folga" : "folgam"}`;
    t += `. A loja tem gente das ${hhmm(r.c.abertura)} às ${hhmm(r.c.fechamento)}`;
    if (r.pico) t += `; o pico é de ${plural(r.pico.total, "pessoa", "pessoas")} (${r.faixaPico})`;
    if (r.vale && r.vale.total < (r.pico ? r.pico.total : 0)) t += ` e o momento mais vazio tem ${plural(r.vale.total, "pessoa", "pessoas")} (${r.faixaVale})`;
    t += ".";
    if (r.buracos) t += ` <span class="text-red-700 font-semibold">Atenção: ${horas(r.buracos)} com a loja sem ninguém.</span>`;
    return `<p class="eu-resumo">${t}</p>`;
  }

  function desenharSemana(grupos, ini, fim, pos, diaHoje) {
    let html = `<div class="eu-rolagem overflow-x-auto"><div class="eu-sem ${est.por}"><div></div>`;
    DIAS.forEach((nome, d) => {
      const c = cobertura(grupos, d, ini, fim);
      const n = grupos.reduce((s, g) => s + (diaDoGrupo(g, d) ? g.pessoas : 0), 0);
      const max = Math.max(1, ...c.slots.map(s => s.total));
      let linha = "";
      c.slots.forEach((s, i) => { linha += `${i ? "L" : "M"}${pos(s.m)},${30 - (s.total / max) * 26}L${pos(s.m + PASSO)},${30 - (s.total / max) * 26}`; });
      html += `<button type="button" class="eu-sem-cab ${d === diaHoje ? "hoje" : ""}" data-abrir-dia="${d}" title="Abrir o dia">
        <b>${nome} ${ddmm(somaDias(est.segunda, d))}</b>${marcaFeriado(d)}<small>${n ? plural(n, "pessoa", "pessoas") : "ninguém"}</small>
        <svg viewBox="0 0 100 32" preserveAspectRatio="none"><path d="${linha}L100,32L0,32Z" fill="#0891B2" fill-opacity=".15"/><path d="${linha}" fill="none" stroke="#0891B2" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg></button>`;
    });
    linhas(grupos).forEach((l, k) => {
      html += `<div class="eu-sem-rot" style="--cor:${l.g.cor}"><i></i><span title="${esc(l.rot)}">${esc(l.rot)}</span></div>`;
      DIAS.forEach((_, d) => {
        const dia = diaDoGrupo(l.g, d);
        if (!dia) { html += `<div class="eu-sem-cel folga" style="--i:${k * 7 + d}">folga</div>`; return; }
        const a = dia.t[0][0], b = dia.t[dia.t.length - 1][1];
        const mini = pedacos(dia).filter(p => !p.pausa).map(p => `<i style="left:${pos(p.a)}%;width:${pos(p.b) - pos(p.a)}%"></i>`).join("");
        html += `<div class="eu-sem-cel" style="--cor:${l.g.cor};--i:${k * 7 + d}" title="${esc(l.rot)}: ${pedacos(dia).map(p => `${p.pausa ? "intervalo " : ""}${hhmm(p.a)}–${hhmm(p.b)}`).join(" · ")}">
          <b>${hhmm(a)}–${hhmm(b)}</b><small>${horas(minutosDoDia(dia))}${dia.f ? ' · <em class="eu-fer">feriado</em>' : ""}</small><div class="eu-mini">${mini}</div></div>`;
      });
    });
    return html + `</div></div><p class="text-[11px] text-gray-400 mt-2">Toque num dia para abrir a linha do tempo dele.</p>`;
  }

  // mira: quem está na loja no minuto apontado (mouse ou dedo)
  function ligarMira(grupos, ini, fim) {
    const tempo = corpo.querySelector("[data-eu-tempo]");
    const eixoEl = corpo.querySelector("[data-eu-eixo]");
    if (!tempo || !eixoEl) return;
    const mira = tempo.querySelector(".eu-mira");
    const dica = tempo.querySelector(".eu-dica");
    const agoraEl = tempo.querySelector("[data-eu-agora]");
    const caixa = () => [tempo.getBoundingClientRect(), eixoEl.getBoundingClientRect()];
    if (agoraEl) {
      const [rt, re] = caixa();
      agoraEl.style.left = `${re.left - rt.left + ((+agoraEl.dataset.euAgora - ini) / (fim - ini)) * re.width}px`;
    }
    const dias = grupos.map(g => [g, diaDoGrupo(g, est.dia)]);
    function mover(x) {
      const [rt, re] = caixa();
      const frac = (x - re.left) / re.width;
      if (frac < 0 || frac > 1) { esconder(); return; }
      const m = Math.round((ini + frac * (fim - ini)) / PASSO) * PASSO;
      const px = re.left - rt.left + ((m - ini) / (fim - ini)) * re.width;
      mira.hidden = false;
      mira.style.left = `${px}px`;
      let total = 0;
      const itens = dias.map(([g, dia]) => {
        const esta = presente(dia, m + 0.5);
        if (esta) total += g.pessoas;
        const noTurno = dia && m >= dia.t[0][0] && m < dia.t[dia.t.length - 1][1];
        const situ = !dia ? "folga" : (esta ? plural(g.pessoas, "pessoa", "pessoas") : (noTurno ? "intervalo" : "fora do horário"));
        return `<li class="${esta ? "" : "fora"}" style="--cor:${g.cor}"><i></i>${esc(g.nome)}<em>${situ}</em></li>`;
      }).join("");
      dica.innerHTML = `<b>${hhmm(m)}</b> · ${plural(total, "pessoa", "pessoas")} na loja<ul>${itens}</ul>`;
      dica.hidden = false;
      const largura = dica.offsetWidth;
      let esquerda = px + 12;
      if (esquerda + largura > rt.width) esquerda = px - largura - 12;
      dica.style.left = `${Math.max(0, esquerda)}px`;
      dica.style.top = "1.6rem";
    }
    function esconder() { mira.hidden = true; dica.hidden = true; }
    tempo.addEventListener("mousemove", e => mover(e.clientX));
    tempo.addEventListener("mouseleave", esconder);
    tempo.addEventListener("touchstart", e => mover(e.touches[0].clientX), { passive: true });
    tempo.addEventListener("touchmove", e => mover(e.touches[0].clientX), { passive: true });
    tempo.addEventListener("touchend", () => setTimeout(esconder, 1800));
  }

  // ── interação ──────────────────────────────────────────────────────────────────────────────────────
  corpo.addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b || !corpo.contains(b)) return;
    if (b.dataset.passo !== undefined) {
      const passo = +b.dataset.passo;
      if (est.modo === "mes") {
        est.mes = passo ? new Date(est.mes.getFullYear(), est.mes.getMonth() + passo, 1) : new Date(hoje.getFullYear(), hoje.getMonth(), 1);
        est.detalhe = "";
      } else {
        est.segunda = passo ? somaDias(est.segunda, 7 * passo) : segundaDe(hoje);
        if (!passo) est.dia = (hoje.getDay() + 6) % 7;
      }
    } else if (b.dataset.data) {
      if (est.loja) { const d = dataDe(b.dataset.data); est.segunda = segundaDe(d); est.dia = (d.getDay() + 6) % 7; est.modo = "dia"; }
      else est.detalhe = est.detalhe === b.dataset.data ? "" : b.dataset.data;
    } else if (b.dataset.modo) {
      const antes = est.modo;
      est.modo = b.dataset.modo;
      // a data acompanha a troca de vista: do mês para a 1ª semana dele, e da semana de volta ao mês dela
      if (antes === "mes" && est.modo !== "mes") {
        const mesmo = est.mes.getFullYear() === hoje.getFullYear() && est.mes.getMonth() === hoje.getMonth();
        const base = mesmo ? hoje : est.mes;
        est.segunda = segundaDe(base); est.dia = (base.getDay() + 6) % 7;
      } else if (antes !== "mes" && est.modo === "mes") {
        const d = somaDias(est.segunda, est.dia);
        est.mes = new Date(d.getFullYear(), d.getMonth(), 1);
      }
    }
    else if (b.dataset.por) est.por = b.dataset.por;
    else if (b.dataset.grupo) {
      const id = +b.dataset.grupo;
      est.ocultos.has(id) ? est.ocultos.delete(id) : est.ocultos.add(id);
    } else if (b.dataset.dia !== undefined) est.dia = +b.dataset.dia;
    else if (b.dataset.abrirDia !== undefined) { est.dia = +b.dataset.abrirDia; est.modo = "dia"; }
    else return;
    desenhar();
  });
  document.addEventListener("keydown", e => {  // ← → trocam o dia quando a linha do tempo está à vista
    if (est.modo !== "dia" || /input|textarea|select/i.test((e.target.tagName || "")) || !raiz.matches(":hover")) return;
    if (e.key === "ArrowRight") { est.dia = (est.dia + 1) % 7; desenhar(); }
    if (e.key === "ArrowLeft") { est.dia = (est.dia + 6) % 7; desenhar(); }
  });
  let largura = window.innerWidth;
  window.addEventListener("resize", () => { if (Math.abs(window.innerWidth - largura) > 40) { largura = window.innerWidth; desenhar(); } });
  setInterval(() => {  // a linha "agora" anda sem redesenhar (as barras não reanimam)
    const el = corpo.querySelector("[data-eu-agora]");
    const eixoEl = corpo.querySelector("[data-eu-eixo]");
    const tempo = corpo.querySelector("[data-eu-tempo]");
    if (!el || !eixoEl || !tempo || document.hidden) return;
    const agora = new Date();
    const m = agora.getHours() * 60 + agora.getMinutes();
    const [ini, fim] = eixo(gruposDaLoja());
    const rt = tempo.getBoundingClientRect(), re = eixoEl.getBoundingClientRect();
    el.style.left = `${re.left - rt.left + ((m - ini) / (fim - ini)) * re.width}px`;
  }, 60000);
  desenhar();
})();
