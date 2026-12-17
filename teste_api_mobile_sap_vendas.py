"""App mobile — Visão SAP, "Todas as vendas" (/api/mobile/v1/m/sap/vendas/), 17/12/2026.

Cobre: escopo igual ao da web (SUPERADMIN e liberado veem a rede e filtram por loja; gerente e consultor só a
loja do setor principal, nem pedindo outra pela URL; setor que não é loja não vê nada), o dash (vendas, itens,
valor por tipo e sem NF, sem o filtro de tipo), filtros (tipo, código, NF, pagamento, período, busca por CPF com
e sem pontuação, IMEI, texto), Sem NF marcada, páginas de 50 sem repetir, Projeto Varejo com o "levou junto"
(produtos do mesmo CPF no mesmo dia, serviço do Vivo GO com cancelado marcado, "não levou nada"), o mesmo número
da web e SAP fora do ar com aviso.

Nada sai daqui: o MySQL do SAP é um sqlite em memória com a mesma tabela (o SQL da tela roda nele) e a conexão
de verdade falha se for chamada; caches em memória antes do django.setup; tudo numa transação desfeita no fim.
"""
import os
import sqlite3
import sys
import types
from datetime import timedelta
from importlib import import_module
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-sapv-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import include, path  # noqa: E402
from django.utils import timezone  # noqa: E402

from auditoria_sap import estoque as est  # noqa: E402
from auditoria_sap import mysql  # noqa: E402
from auditoria_sap.mysql import SapIndisponivel  # noqa: E402
from users.models import Sector, UserModuleAccess  # noqa: E402
from vendas.models import CompraVivoGo  # noqa: E402

for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
URL = f'{BASE}/m/sap/vendas/'

urls_teste = types.ModuleType('zz_urls_api_sap_vendas')
urls_teste.urlpatterns = [path('api/mobile/v1/m/sap/', include('api_mobile.modulos.sap'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)
sys.modules['zz_urls_api_sap_vendas'] = urls_teste


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:500]}')


# ── A ZS103 de mentira ────────────────────────────────────────────────────────
BANCO = sqlite3.connect(':memory:', check_same_thread=False)
BANCO.row_factory = sqlite3.Row
BANCO.execute("""CREATE TABLE zs103_final (id INTEGER PRIMARY KEY, data_carga TEXT, cliente TEXT, cnpj_cpf TEXT,
    doc_vendas TEXT, forma_pagamento TEXT, tp_fat TEXT, num_fat TEXT, dt_fatura TEXT, cod_mat TEXT,
    desc_material TEXT, hexadecimal TEXT, valor_bruto REAL, desconto REAL, vl_faturado REAL, escr_vend TEXT,
    status_nf TEXT, vendedor TEXT)""")
HOJE = timezone.localdate()
MES = HOJE.replace(day=1)
ANTES = MES - timedelta(days=5)
# CPFs de mentira, longe dos reais (o espelho do Vivo GO é o de produção, só lido)
C_MARIA, C_VAREJO, C_SOZINHO, C_GLORIA = '999.001.002-01', '999.001.002-04', '999.001.002-05', '999.001.002-07'
LINHAS = [
    # ordem, tp_fat, loja, data, cpf, imei, material, valor, status_nf, pagamento
    ('ZZ00000001', 'ZFAN', 'E047', MES, C_MARIA, '356789012345671', 'ZZ IPHONE 16 128GB', 5000, 'COM NF', 'PIX'),
    ('ZZ00000001', 'ZFAN', 'E047', MES, C_MARIA, '8955000000000000001', 'ZZ CHIP VIVO 5G', 10, 'COM NF', 'PIX'),
    ('ZZ00000002', 'ZLVC', 'E047', MES, '999.001.002-02', '', 'ZZ CAPA IPHONE 16', 94, 'COM NF', 'DINHEIRO'),
    ('ZZ00000003', 'ZVNB', 'E047', MES, '999.001.002-03', '351111111111111', 'ZZ GALAXY S25 RENOVA', 3000, 'COM NF', 'CARTAO'),
    ('ZZ00000004', 'ZLVV', 'E047', MES, C_VAREJO, '352222222222222', 'ZZ IPHONE 15 VAREJO', 4000, 'SEM NF', 'PIX'),
    ('ZZ00000005', None, 'E047', MES, C_SOZINHO, '353333333333333', 'ZZ APPLE WATCH SE', 1999, 'SEM NF', 'PIX'),
    ('ZZ00000006', 'ZFAN', 'E065', MES, '999.001.002-06', '354444444444444', 'ZZ MOTO G85', 1500, 'COM NF', 'PIX'),
    ('ZZ00000007', 'ZLVV', 'E065', MES, C_GLORIA, '355555555555555', 'ZZ GALAXY A56 VAREJO', 2000, 'COM NF', 'PIX'),
    ('ZZ00000008', 'ZLVV', 'E047', MES, C_SOZINHO.replace('05', '09'), '357777777777777', 'ZZ SOZINHO VAREJO', 900, 'COM NF', 'PIX'),
    ('ZZ00000009', 'ZFAN', 'E047', ANTES, C_MARIA, '359999999999999', 'ZZ IPHONE 14 ANTIGO', 3500, 'COM NF', 'PIX'),
    # o que o cliente do ZLVV ZZ00000004 levou junto: capa na Montserrat, chip na Glória; fone em outro dia
    ('ZZ00000040', 'ZFAN', 'E047', MES, C_VAREJO, '', 'ZZ CAPA IPHONE 15', 120, 'COM NF', 'PIX'),
    ('ZZ00000041', 'ZLVC', 'E065', MES, C_VAREJO.replace('.', '').replace('-', ''), '8955000000000000009', 'ZZ CHIP GLORIA', 10, 'COM NF', 'PIX'),
    ('ZZ00000042', 'ZFAN', 'E047', ANTES, C_VAREJO, '', 'ZZ FONE OUTRO DIA', 300, 'COM NF', 'PIX'),
]
for n, (ordem, tp, loja, dia, cpf, imei, mat, valor, nf, pg) in enumerate(LINHAS, 1):
    BANCO.execute('INSERT INTO zs103_final VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (n, '2026-12-17 01:37:00', f'58{n:06d}', cpf, ordem, pg, tp, f'91{n:08d}', dia.isoformat(), f'2202{n:04d}',
                   mat, imei, valor, -1 if n == 1 else 0, valor, loja, nf, 'ZZ VENDEDOR TESTE'))
# Uma página e pouco de normais numa terceira loja (Serra Sede), para a paginação.
for n in range(100, 160):
    BANCO.execute('INSERT INTO zs103_final VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (n, '2026-12-17 01:37:00', 'ZZCLI', '999.111.111-11', f'ZZ3{n:07d}', 'PIX', 'ZFAN',
                   f'93{n:08d}', MES.isoformat(), '22000001', 'ZZ ACESSORIO', '', 10, 0, 10, 'E038', 'COM NF', ''))
sap_no_ar = True
# Sufixo por execução: um teste anterior que caiu no meio (rede) pode ter deixado a transação aberta no servidor
# segurando os mesmos nomes; com o sufixo este não fica esperando por ela.
RODADA = f'{os.getpid()}'


def consultar(sql, parametros=()):
    if not sap_no_ar:
        raise SapIndisponivel('Não deu para conectar no MySQL do SAP: teste')
    if 'zs103_final' not in sql:
        raise AssertionError(sql)
    sql = sql.replace('%s', '?')
    par = [p.isoformat() if hasattr(p, 'isoformat') else p for p in parametros]
    return [dict(r) for r in BANCO.execute(sql, par).fetchall()]


marcador = transaction.atomic()
marcador.__enter__()
try:
    with override_settings(ROOT_URLCONF='zz_urls_api_sap_vendas'), \
            mock.patch.object(mysql, '_consultar', side_effect=consultar), \
            mock.patch.object(mysql, 'conexao', side_effect=AssertionError('teste tentou ler o MySQL do SAP')), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch.dict(est.APELIDOS, {f'ZZ MONTSERRAT SAP VENDAS {RODADA}': '047E', f'ZZ GLORIA SAP VENDAS {RODADA}': '065E'}):
        loja = Sector.objects.create(name=f'ZZ Montserrat SAP Vendas {RODADA}')
        gloria = Sector.objects.create(name=f'ZZ Gloria SAP Vendas {RODADA}')
        sede = Sector.objects.create(name=f'ZZ Sede SAP Vendas {RODADA}')

        def novo(apelido, setor, hierarquia='PADRAO'):
            return User.objects.create_user(
                username=f'zzsapv{RODADA}.{apelido}', email=f'zzsapv{RODADA}.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZSapV{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

        chefe, gerente, cn, escritorio, liberado = (novo('chefe', sede, 'SUPERADMIN'), novo('gerente', loja),
                                                    novo('cn', gloria), novo('escritorio', sede), novo('liberado', sede))
        UserModuleAccess.objects.create(user=liberado, module_key='sap')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cs, cg, cc, ce, cl = (entrar(u) for u in (chefe, gerente, cn, escritorio, liberado))

        # Vivo GO (espelho no Postgres, dentro da transação): serviço do cliente do varejo, um cancelado, um pré-pago
        for chave, cpf, dia, item, venda, canc in (
                ('zzsapv-s1', '99900100204', MES, 'ZZ VIVO CONTROLE 15GB', 'ZZVG-7001', None),
                ('zzsapv-s2', '99900100204', MES, 'ZZ VIVO TOTAL', 'ZZVG-7002', MES),
                ('zzsapv-s3', '99900100204', MES, '', 'ZZVG-7003', None),
                ('zzsapv-s4', '99900100204', ANTES, 'ZZ OUTRO DIA', 'ZZVG-7004', None)):
            CompraVivoGo.objects.create(chave=f'{chave}-{RODADA}', tipo='S', cpf=cpf, data_venda=dia, item=item, id_venda=venda,
                                        data_cancelamento=canc, plano='ZZ PRE PAGO' if not item else '')

        def get(c, **params):
            caches['default'].clear()
            return c.get(URL, params)

        def ordens(j):
            return {l['ordem'] for l in j['resultados']}

        print('== QUEM ENTRA ==')
        t('sem token: 401', Client().get(URL).status_code == 401)
        r = get(ce)
        j = r.json()
        t('escritório sem loja entra e não vê venda (sem_loja)', r.status_code == 200 and j['sem_loja'] and not j['resultados']
          and j['dash'] is None and j['total'] == 0, j)

        print('\n== ESCOPO ==')
        j = get(cs).json()
        lojas_vistas = {l['escritorio'] for x in (1, 2) for l in get(cs, pagina=x).json()['resultados']}
        t('SUPERADMIN vê a rede (as três lojas)', j['ve_a_rede'] and j['total'] == 11 + 60
          and lojas_vistas == {'E047', 'E065', 'E038'}, (j['total'], lojas_vistas))
        t('SUPERADMIN tem as lojas para filtrar', any(l['valor'] == 'E047' and l['rotulo'] == 'Shopping Montserrat' for l in j['lojas']))
        j2 = get(cl).json()
        t('liberado na Visão SAP também vê a rede', j2['ve_a_rede'] and j2['total'] == j['total'])
        j = get(cs, loja='E065').json()
        t('SUPERADMIN filtra por loja', ordens(j) == {'ZZ00000006', 'ZZ00000007', 'ZZ00000041'}, ordens(j))
        j = get(cg).json()
        t('gerente só vê a loja do setor principal', not j['ve_a_rede'] and j['loja_do_usuario'] == 'Shopping Montserrat'
          and {l['escritorio'] for l in j['resultados']} == {'E047'} and not j['lojas'], j['loja_do_usuario'])
        j = get(cg, loja='E065').json()
        t('gerente pedindo outra loja pela URL continua na dele', {l['escritorio'] for l in j['resultados']} == {'E047'}
          and j['filtros']['loja'] == '')
        j = get(cc).json()
        t('consultora vê só a Glória', ordens(j) == {'ZZ00000006', 'ZZ00000007', 'ZZ00000041'}, ordens(j))

        print('\n== DASH ==')
        j = get(cg).json()
        d = j['dash']
        por = {c['chave']: c for c in d['cartoes']}
        t('quatro cartões na ordem da web', [c['chave'] for c in d['cartoes']] == ['normal', 'manual', 'renova', 'varejo'])
        t('normal: 3 vendas (2 itens na 1ª), sem o código entra em normal', por['normal']['vendas'] == 3 and por['normal']['itens'] == 4
          and por['normal']['valor'] == 5000 + 10 + 1999 + 120, por['normal'])
        t('manual, renova e varejo', (por['manual']['vendas'], por['renova']['vendas'], por['varejo']['vendas']) == (1, 1, 2)
          and por['varejo']['valor'] == 4900, por)
        t('sem NF: 2 vendas e o valor', d['sem_nf'] == 2 and d['valor_sem_nf'] == 5999 and d['vendas'] == 7, d)
        j = get(cg, tipo='varejo').json()
        t('o dash não leva o filtro de tipo', j['dash']['vendas'] == 7 and ordens(j) == {'ZZ00000004', 'ZZ00000008'})

        print('\n== FILTROS ==')
        t('código exato da ordem', ordens(get(cg, tipo='ZLVC').json()) == {'ZZ00000002'})
        t('sem código', ordens(get(cg, tipo='SEM').json()) == {'ZZ00000005'})
        t('tipo normal', ordens(get(cg, tipo='normal').json()) == {'ZZ00000001', 'ZZ00000005', 'ZZ00000040'})
        j = get(cg, nf='sem').json()
        t('só sem NF, marcadas', ordens(j) == {'ZZ00000004', 'ZZ00000005'} and all(l['sem_nf'] for l in j['resultados']))
        t('com NF', 'ZZ00000004' not in ordens(get(cg, nf='com').json()))
        t('pagamento', ordens(get(cg, pagamento='DINHEIRO').json()) == {'ZZ00000002'})
        t('o padrão é o mês (o antigo fica de fora)', 'ZZ00000009' not in ordens(get(cg).json()))
        j = get(cg, de='', ate='').json()
        t('período em branco = tudo', {'ZZ00000009', 'ZZ00000042'} <= ordens(j) and j['filtros']['de'] is None)
        j = get(cg, de=ANTES.isoformat(), ate=ANTES.isoformat()).json()
        t('período de/até', ordens(j) == {'ZZ00000009', 'ZZ00000042'}, ordens(j))
        t('busca por CPF com pontuação', ordens(get(cg, q=C_MARIA).json()) == {'ZZ00000001'})
        t('busca por CPF só com números', ordens(get(cg, q='99900100201').json()) == {'ZZ00000001'})
        t('busca por IMEI', ordens(get(cg, q='352222222222222').json()) == {'ZZ00000004'})
        t('busca por texto (produto)', ordens(get(cg, q='apple watch').json()) == {'ZZ00000005'})
        j = get(cg).json()
        t('opções: códigos e pagamentos', {'ZFAN', 'ZLVC', 'ZLVV', 'ZVNB', 'SEM'} <= {x['valor'] for x in j['tipos']}
          and {'PIX', 'DINHEIRO'} <= {x['valor'] for x in j['pagamentos']} and len(j['categorias']) == 4)
        um = next(l for l in j['resultados'] if l['imei'] == '356789012345671')
        t('linha item a item como na web', um['data'] == MES.isoformat() and um['categoria_rotulo'] == 'Venda normal'
          and um['loja'] == 'Shopping Montserrat' and um['desconto'] == 1 and um['valor'] == 5000 and um['tipo'] == 'ZFAN', um)

        print('\n== PÁGINAS ==')
        p1 = get(cs, loja='E038').json()
        p2 = get(cs, loja='E038', pagina=2).json()
        t('50 por página e mais uma', len(p1['resultados']) == 50 and p1['tem_mais'] and p1['paginas'] == 2
          and len(p2['resultados']) == 10 and not p2['tem_mais'] and p2['pagina'] == 2)
        t('sem repetir item entre as páginas', not ({l['id'] for l in p1['resultados']} & {l['id'] for l in p2['resultados']}))

        print('\n== PROJETO VAREJO ==')
        j = get(cs, tipo='varejo').json()
        t('filtro Projeto Varejo abre o detalhe', j['varejo_aberto'])
        v = next(l for l in j['resultados'] if l['ordem'] == 'ZZ00000004')
        jj = v['junto']
        t('levou junto: 2 produtos (outro dia fica de fora), na rede inteira', jj and jj['n_produtos'] == 2
          and {p['material'] for p in jj['produtos']} == {'ZZ CAPA IPHONE 15', 'ZZ CHIP GLORIA'} and v['junto_fim'], jj)
        t('serviços do Vivo GO: só ativos contam, cancelado marcado, pré-pago pelo plano', jj['n_servicos'] == 2
          and {(s['servico'], s['venda'], s['cancelado']) for s in jj['servicos']} ==
          {('ZZ VIVO CONTROLE 15GB', 'ZZVG-7001', False), ('ZZ VIVO TOTAL', 'ZZVG-7002', True), ('ZZ PRE PAGO', 'ZZVG-7003', False)}
          and not jj['nada'] and jj['dia'] == MES.isoformat(), jj['servicos'])
        s = next(l for l in j['resultados'] if l['ordem'] == 'ZZ00000008')
        t('quem não levou nada fica destacado', s['junto'] and s['junto']['nada'] and not s['junto']['produtos'], s['junto'])
        t('linha que não é varejo não tem detalhe', all(l['junto'] is None for l in get(cs, tipo='normal').json()['resultados']))
        j = get(cg, tipo='varejo').json()
        jj = next(l for l in j['resultados'] if l['ordem'] == 'ZZ00000004')['junto']
        t('gerente só vê o que saiu pelas lojas dele', [p['material'] for p in jj['produtos']] == ['ZZ CAPA IPHONE 15'], jj['produtos'])
        t('lista geral vem com o detalhe fechado', not get(cs).json()['varejo_aberto'])
        with mock.patch.object(CompraVivoGo.objects, 'filter', side_effect=RuntimeError('sem espelho')):
            jj = next(l for l in get(cs, tipo='varejo').json()['resultados'] if l['ordem'] == 'ZZ00000004')['junto']
        t('sem o espelho do Vivo GO os produtos continuam', jj['sem_vivogo'] and jj['n_produtos'] == 2 and not jj['servicos'])

        print('\n== IGUAL À WEB ==')
        web = Client()
        web.force_login(gerente)
        caches['default'].clear()
        h = web.get('/sap/vendas/', {'tipo': 'varejo'}).content.decode()
        t('a web mostra as mesmas ordens', all(f'data-ordem="{o}"' in h for o in ('ZZ00000004', 'ZZ00000008'))
          and 'data-ordem="ZZ00000007"' not in h)

        print('\n== SAP FORA DO AR ==')
        sap_no_ar = False
        r = get(cs)
        j = r.json()
        t('aviso amigável no lugar da lista', r.status_code == 200 and 'MySQL do SAP' in (j['erro'] or '') and not j['resultados']
          and j['dash'] is None, j)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
