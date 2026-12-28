"""Telas do Financeiro: painel, caixa das lojas, títulos e baixas."""
import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from contagem_caixa.permissions import lojas as todas_as_lojas

from . import servicos
from .models import (RateioTitulo, Baixa, ContaBancaria, DespesaMesTitulo, ExtratoLinha, LogFinanceiro, PlanoConta,
                     RecebivelCartao, Titulo, antes_do_fim_de_semana)
from .permissoes import (AREAS, e_superadmin, exige, filtrar_por_loja, lojas_permitidas, pode, pode_fluxo_diario,
                         pode_piscofins, ve_loja)

ZERO = Decimal('0.00')
TAMANHO_MAXIMO = 15 * 1024 * 1024
EXTENSOES = ('.pdf', '.jpg', '.jpeg', '.png', '.webp', '.xml')
TIPO_DA_URL = {'pagar': 'PAGAR', 'receber': 'RECEBER'}

logger = logging.getLogger(__name__)


# ── Apoio ───────────────────────────────────────────────────────────────────
class Invalido(Exception):
    pass


def dinheiro(texto, obrigatorio=False, campo='valor'):
    bruto = (texto or '').strip().replace('R$', '').replace(' ', '')
    if not bruto:
        if obrigatorio:
            raise Invalido(f'Informe o {campo}.')
        return ZERO
    if ',' in bruto:
        bruto = bruto.replace('.', '').replace(',', '.')
    try:
        return Decimal(bruto).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        raise Invalido(f'O {campo} "{texto}" não é um número.')


def data(texto, obrigatorio=True, campo='data'):
    valor = parse_date((texto or '').strip())
    if valor is None and (texto or '').count('/') == 2:
        d, m, a = texto.strip().split('/')
        try:
            valor = parse_date(f'{a}-{m.zfill(2)}-{d.zfill(2)}')
        except ValueError:
            valor = None
    if valor is None and obrigatorio:
        raise Invalido(f'Informe a {campo} (dd/mm/aaaa).')
    return valor


def arquivo_ok(arquivo):
    if not arquivo:
        return None
    if arquivo.size > TAMANHO_MAXIMO:
        raise Invalido('O arquivo passa de 15 MB.')
    if not arquivo.name.lower().endswith(EXTENSOES):
        raise Invalido('Anexo aceito: PDF, imagem ou XML.')
    return arquivo


def lojas_do(user):
    ids = lojas_permitidas(user)
    qs = todas_as_lojas()
    return qs if ids is None else qs.filter(id__in=ids)


def _voltar(request, padrao):
    destino = request.POST.get('voltar') or request.GET.get('voltar') or ''
    if destino.startswith('/financeiro/'):
        return redirect(destino)
    return redirect(padrao)


def _contexto_base(request, aba):
    user = request.user
    menu = [(chave, rotulo, icone) for chave, rotulo, icone, _d, _a in AREAS
            if chave != 'baixas' and pode(user, chave)]
    pode_baixas, pode_fech, pode_pis = pode(user, 'baixas'), _pode_ver_fechamento(user), pode_piscofins(user)
    grupos, atual = _menu_grupos(user, aba, {c for c, *_r in menu}, pode_baixas, pode_fech, pode_pis)
    return {'aba': aba, 'menu_fin': menu, 'menu_grupos': grupos, 'menu_atual': atual,
            'e_superadmin': e_superadmin(user), 'pode': {c.replace('.', '_'): pode(user, c) for c in (
        'pagar.ver', 'pagar.editar', 'pagar.cancelar', 'receber.ver', 'receber.editar', 'receber.cancelar',
        'baixas.baixar', 'baixas.estornar', 'bancos.ver', 'bancos.editar', 'bancos.lancar', 'conciliacao.ver',
        'conciliacao.conciliar', 'cartoes.ver', 'cartoes.conciliar', 'plano.ver', 'plano.editar', 'auditoria.ver',
        'caixa.ver', 'notas.ver', 'notas.emitir', 'notas.cancelar')}, 'pode_baixas': pode_baixas, 'pode_fechamento': pode_fech,
        'pode_piscofins': pode_pis, 'pode_fluxo': pode_fluxo_diario(user)}


# Menu lateral do Financeiro: (título do grupo, [(aba, rótulo, ícone, condição)]). A aba é também o nome da URL.
_MENU = [
    (None, [('painel', 'Painel', 'fa-chart-pie', 'sempre')]),
    ('Contas', [('pagar', 'A pagar', 'fa-file-invoice-dollar', 'pagar'),
                ('pagas', 'Pagas', 'fa-circle-check', 'pagar'),
                ('recorrentes', 'Recorrentes', 'fa-repeat', 'recorrentes'),
                ('receber', 'A receber', 'fa-hand-holding-dollar', 'receber'),
                ('recebidas', 'Recebidas', 'fa-circle-check', 'receber'),
                ('baixas', 'Baixa de títulos', 'fa-list-check', '_baixas'),
                ('fluxo', 'Fluxo Diário', 'fa-money-bill-transfer', '_fluxo')]),
    ('Caixa e bancos', [('caixa', 'Caixa das lojas', 'fa-store', 'caixa'),
                        ('fechamento', 'Fechamento de caixa', 'fa-cash-register', '_fechamento'),
                        ('bancos', 'Contas bancárias', 'fa-building-columns', 'bancos'),
                        ('conciliacao', 'Conciliação bancária', 'fa-scale-balanced', 'conciliacao'),
                        ('cartoes', 'Vendas no cartão', 'fa-credit-card', 'cartoes'),
                        ('cartoes_credito', 'Cartões de crédito', 'fa-wallet', 'cartoes')]),
    ('Fiscal', [('notas', 'Notas fiscais', 'fa-file-invoice', 'notas'),
                ('piscofins', 'PIS/Cofins', 'fa-file-invoice-dollar', '_piscofins')]),
    ('Gestão', [('plano', 'Plano de contas', 'fa-sitemap', 'plano'),
                ('auditoria', 'Rastreabilidade', 'fa-clock-rotate-left', 'auditoria'),
                ('acessos', 'Acessos', 'fa-user-shield', '_superadmin')]),
]


# Itens do menu que moram em outro app (a URL não é financeiro:<aba>).
_URL_FORA = {'fluxo': 'contas_pagar:painel'}


def _menu_grupos(user, aba, areas, pode_baixas, pode_fech, pode_pis):
    """Grupos do menu lateral só com o que a pessoa pode abrir, e o item da tela atual."""
    extra = {'sempre': True, '_baixas': pode_baixas, '_fechamento': pode_fech, '_piscofins': pode_pis,
             '_superadmin': e_superadmin(user), '_fluxo': pode_fluxo_diario(user)}
    grupos, atual = [], None
    for titulo, itens in _MENU:
        visiveis = []
        for chave, rotulo, icone, cond in itens:
            if not (extra[cond] if cond in extra else cond in areas):
                continue
            url = reverse(_URL_FORA.get(chave, f'financeiro:{chave}'))
            item = {'aba': chave, 'rotulo': rotulo, 'icone': icone, 'url': url, 'grupo': titulo}
            visiveis.append(item)
            if chave == aba:
                atual = item
        if visiveis:
            grupos.append((titulo, visiveis))
    return grupos, atual


def _pode_ver_fechamento(user):
    from .fechamento import pode_ver
    return pode_ver(user)


def lojas_do_rateio(user):
    """Lojas e setores que entram no rateio (``grupo_rateio`` separa as duas listas na tela).

    Quem tem lojas restritas: só as lojas liberadas. Quem vê todas: as lojas e todos os setores do portal
    (Escritório como "Sede administrativa" no topo). Pedido de 07/12/2026: "Nos rateios das filiais, deve
    puxar todos os setores existentes para poder ter metricas de gasto tambem"."""
    lista = list(lojas_do(user))
    for loja in lista:
        loja.grupo_rateio = 'Lojas'
    if lojas_permitidas(user) is None:
        ja = {l.pk for l in lista}
        from users.models import Sector
        sedes, setores = [], []
        for setor in Sector.objects.exclude(pk__in=ja).order_by('name'):
            setor.grupo_rateio = 'Setores'
            nome = setor.name.strip()
            if re.match(r'(escrit[oó]rio|sede\s+adm)', nome, re.I):
                setor.rotulo_rateio = 'Sede administrativa' + ('' if 'sede' in nome.lower() else f' ({nome})')
                sedes.append(setor)
            else:
                setores.append(setor)
        lista = sedes + lista + setores
        for sede in sedes:
            sede.grupo_rateio = 'Sede'
    return lista


def setores_do_filtro(user):
    """Setores (não lojas) para o filtro "Loja / setor" da lista — só para quem vê todas as lojas."""
    if lojas_permitidas(user) is not None:
        return []
    from users.models import Sector
    lojas = {l.pk for l in lojas_do(user)}
    return [s for s in Sector.objects.order_by('name') if s.pk not in lojas]


def _formulario_basico(request, tipo=None):
    return {
        'lojas_rateio': lojas_do_rateio(request.user),
        'lojas': lojas_do(request.user),
        'setores_filtro': setores_do_filtro(request.user),
        'contas': ContaBancaria.objects.filter(ativa=True),
        'planos': PlanoConta.objects.filter(ativa=True, analitica=True,
                                            **({'tipo': 'DESPESA' if tipo == 'PAGAR' else 'RECEITA'} if tipo else {})),
        'formas': Titulo.FORMAS,
        'hoje': timezone.localdate(),
    }


def titulos_da_loja(qs, user):
    """Recorte por loja de títulos: a loja do título ou qualquer loja do rateio dele."""
    ids = lojas_permitidas(user)
    if ids is None:
        return qs
    return qs.filter(Q(loja_id__in=ids) | Q(pk__in=RateioTitulo.objects.filter(loja_id__in=ids).values('titulo_id')))


def _titulos_visiveis(user):
    qs = Titulo.objects.all()
    tipos = [t for t, area in (('PAGAR', 'pagar'), ('RECEBER', 'receber')) if pode(user, area)]
    return titulos_da_loja(qs.filter(tipo__in=tipos), user)


def _titulo_ou_404(request, pk):
    titulo = get_object_or_404(_titulos_visiveis(request.user), pk=pk)
    return titulo


# ── Painel ──────────────────────────────────────────────────────────────────
def _projecao(titulos, hoje, ve_pagar, ve_receber):
    """Saldo em aberto por faixa de vencimento (só leitura, para o gráfico do painel)."""
    faixas = [('Vencidos', None, hoje - timedelta(days=1)), ('Hoje', hoje, hoje),
              ('1–7 dias', hoje + timedelta(days=1), hoje + timedelta(days=7)),
              ('8–15 dias', hoje + timedelta(days=8), hoje + timedelta(days=15)),
              ('16–30 dias', hoje + timedelta(days=16), hoje + timedelta(days=30)),
              ('Depois', hoje + timedelta(days=31), None)]
    saida = {'rotulos': [f[0] for f in faixas], 'pagar': [], 'receber': []}
    for tipo, chave, ve in (('PAGAR', 'pagar', ve_pagar), ('RECEBER', 'receber', ve_receber)):
        if not ve:
            saida[chave] = None
            continue
        for _r, de, ate in faixas:
            qs = titulos.filter(tipo=tipo)
            if de:
                qs = qs.filter(vencimento__gte=de)
            if ate:
                qs = qs.filter(vencimento__lte=ate)
            agg = qs.aggregate(v=Sum('valor'), b=Sum('valor_baixado'))
            saida[chave].append(float((agg['v'] or ZERO) - (agg['b'] or ZERO)))
    return saida


@login_required
@exige()
def painel(request):
    from .permissoes import chaves_de
    if not e_superadmin(request.user) and not chaves_de(request.user):
        # Só tem o Fechamento de caixa, o PIS/Cofins ou o Fluxo Diário: o painel estaria vazio.
        if _pode_ver_fechamento(request.user):
            return redirect('financeiro:fechamento')
        if pode_piscofins(request.user) or not pode_fluxo_diario(request.user):
            return redirect('financeiro:piscofins')
        return redirect('contas_pagar:painel')
    hoje = timezone.localdate()
    semana = hoje + timedelta(days=7)
    user = request.user
    titulos = _titulos_visiveis(user).filter(status__in=('ABERTO', 'PARCIAL'))

    def resumo(tipo):
        qs = titulos.filter(tipo=tipo)
        def soma(q):
            agg = q.aggregate(v=Sum('valor'), b=Sum('valor_baixado'), n=Count('id'))
            return {'valor': (agg['v'] or ZERO) - (agg['b'] or ZERO), 'n': agg['n'] or 0}
        return {'vencidos': soma(qs.filter(vencimento__lt=hoje)), 'hoje': soma(qs.filter(vencimento=hoje)),
                'semana': soma(qs.filter(vencimento__gt=hoje, vencimento__lte=semana)), 'total': soma(qs)}

    contexto = _contexto_base(request, 'painel')
    contexto.update({
        'hoje': hoje,
        'pagar': resumo('PAGAR') if pode(user, 'pagar') else None,
        'receber': resumo('RECEBER') if pode(user, 'receber') else None,
        'proximos': list(titulos.filter(vencimento__lte=semana).select_related('loja').order_by('vencimento')[:12]),
        'projecao': _projecao(titulos, hoje, pode(user, 'pagar'), pode(user, 'receber')),
    })
    if pode(user, 'bancos'):
        contas = list(filtrar_por_loja(ContaBancaria.objects.filter(ativa=True), user))
        for c in contas:
            c.saldo_atual = c.saldo()
        contexto['contas'] = contas
        contexto['saldo_total'] = sum((c.saldo_atual for c in contas), ZERO)
    if pode(user, 'conciliacao'):
        contexto['extrato_pendente'] = filtrar_por_loja(
            ExtratoLinha.objects.filter(movimento__isnull=True, ignorada=False), user, 'conta__loja').count()
    if pode(user, 'cartoes'):
        cartoes = filtrar_por_loja(RecebivelCartao.objects.all(), user)
        contexto['cartoes_pendentes'] = cartoes.filter(status__in=('PENDENTE', 'DIVERGENTE')).count()
    if pode(user, 'auditoria'):
        contexto['ultimos'] = list(LogFinanceiro.objects.select_related('usuario')[:8])
    contexto['pendencias'] = (contexto.get('extrato_pendente') or 0) + (contexto.get('cartoes_pendentes') or 0)
    return render(request, 'financeiro/painel.html', contexto)


# ── Caixa das lojas ─────────────────────────────────────────────────────────
@login_required
@exige('caixa.ver')
def caixa(request):
    user = request.user
    lojas = list(lojas_do(user))
    loja = None
    if (request.GET.get('loja') or '').isdigit():
        loja = next((l for l in lojas if l.id == int(request.GET['loja'])), None)
    if loja is None and len(lojas) == 1:
        loja = lojas[0]
    hoje = timezone.localdate()
    cartoes = []
    if loja:
        titulos = Titulo.objects.filter(loja=loja)
        abertos = titulos.filter(status__in=('ABERTO', 'PARCIAL'))
        trinta = hoje - timedelta(days=30)
        baixas = Baixa.objects.filter(titulo__loja=loja, estornada=False, data__gte=trinta)

        def saldo(qs):
            agg = qs.aggregate(v=Sum('valor'), b=Sum('valor_baixado'), n=Count('id'))
            return (agg['v'] or ZERO) - (agg['b'] or ZERO), agg['n'] or 0

        def pagos(tipo):
            qs = baixas.filter(titulo__tipo=tipo)
            return sum((b.total for b in qs), ZERO), qs.count()

        if pode(user, 'cartoes'):
            rec = RecebivelCartao.objects.filter(loja=loja)
            pend = rec.filter(status__in=('PENDENTE', 'DIVERGENTE')).count()
            cartoes.append({'titulo': 'Conciliação de Cartões', 'texto': 'Conciliação de Cartões.',
                            'icone': 'fa-credit-card', 'cor': 'violet',
                            'numero': f'{pend} a conferir', 'detalhe': f'{rec.count()} venda(s) da adquirente',
                            'url': reverse('financeiro:cartoes') + f'?loja={loja.id}', 'alerta': pend > 0})
        for tipo, area, nome, texto, icone, cor in (
                ('PAGAR', 'pagar', 'Contas a Pagar', 'Baixe ou edite os títulos a pagar.', 'fa-file-invoice-dollar', 'rose'),
                ('RECEBER', 'receber', 'Contas a Receber', 'Baixe ou edite os títulos a receber.', 'fa-hand-holding-dollar', 'emerald')):
            if pode(user, area):
                valor, n = saldo(abertos.filter(tipo=tipo))
                vencidos = abertos.filter(tipo=tipo, vencimento__lt=hoje).count()
                cartoes.append({'titulo': nome, 'texto': texto, 'icone': icone, 'cor': cor, 'valor': valor,
                                'numero': f'{n} em aberto', 'detalhe': f'{vencidos} vencido(s)' if vencidos else 'nada vencido',
                                'url': reverse(f'financeiro:{area}') + f'?loja={loja.id}', 'alerta': vencidos > 0})
        for tipo, area, nome, texto, cor in (
                ('PAGAR', 'pagar', 'Contas Pagas', 'Edite ou cancele os títulos já pagos.', 'sky'),
                ('RECEBER', 'receber', 'Contas Recebidas', 'Edite ou cancele os títulos já recebidos.', 'teal')):
            if pode(user, area):
                valor, n = pagos(tipo)
                cartoes.append({'titulo': nome, 'texto': texto, 'icone': 'fa-circle-check', 'cor': cor, 'valor': valor,
                                'numero': f'{n} nos últimos 30 dias', 'detalhe': '',
                                'url': reverse('financeiro:pagas' if tipo == 'PAGAR' else 'financeiro:recebidas')
                                + f'?loja={loja.id}', 'alerta': False})
    from .views_caixa import contexto_da_loja, contexto_da_rede
    contexto = _contexto_base(request, 'caixa')
    contexto.update({'lojas': lojas, 'loja': loja, 'cartoes': cartoes},
                    **(contexto_da_loja(request, loja) if loja else contexto_da_rede(request, lojas)))
    return render(request, 'financeiro/caixa.html', contexto)


# ── Títulos ─────────────────────────────────────────────────────────────────
SITUACOES = [('abertos', 'Em aberto'), ('vencidos', 'Vencidos'), ('hoje', 'Vencem hoje'), ('semana', 'Próximos 7 dias'),
             ('quitados', 'Quitados'), ('cancelados', 'Cancelados'), ('todos', 'Todos')]


def filtrar_titulos(request, qs):
    hoje = timezone.localdate()
    f = {k: (request.GET.get(k) or '').strip() for k in ('situacao', 'de', 'ate', 'loja', 'plano', 'forma', 'q', 'conta')}
    f['situacao'] = f['situacao'] or 'abertos'
    s = f['situacao']
    if s == 'abertos':
        qs = qs.filter(status__in=('ABERTO', 'PARCIAL'))
    elif s == 'vencidos':
        qs = qs.filter(status__in=('ABERTO', 'PARCIAL'), vencimento__lt=hoje)
    elif s == 'hoje':
        qs = qs.filter(status__in=('ABERTO', 'PARCIAL'), vencimento=hoje)
    elif s == 'semana':
        qs = qs.filter(status__in=('ABERTO', 'PARCIAL'), vencimento__gte=hoje, vencimento__lte=hoje + timedelta(days=7))
    elif s == 'quitados':
        qs = qs.filter(status='QUITADO')
    elif s == 'cancelados':
        qs = qs.filter(status='CANCELADO')
    de, ate = parse_date(f['de']) if f['de'] else None, parse_date(f['ate']) if f['ate'] else None
    if de:
        qs = qs.filter(vencimento__gte=de)
    if ate:
        qs = qs.filter(vencimento__lte=ate)
    if f['loja'].isdigit():
        qs = qs.filter(Q(loja_id=int(f['loja']))
                       | Q(pk__in=RateioTitulo.objects.filter(loja_id=int(f['loja'])).values('titulo_id')))
    elif f['loja'] == 'sem':
        qs = qs.filter(loja__isnull=True)
    if f['plano'].isdigit():
        qs = qs.filter(Q(plano_id=int(f['plano'])) | Q(plano__pai_id=int(f['plano'])))
    # Forma de pagamento (07/12/2026): a prevista no título ou a de alguma baixa dele; "sem" = sem forma prevista.
    if f['forma'] in dict(Titulo.FORMAS):
        qs = qs.filter(Q(forma=f['forma']) | Q(pk__in=Baixa.objects.filter(forma=f['forma']).values('titulo_id')))
    elif f['forma'] == 'sem':
        qs = qs.filter(forma='')
    if f['q']:
        digitos = ''.join(c for c in f['q'] if c.isdigit())
        filtro = (Q(descricao__icontains=f['q']) | Q(pessoa_nome__icontains=f['q'])
                  | Q(numero_documento__icontains=f['q']) | Q(numero_chamado__icontains=f['q'])
                  | Q(observacao__icontains=f['q']))
        numero = f['q'].lstrip('nNº°o. ').strip()
        if numero.isdigit() and len(numero) < 10:
            filtro |= Q(numero=int(numero))
        if len(digitos) >= 4:
            filtro |= Q(pessoa_documento__contains=digitos) | Q(codigo_barras__contains=digitos)
        qs = qs.filter(filtro)
    return qs, f


def _totais(qs):
    agg = qs.aggregate(v=Sum('valor'), b=Sum('valor_baixado'), n=Count('id'))
    valor, baixado = agg['v'] or ZERO, agg['b'] or ZERO
    return {'valor': valor, 'baixado': baixado, 'saldo': valor - baixado, 'n': agg['n'] or 0}


def _lista_titulos(request, tipo, aba, modo='titulos'):
    user = request.user
    qs = titulos_da_loja(Titulo.objects.filter(tipo=tipo) if tipo else _titulos_visiveis(user), user)
    qs, filtro = filtrar_titulos(request, qs)
    ordem = 'vencimento' if filtro['situacao'] not in ('quitados', 'cancelados', 'todos') else '-vencimento'
    if tipo and request.GET.get('exportar') == 'xlsx':
        return _exportar_titulos(request, tipo, qs.order_by(ordem, 'id'), filtro)
    pagina = Paginator(qs.select_related('loja', 'plano', 'conta_prevista').prefetch_related('rateios__loja')
                       .order_by(ordem, 'id'), 100) \
        .get_page(request.GET.get('p'))
    parametros = request.GET.copy()
    parametros.pop('p', None)
    contexto = _contexto_base(request, aba)
    contexto.update(_formulario_basico(request, tipo))
    contexto.update({
        'tipo': tipo, 'modo': modo, 'pagina': pagina, 'titulos': pagina.object_list, 'filtro': filtro,
        'situacoes': SITUACOES, 'totais': _totais(qs), 'query': parametros.urlencode(),
        'area': 'pagar' if tipo == 'PAGAR' else 'receber' if tipo else 'baixas',
        'planos_filtro': PlanoConta.objects.filter(ativa=True, **({'tipo': 'DESPESA' if tipo == 'PAGAR' else 'RECEITA'}
                                                                  if tipo else {})),
        'pode_editar': pode(user, f'{"pagar" if tipo == "PAGAR" else "receber"}.editar') if tipo else False,
    })
    if aba == 'receber' and contexto['pode_editar'] and request.GET.get('lancar_venda'):
        # Vindo de "Vendas: Agora Cred e Renova": a conta a receber abre preenchida; ao salvar, volta para lá.
        from .receber_vendas import previa
        contexto['pre'] = previa(user, request.GET['lancar_venda'])
        if contexto['pre'] is None:
            messages.info(request, 'Esta venda já tem título ou não está mais na lista.')
            return _voltar(request, 'financeiro:receber_vendas')
        contexto['voltar_para'] = request.GET.get('voltar') or ''
    return render(request, 'financeiro/titulos.html', contexto)


def _exportar_titulos(request, tipo, qs, filtro):
    """A lista de contas a pagar/receber em Excel, com os mesmos filtros da tela (todas as páginas)."""
    from io import BytesIO

    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    from . import auditoria
    from .recorrentes import _texto_seguro as txt

    pagar_ = tipo == 'PAGAR'
    livro = Workbook()
    folha = livro.active
    folha.title = 'Contas a pagar' if pagar_ else 'Contas a receber'
    cab = ['Nº', 'Vencimento', 'Descrição', 'Parcela', 'Fornecedor' if pagar_ else 'Cliente', 'CNPJ/CPF',
           'Nº do documento', 'Plano de contas', 'Loja', 'Rateio', 'Forma', 'Conta prevista', 'Emissão', 'Competência',
           'Valor', 'Pago' if pagar_ else 'Recebido', 'Saldo', 'Situação', 'Nº do movimento (sistema antigo)',
           'Linha digitável', 'Observação', 'Lançado em', 'Lançado por']
    folha.append(cab)
    for c in folha[1]:
        c.font, c.fill = Font(bold=True, color='FFFFFFFF'), PatternFill('solid', fgColor='FF065F46')
    qs = qs.select_related('loja', 'plano', 'conta_prevista', 'criado_por').prefetch_related('rateios__loja')
    n = 0
    for t in qs.iterator(chunk_size=500):
        n += 1
        rateio = '; '.join(f'{r.nome}: {r.valor:.2f}'.replace('.', ',') for r in t.rateios.all())
        folha.append([
            t.numero, t.vencimento, txt(t.descricao), t.rotulo_parcela or '', txt(t.pessoa_nome), t.pessoa_documento,
            txt(t.numero_documento), txt(f'{t.plano.codigo} {t.plano.nome}' if t.plano_id else ''),
            t.loja.name if t.loja_id else 'Escritório / sem loja', txt(rateio), t.get_forma_display() if t.forma else '',
            t.conta_prevista.nome if t.conta_prevista_id else '', t.emissao, t.competencia, t.valor, t.valor_baixado,
            t.saldo, t.get_status_display(), t.numero_movimento, txt(t.codigo_barras), txt(t.observacao),
            timezone.localtime(t.criado_em).replace(tzinfo=None) if t.criado_em else None,
            (t.criado_por.get_full_name() or t.criado_por.username) if t.criado_por_id else '',
        ])
    formatos = {2: 'DD/MM/YYYY', 13: 'DD/MM/YYYY', 14: 'MM/YYYY', 15: 'R$ #,##0.00', 16: 'R$ #,##0.00',
                17: 'R$ #,##0.00', 22: 'DD/MM/YYYY HH:MM'}
    for col, fmt in formatos.items():
        for linha in range(2, n + 2):
            folha.cell(linha, col).number_format = fmt
    if n:
        total = n + 2
        folha.cell(total, 3, 'Total').font = Font(bold=True)
        for col in (15, 16, 17):
            letra = get_column_letter(col)
            c = folha.cell(total, col, f'=SUM({letra}2:{letra}{n + 1})')
            c.font, c.number_format = Font(bold=True), 'R$ #,##0.00'
    larguras = [8, 12, 40, 8, 32, 18, 16, 30, 24, 30, 14, 24, 12, 12, 14, 14, 14, 12, 16, 20, 40, 17, 22]
    for i, w in enumerate(larguras, start=1):
        folha.column_dimensions[get_column_letter(i)].width = w
    folha.freeze_panes = 'A2'
    folha.auto_filter.ref = f'A1:{get_column_letter(len(cab))}{n + 1}'
    saida = BytesIO()
    livro.save(saida)
    area = 'pagar' if pagar_ else 'receber'
    auditoria.registrar(request, 'EXPORTAR', f'Exportou {n} conta(s) a {"pagar" if pagar_ else "receber"} '
                        f'(situação: {filtro["situacao"]})', area=area)
    nome = f'contas-a-{area}-{timezone.localdate():%Y-%m-%d}.xlsx'
    resposta = HttpResponse(saida.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta


@login_required
@exige('pagar.ver')
def pagar(request):
    # Conta recorrente: o título do mês aparece mesmo que a tarefa diária ainda não tenha rodado.
    try:
        with transaction.atomic():  # savepoint: um erro aqui não envenena a requisição
            servicos.lancar_recorrentes()
    except Exception:  # noqa: BLE001 — a lista abre de qualquer jeito
        logger.exception('Falha ao lançar as contas a pagar recorrentes')
    return _lista_titulos(request, 'PAGAR', 'pagar')


@login_required
@exige('receber.ver')
def receber(request):
    return _lista_titulos(request, 'RECEBER', 'receber')


@login_required
@exige('baixas.baixar')
def baixa_de_titulos(request):
    """Todos os títulos em aberto (pagar e receber) para baixar um a um ou em lote."""
    return _lista_titulos(request, None, 'baixas', modo='baixas')


def _ler_titulo(request, tipo, titulo=None):
    p = request.POST
    descricao = (p.get('descricao') or '').strip()
    if not descricao:
        raise Invalido('Descreva o título.')
    campos = {
        'descricao': descricao[:200],
        'pessoa_nome': (p.get('pessoa_nome') or '').strip()[:200],
        'pessoa_documento': ''.join(c for c in (p.get('pessoa_documento') or '') if c.isdigit())[:14],
        'emissao': data(p.get('emissao'), obrigatorio=False) or timezone.localdate(),
        'vencimento': data(p.get('vencimento'), campo='data de vencimento'),
        'competencia': data(p.get('competencia') + '-01' if len(p.get('competencia') or '') == 7
                            else p.get('competencia'), obrigatorio=False),
        'valor': dinheiro(p.get('valor'), obrigatorio=True),
        'forma': p.get('forma') if p.get('forma') in dict(Titulo.FORMAS) else '',
        'codigo_barras': ''.join(c for c in (p.get('codigo_barras') or '') if c.isdigit())[:60],
        'pix_favorecido': (p.get('pix_favorecido') or '').strip()[:120],
        'observacao': (p.get('observacao') or '').strip(),
    }
    # A conta a pagar não mostra mais o Nº do documento (virou Nº do chamado): só mexe no que veio na tela.
    for campo, tam in (('numero_documento', 60), ('numero_chamado', 30)):
        if campo in p:
            campos[campo] = (p.get(campo) or '').strip()[:tam]
    if campos['pessoa_documento'] and len(campos['pessoa_documento']) not in (11, 14):
        raise Invalido('O CNPJ/CPF precisa ter 11 ou 14 dígitos.')
    plano_id = p.get('plano') or ''
    campos['plano'] = None
    if plano_id.isdigit():
        campos['plano'] = PlanoConta.objects.filter(pk=int(plano_id), analitica=True, ativa=True).first()
        if campos['plano'] is None:
            raise Invalido('Escolha uma conta analítica ativa do plano de contas.')
    elif tipo == 'PAGAR':
        # 08/12/2026: é o plano que classifica a despesa no /contas-a-pagar/ ("deve ter uma
        # classificação obrigatória") — conta a pagar não entra mais sem ele.
        raise Invalido('Escolha o plano de contas: é ele que classifica a despesa.')
    loja_id = p.get('loja') or ''
    campos['loja'] = None
    if loja_id.isdigit():
        # Centro de custo (07/12/2026): a loja liberada ou, para quem vê todas, qualquer setor do portal.
        campos['loja'] = lojas_do(request.user).filter(pk=int(loja_id)).first()
        if campos['loja'] is None:
            campos['loja'] = next((s for s in setores_do_filtro(request.user) if s.pk == int(loja_id)), None)
        if campos['loja'] is None:
            raise Invalido('Centro de custo fora das suas lojas liberadas.')
    elif (lojas_permitidas(request.user) is not None and p.get('ratear') != '1'
          and not (titulo is not None and titulo.rateios.exists())):
        raise Invalido('Escolha o centro de custo do título.')
    conta_id = p.get('conta_prevista') or ''
    campos['conta_prevista'] = ContaBancaria.objects.filter(pk=int(conta_id)).first() if conta_id.isdigit() else None
    return campos


def ler_rateio(request, total):
    """[(loja, fração em %)] quando "Ratear entre lojas" vem marcado; None quando não. Levanta Invalido.

    Na tela cada loja recebe um valor em R$; os valores precisam somar `total` (o valor do lançamento).
    Viram proporção para dividir cada parcela (com uma parcela só, cada loja fica com o valor digitado).
    """
    p = request.POST
    if p.get('ratear') != '1':
        return None
    total = Decimal(total or 0)
    if total <= 0:
        raise Invalido('Rateio: informe o valor do lançamento antes de ratear.')
    permitidas = {l.pk: l for l in lojas_do_rateio(request.user)}
    por_nome = {' '.join(l.name.lower().split()): l for l in permitidas.values()}
    lojas, valores = p.getlist('rateio_loja'), p.getlist('rateio_valor')
    outras = p.getlist('rateio_outra') + [''] * len(lojas)
    linhas, vistas = [], set()
    for loja_id, valor, outra in zip(lojas, valores, outras):
        outra = ' '.join((outra or '').split())
        if loja_id == 'outra':
            # Loja digitada à mão: se o nome é de uma loja liberada, vale a do cadastro.
            if not outra:
                raise Invalido('Rateio: digite o nome da outra loja.')
            alvo = por_nome.get(outra.lower(), outra[:120])
        elif not (loja_id or valor or '').strip():
            continue
        elif loja_id.isdigit() and int(loja_id) in permitidas:
            alvo = permitidas[int(loja_id)]
        else:
            raise Invalido('Rateio: escolha lojas das suas lojas liberadas (ou "Outra loja" e digite o nome).')
        chave = alvo.lower() if isinstance(alvo, str) else alvo.pk
        nome = alvo if isinstance(alvo, str) else alvo.name
        if chave in vistas:
            raise Invalido(f'Rateio: a loja {nome} aparece duas vezes.')
        vistas.add(chave)
        quanto = dinheiro(valor, obrigatorio=True, campo='valor do rateio')
        if quanto <= 0:
            raise Invalido('Rateio: todo valor precisa ser maior que zero.')
        linhas.append((alvo, quanto))
    if len(linhas) < 2:
        raise Invalido('Rateio: escolha ao menos duas lojas (com uma só, use o campo Loja).')
    soma = sum(v for _l, v in linhas)
    if soma != total:
        def brl(v):
            return 'R$ ' + f'{v:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
        falta = total - soma
        raise Invalido(f'Rateio: os valores somam {brl(soma)}, mas o lançamento é de {brl(total)} '
                       + (f'(faltam {brl(falta)}).' if falta > 0 else f'(passou {brl(-falta)}).'))
    return [(loja, valor * 100 / total) for loja, valor in linhas]


INTERVALOS_PRONTOS = ('MENSAL', '7', '14', '15', '21', '28', '30')
MAX_DIAS_INTERVALO = 366


def _ler_intervalo(p, parcelas):
    """(intervalo, vencimentos) do lançamento parcelado — 08/12/2026.

    Pedido: "Ao lançar uma despesa, deve poder editar o Intervalo ou escolher a data de cada parcela, nem sempre
    é semanal/quinzenal/mensal certinho". Além dos prontos: ``DIAS`` (a cada N dias, em ``intervalo_dias``) e
    ``DATAS`` (uma data por parcela em ``parcela_data``; as datas mandam e o 1º vencimento vira a primeira).
    """
    intervalo = p.get('intervalo') or 'MENSAL'
    if parcelas <= 1:
        return 'MENSAL', None
    if intervalo == 'DIAS':
        texto = (p.get('intervalo_dias') or '').strip()
        if not texto.isdigit() or not 1 <= int(texto) <= MAX_DIAS_INTERVALO:
            raise Invalido(f'Intervalo: informe de 1 a {MAX_DIAS_INTERVALO} dias entre as parcelas.')
        return str(int(texto)), None
    if intervalo == 'DATAS':
        textos = [t for t in p.getlist('parcela_data')]
        if len(textos) != parcelas:
            raise Invalido(f'Informe a data de cada uma das {parcelas} parcelas.')
        datas = []
        for i, texto in enumerate(textos, start=1):
            datas.append(data(texto, campo=f'data da parcela {i}'))
        if any(b < a for a, b in zip(datas, datas[1:])):
            raise Invalido('As datas das parcelas precisam estar em ordem (da primeira para a última).')
        return 'MENSAL', datas
    return (intervalo if intervalo in INTERVALOS_PRONTOS else 'MENSAL'), None


@login_required
@require_POST
def titulo_novo(request, area):
    tipo = TIPO_DA_URL.get(area)
    if not tipo or not pode(request.user, f'{area}.editar'):
        messages.error(request, 'Lançar este tipo de título não está liberado para o seu usuário.')
        return redirect('financeiro:painel')
    try:
        campos = _ler_titulo(request, tipo)
        anexo = arquivo_ok(request.FILES.get('anexo'))
        parcelas = int(request.POST.get('parcelas') or 1)
        intervalo, vencimentos = _ler_intervalo(request.POST, parcelas)
        if vencimentos:
            campos['vencimento'] = vencimentos[0]
        valor_e_da_parcela = request.POST.get('valor_modo') == 'parcela'
        if valor_e_da_parcela and parcelas > 1:
            campos['valor'] = campos['valor'] * parcelas
        # "Recorrente" (03/12/2026): a conta volta todo mês, no dia do vencimento.
        recorrente = tipo == 'PAGAR' and request.POST.get('recorrente') == '1'
        if recorrente and parcelas > 1:
            raise Invalido('Conta recorrente é lançada uma por mês: deixe 1 parcela (ou desmarque "Recorrente").')
        # "Antecipar caso caia no fim de semana" (14/12/2026): este título e os próximos vencem na sexta anterior.
        antecipar = recorrente and request.POST.get('antecipar_fim_de_semana') == '1'
        digitado = campos['vencimento']
        if antecipar:
            campos['vencimento'] = antes_do_fim_de_semana(digitado)
            vencimentos = None
            if campos['vencimento'].month != digitado.month and not campos['competencia']:
                campos['competencia'] = digitado.replace(day=1)
        rateio = ler_rateio(request, campos['valor'])
        with transaction.atomic():
            if rateio:
                criados = servicos.criar_titulos_rateados(dict(campos, tipo=tipo), rateio, usuario=request.user,
                                                          request=request, parcelas=parcelas, intervalo=intervalo,
                                                          vencimentos=vencimentos, anexo=anexo)
            else:
                criados = servicos.criar_titulos(dict(campos, tipo=tipo), usuario=request.user, request=request,
                                                 parcelas=parcelas, intervalo=intervalo, vencimentos=vencimentos,
                                                 anexo=anexo)
            despesa = servicos.tornar_recorrente(criados[0], usuario=request.user, request=request,
                                                 vencimento=digitado, antecipar=antecipar) if recorrente else None
    except (Invalido, servicos.RegraFinanceira, ValueError) as exc:
        messages.error(request, str(exc))
        return _voltar(request, f'financeiro:{area}')
    # 08/12/2026: "Ao lançar um título: seria legal se aparecesse o número da despesa gerada" — o Nº vem do
    # servicos.numerar(), gravado depois da criação: lê do banco.
    numeros = sorted({n for n in Titulo.objects.filter(pk__in=[c.pk for c in criados])
                      .values_list('numero', flat=True) if n})
    rotulo = ('Nº ' + ', '.join(str(n) for n in numeros) + ' · ') if numeros else ''
    if despesa is not None:
        seguintes = DespesaMesTitulo.objects.filter(mes__despesa=despesa).exclude(titulo=criados[0]).count()
        messages.success(request, f'Conta recorrente lançada: {rotulo}{criados[0].descricao}. Ela volta todo mês no dia '
                                  f'{despesa.dia_vencimento}'
                                  + (', antecipando para a sexta-feira quando cair no fim de semana'
                                     if despesa.antecipar_fim_de_semana else '')
                                  + (f' ({seguintes} mês(es) seguinte(s) já lançado(s))' if seguintes else '')
                                  + '. Para parar, desative em Despesas recorrentes.')
        return _voltar(request, f'financeiro:{area}')
    if rateio:
        messages.success(request, f'Lançado com rateio entre {len(rateio)} lojas: {rotulo}{len(criados)} título(s).')
    elif len(criados) > 1:
        messages.success(request, f'{len(criados)} parcelas lançadas: {rotulo}{criados[0].descricao}.')
    else:
        messages.success(request, f'Título lançado: {rotulo}{criados[0].descricao}.')
    return _voltar(request, f'financeiro:{area}')


@login_required
@exige('pagar.ver', 'receber.ver', 'baixas.baixar')
def titulo(request, pk):
    titulo = _titulo_ou_404(request, pk)
    area = 'pagar' if titulo.tipo == 'PAGAR' else 'receber'
    contexto = _contexto_base(request, area)
    contexto.update(_formulario_basico(request, titulo.tipo))
    contexto.update({
        'titulo': titulo, 'area': area,
        'baixas': list(titulo.baixas.select_related('conta', 'criado_por', 'estornada_por').order_by('data', 'id')),
        'irmaos': list(Titulo.objects.filter(grupo=titulo.grupo).exclude(pk=titulo.pk).order_by('parcela'))
        if titulo.parcelas > 1 else [],
        'historico': list(LogFinanceiro.objects.filter(
            Q(objeto_tipo='titulo', objeto_id=str(titulo.pk))
            | Q(objeto_tipo='baixa', objeto_id__in=[str(b) for b in titulo.baixas.values_list('pk', flat=True)]))
            .select_related('usuario')[:60]) if pode(request.user, 'auditoria') else None,
        'pode_editar': pode(request.user, f'{area}.editar'),
        'pode_cancelar': pode(request.user, f'{area}.cancelar'),
    })
    contexto['pode_ratear'] = contexto['pode_editar'] and titulo.status != 'CANCELADO'
    contexto['irmaos_abertos'] = [t for t in contexto['irmaos'] if t.status != 'CANCELADO']
    contexto['rateios'] = list(titulo.rateios.select_related('loja').order_by('-valor', 'id'))
    return render(request, 'financeiro/titulo.html', contexto)


@login_required
@require_POST
def titulo_editar(request, pk):
    titulo = _titulo_ou_404(request, pk)
    area = 'pagar' if titulo.tipo == 'PAGAR' else 'receber'
    if not pode(request.user, f'{area}.editar'):
        messages.error(request, 'Editar títulos não está liberado para o seu usuário.')
        return redirect('financeiro:titulo', pk)
    try:
        campos = _ler_titulo(request, titulo.tipo, titulo)
        anexo = arquivo_ok(request.FILES.get('anexo'))
        if anexo:
            campos['anexo'], campos['anexo_nome'] = anexo, anexo.name[:255]
        servicos.editar_titulo(titulo, campos, usuario=request.user, request=request)
        messages.success(request, 'Título atualizado.')
    except (Invalido, servicos.RegraFinanceira) as exc:
        messages.error(request, str(exc))
    return redirect('financeiro:titulo', pk)


@login_required
@require_POST
def titulo_ratear(request, pk):
    """Cria, refaz ou tira a divisão de um título entre lojas (o título continua um só)."""
    titulo = _titulo_ou_404(request, pk)
    area = 'pagar' if titulo.tipo == 'PAGAR' else 'receber'
    if not pode(request.user, f'{area}.editar'):
        messages.error(request, 'Editar títulos não está liberado para o seu usuário.')
        return redirect('financeiro:titulo', pk)
    todas = request.POST.get('todas_parcelas') == '1'
    try:
        if request.POST.get('tirar') == '1':
            loja_id = request.POST.get('loja') or ''
            loja = lojas_do(request.user).filter(pk=int(loja_id)).first() if loja_id.isdigit() else None
            if loja_id.isdigit() and loja is None:
                raise Invalido('Loja fora das suas lojas liberadas.')
            if loja is None and lojas_permitidas(request.user) is not None:
                raise Invalido('Escolha a loja que fica com o título.')
            servicos.tirar_rateio(titulo, loja, usuario=request.user, request=request, todas_parcelas=todas)
            messages.success(request, 'Rateio tirado: o título ficou numa loja só.')
            return redirect('financeiro:titulo', pk)
        rateio = ler_rateio(request, titulo.valor)
        if not rateio:
            raise Invalido('Escolha as lojas e os valores do rateio.')
        feitos, pulados = servicos.ratear_titulo(titulo, rateio, usuario=request.user, request=request,
                                                 todas_parcelas=todas)
    except (Invalido, servicos.RegraFinanceira) as exc:
        messages.error(request, str(exc))
        return redirect('financeiro:titulo', pk)
    messages.success(request, f'Rateio salvo entre {len(rateio)} lojas'
                     + (f' em {len(feitos)} parcelas' if len(feitos) > 1 else '') + '.'
                     + (f' {len(pulados)} parcela(s) cancelada(s) ficaram como estavam.' if pulados else ''))
    return redirect('financeiro:titulo', pk)


@login_required
@require_POST
def titulo_cancelar(request, pk):
    titulo = _titulo_ou_404(request, pk)
    area = 'pagar' if titulo.tipo == 'PAGAR' else 'receber'
    if not pode(request.user, f'{area}.cancelar'):
        messages.error(request, 'Cancelar títulos não está liberado para o seu usuário.')
        return redirect('financeiro:titulo', pk)
    try:
        servicos.cancelar_titulo(titulo, request.POST.get('motivo'), usuario=request.user, request=request)
        messages.success(request, 'Título cancelado.')
    except servicos.RegraFinanceira as exc:
        messages.error(request, str(exc))
    return redirect('financeiro:titulo', pk)


@login_required
@require_POST
def titulo_excluir(request, pk):
    titulo = _titulo_ou_404(request, pk)
    area = 'pagar' if titulo.tipo == 'PAGAR' else 'receber'
    if not pode(request.user, f'{area}.cancelar'):
        messages.error(request, 'Excluir títulos não está liberado para o seu usuário.')
        return redirect('financeiro:titulo', pk)
    try:
        servicos.excluir_titulo(titulo, usuario=request.user, request=request)
    except servicos.RegraFinanceira as exc:
        messages.error(request, str(exc))
        return redirect('financeiro:titulo', pk)
    messages.success(request, 'Título excluído.')
    return redirect(f'financeiro:{area}')


def _ler_baixa(request, titulo=None):
    p = request.POST
    conta = ContaBancaria.objects.filter(pk=int(p['conta'])).first() if (p.get('conta') or '').isdigit() else None
    if conta is None:
        raise Invalido('Escolha a conta bancária.')
    # 07/12/2026: "Quando for da baixa, não peça a forma de pagamento, já use a que estava indicado" — dar
    # baixa num título com forma prevista usa essa forma; só o título sem forma (e a correção) pergunta.
    if titulo is not None and titulo.forma:
        forma = titulo.forma
    else:
        forma = p.get('forma') if p.get('forma') in dict(Titulo.FORMAS) else ''
    if not forma:
        raise Invalido('Escolha a forma de pagamento.')
    juros = dinheiro(p.get('juros'), campo='juros')
    multa = dinheiro(p.get('multa'), campo='multa')
    desconto = dinheiro(p.get('desconto'), campo='desconto')
    if 'pago' in p:
        # O que se digita é o que saiu/entrou na conta; o principal é o que sobra tirando juros e multa.
        pago = dinheiro(p.get('pago'), obrigatorio=True, campo='valor pago')
        valor = pago - juros - multa + desconto
        saldo = titulo.saldo if titulo is not None else None
        if saldo is not None and valor > saldo and not juros and not multa:
            juros, valor = valor - saldo, saldo        # pagou a mais: a diferença é juros
        elif saldo is not None and ZERO < valor < saldo and p.get('quitar'):
            desconto, valor = desconto + saldo - valor, saldo   # quitou por menos: a diferença é desconto
    else:
        valor = dinheiro(p.get('valor'), obrigatorio=True)
    return {
        'data': data(p.get('data'), campo='data do pagamento'),
        'conta': conta, 'forma': forma,
        'valor': valor, 'juros': juros, 'multa': multa, 'desconto': desconto,
        'observacao': (p.get('observacao') or '').strip()[:255],
    }


@login_required
@exige('baixas.baixar')
@require_POST
def titulo_baixar(request, pk):
    titulo = _titulo_ou_404(request, pk)
    try:
        campos = _ler_baixa(request, titulo)
        comprovante = arquivo_ok(request.FILES.get('comprovante'))
        servicos.baixar(titulo, comprovante=comprovante, usuario=request.user, request=request, **campos)
        messages.success(request, f'Baixa registrada: {titulo.descricao}.')
    except (Invalido, servicos.RegraFinanceira) as exc:
        messages.error(request, str(exc))
    return _voltar(request, reverse('financeiro:titulo', args=[pk]))


@login_required
@exige('baixas.baixar')
@require_POST
def baixar_lote(request):
    """Baixa vários títulos pelo saldo, na mesma data e conta."""
    ids = [int(i) for i in request.POST.getlist('titulos') if i.isdigit()][:300]
    if not ids:
        messages.error(request, 'Marque os títulos que vai baixar.')
        return _voltar(request, 'financeiro:baixas')
    p = request.POST
    try:
        conta = ContaBancaria.objects.filter(pk=int(p.get('conta') or 0), ativa=True).first()
        if conta is None:
            raise Invalido('Escolha a conta bancária.')
        # A forma escolhida aqui só vale para os títulos sem forma indicada; os outros usam a deles.
        forma = p.get('forma') if p.get('forma') in dict(Titulo.FORMAS) else ''
        quando = data(p.get('data'), campo='data do pagamento')
    except (Invalido, ValueError) as exc:
        messages.error(request, str(exc))
        return _voltar(request, 'financeiro:baixas')
    feitos, erros, total = 0, [], ZERO
    marcados = list(_titulos_visiveis(request.user).filter(pk__in=ids, status__in=('ABERTO', 'PARCIAL')))
    if not forma and any(not t.forma for t in marcados):
        messages.error(request, 'Escolha a forma de pagamento para os títulos que não têm uma indicada.')
        return _voltar(request, 'financeiro:baixas')
    for titulo in marcados:
        try:
            baixa = servicos.baixar(titulo, quando, titulo.saldo, conta, titulo.forma or forma, observacao='Baixa em lote',
                                    usuario=request.user, request=request)
            feitos += 1
            total += baixa.total
        except servicos.RegraFinanceira as exc:
            erros.append(f'{titulo.descricao}: {exc}')
    if feitos:
        messages.success(request, f'{feitos} título(s) baixado(s) em {conta.nome} — R$ {total:,.2f}'
                         .replace(',', 'X').replace('.', ',').replace('X', '.'))
    for erro in erros[:10]:
        messages.error(request, erro)
    return _voltar(request, 'financeiro:baixas')


# ── Contas pagas / recebidas ────────────────────────────────────────────────
def _lista_baixas(request, tipo, aba):
    user = request.user
    qs = filtrar_por_loja(Baixa.objects.filter(titulo__tipo=tipo), user, 'titulo__loja')
    f = {k: (request.GET.get(k) or '').strip() for k in ('de', 'ate', 'loja', 'conta', 'q', 'estornadas')}
    hoje = timezone.localdate()
    de = parse_date(f['de']) if f['de'] else hoje.replace(day=1)
    ate = parse_date(f['ate']) if f['ate'] else hoje
    f['de'], f['ate'] = de.isoformat(), ate.isoformat()
    qs = qs.filter(data__gte=de, data__lte=ate)
    if f['estornadas'] == '1':
        qs = qs.filter(estornada=True)
    elif f['estornadas'] != 'todas':
        qs = qs.filter(estornada=False)
    if f['loja'].isdigit():
        qs = qs.filter(titulo__loja_id=int(f['loja']))
    if f['conta'].isdigit():
        qs = qs.filter(conta_id=int(f['conta']))
    if f['q']:
        qs = qs.filter(Q(titulo__descricao__icontains=f['q']) | Q(titulo__pessoa_nome__icontains=f['q'])
                       | Q(titulo__numero_documento__icontains=f['q']) | Q(observacao__icontains=f['q']))
    if request.GET.get('exportar') == 'xlsx':
        return _exportar_baixas(request, tipo, qs.order_by('data', 'id'), f)
    baixas = list(qs.select_related('titulo', 'titulo__loja', 'conta', 'criado_por', 'estornada_por')
                  .order_by('-data', '-id')[:500])
    contexto = _contexto_base(request, aba)
    contexto.update(_formulario_basico(request, tipo))
    contexto.update({
        'tipo': tipo, 'baixas': baixas, 'filtro': f,
        'total': sum((b.total for b in baixas if not b.estornada), ZERO),
        'total_juros': sum((b.juros + b.multa for b in baixas if not b.estornada), ZERO),
        'total_desconto': sum((b.desconto for b in baixas if not b.estornada), ZERO),
        'limitado': len(baixas) == 500,
        'query': '&'.join(f'{k}={quote(v)}' for k, v in f.items() if v),
    })
    return render(request, 'financeiro/baixas.html', contexto)


def _exportar_baixas(request, tipo, qs, filtro):
    """Contas pagas/recebidas em Excel, com os filtros da tela e todas as linhas (08/12/2026).

    Pedido: "em /financeiro/pagas/ Coloque o botão para conseguir exportar relatório".
    """
    from io import BytesIO

    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    from . import auditoria
    from .recorrentes import _texto_seguro as txt

    pagar_ = tipo == 'PAGAR'
    livro = Workbook()
    folha = livro.active
    folha.title = 'Contas pagas' if pagar_ else 'Contas recebidas'
    cab = ['Data do pagamento' if pagar_ else 'Data do recebimento', 'Nº', 'Descrição', 'Parcela',
           'Fornecedor' if pagar_ else 'Cliente', 'CNPJ/CPF', 'Nº do chamado', 'Plano de contas', 'Loja', 'Vencimento',
           'Valor principal', 'Juros', 'Multa', 'Desconto', 'Total', 'Conta', 'Forma', 'Observação da baixa',
           'Situação', 'Baixado por', 'Baixado em', 'Estornada em', 'Motivo do estorno']
    folha.append(cab)
    for c in folha[1]:
        c.font, c.fill = Font(bold=True, color='FFFFFFFF'), PatternFill('solid', fgColor='FF065F46')
    qs = qs.select_related('titulo', 'titulo__loja', 'titulo__plano', 'conta', 'criado_por')
    n = 0
    for b in qs.iterator(chunk_size=500):
        n += 1
        t = b.titulo
        folha.append([
            b.data, t.numero, txt(t.descricao), t.rotulo_parcela or '', txt(t.pessoa_nome), t.pessoa_documento,
            txt(t.numero_chamado), txt(f'{t.plano.codigo} {t.plano.nome}' if t.plano_id else ''),
            t.loja.name if t.loja_id else 'Escritório / sem loja', t.vencimento, b.valor, b.juros, b.multa,
            b.desconto, b.total, b.conta.nome if b.conta_id else '', b.get_forma_display() if b.forma else '',
            txt(b.observacao), 'Estornada' if b.estornada else ('Paga' if pagar_ else 'Recebida'),
            (b.criado_por.get_full_name() or b.criado_por.username) if b.criado_por_id else '',
            timezone.localtime(b.criado_em).replace(tzinfo=None) if b.criado_em else None,
            timezone.localtime(b.estornada_em).replace(tzinfo=None) if b.estornada_em else None,
            txt(b.motivo_estorno),
        ])
    formatos = {1: 'DD/MM/YYYY', 10: 'DD/MM/YYYY', 11: 'R$ #,##0.00', 12: 'R$ #,##0.00', 13: 'R$ #,##0.00',
                14: 'R$ #,##0.00', 15: 'R$ #,##0.00', 21: 'DD/MM/YYYY HH:MM', 22: 'DD/MM/YYYY HH:MM'}
    for col, fmt in formatos.items():
        for linha in range(2, n + 2):
            folha.cell(linha, col).number_format = fmt
    if n:
        # Total sem as estornadas (como os totais da tela).
        total = n + 2
        folha.cell(total, 3, 'Total (sem estornadas)').font = Font(bold=True)
        for col in (11, 12, 13, 14, 15):
            letra = get_column_letter(col)
            c = folha.cell(total, col, f'=SUMIFS({letra}2:{letra}{n + 1},S2:S{n + 1},"<>Estornada")')
            c.font, c.number_format = Font(bold=True), 'R$ #,##0.00'
    larguras = [14, 8, 40, 8, 32, 18, 12, 30, 24, 12, 14, 12, 12, 12, 14, 24, 14, 32, 12, 22, 17, 17, 30]
    for i, w in enumerate(larguras, start=1):
        folha.column_dimensions[get_column_letter(i)].width = w
    folha.freeze_panes = 'A2'
    folha.auto_filter.ref = f'A1:{get_column_letter(len(cab))}{n + 1}'
    saida = BytesIO()
    livro.save(saida)
    area = 'pagar' if pagar_ else 'receber'
    auditoria.registrar(request, 'EXPORTAR', f'Exportou {n} conta(s) {"paga(s)" if pagar_ else "recebida(s)"} '
                        f'de {filtro["de"]} a {filtro["ate"]}', area=area)
    nome = f'contas-{"pagas" if pagar_ else "recebidas"}-{filtro["de"]}-a-{filtro["ate"]}.xlsx'
    resposta = HttpResponse(saida.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta


@login_required
@exige('pagar.ver')
def pagas(request):
    return _lista_baixas(request, 'PAGAR', 'pagas')


@login_required
@exige('receber.ver')
def recebidas(request):
    return _lista_baixas(request, 'RECEBER', 'recebidas')


def _baixa_ou_404(request, pk):
    qs = filtrar_por_loja(Baixa.objects.select_related('titulo'), request.user, 'titulo__loja')
    baixa = get_object_or_404(qs, pk=pk)
    if not pode(request.user, 'pagar' if baixa.titulo.tipo == 'PAGAR' else 'receber'):
        raise Http404('Baixa não encontrada.')
    return baixa


@login_required
@exige('baixas.estornar')
@require_POST
def baixa_editar(request, pk):
    baixa = _baixa_ou_404(request, pk)
    try:
        campos = _ler_baixa(request)
        comprovante = arquivo_ok(request.FILES.get('comprovante'))
        if comprovante:
            campos['comprovante'], campos['comprovante_nome'] = comprovante, comprovante.name[:255]
        servicos.editar_baixa(baixa, campos, usuario=request.user, request=request)
        messages.success(request, 'Baixa corrigida.')
    except (Invalido, servicos.RegraFinanceira) as exc:
        messages.error(request, str(exc))
    return _voltar(request, reverse('financeiro:titulo', args=[baixa.titulo_id]))


@login_required
@exige('baixas.estornar')
@require_POST
def baixa_estornar(request, pk):
    baixa = _baixa_ou_404(request, pk)
    try:
        servicos.estornar_baixa(baixa, request.POST.get('motivo'), usuario=request.user, request=request)
        messages.success(request, 'Baixa estornada: o título voltou a ficar em aberto.')
    except servicos.RegraFinanceira as exc:
        messages.error(request, str(exc))
    return _voltar(request, reverse('financeiro:titulo', args=[baixa.titulo_id]))


@login_required
@exige()
def anexo(request, tipo, pk):
    """Abre o anexo do título ou o comprovante da baixa (com o mesmo recorte de acesso)."""
    if tipo == 'titulo':
        obj = _titulo_ou_404(request, pk)
        arquivo = obj.anexo
    else:
        obj = _baixa_ou_404(request, pk)
        arquivo = obj.comprovante
    if not arquivo:
        messages.error(request, 'Sem arquivo anexado.')
        return redirect('financeiro:painel')
    return redirect(arquivo.url)
