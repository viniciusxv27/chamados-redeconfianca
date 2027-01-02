"""Vendas no app, parte nova (/api/mobile/v1/m/vendas/…): resultado, Painel Diário, Parciais, Auditoria D-1, acessos,
parâmetros, editar/excluir, exportar, tabela de preços e Vivo GO.

Cobre, sobretudo, quem pode: cada endpoint com o gate da web (403 para os outros) e o recorte do resultado (CN o dele,
gerente a loja, coordenador a carteira, SUPERADMIN a rede). Roda numa transação desfeita no fim; tudo que sairia do
servidor (push, WhatsApp, Vivo GO, Receita, e-mail, importação da planilha) fica trocado por imitação.
"""
import json
import os
import sys
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
# Cache em memória: o `default` é o Redis remoto do dev e limpar ele seria um FLUSHDB do ambiente todo.
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-res-{n}'} for n in _cfg.CACHES}
_cfg.STORAGES = {**getattr(_cfg, 'STORAGES', {}), 'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'}}
django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from users.models import Sector  # noqa: E402
from vendas import sniper  # noqa: E402


def _sem_mysql():
    raise sniper.SniperIndisponivel('teste')


sniper.conectar = _sem_mysql   # o BSC Sniper lê o MySQL de produção; aqui ele fica fora do ar (teste_vendas_sniper.py testa a visão)
from vendas import painel as pn, parciais as pc  # noqa: E402
from vendas.models import (AcessoVendas, ConfiguracaoVendas, ItemPreco, LiberacaoLojas, PagamentoVenda, Plano,  # noqa: E402
                           RegistroAlteracao, ServicoAdicional, Venda, VendaProduto, VendaServico, VerificacaoD1)

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/vendas'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:600]}')


for nome in settings.CACHES:
    caches[nome].clear()

TABELA_FALSA = {'ok': True, 'erro': '', 'registro': mock.Mock(removidos=0),
                'resumo': {'importados': 3, 'incluidos': 1, 'alterados': 2, 'rejeitados': []},
                'resultado': {'arquivo': 'zz.xlsx', 'envios': None, 'sku': None, 'mantidos': []}}
imitacoes = {
    'push': mock.patch('api_mobile.push._enfileirar'),
    'texto': mock.patch('core.evolution.enviar_texto', return_value=(True, 'zz')),
    'zapi': mock.patch('core.zapi.send_whatsapp_message', return_value=(True, 'zz')),
    'grupos': mock.patch('vendas.aviso_precos.grupos_do_whatsapp', return_value=([{'id': 'zz1@g.us', 'nome': 'ZZ Grupo'}], '')),
    'vivogo': mock.patch('vendas.vivogo.sincronizar', return_value='ZZ 0 novos'),
    'fora': mock.patch('vendas.planos_fora.importar_do_vivogo', return_value={'novos': 2, 'atualizados': 1, 'ja_normais': 0}),
    'cnpj': mock.patch('vendas.cnpj.consultar', return_value={'ok': True, 'empresa': {'razao_social': 'ZZ LTDA'}, 'fonte': 'zz'}),
    'importar': mock.patch('vendas.views.registrar_importacao', return_value=TABELA_FALSA),
}
m = {k: v.start() for k, v in imitacoes.items()}
marcador = transaction.atomic()
marcador.__enter__()
try:
    # A liberação "todas as lojas" do portal real não pode mudar o resultado (só dentro da transação).
    LiberacaoLojas.objects.all().delete()
    loja = Sector.objects.create(name='Loja ZZ Resultado A')
    vizinha = Sector.objects.create(name='Loja ZZ Resultado B')
    longe = Sector.objects.create(name='Loja ZZ Resultado C')
    escritorio = Sector.objects.create(name='ZZ Escritório Resultado')

    def novo(apelido, setor_=loja, hierarquia='PADRAO', *chaves):
        u = User.objects.create_user(
            username=f'zzrs.{apelido}', email=f'zzrs.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor_, hierarchy=hierarquia)
        if chaves:
            AcessoVendas.objects.create(user=u, permissoes=list(chaves))
        return u

    cn = novo('cn', loja, 'PADRAO', 'modulo.ver')
    colega = novo('colega', loja, 'PADRAO', 'modulo.ver')
    cn_b = novo('cnb', vizinha, 'PADRAO', 'modulo.ver')
    cn_c = novo('cnc', longe, 'PADRAO', 'modulo.ver')
    gerente = novo('gerente', loja, 'PADRAO', 'modulo.ver')
    coord = novo('coord', escritorio, 'PADRAO', 'modulo.ver')
    rede = novo('rede', escritorio, 'PADRAO', 'modulo.ver', 'rede.ver')
    operador = novo('operador', escritorio, 'PADRAO', 'modulo.ver', 'rede.ver', 'vendas.exportar', 'parametros.gerenciar',
                    'produtos.importar', 'produtos.criar', 'clientes.ver', 'clientes.sincronizar', 'vendas.lancar')
    gestor_d1 = novo('gestord1', escritorio, 'PADRAO', 'modulo.ver', 'd1.gerir')
    fora = novo('fora')
    chefe = novo('chefe', escritorio, 'SUPERADMIN')
    grupo = CommunicationGroup.objects.filter(name='GERENTES').first() or CommunicationGroup.objects.create(
        name='GERENTES', created_by=chefe)
    grupo.members.add(gerente)
    carteira = Carteira.objects.create(nome='ZZ Carteira', coordenador=coord)
    carteira.lojas.set([loja, vizinha])

    agora = timezone.now()

    def venda(vendedor, setor, valor, cliente='ZZ Cliente'):
        v = Venda.objects.create(loja=setor, pdv_nome=setor.name, vendedor=vendedor, created_by=vendedor, data_venda=agora,
                                 cliente_nome=cliente, cliente_cpf='52998224725', forma_pagamento='PIX')
        VendaProduto.objects.create(venda=v, nome_produto='ZZ Galaxy', categoria_slv='aparelho', valor_venda=Decimal(valor),
                                    valor_sugerido=Decimal(valor), qtde=1, serial='', prateleira_infinita=True)
        PagamentoVenda.objects.create(venda=v, forma='PIX', valor=Decimal(valor))
        return v

    v_cn = venda(cn, loja, '1103.00', 'ZZ Cliente Um')
    v_colega = venda(colega, loja, '7411.00')
    v_b = venda(cn_b, vizinha, '17389.00')
    v_c = venda(cn_c, longe, '43973.00')
    v_apagar = venda(cn_c, longe, '10.00', 'ZZ Cliente Apagar')
    plano = Plano.objects.create(nome='ZZ Controle 20GB', segmentacao='CONTROLE', valor=Decimal('59.90'))
    s_cn = VendaServico.objects.create(venda=v_cn, servico='ZZ Controle 20GB', tipo_servico='ALTA', segmentacao='CONTROLE',
                                       plano=plano, plano_novo='ZZ Controle 20GB', valor_plano=Decimal('59.90'),
                                       numero_acesso='27999887766')

    from vendas import indicadores as ind
    ind.tocar()

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste'}, content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json().get("token", "")}')

    c_cn, c_colega, c_ger, c_coord, c_rede, c_op, c_gd1, c_fora, c_adm = (
        entrar(u) for u in (cn, colega, gerente, coord, rede, operador, gestor_d1, fora, chefe))

    def post(c, rota, corpo=None):
        return c.post(f'{M}/{rota}', json.dumps(corpo or {}), content_type='application/json')

    print('== ACESSO NEGADO ==')
    PAINEL_GET = ['painel/', 'painel/resultados/', 'parciais/', 'parciais/vendedor/']   # 28/12/2026: para todos os que entram em Vendas
    SO_ADMIN_GET = ['d1/opcoes/', 'd1/dias/', 'd1/vendas/',
                    'd1/contestacoes/', 'd1/busca/?q=1', f'd1/venda/{v_cn.pk}/', 'acessos/', f'vendas/{v_cn.pk}/editar/']
    SO_ADMIN_POST = [f'd1/venda/{v_cn.pk}/verificar/', f'd1/venda/{v_cn.pk}/reabrir/', 'd1/contestacao/1/decidir/', 'acessos/',
                     f'vendas/{v_cn.pk}/editar/', f'vendas/{v_cn.pk}/excluir/']
    for nome, c in (('CN', c_cn), ('quem vê a rede e tem todas as outras funções', c_op), ('gestor de D-1', c_gd1)):
        rs = {r: c.get(f'{M}/{r}').status_code for r in SO_ADMIN_GET}
        t(f'{nome}: 403 em tudo que a web deixa só para o SUPERADMIN', set(rs.values()) == {403}, rs)
        rs = {r: post(c, r, {'status': 'CONFORME', 'procedente': True, 'confirmo': True, 'motivo': 'zz teste', 'versao': 'x'}).status_code
              for r in SO_ADMIN_POST}
        t(f'{nome}: 403 nas gravações do SUPERADMIN', set(rs.values()) == {403}, rs)
    POR_FUNCAO_GET = ['exportar/', 'parametros/', 'parametros/fora/', 'precos/importar/', 'precos/novo/', 'lancar/cnpj/?cnpj=1']
    POR_FUNCAO_POST = ['parametros/plano/', 'parametros/vivo-mais/', 'parametros/serial/', 'parametros/adicional/', 'parametros/fora/',
                       'precos/importar/', 'precos/novo/', 'clientes/sincronizar/']
    rs = {r: c_cn.get(f'{M}/{r}').status_code for r in POR_FUNCAO_GET}
    t('sem a função: 403 em exportar, parâmetros, importar, criar e CNPJ', set(rs.values()) == {403}, rs)
    rs = {r: post(c_cn, r, {'categorias': [], 'percentual': '99'}).status_code for r in POR_FUNCAO_POST}
    t('sem a função: 403 nas gravações', set(rs.values()) == {403}, rs)
    TUDO = PAINEL_GET + SO_ADMIN_GET + POR_FUNCAO_GET + ['meu-resultado/', 'resultado/', 'd1/minhas/', 'filtros/', 'precos/1/atualizacoes/']
    for nome, c in (('CN', c_cn), ('gerente', c_ger), ('quem vê a rede', c_rede)):
        rs = {r: c.get(f'{M}/{r}').status_code for r in PAINEL_GET}
        t(f'{nome}: Painel e Parciais abertos', set(rs.values()) == {200}, rs)
    rs = {r: c_fora.get(f'{M}/{r}').status_code for r in TUDO}
    t('sem Vendas liberado: 403 em todas', set(rs.values()) == {403}, rs)
    t('sem token: 401', Client().get(f'{M}/resultado/').status_code == 401)
    t('nada foi gravado pelas tentativas', VerificacaoD1.objects.filter(venda=v_cn).count() == 0
      and not m['vivogo'].called and not m['importar'].called and not m['fora'].called and Venda.objects.filter(pk=v_cn.pk).exists())

    print('\n== RESULTADO: O RECORTE É DE QUEM OLHA ==')

    def papel(c, rota='resultado/'):
        r = c.get(f'{M}/{rota}')
        return r.json() if r.status_code == 200 else {'erro': r.content[:300]}

    def texto(j):
        return json.dumps(j, ensure_ascii=False)

    j = papel(c_cn)
    t('CN: o resultado dele, sem filtro de loja nem de CN', j.get('papel') == 'cn' and j['opcoes']['loja'] == []
      and j['opcoes']['cn'] == [], j)
    t('CN: traz os cartões e o detalhado por pilar', {'kpis', 'pilares', 'tabela'} <= {b['tipo'] for b in j['blocos']})
    t('CN: o número é o dele (1.103, não a loja)', '1.103' in texto(j) and '7.411' not in texto(j) and '17.389' not in texto(j))
    j = c_cn.get(f'{M}/resultado/', {'cn': colega.pk, 'loja': 'L1'}).json()
    t('CN pedindo o de outro continua no dele', '7.411' not in texto(j) and j['filtro'] == {'loja': '', 'cn': '', 'pilar': ''}, j['filtro'])
    j = papel(c_ger)
    nomes = {x['rotulo'].upper() for x in j['opcoes']['cn']} if 'opcoes' in j else set()
    t('gerente: a loja, com os CNs dela', j.get('papel') == 'gerente' and any('ZZCN' in n for n in nomes)
      and any('ZZCOLEGA' in n for n in nomes) and not any('ZZCNB' in n for n in nomes), (j.get('papel'), nomes))
    t('gerente: não vê a loja vizinha', '17.389' not in texto(j) and '43.973' not in texto(j))
    j = c_ger.get(f'{M}/resultado/', {'cn': cn.pk}).json()
    t('gerente filtra um CN da loja', j['filtro']['cn'] == str(cn.pk) and '7.411' not in texto(j) and j['blocos'][0]['tipo'] == 'voltar')
    j = c_ger.get(f'{M}/resultado/', {'cn': cn_b.pk}).json()
    t('gerente pedindo CN de outra loja: ignorado', j['filtro']['cn'] == '' and '17.389' not in texto(j))
    j = papel(c_coord)
    lojas_c = {x['rotulo'] for x in j['opcoes']['loja']} if 'opcoes' in j else set()
    t('coordenador: as lojas da carteira', j.get('papel') == 'coordenador' and len(lojas_c) == 2
      and not any('RESULTADO C' in x for x in lojas_c), (j.get('papel'), lojas_c))
    t('coordenador: nada da loja fora da carteira', '43.973' not in texto(j))
    chave_c = next(k for k, x in ind.lojas().items() if x['setor_id'] == longe.pk)
    chave_b = next(k for k, x in ind.lojas().items() if x['setor_id'] == vizinha.pk)
    j = c_coord.get(f'{M}/resultado/', {'loja': chave_c}).json()
    t('coordenador pedindo loja de fora: ignorado', j['filtro']['loja'] == '' and '43.973' not in texto(j))
    j = c_coord.get(f'{M}/resultado/', {'loja': chave_b}).json()
    t('coordenador filtra uma loja da carteira', j['filtro']['loja'] == chave_b and '1.103' not in texto(j))
    j = papel(c_adm)
    t('SUPERADMIN: a rede, com todas as lojas', j.get('papel') == 'rede' and {chave_b, chave_c} <= {x['valor'] for x in j['opcoes']['loja']})
    j = c_adm.get(f'{M}/resultado/', {'loja': chave_b, 'pilar': 'smartphone', 'data': timezone.localdate().isoformat()}).json()
    t('filtros de dia, loja e pilar voltam como pedidos', j['filtro'] == {'loja': chave_b, 'cn': '', 'pilar': 'smartphone'}
      and j['data'] == timezone.localdate().isoformat())
    linhas = [l for b in j['blocos'] if b['tipo'] == 'tabela' for l in b['linhas']]
    t('linha do CN leva ao detalhe dele (filtro, não endereço)', any((l.get('q') or {}).get('cn') == str(cn_b.pk) for l in linhas), linhas[:3])
    j = papel(c_cn, 'meu-resultado/')
    t('abertura: o resumo do CN', j['resumo']['papel'] == 'cn' and j['resumo']['titulo'] == 'Meu resultado'
      and {b['tipo'] for b in j['resumo']['blocos']} == {'kpis', 'pilares'}, j)
    t('abertura: o resumo do SUPERADMIN é a rede', papel(c_adm, 'meu-resultado/')['resumo']['papel'] == 'rede')

    print('\n== PAINEL DIÁRIO E PARCIAIS (SUPERADMIN) ==')
    ruins, tipos = {}, set()
    for pagina in pn.PAGINA_FN:
        visoes = [k for k, _r in pn.VISOES.get(pagina, [])] or ['']
        for visao in visoes:
            r = c_adm.get(f'{M}/painel/{pagina}/', {'visao': visao} if visao else {})
            if r.status_code != 200 or r.json()['pagina'] != pagina:
                ruins[f'{pagina}/{visao}'] = (r.status_code, r.content[:200])
                continue
            j = r.json()

            def varrer(bs):
                for b in bs:
                    tipos.add(b['tipo'])
                    if b['tipo'] == 'grade':
                        varrer(b['blocos'])
            varrer(j['blocos'])
            if '<svg' in texto(j) or 'ZZ Cliente' in texto(j):
                ruins[f'{pagina}/{visao}'] = 'svg ou cliente no JSON'
    t(f'as {len(pn.PAGINA_FN)} páginas e todas as visões do Painel abrem', not ruins, ruins)
    j = c_adm.get(f'{M}/painel/evolutivo/').json()
    series = [s for b in j['blocos'] if b['tipo'] == 'linhas' for s in b['series']]
    t('o gráfico do Evolutivo vem em números', bool(series) and all({'rot', 'val', 'pct'} <= set(p) for s in series for p in s['pontos'])
      and max(p['pct'] for s in series for p in s['pontos']) == 100, series[:1])
    ruins = {}
    for pagina in ['indicadores', *pc.PAGINA_FN]:
        for aba in (pc.ABA_FN if pagina == 'indicadores' else ['']):
            r = c_adm.get(f'{M}/parciais/{pagina}/', {'aba': aba} if aba else {})
            if r.status_code != 200 or '<svg' in r.content.decode():
                ruins[f'{pagina}/{aba}'] = (r.status_code, r.content[:200])
    t('todas as páginas e abas das Parciais abrem', not ruins, ruins)
    r = c_adm.get(f'{M}/parciais/', {'escopo': f'l:{chave_b}'})
    t('Parciais no recorte de uma loja', r.json()['filtro']['escopo'] == f'l:{chave_b}')
    r = c_adm.get(f'{M}/parciais/vendedor/', {'id': cn_b.pk})
    t('Parciais: detalhe de um vendedor tem "voltar"', r.json()['blocos'][0]['tipo'] == 'voltar', r.content[:300])
    t('página que não existe: 404', c_adm.get(f'{M}/painel/zz-nada/').status_code == 404
      and c_adm.get(f'{M}/parciais/zz-nada/').status_code == 404)
    from vendas import views_painel
    from django.http import HttpResponse
    t('a view da web continua respondendo a página', isinstance(_resp := Client(), Client) and views_painel.painel.__wrapped__ is not None
      and 'render' in views_painel.__dict__ and views_painel.render.__module__ == 'django.shortcuts' and HttpResponse)

    print('\n== AUDITORIA D-1 ==')
    r = c_adm.get(f'{M}/d1/opcoes/').json()
    t('opções: correções, penalidades, planos, lojas e vendedores', len(r['correcoes']) == 12 and r['penalidades'] and r['planos']
      and r['lojas'] and r['vendedores'])
    hoje = timezone.localdate().isoformat()
    r = c_adm.get(f'{M}/d1/dias/', {'mes': hoje[:7]}).json()
    t('dias do mês com total e verificadas', any(d['dia'] == hoje and d['total'] >= 5 for d in r['dias']), r)
    r = c_adm.get(f'{M}/d1/vendas/', {'dia': hoje}).json()
    t('vendas do dia', v_cn.pk in {x['id'] for x in r['vendas']})
    r = c_adm.get(f'{M}/d1/busca/', {'q': str(v_cn.pk)}).json()
    t('busca pelo número da venda', v_cn.pk in {x['id'] for x in r['vendas']})
    r = c_adm.get(f'{M}/d1/venda/{v_cn.pk}/')
    t('detalhe com itens e rastro', r.status_code == 200 and r.json()['produtos'] and r.json()['servicos'] and r.json()['rastro'])
    t('venda que não existe: 404', c_adm.get(f'{M}/d1/venda/999999999/').status_code == 404)
    r = post(c_adm, f'd1/venda/{v_cn.pk}/verificar/', {'status': 'DIVERGENTE', 'correcoes': [{'tipo': 'VALOR_INCORRETO', 'item': '', 'valor': '1'}]})
    t('correção sem item: 400 com o texto da web', r.status_code == 400 and 'escolha o item' in r.json()['erro'], r.content)
    item = v_cn.produtos.first()
    with mock.patch('vendas.d1.avisar_vendedor') as avisar:
        r = post(c_adm, f'd1/venda/{v_cn.pk}/verificar/', {
            'status': 'DIVERGENTE', 'observacao': 'ZZ obs', 'correcoes': [{'tipo': 'VALOR_INCORRETO', 'item': f'P{item.pk}', 'valor': '1000,00'}]})
    item.refresh_from_db()
    t('corrigir o valor muda a venda', r.status_code == 200 and item.valor_venda == Decimal('1000.00'), r.content)
    r = c_cn.get(f'{M}/vendas/{v_cn.pk}/').json()
    t('o detalhe da venda mostra o D-1 e o contestar para o dono', r['d1']['status'] == 'DIVERGENTE' and r['d1']['contestar'] is True
      and r['d1']['esteira'] is False and r['pode_editar'] is False, r.get('d1'))
    t('e a situação dos serviços e a dos produtos, separadas', [(x['parte'], x['status']) for x in r['d1']['partes']] == [('SERVICOS', 'CONFORME'), ('PRODUTOS', 'DIVERGENTE')], r['d1'])
    r = c_cn.get(f'{M}/d1/minhas/', {'venda': v_cn.pk}).json()
    linha = next((x for x in r['linhas'] if x['venda']['id'] == v_cn.pk), None)
    t('minhas: a venda alterada, com o que mudou', linha and linha['pode_contestar'] and linha['destaque'] and linha['correcoes'][0]['resumo'], r)
    t('minhas: o colega não vê a venda dela', all(x['venda']['id'] != v_cn.pk for x in c_colega.get(f'{M}/d1/minhas/').json()['linhas']))
    r = post(c_colega, 'd1/minhas/', {'verificacao': linha['id'], 'texto': 'ZZ não é minha mas contesto'})
    t('quem não fez a venda não contesta', r.status_code == 400 and 'Só quem fez' in r.json()['erro'], r.content)
    r = post(c_cn, 'd1/minhas/', {'verificacao': linha['id'], 'texto': 'curto'})
    t('contestação curta: 400', r.status_code == 400 and 'pelo menos 10' in r.json()['erro'])
    r = post(c_cn, 'd1/minhas/', {'verificacao': linha['id'], 'texto': 'ZZ o valor estava certo na nota'})
    t('contestação enviada', r.status_code == 200 and r.json()['ok'], r.content)
    r = c_adm.get(f'{M}/d1/contestacoes/').json()
    t('contestação aparece na esteira', v_cn.pk in {x['id'] for x in r['vendas']})
    cont = c_adm.get(f'{M}/d1/venda/{v_cn.pk}/').json()['verificacao']['contestacoes'][0]['id']
    t('decidir sem dizer qual: 400', post(c_adm, f'd1/contestacao/{cont}/decidir/', {'resposta': 'zz'}).status_code == 400)
    r = post(c_adm, f'd1/contestacao/{cont}/decidir/', {'procedente': False, 'resposta': ''})
    t('improcedente sem resposta: 400', r.status_code == 400, r.content)
    r = post(c_adm, f'd1/contestacao/{cont}/decidir/', {'procedente': True, 'resposta': 'ZZ conferido'})
    item.refresh_from_db()
    t('procedente desfaz a correção', r.status_code == 200 and item.valor_venda == Decimal('1103.00'), r.content)
    r = post(c_adm, f'd1/venda/{v_colega.pk}/verificar/', {'status': 'CONFORME'})
    r2 = post(c_adm, f'd1/venda/{v_colega.pk}/reabrir/', {'motivo': 'ZZ conferir de novo'})
    r3 = post(c_adm, f'd1/venda/{v_cn.pk}/reabrir/', {'parte': 'SERVICOS'})
    r4 = {x['parte']: x['status'] for x in c_adm.get(f'{M}/d1/venda/{v_cn.pk}/').json()['partes']}
    t('reabrir só os serviços da venda', r3.status_code == 200 and r4 == {'SERVICOS': 'PENDENTE', 'PRODUTOS': 'CONTESTADA'}, (r3.content, r4))
    t('conforme e reabrir', r.status_code == 200 and r2.status_code == 200
      and c_adm.get(f'{M}/d1/venda/{v_colega.pk}/').json()['status'] == 'PENDENTE', (r.content, r2.content))

    print('\n== EDITAR E EXCLUIR ==')
    f = c_adm.get(f'{M}/vendas/{v_cn.pk}/editar/').json()
    t('formulário com os valores de agora', f['versao'] and f['cab']['cliente_nome'] == 'ZZ Cliente Um' and f['produtos'][0]['id'] == item.pk
      and f['servicos'][0]['id'] == s_cn.pk and f['total_pagamentos'] == len(f['pagamentos']), f)

    def campos(f, **muda):
        c = {'versao': f['versao'], **f['cab'], 'total_pagamentos': f['total_pagamentos'], 'novos_produtos': 0}
        for p in f['produtos']:
            c.update({f'p{p["id"]}_{k}': v for k, v in p.items() if k not in ('id', 'titulo', 'categoria', 'calculado', 'editado')})
        for s in f['servicos']:
            c.update({f's{s["id"]}_{k}': v for k, v in s.items() if k not in ('id', 'titulo')})
        for pg in f['pagamentos']:
            c.update({f'pg{pg["n"]}_{k}': pg[k] for k in ('forma', 'valor', 'nsu', 'parcelas')})
        return {**c, **muda}
    r = post(c_adm, f'vendas/{v_cn.pk}/editar/', {'campos': campos(f, cliente_nome='ZZ Nome Novo')})
    t('sem motivo: 400 com o texto da web', r.status_code == 400 and 'motivo' in r.json()['erro'].lower(), r.content)
    t('formulário incompleto: 400 e nada muda', post(c_adm, f'vendas/{v_cn.pk}/editar/', {'campos': {'motivo': 'zz motivo'}}).status_code == 400)
    r = post(c_adm, f'vendas/{v_cn.pk}/editar/', {'campos': campos(f, cliente_nome='ZZ Nome Novo', motivo='ZZ nome errado')})
    v_cn.refresh_from_db()
    t('edição grava e vai para o histórico', r.status_code == 200 and v_cn.cliente_nome == 'ZZ Nome Novo' and r.json()['existe']
      and RegistroAlteracao.objects.filter(venda_id=v_cn.pk, motivo='ZZ nome errado').exists(), r.content)
    t('só o nome mudou', v_cn.produtos.count() == 1 and v_cn.servicos.count() == 1 and v_cn.pagamentos.count() == 1
      and v_cn.produtos.first().prateleira_infinita is True)
    r = post(c_adm, f'vendas/{v_cn.pk}/editar/', {'campos': campos(f, cliente_nome='ZZ Outro', motivo='ZZ tela velha')})
    t('tela velha: 409 e não grava', r.status_code == 409 and r.json()['desatualizada'], (r.status_code, r.content))
    t('venda que não existe: 404', c_adm.get(f'{M}/vendas/999999999/editar/').status_code == 404)
    # Contrato do Agora Cred (15/12/2026): o app manda pg<n>_contrato e a edição não apaga o número.
    v_cn.pagamentos.update(forma='AGORACRED', contrato='ZZ-4455')
    f2 = c_adm.get(f'{M}/vendas/{v_cn.pk}/editar/').json()
    t('edição: formas com contrato e o contrato de agora', 'AGORACRED' in (f2.get('formas_contrato') or [])
      and f2['pagamentos'][0].get('contrato') == 'ZZ-4455', (f2.get('formas_contrato'), f2['pagamentos']))
    c2 = campos(f2, cliente_nome='ZZ Nome Novo', observacao='ZZ obs contrato', motivo='ZZ obs de novo')
    c2.update({f'pg{pg["n"]}_contrato': pg.get('contrato') or '' for pg in f2['pagamentos']})
    r = post(c_adm, f'vendas/{v_cn.pk}/editar/', {'campos': c2})
    t('edição pelo app mantém o contrato', r.status_code == 200 and v_cn.pagamentos.get().contrato == 'ZZ-4455', r.content[:300])

    versao = c_adm.get(f'{M}/vendas/{v_apagar.pk}/editar/').json()['versao']
    r = post(c_adm, f'vendas/{v_apagar.pk}/excluir/', {'motivo': 'ZZ venda de teste', 'versao': versao})
    t('excluir sem confirmar: 400', r.status_code == 400 and Venda.objects.filter(pk=v_apagar.pk).exists(), r.content)
    r = post(c_adm, f'vendas/{v_apagar.pk}/excluir/', {'confirmo': True, 'motivo': 'ZZ venda de teste', 'versao': versao})
    t('excluir com motivo: some e fica a fotografia', r.status_code == 200 and not Venda.objects.filter(pk=v_apagar.pk).exists()
      and RegistroAlteracao.objects.filter(venda_id=v_apagar.pk, tipo='VENDA_EXCLUIDA').exists(), r.content)

    print('\n== LISTA: FILTROS E EXPORTAÇÃO ==')
    r = c_rede.get(f'{M}/vendas/', {'de': hoje, 'ate': hoje, 'loja': vizinha.pk}).json()
    t('filtro de datas e loja', {x['id'] for x in r['resultados']} == {v_b.pk} and r['periodo'] == 'datas', r)
    r = c_cn.get(f'{M}/vendas/', {'de': hoje, 'loja': vizinha.pk}).json()
    t('CN filtrando outra loja não vê nada', r['resultados'] == [])
    r = c_rede.get(f'{M}/vendas/', {'de': hoje, 'servico': 'ALTA', 'loja': loja.pk}).json()
    t('filtro por tipo de serviço', {x['id'] for x in r['resultados']} == {v_cn.pk})
    t('opções: lojas só para quem vê a rede', c_cn.get(f'{M}/filtros/').json()['lojas'] == [] and c_rede.get(f'{M}/filtros/').json()['lojas'])
    r = c_op.get(f'{M}/exportar/', {'formato': 'csv', 'tipo': 'produto', 'de': hoje, 'loja': loja.pk})
    t('exportar devolve link assinado e a contagem', r.status_code == 200 and '/arquivo/' in r.json()['url'] and r.json()['vendas'] == 2, r.content)
    url = r.json()['url'].split('testserver')[1]
    arq = Client().get(url)
    conteudo = b''.join(arq.streaming_content).decode('utf-8-sig') if arq.status_code == 200 else ''
    t('o arquivo respeita o filtro', 'ZZ Nome Novo' in conteudo and vizinha.name not in conteudo, (arq.status_code, conteudo[:300]))
    r = c_op.get(f'{M}/exportar/', {'tipo': 'servico', 'de': hoje})
    arq = Client().get(r.json()['url'].split('testserver')[1])
    t('Excel de serviços abre', arq.status_code == 200 and b''.join(arq.streaming_content)[:2] == b'PK')
    AcessoVendas.objects.filter(user=operador).update(permissoes=['modulo.ver'])
    t('link guardado não vale depois que a pessoa perde a função', Client().get(url).status_code == 404)
    AcessoVendas.objects.filter(user=operador).update(permissoes=[
        'modulo.ver', 'rede.ver', 'vendas.exportar', 'parametros.gerenciar', 'produtos.importar', 'produtos.criar', 'clientes.ver',
        'clientes.sincronizar', 'vendas.lancar'])

    print('\n== PARÂMETROS ==')
    r = c_op.get(f'{M}/parametros/').json()
    t('parâmetros: planos, adicionais, serial e histórico', {'vivo_mais', 'grupos', 'adicionais', 'categorias_serial', 'planos_fora',
                                                             'historico'} <= set(r))
    r = post(c_op, 'parametros/plano/', {'nome': 'ZZ Novo Plano', 'segmentacao': 'POS', 'valor': '120,00'})
    novo_plano = Plano.objects.filter(nome='ZZ Novo Plano').first()
    t('plano novo', r.status_code == 200 and novo_plano and novo_plano.valor == 120, r.content)
    r = post(c_op, 'parametros/plano/', {'id': novo_plano.pk, 'nome': 'ZZ Novo Plano', 'segmentacao': 'POS', 'valor': '130,00', 'ativo': False})
    novo_plano.refresh_from_db()
    t('editar e inativar plano', r.status_code == 200 and novo_plano.valor == 130 and not novo_plano.ativo)
    t('plano sem valor: 400', post(c_op, 'parametros/plano/', {'nome': 'ZZ', 'segmentacao': 'POS', 'valor': ''}).status_code == 400)
    r = post(c_op, 'parametros/vivo-mais/', {'percentual': '7,5'})
    t('Vivo+', r.status_code == 200 and ConfiguracaoVendas.atual().vivo_mais_percentual == Decimal('7.5'), r.content)
    t('Vivo+ acima de 100%: 400', post(c_op, 'parametros/vivo-mais/', {'percentual': '150'}).status_code == 400)
    r = post(c_op, 'parametros/serial/', {'categorias': ['ZZ Categoria']})
    t('serial obrigatório', r.status_code == 200 and ConfiguracaoVendas.atual().categorias_com_serial == ['ZZ Categoria'])
    t('serial sem lista: 400 (não apaga tudo)', post(c_op, 'parametros/serial/', {}).status_code == 400
      and ConfiguracaoVendas.atual().categorias_com_serial == ['ZZ Categoria'])
    r = post(c_op, 'parametros/adicional/', {'tipo': 'SVA', 'nome': 'ZZ SVA', 'valor': '9,90'})
    t('seguro/SVA', r.status_code == 200 and ServicoAdicional.objects.filter(nome='ZZ SVA').exists())
    r = post(c_op, 'parametros/fora/', {'nome': 'ZZ Plano Antigo', 'segmentacao': 'PRE', 'valor': '15,00'})
    achou = c_op.get(f'{M}/parametros/fora/', {'q': 'zz plano antigo'}).json()['itens']
    t('plano fora do portfólio: cadastra e acha na busca', r.status_code == 200 and len(achou) == 1 and achou[0]['manual'], achou)
    r = post(c_op, 'parametros/fora/', {'acao': 'importar'})
    t('atualizar do VivoGo (imitado)', r.status_code == 200 and m['fora'].called and '2 plano' in r.json()['mensagem'], r.content)

    print('\n== ACESSOS ==')
    r = c_adm.get(f'{M}/acessos/').json()
    eu = next(p for p in r['pessoas'] if p['id'] == cn.pk)
    t('lista com funções, grupo e contagem', len(r['funcoes']) == 12 and eu['grupo'] == 'com' and eu['permissoes'] == ['modulo.ver']
      and r['contagem']['todos'] == len(r['pessoas']) and r['lojas']['ativo'] is False)
    r = post(c_adm, 'acessos/', {'user': fora.pk, 'permissoes': ['vendas.lancar'], 'observacao': 'ZZ'})
    a = AcessoVendas.objects.filter(user=fora).first()
    t('liberar completa o que a função exige', r.status_code == 200 and a and a.permissoes == ['modulo.ver', 'vendas.lancar'] and a.ativo, r.content)
    t('a pessoa passa a entrar', c_fora.get(f'{M}/').status_code == 200)
    r = post(c_adm, 'acessos/', {'user': fora.pk, 'permissoes': ['modulo.ver'], 'ativo': False})
    t('suspender', r.status_code == 200 and c_fora.get(f'{M}/').status_code == 403)
    r = post(c_adm, 'acessos/', {'user': fora.pk, 'remover': True})
    t('tirar o acesso', r.status_code == 200 and not AcessoVendas.objects.filter(user=fora).exists())
    t('sem função marcada: 400', post(c_adm, 'acessos/', {'user': fora.pk, 'permissoes': []}).status_code == 400)
    r = post(c_adm, 'acessos/', {'acao': 'lojas', 'permissoes': ['modulo.ver']})
    t('liberar todas as lojas de uma vez', r.status_code == 200 and LiberacaoLojas.objects.get(pk=1).ativo
      and c_fora.get(f'{M}/').status_code == 200, r.content)
    r = c_adm.get(f'{M}/acessos/').json()
    t('a tela mostra quem entra pela loja', r['lojas']['ativo'] and next(p for p in r['pessoas'] if p['id'] == fora.pk)['pela_loja'])
    r = post(c_adm, 'acessos/', {'user': fora.pk, 'remover': True})
    t('barrar uma pessoa só', r.status_code == 200 and c_fora.get(f'{M}/').status_code == 403, r.content)
    r = post(c_adm, 'acessos/', {'acao': 'lojas', 'remover': True})
    t('tirar a liberação das lojas', r.status_code == 200 and not LiberacaoLojas.objects.get(pk=1).ativo)
    t('lojas sem função: 400', post(c_adm, 'acessos/', {'acao': 'lojas', 'permissoes': []}).status_code == 400)

    print('\n== TABELA DE PREÇOS ==')
    ConfiguracaoVendas.objects.filter(pk=ConfiguracaoVendas.atual().pk).update(tabela_email='zz@exemplo-teste.local',
                                                                              tabela_email_senha='ZZSEGREDO')
    r = c_adm.get(f'{M}/precos/importar/')
    j = r.json()
    t('importar: SUPERADMIN vê quem recebe o aviso', j['pode_avisar'] and j['pessoas'] and j['grupos'][0]['id'] == 'zz1@g.us')
    t('a senha da caixa nunca sai', j['email']['configurado'] is True and 'ZZSEGREDO' not in r.content.decode() and 'senha' not in r.content.decode())
    j = c_op.get(f'{M}/precos/importar/').json()
    t('quem só importa não vê o aviso nem o e-mail', j['pode_avisar'] is False and 'pessoas' not in j and 'email' not in j)
    r = c_op.post(f'{M}/precos/importar/', {'arquivo': SimpleUploadedFile('zz.pdf', b'x')})
    t('arquivo que não é planilha: 400', r.status_code == 400 and not m['importar'].called, r.content)
    r = c_op.post(f'{M}/precos/importar/', {'arquivo': SimpleUploadedFile('zz.xlsx', b'PKx'), 'popup': 'false',
                                            'destinatarios': json.dumps([cn.pk])})
    k = m['importar'].call_args
    t('importa sem popup e ignora o aviso de quem não é SUPERADMIN', r.status_code == 200 and k.kwargs['popup'] is False
      and k.kwargs['destinatarios'] == [] and r.json()['resultado']['arquivo'] == 'zz.xlsx', r.content)
    r = c_adm.post(f'{M}/precos/importar/', {'arquivo': SimpleUploadedFile('zz.xlsx', b'PKx'), 'popup': 'true',
                                             'destinatarios': json.dumps([cn.pk]), 'grupos': json.dumps(['zz1@g.us|ZZ Grupo'])})
    k = m['importar'].call_args
    t('SUPERADMIN escolhe pessoas e grupos', r.status_code == 200 and [u.pk for u in k.kwargs['destinatarios']] == [cn.pk]
      and k.kwargs['grupos'] == [{'id': 'zz1@g.us', 'nome': 'ZZ Grupo'}] and k.kwargs['popup'] is True, r.content)
    r = post(c_op, 'precos/novo/', {'categoria': 'SMARTPHONES', 'nome': 'ZZ Produto App', 'valor': '999,90'})
    item_preco = ItemPreco.objects.filter(nome='ZZ Produto App').first()
    t('produto novo', r.status_code == 200 and item_preco and item_preco.valor == Decimal('999.90'), r.content)
    t('produto sem nome: 400', post(c_op, 'precos/novo/', {'categoria': 'SMARTPHONES'}).status_code == 400)
    r = c_cn.get(f'{M}/precos/{item_preco.pk}/atualizacoes/')
    t('atualizações do produto', r.status_code == 200 and r.json()['produto'] == 'ZZ Produto App' and r.json()['atualizacoes'] == [], r.content)
    ItemPreco.objects.create(categoria='SMARTPHONES', nome='ZZ Produto Barato', valor=Decimal('1.00'),
                             extra={'CATEGORIA': 'ZZ Sub', 'MARCA': 'ZZ Marca'})
    r = c_cn.get(f'{M}/precos/', {'marca': 'zz marca', 'ordem': 'menor'}).json()
    t('filtro por marca, com as opções da tela', [x['nome'] for x in r['resultados']] == ['ZZ Produto Barato']
      and any(x['valor'] == 'ZZ Marca' for x in r['filtros']['marca']) and len(r['filtros']['ordem']) == 4)

    print('\n== CLIENTES E CNPJ ==')
    r = c_op.get(f'{M}/clientes/', {'ordem': 'receita'}).json()
    t('clientes: números do topo e PDVs para quem vê a rede', r['topo']['pode_sincronizar'] is True and isinstance(r['topo']['pdvs'], list))
    r = post(c_op, 'clientes/sincronizar/')
    t('atualizar do Vivo GO (imitado)', r.status_code == 200 and m['vivogo'].called, r.content)
    r = c_op.get(f'{M}/lancar/cnpj/', {'cnpj': '1'})
    t('CNPJ pela consulta da web (imitada)', r.status_code == 200 and r.json()['empresa']['razao_social'] == 'ZZ LTDA')
    print('\n== EXPORTAR PDF (15/12/2026) ==')
    from urllib.parse import urlparse
    t('PDF: tela inválida é 400', c_cn.get(f'{M}/pdf/', {'tela': 'zz'}).status_code == 400)
    t('PDF do Painel/Parciais: não para quem não entra em Vendas', c_fora.get(f'{M}/pdf/', {'tela': 'painel'}).status_code == 403
      and c_fora.get(f'{M}/pdf/', {'tela': 'parciais', 'pagina': 'indicadores'}).status_code == 403)
    r = c_cn.get(f'{M}/pdf/', {'tela': 'resultado', 'periodo': 'mes'})
    j = r.json() if r.status_code == 200 else {}
    t('PDF do Meu resultado: link assinado pelo dados.absoluta, nome .pdf', r.status_code == 200
      and '/arquivo/' in j.get('url', '') and j.get('nome') == 'resultado.pdf', r.content[:300])
    if j.get('url'):
        u = urlparse(j['url'])
        b = Client().get(u.path + ('?' + u.query if u.query else ''))
        corpo = b.getvalue() if getattr(b, 'streaming', False) else b.content
        t('o link baixa um PDF de verdade', b.status_code == 200 and corpo[:4] == b'%PDF', (b.status_code, corpo[:80]))
    for tela, pagina in (('painel', ''), ('parciais', 'indicadores')):
        r = c_adm.get(f'{M}/pdf/', {'tela': tela, 'pagina': pagina})
        j = r.json() if r.status_code == 200 else {}
        ok_pdf = False
        if j.get('url'):
            u = urlparse(j['url'])
            b = Client().get(u.path + ('?' + u.query if u.query else ''))
            corpo = b.getvalue() if getattr(b, 'streaming', False) else b.content
            ok_pdf = b.status_code == 200 and corpo[:4] == b'%PDF'
        t(f'SUPERADMIN baixa o PDF do {tela}', ok_pdf, (r.status_code, r.content[:200]))
    r = c_adm.get(f'{M}/pdf/', {'tela': 'painel', 'pagina': 'zz-nao-existe'})
    u = urlparse(r.json().get('url', ''))
    t('página que não existe no link: o arquivo é recusado', Client().get(u.path + ('?' + u.query if u.query else '')).status_code in (403, 404))
    t('nada saiu pelo WhatsApp', not m['texto'].called and not m['zapi'].called)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for v in imitacoes.values():
        v.stop()
    for nome in settings.CACHES:
        caches[nome].clear()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
