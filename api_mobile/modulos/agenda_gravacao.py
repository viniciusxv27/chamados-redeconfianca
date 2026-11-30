"""Agenda no app — gravar/enviar o áudio da reunião e as ações da ata que antes ficavam no portal.

Nada de regra nova: cada endpoint roda a própria view do portal (agenda/views.py) com a pessoa do token.

- Gravar no celular e enviar arquivo de áudio: o app manda o áudio em pedaços para
  ``api_transcription_upload_chunk`` (agenda/views.py:1712 — a sessão nasce no 1º pedaço, só do dono) e
  fecha com ``api_transcription_upload_finalize`` (:1786 — confere as partes e põe para processar). É o
  mesmo caminho do "Enviar arquivo" grande da web (templates/agenda/transcription_new.html:778, fatias de
  bytes do mesmo arquivo coladas de volta na montagem, :1572). A IA roda no servidor, como na web.
- Pendências (gravações abertas e processando da pessoa): ``api_transcricoes_pendentes`` (:1906).
- Andamento: ``api_transcription_status`` (:2740, inclui "processamento sem sinal").
- Reprocessar / "Encerrar agora e processar" / "Retranscrever com texto bruto":
  ``api_transcription_reprocess`` (:2931 — dono ou SUPERADMIN, ``_manageable_transcriptions_for_user``).
- Descartar gravação: ``api_transcription_discard`` (:1939 — dono ou SUPERADMIN; só em gravação/erro sem texto).
- Agendar evento sugerido: ``api_transcription_schedule`` (:2780 — só o dono).
- Texto completo e áudio original: quem vê a ata (``_visible_transcriptions_for_user``, :151), como na
  página da ata (templates/agenda/transcription_detail.html:367 e :559).
"""
import json
import os

from django.contrib.messages.storage.base import BaseStorage
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

# O app lê o áudio em fatias deste tamanho (a web usa 8 MB; no celular, menos memória por vez).
TAMANHO_DA_PARTE = 4 * 1024 * 1024
# Texto da transcrição no app: além disso a tela trava; o resto fica para o compartilhar do texto.
LIMITE_TEXTO = 400_000


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes([permissao('agenda')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _web():
    from agenda import views as web
    return web


class _SemMensagens(BaseStorage):
    """As views JSON da agenda não usam messages; se alguma usar, nada vai para a sessão."""

    def _get(self, *args, **kwargs):
        return [], True

    def _store(self, messages, response, *args, **kwargs):
        return []


def _chamar(request, view, *args, metodo='POST', post=None, arquivos=None, corpo_json=None):
    """Roda a view JSON do portal com a pessoa do token. Devolve (status, dict)."""
    dj = request._request
    dj.user = request.user
    dj.method = metodo
    dj.META['REQUEST_METHOD'] = metodo
    corpo = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if valor is not None and valor != '':
            corpo[chave] = str(valor)
    if metodo == 'POST':
        dj.POST = corpo
    else:
        dj.GET = corpo
    pasta = MultiValueDict()
    for chave, valor in (arquivos or {}).items():
        pasta.setlist(chave, [valor])
    dj._files = pasta
    dj._body = json.dumps(corpo_json if corpo_json is not None else {}).encode('utf-8')
    dj.META['CONTENT_TYPE'] = 'application/json'
    dj._messages = _SemMensagens(dj)
    resposta = view(dj, *args)
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    return resposta.status_code, conteudo if isinstance(conteudo, dict) else {}


def _erro(conteudo, codigo, padrao):
    texto = conteudo.get('error') or padrao
    return Response({'erro': texto, **({'sessao_expirada': True} if conteudo.get('sessao_expirada') else {})},
                    status=codigo if codigo >= 400 else status.HTTP_400_BAD_REQUEST)


def _dados(request):
    d = request.data
    return d if hasattr(d, 'get') else {}


def _papeis(valor):
    """O app manda a lista; a view espera o JSON em texto (o mesmo campo hidden da web)."""
    if isinstance(valor, list):
        return json.dumps(valor)
    return valor if isinstance(valor, str) else ''


# ── Gravar / enviar áudio ────────────────────────────────────────────────────

@_api()
def gravacao_opcoes(request):
    """O que a tela de gravar precisa: papéis dos participantes (PARTICIPANT_ROLE_ICON_MAP, agenda/views.py:307),
    o tamanho da fatia e o evento ligado (só se a pessoa pode ligar a ata a ele: ``_evento_para_transcricao``, :1623)."""
    web = _web()
    evento = web._evento_para_transcricao(request.user, request.query_params.get('evento'))
    return Response({
        'papeis': list(web.PARTICIPANT_ROLE_ICON_MAP.keys()),
        'tamanho_da_parte': TAMANHO_DA_PARTE,
        'evento': {'id': evento.pk, 'titulo': evento.title} if evento else None,
    })


@_api(('POST',))
def gravacao_parte(request):
    """Um pedaço do áudio → ``api_transcription_upload_chunk`` (o mesmo índice reenviado substitui o anterior)."""
    d = _dados(request)
    audio = request.FILES.get('audio')
    if not audio:
        return Response({'erro': 'Nenhum pedaço de áudio enviado.'}, status=status.HTTP_400_BAD_REQUEST)
    codigo, conteudo = _chamar(request, _web().api_transcription_upload_chunk, post={
        'upload_id': d.get('upload_id'),
        'chunk_index': d.get('chunk_index'),
        'total_chunks': d.get('total_chunks'),
        'origem': d.get('origem') or 'gravador',
        'title': d.get('titulo'),
        'event_id': d.get('evento'),
        'participant_roles': _papeis(d.get('papeis')),
    }, arquivos={'audio': audio})
    if codigo != 200 or not conteudo.get('received'):
        return _erro(conteudo, codigo, 'O pedaço do áudio não foi guardado. Tente de novo.')
    return Response({'recebido': True, 'indice': conteudo.get('chunk_index'),
                     'transcricao_id': conteudo.get('transcription_id')})


@_api(('POST',))
def gravacao_finalizar(request):
    """Fecha a gravação → ``api_transcription_upload_finalize`` (idempotente; o processamento é no servidor)."""
    d = _dados(request)
    codigo, conteudo = _chamar(request, _web().api_transcription_upload_finalize, post={
        'upload_id': d.get('upload_id'),
        'total_chunks': d.get('total_chunks'),
        'title': d.get('titulo'),
        'participant_roles': _papeis(d.get('papeis')),
        'duration_seconds': d.get('duracao_segundos'),
        'event_id': d.get('evento'),
    })
    if codigo not in (200, 202) or not conteudo.get('id'):
        return _erro(conteudo, codigo, 'Não deu para começar o processamento. Tente de novo.')
    return Response({
        'id': conteudo['id'],
        'status': conteudo.get('status'),
        'mensagem': conteudo.get('message') or '',
        'partes_faltando': conteudo.get('missing_chunks') or 0,
        'partes_recebidas': conteudo.get('parts_received') or 0,
    }, status=status.HTTP_202_ACCEPTED if codigo == 202 else status.HTTP_200_OK)


@_api()
def gravacao_pendentes(request):
    """Gravações abertas e processamentos da pessoa (o quadro de pendências de /agenda/transcricoes/nova/)."""
    codigo, conteudo = _chamar(request, _web().api_transcricoes_pendentes, metodo='GET')
    if codigo != 200:
        return _erro(conteudo, codigo, 'Não deu para ver as pendências.')
    return Response({'pendentes': [{
        'id': p.get('id'),
        'titulo': p.get('title'),
        'status': p.get('status'),
        'origem': p.get('origem'),
        'evento_id': p.get('event_id'),
        'partes_recebidas': p.get('partes_recebidas') or 0,
        'ultima_parte_em': p.get('ultima_parte_em'),
        'criada_em': p.get('criado_em'),
        'etapa_rotulo': p.get('etapa_rotulo') or None,
        'tentativas': p.get('tentativas') or 0,
        'finalizada_automaticamente': bool(p.get('finalizada_automaticamente')),
        'progresso_pct': p.get('progresso_pct') or 0,
    } for p in conteudo.get('pendentes') or []]})


# ── Ações da ata ─────────────────────────────────────────────────────────────

@_api()
def andamento(request, pk):
    """``api_transcription_status``: etapa, % e "sem sinal" (o portal sugere reiniciar)."""
    codigo, conteudo = _chamar(request, _web().api_transcription_status, pk, metodo='GET')
    if codigo != 200:
        return _erro(conteudo, codigo, 'Transcrição não encontrada.')
    return Response({
        'id': conteudo.get('id'),
        'status': conteudo.get('status'),
        'erro': conteudo.get('error_message') or None,
        'parado': bool(conteudo.get('is_stale')),
        'segundos_sem_sinal': conteudo.get('stale_seconds') or 0,
        'etapa_rotulo': conteudo.get('etapa_rotulo') or None,
        'tentativas': conteudo.get('tentativas') or 0,
        'aguardando_nova_tentativa': bool(conteudo.get('aguardando_nova_tentativa')),
        'partes_recebidas': conteudo.get('partes_recebidas') or 0,
        'ultima_parte_em': conteudo.get('ultima_parte_em'),
        'finalizada_automaticamente': bool(conteudo.get('finalizada_automaticamente')),
        'progresso_pct': conteudo.get('progresso_pct') or 0,
    })


@_api(('POST',))
def reprocessar(request, pk):
    """``api_transcription_reprocess``: "Retranscrever", "Reiniciar processamento", "Encerrar agora e processar"
    e, com ``texto_bruto``, "Retranscrever com texto bruto" (force_raw + raw_text, como o botão da web)."""
    d = _dados(request)
    corpo = {}
    texto = d.get('texto_bruto')
    if isinstance(texto, str) and texto.strip():
        corpo = {'force_raw': True, 'raw_text': texto}
    codigo, conteudo = _chamar(request, _web().api_transcription_reprocess, pk, corpo_json=corpo)
    if codigo not in (200, 202) or not conteudo.get('ok'):
        return _erro(conteudo, codigo, 'Não deu para reprocessar.')
    return Response({'ok': True, 'mensagem': conteudo.get('message') or 'Reprocessamento iniciado.'},
                    status=status.HTTP_202_ACCEPTED)


@_api(('POST',))
def descartar(request, pk):
    """``api_transcription_discard``: apaga a gravação que não vai ser processada (e as partes)."""
    codigo, conteudo = _chamar(request, _web().api_transcription_discard, pk)
    if codigo != 200 or not conteudo.get('ok'):
        return _erro(conteudo, codigo, 'Não deu para descartar.')
    return Response({'ok': True, 'mensagem': 'Gravação descartada.'})


@_api(('POST',))
def agendar(request, pk):
    """``api_transcription_schedule``: cria na MINHA agenda o evento sugerido pela IA (só o dono da ata).

    ``indice`` aponta o evento sugerido (título/descrição vêm de lá, como o botão da web, que manda os
    dois do próprio ``suggested_events``); ``inicio`` é a data e hora local (AAAA-MM-DDTHH:MM)."""
    web = _web()
    t = get_object_or_404(web._visible_transcriptions_for_user(request.user), pk=pk)
    d = _dados(request)
    sugeridos = [e for e in (t.suggested_events or []) if isinstance(e, dict)]
    try:
        indice = int(d.get('indice'))
    except (TypeError, ValueError):
        indice = -1
    sugerido = sugeridos[indice] if 0 <= indice < len(sugeridos) else {}
    pedido = d.get('titulo') if isinstance(d.get('titulo'), str) else ''
    titulo = (pedido or str(sugerido.get('title') or '')).strip()
    descricao = d.get('descricao') if isinstance(d.get('descricao'), str) else ''
    try:
        duracao = int(d.get('duracao_minutos') or 60)
    except (TypeError, ValueError):
        duracao = 60
    codigo, conteudo = _chamar(request, web.api_transcription_schedule, pk, corpo_json={
        'title': titulo or 'Evento da transcrição',
        'description': descricao or str(sugerido.get('description') or ''),
        'start': d.get('inicio') or '',
        'duration_minutes': max(5, min(duracao, 24 * 60)),
    })
    if codigo != 200 or not conteudo.get('ok'):
        return _erro(conteudo, codigo, 'Não deu para agendar.')
    return Response({'ok': True, 'evento_id': conteudo.get('event_id'), 'mensagem': conteudo.get('message') or ''})


@_api()
def texto(request, pk):
    """Transcrição completa (formatada) e texto bruto — a mesma caixa "Transcrição Completa" da ata."""
    t = get_object_or_404(_web()._visible_transcriptions_for_user(request.user), pk=pk)
    formatada = t.formatted_transcription or ''
    bruto = t.raw_transcription or ''
    return Response({
        'formatada': formatada[:LIMITE_TEXTO],
        'bruto': bruto[:LIMITE_TEXTO],
        'cortado': len(formatada) > LIMITE_TEXTO or len(bruto) > LIMITE_TEXTO,
    })


@_api()
def audio(request, pk):
    """Link assinado do áudio original (o player "Áudio Original" da ata)."""
    t = get_object_or_404(_web()._visible_transcriptions_for_user(request.user), pk=pk)
    if not t.audio_file:
        raise Http404('Esta ata não tem áudio guardado.')
    return Response({'url': link(request, 'agenda_audio', t.pk), 'nome': _nome_do_audio(t)})


def _nome_do_audio(t):
    ext = os.path.splitext(t.audio_file.name or '')[1].lower() or '.webm'
    return f'reuniao-{t.pk}{ext}'


_TIPOS_DE_AUDIO = {'.m4a': 'audio/mp4', '.mp4': 'audio/mp4', '.mp3': 'audio/mpeg', '.wav': 'audio/wav',
                   '.ogg': 'audio/ogg', '.webm': 'audio/webm', '.aac': 'audio/aac', '.caf': 'audio/x-caf'}


@registrar('agenda_audio')
def _arquivo_do_audio(user, obj_id):
    t = _web()._visible_transcriptions_for_user(user).get(pk=int(obj_id))
    if not t.audio_file:
        raise Http404
    ext = os.path.splitext(t.audio_file.name or '')[1].lower()
    return t.audio_file, _nome_do_audio(t), _TIPOS_DE_AUDIO.get(ext, 'application/octet-stream')


urlpatterns = [
    path('transcricoes/gravacao/opcoes/', gravacao_opcoes, name='agenda_gravacao_opcoes'),
    path('transcricoes/gravacao/parte/', gravacao_parte, name='agenda_gravacao_parte'),
    path('transcricoes/gravacao/finalizar/', gravacao_finalizar, name='agenda_gravacao_finalizar'),
    path('transcricoes/gravacao/pendentes/', gravacao_pendentes, name='agenda_gravacao_pendentes'),
    path('transcricoes/<int:pk>/andamento/', andamento, name='agenda_transcricao_andamento'),
    path('transcricoes/<int:pk>/reprocessar/', reprocessar, name='agenda_transcricao_reprocessar'),
    path('transcricoes/<int:pk>/descartar/', descartar, name='agenda_transcricao_descartar'),
    path('transcricoes/<int:pk>/agendar/', agendar, name='agenda_transcricao_agendar'),
    path('transcricoes/<int:pk>/texto/', texto, name='agenda_transcricao_texto'),
    path('transcricoes/<int:pk>/audio/', audio, name='agenda_transcricao_audio'),
]
