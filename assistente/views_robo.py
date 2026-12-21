"""Telas do robô de conteúdos (21/12/2026): configurações do SUPERADMIN e o feed de novidades.

* /assistente/conhecimento/configuracoes/ — acesso do Conteúdos Vivo (a senha é digitada aqui, guardada cifrada e nunca
  volta para a tela), horários, Testar acesso, Fazer varredura, Pausar/Retomar e Revogar; Trade Marketing igual, sem
  senha. Só o SUPERADMIN; para os outros é 404.
* /assistente/novidades/ — o feed para todo mundo (o que fala de remuneração só para o SUPERADMIN), com filtros e o
  detalhe de cada novidade ("o que mudou" e "Perguntar ao assistente"). Abrir a lista marca como lidas (o número do
  menu zera).

Desde 21/12/2026 a lista tem cara de blog, inspirada no portal do Conteúdos Vivo: carrossel de destaques, atalhos por
seção, blocos de matérias por assunto (capa desenhada com o ícone da seção — o robô não guarda as imagens da fonte) e a
lateral com busca, Confi.IA, Tabela de Preços, "Acaba em breve" e "Mais recentes". Filtrar (seção, tipo, fonte, busca)
ou pedir "todas" vira a lista corrida, paginada.
"""
import re
import zlib
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from . import conhecimento as con, robo_conteudos as rc
from .models import FichaConhecimento, ItemConteudo, Novidade, RoboConteudo, VarreduraConteudo, VerificacaoFicha

ROTULO_TIPO = dict(Novidade.TIPOS)
COR_TIPO = {Novidade.NOVO: 'nv-novo', Novidade.ATUALIZADO: 'nv-atualizado', Novidade.FUTURO: 'nv-futuro',
            Novidade.ENCERRADO: 'nv-encerrado'}


# Ícone da capa: primeiro pela seção; seção genérica ("Outros", vazia) olha o título. Ordem importa (IC1 antes de
# "serviço", "ofertas" antes de "móvel").
ICONES = (
    (r'\bic1\b|servico', 'fa-headset'), (r'\bic2\b|produto', 'fa-box-open'), (r'\bic3\b|qualidade', 'fa-medal'),
    (r'\bic4\b|experiencia', 'fa-heart'), (r'\bic5\b|procedimento', 'fa-list-check'),
    (r'\bic6\b|bonifica|campanha', 'fa-trophy'), (r'aparelho|smartphone|celular|iphone|galaxy', 'fa-mobile-screen-button'),
    (r'oferta|lamina|preco', 'fa-tags'), (r'\bpops?\b', 'fa-clipboard-list'), (r'processo', 'fa-diagram-project'),
    (r'se liga|alerta', 'fa-bolt'), (r'saiba', 'fa-lightbulb'), (r'\btv\b|televis', 'fa-tv'),
    (r'fixa|fibra|banda larga|ultravelocidade|internet', 'fa-wifi'), (r'movel|chip|\b5g\b', 'fa-signal'),
    (r'alavanca', 'fa-rocket'), (r'enxoval|territorio|vitrine|\bvm\b', 'fa-store'), (r'manua|guia|book', 'fa-book-open'),
    (r'b2b|empresa', 'fa-briefcase'), (r'argument', 'fa-comments'), (r'semana|novidade', 'fa-newspaper'),
)
SECOES_GENERICAS = {'', 'outros', 'outro', 'geral'}
POR_BLOCO, BLOCOS, NO_CARROSSEL, RECENTES, POR_PAGINA = 4, 6, 5, 6, 20


def icone_da_secao(secao, titulo=''):
    """O ícone (Font Awesome) da capa de uma matéria."""
    alvos = [con.normalizar(secao or '')]
    if alvos[0].strip() in SECOES_GENERICAS:
        alvos = [con.normalizar(titulo or '')]
    for alvo in alvos:
        for padrao, icone in ICONES:
            if re.search(padrao, alvo):
                return icone
    return 'fa-newspaper'


def capa_da_secao(secao):
    """Uma das 4 capas (gradientes), sempre a mesma para a mesma seção."""
    return f'nv-capa-{zlib.crc32(con.normalizar(secao or "").encode()) % 4 + 1}'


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
        n.etiqueta = n.secao or n.fonte_rotulo
        n.icone = icone_da_secao(n.secao, n.titulo)
        n.capa = capa_da_secao(n.secao or n.fonte_rotulo)
        n.imagem = reverse('assistente:novidade_imagem', args=[n.pk]) if (n.item.extra or {}).get('imagem') else ''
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
def _secoes(base):
    """Os atalhos por seção: a que tem mais novidades primeiro."""
    contagem = base.order_by().values_list('secao').annotate(n=Count('id')).order_by('-n', 'secao')
    return [{'nome': secao, 'n': n, 'icone': icone_da_secao(secao), 'capa': capa_da_secao(secao)}
            for secao, n in contagem if secao]


def _lateral(user, base):
    """O que a lateral do blog mostra em toda página: "Mais recentes" e "Acaba em breve"."""
    hoje = timezone.localdate()
    acaba = (base.exclude(tipo=Novidade.ENCERRADO).filter(item__vigencia_fim__gte=hoje,
                                                         item__vigencia_fim__lte=hoje + timedelta(days=7),
                                                         item__substituido=False)
             .order_by('item__vigencia_fim', '-publicada_em'))
    vistos, acaba_unicas = set(), []
    for n in acaba[:20]:
        if n.item_id not in vistos:
            vistos.add(n.item_id)
            acaba_unicas.append(n)
    return {'recentes': novidades_para_tela(user, base[:RECENTES]),
            'acaba': novidades_para_tela(user, acaba_unicas[:5])}


def _carrossel(base):
    """Até 5: os destaques das últimas 2 semanas e, para completar, as mais recentes (encerrada não entra)."""
    vivas = base.exclude(tipo=Novidade.ENCERRADO)
    escolhidas = list(vivas.filter(destaque=True, publicada_em__gte=timezone.now() - timedelta(days=14))[:NO_CARROSSEL])
    if len(escolhidas) < NO_CARROSSEL:
        escolhidas += list(vivas.exclude(pk__in=[n.pk for n in escolhidas])[:NO_CARROSSEL - len(escolhidas)])
    return escolhidas


def _blocos(user, base):
    """Os blocos por assunto: a seção com a publicação mais recente primeiro, 4 matérias em cada."""
    ordem, quantas = [], {}
    for secao, n in (base.order_by().values_list('secao').annotate(n=Count('id'))):
        quantas[secao] = n
    for secao in base.values_list('secao', flat=True)[:400]:
        if secao not in ordem:
            ordem.append(secao)
        if len(ordem) >= BLOCOS:
            break
    blocos = []
    for secao in ordem:
        posts = novidades_para_tela(user, base.filter(secao=secao)[:POR_BLOCO])
        nome = secao or (posts[0].fonte_rotulo if posts else 'Outros')
        blocos.append({'secao': secao, 'nome': nome, 'n': quantas.get(secao, len(posts)), 'posts': posts,
                       'icone': icone_da_secao(secao, posts[0].titulo if posts else '')})
    return blocos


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
    filtrado = any((tipo in ROTULO_TIPO, fonte in dict(RoboConteudo.FONTES), secao, q))
    pagina = Paginator(qs, POR_PAGINA).get_page(request.GET.get('pagina'))
    inicio = not filtrado and request.GET.get('ver') != 'todas' and pagina.number == 1
    if secao:
        titulo = secao
    elif q:
        titulo = f'Busca: {q}'
    elif tipo in ROTULO_TIPO:
        titulo = {'NOVO': 'Novas', 'ATUALIZADO': 'Atualizadas', 'FUTURO': 'Começam em breve',
                  'ENCERRADO': 'Encerradas'}[tipo]
    else:
        titulo = 'Todas as novidades'
    ctx = {'inicio': inicio, 'pagina': pagina, 'titulo_lista': titulo, 'filtrado': filtrado,
           'novidades': [] if inicio else novidades_para_tela(request.user, list(pagina)),
           'carrossel': novidades_para_tela(request.user, _carrossel(base)) if inicio else [],
           'blocos': _blocos(request.user, base) if inicio else [],
           'secoes': _secoes(base), 'total': base.count(),
           'filtro': {'tipo': tipo, 'fonte': fonte, 'secao': secao, 'q': q},
           'TIPOS': Novidade.TIPOS, 'FONTES': RoboConteudo.FONTES,
           'contagem': dict(base.order_by().values_list('tipo').annotate(n=Count('id'))),
           'e_super': con.e_superadmin(request.user), 'gestao': con.e_gestao(request.user),
           'ultima': ItemConteudo.objects.order_by('-visto_em').values_list('visto_em', flat=True).first()}
    if inicio:
        ctx.update(_lateral(request.user, base))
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
        **_lateral(request.user, rc.novidades_visiveis(request.user).exclude(pk=n.pk)),
        'n': n, 'item': item, 'outras': outras, 'gestao': gestao, 'e_super': con.e_superadmin(request.user),
        'pergunta': f'{n.titulo}: o que diz e como fica no atendimento?',
        'documento': item.fonte_conhecimento_id if gestao and item.fonte_conhecimento_id and (
            not item.restrito or con.e_superadmin(request.user)) else None})


@login_required
def novidade_imagem(request, pk):
    """A capa guardada pelo robô (o que é só do SUPERADMIN continua só dele)."""
    n = get_object_or_404(rc.novidades_visiveis(request.user), pk=pk)
    caminho = (n.item.extra or {}).get('imagem') or ''
    if not caminho.startswith(rc.PASTA_IMAGENS):
        raise Http404
    try:
        arquivo = default_storage.open(caminho, 'rb')
    except Exception:  # noqa: BLE001 — sumiu do armazenamento: a tela fica com a capa desenhada
        raise Http404
    resposta = FileResponse(arquivo, content_type='image/jpeg')
    resposta['Cache-Control'] = 'private, max-age=604800'
    return resposta
