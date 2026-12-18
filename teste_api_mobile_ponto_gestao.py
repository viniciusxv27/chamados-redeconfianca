"""Ponto no app — gestão: equipe do dia, folha do mês, relatório (+ Excel), faltas, assiduidade,
férias da equipe e a escala da loja.

Transação desfeita no fim (nada fica no banco). Toda leitura do Tangerino é dublê, qualquer ida
à rede pelo ``requests`` levanta erro e o envio do alerta de faltas (WhatsApp) é dublê.
"""
import json
import os
import sys
from datetime import datetime, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from communications.models import CommunicationGroup
from folhaponto.models import FolhaPontoManagerPermission
from tangerino import client as tg_client
from tangerino.models import (AlertaFaltasConfig, ConfiguracaoTangerino, CoberturaPonto, Escala, EscalaDia,
                              MarcacaoPonto)
from users.models import Sector

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/ponto'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


EID, EID2 = 987650021, 987650022
hoje = timezone.localdate()
ontem = hoje - timedelta(days=1)


def ms(dia, h, m=0):
    return int(timezone.make_aware(datetime.combine(dia, time(h, m))).timestamp() * 1000)


PARES = [
    {'id': 21, 'dateIn': ms(hoje, 8), 'dateOut': ms(hoje, 12), 'employeeId': EID},
    {'id': 22, 'dateIn': ms(hoje, 13), 'dateOut': None, 'employeeId': EID},
    {'id': 23, 'dateIn': ms(ontem, 9), 'dateOut': ms(ontem, 17), 'employeeId': EID},
]
FUNCIONARIOS = [{'id': EID, 'name': 'ZZ Colab Tangerino', 'currentWorkSchedule': None,
                 'admissionDate': ms(hoje - timedelta(days=900), 0)},
                {'id': EID2, 'name': 'ZZ Outro Tangerino', 'currentWorkSchedule': None,
                 'admissionDate': ms(hoje - timedelta(days=400), 0)}]


def _marcacoes(inicio, fim, employee_id=None, **kw):
    return [p for p in PARES if employee_id in (None, p['employeeId'])
            and inicio <= tg_client.de_millis(p['dateIn']).date() <= fim]


rede = []


def _sem_rede(*a, **kw):
    import traceback
    rede.append((a[:3], [f'{q.filename.rsplit("/", 2)[-2]}/{q.name}' for q in traceback.extract_stack()[-9:-1]]))
    raise RuntimeError('rede bloqueada no teste')


envio_faltas = mock.MagicMock(name='alerta_faltas.enviar',
                              return_value={'enviados': 2, 'falhas': 0, 'ja_enviados': 0, 'sem_telefone': 0})
dubles = [
    mock.patch('requests.sessions.Session.request', side_effect=_sem_rede),
    mock.patch('tangerino.client._request', side_effect=_sem_rede),
    mock.patch('tangerino.client.integracao_ativa', return_value=True),
    mock.patch('tangerino.client.listar_marcacoes', side_effect=_marcacoes),
    mock.patch('tangerino.ponto.listar_marcacoes', side_effect=_marcacoes),
    mock.patch('tangerino.views.listar_marcacoes', side_effect=_marcacoes),
    mock.patch('tangerino.client.listar_funcionarios', return_value=FUNCIONARIOS),
    mock.patch('tangerino.views.listar_funcionarios', return_value=FUNCIONARIOS),
    mock.patch('tangerino.ferias.listar_funcionarios', return_value=FUNCIONARIOS),
    mock.patch('tangerino.ferias.listar_ferias', return_value=[]),
    mock.patch('tangerino.jornada.listar_funcionarios', return_value=FUNCIONARIOS),
    mock.patch('tangerino.jornada.listar_ajustes', return_value=[]),
    mock.patch('tangerino.sync.listar_funcionarios', return_value=FUNCIONARIOS),
    mock.patch('tangerino.sync.sincronizar_periodo', return_value={'dias': 0}),
    mock.patch('tangerino.alerta_faltas.enviar', envio_faltas),
    mock.patch('core.evolution.enviar_texto', return_value=(False, 'bloqueado no teste')),
    mock.patch('api_mobile.push._enfileirar'),
    *[mock.patch(f'tangerino.client.{n}', side_effect=AssertionError(f'{n} no teste'))
      for n in ('registrar_ponto', 'registrar_ponto_atrasado', 'enviar_foto', 'alterar_marcacao', 'excluir_marcacao')],
]
for d in dubles:
    d.start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Loja Gestão Ponto App')

    def novo(apelido, hierarquia='PADRAO', **kw):
        return User.objects.create_user(
            username=f'zzgest.{apelido}', email=f'zzgest.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia, **kw)

    colab = novo('colab', tangerino_employee_id=EID)
    outro = novo('outro', tangerino_employee_id=EID2)
    gestor = novo('gestor', hierarquia='SUPERADMIN')
    folhista = novo('folhista')                      # gere a Folha de Ponto: abre relatório, não a equipe
    FolhaPontoManagerPermission.objects.create(user=folhista, granted_by=gestor)

    grupo = CommunicationGroup.objects.create(name='ZZ Grupo Gestão Ponto App', created_by=gestor)
    grupo.members.add(colab, outro, folhista)
    config = ConfiguracaoTangerino.get()
    config.ativo, config.ferias_ativo, config.restrito_ao_grupo, config.grupo = True, True, True, grupo
    for campo in ('bloquear_sem_entrada', 'bloquear_durante_almoco', 'bloquear_saida_pendente'):
        setattr(config, campo, False)
    config.save()

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'android'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    cc, cg, cf = entrar(colab), entrar(gestor), entrar(folhista)

    def post(c, url, corpo):
        return c.post(url, json.dumps(corpo), content_type='application/json')

    print('== PAPÉIS ==')
    p = cg.get(f'{M}/gestao/').json()
    t('gestor: equipe, relatório, faltas (configura), assiduidade, férias, escala, administração',
      all(p[k] for k in ('equipe', 'relatorio', 'faltas', 'configura_faltas', 'assiduidade', 'ferias_equipe',
                         'escala_equipe', 'administracao', 'escolhe_pessoa')), p)
    p = cc.get(f'{M}/gestao/').json()
    t('colaborador: só a folha do mês', p['folha_mes'] and not any(p[k] for k in ('equipe', 'relatorio', 'faltas',
                                                                                   'assiduidade', 'ferias_equipe',
                                                                                   'escala_equipe')), p)
    p = cf.get(f'{M}/gestao/').json()
    t('quem gere a Folha: relatório/faltas/assiduidade, sem equipe nem configurar faltas',
      p['relatorio'] and p['faltas'] and p['assiduidade'] and not p['equipe'] and not p['configura_faltas'], p)
    t('resumo traz os papéis', cg.get(f'{M}/resumo/').json()['gestao']['equipe'] is True)

    print('\n== EQUIPE DO DIA ==')
    t('colaborador: 403', cc.get(f'{M}/equipe/').status_code == 403)
    t('quem só gere a Folha: 403', cf.get(f'{M}/equipe/').status_code == 403)
    r = cg.get(f'{M}/equipe/')
    j = r.json()
    linha = next((l for l in j.get('linhas', []) if l['employee_id'] == EID), None)
    t('gestor: quem bateu, com situação e batidas', r.status_code == 200 and linha and linha['situacao'] == 'TRABALHANDO'
      and [e['hora'] for e in linha['eventos']] == ['08:00', '12:00', '13:00'] and linha['usuario_id'] == colab.pk,
      r.content[:300])
    t('quem não bateu aparece em sem_marcacao', [l['employee_id'] for l in j['sem_marcacao']] == [EID2]
      and j['totais']['trabalhando'] == 1)
    j = cg.get(f'{M}/equipe/', {'setor': str(setor.pk)}).json()
    t('filtro de setor (setor do portal)', {l['employee_id'] for l in j['linhas']} == {EID}
      and any(o['valor'] == str(setor.pk) for o in j['setores']), j.get('setores'))
    j = cg.get(f'{M}/equipe/', {'dia': ontem.isoformat()}).json()
    t('outro dia', j['dia'] == ontem.isoformat() and [e['hora'] for e in j['linhas'][0]['eventos']] == ['09:00', '17:00'],
      j['linhas'][:1])

    print('\n== FOLHA DO MÊS ==')
    r = cc.get(f'{M}/folha-mes/')
    j = r.json()
    t('colaborador: o próprio mês', r.status_code == 200 and j['proprio'] and j['dias'] and j['dias'][0]['dia'].endswith('-01')
      and j['totais']['feito'] and j['pessoas'] == [], r.content[:300])
    r = cc.get(f'{M}/folha-mes/', {'usuario': outro.pk})
    t('colaborador não escolhe outra pessoa (fica com a própria)', r.json()['alvo']['id'] == colab.pk)
    r = cg.get(f'{M}/folha-mes/', {'usuario': colab.pk, 'ano': hoje.year, 'mes': hoje.month})
    t('gestor escolhe a pessoa', r.json()['alvo']['id'] == colab.pk and colab.pk in {p['id'] for p in r.json()['pessoas']})

    print('\n== RELATÓRIO ==')
    t('colaborador: 403', cc.get(f'{M}/relatorio/').status_code == 403)
    MarcacaoPonto.objects.create(employee_id=EID, usuario=colab, nome='ZZ Colab', data=ontem,
                                 entrada1=timezone.make_aware(datetime.combine(ontem, time(9))),
                                 saida1=timezone.make_aware(datetime.combine(ontem, time(17))),
                                 total_segundos=8 * 3600, previsto_segundos=8 * 3600, sincronizado_em=timezone.now())
    CoberturaPonto.objects.update_or_create(employee_id=EID, defaults={'desde': ontem - timedelta(days=40), 'ate': hoje})
    r = cf.get(f'{M}/relatorio/', {'de': ontem.isoformat(), 'ate': ontem.isoformat(), 'usuario': colab.pk})
    j = r.json()
    t('quem gere a Folha abre o relatório (linha do dia, resumo, filtros)', r.status_code == 200
      and [l['data'] for l in j['linhas']] == [ontem.isoformat()] and j['resumo']['dias'] == 1
      and j['linhas'][0]['batidas'][:2] == ['09:00', '17:00'], r.content[:400])
    t('a linha traz a pendência da regra (almoço sem batida)', j['linhas'][0]['tem_pendencia'], j['linhas'][0])
    url = j['excel']
    r = Client().get(url.split('testserver', 1)[1])
    corpo = b''.join(r.streaming_content) if r.status_code == 200 else b''
    t('Excel pelo link assinado (mesma planilha da web)', r.status_code == 200 and corpo[:2] == b'PK'
      and 'spreadsheetml' in r['Content-Type'], r.status_code)
    from django.core import signing
    alheio = signing.dumps({'u': colab.pk, 't': 'ponto_relatorio_xlsx', 'i': 'de=2026-01-01'}, salt='api_mobile.arquivo',
                           compress=True)
    t('Excel no nome de quem não pode: 404', Client().get(f'{BASE}/arquivo/{alheio}/').status_code == 404)

    print('\n== FALTAS DA SEMANA ==')
    from tangerino import alerta_faltas
    semana_ini, semana_fim = alerta_faltas.semana_fechada(hoje)
    loja_fake = [{'setor': setor, 'setor_id': setor.pk, 'nome': setor.name, 'e_loja': True,
                  'pessoas': [{'user': colab, 'nome': 'ZZColab Teste', 'dias': [semana_ini]}], 'faltas': 1,
                  'gerentes': [{'user': gestor, 'nome': 'ZZGestor', 'numero': ''}], 'grupo': ''}]
    with mock.patch('tangerino.alerta_faltas.lojas_com_faltas', return_value=loja_fake):
        t('colaborador: 403', cc.get(f'{M}/faltas/').status_code == 403)
        r = cf.get(f'{M}/faltas/')
        j = r.json()
        t('prévia: loja, quem faltou, a quem vai e o texto do DP', r.status_code == 200 and j['faltas'] == 1
          and j['lojas'][0]['pessoas'][0]['dias'] == [semana_ini.isoformat()] and j['texto_dp']
          and j['inicio'] == semana_ini.isoformat() and len(j['semanas']) == 8, r.content[:300])
        t('quem gere a Folha não configura', j['pode_configurar'] is False and j['pessoas_dp'] == [])
        t('POST de quem não configura: 403', post(cf, f'{M}/faltas/', {'secao': 'enviar'}).status_code == 403)
        j = cg.get(f'{M}/faltas/').json()
        t('SUPERADMIN configura (pessoas e configuração)', j['pode_configurar'] and j['pessoas_dp'] and 'ativo' in j['config'])
        r = post(cg, f'{M}/faltas/', {'secao': 'config', 'ativo': False, 'gerentes': True, 'grupo_da_loja': False,
                                      'dia_semana': 4, 'hora_envio': '10:30', 'orientacao': 'ZZ falar com o DP',
                                      'dp': [gestor.pk]})
        cfg = AlertaFaltasConfig.get()
        t('configurar pela view da web (desligado, sexta 10:30, DP)', r.status_code == 200 and not cfg.ativo
          and cfg.dia_semana == 4 and cfg.hora_envio.strftime('%H:%M') == '10:30' and cfg.orientacao == 'ZZ falar com o DP'
          and list(cfg.dp.values_list('id', flat=True)) == [gestor.pk], r.content[:300])
        r = post(cg, f'{M}/faltas/', {'secao': 'enviar', 'semana': semana_ini.isoformat(), 'reenviar': True})
        ca = envio_faltas.call_args
        t('mandar agora: view da web chama alerta_faltas.enviar (dublê)', r.status_code == 200 and ca is not None
          and ca.args[:2] == (semana_ini, semana_fim) and ca.kwargs.get('reenviar') is True and ca.kwargs.get('manual'),
          r.content[:300])
        r = post(cg, f'{M}/faltas/', {'secao': 'enviar', 'para': 'eu'})
        t('"só para mim" sem telefone: erro da view', r.status_code == 400 and 'telefone' in r.json()['erro'], r.content[:200])

    print('\n== ASSIDUIDADE ==')
    conta = {'previsto': 8 * 3600 * 20, 'faltou': 3600 * 8, 'dias_previstos': 20, 'trabalhados': 19, 'faltas': 1,
             'esquecimentos': 2, 'corretos': 17, 'ajustes': 1, 'loja_id': setor.pk}
    with mock.patch('tangerino.assiduidade.mes', return_value={colab.pk: conta}):
        t('colaborador: 403', cc.get(f'{M}/assiduidade/').status_code == 403)
        r = cf.get(f'{M}/assiduidade/', {'meses': 3})
        j = r.json()
        t('visão: rede por mês, loja e pessoa (números em float)', r.status_code == 200 and len(j['rede']) == 3
          and j['lojas'][0]['nome'] == setor.name and j['pessoas'][0]['id'] == colab.pk
          and isinstance(j['rede'][0]['absenteismo'], float) and j['rede'][0]['faixa'], r.content[:300])
        r = cf.get(f'{M}/assiduidade/', {'meses': 2, 'setor': setor.pk})
        t('filtro de loja e meses', r.json()['meses'] == 2 and r.json()['setor'] == setor.pk and len(r.json()['rede']) == 2)

    print('\n== FÉRIAS DA EQUIPE ==')
    t('colaborador: 403', cc.get(f'{M}/ferias-equipe/').status_code == 403)
    # Sem a Programação de Férias do DP importada, o panorama é o do Tangerino (18/12/2026).
    with mock.patch('tangerino.ferias_planilha.importacao_atual', return_value=None):
        r = cg.get(f'{M}/ferias-equipe/')
        j = r.json()
        t('gestor: panorama com as pessoas do Tangerino', r.status_code == 200 and j['total_pessoas'] == 2
          and {l['employee_id'] for l in j['linhas']} == {EID, EID2} and j['fonte'] == 'tangerino', r.content[:300])
        j = cg.get(f'{M}/ferias-equipe/', {'setor': str(setor.pk)}).json()
        t('filtro de setor', j['total_pessoas'] == 2 and j['setor'] == str(setor.pk))
    # Com a planilha importada (o banco real tem uma), a lista vem dela. Só contagens no log: os nomes são reais.
    from tangerino import ferias_planilha
    imp = ferias_planilha.importacao_atual()
    if imp:
        j = cg.get(f'{M}/ferias-equipe/').json()
        t('gestor: com a planilha do DP importada, a lista é a dela', j['fonte'] == 'planilha'
          and j['total_pessoas'] == imp.linhas.count() and not j['erro'], (j.get('fonte'), j.get('total_pessoas')))

    print('\n== ESCALA DA LOJA ==')
    t('colaborador: 403 na grade', cc.get(f'{M}/escala/equipe/').status_code == 403)
    t('colaborador: 403 ao salvar', post(cc, f'{M}/escala/salvar/', {'colaborador': colab.pk}).status_code == 403)
    segunda = hoje - timedelta(days=hoje.weekday())
    r = cg.get(f'{M}/escala/equipe/', {'inicio': segunda.isoformat(), 'setor': setor.pk})
    j = r.json()
    t('grade da semana (quem o gestor escala no setor)', r.status_code == 200 and j['semana_inicio'] == segunda.isoformat()
      and {l['colaborador']['id'] for l in j['linhas']} >= {colab.pk, outro.pk, folhista.pk}
      and gestor.pk not in {l['colaborador']['id'] for l in j['linhas']} and len(j['dias']) == 7, r.content[:300])
    dias = [{'data': (segunda + timedelta(days=i)).isoformat(), 'tipo': 'TRABALHO', 'entrada': '08:00',
             'saida_almoco': '12:00', 'volta_almoco': '13:00', 'saida': '17:00'} for i in range(5)]
    dias += [{'data': (segunda + timedelta(days=5)).isoformat(), 'tipo': 'FOLGA'},
             {'data': (segunda + timedelta(days=6)).isoformat(), 'tipo': 'FERIADO'}]
    r = post(cg, f'{M}/escala/salvar/', {'inicio': segunda.isoformat(), 'colaborador': colab.pk, 'setor': setor.pk, 'dias': dias})
    esc = Escala.objects.filter(colaborador=colab, semana_inicio=segunda).first()
    ed = {d.data: d for d in EscalaDia.objects.filter(escala=esc)} if esc else {}
    t('salvar a semana de uma pessoa pela view', r.status_code == 200 and len(ed) == 7
      and ed[segunda].entrada == time(8) and ed[segunda].saida == time(17)
      and ed[segunda + timedelta(days=5)].folga and ed[segunda + timedelta(days=6)].feriado, (r.content[:200], len(ed)))
    j = cg.get(f'{M}/escala/equipe/', {'inicio': segunda.isoformat(), 'setor': setor.pk}).json()
    lc = next(l for l in j['linhas'] if l['colaborador']['id'] == colab.pk)
    t('grade mostra as horas (40h)', lc['horas'] == 40 and lc['celulas'][0]['entrada'] == '08:00'
      and lc['celulas'][5]['tipo'] == 'FOLGA', lc)
    r = post(cg, f'{M}/escala/replicar/', {'inicio': (segunda + timedelta(days=7)).isoformat(), 'setor': setor.pk})
    prox = Escala.objects.filter(colaborador=colab, semana_inicio=segunda + timedelta(days=7)).first()
    t('replicar a semana passada', r.status_code == 200 and prox and prox.dias.count() == 7
      and 'replicada' in r.json()['mensagem'], r.content[:200])
    r = post(cg, f'{M}/escala/salvar/', {'inicio': segunda.isoformat(), 'colaborador': gestor.pk, 'dias': dias})
    t('quem não é escalável não é gravado (trava da view)', r.status_code == 200
      and not Escala.objects.filter(colaborador=gestor).exists() and '0 colaborador' in r.json()['mensagem'], r.content[:200])

    # 4f9f648a (03/12/2026): pessoa sem cadastro aparece à parte e pode ser atrelada a um usuário PADRÃO do setor.
    joao = Escala.objects.create(nome_avulso='ZZ João Sem Cadastro', setor=setor, semana_inicio=segunda)
    EscalaDia.objects.create(escala=joao, data=segunda + timedelta(days=1), entrada=time(9), saida=time(18))
    j = cg.get(f'{M}/escala/equipe/', {'inicio': segunda.isoformat(), 'setor': setor.pk}).json()
    sc = next((p for p in j.get('sem_cadastro', []) if p['id'] == joao.pk), None)
    t('grade traz a pessoa sem cadastro com quem pode receber', sc and sc['nome'] == 'ZZ João Sem Cadastro'
      and sc['celulas'][1]['entrada'] == '09:00' and outro.pk in {u['id'] for u in sc['atrelar']}
      and gestor.pk not in {u['id'] for u in sc['atrelar']}, sc)
    t('colaborador: 403 ao atrelar', post(cc, f'{M}/escala/sem-cadastro/{joao.pk}/atrelar/', {'usuario': outro.pk}).status_code == 403)
    r = post(cg, f'{M}/escala/sem-cadastro/{joao.pk}/atrelar/', {'usuario': gestor.pk, 'setor': setor.pk})
    t('atrelar a quem não é PADRÃO do setor: 400 com a frase da web', r.status_code == 400
      and 'PADRÃO' in r.json().get('erro', ''), r.content[:200])
    r = post(cg, f'{M}/escala/sem-cadastro/{joao.pk}/atrelar/', {'usuario': outro.pk, 'setor': setor.pk})
    joao.refresh_from_db()
    t('atrelada: a semana vira do cadastro', r.status_code == 200 and joao.colaborador_id == outro.pk
      and 'atrelado' in r.json()['mensagem'], r.content[:200])

    print('\n== NADA SAIU ==')
    t('nenhuma ida à rede', rede == [], rede)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for d in dubles:
        d.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
