"""Formulário padronizado de abertura de chamado (13/12/2026): modelos de texto das categorias viram campos,
validação no servidor (obrigatórios, CPF/CNPJ, valor, data, opção, arquivo, "obrigatório só quando"), descrição
montada pelos campos (lida pelo Importar Conta a Pagar), modelo antigo, categoria sem formulário, Advertências,
editor do formulário e a API do app. Banco SQLite descartável; nada sai (avisos desligados).
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-formchamado-'))
(PASTA / 'zz_formchamado_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fch'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fch-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_formchamado_settings'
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

import json  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import Client  # noqa: E402

from advertencias import servicos as adv_servicos  # noqa: E402
from advertencias.models import Advertencia  # noqa: E402
from tickets import conta_pagar, formularios  # noqa: E402
from tickets.models import (CampoFormulario, Category, RespostaFormulario, Ticket,  # noqa: E402
                            TicketAttachment)
from users.models import Sector  # noqa: E402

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


print('Validação de CPF/CNPJ')
t('CPF válido', formularios.cpf_valido('529.982.247-25'))
t('CPF com dígito errado', not formularios.cpf_valido('529.982.247-24'))
t('CPF repetido', not formularios.cpf_valido('111.111.111-11'))
t('CNPJ válido', formularios.cnpj_valido('11.222.333/0001-81'))
t('CNPJ com dígito errado', not formularios.cnpj_valido('11.222.333/0001-80'))
t('CNPJ alfanumérico (exemplo da Receita) válido', formularios.cnpj_valido('12.ABC.345/01DE-35'))
t('CNPJ alfanumérico com dígito errado', not formularios.cnpj_valido('12.ABC.345/01DE-34'))
t('documento formatado', formularios.documento_formatado('11222333000181') == ('11.222.333/0001-81', '11222333000181'))
t('valor em reais', formularios.valor_em_reais('R$ 1.234,56') == formularios.Decimal('1234.56')
  and formularios.valor_em_reais('35,5') == formularios.Decimal('35.50'))

# Setores e categorias com os nomes (e os modelos de texto) de produção
fin = Sector.objects.create(name='Financeiro')
dp = Sector.objects.create(name='Departamento Pessoal ')
rh = Sector.objects.create(name='RH')
ti = Sector.objects.create(name='TI')
loja = Sector.objects.create(name='Loja ZZ Glória')
cp = Category.objects.create(sector=fin, name='Contas a Pagar', default_description=(
    'DESCRIÇÃO DETALHADA DO PAGAMENTO: \r\n\r\nVENCIMENTO DO PAGAMENTO: \r\nFORMA DE PAGAMENTO: \r\nCHAVE PIX: \r\n'
    'VALOR: \r\nDANFE OU NF-SERVIÇO:     (   ) SIM   (   ) NÃO\r\nQUEM VAI RECEBER O PAGAMENTO:  \r\nCNPJ / CPF: \r\n'
    'EMPRESA:   (   ) MASTERCEL SERVIÇOS  (   ) REDE CONFIANÇA  (   ) ANELLAS (   ) ESSENCIAL\r\nFILIAL:  \r\nRATEIO:'))
desl = Category.objects.create(sector=dp, name='Rotinas Trabalhistas - Solicitação de Desligamento', default_description=(
    'Procedimento administrativo e jurídico para o encerramento do contrato.\r\n\r\nDados para Início do Processo '
    'Rescisório:\r\nNome completo do colaborador:\r\nLoja ou Centro de Custo:\r\nGestor imediato:\r\n'
    'Motivo do desligamento (Sem Justa Causa, Pedido de Demissão):\r\nData do último dia trabalhado (Dia/Mês/Ano):\r\n'
    'Status do aviso prévio (Trabalhado, Indenizado ou Dispensado):'))
cracha = Category.objects.create(sector=rh, name='Crachá/Cordinha', default_description='Crachá/Cordinha (Novo ou '
                                 'Substituição): \r\nSolicitação: \r\nOBS: Prezado, favor anexar a foto junto ao chamado.')
disciplinar = Category.objects.create(sector=dp, name='Relações Trabalhistas - Aplicação de Medidas Disciplinares',
                                      default_description='<p>Tipo de medida solicitada (Advertência Escrita ou '
                                                          'Suspensão Disciplinar):</p>')
livre = Category.objects.create(sector=ti, name='Suporte', default_description='<p>Descreva o problema</p>')
adv_servicos.esquecer_categorias()

print('Modelos de texto -> formulários')
feitas = formularios.aplicar_modelos(Category, CampoFormulario)
nomes = {c.name for c, _n in feitas}
t('Contas a Pagar, Desligamento e Crachá viraram formulário', {cp.name, desl.name, cracha.name} <= nomes, nomes)
t('Medidas Disciplinares e categoria sem modelo ficam no texto livre',
  disciplinar.name not in nomes and livre.name not in nomes)
cp.refresh_from_db()
doc = CampoFormulario.objects.get(categoria=cp, chave='cnpj_cpf')
t('CNPJ / CPF obrigatório e validado', cp.usar_formulario and doc.obrigatorio and doc.tipo == 'cpf_cnpj')
t('CHAVE PIX obrigatória só no PIX', CampoFormulario.objects.get(categoria=cp, chave='chave_pix').obrigatorio_quando
  == 'forma_de_pagamento=PIX')
t('aplicar de novo não duplica', formularios.aplicar_modelos(Category, CampoFormulario) == []
  and CampoFormulario.objects.filter(categoria=cp).count() == 11)
desl.refresh_from_db()
t('orientações = texto sem as linhas dos campos', desl.orientacoes_formulario.startswith('Procedimento')
  and 'Gestor imediato' not in desl.orientacoes_formulario and 'Dados para' not in desl.orientacoes_formulario,
  repr(desl.orientacoes_formulario))
# Mesmo se alguém ligar um formulário na categoria disciplinar, ela segue com o bloco próprio
CampoFormulario.objects.create(categoria=disciplinar, rotulo='Teste', chave='teste', tipo='texto', obrigatorio=True)
Category.objects.filter(pk=disciplinar.pk).update(usar_formulario=True)
disciplinar.refresh_from_db()
t('categoria disciplinar nunca mostra formulário', formularios.campos_da_categoria(disciplinar) == [])

def pessoa(login, hierarquia, setor=loja):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZ', last_name=login, hierarchy=hierarquia, sector=setor)
    c = Client()
    c.force_login(u)
    return u, c


gerente, c_ger = pessoa('zz.fch.gerente', 'PADRAO')
admin, c_admin = pessoa('zz.fch.admin', 'ADMIN', setor=fin)
gysella, _ = pessoa('zz.fch.gysella', 'PADRAO')

print('Tela e API de categorias')
j = c_ger.get('/tickets/api/categories-by-sector/', {'sector_id': fin.pk}).json()
f_cp = next(c for c in j['categories'] if c['id'] == cp.pk)['formulario']
t('API traz o formulário da categoria', f_cp and any(c['chave'] == 'cnpj_cpf' and c['obrigatorio'] for c in f_cp['campos'])
  and f_cp['permitir_modelo_antigo'] is True)
j = c_ger.get('/tickets/api/categories-by-sector/', {'sector_id': ti.pk}).json()
t('categoria sem formulário: formulario = None', j['categories'][0]['formulario'] is None)
html = c_ger.get('/tickets/create/').content.decode()
t('tela de abertura tem o formulário e o bloco de advertência', 'id="formulario-categoria"' in html
  and 'id="adv-bloco"' in html and 'if (window.advAtualizar) window.advAtualizar();' in html)

BASE_CP = {'title': 'Pagar fornecedor ZZ', 'sector': fin.pk, 'category': cp.pk, 'priority': 'MEDIA',
           'solution_time_hours': '24', 'modo_formulario': '1', 'description': ''}
RESP_CP = {'campo_descricao_detalhada_do_pagamento': 'Manutenção do ar da loja', 'campo_vencimento_do_pagamento': '2026-12-20',
           'campo_forma_de_pagamento': 'BOLETO', 'campo_valor': '1.234,56', 'campo_danfe_ou_nf_servico': 'SIM',
           'campo_quem_vai_receber_o_pagamento': 'Frio Bom Ltda', 'campo_cnpj_cpf': '11222333000181',
           'campo_empresa': 'REDE CONFIANÇA', 'campo_filial': 'Loja ZZ Glória'}

print('Envio pelo formulário')
antes = Ticket.objects.count()
r = c_ger.post('/tickets/create/', {**BASE_CP, **{k: v for k, v in RESP_CP.items() if k != 'campo_cnpj_cpf'}})
html = r.content.decode()
t('sem o CNPJ/CPF obrigatório: não abre e mostra o erro', Ticket.objects.count() == antes and r.status_code == 200
  and 'Preencha \\"CNPJ / CPF\\"' in html, html[html.find('chamado-preenchido'):][:300])
t('a tela volta com o que foi preenchido', 'Frio Bom Ltda' in html and '"retorno": true' in html)
r = c_ger.post('/tickets/create/', {**BASE_CP, **RESP_CP, 'campo_cnpj_cpf': '11.222.333/0001-80'},
               HTTP_X_ABERTURA_CHAMADO='fetch')
t('CNPJ inválido: 400 em JSON no envio com anexos', r.status_code == 400 and Ticket.objects.count() == antes
  and 'CNPJ inválido' in r.json()['erros'].get('cnpj_cpf', ''), r.content[:300])
r = c_ger.post('/tickets/create/', {**BASE_CP, **RESP_CP, 'campo_forma_de_pagamento': 'PIX'})
t('PIX sem chave: CHAVE PIX vira obrigatória', Ticket.objects.count() == antes and 'CHAVE PIX' in r.content.decode())
r = c_ger.post('/tickets/create/', {**BASE_CP, **RESP_CP, 'campo_valor': 'abc'})
t('valor inválido recusado', Ticket.objects.count() == antes and 'valor em reais' in r.content.decode())
r = c_ger.post('/tickets/create/', {**BASE_CP, **RESP_CP, 'description': '<p>Urgente, loja sem ar</p>'})
tk = Ticket.objects.filter(title='Pagar fornecedor ZZ').first()
t('formulário certo: chamado aberto', r.status_code == 302 and tk is not None, r.status_code)
if tk:
    d = tk.description
    t('descrição montada com os rótulos do modelo', '<strong>CNPJ / CPF:</strong> 11.222.333/0001-81' in d
      and '<strong>VALOR:</strong> R$ 1.234,56' in d and '<strong>VENCIMENTO DO PAGAMENTO:</strong> 20/12/2026' in d, d)
    t('opções no estilo ( X )', '( X ) SIM   (   ) NÃO' in d and '( X ) REDE CONFIANÇA' in d)
    t('informações adicionais no fim', d.rstrip().endswith('<p>Urgente, loja sem ar</p>') and 'Informações adicionais' in d)
    t('campo opcional vazio fica de fora', 'RATEIO' not in d and 'CHAVE PIX' not in d)
    resp = {r_.chave: r_ for r_ in RespostaFormulario.objects.filter(ticket=tk)}
    t('respostas estruturadas gravadas', len(resp) == 9 and resp['cnpj_cpf'].valor_normalizado == '11222333000181'
      and resp['valor'].valor_normalizado == '1234.56' and resp['vencimento_do_pagamento'].valor_normalizado == '2026-12-20')
    lido = conta_pagar.extrair(tk)['campos']
    t('Importar Conta a Pagar continua lendo o chamado', lido['pessoa_documento'] == '11222333000181'
      and lido['valor'] == '1234,56' and lido['vencimento'] == '2026-12-20' and lido['forma'] == 'BOLETO'
      and lido['pessoa_nome'] == 'Frio Bom Ltda', lido)
    t('detalhe do chamado abre', c_admin.get(f'/tickets/{tk.pk}/').status_code == 200)

print('Arquivo e condicional')
BASE_CR = {'title': 'Crachá novo ZZ', 'sector': rh.pk, 'category': cracha.pk, 'priority': 'MEDIA',
           'solution_time_hours': '24', 'modo_formulario': '1', 'description': '',
           'campo_cracha_cordinha': 'Novo', 'campo_solicitacao': 'Colaborador novo na loja'}
r = c_ger.post('/tickets/create/', BASE_CR)
t('foto obrigatória: sem arquivo não abre', not Ticket.objects.filter(title='Crachá novo ZZ').exists()
  and 'Anexe o arquivo' in r.content.decode())
r = c_ger.post('/tickets/create/', {**BASE_CR, 'campo_foto': SimpleUploadedFile('foto.jpg', b'\xff\xd8zz', 'image/jpeg')})
tk_cr = Ticket.objects.filter(title='Crachá novo ZZ').first()
resp_foto = RespostaFormulario.objects.filter(ticket=tk_cr, chave='foto').first() if tk_cr else None
t('com a foto: abre, vira anexo e a resposta aponta para ele', r.status_code == 302 and resp_foto
  and resp_foto.anexo_id and TicketAttachment.objects.filter(ticket=tk_cr, original_filename='foto.jpg').exists())
BASE_DS = {'title': 'Desligamento ZZ', 'sector': dp.pk, 'category': desl.pk, 'priority': 'MEDIA',
           'solution_time_hours': '24', 'modo_formulario': '1', 'description': '',
           'campo_nome_completo_do_colaborador': 'Fulano ZZ', 'campo_loja_ou_centro_de_custo': 'Loja ZZ',
           'campo_gestor_imediato': 'Gerente ZZ', 'campo_motivo_do_desligamento': 'Pedido de Demissão',
           'campo_data_do_ultimo_dia_trabalhado': '12/12/2026', 'campo_status_do_aviso_previo': 'Trabalhado'}
r = c_ger.post('/tickets/create/', BASE_DS)
t('pedido de demissão sem a carta: não abre', not Ticket.objects.filter(title='Desligamento ZZ').exists())
r = c_ger.post('/tickets/create/', {**BASE_DS, 'campo_motivo_do_desligamento': 'Sem Justa Causa'})
t('sem justa causa: carta dispensada, abre', r.status_code == 302 and Ticket.objects.filter(title='Desligamento ZZ').exists())
r = c_ger.post('/tickets/create/', {**BASE_DS, 'title': 'Desligamento ZZ 2', 'campo_motivo_do_desligamento': 'Outro'})
t('opção fora da lista recusada', not Ticket.objects.filter(title='Desligamento ZZ 2').exists()
  and 'Escolha uma das opções' in r.content.decode())

print('Modelo antigo e categoria sem formulário')
r = c_ger.post('/tickets/create/', {'title': 'Pagar no texto livre ZZ', 'sector': fin.pk, 'category': cp.pk,
                                    'priority': 'MEDIA', 'solution_time_hours': '24',
                                    'description': '<p>VALOR: 10,00</p>'})
tk_antigo = Ticket.objects.filter(title='Pagar no texto livre ZZ').first()
t('modelo antigo (texto livre) ainda abre', r.status_code == 302 and tk_antigo
  and tk_antigo.description == '<p>VALOR: 10,00</p>' and not tk_antigo.respostas_formulario.exists())
Category.objects.filter(pk=cp.pk).update(permitir_modelo_antigo=False)
r = c_ger.post('/tickets/create/', {'title': 'Pagar proibido ZZ', 'sector': fin.pk, 'category': cp.pk,
                                    'priority': 'MEDIA', 'solution_time_hours': '24',
                                    'description': '<p>VALOR: 10,00</p>'})
t('com o modelo antigo desligado, exige o formulário', not Ticket.objects.filter(title='Pagar proibido ZZ').exists())
Category.objects.filter(pk=cp.pk).update(permitir_modelo_antigo=True)
r = c_ger.post('/tickets/create/', {'title': 'Sem texto ZZ', 'sector': ti.pk, 'category': livre.pk,
                                    'priority': 'MEDIA', 'solution_time_hours': '24', 'description': ''})
t('categoria sem formulário: mensagem continua obrigatória', not Ticket.objects.filter(title='Sem texto ZZ').exists()
  and 'O campo Mensagem é obrigatório' in r.content.decode())
r = c_ger.post('/tickets/create/', {'title': 'Impressora ZZ', 'sector': ti.pk, 'category': livre.pk,
                                    'priority': 'MEDIA', 'solution_time_hours': '24', 'description': '<p>quebrou</p>',
                                    'modo_formulario': '1'})
t('categoria sem formulário: abre no texto livre', r.status_code == 302
  and Ticket.objects.get(title='Impressora ZZ').description == '<p>quebrou</p>')

print('Advertências continuam')
r = c_ger.post('/tickets/create/', {
    'title': 'Advertência ZZ', 'description': '<p>Não lançou chip.</p>', 'sector': dp.pk,
    'category': disciplinar.pk, 'priority': 'MEDIA', 'solution_time_hours': '24', 'adv_medida': 'ADVERTENCIA',
    'adv_colaborador': gysella.pk, 'adv_motivo': 'NORMA', 'adv_data_prevista': '2026-12-10',
    'adv_data_ocorrencia': '2026-12-03'})
adv_tk = Ticket.objects.filter(title='Advertência ZZ').first()
t('chamado disciplinar abre e vira advertência (sem formulário duplicado)', r.status_code == 302 and adv_tk
  and Advertencia.objects.filter(ticket=adv_tk, colaborador=gysella).exists()
  and not adv_tk.respostas_formulario.exists())

print('Editor do formulário')
t('quem não administra categorias não entra', c_ger.get(f'/tickets/admin/categorias/{cp.pk}/formulario/').status_code == 302)
r = c_admin.get(f'/tickets/admin/categorias/{livre.pk}/formulario/')
t('editor abre para quem administra', r.status_code == 200 and 'form-estado' in r.content.decode())
dados = {'campos': [
    {'id': None, 'ref': 'novo-1', 'rotulo': 'Patrimônio', 'tipo': 'texto', 'obrigatorio': True, 'ajuda': 'Etiqueta'},
    {'id': None, 'ref': 'novo-2', 'rotulo': 'Tipo de problema', 'tipo': 'selecao', 'obrigatorio': True,
     'opcoes': ['Hardware', 'Software']},
    {'id': None, 'ref': 'novo-3', 'rotulo': 'Print do erro', 'tipo': 'arquivo', 'obrigatorio': False,
     'quando_ref': 'novo-2', 'quando_valores': 'Software'},
]}
r = c_admin.post(f'/tickets/admin/categorias/{livre.pk}/formulario/', {
    'dados': json.dumps(dados), 'usar_formulario': 'on', 'permitir_modelo_antigo': 'on',
    'orientacoes_formulario': 'Informe o patrimônio.'})
livre.refresh_from_db()
campos = list(livre.campos_formulario.order_by('ordem'))
t('editor grava campos, ordem e condicional', r.status_code == 302 and livre.usar_formulario
  and [c.chave for c in campos] == ['patrimonio', 'tipo_de_problema', 'print_do_erro']
  and campos[2].obrigatorio_quando == 'tipo_de_problema=Software' and campos[1].lista_opcoes == ['Hardware', 'Software'],
  [(c.chave, c.obrigatorio_quando) for c in campos])
r = c_admin.post(f'/tickets/admin/categorias/{livre.pk}/formulario/', {
    'dados': json.dumps({'campos': [{'id': None, 'ref': 'x', 'rotulo': 'Sem opções', 'tipo': 'selecao'}]}),
    'usar_formulario': 'on'})
t('seleção sem opção é recusada (nada muda)', livre.campos_formulario.count() == 3)
# campo com resposta não é apagado: sai do formulário
r = c_ger.post('/tickets/create/', {'title': 'Com patrimônio ZZ', 'sector': ti.pk, 'category': livre.pk,
                                    'priority': 'MEDIA', 'solution_time_hours': '24', 'modo_formulario': '1',
                                    'description': '', 'campo_patrimonio': 'PAT-1', 'campo_tipo_de_problema': 'Hardware'})
t('chamado pelo formulário criado no editor', r.status_code == 302 and Ticket.objects.filter(title='Com patrimônio ZZ').exists())
so_tipo = [dict(id=campos[1].pk, ref=str(campos[1].pk), rotulo='Tipo de problema', tipo='selecao', obrigatorio=True,
                opcoes=['Hardware', 'Software'])]
c_admin.post(f'/tickets/admin/categorias/{livre.pk}/formulario/', {'dados': json.dumps({'campos': so_tipo}),
                                                                   'usar_formulario': 'on'})
pat = CampoFormulario.objects.filter(categoria=livre, chave='patrimonio').first()
t('removido com resposta: fica inativo; sem resposta: apagado', pat and not pat.ativo
  and not CampoFormulario.objects.filter(categoria=livre, chave='print_do_erro').exists()
  and RespostaFormulario.objects.filter(campo=pat).exists())
livre.refresh_from_db()
t('modelo antigo desmarcado no editor', not livre.permitir_modelo_antigo)
t('lista de categorias tem o botão do formulário', f'/tickets/admin/categorias/{cp.pk}/formulario/'
  in c_admin.get('/users/manage/categories/').content.decode())

print('API do app')
r = Client().post('/api/mobile/v1/auth/login/', {'email': gerente.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                  content_type='application/json')
app = Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")
j = app.get('/api/mobile/v1/chamados/categorias/', {'setor': fin.pk}).json()
t('categorias do app trazem o formulário', any(c.get('formulario') for c in j), str(j)[:200])
r = app.post('/api/mobile/v1/chamados/', {'titulo': 'App ZZ texto', 'descricao': 'Pagar a conta de luz',
                                          'setor': fin.pk, 'categoria': cp.pk, 'prioridade': 'MEDIA'})
t('app sem campos: continua no texto livre', r.status_code == 201, r.content[:300])
campos_app = {k[6:]: v for k, v in RESP_CP.items()}
r = app.post('/api/mobile/v1/chamados/', {'titulo': 'App ZZ form', 'descricao': '', 'setor': fin.pk,
                                          'categoria': cp.pk, 'prioridade': 'MEDIA',
                                          'campos': json.dumps({**campos_app, 'cnpj_cpf': '123'})})
t('app com CNPJ inválido: 400 no campo', r.status_code == 400 and 'campo_cnpj_cpf' in r.json().get('campos', {}),
  r.content[:300])
r = app.post('/api/mobile/v1/chamados/', {'titulo': 'App ZZ form', 'descricao': 'pelo app', 'setor': fin.pk,
                                          'categoria': cp.pk, 'prioridade': 'MEDIA', 'campos': json.dumps(campos_app)})
tk_app = Ticket.objects.filter(title='App ZZ form').first()
t('app com campos: abre com a descrição do formulário', r.status_code == 201 and tk_app
  and 'CNPJ / CPF:</strong> 11.222.333/0001-81' in tk_app.description
  and tk_app.respostas_formulario.count() == 9, r.content[:300])

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
