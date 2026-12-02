"""Ponto: intervalo mínimo e longo por dia da semana em /ponto/configuracao/ (02/12/2026).

Pedido: "em 'Regras de jornada', devo poder configurar o 'Intervalo mínimo (min)' e 'Intervalo longo (min)',
de acordo com o dia da semana individualmente".

Regras com objeto de configuração em memória; a gravação pela tela roda numa transação desfeita.
"""
import os
import sys
from datetime import datetime, timedelta

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-intervalo'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-intervalo-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from tangerino import regras_jornada as regras
from tangerino.models import ConfiguracaoTangerino

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


print('== REGRA ==')
cfg = ConfiguracaoTangerino(almoco_minimo_minutos=60, almoco_maximo_minutos=65,
                            intervalos_por_dia={'5': {'minimo': 20, 'maximo': 30}, '0': {'maximo': 90}},
                            avisar_almoco=True, bloquear_durante_almoco=True)
tz = timezone.get_current_timezone()
segunda = datetime(2026, 11, 30, 13, 0, tzinfo=tz)   # segunda-feira
sabado = datetime(2026, 12, 5, 13, 0, tzinfo=tz)     # sábado
terca = datetime(2026, 12, 1, 13, 0, tzinfo=tz)
t('sábado usa o próprio (20 / 30)', cfg.intervalo_do_dia(sabado) == (20, 30), cfg.intervalo_do_dia(sabado))
t('segunda: mínimo geral, longo próprio (60 / 90)', cfg.intervalo_do_dia(segunda) == (60, 90))
t('terça sem valor usa o geral (60 / 65)', cfg.intervalo_do_dia(terca) == (60, 65))
t('sem nada por dia continua o geral',
  ConfiguracaoTangerino(almoco_minimo_minutos=50, almoco_maximo_minutos=70).intervalo_do_dia(sabado) == (50, 70))


def status_fora(desde):
    return {'saiu_almoco': True, 'voltou_almoco': False, 'bateu_entrada': True,
            'eventos': [{'tipo': 'ENTRADA', 'quando': desde - timedelta(hours=4)},
                        {'tipo': 'SAIDA', 'quando': desde}]}


# 25 minutos fora: no sábado (mínimo 20) já volta; na terça (mínimo 60) faltam 35.
st = status_fora(sabado - timedelta(minutes=25))
t('sábado: volta liberada aos 25 min', regras.volta_do_almoco_liberada(st, cfg, sabado) == (True, 0))
st = status_fora(terca - timedelta(minutes=25))
t('terça: faltam 35 min', regras.volta_do_almoco_liberada(st, cfg, terca) == (False, 35))
# 40 minutos fora: no sábado passou do longo (30); na segunda (90) não.
st = status_fora(sabado - timedelta(minutes=40))
av = regras.avisos(st, cfg, sabado)
t('sábado: avisa intervalo longo aos 40 min', any(a['chave'] == regras.ALMOCO_LONGO for a in av), av)
t('o aviso diz o limite do dia', any('30 minutos' in a['titulo'] for a in av), av)
st = status_fora(segunda - timedelta(minutes=80))
t('segunda: 80 min ainda não é longo (90)', not any(a['chave'] == regras.ALMOCO_LONGO for a in regras.avisos(st, cfg, segunda)))
st = status_fora(sabado - timedelta(minutes=10))
b = regras.bloqueio(st, [], cfg, sabado)
t('tela de bloqueio usa o mínimo do dia', b and b['minimo'] == 20 and b['falta_para_o_minimo'] == 10, b)

print('== TELA ==')
User = get_user_model()
with transaction.atomic():
    admin = User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
    c = Client()
    c.force_login(admin)
    html = c.get('/ponto/configuracao/').content.decode()
    t('a tela mostra o quadro por dia', 'Intervalo por dia da semana' in html and 'name="intervalo_longo_6"' in html
      and '>Sábado<' in html)
    atual = ConfiguracaoTangerino.get()
    dados = {'almoco_minimo_minutos': '60', 'almoco_maximo_minutos': '65',
             'lembrete_almoco_hora': '16:00', 'entrada_manha_de': '07:00', 'entrada_manha_ate': '10:00',
             'intervalo_minimo_5': '20', 'intervalo_longo_5': '30', 'intervalo_longo_0': '90',
             'intervalo_minimo_2': '0', 'intervalo_longo_3': 'abc', 'intervalo_minimo_4': '999'}
    for campo in ('ativo', 'ferias_ativo', 'restrito_ao_grupo', 'permitir_bater_ponto', 'exigir_foto',
                  'permitir_ponto_atrasado', 'mostrar_widget_home', 'mostrar_popup_ferias',
                  'bloquear_navegacao_ferias', 'bloquear_sem_entrada', 'bloquear_durante_almoco',
                  'bloquear_saida_pendente', 'avisar_almoco'):
        if getattr(atual, campo):
            dados[campo] = 'on'
    if atual.grupo_id:
        dados['grupo'] = str(atual.grupo_id)
    r = c.post('/ponto/configuracao/', dados)
    t('salva e volta para a tela', r.status_code == 302, r.status_code)
    novo = ConfiguracaoTangerino.get()
    t('grava só os dias preenchidos e válidos',
      novo.intervalos_por_dia == {'5': {'minimo': 20, 'maximo': 30}, '0': {'maximo': 90}}, novo.intervalos_por_dia)
    html = c.get('/ponto/configuracao/').content.decode()
    t('a tela volta com os valores', 'name="intervalo_minimo_5" min="1" max="240" value="20"' in html)
    dados = {k: v for k, v in dados.items() if not k.startswith('intervalo_')}
    c.post('/ponto/configuracao/', dados)
    t('tudo em branco limpa (volta ao geral)', ConfiguracaoTangerino.get().intervalos_por_dia is None)
    transaction.set_rollback(True)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
