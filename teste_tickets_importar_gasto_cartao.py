"""Chamado de Compras no Cartão de Crédito (categoria 99) → gasto no cartão, e /financeiro/cartoes/credito/ (14/12/2026).

Pedido: "em /tickets/ (categoria: 99) deve ter tambem o de importar gasto diretamente e poder selecionar qual cartão
de crédito vai (opções em /cartoes/), que deve estar sincronizado com /financeiro/cartoes, onde deve poder conciliar
fatura nessa parte para qualquer cartão disponivel e ver todos os gastos e detalhes".

Banco real numa transação desfeita no fim; arquivos em memória; rede bloqueada; a leitura do PDF é simulada.
"""
from datetime import date
from decimal import Decimal
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tk-gc'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tk-gc2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.db import transaction
from django.test import Client
from django.utils import timezone

from django.core.files.uploadedfile import SimpleUploadedFile

from cartoes import views as cv
from cartoes.models import Cartao, Gasto, GastoComprovante
from financeiro.models import AcessoFinanceiro, LogFinanceiro
from tickets import gasto_cartao
from tickets.models import Category, Ticket, TicketAttachment, TicketLog
from users.models import Sector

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


def _sem_rede(*a, **k):
    raise RuntimeError('rede bloqueada no teste')


# Arquivos em memória: o anexo do chamado e o do título não vão para o MinIO.
MEMORIA = InMemoryStorage()
GastoComprovante._meta.get_field('arquivo').storage = MEMORIA
Gasto._meta.get_field('foto').storage = MEMORIA
TicketAttachment._meta.get_field('file').storage = MEMORIA


D = Decimal
MODELO = """Gasto no cartão de crédito<br>Cartão: Visa ••••7319 (ZZ Compras)<br>Responsável: ZZ Dono<br>VALOR: R$ 1.250,90<br>
PARCELAS: 3x de R$ 416,97<br>ESTABELECIMENTO: ZZ PAPELARIA CENTRAL<br>CNPJ/CPF do estabelecimento: 08.179.496/0001-14<br>
DATA: 03/12/2026<br>CATEGORIA: Material de escritório<br>DESCRIÇÃO: Resmas de papel e toner para a loja"""


def png():
    from io import BytesIO
    from PIL import Image
    b = BytesIO(); Image.new('RGB', (40, 30), (200, 10, 10)).save(b, 'PNG'); return b.getvalue()


L = lambda d, v, e, final: {'last4': final, 'data': d, 'valor': D(v), 'estabelecimento': e, 'parcela': '',
                            'internacional': False, 'iof': False, 'categoria': '', 'cidade': '', 'detalhe': ''}

with mock.patch.object(requests.Session, 'request', _sem_rede), mock.patch('requests.request', _sem_rede):
    marcador = transaction.atomic()
    marcador.__enter__()
    try:
        fin = Sector.objects.create(name='ZZ Financeiro Gasto Cartão')
        cat = Category.objects.create(name='Compras no Cartão de Crédito', sector=fin)
        cat_outra = Category.objects.create(name='ZZ Manutenção Cartão', sector=fin)
        chefe = User.objects.create_user(
            username='zzgc.chefe', email='zzgc.chefe@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN', is_superuser=True, sector=fin)
        dono = User.objects.create_user(
            username='zzgc.dono', email='zzgc.dono@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Dono', hierarchy='PADRAO', sector=fin)
        comum = User.objects.create_user(
            username='zzgc.comum', email='zzgc.comum@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Comum', hierarchy='ADMIN', sector=fin)
        concilia = User.objects.create_user(
            username='zzgc.concilia', email='zzgc.concilia@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Concilia', hierarchy='ADMIN', sector=fin)
        AcessoFinanceiro.objects.create(user=concilia, permissoes=['cartoes.ver', 'cartoes.conciliar'])
        so_ve = User.objects.create_user(
            username='zzgc.sove', email='zzgc.sove@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='SoVe', hierarchy='ADMIN', sector=fin)
        AcessoFinanceiro.objects.create(user=so_ve, permissoes=['cartoes.ver'])

        visa = Cartao.objects.create(apelido='ZZ Compras', first4='4111', last4='7319', responsavel=dono,
                                     validade_mes=1, validade_ano=2031, bandeira='VISA')
        master = Cartao.objects.create(apelido='ZZ Viagens', first4='5234', last4='8801', responsavel=dono,
                                       validade_mes=1, validade_ano=2031, bandeira='MASTERCARD')
        Cartao.objects.create(apelido='ZZ Velho', first4='5234', last4='0001', responsavel=dono,
                              validade_mes=1, validade_ano=2026, bandeira='MASTERCARD', ativo=False)

        agora = timezone.now()
        chamado, outro, livre = Ticket.objects.bulk_create([
            Ticket(title='COMPRA: Resmas e toner — R$1250.90 em 3x', description=MODELO, sector=fin, category=cat,
                   created_by=dono, created_at=agora),
            Ticket(title='ZZ Outro', description=MODELO, sector=fin, category=cat_outra, created_by=dono,
                   created_at=agora),
            Ticket(title='ZZ Almoço com cliente', description='Paguei R$ 89,90 no cartão final 8801 ontem.',
                   sector=fin, category=cat, created_by=dono, created_at=agora),
        ])
        anexos = []
        for nome, conteudo, tipo in (('nota-zz.png', png(), 'image/png'), ('recibo-zz.pdf', b'%PDF-1.4 zz', 'application/pdf')):
            a = TicketAttachment(ticket=chamado, original_filename=nome, file_size=len(conteudo), content_type=tipo,
                                 uploaded_by=dono)
            a.file.save(nome, ContentFile(conteudo), save=False)
            anexos.append(a)
        TicketAttachment.objects.bulk_create(anexos)
        ids_anexos = list(TicketAttachment.objects.filter(ticket=chamado).values_list('pk', flat=True))

        print('Leitura do chamado')
        lido = gasto_cartao.extrair(Ticket.objects.select_related('category').get(pk=chamado.pk))
        t('valor', lido['valor'] == '1250,90', lido)
        t('data da compra', lido['data_gasto'] == '2026-12-03', lido['data_gasto'])
        t('parcelas', lido['parcelas'] == 3, lido['parcelas'])
        t('estabelecimento e CNPJ', lido['estabelecimento'] == 'ZZ PAPELARIA CENTRAL'
          and lido['documento'] == '08179496000114', lido)
        t('categoria e descrição', lido['categoria'] == 'Material de escritório'
          and 'toner' in lido['descricao'], lido)
        t('final do cartão citado', lido['final'] == '7319', lido['final'])
        l2 = gasto_cartao.extrair(Ticket.objects.select_related('category').get(pk=livre.pk))
        t('fora do modelo: valor e "final 8801"', l2['valor'] == '89,90' and l2['final'] == '8801', l2)

        print('Tela do chamado')
        cc = Client(); cc.force_login(chefe)
        h = cc.get(f'/tickets/{chamado.pk}/').content.decode()
        t('botão "Importar gasto no cartão"', 'Importar gasto no cartão' in h and 'id="gc-popup"' in h)
        t('os dois botões juntos (despesa e gasto)', 'Inserir despesa através deste chamado' in h)
        t('o cartão do final 7319 vem escolhido', f'<option value="{visa.pk}" selected>' in h)
        t('cartão inativo fora das opções', 'ZZ Velho' not in h)
        t('anexos marcados para virar comprovante', h.count('name="anexos"') == 2)
        h = cc.get(f'/tickets/{outro.pk}/').content.decode()
        t('outra categoria não tem o botão', 'Importar gasto no cartão' not in h)
        cm = Client(); cm.force_login(comum)
        t('quem não cuida de cartão nem do financeiro não vê', gasto_cartao.contexto_do_chamado(chamado, comum) is None)
        t('quem concilia cartões no Financeiro vê', gasto_cartao.contexto_do_chamado(chamado, concilia) is not None)

        print('Importar')
        url = f'/tickets/{chamado.pk}/importar-gasto-cartao/'
        aj = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        base = {'cartao': str(visa.pk), 'valor': '1250,90', 'data_gasto': '2026-12-03', 'parcelas': '3',
                'estabelecimento': 'ZZ PAPELARIA CENTRAL', 'documento': '08179496000114',
                'categoria': 'Material de escritório', 'descricao': 'Resmas de papel e toner'}
        r = cm.post(url, base, **aj)
        t('sem permissão: 403', r.status_code == 403, r.status_code)
        r = cc.post(url, dict(base, cartao=''), **aj)
        t('sem cartão: pede o cartão', r.status_code == 400 and 'cartão' in r.json()['mensagem'], r.content[:200])
        inativo = Cartao.objects.get(last4='0001')
        r = cc.post(url, dict(base, cartao=str(inativo.pk)), **aj)
        t('cartão inativo recusado', r.status_code == 400)
        r = cc.post(url, dict(base, valor='0'), **aj)
        t('valor zero recusado', r.status_code == 400)
        r = cc.post(url, dict(base, data_gasto='2099-01-01'), **aj)
        t('data no futuro recusada', r.status_code == 400)
        r = cc.post(url, dict(base, parcelas='30'), **aj)
        t('parcelas acima do limite recusadas', r.status_code == 400)
        r = cc.post(url, dict(base, documento='12345'), **aj)
        t('CNPJ inválido recusado', r.status_code == 400 and 'CNPJ' in r.json()['mensagem'])
        t('nada lançado nas recusas', not Gasto.objects.filter(ticket=chamado).exists())

        r = cc.post(url, dict(base, anexos=[str(i) for i in ids_anexos]), **aj)
        j = r.json()
        g = Gasto.objects.filter(ticket=chamado).first()
        t('lança', r.status_code == 200 and j['ok'] and g is not None, r.content[:300])
        t('no cartão escolhido, com os dados', g.cartao_id == visa.pk and g.valor == D('1250.90') and g.parcelas == 3
          and g.data_gasto == date(2026, 12, 3) and g.documento_estabelecimento == '08.179.496/0001-14'
          and g.criado_por_id == chefe.pk, vars(g))
        t('marca de onde veio', g.ia_dados.get('importado_do_chamado') == chamado.pk)
        t('anexos viram comprovantes', g.comprovantes.count() == 2
          and sorted(g.comprovantes.values_list('content_type', flat=True)) == ['application/pdf', 'image/png'])
        t('a imagem vira a foto do gasto', bool(g.foto) and g.origem == 'FOTO')
        t('não abre outro chamado', Ticket.objects.filter(category=cat).count() == 2)
        t('registro no chamado', TicketLog.objects.filter(ticket=chamado, observation__contains='final 7319').exists())
        t('link para o Financeiro', f'/financeiro/cartoes/credito/?gasto={g.pk}' in j['url'], j)
        r = cc.post(url, base, **aj)
        t('não lança duas vezes', r.status_code == 409 and Gasto.objects.filter(ticket=chamado).count() == 1)
        h = cc.get(f'/tickets/{chamado.pk}/').content.decode()
        t('vira "Gasto no cartão final 7319"', 'Gasto no cartão final 7319' in h and 'id="gc-popup"' not in h)

        r = Client(); r.force_login(concilia)
        resp = r.post(f'/tickets/{livre.pk}/importar-gasto-cartao/',
                      {'cartao': str(master.pk), 'valor': '89,90', 'data_gasto': timezone.localdate().isoformat(),
                       'parcelas': '1', 'descricao': 'Almoço com cliente', 'mercadinho': ''}, **aj)
        g2 = Gasto.objects.filter(ticket=livre).first()
        t('quem concilia cartões também lança (sem estabelecimento, com descrição)',
          resp.status_code == 200 and g2 and g2.cartao_id == master.pk and not g2.foto, resp.content[:300])

        print('Financeiro › Cartões de crédito')
        Gasto.objects.create(cartao=master, criado_por=dono, valor=D('40.00'), estabelecimento='ZZ PADARIA',
                             data_gasto=date(2026, 12, 9), descricao='Café da reunião', mercadinho=False)
        cf = Client(); cf.force_login(so_ve)
        h = cf.get('/financeiro/cartoes/credito/?de=2026-12-01').content.decode()
        t('quem vê cartões no Financeiro abre a tela', 'Cartões de crédito da empresa' in h)
        t('todos os cartões aparecem', '•••• 7319' in h and '•••• 8801' in h and '•••• 0001' in h)
        t('os gastos (o importado e o lançado em /cartoes/)', 'ZZ PAPELARIA CENTRAL' in h and 'ZZ PADARIA' in h)
        t('detalhes: comprovantes e quem lançou', 'recibo-zz.pdf' in h and 'importado do chamado' in h)
        t('quem só vê não tem o botão de conciliar', 'id="finFatura"' not in h)
        t('menu com a aba nova', 'Cartões de crédito' in h and 'Vendas no cartão' in h)
        h = cf.get(f'/financeiro/cartoes/credito/?de=2026-12-01&cartao={master.pk}').content.decode()
        t('filtro por cartão', 'ZZ PADARIA' in h and 'ZZ PAPELARIA CENTRAL' not in h)
        h = cf.get('/financeiro/cartoes/credito/?de=2026-12-01&chamado=sem').content.decode()
        t('filtro sem chamado', 'ZZ PADARIA' in h and 'ZZ PAPELARIA CENTRAL' not in h)
        h = cf.get(f'/financeiro/cartoes/credito/?de=2027-01-01&gasto={g.pk}').content.decode()
        t('?gasto= abre o período do gasto e destaca', f'id="gasto-{g.pk}" class="bg-indigo-50"' in h)
        t('sem permissão de conciliar: POST da fatura barrado',
          cf.post('/financeiro/cartoes/credito/fatura/', {}).status_code in (302, 403)
          and not cf.session.get('cartoes_fatura_geral'))
        cx = Client(); cx.force_login(comum)
        t('sem acesso ao Financeiro: fora', cx.get('/financeiro/cartoes/credito/').status_code in (302, 403))

        print('Conciliar a fatura de qualquer cartão')
        leitura = {
            'lancamentos': [L(date(2026, 12, 3), '416.97', 'ZZ PAPELARIA CENTRAL 01/03', '7319'),
                            L(date(2026, 12, 9), '40.00', 'ZZ PADARIA', '8801'),
                            L(date(2026, 12, 10), '55.00', 'ZZ ESTACIONAMENTO', '8801'),
                            L(date(2026, 12, 11), '10.00', 'ZZ OUTRO', '4040')],
            'cartoes': {f: {'nome': 'ZZ', 'declarado': D(v), 'declarado_nacional': D(v), 'declarado_internacional': None,
                            'lido': D(v), 'lido_nacional': D(v), 'lido_internacional': D('0'), 'lancamentos': n,
                            'internacionais': 0, 'confere': True, 'diferenca': D('0')}
                        for f, v, n in (('7319', '416.97', 1), ('8801', '95.00', 2), ('4040', '10.00', 1))},
            'referencia': date(2026, 12, 1), 'vencimento': date(2026, 12, 20), 'emissao': None,
            'total_declarado': D('521.97'), 'total_lido': D('521.97'), 'confere_total': True, 'confere': True,
        }
        leitura['lancamentos'][0]['parcela'] = '01/03'
        fc = Client(); fc.force_login(concilia)
        with mock.patch.object(cv, 'ler_fatura', return_value=leitura):
            r = fc.post('/financeiro/cartoes/credito/fatura/',
                        {'fatura': SimpleUploadedFile('fatura.pdf', b'%PDF-1.4 zz', content_type='application/pdf')})
        t('lê e volta para a tela', r.status_code == 302 and r['Location'] == '/financeiro/cartoes/credito/', r)
        r = fc.get('/financeiro/cartoes/credito/')
        h = r.content.decode()
        linhas = {l['final']: l for l in r.context['fatura']['linhas_geral']}
        t('casa os finais com qualquer cartão (sem ser gestor de /cartoes/)',
          linhas['7319']['cartao'] == visa and linhas['8801']['cartao'] == master and linhas['4040']['cartao'] is None)
        t('o 8801: 1 conferido e 1 não lançado', len(linhas['8801']['relatorio']['conferidos']) == 1
          and len(linhas['8801']['relatorio']['so_na_fatura']) == 1, linhas['8801']['relatorio'])
        t('o 7319: a parcela casa com a compra em 3x', len(linhas['7319']['relatorio']['conferidos']) == 1,
          linhas['7319']['relatorio'])
        t('final sem cadastro avisado', 'não cadastrado em /cartoes/' in h)
        h = fc.get('/financeiro/cartoes/credito/?final=8801').content.decode()
        t('detalhar mostra linha a linha', 'id="detalhe-fatura"' in h and 'ZZ ESTACIONAMENTO' in h and 'concTabela' in h)
        t('auditoria do Financeiro registra', LogFinanceiro.objects.filter(usuario=concilia, acao='IMPORTAR',
                                                                          descricao__contains='7319').exists())
        r = fc.get('/financeiro/cartoes/credito/fatura/exportar/')
        t('exporta a conciliação', r.status_code == 200 and 'spreadsheet' in r['Content-Type'], r.status_code)
        sessao = fc.session.get('cartoes_fatura_geral')
        t('mesma leitura que /cartoes/fatura/ (sessão compartilhada)', bool(sessao) and sessao['arquivo'] == 'fatura.pdf')
        r = fc.post('/financeiro/cartoes/credito/fatura/limpar/')
        t('limpar tira a leitura', r.status_code == 302 and not fc.session.get('cartoes_fatura_geral'))
        with mock.patch.object(cv, 'ler_fatura', return_value=dict(leitura, lancamentos=[])):
            r = fc.post('/financeiro/cartoes/credito/fatura/',
                        {'fatura': SimpleUploadedFile('vazia.pdf', b'%PDF-1.4', content_type='application/pdf')})
        t('PDF sem lançamentos volta com erro', r.status_code == 302 and not fc.session.get('cartoes_fatura_geral'))

        print('/cartoes/fatura/ continua igual para quem gere /cartoes/')
        cd = Client(); cd.force_login(dono)
        t('o dono de cartão (sem gerir) continua sem a conciliação geral',
          cd.get('/cartoes/fatura/').status_code == 302)
    finally:
        transaction.set_rollback(True)
        marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
