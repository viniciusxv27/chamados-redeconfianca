"""/users/commission/coordenacoes/: o SUPERADMIN liga cada coordenação da planilha a quem coordena."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from . import coordenacoes as cc
from .commission_views import is_user_superadmin
from .models import CoordenacaoComercial, User


def _candidatos():
    """Quem pode ser ligado: ativos com cargo de coordenação ou no grupo COORDENADORES."""
    from django.db.models import Q
    return (User.objects.filter(is_active=True)
            .filter(Q(job_title__icontains='COORDENADOR') | Q(communication_groups__name__icontains='COORDENADORES'))
            .select_related('sector').distinct().order_by('first_name', 'last_name'))


@login_required
def commission_coordenacoes_view(request):
    if not is_user_superadmin(request.user):
        return HttpResponseForbidden('Só o SUPERADMIN liga as coordenações.')
    cc.garantir_coordenacoes()
    coordenacoes = list(CoordenacaoComercial.objects.select_related('coordenador', 'atualizado_por'))

    if request.method == 'POST':
        ids_validos = set(_candidatos().values_list('id', flat=True))
        mudou, erros = [], 0
        with transaction.atomic():
            for c in coordenacoes:
                if f'coord_{c.id}' not in request.POST:
                    continue
                bruto =(request.POST.get(f'coord_{c.id}') or '').strip()
                novo = int(bruto) if bruto.isdigit() else None
                if novo is not None and novo not in ids_validos and novo != c.coordenador_id:
                    messages.error(request, f'{c.nome}: escolha alguém da lista.')
                    erros += 1
                    continue
                if novo != c.coordenador_id:
                    c.coordenador_id = novo
                    c.atualizado_por = request.user
                    c.save(update_fields=['coordenador', 'atualizado_por', 'atualizado_em'])
                    mudou.append(c.nome)
        cc.limpar_cache()
        if mudou:
            messages.success(request, f'Ligação salva: {", ".join(mudou)}.')
        elif not erros:
            messages.info(request, 'Nada mudou.')
        return redirect('commission_coordenacoes')

    mapa = cc.mapa_pdv_coordenacao()
    pdvs = cc.pdvs_por_coordenacao()
    sugestoes = cc.sugestoes(pdvs)
    linhas = []
    for c in coordenacoes:
        chave = cc.normalizar(c.nome)
        sugerido = sugestoes.get(chave)
        linhas.append({
            'c': c, 'lojas': pdvs.get(chave, []),
            'sugerido': sugerido if sugerido and sugerido.id != c.coordenador_id else None,
        })
    sem_coordenacao = sorted(p for p, coord in mapa['pdvs'].items()
                             if cc.normalizar(coord) not in {cc.normalizar(c.nome) for c in coordenacoes})
    return render(request, 'users/commission_coordenacoes.html', {
        'linhas': linhas, 'candidatos': _candidatos(), 'versao_planilha': mapa['versao'],
        'sem_coordenacao': sem_coordenacao,
        'faltam': sum(1 for c in coordenacoes if not c.coordenador_id),
    })
