"""Telas dos Orçamentos de Compras (/orcamentos-compras/)."""
import logging
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import servicos
from .models import AcessoCompras, ConfigCompras, PedidoCompra, RespostaCompra
from .permissoes import e_superadmin, papel, pode_configurar, pode_lancar, pode_responder, pode_ver

logger = logging.getLogger(__name__)
User = get_user_model()
P = PedidoCompra

ABAS = [
    ('pendentes', 'Aguardando resposta', 'fa-hourglass-half', Q(status=P.PENDENTE)),
    ('paralisados', 'Paralisados', 'fa-circle-pause', Q(status=P.PARALISADO)),
    ('aprovados', 'Aprovados', 'fa-circle-check', Q(status=P.APROVADO)),
    ('negados', 'Negados', 'fa-circle-xmark', Q(status=P.NEGADO)),
    ('todos', 'Histórico completo', 'fa-clock-rotate-left', Q()),
]


def acesso(view):
    @login_required
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not pode_ver(request.user):
            raise Http404('Página não encontrada')
        return view(request, *args, **kwargs)
    return _view


def _ctx(request, **extra):
    u = request.user
    ctx = {'papel': papel(u), 'is_superadmin': e_superadmin(u), 'pode_lancar': pode_lancar(u),
           'pode_responder': pode_responder(u), 'prioridades': P.PRIORIDADES, 'respostas': P.RESPOSTAS}
    ctx.update(extra)
    return ctx


@acesso
def lista(request):
    aba = request.GET.get('aba') or 'pendentes'
    filtros = {a[0]: a[3] for a in ABAS}
    if aba not in filtros:
        aba = 'pendentes'
    base = P.objects.all()
    contagem = {chave: base.filter(q).count() for chave, _, _, q in ABAS}
    qs = (base.filter(filtros[aba]).select_related('criado_por', 'opcao_aprovada', 'decidido_por')
          .prefetch_related('opcoes').annotate(n_votos=Count('votos', distinct=True),
                                               n_obs=Count('observacoes', filter=Q(observacoes__sistema=False),
                                                           distinct=True)))
    prioridade = request.GET.get('prioridade') or ''
    if prioridade in dict(P.PRIORIDADES):
        qs = qs.filter(prioridade=prioridade)
    busca = (request.GET.get('q') or '').strip()
    if busca:
        qs = qs.filter(Q(titulo__icontains=busca) | Q(descricao__icontains=busca)
                       | Q(opcoes__fornecedor__icontains=busca)).distinct()
    pedidos = list(qs)
    if aba in ('pendentes', 'paralisados'):
        # Como no Impulso: o mais urgente primeiro, e dentro da prioridade o mais antigo.
        pedidos.sort(key=lambda p: (P.PESO_PRIORIDADE.get(p.prioridade, 9), p.criado_em))
    return render(request, 'orcamentos_compras/lista.html', _ctx(
        request, pedidos=pedidos, aba=aba, abas=ABAS, contagem=contagem, f=request.GET,
        grupo=ConfigCompras.atual()))


@acesso
def novo(request):
    if not pode_lancar(request.user):
        messages.error(request, 'Só o gestor do módulo lança orçamentos.')
        return redirect('orcamentos_compras:lista')
    if request.method == 'POST':
        try:
            pedido = servicos.criar_pedido(request.POST, request.FILES, request.user)
        except servicos.Invalido as erro:
            messages.error(request, str(erro))
            return render(request, 'orcamentos_compras/novo.html', _ctx(
                request, dados=request.POST, linhas=_linhas(request.POST), max_anexos=servicos.MAX_ANEXOS))
        enviar = request.POST.get('enviar_whatsapp', '1') == '1'
        if enviar:
            servicos.enviar_para_o_grupo(pedido)
            messages.success(request, f'Orçamento #{pedido.pk} lançado e enviado para o grupo de compras.')
        else:
            messages.success(request, f'Orçamento #{pedido.pk} lançado (sem enviar para o WhatsApp).')
        return redirect('orcamentos_compras:detalhe', pk=pedido.pk)
    return render(request, 'orcamentos_compras/novo.html', _ctx(request, dados=None, linhas=_linhas(None), max_anexos=servicos.MAX_ANEXOS))


def _linhas(dados):
    """As linhas do formulário (o que voltou do POST fica preenchido); 4 aparecem, o resto no "Mais um"."""
    linhas = []
    for i in range(servicos.MAX_OPCOES):
        l = {'i': i}
        for campo in ('fornecedor', 'avista', 'parcelado', 'parcelas', 'prazo', 'obs'):
            l[campo] = (dados.get(f'opcao-{i}-{campo}') or '') if dados else ''
        l['escondida'] = i >= 4 and not any(l[c] for c in ('fornecedor', 'avista', 'parcelado'))
        linhas.append(l)
    return linhas


@acesso
def detalhe(request, pk):
    pedido = get_object_or_404(P.objects.select_related('criado_por', 'opcao_aprovada', 'decidido_por'), pk=pk)
    opcoes = list(pedido.opcoes.prefetch_related('anexos'))
    menores = [o.menor_valor for o in opcoes if o.menor_valor is not None]
    menor = min(menores) if menores else None
    votos = list(pedido.votos.select_related('user', 'opcao'))
    meu_voto = next((v for v in votos if v.user_id == request.user.id), None)
    from . import analise_precos as ap
    analises = pedido.analises.select_related('criado_por')
    analise_ia = analises.first()
    return render(request, 'orcamentos_compras/detalhe.html', _ctx(
        request, pedido=pedido, opcoes=opcoes, menor=menor, votos=votos, meu_voto=meu_voto,
        analise_ia=analise_ia, analise_ex=ap.exibir(analise_ia) if analise_ia else None,
        n_analises=analises.count() if analise_ia else 0,
        placar=servicos.placar(pedido), observacoes=pedido.observacoes.select_related('user'),
        anexos=pedido.anexos.all(), rastro=pedido.respostas.select_related('user'), grupo=ConfigCompras.atual()))


@acesso
def pdf(request, pk):
    """O mesmo PDF que vai para o grupo de compras."""
    from .pdf import gerar_pdf, nome_do_pdf
    pedido = get_object_or_404(P.objects.select_related('criado_por', 'opcao_aprovada', 'decidido_por'), pk=pk)
    resposta = HttpResponse(gerar_pdf(pedido), content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="{nome_do_pdf(pedido)}"'
    resposta['Cache-Control'] = 'private, no-store'
    return resposta


@acesso
def responder(request, pk):
    """Onde caem os botões do PDF e o link do grupo: ``?r=APROVADO&o=<orçamento>`` abre com a resposta marcada.

    Abrir o link não responde nada (o WhatsApp abre links sozinho para montar a prévia): só o Confirmar, com a pessoa logada.
    """
    pedido = get_object_or_404(P.objects.select_related('criado_por', 'opcao_aprovada', 'decidido_por'), pk=pk)
    if not pode_responder(request.user):
        messages.info(request, 'Quem responde é a Diretoria. Aqui você acompanha o orçamento.')
        return redirect('orcamentos_compras:detalhe', pk=pk)
    opcoes = list(pedido.opcoes.prefetch_related('anexos'))
    marcada, opcao, comentario = request.GET.get('r') or '', request.GET.get('o') or '', ''
    if request.method == 'POST':
        marcada, opcao, comentario = (request.POST.get(k) or '' for k in ('resposta', 'opcao', 'comentario'))
        voto = request.POST.get('acao') == 'votar'
        try:
            (servicos.votar if voto else servicos.decidir)(pedido, request.user, marcada, opcao, comentario, origem=RespostaCompra.PDF, so_pendente=True)
        except servicos.Invalido as erro:
            messages.error(request, str(erro))
            if isinstance(erro, servicos.JaRespondido):
                return redirect('orcamentos_compras:responder', pk=pk)
        else:
            messages.success(request, 'Voto registrado.' if voto else 'Resposta registrada. O grupo de compras vai ser avisado.')
            return redirect('orcamentos_compras:responder', pk=pk)
    menor = min((o.menor_valor for o in opcoes if o.menor_valor is not None), default=None)
    meu = pedido.votos.filter(user=request.user).first()
    if not marcada and meu:
        marcada, opcao = meu.resposta, str(meu.opcao_id or '')
    if len(opcoes) == 1:
        opcao = str(opcoes[0].pk)
    return render(request, 'orcamentos_compras/responder.html', _ctx(
        request, pedido=pedido, opcoes=opcoes, menor=menor if len(opcoes) > 1 else None, marcada=marcada if marcada in dict(P.RESPOSTAS) else '',
        opcao=opcao, comentario=comentario, meu_voto=meu, anexos=pedido.anexos.all(), rastro=pedido.respostas.select_related('user')))


@acesso
@require_POST
def acao(request, pk):
    pedido = get_object_or_404(P, pk=pk)
    qual = request.POST.get('acao')
    u = request.user
    origem = RespostaCompra.APP if request.path.startswith('/api/mobile') else RespostaCompra.PORTAL
    try:
        if qual == 'observar':
            servicos.observar(pedido, u, request.POST.get('texto'))
            messages.success(request, 'Observação adicionada.')
        elif qual == 'votar':
            if not pode_responder(u):
                raise servicos.Invalido('Só a Diretoria vota.')
            servicos.votar(pedido, u, request.POST.get('resposta'), request.POST.get('opcao'),
                           request.POST.get('comentario'), origem=origem)
            messages.success(request, 'Voto registrado.')
        elif qual == 'decidir':
            if not pode_responder(u):
                raise servicos.Invalido('Só a Diretoria dá a resposta definitiva.')
            servicos.decidir(pedido, u, request.POST.get('resposta'), request.POST.get('opcao'),
                             request.POST.get('comentario'), origem=origem)
            messages.success(request, f'Resposta definitiva: {pedido.get_status_display()}.')
        elif qual == 'reabrir':
            if not pode_responder(u):
                raise servicos.Invalido('Só a Diretoria reabre um orçamento.')
            servicos.reabrir(pedido, u, origem=origem)
            messages.success(request, 'O orçamento voltou para "Aguardando resposta".')
        elif qual == 'reenviar':
            if not pode_lancar(u):
                raise servicos.Invalido('Só o gestor do módulo reenvia.')
            servicos.enviar_para_o_grupo(pedido, lembrete=True)
            messages.success(request, '🔔 Reenviado para o grupo de compras.')
        elif qual == 'prioridade':
            if not (pode_lancar(u) or pode_responder(u)):
                raise servicos.Invalido('Sem permissão.')
            nova = request.POST.get('prioridade')
            if nova not in dict(P.PRIORIDADES):
                raise servicos.Invalido('Prioridade inválida.')
            if nova != pedido.prioridade:
                antiga = pedido.get_prioridade_display()
                pedido.prioridade = nova
                pedido.save(update_fields=['prioridade'])
                servicos.Observacao.objects.create(
                    pedido=pedido, user=u, sistema=True,
                    texto=f'Prioridade: {antiga} → {pedido.get_prioridade_display()}.')
            messages.success(request, 'Prioridade atualizada.')
        else:
            raise servicos.Invalido('Ação desconhecida.')
    except servicos.Invalido as erro:
        messages.error(request, str(erro))
    voltar = request.POST.get('next') or ''
    if voltar == 'lista':
        aba = request.POST.get('aba') if request.POST.get('aba') in {a[0] for a in ABAS} else 'pendentes'
        return redirect(f"{reverse('orcamentos_compras:lista')}?aba={aba}")
    return redirect('orcamentos_compras:detalhe', pk=pk)


@acesso
def configuracoes(request):
    if not pode_configurar(request.user):
        messages.error(request, 'Só o SUPERADMIN mexe nas configurações.')
        return redirect('orcamentos_compras:lista')
    config = ConfigCompras.atual()
    if request.method == 'POST':
        qual = request.POST.get('acao')
        if qual == 'grupo':
            jid = (request.POST.get('grupo_digitado') or request.POST.get('grupo_lista') or '').strip()
            nome_grupo = (request.POST.get('grupo_nome') or '').strip()[:200]
            if jid and not jid.endswith('@g.us'):
                messages.error(request, 'O remoteJid de grupo termina em @g.us (ex.: 120363000000000000@g.us).')
            else:
                if jid and not nome_grupo:
                    from .views_grupos import nome_do_grupo
                    nome_grupo = nome_do_grupo(jid)
                config.grupo_jid, config.grupo_nome, config.atualizado_por = jid, nome_grupo, request.user
                config.save()
                messages.success(request, f'Grupo de compras: {nome_grupo or jid}.' if jid
                                 else 'Grupo removido: os orçamentos não vão mais para o WhatsApp.')
        elif qual == 'acesso':
            valor = request.POST.get('user') or ''
            pessoa = User.objects.filter(pk=int(valor), is_active=True).first() if valor.isdigit() else None
            novo_papel = request.POST.get('papel')
            if not pessoa or novo_papel not in dict(AcessoCompras.PAPEIS):
                messages.error(request, 'Escolha a pessoa e o papel.')
            elif e_superadmin(pessoa):
                messages.info(request, f'{servicos.nome(pessoa)} já é SUPERADMIN e faz tudo no módulo.')
            else:
                AcessoCompras.objects.update_or_create(user=pessoa, defaults={'papel': novo_papel,
                                                                             'liberado_por': request.user})
                messages.success(request, f'{servicos.nome(pessoa)}: {dict(AcessoCompras.PAPEIS)[novo_papel]}.')
        elif qual == 'remover':
            AcessoCompras.objects.filter(pk=request.POST.get('acesso') or 0).delete()
            messages.success(request, 'Acesso removido.')
        return redirect('orcamentos_compras:configuracoes')
    from .views_grupos import grupos_do_whatsapp
    grupos, erro_grupos = grupos_do_whatsapp(atualizar=request.GET.get('atualizar') == '1')
    acessos = list(AcessoCompras.objects.select_related('user', 'user__sector'))
    candidatos = (User.objects.filter(is_active=True).exclude(pk__in=[a.user_id for a in acessos])
                  .select_related('sector').order_by('first_name', 'last_name'))
    return render(request, 'orcamentos_compras/configuracoes.html', _ctx(
        request, config=config, grupos=grupos, erro_grupos=erro_grupos, acessos=acessos, candidatos=candidatos,
        papeis=AcessoCompras.PAPEIS))


# ---------------------------------------------------------------------------
# Análise de Preços com IA
# ---------------------------------------------------------------------------

def _analise_ctx(analise):
    from . import analise_precos
    return {'a': analise, 'ex': analise_precos.exibir(analise)}


@acesso
def analise_precos(request):
    """Página própria: análise avulsa (pré ou pós, se vierem cotações) e o histórico."""
    from . import analise_precos as ap
    from .models import AnalisePreco
    if request.method == 'POST':
        cotacoes = ap.cotacoes_do_form(request.POST)
        try:
            analise = ap.analisar(request.POST.get('item'), request.POST.get('detalhes'), cotacoes,
                                  usuario=request.user)
        except ap.IAIndisponivel as erro:
            messages.error(request, str(erro))
        else:
            messages.success(request, 'Análise pronta.')
            return redirect('orcamentos_compras:analise', pk=analise.pk)
    historico = AnalisePreco.objects.select_related('criado_por', 'pedido')
    modo = request.GET.get('modo') or ''
    if modo in dict(AnalisePreco.MODOS):
        historico = historico.filter(modo=modo)
    busca = (request.GET.get('q') or '').strip()
    if busca:
        historico = historico.filter(Q(item__icontains=busca) | Q(detalhes__icontains=busca))
    dados = request.POST if request.method == 'POST' else None
    linhas = [{'i': i, **{k: (dados.get(f'cot-{i}-{k}') or '') if dados else ''
                          for k in ('fornecedor', 'avista', 'parcelado', 'parcelas', 'prazo', 'obs')}}
              for i in range(4)]
    return render(request, 'orcamentos_compras/analise_precos.html', _ctx(
        request, aba_nav='analise', historico=historico[:60], indicadores=ap.indicadores(), dados=dados,
        linhas=linhas, abrir_cotacoes=any(l['fornecedor'] or l['avista'] or l['parcelado'] for l in linhas), f=request.GET, modos=AnalisePreco.MODOS, ia_configurada=bool(ap.chave_configurada())))


@acesso
def analise(request, pk):
    from .models import AnalisePreco
    a = get_object_or_404(AnalisePreco.objects.select_related('criado_por', 'pedido'), pk=pk)
    from . import compras_anteriores as ca
    return render(request, 'orcamentos_compras/analise.html', _ctx(
        request, aba_nav='analise', ca=ca.exibir(a, request.user), **_analise_ctx(a)))


@acesso
@require_POST
def compras_anteriores(request, pk):
    """Botão "Buscar compras anteriores" da análise: até 5 preços já pagos, ou o aviso de que não teve."""
    from django.http import JsonResponse
    from django.template.loader import render_to_string
    from . import analise_precos as ap, compras_anteriores as ca
    from .models import AnalisePreco
    a = get_object_or_404(AnalisePreco, pk=pk)
    try:
        ca.buscar(a, request.user)
    except ap.IAIndisponivel as erro:
        return JsonResponse({'ok': False, 'erro': str(erro)})
    html = render_to_string('orcamentos_compras/_compras_anteriores.html', {'ca': ca.exibir(a, request.user)}, request=request)
    return JsonResponse({'ok': True, 'html': html})


@acesso
@require_POST
def estimar_preco(request):
    """Botão "Estimar preço" da tela de novo orçamento (pré-análise, responde JSON com o HTML pronto)."""
    from django.http import JsonResponse
    from django.template.loader import render_to_string
    from . import analise_precos as ap
    try:
        a = ap.analisar(request.POST.get('titulo'), request.POST.get('descricao'), [], usuario=request.user)
    except ap.IAIndisponivel as erro:
        return JsonResponse({'ok': False, 'erro': str(erro)})
    html = render_to_string('orcamentos_compras/_analise_resultado.html', {**_analise_ctx(a), 'compacto': True},
                            request=request)
    return JsonResponse({'ok': True, 'html': html, 'url': reverse('orcamentos_compras:analise', args=[a.pk])})


@acesso
@require_POST
def analisar_pedido(request, pk):
    """Botão "Analisar com IA" do detalhe: pós-análise com as opções do pedido."""
    from . import analise_precos as ap
    pedido = get_object_or_404(P, pk=pk)
    try:
        ap.analisar(pedido.titulo, pedido.descricao, ap.cotacoes_do_pedido(pedido), usuario=request.user,
                    pedido=pedido)
    except ap.IAIndisponivel as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, 'Análise de preço pronta — veja abaixo das opções.')
    return redirect(f"{reverse('orcamentos_compras:detalhe', args=[pk])}#analise-ia")
