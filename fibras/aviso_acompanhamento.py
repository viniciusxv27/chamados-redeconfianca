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
POR_MENSAGEM = 10                      # vendas por mensagem (várias numa rodada vão em partes; cada uma é longa)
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


MESES = ('janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro')


def _pessoa(u):
    if not u:
        return ''
    return (u.get_full_name() or u.first_name or u.username or '').strip().title()


def _hora(dt):
    return timezone.localtime(dt).strftime('%d/%m/%Y às %H:%M') if dt else ''


def _reais(v):
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return ''
    return ('R$ ' + f'{v:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')) if v else ''


def _curto(texto, n=220):
    texto = ' '.join(str(texto or '').split())
    return texto if len(texto) <= n else texto[:n - 1].rstrip() + '…'


def _contatos(n):
    if not n:
        return 'Sem contato de recuperação ainda'
    return f'{n} contato{"s" if n > 1 else ""} de recuperação'


def _linha(rotulo, valor):
    return f'• *{rotulo}:* {valor}' if valor not in (None, '') else None


def _bloco(a, contatos, rotulos, base, historico=None, ultimo=None, hoje=None):
    """Uma venda na mensagem: o que aconteceu, quem/quando, a venda, a agenda e a recuperação.

    Sem CPF, endereço nem número de acesso (o grupo é de gestão, mas o dado pessoal fica no portal)."""
    from .models import ContatoRecuperacao
    f = a.fibra
    atual = rotulos.get(f.status, f.status or '—')
    h = (historico or {}).get(f.pk)
    if a.avisado_em is None:
        partes = [f'🆕 *Entrou no acompanhamento* — *{atual}*']
        if a.status_entrada:
            partes.append(_linha('Status no fim do mês da venda', rotulos.get(a.status_entrada, a.status_entrada)))
    else:
        partes = [f'🔄 *Mudou o status:* {rotulos.get(a.status_avisado, a.status_avisado)} → *{atual}*']
    if h is not None:
        quem = _pessoa(h.alterado_por) if h.alterado_por_id else ''
        partes.append(_linha('Mudado por', f'{quem or "mudança automática (Esteira / Base de Vendas)"} '
                                           f'em {_hora(h.alterado_em)}'))
        if h.retorno:
            partes.append(_linha('Retorno', _curto(h.retorno)))
    elif a.avisado_em is not None:
        partes.append(_linha('Mudado por', 'mudança automática (Esteira / Base de Vendas)'))
    motivo = f.motivo_planilha or f.status_planilha_raw
    if motivo and (h is None or _curto(motivo) not in (h.retorno or '')):
        partes.append(_linha('Motivo na Esteira', _curto(motivo)))

    partes += ['', f'📄 *Venda {f.numero_da_venda}*',
               _linha('Cliente', f.cliente or 'sem nome'),
               _linha('Protocolo', f.numero_protocolo), _linha('ORDEM', f.ordem_vinculada),
               _linha('Plano', ' · '.join(x for x in (f.plano, _reais(f.valor)) if x)),
               _linha('Loja', f.pdv), _linha('Vendedor', f.vendedor),
               _linha('Vendida em', f'{f.data_da_venda:%d/%m/%Y}' if f.data_da_venda else '')]
    if a.mes:
        de_quando = ''
        if hoje is not None:
            de_quando = ' (mês atual)' if (a.mes.year, a.mes.month) == (hoje.year, hoje.month) else ' (mês anterior)'
        partes.append(_linha('Acompanhamento de', f'{MESES[a.mes.month - 1]}/{a.mes.year}{de_quando}'))
    if a.entrou_em:
        dias = (timezone.now() - a.entrou_em).days
        partes.append(_linha('No acompanhamento desde', f'{timezone.localtime(a.entrou_em):%d/%m/%Y}'
                                                         + (f' ({dias} dia{"s" if dias != 1 else ""})' if dias else '')))
    agenda = []
    if f.data_agendamento:
        agenda.append(f'{f.data_agendamento:%d/%m/%Y}' + (' (posta à mão)' if f.agendamento_manual else ''))
    if f.etapa_instalacao:
        agenda.append(f'etapa: {f.etapa_instalacao}')
    if f.sla_agenda:
        agenda.append(f'SLA: {f.sla_agenda}')
    partes.append(_linha('Agendamento', ' · '.join(agenda)))
    partes.append(_linha('Resultado da recuperação', a.get_resultado_display()))

    n = contatos.get(a.pk, 0)
    partes += ['', f'📞 *{_contatos(n)}*']
    c = (ultimo or {}).get(a.pk)
    if c is not None:
        canais, resultados = dict(ContatoRecuperacao.CANAIS), dict(ContatoRecuperacao.RESULTADOS)
        linha = f'{_hora(c.quando)} · {canais.get(c.canal, c.canal)} · {resultados.get(c.resultado, c.resultado)}'
        if c.autor_id:
            linha += f' · por {_pessoa(c.autor)}'
        partes.append(_linha('Último contato', linha))
        if c.observacao:
            partes.append(_linha('Observação', _curto(c.observacao)))
    if a.reinputs:
        partes.append(_linha('Vendas novas do mesmo cliente', a.reinputs))
    partes += ['', f'🔗 {base}/fibras/acompanhamento/?q={f.numero_da_venda}&mes=ambos']
    return '\n'.join(p for p in partes if p is not None)


def _mensagem(blocos, parte, partes, total):
    topo = '*Fibras · Canceladas e pendentes*'
    if total > 1:
        topo += f' — {total} vendas' + (f' (parte {parte}/{partes})' if partes > 1 else '')
    return topo + '\n\n' + '\n\n━━━━━━━━━━━━\n\n'.join(blocos)


def rodada(hoje=None):
    """Manda o que entrou e o que mudou desde a última rodada. Devolve quantas vendas foram avisadas."""
    if not ligado():
        return None
    from core.evolution import enviar_texto

    from . import acompanhamento as ac
    from .models import AcompanhamentoFibra as A, ContatoRecuperacao, Fibra, FibraStatusHistory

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
        ids = [a.pk for a in pendentes]
        contatos = dict(ContatoRecuperacao.objects.filter(acompanhamento_id__in=ids)
                        .values('acompanhamento_id').annotate(n=Count('id')).values_list('acompanhamento_id', 'n'))
        ultimo = {}
        for c in (ContatoRecuperacao.objects.filter(acompanhamento_id__in=ids).select_related('autor')
                  .order_by('acompanhamento_id', '-quando', '-id')):
            ultimo.setdefault(c.acompanhamento_id, c)
        # A mudança mais recente para o status de hoje: quem mudou, quando e o retorno.
        historico = {}
        por_fibra = {a.fibra_id: a.fibra.status for a in pendentes}
        for h in (FibraStatusHistory.objects.filter(fibra_id__in=list(por_fibra)).select_related('alterado_por')
                  .order_by('fibra_id', '-alterado_em', '-id')):
            if h.status_novo == por_fibra.get(h.fibra_id):
                historico.setdefault(h.fibra_id, h)
        hoje_local = hoje or timezone.localdate()
        lotes = [pendentes[i:i + POR_MENSAGEM] for i in range(0, len(pendentes), POR_MENSAGEM)]
        for n, lote in enumerate(lotes, 1):
            texto = _mensagem([_bloco(a, contatos, rotulos, base, historico, ultimo, hoje_local) for a in lote],
                              n, len(lotes), len(pendentes))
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
