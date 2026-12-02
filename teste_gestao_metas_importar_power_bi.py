"""Gerenciamento de metas: botão "Importar metas" da competência fechada → /power-bi/manage/metas/ (02/12/2026).

Pedido: "Quando a competencia for fechada ... já deve ir automaticamente para /power-bi/manage/metas/ lembrando
da regra do /quadro-hc/ da divisão das metas, ou ... quando a competencia estiver fechada deve ter um botão
'Importar metas', onde ele deve poder ver uma prévia de como vai ficar e poder ajustar caso de algo errado".

Competência de mentira (03/2031) com duas lojas reais numa transação desfeita; a divisão automática do quadro
(completar_divisoes) é trocada por um dublê para a conta não depender de quem está no Quadro de HC hoje.
"""
import os
import sys
from datetime import date
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gm-pbi'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gm-pbi-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from gestao_metas import power_bi_sync
from gestao_metas.models import Competencia, HistoricoMeta, LojaMeta, MetaConsultor, MetaLoja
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


User = get_user_model()
with transaction.atomic():
    admin = User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
    pessoas = list(User.objects.filter(is_active=True).exclude(pk=admin.pk).order_by('id')[:3])
    loja_a, loja_b = list(LojaMeta.objects.filter(ativa=True).order_by('ordem', 'nome')[:2])
    GoalUpload.objects.filter(year=2031, month=3).delete()
    comp = Competencia.objects.create(mes=date(2031, 3, 1), status=Competencia.ABERTA)
    for loja, valor in ((loja_a, 10000), (loja_b, 8000)):
        MetaLoja.objects.create(competencia=comp, loja=loja, pilar='movel', meta=Decimal(valor))
    for p, (valor, pct) in zip(pessoas[:2], ((Decimal('6000'), 100), (Decimal('4000'), 80))):
        MetaConsultor.objects.create(competencia=comp, loja=loja_a, pilar='movel', colaborador=p,
                                     colaborador_nome=p.get_full_name() or p.username, percentual=pct, meta=valor,
                                     meta_loja=Decimal(10000), qtd_consultores=2)
    c = Client()
    c.force_login(admin)
    url = f'/gestao-metas/{comp.codigo}/importar-power-bi/'

    print('== ABERTA ==')
    html = c.get(f'/gestao-metas/{comp.codigo}/').content.decode()
    t('aberta: sem o botão Importar metas', 'importar-power-bi' not in html)
    r = c.get(url)
    t('aberta: a prévia volta para a competência', r.status_code == 302 and r['Location'].endswith(f'/{comp.codigo}/'))

    comp.status = Competencia.FECHADA
    comp.save(update_fields=['status'])
    with mock.patch('gestao_metas.servicos.completar_divisoes', return_value=0):
        print('== PRÉVIA ==')
        html = c.get(f'/gestao-metas/{comp.codigo}/').content.decode()
        t('fechada: botão Importar metas', 'importar-power-bi/' in html and 'Importar metas' in html)
        r = c.get(url)
        html = r.content.decode()
        t('a prévia abre', r.status_code == 200, r.status_code)
        t('mostra as duas lojas', loja_a.nome in html and loja_b.nome in html)
        t('mostra o campo de cada consultor', f'name="cn__{loja_a.id}__movel__{pessoas[0].id}"' in html)
        t('o mês ainda não tem carga: avisa que será criada', 'ela será criada' in html)
        t('a prévia não grava nada', not GoalUpload.objects.filter(year=2031, month=3).exists())
        prev = power_bi_sync.previa(comp, admin)
        la = next(x for x in prev['previa'] if x['loja'].id == loja_a.id)
        t('prévia: meta da loja e dos consultores', la['pilares']['movel']['novo'] == Decimal(10000)
          and sorted(m['metas']['movel']['novo'] for m in la['consultores']) == [Decimal(4000), Decimal(6000)], la)

        print('== IMPORTAR ==')
        campo = f'cn__{loja_a.id}__movel__{pessoas[0].id}'
        dados = {'loja': [str(loja_a.id)], campo: '5.500,00', 'orig__' + campo[4:]: '6000',
                 f'cn__{loja_a.id}__movel__{pessoas[1].id}': '4000', f'orig__{loja_a.id}__movel__{pessoas[1].id}': '4000'}
        r = c.post(url, dados)
        t('importa e vai para a tela do Power BI', r.status_code == 302 and '/power-bi/manage/metas/' in r['Location'],
          getattr(r, 'url', r.status_code))
        up = GoalUpload.objects.filter(year=2031, month=3).first()
        t('criou a carga do mês', up is not None)
        pdv = {e.store_name: e.goal_value for e in up.entries.filter(sheet_type=GoalEntry.SHEET_PDV_REAL)}
        cn = {e.user_name: e.goal_value for e in up.entries.filter(sheet_type=GoalEntry.SHEET_CN_REAL)}
        t('só a loja marcada entrou', len(pdv) == 1 and Decimal(10000) in pdv.values(), pdv)
        t('consultores com o ajuste da prévia', sorted(cn.values()) == [Decimal(4000), Decimal(5500)], cn)
        mc = MetaConsultor.objects.get(competencia=comp, loja=loja_a, pilar='movel', colaborador=pessoas[0])
        t('o ajuste ficou na meta do consultor', mc.meta == Decimal('5500.00'), mc.meta)
        t('o ajuste está no histórico', HistoricoMeta.objects.filter(
            competencia=comp, campo='meta_consultor', origem='Importar metas (prévia)').count() == 1)
        t('a importação está no histórico', HistoricoMeta.objects.filter(competencia=comp, campo='power_bi').exists())
        r = c.post(url, {})
        t('sem loja marcada: recusa', r.status_code == 302 and r['Location'].endswith('/importar-power-bi/'))
        r = c.post(url, {'loja': [str(loja_a.id)], campo: 'abc', 'orig__' + campo[4:]: '5500'})
        t('valor inválido: recusa sem gravar', r.status_code == 302 and r['Location'].endswith('/importar-power-bi/')
          and MetaConsultor.objects.get(pk=mc.pk).meta == Decimal('5500.00'))

    print('== PERMISSÃO ==')
    visual = User.objects.filter(is_active=True, is_superuser=False).exclude(pk__in=[p.pk for p in pessoas]).first()
    cv = Client()
    cv.force_login(visual)
    r = cv.get(url)
    t('quem não edita não abre', r.status_code in (302, 404), r.status_code)
    transaction.set_rollback(True)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
