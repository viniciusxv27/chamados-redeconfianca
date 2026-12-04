"""/power-bi/metas/: exportar para Excel, tudo do mês ou com os filtros da tela (04/12/2026).

Pedido: "em /power-bi/metas/ — Permita exportar e exportar com os filtros também".

Carga inventada (03/2031), duas lojas, numa transação desfeita; cache LocMem.
"""
import os
import sys
from decimal import Decimal
from io import BytesIO

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pbi-exp'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pbi-exp-local'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import openpyxl
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from communications.models import CommunicationGroup
from power_bi.models import GoalEntry, GoalUpload

ok = fail = 0
User = get_user_model()
D = Decimal
LOJA_A, LOJA_B = 'ZZQA ALFA', 'ZZQB BETA'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


class _Rollback(Exception):
    pass


def planilha(resp):
    return openpyxl.load_workbook(BytesIO(resp.content))


def linhas(ws):
    return [list(r) for r in ws.iter_rows(min_row=2, values_only=True)]


try:
    with transaction.atomic():
        admin = User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
        up = GoalUpload.objects.create(year=2031, month=3, fixa_as_percentage=True, source_file_name='teste')
        PDV, CN = GoalEntry.SHEET_PDV_REAL, GoalEntry.SHEET_CN_REAL
        novas = []
        for loja, fixa, movel in ((LOJA_A, 30, 5000), (LOJA_B, 18, 3000)):
            for pilar, valor in (('FIXA', fixa), ('MOVEL', movel)):
                novas.append(GoalEntry(upload=up, sheet_type=PDV, store_name=loja, pilar=pilar, goal_value=D(valor),
                                       row_data={'PDV': loja, 'CN': 2}))
        for loja, nome, pct, fixa, movel in ((LOJA_A, 'ANA TESTE ZZ', '100%', 15, 2500),
                                            (LOJA_A, 'CARLA TESTE ZZ', '80%', 15, 2500),
                                            (LOJA_B, 'EVA TESTE ZZ', '100%', 18, 3000)):
            for pilar, valor in (('FIXA', fixa), ('MOVEL', movel)):
                novas.append(GoalEntry(upload=up, sheet_type=CN, store_name=loja, user_name=nome, pilar=pilar,
                                       goal_value=D(valor), row_data={'PDV': loja, 'CONSULTOR': nome, '% CN': pct}))
        GoalEntry.objects.bulk_create(novas)

        c = Client()
        c.force_login(admin)
        print('== TELA ==')
        r = c.get('/power-bi/metas/', {'month': 3, 'year': 2031})
        html = r.content.decode()
        t('botão "Tudo do mês" sempre aparece', 'Tudo do mês' in html and 'exportar=tudo' in html)
        t('sem filtro, sem o botão "Com os filtros"', 'exportar=filtros' not in html)
        r = c.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'store': LOJA_A, 'pilar': 'MOVEL', 'seller': ''})
        html = r.content.decode()
        t('com filtro aparece "Com os filtros" levando os filtros', 'Com os filtros' in html
          and 'exportar=filtros' in html and 'pilar=MOVEL' in html, html.count('exportar='))
        t('"Tudo do mês" leva só a competência', 'href="?month=3&amp;year=2031&amp;exportar=tudo"' in html)

        print('\n== EXPORTAR TUDO (SUPERADMIN) ==')
        r = c.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'store': LOJA_A, 'exportar': 'tudo'})
        t('baixa um .xlsx', r.status_code == 200 and 'spreadsheetml' in r['Content-Type']
          and 'metas_03_2031.xlsx' in r['Content-Disposition'], r.get('Content-Disposition'))
        wb = planilha(r)
        t('abas: Metas por CN, Metas da loja, Filtros', wb.sheetnames == ['Metas por CN', 'Metas da loja', 'Filtros'])
        cn = linhas(wb['Metas por CN'])
        t('todos os CNs das duas lojas (ignora o filtro de loja)', len(cn) == 6, len(cn))
        t('cabeçalho', [x.value for x in wb['Metas por CN'][1]] == ['Loja', 'Consultor', 'Pilar', '% CN', 'Meta', 'Unidade'])
        ana_fixa = next(l for l in cn if l[1] == 'ANA TESTE ZZ' and l[2] == 'FIXA')
        t('Fixa em quantidade sai como Unidade, com o % CN', ana_fixa[3] == '100%' and ana_fixa[4] == 15
          and ana_fixa[5] == 'Unidade', ana_fixa)
        carla_movel = next(l for l in cn if l[1] == 'CARLA TESTE ZZ' and l[2] == 'MOVEL')
        t('Móvel em R$', carla_movel[4] == 2500 and carla_movel[5] == 'R$', carla_movel)
        celula = wb['Metas por CN'].cell(row=2, column=5)
        t('número formatado (R$ ou inteiro)', celula.number_format in ('"R$" #,##0.00', '#,##0'), celula.number_format)
        t('metas da loja das duas lojas', len(linhas(wb['Metas da loja'])) == 4)
        filtros = dict((a, b) for a, b in linhas(wb['Filtros']) + [list(next(wb['Filtros'].iter_rows(values_only=True)))])
        t('aba Filtros diz que é tudo', 'Nenhum' in str(filtros.get('Filtros')) and filtros.get('Competência') == '03/2031',
          filtros)

        print('\n== EXPORTAR COM FILTROS (SUPERADMIN) ==')
        r = c.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'store': LOJA_A, 'pilar': 'MOVEL', 'seller': '',
                                       'exportar': 'filtros'})
        wb = planilha(r)
        t('nome do arquivo marca o recorte', 'metas_03_2031_filtrado.xlsx' in r['Content-Disposition'])
        cn = linhas(wb['Metas por CN'])
        t('só os CNs da loja A no Móvel', sorted((l[0], l[1], l[2]) for l in cn)
          == [(LOJA_A, 'ANA TESTE ZZ', 'MOVEL'), (LOJA_A, 'CARLA TESTE ZZ', 'MOVEL')], cn)
        t('meta da loja só A/Móvel', linhas(wb['Metas da loja']) == [[LOJA_A, 'MOVEL', 5000, 'R$']],
          linhas(wb['Metas da loja']))
        filtros = {a: b for a, b in wb['Filtros'].iter_rows(values_only=True)}
        t('aba Filtros lista loja e pilar', filtros.get('Loja') == LOJA_A and filtros.get('Pilar') == 'MOVEL', filtros)
        r = c.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'seller': 'EVA TESTE ZZ', 'exportar': 'filtros'})
        t('filtro por vendedor', [l[1] for l in linhas(planilha(r)['Metas por CN'])] == ['EVA TESTE ZZ'] * 2)

        print('\n== GERENTE E CN: SÓ O QUE ELES VEEM ==')
        grupo = CommunicationGroup.objects.filter(name__icontains='GERENTES').first() \
            or CommunicationGroup.objects.create(name='GERENTES', created_by=admin)
        ger = User.objects.create(username='zz_ger_pbi_exp', email='zz_ger_pbi_exp@teste.invalid',
                                  hierarchy='PADRAO', pdv=LOJA_A, first_name='Gerente', last_name='Zz')
        grupo.members.add(ger)
        cg = Client()
        cg.force_login(ger)
        r = cg.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'exportar': 'tudo'})
        cn = linhas(planilha(r)['Metas por CN'])
        t('gerente: tudo = só a loja dele', cn and {l[0] for l in cn} == {LOJA_A} and len(cn) == 4, cn)
        r = cg.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'cn': 'ANA TESTE ZZ', 'exportar': 'filtros'})
        t('gerente com filtro de CN', [l[1] for l in linhas(planilha(r)['Metas por CN'])] == ['ANA TESTE ZZ'] * 2)
        r = cg.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'store': LOJA_B, 'exportar': 'filtros'})
        t('gerente não exporta outra loja pela URL', {l[0] for l in linhas(planilha(r)['Metas por CN'])} == {LOJA_A})

        cnu = User.objects.create(username='zz_cn_pbi_exp', email='zz_cn_pbi_exp@teste.invalid',
                                  hierarchy='PADRAO', pdv=LOJA_A, first_name='Carla', last_name='Teste Zz')
        cc = Client()
        cc.force_login(cnu)
        html = cc.get('/power-bi/metas/', {'month': 3, 'year': 2031}).content.decode()
        t('CN vê o botão "Minhas metas"', 'Minhas metas' in html and 'Com os filtros' not in html)
        r = cc.get('/power-bi/metas/', {'month': 3, 'year': 2031, 'seller': 'ANA TESTE ZZ', 'exportar': 'tudo'})
        cn = linhas(planilha(r)['Metas por CN'])
        t('CN exporta só as próprias metas', cn and {l[1] for l in cn} == {'CARLA TESTE ZZ'}, cn)
        raise _Rollback
except _Rollback:
    pass

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
