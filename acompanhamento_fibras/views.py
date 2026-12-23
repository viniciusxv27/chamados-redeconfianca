"""Telas do Acompanhamento de Fibras: Kanban (só leitura), ficha e "Tratar Fibra"."""
import json
from datetime import date, timedelta
from types import SimpleNamespace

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

from .models import ConfiguracaoAcompanhamento, ObservacaoFibra, TratativaFibra
from .permissoes import (carteiras_do_coordenador, e_consultor, e_gerente, fibras_do_usuario, is_superadmin,
                         limpar_cache, pdvs_da_loja, pdvs_do_usuario, pode_ver, ve_a_rede)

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


DIAS_SEMANA = ('segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo')


def _dia_da_agenda(valor):
    """``?agenda=hoje`` ou ``?agenda=AAAA-MM-DD`` → o dia; qualquer outra coisa → None (o quadro normal)."""
    valor = (valor or '').strip()
    if not valor:
        return None
    if valor == 'hoje':
        return timezone.localdate()
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return None


def _agenda_do_dia(qs, dia, situacao, campos):
    """Tudo o que está agendado para o dia, por loja: o que falta instalar primeiro, o cancelado no fim."""
    hoje = timezone.localdate()
    peso = {'instalado': 1, 'cancelado': 2}
    if situacao:
        qs = qs.filter(status=situacao)
    itens = sorted(qs.only(*campos), key=lambda f: (peso.get(f.status, 0), (f.cliente or '').lower(), f.id))
    abertas = _tratativas_abertas([f.id for f in itens])
    lojas = {}
    for f in itens:
        f.suporte_aberto = abertas.get(f.id)
        lojas.setdefault(f.pdv or 'Sem loja', []).append(f)
    quando = {0: 'hoje', 1: 'amanhã', -1: 'ontem'}.get((dia - hoje).days, '')
    return {
        'dia': dia, 'quando': quando, 'semana': DIAS_SEMANA[dia.weekday()], 'total': len(itens),
        'a_instalar': sum(1 for f in itens if f.status not in peso),
        'instaladas': sum(1 for f in itens if f.status == 'instalado'),
        'canceladas': sum(1 for f in itens if f.status == 'cancelado'),
        'lojas': [{'nome': nome, 'itens': lojas[nome]} for nome in sorted(lojas)],
    }


def _selecao(request):
    """As vendas que a tela mostra, com o recorte da pessoa e todos os filtros do endereço — uma regra só, usada
    pelo quadro e pela exportação, para o arquivo nunca trazer mais (nem menos) do que se vê.

    ``qs`` ainda está com todas as situações (o quadro conta cada uma); a escolhida vem em ``situacao``."""
    from fibras import quadro
    from fibras import views as fv

    user = request.user
    superadmin = is_superadmin(user)
    base = fibras_do_usuario(user)
    g = request.GET

    filtros = quadro.ler_filtros(request)
    filtros['pdv'] = ''  # a loja é escolhida na lista (exata), não por texto
    de, ate = fv._periodo_ou_mes(request)
    busca = (g.get('q') or '').strip()

    todos_pdvs = sorted({p for p in Fibra.objects.order_by().values_list('pdv', flat=True).distinct() if p})
    meus_pdvs = todos_pdvs if superadmin else pdvs_do_usuario(user)
    coord_ids = [] if superadmin else carteiras_do_coordenador(user)

    carteira = (g.get('carteira') or '').strip()
    carteiras, sem_carteira, carteira_atual = [], [], None
    if superadmin or coord_ids:
        carteiras, sem_carteira = _carteiras(todos_pdvs)
        if not superadmin:
            carteiras = [c for c in carteiras if c['id'] in {str(i) for i in coord_ids}]
            sem_carteira = []
        if carteira == 'sem' and sem_carteira:
            carteira_atual = {'id': 'sem', 'nome': 'Sem carteira', 'coordenacao': '', 'pdvs': sem_carteira}
        else:
            carteira_atual = next((c for c in carteiras if c['id'] == carteira), None)
    if carteira_atual is None:
        carteira = ''
    lojas = [p for p in (carteira_atual['pdvs'] if carteira_atual else meus_pdvs) if p in set(meus_pdvs)]
    loja = (g.get('loja') or '').strip()
    if loja not in lojas:
        loja = ''

    agenda_dia = _dia_da_agenda(g.get('agenda'))
    qs = quadro.aplicar_filtros(base, filtros)
    if busca:
        digitos = ''.join(c for c in busca if c.isdigit())
        cond = (Q(cliente__icontains=busca) | Q(numero_da_venda__icontains=busca)
                | Q(numero_protocolo__icontains=busca) | Q(vendedor__icontains=busca)
                | Q(numero_acesso__icontains=busca))
        if len(digitos) >= 5:
            cond |= Q(cpf__icontains=digitos)
        qs = qs.filter(cond)
    sem_periodo = qs
    if agenda_dia:
        qs = sem_periodo.filter(data_agendamento=agenda_dia)
    else:
        qs = fv._filtrar_periodo(sem_periodo, de, ate)
    total_rede = total_sem_carteira = 0
    if carteiras:
        # Quantas vendas cada carteira tem com os outros filtros, para os botões de carteira.
        por_pdv = dict(qs.order_by().values_list('pdv').annotate(n=Count('id')))
        for c in carteiras:
            c['total'] = sum(por_pdv.get(p, 0) for p in c['pdvs'])
        total_sem_carteira = sum(por_pdv.get(p, 0) for p in sem_carteira)
        total_rede = sum(por_pdv.values())
    if carteira_atual:
        qs = qs.filter(pdv__in=carteira_atual['pdvs'])
        sem_periodo = sem_periodo.filter(pdv__in=carteira_atual['pdvs'])
    if loja:
        qs = qs.filter(pdv=loja)
        sem_periodo = sem_periodo.filter(pdv=loja)

    contagem = dict(qs.order_by().values_list('status').annotate(n=Count('id')))
    colunas_def = _colunas_do_kanban(bool(contagem.get(Fibra.STATUS_PENDENTE)))
    situacao = filtros['status'] if filtros['status'] in dict(colunas_def) else ''
    return SimpleNamespace(
        superadmin=superadmin, filtros=filtros, de=de, ate=ate, busca=busca, coord_ids=coord_ids,
        carteira=carteira, carteiras=carteiras, sem_carteira=sem_carteira, carteira_atual=carteira_atual,
        lojas=lojas, loja=loja, agenda_dia=agenda_dia, qs=qs, sem_periodo=sem_periodo, total_rede=total_rede,
        total_sem_carteira=total_sem_carteira, contagem=contagem, colunas_def=colunas_def, situacao=situacao)


@_exige_acesso
def kanban(request):
    """O Kanban. Filtros (07/12/2026: "Coloca os mesmos filtros que tem no modulo de fibras"): os do /fibras —
    situação, vendedor, nº da venda, ordem/protocolo, só B2B e período De/Até (abre no mês, como lá) — mais a
    busca livre, a carteira e a loja. O coordenador vê as carteiras dele; o gerente, a loja dele.

    ``?agenda=hoje|AAAA-MM-DD`` (14/12/2026: "um botão chamativo para mostrar tudo que está agendado para o dia"):
    o que está agendado para aquele dia, de qualquer mês de venda (o período não corta), com os outros filtros."""
    from fibras import views as fv

    user = request.user
    s = _selecao(request)
    superadmin, filtros, de, ate, busca, coord_ids = s.superadmin, s.filtros, s.de, s.ate, s.busca, s.coord_ids
    carteira, carteiras, sem_carteira, carteira_atual = s.carteira, s.carteiras, s.sem_carteira, s.carteira_atual
    lojas, loja, agenda_dia, qs, sem_periodo = s.lojas, s.loja, s.agenda_dia, s.qs, s.sem_periodo
    total_rede, total_sem_carteira = s.total_rede, s.total_sem_carteira
    contagem, colunas_def, situacao = s.contagem, s.colunas_def, s.situacao
    ver_tudo = request.GET.get('ver') or ''

    situacoes = [(k, r, contagem.get(k, 0)) for k, r in colunas_def]
    if situacao:
        colunas_def = [c for c in colunas_def if c[0] == situacao]
        contagem = {situacao: contagem.get(situacao, 0)}
    campos = ('id', 'numero_da_venda', 'cliente', 'plano', 'valor', 'pdv', 'vendedor', 'data_da_venda',
              'data_agendamento', 'status', 'status_manual')

    # O número do botão "Agendadas para hoje": com os mesmos filtros da tela, menos o período.
    do_dia = sem_periodo.filter(data_agendamento=timezone.localdate())
    if situacao:
        do_dia = do_dia.filter(status=situacao)
    agendadas_hoje = do_dia.count()
    agenda = _agenda_do_dia(qs, agenda_dia, situacao, campos) if agenda_dia else None

    colunas, ids = [], []
    for chave, rotulo in ([] if agenda else colunas_def):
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
    gerentes = _resumo_gerentes() if superadmin else None

    total = sum(contagem.values())
    resumo = []
    for chave, rotulo, icone, status in GRUPOS_RESUMO:
        n = sum(contagem.get(st, 0) for st in status)
        resumo.append({'chave': chave, 'rotulo': rotulo, 'icone': icone, 'n': n,
                       'pct': round(n * 100 / total) if total else 0})
    for col in colunas:
        col['pct'] = round(col['total'] * 100 / total) if total else 0

    def link(**mudar):
        q = request.GET.copy()
        q.pop('ver', None)
        for k, v in mudar.items():
            if v:
                q[k] = v
            else:
                q.pop(k, None)
        return '?' + q.urlencode() if q else request.path

    if agenda:
        agenda['url_ontem'] = link(agenda=(agenda_dia - timedelta(days=1)).isoformat())
        agenda['url_amanha'] = link(agenda=(agenda_dia + timedelta(days=1)).isoformat())
        agenda['url_quadro'] = link(agenda='')

    rotulos = dict(Fibra.STATUS_CHOICES)
    filtros_ativos = []
    if carteira_atual:
        filtros_ativos.append({'rotulo': f"Carteira {carteira_atual['nome']}", 'url': link(carteira='', loja='')})
    for chave, valor, rotulo in (('loja', loja, f'Loja {loja}'),
                                 ('status', situacao, f'Situação: {rotulos.get(situacao, situacao)}'),
                                 ('vendedor', filtros['vendedor'], f"Vendedor “{filtros['vendedor']}”"),
                                 ('venda', filtros['venda'], f"Venda “{filtros['venda']}”"),
                                 ('ordem', filtros['ordem'], f"Ordem/protocolo “{filtros['ordem']}”"),
                                 ('b2b', filtros['b2b'], 'Só B2B (CNPJ)'),
                                 ('q', busca, f'Busca “{busca}”')):
        if valor:
            filtros_ativos.append({'rotulo': rotulo, 'url': link(**{chave: ''})})
    # Trocar de carteira solta a loja (ela pode não ser da carteira nova).
    for c in carteiras:
        c['url'] = link(carteira=c['id'], loja='')
        c['ativo'] = c['id'] == carteira
    for col in colunas:
        col['url_mais'] = link(ver=col['chave']) + '#af-col-' + col['chave']

    ctx_periodo = fv._ctx_periodo(request, de, ate)
    if ctx_periodo['periodo_ativo']:
        # O "x" do período mostra tudo (sem ele, a tela voltaria para o mês), como no /fibras.
        ctx_periodo['sem_periodo_url'] = link(de='', ate='', periodo='todos')
    if agenda:
        ctx_periodo['periodo_ativo'] = False  # a agenda é do dia: o período da venda não vale aqui

    minha_loja = None
    if not superadmin:
        minha_loja = getattr(getattr(user, 'sector', None), 'name', '') or ''

    return render(request, 'acompanhamento_fibras/kanban.html', {
        'colunas': colunas,
        'agenda': agenda,
        'agendadas_hoje': agendadas_hoje,
        'url_agenda_hoje': link(agenda='hoje'),
        'url_exportar': reverse('acompanhamento_fibras:exportar') + link().removeprefix(request.path),
        'total_exportar': agenda['total'] if agenda else total,
        'total': total,
        'resumo': resumo,
        'situacoes': situacoes,
        'filtro_status': situacao,
        'filtro_vendedor': filtros['vendedor'],
        'filtro_venda': filtros['venda'],
        'filtro_ordem': filtros['ordem'],
        'filtro_b2b': filtros['b2b'],
        'loja': loja, 'lojas': lojas, 'busca': busca,
        'mostra_lojas': len(lojas) > 1 or bool(loja),
        'carteira': carteira, 'carteiras': carteiras, 'carteira_atual': carteira_atual,
        'mostra_carteiras': superadmin or len(carteiras) > 1,
        'coordenador': bool(coord_ids),
        've_a_rede': not superadmin and ve_a_rede(user),
        'consultor': not superadmin and e_consultor(user),
        'gerente': not superadmin and e_gerente(user),
        'tem_sem_carteira': bool(sem_carteira),
        'total_sem_carteira': total_sem_carteira,
        'total_rede': total_rede,
        'filtros_ativos': filtros_ativos,
        'qtd_filtros': len(filtros_ativos) + (1 if ctx_periodo['periodo_ativo'] else 0),
        'url_todas_carteiras': link(carteira='', loja=''),
        'url_sem_carteira': link(carteira='sem', loja=''),
        'url_limpar': request.path + ('?agenda=' + agenda_dia.isoformat() if agenda else ''),
        'superadmin': superadmin,
        'config': config,
        'liberado_gerentes': bool(config and config.liberado_gerentes),
        'gerentes': gerentes,
        'minha_loja': minha_loja,
        'limite_coluna': LIMITE_COLUNA,
        **ctx_periodo,
    })


@_exige_acesso
def exportar(request):
    """O Excel do que está na tela: mesmo acesso, mesmos filtros (ou a agenda do dia), sem o limite por coluna."""
    from fibras import views as fv

    from .exportacao import planilha

    s = _selecao(request)
    qs = s.qs.filter(status=s.situacao) if s.situacao else s.qs
    qs = qs.order_by('pdv', 'cliente', 'id') if s.agenda_dia else qs.order_by('-data_da_venda', '-id')

    f = s.filtros
    periodo = fv._ctx_periodo(request, s.de, s.ate)['periodo_rotulo'] or 'Todo o período'
    recorte = [
        ('Agenda do dia' if s.agenda_dia else 'Período da venda', _data(s.agenda_dia) if s.agenda_dia else periodo),
        ('Carteira', s.carteira_atual['nome'] if s.carteira_atual else ''), ('Loja', s.loja),
        ('Situação', dict(Fibra.STATUS_CHOICES).get(s.situacao, '')), ('Vendedor', f['vendedor']),
        ('Nº da venda', f['venda']), ('Ordem / Protocolo', f['ordem']), ('Só B2B (CNPJ)', 'Sim' if f['b2b'] else ''),
        ('Busca', s.busca)]
    return planilha(qs, [(r, v) for r, v in recorte if v])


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
        messages.error(request, 'Só o SUPERADMIN e a Administração liberam o Acompanhamento de Fibras.')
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
        messages.success(request, 'Bloqueado: só o SUPERADMIN e a Administração veem o Acompanhamento de Fibras.')
    return redirect('acompanhamento_fibras:kanban')


def _data(d):
    return d.strftime('%d/%m/%Y') if d else ''


def _quando(dt):
    return timezone.localtime(dt).strftime('%d/%m/%Y %H:%M') if dt else ''


def _observacoes(fibra):
    """As anotações da loja nesta venda, da mais nova para a mais antiga."""
    return [{'texto': o.texto, 'por': o.autor.get_full_name() if o.autor else '', 'quando': _quando(o.criado_em)}
            for o in fibra.observacoes_acompanhamento.select_related('autor')]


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
    }, 'historico': historico, 'tratativas': tratativas, 'observacoes': _observacoes(fibra)})


@_exige_acesso
@require_POST
def observacao(request, pk):
    """Salva uma observação na ficha: quem enxerga a venda pode anotar. Devolve a lista já com a nova."""
    fibra = get_object_or_404(fibras_do_usuario(request.user), pk=pk)
    texto = (request.POST.get('texto') or '').replace('\r\n', '\n').strip()
    erro = ''
    if not texto:
        erro = 'Escreva a observação antes de salvar.'
    elif len(texto) > ObservacaoFibra.LIMITE:
        erro = f'A observação passou do limite de 2.000 letras (tem {len(texto)}).'
    if erro:
        return JsonResponse({'ok': False, 'erro': erro}, status=400)
    ObservacaoFibra.objects.create(fibra=fibra, autor=request.user, texto=texto)
    return JsonResponse({'ok': True, 'mensagem': 'Observação salva.', 'observacoes': _observacoes(fibra)})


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
