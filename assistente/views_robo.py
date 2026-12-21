"""Telas do robô de conteúdos (21/12/2026): configurações do SUPERADMIN e o feed de novidades.

* /assistente/conhecimento/configuracoes/ — acesso do Conteúdos Vivo (a senha é digitada aqui, guardada cifrada e nunca
  volta para a tela), horários, Testar acesso, Fazer varredura, Pausar/Retomar e Revogar; Trade Marketing igual, sem
  senha. Só o SUPERADMIN; para os outros é 404.
* /assistente/novidades/ — o feed para todo mundo (o que fala de remuneração só para o SUPERADMIN), com filtros e o
  detalhe de cada novidade ("o que mudou" e "Perguntar ao assistente"). Abrir a lista marca como lidas (o número do
  menu zera).
"""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import conhecimento as con, robo_conteudos as rc
from .models import FichaConhecimento, ItemConteudo, Novidade, RoboConteudo, VarreduraConteudo, VerificacaoFicha

ROTULO_TIPO = dict(Novidade.TIPOS)
COR_TIPO = {Novidade.NOVO: 'nv-novo', Novidade.ATUALIZADO: 'nv-atualizado', Novidade.FUTURO: 'nv-futuro',
            Novidade.ENCERRADO: 'nv-encerrado'}


def _so_superadmin(request):
    if not con.e_superadmin(request.user):
        raise Http404


def novidades_para_tela(user, novidades):
    """As novidades com o texto que esta pessoa pode ver (linha de fator sai para quem não é SUPERADMIN)."""
    inteiro = con.e_superadmin(user)
    saida = []
    for n in novidades:
        n.texto_resumo = n.resumo if inteiro else con._sem_fatores(n.resumo)
        if n.texto_resumo.strip().rstrip('.').lower() == n.titulo.strip().rstrip('.').lower():
            n.texto_resumo = ''          # resumo que só repete o título não aparece duas vezes
        n.texto_mudou = n.o_que_mudou if inteiro else con._sem_fatores(n.o_que_mudou)
        n.cor = COR_TIPO.get(n.tipo, '')
        n.fonte_rotulo = n.item.robo.get_fonte_display()
        saida.append(n)
    return saida


# ---------------------------------------------------------------------------
# Configurações
# ---------------------------------------------------------------------------
def _painel(r):
    varreduras = list(r.varreduras.select_related('pedida_por')[:8])
    return {'r': r, 'proxima': rc.proxima_leitura(r), 'horarios': ', '.join(rc.horarios(r)),
            'varreduras': varreduras, 'rodando': bool(r.rodando_desde and r.rodando_desde > timezone.now() - rc.TRAVA_VENCE),
            'contagem': sorted((r.contagem or {}).items(), key=lambda x: (-x[1], x[0])),
            'itens': r.itens.count(), 'no_ar': r.itens.filter(faltas__lt=rc.FALTAS_PARA_ENCERRAR, substituido=False)
            .exclude(vigente=False).count(),
            'novidades': Novidade.objects.filter(item__robo=r).count()}


@login_required
def configuracoes(request):
    _so_superadmin(request)
    if request.method == 'POST':
        fonte = request.POST.get('fonte')
        if fonte not in dict(RoboConteudo.FONTES):
            raise Http404
        r = rc.robo(fonte)
        acao = request.POST.get('acao')
        if acao == 'salvar':
            erros = rc.guardar(r, request.POST, request.user)
            for e in erros:
                messages.error(request, e)
            if not erros:
                messages.success(request, f'Configuração do {r.get_fonte_display()} salva.')
        elif acao == 'testar':
            certo, detalhe = rc.testar_acesso(r)
            (messages.success if certo else messages.error)(request, detalhe)
        elif acao == 'varrer':
            varredura, aviso = rc.pedir_varredura(fonte, request.user)
            (messages.success if varredura else messages.warning)(request, aviso)
        elif acao in ('pausar', 'retomar'):
            rc.mudar_agenda(r, acao == 'retomar', request.user)
            messages.success(request, 'Agenda ' + ('retomada.' if acao == 'retomar' else 'pausada: só lê pelo botão.'))
        elif acao == 'revogar':
            rc.revogar(r, request.user)
            messages.success(request, 'Senha apagada. O Conteúdos Vivo só volta a ser lido quando alguém digitar de novo.')
        return redirect(f'{reverse("assistente:conhecimento_config")}#{fonte.lower()}')
    from .views_conhecimento import _resumo_do_painel
    verificacoes = dict(VerificacaoFicha.objects.filter(ficha__status=FichaConhecimento.RASCUNHO)
                        .values_list('situacao').annotate(n=Count('id')))
    ctx = {'aba': 'config', 'gestao': True, 'e_super': True, 'resumo': _resumo_do_painel(),
           'vivo': _painel(rc.robo(rc.VIVO)), 'trade': _painel(rc.robo(rc.TRADE)), 'CANAIS': rc.CANAIS,
           'verificadas': verificacoes, 'em_revisao': FichaConhecimento.objects.filter(
               status=FichaConhecimento.RASCUNHO).count()}
    return render(request, 'assistente/conhecimento/configuracoes.html', ctx)


@login_required
def configuracoes_situacao(request):
    _so_superadmin(request)
    return JsonResponse(rc.situacao())


# ---------------------------------------------------------------------------
# Novidades
# ---------------------------------------------------------------------------
@login_required
def novidades(request):
    base = rc.novidades_visiveis(request.user)
    tipo, fonte, secao, q = (request.GET.get(k, '').strip()[:120] for k in ('tipo', 'fonte', 'secao', 'q'))
    qs = base
    if tipo in ROTULO_TIPO:
        qs = qs.filter(tipo=tipo)
    if fonte in dict(RoboConteudo.FONTES):
        qs = qs.filter(item__robo__fonte=fonte)
    if secao:
        qs = qs.filter(secao=secao)
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(resumo__icontains=q) | Q(o_que_mudou__icontains=q))
    pagina = Paginator(qs, 30).get_page(request.GET.get('pagina'))
    filtrado = any((tipo, fonte, secao, q))
    destaques = [] if filtrado or pagina.number > 1 else list(
        base.filter(destaque=True, publicada_em__gte=timezone.now() - timedelta(days=14))
        .exclude(tipo=Novidade.ENCERRADO)[:3])
    ids_destaque = {n.pk for n in destaques}
    ctx = {'pagina': pagina, 'novidades': novidades_para_tela(request.user, [n for n in pagina if n.pk not in ids_destaque]),
           'destaques': novidades_para_tela(request.user, destaques), 'filtro': {'tipo': tipo, 'fonte': fonte,
                                                                                'secao': secao, 'q': q},
           'TIPOS': Novidade.TIPOS, 'FONTES': RoboConteudo.FONTES,
           'secoes': list(base.order_by().values_list('secao', flat=True).distinct()),
           'contagem': dict(base.order_by().values_list('tipo').annotate(n=Count('id'))),
           'e_super': con.e_superadmin(request.user), 'gestao': con.e_gestao(request.user),
           'ultima': ItemConteudo.objects.order_by('-visto_em').values_list('visto_em', flat=True).first()}
    rc.marcar_lidas(request.user)
    return render(request, 'assistente/novidades/lista.html', ctx)


@login_required
def novidade(request, pk):
    n = get_object_or_404(rc.novidades_visiveis(request.user), pk=pk)
    n = novidades_para_tela(request.user, [n])[0]
    item = n.item
    gestao = con.e_gestao(request.user)
    outras = novidades_para_tela(request.user, rc.novidades_visiveis(request.user).filter(item=item).exclude(pk=n.pk)[:6])
    return render(request, 'assistente/novidades/detalhe.html', {
        'n': n, 'item': item, 'outras': outras, 'gestao': gestao, 'e_super': con.e_superadmin(request.user),
        'pergunta': f'{n.titulo}: o que diz e como fica no atendimento?',
        'documento': item.fonte_conhecimento_id if gestao and item.fonte_conhecimento_id and (
            not item.restrito or con.e_superadmin(request.user)) else None})
