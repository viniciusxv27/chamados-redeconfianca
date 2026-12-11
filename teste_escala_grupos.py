"""Escala: grupos de escala por loja e meta pela carga do grupo (09/12/2026).

Pedido: "agora vai passar de 48 horas semanais para 40, 42, então deve ser dinâmico eu poder criar esses
modelos [...] criar grupos, colocar os usuários dentro desses grupos e fazer as escalas com esses grupos,
definindo os horários e os dias de folga".

Rodar tudo: ``venv/bin/python -u teste_escala_grupos.py``; só um bloco: ``... meta`` / ``grupos`` / ``solides``.
Tudo numa transação desfeita, com cache LocMem. A Sólides é simulada (nada sai daqui).
"""
import os
import sys
from datetime import date, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-grupos'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-grupos-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client

from communications.models import CommunicationGroup
from tangerino import modelos_escala
from tangerino.models import (AcessoEscala, ConfiguracaoTangerino, Escala, EscalaConfig, ModeloEscala,
                              ModeloEscalaDia, ModeloEscalaPessoa)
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


def grupo_42h(nome, setor, **kw):
    """seg–sex 08–12 · 13–17 (8h) e sáb 08–10 (2h) = 42h; domingo folga."""
    g = ModeloEscala.objects.create(nome=nome, setor=setor, **kw)
    for d in range(5):
        ModeloEscalaDia.objects.create(modelo=g, dia_semana=d, entrada1=time(8), saida1=time(12),
                                       entrada2=time(13), saida2=time(17))
    ModeloEscalaDia.objects.create(modelo=g, dia_semana=5, entrada1=time(8), saida1=time(10))
    ModeloEscalaDia.objects.create(modelo=g, dia_semana=6, folga=True)
    return g


def linha_de(r, user):
    return next((l for l in r.context['grade'] if l['colaborador'] and l['colaborador'].pk == user.pk), None)


marcador = transaction.atomic()
marcador.__enter__()
try:
    A = Sector.objects.create(name='ZZ Grupos Loja A')
    B = Sector.objects.create(name='ZZ Grupos Loja B')
    C = Sector.objects.create(name='ZZ Grupos Loja C')
    setor_dp = Sector.objects.create(name='ZZ Grupos DP')
    gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')
    mk = lambda u, h='PADRAO', s=A: User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Grupo', hierarchy=h, sector=s)
    sa = mk('zzgr.super', 'SUPERADMIN')
    gerente = mk('zzgr.gerente')
    gerente.communication_groups.add(gerentes)
    p = mk('zzgr.pedro')
    q = mk('zzgr.quezia')
    pb = mk('zzgr.bruna', s=B)
    cfg = ConfiguracaoTangerino.get()
    cfg.ajustes_setor = setor_dp
    cfg.save()
    conf = EscalaConfig.get()
    conf.horas_padrao = 44
    conf.save()
    hoje = date.today()
    segunda = hoje - timedelta(days=hoje.weekday()) + timedelta(days=21)  # semana sem nada salvo
    url = f'/ponto/escala/?inicio={segunda.isoformat()}&setor={A.pk}'

    g42 = grupo_42h('ZZ 6x1 42h', A)
    ModeloEscalaPessoa.objects.create(colaborador=p, modelo=g42)
    cg = Client()
    cg.force_login(gerente)

    if ETAPA in ('tudo', 'meta'):
        print('== META PELA CARGA DO GRUPO ==')
        t('grupo de 42h', g42.horas_semana == 42, g42.horas_semana)
        t('metas em lote: só quem tem grupo', modelos_escala.metas_por_pessoa([p.pk, q.pk]) == {p.pk: 42 * 60},
          modelos_escala.metas_por_pessoa([p.pk, q.pk]))
        r = cg.get(url)
        lp, lq = linha_de(r, p), linha_de(r, q)
        t('na grade: P com meta de 42h, Q com a padrão (44h)', lp and lq and lp['meta_minutos'] == 2520
          and lq['meta_minutos'] == 2640, (lp and lp.get('meta_minutos'), lq and lq.get('meta_minutos')))
        t('a coluna mostra a carga do grupo', '/ 42h' in r.content.decode())
        t('P bate a carga do grupo: não está abaixo', lp and not lp['abaixo'])
        g42.inativo = True
        g42.save()
        r = cg.get(url)
        t('grupo inativo: volta à carga padrão', linha_de(r, p)['meta_minutos'] == 2640)
        g42.inativo = False
        g42.save()
        Escala.objects.create(nome_avulso='ZZ Sem Cadastro', setor=A, semana_inicio=segunda)
        r = cg.get(url)
        av = next((l for l in r.context['grade'] if l['avulsa']), None)
        t('pessoa sem cadastro: carga padrão', av and av['meta_minutos'] == 2640)

        dados = {'inicio': segunda.isoformat(), 'colaborador': [str(p.pk)]}
        for i in range(6):
            iso = (segunda + timedelta(days=i)).isoformat()
            dados.update({f'tipo_{p.pk}_{iso}': 'TRABALHO', f'entrada_{p.pk}_{iso}': '08:00',
                          f'saida_{p.pk}_{iso}': '15:00'})
        dados[f'tipo_{p.pk}_{(segunda + timedelta(days=6)).isoformat()}'] = 'FOLGA'
        cg.post('/ponto/escala/salvar/', dados)
        salva = Escala.objects.filter(colaborador=p, semana_inicio=segunda).first()
        t('a semana salva guarda a meta do grupo', salva and salva.meta_minutos == 2520,
          salva and salva.meta_minutos)
        ModeloEscalaDia.objects.filter(modelo=g42, dia_semana=5).update(saida1=time(8))  # sábado vazio: 40h
        r = cg.get(url)
        t('mudar o grupo depois não muda a meta da semana já salva', linha_de(r, p)['meta_minutos'] == 2520)
        t('e a semana salva de 42h (7h × 6) está na meta', not linha_de(r, p)['abaixo'])
        conf.horas_padrao = 40
        conf.save()
        r = cg.get(url)
        t('carga padrão 40h vale para quem não está em grupo', linha_de(r, q)['meta_minutos'] == 2400)
        conf.horas_padrao = 44
        conf.save()
        ModeloEscalaDia.objects.filter(modelo=g42, dia_semana=5).update(saida1=time(10))

    if ETAPA in ('tudo', 'grupos'):
        print('== TELA DE GRUPOS POR LOJA ==')
        x = mk('zzgr.liberada')
        acesso = AcessoEscala.objects.create(user=x, permissoes=['grupos.editar'], alcance=AcessoEscala.LOJAS)
        acesso.lojas.set([A])
        cx = Client()
        cx.force_login(x)

        def dados_grupo(nome, setor, pessoas=()):
            d = {'nome': nome, 'setor': str(setor.pk), 'pessoas': [str(u.pk) for u in pessoas]}
            for i in range(5):
                d.update({f'd{i}_entrada1': '08:00', f'd{i}_saida1': '12:00', f'd{i}_entrada2': '13:00',
                          f'd{i}_saida2': '17:00'})
            d.update({'d5_entrada1': '08:00', 'd5_saida1': '10:00', 'd6_folga': 'on'})
            return d

        with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[]):
            html = cx.get(f'/ponto/escala/grupos/novo/?loja={A.pk}').content.decode()
            t('o formulário oferece as pessoas da loja', f'value="{q.pk}"' in html and f'value="{pb.pk}"' not in html)
            r = cx.post('/ponto/escala/grupos/novo/', dados_grupo('ZZ Abertura', A, [q, pb]))
            g = ModeloEscala.objects.filter(nome='ZZ Abertura', setor=A).first()
            t('cria o grupo na loja dele', r.status_code == 302 and g is not None)
            t('com a pessoa da loja (a de outra loja não entra)', g and set(g.pessoas.values_list('colaborador_id', flat=True))
              == {q.pk}, g and list(g.pessoas.values_list('colaborador_id', flat=True)))
            r = cx.post('/ponto/escala/grupos/novo/', dados_grupo('ZZ Outra loja', B))
            t('não cria grupo em loja que não é dele', not ModeloEscala.objects.filter(nome='ZZ Outra loja').exists())
            r = cx.post('/ponto/escala/grupos/novo/', {**dados_grupo('ZZ Sem loja', A), 'setor': ''})
            t('grupo novo precisa de loja', not ModeloEscala.objects.filter(nome='ZZ Sem loja').exists())
        html = cx.get(f'/ponto/escala/grupos/?loja={A.pk}').content.decode()
        t('a lista mostra o cartão com a carga', 'ZZ Abertura' in html and '42h' in html)
        t('quem edita só a loja A não vê "Importar da Sólides"', 'Importar da Sólides' not in html)
        r = cx.post(f'/ponto/escala/grupos/{g.pk}/copiar/', {'lojas': [str(B.pk), str(C.pk)]})
        t('copiar para loja que não é dele não copia', not ModeloEscala.objects.filter(nome='ZZ Abertura', setor=B).exists())
        acesso.lojas.set([A, B, C])
        r = cx.post(f'/ponto/escala/grupos/{g.pk}/copiar/', {'lojas': [str(B.pk), str(C.pk)]})
        copias = ModeloEscala.objects.filter(nome='ZZ Abertura', setor__in=[B, C])
        t('copia para as lojas escolhidas, sem as pessoas', copias.count() == 2
          and all(c.horas_semana == 42 and not c.pessoas.exists() for c in copias))
        criados, pulados = modelos_escala.copiar_para_lojas(g, [B.pk], x)
        t('copiar de novo pula a loja que já tem', not criados and pulados == [B.name], (criados, pulados))
        q.sector = B
        q.save()
        t('pessoa que mudou de loja é apontada', modelos_escala.mudou_de_loja(g) == {q.pk})
        html = cx.get(f'/ponto/escala/grupos/?loja={A.pk}').content.decode()
        t('e o cartão mostra "mudou de loja"', 'mudou de loja' in html)
        t('a URL antiga leva para a nova', cg.get('/ponto/escala/modelos/').status_code in (301, 302)
          and cx.get('/ponto/escala/modelos/')['Location'].startswith('/ponto/escala/grupos/'))
        # Desde 11/12/2026 o gerente vê os grupos da loja dele; editar, só o que o grupo liberar.
        t('gerente vê os grupos da loja, sem editar', cg.get('/ponto/escala/grupos/').status_code == 200
          and cg.get(f'/ponto/escala/grupos/{g42.pk}/').status_code == 302)
        csa = Client()
        csa.force_login(sa)
        t('SUPERADMIN vê "Importar da Sólides"', 'Importar da Sólides' in csa.get('/ponto/escala/grupos/').content.decode())

    if ETAPA in ('tudo', 'solides'):
        print('== SÓLIDES COM GRUPOS POR LOJA ==')
        H = lambda h, m=0: (h * 60 + m) * 60000  # noqa: E731
        csa = Client()
        csa.force_login(sa)
        gA = grupo_42h('ZZ Sol 42h', A, tangerino_id=990001)
        gB = grupo_42h('ZZ Sol 42h', B, tangerino_id=990001)

        def post_grupo(g, **mudar):
            d = {'nome': g.nome, 'setor': str(g.setor_id), 'tangerino_id': str(g.tangerino_id or ''),
                 'pessoas': [str(x) for x in g.pessoas.values_list('colaborador_id', flat=True)]}
            for i in range(5):
                d.update({f'd{i}_entrada1': '08:00', f'd{i}_saida1': '12:00', f'd{i}_entrada2': '13:00',
                          f'd{i}_saida2': '17:00'})
            d.update({'d5_entrada1': '08:00', 'd5_saida1': '10:00', 'd6_folga': 'on'})
            d.update(mudar)
            with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[]):
                return csa.post(f'/ponto/escala/grupos/{g.pk}/', d)

        post_grupo(gA, nome='ZZ Sol 42h (abertura)')
        gA.refresh_from_db()
        t('mudar só o nome mantém a ligação com a Sólides', gA.tangerino_id == 990001 and gA.nome.endswith('(abertura)'))
        r = post_grupo(gA, d0_saida2='16:00')
        gA.refresh_from_db()
        gB.refresh_from_db()
        t('mudar um horário desliga o grupo da escala da Sólides', gA.tangerino_id is None)
        t('o outro grupo com a mesma escala continua ligado', gB.tangerino_id == 990001)

        escala = {'id': 990001, 'name': 'ZZ Sol 42h', 'standard': False, 'inactive': False,
                  'workScheduleTimetableList': [
                      {'day': d, 'startShift1': H(9), 'endShift1': H(13), 'startShift2': H(14), 'endShift2': H(18)}
                      for d in (2, 3, 4, 5, 6)] + [{'day': 7, 'startShift1': H(9), 'endShift1': H(11)}]}
        molde, criado = modelos_escala.importar_da_solides(escala, sa)
        gA.refresh_from_db()
        gB.refresh_from_db()
        t('reimportar cria/atualiza o molde sem loja', molde.setor_id is None and molde.tangerino_id == 990001)
        t('e atualiza o grupo de loja ainda ligado', gB.dias_por_semana()[0].entrada1 == time(9))
        t('o grupo desligado não muda', gA.dias_por_semana()[0].entrada1 == time(8))

        ua = mk('zzgr.solidesa')
        uc = mk('zzgr.solidesc', s=C)
        User.objects.filter(pk=ua.pk).update(tangerino_employee_id=88880001)
        User.objects.filter(pk=uc.pk).update(tangerino_employee_id=88880003)
        funcionarios = [{'id': 88880001, 'currentWorkSchedule': {'id': 990001}},
                        {'id': 88880003, 'currentWorkSchedule': {'id': 990001}}]
        with mock.patch('tangerino.client.listar_funcionarios', return_value=funcionarios):
            ligados = modelos_escala.pessoas_pela_solides(sa)
        ga = ModeloEscalaPessoa.objects.filter(colaborador=ua).select_related('modelo').first()
        gc = ModeloEscalaPessoa.objects.filter(colaborador=uc).select_related('modelo').first()
        t('ligar pela Sólides põe cada pessoa no grupo da loja dela', ligados == 2 and ga and gc
          and ga.modelo.setor_id == A.pk and gc.modelo.setor_id == C.pk
          and ga.modelo.tangerino_id == 990001 and gc.modelo.tangerino_id == 990001,
          (ligados, ga and ga.modelo.setor_id, gc and gc.modelo.setor_id))
        t('o grupo da loja C nasceu do molde', gc and gc.modelo.dias_por_semana()[0].entrada1 == time(9)
          and gc.modelo.pk != molde.pk)

        cfg.escala_solides_ativo = True
        cfg.save()
        gD = grupo_42h('ZZ Sol nova', C)
        ModeloEscalaDia.objects.filter(modelo=gD).delete()
        for d in range(5):
            ModeloEscalaDia.objects.create(modelo=gD, dia_semana=d, entrada1=time(9), saida1=time(13),
                                           entrada2=time(14), saida2=time(18))
        ModeloEscalaDia.objects.create(modelo=gD, dia_semana=5, entrada1=time(9), saida1=time(11))
        ModeloEscalaDia.objects.create(modelo=gD, dia_semana=6, folga=True)
        gD.aprovacao = ModeloEscala.APROVADA  # 10/12/2026: só grupo aprovado pela Diretoria vai para a Sólides
        gD.save(update_fields=['aprovacao'])
        with mock.patch('tangerino.client.criar_escala') as criar, \
                mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[]):
            ok_, msg = modelos_escala.criar_na_solides(gD, sa)
        gD.refresh_from_db()
        t('criar na Sólides com horários iguais reaproveita a escala que já existe', ok_ and not criar.called
          and gD.tangerino_id == 990001, msg)

    if ETAPA in ('tudo', 'revisao'):
        print('== REVISÃO FINAL (09/12/2026) ==')
        csa = Client()
        csa.force_login(sa)
        # 1) intervalo principal desconta da carga
        gi = ModeloEscala.objects.create(nome='ZZ Intervalo', setor=A)
        for d in range(6):
            ModeloEscalaDia.objects.create(modelo=gi, dia_semana=d, entrada1=time(8), saida1=time(17),
                                           intervalo_inicio=time(12), intervalo_fim=time(13))
        ModeloEscalaDia.objects.create(modelo=gi, dia_semana=6, folga=True)
        t('intervalo principal sai da carga (seg–sáb 08–17 com 12–13 = 48h)', gi.horas_semana == 48, gi.horas_semana)
        cel = gi.dias_por_semana()[0].para_escala()
        t('e vira o almoço na grade', cel['saida_almoco'] == time(12) and cel['volta_almoco'] == time(13))
        # 5) reimportar não reativa grupo de loja desligado
        H = lambda h, m=0: (h * 60 + m) * 60000  # noqa: E731
        gr = grupo_42h('ZZ Reat', A, tangerino_id=990077, inativo=True)
        modelos_escala.importar_da_solides({'id': 990077, 'name': 'ZZ Reat', 'inactive': False,
                                            'workScheduleTimetableList': [{'day': 2, 'startShift1': H(8), 'endShift1': H(17)}]}, sa)
        gr.refresh_from_db()
        t('reimportar não reativa o grupo de loja desligado', gr.inativo)
        # 6) a ligação com a Sólides não some ao salvar, e quem só edita grupo da loja não troca a escala
        gl = grupo_42h('ZZ Ligado', A, tangerino_id=990088)
        x2 = mk('zzgr.lojaa')
        ac2 = AcessoEscala.objects.create(user=x2, permissoes=['grupos.editar'], alcance=AcessoEscala.LOJAS)
        ac2.lojas.set([A])
        cx2 = Client()
        cx2.force_login(x2)
        d = {'nome': 'ZZ Ligado novo', 'setor': str(A.pk), 'tangerino_id': '990099'}
        for i in range(5):
            d.update({f'd{i}_entrada1': '08:00', f'd{i}_saida1': '12:00', f'd{i}_entrada2': '13:00', f'd{i}_saida2': '17:00'})
        d.update({'d5_entrada1': '08:00', 'd5_saida1': '10:00', 'd6_folga': 'on'})
        lista = [{'id': 1, 'name': 'Outra', 'inactive': False}]
        with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=lista):
            html = cx2.get(f'/ponto/escala/grupos/{gl.pk}/').content.decode()
            t('a escala ligada aparece selecionada mesmo fora da lista da Sólides', 'value="990088" selected' in html)
            cx2.post(f'/ponto/escala/grupos/{gl.pk}/', d)
        gl.refresh_from_db()
        t('quem só edita o grupo da loja não troca a escala da Sólides', gl.tangerino_id == 990088 and gl.nome == 'ZZ Ligado novo',
          (gl.tangerino_id, gl.nome))
        with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=lista):
            csa.post(f'/ponto/escala/grupos/{gl.pk}/', {**d, 'tangerino_id': '990099'})
        gl.refresh_from_db()
        t('o SUPERADMIN troca', gl.tangerino_id == 990099)

finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
