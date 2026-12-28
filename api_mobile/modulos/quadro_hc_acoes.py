"""Quadro de HC no app — as ações da web que faltavam (incluído por api_mobile/modulos/quadro_hc.py).

Tudo é a regra do portal, chamada daqui:

- Movimentações (simular, movimentar/agendar, aplicar, cancelar), observação, vagas (abrir/fechar),
  carteiras (salvar/excluir) e meta proporcional: a PRÓPRIA view de /quadro-hc/ é chamada
  (quadro_hc/views.py:96-189) com o corpo JSON montado aqui. O decorador ``_api`` dela
  (quadro_hc/views.py:27-43) faz a trava ``servicos.pode_gerenciar`` (papel Ver → 403 com a mesma
  frase), lê o JSON e devolve ``{erro}``. Movimentação com mudança de loja vira Solicitação de
  transferência no /acess dentro de ``servicos.registrar_movimentacao`` (quadro_hc/servicos.py:639,
  ``_transferencia_no_acess`` :654); cancelar recusa o pedido (servicos.cancelar, :675).
- Lista de agendadas e histórico: a mesma consulta da tela (quadro_hc/views.py:51-56), aberta a quem
  vê o quadro (``servicos.pode_acessar``).
- Acessos: só SUPERADMIN (quadro_hc/views.py:198, ``servicos.e_superadmin``); adicionar/salvar/remover
  como o POST da tela (quadro_hc/views.py:201-213).
- Importar a planilha: só ``servicos.pode_gerenciar`` (quadro_hc/views.py:247). Leitura, prévia e
  aplicar são ``quadro_hc.importacao`` (ler_entrada, montar_previa, aplicar_importacao); a planilha
  lida fica no cache pela MESMA chave e validade da web (views._chave_previa, PREVIA_DURA = 12 h). A web
  guarda o token na sessão; o app guarda o token e manda as lojas escolhidas a cada pedido. Aplicar
  apaga a prévia ANTES de gravar, como a web (quadro_hc/views.py:279-281): segundo toque não aplica 2x.
- Exportar .xlsx: a mesma planilha de quadro_hc/views.py:80-94 (``quadro_hc.exportar.montar_planilha``),
  quem vê o quadro (``pode_acessar``); sai por link assinado de 5 min (api_mobile/arquivos.py), que o
  app baixa e compartilha sem navegador.
"""
import io
import json
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import Http404, HttpRequest, QueryDict
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from quadro_hc import servicos
from quadro_hc.models import AcessoQuadroHC, Carteira, MovimentacaoHC, VagaHC
from users.models import Sector

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

User = get_user_model()


def _protecao(*metodos):
    def aplicar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('quadro_hc')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos or ['GET']))(funcao)
    return aplicar


def _erro(msg, codigo=400):
    return Response({'erro': msg}, status=codigo)


def _web():
    from quadro_hc import views as web
    return web


def _corpo(request):
    corpo = request.data if isinstance(request.data, dict) else {}
    return dict(corpo.items()) if hasattr(corpo, 'items') else {}


def _so_quem_gerencia(request):
    if not servicos.pode_gerenciar(request.user):
        # quadro_hc/views.py:33-34 — a mesma recusa (e a mesma frase) da web.
        return _erro('Seu acesso ao Quadro de HC é só para ver.', 403)
    return None


def _chamar_view(request, view, *args, corpo=None):
    """Roda a view JSON de /quadro-hc/ (decorador ``_api`` da web) com a pessoa do token.

    A view lê ``request.body`` e ``request.content_type``; a requisição do DRF já leu o corpo, então
    ela recebe uma requisição nova, só com o JSON montado aqui. Devolve a Response com o status e o
    conteúdo que a view deu.
    """
    dj = request._request
    nova = HttpRequest()
    nova.method = 'POST'
    nova.path = dj.path
    nova.path_info = dj.path_info
    nova.META = {**dj.META, 'REQUEST_METHOD': 'POST', 'CONTENT_TYPE': 'application/json'}
    nova.content_type = 'application/json'
    nova.content_params = {}
    nova._body = json.dumps(corpo or {}, default=str).encode('utf-8')
    nova.user = request.user
    if hasattr(dj, 'session'):
        nova.session = dj.session
    resposta = view(nova, *args)
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    if not isinstance(conteudo, dict):
        conteudo = {}
    return Response(conteudo, status=resposta.status_code)


def _pessoa_curta(u):
    return {'id': u.id, 'nome': servicos.nome_completo(u)} if u else None


def _movimentacao(m):
    return {
        'id': m.id, 'data': dados.iso(m.data), 'situacao': m.situacao, 'situacao_nome': m.get_situacao_display(),
        'resumo': m.resumo, 'observacao': m.observacao, 'lembrete': m.lembrete, 'desligar': m.desligar,
        'colaborador': _pessoa_curta(m.colaborador),
        'novo_setor': {'id': m.novo_setor_id, 'nome': m.novo_setor.name} if m.novo_setor_id else None,
        'novo_cargo': m.novo_cargo,
        'criado_por': servicos.nome_completo(m.criado_por) if m.criado_por else '',
        'criado_em': dados.iso(m.criado_em),
        'aplicado_por': servicos.nome_completo(m.aplicado_por) if m.aplicado_por else '',
        'aplicado_em': dados.iso(m.aplicado_em),
        'cancelado_por': servicos.nome_completo(m.cancelado_por) if m.cancelado_por else '',
        'cancelado_em': dados.iso(m.cancelado_em),
    }


# ---------------------------------------------------------------------------
# Movimentações
# ---------------------------------------------------------------------------
@_protecao()
def movimentacoes(request):
    """GET — agendadas (as "futuras" da tela) e o histórico (200 últimas), quadro_hc/views.py:52-56."""
    hoje = timezone.localdate()
    futuras = list(MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.AGENDADA)
                   .select_related('colaborador', 'criado_por', 'novo_setor', 'setor_origem').order_by('data', 'id'))
    historico = list(MovimentacaoHC.objects.filter(situacao__in=(MovimentacaoHC.APLICADA, MovimentacaoHC.CANCELADA))
                     .select_related('colaborador', 'aplicado_por', 'cancelado_por', 'criado_por', 'novo_setor')
                     .order_by('-criado_em')[:200])
    return Response({
        'hoje': dados.iso(hoje), 'pode_gerenciar': servicos.pode_gerenciar(request.user),
        'para_hoje': sum(1 for m in futuras if m.data <= hoje),
        'agendadas': [{**_movimentacao(m), 'atrasada': m.data <= hoje} for m in futuras],
        'historico': [_movimentacao(m) for m in historico],
    })


@_protecao()
def movimentacoes_opcoes(request):
    """GET — o que a gaveta "Movimentar" da tela oferece (quadro_hc/views.py:57-75: json_js)."""
    q = servicos.montar_quadro(timezone.localdate())
    pessoas = [{'id': p['id'], 'nome': p['nome'], 'cargo': p['cargo'], 'setor': p['setor_id'], 'loja': b['setor'].name}
               for c in q['carteiras'] for b in c['lojas'] for p in b['pessoas']]
    pessoas += [{'id': p['id'], 'nome': p['nome'], 'cargo': p['cargo'], 'setor': None, 'loja': ''} for p in q['sem_loja']]
    pessoas.sort(key=lambda p: servicos._norm(p['nome']))
    return Response({
        'hoje': dados.iso(timezone.localdate()),
        'pessoas': pessoas,
        'setores': [{'id': s.id, 'nome': s.name} for s in Sector.objects.order_by('name')],
        'cargos': servicos.cargos_disponiveis(),
        'lembrete_dias_antes': servicos.LEMBRETE_DIAS_ANTES,
    })


def _corpo_movimentacao(request):
    c = _corpo(request)
    return {chave: c.get(chave) for chave in ('colaborador', 'data', 'novo_setor', 'novo_cargo', 'novo_nome', 'desligar',
                                               'lembrete', 'observacao') if chave in c}


@_protecao('POST')
def simular(request):
    """POST — antes × depois e avisos, sem gravar (quadro_hc/views.py:96, servicos.simular)."""
    return _chamar_view(request, _web().simular, corpo=_corpo_movimentacao(request))


@_protecao('POST')
def movimentar(request):
    """POST — aplica hoje (ou data passada) ou agenda (quadro_hc/views.py:102, servicos.registrar_movimentacao)."""
    return _chamar_view(request, _web().movimentar, corpo=_corpo_movimentacao(request))


def _movimentacao_existe(pk):
    if not MovimentacaoHC.objects.filter(pk=pk).exists():
        # Na web o 404 do get_object_or_404 cai no "except Exception" do _api e vira 500; aqui é 404.
        raise Http404


@_protecao('POST')
def mov_aplicar(request, pk):
    """POST — aplica uma agendada no cadastro (quadro_hc/views.py:110, servicos.aplicar_agendada)."""
    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    _movimentacao_existe(pk)
    return _chamar_view(request, _web().mov_aplicar, pk)


@_protecao('POST')
def mov_cancelar(request, pk):
    """POST — cancela uma agendada (quadro_hc/views.py:117, servicos.cancelar: recusa o pedido no /acess)."""
    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    _movimentacao_existe(pk)
    return _chamar_view(request, _web().mov_cancelar, pk)


# ---------------------------------------------------------------------------
# Observação, vagas, meta proporcional
# ---------------------------------------------------------------------------
@_protecao('POST')
def observacao(request):
    """POST {colaborador, texto} — quadro_hc/views.py:124 (texto vazio apaga a observação)."""
    c = _corpo(request)
    return _chamar_view(request, _web().observacao, corpo={'colaborador': c.get('colaborador'), 'texto': c.get('texto') or ''})


@_protecao('POST')
def vaga_abrir(request):
    """POST {setor, cargo, observacao} — quadro_hc/views.py:135."""
    c = _corpo(request)
    return _chamar_view(request, _web().vaga_abrir,
                        corpo={'setor': c.get('setor'), 'cargo': c.get('cargo') or '', 'observacao': c.get('observacao') or ''})


@_protecao('POST')
def vaga_fechar(request, pk):
    """POST — quadro_hc/views.py:146 (só vaga aberta)."""
    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    if not VagaHC.objects.filter(pk=pk, fechada_em__isnull=True).exists():
        raise Http404
    return _chamar_view(request, _web().vaga_fechar, pk)


@_protecao('POST')
def meta(request):
    """POST {colaborador, percentual: 100|80|60 | modo: PROPORCIONAL|SEM_META, dias_uteis, dias_uteis_mes}
    — quadro_hc/views.py:190 (servicos.salvar_meta_proporcional). Devolve escolha, fator, rótulo e os DU."""
    c = _corpo(request)
    corpo = {chave: c.get(chave) for chave in ('colaborador', 'percentual', 'modo', 'dias_uteis', 'dias_uteis_mes')
             if c.get(chave) not in (None, '')}
    return _chamar_view(request, _web().meta_proporcional, corpo=corpo)


@_protecao('POST')
def meta_do_mes(request):
    """POST {setor, colaborador, pilar, meta, competencia?} — a meta de um consultor num pilar, editada à mão
    (quadro_hc/views.py:200, metas_mes.salvar): só a do mês, com a competência fechada; meta vazia tira a meta
    da pessoa no pilar; grava no histórico do Gerenciamento de metas e sincroniza o mês no Power BI."""
    c = _corpo(request)
    corpo = {chave: c.get(chave) for chave in ('setor', 'colaborador', 'pilar', 'meta', 'competencia') if chave in c}
    return _chamar_view(request, _web().meta_do_mes, corpo=corpo)


# ---------------------------------------------------------------------------
# Carteiras
# ---------------------------------------------------------------------------
@_protecao()
def carteiras(request):
    """GET — as carteiras da aba Carteiras (quadro_hc/views.py:71-73) e quem pode ser coordenador."""
    lista = Carteira.objects.prefetch_related('lojas').select_related('coordenador')
    dono = {}
    for c in lista:
        for s in c.lojas.all():
            dono[s.id] = c.id
    return Response({
        'pode_gerenciar': servicos.pode_gerenciar(request.user),
        'carteiras': [{'id': c.id, 'nome': c.nome, 'ordem': c.ordem, 'coordenacao': c.coordenacao,
                       'coordenador': c.coordenador_id, 'coordenador_nome': c.coordenador_nome,
                       'lojas': [{'id': s.id, 'nome': s.name} for s in sorted(c.lojas.all(), key=lambda s: s.name)]}
                      for c in lista],
        'coordenadores': [{'id': u.id, 'nome': servicos.nome_completo(u), 'cargo': u.job_title or ''}
                          for u in User.objects.filter(is_active=True, job_title__icontains='COORDENADOR')
                          .order_by('first_name')],
        'lojas': [{'id': s.id, 'nome': s.name, 'carteira': dono.get(s.id)} for s in Sector.objects.order_by('name')],
    })


@_protecao('POST')
def carteira_salvar(request):
    """POST {id?, nome, coordenador, coordenador_nome, ordem, lojas: [ids]} — quadro_hc/views.py:155 (servicos.salvar_carteira)."""
    c = _corpo(request)
    if c.get('id') and not Carteira.objects.filter(pk=c.get('id')).exists():
        raise Http404
    corpo = {chave: c.get(chave) for chave in ('id', 'nome', 'coordenador', 'coordenador_nome', 'ordem', 'lojas')}
    return _chamar_view(request, _web().carteira_salvar, corpo=corpo)


@_protecao('POST')
def carteira_excluir(request, pk):
    """POST — quadro_hc/views.py:161 (as lojas voltam para "sem carteira")."""
    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    if not Carteira.objects.filter(pk=pk).exists():
        raise Http404
    return _chamar_view(request, _web().carteira_excluir, pk)


# ---------------------------------------------------------------------------
# Acessos (só SUPERADMIN)
# ---------------------------------------------------------------------------
def _so_superadmin(request):
    if not servicos.e_superadmin(request.user):
        # quadro_hc/views.py:198-200
        return _erro('Só o SUPERADMIN libera o Quadro de HC.', 403)
    return None


def _lista_acessos():
    lista = list(AcessoQuadroHC.objects.select_related('user', 'user__sector', 'liberado_por')
                 .order_by('papel', 'user__first_name'))
    return {
        'papeis': [{'valor': v, 'rotulo': r} for v, r in AcessoQuadroHC.PAPEIS],
        'acessos': [{'id': a.id, 'papel': a.papel, 'papel_nome': a.get_papel_display(),
                     'pessoa': {'id': a.user_id, 'nome': servicos.nome_completo(a.user), 'cargo': a.user.job_title or '',
                                'setor': a.user.sector.name if a.user.sector_id else ''},
                     'liberado_por': servicos.nome_completo(a.liberado_por) if a.liberado_por else '',
                     'liberado_em': dados.iso(a.liberado_em)} for a in lista],
        'usuarios': [{'id': u.id, 'nome': servicos.nome_completo(u), 'cargo': u.job_title or '',
                      'setor': u.sector.name if u.sector_id else ''}
                     for u in User.objects.filter(is_active=True).exclude(pk__in=[a.user_id for a in lista])
                     .select_related('sector').order_by('first_name', 'last_name')],
    }


@_protecao('GET', 'POST')
def acessos(request):
    """GET — quem vê e quem gerencia; POST {acao: adicionar|salvar|remover, user, papel, acesso}.

    A mesma conta do POST de quadro_hc/views.py:201-213: pessoa ativa, papel fora da lista vira VER,
    ``update_or_create`` por pessoa com quem liberou; remover apaga a linha.
    """
    negado = _so_superadmin(request)
    if negado:
        return negado
    if request.method == 'POST':
        c = _corpo(request)
        acao = c.get('acao')
        if acao in ('adicionar', 'salvar'):
            papel = c.get('papel') if c.get('papel') in dict(AcessoQuadroHC.PAPEIS) else AcessoQuadroHC.VER
            alvo = User.objects.filter(pk=c.get('user') or 0, is_active=True).first()
            if alvo is None:
                return _erro('Escolha a pessoa.')
            a, _ = AcessoQuadroHC.objects.update_or_create(user=alvo, defaults={'papel': papel, 'liberado_por': request.user})
            msg = f'{alvo.get_full_name() or alvo.username}: {a.get_papel_display()}.'
        elif acao == 'remover':
            AcessoQuadroHC.objects.filter(pk=c.get('acesso') or 0).delete()
            msg = 'Acesso removido.'
        else:
            return _erro('Ação inválida.')
        return Response({'ok': True, 'msg': msg, **_lista_acessos()})
    return Response(_lista_acessos())


# ---------------------------------------------------------------------------
# Importar a planilha
# ---------------------------------------------------------------------------
def _setor(s):
    return {'id': s.id, 'nome': s.name} if s else None


def _txt(v):
    return '' if v is None else str(v)


def _previa_json(previa, token, lido_em=None):
    blocos = []
    for b in previa['blocos']:
        blocos.append({
            'i': b['i'], 'titulo': b['titulo'], 'setor': _setor(b['setor']), 'auto': _setor(b['auto']),
            'candidatos': [_setor(s) for s in b['candidatos']], 'escolha': b['escolha'], 'loja': b['loja'],
            'escritorio': bool(b['escritorio']), 'carteira': b['carteira'], 'itens': b['itens'],
            'total_pessoas': len(b['pessoas']),
            'pessoas': [{
                'n': p['n'], 'nome': p['nome'], 'cargo': p['cargo'], 'casada': bool(p['user']),
                'cadastro': p.get('cadastro', ''), 'como': p.get('como', ''),
                'cargo_cadastro': p.get('cargo_cadastro', ''), 'loja_cadastro': p.get('loja_cadastro', ''),
                'pendencia': p['pendencia'], 'avisos': p['avisos'],
                'campos': [{'chave': c['chave'], 'campo': c['campo'], 'rotulo': c['rotulo'],
                            'antes': _txt(c['antes']), 'depois': _txt(c['depois'])} for c in p['campos']],
                'mov': ({'chave': p['mov']['chave'], 'texto': p['mov']['texto'], 'marcado': p['mov']['marcado']}
                        if p['mov'] else None),
            } for p in b['com_algo']],
            'sem_mudanca': [p['nome'] for p in b['sem_mudanca']],
            'vagas': [{'n': v['n'], 'cargo_planilha': v['cargo_planilha'], 'cargo': v['cargo'],
                       'observacao': v['observacao'], 'chave': v['chave'], 'situacao': v['situacao']} for v in b['vagas']],
            'ausentes': b['ausentes'],
        })
    carteiras = [{
        'i': c['i'], 'titulo': c['titulo'], 'nome': c['nome'], 'existente': bool(c['existente']),
        'coord_antes': c['coord_antes'], 'coord_depois': c['coord_depois'], 'mudar_coord': c['mudar_coord'],
        'entrar': [{'nome': e['setor'].name, 'de': e['de']} for e in c['entrar']],
        'fora': [s.name for s in c['fora']], 'lojas': [s.name for s in c['lojas']], 'chave': c['chave'],
    } for c in previa['carteiras']]
    return {
        'token': token, 'origem': previa['origem'], 'lido_em': lido_em, 'totais': previa['totais'],
        'pendencias': previa['pendencias'], 'blocos': blocos, 'carteiras': carteiras,
        'setores': [_setor(s) for s in previa['setores']],
    }


def _escolhas(corpo):
    """{bloco: '' (automático) | '0' (sem loja) | id} — o mesmo dos selects setor_<i> da web."""
    bruto = corpo.get('escolhas') or {}
    if not isinstance(bruto, dict):
        return {}
    return {str(k): ('' if v in (None, '') else str(v)) for k, v in bruto.items()}


def _token_valido(token):
    return token if token and len(token) <= 64 and token.isalnum() else ''


@_protecao('POST')
def importar_ler(request):
    """POST multipart {arquivo} ou JSON {link} — lê a planilha (importacao.ler_entrada) e guarda no cache."""
    from quadro_hc import importacao

    negado = _so_quem_gerencia(request)  # quadro_hc/views.py:247
    if negado:
        return negado
    web = _web()
    link_planilha = str(request.data.get('link') or '').strip() if hasattr(request.data, 'get') else ''
    try:
        lidos = importacao.ler_entrada(arquivo=request.FILES.get('arquivo'), link=link_planilha)
    except servicos.ErroQuadro as e:
        return _erro(str(e))
    anterior = _token_valido(str(request.data.get('token_anterior') or '')) if hasattr(request.data, 'get') else ''
    if anterior:
        cache.delete(web._chave_previa(request.user, anterior))
    token = uuid.uuid4().hex
    cache.set(web._chave_previa(request.user, token), lidos, web.PREVIA_DURA)
    previa = importacao.montar_previa(lidos, {})
    return Response(_previa_json(previa, token, lidos.get('lido_em')))


def _dados_da_previa(request, token):
    token = _token_valido(token)
    return cache.get(_web()._chave_previa(request.user, token)) if token else None


PREVIA_EXPIRADA = ('Esta prévia não vale mais (foi aplicada, trocada ou passou de 12 horas). Leia a planilha de novo.')


@_protecao('POST')
def importar_previa(request, token):
    """POST {escolhas} — refaz a prévia com as lojas escolhidas (importacao.montar_previa). Nada é gravado."""
    from quadro_hc import importacao

    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    lidos = _dados_da_previa(request, token)
    if lidos is None:
        return _erro(PREVIA_EXPIRADA, 410)
    previa = importacao.montar_previa(lidos, _escolhas(_corpo(request)))
    return Response(_previa_json(previa, token, lidos.get('lido_em')))


@_protecao('POST')
def importar_aplicar(request, token):
    """POST {escolhas, itens: [chaves marcadas]} — grava só o marcado (importacao.aplicar_importacao)."""
    from quadro_hc import importacao

    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    lidos = _dados_da_previa(request, token)
    if lidos is None:
        return _erro(PREVIA_EXPIRADA, 410)
    corpo = _corpo(request)
    itens = corpo.get('itens') or []
    if not isinstance(itens, list):
        return _erro('Itens inválidos.')
    # Sai antes de aplicar: um segundo toque (ou reenvio) não aplica duas vezes (quadro_hc/views.py:279-281).
    cache.delete(_web()._chave_previa(request.user, token))
    ip = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip() or request.META.get('REMOTE_ADDR') or None
    resumo = importacao.aplicar_importacao(lidos, _escolhas(corpo), [str(i) for i in itens], request.user, ip=ip)
    return Response({
        'origem': lidos.get('origem', ''),
        **{k: resumo[k] for k in ('pessoas', 'campos', 'logs', 'observacoes', 'movimentacoes', 'vagas', 'carteiras',
                                  'linhas', 'erros', 'nao_marcados', 'pendencias')},
        'ausentes': [{'loja': loja, **a} for loja, a in resumo['ausentes']],
    })


@_protecao('POST')
def importar_descartar(request, token):
    """POST — joga fora a prévia (o "Descartar" da web, quadro_hc/views.py:263-267)."""
    negado = _so_quem_gerencia(request)
    if negado:
        return negado
    token = _token_valido(token)
    if token:
        cache.delete(_web()._chave_previa(request.user, token))
    return Response({'ok': True})


# ---------------------------------------------------------------------------
# Exportar .xlsx
# ---------------------------------------------------------------------------
FILTROS_EXPORTACAO = ('busca', 'loja', 'cargo', 'carteira', 'rapido', 'sem_gerente')


@registrar('quadro_hc_xlsx')
def _planilha(user, filtros):
    """O link assinado guarda os filtros; a permissão é conferida de novo com o dono do link."""
    from quadro_hc import exportar as exp

    if not servicos.pode_acessar(user):  # quadro_hc/views.py:87
        raise PermissionError
    conteudo, _contagem = exp.montar_planilha(servicos.montar_quadro(timezone.localdate()),
                                              exp.ler_filtros(QueryDict(filtros or '')), user)
    nome = f'quadro-hc-{timezone.localtime():%Y-%m-%d_%H%M}.xlsx'
    return io.BytesIO(conteudo), nome, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


@_protecao()
def exportar(request):
    """GET ?busca=&loja=&cargo=&carteira=&rapido=&sem_gerente=1 — link (5 min) do .xlsx com esses filtros."""
    q = QueryDict(mutable=True)
    for chave in FILTROS_EXPORTACAO:
        valor = str(request.query_params.get(chave) or '').strip()
        if valor:
            q[chave] = valor
    return Response({'url': link(request, 'quadro_hc_xlsx', q.urlencode()),
                     'nome': f'quadro-hc-{timezone.localtime():%Y-%m-%d_%H%M}.xlsx'})


urlpatterns = [
    path('movimentacoes/', movimentacoes, name='quadro_hc_movimentacoes'),
    path('movimentacoes/opcoes/', movimentacoes_opcoes, name='quadro_hc_mov_opcoes'),
    path('movimentacoes/simular/', simular, name='quadro_hc_simular'),
    path('movimentacoes/nova/', movimentar, name='quadro_hc_movimentar'),
    path('movimentacoes/<int:pk>/aplicar/', mov_aplicar, name='quadro_hc_mov_aplicar'),
    path('movimentacoes/<int:pk>/cancelar/', mov_cancelar, name='quadro_hc_mov_cancelar'),
    path('observacao/', observacao, name='quadro_hc_observacao'),
    path('vagas/', vaga_abrir, name='quadro_hc_vaga_abrir'),
    path('vagas/<int:pk>/fechar/', vaga_fechar, name='quadro_hc_vaga_fechar'),
    path('meta/', meta, name='quadro_hc_meta'),
    path('meta-do-mes/', meta_do_mes, name='quadro_hc_meta_do_mes'),
    path('carteiras/', carteiras, name='quadro_hc_carteiras'),
    path('carteiras/salvar/', carteira_salvar, name='quadro_hc_carteira_salvar'),
    path('carteiras/<int:pk>/excluir/', carteira_excluir, name='quadro_hc_carteira_excluir'),
    path('acessos/', acessos, name='quadro_hc_acessos'),
    path('importar/', importar_ler, name='quadro_hc_importar'),
    path('importar/<str:token>/previa/', importar_previa, name='quadro_hc_importar_previa'),
    path('importar/<str:token>/aplicar/', importar_aplicar, name='quadro_hc_importar_aplicar'),
    path('importar/<str:token>/descartar/', importar_descartar, name='quadro_hc_importar_descartar'),
    path('exportar/', exportar, name='quadro_hc_exportar'),
]
