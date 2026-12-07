"""Telas do Acompanhamento de Fibras: Kanban (só leitura), ficha e "Tratar Fibra"."""
import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from urllib.parse import urlencode
from django.utils import timezone
from django.views.decorators.http import require_POST

from fibras.models import Fibra

from .models import ConfiguracaoAcompanhamento, TratativaFibra
from .permissoes import fibras_do_usuario, is_superadmin, limpar_cache, pdvs_da_loja, pode_ver

CATEGORIA_SUPORTE = 'SUPORTE FIXA'
SETOR_SUPORTE = 'Ilha de Qualidade'
LIMITE_COLUNA = 60

PERIODOS = [
    ('30', 'Últimos 30 dias'),
    ('60', 'Últimos 60 dias'),
    ('90', 'Últimos 90 dias'),
    ('mes', 'Este mês'),
    ('tudo', 'Tudo'),
]


def _exige_acesso(view):
    def _view(request, *args, **kwargs):
        if not pode_ver(request.user):
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.method == 'POST':
                return JsonResponse({'ok': False, 'erro': 'O Acompanhamento de Fibras não está liberado para você.'},
                                    status=403)
            messages.error(request, 'O Acompanhamento de Fibras não está liberado para o seu usuário.')
            return redirect('home')
        return view(request, *args, **kwargs)
    _view.__name__ = view.__name__
    _view.__doc__ = view.__doc__
    return login_required(_view)


def _filtrar_periodo(qs, periodo):
    hoje = timezone.localdate()
    if periodo == 'tudo':
        return qs
    if periodo == 'mes':
        return qs.filter(data_da_venda__gte=hoje.replace(day=1))
    dias = int(periodo) if periodo in ('30', '60', '90') else 60
    return qs.filter(data_da_venda__gte=hoje - timedelta(days=dias))


def _colunas_do_kanban(com_pendente_antigo):
    cols = [c for c in Fibra.STATUS_CHOICES if c[0] != Fibra.STATUS_PENDENTE]
    if com_pendente_antigo:
        cols.append((Fibra.STATUS_PENDENTE, 'Pendente (reclassificar)'))
    return cols


def _tratativas_abertas(ids):
    """{fibra_id: protocolo} das tratativas cujo suporte ainda não fechou."""
    if not ids:
        return {}
    abertas = (TratativaFibra.objects.filter(fibra_id__in=ids)
               .exclude(chat__status='FECHADO').exclude(chat__isnull=True)
               .values_list('fibra_id', 'chat__protocol'))
    return {fid: proto for fid, proto in abertas}


def _carteiras(pdvs):
    """As carteiras do Quadro de HC (coordenação → lojas) com os PDVs de Fibras de cada uma.

    07/12/2026: "por filtros por carteira". O PDV casa com a loja da carteira pelo nome (sem acento e sem "Loja").
    Devolve [{'id', 'nome', 'coordenacao', 'pdvs'}] e os PDVs que não estão em nenhuma carteira.
    """
    from quadro_hc.models import Carteira

    from .permissoes import normalizar_loja
    por_nome = {}
    for p in pdvs:
        por_nome.setdefault(normalizar_loja(p), []).append(p)
    saida, usados = [], set()
    for c in Carteira.objects.prefetch_related('lojas').select_related('coordenador'):
        meus = sorted({p for s in c.lojas.all() for p in por_nome.get(normalizar_loja(s.name), [])})
        usados.update(meus)
        saida.append({'id': str(c.id), 'nome': c.nome, 'coordenacao': c.coordenacao or '', 'pdvs': meus})
    return saida, sorted(set(pdvs) - usados)


# Os números do topo: o que já instalou, o que segue em andamento e o que travou.
GRUPOS_RESUMO = [
    ('andamento', 'Em andamento', 'fa-hourglass-half', {'agendado', 'pendente_agendamento', 'pendente_retencao',
                                                        'pendente_instalacao', 'pendente_enriquec',
                                                        'pendente_tecnica', 'pendente'}),
    ('instalado', 'Instaladas', 'fa-circle-check', {'instalado'}),
    ('problema', 'Com problema', 'fa-triangle-exclamation', {'problema'}),
    ('cancelado', 'Canceladas', 'fa-ban', {'cancelado'}),
]


@_exige_acesso
def kanban(request):
    user = request.user
    superadmin = is_superadmin(user)
    base = fibras_do_usuario(user)

    periodo = request.GET.get('periodo') or '60'
    if periodo not in dict(PERIODOS):
        periodo = '60'
    loja = (request.GET.get('loja') or '').strip() if superadmin else ''
    carteira = (request.GET.get('carteira') or '').strip() if superadmin else ''
    busca = (request.GET.get('q') or '').strip()
    ver_tudo = request.GET.get('ver') or ''

    lojas, carteiras, sem_carteira, carteira_atual = [], [], [], None
    if superadmin:
        todos_pdvs = sorted({p for p in Fibra.objects.order_by().values_list('pdv', flat=True).distinct() if p})
        carteiras, sem_carteira = _carteiras(todos_pdvs)
        if carteira == 'sem':
            carteira_atual = {'id': 'sem', 'nome': 'Sem carteira', 'coordenacao': '', 'pdvs': sem_carteira}
        else:
            carteira_atual = next((c for c in carteiras if c['id'] == carteira), None)
            if carteira_atual is None:
                carteira = ''
        lojas = carteira_atual['pdvs'] if carteira_atual else todos_pdvs
        if loja and loja not in lojas:
            loja = ''
    qs = _filtrar_periodo(base, periodo)
    if busca:
        digitos = ''.join(c for c in busca if c.isdigit())
        cond = (Q(cliente__icontains=busca) | Q(numero_da_venda__icontains=busca)
                | Q(numero_protocolo__icontains=busca) | Q(vendedor__icontains=busca)
                | Q(numero_acesso__icontains=busca))
        if len(digitos) >= 5:
            cond |= Q(cpf__icontains=digitos)
        qs = qs.filter(cond)
    if superadmin:
        # Quantas vendas cada carteira tem no período (e na busca), para os botões de carteira.
        por_pdv = dict(qs.order_by().values_list('pdv').annotate(n=Count('id')))
        for c in carteiras:
            c['total'] = sum(por_pdv.get(p, 0) for p in c['pdvs'])
        total_sem_carteira = sum(por_pdv.get(p, 0) for p in sem_carteira)
        total_rede = sum(por_pdv.values())
    if carteira_atual:
        qs = qs.filter(pdv__in=carteira_atual['pdvs'])
    if loja:
        qs = qs.filter(pdv=loja)

    contagem = dict(qs.order_by().values_list('status').annotate(n=Count('id')))
    colunas_def = _colunas_do_kanban(bool(contagem.get(Fibra.STATUS_PENDENTE)))
    campos = ('id', 'numero_da_venda', 'cliente', 'plano', 'valor', 'pdv', 'vendedor', 'data_da_venda',
              'data_agendamento', 'status', 'status_manual')

    colunas, ids = [], []
    for chave, rotulo in colunas_def:
        limite = None if ver_tudo == chave else LIMITE_COLUNA
        itens = qs.filter(status=chave).order_by('-data_da_venda', '-id').only(*campos)
        itens = list(itens[:limite] if limite else itens)
        ids += [f.id for f in itens]
        colunas.append({'chave': chave, 'rotulo': rotulo, 'itens': itens, 'total': contagem.get(chave, 0),
                        'faltam': max(contagem.get(chave, 0) - len(itens), 0)})
    abertas = _tratativas_abertas(ids)
    for col in colunas:
        for f in col['itens']:
            f.suporte_aberto = abertas.get(f.id)

    config = ConfiguracaoAcompanhamento.objects.order_by('id').first() if superadmin else None
    gerentes = None
    if superadmin:
        gerentes = _resumo_gerentes()

    total = sum(contagem.values())
    resumo = []
    for chave, rotulo, icone, status in GRUPOS_RESUMO:
        n = sum(contagem.get(st, 0) for st in status)
        resumo.append({'chave': chave, 'rotulo': rotulo, 'icone': icone, 'n': n,
                       'pct': round(n * 100 / total) if total else 0})
    for col in colunas:
        col['pct'] = round(col['total'] * 100 / total) if total else 0

    atuais = {'periodo': periodo, 'carteira': carteira, 'loja': loja, 'q': busca}

    def link(**mudar):
        q = {**atuais, **mudar}
        return '?' + urlencode({k: v for k, v in q.items() if v})

    filtros_ativos = []
    if carteira_atual:
        filtros_ativos.append({'rotulo': f"Carteira {carteira_atual['nome']}", 'url': link(carteira='', loja='')})
    if loja:
        filtros_ativos.append({'rotulo': f'Loja {loja}', 'url': link(loja='')})
    if busca:
        filtros_ativos.append({'rotulo': f'Busca “{busca}”', 'url': link(q='')})
    periodos = [{'valor': v, 'rotulo': r, 'url': link(periodo=v), 'ativo': v == periodo} for v, r in PERIODOS]
    # Trocar de carteira solta a loja (ela pode não ser da carteira nova).
    for c in carteiras:
        c['url'] = link(carteira=c['id'], loja='')
        c['ativo'] = c['id'] == carteira
    for col in colunas:
        col['url_mais'] = link(ver=col['chave']) + '#af-col-' + col['chave']

    minha_loja = None
    if not superadmin:
        minha_loja = getattr(getattr(user, 'sector', None), 'name', '') or ''

    return render(request, 'acompanhamento_fibras/kanban.html', {
        'colunas': colunas,
        'total': total,
        'resumo': resumo,
        'periodo': periodo, 'periodos': periodos,
        'periodo_rotulo': dict(PERIODOS)[periodo],
        'loja': loja, 'lojas': lojas, 'busca': busca,
        'carteira': carteira, 'carteiras': carteiras, 'carteira_atual': carteira_atual,
        'tem_sem_carteira': bool(sem_carteira),
        'total_sem_carteira': total_sem_carteira if superadmin else 0,
        'total_rede': total_rede if superadmin else 0,
        'filtros_ativos': filtros_ativos,
        'url_todas_carteiras': link(carteira='', loja=''),
        'url_sem_carteira': link(carteira='sem', loja=''),
        'url_limpar': link(carteira='', loja='', q=''),
        'superadmin': superadmin,
        'config': config,
        'liberado_gerentes': bool(config and config.liberado_gerentes),
        'gerentes': gerentes,
        'minha_loja': minha_loja,
        'limite_coluna': LIMITE_COLUNA,
    })


def _resumo_gerentes():
    """Quantos gerentes enxergariam o módulo e quantos têm a loja casada com algum PDV de Fibras."""
    User = get_user_model()
    gerentes = (User.objects.filter(is_active=True, hierarchy='PADRAO', job_title__icontains='gerente')
                .select_related('sector').only('id', 'sector__name'))
    pdvs = [p for p in Fibra.objects.order_by().values_list('pdv', flat=True).distinct() if p]
    com_loja = sum(1 for g in gerentes if pdvs_da_loja(g.sector, pdvs))
    total = len(gerentes)
    return {'total': total, 'com_loja': com_loja, 'sem_loja': total - com_loja}


@login_required
@require_POST
def liberacao(request):
    if not is_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN libera o Acompanhamento de Fibras.')
        return redirect('home')
    config = ConfiguracaoAcompanhamento.atual()
    config.liberado_gerentes = request.POST.get('liberar') == '1'
    config.alterado_por = request.user
    config.alterado_em = timezone.now()
    config.save()
    limpar_cache()
    if config.liberado_gerentes:
        messages.success(request, 'Liberado: cada gerente já vê as fibras da loja dele.')
    else:
        messages.success(request, 'Bloqueado: só o SUPERADMIN vê o Acompanhamento de Fibras.')
    return redirect('acompanhamento_fibras:kanban')


def _data(d):
    return d.strftime('%d/%m/%Y') if d else ''


def _quando(dt):
    return timezone.localtime(dt).strftime('%d/%m/%Y %H:%M') if dt else ''


@_exige_acesso
def ficha(request, pk):
    """Os detalhes da venda, em JSON, para o painel que abre ao clicar no cartão."""
    fibra = get_object_or_404(fibras_do_usuario(request.user), pk=pk)
    rotulos = dict(Fibra.STATUS_CHOICES)
    historico = [{
        'de': rotulos.get(h.status_anterior, h.status_anterior or '—'),
        'para': rotulos.get(h.status_novo, h.status_novo),
        'para_chave': h.status_novo,
        'retorno': h.retorno,
        'quando': _quando(h.alterado_em),
    } for h in fibra.status_history.order_by('-alterado_em')[:15]]
    tratativas = [{
        'protocolo': t.chat.protocol if t.chat else '',
        'status': t.chat.get_status_display() if t.chat else 'Suporte apagado',
        'aberto': bool(t.chat and t.chat.status != 'FECHADO'),
        'chat_id': t.chat_id,
        'por': t.aberto_por.get_full_name() if t.aberto_por else '',
        'quando': _quando(t.criado_em),
        'descricao': t.descricao,
    } for t in fibra.tratativas_suporte.select_related('chat', 'aberto_por')]
    return JsonResponse({'ok': True, 'fibra': {
        'id': fibra.id,
        'venda': fibra.numero_da_venda,
        'protocolo': fibra.numero_protocolo,
        'cliente': fibra.cliente,
        'cpf': fibra.cpf,
        'endereco': fibra.endereco,
        'acesso': fibra.numero_acesso,
        'plano': fibra.plano,
        'valor': f'{fibra.valor:.2f}'.replace('.', ','),
        'loja': fibra.pdv,
        'vendedor': fibra.vendedor,
        'data_venda': _data(fibra.data_da_venda),
        'agendamento': _data(fibra.data_agendamento),
        'status': fibra.status,
        'status_rotulo': rotulos.get(fibra.status, fibra.status),
        'retorno': fibra.retorno_myrella,
        'etapa': fibra.etapa_instalacao,
        'sla': fibra.sla_agenda,
        'motivo': fibra.motivo_planilha,
        'atualizado': _quando(fibra.last_synced_at),
    }, 'historico': historico, 'tratativas': tratativas})


def _categoria_suporte_fixa():
    """A categoria "SUPORTE FIXA" do Suporte. Se ainda não existe, nasce no setor da Ilha."""
    from projects.models_chat import SupportCategory
    from users.models import Sector

    cat = (SupportCategory.objects.filter(name__iexact=CATEGORIA_SUPORTE, is_active=True)
           .select_related('sector').order_by('id').first())
    if cat:
        return cat
    setor = Sector.objects.filter(name__iexact=SETOR_SUPORTE).first()
    if not setor:
        # Onde mora a maior parte dos "SUPORTE ..." (é a Ilha, pelo nome ou não).
        outra = (SupportCategory.objects.filter(name__istartswith='SUPORTE', is_active=True)
                 .values('sector').annotate(n=Count('id')).order_by('-n').first())
        setor = Sector.objects.filter(id=outra['sector']).first() if outra else None
    if not setor:
        return None
    inativa = SupportCategory.objects.filter(name__iexact=CATEGORIA_SUPORTE, sector=setor).first()
    if inativa:
        inativa.is_active = True
        inativa.save(update_fields=['is_active'])
        return inativa
    return SupportCategory.objects.create(
        name=CATEGORIA_SUPORTE, sector=setor,
        description='Aberto pelo Acompanhamento de Fibras ("Tratar Fibra").')


def _mensagem_do_suporte(request, fibra, descricao):
    rotulo = dict(Fibra.STATUS_CHOICES).get(fibra.status, fibra.status)
    linhas = [
        f'Tratar Fibra — venda {fibra.numero_da_venda}',
        '',
        f'O que precisa: {descricao}' if descricao else 'O que precisa: (não descrito)',
        '',
        f'Cliente: {fibra.cliente or "—"}',
        f'CPF/CNPJ: {fibra.cpf or "—"}',
        f'Protocolo: {fibra.numero_protocolo or "—"}',
        f'Número de acesso: {fibra.numero_acesso or "—"}',
        f'Plano: {fibra.plano or "—"}',
        f'Loja: {fibra.pdv or "—"}',
        f'Vendedor: {fibra.vendedor or "—"}',
        f'Data da venda: {_data(fibra.data_da_venda) or "—"}',
        f'Status atual: {rotulo}',
    ]
    if fibra.data_agendamento:
        linhas.append(f'Agendamento: {_data(fibra.data_agendamento)}')
    if fibra.retorno_myrella:
        linhas.append(f'Último retorno da Ilha: {fibra.retorno_myrella}')
    linhas += ['', f'Ficha em Fibras: {request.build_absolute_uri(reverse("fibras:detail", args=[fibra.pk]))}']
    return '\n'.join(linhas)


@_exige_acesso
@require_POST
def tratar(request, pk):
    """Abre um suporte "SUPORTE FIXA" para esta venda (o mesmo fluxo do botão de suporte do portal)."""
    fibra = get_object_or_404(fibras_do_usuario(request.user), pk=pk)
    descricao = (request.POST.get('descricao') or '').strip()[:2000]

    aberta = (fibra.tratativas_suporte.select_related('chat')
              .exclude(chat__isnull=True).exclude(chat__status='FECHADO').first())
    if aberta:
        return JsonResponse({'ok': True, 'ja_aberto': True, 'chat_id': aberta.chat_id,
                             'protocolo': aberta.chat.protocol,
                             'mensagem': f'Esta fibra já tem um suporte aberto (protocolo {aberta.chat.protocol}).'})

    categoria = _categoria_suporte_fixa()
    if not categoria:
        return JsonResponse({'ok': False, 'erro': 'Não achei o setor do Suporte (Ilha de Qualidade) para abrir o chamado.'},
                            status=400)

    titulo = f'{categoria.sector.name} - {CATEGORIA_SUPORTE} - Venda {fibra.numero_da_venda}'[:200]
    dados = QueryDict(mutable=True)
    dados.update({
        'title': titulo,
        'message': _mensagem_do_suporte(request, fibra, descricao),
        'sector_id': str(categoria.sector_id),
        'category_id': str(categoria.id),
        'client_cpf': fibra.cpf_digitos,
    })
    # Usa a própria view do Suporte: fila, atendente padrão e avisos ficam iguais aos do botão do portal.
    from projects.views_chat import create_support_chat
    request.POST = dados
    resposta = create_support_chat(request)
    try:
        corpo = json.loads(resposta.content)
    except ValueError:
        corpo = {}
    if not corpo.get('success'):
        return JsonResponse({'ok': False, 'erro': corpo.get('error') or 'O Suporte não aceitou o chamado.'}, status=400)

    TratativaFibra.objects.create(fibra=fibra, chat_id=corpo['chat_id'], aberto_por=request.user, descricao=descricao)
    return JsonResponse({'ok': True, 'chat_id': corpo['chat_id'], 'protocolo': corpo.get('protocol'),
                         'posicao': corpo.get('queue_position'),
                         'mensagem': f'Suporte aberto! Protocolo {corpo.get("protocol")}.'})
