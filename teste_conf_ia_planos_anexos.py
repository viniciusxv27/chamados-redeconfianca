"""Conf.IA (/assistente/): nome novo, anexo na janela flutuante, PDF no acervo pelas configurações e preço dos planos.

22/12/2026. Pedido: "Adicionar aquele campo para colocar anexo e nas configurações da Confi.IA, adicionar um campo onde
eu posso inserir informações no acervo em pdf. Também, colocar para ele ler as informações de preço dos planos de forma
separada do sistema de vendas e trazer em perguntas como por exemplo 'Quanto custa a móvel do vivo total ultra?'" e
"Alterar o nome da IA para Conf.IA".

Cobre: a ferramenta planos_precos (móvel, fibra e total separados, para quem não tem acesso a Vendas; empresas à parte;
seguro e SVA; plano desativado ou fora do portfólio não entra; parecidos quando não acha); o texto do sistema; os anexos
da janela (ids, dono, só anexo, continuar sobre o mesmo arquivo, Claude fora do ar); o PDF pelas configurações (todos ou
só gestão, comissionamento sempre fechado, só SUPERADMIN); o nome nas telas. Banco e arquivos descartáveis; o Claude é
dublê; nada sai para a internet.
Rodar: venv/bin/python -u teste_conf_ia_planos_anexos.py
"""
import io
import json
import os
import pathlib
import sys
import tempfile
import types
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-conf-ia-'))
(PASTA / 'zz_conf_ia_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cfi'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cfi-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_conf_ia_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
sys.modules.setdefault('anthropic', types.SimpleNamespace(Anthropic=mock.MagicMock()))
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402

from assistente import claude_client, ferramentas  # noqa: E402
from assistente.models import AnexoAssistente, AssistenteMensagem  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from assistente import colaborador, conhecimento as con, ferramentas_planos as fp  # noqa: E402
from assistente.models import ChaveClaudeEmpresa, FonteConhecimento  # noqa: E402
from users.models import Sector, User  # noqa: E402
from vendas.models import AcessoVendas, Plano, PlanoForaPortfolio, ServicoAdicional  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


loja = Sector.objects.create(name='Loja ZZ')


def gente(login, **k):
    return User.objects.create_user(username=f'zz.ci.{login}', email=f'zz.ci.{login}@exemplo-teste.local', password='x',
                                    first_name='ZZ', last_name=login.title(), sector=loja, **k)


chefe = gente('chefe', hierarchy='SUPERADMIN')
cons = gente('cons', hierarchy='PADRAO', job_title='CONSULTOR DE VENDAS')
outro = gente('outro', hierarchy='PADRAO', job_title='CONSULTOR DE VENDAS')


def cli(u):
    c = Client()
    c.force_login(u)
    return c


for seg, nome, valor in (('POS', 'Vivo Total Ultra 700 MEGA 100GB', 60), ('FIBRA', 'Vivo Total Ultra 700 MEGA 100GB', 110),
                         ('POS', 'Vivo Total Pro 500 MEGA 60GB', 70), ('FIBRA', 'Vivo Total Pro 500 MEGA 60GB', 90),
                         ('POS', 'Vivo Total Família 2 700 MEGA 120GB', 160), ('FIBRA', 'Vivo Total Família 2 700 MEGA 120GB', 110),
                         ('POS', 'Vivo Total Família 3 700 MEGA 180GB', 220), ('FIBRA', 'Vivo Total Família 3 700 MEGA 180GB', 110),
                         ('CONTROLE', 'Vivo Controle Netflix', 90), ('FIBRA', 'Fibra Avulsa - 600MB', 120),
                         ('EMPRESAS', 'Smart Empresas 6GB', '39.99'), ('EMPRESAS', 'Vivo Total Empresas 700 MEGA + 6GB', '139.98')):
    Plano.objects.create(segmentacao=seg, nome=nome, valor=D(str(valor)))
Plano.objects.create(segmentacao='POS', nome='Vivo Total Ultra Antigo', valor=D('1'), ativo=False)
PlanoForaPortfolio.objects.create(nome='Vivo Total Ultra Velho', valor=D('2'))
ServicoAdicional.objects.create(tipo='SVA', nome='Netflix Padrão', valor=D('44.90'))
ServicoAdicional.objects.create(tipo='SEGURO', nome='Seguro Essencial - Celular', valor=D('16.90'))
ServicoAdicional.objects.create(tipo='SVA', nome='SVA Desligado', valor=D('9'), ativo=False)


def precos(busca, u=cons):
    return json.loads(ferramentas.executar('planos_precos', {'busca': busca}, u))


print('\n== preço dos planos ==')
t('quem pergunta não tem acesso a Vendas', not AcessoVendas.objects.filter(user=cons).exists())
for frase in ('vivo total ultra', 'Quanto custa a móvel do vivo total ultra?', 'VT Ultra 700mb', 'ultra 100 GB'):
    r = precos(frase)
    t(f'"{frase}": um plano só, com móvel, fibra e total', len(r['planos']) == 1 and r['planos'][0]['preco_movel'] == 'R$ 60,00'
      and r['planos'][0]['preco_fibra'] == 'R$ 110,00' and r['planos'][0]['preco_total'] == 'R$ 170,00', r)
r = precos('vivo total')
t('nome amplo traz todos, sem os de empresas', len(r['planos']) == 4 and 'Empresas' not in json.dumps(r['planos'], ensure_ascii=False), r)
t('"família 2" não mistura com a 3', [p['plano'] for p in precos('familia 2')['planos']] == ['Vivo Total Família 2 700 MEGA 120GB'])
t('plano só móvel não inventa fibra nem total', precos('controle netflix')['planos'] == [
    {'plano': 'Vivo Controle Netflix', 'segmento': 'Controle', 'preco_movel': 'R$ 90,00'}])
r = precos('netflix')
t('"netflix" traz o plano e o SVA', len(r['planos']) == 1 and r['seguros_e_svas'][0]['preco'] == 'R$ 44,90', r)
t('fibra avulsa', precos('fibra 600 mega')['planos'][0]['preco'] == 'R$ 120,00', precos('fibra 600 mega'))
t('seguro', precos('seguro celular')['seguros_e_svas'][0]['preco'] == 'R$ 16,90')
t('empresas só quando pede', [p['plano'] for p in precos('vivo total empresas')['planos']] == ['Vivo Total Empresas 700 MEGA + 6GB'])
t('plano que só existe em empresas é achado mesmo sem dizer', precos('smart 6gb')['planos'][0]['preco'] == 'R$ 39,99')
tudo = json.dumps([precos(''), precos('ultra'), precos('sva')], ensure_ascii=False)
t('desativado e fora do portfólio não entram', not any(x in tudo for x in ('Antigo', 'Velho', 'Desligado')))
r = precos('vivo total platina')
t('não achou: diz isso e mostra parecidos', r['planos'] == [] and 'platina' in r['nao_encontrado'] and r['parecidos'], r)
t('nada parecido não quebra', precos('xyz')['parecidos'] == [])
Plano.objects.filter(nome__contains='Ultra 700', segmentacao='POS').update(valor=D('65'))
t('mudou na Parametrização, muda na resposta', precos('ultra')['planos'][0]['preco_movel'] == 'R$ 65,00')
Plano.objects.filter(nome__contains='Ultra 700', segmentacao='POS').update(valor=D('60'))
t('a ferramenta vai para o Claude, com o rótulo na tela', any(f['name'] == 'planos_precos' for f in ferramentas.tools_schema())
  and claude_client.rotulo_da_ferramenta('planos_precos') == 'Consultando o preço dos planos')
s = claude_client.SYSTEM
t('o sistema manda usar e separar móvel e fibra', 'planos_precos' in s and 'parte móvel e a parte ' in s and 'varia por cidade' in s)

print('\n== nome ==')
t('a IA se apresenta como Conf.IA', s.startswith('Você é a Conf.IA') and 'Confi.IA' not in s and 'a Conf.IA' in colaborador.SISTEMA)
emp = ChaveClaudeEmpresa.get()
emp.set_api_key('sk-ant-empresa-zz')
emp.save()
cc, co = cli(chefe), cli(cons)
for url in ('/assistente/', '/assistente/conhecimento/', '/assistente/conhecimento/configuracoes/', '/assistente/novidades/', '/users/settings/'):
    h = cc.get(url, follow=True).content.decode()
    t(f'{url} com o nome novo', 'Conf.IA' in h.replace('Conf<span>.IA', 'Conf.IA') and 'Confi.IA' not in h and 'Assistente Claude' not in h
      and 'Confi<span>' not in h)

print('\n== anexo na janela flutuante ==')
h = co.get('/assistente/novidades/').content.decode()
t('a janela tem o clipe, escondido até o servidor liberar', 'id="rcaClipe"' in h and 'id="rcaArquivo"' in h and 'id="rcaAnexos"' in h)
e = co.get('/assistente/colaborador/estado/').json()
t('quem tem o Claude recebe o endereço e os tipos', e['anexos']['url'] == '/assistente/anexos/' and '.pdf' in e['anexos']['aceitos']
  and e['anexos']['max'] == 5 and '/0/' in e['anexos']['tirar'], e)


def png():
    b = io.BytesIO()
    Image.new('RGB', (40, 30), (20, 40, 200)).save(b, 'PNG')
    return b.getvalue()


def sobe(c, nome='print.png'):
    return c.post('/assistente/anexos/', {'arquivo': SimpleUploadedFile(nome, png(), 'image/png')}).json()['anexo']['id']


recebido = {}


def responder(user, mensagem, historico=None, anexos=None):
    recebido.update(mensagem=mensagem, historico=historico, anexos=anexos)
    return 'É um print azul.'


def eventos(user, mensagem, historico=None, anexos=None):
    recebido.update(mensagem=mensagem, historico=historico, anexos=anexos)
    yield {'tipo': 'texto', 'delta': 'É azul.'}
    yield {'tipo': 'fim', 'texto': 'É azul.'}


def cai(*a, **k):
    raise RuntimeError('fora do ar')


def perguntar(c, corpo, fn=responder, ev=eventos):
    recebido.clear()
    with mock.patch.object(claude_client, 'responder', fn), mock.patch.object(claude_client, 'responder_eventos', ev):
        r = c.post('/assistente/perguntar/', json.dumps(corpo), content_type='application/json')
        if corpo.get('stream') and r.status_code == 200:
            return r.status_code, json.loads(b''.join(r.streaming_content).decode().strip().split('\n')[-1])
        return r.status_code, r.json()


def tipos():
    return [b['type'] for b in recebido.get('anexos') or []]


a1 = sobe(co)
st, j = perguntar(co, {'mensagem': 'O que é isto?', 'anexos': [a1]})
fala = AssistenteMensagem.objects.filter(user=cons, papel='user').latest('pk')
t('a imagem chega ao Claude junto da pergunta', st == 200 and j['claude'] and 'image' in tipos() and 'O que é isto?' in recebido['mensagem'], j)
t('a conversa guarda o anexo na fala da pessoa', list(fala.anexos.values_list('pk', flat=True)) == [a1] and fala.conteudo == 'O que é isto?')
a2 = sobe(co)
st, j = perguntar(co, {'mensagem': '', 'anexos': [a2], 'stream': True})
t('só com o anexo também vai, aos poucos', st == 200 and j['tipo'] == 'fim' and recebido['mensagem'].startswith('Veja o que eu anexei')
  and AssistenteMensagem.objects.filter(user=cons, papel='user').latest('pk').conteudo == '', j)
st, j = perguntar(co, {'mensagem': 'E a cor?', 'anexos_antes': [a2], 'historico': [{'papel': 'user', 'texto': '[anexou: print.png]'}]})
t('a pergunta seguinte leva o mesmo arquivo', st == 200 and 'image' in tipos() and 'enviou antes' in recebido['anexos'][0]['text'])
a3 = sobe(cc)
st, j = perguntar(co, {'mensagem': 'oi', 'anexos': [a3]})
t('anexo de outra pessoa é recusado', st == 400 and 'não está mais disponível' in j['erro'], j)
st, j = perguntar(co, {'mensagem': 'oi', 'anexos_antes': [a3]})
t('nem como anexo de antes', st == 200 and not recebido['anexos'])
for rot, ids in (('repetido já usado', [a1]), ('que não é número', ['1']), ('demais', list(range(1, 8)))):
    t(f'anexo {rot} é recusado', perguntar(co, {'mensagem': 'oi', 'anexos': ids})[0] == 400)
t('sem texto nem anexo, pede a dúvida', perguntar(co, {'mensagem': ' '})[0] == 400)
a4 = sobe(co)
st, j = perguntar(co, {'mensagem': 'leia', 'anexos': [a4]}, fn=cai)
t('Claude fora do ar: avisa que não leu e o anexo continua livre', st == 502 and j['anexos_livres'] and 'não foi lido' in j['erro']
  and AnexoAssistente.objects.get(pk=a4).mensagem_id is None, j)
st, j = perguntar(co, {'mensagem': 'leia', 'anexos': [a4], 'stream': True}, ev=cai)
t('igual quando a resposta vem aos poucos', j['tipo'] == 'erro' and 'não foi lido' in j['erro'], j)
t('e dá para mandar de novo', perguntar(co, {'mensagem': 'leia', 'anexos': [a4]})[0] == 200)
st, j = perguntar(co, {'mensagem': 'bom dia'})
t('sem anexo, a chamada é a de sempre', st == 200 and recebido['anexos'] is None)
a5 = sobe(co)
with mock.patch.object(claude_client, 'pode_usar', return_value=False):
    t('sem o Claude o clipe não aparece', co.get('/assistente/colaborador/estado/').json()['anexos'] is None)
    t('e o servidor recusa o anexo', perguntar(co, {'mensagem': 'oi', 'anexos': [a5]})[0] == 400)

print('\n== PDF pelas configurações ==')


def pdf(texto):
    """Um PDF de uma página, com texto de verdade."""
    corpo = f'BT /F1 12 Tf 50 700 Td ({texto}) Tj ET'.encode('latin-1')
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
            b'<< /Length ' + str(len(corpo)).encode() + b' >>\nstream\n' + corpo + b'\nendstream',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    saida, onde = b'%PDF-1.4\n', []
    for n, o in enumerate(objs, 1):
        onde.append(len(saida))
        saida += f'{n} 0 obj\n'.encode() + o + b'\nendobj\n'
    xref = len(saida)
    saida += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode() + b''.join(f'{p:010d} 00000 n \n'.encode() for p in onde)
    return saida + f'trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode()


def manda(c, nome, texto, **k):
    return c.post('/assistente/conhecimento/importar/', {'pacote': SimpleUploadedFile(nome, pdf(texto), 'application/pdf'),
                                                         'voltar': 'config', **k}, follow=True)


CFG = '/assistente/conhecimento/configuracoes/'
h = cc.get(CFG).content.decode()
t('as configurações têm o campo de PDF', 'id="acervo"' in h and 'name="pacote"' in h and '.pdf' in h)
r = manda(cc, 'chip zeta.pdf', 'A troca do chip zeta e gratuita na loja ate trinta dias depois da ativacao.', titulo='Chip Zeta', quem='TODOS')
h = r.content.decode()
fo = FonteConhecimento.objects.get(titulo='Chip Zeta')
t('sobe, volta para as configurações e aparece na lista', r.redirect_chain[0][0].startswith(CFG) and 'entrou no acervo' in h
  and 'Chip Zeta' in h.split('id="acervo"')[1], r.redirect_chain)
resp = json.dumps(con.consultar(cons, 'troca do chip zeta'), ensure_ascii=False)
t('o consultor já recebe o conteúdo na resposta', 'trinta dias' in resp, resp[:400])
manda(cc, 'norma beta.pdf', 'A norma beta de estoque vale so para a gestao da rede.', titulo='Norma Beta', quem='GESTAO')
t('"só a gestão" não chega ao consultor', 'norma beta' not in json.dumps(con.consultar(cons, 'norma beta de estoque'), ensure_ascii=False).lower()
  .replace('"pergunta": "norma beta', '') and 'gestao da rede' in json.dumps(con.consultar(chefe, 'norma beta de estoque'), ensure_ascii=False))
r = manda(cc, 'fator.pdf', 'Tabela do multiplicador.', titulo='Multiplicador de Qualidade - dezembro', quem='TODOS')
t('comissionamento fica só com a gestão, mesmo pedindo para todos', 'ficou só com a gestão' in r.content.decode()
  and FonteConhecimento.objects.get(titulo__startswith='Multiplicador').tipo == FonteConhecimento.OUTRO)
manda(cc, 'chip zeta.pdf', 'A troca do chip zeta e gratuita na loja ate sessenta dias depois da ativacao.', titulo='Chip Zeta', quem='TODOS')
resp = json.dumps(con.consultar(cons, 'troca do chip zeta'), ensure_ascii=False)
t('mandar de novo atualiza', 'sessenta dias' in resp and 'trinta dias' not in resp
  and FonteConhecimento.objects.filter(titulo='Chip Zeta', ativa=True).count() == 1)
r = cc.post('/assistente/conhecimento/importar/', {'voltar': 'config'}, follow=True)
t('sem arquivo, avisa e fica nas configurações', 'Escolha um arquivo' in r.content.decode() and r.redirect_chain[0][0].startswith(CFG))
n = FonteConhecimento.objects.count()
t('quem não é SUPERADMIN não sobe nem abre', manda(co, 'x.pdf', 'x').status_code == 404 and co.get(CFG).status_code == 404
  and FonteConhecimento.objects.count() == n)
r = cc.post('/assistente/conhecimento/importar/', {'pacote': SimpleUploadedFile('pop.txt', b'POP ZZ de teste do painel antigo'), 'tipo': 'POP'})
t('o formulário do Acervo continua igual', r['Location'] == '/assistente/conhecimento/?aba=fontes'
  and FonteConhecimento.objects.latest('pk').tipo == 'POP')

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
