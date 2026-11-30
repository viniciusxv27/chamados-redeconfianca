"""Gestão do Contracheque no app (/api/mobile/v1/m/contracheque/gestao/): o /contracheque/admin/ no celular.

Quem entra: ``contracheque.views.pode_administrar`` (SUPERADMIN + ADMINISTRAÇÃO, via
``User.can_manage_rh``) — a pergunta de todas as telas e APIs de administração
(contracheque/views.py:237, 274, 295, 439, 576, 787, 805, 859, 898, 1064, 1111, 1213, 1281, 1302).

Cada ação chama a PRÓPRIA view da web, com o corpo traduzido para os nomes de campo dela:
- importar um holerite (PDF + pessoa + mês/ano): ``api_import_payslip`` (views.py:290);
- importar em lote (vários PDFs, casa por CPF/nome): ``api_bulk_import`` (views.py:430);
- reimportar o PDF completo do mês (recorta e cria/atualiza): ``api_reimport_full_month_pdf`` (views.py:571);
- reenviar o PDF de um holerite (invalida a assinatura): ``admin_reupload_payslip_pdf`` (views.py:800);
- excluir um / excluir o mês: ``admin_delete_payslip`` (views.py:782) / ``api_bulk_delete`` (views.py:854);
- informes: ``api_bulk_import_income`` (views.py:1106), ``admin_delete_income_report`` (views.py:1276),
  ``api_bulk_delete_income`` (views.py:1297);
- relatório de assinaturas (CSV) e planilha dos não encontrados (XLSX): ``export_signature_report``
  (views.py:896) e ``api_download_unmatched_excel`` (views.py:1208), por link assinado.

As listas repetem os filtros das telas (admin_payslips views.py:241-257; admin_income_reports
views.py:1068-1081). O acompanhamento de assinaturas usa as contas do relatório CSV
(views.py:921-955). O portal não registra quem só abriu o holerite: o que existe é assinado / não.
"""
import io
import json

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.db.models import Q
from django.http import Http404, QueryDict
from django.test import RequestFactory
from django.urls import path
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from contracheque import views as web
from contracheque.models import IncomeReport, Payslip

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

AUTH = [TokenMobileAuthentication]
PERM = [permissao('contracheque')]
PARSERS = [JSONParser, MultiPartParser, FormParser]
POR_PAGINA = 30
MESES = [{'valor': v, 'rotulo': r} for v, r in Payslip.MONTH_CHOICES]
User = get_user_model()


def _admin(request):
    if not web.pode_administrar(request.user):
        raise PermissionDenied('A administração dos contracheques é do RH (SUPERADMIN e ADMINISTRAÇÃO).')


def _qd(valores):
    q = QueryDict(mutable=True)
    for chave, valor in valores.items():
        if valor is None:
            continue
        if isinstance(valor, (list, tuple)):
            q.setlist(chave, [str(v) for v in valor])
        else:
            q[chave] = str(valor)
    return q


def _chamar_web(request, view, *args, post=None, arquivos=None):
    """A view da web com o HttpRequest desta chamada e o POST/FILES com os nomes da web."""
    req = request._request
    request.data                                    # o DRF lê o corpo antes
    guardado = {k: req.__dict__[k] for k in ('_post', '_files', 'content_type', '_messages') if k in req.__dict__}
    try:
        req._post = _qd(post or {})
        req._files = arquivos if arquivos is not None else MultiValueDict()
        req.content_type = 'multipart/form-data'
        req._messages = CookieStorage(req)
        resposta = view(req, *args)
        mensagens = [(m.level_tag, str(m)) for m in get_messages(req)]
    finally:
        for k in ('_post', '_files', 'content_type', '_messages'):
            if k in guardado:
                req.__dict__[k] = guardado[k]
            else:
                req.__dict__.pop(k, None)
    return resposta, mensagens


def _json(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except ValueError:
        return {}


def _pagina(request, itens):
    from django.core.paginator import Paginator
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(itens, POR_PAGINA)
    if numero > paginador.num_pages:
        return [], {'pagina': numero, 'total': paginador.count, 'tem_mais': False}
    pagina = paginador.page(numero)
    return list(pagina.object_list), {'pagina': numero, 'total': paginador.count, 'tem_mais': pagina.has_next()}


def _resposta_importacao(request, resposta, tipo):
    """O JSON das APIs de importação da web → o app, com a planilha dos não encontrados."""
    corpo = _json(resposta)
    if resposta.status_code != 200 or corpo.get('error'):
        return Response({'erro': corpo.get('error') or 'Não foi possível importar.'},
                        status=resposta.status_code if resposta.status_code >= 400 else 400)
    nao_encontrados = corpo.get('unmatched') or []
    rotulo = {'success': 'Importado', 'created': 'Criado', 'updated': 'Atualizado', 'skip': 'Pulado', 'error': 'Erro'}
    return Response({
        'mensagem': corpo.get('message') or (
            f"{corpo.get('success_count', 0)} de {corpo.get('total', 0)} importado(s)." if 'total' in corpo
            else 'Contracheque importado.'),
        'importados': corpo.get('success_count', 1 if corpo.get('success') else 0),
        'criados': corpo.get('created_count'),
        'atualizados': corpo.get('updated_count'),
        'total': corpo.get('total'),
        'leu_valores': corpo.get('extracted'),
        'resultados': [{'arquivo': r.get('file'), 'situacao': r.get('status'),
                        'situacao_nome': rotulo.get(r.get('status'), r.get('status')), 'mensagem': r.get('message')}
                       for r in corpo.get('results') or []],
        'nao_encontrados': [{'nome': n.get('nome_pdf'), 'cpf': n.get('cpf') or None} for n in nao_encontrados],
        'planilha_nao_encontrados': (link(request, 'contracheque_nao_encontrados',
                                          json.dumps({'t': tipo, 'n': nao_encontrados}, separators=(',', ':')))
                                     if nao_encontrados else None),
    })


def _mes_ano(dados_):
    return str(dados_.get('mes') or ''), str(dados_.get('ano') or '')


def _pdfs(request, campo='pdfs'):
    arquivos = request.FILES.getlist(campo) if hasattr(request.FILES, 'getlist') else []
    if not arquivos and request.FILES.get('pdf'):
        arquivos = [request.FILES['pdf']]
    return arquivos


# ── Formato ──────────────────────────────────────────────────────────────────

def _holerite(request, p):
    return {
        'id': p.pk,
        'pessoa': {'id': p.user_id, 'nome': p.user.get_full_name() or p.user.email,
                   'setor': p.user.sector.name if p.user.sector_id else None},
        'nome_no_pdf': p.employee_name or None,
        'cpf': p.cpf or None,
        'mes': p.month,
        'ano': p.year,
        'competencia': p.period_display,
        'liquido': None if p.net_pay is None else str(p.net_pay),
        'assinado': p.is_signed,
        'assinado_em': dados.iso(p.signed_at),
        'tem_pdf': bool(p.pdf_file and p.pdf_file.name),
        'enviado_por': (p.uploaded_by.get_full_name() or p.uploaded_by.email) if p.uploaded_by_id else None,
        'enviado_em': dados.iso(p.created_at),
    }


def _informe(request, r):
    return {
        'id': r.pk,
        'pessoa': {'id': r.user_id, 'nome': r.user.get_full_name() or r.user.email,
                   'setor': r.user.sector.name if r.user.sector_id else None},
        'nome_no_pdf': r.employee_name or None,
        'cpf': r.cpf or None,
        'ano_base': r.base_year,
        'exercicio': r.exercise_year,
        'total_rendimentos': str(r.total_rendimentos),
        'irrf': str(r.irrf),
        'tem_pdf': bool(r.pdf_file and r.pdf_file.name),
        'enviado_por': (r.uploaded_by.get_full_name() or r.uploaded_by.email) if r.uploaded_by_id else None,
        'enviado_em': dados.iso(r.created_at),
    }


# ── Painel ───────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def painel(request):
    """Anos com holerite/informe, os meses (com as parcelas do 13º) e o mês mais recente."""
    _admin(request)
    anos = list(Payslip.objects.values_list('year', flat=True).distinct().order_by('-year'))
    anos_informe = list(IncomeReport.objects.values_list('base_year', flat=True).distinct().order_by('-base_year'))
    ultimo = Payslip.objects.order_by('-year', '-month').values('year', 'month').first()
    agora = timezone.localdate()
    return Response({
        'anos': anos,
        'anos_informe': anos_informe,
        'meses': MESES,
        'ultimo': ultimo and {'ano': ultimo['year'], 'mes': ultimo['month']},
        'ano_atual': agora.year,
        'anos_importacao': list(range(agora.year - 2, agora.year + 2)),   # admin_import, views.py:285
        'total_holerites': Payslip.objects.count(),
        'total_informes': IncomeReport.objects.count(),
        'caminho_web': '/contracheque/admin/',
    })


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def pessoas(request):
    """Quem pode receber holerite na importação individual (admin_import, views.py:278: ativos)."""
    _admin(request)
    qs = User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name')
    return Response({'pessoas': [{'id': u.pk, 'nome': u.get_full_name() or u.email,
                                  'detalhe': u.sector.name if u.sector_id else None} for u in qs]})


# ── Holerites ────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def holerites(request):
    """?q= &ano= &mes= &assinado=1|0 &pagina= (filtros de admin_payslips, views.py:241-257)."""
    _admin(request)
    qs = Payslip.objects.select_related('user', 'user__sector', 'uploaded_by')
    p = request.query_params
    busca = (p.get('q') or '').strip()
    if busca:
        qs = qs.filter(Q(user__first_name__icontains=busca) | Q(user__last_name__icontains=busca)
                       | Q(employee_name__icontains=busca) | Q(cpf__icontains=busca))
    if (p.get('ano') or '').isdigit():
        qs = qs.filter(year=int(p['ano']))
    if (p.get('mes') or '').isdigit():
        qs = qs.filter(month=int(p['mes']))
    if p.get('assinado') in ('1', '0'):
        qs = qs.filter(signed_at__isnull=(p['assinado'] == '0'))
    total, assinados = qs.count(), qs.filter(signed_at__isnull=False).count()
    itens, meta = _pagina(request, qs.order_by('-year', '-month', 'user__first_name', 'user__last_name'))
    return Response({'resultados': [_holerite(request, h) for h in itens], **meta,
                     'resumo': {'total': total, 'assinados': assinados, 'pendentes': total - assinados}})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes([MultiPartParser, FormParser])
def importar(request):
    """{pessoa, mes, ano, pdf} → api_import_payslip (views.py:290)."""
    _admin(request)
    mes, ano = _mes_ano(request.data)
    arquivos = MultiValueDict()
    if request.FILES.get('pdf'):
        arquivos['pdf_file'] = request.FILES['pdf']
    resposta, _ = _chamar_web(request, web.api_import_payslip,
                              post={'user_id': request.data.get('pessoa') or '', 'month': mes, 'year': ano}, arquivos=arquivos)
    return _resposta_importacao(request, resposta, 'contracheque')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes([MultiPartParser, FormParser])
def importar_lote(request):
    """{mes, ano, pdfs[]} → api_bulk_import (views.py:430): um PDF por pessoa ou um PDF com várias páginas."""
    _admin(request)
    mes, ano = _mes_ano(request.data)
    arquivos = MultiValueDict({'pdf_files': _pdfs(request)})
    resposta, _ = _chamar_web(request, web.api_bulk_import, post={'month': mes, 'year': ano}, arquivos=arquivos)
    return _resposta_importacao(request, resposta, 'contracheque')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes([MultiPartParser, FormParser])
def reimportar_mes(request):
    """{mes, ano, pdf} → api_reimport_full_month_pdf (views.py:571): cria ou atualiza (e desfaz a assinatura)."""
    _admin(request)
    mes, ano = _mes_ano(request.data)
    arquivos = MultiValueDict()
    if request.FILES.get('pdf'):
        arquivos['pdf_file'] = request.FILES['pdf']
    resposta, _ = _chamar_web(request, web.api_reimport_full_month_pdf, post={'month': mes, 'year': ano}, arquivos=arquivos)
    return _resposta_importacao(request, resposta, 'contracheque')


def _redirect_com_mensagem(resposta, mensagens, padrao_ok):
    erro = next((t for n, t in mensagens if n == 'error'), None)
    if erro or resposta.status_code >= 400:
        corpo = _json(resposta) if resposta.status_code >= 400 else {}
        return Response({'erro': erro or corpo.get('error') or 'Não foi possível concluir.'},
                        status=resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': next((t for n, t in mensagens if n == 'success'), padrao_ok)})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def holerite_excluir(request, pk):
    """admin_delete_payslip (views.py:782): apaga o registro e o PDF."""
    _admin(request)
    if not Payslip.objects.filter(pk=pk).exists():
        raise Http404('Contracheque não encontrado.')
    resposta, mensagens = _chamar_web(request, web.admin_delete_payslip, pk)
    return _redirect_com_mensagem(resposta, mensagens, 'Contracheque excluído.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes([MultiPartParser, FormParser])
def holerite_reenviar(request, pk):
    """{pdf} → admin_reupload_payslip_pdf (views.py:800): troca o PDF e a assinatura volta a ser pedida."""
    _admin(request)
    if not Payslip.objects.filter(pk=pk).exists():
        raise Http404('Contracheque não encontrado.')
    arquivos = MultiValueDict()
    if request.FILES.get('pdf'):
        arquivos['pdf_file'] = request.FILES['pdf']
    resposta, mensagens = _chamar_web(request, web.admin_reupload_payslip_pdf, pk, arquivos=arquivos)
    saida = _redirect_com_mensagem(resposta, mensagens, 'PDF reenviado.')
    if saida.status_code == 200:
        saida.data['contracheque'] = _holerite(request, Payslip.objects.select_related('user', 'user__sector', 'uploaded_by').get(pk=pk))
    return saida


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def excluir_mes(request):
    """{mes, ano} → api_bulk_delete (views.py:854)."""
    _admin(request)
    mes, ano = _mes_ano(request.data)
    resposta, _ = _chamar_web(request, web.api_bulk_delete, post={'month': mes, 'year': ano})
    corpo = _json(resposta)
    if not corpo.get('success'):
        return Response({'erro': corpo.get('error') or 'Não foi possível excluir.'},
                        status=resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': corpo.get('message') or 'Excluídos.', 'excluidos': corpo.get('deleted', 0)})


# ── Acompanhamento das assinaturas ───────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def assinaturas(request):
    """?mes= &ano=: as contas do relatório de assinaturas (views.py:921-955) + quem falta."""
    _admin(request)
    mes = Payslip.mes_valido(request.query_params.get('mes'))
    try:
        ano = int(request.query_params.get('ano') or 0)
    except ValueError:
        ano = 0
    if not mes or not ano:
        ultimo = Payslip.objects.order_by('-year', '-month').values('year', 'month').first()
        if not ultimo:
            return Response({'mes': None, 'ano': None, 'vazio': True})
        mes, ano = ultimo['month'], ultimo['year']
    holerites_ = Payslip.objects.filter(month=mes, year=ano).select_related('user', 'user__sector', 'uploaded_by')
    ativos = User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name')
    com = set(holerites_.values_list('user_id', flat=True))
    total = holerites_.count()
    assinados = holerites_.filter(signed_at__isnull=False).count()
    pendentes = list(holerites_.filter(signed_at__isnull=True).order_by('user__first_name', 'user__last_name'))
    setores = sorted({h.user.sector.name for h in pendentes if h.user.sector_id})
    sem = [{'id': u.pk, 'nome': u.get_full_name() or u.email, 'setor': u.sector.name if u.sector_id else None}
           for u in ativos.exclude(id__in=com)]
    return Response({
        'mes': mes, 'ano': ano, 'competencia': f'{dict(Payslip.MONTH_CHOICES).get(mes, mes)}/{ano}',
        'total': total, 'assinados': assinados, 'nao_assinados': total - assinados,
        'percentual': round(assinados * 100 / total) if total else 0,
        'sem_contracheque': len(sem),
        'setores_pendentes': setores,
        'pendentes': [_holerite(request, h) for h in pendentes],
        'pessoas_sem_contracheque': sem,
        'relatorio': link(request, 'contracheque_relatorio', f'{ano}-{mes}'),
    })


# ── Informes de rendimentos ──────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def informes(request):
    """?q= &ano= &pagina= (filtros de admin_income_reports, views.py:1068-1081)."""
    _admin(request)
    qs = IncomeReport.objects.select_related('user', 'user__sector', 'uploaded_by')
    busca = (request.query_params.get('q') or '').strip()
    if busca:
        qs = qs.filter(Q(user__first_name__icontains=busca) | Q(user__last_name__icontains=busca)
                       | Q(employee_name__icontains=busca) | Q(cpf__icontains=busca))
    if (request.query_params.get('ano') or '').isdigit():
        qs = qs.filter(base_year=int(request.query_params['ano']))
    itens, meta = _pagina(request, qs.order_by('-base_year', 'user__first_name', 'user__last_name'))
    return Response({'resultados': [_informe(request, r) for r in itens], **meta})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes([MultiPartParser, FormParser])
def informes_importar(request):
    """{pdfs[]} → api_bulk_import_income (views.py:1106): casa cada página pelo nome."""
    _admin(request)
    resposta, _ = _chamar_web(request, web.api_bulk_import_income, arquivos=MultiValueDict({'pdf_files': _pdfs(request)}))
    return _resposta_importacao(request, resposta, 'informe')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def informe_excluir(request, pk):
    """admin_delete_income_report (views.py:1276)."""
    _admin(request)
    if not IncomeReport.objects.filter(pk=pk).exists():
        raise Http404('Informe não encontrado.')
    resposta, mensagens = _chamar_web(request, web.admin_delete_income_report, pk)
    return _redirect_com_mensagem(resposta, mensagens, 'Informe excluído.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def informes_excluir_ano(request):
    """{ano} → api_bulk_delete_income (views.py:1297)."""
    _admin(request)
    resposta, _ = _chamar_web(request, web.api_bulk_delete_income, post={'year': str(request.data.get('ano') or '')})
    corpo = _json(resposta)
    if not corpo.get('success'):
        return Response({'erro': corpo.get('error') or 'Não foi possível excluir.'},
                        status=resposta.status_code if resposta.status_code >= 400 else 400)
    n = corpo.get('deleted', 0)
    return Response({'mensagem': f'{n} informe(s) excluído(s).', 'excluidos': n})


# ── Arquivos (link assinado) ─────────────────────────────────────────────────

def _req_falsa(user, metodo='get', **kw):
    rf = RequestFactory()
    req = rf.get('/', kw.get('consulta') or {}) if metodo == 'get' else rf.post('/', kw['corpo'], content_type='application/json')
    req.user = user
    req._messages = CookieStorage(req)
    return req


@registrar('contracheque_relatorio')
def _relatorio(user, obj_id):
    """O CSV de export_signature_report (views.py:896) do mês."""
    if not web.pode_administrar(user):
        raise PermissionDenied
    ano, mes = (str(obj_id).split('-') + [''])[:2]
    resposta = web.export_signature_report(_req_falsa(user, consulta={'month': mes, 'year': ano}))
    if resposta.status_code != 200:
        raise Http404
    return io.BytesIO(resposta.content), f'relatorio_assinaturas_{ano}_{int(mes):02d}.csv', 'text/csv; charset=utf-8'


@registrar('contracheque_nao_encontrados')
def _nao_encontrados(user, obj_id):
    """A planilha de api_download_unmatched_excel (views.py:1208)."""
    if not web.pode_administrar(user):
        raise PermissionDenied
    dados_ = json.loads(obj_id)
    tipo = 'informe' if dados_.get('t') == 'informe' else 'contracheque'
    corpo = json.dumps({'unmatched': dados_.get('n') or [], 'type': tipo})
    resposta = web.api_download_unmatched_excel(_req_falsa(user, 'post', corpo=corpo))
    if resposta.status_code != 200:
        raise Http404
    return (io.BytesIO(resposta.content), f'nao_encontrados_{tipo}.xlsx',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


urlpatterns = [
    path('', painel, name='m_contracheque_gestao'),
    path('pessoas/', pessoas, name='m_contracheque_gestao_pessoas'),
    path('holerites/', holerites, name='m_contracheque_gestao_holerites'),
    path('holerites/importar/', importar, name='m_contracheque_gestao_importar'),
    path('holerites/importar-lote/', importar_lote, name='m_contracheque_gestao_importar_lote'),
    path('holerites/reimportar-mes/', reimportar_mes, name='m_contracheque_gestao_reimportar_mes'),
    path('holerites/excluir-mes/', excluir_mes, name='m_contracheque_gestao_excluir_mes'),
    path('holerites/<int:pk>/excluir/', holerite_excluir, name='m_contracheque_gestao_excluir'),
    path('holerites/<int:pk>/reenviar-pdf/', holerite_reenviar, name='m_contracheque_gestao_reenviar'),
    path('assinaturas/', assinaturas, name='m_contracheque_gestao_assinaturas'),
    path('informes/', informes, name='m_contracheque_gestao_informes'),
    path('informes/importar/', informes_importar, name='m_contracheque_gestao_informes_importar'),
    path('informes/excluir-ano/', informes_excluir_ano, name='m_contracheque_gestao_informes_excluir_ano'),
    path('informes/<int:pk>/excluir/', informe_excluir, name='m_contracheque_gestao_informe_excluir'),
]
