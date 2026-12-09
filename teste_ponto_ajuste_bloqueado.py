"""Ajuste de ponto com o portal bloqueado pela jornada (09/12/2026).

Pedido: "Quando usuário padrão vai pedir ajuste de ponto está dando 'Sem conexão: nada foi enviado'".
Causa: o bloqueio de jornada desviava o POST /ponto/ajustes/solicitar/ para /ponto/bloqueado/, e a janela
lia o HTML como falta de conexão. Transação desfeita, cache LocMem, Sólides e avisos simulados.
"""
import json
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-aj-bloq'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-aj-bloq-local'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client
from django.utils import timezone

from tangerino.models import ConfiguracaoTangerino, SolicitacaoAjustePonto
from users.models import Sector, User

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Loja Ajuste Bloqueado')
    dp = Sector.objects.create(name='ZZ DP Ajuste Bloqueado')
    u = User.objects.create_user(username='zzaj.padrao', email='zzaj.padrao@exemplo-teste.local', password='S3nha!x',
                                 first_name='Padrao', last_name='Bloqueado', hierarchy='PADRAO', sector=setor)
    u.tangerino_employee_id = 88880001
    u.save(update_fields=['tangerino_employee_id'])
    cfg = ConfiguracaoTangerino.get()
    cfg.ajustes_ativo, cfg.ajustes_setor = True, dp
    cfg.save()

    c = Client(enforce_csrf_checks=True)
    c.force_login(u)
    with mock.patch('tangerino.middleware.decisao_da_jornada', return_value={'motivo': 'saida pendente'}), \
         mock.patch('tangerino.ajustes._notificar') as avisar:
        c.get('/ponto/')
        token = c.cookies['csrftoken'].value
        ontem = timezone.localdate() - timedelta(days=1)
        corpo = {'tipo': 'INCLUIR', 'dia': ontem.isoformat(), 'motivo': 'esqueci de bater a entrada',
                 'novo': f'{ontem.isoformat()}T08:00', 'justificativa_id': '1', 'justificativa_texto': 'Esquecimento'}
        r = c.post('/ponto/ajustes/solicitar/', json.dumps(corpo), content_type='application/json',
                   HTTP_X_CSRFTOKEN=token)
        t('bloqueado pela jornada, o pedido passa (JSON, sem redirecionar)',
          r.status_code == 200 and r['Content-Type'].startswith('application/json') and r.json().get('ok'),
          (r.status_code, r.get('Location')))
        t('pedido criado pendente e o DP avisado', SolicitacaoAjustePonto.objects.filter(
            usuario=u, status='PENDENTE').exists() and avisar.called)
        r = c.get('/ponto/ajustes/')
        t('tela do DP continua trancada para quem está bloqueado', r.status_code == 302
          and '/ponto/bloqueado' in r['Location'], r.get('Location'))
        r = c.get('/ponto/equipe/')
        t('o resto do módulo também', r.status_code == 302 and '/ponto/bloqueado' in r['Location'])
    html = open('templates/tangerino/_modal_ajuste.html', encoding='utf-8').read()
    t('a janela não chama de "sem conexão" resposta que não é JSON', "indexOf('application/json') < 0" in html)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
