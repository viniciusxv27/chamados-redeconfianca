"""Robô do Conteúdos Vivo e do Trade Marketing (/assistente/conhecimento/configuracoes/ e /assistente/novidades/).

Pedido de 21/12/2026: configurar o acesso do Conteúdos Vivo e ler tudo às 6h, 12h e 17h; botão "Fazer varredura";
busca diária no Trade Marketing Leste respeitando a vigência; novidades num feed abaixo do chat do Confi.IA e no menu
fixo abaixo do Power BI; conferir as fichas em revisão na próxima leitura; fator e extrato só para o SUPERADMIN.

Banco descartável e portal FALSO: nenhum pedido sai para o Conteúdos Vivo nem para o Trade Marketing, e a senha usada
aqui é inventada.
"""
import logging
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-robo-'))
(PASTA / 'zz_robo_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-robo'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-robo-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_robo_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
os.environ['RC_TESTE_ROBO_CONTEUDOS'] = '1'      # o agendador leva o robô (o site é falso aqui)
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json  # noqa: E402
import re  # noqa: E402
from datetime import date, timedelta  # noqa: E402

from django.core.cache import cache, caches  # noqa: E402
from django.utils import timezone  # noqa: E402

from assistente import conhecimento as con, robo_conteudos as robo_mod, trade_marketing as tm  # noqa: E402
from assistente.conteudos_vivo import sem_token, vigencia_de  # noqa: E402
from assistente.models import (FichaConhecimento as F, FonteConhecimento, ItemConteudo, Novidade,  # noqa: E402
                               RoboConteudo, VarreduraConteudo, VerificacaoFicha)
from core import agendador_diario  # noqa: E402
from users.models import User  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


HOJE = date(2026, 12, 21)
SENHA = 'senha-inventada-do-teste-1234'           # nunca uma senha real


def pdf_com_texto(texto):
    """Um PDF mínimo com uma linha de texto (Helvetica, sem acento)."""
    conteudo = f'BT /F1 12 Tf 72 720 Td ({texto}) Tj ET'.encode()
    objetos = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
               b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>',
               b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>',
               b'<</Length ' + str(len(conteudo)).encode() + b'>>stream\n' + conteudo + b'\nendstream']
    saida, posicoes = bytearray(b'%PDF-1.4\n'), []
    for n, obj in enumerate(objetos, 1):
        posicoes.append(len(saida))
        saida += f'{n} 0 obj'.encode() + obj + b'endobj\n'
    xref = len(saida)
    saida += f'xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n'.encode()
    for p in posicoes:
        saida += f'{p:010d} 00000 n \n'.encode()
    saida += f'trailer<</Root 1 0 R/Size {len(objetos) + 1}>>\nstartxref\n{xref}\n%%EOF'.encode()
    return bytes(saida)


class Resp:
    def __init__(self, status=200, dados=None, texto='', conteudo=b'', headers=None):
        self.status_code, self._dados, self.text = status, dados, texto
        self.content, self.headers = conteudo, headers or {}

    def json(self):
        if self._dados is None:
            raise ValueError('não é JSON')
        return self._dados


def materia(slug, cat, titulo, html, dias, vigencia='', vigente='1', resumo=''):
    return {'id': abs(hash(slug)) % 10000, 'slug': slug, 'titulo': titulo, 'resumo': resumo or titulo,
            'vigente': vigente, 'vigencia': vigencia, 'data_publicacao': (HOJE - timedelta(days=dias)).isoformat(),
            'conteudo': html, 'categoria': {'descricao': cat[1], 'slug': cat[0]}}


IC1, IC6, POP, SELIGA, SAIBA = (('ic1-servicos', 'IC1 Serviços'), ('ic6-bonificacoes', 'IC6 Bonificações e Campanhas'),
                                ('pop', 'POP'), ('se-liga', 'Se Liga'), ('saiba', 'Saiba'))
OPER, FIXA, SAP, OFERTAS = (('operacao-de-lojas', 'Operação de Lojas'), ('fixa', 'Fixa'), ('sap', 'SAP'),
                            ('ofertas', 'Ofertas Vigentes'))


def materias_iniciais():
    return {m['slug']: m for m in [
        materia('ic1-portabilidade-pos', IC1, 'IC1 - Portabilidade no Pós',
                '<p>Portabilidade de outra operadora para o Vivo Pós.</p><p>Exige linha ativa há 30 dias.</p>'
                '<a href="https://cdn.fake/arquivos/ic1.pdf?token=abc123&expires=99">Baixe o PDF</a>', 2,
                vigencia='de 01/12/2026 a 31/12/2026'),
        materia('ic6-campanha-dezembro', IC6, 'IC6 - Campanha de dezembro',
                '<p>O fator de remuneração da campanha é 1,8 para alta Pós.</p>', 1),
        materia('pop-guia-de-fidelidade-e-movimentacoes', POP, 'POP - Guia de fidelidade e movimentações',
                '<p>Guia de fidelidade. Não é permitido o download deste material.</p>'
                '<a href="https://cdn.fake/arquivos/pop.pdf?sig=zz">Arquivo</a>', 40),
        materia('se-liga-esim', SELIGA, 'Se Liga: eSIM liberado na troca de aparelho',
                '<p>O eSIM agora pode ser ativado na troca de aparelho pelo app.</p>', 3),
        materia('novidades-da-semana-parceiro-lojas', SAIBA, 'Novidades da semana - parceiro lojas',
                '<ul><li>Nova oferta de fibra 1 giga</li><li>Treinamento de eSIM</li></ul>', 0),
        materia('procedimento-operacional-padrao-vivo-pop', OPER, 'Procedimento Operacional Padrão Vivo (POP)',
                '<p>Índice dos POPs da loja.</p>', 90),
        materia('pop-manual-de-processos-da-fixa', FIXA, 'POP - Manual de processos da Fixa',
                '<p>Instalação da fibra em até 7 dias.</p>', 50),
        materia('pop-manual-sap-lojas-parceiras-ea', SAP, 'POP - Manual SAP lojas parceiras EA',
                '<p>Como dar entrada da nota no SAP.</p>', 70),
        materia('oferta-antiga', OFERTAS, 'Oferta Black Friday', '<p>Desconto na Black Friday.</p>', 60,
                vigencia='até 30/11/2026', vigente='0'),
    ]}


CATEGORIAS = [
    {'id': 1, 'categoria': 'ICs', 'slug': 'ics', 'subcategorias': [
        {'id': 11, 'categoria': 'IC1 Serviços', 'slug': 'ic1-servicos'},
        {'id': 16, 'categoria': 'IC6 Bonificações e Campanhas', 'slug': 'ic6-bonificacoes'}]},
    {'id': 2, 'categoria': 'POP', 'slug': 'pop', 'subcategorias': []},
    {'id': 3, 'categoria': 'Se Liga', 'slug': 'se-liga', 'subcategorias': []},
    {'id': 4, 'categoria': 'Saiba', 'slug': 'saiba', 'subcategorias': []},
    {'id': 5, 'categoria': 'Operação de Lojas', 'slug': 'operacao-de-lojas', 'subcategorias': []},
    {'id': 6, 'categoria': 'Fixa', 'slug': 'fixa', 'subcategorias': []},
    {'id': 7, 'categoria': 'Ofertas Vigentes', 'slug': 'ofertas', 'subcategorias': []},
]
ESCONDIDAS = {'pop-manual-sap-lojas-parceiras-ea'}        # só pela rota obrigatória


class PortalVivo:
    """O Conteúdos Vivo de mentira: login.php, GraphQL e os anexos."""

    def __init__(self):
        self.materias = materias_iniciais()
        self.pedidos, self.baixados, self.logins = [], [], []
        self.modo = 'normal'         # 'fora' (rede caiu), 'erro500', 'vazio', 'mfa', 'recusa'
        self.pdf_token = 'abc123'

    def post(self, url, data=None, json=None, headers=None, timeout=None, **kw):
        self.pedidos.append(url)
        if self.modo == 'fora':
            raise ConnectionError('rede caiu')
        if url.endswith('/_sys/portal-login/login.php'):
            self.logins.append({k: v for k, v in (data or {}).items() if k != 'senha'})
            if self.modo == 'mfa':
                return Resp(401, {'error': 'Informe o código de verificação enviado por SMS'})
            if self.modo == 'recusa' or (data or {}).get('senha') != SENHA:
                return Resp(401, {'error': 'Usuário ou senha inválidos'})
            if data.get('acao') != 'logar' or data.get('canal') != '6' or data.get('uf') != 'ES':
                return Resp(400, {'error': 'Canal inválido'})
            return Resp(200, {'access_token': 'tok-1', 'revista_canal': 'revista'})
        if url.startswith('https://apisunr.before.com.br/graphql') and 'midias(' in (json or {}).get('query', ''):
            # os banners (carrossel da página inicial) vêm da API principal, como no portal
            if url.startswith('https://apisunr.before.com.br/graphql/revista') or self.modo != 'normal':
                return Resp(200, {'errors': [{'message': 'Cannot query field "midias"'}]})
            if (headers or {}).get('Authorization') != 'Bearer tok-1':
                return Resp(401, {'errors': [{'message': 'Unauthenticated.'}]})
            banners = {'banner_principal': [{'id': 7, 'midia': 'Banner zz', 'imagem': 'https://cdn.fake/banners/b7.png',
                                             'link': '#/ic1-servicos/post/ic1-portabilidade-pos', 'tab': '1'}]}
            return Resp(200, {'data': {'midia': {'data': banners.get(json['variables']['tipoMidia'], [])}}})
        if url.startswith('https://apisunr.before.com.br/graphql/revista'):
            if self.modo == 'erro500':
                return Resp(500, None, 'erro')
            if (headers or {}).get('Authorization') != 'Bearer tok-1':
                return Resp(401, {'errors': [{'message': 'Unauthenticated.'}]})
            q, v = json['query'], json['variables']
            if 'categorias(' in q:
                return Resp(200, {'data': {'categorias': {'data': CATEGORIAS}}})
            if self.modo == 'vazio':
                return Resp(200, {'data': {'noticias': {'current_page': 1, 'per_page': 50, 'total': 0, 'data': []}}})
            if 'query Materia' in q:
                m = self.materias.get(v['slug'])
                return Resp(200, {'data': {'noticias': {'data': [dict(m)] if m else []}}})
            todas = [m for m in self.materias.values() if m['slug'] not in ESCONDIDAS]
            if v.get('categoriaSlug'):
                todas = [m for m in todas if m['categoria']['slug'] == v['categoriaSlug']]
            por, pagina = v['paginate'], v['page']
            pedaco = todas[(pagina - 1) * por:pagina * por]
            lista = [{k: x for k, x in m.items() if k != 'conteudo'} for m in pedaco]
            return Resp(200, {'data': {'noticias': {'current_page': pagina, 'per_page': por, 'total': len(todas),
                                                    'data': lista}}})
        return Resp(404, None, 'não existe')

    def get(self, url, headers=None, timeout=None, stream=False, **kw):
        self.pedidos.append(url)
        if self.modo == 'fora':
            raise ConnectionError('rede caiu')
        if 'cdn.fake/banners/' in url:
            import io
            from PIL import Image
            b = io.BytesIO()
            Image.new('RGB', (900, 250), (90, 0, 140)).save(b, 'PNG')
            self.baixados.append(url)
            return Resp(200, conteudo=b.getvalue(), headers={'Content-Type': 'image/png'})
        if 'cdn.fake/arquivos/' in url:
            self.baixados.append(url)
            return Resp(200, conteudo=pdf_com_texto('Bonus de 5GB na portabilidade ate 31/12/2026'),
                        headers={'Content-Length': '900'})
        return Resp(404, None, 'não existe')


def materia_ic1(portal, html=None, token=None):
    m = portal.materias['ic1-portabilidade-pos']
    if token:
        m['conteudo'] = m['conteudo'].replace('token=abc123', f'token={token}')
    if html:
        m['conteudo'] = html


# ---------------------------------------------------------------------------
# Quem é quem
# ---------------------------------------------------------------------------
def novo(username, **kw):
    u = User.objects.create(username=username, email=f'{username}@zz.local', first_name=username.title(),
                            hierarchy=kw.pop('hierarchy', 'PADRAO'), **kw)
    u.set_password('zz-senha-local')
    u.save()
    return u


chefe = novo('zz_chefe', hierarchy='SUPERADMIN')
gestora = novo('zz_gestora', hierarchy='ADMINISTRATIVO')
consultor = novo('zz_consultor')
from assistente.models import AcessoAcervoGestao  # noqa: E402
AcessoAcervoGestao.objects.create(user=gestora, liberado_por=chefe)


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


cc, cg, cv = cliente(chefe), cliente(gestora), cliente(consultor)
URL_CONFIG = '/assistente/conhecimento/configuracoes/'


def limpar_caches():
    for nome in ('default', 'local'):
        caches[nome].clear()


# ---------------------------------------------------------------------------
print('\n== Configurações (só SUPERADMIN) e senha cifrada ==')
vivo = robo_mod.robo(RoboConteudo.CONTEUDOS_VIVO)
t('o robô nasce com o endereço de login, canal Revenda (6), ES e 6h/12h/17h',
  'conteudosvivo.com.br/_sys/portal-login' in vivo.url and vivo.canal == 6 and vivo.uf == 'ES'
  and robo_mod.horarios(vivo) == ['06:00', '12:00', '17:00'], (vivo.url, vivo.canal, vivo.horarios))
t('a gestão que não é SUPERADMIN não abre as configurações', cg.get(URL_CONFIG).status_code == 404)
t('o consultor também não', cv.get(URL_CONFIG).status_code == 404)
r = cc.get(URL_CONFIG)
t('o SUPERADMIN abre as configurações', r.status_code == 200 and 'Conteúdos Vivo' in r.content.decode()
  and 'Trade Marketing' in r.content.decode(), r.status_code)
r = cc.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'salvar', 'url': robo_mod.LOGIN_VIVO, 'canal': '6',
                         'uf': 'ES', 'login': 'loja@zz.local', 'senha': SENHA, 'horarios': '06:00, 12:00, 17:00',
                         'ativo': 'on'}, follow=True)
vivo.refresh_from_db()
t('salvar guarda o login e a senha', vivo.login == 'loja@zz.local' and vivo.tem_senha)
t('a senha fica cifrada no banco (nada do texto dela)', SENHA not in vivo.senha_cifrada and len(vivo.senha_cifrada) > 40)
t('e decifra para a leitura', robo_mod.senha(vivo) == SENHA)
t('a senha nunca volta para a tela', SENHA not in r.content.decode() and SENHA not in cc.get(URL_CONFIG).content.decode())
t('a tela diz que há senha guardada', 'Senha guardada' in cc.get(URL_CONFIG).content.decode())
cc.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'salvar', 'url': robo_mod.LOGIN_VIVO, 'canal': '6', 'uf': 'ES',
                     'login': 'loja@zz.local', 'senha': '', 'horarios': '06:00,12:00,17:00', 'ativo': 'on'})
vivo.refresh_from_db()
t('salvar com a senha em branco mantém a guardada', robo_mod.senha(vivo) == SENHA)
r = cc.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'salvar', 'url': robo_mod.LOGIN_VIVO, 'canal': '6', 'uf': 'ES',
                         'login': 'loja@zz.local', 'senha': '', 'horarios': '25:00, abc', 'ativo': 'on'}, follow=True)
vivo.refresh_from_db()
t('horário inválido é recusado e os de antes ficam', robo_mod.horarios(vivo) == ['06:00', '12:00', '17:00']
  and 'Horário' in r.content.decode())
t('a gestão não salva nada por POST', cg.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'revogar'}).status_code == 404
  and RoboConteudo.objects.get(pk=vivo.pk).tem_senha)

print('\n== Agenda (6h, 12h, 17h) no agendador diário ==')
chaves = {c: (h, f) for c, h, f, _d in robo_mod.tarefas_agendadas()}
t('três horários do Conteúdos Vivo na agenda', {'conteudos_vivo_0600', 'conteudos_vivo_1200', 'conteudos_vivo_1700'}
  <= set(chaves), sorted(chaves))
t('o Trade Marketing roda uma vez por dia', sum(1 for c in chaves if c.startswith('trade_marketing_')) == 1, sorted(chaves))
t('a função de cada uma é a leitura do robô', chaves['conteudos_vivo_0600'][1] == 'assistente.robo_conteudos.rodar_vivo')
t('o agendador enxerga as tarefas do robô', any(c == 'conteudos_vivo_1200' for c, *_r in agendador_diario.todas_as_tarefas()))
with mock.patch.dict(os.environ, {'RC_TESTE_ROBO_CONTEUDOS': '0'}):
    t('teste de outro módulo não leva o robô no agendador (não lê site de verdade)',
      not any(c.startswith(('conteudos_vivo', 'trade_marketing')) for c, *_r in agendador_diario.todas_as_tarefas()))
with mock.patch.object(robo_mod, 'varrer', return_value=None) as chamado:
    sucesso, _detalhe = agendador_diario.executar('conteudos_vivo_1700')
t('executar a chave do robô chama a leitura agendada', sucesso and chamado.call_count == 1
  and chamado.call_args.args[0] == RoboConteudo.CONTEUDOS_VIVO, chamado.call_args)
RoboConteudo.objects.filter(pk=vivo.pk).update(horarios='07:15')
t('mudar o horário muda a agenda', 'conteudos_vivo_0715' in {c for c, *_r in robo_mod.tarefas_agendadas()})
RoboConteudo.objects.filter(pk=vivo.pk).update(horarios='06:00,12:00,17:00', ativo=False)
t('agenda desligada sai do agendador', not any(c.startswith('conteudos_vivo') for c, *_r in robo_mod.tarefas_agendadas()))
RoboConteudo.objects.filter(pk=vivo.pk).update(ativo=True, situacao=RoboConteudo.PAUSADO)
t('robô pausado (acesso recusado) sai do agendador',
  not any(c.startswith('conteudos_vivo') for c, *_r in robo_mod.tarefas_agendadas()))
RoboConteudo.objects.filter(pk=vivo.pk).update(situacao=RoboConteudo.NOVO)

print('\n== Testar acesso: recusa e verificação pausam; erro técnico não pede senha ==')
portal = PortalVivo()
registros = []


class Guarda(logging.Handler):
    def emit(self, record):
        registros.append(record.getMessage())


logging.getLogger().addHandler(Guarda())
with mock.patch.object(robo_mod, '_http', return_value=portal):
    vivo.refresh_from_db()
    certo, detalhe = robo_mod.testar_acesso(vivo)
    vivo.refresh_from_db()
    t('senha certa: acesso ok', certo and vivo.ultimo_teste_ok and vivo.situacao == RoboConteudo.OK, detalhe)
    t('o login vai no canal 6, ES', portal.logins[-1] == {'acao': 'logar', 'canal': '6', 'uf': 'ES',
                                                          'us_login': 'loja@zz.local'}, portal.logins[-1:])
    portal.modo = 'recusa'
    certo, detalhe = robo_mod.testar_acesso(vivo)
    vivo.refresh_from_db()
    t('senha recusada pausa o robô e avisa', not certo and vivo.situacao == RoboConteudo.PAUSADO
      and 'inválidos' in vivo.situacao_detalhe, (vivo.situacao, vivo.situacao_detalhe))
    portal.modo = 'mfa'
    robo_mod.testar_acesso(vivo)
    vivo.refresh_from_db()
    t('pedido de código (verificação) também pausa', vivo.situacao == RoboConteudo.PAUSADO
      and 'verificação' in vivo.situacao_detalhe.lower(), vivo.situacao_detalhe)
    portal.modo = 'fora'
    certo, detalhe = robo_mod.testar_acesso(vivo)
    vivo.refresh_from_db()
    t('rede fora é erro técnico: não pausa', not certo and vivo.situacao == RoboConteudo.ERRO, vivo.situacao)
    t('e não pede senha', 'senha' not in detalhe.lower() and 'senha' not in vivo.situacao_detalhe.lower(), detalhe)
    portal.modo = 'normal'
    robo_mod.testar_acesso(vivo)
vivo.refresh_from_db()
t('acesso de volta: o robô sai da pausa', vivo.situacao == RoboConteudo.OK)

print('\n== Ficha em revisão para a conferência ==')
f_achar = F.objects.create(chave='portabilidade/pos', titulo='Portabilidade no Pós exige linha ativa',
                           orientacao='Portabilidade para o Pós pede linha ativa há 30 dias.', termos='portabilidade pós',
                           status=F.RASCUNHO)
f_nada = F.objects.create(chave='seguro/premium', titulo='Seguro Celular Premium com franquia reduzida',
                          orientacao='Franquia do seguro premium.', status=F.RASCUNHO)

print('\n== Primeira leitura completa (linha de base) ==')
with mock.patch.object(robo_mod, '_http', return_value=portal):
    v1 = robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
vivo.refresh_from_db()
itens = {i.chave.split('/post/')[-1]: i for i in ItemConteudo.objects.filter(robo=vivo)}
t('a leitura termina completa', v1 and v1.situacao == VarreduraConteudo.OK, v1 and (v1.situacao, v1.detalhe))
t('todas as matérias entram (inclusive a que só existe pela rota obrigatória)', set(itens) == set(portal.materias),
  sorted(set(portal.materias) - set(itens)))
from assistente.models import BannerConteudo  # noqa: E402
banner = BannerConteudo.objects.filter(robo=vivo).first()
t('os banners do portal vêm na mesma leitura, com a imagem', banner and banner.ativo and banner.imagem
  and banner.titulo == 'Banner zz', banner and (banner.imagem, banner.titulo))
t('e o banner não vira conteúdo nem novidade', not ItemConteudo.objects.filter(robo=vivo, titulo='Banner zz').exists())
t('a chave é a rota do portal (categoria/post/slug)',
  itens['pop-manual-de-processos-da-fixa'].chave == 'fixa/post/pop-manual-de-processos-da-fixa')
ic1 = itens['ic1-portabilidade-pos']
t('o link é a rota do portal', ic1.link == 'https://www.conteudosvivo.com.br/_sys/portal/#/ic1-servicos/post/ic1-portabilidade-pos',
  ic1.link)
t('a seção vem da categoria (IC1, IC6, POP, Se Liga)', (ic1.secao, itens['ic6-campanha-dezembro'].secao,
  itens['pop-guia-de-fidelidade-e-movimentacoes'].secao, itens['se-liga-esim'].secao)
  == ('IC1 Serviços', 'IC6 Bonificações e Campanhas', 'POP', 'Se Liga'),
  (ic1.secao, itens['ic6-campanha-dezembro'].secao))
t('o texto do PDF anexo entra no conteúdo', 'Bonus de 5GB na portabilidade' in ic1.conteudo, ic1.conteudo[-300:])
t('o link do anexo fica sem token', all('token' not in a and 'expires' not in a for a in ic1.extra.get('anexos', []))
  and ic1.extra.get('anexos'), ic1.extra)
t('nada de token no que foi guardado', 'abc123' not in ic1.conteudo and 'abc123' not in json.dumps(ic1.extra))
t('a matéria fica inteira em HTML (espelho), sem token', 'Portabilidade de outra operadora' in ic1.html
  and 'abc123' not in ic1.html and '<p>' in ic1.html, ic1.html[:200])
t('com o anexo guardado e ligado ao texto', len(ic1.extra.get('arquivos') or []) == 1
  and f'data-anexo="{ic1.extra["arquivos"][0]["sha"]}"' in ic1.html, ic1.extra.get('arquivos'))
t('a vigência da matéria é lida', (ic1.vigencia_inicio, ic1.vigencia_fim) == (date(2026, 12, 1), date(2026, 12, 31)))
pop_fid = itens['pop-guia-de-fidelidade-e-movimentacoes']
t('POP que diz para não baixar fica só com título e link (anexo não baixado)', pop_fid.so_metadados
  and not any('pop.pdf' in u for u in portal.baixados), portal.baixados)
t('e sem o HTML', pop_fid.html == '' and not pop_fid.extra.get('arquivos'))
t('IC6 (bonificação) e fala de fator ficam restritas', itens['ic6-campanha-dezembro'].restrito and not ic1.restrito)
t('oferta vencida fica fora da vigência', itens['oferta-antiga'].vigente is False)
fontes = {f.caminho: f for f in FonteConhecimento.objects.filter(tipo=FonteConhecimento.VIVO)}
t('cada matéria vira documento do acervo (Conteúdos Vivo)', len([f for f in fontes.values() if f.ativa]) >= 7, len(fontes))
t('a restrita fica num caminho próprio', any('restrito/' in c and 'ic6' in c for c in fontes), sorted(fontes))
t('a vencida não entra na busca', not ItemConteudo.objects.get(pk=itens['oferta-antiga'].pk).fonte_conhecimento.ativa)
novs = list(Novidade.objects.filter(item__robo=vivo))
titulos = {n.item.chave.split('/post/')[-1] for n in novs}
t('na linha de base só o recente vira novidade (até 7 dias)', titulos == {'ic1-portabilidade-pos', 'ic6-campanha-dezembro',
  'se-liga-esim', 'novidades-da-semana-parceiro-lojas'}, sorted(titulos))
t('o que é novo aparece como Novo', all(n.tipo == Novidade.NOVO for n in novs))
t('Se Liga e Novidades da Semana são destaque', {n.item.chave.split('/post/')[-1] for n in novs if n.destaque}
  >= {'se-liga-esim', 'novidades-da-semana-parceiro-lojas'})
t('a novidade da IC6 é restrita', Novidade.objects.get(item=itens['ic6-campanha-dezembro']).restrita)
t('a contagem por seção fica no robô', vivo.contagem.get('POP', 0) >= 1 and vivo.contagem.get('IC1 Serviços') == 1,
  vivo.contagem)
t('coleta completa e publicação registradas', vivo.ultima_coleta_completa_em and vivo.ultima_publicacao_em)
t('a trava foi solta', vivo.rodando_desde is None)

print('\n== Fichas em revisão conferidas na leitura (sem publicar) ==')
v_achou = VerificacaoFicha.objects.filter(ficha=f_achar).first()
v_nada = VerificacaoFicha.objects.filter(ficha=f_nada).first()
t('a ficha que existe no portal é marcada como encontrada', v_achou and v_achou.situacao == VerificacaoFicha.ENCONTRADA
  and v_achou.item_id == ic1.pk, v_achou and (v_achou.situacao, v_achou.item_id))
t('a que não existe fica como não encontrada', v_nada and v_nada.situacao == VerificacaoFicha.NAO_ENCONTRADA)
f_achar.refresh_from_db()
t('a ficha continua em revisão (a gestão decide)', f_achar.status == F.RASCUNHO)
r = cg.get('/assistente/conhecimento/?aba=fichas')
t('a Revisão mostra o que achou no Conteúdos Vivo', 'No Conteúdos Vivo' in r.content.decode()
  and ic1.titulo in r.content.decode(), r.status_code)

print('\n== Segunda leitura: nada mudou, troca só do token, mudança de verdade ==')
with mock.patch.object(robo_mod, '_http', return_value=portal):
    v2 = robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
t('nada mudou: nenhum alterado e nenhuma novidade repetida', v2.alterados == 0 and v2.novos == 0
  and Novidade.objects.filter(item__robo=vivo).count() == len(novs), (v2.alterados, v2.novos))
materia_ic1(portal, token='outro-token-999')
with mock.patch.object(robo_mod, '_http', return_value=portal):
    v3 = robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, origem=VarreduraConteudo.MANUAL, user=chefe, hoje=HOJE)
t('trocar só o token do arquivo não é mudança', v3.alterados == 0, v3.alterados)
materia_ic1(portal, html='<p>Portabilidade de outra operadora para o Vivo Pós.</p><p>Exige linha ativa há 60 dias.</p>'
                         '<a href="https://cdn.fake/arquivos/ic1.pdf?token=xyz">Baixe o PDF</a>')
with mock.patch.object(robo_mod, '_http', return_value=portal):
    v4 = robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, origem=VarreduraConteudo.MANUAL, user=chefe, hoje=HOJE)
ic1.refresh_from_db()
atual = Novidade.objects.filter(item=ic1, tipo=Novidade.ATUALIZADO).first()
t('texto mudou: vira Atualizado', v4.alterados == 1 and atual is not None, v4.alterados)
t('o "o que mudou" mostra a linha nova e a que saiu', atual and '60 dias' in atual.o_que_mudou and '30 dias' in atual.o_que_mudou,
  atual and atual.o_que_mudou)
t('a revisão do item sobe', ic1.revisao == 2)
fonte_ic1 = FonteConhecimento.objects.filter(caminho__endswith='ic1-servicos/post/ic1-portabilidade-pos')
t('o documento do acervo é atualizado no mesmo lugar (sem cópia antiga)', fonte_ic1.count() == 1
  and '60 dias' in ' '.join(fonte_ic1.first().trechos.values_list('texto', flat=True)))
t('a leitura manual guarda quem pediu', v4.origem == VarreduraConteudo.MANUAL and v4.pedida_por_id == chefe.pk)

print('\n== Futuro, encerrado e resposta vazia ==')
portal.materias['ic1-pre-janeiro'] = materia('ic1-pre-janeiro', IC1, 'IC1 - Oferta de janeiro no Pré',
                                             '<p>Nova recarga a partir de janeiro.</p>', 0,
                                             vigencia='de 05/01/2027 a 31/01/2027')
portal.materias['se-liga-esim']['vigencia'] = 'até 20/12/2026'
portal.materias['se-liga-esim']['vigente'] = '0'
with mock.patch.object(robo_mod, '_http', return_value=portal):
    robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
t('matéria que começa depois vira Futuro', Novidade.objects.filter(item__chave__endswith='ic1-pre-janeiro',
                                                                  tipo=Novidade.FUTURO).exists())
esim = ItemConteudo.objects.get(chave__endswith='se-liga-esim')
t('a que venceu vira Encerrado e sai da busca', Novidade.objects.filter(item=esim, tipo=Novidade.ENCERRADO).exists()
  and not esim.fonte_conhecimento.ativa)
antes = Novidade.objects.count()
portal.modo = 'vazio'
with mock.patch.object(robo_mod, '_http', return_value=portal):
    v5 = robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
t('lista vazia com sessão boa não é remoção em massa', Novidade.objects.count() == antes
  and not ItemConteudo.objects.filter(robo=vivo, faltas__gt=0).exists(), (Novidade.objects.count(), antes))
t('e a leitura fica como parcial', v5.situacao == VarreduraConteudo.PARCIAL, v5.situacao)
portal.modo = 'normal'
removida = portal.materias.pop('procedimento-operacional-padrao-vivo-pop')
ROTAS = robo_mod.ROTAS_OBRIGATORIAS
with mock.patch.object(robo_mod, '_http', return_value=portal):
    robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
    item_saiu = ItemConteudo.objects.get(chave__endswith='procedimento-operacional-padrao-vivo-pop')
    t('sumiu uma vez: ainda não encerra', item_saiu.faltas == 1 and not Novidade.objects.filter(
        item=item_saiu, tipo=Novidade.ENCERRADO).exists(), item_saiu.faltas)
    robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
item_saiu.refresh_from_db()
t('sumiu em duas leituras completas: Encerrado', Novidade.objects.filter(item=item_saiu, tipo=Novidade.ENCERRADO).exists()
  and not item_saiu.fonte_conhecimento.ativa, item_saiu.faltas)
portal.materias[removida['slug']] = removida

print('\n== Erro técnico no meio, trava e senha fora dos registros ==')
portal.modo = 'erro500'
with mock.patch.object(robo_mod, '_http', return_value=portal), mock.patch.object(robo_mod, 'ESPERA', lambda s: None):
    v6 = robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE)
vivo.refresh_from_db()
t('servidor fora: a leitura fica com erro e o robô não pausa', v6.situacao == VarreduraConteudo.ERRO
  and vivo.situacao == RoboConteudo.ERRO and vivo.tem_senha, (v6.situacao, vivo.situacao))
t('o erro técnico não pede senha', 'senha' not in (vivo.ultimo_erro + v6.detalhe).lower(), vivo.ultimo_erro)
portal.modo = 'normal'
RoboConteudo.objects.filter(pk=vivo.pk).update(rodando_desde=timezone.now())
with mock.patch.object(robo_mod, '_http', return_value=portal):
    t('com outra leitura em andamento, não começa outra', robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE) is None)
    pedido, aviso = robo_mod.pedir_varredura(RoboConteudo.CONTEUDOS_VIVO, chefe, em_thread=False)
    t('e o botão avisa que já está lendo', pedido is None and 'lendo' in aviso.lower(), aviso)
RoboConteudo.objects.filter(pk=vivo.pk).update(rodando_desde=timezone.now() - timedelta(hours=5))
with mock.patch.object(robo_mod, '_http', return_value=portal):
    t('trava esquecida (servidor reiniciou) vence sozinha', robo_mod.varrer(RoboConteudo.CONTEUDOS_VIVO, hoje=HOJE) is not None)
guardados = ' '.join(registros) + ' '.join(VarreduraConteudo.objects.values_list('detalhe', flat=True))
vivo.refresh_from_db()
t('a senha não aparece em log, varredura nem erro', SENHA not in guardados and SENHA not in vivo.ultimo_erro
  and SENHA not in vivo.situacao_detalhe)

print('\n== Botão "Fazer varredura" e situação ao vivo ==')
with mock.patch.object(robo_mod, '_http', return_value=portal), mock.patch.object(robo_mod, 'EM_THREAD', False):
    r = cc.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'varrer'}, follow=True)
ultima = VarreduraConteudo.objects.filter(robo=vivo).first()
t('o botão faz a varredura e registra quem pediu', ultima.origem == VarreduraConteudo.MANUAL
  and ultima.pedida_por_id == chefe.pk and ultima.situacao == VarreduraConteudo.OK, (ultima.origem, ultima.situacao))
t('a gestão não dispara a varredura', cg.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'varrer'}).status_code == 404)
s = cc.get(URL_CONFIG + 'situacao/').json()
t('a situação ao vivo diz se está lendo e a última leitura', 'CONTEUDOS_VIVO' in s and s['CONTEUDOS_VIVO']['rodando'] is False
  and s['CONTEUDOS_VIVO']['ultima']['situacao'] == 'OK', s)
t('a situação não é da gestão', cg.get(URL_CONFIG + 'situacao/').status_code == 404)
r = cc.get(URL_CONFIG)
pagina = r.content.decode()
t('a tela mostra próxima leitura, última completa e as seções', 'Próxima leitura' in pagina and 'Última leitura completa' in pagina
  and 'IC1 Serviços' in pagina)
t('a tela tem Testar acesso, Fazer varredura e Revogar', all(x in pagina for x in ('Testar acesso', 'Fazer varredura', 'Revogar')))

print('\n== Busca do assistente: Conteúdos Vivo entra; restrito só para o SUPERADMIN ==')
limpar_caches()
achados = con.buscar_trechos('portabilidade linha ativa pós', com_fatores=False)
t('a matéria do Conteúdos Vivo responde a pergunta', any(x.fonte.tipo == FonteConhecimento.VIVO for x in achados[:3]),
  [x.fonte.titulo for x in achados[:3]])
restritos = con.buscar_trechos('campanha de dezembro alta pós remuneração', com_fatores=False)
t('sem fator (todo mundo menos o SUPERADMIN que pergunta), a IC6 não vem', not any('restrito/' in x.fonte.caminho
                                                                                  for x in restritos))
t('o SUPERADMIN que pergunta recebe a IC6', any('restrito/' in x.fonte.caminho for x in
  con.buscar_trechos('campanha de dezembro alta pós remuneração', com_fatores=True)))
resposta = con.consultar(consultor, 'campanha de dezembro IC6')
t('o consultor não recebe a IC6 na consulta', 'fator de remuneração' not in json.dumps(resposta, ensure_ascii=False).lower())
resposta = con.consultar(consultor, 'portabilidade linha ativa no pós')
t('o consultor recebe o Conteúdos Vivo que não é restrito', any('60 dias' in x['trecho'] for x in
  resposta.get('conteudos_vivo', [])), list(resposta))
t('com a vigência no trecho', any('Vigência' in x['trecho'] for x in resposta.get('conteudos_vivo', [])))
t('e o aviso de usar a publicação', any('conteudos_vivo' in a for a in resposta['avisos']))
doc_ic6 = ItemConteudo.objects.get(chave__endswith='ic6-campanha-dezembro').fonte_conhecimento
t('o documento restrito não abre para a gestão', cg.get(f'/assistente/conhecimento/documentos/{doc_ic6.pk}/').status_code == 404)
t('o SUPERADMIN abre', cc.get(f'/assistente/conhecimento/documentos/{doc_ic6.pk}/').status_code == 200)
t('e a gestão não o lê pelo assistente', 'erro' in con.ler_documento(gestora, str(doc_ic6.pk)))

print('\n== Novidades: feed abaixo do chat, página, lidas e menu abaixo do Power BI ==')
limpar_caches()
r = cv.get('/assistente/conhecimento/')
pagina = r.content.decode()
t('o feed aparece abaixo do chat do Confi.IA', 'cfiNovidades' in pagina and pagina.index('cfiForm') < pagina.index('cfiNovidades'))
t('com a novidade de verdade', 'Novidades da semana - parceiro lojas' in pagina)
t('o consultor não vê a novidade restrita', 'Campanha de dezembro' not in pagina)
t('o número de não lidas conta para o consultor', robo_mod.nao_lidas(consultor) > 0, robo_mod.nao_lidas(consultor))
t('e não conta a restrita', robo_mod.nao_lidas(consultor) < robo_mod.nao_lidas(chefe),
  (robo_mod.nao_lidas(consultor), robo_mod.nao_lidas(chefe)))
t('o SUPERADMIN vê (com o selo de restrita)', 'Campanha de dezembro' in cc.get('/assistente/novidades/?q=Campanha').content.decode()
  and 'Só SUPERADMIN' in cc.get('/assistente/novidades/?q=Campanha').content.decode())
t('na busca das novidades o consultor também não acha', 'Campanha de dezembro' not in
  cv.get('/assistente/novidades/?q=Campanha').content.decode())
r = cv.get('/assistente/novidades/')
pagina = r.content.decode()
t('a página de novidades abre para todo mundo', r.status_code == 200 and 'Novidades' in pagina)
t('com selos Novo, Atualizado, Futuro e Encerrado', all(x in pagina for x in ('Novo', 'Atualizado', 'Futuro', 'Encerrado')))
t('abrir a página marca como lidas', robo_mod.nao_lidas(consultor) == 0)
t('o filtro por tipo funciona', 'Oferta de janeiro' in cv.get('/assistente/novidades/?tipo=FUTURO').content.decode()
  and 'Novidades da semana' not in cv.get('/assistente/novidades/?tipo=FUTURO').content.decode())
nov_ic6 = Novidade.objects.get(item__chave__endswith='ic6-campanha-dezembro')
t('a novidade restrita não abre para o consultor', cv.get(f'/assistente/novidades/{nov_ic6.pk}/').status_code == 404)
r = cv.get(f'/assistente/novidades/{atual.pk}/')
pagina = r.content.decode()
t('o detalhe mostra o que mudou', r.status_code == 200 and '60 dias' in pagina)
t('e tem "Perguntar ao assistente" com o tema', 'Perguntar ao assistente' in pagina and '/assistente/conhecimento/?q=' in pagina)
limpar_caches()
html = cv.get('/assistente/novidades/').content.decode()
p_bi, p_nov = html.find('>Power BI<'), html.find('>Novidades<')
t('o menu fixo tem Novidades logo abaixo do Power BI', 0 < p_bi < p_nov < html.find('rc-favoritos-bloco'), (p_bi, p_nov))

print('\n== Trade Marketing: só o atualizado e dentro da vigência ==')
CHAVE_PUBLICA = 'chave-publica-de-mentira'
PAGINA_TM = f"""<html><script>const SUPABASE_URL = "https://zzfalso.supabase.co";
const SUPABASE_ANON_KEY = "{CHAVE_PUBLICA}";</script></html>"""
MATERIAIS = [
    {'id': 10, 'title': 'Lâmina de ofertas 08/12 a 14/12', 'territorio': 'Espírito Santo', 'category': 'Lâmina de ofertas',
     'channel': 'Revenda', 'fileurl': 'https://zzfalso.supabase.co/storage/lamina10.pdf?token=t1', 'format': 'PDF',
     'date': '08/12/2026'},
    {'id': 11, 'title': 'Lâmina de ofertas 22/12 a 28/12', 'territorio': 'Espírito Santo', 'category': 'Lâmina de ofertas',
     'channel': 'Revenda,Loja Própria', 'fileurl': 'https://zzfalso.supabase.co/storage/lamina11.pdf?token=t2',
     'format': 'PDF', 'date': '19/12/2026'},
    {'id': 12, 'title': 'Campanha Novembro/2026', 'territorio': 'Geral', 'category': 'Outros', 'channel': '',
     'fileurl': 'https://zzfalso.supabase.co/storage/nov.png', 'format': 'PNG', 'date': '01/11/2026'},
    {'id': 13, 'title': 'Treinamento PAP de rua', 'territorio': 'Geral', 'category': 'Capacitação', 'channel': 'PAP',
     'fileurl': 'https://zzfalso.supabase.co/storage/pap.pdf', 'format': 'PDF', 'date': '20/12/2026'},
    {'id': 14, 'title': 'Manual de vitrine', 'territorio': 'Espírito Santo', 'category': 'Manuais de VM', 'channel': 'Revenda',
     'fileurl': 'https://zzfalso.supabase.co/storage/vm.pdf', 'format': 'PDF', 'date': '18/12/2026'},
]


class PortalTM:
    def __init__(self):
        self.cabecalhos, self.pedidos = [], []

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        self.pedidos.append(url)
        if url.rstrip('/') == 'https://trademarketing-leste.vercel.app':
            return Resp(200, texto=PAGINA_TM)
        if url == 'https://zzfalso.supabase.co/rest/v1/materials':
            self.cabecalhos.append(headers or {})
            return Resp(200, [dict(m) for m in MATERIAIS])
        if url == 'https://zzfalso.supabase.co/rest/v1/settings':
            return Resp(200, [{'id': 'mural', 'title': 'Mural de dezembro', 'desc': 'Foco em fibra e eSIM.'}])
        if url.startswith('https://zzfalso.supabase.co/storage/vm.pdf'):
            return Resp(200, conteudo=pdf_com_texto('Manual de vitrine. Vigencia: ate 31/01/2027'))
        if url.startswith('https://zzfalso.supabase.co/storage/'):
            return Resp(200, conteudo=pdf_com_texto('Ofertas da semana'))
        return Resp(404, texto='não existe')


ptm = PortalTM()
with mock.patch.object(robo_mod, '_http', return_value=ptm):
    vt = robo_mod.varrer(RoboConteudo.TRADE_MARKETING, hoje=HOJE)
trade = robo_mod.robo(RoboConteudo.TRADE_MARKETING)
mats = {i.chave: i for i in ItemConteudo.objects.filter(robo=trade)}
t('a leitura do Trade Marketing termina', vt and vt.situacao == VarreduraConteudo.OK, vt and vt.detalhe)
t('a chave pública vem da própria página (nada fixo no código)', ptm.cabecalhos
  and ptm.cabecalhos[0].get('apikey') == CHAVE_PUBLICA)
# 21/12/2026: "puxar tudo que tem no site que está vigente" — entram todos os canais, cada um com o canal na tela
t('material de PAP também entra, com o canal', 'material/13' in mats and mats['material/13'].extra.get('canal') == 'PAP',
  sorted(mats))
t('da mesma lâmina fica só a mais nova', not mats['material/11'].substituido and mats['material/10'].substituido)
t('a substituída sai da busca', not mats['material/10'].fonte_conhecimento.ativa)
t('a vigência vem do título', (mats['material/11'].vigencia_inicio, mats['material/11'].vigencia_fim)
  == (date(2026, 12, 22), date(2026, 12, 28)), (mats['material/11'].vigencia_inicio, mats['material/11'].vigencia_fim))
t('a lâmina que começa amanhã vira Futuro', Novidade.objects.filter(item=mats['material/11'], tipo=Novidade.FUTURO).exists())
t('a campanha de novembro está vencida e não vira novidade', mats['material/12'].vigente is False
  and not mats['material/12'].novidades.exists())
t('a vigência também é lida do PDF', mats['material/14'].vigencia_fim == date(2027, 1, 31), mats['material/14'].vigencia_fim)
t('o mural entra', 'mural' in mats and 'fibra' in mats['mural'].conteudo)
t('o link do arquivo fica sem token', 'token' not in mats['material/11'].link, mats['material/11'].link)
t('vira documento do acervo (Trade Marketing)', mats['material/11'].fonte_conhecimento.tipo == FonteConhecimento.TRADE
  and mats['material/11'].fonte_conhecimento.ativa)
with mock.patch.object(robo_mod, '_http', return_value=ptm):
    vt2 = robo_mod.varrer(RoboConteudo.TRADE_MARKETING, hoje=HOJE)
t('segunda leitura sem mudança: nada novo', vt2.novos == 0 and vt2.alterados == 0, (vt2.novos, vt2.alterados))
with mock.patch.object(robo_mod, '_http', return_value=ptm):
    robo_mod.varrer(RoboConteudo.TRADE_MARKETING, hoje=date(2026, 12, 29))
mats = {i.chave: i for i in ItemConteudo.objects.filter(robo=trade)}
t('passada a vigência, a lâmina encerra', mats['material/11'].vigente is False
  and Novidade.objects.filter(item=mats['material/11'], tipo=Novidade.ENCERRADO).exists())

print('\n== Leitores: vigência e token ==')
t('vigência "de x a y"', vigencia_de('de 01/12/2026 a 31/12/2026') == (date(2026, 12, 1), date(2026, 12, 31)))
t('vigência "até"', vigencia_de('até 15/01/2027') == (None, date(2027, 1, 15)))
t('token, assinatura e validade saem do link', sem_token('https://x.y/a.pdf?id=3&token=9&X-Amz-Signature=2&expires=1')
  == 'https://x.y/a.pdf?id=3')
t('mês no título do Trade vira o mês inteiro', tm.vigencia_do_texto('Ofertas Dezembro/2026', HOJE)[:2]
  == (date(2026, 12, 1), date(2026, 12, 31)))
t('"mar" no meio da frase não vira março', tm.vigencia_do_texto('Material de marketing', HOJE)[1] is None)

print('\n== Revogar ==')
cc.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'revogar'})
vivo.refresh_from_db()
t('revogar apaga a senha guardada', not vivo.tem_senha and vivo.senha_cifrada == '')
t('e o Conteúdos Vivo sai da agenda', not any(c.startswith('conteudos_vivo') for c, *_r in robo_mod.tarefas_agendadas()))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
