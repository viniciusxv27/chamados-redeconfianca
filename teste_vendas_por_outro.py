"""/vendas/nova (16/12/2026): gerente lança pelos vendedores da loja dele; coordenador, pelos da carteira dele.

Pedido: "Todo gerente pode lançar vendas pra outro vendedor (Da loja dele)" / "Todo coordenador pode lançar
vendas pra vendedores da carteira dele". Transação desfeita no fim; nada sai para a rede.
"""
import json
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'zz-outro-{n}'} for n in _cfg.CACHES}
django.setup()

import vendas.permissions as pm  # noqa: E402
pm.chaves_das_lojas = lambda *a, **k: set()        # a liberação real das lojas não pode mudar o resultado

from django.conf import settings

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from communications.models import CommunicationGroup
from quadro_hc.models import Carteira
from users.models import Sector
from vendas.models import AcessoVendas, ItemPreco, Venda

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:400]}')


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


vigias = [mock.patch.object(requests, 'get', sem_rede), mock.patch.object(requests, 'post', sem_rede),
          mock.patch('vendas.middleware.disparar_se_esta_na_hora', lambda: None),
          mock.patch('core.evolution.enviar_texto', side_effect=sem_rede), mock.patch('core.zapi.send_whatsapp_message', side_effect=sem_rede)]
for v in vigias:
    v.start()
marcador = transaction.atomic()
marcador.__enter__()
try:
    la, lb, lc = (Sector.objects.create(name=f'Loja ZZ Outro {x}') for x in 'ABC')
    escr = Sector.objects.create(name='ZZ Comercial Escritório')

    def novo(apelido, setor, cargo='CONSULTOR DE VENDAS', hier='PADRAO', **kw):
        return User.objects.create_user(username=f'zzov.{apelido}', email=f'zzov.{apelido}@exemplo-teste.local', password='S3nha!teste',
                                        first_name=f'ZZ{apelido.title()}', last_name='Outro', sector=setor, job_title=cargo,
                                        hierarchy=hier, **kw)

    gerente = novo('gerente', la, 'GERENTE DE VENDAS')
    va1, va2, vb, vc = novo('vaum', la), novo('vadois', la), novo('vb', lb), novo('vc', lc)
    inativo = novo('inativo', la, is_active=False)
    coord = novo('coord', escr, 'COORDENADOR DE VENDAS', 'ADMIN')
    cart = Carteira.objects.create(nome='ZZ Carteira', coordenador=coord)
    cart.lojas.add(la, lb)
    sem_carteira = novo('semcart', escr, 'COORDENADOR DE VENDAS', 'ADMIN')
    ger_escr = novo('gerescr', escr, 'GERENTE ADMINISTRATIVO')
    suspenso = novo('suspenso', la, 'GERENTE DE VENDAS')
    AcessoVendas.objects.create(user=suspenso, permissoes=['modulo.ver', 'vendas.lancar'], ativo=False)
    AcessoVendas.objects.create(user=va1, permissoes=['modulo.ver', 'vendas.lancar'])
    do_grupo = novo('dogrupo', lb, 'SNIPER')
    g = CommunicationGroup.objects.filter(name__iexact='GERENTES').first() or CommunicationGroup.objects.create(name='GERENTES', created_by=gerente)
    do_grupo.communication_groups.add(g)
    rede = novo('rede', escr, 'ANALISTA', 'ADMIN')
    AcessoVendas.objects.create(user=rede, permissoes=['modulo.ver', 'vendas.lancar', 'vendas.lancar_outros'])
    capa = ItemPreco.objects.create(categoria='PRODUTOS', nome='ZZ Outro Capa', cod_sap='ZZOCAPA', valor=Decimal('80.00'), extra={'CATEGORIA': 'Capa'})

    def cliente(u):
        c = Client()
        c.force_login(u)
        return c

    def lancar(u, **kw):
        corpo = {'cliente': {'cpf': '529.982.247-25', 'nome': 'ZZ Cliente Outro', 'telefone': '(27) 99876-1234', 'cep': '29100-000',
                             'logradouro': 'Rua ZZ', 'numero': '10', 'bairro': 'Centro', 'cidade': 'Vila Velha', 'uf': 'ES'},
                 'linhas': [], 'vivo_mais': False, 'pagamentos': [{'forma': 'PIX', 'valor': '80,00'}],
                 'plano_anterior': {'id': '', 'segmentacao': 'PRE', 'valor': '', 'nome': ''},
                 'produtos': [{'preco_id': capa.pk, 'nome': capa.nome, 'sku': '', 'imei': '', 'grupamento': '', 'condicao': '',
                               'valor_sugerido': 80, 'valor_final': None}], 'servicos': []}
        corpo.update(kw)
        r = cliente(u).post('/vendas/nova/', json.dumps(corpo), content_type='application/json')
        j = r.json() if 'json' in r.get('Content-Type', '') else {}
        return j, Venda.objects.filter(pk=j.get('id') or 0).first()

    def tela(u):
        r = cliente(u).get('/vendas/nova/')
        return r.status_code, r.content.decode()

    def opcao(h, u):
        return f'<option value="{u.pk}"' in h

    print('== GERENTE ==')
    st, h = tela(gerente)
    t('abre a venda nova sem liberação à parte', st == 200, st)
    t('escolhe entre os vendedores da loja dele', opcao(h, va1) and opcao(h, va2))
    t('sem gente de outra loja nem inativo', not opcao(h, vb) and not opcao(h, inativo))
    j, v = lancar(gerente, vendedor_id=va1.pk)
    t('lança por outro vendedor da loja', j.get('ok') and v and v.vendedor_id == va1.pk and v.loja_id == la.pk and v.created_by_id == gerente.pk, j)
    j, v = lancar(gerente)
    t('sem escolher, a venda é dele', v and v.vendedor_id == gerente.pk and v.loja_id == la.pk, j)
    j, v = lancar(gerente, vendedor_id=va1.pk, loja_id=lb.pk)
    t('a loja é sempre a do vendedor', v is None or v.loja_id == la.pk, j)
    n = Venda.objects.count()
    for quem, alvo in (('de outra loja', vb), ('inativo', inativo)):
        j, v = lancar(gerente, vendedor_id=alvo.pk)
        t(f'vendedor {quem}: recusa e não grava em nome do gerente', j.get('ok') is False and Venda.objects.count() == n and j.get('erros'), j)
    st, h = tela(do_grupo)
    t('quem está no grupo GERENTES e numa loja também vale', st == 200 and opcao(h, vb), st)

    print('== COORDENADOR ==')
    st, h = tela(coord)
    t('abre a venda nova sem liberação à parte', st == 200, st)
    t('escolhe entre os vendedores das lojas da carteira', opcao(h, va1) and opcao(h, vb) and opcao(h, gerente) and not opcao(h, vc))
    t('separados por loja', f'<optgroup label="{la.name}"' in h and f'<optgroup label="{lb.name}"' in h and f'<optgroup label="{lc.name}"' not in h)
    j, v = lancar(coord, vendedor_id=vb.pk)
    t('lança no PDV do vendedor', v and v.vendedor_id == vb.pk and v.loja_id == lb.pk and v.created_by_id == coord.pk, j)
    n = Venda.objects.count()
    j, v = lancar(coord, vendedor_id=vc.pk)
    t('vendedor fora da carteira: recusa', j.get('ok') is False and Venda.objects.count() == n, j)
    j, v = lancar(coord)
    t('sem escolher vendedor: pede (o setor dele não é loja)', j.get('ok') is False and Venda.objects.count() == n
      and 'vendedor' in ' '.join(j.get('erros') or []).lower(), j)
    cart.lojas.remove(lb)
    j, v = lancar(coord, vendedor_id=vb.pk)
    t('loja que saiu da carteira para de valer na hora', j.get('ok') is False, j)
    cart.lojas.add(lb)
    r = cliente(coord).get('/vendas/')
    t('vê a venda que lançou, e não a da rede', b'Toda a empresa' not in r.content and r.status_code == 200)

    print('== QUEM NÃO GANHA NADA ==')
    for nome, u in (('coordenador sem carteira', sem_carteira), ('gerente do escritório', ger_escr), ('gerente suspenso em Vendas', suspenso), ('vendedor sem liberação', vc)):
        t(f'{nome}: continua fora', tela(u)[0] == 302, tela(u)[0])
    st, h = tela(va1)
    t('vendedor continua sem escolher', st == 200 and 'id="vdVendedor"' not in h)
    j, v = lancar(va1, vendedor_id=va2.pk)
    t('e o pedido por outro é ignorado, como antes', v and v.vendedor_id == va1.pk, j)

    print('== QUEM JÁ LANÇAVA PELA REDE ==')
    st, h = tela(rede)
    t('continua escolhendo qualquer PDV e vendedor', opcao(h, vc) and 'id="vdLoja"' in h)
    j, v = lancar(rede, loja_id=lc.pk, vendedor_id=vc.pk)
    t('e lançando em qualquer loja', v and v.loja_id == lc.pk and v.vendedor_id == vc.pk, j)

    print('== APP ==')

    def app(u):
        r = Client().post('/api/mobile/v1/auth/login/', {'email': u.email, 'senha': 'S3nha!teste'}, content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json().get("token", "")}')

    L = '/api/mobile/v1/m/vendas/lancar/'
    f = app(coord).get(L).json()
    ids = {x['id'] for x in f.get('vendedores', [])}
    t('coordenador: só as lojas e os vendedores da carteira', f.get('pode_outros') is True and {x['id'] for x in f['lojas']} == {la.pk, lb.pk}
      and va1.pk in ids and vb.pk in ids and vc.pk not in ids and f['loja'] is None, f.get('lojas'))
    f = app(gerente).get(L).json()
    t('gerente: só a loja dele', f.get('pode_outros') is True and [x['id'] for x in f['lojas']] == [la.pk] and f['loja']['id'] == la.pk)

    def lancar_app(u, **kw):
        corpo = {'cliente': {'cpf': '529.982.247-25', 'nome': 'ZZ Cliente Outro', 'telefone': '(27) 99876-1234', 'cep': '29100-000',
                             'logradouro': 'Rua ZZ', 'numero': '10', 'bairro': 'Centro', 'cidade': 'Vila Velha', 'uf': 'ES'},
                 'pagamentos': [{'forma': 'PIX', 'valor': '80,00'}], 'servicos': [],
                 'produtos': [{'preco_id': capa.pk, 'nome': capa.nome, 'imei': '', 'valor_sugerido': 80, 'valor_final': None}]}
        r = app(u).post(L, dict(corpo, **kw), content_type='application/json')
        return r.status_code, r.json()

    st, j = lancar_app(coord, vendedor_id=vb.pk)
    v = Venda.objects.filter(pk=j.get('id') or 0).first()
    t('lança pelo app no PDV do vendedor', st == 201 and v and v.loja_id == lb.pk and v.vendedor_id == vb.pk, j)
    st, j = lancar_app(coord, vendedor_id=vb.pk, loja_id=la.pk)
    t('PDV diferente do vendedor: 400 dizendo qual é', st == 400 and lb.name in j.get('erro', ''), j)
    st, j = lancar_app(coord, vendedor_id=vc.pk)
    t('fora da carteira: 400', st == 400, j)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for v in vigias:
        v.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
