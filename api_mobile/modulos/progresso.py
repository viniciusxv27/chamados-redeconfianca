"""Módulo Plano de Carreira no app — o /progresso/ (app Django ``carreira``) no celular.

As regras são as do portal, chamadas daqui:

- Entrada: ``carreira.regras.pode_ver_modulo`` — o mesmo gate do item do menu (``carreira/context_processors.py``)
  e da view ``jornada``: SUPERADMIN sempre; o comercial só depois que o SUPERADMIN libera
  (``ConfigCarreira.liberado``, nasce escondido).
- A jornada (``carreira/views.py`` ``jornada``): ``regras.avaliar`` (7 requisitos — tempo, resultado,
  satisfação, qualidade D-1, assiduidade do ponto, conduta e formação), ``guardar_retrato`` e
  ``pedir_promocao_se_concluiu`` (7/7 vira pedido aos SUPERADMIN), igual à web. SUPERADMIN fora do
  comercial cai no painel, como na web.
- Painel do SUPERADMIN (``views.painel``): liberar/esconder, pedidos em análise e decididos, consultores do
  Quadro de HC ("Consultor", ``views._comercial``) com o último retrato, trilhas da Formação e o
  "Atualizar agora" do resultado. A pessoa (``views.pessoa``): a jornada com os números do comitê, os
  lançamentos (última promoção, resultado, satisfação, correção de qualidade/assiduidade), advertências e
  pedidos. Toda mudança passa pela própria view do portal (``liberar``, ``trilhas``, ``atualizar_resultado``,
  ``pessoa_salvar``, ``advertencia``, ``decidir``) — mesmas validações e mensagens.
- O certificado é uma página para imprimir: abre o portal dentro do app.
"""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.http import Http404, QueryDict
from django.urls import path
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.response import Response

from ..autenticacao import TokenMobileAuthentication
from ..dados import iso
from . import permissao

User = get_user_model()


def pode_entrar(user):
    from carreira.regras import pode_ver_modulo
    return pode_ver_modulo(user)


MODULO = {'rotulo': 'Plano de Carreira', 'descricao': 'Seu caminho até Consultor Pleno',
          'icone': 'trending-up-outline', 'cor': '#7C3AED', 'pode_entrar': pode_entrar}


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser])(funcao)
        funcao = permission_classes([permissao('progresso')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST):
    return Response({'erro': mensagem}, status=codigo)


def _web():
    from carreira import views
    return views


def _superadmin(user):
    from carreira.regras import e_superadmin
    return e_superadmin(user)


def _so_superadmin(request):
    """A trava ``_so_superadmin`` das views do painel, em 403 para o app."""
    if _superadmin(request.user):
        return None
    return _erro('Só o SUPERADMIN mexe no Plano de Carreira.', status.HTTP_403_FORBIDDEN)


def _chamar_form(request, view, *args, post=None):
    """Roda a view de formulário do portal (POST → mensagem → redirect) com a pessoa do token."""
    dj = request._request
    dj.user = request.user
    dj.method = 'POST'
    corpo = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if isinstance(valor, (list, tuple)):
            corpo.setlist(chave, ['' if v is None else str(v) for v in valor])
        else:
            corpo[chave] = '' if valor is None else str(valor)
    dj.POST = corpo
    dj._files = MultiValueDict()
    resposta = view(dj, *args)
    return resposta, [(m.level_tag, str(m)) for m in messages.get_messages(dj)]


def _resultado(resposta, avisos, padrao_ok):
    erro = next((t for n, t in avisos if n == 'error'), None)
    if erro:
        return _erro(erro)
    if getattr(resposta, 'status_code', 200) >= 400:
        return _erro('Não foi possível concluir.', resposta.status_code)
    return Response({'ok': True, 'mensagem': next((t for n, t in avisos if n in ('success', 'info')), padrao_ok)})


def _dados(request):
    return request.data if hasattr(request.data, 'get') else {}


def _nome(user):
    if not user:
        return None
    return (getattr(user, 'full_name', '') or user.get_full_name() or user.get_username()).strip() or None


def _n(valor):
    if valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _data(valor):
    return valor.isoformat() if valor else None


# ── Formato ──────────────────────────────────────────────────────────────────

def _requisito(r):
    return {
        'chave': r['chave'], 'numero': r.get('numero'), 'titulo': r['titulo'], 'icone': r.get('icone'),
        'cor': r.get('cor'), 'situacao': r['situacao'], 'progresso': _n(r.get('progresso')) or 0,
        'progresso_pct': r.get('progresso_pct', 0), 'valor': r.get('valor') or '', 'dica': r.get('dica') or '',
        'como': r.get('como') or '', 'onde': r.get('onde') or '',
        'pilares': [{'nome': p.get('nome'), 'media': _n(p.get('media')), 'meses': p.get('meses'), 'ok': bool(p.get('ok'))}
                    for p in (r.get('pilares') or [])],
        'trilhas': [{'id': t.get('id'), 'nome': t.get('nome'), 'feita': bool(t.get('feita'))} for t in (r.get('trilhas') or [])],
    }


def _pedido(p):
    if p is None:
        return None
    return {'id': p.pk, 'situacao': p.situacao, 'situacao_nome': p.get_situacao_display(), 'criado_em': iso(p.criado_em),
            'decidido_em': iso(p.decidido_em), 'decidido_por': _nome(p.decidido_por) if p.decidido_por_id else None,
            'parecer': p.parecer or None,
            'requisitos': [{'chave': r.get('chave'), 'titulo': r.get('titulo'), 'valor': r.get('valor'),
                            'situacao': r.get('situacao')} for r in (p.requisitos or []) if isinstance(r, dict)]}


def _resumo_visual(dados):
    r = _web()._resumo_visual(dados)
    perto = r.get('mais_perto')
    return {'n_ok': r['n_ok'], 'n_falta': r['n_falta'], 'n_aguardando': r['n_aguardando'],
            'mais_perto': {'chave': perto['chave'], 'titulo': perto['titulo'], 'progresso_pct': perto.get('progresso_pct', 0)}
            if perto else None}


def _jornada(dados, pessoa, eu_mesmo):
    perfil = dados['perfil']
    certificado = '/progresso/certificado/' if eu_mesmo else f'/progresso/certificado/{pessoa.pk}/'
    return {
        'pessoa': {'id': pessoa.pk, 'nome': _nome(pessoa), 'primeiro_nome': (pessoa.first_name or '').title() or None,
                   'setor': pessoa.sector.name if getattr(pessoa, 'sector_id', None) else None,
                   'cargo': (getattr(pessoa, 'job_title', '') or 'Consultor').title()},
        'requisitos': [_requisito(r) for r in dados['requisitos']],
        'cumpridos': dados['cumpridos'], 'total': dados['total'], 'percentual': dados['percentual'],
        'faltam': dados['faltam'], 'xp': dados['xp'], 'xp_total': dados['xp_total'],
        'concluiu': dados['concluiu'], 'pleno': dados['pleno'],
        # O resumo do visual novo da jornada (carreira/views.py ``_resumo_visual``, 03/12/2026): quantos em cada
        # situação e o requisito em andamento mais perto de sair.
        'resumo': _resumo_visual(dados),
        'nivel': perfil.nivel, 'nivel_nome': perfil.get_nivel_display(), 'promovido_em': iso(perfil.promovido_em),
        'pedido': _pedido(dados['pedido']),
        # O certificado sai com tudo cumprido (views.certificado) — página de imprimir, aberta no portal.
        'certificado': certificado if (dados['concluiu'] or dados['pleno']) else None,
    }


# ── A jornada da pessoa ──────────────────────────────────────────────────────

@_api()
def jornada(request):
    """A tela /progresso/ (carreira/views.py ``jornada``): mesma conta, mesmo retrato, mesmo pedido."""
    from carreira import regras
    user = request.user
    superadmin = regras.e_superadmin(user)
    if superadmin and not regras.e_do_comercial(user):
        # Na web o SUPERADMIN fora do comercial vai direto para o painel.
        return Response({'modo': 'painel', 'e_superadmin': True})
    dados = regras.avaliar(user)
    regras.guardar_retrato(dados)
    novo = regras.pedir_promocao_se_concluiu(user, dados)
    return Response({'modo': 'jornada', 'e_superadmin': superadmin, 'novo_pedido': bool(novo),
                     **_jornada(dados, user, eu_mesmo=True)})


# ── Painel do SUPERADMIN ─────────────────────────────────────────────────────

@_api()
def painel(request):
    """O painel (carreira/views.py ``painel``)."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    from django.db.models import Max

    from carreira import regras
    from carreira.models import ConfigCarreira, PedidoPromocao, PerfilCarreira
    from knowledge_trails.models import KnowledgeTrail

    config = ConfigCarreira.atual()
    escolhidas = set(config.trilhas.values_list('pk', flat=True))
    usuarios = list(_web()._comercial())
    for p in usuarios:
        perfil = getattr(p, 'perfil_carreira', None)
        p.retrato = regras.retrato_atual(perfil.retrato if perfil else {})
    # A mesma ordem da web antes da visão ("perto de subir" são os 8 primeiros nela).
    usuarios.sort(key=lambda p: (-(p.retrato.get('cumpridos') or 0), (p.first_name or '').upper()))
    # A visão da equipe do painel novo (carreira/views.py ``_visao_da_equipe``, 03/12/2026): grupo de cada pessoa
    # (concluiu / perto = faltam até 2 / caminho / sem retrato), o que falta, quem está perto de subir e os gargalos.
    visao = _web()._visao_da_equipe(usuarios)
    pessoas = []
    for p in usuarios:
        perfil = getattr(p, 'perfil_carreira', None)
        retrato = p.retrato
        pessoas.append({'id': p.pk, 'nome': _nome(p), 'setor': p.sector.name if p.sector_id else None,
                        'nivel': perfil.get_nivel_display() if perfil else 'Consultor Jr',
                        'cumpridos': retrato.get('cumpridos'), 'total': retrato.get('total'),
                        'requisitos': [{'chave': k, 'situacao': v} for k, v in (retrato.get('requisitos') or {}).items()],
                        'grupo': p.grupo, 'pct': p.pct, 'faltando': [x['titulo'] for x in p.faltando]})
    pessoas.sort(key=lambda p: (-(p['cumpridos'] or 0), (p['nome'] or '').upper()))
    pedidos = PedidoPromocao.objects.filter(situacao=PedidoPromocao.ANALISE).select_related('user', 'user__sector')
    decididos = PedidoPromocao.objects.exclude(situacao=PedidoPromocao.ANALISE).select_related('user', 'decidido_por')[:15]
    # 08/12/2026 ("Calcule todos os usuários"): como a web, o painel dispara sozinho o cálculo de quem está sem
    # retrato ou com retrato de outro dia (numa thread; nunca em script de teste) e mostra o andamento.
    from carreira import retratos
    from core.utils import processo_de_teste
    if not processo_de_teste() and retratos.precisa_calcular(usuarios):
        retratos.calcular_em_segundo_plano()
    datas = [getattr(getattr(p, 'perfil_carreira', None), 'retrato_em', None) for p in usuarios]
    return Response({
        'calculo': retratos.andamento(),
        'calculado_em': iso(min(datas)) if datas and all(datas) else None,
        'liberado': config.liberado,
        'trilhas': [{'id': t.pk, 'nome': t.title, 'escolhida': t.pk in escolhidas} for t in KnowledgeTrail.objects.order_by('title')],
        'pedidos': [{**_pedido(p), 'pessoa_id': p.user_id, 'pessoa': _nome(p.user),
                     'setor': p.user.sector.name if p.user.sector_id else None} for p in pedidos],
        'decididos': [{**_pedido(p), 'pessoa_id': p.user_id, 'pessoa': _nome(p.user)} for p in decididos],
        'pessoas': pessoas,
        'visao': {
            'resumo': visao['resumo'],
            'gargalos': [{'titulo': g['titulo'], 'cor': g['cor'], 'ok': g['ok'], 'com': g['com'], 'pct': g['pct']}
                         for g in visao['gargalos']],
            'distribuicao': visao['distribuicao'],
            'perto_de_subir': [{'id': p.pk, 'nome': _nome(p), 'setor': p.sector.name if p.sector_id else None,
                                'pct': p.pct, 'faltando': [x['titulo'] for x in p.faltando]}
                               for p in visao['perto_de_subir']],
        },
        'resultado_em': iso(PerfilCarreira.objects.aggregate(m=Max('resultado_auto_em'))['m']),
    })


@_api(('POST',))
def calcular_todos(request):
    """"Calcular todos" do painel (carreira/views.py ``calcular_todos``): refaz a jornada de todos numa thread."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    from carreira import retratos
    disparou = retratos.calcular_em_segundo_plano()
    return Response({'mensagem': 'Calculando a jornada de todos os consultores.' if disparou
                     else 'O cálculo de todos já está rodando.', 'calculo': retratos.andamento()})


@_api()
def calculo_andamento(request):
    """{'rodando', 'feitos', 'total'} para o painel acompanhar o cálculo de todos."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    from carreira import retratos
    return Response(retratos.andamento())


@_api(('POST',))
def liberar(request):
    """Liberar/esconder do comercial (``views.liberar``). Corpo: {liberado: true|false}."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    liberado = _dados(request).get('liberado') in (True, 'true', '1', 1)
    resposta, avisos = _chamar_form(request, _web().liberar, post={'liberado': '1' if liberado else '0'})
    return _resultado(resposta, avisos, 'Pronto.')


@_api(('POST',))
def trilhas(request):
    """As trilhas que contam na Formação (``views.trilhas``). Corpo: {trilhas: [ids]}."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    ids = _dados(request).get('trilhas') or []
    if not isinstance(ids, list):
        ids = [ids]
    resposta, avisos = _chamar_form(request, _web().trilhas, post={'trilhas': [str(i) for i in ids if str(i).isdigit()]})
    return _resultado(resposta, avisos, 'Trilhas salvas.')


@_api(('POST',))
def atualizar_resultado(request):
    """Relê o comissionamento pós-contestação (``views.atualizar_resultado``: roda numa thread)."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    resposta, avisos = _chamar_form(request, _web().atualizar_resultado)
    return _resultado(resposta, avisos, 'Atualização pedida.')


def _alvo(user_id):
    alvo = User.objects.select_related('sector').filter(pk=user_id).first()
    if alvo is None:
        raise Http404
    return alvo


@_api()
def pessoa(request, user_id):
    """A jornada de alguém pelo SUPERADMIN (carreira/views.py ``pessoa``), com os lançamentos."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    from carreira import regras
    from carreira.models import PedidoPromocao
    from carreira.views import _advertencias_do_modulo

    alvo = _alvo(user_id)
    dados = regras.avaliar(alvo, para_superadmin=True)
    regras.guardar_retrato(dados)
    regras.pedir_promocao_se_concluiu(alvo, dados)
    perfil = dados['perfil']
    return Response({
        **_jornada(dados, alvo, eu_mesmo=False),
        'lancamentos': {
            'ultima_promocao': _data(perfil.ultima_promocao), 'admissao': _data(getattr(alvo, 'admission_date', None)),
            'resultado_media': _n(perfil.resultado_media), 'resultado_referencia': perfil.resultado_referencia or '',
            'satisfacao_nota': _n(perfil.satisfacao_nota), 'qualidade_manual': _n(perfil.qualidade_manual),
            'assiduidade_manual': _n(perfil.assiduidade_manual),
        },
        # Do módulo /advertencias/ (09/12/2026): é por elas que a Conduta é medida; registrar/apagar saiu daqui.
        'advertencias': [{'id': a.pk, 'data': _data(a.data_aplicacao), 'motivo': a.motivo_texto or None,
                          'status': a.get_status_display(), 'aplicada': a.aplicada, 'registrado_por': None}
                         for a in _advertencias_do_modulo(alvo)],
        'pedidos': [_pedido(p) for p in PedidoPromocao.objects.filter(user=alvo).select_related('decidido_por')],
    })


def _texto_numero(valor):
    """Número do app → texto que o formulário do portal lê (``views._decimal`` aceita vírgula e %)."""
    if valor is None:
        return ''
    if isinstance(valor, (int, float, Decimal)):
        return str(valor)
    return str(valor).strip()


@_api(('POST',))
def pessoa_salvar(request, user_id):
    """Lançar dados da jornada (``views.pessoa_salvar``): última promoção, resultado, satisfação e as correções
    de qualidade/assiduidade. Campo vazio = automático (como na web)."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    alvo = _alvo(user_id)
    d = _dados(request)
    post = {c: _texto_numero(d.get(c)) for c in ('ultima_promocao', 'resultado_media', 'resultado_referencia',
                                                  'satisfacao_nota', 'qualidade_manual', 'assiduidade_manual')}
    resposta, avisos = _chamar_form(request, _web().pessoa_salvar, alvo.pk, post=post)
    return _resultado(resposta, avisos, 'Dados da jornada salvos.')


@_api(('POST',))
def advertencia(request, user_id):
    """Registrar/apagar advertência saiu (09/12/2026): a Conduta é medida pelo módulo /advertencias/ e a view
    da web (``views.advertencia``) devolve o aviso; mantido para o app antigo receber a mensagem."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    alvo = _alvo(user_id)
    d = _dados(request)
    if d.get('apagar'):
        post = {'apagar': str(d.get('apagar'))}
        if not post['apagar'].isdigit():
            return _erro('Advertência não encontrada.')
    else:
        post = {'data': d.get('data') or '', 'motivo': d.get('motivo') or ''}
    resposta, avisos = _chamar_form(request, _web().advertencia, alvo.pk, post=post)
    return _resultado(resposta, avisos, 'Pronto.')


@_api(('POST',))
def decidir(request, pedido_id):
    """Promover ou "ainda não" (``views.decidir``). Corpo: {decisao: PROMOVIDO|NAO_AGORA, parecer}."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    d = _dados(request)
    resposta, avisos = _chamar_form(request, _web().decidir, pedido_id,
                                    post={'decisao': d.get('decisao') or '', 'parecer': d.get('parecer') or ''})
    return _resultado(resposta, avisos, 'Decisão registrada.')


urlpatterns = [
    path('', jornada, name='progresso_jornada'),
    path('painel/', painel, name='progresso_painel'),
    path('painel/liberar/', liberar, name='progresso_liberar'),
    path('painel/trilhas/', trilhas, name='progresso_trilhas'),
    path('painel/resultado/', atualizar_resultado, name='progresso_resultado'),
    path('painel/calcular/', calcular_todos, name='progresso_calcular_todos'),
    path('painel/calcular/andamento/', calculo_andamento, name='progresso_calculo_andamento'),
    path('pessoa/<int:user_id>/', pessoa, name='progresso_pessoa'),
    path('pessoa/<int:user_id>/salvar/', pessoa_salvar, name='progresso_pessoa_salvar'),
    path('pessoa/<int:user_id>/advertencia/', advertencia, name='progresso_advertencia'),
    path('pedido/<int:pedido_id>/decidir/', decidir, name='progresso_decidir'),
]
