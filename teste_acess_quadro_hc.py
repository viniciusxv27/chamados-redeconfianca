"""Quadro de HC dentro do Acess (02/12/2026): só para ver, e o pedido de movimentação vira Solicitação.

Pedido: "Preciso que reflita o /quadro-hc/ em /acess/ apenas como visualização e solicitação de movimentação
dentro do /acess".

- /acess/quadro/ mostra o quadro do quadro_hc (montar_quadro): pessoa, loja, cargo; só com "Ver o Quadro de HC"
  (SUPERADMIN sempre); sem a função (ou sem Acess) não entra;
- "Pedir movimentação" (função própria): loja nova → Solicitação "Transferência de loja" (a mesma do quadro:
  dia, de/para, aba Transferências); só cargo → "Mudança de cargo"; o cadastro e o quadro não mudam;
- validações do quadro (nada muda, dia no passado, pessoa fora do quadro, pedido já aberto);
- daqui não se edita o quadro: as rotas do /quadro-hc/ continuam fechadas para quem só tem o Acess;
- quem gerencia o quadro é avisado; lançar a mesma transferência no quadro atende o pedido (não abre outro).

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

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-aqh'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-aqh2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.urls import get_resolver
from django.utils import timezone

from acess.models import MOTIVO_MOVIMENTACAO, MOTIVO_TRANSFERENCIA, AcessoAcess, Solicitacao
from core.models import Notification
from portal_popups.models import PortalPopup
from quadro_hc import servicos as qs
from quadro_hc.models import AcessoQuadroHC, AjusteHC, MovimentacaoHC
from users.models import Sector

User = get_user_model()
ok = fail = 0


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


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


def mensagens(resp):
    return ' | '.join(str(m) for m in resp.context['messages']) if resp.context else ''


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        hoje = timezone.localdate()
        PortalPopup.objects.update(is_active=False)  # nenhum popup real cobrindo as telas do teste

        origem = Sector.objects.create(name='Loja ZZ AQH Origem', adabas='ESZZA01-001')
        destino = Sector.objects.create(name='Loja ZZ AQH Destino', adabas='ESZZB01-001')
        chefe = User.objects.create_user(username='zz.aqh.chefe', email='zz.aqh.chefe@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
        ver = User.objects.create_user(username='zz.aqh.ver', email='zz.aqh.ver@exemplo-teste.local', password='x',
                                       first_name='ZZ', last_name='SoVe', hierarchy='ADMIN')
        AcessoAcess.objects.create(user=ver, permissoes=['quadro.ver'])
        pede = User.objects.create_user(username='zz.aqh.pede', email='zz.aqh.pede@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Pede', hierarchy='ADMIN')
        AcessoAcess.objects.create(user=pede, permissoes=['quadro.pedir', 'quadro.ver'])
        trata = User.objects.create_user(username='zz.aqh.trata', email='zz.aqh.trata@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Trata', hierarchy='ADMIN')
        AcessoAcess.objects.create(user=trata, permissoes=['chamados.ver', 'chamados.tratar'], trata_chamados=True)
        gestor = User.objects.create_user(username='zz.aqh.gestor', email='zz.aqh.gestor@exemplo-teste.local',
                                          password='x', first_name='ZZ', last_name='GestorQuadro', hierarchy='ADMIN')
        AcessoQuadroHC.objects.create(user=gestor, papel=AcessoQuadroHC.GERENCIAR)
        comum = User.objects.create_user(username='zz.aqh.comum', email='zz.aqh.comum@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Comum', hierarchy='PADRAO', sector=origem)
        pessoa = User.objects.create_user(username='zz.aqh.pessoa', email='zz.aqh.pessoa@exemplo-teste.local',
                                          password='x', first_name='ZZAQH', last_name='Muda Loja', sector=origem,
                                          job_title='CONSULTOR DE VENDAS', login_code='77700011')
        outra = User.objects.create_user(username='zz.aqh.outra', email='zz.aqh.outra@exemplo-teste.local',
                                         password='x', first_name='ZZAQH', last_name='Muda Cargo', sector=origem,
                                         job_title='CONSULTOR DE VENDAS')
        fora = User.objects.create_user(username='zz.aqh.fora', email='zz.aqh.fora@exemplo-teste.local', password='x',
                                        first_name='ZZAQH', last_name='Inativa', sector=origem, is_active=False)

        print('Ver o quadro')
        r = cliente(chefe).get('/acess/quadro/')
        html = r.content.decode()
        t('SUPERADMIN vê a aba (200)', r.status_code == 200, r.status_code)
        t('mostra a pessoa, a loja e o cargo (dados do quadro_hc)',
          'ZZAQH Muda Loja' in html and 'Loja ZZ AQH Origem' in html and 'CONSULTOR DE VENDAS' in html
          and '77700011' in html)
        t('o total é o do montar_quadro', r.context['q']['total'] == qs.montar_quadro(hoje)['total'])
        t('a aba aparece no menu do Acess', 'href="/acess/quadro/"' in html)
        t('quem está fora do quadro (inativo) não aparece', 'ZZAQH Inativa' not in html)

        r = cliente(ver).get('/acess/quadro/')
        html = r.content.decode()
        t('quem tem "Ver o Quadro de HC" vê (200)', r.status_code == 200 and 'ZZAQH Muda Loja' in html, r.status_code)
        t('sem "Pedir movimentação" não há botão nem formulário', 'data-pedir=' not in html and 'quadro/pedir' not in html)
        antes = Solicitacao.objects.count()
        r = cliente(ver).post('/acess/quadro/pedir/', {'colaborador': pessoa.id, 'novo_setor': destino.id,
                                                       'data': hoje.isoformat()})
        t('e o POST direto é recusado', r.status_code == 302 and Solicitacao.objects.count() == antes, r.status_code)

        r = cliente(comum).get('/acess/quadro/')
        t('quem não tem o Acess não vê (redireciona)', r.status_code == 302 and '/acess/' not in r.get('Location', ''),
          (r.status_code, r.get('Location')))
        r = cliente(trata).get('/acess/quadro/')
        t('quem tem o Acess sem a função não vê (volta ao painel)', r.status_code == 302
          and r.get('Location', '').rstrip('/').endswith('/acess'), (r.status_code, r.get('Location')))
        r = cliente(trata).get('/acess/')
        t('e a aba não aparece no menu dele', 'href="/acess/quadro/"' not in r.content.decode())
        r = cliente(chefe).get('/acess/acessos/')
        t('a função aparece na liberação do SUPERADMIN', 'Ver o Quadro de HC' in r.content.decode()
          and 'Pedir movimentação do quadro' in r.content.decode())

        print('Pedir movimentação')
        r = cliente(pede).get('/acess/quadro/')
        html = r.content.decode()
        t('com "Pedir movimentação": botão e formulário', f'data-pedir="{pessoa.id}"' in html and '/acess/quadro/pedir/' in html)
        movs, ajustes = MovimentacaoHC.objects.count(), AjusteHC.objects.count()
        notifs_gestor = Notification.objects.filter(user=gestor).count()
        notifs_trata = Notification.objects.filter(user=trata).count()
        dia = hoje + timedelta(days=3)
        r = cliente(pede).post('/acess/quadro/pedir/', {'colaborador': pessoa.id, 'novo_setor': destino.id,
                                                        'data': dia.isoformat(), 'observacao': 'Pedido de teste'},
                               follow=True)
        sol = Solicitacao.objects.filter(pessoa=pessoa).first()
        t('loja nova vira Solicitação "Transferência de loja"', sol is not None and sol.motivo == MOTIVO_TRANSFERENCIA
          and sol.status == Solicitacao.ABERTA, mensagens(r))
        t('com de/para, dia e quem pediu', sol and sol.transferir_de_id == origem.id and sol.transferir_para_id == destino.id
          and sol.executar_em == dia and sol.solicitante_id == pede.id and sol.movimentacao_hc_id is None)
        t('a descrição diz o que muda (frase do quadro) e a observação',
          sol and 'Loja ZZ AQH Destino' in sol.descricao and 'Pedido de teste' in sol.descricao, sol and sol.descricao)
        t('mensagem de enviado', sol and sol.numero in mensagens(r), mensagens(r))
        pessoa.refresh_from_db()
        t('o cadastro não muda (loja)', pessoa.sector_id == origem.id)
        t('o quadro não muda (nenhuma movimentação nem ajuste)',
          MovimentacaoHC.objects.count() == movs and AjusteHC.objects.count() == ajustes)
        t('quem gerencia o quadro é avisado', Notification.objects.filter(user=gestor).count() == notifs_gestor + 1)
        t('quem trata chamados é avisado', Notification.objects.filter(user=trata).count() == notifs_trata + 1)
        r = cliente(pede).get('/acess/quadro/')
        t('a pessoa aparece com o pedido aguardando (sem botão de novo pedido)',
          f'{sol.numero} aguardando' in r.content.decode() and f'data-pedir="{pessoa.id}"' not in r.content.decode())

        r = cliente(pede).post('/acess/quadro/pedir/', {'colaborador': pessoa.id, 'novo_cargo': 'GERENTE',
                                                        'data': hoje.isoformat()}, follow=True)
        t('segundo pedido para a mesma pessoa é recusado', Solicitacao.objects.filter(pessoa=pessoa).count() == 1
          and 'Já existe o pedido' in mensagens(r), mensagens(r))

        r = cliente(pede).post('/acess/quadro/pedir/', {'colaborador': outra.id, 'novo_cargo': 'CONSULTOR PLENO',
                                                        'data': hoje.isoformat()}, follow=True)
        sol2 = Solicitacao.objects.filter(pessoa=outra).first()
        t('só o cargo vira "Mudança de cargo"', sol2 is not None and sol2.motivo == MOTIVO_MOVIMENTACAO
          and sol2.transferir_para_id is None and 'CONSULTOR PLENO' in sol2.descricao, mensagens(r))
        outra.refresh_from_db()
        t('o cargo do cadastro não muda', outra.job_title == 'CONSULTOR DE VENDAS')

        n = Solicitacao.objects.count()
        for nome, dados, trecho in [
            ('nada muda', {'colaborador': outra.id, 'novo_setor': origem.id}, 'Nada muda'),
            ('dia no passado', {'colaborador': comum.id, 'novo_setor': destino.id,
                                'data': (hoje - timedelta(days=1)).isoformat()}, 'passado'),
            ('pessoa fora do quadro', {'colaborador': fora.id, 'novo_setor': destino.id}, 'pessoa do quadro'),
            ('sem pessoa', {'novo_setor': destino.id}, 'pessoa do quadro'),
        ]:
            r = cliente(pede).post('/acess/quadro/pedir/', dados, follow=True)
            t(f'recusa: {nome}', Solicitacao.objects.count() == n and trecho in mensagens(r), mensagens(r))

        print('Não edita o quadro')
        c = cliente(pede)
        r = c.post('/quadro-hc/movimentar/', {'colaborador': outra.id, 'novo_setor': destino.id})
        t('quem só tem o Acess não movimenta no /quadro-hc/ (403)', r.status_code == 403, r.status_code)
        r = c.post('/quadro-hc/ajuste/', {'colaborador': outra.id, 'funcao': 'Gerente', 'motivo': 'x'})
        t('nem faz ajuste manual (403)', r.status_code == 403, r.status_code)
        r = c.get('/quadro-hc/')
        t('nem abre o /quadro-hc/ (redireciona)', r.status_code == 302, r.status_code)
        from acess import urls as acess_urls
        acess_rotas = [u.name for u in acess_urls.urlpatterns if 'quadro' in (u.name or '')]
        t('no Acess só há ver e pedir', sorted(acess_rotas) == ['quadro', 'quadro_pedir'], acess_rotas)
        html = cliente(chefe).get('/acess/quadro/').content.decode()
        t('a tela não posta nada no /quadro-hc/', 'action="/quadro-hc/' not in html and "fetch('/quadro-hc/" not in html)

        print('Solicitações e o quadro')
        r = cliente(trata).get('/acess/solicitacoes/?status=transferencias')
        html = r.content.decode()
        t('o pedido aparece em Transferências com o nome da pessoa', r.status_code == 200 and sol.numero in html
          and 'ZZAQH Muda Loja' in html and 'feito no Acess' in html, r.status_code)
        r = cliente(trata).get('/acess/solicitacoes/')
        html = r.content.decode()
        t('a mudança de cargo aparece em Aguardando, sem "Abrir chamado"', sol2.numero in html
          and f'data-sol="{sol2.id}"' not in html)

        totais = Solicitacao.objects.count()
        m, _sim = qs.registrar_movimentacao({'colaborador': pessoa.id, 'novo_setor': destino.id,
                                             'data': (hoje + timedelta(days=5)).isoformat()}, gestor)
        sol.refresh_from_db()
        t('lançar a mesma transferência no quadro atende o pedido (não abre outro)',
          Solicitacao.objects.count() == totais and sol.movimentacao_hc_id == m.id
          and sol.executar_em == m.data, (Solicitacao.objects.count(), totais, sol.movimentacao_hc_id))
        qs.cancelar(m, gestor)
        sol.refresh_from_db()
        t('cancelar no quadro tira o pedido da fila', sol.status == Solicitacao.RECUSADA)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
