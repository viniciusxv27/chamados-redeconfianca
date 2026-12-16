"""Cartões: gasto do Mercadinho ligado às compras (resgates) — compradores, IDs, Confianças e reais.

Pedido (14/12/2026), sobre /cartoes/{id}/gasto/: ao marcar "Mercadinho", mostrar Compradores, ID da(s) compra(s),
Total de Confianças gastas e Confianças convertidas em dinheiro ("o calculo do valor de confianças muda se for ou
não um item que nós da rede vendemos"). Um gasto pode ter mais de um comprador.

Banco real em transação desfeita no fim; sem arquivo (nada vai ao MinIO).
"""
import json
import os
import sys
from decimal import Decimal as D

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-merc'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-merc-2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from cartoes import mercadinho as regras
from cartoes.models import Cartao, ConfigMercadinho, Gasto, GastoResgate
from prizes.models import PrizeCategory, Prize, Redemption
from users.models import Sector
from vendas.models import ItemPreco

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


def rodar():
    setor = Sector.objects.create(name='ZZ Cartões')

    def pessoa(login, hier, nome):
        u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                     first_name=nome, last_name='Zztestão', hierarchy=hier, sector=setor)
        c = Client()
        c.force_login(u)
        return u, c

    chefe, cs = pessoa('zz.merc.chefe', 'SUPERADMIN', 'Vini')
    dono, cd = pessoa('zz.merc.dono', 'PADRAO', 'Davi')
    _curioso, cc = pessoa('zz.merc.curioso', 'PADRAO', 'Caio')
    ana, _ = pessoa('zz.merc.ana', 'PADRAO', 'Ana')
    bia, _ = pessoa('zz.merc.bia', 'PADRAO', 'Bia')
    cartao = Cartao.objects.create(first4='5555', last4='9999', responsavel=dono, created_by=chefe, bandeira='MASTERCARD',
                                   validade_mes=12, validade_ano=2030)
    ConfigMercadinho.objects.all().delete()
    ConfigMercadinho.objects.create(taxa_fora=D('5.50'), taxa_rede=D('5.00'))
    cat = PrizeCategory.objects.first() or PrizeCategory.objects.create(name='ZZ')
    ItemPreco.objects.create(nome='ZZ TABLET MERCADINHO 128GB', categoria='APARELHOS', ativo=True)

    def premio(nome, cs_):
        return Prize.objects.create(name=nome, description='zz', category=cat, value_cs=cs_, created_by=chefe)
    tenis, tablet = premio('ZZ Tênis Corrida', D('1500')), premio('ZZ Tablet Mercadinho 128GB', D('14395'))
    r1 = Redemption.objects.create(user=ana, prize=tenis, status='APROVADO', original_value=D('1500'), final_value=D('1375'))
    r2 = Redemption.objects.create(user=bia, prize=tablet, status='APROVADO', final_value=D('14395'))
    r3 = Redemption.objects.create(user=bia, prize=tenis, status='CANCELADO', final_value=D('1500'))

    print('== BUSCA ==')
    url = '/cartoes/mercadinho/resgates/'
    j = cs.get(url, {'q': f'{r1.pk}, #{r2.pk}'}).json()['resgates']
    t('acha por vários IDs', {x['id'] for x in j} == {r1.pk, r2.pk}, j)
    por = {x['id']: x for x in j}
    t('traz comprador, prêmio e as Confianças com desconto', por[r1.pk]['comprador'] == 'Ana Zztestão'
      and por[r1.pk]['confiancas'] == 1375.0, por)
    t('sugere "a rede vende" quando o item está na tabela de Vendas', por[r2.pk]['rede'] is True and por[r1.pk]['rede'] is False, por)
    j = cs.get(url, {'q': 'ana zztestao tenis'}).json()['resgates']
    t('acha por nome e prêmio, sem acento', [x['id'] for x in j] == [r1.pk], j)
    t('cancelada não aparece', not cs.get(url, {'q': str(r3.pk)}).json()['resgates'])
    t('o dono do cartão também busca', cd.get(url, {'q': str(r1.pk)}).status_code == 200)
    t('quem não usa cartões não busca', cc.get(url).status_code == 403)

    print('== TELA ==')
    h = cs.get(f'/cartoes/{cartao.pk}/gasto/').content.decode()
    t('os campos pedidos estão na tela', all(x in h for x in ('Compradores', 'ID da(s) compra(s)', 'Total de Confianças gastas',
                                                             'Confianças convertidas em dinheiro')))
    t('só o SUPERADMIN muda a conversão', 'merc-salvar' in h
      and 'id="merc-salvar"' not in cd.get(f'/cartoes/{cartao.pk}/gasto/').content.decode())

    print('== LANÇAR ==')

    def lancar(desc, **extra):
        return cd.post(f'/cartoes/{cartao.pk}/gasto/', {
            'parcelas': '3', 'valor': '273,14', 'descricao': desc, 'estabelecimento': 'ZZ Centauro',
            'categoria_gasto': 'Mercadinho', 'data_gasto': '2026-12-14', **extra})
    escolha = json.dumps([{'id': r1.pk, 'rede': False}, {'id': r2.pk, 'rede': True, 'confiancas': 1}])
    r = lancar('ZZ dois compradores', mercadinho='on', resgates_json=escolha)
    g = Gasto.objects.filter(descricao='ZZ dois compradores').first()
    linhas = {l.numero: l for l in g.resgates.all()} if g else {}
    t('gasto com dois compradores', r.status_code == 302 and len(linhas) == 2, r.status_code)
    t('item de fora: 1.375 C$ ÷ 5,5 = R$ 250,00', linhas[r1.pk].valor_reais == D('250.00') and linhas[r1.pk].taxa == D('5.50'))
    t('item que a rede vende: 14.395 C$ ÷ 5 = R$ 2.879,00 (o servidor refaz a conta)',
      linhas[r2.pk].valor_reais == D('2879.00') and linhas[r2.pk].confiancas == D('14395'))
    res = g.resumo_resgates
    t('resumo soma tudo', res['confiancas'] == D('15770') and res['reais'] == D('3129.00')
      and res['compradores'] == ['Ana Zztestão', 'Bia Zztestão'], res)
    if g.ticket:
        d = g.ticket.description
        t('o chamado leva compradores, IDs, total e conversão', 'Compradores: Ana Zztestão, Bia Zztestão' in d
          and f'#{r1.pk}, #{r2.pk}' in d and 'C$ 15.770' in d and 'R$ 3.129,00' in d, d)
    else:
        t('texto do chamado', 'R$ 3.129,00' in regras.texto_do_chamado(g), regras.texto_do_chamado(g))
    h = cd.get(f'/cartoes/{cartao.pk}/').content.decode()
    t('o extrato mostra', f'data-resgates="{r1.pk},{r2.pk}"' in h and '3.129,00' in h, h[h.find('data-resgates'):][:300])
    t('a busca avisa que já está em outro gasto',
      cs.get(url, {'q': str(r1.pk)}).json()['resgates'][0]['outro_gasto'] == g.pk)

    lancar('ZZ estoque', mercadinho='on', resgates_json='[]')
    e = Gasto.objects.filter(descricao='ZZ estoque').first()
    t('compra para o estoque: sem resgate, lança normal', e and e.mercadinho and not e.resgates.exists())
    lancar('ZZ sem marcar', resgates_json=escolha)
    s = Gasto.objects.filter(descricao='ZZ sem marcar').first()
    t('sem marcar Mercadinho, as compras são ignoradas', s and not s.mercadinho and not s.resgates.exists())
    for nome, bruto, texto in (('inexistente', '[{"id": 999999999}]', 'não encontrada'),
                               ('cancelada', json.dumps([{'id': r3.pk}]), 'cancelada'), ('lixo', '{{', 'Não entendi')):
        r = lancar(f'ZZ {nome}', mercadinho='on', resgates_json=bruto)
        t(f'compra {nome}: recusa e não grava', r.status_code == 200 and texto in r.content.decode()
          and not Gasto.objects.filter(descricao=f'ZZ {nome}').exists())
    r = lancar('', mercadinho='on', valor='', resgates_json=escolha)
    t('erro em outro campo mantém as compras escolhidas', r.status_code == 200
      and [(x['id'], x['rede']) for x in r.context['resgates_escolhidos']] == [(r1.pk, False), (r2.pk, True)])

    print('== CONVERSÃO ==')
    tx = '/cartoes/mercadinho/taxas/'
    t('dono do cartão não muda a taxa', cd.post(tx, {'fora': '6', 'rede': '6'}).status_code == 403)
    t('taxa zero é recusada', cs.post(tx, {'fora': '0', 'rede': '5'}).status_code == 400)
    r = cs.post(tx, {'fora': '6,00', 'rede': '5,25'})
    c = ConfigMercadinho.atual()
    t('SUPERADMIN muda', r.json().get('ok') and c.taxa_fora == D('6.00') and c.taxa_rede == D('5.25') and c.alterado_por == chefe)
    linhas[r1.pk].refresh_from_db()
    t('gasto já lançado não muda', linhas[r1.pk].valor_reais == D('250.00'))
    GastoResgate.objects.filter(pk=linhas[r1.pk].pk).update(vendido_pela_rede=True)
    t('a última marca do mesmo prêmio vira a sugestão', cs.get(url, {'q': str(r1.pk)}).json()['resgates'][0]['rede'] is True)

    print('== RECONHECE PELA DESCRIÇÃO ==')
    from cartoes.models import fala_em_mercadinho as fala
    t('lê a palavra de qualquer jeito', all(map(fala, ('Compra MERCADINHO', 'item do mercadinho.', 'Mercadinhos', 'mercadínho C$'))))
    t('não confunde com outras', not any(map(fala, ('mercado', 'supermercado', 'mercadinhos2', '', None))))
    r = lancar('ZZ cesta para o Mercadinho de C$', resgates_json=escolha)
    g = Gasto.objects.filter(descricao='ZZ cesta para o Mercadinho de C$').first()
    t('tela: sem marcar a caixa, entra como Mercadinho e leva as compras', g and g.mercadinho and g.resgates.count() == 2)
    g.mercadinho = False
    g.save()
    g.refresh_from_db()
    t('correção depois do lançamento é respeitada', g.mercadinho is False)


    print('== ITENS MISTURADOS (16/12/2026) ==')
    itens = [{'produto': 'ZZ Tênis', 'quantidade': 1, 'valor_unitario': 250, 'valor_total': 250, 'mercadinho': True},
             {'produto': 'ZZ Papel A4', 'quantidade': 2, 'valor_unitario': 25, 'valor_total': 50, 'mercadinho': False}]
    lancar('ZZ misto mercadinho', mercadinho='on', valor='300,00', itens_json=json.dumps(itens), resgates_json='[]')
    g = Gasto.objects.filter(descricao='ZZ misto mercadinho').first()
    t('a marca de cada item é guardada', [i['mercadinho'] for i in g.itens] == [True, False], g.itens)
    sep = g.separacao
    t('separa os valores', sep and sep['mercadinho'] == D('250.00') and sep['outros'] == D('50.00')
      and g.valor_mercadinho == D('250.00'), sep)
    if g.ticket:
        d = g.ticket.description
        t('o chamado lista separado', d.index('Itens do Mercadinho (1): R$ 250,00') < d.index('ZZ Tênis')
          < d.index('Outros itens, fora do Mercadinho (1): R$ 50,00') < d.index('ZZ Papel A4'), d)
    h = cd.get(f'/cartoes/{cartao.pk}/').content.decode()
    t('o extrato mostra a divisão', 'data-separacao' in h and 'R$ 50,00' in h)
    g.valor = D('270')                                    # desconto de 10%: dividido na proporção, sem sobrar centavo
    t('desconto ou frete entra na proporção', g.separacao['mercadinho'] == D('225.00') and g.separacao['outros'] == D('45.00'))
    lancar('ZZ app antigo mercadinho', mercadinho='on', itens_json=json.dumps([{'produto': 'ZZ X', 'valor_total': 10}]))
    a = Gasto.objects.filter(descricao='ZZ app antigo mercadinho').first()
    t('sem a marca (app antigo), tudo é do Mercadinho', a.separacao is None and a.valor_mercadinho == a.valor, a.itens)
    lancar('ZZ comum', itens_json=json.dumps(itens))
    c = Gasto.objects.filter(descricao='ZZ comum').first()
    t('gasto comum não guarda a marca', c.separacao is None and all('mercadinho' not in i for i in c.itens)
      and c.valor_mercadinho == 0, c.itens)
    r = lancar('', mercadinho='on', valor='', itens_json=json.dumps(itens))
    t('erro no formulário mantém a marca', '&quot;mercadinho&quot;: false' in r.content.decode())

    print('== SEPARAR DEPOIS DE LANÇADO ==')
    u = f'/cartoes/gasto/{a.pk}/itens/'
    lancar('ZZ robô mercadinho', mercadinho='on', valor='300,00', itens_json=json.dumps(
        [{k: v for k, v in i.items() if k != 'mercadinho'} for i in itens]))
    b = Gasto.objects.filter(descricao='ZZ robô mercadinho').first()
    u = f'/cartoes/gasto/{b.pk}/itens/'
    r = cd.post(u, {'fora': '1'})
    b.refresh_from_db()
    t('o dono do cartão separa no extrato', r.status_code == 200 and r.json()['ok'] and b.separacao['outros'] == D('50.00'), r.content)
    if b.ticket:
        b.ticket.refresh_from_db()
        t('o chamado acompanha', 'Outros itens, fora do Mercadinho (1)' in b.ticket.description)
        b.ticket.description += ' editado à mão'
        b.ticket.save()
        cd.post(u, {'fora': ''})
        b.refresh_from_db(); b.ticket.refresh_from_db()
        t('chamado editado à mão não é mexido', b.separacao is None and b.ticket.description.endswith('editado à mão'))
    t('quem não cuida do cartão não separa', cc.post(u, {'fora': '0'}).status_code == 403)
    t('gasto comum não separa', cd.post(f'/cartoes/gasto/{c.pk}/itens/', {'fora': '0'}).status_code == 400)
    t('só por POST', cd.get(u).status_code == 405)
    from cartoes.ai import limpar_itens
    t('a IA pode dizer o que não é do Mercadinho', [i.get('mercadinho') for i in limpar_itens(
        [{'produto': 'A', 'mercadinho': 'false'}, {'produto': 'B', 'mercadinho': True}, {'produto': 'C'}])] == [False, True, None])
    r = cs.get('/financeiro/cartoes/credito/', {'de': '2026-12-14', 'ate': '2026-12-14', 'cartao': cartao.pk, 'q': 'ZZ misto'})
    t('Financeiro soma só a parte do Mercadinho', r.status_code == 200 and r.context['totais']['no_mercadinho'] == D('250.00'),
      r.context and r.context['totais'])


with transaction.atomic():
    try:
        rodar()
    finally:
        transaction.set_rollback(True)
print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
