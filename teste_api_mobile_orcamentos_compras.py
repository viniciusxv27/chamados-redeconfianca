"""API do app — Orçamentos de Compras (/m/orcamentos_compras/): acesso, lista, lançar com vários anexos, ficha,
votar/responder/reabrir/reenviar, link assinado do anexo, análise de preços (IA em dublê) e configurações.

Tudo numa transação desfeita; storage em memória, cache em LocMem; WhatsApp, IA, indicadores e push em dublê.
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-oc-{n}'} for n in _cfg.CACHES}
_cfg.OPENAI_API_KEY = ''
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, TestCase  # noqa: E402
from django.urls import include, path  # noqa: E402

import api_mobile.modulos as modulos  # noqa: E402
import api_mobile.urls as rotas  # noqa: E402

CHAVE = 'orcamentos_compras'
if CHAVE not in modulos.CHAVES:                # enquanto a integração não registra o módulo
    modulos.CHAVES.append(CHAVE)
    rotas.urlpatterns.append(path(f'm/{CHAVE}/', include(f'api_mobile.modulos.{CHAVE}')))

from orcamentos_compras import analise_precos as ap  # noqa: E402
from orcamentos_compras.models import (AcessoCompras, AnalisePreco, AnexoOrcamento, AnexoPedido, ConfigCompras,  # noqa: E402
                                       OpcaoOrcamento, PedidoCompra)
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/{CHAVE}'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def arq(nome, conteudo=b'%PDF-1.4 zz'):
    return SimpleUploadedFile(nome, conteudo, content_type='application/pdf')


RESPOSTA_IA = {
    'resumo': 'Faixa do ar.', 'unidade': 'valor total', 'faixa_min': 900, 'preco_justo': 1000, 'faixa_max': 1200,
    'confianca': 'media', 'premissas': ['uma unidade'], 'fatores': [{'fator': 'Dólar', 'efeito': 'sobe', 'comentario': 'x'}],
    'cotacoes': [{'indice': 0, 'veredito': 'justo', 'nota': 8, 'custo_beneficio': 'bom'},
                 {'indice': 1, 'veredito': 'caro', 'nota': 3, 'custo_beneficio': 'ruim'}],
    'melhor_indice': 0, 'recomendacao': 'Feche com a A.', 'ressalvas': ['confira a garantia'],
}
for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

WHATS = []
memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(OpcaoOrcamento._meta.get_field('arquivo'), 'storage', memoria), \
            mock.patch.object(AnexoOrcamento._meta.get_field('arquivo'), 'storage', memoria), \
            mock.patch.object(AnexoPedido._meta.get_field('arquivo'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('core.evolution.enviar_documento', side_effect=lambda jid, pdf, nome, legenda='', **k: (WHATS.append((jid, legenda)) or (pdf[:4] == b'%PDF', ''))), \
            mock.patch('core.evolution.enviar_texto', side_effect=lambda jid, texto, **k: (WHATS.append((jid, texto)) or (True, ''))), \
            mock.patch('core.evolution.listar_grupos', return_value=(True, [{'id': 'zz1@g.us', 'nome': 'ZZ Compras', 'membros': 3}], '')), \
            mock.patch.object(ap, '_baixar', side_effect=RuntimeError('sem rede no teste')), \
            mock.patch.object(ap, '_cliente', side_effect=AssertionError('IA real no teste')), \
            mock.patch.object(ap, '_chamar_ia', return_value=RESPOSTA_IA) as ia:
        setor = Sector.objects.create(name='ZZ Setor Compras App')

        def novo(apelido, hierarquia='PADRAO', papel=None):
            u = User.objects.create_user(
                username=f'zzoc.{apelido}', email=f'zzoc.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZOc{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)
            if papel:
                AcessoCompras.objects.create(user=u, papel=papel)
            return u

        gestor, diretor = novo('gestor', papel='GESTOR'), novo('diretor', papel='DIRETORIA')
        fora, admin, chefe = novo('fora'), novo('admin', 'ADMIN'), novo('chefe', 'SUPERADMIN')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cg, cd, cf, cadm, cs = (entrar(u) for u in (gestor, diretor, fora, admin, chefe))
        config = ConfigCompras.atual()
        config.grupo_jid, config.grupo_nome = 'zz0@g.us', 'ZZ Grupo'
        config.save()

        print('== ACESSO ==')
        rotas_get = ['/', '/novo/', '/configuracoes/', '/analise-precos/', '/analise-precos/indicadores/',
                     '/analise-precos/1/', '/1/']
        t('sem token: 401 em tudo', all(Client().get(M + r).status_code == 401 for r in rotas_get))
        t('sem papel: 403 em todas as leituras', all(cf.get(M + r).status_code == 403 for r in rotas_get))
        t('ADMIN sem papel também fica fora (como na web)', cadm.get(f'{M}/').status_code == 403)
        t('sem papel: 403 em todas as gravações', all(
            cf.post(M + r, {}, content_type='application/json').status_code == 403
            for r in ['/novo/', '/1/acao/', '/1/analisar/', '/analise-precos/', '/configuracoes/']))

        def tem(c):
            return CHAVE in [m['chave'] for m in c.get(f'{BASE}/modulos/').json()]
        t('o módulo aparece só para quem entra', tem(cg) and tem(cd) and tem(cs) and not tem(cf) and not tem(cadm))

        print('== LANÇAR ==')
        t('formulário: limites da web', cg.get(f'{M}/novo/').json()['max_anexos'] == 10
          and cg.get(f'{M}/novo/').json()['max_opcoes'] == 6)
        t('Diretoria não lança: 403 na tela e no envio', cd.get(f'{M}/novo/').status_code == 403
          and cd.post(f'{M}/novo/', {'titulo': 'ZZ'}).status_code == 403)
        corpo = {'titulo': 'ZZ Ar condicionado', 'descricao': 'split', 'prioridade': 'URGENTE', 'enviar_whatsapp': '1',
                 'opcao-0-fornecedor': 'ZZ Forn A', 'opcao-0-avista': '1.000,00', 'opcao-0-parcelado': '1.200,00',
                 'opcao-0-parcelas': '10', 'opcao-0-prazo': '7 dias',
                 'opcao-1-fornecedor': 'ZZ Forn B', 'opcao-1-avista': '1.500,00'}
        r = cg.post(f'{M}/novo/', {**corpo, 'opcao-0-arquivo': [arq('um.pdf', b'UM'), arq('dois.pdf', b'DOIS'), arq('tres.xlsx', b'TRES')],
                                      'descricao-arquivo': [arq('projeto.pdf', b'PROJ'), arq('lista.xlsx', b'LISTA')]})
        t('lançado: 201', r.status_code == 201, r.content[:300])
        pk = r.json()['id']
        p = PedidoCompra.objects.get(pk=pk)
        t('foi para o grupo na hora, uma vez', len(WHATS) == 1 and WHATS[0][0] == 'zz0@g.us' and 'ZZ Ar condicionado' in WHATS[0][1], WHATS)
        t('quem lançou é a pessoa do token', p.criado_por_id == gestor.pk and p.prioridade == 'URGENTE')
        r = cg.post(f'{M}/novo/', {**corpo, 'titulo': 'ZZ Quieto', 'enviar_whatsapp': '0', 'prioridade': 'BAIXA'})
        quieto = r.json()['id']
        t('sem mandar para o WhatsApp: nada sai', r.status_code == 201 and len(WHATS) == 1)
        for nome, extra, frase in [
            ('sem título', {'titulo': ''}, 'serviço ou produto'),
            ('sem preço', {'opcao-1-avista': ''}, 'informe o preço'),
            ('11 anexos', {'opcao-1-arquivo': [arq(f'{i}.pdf') for i in range(11)]}, 'no máximo 10'),
            ('tipo errado', {'opcao-1-arquivo': [arq('virus.exe')]}, 'não é PDF'),
        ]:
            antes = PedidoCompra.objects.count()
            r = cg.post(f'{M}/novo/', {**corpo, **extra})
            t(f'{nome}: 400 com a frase da web e nada gravado', r.status_code == 400 and frase in r.json()['erro']
              and PedidoCompra.objects.count() == antes, r.content[:200])

        print('== LISTA E FICHA ==')
        j = cg.get(f'{M}/', {'q': 'ZZ Forn'}).json()
        ids = [x['id'] for x in j['pedidos']]
        t('busca por fornecedor, o urgente primeiro, sem repetir', ids == [pk, quieto], ids)
        t('contagens certas mesmo com a busca', j['pedidos'][0]['n_opcoes'] == 2 and j['pedidos'][0]['n_votos'] == 0, j['pedidos'][:1])
        t('filtro de prioridade', [x['id'] for x in cg.get(f'{M}/', {'q': 'ZZ', 'prioridade': 'BAIXA'}).json()['pedidos']] == [quieto])
        t('abas da web com a contagem', [a['chave'] for a in j['abas']] == ['pendentes', 'paralisados', 'aprovados', 'negados', 'todos'])
        r = cd.get(f'{M}/{pk}/')
        j = r.json()
        a, b = j['opcoes']
        t('ficha: preços, parcela e menor preço', a['avista'] == 1000 and a['valor_parcela'] == 120 and a['menor_preco'] and not b['menor_preco'], j['opcoes'])
        t('todos os anexos, na ordem', [x['nome'] for x in a['anexos']][1:] == ['dois.pdf', 'tres.xlsx'] and len(a['anexos']) == 3, a['anexos'])
        t('anexo só por link assinado da API (nunca a URL do storage)', all('/api/mobile/v1/arquivo/' in x['url'] for x in a['anexos'])
          and 'midia.exemplo' not in r.content.decode())
        t('os anexos da descrição, pelo mesmo link assinado', [b''.join(Client().get(x['url']).streaming_content) for x in j['anexos']] == [b'PROJ', b'LISTA']
          and [x['id'][0] for x in j['anexos']] == ['p', 'p'], j['anexos'])
        t('orçamento que não existe: 404', cg.get(f'{M}/999999999/').status_code == 404)

        print('== LINK DO ANEXO ==')
        conteudos = [b''.join(Client().get(x['url']).streaming_content) for x in a['anexos']]
        t('cada link abre o seu arquivo, sem token', conteudos == [b'UM', b'DOIS', b'TRES'], conteudos)
        AcessoCompras.objects.filter(user=diretor).delete()
        t('perdeu o acesso: o link já emitido não abre mais', all(Client().get(x['url']).status_code == 404 for x in a['anexos']))
        AcessoCompras.objects.create(user=diretor, papel='DIRETORIA')
        t('link adulterado: 404', Client().get(a['anexos'][0]['url'].rstrip('/') + 'x/').status_code == 404)

        print('== RESPONDER ==')

        def agir(c, quem=None, **dados):
            with TestCase.captureOnCommitCallbacks(execute=True):
                return c.post(f'{M}/{quem or pk}/acao/', dados, content_type='application/json')
        for acao in ('votar', 'decidir', 'reabrir'):
            r = agir(cg, acao=acao, resposta='NEGADO')
            t(f'gestor não pode {acao}: 400 com a frase da web', r.status_code == 400 and 'Só a Diretoria' in r.json()['erro'], r.content[:200])
        r = agir(cd, acao='votar', resposta='APROVADO')
        t('aprovar sem escolher qual: recusado', r.status_code == 400 and 'qual orçamento' in r.json()['erro'])
        r = agir(cd, acao='votar', resposta='APROVADO', opcao=a['id'], comentario='bom preço')
        j = r.json()['pedido']
        t('voto registrado; segue aguardando', r.status_code == 200 and j['placar']['APROVADO'] == 1 and j['status'] == 'PENDENTE'
          and j['meu_voto'] == {'resposta': 'APROVADO', 'opcao': a['id']}, r.content[:300])
        t('votar não avisa o grupo', len(WHATS) == 1)
        r = agir(cd, acao='decidir', resposta='APROVADO', opcao=a['id'], comentario='pode fechar')
        j = r.json()['pedido']
        t('resposta definitiva: aprovado, com a escolhida e quem decidiu', j['status'] == 'APROVADO' and j['opcoes'][0]['escolhida']
          and j['decisao']['comentario'] == 'pode fechar' and 'ZZOcDiretor' in j['decisao']['por'], j.get('decisao'))
        t('o grupo é avisado da resposta', len(WHATS) == 2 and 'Aprovado' in WHATS[1][1], WHATS[2:])
        r = agir(cd, acao='reabrir')
        t('reaberto', r.json()['pedido']['status'] == 'PENDENTE' and r.json()['pedido']['decisao'] is None)
        ras = r.json()['pedido']['rastro']
        t('o rastro: reabriu, respondeu e votou, pelo aplicativo', [(x['tipo'], x['resposta'], x['origem']) for x in ras] == [
            ('REABERTURA', None, 'Aplicativo'), ('DEFINITIVA', 'APROVADO', 'Aplicativo'), ('VOTO', 'APROVADO', 'Aplicativo')]
          and ras[1]['opcao'] == 'ZZ Forn A' and 'ZZOcDiretor' in ras[1]['pessoa'] and ras[1]['em'], ras)
        r = agir(cd, acao='reenviar')
        t('Diretoria não reenvia', r.status_code == 400 and len(WHATS) == 2)
        r = agir(cg, acao='reenviar')
        t('gestor reenvia com o lembrete', r.status_code == 200 and len(WHATS) == 3 and 'Lembrete' in WHATS[2][1])
        r = agir(cg, acao='prioridade', prioridade='ALTA')
        t('prioridade mudada', r.json()['pedido']['prioridade'] == 'ALTA')
        r = agir(cg, acao='observar', texto='ZZ observação')
        t('observação com autor', any(o['texto'] == 'ZZ observação' and o['minha'] for o in r.json()['pedido']['observacoes']))
        t('observação vazia e ação desconhecida: 400', agir(cg, acao='observar', texto=' ').status_code == 400
          and agir(cg, acao='apagar').status_code == 400)

        print('== ANÁLISE DE PREÇOS (IA em dublê) ==')
        r = cg.post(f'{M}/{pk}/analisar/', {}, content_type='application/json')
        j = r.json().get('pedido', {}).get('analise') or {}
        cots = (j.get('resultado') or {}).get('cotacoes') or [{}, {}]
        t('pós-análise na ficha: semáforo e melhor custo-benefício', r.status_code == 200 and j['modo'] == 'POS'
          and [c['veredito'] for c in cots] == ['justo', 'caro'] and cots[0]['melhor'] and isinstance(cots[0]['pos'], float), r.content[:400])
        t('fonte fora do ar não derruba', all(i.get('indisponivel') for i in j['indicadores']))
        r = cd.post(f'{M}/analise-precos/', {'item': 'ZZ Cadeira', 'detalhes': '3 un'}, content_type='application/json')
        t('análise avulsa sem cotação é pré', r.status_code == 201 and r.json()['analise']['modo'] == 'PRE', r.content[:200])
        avulsa = r.json()['analise']['id']
        t('ficha da análise', cg.get(f'{M}/analise-precos/{avulsa}/').json()['item'] == 'ZZ Cadeira')
        r = cd.post(f'{M}/analise-precos/', {'item': 'ZZ Mesa', 'cot-0-fornecedor': 'ZZ F', 'cot-0-avista': '1.000,00'}, content_type='application/json')
        t('com cotação é pós', r.json()['analise']['modo'] == 'POS' and r.json()['analise']['resultado']['cotacoes'][0]['valor'] == 1000)
        h = cg.get(f'{M}/analise-precos/', {'q': 'ZZ', 'modo': 'PRE'}).json()['historico']
        t('histórico filtrado', [x['id'] for x in h] == [avulsa], h)
        t('sem item: 400 e a IA nem é chamada', cd.post(f'{M}/analise-precos/', {'item': ''}, content_type='application/json').status_code == 400
          and ia.call_count == 3, ia.call_count)
        antes = AnalisePreco.objects.count()
        ia.side_effect = RuntimeError('insufficient_quota')
        r = cg.post(f'{M}/analise-precos/', {'item': 'ZZ Sem crédito'}, content_type='application/json')
        t('IA sem crédito: mensagem clara e nada gravado', r.status_code == 400 and 'sem crédito' in r.json()['erro'] and AnalisePreco.objects.count() == antes, r.content)
        t('indicadores respondem mesmo com tudo fora do ar', len(cg.get(f'{M}/analise-precos/indicadores/').json()['indicadores']) == 3)

        print('== CONFIGURAÇÕES ==')
        t('só o SUPERADMIN configura', cg.get(f'{M}/configuracoes/').status_code == 403 and cd.get(f'{M}/configuracoes/').status_code == 403
          and cg.post(f'{M}/configuracoes/', {'acao': 'acesso', 'user': fora.pk, 'papel': 'GESTOR'}, content_type='application/json').status_code == 403
          and not AcessoCompras.objects.filter(user=fora).exists())
        j = cs.get(f'{M}/configuracoes/').json()
        t('grupos e pessoas', j['grupos'][0]['id'] == 'zz1@g.us' and gestor.pk in [x['pessoa']['id'] for x in j['acessos']]
          and gestor.pk not in [x['id'] for x in j['candidatos']] and fora.pk in [x['id'] for x in j['candidatos']])
        r = cs.post(f'{M}/configuracoes/', {'acao': 'grupo', 'grupo_lista': 'zz1@g.us'}, content_type='application/json')
        t('grupo escolhido, com o nome da lista', r.status_code == 200 and ConfigCompras.atual().grupo_nome == 'ZZ Compras', r.content)
        t('remoteJid errado: 400', cs.post(f'{M}/configuracoes/', {'acao': 'grupo', 'grupo_digitado': '123'}, content_type='application/json').status_code == 400)
        cs.post(f'{M}/configuracoes/', {'acao': 'acesso', 'user': fora.pk, 'papel': 'GESTOR'}, content_type='application/json')
        t('pessoa liberada entra', cf.get(f'{M}/').status_code == 200)
        cs.post(f'{M}/configuracoes/', {'acao': 'remover', 'acesso': fora.acesso_compras.pk}, content_type='application/json')
        t('pessoa tirada sai', cf.get(f'{M}/').status_code == 403)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
