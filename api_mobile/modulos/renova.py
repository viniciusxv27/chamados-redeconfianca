"""Módulo Vini Renova no app (/api/mobile/v1/m/renova/): o /renova/ do portal no celular.

Regras de onde vieram (renova/):
- Entrada: o item do menu e a tela /renova/ abrem para ``pode_ver_modulo`` (renova/permissoes.py:104;
  renova/views.py ``inicio``). A Visão Renova do SAP (/sap/renova/) entra junto para quem a web
  libera (``auditoria_sap.permissions.pode_ver``, o ``so_auditoria`` de auditoria_sap/views.py:50).
- Lista e números: ``renova.views.filtrar_inicio`` — o mesmo recorte da tela (``renovas_visiveis``:
  SUPERADMIN, quem recebe e o financeiro veem todas; o gerente, as da loja; quem faz, as que fez).
- Detalhe: ``pode_ver`` (permissoes.py:115) e as mesmas condições dos botões da web
  (renova/views.py ``detalhe``: decidir, marcar chegada, reabrir chamado, nº da venda).
- Ações: as PRÓPRIAS views da web (aprovacao, recebimento, abrir_chamado_de_novo,
  informar_venda, excluir), chamadas com o HttpRequest desta chamada — mesmas travas, mesmos
  avisos (sino/push pelo notification_service) e as mesmas mensagens.
- Nova avaliação, tabela e passo a passo: renova_nova.py. Quadro de gestão: renova_gestao.py.
  Visão Renova do SAP: renova_sap.py.

Fica no portal (abre dentro do app): etiqueta e contrato para imprimir e a configuração do
SUPERADMIN (habilitados, financeiro, categoria, descontos, imagens, tabela de preços, contrato).
"""
from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.paginator import Paginator
from django.http import Http404, QueryDict
from django.urls import include, path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from renova import checklist
from renova import views as web
from renova.models import FotoRenova, Renova
from renova.permissoes import (configuracao, e_gerente, e_superadmin, pode_aprovar, pode_excluir, pode_fazer,
                               pode_receber, pode_ver, pode_ver_gestao, pode_ver_modulo, setor_recebedor)
from renova.servicos import gerentes_da_loja, resumo_da_avaliacao
from renova.validacao import NUMERO_VENDA_MAX

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

COR = '#7E22CE'


def ve_visao_sap(user):
    """A Visão Renova do SAP: o mesmo ``so_auditoria`` da web (auditoria_sap/views.py:50)."""
    from auditoria_sap.permissions import pode_ver as pode_ver_sap
    return bool(pode_ver_sap(user))


def pode_entrar(user):
    if not (user and user.is_authenticated and user.is_active):
        return False
    return bool(pode_ver_modulo(user) or ve_visao_sap(user))


MODULO = {'rotulo': 'Vini Renova', 'descricao': 'Avaliação de aparelho usado na troca',
          'icone': 'phone-portrait-outline', 'cor': COR, 'pode_entrar': pode_entrar}

AUTH = [TokenMobileAuthentication]
PERM = [permissao('renova')]
POR_PAGINA = web.POR_PAGINA                # 20, como a lista da web

RECEBIMENTO_FILTRO = [('AGUARDANDO', 'Aguardando chegada'), ('CHEGOU', 'Chegou'), ('NAO_CHEGOU', 'Não chegou')]


# ── Apoio ─────────────────────────────────────────────────────────────────────

def exige_renova(user, cfg=None):
    """As telas do /renova/ (fora a Visão SAP) pedem ``pode_ver_modulo``, como a web."""
    if not pode_ver_modulo(user, cfg):
        raise PermissionDenied('O Vini Renova não está liberado para você.')


def num(valor):
    return None if valor is None else float(valor)


def paginar(request, itens, por_pagina=POR_PAGINA):
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(itens, por_pagina)
    if numero > paginador.num_pages:
        return [], {'pagina': numero, 'total': paginador.count, 'tem_mais': False}
    pagina = paginador.page(numero)
    return list(pagina.object_list), {'pagina': numero, 'total': paginador.count, 'tem_mais': pagina.has_next()}


def nome(user):
    return (getattr(user, 'full_name', '') or user.get_username()) if user else None


def postar_na_web(request, view, campos, *args):
    """Chama a view do portal (POST) com o HttpRequest desta chamada e os ``campos`` no lugar do
    formulário. As mensagens (messages.*) que ela deixa vão para um armazenamento só desta
    chamada — não sobram para a próxima tela da web — e voltam junto: [(nível, texto)]."""
    req = request._request
    original_post = req.POST
    original_msgs = getattr(req, '_messages', None)
    corpo = QueryDict(mutable=True)
    for chave, valor in campos.items():
        corpo[chave] = '' if valor is None else str(valor)
    req.POST = corpo
    req._messages = CookieStorage(req)
    try:
        resposta = view(req, *args)
        mensagens = [(m.level_tag, str(m)) for m in get_messages(req)]
    finally:
        req.POST = original_post
        if original_msgs is None:
            del req._messages
        else:
            req._messages = original_msgs
    return resposta, mensagens


def resposta_das_mensagens(mensagens, extra=None, padrao='Pronto.'):
    """Erro da view vira 400 com o texto dela; o resto vira 200 com a mensagem (sucesso/aviso/info)."""
    erro = next((texto for nivel, texto in mensagens if nivel == 'error'), None)
    if erro:
        return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
    texto = next((texto for nivel, texto in mensagens if nivel in ('success', 'warning', 'info')), padrao)
    aviso = next((t for nivel, t in mensagens if nivel == 'warning'), None)
    return Response({'mensagem': texto, 'aviso': aviso, **(extra or {})})


def _situacao(r):
    codigo, rotulo = r.situacao
    return {'codigo': codigo, 'rotulo': rotulo}


def _chamado(r):
    if not r.chamado_id:
        return None
    chamado = r.chamado
    return {'id': r.chamado_id, 'status': getattr(chamado, 'status', None),
            'status_nome': chamado.get_status_display() if chamado else None}


def resumo(r, pode_aprovar_esta=False):
    return {
        'id': r.pk,
        'codigo': r.codigo,
        'aparelho': r.aparelho,
        'cor': r.cor or None,
        'imei1': r.imei1,
        'loja': r.loja.name if r.loja_id and r.loja else None,
        'vendedor': r.vendedor_nome,
        'criado_em': dados.iso(r.criado_em),
        'data_avaliacao': r.data_avaliacao.isoformat() if r.data_avaliacao else None,
        'padrao': r.padrao or None,
        'valor': num(r.valor_estimado),
        'situacao': _situacao(r),
        'aprovacao': r.aprovacao,
        'aprovacao_nome': r.get_aprovacao_display(),
        'recebimento': r.recebimento,
        'recebimento_nome': r.get_recebimento_display(),
        'numero_venda': r.numero_venda or None,
        'alertas': r.alertas,
        'chamado_id': r.chamado_id,
        'pode_aprovar': bool(pode_aprovar_esta),
    }


def _itens(lista):
    return [{'chave': chave, 'titulo': titulo, 'valor': valor, 'rotulo': rotulo, 'nota': nota or None}
            for chave, titulo, _descricao, _icone, valor, rotulo, nota in lista]


def detalhe_json(request, r, cfg):
    """O que a tela /renova/<id>/ mostra, com as ações que ela oferece para quem olha."""
    user = request.user
    tipos = dict(checklist.TIPOS_DE_FOTO)
    fotos = []
    for f in r.fotos_em_ordem():
        titulo = tipos.get(f.tipo, f.tipo) + (f' {f.ordem}' if f.tipo == checklist.FOTO_AVARIA else '')
        fotos.append({'id': f.pk, 'tipo': f.tipo, 'titulo': titulo, 'url': link(request, 'renova_foto', f.pk)})
    setor = setor_recebedor(cfg)
    # As condições dos botões da tela (renova/views.py ``detalhe``).
    acoes = {
        'decidir': bool(r.aguardando_aprovacao and pode_aprovar(user, r)),
        'marcar_chegada': bool(r.aprovada and pode_receber(user, cfg)),
        'reabrir_chamado': bool(r.aprovada and r.chamado_id is None
                                and (r.criado_por_id == user.pk or e_superadmin(user) or pode_aprovar(user, r))),
        'editar_venda': bool(web._pode_editar_venda(user, r)),
        'excluir': bool(pode_excluir(user)),
        'etiqueta': bool(r.pode_imprimir_etiqueta),
        'contrato': bool(r.tem_contrato),
    }
    return {
        **resumo(r, acoes['decidir']),
        'marca': r.marca_texto,
        'modelo': r.modelo,
        'armazenamento': r.armazenamento_texto,
        'imei2': r.imei2 or None,
        'padrao_nome': r.get_padrao_display() if r.padrao else None,
        'padrao_motivos': r.padrao_motivos or [],
        'saude_bateria': r.saude_bateria,
        'tabela': ({'modelo': r.preco_tabela.modelo, 'armazenamento': r.preco_tabela.armazenamento,
                    'valor_a': num(r.preco_tabela.valor_excelente)} if r.preco_tabela_id and r.preco_tabela else None),
        'itens_obrigatorios': [{'chave': chave, 'titulo': titulo, 'feito': feito}
                               for chave, titulo, _d, _i, feito in r.itens_obrigatorios_lista()],
        'funcionalidades': _itens(r.funcionalidades_lista()),
        'estetica': _itens(r.estetica_lista()),
        'observacoes': r.observacoes or None,
        'parecer': r.parecer,
        'parecer_nome': r.get_parecer_display(),
        'vendedor_cpf': r.vendedor_cpf_formatado or None,
        'criado_por': nome(r.criado_por),
        'aparelho_novo': r.aparelho_novo or None,
        'cliente_nome': r.cliente_nome or None,
        'cliente_cpf': r.cliente_cpf_mascarado or None,     # a tela de detalhe mostra mascarado
        'contrato_cidade': r.contrato_cidade or None,
        'chamado': _chamado(r),
        'aprovacao_por': nome(r.aprovacao_por),
        'aprovacao_em': dados.iso(r.aprovacao_em),
        'aprovacao_obs': r.aprovacao_obs or None,
        'recebido_por': nome(r.recebido_por),
        'recebido_em': dados.iso(r.recebido_em),
        'recebimento_obs': r.recebimento_obs or None,
        'gerentes': [nome(g) for g in gerentes_da_loja(r)] if r.aguardando_aprovacao else [],
        'setor_recebedor': setor.name if setor else None,
        'fotos': fotos,
        'acoes': acoes,
        'numero_venda_max': NUMERO_VENDA_MAX,
        'recebimentos': [{'valor': v, 'rotulo': rot} for v, rot in Renova.RECEBIMENTOS],
        'caminhos': {
            'web': f'/renova/{r.pk}/',
            'etiqueta': f'/renova/{r.pk}/etiqueta/',
            'contrato': f'/renova/{r.pk}/contrato/',
        },
        'consulta_imei_url': web.conteudo.CONSULTA_IMEI_URL,
    }


def _renova_visivel(request, cfg, pk):
    r = (Renova.objects.select_related('loja', 'criado_por', 'chamado', 'chamado__category', 'recebido_por',
                                       'aprovacao_por', 'preco_tabela')
         .filter(pk=pk).first())
    if r is None:
        # A excluída continua linkada no sino: a web explica (views.py ``_nao_abre``); aqui, 404 com o texto.
        raise Http404(f'A avaliação {Renova(pk=pk).codigo} não está no portal — pode ter sido excluída pelo SUPERADMIN.')
    if not pode_ver(request.user, r, cfg):
        raise PermissionDenied('Essa avaliação não está entre as que você pode ver.')
    return r


@registrar('renova_foto')
def _foto(user, obj_id):
    foto = FotoRenova.objects.select_related('renova').get(pk=int(obj_id))
    if not (pode_ver_modulo(user) and pode_ver(user, foto.renova)):
        raise PermissionError('sem acesso')
    return foto.arquivo, f'{foto.renova.codigo}-{foto.tipo}.jpg', 'image/jpeg'


# ── Início: acessos, números e lista ──────────────────────────────────────────

def acesso(user, cfg):
    from auditoria_sap.permissions import e_gestor as e_gestor_sap
    entra = pode_ver_modulo(user, cfg)
    receber = entra and pode_receber(user, cfg)
    gerente = entra and e_gerente(user)
    return {
        'renova': bool(entra),
        'fazer': bool(entra and pode_fazer(user, cfg)),
        'receber': bool(receber),
        'gerente': bool(gerente),
        'gestao': bool(entra and pode_ver_gestao(user, cfg)),
        'superadmin': bool(entra and e_superadmin(user)),
        'excluir': bool(entra and pode_excluir(user)),
        'visao_sap': ve_visao_sap(user),
        'visao_sap_gestor': bool(ve_visao_sap(user) and e_gestor_sap(user)),
        # Os números do menu (renova/views.py ``_contexto``).
        'aguardando_chegada': web._aguardando() if receber else 0,
        'a_aprovar_na_loja': (Renova.objects.filter(aprovacao=Renova.AGUARDANDO_GERENTE, loja_id=user.sector_id).count()
                              if gerente and user.sector_id else 0),
    }


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def inicio(request):
    """?q= &recebimento=AGUARDANDO|CHEGOU|NAO_CHEGOU &aprovacao= &loja=<id> &mes=AAAA-MM &pagina="""
    cfg = configuracao()
    user = request.user
    info = acesso(user, cfg)
    if not info['renova']:
        # Só a Visão Renova do SAP: o app abre direto nela.
        return Response({'acesso': info, 'resultados': [], 'pagina': 1, 'total': 0, 'tem_mais': False})
    filtros, _base, qs, kpis = web.filtrar_inicio(user, cfg, request.query_params)
    itens, meta = paginar(request, qs.order_by('-criado_em'))
    saida = {'resultados': [resumo(r, r.aguardando_aprovacao and pode_aprovar(user, r)) for r in itens], **meta}
    if meta['pagina'] == 1:
        lojas = []
        if info['receber'] or info['gestao']:
            from users.models import Sector
            lojas = [{'id': s.pk, 'nome': s.name}
                     for s in Sector.objects.filter(renovas__isnull=False).distinct().order_by('name')]
        saida.update({
            'acesso': info,
            'kpis': kpis,
            'filtros': filtros,
            'lojas': lojas,
            'opcoes': {
                'recebimento': [{'valor': v, 'rotulo': r} for v, r in RECEBIMENTO_FILTRO],
                'aprovacao': [{'valor': v, 'rotulo': r} for v, r in Renova.APROVACOES],
            },
            'sem_categoria': cfg.categoria_id is None or not cfg.categoria.is_active,
            'caminho_configuracao': '/renova/configuracao/' if info['superadmin'] else None,
        })
    return Response(saida)


# ── Detalhe e ações ───────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def detalhe(request, pk):
    cfg = configuracao()
    exige_renova(request.user, cfg)
    return Response(detalhe_json(request, _renova_visivel(request, cfg, pk), cfg))


def _depois(request, pk, mensagens, padrao):
    """Resposta da ação com a avaliação como ficou (se a pessoa ainda pode vê-la)."""
    cfg = configuracao()
    r = (Renova.objects.select_related('loja', 'criado_por', 'chamado', 'recebido_por', 'aprovacao_por',
                                       'preco_tabela').filter(pk=pk).first())
    extra = {'renova': detalhe_json(request, r, cfg) if r is not None and pode_ver(request.user, r, cfg) else None}
    return resposta_das_mensagens(mensagens, extra, padrao)


def _campo(request, chave):
    valor = request.data.get(chave) if hasattr(request.data, 'get') else None
    return '' if valor is None else str(valor)


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def aprovacao(request, pk):
    """{decisao: aprovar|reprovar, observacao} pela view da web (gerente da loja ou SUPERADMIN;
    reprovar pede o motivo; aprovar abre o chamado e avisa vendedor, financeiro e gerentes)."""
    cfg = configuracao()
    exige_renova(request.user, cfg)
    _renova_visivel(request, cfg, pk)
    _r, mensagens = postar_na_web(request, web.aprovacao, {'decisao': _campo(request, 'decisao'),
                                                           'observacao': _campo(request, 'observacao')}, pk)
    return _depois(request, pk, mensagens, 'Decisão registrada.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def recebimento(request, pk):
    """{situacao: PENDENTE|CHEGOU|NAO_CHEGOU, observacao} pela view da web (setor que recebe)."""
    cfg = configuracao()
    exige_renova(request.user, cfg)
    _renova_visivel(request, cfg, pk)
    _r, mensagens = postar_na_web(request, web.recebimento, {'situacao': _campo(request, 'situacao'),
                                                             'observacao': _campo(request, 'observacao')}, pk)
    return _depois(request, pk, mensagens, 'Recebimento marcado.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def abrir_chamado(request, pk):
    cfg = configuracao()
    exige_renova(request.user, cfg)
    _renova_visivel(request, cfg, pk)
    _r, mensagens = postar_na_web(request, web.abrir_chamado_de_novo, {}, pk)
    return _depois(request, pk, mensagens, 'Chamado aberto.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def venda(request, pk):
    """{numero_venda} pela view da web (quem fez, o gerente da loja ou o SUPERADMIN)."""
    cfg = configuracao()
    exige_renova(request.user, cfg)
    _renova_visivel(request, cfg, pk)
    _r, mensagens = postar_na_web(request, web.informar_venda, {'numero_venda': _campo(request, 'numero_venda')}, pk)
    return _depois(request, pk, mensagens, 'Nº da venda salvo.')


@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def excluir(request, pk):
    """GET: o que some junto (nunca exclui). POST {confirmacao: "RN-000123"}: exclui pela view da web
    (só o SUPERADMIN; o chamado fica, com a exclusão anotada no histórico dele)."""
    cfg = configuracao()
    exige_renova(request.user, cfg)
    if not pode_excluir(request.user):
        raise PermissionDenied('Só o SUPERADMIN exclui uma avaliação.')
    r = Renova.objects.select_related('loja', 'chamado').filter(pk=pk).first()
    if r is None:
        raise Http404(f'A avaliação {Renova(pk=pk).codigo} não está no portal — pode ter sido excluída.')
    if request.method == 'GET':
        return Response({'codigo': r.codigo, 'resumo': resumo_da_avaliacao(r), 'chamado_id': r.chamado_id,
                         'fotos': r.fotos.count(), 'tem_contrato': r.tem_contrato})
    _r, mensagens = postar_na_web(request, web.excluir, {'confirmacao': _campo(request, 'confirmacao')}, pk)
    excluida = not Renova.objects.filter(pk=pk).exists()
    resposta = resposta_das_mensagens(mensagens, {'excluida': excluida}, 'Avaliação excluída.')
    if not excluida and resposta.status_code == 200:
        return Response({'erro': 'Nada foi excluído.'}, status=status.HTTP_400_BAD_REQUEST)
    return resposta


urlpatterns = [
    path('', inicio, name='m_renova'),
    path('<int:pk>/', detalhe, name='m_renova_detalhe'),
    path('<int:pk>/aprovacao/', aprovacao, name='m_renova_aprovacao'),
    path('<int:pk>/recebimento/', recebimento, name='m_renova_recebimento'),
    path('<int:pk>/abrir-chamado/', abrir_chamado, name='m_renova_abrir_chamado'),
    path('<int:pk>/venda/', venda, name='m_renova_venda'),
    path('<int:pk>/excluir/', excluir, name='m_renova_excluir'),
]

from . import renova_gestao, renova_nova, renova_sap  # noqa: E402 — reaproveitam o apoio acima

urlpatterns += [
    path('', include(renova_nova.urlpatterns)),
    path('gestao/', include(renova_gestao.urlpatterns)),
    path('sap/', include(renova_sap.urlpatterns)),
]
