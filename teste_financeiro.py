"""Financeiro (/financeiro/): acessos, títulos, baixas, bancos, conciliações, plano e rastreabilidade.

Pedido de 16/10/2026: módulo financeiro no menu Financeiro, só SUPERADMIN com
acesso — e quem ele liberar, parte por parte e ação por ação.

O que este teste cobre:

- só o SUPERADMIN entra; quem ele libera entra só nas partes e lojas liberadas;
- plano de contas padrão e contas novas;
- conta bancária e saldo;
- título com parcelas (centavos na última), baixa parcial, juros, quitação,
  estorno, edição de baixa, cancelamento e exclusão — com as travas;
- baixa em lote;
- extrato OFX e CSV: importa sem repetir, concilia sozinho o par certo,
  lança tarifa do extrato, desfaz;
- conciliação de cartões pelo NSU (conciliado, divergente, sem par);
- rastreabilidade: quem, o quê, quando, IP, dispositivo, antes/depois;
- todas as telas abrem.

Roda num sqlite descartável: o plano de contas padrão só nasce num plano vazio, e o dev já tem a carga real.
Nada sai para a rede.
"""
from datetime import timedelta
from decimal import Decimal
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fin-'))
(PASTA / 'zz_fin_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fin'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fin-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fin_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client
from django.utils import timezone

from financeiro import extrato, servicos
from financeiro.models import (AcessoFinanceiro, Baixa, ContaBancaria, ExtratoLinha, LogFinanceiro,
                               MovimentoBancario, PlanoConta, RecebivelCartao, Titulo)
from users.models import Sector

User = get_user_model()
D = Decimal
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


HOJE = timezone.localdate()
CABECALHOS = {'HTTP_USER_AGENT': 'ZZ-Navegador/1.0 (teste)', 'REMOTE_ADDR': '10.9.8.7'}

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        loja_a = Sector.objects.create(name='Loja ZZ Fin A', adabas='ZZA1')
        loja_b = Sector.objects.create(name='Loja ZZ Fin B', adabas='ZZB1')
        chefe = User.objects.create_user(username='zzz.finchefe', email='zzz.finchefe@exemplo-teste.local',
                                         password='S3nha!teste', first_name='ZZ', last_name='Chefe',
                                         hierarchy='SUPERADMIN')
        ana = User.objects.create_user(username='zzz.finana', email='zzz.finana@exemplo-teste.local',
                                       password='S3nha!teste', first_name='ZZ', last_name='Ana', sector=loja_a,
                                       hierarchy='ADMINISTRATIVO')
        beto = User.objects.create_user(username='zzz.finbeto', email='zzz.finbeto@exemplo-teste.local',
                                        password='S3nha!teste', first_name='ZZ', last_name='Beto', sector=loja_b,
                                        hierarchy='ADMINISTRATIVO')
        cc, ca, cb = Client(**CABECALHOS), Client(**CABECALHOS), Client(**CABECALHOS)
        cc.force_login(chefe); ca.force_login(ana); cb.force_login(beto)

        print('== QUEM ENTRA ==')
        r = cc.get('/financeiro/')
        t('o SUPERADMIN entra', r.status_code == 200, r.status_code)
        t('e vê o item no menu', '/financeiro/' in cc.get('/').content.decode())
        r = ca.get('/financeiro/')
        t('quem não foi liberado não entra', r.status_code == 302, r.status_code)
        # Gestor do caixa (ADMIN) chega ao PIS/Cofins pelo Financeiro (03/11/2026): vê o item, mas só aquela aba.
        from contagem_caixa.permissions import pode_piscofins
        menu = ca.get('/').content.decode()
        if pode_piscofins(ana):
            t('quem só tem PIS/Cofins cai nele', r.url == '/financeiro/pis-cofins/', r.url)
        else:
            t('nem vê o item no menu', 'href="/financeiro/"' not in menu)
        t('e não abre a tela de acessos', ca.get('/financeiro/acessos/').status_code == 302)

        r = cc.post('/financeiro/acessos/', {'user': ana.id, 'permissoes': ['pagar.ver', 'baixas.baixar', 'caixa.ver'],
                                             'lojas': [loja_a.id], 'observacao': 'teste', 'ativo': 'on'})
        acesso = AcessoFinanceiro.objects.filter(user=ana).first()
        t('o SUPERADMIN libera parte por parte',
          acesso is not None and set(acesso.permissoes) == {'pagar.ver', 'baixas.baixar', 'caixa.ver'}, getattr(acesso, 'permissoes', None))
        t('e recorta as lojas', acesso and list(acesso.lojas.values_list('id', flat=True)) == [loja_a.id])
        t('a mudança de acesso fica registrada', LogFinanceiro.objects.filter(acao='ACESSO', usuario=chefe).exists())
        ca = Client(**CABECALHOS); ca.force_login(ana)
        t('liberada, Ana entra', ca.get('/financeiro/').status_code == 200)
        t('e vê contas a pagar', ca.get('/financeiro/pagar/').status_code == 200)
        t('mas não contas a receber', ca.get('/financeiro/receber/').status_code == 302)
        t('nem bancos', ca.get('/financeiro/bancos/').status_code == 302)
        t('nem lança título (só ver)', ca.post('/financeiro/pagar/novo/', {}).status_code == 302
          and not Titulo.objects.exists())

        print('\n== PLANO DE CONTAS ==')
        cc.post('/financeiro/plano/padrao/')
        n = PlanoConta.objects.count()
        t('o plano padrão é criado num plano vazio', n > 40, n)
        cc.post('/financeiro/plano/padrao/')
        t('e não duplica', PlanoConta.objects.count() == n)
        aluguel = PlanoConta.objects.get(codigo='2.2.01')
        t('conta analítica recebe lançamento', aluguel.analitica and aluguel.tipo == 'DESPESA')
        cc.post('/financeiro/plano/nova/', {'codigo': '2.2.07', 'nome': 'Seguro predial'})
        t('subconta nova entra no grupo certo', PlanoConta.objects.filter(codigo='2.2.07', pai__codigo='2.2').exists())
        cc.post('/financeiro/plano/nova/', {'codigo': '7.1', 'nome': 'Sem pai'})
        t('sem a conta superior, não cria', not PlanoConta.objects.filter(codigo='7.1').exists())

        print('\n== CONTA BANCÁRIA ==')
        cc.post('/financeiro/bancos/nova/', {'nome': 'ZZ Itaú', 'tipo': 'CORRENTE', 'banco_codigo': '341',
                                            'saldo_inicial': '1.000,00', 'data_saldo_inicial': (HOJE - timedelta(days=60)).isoformat()})
        conta = ContaBancaria.objects.get(nome='ZZ Itaú')
        t('conta cadastrada com saldo inicial', conta.saldo() == D('1000.00'), conta.saldo())
        cc.post('/financeiro/bancos/nova/', {'nome': 'ZZ Caixa', 'tipo': 'CAIXA', 'saldo_inicial': '-50,00'})
        caixinha = ContaBancaria.objects.get(nome='ZZ Caixa')
        t('saldo inicial pode ser negativo', caixinha.saldo_inicial == D('-50.00'), caixinha.saldo_inicial)

        print('\n== TÍTULO COM PARCELAS ==')
        venc = HOJE + timedelta(days=5)
        r = cc.post('/financeiro/pagar/novo/', {
            'descricao': 'ZZ Aluguel', 'pessoa_nome': 'ZZ Imobiliária', 'pessoa_documento': '11.222.333/0001-81',
            'vencimento': venc.isoformat(), 'valor': '100,00', 'parcelas': '3', 'intervalo': 'MENSAL',
            'plano': aluguel.id, 'loja': loja_a.id, 'forma': 'BOLETO'})
        parcelas = list(Titulo.objects.filter(descricao='ZZ Aluguel').order_by('parcela'))
        t('três parcelas', len(parcelas) == 3, len(parcelas))
        t('os centavos vão para a última', [p.valor for p in parcelas] == [D('33.33'), D('33.33'), D('33.34')],
          [p.valor for p in parcelas])
        t('de mês em mês', parcelas[1].vencimento.month == (venc.month % 12) + 1)
        t('mesmo grupo', len({p.grupo for p in parcelas}) == 1 and parcelas[2].rotulo_parcela == '3/3')
        cc.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ Internet', 'vencimento': venc.isoformat(), 'valor': '50',
                                           'parcelas': '2', 'valor_modo': 'parcela', 'loja': loja_b.id})
        t('"valor de cada parcela" multiplica', list(Titulo.objects.filter(descricao='ZZ Internet')
                                                     .values_list('valor', flat=True)) == [D('50.00'), D('50.00')])
        cc.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ Ruim', 'vencimento': venc.isoformat(), 'valor': 'abc'})
        t('valor ilegível não lança', not Titulo.objects.filter(descricao='ZZ Ruim').exists())
        # 08/12/2026: o plano de contas classifica a despesa no /contas-a-pagar/ — conta a pagar sem ele não entra.
        cc.post('/financeiro/pagar/novo/', {'descricao': 'ZZ Sem plano', 'vencimento': venc.isoformat(), 'valor': '10',
                                           'loja': loja_a.id})
        t('conta a pagar sem plano de contas não lança (08/12/2026)',
          not Titulo.objects.filter(descricao='ZZ Sem plano').exists())

        print('\n== NÚMERO DO LANÇAMENTO ==')
        internet = Titulo.objects.filter(descricao='ZZ Internet').order_by('parcela')
        t('parcelas dividem o mesmo Nº', len({p.numero for p in parcelas}) == 1 and parcelas[0].numero, [p.numero for p in parcelas])
        t('o lançamento seguinte é o próximo Nº', internet[0].numero == parcelas[0].numero + 1 == internet[1].numero,
          (parcelas[0].numero, [i.numero for i in internet]))
        h = cc.get(f'/financeiro/pagar/?q=Nº {internet[0].numero}').content.decode()
        t('busca pelo Nº acha o lançamento', '>ZZ Internet</a>' in h and '>ZZ Aluguel</a>' not in h)
        t('o Nº aparece na lista e no título', f'Nº {internet[0].numero}' in h
          and f'Nº {internet[0].numero}' in cc.get(f'/financeiro/titulo/{internet[0].id}/').content.decode())
        sem = Titulo.objects.create(tipo='PAGAR', descricao='ZZ Sem Nº', valor=D('5'), vencimento=HOJE)
        servicos.numerar()
        sem.refresh_from_db()
        t('título criado sem Nº (código antigo) ganha o próximo', sem.numero == internet[0].numero + 1, sem.numero)
        sem.delete()

        print('\n== EXPORTAR ==')
        import io as _io
        from openpyxl import load_workbook
        t('botão Exportar na lista', 'exportar=xlsx' in cc.get('/financeiro/pagar/').content.decode())
        r = cc.get('/financeiro/pagar/?q=ZZ Aluguel&exportar=xlsx')
        folha = load_workbook(_io.BytesIO(r.content)).active if r.status_code == 200 else None
        linhas = list(folha.iter_rows(min_row=2, values_only=True)) if folha else []
        dados = [l for l in linhas if l[2] == 'ZZ Aluguel']
        t('exporta o Excel com os filtros (todas as parcelas, com Nº e saldo)', r['Content-Type'].startswith(
            'application/vnd.openxmlformats') and len(dados) == 3 and dados[0][0] == parcelas[0].numero
          and float(dados[0][16]) == float(parcelas[0].saldo) and linhas[-1][2] == 'Total', (r.status_code, dados[:1]))
        t('exportação fica no log', LogFinanceiro.objects.filter(acao='EXPORTAR', usuario=chefe).exists())
        r = cb.get('/financeiro/pagar/?exportar=xlsx')
        nomes = [l[2] for l in load_workbook(_io.BytesIO(r.content)).active.iter_rows(min_row=2, values_only=True)] \
            if r.status_code == 200 else ['?']
        t('quem vê só a loja dele exporta só a loja dele', 'ZZ Aluguel' not in nomes, (r.status_code, nomes[:5]))

        print('\n== RATEIO COM LOJA DIGITADA ==')
        cc.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ Rateio Livre', 'vencimento': venc.isoformat(), 'valor': '300,00',
                                           'parcelas': '1', 'ratear': '1', 'rateio_loja': [loja_a.id, 'outra', 'outra'],
                                           'rateio_outra': ['', 'ZZ Loja Parceira', 'loja zz fin b'],
                                           'rateio_valor': ['150,00', '100,00', '50,00']})
        livre = Titulo.objects.filter(descricao='ZZ Rateio Livre').first()
        rs = list(livre.rateios.order_by('-valor')) if livre else []
        t('lança com loja digitada no rateio', livre is not None and [(r.loja_id, r.loja_nome, r.valor) for r in rs]
          == [(loja_a.id, '', D('150.00')), (None, 'ZZ Loja Parceira', D('100.00')), (loja_b.id, '', D('50.00'))],
          [(r.loja_id, r.loja_nome, r.valor) for r in rs])
        t('a loja do título é a cadastrada de maior parte', livre is not None and livre.loja_id == loja_a.id)
        t('aparece na tela do título', livre is not None and 'ZZ Loja Parceira' in cc.get(f'/financeiro/titulo/{livre.id}/').content.decode())
        cc.post(f'/financeiro/titulo/{livre.id}/ratear/', {'ratear': '1', 'rateio_loja': ['outra', 'outra'], 'rateio_outra': ['ZZ X', 'zz x'],
                                                          'rateio_valor': ['200', '100']})
        t('a mesma loja digitada duas vezes não passa', livre.rateios.filter(loja_nome='ZZ Loja Parceira').exists())
        cc.post(f'/financeiro/titulo/{livre.id}/ratear/', {'ratear': '1', 'rateio_loja': ['outra', loja_b.id], 'rateio_outra': ['', ''],
                                                          'rateio_valor': ['200', '100']})
        t('outra loja sem nome não passa', livre.rateios.filter(loja_nome='ZZ Loja Parceira').exists())
        r = cc.post(f'/financeiro/titulo/{livre.id}/ratear/', {'ratear': '1', 'rateio_loja': ['outra', loja_b.id], 'rateio_outra': ['ZZ Nova', ''],
                                                              'rateio_valor': ['200', '100']}, follow=True)
        livre.refresh_from_db()
        t('editar o rateio troca pela loja digitada', sorted((r.loja_nome or r.loja.name, r.valor) for r in livre.rateios.all())
          == [('Loja ZZ Fin B', D('100.00')), ('ZZ Nova', D('200.00'))] and livre.loja_id == loja_b.id)

        print('\n== RATEIO COM OS SETORES (07/12/2026) ==')
        setor_rh = Sector.objects.create(name='ZZ Setor RH Fin')
        html = cc.get('/financeiro/pagar/').content.decode()
        t('o rateio de quem vê todas traz os setores, separados das lojas',
          f'<option value="{setor_rh.id}">ZZ Setor RH Fin</option>' in html and '<optgroup label="Setores">' in html
          and '<optgroup label="Lojas">' in html, html.count('optgroup'))
        cc.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ Rateio Setor', 'vencimento': venc.isoformat(), 'valor': '300,00',
                                           'parcelas': '1', 'ratear': '1', 'rateio_loja': [loja_a.id, setor_rh.id],
                                           'rateio_outra': ['', ''], 'rateio_valor': ['100,00', '200,00']})
        do_setor = Titulo.objects.filter(descricao='ZZ Rateio Setor').first()
        t('lança rateado entre loja e setor', do_setor is not None and sorted(
            (r.loja_id, r.valor) for r in do_setor.rateios.all()) == sorted([(loja_a.id, D('100.00')), (setor_rh.id, D('200.00'))]))
        html = cc.get(f'/financeiro/pagar/?loja={setor_rh.id}').content.decode()
        t('a lista filtra pelo setor (métrica de gasto do setor)', 'ZZ Rateio Setor' in html and 'ZZ Aluguel' not in html
          and 'Loja / setor' in html)
        r = cb.get('/financeiro/pagar/')
        t('quem tem loja restrita não vê os setores no rateio', f'value="{setor_rh.id}"' not in r.content.decode())
        r = cb.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ Rateio Setor B', 'vencimento': venc.isoformat(), 'valor': '300,00',
                                               'parcelas': '1', 'ratear': '1', 'rateio_loja': [loja_b.id, setor_rh.id],
                                               'rateio_outra': ['', ''], 'rateio_valor': ['100,00', '200,00']})
        t('… nem rateia para eles', not Titulo.objects.filter(descricao='ZZ Rateio Setor B').exists())

        print('\n== RATEIO POR MARCAÇÃO NO TÍTULO (07/12/2026) ==')
        html = cc.get(f'/financeiro/titulo/{do_setor.id}/').content.decode()
        t('o editor lista lojas e setores para marcar', f'<input type="checkbox" value="{setor_rh.id}"' in html
          and f'<input type="checkbox" value="{loja_a.id}"' in html and 'data-rateio-grupo-todas' in html)
        t('o rateio de hoje vem marcado com o valor', f'data-loja="{setor_rh.id}" data-nome="" data-valor="200.00"' in html)
        t('linha de valor sai do modelo (não vai no envio sem marcar)', '<template id="finRateioLinha">' in html)
        import os as _os
        if _os.environ.get('ZZ_HTML_TITULO'):
            open(_os.environ['ZZ_HTML_TITULO'], 'w').write(html)
        cc.post(f'/financeiro/titulo/{do_setor.id}/ratear/', {'ratear': '1', 'rateio_loja': [loja_a.id, loja_b.id, setor_rh.id],
                                                             'rateio_outra': ['', '', ''], 'rateio_valor': ['100,00', '100,00', '100,00']})
        t('salva o rateio marcado em três', sorted(r.loja_id for r in do_setor.rateios.all()) == sorted([loja_a.id, loja_b.id, setor_rh.id]))

        print('\n== CENTRO DE CUSTO NO LANÇAMENTO (07/12/2026) ==')
        html = cc.get('/financeiro/pagar/').content.decode()
        t('o campo virou "Centro de custo" com os setores', '>Centro de custo</label>' in html
          and f'<option value="{setor_rh.id}" >ZZ Setor RH Fin</option>' in html, setor_rh.id)
        cc.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ CC Setor', 'vencimento': venc.isoformat(), 'valor': '80,00',
                                           'parcelas': '1', 'loja': setor_rh.id})
        t('lança com um setor como centro de custo', Titulo.objects.filter(descricao='ZZ CC Setor', loja=setor_rh).exists())
        cb.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ CC Setor B', 'vencimento': venc.isoformat(), 'valor': '80,00',
                                           'parcelas': '1', 'loja': setor_rh.id})
        t('quem tem loja restrita não lança em setor', not Titulo.objects.filter(descricao='ZZ CC Setor B').exists())

        print('\n== Nº DO CHAMADO NA CONTA A PAGAR (07/12/2026) ==')
        html = cc.get('/financeiro/pagar/').content.decode()
        t('o campo virou "Nº do chamado (opcional)"', 'Nº do chamado <span' in html and '(opcional)' in html
          and 'name="numero_chamado"' in html and 'name="numero_documento"' not in html)
        html = cc.get('/financeiro/receber/').content.decode()
        t('no a receber segue o Nº do documento', 'name="numero_documento"' in html)
        cc.post('/financeiro/pagar/novo/', {'plano': aluguel.id, 'descricao': 'ZZ Com chamado', 'vencimento': venc.isoformat(), 'valor': '55,00',
                                           'parcelas': '1', 'numero_chamado': ' 4321 '})
        com_ch = Titulo.objects.filter(descricao='ZZ Com chamado').first()
        t('grava o nº do chamado', com_ch is not None and com_ch.numero_chamado == '4321', com_ch and com_ch.numero_chamado)
        from contas_pagar.servicos import linha_do_financeiro
        t('vai para as Observações do Fluxo Diário', linha_do_financeiro(com_ch)['Observações'] == 'ZZ Com chamado - Nº Chamado 4321',
          linha_do_financeiro(com_ch)['Observações'])
        sem_ch = Titulo.objects.filter(descricao='ZZ CC Setor').first()
        t('sem chamado, a observação fica como era', linha_do_financeiro(sem_ch)['Observações'] == 'ZZ CC Setor')
        from contas_pagar.servicos import do_financeiro_no_periodo
        linhas = [l for l in do_financeiro_no_periodo(venc, venc) if l['titulo_id'] == com_ch.id]
        t('a linha do painel traz o chamado', linhas and linhas[0]['observacoes'].endswith('- Nº Chamado 4321'), linhas)
        Titulo.objects.filter(pk=com_ch.pk).update(numero_documento='NF 999')
        cc.post(f'/financeiro/titulo/{com_ch.id}/editar/', {'plano': aluguel.id, 'descricao': 'ZZ Com chamado', 'vencimento': venc.isoformat(),
                                                           'valor': '55,00', 'numero_chamado': '777', 'numero_documento': 'NF 999'})
        com_ch.refresh_from_db()
        t('editar troca o chamado e mantém o documento', (com_ch.numero_chamado, com_ch.numero_documento) == ('777', 'NF 999'),
          (com_ch.numero_chamado, com_ch.numero_documento))
        html = cc.get(f'/financeiro/titulo/{com_ch.id}/').content.decode()
        t('a tela do título mostra o chamado', 'Nº do chamado</dt>' in html and '777' in html)
        t('a busca acha pelo chamado', 'ZZ Com chamado' in cc.get('/financeiro/pagar/?q=777').content.decode())

        print('\n== FILTRO FORMA DE PAGAMENTO (07/12/2026) ==')
        Titulo.objects.filter(descricao='ZZ Rateio Setor').update(forma='PIX')
        html = cc.get('/financeiro/pagar/').content.decode()
        t('a lista tem o filtro Forma de pagamento', 'name="forma"' in html and '<option value="PIX"' in html)
        html = cc.get('/financeiro/pagar/?forma=PIX').content.decode()
        t('filtra pela forma prevista', 'ZZ Rateio Setor' in html and 'ZZ Rateio Livre' not in html)
        html = cc.get('/financeiro/pagar/?forma=PIX&exportar=xlsx')
        t('a exportação segue a forma', html.status_code == 200)
        html = cc.get('/financeiro/pagar/?forma=sem').content.decode()
        t('"Sem forma informada" tira os que têm forma', 'ZZ Rateio Setor' not in html)

        print('\n== RECORTE POR LOJA ==')
        da_b = Titulo.objects.filter(descricao='ZZ Internet').first()
        html = ca.get('/financeiro/pagar/').content.decode()
        t('Ana vê o título da loja dela', 'ZZ Aluguel' in html)
        t('e não o da outra loja', 'ZZ Internet' not in html)
        t('nem abre pelo endereço', ca.get(f'/financeiro/titulo/{da_b.id}/').status_code == 404)

        print('\n== BAIXA ==')
        p1 = parcelas[0]
        r = cc.post(f'/financeiro/titulo/{p1.id}/baixar/', {'data': HOJE.isoformat(), 'valor': '20,00', 'conta': conta.id,
                                                           'forma': 'PIX'})
        p1.refresh_from_db()
        t('baixa parcial', p1.status == 'PARCIAL' and p1.saldo == D('13.33'), (p1.status, p1.saldo))
        mov = MovimentoBancario.objects.get(baixa__titulo=p1)
        t('o pagamento sai da conta (negativo)', mov.valor == D('-20.00'), mov.valor)
        r = cc.post(f'/financeiro/titulo/{p1.id}/baixar/', {'data': HOJE.isoformat(), 'valor': '50', 'conta': conta.id,
                                                           'forma': 'PIX'})
        t('não baixa mais que o saldo', Baixa.objects.filter(titulo=p1).count() == 1)
        r = cc.post(f'/financeiro/titulo/{p1.id}/baixar/', {'data': (HOJE + timedelta(days=9)).isoformat(), 'valor': '13,33',
                                                           'conta': conta.id, 'forma': 'PIX'})
        t('nem com data no futuro', Baixa.objects.filter(titulo=p1).count() == 1)
        cc.post(f'/financeiro/titulo/{p1.id}/baixar/', {'data': HOJE.isoformat(), 'valor': '13,33', 'juros': '1,00',
                                                       'multa': '0,50', 'conta': conta.id, 'forma': 'BOLETO'})
        p1.refresh_from_db()
        t('quitou', p1.status == 'QUITADO' and p1.saldo == D('0'), (p1.status, p1.saldo))
        segunda = Baixa.objects.filter(titulo=p1, estornada=False).order_by('-id').first()
        t('juros e multa saem da conta junto', segunda.total == D('14.83') and segunda.movimento.valor == D('-14.83'))
        t('saldo da conta', conta.saldo() == D('1000.00') - D('20.00') - D('14.83'), conta.saldo())
        r = cc.post(f'/financeiro/titulo/{p1.id}/baixar/', {'data': HOJE.isoformat(), 'valor': '1', 'conta': conta.id, 'forma': 'PIX'})
        t('título quitado não recebe baixa', Baixa.objects.filter(titulo=p1).count() == 2)

        print('\n== BAIXA PELO VALOR PAGO ==')
        def novo_titulo(valor):
            n = Titulo.objects.get(pk=p1.pk)
            n.pk = None
            n.valor, n.status, n.valor_baixado = D(valor), 'ABERTO', D('0')
            n.save()
            return n
        conta_vp = ContaBancaria.objects.create(nome='ZZ CONTA VALOR PAGO', agencia='1', conta='ZZVP1')
        for nome, valor, dados, esperado in (
            ('pago igual ao saldo quita', '100', {'pago': '100,00'}, ('QUITADO', D('100'), D('0'), D('0'))),
            ('pago a mais: a diferença vira juros e quita', '100', {'pago': '107,50'}, ('QUITADO', D('100'), D('7.50'), D('0'))),
            ('pago a menos sem quitar: parcial do valor pago', '100', {'pago': '60'}, ('PARCIAL', D('60'), D('0'), D('0'))),
            ('pago a menos quitando: a diferença vira desconto', '100', {'pago': '95', 'quitar': '1'}, ('QUITADO', D('100'), D('0'), D('5'))),
            ('com juros digitado: principal = pago - juros', '100', {'pago': '103', 'juros': '3'}, ('QUITADO', D('100'), D('3'), D('0'))),
        ):
            n = novo_titulo(valor)
            cc.post(f'/financeiro/titulo/{n.id}/baixar/', {'data': HOJE.isoformat(), 'conta': conta_vp.id, 'forma': 'PIX', **dados})
            n.refresh_from_db()
            b = Baixa.objects.filter(titulo=n).first()
            got = (n.status, b and b.valor, b and b.juros, b and b.desconto)
            t(nome, got == esperado and b.total == D(dados['pago'].replace(',', '.')), got)

        print('\n== CONTAS PAGAS: CORRIGIR E ESTORNAR ==')
        cc.post(f'/financeiro/baixa/{segunda.id}/editar/', {'data': HOJE.isoformat(), 'valor': '13,33', 'juros': '2,00',
                                                           'conta': conta.id, 'forma': 'BOLETO'})
        segunda.refresh_from_db()
        t('corrigir a baixa ajusta o movimento', segunda.juros == D('2.00') and segunda.multa == D('0')
          and segunda.movimento.valor == D('-15.33'), (segunda.juros, segunda.movimento.valor))
        r = cc.post(f'/financeiro/baixa/{segunda.id}/estornar/', {'motivo': 'ok'})
        segunda.refresh_from_db()
        t('estorno exige motivo', not segunda.estornada)
        cc.post(f'/financeiro/baixa/{segunda.id}/estornar/', {'motivo': 'pago na conta errada'})
        segunda.refresh_from_db(); p1.refresh_from_db()
        t('estornada, o título volta a parcial', segunda.estornada and p1.status == 'PARCIAL', p1.status)
        t('e o movimento sai do saldo', segunda.movimento.estornado and conta.saldo() == D('980.00'), conta.saldo())
        t('a baixa estornada fica no histórico', Baixa.objects.filter(titulo=p1).count() == 2)
        html = cc.get('/financeiro/pagas/').content.decode()
        t('contas pagas lista a baixa válida', 'ZZ Aluguel' in html)

        print('\n== CANCELAR E EXCLUIR ==')
        cc.post(f'/financeiro/titulo/{p1.id}/cancelar/', {'motivo': 'não devia existir'})
        p1.refresh_from_db()
        t('com baixa válida, não cancela', p1.status == 'PARCIAL')
        p3 = parcelas[2]
        cc.post(f'/financeiro/titulo/{p3.id}/cancelar/', {'motivo': 'contrato encerrado'})
        p3.refresh_from_db()
        t('sem baixa, cancela com motivo', p3.status == 'CANCELADO' and p3.motivo_cancelamento == 'contrato encerrado')
        cc.post(f'/financeiro/titulo/{p1.id}/excluir/')
        t('quem já teve baixa não se exclui', Titulo.objects.filter(pk=p1.pk).exists())
        p2 = parcelas[1]
        cc.post(f'/financeiro/titulo/{p2.id}/excluir/')
        t('lançado por engano, exclui', not Titulo.objects.filter(pk=p2.pk).exists())
        t('e a exclusão fica registrada com o que era',
          LogFinanceiro.objects.filter(acao='EXCLUIR', objeto_id=str(p2.pk), antes__descricao='ZZ Aluguel').exists())

        print('\n== BAIXA EM LOTE ==')
        rec = servicos.criar_titulos({'tipo': 'RECEBER', 'descricao': 'ZZ Repasse', 'vencimento': HOJE, 'valor': D('300'),
                                      'loja': loja_a}, usuario=chefe, parcelas=2)
        r = cc.post('/financeiro/baixas/lote/', {'titulos': [x.id for x in rec], 'data': HOJE.isoformat(),
                                                 'conta': conta.id, 'forma': 'TED'})
        t('as duas baixadas pelo saldo', all(Titulo.objects.get(pk=x.pk).status == 'QUITADO' for x in rec))
        t('recebimento entra na conta (positivo)',
          set(MovimentoBancario.objects.filter(baixa__titulo__in=rec).values_list('valor', flat=True)) == {D('150.00')})
        t('Ana (só "dar baixa") abre a tela de baixa de títulos', ca.get('/financeiro/baixas/').status_code == 200)

        print('\n== FORMA DA BAIXA = A INDICADA NO TÍTULO (07/12/2026) ==')
        com_forma = servicos.criar_titulos({'tipo': 'PAGAR', 'descricao': 'ZZ Forma PIX', 'vencimento': HOJE, 'valor': D('40'),
                                            'loja': loja_a, 'forma': 'PIX'}, usuario=chefe)[0]
        sem_forma = servicos.criar_titulos({'tipo': 'PAGAR', 'descricao': 'ZZ Sem forma', 'vencimento': HOJE, 'valor': D('30'),
                                            'loja': loja_a}, usuario=chefe)[0]
        html = cc.get(f'/financeiro/titulo/{com_forma.id}/').content.decode()
        t('a tela do título não pede a forma (mostra a indicada)', 'a indicada no título' in html
          and '<div class="fin-forma-escolha" hidden>' in html)
        html = cc.get(f'/financeiro/titulo/{sem_forma.id}/').content.decode()
        t('sem forma indicada, pergunta', '<div class="fin-forma-fixa" hidden>' in html)
        html = cc.get('/financeiro/baixas/').content.decode()
        t('a lista leva a forma do título para o modal', 'data-forma="PIX" data-forma-rotulo="PIX"' in html)
        cc.post(f'/financeiro/titulo/{com_forma.id}/baixar/', {'data': HOJE.isoformat(), 'pago': '40,00', 'conta': conta.id})
        b = Baixa.objects.filter(titulo=com_forma).first()
        t('baixa sem mandar a forma usa a do título', b is not None and b.forma == 'PIX', b and b.forma)
        cc.post(f'/financeiro/titulo/{sem_forma.id}/baixar/', {'data': HOJE.isoformat(), 'pago': '30,00', 'conta': conta.id})
        t('título sem forma ainda exige escolher', not Baixa.objects.filter(titulo=sem_forma).exists())
        lote = servicos.criar_titulos({'tipo': 'PAGAR', 'descricao': 'ZZ Lote', 'vencimento': HOJE, 'valor': D('20'),
                                       'loja': loja_a, 'forma': 'BOLETO'}, usuario=chefe, parcelas=2)
        cc.post('/financeiro/baixas/lote/', {'titulos': [lote[0].id, sem_forma.id], 'data': HOJE.isoformat(), 'conta': conta.id})
        t('lote com título sem forma e nenhuma escolhida: não baixa nada',
          not Baixa.objects.filter(titulo__in=[lote[0], sem_forma]).exists())
        cc.post('/financeiro/baixas/lote/', {'titulos': [lote[0].id, sem_forma.id], 'data': HOJE.isoformat(), 'conta': conta.id,
                                             'forma': 'TED'})
        t('lote: cada um na sua forma, a escolhida só para o sem forma',
          (Baixa.objects.get(titulo=lote[0]).forma, Baixa.objects.get(titulo=sem_forma).forma) == ('BOLETO', 'TED'))
        cc.post('/financeiro/baixas/lote/', {'titulos': [lote[1].id], 'data': HOJE.isoformat(), 'conta': conta.id})
        t('lote só com forma indicada não precisa escolher', Baixa.objects.filter(titulo=lote[1], forma='BOLETO').exists())

        print('\n== CONCILIAÇÃO BANCÁRIA ==')
        mov_rec = MovimentoBancario.objects.filter(baixa__titulo=rec[0]).first()
        ofx = f"""OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>{HOJE:%Y%m%d}120000<TRNAMT>150.00<FITID>ZZ001<MEMO>TED RECEBIDA
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>{HOJE:%Y%m%d}<TRNAMT>-20.00<FITID>ZZ002<MEMO>PIX ENVIADO</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>{HOJE:%Y%m%d}<TRNAMT>-12.90<FITID>ZZ003<MEMO>TARIFA PACOTE</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>""".encode('latin-1')
        cc.post(f'/financeiro/conciliacao/{conta.id}/importar/', {'arquivo': SimpleUploadedFile('extrato.ofx', ofx)})
        linhas = ExtratoLinha.objects.filter(conta=conta)
        t('OFX importado', linhas.count() == 3, linhas.count())
        pix = linhas.get(documento='ZZ002')
        t('o PIX de 20 casou sozinho com o pagamento', pix.movimento_id is not None and pix.movimento.valor == D('-20.00'))
        ted = linhas.get(documento='ZZ001')
        t('as duas TEDs de 150 são candidatas: não casa sozinho', ted.movimento_id is None)
        cc.post(f'/financeiro/conciliacao/{conta.id}/importar/', {'arquivo': SimpleUploadedFile('extrato.ofx', ofx)})
        t('importar de novo não repete', ExtratoLinha.objects.filter(conta=conta).count() == 3)
        cc.post(f'/financeiro/conciliacao/linha/{ted.id}/conciliar/', {'movimento': mov_rec.id})
        ted.refresh_from_db()
        t('conciliar à mão', ted.movimento_id == mov_rec.id and MovimentoBancario.objects.get(pk=mov_rec.pk).conciliado)
        tarifa = linhas.get(documento='ZZ003')
        cc.post(f'/financeiro/conciliacao/linha/{tarifa.id}/lancar/', {'plano': PlanoConta.objects.get(codigo='2.5.01').id})
        tarifa.refresh_from_db()
        t('a tarifa do extrato vira lançamento já conciliado',
          tarifa.movimento is not None and tarifa.movimento.valor == D('-12.90') and tarifa.movimento.origem == 'AJUSTE')
        cc.post(f'/financeiro/conciliacao/linha/{ted.id}/desfazer/')
        ted.refresh_from_db()
        t('desfazer solta o par', ted.movimento_id is None and not MovimentoBancario.objects.get(pk=mov_rec.pk).conciliado)
        baixa_pix = pix.movimento.baixa
        servicos.estornar_baixa(baixa_pix, 'teste de estorno conciliado', usuario=chefe)
        pix.refresh_from_db()
        t('estornar baixa conciliada desfaz a conciliação', pix.movimento_id is None)

        csv = ('Data;Histórico;Crédito;Débito;Saldo\n'
               f'{HOJE:%d/%m/%Y};RENDIMENTO;3,21;;\n'
               f'{HOJE:%d/%m/%Y};SALDO DO DIA;;;1000,00\n'
               f'{HOJE:%d/%m/%Y};DOC ENVIADO;;1.234,56;\n').encode('utf-8')
        cc.post(f'/financeiro/conciliacao/{caixinha.id}/importar/', {'arquivo': SimpleUploadedFile('extrato.csv', csv)})
        valores = sorted(ExtratoLinha.objects.filter(conta=caixinha).values_list('valor', flat=True))
        t('CSV com crédito e débito (sem a linha de saldo)', valores == [D('-1234.56'), D('3.21')], valores)
        t('valor brasileiro lido', extrato.valor_br('R$ 1.234,56 D') == D('-1234.56') and extrato.valor_br('-1,5') == D('-1.50'))

        print('\n== CONCILIAÇÃO DE CARTÕES ==')
        from vendas.models import Venda, VendaProduto
        v1 = Venda.objects.create(loja=loja_a, data_venda=timezone.now(), forma_pagamento='CARTAO', nsu='000123', parcelas=2)
        VendaProduto.objects.create(venda=v1, nome_produto='ZZ Celular', valor_venda=D('500.00'))
        v2 = Venda.objects.create(loja=loja_a, data_venda=timezone.now(), forma_pagamento='CARTAO', nsu='A9', parcelas=1)
        VendaProduto.objects.create(venda=v2, nome_produto='ZZ Capa', valor_venda=D('80.00'))
        Venda.objects.create(loja=loja_a, data_venda=timezone.now(), forma_pagamento='CARTAO', nsu='777', parcelas=1)
        relatorio = ('Data da venda;NSU/DOC;Bandeira;Parcelas;Valor bruto;Valor líquido;Previsão de pagamento\n'
                     f'{HOJE:%d/%m/%Y};123;Visa;2;500,00;485,00;{HOJE + timedelta(days=30):%d/%m/%Y}\n'
                     f'{HOJE:%d/%m/%Y};A9;Master;1;79,00;76,00;\n'
                     f'{HOJE:%d/%m/%Y};999;Elo;1;10,00;9,70;\n').encode('utf-8')
        cc.post('/financeiro/cartoes/importar/', {'adquirente': 'ZZ Rede', 'loja': loja_a.id,
                                                  'arquivo': SimpleUploadedFile('vendas.csv', relatorio)})
        rec = {r.nsu: r for r in RecebivelCartao.objects.filter(adquirente='ZZ Rede')}
        t('importou as três', len(rec) == 3, list(rec))
        t('NSU com zeros à esquerda casa e concilia', rec['123'].venda_id == v1.id and rec['123'].status == 'CONCILIADO')
        t('valor diferente fica divergente', rec['A9'].venda_id == v2.id and rec['A9'].status == 'DIVERGENTE')
        t('sem venda no portal fica sem par', rec['999'].status == 'PENDENTE')
        t('taxa calculada do líquido', rec['123'].taxa == D('15.00'), rec['123'].taxa)
        html = cc.get('/financeiro/cartoes/').content.decode()
        t('a venda do portal sem par aparece na tela', 'NSU <strong class="tabular">777</strong>' in html)
        cc.post(f'/financeiro/cartoes/{rec["999"].id}/marcar/', {'status': 'CONCILIADO'})
        t('conciliar sem venda exige observação', RecebivelCartao.objects.get(pk=rec['999'].pk).status == 'PENDENTE')
        cc.post(f'/financeiro/cartoes/{rec["A9"].id}/marcar/', {'status': 'CONCILIADO', 'observacao': 'desconto no balcão'})
        t('aceitar a divergência com observação', RecebivelCartao.objects.get(pk=rec['A9'].pk).status == 'CONCILIADO')

        print('\n== RASTREABILIDADE ==')
        reg = LogFinanceiro.objects.filter(acao='BAIXAR', usuario=chefe).first()
        t('a baixa registra quem', reg is not None and reg.usuario_nome == 'ZZ Chefe')
        t('de onde (IP e dispositivo)', reg.ip == '10.9.8.7' and 'ZZ-Navegador' in reg.dispositivo, (reg.ip, reg.dispositivo))
        t('a tela e a loja', reg.rota.startswith('/financeiro/') and reg.loja_id == loja_a.id)
        ed = LogFinanceiro.objects.filter(acao='EDITAR_BAIXA').first()
        t('a correção guarda antes e depois', ed and ed.antes.get('juros') == '1.00' and ed.depois.get('juros') == '2.00',
          (ed.antes, ed.depois) if ed else None)
        t('o estorno guarda o motivo', LogFinanceiro.objects.filter(acao='ESTORNAR', depois__motivo='pago na conta errada').exists())
        html = cc.get('/financeiro/auditoria/?q=ZZ Aluguel').content.decode()
        t('a tela de rastreabilidade mostra', 'ZZ Aluguel' in html and '10.9.8.7' in html)
        t('Ana não vê a rastreabilidade (não liberada)', ca.get('/financeiro/auditoria/').status_code == 302)

        print('\n== AS TELAS ==')
        conta_url = f'/financeiro/bancos/{conta.id}/'
        for url in ('/financeiro/', f'/financeiro/caixa/?loja={loja_a.id}', '/financeiro/pagar/', '/financeiro/receber/',
                    '/financeiro/pagar/?situacao=todos', '/financeiro/baixas/', '/financeiro/pagas/', '/financeiro/recebidas/',
                    '/financeiro/bancos/', conta_url, f'/financeiro/conciliacao/?conta={conta.id}',
                    '/financeiro/conciliacao/?situacao=conciliadas', '/financeiro/cartoes/', '/financeiro/plano/',
                    '/financeiro/auditoria/', '/financeiro/acessos/', f'/financeiro/titulo/{p1.id}/'):
            r = cc.get(url)
            t(f'abre {url}', r.status_code == 200, r.status_code)
        html = cc.get(f'/financeiro/caixa/?loja={loja_a.id}').content.decode()
        t('o caixa da loja tem os cinco cartões',
          all(x in html for x in ('Conciliação de Cartões', 'Contas a Pagar', 'Contas a Receber', 'Contas Pagas', 'Contas Recebidas')))
        html = ca.get(f'/financeiro/caixa/?loja={loja_b.id}').content.decode()
        t('Ana não abre o caixa da outra loja', 'Loja ZZ Fin B</option>' not in html)
        cc.post('/financeiro/acessos/', {'user': ana.id, 'remover': '1'})
        ca = Client(**CABECALHOS); ca.force_login(ana)
        t('tirado o acesso, Ana não entra mais', ca.get('/financeiro/').status_code == 302)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
