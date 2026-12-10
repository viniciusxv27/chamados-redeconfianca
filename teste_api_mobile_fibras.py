"""API do app — Fibras (/api/mobile/v1/m/fibras/), 01/12/2026.

Cobre o acesso da web (só SUPERADMIN + AcessoFibras por função; recorte dela/loja/rede), a lista com as
categorias, filtros, busca e o filtro da faixa da validação, a ficha com o "Por quê", a edição à mão de
status/agendamento (vira "manual") e o "voltar a seguir a Esteira", tratativa e chat, relatório, ordens
inconsistentes, exportações por link assinado, a Validação (estado, cruzar, resultado, bases, lojas, limpar
ajustes), a ORDEM à mão, a prévia/aplicação da Esteira (ANALÍTICO e Base analítica – FIXA) e os acessos.

Postgres compartilhado: tudo numa transação desfeita, caches em LocMem antes do django.setup, dados "ZZ".
Nada sai: Vivo GO (MySQL) devolve vazio, o cruzamento (``validacao.executar``), a sincronização, a importação
pesada (``import_planilha_xlsx``), o aviso ao vendedor e o push são mocks — nenhuma escrita em massa nas vendas
reais (o executar trava linhas da rede inteira). As rotas entram por um urlconf de teste.
"""
import io
import os
import sys
import types
from datetime import timedelta
from importlib import import_module
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-fibras-app-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pandas as pd  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import include, path  # noqa: E402
from django.utils import timezone  # noqa: E402

from fibras.models import AcessoFibras, Fibra, FibraIncidente, FibraStatusHistory, FilialAdabas  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/fibras'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for _n in settings.CACHES:
    assert 'locmem' in settings.CACHES[_n]['BACKEND'].lower()
    caches[_n].clear()

urls_teste = types.ModuleType('zz_urls_api_fibras')
urls_teste.urlpatterns = [path('api/mobile/v1/m/fibras/', include('api_mobile.modulos.fibras'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)
sys.modules['zz_urls_api_fibras'] = urls_teste

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def planilha_analitico(linhas):
    cols = ['DATA_CRIAÇÃO', 'ETAPA INSTALACAO', 'STATUS INSTALACAO', 'ORDEM', 'PRODUTO', 'ADABAS', 'LOGRADOURO',
            'CEP', 'NUMERO', 'LOGIN', 'NOME VENDEDOR', 'VENDA COMISSIONADA', 'SLA AGENDA', 'MOTIVO', 'DATA_AGENDA']
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        pd.DataFrame([['RELATÓRIO ANALÍTICO DE VENDAS']]).to_excel(w, index=False, header=False, startrow=0)
        pd.DataFrame(linhas, columns=cols).to_excel(w, index=False, startrow=1)
    return buf.getvalue()


def planilha_fixa(linhas):
    cols = ['NU_ORDM_SRVC', 'CD_CRDN', 'DT_MVMT', 'DS_INDC_CMRC', 'NOME', 'QTD']
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        pd.DataFrame(linhas, columns=cols).to_excel(w, index=False)
    return buf.getvalue()


def arquivo(conteudo, nome='esteira.xlsx'):
    return SimpleUploadedFile(nome, conteudo, content_type=XLSX)


class CruzFalso:
    pk = 0
    executado_por = None
    janela = 1
    kpis = {'pedidos': 3, 'alta': 2, 'nao_localizada': 1, 'nao_lancada': 4}

    def __init__(self):
        self.executado_em = timezone.now()
        self.ini = self.fim = timezone.localdate()

    def get_origem_display(self):
        return 'Cruzar (tela)'


STATS_IMPORT = {'formato': 'ANALÍTICO DE VENDAS', 'rows': 2, 'matched': 1, 'nao_localizadas': 1, 'not_found_count': 0,
                'updated_status': 1, 'removidas': 0}

marcador = transaction.atomic()
marcador.__enter__()
try:
    with override_settings(ROOT_URLCONF='zz_urls_api_fibras'), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('fibras.services._notify_vendor') as aviso_mock, \
            mock.patch('fibras.services.fetch_fibras_from_mysql', return_value=[]), \
            mock.patch('fibras.services.fetch_fibras_por_venda', return_value=[]), \
            mock.patch('fibras.services.sync_fibras_periodo',
                       return_value={'created': 0, 'updated': 2, 'total_in_source': 2, 'meses': 1}) as sync_mock, \
            mock.patch('fibras.validacao.executar', side_effect=lambda *a, **k: CruzFalso()) as exec_mock, \
            mock.patch('fibras.validacao.limpar_ajustes') as limpar_mock, \
            mock.patch('fibras.views.import_planilha_xlsx', return_value=STATS_IMPORT) as import_mock:
        loja = Sector.objects.create(name='ZZ Loja Fibra App')
        outra = Sector.objects.create(name='ZZ Outra Fibra App')

        def novo(apelido, hierarquia='PADRAO', setor=loja, nome='ZZ', sobrenome=None):
            return User.objects.create_user(
                username=f'zzapifib.{apelido}', email=f'zzapifib.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=nome, last_name=sobrenome or f'Fibra {apelido.title()}', sector=setor, hierarchy=hierarquia)

        sup = novo('super', 'SUPERADMIN', outra)
        vera = novo('vera', setor=outra, nome='Zzvera', sobrenome='Vendedora Appfibra')
        gil = novo('gil')
        ilha = novo('ilha', setor=outra)
        sem = novo('sem')
        AcessoFibras.objects.create(user=vera, permissoes=['modulo.ver'], concedido_por=sup)
        AcessoFibras.objects.create(user=gil, permissoes=['modulo.ver', 'loja.ver'], concedido_por=sup)
        AcessoFibras.objects.create(user=ilha, permissoes=['rede.ver', 'status.alterar', 'validacao.usar', 'exportar',
                                                           'tratativa.abrir', 'planilha.importar'], concedido_por=sup)

        hoje = timezone.localdate()
        f1 = Fibra.objects.create(numero_da_venda='ZZAPPFIB-1', cliente='ZZ Cliente Um', pdv='ZZ Loja Fibra App',
                                  vendedor='Zzvera Vendedora Appfibra', data_da_venda=hoje, pilar='FIXA', valor=100,
                                  status=Fibra.STATUS_AGENDADO, cpf='111.222.333-44', numero_protocolo='7123456789')
        f2 = Fibra.objects.create(numero_da_venda='ZZAPPFIB-2', cliente='ZZ Cliente Dois', pdv='ZZ Loja Fibra App',
                                  vendedor='ZZ Outro Vendedor', data_da_venda=hoje, pilar='FIXA', valor=80,
                                  status=Fibra.STATUS_PENDENTE_AGENDAMENTO, assertividade='Alta',
                                  status_cruzamento='Localizada', ordem_vinculada='7999999999',
                                  status_planilha_raw='3.2 PENDENTE AGENDAMENTO', last_planilha_at=timezone.now())
        f3 = Fibra.objects.create(numero_da_venda='ZZAPPFIB-3', cliente='ZZ Empresa Tres', pdv='ZZ Outra Fibra App',
                                  vendedor='ZZ Terceiro', data_da_venda=hoje - timedelta(days=1), pilar='FIXA', valor=50,
                                  status=Fibra.STATUS_CANCELADO, cpf='12.345.678/0001-90')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cs, cv, cg, ci, cn = entrar(sup), entrar(vera), entrar(gil), entrar(ilha), entrar(sem)
        Q = {'venda': 'ZZAPPFIB', 'periodo': 'todos'}

        def ids(r):
            return sorted(x['venda'] for x in r.json()['resultados'])

        print('== ACESSO ==')
        from api_mobile.modulos import fibras as modulo
        t('sem token: 401/403', Client().get(f'{M}/lista/').status_code in (401, 403))
        t('porta = modulo.ver (SUPERADMIN e liberados; quem não tem fica fora)',
          modulo.pode_entrar(sup) and modulo.pode_entrar(vera) and not modulo.pode_entrar(sem))
        r = cn.get(f'{M}/lista/', Q)
        t('sem liberação: 403', r.status_code == 403, r.status_code)

        print('\n== LISTA E RECORTE ==')
        r = cv.get(f'{M}/lista/', Q)
        t('só "Ver módulo": só as vendas dela (nome do vendedor)', r.status_code == 200 and ids(r) == ['ZZAPPFIB-1'],
          r.content[:300])
        t('pode: sem status/validação/acessos', r.json()['pode']['status'] is False and r.json()['pode']['acessos'] is False)
        r = cg.get(f'{M}/lista/', Q)
        t('"Ver a loja": as da loja (setor principal)', ids(r) == ['ZZAPPFIB-1', 'ZZAPPFIB-2'], ids(r))
        r = ci.get(f'{M}/lista/', Q)
        j = r.json()
        t('"Ver a rede": todas', ids(r) == ['ZZAPPFIB-1', 'ZZAPPFIB-2', 'ZZAPPFIB-3'], ids(r))
        cats = {s['chave']: s['n'] for s in j['situacoes']}
        t('categorias atuais (pendentes novos + Não localizado)', {'pendente_agendamento', 'pendente_retencao',
          'pendente_instalacao', 'pendente_enriquec', 'pendente_tecnica', 'nao_localizado'} <= set(cats), cats)
        t('contagem por categoria', cats['pendente_agendamento'] == 1 and cats['cancelado'] == 1
          and cats['nao_localizado'] == 1, cats)
        linha1 = next(x for x in j['resultados'] if x['venda'] == 'ZZAPPFIB-1')
        t('f1 sem Esteira = Não localizado, com o Por quê', linha1['nao_localizado'] and 'Não localizado' in linha1['porque'],
          linha1)
        linha3 = next(x for x in j['resultados'] if x['venda'] == 'ZZAPPFIB-3')
        t('B2B pelo CNPJ', linha3['b2b'] is True and linha3['cpf'] == '12345678000190', linha3)
        t('faixa da validação com cartões e filtro', len(j['validacao']['cartoes']) == 8
          and j['validacao']['cartoes'][0]['filtro'] == 'assert|Alta', j['validacao']['cartoes'][:1])
        t('status escolhíveis sem o "Pendente" antigo', 'pendente' not in [s['valor'] for s in j['status_escolha']])
        t('período "todos"', j['periodo']['de'] is None and j['periodo']['rotulo'] == 'Todo o período', j['periodo'])
        t('total do valor', j['total_valor'] == 230.0, j['total_valor'])
        r = ci.get(f'{M}/lista/', {**Q, 'status': 'cancelado'})
        t('filtro de categoria', ids(r) == ['ZZAPPFIB-3'], ids(r))
        r = ci.get(f'{M}/lista/', {**Q, 'val': 'assert|Alta'})
        t('filtro do cartão da faixa (assertividade Alta)', ids(r) == ['ZZAPPFIB-2'], ids(r))
        r = ci.get(f'{M}/lista/', {**Q, 'busca': 'empresa tres'})
        t('busca livre sem acento/caixa', ids(r) == ['ZZAPPFIB-3'], ids(r))
        r = ci.get(f'{M}/lista/', {**Q, 'busca': '111.222.333-44'})
        t('CPF colado com pontos acha o CPF só com números (08/12/2026)', ids(r) == ['ZZAPPFIB-1'], ids(r))
        r = ci.get(f'{M}/lista/', {**Q, 'busca': '11122233344'})
        t('e o CPF só com números também', ids(r) == ['ZZAPPFIB-1'], ids(r))
        Fibra.objects.filter(pk__in=[f1.pk, f3.pk]).update(status_cruzamento='Não localizada')
        Fibra.objects.filter(pk=f3.pk).update(status_manual=True)
        from fibras import quadro as _quadro
        _quadro.invalidar()   # .update() não passa pelo sinal que sobe a versão do cache do quadro
        r = ci.get(f'{M}/lista/', {**Q, 'val': 'cruz|Não localizada', 'busca': 'zz'})
        t('cartão "Não localizadas" deixa de fora a resolvida à mão (10/12/2026)', ids(r) == ['ZZAPPFIB-1'], ids(r))
        Fibra.objects.filter(pk__in=[f1.pk, f3.pk]).update(status_cruzamento='', status_manual=False)
        _quadro.invalidar()
        r = ci.get(f'{M}/lista/', {**Q, 'b2b': '1'})
        t('filtro B2B', ids(r) == ['ZZAPPFIB-3'], ids(r))
        r = ci.get(f'{M}/lista/', {'venda': 'ZZAPPFIB', 'de': hoje.isoformat(), 'ate': hoje.isoformat()})
        t('período de um dia tira a venda de ontem', ids(r) == ['ZZAPPFIB-1', 'ZZAPPFIB-2'], ids(r))
        r = ci.get(f'{M}/lista/', {**Q, 'pagina': 2})
        t('página 2 vazia e sem cabeçalho', r.json()['resultados'] == [] and 'situacoes' not in r.json())
        r = ci.get(f'{M}/inconsistencias/')
        t('ordens inconsistentes', r.status_code == 200 and 'resultados' in r.json())

        print('\n== FICHA ==')
        r = cv.get(f'{M}/{f2.pk}/')
        t('venda fora do recorte: 404', r.status_code == 404, r.status_code)
        r = cv.get(f'{M}/{f1.pk}/')
        d = r.json()
        t('ficha dela com o Por quê e o histórico', r.status_code == 200 and d['venda'] == 'ZZAPPFIB-1'
          and d['porque'] and d['historico'] == [] and d['incidentes'] == [], d.get('porque'))

        print('\n== EDIÇÃO À MÃO ==')
        r = cv.post(f'{M}/{f1.pk}/status/', {'status': 'instalado'}, content_type='application/json')
        t('sem "Mudar status": 403', r.status_code == 403, r.status_code)
        r = ci.post(f'{M}/{f1.pk}/status/', {'status': 'pendente'}, content_type='application/json')
        t('"Pendente" antigo recusado com a mensagem da web', r.status_code == 400 and 'Pendente' in r.json()['erro'],
          r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/status/', {'status': 'pendente_retencao', 'retorno': 'ZZ cliente pediu retenção'},
                    content_type='application/json')
        j = r.json()
        f1.refresh_from_db()
        t('status à mão: grava, marca manual e o retorno', r.status_code == 200 and f1.status == 'pendente_retencao'
          and f1.status_manual and f1.retorno_myrella == 'ZZ cliente pediu retenção' and j['venda']['status_manual'],
          r.content[:300])
        t('histórico + aviso ao vendedor (mock)', FibraStatusHistory.objects.filter(fibra=f1).count() == 1
          and aviso_mock.called)
        t('à mão sai de "Não localizado"', j['venda']['nao_localizado'] is False and 'à mão' in j['venda']['porque'],
          j['venda']['porque'])
        r = ci.post(f'{M}/{f1.pk}/status/', {'status': 'agendado'}, content_type='application/json')
        f1.refresh_from_db()
        t('sem retorno: o retorno fica', f1.status == 'agendado' and f1.retorno_myrella == 'ZZ cliente pediu retenção')
        r = ci.post(f'{M}/{f1.pk}/agendamento/', {'data': '1999-01-01'}, content_type='application/json')
        t('agendamento fora do intervalo: 400', r.status_code == 400 and 'intervalo' in r.json()['erro'], r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/agendamento/', {'data': '2026-12-15'}, content_type='application/json')
        f1.refresh_from_db()
        t('agendamento à mão', r.status_code == 200 and str(f1.data_agendamento) == '2026-12-15'
          and f1.agendamento_manual and '15/12/2026' in r.json()['mensagem'], r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/agendamento/', {'data': ''}, content_type='application/json')
        f1.refresh_from_db()
        t('vazio limpa a data (continua à mão)', f1.data_agendamento is None and f1.agendamento_manual)
        r = ci.post(f'{M}/{f1.pk}/seguir-esteira/', {'campo': 'status'}, content_type='application/json')
        f1.refresh_from_db()
        t('voltar a seguir a Esteira (só o status)', r.status_code == 200 and not f1.status_manual and f1.agendamento_manual,
          r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/seguir-esteira/', {}, content_type='application/json')
        f1.refresh_from_db()
        t('sem campo: os dois', not f1.agendamento_manual)

        print('\n== TRATATIVA E CHAT ==')
        r = cv.post(f'{M}/{f1.pk}/incidente/', {'observacao': 'x'}, content_type='application/json')
        t('sem "Abrir tratativa": 403', r.status_code == 403)
        r = ci.post(f'{M}/{f1.pk}/incidente/', {'observacao': ''}, content_type='application/json')
        t('tratativa vazia: 400 com a mensagem da web', r.status_code == 400 and 'observação' in r.json()['erro'])
        r = ci.post(f'{M}/{f1.pk}/incidente/', {'observacao': 'ZZ cliente não atende'}, content_type='application/json')
        t('tratativa aberta', r.status_code == 200 and len(r.json()['venda']['incidentes']) == 1
          and FibraIncidente.objects.filter(fibra=f1).count() == 1, r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/chat/', {'texto': 'ZZ alguma novidade?'}, content_type='application/json')
        j = r.json()
        t('chat: manda e lê (Suporte ou legado)', r.status_code == 200 and any(
            m['texto'] == 'ZZ alguma novidade?' and m['minha'] for m in j['mensagens']), j)
        r = ci.post(f'{M}/{f1.pk}/chat/', {'texto': '  '}, content_type='application/json')
        t('mensagem vazia: 400', r.status_code == 400)

        print('\n== RELATÓRIO E EXPORTAÇÃO ==')
        r = cg.get(f'{M}/relatorio/', {'de': hoje.isoformat(), 'ate': hoje.isoformat()})
        j = r.json()
        t('relatório no recorte da loja', r.status_code == 200 and j['total'] == 2 and len(j['blocos']) == len(
            Fibra.STATUS_CHOICES) + 1, j.get('total'))
        r = cv.get(f'{M}/exportar/', {'tipo': 'excel'})
        t('sem "Exportar": 403', r.status_code == 403)
        r = ci.get(f'{M}/exportar/', {'tipo': 'nada'})
        t('tipo desconhecido: 400', r.status_code == 400)
        r = ci.get(f'{M}/exportar/', {'tipo': 'excel', 'de': (hoje - timedelta(days=1)).isoformat(),
                                      'ate': (hoje - timedelta(days=1)).isoformat()})
        url = r.json()['url']
        t('link assinado do app', url.startswith('http://testserver/api/mobile/v1/arquivo/'), url)
        b = Client().get(url)
        conteudo = b''.join(b.streaming_content) if hasattr(b, 'streaming_content') else b.content
        t('Excel da web pelo link', b.status_code == 200 and conteudo[:2] == b'PK', b.status_code)
        r = ci.get(f'{M}/exportar/', {'tipo': 'canceladas', 'de': (hoje - timedelta(days=1)).isoformat(),
                                      'ate': (hoje - timedelta(days=1)).isoformat()})
        b = Client().get(r.json()['url'])
        conteudo = b''.join(b.streaming_content) if hasattr(b, 'streaming_content') else b.content
        t('CSV de canceladas com a venda cancelada', b.status_code == 200 and b'Cancelado' in conteudo, conteudo[:200])

        print('\n== VALIDAÇÃO ==')
        r = cg.get(f'{M}/validacao/')
        t('sem a Validação: 403', r.status_code == 403)
        r = ci.get(f'{M}/validacao/')
        j = r.json()
        t('estado com as três bases', r.status_code == 200 and [a['chave'] for a in j['arquivos']] == ['go', 'an', 'lj'],
          r.content[:300])
        r = ci.post(f'{M}/validacao/cruzar/', {'ini': '2026-11-01', 'fim': '2026-11-30'}, content_type='application/json')
        t('Cruzar: sincroniza o período e cruza (mocks)', r.status_code == 200 and sync_mock.called and exec_mock.called
          and 'Cruzamento feito' in r.json()['mensagem'], r.content[:300])
        t('Cruzar com o período da tela', exec_mock.call_args[0][0]['ini'] == '2026-11-01')
        r = ci.post(f'{M}/validacao/cruzar/', {'ini': '2026-11-30', 'fim': '2026-11-01'}, content_type='application/json')
        t('período invertido: 400 da web', r.status_code == 400 and 'depois' in r.json()['erro'], r.content[:200])
        r = ci.post(f'{M}/validacao/sincronizar/', {}, content_type='application/json')
        t('Sincronizar', r.status_code == 200 and 'sincronizada' in r.json()['mensagem'], r.content[:200])
        r = ci.get(f'{M}/validacao/resultado/', {'aba': 'nl'})
        t('resultado paginado', r.status_code == 200 and 'resultados' in r.json(), r.content[:200])
        r = ci.get(f'{M}/validacao/previa/', {'tipo': 'lj'})
        t('prévia de base (Dados Lojas)', r.status_code == 200 and 'colunas' in r.json())
        r = ci.post(f'{M}/validacao/lojas/', {'mapa': {'ZZ FILIAL APP FIBRA': 'ZZX001'}}, content_type='application/json')
        t('correspondência de lojas grava', r.status_code == 200
          and FilialAdabas.objects.filter(filial='ZZ FILIAL APP FIBRA', adabas='ZZX001').exists(), r.content[:200])
        r = ci.post(f'{M}/validacao/ajustes/limpar/', {}, content_type='application/json')
        t('limpar ajustes (mock)', r.status_code == 200 and limpar_mock.called)
        r = ci.get(f'{M}/exportar/', {'tipo': 'validacao', 'o': 'lj'})
        b = Client().get(r.json()['url'])
        t('baixar base tratada da validação', b.status_code == 200)

        print('\n== ORDEM À MÃO ==')
        r = cg.get(f'{M}/{f1.pk}/ordem/')
        t('sem a Validação: 403', r.status_code == 403)
        r = ci.get(f'{M}/{f1.pk}/ordem/')
        t('pedido na validação', r.status_code == 200 and r.json()['pedido']['pid'] == f1.pk, r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/ordem/', {'acao': 'vincular', 'ordem': ''}, content_type='application/json')
        t('vincular sem ORDEM: 400', r.status_code == 400 and 'ORDEM' in r.json()['erro'])
        exec_mock.reset_mock()
        r = ci.post(f'{M}/{f1.pk}/ordem/', {'acao': 'vincular', 'ordem': '7123-456789'}, content_type='application/json')
        f1.refresh_from_db()
        t('vincular à mão (só dígitos) e recruzar', r.status_code == 200 and f1.ordem_manual == '7123456789'
          and exec_mock.called, r.content[:200])
        r = ci.post(f'{M}/{f1.pk}/ordem/', {'acao': 'comentar', 'comentario': 'ZZ conferido'}, content_type='application/json')
        f1.refresh_from_db()
        t('comentário', f1.comentario_cruzamento == 'ZZ conferido')
        r = ci.post(f'{M}/{f1.pk}/ordem/', {'acao': 'apagar'}, content_type='application/json')
        t('ação inválida: 400', r.status_code == 400)

        print('\n== IMPORTAR A ESTEIRA ==')
        dados_an = planilha_analitico([
            ['07/11/2026', 'AGENDADA', '3.5 AGENDADA', '7000000001', 'BANDA LARGA', 'ZZA01', '', '', '', 'zz', 'ZZ V1', 'SIM', '', '', ''],
            ['08/11/2026', 'PENDENTE', '3.2 PENDENTE AGENDAMENTO', '7000000002', 'BANDA LARGA', 'ZZA02', '', '', '', 'zz', 'ZZ V2', 'SIM', '', '', ''],
            ['09/11/2026', 'CANCELAMENTO', '3.8 CANCELADA', '7000000003', 'BANDA LARGA', 'ZZA01', '', '', '', 'zz', 'ZZ V1', 'SIM', '', '', ''],
        ])
        r = cv.post(f'{M}/importar/previa/', {'arquivo': arquivo(dados_an)})
        t('sem importar nem validação: 403', r.status_code == 403)
        r = ci.post(f'{M}/importar/previa/', {'arquivo': arquivo(b'a;b', 'esteira.csv')})
        t('.csv recusado com a mensagem da web', r.status_code == 400 and '.xlsx' in r.json()['erro'])
        r = ci.post(f'{M}/importar/previa/', {'arquivo': arquivo(dados_an)})
        p = r.json()
        t('prévia do ANALÍTICO sem gravar', r.status_code == 200 and p['formato'] == 'ANALÍTICO DE VENDAS'
          and p['linhas'] == 3 and p['ordens'] == 3 and p['lojas'] == 2 and len(p['amostra']) == 3, r.content[:300])
        st = {x['rotulo']: x['n'] for x in p['por_status']}
        t('status que a Esteira daria', st.get('Agendado') == 1 and st.get('Pendente agendamento') == 1
          and st.get('Cancelado') == 1, st)
        t('período da planilha', p['periodo'] == {'ini': '2026-11-07', 'fim': '2026-11-09'}, p['periodo'])
        t('nada gravado na prévia', not import_mock.called)
        dados_fixa = planilha_fixa([
            ['7100000001', 'ZZF01', '2026-11-03', 'VENDAS BRUTAS', 'ZZ V1', 1],
            ['7100000002', 'ZZF01', '2026-11-04', 'VENDAS BRUTAS', 'ZZ V1', 1],
            ['7100000002', 'ZZF01', '2026-11-10', 'CANCELAMENTOS', 'ZZ V1', -1],
        ])
        r = ci.post(f'{M}/importar/previa/', {'arquivo': arquivo(dados_fixa, 'base_fixa.xlsx')})
        p2 = r.json()
        t('prévia da Base analítica – FIXA (uma linha por ORDEM)', r.status_code == 200
          and p2['formato'] == 'Base analítica – FIXA' and p2['ordens'] == 2
          and {x['rotulo']: x['n'] for x in p2['por_etapa']} == {'VENDA BRUTA': 1, 'CANCELAMENTO': 1}, r.content[:300])
        ruim = io.BytesIO()
        with pd.ExcelWriter(ruim, engine='openpyxl') as w:
            pd.DataFrame([['7000000001', 'ZZ']], columns=['ORDEM', 'OUTRA']).to_excel(w, index=False)
        r = ci.post(f'{M}/importar/previa/', {'arquivo': arquivo(ruim.getvalue())})
        t('faltando colunas obrigatórias: 400', r.status_code == 400 and 'não encontrada' in r.json()['erro'], r.content[:200])
        r = ci.post(f'{M}/importar/aplicar/', {'arquivo': arquivo(dados_an), 'assinatura': 'outra'})
        t('arquivo trocado depois da prévia: 409', r.status_code == 409)
        r = ci.post(f'{M}/importar/aplicar/', {'arquivo': arquivo(dados_an), 'assinatura': p['assinatura']})
        t('aplicar = Importar Esteira da web (mensagem dela)', r.status_code == 200 and import_mock.called
          and 'importada (2 ORDEM(s))' in r.json()['mensagem'], r.content[:300])

        print('\n== ACESSOS ==')
        r = ci.get(f'{M}/acessos/')
        t('só o SUPERADMIN: 403', r.status_code == 403)
        r = cs.get(f'{M}/acessos/')
        j = r.json()
        t('funções e quem tem acesso', r.status_code == 200 and len(j['funcoes']) == 8
          and any(x['id'] == vera.pk for x in j['pessoas']), r.content[:200])
        r = cs.get(f'{M}/acessos/pessoas/', {'busca': 'zzapifib.sem'})
        t('procurar pessoa', [x['id'] for x in r.json()['resultados']] == [sem.pk], r.content[:200])
        r = cs.post(f'{M}/acessos/salvar/', {'user': sem.pk, 'permissoes': ['status.alterar'], 'ativo': True},
                    content_type='application/json')
        a = AcessoFibras.objects.filter(user=sem).first()
        t('liberar leva junto o que a função exige', r.status_code == 200 and a and a.ativo
          and set(a.permissoes) == {'modulo.ver', 'status.alterar'}, r.content[:200])
        t('agora entra', cn.get(f'{M}/lista/', Q).status_code == 200)
        r = cs.post(f'{M}/acessos/salvar/', {'user': sem.pk, 'permissoes': ['modulo.ver'], 'ativo': False},
                    content_type='application/json')
        a.refresh_from_db()
        t('suspender', r.status_code == 200 and a.ativo is False and cn.get(f'{M}/lista/', Q).status_code == 403)
        r = cs.post(f'{M}/acessos/salvar/', {'user': sem.pk, 'permissoes': []}, content_type='application/json')
        t('sem função: 400 da web', r.status_code == 400 and 'Marque' in r.json()['erro'], r.content[:200])
        r = cs.post(f'{M}/acessos/salvar/', {'user': sem.pk, 'remover': True}, content_type='application/json')
        t('tirar acesso', r.status_code == 200 and not AcessoFibras.objects.filter(user=sem).exists(), r.content[:200])
        r = cs.post(f'{M}/acessos/salvar/', {'user': sup.pk, 'permissoes': ['modulo.ver']}, content_type='application/json')
        t('SUPERADMIN já tem tudo (aviso da web)', r.status_code == 200 and 'SUPERADMIN' in r.json()['mensagem'])
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
