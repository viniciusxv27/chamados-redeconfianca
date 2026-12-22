/* E-mail institucional (/email/) — o cliente que roda na página.
 *
 * Pastas, lista, leitura e envio conversam com /email/api/… (webmail/views.py).
 * O e-mail aberto é desenhado num <iframe sandbox> sem scripts; o HTML já vem
 * limpo do servidor. Nada aqui guarda senha nem conteúdo no navegador.
 */
(function () {
    'use strict';

    const CFG = JSON.parse(document.getElementById('wm-config').textContent);
    const ASSINATURA_PADRAO = JSON.parse(document.getElementById('wm-assinatura-padrao').textContent) || '';
    let ASSINATURA = JSON.parse(document.getElementById('wm-assinatura').textContent) || '';
    const URL = CFG.urls;

    const app = document.getElementById('wmApp');
    const itensEl = document.getElementById('wmItens');
    const leituraEl = document.getElementById('wmLeitura');
    const buscaEl = document.getElementById('wmBusca');

    const E = {
        pastas: [], pasta: 'INBOX', pagina: 1, paginas: 1, total: 0, busca: '', filtro: '',
        lista: [], marcadas: new Set(), ultimaMarcada: null, aberta: null, foco: -1, msg: null,
        uidnext: 0, carregandoLista: 0, novos: new Set(), buscaToken: 0, texto: {estado: '', total: 0, ativo: false}, soNoTexto: new Set(), totalNoTexto: 0, sincronizadoEm: 0, semConexao: false, ultimoTotal: null, contatos: new Map(), resumo: null,
        desfazer: [], conversa: null,
        // 09/12/2026: a busca procura em todas as pastas ('*'); a pasta de antes volta ao limpar.
        escopoBusca: 'todas', pastaAntesBusca: null, abertas: new Set(), verEscondidas: false,
    };
    try { (JSON.parse(localStorage.getItem('wm-pastas-abertas') || '[]') || []).forEach(id => E.abertas.add(id)); } catch (e) { /* sem storage */ }
    function guardarAbertas() { try { localStorage.setItem('wm-pastas-abertas', JSON.stringify(Array.from(E.abertas))); } catch (e) { /* sem storage */ } }

    // ── Utilidades ────────────────────────────────────────────────────────
    const $ = (sel, raiz) => (raiz || document).querySelector(sel);
    const $$ = (sel, raiz) => Array.from((raiz || document).querySelectorAll(sel));
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    }
    function cria(html) {
        const t = document.createElement('template');
        t.innerHTML = html.trim();
        return t.content.firstElementChild;
    }
    const CORES = ['#F97316', '#EF4444', '#EC4899', '#A855F7', '#6366F1', '#3B82F6', '#0EA5E9', '#14B8A6', '#10B981', '#84CC16', '#EAB308', '#F43F5E'];
    function cor(chave) {
        let h = 0;
        for (const c of String(chave || '').toLowerCase()) h = (h * 31 + c.charCodeAt(0)) >>> 0;
        return CORES[h % CORES.length];
    }
    function iniciais(nome, email) {
        const base = (nome || '').replace(/[^\p{L}\s]/gu, ' ').trim() || (email || '?').split('@')[0].replace(/[._-]+/g, ' ');
        const partes = base.split(/\s+/).filter(Boolean);
        return ((partes[0] || '?')[0] + (partes.length > 1 ? partes[partes.length - 1][0] : '')).toUpperCase();
    }
    function avatar(pessoa, classe) {
        pessoa = pessoa || {};
        return `<span class="wm-avatar ${classe || ''}" style="background:${cor(pessoa.email || pessoa.nome)}">${esc(iniciais(pessoa.nome, pessoa.email))}</span>`;
    }
    function nomeDe(p) { return p ? (p.nome || p.email || '(sem remetente)') : '(sem remetente)'; }
    function eu(email) { return (email || '').toLowerCase() === CFG.email.toLowerCase(); }

    const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
    const DIAS = ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado'];
    function mesmaData(a, b) { return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate(); }
    function dataCurta(iso) {
        if (!iso) return '';
        const d = new Date(iso), hoje = new Date();
        if (mesmaData(d, hoje)) return d.toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'});
        const ontem = new Date(hoje); ontem.setDate(hoje.getDate() - 1);
        if (mesmaData(d, ontem)) return 'ontem';
        if (d.getFullYear() === hoje.getFullYear()) return `${d.getDate()} ${MESES[d.getMonth()]}`;
        return d.toLocaleDateString('pt-BR', {day: '2-digit', month: '2-digit', year: '2-digit'});
    }
    function dataLonga(iso) {
        if (!iso) return '';
        const d = new Date(iso);
        return `${DIAS[d.getDay()]}, ${d.getDate()} de ${MESES[d.getMonth()]}. de ${d.getFullYear()}, ${d.toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'})}`;
    }
    function relativo(iso) {
        if (!iso) return '';
        const seg = (Date.now() - new Date(iso).getTime()) / 1000;
        if (seg < 60) return 'agora';
        if (seg < 3600) return `há ${Math.floor(seg / 60)} min`;
        if (seg < 86400) return `há ${Math.floor(seg / 3600)} h`;
        const dias = Math.floor(seg / 86400);
        return dias === 1 ? 'há 1 dia' : `há ${dias} dias`;
    }
    function grupoData(iso) {
        if (!iso) return 'Sem data';
        const d = new Date(iso), hoje = new Date();
        const inicioHoje = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate());
        const dias = Math.floor((inicioHoje - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
        if (dias <= 0) return 'Hoje';
        if (dias === 1) return 'Ontem';
        if (dias < 7) return 'Nesta semana';
        if (d.getMonth() === hoje.getMonth() && d.getFullYear() === hoje.getFullYear()) return 'Neste mês';
        if (d.getFullYear() === hoje.getFullYear()) return MESES[d.getMonth()].replace(/^./, c => c.toUpperCase()) + '.';
        return String(d.getFullYear());
    }
    function tamanho(b) {
        if (!b) return '';
        if (b < 1024) return b + ' B';
        if (b < 1048576) return Math.round(b / 1024) + ' KB';
        if (b < 1073741824) return (b / 1048576).toFixed(1).replace('.', ',') + ' MB';
        return (b / 1073741824).toFixed(1).replace('.', ',') + ' GB';
    }
    function debounce(fn, ms) {
        let t;
        return function () { clearTimeout(t); const a = arguments; t = setTimeout(() => fn.apply(this, a), ms); };
    }

    // ── Avisos ────────────────────────────────────────────────────────────
    function aviso(texto, opcoes) {
        opcoes = opcoes || {};
        const caixa = document.getElementById('wmAvisos');
        const el = cria(`<div class="wm-aviso ${opcoes.erro ? 'wm-erro' : ''}"><i class="fas ${opcoes.erro ? 'fa-circle-exclamation' : (opcoes.icone || 'fa-circle-check')}"></i><span></span></div>`);
        el.querySelector('span').textContent = texto;
        if (opcoes.acao) {
            const b = cria('<button type="button"></button>');
            b.textContent = opcoes.acao.rotulo;
            b.addEventListener('click', () => { opcoes.acao.fn(); el.remove(); });
            el.appendChild(b);
        }
        caixa.appendChild(el);
        setTimeout(() => { el.style.transition = 'opacity .3s'; el.style.opacity = '0'; setTimeout(() => el.remove(), 320); }, opcoes.erro ? 6000 : 3800);
    }

    // ── API ───────────────────────────────────────────────────────────────
    // Token CSRF de agora (01/12/2026): a caixa fica aberta o dia inteiro e o token que veio com a página
    // deixa de valer quando o portal troca o do navegador (entrar de novo em outra aba, por exemplo) — aí
    // "marcar como não lida", mover e excluir davam 403. Vale o cookie do momento; sem ele, o da página.
    function tokenCsrf() {
        const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : CFG.csrf;
    }
    // O menu de contas do topo fecha ao clicar fora ou com Esc.
    // Menu flutuando (08/12/2026): "A Parte de trocar a conta de email está ficando embaixo aparentemente" —
    // dentro do topo (overflow: hidden) ele era cortado e sumia atrás das colunas. Agora é position: fixed
    // (webmail.css) e aqui vai para logo abaixo do nome, sem sair da tela (celular incluído).
    (function () {
        const menu = document.getElementById('wmContas');
        if (!menu) return;
        const sumario = menu.querySelector('summary');
        const caixa = menu.querySelector('.wm-contas-menu');
        function posicionar() {
            if (!menu.open || !caixa) return;
            const r = sumario.getBoundingClientRect();
            const largura = caixa.offsetWidth, altura = caixa.offsetHeight;
            caixa.style.left = Math.max(8, Math.min(r.left, window.innerWidth - largura - 8)) + 'px';
            caixa.style.top = Math.max(8, Math.min(r.bottom + 6, window.innerHeight - altura - 8)) + 'px';
        }
        menu.addEventListener('toggle', posicionar);
        window.addEventListener('resize', posicionar);
        window.addEventListener('scroll', posicionar, true);
        document.addEventListener('click', (ev) => { if (menu.open && !menu.contains(ev.target)) menu.open = false; });
        document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && menu.open) { menu.open = false; sumario.focus(); } });
    })();
    async function renovarCsrf() {
        try {
            const r = await fetch(URL.csrf, {headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin', cache: 'no-store'});
            const d = await r.json();
            if (d && d.csrf) CFG.csrf = d.csrf;
            return !!(d && d.csrf);
        } catch (e) { return false; }
    }
    async function api(url, opcoes) {
        opcoes = opcoes || {};
        let destino = url;
        if (opcoes.params) destino += '?' + new URLSearchParams(opcoes.params).toString();
        const init = {method: opcoes.method || 'GET', headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin'};
        if (CFG.conta) init.headers['X-Wm-Conta'] = CFG.conta;   // de qual conta é esta caixa (várias contas, 08/12/2026)
        if (init.method !== 'GET') init.headers['X-CSRFToken'] = tokenCsrf();
        if (opcoes.json) { init.body = JSON.stringify(opcoes.json); init.headers['Content-Type'] = 'application/json'; }
        if (opcoes.form) init.body = opcoes.form;
        let r;
        try {
            r = await fetch(destino, init);
            if (r.status === 403 && init.method !== 'GET' && !opcoes.jaRenovou && await renovarCsrf()) {
                // Token vencido: pega um novo e tenta uma vez de novo, sem a pessoa perceber. Vale o que o
                // servidor acabou de entregar (com dois cookies csrftoken, o lido do cookie pode ser o errado).
                init.headers['X-CSRFToken'] = CFG.csrf;
                r = await fetch(destino, init);
            }
        } catch (e) {
            throw new Error('Sem conexão com o portal. Confira a internet.');
        }
        let dados = {};
        try { dados = await r.json(); } catch (e) { dados = {}; }
        if (r.status === 409 && dados.trocou) {
            // Trocou de e-mail em outra aba: esta caixa recarrega na conta nova em vez de agir na errada.
            window.location.reload();
            throw new Error(dados.erro || 'Você trocou de e-mail em outra aba.');
        }
        if (r.status === 401 && dados.reconectar) {
            window.location.href = URL.caixa;
            throw new Error(dados.erro || 'Entre de novo.');
        }
        if (!r.ok || dados.ok === false) throw new Error(dados.erro || `Erro ${r.status}`);
        return dados;
    }

    // ── Largura da lista: arrastar a borda (01/12/2026) ───────────────────
    // "Permita aumentar ou diminuir o tamanho da lista de e-mails." A largura vai numa variável do CSS
    // (--wm-lista) e fica guardada no navegador; duplo clique volta ao padrão; setas ←/→ também ajustam.
    const LISTA_MIN = 260, LEITURA_MIN = 340, CHAVE_LARGURA = 'wmListaLargura';
    function limitesDaLista() {
        const corpo = app.querySelector('.wm-corpo');
        const pastas = app.querySelector('.wm-pastas');
        const ocupadoPastas = pastas && getComputedStyle(pastas).position !== 'absolute' ? pastas.getBoundingClientRect().width : 0;
        const max = Math.max(LISTA_MIN, (corpo ? corpo.getBoundingClientRect().width : window.innerWidth) - ocupadoPastas - LEITURA_MIN);
        return [LISTA_MIN, max];
    }
    // ``desejada`` = a largura que a pessoa escolheu. A que vale na tela é ela dentro do limite de agora: com o
    // menu do portal abrindo/fechando ou a janela menor, a lista encolhe e depois volta sozinha.
    let desejada = null;
    function guardarLargura() {
        try {
            if (desejada == null) localStorage.removeItem(CHAVE_LARGURA);
            else localStorage.setItem(CHAVE_LARGURA, String(desejada));
        } catch (e) { /* sem storage */ }
    }
    function aplicarLarguraLista() {
        if (desejada == null) { app.style.removeProperty('--wm-lista'); return; }
        const [min, max] = limitesDaLista();
        app.style.setProperty('--wm-lista', Math.round(Math.min(max, Math.max(min, desejada))) + 'px');
    }
    function escolherLargura(px) {
        const [min, max] = limitesDaLista();
        desejada = Math.round(Math.min(max, Math.max(min, px)));
        aplicarLarguraLista();
    }
    (function iniciarAlcaDaLista() {
        const lista = app.querySelector('.wm-lista');
        const corpo = app.querySelector('.wm-corpo');
        if (!lista || !corpo) return;
        const alca = cria('<button type="button" class="wm-alca-lista" role="separator" aria-orientation="vertical" aria-label="Largura da lista de e-mails (arraste; duplo clique volta ao padrão)" title="Arraste para aumentar ou diminuir a lista · duplo clique volta ao padrão"></button>');
        lista.appendChild(alca);
        try { desejada = parseInt(localStorage.getItem(CHAVE_LARGURA) || '', 10) || null; } catch (e) { desejada = null; }
        aplicarLarguraLista();
        if (window.ResizeObserver) new ResizeObserver(() => aplicarLarguraLista()).observe(corpo);
        window.addEventListener('resize', aplicarLarguraLista);
        let inicioX = 0, inicioW = 0, arrastando = false;
        alca.addEventListener('pointerdown', e => {
            if (e.button !== 0) return;
            arrastando = true;
            inicioX = e.clientX;
            inicioW = lista.getBoundingClientRect().width;
            alca.setPointerCapture(e.pointerId);   // o iframe da mensagem não rouba o arraste
            app.classList.add('wm-arrastando-lista');
            e.preventDefault();
        });
        alca.addEventListener('pointermove', e => {
            if (arrastando) escolherLargura(inicioW + (e.clientX - inicioX));
        });
        const soltar = e => {
            if (!arrastando) return;
            arrastando = false;
            app.classList.remove('wm-arrastando-lista');
            try { alca.releasePointerCapture(e.pointerId); } catch (erro) { /* já solto */ }
            guardarLargura();
        };
        alca.addEventListener('pointerup', soltar);
        alca.addEventListener('pointercancel', soltar);
        alca.addEventListener('dblclick', () => { desejada = null; aplicarLarguraLista(); guardarLargura(); });
        alca.addEventListener('keydown', e => {
            if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
            e.preventDefault();
            e.stopPropagation();   // não vira atalho da caixa
            escolherLargura(lista.getBoundingClientRect().width + (e.key === 'ArrowRight' ? 24 : -24));
            guardarLargura();
        });
    })();

    // ── Altura: o app ocupa a tela do portal sem rolar a página ───────────
    // A caixa encosta nas bordas da área do portal (sem margem) e vai até o fim da tela.
    function ajustarAltura() {
        if (document.documentElement.classList.contains('wm-tela-cheia')) { app.style.height = ''; return; }
        const topo = app.getBoundingClientRect().top + window.scrollY;
        app.style.height = Math.max(480, window.innerHeight - topo) + 'px';
    }
    window.addEventListener('resize', debounce(ajustarAltura, 80));

    // Preferências de tela da pessoa (só neste navegador).
    function lembrar(chave, valor) { try { localStorage.setItem(chave, valor ? '1' : '0'); } catch (e) { /* sem storage */ } }
    function lembrado(chave) { try { return localStorage.getItem(chave) === '1'; } catch (e) { return false; } }

    // Tela cheia: a caixa cobre o portal inteiro (topo e menu); o botão ou Esc (sem nada aberto) volta.
    function telaCheia(ligar) {
        document.documentElement.classList.toggle('wm-tela-cheia', ligar);
        const b = $('[data-wm="tela-cheia"]');
        if (b) {
            b.classList.toggle('wm-ativo', ligar);
            b.title = ligar ? 'Sair da tela cheia' : 'Tela cheia (usar a tela toda)';
            $('i', b).className = 'fas ' + (ligar ? 'fa-compress' : 'fa-expand');
        }
        lembrar('wmTelaCheia', ligar);
        ajustarAltura();
    }

    // Esconder a coluna de pastas do e-mail: a lista e a mensagem ficam com a largura toda.
    function semPastas(ligar) {
        app.classList.toggle('wm-sem-pastas', ligar);
        const b = $('[data-wm="alternar-pastas"]');
        if (b) {
            b.classList.toggle('wm-ativo', ligar);
            b.title = ligar ? 'Mostrar as pastas' : 'Esconder as pastas (mensagem maior)';
            b.setAttribute('aria-pressed', String(ligar));
        }
        lembrar('wmSemPastas', ligar);
    }

    // No e-mail o menu lateral do portal sai do caminho sozinho: recolhe ao abrir a página e a
    // cada clique na caixa (abrir mensagem, escrever, trocar de pasta…). Não muda a escolha
    // guardada do menu: nas outras páginas ele continua como a pessoa deixou.
    function recolherMenuPortal() {
        if (window.rcRecolherMenu) window.rcRecolherMenu();
        if (window.rcFecharMenuCelular && document.documentElement.classList.contains('rc-menu-aberto')) window.rcFecharMenuCelular();
    }
    app.addEventListener('pointerdown', recolherMenuPortal, true);
    // O resize do portal reaplica a escolha guardada do menu (e o abriria de novo).
    window.addEventListener('resize', debounce(recolherMenuPortal, 120));

    // ── Pastas ────────────────────────────────────────────────────────────
    const ICONE_PAPEL = {entrada: 'fa-inbox', enviados: 'fa-paper-plane', rascunhos: 'fa-file-signature', lixeira: 'fa-trash-can',
        spam: 'fa-shield-virus', arquivo: 'fa-box-archive'};
    function pastaPorPapel(papel) { return E.pastas.find(p => p.papel === papel); }
    function pastaAtual() {
        if (E.pasta === '*') return {id: '*', nome: 'Todas as pastas', papel: ''};
        return E.pastas.find(p => p.id === E.pasta) || {id: E.pasta, nome: E.pasta, papel: E.pasta === 'INBOX' ? 'entrada' : ''};
    }
    function nomeDaPastaAntes() { const p = E.pastas.find(x => x.id === E.pastaAntesBusca); return p ? p.nome : 'Caixa de entrada'; }

    async function carregarPastas() {
        try {
            const d = await api(URL.pastas);
            E.pastas = d.pastas;
            desenharPastas();
            atualizarTitulo();
        } catch (e) {
            aviso(e.message, {erro: true});
        }
    }
    const recarregarPastas = debounce(carregarPastas, 600);

    // Pastas em árvore (09/12/2026): "Subpastas devem ficar recolhidas até serem abertas". A seta abre e
    // fecha (lembrado no navegador); a pasta aberta mostra o caminho até ela. Cada pasta tem cor, contador
    // e pode ficar escondida (Configurar), e o ⋯ / botão direito abre o menu dela.
    function contadorDaPasta(p) {
        const modo = (p.config || {}).contador || 'nao_lidas';
        if (modo === 'nenhum') return '';
        if (modo === 'total') return p.total ? `<span class="wm-contador wm-neutro">${p.total > 9999 ? '9999+' : p.total}</span>` : '';
        if (p.papel === 'rascunhos') return p.total ? `<span class="wm-contador wm-neutro">${p.total}</span>` : '';
        if (p.papel === 'enviados' || p.papel === 'lixeira') return '';
        return p.nao_lidas ? `<span class="wm-contador">${p.nao_lidas > 999 ? '999+' : p.nao_lidas}</span>` : '';
    }
    function ancestrais(p) {
        const saida = [];
        let atual = p, guarda = 0;
        while (atual && atual.pai && guarda++ < 20) { atual = E.pastas.find(x => x.id === atual.pai); if (atual) saida.push(atual); }
        return saida;
    }
    // 10/12/2026: "Permita ocultar a pasta" — a escondida some do menu; "Mostrar pastas escondidas" traz de volta.
    function eEntrada(p) { return p.id === 'INBOX' || p.papel === 'entrada'; }
    function pastaVisivel(p) {
        if ((p.config || {}).escondida && p.id !== E.pasta && !E.verEscondidas) return false;
        return ancestrais(p).every(a => E.abertas.has(a.id));
    }
    function botaoPasta(p) {
        const nivel = p.papel && !p.pai ? 0 : Math.min(p.nivel || 0, 5);
        const cor = (p.config || {}).cor;
        const seta = p.filhas
            ? `<span class="wm-pasta-seta" data-pasta-seta="${esc(p.id)}" role="button" title="${E.abertas.has(p.id) ? 'Recolher' : 'Mostrar'} as subpastas" aria-expanded="${E.abertas.has(p.id)}"><i class="fas fa-chevron-${E.abertas.has(p.id) ? 'down' : 'right'}"></i></span>`
            : '<span class="wm-pasta-seta wm-vazia"></span>';
        const menu = eEntrada(p) ? '' : `<span class="wm-pasta-menu" data-pasta-menu="${esc(p.id)}" role="button" title="Opções da pasta" aria-label="Opções da pasta ${esc(p.nome)}"><i class="fas fa-ellipsis"></i></span>`;
        return `<button type="button" class="wm-pasta ${p.id === E.pasta ? 'wm-ativa' : ''} ${(p.config || {}).escondida ? 'wm-pasta-escondida' : ''}" data-pasta="${esc(p.id)}" style="padding-left:${0.35 + nivel * 0.85}rem" title="${esc(p.caminho || p.nome)}">
            ${seta}<i class="fas ${ICONE_PAPEL[p.papel] || 'fa-folder'}"${cor ? ` style="color:${esc(cor)}"` : ''}></i><span class="wm-nome">${esc(p.nome)}</span>${contadorDaPasta(p)}${menu}</button>`;
    }
    function desenharPastas() {
        // A pasta aberta fica à vista: as mães dela se abrem.
        const atual = E.pastas.find(p => p.id === E.pasta);
        if (atual) ancestrais(atual).forEach(a => E.abertas.add(a.id));
        // Subpasta de uma pasta do sistema fica embaixo dela; as da pessoa, em "Minhas pastas".
        const raiz = p => { const a = ancestrais(p); return a.length ? a[a.length - 1] : p; };
        const principais = E.pastas.filter(p => raiz(p).papel);
        const minhas = E.pastas.filter(p => !raiz(p).papel);
        document.getElementById('wmPastasPrincipais').innerHTML = principais.filter(pastaVisivel).map(botaoPasta).join('');
        document.getElementById('wmPastasMinhas').innerHTML = minhas.filter(pastaVisivel).map(botaoPasta).join('');
        document.getElementById('wmTituloMinhas').hidden = !minhas.length;
        const escondidas = E.pastas.filter(p => (p.config || {}).escondida).length;
        const ver = document.getElementById('wmVerEscondidas');
        if (ver) {
            ver.hidden = !escondidas;
            ver.innerHTML = `<i class="fas fa-eye${E.verEscondidas ? '-slash' : ''}"></i>${E.verEscondidas ? 'Ocultar' : 'Mostrar'} ${escondidas} pasta${escondidas > 1 ? 's' : ''} escondida${escondidas > 1 ? 's' : ''}`;
        }
        document.getElementById('wmNovaPastaSolta').hidden = !!minhas.length;
        document.getElementById('wmNomePasta').textContent = E.busca ? `Busca: “${E.busca}”` : pastaAtual().nome;
        buscaEl.placeholder = E.escopoBusca === 'todas' ? 'Buscar em todas as pastas' : `Buscar em ${pastaAtual().nome}`;
    }
    function atualizarTitulo() {
        const entrada = pastaPorPapel('entrada');
        const n = entrada ? entrada.nao_lidas : 0;
        document.title = (n ? `(${n}) ` : '') + 'E-mail — ' + CFG.email;
        if (window.rcEmailBadge) window.rcEmailBadge(n);
    }

    function irParaPasta(id, opcoes) {
        opcoes = opcoes || {};
        if (E.pasta === id && !E.busca && !opcoes.forcar) {
            fecharPastasMovel();
            return;
        }
        E.pasta = id; E.pagina = 1; E.marcadas.clear(); E.foco = -1;
        if (!opcoes.manterBusca) { E.busca = ''; buscaEl.value = ''; E.buscaToken++; E.texto = {estado: '', total: 0, ativo: false}; }
        desenharPastas();
        fecharPastasMovel();
        carregarLista();
        historico(false);
    }

    // ── Lista ─────────────────────────────────────────────────────────────
    function esqueletoLista() {
        itensEl.innerHTML = Array.from({length: 8}, () => `<div class="wm-item" style="cursor:default">
            <span class="wm-esqueleto" style="width:2.35rem;height:2.35rem;border-radius:999px;flex-shrink:0"></span>
            <div class="flex-1 space-y-2 py-1"><div class="wm-esqueleto h-3 w-2/5"></div><div class="wm-esqueleto h-3 w-4/5"></div><div class="wm-esqueleto h-2.5 w-3/5"></div></div></div>`).join('');
    }

    async function carregarLista(opcoes) {
        opcoes = opcoes || {};
        const pedido = ++E.carregandoLista;
        const antes = new Set(E.lista.map(m => m.uid));
        if (!opcoes.silencioso) esqueletoLista();
        try {
            const d = await api(URL.lista, {params: {pasta: E.pasta, pagina: E.pagina, busca: E.busca, filtro: E.filtro,
                texto: E.busca && E.texto.ativo ? '1' : ''}});
            if (pedido !== E.carregandoLista) return;
            E.soNoTexto = new Set(d.so_no_texto || []);
            E.totalNoTexto = d.total_no_texto || 0;
            // Atualização silenciosa: o que não estava na lista chega com destaque.
            E.novos = new Set(opcoes.silencioso && antes.size ? d.mensagens.filter(m => !antes.has(m.uid)).map(m => m.uid) : []);
            E.entrada = !opcoes.silencioso;
            if (E.pasta === '*') {
                // Busca em todas as pastas: a mesma UID existe em pastas diferentes. Na lista cada uma ganha
                // um número só dela; a UID de verdade e a pasta ficam guardadas para abrir.
                d.mensagens.forEach((m, i) => { m.uidReal = m.uid; m.uid = (E.pagina - 1) * 50 + i + 1; });
            }
            E.lista = d.mensagens; E.total = d.total; E.paginas = d.paginas;
            sincronizou(true);
            if (d.regras_movidas) {
                // As regras de pasta levaram o que chegou: os números das pastas mudam.
                aviso(d.regras_movidas === 1 ? '1 mensagem foi para a pasta da sua regra' : `${d.regras_movidas} mensagens foram para as pastas das suas regras`,
                    {icone: 'fa-folder-tree', acao: {rotulo: 'Regras', fn: () => mostrarOrganizar()}});
                recarregarPastas();
            }
            if (E.msg) { const aberta = E.lista.find(m => m.uid === E.msg.uid); if (aberta) aberta.lida = true; }
            E.lista.forEach(m => lembrarContato(m.de));
            const visiveis = new Set(E.lista.map(m => m.uid));
            E.marcadas.forEach(u => { if (!visiveis.has(u)) E.marcadas.delete(u); });
            desenharLista();
        } catch (e) {
            if (pedido !== E.carregandoLista) return;
            sincronizou(false);
            if (opcoes.silencioso && E.lista.length) return;      // mantém a lista; o selo avisa
            itensEl.innerHTML = `<div class="wm-vazio"><div class="wm-vazio-icone"><i class="fas fa-plug"></i></div>
                <p class="font-semibold" style="color:var(--wm-texto)">Não deu para abrir a pasta</p><p class="text-sm mt-1">${esc(e.message)}</p>
                <button type="button" class="wm-botao mt-4" data-wm="atualizar"><i class="fas fa-rotate-right"></i>Tentar de novo</button></div>`;
        }
    }

    // Termo da busca destacado (sobre o texto já escapado, sem diferenciar acento nem maiúscula).
    function semAcento(t) { return String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }
    function realce(texto) {
        const seguro = esc(texto);
        const termo = (E.busca || '').trim();
        if (termo.length < 2) return seguro;
        const alvo = semAcento(termo);
        const base = semAcento(seguro);
        if (base.length !== seguro.length) return seguro;          // normalização mudou o tamanho: não arrisca
        let saida = '', i = 0, pos;
        while ((pos = base.indexOf(alvo, i)) !== -1) {
            // não corta entidade HTML (&amp; etc.) ao meio
            const antes = seguro.lastIndexOf('&', pos), fimEnt = seguro.indexOf(';', antes);
            if (antes !== -1 && fimEnt >= pos && pos - antes < 8) { saida += seguro.slice(i, pos + 1); i = pos + 1; continue; }
            saida += seguro.slice(i, pos) + '<mark class="wm-marca">' + seguro.slice(pos, pos + alvo.length) + '</mark>';
            i = pos + alvo.length;
        }
        return saida + seguro.slice(i);
    }

    function linhaPessoas(m) {
        const papel = E.pasta === '*' ? m.papel : pastaAtual().papel;
        if (papel === 'enviados' || papel === 'rascunhos') {
            const para = (m.para || []).map(nomeDe).join(', ');
            return (papel === 'rascunhos' ? '<span style="color:#DC2626;font-weight:600">Rascunho</span> · ' : 'Para: ') + esc(para || '(sem destinatário)');
        }
        return realce(nomeDe(m.de));
    }

    function itemHtml(m) {
        if (E.pasta === '*') return itemTodasHtml(m);
        const pessoa = (pastaAtual().papel === 'enviados' || pastaAtual().papel === 'rascunhos') ? (m.para || [])[0] : m.de;
        const classes = ['wm-item', m.lida ? '' : 'wm-nao-lida', E.aberta === m.uid ? 'wm-aberto' : '', E.marcadas.has(m.uid) ? 'wm-marcado' : '',
            E.novos.has(m.uid) ? 'wm-nova' : '', E.entrada && E.indiceEntrada < 14 ? 'wm-entra' : ''].join(' ');
        const atraso = E.entrada ? ` style="--wm-i:${E.indiceEntrada++}"` : '';
        return `<div class="${classes}" data-uid="${m.uid}" draggable="true" role="option" aria-selected="${E.aberta === m.uid}"${atraso}>
            <div class="wm-avatar-cx" data-acao="marcar" title="Selecionar">${avatar(pessoa)}<span class="wm-check"><i class="fas fa-check"></i></span></div>
            <div class="wm-item-miolo">
                <div class="wm-item-linha">
                    ${m.lida ? '' : '<span class="wm-ponto"></span>'}
                    <span class="wm-item-de">${linhaPessoas(m)}</span>
                    <span class="wm-item-icones">${m.respondida ? '<i class="fas fa-reply" title="Respondida"></i>' : ''}${m.encaminhada ? '<i class="fas fa-share" title="Encaminhada"></i>' : ''}${m.anexo ? '<i class="fas fa-paperclip" title="Tem anexo"></i>' : ''}</span>
                    <span class="wm-item-data" title="${esc(dataLonga(m.data))}">${esc(dataCurta(m.data))}</span>
                </div>
                <div class="wm-item-linha">
                    <span class="wm-item-assunto flex-1">${E.soNoTexto.has(m.uid) ? '<span class="wm-no-texto" title="O termo está no texto da mensagem">no texto</span>' : ''}${realce(m.assunto)}</span>
                    <button type="button" class="wm-estrela ${m.sinalizada ? 'wm-ligada' : ''}" data-acao="estrela" title="${m.sinalizada ? 'Tirar de Importante' : 'Marcar como Importante'}"><i class="${m.sinalizada ? 'fas' : 'far'} fa-star text-[12px]"></i></button>
                </div>
                ${m.previa ? `<div class="wm-item-previa">${realce(m.previa)}</div>` : ''}
            </div>
            <div class="wm-acoes-rapidas">
                ${pastaAtual().papel === 'lixeira' ? '<button type="button" data-rapida="restaurar" title="Restaurar para a caixa de entrada"><i class="fas fa-trash-arrow-up"></i></button>' : '<button type="button" data-rapida="arquivo" title="Arquivar"><i class="fas fa-box-archive"></i></button>'}
                <button type="button" data-rapida="lixeira" title="Excluir"><i class="far fa-trash-can"></i></button>
                <button type="button" data-rapida="encaminhar" title="Encaminhar"><i class="fas fa-share"></i></button>
                <button type="button" data-rapida="${m.lida ? 'nao_lida' : 'lida'}" title="${m.lida ? 'Marcar como não lida' : 'Marcar como lida'}"><i class="far ${m.lida ? 'fa-envelope' : 'fa-envelope-open'}"></i></button>
            </div>
        </div>`;
    }

    // Resultado da busca em todas as pastas: mostra de que pasta é; clicar abre dentro da pasta.
    function itemTodasHtml(m) {
        const pessoa = (m.papel === 'enviados' || m.papel === 'rascunhos') ? (m.para || [])[0] : m.de;
        const p = E.pastas.find(x => x.id === m.pasta) || {};
        const cor = (p.config || {}).cor;
        return `<div class="wm-item ${m.lida ? '' : 'wm-nao-lida'}" data-uid="${m.uid}" draggable="false" role="option" aria-selected="false">
            <div class="wm-avatar-cx">${avatar(pessoa)}</div>
            <div class="wm-item-miolo">
                <div class="wm-item-linha">
                    ${m.lida ? '' : '<span class="wm-ponto"></span>'}
                    <span class="wm-item-de">${linhaPessoas(m)}</span>
                    <span class="wm-item-icones">${m.anexo ? '<i class="fas fa-paperclip" title="Tem anexo"></i>' : ''}</span>
                    <span class="wm-item-data" title="${esc(dataLonga(m.data))}">${esc(dataCurta(m.data))}</span>
                </div>
                <div class="wm-item-linha">
                    <span class="wm-item-assunto flex-1">${realce(m.assunto)}</span>
                    <span class="wm-item-pasta" title="Está na pasta ${esc(m.pasta_nome)}"><i class="fas ${ICONE_PAPEL[m.papel] || 'fa-folder'}"${cor ? ` style="color:${esc(cor)}"` : ''}></i>${esc(m.pasta_nome)}</span>
                </div>
                ${m.previa ? `<div class="wm-item-previa">${realce(m.previa)}</div>` : ''}
            </div>
        </div>`;
    }

    // Faixa da busca: quantos achou nos cabeçalhos e o andamento da busca no texto.
    const statusBuscaEl = document.getElementById('wmBuscaStatus');
    function desenharStatusBusca(provisorio) {
        if (!statusBuscaEl) return;
        if (!E.busca) { statusBuscaEl.hidden = true; return; }
        statusBuscaEl.hidden = false;
        const t = E.texto;
        let html;
        if (provisorio) {
            html = `<i class="fas fa-circle-notch wm-girando"></i><span>Buscando “${esc(E.busca)}”…</span>`;
        } else {
            const n = E.total;
            html = `<i class="fas fa-magnifying-glass"></i><span><strong>${n}</strong> resultado${n === 1 ? '' : 's'}`;
            if (E.totalNoTexto) html += ` · <strong>${E.totalNoTexto}</strong> só no texto`;
            html += '</span>';
            if (E.busca.length < 2) { /* nada */ }
            else if (t.estado === 'procurando') html += `<span class="wm-busca-texto"><i class="fas fa-circle-notch wm-girando"></i>procurando no texto das mensagens recentes…</span>`;
            else if (t.estado === 'parcial') html += `<span class="wm-busca-texto"><i class="fas fa-circle-notch wm-girando"></i>recentes prontas · lendo as mais antigas…</span>`;
            else if (t.estado === 'pronto') html += `<span class="wm-busca-texto wm-ok"><i class="fas fa-check"></i>texto de todas as mensagens conferido</span>`;
            else if (t.estado === 'erro') html += `<span class="wm-busca-texto wm-falhou"><i class="fas fa-triangle-exclamation"></i>${esc(t.erro || 'busca no texto indisponível')}</span>`;
        }
        if (!provisorio) {
            html += E.pasta === '*'
                ? `<span class="wm-busca-escopo">em todas as pastas · assunto, remetente e destinatários</span>`
                  + `<button type="button" class="wm-busca-troca" data-wm="busca-so-pasta" title="Procurar só em ${esc(nomeDaPastaAntes())} (aí a busca lê também o texto das mensagens)">Só em ${esc(nomeDaPastaAntes())}</button>`
                : `<button type="button" class="wm-busca-troca" data-wm="busca-todas" title="Procurar em todas as pastas, inclusive Enviados">Buscar em todas as pastas</button>`;
        }
        statusBuscaEl.innerHTML = html + '<button type="button" class="wm-limpar-busca" data-wm="limpar-busca" title="Limpar busca (Esc)"><i class="fas fa-xmark"></i></button>';
    }

    function desenharLista() {
        desenharStatusBusca(false);
        document.getElementById('wmNomePasta').textContent = E.busca ? `Busca: “${E.busca}”` : pastaAtual().nome;
        const ini = E.total ? (E.pagina - 1) * 50 + 1 : 0;
        document.getElementById('wmFaixa').textContent = E.total ? `${ini}–${ini + E.lista.length - 1} de ${E.total}` : '';
        $('[data-wm="pagina-anterior"]').disabled = E.pagina <= 1;
        $('[data-wm="pagina-seguinte"]').disabled = E.pagina >= E.paginas;
        if (!E.lista.length) {
            const papel = pastaAtual().papel;
            const [icone, titulo, texto] = E.busca ? ['fa-magnifying-glass', 'Nada encontrado', 'Tente outras palavras ou procure em outra pasta.']
                : E.filtro ? ['fa-filter', 'Nada com esse filtro', 'Volte para “Todas” para ver a pasta inteira.']
                : papel === 'entrada' ? ['fa-mug-hot', 'Caixa de entrada vazia', 'Nada por aqui. Aproveite o café!']
                : papel === 'lixeira' ? ['fa-trash-can', 'Lixeira vazia', 'O que você excluir fica aqui.']
                : papel === 'rascunhos' ? ['fa-file-signature', 'Nenhum rascunho', 'O que você começar a escrever e não enviar aparece aqui.']
                : ['fa-folder-open', 'Pasta vazia', 'Arraste mensagens para cá para organizar.'];
            itensEl.innerHTML = `<div class="wm-vazio"><div class="wm-vazio-icone"><i class="fas ${icone}"></i></div>
                <p class="font-semibold" style="color:var(--wm-texto)">${titulo}</p><p class="text-sm mt-1">${texto}</p></div>`;
            atualizarLote();
            return;
        }
        let html = '', grupo = null;
        E.indiceEntrada = 0;
        for (const m of E.lista) {
            const g = grupoData(m.data);
            if (g !== grupo) { html += `<div class="wm-grupo-data">${esc(g)}</div>`; grupo = g; }
            html += itemHtml(m);
        }
        itensEl.innerHTML = html;
        // Entrada animada e destaque de "nova" valem só para este desenho (marcar como lida redesenha).
        E.entrada = false;
        E.novos = new Set();
        atualizarLote();
        marcarFoco();
    }

    function itemEl(uid) { return itensEl.querySelector(`.wm-item[data-uid="${uid}"]`); }
    function msgDaLista(uid) { return E.lista.find(m => m.uid === uid); }
    function redesenharItem(uid) {
        const m = msgDaLista(uid), el = itemEl(uid);
        if (m && el) el.replaceWith(cria(itemHtml(m)));
    }

    function atualizarLote() {
        const n = E.marcadas.size;
        const naLixeira = pastaAtual().papel === 'lixeira';
        $$('[data-lote="restaurar"]').forEach(b => { b.hidden = !naLixeira; });
        $$('[data-lote="arquivo"]').forEach(b => { b.hidden = naLixeira; });
        app.classList.toggle('wm-modo-selecao', n > 0);
        document.getElementById('wmTituloLista').classList.toggle('hidden', n > 0);
        const lote = document.getElementById('wmAcoesLote');
        lote.classList.toggle('hidden', n === 0);
        lote.classList.toggle('flex', n > 0);
        document.getElementById('wmPaginacao').classList.toggle('hidden', n > 0);
        document.getElementById('wmQtdSelecionadas').textContent = n === 1 ? '1 selecionada' : `${n} selecionadas`;
        const todas = E.lista.length && E.lista.every(m => E.marcadas.has(m.uid));
        document.getElementById('wmIconeTodas').className = todas ? 'fas fa-square-check text-orange-500' : (n ? 'fas fa-square-minus text-orange-500' : 'far fa-square');
        $$('.wm-item', itensEl).forEach(el => el.classList.toggle('wm-marcado', E.marcadas.has(Number(el.dataset.uid))));
    }

    function marcar(uid, comShift) {
        if (comShift && E.ultimaMarcada != null) {
            const a = E.lista.findIndex(m => m.uid === E.ultimaMarcada), b = E.lista.findIndex(m => m.uid === uid);
            if (a >= 0 && b >= 0) {
                for (let i = Math.min(a, b); i <= Math.max(a, b); i++) E.marcadas.add(E.lista[i].uid);
                atualizarLote();
                return;
            }
        }
        if (E.marcadas.has(uid)) E.marcadas.delete(uid); else E.marcadas.add(uid);
        E.ultimaMarcada = uid;
        atualizarLote();
    }

    function marcarFoco() {
        $$('.wm-item.wm-foco', itensEl).forEach(el => el.classList.remove('wm-foco'));
        const m = E.lista[E.foco];
        if (!m) return;
        const el = itemEl(m.uid);
        if (!el) return;
        el.classList.add('wm-foco');
        // Rola só a lista (scrollIntoView rolaria a página e esconderia o topo).
        const caixa = itensEl.getBoundingClientRect(), r = el.getBoundingClientRect();
        if (r.top < caixa.top + 28) itensEl.scrollTop -= caixa.top + 28 - r.top;
        else if (r.bottom > caixa.bottom) itensEl.scrollTop += r.bottom - caixa.bottom;
    }

    // ── Leitura ───────────────────────────────────────────────────────────
    function esqueletoLeitura() {
        leituraEl.innerHTML = `<div class="wm-leitura-barra"></div><div class="wm-leitura-rolagem"><div class="wm-msg">
            <div class="wm-esqueleto h-6 w-3/4"></div>
            <div class="flex gap-3 mt-6"><span class="wm-esqueleto" style="width:2.75rem;height:2.75rem;border-radius:999px"></span>
            <div class="flex-1 space-y-2 py-1"><div class="wm-esqueleto h-3 w-1/3"></div><div class="wm-esqueleto h-3 w-1/4"></div></div></div>
            <div class="wm-esqueleto mt-8" style="height:260px;border-radius:1rem"></div></div></div>`;
    }

    // Resultado da busca em todas as pastas: entra na pasta da mensagem (com a mesma busca) e abre.
    async function abrirDaBusca(m) {
        E.pasta = m.pasta; E.pagina = 1; E.marcadas.clear(); E.foco = -1; E.escopoBusca = 'pasta';
        E.texto = {estado: '', total: 0, ativo: false};
        desenharPastas();
        await carregarLista();
        historico(false);
        abrirMensagem(m.uidReal);
    }
    async function abrirMensagem(uid, opcoes) {
        opcoes = opcoes || {};
        if (E.pasta === '*') { const achada = msgDaLista(uid); if (achada) abrirDaBusca(achada); return; }
        const m = msgDaLista(uid);
        if (m && m.rascunho && pastaAtual().papel === 'rascunhos' && !opcoes.ler) {
            return abrirRascunho(uid);
        }
        E.aberta = uid;
        E.foco = E.lista.findIndex(x => x.uid === uid);
        $$('.wm-item.wm-aberto', itensEl).forEach(el => el.classList.remove('wm-aberto'));
        const el = itemEl(uid);
        if (el) el.classList.add('wm-aberto');
        marcarFoco();
        app.dataset.vista = 'leitura';
        if (!opcoes.semHistorico) historico(true);
        esqueletoLeitura();
        try {
            const d = await api(URL.mensagem, {params: {pasta: E.pasta, uid: uid, imagens: opcoes.imagens ? '1' : '0'}});
            if (E.aberta !== uid) return;
            E.msg = d.mensagem;
            lembrarContato(E.msg.de);
            // Quem diz se ela estava não lida é o servidor: com link direto, a
            // lista pode chegar depois (e já velha) ou nem ter a mensagem.
            const daLista = msgDaLista(uid);
            if (daLista && !daLista.lida) { daLista.lida = true; redesenharItem(uid); }
            if (d.mensagem.era_nao_lida) {
                const p = pastaAtual();
                if (p.nao_lidas > 0) { p.nao_lidas--; desenharPastas(); atualizarTitulo(); }
            }
            desenharLeitura(d.mensagem);
        } catch (e) {
            if (E.aberta !== uid) return;
            leituraEl.innerHTML = `<div class="wm-vazio"><div class="wm-vazio-icone"><i class="fas fa-envelope-open"></i></div>
                <p class="font-semibold" style="color:var(--wm-texto)">Não deu para abrir</p><p class="text-sm mt-1">${esc(e.message)}</p></div>`;
        }
    }

    // Para/Cc compactos (05/12/2026): "Reduzir a visualização das pessoas em cópia". Aparecem as
    // primeiras pessoas e um "+N" que abre o resto (e fecha de novo); sobra de uma só aparece direto.
    const PESSOAS_VISIVEIS = 3;
    function listaPessoas(pessoas, opcoes) {
        opcoes = opcoes || {};
        const lista = pessoas || [];
        const limite = opcoes.limite || PESSOAS_VISIVEIS;
        const fmt = opcoes.completo
            ? p => `<span title="${esc(p.email)}">${esc(p.nome ? `${p.nome} <${p.email}>` : p.email)}</span>`
            : p => `<span title="${esc(p.email)}">${esc(eu(p.email) ? 'mim' : nomeDe(p))}</span>`;
        if (lista.length <= limite + 1) return lista.map(fmt).join(', ');
        const resto = lista.slice(limite);
        const dica = resto.slice(0, 12).map(p => p.email).join(', ') + (resto.length > 12 ? ', …' : '');
        return lista.slice(0, limite).map(fmt).join(', ')
            + `<span class="wm-pessoas-resto" hidden>, ${resto.map(fmt).join(', ')}</span>`
            + `<button type="button" class="wm-pessoas-mais" data-pessoas-mais="${resto.length}" data-rotulo="${esc(opcoes.rotulo || 'pessoas')}" aria-expanded="false"
                aria-label="Mostrar mais ${resto.length} ${esc(opcoes.rotulo || 'pessoas')}" title="${esc(dica)}">+${resto.length}</button>`;
    }
    function alternarPessoas(botao) {
        const resto = botao.previousElementSibling;
        if (!resto || !resto.classList.contains('wm-pessoas-resto')) return;
        const abrir = resto.hidden;
        resto.hidden = !abrir;
        botao.setAttribute('aria-expanded', abrir ? 'true' : 'false');
        botao.textContent = abrir ? 'mostrar menos' : '+' + botao.dataset.pessoasMais;
        botao.setAttribute('aria-label', abrir ? 'Mostrar menos' : `Mostrar mais ${botao.dataset.pessoasMais} ${botao.dataset.rotulo || 'pessoas'}`);
    }

    function iconeAnexo(mime, nome) {
        const ext = (nome.split('.').pop() || '').toLowerCase();
        if (mime.startsWith('image/')) return ['fa-file-image', '#0EA5E9', '#E0F2FE'];
        if (mime === 'application/pdf' || ext === 'pdf') return ['fa-file-pdf', '#DC2626', '#FEE2E2'];
        if (/sheet|excel|csv/.test(mime) || ['xls', 'xlsx', 'csv'].includes(ext)) return ['fa-file-excel', '#16A34A', '#DCFCE7'];
        if (/word|document/.test(mime) || ['doc', 'docx'].includes(ext)) return ['fa-file-word', '#2563EB', '#DBEAFE'];
        if (/presentation|powerpoint/.test(mime) || ['ppt', 'pptx'].includes(ext)) return ['fa-file-powerpoint', '#EA580C', '#FFEDD5'];
        if (/zip|compressed|rar|7z/.test(mime) || ['zip', 'rar', '7z'].includes(ext)) return ['fa-file-zipper', '#7C3AED', '#EDE9FE'];
        if (mime.startsWith('audio/')) return ['fa-file-audio', '#DB2777', '#FCE7F3'];
        if (mime.startsWith('video/')) return ['fa-file-video', '#9333EA', '#F3E8FF'];
        if (mime === 'message/rfc822') return ['fa-envelope', '#F97316', '#FFEDD5'];
        return ['fa-file-lines', '#4B5563', '#F3F4F6'];
    }
    function urlAnexo(msg, a, inline) {
        return URL.anexo + '?' + new URLSearchParams({pasta: msg.pasta, uid: msg.uid, secao: a.secao, inline: inline ? '1' : '0'});
    }

    function desenharLeitura(msg) {
        const papel = pastaAtual().papel;
        const idx = E.lista.findIndex(x => x.uid === msg.uid);
        const remetente = msg.de || {};
        const temCc = (msg.cc || []).length;
        leituraEl.innerHTML = `
        <div class="wm-leitura-barra">
            <button type="button" class="wm-icone-botao md:hidden" data-ler="voltar" title="Voltar"><i class="fas fa-arrow-left"></i></button>
            <button type="button" class="wm-icone-botao" data-ler="arquivo" title="Arquivar (E)"><i class="fas fa-box-archive"></i></button>
            ${papel === 'spam' ? '<button type="button" class="wm-icone-botao" data-ler="nao_spam" title="Não é spam"><i class="fas fa-inbox"></i></button>'
                : '<button type="button" class="wm-icone-botao" data-ler="spam" title="Marcar como spam"><i class="fas fa-shield-virus"></i></button>'}
            ${papel === 'lixeira' ? '<button type="button" class="wm-icone-botao wm-restaurar" data-ler="restaurar" title="Restaurar para a caixa de entrada"><i class="fas fa-trash-arrow-up"></i><span class="hidden lg:inline text-[12px] font-semibold ml-1">Restaurar</span></button>' : ''}
            <button type="button" class="wm-icone-botao" data-ler="lixeira" title="${papel === 'lixeira' ? 'Excluir para sempre' : 'Excluir (#)'}"><i class="far fa-trash-can"></i></button>
            <span class="w-px h-5 mx-1" style="background:var(--wm-borda-forte)"></span>
            <button type="button" class="wm-icone-botao" data-ler="nao_lida" title="Marcar como não lida (U)"><i class="far fa-envelope"></i></button>
            <button type="button" class="wm-icone-botao ${msg.sinalizada ? 'wm-ativo' : ''}" data-ler="estrela" title="${msg.sinalizada ? 'Tirar de Importante (S)' : 'Marcar como Importante (S)'}"><i class="${msg.sinalizada ? 'fas text-amber-500' : 'far'} fa-star"></i></button>
            <button type="button" class="wm-icone-botao" data-ler="mover" title="Mover para…"><i class="fas fa-folder-tree"></i></button>
            <button type="button" class="wm-icone-botao" data-ler="mais" title="Mais"><i class="fas fa-ellipsis-vertical"></i></button>
            <span class="w-px h-5 mx-1" style="background:var(--wm-borda-forte)"></span>
            <button type="button" class="wm-icone-botao wm-responder-barra" data-ler="responder" title="Responder (R)"><i class="fas fa-reply"></i></button>
            <button type="button" class="wm-icone-botao wm-responder-barra" data-ler="todos" title="Responder a todos (A)"><i class="fas fa-reply-all"></i></button>
            <button type="button" class="wm-icone-botao wm-encaminhar wm-responder-barra" data-ler="encaminhar" title="Encaminhar (F)"><i class="fas fa-share"></i><span class="hidden xl:inline text-[12px] font-semibold ml-1">Encaminhar</span></button>
            <div class="ml-auto flex items-center gap-0.5">
                <span class="text-[11px] mr-1 hidden sm:inline" style="color:var(--wm-texto-3)">${idx >= 0 ? `${(E.pagina - 1) * 50 + idx + 1} de ${E.total}` : ''}</span>
                <button type="button" class="wm-icone-botao" data-ler="anterior" title="Mais recente (K)" ${idx <= 0 ? 'disabled' : ''}><i class="fas fa-chevron-up text-xs"></i></button>
                <button type="button" class="wm-icone-botao" data-ler="seguinte" title="Mais antiga (J)" ${idx < 0 || idx >= E.lista.length - 1 ? 'disabled' : ''}><i class="fas fa-chevron-down text-xs"></i></button>
            </div>
        </div>
        <div class="wm-leitura-rolagem"><article class="wm-msg">
            <div class="flex items-start gap-3">
                <h2 class="flex-1">${esc(msg.assunto)}</h2>
                ${msg.sinalizada ? '<span class="wm-selo-importante" id="wmSeloImportante"><i class="fas fa-star"></i>Importante</span>' : ''}
                <span class="text-[11px] font-semibold px-2 py-1 rounded-lg whitespace-nowrap" style="background:var(--wm-fundo);color:var(--wm-texto-2)"><i class="fas ${ICONE_PAPEL[papel] || 'fa-folder'} mr-1"></i>${esc(pastaAtual().nome)}</span>
            </div>
            <div class="wm-remetente">
                ${avatar(remetente)}
                <div class="flex-1 min-w-0">
                    <div class="flex items-baseline gap-2 flex-wrap">
                        <span class="font-bold text-[15px]" style="color:var(--wm-texto)">${esc(nomeDe(remetente))}</span>
                        ${remetente.nome && remetente.email ? `<span class="text-[12px]" style="color:var(--wm-texto-3)">&lt;${esc(remetente.email)}&gt;</span>` : ''}
                    </div>
                    <div class="wm-detalhes mt-0.5">para ${listaPessoas(msg.para, {rotulo: 'destinatários'}) || '—'}${temCc ? ` · cc ${listaPessoas(msg.cc, {limite: 2, rotulo: 'pessoas em cópia'})}` : ''}
                        <button type="button" data-ler="detalhes" class="ml-1" title="Detalhes" aria-label="Detalhes do cabeçalho"><i class="fas fa-caret-down"></i></button></div>
                    <div class="wm-detalhes hidden mt-2 p-3 rounded-xl text-[12px] leading-6" id="wmDetalhes" style="background:var(--wm-fundo)">
                        <div><strong>De:</strong> ${esc(nomeDe(remetente))} &lt;${esc(remetente.email)}&gt;</div>
                        ${(msg.responder_para || []).length ? `<div><strong>Responder para:</strong> ${esc(msg.responder_para.map(p => p.email).join(', '))}</div>` : ''}
                        <div><strong>Para:</strong> ${listaPessoas(msg.para, {completo: true, limite: 5, rotulo: 'destinatários'}) || '—'}</div>
                        ${temCc ? `<div><strong>Cc:</strong> ${listaPessoas(msg.cc, {completo: true, limite: 5, rotulo: 'pessoas em cópia'})}</div>` : ''}
                        <div><strong>Data:</strong> ${esc(dataLonga(msg.data))}</div>
                    </div>
                </div>
                <div class="text-right flex-shrink-0">
                    <p class="text-[12px] font-medium" style="color:var(--wm-texto-2)">${esc(dataCurta(msg.data))}</p>
                    <p class="text-[11px]" style="color:var(--wm-texto-3)">${esc(relativo(msg.data))}</p>
                </div>
            </div>
            ${msg.imagens_bloqueadas ? `<div class="wm-aviso-imagens"><i class="fas fa-shield-alt" style="color:var(--wm-laranja)"></i>
                <span class="flex-1 min-w-[180px]">Imagens externas bloqueadas — elas avisam ao remetente que você abriu o e-mail.</span>
                <button type="button" data-ler="imagens">Mostrar imagens</button></div>` : ''}
            ${(msg.anexos || []).length ? `
            <div class="mt-4 flex items-center justify-between"><p class="text-[13px] font-bold" style="color:var(--wm-texto)"><i class="fas fa-paperclip mr-1.5" style="color:var(--wm-texto-3)"></i>${msg.anexos.length} anexo${msg.anexos.length > 1 ? 's' : ''}</p></div>
            <div class="wm-anexos wm-anexos-topo">${msg.anexos.map(a => {
                const [ic, fg, bg] = iconeAnexo(a.mime, a.nome);
                const ver = a.mime.startsWith('image/') || a.mime === 'application/pdf';
                return `<div class="wm-anexo"><span class="wm-anexo-icone" style="background:${bg};color:${fg}"><i class="fas ${ic}"></i></span>
                    <div class="min-w-0 flex-1"><p class="text-[12.5px] font-semibold truncate" style="color:var(--wm-texto)" title="${esc(a.nome)}">${esc(a.nome)}</p>
                    <p class="text-[11px]" style="color:var(--wm-texto-3)">${esc(tamanho(a.tamanho) || a.mime)}</p></div>
                    ${ver ? `<a class="wm-icone-botao" href="${esc(urlAnexo(msg, a, true))}" target="_blank" rel="noopener" title="Abrir"><i class="far fa-eye"></i></a>` : ''}
                    <a class="wm-icone-botao" href="${esc(urlAnexo(msg, a, false))}" title="Baixar"><i class="fas fa-download"></i></a></div>`;
            }).join('')}</div>` : ''}
            <div class="wm-quadro mt-4"><iframe title="Conteúdo do e-mail" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-modals" referrerpolicy="no-referrer"></iframe></div>
            <div class="wm-responder-rapido">
                <button type="button" class="wm-botao" data-ler="responder"><i class="fas fa-reply"></i>Responder</button>
                ${(msg.para || []).length + (msg.cc || []).length > 1 ? '<button type="button" class="wm-botao" data-ler="todos"><i class="fas fa-reply-all"></i>Responder a todos</button>' : ''}
                <button type="button" class="wm-botao" data-ler="encaminhar"><i class="fas fa-share"></i>Encaminhar</button>
            </div>
            <!-- Histórico da conversa depois do conteúdo (09/12/2026: "O conteudo do email deve vir antes do historico da conversa") -->
            <div id="wmConversa" class="wm-conversa" hidden></div>
        </article></div>`;
        montarIframe($('iframe', leituraEl), msg.documento);
        $('.wm-leitura-rolagem', leituraEl).scrollTop = 0;
        carregarConversa(msg);
    }

    // ── Conversa: a linha do tempo do que chegou e do que foi respondido ──
    // O servidor junta Entrada, Enviados e Arquivo pelo fio do e-mail (Message-ID, In-Reply-To,
    // References) e pelo assunto; aqui ela vira uma linha do tempo na ordem que vem de lá: da mais
    // recente para a mais antiga (08/12/2026: "deve ser ordenada pela mais recente e ir indo para a mais antiga").
    async function carregarConversa(msg) {
        const caixa = document.getElementById('wmConversa');
        if (!caixa) return;
        let d;
        try {
            d = await api(URL.conversa, {params: {pasta: msg.pasta, uid: msg.uid}});
        } catch (e) { return; }                         // sem conversa: a mensagem segue sozinha
        if (!E.msg || E.msg.uid !== msg.uid || !caixa.isConnected) return;
        const itens = d.mensagens || [];
        if (itens.length < 2) return;
        E.conversa = itens;
        const enviadas = itens.filter(m => m.enviada).length;
        const aberta = localStorage.getItem('wmConversaFechada') !== '1';
        caixa.hidden = false;
        caixa.innerHTML = `<button type="button" class="wm-conversa-topo" data-conversa="alternar" aria-expanded="${aberta}">
                <i class="fas fa-comments"></i><span class="font-bold">Linha do tempo da conversa</span>
                <span class="wm-conversa-conta">${itens.length} mensagens · ${itens.length - enviadas} recebida${itens.length - enviadas === 1 ? '' : 's'} · ${enviadas} enviada${enviadas === 1 ? '' : 's'} por você</span>
                <i class="fas fa-chevron-down wm-conversa-seta"></i></button>
            <ol class="wm-conversa-lista" ${aberta ? '' : 'hidden'}>${itens.map((m, i) => {
                const quem = m.enviada ? 'Você respondeu' : nomeDe(m.de);
                const para = m.enviada ? ('para ' + ((m.para || []).map(nomeDe).join(', ') || '—')) : '';
                return `<li class="wm-conversa-item ${m.enviada ? 'wm-enviada' : 'wm-recebida'} ${m.atual ? 'wm-atual' : ''}" data-i="${i}">
                    <span class="wm-conversa-ponto"><i class="fas ${m.enviada ? 'fa-reply' : 'fa-inbox'}"></i></span>
                    <button type="button" class="wm-conversa-cartao" data-conversa="abrir" data-i="${i}" ${m.atual ? 'aria-current="true"' : ''}>
                        <span class="wm-conversa-linha"><strong>${esc(quem)}</strong>${para ? `<span class="wm-conversa-para">${esc(para)}</span>` : ''}
                            ${m.atual ? '<span class="wm-conversa-selo">esta mensagem</span>' : ''}
                            ${m.anexo ? '<i class="fas fa-paperclip text-[10px]" style="color:var(--wm-texto-3)"></i>' : ''}
                            <span class="wm-conversa-data" title="${esc(dataLonga(m.data))}">${esc(dataCurta(m.data))}</span></span>
                        ${m.previa ? `<span class="wm-conversa-previa">${esc(m.previa)}</span>` : ''}
                    </button>
                    <div class="wm-conversa-corpo" hidden></div>
                </li>`;
            }).join('')}</ol>`;
    }
    async function abrirNaConversa(li) {
        const m = (E.conversa || [])[Number(li.dataset.i)];
        const corpo = $('.wm-conversa-corpo', li);
        if (!m || !corpo) return;
        if (m.atual) { const q = $('.wm-quadro', leituraEl); if (q) q.scrollIntoView({behavior: 'smooth', block: 'start'}); return; }
        if (!corpo.hidden) { corpo.hidden = true; li.classList.remove('wm-expandido'); return; }
        corpo.hidden = false;
        li.classList.add('wm-expandido');
        if (corpo.dataset.carregado) return;
        corpo.innerHTML = '<div class="wm-esqueleto" style="height:120px;border-radius:.8rem"></div>';
        try {
            const d = await api(URL.mensagem, {params: {pasta: m.pasta, uid: m.uid, imagens: '0'}});
            const x = d.mensagem;
            corpo.dataset.carregado = '1';
            corpo.innerHTML = `<div class="wm-conversa-cab">${avatar(x.de)}<div class="min-w-0 flex-1">
                    <p class="text-[13px] font-semibold truncate" style="color:var(--wm-texto)">${esc(nomeDe(x.de))} <span class="font-normal" style="color:var(--wm-texto-3)">&lt;${esc(x.de.email)}&gt;</span></p>
                    <p class="text-[11.5px]" style="color:var(--wm-texto-3)">para ${listaPessoas(x.para) || '—'} · ${esc(dataLonga(x.data))}</p></div>
                    <button type="button" class="wm-botao text-[12px]" data-conversa="ir" title="Abrir esta mensagem na pasta ${esc((E.pastas.find(p => p.id === m.pasta) || {}).nome || m.pasta)}"><i class="fas fa-up-right-from-square"></i>Abrir</button></div>
                ${(x.anexos || []).length ? `<div class="wm-anexos wm-anexos-topo">${x.anexos.map(a => {
                    const [ic, fg, bg] = iconeAnexo(a.mime, a.nome);
                    return `<a class="wm-anexo" href="${esc(urlAnexo(x, a, false))}" title="Baixar"><span class="wm-anexo-icone" style="background:${bg};color:${fg}"><i class="fas ${ic}"></i></span>
                        <div class="min-w-0 flex-1"><p class="text-[12.5px] font-semibold truncate" style="color:var(--wm-texto)">${esc(a.nome)}</p>
                        <p class="text-[11px]" style="color:var(--wm-texto-3)">${esc(tamanho(a.tamanho) || a.mime)}</p></div><i class="fas fa-download text-xs" style="color:var(--wm-texto-3)"></i></a>`;
                }).join('')}</div>` : ''}
                <div class="wm-quadro mt-3"><iframe title="Mensagem da conversa" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-modals" referrerpolicy="no-referrer"></iframe></div>`;
            montarIframe($('iframe', corpo), x.documento);
        } catch (e) {
            corpo.innerHTML = `<p class="text-[12.5px] p-3" style="color:var(--wm-texto-3)">${esc(e.message)}</p>`;
        }
    }
    leituraEl.addEventListener('click', ev => {
        const b = ev.target.closest('[data-conversa]');
        if (!b) return;
        const qual = b.dataset.conversa;
        if (qual === 'alternar') {
            const lista = $('.wm-conversa-lista', leituraEl);
            if (!lista) return;
            lista.hidden = !lista.hidden;
            b.setAttribute('aria-expanded', String(!lista.hidden));
            try { localStorage.setItem('wmConversaFechada', lista.hidden ? '1' : '0'); } catch (e) { /* sem storage */ }
        } else if (qual === 'abrir') {
            abrirNaConversa(b.closest('.wm-conversa-item'));
        } else if (qual === 'ir') {
            const m = (E.conversa || [])[Number(b.closest('.wm-conversa-item').dataset.i)];
            if (!m) return;
            if (m.pasta !== E.pasta) irParaPasta(m.pasta, {forcar: true});
            abrirMensagem(m.uid, {ler: true});
        }
    });

    function montarIframe(iframe, documento) {
        iframe.addEventListener('load', () => {
            const doc = iframe.contentDocument;
            if (!doc) return;
            const ajustar = () => { iframe.style.height = Math.max(120, doc.documentElement.scrollHeight + 4) + 'px'; };
            ajustar();
            if (window.ResizeObserver) new ResizeObserver(ajustar).observe(doc.body);
            $$('img', doc).forEach(img => img.addEventListener('load', ajustar));
            // mailto: dentro do e-mail abre o Escrever do portal.
            doc.addEventListener('click', ev => {
                const a = ev.target.closest && ev.target.closest('a[href^="mailto:"]');
                if (!a) return;
                ev.preventDefault();
                const alvo = decodeURIComponent(a.getAttribute('href').slice(7).split('?')[0]);
                abrirCompor({para: alvo.split(',').map(e => ({email: e.trim(), nome: ''})).filter(p => p.email)});
            });
        }, {once: true});
        iframe.srcdoc = documento;
    }

    function fecharLeitura() {
        E.aberta = null; E.msg = null;
        $$('.wm-item.wm-aberto', itensEl).forEach(el => el.classList.remove('wm-aberto'));
        app.dataset.vista = 'lista';
        mostrarVisaoGeral();
    }

    // ── Visão geral ───────────────────────────────────────────────────────
    function saudacao() {
        const h = new Date().getHours();
        return h < 12 ? 'Bom dia' : h < 18 ? 'Boa tarde' : 'Boa noite';
    }
    async function mostrarVisaoGeral(forcar) {
        E.aberta = null;
        const hoje = new Date();
        leituraEl.innerHTML = `<div class="wm-leitura-rolagem"><div class="wm-geral">
            <p class="text-[12px] font-semibold uppercase tracking-wider" style="color:var(--wm-laranja)">${DIAS[hoje.getDay()]}, ${hoje.getDate()} de ${MESES[hoje.getMonth()]}.</p>
            <h2 class="text-2xl font-bold mt-1" style="color:var(--wm-texto)">${saudacao()}, ${esc(CFG.primeiroNome)}!</h2>
            <p class="text-sm mt-1" style="color:var(--wm-texto-3)" id="wmGeralFrase">Juntando o resumo da sua caixa…</p>
            <div class="wm-cards mt-5" id="wmGeralCards">${Array.from({length: 4}, () => '<div class="wm-card"><div class="wm-esqueleto h-9 w-9"></div><div class="wm-esqueleto h-7 w-16 mt-3"></div><div class="wm-esqueleto h-3 w-24 mt-2"></div></div>').join('')}</div>
            <div id="wmGeralResto"></div></div></div>`;
        try {
            if (!E.resumo || forcar) E.resumo = await api(URL.resumo);
            if (E.aberta !== null) return;
            desenharVisaoGeral(E.resumo);
        } catch (e) {
            const frase = document.getElementById('wmGeralFrase');
            if (frase) frase.textContent = 'Não deu para montar o resumo agora: ' + e.message;
            const cards = document.getElementById('wmGeralCards');
            if (cards) cards.innerHTML = '';
        }
    }
    function desenharVisaoGeral(r) {
        const frase = document.getElementById('wmGeralFrase');
        if (!frase) return;
        frase.textContent = r.nao_lidas
            ? `Você tem ${r.nao_lidas} mensage${r.nao_lidas > 1 ? 'ns' : 'm'} não lida${r.nao_lidas > 1 ? 's' : ''}${r.hoje ? ` e recebeu ${r.hoje} hoje` : ''}.`
            : (r.hoje ? `Tudo lido! Chegaram ${r.hoje} mensage${r.hoje > 1 ? 'ns' : 'm'} hoje.` : 'Tudo em dia na caixa de entrada.');
        const card = (num, rotulo, icone, fg, bg, acao) => `<button type="button" class="wm-card" data-geral="${acao}">
            <span class="wm-card-icone" style="background:${bg};color:${fg}"><i class="fas ${icone}"></i></span>
            <p class="wm-card-num">${num}</p><p class="wm-card-rotulo">${rotulo}</p></button>`;
        document.getElementById('wmGeralCards').innerHTML =
            card(r.nao_lidas, 'Não lidas', 'fa-envelope', '#EA580C', '#FFEDD5', 'nao_lidas')
            + card(r.hoje, 'Recebidas hoje', 'fa-sun', '#0284C7', '#E0F2FE', 'hoje')
            + card(r.sinalizadas, 'Importantes', 'fa-star', '#D97706', '#FEF3C7', 'importantes')
            + card(r.total, 'Na caixa de entrada', 'fa-inbox', '#7C3AED', '#EDE9FE', 'entrada');

        const max = Math.max(1, ...r.serie.map(s => s.total));
        const hojeIso = new Date().toISOString().slice(0, 10);
        const semana = r.serie.slice(-7).reduce((a, s) => a + s.total, 0);
        const colunas = r.serie.map((s, i) => {
            const d = new Date(s.dia + 'T12:00:00');
            return `<div class="wm-coluna-g ${s.dia === hojeIso ? 'wm-hoje' : ''}" title="${s.total} em ${d.getDate()}/${d.getMonth() + 1}">
                <em>${s.total}</em><span class="wm-b" style="height:${Math.max(2, s.total / max * 100)}%;animation-delay:${i * 25}ms"></span>
                <small>${DIAS[d.getDay()].slice(0, 1).toUpperCase()}</small></div>`;
        }).join('');
        const maxRem = Math.max(1, ...r.remetentes.map(x => x.total));
        const remetentes = r.remetentes.length ? r.remetentes.map(x => `
            <button type="button" class="flex items-center gap-3 w-full text-left p-1.5 rounded-xl hover:bg-orange-50/50" data-geral-busca="${esc(x.email)}">
                ${avatar(x, '')}<div class="flex-1 min-w-0"><div class="flex justify-between gap-2 text-[13px]"><span class="font-semibold truncate" style="color:var(--wm-texto)">${esc(x.nome || x.email)}</span>
                <span class="font-bold tabular-nums" style="color:var(--wm-texto-2)">${x.total}</span></div>
                <div class="wm-barra mt-1.5"><span style="width:${x.total / maxRem * 100}%"></span></div></div></button>`).join('')
            : '<p class="text-sm py-6 text-center" style="color:var(--wm-texto-3)">Ninguém escreveu nos últimos 30 dias.</p>';
        const recentes = r.recentes.length ? r.recentes.map(m => `
            <button type="button" class="flex items-start gap-3 w-full text-left p-2 rounded-xl hover:bg-orange-50/50" data-geral-abrir="${m.uid}">
                ${avatar(m.de, '')}<div class="flex-1 min-w-0"><div class="flex justify-between gap-2"><span class="text-[13px] font-bold truncate" style="color:var(--wm-texto)">${esc(nomeDe(m.de))}</span>
                <span class="text-[11px] whitespace-nowrap" style="color:var(--wm-laranja-escuro)">${esc(dataCurta(m.data))}</span></div>
                <p class="text-[12.5px] truncate" style="color:var(--wm-texto-2)">${esc(m.assunto)}</p></div></button>`).join('')
            : `<div class="text-center py-6"><i class="fas fa-circle-check text-3xl text-emerald-400"></i><p class="text-sm mt-2" style="color:var(--wm-texto-3)">Nenhuma mensagem esperando por você.</p></div>`;
        const pastas = E.pastas.filter(p => p.total).map(p => `<button type="button" class="wm-chip" data-geral-pasta="${esc(p.id)}">
            <i class="fas ${ICONE_PAPEL[p.papel] || 'fa-folder'} mr-1 opacity-70"></i>${esc(p.nome)} <span class="opacity-60 ml-1">${p.total}</span></button>`).join('');
        const importantes = (r.importantes || []).length ? (r.importantes || []).map(m => `
            <button type="button" class="wm-importante ${m.lida ? '' : 'wm-nao-lida'}" data-geral-abrir="${m.uid}">
                ${avatar(m.de, '')}
                <div class="flex-1 min-w-0">
                    <div class="flex items-baseline justify-between gap-2">
                        <span class="text-[13px] font-semibold truncate" style="color:var(--wm-texto)">${m.lida ? '' : '<span class="wm-ponto inline-block mr-1.5 align-middle"></span>'}${esc(nomeDe(m.de))}</span>
                        <span class="text-[11px] whitespace-nowrap" style="color:var(--wm-texto-3)">${esc(dataCurta(m.data))}</span>
                    </div>
                    <p class="text-[13px] font-semibold truncate mt-0.5" style="color:var(--wm-texto-2)">${esc(m.assunto)}${m.anexo ? ' <i class="fas fa-paperclip text-[10px] ml-1" style="color:var(--wm-texto-3)"></i>' : ''}</p>
                    ${m.previa ? `<p class="wm-importante-previa">${esc(m.previa)}</p>` : ''}
                </div>
                <i class="fas fa-star text-amber-400 text-sm mt-1"></i>
            </button>`).join('')
            : `<div class="text-center py-7 px-4"><span class="inline-flex w-11 h-11 rounded-2xl items-center justify-center text-lg" style="background:#FEF3C7;color:#D97706"><i class="far fa-star"></i></span>
                <p class="text-sm font-semibold mt-2" style="color:var(--wm-texto)">Nenhum e-mail marcado como Importante</p>
                <p class="text-[12px] mt-1" style="color:var(--wm-texto-3)">Toque na <i class="far fa-star"></i> de uma mensagem (ou aperte <span class="wm-kbd">S</span>) para ela aparecer aqui.</p></div>`;
        document.getElementById('wmGeralResto').innerHTML = `
            <section class="wm-painel mt-3 wm-painel-importantes">
                <div class="flex items-center justify-between gap-2">
                    <h3><i class="fas fa-star" style="color:#F59E0B"></i>Importantes
                        <span class="font-normal text-[11px]" style="color:var(--wm-texto-3)">${r.sinalizadas ? `${r.sinalizadas} na caixa de entrada${r.importantes.filter(m => !m.lida).length ? ` · ${r.importantes.filter(m => !m.lida).length} sem ler` : ''}` : ''}</span></h3>
                    ${r.sinalizadas > (r.importantes || []).length ? `<button type="button" class="text-[12px] font-semibold" style="color:var(--wm-laranja-escuro)" data-geral="importantes">ver todos (${r.sinalizadas})</button>` : ''}
                </div>
                <div class="wm-importantes mt-2">${importantes}</div>
            </section>
            <div class="wm-geral-linha">
                <section class="wm-painel wm-largo"><div class="flex items-center justify-between"><h3><i class="fas fa-chart-column" style="color:var(--wm-laranja)"></i>Chegadas nos últimos 14 dias</h3>
                    <span class="text-[12px]" style="color:var(--wm-texto-3)">${semana} nos últimos 7 dias</span></div>
                    <div class="wm-grafico">${colunas}</div></section>
                <section class="wm-painel wm-estreito"><h3><i class="fas fa-user-group" style="color:var(--wm-laranja)"></i>Quem mais te escreveu <span class="font-normal text-[11px]" style="color:var(--wm-texto-3)">30 dias</span></h3>
                    <div class="mt-2 space-y-0.5">${remetentes}</div></section>
            </div>
            <div class="wm-geral-linha">
                <section class="wm-painel wm-largo"><div class="flex items-center justify-between"><h3><i class="fas fa-bell" style="color:var(--wm-laranja)"></i>Esperando sua leitura</h3>
                    ${r.nao_lidas > r.recentes.length ? `<button type="button" class="text-[12px] font-semibold" style="color:var(--wm-laranja-escuro)" data-geral="nao_lidas">ver todas (${r.nao_lidas})</button>` : ''}</div>
                    <div class="mt-2 space-y-0.5">${recentes}</div></section>
                <section class="wm-painel wm-estreito"><h3><i class="fas fa-folder-tree" style="color:var(--wm-laranja)"></i>Pastas</h3>
                    <div class="flex flex-wrap gap-1.5 mt-3">${pastas || '<span class="text-sm" style="color:var(--wm-texto-3)">—</span>'}</div>
                    ${r.quota ? `<div class="mt-4"><div class="flex justify-between text-[12px] mb-1.5" style="color:var(--wm-texto-2)"><span>Espaço usado</span><span>${tamanho(r.quota.usado)} de ${tamanho(r.quota.limite)}</span></div>
                        <div class="wm-barra"><span style="width:${Math.min(100, r.quota.pct)}%"></span></div></div>` : ''}
                    <div class="mt-4 pt-3 border-t text-[12px] leading-6" style="border-color:var(--wm-borda);color:var(--wm-texto-3)">
                        <span class="wm-kbd">C</span> escrever · <span class="wm-kbd">/</span> buscar · <span class="wm-kbd">J</span><span class="wm-kbd">K</span> navegar · <span class="wm-kbd">?</span> todos os atalhos</div></section>
            </div>`;
        if (r.quota) {
            document.getElementById('wmQuota').hidden = false;
            document.getElementById('wmQuotaTexto').textContent = `${Math.round(r.quota.pct)}%`;
            document.getElementById('wmQuotaBarra').style.width = Math.min(100, r.quota.pct) + '%';
        }
    }

    // ── Ações ─────────────────────────────────────────────────────────────
    const SAI_DA_LISTA = new Set(['arquivo', 'lixeira', 'spam', 'nao_spam', 'mover', 'apagar', 'restaurar']);
    const INVERSA = {lida: 'nao_lida', nao_lida: 'lida', sinalizar: 'tirar_sinal', tirar_sinal: 'sinalizar'};
    const TEXTO_ACAO = {arquivo: 'Arquivada', lixeira: 'Movida para a lixeira', spam: 'Marcada como spam', nao_spam: 'Devolvida para a caixa de entrada',
        restaurar: 'Restaurada para a caixa de entrada',
        mover: 'Movida', apagar: 'Excluída para sempre', lida: 'Marcada como lida', nao_lida: 'Marcada como não lida',
        sinalizar: 'Marcada como Importante', tirar_sinal: 'Tirada de Importante'};

    async function executarAcao(acao, uids, destino, opcoes) {
        opcoes = opcoes || {};
        uids = Array.from(uids);
        if (!uids.length) return;
        if (E.pasta === '*') {
            // Na busca em todas as pastas cada mensagem é de uma pasta: abra a mensagem para agir nela.
            aviso('Abra a mensagem para arquivar, mover ou apagar: na busca em todas as pastas a lista é só para achar.', {erro: true});
            return;
        }
        const pastaDaAcao = E.pasta;
        let qual = acao;
        if (acao === 'lixeira' && pastaAtual().papel === 'lixeira') {
            if (!confirm(uids.length > 1 ? `Excluir ${uids.length} mensagens para sempre?` : 'Excluir esta mensagem para sempre?')) return;
            qual = 'apagar';
        }
        const aberta = E.aberta;
        const proxima = (() => {
            if (!aberta || !uids.includes(aberta)) return null;
            const i = E.lista.findIndex(m => m.uid === aberta);
            const resto = E.lista.filter(m => !uids.includes(m.uid));
            return resto[Math.min(i, resto.length - 1)] || null;
        })();
        // Otimista: a tela muda na hora; se o servidor recusar, a lista volta.
        if (SAI_DA_LISTA.has(qual)) {
            E.lista = E.lista.filter(m => !uids.includes(m.uid));
            E.total = Math.max(0, E.total - uids.length);
            uids.forEach(u => E.marcadas.delete(u));
            desenharLista();
            if (aberta && uids.includes(aberta)) {
                if (proxima && window.innerWidth >= 768) abrirMensagem(proxima.uid);
                else fecharLeitura();
            }
        } else {
            uids.forEach(u => {
                const m = msgDaLista(u);
                if (!m) return;
                if (qual === 'lida') m.lida = true;
                if (qual === 'nao_lida') m.lida = false;
                if (qual === 'sinalizar') m.sinalizada = true;
                if (qual === 'tirar_sinal') m.sinalizada = false;
                redesenharItem(u);
            });
            atualizarLote();
        }
        try {
            const d = await api(URL.acao, {method: 'POST', json: {pasta: pastaDaAcao, uids: uids, acao: qual, destino: destino || ''}});
            // Ctrl+Z: o caminho de volta (mensagens que mudaram de pasta vêm com o UID novo do servidor).
            let volta = null;
            if (!opcoes.semDesfazer) {
                if (INVERSA[qual]) volta = {acao: INVERSA[qual], pasta: pastaDaAcao, uids: uids};
                else if (d.desfazer && (d.desfazer.uids || []).length) volta = {acao: 'mover', pasta: d.desfazer.pasta, uids: d.desfazer.uids, destino: d.desfazer.destino, origem: pastaDaAcao};
                if (volta) {
                    volta.rotulo = TEXTO_ACAO[qual] || 'Ação';
                    volta.qtd = uids.length;
                    E.desfazer.push(volta);
                    if (E.desfazer.length > 20) E.desfazer.shift();
                }
            }
            if (d.desfazer && d.desfazer.pasta === 'INBOX') acertarNovidades();
            if (TEXTO_ACAO[qual] && !opcoes.calado) {
                const nome = destino ? (E.pastas.find(p => p.id === destino) || {}).nome : '';
                aviso((uids.length > 1 ? `${uids.length} mensagens: ` : '') + TEXTO_ACAO[qual].toLowerCase().replace(/^./, c => c.toUpperCase()) + (nome ? ` para ${nome}` : ''),
                    volta ? {acao: {rotulo: 'Desfazer', fn: desfazer}} : (qual === 'apagar' ? {icone: 'fa-trash-can'} : null));
            }
            E.resumo = null;
            recarregarPastas();
            if (SAI_DA_LISTA.has(qual) && E.lista.length < 10 && E.total > E.lista.length) carregarLista({silencioso: true});
        } catch (e) {
            aviso(e.message, {erro: true});
            carregarLista({silencioso: true});
        }
    }

    // O que a própria pessoa pôs de volta na entrada ganha UID novo: acerta o "até onde já vi"
    // para não aparecer como "nova mensagem".
    async function acertarNovidades() {
        try { const d = await api(URL.novidades); E.uidnext = d.uidnext; E.ultimoTotal = d.total; } catch (e) { /* na próxima volta */ }
    }

    // Ctrl+Z (ou o "Desfazer" do aviso): volta a última ação — o que mudou de pasta volta para
    // a pasta de onde saiu; lida/não lida e Importante voltam ao que eram. Excluir para sempre não volta.
    let desfazendo = false;
    async function desfazer() {
        const v = E.desfazer.pop();
        if (!v) { aviso('Nada para desfazer', {icone: 'fa-rotate-left'}); return; }
        if (desfazendo) { E.desfazer.push(v); return; }
        desfazendo = true;
        try {
            if (v.acao === 'mover') {
                await api(URL.acao, {method: 'POST', json: {pasta: v.pasta, uids: v.uids, acao: 'mover', destino: v.destino}});
                if (v.destino === 'INBOX') await acertarNovidades();
                E.resumo = null;
                recarregarPastas();
                if (E.pasta === v.destino || E.pasta === v.pasta) await carregarLista({silencioso: true});
            } else if (v.pasta === E.pasta) {
                await executarAcao(v.acao, v.uids, '', {semDesfazer: true, calado: true});
            } else {
                await api(URL.acao, {method: 'POST', json: {pasta: v.pasta, uids: v.uids, acao: v.acao, destino: ''}});
                recarregarPastas();
            }
            aviso(`Desfeito: ${v.rotulo.toLowerCase()}` + (v.qtd > 1 ? ` (${v.qtd} mensagens)` : ''), {icone: 'fa-rotate-left'});
        } catch (e) {
            aviso('Não deu para desfazer: ' + e.message, {erro: true});
        } finally {
            desfazendo = false;
        }
    }

    // ── Menus ─────────────────────────────────────────────────────────────
    let menuAberto = null;
    function fecharMenu() { if (menuAberto) { menuAberto.remove(); menuAberto = null; } }
    function abrirMenu(ancora, opcoes) {
        fecharMenu();
        const menu = cria('<div class="wm-menu" role="menu"></div>');
        opcoes.forEach(o => {
            if (o === '-') { menu.appendChild(cria('<div class="my-1 border-t" style="border-color:var(--wm-borda)"></div>')); return; }
            const b = cria(`<button type="button" role="menuitem"><i class="${o.icone}"></i><span></span></button>`);
            b.querySelector('span').textContent = o.rotulo;
            b.addEventListener('click', () => { fecharMenu(); o.fn(); });
            menu.appendChild(b);
        });
        document.body.appendChild(menu);
        const r = ancora.getBoundingClientRect();
        const largura = menu.offsetWidth, altura = menu.offsetHeight;
        menu.style.left = Math.max(8, Math.min(r.left, window.innerWidth - largura - 8)) + 'px';
        menu.style.top = (r.bottom + altura + 8 > window.innerHeight ? Math.max(8, r.top - altura - 6) : r.bottom + 6) + 'px';
        menuAberto = menu;
    }
    function opcoesMover(uids) {
        return E.pastas.filter(p => p.id !== E.pasta).map(p => ({
            rotulo: p.caminho && !p.papel ? p.caminho : p.nome, icone: 'fas ' + (ICONE_PAPEL[p.papel] || 'fa-folder'),
            fn: () => executarAcao('mover', uids, p.id),
        }));
    }
    document.addEventListener('click', ev => {
        if (menuAberto && !menuAberto.contains(ev.target) && !ev.target.closest('[data-ler="mais"],[data-ler="mover"],[data-lote="mais"],[data-pasta-menu]')) fecharMenu();
    });

    // ── Modais ────────────────────────────────────────────────────────────
    function modal(html) {
        const fundo = cria(`<div class="wm-fundo-modal"><div class="wm-modal">${html}</div></div>`);
        fundo.addEventListener('click', ev => { if (ev.target === fundo || ev.target.closest('[data-fechar]')) fundo.remove(); });
        document.body.appendChild(fundo);
        return fundo;
    }
    function mostrarAtalhos() {
        const linha = (teclas, texto) => `<div class="flex items-center justify-between py-1.5 text-[13px]"><span style="color:var(--wm-texto-2)">${texto}</span><span class="flex gap-1">${teclas.map(t => `<span class="wm-kbd">${t}</span>`).join('')}</span></div>`;
        modal(`<div class="p-6"><div class="flex items-center justify-between"><h3 class="text-lg font-bold"><i class="far fa-keyboard mr-2" style="color:var(--wm-laranja)"></i>Atalhos do teclado</h3>
            <button type="button" class="wm-icone-botao" data-fechar><i class="fas fa-xmark"></i></button></div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-8 mt-4">
            <div>${linha(['C'], 'Escrever') + linha(['/'], 'Buscar') + linha(['J'], 'Mensagem mais antiga') + linha(['K'], 'Mensagem mais recente') + linha(['Enter'], 'Abrir') + linha(['Esc'], 'Fechar / voltar') + linha(['X'], 'Selecionar')}</div>
            <div>${linha(['R'], 'Responder') + linha(['A'], 'Responder a todos') + linha(['F'], 'Encaminhar (com várias marcadas, vão juntas)') + linha(['E'], 'Arquivar') + linha(['#'], 'Excluir') + linha(['S'], 'Marcar como Importante') + linha(['U'], 'Marcar como não lida') + linha(['Ctrl', 'Z'], 'Desfazer a última ação') + linha(['Ctrl', 'Enter'], 'Enviar (ao escrever)')}</div>
            </div></div>`);
    }

    function mostrarConfiguracoes() {
        const fundo = modal(`<form class="p-6" id="wmFormPrefs">
            <div class="flex items-center justify-between"><h3 class="text-lg font-bold"><i class="fas fa-gear mr-2" style="color:var(--wm-laranja)"></i>Configurações do e-mail</h3>
            <button type="button" class="wm-icone-botao" data-fechar><i class="fas fa-xmark"></i></button></div>
            <div class="mt-5"><label class="wm-rotulo">Conta</label>
                <div class="flex items-center gap-3 p-3 rounded-xl" style="background:var(--wm-fundo)"><span class="wm-avatar wm-avatar-eu">${esc(iniciais(CFG.nome, CFG.email))}</span>
                <div class="min-w-0"><p class="text-sm font-semibold truncate">${esc(CFG.email)}</p><p class="text-[12px]" style="color:var(--wm-texto-3)">Ligado ao seu usuário do portal · senha cifrada</p></div></div></div>
            <div class="mt-4"><label class="wm-rotulo" for="wmPrefNome">Nome que aparece para quem recebe</label>
                <input class="wm-campo" id="wmPrefNome" maxlength="150" value="${esc(CFG.nome === CFG.email ? '' : CFG.nome)}" placeholder="Seu nome"></div>
            <div class="mt-4"><div class="flex items-center justify-between"><label class="wm-rotulo">Assinatura</label>
                <button type="button" class="text-[12px] font-semibold" style="color:var(--wm-laranja-escuro)" id="wmPrefModelo"><i class="fas fa-wand-magic-sparkles mr-1"></i>assinatura padrão da Rede Confiança</button></div>
                <div class="wm-modelo-assinatura" id="wmModeloCampos" hidden>
                    <input class="wm-campo" id="wmModNome" maxlength="80" placeholder="Nome">
                    <input class="wm-campo" id="wmModCargo" maxlength="80" placeholder="Cargo">
                    <input class="wm-campo" id="wmModTel" maxlength="30" placeholder="Telefone (opcional)" inputmode="tel">
                    <button type="button" class="wm-botao-primario" id="wmModAplicar"><i class="fas fa-check"></i>Usar</button>
                </div>
                <div class="border rounded-xl overflow-hidden" style="border-color:var(--wm-borda-forte)">
                    <div class="wm-ferramentas" data-alvo="wmPrefAssinatura"><button type="button" data-cmd="bold" title="Negrito"><i class="fas fa-bold"></i></button>
                    <button type="button" data-cmd="italic" title="Itálico"><i class="fas fa-italic"></i></button><button type="button" data-cmd="createLink" title="Link"><i class="fas fa-link"></i></button></div>
                    <div class="wm-editor" id="wmPrefAssinatura" contenteditable="true" style="min-height:110px;max-height:220px" data-placeholder="Sua assinatura"></div></div>
                <p class="text-[11px] mt-1.5" style="color:var(--wm-texto-3)">Entra sozinha no fim de cada mensagem nova, resposta e encaminhamento. A logo vai dentro do e-mail (aparece para quem recebe).</p></div>
            <div class="mt-4"><label class="wm-rotulo">Avisos</label>
                <label class="wm-interruptor"><input type="checkbox" id="wmPrefAvisar" ${CFG.avisarNovos ? 'checked' : ''}>
                    <span><strong>Avisar quando chegar e-mail</strong><br><small>Notificação no celular (app do portal) e no computador, mesmo com o portal fechado.</small></span></label>
                <button type="button" class="wm-botao mt-2 text-[12.5px]" id="wmPrefPermitir"><i class="fas fa-bell"></i><span>Permitir notificações neste aparelho</span></button>
                <p class="text-[11px] mt-1" style="color:var(--wm-texto-3)" id="wmPrefPermissao"></p></div>
            <div class="mt-4"><label class="wm-rotulo">Pastas e regras</label>
                <button type="button" class="wm-botao text-[12.5px]" id="wmPrefOrganizar"><i class="fas fa-folder-tree"></i><span>Organizar pastas e regras (para onde cada e-mail vai)</span></button></div>
            <div class="flex items-center justify-between gap-3 mt-6 pt-5 border-t flex-wrap" style="border-color:var(--wm-borda)">
                <button type="button" id="wmDesconectar" class="text-[13px] font-semibold text-red-600 hover:underline"><i class="fas fa-power-off mr-1"></i>Desconectar e apagar a senha</button>
                <div class="flex gap-2"><button type="button" class="wm-botao" data-fechar>Cancelar</button>
                <button type="submit" class="wm-botao-primario"><i class="fas fa-check"></i>Salvar</button></div></div></form>`);
        const editor = $('#wmPrefAssinatura', fundo);
        editor.innerHTML = ASSINATURA || ASSINATURA_PADRAO;
        // Assinatura padrão: o mesmo modelo do webmail do servidor (logo + nome, cargo, e-mail, telefone e endereço).
        const campos = $('#wmModeloCampos', fundo);
        $('#wmPrefModelo', fundo).addEventListener('click', () => {
            campos.hidden = !campos.hidden;
            if (!campos.hidden) {
                const nome = $('#wmModNome', fundo);
                if (!nome.value) nome.value = CFG.nomeCompleto || (CFG.nome === CFG.email ? '' : CFG.nome);
                if (!$('#wmModCargo', fundo).value) $('#wmModCargo', fundo).value = CFG.cargo || '';
                nome.focus();
            }
        });
        $('#wmModAplicar', fundo).addEventListener('click', async () => {
            try {
                const d = await api(URL.assinatura, {params: {nome: $('#wmModNome', fundo).value, cargo: $('#wmModCargo', fundo).value, telefone: $('#wmModTel', fundo).value}});
                editor.innerHTML = d.html;
                campos.hidden = true;
            } catch (e) { aviso(e.message, {erro: true}); }
        });
        // Permissão de notificação do navegador (e inscrição no push do portal, quando ele tem).
        const textoPermissao = () => {
            const el = $('#wmPrefPermissao', fundo);
            if (!el) return;
            if (!('Notification' in window)) { el.textContent = 'Este navegador não mostra notificações. No celular, use o app do portal.'; return; }
            el.textContent = Notification.permission === 'granted' ? 'Notificações permitidas neste aparelho.'
                : Notification.permission === 'denied' ? 'Bloqueadas neste navegador: libere no cadeado da barra de endereço.' : 'Ainda não permitidas neste aparelho.';
            $('#wmPrefPermitir', fundo).hidden = Notification.permission === 'granted' && !!(window.isPushSubscribed && window.isPushSubscribed());
        };
        textoPermissao();
        $('#wmPrefPermitir', fundo).addEventListener('click', async () => {
            try {
                if (window.requestPushPermission) window.requestPushPermission();
                else if ('Notification' in window) await Notification.requestPermission();
            } catch (e) { /* o navegador recusou o pedido */ }
            setTimeout(textoPermissao, 1500);
        });
        $('#wmPrefOrganizar', fundo).addEventListener('click', () => { fundo.remove(); mostrarOrganizar(); });
        $('#wmDesconectar', fundo).addEventListener('click', () => {
            if (!confirm(`Desconectar ${CFG.email} do portal? A senha guardada é apagada e você precisará entrar de novo para usar esta caixa aqui. Os outros e-mails ligados continuam. (Seus e-mails continuam no servidor.)`)) return;
            const f = cria(`<form method="post" action="${esc(URL.desconectar)}"><input type="hidden" name="csrfmiddlewaretoken" value="${esc(tokenCsrf())}"><input type="hidden" name="conta" value="${esc(CFG.conta || '')}"></form>`);
            document.body.appendChild(f);
            f.submit();
        });
        $('#wmFormPrefs', fundo).addEventListener('submit', async ev => {
            ev.preventDefault();
            const form = new FormData();
            form.append('nome_exibicao', $('#wmPrefNome', fundo).value);
            form.append('assinatura', editor.innerHTML);
            form.append('avisar_novos', $('#wmPrefAvisar', fundo).checked ? '1' : '0');
            try {
                const d = await api(URL.preferencias, {method: 'POST', form: form});
                ASSINATURA = d.assinatura;
                CFG.nome = d.nome_exibicao || CFG.email;
                CFG.avisarNovos = !!d.avisar_novos;
                fundo.remove();
                aviso('Configurações salvas');
            } catch (e) { aviso(e.message, {erro: true}); }
        });
    }

    async function novaPasta() {
        const nome = prompt('Nome da nova pasta:');
        if (!nome || !nome.trim()) return;
        const form = new FormData();
        form.append('nome', nome.trim());
        try {
            await api(URL.criarPasta, {method: 'POST', form: form});
            aviso(`Pasta “${nome.trim()}” criada`);
            carregarPastas();
        } catch (e) { aviso(e.message, {erro: true}); }
    }

    // ── Organizar: pastas e regras (05/12/2026) ───────────────────────────
    // Pedido: "Configurar corretamente as pastas pra ficar organizado, não tem a opção de configurar,
    // configurar se sempre os emails daquele endereço especifico vai ir para a pasta e essas coisas".
    // Pastas da pessoa: criar (também dentro de outra), renomear e apagar (só vazia); as do sistema
    // (Entrada, Enviados, Rascunhos, Lixeira, Spam, Arquivo) ficam como estão. Regras: "e-mails de
    // <endereço ou domínio> vão sempre para a pasta X" — a caixa de entrada aplica sozinha ao listar.
    function nomeDaPasta(p) { return p.papel ? p.nome : (p.caminho || p.nome); }
    function pastaPorId(id) { return E.pastas.find(p => p.id === id); }
    // Destinos de regra: as pastas da pessoa primeiro; das do sistema, só Arquivo, Spam e Lixeira
    // (e-mail que chega não tem por que ir para Enviados ou Rascunhos).
    function opcoesDestino(selecionada) {
        const opcao = p => `<option value="${esc(p.id)}" ${p.id === selecionada ? 'selected' : ''}>${esc(nomeDaPasta(p))}</option>`;
        const minhas = E.pastas.filter(p => !p.papel), sistema = E.pastas.filter(p => ['arquivo', 'spam', 'lixeira'].includes(p.papel));
        return `<option value="" disabled ${selecionada && pastaPorId(selecionada) ? '' : 'selected'}>Escolha a pasta…</option>`
            + (minhas.length ? `<optgroup label="Suas pastas">${minhas.map(opcao).join('')}</optgroup>` : '')
            + (sistema.length ? `<optgroup label="Do sistema">${sistema.map(opcao).join('')}</optgroup>` : '');
    }
    function textoRegra(r) {
        const pasta = pastaPorId(r.pasta);
        return `E-mails ${r.dominio ? 'do domínio' : 'de'} <strong>${esc(r.remetente)}</strong>`
            + (r.assunto ? ` com “${esc(r.assunto)}” no assunto` : '')
            + ` <i class="fas fa-arrow-right text-[10px] mx-0.5" style="color:var(--wm-texto-3)" aria-hidden="true"></i><span class="sr-only">vão para</span> `
            + `<strong>${esc(pasta ? nomeDaPasta(pasta) : (r.pasta_nome || r.pasta))}</strong>`
            + (pasta ? '' : ' <span class="wm-org-alerta"><i class="fas fa-triangle-exclamation"></i>a pasta não existe mais</span>');
    }
    // "Nova pasta…" ao lado da escolha do destino: cria e já deixa escolhida.
    async function novaPastaPara(select) {
        const nome = prompt('Nome da nova pasta:');
        if (!nome || !nome.trim()) return;
        const form = new FormData();
        form.append('nome', nome.trim());
        try {
            const d = await api(URL.criarPasta, {method: 'POST', form: form});
            await carregarPastas();
            select.innerHTML = opcoesDestino(d.id);
            aviso(`Pasta “${nome.trim()}” criada`);
        } catch (e) { aviso(e.message, {erro: true}); }
    }
    async function depoisDeMover(movidas) {
        if (!movidas) return;
        carregarPastas();
        if (E.pasta === 'INBOX') carregarLista({silencioso: E.lista.length > 0});
    }

    async function mostrarOrganizar() {
        await carregarPastas();
        let regras = [];
        const fundo = modal(`<div class="p-6 wm-org" id="wmOrganizar">
            <div class="flex items-center justify-between"><h3 class="text-lg font-bold"><i class="fas fa-folder-tree mr-2" style="color:var(--wm-laranja)"></i>Pastas e regras</h3>
            <button type="button" class="wm-icone-botao" data-fechar aria-label="Fechar"><i class="fas fa-xmark"></i></button></div>

            <h4 class="wm-org-titulo mt-5">Suas pastas</h4>
            <p class="wm-org-ajuda">As pastas do sistema ficam como estão. As suas dá para subir e descer, configurar (nome, onde fica, cor, número, esconder), renomear e, vazias, apagar.</p>
            <div class="wm-org-lista" id="wmOrgPastas"></div>
            <form class="wm-org-form mt-2" id="wmOrgNovaPasta" autocomplete="off">
                <input class="wm-campo" name="nome" maxlength="80" required placeholder="Nome da nova pasta" aria-label="Nome da nova pasta">
                <select class="wm-campo" name="pai" aria-label="Onde criar"><option value="">no primeiro nível</option>
                    ${E.pastas.filter(p => !p.papel).map(p => `<option value="${esc(p.id)}">dentro de ${esc(nomeDaPasta(p))}</option>`).join('')}</select>
                <button type="submit" class="wm-botao-primario"><i class="fas fa-folder-plus"></i>Criar</button>
            </form>

            <h4 class="wm-org-titulo mt-7">Regras: para onde cada e-mail vai</h4>
            <p class="wm-org-ajuda">Valem para a caixa de entrada: o que chegar do remetente vai direto para a pasta escolhida.
                Use o e-mail completo (nome@empresa.com) ou só o domínio (empresa.com) para pegar todo mundo de lá.</p>
            <div class="wm-org-lista" id="wmOrgRegras"><div class="wm-esqueleto h-10"></div></div>
            <form class="wm-org-regra mt-3" id="wmOrgNovaRegra" autocomplete="off">
                <div><label class="wm-rotulo" for="wmOrgRemetente">E-mails de</label>
                    <input class="wm-campo" id="wmOrgRemetente" name="remetente" maxlength="254" required placeholder="nome@empresa.com ou empresa.com"></div>
                <div><label class="wm-rotulo" for="wmOrgAssunto">Com o assunto contendo <span style="font-weight:400;color:var(--wm-texto-3)">(opcional)</span></label>
                    <input class="wm-campo" id="wmOrgAssunto" name="assunto" maxlength="200" placeholder="ex.: Boleto"></div>
                <div><label class="wm-rotulo" for="wmOrgPasta">Vão sempre para a pasta</label>
                    <div class="flex gap-2"><select class="wm-campo" id="wmOrgPasta" name="pasta" required>${opcoesDestino('')}</select>
                    <button type="button" class="wm-botao whitespace-nowrap" data-org="nova-pasta-destino" title="Criar uma pasta nova para esta regra"><i class="fas fa-folder-plus"></i><span class="hidden sm:inline">Nova</span></button></div></div>
                <label class="wm-interruptor"><input type="checkbox" name="aplicar" checked>
                    <span><strong>Mover também os que já estão na caixa de entrada</strong><br><small>Sem marcar, a regra vale só para o que chegar daqui para a frente.</small></span></label>
                <div class="flex justify-end"><button type="submit" class="wm-botao-primario"><i class="fas fa-plus"></i>Criar regra</button></div>
            </form>
            <div class="flex items-center justify-between gap-3 mt-6 pt-5 border-t flex-wrap" style="border-color:var(--wm-borda)">
                <button type="button" class="wm-botao" id="wmOrgAplicar"><i class="fas fa-wand-magic-sparkles"></i>Aplicar agora às mensagens que já estão na caixa</button>
                <button type="button" class="wm-botao" data-fechar>Fechar</button></div>
        </div>`);
        $('.wm-modal', fundo).classList.add('wm-modal-largo');

        function desenharPastasOrg() {
            const usadas = {};
            regras.forEach(r => { usadas[r.pasta] = (usadas[r.pasta] || 0) + 1; });
            $('#wmOrgPastas', fundo).innerHTML = E.pastas.map(p => {
                const sistema = !!p.papel;
                const recuo = sistema ? '' : `style="padding-left:${0.7 + Math.min(p.nivel, 4) * 0.9}rem"`;
                const qtd = `<span class="wm-org-qtd" title="${p.total} mensage${p.total === 1 ? 'm' : 'ns'}">${p.total || 0}</span>`;
                const acoes = sistema
                    ? '<span class="wm-org-selo" title="Pasta do sistema: não muda de nome nem pode ser apagada"><i class="fas fa-lock"></i>do sistema</span>'
                    : `<button type="button" class="wm-icone-botao" data-org="subir" data-id="${esc(p.id)}" title="Subir" aria-label="Subir a pasta ${esc(p.nome)}"><i class="fas fa-arrow-up"></i></button>
                       <button type="button" class="wm-icone-botao" data-org="descer" data-id="${esc(p.id)}" title="Descer" aria-label="Descer a pasta ${esc(p.nome)}"><i class="fas fa-arrow-down"></i></button>
                       <button type="button" class="wm-icone-botao" data-org="configurar" data-id="${esc(p.id)}" title="Configurar: nome, onde fica, cor, número, esconder" aria-label="Configurar a pasta ${esc(p.nome)}"><i class="fas fa-sliders"></i></button>
                       <button type="button" class="wm-icone-botao" data-org="renomear" data-id="${esc(p.id)}" title="Renomear" aria-label="Renomear a pasta ${esc(p.nome)}"><i class="fas fa-pen"></i></button>
                       <button type="button" class="wm-icone-botao" data-org="apagar" data-id="${esc(p.id)}" ${p.total ? 'aria-disabled="true"' : ''}
                           title="${p.total ? 'Esvazie a pasta antes de apagar' : 'Apagar a pasta'}" aria-label="Apagar a pasta ${esc(p.nome)}"><i class="far fa-trash-can"></i></button>`;
                return `<div class="wm-org-item" ${recuo}><i class="fas ${ICONE_PAPEL[p.papel] || 'fa-folder'} wm-org-icone"></i>
                    <span class="flex-1 min-w-0 truncate" title="${esc(p.caminho || p.nome)}">${esc(p.nome)}</span>
                    ${usadas[p.id] ? `<span class="wm-org-selo" title="Regras que mandam e-mails para esta pasta"><i class="fas fa-filter"></i>${usadas[p.id]}</span>` : ''}
                    ${qtd}${acoes}</div>`;
            }).join('');
        }
        function desenharRegras() {
            const caixa = $('#wmOrgRegras', fundo);
            if (!regras.length) {
                caixa.innerHTML = '<p class="wm-org-vazio"><i class="fas fa-filter mr-1"></i>Nenhuma regra ainda. Crie abaixo ou, com um e-mail aberto, use <strong>⋮ › Sempre mover e-mails deste remetente para…</strong></p>';
                return;
            }
            caixa.innerHTML = regras.map(r => `<div class="wm-org-item ${r.ativa ? '' : 'wm-org-desligada'}">
                <input type="checkbox" class="wm-org-chave" data-org="ativa" data-id="${r.id}" ${r.ativa ? 'checked' : ''} aria-label="Regra ligada" title="${r.ativa ? 'Ligada — desmarque para pausar' : 'Pausada — marque para ligar'}">
                <div class="flex-1 min-w-0 text-[13px] leading-5"><div>${textoRegra(r)}</div>
                    <p class="text-[11px]" style="color:var(--wm-texto-3)">${r.movidas ? `${r.movidas} mensage${r.movidas === 1 ? 'm movida' : 'ns movidas'}${r.ultima_aplicacao ? ' · a última ' + esc(relativo(r.ultima_aplicacao)) : ''}` : 'Nenhuma mensagem movida ainda'}${r.ativa ? '' : ' · pausada'}</p></div>
                <button type="button" class="wm-icone-botao" data-org="aplicar-regra" data-id="${r.id}" title="Aplicar agora esta regra ao que está na caixa de entrada" aria-label="Aplicar agora esta regra" ${r.ativa ? '' : 'disabled'}><i class="fas fa-wand-magic-sparkles"></i></button>
                <button type="button" class="wm-icone-botao" data-org="apagar-regra" data-id="${r.id}" title="Apagar a regra" aria-label="Apagar a regra"><i class="far fa-trash-can"></i></button></div>`).join('');
        }
        async function carregarRegras() {
            try {
                regras = (await api(URL.regras)).regras || [];
            } catch (e) {
                $('#wmOrgRegras', fundo).innerHTML = `<p class="wm-org-vazio">${esc(e.message)}</p>`;
                return;
            }
            desenharRegras();
            desenharPastasOrg();
        }
        async function aplicar(id) {
            const form = new FormData();
            if (id) form.append('id', id);
            const botao = id ? null : $('#wmOrgAplicar', fundo);
            if (botao) botao.disabled = true;
            try {
                const d = await api(URL.aplicarRegras, {method: 'POST', form: form});
                regras = d.regras || regras;
                desenharRegras();
                aviso(d.movidas ? (d.movidas === 1 ? '1 mensagem movida' : `${d.movidas} mensagens movidas`) : 'Nada para mover: a caixa de entrada já está em ordem',
                    {icone: 'fa-folder-tree'});
                await depoisDeMover(d.movidas);
                desenharPastasOrg();
            } catch (e) { aviso(e.message, {erro: true}); }
            finally { if (botao) botao.disabled = false; }
        }

        desenharPastasOrg();
        carregarRegras();

        $('#wmOrgNovaPasta', fundo).addEventListener('submit', async ev => {
            ev.preventDefault();
            const f = ev.target;
            const form = new FormData();
            form.append('nome', f.nome.value.trim());
            form.append('pai', f.pai.value);
            try {
                await api(URL.criarPasta, {method: 'POST', form: form});
                aviso(`Pasta “${f.nome.value.trim()}” criada`);
                f.nome.value = '';
                await carregarPastas();
                f.pai.innerHTML = '<option value="">no primeiro nível</option>' + E.pastas.filter(p => !p.papel).map(p => `<option value="${esc(p.id)}">dentro de ${esc(nomeDaPasta(p))}</option>`).join('');
                $('#wmOrgPasta', fundo).innerHTML = opcoesDestino($('#wmOrgPasta', fundo).value);
                desenharPastasOrg();
            } catch (e) { aviso(e.message, {erro: true}); }
        });
        $('#wmOrgNovaRegra', fundo).addEventListener('submit', async ev => {
            ev.preventDefault();
            const f = ev.target;
            const form = new FormData();
            form.append('remetente', f.remetente.value);
            form.append('assunto', f.assunto.value);
            form.append('pasta', f.pasta.value);
            form.append('aplicar', f.aplicar.checked ? '1' : '0');
            const botao = $('button[type="submit"]', f);
            botao.disabled = true;
            try {
                const d = await api(URL.salvarRegra, {method: 'POST', form: form});
                aviso('Regra criada' + (d.movidas ? ` · ${d.movidas === 1 ? '1 mensagem movida' : d.movidas + ' mensagens movidas'}` : ''), {icone: 'fa-folder-tree'});
                f.remetente.value = ''; f.assunto.value = '';
                await carregarRegras();
                await depoisDeMover(d.movidas);
                desenharPastasOrg();
            } catch (e) { aviso(e.message, {erro: true}); }
            finally { botao.disabled = false; }
        });
        $('#wmOrgAplicar', fundo).addEventListener('click', () => aplicar(null));
        fundo.addEventListener('change', async ev => {
            const chave = ev.target.closest('[data-org="ativa"]');
            if (!chave) return;
            const form = new FormData();
            form.append('id', chave.dataset.id);
            form.append('ativa', chave.checked ? '1' : '0');
            try {
                const d = await api(URL.salvarRegra, {method: 'POST', form: form});
                regras = regras.map(r => r.id === d.regra.id ? d.regra : r);
                desenharRegras();
            } catch (e) { chave.checked = !chave.checked; aviso(e.message, {erro: true}); }
        });
        fundo.addEventListener('click', async ev => {
            const b = ev.target.closest('[data-org]');
            if (!b || b.dataset.org === 'ativa') return;
            const id = b.dataset.id;
            if (b.dataset.org === 'nova-pasta-destino') { await novaPastaPara($('#wmOrgPasta', fundo)); desenharPastasOrg(); return; }
            if (b.dataset.org === 'aplicar-regra') { aplicar(id); return; }
            if (b.dataset.org === 'apagar-regra') {
                if (!confirm('Apagar esta regra? Os e-mails já movidos continuam onde estão.')) return;
                const form = new FormData();
                form.append('id', id);
                try {
                    await api(URL.apagarRegra, {method: 'POST', form: form});
                    regras = regras.filter(r => String(r.id) !== String(id));
                    desenharRegras(); desenharPastasOrg();
                    aviso('Regra apagada');
                } catch (e) { aviso(e.message, {erro: true}); }
                return;
            }
            const p = pastaPorId(id);
            if (!p) return;
            if (b.dataset.org === 'subir' || b.dataset.org === 'descer') {
                await ordenarPasta(p, b.dataset.org); desenharPastasOrg(); return;
            }
            if (b.dataset.org === 'configurar') { fundo.remove(); configurarPasta(p); return; }
            if (b.dataset.org === 'renomear') {
                const nome = prompt('Novo nome da pasta:', p.nome);
                if (!nome || !nome.trim() || nome.trim() === p.nome) return;
                const form = new FormData();
                form.append('pasta', p.id);
                form.append('nome', nome.trim());
                try {
                    const d = await api(URL.renomearPasta, {method: 'POST', form: form});
                    aviso(`Pasta renomeada para “${nome.trim()}”`);
                    const aberta = E.pasta === p.id || E.pasta.startsWith(p.id + (p.delim || '\u0000'));
                    await carregarPastas();
                    if (aberta) irParaPasta(d.id + E.pasta.slice(p.id.length), {forcar: true});
                    await carregarRegras();
                } catch (e) { aviso(e.message, {erro: true}); }
            } else if (b.dataset.org === 'apagar') {
                if (p.total) { aviso(`Esvazie a pasta “${p.nome}” antes: ela tem ${p.total} mensage${p.total === 1 ? 'm' : 'ns'}.`, {erro: true}); return; }
                const n = regras.filter(r => r.pasta === p.id).length;
                if (!confirm(`Apagar a pasta “${p.nome}”?` + (n ? ` ${n === 1 ? 'A regra que manda' : `As ${n} regras que mandam`} e-mails para ela também ${n === 1 ? 'será apagada' : 'serão apagadas'}.` : ''))) return;
                const form = new FormData();
                form.append('pasta', p.id);
                try {
                    await api(URL.apagarPasta, {method: 'POST', form: form});
                    aviso(`Pasta “${p.nome}” apagada`);
                    if (E.pasta === p.id) irParaPasta('INBOX', {forcar: true});
                    await carregarPastas();
                    await carregarRegras();
                } catch (e) { aviso(e.message, {erro: true}); }
            }
        });
    }

    // ── Cada pasta: abrir/recolher, menu e configuração (09/12/2026) ─────────
    // Pedido: "Subpastas devem ficar recolhidas até serem abertas" e "Deve poder criar subpastas,
    // renomear, organizar e mexer na configuração de cada uma".
    const CORES_PASTA = ['', '#f97316', '#ef4444', '#eab308', '#22c55e', '#06b6d4', '#3b82f6', '#8b5cf6', '#ec4899', '#64748b'];
    function alternarSubpastas(id) {
        if (E.abertas.has(id)) E.abertas.delete(id); else E.abertas.add(id);
        guardarAbertas();
        desenharPastas();
    }
    function descendentes(p) { return E.pastas.filter(x => ancestrais(x).some(a => a.id === p.id)); }
    function pastaDoSistemaJs(p) { return !!p.papel || p.id === 'INBOX'; }
    async function postar(url, campos) {
        const form = new FormData();
        Object.entries(campos).forEach(([k, v]) => form.append(k, v));
        return api(url, {method: 'POST', form: form});
    }
    async function depoisDeMudarPasta(antigo, novo) {
        await carregarPastas();
        if (antigo !== novo && (E.pasta === antigo || E.pasta.startsWith(antigo + ((pastaPorId(novo) || {}).delim || '\u0000')))) {
            irParaPasta(novo + E.pasta.slice(antigo.length), {forcar: true});
        }
        if (E.abertas.has(antigo)) { E.abertas.delete(antigo); E.abertas.add(novo); guardarAbertas(); }
    }
    async function novaSubpasta(p) {
        const nome = prompt(`Nome da nova pasta dentro de “${p.nome}”:`);
        if (!nome || !nome.trim()) return;
        try {
            await postar(URL.criarPasta, {nome: nome.trim(), pai: p.id});
            E.abertas.add(p.id); guardarAbertas();
            aviso(`Pasta “${nome.trim()}” criada dentro de “${p.nome}”`);
            await carregarPastas();
        } catch (e) { aviso(e.message, {erro: true}); }
    }
    async function ordenarPasta(p, direcao) {
        try { await postar(URL.ordenarPasta, {pasta: p.id, direcao: direcao}); await carregarPastas(); }
        catch (e) { aviso(e.message, {erro: true}); }
    }
    async function apagarPastaDoMenu(p) {
        if (p.total) { aviso(`Esvazie a pasta “${p.nome}” antes: ela tem ${p.total} mensage${p.total === 1 ? 'm' : 'ns'}.`, {erro: true}); return; }
        if (p.filhas) { aviso(`A pasta “${p.nome}” tem subpastas: apague ou mova as subpastas antes.`, {erro: true}); return; }
        if (!confirm(`Apagar a pasta “${p.nome}”? As regras que mandam e-mails para ela também serão apagadas.`)) return;
        try {
            await postar(URL.apagarPasta, {pasta: p.id});
            aviso(`Pasta “${p.nome}” apagada`);
            if (E.pasta === p.id) irParaPasta('INBOX', {forcar: true});
            await carregarPastas();
        } catch (e) { aviso(e.message, {erro: true}); }
    }
    function menuDaPasta(id, ancora) {
        const p = pastaPorId(id);
        if (!p) return;
        const sistema = pastaDoSistemaJs(p);
        const irmas = E.pastas.filter(x => x.pai === p.pai && !(x.papel && !x.pai));
        const i = irmas.findIndex(x => x.id === p.id);
        const opcoes = [
            {rotulo: 'Abrir', icone: 'fas fa-folder-open', fn: () => irParaPasta(p.id)},
            p.filhas ? {rotulo: E.abertas.has(p.id) ? 'Recolher as subpastas' : 'Mostrar as subpastas', icone: 'fas fa-sitemap', fn: () => alternarSubpastas(p.id)} : null,
            {rotulo: 'Nova subpasta…', icone: 'fas fa-folder-plus', fn: () => novaSubpasta(p)},
            {rotulo: 'Configurar…', icone: 'fas fa-sliders', fn: () => configurarPasta(p)},
        ];
        if (!sistema) {
            opcoes.push({rotulo: 'Renomear…', icone: 'fas fa-pen', fn: () => configurarPasta(p, 'nome')},
                {rotulo: 'Mover para…', icone: 'fas fa-arrow-right-to-bracket', fn: () => configurarPasta(p, 'pai')});
            if (i > 0) opcoes.push({rotulo: 'Subir', icone: 'fas fa-arrow-up', fn: () => ordenarPasta(p, 'subir')});
            if (i >= 0 && i < irmas.length - 1) opcoes.push({rotulo: 'Descer', icone: 'fas fa-arrow-down', fn: () => ordenarPasta(p, 'descer')});
            opcoes.push('-', {rotulo: 'Apagar a pasta', icone: 'far fa-trash-can', fn: () => apagarPastaDoMenu(p)});
        }
        abrirMenu(ancora, opcoes.filter(Boolean));
    }
    // Configurar uma pasta: nome, onde fica, cor, número ao lado e esconder do menu.
    function configurarPasta(p, foco) {
        const sistema = pastaDoSistemaJs(p);
        const proibidas = new Set([p.id, ...descendentes(p).map(x => x.id)]);
        const destinos = E.pastas.filter(x => !x.papel && !proibidas.has(x.id));
        const cfg = p.config || {cor: '', contador: 'nao_lidas', escondida: false};
        const fundo = modal(`<form class="p-6 wm-org" id="wmCfgPasta" autocomplete="off">
            <div class="flex items-center justify-between"><h3 class="text-lg font-bold"><i class="fas ${ICONE_PAPEL[p.papel] || 'fa-folder'} mr-2" style="color:${esc(cfg.cor || 'var(--wm-laranja)')}"></i>Configurar “${esc(p.nome)}”</h3>
            <button type="button" class="wm-icone-botao" data-fechar aria-label="Fechar"><i class="fas fa-xmark"></i></button></div>
            ${sistema ? '<p class="wm-org-ajuda mt-2"><i class="fas fa-lock mr-1"></i>Pasta do sistema: o nome e o lugar não mudam. Dá para escolher a cor, o número ao lado' + (eEntrada(p) ? '' : ' e esconder do menu') + '.</p>' : `
            <label class="wm-rotulo mt-4" for="wmCfgNome">Nome</label>
            <input class="wm-campo" id="wmCfgNome" name="nome" maxlength="80" required value="${esc(p.nome)}">
            <label class="wm-rotulo mt-4" for="wmCfgPai">Fica</label>
            <select class="wm-campo" id="wmCfgPai" name="pai">
                <option value="" ${p.pai ? '' : 'selected'}>no primeiro nível (Minhas pastas)</option>
                ${destinos.map(x => `<option value="${esc(x.id)}" ${x.id === p.pai ? 'selected' : ''}>dentro de ${esc(nomeDaPasta(x))}</option>`).join('')}
            </select>
            <p class="wm-org-ajuda">As subpastas dela vão junto. As regras que mandam e-mails para ela continuam valendo.</p>`}
            <span class="wm-rotulo mt-4 block">Cor</span>
            <div class="wm-cores" role="radiogroup" aria-label="Cor da pasta">
                ${CORES_PASTA.map(c => `<label class="wm-cor" title="${c ? c : 'Sem cor'}"><input type="radio" name="cor" value="${c}" ${c === (cfg.cor || '') ? 'checked' : ''}>
                    <span style="${c ? `background:${c}` : ''}">${c ? '' : '<i class="fas fa-ban"></i>'}</span></label>`).join('')}
            </div>
            <label class="wm-rotulo mt-4" for="wmCfgContador">Número ao lado da pasta</label>
            <select class="wm-campo" id="wmCfgContador" name="contador">
                <option value="nao_lidas" ${cfg.contador === 'nao_lidas' ? 'selected' : ''}>Não lidas</option>
                <option value="total" ${cfg.contador === 'total' ? 'selected' : ''}>Total de mensagens</option>
                <option value="nenhum" ${cfg.contador === 'nenhum' ? 'selected' : ''}>Nenhum número</option>
            </select>
            ${eEntrada(p) ? '' : `<label class="wm-interruptor mt-4"><input type="checkbox" name="escondida" ${cfg.escondida ? 'checked' : ''}>
                <span><strong>Esconder do menu</strong><br><small>Continua existindo e recebendo e-mails; aparece na busca em todas as pastas e em “Mostrar pastas escondidas”, no fim da lista de pastas.</small></span></label>`}
            <div class="flex justify-between items-center gap-2 mt-6 pt-4 border-t flex-wrap" style="border-color:var(--wm-borda)">
                <button type="button" class="wm-botao" data-cfg="regras"><i class="fas fa-filter"></i>Regras desta pasta</button>
                <span class="flex gap-2"><button type="button" class="wm-botao" data-fechar>Cancelar</button>
                <button type="submit" class="wm-botao-primario"><i class="fas fa-check"></i>Salvar</button></span>
            </div>
        </form>`);
        const f = $('#wmCfgPasta', fundo);
        if (foco === 'nome' && f.nome) { f.nome.focus(); f.nome.select(); }
        if (foco === 'pai' && f.pai) f.pai.focus();
        $('[data-cfg="regras"]', fundo).addEventListener('click', () => { fundo.remove(); mostrarOrganizar(); });
        f.addEventListener('submit', async ev => {
            ev.preventDefault();
            const botao = $('button[type="submit"]', f);
            botao.disabled = true;
            let id = p.id;
            try {
                if (!sistema && f.nome.value.trim() && f.nome.value.trim() !== p.nome) {
                    id = (await postar(URL.renomearPasta, {pasta: id, nome: f.nome.value.trim()})).id;
                }
                if (!sistema && f.pai.value !== (p.pai || '')) {
                    id = (await postar(URL.moverPasta, {pasta: id, pai: f.pai.value})).id;
                }
                await postar(URL.configurarPasta, {pasta: id, cor: (f.querySelector('input[name="cor"]:checked') || {}).value || '',
                    contador: f.contador.value, escondida: f.escondida && f.escondida.checked ? '1' : '0'});
                fundo.remove();
                aviso('Pasta configurada', {icone: 'fa-folder'});
                await depoisDeMudarPasta(p.id, id);
            } catch (e) {
                aviso(e.message, {erro: true});
                if (id !== p.id) await depoisDeMudarPasta(p.id, id);
            } finally { botao.disabled = false; }
        });
    }
    // Do e-mail aberto: "Sempre mover e-mails deste remetente para…" (o endereço ou o domínio dele).
    async function regraDoRemetente(msg) {
        const email = ((msg.de || {}).email || '').toLowerCase();
        if (!email) return;
        if (!E.pastas.length) await carregarPastas();
        const dominio = email.split('@')[1] || '';
        const fundo = modal(`<form class="p-6" id="wmRegraRapida" autocomplete="off">
            <div class="flex items-center justify-between"><h3 class="text-lg font-bold"><i class="fas fa-folder-tree mr-2" style="color:var(--wm-laranja)"></i>Sempre mover para uma pasta</h3>
            <button type="button" class="wm-icone-botao" data-fechar aria-label="Fechar"><i class="fas fa-xmark"></i></button></div>
            <fieldset class="mt-5"><legend class="wm-rotulo">E-mails de</legend>
                <label class="wm-interruptor"><input type="radio" name="remetente" value="${esc(email)}" checked>
                    <span><strong>${esc(email)}</strong><br><small>só este endereço${msg.de.nome ? ` (${esc(msg.de.nome)})` : ''}</small></span></label>
                ${dominio ? `<label class="wm-interruptor mt-2"><input type="radio" name="remetente" value="${esc(dominio)}">
                    <span><strong>qualquer pessoa de @${esc(dominio)}</strong><br><small>o domínio inteiro</small></span></label>` : ''}
            </fieldset>
            <div class="mt-4"><label class="wm-rotulo" for="wmRegraPasta">Vão sempre para a pasta</label>
                <div class="flex gap-2"><select class="wm-campo" id="wmRegraPasta" name="pasta" required>${opcoesDestino(msg.pasta !== 'INBOX' ? msg.pasta : '')}</select>
                <button type="button" class="wm-botao whitespace-nowrap" id="wmRegraNovaPasta" title="Criar uma pasta nova"><i class="fas fa-folder-plus"></i><span class="hidden sm:inline">Nova</span></button></div></div>
            <label class="wm-interruptor mt-4"><input type="checkbox" name="aplicar" checked>
                <span><strong>Mover também os que já estão na caixa de entrada</strong><br><small>Inclusive este e-mail, se ele estiver lá.</small></span></label>
            <div class="flex items-center justify-between gap-3 mt-6 pt-5 border-t flex-wrap" style="border-color:var(--wm-borda)">
                <button type="button" class="text-[12.5px] font-semibold" style="color:var(--wm-laranja-escuro)" id="wmRegraTodas"><i class="fas fa-list-check mr-1"></i>Ver todas as regras</button>
                <div class="flex gap-2"><button type="button" class="wm-botao" data-fechar>Cancelar</button>
                <button type="submit" class="wm-botao-primario"><i class="fas fa-check"></i>Criar regra</button></div></div></form>`);
        $('#wmRegraNovaPasta', fundo).addEventListener('click', () => novaPastaPara($('#wmRegraPasta', fundo)));
        $('#wmRegraTodas', fundo).addEventListener('click', () => { fundo.remove(); mostrarOrganizar(); });
        $('#wmRegraRapida', fundo).addEventListener('submit', async ev => {
            ev.preventDefault();
            const f = ev.target;
            const form = new FormData();
            form.append('remetente', f.querySelector('input[name="remetente"]:checked').value);
            form.append('pasta', f.pasta.value);
            form.append('aplicar', f.aplicar.checked ? '1' : '0');
            const botao = $('button[type="submit"]', f);
            botao.disabled = true;
            try {
                const d = await api(URL.salvarRegra, {method: 'POST', form: form});
                fundo.remove();
                const destino = pastaPorId(d.regra.pasta);
                aviso(`Regra criada: ${d.regra.remetente} → ${destino ? nomeDaPasta(destino) : d.regra.pasta_nome}`
                    + (d.movidas ? ` · ${d.movidas === 1 ? '1 mensagem movida' : d.movidas + ' mensagens movidas'}` : ''), {icone: 'fa-folder-tree'});
                // O e-mail aberto foi junto para a pasta: a leitura fecha.
                if (d.movidas && E.msg && E.msg.uid === msg.uid && msg.pasta === 'INBOX') fecharLeitura();
                await depoisDeMover(d.movidas);
            } catch (e) { aviso(e.message, {erro: true}); botao.disabled = false; }
        });
    }

    // ── Contatos (sugestões do campo Para) ────────────────────────────────
    function lembrarContato(p) {
        if (!p || !p.email || eu(p.email)) return;
        const k = p.email.toLowerCase();
        if (!E.contatos.has(k) || (!E.contatos.get(k).nome && p.nome)) E.contatos.set(k, {nome: p.nome || '', email: p.email});
    }

    function campoDestinos(caixa, iniciais) {
        const input = $('input', caixa);
        const pessoas = [];
        let sugestoes = null, foco = -1, lista = [];
        const valido = e => /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/.test(e);
        function desenhar() {
            $$('.wm-destino', caixa).forEach(el => el.remove());
            pessoas.forEach((p, i) => {
                const chip = cria(`<span class="wm-destino ${valido(p.email) ? '' : 'wm-invalido'}" title="${esc(p.email)}"><span class="truncate"></span><button type="button" aria-label="Remover"><i class="fas fa-xmark"></i></button></span>`);
                chip.querySelector('span').textContent = p.nome ? p.nome : p.email;
                chip.querySelector('button').addEventListener('click', () => { pessoas.splice(i, 1); desenhar(); input.focus(); });
                caixa.insertBefore(chip, input);
            });
        }
        function adicionar(texto, nome) {
            String(texto || '').split(/[,;\n]+/).map(t => t.trim()).filter(Boolean).forEach(t => {
                const m = t.match(/^(.*)<([^>]+)>$/);
                const email = (m ? m[2] : t).trim().replace(/^mailto:/i, '');
                const n = nome || (m ? m[1].trim().replace(/^"|"$/g, '') : '');
                if (!pessoas.some(p => p.email.toLowerCase() === email.toLowerCase())) pessoas.push({email: email, nome: n});
            });
            desenhar();
        }
        function fecharSugestoes() { if (sugestoes) { sugestoes.remove(); sugestoes = null; } foco = -1; }
        function mostrar(itens) {
            fecharSugestoes();
            lista = itens;
            if (!itens.length) return;
            sugestoes = cria('<div class="wm-sugestoes"></div>');
            itens.forEach((c, i) => {
                const b = cria(`<button type="button" class="wm-sugestao">${avatar(c)}<div class="min-w-0"><p class="text-[13px] font-semibold truncate"></p><p class="text-[11.5px] truncate" style="color:var(--wm-texto-3)"></p></div></button>`);
                b.querySelector('p').textContent = c.nome || c.email;
                b.querySelectorAll('p')[1].textContent = c.email + (c.setor ? ' · ' + c.setor : '');
                b.addEventListener('mousedown', ev => { ev.preventDefault(); escolher(i); });
                sugestoes.appendChild(b);
            });
            caixa.appendChild(sugestoes);
        }
        function escolher(i) {
            const c = lista[i];
            if (!c) return;
            adicionar(c.email, c.nome);
            input.value = '';
            fecharSugestoes();
        }
        const buscar = debounce(async termo => {
            const t = termo.toLowerCase();
            const locais = Array.from(E.contatos.values()).filter(c => c.email.toLowerCase().includes(t) || (c.nome || '').toLowerCase().includes(t)).slice(0, 5);
            let remotos = [];
            if (t.length >= 2) {
                try { remotos = (await api(URL.contatos, {params: {q: termo}})).contatos; } catch (e) { remotos = []; }
            }
            if (input.value.trim() !== termo) return;
            const vistos = new Set();
            mostrar([...remotos, ...locais].filter(c => { const k = c.email.toLowerCase(); if (vistos.has(k) || pessoas.some(p => p.email.toLowerCase() === k)) return false; vistos.add(k); return true; }).slice(0, 7));
        }, 180);
        input.addEventListener('input', () => {
            const v = input.value;
            if (/[,;]\s*$/.test(v)) { adicionar(v); input.value = ''; fecharSugestoes(); return; }
            if (v.trim()) buscar(v.trim()); else fecharSugestoes();
        });
        input.addEventListener('keydown', ev => {
            const botoes = sugestoes ? $$('.wm-sugestao', sugestoes) : [];
            if (ev.key === 'ArrowDown' && botoes.length) { ev.preventDefault(); foco = (foco + 1) % botoes.length; botoes.forEach((b, i) => b.classList.toggle('wm-foco', i === foco)); return; }
            if (ev.key === 'ArrowUp' && botoes.length) { ev.preventDefault(); foco = (foco - 1 + botoes.length) % botoes.length; botoes.forEach((b, i) => b.classList.toggle('wm-foco', i === foco)); return; }
            if ((ev.key === 'Enter' || ev.key === 'Tab') && foco >= 0 && sugestoes) { ev.preventDefault(); escolher(foco); return; }
            if ((ev.key === 'Enter' || ev.key === ',') && input.value.trim()) { ev.preventDefault(); adicionar(input.value); input.value = ''; fecharSugestoes(); return; }
            if (ev.key === 'Backspace' && !input.value && pessoas.length) { pessoas.pop(); desenhar(); }
            if (ev.key === 'Escape' && sugestoes) { ev.stopPropagation(); fecharSugestoes(); }
        });
        input.addEventListener('blur', () => { setTimeout(() => { if (input.value.trim()) { adicionar(input.value); input.value = ''; } fecharSugestoes(); }, 120); });
        input.addEventListener('paste', ev => {
            const texto = (ev.clipboardData || window.clipboardData).getData('text');
            if (/[,;\n]/.test(texto)) { ev.preventDefault(); adicionar(texto); }
        });
        caixa.addEventListener('click', ev => { if (ev.target === caixa) input.focus(); });
        (iniciais || []).forEach(p => adicionar(p.email, p.nome));
        return {
            valores: () => { if (input.value.trim()) { adicionar(input.value); input.value = ''; } return pessoas.slice(); },
            invalidos: () => pessoas.filter(p => !valido(p.email)),
            texto: () => pessoas.map(p => p.nome ? `"${p.nome.replace(/"/g, '')}" <${p.email}>` : p.email).join(', '),
            focar: () => input.focus(),
        };
    }

    // ── Escrever ──────────────────────────────────────────────────────────
    let compor = null;

    function blocoAssinatura() {
        const a = ASSINATURA || ASSINATURA_PADRAO;
        return a ? `<div class="wm-assinatura"><p>--</p>${a}</div>` : '';
    }
    function prefixo(assunto, p) {
        const re = new RegExp('^(' + p + '|re|res|enc|fwd|fw)\\s*:\\s*', 'i');
        return new RegExp('^' + p + '\\s*:', 'i').test(assunto || '') ? assunto : `${p}: ${(assunto || '').replace(re, '')}`;
    }

    function abrirCompor(opcoes) {
        opcoes = opcoes || {};
        if (compor) {
            if (compor.sujo && !confirm('Já tem uma mensagem sendo escrita. Descartar e começar outra?')) { compor.el.classList.remove('wm-minimizado'); return; }
            compor.fechar(true);
        }
        const el = cria(`<div class="wm-compor" role="dialog" aria-label="Escrever">
            <div class="wm-compor-cabeca" data-c="alternar"><p class="flex-1 text-[13.5px] font-semibold truncate" data-c="titulo">${esc(opcoes.titulo || 'Nova mensagem')}</p>
                <button type="button" data-c="minimizar" title="Minimizar"><i class="fas fa-minus"></i></button>
                <button type="button" data-c="cheio" title="Tela cheia" class="hidden md:inline-block"><i class="fas fa-up-right-and-down-left-from-center text-xs"></i></button>
                <button type="button" data-c="fechar" title="Fechar (salva o rascunho)"><i class="fas fa-xmark"></i></button></div>
            <div class="wm-compor-corpo relative">
                <div class="wm-linha-campo"><label>Para</label><div class="wm-destinos" data-c="para"><input type="text" autocomplete="off" aria-label="Para"></div>
                    <button type="button" class="text-[12px] font-semibold pt-1.5" style="color:var(--wm-texto-3)" data-c="mostrar-cc">Cc Cco</button></div>
                <div class="wm-linha-campo hidden" data-c="linha-cc"><label>Cc</label><div class="wm-destinos" data-c="cc"><input type="text" autocomplete="off" aria-label="Cc"></div></div>
                <div class="wm-linha-campo hidden" data-c="linha-cco"><label>Cco</label><div class="wm-destinos" data-c="cco"><input type="text" autocomplete="off" aria-label="Cco"></div></div>
                <div class="wm-linha-campo"><label>Assunto</label><input class="wm-simples" data-c="assunto" maxlength="250" aria-label="Assunto"></div>
                <div class="wm-ferramentas">
                    <button type="button" data-cmd="bold" title="Negrito"><i class="fas fa-bold"></i></button>
                    <button type="button" data-cmd="italic" title="Itálico"><i class="fas fa-italic"></i></button>
                    <button type="button" data-cmd="underline" title="Sublinhado"><i class="fas fa-underline"></i></button>
                    <span class="wm-sep"></span>
                    <button type="button" data-cmd="insertUnorderedList" title="Lista"><i class="fas fa-list-ul"></i></button>
                    <button type="button" data-cmd="insertOrderedList" title="Lista numerada"><i class="fas fa-list-ol"></i></button>
                    <button type="button" data-cmd="formatBlock" data-valor="blockquote" title="Citação"><i class="fas fa-quote-right"></i></button>
                    <span class="wm-sep"></span>
                    <button type="button" data-cmd="createLink" title="Link"><i class="fas fa-link"></i></button>
                    <button type="button" data-cmd="removeFormat" title="Limpar formatação"><i class="fas fa-text-slash"></i></button>
                </div>
                <div class="wm-editor" data-c="editor" contenteditable="true" data-placeholder="Escreva sua mensagem…"></div>
                <div class="wm-lista-anexos" data-c="anexos"></div>
                <div class="wm-compor-pe">
                    <button type="button" class="wm-botao-primario" data-c="enviar"><i class="fas fa-paper-plane"></i><span>Enviar</span></button>
                    <label class="wm-icone-botao cursor-pointer" title="Anexar arquivos"><i class="fas fa-paperclip"></i><input type="file" multiple hidden data-c="arquivo"></label>
                    <span class="text-[11px] ml-1 hidden sm:inline" style="color:var(--wm-texto-3)" data-c="estado"></span>
                    <button type="button" class="wm-icone-botao ml-auto" data-c="descartar" title="Descartar"><i class="far fa-trash-can"></i></button>
                </div>
                <div class="wm-soltar"><i class="fas fa-cloud-arrow-up text-3xl"></i>Solte para anexar</div>
            </div></div>`);
        document.body.appendChild(el);

        const c = {
            el: el, sujo: false, enviando: false, arquivos: [], grandes: [], encaminhados: (opcoes.anexosOriginais || []).slice(),
            emls: (opcoes.emls || []).slice(),
            rascunhoUid: opcoes.rascunhoUid || null, extras: opcoes.extras || {}, timer: null,
        };
        const q = s => $(`[data-c="${s}"]`, el);
        c.para = campoDestinos(q('para'), opcoes.para);
        c.cc = campoDestinos(q('cc'), opcoes.cc);
        c.cco = campoDestinos(q('cco'), opcoes.cco);
        if ((opcoes.cc || []).length || (opcoes.cco || []).length) { q('linha-cc').classList.remove('hidden'); q('linha-cco').classList.remove('hidden'); }
        q('assunto').value = opcoes.assunto || '';
        const editor = q('editor');
        editor.innerHTML = opcoes.corpo != null ? opcoes.corpo : '<p><br></p>' + blocoAssinatura();

        function desenharAnexos() {
            const caixaAnexos = q('anexos');
            caixaAnexos.innerHTML = '';
            const chip = (nome, tam, remover, nota) => {
                const [ic, fg] = iconeAnexo('', nome);
                const elc = cria(`<span class="wm-anexo-chip"${nota ? ` title="${esc(nota.dica || '')}"` : ''}><i class="fas ${nota ? nota.icone : ic}" style="color:${nota ? '#581c81' : fg}"></i><span class="wm-n"></span><span style="color:var(--wm-texto-3)">${esc(tamanho(tam))}${nota ? ' · ' + esc(nota.texto) : ''}</span><button type="button" class="wm-icone-botao" style="width:1.5rem;height:1.5rem"><i class="fas fa-xmark text-[10px]"></i></button></span>`);
                elc.querySelector('.wm-n').textContent = nome;
                elc.querySelector('button').addEventListener('click', remover);
                caixaAnexos.appendChild(elc);
            };
            c.encaminhados.forEach((a, i) => chip(a.nome, a.tamanho, () => { c.encaminhados.splice(i, 1); desenharAnexos(); sujar(); }));
            c.emls.forEach((m, i) => chip(m.nome, m.tamanho, () => { c.emls.splice(i, 1); desenharAnexos(); sujar(); }));
            c.arquivos.forEach((f, i) => chip(f.name, f.size, () => { c.arquivos.splice(i, 1); desenharAnexos(); sujar(); }));
            c.grandes.forEach(g => chip(g.nome, g.tamanho, () => { tirarGrande(g); desenharAnexos(); sujar(); },
                g.url ? {icone: 'fa-link', texto: 'por link', dica: 'Grande demais para ir no e-mail: vai como link no texto'}
                      : {icone: 'fa-spinner wm-girando', texto: `subindo ${g.progresso}%`, dica: 'Subindo o arquivo…'}));
        }
        // Arquivo grande (22/12/2026): o que cabe vai anexado (até CFG.limites.direto, o servidor de e-mail aceita
        // 10 MB); o resto sobe na hora para o portal e entra no texto como link (até CFG.limites.grande por envio).
        const LIMITES = CFG.limites || {direto: 7 * 1024 * 1024, grande: 300 * 1024 * 1024};
        function anexar(arquivos) {
            let direto = c.arquivos.reduce((a, f) => a + f.size, 0) + c.encaminhados.reduce((a, x) => a + (x.tamanho || 0), 0);
            let grande = c.grandes.reduce((a, g) => a + g.tamanho, 0);
            Array.from(arquivos).forEach(f => {
                if (direto + f.size <= LIMITES.direto) { c.arquivos.push(f); direto += f.size; return; }
                if (grande + f.size > LIMITES.grande) {
                    aviso(`"${f.name}" não cabe: arquivos grandes vão até ${Math.round(LIMITES.grande / 1048576)} MB por e-mail.`, {erro: true});
                    return;
                }
                grande += f.size;
                subirGrande(f);
            });
            desenharAnexos();
            sujar();
        }
        function subirGrande(f) {
            const g = {id: 'g' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7), nome: f.name,
                       tamanho: f.size, url: '', progresso: 0, xhr: null};
            c.grandes.push(g);
            const form = new FormData();
            form.append('arquivo', f, f.name);
            const xhr = new XMLHttpRequest();
            g.xhr = xhr;
            xhr.open('POST', URL.arquivoGrande);
            xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
            xhr.setRequestHeader('X-CSRFToken', tokenCsrf());
            if (CFG.conta) xhr.setRequestHeader('X-Wm-Conta', CFG.conta);
            xhr.upload.onprogress = ev => {
                if (!ev.lengthComputable) return;
                const p = Math.min(99, Math.floor(ev.loaded * 100 / ev.total));
                if (p !== g.progresso) { g.progresso = p; desenharAnexos(); }
            };
            xhr.onload = () => {
                g.xhr = null;
                let d = {};
                try { d = JSON.parse(xhr.responseText); } catch (e) { d = {}; }
                if (xhr.status >= 200 && xhr.status < 300 && d.ok && d.url) {
                    g.url = d.url;
                    colocarLink(g);
                    sujar();
                } else {
                    tirarGrande(g);
                    aviso(d.erro || `Não consegui subir "${f.name}" (erro ${xhr.status}).`, {erro: true});
                }
                desenharAnexos();
            };
            xhr.onerror = () => {
                g.xhr = null;
                tirarGrande(g);
                desenharAnexos();
                aviso(`Não consegui subir "${f.name}". Confira a internet.`, {erro: true});
            };
            xhr.send(form);
        }
        function colocarLink(g) {
            const bloco = document.createElement('div');
            bloco.setAttribute('data-wm-grande', g.id);
            bloco.setAttribute('contenteditable', 'false');
            bloco.style.cssText = 'margin:8px 0;padding:8px 12px;border:1px solid #e5e7eb;border-radius:8px;background:#f9fafb;font-family:Arial,Helvetica,sans-serif;font-size:13px';
            bloco.innerHTML = `&#128206; <a href="${esc(g.url)}" target="_blank" rel="noopener" style="color:#581c81;font-weight:bold">${esc(g.nome)}</a> <span style="color:#6b7280">(${esc(tamanho(g.tamanho))} · clique para baixar)</span>`;
            const ass = editor.querySelector('.wm-assinatura');
            if (ass) editor.insertBefore(bloco, ass); else editor.appendChild(bloco);
        }
        function tirarGrande(g) {
            if (g.xhr) { try { g.xhr.abort(); } catch (e) { /* já foi */ } g.xhr = null; }
            c.grandes = c.grandes.filter(x => x !== g);
            const bloco = editor.querySelector(`[data-wm-grande="${g.id}"]`);
            if (bloco) bloco.remove();
        }
        desenharAnexos();

        function estado(texto) { q('estado').textContent = texto || ''; }
        function sujar() {
            c.sujo = true;
            clearTimeout(c.timer);
            c.timer = setTimeout(() => salvarRascunho(false), 30000);
        }
        function temConteudo() {
            const texto = editor.innerText.replace(/\s+/g, '');
            const ass = (blocoAssinatura().replace(/<[^>]+>/g, '').replace(/\s+/g, ''));
            return c.para.valores().length || q('assunto').value.trim() || c.arquivos.length || c.grandes.length || (texto && texto !== ass && texto !== '--' + ass);
        }
        function montarForm() {
            const form = new FormData();
            form.append('para', c.para.texto());
            form.append('cc', c.cc.texto());
            form.append('cco', c.cco.texto());
            form.append('assunto', q('assunto').value);
            form.append('corpo', editor.innerHTML);
            c.arquivos.forEach(f => form.append('anexos', f, f.name));
            if (c.extras.encaminhar_uid) {
                form.append('encaminhar_pasta', c.extras.encaminhar_pasta);
                form.append('encaminhar_uid', c.extras.encaminhar_uid);
                if (c.encaminhados.length) c.encaminhados.forEach(a => form.append('encaminhar_anexo', a.nome));
                else form.append('encaminhar_anexo', '__nenhum__');
            }
            if (c.emls.length) form.append('encaminhar_eml', JSON.stringify(c.emls.map(m => ({pasta: m.pasta, uid: m.uid}))));
            ['responde_a', 'referencias', 'respondida_pasta', 'respondida_uid'].forEach(k => { if (c.extras[k]) form.append(k, c.extras[k]); });
            if (c.rascunhoUid) form.append('rascunho_uid', c.rascunhoUid);
            return form;
        }
        async function salvarRascunho(avisar) {
            clearTimeout(c.timer);
            if (!c.sujo || c.enviando || !temConteudo()) return true;
            estado('Salvando rascunho…');
            try {
                const d = await api(URL.rascunho, {method: 'POST', form: montarForm()});
                c.rascunhoUid = d.uid || null;
                c.sujo = false;
                estado('Rascunho salvo ' + new Date().toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'}));
                if (avisar) aviso('Rascunho salvo', {icone: 'fa-file-signature'});
                if (pastaAtual().papel === 'rascunhos') carregarLista({silencioso: true});
                recarregarPastas();
                return true;
            } catch (e) {
                estado('');
                aviso('Não salvei o rascunho: ' + e.message, {erro: true});
                return false;
            }
        }
        async function enviar() {
            if (c.enviando) return;
            const destinos = [...c.para.valores(), ...c.cc.valores(), ...c.cco.valores()];
            if (!destinos.length) { aviso('Para quem vai? Coloque pelo menos um destinatário.', {erro: true}); c.para.focar(); return; }
            const ruins = [...c.para.invalidos(), ...c.cc.invalidos(), ...c.cco.invalidos()];
            if (ruins.length) { aviso('Confira o endereço: ' + ruins.map(p => p.email).join(', '), {erro: true}); return; }
            if (!q('assunto').value.trim() && !confirm('Enviar sem assunto?')) return;
            if (c.grandes.some(g => !g.url)) { aviso('Espere o arquivo grande terminar de subir para enviar.', {erro: true}); return; }
            c.enviando = true;
            clearTimeout(c.timer);
            const botao = q('enviar');
            botao.disabled = true;
            botao.innerHTML = '<i class="fas fa-spinner wm-girando"></i><span>Enviando…</span>';
            try {
                const d = await api(URL.enviar, {method: 'POST', form: montarForm()});
                c.fechar(true);
                const recusa = (d.recusados || []).length > 0;
                aviso(recusa ? 'Enviada, mas recusada para: ' + d.recusados.join(', ') : (d.aviso || 'Mensagem enviada'),
                      {icone: 'fa-paper-plane', erro: recusa || !!d.aviso});
                E.resumo = null;
                const papel = pastaAtual().papel;
                if (papel === 'enviados' || papel === 'rascunhos') carregarLista({silencioso: true});
                if (c.extras.respondida_uid) { const m = msgDaLista(Number(c.extras.respondida_uid)); if (m) { m.respondida = true; redesenharItem(m.uid); } }
                recarregarPastas();
            } catch (e) {
                c.enviando = false;
                botao.disabled = false;
                botao.innerHTML = '<i class="fas fa-paper-plane"></i><span>Enviar</span>';
                aviso(e.message, {erro: true});
            }
        }
        c.fechar = function (semSalvar) {
            clearTimeout(c.timer);
            c.grandes.forEach(g => { if (g.xhr) { try { g.xhr.abort(); } catch (e) { /* já foi */ } } });
            if (!semSalvar && c.sujo && temConteudo()) {
                salvarRascunho(true).then(ok => { if (ok) { el.remove(); compor = null; } });
                return;
            }
            el.remove();
            compor = null;
        };

        // Eventos do quadro
        el.addEventListener('click', async ev => {
            const alvo = ev.target.closest('[data-c],[data-cmd]');
            if (!alvo) return;
            if (alvo.dataset.cmd) {
                ev.preventDefault();
                let valor = alvo.dataset.valor || null;
                if (alvo.dataset.cmd === 'createLink') {
                    valor = prompt('Endereço do link:', 'https://');
                    if (!valor) return;
                }
                editor.focus();
                document.execCommand(alvo.dataset.cmd, false, valor);
                sujar();
                return;
            }
            const qual = alvo.dataset.c;
            if (qual === 'alternar' && ev.target === alvo || qual === 'titulo') el.classList.toggle('wm-minimizado');
            else if (qual === 'minimizar') { ev.stopPropagation(); el.classList.toggle('wm-minimizado'); }
            else if (qual === 'cheio') { ev.stopPropagation(); el.classList.toggle('wm-cheio'); el.classList.remove('wm-minimizado'); }
            else if (qual === 'fechar') { ev.stopPropagation(); c.fechar(false); }
            else if (qual === 'mostrar-cc') { q('linha-cc').classList.toggle('hidden'); q('linha-cco').classList.toggle('hidden'); alvo.classList.add('hidden'); c.cc.focar(); }
            else if (qual === 'enviar') enviar();
            else if (qual === 'descartar') {
                if (temConteudo() && !confirm('Descartar esta mensagem?')) return;
                const uid = c.rascunhoUid;
                c.fechar(true);
                const rasc = pastaPorPapel('rascunhos');
                if (uid && rasc) {
                    try {
                        await api(URL.acao, {method: 'POST', json: {pasta: rasc.id, uids: [uid], acao: 'apagar'}});
                        if (E.pasta === rasc.id) carregarLista({silencioso: true});
                        recarregarPastas();
                    } catch (e) { /* o rascunho fica; nada se perde */ }
                }
                aviso('Mensagem descartada', {icone: 'fa-trash-can'});
            }
        });
        q('arquivo').addEventListener('change', ev => { anexar(ev.target.files); ev.target.value = ''; });
        editor.addEventListener('input', sujar);
        q('assunto').addEventListener('input', () => { sujar(); q('titulo').textContent = q('assunto').value.trim() || opcoes.titulo || 'Nova mensagem'; });
        $$('.wm-destinos input', el).forEach(i => i.addEventListener('change', sujar));
        el.addEventListener('keydown', ev => {
            if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') { ev.preventDefault(); enviar(); }
            if (ev.key === 'Escape') { ev.stopPropagation(); el.classList.add('wm-minimizado'); }
        });
        let arrastes = 0;
        el.addEventListener('dragenter', ev => { if (ev.dataTransfer && Array.from(ev.dataTransfer.types).includes('Files')) { arrastes++; el.classList.add('wm-arrastando'); } });
        el.addEventListener('dragleave', () => { arrastes = Math.max(0, arrastes - 1); if (!arrastes) el.classList.remove('wm-arrastando'); });
        el.addEventListener('dragover', ev => { if (Array.from(ev.dataTransfer.types).includes('Files')) ev.preventDefault(); });
        el.addEventListener('drop', ev => {
            if (!ev.dataTransfer.files.length) return;
            ev.preventDefault(); arrastes = 0; el.classList.remove('wm-arrastando');
            anexar(ev.dataTransfer.files);
        });
        // Imagem colada vira anexo (o editor não guarda imagem embutida).
        editor.addEventListener('paste', ev => {
            const arquivos = Array.from((ev.clipboardData || {}).files || []);
            if (arquivos.length) { ev.preventDefault(); anexar(arquivos); }
        });

        compor = c;
        setTimeout(() => {
            if (!(opcoes.para || []).length) c.para.focar();
            else {
                editor.focus();
                const r = document.createRange();
                r.setStart(editor, 0); r.collapse(true);
                const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
            }
        }, 30);
        return c;
    }

    function citacao(msg) {
        return `<div class="wm-citacao-original"><p>Em ${esc(dataLonga(msg.data))}, ${esc(nomeDe(msg.de))} &lt;${esc(msg.de.email)}&gt; escreveu:</p><blockquote>${msg.citacao}</blockquote></div>`;
    }
    function responder(msg, todos) {
        if (!msg) return;
        const para = (msg.responder_para || []).length ? msg.responder_para : [msg.de];
        let cc = [];
        if (todos) {
            const ja = new Set(para.map(p => p.email.toLowerCase()));
            const extra = [...(msg.para || []), ...(msg.cc || [])].filter(p => !eu(p.email) && !ja.has(p.email.toLowerCase()));
            cc = extra;
        }
        abrirCompor({
            titulo: todos ? 'Responder a todos' : 'Responder',
            para: para.filter(p => !eu(p.email) || para.length === 1), cc: cc,
            assunto: prefixo(msg.assunto, 'Re'),
            corpo: '<p><br></p>' + blocoAssinatura() + citacao(msg),
            extras: {responde_a: msg.message_id, referencias: msg.references, respondida_pasta: msg.pasta, respondida_uid: msg.uid},
        });
    }
    function encaminhar(msg) {
        if (!msg) return;
        const cab = `<div class="wm-citacao-original"><p>---------- Mensagem encaminhada ----------<br>De: ${esc(nomeDe(msg.de))} &lt;${esc(msg.de.email)}&gt;<br>
            Data: ${esc(dataLonga(msg.data))}<br>Assunto: ${esc(msg.assunto)}<br>Para: ${esc((msg.para || []).map(p => p.email).join(', '))}</p><br>${msg.citacao}</div>`;
        abrirCompor({
            titulo: 'Encaminhar', assunto: prefixo(msg.assunto, 'Enc'),
            corpo: '<p><br></p>' + blocoAssinatura() + cab,
            anexosOriginais: (msg.anexos || []).map(a => ({nome: a.nome, tamanho: a.tamanho})),
            extras: {encaminhar_pasta: msg.pasta, encaminhar_uid: msg.uid},
        });
    }
    // Encaminhar a partir da lista (sem a mensagem aberta): uma só vai como encaminhamento normal
    // (texto citado + anexos dela); várias vão juntas numa mensagem nova, cada uma como anexo .eml.
    async function encaminharVarias(uids) {
        uids = Array.from(uids || []);
        if (!uids.length) return;
        if (uids.length === 1) {
            if (E.msg && E.msg.uid === uids[0]) { encaminhar(E.msg); return; }
            try {
                const d = await api(URL.mensagem, {params: {pasta: E.pasta, uid: uids[0], imagens: '1'}});
                const m = msgDaLista(uids[0]);
                if (m && !m.lida) { m.lida = true; redesenharItem(m.uid); }
                encaminhar(d.mensagem);
            } catch (e) { aviso(e.message, {erro: true}); }
            return;
        }
        if (uids.length > 20) { aviso('Encaminhe até 20 mensagens de uma vez.', {erro: true}); return; }
        encaminharComoAnexo(uids.map(u => msgDaLista(u) || {uid: u, pasta: E.pasta, assunto: ''}));
    }
    function encaminharComoAnexo(msgs) {
        const lista = msgs.map(m => ({pasta: m.pasta || E.pasta, uid: m.uid, tamanho: m.tamanho || 0,
            nome: ((m.assunto || '').replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 80) || `mensagem-${m.uid}`) + '.eml'}));
        const total = lista.reduce((a, m) => a + (m.tamanho || 0), 0);
        if (total > 7 * 1024 * 1024) { aviso('As mensagens passam de 7 MB juntas (o servidor de e-mail aceita até 10 MB). Encaminhe menos de uma vez.', {erro: true}); return; }
        const assunto = msgs.length === 1 ? prefixo(msgs[0].assunto, 'Enc') : `Enc: ${msgs.length} mensagens`;
        abrirCompor({titulo: msgs.length === 1 ? 'Encaminhar como anexo' : `Encaminhar ${msgs.length} mensagens`,
            assunto: assunto, corpo: '<p><br></p>' + blocoAssinatura(), emls: lista});
    }

    async function abrirRascunho(uid) {
        try {
            const d = await api(URL.mensagem, {params: {pasta: E.pasta, uid: uid, imagens: '1'}});
            const m = d.mensagem;
            abrirCompor({titulo: 'Rascunho', para: m.para, cc: m.cc, assunto: m.assunto === '(sem assunto)' ? '' : m.assunto,
                corpo: m.citacao, rascunhoUid: uid});
        } catch (e) { aviso(e.message, {erro: true}); }
    }

    // ── Histórico (voltar do celular, recarregar a página) ─────────────────
    function historico(empilhar) {
        const params = new URLSearchParams();
        const pastaUrl = E.pasta === '*' ? (E.pastaAntesBusca || 'INBOX') : E.pasta;
        if (pastaUrl !== 'INBOX') params.set('pasta', pastaUrl);
        if (E.aberta && E.pasta !== '*') params.set('m', E.aberta);
        const alvo = location.pathname + (params.toString() ? '#' + params.toString() : '');
        if (empilhar) history.pushState({wm: true}, '', alvo); else history.replaceState({wm: true}, '', alvo);
    }
    function lerEndereco() {
        const p = new URLSearchParams(location.hash.slice(1));
        return {pasta: p.get('pasta') || 'INBOX', uid: Number(p.get('m')) || null};
    }
    window.addEventListener('popstate', () => {
        const alvo = lerEndereco();
        if (alvo.pasta !== E.pasta) { E.pasta = alvo.pasta; E.pagina = 1; desenharPastas(); carregarLista(); }
        if (alvo.uid) abrirMensagem(alvo.uid, {semHistorico: true});
        else fecharLeitura();
    });

    // ── Eventos ───────────────────────────────────────────────────────────
    function fecharPastasMovel() { app.classList.remove('wm-pastas-abertas'); }

    app.addEventListener('click', ev => {
        const maisPessoas = ev.target.closest('[data-pessoas-mais]');
        if (maisPessoas) { alternarPessoas(maisPessoas); return; }
        const wm = ev.target.closest('[data-wm]');
        if (wm) {
            const qual = wm.dataset.wm;
            if (qual === 'escrever') { fecharPastasMovel(); abrirCompor(); }
            else if (qual === 'limpar-busca') { limparBusca(); }
            else if (qual === 'busca-todas') trocarEscopoBusca('todas');
            else if (qual === 'busca-so-pasta') trocarEscopoBusca('pasta');
            else if (qual === 'atualizar') {
                E.resumo = null;
                const icone = $('[data-wm="atualizar"] i');
                if (icone) icone.classList.add('wm-girando');
                carregarPastas();
                carregarLista({silencioso: E.lista.length > 0}).finally(() => { if (icone) icone.classList.remove('wm-girando'); });
                if (!E.aberta) mostrarVisaoGeral(true);
            }
            else if (qual === 'visao-geral') { app.dataset.vista = 'leitura'; E.aberta = null; $$('.wm-item.wm-aberto', itensEl).forEach(el => el.classList.remove('wm-aberto')); mostrarVisaoGeral(true); historico(false); }
            else if (qual === 'configurar') mostrarConfiguracoes();
            else if (qual === 'tela-cheia') telaCheia(!document.documentElement.classList.contains('wm-tela-cheia'));
            else if (qual === 'alternar-pastas') {
                if (window.innerWidth < 1024) app.classList.add('wm-pastas-abertas');
                else semPastas(!app.classList.contains('wm-sem-pastas'));
            }
            else if (qual === 'atalhos') mostrarAtalhos();
            else if (qual === 'nova-pasta') novaPasta();
            else if (qual === 'organizar') { fecharPastasMovel(); mostrarOrganizar(); }
            else if (qual === 'ver-escondidas') { E.verEscondidas = !E.verEscondidas; desenharPastas(); }
            else if (qual === 'abrir-pastas') app.classList.add('wm-pastas-abertas');
            else if (qual === 'fechar-pastas') fecharPastasMovel();
            else if (qual === 'selecionar-todas') {
                const todas = E.lista.length && E.lista.every(m => E.marcadas.has(m.uid));
                E.marcadas.clear();
                if (!todas) E.lista.forEach(m => E.marcadas.add(m.uid));
                atualizarLote();
            }
            else if (qual === 'pagina-anterior' && E.pagina > 1) { E.pagina--; carregarLista(); itensEl.scrollTop = 0; }
            else if (qual === 'pagina-seguinte' && E.pagina < E.paginas) { E.pagina++; carregarLista(); itensEl.scrollTop = 0; }
            return;
        }
        const seta = ev.target.closest('[data-pasta-seta]');
        if (seta) { alternarSubpastas(seta.dataset.pastaSeta); return; }
        const menuPasta = ev.target.closest('[data-pasta-menu]');
        if (menuPasta) { menuDaPasta(menuPasta.dataset.pastaMenu, menuPasta); return; }
        const pasta = ev.target.closest('[data-pasta]');
        if (pasta) { irParaPasta(pasta.dataset.pasta); return; }
        const filtro = ev.target.closest('[data-filtro]');
        if (filtro) {
            E.filtro = filtro.dataset.filtro; E.pagina = 1;
            $$('[data-filtro]').forEach(b => b.classList.toggle('wm-ativo', b === filtro));
            carregarLista();
            return;
        }
        const lote = ev.target.closest('[data-lote]');
        if (lote) {
            if (lote.dataset.lote === 'mais') {
                abrirMenu(lote, [
                    {rotulo: 'Marcar como Importante', icone: 'fas fa-star', fn: () => executarAcao('sinalizar', E.marcadas)},
                    {rotulo: 'Tirar de Importante', icone: 'far fa-star', fn: () => executarAcao('tirar_sinal', E.marcadas)},
                    pastaAtual().papel === 'spam' ? {rotulo: 'Não é spam', icone: 'fas fa-inbox', fn: () => executarAcao('nao_spam', E.marcadas)}
                        : {rotulo: 'Marcar como spam', icone: 'fas fa-shield-virus', fn: () => executarAcao('spam', E.marcadas)},
                    '-', ...opcoesMover(Array.from(E.marcadas)),
                ]);
            } else if (lote.dataset.lote === 'encaminhar') encaminharVarias(Array.from(E.marcadas));
            else executarAcao(lote.dataset.lote, E.marcadas);
            return;
        }
        const ler = ev.target.closest('[data-ler]');
        if (ler) { acaoLeitura(ler.dataset.ler, ler); return; }
        const geral = ev.target.closest('[data-geral],[data-geral-abrir],[data-geral-busca],[data-geral-pasta]');
        if (geral) {
            if (geral.dataset.geralAbrir) {
                const uid = Number(geral.dataset.geralAbrir);
                if (E.pasta !== 'INBOX') irParaPasta('INBOX');
                abrirMensagem(uid, {ler: true});
            } else if (geral.dataset.geralBusca) {
                buscaEl.value = geral.dataset.geralBusca; E.pasta = 'INBOX'; E.busca = ''; executarBusca(buscaEl.value);
            } else if (geral.dataset.geralPasta) irParaPasta(geral.dataset.geralPasta, {forcar: true});
            else {
                const f = {nao_lidas: 'nao_lidas', importantes: 'importantes'}[geral.dataset.geral] || '';
                E.pasta = 'INBOX'; E.busca = ''; buscaEl.value = ''; E.filtro = f; E.pagina = 1;
                $$('[data-filtro]').forEach(b => b.classList.toggle('wm-ativo', b.dataset.filtro === f));
                desenharPastas(); carregarLista();
                if (window.innerWidth < 768) app.dataset.vista = 'lista';
            }
            return;
        }
    });

    function acaoLeitura(qual, botao) {
        const msg = E.msg;
        if (qual === 'voltar') { history.length > 1 && history.state && history.state.wm ? history.back() : fecharLeitura(); return; }
        if (!msg) return;
        if (qual === 'responder') responder(msg, false);
        else if (qual === 'todos') responder(msg, true);
        else if (qual === 'encaminhar') { if (E.marcadas.size > 1) encaminharVarias(Array.from(E.marcadas)); else encaminhar(msg); }
        else if (qual === 'imagens') abrirMensagem(msg.uid, {imagens: true, semHistorico: true, ler: true});
        else if (qual === 'detalhes') document.getElementById('wmDetalhes').classList.toggle('hidden');
        else if (qual === 'anterior' || qual === 'seguinte') {
            const i = E.lista.findIndex(m => m.uid === msg.uid) + (qual === 'anterior' ? -1 : 1);
            if (E.lista[i]) abrirMensagem(E.lista[i].uid, {ler: true});
        }
        else if (qual === 'estrela') {
            const ligar = !msg.sinalizada;
            msg.sinalizada = ligar;
            botao.classList.toggle('wm-ativo', ligar);
            botao.querySelector('i').className = (ligar ? 'fas text-amber-500' : 'far') + ' fa-star';
            botao.title = ligar ? 'Tirar de Importante (S)' : 'Marcar como Importante (S)';
            const selo = document.getElementById('wmSeloImportante');
            if (ligar && !selo) $('.wm-msg h2', leituraEl).insertAdjacentHTML('afterend', '<span class="wm-selo-importante" id="wmSeloImportante"><i class="fas fa-star"></i>Importante</span>');
            if (!ligar && selo) selo.remove();
            executarAcao(ligar ? 'sinalizar' : 'tirar_sinal', [msg.uid]);
        }
        else if (qual === 'nao_lida') { executarAcao('nao_lida', alvoDaBarra(msg)); fecharLeitura(); }
        else if (qual === 'mover') abrirMenu(botao, opcoesMover(alvoDaBarra(msg)));
        else if (qual === 'mais') {
            abrirMenu(botao, [
                {rotulo: 'Responder a todos', icone: 'fas fa-reply-all', fn: () => responder(msg, true)},
                {rotulo: 'Encaminhar', icone: 'fas fa-share', fn: () => encaminhar(msg)},
                {rotulo: 'Encaminhar como anexo (.eml)', icone: 'fas fa-paperclip', fn: () => encaminharComoAnexo([msg])},
                {rotulo: 'Abrir em outra janela', icone: 'fas fa-up-right-from-square', fn: () => abrirEmJanela(msg.uid, msg.pasta)},
                ...((msg.de || {}).email ? [{rotulo: 'Sempre mover e-mails deste remetente para…', icone: 'fas fa-folder-tree', fn: () => regraDoRemetente(msg)}] : []),
                {rotulo: 'Imprimir', icone: 'fas fa-print', fn: () => { const f = $('iframe', leituraEl); if (f && f.contentWindow) f.contentWindow.print(); }},
                {rotulo: 'Baixar original (.eml)', icone: 'fas fa-file-arrow-down', fn: () => { window.location.href = URL.original + '?' + new URLSearchParams({pasta: msg.pasta, uid: msg.uid}); }},
                {rotulo: 'Mostrar imagens', icone: 'far fa-image', fn: () => abrirMensagem(msg.uid, {imagens: true, semHistorico: true, ler: true})},
            ]);
        }
        else executarAcao(qual, alvoDaBarra(msg));
    }
    // Com mensagens marcadas na lista, Excluir/Arquivar/Mover da barra de leitura valem para todas
    // elas (antes só a aberta saía — "selecionei várias, excluí e só 1 foi").
    function alvoDaBarra(msg) {
        if (E.marcadas.size) return Array.from(E.marcadas);
        return [msg.uid];
    }

    itensEl.addEventListener('click', ev => {
        const item = ev.target.closest('.wm-item[data-uid]');
        if (!item) return;
        const uid = Number(item.dataset.uid);
        if (E.pasta === '*') { abrirMensagem(uid); return; }
        if (ev.target.closest('[data-acao="estrela"]')) {
            const m = msgDaLista(uid);
            executarAcao(m && m.sinalizada ? 'tirar_sinal' : 'sinalizar', [uid]);
            return;
        }
        const rapida = ev.target.closest('[data-rapida]');
        if (rapida && rapida.dataset.rapida === 'encaminhar') { encaminharVarias(E.marcadas.has(uid) ? Array.from(E.marcadas) : [uid]); return; }
        if (rapida) { executarAcao(rapida.dataset.rapida, E.marcadas.has(uid) ? Array.from(E.marcadas) : [uid]); return; }
        if (ev.target.closest('[data-acao="marcar"]') || ev.ctrlKey || ev.metaKey || ev.shiftKey || E.marcadas.size) {
            marcar(uid, ev.shiftKey);
            return;
        }
        abrirMensagem(uid);
    });

    // Duplo clique: a mensagem numa janela própria (pedido de 03/12/2026). O primeiro
    // clique já abriu na leitura (e marcou como lida); o segundo abre a janela.
    function abrirEmJanela(uid, pasta) {
        const url = URL.janela + '?' + new URLSearchParams({pasta: pasta || E.pasta, uid: uid});
        const larg = Math.max(480, Math.min(1000, (screen.availWidth || 1000) - 60));
        const alt = Math.max(480, Math.min(900, (screen.availHeight || 900) - 60));
        const esq = Math.max(0, Math.round(((screen.availWidth || larg) - larg) / 2));
        const topo = Math.max(0, Math.round(((screen.availHeight || alt) - alt) / 2));
        const jan = window.open(url, 'rc_email_' + uid, `popup=yes,width=${larg},height=${alt},left=${esq},top=${topo}`);
        if (jan) { try { jan.focus(); } catch (e) { /* janela de outro processo */ } }
        else aviso('O navegador bloqueou a janela nova. Libere as janelas pop-up deste site e tente de novo.');
    }
    itensEl.addEventListener('dblclick', ev => {
        const item = ev.target.closest('.wm-item[data-uid]');
        if (!item || ev.target.closest('[data-acao], [data-rapida]')) return;
        const m = msgDaLista(Number(item.dataset.uid));
        if (m && m.rascunho && pastaAtual().papel === 'rascunhos') return;   // rascunho abre no Escrever
        ev.preventDefault();
        abrirEmJanela(Number(item.dataset.uid));
    });
    // O duplo clique não seleciona o texto do item.
    itensEl.addEventListener('mousedown', ev => {
        if (ev.detail > 1 && ev.target.closest('.wm-item[data-uid]')) ev.preventDefault();
    });

    // Arrastar mensagens para uma pasta.
    itensEl.addEventListener('dragstart', ev => {
        const item = ev.target.closest('.wm-item[data-uid]');
        if (!item) return;
        if (E.pasta === '*') { ev.preventDefault(); return; }
        const uid = Number(item.dataset.uid);
        const uids = E.marcadas.has(uid) ? Array.from(E.marcadas) : [uid];
        ev.dataTransfer.setData('application/x-wm-uids', JSON.stringify(uids));
        ev.dataTransfer.effectAllowed = 'move';
        const fantasma = cria(`<div style="position:fixed;top:-100px;padding:.5rem .8rem;border-radius:.7rem;background:#FF6B35;color:#fff;font:600 13px sans-serif">${uids.length > 1 ? uids.length + ' mensagens' : 'Mover 1 mensagem'}</div>`);
        document.body.appendChild(fantasma);
        ev.dataTransfer.setDragImage(fantasma, 10, 10);
        setTimeout(() => fantasma.remove(), 0);
    });
    const colunaPastas = $('.wm-pastas', app);
    // Botão direito numa pasta: o menu dela (09/12/2026).
    colunaPastas.addEventListener('contextmenu', ev => {
        const alvo = ev.target.closest('[data-pasta]');
        if (!alvo) return;
        ev.preventDefault();
        menuDaPasta(alvo.dataset.pasta, alvo);
    });
    colunaPastas.addEventListener('dragover', ev => {
        const alvo = ev.target.closest('[data-pasta]');
        if (!alvo || !Array.from(ev.dataTransfer.types).includes('application/x-wm-uids') || alvo.dataset.pasta === E.pasta) return;
        ev.preventDefault();
        $$('.wm-pasta.wm-alvo').forEach(b => b !== alvo && b.classList.remove('wm-alvo'));
        alvo.classList.add('wm-alvo');
    });
    colunaPastas.addEventListener('dragleave', ev => { const alvo = ev.target.closest('[data-pasta]'); if (alvo) alvo.classList.remove('wm-alvo'); });
    colunaPastas.addEventListener('drop', ev => {
        const alvo = ev.target.closest('[data-pasta]');
        $$('.wm-pasta.wm-alvo').forEach(b => b.classList.remove('wm-alvo'));
        if (!alvo) return;
        ev.preventDefault();
        let uids = [];
        try { uids = JSON.parse(ev.dataTransfer.getData('application/x-wm-uids') || '[]'); } catch (e) { uids = []; }
        const destino = E.pastas.find(p => p.id === alvo.dataset.pasta);
        if (!uids.length || !destino) return;
        if (destino.papel === 'lixeira') executarAcao('lixeira', uids);
        else executarAcao('mover', uids, destino.id);
    });

    // Busca — como o webmail do servidor: assunto, remetente e destinatários na hora (~0,2 s);
    // o texto das mensagens vem depois, em segundo plano, e entra na lista quando chega.
    const espera = ms => new Promise(r => setTimeout(r, ms));
    function filtroInstantaneo(termo) {
        // Enquanto o servidor responde, já filtra o que está na tela.
        const alvo = semAcento(termo);
        const vistos = E.lista.filter(m => semAcento([m.assunto, nomeDe(m.de), (m.de || {}).email, m.previa].join(' ')).includes(alvo));
        const guardada = E.lista;
        E.lista = vistos; E.total = vistos.length; E.soNoTexto = new Set(); E.totalNoTexto = 0;
        desenharLista();
        E.lista = guardada;
        desenharStatusBusca(true);
    }
    async function executarBusca(termo) {
        termo = (termo || '').trim();
        if (termo === E.busca) return;
        const token = ++E.buscaToken;
        E.busca = termo; E.pagina = 1;
        E.texto = {estado: '', total: 0, ativo: false};
        E.soNoTexto = new Set(); E.totalNoTexto = 0;
        if (!termo) {
            if (E.pasta === '*') E.pasta = E.pastaAntesBusca || 'INBOX';
            E.escopoBusca = 'todas';
            desenharPastas();
            await carregarLista({silencioso: E.lista.length > 0}); return;
        }
        // A busca procura em todas as pastas (09/12/2026); "Só em <pasta>" volta para a de antes.
        if (E.escopoBusca === 'todas' && E.pasta !== '*') {
            E.pastaAntesBusca = E.pasta; E.pasta = '*'; E.marcadas.clear();
            // A mensagem aberta é de uma pasta só: na lista de todas as pastas ela fecha (as ações dela
            // e o número dela não valem mais aqui).
            if (E.aberta) { fecharLeitura(); historico(false); }
        }
        desenharPastas();
        filtroInstantaneo(termo);
        await carregarLista({silencioso: true});
        if (token !== E.buscaToken || termo.length < 3 || E.pasta === '*') { desenharStatusBusca(false); return; }
        acompanharBuscaTexto(token, termo);
    }
    async function acompanharBuscaTexto(token, termo) {
        E.texto = {estado: 'procurando', total: 0, ativo: true};
        desenharStatusBusca(false);
        await espera(500);                                 // a pessoa ainda pode estar digitando
        let ultimoTotal = -1;
        for (let volta = 0; volta < 240; volta++) {
            if (token !== E.buscaToken) return;
            let d;
            try {
                d = await api(URL.buscaTexto, {params: {pasta: E.pasta, busca: termo, filtro: E.filtro}});
            } catch (e) {
                E.texto = {estado: 'erro', erro: e.message, ativo: false}; desenharStatusBusca(false); return;
            }
            if (token !== E.buscaToken) return;
            E.texto = {estado: d.estado, total: d.total || 0, erro: d.erro, ativo: d.estado !== 'erro'};
            if ((d.estado === 'parcial' || d.estado === 'pronto') && d.total !== ultimoTotal) {
                ultimoTotal = d.total;
                await carregarLista({silencioso: true});       // o que só está no texto entra com destaque
            } else {
                desenharStatusBusca(false);
            }
            if (d.estado === 'pronto' || d.estado === 'erro') return;
            await espera(volta < 10 ? 800 : 1500);
        }
    }
    function limparBusca() { buscaEl.value = ''; executarBusca(''); }
    function trocarEscopoBusca(escopo) {
        const termo = E.busca;
        E.escopoBusca = escopo;
        if (escopo === 'pasta' && E.pasta === '*') E.pasta = E.pastaAntesBusca || 'INBOX';
        E.busca = '';                       // força refazer a busca no escopo novo
        executarBusca(termo);
    }
    const buscaDigitando = debounce(() => {
        const v = buscaEl.value.trim();
        if (v.length >= 2 || !v) executarBusca(v);
    }, 280);
    buscaEl.addEventListener('input', buscaDigitando);
    document.getElementById('wmBuscaForm').addEventListener('submit', ev => {
        ev.preventDefault();
        executarBusca(buscaEl.value);
    });
    buscaEl.addEventListener('search', () => { if (!buscaEl.value && E.busca) executarBusca(''); });
    buscaEl.addEventListener('keydown', ev => { if (ev.key === 'Escape' && buscaEl.value) { ev.preventDefault(); limparBusca(); } });

    // Teclado
    document.addEventListener('keydown', ev => {
        const t = ev.target;
        // Ctrl+Z / Cmd+Z fora de campo de texto: desfaz a última ação na caixa.
        if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && !ev.altKey && (ev.key === 'z' || ev.key === 'Z')
            && !(t.closest && t.closest('input, textarea, select, [contenteditable="true"], .wm-compor, .wm-fundo-modal'))) {
            ev.preventDefault();
            desfazer();
            return;
        }
        if (t.closest && (t.closest('input, textarea, select, [contenteditable="true"]') || t.closest('.wm-compor, .wm-fundo-modal'))) {
            if (ev.key === 'Escape' && t === buscaEl) buscaEl.blur();
            return;
        }
        if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
        const msg = E.msg;
        const k = ev.key;
        const mover = passo => {
            if (!E.lista.length) return;
            E.foco = Math.max(0, Math.min(E.lista.length - 1, (E.foco < 0 ? (passo > 0 ? -1 : 0) : E.foco) + passo));
            if (E.aberta) abrirMensagem(E.lista[E.foco].uid, {ler: true}); else marcarFoco();
        };
        const mapa = {
            c: () => abrirCompor(), '/': () => { buscaEl.focus(); buscaEl.select(); },
            j: () => mover(1), ArrowDown: () => mover(1), k: () => mover(-1), ArrowUp: () => mover(-1),
            Enter: () => { if (E.lista[E.foco]) abrirMensagem(E.lista[E.foco].uid); },
            o: () => { if (E.lista[E.foco]) abrirMensagem(E.lista[E.foco].uid); },
            x: () => { if (E.lista[E.foco]) marcar(E.lista[E.foco].uid, false); },
            r: () => responder(msg, false), a: () => responder(msg, true), f: () => { if (E.marcadas.size) encaminharVarias(Array.from(E.marcadas)); else if (msg) encaminhar(msg); else if (E.lista[E.foco]) encaminharVarias([E.lista[E.foco].uid]); },
            e: () => alvoAtual() && executarAcao('arquivo', alvoAtual()),
            '#': () => alvoAtual() && executarAcao('lixeira', alvoAtual()),
            Delete: () => alvoAtual() && executarAcao('lixeira', alvoAtual()),
            s: () => { const m = msg ? msg : E.lista[E.foco]; if (m) executarAcao(m.sinalizada ? 'tirar_sinal' : 'sinalizar', [m.uid]); },
            u: () => { if (msg) { executarAcao('nao_lida', [msg.uid]); fecharLeitura(); } },
            '?': () => mostrarAtalhos(),
            Escape: () => { if (menuAberto) fecharMenu(); else if (E.marcadas.size) { E.marcadas.clear(); atualizarLote(); } else if (E.aberta) fecharLeitura();
                else if (document.documentElement.classList.contains('wm-tela-cheia')) telaCheia(false); },
        };
        const fn = mapa[k] || mapa[k.toLowerCase && k.length === 1 ? k.toLowerCase() : k];
        if (fn) { ev.preventDefault(); fn(); }
    });
    function alvoAtual() {
        if (E.marcadas.size) return Array.from(E.marcadas);
        if (E.aberta) return [E.aberta];
        if (E.lista[E.foco]) return [E.lista[E.foco].uid];
        return null;
    }

    // ── Selo "ao vivo": quando a caixa conversou com o servidor pela última vez ──
    const vivoEl = document.getElementById('wmVivo');
    function sincronizou(ok) {
        E.semConexao = !ok;
        if (ok) E.sincronizadoEm = Date.now();
        desenharVivo();
    }
    function desenharVivo() {
        if (!vivoEl) return;
        const texto = vivoEl.querySelector('[data-vivo-texto]');
        vivoEl.classList.toggle('wm-vivo-erro', E.semConexao);
        if (E.semConexao) { texto.textContent = 'Sem conexão · tentando de novo'; return; }
        if (!E.sincronizadoEm) { texto.textContent = 'Conectando…'; return; }
        const s = Math.round((Date.now() - E.sincronizadoEm) / 1000);
        texto.textContent = s < 15 ? 'Sincronizado agora' : s < 60 ? `Sincronizado há ${s} s` : `Sincronizado há ${Math.round(s / 60)} min`;
        vivoEl.title = 'Última conversa com o servidor: ' + new Date(E.sincronizadoEm).toLocaleTimeString('pt-BR');
    }
    setInterval(desenharVivo, 5000);

    // ── Novidades: confere a caixa de entrada de tempos em tempos ─────────
    async function conferirNovidades(emSegundoPlano) {
        if (document.hidden && emSegundoPlano !== true) return;
        try {
            const d = await api(URL.novidades);
            sincronizou(true);
            const entrada = pastaPorPapel('entrada');
            if (entrada && entrada.nao_lidas !== d.nao_lidas) { entrada.nao_lidas = d.nao_lidas; entrada.total = d.total; desenharPastas(); atualizarTitulo(); }
            // Mexeram na caixa em outro lugar (celular, Outlook): a lista acompanha.
            const naEntrada = E.pasta === 'INBOX' && E.pagina === 1 && !E.busca;
            if (naEntrada && E.ultimoTotal !== null && d.total !== E.ultimoTotal && !(E.uidnext && d.uidnext > E.uidnext)) {
                carregarLista({silencioso: true});
            }
            E.ultimoTotal = d.total;
            if (E.uidnext && d.uidnext > E.uidnext) {
                const novas = d.uidnext - E.uidnext;
                E.resumo = null;
                if (E.pasta === 'INBOX' && E.pagina === 1 && !E.busca) carregarLista({silencioso: true});
                aviso(novas > 1 ? `${novas} novas mensagens` : 'Nova mensagem na caixa de entrada', {icone: 'fa-envelope',
                    acao: E.pasta === 'INBOX' ? null : {rotulo: 'Ver', fn: () => irParaPasta('INBOX')}});
                notificarNoComputador(novas);
            }
            E.uidnext = d.uidnext;
        } catch (e) { sincronizou(false); /* tenta de novo na próxima volta */ }
    }
    // Com a aba do e-mail em segundo plano, a novidade aparece como notificação do sistema. Quem
    // está inscrito no push do portal já recebe pelo servidor (webmail/avisos.py): não repete.
    function notificarNoComputador(novas) {
        if (!document.hidden || !CFG.avisarNovos || !('Notification' in window) || Notification.permission !== 'granted') return;
        try { if (window.isPushSubscribed && window.isPushSubscribed()) return; } catch (e) { /* segue */ }
        try {
            const n = new Notification(novas > 1 ? `${novas} e-mails novos` : 'Novo e-mail', {
                body: CFG.email, icon: '/static/images/logo.png', tag: 'rc-email'});
            n.onclick = () => { window.focus(); irParaPasta('INBOX', {forcar: true}); n.close(); };
        } catch (e) { /* navegador sem suporte a notificação fora do service worker */ }
    }
    // As novidades seguem chegando com a aba em segundo plano (antes paravam): é o que avisa.
    setInterval(() => { if (document.hidden) conferirNovidades(true); }, 60000);
    setInterval(conferirNovidades, 20000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) conferirNovidades(); });
    window.addEventListener('focus', debounce(conferirNovidades, 400));

    // ── Início ────────────────────────────────────────────────────────────
    if (lembrado('wmTelaCheia')) telaCheia(true);
    if (lembrado('wmSemPastas')) semPastas(true);
    // O base.html liga o menu (e o rcRecolherMenu) no DOMContentLoaded, depois deste script.
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => setTimeout(() => { recolherMenuPortal(); ajustarAltura(); }, 0));
    else recolherMenuPortal();
    ajustarAltura();
    const inicio = lerEndereco();
    E.pasta = inicio.pasta;
    carregarPastas();
    carregarLista().then(() => {
        if (inicio.uid) abrirMensagem(inicio.uid, {semHistorico: true, ler: true});
    });
    if (!inicio.uid) mostrarVisaoGeral();
    conferirNovidades();
    setTimeout(ajustarAltura, 300);
})();
