"""Escala: gerente edita o liberado, consultor vê o grupo dele, feriado no dia e o mês no lugar da data (11/12/2026).

Pedidos:
- "Liberar para gerentes verem a escala e poder editar o que o coordenador colocar como livre para edição do Gerente"
- "Liberar para consultores verem suas escalas"
- "Deve ter um check igual o da folga, mas para feriado, afim de identificar"
- "em Horarios da semana, deve ser para selecionar o mês, e vir sempre com 4 semanas por padrão, feito isso, pode
  retirar o campo A semana 1 começa em"

Banco real numa transação desfeita, cache LocMem; nada sai daqui (nenhum envio à Sólides).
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
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-ger'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-ger-local'},
}
django.setup()

from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from tangerino import escala as esc  # noqa: E402
from tangerino import modelos_escala  # noqa: E402
from tangerino.models import ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa  # noqa: E402
from communications.models import CommunicationGroup  # noqa: E402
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


def post_dias(semanas, entrada='08:00', extra=None):
    """Semana 1 com d<dia>_, as outras com s<n>d<dia>_; ``semanas`` = lista de conjuntos de dias de folga."""
    dados = {}
    for n, folgas in enumerate(semanas, start=1):
        pre = 'd' if n == 1 else f's{n}d'
        for d in range(7):
            if d in folgas:
                dados[f'{pre}{d}_folga'] = 'on'
            else:
                dados.update({f'{pre}{d}_entrada1': entrada, f'{pre}{d}_saida1': '12:00',
                              f'{pre}{d}_entrada2': '13:00', f'{pre}{d}_saida2': '17:00'})
    dados.update(extra or {})
    return dados


def grupo(nome, setor, **kw):
    g = ModeloEscala.objects.create(nome=nome, setor=setor, cor='#0891B2', **kw)
    for d in range(7):
        if d == 6:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=d, folga=True)
        else:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=d, entrada1=time(8), saida1=time(12),
                                           entrada2=time(13), saida2=time(17))
    return g


marcador = transaction.atomic()
marcador.__enter__()
try:
    A = Sector.objects.create(name='Loja ZZ Gerente A')
    B = Sector.objects.create(name='Loja ZZ Gerente B')
    gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')
    mk = lambda u, h='PADRAO', s=A: User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Ger', hierarchy=h, sector=s)
    sa = mk('zzge.super', 'SUPERADMIN')
    ger = mk('zzge.gerente')
    ger.communication_groups.add(gerentes)
    ger_b = mk('zzge.gerenteb', s=B)
    ger_b.communication_groups.add(gerentes)
    cons = mk('zzge.consultor')
    cons2 = mk('zzge.outro')
    sem_grupo = mk('zzge.semgrupo')
    g = grupo('ZZ Abertura', A, aprovacao=ModeloEscala.APROVADA)
    g2 = grupo('ZZ Fechamento', A)
    gb = grupo('ZZ Loja B', B)
    ModeloEscalaPessoa.objects.create(colaborador=cons, modelo=g)
    ModeloEscalaPessoa.objects.create(colaborador=cons2, modelo=g2)
    cs, cg, cgb, cc, cn = Client(), Client(), Client(), Client(), Client()
    cs.force_login(sa)
    cg.force_login(ger)
    cgb.force_login(ger_b)
    cc.force_login(cons)
    cn.force_login(sem_grupo)

    print('== GERENTE VÊ ==')
    t('gerente vê os grupos da loja dele', esc.lojas_permitidas(ger, 'grupos', 'ver') == {A.pk})
    t('…e não edita sem liberação', not esc.pode(ger, 'grupos', 'editar') and esc.partes_editaveis(ger, g) == set())
    html = cg.get('/ponto/escala/grupos/').content.decode()
    t('a tela abre com os grupos da loja A e sem a B', 'ZZ Abertura' in html and 'ZZ Loja B' not in html)
    t('sem liberação: sem botão de editar', 'data-editar-gerente' not in html
      and f'/ponto/escala/grupos/{g.pk}/' not in html)
    r = cg.get(f'/ponto/escala/grupos/{g.pk}/')
    t('sem liberação: o formulário volta para a lista', r.status_code == 302 and f'loja={A.pk}' in r['Location'])
    t('gerente não cria grupo', cg.get(f'/ponto/escala/grupos/novo/?loja={A.pk}').status_code == 302)

    print('== COORDENADOR LIBERA ==')
    form = cs.get(f'/ponto/escala/grupos/{g.pk}/').content.decode()
    t('quem edita tudo vê o "Livre para o gerente"', 'data-liberar-gerente' in form and 'name="gerente_horarios"' in form)
    r = cs.post(f'/ponto/escala/grupos/{g.pk}/', post_dias([{6}], extra={
        'setor': A.pk, 'nome': 'ZZ Abertura', 'cor': '#0891B2', 'semanas': '1', 'gerente_horarios': 'on',
        'pessoas': [cons.pk]}))
    g.refresh_from_db()
    t('liberou horários (pessoas não)', r.status_code == 302 and g.gerente_horarios and not g.gerente_pessoas)
    t('só marcar a liberação não reabre a aprovação', g.aprovacao == ModeloEscala.APROVADA, g.aprovacao)
    t('partes do gerente: horários', esc.partes_editaveis(ger, g) == {'horarios'})
    t('gerente de outra loja: nada', esc.partes_editaveis(ger_b, g) == set()
      and cgb.get(f'/ponto/escala/grupos/{g.pk}/').status_code == 302)
    html = cg.get('/ponto/escala/grupos/').content.decode()
    t('o cartão mostra "Editar o liberado"', 'data-editar-gerente' in html)

    print('== GERENTE EDITA SÓ O LIBERADO ==')
    form = cg.get(f'/ponto/escala/grupos/{g.pk}/').content.decode()
    t('formulário abre com o aviso de gerente', 'data-edicao-gerente' in form)
    t('sem a parte da Sólides e sem o "Livre para o gerente"', 'data-solides-acoes' not in form
      and 'data-liberar-gerente' not in form)
    t('identificação e pessoas travadas', form.count(' disabled>') >= 3, form.count(' disabled>'))
    r = cg.post(f'/ponto/escala/grupos/{g.pk}/', post_dias([{5, 6}], entrada='09:00', extra={
        'setor': B.pk, 'nome': 'Nome trocado', 'cor': '#DC2626', 'semanas': '1', 'inativo': 'on',
        'gerente_pessoas': 'on', 'pessoas': [cons.pk, cons2.pk]}))
    g.refresh_from_db()
    seg = g.dias.get(dia_semana=0)
    t('salva e volta', r.status_code == 302, r.status_code)
    t('horários mudaram (09:00 e sábado de folga)', seg.entrada1 == time(9) and g.dias.get(dia_semana=5).folga)
    t('nome, loja, cor e "inativo" ficaram', g.nome == 'ZZ Abertura' and g.setor_id == A.pk and g.cor == '#0891B2'
      and not g.inativo)
    t('não se dá mais liberação', not g.gerente_pessoas and g.gerente_horarios)
    t('pessoas ficaram como estavam', set(g.pessoas.values_list('colaborador_id', flat=True)) == {cons.pk})
    t('horário mudou: volta para a Diretoria', g.aprovacao == ModeloEscala.PENDENTE, g.aprovacao)

    ModeloEscala.objects.filter(pk=g.pk).update(gerente_horarios=False, gerente_pessoas=True)
    g.refresh_from_db()
    r = cg.post(f'/ponto/escala/grupos/{g.pk}/', post_dias([{6}], entrada='07:00', extra={
        'semanas': '1', 'pessoas': [cons.pk, cons2.pk]}))
    g.refresh_from_db()
    t('só pessoas liberadas: horários não mudam', g.dias.get(dia_semana=0).entrada1 == time(9))
    t('…e as pessoas mudam', set(g.pessoas.values_list('colaborador_id', flat=True)) == {cons.pk, cons2.pk})

    print('== CONSULTOR VÊ O DELE ==')
    r = cc.get('/ponto/escala/grupos/')
    html = r.content.decode()
    t('consultor abre a tela', r.status_code == 200, r.status_code)
    t('vê só o grupo dele', 'ZZ Abertura' in html and 'ZZ Fechamento' not in html and 'ZZ Loja B' not in html)
    t('sem editar, sem criar e sem pedidos', f'/ponto/escala/grupos/{g.pk}/' not in html
      and '/ponto/escala/grupos/novo/' not in html and '/ponto/escala/pedidos/' not in html)
    m = re.search(r'<script id="euDados" type="application/json">(.*?)</script>', html, re.S)
    t('a escala unida mostra só o grupo dele', m and [x['id'] for x in json.loads(m.group(1))] == [g.pk])
    t('título "O seu grupo de escala"', 'O seu grupo de escala' in html)
    t('consultor não abre o formulário', cc.get(f'/ponto/escala/grupos/{g.pk}/').status_code == 302)
    t('sem grupo: vai para a escala da semana', cn.get('/ponto/escala/grupos/')['Location'].startswith('/ponto/escala/'))

    print('== FERIADO ==')
    antes = modelos_escala.assinatura(g2)
    dados = post_dias([{6}], extra={'setor': A.pk, 'nome': 'ZZ Fechamento', 'cor': '#0891B2', 'semanas': '1',
                                    'pessoas': [cons2.pk], 'd4_feriado': 'on', 'd6_feriado': 'on'})
    cs.post(f'/ponto/escala/grupos/{g2.pk}/', dados)
    g2.refresh_from_db()
    sex, dom = g2.dias.get(dia_semana=4), g2.dias.get(dia_semana=6)
    t('sexta marcada como feriado, com o horário mantido', sex.feriado and sex.entrada1 == time(8) and not sex.folga)
    t('feriado também em dia de folga', dom.feriado and dom.folga)
    t('os outros dias sem feriado', not g2.dias.get(dia_semana=0).feriado)
    t('feriado não muda a assinatura (não reabre a aprovação)', modelos_escala.assinatura(g2) == antes)
    form = cs.get(f'/ponto/escala/grupos/{g2.pk}/').content.decode()
    t('o formulário volta com o feriado marcado', re.search(r'name="d4_feriado" checked', form) is not None
      and 'name="d0_feriado" checked' not in form)
    g2 = ModeloEscala.objects.prefetch_related('dias', 'pessoas__colaborador').get(pk=g2.pk)
    dia_unida = modelos_escala.dados_visao_unida([g2])[0]['dias']['1']
    t('a escala unida sabe do feriado', dia_unida['4'].get('f') is True and 'f' not in dia_unida['0'])
    copia = modelos_escala.copiar_para_lojas(g2, {B.pk}, sa)[0]
    t('copiar para outra loja leva o feriado', ModeloEscalaDia.objects.filter(
        modelo__setor=B, modelo__nome='ZZ Fechamento', dia_semana=4, feriado=True).exists(), copia)

    print('== MÊS NO LUGAR DA DATA ==')
    form = cs.get(f'/ponto/escala/grupos/novo/?loja={A.pk}').content.decode()
    t('grupo novo vem com 4 semanas', re.search(r'<option value="4" selected>', form) is not None)
    t('tem o mês e não tem mais "A semana 1 começa em"', 'name="mes"' in form and 'A semana 1 começa em' not in form
      and 'name="ciclo_inicio"' not in form)
    r = cs.post('/ponto/escala/grupos/novo/', post_dias([{6}, {5, 6}, {4, 6}, {3, 6}], extra={
        'setor': A.pk, 'nome': 'ZZ Mês', 'cor': '#0891B2', 'semanas': '4', 'mes': '2026-12', 'mes_antes': '2026-11'}))
    gm = ModeloEscala.objects.filter(nome='ZZ Mês', setor=A).first()
    t('dezembro/2026: a semana 1 começa na segunda 30/11 (a semana do dia 1)', gm and gm.n_semanas == 4
      and gm.ciclo_inicio == date(2026, 11, 30), gm and gm.ciclo_inicio)
    t('a 1ª semana de dezembro é a semana 1 e a de 28/12 volta à 1', gm and gm.semana_do_ciclo(date(2026, 12, 2)) == 1
      and gm.semana_do_ciclo(date(2026, 12, 28)) == 1 and gm.semana_do_ciclo(date(2026, 12, 21)) == 4)
    form = cs.get(f'/ponto/escala/grupos/{gm.pk}/').content.decode()
    t('ao editar, o mês do grupo vem escolhido', 'value="2026-12" data-segunda="2026-11-30" selected' in form)
    ModeloEscala.objects.filter(pk=gm.pk).update(ciclo_inicio=date(2026, 12, 7))  # um início "no meio" do mês
    cs.post(f'/ponto/escala/grupos/{gm.pk}/', post_dias([{6}, {5, 6}, {4, 6}, {3, 6}], extra={
        'setor': A.pk, 'nome': 'ZZ Mês', 'cor': '#0891B2', 'semanas': '4', 'mes': '2026-12', 'mes_antes': '2026-12'}))
    gm.refresh_from_db()
    t('mês que não mudou não desloca o revezamento', gm.ciclo_inicio == date(2026, 12, 7), gm.ciclo_inicio)
    cs.post(f'/ponto/escala/grupos/{gm.pk}/', post_dias([{6}, {5, 6}, {4, 6}, {3, 6}], extra={
        'setor': A.pk, 'nome': 'ZZ Mês', 'cor': '#0891B2', 'semanas': '4', 'mes': '2027-02', 'mes_antes': '2026-12'}))
    gm.refresh_from_db()
    t('trocou o mês: fevereiro/2027 começa na segunda 01/02', gm.ciclo_inicio == date(2027, 2, 1), gm.ciclo_inicio)
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
