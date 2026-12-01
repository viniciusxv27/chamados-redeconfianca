"""Fibras no app — Validação Base de Vendas × Esteira Vivo, importação da Esteira e ORDEM à mão (01/12/2026).

Tudo reaproveita fibras/validacao.py e as views da web (fibras/views.py):

- **Estado** (``validacao/``): as três bases (``estado_json``, sem a tabela inteira do resultado), o escopo
  do último cruzamento (``parametros_atuais``), os indicadores dele (``Cruzamento.kpis``) e os ajustes.
- **Cruzar** (``validacao/cruzar/``): ``validacao_cruzar`` — sincroniza a Base do período e roda ``executar``.
- **Sincronizar** (``validacao/sincronizar/``): ``validacao_sincronizar``.
- **Resultado** (``validacao/resultado/``): ``resultado_json`` paginado (aba Base de Vendas ou "não lançadas").
- **Bases** (``validacao/previa/``): ``validacao.previa`` (200 linhas, como a web).
- **Lojas** (``validacao/lojas/``): a correspondência FILIAL → ADABAS (``validacao_lojas``).
- **Limpar ajustes** (``validacao/ajustes/limpar/``): ``validacao_ajustes_limpar``.
- **ORDEM à mão** (``<id>/ordem/``): ``detalhe_json`` (sugestões) e ``validacao_ajuste`` (confirmar, rejeitar,
  vincular, desfazer, comentar). ORDEM vinculada à mão manda sobre o motor (fibras-edicao-manual).
- **Importar a Esteira** (``importar/previa/`` → ``importar/aplicar/``): a prévia lê a planilha com as MESMAS
  funções de ``importar_esteira`` (``_ler_planilha``, ``e_base_fixa``/``base_fixa_para_esteira``,
  ``tratar_base``, colunas obrigatórias) sem gravar nada; aplicar é a ``importar_planilha`` da web (quem tem
  "Importar planilha") ou a ``validacao_importar`` (quem tem só a Validação). O app manda o arquivo de novo
  no aplicar — nada fica guardado entre os dois passos — e a assinatura (sha1) garante que é o mesmo.
"""
import hashlib
from datetime import date, timedelta

from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from .. import dados
from .fibras import _nome, api, erro, exige
from .impulso_portal import chamar_view, primeiro_erro, sucesso

POR_PAGINA = 40


def _erro_validacao(fn):
    """Como o ``_validacao_api`` da web (views.py:740): ErroValidacao vira 400 com a mensagem."""
    import functools

    @functools.wraps(fn)
    def envolto(request, *args, **kwargs):
        from fibras.validacao import ErroValidacao
        try:
            return fn(request, *args, **kwargs)
        except ErroValidacao as e:
            return erro(str(e))
    return envolto


def _cruzamento_json(cruz):
    if not cruz:
        return None
    return {'id': cruz.pk, 'em': dados.iso(cruz.executado_em), 'por': _nome(cruz.executado_por),
            'origem': cruz.get_origem_display(), 'ini': cruz.ini.isoformat() if cruz.ini else None,
            'fim': cruz.fim.isoformat() if cruz.fim else None, 'janela': cruz.janela, 'kpis': cruz.kpis or {}}


def _estado():
    """O estado_json da web (validacao.py:721) sem o resultado inteiro (que vai paginado em resultado/)."""
    from fibras import validacao as vl
    from fibras.models import Fibra

    imp = vl.ultima_importacao()
    an = vl.base_esteira(imp)
    lj = vl.dados_lojas()
    nomes = vl.nomes_lojas()
    m = vl.mapeamento_lojas()
    lojas = [{'filial': x['FILIAL (Base de Vendas)'], 'adabas': x['ADABAS'] or '', 'pdv': x['PDV'],
              'origem': x['Origem']} for _, x in m.iterrows()]
    adabas_an = sorted(an['ADABAS'].dropna().astype(str).unique()) if len(an) else []
    mapeadas = {x['adabas'] for x in lojas if x['adabas']}
    opcoes = dict(nomes)
    for a in adabas_an:
        opcoes.setdefault(a, '')
    n_fibras = Fibra.objects.count()
    r = {
        'arquivos': [
            {'chave': 'go', 'rotulo': 'Base de Vendas', 'ok': n_fibras > 0, 'linhas': n_fibras,
             'nome': 'Vendas de Fixa do Vivo GO (portal)', 'detalhe': 'Sincronizadas do MySQL do Vivo GO'},
            {'chave': 'an', 'rotulo': 'Esteira de Vendas Vivo', 'ok': bool(imp), 'linhas': len(an),
             'nome': imp.nome_arquivo if imp else '',
             'detalhe': (f'Importada em {timezone.localtime(imp.importado_em):%d/%m/%Y %H:%M}'
                         + (f' por {imp.importado_por.get_full_name()}' if imp.importado_por else '')) if imp else '',
             'ausentes': list(imp.ausentes or []) if imp else []},
            {'chave': 'lj', 'rotulo': 'Dados Lojas', 'ok': len(lj) > 0, 'linhas': len(lj),
             'nome': 'Setores com ADABAS', 'detalhe': 'Cadastro de setores do portal'},
        ],
        'ajustes': vl.contagem_ajustes(),
        'lojas': lojas,
        'opcoes_lojas': [{'adabas': a, 'pdv': p} for a, p in sorted(opcoes.items()) if a],
        'fora_go': [{'adabas': a, 'pdv': nomes.get(a, '')} for a in adabas_an if a not in mapeadas],
        'escopo': None,
        'erro': None,
        'cruzamento': _cruzamento_json(vl.ultimo_cruzamento()),
    }
    if imp:
        esc = vl.parametros_atuais()
        r['escopo'] = {'ini': esc['ini'], 'fim': esc['fim'], 'janela': esc.get('janela', 1),
                       'lojas': list(esc.get('lojas') or []), 'etapas': list(esc.get('etapas') or []),
                       'lojas_todas': len(adabas_an)}
    else:
        r['erro'] = 'Importe a Esteira de Vendas Vivo (ANALÍTICO DE VENDAS ou Base analítica – FIXA) para cruzar.'
    return r


@api('GET')
def estado(request):
    negado = exige(request, 'validacao.usar')
    return negado or Response(_estado())


@api('POST')
@_erro_validacao
def cruzar(request):
    """POST {ini, fim, janela?} — fibras/views.py `validacao_cruzar` (o botão Cruzar da lista manda ini/fim)."""
    from fibras import services
    from fibras import validacao as vl

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    corpo = {k: request.data.get(k) for k in ('ini', 'fim', 'janela', 'lojas', 'etapas') if request.data.get(k) not in (None, '')}
    p = vl._param_limpo(corpo)
    try:
        services.sync_fibras_periodo(date.fromisoformat(p['ini']) - timedelta(days=1),
                                     date.fromisoformat(p['fim']) + timedelta(days=1))
    except Exception:  # noqa: BLE001 — Vivo GO fora do ar: cruza com o que já está no portal (views.py:771)
        pass
    cruz = vl.executar(corpo, by_user=request.user, origem='manual')
    k = cruz.kpis or {}
    return Response({'ok': True, 'cruzamento': _cruzamento_json(cruz),
                     'mensagem': (f"Cruzamento feito: {k.get('pedidos', 0)} vendas, {k.get('alta', 0)} alta, "
                                  f"{k.get('nao_localizada', 0)} não localizadas, {k.get('nao_lancada', 0)} não lançadas.")})


@api('POST')
@_erro_validacao
def sincronizar(request):
    """fibras/views.py `validacao_sincronizar`: a Base de Vendas do período do último cruzamento."""
    from fibras import services
    from fibras import validacao as vl

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    p = vl.parametros_atuais()
    stats = services.sync_fibras_periodo(date.fromisoformat(p['ini']) - timedelta(days=1),
                                         date.fromisoformat(p['fim']) + timedelta(days=1))
    return Response({'ok': True, 'mensagem': (
        f"Base de Vendas sincronizada ({stats['meses']} mês(es) do período): {stats['created']} novas, "
        f"{stats['updated']} atualizadas (de {stats['total_in_source']} no Vivo GO).")})


@api('GET')
def resultado(request):
    """GET ?aba=go|nl&status=&busca=&pagina= — resultado_json do último cruzamento, em páginas."""
    from fibras import validacao as vl

    from .fibras import _normalizar

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    res = vl.resultado_json()
    if not res:
        return Response({'cruzamento': None, 'resultados': [], 'pagina': 1, 'total': 0, 'tem_mais': False,
                         'contagem': {}})
    aba = 'nl' if request.query_params.get('aba') == 'nl' else 'go'
    linhas = res[aba]
    contagem = {}
    if aba == 'go':
        for x in linhas:
            contagem[x['status'] or 'Sem cruzamento'] = contagem.get(x['status'] or 'Sem cruzamento', 0) + 1
        st = (request.query_params.get('status') or '').strip()
        if st:
            linhas = [x for x in linhas if (x['status'] or 'Sem cruzamento') == st]
    termos = _normalizar(request.query_params.get('busca') or '').split()
    if termos:
        linhas = [x for x in linhas if all(t in _normalizar(' '.join(str(v) for v in x.values())) for t in termos)]
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    pag = Paginator(linhas, POR_PAGINA)
    itens, mais = ([], False) if numero > max(pag.num_pages, 1) else (list(pag.page(numero).object_list),
                                                                      pag.page(numero).has_next())
    return Response({'cruzamento': {'quando': res['quando'], 'por': res['por'], 'origem': res['origem'],
                                    'kpis': res['kpis']},
                     'contagem': contagem, 'resultados': itens, 'pagina': numero, 'total': pag.count, 'tem_mais': mais})


@api('GET')
def previa_base(request):
    """GET ?tipo=go|an|lj — fibras/views.py `validacao_previa` (as 200 primeiras linhas de cada base)."""
    from fibras import validacao as vl

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    tipo = request.query_params.get('tipo') or ''
    if tipo not in ('go', 'an', 'lj'):
        return erro('Base desconhecida.')
    return Response(vl.previa(tipo))


@api('POST')
def lojas(request):
    """POST {mapa: {FILIAL: ADABAS}} — fibras/views.py `validacao_lojas` (grava e recruza se já houve cruzamento)."""
    from fibras import validacao as vl

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    mapa = request.data.get('mapa') or {}
    if not isinstance(mapa, dict):
        mapa = {}
    vl.salvar_lojas(mapa, by_user=request.user)
    if vl.ultimo_cruzamento():
        p = vl.parametros_atuais()
        p['lojas'] = sorted(set(p['lojas']) | {str(a) for a in mapa.values() if a})
        vl.executar(p, by_user=request.user, origem='lojas')
    return Response({'ok': True, 'mensagem': 'Correspondência de lojas salva.', 'estado': _estado()})


@api('POST')
def limpar_ajustes(request):
    """fibras/views.py `validacao_ajustes_limpar`: tira todos os ajustes manuais e recruza."""
    from fibras import validacao as vl

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    vl.limpar_ajustes()
    if vl.ultimo_cruzamento():
        vl.executar(vl.parametros_atuais(), by_user=request.user, origem='ajuste')
    return Response({'ok': True, 'mensagem': 'Ajustes manuais removidos.', 'estado': _estado()})


# ── ORDEM à mão (por venda) ───────────────────────────────────────────────────

AJUSTES = ('confirmar', 'rejeitar', 'vincular', 'desfazer', 'comentar')  # views.py `validacao_ajuste`


@api('GET', 'POST')
@_erro_validacao
def ordem(request, pk):
    """GET: o pedido na validação (``detalhe_json``: ORDEM, sugestões, Esteira da ORDEM).
    POST {acao, ordem?, comentario?}: ``aplicar_ajuste`` e recruza com os mesmos parâmetros (comentário não recruza)."""
    from fibras import validacao as vl
    from fibras.models import Fibra

    negado = exige(request, 'validacao.usar')
    if negado:
        return negado
    # A validação é da rede inteira (permissoes.FUNCOES: validacao.usar exige rede.ver) — views.py `validacao_pedido`.
    f = get_object_or_404(Fibra, pk=pk)
    mensagem = ''
    if request.method == 'POST':
        acao = str(request.data.get('acao') or '')
        if acao not in AJUSTES:
            return erro('Ação inválida.')
        comentario = request.data.get('comentario') if 'comentario' in request.data else None
        vl.aplicar_ajuste(f, acao, str(request.data.get('ordem') or ''), comentario)
        if not (acao == 'comentar' and vl.ultimo_cruzamento()):
            vl.executar(vl.parametros_atuais(), by_user=request.user, origem='ajuste')
        mensagem = {'confirmar': 'Vínculo confirmado.', 'rejeitar': 'ORDEM rejeitada para esta venda.',
                    'vincular': 'ORDEM vinculada à mão.', 'desfazer': 'Ajustes desta venda desfeitos.',
                    'comentar': 'Comentário salvo.'}[acao]
        f.refresh_from_db()
    return Response({'ok': True, 'mensagem': mensagem, 'pedido': vl.detalhe_json(f)})


# ── Importar a Esteira ────────────────────────────────────────────────────────

def _pode_importar(request):
    """"Importar planilha" (views.importar_planilha) ou a Validação (views.validacao_importar)."""
    return exige(request, 'planilha.importar', 'validacao.usar')


def ler_previa(conteudo, nome=''):
    """A leitura de ``importar_esteira`` (validacao.py:174-196), sem gravar: formato, ORDENS, período, etapas e o
    status que cada linha daria (``services._map_planilha_status``). Erros com as mensagens da web."""
    import pandas as pd

    from fibras import cruzamento as cz
    from fibras import validacao as vl
    from fibras.models import Fibra
    from fibras.services import _map_planilha_status

    bruto = vl._ler_planilha(conteudo)
    formato = vl.FORMATO_ANALITICO
    if vl.e_base_fixa(bruto):
        bruto, formato = vl.base_fixa_para_esteira(bruto), vl.FORMATO_BASE_FIXA
        if bruto.empty:
            raise vl.ErroValidacao('Base analítica – FIXA sem nenhuma ORDEM (coluna NU_ORDM_SRVC vazia).')
    tratada, mapa, ausentes = cz.tratar_base(bruto, cz.COLUNAS_ANALITICO)
    faltam = [c for c in vl.OBRIGATORIAS_ESTEIRA if c in ausentes]
    if faltam:
        raise vl.ErroValidacao('Esteira de Vendas Vivo: coluna(s) ' + ', '.join(faltam) + ' não encontrada(s). '
                               'Envie o ANALÍTICO DE VENDAS ou a Base analítica – FIXA.')
    datas = pd.to_datetime(tratada[mapa['DATA_CRIAÇÃO']], errors='coerce', dayfirst=True)

    def col(nome_col, i):
        return vl._texto(bruto.at[i, mapa[nome_col]]) if nome_col in mapa else ''

    rotulos = dict(Fibra.STATUS_CHOICES)
    por_etapa, por_status, ordens, adabas, amostra = {}, {}, set(), set(), []
    for i in tratada.index:
        etapa = col('ETAPA INSTALACAO', i) or '(sem etapa)'
        por_etapa[etapa] = por_etapa.get(etapa, 0) + 1
        bruto_status = col('STATUS INSTALACAO', i)
        st = rotulos.get(_map_planilha_status(bruto_status), 'Não muda o status') if bruto_status else 'Não muda o status'
        por_status[st] = por_status.get(st, 0) + 1
        o = ''.join(c for c in col('ORDEM', i) if c.isdigit())
        if o:
            ordens.add(o)
        if col('ADABAS', i):
            adabas.add(col('ADABAS', i))
        if len(amostra) < 15:
            d = datas.at[i]
            amostra.append({'ordem': o, 'adabas': col('ADABAS', i), 'data': d.strftime('%d/%m/%Y') if pd.notna(d) else '',
                            'etapa': col('ETAPA INSTALACAO', i), 'status': bruto_status,
                            'vendedor': col('NOME VENDEDOR', i)})
    validas = datas.dropna()
    atual = vl.ultima_importacao()
    return {
        'nome': nome,
        'formato': formato,
        'linhas': len(tratada),
        'ordens': len(ordens),
        'lojas': len(adabas),
        'colunas_originais': int(bruto.shape[1]),
        'ausentes': [c for c in ausentes if c not in vl.OBRIGATORIAS_ESTEIRA],
        'periodo': ({'ini': validas.min().date().isoformat(), 'fim': validas.max().date().isoformat()}
                    if len(validas) else None),
        'por_etapa': sorted(({'rotulo': k, 'n': v} for k, v in por_etapa.items()), key=lambda x: -x['n'])[:12],
        'por_status': sorted(({'rotulo': k, 'n': v} for k, v in por_status.items()), key=lambda x: -x['n']),
        'amostra': amostra,
        'atual': ({'nome': atual.nome_arquivo, 'linhas': atual.linhas, 'em': dados.iso(atual.importado_em),
                   'por': _nome(atual.importado_por)} if atual else None),
    }


def _ler_arquivo(request):
    from fibras import validacao as vl

    arquivo = request.FILES.get('arquivo') or request.FILES.get('planilha')
    vl.checar_arquivo(arquivo)  # só .xlsx (não há xlrd), com a mensagem da web
    conteudo = arquivo.read()
    arquivo.seek(0)
    return arquivo, conteudo, hashlib.sha1(conteudo).hexdigest()


@api('POST')
@_erro_validacao
def importar_previa(request):
    """POST multipart {arquivo} — a prévia da Esteira (ANALÍTICO ou Base analítica – FIXA). Nada é gravado."""
    negado = _pode_importar(request)
    if negado:
        return negado
    arquivo, conteudo, assinatura = _ler_arquivo(request)
    try:
        previa = ler_previa(conteudo, arquivo.name)
    except Exception as e:  # noqa: BLE001 — planilha ilegível (não é .xlsx de verdade, aba vazia…)
        from fibras.validacao import ErroValidacao
        if isinstance(e, ErroValidacao):
            raise
        return erro(f'Não deu para ler a planilha: {e}')
    return Response({**previa, 'assinatura': assinatura})


@api('POST')
@_erro_validacao
def importar_aplicar(request):
    """POST multipart {arquivo, assinatura?} — importa e já cruza, como o "Importar Esteira" da web."""
    from fibras import views as fv

    negado = _pode_importar(request)
    if negado:
        return negado
    arquivo, _conteudo, assinatura = _ler_arquivo(request)
    esperada = str(request.data.get('assinatura') or '')
    if esperada and esperada != assinatura:
        return erro('O arquivo mudou depois da prévia. Leia a planilha de novo.', status.HTTP_409_CONFLICT)
    from fibras.permissoes import pode
    if pode(request.user, 'planilha.importar'):
        # A própria view da lista (views.py `importar_planilha`): mensagens de sucesso/erro dela.
        resposta, avisos = chamar_view(request, fv.importar_planilha, post={'voltar': '/fibras/'},
                                       arquivos={'planilha': [arquivo]})
        falha = primeiro_erro(avisos)
        if falha:
            return erro(falha)
        return Response({'ok': True, 'mensagem': sucesso(avisos, 'Esteira importada.')})
    # Só a Validação: views.py `validacao_importar`.
    stats = fv.import_planilha_xlsx(arquivo, by_user=request.user)
    removidas = f"; {stats['removidas']} fibras antigas removidas" if stats.get('removidas') else ''
    return Response({'ok': True, 'mensagem': (
        f"{arquivo.name} ({stats.get('formato') or 'Esteira'}): {stats['rows']} ORDEM(s). "
        f"Cruzamento feito: {stats['matched']} localizadas, {stats['nao_localizadas']} não localizadas, "
        f"{stats['not_found_count']} não lançadas{removidas}.")})


urlpatterns = [
    path('validacao/', estado, name='fibras_validacao'),
    path('validacao/cruzar/', cruzar, name='fibras_validacao_cruzar'),
    path('validacao/sincronizar/', sincronizar, name='fibras_validacao_sincronizar'),
    path('validacao/resultado/', resultado, name='fibras_validacao_resultado'),
    path('validacao/previa/', previa_base, name='fibras_validacao_previa'),
    path('validacao/lojas/', lojas, name='fibras_validacao_lojas'),
    path('validacao/ajustes/limpar/', limpar_ajustes, name='fibras_validacao_limpar'),
    path('<int:pk>/ordem/', ordem, name='fibras_ordem'),
    path('importar/previa/', importar_previa, name='fibras_importar_previa'),
    path('importar/aplicar/', importar_aplicar, name='fibras_importar_aplicar'),
]
