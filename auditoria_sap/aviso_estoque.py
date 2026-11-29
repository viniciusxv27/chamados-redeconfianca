"""Aviso no WhatsApp a cada carga nova do estoque (/sap/estoque/).

Pedido (28/11/2026): "toda vez que o estoque subir no banco, mande uma
mensagem no grupo 'Quem lidera resolve' pela Evolution conectada".

A carga chega no MySQL do SAP pela automação da loja (7–8 vezes por dia): a
MB52 e a IQ09 com o mesmo carimbo ``AAAAMMDD_HHMMSS``. Não há gatilho do lado do
SAP, então o portal pergunta:

1. **Nunca segura o usuário.** O middleware da leitura do SAP chama
   ``disparar_se_preciso``; cada processo olha no máximo a cada 2 min e a
   conferência roda numa thread.
2. **Uma mensagem por carga.** ``AvisoCargaEstoque.carga`` é único: quem grava
   a linha manda, os outros workers e servidores desistem.
3. **Espera a carga terminar.** Só avisa quando a IQ09 da mesma carga já chegou
   e a carga tem ``ESPERA`` de idade (a tela lê a MB52 e a IQ09 juntas; antes
   disso ela ainda mostraria a anterior). Sem a IQ09, avisa depois de
   ``ESPERA_SEM_IQ09``.
4. **Ao ligar, não avisa o passado.** Sem nenhuma linha gravada, a carga que já
   está no banco vira o ponto de partida, sem mensagem.

Falha de envio (instância caída, rede) é tentada de novo até ``MAX_TENTATIVAS``
vezes, uma a cada ``ESPERA_ENTRE_TENTATIVAS``, enquanto for a última carga.
"""
import logging
import re
import threading
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import F, Q
from django.utils import timezone

logger = logging.getLogger(__name__)

GRUPO_PADRAO = '5527997784149-1559515095@g.us'     # "Quem lidera, resolve."
ESPERA = timedelta(minutes=5)
ESPERA_SEM_IQ09 = timedelta(minutes=30)
MAX_TENTATIVAS = 3
ESPERA_ENTRE_TENTATIVAS = timedelta(minutes=5)
INTERVALO_CHECAGEM = 120                           # segundos, por processo

_ultima_checagem = None
_trava_local = threading.Lock()


def grupo():
    """JID do grupo (``SAP_AVISO_ESTOQUE_GRUPO`` no .env troca; vazio desliga)."""
    valor = getattr(settings, 'SAP_AVISO_ESTOQUE_GRUPO', None)
    valor = GRUPO_PADRAO if valor is None else str(valor).strip()
    if valor and '@' not in valor:
        valor += '@g.us'
    return valor


def carimbo(execucao):
    """'mb52_20261128_163615' → '20261128_163615' ('' quando não tem)."""
    m = re.search(r'(\d{8}_\d{6})', execucao or '')
    return m.group(1) if m else ''


def texto_da_mensagem(quando):
    base = (getattr(settings, 'BASE_URL', '') or '').rstrip('/')
    momento = timezone.localtime(quando).strftime('%d/%m às %H:%M') if quando else 'agora'
    linhas = [f'📦 *Estoque atualizado no portal* — carga do SAP de {momento}.']
    if base:
        linhas += ['', f'Confira em: {base}/sap/estoque/']
    return '\n'.join(linhas)


def _mandar(aviso):
    from core import evolution            # pelo módulo: o dublê dos testes troca core.evolution.enviar_texto

    try:
        ok, detalhe = evolution.enviar_texto(aviso.grupo, aviso.texto, timeout=20)
    except Exception as exc:              # noqa: BLE001 — enviar_texto não levanta, mas nunca derruba
        ok, detalhe = False, f'Erro inesperado: {exc}'
    type(aviso).objects.filter(pk=aviso.pk).update(enviado=bool(ok), detalhe=str(detalhe or '')[:255])
    aviso.enviado, aviso.detalhe = bool(ok), str(detalhe or '')[:255]
    if ok:
        logger.info('Aviso de estoque atualizado (carga %s) enviado ao grupo.', aviso.carga)
    else:
        logger.warning('Aviso de estoque atualizado (carga %s) não saiu: %s', aviso.carga, detalhe)
    return aviso


def verificar(agora=None):
    """Uma conferência: manda o aviso da carga nova, se for a hora. Devolve o aviso mandado (ou None)."""
    from . import estoque
    from .models import AvisoCargaEstoque

    agora = agora or timezone.now()
    destino = grupo()
    if not destino:
        return None
    iq09, mb52 = estoque.ultimas_cargas()
    carga = carimbo(mb52)
    if not carga:
        return None
    quando = estoque._data_da_carga(mb52)

    existente = AvisoCargaEstoque.objects.filter(carga=carga).first()
    if existente is not None:
        return _tentar_de_novo(existente, agora)

    if not AvisoCargaEstoque.objects.exists():     # primeira vez: a carga que já está lá é o ponto de partida
        try:
            with transaction.atomic():
                AvisoCargaEstoque.objects.create(carga=carga, quando_carga=quando, grupo=destino,
                                                 detalhe='Já estava no banco quando o aviso foi ligado.')
        except IntegrityError:
            pass
        return None

    if quando is not None:
        idade = agora - quando
        if idade < ESPERA or (carimbo(iq09) != carga and idade < ESPERA_SEM_IQ09):
            return None
    try:
        with transaction.atomic():
            aviso = AvisoCargaEstoque.objects.create(
                carga=carga, quando_carga=quando, grupo=destino, texto=texto_da_mensagem(quando),
                tentativas=1, tentado_em=agora)
    except IntegrityError:                         # outro worker/servidor já pegou esta carga
        return None
    return _mandar(aviso)


def _tentar_de_novo(aviso, agora):
    if aviso.enviado is not False or not aviso.texto or aviso.tentativas >= MAX_TENTATIVAS:
        return None
    limite = agora - ESPERA_ENTRE_TENTATIVAS
    pegou = (type(aviso).objects
             .filter(pk=aviso.pk, enviado=False, tentativas__lt=MAX_TENTATIVAS)
             .filter(Q(tentado_em__lt=limite) | Q(tentado_em__isnull=True))
             .update(tentativas=F('tentativas') + 1, tentado_em=agora, enviado=None, detalhe=''))
    if not pegou:
        return None
    aviso.refresh_from_db()
    return _mandar(aviso)


def _em_segundo_plano():
    from .mysql import SapIndisponivel
    try:
        verificar()
    except SapIndisponivel as exc:
        logger.info('Aviso de estoque: SAP fora do ar (%s).', exc)
    except Exception as exc:                       # noqa: BLE001 — nunca derruba a thread
        logger.exception('Aviso de estoque quebrou: %s', exc)
    finally:
        close_old_connections()


def disparar_se_preciso():
    """Chamado pelo middleware. True se ESTA chamada abriu a conferência (numa thread)."""
    global _ultima_checagem

    agora = timezone.now()
    with _trava_local:
        if _ultima_checagem is not None and (agora - _ultima_checagem).total_seconds() < INTERVALO_CHECAGEM:
            return False
        _ultima_checagem = agora
    try:
        from core.utils import processo_de_teste
        if processo_de_teste() or not grupo():
            return False
        threading.Thread(target=_em_segundo_plano, name='sap-aviso-estoque', daemon=True).start()
        return True
    except Exception as exc:                       # noqa: BLE001 — jamais quebra a página
        logger.warning('Aviso de estoque ignorado por erro: %s', exc)
        return False
