"""/orcamentos/acompanhamento/ (09/12/2026): acompanhamento das negociações dos orçamentos.

Pedido: cada orçamento com status (Orçamento enviado, Em negociação, Aguardando retorno,
Venda realizada, Venda não realizada), observações, data de retorno, pendências em
destaque, filtros por período, pilar e status; consultor só vê os dele (da loja dele),
gestor vê a equipe.

Cobre: status padrão sem gravar nada; mudança de status com histórico (quem e quando);
observação; data de retorno (marcar, mudar, tirar, passado recusado, concluir tira a
data); "não realizada" pede o motivo; nada mudou = sem evento; ordem (atrasado/hoje no
topo, concluídos no fim); filtros (período, pilar, status, retorno); recorte de acesso
(consultor, outro consultor, consultor de outra loja, gerente pelo cargo, gerente pelo
grupo GERENTES, GestorOrcamentos com loja marcada, SUPERADMIN, fora de loja); a tela
abre para todos e a aba aparece.

Banco real dentro de uma transação desfeita no fim; cache LocMem; nada sai para a rede
(o orçamento só abre no WhatsApp do vendedor, e o envio pelo portal fica bloqueado aqui).
"""
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ.setdefault('RC_SEM_TAREFAS_DIARIAS', '1')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-oac'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-oac2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from communications.models import CommunicationGroup
from core import evolution
from orcamentos import acompanhamento as acomp
from orcamentos.models import AcompanhamentoOrcamento as Acomp
from orcamentos.models import EventoAcompanhamento, GestorOrcamentos
from users.models import Sector
from vendas import orcamentos as svc
from vendas.models import Orcamento

User = get_user_model()
ok = fail = 0
HOJE = timezone.localdate()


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


for _n in ('get', 'post', 'request'):
    mock.patch.object(requests, _n, sem_rede).start()
mock.patch.object(evolution, 'enviar_texto', sem_rede).start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    centro = Sector.objects.create(name='Loja ZZAC Centro')
    gloria = Sector.objects.create(name='Loja ZZAC Glória')
    escritorio = Sector.objects.create(name='ZZAC Escritório')

    def usuario(nome, setor, cargo='Consultor de Vendas', hierarquia='PADRAO'):
        u = User.objects.create_user(username=f'zzac.{nome}', email=f'zzac.{nome}@exemplo-teste.local',
                                     password='S3nha!teste', first_name='ZZAC', last_name=nome.capitalize(),
                                     sector=setor, hierarchy=hierarquia, job_title=cargo)
        c = Client()
        c.force_login(u)
        return u, c

    ana, ca = usuario('ana', centro)
    bia, cb = usuario('bia', centro)
    caio, cc = usuario('caio', gloria)
    gerente, cg = usuario('gerente', centro, cargo='Gerente de Loja')
    lider, cl = usuario('lider', gloria, cargo='Consultor de Vendas')
    gestor, cgo = usuario('gestor', escritorio, cargo='Coordenador')
    fora, cf = usuario('fora', escritorio, cargo='Analista')
    chefe, cs = usuario('chefe', escritorio, cargo='Diretor', hierarquia='SUPERADMIN')
    grupo = CommunicationGroup.objects.filter(name__iexact='GERENTES').first() \
        or CommunicationGroup.objects.create(name='GERENTES', created_by=chefe)
    lider.communication_groups.add(grupo)
    GestorOrcamentos.objects.create(user=gestor, criado_por=chefe).lojas.set([gloria])
    gestor = User.objects.get(pk=gestor.pk)

    def orc(user, nome, pilar='MOVEL', dias_atras=0, loja=None):
        o = svc.criar(user, {'cliente_nome': nome, 'pilar': pilar, 'numero': '5527998760000', 'texto': 'Plano 25GB'})
        mudar = {}
        if dias_atras:
            mudar['criado_em'] = timezone.now() - timedelta(days=dias_atras)
        if loja is not None:
            mudar['loja'] = loja
        if mudar:
            Orcamento.objects.filter(pk=o.pk).update(**mudar)
            o.refresh_from_db()
        return o

    print('Orçamento criado pela tela (o envio só abre o WhatsApp do vendedor)')
    r = ca.post('/orcamentos/', {'cliente_nome': 'Cliente Zzac Um', 'pilar': 'MOVEL', 'numero': '(27) 99876-1111',
                                 'texto': 'Controle 25GB por R$ 59,99'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
    o1 = Orcamento.objects.get(cliente_nome='Cliente Zzac Um')
    t('o orçamento nasce como sempre (ABERTO, loja da Ana)', r.status_code == 200 and o1.status == 'ABERTO'
      and o1.loja_id == centro.id and o1.vendedor_id == ana.id)

    print('Status padrão')
    a0 = acomp.obter(o1)
    t('sem gravar nada o status é "Orçamento enviado"', a0.pk is None and a0.status == Acomp.ENVIADO
      and a0.get_status_display() == 'Orçamento enviado')
    t('a lista anota o padrão', acomp.anotar(Orcamento.objects.filter(pk=o1.pk)).get().acomp_status == 'ENVIADO')
    t('abrir a tela não cria registro', ca.get('/orcamentos/acompanhamento/').status_code == 200
      and not Acomp.objects.filter(orcamento=o1).exists())

    print('Mudança de status com histórico')
    r = ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'NEGOCIACAO', 'observacao': 'Pediu desconto no aparelho',
                                                          'retorno': '', 'voltar': '/orcamentos/acompanhamento/?status=todos'})
    a1 = Acomp.objects.get(orcamento=o1)
    ev = list(a1.eventos.all())
    t('grava o status e volta para a lista com o filtro', a1.status == 'NEGOCIACAO' and r.status_code == 302
      and r['Location'] == f'/orcamentos/acompanhamento/?status=todos#o{o1.pk}', r.get('Location'))
    t('um evento: de → para, observação, quem e quando', len(ev) == 1 and ev[0].status_de == 'ENVIADO'
      and ev[0].status_para == 'NEGOCIACAO' and ev[0].observacao == 'Pediu desconto no aparelho'
      and ev[0].autor_id == ana.id and ev[0].autor_nome == 'ZZAC Ana' and ev[0].criado_em is not None)
    t('a última observação fica no acompanhamento', a1.ultima_observacao == 'Pediu desconto no aparelho'
      and a1.atualizado_por_id == ana.id)
    ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'NEGOCIACAO', 'observacao': 'Ligou de novo', 'retorno': ''})
    t('só observação também entra no histórico (sem mudar status)',
      a1.eventos.count() == 2 and a1.eventos.first().status_para == '' and a1.eventos.first().observacao == 'Ligou de novo')
    ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'NEGOCIACAO', 'observacao': '  ', 'retorno': ''})
    t('nada mudou: nenhum evento', a1.eventos.count() == 2)
    r = ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'NEGOCIACAO', 'observacao': 'x',
                                                          'voltar': 'https://site-de-fora.exemplo/'})
    t('voltar para fora do módulo não vale', r['Location'].startswith('/orcamentos/acompanhamento/#o'))
    h = ca.get('/orcamentos/acompanhamento/?status=todos').content.decode()
    t('a tela mostra o histórico (status, quem, observação)', 'Pediu desconto no aparelho' in h
      and 'Em negociação' in h and 'ZZAC Ana' in h)

    print('Data de retorno')
    em2 = HOJE + timedelta(days=2)
    ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'AGUARDANDO', 'retorno': em2.isoformat(), 'observacao': ''})
    a1.refresh_from_db()
    e = a1.eventos.first()
    t('programa o retorno junto com o status', a1.status == 'AGUARDANDO' and a1.retorno_em == em2
      and e.mudou_retorno and e.retorno_de is None and e.retorno_para == em2 and e.status_para == 'AGUARDANDO')
    em5 = HOJE + timedelta(days=5)
    ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'AGUARDANDO', 'retorno': em5.isoformat()})
    a1.refresh_from_db()
    e = a1.eventos.first()
    t('reagenda: guarda a data antiga e a nova', a1.retorno_em == em5 and e.retorno_de == em2 and e.retorno_para == em5
      and e.status_para == '')
    n = a1.eventos.count()
    r = ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'AGUARDANDO',
                                                          'retorno': (HOJE - timedelta(days=1)).isoformat()}, follow=True)
    a1.refresh_from_db()
    t('data no passado é recusada (com aviso)', a1.retorno_em == em5 and a1.eventos.count() == n
      and 'não pode ficar no passado' in r.content.decode())
    r = ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'AGUARDANDO', 'retorno': '31/02/2026'}, follow=True)
    t('data inválida é recusada', 'Data de retorno inválida' in r.content.decode())
    ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'AGUARDANDO', 'retorno': ''})
    a1.refresh_from_db()
    t('apagar a data tira o retorno (e registra)', a1.retorno_em is None and a1.eventos.first().mudou_retorno
      and a1.eventos.first().retorno_para is None and a1.eventos.first().retorno_de == em5)
    ca.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'AGUARDANDO', 'retorno': HOJE.isoformat()})
    h = ca.get('/orcamentos/acompanhamento/').content.decode()
    t('retorno de hoje aparece em destaque', 'Retorno hoje' in h)

    print('Concluir')
    o2 = orc(ana, 'Cliente Zzac Dois', pilar='FIXA')
    r = ca.post(f'/orcamentos/acompanhamento/{o2.pk}/', {'status': 'NAO_VENDA', 'observacao': ''}, follow=True)
    t('"não realizada" sem motivo é recusada', not Acomp.objects.filter(orcamento=o2).exists()
      and 'por que a venda não saiu' in r.content.decode())
    ca.post(f'/orcamentos/acompanhamento/{o2.pk}/', {'status': 'NAO_VENDA', 'observacao': 'Fechou com a concorrência'})
    a2 = Acomp.objects.get(orcamento=o2)
    t('com o motivo, conclui (data de conclusão)', a2.status == 'NAO_VENDA' and a2.concluido_em is not None)
    o3 = orc(ana, 'Cliente Zzac Tres', pilar='SMARTPHONES')
    acomp.atualizar(o3, ana, status='NEGOCIACAO', retorno=HOJE + timedelta(days=1), mexer_retorno=True)
    a3, e3 = acomp.atualizar(o3, ana, status='VENDA')
    t('venda realizada tira a data de retorno', a3.status == 'VENDA' and a3.retorno_em is None and e3.mudou_retorno
      and a3.concluido_em is not None)
    a3, e3 = acomp.atualizar(o3, ana, status='NEGOCIACAO')
    t('reabrir limpa a data de conclusão', a3.status == 'NEGOCIACAO' and a3.concluido_em is None)
    acomp.atualizar(o3, ana, status='VENDA')

    print('Ordem e pendências')
    o4 = orc(ana, 'Cliente Zzac Atrasado', pilar='MOVEL', dias_atras=3)
    acomp.atualizar(o4, ana, status='AGUARDANDO', retorno=HOJE + timedelta(days=1), mexer_retorno=True)
    Acomp.objects.filter(orcamento=o4).update(retorno_em=HOJE - timedelta(days=2))   # o dia passou
    o5 = orc(ana, 'Cliente Zzac Sem Data', pilar='MOVEL')
    o6 = orc(ana, 'Cliente Zzac Futuro', pilar='MOVEL')
    acomp.atualizar(o6, ana, retorno=HOJE + timedelta(days=7), mexer_retorno=True)
    vis = acomp.anotar(acomp.visiveis(ana))
    ordem = [o.cliente_nome for o in acomp.ordenar(vis)]
    t('atrasado primeiro, depois hoje, futuro, sem data; concluídos no fim',
      ordem == ['Cliente Zzac Atrasado', 'Cliente Zzac Um', 'Cliente Zzac Futuro', 'Cliente Zzac Sem Data',
                'Cliente Zzac Tres', 'Cliente Zzac Dois'], ordem)
    pend = [o.cliente_nome for o in acomp.ordenar(acomp.filtrar_status(vis, 'pendentes'))]
    t('pendentes não traz os concluídos', 'Cliente Zzac Dois' not in pend and 'Cliente Zzac Tres' not in pend
      and len(pend) == 4, pend)
    ret = sorted(o.cliente_nome for o in acomp.filtrar_status(vis, 'retorno'))
    t('"retorno hoje ou atrasado" só os de hoje/atrasados', ret == ['Cliente Zzac Atrasado', 'Cliente Zzac Um'], ret)
    r = acomp.resumo(vis)
    t('os números do topo', (r['total'], r['pendentes'], r['atrasados'], r['hoje'], r['vendas'], r['perdidas'],
                             r['conversao']) == (6, 4, 1, 1, 1, 1, 50), r)
    h = ca.get('/orcamentos/acompanhamento/').content.decode()
    h = h[h.find('id="o'):]   # só a lista (o aviso do último salvar fica acima)
    t('a tela abre pendentes, com o atrasado antes de todos', h.find('Cliente Zzac Atrasado') < h.find('Cliente Zzac Um')
      < h.find('Cliente Zzac Futuro') and 'Cliente Zzac Dois' not in h and 'Retorno atrasado' in h)

    r = ca.post(f'/orcamentos/acompanhamento/{o4.pk}/', {'status': 'NEGOCIACAO', 'observacao': 'Retornei hoje',
                                                          'retorno': (HOJE - timedelta(days=2)).isoformat()})
    a4 = Acomp.objects.get(orcamento=o4)
    t('com o retorno atrasado, salvar sem mexer na data funciona', a4.status == 'NEGOCIACAO'
      and a4.retorno_em == HOJE - timedelta(days=2) and not a4.eventos.first().mudou_retorno)
    h = ca.get('/orcamentos/acompanhamento/').content.decode()
    i = h.find(f'id="rt{o4.pk}"')
    t('o campo da data atrasada não trava o formulário (sem min)', i > 0 and 'min=' not in h[i:h.find('>', i)]
      and f'min="{HOJE.isoformat()}"' in h)
    acomp.atualizar(o4, ana, status='AGUARDANDO')

    print('Filtros')
    o7 = orc(ana, 'Cliente Zzac Antigo', pilar='FIXA', dias_atras=200)

    def nomes(c, **params):
        return c.get('/orcamentos/acompanhamento/', params).content.decode()

    h = nomes(ca)
    t('período padrão (90 dias) deixa o antigo de fora', 'Cliente Zzac Antigo' not in h and 'Cliente Zzac Sem Data' in h)
    h = nomes(ca, de='', ate='')
    t('todo o período traz o antigo', 'Cliente Zzac Antigo' in h)
    d = (timezone.localdate() - timedelta(days=200)).isoformat()
    h = nomes(ca, de=d, ate=d, status='todos')
    t('período de um dia só', 'Cliente Zzac Antigo' in h and 'Cliente Zzac Sem Data' not in h)
    h = nomes(ca, pilar='FIXA', status='todos', de='', ate='')
    t('pilar', 'Cliente Zzac Antigo' in h and 'Cliente Zzac Dois' in h and 'Cliente Zzac Sem Data' not in h)
    h = nomes(ca, status='VENDA')
    t('status (venda realizada)', 'Cliente Zzac Tres' in h and 'Cliente Zzac Sem Data' not in h)
    h = nomes(ca, status='NEGOCIACAO')
    t('status (em negociação)', 'Cliente Zzac Atrasado' not in h and 'Cliente Zzac Tres' not in h
      and 'Nenhum orçamento com esses filtros' in h)
    h = nomes(ca, status='retorno')
    t('status (retorno hoje ou atrasado)', 'Cliente Zzac Atrasado' in h and 'Cliente Zzac Futuro' not in h)
    h = nomes(ca, q='futuro', status='todos')
    t('busca pelo cliente', 'Cliente Zzac Futuro' in h and 'Cliente Zzac Sem Data' not in h)
    h = nomes(ca, status='qualquer', pilar='XX', de='lixo')
    t('filtro inválido cai no padrão sem erro', 'Cliente Zzac Sem Data' in h)

    print('Acesso')
    ob = orc(bia, 'Cliente Zzac Da Bia')
    oc = orc(caio, 'Cliente Zzac Do Caio', pilar='FIXA')
    o_outra = orc(ana, 'Cliente Zzac Ana Outra Loja', loja=gloria)   # feito quando a Ana estava em outra loja
    ids = lambda u: set(acomp.visiveis(User.objects.get(pk=u.pk)).filter(cliente_nome__startswith='Cliente Zzac')  # noqa: E731
                        .values_list('cliente_nome', flat=True))
    da_ana = {'Cliente Zzac Um', 'Cliente Zzac Dois', 'Cliente Zzac Tres', 'Cliente Zzac Atrasado',
              'Cliente Zzac Sem Data', 'Cliente Zzac Futuro', 'Cliente Zzac Antigo'}
    t('consultor vê só os dele, da loja dele', ids(ana) == da_ana, ids(ana) ^ da_ana)
    t('outro consultor da mesma loja não vê os da Ana', ids(bia) == {'Cliente Zzac Da Bia'})
    t('consultor de outra loja não vê', ids(caio) == {'Cliente Zzac Do Caio'})
    t('a tela da Bia não mostra os da Ana nem o filtro de consultor', 'Cliente Zzac Um' not in nomes(cb, status='todos')
      and 'name="consultor"' not in nomes(cb))
    r = cb.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'VENDA'})
    a1.refresh_from_db()
    t('outro consultor não mexe no orçamento da Ana (404)', r.status_code == 404 and a1.status == 'AGUARDANDO')
    t('consultor não filtra por outro consultor', 'Cliente Zzac Da Bia' not in nomes(ca, consultor=bia.pk, status='todos'))
    g = ids(gerente)
    t('gerente (cargo) vê a equipe da loja dele', {'Cliente Zzac Um', 'Cliente Zzac Da Bia'} <= g
      and 'Cliente Zzac Do Caio' not in g and 'Cliente Zzac Ana Outra Loja' not in g, g)
    t('gerente (grupo GERENTES) vê a loja dele', ids(lider) == {'Cliente Zzac Do Caio', 'Cliente Zzac Ana Outra Loja'},
      ids(lider))
    t('gestor de orçamentos vê só as lojas marcadas', ids(gestor) == {'Cliente Zzac Do Caio', 'Cliente Zzac Ana Outra Loja'},
      ids(gestor))
    h = nomes(cg, status='todos', consultor=bia.pk)
    t('gerente filtra por consultor', 'Cliente Zzac Da Bia' in h and 'Cliente Zzac Um' not in h and 'name="consultor"' in h)
    r = cg.post(f'/orcamentos/acompanhamento/{ob.pk}/', {'status': 'NEGOCIACAO', 'observacao': 'Gerente ligou'})
    e = Acomp.objects.get(orcamento=ob).eventos.first()
    t('gerente atualiza o da equipe (histórico com o nome dele)', r.status_code == 302 and e.autor_id == gerente.id)
    t('gestor de outra loja não mexe (404)', cgo.post(f'/orcamentos/acompanhamento/{ob.pk}/',
                                                       {'status': 'VENDA'}).status_code == 404)
    t('SUPERADMIN vê todos', {'Cliente Zzac Um', 'Cliente Zzac Da Bia', 'Cliente Zzac Do Caio',
                              'Cliente Zzac Ana Outra Loja'} <= ids(chefe))
    t('fora de loja (sem liberação) não abre', cf.get('/orcamentos/acompanhamento/').status_code == 302
      and cf.post(f'/orcamentos/acompanhamento/{o1.pk}/', {'status': 'VENDA'}).status_code == 302)
    t('só POST grava', ca.get(f'/orcamentos/acompanhamento/{o1.pk}/').status_code == 405)

    print('Telas')
    for nome, c in (('consultor', ca), ('gerente', cg), ('gestor', cgo), ('SUPERADMIN', cs)):
        r = c.get('/orcamentos/acompanhamento/', {'status': 'todos', 'de': '', 'ate': ''})
        h = r.content.decode()
        t(f'abre para o {nome} com a aba e os filtros', r.status_code == 200 and 'href="/orcamentos/acompanhamento/"' in h
          and 'name="pilar"' in h and 'name="status"' in h and 'name="de"' in h and '{#' not in h and '{%' not in h)
    t('a aba aparece no Novo orçamento', 'Acompanhamento</a>' in ca.get('/orcamentos/').content.decode())
    t('nenhum orçamento "FALHA" na lista', not acomp.visiveis(chefe).filter(status='FALHA').exists())
    t('eventos só dos acompanhamentos do teste', EventoAcompanhamento.objects.filter(
        acompanhamento__orcamento__cliente_nome__startswith='Cliente Zzac').count() >= 10)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
