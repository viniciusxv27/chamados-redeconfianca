"""Vendas: Painel Diário (/vendas/painel/) e Parciais (/vendas/parciais/), D0 em tempo real (10/12/2026).

Pedido: "Painel Diário -> Uma visão praticamente identica a (…Power BI…) (Todas as Abas, Paginas e Filtros), que deve
ser D0, sempre atualizado em tempo real conforme as vendas, onde qualquer pessoa com o /vendas deve poder consultar
para ver" e "Parciais -> Uma visão praticamente identica (parciais.redeconfianca.com.br/parciais/indicadores) (Todas
as Abas, Paginas e Filtros) que deve ser D0 … para ver todos os seus resultados".

Cobre: acesso (13/12/2026: por enquanto só o SUPERADMIN — sem /vendas não abre; quem tem "ver o módulo" volta para
/vendas/ com aviso e o pedaço automático responde 403); a tela simples (semáforo dos pilares no Início, legenda das
cores, "Ver detalhes" nos cartões, tabela longa recolhida); todas as páginas, visões e abas abrem
(também filtradas por coordenação, loja, CN e gerente, e no pedaço que a tela pede sozinha a cada minuto); as contas
do D0 (dias úteis de dez/2026 sem 24 e 31/12, meta do dia = falta ÷ dias úteis que sobram com hoje, projeção,
Campeonato com meta DU travada e GOLL); venda nova aparece na hora (versão do cache trocada pelo sinal); item
excluído no D-1 sai da conta; nome e CPF do cliente nunca aparecem. Banco descartável; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-painel-'))
(PASTA / 'zz_vendas_painel_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_painel_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, datetime  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja  # noqa: E402
from users.models import Sector  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
from vendas import painel as pn  # noqa: E402
from vendas import parciais as pc  # noqa: E402
from vendas.indicadores import Calendario, Recorte  # noqa: E402
from vendas.models import AcessoVendas, Venda, VendaProduto, VendaServico  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


REF = date(2026, 12, 9)        # quarta-feira
HOJE = date(2026, 12, 10)
loja = Sector.objects.create(name='Loja ZZ Painel')
outra = Sector.objects.create(name='Loja ZZ Painel Dois')
lm = LojaMeta.objects.create(nome='ZZ Painel', chave='ZZPAINEL', setor=loja, ativa=True, ordem=1)
lm2 = LojaMeta.objects.create(nome='ZZ Painel Dois', chave='ZZPAINEL2', setor=outra, ativa=True, ordem=2)
L1, L2 = f'L{lm.pk}', f'L{lm2.pk}'
admin = User.objects.create_user(username='zz.painel.adm', email='zz.painel.adm@exemplo-teste.local', password='S3nha!teste',
                                 hierarchy='SUPERADMIN', first_name='Adm')
vend = User.objects.create_user(username='zz.painel.vend', email='zz.painel.vend@exemplo-teste.local', password='S3nha!teste',
                                first_name='Vera', last_name='Vendedora', sector=loja)
fora = User.objects.create_user(username='zz.painel.fora', email='zz.painel.fora@exemplo-teste.local', password='S3nha!teste',
                                first_name='Fora')
AcessoVendas.objects.create(user=vend, permissoes=['modulo.ver'])
comp = Competencia.objects.create(mes=date(2026, 12, 1))
for loja_meta in (lm, lm2):
    MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar='movel', meta=D('1400'))
    MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar='fixa', meta=D('14'), nova_meta=14)
    MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar='smartphone', meta=D('2000'))
MetaConsultor.objects.create(competencia=comp, loja=lm, pilar='movel', colaborador=vend, colaborador_nome='Vera Vendedora',
                             meta=D('700'), meta_loja=D('1400'))
ca, cv, cf = Client(), Client(), Client()
ca.force_login(admin)
cv.force_login(vend)
cf.force_login(fora)


def quando(d, hora=10):
    return timezone.make_aware(datetime.combine(d, datetime.min.time()).replace(hour=hora))


def servico(v, valor, seg='CONTROLE', tipo='ALTA', nome='Controle 20GB'):
    return VendaServico.objects.create(venda=v, servico=nome, tipo_servico=tipo, segmentacao=seg, plano_novo=nome,
                                       valor_plano=D(valor), numero_acesso='27999887766')


def venda(d, setor=loja, hora=10):
    return Venda.objects.create(loja=setor, pdv_nome=setor.name, vendedor=vend, created_by=vend,
                                cliente_nome='Cliente Secreto ZZ', cliente_cpf='52998224725', data_venda=quando(d, hora))


ontem = venda(date(2026, 12, 8))
servico(ontem, '140.00')
v = venda(REF)
s_movel = servico(v, '100.00')
s_fibra = servico(v, '100.00', seg='FIBRA', nome='Vivo Fibra 500MB')
VendaProduto.objects.create(venda=v, nome_produto='Galaxy A15', categoria_slv='aparelho', valor_venda=D('1500.00'), qtde=1,
                            serial='SER-PAINEL-1')
ind.tocar()

print('Calendário D0')
cal = Calendario(REF)
t('dezembro/2026 tem 20 dias úteis (sem 24, 25 e 31/12)', cal.total == 20, cal.total)
t('D0: 9/12 é o 7º dia útil (conta o próprio dia)', cal.decorridos == 7, cal.decorridos)
t('sobram 14 dias úteis contando o dia', cal.restantes_com_hoje == 14, cal.restantes_com_hoje)

print('Acesso')
t('sem /vendas não abre o Painel', cf.get('/vendas/painel/').status_code in (302, 403))
t('sem /vendas não abre as Parciais', cf.get('/vendas/parciais/').status_code in (302, 403))
for u in ('/vendas/painel/', '/vendas/painel/resultados/', '/vendas/parciais/', '/vendas/parciais/vendedor/'):
    r = cv.get(u)
    t(f'quem só vê o módulo não abre {u} (volta para /vendas/)', r.status_code == 302 and r['Location'] == '/vendas/', r.status_code)
r = cv.get('/vendas/painel/', follow=True)
t('e vê o aviso de que é só do SUPERADMIN', 'só o SUPERADMIN' in r.content.decode())
r = cv.get('/vendas/parciais/', HTTP_X_PAINEL_PARCIAL='1')
t('atualização automática sem SUPERADMIN dá 403 em JSON', r.status_code == 403 and r.json()['ok'] is False)
t('SUPERADMIN abre o Painel', ca.get('/vendas/painel/').status_code == 200)
t('SUPERADMIN abre as Parciais', ca.get('/vendas/parciais/').status_code == 200)
r = ca.get('/vendas/')
t('abas Painel Diário e Parciais no módulo', 'Painel Diário' in r.content.decode() and '/vendas/parciais/' in r.content.decode())
t('página inexistente dá 404', ca.get('/vendas/painel/nao-existe/').status_code == 404)

print('Todas as páginas, visões e abas abrem')
erros = []
urls = []
for slug in pn.PAGINA_FN:
    base = '/vendas/painel/' if slug == 'home' else f'/vendas/painel/{slug}/'
    for vis in [k for k, _ in pn.VISOES.get(slug, [])] or ['']:
        for ver in [k for k, _ in pn.VER.get(vis if slug == 'resultados' else slug, [])] or ['']:
            urls.append(f'{base}?data={REF}&visao={vis}&ver={ver}')
    urls += [f'{base}?data={REF}&loja={L1}&pilar=movel', f'{base}?data={REF}&cn={vend.pk}', f'{base}?data={REF}&coord=SEM COORDENAÇÃO']
for aba, _rot in pc.ABAS:
    for esc in ('rede', f'l:{L1}', 'c:SEM COORDENAÇÃO'):
        urls.append(f'/vendas/parciais/?aba={aba}&data={REF}&escopo={esc}')
for pg in pc.PAGINA_FN:
    urls += [f'/vendas/parciais/{pg}/?data={REF}', f'/vendas/parciais/{pg}/?data={REF}&escopo=l:{L1}']
urls += [f'/vendas/parciais/vendedor/?data={REF}&id={vend.pk}', f'/vendas/parciais/gerentes/?data={REF}&l={L1}&de=2026-12-01&ate={REF}',
         '/vendas/parciais/coordenador/?c=SEM COORDENAÇÃO', '/vendas/parciais/metas/?ver=foco',
         '/vendas/parciais/?aba=ranking&rapido=mes&pilar=fixa', '/vendas/parciais/?aba=micro&periodo=mes&zeradas=1',
         '/vendas/parciais/?aba=meta-dia&ver=cn', '/vendas/painel/resultados/?data=2030-01-01', '/vendas/painel/?data=lixo']
vazou = []
for u in urls:
    r = ca.get(u)
    if r.status_code != 200:
        erros.append((u, r.status_code))
        continue
    html = r.content.decode()
    if 'Cliente Secreto' in html or '529.982.247-25' in html or '52998224725' in html:
        vazou.append(u)
    if '{#' in html or '{%' in html:
        erros.append((u, 'tag do template na tela'))
t(f'{len(urls)} endereços abrem sem erro', not erros, erros[:5])
t('nome e CPF do cliente não aparecem em nenhuma tela', not vazou, vazou[:5])
r = ca.get(f'/vendas/painel/resultados/?data={REF}', HTTP_X_PAINEL_PARCIAL='1')
html = r.content.decode()
t('atualização automática devolve só o miolo', html.lstrip().startswith('<div id="pnConteudo"') and '<html' not in html)
r = ca.get(f'/vendas/parciais/?data={REF}', HTTP_X_PAINEL_PARCIAL='1')
t('miolo das Parciais também', r.content.decode().lstrip().startswith('<div id="pnConteudo"'))

print('Contas do D0')
ctx = pn.Ctx(REF, Recorte(loja=L1), hoje=HOJE)
c = ctx.total()
t('móvel: real do mês = 140 (ontem) + 100 (hoje)', abs(c['movel']['real'] - 240) < 0.01, c['movel']['real'])
t('móvel: real do dia = 100', abs(c['movel']['real_dia'] - 100) < 0.01, c['movel']['real_dia'])
t('móvel: meta DU = 1400 ÷ 20 = 70', abs(c['movel']['meta_du'] - 70) < 0.01, c['movel']['meta_du'])
t('móvel: projeção = 240 ÷ 7 × 20', abs(c['movel']['proj'] - 240 / 7 * 20) < 0.01, c['movel']['proj'])
t('fixa conta em altas (1 fibra)', c['fixa']['real'] == 1, c['fixa']['real'])
t('smartphone soma o aparelho', abs(c['smartphone']['real'] - 1500) < 0.01, c['smartphone']['real'])
rede = pn.Ctx(REF, Recorte(), hoje=HOJE).total()
t('rede soma a meta das duas lojas', rede['movel']['meta'] == 2800, rede['movel']['meta'])
cn = pn.Ctx(REF, Recorte(cn=vend.pk), hoje=HOJE).total()
t('CN usa a meta dele (700)', cn['movel']['meta'] == 700, cn['movel']['meta'])

pctx = pc.PCtx(REF, Recorte(), hoje=HOJE)
md = pctx.meta_dia('loja', L1, 'movel')
t('meta do dia = (1400 − 140 até ontem) ÷ 14 = 90', abs(md - 90) < 0.01, md)
t('loja sem venda: meta do dia = 1400 ÷ 14 = 100', abs(pctx.meta_dia('loja', L2, 'movel') - 100) < 0.01)
t('rede: meta do dia soma as lojas (190)', abs(pctx.meta_dia_rec('movel') - 190) < 0.01, pctx.meta_dia_rec('movel'))
t('CN: (700 − 140) ÷ 14 = 40', abs(pctx.meta_dia('cn', vend.pk, 'movel') - 40) < 0.01, pctx.meta_dia('cn', vend.pk, 'movel'))
blocos = pc.a_campeonato(pc.PCtx(REF, Recorte(), hoje=HOJE))
camp = next(b for b in blocos if b.get('titulo') == 'Campeonato do dia')
primeira = camp['linhas'][0]['cels']
t('Campeonato: a loja que vendeu lidera com 3 gols (móvel, fixa e smartphone)',
  primeira[1]['v'] == 'ZZ PAINEL' and primeira[2]['v'] == '3', [x['v'] for x in primeira[:3]])
rk = pc.bsc_d0(pc.PCtx(REF, Recorte(), hoje=HOJE))
t('BSC D0: a loja que vendeu vem primeiro', rk and rk[0]['chave'] == L1, [r['chave'] for r in rk])

print('Tempo real')
url = f'/vendas/parciais/?aba=meta-dia&data={REF}&escopo=l:{L1}'
antes = ca.get(url).content.decode()
t('antes: móvel do dia R$ 100', 'R$ 100' in antes)
servico(v, '50.00')
depois = ca.get(url).content.decode()
t('venda nova aparece na hora (R$ 150)', 'R$ 150' in depois)
s_movel.d1_excluido = True
s_movel.save()
c = pn.Ctx(REF, Recorte(loja=L1), hoje=HOJE).total()
t('item excluído no D-1 sai da conta (240 + 50 − 100 = 190)', abs(c['movel']['real'] - 190) < 0.01, c['movel']['real'])
MetaLoja.objects.filter(competencia=comp, loja=lm, pilar='movel').update(meta=D('2000'))
ind.tocar()   # update() não dispara sinal: quem muda meta em massa troca a versão
c = pn.Ctx(REF, Recorte(loja=L1), hoje=HOJE).total()
t('meta nova vale na hora', c['movel']['meta'] == 2000, c['movel']['meta'])
r = ca.get(f'/vendas/painel/?data={REF}')
t('SUPERADMIN abre sem liberação', r.status_code == 200)

print('Tela simples')
html = r.content.decode()
t('Início mostra o semáforo dos 7 pilares', html.count('class="pn-sem-lin') == 7, html.count('class="pn-sem-lin'))
t('legenda das cores no topo', 'na meta' in html and 'perto (70% ou mais)' in html)
t('explicação de uma linha no topo', 'O resumo do mês num olhar só' in html)
html = ca.get(f'/vendas/painel/resultados/?data={REF}').content.decode()
t('cartões de pilar com "Ver detalhes"', '<summary>Ver detalhes</summary>' in html)
t('cartões dizem se vai bater a meta', 'da meta</em>' in html or 'sem meta</em>' in html)
from vendas.painel_ui import tabela as _tab  # noqa: E402
from django.template.loader import render_to_string  # noqa: E402
longa = render_to_string('vendas/painel/_blocos.html', {'blocos': [_tab('T', [('A', 'txt')], [[str(i)] for i in range(20)])]})
t('tabela longa mostra 15 linhas e o botão "Ver todas"', longa.count('pn-mais') == 5 and 'Ver todas as 20 linhas' in longa)
curta = render_to_string('vendas/painel/_blocos.html', {'blocos': [_tab('T', [('A', 'txt')], [['1'], ['2']])]})
t('tabela curta sem botão', 'data-ver-todas' not in curta)
html = ca.get(f'/vendas/parciais/?data={REF}').content.decode()
t('Parciais com explicação e legenda', 'Quanto a rede vendeu hoje' in html and 'na meta' in html)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
