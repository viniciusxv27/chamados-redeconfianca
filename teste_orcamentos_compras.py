"""Orçamentos de Compras (13/12/2026): lançar, grupo do WhatsApp, votos, resposta definitiva, observações,
prioridade, sininho e acessos. Banco SQLite descartável; o WhatsApp é um dublê (nada sai).
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-orc-compras-'))
(PASTA / 'zz_orc_compras_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-oc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-oc-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_orc_compras_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from decimal import Decimal  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

import core.evolution as evolution  # noqa: E402
from orcamentos_compras import servicos  # noqa: E402
from orcamentos_compras.models import AcessoCompras, ConfigCompras, Observacao, PedidoCompra, Voto  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
P = PedidoCompra
ok = fail = 0
ENVIADAS = []
evolution.enviar_texto = lambda destino, texto, **k: (ENVIADAS.append((destino, texto)) or (True, '{}'))


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


setor = Sector.objects.create(name='Compras ZZ')


def pessoa(login, hierarquia, nome='ZZ'):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=login, hierarchy=hierarquia, sector=setor)
    from django.test import Client
    c = Client()
    c.force_login(u)
    return u, c


superadmin, c_super = pessoa('zz.oc.super', 'SUPERADMIN', 'Vini')
gestor, c_gestor = pessoa('zz.oc.gestor', 'PADRAO', 'Gil')
diretor, c_dir = pessoa('zz.oc.diretor', 'ADMIN', 'Dora')
diretor2, c_dir2 = pessoa('zz.oc.diretor2', 'ADMIN', 'Davi')
curioso, c_cur = pessoa('zz.oc.curioso', 'ADMIN', 'Caio')


def menu(c):
    caches['local'].clear()
    return 'href="/orcamentos-compras/"' in c.get('/users/profile/', follow=True).content.decode()


print('Acessos')
t('SUPERADMIN vê o item no menu', menu(c_super))
t('quem não foi liberado não vê nem abre (404)', not menu(c_cur) and c_cur.get('/orcamentos-compras/').status_code == 404)
c_super.post('/orcamentos-compras/configuracoes/', {'acao': 'acesso', 'user': gestor.pk, 'papel': 'GESTOR'})
c_super.post('/orcamentos-compras/configuracoes/', {'acao': 'acesso', 'user': diretor.pk, 'papel': 'DIRETORIA'})
c_super.post('/orcamentos-compras/configuracoes/', {'acao': 'acesso', 'user': diretor2.pk, 'papel': 'DIRETORIA'})
t('SUPERADMIN escolhe gestor e diretoria', AcessoCompras.objects.filter(user=gestor, papel='GESTOR').exists()
  and AcessoCompras.objects.filter(user=diretor, papel='DIRETORIA').exists())
t('gestor e diretoria veem o menu', menu(c_gestor) and menu(c_dir))
t('só o SUPERADMIN abre as configurações', c_super.get('/orcamentos-compras/configuracoes/').status_code == 200
  and c_gestor.get('/orcamentos-compras/configuracoes/').status_code == 302)
t('diretoria não lança orçamento', c_dir.get('/orcamentos-compras/novo/').status_code == 302)

print('Grupo do WhatsApp')
r = c_super.post('/orcamentos-compras/configuracoes/', {'acao': 'grupo', 'grupo_digitado': '5527999@s.whatsapp.net'})
t('remoteJid que não é de grupo é recusado', not ConfigCompras.atual().grupo_jid)
c_super.post('/orcamentos-compras/configuracoes/', {'acao': 'grupo', 'grupo_digitado': '120363111222333@g.us',
                                                    'grupo_nome': 'Compras Rede'})
cfg = ConfigCompras.atual()
t('SUPERADMIN digita o remoteJid do grupo', cfg.grupo_jid == '120363111222333@g.us' and cfg.grupo_nome == 'Compras Rede')

print('Lançar')
r = c_gestor.post('/orcamentos-compras/novo/', {'titulo': 'Ar-condicionado Loja ZZ', 'prioridade': 'ALTA',
                                                'opcao-0-fornecedor': 'Frio Bom'})
t('orçamento sem preço é recusado', not P.objects.exists())
r = c_gestor.post('/orcamentos-compras/novo/', {
    'titulo': 'Ar-condicionado Loja ZZ', 'descricao': '12.000 BTUs', 'prioridade': 'ALTA', 'enviar_whatsapp': '1',
    'opcao-0-fornecedor': 'Frio Bom', 'opcao-0-avista': '2.500,00', 'opcao-0-parcelado': '2.800,00',
    'opcao-0-parcelas': '10', 'opcao-0-prazo': '7 dias',
    'opcao-1-fornecedor': 'Clima Já', 'opcao-1-avista': '2390', 'opcao-1-prazo': '15 dias',
    'opcao-1-arquivo': SimpleUploadedFile('orcamento.pdf', b'%PDF zz'),
    'opcao-2-fornecedor': 'Gelo & Cia', 'opcao-2-parcelado': '2.700,50', 'opcao-2-parcelas': '3'})
pedido = P.objects.first()
t('pedido lançado com 3 orçamentos', r.status_code == 302 and pedido and pedido.opcoes.count() == 3)
o1, o2, o3 = list(pedido.opcoes.all())
t('valores lidos (vírgula, ponto e sem casas)', o1.valor_avista == Decimal('2500.00') and o1.valor_parcelado == Decimal('2800.00')
  and o2.valor_avista == Decimal('2390.00') and o3.valor_parcelado == Decimal('2700.50') and o3.valor_avista is None)
t('parcela calculada', o1.valor_parcela == Decimal('280.00'))
t('arquivo do orçamento guardado', bool(o2.arquivo))
t('foi para o grupo do WhatsApp', len(ENVIADAS) == 1 and ENVIADAS[0][0] == '120363111222333@g.us')
msg = ENVIADAS[0][1] if ENVIADAS else ''
t('mensagem com item, prioridade, preços, parcelas, prazo e link',
  'Ar-condicionado Loja ZZ' in msg and 'Alta' in msg and 'R$ 2.500,00' in msg and '10x de R$ 280,00' in msg
  and '7 dias' in msg and f'/orcamentos-compras/{pedido.pk}/' in msg, msg)
pedido.refresh_from_db()
t('pedido anota o envio', pedido.envios == 1 and pedido.enviado_em and not pedido.envio_erro)
html = c_dir.get(f'/orcamentos-compras/{pedido.pk}/').content.decode()
t('detalhe destaca o menor preço', 'Menor preço' in html and 'Clima Já' in html)

print('Vários anexos (14/12/2026)')
DOIS = [SimpleUploadedFile('proposta.pdf', b'%PDF a'), SimpleUploadedFile('tabela.xlsx', b'PK b'), SimpleUploadedFile('foto.jpg', b'c')]
antes_env = len(ENVIADAS)
r = c_gestor.post('/orcamentos-compras/novo/', {
    'titulo': 'Cadeiras ZZ', 'prioridade': 'MEDIA', 'opcao-0-fornecedor': 'Senta Bem', 'opcao-0-avista': '900',
    'opcao-0-arquivo': DOIS, 'opcao-1-fornecedor': 'Outra', 'opcao-1-avista': '950'})
pa = P.objects.filter(titulo='Cadeiras ZZ').first()
op = pa.opcoes.first() if pa else None
t('um orçamento guarda os três anexos', op and op.arquivo and op.anexos.count() == 2 and len(op.lista_anexos) == 3, r.status_code)
html = c_dir.get(f'/orcamentos-compras/{pa.pk}/').content.decode()
t('o detalhe mostra todos', 'data-anexos="3"' in html and 'tabela.xlsx' in html and 'foto.jpg' in html)
n = P.objects.count()
r = c_gestor.post('/orcamentos-compras/novo/', {'titulo': 'Ruim ZZ', 'prioridade': 'MEDIA', 'opcao-0-fornecedor': 'X',
    'opcao-0-avista': '9', 'opcao-0-arquivo': [SimpleUploadedFile('ok.pdf', b'a'), SimpleUploadedFile('virus.exe', b'b')]})
t('tipo de arquivo fora da lista é recusado, sem gravar nada', P.objects.count() == n and 'virus.exe' in r.content.decode())
r = c_gestor.post('/orcamentos-compras/novo/', {'titulo': 'Ruim ZZ', 'prioridade': 'MEDIA', 'opcao-0-fornecedor': 'X',
    'opcao-0-avista': '9', 'opcao-0-arquivo': [SimpleUploadedFile(f'a{i}.pdf', b'a') for i in range(servicos.MAX_ANEXOS + 1)]})
t('acima do limite é recusado', P.objects.count() == n and 'no máximo 10 anexos' in r.content.decode())
h = c_gestor.get('/orcamentos-compras/novo/').content.decode()
t('o campo aceita vários arquivos', 'name="opcao-0-arquivo" multiple' in h)
pa.delete()
del ENVIADAS[antes_env:]

print('Sininho')
c_gestor.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'reenviar'})
pedido.refresh_from_db()
t('sininho reenvia como lembrete', len(ENVIADAS) == 2 and 'Lembrete' in ENVIADAS[1][1] and pedido.envios == 2)
c_dir.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'reenviar'})
t('diretoria não reenvia', len(ENVIADAS) == 2)

print('Prioridade e observações')
c_gestor.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'prioridade', 'prioridade': 'URGENTE'})
pedido.refresh_from_db()
t('gestor muda a prioridade (fica no histórico)', pedido.prioridade == 'URGENTE'
  and Observacao.objects.filter(pedido=pedido, texto__contains='Alta → Urgente').exists())
c_dir.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'observar', 'texto': 'Tem garantia de quanto tempo?'})
c_gestor.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'observar', 'texto': '1 ano nos dois.'})
t('diretoria e gestor comentam', Observacao.objects.filter(pedido=pedido, sistema=False).count() == 2)

print('Votos e resposta definitiva')
c_dir.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'votar', 'resposta': 'APROVADO'})
t('aprovar sem escolher o orçamento é recusado', not Voto.objects.exists())
c_dir.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'votar', 'resposta': 'APROVADO', 'opcao': o2.pk})
c_dir2.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'votar', 'resposta': 'PARALISADO'})
c_dir2.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'votar', 'resposta': 'APROVADO', 'opcao': o2.pk})
pedido.refresh_from_db()
t('um voto por pessoa (votar de novo troca)', Voto.objects.filter(pedido=pedido).count() == 2
  and servicos.placar(pedido)['APROVADO'] == 2)
t('voto não fecha o orçamento', pedido.status == P.PENDENTE)
c_gestor.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'decidir', 'resposta': 'APROVADO', 'opcao': o2.pk})
pedido.refresh_from_db()
t('gestor não dá a resposta definitiva', pedido.status == P.PENDENTE)
lista = c_gestor.get('/orcamentos-compras/?aba=pendentes').content.decode()
t('pendente aparece na aba "Aguardando resposta" com o sininho', f'/orcamentos-compras/{pedido.pk}/' in lista
  and 'fa-bell' in lista)
c_dir.post(f'/orcamentos-compras/{pedido.pk}/acao/', {'acao': 'decidir', 'resposta': 'APROVADO', 'opcao': o2.pk,
                                                      'comentario': 'Pode comprar.'})
pedido.refresh_from_db()
t('diretoria aprova escolhendo o orçamento', pedido.status == P.APROVADO and pedido.opcao_aprovada_id == o2.pk
  and pedido.decidido_por_id == diretor.pk)
t('o grupo é avisado da resposta', len(ENVIADAS) == 3 and 'Aprovado' in ENVIADAS[2][1] and 'Clima Já' in ENVIADAS[2][1])
t('sai dos pendentes e vai para Aprovados', f'/orcamentos-compras/{pedido.pk}/' not in
  c_gestor.get('/orcamentos-compras/?aba=pendentes').content.decode()
  and f'/orcamentos-compras/{pedido.pk}/' in c_gestor.get('/orcamentos-compras/?aba=aprovados').content.decode())
t('histórico completo mostra tudo', f'/orcamentos-compras/{pedido.pk}/' in
  c_dir.get('/orcamentos-compras/?aba=todos').content.decode())

print('Paralisar e reabrir')
r = c_gestor.post('/orcamentos-compras/novo/', {'titulo': 'Cadeiras', 'prioridade': 'BAIXA', 'enviar_whatsapp': '0',
                                                'opcao-0-fornecedor': 'Móveis X', 'opcao-0-avista': '900'})
segundo = P.objects.get(titulo='Cadeiras')
t('lançar sem mandar para o WhatsApp', len(ENVIADAS) == 3 and segundo.envios == 0)
c_super.post(f'/orcamentos-compras/{segundo.pk}/acao/', {'acao': 'decidir', 'resposta': 'PARALISADO'})
segundo.refresh_from_db()
t('SUPERADMIN paralisa', segundo.status == P.PARALISADO)
c_super.post(f'/orcamentos-compras/{segundo.pk}/acao/', {'acao': 'reabrir'})
segundo.refresh_from_db()
t('reabre para aguardando', segundo.status == P.PENDENTE)
c_super.post(f'/orcamentos-compras/{segundo.pk}/acao/', {'acao': 'decidir', 'resposta': 'APROVADO'})
segundo.refresh_from_db()
t('com um orçamento só, aprovar escolhe ele', segundo.status == P.APROVADO and segundo.opcao_aprovada is not None)

print('Sem grupo')
ConfigCompras.objects.update(grupo_jid='')
r = c_gestor.post('/orcamentos-compras/novo/', {'titulo': 'Toner', 'opcao-0-fornecedor': 'Print', 'opcao-0-avista': '80'})
toner = P.objects.get(titulo='Toner')
t('sem grupo: fica no portal e anota o motivo', toner.envio_erro.startswith('Nenhum grupo') and len(ENVIADAS) == 5, (toner.envio_erro, len(ENVIADAS)))
t('a lista avisa que falta escolher o grupo', 'Nenhum grupo do WhatsApp escolhido' in
  c_super.get('/orcamentos-compras/').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
