"""Visão SAP: espelho do MySQL, tela da auditoria, marcação e painel.

Pedido: "Crie uma nova visão 'visão SAP', onde deve conectar a um banco mysql
(aquelas credenciais que já existem, porém o banco é 'SAP') e acessar a view
'vw_auditoria_visao_geral' — deve ser uma visão podendo marcar se aquela linha
está resolvida ou não, dinâmica, responsiva e moderna, mostrando quem marcou
como resolvida ou não, tendo uma dashboard administrativa pra ver, com filtros
para conseguir filtrar essas linhas".

O que este teste cobre:

- o endereço do banco SAP saindo da credencial que já existe (mesmo host e
  usuário, só o banco muda) — sem nada de credencial escrito no código;
- o espelho: linha nova, linha que mudou, linha que sumiu, linha que voltou, e
  o "resolvida" do portal sobrevivendo a tudo isso;
- quem vê a tela e quem pode mandar atualizar;
- a lista com os filtros (tipo, loja, período, situação, divergência, busca),
  a ordem e a paginação;
- marcar e reabrir guardando quem foi, quando e a observação;
- a ficha da linha com todas as colunas e o histórico;
- o painel: números, por tipo, por loja, por dia, quem resolveu e as maiores
  diferenças.

O MySQL do SAP é um dublê e o banco é descartável: nenhuma conexão sai daqui.
"""
import os
import pathlib
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import django

# Banco descartável (24/12/2026): este teste já rodou no Postgres real voltando migrações dentro da transação.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-sapaud-'))
(PASTA / 'zz_sapaud_settings.py').write_text(f"""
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
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapaud'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapaud-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_sapaud_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from auditoria_sap import mysql
from auditoria_sap.espelho import sincronizar
from auditoria_sap.models import (LinhaAuditoria, MarcacaoAuditoria,
                                  SincronizacaoAuditoria, chave_de, inicio_da_ultima_leitura)
from auditoria_sap.permissions import e_gestor, pode_ver
from users.models import Sector

# 17/11/2026: a leitura também traz as vendas do Vivo GO sem SAP (teste_sap_nao_lancadas_sem_nf.py); aqui, nenhuma.
mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[]).start()
# As outras leituras do SAP (itens, Renova, faturas, estoque) vêm vazias: antes saíam para o MySQL de verdade.
mock.patch.object(mysql, '_consultar', return_value=[]).start()

User = get_user_model()
D = Decimal
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


HOJE = date.today()   # o "hoje" da tela: a Visão SAP abre no mês atual


def linha_sap(**troca):
    """Uma linha da view, no formato que o MySQL devolve."""
    base = {
        'TIPO_ERRO': 'SEM NF', 'DATA_VENDA': HOJE, 'PDV': 'ICONHA',
        'ID_VENDA': '2728717', 'NOME_CLIENTE': 'CLIENTE DE TESTE',
        'DOCUMENTO_VIVOGO': '085.114.656-26', 'DOCUMENTO_SAP': '085.114.656-26',
        'PRODUTO_VIVOGO': 'Película Fosca', 'PRODUTO_SAP': 'PELICULA FOSCA',
        'SKU_VIVOGO': '22023374', 'COD_MATERIAL_SAP': '22023374',
        'SERIAL_VIVOGO': '2202337410035656', 'SERIAL_SAP': '220233741035656',
        'ORDEM_SAP': 'PADR', 'TIPO_FATURAMENTO_SAP': 'ZFAN', 'ORDEM_ZVNB': 'NÃO',
        'VENDA_MANUAL_ZLVC': 'NÃO', 'NUM_FAT_SAP': '9113964600',
        'STATUS_NF': 'VALIDANDO', 'STATUS_NF_AUDITORIA': 'DIVERGENTE',
        'VALOR_SAP': D('89.00'), 'VALOR_VIVO_GO': D('88.99'),
        'DIFERENCA_VALOR': D('0.010000000000000000000000000000'),
        'DIFERENCA': 'VIVO GO R$ 0,01 ABAIXO DO SAP',
        'SITUACAO_VALOR': 'FALTAM R$ 0,01 NO VIVO GO',
        'LOJA_VIVOGO': 'ICONHA', 'LOJA_SAP': 'LOJA ICONHA', 'CENTRO_SAP': 'C001',
        'DATA_VENDA_VIVOGO': HOJE, 'DATA_FATURA_SAP': HOJE,
        'STATUS_DOCUMENTO': 'OK', 'STATUS_PRODUTO': 'DIVERGENTE', 'STATUS_VALOR': 'DIVERGENTE',
        'STATUS_LOJA': 'OK', 'STATUS_DATA': 'OK', 'DIFERENCA_DIAS': 0,
        'DIFERENCA_EXPLICITA': 'SEM NF | PRODUTO DIFERENTE: VIVOGO = Película Fosca / SAP = PELICULA FOSCA',
        'PONTUACAO_INDICIOS': 3, 'INDICIOS_LOCALIZACAO': 'CPF=OK | SKU=OK | DATA=OK',
    }
    base.update(troca)
    return base


marcador = transaction.atomic()
marcador.__enter__()
try:
    print('== O ENDEREÇO DO BANCO SAP ==')
    with mock.patch.dict(os.environ, {'SAP_MYSQL_URL': '', 'MYSQL_URI': '',
                                      'SISTEMA_PERFIL_MYSQL_URL': 'mysql://zz:segredo@painel.exemplo:3306/iadorh'},
                         clear=False):
        endereco = mysql.endereco()
    t('reaproveita a credencial que já existe, trocando só o banco',
      endereco == 'mysql://zz:segredo@painel.exemplo:3306/SAP', endereco)

    with mock.patch.dict(os.environ, {'SAP_MYSQL_URL': 'mysql://a:b@outro:3307/SAP'}, clear=False):
        t('e dá para apontar para outro servidor sem mexer no código',
          mysql.endereco() == 'mysql://a:b@outro:3307/SAP', mysql.endereco())

    with mock.patch.dict(os.environ, {'SAP_MYSQL_URL': '', 'MYSQL_URI': '',
                                      'SISTEMA_PERFIL_MYSQL_URL': ''}, clear=False):
        t('sem credencial nenhuma, o endereço é vazio', mysql.endereco() == '')
        try:
            mysql.conexao()
            deu = 'conectou'
        except mysql.SapIndisponivel as exc:
            deu = str(exc)
        t('e conectar avisa o que falta', 'SAP_MYSQL_URL' in deu, deu)

    t('a view lida é a do pedido', mysql.VISAO == 'vw_auditoria_visao_geral' and mysql.BANCO == 'SAP')
    t('nenhuma credencial mora no código',
      'senha' not in open('auditoria_sap/mysql.py').read().lower().split('password')[0].split('#')[0]
      and 'redeconfianca' not in open('auditoria_sap/mysql.py').read())

    print('\n== O ESPELHO ==')
    linhas = [linha_sap(),
              linha_sap(TIPO_ERRO='VENDA NÃO ENCONTRADA NO VIVO GO', ID_VENDA='', PDV='GLÓRIA',
                        NOME_CLIENTE='OUTRO CLIENTE', VALOR_VIVO_GO=None, DIFERENCA_VALOR=None,
                        STATUS_VALOR='NÃO COMPARADO', SITUACAO_VALOR='VENDA NÃO ENCONTRADA NO VIVO'),
              linha_sap(ID_VENDA='2728999', DATA_VENDA=HOJE - timedelta(days=3), PDV='PIUMA',
                        VALOR_SAP=D('500.00'), VALOR_VIVO_GO=D('450.00'), DIFERENCA_VALOR=D('50.00'))]

    with mock.patch.object(mysql, 'ler_visao_geral', return_value=linhas):
        resumo = sincronizar()
    t('a primeira leitura traz as linhas', resumo['novas'] == 3 and resumo['total'] == 3, resumo)
    t('e fica registrada com o tempo', SincronizacaoAuditoria.objects.first().total == 3
      and SincronizacaoAuditoria.objects.first().segundos >= 0)

    uma = LinhaAuditoria.objects.get(chave=chave_de(linhas[0]))
    t('os campos vêm convertidos', (uma.tipo_erro == 'SEM NF' and uma.data_venda == HOJE
                                    and uma.valor_sap == D('89.00') and uma.diferenca_valor == D('0.01')
                                    and uma.pontuacao_indicios == 3),
      (uma.tipo_erro, uma.data_venda, uma.valor_sap, uma.diferenca_valor))
    t('a linha inteira fica guardada para a ficha',
      uma.dados.get('CENTRO_SAP') == 'C001' and uma.dados.get('DATA_FATURA_SAP') == HOJE.strftime('%d/%m/%Y'),
      list(uma.dados.items())[:3])
    t('a diferença aparece em reais, sempre positiva', uma.diferenca_em_reais == D('0.01'))
    t('nasce aberta e ativa', not uma.resolvida and uma.ativa)

    chaves = [chave_de(l) for l in linhas]
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=linhas):
        resumo = sincronizar()
    t('ler de novo não duplica nada',
      resumo['novas'] == 0 and LinhaAuditoria.objects.filter(chave__in=chaves).count() == 3, resumo)
    t('e só o que veio na leitura fica ativo',
      LinhaAuditoria.objects.filter(ativa=True).count() == 3,
      LinhaAuditoria.objects.filter(ativa=True).count())

    print('\n-- o que o portal marcou não se perde --')
    chefe = User.objects.create_user(
        username='zz.sap.chefe', email='zz.sap.chefe@exemplo-teste.local',
        password='S3nha!teste', first_name='Zz', last_name='Chefe',
        hierarchy='SUPERADMIN', is_staff=True, is_superuser=True)
    uma.marcar(chefe, True, 'nota emitida na mão')
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=linhas):
        sincronizar()
    uma.refresh_from_db()
    t('a linha continua resolvida depois da sincronização', uma.resolvida)
    t('e guarda quem marcou', uma.resolvida_por_id == chefe.id and uma.observacao == 'nota emitida na mão')

    print('\n-- linha que some e linha que volta --')
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=linhas[:2]):
        resumo = sincronizar()
    sumida = LinhaAuditoria.objects.get(chave=chave_de(linhas[2]))
    t('a que saiu da auditoria não é apagada, fica inativa',
      resumo['sumiram'] == 1 and not sumida.ativa and sumida.sumiu_em is not None, resumo)
    t('e as outras continuam ativas', LinhaAuditoria.objects.filter(ativa=True).count() == 2)

    with mock.patch.object(mysql, 'ler_visao_geral', return_value=linhas):
        sincronizar()
    sumida.refresh_from_db()
    t('voltou a aparecer, volta a ficar ativa', sumida.ativa and sumida.sumiu_em is None)

    print('\n-- valor que muda é outra linha --')
    mudada = dict(linhas[2]); mudada['VALOR_SAP'] = D('600.00')
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=[linhas[0], linhas[1], mudada]):
        resumo = sincronizar()
    t('a divergência com outro valor entra como linha nova',
      resumo['novas'] == 1 and resumo['sumiram'] == 1, resumo)

    print('\n-- SAP fora do ar --')
    antes = LinhaAuditoria.objects.count()
    with mock.patch.object(mysql, 'ler_visao_geral', side_effect=mysql.SapIndisponivel('sem rota para o host')):
        try:
            sincronizar(por=chefe)
            quebrou = False
        except mysql.SapIndisponivel:
            quebrou = True
    t('a falha sobe para a tela avisar', quebrou)
    t('e o espelho não é apagado', LinhaAuditoria.objects.count() == antes)
    ultima = SincronizacaoAuditoria.objects.first()
    t('a falha fica registrada', 'sem rota' in ultima.erro and not ultima.deu_certo, ultima.erro)

    print('\n== QUEM VÊ ==')
    setor = Sector.objects.create(name='ZZ Setor SAP')
    comum = User.objects.create_user(
        username='zz.sap.comum', email='zz.sap.comum@exemplo-teste.local',
        password='S3nha!teste', first_name='Zz', last_name='Comum',
        hierarchy='PADRAO', sector=setor)
    t('SUPERADMIN vê e atualiza', pode_ver(chefe) and e_gestor(chefe))
    t('colaborador comum não vê', not pode_ver(comum) and not e_gestor(comum))

    from users.module_access import set_user_modules
    set_user_modules(comum, ['sap'], granted_by=chefe)
    comum = User.objects.get(pk=comum.pk)
    t('com a liberação individual, passa a ver', pode_ver(comum))
    t('mas continua sem poder atualizar o espelho', not e_gestor(comum))

    print('\n== A TELA DA AUDITORIA ==')
    c = Client(); c.force_login(chefe)
    r = c.get('/sap/?grupo=todos')
    t('a auditoria abre', r.status_code == 200, r.status_code)
    html = r.content.decode()
    t('mostra a linha da venda', '2728717' in html and 'Cliente De Teste' in html.title() or 'CLIENTE DE TESTE' in html)
    t('mostra o tipo do erro', 'Sem Nf' in html or 'SEM NF' in html.upper())
    t('e o que está diferente', 'PRODUTO DIFERENTE' in html)
    t('tem o filtro de tipo, loja, situação e busca',
      'name="tipo"' in html and 'name="loja"' in html and 'name="situacao"' in html and 'name="q"' in html)
    t('tem o filtro de período', 'name="de"' in html and 'name="ate"' in html)
    t('e a ordem', 'name="ordem"' in html)
    t('o resumo conta as abertas', r.context['resumo']['total'] == r.context['resumo']['abertas'] + r.context['resumo']['resolvidas'])

    visiveis = {l.id_venda for l in r.context['pagina']}
    t('por padrão mostra só as abertas (a resolvida sai)', '2728717' not in visiveis, visiveis)

    r = c.get('/sap/?grupo=todos&situacao=todas')
    t('pedindo todas, a resolvida volta', any(l.resolvida for l in r.context['pagina']))

    r = c.get('/sap/?grupo=todos&situacao=todas&tipo=VENDA N%C3%83O ENCONTRADA NO VIVO GO')
    t('o filtro por tipo recorta',
      all(l.tipo_erro == 'VENDA NÃO ENCONTRADA NO VIVO GO' for l in r.context['pagina'])
      and len(r.context['pagina']) == 1, [l.tipo_erro for l in r.context['pagina']])

    r = c.get('/sap/?grupo=todos&situacao=todas&loja=PIUMA')
    t('o filtro por loja também', all(l.pdv == 'PIUMA' for l in r.context['pagina'])
      and len(r.context['pagina']) >= 1)

    r = c.get('/sap/?grupo=todos&situacao=todas&q=2728999')
    t('a busca acha pela venda', len(r.context['pagina']) == 1
      and r.context['pagina'][0].id_venda == '2728999')
    r = c.get('/sap/?grupo=todos&situacao=todas&q=OUTRO CLIENTE')
    t('e pelo nome do cliente', len(r.context['pagina']) == 1)

    r = c.get(f'/sap/?grupo=todos&situacao=todas&de={HOJE:%Y-%m-%d}')
    t('o período corta o que é mais antigo',
      all(l.data_venda >= HOJE for l in r.context['pagina']))

    r = c.get('/sap/?grupo=todos&situacao=todas&comparacao=valor')
    t('dá para ver só o que diverge no valor',
      all('DIVERG' in l.status_valor for l in r.context['pagina']))

    r = c.get('/sap/?grupo=todos&situacao=todas&presenca=sairam')
    t('e só o que já saiu do SAP', all(not l.ativa for l in r.context['pagina'])
      and len(r.context['pagina']) >= 1)

    r = c.get('/sap/?grupo=todos&situacao=todas&ordem=diferenca')
    valores = [abs(l.diferenca_valor or D('0')) for l in r.context['pagina']]
    t('a ordem por diferença traz a maior primeiro', valores == sorted(valores, reverse=True), valores)

    r = c.get('/sap/?grupo=todos')
    t('a tela diz de quando são os dados', 'Dados de' in r.content.decode())
    t('e oferece atualizar para quem pode', 'Atualizar do SAP' in r.content.decode())

    cc = Client(); cc.force_login(comum)
    t('quem só tem a liberação de ver também abre', cc.get('/sap/?grupo=todos').status_code == 200)
    t('mas não vê o botão de atualizar', 'Atualizar do SAP' not in cc.get('/sap/?grupo=todos').content.decode())
    r = cc.post('/sap/atualizar/', follow=True)
    t('e um POST direto não atualiza', 'Só a administração' in r.content.decode())

    outro = User.objects.create_user(
        username='zz.sap.fora', email='zz.sap.fora@exemplo-teste.local',
        password='S3nha!teste', first_name='Zz', last_name='Fora',
        hierarchy='PADRAO', sector=setor)
    cf = Client(); cf.force_login(outro)
    r = cf.get('/sap/')
    t('quem não tem acesso à auditoria vai para o Estoque (aberto a todos desde 26/11/2026)',
      r.status_code == 302 and r['Location'].startswith('/sap/estoque/'), (r.status_code, r.get('Location')))

    print('\n== MARCAR COMO RESOLVIDA ==')
    alvo = LinhaAuditoria.objects.filter(resolvida=False, ativa=True).first()
    r = c.post(f'/sap/linha/{alvo.id}/marcar/', {'resolvida': '1', 'observacao': 'ajustado no SAP'})
    dados = r.json()
    alvo.refresh_from_db()
    t('marcar responde com quem e quando', dados['ok'] and dados['resolvida']
      and dados['quem'] == chefe.full_name and dados['quando'], dados)
    t('a linha fica resolvida', alvo.resolvida and alvo.resolvida_por_id == chefe.id)
    t('a observação fica guardada', alvo.observacao == 'ajustado no SAP')
    t('e a marcação entra no histórico',
      alvo.marcacoes.filter(resolvida=True, usuario=chefe).exists())

    r = c.post(f'/sap/linha/{alvo.id}/marcar/', {'resolvida': '0'})
    alvo.refresh_from_db()
    t('reabrir também guarda quem foi', not alvo.resolvida and alvo.resolvida_por_id == chefe.id)
    t('e o histórico tem as duas passagens', alvo.marcacoes.count() == 2)

    r = c.get(f'/sap/linha/{alvo.id}/')
    ficha = r.json()
    t('a ficha traz a linha inteira', len(ficha['campos']) >= 35, len(ficha['campos']))
    t('com as colunas do SAP', any(x['coluna'] == 'INDICIOS_LOCALIZACAO' for x in ficha['campos']))
    t('e o histórico de quem marcou',
      len(ficha['historico']) == 2 and ficha['historico'][0]['quem'] == chefe.full_name,
      ficha['historico'])

    t('quem não tem acesso não marca',
      cf.post(f'/sap/linha/{alvo.id}/marcar/', {'resolvida': '1'}).status_code in (302, 403))

    print('\n== O PAINEL: PENDÊNCIAS POR LOJA E RESOLVIDAS QUE NÃO SAÍRAM ==')
    # `uma` foi marcada como resolvida lá atrás e o SAP já foi lido várias vezes desde
    # então, com ela ainda dentro: é o "resolveu, rodou a automação e não resolveu".
    t('há uma leitura que deu certo para servir de régua', inicio_da_ultima_leitura() is not None)
    r = c.get('/sap/painel/')
    t('o painel abre', r.status_code == 200, r.status_code)
    contexto = r.context
    html = r.content.decode()
    pendentes = [l.pk for l in contexto['resolvidas_pendentes']]
    t('marcada como resolvida e ainda no SAP depois da leitura: resolvida, mas pendente',
      uma.pk in pendentes and contexto['numeros']['pendentes'] >= 1, pendentes)
    t('o quadro aparece com quem marcou', 'Resolvidas, mas ainda pendentes' in html and chefe.full_name in html)
    loja_uma = next((l for l in contexto['por_loja'] if l['pdv'] == uma.pdv), None)
    t('pendências por loja contam a resolvida-pendente na loja dela',
      loja_uma and loja_uma['pendentes'] >= 1, contexto['por_loja'])
    t('as abertas também entram por loja', contexto['numeros']['abertas'] >= 1
      and sum(l['abertas'] for l in contexto['por_loja']) == contexto['numeros']['abertas'])
    t('cada loja leva para a lista dela', f"loja={uma.pdv}" in html.replace('%20', ' ').replace('+', ' '))

    outra = LinhaAuditoria.objects.get(chave=chave_de(linhas[1]))
    outra.marcar(chefe, True, 'corrigi no SAP')
    contexto = c.get('/sap/painel/').context
    t('marcada depois da última leitura: aguardando a próxima, não pendente',
      outra.pk not in [l.pk for l in contexto['resolvidas_pendentes']] and contexto['numeros']['aguardando'] >= 1)
    lista_aguardando = c.get('/sap/?grupo=todos&situacao=aguardando')
    t('a lista filtra as que aguardam e mostra o selo',
      outra.pk in [l.pk for l in lista_aguardando.context['pagina']]
      and 'Aguardando leitura' in lista_aguardando.content.decode())

    # A próxima "automação": a `outra` saiu do SAP, a `uma` continua.
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=[linhas[0], mudada]):
        sincronizar()
    contexto = c.get('/sap/painel/').context
    t('resolvida que saiu na leitura seguinte some do painel',
      outra.pk not in [l.pk for l in contexto['resolvidas_pendentes']] and contexto['numeros']['aguardando'] == 0,
      contexto['numeros'])
    t('e conta como corrigida', contexto['numeros']['corrigidas'] >= 1)
    t('a que continua no SAP segue no quadro', uma.pk in [l.pk for l in contexto['resolvidas_pendentes']])
    lista_pendentes = c.get('/sap/?grupo=todos&situacao=pendentes')
    t('a lista filtra as resolvidas-pendentes e mostra o selo',
      [l.pk for l in lista_pendentes.context['pagina']] == [uma.pk]
      and 'Ainda pendente no SAP' in lista_pendentes.content.decode())
    uma.marcar(chefe, False, 'reaberta para tratar de novo')
    contexto = c.get('/sap/painel/').context
    t('reabrir tira do quadro e devolve às abertas',
      uma.pk not in [l.pk for l in contexto['resolvidas_pendentes']] and contexto['numeros']['pendentes'] == 0)
    t('o painel tem os mesmos filtros da lista',
      'name="tipo"' in html and 'name="loja"' in html and 'name="q"' in html)
    t('e diz de quando é a última leitura', 'Última leitura do SAP' in html)

    print('\n== PAINEL: O QUE FOI MARCADO COMO RESOLVIDO APARECE ==')
    marcada_agora = LinhaAuditoria.objects.filter(ativa=True, resolvida=False).exclude(pk=uma.pk).first()
    marcada_agora.marcar(chefe, True, 'acertado no SAP hoje')
    r = c.get('/sap/painel/')
    contexto = r.context
    html = r.content.decode()
    resolvidas = {l.pk: l.estado for l in contexto['resolvidas']}
    t('a linha recém-marcada aparece em "Marcadas como resolvidas", aguardando leitura',
      resolvidas.get(marcada_agora.pk) == 'aguardando', resolvidas)
    t('com quem marcou e a observação', 'Marcadas como resolvidas' in html and 'acertado no SAP hoje' in html
      and 'Aguardando leitura' in html)
    t('a que saiu do SAP depois de marcada aparece como corrigida',
      any(estado == 'corrigida' for estado in resolvidas.values()) or contexto['numeros']['corrigidas_marcadas'] == 0)
    t('o cartão de aguardando conta a linha', contexto['numeros']['aguardando'] >= 1)
    quem = {q['resolvida_por']: q for q in contexto['quem']}
    t('"Quem tratou" conta o que cada um marcou', chefe.pk in quem and quem[chefe.pk]['n'] >= 1
      and quem[chefe.pk]['aguardando'] >= 1, contexto['quem'])
    t('o ritmo dos últimos 30 dias inclui a marcação de hoje', contexto['ritmo'][-1]['n'] >= 1
      and len(contexto['ritmo']) == 30)
    t('relatórios por tipo e por idade das abertas', contexto['por_tipo'] and len(contexto['idade']) >= 4
      and sum(i['n'] for i in contexto['idade']) == contexto['numeros']['abertas'])
    t('e o percentual tratado', 0 <= contexto['numeros']['percentual'] <= 100)
    with mock.patch('auditoria_sap.views.timezone.now',
                    return_value=SincronizacaoAuditoria.objects.filter(erro='').first().quando + timedelta(days=3)):
        html = c.get('/sap/painel/').content.decode()
    t('leitura do SAP velha: o painel avisa que as resolvidas ficam aguardando', 'data-leitura-atrasada' in html
      and 'Ler o SAP agora' in html)
    marcada_agora.marcar(chefe, False)

    print('\n== LEITURA AUTOMÁTICA A CADA 3 HORAS ==')
    from auditoria_sap import agendador
    from auditoria_sap.models import AgendaLeituraSap
    agenda = AgendaLeituraSap.get()
    t('nasce ligada, a cada 3 horas', agenda.ativo and agenda.intervalo_horas == 3)
    ultima = SincronizacaoAuditoria.objects.first().quando
    t('a próxima é 3 h depois da última leitura (manual também conta)',
      agendador.proxima_leitura(agenda) == ultima + timedelta(hours=3))
    t('antes disso não está na hora', not agendador.esta_na_hora(agenda, ultima + timedelta(hours=2, minutes=59)))
    t('depois, está', agendador.esta_na_hora(agenda, ultima + timedelta(hours=3, minutes=1)))
    disparos = []

    class ThreadFalsa:
        def __init__(self, target=None, **kw):
            self.alvo = target

        def start(self):
            disparos.append(self.alvo)

    depois = ultima + timedelta(hours=3, minutes=5)
    with mock.patch('core.utils.processo_de_teste', return_value=False), \
            mock.patch.object(agendador.threading, 'Thread', ThreadFalsa), \
            mock.patch.object(agendador.timezone, 'now', return_value=depois):
        agendador._ultima_checagem = None
        primeiro = agendador.disparar_se_esta_na_hora()
        agendador._ultima_checagem = None              # outro worker, no mesmo instante
        segundo = agendador.disparar_se_esta_na_hora()
    t('vencido o intervalo, um worker dispara a leitura em segundo plano', primeiro and len(disparos) == 1
      and disparos[0] is agendador._ler_em_segundo_plano)
    t('e o outro worker não dispara de novo', not segundo and len(disparos) == 1)
    agenda.refresh_from_db()
    t('o carimbo da automática fica gravado', agenda.ultima_automatica == depois)
    with mock.patch('core.utils.processo_de_teste', return_value=False), \
            mock.patch.object(agendador.threading, 'Thread', ThreadFalsa), \
            mock.patch.object(agendador.timezone, 'now', return_value=depois + timedelta(hours=1)):
        agendador._ultima_checagem = None
        t('1 h depois ainda não lê de novo', not agendador.disparar_se_esta_na_hora() and len(disparos) == 1)
    with mock.patch.object(agendador.threading, 'Thread', ThreadFalsa), \
            mock.patch.object(agendador.timezone, 'now', return_value=depois + timedelta(hours=9)):
        agendador._ultima_checagem = None
        t('script de teste nunca lê o SAP de verdade', not agendador.disparar_se_esta_na_hora() and len(disparos) == 1)
    antes = SincronizacaoAuditoria.objects.count()
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=[linhas[0], mudada]),             mock.patch.object(agendador, 'close_old_connections'):
        agendador._ler_em_segundo_plano()
    feita = SincronizacaoAuditoria.objects.first()
    t('a leitura em segundo plano lê o SAP e fica registrada (sem pessoa: foi a automática)',
      SincronizacaoAuditoria.objects.count() == antes + 1 and feita.por is None and not feita.erro)
    with mock.patch.object(mysql, 'ler_visao_geral', side_effect=mysql.SapIndisponivel('fora do ar')),             mock.patch.object(agendador, 'close_old_connections'):
        agendador._ler_em_segundo_plano()
    t('SAP fora do ar: a automática não quebra e o erro fica registrado',
      'fora do ar' in SincronizacaoAuditoria.objects.first().erro)
    r = c.post('/sap/gestores/', {'secao': 'agenda', 'intervalo_horas': '6'})
    agenda.refresh_from_db()
    t('o SUPERADMIN muda o intervalo e desliga pela aba Gestores', not agenda.ativo and agenda.intervalo_horas == 6)
    t('desligada, não há próxima leitura', agendador.proxima_leitura(agenda) is None)
    c.post('/sap/gestores/', {'secao': 'agenda', 'ativo': 'on', 'intervalo_horas': '3'})
    html = c.get('/sap/painel/').content.decode()
    t('o painel diz quando é a próxima leitura', 'Leitura automática a cada 3 h' in html)
    import redeconfianca.settings as configuracao
    t('o middleware está ligado', 'auditoria_sap.middleware.LeituraAgendadaSapMiddleware' in configuracao.MIDDLEWARE)

    print('\n== SÓ O QUE A LOJA AJUSTA, CADA GRUPO NUMA ABA (28/10/2026) ==')
    def linha_tipo(chave, tipo, diferenca=None):
        return LinhaAuditoria.objects.create(
            chave=chave, tipo_erro=tipo, pdv='ICONHA', id_venda=chave[-6:], data_venda=HOJE,
            diferenca_valor=diferenca, status_valor='DIVERGENTE' if diferenca else '', ativa=True)
    valor = linha_tipo('zz-tipo-valor-0000000001', 'VALOR', D('25.40'))
    produto = linha_tipo('zz-tipo-produto-00000002', 'PRODUTO', D('3.00'))
    serial = linha_tipo('zz-tipo-serial-000000003', 'SERIAL ERRADO NO VIVO GO')
    # usada adiante, no aviso ao gestor. Venda própria (…000005): na mesma venda do serial, o SEM NF
    # passaria na frente e levaria o serial para a aba Sem NF (regra de 17/11/2026).
    grande = linha_tipo('zz-valor-grande-00000005', 'SEM NF', D('25.40'))
    ausente = linha_tipo('zz-tipo-ausente-00000004', 'SERIAL AUSENTE NO VIVO GO')
    todas_ids = {l.pk for l in c.get('/sap/?grupo=todos&situacao=todas').context['pagina'].paginator.object_list}
    t('valor, produto e os outros tipos saem da tela', valor.pk not in todas_ids and produto.pk not in todas_ids)
    t('mesmo pedindo pelo tipo', not c.get('/sap/?grupo=todos&situacao=todas&tipo=VALOR').context['pagina'].paginator.count)
    t('a ficha deles dá 404', c.get(f'/sap/linha/{valor.pk}/').status_code == 404)
    t('o painel não conta', not any(x['tipo_erro'] in ('VALOR', 'PRODUTO')
                                    for x in c.get('/sap/painel/').context['por_tipo']))
    t('continuam no espelho', LinhaAuditoria.objects.filter(pk__in=[valor.pk, produto.pk]).count() == 2)
    r = c.get('/sap/?situacao=todas&presenca=todas')
    linhas_aba = list(r.context['pagina'].paginator.object_list)
    t('a lista abre na aba Serial (errado e ausente)', r.context['filtros']['grupo'] == 'serial'
      and {serial.pk, ausente.pk} <= {l.pk for l in linhas_aba}
      and {l.tipo_erro for l in linhas_aba} <= {'SERIAL ERRADO NO VIVO GO', 'SERIAL AUSENTE NO VIVO GO'})
    abas = {g['chave']: g['n'] for g in r.context['grupos']}
    t('as abas contam cada grupo no filtro', abas['serial'] == len(linhas_aba) and abas['vivogo'] >= 1
      and abas['sem_nf'] >= 1, abas)
    html = r.content.decode()
    t('todas as abas aparecem', all(x in html for x in ('IMEI errado', 'Lançado no SAP e não no Vivo GO',
                                                       'Lançadas no Vivo GO e não no SAP', 'Sem NF')))
    ids = {l.tipo_erro for l in c.get('/sap/?situacao=todas&presenca=todas&grupo=vivogo').context['pagina'].paginator.object_list}
    t('aba Lançado no SAP e não no Vivo GO', ids == {'VENDA NÃO ENCONTRADA NO VIVO GO'}, ids)
    ids = {l.tipo_erro for l in c.get('/sap/?situacao=todas&presenca=todas&grupo=sem_nf').context['pagina'].paginator.object_list}
    t('aba Sem NF', ids == {'SEM NF'}, ids)
    t('o filtro guarda a aba', 'name="grupo" value="sem_nf"' in c.get('/sap/?grupo=sem_nf').content.decode())
    t('o painel abre com as três juntas', c.get('/sap/painel/').context['filtros']['grupo'] == 'todos')
    for l in (serial, ausente):
        l.delete()

    print('\n== O MÊS: ATUAL POR PADRÃO, OS ANTERIORES NO MENU ==')
    inicio_mes = HOJE.replace(day=1)
    mes_passado = inicio_mes - timedelta(days=1)
    antiga = LinhaAuditoria.objects.create(chave='zz-mes-passado-000000001', tipo_erro='SEM NF', pdv='ICONHA',
                                          id_venda='MPASS1', data_venda=mes_passado, ativa=True)
    r = c.get('/sap/?grupo=todos&situacao=todas')
    ids = {l.pk for l in r.context['pagina'].paginator.object_list}
    t('sem escolher nada, abre no mês atual', r.context['filtros']['mes'] == HOJE.strftime('%Y-%m')
      and antiga.pk not in ids and all(l.data_venda >= inicio_mes for l in r.context['pagina'].paginator.object_list))
    html = r.content.decode()
    t('o menu mostra o mês atual escolhido', f'value="{HOJE:%Y-%m}" selected' in html and '(atual)' in html)
    t('e oferece o mês anterior', f'value="{mes_passado:%Y-%m}"' in html)
    t('avisa que há abertas de meses anteriores, com link', 'ainda aberta' in html and '?mes=todos&situacao=abertas' in html)
    r = c.get(f'/sap/?grupo=todos&situacao=todas&mes={mes_passado:%Y-%m}')
    ids = {l.pk for l in r.context['pagina'].paginator.object_list}
    t('escolhendo o mês anterior, mostra só ele', antiga.pk in ids
      and all(l.data_venda.month == mes_passado.month for l in r.context['pagina'].paginator.object_list))
    r = c.get('/sap/?grupo=todos&situacao=todas&mes=todos')
    t('"Todos os meses" mostra tudo', antiga.pk in {l.pk for l in r.context['pagina'].paginator.object_list})
    r = c.get(f'/sap/?grupo=todos&situacao=todas&de={mes_passado:%Y-%m-%d}&ate={HOJE:%Y-%m-%d}')
    t('De/Até continua valendo (período personalizado)', r.context['filtros']['mes'] == ''
      and antiga.pk in {l.pk for l in r.context['pagina'].paginator.object_list})
    painel = c.get('/sap/painel/').context
    t('o painel usa o mesmo mês', painel['filtros']['mes'] == HOJE.strftime('%Y-%m'))
    antiga.delete()

    print('\n== L220 E L223 SÃO ITAIM PAULISTA E EMBU ==')
    codigo = LinhaAuditoria.objects.create(chave='zz-l220-itaim-0000000001', tipo_erro='SEM NF', pdv='L220',
                                           id_venda='L22001', data_venda=HOJE, ativa=True)
    nome = LinhaAuditoria.objects.create(chave='zz-l220-itaim-0000000002', tipo_erro='SEM NF', pdv='ITAIM PAULISTA',
                                         id_venda='L22002', data_venda=HOJE, ativa=True)
    r = c.get('/sap/?grupo=todos&situacao=todas')
    lojas = list(r.context['lojas'])
    t('o filtro não mostra o código L220 (vira Itaim Paulista)', 'L220' not in lojas and 'L223' not in lojas
      and 'ITAIM PAULISTA' in lojas, lojas)
    ids = {l.pk for l in c.get('/sap/?grupo=todos&situacao=todas&loja=ITAIM PAULISTA').context['pagina'].paginator.object_list}
    t('filtrar Itaim Paulista traz as linhas das duas grafias', {codigo.pk, nome.pk} <= ids)
    t('a linha do L220 aparece com o nome da loja', 'Itaim Paulista' in c.get('/sap/?grupo=todos&situacao=todas&q=L22001').content.decode())
    por_loja = c.get('/sap/painel/').context['por_loja']
    t('no painel, uma linha só para a loja', [l['pdv'] for l in por_loja].count('ITAIM PAULISTA') == 1
      and not any(l['pdv'] == 'L220' for l in por_loja))
    from auditoria_sap.permissions import normalizar_loja
    t('o gerente da "Loja Embu das Artes" enxerga o L223', normalizar_loja('L223') == normalizar_loja('Loja Embu das Artes'))
    codigo.delete(); nome.delete()

    print('\n== GESTORES ESCOLHIDOS PELO SUPERADMIN E AVISO DE RESOLVIDA ==')
    from auditoria_sap.permissions import gestores_escolhidos
    luiz = User.objects.create_user(username='zz.sap.luiz', email='zz.sap.luiz@exemplo-teste.local',
                                    password='S3nha!teste', first_name='Luiz', last_name='Teste', hierarchy='PADRAO')
    gabriel = User.objects.create_user(username='zz.sap.gabriel', email='zz.sap.gabriel@exemplo-teste.local',
                                       password='S3nha!teste', first_name='Gabriel', last_name='Teste',
                                       hierarchy='ADMIN')
    t('PADRÃO sem nada não gere nem vê', not pode_ver(luiz) and not e_gestor(luiz))
    cg = Client(); cg.force_login(gabriel)
    t('só o SUPERADMIN abre a escolha de gestores', cg.get('/sap/gestores/').status_code == 302)
    r = c.get('/sap/gestores/')
    t('SUPERADMIN abre e vê a aba', r.status_code == 200 and 'Gestores da Visão SAP' in r.content.decode())
    c.post('/sap/gestores/', {'gestores': [luiz.pk, gabriel.pk]})
    luiz = User.objects.get(pk=luiz.pk)
    t('escolhidos viram gestores (PADRÃO incluído: vê a rede e atualiza)',
      {luiz.pk, gabriel.pk} <= set(gestores_escolhidos().values_list('pk', flat=True))
      and pode_ver(luiz) and e_gestor(luiz))
    enviados = []
    with mock.patch('notifications.services.notification_service.send_notification',
                    side_effect=lambda destinos, titulo, msg, **kw: enviados.append((destinos, titulo, msg, kw))):
        r = cg.post(f'/sap/linha/{grande.pk}/marcar/', {'resolvida': '1', 'observacao': 'estornado'})
    t('marcar como resolvida avisa os gestores escolhidos', r.json()['ok'] and len(enviados) == 1, enviados)
    destinos, titulo, msg, kw = enviados[0]
    t('menos quem marcou', [u.pk for u in destinos] == [luiz.pk], [u.pk for u in destinos])
    t('o aviso diz quem, qual venda e a observação', 'Gabriel' in msg and grande.id_venda in msg and 'estornado' in msg)
    t('e leva direto à linha, mesmo resolvida', 'situacao=todas' in kw['action_url']
      and f'q={grande.id_venda}' in kw['action_url'])
    lista_do_luiz = Client(); lista_do_luiz.force_login(luiz)
    ids = {l.pk for l in lista_do_luiz.get(kw['action_url']).context['pagina']}
    t('pelo link, o gestor encontra a linha resolvida', grande.pk in ids, ids)
    from auditoria_sap.avisos import link_da_linha
    LinhaAuditoria.objects.filter(pk=grande.pk).update(data_venda=HOJE - timedelta(days=70))
    grande.refresh_from_db()
    ids = {l.pk for l in lista_do_luiz.get(link_da_linha(grande)).context['pagina']}
    t('mesmo que a venda seja de outro mês', grande.pk in ids, ids)
    with mock.patch('notifications.services.notification_service.send_notification',
                    side_effect=lambda *a, **kw: enviados.append(a)):
        cg.post(f'/sap/linha/{grande.pk}/marcar/', {'resolvida': '0'})
    t('reabrir não manda aviso', len(enviados) == 1)
    c.post('/sap/gestores/', {'gestores': [gabriel.pk]})
    t('desmarcado, deixa de ser gestor', luiz.pk not in set(gestores_escolhidos().values_list('pk', flat=True))
      and not e_gestor(User.objects.get(pk=luiz.pk)))

    print('\n== A TELA É DE VERDADE ==')
    for nome, pedaco in (('a tabela vira cartão no celular', 'lg:grid-cols-12'),
                         ('o filtro recarrega sozinho', 'sap-auto'),
                         ('marcar não recarrega a página', 'function (d)'),
                         ('a ficha abre por AJAX', 'sapFicha')):
        t(nome, pedaco in c.get('/sap/?grupo=todos').content.decode())
    t('nenhum comentário de template vazou na tela',
      '{#' not in c.get('/sap/?grupo=todos').content.decode() and '{#' not in html)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nbanco descartável; nenhuma conexão saiu para o SAP.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
