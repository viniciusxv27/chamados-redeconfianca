"""Admissional (12/12/2026): editar/excluir Empresa de contratação e Cargo nas telas de criação e
pré-cadastro, clínicas conveniadas, sugestão da clínica e a Guia de exame admissional em PDF.
Banco SQLite descartável; nada sai.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-admissional-'))
(PASTA / 'zz_admissional_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-adm'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-adm-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_admissional_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

# Nada de aviso de verdade (push, WhatsApp, e-mail): os avisos do chamado viram no-op.
import notifications.signals as _avisos  # noqa: E402

_avisos._notificar_eventos_do_chamado = lambda *a, **k: None
_avisos._notificar_comentario = lambda *a, **k: None
_avisos._notificar_atribuicao = lambda *a, **k: None


import io as _io  # noqa: E402
import json  # noqa: E402

from django.apps import apps as _apps  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402

from admissional import categorias as cat  # noqa: E402
from admissional.models import ClinicaConveniada, GuiaExameAdmissional, OpcaoCadastroOculta  # noqa: E402
from admissional.servicos import dados_do_colaborador, gerar_pdf, sugerir_clinica  # noqa: E402
from users.models import Sector, UserChangeLog  # noqa: E402

settings.ALLOWED_HOSTS = ['*']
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


loja = Sector.objects.create(name='EA ZZ SERRA')
chefe = User.objects.create_user('zz_chefe', 'zz_chefe@x.com', 'x', hierarchy='SUPERADMIN', first_name='Chefe', last_name='ZZ')
adm = User.objects.create_user('zz_admv', 'zz_adm@x.com', 'x', hierarchy='ADMINISTRATIVO', first_name='Adm', last_name='ZZ')
comum = User.objects.create_user('zz_comum', 'zz_comum@x.com', 'x', hierarchy='PADRAO')


def pessoa(login, **campos):
    return User.objects.create_user(login, f'{login}@x.com', 'x', **campos)


a1 = pessoa('zz_a1', job_title='Vendedor', empresa_contratacao='MASTERCEL LTDA')
a2 = pessoa('zz_a2', job_title='VENDEDOR ', empresa_contratacao='Mastercel  Ltda')
a3 = pessoa('zz_a3', job_title='Gerente', empresa_contratacao='Outra Empresa SA')
a4 = pessoa('zz_a4', job_title='Caixa', empresa_contratacao='')

print('\n— Categorias do cadastro (Empresa de contratação e Cargo)')
itens = {i['chave']: i for i in cat.listar('CARGO')}
t('cargos agrupados sem caixa/espaço', itens.get('vendedor', {}).get('usos') == 2 and len(itens) == 3, itens)
novo, n = cat.renomear('CARGO', 'vendedor', 'Consultor de Vendas', chefe)
t('renomear troca nos 2 cadastros', n == 2 and User.objects.filter(job_title='Consultor de Vendas').count() == 2)
t('renomear deixa histórico em cada cadastro',
  UserChangeLog.objects.filter(field='job_title', new_value='Consultor de Vendas').count() == 2)
novo, n = cat.renomear('CARGO', 'caixa', 'gerente', chefe)
t('renomear para um nome que já existe junta as duas', User.objects.filter(job_title='gerente').count() == 2, n)
try:
    cat.excluir('CARGO', 'gerente', '', chefe)
    t('excluir em uso sem escolher o que fazer é recusado', False)
except cat.ErroCategoria as e:
    t('excluir em uso sem escolher o que fazer é recusado', 'cadastro' in str(e), e)
n = cat.excluir('CARGO', 'gerente', 'mover', chefe, destino='consultor de vendas')
t('excluir movendo usa a grafia existente',
  n == 2 and User.objects.filter(job_title='Consultor de Vendas').count() == 4, n)
n = cat.excluir('EMPRESA', cat.chave('Outra Empresa SA'), 'limpar', chefe)
a3.refresh_from_db()
t('excluir limpando deixa o campo vazio', n == 1 and a3.empresa_contratacao == '')
t('empresa excluída fica oculta', OpcaoCadastroOculta.objects.filter(campo='EMPRESA', chave='outra empresa sa').exists())
from users.empresas_contratacao import contexto_empresas_contratacao  # noqa: E402
t('empresa oculta some das sugestões', 'Outra Empresa SA' not in contexto_empresas_contratacao()['empresas_contratacao'])
a4.empresa_contratacao = 'Outra Empresa SA'
a4.save()
t('empresa oculta volta se um cadastro passar a usá-la',
  'Outra Empresa SA' in contexto_empresas_contratacao()['empresas_contratacao'])

c = Client()
c.force_login(chefe)
r = c.get('/users/manage/admissional/categorias/EMPRESA/')
d = r.json()
t('lista JSON (SUPERADMIN pode editar)', r.status_code == 200 and d['ok'] and d['pode_editar'], r.content[:200])
r = c.post('/users/manage/admissional/categorias/EMPRESA/renomear/', {'chave': 'mastercel ltda', 'nome': 'MASTERCEL COMÉRCIO LTDA'})
d = r.json()
t('renomear pela tela', d.get('ok') and d['alterados'] == 2, d)
t('nome antigo da empresa não volta a ser sugerido',
  OpcaoCadastroOculta.objects.filter(campo='EMPRESA', chave='mastercel ltda').exists())
r = c.post('/users/manage/admissional/categorias/CARGO/excluir/', {'chave': 'consultor de vendas', 'acao': 'mover', 'destino': ''})
t('mover sem destino dá erro claro', r.status_code == 400 and 'mover' in r.json()['erro'], r.content)
ca = Client()
ca.force_login(adm)
r = ca.get('/users/manage/admissional/categorias/CARGO/')
t('ADMINISTRATIVO vê a lista, mas sem editar', r.status_code == 200 and r.json()['pode_editar'] is False)
r = ca.post('/users/manage/admissional/categorias/CARGO/renomear/', {'chave': 'consultor de vendas', 'nome': 'X'})
t('ADMINISTRATIVO não renomeia', r.status_code == 403)
cc = Client()
cc.force_login(comum)
t('PADRAO não vê', cc.get('/users/manage/admissional/categorias/CARGO/').status_code == 403)

r = c.get('/users/manage/users/create/')
html = r.content.decode()
t('criação: botões Editar/excluir (empresa e cargo) e o modal',
  r.status_code == 200 and html.count("abrirCategoriasCadastro('") == 2 and 'id="catCadModal"' in html)
r = c.get('/users/manage/users/pre-register/')
html = r.content.decode()
t('pré-cadastro: botões e modal', html.count("abrirCategoriasCadastro('") == 2 and 'id="catCadModal"' in html)
r = ca.get('/users/manage/users/pre-register/')
t('ADMINISTRATIVO não vê os botões', "abrirCategoriasCadastro('" not in r.content.decode())

print('\n— Clínicas e sugestão')
semear = __import__('admissional.migrations.0002_clinicas_iniciais', fromlist=['semear']).semear
semear(_apps, None)
semear(_apps, None)
t('migração semeia as 4 clínicas (sem duplicar)', ClinicaConveniada.objects.count() == 4
  and set(ClinicaConveniada.objects.values_list('cidade', flat=True)) == {'Serra', 'Vitória', 'Cariacica', 'Vila Velha'})
t('semeadas sem endereço (a preencher)', all(cl.incompleta for cl in ClinicaConveniada.objects.all()))
clin = list(ClinicaConveniada.objects.all())
por = {cl.cidade: cl for cl in clin}


class P:
    def __init__(self, city='', neighborhood='', sector=None):
        self.city, self.neighborhood, self.sector = city, neighborhood, sector


t('mesma cidade (com acento/UF diferente)', sugerir_clinica(P('VITORIA - ES'), clin)[0] == por['Vitória'])
t('Vila Velha', sugerir_clinica(P('vila velha'), clin)[0] == por['Vila Velha'])
t('vizinha: Viana → Cariacica', sugerir_clinica(P('Viana'), clin)[0] == por['Cariacica'])
t('vizinha: Guarapari → Vila Velha', sugerir_clinica(P('Guarapari'), clin)[0] == por['Vila Velha'])
t('fora da região: nenhuma', sugerir_clinica(P('Linhares'), clin)[0] is None)
por['Cariacica'].bairros_atendidos = 'Jardim Camburi, Goiabeiras'
por['Cariacica'].save()
t('bairro listado na clínica vence a cidade', sugerir_clinica(P('Vitória', 'Jardim Camburi'), clin)[0].cidade == 'Cariacica')
t('sem cidade: pela loja', sugerir_clinica(P('', '', loja), clin)[0] == por['Serra'])
por['Serra'].ativa = False
t('clínica desativada não é sugerida', sugerir_clinica(P('Serra'), clin)[0] is None)
por['Serra'].ativa = True

r = c.post('/users/manage/admissional/clinicas/', {'id': por['Serra'].pk, 'nome': 'Clínica Saúde Serra', 'cidade': 'Serra',
                                                   'endereco': 'Av. Central, 100 - Laranjeiras', 'telefone': '(27) 3333-0000',
                                                   'horario': 'Seg a sex, 7h às 11h', 'exames': 'ASO\nAudiometria',
                                                   'observacoes': 'Jejum de 4 horas.', 'ordem': '1', 'bairros_atendidos': ''})
por['Serra'].refresh_from_db()
t('editar clínica', r.status_code == 302 and por['Serra'].nome == 'Clínica Saúde Serra' and not por['Serra'].incompleta)
t('PADRAO não edita clínicas', cc.get('/users/manage/admissional/clinicas/').status_code == 302)

print('\n— Guia do exame admissional')
from datetime import date  # noqa: E402
novo = pessoa('zz_novo', first_name='Maria', last_name='da Silva Teste', cpf='12345678901', rg='1234567',
              rg_issuer='SSP/ES', birth_date=date(1999, 5, 4), job_title='Consultor de Vendas', sector=loja,
              branch_cnpj='39410478000125', empresa_contratacao='MASTERCEL COMÉRCIO LTDA', admission_date=date(2026, 12, 20),
              city='Serra', neighborhood='Laranjeiras', address='Rua A', address_number='10', state='ES', cep='29165-000',
              mother_name='Ana', sex='FEMININO', contract_type='CLT', pre_registration_status=User.PRE_REG_COMPLETED)
r = c.get(f'/users/manage/admissional/guia/{novo.pk}/')
t('guia só depois de aprovado', r.status_code == 302)
novo.pre_registration_status = User.PRE_REG_APPROVED
from django.utils import timezone  # noqa: E402
novo.pre_registration_reviewed_at = timezone.now()
novo.save()
r = c.get('/users/manage/users/pre-register/')
html = r.content.decode()
t('aprovado aparece no pré-cadastro com o botão da guia', f'/users/manage/admissional/guia/{novo.pk}/' in html and 'Guia de exame admissional' in html)
r = c.get(f'/users/manage/admissional/guia/{novo.pk}/')
html = r.content.decode()
t('formulário preenchido com o cadastro', r.status_code == 200 and '123.456.789-01' in html and '39.410.478/0001-25' in html
  and '04/05/1999' in html and '20/12/2026' in html and 'Consultor de Vendas' in html, r.status_code)
t('clínica sugerida pela cidade', 'Clínica Saúde Serra — Serra (sugerida)' in html)
d = dados_do_colaborador(novo)
d.update({'clinica_nome': 'Clínica Saúde Serra', 'clinica_endereco': 'Av. Central, 100', 'clinica_telefone': '(27) 3333-0000',
          'clinica_horario': '7h às 11h', 'tipo_exame': 'Admissional', 'exames': 'ASO\nAudiometria',
          'orientacoes': 'Jejum de 4 horas.', 'nome': 'Maria da Silva Teste (corrigido)'})
d['clinica'] = str(por['Serra'].pk)
r = c.post(f'/users/manage/admissional/guia/{novo.pk}/', {**d, 'data': '2026-12-15', 'hora': '07:30'})
g = GuiaExameAdmissional.objects.filter(colaborador=novo).first()
t('emitir registra a guia (quem, clínica, data)', r.status_code == 302 and g and g.emitida_por == chefe
  and g.clinica == por['Serra'] and str(g.data_comparecimento) == '2026-12-15' and g.hora_comparecimento.strftime('%H:%M') == '07:30')
t('dado corrigido vale só na guia', g.dados['nome'].endswith('(corrigido)') and User.objects.get(pk=novo.pk).first_name == 'Maria')
r = c.get(r['Location'])
t('PDF sai', r.status_code == 200 and r['Content-Type'] == 'application/pdf' and r.content[:4] == b'%PDF', r.status_code)
try:
    import pdfplumber
    with pdfplumber.open(_io.BytesIO(r.content)) as pdf:
        texto = '\n'.join(p.extract_text() or '' for p in pdf.pages)
    t('PDF tem 1 página', len(pdf.pages) == 1, len(pdf.pages))
    for trecho in ['GUIA DE ENCAMINHAMENTO PARA EXAME ADMISSIONAL', 'MASTERCEL COMÉRCIO LTDA', '39.410.478/0001-25',
                   '123.456.789-01', 'Maria da Silva Teste (corrigido)', 'Consultor de Vendas', 'EA ZZ SERRA',
                   '15/12/2026 às 07:30', 'Clínica Saúde Serra', 'Audiometria', 'Jejum de 4 horas.', g.numero]:
        t(f'PDF contém "{trecho}"', trecho in texto, texto[:300] if trecho == 'MASTERCEL COMÉRCIO LTDA' else '')
except ImportError:
    t('pdfplumber instalado para conferir o PDF', False)
r = c.post(f'/users/manage/admissional/guia/{novo.pk}/', {**d, 'data': '', 'hora': ''})
t('sem data não emite', r.status_code == 200 and 'Informe a data' in r.content.decode()
  and GuiaExameAdmissional.objects.filter(colaborador=novo).count() == 1)
t('PADRAO não abre a guia', cc.get(f'/users/manage/admissional/guia/{novo.pk}/').status_code == 302
  and cc.get(f'/users/manage/admissional/guia/pdf/{g.pk}/').status_code == 302)
perfil = f'/users/manage/users/{novo.pk}/profile/'
html = c.get(perfil).content.decode()
t('perfil: a guia é gerada ali mesmo (14/12/2026)', 'id="guiaAdmissional"' in html and 'id="guiaForm"' in html
  and f'action="/users/manage/admissional/guia/{novo.pk}/"' in html and '123.456.789-01' in html and '{#' not in html)
t('perfil: lista as guias emitidas', '1 emitida)' in html and f'/users/manage/admissional/guia/pdf/{g.pk}/' in html)
User.objects.filter(pk=novo.pk).update(pre_registration_status=User.PRE_REG_COMPLETED)
t('perfil: pré-cadastro sem aprovação não mostra a guia', 'id="guiaForm"' not in c.get(perfil).content.decode())
User.objects.filter(pk=novo.pk).update(pre_registration_status=User.PRE_REG_NONE)
t('cadastro feito direto na gestão também gera', 'id="guiaForm"' in c.get(perfil).content.decode()
  and c.get(f'/users/manage/admissional/guia/{novo.pk}/').status_code == 200)
User.objects.filter(pk=novo.pk).update(pre_registration_status=User.PRE_REG_APPROVED)
t('PADRAO não abre o perfil', cc.get(perfil).status_code == 302)
pdf_vazio = gerar_pdf({'nome': 'X'}, numero='2026-00001')
t('PDF com campos vazios não quebra', pdf_vazio[:4] == b'%PDF')

print('\n— Guia nos modelos Word do convênio (14/12/2026)')
import zipfile  # noqa: E402
from importlib import import_module  # noqa: E402
from django.apps import apps as _aplic  # noqa: E402
from lxml import etree  # noqa: E402
from admissional import guia_word  # noqa: E402
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
ClinicaConveniada.objects.all().delete()
import_module('admissional.migrations.0002_clinicas_iniciais').semear(_aplic, None)
ClinicaConveniada.objects.filter(cidade='Vitória').update(nome='Clínica do RH', telefone='1')
import_module('admissional.migrations.0004_dados_dos_modelos').preencher(_aplic, None)
por = {cl.cidade: cl for cl in ClinicaConveniada.objects.all()}
t('cada clínica ganha o seu modelo', {k: v.modelo for k, v in por.items()} == {
    'Serra': 'serra', 'Vitória': 'vitoria', 'Cariacica': 'cariacica', 'Vila Velha': 'vila_velha'})
t('a migração não troca o que o RH preencheu', por['Vitória'].nome == 'Clínica do RH' and por['Vitória'].telefone == '1'
  and 'Neves Armond' in por['Vitória'].endereco)


def documento(conteudo):
    with zipfile.ZipFile(_io.BytesIO(conteudo)) as z:
        return etree.fromstring(z.read('word/document.xml')), {i.filename: z.read(i.filename) for i in z.infolist()}


def textos(raiz):
    return [''.join(x.text or '' for x in p.iter(W + 't')) for p in raiz.iter(W + 'p')]


cheio = {'nome': 'Ana <Zz> & Filha', 'cargo': 'Consultora de vendas', 'rg': 'RG-77', 'cpf': '111.222.333-44', 'setor_guia': 'Comercial',
         'nascimento': '01/02/1990', 'responsavel': 'Beto Resp', 'resp_telefone': '27 1111-2222', 'resp_celular': '27 3333-4444',
         'emissao': '14/12/2026', 'data_br': '16/12/2026'}
for modelo, rotulo in guia_word.MODELOS:
    raiz, partes = documento(guia_word.gerar({**cheio, 'modelo': modelo}))
    orig, partes_orig = documento((guia_word.PASTA / f'{modelo}.docx').read_bytes())
    tudo = ' '.join(textos(raiz))
    quer = ['ANA <ZZ> & FILHA', 'CONSULTORA DE VENDAS', 'RG-77', '111.222.333-44', 'COMERCIAL', '01/02/1990', 'BETO RESP',
            '27 3333-4444', '14/12/2026', '16/12/2026'] + ([] if modelo == 'vitoria' else ['27 1111-2222'])
    t(f'{rotulo}: todos os campos preenchidos', all(q in tudo for q in quer) and '{{' not in tudo, [q for q in quer if q not in tudo])
    t(f'{rotulo}: só mudam os trechos em vermelho', len(list(raiz.iter())) == len(list(orig.iter())) and all(
        a.text == b.text or '{{' in (b.text or '') for a, b in zip(raiz.iter(), orig.iter()))
      and all(partes[n] == partes_orig[n] for n in partes_orig if n != 'word/document.xml'))
    cores = {x.getparent().find(f'{W}rPr/{W}color').get(W + 'val') for x in orig.iter(W + 't') if '{{' in (x.text or '')}
    t(f'{rotulo}: as marcas estão todas nos trechos vermelhos', cores <= {'EE0000', 'ED0000', 'FF0000'}, cores)
    dobro = [x for x in raiz.iter(W + 't') if 'ANA <ZZ>' in (x.text or '')]
    t(f'{rotulo}: as duas versões da caixa de texto têm o nome', len(dobro) == 2, len(dobro))
    raiz, _ = documento(guia_word.gerar({**cheio, 'modelo': modelo, 'nome': 'Maria Aparecida dos Santos Oliveira Cavalcanti'}))
    run = next(x.getparent() for x in raiz.iter(W + 't') if 'CAVALCANTI' in (x.text or ''))
    filhos = [etree.QName(x).localname for x in run.find(W + 'rPr')]
    t(f'{rotulo}: nome comprido diminui a fonte', 10 <= int(run.find(f'{W}rPr/{W}sz').get(W + 'val')) < 22
      and filhos.index('sz') > filhos.index('color'), filhos)
raiz, _ = documento(guia_word.gerar({'modelo': 'serra', 'nome': None, 'rg': 'a\x0bb'}))
t('campo vazio sai em branco e caractere estranho não quebra', '{{' not in ' '.join(textos(raiz)) and 'a b' in ' '.join(textos(raiz)))

novo.job_title, novo.phone = 'Consultor de Vendas', '27 90000-0000'
novo.save()
lj = Sector.objects.create(name='Loja ZZ Guia')
User.objects.filter(pk=novo.pk).update(sector=lj)
r = c.get(f'/users/manage/admissional/guia/{novo.pk}/')
html = r.content.decode()
t('tela: campos do modelo preenchidos pelo perfil', 'name="setor_guia" value="COMERCIAL"' in html and 'value="Chefe ZZ"' in html
  and f'value="{guia_word.CONTATO_DP}"' in html and 'data-so-word' in html)
t('tela: sem aviso de empresa quando é a Mastercel', 'modelo do convênio traz fixa' not in html)
User.objects.filter(pk=novo.pk).update(branch_cnpj='59.027.986/0001-36')
t('tela: avisa quando o cadastro é de outra empresa', 'modelo do convênio traz fixa' in
  c.get(f'/users/manage/admissional/guia/{novo.pk}/').content.decode())
envio = {'clinica': por['Serra'].pk, 'data': '2026-12-18', 'nome': 'Maria da Silva Teste', 'cargo': 'Consultor de Vendas',
         'rg': '1234567', 'cpf': '123.456.789-01', 'setor_guia': 'COMERCIAL', 'nascimento': '04/05/1999',
         'responsavel': 'Chefe ZZ', 'resp_telefone': '27 1', 'resp_celular': '27 2', 'emissao': '14/12/2026'}
r = c.post(f'/users/manage/admissional/guia/{novo.pk}/', envio)
g = GuiaExameAdmissional.objects.filter(colaborador=novo).first()
t('emitir pelo modelo registra a guia sem pedir os dados da clínica', r.status_code == 302 and g.dados['modelo'] == 'serra'
  and g.clinica_nome == por['Serra'].nome, r.status_code)
r = c.get(r['Location'])
t('baixa o Word com o nome dos modelos', r['Content-Type'] == guia_word.CONTENT_TYPE and
  'CONVENIO SERRA - GUIA DE ENCAMINHAMENTO - MARIA DA SILVA TESTE - REDE CONFIANCA.docx' in r['Content-Disposition'], r['Content-Disposition'])
raiz, _ = documento(r.content)
t('com a data de comparecimento e os dados da pessoa', '18/12/2026' in ' '.join(textos(raiz)) and 'MARIA DA SILVA TESTE' in ' '.join(textos(raiz)))
antiga = GuiaExameAdmissional.objects.filter(colaborador=novo).last()
t('guia antiga continua em PDF', c.get(f'/users/manage/admissional/guia/pdf/{antiga.pk}/')['Content-Type'] == 'application/pdf')
r = c.post(f'/users/manage/admissional/guia/{novo.pk}/', {**envio, 'clinica': '', 'clinica_nome': 'Outra Clínica'})
t('clínica digitada à mão continua saindo em PDF', c.get(r['Location'])['Content-Type'] == 'application/pdf')
c.post('/users/manage/admissional/clinicas/', {'id': por['Serra'].pk, 'nome': 'X', 'cidade': 'Serra', 'modelo': '../../x'})
t('modelo desconhecido não é aceito', ClinicaConveniada.objects.get(pk=por['Serra'].pk).modelo == '')

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
