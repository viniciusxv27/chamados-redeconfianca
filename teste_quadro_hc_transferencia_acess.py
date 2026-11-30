"""Quadro de HC → Acess (30/11/2026): a transferência de loja vira Solicitação e trava quem trata chamados no dia.

Pedido: "em /quadro-hc/ * Essa de transferência, adicionar na solicitação no /acess e bloquear quem tem a opção
'tratar chamados' como popup para fazer a transferência no dia".

- movimentação com loja nova (agendada ou na hora) → Solicitação "Transferência de loja" com o dia;
  cargo, nome, lembrete e desligamento não viram pedido; uma por movimentação;
- popup (portal_popups, checker 'acess_transferencias_do_dia'): antes do dia ninguém; no dia (e depois,
  enquanto aguarda) só quem tem "Trata chamados"; /acess/ fica livre; SUPERADMIN nunca é travado;
- "Transferir e concluir" muda local/vínculo na ficha (como a ação Transferir), resolve o pedido e solta o popup;
- sem ficha: conclui escrevendo o que foi feito; sem permissão de transferir a ficha, idem;
- cancelar a movimentação (ou desligar a pessoa) tira o pedido da fila;
- erro no Acess não impede a movimentação; o Suporte não oferece o motivo "Transferência".

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qta'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qta2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client, RequestFactory
from django.utils import timezone

from acess import popup_checkers as pc
from acess import servicos as sv
from acess.models import MOTIVO_TRANSFERENCIA, AcessoAcess, Colaborador, LogAcess, Solicitacao
from acess.permissoes import CHAVES
from core.models import Notification
from portal_popups.checkers import run_checker
from portal_popups.context_processors import portal_popup_gate
from portal_popups.models import PortalPopup
from quadro_hc import servicos as qs
from quadro_hc.models import MovimentacaoHC
from users.models import Sector

User = get_user_model()
ok = fail = 0
CHAVE = 'acess_transferencias_do_dia'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


def feito(user):
    pc.limpar_cache()
    return run_checker(CHAVE, user)


def gate(user, path='/'):
    req = RequestFactory().get(path)
    req.user = user
    req.resolver_match = None
    with mock.patch('portal_popups.context_processors._deve_bater_ponto', lambda u: False):
        return portal_popup_gate(req)


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        hoje = timezone.localdate()
        # Só o popup deste teste no ar: os outros (comunicados, clima...) dependem de dado real.
        PortalPopup.objects.exclude(external_check_key=CHAVE).update(is_active=False)
        popup = PortalPopup.objects.filter(external_check_key=CHAVE).first()
        t('o popup existe (migração acess/0012), bloqueante e libera /acess/',
          popup and popup.is_active and popup.blocking_mode == 'ALWAYS' and popup.action_url == '/acess/'
          and popup.target_all, popup and popup.__dict__)
        # Pedidos de transferência reais em aberto atrapalhariam a contagem: ficam de fora nesta transação.
        Solicitacao.objects.filter(motivo=MOTIVO_TRANSFERENCIA, status=Solicitacao.ABERTA).update(status=Solicitacao.RECUSADA)

        origem = Sector.objects.create(name='Loja ZZ Origem', adabas='ESZZO01-001')
        destino = Sector.objects.create(name='Loja ZZ Destino', adabas='ESZZD01-001')
        chefe = User.objects.create_user(username='zz.qta.chefe', email='zz.qta.chefe@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
        op = User.objects.create_user(username='zz.qta.op', email='zz.qta.op@exemplo-teste.local', password='x',
                                      first_name='ZZ', last_name='Trata', hierarchy='ADMIN')
        AcessoAcess.objects.create(user=op, permissoes=sorted(CHAVES), trata_chamados=True)
        op2 = User.objects.create_user(username='zz.qta.op2', email='zz.qta.op2@exemplo-teste.local', password='x',
                                       first_name='ZZ', last_name='SoChamados', hierarchy='ADMIN')
        AcessoAcess.objects.create(user=op2, permissoes=['chamados.ver', 'chamados.tratar'], trata_chamados=True)
        sem_trata = User.objects.create_user(username='zz.qta.st', email='zz.qta.st@exemplo-teste.local', password='x',
                                             first_name='ZZ', last_name='NaoTrata', hierarchy='ADMIN')
        AcessoAcess.objects.create(user=sem_trata, permissoes=sorted(CHAVES), trata_chamados=False)
        comum = User.objects.create_user(username='zz.qta.comum', email='zz.qta.comum@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Comum', sector=origem)
        pessoa = User.objects.create_user(username='zz.qta.pessoa', email='zz.qta.pessoa@exemplo-teste.local',
                                          password='x', first_name='ZZ', last_name='Muda', cpf='529.982.247-25',
                                          sector=origem, job_title='CONSULTOR DE VENDAS')
        sem_ficha = User.objects.create_user(username='zz.qta.sf', email='zz.qta.sf@exemplo-teste.local', password='x',
                                             first_name='ZZ', last_name='SemFicha', sector=origem,
                                             job_title='CONSULTOR DE VENDAS')
        ficha = sv.criar_colaborador({'nome': 'ZZ Muda', 'cpf': '52998224725', 'cargo': 'consultor'}, origem,
                                     loja_vinculo=origem, usuario=op, user=pessoa)

        print('== O QUE VIRA PEDIDO ==')
        n0 = Solicitacao.objects.count()
        qs.registrar_movimentacao({'colaborador': pessoa.id, 'data': (hoje + timedelta(days=1)).isoformat(),
                                   'novo_cargo': 'GERENTE DE VENDAS'}, chefe)
        qs.registrar_movimentacao({'lembrete': 'ZZ lembrete', 'data': (hoje + timedelta(days=1)).isoformat()}, chefe)
        t('só cargo ou lembrete não vira pedido', Solicitacao.objects.count() == n0)
        m_futura, _ = qs.registrar_movimentacao({'colaborador': pessoa.id, 'novo_setor': destino.id,
                                                 'data': (hoje + timedelta(days=3)).isoformat(),
                                                 'observacao': 'ZZ obs'}, chefe)
        sol = Solicitacao.objects.filter(movimentacao_hc=m_futura).first()
        t('transferência agendada vira pedido', sol is not None and sol.motivo == MOTIVO_TRANSFERENCIA)
        t('… aguardando, com o dia, de/para e a ficha', sol and sol.status == Solicitacao.ABERTA
          and sol.executar_em == m_futura.data and sol.transferir_de_id == origem.id
          and sol.transferir_para_id == destino.id and sol.colaborador_id == ficha.id, sol and sol.__dict__)
        t('… quem pediu é quem lançou no Quadro', sol and sol.solicitante_id == chefe.id)
        t('… a descrição traz o resumo, o dia e a observação',
          sol and 'Loja ZZ Destino' in sol.descricao and f'{m_futura.data:%d/%m/%Y}' in sol.descricao
          and 'ZZ obs' in sol.descricao, sol and sol.descricao)
        t('quem trata chamados é avisado no sino', Notification.objects.filter(user=op, title__contains=sol.numero).exists())
        t('quem não trata não é avisado', not Notification.objects.filter(user=sem_trata, title__contains=sol.numero).exists())
        t('fica no histórico do Acess', LogAcess.objects.filter(categoria='TRANSFERENCIA', colaborador=ficha,
                                                                 descricao__contains=sol.numero).exists())
        sv.solicitar_transferencia(m_futura)
        t('uma por movimentação', Solicitacao.objects.filter(movimentacao_hc=m_futura).count() == 1)

        print('\n== POPUP ANTES DO DIA ==')
        t('antes do dia ninguém é travado', feito(op) and feito(op2) and feito(comum))
        t('gate sem popup para quem trata', gate(op)['portal_popup'] is None)

        print('\n== NO DIA ==')
        Solicitacao.objects.filter(pk=sol.pk).update(executar_em=hoje)
        t('quem trata chamados fica pendente', not feito(op) and not feito(op2))
        t('quem tem o Acess sem "Trata chamados" não', feito(sem_trata))
        t('quem não é do Acess não', feito(comum))
        g = gate(op)
        t('o gate trava quem trata (bloqueante)', g['portal_popup'] and g['portal_popup'].external_check_key == CHAVE
          and g['portal_popup_blocking'], g)
        t('… em qualquer página', gate(op, '/users/commission/')['portal_popup'] is not None)
        t('… mas o Acess fica livre', gate(op, '/acess/solicitacoes/')['portal_popup'] is None
          and gate(op, f'/acess/colaborador/{ficha.id}/')['portal_popup'] is None)
        t('o SUPERADMIN não é travado', gate(chefe)['portal_popup'] is None)
        t('quem não trata navega normal', gate(comum)['portal_popup'] is None)
        Solicitacao.objects.filter(pk=sol.pk).update(executar_em=hoje - timedelta(days=2))
        t('atrasada continua cobrando', not feito(op))
        Solicitacao.objects.filter(pk=sol.pk).update(executar_em=hoje)

        print('\n== TELA DE SOLICITAÇÕES ==')
        c = Client()
        c.force_login(op)
        r = c.get('/acess/solicitacoes/?status=transferencias')
        html = r.content.decode()
        t('aba Transferências abre', r.status_code == 200, r.status_code)
        t('mostra de/para e "Hoje"', 'Loja ZZ Origem' in html and 'Loja ZZ Destino' in html and 'Hoje' in html)
        t('formulário "Transferir e concluir" com a loja nova já escolhida',
          'Transferir e concluir' in html and f'<option value="{destino.id}" selected>' in html)
        r = c.get('/acess/')
        t('faixa vermelha no Acess', 'transferência de loja do Quadro de HC para fazer hoje' in r.content.decode())
        r = c.get('/acess/solicitar/')
        t('o Suporte não oferece "Transferência" como motivo',
          all(m['valor'] != MOTIVO_TRANSFERENCIA for m in r.json()['motivos']))

        print('\n== FAZER A TRANSFERÊNCIA ==')
        c2 = Client()
        c2.force_login(op2)
        r = c2.post(f'/acess/solicitacoes/{sol.id}/transferir/', {'mudar_ficha': '1', 'local': destino.id,
                                                                   'loja_vinculo': destino.id, 'versao': ficha.versao})
        sol.refresh_from_db()
        t('sem a função Transferir colaboradores não muda a ficha', sol.status == Solicitacao.ABERTA)
        r = c.post(f'/acess/solicitacoes/{sol.id}/transferir/', {'mudar_ficha': '1', 'local': destino.id,
                                                                  'loja_vinculo': destino.id, 'versao': ficha.versao - 1})
        sol.refresh_from_db()
        t('versão velha da ficha não passa', sol.status == Solicitacao.ABERTA)
        r = c.post(f'/acess/solicitacoes/{sol.id}/transferir/', {'mudar_ficha': '1', 'local': destino.id,
                                                                  'loja_vinculo': destino.id, 'versao': ficha.versao,
                                                                  'observacao': 'ZZ feito'})
        sol.refresh_from_db()
        ficha.refresh_from_db()
        t('a ficha muda de local e de vínculo', ficha.local_id == destino.id and ficha.loja_vinculo_id == destino.id)
        t('o pedido é resolvido com a resposta', sol.status == Solicitacao.RESOLVIDA and 'Loja ZZ Destino' in sol.resposta
          and 'ZZ feito' in sol.resposta and sol.tratado_por_id == op.id, sol.resposta)
        t('quem pediu é avisado', Notification.objects.filter(user=chefe, title__contains=sol.numero).exists())
        t('o popup some', feito(op) and gate(op)['portal_popup'] is None)
        r = c.post(f'/acess/solicitacoes/{sol.id}/transferir/', {'mudar_ficha': '0', 'observacao': 'de novo'})
        t('não conclui duas vezes', Solicitacao.objects.get(pk=sol.pk).resposta == sol.resposta)

        print('\n== SEM FICHA / SEM PERMISSÃO ==')
        m_hoje, _ = qs.registrar_movimentacao({'colaborador': sem_ficha.id, 'novo_setor': destino.id,
                                               'data': hoje.isoformat()}, chefe)
        sem_ficha.refresh_from_db()
        sol2 = Solicitacao.objects.get(movimentacao_hc=m_hoje)
        t('transferência aplicada na hora também vira pedido (do dia)', sol2.executar_em == hoje
          and m_hoje.situacao == MovimentacaoHC.APLICADA and sem_ficha.sector_id == destino.id)
        t('sem ficha, o pedido vai sem ficha', sol2.colaborador_id is None)
        r = c2.get('/acess/solicitacoes/?status=transferencias')
        t('a aba abre com pedido sem ficha (nome vem do Quadro)', r.status_code == 200
          and 'ZZ SemFicha' in r.content.decode() and 'Escreva o que foi feito' in r.content.decode(), r.status_code)
        t('e trava quem trata', not feito(op2))
        r = c2.post(f'/acess/solicitacoes/{sol2.id}/transferir/', {'mudar_ficha': '0', 'observacao': ''})
        t('sem ficha exige o que foi feito', Solicitacao.objects.get(pk=sol2.pk).status == Solicitacao.ABERTA)
        r = c2.post(f'/acess/solicitacoes/{sol2.id}/transferir/', {'mudar_ficha': '0',
                                                                    'observacao': 'ZZ sem ficha: só avisado'})
        sol2.refresh_from_db()
        t('conclui com a observação', sol2.status == Solicitacao.RESOLVIDA and 'só avisado' in sol2.resposta)
        t('popup solto', feito(op2))

        print('\n== CANCELAR / DESLIGAR ==')
        m3, _ = qs.registrar_movimentacao({'colaborador': comum.id, 'novo_setor': destino.id,
                                           'data': (hoje + timedelta(days=5)).isoformat()}, chefe)
        qs.cancelar(m3, chefe)
        s3 = Solicitacao.objects.get(movimentacao_hc=m3)
        t('cancelar a movimentação tira o pedido da fila', s3.status == Solicitacao.RECUSADA
          and 'cancelada no Quadro' in s3.resposta)
        m4, _ = qs.registrar_movimentacao({'colaborador': comum.id, 'novo_setor': destino.id,
                                           'data': (hoje + timedelta(days=6)).isoformat()}, chefe)
        qs.registrar_movimentacao({'colaborador': comum.id, 'desligar': '1', 'data': hoje.isoformat()}, chefe)
        s4 = Solicitacao.objects.get(movimentacao_hc=m4)
        t('desligar a pessoa cancela a transferência agendada no Acess', s4.status == Solicitacao.RECUSADA)
        t('desligamento não vira pedido de transferência',
          Solicitacao.objects.filter(movimentacao_hc__desligar=True).count() == 0)

        print('\n== ERRO NO ACESS NÃO TRAVA O QUADRO ==')
        outra = User.objects.create_user(username='zz.qta.o', email='zz.qta.o@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Outra', sector=origem)
        with mock.patch.object(sv, 'solicitar_transferencia', side_effect=RuntimeError('quebrou')):
            m5, _ = qs.registrar_movimentacao({'colaborador': outra.id, 'novo_setor': destino.id,
                                               'data': (hoje + timedelta(days=2)).isoformat()}, chefe)
        t('a movimentação é gravada mesmo assim', m5.pk and m5.situacao == MovimentacaoHC.AGENDADA)
        with mock.patch.object(pc, 'transferencias_do_dia_ids', side_effect=RuntimeError('quebrou')):
            pc.limpar_cache()
            t('checker com erro não trava ninguém (fail-open)', run_checker(CHAVE, op))
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)
    pc.limpar_cache()

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
