"""/vendas/acessos/ — o SUPERADMIN libera cada parte de Vendas, pessoa por pessoa ou para todas as lojas."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import redirect, render

from users.models import User

from . import slv
from . import painel_acesso as pa
from .models import AcessoVendas, LiberacaoLojas, LiberacaoPainel, RegistroAlteracao
from .permissions import FUNCOES, ROTULOS, chaves_das_lojas, completar, e_de_loja, is_superadmin

# O que a janela "Liberar para todas as lojas" já traz marcado.
PADRAO_LOJAS = {'modulo.ver', 'vendas.lancar'}


def _rotulos(chaves):
    return ', '.join(ROTULOS.get(c, c) for c in chaves) or '(nenhuma)'


def _salvar_lojas(request):
    """Liga, muda ou tira a liberação de Vendas para todas as lojas."""
    p = request.POST
    lib, _ = LiberacaoLojas.objects.get_or_create(pk=1)
    antes = _rotulos(lib.permissoes) if lib.ativo else '(sem acesso)'
    if p.get('remover'):
        lib.ativo, depois = False, '(sem acesso)'
        aviso = 'A liberação para todas as lojas foi tirada. Quem tem liberação própria continua entrando.'
    else:
        chaves = completar(p.getlist('permissoes'))
        if not chaves:
            messages.error(request, 'Marque ao menos uma função para liberar às lojas.')
            return
        lib.ativo, lib.permissoes, depois = True, chaves, _rotulos(chaves)
        aviso = f'Vendas liberado para todas as lojas: {depois}.'
    lib.concedido_por = request.user
    lib.save()
    slv.registrar_alteracoes('ACESSO', lib, [('permissoes', 'Funções', antes, depois)], request.user,
                             rotulo='Todas as lojas')
    messages.success(request, aviso)


def _rotulos_cargo(cargos):
    return ', '.join(pa.ROTULO_CARGO[c] for c in pa.CHAVES_CARGO if c in cargos) or '(só o SUPERADMIN)'


def _salvar_painel(request):
    """O Painel Diário e as Parciais por cargo: os marcados, todos de uma vez ou ninguém (17/12/2026)."""
    p = request.POST
    lib, nova = LiberacaoPainel.objects.get_or_create(pk=1)
    if nova:   # nada gravado = liberado para todos (28/12/2026)
        lib.cargos = list(pa.CHAVES_CARGO)
    antes = _rotulos_cargo(lib.cargos or [])
    if p.get('todos'):
        cargos = list(pa.CHAVES_CARGO)
    elif p.get('ninguem'):
        cargos = []
    else:
        cargos = [c for c in pa.CHAVES_CARGO if c in p.getlist('cargos')]
    lib.cargos, lib.concedido_por = cargos, request.user
    lib.save()
    cache.delete(pa.CHAVE_LIBERADOS)
    slv.registrar_alteracoes('ACESSO', lib, [('cargos', 'Painel Diário e Parciais', antes, _rotulos_cargo(cargos))], request.user,
                             rotulo='Painel Diário')
    if not cargos:
        messages.success(request, 'O Painel Diário e as Parciais voltaram a ser só do SUPERADMIN (e de quem tem a liberação própria).')
    elif len(cargos) == len(pa.CHAVES_CARGO):
        messages.success(request, 'Painel Diário e Parciais liberados para todos. Cada um vê o recorte do seu cargo.')
    else:
        messages.success(request, f'Painel Diário e Parciais liberados para: {_rotulos_cargo(cargos)}.')


@login_required
def acessos(request):
    if not is_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN define quem entra em Vendas.')
        return redirect('vendas:dashboard')
    if request.method == 'POST':
        p = request.POST
        if p.get('acao') == 'lojas':
            _salvar_lojas(request)
            return redirect('vendas:acessos')
        if p.get('acao') == 'painel':
            _salvar_painel(request)
            return redirect('vendas:acessos')
        pessoa = User.objects.select_related('sector').filter(
            pk=p.get('user') if (p.get('user') or '').isdigit() else None, is_active=True).first()
        if pessoa is None:
            messages.error(request, 'Escolha a pessoa.')
        elif is_superadmin(pessoa):
            messages.info(request, 'SUPERADMIN já tem Vendas inteiro.')
        elif p.get('remover'):
            a = AcessoVendas.objects.filter(user=pessoa).first()
            if chaves_das_lojas() and e_de_loja(pessoa):
                # Apagar a linha deixaria a pessoa com o acesso das lojas: para tirar, ela fica barrada.
                antes = 'barrado' if a and not a.ativo else (_rotulos(a.permissoes) if a else 'acesso das lojas')
                if a and not a.ativo:
                    a.delete()
                    depois, aviso = 'acesso das lojas', 'volta a ter o acesso liberado para todas as lojas.'
                else:
                    AcessoVendas.objects.update_or_create(
                        user=pessoa, defaults={'ativo': False, 'permissoes': [], 'concedido_por': request.user})
                    depois, aviso = 'barrado', 'não entra mais em Vendas, mesmo com as lojas liberadas.'
                slv.registrar_alteracoes('ACESSO', pessoa, [('permissoes', 'Funções', antes, depois)], request.user,
                                         rotulo=pessoa.get_full_name())
                messages.success(request, f'{pessoa.get_full_name()} {aviso}')
                return redirect('vendas:acessos')
            if a:
                slv.registrar_alteracoes('ACESSO', pessoa, [('permissoes', 'Funções', _rotulos(a.permissoes), '(sem acesso)')],
                                         request.user, rotulo=pessoa.get_full_name())
                a.delete()
            messages.success(request, f'{pessoa.get_full_name()} não entra mais em Vendas.')
        else:
            chaves = completar(p.getlist('permissoes'))
            if not chaves:
                messages.error(request, 'Marque ao menos uma função (ou use "Tirar acesso").')
            else:
                a, criado = AcessoVendas.objects.get_or_create(user=pessoa, defaults={'concedido_por': request.user})
                antes_chaves, antes_ativo = ([] if criado else list(a.permissoes or [])), (True if criado else a.ativo)
                a.permissoes, a.ativo = chaves, p.get('ativo', 'on') == 'on'
                a.observacao, a.concedido_por = (p.get('observacao') or '').strip()[:200], request.user
                a.save()
                slv.registrar_alteracoes('ACESSO', pessoa, [
                    ('permissoes', 'Funções', '(sem acesso)' if criado else _rotulos(antes_chaves), _rotulos(chaves)),
                    ('ativo', 'Situação', 'ativo' if antes_ativo else 'suspenso', 'ativo' if a.ativo else 'suspenso'),
                ], request.user, rotulo=pessoa.get_full_name())
                messages.success(request, f'Acesso de {pessoa.get_full_name()} salvo: {len(chaves)} função(ões).')
        return redirect('vendas:acessos')

    # Todo mundo ativo aparece (e quem tem liberação mesmo inativo), para o SUPERADMIN escolher qualquer um.
    acessos_ = {a.user_id: a for a in AcessoVendas.objects.select_related('concedido_por')}
    usuarios = (User.objects.filter(Q(is_active=True) | Q(id__in=list(acessos_))).select_related('sector')
                .order_by('first_name', 'last_name', 'username'))
    from quadro_hc.servicos import e_loja
    from users.models import Sector
    lib = LiberacaoLojas.objects.select_related('concedido_por').filter(pk=1).first()
    lib_painel = LiberacaoPainel.objects.select_related('concedido_por').filter(pk=1).first()
    cargos_painel = set(lib_painel.cargos or []) if lib_painel else set(pa.CHAVES_CARGO)   # nada gravado = todos
    das_lojas = chaves_das_lojas()
    lojas = {s.pk for s in Sector.objects.all() if e_loja(s)}
    pessoas, contagem = [], {'todos': 0, 'com': 0, 'sem': 0, 'super': 0}
    n_lojas, lojas_com_gente = 0, set()
    for u in usuarios:
        a = acessos_.get(u.id)
        de_loja = u.sector_id in lojas and u.is_active and not is_superadmin(u)
        if de_loja:
            n_lojas += 1
            lojas_com_gente.add(u.sector_id)
        pela_loja = bool(das_lojas and de_loja)
        if is_superadmin(u):
            grupo = 'super'
        elif a or pela_loja:
            grupo = 'com'
        else:
            grupo = 'sem'
        contagem['todos'] += 1
        contagem[grupo] += 1
        pessoas.append({'u': u, 'acesso': a, 'grupo': grupo, 'pela_loja': pela_loja,
                        'chaves': (set(a.permissoes or []) if a else set())
                        | (das_lojas if pela_loja and not (a and not a.ativo) else set())})
    return render(request, 'vendas/acessos.html', {
        'aba': 'acessos',
        'pessoas': pessoas,
        'contagem': contagem,
        'funcoes': FUNCOES,
        'liberacao': lib if lib and lib.ativo else None,
        'painel_cargos': [{'k': k, 'rot': r, 'desc': d, 'on': k in cargos_painel} for k, r, d in pa.CARGOS],
        'painel_lib': lib_painel if cargos_painel else None, 'painel_on': bool(cargos_painel),
        'painel_todos': cargos_painel >= set(pa.CHAVES_CARGO),
        'chaves_lojas': das_lojas or PADRAO_LOJAS,
        'n_pessoas_lojas': n_lojas, 'n_lojas': len(lojas_com_gente),
        'historico': RegistroAlteracao.objects.filter(tipo='ACESSO').select_related('usuario')[:40],
    })
