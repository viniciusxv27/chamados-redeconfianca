"""Escala: grupos como tela principal, carga exigida por estado e aprovação da Diretoria (10/12/2026).

Pedido:
- "em /ponto/escala/, a visão principal deve ser a /ponto/escala/grupos/"
- "A Carga Horária requisitada das lojas deve vir automática, na hora de criar o grupo ou editar: lojas do ES 40
  horas, lojas do RJ e SP 42 horas"
- "Alguém do setor Diretoria (4) deve aprovar a escala do grupo quando for criada, as que já estão devem ir para
  aprovação. Deve aparecer um popup na home igual temos outros (independente de ser SUPERADMIN ou não)"

Transação desfeita no fim, cache LocMem. Nada vai para a Sólides (as travas respondem antes de qualquer envio).
"""
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-apr'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-apr-local'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client

from core.models import Notification
from tangerino import aprovacao_escala as apr
from tangerino import modelos_escala
from tangerino.models import AcessoEscala, ModeloEscala
from users.models import Sector, User

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


class Desfaz(Exception):
    pass


def dias(folga_sabado=True, sab=None):
    """seg–sex 08–12 · 13–17 (40h); sáb folga ou ``sab`` (entrada, saída); dom folga."""
    d = {}
    for n in range(5):
        d.update({f'd{n}_entrada1': '08:00', f'd{n}_saida1': '12:00', f'd{n}_entrada2': '13:00', f'd{n}_saida2': '17:00'})
    if sab:
        d.update({'d5_entrada1': sab[0], 'd5_saida1': sab[1]})
    else:
        d['d5_folga'] = 'on'
    d['d6_folga'] = 'on'
    return d


try:
    with transaction.atomic():
        es = Sector.objects.create(name='ZZ Apr Loja ES', adabas='ESD0998-001')
        rj = Sector.objects.create(name='ZZ Apr Loja RJ', adabas='RJD0998-001')
        sp = Sector.objects.create(name='ZZ Apr Loja SP', adabas='SP0998-001')
        sem = Sector.objects.create(name='ZZ Apr Loja Sem Adabas')
        diretoria = Sector.objects.get(pk=4)
        gerente = User.objects.create_user(username='zzapr.ger', email='zzapr.ger@exemplo-teste.local', password='x',
                                           first_name='ZZ', last_name='Gerente Apr', sector=es)
        AcessoEscala.objects.create(user=gerente, ativo=True, alcance=AcessoEscala.REDE,
                                    permissoes=['grupos.ver', 'grupos.editar', 'semana.ver', 'semana.editar'])
        dir_super = User.objects.create_user(username='zzapr.dirsa', email='zzapr.dirsa@exemplo-teste.local',
                                             password='x', first_name='ZZ', last_name='Diretor SA',
                                             hierarchy='SUPERADMIN', sector=diretoria)
        dir_comum = User.objects.create_user(username='zzapr.dir', email='zzapr.dir@exemplo-teste.local',
                                             password='x', first_name='ZZ', last_name='Diretor', sector=diretoria)
        super_fora = User.objects.create_user(username='zzapr.sa', email='zzapr.sa@exemplo-teste.local', password='x',
                                              first_name='ZZ', last_name='Super Fora', hierarchy='SUPERADMIN', sector=es)
        qualquer = User.objects.create_user(username='zzapr.qq', email='zzapr.qq@exemplo-teste.local', password='x',
                                            first_name='ZZ', last_name='Qualquer', sector=es)
        cg, cds, cdc, csf, cq = Client(), Client(), Client(), Client(), Client()
        cg.force_login(gerente); cds.force_login(dir_super); cdc.force_login(dir_comum)
        csf.force_login(super_fora); cq.force_login(qualquer)

        print('== GRUPOS É A TELA PRINCIPAL DA ESCALA ==')
        h = cg.get('/ponto/escala/grupos/').content.decode()
        t('menu lateral "Escala" abre os grupos', 'href="/ponto/escala/grupos/" data-rota="/ponto/escala/"' in h)
        t('aba "Escala" do ponto abre os grupos', 'href="/ponto/escala/grupos/"\n           class="tg-tab' in h)
        t('o menu "Mais" leva à escala da semana', 'href="/ponto/escala/" class="gr-item"' in h)
        r = cq.get('/ponto/escala/grupos/')
        t('quem não vê grupos cai na escala da semana', r.status_code == 302 and r.url == '/ponto/escala/',
          (r.status_code, getattr(r, 'url', '')))

        print('== CARGA EXIGIDA POR ESTADO ==')
        t('loja do ES: 40h', modelos_escala.carga_exigida(es) == (40, 'ES'))
        t('loja do RJ: 42h', modelos_escala.carga_exigida(rj) == (42, 'RJ'))
        t('loja de SP: 42h', modelos_escala.carga_exigida(sp) == (42, 'SP'))
        t('loja sem estado (sem ADABAS): nenhuma', modelos_escala.carga_exigida(sem) == (None, ''))
        r = cg.get(f'/ponto/escala/grupos/novo/?loja={rj.pk}')
        h = r.content.decode()
        t('o formulário leva a carga de cada loja', f'"{rj.pk}": {{"horas": 42, "uf": "RJ"}}' in h
          and f'"{es.pk}": {{"horas": 40, "uf": "ES"}}' in h, h[h.find('CARGAS'):h.find('CARGAS') + 120])
        t('mostra a carga exigida da loja escolhida', 'id="evExigida"' in h and 'Carga exigida' in h)

        print('== CRIAR: VAI PARA APROVAÇÃO ==')
        dados = {'setor': es.pk, 'nome': 'ZZ Apr Grupo ES', 'semanas': '1', **dias()}
        r = cg.post('/ponto/escala/grupos/novo/', dados, follow=True)
        g = ModeloEscala.objects.filter(nome='ZZ Apr Grupo ES').first()
        t('grupo criado fica aguardando a Diretoria', g is not None and g.aprovacao == ModeloEscala.PENDENTE)
        t('aviso de que foi para aprovação', 'aprovação da Diretoria' in r.content.decode())
        r = cg.post('/ponto/escala/grupos/novo/', {'setor': rj.pk, 'nome': 'ZZ Apr Grupo RJ 40', 'semanas': '1',
                                                    **dias()}, follow=True)
        t('carga diferente da exigida: não cria (14/12/2026)', 'loja do RJ trabalha 42h por semana' in r.content.decode()
          and not ModeloEscala.objects.filter(nome='ZZ Apr Grupo RJ 40').exists())
        t('grupo novo direto no banco também nasce pendente',
          ModeloEscala.objects.create(nome='ZZ Apr Direto', setor=sp).aprovacao == ModeloEscala.PENDENTE)
        h = cg.get(f'/ponto/escala/grupos/?loja={es.pk}').content.decode()
        t('a lista mostra que aguarda a Diretoria', 'Aguarda Diretoria' in h and 'data-aprovacao="pendente"' in h)

        print('== QUEM APROVA ==')
        t('Diretoria (SUPERADMIN) aprova', apr.e_diretoria(dir_super))
        t('Diretoria sem ser SUPERADMIN também', apr.e_diretoria(dir_comum))
        t('SUPERADMIN de fora da Diretoria não', not apr.e_diretoria(super_fora))
        t('tela de aprovação abre para a Diretoria', cdc.get('/ponto/escala/grupos/aprovacao/').status_code == 200)
        t('e não existe para os outros', csf.get('/ponto/escala/grupos/aprovacao/').status_code == 404
          and cg.get('/ponto/escala/grupos/aprovacao/').status_code == 404)
        h = cds.get('/ponto/escala/grupos/aprovacao/').content.decode()
        t('lista o grupo pendente com a carga e a exigida', 'ZZ Apr Grupo ES' in h and 'exigida 40h' in h)

        print('== DECIDIR ==')
        URL = '/ponto/escala/grupos/aprovacao/'
        cg.post(URL, {'acao': 'aprovar', 'grupo': g.pk})
        g.refresh_from_db()
        t('quem não é da Diretoria não aprova', g.aprovacao == ModeloEscala.PENDENTE)
        cdc.post(URL, {'acao': 'recusar', 'grupo': g.pk, 'motivo': ''})
        g.refresh_from_db()
        t('recusar sem motivo: não recusa', g.aprovacao == ModeloEscala.PENDENTE)
        cdc.post(URL, {'acao': 'recusar', 'grupo': g.pk, 'motivo': 'Sábado precisa de gente'})
        g.refresh_from_db()
        t('recusar com motivo', g.aprovacao == ModeloEscala.RECUSADA and g.aprovacao_motivo == 'Sábado precisa de gente'
          and g.aprovacao_por_id == dir_comum.pk and g.aprovacao_em is not None)
        t('quem criou é avisado no portal', Notification.objects.filter(user=gerente, title__icontains='recusad').exists())
        h = cg.get(f'/ponto/escala/grupos/?loja={es.pk}').content.decode()
        t('o cartão mostra a recusa e o motivo', 'Recusado pela Diretoria' in h and 'Sábado precisa de gente' in h)
        cg.post(f'/ponto/escala/grupos/{g.pk}/', {'setor': es.pk, 'nome': g.nome, 'semanas': '1', **dias()})
        g.refresh_from_db()
        t('salvar de novo o grupo recusado: volta para aprovação', g.aprovacao == ModeloEscala.PENDENTE)
        cds.post(URL, {'acao': 'aprovar', 'grupo': g.pk})
        g.refresh_from_db()
        t('aprovar', g.aprovacao == ModeloEscala.APROVADA and g.aprovacao_por_id == dir_super.pk)
        t('quem criou é avisado da aprovação', Notification.objects.filter(user=gerente, title__icontains='aprovad').exists())
        cg.post(f'/ponto/escala/grupos/{g.pk}/', {'setor': es.pk, 'nome': 'ZZ Apr Grupo ES renomeado', 'semanas': '1',
                                                   **dias()})
        g.refresh_from_db()
        t('mudar só o nome não pede nova aprovação', g.aprovacao == ModeloEscala.APROVADA)
        cg.post(f'/ponto/escala/grupos/{g.pk}/', {'setor': es.pk, 'nome': g.nome, 'semanas': '1',
                                                   **dias(), 'd0_entrada1': '07:00', 'd0_saida1': '11:00'})
        g.refresh_from_db()
        t('mudar os horários volta para aprovação', g.aprovacao == ModeloEscala.PENDENTE)
        outros = list(ModeloEscala.objects.filter(nome__startswith='ZZ Apr').exclude(pk=g.pk).values_list('pk', flat=True))
        cdc.post(URL, {'acao': 'aprovar_marcados', 'marcados': [str(x) for x in outros]})
        t('aprovar vários de uma vez', not ModeloEscala.objects.filter(pk__in=outros)
          .exclude(aprovacao=ModeloEscala.APROVADA).exists())

        print('== SÓLIDES SÓ DEPOIS DE APROVADO ==')
        ok_, msg = modelos_escala.criar_na_solides(g, dir_super)
        t('criar na Sólides: recusa o grupo pendente', not ok_ and 'Diretoria' in msg, msg)
        _tr, _pu, erros = modelos_escala.trocar_na_solides(g, g.criado_em.date(), dir_super)
        t('passar as pessoas na Sólides: recusa o grupo pendente', erros and 'Diretoria' in erros[0], erros)

        print('== POPUP NA HOME ==')
        def popup(c):
            return 'data-escala-aprovar' in c.get('/').content.decode()
        t('Diretoria SUPERADMIN vê o popup', popup(cds))
        t('Diretoria sem ser SUPERADMIN vê o popup', popup(cdc))
        t('SUPERADMIN de fora da Diretoria não vê', not popup(csf))
        t('quem não é da Diretoria não vê', not popup(cg))
        q = apr.popup_para(dir_comum)
        t('o popup conta os pendentes', q and q['quantidade'] >= 1, q)
        ModeloEscala.objects.filter(aprovacao=ModeloEscala.PENDENTE).update(aprovacao=ModeloEscala.APROVADA)
        t('sem nada pendente: sem popup', not popup(cdc) and apr.popup_para(dir_comum) is None)
        ModeloEscala.objects.filter(pk=g.pk).update(aprovacao=ModeloEscala.PENDENTE, inativo=True)
        t('grupo inativo não cobra aprovação', apr.popup_para(dir_comum) is None)
        raise Desfaz
except Desfaz:
    pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
