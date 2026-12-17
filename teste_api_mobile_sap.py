"""App mobile — módulo Visão SAP (/api/mobile/v1/m/sap/), 14/12/2026.

Cobre: quem entra (todo mundo no Estoque; auditoria, painel, detalhe, marcar e atualizar só com liberação;
acessos e Estoque LP só o SUPERADMIN), a lista com abas, filtros, busca e páginas sem repetir, o detalhe,
marcar/reabrir com aviso aos gestores, a leitura do SAP pelo botão, o painel igual ao da web, os acessos
pessoa a pessoa, as abas do estoque, gavetas, sugestões, serial, histórico de vouchers e as planilhas por
link assinado (com a trava conferida de novo).

Nada sai daqui: o MySQL do SAP é um dublê (``_consultar``) e a conexão de verdade falha se for chamada;
``sincronizar`` e os avisos são dublês; a agenda da leitura (linha única de produção) não é gravada; caches
em memória antes do django.setup; tudo numa transação desfeita no fim.
"""
import json
import os
import sys
import types
from datetime import date, timedelta
from importlib import import_module
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-sap-{n}'} for n in _cfg.CACHES}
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
from auditoria_sap.models import (AgendaLeituraSap, ChaveAutomacaoSAP, DescontoRenovaHistorico, LinhaAuditoria,  # noqa: E402
                                  SincronizacaoAuditoria)
from users.models import Sector, UserModuleAccess  # noqa: E402

for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/sap'

urls_teste = types.ModuleType('zz_urls_api_sap')
urls_teste.urlpatterns = [path('api/mobile/v1/m/sap/', include('api_mobile.modulos.sap'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)
sys.modules['zz_urls_api_sap'] = urls_teste


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:500]}')


# ── O SAP de mentira ──────────────────────────────────────────────────────────
HOJE = timezone.localdate()
IQ, MB = 'iq09_20261214_080000', 'mb52_20261214_080100'


def excel(dias):
    return str((HOJE - timedelta(days=dias) - date(1899, 12, 30)).days)


def mb(centro, dep, material, livre=0, transito=0, nome=''):
    return {'centro': centro, 'nome_1': nome or f'EA MASTERCEL {centro}', 'deposito': dep, 'material': material,
            'texto_breve_material': f'DESC {material}', 'utilizacao_livre': str(livre), 'transito_e_te': str(transito),
            'bloqueado': '0', 'em_contr_qualidade': '0'}


def iq(material, serial, centro, dep, tipo='01', dias=10):
    return {'material': material, 'denominacao': f'DESC {material}', 'n_de_serie': serial, 'centro': centro,
            'deposito': dep, 'tipo_de_estoque': tipo, 'status_sistema': 'DEPS', 'status_usuario': None,
            'modificado_em': excel(dias)}


GALAXY, CARREGADOR = 'ZZGALAXY01', 'ZZCARREG01'
MUITOS = [f'ZZCAPA{i:03d}' for i in range(90)]
MB52 = [mb('064E', 'LVUT', GALAXY, livre=2), mb('220L', 'LVUT', GALAXY, livre=5), mb('057E', None, GALAXY, transito=1),
        mb('057E', 'LVUT', CARREGADOR, livre=1), mb('045E', 'LVUT', CARREGADOR, livre=3),
        *[mb('045E', 'LVUT', m, livre=1) for m in MUITOS],
        mb('018E', 'LVUT', GALAXY, livre=40, nome='LOJA SHOPPING VILA VELHA ES')]
IQ09 = [iq(GALAXY, '350000000000001', '064E', 'LVUT', dias=120), iq(GALAXY, '350000000000002', '064E', 'LVUT'),
        iq(GALAXY, '350000000000099', '057E', None, tipo='06'), iq(CARREGADOR, 'ZZSERIE0001', '057E', 'LVUT')]
CATALOGO = [{'cod_sap': GALAXY, 'cor': 'Azul', 'nome_comercial': 'ZZ Galaxy Teste 256GB', 'fabricante': 'ZZSamsung',
             'categoria': 'Smartphones', 'subcategoria': 'Android', 'gama': 'Média'},
            {'cod_sap': CARREGADOR, 'cor': 'Branco', 'nome_comercial': 'ZZ Carregador 20W', 'fabricante': 'ZZGeonav',
             'categoria': 'Essenciais', 'subcategoria': '', 'gama': None}]
VENDAS = [{'PDV': 'ANCHIETA', 'SKU': GALAXY, 'd30': 7, 'd90': 15, 'nome': 'ZZ Galaxy'},
          {'PDV': 'ANCHIETA', 'SKU': CARREGADOR, 'd30': 3, 'd90': 5, 'nome': 'ZZ Carregador'}]
RENOVA = [{'fabricante': 'ZZSamsung', 'modelo': 'ZZ Galaxy Teste 256GB', 'nome_comercial': 'ZZ Galaxy Teste 256GB',
           'desconto': '300.00', 'inicio': HOJE - timedelta(days=3), 'fim': HOJE + timedelta(days=3)}]
sap_no_ar = True


def consultar(sql, parametros=()):
    if not sap_no_ar:
        raise mysql.SapIndisponivel('fora do ar')
    if 'MAX(execucao_id)' in sql:
        return [{'iq09': IQ, 'mb52': MB}]
    for trecho, linhas in (('FROM estoque_mb52', MB52), ('FROM estoque_iq09', IQ09), ('produtos_nome_comercial', CATALOGO),
                           ('vw_vivogo_produtos_historico', VENDAS), ('descontos_fabricante', RENOVA)):
        if trecho in sql:
            return [dict(r) for r in linhas]
    raise AssertionError(sql)


agenda = AgendaLeituraSap(pk=1, ativo=True, intervalo_horas=3)
marcador = transaction.atomic()
marcador.__enter__()
try:
    with override_settings(ROOT_URLCONF='zz_urls_api_sap'), \
            mock.patch.object(mysql, '_consultar', side_effect=consultar), \
            mock.patch.object(mysql, 'conexao', side_effect=AssertionError('teste tentou ler o MySQL do SAP')), \
            mock.patch.object(est, 'guardar_historico_renova', return_value=0), \
            mock.patch.object(est, 'guardar_renova_da_tabela', return_value=(0, 0)), \
            mock.patch.object(AgendaLeituraSap, 'get', return_value=agenda), \
            mock.patch.object(AgendaLeituraSap, 'save') as salvar_agenda, \
            mock.patch('auditoria_sap.views.sincronizar') as sincronizar, \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('notifications.services.notification_service.send_notification') as notificar:
        est._MEMORIA.clear()
        anchieta = Sector.objects.create(name='ZZ Anchieta SAP App')
        with mock.patch.dict(est.APELIDOS, {'ZZ ANCHIETA SAP APP': '057E'}):

            def novo(apelido, hierarquia='PADRAO'):
                return User.objects.create_user(
                    username=f'zzsap.{apelido}', email=f'zzsap.{apelido}@exemplo-teste.local', password='S3nha!teste',
                    first_name=f'ZZSap{apelido.title()}', last_name='Teste', sector=anchieta, hierarchy=hierarquia)

            comum, liberado, gestor, admin, chefe = (novo('comum'), novo('liberado'), novo('gestor'),
                                                     novo('admin', 'ADMIN'), novo('chefe', 'SUPERADMIN'))
            UserModuleAccess.objects.create(user=liberado, module_key='sap')
            UserModuleAccess.objects.create(user=gestor, module_key='sap.gestor')

            def entrar(u):
                r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                                  content_type='application/json')
                return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

            cc, cl, cg, ca, cs = (entrar(u) for u in (comum, liberado, gestor, admin, chefe))

            def post(c, caminho, **corpo):
                return c.post(M + caminho, json.dumps(corpo), content_type='application/json')

            agora = timezone.now()
            SincronizacaoAuditoria.objects.create(total=3, novas=1, segundos=30)

            def linha(i, **kw):
                base = dict(chave=f'zzsap{i:035d}', tipo_erro='SERIAL ERRADO NO VIVO GO', data_venda=HOJE, pdv='ZZLOJA SAP',
                            id_venda=f'ZZV{i:04d}', nome_cliente='ZZ Cliente App', produto_vivogo='ZZ Aparelho',
                            valor_sap='100.00', valor_vivogo='80.00', diferenca_valor='20.00',
                            diferenca_explicita='SERIAL DIFERENTE', dados={'TIPO_ERRO': 'SERIAL ERRADO', 'VALOR_SAP': 100.5})
                base.update(kw)
                return LinhaAuditoria(**base)

            LinhaAuditoria.objects.bulk_create(
                # mesma venda e mesma data: é onde a paginação sem desempate repetiria linha
                [linha(i, id_venda='ZZVMESMA') for i in range(60)]
                + [linha(100, tipo_erro='SEM NF', status_nf='SEM NF', id_venda='ZZVSEMNF'),
                   linha(101, tipo_erro='VENDA NÃO ENCONTRADA NO SAP', id_venda='ZZVNAOSAP'),
                   linha(102, id_venda='ZZVANTIGA', data_venda=HOJE.replace(day=1) - timedelta(days=3)),
                   linha(103, id_venda='ZZVPEND', resolvida=True, resolvida_em=agora - timedelta(days=2), resolvida_por=liberado),
                   linha(104, id_venda='ZZVSAIU', resolvida=True, ativa=False, resolvida_em=agora, resolvida_por=liberado)])
            alvo = LinhaAuditoria.objects.get(id_venda='ZZVSEMNF')

            print('== QUEM ENTRA ==')
            r = cc.get(f'{M}/')
            j = r.json()
            t('pessoa comum entra no módulo, só com o estoque', r.status_code == 200 and not any(
                j[k] for k in ('auditoria', 'renova', 'automacao', 'e_gestor', 'gestores', 'estoque_lp', 'ultima', 'caminho_automacao')), j)
            t('sem token: 401', Client().get(f'{M}/').status_code == 401)
            negados = [('get', '/auditoria/'), ('get', '/painel/'), ('get', f'/linha/{alvo.pk}/'),
                       ('post', f'/linha/{alvo.pk}/marcar/'), ('post', '/atualizar/'), ('get', '/gestores/'),
                       ('post', '/gestores/'), ('get', '/estoque-lp/'), ('get', '/estoque-lp/lista/'),
                       ('get', f'/estoque-lp/produto/?material={GALAXY}'), ('get', f'/estoque-lp/unidades/?centro=018E&material={GALAXY}'),
                       ('get', '/estoque-lp/sugestoes/?q=ga')]
            for quem, c in (('comum', cc), ('ADMIN sem liberação', ca)):
                codigos = {p: (c.get(M + p) if m == 'get' else post(c, p, resolvida=True, secao='acessos', pessoa=comum.pk,
                                                                   liberar=True)).status_code for m, p in negados}
                t(f'{quem}: 403 em tudo que não é o estoque', set(codigos.values()) == {403}, codigos)
            alvo.refresh_from_db()
            t('e nada mudou', not alvo.resolvida and not UserModuleAccess.objects.filter(user=comum, module_key='sap').exists())
            j = cl.get(f'{M}/').json()
            t('liberado: auditoria, Renova e automação; sem gestão nem LP', j['auditoria'] and j['renova'] and j['automacao']
              and not j['e_gestor'] and not j['gestores'] and not j['estoque_lp'], j)
            t('liberado: 403 para atualizar, acessos e LP', [post(cl, '/atualizar/').status_code, cl.get(f'{M}/gestores/').status_code,
              cl.get(f'{M}/estoque-lp/').status_code] == [403] * 3)
            j = cg.get(f'{M}/').json()
            t('gestor atualiza, mas não mexe nos acessos', j['e_gestor'] and not j['gestores'] and cg.get(f'{M}/gestores/').status_code == 403)
            t('SUPERADMIN vê tudo', all(cs.get(f'{M}/').json()[k] for k in ('auditoria', 'e_gestor', 'gestores', 'estoque_lp')))

            print('\n== AUDITORIA ==')
            F = {'loja': 'ZZLOJA SAP'}
            j = cl.get(f'{M}/auditoria/', F).json()
            t('abre na aba Serial, no mês atual, nas abertas', j['filtros']['grupo'] == 'serial' and j['filtros']['situacao'] == 'abertas'
              and j['filtros']['mes'] == f'{HOJE:%Y-%m}' and j['total'] == 60, (j['filtros'], j['total']))
            t('resumo, abas e seletores vêm na 1ª página', j['resumo']['abertas'] == 60 and j['resumo']['em_risco'] == 1200.0
              and {g['valor']: g['n'] for g in j['grupos']} == {'serial': 60, 'vivogo': 0, 'nao_sap': 1, 'sem_nf': 1}
              and j['situacoes'][0]['valor'] == 'abertas' and 'Zzloja Sap' in [l['rotulo'] for l in j['lojas']], j['grupos'])
            t('avisa das abertas de meses anteriores', j['abertas_antes'] >= 1)
            t('página de 50 com mais a carregar', len(j['resultados']) == 50 and j['tem_mais'])
            j2 = cl.get(f'{M}/auditoria/', {**F, 'pagina': 2}).json()
            ids = [l['id'] for l in j['resultados'] + j2['resultados']]
            t('2ª página sem repetir linha e sem o resumo', len(ids) == len(set(ids)) == 60 and not j2['tem_mais']
              and 'resumo' not in j2, (len(ids), len(set(ids))))
            l0 = j['resultados'][0]
            t('linha como no cartão da web', l0['loja'] == 'Zzloja Sap' and l0['diferenca'] == 20.0 and l0['valor_sap'] == 100.0
              and l0['tipo'] == 'SERIAL ERRADO NO VIVO GO' and l0['tambem'] is None and l0['estado'] == '', l0)
            j = cl.get(f'{M}/auditoria/', {**F, 'grupo': 'todos', 'situacao': 'todas', 'mes': 'todos', 'q': 'ZZVANTIGA'}).json()
            t('busca por venda em todos os meses', [l['venda'] for l in j['resultados']] == ['ZZVANTIGA'], j['resultados'])
            j = cl.get(f'{M}/auditoria/', {**F, 'situacao': 'pendentes'}).json()
            t('resolvida antes da última leitura e ainda lá: pendente', [(l['venda'], l['estado']) for l in j['resultados']]
              == [('ZZVPEND', 'pendente')], j['resultados'])
            j = cl.get(f'{M}/auditoria/', {**F, 'situacao': 'todas', 'presenca': 'sairam'}).json()
            t('a que saiu do SAP: corrigida', [(l['venda'], l['estado']) for l in j['resultados']] == [('ZZVSAIU', 'corrigida')])
            j = cl.get(f'{M}/auditoria/', {**F, 'de': f'{HOJE:%Y-%m-%d}', 'ate': f'{HOJE:%Y-%m-%d}'}).json()
            t('De/Até vira período personalizado', j['periodo'] == 'Período personalizado' and j['filtros']['de'] == str(HOJE))

            r = cl.get(f'{M}/linha/{alvo.pk}/')
            j = r.json()
            t('detalhe com as colunas do SAP e o histórico', r.status_code == 200 and j['linha']['tipo'] == 'SEM NF'
              and {'coluna': 'VALOR SAP', 'valor': '100.5'} in j['campos'] and j['historico'] == [], j)
            t('linha que não existe: 404', cl.get(f'{M}/linha/999999999/').status_code == 404)
            # IMEI errado (15/12/2026): o app mostra os dois seriais, de cada lado, e por que casou.
            ficha = {'serial_vivogo': '356938035643801', 'serial_sap': '356938035643809', 'venda': 'ZZVIMEI', 'nota': 'ZZNF1',
                     'produto_vivogo': 'ZZ Aparelho', 'produto_sap': 'ZZ Aparelho SAP', 'valor_vivogo': '80.00',
                     'valor_sap': '100.00', 'data_vivogo': '01/12/2026', 'data_sap': '02/12/2026',
                     'motivo': 'mesmo CPF, 1 dia e um dígito trocado', 'duvida': ''}
            li = LinhaAuditoria.objects.create(chave='zzsapimei' + '0' * 31, tipo_erro='IMEI ERRADO', data_venda=HOJE,
                                               pdv='ZZLOJA SAP', id_venda='', nome_cliente='ZZ Cliente App',
                                               dados={'IMEI_ERRADO': ficha})
            lj = cl.get(f'{M}/linha/{li.pk}/').json().get('linha', {})
            t('IMEI errado: o par inteiro, a venda/nota da ficha e o motivo no texto', lj.get('imei_errado') == ficha
              and lj.get('venda') == 'ZZVIMEI' and lj.get('nota') == 'ZZNF1' and 'Por que casou' in (lj.get('diferente') or ''), lj)
            lc = LinhaAuditoria.objects.create(chave='zzsapconf' + '0' * 31, tipo_erro='VENDA NÃO ENCONTRADA NO SAP',
                                               data_venda=HOJE, pdv='ZZLOJA SAP', id_venda='ZZVCONF',
                                               dados={'CONFERIR_IMEI': '356938035643817'})
            lj = cl.get(f'{M}/linha/{lc.pk}/').json().get('linha', {})
            t('palpite sem certeza: "Conferir" com o outro serial', lj.get('imei_errado') is None
              and lj.get('conferir_imei') == '356938035643817', lj)
            LinhaAuditoria.objects.filter(pk__in=[li.pk, lc.pk]).delete()

            t('marcar sem dizer o quê: 400', post(cl, f'/linha/{alvo.pk}/marcar/').status_code == 400)
            r = post(cl, f'/linha/{alvo.pk}/marcar/', resolvida=True, observacao='ZZ nota emitida')
            alvo.refresh_from_db()
            t('marcar guarda quem e a observação', r.status_code == 200 and alvo.resolvida and alvo.resolvida_por_id == liberado.pk
              and alvo.observacao == 'ZZ nota emitida' and r.json()['linha']['estado'] == 'aguardando', r.content)
            t('e avisa os gestores (menos quem marcou)', notificar.called and gestor in notificar.call_args[0][0]
              and liberado not in notificar.call_args[0][0])
            r = post(cg, f'/linha/{alvo.pk}/marcar/', resolvida=False)
            alvo.refresh_from_db()
            t('reabrir entra no histórico', not alvo.resolvida and len(cl.get(f'{M}/linha/{alvo.pk}/').json()['historico']) == 2)

            sincronizar.return_value = {'total': 3, 'novas': 1, 'atualizadas': 0, 'sumiram': 0, 'segundos': 31}
            r = post(cg, '/atualizar/')
            t('gestor atualiza do SAP', r.status_code == 200 and sincronizar.call_count == 1 and '3 linhas' in r.json()['mensagem'], r.content)
            sincronizar.side_effect = mysql.SapIndisponivel('view sumiu')
            r = post(cg, '/atualizar/')
            t('SAP fora do ar: 400 com o motivo', r.status_code == 400 and 'view sumiu' in r.json()['erro'], r.content)

            print('\n== PAINEL ==')
            r = cl.get(f'{M}/painel/', F)
            j = r.json()
            t('números do painel', r.status_code == 200 and j['numeros']['abertas'] == 62 and j['numeros']['pendentes'] == 1
              and j['numeros']['corrigidas'] == 1 and j['numeros']['valor_aberto'] == 1240.0, r.content[:400])
            t('quadros: loja, tipo, idade, quem, ritmo', j['por_loja'][0]['loja'] == 'Zzloja Sap' and j['por_loja'][0]['abertas'] == 62
              and {x['tipo']: x['abertas'] for x in j['por_tipo']}['SEM NF'] == 1 and j['idade'][0]['n'] == 62
              and j['quem'][0]['nome'] == 'ZZSapLiberado Teste' and len(j['ritmo']) == 30 and len(j['maiores']) == 10, j['por_loja'])
            t('resolvidas com o que aconteceu depois', {l['venda']: l['estado'] for l in j['resolvidas']}
              == {'ZZVPEND': 'pendente', 'ZZVSAIU': 'corrigida'} and len(j['resolvidas_pendentes']) == 1)
            from auditoria_sap import views as web_sap
            from django.shortcuts import render as render_do_django
            t('a view da web segue intacta', web_sap.render is render_do_django)

            print('\n== ACESSOS ==')
            j = cs.get(f'{M}/gestores/').json()
            p = {x['id']: x for x in j['pessoas']}
            t('lista com quem tem acesso e quem é gestor', p[liberado.pk]['acesso'] and not p[liberado.pk]['gestor']
              and p[gestor.pk]['gestor'] and not p[comum.pk]['acesso'] and j['agenda']['intervalo_horas'] == 3)
            antes = set(UserModuleAccess.objects.filter(module_key='sap').values_list('user_id', flat=True))
            r = post(cs, '/gestores/', secao='acessos', pessoa=comum.pk, liberar=True)
            depois = set(UserModuleAccess.objects.filter(module_key='sap').values_list('user_id', flat=True))
            t('libera uma pessoa sem mexer nas outras', r.status_code == 200 and depois == antes | {comum.pk}
              and {x['id']: x for x in r.json()['pessoas']}[comum.pk]['acesso'], r.content[:300])
            t('e ela passa a ver a auditoria', cc.get(f'{M}/auditoria/', F).status_code == 200)
            r = post(cs, '/gestores/', secao='acessos', pessoa=comum.pk, liberar=False)
            t('tira o acesso e ela volta só para o estoque', r.status_code == 200 and cc.get(f'{M}/auditoria/').status_code == 403)
            r = post(cs, '/gestores/', secao='gestores', pessoa=liberado.pk, liberar=True)
            t('marca gestor', r.status_code == 200 and UserModuleAccess.objects.filter(user=liberado, module_key='sap.gestor').exists())
            t('pedido incompleto: 400', [post(cs, '/gestores/').status_code, post(cs, '/gestores/', secao='acessos').status_code,
              post(cs, '/gestores/', secao='acessos', pessoa=comum.pk, liberar='nao').status_code] == [400] * 3)
            r = post(cs, '/gestores/', secao='agenda', ativo=False, intervalo_horas=6)
            t('leitura automática: desliga e muda o intervalo', r.status_code == 200 and salvar_agenda.called and agenda.ativo is False
              and agenda.intervalo_horas == 6, r.content[:200])

            print('\n== ESTOQUE ==')
            r = cc.get(f'{M}/estoque/')
            j = r.json()
            t('abre na loja de quem entra', r.status_code == 200 and j['loja'] == '057E' == j['minha_loja']
              and j['resumo'] == {'livre': 1, 'transito': 1, 'ruptura': 1, 'criticos': 1, 'sugestao': 8}, j.get('resumo', r.content[:300]))
            t('panorama: lojas, saúde, urgentes com de onde buscar', len(j['panorama']['lojas']) == 4
              and {s['chave']: s['qtd'] for s in j['panorama']['saude']}['critico'] == 1
              and j['panorama']['urgentes'][0]['buscar_em']['centro'] == '064E', j['panorama']['urgentes'])
            t('os centros de LP ficam de fora', not any(l['centro'] == '018E' for l in j['lojas']))
            j = cc.get(f'{M}/estoque/', {'loja': 'todas'}).json()
            t('a rede inteira', j['loja'] is None and j['resumo']['livre'] == 101, j['resumo'])
            j = cc.get(f'{M}/estoque/lista/', {'aba': 'disponivel', 'q': 'galaxy'}).json()
            x = j['resultados'][0]
            t('disponível: zerado na loja, onde tem e o mais perto', x['na_loja'] == 0 and x['rede'] == 7
              and [(o['centro'], o['qtd']) for o in x['onde']] == [('064E', 2), ('220L', 5)]
              and x['mais_perto']['centro'] == '064E' and x['produto']['voucher']['desconto'] == 300.0, x)
            p1 = cc.get(f'{M}/estoque/lista/', {'aba': 'disponivel', 'loja': 'todas'}).json()
            vistos, pagina = list(p1['resultados']), p1
            while pagina['tem_mais']:
                pagina = cc.get(f'{M}/estoque/lista/', {'aba': 'disponivel', 'loja': 'todas', 'pagina': pagina['pagina'] + 1}).json()
                vistos += pagina['resultados']
            t('páginas de 40, tudo uma vez só', len(p1['resultados']) == 40 and p1['total'] == 92 == len(vistos)
              == len({v['produto']['material'] for v in vistos}), (p1['total'], len(vistos)))
            for _ in range(2):                             # a 2ª vem da lista guardada: não pode vir estragada
                r = cc.get(f'{M}/estoque/lista/', {'aba': 'simples', 'q': 'galaxy'})
            x = r.json()['resultados'][0]
            t('simplificada: duas leituras seguidas iguais', r.status_code == 200 and x['lojas_com_saldo'] == 2
              and x['onde'][0]['centro'] == '064E' and x['na_loja'] == 0, x)
            j = cc.get(f'{M}/estoque/lista/', {'aba': 'transito'}).json()
            t('em trânsito', [(x['produto']['material'], x['na_loja']) for x in j['resultados']] == [(GALAXY, 1)])
            j = cc.get(f'{M}/estoque/lista/', {'aba': 'reposicao', 'situacao': 'critico'}).json()
            x = j['resultados'][0]
            t('reposição: contagem por situação, cobertura e sugestão', {s['valor']: s['n'] for s in j['situacoes']}
              == {'': 2, 'critico': 1, 'ruptura': 0, 'insuficiente': 1, 'ok': 0} and x['cobertura'] == 14 and x['sugestao'] == 6
              and j['sugestao'] == 6, j)
            j = cc.get(f'{M}/estoque/lista/', {'aba': 'detalhado', 'loja': 'todas', 'idade': 'mais90'}).json()
            t('detalhado parado há mais de 90 dias', [(u['serial'], u['dias']) for u in j['resultados']] == [('350000000000001', 120)])
            j = cc.get(f'{M}/estoque/lista/', {'aba': 'produtos', 'fabricante': 'ZZGeonav'}).json()
            t('produtos por fabricante', [(x['produto']['material'], x['livre']) for x in j['resultados']] == [(CARREGADOR, 4)], j)
            j = cc.get(f'{M}/estoque/lista/', {'serial': '000099'}).json()
            t('acha a unidade pelo serial em qualquer loja', [(u['serial'], u['loja']) for u in j['achados']]
              == [('350000000000099', 'Anchieta')], j.get('achados'))
            j = cc.get(f'{M}/estoque/produto/', {'material': GALAXY, 'minha': '057E'}).json()
            t('gaveta do produto: voucher e lojas por distância', j['renova']['desconto'] == 300.0 and j['livre_rede'] == 7
              and [l['centro'] for l in j['lojas']] == ['057E', '064E', '220L'], j)
            t('produto sem material: 400 com o motivo', cc.get(f'{M}/estoque/produto/').json()['erro'] == 'Produto inválido.')
            j = cc.get(f'{M}/estoque/unidades/', {'centro': '064E', 'material': GALAXY, 'minha': '057E'}).json()
            t('seriais da loja', j['quantidade'] == 2 and [u['dias'] for u in j['unidades']] == [120, 10] and j['km'] > 0)
            j = cc.get(f'{M}/estoque/sugestoes/', {'q': 'zz galax'}).json()
            t('sugestões', [s['nome'] for s in j['sugestoes']] == ['ZZ Galaxy Teste 256GB'], j)

            DescontoRenovaHistorico.objects.create(modelo='ZZ Fone App', chave='zzfoneapp', desconto='150', inicio=HOJE - timedelta(days=90),
                                                   fim=HOJE - timedelta(days=60))
            j = cc.get(f'{M}/estoque/renova-historico/', {'q': 'app zz'}).json()
            t('histórico dos vouchers', [(h['modelo'], h['desconto'], h['situacao']) for h in j['resultados']]
              == [('ZZ Fone App', 150.0, 'encerrado')] and not j['tem_mais'], j)
            t('só o que valia na data', cc.get(f'{M}/estoque/renova-historico/', {'q': 'app zz', 'data': str(HOJE)}).json()['total'] == 0)

            print('\n== PLANILHAS ==')
            j = cc.get(f'{M}/estoque/exportar/', {'tipo': 'detalhado', 'loja': 'todas', 'idade': 'mais90'}).json()
            r = Client().get(j['url'])
            texto = b''.join(r.streaming_content).decode('utf-8-sig')
            t('CSV do detalhado com os filtros', r.status_code == 200 and '350000000000001' in texto and 'ZZSERIE0001' not in texto
              and j['nome'].endswith('.csv'), texto[:300])
            r = Client().get(cc.get(f'{M}/estoque/exportar/', {'tipo': 'reposicao'}).json()['url'])
            from io import BytesIO

            from openpyxl import load_workbook
            wb = load_workbook(BytesIO(b''.join(r.streaming_content)))
            t('Excel do que pedir, da loja escolhida', r.status_code == 200 and wb.sheetnames == ['Resumo', 'Anchieta'], wb.sheetnames)
            t('tipo desconhecido: 400', cc.get(f'{M}/estoque/exportar/').status_code == 400)
            url = cc.get(f'{M}/estoque/exportar/', {'tipo': 'detalhado'}).json()['url']
            User.objects.filter(pk=comum.pk).update(is_active=False)
            t('conta desativada não abre o link', Client().get(url).status_code == 404)
            User.objects.filter(pk=comum.pk).update(is_active=True)

            print('\n== ESTOQUE LP ==')
            j = cs.get(f'{M}/estoque-lp/').json()
            t('SUPERADMIN vê só os centros de LP, sem reposição', [l['centro'] for l in j['lojas']] == ['018E'] and j['resumo']['livre'] == 40
              and {a['valor'] for a in j['abas']} == {'inicio', 'disponivel', 'simples', 'transito', 'produtos'}, j['abas'])
            j = cs.get(f'{M}/estoque-lp/lista/', {'aba': 'disponivel'}).json()
            t('lista do LP não se mistura com a da rede', [(x['produto']['material'], x['rede']) for x in j['resultados']] == [(GALAXY, 40)])
            j = cs.get(f'{M}/estoque-lp/produto/', {'material': GALAXY}).json()
            t('gaveta do LP', j['livre_rede'] == 40)

            print('\n== CUIDADOS ==')
            chave = ChaveAutomacaoSAP.objects.first()
            segredo = next((str(v) for k, v in vars(chave).items() if k in ('chave', 'valor', 'token')), '') if chave else ''
            corpo = b''.join(cs.get(M + p).content for p in ('/', '/painel/', '/gestores/', '/estoque/')).decode()
            t('a chave da automação não sai pela API', (not segredo or segredo not in corpo)
              and cs.get(f'{M}/').json()['caminho_automacao'] == '/sap/automacao/')
            sap_no_ar = False
            est._MEMORIA.clear()
            caches['default'].clear()
            r = cc.get(f'{M}/estoque/')
            t('SAP fora do ar: 503 com a explicação', r.status_code == 503 and 'fora do ar' in r.json()['erro'], r.content[:200])
            t('e a planilha também avisa', cc.get(f'{M}/estoque/exportar/', {'tipo': 'reposicao'}).status_code == 503)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
