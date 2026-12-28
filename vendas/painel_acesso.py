"""Quem abre o Painel Diário (/vendas/painel/) e as Parciais (/vendas/parciais/), e o que cada um enxerga (17/12/2026).

Pedido: "quando estiver liberado para os outros usuários, inclusive permita o SUPERADMIN liberar todos para verem, e
deve conseguir ser visto hierarquicamente, de acordo com o cargo da pessoa: Consultor, Gerente, Coordenador e Outros".

28/12/2026, "Pode Liberar 'Painel Diario' e 'Parciais' para todos": as duas telas seguem esta mesma regra e, enquanto o
SUPERADMIN não gravar outra coisa em /vendas/acessos/, os quatro cargos já entram.

- O SUPERADMIN vê tudo, sempre.
- Consultor, gerente e coordenador entram pelo cargo, mesmo sem acesso ao resto de Vendas (28/12/2026: "deve aparecer
  para Consultores, Gerentes e Coordenadores tirando o bloqueio"). "Outros" precisa entrar em Vendas (``modulo.ver``).
- Ele libera por cargo (``LiberacaoPainel``, o quadro "Painel Diário e Parciais" em /vendas/acessos/; as quatro = todo mundo) ou
  pessoa por pessoa (função ``painel.ver`` do ``AcessoVendas``). Acesso suspenso em Vendas barra as duas.
- O recorte sai do servidor e a URL não o alarga: consultor → o que ele vendeu; gerente → a loja; coordenador → as
  lojas da carteira; outros → a loja do setor principal, ou a rede para quem é de fora das lojas (escritório).
  "Ver a rede inteira" em Vendas dá a rede para o consultor e para quem é de loja.
- Conferência D-1 e Consultar Vendas mostram CPF/CNPJ: continuam só do SUPERADMIN.
"""
import hashlib
from functools import wraps

from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect

from . import indicadores as ind
from . import meu_resultado as mr
from .indicadores import Recorte
from .permissions import _acesso, can_access_vendas, e_de_loja, is_superadmin, pode, ve_rede

# (chave, rótulo, o que a pessoa vê)
CARGOS = [
    ('consultor', 'Consultor', 'Só o que ele vendeu: o painel já filtrado nele.'),
    ('gerente', 'Gerente', 'A loja dele, com os consultores.'),
    ('coordenador', 'Coordenador', 'As lojas da carteira dele (Quadro de HC).'),
    ('outros', 'Outros', 'Quem é de loja vê a loja; quem é do escritório vê a rede.'),
]
CHAVES_CARGO = [c for c, _r, _d in CARGOS]
DE_VENDA = {'consultor', 'gerente', 'coordenador'}   # entram sem "Ver módulo"
ROTULO_CARGO = {c: r for c, r, _d in CARGOS}
SO_SUPERADMIN = {'conferencia', 'consultar'}   # CPF/CNPJ venda a venda

CN, GERENTE, COORDENADOR, LOJA, REDE = 'cn', 'gerente', 'coordenador', 'loja', 'rede'


# O menu de Vendas pergunta em toda página do portal: liberação e cargo ficam no cache (a liberação sai ao salvar).
CHAVE_LIBERADOS = 'vendas:painel:cargos'


def cargos_liberados():
    def ler():
        from .models import LiberacaoPainel
        lib = LiberacaoPainel.objects.filter(pk=1).first()
        # sem linha gravada = todos; "Tirar de todos" grava a lista vazia
        return sorted(c for c in (lib.cargos or []) if c in CHAVES_CARGO) if lib else sorted(CHAVES_CARGO)
    try:
        return set(cache.get_or_set(CHAVE_LIBERADOS, ler, 300))
    except Exception:  # noqa: BLE001 — tabela não migrada noutro servidor
        return set()


def cargo(user):
    """consultor, gerente, coordenador ou outros — pela carteira, pela regra de gerente do Quadro de HC e pelo cargo."""
    if not hasattr(user, '_painel_cargo'):
        tit = hashlib.sha1((user.job_title or '').encode()).hexdigest()[:10]
        user._painel_cargo = cache.get_or_set(f'vendas:painel:cargo:{user.pk}:{user.sector_id}:{tit}',
                                              lambda: _cargo(user), 600)
    return user._painel_cargo


def _cargo(user):
    titulo = (user.job_title or '').upper()
    if mr._lojas_do_coordenador(user) or 'COORDENADOR DE VENDAS' in titulo:
        return 'coordenador'
    if mr._loja_do_gerente(user) or ('GERENTE' in titulo and e_de_loja(user)):
        return 'gerente'
    if 'CONSULTOR' in titulo:
        return 'consultor'
    return 'outros'


def pode_ver(user):
    if is_superadmin(user):
        return True
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if not hasattr(user, '_painel_pode'):
        a = _acesso(user)
        if a and not a.ativo:
            user._painel_pode = False
        elif pode(user, 'painel.ver'):
            user._painel_pode = True
        else:
            libs = cargos_liberados()
            entra = can_access_vendas(user)
            user._painel_pode = bool(libs) and ((entra and libs >= set(CHAVES_CARGO))   # nem pergunta o cargo
                                                or (cargo(user) in libs and (entra or cargo(user) in DE_VENDA)))
    return user._painel_pode


def escopo(user):
    """(papel, Recorte) do que a pessoa vê; Recorte ``None`` = não há o que mostrar (sem loja nem carteira)."""
    if not hasattr(user, '_painel_escopo'):
        user._painel_escopo = _escopo(user)
    return user._painel_escopo


def _escopo(user):
    if is_superadmin(user):
        return REDE, Recorte()
    c = cargo(user)
    if c == 'coordenador':
        carteira = mr._lojas_do_coordenador(user)
        return (COORDENADOR, Recorte(grupo=tuple(sorted(carteira)), nome='MINHA CARTEIRA')) if carteira else (COORDENADOR, None)
    if ve_rede(user):
        return REDE, Recorte()
    loja = ind.loja_do_setor().get(user.sector_id)
    if c == 'gerente':
        loja = mr._loja_do_gerente(user) or loja
        return GERENTE, (Recorte(loja=loja) if loja else None)
    if c == 'consultor':
        return CN, Recorte(cn=user.pk)
    if e_de_loja(user):
        return LOJA, (Recorte(loja=loja) if loja else None)
    return REDE, Recorte()


def recorte_pedido(user, ref, hoje, coord='', loja='', cn=0):
    """O recorte da URL sem sair do da pessoa. Devolve (Recorte, {coord, loja, cn} que valeram)."""
    from . import painel as pn
    papel, base = escopo(user)
    L = ind.lojas()
    if papel == REDE:
        coord = coord if coord in ind.coordenacoes() else ''
        loja = loja if loja in L and (not coord or L[loja]['coord'] == coord) else ''
        return Recorte(coord=coord, loja=loja, cn=cn), {'coord': coord, 'loja': loja, 'cn': cn}
    if papel == CN:
        return base, {'coord': '', 'loja': '', 'cn': 0}
    minhas = base.lojas()
    loja = loja if loja in minhas and len(minhas) > 1 else ''
    rec = Recorte(loja=loja) if loja else base
    if cn and cn in pn.Ctx(ref, rec, hoje=hoje).cn_ids:
        # CN de outra loja que vendeu aqui: só o que ele vendeu nas lojas de quem olha.
        return Recorte(cn=cn, grupo=tuple(rec.lojas())), {'coord': '', 'loja': loja, 'cn': cn}
    return rec, {'coord': '', 'loja': loja, 'cn': 0}


def recorte_das_parciais(user, pedido):
    """O recorte das Parciais dentro do da pessoa: ``pedido`` é o do "escopo" da URL; quem não vê a rede só troca de loja
    entre as suas, e o consultor não troca nada. Devolve (Recorte, se o pedido valeu)."""
    papel, base = escopo(user)
    if papel == REDE:
        return pedido, not pedido.vazio
    if pedido.loja and len(base.lojas()) > 1 and pedido.loja in base.lojas():
        return pedido, True
    return base, False


def paginas_das_parciais(user, paginas):
    """As páginas que fazem sentido: o consultor só tem a parcial dele, e quem é de uma loja não tem coordenação."""
    papel, _base = escopo(user)
    tira = {CN: {'coordenador', 'gerentes'}, GERENTE: {'coordenador'}, LOJA: {'coordenador'}}.get(papel, set())
    return [p for p in paginas if p[0] not in tira]


def filtros_da_pessoa(user, filtros):
    """Os filtros da página que fazem sentido para o recorte da pessoa (coordenação só para quem vê a rede)."""
    papel, base = escopo(user)
    if papel == REDE:
        return list(filtros)
    if papel == CN:
        return [f for f in filtros if f not in ('coord', 'loja', 'cn')]
    tira = {'coord'} | ({'loja'} if len(base.lojas()) <= 1 else set())
    return [f for f in filtros if f not in tira]


def exige_painel(view):
    """Barra quem não tem o Painel liberado (ou não tem loja/carteira para ver); JSON 403 para o fetch."""
    @wraps(view)
    def _view(request, *args, **kwargs):
        u = request.user
        aviso = None
        if not pode_ver(u):
            aviso = 'O Painel Diário e as Parciais não estão liberados para o seu usuário.'
        elif escopo(u)[1] is None:
            aviso = ('A sua carteira de lojas ainda não foi montada no Quadro de HC. Assim que ela for, o Painel Diário e as '
                     'Parciais abrem com as suas lojas.' if cargo(u) == 'coordenador'
                     else 'Não achamos a sua loja no cadastro. Fale com o SUPERADMIN.')
        if aviso:
            if (request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.headers.get('X-Painel-Parcial')
                    or 'application/json' in request.headers.get('Accept', '')):
                return JsonResponse({'ok': False, 'erro': aviso, 'erros': [aviso]}, status=403)
            messages.error(request, aviso)
            return redirect('vendas:dashboard' if can_access_vendas(u) else 'home')
        return view(request, *args, **kwargs)
    return _view
