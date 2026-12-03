"""Quiz — modo livre (cada um no seu ritmo) e escolha de quem conduz a sala.

Pedidos (áudios de 03/12/2026):
1. "Modo livre": as lojas têm turnos diferentes e o responsável não quer esperar
   todo mundo entrar. Na sala livre cada pessoa entra quando quiser, responde no
   próprio ritmo (o tempo de cada pergunta conta de quando ela abriu) e já entra
   no ranking. A sala fica aberta até o responsável encerrar ou até a data/hora
   de fechamento. O ranking aparece para quem terminou e para quem conduz.
2. Quem cria a sala escolhe quem conduz (o regional, o gerente da loja), mesmo
   sem a liberação de criar quiz — e quem criou continua podendo conduzir.

Relógio de mentira (``quiz.jogo.agora``), transação desfeita no fim, caches em
memória e dublês para push/e-mail/WhatsApp (o teste confere que nada saiu).
"""
import json
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-quiz-livre'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-quiz-livre-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.cache import caches
from django.db import transaction
from django.test import Client, RequestFactory
from django.utils import timezone

from core.models import Notification
from quiz import home, jogo
from quiz.context_processors import quiz_menu
from quiz.models import Alternativa, Participante, Pergunta, Quiz, Resposta, Sala
from quiz.permissoes import pode_conduzir, pode_gerenciar
from users.models import Sector, UserModuleAccess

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


class Relogio:
    def __init__(self, inicio):
        self.agora = inicio

    def __call__(self):
        return self.agora

    def em(self, base, segundos):
        self.agora = base + timedelta(seconds=segundos)


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


def avisos(r):
    return ' | '.join(str(m) for m in get_messages(r.wsgi_request))


def json_de(r):
    return r.json() if r['Content-Type'].startswith('application/json') else None


def campo(momento):
    return timezone.localtime(momento).strftime('%Y-%m-%dT%H:%M')


envios = {nome: mock.MagicMock(return_value={}) for nome in (
    'notifications.push_utils.send_push_notification_to_user',
    'notifications.push_utils.send_push_notification_to_users',
    'notifications.services.send_notification',
    'notifications.services.send_notification_all_channels',
    'notifications.onesignal_service.OneSignalService.send_notification',
    'notifications.truepush_service.TruePushService.send_notification',
)}
remendos = []
for caminho, duble in envios.items():
    try:
        remendo = mock.patch(caminho, duble)
        remendo.start()
        remendos.append(remendo)
    except (AttributeError, ImportError):
        pass

relogio = Relogio(timezone.now().replace(second=0, microsecond=0))
remendo_relogio = mock.patch.object(jogo, 'agora', relogio)
remendo_relogio.start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    assert not User.objects.filter(username__startswith='zzqlivre.').exists(), 'usuários do teste já existem'
    caches['local'].clear()
    loja = Sector.objects.create(name='ZZ Loja Quiz Livre')
    escritorio = Sector.objects.create(name='ZZ Escritório Quiz Livre')

    def novo(apelido, hierarquia='PADRAO', setor=loja, cargo='CONSULTOR DE VENDAS'):
        return User.objects.create_user(
            username=f'zzqlivre.{apelido}', email=f'zzqlivre.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=apelido.title(), last_name='Zz Livre', hierarchy=hierarquia, sector=setor, job_title=cargo)

    chefe = novo('chefe', 'SUPERADMIN', escritorio, 'DIRETOR')
    gestor = novo('gestor', setor=escritorio, cargo='TREINAMENTO')
    outro_gestor = novo('outrogestor', setor=escritorio, cargo='TREINAMENTO')
    regional = novo('regional', cargo='GERENTE REGIONAL')
    joao, maria, ana, bia = novo('joao'), novo('maria'), novo('ana'), novo('bia')
    for u in (gestor, outro_gestor):
        UserModuleAccess.objects.create(user=u, module_key='quiz.gestao', granted_by=chefe)
    gestor, outro_gestor = User.objects.get(pk=gestor.pk), User.objects.get(pk=outro_gestor.pk)
    t('o regional não tem a gestão do Quiz', not pode_gerenciar(regional))

    quiz = Quiz.objects.create(titulo='ZZ Quiz Livre', criado_por=gestor)
    certas = []
    for n, (enunciado, tempo) in enumerate([('ZZ Qual o plano de 100GB?', 20), ('ZZ Qual a cor da Vivo?', 20)]):
        p = Pergunta.objects.create(quiz=quiz, ordem=n, enunciado=enunciado, tempo_limite=tempo)
        a = Alternativa.objects.create(pergunta=p, ordem=0, texto='Certa', correta=True)
        b = Alternativa.objects.create(pergunta=p, ordem=1, texto='Errada', correta=False)
        certas.append((a.pk, b.pk))
    quiz.status = Quiz.Status.PUBLICADO
    quiz.publicado_em = timezone.now()
    quiz.save()

    cg, cc, co, cr = cliente(gestor), cliente(chefe), cliente(outro_gestor), cliente(regional)
    cj, cm, ca, cb = cliente(joao), cliente(maria), cliente(ana), cliente(bia)

    # =====================================================================
    print('== CRIAR SALA LIVRE COM OUTRA PESSOA CONDUZINDO ==')
    r = cg.get('/quiz/salas/nova/')
    corpo = r.content.decode()
    t('o formulário oferece os dois modos e a escolha de quem conduz',
      r.status_code == 200 and 'value="LIVRE"' in corpo and 'value="AO_VIVO"' in corpo
      and 'name="responsavel"' in corpo and 'name="fecha_em"' in corpo)
    t('quem conduz vem marcado como quem está criando',
      r.context['valores']['responsavel'] == gestor.pk, r.context['valores'])
    abre = relogio.agora - timedelta(minutes=1)
    fecha = relogio.agora + timedelta(hours=8)
    base = {'quiz': quiz.pk, 'nome': 'ZZ Sala Livre', 'agendada_para': campo(abre), 'modo': 'LIVRE',
            'fecha_em': campo(fecha), 'responsavel': regional.pk,
            'usuarios': [joao.pk, maria.pk, ana.pk, regional.pk]}
    r = cg.post('/quiz/salas/nova/', {**base, 'fecha_em': campo(abre - timedelta(hours=1))})
    t('fechamento antes da abertura: não cria', r.status_code == 200 and 'depois da abertura' in r.context['erro'])
    r = cg.post('/quiz/salas/nova/', {**base, 'responsavel': 999999999})
    t('responsável que não existe: não cria', r.status_code == 200 and 'conduz' in r.context['erro'])
    r = cg.post('/quiz/salas/nova/', base)
    sala = Sala.objects.filter(nome='ZZ Sala Livre').first()
    t('sala criada no modo livre, com o fechamento',
      sala is not None and sala.modo == 'LIVRE' and sala.livre and sala.fecha_em == fecha, sala and sala.modo)
    cod = sala.codigo
    t('o responsável é o regional e quem criou fica registrado',
      sala.responsavel_id == regional.pk and sala.criada_por_id == gestor.pk)
    t('quem conduz não vira participante (mesmo marcado na lista)',
      set(sala.participantes.values_list('user_id', flat=True)) == {joao.pk, maria.pk, ana.pk})
    t('o regional recebe o aviso "Você vai conduzir um quiz" com o painel',
      Notification.objects.filter(user=regional, title='Você vai conduzir um quiz',
                                  related_url=f'/quiz/salas/{cod}/painel/').exists())
    aviso = Notification.objects.filter(user=joao, title='Você foi chamado para um quiz').first()
    t('o participante é avisado de que joga quando quiser, até o fechamento',
      aviso and 'jogue quando quiser' in aviso.message and 'até' in aviso.message, aviso and aviso.message)

    print('\n== QUEM CONDUZ ==')
    t('o regional conduz (sem a gestão)', pode_conduzir(regional, sala))
    t('quem criou continua conduzindo', pode_conduzir(gestor, sala))
    t('outro gestor só acompanha', not pode_conduzir(outro_gestor, sala))
    t('o SUPERADMIN conduz', pode_conduzir(chefe, sala))
    t('participante não conduz', not pode_conduzir(joao, sala))
    r = cr.get('/quiz/')
    t('o regional vê a sala em "Salas que você conduz" na entrada do Quiz',
      r.status_code == 200 and any(s.pk == sala.pk for s in r.context['minhas_salas']))
    r = cr.get(f'/quiz/salas/{cod}/painel/')
    t('o regional abre o painel da sala', r.status_code == 200 and r.context['pode_conduzir'])
    r = cr.get('/quiz/salas/')
    t('mas o resto da gestão continua fechado para ele', r.status_code == 302 and r.url == '/quiz/')
    r = cj.get(f'/quiz/salas/{cod}/painel/')
    t('participante não abre o painel', r.status_code == 302 and r.url == '/quiz/')
    r = co.post(f'/quiz/salas/{cod}/painel/acao/', {'acao': 'encerrar'})
    t('outro gestor não encerra (403)', r.status_code == 403)
    r = cr.post(f'/quiz/salas/{cod}/painel/acao/', {'acao': 'iniciar'})
    t('no modo livre não há "iniciar" (cada um joga no seu ritmo)', r.status_code == 409 and 'ritmo' in json_de(r)['erro'])

    # =====================================================================
    print('\n== JOÃO JOGA DE MANHÃ ==')
    T0 = relogio.agora
    r = cj.get(f'/quiz/sala/{cod}/')
    t('abre a tela do jogo', r.status_code == 200)
    e = json_de(cj.get(f'/quiz/sala/{cod}/estado/'))
    t('antes de começar: etapa INICIO, modo LIVRE', e['modo'] == 'LIVRE' and e['etapa'] == 'INICIO'
      and e['total_perguntas'] == 2, e)
    r = cj.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 0, 'alternativa': certas[0][0]}),
                content_type='application/json')
    t('responder sem abrir a pergunta não vale', r.status_code == 409, json_de(r))
    r = cj.post(f'/quiz/sala/{cod}/abrir/')
    e = json_de(r)
    t('"Começar" abre a 1ª pergunta com o tempo cheio',
      r.status_code == 200 and e['etapa'] == 'PERGUNTA' and e['indice'] == 0 and e['restante_ms'] == 20000, e)
    t('e a tela não sabe qual é a certa', all('correta' not in a for a in e['alternativas']))
    t('a sala passa a "em andamento" (e o quiz conta como jogado)',
      Sala.objects.get(pk=sala.pk).fase == 'PERGUNTA' and quiz.ja_jogado())
    relogio.em(T0, 2)
    e = json_de(cj.post(f'/quiz/sala/{cod}/abrir/'))
    t('pedir de novo (clique duplo) não pula de pergunta', e['etapa'] == 'PERGUNTA' and e['indice'] == 0
      and e['restante_ms'] == 18000, e)
    relogio.em(T0, 4)
    r = cj.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 0, 'alternativa': certas[0][0]}),
                content_type='application/json')
    d = json_de(r)
    t('acertou em 4 s: 900 pontos', r.status_code == 200 and d['correta'] is True and d['pontos'] == 900, d)
    t('a resposta não traz a alternativa certa', 'alternativas' not in d and 'certa' not in d)
    r = cj.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 0, 'alternativa': certas[0][1]}),
                content_type='application/json')
    t('responder de novo não vale', r.status_code == 409)
    e = json_de(cj.get(f'/quiz/sala/{cod}/estado/'))
    t('depois de responder: FEEDBACK com acerto e pontos, sem gabarito',
      e['etapa'] == 'FEEDBACK' and e['indice'] == 0 and e['minha']['correta'] and e['minha']['pontos'] == 900
      and e['pontos_total'] == 900 and 'alternativas' not in e, e)
    relogio.em(T0, 4 + 120)               # dois minutos de pausa entre uma e outra: não conta
    e = json_de(cj.post(f'/quiz/sala/{cod}/abrir/'))
    t('a 2ª pergunta abre com o tempo cheio, contado de agora', e['etapa'] == 'PERGUNTA' and e['indice'] == 1
      and e['restante_ms'] == 20000, e)
    relogio.em(T0, 4 + 120 + 2)
    d = json_de(cj.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 1, 'alternativa': certas[1][1]}),
                        content_type='application/json'))
    t('errou: zero', d['ok'] and d['correta'] is False and d['pontos'] == 0, d)
    e = json_de(cj.get(f'/quiz/sala/{cod}/estado/'))
    pj = Participante.objects.get(sala=sala, user=joao)
    t('terminou: etapa FIM, com o ranking e o link do resultado',
      e['etapa'] == 'FIM' and e['posicao'] == 1 and e['pontos_total'] == 900 and e['acertos'] == 1
      and e['erros'] == 1 and e['ranking'][0]['eu'] and e.get('url_resultado') == f'/quiz/sala/{cod}/meu-resultado/', e)
    t('fica marcado que ele terminou', pj.concluiu_em is not None and pj.pontos == 900)
    r = cj.get(f'/quiz/sala/{cod}/meu-resultado/')
    corpo = r.content.decode()
    t('"Meu resultado" abre com a sala ainda aberta, com o ranking e sem o gabarito',
      r.status_code == 200 and r.context['gabarito'] is False and r.context['ranking']
      and 'aparece quando a sala fechar' in corpo, r.status_code)
    r = cj.post(f'/quiz/sala/{cod}/abrir/')
    t('quem terminou não abre mais pergunta', json_de(r)['etapa'] == 'FIM')
    t('o cartão da home não chama mais quem terminou', not any(s['sala'].pk == sala.pk for s in home.salas_aguardando(joao)))
    r = cj.get('/quiz/')
    t('e na entrada do Quiz a sala aparece como "Você terminou"', 'Você terminou' in r.content.decode())

    # =====================================================================
    print('\n== MARIA JOGA À TARDE ==')
    T1 = T0 + timedelta(hours=5)
    relogio.agora = T1
    t('a home da Maria mostra a sala para jogar quando quiser',
      any(s['sala'].pk == sala.pk and s['livre'] and s['aberta_agora'] for s in home.salas_aguardando(maria)))
    req = RequestFactory().get('/')
    req.user = maria
    menu = quiz_menu(req)
    t('o menu conta a sala, sem piscar "ao vivo"', menu.get('quiz_salas_abertas') == 1 and not menu.get('quiz_ao_vivo'), menu)
    e = json_de(cm.post(f'/quiz/sala/{cod}/abrir/'))
    t('a Maria começa à tarde com o tempo cheio', e['etapa'] == 'PERGUNTA' and e['restante_ms'] == 20000, e)
    relogio.em(T1, 20 + 4)                # deixou o tempo (e a folga) acabar
    r = cm.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 0, 'alternativa': certas[0][0]}),
                content_type='application/json')
    t('depois do tempo não vale', r.status_code == 409 and 'tempo' in json_de(r)['erro'], json_de(r))
    e = json_de(cm.get(f'/quiz/sala/{cod}/estado/'))
    t('a pergunta vencida vira FEEDBACK "tempo acabou"', e['etapa'] == 'FEEDBACK' and not e['minha']['respondida'], e)
    r = cm.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 1, 'alternativa': certas[1][0]}),
                content_type='application/json')
    t('não dá para responder a próxima sem abrir', r.status_code == 409)
    relogio.em(T1, 60)
    cm.post(f'/quiz/sala/{cod}/abrir/')
    relogio.em(T1, 70)
    d = json_de(cm.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 1, 'alternativa': certas[1][0]}),
                        content_type='application/json'))
    t('acertou em 10 s de 20: 750 pontos', d['ok'] and d['pontos'] == 750, d)
    e = json_de(cm.get(f'/quiz/sala/{cod}/estado/'))
    t('a Maria termina em 2º, atrás do João', e['etapa'] == 'FIM' and e['posicao'] == 2
      and [p['nome'] for p in e['ranking']] == [joao.get_full_name(), maria.get_full_name()], e)
    t('e o FIM mostra como foi a última pergunta', e['minha']['correta'] and e['minha']['pontos'] == 750)

    print('\n== QUEM NÃO FOI CHAMADO ENTRA PELO CÓDIGO ==')
    r = cb.post('/quiz/entrar/', {'codigo': cod})
    t('a Bia entra pela sala livre aberta', r.status_code == 302 and r.url == f'/quiz/sala/{cod}/'
      and Participante.objects.filter(sala=sala, user=bia, origem='CODIGO').exists())

    print('\n== PAINEL DE QUEM CONDUZ ==')
    e = json_de(ca.post(f'/quiz/sala/{cod}/abrir/'))         # a Ana começa e para no meio
    p = json_de(cr.get(f'/quiz/salas/{cod}/painel/estado/'))
    t('o painel mostra quem terminou, quem está jogando e o ranking',
      p['modo'] == 'LIVRE' and p['terminaram'] == 2 and p['jogando'] == 1 and p['convidados'] == 4
      and [x['nome'] for x in p['ranking']][:2] == [joao.get_full_name(), maria.get_full_name()], p)
    t('e o andamento de cada um', {x['nome']: (x['respondidas'], x['terminou']) for x in p['pessoas']}.get(
        joao.get_full_name()) == (2, True), p['pessoas'])

    print('\n== EDITAR A SALA EM ANDAMENTO ==')
    outro_quiz = Quiz.objects.create(titulo='ZZ Outro Quiz', status=Quiz.Status.PUBLICADO, publicado_em=timezone.now())
    novo_fecha = fecha + timedelta(hours=2)
    r = cg.post(f'/quiz/salas/{cod}/editar/', {**base, 'quiz': outro_quiz.pk, 'modo': 'AO_VIVO',
                                               'fecha_em': campo(novo_fecha),
                                               'usuarios': [joao.pk, maria.pk, ana.pk, bia.pk]})
    sala.refresh_from_db()
    t('sala livre em andamento: muda o fechamento', r.status_code == 302 and sala.fecha_em == novo_fecha, avisos(r))
    t('mas o quiz e o modo ficam como estavam', sala.quiz_id == quiz.pk and sala.modo == 'LIVRE')

    print('\n== FECHAMENTO NA DATA/HORA ==')
    relogio.agora = sala.fecha_em + timedelta(seconds=1)
    r = ca.post(f'/quiz/sala/{cod}/responder/', json.dumps({'indice': 0, 'alternativa': certas[0][0]}),
                content_type='application/json')
    t('passou do fechamento: ninguém mais responde', r.status_code == 409 and 'encerrada' in json_de(r)['erro'], json_de(r))
    sala.refresh_from_db()
    t('a sala se encerra sozinha, com o horário do fechamento', sala.encerrada and sala.encerrada_em == sala.fecha_em)
    e = json_de(ca.get(f'/quiz/sala/{cod}/estado/'))
    t('a Ana vê o fim de jogo com o pódio', e['etapa'] == 'ENCERRADA' and e['podio'][0]['nome'] == joao.get_full_name(), e)
    r = cj.get(f'/quiz/sala/{cod}/meu-resultado/')
    t('com a sala fechada, o gabarito aparece', r.status_code == 200 and r.context['gabarito'] is True
      and 'aparece quando a sala fechar' not in r.content.decode())
    r = cr.get(f'/quiz/salas/{cod}/resultados/')
    t('o regional (que conduz) abre os resultados da sala', r.status_code == 200)

    print('\n== ENCERRAR PELO PAINEL E VARREDURA ==')
    sala2 = Sala.objects.create(quiz=quiz, nome='ZZ Livre 2', agendada_para=relogio.agora - timedelta(minutes=5),
                                responsavel=regional, criada_por=chefe, modo=Sala.Modo.LIVRE)
    Participante.objects.create(sala=sala2, user=joao)
    r = cr.post(f'/quiz/salas/{sala2.codigo}/painel/acao/', {'acao': 'encerrar'})
    sala2.refresh_from_db()
    t('sem fechamento marcado, quem conduz encerra quando quiser', r.status_code == 200 and sala2.encerrada, json_de(r))
    sala3 = Sala.objects.create(quiz=quiz, nome='ZZ Livre 3', agendada_para=relogio.agora - timedelta(hours=3),
                                fecha_em=relogio.agora - timedelta(hours=1), responsavel=gestor, criada_por=gestor,
                                modo=Sala.Modo.LIVRE)
    cg.get('/quiz/salas/')
    sala3.refresh_from_db()
    t('sala livre com o prazo vencido sai das abertas ao abrir a lista', sala3.encerrada and sala3.encerrada_em == sala3.fecha_em)
    sala4 = Sala.objects.create(quiz=quiz, nome='ZZ Livre 4', agendada_para=relogio.agora + timedelta(hours=1),
                                responsavel=gestor, criada_por=gestor, modo=Sala.Modo.LIVRE)
    Participante.objects.create(sala=sala4, user=joao)
    e = json_de(cj.get(f'/quiz/sala/{sala4.codigo}/estado/'))
    t('antes da abertura: etapa AGUARDANDO com o horário', e['etapa'] == 'AGUARDANDO' and e['abre_em'], e)
    r = cj.post(f'/quiz/sala/{sala4.codigo}/abrir/')
    t('e não abre pergunta antes da hora', r.status_code == 409 and 'abre em' in json_de(r)['erro'])
    r = cg.post(f'/quiz/salas/{sala4.codigo}/painel/acao/', {'acao': 'cancelar'})
    t('ninguém jogou ainda: dá para cancelar', r.status_code == 200 and Sala.objects.get(pk=sala4.pk).fase == 'CANCELADA')

    # =====================================================================
    print('\n== AO VIVO COM OUTRA PESSOA CONDUZINDO ==')
    r = cc.post('/quiz/salas/nova/', {'quiz': quiz.pk, 'nome': 'ZZ Ao Vivo Regional', 'modo': 'AO_VIVO',
                                      'agendada_para': campo(relogio.agora), 'fecha_em': campo(novo_fecha),
                                      'responsavel': regional.pk, 'usuarios': [joao.pk, maria.pk]})
    vivo = Sala.objects.get(nome='ZZ Ao Vivo Regional')
    t('sala ao vivo criada pelo SUPERADMIN com o regional conduzindo (e sem fechamento)',
      vivo.modo == 'AO_VIVO' and vivo.responsavel_id == regional.pk and vivo.criada_por_id == chefe.pk
      and vivo.fecha_em is None)
    cj.get(f'/quiz/sala/{vivo.codigo}/estado/')
    r = cr.post(f'/quiz/salas/{vivo.codigo}/painel/acao/', {'acao': 'iniciar'})
    t('o regional inicia a partida ao vivo de lá', r.status_code == 200 and json_de(r)['fase'] == 'PERGUNTA', json_de(r))
    r = cr.post(f'/quiz/salas/{vivo.codigo}/painel/acao/', {'acao': 'revelar'})
    r2 = cr.post(f'/quiz/salas/{vivo.codigo}/painel/acao/', {'acao': 'encerrar'})
    t('conduz e encerra', r.status_code == 200 and r2.status_code == 200 and json_de(r2)['fase'] == 'ENCERRADA')
    r = cr.get(f'/quiz/salas/{vivo.codigo}/editar/')
    t('editar a sala continua sendo da gestão', r.status_code == 302)

    print('\n== SALA ANTIGA (SEM "CRIADA POR") TROCANDO DE RESPONSÁVEL ==')
    antiga = Sala.objects.create(quiz=quiz, nome='ZZ Antiga', agendada_para=relogio.agora + timedelta(days=1),
                                 responsavel=gestor)
    Participante.objects.create(sala=antiga, user=joao)
    r = cg.post(f'/quiz/salas/{antiga.codigo}/editar/', {
        'quiz': quiz.pk, 'nome': 'ZZ Antiga', 'modo': 'AO_VIVO', 'agendada_para': campo(antiga.agendada_para),
        'responsavel': regional.pk, 'usuarios': [joao.pk]})
    antiga.refresh_from_db()
    t('o antigo responsável vira "quem criou" e continua conduzindo',
      antiga.responsavel_id == regional.pk and antiga.criada_por_id == gestor.pk and pode_conduzir(gestor, antiga),
      (antiga.responsavel_id, antiga.criada_por_id))

    t('em todo o teste, nada saiu por push, e-mail ou WhatsApp', not any(d.called for d in envios.values()),
      [n for n, d in envios.items() if d.called])
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    remendo_relogio.stop()
    for remendo in remendos:
        remendo.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
