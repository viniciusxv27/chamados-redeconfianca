"""Painel Diário (/vendas/painel/): as regras da planilha "Corrigir no portal" (18/12/2026) e as imagens do BSC PDV.\n\nPedido: "em /vendas/painel/ * Subir as mudanças do doc em anexo. em /vendas/painel/bsc/?visao=loja * As imagens em anexo,\na boa deve estar de 1 a 7, a media de 8 a 15 e a ruim de 16 a 23". Banco descartável; regras testadas função a função.\n"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vpc-'))
(PASTA / 'zz_vpc_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403
DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3',
                          'NAME': r'{PASTA}/banco.sqlite3'}}}}
class SemMigrations:
    def __contains__(self, item):
        return True
    def __getitem__(self, item):
        return None
MIGRATION_MODULES = SemMigrations()
USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vpc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vpc-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vpc_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402

from vendas import indicadores as ind  # noqa: E402
from vendas import painel as pn  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


def serv(**k):
    base = {'tipo_servico': 'ALTA', 'segmentacao': 'CONTROLE', 'plano_novo': '', 'servico': '', 'valor_plano': 100,
            'delta': None, 'portabilidade': False, 'receita': None}
    base.update(k)
    return base


print('== 1 · pesos com fibra ==')
t('Eletrônicos 8 e SVA 3', ind.PESOS_COM_FIBRA['eletronicos'] == 8 and ind.PESOS_COM_FIBRA['sva'] == 3)
t('pesos com fibra somam 100', sum(ind.PESOS_COM_FIBRA.values()) == 100)

print('== 2 · elegível 7/7 ou 6/6 ==')
tudo = {p: 1.0 for p, _ in ind.PILARES}
t('com fibra: 7 de 7 é elegível', ind.bsc(tudo, True)[1:] == (7, True))
t('com fibra: sem a Fixa não é (6 de 7)', ind.bsc({**tudo, 'fixa': .5}, True)[1:] == (6, False))
t('sem fibra: 6 de 6, a Fixa nem conta', ind.bsc({**tudo, 'fixa': None}, False)[1:] == (6, True))
t('Móvel deixou de ser o único obrigatório: falta qualquer pilar, não é elegível',
  ind.bsc({**tudo, 'sva': .9}, False)[2] is False and ind.bsc({**tudo, 'movel': .9}, True)[2] is False)
t('as 8 lojas do interior', len(ind.LOJAS_SEM_FIBRA) == 8 and ind.sem_fibra('São Fidélis') and ind.sem_fibra('Loja Piúma')
  and not ind.sem_fibra('Montserrat'))

print('== 3 e 18 · SIM Card em Smartphones ==')
r = ind._produto({'categoria_slv': 'eletronico', 'categoria': 'SimCard', 'valor_venda': 13, 'qtde': 2, 'nome_produto': 'SimCard 5G'})
t('SIM Card vai para Smartphones, subpilar SIM Card', r == ('smartphone', 'SIM Card', 26.0), r)
t('mas não é aparelho (attach/produtividade)', not pn.e_aparelho({'pilar': 'smartphone', 'sub': 'SIM Card'})
  and pn.e_aparelho({'pilar': 'smartphone', 'sub': 'Smartphone'}))

print('== 4 · Vivo Easy Mensal 35% ==')
r = ind._servico(serv(plano_novo='Vivo Controle Easy Lite 35GB Mensal', valor_plano=50), False)
t('Easy Mensal conta 35% do valor', r[0] == 'movel' and abs(r[2] - 17.5) < 1e-9, r)
r = ind._servico(serv(plano_novo='Vivo Controle Easy Lite 30GB Anual', valor_plano=50), False)
t('Easy Anual conta inteiro e marca o microindicador', r[2] == 50 and 'easy_anual' in r[4], r)
r = ind._servico(serv(plano_novo='Vivo Controle Easy Lite 21 30GB Anual'), False)
t('Easy 21 marca o microindicador Easy 21', 'easy_21' in r[4], r)

print('== 5 · volume da Fixa ==')
bl = ind._servico(serv(segmentacao='FIBRA', plano_novo='Vivo Fibra 500MB'), False)
tv = ind._servico(serv(segmentacao='FIBRA', plano_novo='Vivo TV Fibra'), False)
fixo = ind._servico(serv(segmentacao='FIBRA', plano_novo='Vivo Fixo Ilimitado'), False)
t('banda larga e TV somam 1', bl[3] == 1 and tv[3] == 1, (bl, tv))
t('fixo (voz) fica na Fixa sem somar volume', fixo[0] == 'fixa' and fixo[1] == 'Alta Fixo' and fixo[3] == 0, fixo)

print('== 6 · Casa 5G em Móvel ==')
r = ind._servico(serv(segmentacao='POS', plano_novo='Vivo Casa 5G 350GB', valor_plano=121.6), False)
t('Casa 5G é Móvel em R$, com o microindicador', r[0] == 'movel' and r[1] == 'Casa 5G' and r[2] == 121.6 and 'casa_5g' in r[4], r)
r = ind._servico(serv(segmentacao='FIBRA', plano_novo='Vivo Casa 5G'), False)
t('Casa 5G lançado como fibra também vai para Móvel', r[0] == 'movel', r)
r = ind._servico(serv(plano_novo='Controle 15GB'), False)
t('"15GB" não é confundido com 5G', 'casa_5g' not in r[4] and r[1] == 'Controle', r)

print('== 7 · Fixa no interior vira Móvel ==')
r = ind._servico(serv(segmentacao='FIBRA', plano_novo='Vivo Fibra 300MB', valor_plano=79.99), False, interior=True)
t('alta de fibra na loja do interior conta como Móvel em R$', r[0] == 'movel' and r[2] == 79.99 and r[3] == 1, r)
r = ind._servico(serv(segmentacao='FIBRA', plano_novo='Vivo Fibra 300MB'), False, interior=False)
t('nas demais lojas continua Fixa', r[0] == 'fixa')

print('== 8 · receita do Vivo Go ==')
r = ind._servico(serv(valor_plano=100, receita=80), False)
t('com receita, vale a receita', r[2] == 80, r)
r = ind._servico(serv(valor_plano=100), False)
t('sem receita, o plano', r[2] == 100, r)
r = ind._servico(serv(tipo_servico='MIGRACAO', valor_plano=160, delta=92, receita=156), False)
t('migração com receita usa a receita (não o delta)', r[2] == 156, r)
r = ind._servico(serv(tipo_servico='MIGRACAO', valor_plano=160, delta=92), False)
t('migração sem receita segue no delta', r[2] == 92, r)

print('== 15 · GAP com mínimo da meta do dia ==')
cal = ind.Calendario(date(2026, 12, 10))
c = ind.conta(900, 0, 1000, cal)
t('adiantado: GAP de Resultados não fica abaixo da meta do dia', c['gap_min'] == c['meta_du'] > c['gap'], c)
c = ind.conta(0, 0, 1000, cal)
t('atrasado: GAP é o que falta por dia', c['gap_min'] == c['gap'] > c['meta_du'], c)

print('== 16 · faixas da Matinal ==')
t('105% manter, 90-105 acelerar, abaixo de 90 atenção', [pn.cor_matinal(v) for v in (1.06, 1.05, 1.0, .9, .89, None)]
  == ['ok', 'ok', 'atencao', 'atencao', 'ruim', ''])

print('== 14 · attach ==')
t('capa, película, carregador/cabo e eletrônico fazem o attach', all(pn.vale_attach({'pilar': 'essenciais', 'sub': s_}) for s_ in
                                                                    ('Capa', 'Película', 'Carregadores'))
  and pn.vale_attach({'pilar': 'eletronicos', 'sub': 'Eletrônicos'}))
t('alça e outros não', not pn.vale_attach({'pilar': 'essenciais', 'sub': 'Alça'}) and not pn.vale_attach({'pilar': 'essenciais', 'sub': 'Outros'}))

print('== 20 · meta do D-1 da Fixa para cima ==')
x = pn.d1_fixa_inteira({'fixa': {'meta_du': 1.2, 'real_dia': 1, 'ating_dia': 1 / 1.2}, 'movel': {'meta_du': 10.4}})
t('1,2 vira 2 e o % do dia acompanha', x['fixa']['meta_du'] == 2 and x['fixa']['ating_dia'] == .5 and x['movel']['meta_du'] == 10.4, x)
x = pn.d1_fixa_inteira({'fixa': {'meta_du': 3.0, 'real_dia': 3, 'ating_dia': 1}})
t('número inteiro fica como está', x['fixa']['meta_du'] == 3)

print('== 23 · semana ==')
(a0, a1, da), (b0, b1, db) = pn._semana(date(2026, 12, 17))   # quinta
t('semana atual: segunda até a data (4 dias)', (a0, a1, da) == (date(2026, 12, 14), date(2026, 12, 17), 4))
t('semana passada: segunda a sábado (6 dias)', (b0, b1, db) == (date(2026, 12, 7), date(2026, 12, 12), 6))

print('== 21 · novato pelos 120 dias ==')
t('120 dias antes do início do mês', pn.NOVATO_DIAS == 120)

print('== 24 · RFM ==')
t('11 segmentos', len(pn.RFM_SEGMENTOS) == 11)
casos = {(10, 6): 'Campeões', (200, 4): 'Fiéis', (200, 6): 'Campeões', (60, 2): 'Potenciais fiéis', (30, 1): 'Recentes', (200, 1): 'Promissores',
         (400, 3): 'Precisam de atenção', (400, 1): 'Quase dormindo', (600, 4): 'Em risco', (800, 6): 'Não pode perder',
         (600, 1): 'Hibernando', (800, 1): 'Perdidos'}
errados = {k: pn.segmento_rfm(*k) for k, v in casos.items() if pn.segmento_rfm(*k) != v}
t('cada faixa cai no segmento certo', not errados, errados)
t('faixas de 120, 300, 480 e 720 dias', [pn._nota_r(d) for d in (120, 121, 300, 301, 480, 481, 720, 721)] == [5, 4, 4, 3, 3, 2, 2, 1])
t('todo segmento tem nome na lista', set(casos.values()) == {s_ for s_, _d in pn.RFM_SEGMENTOS})

print('== imagens do BSC PDV ==')
sit = [pn.situacao_bsc(p)[1] for p in (1, 7, 8, 15, 16, 23)]
t('boa 1-7, média 8-15, ruim 16-23', sit == ['Situação boa', 'Situação boa', 'Situação média', 'Situação média', 'Situação ruim',
                                              'Situação ruim'], sit)
import pathlib as _pl  # noqa: E402
t('as três imagens estão nos estáticos', all((_pl.Path('static/vendas/bsc_situacao') / f'situacao-{a}.jpg').exists()
                                             for a in ('boa', 'media', 'ruim')))
t('e o endereço sai do static', pn.situacao_bsc(3)[0].endswith('vendas/bsc_situacao/situacao-boa.jpg'))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
