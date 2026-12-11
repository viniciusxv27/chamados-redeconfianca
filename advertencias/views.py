"""Telas do módulo de Advertências (/advertencias/).

Só o SUPERADMIN e os gestores que ele escolher entram; para os demais a página não existe (404).
"""
import io
import logging
from datetime import date
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import servicos
from .models import Advertencia, GestorAdvertencias
from .permissoes import e_superadmin, pode_gerir_gestores, pode_ver

logger = logging.getLogger(__name__)
User = get_user_model()
A = Advertencia

TAMANHO_MAXIMO = 15 * 1024 * 1024
EXTENSOES = ('.pdf', '.jpg', '.jpeg', '.png', '.doc', '.docx')


def gestor_required(view):
    @login_required
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not pode_ver(request.user):
            raise Http404('Página não encontrada')
        return view(request, *args, **kwargs)
    return _view


def _nome(user):
    return (user.get_full_name() or user.email) if user else ''


def _data(valor):
    try:
        return date.fromisoformat((valor or '').strip())
    except ValueError:
        return None


def _ctx(request, **extra):
    ctx = {'is_superadmin': e_superadmin(request.user), 'motivos': A.MOTIVOS, 'status_opcoes': A.STATUS,
           'hoje': timezone.localdate()}
    ctx.update(extra)
    return ctx


def _colaboradores(incluir=None):
    qs = User.objects.filter(is_active=True)
    if incluir:
        qs = User.objects.filter(Q(is_active=True) | Q(pk=incluir))
    return qs.select_related('sector').order_by('first_name', 'last_name')


# ---------------------------------------------------------------------------
# Lista
# ---------------------------------------------------------------------------
def _filtrar(request):
    g = request.GET
    qs = A.objects.select_related('colaborador', 'colaborador__sector', 'ticket', 'solicitante',
                                  'documento_anexo', 'assinado_anexo')
    if g.get('status') in dict(A.STATUS):
        qs = qs.filter(status=g['status'])
    if g.get('motivo') in dict(A.MOTIVOS):
        qs = qs.filter(motivo=g['motivo'])
    de, ate = _data(g.get('de')), _data(g.get('ate'))
    if de:
        qs = qs.filter(solicitada_em__date__gte=de)
    if ate:
        qs = qs.filter(solicitada_em__date__lte=ate)
    lista = list(qs)
    busca = servicos.sem_acento(g.get('q') or '').lower().strip()
    if busca:
        lista = [a for a in lista if busca in servicos.sem_acento(
            f'{a.nome} {a.loja} {a.filial} {a.motivo_texto} {a.ticket_id or ""}').lower()]
    loja = (g.get('loja') or '').strip()
    if loja:
        lista = [a for a in lista if a.loja == loja]
    servicos.marcar_reincidencia(lista)
    if g.get('reincidente') == '1':
        lista = [a for a in lista if a.reincidente]
    return lista


@gestor_required
def lista(request):
    try:
        with transaction.atomic():
            novos = servicos.sincronizar()
        if novos:
            messages.info(request, f'{novos} chamado(s) de advertência trazido(s) para o módulo.')
    except Exception:  # noqa: BLE001 — a lista abre mesmo se a importação falhar
        logger.exception('Advertências: falha ao trazer os chamados')
    advertencias = _filtrar(request)
    if request.GET.get('exportar') == 'xlsx':
        return _exportar(advertencias)
    todas = list(A.objects.values_list('status', flat=True))
    resumo = {
        'total': len(todas),
        'solicitadas': todas.count(A.SOLICITADA),
        'enviadas': todas.count(A.DOCUMENTO_ENVIADO),
        'assinadas': todas.count(A.ASSINADA),
        'reincidentes': sum(1 for a in servicos.marcar_reincidencia(
            list(A.objects.exclude(status=A.CANCELADA).only('id', 'colaborador_id', 'colaborador_nome', 'motivo',
                                                           'solicitada_em'))) if a.reincidente),
    }
    lojas = sorted({a.loja for a in A.objects.select_related('colaborador__sector') if a.loja})
    return render(request, 'advertencias/lista.html', _ctx(
        request, advertencias=advertencias, resumo=resumo, lojas=lojas, f=request.GET,
        query=request.GET.urlencode()))


def _exportar(advertencias):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = 'Advertências'
    cab = ['Nº', 'Colaborador', 'Loja', 'Filial (CNPJ)', 'Motivo', 'Data da ocorrência', 'Data prevista',
           'Status', 'Reincidência', 'Advertência verbal anterior', 'Solicitada em', 'Solicitada por', 'Chamado',
           'Documento assinado']
    ws.append(cab)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='B91C1C')
    for a in advertencias:
        verbal = 'Sim' if a.verbal_anterior else 'Não'
        if a.verbal_anterior and a.verbal_data:
            verbal += f' ({a.verbal_data:%d/%m/%Y})'
        ws.append([
            a.pk, a.nome, a.loja, a.filial, a.motivo_texto, a.data_ocorrencia, a.data_prevista,
            a.get_status_display(), f'{a.numero}ª advertência' if a.reincidente else 'Primeira',
            verbal, timezone.localtime(a.solicitada_em).replace(tzinfo=None), _nome(a.solicitante),
            f'#{a.ticket_id}' if a.ticket_id else '', a.assinado[1] or '',
        ])
    for linha in ws.iter_rows(min_row=2):
        for c in (linha[5], linha[6]):
            c.number_format = 'DD/MM/YYYY'
        linha[10].number_format = 'DD/MM/YYYY HH:MM'
    for col, largura in zip('ABCDEFGHIJKLMN', (6, 34, 24, 20, 30, 14, 14, 18, 16, 24, 17, 28, 10, 34)):
        ws.column_dimensions[col].width = largura
    ws.freeze_panes = 'A2'
    buf = io.BytesIO()
    wb.save(buf)
    resposta = HttpResponse(buf.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="advertencias-{timezone.localdate():%Y-%m-%d}.xlsx"'
    return resposta


# ---------------------------------------------------------------------------
# Detalhe, edição e anexos
# ---------------------------------------------------------------------------
@gestor_required
def importar(request):
    """Importar a planilha modelo de advertências: prévia primeiro, depois só as linhas marcadas (10/12/2026)."""
    chave = 'advertencias_importacao'
    if request.method == 'POST' and request.POST.get('confirmar'):
        linhas = request.session.pop(chave, None)
        if not linhas:
            messages.error(request, 'A prévia expirou: envie a planilha de novo.')
            return redirect('advertencias:importar')
        escolhidas = set(request.POST.getlist('linhas'))
        criadas = servicos.importar_linhas([l for l in linhas if str(l['linha']) in escolhidas], request.user)
        messages.success(request, f'{criadas} advertência(s) importada(s) da planilha.')
        return redirect('advertencias:lista')
    linhas = None
    if request.method == 'POST':
        arquivo = request.FILES.get('arquivo')
        if not arquivo or not arquivo.name.lower().endswith(('.xlsx', '.xlsm')) or arquivo.size > TAMANHO_MAXIMO:
            messages.error(request, 'Envie a planilha modelo em Excel (.xlsx), com até 15 MB.')
        else:
            try:
                linhas = servicos.ler_planilha(arquivo)
            except servicos.PlanilhaInvalida as exc:
                messages.error(request, str(exc))
            else:
                request.session[chave] = linhas
                if not linhas:
                    messages.warning(request, 'A planilha não tem nenhuma advertência preenchida.')
    resumo = None
    if linhas:
        resumo = {'total': len(linhas), 'novas': sum(1 for l in linhas if l['marcada']),
                  'repetidas': sum(1 for l in linhas if l['repetida']), 'erros': sum(1 for l in linhas if l['erro']),
                  'sem_cadastro': sum(1 for l in linhas if not l['colaborador_id'] and not l['erro'])}
    return render(request, 'advertencias/importar.html', _ctx(
        request, linhas=linhas, resumo=resumo, status_nomes=dict(A.STATUS), tipos_nomes=dict(A.TIPOS)))


@gestor_required
def detalhe(request, pk):
    adv = get_object_or_404(A.objects.select_related('colaborador', 'colaborador__sector', 'ticket', 'solicitante',
                                                     'documento_anexo', 'assinado_anexo'), pk=pk)
    servicos.marcar_reincidencia([adv])
    historico = servicos.historico_do_colaborador(adv)
    servicos.marcar_reincidencia(historico)
    eventos = list(adv.eventos.select_related('autor'))
    return render(request, 'advertencias/detalhe.html', _ctx(
        request, adv=adv, historico=historico, eventos=eventos,
        colaboradores=_colaboradores(adv.colaborador_id)))


def _form(request, adv, titulo):
    # Cancelar tem botão próprio (com motivo, no detalhe): o formulário não cancela nem reativa.
    opcoes = [(v, r) for v, r in A.STATUS if v != A.CANCELADA] if adv.status != A.CANCELADA else \
        [(A.CANCELADA, 'Cancelada')]
    return render(request, 'advertencias/form.html', _ctx(
        request, adv=adv, titulo=titulo, colaboradores=_colaboradores(adv.colaborador_id if adv.pk else None),
        dados=request.POST if request.method == 'POST' else None, status_opcoes=opcoes))


@gestor_required
def nova(request):
    adv = A(origem='MODULO')
    if request.method != 'POST':
        return _form(request, adv, 'Nova advertência')
    try:
        with transaction.atomic():
            servicos.preencher(adv, request.POST)
            adv.solicitante = request.user
            adv.criado_por = request.user
            adv.solicitada_em = timezone.now()
            status = request.POST.get('status') or A.SOLICITADA
            adv.status = status if status in dict(A.STATUS) and status != A.CANCELADA else A.SOLICITADA
            adv.observacao = (request.POST.get('observacao') or '').strip()
            if request.POST.get('abrir_chamado') == '1':
                servicos.abrir_chamado(adv, request.user)
            adv.save()
            servicos.registrar(adv, request.user, servicos.E.CRIADA, 'Lançada no módulo de Advertências'
                               + (f' com o chamado #{adv.ticket_id} aberto para o DP.' if adv.ticket_id else '.'))
            for tipo in ('documento', 'assinado'):
                arquivo = request.FILES.get(tipo)
                if arquivo:
                    _validar_arquivo(arquivo)
                    servicos.anexar(adv, arquivo, tipo, request.user)
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
        return _form(request, adv, 'Nova advertência')
    if adv.ticket_id:
        messages.success(request, f'Advertência registrada e chamado #{adv.ticket_id} aberto para o DP.')
    else:
        messages.success(request, 'Advertência registrada.')
    return redirect('advertencias:detalhe', pk=adv.pk)


@gestor_required
def editar(request, pk):
    adv = get_object_or_404(A.objects.select_related('colaborador', 'ticket'), pk=pk)
    if request.method != 'POST':
        return _form(request, adv, f'Editar advertência nº {adv.pk}')
    try:
        with transaction.atomic():
            antes = servicos.foto(adv)
            servicos.preencher(adv, request.POST)
            status = request.POST.get('status')
            if status in dict(A.STATUS) and A.CANCELADA not in (status, adv.status):
                adv.status = status
            adv.observacao = (request.POST.get('observacao') or '').strip()
            adv.save()
            mudou = servicos.diferencas(adv, antes)
            if mudou:
                servicos.registrar(adv, request.user, servicos.E.EDITADA, '', mudou)
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
        return _form(request, adv, f'Editar advertência nº {adv.pk}')
    messages.success(request, 'Advertência atualizada.')
    return redirect('advertencias:detalhe', pk=adv.pk)


def _validar_arquivo(arquivo):
    nome = (arquivo.name or '').lower()
    if not nome.endswith(EXTENSOES):
        raise servicos.Invalido('Envie PDF, imagem (JPG/PNG) ou Word.')
    if arquivo.size > TAMANHO_MAXIMO:
        raise servicos.Invalido('Arquivo grande demais (máximo 15 MB).')


@gestor_required
@require_POST
def anexar(request, pk):
    adv = get_object_or_404(A.objects.select_related('ticket'), pk=pk)
    tipo = request.POST.get('tipo')
    arquivo = request.FILES.get('arquivo')
    if tipo not in ('documento', 'assinado') or not arquivo:
        messages.error(request, 'Escolha o arquivo.')
        return redirect('advertencias:detalhe', pk=pk)
    try:
        _validar_arquivo(arquivo)
        with transaction.atomic():
            servicos.anexar(adv, arquivo, tipo, request.user)
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
        return redirect('advertencias:detalhe', pk=pk)
    messages.success(request, 'Documento para assinatura anexado.' if tipo == 'documento'
                     else 'Advertência assinada anexada.')
    return redirect('advertencias:detalhe', pk=pk)


@gestor_required
@require_POST
def cancelar(request, pk):
    """Gestor do módulo ou SUPERADMIN cancela: a advertência fica, como cancelada (09/12/2026)."""
    adv = get_object_or_404(A, pk=pk)
    try:
        with transaction.atomic():
            servicos.cancelar(adv, request.user, request.POST.get('motivo'))
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, 'Advertência cancelada. Ela continua no módulo, como cancelada, e não conta na reincidência.')
    return redirect('advertencias:detalhe', pk=pk)


@gestor_required
@require_POST
def excluir(request, pk):
    """SUPERADMIN exclui de vez (11/12/2026): some do módulo, com histórico e arquivos."""
    if not e_superadmin(request.user):
        raise Http404('Página não encontrada')
    adv = get_object_or_404(A, pk=pk)
    try:
        with transaction.atomic():
            numero = servicos.excluir(adv, request.user, request.POST.get('motivo'))
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
        return redirect('advertencias:detalhe', pk=pk)
    messages.success(request, f'Advertência nº {numero} excluída de vez. Ela não volta pelo chamado de origem.')
    return redirect('advertencias:lista')


@gestor_required
@require_POST
def reativar(request, pk):
    adv = get_object_or_404(A, pk=pk)
    try:
        with transaction.atomic():
            servicos.reativar(adv, request.user, request.POST.get('motivo'))
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, 'Advertência reativada.')
    return redirect('advertencias:detalhe', pk=pk)


# ---------------------------------------------------------------------------
# Gestores (lista do SUPERADMIN)
# ---------------------------------------------------------------------------
@gestor_required
def gestores(request):
    if not pode_gerir_gestores(request.user):
        messages.error(request, 'Só o SUPERADMIN escolhe os gestores de advertências.')
        return redirect('advertencias:lista')
    if request.method == 'POST':
        valor = request.POST.get('user') or ''
        escolhido = User.objects.filter(pk=int(valor), is_active=True).first() if valor.isdigit() else None
        if not escolhido:
            messages.error(request, 'Escolha a pessoa.')
        elif e_superadmin(escolhido):
            messages.info(request, f'{_nome(escolhido)} já é SUPERADMIN e vê as advertências.')
        else:
            _, criado = GestorAdvertencias.objects.get_or_create(
                user=escolhido, defaults={'liberado_por': request.user,
                                          'observacao': (request.POST.get('observacao') or '').strip()[:200]})
            messages.success(request, f'{_nome(escolhido)} agora é gestor(a) das advertências.' if criado
                             else 'Esta pessoa já estava na lista.')
        return redirect('advertencias:gestores')
    liberados = list(GestorAdvertencias.objects.select_related('user', 'user__sector', 'liberado_por'))
    candidatos = (User.objects.filter(is_active=True).exclude(pk__in=[g.user_id for g in liberados])
                  .select_related('sector').order_by('first_name', 'last_name'))
    return render(request, 'advertencias/gestores.html', _ctx(request, liberados=liberados, candidatos=candidatos))


@gestor_required
@require_POST
def gestor_remover(request, pk):
    if not pode_gerir_gestores(request.user):
        messages.error(request, 'Só o SUPERADMIN escolhe os gestores de advertências.')
        return redirect('advertencias:lista')
    gestor = get_object_or_404(GestorAdvertencias.objects.select_related('user'), pk=pk)
    nome = _nome(gestor.user)
    gestor.delete()
    messages.success(request, f'{nome} não é mais gestor(a) das advertências.')
    return redirect('advertencias:gestores')
