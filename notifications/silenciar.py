"""Quais notificações cada pessoa quer receber (22/12/2026).

Pedido: "Permita cada usuários escolher quais das notificações que ele ja recebe, ele quer receber".

Em /notifications/my/ a pessoa vê os tipos que já recebeu e desliga os que não quer. O tipo é o título sem números,
códigos e o que vem depois de ":" ou " — " ("Chamado #123 - Fechado" → "Chamado - Fechado"; "Escala fora do modelo:
Ana" → "Escala fora do modelo"). Desligado, o tipo não nasce mais para ela em nenhum lugar:

- ``core.Notification`` e ``UserNotification``: ``save`` de linha nova não grava; ``bulk_create`` tira a linha
  (``api_mobile.push.AvisaOCelularQuerySet``). Sem linha, também não sai o push do celular.
- ``NotificationService.send_notification`` tira a pessoa antes de todos os canais (sino, push, OneSignal, e-mail).
- ``api_mobile.push.avisar_pessoas`` (push sem linha no sino) tira a pessoa.

Custo: quem ainda não desligou nada não paga consulta — o conjunto de quem tem algo desligado fica no cache.
"""
import re
import unicodedata
from collections import OrderedDict
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

CHAVE_CACHE = 'notif:silenciados:v1'
TEMPO_CACHE = 60 * 60
DIAS_DO_HISTORICO = 180
LIMITE_DO_HISTORICO = 6000  # por sino: o SUPERADMIN recebe tudo (dezenas de milhares)

_EMOJI = re.compile('[\U0001F000-\U0001FFFF\u2190-\u2BFF\uFE0F\u200D]')
_CORTE = re.compile(r':|\s[—–]\s')
_CODIGO = re.compile(r'#?\b[\w./-]*\d[\w./-]*')
_ESPACOS = re.compile(r'\s+')


def tipo_do_titulo(titulo):
    """(chave, rótulo) do tipo de um título. O rótulo é o que a pessoa lê; a chave é ele sem acento e em minúsculas."""
    t = _EMOJI.sub('', str(titulo or ''))
    t = _CORTE.split(t, 1)[0]
    t = _CODIGO.sub('', t).replace('#', '')
    t = _ESPACOS.sub(' ', t)
    t = re.sub(r'(\s-)+\s*$', '', re.sub(r'\s-\s-\s', ' - ', t)).strip(' -·|')
    rotulo = t[:200] or 'Sem título'
    chave = unicodedata.normalize('NFKD', rotulo).encode('ascii', 'ignore').decode().lower()
    return _ESPACOS.sub(' ', chave).strip()[:120] or 'sem titulo', rotulo


def esquecer():
    cache.delete(CHAVE_CACHE)


def usuarios_com_silencio():
    """Ids de quem desligou algum tipo (do cache; uma consulta quando o cache esvazia)."""
    ids = cache.get(CHAVE_CACHE)
    if ids is None:
        from .models import AvisoSilenciado
        try:
            # Savepoint: no Postgres, um erro aqui (tabela ainda sem migração) estragaria a transação de quem
            # está criando a notificação. Na falha, ninguém fica silenciado e nada vai para o cache.
            with transaction.atomic():
                ids = frozenset(AvisoSilenciado.objects.values_list('user_id', flat=True).distinct())
        except Exception:  # noqa: BLE001
            return frozenset()
        cache.set(CHAVE_CACHE, ids, TEMPO_CACHE)
    return ids


def silenciadas_de(user_ids):
    """{user_id: {chaves desligadas}}, só de quem tem alguma."""
    alvo = set(user_ids or ()) & usuarios_com_silencio()
    if not alvo:
        return {}
    from .models import AvisoSilenciado
    saida = {}
    try:
        with transaction.atomic():  # savepoint, como em usuarios_com_silencio
            for uid, chave in AvisoSilenciado.objects.filter(user_id__in=alvo).values_list('user_id', 'chave'):
                saida.setdefault(uid, set()).add(chave)
    except Exception:  # noqa: BLE001
        return {}
    return saida


def deve_silenciar(user_id, titulo):
    if not user_id or user_id not in usuarios_com_silencio():
        return False
    return tipo_do_titulo(titulo)[0] in silenciadas_de([user_id]).get(user_id, ())


def _titulo_do_obj(obj):
    if obj._meta.label == 'notifications.UserNotification':
        return obj.notification.title if obj.notification_id else ''
    return getattr(obj, 'title', '')


def deve_silenciar_obj(obj):
    """Para o ``save`` de uma linha nova de qualquer dos dois sinos. Nunca levanta erro (na dúvida, grava)."""
    try:
        uid = obj.user_id
        if not uid or uid not in usuarios_com_silencio():
            return False
        return deve_silenciar(uid, _titulo_do_obj(obj))
    except Exception:  # noqa: BLE001
        return False


def filtrar_criacao(objs):
    """Tira de um ``bulk_create`` as linhas de tipos que a pessoa desligou."""
    try:
        com = usuarios_com_silencio()
        if not com or not any(getattr(o, 'user_id', None) in com for o in objs):
            return objs
        desligadas = silenciadas_de({o.user_id for o in objs})
        return [o for o in objs if tipo_do_titulo(_titulo_do_obj(o))[0] not in desligadas.get(o.user_id, ())]
    except Exception:  # noqa: BLE001
        return objs


def sem_silenciados(pessoas, titulo):
    """A lista de usuários sem quem desligou o tipo deste título."""
    try:
        desligadas = silenciadas_de({u.pk for u in pessoas})
        if not desligadas:
            return pessoas
        chave = tipo_do_titulo(titulo)[0]
        return [u for u in pessoas if chave not in desligadas.get(u.pk, ())]
    except Exception:  # noqa: BLE001
        return pessoas


def receber(user, rotulo, sim):
    """Liga (``sim``) ou desliga o tipo do ``rotulo`` para ``user``. Devolve (chave, rótulo)."""
    from .models import AvisoSilenciado
    chave, rotulo = tipo_do_titulo(rotulo)
    if sim:
        AvisoSilenciado.objects.filter(user=user, chave=chave).delete()
    else:
        AvisoSilenciado.objects.get_or_create(user=user, chave=chave, defaults={'rotulo': rotulo})
    esquecer()
    return chave, rotulo


# Cor e ícone do tipo pela origem (os mesmos de notifications.views.TIPOS_DE_NOTIFICACAO).
_AREA_DO_SINO_ANTIGO = {'TICKET': 'TICKET', 'TICKET_UPDATE': 'TICKET', 'COMMUNICATION': 'COMMUNICATION'}


def tipos_recebidos(user):
    """Os tipos que a pessoa recebeu nos últimos ``DIAS_DO_HISTORICO`` dias, mais os que ela já desligou.

    [{'chave', 'rotulo', 'area', 'total', 'ultimo', 'receber'}], os mais frequentes primeiro.
    """
    from core.models import Notification
    from .models import AvisoSilenciado, UserNotification

    desde = timezone.now() - timedelta(days=DIAS_DO_HISTORICO)
    tipos = OrderedDict()

    def somar(titulo, quando, area):
        chave, rotulo = tipo_do_titulo(titulo)
        t = tipos.get(chave)
        if t is None:
            tipos[chave] = {'chave': chave, 'rotulo': rotulo, 'area': area, 'total': 1, 'ultimo': quando, 'receber': True}
        else:
            t['total'] += 1
            if quando > t['ultimo']:
                t['ultimo'] = quando

    for titulo, quando, area in (UserNotification.objects.filter(user=user, created_at__gte=desde)
                                 .order_by('-created_at')
                                 .values_list('notification__title', 'created_at', 'notification__notification_type')
                                 [:LIMITE_DO_HISTORICO]):
        somar(titulo, quando, area)
    for titulo, quando, area in (Notification.objects.filter(user=user, created_at__gte=desde).order_by('-created_at')
                                 .values_list('title', 'created_at', 'notification_type')[:LIMITE_DO_HISTORICO]):
        somar(titulo, quando, _AREA_DO_SINO_ANTIGO.get(area, 'SYSTEM'))
    for chave, rotulo in AvisoSilenciado.objects.filter(user=user).values_list('chave', 'rotulo'):
        t = tipos.setdefault(chave, {'chave': chave, 'rotulo': rotulo, 'area': 'SYSTEM', 'total': 0,
                                     'ultimo': None, 'receber': True})
        t['receber'] = False
    return sorted(tipos.values(), key=lambda t: (-t['total'], t['rotulo'].lower()))
