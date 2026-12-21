""""Meus movimentos" no /fibras (21/12/2026): quantas vendas a pessoa movimentou e quais movimentos fez.

Pedido: "em /fibras/ * Mostre ao usuário quantos ela movimentou e qual movimentos fez".

A fonte é o histórico que toda mudança já grava (``FibraStatusHistory.alterado_por``): status na lista ou na ficha,
agendamento posto à mão, "voltar a seguir a Esteira" e o cruzamento com a Esteira que a pessoa disparou. Conta só o
que ela fez; o período é o do movimento (não o da venda).
"""
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

PERIODOS = [('hoje', 'Hoje'), ('7d', '7 dias'), ('mes', 'Este mês'), ('tudo', 'Tudo')]
TIPOS = [
    ('status', 'Status', 'fa-arrow-right-arrow-left'),
    ('agendamento', 'Agendamento', 'fa-calendar-day'),
    ('seguir', 'Voltou a seguir a Esteira', 'fa-rotate-left'),
    ('cruzamento', 'Cruzamento com a Esteira', 'fa-code-compare'),
    ('retorno', 'Retorno', 'fa-comment'),
]
LIMITE = 200


def tipo_de(h):
    """O tipo do movimento, pelo texto que cada caminho grava no retorno."""
    retorno = h.retorno or ''
    if retorno.startswith('Agendamento alterado'):
        return 'agendamento'
    if retorno.startswith('Voltou a seguir a Esteira'):
        return 'seguir'
    if retorno.startswith('Esteira Vivo:') or retorno.startswith('Estava "Não localizado"'):
        return 'cruzamento'
    if h.status_anterior != h.status_novo:
        return 'status'
    return 'retorno'


def _inicio(periodo, agora):
    hoje = timezone.localdate(agora)
    if periodo == 'hoje':
        return hoje
    if periodo == '7d':
        return hoje - timedelta(days=6)
    if periodo == 'mes':
        return hoje.replace(day=1)
    return None


def _do_periodo(user, periodo, agora=None):
    from .models import FibraStatusHistory
    qs = FibraStatusHistory.objects.filter(alterado_por=user)
    inicio = _inicio(periodo, agora or timezone.now())
    if inicio:
        qs = qs.filter(alterado_em__date__gte=inicio)
    return qs


def de_hoje(user):
    """Quantos movimentos a pessoa fez hoje (o número do botão no topo do /fibras)."""
    return _do_periodo(user, 'hoje').count() if getattr(user, 'pk', None) else 0


def da_pessoa(user, periodo='hoje'):
    from .models import Fibra
    periodo = periodo if periodo in dict(PERIODOS) else 'hoje'
    qs = _do_periodo(user, periodo)
    conta = qs.aggregate(total=Count('id'), vendas=Count('fibra', distinct=True))
    rotulos = dict(Fibra.STATUS_CHOICES)
    por = {}
    itens = []
    # O tipo sai do texto do retorno; para a conta por tipo bastam os campos curtos.
    for h in qs.only('id', 'retorno', 'status_anterior', 'status_novo').iterator():
        k = tipo_de(h)
        por[k] = por.get(k, 0) + 1
    for h in qs.select_related('fibra').order_by('-alterado_em', '-id')[:LIMITE]:
        itens.append({
            'tipo': tipo_de(h),
            'quando': h.alterado_em,
            'fibra_id': h.fibra_id,
            'venda': h.fibra.numero_da_venda,
            'cliente': h.fibra.cliente,
            'loja': h.fibra.pdv,
            'de': rotulos.get(h.status_anterior, h.status_anterior),
            'para': rotulos.get(h.status_novo, h.status_novo),
            'retorno': h.retorno,
        })
    nomes = {k: (r, i) for k, r, i in TIPOS}
    for item in itens:
        item['tipo_rotulo'], item['tipo_icone'] = nomes[item['tipo']]
    return {
        'periodo': periodo,
        'periodo_rotulo': dict(PERIODOS)[periodo],
        'periodos': PERIODOS,
        'total': conta['total'] or 0,
        'vendas': conta['vendas'] or 0,
        'por_tipo': [{'chave': k, 'rotulo': r, 'icone': i, 'n': por[k]} for k, r, i in TIPOS if por.get(k)],
        'itens': itens,
        'cortado': (conta['total'] or 0) > LIMITE,
        'limite': LIMITE,
    }
