"""Quem enxerga qual chamado quando a pessoa é o PADRÃO restrito.

Quem é "PADRÃO restrito" é decidido num lugar só, em
``users.module_access.padrao_restrito`` (PADRÃO, fora do grupo GERENTES, sem
liberação individual). Aqui fica o que isso quer dizer para os chamados:

- vê os chamados que abriu;
- vê aqueles em que é o responsável (``assigned_to``) — há PADRÃO responsável
  por chamado, e sem isso ele não consegue trabalhar;
- vê aqueles em que está como auxiliar ou em cópia (``TicketAssignment``), como
  já via;
- vê os chamados dos setores de atendimento em que trabalha — setor que não é
  loja, como a Manutenção —, como já via.

O que sai é o chamado da LOJA dele aberto ou atendido por outra pessoa. Para
todo o resto (outras hierarquias, GERENTES, liberação, superusuário) as funções
daqui devolvem exatamente a regra que as telas já tinham.

AUXILIAR ADMINISTRATIVO (14/12/2026)
------------------------------------
"não deve conseguir ver chamados abertos pelo DP ou RH para a loja dele, mas deve conseguir abrir para eles. E
Financeiro deve ver somente Sangria e Fechamento de caixa". Pelo cargo, qualquer que seja a hierarquia (menos quem
já vê todos os chamados):

- o que a própria pessoa abriu ela vê sempre, para qualquer setor;
- o que o DP ou o RH abriu não aparece, nem se puserem a pessoa em cópia;
- do Financeiro (aberto por ele ou para ele), só Sangria e Fechamento de Caixa — e esses ela vê de toda a loja dela,
  inclusive os abertos por colegas.
"""
import re
import unicodedata

from django.db.models import Q
from rest_framework.permissions import BasePermission


def chamados_restritos(user):
    """O PADRÃO restrito, na pergunta dos chamados — ou o Auxiliar Administrativo, que tem recorte próprio."""
    return _padrao_restrito(user) or e_auxiliar_administrativo(user)


def _padrao_restrito(user):
    from users.module_access import padrao_restrito
    return padrao_restrito(user, 'chamados')


# ── Auxiliar Administrativo ─────────────────────────────────────────────────
CARGO_AUXILIAR = re.compile(r'\bauxiliar (de )?administrativ[oa]\b')
SETORES_DP_RH = {'departamento pessoal', 'dp', 'rh', 'recursos humanos'}
CATEGORIAS_DO_CAIXA = re.compile(r'\bsangrias?\b|\bfechamentos? (de |do )?caixas?\b')
# Sem categoria (lojas que não têm a "Fechamento de Caixa", como as de SP), o Financeiro escreve no título.
TITULOS_DO_CAIXA = ('sangria', 'fechamento de caixa', 'fechamento do caixa', 'caixa sap')


def _limpo(texto):
    texto = unicodedata.normalize('NFKD', texto or '')
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).lower().split())


def e_auxiliar_administrativo(user):
    """Cargo "Auxiliar Administrativo" (ou "de administrativo", maiúscula, com espaço sobrando)."""
    return bool(user and getattr(user, 'is_authenticated', False)
                and CARGO_AUXILIAR.search(_limpo(getattr(user, 'job_title', '')))
                and not user.can_view_all_tickets())


def _setores_do_recorte():
    """(ids do DP e do RH, ids do Financeiro). Pelo nome: os ids mudam de um banco para outro."""
    from users.models import Sector
    dp_rh, financeiro = set(), set()
    for pk, nome in Sector.objects.values_list('id', 'name'):
        nome = _limpo(nome)
        if nome in SETORES_DP_RH:
            dp_rh.add(pk)
        elif nome == 'financeiro':
            financeiro.add(pk)
    return dp_rh, financeiro


def _do_caixa():
    """Q dos chamados de Sangria e de Fechamento de Caixa."""
    from .models import Category
    categorias = [pk for pk, nome in Category.objects.values_list('id', 'name') if CATEGORIAS_DO_CAIXA.search(_limpo(nome))]
    pelo_titulo = Q()
    for texto in TITULOS_DO_CAIXA:
        pelo_titulo |= Q(title__icontains=texto)
    return Q(category_id__in=categorias) | (Q(category__isnull=True) & pelo_titulo)


def _filtro_do_auxiliar(user, base):
    """``base`` (o que a pessoa já veria) com o recorte do Auxiliar Administrativo."""
    dp_rh, financeiro = _setores_do_recorte()
    caixa = _do_caixa()
    minhas_lojas = lojas_da_pessoa(user)
    do_dp_rh = Q(created_by__sector_id__in=dp_rh)
    do_financeiro = Q(created_by__sector_id__in=financeiro) | Q(sector_id__in=financeiro)
    caixa_da_loja = caixa & (Q(sector_id__in=minhas_lojas) | (Q(sector_id__in=financeiro) & Q(created_by__sector_id__in=minhas_lojas)))
    return Q(created_by=user) | (~do_dp_rh & ((base & (~do_financeiro | caixa)) | caixa_da_loja))


def lojas_da_pessoa(user):
    """Dos setores da pessoa, os que são loja."""
    from contagem_caixa.permissions import lojas
    ids = setores_do_usuario(user)
    return set(lojas().filter(id__in=ids).values_list('id', flat=True)) if ids else set()


def recortar_para(user, chamados):
    """Para as telas que montam a própria lista: o mesmo queryset ou, para o Auxiliar Administrativo, o dele.

    É outra consulta, não um filtro a mais: ele vê sangrias da loja que a lista comum não traz. Por isso chame ANTES
    de aplicar busca ou situação.
    """
    if not e_auxiliar_administrativo(user):
        return chamados
    from .models import Ticket
    return Ticket.objects.filter(filtro_do_padrao_restrito(user)).distinct()


def quem_pode_ser_avisado(ticket, pessoas):
    """Tira dos avisos quem não enxerga o chamado pelo recorte do Auxiliar Administrativo."""
    return [p for p in pessoas if not e_auxiliar_administrativo(p) or pode_ver_chamado(p, ticket)]


def setores_do_usuario(user):
    """Ids do setor principal e dos setores adicionais."""
    ids = set(user.sectors.values_list('id', flat=True))
    if user.sector_id:
        ids.add(user.sector_id)
    return ids


def setores_pelo_setor(user):
    """Setores cujos chamados a pessoa enxerga só por ser do setor.

    Para quem não é restrito, todos os setores dela — como sempre foi. Para o
    PADRÃO restrito, só os setores de atendimento: tira as lojas (a mesma
    definição de loja da Contagem de Caixa, nome "Loja…" ou código ADABAS). O
    chamado da loja é da gerência da loja; o da Manutenção é o trabalho de
    quem está na Manutenção, e esse continua na fila de quem já o via.
    """
    ids = setores_do_usuario(user)
    if ids and _padrao_restrito(user):
        ids -= lojas_da_pessoa(user)
    return ids


def filtro_do_padrao_restrito(user):
    """Q dos chamados que o PADRÃO restrito enxerga (lista, histórico, exportação, API)."""
    base = (Q(created_by=user)
            | Q(assigned_to=user)
            | Q(additional_assignments__user=user, additional_assignments__is_active=True)
            | Q(sector_id__in=setores_pelo_setor(user)))
    return _filtro_do_auxiliar(user, base) if e_auxiliar_administrativo(user) else base


def pode_ver_chamado(user, ticket):
    """A pergunta da tela de detalhe, com o setor já recortado para o restrito."""
    if user.can_view_all_tickets():
        return True
    if e_auxiliar_administrativo(user):
        # A mesma pergunta da lista: o que não aparece nela também não abre pela URL.
        from .models import Ticket
        return Ticket.objects.filter(filtro_do_padrao_restrito(user), pk=ticket.pk).exists()
    if user.can_view_sector_tickets() and ticket.sector_id in setores_pelo_setor(user):
        return True
    return ticket.created_by_id == user.id or user in ticket.get_all_assigned_users()


class ForaDoPadraoRestrito(BasePermission):
    """API de chamados fechada para o PADRÃO restrito.

    Serve para o que não é filtrável por chamado — o webhook, que entrega todo
    chamado novo de qualquer setor para a URL cadastrada.
    """
    message = 'Esta API de chamados não está liberada para o seu usuário.'

    def has_permission(self, request, view):
        return not chamados_restritos(request.user)
