"""API do app — Acompanhamento de Fibras (/api/mobile/v1/m/acompanhamento_fibras/), 02/12/2026.

O /acompanhamento-fibras/ da web no app, com o mesmo acesso (SUPERADMIN; gerente só depois da liberação e só
as fibras da loja dele): Kanban (período, loja, busca, "Ver mais"), liberar/bloquear, ficha, Tratar Fibra
(suporte "SUPORTE FIXA" sem duplicar) e o chat do suporte da tratativa.

Enquanto a chave não está em api_mobile/urls.py, o teste monta a rota sozinho (só na memória).
Cache LocMem, push e rede trocados por mock; tudo numa transação desfeita.
"""
import os
import sys
from datetime import date, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-acf-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import clear_url_caches, include, path, resolve  # noqa: E402
from django.urls.exceptions import Resolver404  # noqa: E402

import api_mobile.urls as rotas_app  # noqa: E402
from acompanhamento_fibras.models import ConfiguracaoAcompanhamento, TratativaFibra  # noqa: E402
from fibras.models import Fibra  # noqa: E402
from projects.models_chat import SupportChat, SupportChatMessage  # noqa: E402
from users.models import Sector  # noqa: E402

BASE = '/api/mobile/v1'
M = f'{BASE}/m/acompanhamento_fibras'
try:
    resolve(f'{M}/')
except Resolver404:
    rotas_app.urlpatterns.append(path('m/acompanhamento_fibras/', include('api_mobile.modulos.acompanhamento_fibras')))
    clear_url_caches()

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


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch('api_mobile.push._enfileirar'), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'request', sem_rede):
        alfa = Sector.objects.create(name='Loja ZZACF Alfa')
        beta = Sector.objects.create(name='Loja ZZACF Beta')

        def novo(apelido, hierarquia='PADRAO', cargo='', setor=None):
            return User.objects.create_user(
                username=f'zzacf.{apelido}', email=f'zzacf.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZAcf{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia,
                job_title=cargo)

        chefe = novo('chefe', 'SUPERADMIN', 'Diretor')
        gerente = novo('gerente', 'PADRAO', 'GERENTE DE VENDAS', alfa)
        gerente2 = novo('gerente2', 'PADRAO', 'Gerente Operacional', alfa)
        gerente_beta = novo('gerentebeta', 'PADRAO', 'Gerente de Loja', beta)
        consultor = novo('consultor', 'PADRAO', 'CONSULTOR DE VENDAS', alfa)

        hoje = date.today()

        def fibra(numero, pdv, status, dias=3, **kw):
            return Fibra.objects.create(numero_da_venda=f'ZZACF{numero}', pdv=pdv, status=status,
                                        cliente=f'ZZACF Cliente {numero}', data_da_venda=hoje - timedelta(days=dias),
                                        plano='Vivo Fibra 500', valor=99.9, **kw)

        f1 = fibra('1001', 'ZZACF ALFA', 'agendado', cpf='12345678909', data_agendamento=hoje + timedelta(days=2),
                   retorno_myrella='Técnico confirmado')
        f2 = fibra('1002', 'ZZACF ALFA', 'pendente_tecnica')
        f3 = fibra('1003', 'ZZACF ALFA', 'instalado', dias=200)
        f4 = fibra('2001', 'ZZACF BETA', 'problema')

        # Começa bloqueado para os gerentes (o estado real do banco não importa: tudo é desfeito).
        ConfiguracaoAcompanhamento.objects.all().delete()
        from acompanhamento_fibras.permissoes import limpar_cache
        limpar_cache()

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cchefe, cger, cger2, cbeta, ccons = (entrar(u) for u in (chefe, gerente, gerente2, gerente_beta, consultor))

        print('== QUEM ENTRA ==')
        from api_mobile.modulos.acompanhamento_fibras import pode_entrar
        t('SUPERADMIN entra de saída', pode_entrar(chefe))
        t('gerente fica fora antes da liberação', not pode_entrar(gerente))
        t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))
        t('gerente antes da liberação: 403', cger.get(f'{M}/').status_code == 403)

        print('\n== KANBAN (SUPERADMIN) ==')
        r = cchefe.get(f'{M}/', {'loja': 'ZZACF ALFA'})
        j = r.json()
        t('abre: 200, vê as lojas e é SUPERADMIN', r.status_code == 200 and j['superadmin'] and 'ZZACF ALFA' in j['lojas']
          and 'ZZACF BETA' in j['lojas'], (r.status_code, str(j)[:300]))
        ids = {c['id'] for col in j['colunas'] for c in col['itens']}
        t('filtro de loja: só as da Alfa no período padrão (60 dias)', f1.id in ids and f2.id in ids and f4.id not in ids
          and f3.id not in ids and j['periodo'] == '60' and j['total'] == 2, (ids, j.get('total')))
        t('colunas com os status, sem "Pendente (reclassificar)" vazio',
          {'agendado', 'pendente_tecnica', 'instalado'} <= {c['chave'] for c in j['colunas']}
          and 'pendente' not in {c['chave'] for c in j['colunas']})
        cartao = next(c for col in j['colunas'] for c in col['itens'] if c['id'] == f1.id)
        t('cartão com cliente, venda, agendamento e sem suporte', cartao['cliente'] == 'ZZACF Cliente 1001'
          and cartao['venda'] == 'ZZACF1001' and cartao['agendamento'] == (hoje + timedelta(days=2)).isoformat()
          and cartao['suporte_aberto'] is None, cartao)
        lib = j['liberacao']
        t('liberação: bloqueado e resumo dos gerentes', lib and lib['liberado'] is False
          and lib['gerentes']['total'] >= 3 and lib['gerentes']['com_loja'] >= 3, lib)
        j = cchefe.get(f'{M}/', {'loja': 'ZZACF ALFA', 'periodo': 'tudo'}).json()
        t('"Tudo" traz a de 200 dias', any(c['id'] == f3.id for col in j['colunas'] for c in col['itens']))
        j = cchefe.get(f'{M}/', {'periodo': 'tudo', 'q': 'ZZACF Cliente 1002'}).json()
        ids = {c['id'] for col in j['colunas'] for c in col['itens']}
        t('busca por cliente', ids == {f2.id}, ids)
        j = cchefe.get(f'{M}/', {'periodo': 'xx', 'loja': 'ZZACF ALFA', 'q': '123.456.789'}).json()
        t('período inválido volta a 60 e busca pelo CPF (5+ dígitos)', j['periodo'] == '60'
          and {c['id'] for col in j['colunas'] for c in col['itens']} == {f1.id}, j.get('periodo'))

        print('\n== LIBERAR ==')
        r = cger.post(f'{M}/liberacao/', {'liberar': True}, content_type='application/json')
        t('gerente não libera (não entra no módulo)', r.status_code == 403
          and not ConfiguracaoAcompanhamento.objects.filter(liberado_gerentes=True).exists())
        r = cchefe.post(f'{M}/liberacao/', {'liberar': True}, content_type='application/json')
        t('SUPERADMIN libera pela view', r.status_code == 200 and r.json()['liberado'] is True
          and 'Liberado' in r.json()['mensagem'] and ConfiguracaoAcompanhamento.objects.get().liberado_gerentes,
          (r.status_code, r.content[:200]))
        # 09/12/2026: consultor também entra, mas só com as vendas dele (aqui ele não tem nenhuma).
        t('gerente e consultor passam a entrar', pode_entrar(gerente) and pode_entrar(consultor))
        r = ccons.get(f'{M}/')
        t('consultor: 200 e nenhuma venda de outro', r.status_code == 200
          and not any(c['id'] in (f1.id, f2.id) for col in r.json().get('colunas', []) for c in col['itens']))
        j = cchefe.get(f'{M}/', {'loja': 'ZZACF ALFA'}).json()
        t('o SUPERADMIN vê quem liberou', j['liberacao']['liberado'] and j['liberacao']['por'] == 'ZZAcfChefe Teste'
          and j['liberacao']['em'], j['liberacao'])

        print('\n== KANBAN (GERENTE) ==')
        r = cger.get(f'{M}/', {'loja': 'ZZACF BETA', 'periodo': 'tudo'})
        j = r.json()
        ids = {c['id'] for col in j['colunas'] for c in col['itens']}
        t('gerente vê só a loja dele (a loja do pedido é ignorada)', r.status_code == 200 and ids == {f1.id, f2.id, f3.id}
          and j['loja'] == '' and j['lojas'] == [] and j['liberacao'] is None and j['minha_loja'] == 'Loja ZZACF Alfa',
          (r.status_code, ids))
        jb = cbeta.get(f'{M}/', {'periodo': 'tudo'}).json()
        t('gerente da Beta só a Beta', {c['id'] for col in jb['colunas'] for c in col['itens']} == {f4.id})
        r = cger.post(f'{M}/liberacao/', {'liberar': False}, content_type='application/json')
        t('gerente liberado também não mexe na liberação', r.status_code == 403
          and ConfiguracaoAcompanhamento.objects.get().liberado_gerentes)

        print('\n== VER MAIS ==')
        from acompanhamento_fibras import views as web_acf
        with mock.patch.object(web_acf, 'LIMITE_COLUNA', 1):
            fibra('1004', 'ZZACF ALFA', 'agendado', dias=1)
            j = cger.get(f'{M}/').json()
            col = next(c for c in j['colunas'] if c['chave'] == 'agendado')
            t('coluna cortada no limite com "faltam"', len(col['itens']) == 1 and col['total'] == 2 and col['faltam'] == 1, col)
            j = cger.get(f'{M}/', {'ver': 'agendado'}).json()
            col = next(c for c in j['colunas'] if c['chave'] == 'agendado')
            t('"Ver mais" traz a coluna inteira', len(col['itens']) == 2 and col['faltam'] == 0 and j['ver'] == 'agendado')

        print('\n== AGENDADAS PARA O DIA ==')
        ag1 = fibra('3001', 'ZZACF ALFA', 'agendado', dias=200, data_agendamento=hoje)
        ag2 = fibra('3002', 'ZZACF ALFA', 'instalado', data_agendamento=hoje)
        ag3 = fibra('3003', 'ZZACF BETA', 'agendado', data_agendamento=hoje)
        j = cger.get(f'{M}/').json()
        t('o botão conta as de hoje, de qualquer mês de venda', j['agendadas_hoje'] == 2 and j['agenda'] is None, j['agendadas_hoje'])
        j = cger.get(f'{M}/', {'agenda': 'hoje'}).json()
        a = j['agenda']
        ids = [c['id'] for l in a['lojas'] for c in l['itens']]
        t('agenda de hoje do gerente: só a loja dele, o que falta instalar primeiro', ids == [ag1.id, ag2.id]
          and a['quando'] == 'hoje' and a['a_instalar'] == 1 and a['instaladas'] == 1 and j['colunas'] == [], a)
        j = cchefe.get(f'{M}/', {'agenda': hoje.isoformat(), 'q': 'ZZACF'}).json()
        t('SUPERADMIN: por loja', [l['nome'] for l in j['agenda']['lojas']] == ['ZZACF ALFA', 'ZZACF BETA']
          and j['agenda']['lojas'][1]['itens'][0]['id'] == ag3.id)
        j = cchefe.get(f'{M}/', {'agenda': (hoje + timedelta(days=2)).isoformat(), 'q': 'ZZACF'}).json()
        t('outro dia', [c['id'] for l in j['agenda']['lojas'] for c in l['itens']] == [f1.id], j['agenda'])
        t('dia inválido: o quadro normal', cchefe.get(f'{M}/', {'agenda': 'xx', 'loja': 'ZZACF ALFA'}).json()['colunas'])

        print('\n== EXPORTAR (Excel da web, fea58630) ==')
        from io import BytesIO
        from urllib.parse import urlparse

        from openpyxl import load_workbook

        def vendas_do_excel(url):
            r = Client().get(urlparse(url).path)
            corpo = b''.join(r.streaming_content) if getattr(r, 'streaming', False) else r.content
            ws = load_workbook(BytesIO(corpo)).worksheets[0]
            return r.status_code, {str(c.value) for row in ws.iter_rows() for c in row if str(c.value or '').startswith('ZZACF')}

        j = cchefe.get(f'{M}/', {'loja': 'ZZACF ALFA', 'q': 'ZZACF'}).json()
        t('kanban traz o link do Excel e o total exportado', j.get('excel', '').startswith('http') and j['total_exportar'] == j['total'],
          (j.get('excel'), j.get('total_exportar')))
        cod, vendas = vendas_do_excel(j['excel'])
        t('Excel com as mesmas vendas da tela (loja + período de 60 dias)', cod == 200 and {'ZZACF1001', 'ZZACF1002'} <= vendas
          and 'ZZACF3001' not in vendas and not any(v.startswith('ZZACF3003') for v in vendas), (cod, sorted(vendas)))
        j = cger.get(f'{M}/', {'agenda': 'hoje'}).json()
        cod, vendas = vendas_do_excel(j['excel'])
        t('Excel da agenda do gerente: só a loja dele', cod == 200 and {'ZZACF3001', 'ZZACF3002'} <= vendas
          and 'ZZACF3003' not in vendas, (cod, sorted(vendas)))
        j = cchefe.get(f'{M}/', {'q': 'ZZACF-nada-disso'}).json()
        t('sem venda na tela: sem Excel', j['excel'] is None and j['total_exportar'] == 0)
        t('link adulterado: 404', Client().get('/api/mobile/v1/arquivo/xyz/').status_code == 404)

        print('\n== FICHA ==')
        r = cger.get(f'{M}/{f1.id}/')
        j = r.json()
        t('ficha da view do portal', r.status_code == 200 and j['fibra']['venda'] == 'ZZACF1001'
          and j['fibra']['status_rotulo'] == 'Agendado' and j['fibra']['retorno'] == 'Técnico confirmado'
          and j['tratativas'] == [], (r.status_code, str(j)[:300]))
        t('ficha de outra loja: 404', cger.get(f'{M}/{f4.id}/').status_code == 404)
        t('SUPERADMIN abre qualquer ficha', cchefe.get(f'{M}/{f4.id}/').status_code == 200)

        print('\n== OBSERVAÇÃO ==')
        r = cger.post(f'{M}/{f1.id}/observacao/', {'texto': 'ZZACF só no sábado'}, content_type='application/json')
        t('salva pelo app e devolve a lista', r.status_code == 200 and r.json()['observacoes'][0]['texto'] == 'ZZACF só no sábado', r.content)
        t('a ficha do app traz a observação', cger.get(f'{M}/{f1.id}/').json()['observacoes'][0]['texto'] == 'ZZACF só no sábado')
        r = cger.post(f'{M}/{f1.id}/observacao/', {'texto': ' '}, content_type='application/json')
        t('em branco: 400 com o motivo', r.status_code == 400 and r.json().get('erro'), r.content)
        t('venda de outra loja: 404', cger.post(f'{M}/{f4.id}/observacao/', {'texto': 'x'}, content_type='application/json').status_code == 404)

        print('\n== TRATAR FIBRA ==')
        r = cger.post(f'{M}/{f1.id}/tratar/', {'descricao': 'ZZACF cliente pediu reagendamento'}, content_type='application/json')
        j = r.json()
        t('abre o suporte pela view', r.status_code == 200 and j['ok'] and j['protocolo'] and not j['ja_aberto'],
          (r.status_code, j))
        chat = SupportChat.objects.get(pk=j['chat_id'])
        t('chat SUPORTE FIXA em nome do gerente, título com a venda', chat.user_id == gerente.id
          and chat.category and chat.category.name.upper() == 'SUPORTE FIXA' and 'Venda ZZACF1001' in chat.title, chat.title)
        msg = SupportChatMessage.objects.filter(chat=chat).first().message
        t('mensagem com o pedido e os dados da venda', 'ZZACF cliente pediu reagendamento' in msg and 'ZZACF ALFA' in msg, msg[:200])
        t('tratativa ligada', TratativaFibra.objects.filter(fibra=f1, chat=chat, aberto_por=gerente).exists())
        r = cger.post(f'{M}/{f1.id}/tratar/', {'descricao': 'de novo'}, content_type='application/json')
        t('segundo pedido não duplica', r.json().get('ja_aberto') and r.json()['chat_id'] == chat.id
          and TratativaFibra.objects.filter(fibra=f1).count() == 1)
        j = cger.get(f'{M}/').json()
        cartao = next(c for col in j['colunas'] for c in col['itens'] if c['id'] == f1.id)
        t('o cartão mostra o protocolo do suporte aberto', cartao['suporte_aberto'] == chat.protocol, cartao)
        j = cger.get(f'{M}/{f1.id}/').json()
        t('a ficha lista a tratativa aberta com o chat', j['tratativas'] and j['tratativas'][0]['aberto']
          and j['tratativas'][0]['chat_id'] == chat.id)
        t('não trata fibra de outra loja: 404', cger.post(f'{M}/{f4.id}/tratar/', {}, content_type='application/json').status_code == 404)
        t('consultor não trata venda de outro: 404', ccons.post(f'{M}/{f2.id}/tratar/', {}, content_type='application/json').status_code == 404)

        print('\n== CHAT ==')
        r = cger.get(f'{M}/{f1.id}/chat/{chat.id}/')
        j = r.json()
        t('lê a conversa pela view do Suporte', r.status_code == 200 and j['protocolo'] == chat.protocol
          and len(j['mensagens']) == 1 and j['mensagens'][0]['minha'] and not j['fechado'], (r.status_code, str(j)[:300]))
        r = cger.post(f'{M}/{f1.id}/chat/{chat.id}/', {'texto': 'ZZACF alguma novidade?'}, content_type='application/json')
        j = r.json()
        t('envia (JSON do app vira o formulário da view)', r.status_code == 200 and len(j['mensagens']) == 2
          and j['mensagens'][-1]['texto'] == 'ZZACF alguma novidade?', (r.status_code, str(j)[:300]))
        t('mensagem vazia: 400', cger.post(f'{M}/{f1.id}/chat/{chat.id}/', {'texto': ' '}, content_type='application/json').status_code == 400)
        t('chat que não é desta venda: 404', cger.get(f'{M}/{f2.id}/chat/{chat.id}/').status_code == 404)
        t('gerente de outra loja: 404', cbeta.get(f'{M}/{f1.id}/chat/{chat.id}/').status_code == 404)
        r = cger2.get(f'{M}/{f1.id}/chat/{chat.id}/')
        t('outro gerente da loja: a trava do Suporte nega (403)', r.status_code == 403, r.status_code)
        t('SUPERADMIN lê', cchefe.get(f'{M}/{f1.id}/chat/{chat.id}/').status_code == 200)

        SupportChat.objects.filter(pk=chat.pk).update(status='FECHADO')
        r = cger.post(f'{M}/{f1.id}/tratar/', {'descricao': 'voltou'}, content_type='application/json')
        t('com o anterior fechado, abre outro', r.json().get('ok') and not r.json().get('ja_aberto')
          and TratativaFibra.objects.filter(fibra=f1).count() == 2)

        print('\n== BLOQUEAR ==')
        r = cchefe.post(f'{M}/liberacao/', {'liberar': False}, content_type='application/json')
        t('SUPERADMIN bloqueia', r.status_code == 200 and r.json()['liberado'] is False)
        t('gerente sai na hora', cger.get(f'{M}/').status_code == 403 and not pode_entrar(gerente))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for nome in settings.CACHES:
        caches[nome].clear()

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
