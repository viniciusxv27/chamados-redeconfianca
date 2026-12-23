"""Contestar uma venda na Conferência D-1: abre o chamado para a Ilha de Qualidade, categoria "Contestação VivoGO" (23/12/2026).

O chamado novo dispara o aviso do portal e o webhook do WhatsApp, por isso leva o número e o link da venda, a loja, o vendedor
e o item, mas não o nome nem o CPF/CNPJ do cliente. Uma venda tem um chamado aberto por vez; fechado o anterior, pode abrir outro.
"""
import re

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.http import require_POST

from .ilha import SETOR, setor
from .indicadores import norm
from .painel_ui import brl
from .permissions import is_superadmin

CATEGORIA = 'Contestação VivoGO'
ENCERRADOS = {'FECHADO', 'RESOLVIDO', 'ENCERRADO_SEM_SOLUCAO', 'REJEITADO'}
_VENDA = re.compile(r'^Contestação VivoGO · Venda #(\d+)\b')


def _titulo(venda_id):
    return f'{CATEGORIA} · Venda #{venda_id}'


def _categoria(s, criar=False):
    from tickets.models import Category
    achada = next((c for c in Category.objects.filter(sector=s, name__icontains='contesta')
                   if norm(c.name).replace(' ', '') == norm(CATEGORIA).replace(' ', '')), None)
    if achada or not criar:
        return achada
    return Category.objects.get_or_create(sector=s, name=CATEGORIA)[0]


def chamados(vendas):
    """{venda: {id, status, aberto}} — o chamado mais novo de cada venda."""
    from tickets.models import Ticket
    s = setor()
    c = _categoria(s) if s else None
    if not c:
        return {}
    vendas, rot, saida = set(vendas), dict(Ticket.STATUS_CHOICES), {}
    for pk, titulo, st in Ticket.objects.filter(category=c, title__startswith=f'{CATEGORIA} · Venda #').order_by('pk') \
            .values_list('pk', 'title', 'status'):
        m = _VENDA.match(titulo)
        if m and int(m[1]) in vendas:
            saida[int(m[1])] = {'id': pk, 'status': rot.get(st, st), 'aberto': st not in ENCERRADOS}
    return saida


def _item(venda, codigo):
    """(nome, valor) do item ``S<id>`` ou ``P<id>`` da venda; None se não é dela."""
    from .models import VendaProduto, VendaServico
    lado, pk = codigo[:1], codigo[1:]
    if not pk.isdecimal() or lado not in 'SP':
        return None
    x = (VendaServico if lado == 'S' else VendaProduto).objects.filter(venda=venda, pk=pk).first()
    if not x:
        return None
    return (x.plano_novo or x.servico, x.receita or x.valor_plano) if lado == 'S' else (x.nome_produto, x.valor_venda)


def _erro(txt, status):
    return JsonResponse({'ok': False, 'erro': txt}, status=status)


@login_required
@require_POST
def contestar(request):
    from tickets.models import Ticket, TicketLog

    from .models import Venda
    if not is_superadmin(request.user):    # a Conferência D-1 é só do SUPERADMIN
        return _erro('Só o SUPERADMIN contesta por aqui.', 403)
    venda_id = request.POST.get('venda', '')
    motivo = request.POST.get('motivo', '').strip()[:2000]
    s = setor()
    if not s:
        return _erro(f'O setor {SETOR} não existe no cadastro.', 400)
    with transaction.atomic():
        # A trava na venda faz o segundo clique esperar e achar o chamado do primeiro.
        venda = Venda.objects.select_for_update().filter(pk=venda_id).first() if venda_id.isdecimal() else None
        if not venda:
            return _erro('Venda não encontrada.', 404)
        item = _item(venda, request.POST.get('item', ''))
        if not item:
            return _erro('Este item não é desta venda.', 400)
        if not motivo:
            return _erro('Escreva o motivo da contestação.', 400)
        ja = chamados([venda.pk]).get(venda.pk)
        if not (ja and ja['aberto']):
            ja = None
            vendedor = venda.vendedor.get_full_name() if venda.vendedor else '-'
            loja = venda.loja.name if venda.loja else venda.pdv_nome
            link = request.build_absolute_uri(reverse('vendas:venda_detail', args=[venda.pk]))
            linhas = [('Venda', f'#{venda.pk}, de {timezone.localtime(venda.data_venda):%d/%m/%Y}'), ('Loja', loja), ('Vendedor', vendedor),
                      ('Item contestado', item[0] or '-'), ('Valor no portal', brl(float(item[1] or 0))), ('Motivo', motivo),
                      ('Abrir a venda', link)]
            c = _categoria(s, criar=True)
            tk = Ticket.objects.create(
                title=f'{_titulo(venda.pk)} · {loja}'[:200], sector=s, category=c, created_by=request.user, requires_approval=c.requires_approval,
                description=''.join(f'<p><strong>{escape(r)}:</strong> {escape(v)}</p>' for r, v in linhas))
            TicketLog.objects.create(ticket=tk, user=request.user, new_status='ABERTO', observation='Chamado criado pela Conferência D-1')
    numero = ja['id'] if ja else tk.pk
    return JsonResponse({'ok': True, 'ja': bool(ja), 'chamado': numero, 'url': reverse('ticket_detail', args=[numero])})
