"""Assistente mais rápido (30/11/2026): cache da conversa, esforço por pergunta, ferramentas em paralelo,
resposta transmitida aos poucos (NDJSON) e log de tempo por pergunta.

Pedido: "Melhore a performance do Claude no portal para todos os usuários, deixe ele bem rápido e acertivo".

Banco sqlite descartável; o Claude é dublê (nenhuma chamada sai para a API).
Rodar: venv/bin/python teste_assistente_rapidez.py
"""
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-assist-rapidez-'))
(PASTA / 'zz_rapidez_settings.py').write_text(f"""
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
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-rap'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-rap-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_rapidez_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json

sys.modules.setdefault('anthropic', types.SimpleNamespace(Anthropic=mock.MagicMock()))
from django.contrib.auth import get_user_model

from assistente import claude_client, colaborador, ferramentas
from assistente.models import AssistenteMensagem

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


NS = types.SimpleNamespace


def texto_(v):
    return NS(type='text', text=v)


def uso(nome, entrada, ident):
    return NS(type='tool_use', name=nome, input=entrada, id=ident)


def resposta(*blocos, parar='end_turn'):
    return NS(stop_reason=parar, content=list(blocos),
              usage=NS(input_tokens=100, cache_read_input_tokens=900, output_tokens=40))


pedidos, roteiro = [], []


class Fluxo:
    """Dublê do messages.stream: solta os textos da resposta em pedaços e devolve a mensagem final."""

    def __init__(self, final):
        self.final = final

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        for b in self.final.content:
            if getattr(b, 'type', None) == 'text':
                for i in range(0, len(b.text), 4):
                    yield NS(type='text', text=b.text[i:i + 4])

    def get_final_message(self):
        return self.final


class Mensagens:
    def create(self, **kw):
        pedidos.append({**kw, 'messages': list(kw['messages'])})
        return roteiro.pop(0)

    def stream(self, **kw):
        pedidos.append({**kw, 'messages': list(kw['messages'])})
        proximo = roteiro.pop(0)
        if isinstance(proximo, Exception):
            raise proximo
        return Fluxo(proximo)


cliente = NS(beta=NS(messages=Mensagens()), messages=Mensagens())

ana = User.objects.create_user(username='zz.rap.ana', email='zz.rap.ana@exemplo-teste.local', password='x',
                               first_name='Ana', last_name='Teste', hierarchy='PADRAO')

print('== CACHE DA CONVERSA ==')
hist = [{'role': 'user', 'content': 'oi'}, {'role': 'assistant', 'content': 'olá'}]
msgs = hist + [{'role': 'user', 'content': [{'type': 'text', 'text': 'pergunta'}, {'type': 'text', 'text': '[Agora]'}]}]
c = claude_client._com_cache(msgs)
t('ponto de cache no último bloco da última mensagem', c[-1]['content'][-1].get('cache_control') == {'type': 'ephemeral'})
t('a lista original não muda (o prefixo das próximas chamadas fica igual)',
  'cache_control' not in msgs[-1]['content'][-1] and c[:-1] == msgs[:-1])
pausa = msgs + [{'role': 'assistant', 'content': [NS(type='server_tool_use')]}]
c = claude_client._com_cache(pausa)
t('turno do assistente (objeto da API) não é marcado: marca a mensagem anterior',
  c[-1] is pausa[-1] and c[-2]['content'][-1].get('cache_control'))
c = claude_client._com_cache([{'role': 'user', 'content': 'só texto'}])
t('texto solto vira bloco com cache', c[0]['content'] == [{'type': 'text', 'text': 'só texto',
                                                          'cache_control': {'type': 'ephemeral'}}])
res = [{'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'x', 'content': 'página grande'}]}]
t('resultado de ferramenta também recebe o ponto de cache',
  claude_client._com_cache(res)[0]['content'][0].get('cache_control'))

print('\n== ESFORÇO POR PERGUNTA ==')
e = claude_client.esforco_da_pergunta
t('Opus: pergunta do dia a dia vai com esforço médio', e('claude-opus-5-5', 'qual meu banco de horas?') == 'medium')
t('Opus: análise e relatório seguem com esforço alto', e('claude-opus-5-5', 'Analise as vendas da Glória') == 'high'
  and e('claude-opus-5-5', 'me dê um relatório do SAP') == 'high' and e('claude-sonnet-5-5', 'por que caiu?') == 'high')
t('Haiku 5.5 fica no médio', e('claude-haiku-5-5', 'oi') == 'medium' and e('claude-haiku-5-5', 'analise') == 'medium')
t('modelo sem esforço (Haiku 4.5) não recebe', e('claude-haiku-4-5-20251001', 'analise') is None)

print('\n== FERRAMENTAS DA RODADA ==')
vistos = []


def lenta(nome, args, user, turno=None):
    vistos.append((nome, threading.current_thread().name))
    time.sleep(0.4)
    return f'resultado {nome}'


blocos = [uso('resumo_geral', {}, 'a'), uso('ponto_consultar', {'acao': 'hoje'}, 'b'), uso('mapa_do_portal', {}, 'c')]
with mock.patch.object(ferramentas, 'executar', lenta):
    inicio = time.monotonic()
    saidas = claude_client._rodar_ferramentas(blocos, ana, 't')
    decorrido = time.monotonic() - inicio
t('três consultas de leitura rodam juntas', decorrido < 1.0, f'{decorrido:.2f}s')
t('resultados na ordem dos pedidos', saidas == ['resultado resumo_geral', 'resultado ponto_consultar',
                                                 'resultado mapa_do_portal'], saidas)
vistos.clear()
with mock.patch.object(ferramentas, 'executar', lenta):
    inicio = time.monotonic()
    claude_client._rodar_ferramentas([uso('navegador_abrir', {}, 'a'), uso('resumo_geral', {}, 'b')], ana, 't')
    decorrido = time.monotonic() - inicio
t('navegador (vive na thread da pergunta) roda em sequência', decorrido >= 0.8
  and all(n == threading.current_thread().name for _, n in vistos), f'{decorrido:.2f}s')
acao = next(n for n, d in ferramentas.TOOLS.items() if d.get('acao'))
t('ação (prepara mudança) nunca vai em paralelo', not claude_client._pode_em_paralelo(acao)
  and not claude_client._pode_em_paralelo('criar_documento') and claude_client._pode_em_paralelo('ler_pagina'))
from django.db import transaction
with transaction.atomic(), mock.patch.object(ferramentas, 'executar', lenta):
    vistos.clear()
    claude_client._rodar_ferramentas(blocos[:2], ana, 't')
t('dentro de transação (testes) roda em sequência', all(n == threading.current_thread().name for _, n in vistos))
t('rótulos para a tela', claude_client.rotulo_da_ferramenta('ler_pagina', {'caminho': '/vendas/'}) == 'Abrindo /vendas/'
  and claude_client.rotulo_da_ferramenta('ponto_consultar') == 'Consultando o ponto'
  and claude_client.rotulo_da_ferramenta('xyz') == 'Consultando o portal')

print('\n== LAÇO TRANSMITINDO ==')
with mock.patch.object(claude_client, '_cliente', return_value=(cliente, 'claude-opus-5-5')), \
        mock.patch.object(ferramentas, 'executar', lambda n, a, u, turno=None: f'ok {n}'), \
        mock.patch.object(claude_client.logger, 'warning') as log:
    pedidos.clear()
    roteiro[:] = [resposta(texto_('Vou consultar.'), uso('resumo_geral', {}, 'u1'), uso('meu_perfil', {}, 'u2'),
                           parar='tool_use'),
                  resposta(texto_('Você tem **2** pendências.'))]
    eventos = list(claude_client.responder_eventos(ana, 'o que tenho em aberto?', []))
    tipos = [e['tipo'] for e in eventos]
    t('narração da rodada com ferramenta aparece e é limpa', tipos[:4] == ['texto'] * 4 and 'limpar' in tipos, tipos)
    status = [e['texto'] for e in eventos if e['tipo'] == 'status']
    t('status com o que está consultando', status and 'Juntando o que você tem em aberto' in status[0], status)
    final = ''.join(e['delta'] for e in eventos[tipos.index('limpar'):] if e['tipo'] == 'texto')
    t('a resposta final chega em pedaços', final == 'Você tem **2** pendências.', final)
    t('o fim traz o texto que vale', eventos[-1] == {'tipo': 'fim', 'texto': 'Você tem **2** pendências.'})
    p0, p1 = pedidos
    t('ferramentas + SYSTEM com cache de 1 h', p0['system'][0]['cache_control'] == {'type': 'ephemeral', 'ttl': '1h'})
    t('a 2ª rodada marca o resultado das ferramentas para cache',
      p1['messages'][-1]['content'][-1].get('cache_control') == {'type': 'ephemeral'})
    t('pergunta simples no Opus vai com esforço médio', p0['output_config'] == {'effort': 'medium'})
    t('fallback e raciocínio seguem', p0['fallbacks'] == 'default' and p0['thinking'] == {'type': 'adaptive'})
    linha = log.call_args[0][0] % log.call_args[0][1:] if log.called else ''
    t('log de tempo da pergunta (chamadas, ferramentas e cache)', '2 chamada(s), 2 ferramenta(s)' in linha
      and 'do cache 1800' in linha, linha)

    pedidos.clear()
    roteiro[:] = [resposta(texto_('Resposta direta.'))]
    t('responder() (sem stream) continua devolvendo o texto',
      claude_client.responder(ana, 'oi', []) == 'Resposta direta.' and 'stream' not in str(type(pedidos[0])))

print('\n== TELAS ==')
c = Client()
c.force_login(ana)
with mock.patch.object(claude_client, 'pode_usar', return_value=True), \
        mock.patch.object(claude_client, '_cliente', return_value=(cliente, 'claude-haiku-5-5')), \
        mock.patch.object(ferramentas, 'executar', lambda n, a, u, turno=None: f'ok {n}'):
    roteiro[:] = [resposta(uso('meu_ponto', {}, 'u1'), parar='tool_use'), resposta(texto_('Seu saldo é +3h.'))]
    r = c.post('/assistente/enviar/', json.dumps({'mensagem': 'meu banco de horas', 'stream': True}),
               content_type='application/json')
    linhas = [json.loads(x) for x in b''.join(r.streaming_content).decode().splitlines() if x.strip()]
    t('/assistente/enviar/ com stream responde em NDJSON', r['Content-Type'] == 'application/x-ndjson'
      and r['X-Accel-Buffering'] == 'no', r['Content-Type'])
    t('status, texto e fim', [l['tipo'] for l in linhas][0] == 'status' and linhas[-1] == {'tipo': 'fim', 'resposta': 'Seu saldo é +3h.'},
      linhas)
    t('a conversa fica salva', list(AssistenteMensagem.objects.filter(user=ana).values_list('papel', 'conteudo'))[-2:]
      == [('user', 'meu banco de horas'), ('assistant', 'Seu saldo é +3h.')])
    roteiro[:] = [resposta(texto_('Sem stream.'))]
    r = c.post('/assistente/enviar/', json.dumps({'mensagem': 'oi'}), content_type='application/json')
    t('sem stream continua JSON', r.json() == {'resposta': 'Sem stream.'})
    with mock.patch.object(claude_client, 'responder_eventos', side_effect=RuntimeError('Limite de uso atingido')):
        r = c.post('/assistente/enviar/', json.dumps({'mensagem': 'oi', 'stream': True}), content_type='application/json')
        linhas = [json.loads(x) for x in b''.join(r.streaming_content).decode().splitlines() if x.strip()]
    t('erro do Claude vira evento de erro', linhas == [{'tipo': 'erro', 'erro': 'Limite de uso atingido'}], linhas)

    material = ('\n\nMATERIAL', {'fontes': [], 'paginas': [], 'chamado': None})
    with mock.patch.object(colaborador, 'material_para_claude', return_value=material):
        roteiro[:] = [resposta(texto_('Abra a Caixa e lance.'))]
        r = c.post('/assistente/perguntar/', json.dumps({'mensagem': 'como lanço sangria?', 'stream': True}),
                   content_type='application/json')
        linhas = [json.loads(x) for x in b''.join(r.streaming_content).decode().splitlines() if x.strip()]
        t('janela do canto também transmite', linhas[0]['tipo'] == 'texto' and linhas[-1]['tipo'] == 'fim'
          and linhas[-1]['claude'] is True and linhas[-1]['resposta'] == 'Abra a Caixa e lance.'
          and 'fontes' in linhas[-1], linhas[-1])
        t('a pergunta vai ao Claude com o material', 'MATERIAL' in pedidos[-1]['messages'][-1]['content'][0]['text'])
        with mock.patch.object(claude_client, 'responder_eventos', side_effect=RuntimeError('fora')), \
                mock.patch.object(colaborador, 'orientar', return_value={'resposta': 'Veja o POP Sangria.', 'fontes': []}):
            r = c.post('/assistente/perguntar/', json.dumps({'mensagem': 'como lanço sangria?', 'stream': True}),
                       content_type='application/json')
            linhas = [json.loads(x) for x in b''.join(r.streaming_content).decode().splitlines() if x.strip()]
        t('Claude fora na janela: cai na orientação', linhas[-1]['tipo'] == 'fim' and linhas[-1]['claude'] is False
          and 'POP Sangria' in linhas[-1]['resposta'] and 'não respondeu' in linhas[-1]['resposta'], linhas)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
