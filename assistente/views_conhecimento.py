"""Telas do conhecimento da Rede (Confi.IA): /assistente/conhecimento/.

O painel é da gestão (SUPERADMIN + AcessoAcervoGestao): para os outros é 404, então nem o ``ler_pagina`` do
assistente alcança o acervo por esta porta. A página de uma ficha abre para o consultor só se a ficha estiver
aprovada, para consultor e vigente — é o link que o assistente cita na resposta.
"""
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import conhecimento as con
from .comum import Invalido
from .models import AcessoAcervoGestao, FichaConhecimento as F, FonteConhecimento

ABAS = ('fichas', 'fontes', 'acessos')


def _gestao(request):
    if not con.e_gestao(request.user):
        raise Http404


def _data(valor):
    valor = (valor or '').strip()
    if not valor:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(valor, fmt).date()
        except ValueError:
            continue
    raise Invalido(f'Data inválida: {valor}.')


@login_required
def painel(request):
    _gestao(request)
    aba = request.GET.get('aba') if request.GET.get('aba') in ABAS else 'fichas'
    ctx = {'aba': aba, 'e_super': con.e_superadmin(request.user), 'STATUS': F.STATUS, 'CONFERENCIAS': F.CONFERENCIAS,
           'PUBLICOS': F.PUBLICOS}
    if aba == 'fichas':
        qs = F.objects.all()
        q, status, conf, publico = (request.GET.get(k, '').strip() for k in ('q', 'status', 'conferencia', 'publico'))
        if not status:
            qs = qs.exclude(status=F.SUBSTITUIDA)
        elif status != 'TODAS':
            qs = qs.filter(status=status)
        if conf:
            qs = qs.filter(conferencia=conf)
        if publico:
            qs = qs.filter(publico=publico)
        fichas = list(qs.order_by('status', 'titulo'))
        if q:
            termos = con._termos(q)
            fichas = con.buscar_fichas(termos, fichas, 200) if termos else fichas
        contagem = dict(F.objects.values_list('status').annotate(n=Count('id')))
        ctx.update(fichas=fichas, filtro={'q': q, 'status': status, 'conferencia': conf, 'publico': publico},
                   contagem=[(k, rot, contagem.get(k, 0)) for k, rot in F.STATUS],
                   consultaveis=con.consultaveis().count())
    elif aba == 'fontes':
        ctx['fontes'] = (FonteConhecimento.objects.annotate(n=Count('trechos')).order_by('-ativa', 'tipo', 'titulo'))
    else:
        if not ctx['e_super']:
            raise Http404
        ctx['acessos'] = AcessoAcervoGestao.objects.select_related('user', 'liberado_por').order_by('user__first_name')
    return render(request, 'assistente/conhecimento/painel.html', ctx)


@login_required
def ficha(request, pk):
    f = get_object_or_404(F, pk=pk)
    if not con.pode_ver_ficha(request.user, f):
        raise Http404
    gestao = con.e_gestao(request.user)
    ctx = {'f': f, 'gestao': gestao, 'CONFERENCIAS': [c for c in F.CONFERENCIAS if c[0] != F.PENDENTE],
           'PUBLICOS': F.PUBLICOS}
    if gestao:
        ctx.update(versoes=con.historico(f), conferencias=f.conferencias.select_related('autor'),
                   restritos=con.termos_restritos(f'{f.titulo} {f.orientacao} {f.excecoes}'))
    else:
        ctx['orientacao'] = con._sem_fatores(f.orientacao)
        ctx['excecoes'] = con._sem_fatores(f.excecoes)
    return render(request, 'assistente/conhecimento/ficha.html', ctx)


def _campos(post):
    return {
        'titulo': post.get('titulo', '').strip()[:200], 'orientacao': post.get('orientacao', '').strip(),
        'termos': post.get('termos', '').strip()[:500], 'fonte': post.get('fonte', '').strip()[:300],
        'publico': post.get('publico') if post.get('publico') in dict(F.PUBLICOS) else F.CONSULTOR,
        'vigencia_inicio': _data(post.get('vigencia_inicio')), 'vigencia_fim': _data(post.get('vigencia_fim')),
        'excecoes': post.get('excecoes', '').strip(),
    }


@login_required
@require_POST
def ficha_salvar(request, pk=None):
    """Sem pk: ficha nova. Rascunho: edita no lugar. Publicada: vira versão nova (a anterior fica no histórico)."""
    _gestao(request)
    try:
        dados = _campos(request.POST)
        motivo = request.POST.get('motivo', '').strip()
        if pk is None:
            chave = con.chave_normal(request.POST.get('chave', ''))
            if not chave:
                raise Invalido('Informe a chave (produto / regra / região / canal).')
            if F.objects.filter(chave=chave).exists():
                raise Invalido('Já existe ficha com essa chave: abra a ficha e crie uma versão nova.')
            if not dados['titulo'] or not dados['orientacao']:
                raise Invalido('Tema e orientação são obrigatórios.')
            f = F.objects.create(chave=chave, origem='Manual', criada_por=request.user, motivo=motivo, **dados)
        else:
            atual = get_object_or_404(F, pk=pk)
            if atual.status == F.RASCUNHO:
                for k, v in dados.items():
                    setattr(atual, k, v)
                if motivo:
                    atual.motivo = motivo
                atual.save()
                f = atual
            else:
                f = con.nova_versao(atual, dados, request.user, motivo)
        if request.POST.get('publicar'):
            con.publicar(f, request.user)
            messages.success(request, f'Ficha "{f.titulo}" (v{f.versao}) publicada.')
        else:
            messages.success(request, f'Ficha "{f.titulo}" (v{f.versao}) salva em revisão.')
        return redirect('assistente:conhecimento_ficha', pk=f.pk)
    except Invalido as exc:
        messages.error(request, str(exc))
        return redirect(request.META.get('HTTP_REFERER') or 'assistente:conhecimento')


@login_required
@require_POST
def ficha_acao(request, pk):
    _gestao(request)
    f = get_object_or_404(F, pk=pk)
    acao = request.POST.get('acao')
    try:
        if acao == 'publicar':
            con.publicar(f, request.user, vigencia_inicio=_data(request.POST.get('vigencia_inicio')))
            messages.success(request, 'Ficha publicada.')
        elif acao == 'retirar':
            con.retirar(f, request.user, request.POST.get('motivo', ''))
            messages.success(request, 'Ficha retirada da consulta (fica no histórico).')
        elif acao == 'conferir':
            con.registrar_conferencia(f, request.POST.get('resultado'), request.POST.get('publicacao', ''), request.user,
                                      data_publicacao=_data(request.POST.get('data_publicacao')),
                                      link=request.POST.get('link', ''), observacao=request.POST.get('observacao', ''))
            messages.success(request, 'Conferência no Vivo Ligado registrada.')
        else:
            raise Invalido('Ação desconhecida.')
    except Invalido as exc:
        messages.error(request, str(exc))
    return redirect('assistente:conhecimento_ficha', pk=f.pk)


@login_required
@require_POST
def publicar_lote(request):
    """Publica as fichas marcadas. Quem não tem início de vigência recebe a data informada no lote."""
    _gestao(request)
    try:
        inicio = _data(request.POST.get('vigencia_inicio'))
    except Invalido as exc:
        messages.error(request, str(exc))
        return redirect('assistente:conhecimento')
    feitas, erros = 0, []
    for f in F.objects.filter(pk__in=request.POST.getlist('ficha'), status__in=[F.RASCUNHO, F.CONFLITO]):
        try:
            con.publicar(f, request.user, vigencia_inicio=f.vigencia_inicio or inicio)
            feitas += 1
        except Invalido as exc:
            erros.append(f'{f.titulo}: {exc}')
    if feitas:
        messages.success(request, f'{feitas} ficha(s) publicada(s).')
    for e in erros[:8]:
        messages.error(request, e)
    if not feitas and not erros:
        messages.info(request, 'Marque as fichas em revisão que quer publicar.')
    return redirect('assistente:conhecimento')


@login_required
@require_POST
def importar(request):
    """SUPERADMIN: sobe o Acervo_Gestao e/ou o pacote Confi.IA (.zip). Texto igual é pulado."""
    if not con.e_superadmin(request.user):
        raise Http404
    arquivos = request.FILES.getlist('pacote')
    if not arquivos:
        messages.error(request, 'Escolha o .zip do acervo.')
        return redirect('/assistente/conhecimento/?aba=fontes')
    try:
        r = con.importar([a.read() for a in arquivos if a.size <= 60 * 1024 * 1024], autor=request.user)
    except Exception as exc:  # noqa: BLE001 — zip quebrado vira aviso
        messages.error(request, f'Não consegui ler o pacote: {exc}')
        return redirect('/assistente/conhecimento/?aba=fontes')
    messages.success(request, f'Importado: {r["fontes_novas"]} fonte(s) nova(s), {r["fontes_atualizadas"]} atualizada(s), '
                              f'{r["fontes_iguais"]} igual(is), {r["trechos"]} trecho(s) e {r["fichas_novas"]} ficha(s) '
                              'nova(s) em revisão.')
    return redirect('/assistente/conhecimento/?aba=fontes')


@login_required
@require_POST
def acessos(request):
    """SUPERADMIN: quem mais vê o acervo da gestão."""
    if not con.e_superadmin(request.user):
        raise Http404
    from users.models import User
    if request.POST.get('remover'):
        AcessoAcervoGestao.objects.filter(pk=request.POST['remover']).delete()
        messages.success(request, 'Acesso removido.')
    else:
        busca = request.POST.get('pessoa', '').strip()
        achados = list(User.objects.filter(is_active=True).filter(
            Q(email__iexact=busca) | Q(username__iexact=busca) | Q(pk=busca if busca.isdigit() else 0))[:2])
        if len(achados) != 1:
            messages.error(request, 'Não achei essa pessoa: use o e-mail, o usuário ou o id do cadastro.')
        else:
            AcessoAcervoGestao.objects.get_or_create(user=achados[0], defaults={'liberado_por': request.user})
            messages.success(request, f'{achados[0].get_full_name() or achados[0].username} agora vê o acervo da gestão.')
    return redirect('/assistente/conhecimento/?aba=acessos')
