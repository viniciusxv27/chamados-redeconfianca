"""Cache por página (09/12/2026): o que se repete em toda página fica 60 s por pessoa.

Pedido: "Guardar por 60 segundos o que se repete em toda página ... bloqueios de
cursos e popups, a configuração do ponto e os grupos ... context processors
montando o menu ... inclusive no polling do Quiz".

Cobre (core/cache_por_pagina.py e quem o usa):
- consultas por requisição caem com o cache quente (página leve e polling do Quiz);
- concluir o curso tira o bloqueio na hora; responder o popup e ele não volta;
- mudar o grupo, a permissão de módulo e a configuração do ponto valem na hora;
- bater o ponto / concluir a trilha derrubam a trava na hora;
- um usuário não recebe o cache de outro; anônimo não passa pelo cache;
- Redis com erro ou lento: calcula como antes, sem erro;
- queryset/objeto do banco não vai para o cache.

Banco real dentro de uma transação desfeita no fim. Todos os caches em memória
(LocMem), configurados ANTES do django.setup: nada vai ao Redis compartilhado.
"""
import os
import sys
import time
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'

from django.conf import settings

# Nada deste teste vai para o Redis compartilhado: todos os caches em memória.
settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cpp'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cpp-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

# Agendadores acordados por middleware (SAP, Vivo GO, Tangerino, cobrança de cursos):
# aqui não disparam nada. Rede de fora também não.
for _alvo in ('auditoria_sap.middleware.disparar_se_esta_na_hora', 'vendas.middleware.disparar_se_esta_na_hora',
              'tangerino.middleware.disparar_se_esta_na_hora', 'tangerino.middleware.disparar_analise_se_esta_na_hora',
              'tangerino.middleware.disparar_alerta_faltas_se_esta_na_hora', 'cursos.cobranca.disparar_se_esta_na_hora',
              'core.agendador_diario.disparar_tarefas_vencidas'):
    mock.patch(_alvo, lambda *a, **k: None).start()
import requests

for _nome in ('get', 'post', 'request'):
    mock.patch.object(requests, _nome, side_effect=AssertionError('teste tentou sair para a rede')).start()

from django.contrib.auth.models import AnonymousUser
from django.core.cache import caches
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from communications.models import CommunicationGroup
from core import cache_por_pagina as cpp
from core import desempenho
from cursos.models import AtribuicaoCurso, Comprovante, ConfiguracaoCursos, Curso
from portal_popups.models import PopupCompletion, PortalPopup
from users.models import Sector, User

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def consultas(ctx):
    """Consultas de verdade (os SAVEPOINTs só existem dentro da transação do teste)."""
    return [q for q in ctx.captured_queries if not q['sql'].startswith(('SAVEPOINT', 'RELEASE SAVEPOINT'))]


class Pedido:
    """Uma "requisição" mínima: o memo aberto com o dono, como faz o MemoDaRequisicaoMiddleware."""
    path = '/'
    GET = {}
    resolver_match = None
    META = {}

    def __init__(self, user):
        self.user = user


def na_requisicao(user, fn):
    """Roda ``fn(usuario_recarregado, pedido)`` como numa requisição de ``user`` e fecha como o middleware."""
    usuario = User.objects.get(pk=user.pk)          # cada requisição carrega o usuário de novo
    pedido = Pedido(usuario)
    d = {'cpp:request': pedido}
    token = desempenho._memo.set(d)
    try:
        return fn(usuario, pedido)
    finally:
        cpp.ao_fim_da_requisicao(d)
        desempenho._memo.reset(token)


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


marcador = transaction.atomic()
marcador.__enter__()
try:
    assert not User.objects.filter(username__startswith='zzcpp.').exists(), 'usuários do teste já existem'
    # Os popups reais ficam fora (desfeito no fim): o teste decide o que está pendente.
    PortalPopup.objects.filter(is_active=True).update(is_active=False)

    loja = Sector.objects.create(name='ZZ Loja Cache Pagina')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzcpp.{apelido}', email=f'zzcpp.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name=apelido.title(), hierarchy=hierarquia, sector=loja)

    ana = novo('ana')
    bia = novo('bia')
    chefe = novo('chefe', 'SUPERADMIN')

    # ------------------------------------------------------------------
    print('\n== CONSULTAS POR REQUISIÇÃO (página leve e polling do Quiz) ==')
    from quiz.models import Alternativa, Participante, Pergunta, Quiz, Sala
    quiz = Quiz.objects.create(titulo='ZZ Quiz Cache', criado_por=chefe, status=Quiz.Status.PUBLICADO,
                               publicado_em=timezone.now())
    pergunta = Pergunta.objects.create(quiz=quiz, ordem=1, enunciado='Cache?', tempo_limite=20)
    Alternativa.objects.create(pergunta=pergunta, texto='Sim', correta=True)
    sala = Sala.objects.create(quiz=quiz, nome='ZZ Sala Cache', agendada_para=timezone.now())
    Participante.objects.create(sala=sala, user=ana)
    Participante.objects.create(sala=sala, user=chefe)

    caches['default'].clear()      # LocMem deste processo (o Redis compartilhado nunca é limpo)
    caches['local'].clear()
    c = cliente(ana)
    estado = f'/quiz/sala/{sala.codigo}/estado/'
    for url, rotulo, teto, corte in (('/notifications/my/', 'página leve', 16, 50), (estado, 'polling do Quiz', 8, 12)):
        caches['default'].clear()
        caches['local'].clear()
        with CaptureQueriesContext(connection) as frio:
            r1 = c.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest' if url == estado else '')
        caches['local'].clear()   # sem a ajuda do cache de processo: o quente é o compartilhado
        with CaptureQueriesContext(connection) as quente:
            r2 = c.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest' if url == estado else '')
        nf, nq = len(consultas(frio)), len(consultas(quente))
        print(f'       {rotulo}: frio {nf} -> quente {nq} consultas')
        t(f'{rotulo}: responde igual com o cache quente', r1.status_code == r2.status_code == 200,
          (r1.status_code, r2.status_code))
        t(f'{rotulo}: o cache quente corta consultas (frio {nf}, quente {nq})', nq <= nf - corte and nq <= teto,
          (nf, nq))
    t('o polling do Quiz devolve o estado de sempre', r2.json().get('ok') is True, r2.content[:200])

    with CaptureQueriesContext(connection) as q:
        r = c.get(estado, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
    sql = ' '.join(x['sql'] for x in consultas(q))
    t('quente: nada de popups, cursos, módulos, grupos ou configuração do ponto no banco',
      not any(tab in sql for tab in ('portal_popups_portalpopup', 'cursos_configuracaocursos',
                                     'users_usermoduleaccess', 'communications_communicationgroup',
                                     'tangerino_configuracaotangerino')), sql[:300])

    # ------------------------------------------------------------------
    print('\n== CURSO OBRIGATÓRIO: CONCLUIR TIRA O BLOQUEIO NA HORA ==')
    cfg = ConfiguracaoCursos.get()
    cfg.bloquear_navegacao = True
    cfg.save()
    curso = Curso.objects.create(titulo='ZZ Curso vencido', prazo=timezone.localdate() - timedelta(days=2),
                                 publicado=True, criado_por=chefe)
    AtribuicaoCurso.objects.create(curso=curso, colaborador=ana, atribuido_por=chefe)
    r = c.get('/notifications/my/')
    t('curso vencido sem comprovante: bloqueia', r.status_code == 302 and '/cursos/bloqueado' in r['Location'],
      (r.status_code, r.get('Location')))
    r = c.get('/notifications/my/')
    t('a decisão ficou guardada (segunda página também bloqueia)', r.status_code == 302)
    with CaptureQueriesContext(connection) as q:
        c.get('/notifications/my/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
    t('e sem ir ao banco perguntar pelos cursos', not any('cursos_' in x['sql'] for x in consultas(q)))
    Comprovante.objects.create(curso=curso, colaborador=ana, arquivo='zz-teste/comprovante.pdf',
                               nome_original='comprovante.pdf')
    r = c.get('/notifications/my/')
    t('mandou o comprovante: a próxima página já abre (sem esperar 60 s)', r.status_code == 200, r.status_code)
    cfg.bloquear_navegacao = False
    cfg.save()

    # ------------------------------------------------------------------
    print('\n== POPUP RESPONDIDO NÃO VOLTA ==')
    popup = PortalPopup.objects.create(title='ZZ Popup do cache', message='Leia', is_active=True,
                                       completion_mode=PortalPopup.MODE_ACK, blocking_mode=PortalPopup.BLOCK_ALWAYS,
                                       target_all=False, order=0)
    popup.target_users.add(ana)
    r = c.get('/notifications/my/')
    t('popup novo aparece (e trava) já na próxima página',
      r.status_code == 200 and getattr(r.context.get('portal_popup'), 'pk', None) == popup.pk
      and r.context.get('portal_popup_blocking') is True, (r.status_code, r.context and r.context.get('portal_popup')))
    from portal_popups.context_processors import tem_popup_bloqueante_pendente
    t('o bloqueio de curso enxerga o mesmo popup', na_requisicao(ana, lambda u, p: tem_popup_bloqueante_pendente(u)))
    r = c.post(f'/popups/{popup.pk}/concluir/')
    t('responder o popup', r.status_code == 200 and r.json().get('success') is True, r.content[:200])
    r = c.get('/notifications/my/')
    t('respondido: não volta na página seguinte', r.status_code == 200 and r.context.get('portal_popup') is None,
      r.context and r.context.get('portal_popup'))
    t('nem para o bloqueio de curso', not na_requisicao(ana, lambda u, p: tem_popup_bloqueante_pendente(u)))
    PopupCompletion.objects.filter(popup=popup, user=ana).delete()
    t('conclusão apagada: volta a cobrar na hora', na_requisicao(ana, lambda u, p: tem_popup_bloqueante_pendente(u)))
    popup.is_active = False
    popup.save()
    t('popup desligado pelo SUPERADMIN: some na hora', not na_requisicao(ana, lambda u, p: tem_popup_bloqueante_pendente(u)))

    # ------------------------------------------------------------------
    print('\n== GRUPO (CommunicationGroup) ==')
    from users.module_access import e_do_grupo_gerentes, granted_modules
    gerentes = CommunicationGroup.objects.filter(name__iexact='GERENTES').first() \
        or CommunicationGroup.objects.create(name='GERENTES')
    t('fora do GERENTES', na_requisicao(ana, lambda u, p: e_do_grupo_gerentes(u)) is False)
    with CaptureQueriesContext(connection) as q:
        na_requisicao(ana, lambda u, p: e_do_grupo_gerentes(u))
    t('a segunda requisição responde do cache (sem consultar o grupo)',
      not any('communications_communicationgroup' in x['sql'] for x in consultas(q)))
    gerentes.members.add(ana)
    t('entrou no grupo: vale na próxima requisição', na_requisicao(ana, lambda u, p: e_do_grupo_gerentes(u)) is True)
    gerentes.members.remove(ana)
    t('saiu do grupo: vale na próxima requisição', na_requisicao(ana, lambda u, p: e_do_grupo_gerentes(u)) is False)

    # ------------------------------------------------------------------
    print('\n== PERMISSÃO DE MÓDULO (SUPERADMIN muda) ==')
    from users.module_access import set_user_modules
    t('sem módulo liberado', na_requisicao(ana, lambda u, p: granted_modules(u)) == set())
    with CaptureQueriesContext(connection) as q:
        na_requisicao(ana, lambda u, p: granted_modules(u))
    t('do cache na requisição seguinte', not any('users_usermoduleaccess' in x['sql'] for x in consultas(q)))
    # O SUPERADMIN libera numa requisição DELE: a versão sobe no fim dela.
    na_requisicao(chefe, lambda u, p: set_user_modules(ana, ['ponto', 'limpeza'], granted_by=u))
    t('liberado pelo SUPERADMIN: a próxima página da pessoa já tem',
      na_requisicao(ana, lambda u, p: granted_modules(u)) == {'ponto', 'limpeza'})
    from users.templatetags.acessos import tem_acesso as filtro_tem_acesso
    t('e o menu (filtro tem_acesso) também', na_requisicao(ana, lambda u, p: filtro_tem_acesso(u, 'limpeza')) is True)
    set_user_modules(ana, [], granted_by=chefe)
    t('tirado: some na hora', na_requisicao(ana, lambda u, p: granted_modules(u)) == set())
    t('e some do menu', na_requisicao(ana, lambda u, p: filtro_tem_acesso(u, 'limpeza')) is False)

    def muda_dentro(u, p):
        antes = granted_modules(u)
        set_user_modules(u, ['ponto'], granted_by=chefe)
        return antes, granted_modules(User.objects.get(pk=u.pk))
    antes, depois = na_requisicao(ana, muda_dentro)
    t('mudou no meio da própria requisição: o resto dela já não usa o cache', antes == set() and depois == {'ponto'},
      (antes, depois))
    set_user_modules(ana, [], granted_by=chefe)

    # ------------------------------------------------------------------
    print('\n== CONFIGURAÇÃO DO PONTO, BATIDA E TRILHA ==')
    from core.menus import tangerino__tangerino_gate
    from tangerino.models import ConfiguracaoTangerino
    conf = ConfiguracaoTangerino.get()
    widget = bool(conf.mostrar_widget_home)
    t('menu do ponto do SUPERADMIN', na_requisicao(chefe, lambda u, p: tangerino__tangerino_gate(p))
      .get('tangerino_widget_home') is widget)
    conf.mostrar_widget_home = not widget
    conf.save()
    t('configuração do ponto mudou: vale na próxima página',
      na_requisicao(chefe, lambda u, p: tangerino__tangerino_gate(p)).get('tangerino_widget_home') is (not widget))
    conf.mostrar_widget_home = widget
    conf.save()

    from tangerino import middleware as tmw
    with mock.patch.object(tmw, 'decidir_bloqueio', return_value={'motivo': 'SEM_ENTRADA', 'titulo': 'x'}):
        t('jornada: decisão calculada', na_requisicao(ana, lambda u, p: tmw.decisao_da_jornada(u)).get('motivo') == 'SEM_ENTRADA')
    with mock.patch.object(tmw, 'decidir_bloqueio', return_value=None) as decidir:
        t('jornada: guardada (não pergunta ao Tangerino de novo)',
          na_requisicao(ana, lambda u, p: tmw.decisao_da_jornada(u)).get('motivo') == 'SEM_ENTRADA'
          and decidir.call_count == 0)
        tmw.limpar_decisao(ana)          # o que a batida pelo portal chama
        t('bateu o ponto: libera na próxima página (em qualquer worker)',
          na_requisicao(ana, lambda u, p: tmw.decisao_da_jornada(u)) == {} and decidir.call_count == 1)

    from knowledge_trails import bloqueio as kb
    trilha_falsa = mock.Mock(id=987654)
    with mock.patch.object(kb, 'trilha_que_trava', return_value=trilha_falsa):
        r = c.get('/notifications/my/')
        t('trilha obrigatória vencida trava', r.status_code == 302 and '987654' in r['Location'], r.get('Location'))
    with mock.patch.object(kb, 'trilha_que_trava', return_value=None):
        r = c.get('/notifications/my/')
        t('a trava ficou guardada', r.status_code == 302)
        kb.limpar_cache(ana.id)          # o que concluir/assinar chama
        r = c.get('/notifications/my/')
        t('concluiu a trilha: a próxima página abre', r.status_code == 200, r.status_code)

    # ------------------------------------------------------------------
    print('\n== UM USUÁRIO NÃO RECEBE O CACHE DE OUTRO ==')
    set_user_modules(bia, ['ponto'], granted_by=chefe)
    t('Bia vê o módulo dela', na_requisicao(bia, lambda u, p: granted_modules(u)) == {'ponto'})
    t('Ana não vê o da Bia', na_requisicao(ana, lambda u, p: granted_modules(u)) == set())
    t('nem a Bia, depois, o da Ana', na_requisicao(bia, lambda u, p: granted_modules(u)) == {'ponto'})
    chamadas = []

    def da_bia_na_requisicao_da_ana(u, p):
        for _ in range(2):
            cpp.guardado(bia, 'zz.outra', lambda: chamadas.append(1) or 'x')
    na_requisicao(ana, da_bia_na_requisicao_da_ana)
    pacote_ana = caches['default'].get(cpp._chave_pacote(ana.pk)) or {}
    t('dentro da requisição da Ana, o dado da Bia é calculado sempre e não entra no pacote',
      len(chamadas) == 2 and 'zz.outra' not in pacote_ana, (len(chamadas), sorted(pacote_ana)[:5]))
    t('os pacotes são por pessoa', cpp._chave_pacote(ana.pk) != cpp._chave_pacote(bia.pk)
      and caches['default'].get(cpp._chave_pacote(bia.pk)) is not None)

    # ------------------------------------------------------------------
    print('\n== ANÔNIMO, DADO PRONTO E REDIS COM PROBLEMA ==')
    antes = set(caches['default']._cache.keys())
    r = Client().get('/login/')
    novas = [k for k in set(caches['default']._cache.keys()) - antes if 'cpp:' in k]
    t('requisição anônima não cria nada no cache por página', r.status_code == 200 and not novas, novas)
    contador = []
    for _ in range(2):
        cpp.guardado(AnonymousUser(), 'zz.anon', lambda: contador.append(1))
    t('guardado() com anônimo só calcula', len(contador) == 2)

    def com_queryset(u, p):
        valor = cpp.guardado(u, 'zz.qs', lambda: User.objects.filter(pk=u.pk))
        obj = cpp.guardado(u, 'zz.obj', lambda: u)
        return valor, obj
    na_requisicao(ana, com_queryset)
    pacote = caches['default'].get(cpp._chave_pacote(ana.pk)) or {}
    t('queryset e objeto do banco não vão para o cache', 'zz.qs' not in pacote and 'zz.obj' not in pacote)
    t('dado pronto vai', 'acessos.modulos' in pacote and pacote['acessos.modulos'][2] == [])

    padrao = caches['default']
    with mock.patch.object(padrao, 'get_many', side_effect=ConnectionError('Redis fora')), \
            mock.patch.object(padrao, 'set', side_effect=ConnectionError('Redis fora')), \
            mock.patch.object(padrao, 'set_many', side_effect=ConnectionError('Redis fora')):
        r = c.get('/notifications/my/')
        t('Redis com erro: a página abre, calculando como antes', r.status_code == 200, r.status_code)
        r = c.get(estado, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        t('e o polling do Quiz também', r.status_code == 200 and r.json().get('ok') is True)
        set_user_modules(ana, ['ponto'], granted_by=chefe)     # subir a versão com o Redis fora: sem erro
        t('mudar acesso com o Redis fora não quebra', na_requisicao(ana, lambda u, p: granted_modules(u)) == {'ponto'})
    set_user_modules(ana, [], granted_by=chefe)

    original = padrao.get_many

    def lento(*a, **k):
        time.sleep(cpp.LENTO + 0.1)
        return original(*a, **k)
    with mock.patch.object(padrao, 'get_many', side_effect=lento):
        r = c.get('/notifications/my/')
    t('Redis lento: a página abre', r.status_code == 200)
    t('e o processo deixa o cache de lado por um tempo', cpp._fora_ate[0] > time.monotonic())
    with mock.patch.object(padrao, 'get_many', side_effect=AssertionError('não devia ler')):
        r = c.get('/notifications/my/')
    t('nesse tempo nem tenta ler o Redis', r.status_code == 200)
    cpp._fora_ate[0] = 0.0

finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    mock.patch.stopall()

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
