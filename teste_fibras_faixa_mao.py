"""/fibras (10/12/2026): venda "Não localizada" que já foi decidida à mão (status ou ORDEM) sai do cartão
"Não localizadas" da faixa Base × Esteira e do filtro dele — antes continuava contando como se ninguém tivesse
mexido (407 de 493 em nov+dez). O cartão mostra quantas já foram resolvidas à mão.

Transação desfeita no fim; cache em memória; datas de 2031.
"""
import os
import re
import sys
from datetime import date

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fm'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fm2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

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


D = date(2031, 3, 10)


class Desfaz(Exception):
    pass


try:
    with transaction.atomic():
        from fibras import cruzamento as cz
        from fibras.models import AcessoFibras, Fibra
        from fibras.permissoes import CHAVES, completar
        from fibras.views import _validacao_do_quadro

        ilha = User.objects.create_user(username='zzfm.ilha', email='zzfm.ilha@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Ilha', hierarchy='SUPERVISOR')
        AcessoFibras.objects.create(user=ilha, permissoes=completar(CHAVES))

        def fibra(venda, **kw):
            return Fibra.objects.create(numero_da_venda=venda, numero_protocolo='7' + venda[-9:].rjust(9, '0'),
                                        pdv='ZZ LOJA FM', data_da_venda=D, cpf='12345678909', cliente=f'Cliente {venda}',
                                        vendedor='ZZ VENDEDOR', pilar='FIXA', servico_tecnico='Alta Banda Larga', valor=100,
                                        status_cruzamento=cz.NAO_LOCALIZADA, **kw)

        livre = fibra('zzfm-1', status=Fibra.STATUS_AGENDADO)
        mao = fibra('zzfm-2', status=Fibra.STATUS_INSTALADO, status_manual=True)
        ordem = fibra('zzfm-3', status=Fibra.STATUS_AGENDADO, ordem_manual='7000000003')
        qs = Fibra.objects.filter(numero_da_venda__startswith='zzfm-')
        v = _validacao_do_quadro(qs, D, D, True)
        t('faixa: só a venda sem decisão à mão conta como Não localizada', v['k']['nao_localizada'] == 1, v['k'])
        t('faixa: conta quantas já foram resolvidas à mão', v['k']['nl_mao'] == 2, v['k'])
        card = next(c for c in v['cards'] if c['chave'] == 'nao_localizada')
        t('cartão diz quantas foram resolvidas à mão', '2 já resolvidas à mão' in card['detalhe'], card['detalhe'])

        c = Client()
        c.force_login(ilha)
        r = c.get('/fibras/', {'de': D.isoformat(), 'ate': D.isoformat(), 'venda': 'zzfm-'})
        html = r.content.decode()
        linhas = {m.group(1): m.group(0) for m in re.finditer(r'<tr[^>]*data-venda="(zzfm-\d)"[^>]*>', html)}
        if not linhas:
            linhas = {}
            for venda in ('zzfm-1', 'zzfm-2', 'zzfm-3'):
                i = html.find(venda)
                ini = html.rfind('<tr', 0, i)
                linhas[venda] = html[ini:html.find('>', ini) + 1]
        t('lista abre', r.status_code == 200, r.status_code)
        t('linha sem decisão: filtro do cartão a pega (data-cruz Não localizada)',
          'data-cruz="Não localizada"' in linhas.get('zzfm-1', ''), linhas.get('zzfm-1'))
        t('linha com status à mão: o filtro do cartão não a pega', 'data-cruz="Não localizada"' not in linhas.get('zzfm-2', 'x')
          and 'data-cruz=' in linhas.get('zzfm-2', ''), linhas.get('zzfm-2'))
        t('linha com ORDEM à mão: o filtro do cartão não a pega', 'data-cruz="Não localizada"' not in linhas.get('zzfm-3', 'x')
          and 'data-cruz=' in linhas.get('zzfm-3', ''), linhas.get('zzfm-3'))
        raise Desfaz
except Desfaz:
    pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
