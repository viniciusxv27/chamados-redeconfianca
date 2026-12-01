"""/email/ (01/12/2026): 403 ao marcar como não lida e largura da lista ajustável.

Pedidos:
- "Esta dando erro 403, na hora de marcar como não lida": a caixa fica aberta o dia inteiro com o token CSRF
  que veio com a página. Quando o portal troca o token do navegador (entrar de novo em outra aba), todo POST
  daquela aba (não lida, mover, excluir) dava 403 até recarregar. Agora a tela usa o token do cookie do
  momento e, se ainda vier 403, pede um token novo em /email/api/csrf/ e tenta de novo.
- "Permita aumentar ou diminuir o tamanho da lista de emails": alça arrastável na borda da lista.

O que este teste cobre:
- token vencido → 403; o cookie do momento / o token de /email/api/csrf/ → 200 (a ação roda);
- /email/api/csrf/ exige login e só GET;
- a página e o JS levam a rota do token, a leitura do cookie, a nova tentativa no 403 e a alça da lista.

Transação desfeita no fim; cache LocMem; o IMAP é simulado (nenhuma caixa real é tocada).
"""
import json
import os
import pathlib
import re
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ecl'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ecl2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from webmail import cliente
from webmail.models import ContaEmail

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


chamadas = []


def executar_falso(conta, funcao):
    chamadas.append(conta.pk)
    return {'ok': 1}


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(cliente, 'executar', executar_falso):
        u = User.objects.create_user(username='zzecl.ana', email='zzecl.ana@exemplo-teste.local', password='x',
                                     first_name='ZZ', last_name='Ana')
        ContaEmail.objects.create(usuario=u, email='zzecl.ana@redeconfianca.com', senha_cifrada='x')
        c = Client(enforce_csrf_checks=True)
        c.force_login(u)

        def acao(token, acao='nao_lida'):
            return c.post('/email/api/acao/', data=json.dumps({'acao': acao, 'uids': [7], 'pasta': 'INBOX'}),
                          content_type='application/json', HTTP_X_CSRFTOKEN=token)

        print('== TOKEN VENCIDO ==')
        html = c.get('/email/').content.decode()
        token_da_pagina = re.search(r'"csrf": "([^"]+)"', html).group(1)
        r = acao(token_da_pagina)
        t('com a página recém-aberta, "não lida" passa', r.status_code == 200 and r.json().get('ok'), r.status_code)
        # Entrar de novo (outra aba) troca o token do navegador; o Client do Django não faz isso no force_login.
        from django.middleware.csrf import _get_new_csrf_string
        c.cookies[settings.CSRF_COOKIE_NAME] = _get_new_csrf_string()
        n = len(chamadas)
        r = acao(token_da_pagina)
        t('o token que veio com a página vence: 403 (o erro que aparecia)', r.status_code == 403, r.status_code)
        t('e nada chega ao servidor de e-mail', len(chamadas) == n)
        cookie = c.cookies[settings.CSRF_COOKIE_NAME].value
        r = acao(cookie)
        t('com o token do cookie do momento (o que a tela usa agora), passa', r.status_code == 200, r.status_code)
        c.cookies[settings.CSRF_COOKIE_NAME] = _get_new_csrf_string()
        r = c.get('/email/api/csrf/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        t('/email/api/csrf/ devolve um token novo', r.status_code == 200 and r.json().get('csrf'), r.status_code)
        r = acao(r.json()['csrf'])
        t('e com ele a ação passa (a nova tentativa da tela)', r.status_code == 200 and r.json().get('ok'), r.status_code)
        for qual in ('lida', 'sinalizar', 'mover'):
            t(f'"{qual}" também passa', acao(c.cookies[settings.CSRF_COOKIE_NAME].value, qual).status_code in (200, 400))

        print('\n== A ROTA DO TOKEN ==')
        r = Client().get('/email/api/csrf/')
        t('sem login, não entrega token', r.status_code in (302, 401, 403), r.status_code)
        r = c.post('/email/api/csrf/', HTTP_X_CSRFTOKEN=c.cookies[settings.CSRF_COOKIE_NAME].value)
        t('só GET', r.status_code == 405, r.status_code)

        print('\n== A TELA ==')
        html = c.get('/email/').content.decode()
        t('a página leva a rota do token', '"csrf": "/email/api/csrf/"' in html)
        js = pathlib.Path('static/webmail/webmail.js').read_text(encoding='utf-8')
        t('o JS usa o token do cookie a cada pedido', 'function tokenCsrf()' in js
          and "init.headers['X-CSRFToken'] = tokenCsrf();" in js and 'csrftoken=' in js)
        t('e tenta de novo com token novo quando vem 403', 'r.status === 403' in js and 'renovarCsrf()' in js)
        t('o "sair" do e-mail também usa o token do momento', 'value="${esc(tokenCsrf())}"' in js)
        t('a lista tem a alça de largura (arrastar, duplo clique, setas, guardada)',
          'wm-alca-lista' in js and 'setPointerCapture' in js and 'dblclick' in js and 'ArrowRight' in js
          and "CHAVE_LARGURA = 'wmListaLargura'" in js)
        css = pathlib.Path('static/webmail/webmail.css').read_text(encoding='utf-8')
        t('o CSS usa a largura escolhida em todos os tamanhos de tela',
          css.count('var(--wm-lista,') == 4 and '.wm-alca-lista' in css)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
