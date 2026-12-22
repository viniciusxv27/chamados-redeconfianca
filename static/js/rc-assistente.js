/* Janela flutuante do assistente (templates/assistente/_widget.html).
 *
 * A conversa fica no sessionStorage, por usuário: sobrevive à troca de página na
 * mesma aba e não aparece para quem entrar depois no mesmo navegador. O servidor
 * só é chamado quando a pessoa abre a janela ou pergunta.
 *
 * Desde 09/11/2026 é uma conversa só (antes: abas "Orientação" e "Claude"). Tudo vai
 * para /assistente/perguntar/: com Claude, a resposta dele já vem alimentada pela
 * busca da orientação; sem Claude, vem a orientação. Os cartões (POPs, páginas,
 * chamado) aparecem nos dois casos.
 *
 * Desde 22/12/2026 o clipe anexa imagem, vídeo e documento (também colando ou arrastando),
 * com as mesmas regras da página /assistente/ (assistente/anexos.py).
 */
(function () {
    'use strict';

    var raiz = document.getElementById('rcAssist');
    if (!raiz) return;

    var fab = document.getElementById('rcaFab');
    var janela = document.getElementById('rcaJanela');
    var msgs = document.getElementById('rcaMsgs');
    var form = document.getElementById('rcaForm');
    var campo = document.getElementById('rcaTexto');
    var enviar = document.getElementById('rcaEnviar');
    var subtitulo = document.getElementById('rcaSubtitulo');
    var linkPagina = document.getElementById('rcaPagina');
    var clipe = document.getElementById('rcaClipe');
    var seletor = document.getElementById('rcaArquivo');
    var faixa = document.getElementById('rcaAnexos');

    var PREFIXO = 'rcAssist:';
    var CHAVE = PREFIXO + raiz.dataset.uid;
    var MAX_FALAS = 40;
    var CELULAR = window.matchMedia('(max-width: 639px)');
    var SUGESTOES = ['Como fazer uma sangria?', 'Como abrir um chamado?', 'Onde vejo meu contracheque?', 'Como consulto minhas férias?'];

    var estado = {aberto: false, falas: [], claude: false};
    var embutido = document.getElementById('rcAssistEmbutido');
    var estadoPedido = false;
    var enviando = false;
    var anexar = null;        // {url, tirar, aceitos, max}: vem do servidor, só para quem tem o Claude
    var anexos = [];          // {arquivo, nome, tipo, estado: subindo|ok|erro, id, url, el}
    var fila = Promise.resolve();
    var LIMITE_MB = {IMAGEM: 10, PDF: 25, DOCUMENTO: 25, VIDEO: 100};

    // -- memória da aba --
    function lerMemoria() {
        try {
            // Outra pessoa entrou nesta aba: a conversa anterior não fica guardando lugar.
            for (var i = sessionStorage.length - 1; i >= 0; i--) {
                var k = sessionStorage.key(i);
                if (k && k.indexOf(PREFIXO) === 0 && k !== CHAVE) sessionStorage.removeItem(k);
            }
            var salvo = JSON.parse(sessionStorage.getItem(CHAVE) || 'null');
            if (salvo && salvo.falas) {
                estado.aberto = !!salvo.aberto;
                estado.claude = !!salvo.claude;
                // Conversa guardada no formato antigo (duas abas): fica a da aba que estava aberta.
                estado.falas = Array.isArray(salvo.falas) ? salvo.falas
                    : ((salvo.modo === 'claude' ? salvo.falas.claude : salvo.falas.orienta) || []);
            }
        } catch (e) { /* sem armazenamento: a conversa vale só nesta página */ }
    }
    function salvar() {
        try {
            sessionStorage.setItem(CHAVE, JSON.stringify(estado));
        } catch (e) { /* idem */ }
    }

    // -- desenho --
    function el(tag, classe, texto) {
        var n = document.createElement(tag);
        if (classe) n.className = classe;
        if (texto !== undefined) n.textContent = texto;
        return n;
    }
    function fimDaConversa() { msgs.scrollTop = msgs.scrollHeight; }

    function markdown(destino, texto) {
        if (window.RCMarkdown) {
            destino.classList.add('rc-md');
            destino.innerHTML = window.RCMarkdown.render(texto);
        } else {
            destino.style.whiteSpace = 'pre-wrap';
            destino.textContent = texto;
        }
    }

    // Só caminho do próprio portal vira cartão. O servidor já garante; aqui é a segunda trava.
    function caminhoInterno(url) {
        return typeof url === 'string' && /^\/(?!\/)/.test(url);
    }

    var ICONES = {pop: 'fa-file-lines', arquivo: 'fa-file', treinamento: 'fa-circle-play', trilha: 'fa-route', pagina: 'fa-window-maximize'};

    function grupoDeCartoes(destino, titulo, itens) {
        itens = (itens || []).filter(function (i) { return caminhoInterno(i.url); });
        if (!itens.length) return;
        var grupo = el('div', 'rca-grupo');
        grupo.appendChild(el('div', 'rca-grupo-titulo', titulo));
        itens.forEach(function (item) {
            var a = el('a', 'rca-cartao');
            a.href = item.url;
            var icone = el('i', 'fas ' + (ICONES[item.tipo] || 'fa-link'));
            icone.setAttribute('aria-hidden', 'true');
            a.appendChild(icone);
            var corpo = el('span');
            corpo.appendChild(el('strong', '', item.titulo));
            var detalhe = [item.tipo === 'pagina' ? '' : item.rotulo, item.resumo].filter(Boolean).join(' · ');
            if (detalhe) corpo.appendChild(el('small', '', detalhe));
            a.appendChild(corpo);
            grupo.appendChild(a);
        });
        destino.appendChild(grupo);
    }

    function desenharFala(fala) {
        if (fala.papel === 'user') {
            var minha = el('div', 'rca-fala rca-pessoa', fala.texto);
            (fala.anexos || []).forEach(function (a) {
                var link = el('a', 'rca-anexo-fala');
                if (caminhoInterno(a.url)) link.href = a.url;
                var clip = el('i', 'fas ' + iconeDoAnexo(a.tipo, a.nome));
                clip.setAttribute('aria-hidden', 'true');
                link.appendChild(clip);
                link.appendChild(el('span', '', a.nome));
                minha.appendChild(link);
            });
            msgs.appendChild(minha);
            return;
        }
        if (fala.erro) {
            msgs.appendChild(el('div', 'rca-fala rca-erro', fala.texto));
            return;
        }
        var bolha = el('div', 'rca-fala rca-bot');
        var texto = el('div');
        markdown(texto, fala.texto);
        bolha.appendChild(texto);
        grupoDeCartoes(bolha, 'POPs e documentos', fala.fontes);
        grupoDeCartoes(bolha, 'Páginas do portal', fala.paginas);
        if (fala.chamado && caminhoInterno(fala.chamado.url)) {
            var botao = el('a', 'rca-chamado');
            botao.href = fala.chamado.url;
            var icone = el('i', 'fas fa-ticket');
            icone.setAttribute('aria-hidden', 'true');
            botao.appendChild(icone);
            botao.appendChild(el('span', '', fala.chamado.rotulo || 'Abrir chamado'));
            bolha.appendChild(botao);
            bolha.appendChild(el('small', 'rca-chamado-nota', 'Abre o formulário preenchido para você revisar e enviar.'));
        }
        msgs.appendChild(bolha);
    }

    function desenharVazio() {
        var vazio = el('div', 'rca-vazio');
        // O robô do assistente (o mesmo do botão); sem a imagem, fica o ícone de antes.
        var icone;
        if (raiz.dataset.robo) {
            icone = el('img', 'rca-vazio-robo');
            icone.src = raiz.dataset.robo;
            icone.alt = '';
        } else {
            icone = el('i', 'fas fa-comments');
            icone.setAttribute('aria-hidden', 'true');
        }
        vazio.appendChild(icone);
        vazio.appendChild(el('p', '', estado.claude
            ? 'Pergunte o que precisar: passo a passo e POPs, preço dos planos, seus dados do portal (ponto, vendas, metas, resultados) e os BIs. Se for o caso, deixo um chamado pronto para você revisar.'
            : 'Descreva a sua dúvida. Mostro o passo a passo, os POPs e as páginas e, se precisar, deixo um chamado pronto para você revisar.'));
        var lista = el('div', 'rca-sugestoes');
        (estado.claude ? ['Quanto custa a móvel do Vivo Total Ultra?'].concat(SUGESTOES.slice(0, 3)) : SUGESTOES).forEach(function (s) {
            var b = el('button', 'rca-sugestao', s);
            b.type = 'button';
            b.addEventListener('click', function () { perguntar(s); });
            lista.appendChild(b);
        });
        vazio.appendChild(lista);
        msgs.appendChild(vazio);
    }

    function desenhar() {
        msgs.textContent = '';
        if (!estado.falas.length) desenharVazio();
        estado.falas.forEach(desenharFala);
        subtitulo.textContent = estado.claude ? 'POPs, planos e seus dados' : 'Dúvidas, POPs e páginas';
        fimDaConversa();
    }

    // -- carregamento sob demanda --
    function carregarMarkdown() {
        if (window.RCMarkdown || document.getElementById('rcaScriptMarkdown')) return;
        var s = document.createElement('script');
        s.id = 'rcaScriptMarkdown';
        s.src = raiz.dataset.urlMarkdown;
        s.onload = desenhar;
        document.head.appendChild(s);
    }

    function pedirEstado() {
        if (estadoPedido) return;
        estadoPedido = true;
        fetch(raiz.dataset.urlEstado, {credentials: 'same-origin', headers: {'X-Requested-With': 'XMLHttpRequest'}})
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                if (!d) return;
                estado.claude = !!d.claude;
                anexar = d.anexos || null;
                clipe.hidden = !anexar;
                if (anexar) seletor.accept = anexar.aceitos;
                desenhar();
                salvar();
                if (d.pagina_claude && !embutido) {
                    linkPagina.href = d.pagina_claude;
                    linkPagina.hidden = false;
                }
            })
            .catch(function () { estadoPedido = false; });
    }

    // -- abrir e fechar --
    function ajustarAltura() {
        if (!CELULAR.matches || embutido) return;
        var altura = window.visualViewport ? window.visualViewport.height : window.innerHeight;
        janela.style.setProperty('--rca-altura', altura + 'px');
    }

    function abrir() {
        estado.aberto = true;
        janela.hidden = false;
        fab.setAttribute('aria-expanded', 'true');
        fab.setAttribute('aria-label', 'Fechar a Conf.IA');
        if (CELULAR.matches) document.documentElement.classList.add('rca-travado');
        // As duas janelas moram no mesmo canto: abre uma de cada vez.
        var suporte = document.getElementById('supportChatWindow');
        if (suporte) suporte.style.display = 'none';
        ajustarAltura();
        carregarMarkdown();
        pedirEstado();
        desenhar();
        salvar();
        if (!CELULAR.matches) campo.focus();
    }

    function fechar() {
        estado.aberto = false;
        janela.hidden = true;
        fab.setAttribute('aria-expanded', 'false');
        fab.setAttribute('aria-label', 'Abrir a Conf.IA');
        document.documentElement.classList.remove('rca-travado');
        salvar();
    }

    // -- perguntar --
    function historicoParaOServidor(falas) {
        return falas.filter(function (f) { return !f.erro; }).slice(-6).map(function (f) {
            var nomes = (f.anexos || []).map(function (a) { return a.nome; }).join(', ');
            return {papel: f.papel, texto: (f.texto || '') + (nomes ? (f.texto ? '\n' : '') + '[anexou: ' + nomes + ']' : '')};
        });
    }

    // -- anexos --
    function tipoLocal(f) {
        var ext = ((f.name || '').split('.').pop() || '').toLowerCase();
        if (ext === 'pdf') return 'PDF';
        if (/^image\//.test(f.type) || /^(jpe?g|png|webp|gif|bmp|heic|heif)$/.test(ext)) return 'IMAGEM';
        if (/^video\//.test(f.type) || /^(mp4|mov|m4v|webm|mkv|avi|3gp|mpe?g)$/.test(ext)) return 'VIDEO';
        return 'DOCUMENTO';
    }
    function iconeDoAnexo(tipo, nome) {
        var ext = ((nome || '').split('.').pop() || '').toLowerCase();
        return {docx: 'fa-file-word', pptx: 'fa-file-powerpoint', xlsx: 'fa-file-excel', xlsm: 'fa-file-excel', csv: 'fa-file-csv'}[ext]
            || {IMAGEM: 'fa-image', PDF: 'fa-file-pdf', VIDEO: 'fa-film'}[tipo] || 'fa-file-lines';
    }
    function subindo() { return anexos.some(function (a) { return a.estado === 'subindo'; }); }
    function atualizarAnexos() {
        faixa.hidden = !anexos.length;
        enviar.disabled = enviando || subindo();
        clipe.disabled = enviando;
    }
    function dizer(a, texto) {
        a.el.querySelector('small').textContent = texto;
        a.el.classList.toggle('rca-chip-erro', a.estado === 'erro');
    }
    function pedir(url, corpo) {
        return fetch(url, {method: 'POST', credentials: 'same-origin', body: corpo,
            headers: {'X-CSRFToken': raiz.dataset.csrf, 'X-Requested-With': 'XMLHttpRequest'}});
    }
    function tirarNoServidor(id) {
        pedir(anexar.tirar.replace('/0/', '/' + id + '/')).catch(function () { /* o servidor limpa depois */ });
    }
    function tirar(a) {
        a.tirado = true;
        if (a.estado === 'ok') tirarNoServidor(a.id);
        a.el.remove();
        anexos = anexos.filter(function (x) { return x !== a; });
        atualizarAnexos();
    }
    function chip(a) {
        var n = el('div', 'rca-chip');
        n.title = a.nome;
        var desenho = el('i', 'fas ' + iconeDoAnexo(a.tipo, a.nome));
        desenho.setAttribute('aria-hidden', 'true');
        n.appendChild(desenho);
        var texto = el('span');
        texto.appendChild(el('strong', '', a.nome));
        texto.appendChild(el('small', '', ''));
        n.appendChild(texto);
        var x = el('button');
        x.type = 'button';
        x.setAttribute('aria-label', 'Tirar ' + a.nome);
        x.innerHTML = '<i class="fas fa-xmark" aria-hidden="true"></i>';
        x.addEventListener('click', function () { tirar(a); });
        n.appendChild(x);
        a.el = n;
        return n;
    }
    function subir(a) {
        if (a.tirado) return Promise.resolve();
        var dados = new FormData();
        dados.append('arquivo', a.arquivo, a.nome);
        return pedir(anexar.url, dados)
            .then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (d) { return {ok: r.ok, d: d}; });
            })
            .then(function (res) {
                var x = res.d.anexo;
                if (a.tirado) { if (x) tirarNoServidor(x.id); return; }
                if (res.ok && x) {
                    a.estado = 'ok'; a.id = x.id; a.url = x.url;
                    dizer(a, x.tamanho + (x.aviso ? ' · ' + x.aviso : ''));
                } else {
                    a.estado = 'erro';
                    dizer(a, res.d.erro || 'Não consegui preparar este arquivo.');
                }
            })
            .catch(function () { if (!a.tirado) { a.estado = 'erro'; dizer(a, 'O envio falhou. Tire e anexe de novo.'); } })
            .then(atualizarAnexos);
    }
    function adicionar(arquivos) {
        if (!anexar || enviando) return;
        Array.prototype.forEach.call(arquivos || [], function (f) {
            var tipo = tipoLocal(f);
            var a = {arquivo: f, tipo: tipo, estado: 'subindo', nome: f.name || ('print.' + ((f.type || 'image/png').split('/')[1] || 'png'))};
            faixa.appendChild(chip(a));
            anexos.push(a);
            if (anexos.filter(function (x) { return x.estado !== 'erro'; }).length > anexar.max) {
                a.estado = 'erro'; dizer(a, 'Até ' + anexar.max + ' anexos por mensagem.');
            } else if (f.size > LIMITE_MB[tipo] * 1048576) {
                a.estado = 'erro'; dizer(a, 'Passa de ' + LIMITE_MB[tipo] + ' MB.');
            } else {
                dizer(a, tipo === 'VIDEO' ? 'Preparando o vídeo…' : 'Enviando…');
                fila = fila.then(function () { return subir(a); });
            }
        });
        atualizarAnexos();
    }
    function temArquivo(e) {
        return anexar && e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') > -1;
    }

    function travar(sim) {
        enviando = sim;
        campo.disabled = sim;
        atualizarAnexos();
    }

    function perguntar(texto) {
        texto = (texto || '').trim();
        var prontos = anexos.filter(function (a) { return a.estado === 'ok'; });
        if (enviando || subindo() || (!texto && !prontos.length)) return;
        var falas = estado.falas;
        var corpo = {mensagem: texto, historico: historicoParaOServidor(falas)};
        var minha = {papel: 'user', texto: texto};
        if (prontos.length) {
            corpo.anexos = prontos.map(function (a) { return a.id; });
            minha.anexos = prontos.map(function (a) { return {id: a.id, nome: a.nome, tipo: a.tipo, url: a.url}; });
        } else {
            // Continua a conversa sobre o arquivo mandado há pouco: ele segue junto.
            var comAnexo = falas.slice(-6).filter(function (f) { return f.anexos && f.anexos.length && !f.semLeitura; }).pop();
            if (comAnexo) corpo.anexos_antes = comAnexo.anexos.map(function (a) { return a.id; });
        }
        var levados = anexos;
        levados.forEach(function (a) { a.el.remove(); });
        anexos = [];

        falas.push(minha);
        if (falas.length > MAX_FALAS) falas.splice(0, falas.length - MAX_FALAS);
        campo.value = '';
        campo.style.height = 'auto';
        salvar();
        desenhar();
        travar(true);
        var pensando = el('div', 'rca-fala rca-pensando', estado.claude ? 'Pensando… consultas e análises podem levar alguns minutos.' : 'Procurando no portal…');
        msgs.appendChild(pensando);
        fimDaConversa();

        // Com o Claude a resposta chega aos poucos (NDJSON): status, pedaços do texto e o fim.
        var transmite = !!(estado.claude && window.ReadableStream && window.TextDecoder);
        if (transmite) corpo.stream = true;
        var inicio = Date.now(), status = pensando.textContent, parcial = null, acumulado = '', quadro = null;
        var relogio = setInterval(function () {
            var s = Math.round((Date.now() - inicio) / 1000);
            if (pensando.isConnected) pensando.textContent = status + (s >= 5 ? ' · ' + s + ' s' : '');
        }, 1000);

        function desenharParcial() {
            quadro = null;
            if (!parcial) {
                if (pensando.isConnected) pensando.remove();
                parcial = el('div', 'rca-fala rca-bot');
                msgs.appendChild(parcial);
            }
            markdown(parcial, acumulado);
            fimDaConversa();
        }

        // Sem resposta, o arquivo volta para a faixa: dá para mandar de novo sem anexar outra vez.
        function devolver() {
            if (!prontos.length) return;
            minha.semLeitura = true;
            prontos.forEach(function (a) { faixa.appendChild(a.el); });
            anexos = prontos.concat(anexos);
        }

        function registrar(d) {
            if (d.erro) {
                falas.push({papel: 'assistant', erro: true, texto: d.erro});
                devolver();
            } else {
                falas.push({
                    papel: 'assistant',
                    texto: d.resposta || '',
                    fontes: d.fontes || [],
                    paginas: d.paginas || [],
                    chamado: d.chamado || null,
                });
            }
        }

        function lerEventos(resposta) {
            var leitor = resposta.body.getReader(), decod = new TextDecoder(), resto = '', final = null;
            function evento(d) {
                if (d.tipo === 'status') {
                    status = d.texto + '…';
                    if (!parcial && pensando.isConnected) pensando.textContent = status;
                } else if (d.tipo === 'texto') {
                    acumulado += d.delta;
                    if (!quadro) quadro = requestAnimationFrame(desenharParcial);
                } else if (d.tipo === 'limpar') {
                    acumulado = '';
                    if (quadro) { cancelAnimationFrame(quadro); quadro = null; }
                    if (parcial) { parcial.remove(); parcial = null; }
                    if (!pensando.isConnected) { pensando.textContent = status; msgs.appendChild(pensando); }
                } else if (d.tipo === 'fim' || d.tipo === 'erro') {
                    final = d;
                }
            }
            function passo() {
                return leitor.read().then(function (r) {
                    resto += decod.decode(r.value || new Uint8Array(), {stream: !r.done});
                    var linhas = resto.split('\n');
                    resto = r.done ? '' : linhas.pop();
                    linhas.forEach(function (l) {
                        if (!l.trim()) return;
                        try { evento(JSON.parse(l)); } catch (err) { /* linha quebrada: ignora */ }
                    });
                    if (!r.done) return passo();
                    return final || {erro: 'A conexão caiu antes do fim. Tente de novo.'};
                });
            }
            return passo();
        }

        fetch(raiz.dataset.urlUnica, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': raiz.dataset.csrf, 'X-Requested-With': 'XMLHttpRequest'},
            body: JSON.stringify(corpo),
        })
            .then(function (r) {
                // Sessão vencida ou bloqueio do portal chegam como redirect para uma tela, não como JSON.
                var tipo = r.headers.get('content-type') || '';
                if (transmite && r.ok && tipo.indexOf('ndjson') !== -1) return lerEventos(r);
                if (tipo.indexOf('application/json') === -1) {
                    throw new Error('A sua sessão expirou ou há uma pendência no portal. Recarregue a página.');
                }
                return r.json();
            })
            .then(registrar)
            .catch(function (e) {
                var aviso = e && e.message && e.message.indexOf('Recarregue') !== -1 ? e.message : 'Sem conexão. Tente de novo.';
                falas.push({papel: 'assistant', erro: true, texto: aviso});
                devolver();
            })
            .then(function () {
                clearInterval(relogio);
                if (quadro) cancelAnimationFrame(quadro);
                travar(false);
                salvar();
                desenhar();
                if (!CELULAR.matches) campo.focus();
            });
    }

    // -- eventos --
    fab.addEventListener('click', function () {
        if (janela.hidden) { abrir(); } else { fechar(); }
    });
    document.getElementById('rcaFechar').addEventListener('click', fechar);
    document.getElementById('rcaLimpar').addEventListener('click', function () {
        estado.falas = [];
        salvar();
        desenhar();
    });
    form.addEventListener('submit', function (e) {
        e.preventDefault();
        perguntar(campo.value);
    });
    campo.addEventListener('input', function () {
        campo.style.height = 'auto';
        campo.style.height = Math.min(campo.scrollHeight, 112) + 'px';
    });
    campo.addEventListener('keydown', function (e) {
        // No celular o Enter do teclado quebra linha: quem envia é o botão.
        if (e.key === 'Enter' && !e.shiftKey && !CELULAR.matches) {
            e.preventDefault();
            perguntar(campo.value);
        }
    });
    clipe.addEventListener('click', function () { seletor.click(); });
    seletor.addEventListener('change', function () { adicionar(seletor.files); seletor.value = ''; });
    campo.addEventListener('paste', function (e) {
        var arquivos = (e.clipboardData && e.clipboardData.files) || [];
        if (anexar && arquivos.length) { e.preventDefault(); adicionar(arquivos); }
    });
    janela.addEventListener('dragover', function (e) { if (temArquivo(e)) { e.preventDefault(); janela.classList.add('rca-arrastando'); } });
    janela.addEventListener('dragleave', function (e) { if (!janela.contains(e.relatedTarget)) janela.classList.remove('rca-arrastando'); });
    janela.addEventListener('drop', function (e) {
        if (!temArquivo(e)) return;
        e.preventDefault();
        janela.classList.remove('rca-arrastando');
        adicionar(e.dataTransfer.files);
    });
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && !janela.hidden && !embutido) fechar();
    });
    // No computador o link abre em outra aba e a conversa continua aqui; no celular
    // abre na mesma (funciona também no app) e a janela sai da frente da página.
    msgs.addEventListener('click', function (e) {
        var a = e.target.closest('a[href]');
        if (!a) return;
        if (CELULAR.matches) {
            if (!embutido) { estado.aberto = false; salvar(); }
        } else {
            a.target = '_blank';
            a.rel = 'noopener';
        }
    });
    var botaoSuporte = document.getElementById('supportChatToggle');
    if (botaoSuporte && !embutido) botaoSuporte.addEventListener('click', function () { if (!janela.hidden) fechar(); });
    if (window.visualViewport) window.visualViewport.addEventListener('resize', ajustarAltura);

    // -- início --
    lerMemoria();
    if (embutido) {
        raiz.classList.add('rca-na-pagina');
        janela.classList.add('rca-embutida');
        embutido.appendChild(raiz);
        abrir();
    } else if (estado.aberto && !CELULAR.matches) {
        abrir();
    } else {
        estado.aberto = false;
    }
})();
