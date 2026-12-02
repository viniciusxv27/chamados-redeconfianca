/* Gerenciamento de metas: visualização da tabela (01/12/2026).
   Visão (completa / resumida / acompanhar), grupos de colunas, densidade, caber na largura e tela cheia.
   Só apresentação: não mexe em valor, cálculo nem gravação. A escolha fica no localStorage. */
(function () {
  'use strict';
  var tela = document.getElementById('gmTela');
  var barra = tela && tela.querySelector('[data-visao-barra]');
  if (!barra) return;

  var CHAVE = 'gm-visao-tabela-v1';
  var GRUPOS = ['ano', 'meses', 'media', 'ref', 'calc', 'agora', 'comp'];
  var VISOES = {
    completa: [],
    resumida: ['ano', 'meses', 'calc', 'agora'],
    acompanhar: ['ano', 'meses', 'media', 'ref', 'calc', 'comp']
  };
  var DENSIDADES = ['compacta', 'normal', 'ampla'];

  var estado = { visao: 'completa', ocultas: [], densidade: 'normal', caber: false };
  try {
    var salvo = JSON.parse(localStorage.getItem(CHAVE) || 'null');
    if (salvo && typeof salvo === 'object') {
      if (Array.isArray(salvo.ocultas)) estado.ocultas = salvo.ocultas.filter(function (g) { return GRUPOS.indexOf(g) >= 0; });
      if (salvo.visao === 'personalizada' || VISOES[salvo.visao]) estado.visao = salvo.visao;
      if (DENSIDADES.indexOf(salvo.densidade) >= 0) estado.densidade = salvo.densidade;
      estado.caber = !!salvo.caber;
    }
  } catch (e) { /* sem localStorage */ }

  function guardar() {
    try { localStorage.setItem(CHAVE, JSON.stringify(estado)); } catch (e) { /* sem localStorage */ }
  }
  function celular() { return window.matchMedia('(max-width: 760px)').matches; }

  // O cabeçalho de grupo ("Realizado — últimos 4 meses", "Meta"…) junta várias colunas:
  // o colspan acompanha quantas delas estão à mostra, e some quando nenhuma está.
  function ajustarGrupos() {
    tela.querySelectorAll('.gm-tabela thead').forEach(function (thead) {
      var linhas = thead.querySelectorAll('tr');
      if (linhas.length < 2) return;
      var colunas = Array.prototype.slice.call(linhas[1].children);
      var i = 0;
      Array.prototype.forEach.call(linhas[0].children, function (th) {
        if (!th.dataset.span) th.dataset.span = th.getAttribute('colspan') || '1';
        var span = Number(th.dataset.span), vistas = 0;
        for (var k = 0; k < span && i < colunas.length; k++, i++) {
          if (!oculta(colunas[i])) vistas++;
        }
        th.hidden = vistas === 0;
        th.setAttribute('colspan', String(Math.max(vistas, 1)));
      });
    });
  }
  function oculta(cel) {
    for (var j = 0; j < estado.ocultas.length; j++) {
      if (cel.classList.contains('c-' + estado.ocultas[j])) return true;
    }
    return false;
  }

  // A 2ª linha do cabeçalho gruda logo abaixo da 1ª, seja qual for a altura dela.
  function ajustarTopo() {
    var grupo = tela.querySelector('.gm-painel:not([hidden]) .gm-tabela thead tr.grupo');
    if (grupo && grupo.offsetHeight) tela.style.setProperty('--gm-topo-2', grupo.offsetHeight + 'px');
  }

  // "Caber na largura": diminui a tabela (CSS zoom) até não precisar rolar para o lado.
  // A Fixa cabe sempre (01/12/2026: "nessa visão deve conseguir ver a tabela toda, mesmo que diminua o
  // tamanho das informações"): tem as colunas do cálculo e passa da tela em qualquer monitor.
  function painelAtivo() { return tela.querySelector('.gm-painel:not([hidden])'); }
  function sempreCabe() { var p = painelAtivo(); return !!(p && p.dataset.pilar === 'fixa'); }
  function ajustarCaber() {
    tela.querySelectorAll('.gm-tabela').forEach(function (t) { t.style.zoom = ''; });
    var fixa = sempreCabe();
    tela.classList.toggle('caber', estado.caber || fixa);
    var caixaCaber = barra.querySelector('[data-caber]');
    if (caixaCaber) {
      caixaCaber.checked = estado.caber || fixa;
      caixaCaber.disabled = fixa;
      caixaCaber.parentElement.title = fixa ? 'Na Fixa a tabela sempre cabe inteira na largura'
                                            : 'Diminui a tabela até caber toda na largura, sem rolar para o lado';
    }
    if (!(estado.caber || fixa) || celular()) return;
    var painel = painelAtivo();
    var caixa = painel && painel.querySelector('.gm-rolagem');
    var tabela = caixa && caixa.querySelector('.gm-tabela');
    if (!tabela) return;
    var largura = tabela.scrollWidth, cabe = caixa.clientWidth - 2;
    if (largura > cabe && cabe > 0) tabela.style.zoom = String(Math.max(fixa ? 0.3 : 0.5, cabe / largura));
  }

  function aplicar() {
    GRUPOS.forEach(function (g) { tela.classList.toggle('sem-' + g, estado.ocultas.indexOf(g) >= 0); });
    DENSIDADES.forEach(function (d) { tela.classList.toggle('dens-' + d, estado.densidade === d); });
    barra.querySelectorAll('[data-visao]').forEach(function (b) {
      var sim = b.dataset.visao === estado.visao;
      b.classList.toggle('ativo', sim);
      b.setAttribute('aria-pressed', sim ? 'true' : 'false');
    });
    barra.querySelectorAll('[data-densidade]').forEach(function (b) {
      var sim = b.dataset.densidade === estado.densidade;
      b.classList.toggle('ativo', sim);
      b.setAttribute('aria-pressed', sim ? 'true' : 'false');
    });
    barra.querySelectorAll('[data-grupo-col]').forEach(function (c) { c.checked = estado.ocultas.indexOf(c.dataset.grupoCol) < 0; });
    ajustarGrupos();
    ajustarTopo();
    ajustarCaber();
  }

  barra.querySelectorAll('[data-visao]').forEach(function (b) {
    b.addEventListener('click', function () {
      estado.visao = b.dataset.visao;
      estado.ocultas = VISOES[estado.visao].slice();
      aplicar(); guardar();
    });
  });
  barra.querySelectorAll('[data-grupo-col]').forEach(function (c) {
    c.addEventListener('change', function () {
      var g = c.dataset.grupoCol;
      estado.ocultas = estado.ocultas.filter(function (x) { return x !== g; });
      if (!c.checked) estado.ocultas.push(g);
      estado.visao = 'personalizada';
      Object.keys(VISOES).forEach(function (v) {
        var lista = VISOES[v];
        if (lista.length === estado.ocultas.length && lista.every(function (x) { return estado.ocultas.indexOf(x) >= 0; })) estado.visao = v;
      });
      aplicar(); guardar();
    });
  });
  barra.querySelectorAll('[data-densidade]').forEach(function (b) {
    b.addEventListener('click', function () { estado.densidade = b.dataset.densidade; aplicar(); guardar(); });
  });
  var caixaCaber = barra.querySelector('[data-caber]');
  if (caixaCaber) caixaCaber.addEventListener('change', function () { estado.caber = caixaCaber.checked; aplicar(); guardar(); });

  // Fecha o menu de colunas ao clicar fora.
  var menu = barra.querySelector('.gm-colunas');
  document.addEventListener('click', function (ev) {
    if (menu && menu.open && !menu.contains(ev.target)) menu.open = false;
  });

  // ---------- Tela cheia ----------
  var botaoExpandir = barra.querySelector('[data-expandir]');
  function expandir(sim) {
    tela.classList.toggle('expandida', sim);
    document.documentElement.classList.toggle('gm-tela-cheia', sim);
    if (botaoExpandir) {
      botaoExpandir.innerHTML = sim ? '<i class="fas fa-compress"></i><span>Sair da tela cheia</span>'
                                    : '<i class="fas fa-expand"></i><span>Expandir</span>';
      botaoExpandir.setAttribute('aria-pressed', sim ? 'true' : 'false');
    }
    requestAnimationFrame(function () { ajustarTopo(); ajustarCaber(); });
  }
  if (botaoExpandir) botaoExpandir.addEventListener('click', function () { expandir(!tela.classList.contains('expandida')); });
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') return;
    if (menu && menu.open) { menu.open = false; return; }
    if (tela.classList.contains('expandida')) expandir(false);
  });

  // Troca de pilar e mudança de tamanho da janela refazem as medidas.
  tela.querySelectorAll('.gm-pilares button').forEach(function (b) {
    b.addEventListener('click', function () { requestAnimationFrame(function () { ajustarTopo(); ajustarCaber(); }); });
  });
  var espera;
  window.addEventListener('resize', function () {
    clearTimeout(espera);
    espera = setTimeout(function () { ajustarTopo(); ajustarCaber(); }, 120);
  });
  // O "Realizado até o momento" chega depois e alarga a tabela.
  if (window.MutationObserver) {
    var refazer;
    new MutationObserver(function () {
      if (!estado.caber && !sempreCabe()) return;
      clearTimeout(refazer);
      refazer = setTimeout(ajustarCaber, 150);
    }).observe(tela, { childList: true, subtree: true });
  }

  aplicar();
})();
