"""O que se repete em toda página fica 60 s no Redis, por pessoa (09/12/2026).

Medido antes: ~20 consultas de middleware em toda requisição logada de quem é de
loja (bloqueio de cursos e popups, configuração do ponto, grupos, módulos
liberados), mesmo no polling do Quiz, e mais ~10 do menu quando a página é HTML.
O ``menu_por_usuario`` (core/desempenho.py) já guardava o menu, mas na memória de
cada processo: cada worker recalculava e uma mudança de acesso só valia no
worker que a gravou.

Como funciona
-------------
- Cada resultado é uma **entrada** com nome ('cursos.bloqueio', 'popups.pendentes',
  'menu:<context processor>', 'tem:<chave>', ...). As entradas da pessoa ficam
  juntas num **pacote** (uma chave no Redis por pessoa).
- Cada entrada leva a **ficha** das versões de que depende: a versão de cada
  **área** que ela usa (``AREAS``, uma chave no Redis por área, comum a todos) e a
  versão da **pessoa** (uma chave por pessoa), mais o ``updated_at`` dela. Quando o
  dado muda, a versão sobe (``subir``) e a ficha guardada deixa de bater: a entrada
  é recalculada na próxima leitura, em qualquer worker. Nada espera os 60 s.
- Por requisição: **uma** ida ao Redis (``get_many`` das versões + o pacote) e, só
  quando algo foi recalculado, uma gravação no fim.

Regras
------
- Só para quem está logado e só o pacote do dono da requisição (``request.user``):
  nada de cache entre pessoas; requisição anônima nem passa por aqui.
- Só dado pronto (bool, número, texto, data, lista, dicionário): objeto do banco ou
  queryset não entra (``_simples``) e é recalculado sempre.
- Redis fora ou lento: calcula como antes, sem erro (``IGNORE_EXCEPTIONS`` no
  settings + este módulo engolindo qualquer exceção do cache). Se a leitura passar
  de 1 s, este processo deixa o cache de lado por 60 s.
- Mudança feita numa requisição: a versão sobe no fim dela (depois do commit), e
  a própria requisição para de usar o pacote dali em diante. Fora de requisição
  (thread, comando, teste): sobe na hora e de novo depois do commit.
"""
import logging
import random
import time
from datetime import date, datetime
from decimal import Decimal

from django.core.cache import caches
from django.db import transaction

logger = logging.getLogger(__name__)

SEGUNDOS = 60
VIDA_VERSAO = 30 * 86400
VIDA_PACOTE = 2 * SEGUNDOS
LENTO = 1.0                    # leitura acima disso: Redis com problema
PAUSA_SE_LENTO = 60

AREAS = ('acessos', 'cursos', 'popups', 'ponto', 'trilhas')

_fora_ate = [0.0]


def _cache():
    return caches['default']


def _chave_area(area):
    return f'cpp:v:{area}'


def _chave_pessoa(uid):
    return f'cpp:v:u:{uid}'


def _chave_pacote(uid):
    return f'cpp:p:{uid}'


def _nova_versao():
    return f'{time.time_ns():x}{random.getrandbits(20):05x}'


def _memo():
    from core.desempenho import _memo as memo
    return memo.get()


def _dono(d):
    """pk de quem está logado nesta requisição (ou None)."""
    req = d.get('cpp:request')
    if req is None:
        return None
    try:
        user = req.user
        return user.pk if user.is_authenticated else None
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------
# Dado pronto
# --------------------------------------------------------------------------
def _simples(valor, fundo=0):
    if fundo > 6:
        return False
    if valor is None or isinstance(valor, (bool, int, float, str, Decimal, date, datetime)):
        return True
    if isinstance(valor, (list, tuple, set, frozenset)):
        return all(_simples(v, fundo + 1) for v in valor)
    if isinstance(valor, dict):
        return all(isinstance(k, str) and _simples(v, fundo + 1) for k, v in valor.items())
    return False


# --------------------------------------------------------------------------
# Leitura
# --------------------------------------------------------------------------
def _carregar(uid):
    st = {'uid': uid, 'versoes': {}, 'pacote': {}, 'sujo': False, 'desligado': False}
    if time.monotonic() < _fora_ate[0]:
        st['desligado'] = True
        return st
    chaves = [_chave_area(a) for a in AREAS] + [_chave_pessoa(uid), _chave_pacote(uid)]
    inicio = time.monotonic()
    try:
        achado = _cache().get_many(chaves)
    except Exception as exc:  # noqa: BLE001 — cache fora: calcula como antes
        logger.warning('Cache por página indisponível: %s', exc)
        achado = None
    if time.monotonic() - inicio > LENTO:
        _fora_ate[0] = time.monotonic() + PAUSA_SE_LENTO
        logger.warning('Cache por página lento (%.1f s): desligado por %s s neste processo.',
                       time.monotonic() - inicio, PAUSA_SE_LENTO)
        st['desligado'] = True
        return st
    if achado is None:
        st['desligado'] = True
        return st
    for a in AREAS:
        st['versoes'][a] = str(achado.get(_chave_area(a)) or '0')
    st['versoes']['pessoa'] = str(achado.get(_chave_pessoa(uid)) or '0')
    pacote = achado.get(_chave_pacote(uid))
    if isinstance(pacote, dict):
        st['pacote'] = pacote
    return st


def _estado(user):
    """O pacote desta requisição, se ``user`` é o dono dela; senão None (calcula direto)."""
    d = _memo()
    if d is None or 'cpp:request' not in d or d.get('cpp:desligado'):
        return None
    if _dono(d) != user.pk:
        return None
    st = d.get('cpp')
    if st is None:
        st = _carregar(user.pk)
        quando = getattr(user, 'updated_at', None)
        st['carimbo'] = f'{st["versoes"].get("pessoa", "0")}:{quando.timestamp() if quando else ""}'
        d['cpp'] = st
    if st['desligado'] or st['uid'] != user.pk:
        return None
    return st


def guardado(user, nome, calcular, areas=('acessos',), segundos=SEGUNDOS, extra='', reserva=None):
    """``calcular()`` guardado por pessoa, válido enquanto as versões de ``areas`` não mudarem.

    - ``segundos`` pode ser função do valor (ex.: menos tempo quando há pendência);
    - ``extra`` entra na ficha (ex.: o dia, para o que vira à meia-noite);
    - ``reserva``: o que fazer quando o cache não vale para esta chamada (fora de
      requisição, outra pessoa, Redis fora). Sem ela, calcula direto.
    """
    if not (user is not None and getattr(user, 'is_authenticated', False) and getattr(user, 'pk', None)):
        return calcular()
    st = _estado(user)
    if st is None:
        return (reserva or calcular)()
    ficha = '|'.join([st['versoes'].get(a, '0') for a in areas] + [st['carimbo'], str(extra)])
    item = st['pacote'].get(nome)
    agora = time.time()
    if isinstance(item, tuple) and len(item) == 3 and item[0] == ficha and item[1] > agora:
        return item[2]
    valor = calcular()
    if st['desligado']:                      # algo mudou durante o cálculo: não guarda
        return valor
    vida = segundos(valor) if callable(segundos) else segundos
    if vida and _simples(valor):
        st['pacote'][nome] = (ficha, agora + vida, valor)
        st['sujo'] = True
    return valor


# --------------------------------------------------------------------------
# Invalidação
# --------------------------------------------------------------------------
def _gravar(chaves):
    if not chaves:
        return
    try:
        _cache().set_many({c: _nova_versao() for c in chaves}, VIDA_VERSAO)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Cache por página: não subiu a versão de %s: %s', sorted(chaves), exc)


def subir(area=None, user_id=None):
    """A área (para todos) ou a pessoa (todas as entradas dela) mudou: o cache cai.

    Numa requisição: grava no fim dela (depois do commit) e a requisição para de
    usar o pacote se a mudança a atinge. Fora: grava agora e de novo após o commit.
    """
    if user_id is None and area is None:
        return
    chave = _chave_pessoa(user_id) if user_id is not None else _chave_area(area)
    d = _memo()
    if d is not None and 'cpp:request' in d:
        d.setdefault('cpp:subir', set()).add(chave)
        if user_id is None or user_id == _dono(d):
            d['cpp:desligado'] = True
            st = d.get('cpp')
            if st is not None:
                st['desligado'] = True
        return
    _gravar({chave})
    try:
        if transaction.get_connection().in_atomic_block:
            transaction.on_commit(lambda: _gravar({chave}))
    except Exception:  # noqa: BLE001
        pass


def subir_pessoa(user_id):
    if user_id:
        subir(user_id=user_id)


def ao_fim_da_requisicao(d):
    """Chamado pelo MemoDaRequisicaoMiddleware no fim de toda requisição."""
    _gravar(d.get('cpp:subir'))
    st = d.get('cpp')
    if not st or not st.get('sujo') or st.get('desligado') or d.get('cpp:desligado'):
        return
    agora = time.time()
    pacote = {k: v for k, v in st['pacote'].items() if isinstance(v, tuple) and len(v) == 3 and v[1] > agora}
    try:
        _cache().set(_chave_pacote(st['uid']), pacote, VIDA_PACOTE)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Cache por página: pacote não gravado: %s', exc)


# --------------------------------------------------------------------------
# Quem sobe qual versão (sinais)
# --------------------------------------------------------------------------
# A área 'acessos' (menu, módulos liberados, grupos) sobe pelo core.desempenho
# (_mudou_acesso), que já decide o que é cadastro de acesso. Aqui ficam as outras.
# Modelo com ``user_id``/``colaborador_id``/``usuario_id`` sobe só a versão daquela pessoa; sem, a área inteira.
_MODELOS = {
    # Popups e o que os checkers (fail-open) consultam
    'communications.communication': ('popups',),
    'communications.communicationread': ('popups',),
    'documentos.document': ('popups',),
    'documentos.documentsignature': ('popups',),
    'feedback.climatesurveyparticipation': ('popups',),
    'feedback.climatesurveyexemption': ('popups',),
    'rotina_adm.contagemlvut': ('popups',),
    'acess.solicitacao': ('popups',),
    # Trilhas (bloqueio e o checker da trilha 5)
    'knowledge_trails.knowledgetrail': ('trilhas', 'popups'),
    'knowledge_trails.trailprogress': ('trilhas', 'popups'),
    'knowledge_trails.certificate': ('trilhas', 'popups'),
    'knowledge_trails.trailsignature': ('trilhas', 'popups'),
    # Ponto: a configuração e a batida pelo portal (o resto vem do Tangerino)
    'tangerino.configuracaotangerino': ('ponto',),
    'tangerino.registropontoportal': ('ponto',),
}
_APPS = {'portal_popups': ('popups',), 'cursos': ('cursos',)}
# Valem para todo mundo mesmo que tenham um campo de pessoa (a transferência é de uma
# pessoa, mas o popup é de quem trata chamados; o curso é de todos os cobrados).
_SEMPRE_DA_AREA = {'acess.solicitacao', 'rotina_adm.contagemlvut', 'documentos.document',
                   'communications.communication', 'knowledge_trails.knowledgetrail',
                   'tangerino.configuracaotangerino', 'cursos.configuracaocursos', 'cursos.curso',
                   'portal_popups.portalpopup'}
_FORA = {'cursos.cobrancawhatsapp', 'cursos.grupowhatsapploja'}
_CAMPOS_PESSOA = ('user_id', 'colaborador_id', 'usuario_id')
# Gravação do User que não muda nada do que fica guardado.
_CAMPOS_NEUTROS = {'last_login'}


def _areas_de(meta):
    rotulo = meta.label_lower
    if rotulo in _FORA:
        return ()
    return _MODELOS.get(rotulo) or _APPS.get(meta.app_label) or ()


def _ao_gravar(sender, instance=None, **kwargs):
    meta = getattr(sender, '_meta', None)
    if meta is None:
        return
    if meta.label_lower == 'users.user':
        campos = kwargs.get('update_fields')
        if instance is not None and not (campos and set(campos) <= _CAMPOS_NEUTROS):
            subir_pessoa(instance.pk)
        return
    areas = _areas_de(meta)
    if not areas:
        return
    uid = None
    if meta.label_lower not in _SEMPRE_DA_AREA:
        uid = next((getattr(instance, c, None) for c in _CAMPOS_PESSOA if getattr(instance, c, None)), None)
    if uid:
        subir_pessoa(uid)
    else:
        for area in areas:
            subir(area=area)


def _ao_mudar_m2m(sender, instance=None, action=None, **kwargs):
    if not action or not action.startswith('post_'):
        return
    meta = getattr(sender, '_meta', None)
    dono = getattr(meta, 'auto_created', None) if meta else None
    if dono:
        meta = dono._meta
    if meta is None:
        return
    for area in _areas_de(meta):
        subir(area=area)


def ligar_sinais():
    from django.db.models.signals import m2m_changed, post_delete, post_save
    post_save.connect(_ao_gravar, dispatch_uid='rc_cpp_save')
    post_delete.connect(_ao_gravar, dispatch_uid='rc_cpp_delete')
    m2m_changed.connect(_ao_mudar_m2m, dispatch_uid='rc_cpp_m2m')
