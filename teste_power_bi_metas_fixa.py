"""/power-bi/metas/: Fixa em quantidade nos cartões e Painel CN com média por CN + meta individual (02/12/2026).

Pedido: "em /power-bi/metas/?month=12&year=2026&store=&pilar=FIXA&seller= (Quando o Pilar for FIXA) — Meta total,
Meta CN e Meta da Loja deve ser a divisão da quantidade, por fixa ser em quantidade a META.
em /power-bi/metas/ — No Painel CN deve ser a divisão da Meta da loja pela quantidade de CNS e a meta de cada um
individualmente".

Carga de mentira (03/2031) com duas lojas inventadas numa transação desfeita; no fim renderiza 12/2026 real
(só leitura) com FIXA e MOVEL.
"""
import os
import sys
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pbi-fixa'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pbi-fixa-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from communications.models import CommunicationGroup
from power_bi.models import GoalEntry, GoalUpload

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


class _Rollback(Exception):
    pass


User = get_user_model()
D = Decimal
LOJA_A, LOJA_B = 'ZZQA ALFA', 'ZZQB BETA'  # sem palavra em comum: o gerente casa a loja por palavras


def _get(client, **params):
    resp = client.get('/power-bi/metas/', params)
    return resp, resp.context


def _loja(ctx, nome):
    return next((l for l in ctx['painel_cn_lojas'] if l['store'] == nome), None)


def _col(loja, pilar):
    return next((c for c in loja['colunas'] if c['pilar'] == pilar), None)


try:
    with transaction.atomic():
        admin = User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
        up = GoalUpload.objects.create(year=2031, month=3, fixa_as_percentage=True, source_file_name='teste')
        PDV, CN = GoalEntry.SHEET_PDV_REAL, GoalEntry.SHEET_CN_REAL
        linhas = []
        for loja, fixa, movel, n in ((LOJA_A, 55, 10000, 4), (LOJA_B, 27, 6000, 3)):
            for pilar, valor in (('FIXA', fixa), ('MOVEL', movel)):
                linhas.append(GoalEntry(upload=up, sheet_type=PDV, store_name=loja, pilar=pilar, goal_value=D(valor),
                                        row_data={'PDV': loja, 'CN': n}))
        cns = [
            (LOJA_A, 'ANA TESTE ZZ', '100%', 15, 2800),
            (LOJA_A, 'BRUNO TESTE ZZ', '100%', 15, 2800),
            (LOJA_A, 'CARLA TESTE ZZ', '80%', 13, 2400),
            (LOJA_A, 'DIEGO TESTE ZZ', '80%', 12, 2000),
            (LOJA_B, 'EVA TESTE ZZ', '100%', 9, 2000),
            (LOJA_B, 'FABIO TESTE ZZ', '100%', 9, 2000),
            (LOJA_B, 'GABI TESTE ZZ', '100%', 9, 2000),
        ]
        for loja, nome, pct, fixa, movel in cns:
            for pilar, valor in (('FIXA', fixa), ('MOVEL', movel)):
                linhas.append(GoalEntry(upload=up, sheet_type=CN, store_name=loja, user_name=nome, pilar=pilar,
                                        goal_value=D(valor), row_data={'PDV': loja, 'CONSULTOR': nome, '% CN': pct}))
        GoalEntry.objects.bulk_create(linhas)

        c = Client()
        c.force_login(admin)

        print('SUPERADMIN, pilar FIXA (quantidade)')
        resp, ctx = _get(c, month=3, year=2031, store='', pilar='FIXA', seller='')
        html = resp.content.decode()
        t('200', resp.status_code == 200, resp.status_code)
        t('modo quantidade ligado', ctx['quantity_mode'] is True)
        t('meta total = 82 un.', ctx['total_value'] == D('82'), ctx['total_value'])
        t('metas CN = 82 un.', ctx['cn_total'] == D('82'), ctx['cn_total'])
        t('meta da loja = 82 un.', ctx['pdv_total'] == D('82'), ctx['pdv_total'])
        t('cartões em quantidade (js-qtd, sem R$)', 'kpi-value js-qtd' in html and 'kpi-value js-currency' not in html)
        t('painel só com a coluna FIXA', ctx['painel_cn_columns'] == ['FIXA'], ctx['painel_cn_columns'])
        la = _loja(ctx, LOJA_A)
        t('loja A: 4 CNs', la and la['n_cns'] == 4)
        t('loja A: média FIXA 55 ÷ 4 = 13,8', _col(la, 'FIXA')['media'] == D('13.8'), _col(la, 'FIXA')['media'])
        t('loja A: meta individual de cada CN', [x['cells'][0]['value'] for x in la['cns']] == [15, 15, 13, 12])
        t('acima/abaixo da média', la['cns'][0]['cells'][0]['acima'] and la['cns'][3]['cells'][0]['abaixo'])
        lb = _loja(ctx, LOJA_B)
        t('loja B: média 27 ÷ 3 = 9', _col(lb, 'FIXA')['media'] == D('9.0'))
        card = ctx['cn_pilar_rows'][0]
        t('cartão FIXA: média da seleção 82 ÷ 7 = 11,7', card['media'] == D('11.7') and card['n_cns'] == 7, card)
        t('texto explica a divisão', 'meta da loja ÷ 4' in html and 'Média por CN' in html)

        print('SUPERADMIN, pilar FIXA + loja A')
        _r, ctx = _get(c, month=3, year=2031, store=LOJA_A, pilar='FIXA')
        t('meta total = 55', ctx['total_value'] == D('55'), ctx['total_value'])
        t('só a loja A no painel', [l['store'] for l in ctx['painel_cn_lojas']] == [LOJA_A])

        print('SUPERADMIN, pilar FIXA + vendedor')
        _r, ctx = _get(c, month=3, year=2031, pilar='FIXA', seller='ANA TESTE ZZ')
        t('meta total = meta da Ana (15)', ctx['total_value'] == D('15'), ctx['total_value'])
        la = _loja(ctx, LOJA_A)
        t('média continua pela loja inteira (÷ 4)', la['n_cns'] == 4 and _col(la, 'FIXA')['media'] == D('13.8'))
        t('só a Ana nas linhas', [x['name'] for x in la['cns']] == ['ANA TESTE ZZ'])

        print('SUPERADMIN, pilar MOVEL (R$)')
        resp, ctx = _get(c, month=3, year=2031, pilar='MOVEL')
        t('modo quantidade desligado', ctx['quantity_mode'] is False)
        t('meta total = R$ 16.000', ctx['total_value'] == D('16000'), ctx['total_value'])
        t('loja A: média MOVEL 10.000 ÷ 4 = 2.500', _col(_loja(ctx, LOJA_A), 'MOVEL')['media'] == D('2500.00'))
        t('cartões em R$', 'kpi-value js-currency' in resp.content.decode())

        print('SUPERADMIN, todos os pilares')
        _r, ctx = _get(c, month=3, year=2031)
        t('total em R$ sem a Fixa (16.000)', ctx['total_value'] == D('16000'), ctx['total_value'])
        la = _loja(ctx, LOJA_A)
        t('FIXA e MOVEL nas colunas', {'FIXA', 'MOVEL'} <= set(ctx['painel_cn_columns']))
        t('FIXA marcada como quantidade', _col(la, 'FIXA')['is_quantity'] and not _col(la, 'MOVEL')['is_quantity'])

        print('Gerente da loja A')
        grupo = CommunicationGroup.objects.filter(name__icontains='GERENTES').first()
        if grupo is None:
            grupo = CommunicationGroup.objects.create(name='GERENTES', created_by=admin)
        ger = User.objects.create(username='zz_ger_pbi_fixa', email='zz_ger_pbi_fixa@teste.invalid',
                                  hierarchy='PADRAO', pdv=LOJA_A, first_name='Gerente', last_name='Zz')
        grupo.members.add(ger)
        cg = Client()
        cg.force_login(ger)
        resp, ctx = _get(cg, month=3, year=2031)
        t('200', resp.status_code == 200, resp.status_code)
        t('é gerente', ctx['is_gerente_user'])
        t('painel com a loja A e 4 CNs', [l['store'] for l in ctx['painel_cn_lojas']] == [LOJA_A]
          and len(ctx['painel_cn_lojas'][0]['cns']) == 4)
        t('média FIXA 13,8 e MOVEL 2.500', _col(ctx['painel_cn_lojas'][0], 'FIXA')['media'] == D('13.8')
          and _col(ctx['painel_cn_lojas'][0], 'MOVEL')['media'] == D('2500.00'))

        print('CN (Carla)')
        cn_user = User.objects.create(username='zz_cn_pbi_fixa', email='zz_cn_pbi_fixa@teste.invalid',
                                      hierarchy='PADRAO', pdv=LOJA_A, first_name='Carla', last_name='Teste Zz')
        cc = Client()
        cc.force_login(cn_user)
        resp, ctx = _get(cc, month=3, year=2031)
        t('200', resp.status_code == 200, resp.status_code)
        la = _loja(ctx, LOJA_A)
        t('vê só a própria linha', la and [x['name'] for x in la['cns']] == ['CARLA TESTE ZZ'])
        t('vê a média da loja (÷ 4)', la and la['n_cns'] == 4 and _col(la, 'FIXA')['media'] == D('13.8'))
        idx = [col['pilar'] for col in la['colunas']].index('FIXA') if la else 0
        cel = la['cns'][0]['cells'][idx] if la and la['cns'] else {}
        t('meta individual FIXA 13 (abaixo da média)', cel.get('value') == 13 and cel.get('abaixo'), cel)

        print('Dados reais 12/2026 (só leitura)')
        for pilar in ('FIXA', 'MOVEL'):
            resp, ctx = _get(c, month=12, year=2026, store='', pilar=pilar, seller='')
            t(f'{pilar}: 200', resp.status_code == 200, resp.status_code)
            if pilar == 'FIXA' and ctx['current_upload'].fixa_as_percentage:
                t('FIXA real: total em quantidade > 0', ctx['quantity_mode'] and ctx['total_value'] > 0, ctx['total_value'])
            t(f'{pilar}: painel por loja preenchido', len(ctx['painel_cn_lojas']) > 0)
            print(f'      {pilar}: total={ctx["total_value"]} CN={ctx["cn_total"]} loja={ctx["pdv_total"]} '
                  f'lojas={len(ctx["painel_cn_lojas"])}')
        raise _Rollback
except _Rollback:
    pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
