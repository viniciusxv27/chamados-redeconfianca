"""/gestao-metas/<competência>/#fixa (01/12/2026): Y × Y da Fixa pela quantidade do banco e a tabela inteira na tela.

Pedido: "em /gestao-metas/2026-12/#fixa: nessa visão deve conseguir ver a tabela toda, mesmo que diminua o
tamanho das informações; nessa data em fixa especifico o YxY está zerado, pegue a quantidade de vendas do
pilar FIXA no banco e use como a informação referência".

O realizado de dez/2025 veio da planilha antiga só com o R$ da Fixa (sem quantidade); o Y × Y da Fixa é em
quantidade e ficava zerado. Agora, quando o mês do ano anterior está gravado sem a quantidade, a tela usa
a contagem de vendas da Fixa no banco de vendas (TV + banda larga, as regras da busca no banco).

O que este teste cobre:
- loja com o mês gravado sem quantidade → quantidade do banco, marcada "do banco", e o Y × Y refeito;
- loja com o mês gravado e sem venda no banco → 0; loja que nem existia (sem gravado, sem venda) → vazio;
- loja com a quantidade gravada → fica a gravada; tudo gravado → o banco nem é consultado;
- banco fora do ar → a tela abre com o que tem; o resultado fica em cache;
- outros pilares não mudam;
- a tela mostra o ícone/título "do banco" e a Fixa sempre cabe na largura (visao.js).

Transação desfeita no fim; cache LocMem; o banco de vendas é simulado (nada sai para a rede).
"""
import os
import pathlib
import sys
from datetime import date
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gfy'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gfy2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.test import Client

from gestao_metas import importacao
from gestao_metas import servicos as gm
from gestao_metas.models import Competencia, LojaMeta, MetaLoja, Realizado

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


def banco_falso(mes):
    chamadas.append(mes)
    chave = mes.strftime('%Y-%m')
    return {('ZZ YXY ALFA', chave, 'fixa'): [1500.0, 2, 13], ('ZZ YXY GAMA', chave, 'fixa'): [300.0, 0, 4],
            ('ZZ YXY ALFA', chave, 'movel'): [9999.0, 0, 0]}


marcador = transaction.atomic()
marcador.__enter__()
try:
    assert not Competencia.objects.filter(mes=date(2099, 12, 1)).exists()
    chefe = User.objects.create_user(username='zzgfy.chefe', email='zzgfy@exemplo-teste.local', password='x',
                                     first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
    alfa = LojaMeta.objects.create(nome='ZZ YXY ALFA', chave='ZZ YXY ALFA', regiao='ES', ordem=901)
    beta = LojaMeta.objects.create(nome='ZZ YXY BETA', chave='ZZ YXY BETA', regiao='ES', ordem=902)
    gama = LojaMeta.objects.create(nome='ZZ YXY GAMA', chave='ZZ YXY GAMA', regiao='ES', ordem=903)
    nova = LojaMeta.objects.create(nome='ZZ YXY NOVA', chave='ZZ YXY NOVA', regiao='SP', ordem=904)
    comp = Competencia.objects.create(mes=date(2099, 12, 1))
    ano = date(2098, 12, 1)
    # dez/2098: Alfa e Beta gravadas só com o R$ (como a planilha antiga); Gama com a quantidade; Nova não existia.
    Realizado.objects.create(loja=alfa, mes=ano, pilar='fixa', valor=Decimal('1900'), fonte=Realizado.PLANILHA)
    Realizado.objects.create(loja=beta, mes=ano, pilar='fixa', valor=Decimal('0'), fonte=Realizado.PLANILHA)
    Realizado.objects.create(loja=gama, mes=ano, pilar='fixa', valor=Decimal('500'), qtd_tv=1, qtd_fixa=6,
                             fonte=Realizado.BASE)
    Realizado.objects.create(loja=alfa, mes=ano, pilar='movel', valor=Decimal('8000'), fonte=Realizado.PLANILHA)
    MetaLoja.objects.create(competencia=comp, loja=alfa, pilar='fixa', meta=Decimal('30'), qtd_cns=3)
    MetaLoja.objects.create(competencia=comp, loja=alfa, pilar='movel', meta=Decimal('10000'))

    print('== Y × Y DA FIXA ==')
    cache.clear()  # LocMem deste teste
    with mock.patch.object(importacao, 'buscar_mes_no_banco', banco_falso):
        dados, _ctx = gm.montar(comp, ['fixa', 'movel'])
    linhas = {l['loja'].nome: l for l in dados['fixa']['linhas']}
    a, b, g, n = (linhas[x] for x in ('ZZ YXY ALFA', 'ZZ YXY BETA', 'ZZ YXY GAMA', 'ZZ YXY NOVA'))
    t('Alfa (gravada só com R$): quantidade do banco = TV 2 + Fixa 13 = 15', a['real_ano_anterior'] == 15
      and a['ano_do_banco'], a['real_ano_anterior'])
    t('… e o Y × Y deixa de ser zero (nova meta 30 ÷ 15 − 1 = +100%)', a['nova_meta'] == 30 and abs(a['yxy'] - 1.0) < 1e-9,
      (a['nova_meta'], a['yxy']))
    t('… o R$ do ano anterior continua o gravado', a['real_ano_anterior_valor'] == 1900.0)
    t('Beta (gravada, sem venda no banco): 0', b['real_ano_anterior'] == 0 and b['ano_do_banco'])
    t('Gama (quantidade gravada 7): fica a gravada, não a do banco (4)', g['real_ano_anterior'] == 7
      and not g['ano_do_banco'])
    t('Nova (não existia em dez/2098): continua sem o dado', n['real_ano_anterior'] is None and not n['ano_do_banco'])
    t('a soma da rede usa a referência nova', dados['fixa']['rede']['real_ano_anterior'] >= 15 + 7)
    t('o banco foi consultado uma vez, pelo mês do ano anterior', chamadas == [ano], chamadas)
    t('outros pilares não mudam (Móvel do ano anterior = R$ gravado)',
      {l['loja'].nome: l for l in dados['movel']['linhas']}['ZZ YXY ALFA']['real_ano_anterior'] == 8000.0)
    with mock.patch.object(importacao, 'buscar_mes_no_banco', banco_falso):
        gm.montar(comp, ['fixa'])
    t('a segunda abertura usa o cache (não vai ao banco de novo)', len(chamadas) == 1, chamadas)

    cache.clear()
    with mock.patch.object(importacao, 'buscar_mes_no_banco', side_effect=OSError('fora do ar')):
        dados, _ctx = gm.montar(comp, ['fixa'])
    a = {l['loja'].nome: l for l in dados['fixa']['linhas']}['ZZ YXY ALFA']
    t('banco fora do ar: a tela abre com o que tem (sem a quantidade)', a['real_ano_anterior'] is None
      and not a['ano_do_banco'])

    cache.clear()
    Realizado.objects.filter(loja=alfa, mes=ano, pilar='fixa').update(qtd_tv=0, qtd_fixa=11)
    Realizado.objects.filter(loja=beta, mes=ano, pilar='fixa').update(qtd_tv=0, qtd_fixa=0)
    chamadas.clear()
    with mock.patch.object(importacao, 'buscar_mes_no_banco', banco_falso):
        dados, _ctx = gm.montar(comp, ['fixa'])
    t('com a quantidade gravada em todas, o banco nem é consultado', chamadas == [], chamadas)
    t('… e vale a gravada (11)', {l['loja'].nome: l for l in dados['fixa']['linhas']}['ZZ YXY ALFA']['real_ano_anterior'] == 11)
    Realizado.objects.filter(loja=alfa, mes=ano, pilar='fixa').update(qtd_tv=None, qtd_fixa=None)

    print('\n== A TELA ==')
    cache.clear()
    c = Client()
    c.force_login(chefe)
    with mock.patch.object(importacao, 'buscar_mes_no_banco', banco_falso):
        html = c.get(f'/gestao-metas/{comp.codigo}/').content.decode()
    painel = html.split('id="painel-fixa"')[1].split('</section>')[0]
    linha = painel.split('data-loja="{}"'.format(alfa.id))[1].split('</tr>')[0]
    t('a célula do ano anterior da Alfa mostra 15 com o ícone "do banco" e o título',
      'gm-do-banco' in linha and '>15<' in linha.replace(' ', '').replace('</i>', '<') or ('gm-do-banco' in linha and ' 15' in linha),
      linha[linha.find('c-ano') - 40:linha.find('c-ano') + 400])
    t('… o título explica de onde veio', 'banco de vendas (Vivo GO)' in linha)
    t('… e a linha leva o 15 para o recálculo do Y × Y na tela', 'data-ano="15.0"' in painel.split('data-loja="{}"'.format(alfa.id))[1][:300])
    js = pathlib.Path('static/gestao_metas/visao.js').read_text(encoding='utf-8')
    t('visao.js: a Fixa sempre cabe na largura (zoom até 30%, caixinha marcada e travada)',
      "p.dataset.pilar === 'fixa'" in js and 'fixa ? 0.3 : 0.5' in js and 'caixaCaber.disabled = fixa' in js)
    t('a página pede a versão nova do visao.js', "visao.js' %}?v=2" in pathlib.Path(
        'templates/gestao_metas/competencia.html').read_text(encoding='utf-8'))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
