"""Acompanhamento das vendas canceladas e pendentes do mês anterior e do atual (/fibras/acompanhamento/).

Pedido de 18/12/2026. Quem faz a gestão é quem o SUPERADMIN liberou na função ``acompanhamento.gerir``
(/fibras/acessos/), na rede inteira. O cruzamento é automático (ao abrir a tela, no máximo a cada 10 minutos, e
todo dia às 6h15):

* **Quem entra**: venda do mês anterior que no fim daquele mês estava cancelada, pendente (qualquer pendente) ou
  com problema — o status do fim do mês sai do histórico de status —, e venda do mês atual que está assim agora.
  Entrou, não sai mais: é assim que se vê a conversão depois.
* **Reinput**: venda nova do mesmo cliente (CPF/CNPJ) feita depois dela, até hoje, ou vinculada à mão (quando o
  reinput foi em outro documento). Venda acompanhada que já é reinput de outra acompanhada fica na cadeia da
  primeira e não conta duas vezes.
* **Resultado** (o melhor da cadeia: a original ou um reinput): convertida em instalação > agendada > pendente >
  com problema > cancelada.
* **Contato de recuperação**: cada tentativa com o cliente fica registrada (ContatoRecuperacao).
"""
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import AcompanhamentoFibra as A, ContatoRecuperacao, Fibra, FibraStatusHistory

logger = logging.getLogger(__name__)

PENDENTES = {Fibra.STATUS_PENDENTE, Fibra.STATUS_PENDENTE_AGENDAMENTO, Fibra.STATUS_PENDENTE_RETENCAO,
             Fibra.STATUS_PENDENTE_INSTALACAO, Fibra.STATUS_PENDENTE_ENRIQUECIMENTO, Fibra.STATUS_PENDENTE_TECNICA}
ENTRAM = PENDENTES | {Fibra.STATUS_CANCELADO, Fibra.STATUS_PROBLEMA}
ORDEM = [A.INSTALADA, A.AGENDADA, A.PENDENTE, A.PROBLEMA, A.CANCELADA]   # do melhor para o pior
# A cor de cada resultado na tela (as mesmas dos status do /fibras).
COR = {A.INSTALADA: 'instalado', A.AGENDADA: 'agendado', A.PENDENTE: 'pendente_agendamento', A.PROBLEMA: 'problema',
       A.CANCELADA: 'cancelado'}
ICONE = {A.INSTALADA: 'fa-circle-check', A.AGENDADA: 'fa-calendar-check', A.PENDENTE: 'fa-hourglass-half',
         A.PROBLEMA: 'fa-triangle-exclamation', A.CANCELADA: 'fa-ban'}
CHAVE_SYNC = 'fibras:acompanhamento:sincronizado'
INTERVALO_SYNC = 10 * 60


def categoria(status):
    if status == Fibra.STATUS_INSTALADO:
        return A.INSTALADA
    if status == Fibra.STATUS_AGENDADO:
        return A.AGENDADA
    if status == Fibra.STATUS_CANCELADO:
        return A.CANCELADA
    if status == Fibra.STATUS_PROBLEMA:
        return A.PROBLEMA
    return A.PENDENTE


def melhor(categorias):
    return min(categorias, key=ORDEM.index) if categorias else A.PENDENTE


def meses(hoje=None):
    """(dia 1 do mês anterior, dia 1 do mês atual)."""
    hoje = hoje or timezone.localdate()
    atual = hoje.replace(day=1)
    return (atual - timedelta(days=1)).replace(day=1), atual


def cpf(f):
    return ''.join(c for c in (f.cpf or '') if c.isdigit())


def status_no_fim_do_mes(ids, corte):
    """{id: status} de cada venda no instante ``corte`` (início do mês seguinte), pelo histórico de status.

    Último status gravado antes do corte; sem mudança antes, o status de onde saiu a primeira mudança depois;
    sem histórico nenhum, a venda fica de fora (quem chama usa o status de hoje)."""
    antes, depois = {}, {}
    for fid, ant, novo, quando in (FibraStatusHistory.objects.filter(fibra_id__in=ids)
                                   .order_by('alterado_em', 'id')
                                   .values_list('fibra_id', 'status_anterior', 'status_novo', 'alterado_em')):
        if quando < corte:
            antes[fid] = novo
        elif fid not in depois and ant:
            depois[fid] = ant
    return {**depois, **antes}


def sincronizar(hoje=None):
    """Põe as vendas novas no acompanhamento e refaz cadeias, reinputs e resultados. Devolve o resumo."""
    hoje = hoje or timezone.localdate()
    anterior, atual = meses(hoje)
    vendas = list(Fibra.objects.filter(data_da_venda__gte=anterior, data_da_venda__lte=hoje)
                  .only('id', 'cpf', 'status', 'data_da_venda', 'numero_da_venda'))
    por_id = {v.id: v for v in vendas}
    ja = set(A.objects.filter(fibra_id__in=por_id).values_list('fibra_id', flat=True))
    corte = timezone.make_aware(datetime.combine(atual, datetime.min.time()))
    fim_anterior = status_no_fim_do_mes([v.id for v in vendas if v.data_da_venda < atual and v.id not in ja], corte)
    novos = []
    for v in vendas:
        if v.id in ja:
            continue
        status = fim_anterior.get(v.id, v.status) if v.data_da_venda < atual else v.status
        if status in ENTRAM:
            novos.append(A(fibra=v, mes=v.data_da_venda.replace(day=1), status_entrada=status))
    with transaction.atomic():
        A.objects.bulk_create(novos, ignore_conflicts=True)
        _refazer_cadeias(anterior, hoje, vendas)
    avisadas = None
    try:                                 # aviso no WhatsApp do que entrou e do que mudou (aviso_acompanhamento.py)
        from .aviso_acompanhamento import rodada
        avisadas = rodada(hoje)
    except Exception:  # noqa: BLE001 — o aviso nunca derruba o cruzamento
        logger.exception('Fibras: aviso do acompanhamento falhou')
    return {'novos': len(novos), 'avisadas': avisadas}


def _refazer_cadeias(anterior, hoje, vendas):
    por_cpf = defaultdict(list)
    for v in vendas:
        if cpf(v):
            por_cpf[cpf(v)].append(v)
    for lista in por_cpf.values():
        lista.sort(key=lambda v: (v.data_da_venda, v.id))
    acomp = sorted(A.objects.filter(mes__gte=anterior).select_related('fibra', 'reinput_manual'),
                   key=lambda a: (a.fibra.data_da_venda, a.fibra_id))
    por_fibra = {a.fibra_id: a for a in acomp}
    cabeca_do_cpf, cabeca = {}, {}
    for a in acomp:
        c = cpf(a.fibra)
        cabeca[a.pk] = cabeca_do_cpf.get(c) if c else None
        if c and c not in cabeca_do_cpf:
            cabeca_do_cpf[c] = a
    for a in acomp:                       # reinput vinculado à mão que também está no acompanhamento: entra na cadeia
        if a.reinput_manual_id in por_fibra and por_fibra[a.reinput_manual_id].pk != a.pk and cabeca[a.pk] is None:
            cabeca[por_fibra[a.reinput_manual_id].pk] = a
    mudou = []
    for a in acomp:
        chefe = cabeca[a.pk]
        cadeia = [a.fibra]
        if chefe is None:
            c = cpf(a.fibra)
            depois = [v for v in por_cpf.get(c, []) if (v.data_da_venda, v.id) > (a.fibra.data_da_venda, a.fibra_id)]
            cadeia += depois
            if a.reinput_manual and a.reinput_manual not in cadeia:
                cadeia.append(a.reinput_manual)
            reinputs = len(cadeia) - 1
            ultimo = max(cadeia[1:], key=lambda v: (v.data_da_venda or a.fibra.data_da_venda, v.id)) if reinputs else None
            resultado = melhor([categoria(v.status) for v in cadeia])
        else:
            reinputs, ultimo, resultado = 0, None, categoria(a.fibra.status)
        novo = (chefe.pk if chefe else None, reinputs, ultimo.id if ultimo else None, resultado)
        if novo != (a.cadeia_de_id, a.reinputs, a.ultimo_reinput_id, a.resultado):
            a.cadeia_de_id, a.reinputs, a.ultimo_reinput_id, a.resultado = novo
            mudou.append(a)
    if mudou:
        A.objects.bulk_update(mudou, ['cadeia_de', 'reinputs', 'ultimo_reinput', 'resultado'])


def sincronizar_se_preciso(forcar=False):
    """Na tela: no máximo um cruzamento a cada 10 minutos (``forcar`` no botão Atualizar)."""
    if not forcar and not cache.add(CHAVE_SYNC, 1, INTERVALO_SYNC):
        return None
    if forcar:
        cache.set(CHAVE_SYNC, 1, INTERVALO_SYNC)
    try:
        return sincronizar()
    except Exception:  # noqa: BLE001 — a tela abre com o último cruzamento
        logger.exception('Fibras: cruzamento do acompanhamento falhou')
        cache.delete(CHAVE_SYNC)
        return None


def tarefa_diaria():
    """Agendador (6h15): cruzamento do dia mesmo se ninguém abrir a tela."""
    return sincronizar()


def acompanhadas(hoje=None):
    """As vendas que contam (cabeças de cadeia) do mês anterior e do atual."""
    anterior, _atual = meses(hoje)
    return A.objects.filter(mes__gte=anterior, cadeia_de__isnull=True)


def cabecas_com_contato(ids):
    """Das cabeças ``ids``, as que já tiveram contato (nela ou numa venda da cadeia dela)."""
    ids = set(ids)
    saida = set()
    for a, chefe in (ContatoRecuperacao.objects.filter(Q(acompanhamento_id__in=ids) | Q(acompanhamento__cadeia_de_id__in=ids))
                     .values_list('acompanhamento_id', 'acompanhamento__cadeia_de_id')):
        saida.add(a if a in ids else chefe)
    return saida & ids


def indicadores(qs):
    """Os números do painel para um recorte de acompanhamentos (cabeças)."""
    linhas = list(qs.values('resultado', 'reinputs', 'reinput_manual_id', 'id'))
    com_contato = cabecas_com_contato([x['id'] for x in linhas])
    total = len(linhas)
    por = {k: 0 for k, _r in A.RESULTADOS}
    for x in linhas:
        por[x['resultado']] += 1
    reinput = sum(1 for x in linhas if x['reinputs'] or x['reinput_manual_id'])

    def pct(n):
        return round(n * 100 / total, 1) if total else 0
    return {'total': total, 'resultados': [{'chave': k, 'rotulo': r, 'n': por[k], 'pct': pct(por[k]), 'st': COR[k],
                                            'icone': ICONE[k]} for k, r in A.RESULTADOS],
            'reinput': reinput, 'reinput_pct': pct(reinput), 'contato': len(com_contato),
            'contato_pct': pct(len(com_contato))}
