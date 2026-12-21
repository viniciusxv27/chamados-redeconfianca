"""Resumo diário no WhatsApp do acompanhamento das canceladas e pendentes (/fibras/acompanhamento/).

Pedidos de 21/12/2026: primeiro "Sempre que entrar ou mudar status deve mandar mensagem informando, grupo:
120363408977177102"; no mesmo dia, "Pare as mensagens, mande somente 1 resumo diario".

* **Uma mensagem por dia**, às 8h (``core.agendador_diario``, que garante uma execução por dia mesmo com vários
  servidores no mesmo banco), no grupo "Gestão de Fibra". Nada sai na hora em que o status muda.
* **O que vai**: o que entrou no acompanhamento (mês anterior ou atual) e o que mudou de status desde o último resumo
  (``AcompanhamentoFibra.status_avisado`` guarda o último status já contado), e o panorama de hoje: por status, sem
  contato de recuperação e por loja, com o link do acompanhamento. Sem novidade, sai só o panorama.
* **Uma vez só**: as linhas são travadas (``select_for_update(skip_locked)``) enquanto a mensagem sai e só são marcadas
  quando a Evolution aceita; envio que falha levanta erro (o agendador registra) e entra no resumo seguinte.
* **Sem enxurrada**: o que já estava no acompanhamento quando o aviso nasceu foi marcado como avisado (migração 0012).
* Canal: Evolution (``core.evolution.enviar_texto``), que já bloqueia processo de teste. Nos testes só roda com
  ``RC_TESTE_AVISO_FIBRAS=1``.
"""
import logging
import os
from collections import Counter

from django.conf import settings
from django.db import transaction
from django.db.models import F, OuterRef, Subquery
from django.utils import timezone

logger = logging.getLogger(__name__)

GRUPO_PADRAO = '120363408977177102'
LISTA_MAX = 25            # vendas listadas em "entraram" e em "mudaram" (o resto vira "e mais N")
LOJAS_MAX = 12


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


def _venda(f):
    partes = [f'{f.numero_da_venda}', f.cliente or 'cliente sem nome', f.pdv or '']
    return ' · '.join(p for p in partes if p)


def _lista(linhas, vazio):
    if not linhas:
        return [vazio]
    saida = [f'• {x}' for x in linhas[:LISTA_MAX]]
    if len(linhas) > LISTA_MAX:
        saida.append(f'… e mais {len(linhas) - LISTA_MAX} (veja no portal)')
    return saida


def _panorama(hoje, rotulos):
    from . import acompanhamento as ac
    cabecas = list(ac.acompanhadas(hoje).select_related('fibra'))
    com_contato = ac.cabecas_com_contato([a.pk for a in cabecas])
    por_status = Counter(a.fibra.status for a in cabecas)
    lojas = {}
    for a in cabecas:
        loja = lojas.setdefault(a.fibra.pdv or 'Sem loja', [0, 0])
        loja[0] += 1
        if a.pk not in com_contato:
            loja[1] += 1
    sem = len(cabecas) - len(com_contato)
    linhas = [f'📊 *Panorama de hoje* (mês anterior + atual): *{len(cabecas)}* venda{"s" if len(cabecas) != 1 else ""}']
    for status, n in sorted(por_status.items(), key=lambda x: (-x[1], rotulos.get(x[0], x[0]))):
        linhas.append(f'• {rotulos.get(status, status or "—")}: {n}')
    linhas.append(f'• *Sem contato de recuperação: {sem}*')
    if lojas:
        linhas += ['', '🏬 *Por loja* (total · sem contato)']
        ordem = sorted(lojas.items(), key=lambda x: (-x[1][1], -x[1][0], x[0]))
        linhas += [f'• {loja}: {n} · {s}' for loja, (n, s) in ordem[:LOJAS_MAX]]
        if len(ordem) > LOJAS_MAX:
            linhas.append(f'… e mais {len(ordem) - LOJAS_MAX} loja(s)')
    return linhas, {'total': len(cabecas), 'sem_contato': sem}


def resumo_diario(hoje=None):
    """Cruza o acompanhamento e manda o resumo do dia no grupo. Devolve as contas (ou None se desligado)."""
    if not ligado():
        return None
    from core.evolution import enviar_texto

    from . import acompanhamento as ac
    from .models import AcompanhamentoFibra as A, Fibra

    hoje = hoje or timezone.localdate()
    ac.sincronizar(hoje)                 # põe quem entrou e refaz as cadeias antes de contar
    anterior, _atual = ac.meses(hoje)
    rotulos = dict(Fibra.STATUS_CHOICES)
    base = (getattr(settings, 'BASE_URL', '') or '').rstrip('/')
    with transaction.atomic():
        pendentes = list(A.objects.select_for_update(skip_locked=True, of=('self',))
                         .filter(mes__gte=anterior).exclude(status_avisado=F('fibra__status'))
                         .select_related('fibra').order_by('fibra__pdv', 'fibra__data_da_venda', 'fibra_id'))
        entraram = [a for a in pendentes if a.avisado_em is None]
        mudaram = [a for a in pendentes if a.avisado_em is not None]
        panorama, contas = _panorama(hoje, rotulos)
        linhas = [f'*Fibras · Canceladas e pendentes — Resumo de {hoje:%d/%m/%Y}*', '',
                  f'🆕 *Entraram no acompanhamento: {len(entraram)}*']
        linhas += _lista([f'{_venda(a.fibra)} — {rotulos.get(a.fibra.status, a.fibra.status)}' for a in entraram],
                         'Nenhuma venda entrou desde o último resumo.')
        linhas += ['', f'🔄 *Mudaram de status: {len(mudaram)}*']
        linhas += _lista([f'{_venda(a.fibra)} — {rotulos.get(a.status_avisado, a.status_avisado)} → '
                          f'{rotulos.get(a.fibra.status, a.fibra.status)}' for a in mudaram],
                         'Nenhuma mudança de status desde o último resumo.')
        linhas += [''] + panorama + ['', f'🔗 {base}/fibras/acompanhamento/?mes=ambos&contato=nao']
        ok, detalhe = enviar_texto(grupo(), '\n'.join(linhas))
        if not ok:
            raise RuntimeError(f'Resumo do acompanhamento não saiu: {(detalhe or "")[:200]}')
        agora = timezone.now()
        for a in pendentes:
            a.status_avisado, a.avisado_em = a.fibra.status, agora
        A.objects.bulk_update(pendentes, ['status_avisado', 'avisado_em'], batch_size=500)
    return dict(contas, entraram=len(entraram), mudaram=len(mudaram))
