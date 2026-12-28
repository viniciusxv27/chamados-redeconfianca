"""Contagem LVUT por bipagem e Centro de Recuperação LVUT (30/11/2026). Regras em ``lvut.py``."""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import lvut
from .models import ContagemEstoque, ContagemLVUT, DivergenciaLVUT, LeituraLVUT
from .permissoes import exige_acesso, pode_gerir, tem_varias_lojas
from .views import _leva_loja, _loja_escolhida, _pode_marcar


def _painel(loja, user, ancora='raEstoque'):
    return reverse('rotina_adm:painel') + _leva_loja(user, loja) + f'#{ancora}'


def _corpo(request):
    if request.content_type == 'application/json':
        try:
            return json.loads(request.body or b'{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
    return request.POST


def _contagem_da_pessoa(request, contagem_id):
    contagem = get_object_or_404(ContagemLVUT.objects.select_related('loja', 'iniciada_por'), pk=contagem_id)
    return contagem, _pode_marcar(request.user, contagem.loja)


@login_required
@exige_acesso()
@require_POST
def lvut_iniciar(request):
    """Começa (ou retoma) a contagem LVUT de uma categoria da loja: a lista sai do SAP."""
    loja = _loja_escolhida(request)
    if loja is None or not _pode_marcar(request.user, loja):
        messages.error(request, 'Você só conta o estoque da sua loja.')
        return redirect(_painel(loja, request.user))
    categoria = request.POST.get('categoria') or ''
    minha = lvut.aberta_de(request.user)
    if minha and (minha.loja_id, minha.categoria) != (loja.id, categoria):
        messages.error(request, f'Você tem uma contagem em andamento ({minha.get_categoria_display()} · '
                                f'{minha.loja.name}): finalize antes de começar outra.')
        return redirect('rotina_adm:lvut_contagem', minha.id)
    contagem, erro = lvut.iniciar(loja, categoria, request.user)
    if erro:
        messages.error(request, erro)
        return redirect(_painel(loja, request.user))
    return redirect('rotina_adm:lvut_contagem', contagem.id)


@login_required
@exige_acesso()
def lvut_retomar(request):
    """Destino do popup: a contagem em andamento de quem está preso nela."""
    minha = lvut.aberta_de(request.user)
    if minha:
        return redirect('rotina_adm:lvut_contagem', minha.id)
    return redirect('rotina_adm:painel')


@login_required
@exige_acesso()
def lvut_contagem(request, contagem_id):
    contagem, pode = _contagem_da_pessoa(request, contagem_id)
    if not pode:
        messages.error(request, 'Esta contagem é de outra loja.')
        return redirect('rotina_adm:painel')
    leituras = list(LeituraLVUT.objects.filter(contagem=contagem).select_related('lido_por'))
    return render(request, 'rotina_adm/lvut_contagem.html', {
        'c': contagem, 'aba': 'painel', 'gestor': pode_gerir(request.user), 'loja': contagem.loja,
        'varias_lojas': tem_varias_lojas(request.user),
        'totais': lvut.totais(contagem), 'aberta': contagem.status == ContagemLVUT.ABERTA,
        'dados': {'esperado': contagem.esperado, 'leituras': [lvut.leitura_json(l) for l in leituras]},
        'divergencias': (list(contagem.resultado.itens_divergentes.all()) if contagem.resultado_id else []),
        'painel_url': _painel(contagem.loja, request.user, 'raRecuperacao'),
    })


@login_required
@exige_acesso()
@require_POST
def lvut_bipar(request, contagem_id):
    """Um bip = uma linha gravada na hora (o rascunho da contagem)."""
    contagem, pode = _contagem_da_pessoa(request, contagem_id)
    if not pode:
        return JsonResponse({'ok': False, 'erro': 'Esta contagem é de outra loja.'}, status=403)
    resposta = lvut.bipar(contagem, _corpo(request).get('codigo'), request.user)
    resposta.update({'ok': True, 'totais': lvut.totais(contagem)})
    resposta.pop('item', None)
    return JsonResponse(resposta)


@login_required
@exige_acesso()
@require_POST
def lvut_desfazer(request, contagem_id):
    contagem, pode = _contagem_da_pessoa(request, contagem_id)
    if not pode:
        return JsonResponse({'ok': False, 'erro': 'Esta contagem é de outra loja.'}, status=403)
    lido = str(_corpo(request).get('leitura') or '')
    feito = lido.isdigit() and lvut.desfazer(contagem, int(lido))
    leituras = [lvut.leitura_json(l) for l in LeituraLVUT.objects.filter(contagem=contagem).select_related('lido_por')]
    return JsonResponse({'ok': bool(feito), 'erro': '' if feito else 'Não deu para desfazer este bip.',
                         'totais': lvut.totais(contagem), 'leituras': leituras})


@login_required
@exige_acesso()
def lvut_estado(request, contagem_id):
    """Os bips gravados (outro aparelho contando junto, ou a volta da conexão)."""
    contagem, pode = _contagem_da_pessoa(request, contagem_id)
    if not pode:
        return JsonResponse({'ok': False, 'erro': 'Esta contagem é de outra loja.'}, status=403)
    leituras = [lvut.leitura_json(l) for l in LeituraLVUT.objects.filter(contagem=contagem).select_related('lido_por')]
    return JsonResponse({'ok': True, 'status': contagem.status, 'totais': lvut.totais(contagem), 'leituras': leituras})


@login_required
@exige_acesso()
@require_POST
def lvut_finalizar(request, contagem_id):
    contagem, pode = _contagem_da_pessoa(request, contagem_id)
    if not pode:
        messages.error(request, 'Esta contagem é de outra loja.')
        return redirect('rotina_adm:painel')
    resultado, erro = lvut.finalizar(contagem.id, request.user)
    if erro:
        messages.error(request, erro)
    elif resultado.divergencias:
        messages.success(request, f'Contagem de {resultado.get_categoria_display()} finalizada com '
                                  f'{resultado.divergencias} divergência(s): trate cada uma no Centro de Recuperação LVUT.')
    else:
        messages.success(request, f'Contagem de {resultado.get_categoria_display()} finalizada: bateu tudo!')
    return redirect(_painel(contagem.loja, request.user, 'raRecuperacao' if resultado and resultado.divergencias else 'raEstoque'))


@login_required
@exige_acesso()
@require_POST
def recuperacao_resolver(request):
    """Centro de Recuperação LVUT: resolve um item divergente, regulariza uma contagem antiga ou localiza por bip."""
    acao = request.POST.get('acao') or ''
    if acao == 'localizar':
        loja = _loja_escolhida(request)
        if loja is None or not _pode_marcar(request.user, loja):
            messages.error(request, 'Você só trata as divergências da sua loja.')
            return redirect(_painel(loja, request.user, 'raRecuperacao'))
        div, fechou, msg = lvut.localizar(loja, request.POST.get('codigo'), request.user)
        (messages.success if div else messages.error)(request, msg + (' Contagem regularizada!' if fechou else ''))
        return redirect(_painel(loja, request.user, 'raRecuperacao'))
    if acao == 'contagem':
        contagem = get_object_or_404(ContagemEstoque.objects.select_related('loja'), pk=request.POST.get('contagem') or 0)
        if not _pode_marcar(request.user, contagem.loja):
            messages.error(request, 'Você só trata as divergências da sua loja.')
        else:
            erro = lvut.regularizar_contagem(contagem, request.POST.get('regularizacao'), request.user)
            (messages.error if erro else messages.success)(request, erro or
                f'Divergências de {contagem.get_categoria_display()} regularizadas: conquista recuperada!')
        return redirect(_painel(contagem.loja, request.user, 'raRecuperacao'))
    div = get_object_or_404(DivergenciaLVUT.objects.select_related('contagem__loja'), pk=request.POST.get('divergencia') or 0)
    loja = div.contagem.loja
    if not _pode_marcar(request.user, loja):
        messages.error(request, 'Você só trata as divergências da sua loja.')
    else:
        fechou, erro = lvut.resolver(div, request.POST.get('resolucao'), request.POST.get('observacao'), request.user)
        if erro:
            messages.error(request, erro)
        else:
            messages.success(request, f'{div.nome or div.codigo}: resolvido.' + (
                f' Todas as divergências de {div.contagem.get_categoria_display()} resolvidas: contagem regularizada!'
                if fechou else ''))
    return redirect(_painel(loja, request.user, 'raRecuperacao'))
