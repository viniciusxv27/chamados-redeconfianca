"""Carregamento das telas mais rápido (01/12/2026).

Cada consulta ao banco de produção é uma ida e volta pela rede (~25-30 ms), e o
menu lateral perguntava a ~25 módulos "esta pessoa vê o item?" em toda página:
uns 70 SELECTs antes de a tela começar. Aqui ficam as três ferramentas que
cortam isso sem mudar regra nenhuma:

- ``memo_da_requisicao``: o mesmo cálculo feito por vários pedaços da mesma
  página (middleware, menu e a view) vai ao banco uma vez só. Vale só durante a
  requisição; fora dela (thread, comando) calcula sempre.
- ``menu_por_usuario``: o resultado de um context processor de menu fica 60 s
  por pessoa na memória do processo. Mudança de acesso feita neste processo
  apaga na hora (sinais abaixo); nos outros workers aparece em até 60 s. As
  telas continuam conferindo o acesso de verdade a cada abertura.
- ``CompressaoMiddleware``: HTML/JSON saem compactados (gzip). O portal sai do
  gunicorn direto, sem proxy compactando: ~300 KB por página viram ~60 KB.
"""
import contextvars
import logging
import re
from decimal import Decimal
from importlib import import_module

from django.core.cache import caches
from django.middleware.gzip import GZipMiddleware

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Memo da requisição
# --------------------------------------------------------------------------
_memo = contextvars.ContextVar('rc_memo_da_requisicao', default=None)


class MemoDaRequisicaoMiddleware:
    """Abre (e fecha) o memo de cada requisição. Fica no topo do MIDDLEWARE."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _memo.set({})
        try:
            return self.get_response(request)
        finally:
            _memo.reset(token)


def memo_da_requisicao(chave, calcular):
    d = _memo.get()
    if d is None:
        return calcular()
    if chave not in d:
        d[chave] = calcular()
    return d[chave]


def esquecer_da_requisicao(chave):
    d = _memo.get()
    if d is not None:
        d.pop(chave, None)


# --------------------------------------------------------------------------
# Menu guardado por pessoa
# --------------------------------------------------------------------------
MENU_SEGUNDOS = 60
_geracao = [0]


def _simples(valor, fundo=0):
    """Só guarda o que é dado puro: um objeto do banco guardado ficaria velho em silêncio."""
    if fundo > 4:
        return False
    if valor is None or isinstance(valor, (bool, int, float, str, Decimal)):
        return True
    if isinstance(valor, (list, tuple)):
        return all(_simples(v, fundo + 1) for v in valor)
    if isinstance(valor, dict):
        return all(isinstance(k, str) and _simples(v, fundo + 1) for k, v in valor.items())
    return False


def menu_por_usuario(caminho, segundos=MENU_SEGUNDOS):
    """Embrulha o context processor ``caminho`` ('app.modulo.funcao') com o cache por pessoa."""
    modulo, nome = caminho.rsplit('.', 1)
    original = {}

    def _funcao():
        if 'f' not in original:
            original['f'] = getattr(import_module(modulo), nome)
        return original['f']

    def processador(request):
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated):
            return _funcao()(request)
        quando = getattr(user, 'updated_at', None)
        chave = f'menu:{caminho}:{user.pk}:{quando.timestamp() if quando else ""}:{_geracao[0]}'
        try:
            guardado = caches['local'].get(chave)
        except Exception:  # noqa: BLE001
            guardado = None
        if guardado is not None:
            return guardado
        resultado = _funcao()(request)
        if isinstance(resultado, dict) and _simples(resultado):
            try:
                caches['local'].set(chave, resultado, segundos)
            except Exception:  # noqa: BLE001
                pass
        return resultado

    processador.__name__ = nome
    processador.__qualname__ = f'menu_por_usuario({caminho})'
    return processador


# Apps cujo cadastro decide quem vê o quê no menu. Qualquer gravação nelas (neste
# processo) troca a geração e o menu é recalculado na próxima página.
APPS_DE_ACESSO = {
    'users', 'auth', 'communications', 'impulso', 'cartoes', 'financeiro', 'acess', 'orcamentos',
    'solicitacoes_dp', 'vendas', 'fibras', 'acompanhamento_fibras', 'contagem_caixa', 'cursos', 'curriculos',
    'rotina', 'rotina_adm', 'contas_pagar', 'auditoria_d1', 'quadro_hc', 'gestao_metas', 'uniformes',
    'feedback', 'assets', 'contestacao', 'cameras', 'carreira', 'tangerino', 'projects',
}


# Só o cadastro de acesso/configuração apaga o menu: venda, chamado, mensagem etc.
# gravam o tempo todo e zerariam o cache de todo mundo a cada clique. O nome do
# modelo decide (AcessoX, ConfiguracaoX, GestorX, ResponsavelDP, UserModuleAccess…);
# os de fora do padrão que também mexem no menu vão na lista de extras.
_PADRAO_ACESSO = re.compile(r'acess|access|permiss|config|gestor|liberac|responsav|manager|settings|group|grupo|membro|agent',
                            re.I)
_EXTRAS = {'users.sector', 'cursos.atribuicaocurso', 'cursos.comprovante', 'rotina.rotinagerencial'}
_modelos_de_acesso = None


def _e_de_acesso(meta):
    global _modelos_de_acesso
    if _modelos_de_acesso is None:
        from django.apps import apps
        _modelos_de_acesso = {
            m._meta.label_lower for m in apps.get_models()
            if m._meta.app_label in APPS_DE_ACESSO and _PADRAO_ACESSO.search(m.__name__)
            and not m.__name__.startswith(('Log', 'Historico'))
        } | _EXTRAS
    return meta.label_lower in _modelos_de_acesso


def _mudou_acesso(sender, **kwargs):
    meta = getattr(sender, '_meta', None)
    if meta is None or meta.app_label not in APPS_DE_ACESSO:
        return
    # m2m: quem está em qual grupo/setor (o "sender" é a tabela do meio).
    if kwargs.get('action') is not None or _e_de_acesso(meta):
        _geracao[0] += 1


def ligar_sinais():
    from django.db.models.signals import m2m_changed, post_delete, post_save
    post_save.connect(_mudou_acesso, dispatch_uid='rc_menu_geracao_save')
    post_delete.connect(_mudou_acesso, dispatch_uid='rc_menu_geracao_delete')
    m2m_changed.connect(_mudou_acesso, dispatch_uid='rc_menu_geracao_m2m')


# --------------------------------------------------------------------------
# Compressão
# --------------------------------------------------------------------------
_COMPACTAVEIS = ('text/', 'application/json', 'application/javascript', 'application/xml', 'image/svg+xml',
                 'application/x-ndjson')


class CompressaoMiddleware(GZipMiddleware):
    """gzip do Django (com o embaralhamento contra BREACH), só onde vale a pena.

    Fica de fora: o que é transmitido aos pedaços (assistente, vídeo por partes,
    download do Drive, estáticos do WhiteNoise) e o que já é comprimido
    (planilha, PDF, zip, imagem).
    """

    def process_response(self, request, response):
        if response.streaming or response.status_code == 206 or response.has_header('Content-Range'):
            return response
        tipo = (response.get('Content-Type') or '').lower()
        if not tipo.startswith(_COMPACTAVEIS) or 'event-stream' in tipo:
            return response
        return super().process_response(request, response)
