"""Compartilhar transcrição por link aberto ou com pessoas (09/12/2026).

Pedido: "A Pessoa que criou ou o SUPERADMIN deve poder compartilhar como link aberto ou usuário especifico".

Confere que o dono e o SUPERADMIN compartilham (com pessoas e por link) e os outros não; que o link aberto
abre sem login, só com a transcrição concluída, conta as aberturas e deixa de abrir quando desligado ou
trocado; e que a página pública não mostra áudio nem tarefas.

Banco real dentro de uma transação desfeita, cache em memória (configurado antes do django.setup) e o aviso
de compartilhamento (que pode mandar push) trocado por um falso.
"""
import json
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-transc-comp'},
               'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-transc-comp-2'}}
import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from agenda.models import MeetingTranscription  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def novo(apelido, hierarquia='PADRAO'):
    return User.objects.create_user(username=f'zztc.{apelido}', email=f'zztc.{apelido}@exemplo-teste.local',
                                    password='S3nha!teste', first_name='ZZ', last_name=apelido.title(),
                                    hierarchy=hierarquia)


def post(cliente, url, dados):
    return cliente.post(url, json.dumps(dados), content_type='application/json')


avisos = mock.patch('agenda.views._notify_agenda_user')
avisos.start()
marcador = transaction.atomic()
marcador.__enter__()
try:
    dono, outro, colega, chefe = novo('dono'), novo('outro'), novo('colega'), novo('chefe', 'SUPERADMIN')
    tr = MeetingTranscription.objects.create(owner=dono, title='ZZ Reunião de vendas', status='completed',
                                             summary='Resumo ZZ da reunião', formatted_transcription='Fala ZZ: tudo certo.',
                                             key_decisions=[{'decision': 'ZZ decidir A', 'context': 'porque sim'}],
                                             action_items=[{'task': 'ZZ fazer B', 'responsible': 'Ana'}])
    c_dono, c_outro, c_colega, c_chefe, anon = Client(), Client(), Client(), Client(), Client()
    for c, u in ((c_dono, dono), (c_outro, outro), (c_colega, colega), (c_chefe, chefe)):
        c.force_login(u)
    share = f'/agenda/api/transcricoes/{tr.pk}/compartilhar/'
    link = f'/agenda/api/transcricoes/{tr.pk}/link/'

    print('== QUEM COMPARTILHA ==')
    h = c_dono.get(f'/agenda/transcricoes/{tr.pk}/').content.decode()
    t('dono vê o botão Compartilhar e o link aberto', 'btn-share-main' in h and 'link-aberto-toggle' in h)
    h = c_chefe.get(f'/agenda/transcricoes/{tr.pk}/').content.decode()
    t('SUPERADMIN também vê o botão e o link aberto', 'btn-share-main' in h and 'link-aberto-toggle' in h)
    t('quem não tem acesso nem abre a transcrição', c_outro.get(f'/agenda/transcricoes/{tr.pk}/').status_code == 404)
    r = post(c_outro, share, {'user_ids': [outro.pk]})
    t('outro usuário não compartilha: 403', r.status_code == 403 and not tr.shared_with.exists())
    t('outro usuário não liga o link: 403', post(c_outro, link, {'acao': 'ligar'}).status_code == 403)

    print('== COM PESSOAS ==')
    r = post(c_dono, share, {'user_ids': [colega.pk, dono.pk]})
    t('dono compartilha com uma pessoa (e não consigo mesmo)', r.status_code == 200
      and list(tr.shared_with.values_list('pk', flat=True)) == [colega.pk])
    r = post(c_chefe, share, {'user_ids': [colega.pk, outro.pk, dono.pk]})
    t('SUPERADMIN compartilha a transcrição de outra pessoa (sem pôr o dono na lista)', r.status_code == 200
      and set(tr.shared_with.values_list('pk', flat=True)) == {colega.pk, outro.pk})
    r = c_colega.get(f'/agenda/transcricoes/{tr.pk}/')
    h = r.content.decode()
    t('compartilhado lê, mas não compartilha adiante', r.status_code == 200 and 'id="btn-share-main"' not in h
      and 'id="link-aberto-toggle"' not in h, (r.status_code,))
    t('compartilhado não liga o link: 403', post(c_colega, link, {'acao': 'ligar'}).status_code == 403)

    print('== LINK ABERTO ==')
    t('ação inválida: 400', post(c_dono, link, {'acao': 'apagar'}).status_code == 400)
    r = post(c_dono, link, {'acao': 'ligar'})
    tr.refresh_from_db()
    url = r.json().get('url', '')
    t('dono liga o link', r.status_code == 200 and r.json()['ativo'] and tr.link_ativo and len(tr.link_token) >= 24
      and url.endswith(f'/agenda/t/{tr.link_token}/'), r.content[:200])
    caminho = f'/agenda/t/{tr.link_token}/'
    r = anon.get(caminho)
    corpo = r.content.decode()
    t('abre sem login', r.status_code == 200 and 'ZZ Reunião de vendas' in corpo and 'Resumo ZZ da reunião' in corpo
      and 'ZZ decidir A' in corpo and 'ZZ fazer B' in corpo and 'Fala ZZ: tudo certo.' in corpo)
    t('não indexa e não guarda em cache', r['X-Robots-Tag'].startswith('noindex') and r['Cache-Control'] == 'no-store'
      and 'noindex' in corpo)
    t('sem áudio, tarefas nem menu do portal', '<audio' not in corpo and 'Tarefas' not in corpo and 'sidebar' not in corpo)
    tr.refresh_from_db()
    t('conta as aberturas', tr.link_acessos == 1)
    t('token errado: indisponível (404)', anon.get('/agenda/t/' + 'x' * 32 + '/').status_code == 404)
    r = post(c_chefe, link, {'acao': 'novo'})
    tr.refresh_from_db()
    t('SUPERADMIN troca o endereço', r.status_code == 200 and tr.link_ativo and f'/agenda/t/{tr.link_token}/' != caminho)
    t('o endereço antigo deixa de abrir', anon.get(caminho).status_code == 404)
    caminho = f'/agenda/t/{tr.link_token}/'
    t('o novo abre', anon.get(caminho).status_code == 200)
    r = post(c_dono, link, {'acao': 'desligar'})
    tr.refresh_from_db()
    t('dono desliga o link', r.status_code == 200 and not r.json()['ativo'] and not tr.link_ativo)
    r = anon.get(caminho)
    t('desligado não abre ("Link indisponível")', r.status_code == 404 and 'Link indisponível' in r.content.decode())
    post(c_dono, link, {'acao': 'ligar'})
    tr.refresh_from_db()
    t('religar volta com o mesmo endereço', tr.link_ativo and f'/agenda/t/{tr.link_token}/' == caminho
      and anon.get(caminho).status_code == 200)
    MeetingTranscription.objects.filter(pk=tr.pk).update(status='processing')
    t('transcrição ainda processando não abre pelo link', anon.get(caminho).status_code == 404)
    MeetingTranscription.objects.filter(pk=tr.pk).update(status='completed')
    h = c_dono.get(f'/agenda/transcricoes/{tr.pk}/').content.decode()
    t('a tela mostra o endereço para copiar', f'/agenda/t/{tr.link_token}/' in h and 'Copiar' in h)
finally:
    transaction.set_rollback(True)      # antes de sair do bloco: nada deste teste fica no banco
    marcador.__exit__(None, None, None)
    avisos.stop()

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
