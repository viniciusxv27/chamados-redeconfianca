"""Visão SAP no app — Estoque e Estoque LP (a /sap/estoque/ e a /sap/estoque-lp/ da web).

- Estoque: todo mundo logado (``pode_ver_estoque``, o gate do módulo). Estoque LP: SUPERADMIN e coordenadores
  (``pode_ver_estoque_lp``), com as abas de ``ABAS_LP``. São rotas separadas, como na web.
- A fotografia é a mesma da web (``estoque.fotografia``: guardada por carga no cache e na memória) e as
  contas são as funções de auditoria_sap/views_estoque.py; aqui só vira JSON, em páginas pequenas.
- Produto, unidades e sugestões: as próprias views JSON da web.
- Planilhas (CSV do Detalhado e Excel do que pedir): link assinado de 5 min que roda a view da web.

Montar a lista da rede inteira custa caro e a rolagem infinita pede página a página: a lista pronta fica
na memória do processo por ``SEGUNDOS_DA_LISTA``, presa à carga do SAP e aos filtros.
"""
import io
import json
import threading
import time
from collections import OrderedDict
from urllib.parse import urlencode

from django.contrib.messages.storage.cookie import CookieStorage
from django.core.exceptions import PermissionDenied as SemPermissao
from django.test import RequestFactory
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from auditoria_sap import estoque as est
from auditoria_sap import views_estoque as web
from auditoria_sap.mysql import SapIndisponivel
from auditoria_sap.permissions import pode_ver_estoque, pode_ver_estoque_lp

from .. import dados
from ..arquivos import link, registrar
from .renova import paginar
from .sap import AUTH, PERM, contexto_da_tela, num

POR_PAGINA = 40
SEGUNDOS_DA_LISTA = 120
LISTAS_GUARDADAS = 6
ABAS_COM_LISTA = ('disponivel', 'simples', 'transito', 'reposicao', 'detalhado', 'produtos')

_listas = OrderedDict()
_trava = threading.Lock()


# ── Apoio ─────────────────────────────────────────────────────────────────────

def _endpoint(lp):
    """GET com o acesso da aba; o SAP fora do ar vira 503 com a mensagem dele."""
    def decorar(funcao):
        def _view(request):
            if lp and not pode_ver_estoque_lp(request.user):
                raise PermissionDenied('O estoque LP é só do SUPERADMIN e dos coordenadores.')
            try:
                return funcao(request, lp)
            except SapIndisponivel as exc:
                return Response({'erro': f'Estoque SAP indisponível agora: {exc}'}, status=503)
        _view.__name__, _view.__doc__ = funcao.__name__, funcao.__doc__
        return api_view(['GET'])(authentication_classes(AUTH)(permission_classes(PERM)(_view)))
    return decorar


def _guardada(foto, chave, montar):
    """A lista já montada para esta carga e estes filtros (ver o cabeçalho do arquivo)."""
    chave = (foto['iq09'], foto['mb52'], foto['hoje'], foto.get('lp', False), *chave)
    agora = time.monotonic()
    with _trava:
        for velha in [k for k, (quando, _l) in _listas.items() if agora - quando > SEGUNDOS_DA_LISTA]:
            del _listas[velha]
        if chave in _listas:
            return _listas[chave][1]
    lista = montar()
    with _trava:
        _listas[chave] = (agora, lista)
        while len(_listas) > LISTAS_GUARDADAS:
            _listas.popitem(last=False)
    return lista


def _filtros(request, foto, lp):
    return web._filtros(request, foto, web.ABAS_LP if lp else web.ABAS)


def _data(valor):
    return valor.isoformat() if hasattr(valor, 'isoformat') else (str(valor) if valor else None)


def _km(valor):
    return None if valor is None else round(valor)


def _produto(p):
    renova = p.get('renova')
    return {
        'material': p['material'], 'nome': p['nome'], 'cor': p['cor'] or None, 'categoria': p['categoria'],
        'subcategoria': p['subcategoria'] or None, 'fabricante': p['fabricante'] or None, 'gama': p['gama'] or None,
        'descricao_sap': p['descricao_sap'] or None, 'tem_cadastro': p['tem_cadastro'],
        'voucher': {'desconto': num(renova['desconto']), 'ate': _data(renova.get('fim')),
                    'desde': _data(renova.get('desde'))} if renova else None,
    }


def _unidade(u):
    return {
        'serial': u['serial'], 'centro': u['centro'], 'loja': u['loja'], 'cor_loja': web.cor_da_loja(u['centro'])['forte'],
        'deposito': u['deposito'], 'deposito_nome': u['deposito_nome'], 'tipo_nome': u['tipo_nome'],
        'status': ' · '.join(x for x in (u['status_sistema'], u['status_usuario']) if x) or None,
        'desde': _data(u['desde']), 'dias': u['dias'], 'produto': _produto(u['produto']),
    }


def _buscar_em(b):
    return None if not b else {'centro': b['centro'], 'nome': b['nome'], 'km': _km(b['km']), 'sobra': b['sobra']}


# ── Abertura (Panorama) ───────────────────────────────────────────────────────

def _escolhas(request, foto, filtros, lp):
    """O que monta os seletores: lojas, categorias, abas e as opções de cada aba."""
    loja = filtros['loja']
    info = est.POR_CENTRO.get(loja)
    centros = est.centros_da_foto(foto)
    depositos = sorted({u[3] for u in foto['unidades']} - {''})
    return {
        'lp': lp,
        'loja': loja or None,
        'loja_nome': est.nome_do_centro(foto, loja) if loja else None,
        'loja_cidade': f'{info.cidade}/{info.uf}' if info else None,
        'minha_loja': '' if lp else web._loja_padrao(request.user),
        'lojas': [{'centro': l['centro'], 'nome': l['nome'], 'uf': uf, 'cidade': l['cidade'] or None}
                  for uf, lojas in web._lojas_para_escolher(foto) for l in lojas],
        'vizinhas': [{'centro': c, 'nome': est.nome_do_centro(foto, c), 'km': _km(km)}
                     for c, km in est.vizinhas(loja, centros=centros)] if loja else [],
        'categorias': est.categorias(foto),
        'abas': [{'valor': a, 'rotulo': r} for a, r, _i in (web.ABAS_LP if lp else web.ABAS)],
        'depositos': [] if lp else [{'valor': d, 'rotulo': est.DEPOSITOS.get(d, d)} for d in depositos]
        + [{'valor': 'TRANSITO', 'rotulo': 'Em trânsito'}],
        'idades': [] if lp else [{'valor': i[0], 'rotulo': i[1]} for i in web.IDADES],
        'fabricantes': est.fabricantes(foto),
        'sem_vendas': foto['vendas'] is None and not lp,
        'quando_mb52': dados.iso(foto['quando_mb52']),
        'quando_iq09': None if lp else dados.iso(foto['quando_iq09']),
    }


def _abertura(request, lp):
    """?loja=<centro>|todas (sem ``loja``: a de quem entra). Números, categorias, lojas, saúde, tempo parado e urgentes."""
    foto = est.fotografia(lp=lp)
    filtros = _filtros(request, foto, lp)
    loja = filtros['loja']

    def montar():
        repos = web._reposicao_da_loja(foto, loja)
        p = web._panorama(foto, loja, repos)
        return {
            'resumo': web._resumo_da_loja(foto, loja, repos),
            'cartoes': [{'nome': c['nome'], 'cor': c['cor'], 'rede': c['rede'], 'loja': c['loja'],
                         'produtos': c['produtos'], 'pct': c['pct']} for c in web._cartoes_das_categorias(foto, loja)],
            'panorama': {
                'lojas': [{'centro': l['centro'], 'nome': l['nome'], 'uf': l['uf'], 'cor': l['cor']['forte'],
                           'livre': l['livre'], 'transito': l['transito'], 'minha': l['minha'],
                           'pct_livre': l['pct_livre'], 'pct_transito': l['pct_transito']} for l in p['lojas']],
                'saude': p['saude'], 'saude_total': p['saude_total'],
                'idades': p['idades'], 'idades_total': p['idades_total'], 'parados': p['parados'],
                'urgentes': [_reposicao(r) for r in p['urgentes']],
            },
        }

    return Response({**_escolhas(request, foto, filtros, lp), **_guardada(foto, ('inicio', loja), montar)})


# ── Listas das abas ───────────────────────────────────────────────────────────

def _reposicao(l):
    return {
        'centro': l['centro'], 'loja': l['loja'], 'cor_loja': web.cor_da_loja(l['centro'])['forte'],
        'produto': _produto(l['produto']), 'livre': int(l['livre']), 'transito': int(l['transito']),
        'v30': l['v30'], 'v90': l['v90'], 'sugestao': l['sugestao'], 'situacao': l['situacao'],
        'cobertura': round(l['estoque'] * 100 / l['v30']) if l['v30'] else None,
        'buscar_em': _buscar_em(l['buscar_em']),
    }


def _linha_da_matriz(linha, colunas):
    perto = linha.get('mais_perto')
    return {
        'produto': _produto(linha['produto']),
        'na_loja': int(linha['qtds'][0]) if colunas and colunas[0]['minha'] else None,
        'rede': int(linha['rede']),
        'onde': [{'centro': c['centro'], 'nome': c['nome'], 'km': _km(c['km']), 'qtd': int(q), 'minha': c['minha'],
                  'cor': c['cor']['forte']} for c, q in zip(colunas, linha['qtds']) if q],
        'mais_perto': {'centro': perto['centro'], 'nome': perto['nome'], 'km': _km(perto['km']),
                       'qtd': int(perto['qtd'])} if perto else None,
    }


def _cartao(foto, cartao, loja):
    cartao = dict(cartao)                # ``_completar_cartao`` mexe no cartão; a lista guardada fica inteira
    web._completar_cartao(foto, cartao, loja)
    preco = cartao['preco']
    return {
        'produto': _produto(cartao['produto']), 'cor_categoria': cartao['cor_categoria'], 'rede': int(cartao['rede']),
        'na_loja': None if cartao['na_loja'] is None else int(cartao['na_loja']),
        'lojas_com_saldo': cartao['lojas_com_saldo'],
        'preco': {k: preco[k] for k in ('valor', 'pix', 'parcela21')} if preco else None,
        'com_voucher': cartao['com_voucher'],
        'onde': [{'centro': o['centro'], 'nome': o['nome'], 'km': _km(o['km']), 'qtd': int(o['qtd']), 'minha': False,
                  'cor': o['cor']['forte']} for o in cartao['onde']],
        'outras_lojas': cartao['outras_lojas'],
    }


def _lista(request, lp):
    """?aba=disponivel|simples|transito|reposicao|detalhado|produtos e os filtros da URL da web (loja, q,
    categoria, serial, situacao, deposito, idade, fabricante, ordem, filtro) + ``pagina``."""
    foto = est.fotografia(lp=lp)
    f = _filtros(request, foto, lp)
    aba = f['aba'] if f['aba'] in ABAS_COM_LISTA else 'disponivel'
    chave = (aba, *(f[k] for k in ('loja', 'q', 'categoria', 'filtro')))
    extra = {}
    if aba == 'simples':
        itens = _guardada(foto, chave, lambda: web._filtrar_lista(web._cartoes_simples(foto, f), f['filtro']))
        extra['total_unidades'] = int(sum(c['rede'] for c in itens))

        def formato(c):
            return _cartao(foto, c, f['loja'])
    elif aba in ('disponivel', 'transito'):
        def montar():
            colunas, linhas = web._matriz(foto, f, aba)
            return colunas, web._filtrar_lista(linhas, f['filtro'])
        colunas, itens = _guardada(foto, (*chave, f['ordem']), montar)
        extra['total_unidades'] = int(sum(l['total'] for l in itens))

        def formato(linha):
            return _linha_da_matriz(linha, colunas)
    elif aba == 'reposicao':
        todas = _guardada(foto, chave[:-1], lambda: est.reposicao(foto, f['loja'] or None, busca=f['q'],
                                                                 categoria=f['categoria']))
        itens = web._filtrar_lista([l for l in todas if not f['situacao'] or l['situacao'] == f['situacao']], f['filtro'])
        contagem = web._contar_situacoes(todas)
        extra['situacoes'] = [{'valor': c, 'rotulo': r, 'n': contagem.get(c, 0) if c else len(todas)}
                              for c, r in web.SITUACOES_REPOSICAO]
        extra['sugestao'] = sum(l['sugestao'] for l in itens)
        formato = _reposicao
    elif aba == 'detalhado':
        # Uma linha por serial da rede: pesada para guardar e barata de montar.
        itens = web._filtrar_lista(web._detalhado(foto, f), f['filtro'])
        formato = _unidade
    else:
        itens = _guardada(foto, (*chave, f['fabricante']), lambda: web._filtrar_lista(
            est.catalogo(foto, busca=f['q'], categoria=f['categoria'], fabricante=f['fabricante']), f['filtro']))

        def formato(l):
            return {'produto': _produto(l['produto']), 'livre': int(l['livre']), 'transito': int(l['transito'])}

    pagina, meta = paginar(request, itens, POR_PAGINA)
    saida = {'aba': aba, 'loja': f['loja'] or None, 'resultados': [formato(i) for i in pagina], **meta}
    if meta['pagina'] == 1:
        saida.update(extra)
        if f['serial']:
            # "Achar uma unidade": na rede toda, em qualquer depósito, seja qual for a aba.
            achados = est.unidades_de(foto, modo='todas', serial=f['serial'])[:30]
            saida['achados'] = [_unidade({**u, 'produto': est.produto(foto, u['material'])}) for u in achados]
    return Response(saida)


# ── Gavetas e sugestões: as views JSON da web ─────────────────────────────────

def _da_web(normal, so_lp):
    def _view(request, lp):
        resposta = (so_lp if lp else normal)(request._request)
        return Response(json.loads(resposta.content), status=resposta.status_code)
    return _view


_produto_view = _da_web(web.estoque_produto, web.estoque_lp_produto)
_unidades_view = _da_web(web.estoque_unidades, web.estoque_lp_unidades)
_sugestoes_view = _da_web(web.estoque_sugestoes, web.estoque_lp_sugestoes)


# ── Histórico dos vouchers Renova ─────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def renova_historico(request):
    """?q= (vários termos) &data=AAAA-MM-DD (só o que valia no dia) &pagina="""
    c = contexto_da_tela(web.estoque_renova_historico, request)
    if c['erro']:
        return Response({'erro': c['erro']}, status=503)
    pagina, hoje = c['pagina'], c['hoje']
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    itens = pagina.object_list if numero == pagina.number else []       # além do fim, a web repete a última
    return Response({
        'resultados': [{
            'id': h.pk, 'modelo': h.modelo,
            'nome_comercial': h.nome_comercial if h.nome_comercial != h.modelo else None,
            'fabricante': h.fabricante or None, 'desconto': num(h.desconto), 'inicio': h.inicio.isoformat(),
            'fim': h.fim.isoformat(),
            'situacao': 'futuro' if h.inicio > hoje else 'vigente' if h.fim >= hoje else 'encerrado',
        } for h in itens],
        'pagina': numero, 'total': c['total'], 'tem_mais': numero < pagina.paginator.num_pages,
    })


# ── Planilhas ─────────────────────────────────────────────────────────────────

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _exportar(request, lp):
    """?tipo=detalhado (CSV) | reposicao (Excel do que pedir por loja) + os filtros da tela → link de 5 min."""
    tipo = request.query_params.get('tipo')
    if tipo not in ('detalhado', 'reposicao'):
        return Response({'erro': 'Escolha a planilha.'}, status=400)
    foto = est.fotografia()
    if tipo == 'reposicao' and foto['vendas'] is None:
        return Response({'erro': 'Sem as vendas do Vivo GO agora: não dá para montar o pedido.'}, status=503)
    f = _filtros(request, foto, False)
    quais = (('loja', 'q', 'categoria', 'serial', 'deposito', 'idade', 'filtro') if tipo == 'detalhado'
             else ('loja', 'q', 'categoria'))
    consulta = urlencode({**{k: f[k] for k in quais if f[k]}, 'loja': f['loja'] or 'todas'})
    nome = (f'estoque_detalhado_{timezone.localdate():%Y%m%d}.csv' if tipo == 'detalhado'
            else f'pedido-reposicao-{timezone.localdate():%Y%m%d}.xlsx')
    return Response({'url': link(request, 'sap_estoque', f'{tipo}?{consulta}'), 'nome': nome})


@registrar('sap_estoque')
def _planilha(user, obj_id):
    """Roda a exportação da web com o dono do link (o acesso é conferido de novo)."""
    if not pode_ver_estoque(user):
        raise SemPermissao
    tipo, _sep, consulta = str(obj_id).partition('?')
    detalhado = tipo == 'detalhado'
    req = RequestFactory().get('/sap/estoque/?' + consulta + ('&aba=detalhado&formato=csv' if detalhado else ''))
    req.user = user
    req._messages = CookieStorage(req)
    resposta = (web.estoque if detalhado else web.estoque_reposicao_relatorio)(req)
    if resposta.status_code != 200 or 'attachment' not in resposta.get('Content-Disposition', ''):
        raise ValueError('a planilha não saiu')          # SAP fora do ar: a web mostraria a tela com o aviso
    arquivo = resposta['Content-Disposition'].split('filename="')[1].rstrip('"')
    return io.BytesIO(resposta.content), arquivo, 'text/csv; charset=utf-8' if detalhado else XLSX


def _rotas(prefixo, lp):
    sufixo = '_lp' if lp else ''
    partes = [('', _abertura, 'estoque'), ('lista/', _lista, 'estoque_lista'), ('produto/', _produto_view, 'estoque_produto'),
              ('unidades/', _unidades_view, 'estoque_unidades'), ('sugestoes/', _sugestoes_view, 'estoque_sugestoes')]
    return [path(prefixo + caminho, _endpoint(lp)(view), name=f'm_sap_{nome}{sufixo}') for caminho, view, nome in partes]


urlpatterns = [
    path('estoque/renova-historico/', renova_historico, name='m_sap_renova_historico'),
    path('estoque/exportar/', _endpoint(False)(_exportar), name='m_sap_estoque_exportar'),
    *_rotas('estoque/', False),
    *_rotas('estoque-lp/', True),
]
