"""Comissionamento (01/12/2026): versão em "Somente Atingimentos" não mostra valor nenhum.

Pedido: "No Card 'Visões do Comissionamento', o superadmin deve poder ativar 'Somente Atingimentos', onde as
visões daquela versão do comissionamento não vai mostrar valores nenhum, somente atingimentos".

O que este teste cobre:
- o card de /users/manage/system-config/ tem a caixinha por versão; marcar e desmarcar grava (e só o SUPERADMIN);
- a versão da tela (mês/ano/fase pedidos) decide: outra versão do mesmo mês continua com valores;
- HTML: todo "R$ 1.234,56" vira "—" no servidor, o aviso e o script que limpa o que o JS escrever entram na página;
  os percentuais continuam;
- os templates das visões não desenham os gráficos e a representatividade de R$, nem o botão Exportar;
- dados de gráfico: só o de atingimento;
- API do modal de vendas: colunas de receita/valor vazias e totais em R$ nulos; quantidades ficam;
- exportações recusadas;
- app: valores nulos (o app escreve "—"), atingimentos ficam.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import json
import os
import sys
from types import SimpleNamespace
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-csa'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-csa2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.test import Client, RequestFactory

from api_mobile.modulos.comissao import sem_valores
from users import commission_somente as cs
from users.commission_views import _charts_da_tela
from users.models import CommissionSpreadsheetVersion as V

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


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


rf = RequestFactory()


class Tudo(dict):
    """Dado de tela de mentira: qualquer chave existe (os templates somam campos com |add:)."""
    def __missing__(self, chave):
        return Tudo()


def pedido(user, **get):
    r = rf.get('/users/commission/', get)
    r.user = user
    r.session = {}
    setattr(r, '_messages', FallbackStorage(r))
    return r


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        chefe = User.objects.create_user(username='zzcsa.super', email='zzcsa.super@exemplo-teste.local',
                                         password='x', first_name='ZZ', last_name='Super', hierarchy='SUPERADMIN')
        comum = User.objects.create_user(username='zzcsa.comum', email='zzcsa.comum@exemplo-teste.local',
                                         password='x', first_name='ZZ', last_name='Comum')
        url = 'https://exemplo-teste.local/planilha.xlsx'
        kw = dict(year=2031, month=5, excel_comissao_url=url, excel_vendas_url=url, excel_base_pagamento_url=url,
                  excel_base_exclusao_url=url, status=V.STATUS_RELEASED)
        antes = V.objects.create(contestacao_phase='antes', **kw)
        pos = V.objects.create(contestacao_phase='pos', **kw)

        print('== O CARD DA CONFIGURAÇÃO ==')
        ca = Client(); ca.force_login(chefe)
        html = ca.get('/users/manage/system-config/').content.decode()
        t('a coluna "Somente atingimentos" aparece', 'Somente atingimentos' in html)
        t('com uma caixinha por versão', f'name="somente_{antes.id}"' in html and f'name="somente_{pos.id}"' in html)
        dados = {f'liberado_{v.id}': v.liberado_para for v in V.objects.all()}
        dados[f'somente_{antes.id}'] = '1'
        r = ca.post('/users/manage/system-config/visoes-comissionamento/', dados)
        antes.refresh_from_db(); pos.refresh_from_db()
        t('marcar grava só a versão marcada', r.status_code == 302 and antes.somente_atingimentos
          and not pos.somente_atingimentos, (r.status_code, antes.somente_atingimentos, pos.somente_atingimentos))
        outras = V.objects.exclude(pk__in=[antes.pk, pos.pk]).filter(somente_atingimentos=True).count()
        t('as outras versões não mudam', outras == 0, outras)
        html = ca.get('/users/manage/system-config/').content.decode()
        t('a caixinha volta marcada', f'name="somente_{antes.id}" value="1" checked' in html)
        dados.pop(f'somente_{antes.id}')
        ca.post('/users/manage/system-config/visoes-comissionamento/', dados)
        antes.refresh_from_db()
        t('desmarcar desliga', not antes.somente_atingimentos)
        cc = Client(); cc.force_login(comum)
        dados[f'somente_{antes.id}'] = '1'
        cc.post('/users/manage/system-config/visoes-comissionamento/', dados)
        antes.refresh_from_db()
        t('quem não é SUPERADMIN não liga', not antes.somente_atingimentos)
        antes.somente_atingimentos = True
        antes.save(update_fields=['somente_atingimentos'])

        print('\n== QUAL VERSÃO ==')
        t('a versão "antes" está em somente atingimentos', cs.ativo(pedido(chefe, year=2031, month=5, phase='antes')))
        t('a "pós" do mesmo mês não', not cs.ativo(pedido(chefe, year=2031, month=5, phase='pos')))
        t('referência sem versão: não', not cs.ativo_na_referencia(2031, 6, 'pos'))

        print('\n== HTML ==')
        pagina = ('<html><body><p>Total R$ 1.234,56</p><td>R$&nbsp;-12,00</td><span>R$0.00</span>'
                  '<b>87,5%</b><p>Valores em R$</p></body></html>')

        def tela(request):
            return HttpResponse(pagina)

        r = cs.mascarar(tela)(pedido(chefe, year=2031, month=5, phase='antes'))
        saida = r.content.decode()
        t('os valores viram "—"', '1.234,56' not in saida and '-12,00' not in saida and 'R$0.00' not in saida, saida)
        t('o percentual fica', '87,5%' in saida)
        t('"Valores em R$" sem número fica como está', 'Valores em R$' in saida)
        t('entra o aviso e o script que limpa o que o JS escrever',
          'rcSomenteAtingimentos' in saida and 'MutationObserver' in saida)
        t('Content-Length acompanha', r.get('Content-Length') in (None, str(len(r.content))))
        r = cs.mascarar(tela)(pedido(chefe, year=2031, month=5, phase='pos'))
        t('na versão "pós" nada muda', r.content.decode() == pagina)

        print('\n== TEMPLATES E GRÁFICOS ==')
        for nome, marcas in (('users/commission.html', ['<canvas id="chartComissoes"', '<canvas id="chartComposicao"']),
                             ('users/commission_gerente.html', ['<canvas id="chartComissoes"', '<canvas id="chartRepresentatividade"', 'commission/export']),
                             ('users/commission_coordenador.html', ['<canvas id="chartRemunCoord"', '<canvas id="chartRepresentatividadeLoja"',
                                                                     'commission/export'])):
            ctx = {'data': Tudo(pilares=[]), 'cns_resumo': [{'nome': 'ZZ'}], 'lojas_resumo': [{'pdv': 'ZZ'}],
                   'charts_json': '{}', 'lojas_resumo_json': '[]', 'is_coordenador': True}
            req = pedido(chefe)
            req.rc_somente_atingimentos = False
            normal = render_to_string(nome, ctx, request=req)
            req2 = pedido(chefe)
            req2.rc_somente_atingimentos = True
            oculto = render_to_string(nome, ctx, request=req2)
            presentes = [m for m in marcas if m in normal]
            t(f'{nome}: os blocos de R$ existem na visão normal', presentes, presentes)
            t(f'{nome}: e somem em "Somente atingimentos"', not any(m in oculto for m in presentes),
              [m for m in presentes if m in oculto])
        charts = {'atingimentos': {'labels': ['Móvel'], 'data': [90]}, 'comissoes': {'data': [100]},
                  'composicao': {'data': [1]}, 'bonus': {'data': [2]}}
        req = pedido(chefe, year=2031, month=5, phase='antes')
        t('dados de gráfico: só o de atingimento', _charts_da_tela(req, charts) == {'atingimentos': charts['atingimentos']},
          _charts_da_tela(req, charts))
        req = pedido(chefe, year=2031, month=5, phase='pos')
        t('na versão com valores, todos', _charts_da_tela(req, charts) == charts)

        print('\n== API DO MODAL E EXPORTAÇÕES ==')

        def api(request):
            return JsonResponse({'success': True, 'vendas_pago': [{'CLIENTE': 'ZZ', 'RECEITA': 99.9, 'Valor Plano': 50,
                                                                   'QTD': 1, '_tipo': 'pago'}],
                                 'vendas_exclusao': [{'Receita': 10}], 'total_pago': 1, 'total_exclusao': 1,
                                 'valor_total_pago': 99.9, 'valor_total_exclusao': 10})

        r = cs.mascarar(api)(pedido(chefe, year=2031, month=5, phase='antes'))
        d = json.loads(r.content)
        linha = d['vendas_pago'][0]
        t('receita e valor vazios', linha['RECEITA'] is None and linha['Valor Plano'] is None, linha)
        t('cliente e quantidade ficam', linha['CLIENTE'] == 'ZZ' and linha['QTD'] == 1 and linha['_tipo'] == 'pago')
        t('totais em R$ nulos, contagens ficam', d['valor_total_pago'] is None and d['valor_total_exclusao'] is None
          and d['total_pago'] == 1, d)
        t('e avisa a tela', d.get('somente_atingimentos') is True)

        def planilha(request):
            return HttpResponse(b'PK', content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

        r = cs.mascarar(planilha, recusar=True)(pedido(chefe, year=2031, month=5, phase='antes'))
        t('exportar é recusado (volta para a tela)', r.status_code == 302, r.status_code)
        r = cs.mascarar(planilha, recusar=True)(pedido(chefe, year=2031, month=5, phase='pos'))
        t('na versão com valores, exporta', r.status_code == 200 and r.content == b'PK')
        rotas = {p.name: p for p in __import__('users.urls', fromlist=['urlpatterns']).urlpatterns if getattr(p, 'name', '')}
        t('as rotas da comissão passam pelo mascaramento',
          all(getattr(rotas[n].callback, '__wrapped__', None) for n in
              ('commission', 'commission_export', 'commission_api', 'api_vendas_pilar', 'export_vendas_pilar')))

        print('\n== APP ==')
        dados = {'tipo': 'planilha', 'total': 1500.0, 'comissao_total': 900.0, 'premiacao_total': 300.0,
                 'total_pilares': 1200.0, 'aceleradores': {'seis_pilares': 10.0, 'campanha': 5.0},
                 'descontos': {'advertencia': 1.0, 'total': 1.0}, 'composicao': [{'rotulo': 'Comissão', 'valor': 900}],
                 'pilares': [{'nome': 'Móvel', 'atingimentos': [{'mes': 'mai', 'pct': 95.0}], 'media': 93.0,
                              'comissao': 100.0, 'premiacao_individual': 1.0, 'premiacao_coletiva': 2.0,
                              'hunter': 3.0, 'total': 106.0, 'pago': 7, 'exclusao': 1}]}
        s = sem_valores(dados)
        t('totais nulos', all(s[k] is None for k in ('total', 'comissao_total', 'premiacao_total', 'total_pilares')))
        t('aceleradores e descontos nulos', set(s['aceleradores'].values()) == {None} and set(s['descontos'].values()) == {None})
        t('composição em R$ some', s['composicao'] == [])
        p = s['pilares'][0]
        t('pilar sem valores', all(p[k] is None for k in ('comissao', 'premiacao_individual', 'premiacao_coletiva',
                                                           'hunter', 'total')), p)
        t('atingimentos e quantidades ficam', p['atingimentos'][0]['pct'] == 95.0 and p['media'] == 93.0
          and p['pago'] == 7)
        t('o original não é alterado', dados['total'] == 1500.0 and dados['pilares'][0]['comissao'] == 100.0)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
