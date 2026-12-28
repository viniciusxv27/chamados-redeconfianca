from datetime import date, timedelta
from functools import wraps

from django.contrib import messages as avisos
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import servicos as sv
from .models import DIAS, Configuracao, Envio, GestorEvidencias, Pedido
from .permissoes import e_gestor, e_superadmin

User = get_user_model()


def _so(teste):
    def decorador(view):
        @wraps(view)
        @login_required
        def envolto(request, *a, **k):
            if not teste(request.user):
                avisos.error(request, 'Você não tem acesso a esta parte das Evidências.')
                return redirect('evidencias:inicio')
            return view(request, *a, **k)
        return envolto
    return decorador


gestor, superadmin = _so(e_gestor), _so(e_superadmin)


def _base(request, aba, **ctx):
    return {'aba': aba, 'e_gestor': e_gestor(request.user), 'e_superadmin': e_superadmin(request.user), **ctx}


def _pedido_de(request, pk):
    """O pedido, se for da pessoa ou se ela gerencia; senão 404, sem dizer que existe."""
    p = get_object_or_404(Pedido.objects.select_related('colaborador', 'setor', 'gestor', 'avaliado_por'), pk=pk)
    if p.colaborador_id != request.user.pk and not e_gestor(request.user):
        raise Http404
    return p


@login_required
def inicio(request):
    """O que a pessoa precisa mandar. Quem só gerencia vai direto para o quadro."""
    meus = list(request.user.evidencias.annotate(
        nao_lidas=Count('mensagens', filter=Q(mensagens__lida_em=None) & ~Q(mensagens__autor=request.user)))[:60])
    if not meus and e_gestor(request.user) and 'minhas' not in request.GET:
        return redirect('evidencias:quadro')
    return render(request, 'evidencias/minhas.html', _base(
        request, 'inicio', abertos=[p for p in meus if p.status in Pedido.ABERTOS],
        resolvidos=[p for p in meus if p.status not in Pedido.ABERTOS]))


@login_required
def pedido(request, pk):
    p = _pedido_de(request, pk)
    meu = p.colaborador_id == request.user.pk
    envios = list(p.envios.select_related('avaliado_por'))
    ultimo = envios[0] if envios else None
    avalia = e_gestor(request.user) and not meu
    return render(request, 'evidencias/pedido.html', _base(
        request, 'inicio' if meu else 'quadro', p=p, meu=meu, ultimo=ultimo, anteriores=envios[1:], avalia=avalia,
        repetido=sv.repetido_de(ultimo) if ultimo and avalia else None,
        conversa=sv.ler_conversa(p, request.user) if p.chat_existe else []))


@login_required
@require_POST
def enviar(request, pk):
    p = _pedido_de(request, pk)
    if p.colaborador_id != request.user.pk:
        raise Http404
    try:
        sv.enviar(pk, request.user, request.FILES.get('arquivo'), request.POST.get('observacao', ''))
        avisos.success(request, 'Print enviado. O gestor vai conferir e você recebe o resultado por aqui.')
    except sv.ErroEvidencia as e:
        avisos.error(request, str(e))
    return redirect('evidencias:pedido', pk)


@gestor
@require_POST
def avaliar(request, pk):
    aprovar = request.POST.get('decisao') == 'aprovar'
    if not aprovar and request.POST.get('decisao') != 'reprovar':
        return redirect('evidencias:pedido', pk)
    try:
        p = sv.avaliar(pk, request.POST.get('envio'), request.user, aprovar, request.POST.get('motivo', ''))
    except sv.ErroEvidencia as e:
        avisos.error(request, str(e))
        return redirect('evidencias:pedido', pk)
    if not aprovar:
        avisos.success(request, 'Reprovada. O print foi pedido de novo e o chat com a pessoa está aberto.')
        return redirect('evidencias:pedido', pk)
    prox = (Pedido.objects.filter(status=Pedido.EM_ANALISE, colaborador__is_active=True)
            .exclude(colaborador=request.user).order_by('semana', 'id').first())
    avisos.success(request, f'Aprovada: {p.sistema} de {sv.nome(p.colaborador)}.' + (' Esta é a próxima.' if prox else ''))
    return redirect('evidencias:pedido', prox.pk) if prox else redirect('evidencias:quadro')


@gestor
@require_POST
def dispensar(request, pk):
    try:
        sv.dispensar(pk, request.user, request.POST.get('motivo', ''))
        avisos.success(request, 'Evidência dispensada.')
    except sv.ErroEvidencia as e:
        avisos.error(request, str(e))
    return redirect('evidencias:pedido', pk)


@login_required
@require_POST
def mensagem(request, pk):
    _pedido_de(request, pk)
    try:
        sv.conversar(pk, request.user, request.POST.get('texto', ''))
    except sv.ErroEvidencia as e:
        return JsonResponse({'erro': str(e)}, status=400)
    return JsonResponse({'ok': True})


@login_required
def mensagens(request, pk):
    p = _pedido_de(request, pk)
    try:
        desde = int(request.GET.get('desde') or 0)
    except ValueError:
        desde = 0
    r = JsonResponse({'mensagens': sv.ler_conversa(p, request.user, desde), 'status': p.status, 'aberto': p.chat_aberto})
    r['Cache-Control'] = 'no-store'
    return r


@login_required
def arquivo(request, pk):
    """O print só sai por aqui, conferindo quem pede: pode ter dado de cliente na tela."""
    e = get_object_or_404(Envio.objects.select_related('pedido'), pk=pk)
    if e.pedido.colaborador_id != request.user.pk and not e_gestor(request.user):
        raise Http404
    try:
        conteudo = e.arquivo.open('rb')
    except Exception as exc:  # noqa: BLE001 — armazenamento fora do ar ou arquivo apagado
        raise Http404('Arquivo indisponível.') from exc
    r = FileResponse(conteudo, content_type=e.tipo)
    r['Cache-Control'] = 'private, no-store'
    r['X-Content-Type-Options'] = 'nosniff'
    return r


@gestor
def quadro(request):
    hoje = timezone.localdate()
    try:
        semana = sv.segunda(date.fromisoformat(request.GET.get('semana', '')))
    except ValueError:
        semana = sv.segunda(hoje)
    anteriores = request.GET.get('ver') == 'anteriores'
    ativos = Pedido.objects.filter(colaborador__is_active=True)
    qs = ativos.filter(semana__lt=sv.segunda(hoje), status__in=Pedido.ABERTOS) if anteriores else ativos.filter(semana=semana)
    f = {k: request.GET.get(k, '').strip() for k in ('loja', 'sistema', 'q')}
    lojas = sorted({(p[0], p[1]) for p in qs.order_by().values_list('setor_id', 'setor__name') if p[0]}, key=lambda x: x[1])
    sistemas = sorted(set(qs.order_by().values_list('sistema', flat=True)))
    if f['loja'].isdigit():
        qs = qs.filter(setor_id=f['loja'])
    if f['sistema']:
        qs = qs.filter(sistema=f['sistema'])
    for palavra in f['q'].split():
        qs = qs.filter(Q(colaborador__first_name__icontains=palavra) | Q(colaborador__last_name__icontains=palavra))
    pedidos = list(qs.select_related('colaborador', 'setor').annotate(nao_lidas=Count(
        'mensagens', filter=Q(mensagens__lida_em=None, mensagens__autor=F('colaborador')))).order_by('semana', 'colaborador__first_name', 'id'))
    por = {s: [p for p in pedidos if p.status == s] for s, _r in Pedido.STATUS}
    colunas = [('Falta enviar', 'fa-hourglass-half', 'falta', por[Pedido.PENDENTE]),
               ('Em análise', 'fa-magnifying-glass', 'analise', por[Pedido.EM_ANALISE]),
               ('Reprovadas', 'fa-rotate-left', 'reprovada', por[Pedido.REPROVADA]),
               ('Resolvidas', 'fa-circle-check', 'ok', por[Pedido.APROVADA] + por[Pedido.DISPENSADA])]
    total, feitas = len(pedidos), len(por[Pedido.APROVADA])
    valem = total - len(por[Pedido.DISPENSADA])
    return render(request, 'evidencias/quadro.html', _base(
        request, 'quadro', colunas=colunas, semana=semana, fim=semana + timedelta(days=6),
        anterior=semana - timedelta(days=7), proxima=semana + timedelta(days=7) if semana < sv.segunda(hoje) else None,
        ver_anteriores=anteriores, n_anteriores=ativos.filter(semana__lt=sv.segunda(hoje), status__in=Pedido.ABERTOS).count(),
        f=f, lojas=lojas, sistemas=sistemas, total=total, feitas=feitas, valem=valem,
        pct=round(100 * feitas / valem) if valem else 0, atrasadas=sum(p.atrasado for p in pedidos),
        ligado=Configuracao.atual().ativo))


@superadmin
def configuracao(request):
    from acess.models import SISTEMAS
    if request.method == 'POST':
        try:
            cfg = sv.salvar_configuracao(request.POST, request.user)
            avisos.success(request, 'Configuração salva. O módulo está ' + ('ligado.' if cfg.ativo else 'desligado.'))
        except sv.ErroEvidencia as e:
            avisos.error(request, str(e))
        return redirect('evidencias:configuracao')
    cfg = Configuracao.atual()
    gestores = GestorEvidencias.objects.select_related('user__sector', 'liberado_por').order_by('user__first_name')
    return render(request, 'evidencias/configuracao.html', _base(
        request, 'configuracao', cfg=cfg, dias=DIAS, gestores=gestores,
        sistemas=[(s, s in cfg.sistemas) for s in SISTEMAS],
        hierarquias=[(h, r, h in cfg.hierarquias) for h, r in User._meta.get_field('hierarchy').choices],
        candidatos=User.objects.filter(is_active=True).exclude(pk__in=gestores.values('user'))
        .exclude(hierarchy='SUPERADMIN').select_related('sector').order_by('first_name', 'last_name')))


@superadmin
@require_POST
def sortear(request):
    try:
        n = sv.sortear()
        avisos.success(request, f'{n} evidência(s) pedida(s) agora.' if n else 'Todos os participantes já têm a evidência desta semana.')
    except sv.ErroEvidencia as e:
        avisos.error(request, str(e))
    return redirect('evidencias:configuracao')


@superadmin
@require_POST
def gestor_adicionar(request):
    pk = request.POST.get('pessoa', '')
    u = User.objects.filter(pk=pk, is_active=True).first() if pk.isdigit() else None
    if u:
        GestorEvidencias.objects.get_or_create(user=u, defaults={'liberado_por': request.user})
        avisos.success(request, f'{sv.nome(u)} agora aprova e reprova evidências.')
    else:
        avisos.error(request, 'Escolha uma pessoa da lista.')
    return redirect('evidencias:configuracao')


@superadmin
@require_POST
def gestor_remover(request, pk):
    GestorEvidencias.objects.filter(pk=pk).delete()
    avisos.success(request, 'Pessoa retirada da gestão das evidências.')
    return redirect('evidencias:configuracao')
