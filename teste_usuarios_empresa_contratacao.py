"""Cadastro de usuários (09/12/2026).

1. "Empresa de contratação": gravada na criação, na edição e no pré-cadastro; em destaque no topo do
   perfil, junto da loja e do CNPJ filial; sugestões das empresas já conhecidas; na ficha e na exportação.
2. Documentos: vários arquivos de uma vez, cada um com a sua categoria, enviados arquivo a arquivo
   (resposta em JSON) — o que falha não derruba os outros e a resposta diz qual falhou.

Transação desfeita no fim; caches em LocMem antes do setup; arquivos num storage em memória (nada no
MinIO); requests bloqueado.
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'zz-uec-{n}'}
               for n in _cfg.CACHES}
django.setup()
from django.conf import settings
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import io

import openpyxl
import requests
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client

from users.empresas_contratacao import contexto_empresas_contratacao, empresa_digitada
from users.models import CategoriaDocumento, Sector, User, UserChangeLog, UserDocument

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


def html(r):
    return r.content.decode('utf-8', 'ignore')


def pdf(nome):
    return SimpleUploadedFile(nome, b'%PDF-1.4 zz', 'application/pdf')


EMPRESA = 'ZZ Empresa Contratante Ltda'
campo_arquivo = UserDocument._meta.get_field('file')
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(campo_arquivo, 'storage', InMemoryStorage()):
        loja = Sector.objects.create(name='Loja ZZ Empresa')
        adm = User.objects.create_user(username='zz.uec.adm', email='zz.uec.adm@exemplo-teste.local', password='S3nha!teste',
                                       first_name='ZZ', last_name='Gestora', hierarchy='SUPERADMIN', sector=loja)
        alvo = User.objects.create_user(username='zz.uec.alvo', email='zz.uec.alvo@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Colaboradora', sector=loja,
                                        branch_cnpj='12.345.678/0001-95', cpf='52998224725', pis='123', job_title='Vendedor ZZ')
        ca = Client()
        ca.force_login(adm)

        print('— Campo e sugestões')
        campo = User._meta.get_field('empresa_contratacao')
        t('campo no modelo, opcional, com db_default', campo.blank and campo.default == '' and campo.db_default == ''
          and campo.verbose_name == 'Empresa de contratação')
        t('texto digitado é limpo', empresa_digitada('  ZZ   Empresa  ') == 'ZZ Empresa' and empresa_digitada(None) == ''
          and len(empresa_digitada('x' * 300)) == 150)
        User.objects.filter(pk=adm.pk).update(empresa_contratacao='ZZ Sugerida SA', branch_cnpj='98.765.432/0001-10')
        ctx = contexto_empresas_contratacao()
        t('sugere as empresas já digitadas nos cadastros', 'ZZ Sugerida SA' in ctx['empresas_contratacao'], ctx['empresas_contratacao'][:5])
        t('mapa raiz do CNPJ → empresa', ctx['empresas_por_raiz_cnpj'].get('98765432') == 'ZZ Sugerida SA')

        print('— Edição')
        r = ca.get(f'/users/manage/users/{alvo.pk}/edit/')
        h = html(r)
        t('edição abre com o campo em destaque no início do formulário', r.status_code == 200 and 'name="empresa_contratacao"' in h
          and h.find('name="empresa_contratacao"') < h.find('name="full_name"'))
        t('campo dentro do formulário do rascunho', h.find('id="formEditarUsuario"') < h.find('name="empresa_contratacao"')
          < h.find('</form>', h.find('id="formEditarUsuario"')))
        t('sugestões (datalist) e mapa por CNPJ na tela', 'id="empresasContratacao"' in h and '<option value="ZZ Sugerida SA">' in h
          and 'id="empresasPorRaizCnpj"' in h)
        t('comentário de várias linhas não vaza', '{% comment %}' not in h and 'Parâmetros: empresa_valor' not in h)
        base = {'email': alvo.email, 'username': alvo.username, 'full_name': 'ZZ Colaboradora', 'hierarchy': 'PADRAO',
                'cpf': '52998224725', 'pis': '123', 'job_title': 'Vendedor ZZ', 'sector': loja.pk,
                'branch_cnpj': '12.345.678/0001-95'}
        r = ca.post(f'/users/manage/users/{alvo.pk}/edit/', {**base, 'empresa_contratacao': f'  {EMPRESA} '})
        alvo.refresh_from_db()
        t('edição grava a empresa (sem espaço sobrando)', alvo.empresa_contratacao == EMPRESA, (r.status_code, alvo.empresa_contratacao))
        t('mudança entra no histórico do cadastro', UserChangeLog.objects.filter(
            target=alvo, field_label='Empresa de contratação', new_value=EMPRESA).exists())
        ca.post(f'/users/manage/users/{alvo.pk}/edit/', base)
        alvo.refresh_from_db()
        t('envio sem o campo não apaga a empresa', alvo.empresa_contratacao == EMPRESA)
        h = html(ca.get(f'/users/manage/users/{alvo.pk}/edit/'))
        t('edição mostra o valor salvo e o selo no topo', f'value="{EMPRESA}"' in h and h.count(EMPRESA) >= 2)

        print('— Perfil')
        r = ca.get(f'/users/manage/users/{alvo.pk}/profile/')
        h = html(r)
        i_vinc = h.find('data-vinculo-colaborador')
        t('perfil abre', r.status_code == 200)
        t('empresa em destaque no topo, junto da loja e do CNPJ filial', i_vinc > 0
          and h.find('Empresa de contratação', i_vinc) > 0 and h.find(EMPRESA, i_vinc) > 0
          and h.find('Loja ZZ Empresa', i_vinc) > 0 and h.find('12.345.678/0001-95', i_vinc) > 0
          and i_vinc < h.find('Dados do Colaborador'))
        t('destaque cabe a 375 px (uma coluna no celular, quebra palavra longa)',
          'grid grid-cols-1 sm:grid-cols-3' in h[i_vinc - 200:i_vinc] and 'break-words' in h[i_vinc:i_vinc + 900])
        t('empresa também na lista de dados', h.count(EMPRESA) >= 2)
        t('botões "Nova categoria" e "Editar categorias" no card de documentos', 'data-cat-abrir' in h and 'Nova categoria' in h
          and 'data-cat-ed-abrir' in h and 'Editar categorias' in h)
        sem = User.objects.create_user(username='zz.uec.sem', email='zz.uec.sem@exemplo-teste.local', password='x',
                                       first_name='ZZ', last_name='Sem Empresa')
        h = html(ca.get(f'/users/manage/users/{sem.pk}/profile/'))
        t('sem empresa: "Não informada"', 'Não informada' in h)
        from django.urls import reverse
        h = html(ca.get(reverse('print_user_profile', args=[alvo.pk])))
        t('ficha para imprimir mostra a empresa', 'Empresa de contratação' in h and EMPRESA in h)

        print('— Criação')
        r = ca.get('/users/manage/users/create/')
        h = html(r)
        t('criação tem o campo no início', r.status_code == 200 and 'name="empresa_contratacao"' in h
          and h.find('name="empresa_contratacao"') < h.find('name="full_name"'))
        dados = {'full_name': 'ZZ Nova Criada', 'email': 'zz.uec.criada@exemplo-teste.local', 'username': 'zz.uec.criada',
                 'password': 'S3nha!teste123', 'hierarchy': 'PADRAO', 'sector': loja.pk, 'cep': '29100-000', 'rg': '1234567',
                 'empresa_contratacao': ' Outra ZZ Empresa ', 'status': 'ATIVO', 'is_active': 'on',
                 # a tela sempre manda estes (o create usa .get sem padrão)
                 'phone': '', 'disc_profile': '', 'uniform_size_shirt': '', 'uniform_size_pants': ''}
        with mock.patch('users.views._read_address', lambda data: ({'cep': '29100000'}, '')), transaction.atomic():
            r = ca.post('/users/manage/users/create/', dados)
        criada = User.objects.filter(email='zz.uec.criada@exemplo-teste.local').first()
        t('criação grava a empresa', criada is not None and criada.empresa_contratacao == 'Outra ZZ Empresa',
          (r.status_code, criada and criada.empresa_contratacao, [str(m) for m in r.wsgi_request._messages]))

        print('— Pré-cadastro')
        r = ca.get('/users/manage/users/pre-register/')
        h = html(r)
        t('pré-cadastro tem o campo, perto do setor', r.status_code == 200 and 'name="empresa_contratacao"' in h
          and h.find('name="empresa_contratacao"') < h.find('name="sector"'))
        pre = {'full_name': 'ZZ Pre Cadastro', 'email': 'zz.uec.pre@exemplo-teste.local', 'sector': loja.pk, 'hierarchy': 'PADRAO',
               'admission_date': '2026-12-01', 'branch_cnpj': '12345678000195', 'empresa_contratacao': EMPRESA}
        r = ca.post('/users/manage/users/pre-register/', pre)
        nova = User.objects.filter(email='zz.uec.pre@exemplo-teste.local').first()
        t('pré-cadastro grava a empresa', nova is not None and nova.empresa_contratacao == EMPRESA, nova and nova.empresa_contratacao)
        r = ca.post('/users/manage/users/pre-register/', {**pre, 'email': 'zz.uec.pre2@exemplo-teste.local', 'branch_cnpj': '123'})
        t('erro no pré-cadastro mantém a empresa digitada', f'value="{EMPRESA}"' in html(r)
          and not User.objects.filter(email='zz.uec.pre2@exemplo-teste.local').exists())

        print('— Exportação')
        r = ca.get(reverse('export_users_excel'))
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        ws = wb.active
        cab = [c.value for c in ws[1]]
        linha = next((row for row in ws.iter_rows(min_row=2, values_only=True) if row[1] == alvo.email), None)
        t('exportação ganha a coluna no fim (a importação lê só as 25 primeiras)', cab[25:] == ['Empresa de contratação']
          and linha is not None and linha[25] == EMPRESA, cab[24:])

        print('— Documentos: vários arquivos de uma vez')
        h = html(ca.get(f'/users/manage/users/{alvo.pk}/edit/'))
        t('área de arrastar/escolher vários, "Aplicar a todos" e barra de progresso', 'data-doc-soltar' in h and 'data-doc-escolher' in h
          and 'multiple' in h and 'Aplicar a todos' in h and 'data-doc-progresso' in h and 'Limpar lista' in h)
        t('"Adicionar mais arquivos" e categorias na lista de cada arquivo', 'Adicionar mais arquivos' in h
          and 'id="docLinhaModelo' in h and '<option value="__nova__">+ Nova categoria…</option>' in h)
        t('formatos do iPhone aceitos na escolha', '.heic,.heif' in h)
        termos = CategoriaDocumento.objects.filter(nome='ZZ Termos').first()
        if termos is None:
            j = ca.post('/users/manage/documentos/categorias/nova/', {'nome': 'ZZ Termos', 'acesso': 'GESTORES'}).json()
            termos = CategoriaDocumento.objects.get(chave=j['chave'])
        h = html(ca.get(f'/users/manage/users/{alvo.pk}/edit/'))
        i_todos = h.find('js-doc-cat-todos')
        t('categoria criada aparece no "Categoria para todos"', i_todos > 0 and f'value="{termos.chave}"' in h[i_todos:h.find('</select>', i_todos)])

        U = f'/users/manage/users/{alvo.pk}/documents/upload/'
        antes = UserDocument.objects.filter(user=alvo).count()
        r = ca.post(U, {
            'voltar': f'/users/manage/users/{alvo.pk}/edit/',
            'categoria_0': 'DECLARACAO', 'file_0': pdf('declaracao-zz.pdf'),
            'categoria_1': termos.chave, 'file_1': pdf('termo-zz.pdf'),
            'categoria_2': 'ADMISSIONAL', 'document_name_2': 'Contrato ZZ', 'file_2': pdf('contrato-zz.pdf'),
        })
        docs = list(UserDocument.objects.filter(user=alvo).order_by('id'))[antes:]
        t('três arquivos em três categorias num envio só', [(d.original_filename, d.categoria) for d in docs]
          == [('declaracao-zz.pdf', 'DECLARACAO'), ('termo-zz.pdf', termos.chave), ('contrato-zz.pdf', 'ADMISSIONAL')],
          [(d.original_filename, d.categoria) for d in docs])
        t('origem "depois" e quem enviou', all(d.origem == UserDocument.ORIGEM_POSTERIOR and d.uploaded_by == adm for d in docs))
        t('sem JavaScript: volta para a tela com o total', r.status_code == 302
          and '3 documentos adicionados.' in [str(m) for m in r.wsgi_request._messages])

        antes = UserDocument.objects.filter(user=alvo).count()
        r = ca.post(U, {
            'categoria_0': 'DECLARACAO', 'file_0': pdf('bom-1.pdf'),
            'categoria_1': 'DECLARACAO', 'file_1': SimpleUploadedFile('planilha.exe', b'MZ', 'application/octet-stream'),
            'categoria_2': termos.chave, 'file_2': pdf('bom-2.pdf'),
        })
        mensagens = [str(m) for m in r.wsgi_request._messages]
        t('arquivo inválido no meio não derruba os outros', UserDocument.objects.filter(user=alvo).count() == antes + 2
          and UserDocument.objects.filter(user=alvo, original_filename='bom-2.pdf', categoria=termos.chave).exists())
        t('…e a tela diz qual falhou', any('Linha 2' in m and 'planilha.exe' in m for m in mensagens), mensagens)

        print('— Documentos: um arquivo por pedido, resposta em JSON')
        antes = UserDocument.objects.filter(user=alvo).count()
        j = ca.post(U, {'resposta': 'json', 'categoria_7': termos.chave, 'document_type_7': '', 'document_name_7': '',
                        'file_7': pdf('termo-json.pdf')}).json()
        doc = UserDocument.objects.filter(user=alvo).order_by('-id').first()
        t('JSON: arquivo enviado, com o índice da linha', j['ok'] and j['enviados'] == 1 and j['resultados'][0]['indice'] == 7
          and j['resultados'][0]['ok'] and j['resultados'][0]['id'] == doc.pk and doc.categoria == termos.chave, j)
        r = ca.get(f'/users/manage/users/{alvo.pk}/edit/')
        t('JSON não deixa mensagem pendurada para a próxima página', 'Documento adicionado com sucesso.' not in html(r))
        from users import views as uv
        with mock.patch.object(uv, 'DOCUMENT_MAX_SIZE', 5):  # "grande" = mais de 5 bytes, sem subir 20 MB no teste
            j = ca.post(U, {'resposta': 'json', 'categoria_8': 'DECLARACAO', 'file_8': pdf('grande.pdf')}).json()
        t('JSON: arquivo acima de 20 MB recusado com o motivo', not j['ok'] and j['enviados'] == 0
          and j['resultados'][0]['indice'] == 8 and '20MB' in j['resultados'][0]['erro'], j)
        j = ca.post(U, {'resposta': 'json', 'categoria_9': 'NAO_EXISTE', 'file_9': pdf('x.pdf')}).json()
        t('JSON: categoria inválida recusada por arquivo', not j['ok'] and j['resultados'][0]['indice'] == 9
          and 'categoria' in j['resultados'][0]['erro'])
        r = ca.post(U, {'resposta': 'json'})
        t('JSON: sem arquivo', r.status_code == 400 and r.json()['erro'] == 'Selecione um arquivo para enviar.')
        CategoriaDocumento.objects.filter(pk=termos.pk).update(ativa=False)
        j = ca.post(U, {'resposta': 'json', 'categoria_4': termos.chave, 'file_4': pdf('t.pdf')}).json()
        t('JSON: categoria desativada recusada', not j['ok'] and 'desativada' in j['resultados'][0]['erro'])
        CategoriaDocumento.objects.filter(pk=termos.pk).update(ativa=True)
        t('total de documentos bate', UserDocument.objects.filter(user=alvo).count() == antes + 1)
        comum = User.objects.create_user(username='zz.uec.comum', email='zz.uec.comum@exemplo-teste.local', password='x',
                                         first_name='ZZ', hierarchy='PADRAO', sector=loja)
        cc = Client()
        cc.force_login(comum)
        antes = UserDocument.objects.filter(user=alvo).count()
        cc.post(U, {'resposta': 'json', 'file_0': pdf('y.pdf')})
        t('sem permissão não sobe documento', UserDocument.objects.filter(user=alvo).count() == antes)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada gravado no banco; nada no MinIO.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
