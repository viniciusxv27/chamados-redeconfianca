/* Campo "Fornecedor" que busca quem já foi lançado.
 *
 * Pedido (18/12/2026): "Quando for digitando 'Fornecedor', ele busca os que ja foram e mostra as opções, caso
 * selecionar, deve preencher o CNPJ".
 *
 *   <input name="pessoa_nome" data-fornecedor-busca="/financeiro/pagar/fornecedores/" data-fornecedor-doc="pessoa_documento">
 *
 * A lista vem do servidor uma vez (só o que a pessoa pode ver) e o filtro é na hora, sem esperar a rede a cada
 * letra. Continua sendo um campo livre: fornecedor novo é só digitar. Funciona em formulário carregado depois.
 * Teclado: ↑/↓ andam, Enter escolhe, Esc fecha.
 */
(function () {
    'use strict';
    if (window.FornecedorBusca) return;

    var CSS = '' +
        '.fb-lista{box-sizing:border-box;position:fixed;z-index:9999;max-height:17rem;overflow-y:auto;background:#fff;border:1px solid #E5E7EB;' +
        'border-radius:.6rem;box-shadow:0 12px 28px -8px rgba(16,24,40,.25);padding:.25rem;font-size:.85rem;color:#111827}' +
        '.fb-item{display:block;width:100%;text-align:left;padding:.45rem .6rem;border-radius:.45rem;cursor:pointer;line-height:1.3}' +
        '.fb-item b{display:block;font-weight:600;overflow-wrap:anywhere}' +
        '.fb-item small{color:#6B7280;font-size:.75rem;font-variant-numeric:tabular-nums}' +
        '.fb-item.fb-ativo{background:#ECFDF5;color:#047857}' +
        '.fb-item mark{background:#FEF3C7;color:inherit;border-radius:2px;padding:0}' +
        '.fb-titulo,.fb-vazio{padding:.35rem .6rem;color:#6B7280;font-size:.72rem}' +
        'html.dark .fb-lista{background:var(--tema-superficie,#1b2130);border-color:var(--tema-borda,#313a4f);color:var(--tema-texto,#e7eaf0)}' +
        'html.dark .fb-item.fb-ativo{background:rgba(16,185,129,.18);color:#6EE7B7}' +
        'html.dark .fb-item small,html.dark .fb-titulo,html.dark .fb-vazio{color:#9CA3AF}' +
        'html.dark .fb-item mark{background:rgba(251,191,36,.3)}';

    var listas = {}, caixa = null, campo = null, itens = [], ativo = -1, MAXIMO = 30;

    function limpo(s) { return String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
    function digitos(s) { return String(s || '').replace(/\D/g, ''); }
    function esc(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
        });
    }
    function realcar(texto, termos) {
        var base = limpo(texto), marcas = [];
        if (base.length !== texto.length) return esc(texto);
        termos.forEach(function (x) {
            for (var i = base.indexOf(x); x && i !== -1; i = base.indexOf(x, i + x.length)) {
                for (var k = i; k < i + x.length; k++) marcas[k] = true;
            }
        });
        var out = '', dentro = false;
        for (var j = 0; j < texto.length; j++) {
            if (marcas[j] && !dentro) { out += '<mark>'; dentro = true; }
            if (!marcas[j] && dentro) { out += '</mark>'; dentro = false; }
            out += esc(texto[j]);
        }
        return out + (dentro ? '</mark>' : '');
    }

    function buscar(url) {
        if (!listas[url]) {
            listas[url] = fetch(url, {headers: {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}, credentials: 'same-origin'})
                .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
                .then(function (d) { return d.fornecedores || []; })
                .catch(function () { delete listas[url]; return []; });   // sem a lista, o campo segue livre
        }
        return listas[url];
    }

    function doc(c) { var f = c.form; return f ? f.querySelector('[name="' + c.dataset.fornecedorDoc + '"]') : null; }

    function montar() {
        if (caixa) return;
        var st = document.createElement('style'); st.textContent = CSS; document.head.appendChild(st);
        caixa = document.createElement('div');
        caixa.className = 'fb-lista'; caixa.id = 'fbLista'; caixa.hidden = true;
        caixa.setAttribute('role', 'listbox'); caixa.setAttribute('aria-label', 'Fornecedores já lançados');
        document.body.appendChild(caixa);
        // mousedown: escolhe antes de o campo perder o foco.
        caixa.addEventListener('mousedown', function (e) {
            e.preventDefault();
            var b = e.target.closest('[data-i]');
            if (b) escolher(itens[+b.dataset.i]);
        });
    }

    function posicionar() {
        var r = campo.getBoundingClientRect(), abaixo = window.innerHeight - r.bottom, acima = r.top;
        caixa.style.left = r.left + 'px';
        caixa.style.width = Math.max(r.width, 240) + 'px';
        if (abaixo < 200 && acima > abaixo) {
            caixa.style.top = ''; caixa.style.bottom = (window.innerHeight - r.top + 4) + 'px';
            caixa.style.maxHeight = Math.min(272, acima - 12) + 'px';
        } else {
            caixa.style.bottom = ''; caixa.style.top = (r.bottom + 4) + 'px';
            caixa.style.maxHeight = Math.min(272, abaixo - 12) + 'px';
        }
    }

    function fechar() {
        if (!caixa) return;
        caixa.hidden = true; ativo = -1;
        if (campo) { campo.setAttribute('aria-expanded', 'false'); campo.removeAttribute('aria-activedescendant'); }
    }

    function marcar() {
        caixa.querySelectorAll('[data-i]').forEach(function (el, i) {
            el.classList.toggle('fb-ativo', i === ativo);
            el.setAttribute('aria-selected', i === ativo ? 'true' : 'false');
            if (i === ativo) { el.scrollIntoView({block: 'nearest'}); campo.setAttribute('aria-activedescendant', el.id); }
        });
    }

    function mostrar(c) {
        buscar(c.dataset.fornecedorBusca).then(function (todos) {
            if (c !== campo || document.activeElement !== c) return;
            var termos = limpo(c.value).split(/\s+/).filter(Boolean);
            var achados = todos.filter(function (f) {
                var nome = limpo(f.nome);
                return termos.every(function (x) {
                    var d = /[a-z]/.test(x) ? '' : digitos(x);
                    return nome.indexOf(x) !== -1 || (d && f.documento.indexOf(d) !== -1);
                });
            });
            var unico = achados.length === 1 && limpo(achados[0].nome) === limpo(c.value).trim();
            var campoDoc = doc(c);
            if (!achados.length || (unico && campoDoc && digitos(campoDoc.value) === achados[0].documento)) { fechar(); return; }
            itens = achados.slice(0, MAXIMO); ativo = -1;
            caixa.innerHTML = '<div class="fb-titulo">' + (termos.length ? 'Já lançados' : 'Mais usados') + '</div>' +
                itens.map(function (f, i) {
                    return '<div class="fb-item" role="option" id="fbItem' + i + '" data-i="' + i + '"><b>' + realcar(f.nome, termos) + '</b><small>' +
                        (f.documento_formatado ? esc(f.documento_formatado) : 'sem CNPJ lançado') + ' · ' + f.vezes + (f.vezes === 1 ? ' lançamento' : ' lançamentos') + '</small></div>';
                }).join('') +
                (achados.length > MAXIMO ? '<div class="fb-vazio">Mais ' + (achados.length - MAXIMO) + '. Continue digitando para afinar.</div>' : '');
            caixa.hidden = false; posicionar(); caixa.scrollTop = 0;
            c.setAttribute('aria-expanded', 'true');
        });
    }

    function avisar(el) {
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
    }

    function escolher(f) {
        if (!f || !campo) return;
        var c = campo, d = doc(c);
        c.dataset.fbPronto = '1';            // o input abaixo é nosso: não reabre a lista
        c.value = f.nome; avisar(c);
        if (d) {
            // Sem CNPJ lançado: não apaga o que a pessoa digitou, só o que veio de outra escolha.
            if (f.documento) { d.value = f.documento_formatado; d.dataset.fbPreenchido = '1'; avisar(d); }
            else if (d.dataset.fbPreenchido) { d.value = ''; avisar(d); }
        }
        delete c.dataset.fbPronto;
        fechar();
    }

    document.addEventListener('focusin', function (e) {
        var c = e.target;
        if (!c.matches || !c.matches('[data-fornecedor-busca]')) return;
        montar(); campo = c;
        c.setAttribute('autocomplete', 'off'); c.setAttribute('role', 'combobox');
        c.setAttribute('aria-autocomplete', 'list'); c.setAttribute('aria-controls', 'fbLista'); c.setAttribute('aria-expanded', 'false');
        mostrar(c);
    });
    document.addEventListener('focusout', function (e) { if (e.target === campo) { fechar(); } });
    document.addEventListener('input', function (e) {
        var c = e.target;
        if (c.dataset && c.dataset.fbPreenchido && e.isTrusted) delete c.dataset.fbPreenchido;   // a pessoa mexeu no CNPJ: é dela
        if (c === campo && !c.dataset.fbPronto) mostrar(c);
    });
    document.addEventListener('keydown', function (e) {
        if (e.target !== campo || !caixa) return;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            if (caixa.hidden) { mostrar(campo); return; }
            ativo = e.key === 'ArrowDown' ? Math.min(ativo + 1, itens.length - 1) : Math.max(ativo - 1, 0);
            marcar();
        } else if (e.key === 'Enter' && !caixa.hidden && ativo >= 0) {
            e.preventDefault(); escolher(itens[ativo]);
        } else if (e.key === 'Escape' && !caixa.hidden) {
            e.preventDefault(); e.stopPropagation(); fechar();
        }
    }, true);
    window.addEventListener('resize', fechar);
    document.addEventListener('scroll', function (e) { if (caixa && !caixa.hidden && !caixa.contains(e.target)) posicionar(); }, true);

    window.FornecedorBusca = {fechar: fechar};
})();
