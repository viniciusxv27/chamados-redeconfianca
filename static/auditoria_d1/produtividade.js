/* Auditoria D-1 · Produtividade: lê /auditoria-d1/api/produtividade e desenha os números, gráficos e tabelas. */
(function () {
  'use strict';
  const app = document.getElementById('pdApp');
  if (!app) return;
  const $ = (id) => document.getElementById(id);
  const form = $('pdFiltros'), corpo = $('pdCorpo'), estado = $('pdEstado'), dica = $('pdDica');
  const SEMANA = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
  const LINHAS_CALOR = 14, LINHAS_DETALHE = 20;
  let pedido = 0, dados = null, calorTodo = false, detalheTodo = false;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (n) => Number(n || 0).toLocaleString('pt-BR');
  const iso = (d) => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  const ler = (s) => new Date(s + 'T12:00:00');
  const dia = (s) => s.slice(8, 10) + '/' + s.slice(5, 7);
  const diaSemana = (s) => SEMANA[ler(s).getDay()];
  const tempo = (m) => (m >= 60 ? Math.floor(m / 60) + 'h' + (m % 60 ? String(m % 60).padStart(2, '0') : '') : m + ' min');
  const plural = (n, um, varios) => num(n) + ' ' + (n === 1 ? um : varios);

  // ── Período ────────────────────────────────────────────────────────────
  function doPeriodo(qual) {
    const hoje = ler(app.dataset.hoje);
    if (qual === 'hoje') return [hoje, hoje];
    if (qual === '7') { const d = new Date(hoje); d.setDate(d.getDate() - 6); return [d, hoje]; }
    if (qual === 'passado') return [new Date(hoje.getFullYear(), hoje.getMonth() - 1, 1, 12), new Date(hoje.getFullYear(), hoje.getMonth(), 0, 12)];
    return [new Date(hoje.getFullYear(), hoje.getMonth(), 1, 12), hoje];
  }
  function marcarAtalho() {
    form.querySelectorAll('[data-periodo]').forEach((b) => {
      const p = doPeriodo(b.dataset.periodo);
      b.setAttribute('aria-pressed', String(iso(p[0]) === form.de.value && iso(p[1]) === form.ate.value));
    });
  }
  function definir(qual) {
    const p = doPeriodo(qual);
    form.de.value = iso(p[0]); form.ate.value = iso(p[1]);
  }

  // ── Gráfico de barras (uma série, uma cor) ─────────────────────────────
  function teto(maximo) {
    if (maximo <= 4) return 4;
    const base = Math.pow(10, Math.floor(Math.log10(maximo)));
    return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map((m) => m * base).find((v) => v >= maximo && v % 2 === 0) || base * 10;
  }
  function barras(alvo, itens, descricao) {
    const L = Math.max(300, alvo.clientWidth), A = 200, esq = 34, base = A - 22, alto = 16;
    const maximo = Math.max(0, ...itens.map((i) => i.valor)), topo = teto(maximo);
    const passo = (L - esq) / itens.length, larg = Math.max(2, Math.min(34, passo - 2));
    const y = (v) => base - (v / topo) * (base - alto);
    let s = '';
    [0, topo / 2, topo].forEach((v) => { s += `<line class="grade" x1="${esq}" x2="${L}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 6}" y="${y(v) + 4}" text-anchor="end">${num(v)}</text>`; });
    const cada = Math.ceil(itens.length / Math.max(1, Math.floor((L - esq) / 40)));
    let marcou = false;
    itens.forEach((it, i) => {
      const x = esq + i * passo, cx = x + passo / 2, h = base - y(it.valor);
      s += `<rect class="alvo" x="${x}" y="${alto - 12}" width="${passo}" height="${base - alto + 12}" tabindex="0" role="img" aria-label="${esc(it.nome + ': ' + it.texto)}" data-i="${i}"/>`;
      if (h > 0) {
        const r = Math.min(4, larg / 2, h), x0 = cx - larg / 2;
        s += `<path class="barra" pointer-events="none" d="M${x0} ${base}v${-(h - r)}q0 ${-r} ${r} ${-r}h${larg - 2 * r}q${r} 0 ${r} ${r}v${h - r}z"/>`;
      }
      if (maximo && it.valor === maximo && !marcou) { marcou = true; s += `<text class="rotulo" pointer-events="none" x="${cx}" y="${y(it.valor) - 5}" text-anchor="middle">${num(it.valor)}</text>`; }
      if (i % cada === 0) s += `<text pointer-events="none" x="${cx}" y="${A - 5}" text-anchor="middle">${esc(it.eixo)}</text>`;
    });
    alvo.innerHTML = `<svg viewBox="0 0 ${L} ${A}" role="group" aria-label="${esc(descricao)}">${s}</svg>`;
    alvo.querySelectorAll('.alvo').forEach((r) => {
      const it = itens[+r.dataset.i];
      const mostrar = () => {
        dica.innerHTML = `<b>${esc(it.texto)}</b>${esc(it.nome)}`;
        dica.hidden = false;
        const q = r.getBoundingClientRect(), d = dica.getBoundingClientRect();
        dica.style.left = Math.max(8, Math.min(window.innerWidth - d.width - 8, q.left + q.width / 2 - d.width / 2)) + 'px';
        dica.style.top = Math.max(8, q.top - d.height - 4) + 'px';
      };
      r.addEventListener('pointerenter', mostrar);
      r.addEventListener('focus', mostrar);
      r.addEventListener('pointerleave', () => { dica.hidden = true; });
      r.addEventListener('blur', () => { dica.hidden = true; });
    });
  }

  function graficos() {
    // Período comprido junta por semana: barra de 2px não se lê.
    const semanal = dados.dias.length > 62;
    let itens = [];
    if (semanal) {
      for (let i = 0; i < dados.dias.length; i += 7) {
        const p = dados.dias.slice(i, i + 7), v = p.reduce((a, d) => a + d.vendas, 0);
        itens.push({ valor: v, eixo: dia(p[0].data), nome: dia(p[0].data) + ' a ' + dia(p[p.length - 1].data), texto: plural(v, 'venda', 'vendas') });
      }
    } else {
      itens = dados.dias.map((d) => ({ valor: d.vendas, eixo: dia(d.data), nome: diaSemana(d.data) + ', ' + dia(d.data), texto: plural(d.vendas, 'venda', 'vendas') }));
    }
    $('pdTituloDias').textContent = 'Vendas auditadas por ' + (semanal ? 'semana' : 'dia');
    barras($('pdDias'), itens, 'Vendas auditadas por ' + (semanal ? 'semana' : 'dia'));
    const f = faixaDeHoras();
    barras($('pdHoras'), f.map((h) => ({
      valor: dados.horas[h], eixo: h + 'h', nome: 'das ' + h + 'h às ' + (h + 1) + 'h' + (dados.total.dias > 1 ? ' · ' + (dados.horas[h] / dados.total.dias).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' por dia trabalhado' : ''),
      texto: plural(dados.horas[h], 'venda', 'vendas'),
    })), 'Vendas auditadas por hora do dia');
  }
  function faixaDeHoras() {
    const usadas = dados.horas.map((v, h) => (v ? h : -1)).filter((h) => h >= 0);
    const a = Math.min(8, ...usadas), b = Math.max(18, ...usadas);
    return Array.from({ length: b - a + 1 }, (_, i) => a + i);
  }

  // ── Números e tabelas ──────────────────────────────────────────────────
  function numeros() {
    const t = dados.total;
    const item = (rotulo, valor, nota) => `<div class="pd-numero"><span>${rotulo}</span><b>${valor}</b><small>${nota}</small></div>`;
    $('pdNumeros').innerHTML =
      item('Vendas auditadas', num(t.vendas), plural(t.servicos, 'serviço', 'serviços') + (t.divergencias ? ', ' + plural(t.divergencias, 'com divergência', 'com divergência') : ''))
      + item('Média por dia', num(t.media_dia), 'em ' + plural(t.dias, 'dia com auditoria', 'dias com auditoria'))
      + item('Ritmo', t.ritmo == null ? '—' : num(t.ritmo) + '<span style="display:inline;font-size:15px;font-weight:600"> /hora</span>', 'vendas por hora auditando')
      + item('Tempo auditando', tempo(t.minutos), 'sem as pausas de mais de 30 min')
      + item('Melhor dia', t.melhor ? num(t.melhor.vendas) : '—', t.melhor ? diaSemana(t.melhor.data) + ', ' + dia(t.melhor.data) : 'sem auditoria');
  }
  function pessoas() {
    const total = dados.total.vendas || 1;
    $('pdPessoas').innerHTML = '<thead><tr><th>Pessoa</th><th>Vendas</th><th>Serviços</th><th>Divergências</th><th>Dias</th><th>Média/dia</th><th>Vendas/hora</th><th>Tempo auditando</th><th>Melhor dia</th><th>Contestações</th><th>Reaberturas</th></tr></thead><tbody>'
      + dados.usuarios.map((u) => `<tr><td><button type="button" class="pd-nome" data-nome="${esc(u.usuario)}" title="Ver só esta pessoa">${esc(u.usuario)}</button><span class="pd-parte" title="${Math.round(u.vendas * 100 / total)}% das vendas do período"><i style="width:${u.vendas * 100 / total}%"></i></span></td>`
        + `<td><strong>${num(u.vendas)}</strong></td><td>${num(u.servicos)}</td><td>${num(u.divergencias)}</td><td>${num(u.dias)}</td><td>${num(u.media_dia)}</td><td>${u.ritmo == null ? '—' : num(u.ritmo)}</td><td>${tempo(u.minutos)}</td>`
        + `<td>${u.melhor ? num(u.melhor.vendas) + ' em ' + dia(u.melhor.data) : '—'}</td><td>${num(u.contestacoes)}</td><td>${num(u.reaberturas)}</td></tr>`).join('') + '</tbody>';
  }
  function calor() {
    const f = faixaDeHoras(), comVenda = dados.dias.filter((d) => d.horas).reverse();
    const maximo = Math.max(1, ...comVenda.flatMap((d) => d.horas)), lista = calorTodo ? comVenda : comVenda.slice(0, LINHAS_CALOR);
    $('pdCalor').innerHTML = '<thead><tr><th>Dia</th>' + f.map((h) => `<th>${h}h</th>`).join('') + '<th>Total</th></tr></thead><tbody>'
      + lista.map((d) => `<tr><th scope="row">${dia(d.data)} ${diaSemana(d.data)}</th>` + f.map((h) => {
        const v = d.horas[h];
        if (!v) return '<td></td>';
        const p = Math.round(14 + 76 * v / maximo);
        return `<td style="background:color-mix(in srgb, var(--roxo) ${p}%, var(--card));${p > 52 ? 'color:var(--card)' : ''}">${num(v)}</td>`;
      }).join('') + `<td class="total">${num(d.vendas)}</td></tr>`).join('') + '</tbody>';
    mais($('pdCalorMais'), comVenda.length, LINHAS_CALOR, calorTodo, 'dias');
  }
  function detalhe() {
    const lista = detalheTodo ? dados.detalhe : dados.detalhe.slice(0, LINHAS_DETALHE);
    $('pdDetalhe').innerHTML = '<thead><tr><th>Dia</th><th class="esq-txt">Pessoa</th><th>Vendas</th><th>Serviços</th><th>Divergências</th><th>Primeira</th><th>Última</th><th>Tempo auditando</th><th>Vendas/hora</th><th>Hora mais forte</th></tr></thead><tbody>'
      + lista.map((d) => `<tr><td>${dia(d.data)} ${diaSemana(d.data)}</td><td class="esq-txt">${esc(d.usuario)}</td><td><strong>${num(d.vendas)}</strong></td><td>${num(d.servicos)}</td><td>${num(d.divergencias)}</td><td>${d.primeiro}</td><td>${d.ultimo}</td><td>${tempo(d.minutos)}</td><td>${d.ritmo == null ? '—' : num(d.ritmo)}</td><td>${d.pico}h (${num(d.pico_vendas)})</td></tr>`).join('') + '</tbody>';
    mais($('pdDetalheMais'), dados.detalhe.length, LINHAS_DETALHE, detalheTodo, 'linhas');
  }
  function mais(botao, total, limite, tudo, nome) {
    botao.hidden = total <= limite;
    botao.textContent = tudo ? 'Mostrar menos' : `Mostrar ${nome === 'dias' ? 'todos os' : 'todas as'} ${num(total)} ${nome}`;
  }

  function desenhar() {
    const vazio = !dados.usuarios.length;
    corpo.hidden = vazio;
    estado.hidden = !vazio;
    estado.className = 'pd-estado';
    if (vazio) { estado.textContent = 'Ninguém auditou neste período' + (dados.usuario ? ' com este nome' : '') + '. Escolha outro período.'; return; }
    numeros(); graficos(); pessoas(); calor(); detalhe();
    const a = $('pdAutomaticos');
    a.hidden = !dados.automaticos.length;
    a.textContent = 'Fora da conta, porque o portal fez sozinho: ' + dados.automaticos.map((x) => x.nome + ' (' + plural(x.servicos, 'serviço', 'serviços') + ')').join(', ') + '.';
  }
  function nomes() {
    const s = form.usuario, atual = s.value, lista = dados.nomes.slice();
    if (atual && !lista.includes(atual)) lista.push(atual);
    s.innerHTML = '<option value="">Todas</option>' + lista.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
    s.value = atual;
  }

  async function carregar() {
    marcarAtalho();
    const este = ++pedido, q = new URLSearchParams({ de: form.de.value, ate: form.ate.value, usuario: form.usuario.value });
    corpo.classList.add('carregando');
    corpo.setAttribute('aria-busy', 'true');
    try {
      const r = await fetch(app.dataset.api + '?' + q, { headers: { Accept: 'application/json' }, cache: 'no-store' });
      const j = await r.json();
      if (este !== pedido) return;
      if (!r.ok) throw new Error(j.erro || 'Não foi possível carregar a produtividade.');
      dados = j; calorTodo = detalheTodo = false;
      nomes();
      desenhar();
    } catch (e) {
      if (este !== pedido) return;
      corpo.hidden = true; estado.hidden = false; estado.className = 'pd-estado erro';
      estado.textContent = e instanceof SyntaxError || e instanceof TypeError ? 'Não foi possível carregar. Confira a conexão e clique em Atualizar.' : e.message;
    } finally {
      if (este === pedido) { corpo.classList.remove('carregando'); corpo.removeAttribute('aria-busy'); }
    }
  }

  form.addEventListener('submit', (e) => e.preventDefault());
  form.addEventListener('click', (e) => { const b = e.target.closest('[data-periodo]'); if (b) { definir(b.dataset.periodo); carregar(); } });
  form.addEventListener('change', () => { if (form.de.value && form.ate.value) carregar(); });
  $('pdAtualizar').addEventListener('click', carregar);
  $('pdPessoas').addEventListener('click', (e) => {
    const b = e.target.closest('[data-nome]');
    if (b) { form.usuario.value = form.usuario.value === b.dataset.nome ? '' : b.dataset.nome; carregar(); }
  });
  $('pdCalorMais').addEventListener('click', () => { calorTodo = !calorTodo; calor(); });
  $('pdDetalheMais').addEventListener('click', () => { detalheTodo = !detalheTodo; detalhe(); });
  let espera;
  window.addEventListener('resize', () => { clearTimeout(espera); espera = setTimeout(() => { if (dados && !corpo.hidden) graficos(); }, 150); });
  definir('mes');
  carregar();
})();
