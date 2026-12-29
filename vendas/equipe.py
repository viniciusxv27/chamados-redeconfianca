"""Quem está abaixo na hierarquia em /vendas/ (29/12/2026).

Pedido: "Se for coordenador ou gerente, deve ser possível filtrar quem está abaixo na hierarquia". O gerente abre com a
loja inteira e o coordenador com a carteira; o filtro escolhe uma loja, a equipe de um gerente, um consultor ou só as
vendas da própria pessoa. As lojas saem do servidor (Quadro de HC e carteira): o que vem na URL só vale dentro delas.
"""
import logging
from dataclasses import dataclass, field

from django.db.models import Q

from core.desempenho import memo_da_requisicao

from . import indicadores as ind
from .indicadores import Recorte, lojas

logger = logging.getLogger(__name__)
MINHAS = 'minhas'


def lojas_abaixo(user):
    """Ids dos setores cujas vendas a pessoa enxerga: a loja do gerente e as lojas da carteira do coordenador."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return set()
    return memo_da_requisicao(f'vendas:abaixo:{user.pk}', lambda: _lojas_abaixo(user))


def _lojas_abaixo(user):
    from .meu_resultado import COORDENADOR, GERENTE, escopo
    from .permissions import lojas_da_equipe
    ids = set(lojas_da_equipe(user))
    try:
        # As mesmas lojas dos cartões de meta (ajuste do Quadro de HC, coordenação da comissão): lista e cartão contam igual.
        papel, rec = escopo(user)
        if papel in (GERENTE, COORDENADOR):
            L = lojas()
            ids |= {L[k]['setor_id'] for k in rec.lojas() if L[k]['setor_id']}
    except Exception:  # noqa: BLE001 — sem o Quadro de HC fica a regra de lançar por outro
        logger.exception('Lojas abaixo na hierarquia não saíram para o usuário %s', user.pk)
    return ids


@dataclass
class Escolha:
    """O que o filtro "Abaixo na hierarquia" escolheu: o rótulo, o filtro das vendas e o recorte dos cartões."""
    valor: str = ''
    rotulo: str = ''
    q: Q = field(default_factory=Q)
    rec: Recorte = None


def _nome(user):
    return (user.get_full_name() or user.username or '').strip()


def _recorte(chaves, nome=''):
    if len(chaves) == 1:
        return Recorte(loja=chaves[0])
    # '-' não é loja nenhuma: sem loja cadastrada o cartão sai zerado, e não com a rede inteira.
    return Recorte(grupo=tuple(sorted(chaves)) or ('-',), nome=nome)


def _gerentes(chaves):
    """[(id, nome, [chaves das lojas])] dos gerentes das lojas de quem olha."""
    dentro = set(chaves)
    saida = []
    for uid, g in ind.gerentes().items():
        suas = [k for k in g['lojas'] if k in dentro]
        if suas:
            saida.append((uid, g['nome'], suas))
    return sorted(saida, key=lambda x: x[1])


def da_pessoa(user):
    """O que o filtro oferece, ou ``None`` para quem não é gerente nem coordenador (ou já vê a rede)."""
    return memo_da_requisicao(f'vendas:filtro-equipe:{user.pk}', lambda: _da_pessoa(user))


def _da_pessoa(user):
    from users.models import Sector, User

    from .meu_resultado import COORDENADOR, GERENTE, escopo
    papel, rec = escopo(user)
    ids = lojas_abaixo(user)
    if papel not in (GERENTE, COORDENADOR) or not ids:
        return None
    do_setor = ind.loja_do_setor()
    setores = list(Sector.objects.filter(pk__in=ids).order_by('name').values_list('pk', 'name'))
    chaves = [do_setor[s] for s, _n in setores if s in do_setor]
    gente = [(u.pk, _nome(u), u.sector_id) for u in User.objects.filter(is_active=True, sector_id__in=ids).exclude(pk=user.pk)
             .only('id', 'first_name', 'last_name', 'username', 'sector_id').order_by('first_name', 'last_name')]
    gerentes = [g for g in _gerentes(chaves) if g[0] != user.pk] if papel == COORDENADOR else []
    return {'papel': papel, 'base': rec, 'lojas': setores, 'gerentes': gerentes, 'gente': gente, 'do_setor': do_setor,
            'tudo': 'Toda a carteira' if papel == COORDENADOR else 'Toda a loja'}


def escolher(user, pedido):
    """A ``Escolha`` do que veio na URL (``minhas``, ``l<loja>``, ``g<gerente>``, ``c<consultor>``). Fora da equipe não vale."""
    e = da_pessoa(user)
    if e is None:
        return Escolha()
    pedido = str(pedido or '')
    tipo, numero = pedido[:1], int(pedido[1:]) if pedido[1:].isdigit() else 0
    chaves = [e['do_setor'][s] for s, _n in e['lojas'] if s in e['do_setor']]
    if pedido == MINHAS:
        return Escolha(MINHAS, 'Só as minhas', Q(vendedor=user) | Q(created_by=user), Recorte(cn=user.pk))
    if tipo == 'l' and numero in dict(e['lojas']):
        k = e['do_setor'].get(numero)
        return Escolha(pedido, dict(e['lojas'])[numero], Q(loja_id=numero), _recorte([k] if k else []))
    if tipo == 'g':
        g = next((x for x in e['gerentes'] if x[0] == numero), None)
        if g:
            L = lojas()
            return Escolha(pedido, f'Equipe de {g[1].title()}', Q(loja_id__in=[L[k]['setor_id'] for k in g[2]]),
                           _recorte(g[2], f'EQUIPE DE {g[1]}'))
    if tipo == 'c':
        p = next((x for x in e['gente'] if x[0] == numero), None)
        if p:
            # O que ele vendeu nas lojas de quem olha: o mesmo limite de ``meu_resultado.dentro``.
            return Escolha(pedido, p[1], Q(vendedor_id=numero), Recorte(cn=numero, grupo=tuple(chaves)))
    return Escolha('', e['tudo'], Q(), e['base'])


def opcoes(user):
    """O filtro pronto para a tela: [{rotulo, itens: [(valor, texto)]}], com os consultores separados por loja."""
    e = da_pessoa(user)
    if e is None:
        return None
    grupos = [{'rotulo': '', 'itens': [('', e['tudo']), (MINHAS, 'Só as minhas')]}]
    if len(e['lojas']) > 1:
        grupos.append({'rotulo': 'Lojas', 'itens': [(f'l{s}', n) for s, n in e['lojas']]})
    if e['gerentes']:
        L = lojas()
        grupos.append({'rotulo': 'Gerentes (a equipe de cada um)',
                       'itens': [(f'g{uid}', f'{nome.title()} · {", ".join(L[k]["nome"].title() for k in ks)}') for uid, nome, ks in e['gerentes']]})
    for s, nome in e['lojas']:
        dela = [(f'c{uid}', n) for uid, n, setor in e['gente'] if setor == s]
        if dela:
            grupos.append({'rotulo': f'Equipe · {nome}' if len(e['lojas']) > 1 else 'Consultores e equipe', 'itens': dela})
    return grupos
