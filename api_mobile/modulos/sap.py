"""Visão SAP no app (/api/mobile/v1/m/sap/): o /sap/ do portal no celular.

Quem entra (auditoria_sap/permissions.py — as funções da web, chamadas daqui):
- Módulo e Estoque: ``pode_ver_estoque`` (todo mundo logado; é por ele que todos caem na Visão SAP).
- Auditoria, painel, detalhe e marcar: ``pode_ver`` (o ``so_auditoria`` da web: SUPERADMIN e quem foi
  liberado em ``sap``/``sap.gestor``). Cada endpoint confere de novo, não só a porta do módulo.
- Atualizar do SAP: ``e_gestor``. Acessos, gestores e leitura automática: ``pode_escolher_gestores``.
- Estoque LP: ``pode_ver_estoque_lp`` (sap_estoque.py).

De onde vêm os dados:
- Lista: ``ler_filtros``/``filtrar``/``ordenar``/``_resumo``/``_contexto_comum`` de auditoria_sap/views.py,
  sobre o espelho no Postgres. O resumo e os filtros só vão na 1ª página.
- Painel e gestores: a PRÓPRIA view da web, lida pelo contexto que ela entregaria ao template
  (``contexto_da_tela``) — nenhuma conta reescrita.
- Marcar, atualizar e salvar gestores: as views da web, com as mesmas travas, log e avisos.

Estoque (panorama, abas, gavetas, LP, histórico de vouchers, planilhas): sap_estoque.py.
Visão Renova: já mora em /m/renova/sap/ (renova_sap.py); aqui só o atalho.
Automação SAP (instalador, chave do app, ponte) é do computador: abre no portal. A chave não sai pela API.
"""
import inspect
import json
from types import FunctionType

from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.http import QueryDict
from django.urls import include, path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from auditoria_sap import views as web
from auditoria_sap.permissions import (e_gestor, nome_da_loja, pode_escolher_gestores, pode_ver, pode_ver_estoque,
                                       pode_ver_estoque_lp)

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import permissao

COR = '#0284C7'

MODULO = {'rotulo': 'Visão SAP', 'descricao': 'Estoque da rede e auditoria SAP × Vivo GO',
          'icone': 'cube-outline', 'cor': COR, 'pode_entrar': pode_ver_estoque}

AUTH = [TokenMobileAuthentication]
PERM = [permissao('sap')]
CAMINHO_AUTOMACAO = '/sap/automacao/'


# ── Apoio ─────────────────────────────────────────────────────────────────────

def exige_auditoria(user):
    if not pode_ver(user):
        raise PermissionDenied('Auditoria, painel e Visão Renova são liberados pelo SUPERADMIN '
                               '(Visão SAP → Acessos e gestores).')


def num(valor):
    return None if valor is None else float(valor)


def nome(user):
    return (getattr(user, 'full_name', '') or user.get_username()) if user else None


class _Contexto(Exception):
    """Carrega o contexto da tela para fora da view."""

    def __init__(self, contexto):
        super().__init__()
        self.contexto = contexto


def contexto_da_tela(view, request):
    """O contexto que a view da web entregaria ao template, sem desenhar o HTML.

    Roda o próprio código da view (sem os decoradores de tela: quem chama já conferiu o acesso) com o
    ``render`` trocado só nesta cópia — o módulo da web fica intacto, então vale com várias threads.
    """
    def entregar(_request, _template, contexto=None, *_a, **_k):
        raise _Contexto(contexto or {})

    original = inspect.unwrap(view)
    copia = FunctionType(original.__code__, {**original.__globals__, 'render': entregar}, original.__name__,
                         original.__defaults__, original.__closure__)
    try:
        copia(request._request)
    except _Contexto as pronto:
        return pronto.contexto
    raise RuntimeError(f'{original.__name__} não desenhou a tela')


def na_web(request, view, campos, *args):
    """Roda a view da web (POST) com ``campos`` ({campo: valor ou lista}); devolve (resposta, [(nível, texto)]).

    As mensagens ficam num armazenamento só desta chamada (não sobram para a próxima tela do portal).
    """
    req = request._request
    guardado = (req.POST, getattr(req, '_messages', None), req.META.get('HTTP_X_REQUESTED_WITH'))
    corpo = QueryDict(mutable=True)
    for chave, valor in campos.items():
        corpo.setlist(chave, [str(v) for v in (valor if isinstance(valor, (list, tuple)) else [valor])])
    req.POST, req._messages = corpo, CookieStorage(req)
    req.META['HTTP_X_REQUESTED_WITH'] = 'XMLHttpRequest'
    try:
        resposta = view(req, *args)
        return resposta, [(m.level_tag, str(m)) for m in get_messages(req)]
    finally:
        req.POST, mensagens, xhr = guardado
        if mensagens is None:
            del req._messages
        else:
            req._messages = mensagens
        if xhr is None:
            req.META.pop('HTTP_X_REQUESTED_WITH', None)
        else:
            req.META['HTTP_X_REQUESTED_WITH'] = xhr


def das_mensagens(mensagens, extra=None):
    erro = next((texto for nivel, texto in mensagens if nivel == 'error'), None)
    if erro:
        return Response({'erro': erro}, status=400)
    return Response({'mensagem': next((texto for _n, texto in mensagens), 'Pronto.'), **(extra or {})})


def _opcoes(pares):
    return [{'valor': chave, 'rotulo': rotulo} for chave, rotulo in pares]


def _leitura(ultima):
    if ultima is None:
        return None
    return {'quando': dados.iso(ultima.quando), 'por': nome(ultima.por) if ultima.por_id else None,
            'total': ultima.total, 'novas': ultima.novas, 'atualizadas': ultima.atualizadas,
            'sumiram': ultima.sumiram, 'segundos': round(ultima.segundos or 0), 'erro': ultima.erro or None}


def _loja(pdv):
    return nome_da_loja(pdv).title() or None


def linha_json(l, corte):
    """Uma linha da auditoria como no cartão da web (templates/auditoria_sap/lista.html)."""
    tipo = getattr(l, 'tipo_principal', '') or l.tipo_erro
    par = l.imei_errado or {}
    diferente = l.diferenca_explicita or l.situacao_valor or None
    if par:                                            # os dois seriais no texto que o app já mostra
        diferente = (f'Serial no Vivo GO: {par.get("serial_vivogo") or "—"} · no SAP: {par.get("serial_sap") or "—"}. '
                     f'Por que casou: {par.get("motivo")}.'
                     + (f' Confira qual é: também pode ser {par["duvida"]}.' if par.get('duvida') else ''))
    elif l.conferir_imei:
        diferente = f'{diferente or ""} Pode ser IMEI errado: {l.conferir_imei}'.strip()
    tambem = 'IMEI ERRADO' if par and tipo != 'IMEI ERRADO' else l.tipo_erro
    return {
        'id': l.pk,
        'data_venda': l.data_venda.isoformat() if l.data_venda else None,
        'loja': _loja(l.pdv),
        'tipo': tipo or None,
        # Sem NF vem na frente; no IMEI errado o tipo da view é só de onde a linha saiu.
        'tambem': tambem if tambem and tambem != tipo and tipo != 'IMEI ERRADO' else None,
        'status_nf': l.status_nf or None,
        'venda': l.id_venda or par.get('venda') or None,
        'nota': l.num_fat_sap or par.get('nota') or None,
        'cliente': l.nome_cliente or None,
        'produto': l.produto_vivogo or l.produto_sap or None,
        'diferente': diferente,
        'imei_errado': par or None,
        'conferir_imei': l.conferir_imei or par.get('duvida') or None,
        'forma_pagamento': l.forma_pagamento or None,
        'diferenca': num(l.diferenca_em_reais),
        'valor_sap': num(l.valor_sap),
        'valor_vivogo': num(l.valor_vivogo),
        'resolvida': l.resolvida,
        'ativa': l.ativa,
        # '' aberta · aguardando · pendente · corrigida (marcada e já fora do SAP)
        'estado': ('corrigida' if l.resolvida else '') if not l.ativa else l.estado_da_resolucao(corte),
        'quem': nome(l.resolvida_por) if l.resolvida_por_id else None,
        'quando': dados.iso(l.resolvida_em),
        'observacao': l.observacao or None,
    }


def _filtros_json(ctx):
    """Os seletores e as abas que a lista e o painel mostram iguais (``_contexto_comum``)."""
    f = ctx['filtros']
    return {
        'filtros': {**f, 'de': f['de'].isoformat() if f['de'] else None, 'ate': f['ate'].isoformat() if f['ate'] else None},
        'periodo': ctx['rotulo_periodo'],
        'grupos': [{'valor': g['chave'], 'rotulo': g['rotulo'], 'n': g['n'], 'vendas': g.get('vendas'),
                    'valor_vendas': num(g.get('valor'))} for g in ctx['grupos']],
        'total_grupos': ctx['total_grupos'],
        'meses': ([{'valor': m['chave'], 'rotulo': m['rotulo'] + (' (atual)' if m['atual'] else '')} for m in ctx['meses']]
                  + [{'valor': web.TODOS_OS_MESES, 'rotulo': 'Todos os meses'}]),
        'tipos': [{'valor': t, 'rotulo': t.title()} for t in ctx['tipos'] if t],
        'lojas': [{'valor': l, 'rotulo': l.title()} for l in ctx['lojas']],
        'situacoes': _opcoes(ctx['situacoes']),
        'presencas': _opcoes(ctx['presencas']),
        'ordens': _opcoes(ctx['ordens']),
        'comparacoes': [{'valor': c, 'rotulo': c.title()} for c, _campo in ctx['comparacoes']],
        'abertas_antes': ctx['abertas_antes'],
        # O app diz "ficaram de fora: o D-1 concilia"; desde 15/12/2026 o par aparece na aba IMEI errado.
        'serial_tirados': 0,
        'imei_outra_ponta': ctx['serial_tirados'],
        'limite_desprezivel': num(ctx['limite_desprezivel']),
        'ultima': _leitura(ctx['ultima']),
        'tem_espelho': ctx['tem_espelho'],
        'e_gestor': bool(ctx['e_gestor']),
    }


# ── Início ────────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def inicio(request):
    """As partes da Visão SAP que esta pessoa abre (as abas de templates/auditoria_sap/base_sap.html)."""
    user = request.user
    auditoria = bool(pode_ver(user))
    return Response({
        'auditoria': auditoria,
        'renova': auditoria,
        'automacao': auditoria,
        'e_gestor': bool(e_gestor(user)),
        'gestores': bool(pode_escolher_gestores(user)),
        'estoque_lp': bool(pode_ver_estoque_lp(user)),
        'ultima': _leitura(web.ultima_sincronizacao()) if auditoria else None,
        'caminho_automacao': CAMINHO_AUTOMACAO if auditoria else None,
    })


# ── Auditoria ─────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def auditoria(request):
    """Os mesmos filtros da URL da web (grupo, mes, de, ate, tipo, loja, situacao, presenca, comparacao,
    q, ordem) + ``pagina``. Abre na aba Serial, no mês atual, nas abertas."""
    from .renova import paginar

    exige_auditoria(request.user)
    req = request._request
    filtros = web.ler_filtros(req, grupo_padrao='serial')
    pdvs = web.pdvs_visiveis(request.user)
    qs = web.ordenar(web.filtrar(filtros, pdvs=pdvs), filtros['ordem'])
    # Desempate pelo id: a rolagem infinita não pode repetir nem pular linha da mesma venda.
    itens, meta = paginar(request, qs.order_by(*qs.query.order_by, 'id').select_related('resolvida_por'), web.POR_PAGINA)
    corte = web.inicio_da_ultima_leitura()
    saida = {'resultados': [linha_json(l, corte) for l in itens], **meta}
    if meta['pagina'] == 1:
        resumo = web._resumo(qs)
        saida.update(_filtros_json(web._contexto_comum(req, filtros, pdvs)))
        saida['resumo'] = {**resumo, 'em_risco': num(resumo['em_risco'])}
    return Response(saida)


def _linha(linha_id):
    from auditoria_sap.models import LinhaAuditoria, com_tipo_principal

    linha = com_tipo_principal(LinhaAuditoria.objects.filter(pk=linha_id)).select_related('resolvida_por').get()
    return linha_json(linha, web.inicio_da_ultima_leitura())


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def linha(request, linha_id):
    """A linha inteira como veio do SAP e o histórico de quem marcou (a view ``detalhe`` da web)."""
    exige_auditoria(request.user)
    ficha = json.loads(web.detalhe(request._request, linha_id).content)
    campos = [{'coluna': c['coluna'].replace('_', ' '),
               'valor': c['valor'] if c['valor'] is None or isinstance(c['valor'], str)
               else json.dumps(c['valor'], ensure_ascii=False)} for c in ficha['campos']]
    return Response({'linha': _linha(linha_id), 'campos': campos, 'historico': ficha['historico']})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def marcar(request, linha_id):
    """{resolvida: true|false, observacao?} pela view da web (histórico e aviso aos gestores juntos)."""
    exige_auditoria(request.user)
    if 'resolvida' not in request.data:
        return Response({'erro': 'Diga se a linha está resolvida ou reaberta.'}, status=400)
    resposta, _m = na_web(request, web.marcar, {'resolvida': str(request.data.get('resolvida')),
                                                'observacao': str(request.data.get('observacao') or '')[:2000]}, linha_id)
    feito = json.loads(resposta.content)
    return Response({'mensagem': 'Linha marcada como resolvida.' if feito['resolvida'] else 'Linha reaberta.',
                     'linha': _linha(linha_id)})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def atualizar(request):
    """"Atualizar do SAP" (~30 s): só gestor, pela view da web."""
    exige_auditoria(request.user)
    if not e_gestor(request.user):
        raise PermissionDenied('Só a administração atualiza a auditoria do SAP.')
    _r, mensagens = na_web(request, web.atualizar, {})
    return das_mensagens(mensagens, {'ultima': _leitura(web.ultima_sincronizacao())})


# ── Painel ────────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def painel(request):
    exige_auditoria(request.user)
    c = contexto_da_tela(web.painel, request)
    corte = c['corte']

    def linhas(chave):
        return [linha_json(l, corte) for l in c[chave]]

    return Response({
        **_filtros_json(c),
        'numeros': {**c['numeros'], 'valor_aberto': num(c['numeros']['valor_aberto'])},
        'por_loja': [{'loja': l['pdv'].title() or None, 'valor_filtro': l['pdv'], 'abertas': l['abertas'],
                      'aguardando': l['aguardando'], 'pendentes': l['pendentes'], 'total': l['total'],
                      'valor': num(l['valor'])} for l in c['por_loja']],
        'por_tipo': [{'tipo': t['tipo_principal'], 'abertas': t['abertas'], 'tratadas': t['tratadas'],
                      'valor': num(t['valor'])} for t in c['por_tipo']],
        'idade': c['idade'],
        'resolvidas': linhas('resolvidas'),
        'resolvidas_pendentes': linhas('resolvidas_pendentes'),
        'maiores': linhas('maiores'),
        'quem': [{'nome': f"{q['resolvida_por__first_name']} {q['resolvida_por__last_name']}".strip(), 'n': q['n'],
                  'corrigidas': q['corrigidas'], 'aguardando': q['aguardando'], 'pendentes': q['pendentes']}
                 for q in c['quem']],
        'ritmo': [{'dia': d['dia'].isoformat(), 'n': d['n']} for d in c['ritmo']],
        'ritmo_total': c['ritmo_total'],
        'leitura_atrasada': c['leitura_atrasada'],
        'ultima_ok': dados.iso(c['ultima_ok'].quando) if c['ultima_ok'] else None,
        'agenda': _agenda(c['agenda'], c['proxima']),
    })


def _agenda(agenda, proxima):
    return {'ativo': agenda.ativo, 'intervalo_horas': agenda.intervalo_horas, 'proxima': dados.iso(proxima)}


# ── Acessos e gestores ────────────────────────────────────────────────────────

def _gestores_json(request):
    c = contexto_da_tela(web.gestores, request)
    return {
        'agenda': _agenda(c['agenda'], c['proxima']),
        'pessoas': [{'id': p.pk, 'nome': nome(p), 'hierarquia': p.get_hierarchy_display(),
                     'setor': p.sector.name if p.sector_id else None,
                     'acesso': p.pk in c['com_acesso'], 'gestor': p.pk in c['atuais']} for p in c['pessoas']],
        'ultima': _leitura(c['ultima']),
    }


@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def gestores(request):
    """GET: a agenda da leitura e as pessoas com acesso/gestão.

    POST: ``{secao: 'agenda', ativo, intervalo_horas}`` ou ``{secao: 'acessos'|'gestores', pessoa, liberar}``.
    A web salva a lista inteira; aqui vai uma pessoa por vez e a lista atual é montada no servidor, para o
    celular com a tela velha não desfazer o que outro SUPERADMIN acabou de marcar.
    """
    from auditoria_sap.permissions import CHAVE_ACESSO, CHAVE_GESTOR
    from users.models import UserModuleAccess

    if not pode_escolher_gestores(request.user):
        raise PermissionDenied('Só o SUPERADMIN escolhe quem gere a Visão SAP.')
    if request.method == 'GET':
        return Response({**_gestores_json(request)})
    corpo = request.data
    secao = corpo.get('secao')
    if secao == 'agenda':
        campos = {'secao': 'agenda', 'intervalo_horas': str(corpo.get('intervalo_horas') or '')}
        if corpo.get('ativo') in (True, 'true', '1', 'on', 1):
            campos['ativo'] = 'on'
    elif secao in ('acessos', 'gestores'):
        pessoa = str(corpo.get('pessoa') or '')
        if not pessoa.isdigit() or not isinstance(corpo.get('liberar'), bool):
            return Response({'erro': 'Escolha a pessoa e se ela entra ou sai.'}, status=400)
        chave = CHAVE_ACESSO if secao == 'acessos' else CHAVE_GESTOR
        ids = set(UserModuleAccess.objects.filter(module_key=chave, user__is_active=True).values_list('user_id', flat=True))
        ids = ids | {int(pessoa)} if corpo['liberar'] else ids - {int(pessoa)}
        campos = {secao: sorted(ids)}
        if secao == 'acessos':
            campos['secao'] = 'acessos'
    else:
        return Response({'erro': 'Escolha o que salvar.'}, status=400)
    _r, mensagens = na_web(request, web.gestores, campos)
    request._request.method = 'GET'                    # a releitura abaixo é a tela, não outro envio
    return das_mensagens(mensagens, _gestores_json(request))


urlpatterns = [
    path('', inicio, name='m_sap'),
    path('auditoria/', auditoria, name='m_sap_auditoria'),
    path('painel/', painel, name='m_sap_painel'),
    path('atualizar/', atualizar, name='m_sap_atualizar'),
    path('linha/<int:linha_id>/', linha, name='m_sap_linha'),
    path('linha/<int:linha_id>/marcar/', marcar, name='m_sap_marcar'),
    path('gestores/', gestores, name='m_sap_gestores'),
    path('', include('api_mobile.modulos.sap_estoque')),
    path('', include('api_mobile.modulos.sap_vendas')),
]
