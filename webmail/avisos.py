"""Aviso de e-mail novo no celular e no computador.

Uma vigia em segundo plano (uma thread por worker do gunicorn) olha, a cada minuto, a
caixa de entrada de quem ligou o e-mail no portal. Chegou mensagem nova → push:

- app do celular (Expo, api_mobile.push) — os aparelhos em que a pessoa entrou pelo app;
- OneSignal (navegador do computador e o app Android do portal), pelo id do usuário;
- web push do próprio portal (notifications.push_utils), para quem se inscreveu por ele.

Regras:
- Só quem deixou "Avisar e-mail novo" ligado (ContaEmail.avisar_novos) e não desligou o
  push nas preferências de notificação.
- Nunca no envio de teste (teste_*.py), nem fora do gunicorn sem RC_VIGIA_EMAIL=1 — um
  runserver esquecido aberto não sai avisando ninguém.
- A conversa com o servidor é a mesma da tela (cliente.executar): senha recusada marca a
  conta e não volta a ser tentada (o fail2ban da VPS bloqueia o IP do portal inteiro).
- Vários workers: cada conta é olhada por um só de cada vez (cache.add, no Redis).
- O que já foi avisado fica guardado pelo UIDNEXT da caixa (cache, 30 dias): reiniciar o
  portal não repete aviso; a primeira olhada só marca o ponto de partida.
- Mensagem antiga que "chegou" (movida de volta para a entrada, restaurada da lixeira,
  caixa migrada) não avisa: só as de até 2 dias e ainda não lidas.
"""
import logging
import os
import random
import sys
import threading
import time
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db import close_old_connections
from django.utils import timezone

from . import cliente

logger = logging.getLogger(__name__)

INTERVALO = 60                 # segundos entre uma olhada e outra
GUARDA_SEGUNDOS = 30 * 86400   # quanto tempo o "já avisei até aqui" fica guardado
IDADE_MAXIMA = timedelta(days=2)


def chave_ponto(conta_pk):
    return f'webmail:aviso:ponto:{conta_pk}'


def chave_trava(conta_pk):
    return f'webmail:aviso:trava:{conta_pk}'


def chave_ignorar(conta_pk):
    return f'webmail:aviso:ignorar:{conta_pk}'


def ignorar(conta_pk, uids):
    """Mensagens que a própria pessoa pôs na caixa de entrada (restaurou da lixeira, desfez,
    tirou do spam, moveu de volta): ganham UID novo, mas não são e-mail chegando — não avisa."""
    if not uids:
        return
    atuais = set(cache.get(chave_ignorar(conta_pk)) or [])
    atuais |= {int(u) for u in uids}
    cache.set(chave_ignorar(conta_pk), sorted(atuais)[-500:], 86400)


# ── O que chegou ───────────────────────────────────────────────────────────

def _recentes(data_iso):
    if not data_iso:
        return True
    try:
        return timezone.now() - datetime.fromisoformat(data_iso) <= IDADE_MAXIMA
    except ValueError:
        return True


def novas_desde(s, ponto, ignorar=()):
    """(novo_ponto, mensagens novas) da caixa de entrada desde ``ponto`` = (UIDVALIDITY, UIDNEXT).

    Sem ponto (primeira olhada) ou com a caixa recriada (UIDVALIDITY mudou): só marca.
    """
    st = cliente._status(s, 'INBOX', '(UIDNEXT UIDVALIDITY)')
    agora = (st.get('UIDVALIDITY', 0), st.get('UIDNEXT', 0))
    if not ponto or tuple(ponto)[0] != agora[0] or not agora[1] or agora[1] <= tuple(ponto)[1]:
        return agora, []
    s.selecionar('INBOX', sincronizar=True)
    dados = s.uid('SEARCH', 'UID', f'{tuple(ponto)[1]}:*', 'UNSEEN')
    pular = set(ignorar or ())
    uids = sorted({int(u) for u in (dados[0] or b'').split()
                   if u.isdigit() and int(u) >= tuple(ponto)[1] and int(u) not in pular})
    if not uids:
        return agora, []
    msgs = cliente._resumos(s, [str(u) for u in uids[-50:]])
    return agora, [m for m in msgs if not m['lida'] and _recentes(m['data'])]


def texto_do_aviso(msgs):
    """(título, mensagem, link) do push."""
    if len(msgs) == 1:
        m = msgs[0]
        de = m['de'].get('nome') or m['de'].get('email') or 'alguém'
        corpo = m['assunto'] + (f' — {m["previa"]}' if m.get('previa') else '')
        return f'Novo e-mail de {de}', corpo[:240], f'/email/#m={m["uid"]}'
    nomes = []
    for m in msgs:
        de = m['de'].get('nome') or m['de'].get('email') or ''
        if de and de not in nomes:
            nomes.append(de)
    corpo = 'De ' + ', '.join(nomes[:3]) + (f' e mais {len(nomes) - 3}' if len(nomes) > 3 else '')
    return f'{len(msgs)} e-mails novos', corpo, '/email/'


# ── Para onde o aviso vai ─────────────────────────────────────────────────

def _push_desligado(user):
    from notifications.models import NotificationPreference
    pref = NotificationPreference.objects.filter(user=user).first()
    if pref is None:
        return False
    if not pref.push_enabled:
        return True
    if pref.quiet_hours_enabled and pref.quiet_hours_start and pref.quiet_hours_end:
        agora = timezone.localtime().time()
        ini, fim = pref.quiet_hours_start, pref.quiet_hours_end
        return (ini <= agora < fim) if ini <= fim else (agora >= ini or agora < fim)
    return False


def avisar(user, titulo, mensagem, link):
    """Manda o push pelos três caminhos. Devolve quais saíram (para o log e os testes)."""
    from core.utils import processo_de_teste
    if processo_de_teste():
        logger.info('aviso de e-mail: script de teste, push não enviado (%s)', titulo)
        return []
    saiu = []
    try:
        from api_mobile import push
        push._enfileirar([{'user_id': user.pk, 'titulo': titulo, 'mensagem': mensagem,
                           'link': link, 'pref': None, 'id': None}])
        saiu.append('app')
    except Exception:                                               # noqa: BLE001
        logger.warning('aviso de e-mail: push do app falhou', exc_info=True)
    try:
        from django.conf import settings
        from notifications.onesignal_service import onesignal_service
        if onesignal_service.enabled:
            base = getattr(settings, 'BASE_URL', '').rstrip('/')
            r = onesignal_service.send_to_external_users(
                [str(user.pk)], title=titulo, message=mensagem, url=base + link,
                icon=f'{base}/static/images/logo.png', data={'tipo': 'email', 'url': link})
            if r.get('success'):
                saiu.append('onesignal')
    except Exception:                                               # noqa: BLE001
        logger.warning('aviso de e-mail: OneSignal falhou', exc_info=True)
    try:
        from notifications.push_utils import send_push_notification_to_users
        r = send_push_notification_to_users([user], titulo, mensagem, action_url=link,
                                            icon='/static/images/logo.png')
        if r.get('success') and r.get('sent_count'):
            saiu.append('webpush')
    except Exception:                                               # noqa: BLE001
        logger.warning('aviso de e-mail: web push falhou', exc_info=True)
    return saiu


# ── Uma olhada ────────────────────────────────────────────────────────────

def olhar_conta(conta, enviar=avisar):
    """Olha a caixa de uma conta e avisa o que chegou. Devolve quantas mensagens avisou."""
    ponto = cache.get(chave_ponto(conta.pk))
    pular = cache.get(chave_ignorar(conta.pk)) or ()
    try:
        novo, msgs = cliente.executar(conta, lambda s: novas_desde(s, ponto, pular))
    except cliente.SenhaRecusada as exc:
        from .models import ContaEmail
        ContaEmail.objects.filter(pk=conta.pk).update(senha_recusada=True, ultimo_erro=str(exc)[:300])
        cliente.esquecer(conta.pk)
        return 0
    except cliente.ErroEmail:
        return 0                       # servidor fora: tenta de novo na próxima volta
    cache.set(chave_ponto(conta.pk), list(novo), GUARDA_SEGUNDOS)
    if not msgs:
        return 0
    # A bolinha do menu desatualiza: a próxima página pergunta de novo.
    cache.delete(f'webmail:nao_lidas:{conta.usuario_id}')
    if _push_desligado(conta.usuario):
        return 0
    titulo, mensagem, link = texto_do_aviso(msgs)
    enviar(conta.usuario, titulo, mensagem, link)
    logger.info('aviso de e-mail: %s mensagem(ns) nova(s) para o usuário %s', len(msgs), conta.usuario_id)
    return len(msgs)


def olhar_todas(enviar=avisar, so_contas=None):
    """Uma volta por todas as contas ligadas. Cada conta, um worker só por vez."""
    from .models import ContaEmail
    total = 0
    contas = (ContaEmail.objects.select_related('usuario')
              .filter(avisar_novos=True, senha_recusada=False, usuario__is_active=True))
    if so_contas is not None:
        contas = contas.filter(pk__in=so_contas)
    for conta in contas:
        if not cache.add(chave_trava(conta.pk), os.getpid(), INTERVALO - 10):
            continue
        try:
            total += olhar_conta(conta, enviar=enviar)
        except Exception:                                           # noqa: BLE001
            logger.warning('aviso de e-mail: a conta %s não foi olhada', conta.pk, exc_info=True)
    return total


# ── A vigia ───────────────────────────────────────────────────────────────

_thread = None
_trava = threading.Lock()


def deve_rodar():
    from core.utils import processo_de_teste
    if processo_de_teste():
        return False
    escolha = os.environ.get('RC_VIGIA_EMAIL', '').strip()
    if escolha in ('0', '1'):
        return escolha == '1'
    programa = os.path.basename(sys.argv[0]) if sys.argv else ''
    return 'gunicorn' in programa


def _laco():
    time.sleep(random.uniform(10, 30))          # workers subindo juntos não olham no mesmo segundo
    while True:
        try:
            close_old_connections()
            olhar_todas()
        except Exception:                                           # noqa: BLE001
            logger.exception('aviso de e-mail: a volta falhou')
        finally:
            close_old_connections()
        time.sleep(INTERVALO + random.uniform(0, 8))


def garantir_vigia():
    global _thread
    if not deve_rodar():
        return False
    with _trava:
        if _thread is not None and _thread.is_alive():
            return False
        _thread = threading.Thread(target=_laco, daemon=True, name='webmail-avisos')
        _thread.start()
    logger.info('Vigia de e-mail novo ligada no processo %s.', os.getpid())
    return True
