/* Gerenciamento de metas: abas de pilar, recálculo ao digitar e salvamento automático. */
(function () {
  'use strict';
  var tela = document.getElementById('gmTela');
  if (!tela) return;
  var urlSalvar = tela.dataset.urlSalvar;
  var editavel = tela.dataset.editavel === '1';
  var csrf = (tela.querySelector('input[name=csrfmiddlewaretoken]') || {}).value || '';

  // ---------- Abas ----------
  var botoes = tela.querySelectorAll('.gm-pilares button');
  function mostrar(pilar) {
    var achou = false;
    tela.querySelectorAll('.gm-painel').forEach(function (p) {
      var sim = p.dataset.pilar === pilar;
      p.hidden = !sim;
      achou = achou || sim;
    });
    if (!achou) return false;
    botoes.forEach(function (b) { b.classList.toggle('ativo', b.dataset.pilar === pilar); });
    try { history.replaceState(null, '', '#' + pilar); } catch (e) { /* sem histórico */ }
    return true;
  }
  botoes.forEach(function (b) { b.addEventListener('click', function () { mostrar(b.dataset.pilar); }); });
  if (location.hash) mostrar(location.hash.slice(1));

  // ---------- Números ----------
  function lerNumero(texto) {
    texto = String(texto == null ? '' : texto).replace(/R\$|\s| /g, '');
    if (!texto) return null;
    if (texto.indexOf(',') >= 0 && texto.indexOf('.') >= 0) {
      if (texto.lastIndexOf(',') > texto.lastIndexOf('.')) texto = texto.replace(/\./g, '').replace(',', '.');
      else texto = texto.replace(/,/g, '');
    } else if (texto.indexOf(',') >= 0) {
      texto = texto.replace(/\./g, '').replace(',', '.');
    } else if (/^-?[1-9]\d{0,2}(\.\d{3})+$/.test(texto)) {
      texto = texto.replace(/\./g, '');  // "17.000" = dezessete mil
    }
    var n = Number(texto);
    return isFinite(n) ? n : NaN;
  }
  function dado(el, nome) {
    var v = el.dataset[nome];
    return v === undefined || v === '' ? null : Number(v);
  }
  function br(n, casas) {
    if (n == null || isNaN(n)) return '—';
    return n.toLocaleString('pt-BR', { minimumFractionDigits: casas || 0, maximumFractionDigits: casas || 0 });
  }
  // Receita sempre em R$ (01/12/2026).
  function moeda(n, casas) {
    if (n == null || isNaN(n)) return '—';
    return 'R$ ' + br(n, casas);
  }
  // Meta por consultor: a meta ÷ HC do Quadro de HC, todos como 100% (só referência).
  function porConsultor(cel, alvo, valorFixa, fixa) {
    if (!cel) return;
    var hc = Number(cel.dataset.hc || 0);
    if (!hc) { cel.innerHTML = '<span class="gm-agora-vazio" title="Sem consultor no Quadro de HC">sem HC</span>'; return; }
    if (alvo == null || isNaN(alvo)) { cel.innerHTML = '<span class="gm-agora-vazio">—</span>'; return; }
    var principal = fixa ? br(alvo / hc, 1) : moeda(alvo / hc);
    var extra = fixa && valorFixa != null && !isNaN(valorFixa) ? moeda(valorFixa / hc) + ' · ' : '';
    cel.innerHTML = '<strong>' + principal + '</strong><small>' + extra + '÷ ' + hc + ' CN' + (hc === 1 ? '' : 's') + '</small>';
  }
  function variacao(meta, base) {
    if (meta == null) return null;
    if (!base) return 0;
    return meta / base - 1;
  }
  function pintar(chip, v) {
    if (!chip) return;
    chip.classList.remove('sobe', 'desce', 'neutro', 'vazio');
    if (v == null) { chip.textContent = '—'; chip.classList.add('vazio'); return; }
    chip.textContent = (v > 0 ? '+' : '') + br(v * 100, 1) + '%';
    chip.classList.add(v > 0.0005 ? 'sobe' : (v < -0.0005 ? 'desce' : 'neutro'));
  }
  function comparar(tr, alvo) {
    pintar(tr.querySelector('[data-c=mxm]'), variacao(alvo, dado(tr, 'ultimo')));
    pintar(tr.querySelector('[data-c=yxy]'), variacao(alvo, dado(tr, 'ano')));
    pintar(tr.querySelector('[data-c=mxquad]'), variacao(alvo, dado(tr, 'quad')));
    pintar(tr.querySelector('[data-c=mxmeta]'), variacao(alvo, dado(tr, 'ant')));
  }
  function cima(x) { return Math.ceil(x - 1e-9); }
  function baixo(x) { return Math.floor(x + 1e-9); }

  // A linha como está na tela: meta e, na Fixa, a conta da quantidade (mesma regra do servidor).
  function recalcularLinha(tr) {
    var entrada = tr.querySelector('[data-campo=meta]');
    var meta = entrada ? lerNumero(entrada.value) : null;
    if (meta !== null && isNaN(meta)) meta = null;
    tr._meta = meta;
    var painel = tr.closest('.gm-painel');
    if (painel.dataset.pilar !== 'fixa') {
      comparar(tr, meta);
      porConsultor(tr.querySelector('[data-c=por_cn]'), meta, null, false);
      return;
    }
    // Fixa é quantidade (01/12/2026): a meta já é a QTD (para cima), sem ticket nem R$.
    var cnsEl = tr.querySelector('[data-campo=qtd_cns]');
    var cns = cnsEl ? lerNumero(cnsEl.value) : null;
    var dec = tr.querySelector('[data-campo=decisao]');
    var r = { qtd: null, cima: null, baixo: null, nova: null };
    if (meta != null) {
      r.qtd = cima(meta);
      if (cns) {
        r.cima = cima(r.qtd / cns);
        r.baixo = baixo(r.qtd / cns);
        r.nova = (dec && dec.value === 'BAIXO' ? r.baixo : r.cima) * cns;
      } else {
        r.nova = r.qtd;
      }
    }
    tr._fixa = { meta: meta, qtd_cns: cns, qtd: r.qtd, cima: r.cima, baixo: r.baixo, nova_meta: r.nova };
    tr.querySelector('[data-c=qtd]').textContent = br(r.qtd);
    tr.querySelector('[data-c=cima]').textContent = br(r.cima);
    tr.querySelector('[data-c=baixo]').textContent = br(r.baixo);
    tr.querySelector('[data-c=nova_meta]').textContent = br(r.nova);
    comparar(tr, r.nova);
    porConsultor(tr.querySelector('[data-c=por_cn]'), r.nova, null, true);
  }

  // Subtotais RJ / ES / SP e REDE: somam as linhas das lojas.
  function recalcularTotais(painel) {
    var fixa = painel.dataset.pilar === 'fixa';
    var linhas = painel.querySelectorAll('tbody tr[data-loja]');
    painel.querySelectorAll('tfoot tr[data-grupo]').forEach(function (tf) {
      var grupo = tf.dataset.grupo;
      var somas = {};
      var campos = fixa ? ['meta', 'qtd_cns', 'qtd', 'cima', 'baixo', 'nova_meta'] : ['meta'];
      linhas.forEach(function (tr) {
        if (grupo !== 'REDE' && tr.dataset.regiao !== grupo) return;
        campos.forEach(function (c) {
          var v = fixa ? (tr._fixa || {})[c] : tr._meta;
          if (v != null && !isNaN(v)) somas[c] = (somas[c] || 0) + v;
        });
      });
      campos.forEach(function (c) {
        var cel = tf.querySelector('[data-s=' + c + ']');
        if (cel) cel.textContent = (c === 'meta' && !fixa ? moeda : br)(somas[c] == null ? null : somas[c]);
      });
      var alvo = fixa ? (somas.nova_meta == null ? null : somas.nova_meta) : (somas.meta == null ? null : somas.meta);
      comparar(tf, alvo);
      porConsultor(tf.querySelector('[data-s=por_cn]'), alvo, null, fixa);
    });
  }

  // Só leitura: o que o servidor mostrou fica como está.
  if (!editavel) return;
  tela.querySelectorAll('.gm-painel').forEach(function (painel) {
    painel.querySelectorAll('tbody tr[data-loja]').forEach(recalcularLinha);
  });

  // ---------- Salvamento automático ----------
  var pendentes = 0;
  function aviso(painel, texto, classe) {
    var el = painel.querySelector('[data-salvo]');
    if (!el) return;
    el.textContent = texto;
    el.className = 'gm-salvo' + (classe ? ' ' + classe : '');
  }
  function salvar(entrada) {
    var tr = entrada.closest('tr');
    var painel = entrada.closest('.gm-painel');
    var valor = entrada.value;
    if (entrada.dataset.campo !== 'decisao') {
      var n = lerNumero(valor);
      if (n !== null && (isNaN(n) || n < 0)) {
        entrada.classList.add('erro');
        aviso(painel, 'Número inválido em ' + tr.querySelector('.loja strong').textContent + '.', 'erro');
        return;
      }
    }
    entrada.classList.remove('erro', 'salvo');
    entrada.classList.add('salvando');
    pendentes += 1;
    aviso(painel, 'Salvando…', 'salvando');
    fetch(urlSalvar, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf, 'Accept': 'application/json' },
      body: JSON.stringify({ loja: tr.dataset.loja, pilar: painel.dataset.pilar, campo: entrada.dataset.campo, valor: valor })
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, erro: 'Resposta inválida (' + r.status + ').' }; });
    }).then(function (resp) {
      pendentes -= 1;
      entrada.classList.remove('salvando');
      if (!resp.ok) {
        entrada.classList.add('erro');
        aviso(painel, resp.erro || 'Não salvou.', 'erro');
        return;
      }
      entrada.classList.add('salvo');
      setTimeout(function () { entrada.classList.remove('salvo'); }, 1200);
      var l = resp.linha || {};
      if (painel.dataset.pilar === 'fixa' && tr._fixa) {
        // O servidor manda: se a conta dele divergir, fica a dele.
        tr.querySelector('[data-c=nova_meta]').textContent = br(l.nova_meta);
        tr._fixa.nova_meta = l.nova_meta;
        comparar(tr, l.nova_meta);
        porConsultor(tr.querySelector('[data-c=por_cn]'), l.nova_meta, null, true);
        recalcularTotais(painel);
      }
      if (!pendentes) aviso(painel, 'Tudo salvo às ' + resp.salvo_em + '.', '');
    }).catch(function () {
      pendentes -= 1;
      entrada.classList.remove('salvando');
      entrada.classList.add('erro');
      aviso(painel, 'Sem conexão: a última alteração não foi salva. Digite de novo.', 'erro');
    });
  }

  tela.querySelectorAll('.gm-entrada').forEach(function (entrada) {
    var tr = entrada.closest('tr');
    var painel = entrada.closest('.gm-painel');
    var relogio = null;
    var ultimo = entrada.value;
    function agendar(ms) {
      clearTimeout(relogio);
      relogio = setTimeout(function () {
        if (entrada.value === ultimo) return;
        ultimo = entrada.value;
        salvar(entrada);
      }, ms);
    }
    entrada.addEventListener('input', function () {
      recalcularLinha(tr);
      recalcularTotais(painel);
      agendar(900);
    });
    entrada.addEventListener('change', function () { recalcularLinha(tr); recalcularTotais(painel); agendar(0); });
    entrada.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Enter') return;
      ev.preventDefault();
      var todas = Array.prototype.slice.call(painel.querySelectorAll('.gm-entrada[data-campo=' + entrada.dataset.campo + ']'));
      var prox = todas[todas.indexOf(entrada) + (ev.shiftKey ? -1 : 1)];
      if (prox) { prox.focus(); if (prox.select) prox.select(); }
    });
  });
  // ---------- Botão Salvar da linha: grava a meta e divide entre os consultores do Quadro de HC ----------
  var urlDividir = tela.dataset.urlDividir;
  function escapar(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function retorno(painel, html, classe) {
    var box = painel.querySelector('[data-divisao-retorno]');
    if (!box) return;
    box.className = 'gm-aviso ' + (classe || 'ok');
    box.innerHTML = html;
    box.hidden = false;
  }
  // Grava a meta da linha e divide (a mesma chamada do botão Salvar). Devolve uma Promise com {ok, erro}.
  // "lote" = vem do Salvar todas: não mostra a divisão de cada loja, só o resumo no fim.
  function salvarLinha(tr, painel, lote) {
    var botao = tr.querySelector('[data-dividir]');
    var nomeLoja = tr.querySelector('.loja strong').textContent;
    var campos = {};
    tr.querySelectorAll('.gm-entrada').forEach(function (e) { campos[e.dataset.campo] = e.value; });
    if (botao) botao.disabled = true;
    pendentes += 1;
    if (!lote) aviso(painel, 'Salvando e dividindo a meta da ' + nomeLoja + '…', 'salvando');
    return fetch(urlDividir, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf, 'Accept': 'application/json' },
      body: JSON.stringify({ loja: tr.dataset.loja, pilar: painel.dataset.pilar, campos: campos })
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, erro: 'Resposta inválida (' + r.status + ').' }; });
    }).then(function (resp) {
      pendentes -= 1;
      if (botao) botao.disabled = false;
      var l = resp.linha || {};
      if (painel.dataset.pilar === 'fixa' && tr._fixa && resp.linha) {
        tr.querySelector('[data-c=nova_meta]').textContent = br(l.nova_meta);
        tr._fixa.nova_meta = l.nova_meta;
        comparar(tr, l.nova_meta);
        recalcularTotais(painel);
      }
      if (!resp.ok) {
        if (!lote) {
          aviso(painel, resp.erro || 'Não salvou.', 'erro');
          retorno(painel, '<i class="fas fa-triangle-exclamation" style="margin-top:2px"></i><span><strong>' +
            escapar(nomeLoja) + ':</strong> ' + escapar(resp.erro || 'Não salvou.') + '</span>', 'erro');
        }
        return { ok: false, loja: nomeLoja, erro: resp.erro || 'Não salvou.' };
      }
      var d = resp.divisao;
      var casas = d.casas;
      var resumo = tr.querySelector('[data-divisao-resumo]');
      if (resumo) {
        resumo.innerHTML = '<i class="fas fa-users"></i> ÷ ' + d.n + ' consultor' + (d.n === 1 ? '' : 'es');
        resumo.title = d.itens.map(function (it) { return it.nome + ' (' + it.percentual + '%): ' + br(it.meta, casas); }).join(' · ');
      }
      if (!lote) {
        var itens = d.itens.map(function (it) {
          return '<li>' + escapar(it.nome) + ' <small>(' + it.percentual + '%)</small>: <strong>' + br(it.meta, casas) + '</strong></li>';
        }).join('');
        var extra = '';
        if (d.qtd_cns != null && d.qtd_cns !== d.n) {
          extra = ' <em>Atenção: a linha diz ' + d.qtd_cns + ' CN' + (d.qtd_cns === 1 ? '' : 's') + ' e o Quadro de HC tem ' + d.n + '.</em>';
        }
        retorno(painel, '<i class="fas fa-users" style="margin-top:2px"></i><div><strong>' + escapar(resp.loja_nome) + ' · ' +
          escapar(resp.pilar_nome) + ':</strong> ' + br(d.total, casas) + ' dividido entre ' + d.n + ' consultor' +
          (d.n === 1 ? '' : 'es') + ' pelo % CN (soma dos pesos ' + br(d.soma_pesos, 2) + '; quem tem 100% fica com ' + br(d.base, casas) + ').' + extra + '<ul class="gm-divisao-lista">' + itens + '</ul></div>', 'ok');
        if (!pendentes) aviso(painel, 'Tudo salvo às ' + resp.salvo_em + '.', '');
      }
      return { ok: true, loja: nomeLoja, salvo_em: resp.salvo_em };
    }).catch(function () {
      pendentes -= 1;
      if (botao) botao.disabled = false;
      if (!lote) aviso(painel, 'Sem conexão: a meta não foi dividida. Tente de novo.', 'erro');
      return { ok: false, loja: nomeLoja, erro: 'Sem conexão.' };
    });
  }
  tela.querySelectorAll('[data-dividir]').forEach(function (botao) {
    botao.addEventListener('click', function () { salvarLinha(botao.closest('tr'), botao.closest('.gm-painel'), false); });
  });

  // ---------- Replicar Meta Mês Anterior (01/12/2026): copia a "Meta <mês anterior>" da linha para a meta do mês ----------
  // Vai pelo salvamento automático (como se tivesse digitado); o Salvar de cima continua dividindo entre os consultores.
  function paraCampo(n, fixa) {
    if (fixa || Math.round(n) === n) return String(Math.round(n));
    return n.toFixed(2).replace('.', ',');
  }
  tela.querySelectorAll('[data-replicar]').forEach(function (botao) {
    botao.addEventListener('click', function () {
      var tr = botao.closest('tr');
      var painel = botao.closest('.gm-painel');
      var nomeLoja = tr.querySelector('.loja strong').textContent;
      var mesAnt = botao.dataset.mesAnt || 'mês anterior';
      var anterior = dado(tr, 'ant');
      var entrada = tr.querySelector('.gm-entrada[data-campo=meta]');
      if (!entrada) return;
      if (anterior == null || isNaN(anterior)) { aviso(painel, nomeLoja + ': sem meta de ' + mesAnt + ' para replicar.', 'erro'); return; }
      var novo = paraCampo(anterior, painel.dataset.pilar === 'fixa');
      var atual = lerNumero(entrada.value);
      if (atual === anterior) { aviso(painel, nomeLoja + ': a meta já é a de ' + mesAnt + '.', ''); return; }
      if (atual != null && !isNaN(atual) && !confirm('Trocar a meta da ' + nomeLoja + ' (' + entrada.value + ') pela de ' + mesAnt + ' (' + novo + ')?')) return;
      entrada.value = novo;
      entrada.dispatchEvent(new Event('change', { bubbles: true }));
      entrada.classList.add('replicada');
      setTimeout(function () { entrada.classList.remove('replicada'); }, 1500);
      retorno(painel, '<i class="fas fa-clone" style="margin-top:2px"></i><span><strong>' + escapar(nomeLoja) + ':</strong> meta de ' +
        escapar(mesAnt) + ' replicada (' + escapar(novo) + '). Use <strong>Salvar</strong> na linha para dividir entre os consultores.</span>', 'ok');
    });
  });

  // ---------- Salvar todas: o mesmo Salvar de cada loja do pilar, uma por vez (01/12/2026) ----------
  tela.querySelectorAll('[data-salvar-todas]').forEach(function (botao) {
    botao.addEventListener('click', function () {
      var painel = botao.closest('.gm-painel');
      var nomePilar = (tela.querySelector('.gm-pilares button[data-pilar="' + painel.dataset.pilar + '"]') || {}).textContent || '';
      var linhas = Array.prototype.slice.call(painel.querySelectorAll('tbody tr[data-loja]'));
      var comMeta = linhas.filter(function (tr) {
        var m = tr.querySelector('.gm-entrada[data-campo=meta]');
        return m && String(m.value).trim() !== '';
      });
      var semMeta = linhas.length - comMeta.length;
      if (!comMeta.length) { aviso(painel, 'Nenhuma loja com meta preenchida em ' + nomePilar + '.', 'erro'); return; }
      if (!confirm('Salvar e dividir a meta das ' + comMeta.length + ' loja' + (comMeta.length === 1 ? '' : 's') + ' de ' + nomePilar +
        ' entre os consultores do Quadro de HC?' + (semMeta ? '\n\n' + semMeta + ' loja' + (semMeta === 1 ? '' : 's') + ' sem meta fica' + (semMeta === 1 ? '' : 'm') + ' de fora.' : ''))) return;
      var original = botao.innerHTML;
      botao.disabled = true;
      var feitos = [], i = 0;
      function proxima() {
        if (i >= comMeta.length) return Promise.resolve();
        var tr = comMeta[i++];
        botao.innerHTML = '<i class="fas fa-circle-notch fa-spin"></i>Salvando ' + i + ' de ' + comMeta.length + '…';
        aviso(painel, 'Salvando e dividindo ' + i + ' de ' + comMeta.length + ': ' + tr.querySelector('.loja strong').textContent + '…', 'salvando');
        return salvarLinha(tr, painel, true).then(function (r) { feitos.push(r); return proxima(); });
      }
      proxima().then(function () {
        botao.disabled = false;
        botao.innerHTML = original;
        var certos = feitos.filter(function (r) { return r.ok; });
        var erros = feitos.filter(function (r) { return !r.ok; });
        var hora = (certos[certos.length - 1] || {}).salvo_em;
        var html = '<i class="fas fa-' + (erros.length ? 'triangle-exclamation' : 'users') + '" style="margin-top:2px"></i><div><strong>' +
          escapar(nomePilar) + ':</strong> ' + certos.length + ' loja' + (certos.length === 1 ? '' : 's') + ' salva' + (certos.length === 1 ? '' : 's') +
          ' e dividida' + (certos.length === 1 ? '' : 's') + ' entre os consultores.' +
          (semMeta ? ' ' + semMeta + ' sem meta ficou' + (semMeta === 1 ? '' : 'ram') + ' de fora.' : '');
        if (erros.length) {
          html += ' <strong>' + erros.length + ' com problema:</strong><ul class="gm-divisao-lista">' + erros.map(function (r) {
            return '<li><strong>' + escapar(r.loja) + ':</strong> ' + escapar(r.erro) + '</li>';
          }).join('') + '</ul>';
        }
        retorno(painel, html + '</div>', erros.length ? 'erro' : 'ok');
        aviso(painel, erros.length ? erros.length + ' loja' + (erros.length === 1 ? '' : 's') + ' não dividida' + (erros.length === 1 ? '' : 's') + '.'
          : 'Tudo salvo' + (hora ? ' às ' + hora : '') + '.', erros.length ? 'erro' : '');
      });
    });
  });

  window.addEventListener('beforeunload', function (ev) {
    if (pendentes > 0) { ev.preventDefault(); ev.returnValue = ''; }
  });
})();
