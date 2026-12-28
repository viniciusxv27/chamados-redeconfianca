"""Carregamento das telas mais rápido (01/12/2026).

Cada consulta ao banco de produção é uma ida e volta pela rede (~25-30 ms), e o
menu lateral perguntava a ~25 módulos "esta pessoa vê o item?" em toda página:
uns 70 SELECTs antes de a tela começar. Aqui ficam as três ferramentas que
cortam isso sem mudar regra nenhuma:

- ``memo_da_requisicao``: o mesmo cálculo feito por vários pedaços da mesma
  página (middleware, menu e a view) vai ao banco uma vez só. Vale só durante a
  requisição; fora dela (thread, comando) calcula sempre.
- ``menu_por_usuario``: o resultado de um context processor de menu fica 60 s
  por pessoa no cache por página (core/cache_por_pagina.py, Redis compartilhado
  desde 09/12/2026). Mudança de acesso sobe a versão da área 'acessos' e o menu
  é recalculado na próxima página, em qualquer worker. As telas continuam
  conferindo o acesso de verdade a cada abertura.
- ``CompressaoMiddleware``: HTML/JSON saem compactados (gzip). O portal sai do
  gunicorn direto, sem proxy compactando: ~300 KB por página viram ~60 KB.
"""
import contextvars
import logging
import re
from decimal import Decimal
from importlib import import_module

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
        d = {'cpp:request': request}           # o dono do cache por página (core/cache_por_pagina.py)
        token = _memo.set(d)
        try:
            return self.get_response(request)
        finally:
            try:
                from core.cache_por_pagina import ao_fim_da_requisicao
                ao_fim_da_requisicao(d)        # versões que subiram e o pacote recalculado
            except Exception:  # noqa: BLE001 — nunca derruba a resposta
                logger.warning('Cache por página: fim da requisição falhou', exc_info=True)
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


def menu_por_usuario(caminho, segundos=MENU_SEGUNDOS, areas=('acessos',)):
    """Embrulha o context processor ``caminho`` ('app.modulo.funcao') com o cache por pessoa.

    Fica no pacote da pessoa (core/cache_por_pagina.py) enquanto a versão de ``areas``
    não mudar. Só dado simples é guardado; o resto é calculado em toda página.
    """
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
        from core.cache_por_pagina import guardado
        return guardado(user, f'menu:{caminho}', lambda: _funcao()(request), areas=areas, segundos=segundos)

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
    # 09/12/2026: módulos do menu que tinham cadastro de acesso fora da lista (só o
    # modelo de acesso conta; m2m destes apps não apaga o menu de ninguém).
    'limpeza', 'folhaponto', 'auditoria_sap', 'drive', 'renova', 'apresentacoes', 'advertencias', 'reunioes',
    'maps', 'evidencias',
}
# Nestes, qualquer m2m (quem está em qual grupo/setor) também conta.
APPS_M2M = {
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
_EXTRAS = {'users.sector', 'cursos.atribuicaocurso', 'cursos.comprovante', 'rotina.rotinagerencial',
           'rotina.atividaderotina', 'projects.supportcategory'}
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
    acao = kwargs.get('action')
    if acao is not None:
        # m2m: quem está em qual grupo/setor (o "sender" é a tabela do meio).
        if not acao.startswith('post_'):
            return
        dono = getattr(meta, 'auto_created', None)
        if not (meta.app_label in APPS_M2M or (dono and _e_de_acesso(dono._meta))):
            return
    elif not _e_de_acesso(meta):
        return
    _geracao[0] += 1
    from core.cache_por_pagina import subir
    subir(area='acessos')


def ligar_sinais():
    from django.db.models.signals import m2m_changed, post_delete, post_save
    post_save.connect(_mudou_acesso, dispatch_uid='rc_menu_geracao_save')
    post_delete.connect(_mudou_acesso, dispatch_uid='rc_menu_geracao_delete')
    m2m_changed.connect(_mudou_acesso, dispatch_uid='rc_menu_geracao_m2m')
    from core.cache_por_pagina import ligar_sinais as ligar_cache_por_pagina
    ligar_cache_por_pagina()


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
