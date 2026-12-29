"""Acesso ao módulo de Vendas.

Só o SUPERADMIN entra de saída; ele libera, pessoa por pessoa, cada parte do
módulo (``FUNCOES``) em /vendas/acessos/, ou de uma vez para todas as lojas
(``LiberacaoLojas``). Quem entra sem "Ver a rede inteira"
continua com o recorte de antes: vê o que vendeu ou lançou e os clientes da
loja dele.

Gerente de loja e coordenador de carteira (Quadro de HC) lançam venda sem
liberação à parte, em nome dos vendedores da loja ou da carteira
(``lojas_da_equipe``, 16/12/2026). Quem está suspenso em Acessos não.
"""
from functools import wraps

from django.contrib import messages
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect

from core.desempenho import memo_da_requisicao

# (chave, rótulo, o que libera, chaves que ela exige junto)
FUNCOES = [
    ('modulo.ver', 'Ver módulo', 'Entrar em Vendas: as vendas que a pessoa fez ou lançou e a tabela de produtos.', []),
    ('rede.ver', 'Ver a rede inteira', 'Vendas e clientes de todas as lojas, com o ranking por loja e vendedor.',
     ['modulo.ver']),
    ('vendas.lancar', 'Lançar venda', 'Nova venda pela loja dele, com cadastro do cliente e conferência do Renova.',
     ['modulo.ver']),
    ('vendas.lancar_outros', 'Lançar por outra loja/vendedor', 'Escolher qualquer PDV e vendedor da rede ao lançar (gerente e coordenador já escolhem os da loja e da carteira deles).',
     ['modulo.ver', 'vendas.lancar']),
    ('vendas.exportar', 'Exportar vendas', 'Baixar as vendas do filtro em Excel/CSV (só o que ela enxerga).',
     ['modulo.ver']),
    ('clientes.ver', 'Consultar clientes', 'Lista e ficha dos clientes (da loja, ou da rede com "Ver a rede inteira").',
     ['modulo.ver']),
    ('clientes.sincronizar', 'Atualizar base do Vivo GO', 'Puxar agora os clientes do Vivo GO (o automático roda a cada 5 min).',
     ['modulo.ver', 'clientes.ver']),
    ('produtos.criar', 'Criar produto', 'Cadastrar item na tabela de produtos.', ['modulo.ver']),
    ('produtos.importar', 'Importar tabela de preços', 'Substituir a tabela de produtos pela planilha.', ['modulo.ver']),
    ('parametros.gerenciar', 'Parametrização', 'Planos, seguros/SVA, desconto Vivo+ e serial obrigatório.',
     ['modulo.ver']),
    ('painel.ver', 'Ver o Painel Diário', 'Painel Diário e Parciais no recorte do cargo: consultor o dele, gerente a loja, '
     'coordenador a carteira; com "Ver a rede inteira", a rede. Para liberar por cargo, use o quadro "Painel Diário e Parciais".',
     ['modulo.ver']),
    ('d1.gerir', 'Gestor de D-1', 'Auditoria D-1 das vendas: conferir as vendas da rede, corrigir a venda e decidir '
     'a contestação do vendedor. Por enquanto a esteira abre só para o SUPERADMIN.', ['modulo.ver']),
]
CHAVES = {f[0] for f in FUNCOES}
EXIGE = {f[0]: f[3] for f in FUNCOES}
ROTULOS = {f[0]: f[1] for f in FUNCOES}


def is_superadmin(user) -> bool:
    return bool(
        user and getattr(user, 'is_authenticated', False)
        and (user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN')
    )


def completar(chaves):
    """Acrescenta o que cada função exige junto (lançar sem ver o módulo não existe)."""
    saida = {c for c in chaves if c in CHAVES}
    for c in list(saida):
        saida.update(EXIGE.get(c, []))
    return sorted(saida)


def _acesso(user):
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    if not hasattr(user, '_vendas_acesso'):
        from .models import AcessoVendas
        try:
            user._vendas_acesso = AcessoVendas.objects.filter(user=user).first()
        except Exception:  # noqa: BLE001 — tabela não migrada noutro servidor
            user._vendas_acesso = None
    return user._vendas_acesso


def chaves_das_lojas():
    """As funções liberadas de uma vez para todas as lojas (``LiberacaoLojas``); vazio = não há."""
    from .models import LiberacaoLojas
    try:
        lib = LiberacaoLojas.objects.filter(pk=1, ativo=True).first()
    except Exception:  # noqa: BLE001 — tabela não migrada noutro servidor
        return set()
    return set(completar(lib.permissoes or [])) if lib else set()


def e_de_loja(user):
    """A pessoa é de loja: o setor principal dela é uma loja (mesma regra do Quadro de HC)."""
    from quadro_hc.servicos import e_loja
    return bool(user.sector_id and e_loja(user.sector))


def e_gerente_de_loja(user):
    """Gerente da loja em que está lotado: pelo cargo ou pelo grupo GERENTES, como no Quadro de HC."""
    if not (user and getattr(user, 'is_authenticated', False)) or not e_de_loja(user):
        return False
    if 'gerente' in (user.job_title or '').lower():
        return True
    from quadro_hc.servicos import GRUPOS_DE_GERENTE
    nomes = Q()
    for n in GRUPOS_DE_GERENTE:
        nomes |= Q(name__iexact=n)
    return user.communication_groups.filter(nomes).exists()


def lojas_da_equipe(user):
    """Ids das lojas por cujos vendedores a pessoa lança: a dela, se gerente, e as da carteira, se coordena.

    Lido do banco a cada lançamento: loja que sai da carteira deixa de valer na hora.
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return set()
    return memo_da_requisicao(f'vendas:equipe:{user.pk}', lambda: _lojas_da_equipe(user))


def _lojas_da_equipe(user):
    from users.models import Sector
    ids = set(Sector.objects.filter(carteiras_hc__coordenador=user).values_list('id', flat=True))
    if e_gerente_de_loja(user):
        ids.add(user.sector_id)
    return ids


def vendedores_da_equipe(user):
    """Quem está nessas lojas (setor principal), por loja e nome. Vazio para quem não é gerente nem coordenador."""
    from users.models import User
    return (User.objects.filter(is_active=True, sector_id__in=lojas_da_equipe(user)).select_related('sector')
            .order_by('sector__name', 'sector_id', 'first_name', 'last_name'))


def _chaves_da_equipe(user):
    """O que gerente e coordenador ganham sozinhos. O menu pergunta em toda tela: a carteira vem do cache (10 min)."""
    from acompanhamento_fibras.permissoes import carteiras_do_coordenador
    if e_gerente_de_loja(user) or carteiras_do_coordenador(user):
        return {'modulo.ver', 'vendas.lancar'}
    return set()


def chaves_de(user):
    if is_superadmin(user):
        return set(CHAVES)
    if not (user and getattr(user, 'is_authenticated', False)):
        return set()
    if not hasattr(user, '_vendas_chaves'):
        a = _acesso(user)
        if a and not a.ativo:          # suspenso: nem pela liberação das lojas
            user._vendas_chaves = set()
        else:
            user._vendas_chaves = ((set(completar(a.permissoes or [])) if a else set())
                                   | (chaves_das_lojas() if e_de_loja(user) else set()))
            if 'vendas.lancar' not in user._vendas_chaves:
                user._vendas_chaves |= _chaves_da_equipe(user)
    return set(user._vendas_chaves)


def pode(user, chave):
    return chave in chaves_de(user)


def pode_no_template(user):
    """As chaves com "_" no lugar do ponto, para ``{% if vd_pode.vendas_lancar %}``."""
    saida = {c.replace('.', '_'): True for c in chaves_de(user)}
    saida['acessos'] = is_superadmin(user)
    try:
        from .painel_acesso import pode_ver
        saida['painel_ver'] = pode_ver(user)
    except Exception:  # noqa: BLE001 — o menu nunca cai por causa do Painel
        saida['painel_ver'] = is_superadmin(user)
    return saida


def can_access_vendas(user) -> bool:
    return pode(user, 'modulo.ver')


def pode_lancar_venda(user) -> bool:
    return pode(user, 'vendas.lancar')


def ve_rede(user) -> bool:
    return pode(user, 'rede.ver')


def exige(*chaves):
    """Barra a view se a pessoa não tem nenhuma das chaves (JSON para quem chamou por fetch)."""
    def decorador(view):
        @wraps(view)
        def _view(request, *args, **kwargs):
            u = request.user
            if not any(pode(u, c) for c in chaves):
                aviso = 'Esta parte de Vendas não está liberada para o seu usuário.'
                if (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                        or 'application/json' in request.headers.get('Accept', '')
                        or request.content_type == 'application/json'):
                    return JsonResponse({'ok': False, 'erro': aviso, 'erros': [aviso]}, status=403)
                messages.error(request, aviso)
                return redirect('vendas:dashboard' if can_access_vendas(u) else 'home')
            return view(request, *args, **kwargs)
        return _view
    return decorador


def so_superadmin(view):
    """Só o SUPERADMIN, por enquanto: Painel Diário, Parciais e a esteira da Auditoria D-1 (13/12/2026).

    Quem não é volta para /vendas/ com o aviso (ou recebe 403 em JSON, se chamou por fetch).
    """
    @wraps(view)
    def _view(request, *args, **kwargs):
        u = request.user
        if not is_superadmin(u):
            aviso = 'Por enquanto, só o SUPERADMIN abre esta parte de Vendas.'
            if (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                    or request.headers.get('X-Painel-Parcial')
                    or 'application/json' in request.headers.get('Accept', '')
                    or request.content_type == 'application/json'):
                return JsonResponse({'ok': False, 'erro': aviso, 'erros': [aviso]}, status=403)
            messages.error(request, aviso)
            return redirect('vendas:dashboard' if can_access_vendas(u) else 'home')
        return view(request, *args, **kwargs)
    return _view


def vendas_do_usuario(user, qs):
    """Recorta o queryset para o que a pessoa pode ver.

    Sem "Ver a rede inteira", enxerga a venda em que ela é o vendedor **ou**
    foi quem lançou — quem digita a venda de outro precisa conferir o que digitou.
    O gerente enxerga também as da loja dele e o coordenador as das lojas da
    carteira (29/12/2026, ``equipe.lojas_abaixo``). Ver não é editar: editar e
    excluir continuam só do SUPERADMIN.
    """
    if ve_rede(user):
        return qs
    from .equipe import lojas_abaixo
    return qs.filter(Q(vendedor=user) | Q(created_by=user) | Q(loja_id__in=lojas_abaixo(user)))
