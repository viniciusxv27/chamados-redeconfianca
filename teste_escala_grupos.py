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
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
