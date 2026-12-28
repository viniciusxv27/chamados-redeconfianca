"""O que a central mostra: chamados da loja, pendências fiscais do SAP, check-list e a agenda."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

STATUS_FECHADOS = ['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO', 'REJEITADO']


def lojas():
    from users.models import Sector
    return Sector.objects.filter(name__istartswith='Loja').order_by('name')


def e_loja(setor):
    return bool(setor and setor.name.lower().startswith('loja'))


def loja_principal(user):
    """A loja do setor principal (a que entra no ranking da Missão Guardião), ou None."""
    return user.sector if e_loja(user.sector) else None


def lojas_da_pessoa(user):
    """As lojas que a pessoa atende: a do setor principal e, depois, os outros setores dela que são loja (28/12/2026)."""
    principal = loja_principal(user)
    outras = sorted((s for s in user.sectors.all() if e_loja(s) and s.id != user.sector_id), key=lambda s: s.name.lower())
    return ([principal] if principal else []) + outras


def loja_pedida(request, lojas):
    """A loja do ``loja=`` da tela, entre as que a pessoa atende; sem ele, a primeira (a principal).

    Loja que não é dela: ao abrir a tela cai na primeira; num envio de quem atende mais de uma volta None (recusado),
    para o registro não ir parar em outra loja sem a pessoa perceber. Com uma loja só, vale sempre a dela.
    """
    pedido = str(request.GET.get('loja') or request.POST.get('loja') or '')
    if pedido.isdigit():
        achada = next((l for l in lojas if l.id == int(pedido)), None)
        if achada is not None or (request.method == 'POST' and len(lojas) > 1):
            return achada
    return lojas[0] if lojas else None


# ── Chamados ─────────────────────────────────────────────────────────────────
def chamados_abertos(loja):
    """Chamados abertos por gente da loja (setor principal) que ainda não foram resolvidos."""
    from tickets.models import Ticket
    return (Ticket.objects.filter(created_by__sector=loja).exclude(status__in=STATUS_FECHADOS)
            .select_related('sector', 'created_by', 'assigned_to').order_by('-created_at'))


# ── Pendências fiscais (Visão SAP, aba "Sem NF") ─────────────────────────────
def pendencias_fiscais(loja):
    """Linhas "Sem NF" da loja ainda em aberto no SAP, como a Visão SAP conta.

    Devolve ``{'total', 'mes', 'pdvs', 'disponivel'}``: total de todos os meses e o
    do mês corrente. A loja do portal ("Loja Glória") casa com o PDV do SAP
    ("GLÓRIA", "L220") pela mesma normalização da Visão SAP.
    """
    try:
        from auditoria_sap.models import LinhaAuditoria, q_da_tela, q_valor_desprezivel
        from auditoria_sap.permissions import normalizar_loja
        alvo = normalizar_loja(loja.name)
        # order_by() vazio: a ordenação padrão do modelo entraria no DISTINCT e repetiria o PDV.
        pdvs = sorted(p for p in LinhaAuditoria.objects.exclude(pdv='').order_by().values_list('pdv', flat=True).distinct()
                      if normalizar_loja(p) == alvo)
        qs = (LinhaAuditoria.objects.filter(q_da_tela('sem_nf'), pdv__in=pdvs, resolvida=False, ativa=True)
              .exclude(q_valor_desprezivel()))
        hoje = timezone.localdate()
        return {'disponivel': True, 'pdvs': pdvs, 'total': qs.count(),
                'mes': qs.filter(data_venda__year=hoje.year, data_venda__month=hoje.month).count(),
                'pdv': pdvs[0] if pdvs else ''}
    except Exception:  # noqa: BLE001 — a central não cai se o espelho do SAP estiver fora
        return {'disponivel': False, 'pdvs': [], 'total': 0, 'mes': 0, 'pdv': ''}


# ── Renova da loja (/renova/ e /sap/renova/) ────────────────────────────────
def _situacao_renova(r):
    """(rótulo, tom do selo) de uma avaliação, na ordem em que ela anda."""
    if r.reprovada:
        return 'Reprovada', 'vermelho'
    if r.aguardando_aprovacao:
        return 'Aguardando gerente', 'amarelo'
    if r.recebimento == r.CHEGOU:
        return 'Chegou', 'verde'
    if r.recebimento == r.NAO_CHEGOU:
        return 'Não chegou', 'vermelho'
    return 'Aguardando chegada', 'azul'


def renova_da_loja(loja, limite=5):
    """Avaliações do Vini Renova (/renova/) feitas na loja: números do mês e as mais recentes."""
    try:
        from django.db.models import Count, Q

        from renova import checklist
        from renova.models import Renova
        base = Renova.objects.filter(loja=loja)
        hoje = timezone.localdate()
        numeros = base.aggregate(
            no_mes=Count('id', filter=Q(criado_em__year=hoje.year, criado_em__month=hoje.month)),
            a_aprovar=Count('id', filter=Q(aprovacao=Renova.AGUARDANDO_GERENTE)),
            aguardando=Count('id', filter=Q(aprovacao=Renova.APROVADA, recebimento=Renova.PENDENTE)
                             & ~Q(parecer=checklist.NAO_APROVADO)),
            nao_chegaram=Count('id', filter=Q(recebimento=Renova.NAO_CHEGOU)),
        )
        recentes = []
        for r in base.order_by('-criado_em')[:limite]:
            rotulo, tom = _situacao_renova(r)
            recentes.append({'obj': r, 'situacao': rotulo, 'tom': tom})
        return {'disponivel': True, **numeros, 'recentes': recentes}
    except Exception:  # noqa: BLE001 — a central não cai se o módulo der erro
        return {'disponivel': False, 'recentes': []}


def sap_renova_da_loja(loja, limite=5):
    """Vendas com Renova no SAP (ZVNB, /sap/renova/) da loja: as que estão sem chamado de Renova."""
    try:
        from auditoria_sap.models import VendaRenova
        base = VendaRenova.objects.filter(setor=loja, ativa=True)
        sem = base.filter(chamado__isnull=True, dispensada=False)
        hoje = timezone.localdate()
        no_mes = base.filter(data_fatura__year=hoje.year, data_fatura__month=hoje.month)
        return {
            'disponivel': True,
            'sem_chamado': sem.count(),
            'sem_chamado_mes': sem.filter(data_fatura__year=hoje.year, data_fatura__month=hoje.month).count(),
            'mes_total': no_mes.count(),
            'mes_com_chamado': no_mes.filter(chamado__isnull=False).count(),
            'recentes': list(sem.order_by('-data_fatura', '-ordem')[:limite]),
        }
    except Exception:  # noqa: BLE001
        return {'disponivel': False, 'recentes': []}


# ── Check-list ───────────────────────────────────────────────────────────────
def itens_do_dia(loja, dia):
    """Itens ativos da loja com a marcação do dia (feito, por quem, a que horas)."""
    from .models import ItemChecklist, MarcacaoChecklist
    itens = list(ItemChecklist.objects.filter(loja=loja, ativo=True))
    feitos = {m.item_id: m for m in MarcacaoChecklist.objects.filter(item__in=itens, data=dia).select_related('feito_por')}
    agora = timezone.localtime()
    linhas = []
    for item in itens:
        m = feitos.get(item.id)
        atrasado = (not m and item.horario and dia == agora.date() and agora.time() > item.horario) or \
                   (not m and dia < agora.date())
        linhas.append({'item': item, 'marcacao': m, 'atrasado': bool(atrasado)})
    return linhas


def copiar_checklist(origem, destino, por, substituir=False):
    """Copia os itens ativos de uma loja para outra. Devolve quantos itens entraram."""
    from .models import ItemChecklist
    with transaction.atomic():
        if substituir:
            # update() não aciona o auto_now: a data da remoção vai à mão (o ranking a usa
            # para saber até que dia o item era previsto).
            ItemChecklist.objects.filter(loja=destino, ativo=True).update(ativo=False, atualizado_em=timezone.now())
        base = (ItemChecklist.objects.filter(loja=destino, ativo=True).order_by('-ordem')
                .values_list('ordem', flat=True).first() or 0)
        existentes = {t.lower() for t in ItemChecklist.objects.filter(loja=destino, ativo=True).values_list('titulo', flat=True)}
        novos = []
        for i, item in enumerate(ItemChecklist.objects.filter(loja=origem, ativo=True), start=1):
            if item.titulo.lower() in existentes:
                continue
            novos.append(ItemChecklist(loja=destino, titulo=item.titulo, horario=item.horario,
                                       ordem=base + i, criado_por=por))
        ItemChecklist.objects.bulk_create(novos)
    return len(novos)


# ── Agenda (Rotina Gerencial) ────────────────────────────────────────────────
DIAS_CURTOS = ['SEG', 'TER', 'QUA', 'QUI', 'SEX', 'SÁB', 'DOM']


def agenda_da_semana(pessoa, segunda):
    """As atividades da Rotina Gerencial da pessoa na semana que começa em ``segunda``.

    ``None`` quando a pessoa não tem rotina ativa. Cada dia traz as atividades
    em ordem de horário, com a conclusão daquele dia.
    """
    from rotina.models import CORES_CATEGORIA, ConclusaoAtividade, RotinaGerencial
    rotina = RotinaGerencial.objects.filter(user=pessoa, ativa=True).first()
    if rotina is None:
        return None
    ultimo = 6 if (rotina.com_domingo or rotina.atividades.filter(dia_semana=6).exists()) else 5
    fim = segunda + timedelta(days=ultimo)
    atividades = list(rotina.atividades.order_by('dia_semana', 'inicio'))
    feitas = set(ConclusaoAtividade.objects.filter(atividade__rotina=rotina, data__range=(segunda, fim))
                 .values_list('atividade_id', 'data'))
    hoje = timezone.localdate()
    dias = []
    for n in range(ultimo + 1):
        data = segunda + timedelta(days=n)
        itens = [{'atividade': a, 'cor': CORES_CATEGORIA.get(a.categoria, {}).get('cor', '#9CA3AF'),
                  'feita': (a.id, data) in feitas,
                  'perdida': (a.id, data) not in feitas and data < hoje}
                 for a in atividades if a.dia_semana == n]
        dias.append({'data': data, 'curto': DIAS_CURTOS[n], 'hoje': data == hoje, 'itens': itens})
    # Dia que a agenda abre: hoje, se a semana é esta; senão o primeiro dia.
    foco = next((n for n, d in enumerate(dias) if d['hoje']), 0)
    return {'rotina': rotina, 'dias': dias, 'inicio': segunda, 'fim': fim, 'foco': foco,
            'total': sum(len(d['itens']) for d in dias),
            'feitas': sum(1 for d in dias for i in d['itens'] if i['feita'])}


# ── Contagem de estoque LVUT (24/11/2026: registrada pela loja, vale pontos) ──
VISUAL_ESTOQUE = {
    'SMARTPHONES': ('fa-mobile-alt', 'laranja'),
    'ELETRONICOS': ('fa-headphones', 'verde'),
    'SIMCARD': ('fa-sim-card', 'azul'),
    'PELICULAS': ('fa-shield-alt', 'cinza'),
}


def numeros_da_contagem(post):
    """(itens contados, divergências, erro) do formulário de contagem LVUT (central e Missão Guardião).

    Itens contados é obrigatório (27/11/2026): o Protocolo de Recuperação desconta as divergências em
    aberto na proporção do que foi contado. As divergências não passam do contado.
    """
    itens = (post.get('itens_contados') or '').strip()
    div = (post.get('divergencias') or '0').strip()
    if not itens.isdigit() or not 0 < int(itens) <= 1000000:
        return None, None, 'Informe quantos itens foram contados (número maior que zero).'
    if not div.isdigit() or int(div) > 1000000:
        return None, None, 'Informe as divergências em número (0 se bateu tudo).'
    if int(div) > int(itens):
        return None, None, 'As divergências não podem passar do número de itens contados.'
    return int(itens), int(div), ''


def contagem_estoque(loja, hoje=None):
    """Cada categoria com a última contagem da loja e a situação na semana (segunda a domingo).

    Contada nesta semana = verde; na semana passada = amarelo (a desta está pendente); antes disso ou
    nunca = vermelho.
    """
    from .models import ContagemEstoque
    hoje = hoje or timezone.localdate()
    segunda = hoje - timedelta(days=hoje.weekday())
    ultimas = {}
    for c in (ContagemEstoque.objects.filter(loja=loja, data__gte=hoje - timedelta(days=90))
              .select_related('feito_por').order_by('-data', '-feito_em')):
        ultimas.setdefault(c.categoria, c)
    saida = []
    for chave, nome in ContagemEstoque.CATEGORIAS:
        icone, cor = VISUAL_ESTOQUE[chave]
        ultima = ultimas.get(chave)
        if ultima and ultima.data >= segunda:
            status, tom = 'Contada na semana', 'verde'
        elif ultima and ultima.data >= segunda - timedelta(days=7):
            status, tom = 'Pendente na semana', 'amarelo'
        else:
            status, tom = 'Atrasada' if ultima else 'Nunca contada', 'vermelho'
        saida.append({'chave': chave, 'nome': nome, 'icone': icone, 'cor': cor, 'ultima': ultima,
                      'status': status, 'tom': tom, 'em_dia': tom == 'verde'})
    return saida
