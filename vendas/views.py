import csv
import json
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from io import BytesIO
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db import transaction
from django.db.models import Count, DecimalField, F, Q, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from users.models import Sector, User

from . import bundles, catalogo, cnpj, edicao, slv
from .models import (FORMAS_PAGAMENTO, SEGMENTACOES, BundleCampanha, Cliente, ConfiguracaoVendas,
                     ImportacaoPrecos, ItemPreco, Plano, PlanoForaPortfolio, RegistroAlteracao, ServicoAdicional, Venda, VendaProduto, VendaServico,
                     VerificacaoD1)
from .equipe import escolher as escolher_equipe
from .equipe import opcoes as opcoes_da_equipe
from .permissions import (e_de_loja, exige, is_superadmin, lojas_da_equipe, pode, ve_rede, vendas_do_usuario,
                          vendedores_da_equipe)
from .clientes import buscar_historico
from .importacao import registrar_importacao
from .indicadores import GRUPOS_DE_PILAR, PILARES, vendas_do_pilar
from .services import importar_tabela_precos

logger = logging.getLogger(__name__)


def _parse_decimal(raw):
    if raw in (None, ''):
        return None
    txt = str(raw).replace('R$', '').replace(' ', '').strip()
    if ',' in txt and '.' in txt:
        txt = txt.replace('.', '').replace(',', '.')
    elif ',' in txt:
        txt = txt.replace(',', '.')
    try:
        return Decimal(txt)
    except (InvalidOperation, ValueError):
        return None


def _meia_noite(dia):
    return timezone.make_aware(datetime.combine(dia, time.min))


def _data(texto):
    try:
        return parse_date(texto)
    except ValueError:          # 31/02 escrito na URL: o filtro não vale, em vez de derrubar a tela
        return None


def _filtrar_vendas(request):
    """Aplica os filtros de GET e devolve (queryset, filtros_dict, filter_query_string)."""
    # O recorte vem antes de qualquer filtro: vendedor só enxerga o que é dele,
    # e nenhum parâmetro de URL contorna isso.
    qs = vendas_do_usuario(
        request.user, Venda.objects.select_related('loja', 'vendedor').all())

    search = request.GET.get('search', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    loja_id = request.GET.get('loja', '').strip()
    vendedor_id = request.GET.get('vendedor', '').strip()
    tipo_venda = request.GET.get('tipo_venda', '').strip()
    comprovante = request.GET.get('comprovante', '').strip()
    tipo_servico = request.GET.get('servico', '').strip()
    fake = request.GET.get('fake', '').strip()
    editado = '1' if request.GET.get('editado', '').strip() == '1' else ''
    item = request.GET.get('item', '').strip()[:255]
    delta = '1' if request.GET.get('delta', '').strip() == '1' else ''
    pilar = request.GET.get('pilar', '').strip()
    pilar = pilar if pilar in dict(PILARES) or pilar in GRUPOS_DE_PILAR else ''
    # 29/12/2026: "Abaixo na hierarquia" do gerente e do coordenador; fora da equipe dele não vale nada.
    da_equipe = escolher_equipe(request.user, request.GET.get('equipe', '').strip())

    if da_equipe.valor:
        qs = qs.filter(da_equipe.q)
    if search:
        achou = (Q(cliente_nome__icontains=search) | Q(cliente_cpf__icontains=search)
                 | Q(pdv_nome__icontains=search) | Q(id__icontains=search) | Q(vendedor_nome__icontains=search))
        if search.isdecimal() and len(search) < 16:
            achou |= Q(id_vivogo=int(search))
        qs = qs.filter(achou)
    # Pela data e hora, e não por __date: assim o banco usa o índice (são mais de 300 mil vendas com as do Vivo GO).
    if _data(date_from):
        qs = qs.filter(data_venda__gte=_meia_noite(_data(date_from)))
    if _data(date_to):
        qs = qs.filter(data_venda__lt=_meia_noite(_data(date_to) + timedelta(days=1)))
    if loja_id.isdigit():
        qs = qs.filter(loja_id=int(loja_id))
    if vendedor_id.isdigit():
        qs = qs.filter(vendedor_id=int(vendedor_id))
    if tipo_venda:
        qs = qs.filter(tipo_venda=tipo_venda)
    if comprovante:
        qs = qs.filter(comprovante_fiscal=comprovante)
    if tipo_servico in dict(VendaServico.TIPOS):
        qs = qs.filter(pk__in=VendaServico.objects.filter(tipo_servico=tipo_servico).values('venda_id'))
    if pilar:
        qs = qs.filter(vendas_do_pilar(pilar))
    if fake == '1':
        # [Venda de serviços.RF001] conferência das vendas com número fictício.
        qs = qs.filter(numero_fake=True)
    if item:
        # 22/12/2026: clicar num produto ou serviço da tela inicial abre as vendas que o levaram. O que o D-1 excluiu não
        # entra, como nos números do topo.
        qs = qs.filter(Q(pk__in=VendaProduto.objects.filter(nome_produto=item, d1_excluido=False).values('venda_id'))
                       | Q(pk__in=VendaServico.objects.filter(servico=item, d1_excluido=False).values('venda_id')))
    if delta:
        # As vendas que formam o "Delta dos planos" do topo.
        qs = qs.filter(pk__in=VendaServico.objects.filter(d1_excluido=False, delta__isnull=False).exclude(delta=0).values('venda_id'))
    if editado:
        # Os mesmos itens que o aviso conta (kpi_editados): o que o D-1 excluiu não entra.
        qs = qs.filter(pk__in=VendaProduto.objects.filter(valor_editado=True, d1_excluido=False).values('venda_id'))

    filtros = {
        'search': search, 'date_from': date_from, 'date_to': date_to,
        'loja': loja_id, 'vendedor': vendedor_id, 'tipo_venda': tipo_venda,
        'comprovante': comprovante, 'servico': tipo_servico, 'fake': fake, 'editado': editado, 'item': item,
        'equipe': da_equipe.valor, 'delta': delta, 'pilar': pilar,
    }
    filter_query_string = urlencode({k: v for k, v in filtros.items() if v})
    return qs, filtros, filter_query_string


@login_required
@exige('modulo.ver')
def dashboard(request):
    qs, filtros, filter_query_string = _filtrar_vendas(request)

    export_format = request.GET.get('export', '')
    if export_format in ('csv', 'xlsx'):
        return venda_export(request)  # o @exige do venda_export barra quem não exporta

    qs = qs.order_by('-data_venda', '-id')
    lista = qs.prefetch_related('produtos__editado_por' if filtros['editado'] else 'produtos', 'servicos')

    try:
        per_page = int(request.GET.get('per_page', '25'))
        if per_page not in (25, 50, 100, 200):
            per_page = 25
    except (ValueError, TypeError):
        per_page = 25

    tem_filtro = any(v for k, v in filtros.items() if k != 'equipe')   # a equipe tem o seletor dela, no topo
    numeros = _numeros_da_lista(qs, filtros, request.user, tem_filtro)
    paginator = Paginator(lista, per_page)
    paginator.count = numeros['kpi_quantidade']
    page = request.GET.get('page')
    try:
        vendas_page = paginator.page(page)
    except PageNotAnInteger:
        vendas_page = paginator.page(1)
    except EmptyPage:
        vendas_page = paginator.page(paginator.num_pages)

    context = {
        'vendas': vendas_page,
        'paginator': paginator,
        'filtros': filtros,
        'filter_query_string': filter_query_string,
        # O aviso "valor final editado à mão" liga e desliga o filtro, sem mexer nos outros.
        'query_editados': urlencode({**{k: v for k, v in filtros.items() if v and k != 'editado'},
                                     **({} if filtros['editado'] else {'editado': '1'})}),
        'per_page': per_page,
        'lojas': Sector.objects.all().order_by('name'),
        'vendedores': User.objects.filter(is_active=True).order_by('first_name', 'last_name'),
        'comprovante_choices': Venda.COMPROVANTE_CHOICES,
        'tipos_servico': VendaServico.TIPOS,
        'pilares': [(k, rot) for k, (rot, _ps) in GRUPOS_DE_PILAR.items()] + PILARES,
        'hoje': timezone.localdate(),
        'aba': 'vendas',
        'tem_filtro': tem_filtro,
        **numeros,
    }
    context['equipe_opcoes'] = opcoes_da_equipe(request.user)
    context['equipe'] = escolher_equipe(request.user, filtros['equipe'])
    context['ve_equipe'] = bool(context['equipe_opcoes']) or ve_rede(request.user)   # a lista diz a loja e quem vendeu
    try:
        from .abertura import montar
        context['abertura'] = montar(request.user, timezone.localdate(), context['equipe'])
    except Exception:  # noqa: BLE001 — os blocos são um extra; lançar e ver venda não pode parar por eles
        logger.exception('A abertura de /vendas/ não montou para o usuário %s', request.user.pk)
    return render(request, 'vendas/dashboard.html', context)


def _receitas(vendas):
    """(produtos, serviços) das vendas, sem o que a auditoria D-1 excluiu."""
    produtos = VendaProduto.objects.filter(venda__in=vendas, d1_excluido=False).aggregate(
        t=Sum(F('valor_venda') * F('qtde'), output_field=DecimalField()))['t']
    servicos = VendaServico.objects.filter(venda__in=vendas, d1_excluido=False).aggregate(t=Sum('valor_plano'))['t']
    return produtos or Decimal('0'), servicos or Decimal('0')


def _quem_mais_vendeu(vendas, campo, rotulo, limite=6):
    linhas = list(vendas.order_by().exclude(**{f'{campo}__isnull': True}).values(campo, rotulo).annotate(n=Count('id')).order_by('-n')[:limite])
    maior = max((x['n'] for x in linhas), default=0) or 1
    return [{**x, 'fatia': round(x['n'] / maior * 100), 'nome': x.get(rotulo) or '—', 'id': x[campo]} for x in linhas]


def _numeros_da_lista(qs, filtros, user, tem_filtro):
    """O que a tela diz da lista de baixo: quantas vendas, as que pedem conferência, a soma e o ranking.

    A lista inteira tem mais de 300 mil vendas (as do Vivo GO vêm desde 2023): a soma só sai com filtro, e o ranking de quem
    vê a rede, sem período escolhido, é o do mês.
    """
    vendas = qs.order_by().values('pk')
    saida = {
        'kpi_quantidade': qs.order_by().count(), 'kpi_fake': qs.order_by().filter(numero_fake=True).count(),
        'kpi_editados': VendaProduto.objects.filter(venda__in=vendas, d1_excluido=False, valor_editado=True).count(),
    }
    if tem_filtro:
        saida['kpi_produtos'], saida['kpi_servicos'] = _receitas(vendas)
        saida['kpi_total'] = saida['kpi_produtos'] + saida['kpi_servicos']
    if ve_rede(user):
        do_ranking, extra = qs, {}
        if not filtros['date_from'] and not filtros['date_to']:
            inicio = timezone.localdate().replace(day=1)
            do_ranking, extra = qs.filter(data_venda__gte=_meia_noite(inicio)), {'date_from': inicio.isoformat()}
        saida['por_loja'] = _quem_mais_vendeu(do_ranking, 'loja', 'loja__name')
        saida['por_vendedor'] = _quem_mais_vendeu(do_ranking, 'vendedor', 'vendedor__first_name')
        saida['ranking_do_mes'] = bool(extra)
        saida['ranking_query'] = urlencode({**{k: v for k, v in filtros.items() if v}, **extra})
    return saida


def _indicadores(qs, user):
    """Os números de um conjunto de vendas, no recorte de quem olha: o painel do app e o do assistente.

    Tudo sai do mesmo queryset filtrado da listagem, senão o total brigaria com a soma dela.
    """
    hoje = timezone.localdate()
    inicio_mes = hoje.replace(day=1)
    vendas = Venda.objects.filter(pk__in=qs.order_by().values('pk'))
    geral = vendas.aggregate(n=Count('pk'), no_mes=Count('pk', filter=Q(data_venda__date__gte=inicio_mes)),
                             hoje=Count('pk', filter=Q(data_venda__date=hoje)), fake=Count('pk', filter=Q(numero_fake=True)))

    # O que a auditoria D-1 excluiu (venda inexistente, duplicada, inelegível) sai da conta.
    produtos = VendaProduto.objects.filter(venda__in=vendas.values('pk'), d1_excluido=False)
    servicos = VendaServico.objects.filter(venda__in=vendas.values('pk'), d1_excluido=False)
    dos_produtos = produtos.aggregate(t=Sum(F('valor_venda') * F('qtde'), output_field=DecimalField()), pecas=Sum('qtde'),
                                      editados=Count('pk', filter=Q(valor_editado=True)))
    dos_servicos = servicos.aggregate(t=Sum('valor_plano'), delta=Sum('delta'))

    receita_produtos = dos_produtos['t'] or Decimal('0')
    receita_servicos = dos_servicos['t'] or Decimal('0')
    total = receita_produtos + receita_servicos
    quantidade = geral['n']
    pecas = dos_produtos['pecas'] or 0

    # Série dos últimos 30 dias, para o gráfico de barras.
    serie = {}
    for linha in (vendas.filter(data_venda__date__gte=hoje - timedelta(days=29))
                  .annotate(dia=TruncDate('data_venda'))
                  .values('dia').annotate(n=Count('id')).order_by('dia')):
        serie[linha['dia']] = linha['n']
    dias_serie = []
    for i in range(29, -1, -1):
        d = hoje - timedelta(days=i)
        dias_serie.append({'dia': d, 'n': serie.get(d, 0)})
    pico = max((x['n'] for x in dias_serie), default=0) or 1
    for x in dias_serie:
        x['altura'] = round(x['n'] / pico * 100)

    indicadores = {
        'kpi_total': total,
        'kpi_quantidade': quantidade,
        'kpi_ticket': (total / quantidade) if quantidade else Decimal('0'),
        'kpi_pecas': pecas,
        'kpi_produtos': receita_produtos,
        'kpi_servicos': receita_servicos,
        'kpi_no_mes': geral['no_mes'],
        'kpi_hoje': geral['hoje'],
        'kpi_fake': geral['fake'],
        'kpi_delta': dos_servicos['delta'] or Decimal('0'),
        'kpi_editados': dos_produtos['editados'],
        'serie_dias': dias_serie,
        'top_produtos': list(produtos.values('nome_produto')
                             .annotate(n=Sum('qtde'),
                                       total=Sum(F('valor_venda') * F('qtde'),
                                                 output_field=DecimalField()))
                             .order_by('-total')[:6]),
        'por_tipo_servico': [{'tipo': dict(VendaServico.TIPOS).get(l['tipo_servico'], l['tipo_servico'] or 'Outro'), 'codigo': l['tipo_servico'],
                              'n': l['n'], 'delta': l['delta'] or Decimal('0')}
                             for l in servicos.values('tipo_servico').annotate(n=Count('id'), delta=Sum('delta'))
                             .order_by('-n')],
        'top_servicos': list(servicos.values('servico')
                             .annotate(n=Count('id'), total=Sum('valor_plano'))
                             .order_by('-total')[:6]),
    }
    # 18/12/2026: barra proporcional ao maior em cada lista (o desenho novo de /vendas/).
    for chave, campo in (('top_produtos', 'total'), ('por_tipo_servico', 'n'), ('top_servicos', 'total')):
        maior = max((abs(x[campo] or 0) for x in indicadores[chave]), default=0) or 1
        for x in indicadores[chave]:
            x['fatia'] = round(abs(x[campo] or 0) / maior * 100)
    # O ranking de gente e de loja só faz sentido para quem vê mais de uma.
    if ve_rede(user):
        indicadores['por_loja'] = _quem_mais_vendeu(vendas, 'loja', 'loja__name')
        indicadores['por_vendedor'] = _quem_mais_vendeu(vendas, 'vendedor', 'vendedor__first_name')
    return indicadores


@login_required
@exige('modulo.ver')
def venda_detail(request, pk):
    # O recorte vale aqui também: sem isso, trocar o número na URL abriria a
    # venda de qualquer um.
    venda = get_object_or_404(
        vendas_do_usuario(request.user, Venda.objects.select_related('loja', 'vendedor')
                          .prefetch_related('produtos', 'produtos__editado_por', 'servicos', 'servicos__plano', 'pagamentos',
                                            'servicos__plano_anterior', 'servicos__servico_adicional')), pk=pk,
    )
    superadmin = is_superadmin(request.user)
    historico = por_campo = lancamento = None
    # O histórico da venda: SUPERADMIN, quem vê a rede e — desde 11/11/2026 — o vendedor
    # da venda (ou quem a lançou), para acompanhar o que mudaram nas vendas dele.
    da_pessoa = request.user.pk in (venda.vendedor_id, venda.created_by_id)
    if superadmin or ve_rede(request.user) or da_pessoa:
        linhas = RegistroAlteracao.objects.filter(venda_id=venda.pk, tipo__in=edicao.TIPOS_VENDA)
        historico = _lotes_do_historico(linhas)
        por_campo = _historico_por_campo(linhas)
        lancamento = _lancamento(venda)
    # Serviços e produtos têm cada um a sua conferência ("-parte": serviços primeiro).
    verificacoes_d1 = list(VerificacaoD1.objects.filter(venda=venda).select_related('verificado_por').order_by('-parte'))
    return render(request, 'vendas/venda_detail.html', {
        'venda': venda,
        'aba': 'vendas',
        'verificacoes_d1': verificacoes_d1,
        'ver_d1': is_superadmin(request.user),  # a esteira é só do SUPERADMIN por enquanto
        'contestar_d1': da_pessoa,
        'pode_editar': superadmin,
        'versao': edicao.versao(venda) if superadmin else '',
        'bloqueios_exclusao': edicao.ligacoes_que_impedem(venda) if superadmin else [],
        'historico_venda': historico,
        'historico_por_campo': por_campo,
        'lancamento': lancamento,
    })


# ---------------------------------------------------------------------------
# Editar e excluir venda — só o SUPERADMIN, tudo no histórico (vendas/edicao.py)
# ---------------------------------------------------------------------------
def _so_superadmin(view):
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not is_superadmin(request.user):
            messages.error(request, 'Só o SUPERADMIN edita, exclui ou vê o histórico de alterações das vendas.')
            return redirect('vendas:dashboard' if pode(request.user, 'modulo.ver') else 'home')
        return view(request, *args, **kwargs)
    return _view


def _lotes_do_historico(qs):
    """As linhas do histórico juntas por edição (lote), da mais nova para a mais antiga."""
    lotes, por_lote = [], {}
    for h in qs.order_by('-quando', '-id'):
        chave = h.lote or f'id{h.pk}'
        if chave not in por_lote:
            por_lote[chave] = {'lote': chave, 'quando': h.quando, 'usuario_nome': h.usuario_nome, 'motivo': h.motivo,
                               'venda_id': h.venda_id, 'pdv': h.pdv, 'excluida': False, 'linhas': [], 'fotografia': None,
                               'resumo': ''}
            lotes.append(por_lote[chave])
        lote = por_lote[chave]
        if h.tipo == 'VENDA_EXCLUIDA':
            lote['excluida'] = True
            if h.campo == 'fotografia':
                try:
                    foto = json.loads(h.antes)
                except (TypeError, ValueError):
                    foto = None
                if isinstance(foto, dict):
                    formas = dict(Venda._meta.get_field('forma_pagamento').choices)
                    data = parse_datetime(foto.get('data_venda') or '')
                    lote['fotografia_data'] = timezone.localtime(data) if data else None
                    lote['fotografia_forma'] = formas.get(foto.get('forma_pagamento'), foto.get('forma_pagamento'))
                    for pg in foto.get('pagamentos') or []:
                        pg['forma_nome'] = formas.get(pg.get('forma'), pg.get('forma'))
                lote['fotografia'] = foto
                lote['fotografia_json'] = h.antes
            else:
                lote['resumo'] = h.antes
            continue
        if h.campo == 'dados':          # o JSON do item removido: fica no banco, a tela mostra o resumo
            continue
        h.item = h.objeto_rotulo.split(' · ', 1)[1] if h.tipo != 'VENDA' and ' · ' in h.objeto_rotulo else ''
        lote['linhas'].append(h)
    for lote in lotes:
        lote['linhas'].reverse()        # dentro da edição, na ordem em que foi gravado
    return lotes


def _historico_por_campo(qs):
    """Cada campo que já mudou na venda, com a linha do tempo (09/12/2026: "historico de alteração de cada campo
    de cada venda"): o valor do lançamento (o "antes" da primeira mudança) e cada troca depois, com quem, quando
    e o motivo. Campo que nunca mudou não aparece: está como foi lançado."""
    campos, por_chave = [], {}
    for h in qs.exclude(tipo='VENDA_EXCLUIDA').exclude(campo='dados').order_by('quando', 'id'):
        chave = (h.tipo, h.objeto_id, h.campo)
        if chave not in por_chave:
            item = h.objeto_rotulo.split(' · ', 1)[1] if h.tipo != 'VENDA' and ' · ' in h.objeto_rotulo else ''
            por_chave[chave] = {'item': item, 'rotulo': h.rotulo, 'tipo': h.get_tipo_display(),
                                'original': h.antes, 'mudancas': []}
            campos.append(por_chave[chave])
        por_chave[chave]['mudancas'].append({'depois': h.depois, 'antes': h.antes, 'quem': h.usuario_nome,
                                             'quando': h.quando, 'motivo': h.motivo})
    for c in campos:
        c['atual'] = c['mudancas'][-1]['depois']
        c['vezes'] = len(c['mudancas'])
    return campos


def _lancamento(venda):
    """O lançamento da venda como evento do histórico (vem da própria venda: quem lançou e quando)."""
    quem = venda.created_by.get_full_name() if venda.created_by_id and venda.created_by else ''
    return {'quando': venda.created_at, 'quem': quem or '—', 'data_venda': venda.data_venda,
            'pdv': venda.pdv_nome or (venda.loja.name if venda.loja_id and venda.loja else ''),
            'vendedor': venda.vendedor.get_full_name() if venda.vendedor_id and venda.vendedor else ''}


@login_required
@_so_superadmin
def venda_editar(request, pk):
    venda = get_object_or_404(Venda.objects.select_related('loja', 'vendedor', 'cliente'), pk=pk)
    erros = []
    post = None
    if request.method == 'POST':
        try:
            n = edicao.editar_venda(pk, request.POST, request.user)
        except edicao.VendaDesatualizada as exc:
            for e in exc.erros:
                messages.error(request, e)
            return redirect('vendas:venda_editar', pk=pk)
        except slv.VendaInvalida as exc:
            erros, post = exc.erros, request.POST
        else:
            if n:
                messages.success(request, f'Venda #{pk} alterada: {n} registro(s) no histórico.')
            else:
                messages.info(request, 'Nada mudou na venda.')
            if not Venda.objects.filter(pk=pk).exists():
                return redirect('vendas:dashboard')
            return redirect('vendas:venda_detail', pk=pk)
        venda = get_object_or_404(Venda.objects.select_related('loja', 'vendedor', 'cliente'), pk=pk)
    form = edicao.formulario(venda, post)
    vendedores = list(User.objects.filter(is_active=True).order_by('first_name', 'last_name'))
    if venda.vendedor and venda.vendedor not in vendedores:
        vendedores.insert(0, venda.vendedor)
    return render(request, 'vendas/venda_editar.html', {
        'venda': venda, 'aba': 'vendas', 'f': form, 'erros': erros, 'versao': edicao.versao(venda),
        'lojas': Sector.objects.all().order_by('name'), 'vendedores': vendedores,
        'planos': Plano.objects.all().order_by('segmentacao', 'nome'),
        'tipos_servico': VendaServico.TIPOS, 'operadoras': VendaServico.OPERADORAS,
        'formas': FORMAS_PAGAMENTO,
        'comprovantes': Venda.COMPROVANTE_CHOICES,
        'bloqueios_exclusao': edicao.ligacoes_que_impedem(venda),
        'recebiveis': _recebiveis_da_venda(venda),
        # Inclusão de produto (11/11/2026): o preço sugerido segue a segmentação do cliente, como na venda nova.
        'segmentacao_cliente': venda.segmentacao_anterior or (venda.plano_anterior.segmentacao if venda.plano_anterior_id else ''),
        # Voltou com erro: as linhas de produto novo (montadas pelo JS) voltam com o que foi digitado.
        'novos_digitados': _novos_digitados(post),
    })


def _novos_digitados(post):
    if not post:
        return []
    n = str(post.get('novos_produtos') or '')
    linhas = []
    for k in range(min(int(n) if n.isdigit() else 0, edicao.MAX_PRODUTOS_NOVOS)):
        preco_id = str(post.get(f'np{k}_preco_id') or '').strip()
        if preco_id.isdigit():
            linhas.append({'preco_id': int(preco_id), 'serial': post.get(f'np{k}_serial') or '',
                           'valor_final': post.get(f'np{k}_valor_final') or '', 'sku': post.get(f'np{k}_sku') or '',
                           'prateleira': bool(post.get(f'np{k}_prateleira'))})
    return linhas


def _recebiveis_da_venda(venda):
    try:
        from financeiro.models import RecebivelCartao
        return list(RecebivelCartao.objects.filter(venda=venda))
    except Exception:  # noqa: BLE001
        return []


@login_required
@require_POST
@_so_superadmin
def venda_excluir(request, pk):
    get_object_or_404(Venda, pk=pk)
    if not request.POST.get('confirmo'):
        messages.error(request, 'Marque a confirmação de que a exclusão não tem volta.')
        return redirect('vendas:venda_detail', pk=pk)
    try:
        edicao.excluir_venda(pk, request.user, request.POST.get('motivo'), request.POST.get('versao'))
    except slv.VendaInvalida as exc:
        for e in exc.erros:
            messages.error(request, e)
        return redirect('vendas:venda_detail', pk=pk)
    messages.success(request, f'Venda #{pk} excluída. A fotografia completa ficou no histórico de alterações.')
    return redirect('vendas:historico')


POR_PAGINA_HISTORICO = 20


class _PaginaHistorico:
    """Página do histórico geral, que junta duas fontes ordenadas por data (lançamentos e edições/exclusões)."""

    def __init__(self, numero, total, itens):
        self.number, self.total, self.object_list = numero, total, itens
        self.num_pages = max(1, -(-total // POR_PAGINA_HISTORICO))
        self.paginator = self

    def has_previous(self):
        return self.number > 1

    def has_next(self):
        return self.number < self.num_pages

    def has_other_pages(self):
        return self.num_pages > 1

    def previous_page_number(self):
        return self.number - 1

    def next_page_number(self):
        return self.number + 1


@login_required
@_so_superadmin
def historico(request):
    """Histórico geral das vendas (só SUPERADMIN): lançamentos, edições e exclusões, da mais nova para a mais
    antiga (09/12/2026: "Preciso de um historico geral"). Edição e exclusão trazem quem, quando, o motivo e o
    antes e o depois de cada campo; o lançamento, quem lançou, o PDV, o vendedor, o cliente e o total."""
    from django.db.models import Max

    f = {k: (request.GET.get(k) or '').strip() for k in ('venda', 'acao', 'usuario', 'pdv', 'de', 'ate')}
    de, ate = parse_date(f['de']) if f['de'] else None, parse_date(f['ate']) if f['ate'] else None

    # Edições e exclusões (o RegistroAlteracao, em lotes).
    qs = RegistroAlteracao.objects.filter(tipo__in=edicao.TIPOS_VENDA)
    if f['venda'].isdigit():
        qs = qs.filter(venda_id=int(f['venda']))
    if f['acao'] == 'exclusao':
        qs = qs.filter(lote__in=RegistroAlteracao.objects.filter(tipo='VENDA_EXCLUIDA').values('lote'))
    elif f['acao'] == 'edicao':
        qs = qs.exclude(tipo='VENDA_EXCLUIDA')
    if f['usuario']:
        qs = qs.filter(usuario_nome__icontains=f['usuario'])
    if f['pdv']:
        qs = qs.filter(pdv__icontains=f['pdv'])
    if de:
        qs = qs.filter(quando__date__gte=de)
    if ate:
        qs = qs.filter(quando__date__lte=ate)
    lotes_qs = qs.values('lote').annotate(ultimo=Max('quando')).order_by('-ultimo')
    if f['acao'] == 'lancamento':
        lotes_qs = lotes_qs.none()

    # Lançamentos (a própria venda: quem lançou e quando).
    vendas = Venda.objects.do_portal().select_related('loja', 'vendedor', 'created_by')
    if f['venda'].isdigit():
        vendas = vendas.filter(pk=int(f['venda']))
    if f['usuario']:
        termo = f['usuario']
        vendas = vendas.filter(Q(created_by__first_name__icontains=termo) | Q(created_by__last_name__icontains=termo)
                               | Q(created_by__email__icontains=termo))
    if f['pdv']:
        vendas = vendas.filter(Q(pdv_nome__icontains=f['pdv']) | Q(loja__name__icontains=f['pdv']))
    if de:
        vendas = vendas.filter(created_at__date__gte=de)
    if ate:
        vendas = vendas.filter(created_at__date__lte=ate)
    if f['acao'] in ('edicao', 'exclusao'):
        vendas = vendas.none()
    vendas = vendas.order_by('-created_at', '-id')

    # Junta as duas fontes pela data: a página N precisa só dos N×20 mais novos de cada lado.
    try:
        numero = max(1, int(request.GET.get('page') or 1))
    except ValueError:
        numero = 1
    total = lotes_qs.count() + vendas.count()
    numero = min(numero, max(1, -(-total // POR_PAGINA_HISTORICO)))
    ate_aqui = numero * POR_PAGINA_HISTORICO
    eventos = ([('edicao', x['ultimo'], x['lote']) for x in lotes_qs[:ate_aqui]]
               + [('lancamento', v.created_at, v) for v in vendas[:ate_aqui]])
    eventos.sort(key=lambda e: e[1], reverse=True)
    eventos = eventos[ate_aqui - POR_PAGINA_HISTORICO:ate_aqui]
    lotes = {l['lote']: l for l in _lotes_do_historico(qs.filter(lote__in=[e[2] for e in eventos if e[0] == 'edicao']))}
    ids = [e[2].pk for e in eventos if e[0] == 'lancamento']
    totais = {v.pk: v for v in Venda.objects.filter(pk__in=ids).prefetch_related('produtos', 'servicos')}
    itens = []
    for tipo, quando, alvo in eventos:
        if tipo == 'edicao':
            if alvo in lotes:
                itens.append({'tipo': 'edicao', 'lote': lotes[alvo]})
            continue
        v = totais.get(alvo.pk, alvo)
        itens.append({'tipo': 'lancamento', 'venda': v, 'evento': _lancamento(alvo), 'total': v.total,
                      'produtos': len(v.produtos.all()), 'servicos': len(v.servicos.all())})
    page = _PaginaHistorico(numero, total, itens)
    filtros = urlencode({k: v for k, v in f.items() if v})
    return render(request, 'vendas/historico.html', {
        'aba': 'historico', 'itens': itens, 'page': page, 'f': f, 'filtros': filtros,
    })


@never_cache
@login_required
@exige('vendas.lancar')
def venda_create(request):
    """[Início da venda.RF001] Nova venda: PDV e vendedor vêm do cadastro do portal.

    A tela manda a venda inteira em JSON; o servidor recalcula e valida tudo
    (slv.registrar_venda) e devolve todos os erros de uma vez.
    """
    if request.method == 'POST':
        try:
            dados = json.loads(request.body or b'{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'ok': False, 'erros': ['Envio inválido.']}, status=400)
        try:
            loja, vendedor = _pdv_e_vendedor(request, dados)
            venda = slv.registrar_venda(dados, request.user, loja, vendedor)
        except slv.VendaInvalida as exc:
            return JsonResponse({'ok': False, 'erros': exc.erros})
        messages.success(request, f'Venda #{venda.id} lançada com sucesso.')
        return JsonResponse({'ok': True, 'id': venda.id, 'url': reverse('vendas:venda_detail', args=[venda.id])})

    return render(request, 'vendas/venda_form.html', _venda_form_context(request))


def _pdv_e_vendedor(request, dados):
    """[Segurança.NF001] Vendedor e PDV saem do cadastro — o POST não muda isso.

    O PDV é o setor principal do usuário (é a loja dele no portal). Lança em nome de
    outro: quem tem ``vendas.lancar_outros`` (qualquer loja e vendedor), o gerente
    (vendedores da loja dele) e o coordenador (os da carteira dele). Nesses dois a
    venda sai sempre na loja do vendedor, e vendedor de fora é erro — cair calado em
    nome de quem digita poria a comissão na pessoa errada.
    """
    if pode(request.user, 'vendas.lancar_outros'):
        loja = Sector.objects.filter(pk=dados.get('loja_id')).first() if str(dados.get('loja_id') or '').isdigit() else None
        vendedor = (User.objects.filter(pk=dados.get('vendedor_id'), is_active=True).first()
                    if str(dados.get('vendedor_id') or '').isdigit() else None)
        return loja or request.user.sector, vendedor or request.user
    equipe = vendedores_da_equipe(request.user)
    pedido = str(dados.get('vendedor_id') or '')
    if pedido and pedido != str(request.user.pk) and lojas_da_equipe(request.user):
        vendedor = equipe.filter(pk=pedido).first() if pedido.isdigit() else None
        if vendedor is None:
            raise slv.VendaInvalida(['Este vendedor não é da sua loja nem da sua carteira: escolha outro na lista.'])
        return vendedor.sector, vendedor
    if _so_por_outro(request.user):
        raise slv.VendaInvalida(['Escolha o vendedor da venda: ela sai na loja dele.'])
    return request.user.sector, request.user


def _so_por_outro(user):
    """Coordenador lotado no escritório: não tem PDV próprio, então só lança em nome de alguém da carteira."""
    return not e_de_loja(user) and bool(lojas_da_equipe(user))


def _lojas_do_vendedor(user):
    """Os PDVs que a pessoa pode escolher: os setores dela.

    Deixar a lista dos 38 setores aberta convidava a lançar venda na loja
    errada — e venda na loja errada é comissão na pessoa errada. O superadmin
    continua vendo todas, porque lança em nome de qualquer loja.
    """
    if pode(user, 'vendas.lancar_outros'):
        return Sector.objects.all().order_by('name')
    if equipe := lojas_da_equipe(user):
        return Sector.objects.filter(id__in=equipe).order_by('name')
    ids = {s.id for s in user.sectors.all()}
    if user.sector_id:
        ids.add(user.sector_id)
    return Sector.objects.filter(id__in=ids).order_by('name')


def planos_da_venda():
    """Os planos e os serviços adicionais ativos: a mesma lista para todo mundo que lança venda, sem olhar cargo nem loja."""
    return {'planos': [{'id': p.id, 'nome': p.nome, 'segmentacao': p.segmentacao, 'valor': str(p.valor)}
                       for p in Plano.objects.filter(ativo=True)],
            'adicionais': [{'id': a.id, 'tipo': a.tipo, 'nome': a.nome, 'valor': str(a.valor)}
                           for a in ServicoAdicional.objects.filter(ativo=True)]}


@never_cache
@login_required
@exige('vendas.lancar')
def api_planos(request):
    """A lista de agora. A tela da venda fica aberta o dia todo na loja: sem isto, plano cadastrado depois não aparecia nela."""
    return JsonResponse({'ok': True, **planos_da_venda()})


def _venda_form_context(request):
    chip = slv.produto_do_chip()
    config = ConfiguracaoVendas.atual()
    rede = pode(request.user, 'vendas.lancar_outros')
    vendedores = (User.objects.filter(is_active=True).order_by('first_name', 'last_name') if rede
                  else vendedores_da_equipe(request.user))
    return {
        'aba': 'nova',
        'agora': timezone.localtime(),
        # 'rede': qualquer PDV e vendedor; 'equipe': os da loja (gerente) ou da carteira (coordenador).
        'escolhe': 'rede' if rede else ('equipe' if lojas_da_equipe(request.user) else ''),
        'loja': None if not rede and _so_por_outro(request.user) else request.user.sector,
        'lojas': _lojas_do_vendedor(request.user),
        'vendedores': vendedores,
        # Campanha em conferência não aparece na venda: o SUPERADMIN é lembrado de publicar.
        'bundles_em_conferencia': (BundleCampanha.objects.filter(status=BundleCampanha.RASCUNHO).count()
                                   if is_superadmin(request.user) else 0),
        'slv': {
            **planos_da_venda(),
            'segmentacoes': SEGMENTACOES, 'tipos_servico': VendaServico.TIPOS,
            'vivo_mais': str(config.vivo_mais_percentual),
            # "Vendeu CHIP" no serviço: o Sim Card 5g como a busca de produtos o devolve (None = não está na tabela).
            'chip': item_json(chip, '', '', '', slv.categorias_com_serial(config)) if chip else None,
        },
    }


# ---------------------------------------------------------------------------
# Exportação (reproduz os relatórios anexados: produto e serviço analítico)
# ---------------------------------------------------------------------------

_PRODUTO_HEADERS = ['Filial', 'UF', 'Produto', 'Tipo Produto', 'Categoria', 'Subcategoria',
                    'Nº Venda', 'Marca', 'Modelo', 'SKU', 'Serial', 'Cor', 'Nome Cliente',
                    'CPF/CNPJ', 'Vendedor', 'Plano', 'Tabela de preço', 'Data da venda',
                    'Qtde', 'Valor de Venda', 'Pilar', 'Forma de pagamento', 'NSU', 'Parcelas',
                    'Renova Vini', 'Renova Alied', 'Pedido Alied', 'Renova Assurant', 'Pedido Assurant', 'Desconto no Pix',
                    'Contrato (Vivo Pay/Agora Cred)']

_SERVICO_HEADERS = ['Filial', 'UF', 'Serviço', 'Serviço Técnico', 'Nº Venda', 'Data',
                    'Vendedor', 'Nome Cliente', 'CPF/CNPJ', 'Plano', 'Tipo do Plano',
                    'Grupamento', 'Nº de Acesso', 'Valor do Plano', 'Receita',
                    'Status do Serviço', 'Pilar']


def _produto_rows(vendas_qs):
    for vp in (VendaProduto.objects.filter(venda__in=vendas_qs).select_related('venda', 'venda__loja', 'venda__vendedor')
               .prefetch_related('venda__pagamentos')):
        v = vp.venda
        yield [
            v.loja.name if v.loja else v.pdv_nome, v.uf, vp.nome_produto, vp.tipo_produto,
            vp.categoria, vp.subcategoria, v.id, vp.marca, vp.modelo, vp.sku, vp.serial, vp.cor,
            v.cliente_nome, v.cliente_cpf,
            v.quem_vendeu, vp.plano, vp.tabela_preco,
            v.data_venda.strftime('%d/%m/%Y %H:%M') if v.data_venda else '',
            vp.qtde, vp.valor_venda, vp.pilar, *_pagamento_csv(v),
            vp.renova_vini_valor if vp.renova_vini else '', vp.renova_alied_valor if vp.renova_alied else '',
            vp.renova_alied_pedido, vp.renova_assurant_valor if vp.renova_assurant else '', vp.renova_assurant_pedido,
            vp.desconto_pix or '', ' + '.join(p.contrato for p in v.pagamentos.all() if p.contrato),
        ]


def _pagamento_csv(v):
    """Forma, NSU e parcelas; com mais de um pagamento, cada parte junta com " + " (na mesma ordem nas três)."""
    pgs = list(v.pagamentos.all())
    if len(pgs) < 2:
        return v.get_forma_pagamento_display(), v.nsu, v.parcelas or ''
    return (' + '.join(f'{p.get_forma_display()} {p.valor}' for p in pgs),
            ' + '.join(p.nsu or '-' for p in pgs), ' + '.join(str(p.parcelas or '-') for p in pgs))


def _servico_rows(vendas_qs):
    for vs in VendaServico.objects.filter(venda__in=vendas_qs).select_related('venda', 'venda__loja', 'venda__vendedor'):
        v = vs.venda
        yield [
            v.loja.name if v.loja else v.pdv_nome, v.uf, vs.servico, vs.servico_tecnico, v.id,
            v.data_venda.strftime('%d/%m/%Y %H:%M') if v.data_venda else '',
            v.quem_vendeu, v.cliente_nome, v.cliente_cpf,
            vs.plano_novo, vs.tipo_plano, vs.grupamento, vs.numero_acesso,
            vs.valor_plano, vs.receita, vs.status_servico, vs.pilar,
        ]


# Com as vendas do Vivo GO são mais de 460 mil itens: a planilha inteira não cabe na memória do servidor.
LIMITE_EXPORTAR = 40000


def exportacao_grande(qs, tipo):
    """O aviso quando o arquivo passaria do limite, ou '' se pode sair."""
    n = (VendaProduto if tipo == 'produto' else VendaServico).objects.filter(venda__in=qs).count()
    if n <= LIMITE_EXPORTAR:
        return ''
    milhar = lambda x: f'{x:,}'.replace(',', '.')  # noqa: E731
    return (f'O arquivo teria {milhar(n)} linhas, e o limite é de {milhar(LIMITE_EXPORTAR)} por vez. Escolha um período menor '
            '(cerca de três meses da rede) ou uma loja e exporte de novo.')


@login_required
@exige('vendas.exportar')
def venda_export(request):
    qs, _filtros, _qsstr = _filtrar_vendas(request)
    tipo = request.GET.get('tipo', 'produto')
    grande = exportacao_grande(qs, tipo)
    if grande:
        messages.error(request, grande)
        fica = request.GET.copy()
        for k in ('export', 'tipo'):
            fica.pop(k, None)
        return redirect(f'{reverse("vendas:dashboard")}?{fica.urlencode()}')
    fmt = request.GET.get('export', 'csv')
    headers = _PRODUTO_HEADERS if tipo == 'produto' else _SERVICO_HEADERS
    rows = _produto_rows(qs) if tipo == 'produto' else _servico_rows(qs)
    stamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    base = f'vendas_{tipo}_{stamp}'

    if fmt == 'xlsx':
        wb = Workbook()
        ws = wb.active
        ws.title = tipo.capitalize()
        header_fill = PatternFill(start_color='6D28D9', end_color='6D28D9', fill_type='solid')
        header_font = Font(color='FFFFFF', bold=True)
        for col, h in enumerate(headers, start=1):
            c = ws.cell(row=1, column=col, value=h)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        r = 2
        for row in rows:
            for col, val in enumerate(row, start=1):
                ws.cell(row=r, column=col, value=(float(val) if isinstance(val, Decimal) else val))
            r += 1
        for col in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(col)].width = 20
        ws.freeze_panes = 'A2'
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="{base}.xlsx"'
        return resp

    # CSV padrão brasileiro (delimitador ';', BOM para o Excel).
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{base}.csv"'
    resp.write('﻿')
    writer = csv.writer(resp, delimiter=';')
    writer.writerow(headers)
    for row in rows:
        writer.writerow(['' if v is None else v for v in row])
    return resp


# ---------------------------------------------------------------------------
# Tabela de preços
# ---------------------------------------------------------------------------

ABAS_PRECOS = [
    ('SMARTPHONES', 'Smartphones e watches', 'fa-mobile-alt'),
    ('ELETRÔNICOS_LP_Conectados', 'Eletrônicos conectados', 'fa-wifi'),
    ('ELETRÔNICOS_LP_Não Conectados', 'Eletrônicos e acessórios', 'fa-headphones'),
]
ORDENS_PRECOS = [('', 'Mais relevantes'), ('nome', 'Nome (A–Z)'), ('menor', 'Menor preço'), ('maior', 'Maior preço')]


def _resumo_de_preco(item):
    """O "a partir de", o menor PIX e a matriz completa (grupo × condição) do produto."""
    extra = item.extra if isinstance(item.extra, dict) else {}
    tabela = extra.get('tabela') or {}
    if not tabela:
        return {'a_partir': item.valor, 'pix': None, 'grupos': [], 'colunas': [], 'linhas': []}
    grupos = [g for g in (extra.get('grupos') or tabela) if g in tabela]
    ordem = [slv.COND_BASE, slv.COND_PIX] + [f'{n}x' for n in range(2, 25)]
    colunas = [c for c in ordem if any(c in tabela[g] for g in grupos)]
    pix = [slv.dinheiro(tabela[g].get(slv.COND_PIX)) for g in grupos]
    menor_por_coluna = {}
    for c in colunas:
        valores = [slv.dinheiro(tabela[g].get(c)) for g in grupos if tabela[g].get(c) not in (None, '')]
        valores = [v for v in valores if v]
        menor_por_coluna[c] = min(valores) if valores else None
    linhas = []
    for g in grupos:
        celulas = []
        for c in colunas:
            v = slv.dinheiro(tabela[g].get(c))
            celulas.append({'valor': v, 'menor': v is not None and v == menor_por_coluna.get(c)})
        linhas.append({'grupo': g, 'celulas': celulas})
    return {
        'a_partir': catalogo.a_partir_de(item),
        'pix': min((p for p in pix if p), default=None),
        'grupos': grupos,
        'colunas': [{'chave': c, 'rotulo': slv.ROTULOS_CONDICAO.get(c, c)} for c in colunas],
        'linhas': linhas,
    }


def _comparar_retratos(antes, depois):
    """Matriz grupo × condição com o valor de antes e o de depois de cada célula."""
    ta, td = (antes or {}).get('tabela') or {}, (depois or {}).get('tabela') or {}
    grupos = list(td) + [g for g in ta if g not in td]
    ordem = [slv.COND_BASE, slv.COND_PIX] + [f'{n}x' for n in range(2, 25)]
    todas = {c for g in grupos for c in list((ta.get(g) or {})) + list((td.get(g) or {}))}
    colunas = [c for c in ordem if c in todas] + sorted(todas - set(ordem))
    linhas, mudaram = [], 0
    for g in grupos:
        celulas, mudou_linha = [], False
        for c in colunas:
            de, para = (ta.get(g) or {}).get(c), (td.get(g) or {}).get(c)
            # Produto que entrou ou saiu: a tabela aparece sem destaque (não há o que comparar).
            mudou = de != para and antes is not None and depois is not None
            mudou_linha |= mudou
            mudaram += mudou
            celulas.append({'de': slv.dinheiro(de), 'para': slv.dinheiro(para), 'mudou': mudou})
        linhas.append({'grupo': g, 'celulas': celulas, 'mudou': mudou_linha,
                       'entrou': g not in ta and bool(ta), 'saiu': g not in td and bool(td)})
    return {'colunas': [{'chave': c, 'rotulo': slv.ROTULOS_CONDICAO.get(c, c)} for c in colunas],
            'linhas': linhas, 'celulas_mudaram': mudaram}


def _variacao_resumo(antes, depois, campo):
    de = slv.dinheiro((antes or {}).get(campo))
    para = slv.dinheiro((depois or {}).get(campo))
    if de is None and para is None:
        return None
    pct = ((para - de) / de * 100).quantize(Decimal('0.1')) if (de and para and de != para) else None
    return {'de': de, 'para': para, 'mudou': de != para, 'pct': pct, 'sobe': bool(de and para and para > de)}


@login_required
@exige('modulo.ver')
def precos_atualizacoes(request, pk):
    """"Ver atualizações" de um produto: o comparativo da tabela dele a cada importação (02/12/2026).

    Pedido: "devo poder ver os valores de cada produto, adicioner um botão ao lado de 'ver tabela',
    'Ver Atualizações', será um comparativo das tabelas". O detalhe vem de AtualizacaoPreco (só o que
    mudou, desde 02/12/2026); antes disso, o que houver nas listas do aviso de cada importação.
    """
    from .models import AtualizacaoPreco
    item = get_object_or_404(ItemPreco, pk=pk)
    registros = list(AtualizacaoPreco.objects.filter(categoria=item.categoria, nome=item.nome)
                     .select_related('importacao', 'importacao__usuario').order_by('-importacao__quando', '-id')[:30])
    atualizacoes = []
    for r in registros:
        atualizacoes.append({
            'quando': r.importacao.quando, 'origem': r.importacao.get_origem_display(),
            'arquivo': r.importacao.arquivo, 'tipo': r.tipo, 'tipo_rotulo': r.get_tipo_display(),
            'preco': _variacao_resumo(r.antes, r.depois, 'preco'),
            'pix': _variacao_resumo(r.antes, r.depois, 'pix'),
            'matriz': _comparar_retratos(r.antes, r.depois),
        })
    # Importações antigas (sem o detalhe por produto): o que o aviso guardou, se o produto estava nas listas.
    com_detalhe = {r.importacao_id for r in registros}
    primeira_com_detalhe = (AtualizacaoPreco.objects.order_by('importacao__quando')
                            .values_list('importacao__quando', flat=True).first())
    antigas = []
    qs_antigas = ImportacaoPrecos.objects.filter(erro='').exclude(aviso=None).exclude(pk__in=com_detalhe)
    if primeira_com_detalhe:
        qs_antigas = qs_antigas.filter(quando__lt=primeira_com_detalhe)
    for imp in qs_antigas.order_by('-quando')[:60]:
        aviso = imp.aviso if isinstance(imp.aviso, dict) else {}
        for lista in (aviso.get('precos') or []) + (aviso.get('nomes') or []):
            for it in lista.get('itens') or []:
                if (it.get('nome') or '').strip().casefold() == item.nome.strip().casefold():
                    antigas.append({'quando': imp.quando, 'lista': lista.get('titulo'), 'tipo': lista.get('tipo'),
                                    'mudancas': it.get('mudancas') or [], 'preco': it.get('preco') or ''})
    return render(request, 'vendas/_precos_atualizacoes.html', {
        'item': item, 'atualizacoes': atualizacoes, 'antigas': antigas[:20],
        'desde': primeira_com_detalhe,
    })


@login_required
@exige('modulo.ver')
def precos_tabela(request, pk):
    """"Ver tabela" de um produto. 23/12/2026: vem ao clicar; as 48 tabelas da página somavam 1,2 MB a cada abertura."""
    item = get_object_or_404(catalogo.produtos(), pk=pk)
    return render(request, 'vendas/_precos_tabela.html', {'i': item, 'p': _resumo_de_preco(item)})


@login_required
@exige('modulo.ver')
def precos(request):
    """A tabela de preços como catálogo: busca, abas, categorias e a tabela completa de cada produto."""
    aba = request.GET.get('categoria', '').strip()
    search = request.GET.get('search', '').strip()
    subcategoria = request.GET.get('sub', '').strip()
    marca = request.GET.get('marca', '').strip()
    ordem = request.GET.get('ordem', '').strip()

    # Os filtros saem do índice em memória; só os 48 da página vêm inteiros do banco (23/12/2026).
    ids, subcats, marcas = catalogo.escolher(aba, subcategoria, marca, search, ordem)
    paginator = Paginator(ids, 48)
    try:
        page = paginator.page(request.GET.get('page'))
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = paginator.page(paginator.num_pages)
    com_serial = slv.categorias_com_serial()
    cartoes = [{'item': i, 'preco': _resumo_de_preco(i), 'categoria_slv': slv.categoria_slv(i),
                'exige_serial': slv.exige_serial(i, com_serial)} for i in catalogo.carregar(page.object_list)]

    contagem_abas = dict(ItemPreco.objects.filter(ativo=True).values_list('categoria').annotate(n=Count('id')))
    parametros = request.GET.copy()
    parametros.pop('page', None)
    context = {
        'aba': 'precos',
        'cartoes': cartoes, 'itens': page, 'paginator': paginator,
        'categoria': aba, 'search': search, 'sub': subcategoria, 'marca': marca, 'ordem': ordem,
        'abas': [{'chave': k, 'rotulo': r, 'icone': ic, 'n': contagem_abas.get(k, 0)} for k, r, ic in ABAS_PRECOS],
        'subcategorias': sorted(subcats.items(), key=lambda x: x[0].lower()),
        'marcas': sorted(marcas.items(), key=lambda x: x[0].lower()),
        'ordens': ORDENS_PRECOS,
        'total': sum(contagem_abas.values()),
        'encontrados': paginator.count,
        'query': parametros.urlencode(),
    }
    return render(request, 'vendas/precos_list.html', context)


SESSAO_RESULTADO_IMPORTACAO = 'vendas_precos_import_resultado'


@login_required
@exige('produtos.importar')
def precos_import(request):
    from . import aviso_precos

    # Só o SUPERADMIN escolhe quem recebe o aviso no WhatsApp; de outro perfil, o campo é ignorado.
    pode_avisar = is_superadmin(request.user)
    if request.method == 'POST':
        f = request.FILES.get('arquivo')
        if not f or not (f.name or '').lower().endswith(('.xlsx', '.xlsm')):
            messages.error(request, 'Envie a planilha (.xlsx).')
            return redirect('vendas:precos_import')
        destinatarios, grupos = [], []
        if pode_avisar and request.POST.get('aviso_form') == '1':
            ids = [int(i) for i in request.POST.getlist('aviso_destinatarios') if str(i).isdigit()]
            destinatarios = list(User.objects.filter(pk__in=ids, is_active=True).order_by('first_name', 'last_name'))
            # Grupo vem como "jid|nome": o nome fica salvo para a tela mostrar mesmo sem consultar o WhatsApp.
            for valor in request.POST.getlist('aviso_grupos'):
                jid, _sep, nome = str(valor).partition('|')
                if jid.strip().endswith('@g.us') and jid.strip() not in {g['id'] for g in grupos}:
                    grupos.append({'id': jid.strip()[:120], 'nome': nome.strip()[:200] or jid.strip()})
            if not (aviso_precos.salvar_destinatarios(destinatarios, request.user) and aviso_precos.salvar_grupos(grupos)):
                messages.warning(request, 'Não deu para lembrar a seleção do aviso (falta aplicar a migração de Vendas).')

        # Popup no portal para consultores, gerentes e ADM (usuários Padrão) — vem marcado.
        r = registrar_importacao(f, f.name, usuario=request.user, origem='manual', destinatarios=destinatarios,
                                 grupos=grupos, popup=request.POST.get('aviso_popup', 'on') == 'on')
        if not r['ok']:
            messages.error(request, f"Falha ao importar — a tabela vigente não foi alterada: {r['erro']}")
            return redirect('vendas:precos_import')
        resumo, registro = r['resumo'], r['registro']
        messages.success(request, f"Tabela substituída: {resumo['importados']} produto(s) — {resumo['incluidos']} novo(s), "
                                  f"{resumo['alterados']} com preço alterado, {registro.removidos} fora da tabela, "
                                  f"{len(resumo['rejeitados'])} rejeitado(s).")
        request.session[SESSAO_RESULTADO_IMPORTACAO] = r['resultado']
        return redirect('vendas:precos_import')

    resultado = request.session.pop(SESSAO_RESULTADO_IMPORTACAO, None)
    context = {'aba': 'precos', 'importacoes': ImportacaoPrecos.objects.select_related('usuario')[:15],
               'resultado': resultado, 'pode_avisar': pode_avisar}
    if pode_avisar:
        config = ConfiguracaoVendas.atual()
        context['tabela_email'] = {
            'conta': config.tabela_email, 'tem_senha': bool(config.tabela_email_senha),
            'servidor': config.tabela_email_servidor,
            'ativo': config.tabela_email_ativo, 'avisar': config.tabela_email_avisar,
            'estado': config.tabela_email_estado or {},
        }
    if resultado and resultado.get('variacao'):
        v = resultado['variacao']
        context['resultado_listas'] = [
            {'titulo': titulo, 'itens': v.get(chave) or [], 'total': v['contagens'].get(chave, 0), 'cor': cor, 'aberta': aberta}
            for titulo, chave, cor, aberta in (('Subiram', 'subiram', 'text-red-700', True),
                                               ('Diminuíram', 'diminuiram', 'text-emerald-700', True),
                                               ('Novos', 'novos', 'text-sky-700', False),
                                               ('Saíram da tabela', 'removidos', 'text-gray-700', False))]
    if pode_avisar:
        escolhidos = aviso_precos.destinatarios_salvos()
        pessoas = list(User.objects.filter(Q(is_active=True) | Q(pk__in=escolhidos)).select_related('sector')
                       .order_by('first_name', 'last_name'))
        for p in pessoas:
            p.tem_telefone = bool(aviso_precos.numero_do(p))
            p.escolhido = p.pk in escolhidos
        pessoas.sort(key=lambda p: not p.escolhido)          # os marcados primeiro
        # Grupos: os do número (consulta guardada por 10 min) + os já salvos que a consulta não trouxe.
        salvos = {g['id']: g for g in aviso_precos.grupos_salvos()}
        do_numero, erro_grupos = aviso_precos.grupos_do_whatsapp(atualizar=request.GET.get('grupos') == 'atualizar')
        grupos = [dict(g, escolhido=g['id'] in salvos) for g in do_numero]
        grupos += [dict(g, escolhido=True, fora=True) for jid, g in salvos.items() if jid not in {x['id'] for x in do_numero}]
        grupos.sort(key=lambda g: (not g['escolhido'], g['nome'].lower()))
        context.update(aviso_pessoas=pessoas, aviso_escolhidos=sum(p.escolhido for p in pessoas),
                       aviso_grupos=grupos, aviso_grupos_escolhidos=len(salvos), aviso_grupos_erro=erro_grupos)
    return render(request, 'vendas/precos_import.html', context)


@login_required
@require_POST
def precos_email(request):
    try:
        return _precos_email(request)
    except Exception as exc:  # noqa: BLE001 — a tela mostra o erro em vez de 500
        logger.exception('Tabela pelo e-mail: falha ao %s', request.POST.get('acao', 'salvar'))
        messages.error(request, f'Não deu para concluir ({exc.__class__.__name__}: {str(exc)[:300]}). '
                                'Mande esta mensagem para o suporte.')
        return redirect('vendas:precos_import')


def _precos_email(request):
    """SUPERADMIN: guarda a caixa da tabela pelo e-mail, testa e busca agora (vendas/tabela_email.py)."""
    from webmail.cliente import ErroEmail
    from webmail.seguranca import cifrar, decifrar

    from . import tabela_email

    if not is_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN configura a tabela pelo e-mail.')
        return redirect('vendas:precos_import')
    config = ConfiguracaoVendas.atual()
    acao = request.POST.get('acao', 'salvar')
    if acao == 'salvar':
        conta = (request.POST.get('conta') or '').strip().lower()[:254]
        senha = request.POST.get('senha') or ''
        if conta and '@' not in conta:
            messages.error(request, 'Informe o e-mail completo da caixa.')
            return redirect('vendas:precos_import')
        servidor = (request.POST.get('servidor') or '').strip()[:200]
        campos = {'tabela_email': conta, 'tabela_email_servidor': servidor, 'tabela_email_ativo': request.POST.get('ativo') == 'on',
                  'tabela_email_avisar': request.POST.get('avisar') == 'on'}
        if senha:                      # em branco = mantém a senha guardada
            campos['tabela_email_senha'] = cifrar(senha)
        if conta != config.tabela_email or servidor != config.tabela_email_servidor:
            campos['tabela_email_estado'] = {}          # outra caixa: o "último importado" não vale mais
        ConfiguracaoVendas.objects.filter(pk=config.pk).update(**campos, atualizado_por=request.user)
        config.refresh_from_db()
        if conta and config.tabela_email_senha:
            try:
                tabela_email.testar_conexao(conta, decifrar(config.tabela_email_senha), config.tabela_email_servidor)
                messages.success(request, f'Caixa {conta} salva e o login funcionou.'
                                 + (' A busca roda todo dia às 6h.' if config.tabela_email_ativo
                                    else ' A busca automática está desligada.'))
            except ErroEmail as exc:
                messages.warning(request, f'Configuração salva, mas o login não funcionou: {exc}')
        else:
            messages.info(request, 'Configuração salva. Falta o e-mail ou a senha para a busca funcionar.')
    elif acao == 'buscar':
        estado = tabela_email.buscar_e_importar(forcar=True, usuario=request.user)
        nivel = messages.success if estado.get('situacao') == 'importada' else (
            messages.error if estado.get('situacao') in ('erro', 'erro_importacao', 'sem_credencial') else messages.info)
        nivel(request, estado.get('detalhe') or 'Busca feita.')
    return redirect('vendas:precos_import')


@login_required
@exige('produtos.criar')
def precos_create(request):
    if request.method == 'POST':
        nome = request.POST.get('nome', '').strip()
        categoria = request.POST.get('categoria', '').strip()
        if not nome or not categoria:
            messages.error(request, 'Informe categoria e nome.')
        else:
            ItemPreco.objects.create(
                categoria=categoria[:60], nome=nome[:200],
                plano=request.POST.get('plano', '').strip()[:200],
                sistema=request.POST.get('sistema', '').strip()[:60],
                grupamento=request.POST.get('grupamento', '').strip()[:120],
                cod_sap=request.POST.get('cod_sap', '').strip()[:40],
                cod_sistema=request.POST.get('cod_sistema', '').strip()[:40],
                valor=_parse_decimal(request.POST.get('valor')),
            )
            messages.success(request, 'Item de preço cadastrado.')
            return redirect('vendas:precos')

    return render(request, 'vendas/precos_form.html', {
        'aba': 'precos',
        'categorias': list(ItemPreco.objects.values_list('categoria', flat=True).distinct().order_by('categoria')),
    })


@login_required
def cliente_historico(request):
    """JSON com o que este CPF já comprou na rede — do espelho do Vivo GO no Postgres (vendas/vivogo.py)."""
    if not (pode(request.user, 'vendas.lancar') or pode(request.user, 'clientes.ver')):
        return JsonResponse({'disponivel': False, 'erro': 'Acesso restrito.'}, status=403)
    from .models import CompraVivoGo
    cpf = slv.so_digitos(request.GET.get('cpf', ''))
    if len(cpf) not in (11, 14):
        return JsonResponse({'disponivel': True, 'encontrado': False})
    compras = list(CompraVivoGo.objects.filter(cpf=cpf).order_by('-data_venda', '-data_insercao')[:40])
    datas = list(CompraVivoGo.objects.filter(cpf=cpf).order_by('data_venda').values_list('data_venda', flat=True))
    return JsonResponse({
        'disponivel': True, 'encontrado': bool(compras), 'cpf': cpf,
        'nome': compras[0].nome_cliente if compras else '',
        'total': CompraVivoGo.objects.filter(cpf=cpf).count(),
        'primeira': datas[0].strftime('%d/%m/%Y') if datas and datas[0] else '',
        'ultima': datas[-1].strftime('%d/%m/%Y') if datas and datas[-1] else '',
        'compras': [{'data': c.data_venda.strftime('%d/%m/%Y') if c.data_venda else '', 'item': c.item or '—',
                     'tipo': 'PRODUTO' if c.tipo == 'P' else 'SERVIÇO', 'pdv': c.pdv or '—', 'qtde': c.qtd,
                     'valor': float(c.receita or 0), 'vendedor': c.vendedor} for c in compras],
    })


@login_required
def precos_buscar(request):
    from .busca import buscar

    """Autocomplete da tabela de preços (JSON) para o formulário de venda."""
    if not pode(request.user, 'modulo.ver'):
        return HttpResponse(status=403)
    from django.http import JsonResponse

    q = request.GET.get('q', '').strip()
    ids = [int(i) for i in (request.GET.get('ids') or '').split(',') if i.strip().isdigit()][:50]
    if len(q) < 2 and not ids:
        return JsonResponse({'results': []})
    if ids:
        qs = ItemPreco.objects.filter(pk__in=ids)
    else:
        # Palavras em qualquer ordem, sem acento; aparelho antes da capa dele (vendas/busca.py).
        achados = buscar(q, limite=30)
        por_id = ItemPreco.objects.in_bulk(achados)
        qs = [por_id[i] for i in achados if i in por_id]
    com_serial = slv.categorias_com_serial()
    results = [item_json(it, request.GET.get('segmentacao', ''), request.GET.get('grupamento', ''),
                         request.GET.get('condicao', ''), com_serial, q) for it in qs]
    # Na busca da venda, o aparelho que libera bundle já vem marcado (vendas/bundles.py).
    campanhas = bundles.vigentes()
    if campanhas:
        por_item = {it.id: it for it in qs}
        for r in results:
            r['ofertas'] = sum(len(o.get('itens') or []) for _c, o, _g, _v in bundles.ofertas_para(por_item[r['id']], campanhas))
    return JsonResponse({'results': results})


def item_json(it, segmentacao, grupamento, condicao, com_serial, q=''):
    """O produto como a tela da venda usa (busca da tabela e sugestão de bundle — vendas/views_bundles.py)."""
    from .busca import sku_digitado
    sugerido, regra = slv.preco_sugerido(it, segmentacao, grupamento, condicao)
    extra = it.extra if isinstance(it.extra, dict) else {}
    tabela = extra.get('tabela') or {}
    # Quem digitou o SKU inteiro já leva a variante certa (e a cor dela) para a venda.
    variantes = slv.skus_do_item(it)
    digitado = sku_digitado(q, variantes) if q else None
    sku, cor = slv.sku_e_cor(it, digitado['sku'] if digitado else '')
    return {
        'id': it.id, 'categoria': it.categoria, 'nome': it.nome, 'plano': it.plano,
        'sistema': it.sistema, 'grupamento': it.grupamento, 'cod_sap': it.cod_sap,
        'sku': sku, 'cor': cor, 'skus': variantes, 'sku_digitado': bool(digitado),
        'valor': (str(it.valor) if it.valor is not None else ''),
        'categoria_slv': slv.categoria_slv(it),
        'valor_sugerido': str(sugerido) if sugerido is not None else '', 'regra': regra,
        'fabricante': extra.get('FABRICANTE', '') or extra.get('MARCA', ''),
        'portfolio': extra.get('PORTFÓLIO', ''), 'tipo': extra.get('CATEGORIA', ''),
        'exige_serial': slv.exige_serial(it, com_serial),
        'chip': slv.eh_chip(it.nome),      # Sim Card 5g: a tela pede o ICCID no lugar do serial
        # As opções da TABELA REGULAR: grupo do plano → condição → valor (a tela troca o preço na hora).
        # A ordem dos grupos vem da lista salva na importação (o JSONB do Postgres reordena as chaves).
        'tabela': tabela, 'grupos': [g for g in (extra.get('grupos') or tabela) if g in tabela],
        'grupo_padrao': slv.grupo_padrao(it, segmentacao),
        'condicoes': {g: slv.condicoes(it, g) for g in tabela},
    }



# ---------------------------------------------------------------------------
# SLV — consultas da tela de venda
# ---------------------------------------------------------------------------
def _cliente_json(cliente):
    return {'cpf': cliente.cpf, 'cpf_formatado': cliente.cpf_formatado, 'nome': cliente.nome,
            'telefone': cliente.telefone, 'telefone_formatado': slv.formatar_telefone(cliente.telefone),
            'cep': cliente.cep, 'logradouro': cliente.logradouro, 'numero': cliente.numero,
            'complemento': cliente.complemento, 'bairro': cliente.bairro, 'cidade': cliente.cidade, 'uf': cliente.uf,
            'plano_id': cliente.plano_id or _plano_pelo_nome(cliente.plano_nome), 'plano_nome': cliente.plano_nome,
            'segmentacao': cliente.segmentacao,
            'valor_pago': str(cliente.valor_pago) if cliente.valor_pago is not None else '',
            'origem': cliente.origem, 'linha': cliente.linha, 'pdv_ultimo': cliente.pdv_ultimo,
            'ultima_compra': cliente.ultima_compra.strftime('%d/%m/%Y') if cliente.ultima_compra else '',
            'qtd_vendas': cliente.qtd_vendas}


def _plano_pelo_nome(nome):
    """O plano do Vivo GO, se houver um plano cadastrado no portal com o mesmo nome."""
    if not nome:
        return None
    return Plano.objects.filter(nome__iexact=nome.strip(), ativo=True).values_list('id', flat=True).first()


@login_required
@never_cache
def api_cliente(request):
    """[Início da venda.RF002/RF004] Busca pelo CPF (qualquer formato) + pré-análise.

    Só o cadastro do portal (Postgres): responde na hora ([Desempenho.NF001]).
    As compras antigas do Vivo GO (MySQL, lento) vêm à parte, por /vendas/cliente/.
    """
    if not pode(request.user, 'vendas.lancar'):
        return JsonResponse({'ok': False, 'erro': 'Acesso restrito.'}, status=403)
    cpf = slv.so_digitos(request.GET.get('cpf'))
    if not slv.documento_valido(cpf):
        return JsonResponse({'ok': False, 'erro': 'CNPJ inválido: confira os 14 números.' if len(cpf) == 14
                             else 'CPF inválido: confira os 11 números.'})
    cliente = Cliente.objects.select_related('plano').filter(cpf=cpf).first()
    if not cliente:
        return JsonResponse({'ok': True, 'encontrado': False, 'cpf': cpf, 'cpf_formatado': slv.formatar_cpf(cpf)})
    analise = slv.pre_analise(cliente)
    return JsonResponse({'ok': True, 'encontrado': True, 'cliente': _cliente_json(cliente), 'pre_analise': {
        'vazio': analise['vazio'],
        'plano': ({**analise['plano'], 'valor': str(analise['plano']['valor'] or ''),
                   'segmentacao_nome': dict(SEGMENTACOES).get(analise['plano']['segmentacao'], '')}
                  if analise['plano'] else None),
        'compras': [{'data': timezone.localtime(c['data']).strftime('%d/%m/%Y'), 'produto': c['produto'],
                     'valor': str(c['valor']), 'venda': c['venda'], 'pdv': c.get('pdv', '')} for c in analise['compras']],
    }})


@login_required
@require_POST
def api_cliente_salvar(request):
    """[Início da venda.RF002 (novo) / RF003] Grava cadastro; o anterior vai para o histórico."""
    if not pode(request.user, 'vendas.lancar'):
        return JsonResponse({'ok': False, 'erro': 'Acesso restrito.'}, status=403)
    try:
        dados = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'erro': 'Envio inválido.'}, status=400)
    cpf = slv.so_digitos(dados.get('cpf'))
    if not slv.documento_valido(cpf):
        return JsonResponse({'ok': False, 'erro': 'CPF/CNPJ inválido.'})
    if not str(dados.get('nome') or '').strip():
        return JsonResponse({'ok': False, 'erro': 'Informe o nome do cliente.'})
    telefone = slv.so_digitos(dados.get('telefone'))
    if telefone and not slv.telefone_valido(telefone):
        return JsonResponse({'ok': False, 'erro': 'Telefone: use DDD + número.'})
    loja = request.user.sector
    cliente, criado, mudou = slv.salvar_cliente(cpf, dados, request.user, pdv=loja.name if loja else '')
    return JsonResponse({'ok': True, 'criado': criado, 'mudou': mudou, 'cliente': _cliente_json(cliente)})


@login_required
def api_cnpj(request):
    """Dados da empresa nas APIs públicas da Receita, para preencher o cadastro do cliente PJ."""
    if not pode(request.user, 'vendas.lancar'):
        return JsonResponse({'ok': False, 'erro': 'Acesso restrito.'}, status=403)
    return JsonResponse(cnpj.consultar(request.GET.get('cnpj')))


@login_required
def api_renova(request):
    """Confere o Código do Renova Vini contra os checklists do portal."""
    if not pode(request.user, 'vendas.lancar'):
        return JsonResponse({'ok': False}, status=403)
    renova = slv.renova_existe(request.GET.get('codigo'))
    if not renova:
        return JsonResponse({'ok': False, 'erro': 'Código do Renova não encontrado no portal.'})
    ja_usado = VendaProduto.objects.filter(renova_codigo=renova.codigo).exists()
    return JsonResponse({'ok': True, 'codigo': renova.codigo, 'aparelho': str(getattr(renova, 'aparelho', '') or ''),
                         'ja_usado': ja_usado})


# ---------------------------------------------------------------------------
# SLV — parametrização ([Parametrização.RF001/RF002], [Venda de serviços.RF008])
# ---------------------------------------------------------------------------
@login_required
@exige('parametros.gerenciar')
def parametros(request):
    planos = list(Plano.objects.all())
    grupos = [{'chave': k, 'rotulo': r, 'planos': [p for p in planos if p.segmentacao == k]} for k, r in SEGMENTACOES]
    config = ConfiguracaoVendas.atual()
    # Categorias que existem na tabela (fora aparelhos, que têm IMEI), com quantos produtos cada.
    from collections import Counter
    contagem = Counter()
    for it in ItemPreco.objects.filter(ativo=True).exclude(categoria='PLANOS'):
        if slv.categoria_slv(it) != 'aparelho':
            rotulo = str((it.extra or {}).get('CATEGORIA') or '').strip()
            if rotulo:
                contagem[rotulo] += 1
    exigidas = slv.categorias_com_serial()
    vistas, categorias_serial = set(), []
    for nome in sorted(contagem, key=str.lower):
        chave = slv._chave_categoria(nome)
        if chave in vistas:                      # "Casa Inteligente" e "Casa inteligente"
            continue
        vistas.add(chave)
        total = sum(n for k, n in contagem.items() if slv._chave_categoria(k) == chave)
        categorias_serial.append({'nome': nome, 'produtos': total, 'exige': chave in exigidas})
    return render(request, 'vendas/parametros.html', {
        'categorias_serial': categorias_serial,
        'aba': 'parametros',
        'grupos': grupos,
        'segmentacoes': SEGMENTACOES,
        'config': config,
        'adicionais': ServicoAdicional.objects.all(),
        # São milhares (histórico do VivoGo): a tela abre com os mais vendidos e acha o resto pela busca.
        'planos_fora': PlanoForaPortfolio.objects.order_by('-vendas', 'nome')[:50],
        'planos_fora_total': PlanoForaPortfolio.objects.count(),
        # Edição/exclusão de venda tem tela própria (/vendas/historico/, só SUPERADMIN): não entra aqui.
        'historico': RegistroAlteracao.objects.exclude(tipo__in=['CLIENTE', 'ACESSO', *edicao.TIPOS_VENDA])
                                              .select_related('usuario')[:60],
    })


@login_required
@require_POST
@exige('parametros.gerenciar')
def parametros_serial(request):
    """Categorias em que o serial do produto é obrigatório na venda."""
    config = ConfiguracaoVendas.atual()
    antes = sorted(config.categorias_com_serial if config.categorias_com_serial is not None else slv.CATEGORIAS_SERIAL_PADRAO)
    depois = sorted({c.strip() for c in request.POST.getlist('categoria') if c.strip()})
    config.categorias_com_serial, config.atualizado_por = depois, request.user
    config.save()
    slv.registrar_alteracoes('SERIAL', config, [('categorias_com_serial', 'Categorias com serial',
                                                ', '.join(antes) or '(nenhuma)', ', '.join(depois) or '(nenhuma)')],
                             request.user, rotulo='Serial obrigatório')
    messages.success(request, 'Serial obrigatório atualizado: ' + (', '.join(depois) or 'nenhuma categoria') + '.')
    return _voltar_parametros()


def _voltar_parametros():
    return redirect('vendas:parametros')


@login_required
@require_POST
@exige('parametros.gerenciar')
def parametros_plano(request):
    """Novo plano ou edição; inativar no lugar de excluir."""
    plano = Plano.objects.filter(pk=request.POST.get('id')).first() if (request.POST.get('id') or '').isdigit() else None
    nome = (request.POST.get('nome') or '').strip()[:200]
    segmentacao = request.POST.get('segmentacao') or ''
    valor = slv.dinheiro(request.POST.get('valor'))
    ativo = request.POST.get('ativo') == 'on' if plano else True
    if not nome or segmentacao not in dict(SEGMENTACOES) or valor is None or valor <= 0:
        messages.error(request, 'Plano não gravado: informe nome, segmentação e um valor maior que zero.')
        return _voltar_parametros()
    if plano is None:
        plano = Plano.objects.create(nome=nome, segmentacao=segmentacao, valor=valor)
        slv.registrar_alteracoes('PLANO', plano, [('criado', 'Plano criado', '', f'{plano} · R$ {valor}')], request.user)
        messages.success(request, f'Plano {nome} cadastrado.')
        return _voltar_parametros()
    segmentos = dict(SEGMENTACOES)
    mudancas = [('nome', 'Nome', plano.nome, nome),
                ('segmentacao', 'Segmentação', segmentos.get(plano.segmentacao), segmentos.get(segmentacao)),
                ('valor', 'Valor', plano.valor, valor),
                ('ativo', 'Situação', 'ativo' if plano.ativo else 'inativo', 'ativo' if ativo else 'inativo')]
    plano.nome, plano.segmentacao, plano.valor, plano.ativo = nome, segmentacao, valor, ativo
    plano.save()
    n = slv.registrar_alteracoes('PLANO', plano, mudancas, request.user)
    messages.success(request, f'Plano {nome} atualizado.' if n else 'Nada mudou no plano.')
    return _voltar_parametros()


@login_required
@require_POST
@exige('parametros.gerenciar')
def parametros_vivo_mais(request):
    percentual = slv.dinheiro((request.POST.get('percentual') or '').replace('%', ''))
    if percentual is None or not (0 <= percentual <= 100):
        messages.error(request, 'O percentual do Vivo+ precisa estar entre 0% e 100%.')
        return _voltar_parametros()
    config = ConfiguracaoVendas.atual()
    antes = config.vivo_mais_percentual
    config.vivo_mais_percentual, config.atualizado_por = percentual, request.user
    config.save()
    slv.registrar_alteracoes('VIVO_MAIS', config, [('vivo_mais_percentual', 'Desconto Vivo+', f'{antes}%', f'{percentual}%')],
                             request.user, rotulo='Vivo+')
    messages.success(request, f'Desconto Vivo+ agora é {percentual}% — vale para as vendas lançadas a partir de agora.')
    return _voltar_parametros()


@login_required
@require_POST
@exige('parametros.gerenciar')
def parametros_fora(request):
    """Planos fora do portfólio: atualizar do VivoGo, cadastrar à mão, editar e inativar."""
    from .planos_fora import chave, importar_do_vivogo

    if request.POST.get('acao') == 'importar':
        try:
            r = importar_do_vivogo()
        except Exception as exc:  # noqa: BLE001 — VivoGo fora do ar: a tela avisa, nada muda
            messages.error(request, f'Não deu para ler o VivoGo agora ({type(exc).__name__}). Nada mudou.')
            return _voltar_parametros()
        slv.registrar_alteracoes('PLANO_FORA', None, [('importado', 'Atualizado do VivoGo', '',
                                                       f"{r['novos']} novos · {r['atualizados']} atualizados")],
                                 request.user, rotulo='Planos fora do portfólio')
        messages.success(request, f"VivoGo lido: {r['novos']} plano(s) novo(s) na lista, {r['atualizados']} atualizado(s) "
                                  f"e {r['ja_normais']} que já são plano normal ficaram de fora.")
        return _voltar_parametros()

    item = (PlanoForaPortfolio.objects.filter(pk=request.POST.get('id')).first()
            if (request.POST.get('id') or '').isdigit() else None)
    nome = ' '.join((request.POST.get('nome') or '').split())[:200]
    segmentacao = request.POST.get('segmentacao') or ''
    valor = slv.dinheiro(request.POST.get('valor'))
    ativo = request.POST.get('ativo') == 'on' if item else True
    if not nome or valor is None or valor < 0 or (segmentacao and segmentacao not in dict(SEGMENTACOES)):
        messages.error(request, 'Plano fora do portfólio não gravado: informe nome e valor.')
        return _voltar_parametros()
    if chave(nome) in {chave(n) for n in Plano.objects.values_list('nome', flat=True)}:
        messages.error(request, f'"{nome}" já é plano normal — escolha-o na lista de planos.')
        return _voltar_parametros()
    repetido = PlanoForaPortfolio.objects.filter(nome__iexact=nome, valor=valor).exclude(pk=getattr(item, 'pk', None))
    if repetido.exists():
        messages.error(request, f'"{nome}" de R$ {valor} já está na lista.')
        return _voltar_parametros()
    segmentos = dict(SEGMENTACOES)
    if item is None:
        item = PlanoForaPortfolio.objects.create(nome=nome, valor=valor, segmentacao=segmentacao, origem='MANUAL')
        slv.registrar_alteracoes('PLANO_FORA', item, [('criado', 'Plano fora do portfólio criado', '', str(item))], request.user)
    else:
        mudancas = [('nome', 'Nome', item.nome, nome), ('valor', 'Valor', item.valor, valor),
                    ('segmentacao', 'Segmentação', segmentos.get(item.segmentacao, ''), segmentos.get(segmentacao, '')),
                    ('ativo', 'Situação', 'ativo' if item.ativo else 'inativo', 'ativo' if ativo else 'inativo')]
        item.nome, item.valor, item.segmentacao, item.ativo = nome, valor, segmentacao, ativo
        item.save()
        slv.registrar_alteracoes('PLANO_FORA', item, mudancas, request.user)
    messages.success(request, f'Plano fora do portfólio {nome} gravado.')
    return _voltar_parametros()


@login_required
@exige('vendas.lancar', 'parametros.gerenciar')
def api_planos_fora(request):
    """Busca do plano anterior fora do portfólio (Reativação, Migração e Troca de plano).

    ``?admin=1`` (Parametrização) traz também os inativos e o histórico de vendas.
    """
    from .planos_fora import chave

    admin = request.GET.get('admin') == '1' and pode(request.user, 'parametros.gerenciar')

    # Comparado sem acento em Python: "pos" acha "Pós" (são poucos milhares de linhas).
    termos = chave(request.GET.get('q')).split()[:6]
    segmentos = dict(SEGMENTACOES)
    itens = []
    qs = PlanoForaPortfolio.objects.all() if admin else PlanoForaPortfolio.objects.filter(ativo=True)
    for p in qs.order_by('-vendas', 'nome'):
        alvo = chave(f'{p.nome} {p.valor} {p.valor}'.replace('.', ',', 1))
        if all(t in alvo for t in termos):
            item = {'id': p.id, 'nome': p.nome, 'valor': str(p.valor), 'segmentacao': segmentos.get(p.segmentacao, '')}
            if admin:
                item.update(seg=p.segmentacao, ativo=p.ativo, vendas=p.vendas, manual=p.origem == 'MANUAL',
                            ultima=p.ultima_venda.strftime('%d/%m/%Y') if p.ultima_venda else '')
            itens.append(item)
            if len(itens) == (100 if admin else 30):
                break
    return JsonResponse({'ok': True, 'itens': itens})


@login_required
@require_POST
@exige('parametros.gerenciar')
def parametros_adicional(request):
    item = (ServicoAdicional.objects.filter(pk=request.POST.get('id')).first()
            if (request.POST.get('id') or '').isdigit() else None)
    nome = (request.POST.get('nome') or '').strip()[:200]
    tipo = request.POST.get('tipo') or ''
    valor = slv.dinheiro(request.POST.get('valor')) or Decimal('0')
    ativo = request.POST.get('ativo') == 'on' if item else True
    if not nome or tipo not in dict(ServicoAdicional.TIPOS) or valor < 0:
        messages.error(request, 'Informe o tipo (Seguro ou SVA) e o nome.')
        return _voltar_parametros()
    if item is None:
        item = ServicoAdicional.objects.create(tipo=tipo, nome=nome, valor=valor)
        slv.registrar_alteracoes('SERVICO_ADICIONAL', item, [('criado', 'Criado', '', str(item))], request.user)
    else:
        mudancas = [('nome', 'Nome', item.nome, nome), ('tipo', 'Tipo', item.tipo, tipo), ('valor', 'Valor', item.valor, valor),
                    ('ativo', 'Situação', 'ativo' if item.ativo else 'inativo', 'ativo' if ativo else 'inativo')]
        item.nome, item.tipo, item.valor, item.ativo = nome, tipo, valor, ativo
        item.save()
        slv.registrar_alteracoes('SERVICO_ADICIONAL', item, mudancas, request.user)
    messages.success(request, f'{item.get_tipo_display()} {nome} gravado.')
    return _voltar_parametros()
