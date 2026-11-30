"""API do app — Agenda: gravar/enviar áudio da reunião e as ações da ata (/api/mobile/v1/m/agenda/transcricoes/…).

Tudo numa transação desfeita no fim (nada fica no banco). Caches em LocMem antes do setup (nunca o Redis do
dev). Áudio e partes num InMemoryStorage (nada vai para o MinIO). IA nunca roda: o job de processamento,
o reprocessamento e a varredura viram mock. O push da agenda (pywebpush, fora da trava central) também.
"""
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.base import ContentFile  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from agenda import views as web  # noqa: E402
from agenda.models import CalendarEvent, EventParticipant, MeetingTranscription  # noqa: E402
from api_mobile.modulos import agenda as modulo_agenda  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/agenda'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
settings.OPENAI_API_KEY = getattr(settings, 'OPENAI_API_KEY', '') or 'zz-chave-de-teste'   # só passa a checagem da view

remendos = [
    mock.patch('agenda.views.send_push_notification_to_user', mock.Mock(return_value={})),
    mock.patch('notifications.push_utils.webpush'),
    mock.patch('agenda.views._start_transcription_background_job', mock.Mock(return_value=True)),
    mock.patch('agenda.views._prioritize_processing_transcriptions', mock.Mock(return_value=0)),
    mock.patch('agenda.processamento.iniciar_job', mock.Mock(return_value=True)),
    mock.patch('agenda.processamento.garantir_varredura', mock.Mock(return_value=False)),
    mock.patch('agenda.views._get_transcription_parts_storage', mock.Mock(return_value=memoria)),
    mock.patch.object(MeetingTranscription._meta.get_field('audio_file'), 'storage', memoria),
]
m_push, m_webpush, m_reprocessar, m_priorizar, m_iniciar, m_varredura = (r.start() for r in remendos[:6])
for r in remendos[6:]:
    r.start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    s1 = Sector.objects.create(name='ZZ Agenda Grav S1')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzgrav.{apelido}', email=f'zzgrav.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=s1, hierarchy=hierarquia)

    ana, bia, caio, chefe = novo('ana'), novo('bia'), novo('caio'), novo('chefe', 'SUPERADMIN')

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    ca, cb, cc, cchefe = (entrar(u) for u in (ana, bia, caio, chefe))

    def post(c, url, corpo=None):
        return c.post(url, corpo or {}, content_type='application/json')

    def parte(c, upload_id, indice, conteudo, total=0, **extra):
        dados = {'upload_id': upload_id, 'chunk_index': str(indice), 'total_chunks': str(total),
                 'audio': SimpleUploadedFile('gravacao.m4a', conteudo, content_type='audio/mp4'), **extra}
        return c.post(f'{M}/transcricoes/gravacao/parte/', dados)

    agora = timezone.now()
    reuniao = CalendarEvent.objects.create(owner=ana, title='ZZ Reunião de loja', event_type='meeting',
                                           start=agora + timedelta(hours=1), end=agora + timedelta(hours=2))
    EventParticipant.objects.create(event=reuniao, user=bia, status='accepted')

    print('== ACESSO ==')
    with mock.patch.dict(modulo_agenda.MODULO, {'pode_entrar': lambda u: False}):
        t('sem acesso ao módulo: 403 em gravar e nas ações da ata',
          ca.get(f'{M}/transcricoes/gravacao/opcoes/').status_code == 403
          and parte(ca, 'zzupload-negado-01', 0, b'x').status_code == 403)
    t('sem token: 401/403', Client().get(f'{M}/transcricoes/gravacao/pendentes/').status_code in (401, 403))

    print('\n== OPÇÕES DA GRAVAÇÃO ==')
    j = ca.get(f'{M}/transcricoes/gravacao/opcoes/').json()
    t('papéis vêm da web (PARTICIPANT_ROLE_ICON_MAP)', j['papeis'] == list(web.PARTICIPANT_ROLE_ICON_MAP), j)
    t('sem evento: evento nulo; fatia de 4 MB', j['evento'] is None and j['tamanho_da_parte'] == 4 * 1024 * 1024)
    j = ca.get(f'{M}/transcricoes/gravacao/opcoes/', {'evento': reuniao.pk}).json()
    t('dono liga a ata ao evento', j['evento'] == {'id': reuniao.pk, 'titulo': 'ZZ Reunião de loja'}, j)
    t('convidado também liga (regra _evento_para_transcricao)',
      cb.get(f'{M}/transcricoes/gravacao/opcoes/', {'evento': reuniao.pk}).json()['evento'] is not None)
    t('quem não está no evento não liga', cc.get(f'{M}/transcricoes/gravacao/opcoes/', {'evento': reuniao.pk}).json()['evento'] is None)

    print('\n== GRAVAR: PARTES ==')
    up = 'zzapp-gravacao-0001'
    r = ca.post(f'{M}/transcricoes/gravacao/parte/', {'upload_id': up, 'chunk_index': '0'})
    t('sem áudio: 400', r.status_code == 400, r.content[:200])
    r = parte(ca, 'curto', 0, b'abc')
    t('upload_id inválido: 400 com a mensagem da web', r.status_code == 400 and 'upload_id' in r.json().get('erro', ''), r.content[:200])
    r = parte(ca, up, 0, b'PARTE-0-', total=3, titulo='ZZ Ata do app', evento=str(reuniao.pk),
              papeis='[{"name": "Ana", "role": "Moderador"}]')
    tr = MeetingTranscription.objects.filter(upload_id=up).first()
    t('1ª parte abre a sessão no servidor (dona, gravando, origem gravador)',
      r.status_code == 200 and r.json()['recebido'] and tr is not None and tr.owner_id == ana.pk
      and tr.status == 'recording' and tr.origem == 'gravador' and tr.event_id == reuniao.pk, r.content[:300])
    t('título e papéis da 1ª parte valem', tr and tr.title == 'ZZ Ata do app' and tr.participant_roles
      and tr.participant_roles[0]['role'] == 'Moderador', tr and tr.participant_roles)
    t('2ª parte chega', parte(ca, up, 1, b'PARTE-1', total=3).status_code == 200)
    t('mesmo índice reenviado substitui (não duplica)', parte(ca, up, 1, b'PARTE-1', total=3).status_code == 200)
    tr.refresh_from_db()
    t('partes_recebidas = 2', tr.partes_recebidas == 2, tr.partes_recebidas)
    r = parte(cc, up, 2, b'intruso')
    t('outra pessoa não escreve na gravação de Ana: 403', r.status_code == 403 and 'outra pessoa' in r.json().get('erro', ''), r.content[:200])

    j = ca.get(f'{M}/transcricoes/gravacao/pendentes/').json()
    t('pendências da Ana mostram a gravação aberta', any(p['id'] == tr.pk and p['status'] == 'recording'
                                                         and p['partes_recebidas'] == 2 for p in j['pendentes']), j)
    t('pendências do Caio não mostram a da Ana', not any(p['id'] == tr.pk for p in cc.get(f'{M}/transcricoes/gravacao/pendentes/').json()['pendentes']))

    det = ca.get(f'{M}/transcricoes/{tr.pk}/').json()
    t('detalhe da gravação: pode reprocessar (encerrar) e descartar', det['pode_reprocessar'] and det['pode_descartar']
      and det['partes_recebidas'] == 2 and det['papeis'] == [{'nome': 'Ana', 'papel': 'Moderador'}], det)

    print('\n== GRAVAR: FINALIZAR ==')
    r = post(cc, f'{M}/transcricoes/gravacao/finalizar/', {'upload_id': up, 'total_chunks': 3})
    t('outra pessoa não finaliza: 403', r.status_code == 403, r.content[:200])
    m_iniciar.reset_mock()
    r = post(ca, f'{M}/transcricoes/gravacao/finalizar/', {'upload_id': up, 'total_chunks': 3, 'titulo': 'ZZ Ata final',
                                                          'duracao_segundos': 3725, 'evento': reuniao.pk,
                                                          'papeis': [{'name': 'Bia', 'role': 'Cliente'}, {'name': '', 'role': 'X'}]})
    j = r.json()
    tr.refresh_from_db()
    t('finalizar: 202, processando, 1 parte faltando', r.status_code == 202 and j['id'] == tr.pk and j['status'] == 'processing'
      and j['partes_faltando'] == 1 and j['partes_recebidas'] == 2, r.content[:300])
    t('título, duração e papéis atualizados pela view (papel vazio cai fora)', tr.title == 'ZZ Ata final'
      and tr.duration_seconds == 3725 and tr.participant_roles == [{'name': 'Bia', 'role': 'Cliente', 'icon': 'fa-user-tie'}],
      (tr.title, tr.duration_seconds, tr.participant_roles))
    t('processamento chamado pelo serviço da web (mock, sem IA)', m_iniciar.call_count == 1
      and m_iniciar.call_args.args[0] == tr.pk, m_iniciar.call_args)
    caminho, partes = web._assemble_transcription_parts_to_temp(up, '')
    with open(caminho, 'rb') as f:
        montado = f.read()
    os.unlink(caminho)
    t('as fatias se colam de volta no áudio original (montagem da web)', montado == b'PARTE-0-PARTE-1' and partes == 2, montado)
    r = post(ca, f'{M}/transcricoes/gravacao/finalizar/', {'upload_id': 'zzapp-nada-enviado-1'})
    t('finalizar sem nenhuma parte: 400', r.status_code == 400, r.content[:200])

    print('\n== ENVIAR ARQUIVO DE ÁUDIO ==')
    up2 = 'zzapp-arquivo-00002'
    r = parte(ca, up2, 0, b'ARQ', total=1, origem='arquivo', titulo='ZZ Arquivo')
    t2 = MeetingTranscription.objects.filter(upload_id=up2).first()
    t('arquivo do celular: origem "arquivo"', r.status_code == 200 and t2 and t2.origem == 'arquivo', r.content[:200])
    t('finaliza o arquivo', post(ca, f'{M}/transcricoes/gravacao/finalizar/', {'upload_id': up2, 'total_chunks': 1}).status_code == 202)

    print('\n== ANDAMENTO ==')
    j = ca.get(f'{M}/transcricoes/{tr.pk}/andamento/').json()
    t('andamento da dona', j['status'] == 'processing' and 'parado' in j and j['partes_recebidas'] == 2, j)
    t('quem não vê a ata: 404', cc.get(f'{M}/transcricoes/{tr.pk}/andamento/').status_code == 404)

    print('\n== REPROCESSAR ==')
    tr.status = 'error'
    tr.error_message = 'ZZ falhou'
    tr.save()
    tr.shared_with.add(bia)
    t('compartilhada (Bia) não reprocessa: 404', post(cb, f'{M}/transcricoes/{tr.pk}/reprocessar/').status_code == 404)
    t('quem não vê: 404', post(cc, f'{M}/transcricoes/{tr.pk}/reprocessar/').status_code == 404)
    m_reprocessar.reset_mock()
    r = post(ca, f'{M}/transcricoes/{tr.pk}/reprocessar/')
    tr.refresh_from_db()
    t('dona reprocessa: 202, volta a processar, erro limpo', r.status_code == 202 and tr.status == 'processing'
      and tr.error_message == '', r.content[:200])
    t('job de reprocesso (mock) com modo reprocess e sem texto', m_reprocessar.call_count == 1
      and m_reprocessar.call_args.kwargs.get('mode') == 'reprocess' and m_reprocessar.call_args.kwargs.get('options') == {},
      m_reprocessar.call_args)
    m_reprocessar.reset_mock()
    r = post(cchefe, f'{M}/transcricoes/{tr.pk}/reprocessar/', {'texto_bruto': 'ZZ fala um. fala dois.'})
    tr.refresh_from_db()
    t('SUPERADMIN retranscreve com texto bruto (force_raw + raw_text)', r.status_code == 202
      and tr.raw_transcription == 'ZZ fala um. fala dois.'
      and m_reprocessar.call_args.kwargs.get('options') == {'force_raw': True, 'raw_text': 'ZZ fala um. fala dois.'},
      m_reprocessar.call_args)

    print('\n== DESCARTAR ==')
    tr.status = 'error'
    tr.save()
    r = post(ca, f'{M}/transcricoes/{tr.pk}/descartar/')
    t('com texto não descarta: 409 com a mensagem da web', r.status_code == 409 and 'descartar' in r.json().get('erro', ''), r.content[:200])
    t('detalhe: pode_descartar falso com texto', ca.get(f'{M}/transcricoes/{tr.pk}/').json()['pode_descartar'] is False)
    t2.status = 'recording'
    t2.save()
    t('outra pessoa não descarta: 404', post(cc, f'{M}/transcricoes/{t2.pk}/descartar/').status_code == 404)
    r = post(ca, f'{M}/transcricoes/{t2.pk}/descartar/')
    t('dona descarta: apagada com as partes', r.status_code == 200 and not MeetingTranscription.objects.filter(pk=t2.pk).exists()
      and not web._list_transcription_parts(memoria, up2), r.content[:200])

    print('\n== ATA CONCLUÍDA: TEXTO, ÁUDIO, AGENDAR ==')
    tc = MeetingTranscription.objects.create(
        owner=ana, title='ZZ Ata pronta', status='completed', raw_transcription='bruto ZZ',
        formatted_transcription='Ana: oi\nBia: olá', summary='Resumo ZZ',
        suggested_events=[{'title': 'ZZ Retorno com o cliente', 'description': 'Ligar de volta'}, 'lixo'])
    tc.audio_file.save('zz-ata.m4a', ContentFile(b'AUDIO-ZZ'), save=True)
    tc.shared_with.add(bia)
    det = ca.get(f'{M}/transcricoes/{tc.pk}/').json()
    t('detalhe: eventos sugeridos (só os válidos), tem áudio e texto, dona agenda',
      det['eventos_sugeridos'] == [{'indice': 0, 'titulo': 'ZZ Retorno com o cliente', 'descricao': 'Ligar de volta'}]
      and det['tem_audio'] and det['tem_texto'] and det['pode_agendar'] and not det['pode_descartar'], det.get('eventos_sugeridos'))
    t('compartilhada: Bia não agenda nem reprocessa', (lambda d: not d['pode_agendar'] and not d['pode_reprocessar'])(
        cb.get(f'{M}/transcricoes/{tc.pk}/').json()))
    j = cb.get(f'{M}/transcricoes/{tc.pk}/texto/').json()
    t('texto completo para quem vê (Bia)', j['formatada'].startswith('Ana: oi') and j['bruto'] == 'bruto ZZ' and not j['cortado'], j)
    t('texto: quem não vê → 404', cc.get(f'{M}/transcricoes/{tc.pk}/texto/').status_code == 404)
    j = cb.get(f'{M}/transcricoes/{tc.pk}/audio/').json()
    caminho = j['url'].split('testserver', 1)[-1]
    r = Client().get(caminho)
    t('áudio original por link assinado (abre sem token)', r.status_code == 200 and b''.join(r.streaming_content) == b'AUDIO-ZZ'
      and j['nome'] == f'reuniao-{tc.pk}.m4a' and r['Content-Type'] == 'audio/mp4', (r.status_code, j))
    tc.shared_with.remove(bia)
    t('link do áudio confere de novo: perdeu acesso → 404', Client().get(caminho).status_code == 404)
    t('áudio: quem não vê → 404', cc.get(f'{M}/transcricoes/{tc.pk}/audio/').status_code == 404)
    tc.shared_with.add(bia)

    r = post(cb, f'{M}/transcricoes/{tc.pk}/agendar/', {'indice': 0, 'inicio': '2030-01-10T14:00'})
    t('compartilhada não agenda: 404 (só o dono, como a web)', r.status_code == 404, r.status_code)
    r = post(ca, f'{M}/transcricoes/{tc.pk}/agendar/', {'indice': 0})
    t('sem data: 400 com a mensagem da web', r.status_code == 400 and 'obrigat' in r.json().get('erro', ''), r.content[:200])
    m_push.reset_mock()
    r = post(ca, f'{M}/transcricoes/{tc.pk}/agendar/', {'indice': 0, 'inicio': '2030-01-10T14:00', 'duracao_minutos': 30})
    ev = CalendarEvent.objects.filter(pk=r.json().get('evento_id')).first()
    t('dona agenda o sugerido: evento dela, título/descrição do sugerido, 30 min', r.status_code == 200 and ev
      and ev.owner_id == ana.pk and ev.title == 'ZZ Retorno com o cliente' and 'Ligar de volta' in ev.description
      and (ev.end - ev.start) == timedelta(minutes=30), r.content[:300])
    t('aviso do agendamento pelo push da agenda (mock)', m_push.call_count >= 1)

    print('\n== NADA SAIU ==')
    t('webpush de verdade nunca chamado', m_webpush.call_count == 0)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for r in remendos:
        r.stop()

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
