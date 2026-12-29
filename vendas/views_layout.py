"""``/vendas/organizar/``: o que aparece na abertura de /vendas/ para quem está abaixo (29/12/2026). As regras de quem
decide o quê estão em ``layout_inicio``."""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from . import layout_inicio as lay
from .permissions import exige


@login_required
@exige('modulo.ver')
@require_http_methods(['GET', 'POST'])
def organizar(request):
    dados = lay.quem_edita(request.user)
    if dados is None:
        raise PermissionDenied('A abertura de Vendas é organizada pelo gerente, pelo coordenador e pelo SUPERADMIN.')
    nivel, papeis = dados[0], dados[1]
    papel = request.POST.get('papel') or request.GET.get('papel') or papeis[0]
    if papel not in papeis:
        raise PermissionDenied('Você não organiza a tela desse cargo.')
    if request.method == 'POST':
        try:
            blocos = json.loads(request.POST.get('blocos') or '[]')
        except ValueError:
            blocos = []
        try:
            padrao = request.POST.get('padrao') == '1'
            lay.salvar(request.user, papel, blocos, request.POST.get('ordem_travada') == '1', padrao)
            nome = lay.PAPEL_NOME[papel].lower()
            messages.success(request, f'A tela do {nome} voltou ao padrão.' if padrao else f'Tela do {nome} salva. Vale na próxima vez que ele abrir Vendas.')
        except lay.LayoutInvalido as erro:
            messages.error(request, str(erro))
        return redirect(f'{reverse("vendas:organizar")}?papel={papel}')
    alcance = {lay.REDE: 'a rede inteira', lay.COORDENADOR: 'as lojas da sua carteira', lay.GERENTE: 'a sua loja'}[nivel]
    return render(request, 'vendas/organizar.html', {
        'aba': 'vendas', 'e': lay.para_editar(request.user, papel), 'papel': papel, 'papel_nome': lay.PAPEL_NOME[papel], 'alcance': alcance,
        'papeis': [(p, lay.PAPEL_NOME[p]) for p in papeis]})
