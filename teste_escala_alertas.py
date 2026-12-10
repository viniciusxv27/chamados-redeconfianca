"""Escala (10/12/2026): gerentes na escala, cores dos grupos, horário da loja, alertas automáticos e o DP.

Pedido: grupos com folgas conjuntas "identificados por cores diferentes"; "horários padrões de abertura e
fechamento [...] (lojas de rua horário único, shopping 2 turnos)"; "Inclusão dos GGs e GOs na escala" (folga de
GG sem "importunação"); alertas quando houver "apenas um colaborador trabalhando em determinado horário", "jornada
diária ultrapassar 8h24", "sete dias consecutivos de trabalho sem folga" e "carga horária semanal [...] acima ou
abaixo do estabelecido"; e "o apoio do DP no acompanhamento das escalas, sinalizando possíveis irregularidades".

Rodar tudo: ``venv/bin/python -u teste_escala_alertas.py``; um bloco: ``motor`` / ``gerentes`` / ``cores`` /
``lojas`` / ``tela`` / ``dp``. Tudo numa transação desfeita, com cache LocMem; nada sai daqui.
"""
import json
import os
import sys
from datetime import date, time, timedelta

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-alertas'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-alertas-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client
from django.utils import timezone

from communications.models import CommunicationGroup
from tangerino import alertas_escala as al
from tangerino import escala as esc
from tangerino import modelos_escala
from tangerino.models import (ConfiguracaoTangerino, Escala, EscalaDia, ModeloEscala, ModeloEscalaDia,
                              ModeloEscalaPessoa)
from users.models import Sector, User

ok = fail = 0
ETAPA = (sys.argv[1] if len(sys.argv) > 1 else 'tudo')


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def h(txt):
    return time(*map(int, txt.split(':'))) if txt else None


def cel(d, ini=None, fim=None, alm=None, volta=None, tipo='TRABALHO'):
    return {'data': d, 'tipo': tipo, 'entrada': h(ini), 'saida': h(fim), 'saida_almoco': h(alm),
            'volta_almoco': h(volta)}


def linha(chave, nome, celulas, meta=44 * 60, loja=1):
    from tangerino.models import minutos_do_dia
    minutos = sum(minutos_do_dia(c['entrada'], c['saida_almoco'], c['volta_almoco'], c['saida'],
                                 c['tipo'] != 'TRABALHO') for c in celulas)
    return {'chave': chave, 'nome': nome, 'loja_id': loja, 'celulas': celulas, 'minutos': minutos,
            'meta_minutos': meta}


def de_tipo(alertas, tipo):
    return [a for a in alertas if a['tipo'] == tipo]


SEG = date(2026, 12, 14)
DIAS = [SEG + timedelta(days=i) for i in range(7)]

marcador = transaction.atomic()
marcador.__enter__()
try:
    if ETAPA in ('tudo', 'motor'):
        print('== MOTOR DOS ALERTAS ==')
        folgas = [cel(d, tipo='FOLGA') for d in DIAS[1:]]
        t('limite do dia é 8h24', al.LIMITE_DIA_MIN == 8 * 60 + 24)

        # Jornada do dia
        a = al.calcular([linha('1', 'Ana', [cel(SEG, '08:00', '17:30')] + folgas)], DIAS)
        j = de_tipo(a, 'jornada')
        t('dia de 9h30 passa de 8h24', len(j) == 1 and j[0]['chave'] == '1' and j[0]['data'] == SEG
          and '8h24' in j[0]['texto'] and 'Ana' in j[0]['texto'], a)
        a = al.calcular([linha('1', 'Ana', [cel(SEG, '08:00', '17:24', '12:00', '13:00')] + folgas)], DIAS)
        t('8h24 certinho não alerta', not de_tipo(a, 'jornada'), a)

        # Carga da semana
        oito = [cel(d, '08:00', '17:00', '12:00', '13:00') for d in DIAS[:5]]
        a = al.calcular([linha('1', 'Ana', oito + [cel(DIAS[5], '08:00', '13:00'), cel(DIAS[6], tipo='FOLGA')],
                               meta=44 * 60)], DIAS)
        c = de_tipo(a, 'carga')
        t('45h com meta de 44h: acima', len(c) == 1 and 'acima' in c[0]['texto'], a)
        a = al.calcular([linha('1', 'Ana', oito + [cel(DIAS[5], tipo='FOLGA'), cel(DIAS[6], tipo='FOLGA')],
                               meta=42 * 60)], DIAS)
        c = de_tipo(a, 'carga')
        t('40h com meta de 42h: abaixo', len(c) == 1 and 'abaixo' in c[0]['texto'], a)
        a = al.calcular([linha('1', 'Ana', oito + [cel(DIAS[5], tipo='FOLGA'), cel(DIAS[6], tipo='FOLGA')],
                               meta=40 * 60)], DIAS)
        t('na meta: sem alerta de carga', not de_tipo(a, 'carga'), a)
        a = al.calcular([linha('1', 'Ana', [cel(d, tipo='') for d in DIAS], meta=44 * 60)], DIAS)
        t('semana vazia não alerta carga', not de_tipo(a, 'carga'), a)

        # Sete dias seguidos
        semana_toda = [cel(d, '10:00', '14:00') for d in DIAS]
        a = al.calcular([linha('1', 'Ana', semana_toda)], DIAS)
        s = de_tipo(a, 'sete_dias')
        t('7 dias trabalhados na semana: alerta no domingo', len(s) == 1 and s[0]['data'] == DIAS[6], a)
        a = al.calcular([linha('1', 'Ana', [cel(SEG, '10:00', '14:00')] + folgas)], DIAS,
                        anteriores={'1': [True] * 6})
        s = de_tipo(a, 'sete_dias')
        t('6 dias da semana passada + segunda: alerta na segunda', len(s) == 1 and s[0]['data'] == SEG, a)
        a = al.calcular([linha('1', 'Ana', [cel(SEG, '10:00', '14:00')] + folgas)], DIAS,
                        anteriores={'1': [True, True, False, True, True, True]})
        t('com uma folga no meio, não alerta', not de_tipo(a, 'sete_dias'), a)

        # Cobertura (só uma pessoa / ninguém), com o horário da loja
        shopping = {1: {'tipo': 'SHOPPING', 'dias': {i: (h('10:00'), h('22:00')) for i in range(7)}}}
        ana = linha('1', 'Ana', [cel(SEG, '10:30', '18:30', '14:00', '15:00')] + folgas)
        beto = linha('2', 'Beto', [cel(SEG, '13:00', '22:00', '17:00', '18:00')] + folgas)
        a = al.calcular([ana, beto], DIAS, horarios=shopping, nomes_lojas={1: 'Loja Shopping'})
        d = de_tipo(a, 'descoberto')
        t('abertura descoberta no shopping (10:00–10:30)', any('abertura' in x['texto'].lower()
                                                              and '10:00' in x['texto'] and '10:30' in x['texto']
                                                              for x in d) and all(x['nivel'] == 'alto' for x in d), a)
        u = de_tipo(a, 'uma_pessoa')
        t('só a Ana das 10:30 às 13:00', any('Ana' in x['texto'] and '10:30' in x['texto'] and '13:00' in x['texto']
                                             for x in u), u)
        t('almoço da Ana deixa só o Beto (14:00–15:00)', any('Beto' in x['texto'] and '14:00' in x['texto']
                                                             and '15:00' in x['texto'] for x in u), u)
        t('fechamento com uma pessoa só (18:30–22:00, Beto)', any('Beto' in x['texto'] and '18:30' in x['texto']
                                                                  and '22:00' in x['texto'] for x in u), u)
        seg_ = [x for x in u + d if x['data'] == SEG]
        t('o alerta diz a loja e o dia', seg_ and all('Loja Shopping' in x['texto'] and 'na segunda (14/12)' in x['texto']
                                                      for x in seg_), seg_)
        t('loja aberta sem ninguém no dia', any('ninguém escalado' in x['texto'].lower() and 'no sábado' in x['texto']
                                                for x in d), d)
        t('alerta de cobertura não tem pessoa (é da loja)', all(x['chave'] is None and x['loja_id'] == 1
                                                                for x in u + d))

        a = al.calcular([linha('1', 'Ana', [cel(SEG, '08:00', '16:00')] + folgas)], DIAS)
        u = de_tipo(a, 'uma_pessoa')
        t('sem horário da loja: dia com uma pessoa só alerta o turno dela', len(u) == 1 and '08:00' in u[0]['texto']
          and '16:00' in u[0]['texto'], a)
        fechada = {1: {'tipo': 'RUA', 'dias': {0: None}}}
        a = al.calcular([linha('1', 'Ana', [cel(SEG, '08:00', '12:00')] + folgas)], DIAS, horarios=fechada)
        t('loja fechada no dia: sem alerta de cobertura', not de_tipo(a, 'uma_pessoa') and not de_tipo(a, 'descoberto'),
          a)
        duas = [linha('1', 'Ana', [cel(SEG, '08:00', '12:00')] + folgas),
                linha('2', 'Bia', [cel(SEG, '08:00', '12:00')] + folgas)]
        a = al.calcular(duas, DIAS)
        t('duas pessoas o tempo todo: sem alerta', not de_tipo(a, 'uma_pessoa') and not de_tipo(a, 'descoberto'), a)
        outra = [linha('1', 'Ana', [cel(SEG, '08:00', '12:00')] + folgas, loja=1),
                 linha('2', 'Bia', [cel(SEG, '08:00', '12:00')] + folgas, loja=2)]
        a = al.calcular(outra, DIAS)
        t('cobertura é por loja', len(de_tipo(a, 'uma_pessoa')) == 2, a)

        r = al.resumo([{'tipo': 'jornada', 'nivel': 'alto'}, {'tipo': 'jornada', 'nivel': 'alto'},
                       {'tipo': 'carga', 'nivel': 'medio'}])
        t('resumo conta por tipo', r.get('jornada') == 2 and r.get('carga') == 1 and r.get('total') == 3, r)

    # ─── Base para os blocos de tela ────────────────────────────────────────
    A = Sector.objects.create(name='ZZ Alerta Loja A')
    B = Sector.objects.create(name='ZZ Alerta Loja B')
    setor_dp = Sector.objects.create(name='ZZ Alerta DP')
    gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')
    mk = lambda u, h_='PADRAO', s=A, cargo='CONSULTOR DE VENDAS': User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Alerta', hierarchy=h_, sector=s, job_title=cargo)
    sa = mk('zzal.super', 'SUPERADMIN')
    gg = mk('zzal.gege', cargo='GERENTE DE VENDAS')
    gg.communication_groups.add(gerentes)
    go = mk('zzal.gonca', cargo='GERENTE OPERACIONAL')
    go.communication_groups.add(gerentes)
    ana = mk('zzal.ana')
    bia = mk('zzal.bia')
    gg_b = mk('zzal.gerb', s=B, cargo='GERENTE DE VENDAS')
    gg_b.communication_groups.add(gerentes)
    dp = mk('zzal.dp', s=setor_dp)
    cfg = ConfiguracaoTangerino.get()
    cfg.ajustes_setor = setor_dp
    cfg.save()

    def fresco(u):
        return User.objects.get(pk=u.pk)

    def cliente(u):
        c = Client()
        c.force_login(u)
        return c

    hoje = timezone.localdate()
    semana = esc.monday_of(hoje)

    if ETAPA in ('tudo', 'gerentes', 'tela'):
        print('== GERENTES (GG e GO) NA ESCALA ==')
        t('papel: gerente de vendas é GG', al.papel_gerencia(gg) == 'GG')
        t('papel: gerente operacional é GO', al.papel_gerencia(go) == 'GO')
        t('papel: consultor não tem', al.papel_gerencia(ana) == '')
        ids = set(esc.colaboradores_geridos(fresco(gg), setor_id=A.pk).values_list('id', flat=True))
        t('o gerente vê ele mesmo, o GO e a equipe na escala', {gg.pk, go.pk, ana.pk, bia.pk} <= ids, ids)
        t('o gerente da outra loja não entra', gg_b.pk not in ids)
        eleg = set(modelos_escala.pessoas_elegiveis(A.pk).values_list('id', flat=True))
        t('GG e GO podem entrar em grupo da loja', {gg.pk, go.pk} <= eleg, eleg)

        cg = cliente(gg)
        dados = {'inicio': semana.isoformat(), 'colaborador': [str(gg.pk)]}
        for d in [semana + timedelta(days=i) for i in range(7)]:
            if d == hoje:
                dados[f'tipo_{gg.pk}_{d.isoformat()}'] = 'FOLGA'
            else:
                dados.update({f'tipo_{gg.pk}_{d.isoformat()}': 'TRABALHO', f'entrada_{gg.pk}_{d.isoformat()}': '09:00',
                              f'saida_{gg.pk}_{d.isoformat()}': '15:00'})
        cg.post('/ponto/escala/salvar/', dados)
        e = Escala.objects.filter(colaborador=gg, semana_inicio=semana).first()
        t('o gerente grava a própria escala', e is not None and e.dias.filter(data=hoje, folga=True).exists())
        r = cliente(sa).get(f'/ponto/escala/?inicio={semana.isoformat()}&setor={A.pk}')
        html = r.content.decode()
        linha_gg = next((l for l in r.context['grade'] if l['colaborador'] and l['colaborador'].pk == gg.pk), None)
        t('a linha do gerente mostra o papel (GG)', linha_gg is not None and linha_gg.get('papel') == 'GG')
        t('folga de hoje da gerência aparece com "não acionar"', 'Gege Alerta' in html and 'não acionar' in html.lower()
          and r.context.get('gerencia_de_folga'), r.context.get('gerencia_de_folga'))

    if ETAPA in ('tudo', 'cores'):
        print('== CORES DOS GRUPOS ==')
        t('paleta com 10 cores', len(modelos_escala.PALETA) == 10 and all(c.startswith('#') for c in modelos_escala.PALETA))
        cs = cliente(sa)
        base = {'setor': str(A.pk)}
        for d in range(7):
            base.update({f'd{d}_entrada1': '09:00', f'd{d}_saida1': '13:00'} if d < 6 else {f'd{d}_folga': 'on'})
        cs.post('/ponto/escala/grupos/novo/', dict(base, nome='ZZ Cor Um', pessoas=[str(ana.pk)]))
        cs.post('/ponto/escala/grupos/novo/', dict(base, nome='ZZ Cor Dois', pessoas=[str(bia.pk)]))
        g1 = ModeloEscala.objects.get(nome='ZZ Cor Um')
        g2 = ModeloEscala.objects.get(nome='ZZ Cor Dois')
        t('grupo novo ganha cor sozinho', g1.cor in modelos_escala.PALETA, g1.cor)
        t('outro grupo da loja ganha outra cor', g2.cor in modelos_escala.PALETA and g2.cor != g1.cor, (g1.cor, g2.cor))
        escolhida = modelos_escala.PALETA[7]
        cs.post('/ponto/escala/grupos/novo/', dict(base, nome='ZZ Cor Tres', cor=escolhida))
        t('cor escolhida é guardada', ModeloEscala.objects.get(nome='ZZ Cor Tres').cor == escolhida)
        cs.post('/ponto/escala/grupos/novo/', dict(base, nome='ZZ Cor Quatro', cor='red;x'))
        t('cor fora da paleta é trocada pela automática',
          ModeloEscala.objects.get(nome='ZZ Cor Quatro').cor in modelos_escala.PALETA)
        html = cs.get(f'/ponto/escala/grupos/?loja={A.pk}').content.decode()
        t('a tela de grupos mostra a cor', g1.cor in html and g2.cor in html)
        r = cs.get(f'/ponto/escala/?inicio={semana.isoformat()}&setor={A.pk}')
        la = next((l for l in r.context['grade'] if l['colaborador'] and l['colaborador'].pk == ana.pk), None)
        t('a linha da escala leva a cor do grupo', la is not None and la.get('cor') == g1.cor
          and g1.cor in r.content.decode(), la and la.get('cor'))
        t('modelo sem cor gravada tem cor de exibição', ModeloEscala(nome='x', pk=3).cor_exibida in modelos_escala.PALETA)

    if ETAPA in ('tudo', 'lojas', 'tela', 'dp'):
        print('== HORÁRIO DA LOJA (RUA × SHOPPING) ==')
        cs = cliente(sa)
        r = cs.get('/ponto/escala/lojas/')
        t('lista de lojas abre para o SUPERADMIN', r.status_code == 200 and 'ZZ Alerta Loja A' in r.content.decode())
        dados = {'tipo': 'SHOPPING'}
        for d in range(7):
            dados.update({f'd{d}_abre': '10:00', f'd{d}_fecha': '22:00'} if d < 6 else
                         {f'd{d}_abre': '14:00', f'd{d}_fecha': '20:00'})
        r = cs.post(f'/ponto/escala/lojas/{A.pk}/', dados)
        hl = al.horarios_das_lojas([A.pk, B.pk])
        t('horário do shopping gravado', hl.get(A.pk, {}).get('tipo') == 'SHOPPING'
          and hl[A.pk]['dias'][0] == (time(10), time(22)) and hl[A.pk]['dias'][6] == (time(14), time(20)), hl)
        t('loja sem horário fica de fora', B.pk not in hl)
        dados_rua = {'tipo': 'RUA', 'd6_fechada': 'on'}
        for d in range(6):
            dados_rua.update({f'd{d}_abre': '09:00', f'd{d}_fecha': '18:00'})
        cs.post(f'/ponto/escala/lojas/{B.pk}/', dados_rua)
        hl = al.horarios_das_lojas([B.pk])
        t('rua com domingo fechado', hl[B.pk]['tipo'] == 'RUA' and hl[B.pk]['dias'][6] is None, hl)
        r = cs.post(f'/ponto/escala/lojas/{B.pk}/', dict(dados_rua, d2_abre='19:00'))
        t('abre depois de fechar não grava', al.horarios_das_lojas([B.pk])[B.pk]['dias'][2] == (time(9), time(18)))
        t('gerente sem liberação de grupos não edita o horário', cliente(gg).post(
            f'/ponto/escala/lojas/{A.pk}/', dict(dados, tipo='RUA')).status_code in (302, 403, 404)
          and al.horarios_das_lojas([A.pk])[A.pk]['tipo'] == 'SHOPPING')
        html = cs.get(f'/ponto/escala/grupos/novo/?loja={A.pk}').content.decode()
        t('o formulário do grupo oferece encaixar na abertura e no fechamento', 'data-encaixe="abertura"' in html
          and 'data-encaixe="fechamento"' in html and '"SHOPPING"' in html)

    if ETAPA in ('tudo', 'tela'):
        print('== ALERTAS NA TELA DA ESCALA ==')
        cs = cliente(sa)
        prox = semana + timedelta(days=7)
        dados = {'inicio': prox.isoformat(), 'colaborador': [str(ana.pk)]}
        for i in range(7):
            d = (prox + timedelta(days=i)).isoformat()
            dados.update({f'tipo_{ana.pk}_{d}': 'TRABALHO', f'entrada_{ana.pk}_{d}': '10:00',
                          f'saida_{ana.pk}_{d}': '19:30'})
        cs.post('/ponto/escala/salvar/', dados)
        r = cs.get(f'/ponto/escala/?inicio={prox.isoformat()}&setor={A.pk}')
        alertas = r.context.get('alertas') or []
        tipos = {x['tipo'] for x in alertas}
        t('a grade traz os alertas da semana', {'jornada', 'sete_dias', 'carga'} <= tipos, tipos)
        html = r.content.decode()
        t('a tela mostra o painel de alertas', 'data-alertas' in html and '8h24' in html)
        t('a abertura do shopping descoberta aparece', any(x['tipo'] in ('descoberto', 'uma_pessoa') for x in alertas))

        corpo = dict(dados)
        for i in range(7):
            d = (prox + timedelta(days=i)).isoformat()
            corpo[f'saida_{ana.pk}_{d}'] = '14:00'
        corpo['setor'] = str(A.pk)
        r = cs.post('/ponto/escala/alertas/', corpo)
        js = r.json() if r.status_code == 200 else {}
        tipos = {x['tipo'] for x in js.get('alertas', [])}
        t('alertas ao vivo recalculam com o que está na tela', r.status_code == 200 and 'jornada' not in tipos
          and 'sete_dias' in tipos, (r.status_code, tipos))
        t('cada alerta ao vivo diz a célula', all('chave' in x and 'data' in x for x in js.get('alertas', [])))
        sem = Client()
        sem.force_login(fresco(ana))
        r = sem.post('/ponto/escala/alertas/', corpo)
        t('quem não vê a grade não recebe alertas', r.status_code in (302, 403))

    if ETAPA in ('tudo', 'dp'):
        print('== DP: IRREGULARIDADES E SINALIZAÇÃO ==')
        from tangerino.models import SinalizacaoEscala
        alvo = semana + timedelta(days=14)
        cs = cliente(sa)
        dados = {'inicio': alvo.isoformat(), 'colaborador': [str(bia.pk)]}
        for i in range(7):
            d = (alvo + timedelta(days=i)).isoformat()
            dados.update({f'tipo_{bia.pk}_{d}': 'TRABALHO', f'entrada_{bia.pk}_{d}': '08:00',
                          f'saida_{bia.pk}_{d}': '18:00'})
        cs.post('/ponto/escala/salvar/', dados)
        cd = cliente(fresco(dp))
        r = cd.get(f'/ponto/escala/irregularidades/?inicio={alvo.isoformat()}')
        html = r.content.decode()
        t('o DP abre o painel de irregularidades', r.status_code == 200, r.status_code)
        t('o painel mostra a loja com problema', 'ZZ Alerta Loja A' in html and 'Bia Alerta' in html)
        lojas = {x['setor'].pk: x for x in r.context.get('lojas', [])}
        t('o painel conta os alertas por loja', lojas.get(A.pk, {}).get('total', 0) >= 3, lojas.get(A.pk))
        t('gerente não abre o painel do DP', cliente(gg).get('/ponto/escala/irregularidades/').status_code in (302, 404))

        r = cd.post('/ponto/escala/irregularidades/', {'inicio': alvo.isoformat(), 'setor': str(A.pk),
                                                       'texto': 'Bia com 7 dias seguidos e 9h por dia: ajustar.'})
        s = SinalizacaoEscala.objects.filter(setor=A, semana_inicio=alvo).first()
        t('o DP sinaliza para a loja', s is not None and s.criado_por_id == dp.pk and s.corrigida_em is None)
        r = cliente(fresco(gg)).get(f'/ponto/escala/?inicio={alvo.isoformat()}&setor={A.pk}')
        html = r.content.decode()
        t('a loja vê a sinalização do DP na escala', 'ajustar' in html and 'Departamento Pessoal' in html)
        r = cliente(fresco(gg_b)).get(f'/ponto/escala/?inicio={alvo.isoformat()}')
        t('a outra loja não vê', 'Bia com 7 dias seguidos' not in r.content.decode())
        r = cliente(fresco(gg_b)).post(f'/ponto/escala/sinalizacoes/{s.pk}/corrigida/')
        s.refresh_from_db()
        t('gerente de outra loja não marca como corrigida', s.corrigida_em is None)
        cliente(fresco(gg)).post(f'/ponto/escala/sinalizacoes/{s.pk}/corrigida/')
        s.refresh_from_db()
        t('o gerente da loja marca como corrigida', s.corrigida_em is not None and s.corrigida_por_id == gg.pk)
        html = cd.get(f'/ponto/escala/irregularidades/?inicio={alvo.isoformat()}').content.decode()
        t('o DP vê que a loja corrigiu', 'Corrigid' in html)
        r = cliente(fresco(gg)).post('/ponto/escala/irregularidades/', {
            'inicio': alvo.isoformat(), 'setor': str(A.pk), 'texto': 'x'})
        t('gerente não sinaliza', SinalizacaoEscala.objects.filter(setor=A, semana_inicio=alvo).count() == 1)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
