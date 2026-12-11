/* /ponto/escala/grupos/: escala unida dos grupos da loja (11/12/2026).
 *
 * Os dados vêm do servidor em <script id="euDados"> (tangerino.modelos_escala.dados_visao_unida): horários em
 * minutos do dia, por semana do revezamento. Aqui só se desenha: linha do tempo do dia, cobertura (quantas
 * pessoas na loja a cada 5 min, empilhada por grupo), semana inteira e a mira com quem está na loja.
 * Também filtra os cartões de "Lojas sem escala".
 */
(() => {
  "use strict";

  // ── filtro das lojas sem escala ────────────────────────────────────────────────────────────────────
  document.querySelectorAll("[data-se-filtro]").forEach(botao => {
    botao.addEventListener("click", () => {
      const qual = botao.dataset.seFiltro;
      document.querySelectorAll("[data-se-filtro]").forEach(b => b.classList.toggle("ativo", b === botao));
      document.querySelectorAll("[data-lojas-sem-escala] .se-loja").forEach(c => {
        c.hidden = qual !== "todas" && c.dataset.situacao !== qual;
      });
    });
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
  const inicial = lojas.some(([id]) => id === raiz.dataset.loja) ? raiz.dataset.loja : lojas[0][0];
  const est = { loja: inicial, segunda: segundaDe(hoje), dia: (hoje.getDay() + 6) % 7, modo: "dia", por: "grupos", ocultos: new Set() };

  // ── regras ─────────────────────────────────────────────────────────────────────────────────────────
  function semanaDoCiclo(g, segunda) {
    if (g.semanas <= 1) return 1;
    const semanas = Math.floor(Math.round((segunda - dataDe(g.ciclo)) / DIA_MS) / 7);
    return ((semanas % g.semanas) + g.semanas) % g.semanas + 1;
  }
  const diaDoGrupo = (g, d) => ((g.dias[String(semanaDoCiclo(g, est.segunda))] || {})[String(d)]) || null;  // null = folga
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

  const gruposDaLoja = () => GRUPOS.filter(g => String(g.loja) === est.loja);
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
    const temRevezamento = todos.some(g => g.semanas > 1);

    let html = "";
    if (lojas.length > 1) {
      html += `<div class="eu-lojas" role="group" aria-label="Loja">${lojas.map(([id, nome]) => {
        const n = GRUPOS.filter(g => String(g.loja) === id).length;
        return `<button type="button" data-loja="${id}" aria-pressed="${id === est.loja}">${esc(curto(nome))}<small>${n}</small></button>`;
      }).join("")}</div>`;
    }
    const fimSemana = somaDias(est.segunda, 6);
    html += `<div class="eu-barra">
      <div class="eu-semana"><button type="button" data-semana="-1" aria-label="Semana anterior"><i class="fas fa-chevron-left"></i></button>
        <b>${ddmm(est.segunda)} – ${ddmm(fimSemana)}</b>
        <button type="button" data-semana="1" aria-label="Próxima semana"><i class="fas fa-chevron-right"></i></button></div>
      <button type="button" class="eu-hoje" data-semana="0" ${estaSemana ? "disabled" : ""}>Esta semana</button>
      <div class="eu-seg ml-auto" role="group" aria-label="Período">
        <button type="button" data-modo="dia" aria-pressed="${est.modo === "dia"}"><i class="fas fa-clock mr-1"></i>Dia</button>
        <button type="button" data-modo="semana" aria-pressed="${est.modo === "semana"}"><i class="fas fa-calendar-week mr-1"></i>Semana</button></div>
      <div class="eu-seg" role="group" aria-label="Linhas">
        <button type="button" data-por="grupos" aria-pressed="${est.por === "grupos"}">Grupos</button>
        <button type="button" data-por="pessoas" aria-pressed="${est.por === "pessoas"}">Pessoas</button></div>
    </div>`;
    html += `<div class="eu-legenda">${todos.map(g => {
      const sem = g.semanas > 1 ? `<em title="Revezamento de ${g.semanas} semanas">sem. ${semanaDoCiclo(g, est.segunda)}/${g.semanas}</em>` : "";
      return `<button type="button" class="eu-leg" data-grupo="${g.id}" style="--cor:${g.cor}" aria-pressed="${!est.ocultos.has(g.id)}"
        title="${esc(g.membros.join(", ") || "Ninguém no grupo ainda")}"><i></i>${esc(g.nome)}<small>${plural(g.pessoas, "pessoa", "pessoas")} · ${horas(g.horas * 60)}</small>${sem}</button>`;
    }).join("")}</div>`;
    if (temRevezamento) html += `<p class="text-[11px] text-violet-700 mt-1"><i class="fas fa-arrows-rotate mr-1"></i>Tem grupo em revezamento: troque de semana para ver as outras.</p>`;

    if (!grupos.length) {
      corpo.innerHTML = html + `<div class="eu-vazio"><i class="fas fa-eye-slash text-2xl mb-2 block"></i>Todos os grupos estão escondidos. Toque num grupo acima para mostrar.</div>`;
      return;
    }
    html += est.modo === "dia" ? desenharDia(grupos, ini, fim, pos, diaHoje) : desenharSemana(grupos, ini, fim, pos, diaHoje);
    corpo.innerHTML = html;
    if (est.modo === "dia") ligarMira(grupos, ini, fim);
  }

  function linhas(grupos) {
    if (est.por === "grupos") return grupos.map(g => ({ g, rot: g.nome, sub: plural(g.pessoas, "pessoa", "pessoas") }));
    const saida = [];
    grupos.forEach(g => g.membros.forEach(nome => saida.push({ g, rot: nome, sub: g.nome })));
    return saida;
  }

  function desenharDia(grupos, ini, fim, pos, diaHoje) {
    const data = somaDias(est.segunda, est.dia);
    const r = resumoDoDia(grupos, est.dia, ini, fim);
    // abas dos dias, com quantas pessoas trabalham em cada um
    let html = `<div class="eu-dias" role="tablist" aria-label="Dia da semana">${DIAS.map((nome, d) => {
      const n = grupos.reduce((s, g) => s + (diaDoGrupo(g, d) ? g.pessoas : 0), 0);
      return `<button type="button" role="tab" data-dia="${d}" aria-pressed="${d === est.dia}" class="${d === diaHoje ? "hoje" : ""}">
        <b>${nome} ${ddmm(somaDias(est.segunda, d))}</b><small>${n ? `${n}<span class="eu-palavra"> ${n === 1 ? "pessoa" : "pessoas"}</span>` : "—"}</small></button>`;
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
        <b>${nome} ${ddmm(somaDias(est.segunda, d))}</b><small>${n ? plural(n, "pessoa", "pessoas") : "ninguém"}</small>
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
    if (b.dataset.loja) { est.loja = b.dataset.loja; est.ocultos.clear(); }
    else if (b.dataset.semana !== undefined) {
      const passo = +b.dataset.semana;
      est.segunda = passo ? somaDias(est.segunda, 7 * passo) : segundaDe(hoje);
      if (!passo) est.dia = (hoje.getDay() + 6) % 7;
    } else if (b.dataset.modo) est.modo = b.dataset.modo;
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
