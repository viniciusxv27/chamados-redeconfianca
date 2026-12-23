"""As vendas de CRM e de VI (parceiros) do Painel Diário (23/12/2026).

As duas são registradas no portal pelo setor Ilha de Qualidade, e a venda não diz de qual das duas ela é. Quem diz é o Vivo GO:
lá a venda do parceiro sai no nome dele ("IND-000004 - …"). A venda da Ilha é casada pelo CPF/CNPJ com a compra mais próxima
(até ``JANELA`` dias): vendedor IND é VI; o resto é CRM, com o nome de quem vendeu no Vivo GO. Sem compra perto, fica em CRM
como "Sem par no Vivo GO". O CPF só serve para casar: não sai daqui.
"""
import re
from collections import defaultdict
from datetime import timedelta

from .indicadores import norm

SETOR = 'Ilha de Qualidade'
JANELA = 30
SEM_PAR = 'Sem par no Vivo GO'
_IND = re.compile(r'^IND-?\d*\s*-?\s*', re.I)


def setor():
    from users.models import Sector
    return next((s for s in Sector.objects.filter(name__icontains='ilha').order_by('pk') if norm(s.name) == norm(SETOR)), None)


def loja_da_ilha():
    """A chave da Ilha nos fatos do painel (o setor que não é loja entra como ``S<id>``)."""
    from . import indicadores as ind
    s = setor()
    return (ind.loja_do_setor().get(s.pk) or f'S{s.pk}') if s else None


def origem(fs):
    """{venda: ('vi' ou 'crm', quem vendeu)} dos fatos ``fs`` da Ilha."""
    from .models import CompraVivoGo
    dia, cli = {}, {}
    for f in fs:
        dia[f['venda']], cli[f['venda']] = f['dia'], f['cli']
    if not dia:
        return {}
    j = timedelta(days=JANELA)
    compras = defaultdict(list)
    for cpf, quando, quem in CompraVivoGo.objects.filter(
            cpf__in={c for c in cli.values() if c}, data_venda__range=(min(dia.values()) - j, max(dia.values()) + j)) \
            .order_by().values_list('cpf', 'data_venda', 'vendedor'):
        compras[cpf].append((quando, (quem or '').strip()))
    saida = {}
    for v, d in dia.items():
        perto = sorted((abs((q - d).days), 0 if n.upper().startswith('IND') else 1, n) for q, n in compras.get(cli[v], [])
                       if abs((q - d).days) <= JANELA)
        ind_ = [x for x in perto if x[1] == 0]
        if ind_:
            saida[v] = ('vi', _IND.sub('', ind_[0][2]).strip() or ind_[0][2])
        else:
            saida[v] = ('crm', perto[0][2] if perto and perto[0][2] else SEM_PAR)
    return saida
