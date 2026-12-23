"""Módulo Folha de Ponto no app (/folha-ponto/ do portal, app Django ``folhaponto``).

Entrada: a mesma da web — todo logado. As views da área pessoal são só ``@login_required``
(folhaponto/views.py:152, :178) e o item do menu não tem condição (templates/base.html:503).

Área pessoal: as minhas folhas (filtro por ano), o detalhe (totais e marcações do dia), o PDF e
o PDF assinado (pelas próprias views ``folha_pdf``/``folha_signed_pdf``, por link assinado) e a
assinatura digital, pela view ``api_sign_folha`` (folhaponto/views.py:279: só o dono, não assina
duas vezes nem folha semanal).

Gestão: ``can_manage_folhaponto`` (folhaponto/views.py:43 — SUPERADMIN/ADMINISTRAÇÃO ou liberado em
``FolhaPontoManagerPermission``) abre a lista de todos com os filtros da web, a periodicidade
(``admin_set_periodicity``), excluir uma (``admin_delete_folha``) ou o mês (``api_bulk_delete``),
reenviar o PDF (``admin_reupload_folha_pdf``), importar (``api_import_folha``, ``api_bulk_import``,
``api_process_full_pdf``) e o relatório de assinaturas (``export_signature_report``). Acessos
(``admin_access``) é de quem administra por hierarquia (``pode_administrar``). Toda escrita passa
pela view da web, com a pessoa do token.
"""
import io
from urllib.parse import parse_qsl, urlencode

from django.contrib.messages.storage.cookie import CookieStorage
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.test import RequestFactory
from django.urls import path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .ponto_comum import chamar_view, dados_do_corpo, json_da_resposta

PERM = [permissao('folha_ponto')]
_AUTH = [TokenMobileAuthentication]
TAMANHO_PAGINA = 30


def pode_entrar(user):
    """Todo logado (folhaponto/views.py: só @login_required; menu sem condição)."""
    return bool(user and getattr(user, 'is_authenticated', False) and user.is_active)


MODULO = {'rotulo': 'Folha de Ponto', 'descricao': 'Assinar e conferir o cartão de ponto do mês',
          'icone': 'finger-print-outline', 'cor': '#14B8A6', 'pode_entrar': pode_entrar}


def _web():
    from folhaponto import views
    return views


def _gestor(user):
    return _web().can_manage_folhaponto(user)


def _exigir_gestor(user):
    if not _gestor(user):
        raise PermissionDenied('Acesso restrito à gestão da Folha de Ponto.')


def _folha_visivel(user, pk):
    """A trava das views pessoais (folhaponto/views.py:181): a própria ou quem gere; senão 404."""
    from folhaponto.models import FolhaPonto
    folha = get_object_or_404(FolhaPonto.objects.select_related('user', 'user__sector', 'uploaded_by'), pk=pk)
    if folha.user_id != user.pk and not _gestor(user):
        raise Http404
    return folha


def _resumo(request, f, com_pessoa=False):
    from tangerino.acesso_loja import ve_banco_de_horas
    saida = {
        'id': f.pk, 'mes': f.month, 'ano': f.year, 'competencia': f.period_display,
        'periodo': ' a '.join(p for p in (f.period_start, f.period_end) if p) or None,
        'assinada': f.is_signed, 'assinada_em': dados.iso(f.signed_at),
        'semanal': bool(getattr(f, 'is_semanal', False)),
        'periodicidade': getattr(f, 'periodicity_label', None),
        'pode_assinar': bool(getattr(f, 'can_sign', False)) and f.user_id == request.user.pk,
        'pendente': bool(getattr(f, 'can_sign', False)),
        'total_trabalhadas': f.total_trabalhadas or None, 
        'total_saldo': (f.total_saldo or None) if ve_banco_de_horas(request.user) else None,
        'dias_faltosos': f.dias_faltosos,
    }
    if com_pessoa:
        saida['pessoa'] = dados.pessoa(request, f.user)
        saida['nome_na_folha'] = f.employee_name or None
        saida['cpf'] = f.cpf or None
    return saida


def _detalhe(request, f):
    from tangerino.acesso_loja import ve_banco_de_horas
    from folhaponto.periodicity import annotate_periodicity
    annotate_periodicity([f])
    proprio = f.user_id == request.user.pk
    tem_pdf = bool(f.pdf_file and f.pdf_file.name)
    return {
        **_resumo(request, f, com_pessoa=True),
        'proprio': proprio,
        'gestor': _gestor(request.user),
        'periodicidade_manual': f.periodicity_override or None,
        'identificacao': {'nome': f.employee_name or None, 'cpf': f.cpf or None, 'funcao': f.job_title or None,
                          'admissao': f.admission_date or None, 'empregador': f.employer_name or None},
        'totais': [{'rotulo': r, 'valor': v} for r, v in (
            ('Horas trabalhadas', f.total_trabalhadas), ('Horas previstas', f.total_previstas),
            ('Abono', f.total_abono), ('Trabalhadas + abono', f.trabalhadas_abono),
            *((('Saldo do período', f.total_saldo), ('Saldo anterior (banco)', f.saldo_anterior),
               ('Saldo acumulado', f.saldo_acumulado)) if ve_banco_de_horas(request.user) else ()),
            ('Horas extras', f.horas_extras),
            ('Faltas em horas', f.faltas_horas), ('Atrasos', f.atrasos)) if v],
        'marcacoes': [{'dia': r.get('dia', ''), 'semana': r.get('semana', ''), 'registro': r.get('registro', '')}
                      for r in (f.daily_records or [])],
        'assinatura': ({'em': dados.iso(f.signed_at), 'ip': f.signature_ip, 'hash': f.signature_hash or None,
                        'imagem': f.signature_image or None} if f.is_signed else None),
        'pdf': link(request, 'folha_ponto', f.pk) if tem_pdf else None,
        'pdf_assinado': link(request, 'folha_ponto_assinada', f.pk) if f.is_signed else None,
        'importada_por': dados.pessoa(request, f.uploaded_by),
        'importada_em': dados.iso(f.created_at),
        'caminho_web': f'/folha-ponto/{f.pk}/',
    }


# ── Área pessoal ─────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def lista(request):
    """folhaponto/views.py:my_folhas — as minhas, com o filtro de ano."""
    from folhaponto.models import FolhaPonto
    from folhaponto.periodicity import annotate_periodicity
    base = FolhaPonto.objects.filter(user=request.user)
    ano = request.query_params.get('ano') or ''
    folhas = base.filter(year=ano) if ano.isdigit() else base
    folhas = annotate_periodicity(folhas)
    return Response({
        'anos': list(base.values_list('year', flat=True).distinct().order_by('-year')),
        'ano': int(ano) if ano.isdigit() else None,
        'pendentes': sum(1 for f in folhas if f.can_sign),
        'gestor': _gestor(request.user),
        'acessos': _web().pode_administrar(request.user),
        'folhas': [_resumo(request, f) for f in folhas],
    })


@api_view(['GET'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def detalhe(request, pk):
    return Response(_detalhe(request, _folha_visivel(request.user, pk)))


@api_view(['POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def assinar(request, pk):
    """A view da web (folhaponto/views.py:279) com o corpo {signature: 'data:image/png;base64,…'}."""
    _folha_visivel(request.user, pk)
    resposta, _avisos = chamar_view(request, _web().api_sign_folha, pk)
    corpo = json_da_resposta(resposta)
    if resposta.status_code != 200 or not corpo.get('success'):
        return Response({'erro': corpo.get('error') or 'Não foi possível assinar.'},
                        status=resposta.status_code if resposta.status_code >= 400 else 400)
    return Response(_detalhe(request, _folha_visivel(request.user, pk)))


# ── Gestão ───────────────────────────────────────────────────────────────────

def _filtros_admin(params):
    from folhaponto.models import FolhaPonto
    from users.models import Sector
    lojas = list(Sector.objects.filter(name__icontains='Loja').order_by('name'))
    return {
        'lojas': [{'id': s.pk, 'nome': s.name} for s in lojas],
        'meses': [{'valor': v, 'rotulo': r} for v, r in FolhaPonto.MONTH_CHOICES],
        'anos': list(FolhaPonto.objects.values_list('year', flat=True).distinct().order_by('-year')),
    }


@api_view(['GET'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def admin_lista(request):
    """folhaponto/views.py:admin_folhas — mesmos filtros (busca, ano, mês, loja, periodicidade)."""
    from django.db.models import Q

    from folhaponto.models import FolhaPonto
    from folhaponto.periodicity import MENSAL, SEMANAL, annotate_periodicity
    _exigir_gestor(request.user)
    p = request.query_params
    folhas = FolhaPonto.objects.select_related('user', 'user__sector', 'uploaded_by').all()
    q = (p.get('q') or '').strip()
    if q:
        folhas = folhas.filter(Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
                               | Q(employee_name__icontains=q) | Q(cpf__icontains=q))
    if (p.get('ano') or '').isdigit():
        folhas = folhas.filter(year=p['ano'])
    if (p.get('mes') or '').isdigit():
        folhas = folhas.filter(month=p['mes'])
    if (p.get('loja') or '').isdigit():
        folhas = folhas.filter(user__sector_id=int(p['loja']), user__sector__name__icontains='Loja')
    status = p.get('status') or ''
    if status == 'assinadas':
        folhas = folhas.filter(signed_at__isnull=False)
    elif status == 'pendentes':
        folhas = folhas.filter(signed_at__isnull=True)
    folhas = annotate_periodicity(folhas)
    periodicidade = p.get('periodicidade')
    if periodicidade in (SEMANAL, MENSAL):
        folhas = [f for f in folhas if f.periodicity == periodicidade]
    if status == 'pendentes':
        folhas = [f for f in folhas if f.can_sign]
    try:
        pagina = max(int(p.get('pagina') or 1), 1)
    except ValueError:
        pagina = 1
    inicio = (pagina - 1) * TAMANHO_PAGINA
    trecho = folhas[inicio:inicio + TAMANHO_PAGINA]
    return Response({
        'pagina': pagina, 'total': len(folhas), 'tem_mais': inicio + TAMANHO_PAGINA < len(folhas),
        'resultados': [_resumo(request, f, com_pessoa=True) for f in trecho],
        'contagem': {'semanais': sum(1 for f in folhas if f.is_semanal), 'mensais': sum(1 for f in folhas if not f.is_semanal),
                     'assinadas': sum(1 for f in folhas if f.is_signed), 'pendentes': sum(1 for f in folhas if f.can_sign)},
        'acessos': _web().pode_administrar(request.user),
        **_filtros_admin(p),
        'relatorio': (link(request, 'folha_ponto_relatorio', urlencode({'month': p['mes'], 'year': p['ano']}))
                      if (p.get('ano') or '').isdigit() and (p.get('mes') or '').isdigit() else None),
    })


def _mensagens(avisos, padrao='Feito.'):
    erros = [t for n, t in avisos if n == 'error']
    return erros, ' '.join(t for n, t in avisos if n != 'error') or padrao


@api_view(['POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def periodicidade(request, pk):
    """admin_set_periodicity: acao = mensal | semanal | auto."""
    _exigir_gestor(request.user)
    folha = _folha_visivel(request.user, pk)
    acao = str(dados_do_corpo(request).get('acao') or '')
    _r, avisos = chamar_view(request, _web().admin_set_periodicity, folha.pk, post={'action': acao})
    erros, msg = _mensagens(avisos)
    if erros:
        return Response({'erro': erros[0]}, status=400)
    return Response({'mensagem': msg, 'folha': _detalhe(request, _folha_visivel(request.user, pk))})


@api_view(['POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def excluir(request, pk):
    """admin_delete_folha: apaga a folha e o PDF dela."""
    _exigir_gestor(request.user)
    folha = _folha_visivel(request.user, pk)
    _r, avisos = chamar_view(request, _web().admin_delete_folha, folha.pk, post={})
    erros, msg = _mensagens(avisos, 'Folha de ponto excluída.')
    if erros:
        return Response({'erro': erros[0]}, status=400)
    return Response({'ok': True, 'mensagem': msg})


@api_view(['POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def reenviar_pdf(request, pk):
    """admin_reupload_folha_pdf (multipart ``pdf_file``): troca o PDF e desfaz a assinatura."""
    _exigir_gestor(request.user)
    folha = _folha_visivel(request.user, pk)
    _r, avisos = chamar_view(request, _web().admin_reupload_folha_pdf, folha.pk)
    erros, msg = _mensagens(avisos, 'PDF reenviado.')
    if erros:
        return Response({'erro': erros[0]}, status=400)
    return Response({'mensagem': msg, 'folha': _detalhe(request, _folha_visivel(request.user, pk))})


def _json_da_view(request, view):
    resposta, _avisos = chamar_view(request, view)
    corpo = json_da_resposta(resposta)
    if resposta.status_code >= 400:
        return Response({'erro': corpo.get('error') or 'Não foi possível concluir.'}, status=resposta.status_code)
    return Response(corpo)


@api_view(['POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def importar(request):
    """Importação pela view da web (multipart). ``modo``: individual | lote | completo."""
    _exigir_gestor(request.user)
    w = _web()
    modo = request._request.GET.get('modo') or 'individual'
    view = {'individual': w.api_import_folha, 'lote': w.api_bulk_import, 'completo': w.api_process_full_pdf}.get(modo)
    if view is None:
        return Response({'erro': 'Modo de importação inválido.'}, status=400)
    return _json_da_view(request, view)


@api_view(['POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def excluir_lote(request):
    """api_bulk_delete: apaga TODAS as folhas de um mês/ano (corpo month, year)."""
    _exigir_gestor(request.user)
    corpo = dados_do_corpo(request)
    resposta, _avisos = chamar_view(request, _web().api_bulk_delete,
                                    post={'month': corpo.get('month') or '', 'year': corpo.get('year') or ''})
    conteudo = json_da_resposta(resposta)
    if resposta.status_code >= 400:
        return Response({'erro': conteudo.get('error') or 'Não foi possível excluir.'}, status=resposta.status_code)
    return Response(conteudo)


@api_view(['GET'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def importacao(request):
    """O que a tela de importação (admin_import) oferece: pessoas, meses e anos."""
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from folhaponto.models import FolhaPonto
    _exigir_gestor(request.user)
    ano = timezone.now().year
    return Response({
        'pessoas': [{'id': u.pk, 'nome': u.get_full_name() or u.email, 'detalhe': u.sector.name if u.sector_id else None}
                    for u in get_user_model().objects.filter(is_active=True).select_related('sector')
                    .order_by('first_name', 'last_name')],
        'meses': [{'valor': v, 'rotulo': r} for v, r in FolhaPonto.MONTH_CHOICES],
        'anos': list(range(ano - 2, ano + 2)),
        'ano_atual': ano,
        'mes_atual': timezone.localdate().month,
    })


@api_view(['GET', 'POST'])
@authentication_classes(_AUTH)
@permission_classes(PERM)
def acessos(request):
    """admin_access: quem gere a Folha além da hierarquia. POST {acao: grant|revoke, user_id}."""
    from django.contrib.auth import get_user_model

    from folhaponto.models import FolhaPontoManagerPermission
    w = _web()
    if not w.pode_administrar(request.user):
        raise PermissionDenied('Apenas superadministradores gerenciam os acessos da Folha de Ponto.')
    if request.method == 'POST':
        corpo = dados_do_corpo(request)
        _r, avisos = chamar_view(request, w.admin_access,
                                 post={'action': corpo.get('acao') or '', 'user_id': corpo.get('user_id') or ''})
        erros, msg = _mensagens(avisos)
        if erros:
            return Response({'erro': erros[0]}, status=400)
        mensagem = msg
    else:
        mensagem = None
    permissoes = (FolhaPontoManagerPermission.objects.select_related('user', 'user__sector', 'granted_by')
                  .order_by('user__first_name', 'user__last_name'))
    disponiveis = (get_user_model().objects.filter(is_active=True)
                   .exclude(pk__in=permissoes.values_list('user_id', flat=True))
                   .exclude(hierarchy__in=('SUPERADMIN', 'ADMIN')).select_related('sector')
                   .order_by('first_name', 'last_name'))
    return Response({
        'mensagem': mensagem,
        'liberados': [{'pessoa': dados.pessoa(request, p.user), 'por': dados.pessoa(request, p.granted_by),
                       'em': dados.iso(p.created_at)} for p in permissoes],
        'disponiveis': [{'id': u.pk, 'nome': u.get_full_name() or u.email, 'detalhe': u.sector.name if u.sector_id else None}
                        for u in disponiveis],
    })


urlpatterns = [
    path('', lista, name='m_folha_ponto'),
    path('<int:pk>/', detalhe, name='m_folha_ponto_detalhe'),
    path('<int:pk>/assinar/', assinar, name='m_folha_ponto_assinar'),
    path('<int:pk>/periodicidade/', periodicidade, name='m_folha_ponto_periodicidade'),
    path('<int:pk>/excluir/', excluir, name='m_folha_ponto_excluir'),
    path('<int:pk>/reenviar-pdf/', reenviar_pdf, name='m_folha_ponto_reenviar'),
    path('admin/', admin_lista, name='m_folha_ponto_admin'),
    path('admin/importacao/', importacao, name='m_folha_ponto_importacao'),
    path('admin/importar/', importar, name='m_folha_ponto_importar'),
    path('admin/excluir-lote/', excluir_lote, name='m_folha_ponto_excluir_lote'),
    path('admin/acessos/', acessos, name='m_folha_ponto_acessos'),
]


# ── Arquivos por link assinado ───────────────────────────────────────────────

def _da_web(view, user, *args, query=None, tipo='pdf'):
    """Chama a view de arquivo do portal como o dono do link e devolve os bytes (ou 404)."""
    requisicao = RequestFactory().get('/', data=query or {})
    requisicao.user = user
    requisicao._messages = CookieStorage(requisicao)   # as views usam messages nos desvios
    resposta = view(requisicao, *args)
    if resposta.status_code != 200 or tipo not in (resposta.get('Content-Type') or ''):
        raise Http404('Arquivo indisponível.')
    return io.BytesIO(resposta.content)


@registrar('folha_ponto')
def _pdf(user, obj_id):
    f = _folha_visivel(user, int(obj_id))
    return _da_web(_web().folha_pdf, user, f.pk), f'folha_ponto_{f.year}_{f.month:02d}.pdf', 'application/pdf'


@registrar('folha_ponto_assinada')
def _pdf_assinado(user, obj_id):
    f = _folha_visivel(user, int(obj_id))
    nome = f'folha_ponto_assinada_{f.year}_{f.month:02d}.pdf'
    return _da_web(_web().folha_signed_pdf, user, f.pk), nome, 'application/pdf'


@registrar('folha_ponto_relatorio')
def _relatorio(user, obj_id):
    """export_signature_report (CSV) — confere can_manage_folhaponto de novo."""
    _exigir_gestor(user)
    query = dict(parse_qsl(obj_id or ''))
    conteudo = _da_web(_web().export_signature_report, user, query=query, tipo='text/csv')
    nome = f"assinaturas_folha_ponto_{query.get('year')}_{int(query.get('month') or 0):02d}.csv"
    return conteudo, nome, 'text/csv'
