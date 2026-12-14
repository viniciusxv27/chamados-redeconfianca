"""Rescisões no app (/rescisoes/ da web) — dados sensíveis do Departamento Pessoal.

O acesso é o de ``rescisoes/permissoes.py``, sem nada a mais: SUPERADMIN, DP, Gestor (só as lojas da alçada) e
Contas a Pagar (só do pagamento em diante, sem salário). Rescisão que a pessoa não vê na web é 404 aqui, e o
link assinado do documento confere tudo de novo (``visiveis``) com o dono do link.
- As etapas, os comentários e os documentos rodam a view ``acao`` da web; prazos e pessoas, a ``configuracoes``;
  a busca de colaborador, a ``colaboradores``.
- Lançar e editar usam os serviços da view (``ler_formulario`` + ``criar``/``editar``): na web, o erro deles
  redesenha a página inteira.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from rescisoes import permissoes as perm
from rescisoes import prazos, servicos
from rescisoes import views as web
from rescisoes.models import AcessoRescisoes, ConfigRescisoes, Documento, Evento, Rescisao, TipoDocumento
from users.models import Sector

from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .financeiro_apoio import chamar_web, corpo_da_web, dia, erro, iso, json_da_web, num, pessoa_nome, resposta_da_web

User = get_user_model()
R, T = Rescisao, TipoDocumento

MODULO = {'rotulo': 'Rescisões', 'descricao': 'Do DP à aprovação, ao pagamento e aos documentos finais',
          'icone': 'document-lock-outline', 'cor': '#E11D48', 'pode_entrar': perm.pode_ver_modulo}
LIMITE_LISTA = 300


def api(metodos=('GET',)):
    """Endpoint do módulo: token do app, sem bloqueio do portal e com papel nas Rescisões."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('rescisoes')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _opcoes(escolhas):
    return [{'valor': v, 'rotulo': r} for v, r in escolhas]


def _filiais(qs=None):
    return [{'id': s.pk, 'nome': s.name} for s in (qs if qs is not None else Sector.objects.all()).order_by('name')]


def _acesso(user):
    return {'papel': perm.papel(user), 'superadmin': perm.e_superadmin(user), 'dp': perm.e_dp(user),
            'gestor': perm.e_gestor(user), 'contas_pagar': perm.e_contas_pagar(user),
            've_salario': perm.ve_salario(user), 'pode_configurar': perm.pode_configurar(user)}


def _rescisao(request, pk):
    """A rescisão, se a pessoa a vê na web (``views._rescisao``); senão 404."""
    return web._rescisao(request, pk)


def _so_dp(request):
    if not perm.e_dp(request.user):
        raise Http404


# ── Documento (link assinado) ────────────────────────────────────────────────
@registrar('rescisoes_documento')
def _documento(user, obj_id):
    """``<rescisão>:<documento>`` — a conferência de ``views.documento``, com a pessoa do link."""
    pk, doc_pk = (int(x) for x in str(obj_id).split(':'))
    if not perm.pode_ver_modulo(user):
        raise PermissionError
    r = perm.visiveis(user).get(pk=pk)
    doc = Documento.objects.get(pk=doc_pk, rescisao=r)
    return doc.arquivo, doc.nome_original or 'documento', doc.content_type or None


# ── Como cada coisa vai para o app ───────────────────────────────────────────
def _prazo(p):
    return p and {'chave': p.chave, 'rotulo': p.rotulo, 'data': dia(p.data), 'cumprido': p.cumprido,
                  'situacao': p.situacao, 'falta': p.falta, 'texto': p.texto_falta, 'base_legal': p.base_legal}


def _cartao(r):
    """O cartão do painel; ``r`` já anotada por ``views._anotar`` (calc, pend_com, pend_lista)."""
    return {
        'id': r.pk, 'nome': r.nome, 'filial': r.filial.name, 'motivo': r.get_motivo_display(),
        'desligamento': dia(r.data_desligamento), 'valor': num(r.valor_liquido), 'status': r.status,
        'status_nome': r.get_status_display(), 'aberta': r.aberta, 'pior': r.calc['pior'],
        'etapa': _prazo(r.calc['etapa']), 'pagamento': _prazo(r.calc['por_chave']['pagamento']),
        'esocial': _prazo(r.calc['por_chave']['esocial']), 'travando_com': r.pend_com, 'travando': r.pend_lista,
    }


def _texto_do_evento(e, ve_salario):
    """O Contas a Pagar não vê salário: o "Salário: X → Y" da edição também não vai para ele."""
    if ve_salario or e.acao != Evento.EDITOU:
        return e.texto
    rotulo = R._meta.get_field('salario').verbose_name
    return '\n'.join(f'{rotulo}: ***' if linha.startswith(f'{rotulo}:') else linha for linha in e.texto.split('\n'))


def _pode(u, r, aprovacoes):
    """Os botões de ``views.detalhe`` (quem decide de verdade é o serviço, na ação)."""
    com_dp = r.status in (R.RASCUNHO, R.DEVOLVIDA)
    aprovando = r.status == R.APROVACAO and perm.pode_aprovar(u, r)
    return {
        'editar': perm.e_dp(u) and com_dp, 'anexar': perm.e_dp(u) and r.aberta,
        'remover_doc': perm.e_dp(u) and r.status in R.COM_DP, 'enviar': perm.e_dp(u) and com_dp,
        'aprovar': aprovando and not any(e.autor_id == u.pk for e in aprovacoes),
        'devolver': aprovando or (r.status == R.PAGAMENTO and perm.e_contas_pagar(u)),
        'pagar': r.status == R.PAGAMENTO and perm.e_contas_pagar(u),
        'encerrar': perm.e_dp(u) and r.status == R.FINALIZACAO,
        'cancelar': perm.e_dp(u) and r.status in (R.RASCUNHO, R.DEVOLVIDA, R.APROVACAO, R.PAGAMENTO),
        'reabrir': perm.e_superadmin(u) and r.status in (R.ENCERRADA, R.CANCELADA),
    }


def _detalhe(request, r):
    u, cfg = request.user, ConfigRescisoes.atual()
    ve_salario = perm.ve_salario(u)
    calc = prazos.calcular(r, cfg, timezone.localdate())
    com, pend = servicos.pendencias(r, cfg)
    docs = list(r.documentos.filter(removido=False).select_related('enviado_por'))
    tem = {d.tipo for d in docs}
    aprovacoes = servicos.aprovacoes_da_rodada(r)
    rotulos = dict(R.STATUS)
    dados = {
        'cpf': r.cpf, 'cargo': r.cargo, 'admissao': dia(r.admissao), 'cnpj_filial': r.cnpj_filial,
        'empresa': r.empresa, 'data_aviso': dia(r.data_aviso), 'valor_liquido': num(r.valor_liquido),
        'forma': r.get_forma_pagamento_display(), 'dados_pagamento': r.dados_pagamento, 'pago_em': dia(r.pago_em),
        'valor_pago': num(r.valor_pago), 'pedido_acess': r.pedido_acess_id, 'observacao': r.observacao,
    }
    if ve_salario:
        dados['salario'] = num(r.salario)
    return {
        'id': r.pk, 'nome': r.nome, 'filial': r.filial.name, 'motivo': r.motivo,
        'motivo_nome': r.get_motivo_display(), 'aviso_nome': r.get_tipo_aviso_display(),
        'desligamento': dia(r.data_desligamento), 'status': r.status, 'status_nome': r.get_status_display(),
        'aberta': r.aberta, 'devolucao': r.ultima_devolucao if r.status == R.DEVOLVIDA else '', 'dados': dados,
        'travando_com': com, 'travando': pend,
        'prazos': [{**_prazo(p), 'da_etapa': p is calc['etapa']} for p in calc['lista']],
        'multa_477': calc['multa_477'], 'prazo_pagamento': dia(calc['pagamento']),
        'aviso': {'dias': calc['dias_aviso'], 'anos_casa': calc['anos_casa'], 'projecao': dia(calc['projecao_aviso'])},
        'regras': {'antecipar_dia_util': cfg.antecipar_dia_util, 'dias_envio_dp': cfg.dias_envio_dp,
                   'antecedencia_contas_pagar': cfg.antecedencia_contas_pagar},
        'exigidos': {fase: [{'rotulo': T.ROTULOS[t], 'ok': t in tem} for t in servicos.docs_exigidos(r, cfg, fase)]
                     for fase in ('envio', 'encerramento')},
        'documentos': [{
            'id': d.pk, 'tipo': d.tipo, 'tipo_nome': d.get_tipo_display(), 'nome': d.nome_original or 'documento',
            'por': pessoa_nome(d.enviado_por), 'em': iso(d.enviado_em), 'tamanho': d.tamanho,
            'pode_tirar': perm.e_dp(u) and r.status in R.COM_DP and d.tipo != T.COMPROVANTE,
            'url': link(request, 'rescisoes_documento', f'{r.pk}:{d.pk}')} for d in docs],
        'tipos_documento': _opcoes((c, n) for c, n in T.CHOICES if c in T.DO_DP),
        'aprovacoes': {'necessarias': cfg.aprovacoes_necessarias,
                       'feitas': [{'por': pessoa_nome(e.autor), 'em': iso(e.em)} for e in aprovacoes]},
        'eventos': [{'id': e.pk, 'acao': e.acao, 'acao_nome': e.get_acao_display(), 'por': pessoa_nome(e.autor),
                     'em': iso(e.em), 'texto': _texto_do_evento(e, ve_salario),
                     'para': rotulos.get(e.para_status) if e.para_status != e.de_status else None}
                    for e in r.eventos.select_related('autor').order_by('-em', '-id')],
        'pode': _pode(u, r, aprovacoes), 'acesso': _acesso(u), 'hoje': dia(timezone.localdate()),
    }


# ── Painel ───────────────────────────────────────────────────────────────────
@api()
def painel(request):
    """GET ?modo=kanban|lista&q=&filial=&situacao=vencido|vencendo&status= — os filtros de ``views.painel``."""
    u, cfg, hoje, qp = request.user, ConfigRescisoes.atual(), timezone.localdate(), request.query_params
    modo = 'lista' if qp.get('modo') == 'lista' else 'kanban'
    f = {k: (qp.get(k) or '').strip() for k in ('q', 'filial', 'situacao', 'status')}
    qs = web._base(u)
    if f['q']:
        digitos = ''.join(c for c in f['q'] if c.isdigit())
        filtro = Q(nome__icontains=f['q'])
        if digitos:
            filtro |= Q(cpf__contains=digitos)
        qs = qs.filter(filtro)
    if f['filial'].isdigit():
        qs = qs.filter(filial_id=int(f['filial']))
    if modo == 'lista':
        if f['status'] in dict(R.STATUS):
            qs = qs.filter(status=f['status'])
        qs = qs.order_by('-data_desligamento', '-id')[:LIMITE_LISTA]
    else:
        limite = timezone.now() - timedelta(days=30)
        qs = qs.filter(Q(status__in=R.ABERTAS) | Q(status=R.ENCERRADA, encerrada_em__gte=limite))
    rescisoes = web._anotar(list(qs), cfg, hoje)
    if f['situacao'] in ('vencido', 'vencendo'):
        rescisoes = [r for r in rescisoes if r.calc['pior'] == f['situacao']]
    ordem = {'vencido': 0, 'vencendo': 1, 'ok': 2}
    rescisoes.sort(key=lambda r: (ordem[r.calc['pior']],
                                  r.calc['etapa'].data if r.calc['etapa'] else r.data_desligamento, r.pk))
    abertas = [r for r in rescisoes if r.aberta]
    a_caminho = None
    if perm.papel(u) == 'CONTAS_PAGAR':
        # Só o total do que vem por aí, como na web: nada que identifique a pessoa antes do pagamento.
        vindo = list(R.objects.filter(status=R.APROVACAO).prefetch_related('documentos'))
        if vindo:
            a_caminho = {'n': len(vindo), 'total': num(sum((r.valor_liquido or Decimal('0')) for r in vindo)),
                         'proximo': dia(min(prazos.calcular(r, cfg, hoje)['pagamento'] for r in vindo))}
    lojas = perm.lojas_do_gestor(u)
    return Response({
        'modo': modo, 'acesso': _acesso(u), 'dias_alerta': cfg.dias_alerta,
        'resumo': {
            'abertas': len(abertas), 'vencidas': sum(r.calc['pior'] == 'vencido' for r in abertas),
            'vencendo': sum(r.calc['pior'] == 'vencendo' for r in abertas),
            'a_pagar': num(sum((r.valor_liquido or Decimal('0')) for r in abertas if r.status == R.PAGAMENTO)),
        },
        'a_caminho': a_caminho,
        'etapas': [{'chave': c, 'rotulo': rotulo, 'itens': [_cartao(r) for r in rescisoes if r.status in st]}
                   for c, rotulo, _i, _cor, st in web.COLUNAS] if modo == 'kanban' else [],
        'rescisoes': [_cartao(r) for r in rescisoes] if modo == 'lista' else [],
        'filiais': _filiais(Sector.objects.filter(pk__in=lojas) if lojas else None),
        'status': _opcoes(R.STATUS),
        'desligamentos_acess': [
            {'id': p.pk, 'nome': p.colaborador.nome, 'saida': dia(p.saida_empresa),
             'loja': p.colaborador.loja_vinculo.name if p.colaborador.loja_vinculo_id else None}
            for p in servicos.desligamentos_sem_rescisao()] if perm.e_dp(u) else [],
    })


# ── Lançar e editar (DP) ─────────────────────────────────────────────────────
def _formulario(inicial, r=None):
    cfg = ConfigRescisoes.atual()
    return {
        'motivos': _opcoes(R.MOTIVOS), 'avisos': _opcoes(R.AVISOS), 'formas': _opcoes(R.FORMAS),
        'filiais': _filiais(), 'tipos_documento': _opcoes((c, n) for c, n in T.CHOICES if c in T.DO_DP),
        'exigidos_envio': cfg.docs_envio or [], 'extensoes': sorted(servicos.EXTENSOES),
        'max_mb': servicos.TAMANHO_MAXIMO // (1024 * 1024),
        'inicial': {k: '' if v is None else str(v) for k, v in inicial.items()},
        'devolucao': r.ultima_devolucao if r and r.status == R.DEVOLVIDA else '', 'nome': r.nome if r else '',
    }


def _erros(lista):
    return Response({'erro': ' '.join(lista), 'erros': lista}, status=status.HTTP_400_BAD_REQUEST)


@api(('GET', 'POST'))
def nova(request):
    """GET ?pedido=<desligamento do Acess> — o formulário. POST multipart com os campos da web e ``doc_<TIPO>``."""
    _so_dp(request)
    if request.method == 'GET':
        inicial, pedido_id = {}, request.query_params.get('pedido') or ''
        if pedido_id.isdigit():
            from acess.models import PedidoDesligamento
            pedido = (PedidoDesligamento.objects.filter(pk=int(pedido_id), colaborador__user__isnull=False)
                      .select_related('colaborador__user__sector', 'colaborador__loja_vinculo', 'colaborador__local')
                      .first())
            if pedido:
                d = servicos.sugestao_do_pedido(pedido)
                inicial = {'colaborador': d['id'], 'colaborador_nome': d['nome'], 'filial': d['filial'],
                           'data_desligamento': d['data_desligamento'], 'observacao': d['observacao'],
                           'pedido_acess': d['pedido_acess']}
        return Response(_formulario(inicial))
    dados, erros = servicos.ler_formulario(corpo_da_web(request))
    if erros:
        return _erros(erros)
    try:
        r = servicos.criar(request.user, dados, [(t, request.FILES.get(f'doc_{t}')) for t in T.DO_DP])
    except servicos.Regra as e:
        return erro(str(e))
    return Response({'mensagem': 'Rescisão lançada. Confira as pendências e envie para aprovação.', 'avisos': [],
                     'id': r.pk}, status=status.HTTP_201_CREATED)


@api(('GET', 'POST'))
def editar(request, pk):
    r = _rescisao(request, pk)
    _so_dp(request)
    if r.status not in (R.RASCUNHO, R.DEVOLVIDA):
        raise Http404
    if request.method == 'GET':
        return Response(_formulario(web._inicial_de(r), r))
    dados, erros = servicos.ler_formulario(corpo_da_web(request))
    if erros:
        return _erros(erros)
    try:
        mudancas = servicos.editar(r, request.user, dados)
    except servicos.Regra as e:
        return erro(str(e))
    return Response({'mensagem': 'Rescisão atualizada.' if mudancas else 'Nada mudou.', 'avisos': [], 'id': r.pk})


@api()
def colaboradores(request):
    """GET ?q= — a busca do formulário (``views.colaboradores``: só o DP, dados do cadastro)."""
    _so_dp(request)
    resposta, _mensagens = chamar_web(request, web.colaboradores)
    return Response(json_da_web(resposta))


@api()
def previa(request):
    """GET ?data_desligamento=&motivo=&tipo_aviso=&admissao=&data_aviso= — os prazos antes de lançar.

    Na web a prévia é uma conta aproximada no navegador; aqui é a oficial (``prazos.calcular``, com feriados)."""
    _so_dp(request)
    qp = request.query_params
    fim = servicos._data(qp.get('data_desligamento'))
    if fim is None:
        return Response({'previa': None})
    r = R(data_desligamento=fim, motivo=qp.get('motivo') or '', tipo_aviso=qp.get('tipo_aviso') or R.NAO_SE_APLICA,
          admissao=servicos._data(qp.get('admissao')), data_aviso=servicos._data(qp.get('data_aviso')))
    calc = prazos.calcular(r, ConfigRescisoes.atual(), timezone.localdate())
    return Response({'previa': {'pagamento': dia(calc['pagamento']), 'esocial': dia(calc['esocial']),
                                'envio': dia(calc['por_chave']['envio'].data), 'dias_aviso': calc['dias_aviso']}})


# ── Ficha e etapas ───────────────────────────────────────────────────────────
@api()
def detalhe(request, pk):
    return Response(_detalhe(request, _rescisao(request, pk)))


@api(('POST',))
def acao(request, pk):
    """POST {acao: enviar|aprovar|devolver|pagar|encerrar|cancelar|reabrir|comentar|anexar|remover_doc, …}.

    ``rescisao`` volta nula quando a pessoa deixa de ver a rescisão (Contas a Pagar devolveu ao DP)."""
    _rescisao(request, pk)
    _resposta, mensagens = chamar_web(request, web.acao, pk)
    try:
        r = _rescisao(request, pk)
    except Http404:
        r = None
    return resposta_da_web(mensagens, rescisao=_detalhe(request, r) if r else None)


# ── Prazos e acessos (SUPERADMIN) ────────────────────────────────────────────
@api(('GET', 'POST'))
def configuracoes(request):
    """GET — prazos, documentos exigidos e pessoas. POST {o_que: prazos|acesso|remover, …} — ``views.configuracoes``."""
    if not perm.pode_configurar(request.user):
        raise Http404
    if request.method == 'POST':
        _resposta, mensagens = chamar_web(request, web.configuracoes)
        return resposta_da_web(mensagens)
    cfg = ConfigRescisoes.atual()
    acessos = AcessoRescisoes.objects.select_related('user').prefetch_related('lojas')
    pessoas = User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name')
    return Response({
        'prazos': {c: getattr(cfg, c) for c in ('dias_envio_dp', 'antecedencia_contas_pagar', 'dias_alerta',
                                                'aprovacoes_necessarias', 'antecipar_dia_util')},
        'docs_envio': cfg.docs_envio or [], 'docs_encerramento': cfg.docs_encerramento or [],
        'tipos_documento': _opcoes((c, n) for c, n in T.CHOICES if c in T.DO_DP),
        'legais': {'pagamento': prazos.DIAS_PAGAMENTO, 'esocial': prazos.DIAS_ESOCIAL},
        'papeis': _opcoes(AcessoRescisoes.PAPEIS), 'filiais': _filiais(),
        'acessos': [{'id': a.pk, 'pessoa': {'id': a.user_id, 'nome': pessoa_nome(a.user)}, 'papel': a.papel,
                     'papel_nome': a.get_papel_display(),
                     'lojas': [{'id': s.pk, 'nome': s.name} for s in a.lojas.all()]} for a in acessos],
        'pessoas': [{'id': u.pk, 'nome': pessoa_nome(u), 'setor': u.sector.name if u.sector_id else None}
                    for u in pessoas],
    })


urlpatterns = [
    path('', painel, name='m_rescisoes'),
    path('nova/', nova, name='m_rescisoes_nova'),
    path('previa/', previa, name='m_rescisoes_previa'),
    path('colaboradores/', colaboradores, name='m_rescisoes_colaboradores'),
    path('configuracoes/', configuracoes, name='m_rescisoes_configuracoes'),
    path('<int:pk>/', detalhe, name='m_rescisoes_detalhe'),
    path('<int:pk>/editar/', editar, name='m_rescisoes_editar'),
    path('<int:pk>/acao/', acao, name='m_rescisoes_acao'),
]
