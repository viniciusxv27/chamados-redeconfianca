"""Versão do comissionamento em "Somente Atingimentos" (01/12/2026).

Pedido: no card "Visões do Comissionamento" de /users/manage/system-config/, o
SUPERADMIN liga "Somente Atingimentos" numa versão (mês/ano + fase) e as visões
dela não mostram valor nenhum — só os atingimentos (%).

Como se esconde, num lugar só (o decorador ``mascarar`` nas rotas da comissão):

* HTML: todo "R$ 1.234,56" vira "—" já no servidor (não fica no código da
  página), os gráficos e listas que só existem para mostrar dinheiro não são
  desenhados (os templates olham ``request.rc_somente_atingimentos``) e os dados
  de gráfico em JSON ficam só com o de atingimento; um script ainda troca o
  "R$ …" que o JavaScript da página montar depois (modal de vendas do pilar);
* API do modal de vendas: as colunas de valor (receita, comissão…) vêm vazias;
* exportações em planilha: recusadas enquanto a versão estiver assim.

Vale para todo mundo, inclusive o SUPERADMIN: ele vê exatamente o que os outros
veem (e desliga no mesmo card).
"""
import functools
import json
import re

from django.contrib import messages
from django.http import HttpResponseRedirect, JsonResponse

TRACO = '—'
# "R$ 1.234,56", "R$&nbsp;-12,00", "R$ 0.00" — o número inteiro que vem depois do símbolo.
_REAIS = re.compile(r'R\$(?:\s|&nbsp;|&#160;|\xa0)*-?\d[\d.,]*')
# Colunas de dinheiro nas linhas de venda do modal (planilha de pagamento/exclusão).
_COLUNA_DE_VALOR = re.compile(r'RECEITA|VALOR|COMISS|PRICE|PREMIA|R\$|REMUNERA|BONUS|B[ÔO]NUS', re.I)
# Gráficos: só o de atingimento continua (o resto é R$).
CHAVES_DE_GRAFICO_MANTIDAS = ('atingimentos',)


def versao_da_referencia(year, month, phase=None):
    """A versão liberada que a tela usa para (mês, ano, fase) — mesma escolha do ``get_excel_urls``."""
    from users.models import CommissionSpreadsheetVersion as V
    if not year or not month:
        return None
    base = V.objects.filter(year=year, month=month, status=V.STATUS_RELEASED)
    versao = base.first()
    if phase:
        versao = base.filter(contestacao_phase=phase).first() or versao
    return versao


def ativo_na_referencia(year, month, phase=None):
    versao = versao_da_referencia(year, month, phase)
    return bool(versao and versao.somente_atingimentos)


def ativo(request):
    """A versão que esta requisição vai mostrar está em "Somente Atingimentos"? (guardado no request)"""
    guardado = getattr(request, 'rc_somente_atingimentos', None)
    if guardado is not None:
        return guardado
    resultado = False
    try:
        from users.commission_views import resolve_commission_reference_from_request
        ref = resolve_commission_reference_from_request(request)
        resultado = ativo_na_referencia(ref['year'], ref['month'], ref.get('phase'))
    except Exception:  # noqa: BLE001 — sem referência resolvida, a tela segue como sempre
        resultado = False
    request.rc_somente_atingimentos = resultado
    return resultado


def graficos(charts: dict) -> dict:
    """Os dados de gráfico sem os de dinheiro."""
    return {k: v for k, v in (charts or {}).items() if k in CHAVES_DE_GRAFICO_MANTIDAS}


def mascarar_texto(html: str) -> str:
    return _REAIS.sub(TRACO, html)


_AVISO = """
<div id="rcSomenteAtingimentos" role="status" title="Esta versão do comissionamento mostra só os atingimentos"
 style="position:fixed;left:16px;bottom:16px;z-index:60;max-width:calc(100vw - 96px);padding:8px 14px;
 border-radius:9999px;background:#1f2937;color:#fff;font-size:12px;font-weight:600;white-space:nowrap;
 box-shadow:0 8px 24px rgba(0,0,0,.25);display:flex;gap:8px;align-items:center;overflow:hidden">
 <i class="fas fa-percent" aria-hidden="true"></i><span>Somente atingimentos · valores ocultos</span></div>
<script>
(function () {
  /* O que o JavaScript da página escrever depois (ex.: modal de vendas do pilar) também perde o "R$ …". */
  var re = /R\\$(?:\\s|\\u00a0)*-?\\d[\\d.,]*/g;
  function limpar(no) {
    if (no.nodeType === 3) { if (re.test(no.nodeValue)) { re.lastIndex = 0; no.nodeValue = no.nodeValue.replace(re, '\\u2014'); } re.lastIndex = 0; return; }
    if (no.nodeType !== 1 || no.tagName === 'SCRIPT' || no.tagName === 'STYLE') return;
    var w = document.createTreeWalker(no, NodeFilter.SHOW_TEXT, null), t, lista = [];
    while ((t = w.nextNode())) lista.push(t);
    lista.forEach(limpar);
  }
  limpar(document.body);
  new MutationObserver(function (ms) {
    ms.forEach(function (m) {
      if (m.type === 'characterData') limpar(m.target);
      m.addedNodes && m.addedNodes.forEach(limpar);
    });
  }).observe(document.body, {childList: true, subtree: true, characterData: true});
})();
</script>
"""


def mascarar_html(conteudo: bytes, charset='utf-8') -> bytes:
    html = conteudo.decode(charset, errors='replace')
    html = mascarar_texto(html)
    if '</body>' in html:
        i = html.rfind('</body>')
        html = html[:i] + _AVISO + html[i:]
    else:
        html += _AVISO
    return html.encode(charset)


def mascarar_linhas(linhas):
    for linha in linhas or []:
        if isinstance(linha, dict):
            for coluna in list(linha):
                if not coluna.startswith('_') and _COLUNA_DE_VALOR.search(str(coluna)):
                    linha[coluna] = None
    return linhas


def mascarar_json(dados):
    if not isinstance(dados, dict):
        return dados
    for chave in ('vendas_pago', 'vendas_exclusao'):
        if chave in dados:
            mascarar_linhas(dados[chave])
    for chave in list(dados):
        if chave.startswith('valor_total'):
            dados[chave] = None
    dados['somente_atingimentos'] = True
    return dados


def mascarar(view=None, *, recusar=False):
    """Decorador das rotas da comissão. ``recusar=True`` (exportações): a versão em "Somente
    Atingimentos" não sai em planilha — volta para a tela com o aviso."""
    def envolver(fn):
        @functools.wraps(fn)
        def envolta(request, *args, **kwargs):
            if not getattr(request, 'user', None) or not request.user.is_authenticated or not ativo(request):
                return fn(request, *args, **kwargs)
            if recusar:
                msg = 'Esta versão do comissionamento está em "Somente atingimentos": não há valores para exportar.'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'api/' in request.path:
                    return JsonResponse({'error': msg}, status=403)
                messages.info(request, msg)
                return HttpResponseRedirect(request.META.get('HTTP_REFERER') or '/users/commission/')
            resposta = fn(request, *args, **kwargs)
            if getattr(resposta, 'streaming', False) or resposta.status_code != 200:
                return resposta
            tipo = resposta.get('Content-Type', '')
            if 'text/html' in tipo:
                resposta.content = mascarar_html(resposta.content, resposta.charset or 'utf-8')
            elif 'application/json' in tipo:
                try:
                    dados = json.loads(resposta.content)
                except ValueError:
                    return resposta
                resposta.content = json.dumps(mascarar_json(dados)).encode('utf-8')
            if resposta.has_header('Content-Length'):
                resposta['Content-Length'] = str(len(resposta.content))
            return resposta
        return envolta
    return envolver(view) if view is not None else envolver
