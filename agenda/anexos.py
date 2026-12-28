"""Anexos do dia em /agenda/ (28/12/2026): "Permita a pessoa colocar anexo no dia".

Cada pessoa guarda arquivos num dia da própria agenda. Só ela lista, abre e remove — nem o SUPERADMIN, que pode abrir a
agenda dos outros, vê os anexos. O arquivo sai sempre por aqui (o endereço do depósito nunca vai para a tela).
"""
import logging
import mimetypes
import os
import secrets
from datetime import date

from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.db import DatabaseError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .models import AnexoDia

logger = logging.getLogger(__name__)

MB = 1024 * 1024
LIMITE = 50 * MB
MAX_POR_DIA = 30
MAX_PERIODO = 100   # dias por consulta (o mês da tela tem 42)

ICONES = {
    'fa-file-image': ('jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'heic', 'heif'),
    'fa-file-pdf': ('pdf',),
    'fa-file-word': ('doc', 'docx', 'odt', 'rtf'),
    'fa-file-excel': ('xls', 'xlsx', 'xlsm', 'ods', 'csv'),
    'fa-file-powerpoint': ('ppt', 'pptx', 'odp'),
    'fa-file-video': ('mp4', 'mov', 'm4v', 'webm', '3gp'),
    'fa-file-audio': ('mp3', 'm4a', 'wav', 'ogg', 'opus', 'aac'),
    'fa-file-zipper': ('zip', 'rar', '7z'),
    'fa-file-lines': ('txt', 'md', 'xml', 'ics', 'eml', 'msg'),
}
ICONE = {ext: icone for icone, exts in ICONES.items() for ext in exts}
ACEITOS = ','.join(f'.{e}' for e in ICONE)
# Abrem na tela; o resto (e o que o navegador não mostra) só baixa.
NA_TELA = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'pdf', 'mp4', 'webm', 'm4v', 'mp3', 'm4a', 'wav', 'ogg'}


def _ext(nome):
    return os.path.splitext(nome)[1].lstrip('.').lower()


def _dia(texto):
    try:
        return date.fromisoformat((texto or '').strip())
    except ValueError:
        return None


def _erro(texto, status=400):
    return JsonResponse({'ok': False, 'erro': texto}, status=status)


def _tamanho(n):
    return f'{n / MB:.1f} MB'.replace('.', ',') if n >= MB else f'{max(1, round(n / 1024))} KB'


def para_tela(a):
    ext = _ext(a.nome)
    return {'id': a.pk, 'dia': a.dia.isoformat(), 'nome': a.nome, 'tamanho': _tamanho(a.tamanho),
            'icone': ICONE.get(ext, 'fa-file'), 'abre': ext in NA_TELA, 'url': reverse('agenda:anexo', args=[a.pk])}


@login_required
@require_GET
def lista(request):
    """Os anexos da própria pessoa no período, por dia."""
    inicio, fim = _dia(request.GET.get('inicio')), _dia(request.GET.get('fim'))
    if not inicio or not fim or fim < inicio or (fim - inicio).days > MAX_PERIODO:
        return _erro('Período inválido.')
    dias = {}
    try:
        for a in AnexoDia.objects.filter(user=request.user, dia__range=(inicio, fim)):
            dias.setdefault(a.dia.isoformat(), []).append(para_tela(a))
    except DatabaseError:   # servidor com o código novo e a tabela ainda por criar
        logger.exception('Agenda: anexos do dia indisponíveis')
        return _erro('Os anexos não estão disponíveis agora.', 503)
    return JsonResponse({'ok': True, 'dias': dias})


@login_required
@require_POST
def enviar(request):
    """Um arquivo por vez (a tela mostra o andamento de cada um)."""
    dia, arquivo = _dia(request.POST.get('dia')), request.FILES.get('arquivo')
    if not dia:
        return _erro('Escolha o dia do anexo.')
    if not arquivo:
        return _erro('Escolha um arquivo.')
    nome = os.path.basename(arquivo.name or '').strip()
    ext = _ext(nome)
    if ext not in ICONE:
        return _erro(f'"{nome}": esse tipo de arquivo não dá para anexar. Use imagem, PDF, Word, Excel, PowerPoint, '
                     'vídeo, áudio, texto ou ZIP.')
    if not arquivo.size:
        return _erro(f'"{nome}" está vazio.')
    if arquivo.size > LIMITE:
        return _erro(f'"{nome}" tem {_tamanho(arquivo.size)} e o limite é {_tamanho(LIMITE)}.')
    if len(nome) > 200:
        nome = f'{nome[:199 - len(ext)]}.{ext}'
    try:
        if AnexoDia.objects.filter(user=request.user, dia=dia).count() >= MAX_POR_DIA:
            return _erro(f'Este dia já tem {MAX_POR_DIA} anexos. Remova algum para colocar outro.')
        a = AnexoDia(user=request.user, dia=dia, nome=nome, tamanho=arquivo.size)
        a.arquivo.save(f'{secrets.token_hex(16)}/arquivo.{ext}', arquivo, save=False)
        try:
            a.save()
        except Exception:
            default_storage.delete(a.arquivo.name)
            raise
    except Exception:  # noqa: BLE001 — depósito fora do ar ou tabela por criar
        logger.exception('Agenda: anexo do dia não foi guardado')
        return _erro(f'Não deu para guardar "{nome}" agora. Tente de novo em instantes.', 502)
    return JsonResponse({'ok': True, 'anexo': para_tela(a)})


@login_required
@require_GET
def abrir(request, pk):
    a = get_object_or_404(AnexoDia, pk=pk, user=request.user)
    try:
        arquivo = a.arquivo.open('rb')
    except Exception:  # noqa: BLE001
        raise Http404('Arquivo não encontrado.')
    baixar = bool(request.GET.get('baixar')) or _ext(a.nome) not in NA_TELA
    r = FileResponse(arquivo, as_attachment=baixar, filename=a.nome,
                     content_type=mimetypes.guess_type(a.nome)[0] or 'application/octet-stream')
    r['Cache-Control'] = 'private, max-age=3600'
    r['X-Content-Type-Options'] = 'nosniff'
    return r


@login_required
@require_POST
def remover(request, pk):
    a = get_object_or_404(AnexoDia, pk=pk, user=request.user)
    caminho = a.arquivo.name
    a.delete()
    try:
        default_storage.delete(caminho)
    except Exception:  # noqa: BLE001 — o registro já saiu; o arquivo solto não aparece para ninguém
        logger.exception('Agenda: o arquivo do anexo removido ficou no depósito')
    return JsonResponse({'ok': True})
