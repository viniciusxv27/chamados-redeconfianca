"""Fechamento de caixa: quem vê, até quando muda e o que o sistema já sabe do dia.

- SUPERADMIN vê e muda tudo, sempre, e é o único que libera acesso.
- Gestor (liberado pelo SUPERADMIN): todas as lojas; preenche, edita, bloqueia e desbloqueia.
- Visualizador: só a loja que o SUPERADMIN escolheu, só leitura.

O dia D fica aberto até a hora limite (10h) de D+1. Com "bloquear depois do
prazo" ligado, passou disso só o SUPERADMIN altera. O botão Bloquear fecha o
dia antes do prazo.

As sangrias não se digitam aqui (28/12/2026): vêm da área de Sangrias
(/contagem-caixa/sangrias/) e o fechamento já salvo acompanha a sangria nova,
alterada ou apagada enquanto o dia está aberto. O valor digitado só vale no dia
em que a loja não registrou nenhuma.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Count, OuterRef, Subquery, Sum
from django.utils import timezone

from .permissoes import e_superadmin

ZERO = Decimal('0.00')
SUPERADMIN, GESTOR, VISUALIZADOR = 'SUPERADMIN', 'GESTOR', 'VISUALIZADOR'


def acesso(user):
    """O AcessoFechamento da pessoa (guardado no request), ou None."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    if not hasattr(user, '_fin_fechamento'):
        from .models import AcessoFechamento
        try:
            user._fin_fechamento = AcessoFechamento.objects.select_related('loja').filter(user=user).first()
        except Exception:  # noqa: BLE001 — tabela ainda não migrada noutro servidor
            user._fin_fechamento = None
    return user._fin_fechamento


def papel(user):
    if e_superadmin(user):
        return SUPERADMIN
    a = acesso(user)
    if a is None:
        return None
    if a.papel == GESTOR:
        return GESTOR
    return VISUALIZADOR if a.loja_id else None      # visualizador sem loja não vê nada


def pode_ver(user):
    return papel(user) is not None


def pode_editar(user):
    return papel(user) in (SUPERADMIN, GESTOR)


def lojas_de(user):
    from contagem_caixa.permissions import lojas
    p = papel(user)
    if p in (SUPERADMIN, GESTOR):
        return lojas()
    if p == VISUALIZADOR:
        return lojas().filter(pk=acesso(user).loja_id)
    return lojas().none()


# ── Prazo ────────────────────────────────────────────────────────────────────
def prazo_do_dia(dia, config):
    """Até quando o fechamento do dia muda: a hora limite do dia seguinte."""
    return timezone.make_aware(datetime.combine(dia + timedelta(days=1), config.hora_limite))


def situacao(dia, fechamento, config, agora=None):
    """('futuro' | 'aberto' | 'vencido' | 'bloqueado', prazo)."""
    agora = agora or timezone.now()
    prazo = prazo_do_dia(dia, config)
    if dia > timezone.localdate(agora):
        return 'futuro', prazo
    if fechamento is not None and fechamento.bloqueado:
        return 'bloqueado', prazo
    if agora > prazo and config.travar_apos_prazo:
        return 'vencido', prazo
    return 'aberto', prazo


def pode_alterar(user, dia, fechamento, config, agora=None):
    """Pode gravar o fechamento agora? O SUPERADMIN passa por cima do prazo e do bloqueio."""
    if not pode_editar(user):
        return False
    estado, _ = situacao(dia, fechamento, config, agora)
    if estado == 'futuro':
        return False
    return estado == 'aberto' or papel(user) == SUPERADMIN


# ── O que o sistema já sabe do dia (para conferir) ───────────────────────────
def sugestoes(lojas, dia):
    """{loja_id: {...}} com o que a Contagem de Caixa, as Sangrias e as vendas registraram."""
    from contagem_caixa.models import ContagemCaixaDia
    ids = [l.id for l in lojas]
    saida = {i: {'entradas': None, 'sangrias': None, 'caixa_fisico': None, 'agoracred': None, 'renova_allied_qtd': 0,
                 'renova_vini_valor': ZERO, 'renova_vini_qtd': 0, 'esperado': None}
             for i in ids}
    for c in ContagemCaixaDia.objects.filter(loja_id__in=ids, data=dia):
        saida[c.loja_id].update({'entradas': c.entrada, 'sangrias': c.sangrias_total,
                                 'caixa_fisico': c.valor_real if c.valor_real else None, 'agoracred': c.agoracred})
    try:
        from vendas.models import VendaProduto
        inicio = timezone.make_aware(datetime.combine(dia, datetime.min.time()))
        do_dia = VendaProduto.objects.filter(venda__loja_id__in=ids, venda__data_venda__gte=inicio,
                                             venda__data_venda__lt=inicio + timedelta(days=1))
        for r in do_dia.filter(renova_alied=True).values('venda__loja_id').annotate(n=Count('id')):
            saida[r['venda__loja_id']]['renova_allied_qtd'] = r['n']
        for r in do_dia.filter(renova_vini=True).values('venda__loja_id').annotate(n=Count('id'), v=Sum('renova_vini_valor')):
            saida[r['venda__loja_id']].update(renova_vini_qtd=r['n'], renova_vini_valor=r['v'] or ZERO)
    except Exception:  # noqa: BLE001 — sem vendas, a sugestão fica zerada
        pass
    # De dezembro/2026 em diante vale a regra do caixa da loja (28/12/2026): entrada é só a venda paga em Dinheiro,
    # e o caixa físico é o que está na gaveta, contado pela pessoa. A tela mostra quanto deve ter, sem preencher.
    from contagem_caixa.vendas_portal import automatico
    if automatico(dia):
        from .caixa_loja import do_dia
        for i, linha in do_dia(lojas, dia).items():
            saida[i].update(entradas=linha['entradas'], caixa_fisico=None, esperado=linha['esperado'])
    return saida


# ── Ligação com a área de Sangrias (28/12/2026) ──────────────────────────────
def movimento(lojas, dia):
    """O dinheiro que saiu da gaveta no dia e o que ficou nela, por loja.

    {loja_id: {'sangrias': [Sangria], 'lista_depositos': [Sangria], 'registradas': soma ou None,
               'depositos': Decimal, 'saldo': Decimal ou None, 'saldo_dia': data do saldo ou None}}

    ``registradas`` é None quando a loja não tem sangria no dia. ``saldo`` é o da Contagem de Caixa: o do
    dia ou, sem lançamento nele, o último anterior (a abertura fixada no próprio mês corta a corrente, como lá).
    """
    from contagem_caixa.models import ContagemCaixaDia, SaldoInicialMes, Sangria
    ids = [l.id for l in lojas]
    saida = {i: {'sangrias': [], 'lista_depositos': [], 'registradas': None, 'depositos': ZERO, 'saldo': None,
                 'saldo_dia': None} for i in ids}
    if not ids:
        return saida
    for s in (Sangria.objects.filter(loja_id__in=ids, data=dia).select_related('categoria', 'registrada_por')
              .order_by('criada_em')):
        saida[s.loja_id]['lista_depositos' if s.categoria.vai_para_deposito else 'sangrias'].append(s)
    ultimo = ContagemCaixaDia.objects.filter(loja_id=OuterRef('loja_id'), data__lte=dia).order_by('-data').values('data')[:1]
    for c in ContagemCaixaDia.objects.filter(loja_id__in=ids, data__lte=dia).filter(data=Subquery(ultimo)):
        alvo = saida[c.loja_id]
        alvo.update(saldo=c.saldo, saldo_dia=c.data)
        if c.data == dia:
            alvo.update(depositos=c.deposito or ZERO, registradas=c.sangrias_total or None)
    mes = dia.replace(day=1)
    for a in SaldoInicialMes.objects.filter(loja_id__in=ids, ano=dia.year, mes=dia.month):
        alvo = saida[a.loja_id]
        if alvo['saldo_dia'] is None or alvo['saldo_dia'] < mes:
            alvo.update(saldo=a.valor, saldo_dia=mes)
    return saida


def sangrias_registradas(loja_id, dia):
    """A soma das sangrias do dia (sem os depósitos), ou None quando a loja não registrou nenhuma."""
    from contagem_caixa.models import ContagemCaixaDia
    c = ContagemCaixaDia.objects.filter(loja_id=loja_id, data=dia).first()
    return (c.sangrias_total or None) if c else None


def refletir_sangrias(loja_id, dia, total):
    """A sangria mudou: o fechamento já salvo do dia passa a valer ``total``.

    Só no dia aberto. Bloqueado (à mão ou pelo prazo), o valor conferido fica como estava e a tela mostra a
    diferença. Dia sem fechamento salvo continua sem: a tela já mostra o valor ao vivo.
    """
    from .auditoria import registrar
    from .models import ConfiguracaoFechamento, FechamentoCaixa
    f = FechamentoCaixa.objects.select_related('loja').filter(loja_id=loja_id, data=dia).first()
    if f is None or f.sangrias == total or situacao(dia, f, ConfiguracaoFechamento.atual())[0] != 'aberto':
        return
    antes = f.sangrias
    FechamentoCaixa.objects.filter(pk=f.pk).update(sangrias=total)
    registrar(None, 'EDITAR', f'Sangrias do fechamento {f.loja.name} {dia:%d/%m/%Y} atualizadas pela área de Sangrias',
              area='fechamento', obj=f, loja=f.loja, antes={'sangrias': f'{antes:.2f}'}, depois={'sangrias': f'{total:.2f}'})
