/* Lista com busca: <select data-busca> vira um campo em que se digita e as opções aparecem filtradas.
 *
 * Pedido (03/12/2026): "coloca pra eu poder digitar nesse campo de Plano de Contas, pra eu nao ter que
 * ficar procurando e só digitar e ja aparecer". O <select> original continua no formulário (escondido),
 * então o envio, o `required` e quem escuta `change` seguem funcionando. Selects que chegam depois
 * (modais carregados por fetch) são ligados sozinhos.
 *
 * Teclado: ↑/↓ andam, Enter escolhe, Esc desiste. Vários termos casam em qualquer ordem e sem acento
 * ("agua 3.04" acha "3.04.07 Água").
 */
(function () {
    'use strict';
    if (window.SelectBusca) return;

    var CSS = '' +
        '.sb-caixa{position:relative}' +
        '.sb-caixa>select{position:absolute!important;opacity:0!important;pointer-events:none!important;width:1px!important;height:1px!important;left:0;bottom:0}' +
        '.sb-campo{padding-right:2rem!important;text-overflow:ellipsis}' +
        '.sb-seta{position:absolute;right:.7rem;top:50%;transform:translateY(-50%);font-size:.7rem;color:#9CA3AF;pointer-events:none}' +
        '.sb-lista{box-sizing:border-box;position:fixed;z-index:9999;max-height:16rem;overflow-y:auto;background:#fff;border:1px solid #E5E7EB;border-radius:.6rem;' +
        'box-shadow:0 12px 28px -8px rgba(16,24,40,.25);padding:.25rem;font-size:.85rem;color:#111827}' +
        '.sb-item{padding:.4rem .6rem;border-radius:.45rem;cursor:pointer;line-height:1.25}' +
        '.sb-item.sb-ativo{background:#ECFDF5;color:#047857}' +
        '.sb-item.sb-escolhido{font-weight:600}' +
        '.sb-item mark{background:#FEF3C7;color:inherit;border-radius:2px;padding:0}' +
        '.sb-vazio{padding:.5rem .6rem;color:#6B7280;font-size:.8rem}' +
        'html.dark .sb-lista{background:var(--tema-superficie,#1b2130);border-color:var(--tema-borda,#313a4f);color:var(--tema-texto,#e7eaf0)}' +
        'html.dark .sb-item.sb-ativo{background:rgba(16,185,129,.18);color:#6EE7B7}' +
        'html.dark .sb-item mark{background:rgba(251,191,36,.3)}';

    function semAcento(s) {
        return String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
    }

    function esc(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
        });
    }

    // Marca os termos no texto (comparando sem acento, mas mostrando o texto original).
    function realcar(texto, termos) {
        if (!termos.length) return esc(texto);
        var base = semAcento(texto), marcas = new Array(texto.length);
        termos.forEach(function (t) {
            var i = base.indexOf(t);
            while (i !== -1 && t) {
                for (var k = i; k < i + t.length; k++) marcas[k] = true;
                i = base.indexOf(t, i + t.length);
            }
        });
        var out = '', aberto = false;
        for (var j = 0; j < texto.length; j++) {
            if (marcas[j] && !aberto) { out += '<mark>'; aberto = true; }
            if (!marcas[j] && aberto) { out += '</mark>'; aberto = false; }
            out += esc(texto[j]);
        }
        return out + (aberto ? '</mark>' : '');
    }

    var cssPosto = false;
    function porCss() {
        if (cssPosto) return;
        cssPosto = true;
        var st = document.createElement('style');
        st.textContent = CSS;
        document.head.appendChild(st);
    }

    function ligar(sel) {
        if (sel.dataset.sbLigado || sel.multiple) return;
        sel.dataset.sbLigado = '1';
        porCss();

        var caixa = document.createElement('div');
        caixa.className = 'sb-caixa';
        sel.parentNode.insertBefore(caixa, sel);
        caixa.appendChild(sel);

        var campo = document.createElement('input');
        campo.type = 'text';
        campo.className = (sel.className || '') + ' sb-campo';
        campo.setAttribute('autocomplete', 'off');
        campo.setAttribute('role', 'combobox');
        campo.setAttribute('aria-autocomplete', 'list');
        campo.setAttribute('aria-expanded', 'false');
        campo.placeholder = sel.dataset.buscaPlaceholder || 'Digite para buscar…';
        if (sel.id) {  // o <label for> passa a apontar para o campo digitável
            campo.id = sel.id;
            sel.id = sel.id + '__select';
        }
        if (sel.getAttribute('aria-label')) campo.setAttribute('aria-label', sel.getAttribute('aria-label'));
        caixa.insertBefore(campo, sel);
        sel.tabIndex = -1;
        sel.setAttribute('aria-hidden', 'true');

        var seta = document.createElement('i');
        seta.className = 'fas fa-chevron-down sb-seta';
        seta.setAttribute('aria-hidden', 'true');
        caixa.appendChild(seta);

        var lista = document.createElement('div');
        lista.className = 'sb-lista';
        lista.setAttribute('role', 'listbox');
        lista.hidden = true;
        document.body.appendChild(lista);

        var visiveis = [], ativo = -1, aberto = false;

        function rotulo(op) { return op ? op.textContent.replace(/\s+/g, ' ').trim() : ''; }
        function escolhida() { return sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null; }
        function mostrarEscolhida() {
            var op = escolhida();
            campo.value = op && op.value !== '' ? rotulo(op) : '';
            if (op && op.value === '' && rotulo(op) && rotulo(op) !== '—') campo.placeholder = rotulo(op);
            campo.disabled = sel.disabled;
        }

        function posicionar() {
            var r = campo.getBoundingClientRect();
            var abaixo = window.innerHeight - r.bottom, acima = r.top;
            lista.style.left = r.left + 'px';
            lista.style.width = Math.max(r.width, 220) + 'px';
            if (abaixo < 200 && acima > abaixo) {
                lista.style.top = '';
                lista.style.bottom = (window.innerHeight - r.top + 4) + 'px';
                lista.style.maxHeight = Math.min(256, acima - 12) + 'px';
            } else {
                lista.style.bottom = '';
                lista.style.top = (r.bottom + 4) + 'px';
                lista.style.maxHeight = Math.min(256, abaixo - 12) + 'px';
            }
        }

        function desenhar(filtro) {
            var termos = semAcento(filtro).split(/\s+/).filter(Boolean);
            var atual = sel.value;
            visiveis = Array.prototype.filter.call(sel.options, function (op) {
                if (op.disabled && op.value !== '') return false;
                if (!termos.length) return true;
                if (op.value === '') return false;
                var t = semAcento(rotulo(op));
                return termos.every(function (x) { return t.indexOf(x) !== -1; });
            });
            if (!visiveis.length) {
                lista.innerHTML = '<div class="sb-vazio">Nada encontrado para “' + esc(filtro) + '”.</div>';
                ativo = -1;
                return;
            }
            lista.innerHTML = visiveis.map(function (op, i) {
                var txt = rotulo(op) || '—';
                return '<div class="sb-item' + (op.value === atual && op.value !== '' ? ' sb-escolhido' : '') +
                    '" role="option" data-i="' + i + '">' + realcar(txt, termos) + '</div>';
            }).join('');
            ativo = termos.length ? 0 : Math.max(0, visiveis.findIndex(function (op) { return op.value === atual; }));
            marcar();
        }

        function marcar() {
            Array.prototype.forEach.call(lista.children, function (el, i) {
                el.classList.toggle('sb-ativo', i === ativo);
                if (i === ativo) el.scrollIntoView({block: 'nearest'});
            });
        }

        function abrir(filtro) {
            if (sel.disabled) return;
            desenhar(filtro || '');
            posicionar();
            lista.hidden = false;
            aberto = true;
            if (ativo >= 0) marcar();  // agora visível: rola até a conta escolhida
            campo.setAttribute('aria-expanded', 'true');
        }

        function fechar() {
            lista.hidden = true;
            aberto = false;
            campo.setAttribute('aria-expanded', 'false');
        }

        function escolher(op) {
            var mudou = sel.value !== op.value;
            sel.value = op.value;
            mostrarEscolhida();
            fechar();
            if (mudou) {
                sel.dispatchEvent(new Event('input', {bubbles: true}));
                sel.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }

        campo.addEventListener('focus', function () { campo.select(); abrir(''); });
        campo.addEventListener('click', function () { if (!aberto) abrir(''); });
        campo.addEventListener('input', function () { abrir(campo.value); });
        campo.addEventListener('keydown', function (e) {
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault();
                if (!aberto) { abrir(''); return; }
                if (!visiveis.length) return;
                ativo = (ativo + (e.key === 'ArrowDown' ? 1 : -1) + visiveis.length) % visiveis.length;
                marcar();
            } else if (e.key === 'Enter') {
                if (aberto) {
                    e.preventDefault();  // Enter escolhe, não envia o formulário
                    if (visiveis[ativo]) escolher(visiveis[ativo]);
                }
            } else if (e.key === 'Escape') {
                if (aberto) { e.preventDefault(); e.stopPropagation(); mostrarEscolhida(); fechar(); }
            } else if (e.key === 'Tab') {
                if (aberto && campo.value && visiveis[ativo] && campo.value !== rotulo(escolhida())) escolher(visiveis[ativo]);
                else { mostrarEscolhida(); fechar(); }
            }
        });
        campo.addEventListener('blur', function () {
            setTimeout(function () {
                if (document.activeElement === campo) return;
                if (campo.value.trim() === '' && sel.value !== '' && sel.querySelector('option[value=""]')) {
                    escolher(sel.querySelector('option[value=""]'));  // apagou o texto: fica sem conta
                    return;
                }
                mostrarEscolhida();
                fechar();
            }, 150);
        });
        lista.addEventListener('mousedown', function (e) { e.preventDefault(); });  // não tira o foco do campo
        lista.addEventListener('click', function (e) {
            var it = e.target.closest('.sb-item');
            if (it) escolher(visiveis[+it.dataset.i]);
        });
        window.addEventListener('scroll', function () { if (aberto) posicionar(); }, true);
        window.addEventListener('resize', function () { if (aberto) posicionar(); });

        // Quem mexe no <select> por código (preencher modal, limpar filtro, reset do form) aparece no campo.
        sel.addEventListener('change', mostrarEscolhida);
        if (sel.form) sel.form.addEventListener('reset', function () { setTimeout(mostrarEscolhida, 0); });
        sel.addEventListener('invalid', function () { campo.focus(); });
        new MutationObserver(mostrarEscolhida).observe(sel, {attributes: true, attributeFilter: ['disabled'], childList: true});
        mostrarEscolhida();

        // Se o select sair da página (modal recarregado), a lista solta no <body> vai junto.
        new MutationObserver(function (_m, obs) {
            if (!document.body.contains(caixa)) { lista.remove(); obs.disconnect(); }
        }).observe(document.body, {childList: true, subtree: true});
    }

    function aplicar(raiz) {
        (raiz || document).querySelectorAll('select[data-busca]').forEach(ligar);
    }

    window.SelectBusca = {aplicar: aplicar, ligar: ligar};

    function iniciar() {
        aplicar(document);
        new MutationObserver(function (muds) {
            muds.forEach(function (m) {
                m.addedNodes.forEach(function (n) {
                    if (n.nodeType !== 1) return;
                    if (n.matches && n.matches('select[data-busca]')) ligar(n);
                    else if (n.querySelectorAll) aplicar(n);
                });
            });
        }).observe(document.body, {childList: true, subtree: true});
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
    else iniciar();
})();
