"""Fornecedores (09/12/2026): CPF ou CNPJ, aviso de documento repetido e vários itens.

Pedido: "Adicionar na aba de fornecedores, um campo para poder colocar o cpf ou cnpj, e se caso algum
deles esteja sendo repetido com o de outro fornecedor, lançar um aviso na tela que tenha confirmação,
e se a pessoa que estiver lançando, estiver de acordo que o cpf é repetido, o fornecedor é lançado.
E tambem um campo para colocar mais de um item que o fornecedor pode vender."

O que este teste cobre:
- validação do CPF/CNPJ (tamanho e dígitos verificadores), gravado só com os dígitos e mostrado formatado;
- documento antigo fora do padrão continua salvando enquanto não é trocado;
- repetido sem confirmação não grava e mostra o aviso com o nome do outro; com confirmação, grava;
- confirmação de outro documento não vale; na edição só pergunta se o documento mudou;
- itens: adiciona, remove, ignora linha vazia e repetida, preço ruim volta com aviso;
- lista mostra os itens e busca pelo item e pelo documento com/sem pontuação; detalhe mostra os itens;
- a tela de cadastro/edição/lista/detalhe renderiza (e não tem largura fixa que force rolagem a 375 px).

Rodar: venv/bin/python teste_suppliers_documento_itens.py
Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import os
import random
import re
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sdi'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sdi2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import Client
from django.urls import reverse

from suppliers.documento import cnpj_valido, cpf_valido, formatar_documento, problema_do_documento
from suppliers.models import ItemFornecedor, Supplier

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


def _dv(base, pesos):
    r = sum(int(n) * p for n, p in zip(base, pesos)) % 11
    return '0' if r < 2 else str(11 - r)


def cnpj_novo():
    """CNPJ válido que ainda não está em nenhum fornecedor."""
    while True:
        b = ''.join(random.choice('0123456789') for _ in range(8)) + '0001'
        p = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        b += _dv(b, p)
        b += _dv(b, [6] + p)
        if not Supplier.objects.filter(cnpj__in=[b, formatar_documento(b)]).exists():
            return b


def cpf_novo():
    while True:
        b = ''.join(random.choice('0123456789') for _ in range(9))
        b += _dv(b, range(10, 1, -1))
        b += _dv(b, range(11, 1, -1))
        if cpf_valido(b) and not Supplier.objects.filter(cnpj__in=[b, formatar_documento(b)]).exists():
            return b


def texto(r):
    return r.content.decode()


marcador = transaction.atomic()
marcador.__enter__()
try:
    print('Validação do documento')
    t('CPF válido (529.982.247-25)', cpf_valido('529.982.247-25') and problema_do_documento('52998224725') == '')
    t('CPF com dígito errado é inválido', not cpf_valido('529.982.247-26')
      and 'CPF inválido' in problema_do_documento('529.982.247-26'))
    t('CPF de dígitos iguais é inválido', not cpf_valido('111.111.111-11'))
    t('CNPJ válido (11.222.333/0001-81)', cnpj_valido('11.222.333/0001-81') and problema_do_documento('11222333000181') == '')
    t('CNPJ com dígito errado é inválido', 'CNPJ inválido' in problema_do_documento('11.222.333/0001-82'))
    t('tamanho errado explica 11 ou 14', '11 dígitos' in problema_do_documento('123456') and 'tem 6' in problema_do_documento('123456'))
    t('formatação de CPF e CNPJ', formatar_documento('52998224725') == '529.982.247-25'
      and formatar_documento('11222333000181') == '11.222.333/0001-81')

    chefe = User.objects.create_user(username='zz.sdi.chefe', email='zz.sdi.chefe@exemplo-teste.local', password='x',
                                     is_superuser=True, first_name='ZZ', last_name='Fornecedores')
    c = Client()
    c.force_login(chefe)

    doc_a = cnpj_novo()
    cpf_b = cpf_novo()
    base = {'name': 'ZZ SDI Papelaria', 'contact': '(27) 99999-0000', 'area_of_operation': 'ES',
            'services': 'Material de escritório', 'preco_tipo': 'fixo'}

    print('Cadastro: tela')
    r = c.get(reverse('suppliers:supplier_create'))
    h = texto(r)
    t('tela de cadastro abre (200)', r.status_code == 200, r.status_code)
    t('campo "CPF ou CNPJ" com campo oculto de confirmação', 'CPF ou CNPJ *' in h and 'name="cnpj"' in h
      and 'name="documento_repetido_ok"' in h)
    t('lista de itens com "Adicionar item" e linha modelo', 'data-itens-add' in h and 'name="item_nome"' in h
      and '<template data-itens-modelo>' in h)
    t('sem a validação antiga de "CNPJ deve conter 14 dígitos"', 'CNPJ deve conter 14' not in h)

    print('Cadastro: CPF/CNPJ')
    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI CPF ruim', cnpj='529.982.247-26'))
    t('CPF inválido não grava e mostra o motivo', not Supplier.objects.filter(name='ZZ SDI CPF ruim').exists()
      and 'CPF inválido' in texto(r) and 'value="ZZ SDI CPF ruim"' in texto(r))
    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI curto', cnpj='123.456'))
    t('documento com 6 dígitos não grava', not Supplier.objects.filter(name='ZZ SDI curto').exists()
      and '11 dígitos' in texto(r))
    r = c.post(reverse('suppliers:supplier_create'), dict(
        base, cnpj=formatar_documento(doc_a),
        item_nome=['Papel A4', '', 'Caneta azul', 'papel a4'], item_preco=['25,90', '', '', '1'],
        item_obs=['caixa com 10 resmas', '', 'cx 50', '']))
    a = Supplier.objects.filter(name='ZZ SDI Papelaria').first()
    t('CNPJ válido grava (só os dígitos) e vai para o detalhe', a is not None and a.cnpj == doc_a
      and r.status_code == 302, (r.status_code, a and a.cnpj))
    itens = list(a.itens.all()) if a else []
    t('itens gravados na ordem; linha vazia e repetida ("papel a4") ignoradas',
      [i.nome for i in itens] == ['Papel A4', 'Caneta azul'], [i.nome for i in itens])
    t('preço e observação do item', itens and itens[0].preco == Decimal('25.90') and itens[0].observacao == 'caixa com 10 resmas'
      and itens[1].preco is None)
    t('documento formatado e tipo', a and a.documento_formatado == formatar_documento(doc_a) and a.tipo_documento == 'CNPJ')

    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Pessoa', cnpj=formatar_documento(cpf_b)))
    b = Supplier.objects.filter(name='ZZ SDI Pessoa').first()
    t('CPF válido grava', b is not None and b.cnpj == cpf_b and b.tipo_documento == 'CPF')

    print('Documento repetido')
    antes = Supplier.objects.count()
    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Filial', cnpj=doc_a,
                                                          item_nome=['Toner'], item_preco=['300'], item_obs=['']))
    h = texto(r)
    t('repetido sem confirmação não grava', Supplier.objects.count() == antes
      and not Supplier.objects.filter(name='ZZ SDI Filial').exists())
    t('aviso na tela com o nome do outro e "Lançar mesmo assim"', r.status_code == 200 and 'já cadastrado' in h
      and 'ZZ SDI Papelaria' in h and 'Lançar mesmo assim' in h and 'data-documento-modal' in h)
    t('o que foi digitado volta (nome, itens)', 'value="ZZ SDI Filial"' in h and 'value="Toner"' in h and 'value="300"' in h)
    t('aviso traz os dígitos que serão confirmados', f"var confirmado = '{doc_a}'" in h)

    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Filial', cnpj=doc_a,
                                                          documento_repetido_ok=cpf_b))
    t('confirmação de outro documento não vale', not Supplier.objects.filter(name='ZZ SDI Filial').exists()
      and 'Lançar mesmo assim' in texto(r))

    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Filial', cnpj=formatar_documento(doc_a),
                                                          documento_repetido_ok=doc_a,
                                                          item_nome=['Toner'], item_preco=['300'], item_obs=['']))
    f = Supplier.objects.filter(name='ZZ SDI Filial').first()
    t('repetido com confirmação grava', f is not None and f.cnpj == doc_a and r.status_code == 302)
    t('itens do confirmado gravados', f and [i.nome for i in f.itens.all()] == ['Toner'])

    r = c.get(reverse('suppliers:supplier_detail', args=[a.pk]))
    t('detalhe avisa que o documento é o mesmo de outro', 'Mesmo documento de' in texto(r) and 'ZZ SDI Filial' in texto(r))

    # Inativo não conta como repetido
    f.is_active = False
    f.save()
    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Outra', cnpj=doc_a, documento_repetido_ok=''))
    t('com o outro repetido inativo, ainda avisa pelo ativo (Papelaria)', 'ZZ SDI Papelaria' in texto(r)
      and 'Lançar mesmo assim' in texto(r) and not Supplier.objects.filter(name='ZZ SDI Outra').exists())
    a.is_active = False
    a.save()
    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Outra', cnpj=doc_a))
    t('só inativos com o documento: grava sem perguntar', Supplier.objects.filter(name='ZZ SDI Outra', is_active=True).exists())
    outra = Supplier.objects.get(name='ZZ SDI Outra')
    a.is_active = True
    a.save()

    print('Edição')
    url_ed = reverse('suppliers:supplier_edit', args=[b.pk])
    r = c.get(url_ed)
    h = texto(r)
    t('edição abre com o CPF formatado e o modelo de item', r.status_code == 200
      and f'value="{formatar_documento(cpf_b)}"' in h and 'data-itens-modelo' in h)
    r = c.post(url_ed, dict(base, name='ZZ SDI Pessoa', cnpj=doc_a))
    b.refresh_from_db()
    t('trocar para documento usado por outro pede confirmação e não grava', b.cnpj == cpf_b
      and 'Lançar mesmo assim' in texto(r) and 'ZZ SDI Papelaria' in texto(r))
    t('a edição que voltou com aviso não se lista como repetida', texto(r).count('>ZZ SDI Pessoa</a>') == 0)
    r = c.post(url_ed, dict(base, name='ZZ SDI Pessoa', cnpj=doc_a, documento_repetido_ok=doc_a))
    b.refresh_from_db()
    t('com confirmação, a edição grava o documento repetido', b.cnpj == doc_a and r.status_code == 302)
    r = c.post(url_ed, dict(base, name='ZZ SDI Pessoa 2', cnpj=formatar_documento(doc_a)))
    b.refresh_from_db()
    t('editar outro campo sem trocar o documento já aceito não pergunta de novo', b.name == 'ZZ SDI Pessoa 2'
      and r.status_code == 302)

    print('Itens: adicionar e remover')
    url_a = reverse('suppliers:supplier_edit', args=[a.pk])
    dados_a = dict(base, name='ZZ SDI Papelaria', cnpj=doc_a)
    r = c.post(url_a, dict(dados_a, item_nome=['Papel A4', 'Caneta azul', 'Grampeador'], item_preco=['25,90', '', '45'],
                           item_obs=['caixa com 10 resmas', 'cx 50', '']))
    t('adiciona um item (3 no total)', [i.nome for i in a.itens.all()] == ['Papel A4', 'Caneta azul', 'Grampeador'])
    r = c.post(url_a, dict(dados_a, item_nome=['Papel A4', 'Grampeador'], item_preco=['25,90', '45'], item_obs=['', '']))
    t('remove "Caneta azul"', [i.nome for i in a.itens.all()] == ['Papel A4', 'Grampeador']
      and a.itens.get(nome='Papel A4').observacao == '')
    r = c.post(url_a, dict(dados_a, item_nome=['Papel A4', 'Grampeador'], item_preco=['abc', '45'], item_obs=['', '']))
    t('preço de item inválido não grava e avisa com o nome do item', 'Item &quot;Papel A4&quot;' in texto(r)
      and 'value="abc"' in texto(r) and a.itens.get(nome='Papel A4').preco == Decimal('25.90'))
    r = c.post(url_a, dict(dados_a))
    t('sem nenhuma linha, a lista fica vazia', a.itens.count() == 0)
    c.post(url_a, dict(dados_a, item_nome=['Papel A4', 'Grampeador'], item_preco=['25,90', '45'], item_obs=['', '']))

    print('Documento antigo fora do padrão')
    legado = Supplier(name='ZZ SDI Legado', cnpj='00.000.000/0000-00', contact='x', area_of_operation='x',
                      services='x', created_by=chefe)
    Supplier.objects.bulk_create([legado])  # como os lançados quando o campo era único (sem passar pelo clean)
    legado = Supplier.objects.get(name='ZZ SDI Legado')
    r = c.post(reverse('suppliers:supplier_edit', args=[legado.pk]),
               dict(base, name='ZZ SDI Legado editado', cnpj='00.000.000/0000-00'))
    legado.refresh_from_db()
    t('legado com dígitos que não conferem continua editável (sem trocar o documento)', legado.name == 'ZZ SDI Legado editado'
      and legado.cnpj == '00000000000000', (r.status_code, legado.cnpj))
    r = c.post(reverse('suppliers:supplier_edit', args=[legado.pk]),
               dict(base, name='ZZ SDI Legado editado', cnpj='00.000.000/0000-01'))
    legado.refresh_from_db()
    t('trocar o documento do legado por outro inválido é recusado', legado.cnpj == '00000000000000'
      and 'CNPJ inválido' in texto(r))
    legado.is_active = False
    legado.save()
    t('desativar o legado (save com full_clean) funciona', not Supplier.objects.get(pk=legado.pk).is_active)
    try:
        Supplier(name='ZZ', cnpj='111.111.111-11', contact='x', area_of_operation='x', services='x',
                 created_by=chefe).full_clean()
        t('modelo recusa CPF inválido novo', False)
    except ValidationError as e:
        t('modelo recusa CPF inválido novo', 'cnpj' in e.message_dict)

    print('Lista, busca e detalhe')
    url_l = reverse('suppliers:supplier_list')
    r = c.get(url_l, {'search': 'grampeador'})
    h = texto(r)
    t('busca pelo item acha o fornecedor', r.status_code == 200 and 'ZZ SDI Papelaria' in h and 'ZZ SDI Pessoa 2' not in h)
    t('o item buscado vem destacado no cartão', re.search(r'bg-orange-500 text-white[^>]*>Grampeador<', h) is not None)
    t('cartão mostra os itens', '>Papel A4<' in h)
    r = c.get(url_l, {'search': formatar_documento(doc_a)})
    h = texto(r)
    t('busca pelo documento formatado acha quem guarda só dígitos', 'ZZ SDI Papelaria' in h and 'ZZ SDI Pessoa 2' in h)
    r = c.get(url_l, {'search': doc_a[:8]})
    t('busca por parte dos dígitos', 'ZZ SDI Papelaria' in texto(r))
    t('lista mostra o documento formatado', formatar_documento(doc_a) in texto(r))
    r = c.get(url_l, {'search': 'papel'})
    t('fornecedor não repete na busca com vários itens batendo', texto(r).count('>\n                                        ZZ SDI Papelaria') <= 1
      and texto(r).count(f'href="/suppliers/{a.pk}/"') >= 1)
    r = c.get(reverse('suppliers:supplier_detail', args=[a.pk]))
    h = texto(r)
    t('detalhe mostra "Itens que vende" com preço', r.status_code == 200 and 'Itens que vende' in h
      and 'Grampeador' in h and 'R$ 45,00' in h and 'R$ 25,90' in h)
    t('detalhe mostra o rótulo CNPJ e o número formatado', '>CNPJ<' in h and formatar_documento(doc_a) in h)
    r = c.get(reverse('suppliers:supplier_detail', args=[outra.pk]))
    t('detalhe sem itens convida a adicionar', 'Nenhum item cadastrado' in texto(r))
    r = c.get(reverse('suppliers:supplier_delete', args=[a.pk]))
    t('tela de exclusão mostra o documento formatado', r.status_code == 200 and formatar_documento(doc_a) in texto(r))

    print('Telas a 375 px (sem largura fixa nos blocos novos)')
    for nome, url in (('cadastro', reverse('suppliers:supplier_create')), ('edição', url_a),
                      ('lista', url_l + '?search=papel'), ('detalhe', reverse('suppliers:supplier_detail', args=[a.pk]))):
        h = texto(c.get(url))
        larguras = [m for m in re.findall(r'(?:\bw-\[\d{3,}px\]|min-w-\[\d{3,}px\]|style="[^"]*width:\s*\d{3,}px)', h)
                    if 'display: none' not in m]  # o widget escondido do base.html não conta
        t(f'{nome}: sem largura fixa >= 100 px', not larguras, larguras[:3])
    r = c.post(reverse('suppliers:supplier_create'), dict(base, name='ZZ SDI Filial 2', cnpj=doc_a))
    h = texto(r)
    t('aviso: botões empilham no celular e o modal cabe (w-full max-w-md, p-4)', 'flex flex-col-reverse sm:flex-row' in h
      and 'w-full max-w-md' in h and 'fixed inset-0' in h)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
