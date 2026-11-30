"""API do app — módulo Assistente (/api/mobile/v1/m/assistente/).

- Entrada de todos (página e janelinha da web são de todos); o modo vem de ``views.tem_modo_claude``
  (SUPERADMIN ou ``claude_client.pode_usar``: chave da empresa ou pessoal) — os outros ficam no colaborador.
- A conversa passa pela view ``enviar`` do portal (NDJSON com ``stream``); o Claude é SEMPRE dublê
  (``claude_client.responder_eventos``) e o pacote ``anthropic`` vira um módulo que explode se alguém o usar;
  ``testar_chave`` e a IA do colaborador (OpenAI) também são dublês. Nada pago, nada externo.
- A chave da empresa real é tirada só DENTRO da transação (volta no rollback). Cache em LocMem.
"""
import json
import os
import sys
import types
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-as-{n}'} for n in _cfg.CACHES}
django.setup()


class _AnthropicProibido:
    def __init__(self, *a, **k):
        raise AssertionError('o teste não pode chamar a Anthropic')


sys.modules['anthropic'] = types.SimpleNamespace(Anthropic=_AnthropicProibido)

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from assistente.models import AssistenteConexao, AssistenteDocumento, AssistenteMensagem, ChaveClaudeEmpresa  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/assistente'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

perguntas = []
modo_falha = {'ligado': False}


def _eventos(user, mensagem, historico=None, transmitir=True):
    perguntas.append((user.pk, mensagem, list(historico or [])))
    yield {'tipo': 'status', 'texto': 'Consultando o ponto'}
    if modo_falha['ligado']:
        raise RuntimeError('Limite de uso atingido na sua conta Anthropic. Tente mais tarde.')
    yield {'tipo': 'texto', 'delta': 'Olá, '}
    yield {'tipo': 'texto', 'delta': 'tudo certo.'}
    yield {'tipo': 'fim', 'texto': 'Olá, tudo certo.'}


testes_chave = {'resposta': (True, 'Conexão com o Claude OK.')}
dubles = []
for alvo, kw in (('assistente.claude_client.responder_eventos', {'side_effect': _eventos}),
                 ('assistente.claude_client.testar_chave', {'side_effect': lambda *a, **k: testes_chave['resposta']}),
                 ('assistente.colaborador.perguntar_ia', {'return_value': None}),
                 ('assistente.colaborador.textos_dos_arquivos', {'return_value': None}),
                 ('api_mobile.push._enfileirar', {'return_value': None})):
    p = mock.patch(alvo, **kw)
    dubles.append((p, p.start()))
m_testar = dubles[1][1]

marcador = transaction.atomic()
marcador.__enter__()
try:
    # Sem a chave da empresa (só aqui dentro): cada um depende da própria.
    ChaveClaudeEmpresa.objects.filter(pk=1).update(api_key_cifrada='', key_hint='')
    setor = Sector.objects.create(name='ZZ Setor Assistente App')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzas.{apelido}', email=f'zzas.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZAs{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

    sa, ana, bia = novo('sa', 'SUPERADMIN'), novo('ana'), novo('bia')

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    c_sa, c_ana, c_bia = (entrar(u) for u in (sa, ana, bia))

    def post(c, url, corpo=None):
        return c.post(url, corpo or {}, content_type='application/json')

    print('== ENTRADA E MODO ==')
    t('todo mundo vê o Assistente', all('assistente' in {m['chave'] for m in c.get(f'{BASE}/modulos/').json()}
                                        for c in (c_sa, c_ana, c_bia)))
    t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))
    j = c_ana.get(f'{M}/').json()
    t('sem chave nenhuma: modo colaborador', j['modo'] == 'colaborador' and j['pode_usar'] is False
      and j['historico'] == [] and j['conexao']['conectado'] is False and j['conexao']['chave_empresa'] is False, j)
    j = c_sa.get(f'{M}/').json()
    t('SUPERADMIN sem chave: modo Claude, mas sem poder usar (conectar)', j['modo'] == 'claude' and j['pode_usar'] is False
      and len(j['sugestoes']) == 9 and j['conexao']['e_superadmin'] is True and j['conexao']['empresa']['configurada'] is False)
    r = post(c_ana, f'{M}/enviar/', {'mensagem': 'oi'})
    t('enviar sem chave: 400 "Conecte…" (precisa_conectar)', r.status_code == 400 and r.json().get('precisa_conectar') is True
      and not perguntas, r.content[:200])

    print('\n== MODO COLABORADOR (view colaborador_perguntar) ==')
    r = post(c_ana, f'{M}/colaborador/', {'mensagem': 'como abro um chamado de suporte?', 'historico': [{'papel': 'user', 'texto': 'oi'}]})
    j = r.json()
    t('orientação sem IA: resposta, fontes/páginas e o chamado pronto', r.status_code == 200 and j.get('ia') is False
      and j.get('resposta') and isinstance(j.get('fontes'), list) and isinstance(j.get('paginas'), list)
      and j.get('chamado', {}).get('url', '').startswith('/'), r.content[:300])
    t('colaborador vazio: 400', post(c_ana, f'{M}/colaborador/', {'mensagem': '  '}).status_code == 400)

    print('\n== CHAVE PESSOAL (views conectar / testar / desconectar) ==')
    testes_chave['resposta'] = (False, 'Chave inválida ou sem permissão. Confira a chave da Anthropic.')
    r = post(c_ana, f'{M}/conectar/', {'api_key': 'sk-ant-zz-falsa-0000', 'modelo': 'claude-haiku-5-5'})
    t('chave recusada no teste: 400 e nada gravado', r.status_code == 400 and 'Não conectou' in r.json().get('erro', '')
      and not AssistenteConexao.objects.filter(user=ana).exclude(api_key_cifrada='').exists(), r.content[:200])
    testes_chave['resposta'] = (True, 'Conexão com o Claude OK.')
    r = post(c_ana, f'{M}/conectar/', {'api_key': 'sk-ant-zz-falsa-1234', 'modelo': 'claude-haiku-5-5'})
    conx = AssistenteConexao.objects.get(user=ana)
    t('conecta (testa antes) e devolve o estado', r.status_code == 200 and conx.conectado and conx.key_hint == '…1234'
      and conx.modelo == 'claude-haiku-5-5' and r.json()['conexao']['conectado'] is True and 'sk-ant' not in r.content.decode(), r.content[:200])
    t('o teste da chave foi o dublê', m_testar.call_count >= 2)
    t('o segredo nunca volta na API', 'sk-ant-zz-falsa-1234' not in c_ana.get(f'{M}/').content.decode())
    r = post(c_ana, f'{M}/conectar/', {'modelo': 'claude-sonnet-5-5'})
    conx.refresh_from_db()
    t('sem chave nova: só troca o modelo', r.status_code == 200 and conx.modelo == 'claude-sonnet-5-5' and conx.conectado)
    t('testar a chave', post(c_ana, f'{M}/testar/').status_code == 200)

    print('\n== CONVERSA (view enviar, NDJSON) ==')
    j = c_ana.get(f'{M}/').json()
    t('com chave: modo Claude', j['modo'] == 'claude' and j['pode_usar'] is True)
    r = post(c_ana, f'{M}/enviar/', {'mensagem': 'Minha última folha de ponto', 'stream': True})
    linhas = [json.loads(x) for x in b''.join(r.streaming_content).decode().splitlines() if x.strip()] if r.streaming else []
    t('stream NDJSON: status → pedaços → fim', r.status_code == 200 and r['Content-Type'].startswith('application/x-ndjson')
      and [x['tipo'] for x in linhas] == ['status', 'texto', 'texto', 'fim'] and linhas[0]['texto'] == 'Consultando o ponto'
      and linhas[-1]['resposta'] == 'Olá, tudo certo.', linhas)
    falas = list(AssistenteMensagem.objects.filter(user=ana).order_by('criado_em').values_list('papel', 'conteudo'))
    t('as duas falas ficam guardadas', falas == [('user', 'Minha última folha de ponto'), ('assistant', 'Olá, tudo certo.')], falas)
    r = post(c_ana, f'{M}/enviar/', {'mensagem': 'E a anterior?'})
    t('sem stream: JSON com a resposta e o histórico como contexto', r.status_code == 200 and r.json().get('resposta') == 'Olá, tudo certo.'
      and perguntas[-1][2] == [{'role': 'user', 'content': 'Minha última folha de ponto'},
                               {'role': 'assistant', 'content': 'Olá, tudo certo.'}], perguntas[-1:])
    modo_falha['ligado'] = True
    r = post(c_ana, f'{M}/enviar/', {'mensagem': 'falha', 'stream': True})
    linhas = [json.loads(x) for x in b''.join(r.streaming_content).decode().splitlines() if x.strip()]
    t('erro do Claude no meio do stream vira evento "erro"', linhas[-1].get('tipo') == 'erro' and 'Limite' in linhas[-1].get('erro', ''), linhas)
    modo_falha['ligado'] = False
    t('mensagem vazia: 400', post(c_ana, f'{M}/enviar/', {'mensagem': ' '}).status_code == 400)
    t('mensagem longa demais: 400', post(c_ana, f'{M}/enviar/', {'mensagem': 'x' * 4001}).status_code == 400)
    j = c_ana.get(f'{M}/').json()
    t('histórico na ordem da conversa', [h['papel'] for h in j['historico']][:4] == ['user', 'assistant', 'user', 'assistant']
      and j['historico'][0]['conteudo'] == 'Minha última folha de ponto')
    t('a conversa é só da pessoa', c_bia.get(f'{M}/').json()['historico'] == [])
    r = post(c_ana, f'{M}/limpar/')
    t('nova conversa (limpar)', r.status_code == 200 and not AssistenteMensagem.objects.filter(user=ana).exists())

    print('\n== DOCUMENTOS ==')
    doc = AssistenteDocumento.objects.create(user=ana, titulo='ZZ Relatório', conteudo='# Título\n\nTexto **forte**.',
                                             tabelas=[{'titulo': 'Chamados', 'colunas': ['Nº', 'Status'], 'linhas': [[1, 'Aberto']]}])
    outro = AssistenteDocumento.objects.create(user=bia, titulo='ZZ Da Bia', conteudo='x')
    j = c_ana.get(f'{M}/documentos/').json()['resultados']
    t('lista só os da pessoa', [d['id'] for d in j] == [doc.pk], j)
    j = c_ana.get(f'{M}/documentos/{doc.pk}/').json()
    t('documento: Markdown, tabela e os 3 formatos', j['conteudo'].startswith('# Título') and j['tabelas_dados'][0]['linhas'] == [['1', 'Aberto']]
      and [a['formato'] for a in j['arquivos']] == ['docx', 'xlsx', 'md'])
    md = next(a['url'] for a in j['arquivos'] if a['formato'] == 'md')
    r = Client().get(md.replace('http://testserver', ''))
    corpo = b''.join(r.streaming_content) if r.streaming else r.content
    t('baixa o Markdown pelo link assinado', r.status_code == 200 and b'ZZ Relat' in corpo and b'| 1 | Aberto |' in corpo, r.status_code)
    xlsx = next(a['url'] for a in j['arquivos'] if a['formato'] == 'xlsx')
    r = Client().get(xlsx.replace('http://testserver', ''))
    t('baixa o Excel', r.status_code == 200 and 'spreadsheetml' in r['Content-Type'], r.status_code)
    t('documento de outra pessoa: 404', c_ana.get(f'{M}/documentos/{outro.pk}/').status_code == 404
      and post(c_ana, f'{M}/documentos/{outro.pk}/excluir/').status_code == 404)
    r = post(c_ana, f'{M}/documentos/{doc.pk}/excluir/')
    t('exclui o próprio', r.status_code == 200 and not AssistenteDocumento.objects.filter(pk=doc.pk).exists())
    t('o da outra pessoa fica', AssistenteDocumento.objects.filter(pk=outro.pk).exists())

    print('\n== CHAVE DA EMPRESA (só SUPERADMIN) ==')
    t('comum não mexe: 403', post(c_bia, f'{M}/empresa/salvar/', {'api_key': 'sk-ant-zz-x'}).status_code == 403
      and post(c_bia, f'{M}/empresa/remover/').status_code == 403)
    r = post(c_sa, f'{M}/empresa/salvar/', {'api_key': 'sk-ant-zz-empresa-9999', 'modelo': 'claude-haiku-5-5'})
    emp = ChaveClaudeEmpresa.get()
    t('SUPERADMIN salva (testando antes)', r.status_code == 200 and emp.configurada and emp.key_hint == '…9999'
      and r.json()['conexao']['empresa']['configurada'] is True, r.content[:200])
    j = c_bia.get(f'{M}/').json()
    t('com a chave da empresa, todo mundo no modo Claude', j['modo'] == 'claude' and j['pode_usar'] is True
      and j['conexao']['chave_empresa'] is True and 'empresa' not in j['conexao'])
    t('empresa: testar', post(c_sa, f'{M}/empresa/testar/').status_code == 200)
    r = post(c_sa, f'{M}/empresa/remover/')
    t('remove: volta cada um com a própria', r.status_code == 200 and not ChaveClaudeEmpresa.get().configurada
      and c_bia.get(f'{M}/').json()['modo'] == 'colaborador')
    r = post(c_ana, f'{M}/desconectar/')
    t('desconectar apaga a chave pessoal', r.status_code == 200 and not AssistenteConexao.objects.get(user=ana).conectado
      and r.json()['conexao']['conectado'] is False)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for p, _m in dubles:
        p.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
