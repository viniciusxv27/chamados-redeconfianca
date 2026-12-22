"""Escala: a semana (/ponto/escala/) e os grupos (/ponto/escala/grupos/) batendo, com a carga da loja (14/12/2026).

Pedido: "Esse é o modelo antigo, adapte as regras dos horarios de 40h e 42h semanais, e pegue tudo que foi criado nessa
parte e jogue para /ponto/escala/grupos/, visando organizar a escala e bater, tanto para quem ve em uma visao e em outra".

Semanas usadas: 11/01/2027 (sem feriado) e 21/12/2026 (Natal na sexta). Banco real numa transação desfeita, cache
LocMem; nada sai daqui.
"""
import json
import os
import re
import sys
from datetime import date, time, timedelta

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings  # noqa: E402

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-uni'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-uni-local'},
}
django.setup()

from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from tangerino import escala_unificada as eu  # noqa: E402
from tangerino import modelos_escala  # noqa: E402
from tangerino.models import Escala, EscalaDia, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa  # noqa: E402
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


SEM = date(2027, 1, 11)
NATAL = date(2026, 12, 21)
DIA = ('08:00', '12:00', '13:00', '17:00')          # 8h
DIA_SP = ('08:00', '12:00', '13:00', '17:24')       # 8h24
CAMPOS = ('entrada', 'saida_almoco', 'volta_almoco', 'saida')


def post(uid, dias, segunda=SEM):
    """``dias``: 7 itens — 4 horários, 'FOLGA', 'FERIADO' ou None (em branco)."""
    d = {f'{"avulsa" if str(uid).startswith("a") else "colaborador"}': str(uid).lstrip('a'), 'inicio': segunda.isoformat()}
    for i, x in enumerate(dias):
        iso = (segunda + timedelta(days=i)).isoformat()
        d[f'tipo_{uid}_{iso}'] = x if isinstance(x, str) else ('TRABALHO' if x else '')
        if isinstance(x, tuple):
            d.update({f'{c}_{uid}_{iso}': h for c, h in zip(CAMPOS, x)})
    return d


def gravar(pessoa, dias, segunda=SEM, **kw):
    e = Escala.objects.create(colaborador=pessoa, semana_inicio=segunda, **kw)
    for i, x in enumerate(dias):
        if x is None:
            continue
        hor = dict(zip(CAMPOS, (time.fromisoformat(h) for h in x))) if isinstance(x, tuple) else {}
        EscalaDia.objects.create(escala=e, data=segunda + timedelta(days=i), folga=x == 'FOLGA', feriado=x == 'FERIADO', **hor)
    return e


CHEIA = [DIA] * 5 + ['FOLGA'] * 2
marcador = transaction.atomic()
marcador.__enter__()
try:
    es = Sector.objects.create(name='Loja ZZ Uni ES', adabas='ESD0996-001')
    sp = Sector.objects.create(name='Loja ZZ Uni SP', adabas='SP0996-001')
    livre = Sector.objects.create(name='ZZ Uni Escritorio')

    def mk(u, h='PADRAO', s=es):
        return User.objects.create_user(username=f'zzun.{u}', email=f'zzun.{u}@exemplo-teste.local', password='S3nha!teste',
                                        first_name=u.title(), last_name='Unificada', hierarchy=h, sector=s)
    ger = mk('gerente')
    ger.communication_groups.add(CommunicationGroup.objects.get_or_create(name='GERENTES')[0])
    ana, bia, caio, duda, eva = (mk(u) for u in ('ana', 'bia', 'caio', 'duda', 'eva'))
    paulo, lia, sa = mk('paulo', s=sp), mk('lia', s=livre), mk('super', 'SUPERADMIN')
    cs, cg = Client(), Client()
    cs.force_login(sa)
    cg.force_login(ger)

    def salvar(uid, dias, segunda=SEM, c=cs):
        return c.post('/ponto/escala/salvar/', post(uid, dias, segunda), follow=True).content.decode()

    def minutos(p, segunda=SEM):
        e = Escala.objects.filter(colaborador=p, semana_inicio=segunda).first()
        return sum(d.minutos for d in e.dias.all()) if e else None

    print('— Carga ao salvar')
    salvar(ana.pk, CHEIA)
    t('ES com 40h salva, e a meta é 40h', minutos(ana) == 2400 and Escala.objects.get(colaborador=ana, semana_inicio=SEM).meta_minutos == 2400)
    h = salvar(ana.pk, [DIA_SP] * 5 + ['FOLGA'] * 2)
    t('ES com 42h não salva', minutos(ana) == 2400 and 'Não salvei' in h and '2h a mais que as 40h' in h)
    t('ES com 32h e nada em branco: o gerente não salva', '8h a menos' in salvar(ana.pk, [DIA] * 4 + ['FOLGA'] * 3, c=cg) and minutos(ana) == 2400)
    salvar(bia.pk, [DIA, DIA, None, None, None, None, None])
    t('semana ainda em montagem (dias em branco) salva', minutos(bia) == 960)
    salvar(caio.pk, ['FOLGA'] * 7)
    t('semana toda de folga (férias) salva', minutos(caio) == 0)
    salvar(paulo.pk, [DIA_SP] * 5 + ['FOLGA'] * 2)
    t('SP com 42h salva', minutos(paulo) == 2520)
    h = salvar(paulo.pk, CHEIA)
    t('SP com 40h: o SUPERADMIN salva abaixo da carga, com aviso (22/12/2026)', 'Salvei abaixo da carga' in h
      and 'Paulo Unificada: 40h de 42h' in h and minutos(paulo) == 2400, minutos(paulo))
    salvar(paulo.pk, [DIA_SP] * 5 + ['FOLGA'] * 2)
    salvar(lia.pk, [DIA_SP] * 5 + ['FOLGA'] * 2)
    t('setor sem estado segue como era', minutos(lia) == 2520)
    salvar(duda.pk, [DIA_SP] * 5 + ['FOLGA'] * 2, date(2026, 12, 7))
    t('semana de antes da regra segue como era', minutos(duda, date(2026, 12, 7)) == 2520)
    d = post(ana.pk, [DIA_SP] * 5 + ['FOLGA'] * 2)
    d['colaborador'] = [str(ana.pk), str(eva.pk)]
    d.update({k: v for k, v in post(eva.pk, CHEIA).items() if k.startswith(('tipo', *CAMPOS))})
    cs.post('/ponto/escala/salvar/', d)
    t('numa leva, só a pessoa errada fica de fora', minutos(ana) == 2400 and minutos(eva) == 2400)

    print('— Feriado')
    for nome, dias, vale in (('feriado marcado: 32h', [DIA] * 4 + ['FERIADO', 'FOLGA', 'FOLGA'], True),
                             ('feriado marcado e 40h nos outros dias', [DIA] * 4 + ['FERIADO', DIA, 'FOLGA'], True),
                             ('folga no dia do feriado: 32h', [DIA] * 4 + ['FOLGA'] * 3, True),
                             ('feriado marcado e 24h', [DIA] * 3 + ['FOLGA', 'FERIADO', 'FOLGA', 'FOLGA'], False),
                             ('trabalhou no feriado: 40h', CHEIA, True)):
        Escala.objects.filter(colaborador=ana, semana_inicio=NATAL).delete()
        salvar(ana.pk, dias, NATAL, c=cg)
        t(nome + (' salva' if vale else ' não salva'), (minutos(ana, NATAL) is not None) == vale, minutos(ana, NATAL))

    print('— Abaixo da carga: coordenador sim, gerente não (22/12/2026)')
    from quadro_hc.models import Carteira
    coord = mk('coord', s=livre)
    Carteira.objects.create(nome='ZZ Uni Carteira', coordenador=coord).lojas.add(es)
    cc = Client()
    cc.force_login(coord)
    Escala.objects.filter(colaborador=ana, semana_inicio=NATAL).delete()
    FOLGA_A_MAIS = [DIA] * 3 + ['FOLGA', 'FERIADO', 'FOLGA', 'FOLGA']          # 24h numa semana de feriado (32h)
    t('o gerente não salva a folga a mais', 'Não salvei' in salvar(ana.pk, FOLGA_A_MAIS, NATAL, c=cg)
      and minutos(ana, NATAL) is None)
    h = salvar(ana.pk, FOLGA_A_MAIS, NATAL, c=cc)
    t('o coordenador da carteira salva abaixo da carga', minutos(ana, NATAL) == 1440, minutos(ana, NATAL))
    t('e a tela avisa que ficou abaixo', 'Salvei abaixo da carga' in h and 'Ana Unificada: 24h de 32h' in h)
    t('a meta gravada continua a da loja (o alerta mostra a falta)',
      Escala.objects.get(colaborador=ana, semana_inicio=NATAL).meta_minutos == 1920)
    t('acima da carga o coordenador também não salva', 'a mais' in salvar(ana.pk, [DIA_SP] * 5 + ['FOLGA'] * 2, NATAL, c=cc)
      and minutos(ana, NATAL) == 1440)
    t('coordenador de outra carteira não salva nesta loja', minutos(paulo) == 2520
      and (salvar(paulo.pk, CHEIA, c=cc) or True) and minutos(paulo) == 2520)
    linha_c = next(x for x in cc.get(f'/ponto/escala/?inicio={NATAL}&setor={es.pk}').context['grade'] if x['colaborador'] == ana)
    linha_g = next(x for x in cg.get(f'/ponto/escala/?inicio={NATAL}&setor={es.pk}').context['grade'] if x['colaborador'] == ana)
    t('a tela libera o abaixo da carga para o coordenador e não para o gerente',
      json.loads(linha_c['carga_json'])['menos_ok'] is True and json.loads(linha_g['carga_json'])['menos_ok'] is False)
    html = cc.get(f'/ponto/escala/?inicio={NATAL}&setor={es.pk}').content.decode()
    t('o navegador pede confirmação em vez de travar', 'menosLiberado' in html and 'Salvar assim mesmo?' in html)

    print('— Na tela da semana')
    torta = gravar(mk('torta'), [DIA_SP] * 5 + ['FOLGA'] * 2, meta_minutos=2640)
    r = cs.get(f'/ponto/escala/?inicio={SEM}&setor={es.pk}')
    linha = next(x for x in r.context['grade'] if x['colaborador'] == torta.colaborador)
    t('a meta gravada de 44h não vale mais: é a da loja', linha['meta_minutos'] == 2400 and linha['fora'] and not linha['abaixo'])
    t('e o alerta de carga aparece', any(a['tipo'] == 'carga' for a in linha['alertas']))
    salvar(torta.colaborador_id, [DIA_SP] * 5 + ['FOLGA'] * 2)
    t('quem já estava fora e ninguém mexeu não trava o salvar', minutos(torta.colaborador) == 2520)
    js = cs.post('/ponto/escala/alertas/', {**post(ana.pk, [DIA] * 4 + ['FERIADO', 'FOLGA', 'FOLGA'], NATAL), 'setor': es.pk}).json()
    t('alerta ao vivo desconta o feriado', not any(a['tipo'] == 'carga' and a['chave'] == str(ana.pk) for a in js['alertas']), js)

    print('— Replicar')
    prox = SEM + timedelta(days=7)
    h = cs.post('/ponto/escala/replicar/', {'inicio': prox.isoformat(), 'setor': es.pk}, follow=True).content.decode()
    t('copia quem está na carga', minutos(ana, prox) == 2400)
    t('não copia quem ficaria fora, e diz quem', minutos(torta.colaborador, prox) is None and 'Não copiei' in h and 'Torta' in h)

    print('— O grupo preenche e as duas telas batem')
    g = ModeloEscala.objects.create(nome='ZZ Uni Manhã', setor=es, cor='#0E7490')
    for i, x in enumerate(CHEIA):
        c = dict(zip(('entrada1', 'saida1', 'entrada2', 'saida2'), (time.fromisoformat(v) for v in x))) if x != 'FOLGA' else {}
        ModeloEscalaDia.objects.create(modelo=g, dia_semana=i, folga=x == 'FOLGA', **c)
    ModeloEscalaPessoa.objects.create(colaborador=bia, modelo=g)
    linha = next(x for x in cs.get(f'/ponto/escala/?inicio={SEM}&setor={es.pk}').context['grade'] if x['colaborador'] == bia)
    t('dia em branco na semana salva vale o do grupo', linha['minutos'] == 2400 and not linha['fora'])
    TARDE = ('10:00', '14:00', '15:00', '19:00')
    Escala.objects.filter(colaborador=bia).delete()
    gravar(bia, ['FOLGA', DIA, DIA, DIA, DIA, TARDE, 'FOLGA'])

    def calendario(loja, c=cs):
        html = c.get(f'/ponto/escala/grupos/?loja={loja.pk}').content.decode()
        m = re.search(r'<script id="euDados" type="application/json">(.*?)</script>', html, re.S)
        return json.loads(m.group(1)) if m else []
    dados = calendario(es)
    do_grupo = next(x for x in dados if x['id'] == g.pk)
    semana_bia = do_grupo['gente'][0]['s'][SEM.isoformat()]
    t('o calendário mostra a semana de verdade da pessoa', semana_bia[0] == 0 and semana_bia[5] == {'t': [[600, 840], [900, 1140]]}, semana_bia)
    solto = next(x for x in dados if x.get('sem_grupo'))
    t('quem tem semana e não tem grupo aparece em "Sem grupo"', 'Ana Unificada' in solto['membros'] and solto['loja'] == es.pk)
    t('o gerente vê as mesmas pessoas da loja dele', {x['id'] for x in calendario(es, cg)} == {x['id'] for x in dados})
    t('e não vê outra loja', not any(x['loja'] == sp.pk for x in calendario(sp, cg)))
    cb = Client()
    cb.force_login(bia)
    r = cb.get(f'/ponto/escala/?inicio={prox}')
    t('a própria pessoa vê a semana do grupo, mesmo sem ninguém salvar', r.context['tem_escala'] and r.context['minhas_horas'] == 40)
    t('consultor não recebe o "Sem grupo" da loja', [x['id'] for x in calendario(es, cb)] == [g.pk])

    print('— Montar os grupos pela semana')
    Escala.objects.filter(colaborador__sector=es).delete()
    hoje = date(2027, 1, 13)
    ALMOCO_TARDE = ('08:00', '13:00', '14:00', '17:00')
    gravar(ana, CHEIA)
    gravar(eva, [ALMOCO_TARDE] * 5 + ['FOLGA'] * 2)
    gravar(caio, ['FOLGA'] + [DIA] * 5 + ['FOLGA'])
    gravar(duda, [DIA_SP] * 5 + ['FOLGA'] * 2)
    so_mostra = eu.montar_grupos([es.pk], hoje=hoje)
    t('sem aplicar, nada muda', ModeloEscala.objects.filter(setor=es).count() == 1 and so_mostra[0]['grupos'])
    feito = eu.montar_grupos([es.pk], autor=sa, aplicar=True, hoje=hoje)[0]
    grupo_de = lambda p: ModeloEscala.objects.filter(pessoas__colaborador=p).first()  # noqa: E731
    t('entra no grupo que já tem os mesmos horários', grupo_de(ana) == g)
    t('almoço diferente continua no mesmo grupo', grupo_de(eva) == g)
    novo = grupo_de(caio)
    t('folga diferente: grupo novo, 40h, para a Diretoria aprovar', novo and novo != g and novo.minutos_semana == 2400
      and novo.aprovacao == ModeloEscala.PENDENTE and novo.nome == 'Folga segunda · 08:00–17:00', novo and novo.nome)
    t('fora da carga fica sem grupo, com o motivo', grupo_de(duda) is None and [x[0] for x in feito['ficaram']] == ['Duda Unificada'], feito['ficaram'])
    t('rodar de novo não repete nada', not eu.montar_grupos([es.pk], aplicar=True, hoje=hoje)[0]['grupos'])
    fer = eu._semana_padrao([gravar(mk('natal'), [DIA] * 4 + ['FERIADO', 'FOLGA', 'FOLGA'], NATAL)], es, NATAL)
    t('só com a semana do feriado, o dia dele vira dia normal', fer and fer[4] == tuple(time.fromisoformat(x) for x in DIA), fer)
    antes = ModeloEscala.objects.count()
    cg.post('/ponto/escala/grupos/montar/', {'loja': es.pk})
    t('gerente sem edição de grupos não monta', ModeloEscala.objects.count() == antes)
    r = cs.post('/ponto/escala/grupos/montar/', {'loja': es.pk}, follow=True)
    t('o botão responde na tela da loja', r.status_code == 200 and r.redirect_chain[-1][0].endswith(f'loja={es.pk}'))
    t('a tela tem o calendário novo', 'escala_unida.js?v=5' in r.content.decode() and 'data-desde=' in r.content.decode())
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
