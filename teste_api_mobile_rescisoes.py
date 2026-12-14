"""API do app — Rescisões (/m/rescisoes/): dados sensíveis do Departamento Pessoal.

O centro do teste é o acesso: cada pessoa vê no app exatamente o que vê na web (conferido lado a lado, rescisão
por rescisão e documento por documento), inclusive pelo link assinado. Depois, o fluxo inteiro: lançar, anexar,
enviar, devolver, editar, aprovar, pagar, encerrar, reabrir, cancelar, prazos e acessos.
Tudo numa transação desfeita; storage em memória, cache em LocMem; nenhum aviso sai (sino e push em dublê).
"""
import os
import sys
from datetime import date, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-resc-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import include, path  # noqa: E402

import api_mobile.modulos as modulos  # noqa: E402
import api_mobile.urls as rotas  # noqa: E402

CHAVE = 'rescisoes'
if CHAVE not in modulos.CHAVES:                # enquanto a integração não registra o módulo
    modulos.CHAVES.append(CHAVE)
    rotas.urlpatterns.append(path(f'm/{CHAVE}/', include(f'api_mobile.modulos.{CHAVE}')))

from acess.models import Colaborador, PedidoDesligamento  # noqa: E402
from rescisoes.models import AcessoRescisoes, ConfigRescisoes, Documento, Rescisao  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
R = Rescisao
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/{CHAVE}'
JSON = {'content_type': 'application/json'}


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def arq(nome='doc.pdf', conteudo=b'%PDF-1.4 zz'):
    return SimpleUploadedFile(nome, conteudo, content_type='application/pdf')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

AVISOS = []
memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(Documento._meta.get_field('arquivo'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('notifications.push_utils.send_push_notification_to_users', side_effect=AssertionError('push real')), \
            mock.patch('rescisoes.servicos.enviar_avisos', side_effect=lambda ids, titulo, *a, **k: AVISOS.append((set(ids), titulo))):
        loja_a = Sector.objects.create(name='ZZ Loja Rescisão A')
        loja_b = Sector.objects.create(name='ZZ Loja Rescisão B')

        def novo(apelido, hierarquia='PADRAO', papel=None, lojas=(), setor=None):
            u = User.objects.create_user(
                username=f'zzre.{apelido}', email=f'zzre.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZRe{apelido.title()}', last_name='Teste', sector=setor or loja_a, hierarchy=hierarquia)
            if papel:
                AcessoRescisoes.objects.create(user=u, papel=papel).lojas.set(lojas)
            return u

        pessoas = {
            'chefe': novo('chefe', 'SUPERADMIN'), 'dp': novo('dp', papel='DP'),
            'gestor_a': novo('gestora', papel='GESTOR', lojas=[loja_a]), 'gestor_todas': novo('gestort', papel='GESTOR'),
            'contas': novo('contas', papel='CONTAS_PAGAR'), 'fora': novo('fora'), 'admin': novo('admin', 'ADMIN'),
        }

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'}, **JSON)
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        app = {k: entrar(u) for k, u in pessoas.items()}
        web = {}
        for k, u in pessoas.items():
            web[k] = Client()
            web[k].force_login(u)

        colab = novo('joao', setor=loja_a)
        User.objects.filter(pk=colab.pk).update(cpf='11144477735', job_title='ZZ Consultor', salary='2345.67',
                                                admission_date=date(2022, 1, 10), pix_key='zzpix')
        config = ConfigRescisoes.atual()
        config.docs_envio, config.docs_encerramento = ['TRCT'], ['TRCT_ASSINADO', 'ESOCIAL']
        config.dias_envio_dp, config.antecedencia_contas_pagar, config.dias_alerta = 2, 3, 2
        config.aprovacoes_necessarias, config.antecipar_dia_util = 1, True
        config.save()
        hoje = date.today()

        print('== SEM ACESSO ==')
        leituras = ['/', '/nova/', '/previa/', '/colaboradores/?q=zz', '/configuracoes/', '/1/', '/1/editar/']
        t('sem token: 401 em tudo', all(Client().get(M + r).status_code == 401 for r in leituras))
        for quem in ('fora', 'admin'):
            t(f'{quem}: 403 em todas as leituras e gravações', all(app[quem].get(M + r).status_code == 403 for r in leituras)
              and all(app[quem].post(M + r, {}, **JSON).status_code == 403 for r in ('/nova/', '/1/acao/', '/1/editar/', '/configuracoes/')))
        tem = {k: CHAVE in [m['chave'] for m in c.get(f'{BASE}/modulos/').json()] for k, c in app.items()}
        t('o módulo aparece só para quem tem papel', tem == {'chefe': True, 'dp': True, 'gestor_a': True, 'gestor_todas': True,
                                                             'contas': True, 'fora': False, 'admin': False}, tem)

        print('== SÓ O DP LANÇA ==')
        for rota in ('/nova/', '/previa/?data_desligamento=2026-12-01', '/colaboradores/?q=zzre'):
            codigos = {k: app[k].get(M + rota).status_code for k in ('chefe', 'dp', 'gestor_a', 'gestor_todas', 'contas')}
            t(f'GET {rota.split("?")[0]}: DP e SUPERADMIN; gestor e contas 404', codigos == {
                'chefe': 200, 'dp': 200, 'gestor_a': 404, 'gestor_todas': 404, 'contas': 404}, codigos)
        achados = app['dp'].get(f'{M}/colaboradores/', {'q': 'ZZReJoao'}).json()['resultados']
        t('busca traz os dados do cadastro', len(achados) == 1 and achados[0]['salario'] == '2345.67' and achados[0]['pix'] == 'zzpix', achados)
        j = app['dp'].get(f'{M}/previa/', {'data_desligamento': '2026-12-01', 'motivo': 'SEM_JUSTA_CAUSA',
                                           'tipo_aviso': 'INDENIZADO', 'admissao': '2022-01-10'}).json()['previa']
        t('prévia oficial: pagamento em 10 dias e aviso de 42 dias', j['pagamento'] == '2026-12-11' and j['dias_aviso'] == 42, j)
        corpo = {'colaborador': colab.pk, 'filial': loja_a.pk, 'motivo': 'SEM_JUSTA_CAUSA', 'tipo_aviso': 'INDENIZADO',
                 'data_desligamento': (hoje - timedelta(days=1)).isoformat(), 'valor_liquido': '5.432,10', 'forma_pagamento': 'PIX'}
        t('gestor e contas não lançam', all(app[k].post(f'{M}/nova/', corpo).status_code == 404 for k in ('gestor_a', 'contas'))
          and not R.objects.filter(colaborador=colab).exists())
        r = app['dp'].post(f'{M}/nova/', {'colaborador': '', 'filial': loja_a.pk})
        t('campos obrigatórios: 400 com cada falta', r.status_code == 400 and 'Escolha o colaborador.' in r.json()['erros']
          and 'Informe a data do desligamento.' in r.json()['erros'], r.content[:300])
        r = app['dp'].post(f'{M}/nova/', {**corpo, 'doc_TRCT': arq('virus.exe')})
        t('documento de tipo proibido: 400 e nada lançado', r.status_code == 400 and not R.objects.filter(colaborador=colab).exists())
        r = app['dp'].post(f'{M}/nova/', {**corpo, 'doc_TRCT': arq('trct.pdf', b'TRCT')})
        t('lançada com o documento', r.status_code == 201, r.content[:300])
        pk = r.json()['id']
        resc = R.objects.get(pk=pk)
        t('o que ficou em branco veio do cadastro', resc.cargo == 'ZZ Consultor' and str(resc.salario) == '2345.67'
          and resc.dados_pagamento == 'PIX: zzpix' and str(resc.valor_liquido) == '5432.10' and resc.criado_por == pessoas['dp'])

        print('== LADO A LADO COM A WEB ==')
        outras = {pk: resc}
        for loja in (loja_a, loja_b):
            for st, _rotulo in R.STATUS:
                x = R.objects.create(nome=f'ZZ {loja.name[-1]} {st}', filial=loja, motivo='PEDIDO_DEMISSAO', tipo_aviso='DISPENSADO',
                                     data_desligamento=hoje, salario='1999.99', valor_liquido='100', status=st, cpf='99988877766')
                Documento.objects.create(rescisao=x, tipo='TRCT', enviado_por=pessoas['dp'], nome_original=f'zz{x.pk}.pdf', arquivo=arq(f'zz{x.pk}.pdf', f'DOC{x.pk}'.encode()))
                outras[x.pk] = x
        links = {d['id']: d['url'] for x in outras for d in app['chefe'].get(f'{M}/{x}/').json()['documentos']}
        t('SUPERADMIN recebe um link por documento', len(links) == len(outras), len(links))
        from api_mobile.arquivos import _SAL
        from django.core import signing
        for k in pessoas:
            do_app = {x: app[k].get(f'{M}/{x}/').status_code == 200 for x in outras}
            da_web = {x: web[k].get(f'/rescisoes/{x}/').status_code == 200 for x in outras}
            t(f'{k}: vê no app as mesmas {sum(da_web.values())} rescisões da web', do_app == da_web,
              [outras[x].nome for x in outras if do_app[x] != da_web[x]])
            # O link assinado emitido para esta pessoa, documento por documento (mesmo os que ela nem deveria ter).
            por_link, por_web = {}, {}
            for d in Documento.objects.filter(rescisao__in=outras):
                ass = signing.dumps({'u': pessoas[k].pk, 't': 'rescisoes_documento', 'i': f'{d.rescisao_id}:{d.pk}'}, salt=_SAL, compress=True)
                por_link[d.pk] = Client().get(f'{BASE}/arquivo/{ass}/').status_code
                por_web[d.pk] = web[k].get(f'/rescisoes/{d.rescisao_id}/documento/{d.pk}/').status_code
            # Sem papel, a web responde 404 — e o link também.
            t(f'{k}: abre pelo link os mesmos {list(por_web.values()).count(200)} documentos da web', por_link == por_web,
              [(d, por_link[d], por_web[d]) for d in por_web if por_link[d] != por_web[d]])
        alheio = next(d for d in Documento.objects.filter(rescisao__in=outras) if d.rescisao_id != pk)
        ass = signing.dumps({'u': pessoas['chefe'].pk, 't': 'rescisoes_documento', 'i': f'{pk}:{alheio.pk}'}, salt=_SAL, compress=True)
        t('documento de uma rescisão pedido por outra: 404', Client().get(f'{BASE}/arquivo/{ass}/').status_code == 404)

        def cartoes(k, **q):
            return [c for e in app[k].get(f'{M}/', {'q': 'ZZ', **q}).json()['etapas'] for c in e['itens']]
        t('painel do gestor: só a loja dele', cartoes('gestor_a') and {c['filial'] for c in cartoes('gestor_a')} == {loja_a.name})
        t('painel do Contas a Pagar: só do pagamento em diante', {c['status'] for c in cartoes('contas')} <= {'PAGAMENTO', 'FINALIZACAO', 'ENCERRADA'}
          and any(c['status'] == 'PAGAMENTO' for c in cartoes('contas')))
        pag = next(x for x in outras.values() if x.status == R.PAGAMENTO and x.filial_id == loja_a.pk)
        r_contas = app['contas'].get(f'{M}/{pag.pk}/')
        t('Contas a Pagar não recebe o salário; DP e gestor recebem', 'salario' not in r_contas.json()['dados'] and '1999.99' not in r_contas.content.decode()
          and all(app[k].get(f'{M}/{pag.pk}/').json()['dados']['salario'] == 1999.99 for k in ('dp', 'gestor_a', 'chefe')))
        j = app['contas'].get(f'{M}/').json()
        t('o que vem por aí: só número e total, sem nome', set(j['a_caminho']) == {'n', 'total', 'proximo'} and j['a_caminho']['n'] >= 2, j['a_caminho'])
        t('gestor não recebe a fila de desligamentos do Acess', app['gestor_a'].get(f'{M}/').json()['desligamentos_acess'] == [])
        t('filtro de filial do gestor só tem as lojas dele', [f['id'] for f in app['gestor_a'].get(f'{M}/').json()['filiais']] == [loja_a.pk])

        print('== PAINEL E FILTROS ==')
        lista = app['dp'].get(f'{M}/', {'modo': 'lista', 'q': 'ZZ', 'status': 'CANCELADA'}).json()['rescisoes']
        t('histórico por etapa', len(lista) == 2 and all(c['status'] == 'CANCELADA' for c in lista))
        t('busca por CPF', len([c for c in cartoes('dp', q='999888777')]) >= 10)
        t('filtro de filial', {c['filial'] for c in cartoes('dp', filial=loja_b.pk)} == {loja_b.name})
        R.objects.filter(pk=pag.pk).update(data_desligamento=hoje - timedelta(days=30))
        venc = cartoes('dp', situacao='vencido')
        t('filtro de prazo vencido', pag.pk in [c['id'] for c in venc] and all(c['pior'] == 'vencido' for c in venc))

        print('== ETAPAS ==')

        def agir(k, alvo=None, **dados):
            return app[k].post(f'{M}/{alvo or pk}/acao/', dados, **JSON)
        r = agir('dp', acao='enviar')
        t('não envia com pendência (aviso assinado e CNPJ)', r.status_code == 400 and 'Falta' in r.json()['erro'] and R.objects.get(pk=pk).status == 'RASCUNHO', r.content[:300])
        j = app['dp'].get(f'{M}/{pk}/editar/').json()
        t('editar traz o que está gravado', j['inicial']['salario'] == '2345.67' and j['inicial']['colaborador'] == str(colab.pk), j['inicial'])
        t('gestor não edita nem anexa', app['gestor_a'].get(f'{M}/{pk}/editar/').status_code == 404
          and agir('gestor_a', acao='anexar', tipo='AVISO').status_code == 400)
        r = app['dp'].post(f'{M}/{pk}/editar/', {**corpo, 'cnpj_filial': '11.111.111/0001-11', 'salario': '3.000,00'}, **JSON)
        t('editada', r.status_code == 200 and str(R.objects.get(pk=pk).salario) == '3000.00', r.content[:200])
        r = app['dp'].post(f'{M}/{pk}/acao/', {'acao': 'anexar', 'tipo': 'AVISO', 'arquivo': arq('aviso.pdf')})
        t('documento anexado', r.status_code == 200 and len(r.json()['rescisao']['documentos']) == 2, r.content[:300])
        errado = app['dp'].post(f'{M}/{pk}/acao/', {'acao': 'anexar', 'tipo': 'OUTRO', 'arquivo': arq('engano.pdf')}).json()['rescisao']['documentos'][-1]
        r = agir('dp', acao='remover_doc', documento=errado['id'])
        t('documento tirado (some da ficha, fica no histórico)', len(r.json()['rescisao']['documentos']) == 2
          and Documento.objects.get(pk=errado['id']).removido)
        AVISOS.clear()
        r = agir('dp', acao='enviar')
        t('enviada; avisa os gestores da alçada, não o Contas a Pagar', r.json()['rescisao']['status'] == 'APROVACAO'
          and {pessoas['gestor_a'].pk, pessoas['gestor_todas'].pk} <= AVISOS[0][0] and pessoas['contas'].pk not in AVISOS[0][0], AVISOS)
        t('contas a pagar ainda não vê nem age', agir('contas', acao='pagar').status_code == 404)
        fora_da_alcada = next(x for x in outras.values() if x.status == R.APROVACAO and x.filial_id == loja_b.pk)
        t('gestor não age em loja fora da alçada: 404', agir('gestor_a', fora_da_alcada.pk, acao='aprovar').status_code == 404
          and R.objects.get(pk=fora_da_alcada.pk).status == 'APROVACAO')
        t('DP não aprova', agir('dp', acao='aprovar').status_code == 400)
        t('devolver exige o motivo', agir('gestor_a', acao='devolver', motivo='x').status_code == 400)
        r = agir('gestor_a', acao='devolver', motivo='ZZ conferir o saldo')
        t('devolvida com o motivo', r.json()['rescisao']['status'] == 'DEVOLVIDA' and r.json()['rescisao']['devolucao'] == 'ZZ conferir o saldo')
        agir('dp', acao='enviar')
        r = agir('gestor_a', acao='aprovar')
        t('aprovada: vai para o Contas a Pagar', r.status_code == 200 and r.json()['rescisao']['status'] == 'PAGAMENTO', r.content[:200])
        r = app['contas'].get(f'{M}/{pk}/')
        t('Contas a Pagar agora vê, e a edição não conta o salário', r.status_code == 200 and '3000' not in r.content.decode()
          and '2345' not in r.content.decode() and any('***' in e['texto'] for e in r.json()['eventos']), r.content[:200])
        t('gestor não paga', agir('gestor_a', acao='pagar', pago_em=hoje.isoformat()).status_code == 400)
        t('sem comprovante não paga', agir('contas', acao='pagar', pago_em=hoje.isoformat()).status_code == 400)
        r = agir('contas', pag.pk, acao='devolver', motivo='ZZ dados bancários errados')
        t('Contas a Pagar devolve e deixa de ver (rescisao nula, sem erro)', r.status_code == 200 and r.json()['rescisao'] is None
          and app['contas'].get(f'{M}/{pag.pk}/').status_code == 404, r.content[:200])
        r = app['contas'].post(f'{M}/{pk}/acao/', {'acao': 'pagar', 'pago_em': hoje.isoformat(), 'valor_pago': '5.432,10', 'comprovante': arq('pix.pdf')})
        t('paga com o comprovante', r.status_code == 200 and r.json()['rescisao']['status'] == 'FINALIZACAO'
          and r.json()['rescisao']['dados']['valor_pago'] == 5432.1, r.content[:200])
        comprovante = next(d for d in r.json()['rescisao']['documentos'] if d['tipo'] == 'COMPROVANTE')
        t('o comprovante não pode ser tirado', agir('dp', acao='remover_doc', documento=comprovante['id']).status_code == 400)
        t('não encerra sem os documentos finais', agir('dp', acao='encerrar').status_code == 400)
        for tipo in ('TRCT_ASSINADO', 'ESOCIAL', 'FGTS'):
            app['dp'].post(f'{M}/{pk}/acao/', {'acao': 'anexar', 'tipo': tipo, 'arquivo': arq(f'{tipo}.pdf')})
        r = agir('dp', acao='encerrar')
        t('encerrada', r.status_code == 200 and r.json()['rescisao']['status'] == 'ENCERRADA' and not r.json()['rescisao']['pode']['anexar'], r.content[:200])
        t('só o SUPERADMIN reabre', agir('dp', acao='reabrir', motivo='ZZ').status_code == 400
          and agir('chefe', acao='reabrir', motivo='ZZ').json()['rescisao']['status'] == 'FINALIZACAO')
        r = agir('gestor_a', acao='comentar', texto='ZZ comentário')
        t('comentário na linha do tempo', r.json()['rescisao']['eventos'][0]['texto'] == 'ZZ comentário')
        rasc = next(x for x in outras.values() if x.status == R.RASCUNHO and x.filial_id == loja_b.pk)
        t('cancelar: DP, com motivo', agir('dp', rasc.pk, acao='cancelar', motivo='').status_code == 400
          and agir('dp', rasc.pk, acao='cancelar', motivo='ZZ desistiu').json()['rescisao']['status'] == 'CANCELADA')
        print('== OS BOTÕES SÃO OS DA WEB ==')
        pagina = web['dp'].get(f'/rescisoes/{pk}/')
        t('a web respondeu a ficha mesmo (não um bloqueio)', f'#{pk} · ' in pagina.content.decode() and 'Linha do tempo' in pagina.content.decode(),
          (pagina.status_code, pagina.headers.get('Location'), pagina.content.decode()[:1500]))
        for k in ('chefe', 'dp', 'gestor_a', 'contas'):
            diferentes = []
            for x in outras:
                r_app = app[k].get(f'{M}/{x}/')
                if r_app.status_code != 200:
                    continue
                html = web[k].get(f'/rescisoes/{x}/').content.decode()
                na_web = {a: f'name="acao" value="{a}"' in html for a in
                          ('enviar', 'aprovar', 'devolver', 'pagar', 'encerrar', 'cancelar', 'reabrir', 'anexar')}
                na_web['editar'] = f'/rescisoes/{x}/editar/' in html
                pode = r_app.json()['pode']
                if {a: pode[a] for a in na_web} != na_web:
                    diferentes.append((outras[x].nome, na_web, pode))
            t(f'{k}: mesmas ações da tela da web em cada etapa', not diferentes, diferentes[:1])

        print('== DESLIGAMENTO DO ACESS ==')
        c = Colaborador.objects.create(nome='ZZ Joao', user=colab, loja_vinculo=loja_b)
        ped = PedidoDesligamento.objects.create(colaborador=c, tipo=PedidoDesligamento.DESLIGAMENTO, status=PedidoDesligamento.AGENDADO,
                                                saida_empresa=hoje + timedelta(days=5), execucao_sugerida=hoje + timedelta(days=5), solicitante=pessoas['dp'])
        fila = app['dp'].get(f'{M}/').json()['desligamentos_acess']
        t('aparece para o DP', ped.pk in [x['id'] for x in fila])
        ini = app['dp'].get(f'{M}/nova/', {'pedido': ped.pk}).json()['inicial']
        t('abre o formulário preenchido, com a loja do Acess', ini['filial'] == str(loja_b.pk) and ini['pedido_acess'] == str(ped.pk)
          and ini['colaborador'] == str(colab.pk), ini)

        print('== PRAZOS E ACESSOS ==')
        t('só o SUPERADMIN', all(app[k].get(f'{M}/configuracoes/').status_code == 404 and app[k].post(
            f'{M}/configuracoes/', {'o_que': 'acesso', 'user': pessoas['fora'].pk, 'papel': 'DP'}, **JSON).status_code == 404
            for k in ('dp', 'gestor_a', 'contas')) and not AcessoRescisoes.objects.filter(user=pessoas['fora']).exists())
        r = app['chefe'].post(f'{M}/configuracoes/', {'o_que': 'prazos', 'dias_envio_dp': 4, 'antecedencia_contas_pagar': 2, 'dias_alerta': 3,
                                                     'aprovacoes_necessarias': 2, 'antecipar_dia_util': False, 'docs_envio': ['TRCT', 'ASO'],
                                                     'docs_encerramento': []}, **JSON)
        j = app['chefe'].get(f'{M}/configuracoes/').json()
        t('prazos salvos', r.status_code == 200 and j['prazos'] == {'dias_envio_dp': 4, 'antecedencia_contas_pagar': 2, 'dias_alerta': 3,
                                                                    'aprovacoes_necessarias': 2, 'antecipar_dia_util': False}
          and j['docs_envio'] == ['TRCT', 'ASO'] and j['docs_encerramento'] == [], j['prazos'])
        app['chefe'].post(f'{M}/configuracoes/', {'o_que': 'acesso', 'user': pessoas['fora'].pk, 'papel': 'GESTOR', 'lojas': [loja_b.pk]}, **JSON)
        t('gestor liberado só na loja escolhida', app['fora'].get(f'{M}/{fora_da_alcada.pk}/').status_code == 200
          and app['fora'].get(f'{M}/{pk}/').status_code == 404)
        url = app['fora'].get(f'{M}/{fora_da_alcada.pk}/').json()['documentos'][0]['url']
        t('link dele abre', Client().get(url).status_code == 200)
        app['chefe'].post(f'{M}/configuracoes/', {'o_que': 'remover', 'acesso': pessoas['fora'].acesso_rescisoes.pk}, **JSON)
        t('acesso tirado: módulo fechado e o link já emitido não abre', app['fora'].get(f'{M}/').status_code == 403
          and Client().get(url).status_code == 404)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
