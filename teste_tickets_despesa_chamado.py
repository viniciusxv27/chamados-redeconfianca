"""/tickets/<id> (categorias 15 e 99): "Inserir despesa através deste chamado" (10/12/2026).

Pedido: botão visível só para quem é de Contas a Pagar (quem lança contas a pagar no Financeiro), que abre os
campos da despesa já preenchidos com o chamado, editáveis, com o plano de contas, e lança pelo próprio chamado.
A categoria 15 (Contas a Pagar) já importava; entra a 99 (Compras no Cartão de Crédito), com o modelo da
categoria e o texto do Robô de Cartões, e o parcelamento.

Transação desfeita no fim; cache LocMem; nada sai daqui.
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
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tk-desp'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tk-desp2'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from financeiro.models import AcessoFinanceiro, PlanoConta, Titulo
from tickets import conta_pagar
from tickets.models import Category, Ticket
from users.models import Sector

User = get_user_model()
ok = fail = 0
BOTAO = 'Inserir despesa através deste chamado'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def _sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


class Desfaz(Exception):
    pass


ROBO = ('Gasto no cartão de crédito\r\nCartão: Mastercard ••••9503 (Cartão ZZ)\r\nResponsável: ZZ PESSOA\r\n'
        'Valor: R$ 1341.30\r\nParcelas: 6x de R$ 223.55\r\nEstabelecimento: Gertec ZZ\r\n'
        'CNPJ/CPF do estabelecimento: 03.654.119/0001-76\r\nData: 12/11/2026\r\nCategoria: Equipamentos\r\n'
        'Descrição: Compra de um PIN pad.\r\n- Aberto por Robo de Cartões')
MODELO_99 = ('FORNECEDOR (DO SERVIÇO OU PRODUTO): ZZ PAPELARIA LTDA\r\n\r\nCNPJ: 08.179.496/0001-14\r\n\r\n'
             'DESCRIÇÃO DETALHADA DA COMPRA: resmas de papel A4\r\n\r\nLOJA(S): ZZ Desp Loja\r\n\r\n'
             'DATA DA COMPRA: 03/12/2026\r\n\r\nVALOR DA COMPRA: R$ 450,00\r\n\r\nQTD. PARCELAS: 3\r\n\r\n'
             'DANFE OU NF-SERVIÇO:   ( X ) SIM   (     ) NÃO\r\n\r\nCARTÃO BANCO: ITAU\r\n\r\nCARTÃO 4 ULT. DIGITOS: 1234')
FORMULARIO_15 = ('---------\r\nTITULO: REEMBOLSO NF 120283\r\nLOJA/FILIAL: ZZ Desp Loja\r\n\r\n'
                 'DESCRICAO DO PAGAMENTO: Compra de tinta.\r\nDATA DE PAGAMENTO: 14/12/2026\r\nFORMA DE PAGAMENTO: PIX\r\n'
                 'CHAVE PIX: 56.936.265/0001-50\r\nVALOR: R$ 168,92\r\nNOTA FISCAL: (X) SIM  ( ) NAO\r\n'
                 'FORNECEDOR: POLITINTAS ZZ LTDA\r\nCNPJ/CPF: 27.171.883/0009-06\r\n---------')

with mock.patch.object(requests.Session, 'request', _sem_rede), mock.patch('requests.request', _sem_rede):
    try:
        with transaction.atomic():
            fin = Sector.objects.create(name='ZZ Financeiro Despesa')
            loja = Sector.objects.create(name='ZZ Desp Loja')
            cat15 = Category.objects.create(name='Contas a Pagar', sector=fin)
            cat99 = Category.objects.create(name='Compras no Cartão de Crédito', sector=fin)
            outra = Category.objects.create(name='ZZ Outra Desp', sector=fin)
            chefe = User.objects.create_user(username='zzdesp.chefe', email='zzdesp.chefe@exemplo-teste.local',
                                             password='x', first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN',
                                             is_superuser=True, sector=fin)
            autor = User.objects.create_user(username='zzdesp.autor', email='zzdesp.autor@exemplo-teste.local',
                                             password='x', first_name='ZZ', last_name='Autor', sector=loja)
            so_ve = User.objects.create_user(username='zzdesp.sove', email='zzdesp.sove@exemplo-teste.local',
                                             password='x', first_name='ZZ', last_name='SoVe', hierarchy='ADMIN',
                                             sector=fin)
            AcessoFinanceiro.objects.create(user=so_ve, permissoes=['pagar.ver'])
            agora = timezone.now()
            robo, modelo99, form15, comum = Ticket.objects.bulk_create([
                Ticket(title='COMPRA: PIN pad — R$1341.30 em 6x', description=ROBO, sector=fin, category=cat99,
                       created_by=autor, created_at=agora),
                Ticket(title='ZZ Papel A4', description=MODELO_99, sector=fin, category=cat99, created_by=autor,
                       created_at=agora),
                Ticket(title='ZZ Reembolso tinta', description=FORMULARIO_15, sector=fin, category=cat15,
                       created_by=autor, created_at=agora),
                Ticket(title='ZZ Outro', description=MODELO_99, sector=fin, category=outra, created_by=autor,
                       created_at=agora),
            ])
            pega = lambda tk: Ticket.objects.select_related('category', 'created_by').get(pk=tk.pk)  # noqa: E731

            print('== CATEGORIAS ==')
            t('categoria 99 (cartão) entra', conta_pagar.e_conta_pagar(pega(robo)))
            t('categoria 15 continua', conta_pagar.e_conta_pagar(pega(form15)))
            t('outra categoria fica de fora', not conta_pagar.e_conta_pagar(pega(comum)))

            print('== TEXTO DO ROBÔ DE CARTÕES ==')
            r = conta_pagar.extrair(pega(robo), [loja])
            c = r['campos']
            t('valor', c['valor'] == '1341,30', c['valor'])
            t('estabelecimento vira o fornecedor', c['pessoa_nome'] == 'Gertec ZZ', c['pessoa_nome'])
            t('CNPJ do estabelecimento', c['pessoa_documento'] == '03654119000176', c['pessoa_documento'])
            t('data da compra: emissão e 1º vencimento', c['emissao'] == '2026-11-12' and c['vencimento'] == '2026-11-12',
              (c['emissao'], c['vencimento']))
            t('forma cartão', c['forma'] == 'CARTAO', c['forma'])
            t('6 parcelas', c['parcelas'] == '6', c.get('parcelas'))
            t('cartão e descrição na observação', 'Mastercard ••••9503' in c['observacao']
              and 'Compra de um PIN pad.' in c['observacao'], c['observacao'])
            t('nada faltando', r['faltando'] == [], r['faltando'])

            print('== MODELO DA CATEGORIA 99 ==')
            r = conta_pagar.extrair(pega(modelo99), [loja])
            c = r['campos']
            t('fornecedor e CNPJ', c['pessoa_nome'] == 'ZZ PAPELARIA LTDA' and c['pessoa_documento'] == '08179496000114',
              (c['pessoa_nome'], c['pessoa_documento']))
            t('valor da compra', c['valor'] == '450,00', c['valor'])
            t('data da compra', c['vencimento'] == '2026-12-03', c['vencimento'])
            t('loja(s) vira a loja', c['loja'] == str(loja.pk), c['loja'])
            t('qtd. parcelas', c['parcelas'] == '3', c.get('parcelas'))
            t('descrição da compra e cartão na observação', 'resmas de papel A4' in c['observacao']
              and 'ITAU' in c['observacao'] and '1234' in c['observacao'], c['observacao'])

            print('== FORMULÁRIO DA CATEGORIA 15 (DESCRICAO DO PAGAMENTO / FORNECEDOR) ==')
            r = conta_pagar.extrair(pega(form15), [loja])
            c = r['campos']
            t('fornecedor', c['pessoa_nome'] == 'POLITINTAS ZZ LTDA', c['pessoa_nome'])
            t('data de pagamento vira o vencimento', c['vencimento'] == '2026-12-14', c['vencimento'])
            t('CNPJ/CPF e loja/filial', c['pessoa_documento'] == '27171883000906' and c['loja'] == str(loja.pk),
              (c['pessoa_documento'], c['loja']))
            t('uma parcela', c['parcelas'] == '1', c.get('parcelas'))

            print('== TELA ==')
            cc = Client()
            cc.force_login(chefe)
            h = cc.get(f'/tickets/{robo.pk}/').content.decode()
            t('botão com o nome novo na categoria 99', BOTAO in h and 'id="cp-abrir"' in h)
            t('pop-up com parcelas e o plano de contas', 'name="parcelas"' in h and 'value="6"' in h and 'name="plano"' in h)
            t('categoria 15 também', BOTAO in cc.get(f'/tickets/{form15.pk}/').content.decode())
            t('outra categoria sem botão', BOTAO not in cc.get(f'/tickets/{comum.pk}/').content.decode())
            cv = Client()
            cv.force_login(so_ve)
            t('quem não lança contas a pagar não vê', BOTAO not in cv.get(f'/tickets/{robo.pk}/').content.decode())

            print('== LANÇAR EM PARCELAS ==')
            plano = PlanoConta.objects.get_or_create(codigo='ZZ.DESP.1', defaults={'nome': 'ZZ Despesa cartão',
                                                                                  'tipo': 'DESPESA'})[0]
            c = conta_pagar.extrair(pega(robo), [loja])['campos']
            dados = {k: c[k] for k in ('descricao', 'pessoa_nome', 'pessoa_documento', 'valor', 'vencimento',
                                       'emissao', 'forma', 'pix_favorecido', 'codigo_barras', 'observacao')}
            dados.update(plano=str(plano.pk), loja=str(loja.pk), parcelas='6', valor='1.400,00')
            r = cc.post(f'/tickets/{robo.pk}/importar-conta-pagar/', dados, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            tits = list(Titulo.objects.filter(numero_documento=f'CHAMADO {robo.pk}').order_by('parcela'))
            t('lançou 6 parcelas do chamado', r.status_code == 200 and len(tits) == 6, (r.status_code, r.content[:300]))
            t('valor editado pela pessoa vale (total dividido)', sum(x.valor for x in tits) == Decimal('1400.00')
              and all(x.plano_id == plano.pk and x.forma == 'CARTAO' for x in tits))
            t('vencimentos mês a mês', [x.vencimento for x in tits][:2] == [date(2026, 11, 12), date(2026, 12, 12)],
              [x.vencimento for x in tits][:2])
            h = cc.get(f'/tickets/{robo.pk}/').content.decode()
            t('depois vira "Já importado"', 'Já importado' in h and 'id="cp-abrir"' not in h)
            r = cc.post(f'/tickets/{modelo99.pk}/importar-conta-pagar/', dict(dados, parcelas='0'),
                        HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            t('parcelas inválidas: recusa', r.status_code == 400 and not Titulo.objects.filter(
                numero_documento=f'CHAMADO {modelo99.pk}').exists(), r.content[:200])
            raise Desfaz
    except Desfaz:
        pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
