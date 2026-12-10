"""Atalho "Pedir desligamento" do Acess também pede transferência de loja (10/12/2026).

Pedido: "Adicionar uma nova aba ao portal para solicitar/comunicar transferências e desligamentos." Retorno de quem
aprovou: "temos uma aba já no QUADRO HC, elas têm que ser interligadas. já aprovamos o atalho no acess pra
desligamento e inativação. inclui transferência nesse mesmo fluxo, não precisa criar aba nova."

A transferência pedida no atalho é o mesmo pedido do Quadro de HC do Acess (sv.pedir_movimentacao): Solicitação
"Transferência de loja", popup no dia para quem trata chamados, aviso a quem gerencia o Quadro de HC, e ao lançar
a movimentação no quadro ela atende este pedido. Não inativa ninguém.

Transação desfeita no fim; cache LocMem; nada sai daqui.
"""
import os
import sys
from datetime import timedelta

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-acess-transf'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-acess-transf2'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from acess.models import MOTIVO_TRANSFERENCIA, PedidoDesligamento, Solicitacao
from users.models import Sector

User = get_user_model()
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


try:
    with transaction.atomic():
        hoje = timezone.localdate()
        rh_setor = Sector.objects.get_or_create(name='RH')[0]
        de = Sector.objects.create(name='Loja ZZ Transf Origem')
        para = Sector.objects.create(name='Loja ZZ Transf Destino')
        rh = User.objects.create_user(username='zz.tr.rh', email='zz.tr.rh@exemplo-teste.local', password='x',
                                      first_name='ZZ', last_name='RH Transf', sector=rh_setor)
        pessoa = User.objects.create_user(username='zz.tr.pessoa', email='zz.tr.pessoa@exemplo-teste.local',
                                          password='x', first_name='ZZ', last_name='Transferida', sector=de)
        qualquer = User.objects.create_user(username='zz.tr.qq', email='zz.tr.qq@exemplo-teste.local', password='x',
                                            first_name='ZZ', last_name='Qualquer', sector=de)
        c = Client()
        c.force_login(rh)

        print('== TELA ==')
        r = c.get('/acess/pedir-desligamento/')
        h = r.content.decode()
        t('a tela abre para o RH', r.status_code == 200, r.status_code)
        t('título fala de transferência também', 'Pedir desligamento ou transferência' in h)
        t('formulário de transferência no mesmo atalho', 'name="acao" value="transferencia"' in h
          and 'name="novo_setor"' in h and 'name="data"' in h)
        t('a pessoa do quadro aparece para transferir', f'<option value="{pessoa.pk}"' in h)
        t('menu lateral com o nome novo', 'Desligamento e transferência' in h)

        print('== PEDIR ==')
        dia = hoje + timedelta(days=5)
        r = c.post('/acess/pedir-desligamento/', {'acao': 'transferencia', 'colaborador': pessoa.pk,
                                                   'novo_setor': '', 'data': dia.isoformat()})
        t('sem a loja nova: recusa', not Solicitacao.objects.filter(pessoa=pessoa).exists())
        r = c.post('/acess/pedir-desligamento/', {'acao': 'transferencia', 'colaborador': pessoa.pk,
                                                   'novo_setor': para.pk, 'data': (hoje - timedelta(days=1)).isoformat()})
        t('dia no passado: recusa', not Solicitacao.objects.filter(pessoa=pessoa).exists())
        r = c.post('/acess/pedir-desligamento/', {'acao': 'transferencia', 'colaborador': pessoa.pk,
                                                   'novo_setor': para.pk, 'data': dia.isoformat(),
                                                   'observacao': 'vai cobrir férias'}, follow=True)
        sol = Solicitacao.objects.filter(pessoa=pessoa, motivo=MOTIVO_TRANSFERENCIA).first()
        t('vira o pedido de transferência do Acess', sol is not None and sol.status == Solicitacao.ABERTA
          and sol.transferir_de_id == de.pk and sol.transferir_para_id == para.pk and sol.executar_em == dia
          and sol.solicitante_id == rh.pk, sol and (sol.transferir_de_id, sol.transferir_para_id, sol.executar_em))
        t('mensagem com o número do pedido', sol is not None and sol.numero in r.content.decode())
        pessoa.refresh_from_db()
        t('não inativa nem muda a loja de ninguém', pessoa.is_active and pessoa.sector_id == de.pk)
        t('não abre pedido de desligamento', not PedidoDesligamento.objects.filter(solicitante=rh).exists())
        h = r.content.decode()
        t('aparece em "Meus pedidos" com a loja nova', 'Loja ZZ Transf Destino' in h and 'data-meu-transf' in h)
        r = c.post('/acess/pedir-desligamento/', {'acao': 'transferencia', 'colaborador': pessoa.pk,
                                                   'novo_setor': para.pk, 'data': dia.isoformat()}, follow=True)
        t('segundo pedido para a mesma pessoa: recusa', Solicitacao.objects.filter(pessoa=pessoa).count() == 1
          and 'Já existe o pedido' in r.content.decode())

        print('== QUEM NÃO É DO RH/DP/FINANCEIRO ==')
        cq = Client()
        cq.force_login(qualquer)
        r = cq.post('/acess/pedir-desligamento/', {'acao': 'transferencia', 'colaborador': qualquer.pk,
                                                    'novo_setor': para.pk, 'data': dia.isoformat()})
        t('sem o atalho: não pede', r.status_code == 302 and not Solicitacao.objects.filter(pessoa=qualquer).exists())
        raise Desfaz
except Desfaz:
    pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
