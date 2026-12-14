"""Escala: lojas sem escala e a escala unida dos grupos da loja em /ponto/escala/grupos/ (11/12/2026).

Pedido: "Mostre a quantidade e quais lojas ainda Não tem escalas, e monte uma visão para ver as escalas unidas dos
grupos da mesma loja de forma dinamica interativa e moderna".

Cobre: quem conta como loja (ADABAS ou nome "Loja…"; escritório fora); loja sem grupo, com grupo sem horário, com
grupo inativo (conta como sem escala) e com escala; tamanho da equipe (PADRÃO ativo); nome sem o prefixo "Loja";
recorte pelas lojas que a pessoa vê; dados da escala unida (minutos, intervalo, folga, revezamento com a segunda da
semana 1, grupo inativo e molde fora, nenhuma consulta a mais); e a tela (cartão, botão de criar só para quem edita,
JSON da escala unida e o JS). Tudo numa transação desfeita, com cache LocMem; nada sai daqui.
"""
import json
import os
import re
import sys
from datetime import date, time

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings  # noqa: E402

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-unida'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-unida-local'},
}
django.setup()

from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import connection, transaction  # noqa: E402
from django.db.models import Prefetch  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402

from tangerino import modelos_escala  # noqa: E402
from tangerino.escala import TODAS  # noqa: E402
from tangerino.models import AcessoEscala, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa  # noqa: E402
from users.models import Sector, User  # noqa: E402

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def grupo(nome, setor, folgas=(6,), **kw):
    """seg–sáb 08:40–12:00 · 13:20–18:00 (folga nos dias de ``folgas``)."""
    g = ModeloEscala.objects.create(nome=nome, setor=setor, **kw)
    for d in range(7):
        if d in folgas:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=d, folga=True)
        else:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=d, entrada1=time(8, 40), saida1=time(12),
                                           entrada2=time(13, 20), saida2=time(18))
    return g


marcador = transaction.atomic()
marcador.__enter__()
try:
    sem_grupo = Sector.objects.create(name='Loja ZZ Unida Sem Grupo')
    vazia = Sector.objects.create(name='Loja ZZ Unida Grupo Vazio')
    inativa = Sector.objects.create(name='LOJA ZZ Unida So Inativo')
    com = Sector.objects.create(name='ZZ Unida Com Escala', adabas='ESZZ999-001')   # loja pelo ADABAS
    escritorio = Sector.objects.create(name='ZZ Unida Escritório')
    ids = {sem_grupo.pk, vazia.pk, inativa.pk, com.pk, escritorio.pk}
    mk = lambda u, h='PADRAO', s=sem_grupo, **kw: User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Unida', hierarchy=h, sector=s, **kw)
    sa = mk('zzun.super', 'SUPERADMIN', s=escritorio)
    mk('zzun.ana')
    mk('zzun.bia')
    mk('zzun.saiu', is_active=False)
    mk('zzun.chefe', 'ADMINISTRATIVO')

    g_vazio = ModeloEscala.objects.create(nome='ZZ Vazio', setor=vazia)
    ModeloEscalaDia.objects.create(modelo=g_vazio, dia_semana=0, folga=True)
    grupo('ZZ Inativo', inativa, inativo=True)
    g1 = grupo('ZZ Turno 1', com, folgas=(1, 6))
    ModeloEscalaDia.objects.filter(modelo=g1, dia_semana=0).update(entrada2=None, saida2=None, saida1=time(18),
                                                                   intervalo_inicio=time(12), intervalo_fim=time(13))
    g2 = grupo('ZZ Turno 2', com, folgas=(2, 6), semanas=2, ciclo_inicio=date(2026, 12, 9))   # quarta → segunda 07/12
    ModeloEscalaDia.objects.create(modelo=g2, semana=2, dia_semana=0, entrada1=time(10), saida1=time(19))
    molde = grupo('ZZ Molde', None)
    p1 = mk('zzun.caio', s=com)
    p2 = mk('zzun.duda', s=com)
    ModeloEscalaPessoa.objects.create(colaborador=p2, modelo=g1)
    ModeloEscalaPessoa.objects.create(colaborador=p1, modelo=g1)

    print('== LOJAS SEM ESCALA ==')
    r = modelos_escala.lojas_sem_escala(ids)
    por_loja = {x['loja'].pk: x for x in r['sem']}
    t('escritório não é loja; 4 lojas contadas', r['total'] == 4, r['total'])
    t('loja com grupo e horário tem escala', com.pk not in por_loja and r['com'] == 1)
    t('loja sem grupo → "sem_grupo"', por_loja.get(sem_grupo.pk, {}).get('situacao') == 'sem_grupo')
    t('grupo só com folga → "sem_horario"', por_loja.get(vazia.pk, {}).get('situacao') == 'sem_horario'
      and por_loja[vazia.pk]['grupos'] == 1)
    t('só grupo inativo → sem escala ("sem_grupo")', por_loja.get(inativa.pk, {}).get('situacao') == 'sem_grupo')
    t('equipe = PADRÃO ativo da loja (2; inativo e ADMINISTRATIVO fora)', por_loja[sem_grupo.pk]['equipe'] == 2,
      por_loja[sem_grupo.pk]['equipe'])
    t('nome sem o prefixo "Loja" (qualquer caixa)', por_loja[sem_grupo.pk]['nome'] == 'ZZ Unida Sem Grupo'
      and por_loja[inativa.pk]['nome'] == 'ZZ Unida So Inativo')
    t('contagens e porcentagem', r['n_sem_grupo'] == 2 and r['n_sem_horario'] == 1 and r['pct'] == 25, r)
    t('recorte: só as lojas que a pessoa vê', modelos_escala.lojas_sem_escala({vazia.pk})['total'] == 1)
    t('sem loja nenhuma: nada', modelos_escala.lojas_sem_escala(set())['total'] == 0)
    rede = modelos_escala.lojas_sem_escala(TODAS)
    t('rede: as lojas novas entram na conta', {sem_grupo.pk, vazia.pk, inativa.pk} <= {x['loja'].pk for x in rede['sem']}
      and escritorio.pk not in {x['loja'].pk for x in rede['sem']})

    print('== DADOS DA ESCALA UNIDA ==')
    qs = (ModeloEscala.objects.filter(pk__in=[g1.pk, g2.pk, g_vazio.pk, molde.pk]).select_related('setor')
          .prefetch_related(Prefetch('dias', queryset=ModeloEscalaDia.objects.order_by('dia_semana')),
                            Prefetch('pessoas', queryset=ModeloEscalaPessoa.objects.select_related('colaborador'))))
    lista = list(qs) + list(ModeloEscala.objects.filter(nome='ZZ Inativo').prefetch_related('dias', 'pessoas'))
    with CaptureQueriesContext(connection) as consultas:
        dados = modelos_escala.dados_visao_unida(lista)
    t('nenhuma consulta a mais', len(consultas) == 0, len(consultas))
    por_id = {d['id']: d for d in dados}
    t('inativo, molde e grupo sem horário ficam fora', set(por_id) == {g1.pk, g2.pk}, set(por_id))
    d1 = por_id[g1.pk]
    t('dois turnos em minutos', d1['dias']['1']['2'] == {'t': [[520, 720], [800, 1080]], 'i': None}, d1['dias']['1'].get('2'))
    t('turno único com intervalo principal', d1['dias']['1']['0'] == {'t': [[520, 1080]], 'i': [720, 780]}, d1['dias']['1'].get('0'))
    t('folga não vem (ter e dom)', '1' not in d1['dias']['1'] and '6' not in d1['dias']['1'])
    t('pessoas e membros em ordem', d1['pessoas'] == 2 and d1['membros'] == ['Caio Unida', 'Duda Unida'], d1['membros'])
    t('loja, cor e carga', d1['loja'] == com.pk and d1['loja_nome'] == com.name and d1['cor'].startswith('#')
      and d1['horas'] == round(g1.horas_semana, 1))
    d2 = por_id[g2.pk]
    t('revezamento: 2 semanas e a segunda-feira da semana 1', d2['semanas'] == 2 and d2['ciclo'] == '2026-12-07', d2['ciclo'])
    t('semana 2 só com a segunda 10–19', d2['dias'].get('2') == {'0': {'t': [[600, 1140]], 'i': None}}, d2['dias'].get('2'))
    t('sem ciclo: segunda da referência', d1['ciclo'] == '2026-01-05' and d1['semanas'] == 1, d1['ciclo'])
    json.dumps(dados)
    t('vira JSON', True)

    print('== TELA ==')
    cs = Client()
    cs.force_login(sa)
    resp = cs.get(f'/ponto/escala/grupos/?loja={com.pk}')
    html = resp.content.decode()
    t('abre', resp.status_code == 200, resp.status_code)
    geral = cs.get('/ponto/escala/grupos/').content.decode()   # com uma loja filtrada, o aviso da rede não aparece
    t('com loja filtrada: sem o aviso das lojas sem escala', 'data-lojas-sem-escala' not in html)
    html, html_loja = geral, html
    t('cartão das lojas sem escala', 'data-lojas-sem-escala' in html and 'ZZ Unida Sem Grupo' in html
      and f'data-loja-sem-escala="{escritorio.pk}"' not in html)
    t('SUPERADMIN cria grupo na loja sem grupo', f'/ponto/escala/grupos/novo/?loja={sem_grupo.pk}' in html)
    t('loja com grupo sem horário leva para os grupos dela', f'href="?loja={vazia.pk}" class="se-ver"' in html)
    html = html_loja
    m = re.search(r'<script id="euDados" type="application/json">(.*?)</script>', html, re.S)
    unida = json.loads(m.group(1)) if m else []
    t('JSON da escala unida só com a loja filtrada', m and {d['id'] for d in unida} == {g1.pk, g2.pk}, [d['id'] for d in unida])
    t('a escala unida abre na loja filtrada e com a data de hoje', f'data-loja="{com.pk}"' in html and 'data-hoje="' in html)
    t('JS e CSS da escala unida', 'tangerino/escala_unida.js' in html and 'tangerino/escala_unida.css' in html)
    t('sem comentário vazando', '{#' not in html)

    x = mk('zzun.liberada', s=vazia)
    ac = AcessoEscala.objects.create(user=x, permissoes=['grupos.ver'], alcance=AcessoEscala.LOJAS)
    ac.lojas.set([sem_grupo, vazia])
    cx = Client()
    cx.force_login(x)
    h = cx.get('/ponto/escala/grupos/').content.decode()
    nomes = re.findall(r'data-loja-sem-escala="(\d+)"', h)
    t('quem vê duas lojas só vê essas duas', sorted(map(int, nomes)) == sorted([sem_grupo.pk, vazia.pk]), nomes)
    t('só ver: sem botão de criar', f'/ponto/escala/grupos/novo/?loja={sem_grupo.pk}' not in h)
    t('2 de 2 sem escala', '2 de 2 lojas ainda sem escala' in h)
    t('sem grupo com horário visível: sem escala unida', 'id="euDados"' not in h)
    r = cs.get('/ponto/escala/grupos/?loja=moldes')
    t('moldes: sem o cartão das lojas', r.status_code == 200 and 'data-lojas-sem-escala' not in r.content.decode())
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
