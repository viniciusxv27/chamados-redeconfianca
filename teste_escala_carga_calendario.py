"""Escala dos grupos: carga exata por estado, calendário com feriados e loja fechada (14/12/2026).

Pedido: "deve ter um calendario, exibindo os dias que forem feriados e podendo filtrar a loja ... Lojas de RJ e SP devem
ser obrigatoriamente 42h e ES deve ser obrigatoriamente 40h, nem mais e nem menos. As que estão diferentes disso hoje,
deve ter um alerta e na hora de criar não poder ... consegue inativar jardim camburi, para não aparecer aqui".

Banco real numa transação desfeita, cache LocMem; nada sai daqui.
"""
import json
import os
import re
import sys
from datetime import date, time
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings  # noqa: E402

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-car'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-car-local'},
}
django.setup()

from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from tangerino import feriados, modelos_escala  # noqa: E402
from tangerino.models import EscalaConfig, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa  # noqa: E402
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


def semana(n=1, sab=None, sai='17:00'):
    """seg–sex 08–12 · 13–``sai`` (40h com 17:00); sábado folga ou (entrada, saída); domingo folga."""
    pre = 'd' if n == 1 else f's{n}d'
    d = {f'{pre}5_folga': 'on', f'{pre}6_folga': 'on'}
    for x in range(5):
        d.update({f'{pre}{x}_entrada1': '08:00', f'{pre}{x}_saida1': '12:00', f'{pre}{x}_entrada2': '13:00',
                  f'{pre}{x}_saida2': sai})
    if sab:
        d.pop(f'{pre}5_folga')
        d.update({f'{pre}5_entrada1': sab[0], f'{pre}5_saida1': sab[1]})
    return d


def grupo(nome, setor, sabado=None, **kw):
    g = ModeloEscala.objects.create(nome=nome, setor=setor, cor='#0E7490', **kw)
    for n in range(7):
        if n < 5:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=n, entrada1=time(8), saida1=time(12),
                                           entrada2=time(13), saida2=time(17))
        elif n == 5 and sabado:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=n, entrada1=sabado[0], saida1=sabado[1])
        else:
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=n, folga=True)
    return g


marcador = transaction.atomic()
marcador.__enter__()
try:
    es = Sector.objects.create(name='Loja ZZ Carga ES', adabas='ESD0997-001')
    rj = Sector.objects.create(name='Loja ZZ Carga RJ', adabas='RJD0997-001')
    sp = Sector.objects.create(name='Loja ZZ Carga SP', adabas='SP0997-001')
    livre = Sector.objects.create(name='Loja ZZ Carga Sem Estado')
    velha = Sector.objects.create(name='Loja ZZ Carga Que Fechou', adabas='ESD0997-009')
    mk = lambda u, h='PADRAO', s=es: User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Carga', hierarchy=h, sector=s)
    sa, adm = mk('zzca.super', 'SUPERADMIN'), mk('zzca.adm', 'ADMIN')
    pessoa = mk('zzca.pessoa', s=rj)
    ger = mk('zzca.gerente', s=rj)
    ger.communication_groups.add(CommunicationGroup.objects.get_or_create(name='GERENTES')[0])
    cs, ca, cg = Client(), Client(), Client()
    cs.force_login(sa)
    ca.force_login(adm)
    cg.force_login(ger)
    NOVO = '/ponto/escala/grupos/novo/'

    def criar(nome, loja, semanas=1, **campos):
        r = cs.post(NOVO, {'setor': loja.pk, 'nome': nome, 'semanas': str(semanas), 'mes': '2026-12', **campos}, follow=True)
        return ModeloEscala.objects.filter(nome=nome).first(), r.content.decode()

    print('== CRIAR SÓ COM A CARGA CERTA ==')
    t('ES com 40h cria', criar('ZZ C1', es, **semana())[0] is not None)
    g, h = criar('ZZ C2', es, **semana(sab=('08:00', '10:00')))
    t('ES com 42h não cria', g is None and 'loja do ES trabalha 40h por semana' in h and '2h a mais' in h)
    t('RJ com 42h cria', criar('ZZ C3', rj, **semana(sab=('08:00', '10:00')))[0] is not None)
    g, h = criar('ZZ C4', rj, **semana())
    t('RJ com 40h não cria', g is None and '2h a menos' in h)
    t('SP com 42h cria', criar('ZZ C5', sp, **semana(sab=('08:00', '10:00')))[0] is not None)
    g, h = criar('ZZ C6', sp, **semana(sab=('08:00', '10:01')))
    t('um minuto a mais já não cria', g is None and '1min a mais' in h)
    g, h = criar('ZZ C7', es, 2, **semana(1, sab=('08:00', '12:00')), **semana(2, sai='16:12'))
    t('média de 40h com semanas de 44h e 36h não cria', g is None and 'Semana 1: 44h, 4h a mais' in h
      and 'Semana 2: 36h, 4h a menos' in h, h[h.find('Não salvei'):][:200])
    t('grupo sem horário nenhum não cria', criar('ZZ C8', es)[0] is None)
    t('o formulário volta com o que foi digitado', 'value="16:12"' in h or '16:12' in h)
    t('loja sem estado conhecido: não trava', criar('ZZ C9', livre, **semana(sab=('08:00', '12:00')))[0] is not None)
    t('Grajaú e Largo do Japonês são SP mesmo sem ADABAS',
      modelos_escala.carga_exigida(Sector(name='LOJA Grajaú')) == (42, 'SP')
      and modelos_escala.carga_exigida(Sector(name='Loja Largo do Japonês')) == (42, 'SP'))

    print('== EDITAR O QUE JÁ ESTAVA FORA ==')
    torto = grupo('ZZ Torto', rj)   # 40h no RJ
    URL = f'/ponto/escala/grupos/{torto.pk}/'
    base = {'setor': rj.pk, 'nome': 'ZZ Torto', 'semanas': '1'}
    h = cs.post(URL, {**base, **semana(), 'pessoas': [pessoa.pk]}, follow=True).content.decode()
    t('sem mexer nos horários salva (pessoas), com aviso', torto.pessoas.filter(colaborador=pessoa).exists()
      and 'continua fora da carga exigida' in h)
    cs.post(URL, {**base, 'nome': 'ZZ Torto mudado', **semana(sab=('08:00', '09:00'))})
    torto.refresh_from_db()
    t('mexeu e continua errado: não salva nada', torto.nome == 'ZZ Torto' and torto.minutos_semana == 2400)
    cs.post(URL, {**base, **semana(sab=('08:00', '12:00')), 'inativo': 'on'})
    torto.refresh_from_db()
    t('inativar pode, mesmo fora da carga', torto.inativo)
    cs.post(URL, {**base, **semana(sab=('08:00', '12:00'))})
    torto.refresh_from_db()
    t('reativar fora da carga não pode', torto.inativo)
    cs.post(URL, {**base, **semana(sab=('08:00', '10:00'))})
    torto = ModeloEscala.objects.get(pk=torto.pk)
    t('corrigido para 42h salva e reativa', not torto.inativo and torto.minutos_semana == 2520)
    cs.post(URL, {**base, 'setor': es.pk, **semana(sab=('08:00', '10:00'))})
    torto.refresh_from_db()
    t('trocar para loja de outra carga não pode', torto.setor_id == rj.pk)
    ModeloEscala.objects.filter(pk=torto.pk).update(gerente_horarios=True)
    cg.post(URL, {'semanas': '1', **semana()})
    t('o gerente também não salva fora da carga', ModeloEscala.objects.get(pk=torto.pk).minutos_semana == 2520)

    print('== COPIAR E LIGAR PELA SÓLIDES ==')
    r = cs.post(f'/ponto/escala/grupos/{torto.pk}/copiar/', {'lojas': [es.pk, sp.pk]}, follow=True).content.decode()
    t('copiar 42h: vai para SP e não para o ES', ModeloEscala.objects.filter(nome='ZZ Torto', setor=sp).exists()
      and not ModeloEscala.objects.filter(nome='ZZ Torto', setor=es).exists() and 'Não copiei para Loja ZZ Carga ES' in r)
    molde = grupo('ZZ Molde 44', None, sabado=(time(8), time(12)), tangerino_id=99887766)
    User.objects.filter(pk=pessoa.pk).update(tangerino_employee_id=99887755)
    ModeloEscalaPessoa.objects.filter(colaborador=pessoa).delete()
    fora = []
    with mock.patch('tangerino.client.listar_funcionarios',
                    return_value=[{'id': 99887755, 'currentWorkSchedule': {'id': 99887766}}]):
        n = modelos_escala.pessoas_pela_solides(sa, sem_carga=fora)
    t('escala de 44h da Sólides não vira grupo no RJ', n == 0 and fora == ['Pessoa Carga']
      and not ModeloEscala.objects.filter(nome='ZZ Molde 44', setor=rj).exists(), (n, fora))

    print('== ALERTA NA TELA ==')
    errado = grupo('ZZ Errado', rj)
    h = cs.get(f'/ponto/escala/grupos/?loja={rj.pk}').content.decode()
    t('alerta lista o grupo fora da carga e o que falta', 'data-fora-da-carga' in h and f'data-fora="{errado.pk}"' in h
      and '40h, 2h a menos que as 42h (RJ)' in h)
    t('o que está certo não entra', f'data-fora="{torto.pk}"' not in h)
    t('loja toda certa: sem alerta', 'data-fora-da-carga' not in cs.get(f'/ponto/escala/grupos/?loja={es.pk}').content.decode())

    print('== CALENDÁRIO ==')
    fer = {(f['d'], f['uf']): f['n'] for f in feriados.com_nome(2026)}
    t('nacionais com nome', fer[('2026-12-25', '')] == 'Natal' and fer[('2026-04-03', '')] == 'Sexta-feira Santa'
      and fer[('2026-06-04', '')] == 'Corpus Christi')
    t('estaduais de ES, RJ e SP', fer[('2026-04-13', 'ES')] == 'Nossa Senhora da Penha' and ('2026-04-23', 'RJ') in fer
      and ('2026-07-09', 'SP') in fer)
    t('os mesmos dias nacionais do relatório de ponto', {date.fromisoformat(d) for (d, uf) in fer if not uf} == feriados.do_ano(2026))
    ler = lambda h, i: json.loads(re.search(rf'<script id="{i}" type="application/json">(.*?)</script>', h, re.S).group(1))  # noqa: E731
    h = cs.get(f'/ponto/escala/grupos/?loja={rj.pk}').content.decode()
    t('na loja do RJ: feriados nacionais e do RJ', {f['uf'] for f in ler(h, 'euFeriados')} == {'', 'RJ'})
    t('o filtro de loja está na página e marcado', 'data-gr-loja' in h and f'<option value="{rj.pk}" selected>' in h)
    t('o calendário recebe só os grupos da loja', {x['loja'] for x in ler(h, 'euDados')} == {rj.pk})
    h = cs.get('/ponto/escala/grupos/').content.decode()
    t('todas as lojas: feriados dos três estados', {f['uf'] for f in ler(h, 'euFeriados')} == {'', 'ES', 'RJ', 'SP'})
    ModeloEscalaDia.objects.filter(modelo=errado, dia_semana=5).update(feriado=True)
    unida = modelos_escala.dados_visao_unida([ModeloEscala.objects.get(pk=errado.pk)])[0]
    t('folga marcada como feriado chega ao calendário', unida['feriados'] == {'1': [5]}, unida['feriados'])

    print('== LOJA QUE NÃO EXISTE MAIS ==')
    FECHAR = f'/ponto/escala/lojas/{velha.pk}/fechada/'
    t('antes: aparece entre as lojas sem escala', f'data-loja-sem-escala="{velha.pk}"' in h)
    t('só o SUPERADMIN', ca.post(FECHAR, {'fechar': '1'}).status_code == 404)
    cs.post(FECHAR, {'fechar': '1'})
    h = cs.get('/ponto/escala/grupos/').content.decode()
    t('fechada: some das lojas sem escala', f'data-loja-sem-escala="{velha.pk}"' not in h)
    t('e fica na configuração, para trazer de volta', 'data-lojas-fechadas' in h and velha.name in h)
    t('some do horário das lojas', velha.name not in cs.get('/ponto/escala/lojas/').content.decode())
    t('não cria grupo nela', criar('ZZ Na Fechada', velha, **semana())[0] is None)
    t('some da lista de lojas do formulário', f'<option value="{velha.pk}"' not in cs.get(NOVO).content.decode())
    t('o setor continua no portal', Sector.objects.filter(pk=velha.pk).exists())
    cs.post(FECHAR, {'fechar': '0'})
    t('trazer de volta', not EscalaConfig.get().lojas_fechadas.filter(pk=velha.pk).exists())
    cs.post(f'/ponto/escala/lojas/{rj.pk}/fechada/', {'fechar': '1'})
    t('loja com grupo ativo não fecha', not EscalaConfig.get().lojas_fechadas.filter(pk=rj.pk).exists())
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
