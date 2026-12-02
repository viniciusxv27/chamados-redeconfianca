/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
    /* Aba "Acessos" da janela de Suporte: pede chamado de acesso direto para o Acess (/acess/solicitar/). */
    (function () {
        var URL_SOLICITAR = '/acess/solicitar/', carregado = false;
        function el(id) { return document.getElementById(id); }
        function csrf() { var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/); return m ? decodeURIComponent(m[1]) : ''; }
        function aviso(texto, ok) {
            var a = el('accessReqAviso'); if (!a) return;
            a.textContent = texto; a.classList.remove('hidden', 'bg-red-50', 'text-red-700', 'bg-emerald-50', 'text-emerald-800');
            a.classList.add(ok ? 'bg-emerald-50' : 'bg-red-50', ok ? 'text-emerald-800' : 'text-red-700');
        }
        function minhas(lista) {
            var ul = el('accessReqMinhas'); ul.replaceChildren();
            if (!lista.length) { var v = document.createElement('li'); v.className = 'text-gray-400'; v.textContent = 'Nenhum pedido ainda.'; ul.appendChild(v); return; }
            lista.forEach(function (s) {
                var li = document.createElement('li'); li.className = 'border border-gray-100 rounded-md px-2 py-1';
                li.textContent = s.numero + ' · ' + s.motivo + ' · ' + s.status_rotulo + (s.chamado ? ' (chamado #' + s.chamado + ')' : '') + ' — ' + s.quando;
                if (s.resposta) { var r = document.createElement('span'); r.className = 'block text-gray-500'; r.textContent = 'Resposta: ' + s.resposta; li.appendChild(r); }
                ul.appendChild(li);
            });
        }
        window.carregarPedidoAcesso = function (forcar) {
            if (carregado && !forcar) return;
            fetch(URL_SOLICITAR, {credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
                carregado = true;
                var sel = el('accessReqMotivo'), atual = sel.value;
                sel.replaceChildren();
                d.motivos.forEach(function (m) { var o = document.createElement('option'); o.value = m.valor; o.textContent = m.rotulo; sel.appendChild(o); });
                if (atual) sel.value = atual;
                var box = el('accessReqSistemas');
                if (!box.children.length) d.sistemas.forEach(function (s) {
                    var l = document.createElement('label'); l.className = 'flex items-center gap-1';
                    var c = document.createElement('input'); c.type = 'checkbox'; c.value = s; c.className = 'accent-blue-600';
                    l.appendChild(c); l.appendChild(document.createTextNode(s)); box.appendChild(l);
                });
                if (!el('accessReqContato').value) el('accessReqContato').value = d.contato || '';
                el('accessReqFicha').textContent = d.ficha ? ('Sua ficha no Acess: ' + d.ficha.nome + (d.ficha.login ? ' · login ' + d.ficha.login : '') + (d.ficha.loja ? ' · ' + d.ficha.loja : ''))
                                                           : 'Sem ficha no Acess: o time de Acessos confere o seu cadastro.';
                minhas(d.minhas || []);
            }).catch(function () { aviso('Não foi possível carregar agora. Tente de novo.', false); });
        };
        document.addEventListener('DOMContentLoaded', function () {
            var aba = el('accessReqTab'), form = el('accessReqForm');
            if (!aba || !form) return;
            aba.addEventListener('click', function () { window.switchTab('acessos'); });
            form.addEventListener('submit', function (e) {
                e.preventDefault();
                var b = el('accessReqEnviar'); b.disabled = true;
                var sistemas = Array.prototype.map.call(el('accessReqSistemas').querySelectorAll('input:checked'), function (c) { return c.value; });
                fetch(URL_SOLICITAR, {method: 'POST', credentials: 'same-origin',
                    headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf()},
                    body: JSON.stringify({motivo: el('accessReqMotivo').value, sistemas: sistemas,
                                          descricao: el('accessReqDescricao').value, contato: el('accessReqContato').value})})
                    .then(function (r) { return r.json(); })
                    .then(function (j) {
                        if (!j.ok) { aviso(j.erro || 'Não foi possível enviar.', false); return; }
                        aviso(j.msg, true); el('accessReqDescricao').value = '';
                        el('accessReqSistemas').querySelectorAll('input:checked').forEach(function (c) { c.checked = false; });
                        window.carregarPedidoAcesso(true);
                    })
                    .catch(function () { aviso('Sem conexão: o pedido não foi enviado.', false); })
                    .then(function () { b.disabled = false; });
            });
        });
    })();
    
