"""Resultado, Painel Diário e Parciais no app (/api/mobile/v1/m/vendas/{meu-resultado,resultado,painel,parciais}/).

Os números, os filtros e o recorte são os das próprias telas da web (``vendas/views_painel.py``): o app roda a
view com a pessoa do token e recebe, em vez do HTML, o contexto que ela montou (os mesmos blocos: cartões de pilar,
tabelas, barras, pódio…). Nada de conta refeita aqui.

Quem entra é conferido aqui, com a regra da web:

- ``meu-resultado/`` e ``resultado/``: ``@exige('modulo.ver')`` — e o recorte sai do servidor
  (``vendas.meu_resultado.escopo``): CN o dele, gerente a loja, coordenador a carteira, SUPERADMIN a rede.
- ``painel/`` e ``parciais/`` (28/12/2026: liberados para todos os que entram em Vendas): quem o SUPERADMIN liberou (``vendas.painel_acesso``), no recorte do cargo da pessoa;
  Conferência D-1 e Consultar Vendas continuam só do SUPERADMIN (a view da web dá 404).
- ``pdf/`` (15/12/2026): o "Exportar PDF" das três telas — o servidor monta o A4 deitado (``vendas.painel_pdf``) com
  os mesmos filtros e devolve um link assinado de 5 minutos; o mesmo gate de cada tela, conferido de novo ao baixar.
"""
import inspect
import re
import types
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from html import unescape

from django.http import Http404, HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from vendas.permissions import is_superadmin, pode

from .. import dados
from ..arquivos import link, registrar
from .vendas import AUTH, PERM, _pedido_web

SEM_ACESSO = 'Esta parte de Vendas não está liberada para o seu usuário.'
SO_SUPERADMIN = 'Por enquanto, só o SUPERADMIN abre esta parte de Vendas.'
SEM_PAINEL = 'O Painel Diário e as Parciais não estão liberados para o seu usuário.'


def pode_painel(user):
    from vendas import painel_acesso as pa
    return pa.pode_ver(user) and pa.escopo(user)[1] is not None


def rota(metodos, chave=None, superadmin=False, mensagem=None, painel=False):
    """Endpoint do módulo com o gate da web daquela tela: uma função de Vendas (``chave``), só o SUPERADMIN ou o
    Painel Diário liberado (``painel``)."""
    def decorar(funcao):
        @wraps(funcao)
        def _view(request, *args, **kwargs):
            u = request.user
            if superadmin and not is_superadmin(u):
                return Response({'erro': mensagem or SO_SUPERADMIN}, status=status.HTTP_403_FORBIDDEN)
            if painel and not pode_painel(u):
                return Response({'erro': SEM_PAINEL}, status=status.HTTP_403_FORBIDDEN)
            if chave and not pode(u, chave):
                return Response({'erro': mensagem or SEM_ACESSO}, status=status.HTTP_403_FORBIDDEN)
            return funcao(request, *args, **kwargs)
        return api_view(list(metodos))(authentication_classes(AUTH)(permission_classes(PERM)(_view)))
    return decorar


def contexto_da_tela(view, pedido, *args):
    """O contexto que a view da web entregaria ao template, sem desenhar o HTML.

    Roda uma cópia da função da view em que ``render`` devolve o contexto (a view original não é tocada, então
    outra requisição ao mesmo tempo continua recebendo a página). A cópia sai sem os decoradores: **quem chama já
    conferiu o acesso**. Se a view mudar de ideia (redirecionar), devolve ``None``.
    """
    crua = inspect.unwrap(view)

    def captura(_request, _template, contexto=None, **_k):
        return dict(contexto or {})

    globais = {**crua.__globals__, 'render': captura}
    if '_responder' in globais:
        globais['_responder'] = lambda _request, _template, _parcial, contexto: dict(contexto)
    copia = types.FunctionType(crua.__code__, globais, crua.__name__, crua.__defaults__, crua.__closure__)
    copia.__kwdefaults__ = crua.__kwdefaults__
    saida = copia(pedido, *args)
    return None if isinstance(saida, HttpResponse) else saida


# ── Os blocos em JSON ─────────────────────────────────────────────────────────

def em_json(v):
    """Decimal, datas, tuplas e conjuntos viram o que o JSON entende."""
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return dados.iso(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): em_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [em_json(x) for x in v]
    return str(v)


_PONTO = re.compile(r'<circle cx="[\d.]+" cy="([\d.]+)" r="3.5" fill="([^"]+)"><title>(.*?)</title>', re.S)


def _linhas_do_svg(bloco):
    """O gráfico de linhas da web (``painel_ui.svg_linhas``) como séries: nome, cor e pontos com a altura (0–100).

    O app não desenha SVG: cada ponto já traz no ``<title>`` a série, o rótulo e o valor formatado.
    """
    series, por_nome = [], {}
    nomes = [x['nome'] for x in bloco.get('legenda') or []]
    for cy, cor, titulo in _PONTO.findall(str(bloco.get('svg') or '')):
        titulo = unescape(titulo)
        nome = next((n for n in nomes if titulo.startswith(f'{n} · ')), titulo.split(' · ')[0])
        rotulo, _, valor = titulo[len(nome) + 3:].partition(': ')
        if nome not in por_nome:
            por_nome[nome] = {'nome': nome, 'cor': cor, 'pontos': []}
            series.append(por_nome[nome])
        # A área do gráfico vai de y=20 (maior valor) a y=220 (zero).
        altura = max(0, min(100, round((220 - float(cy)) / 2)))
        por_nome[nome]['pontos'].append({'rot': rotulo, 'val': valor, 'pct': altura})
    return series


def _q(d):
    return {str(k): str(v) for k, v in (d or {}).items() if v not in ('', None)}


def blocos_json(request, blocos):
    saida = []
    for b in blocos or []:
        tipo = b.get('tipo')
        if tipo == 'grade':
            saida.append({'tipo': 'grade', 'cols': b.get('cols', 2), 'blocos': blocos_json(request, b['blocos'])})
            continue
        if tipo == 'svg':
            saida.append({'tipo': 'linhas', 'titulo': b.get('titulo', ''), 'sub': b.get('sub', ''),
                          'series': _linhas_do_svg(b)})
            continue
        if 'app' in b:   # bloco que o app ainda não desenha: vai o equivalente em blocos que ele já conhece
            saida += blocos_json(request, b['app'])
            continue
        novo = {k: v for k, v in b.items() if k not in ('href',)}
        if tipo == 'tabela':
            linhas = []
            for l in b['linhas']:
                if l.get('so_tela'):
                    continue
                x = {'cels': l['cels'], 'cls': l.get('cls', '')}
                if l.get('pai'):   # CN dentro da loja (Detalhado): no app a lista vem aberta, com o travessão na frente
                    x['cels'] = [{**l['cels'][0], 'v': f'– {l["cels"][0]["v"]}'}] + l['cels'][1:]
                if l.get('q') is not None:
                    x['q'] = _q(l['q'])
                elif str(l.get('href') or '').startswith('/'):
                    x['href'] = l['href']
                linhas.append(x)
            novo['linhas'] = linhas
        elif tipo == 'chips':
            novo['itens'] = [{'rot': c['rot'], 'ativo': bool(c['ativo']), 'q': _q(c['q'])} for c in b['itens']]
        elif tipo == 'voltar':
            novo['q'] = _q(b['q'])
        elif tipo == 'podio':
            novo['itens'] = [{**i, 'foto': dados.absoluta(request, i['foto']) if i.get('foto') else None}
                             for i in b['itens']]
        saida.append(em_json(novo))
    return saida


def _opcoes(pares):
    return [{'valor': str(k), 'rotulo': str(r)} for k, r in pares]


def _extras(extras):
    return [{'nome': c['nome'], 'rotulo': c.get('rot', ''), 'tipo': c['tipo'], 'valor': str(c.get('valor') or ''),
             'opcoes': _opcoes(c.get('opcoes') or [])} for c in extras or []]


def _do_get(request):
    """Os filtros da tela, sem nada que o app use só para ele."""
    return {k: v for k, v in request.query_params.items()}


# ── Endpoints ─────────────────────────────────────────────────────────────────

@rota(['GET'], chave='modulo.ver')
def meu_resultado(request):
    """O resumo da abertura de /vendas/ (``vendas.meu_resultado.resumo``). ``resumo`` nulo = não montou agora."""
    from vendas import meu_resultado as mr
    r = mr.resumo(request.user, timezone.localdate())
    if r is None:
        return Response({'resumo': None})
    return Response({'resumo': {**em_json({k: v for k, v in r.items() if k != 'blocos'}),
                                'blocos': blocos_json(request, r['blocos'])}})


@rota(['GET'], chave='modulo.ver')
def resultado(request):
    """/vendas/resultado/ — GET ?data=&loja=&cn=&pilar=. Loja ou CN fora do recorte da pessoa são ignorados."""
    from vendas import views_painel
    c = contexto_da_tela(views_painel.resultado, _pedido_web(request, **_do_get(request)))
    return Response({
        'titulo': c['titulo'], 'papel': c['papel'], 'recorte': c['recorte'], 'data': c['ref'].isoformat(),
        'hoje': c['hoje'].isoformat(), 'tem_meta': c['tem_meta'], 'mes': c['mes_nome'],
        'filtro': {'loja': c['f']['loja'] or '', 'cn': str(c['f']['cn'] or ''), 'pilar': c['f']['pilar']},
        'opcoes': {'loja': _opcoes(c['op_loja']), 'cn': _opcoes(c['op_cn']), 'pilar': _opcoes(c['op_pilar'])},
        'blocos': blocos_json(request, c['blocos']),
    })


@rota(['GET'], painel=True)
def painel(request, pagina='home'):
    """/vendas/painel/[<pagina>/] — GET ?data= (ou de=&ate=) &coord=&loja=&cn=&pilar=&visao=&ver=&periodo=&classe= (e os extras)."""
    from vendas import painel as pn
    from vendas import views_painel
    if pagina not in pn.PAGINA_FN:
        raise Http404
    c = contexto_da_tela(views_painel.painel, _pedido_web(request, **_do_get(request)), pagina)
    filtros = c['filtros']
    opcoes = {
        'coord': _opcoes((x, x) for x in c['op_coord']), 'loja': _opcoes(c['op_loja']), 'cn': _opcoes(c['op_cn']),
        'pilar': _opcoes(c['op_pilar']), 'periodo': _opcoes([('3', '3 meses'), ('6', '6 meses'), ('12', '12 meses')]),
        'classe': _opcoes([('elegiveis', 'Elegíveis'), ('nao', 'Não elegíveis')]),
    }
    return Response({
        'pagina': c['pagina'], 'titulo': c['titulo'], 'descricao': c['descricao'] or '', 'recorte': c['recorte'],
        'data': c['ref'].isoformat(), 'hoje': c['hoje'].isoformat(), 'mes': c['mes_nome'], 'tem_meta': c['tem_meta'],
        'visoes': [{'valor': x['k'], 'rotulo': x['rot'], 'ativo': x['ativo']} for x in c['visoes']],
        'vers': [{'valor': x['k'], 'rotulo': x['rot'], 'ativo': x['ativo']} for x in c['vers']],
        'filtros': list(filtros), 'filtro': {k: str(v or '') for k, v in c['f'].items()},
        'opcoes': {k: v for k, v in opcoes.items() if k in filtros},
        'extras': _extras(c['extras']),
        'blocos': blocos_json(request, c['blocos']),
    })


@rota(['GET'], painel=True)
def parciais(request, pagina='indicadores'):
    """/vendas/parciais/[<pagina>/] — GET ?data=&escopo=(rede|c:…|g:…|l:…)&pilar=&aba= (e os extras da página).

    O recorte é o do cargo da pessoa: o que vier de fora dele no endereço não vale."""
    from vendas import parciais as pc
    from vendas import views_painel
    if pagina != 'indicadores' and pagina not in pc.PAGINA_FN:
        raise Http404
    c = contexto_da_tela(views_painel.parciais, _pedido_web(request, **_do_get(request)), pagina)
    # quem não vê a rede: o nome do recorte dele no lugar do "Rede toda" do botão de filtros do app
    op_loja = c['op_loja'] if c['da_rede'] else [('rede', c['todo']), *c['op_loja']]
    return Response({
        'pagina': c['pagina'], 'descricao': c['descricao'], 'recorte': c['recorte'], 'data': c['ref'].isoformat(),
        'hoje': c['hoje'].isoformat(), 'paginas': _paginas(c['paginas']),
        'abas': [{'valor': a['k'], 'rotulo': a['rot'], 'ativo': a['ativo']} for a in c['abas']], 'aba': c['aba_atual'],
        'filtro': {'escopo': c['escopo'], 'pilar': c['pilar']}, 'mostra_pilar': c['mostra_pilar'],
        'opcoes': {'coord': _opcoes(c['op_coord']), 'gerente': _opcoes(c['op_ger']), 'loja': _opcoes(op_loja),
                   'pilar': _opcoes(c['op_pilar'])},
        'extras': _extras(c['extras']),
        'blocos': blocos_json(request, c['blocos']),
    })


def _paginas(paginas):
    itens = paginas.items() if isinstance(paginas, dict) else paginas
    saida = []
    for item in itens:
        chave, resto = item[0], item[1]
        saida.append({'valor': str(chave), 'rotulo': str(resto[0] if isinstance(resto, (tuple, list)) else resto)})
    return saida


# ── Exportar PDF (o mesmo ?formato=pdf da web) ────────────────────────────────

TELAS_PDF = {'resultado': 'resultado', 'painel': 'painel', 'parciais': 'parciais'}   # a view da web de cada tela


def _pode_pdf(user, tela):
    return pode(user, 'modulo.ver') if tela == 'resultado' else pode_painel(user)


@rota(['GET'])
def pdf(request):
    """GET ?tela=resultado|painel|parciais&pagina=&<os filtros da tela> → {url, nome}: o PDF da página como está."""
    import json
    tela = request.query_params.get('tela') or ''
    if tela not in TELAS_PDF:
        return Response({'erro': 'Tela inválida.'}, status=status.HTTP_400_BAD_REQUEST)
    if not _pode_pdf(request.user, tela):
        erro = SEM_ACESSO if tela == 'resultado' else SEM_PAINEL
        return Response({'erro': erro}, status=status.HTTP_403_FORBIDDEN)
    pagina = re.sub(r'[^a-z0-9-]', '', request.query_params.get('pagina') or '')[:40]
    filtros = {k: v for k, v in request.query_params.items() if k not in ('tela', 'pagina', 'formato') and v}
    pedido = json.dumps({'t': tela, 'p': pagina, 'f': filtros}, sort_keys=True)
    return Response({'url': link(request, 'vendas_painel_pdf', pedido), 'nome': f'{tela}{"-" + pagina if pagina else ""}.pdf'})


@registrar('vendas_painel_pdf')
def _pdf_da_tela(user, obj_id):
    """Roda a view da web com ``formato=pdf`` para a pessoa do link (o gate da tela conferido de novo)."""
    import io
    import json

    from django.core.exceptions import PermissionDenied
    from django.test import RequestFactory

    from vendas import painel as pn
    from vendas import parciais as pc
    from vendas import views_painel

    pedido = json.loads(obj_id)
    tela, pagina, filtros = pedido['t'], pedido.get('p') or '', dict(pedido.get('f') or {})
    if tela not in TELAS_PDF or not _pode_pdf(user, tela):
        raise PermissionDenied
    req = RequestFactory().get(f'/vendas/{tela}/', {**filtros, 'formato': 'pdf'})
    req.user = user
    view = inspect.unwrap(getattr(views_painel, TELAS_PDF[tela]))
    if tela == 'resultado':
        resposta = view(req)
    elif tela == 'painel':
        if pagina and pagina not in pn.PAGINA_FN:
            raise PermissionDenied
        resposta = view(req, pagina or 'home')
    else:
        if pagina and pagina != 'indicadores' and pagina not in pc.PAGINA_FN:
            raise PermissionDenied
        resposta = view(req, pagina or 'indicadores')
    if getattr(resposta, 'status_code', 0) != 200 or 'pdf' not in (resposta.get('Content-Type') or ''):
        raise PermissionDenied
    nome = 'painel.pdf'
    disposicao = resposta.get('Content-Disposition') or ''
    if 'filename=' in disposicao:
        nome = disposicao.split('filename=', 1)[1].strip('"; ') or nome
    return io.BytesIO(resposta.content), nome, 'application/pdf'
