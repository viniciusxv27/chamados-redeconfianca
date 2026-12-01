"""Acess (01/12/2026): "Login usado" na ficha do colaborador.

Pedido: "em /acess/colaboradores precisa ter um novo campo em cada usuário 'Login usado', que será outro
usuário, mais pra ter registrado que aquela pessoa usa o login de uma outra. Coloque em
/acess/colaboradores/{id}".

O que este teste cobre:
- a ficha mostra o bloco "Login usado" com as outras fichas ativas (nome · login), sem a própria;
- salvar grava, sobe a versão, fica no histórico e a tela recarrega com o link para a ficha dona do login;
- a ficha dona mostra quem usa o login dela;
- não aceita a própria ficha nem o "um usa o do outro e o outro usa o do um";
- "O próprio login" tira a anotação;
- só quem edita colaboradores grava; quem só vê, não;
- versão velha (outra pessoa mexeu) é recusada como nos outros blocos.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-alu'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-alu2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from acess.models import AcessoAcess, Colaborador, LogAcess
from acess.permissoes import CHAVES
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


marcador = transaction.atomic()
marcador.__enter__()
try:
    loja = Sector.objects.create(name='Loja ZZ Login Usado', adabas='ESZZL01-001')
    op = User.objects.create_user(username='zz.alu.op', email='zz.alu.op@exemplo-teste.local', password='x',
                                  first_name='ZZ', last_name='Operador')
    AcessoAcess.objects.create(user=op, permissoes=sorted(CHAVES))
    leitor = User.objects.create_user(username='zz.alu.leitor', email='zz.alu.leitor@exemplo-teste.local',
                                      password='x', first_name='ZZ', last_name='Leitor')
    AcessoAcess.objects.create(user=leitor, permissoes=['colaboradores.ver'])
    ana = Colaborador.objects.create(nome='ZZ ANA USA', local=loja, loja_vinculo=loja)
    bia = Colaborador.objects.create(nome='ZZ BIA DONA', login='ZZ123456', local=loja, loja_vinculo=loja)
    saiu = Colaborador.objects.create(nome='ZZ CAIO SAIU', login='ZZ999', local=loja, status=Colaborador.DESLIGADO)
    co = Client(); co.force_login(op)
    cl = Client(); cl.force_login(leitor)

    def salvar(cliente, ficha, valor, versao=None):
        ficha.refresh_from_db()
        return cliente.post(f'/acess/colaborador/{ficha.pk}/acao/',
                            {'acao': 'login_usado', 'login_usado': valor, 'versao': versao or ficha.versao},
                            HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    print('== A FICHA ==')
    html = co.get(f'/acess/colaborador/{ana.pk}/').content.decode()
    bloco = html[html.find('id="acLoginUsado"'):]
    bloco = bloco[:bloco.find('</form>')]
    t('a ficha tem o bloco "Login usado"', 'Login usado' in bloco and 'name="login_usado"' in bloco)
    t('com as outras fichas ativas (nome · login)', f'value="{bia.pk}"' in bloco and 'ZZ BIA DONA · ZZ123456' in bloco)
    t('sem a própria ficha e sem desligado não escolhido', f'value="{ana.pk}"' not in bloco and f'value="{saiu.pk}"' not in bloco)

    print('\n== SALVAR ==')
    v0 = Colaborador.objects.get(pk=ana.pk).versao
    r = salvar(co, ana, str(bia.pk))
    ana.refresh_from_db()
    t('grava que Ana usa o login da Bia', r.status_code == 200 and r.json().get('ok') and ana.login_usado_id == bia.pk,
      (r.status_code, r.content[:200]))
    t('sobe a versão e a tela recarrega', ana.versao == v0 + 1 and r.json().get('recarregar'))
    t('fica no histórico', LogAcess.objects.filter(colaborador=ana, descricao__contains='usa o login de ZZ BIA DONA (ZZ123456)').exists())
    html = co.get(f'/acess/colaborador/{ana.pk}/').content.decode()
    t('a ficha da Ana mostra o link para a ficha da Bia', f'href="/acess/colaborador/{bia.pk}/"' in html and 'Usa o login de' in html)
    html = co.get(f'/acess/colaborador/{bia.pk}/').content.decode()
    t('a ficha da Bia mostra que a Ana usa o login dela', 'Usam o login desta pessoa' in html and 'ZZ ANA USA' in html)

    print('\n== O QUE NÃO PODE ==')
    r = salvar(co, ana, str(ana.pk))
    t('a própria ficha é recusada', r.status_code == 400 and 'outra pessoa' in r.json().get('erro', ''), r.content[:200])
    r = salvar(co, bia, str(ana.pk))
    bia.refresh_from_db()
    t('a Bia usar o login da Ana (que usa o dela) é recusado', r.status_code == 400 and bia.login_usado_id is None,
      r.content[:200])
    r = salvar(co, ana, '999999999')
    t('pessoa inexistente é recusada', r.status_code == 400, r.status_code)
    r = salvar(cl, ana, '')
    ana.refresh_from_db()
    t('quem só vê não grava', r.status_code == 403 and ana.login_usado_id == bia.pk, r.status_code)
    r = salvar(co, ana, '', versao=str(v0))
    ana.refresh_from_db()
    t('versão velha é recusada (outra pessoa mexeu)', r.status_code == 400 and r.json().get('conflito')
      and ana.login_usado_id == bia.pk)

    print('\n== TIRAR ==')
    r = salvar(co, ana, '')
    ana.refresh_from_db()
    t('"O próprio login" tira a anotação', r.status_code == 200 and ana.login_usado_id is None)
    t('e isso também fica no histórico', LogAcess.objects.filter(colaborador=ana, descricao__startswith='Tirou a anotação').exists())
    Colaborador.objects.filter(pk=ana.pk).update(login_usado=saiu)
    html = co.get(f'/acess/colaborador/{ana.pk}/').content.decode()
    t('ficha desligada já escolhida continua na lista, marcada', f'value="{saiu.pk}" selected' in html and 'ZZ CAIO SAIU · ZZ999 · desligado' in html)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
