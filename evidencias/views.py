from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import wraps

from django.contrib import messages as avisos
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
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
    """``?miolo=1`` traz a mesma tela sem o portal em volta: é o que a gaveta e a troca de semana carregam."""
    miolo = 'miolo' in request.GET
    return {'aba': aba, 'e_gestor': e_gestor(request.user), 'e_superadmin': e_superadmin(request.user),
            'miolo': miolo, 'casca': 'evidencias/_miolo.html' if miolo else 'base.html', **ctx}


def _fim(request, destino, aviso='', erro=''):
    """Volta para a tela com o aviso. Quem chamou pela gaveta (ou enviou com a barra de progresso) recebe em JSON."""
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'erro': erro} if erro else {'aviso': aviso, 'ir': destino}, status=400 if erro else 200)
    (avisos.error if erro else avisos.success)(request, erro or aviso)
    return redirect(destino)


def _ultimo_envio():
    return Subquery(Envio.objects.filter(pedido=OuterRef('pk')).order_by('-pk').values('pk')[:1])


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
        nao_lidas=Count('mensagens', filter=Q(mensagens__lida_em=None) & ~Q(mensagens__autor=request.user)),
        envio_id=_ultimo_envio())[:60])
    if not meus and e_gestor(request.user) and 'minhas' not in request.GET:
        return redirect('evidencias:quadro')
    # primeiro o que depende da pessoa (o que vence antes na frente); depois o que está com o gestor
    abertos = sorted((p for p in meus if p.status in Pedido.ABERTOS), key=lambda p: (p.status == Pedido.EM_ANALISE, p.prazo))
    semanas = defaultdict(list)
    for p in meus:
        semanas[p.semana].append(p)
    situacoes = Counter(p.status for p in meus)
    return render(request, 'evidencias/minhas.html', _base(
        request, 'inicio', abertos=abertos, resolvidos=[p for p in meus if p.status not in Pedido.ABERTOS],
        enviar=sum(situacoes[s] for s in Pedido.A_ENVIAR), com_gestor=situacoes[Pedido.EM_ANALISE],
        aprovadas=situacoes[Pedido.APROVADA], dispensadas=situacoes[Pedido.DISPENSADA],
        seguidas=sv.seguidas(meus, timezone.localdate()),
        semanas=[(s, semanas[s]) for s in sorted(semanas)[-12:]]))


@login_required
def pedido(request, pk):
    p = _pedido_de(request, pk)
    meu = p.colaborador_id == request.user.pk
    envios = list(p.envios.select_related('avaliado_por'))
    ultimo = envios[0] if envios else None
    avalia = e_gestor(request.user) and not meu
    fila = list(sv.esperando(request.user).values_list('pk', flat=True)) if avalia else []
    lugar = fila.index(p.pk) if p.pk in fila else -1
    depois = [x for x in fila[lugar + 1:] + fila[:max(lugar, 0)] if x != p.pk]
    return render(request, 'evidencias/pedido.html', _base(
        request, 'inicio' if meu else 'quadro', p=p, meu=meu, ultimo=ultimo, envios=envios, anteriores=envios[1:], avalia=avalia,
        repetido=sv.repetido_de(ultimo) if ultimo and avalia else None,
        festa=meu and p.status == Pedido.APROVADA and p.avaliado_em and p.avaliado_em > timezone.now() - timedelta(days=14),
        n_fila=len(fila), lugar=lugar + 1, proximo=depois[0] if depois else None,
        conversa=sv.ler_conversa(p, request.user) if p.chat_existe else []))


@login_required
@require_POST
def enviar(request, pk):
    p = _pedido_de(request, pk)
    if p.colaborador_id != request.user.pk:
        raise Http404
    aqui = reverse('evidencias:pedido', args=[pk])
    try:
        sv.enviar(pk, request.user, request.FILES.get('arquivo'), request.POST.get('observacao', ''))
    except sv.ErroEvidencia as e:
        return _fim(request, aqui, erro=str(e))
    return _fim(request, aqui, 'Print enviado. O gestor vai conferir e você recebe o resultado por aqui.')


@gestor
@require_POST
def avaliar(request, pk):
    aqui = reverse('evidencias:pedido', args=[pk])
    aprovar = request.POST.get('decisao') == 'aprovar'
    if not aprovar and request.POST.get('decisao') != 'reprovar':
        return _fim(request, aqui, erro='Escolha entre aprovar e reprovar.')
    try:
        p = sv.avaliar(pk, request.POST.get('envio'), request.user, aprovar, request.POST.get('motivo', ''))
    except sv.ErroEvidencia as e:
        return _fim(request, aqui, erro=str(e))
    if not aprovar:
        return _fim(request, aqui, 'Reprovada. O print foi pedido de novo e o chat com a pessoa está aberto.')
    prox = sv.esperando(request.user).first()
    return _fim(request, reverse('evidencias:pedido', args=[prox.pk]) if prox else reverse('evidencias:quadro'),
                f'Aprovada: {p.sistema} de {sv.nome(p.colaborador)}.' + (' Esta é a próxima.' if prox else ''))


@gestor
@require_POST
def dispensar(request, pk):
    aqui = reverse('evidencias:pedido', args=[pk])
    try:
        sv.dispensar(pk, request.user, request.POST.get('motivo', ''))
    except sv.ErroEvidencia as e:
        return _fim(request, aqui, erro=str(e))
    return _fim(request, aqui, 'Evidência dispensada.')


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
    """O print só sai por aqui, conferindo quem pede: pode ter dado de cliente na tela. ``?mini=1``: reduzido."""
    e = get_object_or_404(Envio.objects.select_related('pedido'), pk=pk)
    if e.pedido.colaborador_id != request.user.pk and not e_gestor(request.user):
        raise Http404
    try:
        mini = sv.miniatura(e) if 'mini' in request.GET else None
        conteudo = None if mini else e.arquivo.open('rb')
    except Exception as exc:  # noqa: BLE001 — armazenamento fora do ar ou arquivo apagado
        raise Http404('Arquivo indisponível.') from exc
    r = HttpResponse(mini, content_type='image/jpeg') if mini else FileResponse(conteudo, content_type=e.tipo)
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

    def filtrar(q):
        if f['loja'].isdigit():
            q = q.filter(setor_id=f['loja'])
        if f['sistema']:
            q = q.filter(sistema=f['sistema'])
        for palavra in f['q'].split():
            q = q.filter(Q(colaborador__first_name__icontains=palavra) | Q(colaborador__last_name__icontains=palavra))
        return q

    pedidos = list(filtrar(qs).select_related('colaborador', 'setor').annotate(
        nao_lidas=Count('mensagens', filter=Q(mensagens__lida_em=None, mensagens__autor=F('colaborador'))),
        envio_id=_ultimo_envio()).order_by('semana', 'colaborador__first_name', 'id'))
    por = {s: [p for p in pedidos if p.status == s] for s, _r in Pedido.STATUS}
    colunas = [('Falta enviar', 'fa-hourglass-half', 'falta', por[Pedido.PENDENTE]),
               ('Em análise', 'fa-magnifying-glass', 'analise', por[Pedido.EM_ANALISE]),
               ('Reprovadas', 'fa-rotate-left', 'reprovada', por[Pedido.REPROVADA]),
               ('Resolvidas', 'fa-circle-check', 'ok', por[Pedido.APROVADA] + por[Pedido.DISPENSADA])]
    total, feitas = len(pedidos), len(por[Pedido.APROVADA])
    valem = total - len(por[Pedido.DISPENSADA])
    fila = list(sv.esperando(request.user).values_list('pk', flat=True))
    return render(request, 'evidencias/quadro.html', _base(
        request, 'quadro', colunas=colunas, semana=semana, fim=semana + timedelta(days=6),
        anterior=semana - timedelta(days=7), proxima=semana + timedelta(days=7) if semana < sv.segunda(hoje) else None,
        ver_anteriores=anteriores, n_anteriores=ativos.filter(semana__lt=sv.segunda(hoje), status__in=Pedido.ABERTOS).count(),
        f=f, lojas=lojas, sistemas=sistemas, total=total, feitas=feitas, valem=valem,
        pct=_pct(feitas, valem), atrasadas=sum(p.atrasado for p in pedidos),
        n_fila=len(fila), primeiro=fila[0] if fila else None,
        historico=[] if anteriores else _historico(filtrar(ativos), semana), por_loja=_por_loja(pedidos),
        ligado=Configuracao.atual().ativo))


def _pct(parte, todo):
    return round(100 * parte / todo) if todo else 0


def _historico(qs, semana, quantas=8):
    """O aprovado de cada semana até a que está na tela: as barrinhas do topo do quadro."""
    inicio_ = semana - timedelta(days=7 * (quantas - 1))
    conta = {(s, st): n for s, st, n in qs.filter(semana__range=(inicio_, semana)).order_by()
             .values_list('semana', 'status').annotate(n=Count('pk'))}
    saida = []
    for i in range(quantas):
        s = inicio_ + timedelta(days=7 * i)
        feitas = conta.get((s, Pedido.APROVADA), 0)
        valem = sum(n for (d, st), n in conta.items() if d == s and st != Pedido.DISPENSADA)
        saida.append({'semana': s, 'feitas': feitas, 'valem': valem, 'pct': _pct(feitas, valem), 'atual': s == semana})
    return saida if any(x['valem'] for x in saida) else []


def _por_loja(pedidos):
    """Quanto cada loja já tem aprovado, da maior para a menor; o dispensado não entra na conta."""
    lojas = defaultdict(Counter)
    for p in pedidos:
        lojas[(p.setor_id, p.setor.name if p.setor else 'Sem loja')][p.status] += 1
    saida = []
    for (pk, nome), c in lojas.items():
        valem = sum(c.values()) - c[Pedido.DISPENSADA]
        if valem:
            saida.append({'id': pk, 'nome': nome, 'feitas': c[Pedido.APROVADA], 'valem': valem, 'analise': c[Pedido.EM_ANALISE],
                          'falta': c[Pedido.PENDENTE] + c[Pedido.REPROVADA], 'pct': _pct(c[Pedido.APROVADA], valem),
                          'pct_analise': _pct(c[Pedido.EM_ANALISE], valem)})
    return sorted(saida, key=lambda x: (-x['pct'], -x['valem'], x['nome']))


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
