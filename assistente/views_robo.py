"""Telas do robô de conteúdos (21/12/2026): configurações do SUPERADMIN e o feed de novidades.

* /assistente/conhecimento/configuracoes/ — acesso do Conteúdos Vivo (a senha é digitada aqui, guardada cifrada e nunca
  volta para a tela), horários, Testar acesso, Fazer varredura, Pausar/Retomar e Revogar; Trade Marketing igual, sem
  senha. Só o SUPERADMIN; para os outros é 404.
* /assistente/novidades/ — o feed para todo mundo (o que fala de remuneração só para o SUPERADMIN), com filtros e o
  detalhe de cada novidade ("o que mudou" e "Perguntar ao assistente"). Abrir a lista marca como lidas (o número do
  menu zera).

Desde 21/12/2026 a lista tem cara de blog, inspirada no portal do Conteúdos Vivo: carrossel de destaques, atalhos por
seção, blocos de matérias por assunto e a lateral com busca, Confi.IA, Tabela de Preços, "Acaba em breve" e "Mais
recentes". Filtrar (seção, tipo, fonte, busca) ou pedir "todas" vira a lista corrida, paginada.

E é o espelho da fonte (pedido de 21/12/2026: "tornar a aba Novidades o espelho do conteudos, trazendo tudo"): a lista
mostra todos os conteúdos que estão valendo (não só as novidades, que viram o selo Novo/Atualizado do cartão), e cada
um tem a sua página (/assistente/novidades/conteudo/<pk>/) com capa, texto inteiro com as imagens, anexos, datas, quem
publicou, tags e, no Trade Marketing, o arquivo na tela. Imagens e arquivos saem pelo portal, só para quem pode ver o
conteúdo; para quem não é SUPERADMIN, conteúdo que fala de fator ou remuneração vem só em texto, sem a frase.
"""
import re
import zlib
from collections import Counter
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from . import conhecimento as con, espelho as esp, manuais, robo_conteudos as rc, trade_marketing as tmk
from .models import BannerConteudo, FichaConhecimento, FonteConhecimento, ItemConteudo, Novidade, RoboConteudo, VarreduraConteudo, VerificacaoFicha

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
JANELA_DO_SELO = timedelta(days=15)        # o cartão leva Novo/Atualizado enquanto a novidade tem até 15 dias
ORDEM = (F('publicado_em').desc(nulls_last=True), F('primeira_vez_em').desc(), F('pk').desc())
_SHA = re.compile(r'[0-9a-f]{40}')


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


def _olho(alvo, item):
    """O olhinho do cartão (só o SUPERADMIN o vê). ``olho_avisa``: fechada pela regra, abrir pede confirmação."""
    alvo.olho_pk, alvo.olho_aberto = item.pk, not item.restrito
    alvo.olho_avisa = item.restrito and not (item.extra or {}).get('olho')
    alvo.olho_por = (item.extra or {}).get('olho_por') or ''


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
        n.url = reverse('assistente:novidade', args=[n.pk])
        n.selo, n.quando = n.get_tipo_display(), n.publicada_em
        _olho(n, n.item)
        n.vigencia_inicio, n.vigencia_fim = n.item.vigencia_inicio, n.item.vigencia_fim
        saida.append(n)
    return saida


def itens_visiveis(user):
    """Os conteúdos que esta pessoa pode abrir (o que fala de remuneração ou é para proprietários só para o SUPERADMIN)."""
    qs = ItemConteudo.objects.select_related('robo')
    return qs if con.e_superadmin(user) else qs.filter(restrito=False)


def no_ar(qs):
    """Só o que está valendo: nem encerrado, nem substituído, nem fora da fonte."""
    return qs.filter(substituido=False, faltas__lt=rc.FALTAS_PARA_ENCERRAR).exclude(vigente=False)


def _leve(qs):
    return qs.defer('conteudo', 'html')


def itens_para_tela(user, itens):
    """Os conteúdos como cartão do blog (mesmos campos do cartão da novidade)."""
    itens = list(itens)
    inteiro, hoje = con.e_superadmin(user), timezone.localdate()
    recentes = {}
    if itens:
        qs = Novidade.objects.filter(item_id__in=[i.pk for i in itens],
                                     publicada_em__gte=timezone.now() - JANELA_DO_SELO).order_by('-publicada_em')
        for nv in (qs if inteiro else qs.filter(restrita=False)).only('id', 'item_id', 'tipo', 'o_que_mudou',
                                                                     'destaque', 'publicada_em'):
            recentes.setdefault(nv.item_id, nv)
    for i in itens:
        nv = recentes.get(i.pk)
        i.url = reverse('assistente:conteudo', args=[i.pk])
        i.texto_resumo = i.resumo if inteiro else con._sem_fatores(i.resumo)
        if i.texto_resumo.strip().rstrip('.').lower() == i.titulo.strip().rstrip('.').lower():
            i.texto_resumo = ''
        i.novidade, i.tipo = nv, nv.tipo if nv else ''
        i.texto_mudou = (nv.o_que_mudou if inteiro else con._sem_fatores(nv.o_que_mudou)) if nv else ''
        if nv:
            i.selo, i.cor = ROTULO_TIPO.get(nv.tipo, ''), COR_TIPO.get(nv.tipo, '')
        elif i.vigente is False or i.faltas >= rc.FALTAS_PARA_ENCERRAR:
            i.selo, i.cor = 'Encerrado', 'nv-encerrado'
        elif i.vigencia_inicio and i.vigencia_inicio > hoje:
            i.selo, i.cor = 'Futuro', 'nv-futuro'
        else:
            i.selo, i.cor = '', ''
        i.fonte_rotulo = i.robo.get_fonte_display()
        i.etiqueta = i.secao or i.fonte_rotulo
        i.icone = icone_da_secao(i.secao, i.titulo)
        i.capa = capa_da_secao(i.secao or i.fonte_rotulo)
        i.imagem = reverse('assistente:conteudo_capa', args=[i.pk]) if (i.extra or {}).get('imagem') else ''
        i.restrita = i.restrito
        _olho(i, i)
        i.destaque = i.secao in rc.SECOES_DESTAQUE or bool(nv and nv.destaque)
        i.quando = i.publicado_em or timezone.localtime(i.primeira_vez_em).date()
    return itens


# ---------------------------------------------------------------------------
# Configurações
# ---------------------------------------------------------------------------
def _pops(r):
    """As POPs e as páginas de manuais no ar, com os anexos de cada uma (24/12/2026: a tela só contava matérias, e parecia
    que o robô não lia as POPs)."""
    if r.fonte != rc.VIVO:
        return None
    de_manuais = Q(secao__in=manuais.SECOES)
    for slug in manuais.MATERIAS:
        de_manuais |= Q(chave__endswith=f'/{slug}')
    itens = list(r.itens.filter(de_manuais, faltas__lt=rc.FALTAS_PARA_ENCERRAR, substituido=False)
                 .only('id', 'chave', 'titulo', 'secao', 'so_metadados', 'html', 'extra').order_by('titulo'))
    if not itens:
        return None
    lista = manuais.anexos_por_materia(itens)
    return {'lista': lista, 'pops': sum(i.secao in manuais.SECOES for i in itens),
            'anexos': sum(len(x['lidos']) for x in lista), 'faltam': sum(len(x['faltam']) for x in lista)}


def _painel(r):
    varreduras = list(r.varreduras.select_related('pedida_por')[:8])
    for v in varreduras:
        v.leu = rc.o_que_leu(v)
    return {'pops': _pops(r), 'r': r, 'proxima': rc.proxima_leitura(r), 'horarios': ', '.join(rc.horarios(r)),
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
        if acao in ('salvar', 'salvar_tudo'):
            erros = rc.guardar(r, request.POST, request.user)
            for e in erros:
                messages.error(request, e)
            if not erros:
                messages.success(request, f'Configuração do {r.get_fonte_display()} salva.')
                if acao == 'salvar_tudo':
                    varredura, aviso = rc.pedir_varredura(fonte, request.user, tudo=True)
                    (messages.success if varredura else messages.warning)(request, aviso)
        elif acao == 'testar':
            certo, detalhe = rc.testar_acesso(r)
            (messages.success if certo else messages.error)(request, detalhe)
        elif acao in ('varrer', 'varrer_tudo'):
            varredura, aviso = rc.pedir_varredura(fonte, request.user, tudo=acao == 'varrer_tudo')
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
           'enviados': FonteConhecimento.objects.filter(ativa=True, caminho__startswith='Envios/')
                                         .order_by('-importada_em')[:5], 'VIVO_ABERTO': FonteConhecimento.VIVO,
           'verificadas': verificacoes, 'em_revisao': FichaConhecimento.objects.filter(
               status=FichaConhecimento.RASCUNHO).count()}
    return render(request, 'assistente/conhecimento/configuracoes.html', ctx)


@login_required
def configuracoes_situacao(request):
    _so_superadmin(request)
    return JsonResponse(rc.situacao())


# ---------------------------------------------------------------------------
# Novidades (o espelho)
# ---------------------------------------------------------------------------
def _secoes(base):
    """Os atalhos por seção: a que tem mais conteúdos primeiro."""
    contagem = base.order_by().values_list('secao').annotate(n=Count('id')).order_by('-n', 'secao')
    return [{'nome': secao, 'n': n, 'icone': icone_da_secao(secao), 'capa': capa_da_secao(secao)}
            for secao, n in contagem if secao]


URL_VSHOW = 'https://vshow.terra.com.br/'


def _e_vshow(banner):
    """Imagem do VShow: a rota #/categoria/vshow/... ou, no Vivo em Pauta, o vídeo ao vivo (stream .m3u8, que o navegador
    não toca)."""
    link = (banner.link or '').lower()
    return 'vshow' in f'{link} {banner.titulo}'.lower() or (
        banner.tipo == BannerConteudo.PAUTA and ('stream.mux.com' in link or '.m3u8' in link))


def _slug_da_rota(link):
    return rc.rota_do_link(link)[1]


def _itens_por_slug(qs, slugs):
    """{slug: conteúdo}. O portal abre a mesma matéria por mais de uma categoria: vale o fim da rota."""
    filtro, itens = Q(), {}
    for slug in slugs:
        filtro |= Q(chave__endswith=f'/post/{slug}')
    if slugs:
        # select_related(None): "robo" adiado pelo only() e seguido pelo select_related juntos dão FieldError
        for i in qs.filter(filtro).select_related(None).only(
                'id', 'chave', 'restrito', 'extra', 'publicado_em', 'vigencia_fim', 'vigente', 'substituido').order_by('pk'):
            itens.setdefault(i.chave.rsplit('/post/', 1)[-1], i)
    return itens


BANNER_VELHO = timedelta(days=30)
_PERIODO_NA_ROTA = re.compile(r'(\d{8})-a-(\d{8})(?!\d)')


def _passou(slug, item, hoje=None):
    """O banner do carrossel já é antigo? O portal deixa no ar a arte de campanha que acabou (22/12/2026). Conta como
    antigo: o período escrito no endereço terminou, a matéria encerrou ou foi publicada há mais de 30 dias. Sem data
    nenhuma, não dá para dizer: continua."""
    hoje = hoje or timezone.localdate()
    achado = _PERIODO_NA_ROTA.search(slug or '')
    if achado:
        try:
            return datetime.strptime(achado.group(2), '%d%m%Y').date() < hoje
        except ValueError:
            pass
    if item is None:
        return False
    if item.substituido or item.vigente is False or (item.vigencia_fim and item.vigencia_fim < hoje):
        return True
    return bool(item.publicado_em) and item.publicado_em < hoje - BANNER_VELHO


def banners_para_tela(user, tipos=None, pk=None):
    """Os banners do portal que esta pessoa pode ver, com a imagem e para onde levam. Banner que leva a conteúdo restrito
    (ou que fala de fator no nome) é só do SUPERADMIN; o que leva a uma matéria que temos abre a página dela aqui."""
    qs = BannerConteudo.objects.filter(ativo=True, robo__fonte=rc.VIVO).exclude(imagem='')
    if tipos:
        qs = qs.filter(tipo__in=tipos)
    if pk is not None:
        qs = qs.filter(pk=pk)
    banners = list(qs.order_by('tipo', 'ordem', 'pk')[:30])
    slugs = {x for x in (_slug_da_rota(b.link) for b in banners) if x}
    itens = _itens_por_slug(ItemConteudo.objects.filter(robo__fonte=rc.VIVO), slugs)
    inteiro, saida, com_vshow = con.e_superadmin(user), [], set()
    for b in banners:
        slug = _slug_da_rota(b.link)
        item = itens.get(slug)
        liberada = bool(item) and (item.extra or {}).get('olho') == rc.OLHO_ABERTO     # o olhinho da matéria manda
        b.restrita = bool(item and item.restrito) or bool(con._RESTRITO.search(con.normalizar(
            f'{b.titulo} {slug.replace("-", " ")}'))) or not liberada and (
            con.fala_de_proprietarios(b.titulo, slug) or con.fala_de_ic_do_dono(b.titulo, slug))
        if item:
            _olho(b, item)
        if b.restrita and not inteiro:
            continue
        if pk is None and b.tipo == BannerConteudo.PRINCIPAL and _passou(slug, item):
            continue
        b.item_id = item.pk if item else None
        b.url_imagem = reverse('assistente:novidade_banner', args=[b.pk])
        vshow = _e_vshow(b)
        # O portal deixa no ar as imagens dos episódios antigos do VShow: em cada bloco fica só a primeira, que é a do
        # mais recente (22/12/2026). Pedida pelo endereço (pk), a imagem de qualquer uma continua abrindo.
        if vshow and pk is None:
            if b.tipo in com_vshow:
                continue
            com_vshow.add(b.tipo)
        # sem "www" o certificado do portal não vale e o navegador barra a página
        fora = URL_VSHOW if vshow else re.sub(r'^https?://conteudosvivo\.com\.br', 'https://www.conteudosvivo.com.br', b.link)
        b.destino = reverse('assistente:conteudo', args=[item.pk]) if item and not vshow else fora
        b.fora = bool(b.destino) and (vshow or not item)
        b.alt = b.titulo or b.get_tipo_display()
        saida.append(b)
    return saida


def _lateral(user, base):
    """O que a lateral do blog mostra: os banners do informativo e do Vivo em Pauta, "Mais recentes" e "Acaba em
    breve"."""
    hoje = timezone.localdate()
    acaba = _leve(base.filter(vigencia_fim__gte=hoje, vigencia_fim__lte=hoje + timedelta(days=7))) \
        .order_by('vigencia_fim', *ORDEM)
    return {'recentes': itens_para_tela(user, _leve(base).order_by(*ORDEM)[:RECENTES]),
            'acaba': itens_para_tela(user, acaba[:5]),
            'banners_lateral': banners_para_tela(user, (BannerConteudo.INFORMATIVO, BannerConteudo.PAUTA))}


_PUBLICO_NO_TITULO = re.compile(r'\s+[-–]\s+(propriet[aá]rios?|parceiros? lojas?|lojas?|estoque avan[cç]ado|consultores|gest[aã]o)\s*$', re.I)


def _assunto(titulo):
    """O título sem o público do fim ("… - Proprietários", "… - Parceiro Lojas"): a mesma notícia sai uma vez só."""
    return con.normalizar(_PUBLICO_NO_TITULO.sub('', titulo or '')).strip()


def _carrossel(base, banners=()):
    """Até 5: os destaques das últimas 2 semanas e, para completar, os mais recentes (com foto primeiro). Matéria
    publicada há mais de 30 dias não entra, nem a que já aparece como banner ou repete o assunto de outra (22/12/2026)."""
    base = base.exclude(publicado_em__lt=timezone.localdate() - BANNER_VELHO)
    com_banner = [b.item_id for b in banners if b.item_id]
    vistos = {_assunto(t) for t in base.model.objects.filter(pk__in=com_banner).values_list('titulo', flat=True)}
    base = base.exclude(pk__in=com_banner)
    destaques = (Novidade.objects.filter(destaque=True, publicada_em__gte=timezone.now() - timedelta(days=14))
                 .exclude(tipo=Novidade.ENCERRADO).values_list('item_id', flat=True))
    escolhidos = []
    for fila in (base.filter(pk__in=list(destaques[:50])), base.filter(extra__has_key='imagem'), base):
        if len(escolhidos) >= NO_CARROSSEL:
            break
        for i in _leve(fila).order_by(*ORDEM)[:NO_CARROSSEL * 6]:
            assunto = _assunto(i.titulo)
            if assunto not in vistos and len(escolhidos) < NO_CARROSSEL:
                vistos.add(assunto)
                escolhidos.append(i)
    return escolhidos


def _blocos(user, base):
    """Os blocos por assunto: a seção com a publicação mais recente primeiro, 4 conteúdos em cada."""
    quantas = dict(base.order_by().values_list('secao').annotate(n=Count('id')))
    ordem = []
    for secao in base.order_by(*ORDEM).values_list('secao', flat=True)[:800]:
        if secao not in ordem:
            ordem.append(secao)
        if len(ordem) >= BLOCOS:
            break
    blocos = []
    for secao in ordem:
        posts = itens_para_tela(user, _leve(base.filter(secao=secao)).order_by(*ORDEM)[:POR_BLOCO])
        nome = secao or (posts[0].fonte_rotulo if posts else 'Outros')
        blocos.append({'secao': secao, 'nome': nome, 'n': quantas.get(secao, len(posts)), 'posts': posts,
                       'icone': icone_da_secao(secao, posts[0].titulo if posts else '')})
    return blocos


def _por_tipo(visiveis, base, tipo):
    agora, hoje = timezone.now(), timezone.localdate()
    if tipo == Novidade.ENCERRADO:
        return visiveis.filter(substituido=False).filter(Q(vigente=False) | Q(faltas__gte=rc.FALTAS_PARA_ENCERRAR))
    if tipo == Novidade.FUTURO:
        return base.filter(vigencia_inicio__gt=hoje)
    ids = Novidade.objects.filter(tipo=tipo, publicada_em__gte=agora - JANELA_DO_SELO).values('item_id')
    return base.filter(pk__in=ids)


@login_required
def novidades(request):
    """Novidades é o espelho do Conteúdos Vivo; o Trade Marketing Leste tem a página dele (trade_marketing)."""
    user = request.user
    tipo, fonte, secao, q = (request.GET.get(k, '').strip()[:120] for k in ('tipo', 'fonte', 'secao', 'q'))
    if fonte == RoboConteudo.TRADE_MARKETING:          # o filtro antigo "De onde veio: Trade" leva à página nova
        resto = request.GET.copy()
        resto.pop('fonte', None)
        return redirect(reverse('assistente:trade_marketing') + (f'?{resto.urlencode()}' if resto else ''))
    visiveis = itens_visiveis(user).filter(robo__fonte=RoboConteudo.CONTEUDOS_VIVO)
    base = no_ar(visiveis)
    qs = _por_tipo(visiveis, base, tipo) if tipo in ROTULO_TIPO else base
    if secao:
        qs = qs.filter(secao=secao)
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(resumo__icontains=q) | Q(conteudo__icontains=q))
    filtrado = any((tipo in ROTULO_TIPO, secao, q))
    pagina = Paginator(_leve(qs).order_by(*ORDEM), POR_PAGINA).get_page(request.GET.get('pagina'))
    inicio = not filtrado and request.GET.get('ver') != 'todas' and pagina.number == 1
    if secao:
        titulo = secao
    elif q:
        titulo = f'Busca: {q}'
    elif tipo in ROTULO_TIPO:
        titulo = {'NOVO': 'Novos', 'ATUALIZADO': 'Atualizados', 'FUTURO': 'Começam em breve',
                  'ENCERRADO': 'Encerrados'}[tipo]
    else:
        titulo = 'Todos os conteúdos'
    banners_topo = banners_para_tela(user, (BannerConteudo.PRINCIPAL,)) if inicio else []
    carrossel = itens_para_tela(user, _carrossel(base, banners_topo)) if inicio else []
    ctx = {'inicio': inicio, 'pagina': pagina, 'titulo_lista': titulo, 'filtrado': filtrado,
           'novidades': [] if inicio else itens_para_tela(user, list(pagina)),
           'carrossel': carrossel, 'banners_topo': banners_topo, 'n_banners': len(banners_topo),
           'total_slides': len(banners_topo) + len(carrossel),
           'blocos': _blocos(user, base) if inicio else [],
           'secoes': _secoes(base), 'total': base.count(),
           'filtro': {'tipo': tipo, 'secao': secao, 'q': q},
           'TIPOS': Novidade.TIPOS,
           'contagem': {k: _por_tipo(visiveis, base, k).count() for k in ROTULO_TIPO},
           'e_super': con.e_superadmin(user), 'gestao': con.e_gestao(user),
           'ultima': ItemConteudo.objects.filter(robo__fonte=RoboConteudo.CONTEUDOS_VIVO).order_by('-visto_em')
           .values_list('visto_em', flat=True).first()}
    if inicio:
        ctx.update(_lateral(user, base))
    rc.marcar_lidas(user)
    return render(request, 'assistente/novidades/lista.html', ctx)


@login_required
def trade_marketing(request):
    """A página do Trade Marketing Leste: os materiais que estão valendo, por seção, território e busca."""
    user = request.user
    visiveis = itens_visiveis(user).filter(robo__fonte=RoboConteudo.TRADE_MARKETING)
    base = no_ar(visiveis)
    tipo, secao, territorio, q = (request.GET.get(k, '').strip()[:120] for k in ('tipo', 'secao', 'territorio', 'q'))
    qs = _por_tipo(visiveis, base, tipo) if tipo in ROTULO_TIPO else base
    if secao:
        qs = qs.filter(secao=secao)
    if territorio:
        qs = qs.filter(extra__territorio=territorio)
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(resumo__icontains=q) | Q(conteudo__icontains=q))
    pagina = Paginator(_leve(qs).order_by(*ORDEM), POR_PAGINA).get_page(request.GET.get('pagina'))
    territorios = Counter(t for t in base.values_list('extra__territorio', flat=True) if isinstance(t, str) and t)
    ctx = {'pagina': pagina, 'itens': itens_para_tela(user, list(pagina)), 'secoes': _secoes(base),
           'territorios': sorted(territorios.items(), key=lambda x: (x[0] == 'Geral', x[0])), 'total': base.count(),
           'filtro': {'tipo': tipo, 'secao': secao, 'territorio': territorio, 'q': q},
           'filtrado': any((tipo in ROTULO_TIPO, secao, territorio, q)), 'TIPOS': Novidade.TIPOS,
           'contagem': {k: _por_tipo(visiveis, base, k).count() for k in ROTULO_TIPO},
           'e_super': con.e_superadmin(user), 'na_trade': True, 'busca_url': reverse('assistente:trade_marketing'),
           'ultima': ItemConteudo.objects.filter(robo__fonte=RoboConteudo.TRADE_MARKETING).order_by('-visto_em')
           .values_list('visto_em', flat=True).first(),
           **_lateral(user, base)}
    return render(request, 'assistente/novidades/trade.html', ctx)


# -- a página de um conteúdo ---------------------------------------------------
def _fala_de_fator(item, user):
    """Para quem não é SUPERADMIN: o texto fala de fator ou remuneração? (então vem só o texto, sem a frase)"""
    return not con.e_superadmin(user) and bool(con._RESTRITO.search(con.normalizar(
        f'{item.conteudo or ""} {item.titulo} {item.resumo}')))


def _bloqueia_fator(texto):
    return bool(con._RESTRITO.search(con.normalizar(texto or '')))


def _sem_fator_no_trecho(texto):
    return con._sem_fatores(texto) if _bloqueia_fator(texto) else texto


def _html_da_pessoa(item, fator):
    """O HTML guardado, limpo de novo na hora; para quem não pode ver fator, sem os blocos que falam dele."""
    if not fator:
        return esp.limpar_html(item.html)
    return esp.limpar_html(item.html, filtro=_sem_fator_no_trecho, bloquear=_bloqueia_fator)


def _midias_permitidas(item, user):
    midias = _midias_do_item(item)
    if not midias or not _fala_de_fator(item, user):
        return midias
    return midias & set(re.findall(r'data-midia="([0-9a-f]{40})"', _html_da_pessoa(item, True)))


def _corpo(item):
    """(texto principal, [(nome, texto)]) do conteúdo guardado (sem o cabeçalho que o robô põe para a busca)."""
    c = item.conteudo or ''
    if item.robo.fonte == RoboConteudo.TRADE_MARKETING:
        if tmk.MARCA_PDF in c:
            return '', [('Texto do arquivo', c.split(tmk.MARCA_PDF + '\n', 1)[1].strip())]
        return (c.split('\n', 1)[1].strip() if item.chave == 'mural' and '\n' in c else ''), []
    corpo = c.split('\n\n', 1)[1] if '\n\n' in c else ''
    partes = re.split(r'(?:^|\n)### Anexo ([^\n]+)\n', corpo)
    return partes[0].strip(), [(f'Texto do anexo {partes[n]}', partes[n + 1].strip())
                               for n in range(1, len(partes) - 1, 2) if partes[n + 1].strip()]


def _arquivo_para_tela(item, a):
    url = reverse('assistente:conteudo_arquivo', args=[item.pk, a['sha']])
    tipo = a.get('tipo') or esp.tipo_do_arquivo(a.get('nome'))
    return {'nome': a.get('nome') or 'arquivo', 'tipo': tipo, 'icone': esp.icone_de(tipo), 'url': url,
            'url_ver': f'{url}?ver=1', 'tamanho': esp.tamanho_legivel(a.get('tamanho')), 'pdf': tipo == 'pdf',
            'imagem': tipo == 'imagem', 'ancora': f'nvPdf-{a["sha"][:12]}'}


def _e_pop(item):
    """POP do Conteúdos Vivo: a página fica com o texto principal e o botão que abre o documento da POP."""
    return item.robo.fonte == RoboConteudo.CONTEUDOS_VIVO and (item.secao or '').strip().upper() == 'POP'


def _e_pdf_do_trade(item):
    extra = item.extra or {}
    arquivo = extra.get('arquivo') if isinstance(extra.get('arquivo'), dict) else {}
    return item.robo.fonte == RoboConteudo.TRADE_MARKETING and (
        str(extra.get('formato') or '').upper() == 'PDF' or arquivo.get('tipo') == 'pdf')


def _valido(a):
    return isinstance(a, dict) and _SHA.fullmatch(a.get('sha') or '') and (a.get('caminho') or '').startswith(
        esp.PASTA_ARQUIVOS)


def _midias_do_item(item):
    extra = item.extra or {}
    return {s for s in list((extra.get('midias') or {}).values()) + list(extra.get('galeria') or [])
            if isinstance(s, str) and _SHA.fullmatch(s)}


def _arquivos_do_item(item):
    extra = item.extra or {}
    lista = [a for a in extra.get('arquivos') or [] if _valido(a)]
    if _valido(extra.get('arquivo')):
        lista.append(extra['arquivo'])
    return lista


def _data(valor):
    from .conteudos_vivo import data_de
    return data_de(valor) if valor else None


def espelho_para_tela(item, user):
    """Tudo o que a página do conteúdo mostra, já no recorte de quem está vendo."""
    extra, inteiro = item.extra or {}, con.e_superadmin(user)
    principal, textos = _corpo(item)
    fator = _fala_de_fator(item, user)
    saida = {'modo': 'nada', 'html': '', 'texto': '', 'textos': [], 'anexos': [], 'arquivo': None, 'galeria': [],
             'zip': [], 'autor': extra.get('autor') or '', 'tags': extra.get('tags') or [],
             'hora': extra.get('hora') or '', 'expira_em': _data(extra.get('expira_em')),
             'leitura_obrigatoria': bool(extra.get('leitura_obrigatoria')),
             'prazo_leitura': _data(extra.get('prazo_leitura')), 'informe': bool(extra.get('informe_comercial')),
             'canal': extra.get('canal') or '', 'territorio': extra.get('territorio') or '', 'fator': fator}
    if item.so_metadados:
        return saida
    midias = _midias_do_item(item)
    arquivos = [] if fator else _arquivos_do_item(item)       # PDF não dá para filtrar: fica com o SUPERADMIN
    url_midia = lambda sha: reverse('assistente:conteudo_midia', args=[item.pk, sha])  # noqa: E731
    pdfs = {a['sha'] for a in arquivos if (a.get('tipo') or esp.tipo_do_arquivo(a.get('nome'))) == 'pdf'}
    pop = _e_pop(item)

    def url_arquivo(sha):        # o link do texto para um PDF abre o leitor da própria página (na POP, outra aba)
        if sha in pdfs and not pop:
            return f'#nvPdf-{sha[:12]}'
        destino = reverse('assistente:conteudo_arquivo', args=[item.pk, sha])
        return f'{destino}?ver=1' if sha in pdfs else destino
    if item.html:
        rotas = set(re.findall(r'data-materia="([\w/-]+)"', item.html))
        se_liga = re.compile(r'href="https://(?:www\.)?conteudosvivo\.com\.br/_sys/portal/#/se-liga/([\w-]+)"'
                             r'(?: target="_blank" rel="noopener noreferrer")?')
        achados = _itens_por_slug(itens_visiveis(user).filter(robo=item.robo),
                                  {x.rsplit('/post/', 1)[-1] for x in rotas} | set(se_liga.findall(item.html)))
        destinos = {x: reverse('assistente:conteudo', args=[achados[x.rsplit('/post/', 1)[-1]].pk])
                    for x in rotas if x.rsplit('/post/', 1)[-1] in achados}
        html = esp.para_tela(_html_da_pessoa(item, fator), url_midia, url_arquivo, destinos.get, midias,
                             {a['sha'] for a in arquivos})
        html = se_liga.sub(lambda m: f'href="{reverse("assistente:conteudo", args=[achados[m.group(1)].pk])}"'
                           if m.group(1) in achados else m.group(0), html)
        saida.update(modo='html', html=mark_safe(html))  # noqa: S308 — HTML limpo pelo espelho (de novo, na hora)
    else:
        saida.update(modo='texto', texto=con._sem_fatores(principal) if fator else principal)
    # O texto tirado de um PDF (anexo do Conteúdos Vivo ou o arquivo PDF do Trade) não vai para a página: o PDF abre
    # ali mesmo. O texto segue na busca e no Confi.IA. Arquivo que não é PDF (PowerPoint, Word...) mostra o texto lido.
    trade_pdf = _e_pdf_do_trade(item)
    vivo = item.robo.fonte == RoboConteudo.CONTEUDOS_VIVO
    if not vivo and not trade_pdf:
        saida['textos'] = [{'nome': n, 'texto': con._sem_fatores(t) if fator else t} for n, t in textos]
    principal_arquivo = extra.get('arquivo') if (_valido(extra.get('arquivo')) and not fator) else None
    saida['anexos'] = [_arquivo_para_tela(item, a) for a in arquivos if a is not principal_arquivo]
    if principal_arquivo:
        saida['arquivo'] = _arquivo_para_tela(item, principal_arquivo)
        saida['zip'] = [n for n in extra.get('zip') or [] if isinstance(n, str)][:esp.MAX_NOMES_ZIP]
        saida['galeria'] = [url_midia(s) for s in extra.get('galeria') or [] if s in midias]
    if pop:                      # POP: só o texto principal e o botão "Abrir a POP" (sem leitor, lista nem aviso)
        documento = next((a for a in saida['anexos'] if a['pdf']), None)
        if documento:
            saida['pop'] = {'url': documento['url_ver'], 'fora': False}
        elif item.link:
            saida['pop'] = {'url': item.link, 'fora': True}
        saida['anexos'] = []
    saida['tem_pdf'] = any(a['pdf'] for a in saida['anexos']) or bool(saida['arquivo'] and saida['arquivo']['pdf'])
    if not fator and not pop:                # o PDF que o robô ainda não guardou: avisa que ele abre aqui depois da leitura
        if vivo and not arquivos and (textos or extra.get('anexos')):
            saida['pdf_pendente'] = len(extra.get('anexos') or []) or len(textos)
            saida['pendente_e_pdf'] = bool(textos)     # o texto do anexo só sai de PDF
        elif trade_pdf and not principal_arquivo:
            saida.update(pdf_pendente=1, pendente_e_pdf=True)
        if saida.get('pdf_pendente'):
            saida['proxima_leitura'] = rc.proxima_leitura(item.robo)
    return saida


def _pagina_do_conteudo(request, item, n, novidade=None):
    user = request.user
    gestao, e_super = con.e_gestao(user), con.e_superadmin(user)
    historico = rc.novidades_visiveis(user).filter(item=item)
    if novidade is not None:
        historico = historico.exclude(pk=novidade.pk)
    do_trade = item.robo.fonte == RoboConteudo.TRADE_MARKETING
    voltar = ({'url': reverse('assistente:trade_marketing'), 'nome': 'Trade Marketing Leste'} if do_trade
              else {'url': reverse('assistente:novidades'), 'nome': 'Novidades'})
    return render(request, 'assistente/novidades/detalhe.html', {
        **_lateral(user, no_ar(itens_visiveis(user)).filter(robo__fonte=item.robo.fonte).exclude(pk=item.pk)),
        'voltar': voltar, 'na_trade': do_trade, 'busca_url': voltar['url'],
        'n': n, 'item': item, 'esp': espelho_para_tela(item, user),
        'outras': novidades_para_tela(user, historico[:6]), 'gestao': gestao, 'e_super': e_super,
        'pergunta': f'{n.titulo}: o que diz e como fica no atendimento?',
        'documento': item.fonte_conhecimento_id if gestao and item.fonte_conhecimento_id and (
            not item.restrito or e_super) else None})


@login_required
def conteudo(request, pk):
    item = get_object_or_404(itens_visiveis(request.user), pk=pk)
    return _pagina_do_conteudo(request, item, itens_para_tela(request.user, [item])[0])


@login_required
@require_POST
def conteudo_olho(request, pk):
    """Abre a matéria para todos ou fecha (só o SUPERADMIN vê e mexe)."""
    _so_superadmin(request)
    aberto = request.POST.get('aberto') == '1'
    if rc.mudar_olho(pk, aberto, request.user) is None:
        raise Http404
    from vendas import ofertas
    ofertas.esquecer()                       # a matéria sai (ou volta) já nas ofertas do Painel
    return JsonResponse({'aberto': aberto})


@login_required
def novidade(request, pk):
    nv = get_object_or_404(rc.novidades_visiveis(request.user), pk=pk)
    n = novidades_para_tela(request.user, [nv])[0]
    return _pagina_do_conteudo(request, nv.item, n, novidade=nv)


def _servir(caminho, nome=None, mime=None, baixar=False):
    try:
        arquivo = default_storage.open(caminho, 'rb')
    except Exception:  # noqa: BLE001 — sumiu do armazenamento
        raise Http404
    resposta = FileResponse(arquivo, content_type=mime or esp.mime_de(nome or caminho), as_attachment=baixar,
                            filename=nome)
    resposta['Cache-Control'] = 'private, max-age=604800'
    resposta['X-Content-Type-Options'] = 'nosniff'
    return resposta


@login_required
def novidade_imagem(request, pk):
    """A capa guardada pelo robô (o que é só do SUPERADMIN continua só dele)."""
    n = get_object_or_404(rc.novidades_visiveis(request.user), pk=pk)
    caminho = (n.item.extra or {}).get('imagem') or ''
    if not caminho.startswith(rc.PASTA_IMAGENS):
        raise Http404
    return _servir(caminho, mime='image/jpeg')


@login_required
def novidade_banner(request, pk):
    """A imagem de um banner do portal, para quem pode ver o banner."""
    banner = next(iter(banners_para_tela(request.user, pk=pk)), None)
    if banner is None or not banner.imagem.startswith(rc.PASTA_IMAGENS):
        raise Http404
    return _servir(banner.imagem, mime='image/jpeg')


@login_required
def conteudo_capa(request, pk):
    item = get_object_or_404(itens_visiveis(request.user), pk=pk)
    caminho = (item.extra or {}).get('imagem') or ''
    if not caminho.startswith(rc.PASTA_IMAGENS):
        raise Http404
    return _servir(caminho, mime='image/jpeg')


@login_required
def conteudo_midia(request, pk, sha):
    """Uma imagem do texto (ou de dentro do ZIP) — só a que é deste conteúdo, para quem pode vê-lo."""
    if not _SHA.fullmatch(sha):
        raise Http404
    item = get_object_or_404(itens_visiveis(request.user), pk=pk)
    if item.so_metadados or sha not in _midias_permitidas(item, request.user):
        raise Http404
    return _servir(f'{rc.PASTA_IMAGENS}{sha}.jpg', mime='image/jpeg')


@login_required
def conteudo_arquivo(request, pk, sha):
    """Um anexo ou o arquivo do material: baixa (ou abre na tela com ?ver=1, só PDF e imagem)."""
    if not _SHA.fullmatch(sha):
        raise Http404
    item = get_object_or_404(itens_visiveis(request.user), pk=pk)
    if item.so_metadados or _fala_de_fator(item, request.user):
        raise Http404
    a = next((x for x in _arquivos_do_item(item) if x['sha'] == sha), None)
    if a is None:
        raise Http404
    na_tela = request.GET.get('ver') == '1' and (a.get('tipo') or esp.tipo_do_arquivo(a.get('nome'))) in ('pdf', 'imagem')
    return _servir(a['caminho'], nome=a.get('nome') or 'arquivo', baixar=not na_tela)
