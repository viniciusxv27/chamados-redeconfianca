import hmac
import json
import os
import re
import logging
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.error import URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import DatabaseError, transaction
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.evolution import enviar_texto
from tickets.models import Category, Ticket, TicketAttachment, TicketLog
from users.models import User

from .ai import (analyze_expense, documento_do_vendedor, documento_valido, e_da_empresa, e_pdf, limpar_itens, parcelas_lidas,
                 paginas_do_pdf, parcelas_identificadas)
from .exportacao import conciliacao_excel, conciliacao_geral_excel, extrato_excel
from .fatura import TOLERANCIA_DIAS, compra_antiga, conciliar, janela_do_portal, ler_fatura
from . import mercadinho as regras_mercadinho
from .models import PARCELAS_MAX, AcessoCartoes, Cartao, ConfigMercadinho, CartaoHistorico, Gasto, GastoComprovante, RascunhoGasto, fala_em_mercadinho
from .rascunho import (TEXTO_CANCELADO, TEXTO_EXPIRADO, TEXTO_NADA_PARA_CANCELAR, e_cancelamento, ler_texto,
                       pendentes_de, rascunho_da_pessoa)
from .permissions import (
    can_access_cartoes,
    can_manage_cartao,
    pode_administrar_acessos,
    pode_gerir_cartoes,
    cartoes_do_usuario,
    is_superadmin,
)

logger = logging.getLogger(__name__)

CARTAO_CATEGORY_ID = 99


def _parse_valor(raw):
    """Converte '1.234,56' / '1234,56' / '1234.56' → Decimal. Erro → None."""
    if raw is None:
        return None
    txt = str(raw).replace('R$', '').replace(' ', '').strip()
    if not txt:
        return None
    if ',' in txt and '.' in txt:
        txt = txt.replace('.', '').replace(',', '.')
    elif ',' in txt:
        txt = txt.replace(',', '.')
    try:
        return Decimal(txt)
    except (InvalidOperation, ValueError):
        return None


def _periodo_do_request(request, padrao_dias=90):
    """Início e fim vindos da querystring, com um padrão sensato."""
    hoje = timezone.localdate()
    inicio = parse_date(request.GET.get('de') or '') or (hoje - timedelta(days=padrao_dias))
    fim = parse_date(request.GET.get('ate') or '') or hoje
    if inicio > fim:
        inicio, fim = fim, inicio
    return inicio, fim


@login_required
def dashboard(request):
    if not can_access_cartoes(request.user):
        messages.error(request, 'Acesso restrito ao módulo de Cartões.')
        return redirect('home')

    inicio, fim = _periodo_do_request(request)
    visiveis = cartoes_do_usuario(request.user)

    # Filtros da tela. O período vale para os números; responsável, bandeira e
    # situação recortam quais cartões aparecem.
    responsavel_id = request.GET.get('responsavel') or ''
    bandeira = request.GET.get('bandeira') or ''
    situacao = request.GET.get('situacao') or ''
    busca = (request.GET.get('q') or '').strip()

    if responsavel_id.isdigit():
        visiveis = visiveis.filter(responsavel_id=int(responsavel_id))
    if bandeira in dict(Cartao.BANDEIRA_CHOICES):
        visiveis = visiveis.filter(bandeira=bandeira)
    if situacao == 'ativos':
        visiveis = visiveis.filter(ativo=True)
    elif situacao == 'inativos':
        visiveis = visiveis.filter(ativo=False)
    if busca:
        visiveis = visiveis.filter(
            Q(apelido__icontains=busca) | Q(last4__icontains=busca)
            | Q(responsavel__first_name__icontains=busca)
            | Q(responsavel__last_name__icontains=busca))

    no_periodo = Q(gastos__data_gasto__gte=inicio, gastos__data_gasto__lte=fim)
    cartoes = list(visiveis.annotate(
        total_gasto=Sum('gastos__valor', filter=no_periodo),
        num_gastos=Count('gastos', filter=no_periodo),
    ))

    gastos = Gasto.objects.filter(
        cartao__in=[c.id for c in cartoes], data_gasto__gte=inicio, data_gasto__lte=fim)

    resumo = gastos.aggregate(total=Sum('valor'), quantidade=Count('id'))
    total = resumo['total'] or Decimal('0')
    quantidade = resumo['quantidade'] or 0

    por_categoria = list(
        gastos.exclude(categoria_gasto='')
        .values('categoria_gasto').annotate(total=Sum('valor'), n=Count('id'))
        .order_by('-total')[:6])
    maior = total and max((c['total'] for c in por_categoria), default=Decimal('0'))
    for linha in por_categoria:
        linha['fatia'] = round(linha['total'] / maior * 100) if maior else 0

    # Por cartão: a fatia do total e o que falta comprovar, numa consulta só.
    sem_foto = dict(gastos.filter(Q(foto='') | Q(foto__isnull=True)).values('cartao_id')
                    .annotate(n=Count('id')).values_list('cartao_id', 'n'))
    for cartao in cartoes:
        cartao.fatia = round((cartao.total_gasto or 0) * 100 / total) if total else 0
        cartao.sem_comprovante = sem_foto.get(cartao.id, 0)

    hoje = timezone.localdate()
    context = {
        'cartoes': cartoes,
        'cartoes_ativos': sum(1 for c in cartoes if c.ativo),
        'atalhos': [
            ('Este mês', hoje.replace(day=1), hoje),
            ('Mês passado', (hoje.replace(day=1) - timedelta(days=1)).replace(day=1),
             hoje.replace(day=1) - timedelta(days=1)),
            ('90 dias', hoje - timedelta(days=90), hoje),
            ('Este ano', hoje.replace(month=1, day=1), hoje),
        ],
        'tem_fatura_lida': bool(request.session.get('cartoes_fatura_geral')),
        # `pode_gerir` abre os botões de gestão; `is_superadmin` fica só para o
        # que é dele mesmo — dizer quem mais cuida dos cartões.
        'pode_gerir': pode_gerir_cartoes(request.user),
        'is_superadmin': is_superadmin(request.user),
        'total_geral': total,
        'quantidade_gastos': quantidade,
        'ticket_medio': (total / quantidade) if quantidade else Decimal('0'),
        'sem_comprovante': gastos.filter(Q(foto='') | Q(foto__isnull=True)).count(),
        'por_categoria': por_categoria,
        'ultimos': list(gastos.select_related('cartao', 'criado_por')
                        .order_by('-data_gasto', '-created_at')[:8]),
        'inicio': inicio, 'fim': fim,
        'responsaveis': User.objects.filter(cartoes__isnull=False).distinct()
                                    .order_by('first_name', 'last_name'),
        'bandeiras': Cartao.BANDEIRA_CHOICES,
        'filtro': {'responsavel': responsavel_id, 'bandeira': bandeira,
                   'situacao': situacao, 'q': busca},
    }
    return render(request, 'cartoes/dashboard.html', context)


@login_required
def acessos(request):
    """Quem cuida dos cartões — a lista que o SUPERADMIN mantém.

    Adicionar alguém aqui é dar a mesma mão que o SUPERADMIN tem no módulo:
    ver todos os cartões, criar, lançar gasto e conciliar fatura. Por isso a
    própria lista continua sendo só dele.
    """
    if not pode_administrar_acessos(request.user):
        messages.error(request, 'Só o SUPERADMIN define quem cuida dos cartões.')
        return redirect('cartoes:dashboard')

    if request.method == 'POST':
        escolhido = User.objects.filter(
            id=(request.POST.get('user') or '0') if (request.POST.get('user') or '').isdigit() else 0,
            is_active=True).first()
        if not escolhido:
            messages.error(request, 'Escolha a pessoa que vai cuidar dos cartões.')
            return redirect('cartoes:acessos')
        if is_superadmin(escolhido):
            messages.info(request, f'{escolhido.get_full_name() or escolhido.email} já é '
                                   f'SUPERADMIN e cuida dos cartões.')
            return redirect('cartoes:acessos')
        acesso, criado = AcessoCartoes.objects.get_or_create(
            user=escolhido,
            defaults={'liberado_por': request.user,
                      'observacao': (request.POST.get('observacao') or '').strip()[:200]})
        if criado:
            _notify_acesso(escolhido, request.user)
            messages.success(request, f'{escolhido.get_full_name() or escolhido.email} agora '
                                      f'cuida dos cartões.')
        else:
            messages.info(request, 'Esta pessoa já estava na lista.')
        return redirect('cartoes:acessos')

    # A tabela é nova: no servidor que ainda não rodou o migrate, a tela avisa
    # em vez de estourar 500.
    try:
        liberados = list(AcessoCartoes.objects.select_related('user', 'user__sector', 'liberado_por')
                         .order_by('user__first_name', 'user__last_name'))
        sem_tabela = False
    except DatabaseError:
        liberados, sem_tabela = [], True
    ja_liberados = {a.user_id for a in liberados}
    candidatos = (User.objects.filter(is_active=True)
                  .exclude(id__in=ja_liberados)
                  .select_related('sector')
                  .order_by('sector__name', 'first_name', 'last_name'))
    return render(request, 'cartoes/acessos.html', {
        'liberados': liberados,
        'sem_tabela': sem_tabela,
        'candidatos': [] if sem_tabela else candidatos,
        'is_superadmin': True,
        'pode_gerir': True,
    })


@login_required
@require_POST
def acesso_remover(request, pk):
    """Tira alguém da lista de quem cuida dos cartões."""
    if not pode_administrar_acessos(request.user):
        messages.error(request, 'Só o SUPERADMIN define quem cuida dos cartões.')
        return redirect('cartoes:dashboard')
    acesso = get_object_or_404(AcessoCartoes.objects.select_related('user'), pk=pk)
    nome = acesso.user.get_full_name() or acesso.user.email
    acesso.delete()
    messages.success(request, f'{nome} não cuida mais dos cartões.')
    return redirect('cartoes:acessos')


def _notify_acesso(pessoa, quem_liberou):
    """Avisa quem ganhou a chave do módulo — sem derrubar a tela se falhar.

    Mesmo caminho do resto do portal (`NotificationMixin`), para o aviso cair
    no sino junto com os outros.
    """
    try:
        from core.models import NotificationMixin
        NotificationMixin.create_notifications_for_users(
            users=[pessoa],
            title='Você agora cuida dos cartões',
            message=(f'{quem_liberou.get_full_name() or quem_liberou.email} liberou seu acesso '
                     f'aos cartões corporativos: você pode criar cartões, lançar gastos e '
                     f'conciliar faturas.'),
            notification_type='SYSTEM', related_url='/cartoes/',
        )
    except Exception:                                       # noqa: BLE001
        logger.warning('Não deu para avisar %s sobre o acesso aos cartões', pessoa, exc_info=True)


@login_required
def cartao_create(request):
    if not pode_gerir_cartoes(request.user):
        messages.error(request, 'Só quem cuida dos cartões pode criar um.')
        return redirect('cartoes:dashboard')

    if request.method == 'POST':
        apelido = request.POST.get('apelido', '').strip()
        first4 = request.POST.get('first4', '').strip()
        last4 = request.POST.get('last4', '').strip()
        responsavel_id = request.POST.get('responsavel')
        bandeira = request.POST.get('bandeira', '').strip()
        validade_mes = request.POST.get('validade_mes')
        validade_ano = request.POST.get('validade_ano')

        errors = []
        if not (first4.isdigit() and len(first4) == 4):
            errors.append('Os 4 primeiros dígitos devem ser exatamente 4 números.')
        if not (last4.isdigit() and len(last4) == 4):
            errors.append('Os 4 últimos dígitos devem ser exatamente 4 números.')
        responsavel = User.objects.filter(id=responsavel_id, is_active=True).first() if responsavel_id else None
        if not responsavel:
            errors.append('Selecione o usuário responsável.')
        if bandeira not in dict(Cartao.BANDEIRA_CHOICES):
            errors.append('Selecione a bandeira do cartão.')
        try:
            vm, va = int(validade_mes), int(validade_ano)
            if not (1 <= vm <= 12):
                errors.append('Mês de validade deve ser entre 1 e 12.')
            if va < 2000:
                errors.append('Ano de validade inválido.')
        except (TypeError, ValueError):
            errors.append('Informe mês e ano de validade.')
            vm = va = None

        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            cartao = Cartao.objects.create(
                apelido=apelido, first4=first4, last4=last4, responsavel=responsavel,
                bandeira=bandeira, validade_mes=vm, validade_ano=va, created_by=request.user,
            )
            CartaoHistorico.objects.create(cartao=cartao, evento=CartaoHistorico.CRIADO,
                                           responsavel_novo=responsavel, por=request.user)
            messages.success(request, 'Cartão criado com sucesso.')
            return redirect('cartoes:dashboard')

    context = {
        'users': User.objects.filter(is_active=True).order_by('first_name', 'last_name'),
        'bandeiras': Cartao.BANDEIRA_CHOICES,
        'form': request.POST if request.method == 'POST' else {},
        'ano_atual': timezone.localdate().year,
    }
    return render(request, 'cartoes/cartao_form.html', context)


@login_required
def cartao_extrato(request, pk):
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        messages.error(request, 'Você não tem acesso a este cartão.')
        return redirect('cartoes:dashboard')

    # Sem período na URL o extrato mostra tudo, como sempre mostrou; os atalhos
    # e o filtro recortam.
    todos = cartao.gastos.select_related('ticket', 'criado_por').prefetch_related('comprovantes', 'resgates')
    inicio = parse_date(request.GET.get('de') or '')
    fim = parse_date(request.GET.get('ate') or '')
    if inicio and fim and inicio > fim:
        inicio, fim = fim, inicio
    qs = todos
    if inicio:
        qs = qs.filter(data_gasto__gte=inicio)
    if fim:
        qs = qs.filter(data_gasto__lte=fim)
    # Extrato na ordem em que os gastos foram lançados, o mais recente primeiro (10/11/2026).
    gastos = list(qs.order_by('-created_at', '-id'))
    total = sum((g.valor for g in gastos), Decimal('0'))

    categorias = {}
    meses = {}
    for g in gastos:
        chave = g.categoria_gasto or 'Sem categoria'
        categorias[chave] = categorias.get(chave, Decimal('0')) + g.valor
        mes = g.data_gasto.replace(day=1)
        meses[mes] = meses.get(mes, Decimal('0')) + g.valor
    por_categoria = [{'categoria': c, 'total': v, 'fatia': round(v * 100 / total) if total else 0}
                     for c, v in sorted(categorias.items(), key=lambda kv: -kv[1])]
    maior_mes = max(meses.values(), default=Decimal('0'))
    por_mes = [{'mes': m, 'total': v, 'altura': round(v * 100 / maior_mes) if maior_mes else 0}
               for m, v in sorted(meses.items())][-8:]

    hoje = timezone.localdate()
    context = {
        'cartao': cartao,
        'gastos': gastos,
        'total': total,
        'quantidade': len(gastos),
        'ticket_medio': (total / len(gastos)) if gastos else Decimal('0'),
        # Comprovante é a foto antiga ou qualquer anexo novo (o mesmo critério do filtro da tabela).
        'sem_comprovante': sum(1 for g in gastos if not (g.foto or g.comprovantes.all())),
        'sem_chamado': sum(1 for g in gastos if not g.ticket_id),
        'por_categoria': por_categoria,
        'por_mes': por_mes,
        'categorias': sorted(categorias),
        'inicio': inicio, 'fim': fim,
        'atalhos': [
            ('Este mês', hoje.replace(day=1), hoje),
            ('Mês passado', (hoje.replace(day=1) - timedelta(days=1)).replace(day=1),
             hoje.replace(day=1) - timedelta(days=1)),
            ('90 dias', hoje - timedelta(days=90), hoje),
            ('Este ano', hoje.replace(month=1, day=1), hoje),
        ],
        'ultima_conciliacao': bool(_fatura_da_sessao(request, cartao)),
        'pode_gerir': pode_gerir_cartoes(request.user),
        'is_superadmin': is_superadmin(request.user),
        'historico': list(cartao.historico.select_related('responsavel_anterior', 'responsavel_novo', 'por')),
        'usuarios': (User.objects.filter(is_active=True).exclude(pk=cartao.responsavel_id)
                     .order_by('first_name', 'last_name').only('id', 'first_name', 'last_name', 'email')
                     if pode_gerir_cartoes(request.user) else []),
    }
    return render(request, 'cartoes/extrato.html', context)


def _so_quem_gere(request, cartao_pk):
    """(cartão, None) ou (None, redirect) — inativar e trocar o responsável são de quem gere o módulo."""
    cartao = get_object_or_404(Cartao, pk=cartao_pk)
    if not pode_gerir_cartoes(request.user):
        messages.error(request, 'Só quem cuida dos cartões pode fazer isso.')
        return None, redirect('cartoes:extrato', pk=cartao.pk)
    return cartao, None


@login_required
@require_POST
def cartao_ativo(request, pk):
    """Inativa ou reativa o cartão (10/12/2026). Inativo some da escolha do WhatsApp; os gastos ficam."""
    cartao, volta = _so_quem_gere(request, pk)
    if volta:
        return volta
    ativar = request.POST.get('ativo') == '1'
    if cartao.ativo == ativar:
        return redirect('cartoes:extrato', pk=cartao.pk)
    cartao.ativo = ativar
    cartao.save(update_fields=['ativo', 'updated_at'])
    CartaoHistorico.objects.create(
        cartao=cartao, evento=CartaoHistorico.REATIVADO if ativar else CartaoHistorico.INATIVADO,
        responsavel_anterior=cartao.responsavel, motivo=(request.POST.get('motivo') or '').strip()[:300],
        por=request.user)
    if ativar:
        messages.success(request, 'Cartão reativado: volta a aparecer para o responsável escolher no WhatsApp.')
    else:
        messages.success(request, 'Cartão inativado: não aparece mais na escolha do WhatsApp. Os gastos continuam no extrato.')
    return redirect('cartoes:extrato', pk=cartao.pk)


@login_required
@require_POST
def cartao_responsavel(request, pk):
    """Troca o responsável pelo cartão (10/12/2026). Os gastos continuam no cartão; o histórico guarda quem
    respondia por ele antes e quando mudou."""
    cartao, volta = _so_quem_gere(request, pk)
    if volta:
        return volta
    novo = User.objects.filter(pk=request.POST.get('responsavel') or 0, is_active=True).first()
    if not novo:
        messages.error(request, 'Escolha o novo responsável.')
        return redirect('cartoes:extrato', pk=cartao.pk)
    if novo.pk == cartao.responsavel_id:
        messages.info(request, 'Essa pessoa já é a responsável pelo cartão.')
        return redirect('cartoes:extrato', pk=cartao.pk)
    anterior = cartao.responsavel
    cartao.responsavel = novo
    cartao.save(update_fields=['responsavel', 'updated_at'])
    CartaoHistorico.objects.create(
        cartao=cartao, evento=CartaoHistorico.RESPONSAVEL, responsavel_anterior=anterior, responsavel_novo=novo,
        motivo=(request.POST.get('motivo') or '').strip()[:300], por=request.user)
    messages.success(request, f'Responsável trocado: agora é {novo.get_full_name() or novo.email}. '
                              'Os gastos lançados antes continuam no cartão.')
    return redirect('cartoes:extrato', pk=cartao.pk)


@login_required
def extrato_exportar(request, pk):
    """Extrato do cartão em Excel, no período escolhido."""
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        messages.error(request, 'Você não tem acesso a este cartão.')
        return redirect('cartoes:dashboard')

    inicio, fim = _periodo_do_request(request, padrao_dias=365)
    gastos = (cartao.gastos.select_related('criado_por', 'ticket')
              .filter(data_gasto__gte=inicio, data_gasto__lte=fim)
              .order_by('data_gasto', 'id'))
    return extrato_excel(cartao, list(gastos), inicio, fim)


CAMPOS_DO_LANCAMENTO = ('last4', 'estabelecimento', 'parcela', 'categoria', 'cidade', 'detalhe')


def _serializar(lancamentos):
    return [dict({c: i.get(c, '') for c in CAMPOS_DO_LANCAMENTO},
                 data=i['data'].isoformat(), valor=str(i['valor']),
                 internacional=bool(i.get('internacional')), iof=bool(i.get('iof')))
            for i in lancamentos]


def _desserializar(itens):
    return [dict({c: i.get(c, '') for c in CAMPOS_DO_LANCAMENTO},
                 data=date.fromisoformat(i['data']), valor=Decimal(i['valor']),
                 internacional=bool(i.get('internacional')), iof=bool(i.get('iof')))
            for i in itens]


def _resumo_serializavel(cartoes):
    """O resumo da leitura por final, com Decimal virando texto (vai para a sessão)."""
    return {final: {k: (str(v) if isinstance(v, Decimal) else v) for k, v in dados.items()}
            for final, dados in cartoes.items()}


def _resumo_lido(cartoes):
    def dec(v):
        return Decimal(v) if isinstance(v, str) else v
    return {final: {k: dec(v) if k.startswith(('declarado', 'lido', 'diferenca')) else v
                    for k, v in dados.items()}
            for final, dados in cartoes.items()}


def _fatura_da_sessao(request, cartao):
    """Relatório guardado na sessão pela última conciliação deste cartão.

    A conciliação não grava nada: é uma conferência. Guardar na sessão evita
    pedir o PDF de novo só para exportar o mesmo relatório em Excel.
    """
    guardado = (request.session.get('cartoes_conciliacao') or {}).get(str(cartao.pk))
    if not guardado:
        return None
    try:
        referencia = date.fromisoformat(guardado['referencia'])
        lancamentos = _desserializar(guardado['lancamentos'])
        leitura = _resumo_lido(guardado.get('leitura') or {}).get(cartao.last4)
    except (KeyError, ValueError, TypeError, InvalidOperation):
        return None
    return referencia, lancamentos, leitura, guardado.get('arquivo', '')


def _guardar_fatura(request, cartao, referencia, lancamentos, leitura=None, arquivo=''):
    guardadas = request.session.get('cartoes_conciliacao') or {}
    guardadas[str(cartao.pk)] = {
        'referencia': referencia.isoformat(),
        'lancamentos': _serializar(lancamentos),
        'leitura': _resumo_serializavel({cartao.last4: leitura}) if leitura else {},
        'arquivo': arquivo,
    }
    request.session['cartoes_conciliacao'] = guardadas


def _fatura_geral_da_sessao(request):
    """A última fatura inteira lida na conciliação geral (todos os cartões)."""
    guardado = request.session.get('cartoes_fatura_geral')
    if not guardado:
        return None
    try:
        return {
            'referencia': date.fromisoformat(guardado['referencia']),
            'vencimento': date.fromisoformat(guardado['vencimento']) if guardado.get('vencimento') else None,
            'arquivo': guardado.get('arquivo', ''),
            'lancamentos': _desserializar(guardado['lancamentos']),
            'cartoes': _resumo_lido(guardado['cartoes']),
            'total_declarado': Decimal(guardado['total_declarado']) if guardado.get('total_declarado') else None,
            'total_lido': Decimal(guardado['total_lido']),
        }
    except (KeyError, ValueError, TypeError, InvalidOperation):
        return None


def _guardar_fatura_geral(request, leitura, arquivo):
    request.session['cartoes_fatura_geral'] = {
        'referencia': leitura['referencia'].isoformat(),
        'vencimento': leitura['vencimento'].isoformat() if leitura.get('vencimento') else '',
        'arquivo': arquivo,
        'lancamentos': _serializar(leitura['lancamentos']),
        'cartoes': _resumo_serializavel(leitura['cartoes']),
        'total_declarado': str(leitura['total_declarado']) if leitura.get('total_declarado') is not None else '',
        'total_lido': str(leitura['total_lido']),
    }


def _gastos_do_periodo(cartao, lancamentos):
    """Gastos do portal para conciliar estes lançamentos.

    Os do período da fatura e, para cada parcela de compra antiga (02/xx em
    diante), os lançados perto da data da compra original — a fatura repete
    essa data, e a compra foi lançada no portal naquele mês.
    """
    inicio, fim = janela_do_portal(lancamentos)
    if inicio is None:
        return []
    filtro = Q(data_gasto__gte=inicio, data_gasto__lte=fim)
    folga = timedelta(days=TOLERANCIA_DIAS)
    for dia in sorted({i['data'] for i in lancamentos if compra_antiga(i)}):
        filtro |= Q(data_gasto__gte=dia - folga, data_gasto__lte=dia + folga)
    return list(cartao.gastos.select_related('criado_por', 'ticket')
                .filter(filtro).order_by('data_gasto', 'id'))


def _conciliar_cartao(cartao, lancamentos):
    return conciliar(lancamentos, _gastos_do_periodo(cartao, lancamentos), janela_do_portal(lancamentos))


def _ler_pdf_enviado(request, destino_erro):
    """Lê o PDF do formulário. Devolve (leitura, None) ou (None, redirect)."""
    arquivo = request.FILES.get('fatura')
    if not arquivo:
        messages.error(request, 'Escolha o PDF da fatura.')
        return None, redirect(*destino_erro)
    # Sem mês informado, vale o vencimento impresso na própria fatura.
    referencia = parse_date(request.POST.get('referencia') or '')
    try:
        leitura = ler_fatura(arquivo, referencia=referencia.replace(day=1) if referencia else None)
    except Exception as exc:
        logger.warning('Falha lendo a fatura: %s', exc)
        messages.error(request, f'Não consegui ler esta fatura: {exc}')
        return None, redirect(*destino_erro)
    if not leitura['lancamentos']:
        messages.error(request, 'Não encontrei lançamentos neste PDF. É a fatura do cartão (Itaú)?')
        return None, redirect(*destino_erro)
    leitura['arquivo'] = arquivo.name
    return leitura, None


def _cartoes_por_final(user, finais, todos=False):
    """{final: [cartões visíveis com esse final]} — ativos primeiro. ``todos``: todos os cartões (Financeiro)."""
    mapa = {}
    base = Cartao.objects.select_related('responsavel') if todos else cartoes_do_usuario(user)
    for cartao in (base.filter(last4__in=finais)
                   .order_by('-ativo', 'apelido')):
        mapa.setdefault(cartao.last4, []).append(cartao)
    return mapa


def _outros_cartoes_da_fatura(user, leitura_cartoes, final_atual):
    """Os outros finais da mesma fatura, com o cartão do portal quando houver."""
    mapa = _cartoes_por_final(user, list(leitura_cartoes))
    return [{'final': final, 'nome': dados.get('nome', ''), 'total': dados.get('lido'),
             'cartao': (mapa.get(final) or [None])[0]}
            for final, dados in sorted(leitura_cartoes.items()) if final != final_atual]


@login_required
def fatura_conciliar(request, pk):
    """Concilia um cartão — mesmo que a fatura traga vários: vale o final dele."""
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        messages.error(request, 'Você não tem acesso a este cartão.')
        return redirect('cartoes:dashboard')

    contexto = {'cartao': cartao, 'pode_gerir': pode_gerir_cartoes(request.user),
                'is_superadmin': is_superadmin(request.user),
                'hoje': timezone.localdate()}

    leitura_cartoes, referencia, arquivo, do_cartao = None, None, '', None
    if request.method == 'POST':
        leitura, erro = _ler_pdf_enviado(request, ('cartoes:fatura_conciliar', cartao.pk))
        if erro:
            return erro
        leitura_cartoes, referencia, arquivo = leitura['cartoes'], leitura['referencia'], leitura['arquivo']
        do_cartao = [i for i in leitura['lancamentos'] if i['last4'] == cartao.last4]
        # A fatura inteira também fica guardada: dá para abrir os outros cartões
        # dela sem subir o PDF de novo.
        if pode_gerir_cartoes(request.user):
            _guardar_fatura_geral(request, leitura, arquivo)
    elif request.GET.get('geral'):
        # Vindo da conciliação geral: a fatura já foi lida.
        geral = _fatura_geral_da_sessao(request)
        if geral:
            leitura_cartoes, referencia, arquivo = geral['cartoes'], geral['referencia'], geral['arquivo']
            do_cartao = [i for i in geral['lancamentos'] if i['last4'] == cartao.last4]
    else:
        guardado = _fatura_da_sessao(request, cartao)
        if guardado and request.GET.get('ultima'):
            referencia, do_cartao, leitura_um, arquivo = guardado
            leitura_cartoes = {cartao.last4: leitura_um} if leitura_um else {}

    if do_cartao is not None:
        if not do_cartao:
            messages.warning(
                request,
                f'A fatura não tem lançamentos do final {cartao.last4}. '
                f"Cartões encontrados no arquivo: {', '.join(sorted(leitura_cartoes or {})) or 'nenhum'}.")
            return redirect('cartoes:fatura_conciliar', pk=cartao.pk)

        conferencia = (leitura_cartoes or {}).get(cartao.last4)
        _guardar_fatura(request, cartao, referencia, do_cartao, conferencia, arquivo)
        relatorio = _conciliar_cartao(cartao, do_cartao)
        inicio, fim = janela_do_portal(do_cartao)
        contexto.update({
            'relatorio': relatorio,
            'referencia': referencia,
            'conferencia': conferencia,
            'arquivo': arquivo,
            'janela': (inicio, fim),
            'internacionais': sum(1 for i in do_cartao if i.get('internacional')),
            'outros_cartoes': (_outros_cartoes_da_fatura(request.user, leitura_cartoes, cartao.last4)
                               if leitura_cartoes and len(leitura_cartoes) > 1 else []),
            'contagem': {s: sum(1 for l in relatorio['linhas'] if l['situacao'] == s)
                         for s in ('conferido', 'divergente', 'nao_lancado', 'sem_cobranca')},
        })
        if conferencia and not conferencia['confere']:
            messages.warning(
                request,
                'A soma dos lançamentos lidos não bateu com o total que a fatura '
                f"declara para o final {cartao.last4} (diferença de "
                f"R$ {conferencia['diferenca']}). Confira o relatório antes de usá-lo.")

    return render(request, 'cartoes/fatura_conciliar.html', contexto)


@login_required
def fatura_geral(request):
    """Conciliação geral: uma fatura com vários cartões, cada final no seu cartão."""
    if not pode_gerir_cartoes(request.user):
        messages.error(request, 'A conciliação geral é de quem gere os cartões.')
        return redirect('cartoes:dashboard')

    if request.method == 'POST':
        leitura, erro = _ler_pdf_enviado(request, ('cartoes:fatura_geral',))
        if erro:
            return erro
        _guardar_fatura_geral(request, leitura, leitura['arquivo'])
        if not leitura['confere_total'] and leitura.get('total_declarado') is not None:
            messages.warning(
                request,
                f"A leitura somou R$ {leitura['total_lido']}, mas a fatura declara "
                f"R$ {leitura['total_declarado']}. Confira os cartões marcados antes de usar o relatório.")
        return redirect('cartoes:fatura_geral')

    contexto = {'pode_gerir': True, 'is_superadmin': is_superadmin(request.user),
                'hoje': timezone.localdate()}
    geral = _fatura_geral_da_sessao(request)
    if geral:
        contexto.update(_conciliacao_geral(request.user, geral))
    return render(request, 'cartoes/fatura_geral.html', contexto)


def _conciliacao_geral(user, geral, todos=False):
    """Concilia cada final da fatura com o cartão do portal que tem esse final.

    ``todos`` (14/12/2026): /financeiro/cartoes/credito/ concilia qualquer cartão, não só os de quem gere /cartoes/."""
    finais = sorted(geral['cartoes'])
    mapa = _cartoes_por_final(user, finais, todos=todos)
    linhas, total_portal, total_conferido = [], Decimal('0'), Decimal('0')
    for final in finais:
        leitura = geral['cartoes'][final]
        lancamentos = [i for i in geral['lancamentos'] if i['last4'] == final]
        candidatos = mapa.get(final, [])
        cartao = candidatos[0] if candidatos else None
        relatorio = _conciliar_cartao(cartao, lancamentos) if cartao else None
        if relatorio:
            total_portal += relatorio['total_extrato']
            total_conferido += relatorio['total_conferido']
        linhas.append({
            'final': final, 'leitura': leitura, 'cartao': cartao,
            'ambiguo': len(candidatos) > 1, 'candidatos': candidatos,
            'relatorio': relatorio, 'lancamentos': lancamentos,
        })
    # Cartões do portal ativos que não aparecem nesta fatura (outro banco, outra conta).
    base = Cartao.objects.select_related('responsavel') if todos else cartoes_do_usuario(user)
    fora = list(base.filter(ativo=True).exclude(last4__in=finais)
                .order_by('apelido', 'last4'))
    total = geral['total_lido']
    return {
        'geral': geral,
        'linhas_geral': linhas,
        'cadastrados': [l for l in linhas if l['cartao']],
        'nao_cadastrados': [l for l in linhas if not l['cartao']],
        'fora_da_fatura': fora,
        'total_portal': total_portal,
        'total_conferido': total_conferido,
        'percentual_conciliado': round(float(total_conferido * 100 / total), 1) if total else 0,
        'total_nao_cadastrados': sum((l['leitura']['lido'] for l in linhas if not l['cartao']), Decimal('0')),
    }


@login_required
@require_POST
def fatura_limpar(request):
    """Limpa a conciliação guardada: a fatura inteira ou, com ``cartao``, só a de um cartão.

    A leitura vive na sessão (a conciliação não grava nada no banco); limpar
    tira da tela o resultado de uma fatura que não vale mais — e da
    exportação, que sai dele.
    """
    if not is_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN limpa a conciliação.')
        return redirect('cartoes:dashboard')

    cartao_id = (request.POST.get('cartao') or '').strip()
    guardadas = request.session.get('cartoes_conciliacao') or {}
    if cartao_id.isdigit():
        guardadas.pop(cartao_id, None)
        request.session['cartoes_conciliacao'] = guardadas
        messages.success(request, 'Conciliação deste cartão limpa.')
        return redirect('cartoes:fatura_conciliar', pk=int(cartao_id))

    request.session.pop('cartoes_fatura_geral', None)
    request.session.pop('cartoes_conciliacao', None)
    messages.success(request, 'Conciliação da fatura limpa. Envie outra fatura para conciliar de novo.')
    return redirect('cartoes:fatura_geral')


@login_required
def fatura_geral_exportar(request):
    if not pode_gerir_cartoes(request.user):
        messages.error(request, 'A conciliação geral é de quem gere os cartões.')
        return redirect('cartoes:dashboard')
    geral = _fatura_geral_da_sessao(request)
    if not geral:
        messages.error(request, 'Envie a fatura primeiro para gerar o relatório.')
        return redirect('cartoes:fatura_geral')
    return conciliacao_geral_excel(_conciliacao_geral(request.user, geral))


@login_required
def fatura_exportar(request, pk):
    """Exporta em Excel a última conciliação feita para este cartão."""
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        messages.error(request, 'Você não tem acesso a este cartão.')
        return redirect('cartoes:dashboard')

    guardado = _fatura_da_sessao(request, cartao)
    if not guardado:
        messages.error(request, 'Envie a fatura primeiro para gerar o relatório.')
        return redirect('cartoes:fatura_conciliar', pk=cartao.pk)

    referencia, lancamentos, leitura, arquivo = guardado
    relatorio = _conciliar_cartao(cartao, lancamentos)
    return conciliacao_excel(cartao, relatorio, referencia, leitura=leitura, arquivo=arquivo,
                             janela=janela_do_portal(lancamentos))


@login_required
@require_POST
def gasto_analyze(request, pk):
    """AJAX: analisa foto/texto pela IA e devolve os campos extraídos (sem gravar)."""
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        return JsonResponse({'error': 'Acesso negado.'}, status=403)

    manual_text = request.POST.get('manual_text', '').strip()
    anexos = []
    # Vários comprovantes do mesmo gasto (nota + maquininha...): a IA lê todos juntos.
    for f in request.FILES.getlist('foto')[:MAX_COMPROVANTES]:
        conteudo = f.read()
        mime = f.content_type or 'image/jpeg'
        # O navegador manda `application/pdf`, mas alguns clientes mandam
        # genérico: o conteúdo é quem decide (a IA lê PDF de outro jeito).
        if e_pdf(conteudo, mime):
            mime = 'application/pdf'
        anexos.append((conteudo, mime))

    mercadinho = request.POST.get('mercadinho') in ('on', '1', 'true') or fala_em_mercadinho(manual_text)
    data = analyze_expense(manual_text=manual_text, anexos=anexos, mercadinho=mercadinho)
    return JsonResponse(data)


# Categoria do gasto (24/11/2026): "deve ser um select para selecionar as que já existem ou
# criar uma nova". As existentes são as dos gastos já lançados; grafias do mesmo nome
# ("alimentação", "Alimentacao ", "ALIMENTAÇÃO") viram uma, com a grafia mais usada — e a
# categoria digitada que já existe com outra grafia é gravada com a de sempre.
def _chave_categoria(texto):
    import unicodedata
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).lower()
    return re.sub(r'[^0-9a-z]', '', texto)


def categorias_existentes():
    """As categorias dos gastos já lançados, uma de cada, em ordem alfabética: {chave: grafia}."""
    contagem = {}
    for nome, n in (Gasto.objects.exclude(categoria_gasto='').values_list('categoria_gasto')
                    .annotate(n=Count('id'))):
        nome = ' '.join(nome.split())
        if nome:
            contagem[nome] = contagem.get(nome, 0) + n
    por_chave = {}
    for nome, n in contagem.items():
        chave = _chave_categoria(nome)
        if chave:
            por_chave.setdefault(chave, []).append((n, not nome.isupper(), nome))
    return {chave: max(grafias)[2] for chave, grafias in por_chave.items()}


def padronizar_categoria(texto, existentes=None):
    """A categoria como vai para o banco: a grafia de sempre, se já existe; senão a digitada."""
    texto = ' '.join(str(texto or '').split())[:120]
    if not texto:
        return ''
    existentes = categorias_existentes() if existentes is None else existentes
    return existentes.get(_chave_categoria(texto), texto)


def _lista_de_categorias():
    return sorted(categorias_existentes().values(), key=_chave_categoria)


@login_required
def gasto_create(request, pk):
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        messages.error(request, 'Você não tem acesso a este cartão.')
        return redirect('cartoes:dashboard')

    if request.method == 'POST':
        estabelecimento = request.POST.get('estabelecimento', '').strip()
        documento_bruto = request.POST.get('documento_estabelecimento', '').strip()
        documento = documento_valido(documento_bruto)
        categoria_gasto = padronizar_categoria(request.POST.get('categoria_gasto', ''))
        descricao = request.POST.get('descricao', '').strip()
        data_raw = request.POST.get('data_gasto', '').strip()
        valor_dec = _parse_valor(request.POST.get('valor'))
        arquivos = request.FILES.getlist('foto')[:MAX_COMPROVANTES]
        foto = arquivos[0] if arquivos else None
        ia_dados_raw = request.POST.get('ia_dados', '')
        mercadinho = request.POST.get('mercadinho') == 'on' or fala_em_mercadinho(descricao)
        parcelas_raw = request.POST.get('parcelas', '').strip()
        parcelas = int(parcelas_raw) if parcelas_raw.isdigit() else 0
        try:
            itens = limpar_itens(json.loads(request.POST.get('itens_json') or '[]'))
        except (json.JSONDecodeError, TypeError):
            itens = []
        for item in itens:
            if mercadinho:
                item.setdefault('mercadinho', True)
            else:
                item.pop('mercadinho', None)

        errors = []
        if valor_dec is None or valor_dec <= 0:
            errors.append('Informe um valor válido para o gasto.')
        if not descricao and not estabelecimento:
            errors.append('Informe ao menos a descrição ou o estabelecimento do gasto.')
        if not 1 <= parcelas <= PARCELAS_MAX:
            errors.append(f'Escolha em quantas parcelas foi a compra (de 1x, à vista, até {PARCELAS_MAX}x).')
        if documento_bruto and not documento:
            errors.append(f'O CNPJ/CPF "{documento_bruto}" não é válido. Confira os números ou deixe em branco.')
        elif e_da_empresa(documento):
            errors.append(f'O CNPJ {documento} é da própria Rede Confiança (quem comprou). '
                          'Informe o CNPJ/CPF da loja onde a compra foi feita, ou deixe em branco.')

        # Mercadinho (14/12/2026): as compras (resgates) que este gasto atende — compradores, IDs e Confianças.
        resgates = []
        if mercadinho:
            try:
                resgates = regras_mercadinho.ler_resgates(request.POST.get('resgates_json'))
            except regras_mercadinho.ResgateInvalido as exc:
                errors.append(str(exc))

        data_gasto = parse_date(data_raw) if data_raw else None
        if not data_gasto:
            data_gasto = timezone.localdate()

        if errors:
            for e in errors:
                messages.error(request, e)
            context = {
                'cartao': cartao,
                'today': timezone.localdate().isoformat(),
                'form': request.POST,
                'parcelas_opcoes': range(1, PARCELAS_MAX + 1),
                'categorias': _lista_de_categorias(),
                **_contexto_mercadinho(request, resgates),
            }
            return render(request, 'cartoes/gasto_form.html', context)

        try:
            ia_dados = json.loads(ia_dados_raw) if ia_dados_raw else {}
            if not isinstance(ia_dados, dict):
                ia_dados = {}
        except (json.JSONDecodeError, TypeError):
            ia_dados = {}

        # Comprovante em PDF entra como a primeira página renderizada: o campo
        # é ImageField e é essa imagem que a tela do gasto mostra.
        comprovante = _comprovante_para_o_campo(foto)

        gasto = Gasto.objects.create(
            cartao=cartao, criado_por=request.user, valor=valor_dec,
            estabelecimento=estabelecimento, documento_estabelecimento=documento, data_gasto=data_gasto,
            categoria_gasto=categoria_gasto, descricao=descricao,
            foto=comprovante, origem=('FOTO' if comprovante else 'MANUAL'), ia_dados=ia_dados,
            mercadinho=mercadinho, itens=itens, parcelas=parcelas,
        )
        _guardar_comprovantes(gasto, arquivos)
        regras_mercadinho.guardar(gasto, resgates)

        ticket = abrir_chamado_do_gasto(cartao, gasto, request.user)
        if ticket:
            messages.success(request, 'Gasto lançado e chamado aberto com sucesso.')
        else:
            messages.warning(request, 'Gasto lançado, mas a categoria de chamados (99) não foi encontrada — chamado não aberto.')
        return redirect('cartoes:extrato', pk=cartao.pk)

    context = {
        'cartao': cartao,
        'today': timezone.localdate().isoformat(),
        'form': {},
        'parcelas_opcoes': range(1, PARCELAS_MAX + 1),
        'categorias': _lista_de_categorias(),
        **_contexto_mercadinho(request),
    }
    return render(request, 'cartoes/gasto_form.html', context)


def _contexto_mercadinho(request, resgates=None):
    config = ConfigMercadinho.atual()
    return {
        'taxas_mercadinho': {'fora': float(config.taxa_fora), 'rede': float(config.taxa_rede)},
        'resgates_escolhidos': regras_mercadinho.para_a_tela(
            [r for r, _ in resgates], {r.pk: rede for r, rede in resgates}) if resgates else [],
        'pode_mudar_taxas': is_superadmin(request.user),
    }


@login_required
def mercadinho_resgates(request):
    """JSON: as compras do Mercadinho para ligar ao gasto (por ID, comprador ou prêmio)."""
    if not can_access_cartoes(request.user):
        return JsonResponse({'error': 'Acesso negado.'}, status=403)
    achados = regras_mercadinho.buscar_resgates(request.GET.get('q'))
    return JsonResponse({'resgates': regras_mercadinho.para_a_tela(achados)})


@login_required
@require_POST
def mercadinho_taxas(request):
    """O SUPERADMIN muda quantas Confianças valem R$ 1,00. Vale para os próximos gastos."""
    if not is_superadmin(request.user):
        return JsonResponse({'error': 'Só o SUPERADMIN muda a conversão.'}, status=403)
    fora, rede = _parse_valor(request.POST.get('fora')), _parse_valor(request.POST.get('rede'))
    if not all(t is not None and Decimal('0.01') <= t <= Decimal('999') for t in (fora, rede)):
        return JsonResponse({'error': 'Informe as duas taxas com números maiores que zero.'}, status=400)
    config = ConfigMercadinho.atual()
    config.taxa_fora, config.taxa_rede, config.alterado_por = fora, rede, request.user
    config.save()
    return JsonResponse({'ok': True, 'fora': float(fora), 'rede': float(rede)})


def _linhas_de_itens(itens, maximo):
    linhas = []
    for item in itens[:maximo]:
        qtd = item.get('quantidade') or 1
        qtd_txt = f'{qtd:g}' if isinstance(qtd, (int, float)) else str(qtd)
        linhas.append(f'- {qtd_txt} × {item.get("produto")} — R$ {item.get("valor_unitario", 0):.2f} un. = '
                      f'R$ {item.get("valor_total", 0):.2f}')
    if len(itens) > maximo:
        linhas.append(f'… e mais {len(itens) - maximo} itens (ver no portal).')
    return linhas


def _itens_no_chamado(gasto, maximo=40):
    """Os itens da compra, um por linha, para o financeiro conferir no chamado. Compra misturada vai em duas listas:
    a do Mercadinho e a das outras coisas, cada uma com o seu valor."""
    itens = gasto.itens or []
    if not itens:
        return '\n'
    separado = gasto.separacao
    if not separado:
        return '\n'.join(['', '', f'Itens da compra ({len(itens)}):', *_linhas_de_itens(itens, maximo)]) + '\n'

    def reais(valor):
        return f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    dele, outros = separado['itens_mercadinho'], separado['itens_outros']
    return '\n'.join([
        '', '', f'Itens do Mercadinho ({len(dele)}): R$ {reais(separado["mercadinho"])}', *_linhas_de_itens(dele, maximo),
        '', f'Outros itens, fora do Mercadinho ({len(outros)}): R$ {reais(separado["outros"])}',
        *_linhas_de_itens(outros, maximo)]) + '\n'


def linha_do_documento(gasto):
    """O CNPJ/CPF no chamado; sem ele, diz se faltou no comprovante ou se a pessoa avisou que não há."""
    if gasto.documento_estabelecimento:
        return gasto.documento_estabelecimento
    if (gasto.ia_dados or {}).get('sem_documento'):
        return 'não informado por quem vendeu (avisado por quem lançou)'
    return 'não identificado no comprovante'


def nao_identificado(gasto):
    """O que o robô lançou sem ter lido (desde 21/12/2026 ele não pergunta): 'valor' e/ou 'parcelas'. Some quando
    alguém corrige no gasto."""
    marcado = (gasto.ia_dados or {}).get('nao_identificado') or []
    saida = []
    if 'valor' in marcado and not gasto.valor:
        saida.append('valor')
    if 'parcelas' in marcado and (gasto.parcelas or 1) == 1:
        saida.append('parcelas')
    return saida


def descricao_do_chamado(cartao, gasto):
    faltou = nao_identificado(gasto)
    responsavel_nome = cartao.responsavel.get_full_name() or cartao.responsavel.email
    apelido_txt = f' ({cartao.apelido})' if cartao.apelido else ''
    return (
        'Gasto no cartão de crédito\n'
        f'Cartão: {cartao.get_bandeira_display()} ••••{cartao.last4}{apelido_txt}\n'
        f'Responsável: {responsavel_nome}\n'
        + (f'Valor: R$ {gasto.valor}\n' if 'valor' not in faltou
           else 'Valor: não identificado no comprovante (conferir e corrigir no gasto)\n')
        + (f'Parcelas: {gasto.parcelas_texto}\n' if 'parcelas' not in faltou
           else 'Parcelas: não identificadas no comprovante (lançado à vista; conferir)\n')
        + f'Estabelecimento: {gasto.estabelecimento or "—"}\n'
        f'CNPJ/CPF do estabelecimento: {linha_do_documento(gasto)}\n'
        f'Data: {gasto.data_gasto.strftime("%d/%m/%Y")}\n'
        f'Categoria: {gasto.categoria_gasto or "—"}\n'
        + ('Destino: Mercadinho de C$\n' + regras_mercadinho.texto_do_chamado(gasto) if gasto.mercadinho else '')
        + f'Descrição: {gasto.descricao or "—"}'
        + _itens_no_chamado(gasto)
        + f'- Aberto por Robo de Cartões'
    )


@login_required
@require_POST
def gasto_itens(request, gasto_id):
    """Marca, num gasto já lançado, quais itens não são do Mercadinho (``fora`` = posições, "0,2"). O chamado
    acompanha, a não ser que alguém já tenha editado o texto dele."""
    with transaction.atomic():
        gasto = get_object_or_404(Gasto.objects.select_for_update(of=('self',)).select_related('cartao', 'cartao__responsavel'),
                                  pk=gasto_id)
        if not can_manage_cartao(request.user, gasto.cartao):
            return JsonResponse({'error': 'Acesso negado.'}, status=403)
        if not (gasto.mercadinho and gasto.itens):
            return JsonResponse({'error': 'Este gasto não tem itens do Mercadinho para separar.'}, status=400)
        antes = descricao_do_chamado(gasto.cartao, gasto)
        fora = {int(n) for n in re.findall(r'\d{1,4}', request.POST.get('fora') or '')}
        gasto.itens = [{**item, 'mercadinho': i not in fora} for i, item in enumerate(gasto.itens)]
        gasto.save(update_fields=['itens'])
        if gasto.ticket_id and gasto.ticket.description.strip() == antes.strip():
            gasto.ticket.description = descricao_do_chamado(gasto.cartao, gasto)
            gasto.ticket.save(update_fields=['description'])
    separado = gasto.separacao
    return JsonResponse({'ok': True, 'mercadinho': float(gasto.valor_mercadinho),
                         'outros': float(separado['outros']) if separado else 0})


def abrir_chamado_do_gasto(cartao, gasto, ator_user):
    """Abre um chamado na categoria 99 (Compras no Cartão de Crédito → Financeiro)
    com a descrição padronizada e anexa a foto do comprovante. Vincula ao Gasto.

    Sem dependência de request/messages: serve tanto a tela quanto o endpoint.
    ``ator_user`` é quem consta como autor do chamado. Devolve o Ticket criado
    (ou None se a categoria 99 não existir)."""
    try:
        cat = Category.objects.get(id=CARTAO_CATEGORY_ID)
    except Category.DoesNotExist:
        return None

    descricao = descricao_do_chamado(cartao, gasto)
    valor_titulo = 'valor não identificado' if 'valor' in nao_identificado(gasto) else f'R${gasto.valor}'
    title = (f'COMPRA{" (Mercadinho C$)" if gasto.mercadinho else ""}: {gasto.descricao} — {valor_titulo}'
             + (f' em {gasto.parcelas}x' if (gasto.parcelas or 1) > 1 else ''))

    ticket = Ticket.objects.create(
        title=title[:200],
        description=descricao,
        sector=cat.sector,            # setor derivado da categoria (Financeiro)
        category=cat,
        created_by=ator_user,
        priority='MEDIA',
    )

    comprovantes = list(gasto.comprovantes.all())
    for comprovante in comprovantes:
        # Todos os comprovantes vão para o chamado, como vieram (imagem ou PDF).
        try:
            comprovante.arquivo.open('rb')
            content = comprovante.arquivo.read()
            comprovante.arquivo.close()
            nome = comprovante.nome_original or os.path.basename(comprovante.arquivo.name)
            TicketAttachment.objects.create(
                ticket=ticket, file=ContentFile(content, name=os.path.basename(comprovante.arquivo.name)),
                original_filename=nome[:255], file_size=len(content),
                content_type=comprovante.content_type or 'application/octet-stream', uploaded_by=ator_user,
            )
        except Exception:
            pass  # anexo é best-effort; não bloqueia a abertura do chamado

    if gasto.foto and not comprovantes:
        try:
            gasto.foto.open('rb')
            content = gasto.foto.read()
            gasto.foto.close()
            base = os.path.basename(gasto.foto.name)
            ext = os.path.splitext(base)[1].lower()
            content_type = 'image/png' if ext == '.png' else ('image/webp' if ext == '.webp' else 'image/jpeg')
            TicketAttachment.objects.create(
                ticket=ticket,
                file=ContentFile(content, name=base),
                original_filename=base,
                file_size=len(content),
                content_type=content_type,
                uploaded_by=ator_user,
            )
        except Exception:
            pass  # anexo é best-effort; não bloqueia a abertura do chamado

    try:
        TicketLog.objects.create(
            ticket=ticket, user=ator_user, new_status='ABERTO',
            observation='Chamado criado (Cartões)',
        )
    except Exception:
        pass

    gasto.ticket = ticket
    gasto.save(update_fields=['ticket'])
    return ticket


# ---------------------------------------------------------------------------
# Endpoint programático: lançar gasto por API (foto_url + descrição + telefone)
# ---------------------------------------------------------------------------

def _only_digits(value):
    return re.sub(r'\D', '', value or '')


def _norm_br_phone(value):
    """Só dígitos, removendo o código do país (55) quando presente."""
    d = _only_digits(value)
    if len(d) >= 12 and d.startswith('55'):
        d = d[2:]
    return d


def _check_api_token(request):
    """Valida o token estático (Authorization: Bearer <token> ou X-API-Key)."""
    expected = getattr(settings, 'CARTOES_API_TOKEN', '') or ''
    if not expected:
        return False  # sem token configurado, o endpoint fica desligado
    provided = ''
    auth = request.headers.get('Authorization', '') or ''
    if auth.startswith('Bearer '):
        provided = auth[7:].strip()
    if not provided:
        provided = (request.headers.get('X-API-Key', '') or '').strip()
    return bool(provided) and hmac.compare_digest(provided, expected)


MAX_COMPROVANTES = 6


def _guardar_comprovantes(gasto, arquivos):
    """Guarda cada comprovante como veio (imagem ou PDF), na ordem em que foi escolhido."""
    for ordem, arquivo in enumerate(arquivos or [], start=1):
        try:
            arquivo.seek(0)
        except Exception:                                       # noqa: BLE001
            pass
        conteudo = arquivo.read()
        if not conteudo:
            continue
        nome = os.path.basename(getattr(arquivo, 'name', '') or f'comprovante-{ordem}')
        tipo = getattr(arquivo, 'content_type', '') or ''
        if e_pdf(conteudo, tipo):
            tipo = 'application/pdf'
        GastoComprovante.objects.create(
            gasto=gasto, arquivo=ContentFile(conteudo, name=nome), nome_original=nome[:255],
            content_type=tipo[:100], ordem=ordem)


def _comprovante_para_o_campo(arquivo):
    """O arquivo enviado, pronto para o ``ImageField`` do gasto.

    Imagem vai como está; PDF vira a primeira página em PNG (o campo não
    guarda PDF, e é essa imagem que aparece no extrato).
    """
    if not arquivo:
        return None
    nome = (getattr(arquivo, 'name', '') or '').lower()
    tipo = (getattr(arquivo, 'content_type', '') or '')
    if not (nome.endswith('.pdf') or tipo == 'application/pdf'):
        return arquivo
    try:
        arquivo.seek(0)
    except Exception:                                           # noqa: BLE001
        pass
    conteudo = arquivo.read()
    paginas = paginas_do_pdf(conteudo, limite=1)
    if not paginas:
        return None
    return ContentFile(paginas[0], name='comprovante.png')


def _baixar_comprovante(url, motivos=None, max_bytes=20 * 1024 * 1024, timeout=30, tentativas=2):
    """Baixa o comprovante de uma URL http/https. (bytes, mime) ou (None, None).

    Imagem **ou PDF**: o cliente manda os dois pelo WhatsApp, e o PDF era
    recusado aqui — chegava à IA como se fosse JPEG e nada era identificado.
    O tipo é confirmado pelo conteúdo, porque o `Content-Type` que vem do
    WhatsApp costuma ser genérico (`application/octet-stream`).

    ``motivos`` (lista opcional): recebe o porquê de não ter baixado. Antes a
    falha era muda — o gasto saía "manual", só com o texto da mensagem, e
    ninguém sabia que a foto tinha se perdido (chamado #8232, 11/11/2026).
    Rede instável é tentada de novo uma vez; foto grande vai até 20 MB.
    """
    def falhou(motivo):
        if motivos is not None:
            motivos.append(motivo)
        host = url.split('/')[2] if isinstance(url, str) and url.count('/') >= 2 else '?'
        logger.warning('Comprovante do cartão não baixado (%s): %s', host, motivo)
        return None, None

    if not url or not isinstance(url, str):
        return falhou('link vazio')
    if not (url.startswith('http://') or url.startswith('https://')):
        return falhou('link não é http/https')
    ultimo = ''
    for _ in range(max(1, tentativas)):
        try:
            req = Request(url, headers={'User-Agent': 'redeconfianca-cartoes/1.0'})
            with urlopen(req, timeout=timeout) as resp:
                ctype = (resp.headers.get('Content-Type') or '').split(';')[0].strip().lower()
                data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                return falhou(f'arquivo maior que {max_bytes // (1024 * 1024)} MB')
            if not data:
                return falhou('arquivo vazio')
            if data[:5] == b'%PDF-':
                return data, 'application/pdf'
            if ctype and not (ctype.startswith('image/') or ctype == 'application/pdf'):
                # Tipo genérico continua valendo: quem decide é o conteúdo, e a
                # IA descarta o que não for imagem legível.
                if ctype not in ('application/octet-stream', 'binary/octet-stream'):
                    return falhou(f'o link devolveu "{ctype}", não uma imagem/PDF')
                ctype = ''
            return data, (ctype or 'image/jpeg')
        except (URLError, ValueError, OSError) as exc:
            ultimo = str(getattr(exc, 'reason', '') or exc)[:200]
    return falhou(f'não deu para baixar: {ultimo or "erro de rede"}')


def _comprovante_em_base64(valor, motivos=None, max_bytes=20 * 1024 * 1024):
    """Comprovante mandado direto no corpo (base64 ou data URI) — o que a Evolution
    entrega quando o webhook está com "base64" ligado. (bytes, mime) ou (None, None)."""
    import base64
    import binascii

    texto = str(valor or '').strip()
    if not texto:
        return None, None
    mime = ''
    if texto.startswith('data:') and ',' in texto:
        cabeca, texto = texto.split(',', 1)
        mime = cabeca[5:].split(';')[0].strip().lower()
    try:
        data = base64.b64decode(re.sub(r'\s+', '', texto), validate=False)
    except (binascii.Error, ValueError):
        if motivos is not None:
            motivos.append('base64 inválido')
        return None, None
    if not data or len(data) > max_bytes:
        if motivos is not None:
            motivos.append('base64 vazio ou maior que 20 MB')
        return None, None
    if data[:5] == b'%PDF-':
        return data, 'application/pdf'
    if not mime.startswith('image/'):
        mime = 'image/png' if data[:8] == b'\x89PNG\r\n\x1a\n' else 'image/jpeg'
    return data, mime


MENSAGEM_ESCOLHA_ENVIADA = 'Mensagem enviada ao cliente'


def texto_escolha_do_cartao(cartoes):
    """A lista que o cliente recebe no WhatsApp para escolher o cartão."""
    linhas = [f'[ {n:02d} ] Final {c.last4} {c.get_bandeira_display()}'
              for n, c in enumerate(cartoes, start=1)]
    return 'Escolha o cartão:\n\n' + '\n'.join(linhas)


def _pedir_escolha_do_cartao(numero, cartoes):
    """Mais de um cartão: manda a lista pelo WhatsApp em vez de adivinhar qual é."""
    ok, detalhe = enviar_texto(numero, texto_escolha_do_cartao(cartoes))
    if not ok:
        logger.warning('Escolha de cartão não enviada ao cliente: %s', detalhe)
        return JsonResponse({
            'error': ('Usuário tem mais de um cartão e a mensagem para escolher não pôde ser enviada; '
                      'informe cartao_opcao ou cartao_last4.'),
            'detalhe': detalhe[:200],
        }, status=502)
    return JsonResponse({
        'success': True,
        'status': 200,
        'mensagem': MENSAGEM_ESCOLHA_ENVIADA,
        'aguardando_escolha': True,
        'cartoes': [{'opcao': f'{n:02d}', 'last4': c.last4, 'bandeira': c.get_bandeira_display()}
                    for n, c in enumerate(cartoes, start=1)],
    })


@csrf_exempt
@require_POST
def api_lancar_gasto(request):
    """Lança um gasto e abre o chamado automaticamente, via API.

    Auth: token estático no header. Corpo (JSON ou form):
      - telefone (ou numero): telefone do usuário responsável (obrigatório)
      - foto_url (ou foto): link do comprovante (opcional)
      - foto_base64: o comprovante no próprio corpo (base64 ou data URI), alternativa
        ao link; a Evolution manda assim com o webhook em base64
      - descricao: descrição da compra (opcional; obrigatório se não houver foto)
      - valor: valor do gasto (opcional; fallback se a IA não extrair)
      - parcelas: em quantas vezes (opcional; sem ele vale o que a IA ler, ou 1x)
      - cartao_last4: desempate quando o usuário tem mais de um cartão
      - cartao_opcao: o número escolhido na lista mandada ao cliente (ex.: "01")

    Faltando valor, parcelas ou CNPJ/CPF de quem vendeu, o robô NÃO pergunta mais (21/12/2026): lança com o
    que leu (valor zerado, à vista, sem documento) e o chamado diz o que não foi identificado; a resposta traz
    ``nao_identificado``. Texto solto sem comprovante e sem valor não lança nada (``ignorado: true``) e não
    recebe resposta. Lançamento pendente de antes (rascunho aberto): a resposta completa o que der e lança.

    Com mais de um cartão ativo e sem desempate, o gasto não é lançado: o cliente
    recebe no WhatsApp (Evolution API) a lista para escolher e a resposta é
    200 "Mensagem enviada ao cliente". A escolha volta nesta mesma API, com
    ``cartao_opcao`` (ou ``cartao_last4``).
    """
    if not _check_api_token(request):
        return JsonResponse({'error': 'Não autorizado.'}, status=401)

    if (request.content_type or '').startswith('application/json'):
        try:
            payload = json.loads(request.body or b'{}')
            if not isinstance(payload, dict):
                payload = {}
        except (json.JSONDecodeError, ValueError):
            return JsonResponse({'error': 'JSON inválido.'}, status=400)
    else:
        payload = request.POST

    telefone = (payload.get('telefone') or payload.get('numero') or '').strip()
    descricao = str(payload.get('descricao') or payload.get('texto') or payload.get('mensagem') or '').strip()
    foto_url = (payload.get('foto_url') or payload.get('foto') or '').strip()
    foto_base64 = payload.get('foto_base64') or payload.get('base64') or ''
    cartao_last4 = (payload.get('cartao_last4') or '').strip()
    cartao_opcao = str(payload.get('cartao_opcao') or payload.get('opcao') or '').strip()
    valor_payload = _parse_valor(payload.get('valor'))
    parcelas_payload = payload.get('parcelas')

    if not telefone:
        return JsonResponse({'error': 'Informe o telefone do usuário.'}, status=400)
    if not foto_url and not foto_base64 and not descricao:
        return JsonResponse({'error': 'Informe foto_url, foto_base64 ou descricao.'}, status=400)

    # Identifica o usuário pelo telefone (comparando só os dígitos).
    alvo = _norm_br_phone(telefone)
    match_id = None
    if len(alvo) >= 8:
        for uid, phone in User.objects.filter(is_active=True).exclude(phone='').values_list('id', 'phone'):
            if _norm_br_phone(phone) == alvo:
                match_id = uid
                break
    user = User.objects.filter(id=match_id).first() if match_id else None
    if not user:
        return JsonResponse({'error': 'Usuário não encontrado para este telefone.'}, status=404)

    # Lançamento pendente (faltava valor, parcelas ou CNPJ): mensagem só de texto
    # é a resposta ao que o robô perguntou. Comprovante novo é compra nova.
    rascunho, expirou = rascunho_da_pessoa(user)
    if not (foto_url or foto_base64 or cartao_opcao or cartao_last4):
        if rascunho:
            return _responder_rascunho(rascunho, descricao, payload, telefone)
        if expirou:
            return _avisar_cliente(telefone, TEXTO_EXPIRADO, rascunho_expirado=True)
        if e_cancelamento(descricao):
            return _avisar_cliente(telefone, TEXTO_NADA_PARA_CANCELAR)

    # Cartão do usuário (responsável). A ordem é a mesma da lista mandada ao
    # cliente: o "01" que ele responde é o primeiro desta lista.
    ativos = list(Cartao.objects.filter(responsavel=user, ativo=True).order_by('apelido', 'last4', 'id'))
    cartoes = [c for c in ativos if c.last4 == cartao_last4] if cartao_last4 else ativos
    if cartao_opcao and not cartao_last4 and len(ativos) > 1:
        numero_opcao = int(_only_digits(cartao_opcao) or 0)
        if not 1 <= numero_opcao <= len(ativos):
            return JsonResponse(
                {'error': f'Opção de cartão inválida: escolha de 01 a {len(ativos):02d}.'}, status=400)
        cartoes = [ativos[numero_opcao - 1]]
    if not cartoes:
        return JsonResponse({'error': 'Nenhum cartão ativo para este usuário.'}, status=400)
    if len(cartoes) > 1:
        # A lista vai sempre com todos os cartões ativos, na ordem acima.
        return _pedir_escolha_do_cartao(telefone, ativos)
    cartao = cartoes[0]

    # Baixa o comprovante (best-effort — não trava se falhar). Pode ser PDF.
    image_bytes, mime = None, 'image/jpeg'
    motivos_comprovante = []
    if foto_base64:
        image_bytes, dl_mime = _comprovante_em_base64(foto_base64, motivos_comprovante)
        if dl_mime:
            mime = dl_mime
    if image_bytes is None and foto_url:
        image_bytes, dl_mime = _baixar_comprovante(foto_url, motivos_comprovante)
        if dl_mime:
            mime = dl_mime
    # Veio comprovante (link ou base64) e não deu para ler: o chamado avisa, e não
    # parece um gasto "manual" de quem não mandou foto.
    comprovante_perdido = bool((foto_url or foto_base64) and image_bytes is None)
    motivo_comprovante = ((motivos_comprovante[-1] if motivos_comprovante else 'desconhecido')
                          if comprovante_perdido else '')

    # IA (degrada graciosamente; a chave pode estar indisponível). Ela insiste
    # sozinha enquanto faltar valor, categoria ou descrição.
    ia = analyze_expense(image_bytes=image_bytes, manual_text=descricao, mime=mime,
                         mercadinho=fala_em_mercadinho(descricao))
    ia_ok = not ia.get('error')
    # O que a pessoa escreveu junto também vale ("Parcelado em 3x", "R$ 150,90", o CNPJ).
    do_texto = ler_texto(descricao, resposta=False)

    # Valor: IA -> payload -> texto. Sem valor não há chamado (o robô pergunta).
    valor = _parse_valor(ia.get('valor')) if ia_ok else None
    if valor is None or valor <= 0:
        valor = valor_payload
    if valor is None or valor <= 0:
        valor = do_texto['valor']
    # Parcelas: payload -> o que a IA viu no comprovante -> texto. "Não aparece" não é à vista.
    parcelas = (parcelas_identificadas(parcelas_payload, PARCELAS_MAX)
                if parcelas_payload not in (None, '') else None)
    if parcelas is None and ia_ok:
        parcelas = _parcelas_da_ia(ia)
    if parcelas is None:
        parcelas = do_texto['parcelas']
    documento = ((documento_do_vendedor(ia.get('documento')) if ia_ok else '')
                 or documento_do_vendedor(payload.get('documento') or payload.get('cnpj'))
                 or do_texto['documento'] or '')

    estabelecimento = (ia.get('estabelecimento') if ia_ok else '') or ''
    categoria_gasto = padronizar_categoria((ia.get('categoria') if ia_ok else '') or '')
    data_ia = ia.get('data') if ia_ok else ''
    data_gasto = parse_date(data_ia) if data_ia else None
    if not data_gasto:
        data_gasto = timezone.localdate()

    descricao_final = descricao or ((ia.get('descricao') if ia_ok else '') or '')
    if comprovante_perdido:
        descricao_final = (descricao_final + '\n[Comprovante enviado, mas não recebido pelo portal: '
                           + motivo_comprovante + '. Mande a foto de novo ou anexe no chamado.]').strip()
        # Sem a foto, o "estabelecimento" que a IA tira do texto é palpite (no #8232 virou "Pádua",
        # a cidade da loja): fica em branco para ninguém tomar como dado do comprovante.
        estabelecimento = ''

    dados = {
        'valor': str(valor) if valor is not None and valor > 0 else '',
        'parcelas': parcelas,
        'documento': documento,
        'sem_documento': bool(not documento and do_texto['sem_documento']),
        'estabelecimento': estabelecimento,
        'categoria': categoria_gasto,
        'data': data_gasto.isoformat(),
        'descricao': descricao_final,
        'origem': 'FOTO' if image_bytes else 'MANUAL',
        'itens': limpar_itens(ia.get('itens')) if ia_ok else [],
        'ia': dict(ia if isinstance(ia, dict) else {},
                   **({'comprovante_perdido': motivo_comprovante} if comprovante_perdido else {})),
        'comprovante_perdido': motivo_comprovante,
    }

    # Comprovante novo é compra nova: o pendente anterior (incompleto) sai.
    descartado = None
    if rascunho:
        rascunho.status = 'CANCELADO'
        rascunho.dados = dict(rascunho.dados or {}, descartado='novo comprovante')
        rascunho.save(update_fields=['status', 'dados', 'atualizado_em'])
        descartado = rascunho.pk

    # 21/12/2026: o robô não pede mais o que falta ("Deve parar de vir mensagem pedindo informação que
    # esteja faltando"). Lança com o que leu e o chamado diz o que não foi identificado. Só o texto solto,
    # sem comprovante e sem valor ("oi"), não vira gasto — e também não recebe resposta.
    if not dados['valor'] and not (foto_url or foto_base64):
        return JsonResponse({'success': False, 'ignorado': True, 'ticket_id': None, 'rascunho_descartado': descartado,
                             'mensagem': 'Mensagem sem comprovante e sem valor: nada foi lançado.'})
    resposta, _gasto = _lancar_gasto(cartao, user, dados, image_bytes, mime)
    return resposta


def _parcelas_da_ia(ia):
    """As parcelas que a IA viu no comprovante; None quando não apareceram."""
    if 'parcelas_identificadas' in ia:
        return parcelas_lidas(ia.get('parcelas'), PARCELAS_MAX) if ia.get('parcelas_identificadas') else None
    return parcelas_identificadas(ia.get('parcelas'), PARCELAS_MAX)


def _avisar_cliente(numero, texto, status_erro=502, **extra):
    """Manda ``texto`` no WhatsApp e responde ao n8n como na escolha do cartão."""
    ok, detalhe = enviar_texto(numero, texto)
    if not ok:
        logger.warning('Mensagem do robô dos cartões não enviada: %s', detalhe)
        return JsonResponse(dict(extra, error='A mensagem para o cliente não pôde ser enviada.',
                                 detalhe=(detalhe or '')[:200], texto=texto, ticket_id=None), status=status_erro)
    return JsonResponse(dict(extra, success=True, status=200, mensagem=MENSAGEM_ESCOLHA_ENVIADA,
                             texto=texto, ticket_id=None))


def _responder_rascunho(rascunho, texto, payload, telefone):
    """A pessoa respondeu ao que faltava: completa o rascunho e, se fechou, lança."""
    if e_cancelamento(texto):
        rascunho.status = 'CANCELADO'
        rascunho.save(update_fields=['status', 'atualizado_em'])
        return _avisar_cliente(telefone, TEXTO_CANCELADO, cancelado=True, rascunho_id=rascunho.pk)

    dados = dict(rascunho.dados or {})
    falta = pendentes_de(dados)
    achou = ler_texto(texto, falta, resposta=True)
    # Se o n8n mandar os campos separados, também valem.
    if achou['valor'] is None:
        valor = _parse_valor(payload.get('valor'))
        achou['valor'] = valor if valor is not None and valor > 0 else None
    if achou['parcelas'] is None and payload.get('parcelas') not in (None, ''):
        achou['parcelas'] = parcelas_identificadas(payload.get('parcelas'), PARCELAS_MAX)
    if achou['documento'] is None:
        achou['documento'] = documento_do_vendedor(payload.get('documento') or payload.get('cnpj')) or None

    novos = {}
    for campo in falta:
        if achou[campo] is not None:
            dados[campo] = str(achou[campo]) if campo == 'valor' else achou[campo]
            novos[campo] = achou[campo]
    if achou['documento'] and dados.get('sem_documento'):
        # O documento apareceu depois do "sem CNPJ": vale ele.
        dados['documento'] = novos['documento'] = achou['documento']
        dados['sem_documento'] = False
    elif 'documento' in falta and not achou['documento'] and achou['sem_documento']:
        dados['sem_documento'] = novos['sem_documento'] = True
    erros = {c: m for c, m in achou['erros'].items() if c in falta and c not in novos}
    dados['respostas'] = (dados.get('respostas') or []) + [(texto or '')[:500]]
    rascunho.dados = dados

    # Lançamento pendente de antes de 21/12/2026: lança com o que tiver, sem pedir o resto.
    image_bytes, mime = None, rascunho.comprovante_tipo or 'image/jpeg'
    if rascunho.comprovante:
        try:
            rascunho.comprovante.open('rb')
            image_bytes = rascunho.comprovante.read()
            rascunho.comprovante.close()
        except Exception:                                       # noqa: BLE001
            logger.warning('Comprovante do rascunho %s não abriu', rascunho.pk)
    resposta, gasto = _lancar_gasto(rascunho.cartao, rascunho.user, dados, image_bytes, mime,
                                    rascunho_id=rascunho.pk)
    rascunho.status = 'CONCLUIDO'
    rascunho.gasto = gasto
    rascunho.save(update_fields=['status', 'gasto', 'dados', 'atualizado_em'])
    return resposta


def _lancar_gasto(cartao, user, dados, image_bytes, mime, rascunho_id=None):
    """Com valor, parcelas e CNPJ (ou o "sem CNPJ"): lança o gasto e abre o chamado. (JsonResponse, Gasto)."""
    foto_file = None
    if image_bytes:
        if e_pdf(image_bytes, mime):
            # `Gasto.foto` é ImageField: o PDF entra como a primeira página
            # renderizada, que é o que a tela do gasto mostra. O arquivo
            # original continua na origem (a URL que o cliente mandou).
            paginas = paginas_do_pdf(image_bytes, limite=1)
            if paginas:
                foto_file = ContentFile(paginas[0], name='comprovante.png')
        else:
            ext = '.png' if mime == 'image/png' else ('.webp' if mime == 'image/webp' else '.jpg')
            foto_file = ContentFile(image_bytes, name=f'comprovante{ext}')

    ia = dados.get('ia') or {}
    ia_ok = not ia.get('error')
    sem_documento = bool(dados.get('sem_documento') and not dados.get('documento'))
    if sem_documento:
        ia = dict(ia, sem_documento=True)
    # O que não veio (o robô não pergunta mais): valor zerado e parcelas à vista, marcados para o chamado
    # dizer que não foram identificados; o CNPJ já sai como "não identificado no comprovante".
    nao_identificado = [c for c in pendentes_de(dados) if c in ('valor', 'parcelas')]
    if nao_identificado:
        ia = dict(ia, nao_identificado=nao_identificado)
    valor = Decimal(str(dados['valor'])) if dados.get('valor') else Decimal('0')
    motivo_comprovante = dados.get('comprovante_perdido') or ''
    gasto = Gasto.objects.create(
        cartao=cartao, criado_por=user, valor=valor,
        estabelecimento=dados.get('estabelecimento') or '',
        data_gasto=parse_date(dados.get('data') or '') or timezone.localdate(),
        documento_estabelecimento=dados.get('documento') or '',
        categoria_gasto=dados.get('categoria') or '', descricao=dados.get('descricao') or '',
        foto=foto_file, origem=('FOTO' if image_bytes else dados.get('origem') or 'MANUAL'),
        ia_dados=ia, itens=dados.get('itens') or [],
        parcelas=parcelas_lidas(dados.get('parcelas'), PARCELAS_MAX),
        # A palavra pode vir na descrição ou numa resposta ao robô ("3x, é do mercadinho").
        mercadinho=fala_em_mercadinho(dados.get('descricao'), *(dados.get('respostas') or [])),
    )

    ticket = abrir_chamado_do_gasto(cartao, gasto, user)

    return JsonResponse({
        'success': True,
        'gasto_id': gasto.id,
        'ticket_id': ticket.id if ticket else None,
        'valor': str(valor),
        'usuario': user.get_full_name() or user.username,
        'cartao': f'••••{cartao.last4}',
        'ia_ok': ia_ok,
        'ia_tentativas': ia.get('tentativas'),
        'ia_faltou': ia.get('faltou') or [],
        'comprovante': ia.get('anexo') or ('imagem' if image_bytes else ''),
        'categoria': gasto.categoria_gasto,
        'mercadinho': gasto.mercadinho,
        'sem_documento': sem_documento,
        'aviso': None,
        'aviso_comprovante': ('O comprovante não foi recebido: ' + motivo_comprovante + '.') if motivo_comprovante else None,
        'rascunho_id': rascunho_id,
        'nao_identificado': nao_identificado + ([] if gasto.documento_estabelecimento or sem_documento else ['documento']),
    }), gasto
