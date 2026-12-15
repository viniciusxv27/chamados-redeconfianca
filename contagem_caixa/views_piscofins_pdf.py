"""PIS/Cofins · baixar as notas em PDF: uma, as marcadas ou todas da lista (14/12/2026)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone

from . import pdf_notas
from .models import DocumentoPisCofins, NotaRecebida
from .views_piscofins import _competencia, _consulta, _liberado, _notas_sefaz, _voltar

MAXIMO = 500   # o mesmo teto da lista na tela


def _arquivo(nome, conteudo, tipo='application/pdf'):
    resposta = HttpResponse(conteudo, content_type=tipo)
    nome = ''.join(c for c in nome if c.isprintable() and c not in '"\\/')
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta


@login_required
@_liberado
def nota_pdf(request, pk):
    """DANFE da NF-e ou DANFSe da NFS-e."""
    nota = get_object_or_404(NotaRecebida, pk=pk)
    try:
        return _arquivo(*pdf_notas.pdf_da_nota(nota))
    except pdf_notas.SemPdf as exc:
        messages.error(request, f'Não dá para gerar o PDF da nota {nota.numero}: {exc}.')
        return redirect('contagem_caixa:piscofins_nota', pk)


@login_required
@_liberado
def documento_pdf(request, pk):
    documento = get_object_or_404(DocumentoPisCofins.objects.prefetch_related('notas_sefaz'), pk=pk)
    try:
        return _arquivo(*pdf_notas.pdf_do_documento(documento))
    except pdf_notas.SemPdf as exc:
        messages.error(request, f'Não dá para gerar o PDF deste documento: {exc}.')
        return _voltar(request, documento.competencia)


@login_required
@_liberado
def pdfs(request):
    """Um .zip com o PDF de cada nota: as marcadas (POST ``notas``) ou as da aba aberta, com os filtros dela (GET).

    A que não tem PDF não trava o pacote: vai para o "NOTAS SEM PDF.txt", com o motivo. Uma nota marcada só baixa
    o PDF direto, sem .zip.
    """
    competencia = _competencia(request.POST.get('competencia') or request.GET.get('competencia'))
    if competencia is None:
        messages.error(request, 'Escolha a competência.')
        return redirect('financeiro:piscofins')
    voltar = reverse('financeiro:piscofins') + '?' + request.GET.urlencode()
    if request.method == 'POST':
        ids = [int(x) for x in request.POST.getlist('notas') if x.isdigit()][:MAXIMO]
        itens, gerar, aba = NotaRecebida.objects.filter(pk__in=ids).order_by('emissao', 'id'), pdf_notas.pdf_da_nota, 'selecionadas'
        voltar = reverse('financeiro:piscofins') + f'?competencia={competencia:%Y-%m}&visao=sefaz'
    elif request.GET.get('visao') == 'sefaz':
        itens, gerar, aba = (_notas_sefaz(request, competencia)[3].order_by('emissao', 'id')[:MAXIMO],
                             pdf_notas.pdf_da_nota, 'sefaz')
    else:
        itens, gerar, aba = (_consulta(competencia, request)[0].select_related('fornecedor').prefetch_related('notas_sefaz')
                             .order_by('criado_em', 'id')[:MAXIMO], pdf_notas.pdf_do_documento, 'lancados')
    prontos, faltas = [], []
    for item in itens:
        try:
            prontos.append(gerar(item))
        except pdf_notas.SemPdf as exc:
            quem = item.emitente_nome if isinstance(item, NotaRecebida) else item.fornecedor.razao_social
            faltas.append(f'{item.numero or "sem número"} · {quem} · R$ {item.valor}: {exc}')
    if not prontos:
        messages.error(request, 'Nenhuma destas notas tem PDF para baixar'
                       + (f': {faltas[0].split(": ", 1)[-1]}.' if faltas else '.'))
        return redirect(voltar)
    if request.method == 'POST' and len(prontos) == 1 and not faltas:
        return _arquivo(*prontos[0])
    return _arquivo(f'notas_pdf_{aba}_{competencia:%Y-%m}.zip', pdf_notas.zipar(prontos, faltas), 'application/zip')
