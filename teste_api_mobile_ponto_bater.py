"""Ponto no app: bater ponto, marcação retroativa, trava de jornada e ajuste de ponto na Sólides.

Roda dentro de uma transação desfeita no fim: não grava nada no banco. NINGUÉM bate ponto de
verdade: ``registrar_ponto``/``registrar_ponto_atrasado``/``enviar_foto``/``alterar_marcacao``/
``excluir_marcacao`` são dublês em todos os lugares onde estão importados, e qualquer ida à rede
pelo ``requests`` levanta erro.
"""
import json
import os
import sys
from datetime import datetime, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
# Caches em memória ANTES do setup: o 'default' é o Redis remoto compartilhado.
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.db import transaction
from django.test import Client
from django.utils import timezone

from communications.models import CommunicationGroup
from tangerino import client as tg_client
from tangerino.models import ConfiguracaoTangerino, RegistroPontoPortal, SolicitacaoAjustePonto as Sol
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


EID, EID2 = 987650011, 987650012
hoje = timezone.localdate()
ontem = hoje - timedelta(days=1)


def ms(dia, h, m=0):
    return int(timezone.make_aware(datetime.combine(dia, time(h, m))).timestamp() * 1000)


# Hoje: entrou às 8h e está trabalhando (próxima ação = SAÍDA). Ontem: entrada sem saída.
PARES = [
    {'id': 11, 'dateIn': ms(ontem, 8), 'dateOut': None, 'employeeId': EID},
    {'id': 12, 'dateIn': ms(hoje, 8), 'dateOut': None, 'employeeId': EID},
]


def _marcacoes(inicio, fim, employee_id=None, **kw):
    return [p for p in PARES if employee_id in (None, p['employeeId'])
            and inicio <= tg_client.de_millis(p['dateIn']).date() <= fim]


rede = []


def _sem_rede(*a, **kw):
    rede.append(a[:3])
    raise RuntimeError('rede bloqueada no teste')


escritas = {n: mock.MagicMock(name=n) for n in ('registrar_ponto', 'registrar_ponto_atrasado', 'enviar_foto',
                                                 'alterar_marcacao', 'excluir_marcacao')}
escritas['registrar_ponto'].return_value = {'success': True, 'nsr': 4242, '_foto_url': 'https://foto.zz/1.jpg'}
escritas['registrar_ponto_atrasado'].return_value = {'success': True}
escritas['alterar_marcacao'].return_value = {'success': True}
escritas['excluir_marcacao'].return_value = {'success': True}
achar = mock.MagicMock(name='achar_marcacao', return_value=(555, {}))
JUST = [{'id': 7, 'description': 'ZZ Esquecimento'}]

dubles = [
    mock.patch('requests.sessions.Session.request', side_effect=_sem_rede),
    mock.patch('tangerino.client._request', side_effect=_sem_rede),
    mock.patch('tangerino.client.integracao_ativa', return_value=True),
    mock.patch('tangerino.client.listar_marcacoes', side_effect=_marcacoes),
    mock.patch('tangerino.ponto.listar_marcacoes', side_effect=_marcacoes),
    mock.patch('tangerino.views.listar_marcacoes', side_effect=_marcacoes),
    mock.patch('tangerino.views.listar_funcionarios', return_value=[{'id': EID, 'currentWorkSchedule': None}]),
    mock.patch('tangerino.views.registro_web_disponivel', return_value=True),
    mock.patch('tangerino.client.justificativas_edicao', return_value=JUST),
    mock.patch('tangerino.views.justificativas_edicao', return_value=JUST),
    mock.patch('tangerino.ajustes.achar_marcacao', achar),
    mock.patch('tangerino.sync.sincronizar_periodo', return_value={'dias': 0}),
    mock.patch('api_mobile.push._enfileirar'),
    *[mock.patch(f'tangerino.client.{n}', escritas[n]) for n in escritas],
    mock.patch('tangerino.views.registrar_ponto', escritas['registrar_ponto']),
    mock.patch('tangerino.views.registrar_ponto_atrasado', escritas['registrar_ponto_atrasado']),
    *[mock.patch(f'tangerino.ajustes.{n}', escritas[n]) for n in ('registrar_ponto_atrasado', 'alterar_marcacao',
                                                                   'excluir_marcacao')],
]
for d in dubles:
    d.start()

FOTO = 'data:image/jpeg;base64,' + 'A' * 400

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Loja Bater App')
    setor_dp = Sector.objects.create(name='ZZ DP Ajustes App')

    def novo(apelido, hierarquia='PADRAO', s=setor, **kw):
        return User.objects.create_user(
            username=f'zzbater.{apelido}', email=f'zzbater.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=s, hierarchy=hierarquia, **kw)

    colab = novo('colab', tangerino_employee_id=EID)
    outro = novo('outro', tangerino_employee_id=EID2)
    fora = novo('fora')
    dp = novo('dp', s=setor_dp)

    grupo = CommunicationGroup.objects.create(name='ZZ Grupo Bater App', created_by=dp)
    grupo.members.add(colab, outro, dp)
    config = ConfiguracaoTangerino.get()
    config.ativo, config.restrito_ao_grupo, config.grupo = True, True, grupo
    config.permitir_bater_ponto, config.permitir_ponto_atrasado, config.exigir_foto = True, True, True
    config.ajustes_ativo, config.ajustes_setor = False, None
    for campo in ('bloquear_sem_entrada', 'bloquear_durante_almoco', 'bloquear_saida_pendente', 'avisar_almoco'):
        setattr(config, campo, False)
    config.save()

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'android'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}', HTTP_USER_AGENT='RedeConfiancaApp/teste')

    cc, co, cf, cd = entrar(colab), entrar(outro), entrar(fora), entrar(dp)

    def post(c, url, corpo):
        return c.post(url, json.dumps(corpo), content_type='application/json')

    print('== ESTADO DO BOTÃO (GET bater/) ==')
    r = cc.get(f'{M}/bater/')
    j = r.json()
    t('responde com as regras da web', r.status_code == 200 and j['pode_bater'] and j['pode_atrasado']
      and j['exige_foto'] and not j['registro_indisponivel'], r.content[:300])
    t('status do dia: trabalhando, próxima ação = saída', j['disponivel'] and j['situacao'] == 'TRABALHANDO'
      and j['proxima_acao'] == 'SAIDA' and [e['hora'] for e in j['eventos']] == ['08:00'], j)
    t('pendência de ontem (entrada sem saída)', [p['dia'] for p in j['pendencias']] == [ontem.isoformat()], j['pendencias'])
    t('justificativas da retroativa vêm da Sólides', j['justificativas'] == [{'id': 7, 'nome': 'ZZ Esquecimento'}])
    t('fora do grupo do ponto: 403', cf.get(f'{M}/bater/').status_code == 403)
    with mock.patch('tangerino.views.registro_web_disponivel', return_value=False):
        j = cc.get(f'{M}/bater/').json()
        t('Sólides fora do ar: sem botão, com o relógio web', not j['pode_bater'] and j['registro_indisponivel']
          and j['url_relogio_web'].startswith('http'), j)
    config.permitir_bater_ponto = config.permitir_ponto_atrasado = False
    config.save()
    j = cc.get(f'{M}/bater/').json()
    t('interruptor do RH desligado: o app mostra desligado', not j['pode_bater'] and not j['pode_atrasado']
      and j['registro_desligado'], j)
    r = post(cc, f'{M}/bater/', {'foto': FOTO})
    t('desligado: POST recusado pela própria view (403)', r.status_code == 403 and not r.json()['sucesso']
      and 'desligado' in r.json()['erro'], r.content[:200])
    t('desligado: nada foi para a Sólides', not escritas['registrar_ponto'].called)
    r = cc.get(f'{M}/resumo/').json()
    t('resumo: registro_ligado acompanha o interruptor', r['registro_ligado'] is False)
    config.permitir_bater_ponto = config.permitir_ponto_atrasado = True
    config.save()
    t('resumo: ligado de novo', cc.get(f'{M}/resumo/').json()['registro_ligado'] is True)

    print('\n== BATER PONTO (POST bater/) ==')
    r = post(cc, f'{M}/bater/', {'latitude': -20.3, 'longitude': -40.29})
    t('foto obrigatória: 400 sem foto', r.status_code == 400 and 'foto' in r.json()['erro'], r.content[:200])
    antes = RegistroPontoPortal.objects.filter(usuario=colab).count()
    caches['local'].set(f'api_mobile:bloqueio:{colab.pk}', {'tipo': 'jornada', 'titulo': 'x', 'mensagem': 'x', 'caminho_web': '/'}, 60)
    r = post(cc, f'{M}/bater/', {'foto': FOTO, 'latitude': -20.3, 'longitude': -40.29})
    j = r.json()
    t('bate com foto e localização', r.status_code == 200 and j['sucesso'] and j['nsr'] == 4242 and j['avisos'] == [],
      r.content[:300])
    kw = escritas['registrar_ponto'].call_args.kwargs if escritas['registrar_ponto'].called else {}
    args = escritas['registrar_ponto'].call_args.args if escritas['registrar_ponto'].called else ()
    t('registrar_ponto (dublê) recebeu employee, foto e coordenadas', args[:1] == (EID,) and kw.get('foto_base64') == FOTO
      and kw.get('latitude') == -20.3 and kw.get('longitude') == -40.29, (args, {k: str(v)[:30] for k, v in kw.items()}))
    reg = RegistroPontoPortal.objects.filter(usuario=colab).order_by('-pk').first()
    t('RegistroPontoPortal gravado como na web', RegistroPontoPortal.objects.filter(usuario=colab).count() == antes + 1
      and reg.sucesso and reg.com_foto and reg.foto_url == 'https://foto.zz/1.jpg'
      and reg.user_agent == 'RedeConfiancaApp/teste', reg and (reg.sucesso, reg.com_foto, reg.foto_url))
    t('cache do bloqueio do app limpo depois de bater', caches['local'].get(f'api_mobile:bloqueio:{colab.pk}') is None)
    r = post(cc, f'{M}/bater/', {'foto': FOTO})
    t('sem localização: entra, com o aviso da web', r.json()['sucesso'] and any('localização' in a for a in r.json()['avisos']))

    escritas['registrar_ponto'].side_effect = tg_client.TangerinoError('Tangerino respondeu 500 em /register/web/1.1')
    r = post(cc, f'{M}/bater/', {'foto': FOTO})
    j = r.json()
    t('Sólides recusa: 200 com sucesso=false e o motivo legível', r.status_code == 200 and j['sucesso'] is False
      and 'NÃO ter sido registrado' in j['erro'], r.content[:300])
    t('falha também fica no RegistroPontoPortal', RegistroPontoPortal.objects.filter(usuario=colab, sucesso=False).exists())
    escritas['registrar_ponto'].side_effect = tg_client.TangerinoError('Tangerino respondeu 404 em /register/web/1.1')
    j = post(cc, f'{M}/bater/', {'foto': FOTO}).json()
    t('404 da Sólides: manda para o relógio web', j['sucesso'] is False and j.get('url_relogio_web'), j)
    escritas['registrar_ponto'].side_effect = None

    print('\n== MARCAÇÃO RETROATIVA ==')
    r = post(cc, f'{M}/bater/', {'atrasado': True, 'quando': f'{ontem.isoformat()}T18:00', 'foto': FOTO})
    t('sem justificativa: 400', r.status_code == 400 and 'justificativa' in r.json()['erro'], r.content[:200])
    r = post(cc, f'{M}/bater/', {'atrasado': True, 'quando': f'{(hoje + timedelta(days=1)).isoformat()}T08:00',
                                 'justificativa_id': 7, 'foto': FOTO})
    t('no futuro: 400', r.status_code == 400 and 'futuro' in r.json()['erro'])
    r = post(cc, f'{M}/bater/', {'atrasado': True, 'quando': f'{ontem.isoformat()}T18:00', 'justificativa_id': 7,
                                 'justificativa_texto': 'ZZ Esquecimento', 'observacao': 'ZZ esqueci', 'foto': FOTO})
    ca = escritas['registrar_ponto_atrasado'].call_args
    t('retroativa vai por registrar_ponto_atrasado (dublê)', r.status_code == 200 and r.json()['sucesso'] and ca is not None
      and ca.args[0] == EID and ca.args[2] == 7 and timezone.localtime(ca.args[1]).hour == 18, r.content[:200])
    config.permitir_ponto_atrasado = False
    config.save()
    r = post(cc, f'{M}/bater/', {'atrasado': True, 'quando': f'{ontem.isoformat()}T18:00', 'justificativa_id': 7, 'foto': FOTO})
    t('retroativa desligada: 403', r.status_code == 403)
    config.permitir_ponto_atrasado = True
    config.save()
    j = cf.post(f'{M}/bater/', json.dumps({'foto': FOTO}), content_type='application/json')
    t('fora do grupo: 403 no POST', j.status_code == 403)
    with mock.patch.object(ConfiguracaoTangerino, 'libera_ponto', return_value=False):
        t('ponto desligado para a pessoa: 403', post(cc, f'{M}/bater/', {'foto': FOTO}).status_code == 403)
    sem_vinculo = novo('semvinc')
    grupo.members.add(sem_vinculo)
    r = post(entrar(sem_vinculo), f'{M}/bater/', {'foto': FOTO})
    t('sem vínculo com a Sólides: 400 da view', r.status_code == 400 and 'vinculado' in r.json()['erro'])

    print('\n== TRAVA DE JORNADA ==')
    trava = {'tipo': 'jornada', 'titulo': 'Jornada pendente no ponto', 'mensagem': 'Há uma pendência.', 'caminho_web': '/ponto/bloqueado/'}
    with mock.patch('api_mobile.permissoes.bloqueio_atual', return_value=trava):
        t('bater segue aberto (como /api/tangerino/ponto/ na web)', cc.get(f'{M}/bater/').status_code == 200)
        t('Meu ponto segue aberto (como /ponto/)', cc.get(f'{M}/marcacoes/').status_code == 200)
        r = cc.get(f'{M}/resumo/')
        t('resumo aberto e avisa a trava', r.status_code == 200 and r.json()['jornada_bloqueada'] is True)
        t('solicitações fechadas (423)', cc.get(f'{M}/solicitacoes/').status_code == 423)
        t('férias fechadas (423)', cc.get(f'{M}/ferias/').status_code == 423)
        t('opções do ajuste abertas (o "Meu ponto" mostra)', cc.get(f'{M}/ajustes-solides/').status_code == 200)
        t('pedir ajuste fechado (423, como /ponto/ajustes/solicitar/)',
          post(cc, f'{M}/ajustes-solides/', {'tipo': 'INCLUIR', 'dia': ontem.isoformat()}).status_code == 423)
        t('painel do setor fechado (423)', cc.get(f'{M}/ajustes-solides/painel/').status_code == 423)
        t('relatório fechado (423)', cc.get(f'{M}/relatorio/').status_code == 423)
        t('outro módulo continua fechado (423)', cc.get(f'{BASE}/m/folha_ponto/').status_code == 423)
    t('sem trava: resumo diz que não está bloqueado', cc.get(f'{M}/resumo/').json()['jornada_bloqueada'] is False)
    config.bloquear_sem_entrada = True
    config.save()
    motivo = {'motivo': 'SAIDA_PENDENTE', 'titulo': 'Você tem um ponto em aberto', 'texto': 'ZZ', 'dia': ontem}
    with mock.patch('tangerino.middleware.decidir_bloqueio', return_value=motivo):
        r = cc.get(f'{M}/jornada/')
        j = r.json()
        t('jornada: motivo da trava e o botão', r.status_code == 200 and j['bloqueado'] and
          j['motivo']['motivo'] == 'SAIDA_PENDENTE' and j['registro']['pode_bater'], r.content[:300])
    with mock.patch('tangerino.middleware.decidir_bloqueio', return_value=None):
        r = cc.post(f'{M}/jornada/')
        t('reconferir: liberado', r.status_code == 200 and r.json()['bloqueado'] is False)
    config.bloquear_sem_entrada = False
    config.save()

    print('\n== AJUSTE NA SÓLIDES: desligado ==')
    r = cc.get(f'{M}/ajustes-solides/')
    t('desligado: ligado=false', r.status_code == 200 and r.json()['ligado'] is False and r.json()['pedidos'] == [])
    r = post(cc, f'{M}/ajustes-solides/', {'tipo': 'INCLUIR', 'dia': ontem.isoformat(), 'novo': f'{ontem}T18:00',
                                           'motivo': 'ZZ esqueci a saída', 'justificativa_id': 7})
    t('desligado: o pedido é recusado pela regra', r.status_code == 400 and 'desligado' in (r.json()['erro'] or ''), r.content[:200])
    config.ajustes_ativo, config.ajustes_setor = True, setor_dp
    config.save()

    print('\n== AJUSTE NA SÓLIDES: pedir ==')
    j = cc.get(f'{M}/ajustes-solides/').json()
    t('ligado: tipos, justificativas e setor', j['ligado'] and len(j['tipos']) == 3 and j['justificativas']
      and j['setor'] == setor_dp.name and not j['responsavel'], j)
    r = post(cc, f'{M}/ajustes-solides/', {'tipo': 'INCLUIR', 'dia': ontem.isoformat(), 'novo': f'{ontem}T18:00',
                                           'motivo': 'ZZ esqueci a saída', 'justificativa_id': 7,
                                           'justificativa_texto': 'ZZ Esquecimento'})
    j = r.json()
    t('pedido de inclusão criado (aguarda o setor)', r.status_code == 200 and j['ok'] and j['pedido']['status'] == 'PENDENTE'
      and j['pedido']['novo'] == '18:00', r.content[:300])
    pid = j['pedido']['id']
    r = post(cc, f'{M}/ajustes-solides/', {'tipo': 'ALTERAR', 'dia': hoje.isoformat(),
                                           'antigo': timezone.make_aware(datetime.combine(hoje, time(8))).isoformat(),
                                           'novo': f'{hoje}T07:55', 'motivo': 'ZZ bati atrasado'})
    t('pedido de alteração criado', r.status_code == 200 and r.json()['ok'], r.content[:300])
    aid = r.json()['pedido']['id']
    r = post(cc, f'{M}/ajustes-solides/', {'tipo': 'ALTERAR', 'dia': hoje.isoformat(), 'novo': f'{hoje}T07:55',
                                           'motivo': 'ZZ sem batida antiga'})
    t('regra da web: sem a batida antiga = 400', r.status_code == 400 and 'batida' in r.json()['erro'])
    r = post(cc, f'{M}/ajustes-solides/', {'tipo': 'INCLUIR', 'dia': ontem.isoformat(), 'novo': f'{ontem}T18:00',
                                           'motivo': 'ZZ outro', 'justificativa_id': 7, 'direto': '1',
                                           'usuario_id': outro.pk})
    t('editar direto o ponto de outra pessoa: só o setor responsável', r.status_code == 400
      and 'setor responsável' in r.json()['erro'])
    j = cc.get(f'{M}/ajustes-solides/').json()
    t('os meus pedidos aparecem', {pid, aid} <= {p['id'] for p in j['pedidos']} and all(p['pode_cancelar'] for p in j['pedidos']))
    t('nada foi para a Sólides ainda', not escritas['alterar_marcacao'].called and
      escritas['registrar_ponto_atrasado'].call_count == 1)   # a única chamada é a retroativa lá de cima

    print('\n== AJUSTE NA SÓLIDES: setor responsável ==')
    t('painel: 403 para quem não é do setor', cc.get(f'{M}/ajustes-solides/painel/').status_code == 403)
    r = cd.get(f'{M}/ajustes-solides/painel/')
    j = r.json()
    t('painel do setor: pendentes, pessoas vinculadas e justificativas', r.status_code == 200
      and {pid, aid} <= {p['id'] for p in j['pendentes']} and colab.pk in {p['id'] for p in j['pessoas']}
      and j['justificativas'], r.content[:300])
    t('o responsável vê as próprias permissões no resumo', cd.get(f'{M}/resumo/').json()['gestao']['ajustes_responsavel'] is True)
    r = cd.get(f'{M}/ajustes-solides/dia/', {'usuario_id': colab.pk, 'dia': hoje.isoformat()})
    t('batidas do dia de uma pessoa', r.status_code == 200 and [e['hora'] for e in r.json()['eventos']] == ['08:00'], r.content[:200])
    t('batidas do dia: 403 para quem não é do setor',
      cc.get(f'{M}/ajustes-solides/dia/', {'usuario_id': colab.pk, 'dia': hoje.isoformat()}).status_code == 403)
    r = post(cc, f'{M}/ajustes-solides/{pid}/decidir/', {'acao': 'aprovar'})
    t('colaborador não aprova o próprio pedido', r.status_code == 400 and Sol.objects.get(pk=pid).status == Sol.PENDENTE, r.content[:200])
    r = post(cd, f'{M}/ajustes-solides/{pid}/decidir/', {'acao': 'recusar'})
    t('recusar sem motivo: 400', r.status_code == 400 and 'motivo' in r.json()['erro'])
    r = post(cd, f'{M}/ajustes-solides/{aid}/decidir/', {'acao': 'recusar', 'resposta': 'ZZ não confere'})
    t('recusar com motivo', r.status_code == 200 and r.json()['pedido']['status'] == 'RECUSADA'
      and Sol.objects.get(pk=aid).resposta == 'ZZ não confere', r.content[:200])
    r = post(cd, f'{M}/ajustes-solides/{pid}/decidir/', {'acao': 'aprovar'})
    ca = escritas['registrar_ponto_atrasado'].call_args
    t('aprovar grava na Sólides (dublê, status=APPROVED)', r.status_code == 200 and r.json()['ok']
      and r.json()['pedido']['status'] == 'APLICADA' and ca.kwargs.get('aprovada') is True and ca.args[0] == EID,
      r.content[:300])
    r = post(cd, f'{M}/ajustes-solides/{pid}/decidir/', {'acao': 'aprovar'})
    t('decidido não se decide de novo', r.status_code == 400 and 'decidido' in r.json()['erro'])

    escritas['alterar_marcacao'].side_effect = tg_client.TangerinoError('ZZ Sólides recusou')
    r = post(cd, f'{M}/ajustes-solides/', {'tipo': 'ALTERAR', 'dia': hoje.isoformat(), 'direto': '1', 'usuario_id': colab.pk,
                                           'antigo': timezone.make_aware(datetime.combine(hoje, time(8))).isoformat(),
                                           'novo': f'{hoje}T07:58', 'motivo': 'ZZ edição direta'})
    j = r.json()
    t('edição direta com recusa da Sólides: fica ERRO, com a mensagem', r.status_code == 200 and j['ok'] is False
      and 'Sólides recusou' in j['erro'] and j['pedido']['status'] == 'ERRO', r.content[:300])
    eid_erro = j['pedido']['id']
    escritas['alterar_marcacao'].side_effect = None
    r = post(cd, f'{M}/ajustes-solides/{eid_erro}/decidir/', {'acao': 'aprovar'})
    t('tentar de novo (aprovar o ERRO) aplica', r.status_code == 200 and r.json()['pedido']['status'] == 'APLICADA'
      and achar.called and escritas['alterar_marcacao'].call_args.args[1] == 555, r.content[:300])

    print('\n== NINGUÉM BATEU PONTO DE VERDADE ==')
    t('nenhuma ida à rede (requests/_request)', rede == [], rede)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for d in dubles:
        d.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
