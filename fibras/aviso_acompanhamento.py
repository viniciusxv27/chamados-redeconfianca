"""Aviso no WhatsApp do acompanhamento das canceladas e pendentes (/fibras/acompanhamento/).

Pedido de 21/12/2026: "Sempre que entrar ou mudar status deve mandar mensagem informando, grupo:
120363408977177102".

* **O que sai**: venda que entrou no acompanhamento (mês anterior ou atual) e venda acompanhada cujo status mudou.
  ``AcompanhamentoFibra.status_avisado`` guarda o último status avisado; a rodada compara com o status de hoje.
* **Quando**: no fim de cada cruzamento do acompanhamento (tela, 6h15) e logo depois de toda mudança de status
  (à mão, "seguir a Esteira", cruzamento com a Esteira e sincronização da Base de Vendas) — numa thread, depois do
  commit, sem segurar quem mudou.
* **Uma vez só**: as linhas são travadas (``select_for_update(skip_locked)``) enquanto a mensagem sai; outro servidor
  no mesmo banco pula. Envio que falha não marca: vai na próxima rodada.
* **Sem enxurrada**: o que já estava no acompanhamento quando o aviso nasceu foi marcado como avisado (migração 0012).
* Canal: Evolution (``core.evolution.enviar_texto``), que já bloqueia processo de teste. Nos testes a rodada só roda
  com ``RC_TESTE_AVISO_FIBRAS=1``.
"""
import logging
import os
import threading

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections, transaction
from django.db.models import Count, F, OuterRef, Subquery
from django.utils import timezone

logger = logging.getLogger(__name__)

GRUPO_PADRAO = '120363408977177102'
POR_MENSAGEM = 20                      # vendas por mensagem (várias numa rodada vão em partes)
TRAVA = 'fibras:aviso_acompanhamento:rodando'
DE_NOVO = 'fibras:aviso_acompanhamento:de_novo'


def grupo():
    gid = (getattr(settings, 'FIBRAS_GRUPO_ACOMPANHAMENTO', '') or GRUPO_PADRAO).strip()
    return gid if '@' in gid else f'{gid}@g.us'


def ligado():
    from core.utils import processo_de_teste
    return not processo_de_teste() or os.environ.get('RC_TESTE_AVISO_FIBRAS') == '1'


def marcar_existentes_como_avisadas():
    """Marca como avisado o que ainda não foi (com o status de hoje), sem mandar nada."""
    from .models import AcompanhamentoFibra as A, Fibra
    return A.objects.filter(status_avisado='').update(
        status_avisado=Subquery(Fibra.objects.filter(pk=OuterRef('fibra_id')).values('status')[:1]),
        avisado_em=timezone.now())


def _contatos(n):
    if not n:
        return 'Sem contato de recuperação ainda'
    return f'{n} contato{"s" if n > 1 else ""} de recuperação'


def _bloco(a, contatos, rotulos, base):
    f = a.fibra
    atual = rotulos.get(f.status, f.status or '—')
    if a.avisado_em is None:
        linha = f'🆕 *Entrou no acompanhamento* · {atual}'
        if a.status_entrada and a.status_entrada != f.status:
            linha += f' (no fim do mês estava {rotulos.get(a.status_entrada, a.status_entrada)})'
    else:
        linha = f'🔄 *Mudou o status:* {rotulos.get(a.status_avisado, a.status_avisado)} → {atual}'
    partes = [linha, f'Venda {f.numero_da_venda} · {f.cliente or "cliente sem nome"}',
              ' · '.join(x for x in (f.pdv, f'Vendedor: {f.vendedor}' if f.vendedor else '') if x)]
    if f.data_da_venda:
        partes.append(f'Vendida em {f.data_da_venda:%d/%m/%Y}')
    partes.append(_contatos(contatos.get(a.pk, 0)))
    partes.append(f'{base}/fibras/acompanhamento/?q={f.numero_da_venda}&mes=ambos')
    return '\n'.join(p for p in partes if p)


def _mensagem(blocos, parte, partes, total):
    topo = '*Fibras · Canceladas e pendentes*'
    if total > 1:
        topo += f' — {total} vendas' + (f' (parte {parte}/{partes})' if partes > 1 else '')
    return topo + '\n\n' + '\n\n'.join(blocos)


def rodada(hoje=None):
    """Manda o que entrou e o que mudou desde a última rodada. Devolve quantas vendas foram avisadas."""
    if not ligado():
        return None
    from core.evolution import enviar_texto

    from . import acompanhamento as ac
    from .models import AcompanhamentoFibra as A, ContatoRecuperacao, Fibra

    anterior, _atual = ac.meses(hoje)
    rotulos = dict(Fibra.STATUS_CHOICES)
    base = (getattr(settings, 'BASE_URL', '') or '').rstrip('/')
    avisadas = 0
    with transaction.atomic():
        pendentes = list(A.objects.select_for_update(skip_locked=True, of=('self',))
                         .filter(mes__gte=anterior).exclude(status_avisado=F('fibra__status'))
                         .select_related('fibra').order_by('fibra__data_da_venda', 'fibra_id'))
        if not pendentes:
            return 0
        contatos = dict(ContatoRecuperacao.objects.filter(acompanhamento_id__in=[a.pk for a in pendentes])
                        .values('acompanhamento_id').annotate(n=Count('id')).values_list('acompanhamento_id', 'n'))
        lotes = [pendentes[i:i + POR_MENSAGEM] for i in range(0, len(pendentes), POR_MENSAGEM)]
        for n, lote in enumerate(lotes, 1):
            texto = _mensagem([_bloco(a, contatos, rotulos, base) for a in lote], n, len(lotes), len(pendentes))
            ok, detalhe = enviar_texto(grupo(), texto)
            if not ok:
                logger.warning('Fibras: aviso do acompanhamento não saiu (%s); vai na próxima rodada', detalhe[:200])
                break
            agora = timezone.now()
            for a in lote:
                a.status_avisado, a.avisado_em = a.fibra.status, agora
            A.objects.bulk_update(lote, ['status_avisado', 'avisado_em'])
            avisadas += len(lote)
    return avisadas


def _rodar():
    """Cruza o acompanhamento (põe quem entrou) e avisa. Uma por vez por cache; quem chega durante pede outra volta."""
    from . import acompanhamento as ac
    if not cache.add(TRAVA, 1, 300):
        cache.set(DE_NOVO, 1, 300)
        return
    try:
        for _ in range(3):
            cache.delete(DE_NOVO)
            ac.sincronizar()                 # termina com a rodada de avisos
            if not cache.get(DE_NOVO):
                break
    except Exception:  # noqa: BLE001 — aviso nunca derruba quem mudou o status
        logger.exception('Fibras: rodada do aviso do acompanhamento falhou')
    finally:
        cache.delete(TRAVA)


def _na_thread():
    try:
        _rodar()
    finally:
        close_old_connections()


def depois_de_mudar():
    """Chamado por quem muda status: roda a rodada depois do commit, numa thread (no teste, na hora)."""
    if not ligado():
        return
    from core.utils import processo_de_teste
    if processo_de_teste():
        transaction.on_commit(_rodar)
    else:
        transaction.on_commit(lambda: threading.Thread(target=_na_thread, name='fibras-aviso', daemon=False).start())
