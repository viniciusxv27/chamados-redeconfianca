"""API do app — Cartões (/api/mobile/v1/m/cartoes/), o /cartoes/ do portal no celular (10/12/2026).

- Entrada: can_access_cartoes (SUPERADMIN, lista AcessoCartoes, responsável por cartão ativo); quem está na
  lista vê todos, cria e lança, mas não mexe na lista; o responsável só vê e lança no seu.
- Criar cartão, inativar/reativar e trocar o responsável (com CartaoHistorico) pelas views da web.
- Lançar gasto com comprovante (foto/PDF) e a IA do comprovante (analyze_expense dublada).
- Fatura Itaú: conciliação geral (vários cartões) e por cartão com a leitura dublada (ler_fatura), guardada
  por pessoa no cache; exportações por link assinado.
- Acessos: só o SUPERADMIN libera e tira.
Rotas montadas por urlconf de teste (o módulo ainda não está no api_mobile/urls.py). Storage em memória,
cache LocMem, push/IA/chamado/aviso dublados; tudo numa transação desfeita.
"""
import io
import json
import os
import sys
import types
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-cartoes-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import include, path  # noqa: E402
from django.utils import timezone  # noqa: E402
from PIL import Image  # noqa: E402

from cartoes import views as cartoes_views  # noqa: E402
from cartoes.models import AcessoCartoes, Cartao, CartaoHistorico, Gasto, GastoComprovante  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/cartoes'

urls_teste = types.ModuleType('zz_urls_api_cartoes')
urls_teste.urlpatterns = [path('api/mobile/v1/m/cartoes/', include('api_mobile.modulos.cartoes'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)
sys.modules['zz_urls_api_cartoes'] = urls_teste


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def foto(nome='nota.png'):
    buf = io.BytesIO()
    Image.new('RGB', (60, 40), (124, 58, 237)).save(buf, 'PNG')
    return SimpleUploadedFile(nome, buf.getvalue(), content_type='image/png')


def pdf(nome='fatura.pdf'):
    return SimpleUploadedFile(nome, b'%PDF-1.4\n% ZZ fatura de teste\n', content_type='application/pdf')


IA = {'valor': '128.90', 'estabelecimento': 'ZZ Papelaria', 'documento': '', 'data': '', 'categoria': 'Material de escritório',
      'descricao': 'ZZ canetas e papel', 'parcelas': 1, 'itens': [{'produto': 'Caneta', 'quantidade': 2, 'valor_unitario': 5,
                                                                  'valor_total': 10}],
      'tentativas': 2, 'faltou': []}

for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
chamados = []
avisados = []
marcador = transaction.atomic()
marcador.__enter__()
try:
    with override_settings(ROOT_URLCONF='zz_urls_api_cartoes'), \
            mock.patch.object(Gasto._meta.get_field('foto'), 'storage', memoria), \
            mock.patch.object(GastoComprovante._meta.get_field('arquivo'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch.object(cartoes_views, 'enviar_texto', side_effect=AssertionError('WhatsApp não pode sair no teste')), \
            mock.patch.object(cartoes_views, 'abrir_chamado_do_gasto', side_effect=lambda c, g, u: chamados.append(g.pk)), \
            mock.patch.object(cartoes_views, '_notify_acesso', side_effect=lambda p, q: avisados.append(p.pk)), \
            mock.patch.object(cartoes_views, 'analyze_expense', return_value=dict(IA)) as ia_mock:
        setor = Sector.objects.create(name='ZZ Setor Cartões App')

        def novo(apelido, hierarquia='PADRAO'):
            return User.objects.create_user(
                username=f'zzcart.{apelido}', email=f'zzcart.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZCart{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

        chefe, gestora, dono, novo_dono, estranho = (novo('chefe', 'SUPERADMIN'), novo('gestora'), novo('dono'),
                                                     novo('novodono'), novo('estranho'))
        AcessoCartoes.objects.create(user=gestora, liberado_por=chefe)
        meu = Cartao.objects.create(apelido='ZZ Compras', first4='4111', last4='9871', responsavel=dono,
                                    validade_mes=12, validade_ano=2030, bandeira='VISA')
        outro = Cartao.objects.create(apelido='ZZ Viagens', first4='5555', last4='9872', responsavel=gestora,
                                      validade_mes=11, validade_ano=2031, bandeira='MASTERCARD')
        hoje = timezone.localdate()
        Gasto.objects.create(cartao=meu, criado_por=dono, valor=Decimal('50.00'), data_gasto=hoje,
                             estabelecimento='ZZ POSTO', categoria_gasto='Combustível', descricao='ZZ gasolina')
        Gasto.objects.create(cartao=outro, criado_por=gestora, valor=Decimal('300.00'), data_gasto=hoje,
                             estabelecimento='ZZ HOTEL', categoria_gasto='Hospedagem', descricao='ZZ hotel')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cc, cg, cd, cn, ce = (entrar(u) for u in (chefe, gestora, dono, novo_dono, estranho))

        print('== ENTRADA E PAINEL ==')
        from api_mobile.modulos import pode_entrar
        t('gate = can_access_cartoes (SUPERADMIN, lista, responsável)', pode_entrar(chefe, 'cartoes')
          and pode_entrar(gestora, 'cartoes') and pode_entrar(dono, 'cartoes') and not pode_entrar(estranho, 'cartoes'))
        t('quem não tem acesso: 403', ce.get(f'{M}/').status_code == 403)
        r = cd.get(f'{M}/')
        j = r.json()
        t('responsável vê só o dele e não gere', r.status_code == 200 and [c['id'] for c in j['cartoes']] == [meu.pk]
          and j['pode_gerir'] is False and j['is_superadmin'] is False, (r.status_code, j.get('cartoes')))
        t('números do período (total, sem comprovante)', j['resumo']['total'] == 50.0 and j['resumo']['quantidade'] == 1
          and j['resumo']['sem_comprovante'] == 1 and j['cartoes'][0]['total'] == 50.0, j.get('resumo'))
        r = cg.get(f'{M}/')
        j = r.json()
        ids = {c['id'] for c in j['cartoes']}
        t('quem está na lista vê todos e gere (sem ser SUPERADMIN)', {meu.pk, outro.pk} <= ids and j['pode_gerir'] is True
          and j['is_superadmin'] is False, j.get('pode_gerir'))
        r = cg.get(f'{M}/', {'q': 'ZZ Viagens'})
        t('busca recorta os cartões', [c['id'] for c in r.json()['cartoes']] == [outro.pk])
        r = cg.get(f'{M}/opcoes/')
        j = r.json()
        t('opções: pessoas (para quem gere), bandeiras, categorias, 24 parcelas', r.status_code == 200
          and any(p['id'] == novo_dono.pk for p in j['pessoas']) and j['parcelas_max'] == 24
          and 'Combustível' in j['categorias'] and {b['valor'] for b in j['bandeiras']} >= {'VISA', 'ELO'})
        t('opções do responsável: sem a lista de pessoas', cd.get(f'{M}/opcoes/').json()['pessoas'] == [])

        print('\n== CRIAR CARTÃO ==')
        r = cd.post(f'{M}/novo/', {'first4': '1234', 'last4': '5678'}, content_type='application/json')
        t('responsável não cria: 403', r.status_code == 403)
        r = cg.post(f'{M}/novo/', {'first4': '12', 'last4': '5678', 'bandeira': 'VISA'}, content_type='application/json')
        t('erros da web voltam em 400', r.status_code == 400 and any('4 primeiros' in e for e in r.json()['erros']), r.content[:300])
        r = cg.post(f'{M}/novo/', {'apelido': 'ZZ Novo', 'first4': '4000', 'last4': '9873', 'responsavel': dono.pk,
                                   'bandeira': 'ELO', 'validade_mes': 5, 'validade_ano': 2032}, content_type='application/json')
        j = r.json()
        t('quem está na lista cria: 201 com o cartão', r.status_code == 201 and j['cartao']['last4'] == '9873'
          and j['mensagem'] == 'Cartão criado com sucesso.', (r.status_code, j))
        criado = Cartao.objects.get(pk=j['cartao']['id'])
        t('histórico "Cartão criado" gravado', CartaoHistorico.objects.filter(cartao=criado, evento='CRIADO', por=gestora).exists())

        print('\n== EXTRATO, INATIVAR E RESPONSÁVEL ==')
        t('responsável não abre o cartão de outro: 403', cd.get(f'{M}/{outro.pk}/').status_code == 403)
        r = cd.get(f'{M}/{meu.pk}/')
        j = r.json()
        t('extrato do responsável', r.status_code == 200 and j['resumo']['quantidade'] == 1 and j['gastos'][0]['estabelecimento'] == 'ZZ POSTO'
          and j['pode_gerir'] is False and j['por_categoria'][0]['categoria'] == 'Combustível', (r.status_code, j.get('resumo')))
        t('responsável não inativa: 403', cd.post(f'{M}/{meu.pk}/ativo/', {'ativo': False}, content_type='application/json').status_code == 403)
        r = cg.post(f'{M}/{criado.pk}/ativo/', {'ativo': False, 'motivo': 'ZZ perdido'}, content_type='application/json')
        criado.refresh_from_db()
        t('inativar pela view da web', r.status_code == 200 and criado.ativo is False and r.json()['cartao']['ativo'] is False
          and 'inativado' in r.json()['mensagem'], r.content[:300])
        r = cg.post(f'{M}/{criado.pk}/ativo/', {'ativo': True}, content_type='application/json')
        criado.refresh_from_db()
        t('reativar', r.status_code == 200 and criado.ativo is True)
        r = cg.post(f'{M}/{criado.pk}/responsavel/', {'responsavel': dono.pk}, content_type='application/json')
        t('mesma pessoa: 400 com a frase da web', r.status_code == 400 and 'já é a responsável' in r.json()['erro'], r.content[:200])
        r = cg.post(f'{M}/{criado.pk}/responsavel/', {'responsavel': novo_dono.pk, 'motivo': 'ZZ troca'}, content_type='application/json')
        criado.refresh_from_db()
        t('troca o responsável', r.status_code == 200 and criado.responsavel_id == novo_dono.pk
          and r.json()['cartao']['responsavel']['id'] == novo_dono.pk, r.content[:300])
        j = cg.get(f'{M}/{criado.pk}/').json()
        t('histórico no extrato (troca, reativado, inativado, criado)', [h['evento'] for h in j['historico']][:4]
          == ['RESPONSAVEL', 'REATIVADO', 'INATIVADO', 'CRIADO'] and j['historico'][0]['motivo'] == 'ZZ troca', j.get('historico'))
        t('quem deixou de ser responsável perde o cartão', cd.get(f'{M}/{criado.pk}/').status_code == 403)
        r = cd.get(f'{M}/{meu.pk}/exportar/')
        url = r.json().get('url', '')
        t('exportar extrato: link assinado absoluto', r.status_code == 200 and '/api/mobile/v1/arquivo/' in url, r.content[:200])
        r = Client().get(url.replace('http://testserver', ''))
        t('planilha do extrato baixa (xlsx)', r.status_code == 200 and 'spreadsheetml' in r['Content-Type']
          and b''.join(r.streaming_content)[:2] == b'PK', r.status_code)

        print('\n== GASTO E IA DO COMPROVANTE ==')
        r = ce.post(f'{M}/{meu.pk}/gasto/analisar/', {'manual_text': 'x'})
        t('analisar sem acesso: 403', r.status_code == 403)
        r = cd.post(f'{M}/{meu.pk}/gasto/analisar/', {'foto': [foto('a.png'), pdf('b.pdf')], 'manual_text': 'ZZ canetas', 'mercadinho': '1'})
        j = r.json()
        chamada = ia_mock.call_args
        t('IA da web: campos voltam como no fetch da tela', r.status_code == 200 and j['valor'] == '128.90'
          and j['categoria'] == 'Material de escritório' and j['tentativas'] == 2, (r.status_code, j))
        t('os dois comprovantes vão juntos para a IA (PDF reconhecido) e o mercadinho', chamada is not None
          and [m for _b, m in chamada.kwargs['anexos']] == ['image/png', 'application/pdf'] and chamada.kwargs['mercadinho'] is True
          and chamada.kwargs['manual_text'] == 'ZZ canetas', chamada)
        r = cd.post(f'{M}/{meu.pk}/gasto/', {'valor': '0', 'parcelas': '1', 'descricao': 'x'})
        t('valor inválido: 400 com a frase da web', r.status_code == 400 and 'valor válido' in r.json()['erro'], r.content[:300])
        r = cd.post(f'{M}/{meu.pk}/gasto/', {'valor': '128,90', 'parcelas': '3', 'descricao': 'ZZ canetas e papel',
                                            'estabelecimento': 'ZZ Papelaria', 'categoria_gasto': 'combustivel',
                                            'data_gasto': (hoje - timedelta(days=1)).isoformat(), 'mercadinho': 'true',
                                            'itens_json': '[{"produto": "Caneta", "quantidade": 2, "valor_unitario": 5}]',
                                            'ia_dados': '{"tentativas": 2}', 'foto': [foto('nota.png'), pdf('recibo.pdf')]})
        j = r.json()
        t('lança o gasto: 201 com o gasto pronto', r.status_code == 201 and j['gasto']['valor'] == 128.9
          and j['gasto']['parcelas'] == 3 and j['gasto']['mercadinho'] is True, (r.status_code, r.content[:400]))
        g = Gasto.objects.get(pk=j['gasto']['id'])
        t('categoria com a grafia de sempre; itens e IA guardados', g.categoria_gasto == 'Combustível'
          and g.itens[0]['valor_total'] == 10 and g.ia_dados == {'tentativas': 2} and g.criado_por_id == dono.pk, (g.categoria_gasto, g.itens))
        t('dois comprovantes como vieram (imagem e PDF)', [c.content_type for c in g.comprovantes.all()] == ['image/png', 'application/pdf']
          and len(j['gasto']['comprovantes']) == 2 and j['gasto']['comprovantes'][1]['pdf'] is True)
        t('o chamado é aberto pelo mesmo caminho da web', chamados == [g.pk])
        r = Client().get(j['gasto']['comprovantes'][1]['url'].replace('http://testserver', ''))
        t('comprovante abre pelo link assinado', r.status_code == 200 and r['Content-Type'] == 'application/pdf'
          and b''.join(r.streaming_content).startswith(b'%PDF'), r.status_code)
        r = cd.post(f'{M}/{outro.pk}/gasto/', {'valor': '10', 'parcelas': '1', 'descricao': 'x'})
        t('lançar no cartão de outro: 403', r.status_code == 403)
        r = cg.post(f'{M}/{meu.pk}/gasto/', {'valor': '10', 'parcelas': '1', 'descricao': 'ZZ gestora lança'})
        t('quem está na lista lança em qualquer cartão', r.status_code == 201 and r.json()['gasto']['lancado_por'].startswith('ZZCartGestora'))

        print('\n== COMPRA DO MERCADINHO MISTURADA (16/12/2026) ==')
        itens = [{'produto': 'ZZ Fone', 'quantidade': 1, 'valor_unitario': 60, 'mercadinho': True},
                 {'produto': 'ZZ Toner', 'quantidade': 1, 'valor_unitario': 40, 'mercadinho': False}]
        r = cd.post(f'{M}/{meu.pk}/gasto/', {'valor': '90', 'parcelas': '1', 'descricao': 'ZZ fone e toner', 'mercadinho': '1',
                                            'itens_json': json.dumps(itens)})
        gj = r.json().get('gasto') or {}
        sep = gj.get('separacao') or {}
        t('lança com a marca: o valor sai dividido na proporção (desconto entra)', r.status_code == 201
          and sep.get('mercadinho') == 54.0 and sep.get('outros') == 36.0 and sep.get('n_mercadinho') == 1
          and sep.get('n_outros') == 1 and gj.get('pode_separar') is True, (r.status_code, r.content[:400]))
        gm = Gasto.objects.get(pk=gj['id']) if gj.get('id') else None
        t('a marca fica gravada em cada item', gm is not None and [i.get('mercadinho') for i in gm.itens] == [True, False], gm and gm.itens)
        r = ce.post(f'{M}/gasto/{gj.get("id", 0)}/itens/', {'fora': []}, content_type='application/json')
        t('separar no cartão de outra pessoa: 403', r.status_code == 403, r.status_code)
        r = cd.post(f'{M}/gasto/{gj.get("id", 0)}/itens/', {'fora': [0]}, content_type='application/json')
        sep = (r.json().get('gasto') or {}).get('separacao') or {}
        gm.refresh_from_db()
        t('depois de lançado: troca o que é do Mercadinho', r.status_code == 200 and [i['mercadinho'] for i in gm.itens] == [False, True]
          and sep.get('mercadinho') == 36.0, (r.status_code, r.content[:300]))
        r = cd.post(f'{M}/gasto/{gj.get("id", 0)}/itens/', {'fora': []}, content_type='application/json')
        t('tudo do Mercadinho de novo: sem separação', r.status_code == 200 and r.json()['gasto']['separacao'] is None, r.content[:300])
        r = cd.post(f'{M}/{meu.pk}/gasto/', {'valor': '20', 'parcelas': '1', 'descricao': 'ZZ papelaria comum',
                                            'itens_json': json.dumps(itens)})
        gs = r.json().get('gasto') or {}
        r = cd.post(f'{M}/gasto/{gs.get("id", 0)}/itens/', {'fora': [0]}, content_type='application/json')
        t('gasto fora do Mercadinho não separa: 400 com a frase da web', gs.get('pode_separar') is False and r.status_code == 400
          and 'Mercadinho' in r.json().get('erro', ''), r.content[:200])

        r = cd.post(f'{M}/{meu.pk}/gasto/', {'valor': '15', 'parcelas': '1', 'descricao': 'ZZ brinde do Mercadinho'})
        t('descrição que fala em Mercadinho já marca o gasto (app sem a caixa marcada)', r.status_code == 201
          and r.json()['gasto']['mercadinho'] is True, r.content[:300])

        print('\n== FATURA (LEITURA DUBLADA) ==')
        ref = hoje.replace(day=1)

        def lanc(final, valor, estab, dia_=hoje, internacional=False, iof=False):
            return {'last4': final, 'data': dia_, 'valor': Decimal(valor), 'estabelecimento': estab, 'parcela': '',
                    'categoria': '', 'cidade': '', 'detalhe': '', 'internacional': internacional, 'iof': iof}

        LEITURA = {
            'lancamentos': [lanc('9871', '50.00', 'ZZ POSTO'), lanc('9871', '77.00', 'ZZ PADARIA'),
                            lanc('9872', '300.00', 'ZZ HOTEL'), lanc('9872', '20.00', 'ZZ APP', internacional=True),
                            lanc('0001', '15.00', 'ZZ SEM CADASTRO')],
            'cartoes': {
                '9871': {'nome': 'ZZ DONO', 'declarado': Decimal('127.00'), 'declarado_nacional': Decimal('127.00'),
                         'declarado_internacional': None, 'lido': Decimal('127.00'), 'lido_nacional': Decimal('127.00'),
                         'lido_internacional': Decimal('0'), 'lancamentos': 2, 'internacionais': 0, 'confere': True,
                         'diferenca': Decimal('0')},
                '9872': {'nome': 'ZZ GESTORA', 'declarado': Decimal('320.00'), 'declarado_nacional': Decimal('300.00'),
                         'declarado_internacional': Decimal('20.00'), 'lido': Decimal('320.00'), 'lido_nacional': Decimal('300.00'),
                         'lido_internacional': Decimal('20.00'), 'lancamentos': 2, 'internacionais': 1, 'confere': True,
                         'diferenca': Decimal('0')},
                '0001': {'nome': 'ZZ OUTRO', 'declarado': Decimal('15.00'), 'declarado_nacional': Decimal('15.00'),
                         'declarado_internacional': None, 'lido': Decimal('15.00'), 'lido_nacional': Decimal('15.00'),
                         'lido_internacional': Decimal('0'), 'lancamentos': 1, 'internacionais': 0, 'confere': True,
                         'diferenca': Decimal('0')},
            },
            'referencia': ref, 'vencimento': ref + timedelta(days=9), 'emissao': None,
            'total_declarado': Decimal('470.00'), 'total_lido': Decimal('462.00'), 'confere_total': False, 'confere': True,
        }

        def leitura_falsa(arquivo, referencia=None):
            from copy import deepcopy
            return deepcopy(LEITURA)

        with mock.patch('api_mobile.modulos.cartoes_fatura.ler_fatura', side_effect=leitura_falsa):
            t('conciliação geral: responsável não entra (403)', cd.get(f'{M}/fatura/').status_code == 403)
            r = cg.get(f'{M}/fatura/')
            t('sem fatura lida: geral vazia', r.status_code == 200 and r.json()['geral'] is None)
            t('sem PDF: 400', cg.post(f'{M}/fatura/', {}).status_code == 400)
            r = cg.post(f'{M}/fatura/', {'fatura': pdf()})
            j = r.json()
            finais = {f['final']: f for f in j.get('geral', {}).get('finais', [])} if r.status_code == 200 else {}
            t('lê a fatura com vários cartões', r.status_code == 200 and set(finais) == {'9871', '9872', '0001'}, (r.status_code, r.content[:300]))
            t('aviso quando a soma não bate com o total declarado', j.get('avisos') and '470.00' in j['avisos'][0], j.get('avisos'))
            t('cada final no seu cartão; o sem cadastro fica sem cartão', finais['9871']['cartao']['id'] == meu.pk
              and finais['0001']['cartao'] is None and j['geral']['total_nao_cadastrados'] == 15.0, finais.get('0001'))
            t('internacional + IOF lidos no final 9872', finais['9872']['leitura']['lido_internacional'] == 20.0
              and finais['9872']['leitura']['internacionais'] == 1)
            t('conciliação do 9871: POSTO conferido, PADARIA não lançada', finais['9871']['relatorio']['contagem']['conferido'] == 1
              and finais['9871']['relatorio']['contagem']['nao_lancado'] == 1, finais['9871'].get('relatorio'))
            t('painel avisa que há fatura lida', cg.get(f'{M}/').json()['tem_fatura_lida'] is True)
            r = cg.get(f'{M}/fatura/')
            t('a fatura fica guardada para a pessoa (GET devolve de novo)', r.json()['geral'] and r.json()['geral']['arquivo'] == 'fatura.pdf')
            r = cg.get(f'{M}/fatura/exportar/')
            r2 = Client().get(r.json()['url'].replace('http://testserver', ''))
            t('exportar a geral: xlsx pelo link', r.status_code == 200 and r2.status_code == 200
              and 'spreadsheetml' in r2['Content-Type'], (r.status_code, r2.status_code))
            r = cg.get(f'{M}/{meu.pk}/fatura/', {'geral': '1'})
            j = r.json()
            linhas = j['conciliacao']['relatorio']['linhas'] if j.get('conciliacao') else []
            t('detalhar um cartão da geral sem subir o PDF', r.status_code == 200 and len(linhas) >= 2
              and {o['final'] for o in j['conciliacao']['outros_cartoes']} == {'9872', '0001'}, (r.status_code, r.content[:300]))
            t('linha conferida traz a fatura e o gasto do portal', any(l['situacao'] == 'conferido' and l['gasto']
                                                                     and l['fatura']['estabelecimento'] == 'ZZ POSTO' for l in linhas))
            r = cd.post(f'{M}/{meu.pk}/fatura/', {'fatura': pdf()})
            t('responsável concilia o próprio cartão', r.status_code == 200 and r.json()['conciliacao']['relatorio']['total_fatura'] == 127.0, r.content[:300])
            t('…mas a fatura inteira não fica guardada para ele (não gere)', cd.get(f'{M}/').json()['tem_fatura_lida'] is False)
            r = cd.get(f'{M}/{meu.pk}/fatura/')
            t('a última conciliação do cartão volta no GET', r.json()['conciliacao'] is not None)
            r = cd.get(f'{M}/{meu.pk}/fatura/exportar/')
            r2 = Client().get(r.json()['url'].replace('http://testserver', ''))
            t('exportar a conciliação do cartão', r.status_code == 200 and r2.status_code == 200 and 'spreadsheetml' in r2['Content-Type'])
            r = cd.post(f'{M}/{criado.pk}/fatura/', {'fatura': pdf()})
            t('cartão alheio: 403', r.status_code == 403)
            r = cg.post(f'{M}/{criado.pk}/fatura/', {'fatura': pdf()})
            t('final que não está na fatura: 400 com os finais encontrados', r.status_code == 400 and '0001, 9871, 9872' in r.json()['erro'], r.content[:300])
            t('limpar: só SUPERADMIN', cg.post(f'{M}/fatura/limpar/', {}, content_type='application/json').status_code == 403)
            cc.post(f'{M}/fatura/', {'fatura': pdf()})
            r = cc.post(f'{M}/fatura/limpar/', {}, content_type='application/json')
            t('SUPERADMIN limpa a dele', r.status_code == 200 and cc.get(f'{M}/fatura/').json()['geral'] is None)
        with mock.patch('api_mobile.modulos.cartoes_fatura.ler_fatura', side_effect=ValueError('PDF quebrado')):
            r = cg.post(f'{M}/fatura/', {'fatura': pdf()})
            t('PDF ilegível: 400 com a frase da web', r.status_code == 400 and 'Não consegui ler esta fatura' in r.json()['erro'])

        print('\n== ACESSOS ==')
        t('quem está na lista não mexe na lista (403)', cg.get(f'{M}/acessos/').status_code == 403)
        r = cc.get(f'{M}/acessos/')
        t('SUPERADMIN vê a lista', r.status_code == 200 and any(a['pessoa']['id'] == gestora.pk for a in r.json()['acessos']))
        r = cc.post(f'{M}/acessos/', {'user': dono.pk, 'observacao': 'ZZ financeiro'}, content_type='application/json')
        t('libera alguém (aviso no sino)', r.status_code == 200 and AcessoCartoes.objects.filter(user=dono).exists()
          and avisados == [dono.pk], r.content[:300])
        r = cc.post(f'{M}/acessos/', {'user': dono.pk}, content_type='application/json')
        t('de novo: 400 "já estava na lista"', r.status_code == 400 and 'já estava' in r.json()['erro'])
        r = cc.post(f'{M}/acessos/', {'user': chefe.pk}, content_type='application/json')
        t('SUPERADMIN não entra na lista', r.status_code == 400 and 'SUPERADMIN' in r.json()['erro'])
        t('liberado passa a ver todos', {meu.pk, outro.pk} <= {c['id'] for c in cd.get(f'{M}/').json()['cartoes']})
        acesso = AcessoCartoes.objects.get(user=dono)
        r = cc.post(f'{M}/acessos/{acesso.pk}/remover/')
        t('tira da lista', r.status_code == 200 and not AcessoCartoes.objects.filter(user=dono).exists(), r.content[:200])
        t('remover: quem não é SUPERADMIN leva 403',
          cg.post(f'{M}/acessos/{AcessoCartoes.objects.get(user=gestora).pk}/remover/').status_code == 403)
        print('\n== GASTO DO MERCADINHO (compras, conversão e taxas) ==')
        from cartoes.models import ConfigMercadinho
        from prizes.models import Prize, Redemption
        ConfigMercadinho.objects.all().delete()
        premio = Prize.objects.create(**{'name': 'ZZCart Tênis raro', 'description': 'x', 'value_cs': 550, 'stock': 5,
                                         'created_by': chefe})
        compra = Redemption.objects.create(user=dono, prize=premio, status='PENDENTE', original_value=550, final_value=550)
        r = cc.get(f'{M}/mercadinho/resgates/', {'q': str(compra.pk)})
        j = r.json()
        t('busca pelo ID, com as taxas padrão', r.status_code == 200 and [x['id'] for x in j['resgates']] == [compra.pk]
          and j['taxas'] == {'fora': 5.5, 'rede': 5.0} and j['pode_mudar_taxas'], r.content[:300])
        t('busca sem acento pelo prêmio', any(x['id'] == compra.pk for x in cc.get(
            f'{M}/mercadinho/resgates/', {'q': 'zzcart tenis'}).json()['resgates']))
        r = cc.post(f'{M}/{outro.pk}/gasto/', {'valor': '100', 'parcelas': '1', 'descricao': 'ZZ tênis', 'mercadinho': '1',
                                               'resgates_json': json.dumps([{'id': compra.pk, 'rede': False}])})
        g = r.json().get('gasto') or {}
        t('o gasto guarda a compra, o comprador e a conversão', r.status_code == 201 and len(g.get('resgates', [])) == 1
          and g['resgates'][0]['confiancas'] == 550 and g['resgates'][0]['valor_reais'] == 100.0, r.content[:400])
        j = cc.get(f'{M}/mercadinho/resgates/', {'q': str(compra.pk)}).json()
        t('avisa que a compra já está em outro gasto', j['resgates'][0]['outro_gasto'] == g.get('id'), j)
        r = cc.post(f'{M}/{outro.pk}/gasto/', {'valor': '10', 'parcelas': '1', 'descricao': 'ZZ', 'mercadinho': '1',
                                               'resgates_json': json.dumps([{'id': 999999999, 'rede': False}])})
        t('compra inexistente: 400', r.status_code == 400 and 'não encontrada' in r.json()['erro'], r.content[:200])
        t('taxa: só o SUPERADMIN', cg.post(f'{M}/mercadinho/taxas/', {'fora': '6', 'rede': '5'}).status_code == 403
          and not cg.get(f'{M}/mercadinho/resgates/').json()['pode_mudar_taxas'])
        t('taxa inválida: 400', cc.post(f'{M}/mercadinho/taxas/', {'fora': '0', 'rede': '5'}).status_code == 400)
        r = cc.post(f'{M}/mercadinho/taxas/', {'fora': '6,00', 'rede': '5,25'})
        t('SUPERADMIN muda a conversão', r.status_code == 200 and r.json()['taxas'] == {'fora': 6.0, 'rede': 5.25}, r.content)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
