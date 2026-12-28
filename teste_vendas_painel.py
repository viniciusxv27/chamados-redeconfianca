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
from django.core.cache import cache  # noqa: E402
from vendas.models import AcessoVendas, LiberacaoPainel, Venda, VendaProduto, VendaServico  # noqa: E402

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
TELAS_PAINEL = ('/vendas/painel/', '/vendas/painel/resultados/', '/vendas/parciais/', '/vendas/parciais/vendedor/')
t('28/12/2026: liberado para todos, quem vê o módulo abre as duas', all(cv.get(u).status_code == 200 for u in TELAS_PAINEL))
LiberacaoPainel.objects.create(pk=1, cargos=[])   # o SUPERADMIN tirou de todos
cache.clear()
for u in TELAS_PAINEL:
    r = cv.get(u)
    t(f'tirado de todos: quem só vê o módulo não abre {u} (volta para /vendas/)', r.status_code == 302 and r['Location'] == '/vendas/', r.status_code)
r = cv.get('/vendas/painel/', follow=True)
t('e vê o aviso de que não está liberado', 'não estão liberados para o seu usuário' in r.content.decode())
r = cv.get('/vendas/parciais/', HTTP_X_PAINEL_PARCIAL='1')
t('atualização automática sem liberação dá 403 em JSON', r.status_code == 403 and r.json()['ok'] is False)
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
    # 15/12/2026: o CPF/CNPJ entrou só nas consultas venda a venda do Painel; o nome, em lugar nenhum.
    com_cpf = u.startswith(('/vendas/painel/consultar/', '/vendas/painel/conferencia/'))
    if 'Cliente Secreto' in html or (not com_cpf and ('529.982.247-25' in html or '52998224725' in html)):
        vazou.append(u)
    if '{#' in html or '{%' in html:
        erros.append((u, 'tag do template na tela'))
t(f'{len(urls)} endereços abrem sem erro', not erros, erros[:5])
t('nome do cliente em nenhuma tela; CPF só em Consultar Vendas e na Conferência D-1', not vazou, vazou[:5])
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

print('Tempo real')
url = f'/vendas/parciais/?aba=resultados&data={REF}&escopo=l:{L1}'
antes = ca.get(url).content.decode()
t('antes: móvel do dia R$ 100', 'R$ 100,00' in antes and 'R$ 150,00' not in antes)
servico(v, '50.00')
depois = ca.get(url).content.decode()
t('venda nova aparece na hora (R$ 150)', 'R$ 150,00' in depois)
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
t('Início mostra os 7 pilares no anel', html.count('pathLength="70"') == 7, html.count('pathLength="70"'))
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
t('Parciais com explicação do que se clica', 'Clique numa loja' in html)

print('Visual de 22/12/2026: sem menus em cima, capa de BI e Parciais como no painel antigo')
capa = ca.get(f'/vendas/painel/?data={REF}')
telas = {'capa': capa.content.decode(), 'página do painel': ca.get(f'/vendas/painel/resultados/?data={REF}').content.decode(), 'parciais': html}
for nome, h in telas.items():
    t(f'{nome}: sem o menu do módulo e sem o das páginas', not any(x in h for x in ('class="vd-topo"', 'class="vd-doca"', 'mm-nav', 'pbi-paginas')))
t('a troca de página ficou no botão "Páginas"', all('class="bi-troca"' in telas[k] and '/vendas/painel/evolutivo/' in telas[k] for k in ('capa', 'página do painel')))
ini = capa.context['inicio']
t('capa: um ponto por dia do mês e o futuro sem clique', len(ini['dias']) == 31 and ini['dias'][8]['ref'] and ini['dias'][8]['href'] and ini['dias'][9]['futuro'] and not ini['dias'][9]['href'])
t('capa: a barra do dia leva ao painel daquela data', 'data=2026-12-08' in ini['dias'][7]['href'], ini['dias'][7]['href'])
t('capa: sete pedaços no anel', len(ini['anel']) == 7)
h = telas['capa']   # 28/12/2026: saíram os cards "Serviços" e "Produtos" e os botões das páginas subiram para o lugar deles
t('capa: sem os cards de Serviços e de Produtos', 'bi-parte' not in h and '<h3>Serviços</h3>' not in h and '<h3>Produtos</h3>' not in h and 'partes' not in ini)
t('capa: os botões das páginas vêm logo depois da receita e dos pilares', h.index('bi-saude') < h.index('class="bi-paginas"') < h.index('bi-vinheta"'))
vin = {q['k']: q for q in ini['vinheta']}
t('capa: a loja que vendeu lidera e o clique filtra a loja', vin['mes']['linhas'][0]['nome'] == 'ZZ PAINEL' and f'loja={L1}' in vin['mes']['linhas'][0]['href'], vin['mes']['linhas'][:1])
ini = ca.get(f'/vendas/painel/?data={REF}&loja={L1}').context['inicio']
vin = {q['k']: q for q in ini['vinheta']}
t('capa filtrada numa loja: a lista vira a dos CNs dela', vin['mes']['sub'].startswith('CNs') and f'cn={vend.pk}' in vin['mes']['linhas'][0]['href'], vin['mes']['linhas'][:1])
t('Parciais: saíram Microindicadores, BSC D0 e Dias Zerados (a Meta Dia voltou em 28/12)', not {'micro', 'bsc', 'zerados'} & {a for a, _r in pc.ABAS}
  and not any(x in html for x in ('Microindicadores', 'BSC D0', 'Dias Zerados')) and 'Meta Dia' in html, pc.ABAS)
r = ca.get(f'/vendas/parciais/?aba=micro&data={REF}')
t('endereço antigo de aba que saiu cai em Resultados', r.status_code == 200 and r.context['aba_atual'] == pc.ABAS[0][0], r.context['aba_atual'])
r = ca.get(f'/vendas/parciais/?data={REF}&cns={L1}&pilar=movel')
t('clicar na loja traz os consultores dela', r.status_code == 200 and 'VERA' in r.content.decode().upper() and '<html' not in r.content.decode())

print('Tela inicial de Vendas: tudo se clica')
html = ca.get('/vendas/').content.decode()
t('dias, listas e ranking abrem a gaveta', html.count('data-gaveta-so="#vdLista"') >= 32 and 'id="vdLista"' in html, html.count('data-gaveta-so="#vdLista"'))
nome = VendaProduto.objects.filter(venda=v).values_list('nome_produto', flat=True).first()
r = ca.get('/vendas/', {'item': nome})
achadas = {x.pk for x in r.context['vendas']}
t('o filtro por produto traz só as vendas dele', v.pk in achadas and not achadas - set(VendaProduto.objects.filter(nome_produto=nome).values_list('venda_id', flat=True)))
t('e o filtro fica marcado na tela', 'class="vdx-ativo"' in r.content.decode())
t('produto que não existe não traz venda', not list(ca.get('/vendas/', {'item': 'ZZ NÃO EXISTE'}).context['vendas']))

print('Lista do Painel Diário (15/12/2026)')
import io  # noqa: E402
import re  # noqa: E402
from fibras.models import Fibra  # noqa: E402
from quadro_hc.models import MetaProporcional  # noqa: E402
from vendas import painel_ui as ui  # noqa: E402


def blocos_de(slug, visao='', rec=None, **k):
    return pn.PAGINA_FN[slug](pn.Ctx(REF, rec or Recorte(), hoje=HOJE, **k), visao)


def tab(blocos, inicio):
    return next(b for b in blocos if b['tipo'] == 'tabela' and b['titulo'].startswith(inicio))


def cel(tb, nome, coluna):
    i = next(i for i, c in enumerate(tb['cols']) if c['rot'] == coluna)
    return next(l['cels'][i] for l in tb['linhas'] if any(c['v'].startswith(nome) for c in l['cels'][:2]))


resumidos = [u for u in urls if re.search(r'R\$ [\d.,]+ (mil|mi)\b', ca.get(u).content.decode())]
t('valor por extenso em todas as telas (nunca "R$ 20 mil")', not resumidos and ui.brl(20000) == 'R$ 20.000,00', resumidos[:3])
sem_centavos = {u: x[:3] for u in urls if (x := re.findall(r'R\$ -?[\d.]+(?![\d.]*,\d\d)', ca.get(u).content.decode()))}
t('todo valor em R$ mostra os centavos, em todas as telas', not sem_centavos and ui.brl(1234.5) == 'R$ 1.234,50'
  and ui.brl(0) == 'R$ 0,00' and ui.val('movel', 1000) == 'R$ 1.000,00' and ui.val('fixa', 1000) == '1.000', list(sem_centavos.items())[:3])
graf = ui.svg_linhas('Receita', ['nov/26', 'dez/26'], [('Seguro', [10, 3144.4]), ('SVA', [20, 3142.35]), ('Móvel', [30, 24427.53])])
alturas = sorted(float(y) for y in re.findall(r'y="([\d.]+)" text-anchor="end" class="rot"', str(graf['svg'])))
t('gráfico: valores próximos no fim das linhas não ficam um em cima do outro',
  len(alturas) == 3 and all(b - a >= 13.9 for a, b in zip(alturas, alturas[1:])), alturas)
html = ca.get(f'/vendas/painel/resultados/?data={REF}').content.decode()
t('filtros sempre à vista, sem "Mais filtros"', 'Mais filtros' not in html and 'pn-mais-filtros' not in html
  and all(f'name="{n}"' in html for n in ('data', 'coord', 'loja', 'cn')))
t('o card "Metas carregadas" saiu', 'carregadas' not in html)
t('Resultados: projeção em R$ e em % da meta', 'Projeção da receita de serviços' in html and 'Projeção × meta de produtos' in html)
html = ca.get(f'/vendas/painel/resultados/?data={REF}&visao=cn&ver=proj').content.decode()
t('Resultados: a tabela do consultor também em projeção (R$ em cima, % embaixo)', 'class="pn-l1">R$ ' in html)
inicio = [b.get('titulo') for b in blocos_de('home')]
t('Início: serviços e produtos separados', 'Serviços' in inicio and 'Produtos' in inicio and inicio.index('Serviços') < inicio.index('Produtos'))
k = {i['rot']: i['val'] for b in blocos_de('home') if b['tipo'] == 'kpis' for i in b['itens']}
num_de = lambda s: int(re.sub(r'\D', '', s))  # noqa: E731
t('Início: serviços + produtos = receita total do mês',
  abs(num_de(k['Receita de serviços no mês']) + num_de(k['Receita de produtos no mês']) - num_de(k['Receita no mês'])) <= 1, k)

# alinhamento: mesma largura por pilar em qualquer tabela; sem meta de fixa = "-"
tb = tab(blocos_de('resultados', 'cn'), 'Detalhado')
t('loja sem meta no pilar mostra "-" e a coluna continua lá', cel(tb, 'VERA', 'Fixa')['v'] == '-' and len(tb['larg']) == len(tb['cols'])
  and all(len(l['cels']) == len(tb['cols']) for l in tb['linhas']))
t('nome do CN à esquerda e o número no centro', tb['linhas'][0]['cels'][0].get('al') == 'esq' and not tb['linhas'][0]['cels'][-1].get('al'))

# BSC
bsc = blocos_de('bsc', 'cn')
t('todo BSC tem pódio', all(any(b['tipo'] == 'podio' for b in blocos_de('bsc', v)) for v in ('cn', 'loja', 'coordenacao')))
tb = tab(bsc, 'BSC Consultor')
t('BSC do CN tem a loja do vendedor', cel(tb, 'VERA', 'Loja')['v'] == 'ZZ PAINEL', cel(tb, 'VERA', 'Loja'))
t('cada pilar mostra o peso com e sem fibra', next(c for c in tb['cols'] if c['rot'] == 'Fixa')['sub'] == 'c/ fibra 32%\ns/ fibra 0%')
t('sem todos os microindicadores, sem estrela', 'estrela' not in cel(tb, 'VERA', 'Consultor'))
so_todos = [{'micros': list(q)[:1], 'vend': vend.pk} for _r, q in ind.MICROS_ELEGIVEL]


class CtxFalso:
    fs_mes = so_todos

    @staticmethod
    def chave(_n):
        return lambda f: f['vend']


t('quem vendeu os 6 microindicadores ganha a estrela', len(pn.micros_do_mes(CtxFalso, 'cn')[vend.pk]) == len(ind.MICROS_ELEGIVEL) == 6)
est = pn._tabela_bsc('x', pn.ranking_bsc(pn.Ctx(REF, Recorte(), hoje=HOJE), 'cn'), lojas_de={}, estrelas={vend.pk})
t('a estrela vem depois do nome', 'VERA VENDEDORA <i class="fas fa-star' in render_to_string('vendas/painel/_blocos.html', {'blocos': [est]}))

# Matinal
rede_m, loja_m = blocos_de('matinal'), blocos_de('matinal', rec=Recorte(loja=L1))
partes = [b['titulo'] for b in loja_m if b['tipo'] == 'secao']
t('Matinal com todas as visões', partes == ['BSC', 'Resumo estratégico', 'Atingimento por pilar', 'Desempenho por CN', 'Zerados',
                                            'Produtividade', 'Desafio'], partes)
t('Matinal da rede compara lojas; com a loja escolhida, os CNs dela',
  any('ZZ PAINEL DOIS' in str(b) for b in rede_m) and any(b['tipo'] == 'bsc_loja' and b['lugar'] == '1º de 2 lojas' for b in loja_m)
  and 'VERA VENDEDORA' in str(tab(loja_m, '1 ·')['linhas']))
html = ca.get(f'/vendas/painel/matinal/?data={REF}').content.decode()
t('Matinal tem o filtro de loja', 'name="loja"' in html)
t('Matinal: o D-1 é o dia anterior (140 vendidos em 08/12)', cel(tab(loja_m, 'Como está'), 'Móvel', 'Vendido no D-1')['v'] == 'R$ 140,00',
  cel(tab(loja_m, 'Como está'), 'Móvel', 'Vendido no D-1'))

# Zerados D-1
t('Zerados: "D-1" no lugar de "Dia"', dict(pn.VISOES['zerados'])['dia'] == 'D-1')
t('e mostra o dia anterior: vendeu móvel em 08/12, smartphone não',
  cel(tab(blocos_de('zerados', 'dia'), 'Pilares'), 'VERA', 'Móvel')['cls'] == 'at-ok'
  and cel(tab(blocos_de('zerados', 'dia'), 'Pilares'), 'VERA', 'Smartphones')['v'] == 'Sem vendas')
t('D-1 de segunda-feira é o sábado', pn.Ctx(date(2026, 12, 14), Recorte(), hoje=HOJE).d1 == date(2026, 12, 12))

# Conferência D-1 e Consultar Vendas
for slug, visao in (('consultar', 'servicos'), ('consultar', 'produtos'), ('conferencia', 'consultar-servicos')):
    tb = next(b for b in blocos_de(slug, visao) if b['tipo'] == 'tabela')
    rots = [c['rot'] for c in tb['cols']]
    t(f'{slug}/{visao}: nº da venda primeiro, CPF/CNPJ e sem "Status D-1"', rots[0] == 'Nº venda' and 'CPF/CNPJ' in rots
      and 'Status D-1' not in rots and '529.982.247-25' in str(tb['linhas']), rots)
t('CNPJ com pontuação', ui.documento('12345678000195') == '12.345.678/0001-95' and ui.documento('') == '-')

# Oportunidade
t('o botão Oportunidade saiu do menu e o endereço antigo mostra o Attach',
  not any(s == 'oportunidade' for _t, ps in pn.SECOES for s, _r, _i in ps)
  and 'Attach · Painel Diário' in ca.get('/vendas/painel/oportunidade/').content.decode())

# Detalhado
tb = tab(blocos_de('detalhado', 'loja'), 'Móvel')
pai = next(l for l in tb['linhas'] if l['cels'][0]['v'] == 'ZZ PAINEL')
filho = next(l for l in tb['linhas'] if l.get('pai') and l['cels'][0]['v'] == 'VERA VENDEDORA')
t('Detalhado: o CN fica dentro da loja dele', pai['abre'] == filho['pai'] and tb['linhas'].index(filho) == tb['linhas'].index(pai) + 1)
html = ca.get(f'/vendas/painel/detalhado/?data={REF}').content.decode()
t('CN fechado até clicar no + da loja', f'data-abre="{pai["abre"]}" aria-expanded="false"' in html
  and f'data-pai="{pai["abre"]}" hidden' in html)
t('com a loja no filtro, os CNs já vêm abertos', f'data-pai="{pai["abre"]}">' in ca.get(f'/vendas/painel/detalhado/?data={REF}&loja={L1}').content.decode())
t('link antigo "Por CN" continua abrindo', ca.get(f'/vendas/painel/detalhado/?data={REF}&visao=cn').status_code == 200)

# Detalhado Fixas: canceladas pelo número da ordem
s_fibra.numero_ordem = '8112345678B'
s_fibra.save()
fib = Fibra.objects.create(data_da_venda=REF, ordem_vinculada='8112345678', status='pendente_retencao', cpf='52998224725',
                           cliente='Cliente Secreto ZZ')
ind.tocar()
tb = tab(blocos_de('detalhado-fixas', 'loja'), 'Detalhado Fixas')
t('fibra ativa não conta como cancelada', cel(tb, 'ZZ PAINEL', 'Canceladas')['v'] == '0', cel(tb, 'ZZ PAINEL', 'Canceladas'))
Fibra.objects.filter(pk=fib.pk).update(status='cancelado')
ind.tocar()
tb = tab(blocos_de('detalhado-fixas', 'loja'), 'Detalhado Fixas')
t('cancelada no Fibras: quantidade e receita aparecem', cel(tb, 'ZZ PAINEL', 'Canceladas')['v'] == '1'
  and cel(tb, 'ZZ PAINEL', 'Receita cancelada')['v'] == 'R$ 100,00')
t('e o total de altas e a receita não mudam', cel(tb, 'ZZ PAINEL', 'Total altas')['v'] == '1' and cel(tb, 'ZZ PAINEL', 'Receita')['v'] == 'R$ 100,00')

# Novatos (18/12/2026): a meta é a proporção do Quadro de HC (MetaProporcional), não o percentual da divisão
User.objects.filter(pk=vend.pk).update(admission_date=date(2026, 11, 20))


def meta_novato():
    ind.tocar()
    return cel(tab(blocos_de('novatos'), 'Novatos'), 'VERA', 'Meta')['v']


metas = [meta_novato()]
for pct_, modo in ((80, ''), (60, ''), (100, 'SEM_META'), (100, 'PROPORCIONAL')):
    MetaProporcional.objects.update_or_create(colaborador=vend, defaults={'percentual': pct_, 'modo': modo,
                                                                         'dias_uteis': 10, 'dias_uteis_mes': 20})
    metas.append(meta_novato())
t('Novatos: 100% (nada no quadro), 80%, 60%, sem meta e P (proporcional)', metas == ['100%', '80%', '60%', 'Sem meta', 'P'], metas)
MetaConsultor.objects.filter(colaborador=vend).update(percentual=45)
t('a divisão da Gestão de Metas não muda a coluna', meta_novato() == 'P')
MetaProporcional.objects.filter(colaborador=vend).delete()
MetaConsultor.objects.filter(colaborador=vend).update(percentual=100)

# PDF
import pdfplumber  # noqa: E402
falhas_pdf = []
for u in urls:
    r = ca.get(u + '&formato=pdf')
    if r.status_code != 200 or not r.content.startswith(b'%PDF') or r['Content-Type'] != 'application/pdf':
        falhas_pdf.append((u, r.status_code))
t(f'Exportar PDF funciona nos {len(urls)} endereços', not falhas_pdf, falhas_pdf[:3])
r = ca.get(f'/vendas/painel/detalhado/?data={REF}&formato=pdf')
with pdfplumber.open(io.BytesIO(r.content)) as pdf:
    txt = '\n'.join(p.extract_text() for p in pdf.pages)
    cortado = [c for p in pdf.pages for c in p.chars if c['x1'] > p.width - 8 or c['x0'] < 8 or c['bottom'] > p.height]
    t('PDF em A4 deitado e nada cortado', pdf.pages[0].width > pdf.pages[0].height and not cortado)
t('PDF do Detalhado traz os CNs mesmo fechados na tela', 'VERA VENDEDORA' in txt and 'Faltam' in txt)
longa = ui.tabela('T', [('Nome', 'txt'), ('N', 'num')], [[f'LINHA {i:03d}', str(i)] for i in range(300)])
from vendas.painel_pdf import montar  # noqa: E402
with pdfplumber.open(io.BytesIO(montar({'blocos': [longa], 'ref': REF, 'titulo': 'T'}))) as pdf:
    txt = '\n'.join(p.extract_text() for p in pdf.pages)
t('PDF com todas as linhas da tabela longa (300)', all(f'LINHA {i:03d}' in txt for i in range(300)))
t('o PDF segue o acesso da tela', cv.get('/vendas/painel/detalhado/?formato=pdf').status_code == 302)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
