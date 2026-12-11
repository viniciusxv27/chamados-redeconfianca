"""Escala: grupo com até 4 semanas que se revezam, para intercalar as folgas (10/12/2026).

Pedido: "em /ponto/escala/grupos/novo/ (criação e edição) devo poder colocar até 4 semanas, para intercalar as
folgas". O grupo guarda quantas semanas tem e a segunda-feira da semana 1; cada data cai numa semana do ciclo.

Transação desfeita no fim, cache LocMem. A Sólides é simulada (nada sai daqui).
"""
import os
import sys
from datetime import date, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-rev'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-rev-local'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client

from tangerino import modelos_escala
from tangerino.models import EscalaConfig, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa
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


class Desfaz(Exception):
    pass


UTIL = dict(entrada1=time(8), saida1=time(12), entrada2=time(13), saida2=time(17))  # 8h


def semana(modelo, n, folgas):
    for d in range(7):
        if d in folgas:
            ModeloEscalaDia.objects.create(modelo=modelo, semana=n, dia_semana=d, folga=True)
        else:
            ModeloEscalaDia.objects.create(modelo=modelo, semana=n, dia_semana=d, **UTIL)


def post_dias(semanas):
    """Formulário: semana 1 com o prefixo antigo d<dia>_, as outras com s<n>d<dia>_."""
    dados = {}
    for n, folgas in enumerate(semanas, start=1):
        pre = 'd' if n == 1 else f's{n}d'
        for d in range(7):
            if d in folgas:
                dados[f'{pre}{d}_folga'] = 'on'
            else:
                dados.update({f'{pre}{d}_entrada1': '08:00', f'{pre}{d}_saida1': '12:00',
                              f'{pre}{d}_entrada2': '13:00', f'{pre}{d}_saida2': '17:00'})
    return dados


try:
    with transaction.atomic():
        A = Sector.objects.create(name='ZZ Revezamento Loja')
        sa = User.objects.create_user(username='zzrev.super', email='zzrev.super@exemplo-teste.local', password='x',
                                      first_name='Rev', last_name='Super', hierarchy='SUPERADMIN', sector=A)
        p = User.objects.create_user(username='zzrev.pedro', email='zzrev.pedro@exemplo-teste.local', password='x',
                                     first_name='Pedro', last_name='Rev', sector=A)
        conf = EscalaConfig.get()
        conf.horas_padrao = 44
        conf.save()
        base = date(2026, 12, 7)  # segunda

        print('== CICLO ==')
        g = ModeloEscala.objects.create(nome='ZZ Revezamento 2 semanas', setor=A, semanas=2, ciclo_inicio=base)
        semana(g, 1, {6})       # folga domingo: 6 dias × 8h = 48h
        semana(g, 2, {2, 6})    # folga quarta e domingo: 5 × 8h = 40h
        g = ModeloEscala.objects.prefetch_related('dias').get(pk=g.pk)
        t('semana 1 começa na segunda do ciclo', g.semana_do_ciclo(base) == 1 and g.semana_do_ciclo(base + timedelta(days=6)) == 1)
        t('a seguinte é a semana 2', g.semana_do_ciclo(base + timedelta(days=7)) == 2)
        t('e depois volta à 1', g.semana_do_ciclo(base + timedelta(days=14)) == 1)
        t('antes do início também segue o ciclo', g.semana_do_ciclo(base - timedelta(days=1)) == 2)
        t('carga de cada semana', (g.minutos_da_semana(1), g.minutos_da_semana(2)) == (48 * 60, 40 * 60))
        t('carga do grupo = média das semanas', g.minutos_semana == 44 * 60, g.minutos_semana)
        t('carga na data', g.minutos_na_data(base + timedelta(days=9)) == 40 * 60)
        qua1, qua2 = base + timedelta(days=2), base + timedelta(days=9)
        t('quarta da semana 1 trabalha, da semana 2 folga',
          not modelos_escala.celula_do_modelo(g, qua1)['folga'] and modelos_escala.celula_do_modelo(g, qua2)['folga'])
        ModeloEscalaPessoa.objects.create(colaborador=p, modelo=g)
        t('metas com a data: carga da semana', modelos_escala.metas_por_pessoa([p.pk], qua2) == {p.pk: 40 * 60})
        t('metas sem data: média', modelos_escala.metas_por_pessoa([p.pk]) == {p.pk: 44 * 60})
        um = ModeloEscala.objects.create(nome='ZZ Uma semana', setor=A)
        semana(um, 1, {6})
        t('grupo de 1 semana continua igual (sempre semana 1)', um.semana_do_ciclo(qua2) == 1
          and um.minutos_semana == 48 * 60)

        print('== GRADE DA ESCALA ==')
        c = Client()
        c.force_login(sa)
        r = c.get(f'/ponto/escala/?inicio={(base + timedelta(days=7)).isoformat()}&setor={A.pk}')
        linha = next((l for l in r.context['grade'] if l['colaborador'] and l['colaborador'].pk == p.pk), None)
        t('semana 2 na grade: meta de 40h e quarta de folga', linha and linha['meta_minutos'] == 40 * 60
          and linha['celulas'][2]['folga'] and not linha['celulas'][1]['folga'],
          linha and (linha['meta_minutos'], [x['folga'] for x in linha['celulas']]))

        print('== FORMULÁRIO ==')
        r = c.get(f'/ponto/escala/grupos/novo/?loja={A.pk}')
        html = r.content.decode()
        t('tela nova: escolhe de 1 a 4 semanas', 'name="semanas"' in html and all(
            f'<option value="{n}"' in html for n in (1, 2, 3, 4)))
        # Desde 11/12/2026 escolhe-se o mês (a semana 1 é a que tem o dia 1) no lugar da data da semana 1.
        t('tela nova: campos das semanas 2 a 4 e o mês', 's4d6_entrada1' in html and 'name="mes"' in html
          and 'name="ciclo_inicio"' not in html)
        dados = {'setor': A.pk, 'nome': 'ZZ Rev 4 semanas', 'semanas': '4', 'ciclo_inicio': '2026-12-09',
                 **post_dias([{6}, {0, 6}, {1, 6}, {6}])}
        r = c.post(f'/ponto/escala/grupos/novo/?loja={A.pk}', dados)
        novo = ModeloEscala.objects.filter(nome='ZZ Rev 4 semanas').prefetch_related('dias').first()
        t('salvou o grupo com 4 semanas', r.status_code == 302 and novo and novo.semanas == 4, r.status_code)
        t('início do ciclo vai para a segunda-feira', novo and novo.ciclo_inicio == date(2026, 12, 7), novo and novo.ciclo_inicio)
        t('28 dias gravados, folgas de cada semana', novo and novo.dias.count() == 28
          and novo.dias_por_semana(2)[0].folga and not novo.dias_por_semana(3)[0].folga
          and novo.dias_por_semana(3)[1].folga)
        r = c.get(f'/ponto/escala/grupos/{novo.pk}/')
        html = r.content.decode()
        t('editar mostra as semanas gravadas', 'value="4" selected' in html and 'name="s3d1_folga" checked' in html,
          html.count('s3d1_folga'))
        dados = {'setor': A.pk, 'nome': 'ZZ Rev 4 semanas', 'semanas': '2', 'ciclo_inicio': '2026-12-07',
                 **post_dias([{6}, {3, 6}, {1, 6}, {6}])}
        r = c.post(f'/ponto/escala/grupos/{novo.pk}/', dados)
        novo = ModeloEscala.objects.prefetch_related('dias').get(pk=novo.pk)
        t('editar para 2 semanas descarta as outras', novo.semanas == 2 and novo.dias.count() == 14
          and novo.dias_por_semana(2)[3].folga)
        dados = {'setor': A.pk, 'nome': 'ZZ Rev erro', 'semanas': '2', 'ciclo_inicio': '2026-12-07', **post_dias([{6}, {6}])}
        dados['s2d0_saida1'] = ''
        r = c.post(f'/ponto/escala/grupos/novo/?loja={A.pk}', dados)
        t('erro diz a semana', r.status_code == 200 and 'Semana 2 · Segunda' in r.content.decode()
          and not ModeloEscala.objects.filter(nome='ZZ Rev erro').exists())
        dados = {'setor': A.pk, 'nome': 'ZZ Rev 9', 'semanas': '9', **post_dias([{6}])}
        c.post(f'/ponto/escala/grupos/novo/?loja={A.pk}', dados)
        t('mais de 4 semanas vira 4', ModeloEscala.objects.filter(nome='ZZ Rev 9', semanas=4).exists())

        print('== LISTA, CÓPIA E SÓLIDES ==')
        r = c.get(f'/ponto/escala/grupos/?loja={A.pk}')
        html = r.content.decode()
        t('lista mostra as semanas do revezamento', 'data-semana-rev="2"' in html, html.count('data-semana-rev'))
        copia = modelos_escala._clonar(g, A.pk, sa)
        copia = ModeloEscala.objects.prefetch_related('dias').get(pk=copia.pk)
        t('cópia leva as semanas e o ciclo', copia.semanas == 2 and copia.ciclo_inicio == base
          and copia.dias.count() == 14 and copia.minutos_da_semana(2) == 40 * 60)
        t('assinatura muda com a 2ª semana', modelos_escala.assinatura(g) != modelos_escala.assinatura(um))
        g.aprovacao = ModeloEscala.APROVADA  # 10/12/2026: só grupo aprovado pela Diretoria vai para a Sólides
        g.save(update_fields=['aprovacao'])
        with mock.patch.object(modelos_escala, 'pode_gravar', return_value=True):
            okk, msg = modelos_escala.criar_na_solides(g, sa)
        t('revezamento não vai pela API da Sólides (só escala semanal)', not okk and 'semanas' in msg, msg)
        raise Desfaz
except Desfaz:
    pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
