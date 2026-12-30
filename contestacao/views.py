import io
import csv
import json
import logging
import unicodedata
import datetime
from urllib.parse import urlencode
from decimal import Decimal, InvalidOperation
import pandas as pd
import requests
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse, HttpResponse
from django.db import models, transaction
from django.db.models import Count, F, Min, Q, Sum
from django.core.paginator import Paginator
from django.utils import timezone
from django.utils.formats import date_format
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from .models import (ExclusionRecord, ExclusionSyncBatch, Contestation,
                     ContestationHistory, ContestationCartDraft,
                     ProrrogacaoContestacao, RespostaNaoContesta, TipoBase)
from . import equipe, extracao
from users.models import Sector, SystemConfig, User


logger = logging.getLogger(__name__)

HIERARCHY_RANK = {
    'PADRAO': 0,
    'ADMINISTRATIVO': 1,
    'SUPERVISOR': 2,
    'ADMIN': 3,
    'SUPERADMIN': 4,
}

QUALITY_ISLAND_SECTOR_ID = 8

DEFAULT_EXCEL_BASE_EXCLUSAO_URL = "https://1drv.ms/x/c/871ee1819c7e2faa/IQBryBteOg4sS4cBwU1tIgKoATfi6qmYB8eRrIaTpyP8Qhc?e=pye3Sj"
SYNC_VALIDITY_DAYS = 3
# Teto do envio em lote de contestação de valores. Não é limite de negócio: é
# para um POST com milhares de linhas não derrubar o worker no meio.
LOTE_VALORES_MAX = 300
SECTOR_PENDING_DEADLINE_DAYS = 1


def _can_manage_contestations(user):
    rank = HIERARCHY_RANK.get(user.hierarchy, 0)
    if rank >= HIERARCHY_RANK['ADMIN']:
        return True
    return _has_global_contestation_access(user)


def _has_global_contestation_access(user):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    try:
        config = SystemConfig.get_config()
        return config.contestacao_global_managers.filter(pk=user.pk).exists()
    except Exception:
        return False


def _to_int(valor):
    """Inteiro do POST, ou None. Campo vazio não pode virar exceção na tela."""
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _can_view_all_contestation_scope(user):
    rank = HIERARCHY_RANK.get(user.hierarchy, 0)
    return rank >= HIERARCHY_RANK['SUPERADMIN'] or _has_global_contestation_access(user)


def _can_assign_global_contestation_managers(user):
    rank = HIERARCHY_RANK.get(user.hierarchy, 0)
    if rank >= HIERARCHY_RANK['SUPERADMIN']:
        return True
    if not user or not user.is_authenticated:
        return False

    # Liberação adicional para o setor Ilha de Qualidade (ID 8).
    if user.sector_id == QUALITY_ISLAND_SECTOR_ID:
        return True
    return user.sectors.filter(pk=QUALITY_ISLAND_SECTOR_ID).exists()


def _can_create_contestations(user):
    return user.can_create_contestations()


def _can_access_contestation_module(user):
    """Abre /contestacao/. O CN (vendedor com venda na base do ciclo) entra
    também — para ver as próprias vendas e dar o de acordo nos Não do gerente
    (ver contestacao/equipe.py)."""
    if _acesso_ao_modulo_sem_cn(user):
        return True
    return equipe.e_cn(user)


def _acesso_so_como_cn(user):
    """Só entra porque é CN: vê apenas as próprias vendas (e dá o de acordo nos Não).

    ``e_cn`` primeiro: vem do cache, e para quase todo mundo é falso — assim o
    escopo não paga as consultas de permissão a cada chamada."""
    return equipe.e_cn(user) and not _acesso_ao_modulo_sem_cn(user)


def _acesso_ao_modulo_sem_cn(user):
    """A regra de acesso de antes do fluxo por equipe. A contestação de
    valores (BASE_PAGAMENTO) continua só com ela: o pedido não mexeu lá."""
    if not user or not user.is_authenticated:
        return False
    # Liberação individual: o menu já a respeitava, a view não — a pessoa via
    # o item e batia em "sem permissão" ao clicar. Fica antes do atalho do
    # PADRÃO, que devolve sem olhar o resto.
    from users.module_access import user_has_module
    if user_has_module(user, 'contestacao'):
        return True
    if user.hierarchy == 'PADRAO':
        return user.can_create_contestations()
    if _can_create_contestations(user):
        return True
    if user.hierarchy in ['ADMINISTRATIVO', 'ADMIN', 'SUPERADMIN']:
        return True
    if _has_global_contestation_access(user):
        return True
    if user.sector_id == QUALITY_ISLAND_SECTOR_ID:
        return True
    return user.sectors.filter(pk=QUALITY_ISLAND_SECTOR_ID).exists()


def _can_sync_exclusions(user):
    """Permite sincronização apenas para perfis administrativos (não-gerente padrão)."""
    if not _can_access_contestation_module(user):
        return False

    rank = HIERARCHY_RANK.get(user.hierarchy, 0)
    if rank <= HIERARCHY_RANK['PADRAO'] and not _has_global_contestation_access(user):
        return False

    return True


def _open_contestation_filter(since=None):
    base_filter = Q(status__in=['pending', 'accepted']) | Q(status='confirmed', payment_status='pending_payment')
    if since:
        return base_filter & Q(created_at__gte=since)
    return base_filter


def _sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(ch for ch in texto if not unicodedata.combining(ch))


def _normalize_sector_name(sector_name):
    """Remove 'LOJA' e normaliza o nome do setor para comparação com filial."""
    if not sector_name:
        return ''
    # Sem acento (02/12/2026): o setor "Loja Carapicuíba" não casava com a filial "CARAPICUIBA" da base.
    normalized = _sem_acento(sector_name).strip().upper()
    # Remove variações de "LOJA" do início
    for prefix in ['LOJA ', 'LOJA_', 'LOJA-']:
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
    return normalized.strip()


def _match_sector_to_filial(user_sectors, filial):
    """Verifica se a filial_name bate com algum setor do usuário."""
    if not filial or not user_sectors:
        return False
    
    filial_upper = _sem_acento(filial).strip().upper()
    for sector in user_sectors:
        sector_norm = _normalize_sector_name(sector)
        # Tenta diferentes formas de comparação
        if sector_norm and (
            filial_upper == sector_norm or
            filial_upper.endswith(sector_norm) or
            sector_norm in filial_upper or
            filial_upper in sector_norm
        ):
            return True
    return False


def _normalize_person_name(value):
    if not value:
        return ''
    normalized = unicodedata.normalize('NFKD', str(value))
    ascii_only = ''.join(ch for ch in normalized if not unicodedata.combining(ch))
    return ' '.join(ascii_only.upper().strip().split())


def _build_user_name_candidates(user):
    candidates = []
    full_name = getattr(user, 'full_name', '')
    if full_name:
        candidates.append(full_name)
    composed = f'{user.first_name} {user.last_name}'.strip()
    if composed:
        candidates.append(composed)
    if getattr(user, 'username', ''):
        candidates.append(user.username)
    return {_normalize_person_name(name) for name in candidates if _normalize_person_name(name)}


def _format_sale_date_value(raw_value):
    """Normaliza DATA da planilha para exibição consistente na aplicação."""
    if raw_value is None:
        return ''

    if isinstance(raw_value, float) and pd.isna(raw_value):
        return ''

    if isinstance(raw_value, pd.Timestamp):
        parsed_dt = raw_value.to_pydatetime()
    elif isinstance(raw_value, datetime.datetime):
        parsed_dt = raw_value
    elif isinstance(raw_value, datetime.date):
        parsed_dt = datetime.datetime.combine(raw_value, datetime.time.min)
    else:
        raw_str = str(raw_value).strip()
        if not raw_str or raw_str.lower() == 'nan':
            return ''

        parsed_series = pd.to_datetime([raw_str], errors='coerce', dayfirst=True)
        parsed = parsed_series[0] if len(parsed_series) else pd.NaT
        if pd.isna(parsed):
            return raw_str
        parsed_dt = parsed.to_pydatetime()

    has_time = parsed_dt.time() != datetime.time.min
    if has_time:
        return parsed_dt.strftime('%d/%m/%Y %H:%M')
    return parsed_dt.strftime('%d/%m/%Y')


def _parse_sale_date_value(raw_value):
    """Converte a data da venda para date, quando possível."""
    if raw_value is None:
        return None

    if isinstance(raw_value, float) and pd.isna(raw_value):
        return None

    if isinstance(raw_value, pd.Timestamp):
        return raw_value.date()
    if isinstance(raw_value, datetime.datetime):
        return raw_value.date()
    if isinstance(raw_value, datetime.date):
        return raw_value

    raw_str = str(raw_value).strip()
    if not raw_str or raw_str.lower() == 'nan':
        return None

    parsed_series = pd.to_datetime([raw_str], errors='coerce', dayfirst=True)
    parsed = parsed_series[0] if len(parsed_series) else pd.NaT
    if pd.isna(parsed):
        return None
    return parsed.date()


def _has_open_contestation_for_sector(filial):
    if not filial:
        return False
    return Contestation.objects.filter(exclusion__filial__iexact=filial).filter(_open_contestation_filter()).exists()


def _apply_sector_visibility_filter(contestation_qs, user):
    """Aplica visibilidade por setor para usuários abaixo de SUPERADMIN."""
    rank = HIERARCHY_RANK.get(user.hierarchy, 0)
    if rank >= HIERARCHY_RANK['SUPERADMIN'] or _has_global_contestation_access(user):
        return contestation_qs

    user_sectors = list(user.sectors.values_list('name', flat=True))
    if user.sector:
        user_sectors.append(user.sector.name)

    if not user_sectors:
        return contestation_qs.none()

    matching_ids = []
    for record in contestation_qs:
        if _match_sector_to_filial(user_sectors, record.exclusion.filial):
            matching_ids.append(record.id)
    return contestation_qs.filter(id__in=matching_ids) if matching_ids else contestation_qs.none()


def _apply_exclusion_visibility_filter(exclusion_qs, user):
    """Aplica visibilidade por setor para registros de exclusão."""
    rank = HIERARCHY_RANK.get(user.hierarchy, 0)
    if rank >= HIERARCHY_RANK['SUPERADMIN'] or _has_global_contestation_access(user):
        return exclusion_qs

    user_sectors = list(user.sectors.values_list('name', flat=True))
    if user.sector:
        user_sectors.append(user.sector.name)

    if not user_sectors:
        return exclusion_qs.none()

    matching_ids = []
    for record in exclusion_qs:
        if _match_sector_to_filial(user_sectors, record.filial):
            matching_ids.append(record.id)
    return exclusion_qs.filter(id__in=matching_ids) if matching_ids else exclusion_qs.none()


def _apply_exclusion_scope_for_user(exclusion_qs, user):
    """Aplica o mesmo escopo de visibilidade usado na exclusion_list."""
    can_view_all_scope = _can_view_all_contestation_scope(user)
    if can_view_all_scope:
        return exclusion_qs

    # O CN vê só as vendas dele — as da loja inteira são assunto do gerente.
    if _acesso_so_como_cn(user):
        meus_nomes = _build_user_name_candidates(user)
        matching_ids = [record.id for record in exclusion_qs
                        if _normalize_person_name(record.vendedor) in meus_nomes]
        return exclusion_qs.filter(id__in=matching_ids) if matching_ids else exclusion_qs.none()

    user_sectors = list(user.sectors.values_list('name', flat=True))
    if user.sector:
        user_sectors.append(user.sector.name)

    if user_sectors:
        matching_ids = []
        for record in exclusion_qs:
            if _match_sector_to_filial(user_sectors, record.filial):
                matching_ids.append(record.id)
        return exclusion_qs.filter(id__in=matching_ids) if matching_ids else exclusion_qs.none()

    # Fallback para usuários sem setor vinculado: mantém compatibilidade por gerente da planilha.
    user_name_candidates = _build_user_name_candidates(user)
    if not user_name_candidates:
        return exclusion_qs.none()

    matching_ids = []
    for record in exclusion_qs:
        gerente_name = _normalize_person_name(record.gerente)
        if gerente_name and gerente_name in user_name_candidates:
            matching_ids.append(record.id)
    return exclusion_qs.filter(id__in=matching_ids) if matching_ids else exclusion_qs.none()


def _approval_mode_label(mode):
    if mode == 'approved_and_contested':
        return 'Aprovar e Contestar'
    if mode == 'approved':
        return 'Aprovar'
    return 'N/A'


def _status_label(status):
    mapping = {
        'pending': 'Pendente',
        'accepted': 'Aprovada',
        'rejected': 'Rejeitada',
        'confirmed': 'Confirmada',
        'denied': 'Negada',
    }
    return mapping.get(status, status or '-')


def _payment_status_label(status):
    mapping = {
        'not_applicable': 'N/A',
        'pending_payment': 'Aguardando Pagamento',
        'paid': 'Pago',
    }
    return mapping.get(status, status or '-')


# Os motivos de um item ficar parado, no texto que a pessoa lê. A tela tem a
# mesma lista em JS (window.MOTIVOS_CONFERENCIA) para a conferência do envio.
ROTULO_SITUACAO = {
    'pronta': 'Pronta para enviar',
    'sem_motivo': 'Falta escrever o motivo',
    'sem_evidencia': 'Falta anexar a evidência',
    'ja_contestada': 'Já contestada neste ciclo',
    'fora_do_escopo': 'Fora da sua loja/base',
    'nao_encontrada': 'Não está mais na base sincronizada',
    'respondida_nao': 'Respondida como Não',
    # A trava do envio (equipe.trava_do_envio): a venda está pronta, mas a loja
    # dela ainda tem venda sem Sim nem Não.
    'loja_com_pendencia': 'A loja ainda tem venda sem resposta (Sim ou Não)',
}


def _balanco_do_ciclo(user, sync_state):
    """O que a pessoa já contestou neste ciclo e o que ainda está no carrinho.

    Responde, na própria tela, a pergunta que gerou a dúvida da loja: "mandei
    20, chegaram 13 — cadê o resto?". As que ficaram continuam no carrinho, e
    aqui elas aparecem contadas pelo motivo de terem ficado.
    """
    desde = sync_state.get('last_sync_at') if sync_state else None
    # Do CN (dono) ou enviada pelo gerente: no fluxo por equipe a contestação
    # fica no nome do CN e quem envia é o gerente — os dois contam.
    enviadas = Contestation.objects.filter(Q(requester=user) | Q(enviado_por=user))
    if desde:
        enviadas = enviadas.filter(created_at__gte=desde)
    # Só a conta e a soma: a lista em si a pessoa vê em /contestacao/minhas/.
    enviadas = enviadas.aggregate(quantas=Count('id'), valor=Sum('exclusion__receita'))

    no_carrinho = list(ContestationCartDraft.objects.select_related('exclusion').filter(user=user))
    situacoes, por_item = {}, []
    if no_carrinho:
        linhas, _prontas = _conferir_itens_do_carrinho(
            user, [d.exclusion_id for d in no_carrinho], sync_state=sync_state)
        for linha in linhas:
            situacoes[linha['situacao']] = situacoes.get(linha['situacao'], 0) + 1
            por_item.append(f"{linha['id']}:{linha['situacao']}")

    paradas = [{'rotulo': ROTULO_SITUACAO.get(chave, chave), 'quantas': n}
               for chave, n in situacoes.items() if chave != 'pronta']
    paradas.sort(key=lambda linha: -linha['quantas'])

    return {
        'enviadas': enviadas['quantas'] or 0,
        'valor_enviado': enviadas['valor'] or Decimal('0'),
        'no_carrinho': len(no_carrinho),
        'prontas': situacoes.get('pronta', 0),
        'paradas': sum(linha['quantas'] for linha in paradas),
        'paradas_detalhe': paradas,
        'desde': desde,
        # A tela guarda esta assinatura e só pede o painel de novo quando o
        # carrinho realmente muda — sem isto, abrir a página já gastava uma
        # requisição para redesenhar o que o servidor acabou de mandar.
        'assinatura': '|'.join(sorted(por_item)),
    }


def _serialize_cart_draft_item(draft):
    exclusion = draft.exclusion
    return {
        'exclusion_id': exclusion.pk,
        'reason': draft.reason or '',
        'has_attachment': bool(draft.attachment),
        'attachment_name': draft.attachment.name.split('/')[-1] if draft.attachment else '',
        'summary': {
            'vendedor': exclusion.vendedor or '-',
            'filial': exclusion.filial or '-',
            'valor': f'R$ {exclusion.receita:.2f}',
            'produto': exclusion.plano_produto or '-',
        },
        'updated_at': draft.updated_at.isoformat() if draft.updated_at else None,
    }


def _parse_currency_to_decimal(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = text.replace('R$', '').replace(' ', '')
    text = text.replace('.', '').replace(',', '.')
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def _resolve_exclusion_for_draft_item(user, exclusion_id=None, summary=None):
    """Tenta resolver um item local para uma venda existente no escopo do usuário."""
    scoped_qs = _apply_exclusion_scope_for_user(_exclusoes(), user)

    if exclusion_id:
        try:
            exclusion_id_int = int(exclusion_id)
        except (TypeError, ValueError):
            exclusion_id_int = None
        if exclusion_id_int:
            by_id = scoped_qs.filter(pk=exclusion_id_int).first()
            if by_id:
                return by_id

    summary = summary or {}
    vendedor = (summary.get('vendedor') or '').strip()
    filial = (summary.get('filial') or '').strip()
    produto = (summary.get('produto') or '').strip()
    valor = _parse_currency_to_decimal(summary.get('valor'))

    if not vendedor and not filial and not produto and valor is None:
        return None

    candidates = scoped_qs
    if vendedor and vendedor != '-':
        candidates = candidates.filter(vendedor__iexact=vendedor)
    if filial and filial != '-':
        candidates = candidates.filter(filial__iexact=filial)
    if produto and produto != '-':
        candidates = candidates.filter(plano_produto__iexact=produto)
    if valor is not None:
        candidates = candidates.filter(receita=valor)

    resolved = candidates.order_by('-imported_at', '-id').first()
    if resolved:
        return resolved

    # Fallback mais tolerante para produto com pequenas variacoes de escrita.
    candidates = scoped_qs
    if vendedor and vendedor != '-':
        candidates = candidates.filter(vendedor__iexact=vendedor)
    if filial and filial != '-':
        candidates = candidates.filter(filial__iexact=filial)
    if produto and produto != '-':
        candidates = candidates.filter(plano_produto__icontains=produto[:40])
    if valor is not None:
        candidates = candidates.filter(receita=valor)

    return candidates.order_by('-imported_at', '-id').first()



def _format_avg_duration(total_seconds, count):
    if count <= 0:
        return '0h'
    avg_seconds = total_seconds / count
    avg_hours = int(avg_seconds // 3600)
    return f'{avg_hours}h'


def _format_remaining_duration(total_seconds):
    total_seconds = max(int(total_seconds), 0)
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)

    if days > 0:
        return f'{days}d {hours}h {minutes}m'
    if hours > 0:
        return f'{hours}h {minutes}m'
    return f'{minutes}m'


def _get_last_sync_at():
    last_sync = ContestationHistory.objects.filter(action='synced').only('created_at').order_by('-created_at').first()
    return last_sync.created_at if last_sync else None


def _exclusoes():
    """Só as linhas da BASE_EXCLUSAO.

    A tabela guarda também as linhas da base de pagamento (contestação de
    valores). Toda consulta do fluxo de exclusão passa por aqui — deixar um
    ``ExclusionRecord.objects.all()`` solto faria linha de pagamento aparecer
    na tela de exclusões.
    """
    return ExclusionRecord.objects.filter(record_type=TipoBase.EXCLUSAO)


def _pagamentos():
    """Só as linhas da BASE_PAGAMENTO (contestação de valores)."""
    return ExclusionRecord.objects.filter(record_type=TipoBase.PAGAMENTO)


def _get_latest_sync_batch(record_type=TipoBase.EXCLUSAO):
    """Retorna o lote de sincronização mais recente (ou None)."""
    return (ExclusionSyncBatch.objects
            .filter(record_type=record_type)
            .order_by('-created_at').first())


def _rodada_atual(last_sync_at):
    """O Q das contestações da rodada corrente, ou None se nada foi sincronizado ainda.

    "Rodada corrente" é o mês da última sincronização — de qualquer uma das
    duas bases. Ancorar só na BASE_EXCLUSAO escondia as contestações de valor
    sempre que as duas planilhas fossem sincronizadas em meses diferentes: a
    contestação nascia direto em "antigas" e ninguém analisava.

    01/12/2026: também é da rodada toda contestação de venda do lote mais
    recente (de cada base), seja qual for o dia em que foi enviada. Só pelo mês,
    a base sincronizada em 30/11 mandou para "antigas" as 95 pendentes enviadas
    em 01/12 — a fila do gestor parecia vazia. O mês continua valendo (união),
    para nada que já aparecia sumir.
    """
    meses = {(d.year, d.month) for d in (last_sync_at, _get_last_pagamento_sync_at()) if d is not None}
    lotes = [lote.pk for lote in (_get_latest_sync_batch(TipoBase.EXCLUSAO),
                                  _get_latest_sync_batch(TipoBase.PAGAMENTO)) if lote is not None]
    if not meses and not lotes:
        return None
    rodada = Q(exclusion__sync_batch_id__in=lotes) if lotes else Q()
    for ano, mes in meses:
        rodada |= Q(created_at__year=ano, created_at__month=mes)
    return rodada


def _prazo_da_rodada(sincronizada_em, base):
    """(até quando vale, prazo estendido ou None): três dias da sincronização, ou a data que o SUPERADMIN estendeu."""
    prazo = sincronizada_em + timezone.timedelta(days=SYNC_VALIDITY_DAYS)
    estendido = ProrrogacaoContestacao.da_base(base)
    if estendido is not None and estendido.prazo > prazo:
        return estendido.prazo, estendido
    return prazo, None


def _get_sync_window_state(user=None):
    """Se a contestação está aberta — e até quando.

    A regra padrão é global: três dias da última sincronização. Passando o
    ``user``, uma liberação avulsa do setor dele (``LiberacaoContestacao``)
    pode reabrir o prazo mesmo com a janela geral vencida — é o caminho para
    destravar uma loja que perdeu a data sem reabrir a rodada para todo mundo.
    """
    now = timezone.now()
    last_sync_at = _get_last_sync_at()

    liberacao = None
    if user is not None:
        try:
            from .models import LiberacaoContestacao
            liberacao = LiberacaoContestacao.para_usuario(user)
        except Exception:                                   # noqa: BLE001
            liberacao = None

    if not last_sync_at:
        return {
            'has_sync': False,
            'is_blocked': True,
            'is_expired': True,
            'last_sync_at': None,
            'sync_deadline_at': None,
            'remaining_seconds': 0,
            'remaining_label': 'Expirado',
            'liberacao': None,
            'prorrogacao': None,
        }

    sync_deadline_at, prorrogacao = _prazo_da_rodada(last_sync_at, 'EXCLUSAO')
    remaining_seconds = int((sync_deadline_at - now).total_seconds())
    is_expired = remaining_seconds <= 0

    # A liberação só entra em cena quando ela vai além do prazo normal: não faz
    # sentido encurtar uma janela que ainda está aberta.
    if liberacao is not None and liberacao.prazo > sync_deadline_at:
        restante = int((liberacao.prazo - now).total_seconds())
        return {
            'has_sync': True,
            'is_blocked': restante <= 0,
            'is_expired': restante <= 0,
            'last_sync_at': last_sync_at,
            'sync_deadline_at': liberacao.prazo,
            'remaining_seconds': max(restante, 0),
            'remaining_label': (_format_remaining_duration(restante) if restante > 0
                                else 'Expirado'),
            'liberacao': liberacao,
            'prorrogacao': prorrogacao,
        }

    return {
        'has_sync': True,
        'is_blocked': is_expired,
        'is_expired': is_expired,
        'last_sync_at': last_sync_at,
        'sync_deadline_at': sync_deadline_at,
        'remaining_seconds': max(remaining_seconds, 0),
        'remaining_label': _format_remaining_duration(remaining_seconds) if remaining_seconds > 0 else 'Expirado',
        'liberacao': None,
        'prorrogacao': prorrogacao,
    }


def _get_excel_download_url(share_url):
    """Converte URL de compartilhamento OneDrive em URL de download."""
    if 'download=1' in share_url:
        return share_url
    if '?' in share_url:
        return share_url + '&download=1'
    return share_url + '?download=1'


def _download_exclusion_spreadsheet():
    """Baixa a planilha BASE_EXCLUSAO e retorna um DataFrame."""
    try:
        config = SystemConfig.get_config()
        url = (
            config.excel_contestacao_base_exclusao_url
            or config.excel_base_exclusao_url
            or DEFAULT_EXCEL_BASE_EXCLUSAO_URL
        )
    except Exception:
        url = DEFAULT_EXCEL_BASE_EXCLUSAO_URL

    return _baixar_planilha(url, 'contestacao_base_exclusao_content')


def _download_pagamento_spreadsheet():
    """Baixa a BASE_PAGAMENTO (Contestação) e retorna um DataFrame.

    Sem URL configurada não há fallback: apontar para a base de pagamento do
    comissionamento traria uma planilha sem a coluna RECEBIDO e a tela mostraria
    divergência zero em tudo, o que é pior do que dizer que falta configurar.
    """
    try:
        url = (SystemConfig.get_config().excel_contestacao_base_pagamento_url or '').strip()
    except Exception:
        url = ''

    if not url:
        return None, ('Planilha BASE_PAGAMENTO (Contestação) não configurada. '
                      'Cadastre a URL em /users/manage/system-config/.')

    return _baixar_planilha(url, 'contestacao_base_pagamento_content')


def _baixar_planilha(url, cache_key):
    """Download + leitura de uma planilha do OneDrive, com cache de 5 min."""
    cached = cache.get(cache_key)
    if cached:
        return pd.read_excel(io.BytesIO(cached), sheet_name='Planilha1', engine='openpyxl'), None

    download_url = _get_excel_download_url(url)
    urls_to_try = [download_url]
    if '?' in url:
        urls_to_try.append(url + '&download=1')
    else:
        urls_to_try.append(url + '?download=1')

    import re
    match = re.search(r'(IQ[A-Za-z0-9_-]+)', url)
    if match:
        file_id = match.group(1)
        urls_to_try.append(f"https://onedrive.live.com/download.aspx?resid={file_id}")

    response = None
    last_error = None
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

    for try_url in urls_to_try:
        try:
            response = requests.get(try_url, timeout=30, headers=headers, allow_redirects=True)
            if response.status_code == 200:
                ct = response.headers.get('Content-Type', '')
                if 'excel' in ct or 'spreadsheet' in ct or 'octet-stream' in ct or len(response.content) > 1000:
                    break
                else:
                    last_error = f'Conteúdo não é Excel: {ct}'
                    response = None
            else:
                last_error = f'HTTP {response.status_code}'
                response = None
        except Exception as e:
            last_error = str(e)
            continue

    if response is None or response.status_code != 200:
        return None, f'Erro ao baixar planilha: {last_error}'

    cache.set(cache_key, response.content, 300)

    try:
        df = pd.read_excel(io.BytesIO(response.content), sheet_name='Planilha1', engine='openpyxl')
        return df, None
    except Exception as e:
        return None, f'Erro ao ler planilha: {str(e)}'


def _find_column(df, name):
    """Encontra uma coluna pelo nome (case-insensitive)."""
    for col in df.columns:
        if str(col).strip().upper() == name.upper():
            return col
    return None


# Campos importados da planilha BASE_EXCLUSAO (usados também no bulk_update).
EXCLUSION_IMPORT_FIELDS = [
    'filial', 'vendedor', 'receita', 'pilar', 'gerente', 'coordenacao',
    'numero_venda', 'data_venda', 'nome_cliente', 'cpf_cnpj',
    'plano_produto', 'imei', 'numero_acesso', 'observacao',
]


def _detect_exclusion_columns(df):
    """Localiza as colunas da planilha BASE_EXCLUSAO.

    Retorna (cols, missing) onde cols mapeia nome-do-campo -> coluna do
    DataFrame (ou None) e missing lista as colunas obrigatórias ausentes.
    """
    cols = {
        'filial': _find_column(df, 'FILIAL'),
        'vendedor': _find_column(df, 'VENDEDOR'),
        'receita': _find_column(df, 'RECEITA'),
        'pilar': _find_column(df, 'PILAR'),
        'gerente': _find_column(df, 'GERENTE'),
        'coordenacao': _find_column(df, 'COORDENACAO') or _find_column(df, 'COORDENAÇÃO') or _find_column(df, 'COORDENADOR'),
        'numero_venda': _find_column(df, 'Nº DA VENDA') or _find_column(df, 'N DA VENDA') or _find_column(df, 'NUMERO_VENDA'),
        'data_venda': _find_column(df, 'DATA'),
        'nome_cliente': _find_column(df, 'NOME CLIENTE') or _find_column(df, 'CLIENTE'),
        'cpf_cnpj': _find_column(df, 'CPF/CNPJ') or _find_column(df, 'CPF'),
        'plano_produto': _find_column(df, 'PLANO/PRODUTO') or _find_column(df, 'PLANO') or _find_column(df, 'PRODUTO'),
        'imei': _find_column(df, 'IMEI'),
        'numero_acesso': _find_column(df, 'NUMERO ACESSO') or _find_column(df, 'NUMERO_ACESSO'),
        'observacao': _find_column(df, 'OBSERVAÇÃO') or _find_column(df, 'OBSERVACAO') or _find_column(df, 'OBS'),
    }
    missing = [name for name in ('filial', 'vendedor', 'receita', 'pilar') if not cols.get(name)]
    return cols, missing


def _row_to_exclusion_fields(row, cols):
    """Converte uma linha do DataFrame em dict de campos do ExclusionRecord.

    Retorna None quando a linha não tem vendedor (linha vazia).
    """
    bruto = row.get(cols['vendedor'], '')
    # `str(None)` vira "None" e `str(NaN)` vira "nan": sem descartar esses, uma
    # célula vazia da planilha viraria um registro com vendedor chamado "None".
    if bruto is None or pd.isna(bruto):
        return None
    vendedor_val = str(bruto).strip()
    if not vendedor_val or vendedor_val.lower() in ('nan', 'none', 'nat'):
        return None

    receita_val = row.get(cols['receita'], 0)
    try:
        receita_val = float(receita_val) if pd.notna(receita_val) else 0
    except (ValueError, TypeError):
        receita_val = 0

    def _text(key):
        col = cols.get(key)
        return str(row.get(col, '')).strip() if col else ''

    return {
        'filial': _text('filial'),
        'vendedor': vendedor_val,
        'receita': receita_val,
        'pilar': _text('pilar'),
        'gerente': _text('gerente'),
        'coordenacao': _text('coordenacao'),
        'numero_venda': _text('numero_venda'),
        'data_venda': _format_sale_date_value(row.get(cols['data_venda'], '')) if cols.get('data_venda') else '',
        'nome_cliente': _text('nome_cliente'),
        'cpf_cnpj': _text('cpf_cnpj'),
        'plano_produto': _text('plano_produto'),
        'imei': _text('imei'),
        'numero_acesso': _text('numero_acesso'),
        'observacao': _text('observacao'),
    }


def _detect_pagamento_columns(df):
    """Localiza as colunas da BASE_PAGAMENTO (Contestação).

    É a BASE_EXCLUSAO com uma coluna a mais: RECEBIDO. Ela é obrigatória —
    sem RECEBIDO não existe divergência para contestar, e a tela inteira
    perderia o sentido.
    """
    cols, missing = _detect_exclusion_columns(df)
    cols['recebido'] = (_find_column(df, 'RECEBIDO')
                        or _find_column(df, 'VALOR RECEBIDO')
                        or _find_column(df, 'PAGO'))
    if not cols['recebido']:
        missing = list(missing) + ['recebido']
    return cols, missing


def _row_to_pagamento_fields(row, cols):
    """Linha da BASE_PAGAMENTO -> campos do ExclusionRecord (tipo pagamento)."""
    fields = _row_to_exclusion_fields(row, cols)
    if fields is None:
        return None

    bruto = row.get(cols['recebido'])
    if pd.isna(bruto):
        # Célula vazia vira "não informado", não zero: a diferença muda a
        # divergência de nada para o valor cheio da receita.
        fields['recebido'] = None
    else:
        try:
            fields['recebido'] = Decimal(str(float(bruto))).quantize(Decimal('0.01'))
        except (ValueError, TypeError, InvalidOperation):
            fields['recebido'] = None

    fields['record_type'] = TipoBase.PAGAMENTO
    return fields


def _exclusion_match_key(numero_venda, pilar, vendedor, filial, receita, data_venda):
    """Chave para casar uma linha da planilha com um ExclusionRecord existente.

    Usa o Nº da Venda (+ pilar + vendedor) quando disponível; caso contrário,
    cai para uma chave composta pelos demais campos identificadores. A mesma
    função é usada para linhas da planilha e para registros do banco, de modo
    que a normalização (case/acentos/decimais) seja idêntica dos dois lados.
    """
    numero_venda = (numero_venda or '').strip().upper()
    pilar = (pilar or '').strip().upper()
    vendedor = _normalize_person_name(vendedor)
    filial = (filial or '').strip().upper()
    try:
        receita_norm = f'{Decimal(str(receita or 0)):.2f}'
    except (InvalidOperation, ValueError, TypeError):
        receita_norm = str(receita)
    if numero_venda:
        return ('NV', numero_venda, pilar, vendedor)
    return ('CMP', filial, vendedor, pilar, receita_norm, (data_venda or '').strip().upper())


def _fields_match_key(fields):
    return _exclusion_match_key(
        fields.get('numero_venda'), fields.get('pilar'), fields.get('vendedor'),
        fields.get('filial'), fields.get('receita'), fields.get('data_venda'),
    )


def _record_match_key(record):
    return _exclusion_match_key(
        record.numero_venda, record.pilar, record.vendedor,
        record.filial, record.receita, record.data_venda,
    )


@login_required
def sync_exclusions(request):
    """Sincroniza registros da planilha BASE_EXCLUSAO para o banco de dados."""
    if not _can_sync_exclusions(request.user):
        messages.error(request, 'Sem permissão para sincronizar.')
        return redirect('contestacao:exclusion_list')

    if request.method != 'POST':
        return redirect('contestacao:exclusion_list')

    df, error = _download_exclusion_spreadsheet()
    if error or df is None:
        messages.error(request, f'Erro ao baixar planilha: {error}')
        return redirect('contestacao:exclusion_list')

    cols, missing = _detect_exclusion_columns(df)
    if missing:
        messages.error(request, 'Colunas obrigatórias não encontradas na planilha (FILIAL, VENDEDOR, RECEITA, PILAR).')
        return redirect('contestacao:exclusion_list')

    # Cria um novo lote de sincronização. Registros antigos NÃO são apagados —
    # ficam preservados no banco para auditoria/conferência das rodadas
    # anteriores. As telas de contestação passam a exibir somente os registros
    # do lote mais recente, reabrindo automaticamente todas as lojas para uma
    # nova rodada de contestação (as contestações antigas permanecem
    # vinculadas aos registros do lote anterior).
    sync_batch = ExclusionSyncBatch.objects.create(
        created_by=request.user, record_type=TipoBase.EXCLUSAO)

    records = []
    for _, row in df.iterrows():
        fields = _row_to_exclusion_fields(row, cols)
        if fields is None:
            continue
        records.append(ExclusionRecord(sync_batch=sync_batch, **fields))

    ExclusionRecord.objects.bulk_create(records, batch_size=500)
    sync_batch.record_count = len(records)
    sync_batch.save(update_fields=['record_count'])
    ContestationHistory.objects.create(
        action='synced',
        user=request.user,
        notes=f'{len(records)} registros importados',
        extra_data={'sync_batch_id': sync_batch.pk},
    )
    messages.success(request, f'{len(records)} registros de exclusão importados com sucesso!')
    return redirect('contestacao:exclusion_list')


@login_required
def update_exclusions(request):
    """Atualiza os registros do lote ATUAL com a planilha BASE_EXCLUSAO nova,
    SEM criar um novo lote nem reiniciar a janela de contestação.

    Diferente de `sync_exclusions`, NÃO registra um histórico 'synced' (que
    redefiniria o ciclo/janela e faria todas as lojas reabrirem). Em vez disso:
      - registros existentes têm os valores atualizados a partir da planilha,
        mantendo intactas as contestações já vinculadas ao mesmo registro;
      - linhas novas da planilha são inseridas no mesmo lote atual;
      - vendas que saíram da planilha são preservadas (não são apagadas).
    """
    if not _can_sync_exclusions(request.user):
        messages.error(request, 'Sem permissão para atualizar.')
        return redirect('contestacao:exclusion_list')

    if request.method != 'POST':
        return redirect('contestacao:exclusion_list')

    latest_batch = _get_latest_sync_batch()
    if latest_batch is None:
        messages.error(request, 'Nenhum lote sincronizado ainda. Clique em "Sincronizar Planilha" primeiro.')
        return redirect('contestacao:exclusion_list')

    # Força novo download: a planilha pode ter sido re-enviada no mesmo link do
    # OneDrive, e o conteúdo fica em cache por 5 minutos.
    cache.delete('contestacao_base_exclusao_content')

    df, error = _download_exclusion_spreadsheet()
    if error or df is None:
        messages.error(request, f'Erro ao baixar planilha: {error}')
        return redirect('contestacao:exclusion_list')

    cols, missing = _detect_exclusion_columns(df)
    if missing:
        messages.error(request, 'Colunas obrigatórias não encontradas na planilha (FILIAL, VENDEDOR, RECEITA, PILAR).')
        return redirect('contestacao:exclusion_list')

    # Indexa os registros do lote atual por chave de correspondência. Chaves
    # repetidas viram uma fila para casar 1-para-1 com as linhas da planilha.
    existing_by_key = {}
    for record in _exclusoes().filter(sync_batch=latest_batch):
        existing_by_key.setdefault(_record_match_key(record), []).append(record)

    to_update = []
    to_create = []
    matched_count = 0
    for _, row in df.iterrows():
        fields = _row_to_exclusion_fields(row, cols)
        if fields is None:
            continue
        bucket = existing_by_key.get(_fields_match_key(fields))
        if bucket:
            record = bucket.pop(0)
            changed = False
            for field in EXCLUSION_IMPORT_FIELDS:
                new_value = fields[field]
                if field == 'receita':
                    # receita é Decimal no banco; compara em Decimal p/ evitar
                    # updates falsos por diferença de tipo (float vs Decimal).
                    if Decimal(str(record.receita)) != Decimal(str(new_value)):
                        record.receita = new_value
                        changed = True
                    continue
                if getattr(record, field) != new_value:
                    setattr(record, field, new_value)
                    changed = True
            matched_count += 1
            if changed:
                to_update.append(record)
        else:
            to_create.append(ExclusionRecord(sync_batch=latest_batch, **fields))

    if to_update:
        ExclusionRecord.objects.bulk_update(to_update, EXCLUSION_IMPORT_FIELDS, batch_size=500)
    if to_create:
        ExclusionRecord.objects.bulk_create(to_create, batch_size=500)

    # Registros do lote que não vieram na planilha nova — mantidos como estão.
    kept_count = sum(len(bucket) for bucket in existing_by_key.values())

    latest_batch.record_count = _exclusoes().filter(sync_batch=latest_batch).count()
    author = getattr(request.user, 'full_name', '') or request.user.get_username()
    stamp = timezone.localtime(timezone.now()).strftime('%d/%m/%Y %H:%M')
    note_line = (
        f'[{stamp}] Atualização sem reiniciar por {author}: '
        f'{matched_count} correspondentes ({len(to_update)} alterados), '
        f'{len(to_create)} novos, {kept_count} mantidos.'
    )
    latest_batch.notes = f'{latest_batch.notes}\n{note_line}'.strip() if latest_batch.notes else note_line
    latest_batch.save(update_fields=['record_count', 'notes'])

    messages.success(
        request,
        (
            f'Planilha atualizada no lote atual: {len(to_update)} registro(s) alterado(s), '
            f'{len(to_create)} novo(s) adicionado(s), {kept_count} mantido(s). '
            f'A janela de contestação e as contestações em andamento foram preservadas.'
        )
    )
    return redirect('contestacao:exclusion_list')


@login_required
def exclusion_list(request):
    """Lista os registros de exclusão — filtrados por filial/setor do usuário."""
    if not _can_access_contestation_module(request.user):
        messages.error(request, 'Sem permissão para acessar contestações.')
        return redirect('home')

    qs = _exclusoes()

    # Mostra apenas os registros importados no lote mais recente
    # (última "Sincronizar Planilha"). Lotes anteriores ficam preservados no
    # banco para auditoria, mas não aparecem na tela de contestação — assim,
    # todas as lojas voltam a poder contestar sobre as novas vendas.
    # Com ?antigas=1, mostra somente os registros de lotes anteriores
    # ("Contestações antigas" — apenas para conferência).
    latest_batch = _get_latest_sync_batch()
    show_old = request.GET.get('antigas') == '1'
    old_records_count = 0
    if latest_batch is not None:
        if show_old:
            qs = qs.exclude(sync_batch=latest_batch)
        else:
            qs = qs.filter(sync_batch=latest_batch)
            old_records_count = _exclusoes().exclude(sync_batch=latest_batch).count()
    else:
        if not show_old:
            qs = qs.none()

    # Superadmin vê tudo; outros filtram por setor
    rank = HIERARCHY_RANK.get(request.user.hierarchy, 0)
    can_view_all_scope = _can_view_all_contestation_scope(request.user)
    qs = _apply_exclusion_scope_for_user(qs, request.user)

    # Filtros da query string
    search = request.GET.get('q', '').strip()
    pilar = request.GET.get('pilar', '').strip()
    filial_filter = request.GET.get('filial', '').strip()
    
    if search:
        qs = qs.filter(Q(vendedor__icontains=search) | Q(nome_cliente__icontains=search) | Q(cpf_cnpj__icontains=search))
    if pilar:
        qs = qs.filter(pilar__iexact=pilar)
    if filial_filter:
        qs = qs.filter(filial__iexact=filial_filter)
    # "Ver as vendas dele": o gerente abre só as vendas de um CN para fazer por ele.
    vendedor_filter = request.GET.get('vendedor', '').strip()
    if vendedor_filter:
        qs = qs.filter(vendedor__iexact=vendedor_filter)
    # "Contestar" numa discordância do CN: abre só aquela venda.
    venda_filter = request.GET.get('venda', '').strip()
    if venda_filter.isdigit():
        qs = qs.filter(pk=int(venda_filter))
    else:
        venda_filter = ''
    # "Ver as que faltam" da trava do envio: só as vendas ainda sem Sim
    # completo, Não ou contestação — o mesmo critério do "Faltam" do painel.
    sem_resposta_filter = request.GET.get('sem_resposta') == '1' and not show_old
    if sem_resposta_filter:
        qs = qs.filter(pk__in=equipe.ids_sem_resposta(list(qs.values_list('pk', flat=True))))

    # Pilares e filiais filtrados pelos setores acessíveis do usuário (para a UI)
    pilares = qs.values_list('pilar', flat=True).distinct().order_by('pilar')
    filiais = qs.values_list('filial', flat=True).distinct().order_by('filial')

    sync_state = _get_sync_window_state(request.user)

    # IDs que já têm contestação ativa no ciclo atual (após última sincronização).
    contestations_map = {}
    current_cycle_filter = _open_contestation_filter(sync_state['last_sync_at']) if sync_state['has_sync'] else Q(pk__in=[])
    for c in Contestation.objects.filter(current_cycle_filter).values('exclusion_id', 'status', 'pk'):
        contestations_map[c['exclusion_id']] = {'status': c['status'], 'pk': c['pk']}

    locked_sectors = set()
    
    # Keep backwards compatibility
    contested_ids = set(contestations_map.keys())

    total_records = qs.count()
    total_receita = qs.aggregate(total=Sum('receita'))['total'] or 0

    paginator = Paginator(qs, 50)
    page_number = request.GET.get('page')
    records_page = paginator.get_page(page_number)

    # O "Não" de cada venda da página (com a justificativa, quem respondeu e o
    # de acordo do CN). Prazo de 24 h vencido vira de acordo automático antes
    # de desenhar — a tela nunca mostra "aguardando" de prazo que já passou.
    ids_da_pagina = [r.pk for r in records_page]
    equipe.expirar_prazos(ids=ids_da_pagina)
    respostas_nao = {
        r.exclusion_id: r for r in RespostaNaoContesta.objects.filter(
            exclusion_id__in=ids_da_pagina).select_related(
                'preenchido_por', 'cn_respondido_por', 'mantido_por')
    }
    # O Sim que está no carrinho de OUTRA pessoa (o CN, ou o gerente por ele):
    # quem olha a loja precisa ver que a venda já tem resposta e de quem.
    sim_de_outros = {}
    for d in (ContestationCartDraft.objects
              .filter(exclusion_id__in=[r.pk for r in records_page])
              .exclude(user=request.user).exclude(reason='').select_related('user')
              .order_by('updated_at')):
        sim_de_outros[d.exclusion_id] = d
    painel_equipe = _painel_da_equipe(request.user, latest_batch, qs_escopo_lote=(
        None if show_old or latest_batch is None
        else _apply_exclusion_scope_for_user(_exclusoes().filter(sync_batch=latest_batch), request.user)))

    context = {
        'records': records_page,
        'page_obj': records_page,
        'pilares': pilares,
        'filiais': filiais,
        'search': search,
        'pilar_filter': pilar,
        'filial_filter': filial_filter,
        'total_records': total_records,
        'total_receita': total_receita,
        'contested_ids': contested_ids,
        'contestations_map': contestations_map,
        'locked_sectors': locked_sectors,
        'can_manage': _can_manage_contestations(request.user),
        'can_sync': _can_sync_exclusions(request.user),
        'can_dashboard': _can_manage_contestations(request.user),  # Apenas ADMIN+ podem acessar dashboard
        'is_superadmin': can_view_all_scope,
        'contestation_blocked': sync_state['is_blocked'],
        'sync_has_data': sync_state['has_sync'],
        'sync_is_expired': sync_state['is_expired'],
        'sync_last_at': sync_state['last_sync_at'],
        'sync_deadline_at': sync_state['sync_deadline_at'],
        'sync_remaining_seconds': sync_state['remaining_seconds'],
        'sync_remaining_label': sync_state['remaining_label'],
        'liberacao_avulsa': sync_state.get('liberacao'),
        'prazo_foi_estendido': bool(sync_state.get('prorrogacao')),
        'prazo_estendido': _estender_na_tela(request.user, 'EXCLUSAO', sync_state),
        'showing_old_records': show_old,
        'old_records_count': old_records_count,
        # Quantas vendas estão esperando contestação de valor — o número no
        # botão é o que faz alguém lembrar de olhar a outra aba.
        'valores_divergentes': _contagem_valores_divergentes(request.user),
        # O balanço do ciclo: o que você já contestou e o que ficou no carrinho.
        # Sem isto, quem enviou 20 e viu chegar 13 não tinha onde conferir.
        'balanco': _balanco_do_ciclo(request.user, sync_state),
        'vendedor_filter': vendedor_filter,
        'venda_filter': venda_filter,
        'sem_resposta_filter': sem_resposta_filter,
        'respostas_nao': respostas_nao,
        'sim_de_outros': sim_de_outros,
        'equipe': painel_equipe,
        'papel': painel_equipe['papel'],
        'min_justificativa': equipe.MIN_JUSTIFICATIVA,
        'da_de_acordo_pelo_cn': equipe.da_de_acordo_pelo_cn(request.user),
    }
    return render(request, 'contestacao/exclusion_list.html', context)


def _painel_da_equipe(user, lote, qs_escopo_lote=None):
    """O quadro do topo de /contestacao/.

    - CN: os Não que o gerente deu nas vendas dele, para dar o de acordo (24 h)
      ou discordar, e quantas o gerente está contestando;
    - gerente / gestão central: o que falta responder em cada loja, os de acordo
      dos CNs e as discordâncias que voltaram para ele decidir;
    - gerente: a trava do envio (``equipe.trava_do_envio``) — loja com venda
      sem Sim nem Não não envia, e o painel diz quais faltam.
    """
    papel = equipe.papel(user)
    vazio = {'papel': papel, 'lojas': [], 'naos': [], 'discordancias': [], 'lote': lote,
             'pode_enviar': False, 'para_enviar': 0, 'aguardando': 0, 'sim_do_cn': 0,
             'trava': None, 'para_enviar_liberado': 0, 'lojas_livres': 0}
    if lote is None or qs_escopo_lote is None:
        return vazio
    if papel == 'cn':
        naos = equipe.naos_do_cn(user, lote)
        ids = list(qs_escopo_lote.values_list('pk', flat=True))
        situacoes = equipe.situacao_das_vendas(ids)
        return dict(vazio, naos=naos,
                    aguardando=sum(1 for r in naos if r.aguardando_cn),
                    sim_do_cn=sum(1 for sit in situacoes.values() if sit in ('sim', 'contestada')),
                    pendentes_do_gerente=sum(1 for sit in situacoes.values()
                                             if sit in ('pendente', 'sim_incompleto')),
                    total_do_cn=len(ids),
                    prazo_horas=int(equipe.PRAZO_CN.total_seconds() // 3600))
    trava = None
    if papel == 'gerente':
        escopo = list(qs_escopo_lote.values_list('pk', 'filial'))
        filiais = {f for _, f in escopo}
        lojas = equipe.estado_das_lojas(lote, filiais)
        trava = equipe.detalhar_trava(equipe.trava_do_envio(user, lote, lojas=lojas, escopo=escopo))
    else:
        # Gestão central (e quem só olha): sem trava no envio.
        filiais = set(qs_escopo_lote.values_list('filial', flat=True).distinct())
        lojas = equipe.estado_das_lojas(lote, filiais)
    travadas = trava['filiais'] if trava else set()
    lista = [lojas[f] for f in sorted(lojas)]
    for loja in lista:
        loja['travada'] = loja['filial'] in travadas
    return dict(
        vazio,
        lojas=lista,
        discordancias=equipe.discordancias(lote, filiais),
        pode_enviar=papel in ('gerente', 'central'),
        trava=trava,
        # O que o botão manda de fato: só das lojas toda respondida.
        para_enviar_liberado=sum(loja['para_enviar'] for loja in lista if not loja['travada']),
        lojas_livres=sum(1 for loja in lista if not loja['travada']),
        para_enviar=sum(loja['para_enviar'] for loja in lista),
        faltam=sum(loja['faltam'] for loja in lista),
        aguardando=sum(loja['cn_aguardando'] for loja in lista),
        prazo_horas=int(equipe.PRAZO_CN.total_seconds() // 3600),
    )


@login_required
def contestation_cart_items_summary(request):
    """Retorna dados resumidos para recuperar itens do carrinho por IDs."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método não permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissão.'}, status=403)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        payload = {}

    raw_ids = payload.get('ids') or []
    valid_ids = []
    for raw in raw_ids:
        try:
            valid_ids.append(int(raw))
        except (TypeError, ValueError):
            continue

    if not valid_ids:
        return JsonResponse({'success': True, 'items': {}})

    # Recuperação por ID para reparar carrinhos antigos/inconsistentes,
    # independente de filtros atuais da listagem.
    scoped_qs = _exclusoes().filter(pk__in=valid_ids)
    items = {}
    for r in scoped_qs:
        items[str(r.pk)] = {
            'vendedor': r.vendedor or '-',
            'filial': r.filial or '-',
            'valor': f'R$ {r.receita:.2f}',
            'produto': r.plano_produto or '-',
        }

    found_ids = {int(k) for k in items.keys()}
    missing_ids = [rid for rid in valid_ids if rid not in found_ids]

    return JsonResponse({'success': True, 'items': items, 'missing_ids': missing_ids})


@login_required
def balanco_fragmento(request):
    """Redesenha o painel "o que foi contestado x o que ficou".

    A tela chama isto depois de enviar ou de mexer no carrinho, para os
    números não ficarem parados no que estava quando a página abriu.
    """
    sync_state = _get_sync_window_state(request.user)
    return render(request, 'contestacao/_balanco.html',
                  {'balanco': _balanco_do_ciclo(request.user, sync_state)})


@login_required
def trava_fragmento(request):
    """O quadro da trava do envio, redesenhado pela tela depois de cada Sim ou
    Não — o botão de enviar destrava sem recarregar a página."""
    if not _can_access_contestation_module(request.user):
        return HttpResponse(status=403)
    lote = _get_latest_sync_batch()
    escopo = (None if lote is None
              else _apply_exclusion_scope_for_user(_exclusoes().filter(sync_batch=lote), request.user))
    painel = _painel_da_equipe(request.user, lote, qs_escopo_lote=escopo)
    return render(request, 'contestacao/_trava_envio.html', {'equipe': painel})


@login_required
def cart_draft_list(request):
    """Lista os itens de carrinho salvos no servidor para o usuario atual."""
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    drafts = list(ContestationCartDraft.objects.select_related('exclusion')
                  .filter(user=request.user).order_by('-updated_at'))
    ids = [d.exclusion_id for d in drafts]

    # Item que já virou contestação e ainda está em aberto não tem o que fazer
    # no carrinho: o envio o recusaria ("já contestada") e ele só ficava lá
    # convidando a mandar de novo. Sai daqui, sem perder nada — a contestação
    # dele existe e está andando.
    sync_state = _get_sync_window_state(request.user)
    abertas = set(
        Contestation.objects.filter(exclusion_id__in=ids)
        .filter(_open_contestation_filter(sync_state['last_sync_at']))
        .values_list('exclusion_id', flat=True)
    )
    removidos = 0
    if abertas:
        removidos = (ContestationCartDraft.objects
                     .filter(user=request.user, exclusion_id__in=abertas).delete()[0])
        drafts = [d for d in drafts if d.exclusion_id not in abertas]
        ids = [d.exclusion_id for d in drafts]

    # Venda que alguém respondeu "Não" (o CN ou o gerente por ele) sai do
    # carrinho: a resposta mais nova da venda é o Não, e o carrinho deste
    # navegador é que ficou para trás.
    com_nao = set(RespostaNaoContesta.objects.filter(exclusion_id__in=ids)
                  .values_list('exclusion_id', flat=True))
    removidos_nao = 0
    if com_nao:
        removidos_nao = (ContestationCartDraft.objects
                         .filter(user=request.user, exclusion_id__in=com_nao).delete()[0])
        drafts = [d for d in drafts if d.exclusion_id not in com_nao]
        ids = [d.exclusion_id for d in drafts]

    # O que já foi enviado alguma vez (mesmo já decidido) continua no carrinho,
    # mas marcado: quem olha precisa saber que aquela venda já foi contestada
    # antes de mandar de novo.
    ja_enviadas = {}
    for c in (Contestation.objects.filter(exclusion_id__in=ids)
              .order_by('exclusion_id', '-created_at')):
        ja_enviadas.setdefault(c.exclusion_id, c)

    scoped_exclusions = _apply_exclusion_scope_for_user(
        _exclusoes().filter(pk__in=ids),
        request.user,
    )
    allowed_ids = set(scoped_exclusions.values_list('pk', flat=True))

    # A situação de cada item, a mesma que a conferência mostra antes de enviar:
    # quem abre o carrinho precisa saber o que vai e o que fica parado, e por quê.
    situacoes = {}
    if ids:
        # Sem a trava dos CNs aqui: o painel da equipe mostra a loja, e o
        # balanço precisa continuar com custo fixo e pequeno.
        linhas, _prontas = _conferir_itens_do_carrinho(request.user, ids, sync_state=sync_state)
        situacoes = {linha['id']: linha['situacao'] for linha in linhas}

    items = []
    for draft in drafts:
        if draft.exclusion_id not in allowed_ids:
            continue
        item = _serialize_cart_draft_item(draft)
        item['situacao'] = situacoes.get(draft.exclusion_id, 'pronta')
        anterior = ja_enviadas.get(draft.exclusion_id)
        if anterior:
            item['ja_enviada'] = {
                'em': timezone.localtime(anterior.created_at).strftime('%d/%m/%Y'),
                'status': anterior.get_status_display(),
            }
        items.append(item)

    resumo = {'total': len(items), 'prontas': 0, 'paradas': {}}
    for item in items:
        if item['situacao'] == 'pronta':
            resumo['prontas'] += 1
        else:
            resumo['paradas'][item['situacao']] = resumo['paradas'].get(item['situacao'], 0) + 1

    return JsonResponse({'success': True, 'items': items, 'resumo': resumo,
                         'removidos_por_ja_contestada': removidos,
                         'removidos_por_nao': removidos_nao})


@login_required
def cart_draft_upsert(request):
    """Cria ou atualiza um item do carrinho no servidor (motivo + anexo)."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    exclusion_id_raw = request.POST.get('exclusion_id')
    reason = (request.POST.get('reason') or '').strip()
    attachment = request.FILES.get('attachment')

    try:
        exclusion_id = int(exclusion_id_raw)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'Registro invalido.'}, status=400)

    scoped_exclusions = _apply_exclusion_scope_for_user(
        _exclusoes().filter(pk=exclusion_id),
        request.user,
    )
    exclusion = scoped_exclusions.first()
    if not exclusion:
        return JsonResponse({'success': False, 'error': 'Registro nao encontrado no seu escopo.'}, status=404)

    # Quem responde as vendas é o gerente (o CN só dá o de acordo nos Não).
    if not equipe.pode_responder(request.user, exclusion):
        return JsonResponse({'success': False,
                             'error': 'Quem responde as vendas é o gerente da loja.'},
                            status=403)

    # Venda respondida "Não": o Sim só entra quando é a pessoa clicando em Sim
    # agora (substituir_nao=1). O carrinho que o navegador ressincroniza sozinho
    # ao abrir a tela não pode desfazer o Não de outra pessoa.
    resposta_nao = RespostaNaoContesta.objects.filter(exclusion=exclusion).first()
    if resposta_nao is not None:
        if request.POST.get('substituir_nao') != '1':
            return JsonResponse({'success': False, 'respondida_nao': True,
                                 'error': 'Esta venda foi respondida como Não. Clique em Sim para trocar a resposta.'},
                                status=409)
        dono_id = equipe.dono_da_venda(exclusion)
        ContestationHistory.objects.create(
            action='nao_desfeito', user=request.user,
            notes=f'Trocado por Sim. Justificativa anterior: {resposta_nao.justificativa}',
            extra_data=equipe.historico_extra(exclusion, dono_id, request.user, trocado_por='sim'))
        resposta_nao.delete()

    draft, _ = ContestationCartDraft.objects.get_or_create(
        user=request.user,
        exclusion=exclusion,
        defaults={'reason': reason},
    )

    # Atualiza somente quando o cliente enviar novos dados.
    if reason:
        draft.reason = reason
    if attachment:
        draft.attachment = attachment
    draft.save()

    return JsonResponse({'success': True, 'item': _serialize_cart_draft_item(draft)})


@login_required
def cart_draft_delete(request):
    """Remove um item especifico do carrinho salvo no servidor."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    exclusion_id_raw = request.POST.get('exclusion_id')
    try:
        exclusion_id = int(exclusion_id_raw)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'Registro invalido.'}, status=400)

    deleted, _ = ContestationCartDraft.objects.filter(user=request.user, exclusion_id=exclusion_id).delete()
    return JsonResponse({'success': True, 'deleted': deleted > 0})


@login_required
def cart_draft_remove_attachment(request):
    """Tira só o anexo de um item do carrinho; a venda e o motivo ficam (26/12/2026)."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    try:
        exclusion_id = int(request.POST.get('exclusion_id'))
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'Registro invalido.'}, status=400)

    draft = ContestationCartDraft.objects.filter(user=request.user, exclusion_id=exclusion_id).first()
    if draft is None or not draft.attachment:
        return JsonResponse({'success': True, 'removido': False})

    arquivo = draft.attachment.name
    armazenamento = draft.attachment.storage
    if draft.reason.strip():
        draft.attachment = None
        draft.save(update_fields=['attachment', 'updated_at'])
    else:                                    # só havia o anexo: não sobra item vazio no carrinho
        draft.delete()
    # A contestação enviada pelo carrinho fica com o mesmo arquivo do rascunho: esse não se apaga.
    if not (Contestation.objects.filter(attachment=arquivo).exists()
            or ContestationCartDraft.objects.filter(attachment=arquivo).exists()):
        try:
            armazenamento.delete(arquivo)
        except Exception:  # noqa: BLE001 — o anexo já saiu do carrinho; o arquivo solto não atrapalha
            logger.warning('Contestação: o arquivo %s saiu do carrinho, mas não foi apagado', arquivo, exc_info=True)
    return JsonResponse({'success': True, 'removido': True})


@login_required
def cart_draft_clear(request):
    """Limpa todos os itens do carrinho salvo no servidor para o usuario atual."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    deleted, _ = ContestationCartDraft.objects.filter(user=request.user).delete()
    return JsonResponse({'success': True, 'deleted': deleted})


@login_required
def cart_draft_sync(request):
    """Sincroniza rascunhos locais com o servidor, reconciliando IDs com vendas existentes."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        payload = {}

    raw_items = payload.get('items') or []
    if not isinstance(raw_items, list):
        return JsonResponse({'success': False, 'error': 'Payload invalido.'}, status=400)

    synced = []
    unresolved = []

    for item in raw_items:
        if not isinstance(item, dict):
            continue

        local_id = item.get('exclusion_id')
        reason = (item.get('reason') or '').strip()
        summary = item.get('summary') or {}
        exclusion = _resolve_exclusion_for_draft_item(request.user, exclusion_id=local_id, summary=summary)

        if not exclusion:
            unresolved.append({'local_id': local_id})
            continue
        # Carrinho antigo não ressuscita venda que já foi respondida "Não".
        if RespostaNaoContesta.objects.filter(exclusion=exclusion).exists():
            unresolved.append({'local_id': local_id, 'motivo': 'respondida_nao'})
            continue
        if not equipe.pode_responder(request.user, exclusion):
            unresolved.append({'local_id': local_id, 'motivo': 'fora_do_escopo'})
            continue

        draft, _ = ContestationCartDraft.objects.get_or_create(
            user=request.user,
            exclusion=exclusion,
            defaults={'reason': reason},
        )

        if reason:
            draft.reason = reason
            draft.save(update_fields=['reason', 'updated_at'])

        synced.append({
            'local_id': local_id,
            'resolved_exclusion_id': exclusion.pk,
            'has_attachment': bool(draft.attachment),
        })

    return JsonResponse({
        'success': True,
        'synced': synced,
        'unresolved': unresolved,
    })


@login_required
def cart_draft_compact(request):
    """Mantem no maximo 44 itens no carrinho, priorizando IDs vindos do cliente."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metodo nao permitido.'}, status=405)

    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissao.'}, status=403)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        payload = {}

    requested_ids = payload.get('ids') or []
    max_items_raw = payload.get('max_items', 44)
    try:
        max_items = int(max_items_raw)
    except (TypeError, ValueError):
        max_items = 44
    max_items = max(1, min(max_items, 200))

    preferred_ids = []
    for raw in requested_ids:
        try:
            rid = int(raw)
        except (TypeError, ValueError):
            continue
        if rid not in preferred_ids:
            preferred_ids.append(rid)

    user_drafts_qs = ContestationCartDraft.objects.filter(user=request.user).order_by('-updated_at', '-id')
    draft_map = {d.exclusion_id: d for d in user_drafts_qs}

    keep_ids = []
    for rid in preferred_ids:
        if rid in draft_map and rid not in keep_ids:
            keep_ids.append(rid)
        if len(keep_ids) >= max_items:
            break

    if len(keep_ids) < max_items:
        for draft in user_drafts_qs:
            rid = draft.exclusion_id
            if rid in keep_ids:
                continue
            keep_ids.append(rid)
            if len(keep_ids) >= max_items:
                break

    existing_ids = list(draft_map.keys())
    keep_set = set(keep_ids)
    delete_ids = [rid for rid in existing_ids if rid not in keep_set]

    deleted_count = 0
    if delete_ids:
        deleted_count, _ = ContestationCartDraft.objects.filter(user=request.user, exclusion_id__in=delete_ids).delete()

    return JsonResponse({
        'success': True,
        'kept': len(keep_ids),
        'deleted': deleted_count,
        'keep_ids': keep_ids,
    })


@login_required
def create_contestation(request, exclusion_id):
    """Cria uma nova contestação para um registro de exclusão."""
    if not _can_create_contestations(request.user):
        messages.error(request, 'Sem permissão para contestar.')
        return redirect('contestacao:exclusion_list')

    sync_state = _get_sync_window_state(request.user)
    if sync_state['is_blocked']:
        if sync_state['has_sync']:
            messages.error(request, 'O prazo de contestação terminou. Sincronize a planilha ou peça ao SUPERADMIN para estender a data.')
        else:
            messages.error(request, 'É necessário sincronizar a planilha antes de criar novas contestações.')
        return redirect('contestacao:exclusion_list')

    exclusion = get_object_or_404(ExclusionRecord, pk=exclusion_id)

    # Verificar se já existe contestação em andamento no ciclo atual (última sincronização).
    existing = Contestation.objects.filter(exclusion=exclusion).filter(
        _open_contestation_filter(sync_state['last_sync_at'])
    ).first()
    if existing:
        messages.warning(request, 'Já existe uma contestação em andamento para este registro.')
        return redirect('contestacao:exclusion_list')

    if request.method == 'POST':
        reason = request.POST.get('reason', '').strip()
        attachment = request.FILES.get('attachment')
        # A mesma trava do envio em lote: este caminho antigo não pode ser a
        # porta dos fundos dela.
        trava = (equipe.trava_do_envio(request.user, _get_latest_sync_batch(),
                                       respondidas_agora=[exclusion.pk]) if reason else None)
        if not reason:
            messages.error(request, 'Informe o motivo da contestação.')
        elif trava and exclusion.filial in trava['filiais']:
            faltam = next(loja['faltam'] for loja in trava['lojas'] if loja['filial'] == exclusion.filial)
            messages.error(request, (
                f'Envio travado: a loja {exclusion.filial} ainda tem {faltam} venda(s) sem resposta. '
                'Responda todas com Sim ou Não antes de enviar.'))
            return redirect(reverse('contestacao:exclusion_list') + '?sem_resposta=1')
        else:
            dono_id = equipe.dono_da_venda(exclusion)
            c = Contestation.objects.create(
                exclusion=exclusion,
                requester_id=dono_id or request.user.pk,
                reason=reason,
                attachment=attachment,
                preenchido_por=request.user,
                enviado_por=request.user,
            )
            ContestationHistory.objects.create(
                contestation=c,
                action='created',
                user=request.user,
                notes=reason,
                extra_data=equipe.historico_extra(exclusion, dono_id, request.user,
                                                  enviado_por_id=request.user.pk),
            )
            messages.success(request, f'Contestação #{c.pk} criada com sucesso!')
            return redirect('contestacao:my_contestations')

    return render(request, 'contestacao/create_contestation.html', {'exclusion': exclusion})


# Itens por pedido no envio do carrinho. Não é limite de negócio: é para o
# envio ir em pedaços pequenos, que não estouram o tempo do proxy nem o tamanho
# do corpo — era um POST único com todas as fotos que dava "erro de conexão".
LOTE_CARRINHO = 5

_MSG_SO_GERENTE_ENVIA = ('Quem responde e envia as contestações é o gerente da loja. '
                         'Você dá o de acordo nas vendas que ele marcar como Não.')


def _conferir_itens_do_carrinho(user, ids, com_arquivo_local=(), sync_state=None,
                                da_loja=False):
    """Como está cada item do carrinho, antes de enviar.

    Devolve (linhas, prontas). Cada linha diz a situação daquele item:
    pronta, sem_motivo, sem_evidencia, ja_contestada, fora_do_escopo,
    nao_encontrada ou respondida_nao — para a tela poder dizer exatamente o que
    não vai passar, em vez de o item sumir no meio do envio.

    ``da_loja``: o envio do gerente — vale o carrinho de qualquer pessoa da loja
    (o dele, o de outro gerente), não só o de quem confere. O envio não espera
    os de acordo dos CNs nos Não (pedido de 23/11/2026).
    """
    sync_state = sync_state or _get_sync_window_state(user)
    ids = [i for i in dict.fromkeys(ids) if i]
    com_arquivo_local = {int(i) for i in com_arquivo_local if str(i).isdigit()}

    no_escopo = {
        e.pk: e for e in _apply_exclusion_scope_for_user(_exclusoes().filter(pk__in=ids), user)
    }
    if da_loja:
        todos = {}
        for d in ContestationCartDraft.objects.filter(exclusion_id__in=ids):
            todos.setdefault(d.exclusion_id, []).append(d)
        rascunhos = {}
        for eid in ids:
            escolhido = equipe.rascunho_para_envio(eid, todos, user.pk, None)
            rascunhos[eid] = escolhido or next(iter(todos.get(eid, [])), None)
    else:
        rascunhos = {
            d.exclusion_id: d
            for d in ContestationCartDraft.objects.filter(user=user, exclusion_id__in=ids)
        }
    ja_contestadas = set(
        Contestation.objects.filter(exclusion_id__in=ids)
        .filter(_open_contestation_filter(sync_state['last_sync_at']))
        .values_list('exclusion_id', flat=True)
    )
    com_nao = set(RespostaNaoContesta.objects.filter(exclusion_id__in=ids)
                  .values_list('exclusion_id', flat=True))

    linhas, prontas = [], []
    for eid in ids:
        rascunho = rascunhos.get(eid)
        venda = no_escopo.get(eid)
        if venda is None:
            situacao = 'fora_do_escopo' if ExclusionRecord.objects.filter(pk=eid).exists() else 'nao_encontrada'
        elif eid in ja_contestadas:
            situacao = 'ja_contestada'
        elif eid in com_nao and not (rascunho and rascunho.reason.strip() and rascunho.attachment):
            situacao = 'respondida_nao'
        elif not (rascunho and rascunho.reason.strip()):
            situacao = 'sem_motivo'
        elif not ((rascunho and rascunho.attachment) or eid in com_arquivo_local):
            situacao = 'sem_evidencia'
        else:
            situacao = 'pronta'
            prontas.append(eid)
        linhas.append({
            'id': eid,
            'situacao': situacao,
            'vendedor': venda.vendedor if venda else '',
            'filial': venda.filial if venda else '',
            'valor': f'R$ {venda.receita:.2f}' if venda else '',
        })
    return linhas, prontas


def _aplicar_trava(linhas, prontas, trava):
    """Tira das prontas as vendas de loja travada (``equipe.trava_do_envio``):
    a linha passa a dizer ``loja_com_pendencia``. Só a venda pronta muda — a
    que já não ia (sem motivo, fora do escopo...) continua com o motivo dela."""
    travadas = trava['filiais'] if trava else set()
    if not travadas:
        return linhas, prontas
    barradas = set()
    for linha in linhas:
        if linha['situacao'] == 'pronta' and linha['filial'] in travadas:
            linha['situacao'] = 'loja_com_pendencia'
            barradas.add(linha['id'])
    return linhas, [eid for eid in prontas if eid not in barradas]


@login_required
@require_POST
def cart_check(request):
    """Dupla conferência: o que do carrinho está pronto para virar contestação.

    A tela chama isto ANTES de enviar. Assim o usuário vê "38 de 40 prontas" e
    o que falta em cada uma das outras duas, em vez de mandar 40 e descobrir
    depois — ou nunca — que chegaram 38.

    Com ``{"loja": true}`` é a conferência do envio do gerente: os ids saem do
    servidor — toda venda da loja (das lojas dele) que está num carrinho com
    motivo e evidência, de quem for.

    A trava do envio (pedido de 23/11/2026): enquanto a loja tiver venda sem
    Sim nem Não, nada dela vai — as prontas voltam como ``loja_com_pendencia``
    e ``trava`` diz quantas e quais faltam. A gestão central não tem trava.
    """
    if not _can_create_contestations(request.user):
        return JsonResponse({'success': False, 'error': _MSG_SO_GERENTE_ENVIA}, status=403)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        payload = {}

    ids = []
    for raw in (payload.get('ids') or []):
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue

    sync_state = _get_sync_window_state(request.user)
    if sync_state['is_blocked']:
        return JsonResponse({
            'success': False,
            'error': ('O prazo de contestação terminou. Sincronize a planilha '
                      'para liberar novas contestações.' if sync_state['has_sync']
                      else 'É necessário sincronizar a planilha antes de criar novas contestações.'),
        }, status=400)

    da_loja = bool(payload.get('loja'))
    lojas = []
    lote = _get_latest_sync_batch()
    trava = None
    if da_loja:
        escopo = (list(_apply_exclusion_scope_for_user(_exclusoes().filter(sync_batch=lote), request.user)
                       .values_list('pk', 'filial'))
                  if lote is not None else [])
        estado = equipe.estado_das_lojas(lote, {f for _, f in escopo})
        trava = equipe.trava_do_envio(request.user, lote, lojas=estado, escopo=escopo)
        no_escopo = {pk for pk, _ in escopo}
        # Loja travada nem entra na conferência: a trava diz o que falta nela.
        ids = [eid for f in sorted(estado) if f not in trava['filiais']
               for eid in estado[f]['ids_para_enviar'] if eid in no_escopo]
        lojas = [{'filial': f, 'faltam': estado[f]['faltam'], 'travada': f in trava['filiais'],
                  'cn_aguardando': estado[f]['cn_aguardando'], 'cn_discorda': estado[f]['cn_discorda']}
                 for f in sorted(estado)]

    linhas, prontas = _conferir_itens_do_carrinho(
        request.user, ids, payload.get('com_arquivo_local') or [], sync_state,
        da_loja=da_loja)
    if trava is None:
        # O carrinho de quem confere: o que ele está mandando agora (pronto)
        # já conta como respondido.
        trava = equipe.trava_do_envio(request.user, lote, respondidas_agora=prontas)
    linhas, prontas = _aplicar_trava(linhas, prontas, trava)
    return JsonResponse({
        'success': True,
        'total': len(linhas),
        'prontas': prontas,
        'itens': linhas,
        'lote': LOTE_CARRINHO,
        'lojas': lojas,
        'trava': equipe.trava_para_json(equipe.detalhar_trava(trava)),
    })


@login_required
def bulk_create_contestation(request):
    """Cria contestações em lote — do rascunho salvo no servidor ou do FormData.

    Duas formas de chamar:

    - JSON ``{"ids": [...]}`` — o caminho novo: motivo e evidência já estão no
      rascunho do servidor, então o pedido é pequeno e vai em pedaços;
    - FormData ``count``/``exclusion_id_i``/``reason_i``/``file_i`` — o caminho
      antigo, que ainda funciona.

    Em ambos, a resposta diz **item a item** o que entrou e o que ficou de
    fora, com o motivo. Antes ela só dizia quantas foram criadas: item sem
    evidência sumia calado, e o carrinho era apagado como se tudo tivesse ido.

    Quem responde e envia é o gerente (``can_create``; fluxo de 23/11/2026).
    O rascunho que vale pode ser o de qualquer pessoa da loja
    (``equipe.rascunho_para_envio``), a contestação fica no nome do CN dono da
    venda e guarda quem preencheu e quem enviou. O envio não espera os de
    acordo dos CNs nos Não — mas espera a loja: venda de loja com alguma venda
    ainda sem Sim nem Não volta como ``loja_com_pendencia`` (``equipe.trava_do_envio``;
    a gestão central não tem trava).
    """
    if not _can_create_contestations(request.user):
        return JsonResponse({'success': False, 'error': _MSG_SO_GERENTE_ENVIA}, status=403)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método não permitido.'}, status=405)

    sync_state = _get_sync_window_state(request.user)
    if sync_state['is_blocked']:
        if sync_state['has_sync']:
            error_msg = 'O prazo de contestação terminou. Sincronize a planilha ou peça ao SUPERADMIN para estender a data.'
        else:
            error_msg = 'É necessário sincronizar a planilha antes de criar novas contestações.'
        return JsonResponse({'success': False, 'error': error_msg}, status=400)

    enviados = []            # [(id, motivo_do_formulario, arquivo_do_formulario)]
    if (request.content_type or '').startswith('application/json'):
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except Exception:
            return JsonResponse({'success': False, 'error': 'Dados inválidos.'}, status=400)
        for raw in (payload.get('ids') or []):
            try:
                enviados.append((int(raw), '', None))
            except (TypeError, ValueError):
                continue
    else:
        try:
            count = int(request.POST.get('count', 0))
        except (ValueError, TypeError):
            return JsonResponse({'success': False, 'error': 'Dados inválidos.'}, status=400)
        if count <= 0:
            return JsonResponse({'success': False, 'error': 'Nenhum item enviado.'}, status=400)
        for i in range(count):
            eid = request.POST.get(f'exclusion_id_{i}')
            if not eid:
                continue
            try:
                eid_int = int(eid)
            except (TypeError, ValueError):
                continue
            enviados.append((eid_int,
                             request.POST.get(f'reason_{i}', '').strip(),
                             request.FILES.get(f'file_{i}')))

    # Sem repetir id: o mesmo item mandado duas vezes vira uma contestação só.
    vistos, itens = set(), []
    for eid, motivo, arquivo in enviados:
        if eid in vistos:
            continue
        vistos.add(eid)
        itens.append({'exclusion_id': eid, 'reason': motivo, 'attachment': arquivo})

    if not itens:
        return JsonResponse({'success': False, 'error': 'Nenhum item enviado.'}, status=400)

    exclusion_ids = [item['exclusion_id'] for item in itens]
    exclusions_by_id = {
        e.pk: e for e in _apply_exclusion_scope_for_user(
            _exclusoes().filter(pk__in=exclusion_ids), request.user)
    }
    # Os carrinhos de todo mundo para estas vendas: o do CN, o do gerente...
    rascunhos_por_venda = {}
    for d in ContestationCartDraft.objects.filter(exclusion_id__in=exclusion_ids).select_related('user'):
        rascunhos_por_venda.setdefault(d.exclusion_id, []).append(d)
    proprios = {d.exclusion_id: d for lista in rascunhos_por_venda.values() for d in lista
                if d.user_id == request.user.pk}
    com_nao = set(RespostaNaoContesta.objects.filter(exclusion_id__in=exclusion_ids)
                  .values_list('exclusion_id', flat=True))
    lote_atual = _get_latest_sync_batch()
    donos = equipe.donos_para(lote_atual, {(e.filial, e.vendedor) for e in exclusions_by_id.values()})

    # Já contestadas no ciclo corrente (a partir da última sincronização).
    already_contested = set(
        Contestation.objects.filter(exclusion_id__in=exclusion_ids)
        .filter(_open_contestation_filter(sync_state['last_sync_at']))
        .values_list('exclusion_id', flat=True)
    )

    created_ids = []
    ignoradas = []
    # Primeiro decide o que cada item seria (sem criar nada): a trava do envio
    # precisa saber quais vendas este pedido já está respondendo com Sim.
    decididos = []
    for item in itens:
        eid = item['exclusion_id']
        exclusion = exclusions_by_id.get(eid)
        dono_id = donos.get((exclusion.filial, exclusion.vendedor)) if exclusion else None
        # O rascunho do servidor é a fonte de verdade: o formulário só
        # sobrescreve quando traz coisa nova. Era aqui que o item se perdia —
        # sem o sinalizador `use_server_file`, o anexo já salvo era ignorado e
        # a venda sumia do envio sem ninguém saber.
        rascunho = (equipe.rascunho_para_envio(eid, rascunhos_por_venda, request.user.pk, dono_id)
                    or proprios.get(eid))
        reason = item['reason'] or (rascunho.reason.strip() if rascunho else '')
        attachment = item['attachment'] or (rascunho.attachment if (rascunho and rascunho.attachment) else None)
        # Quem escreveu o motivo e anexou: o dono do carrinho usado, ou quem
        # mandou pelo formulário.
        if item['reason'] or item['attachment'] or rascunho is None:
            preenchido_por = request.user
        else:
            preenchido_por = rascunho.user

        motivo = None
        if exclusion is None:
            motivo = 'fora_do_escopo'
        elif eid in already_contested:
            motivo = 'ja_contestada'
        elif not reason:
            motivo = 'respondida_nao' if eid in com_nao else 'sem_motivo'
        elif not attachment:
            motivo = 'sem_evidencia'
        elif eid in com_nao and not (item['reason'] or rascunho):
            motivo = 'respondida_nao'
        decididos.append((eid, exclusion, dono_id, reason, attachment, preenchido_por, motivo))

    # A trava do envio (pedido de 23/11/2026): loja com venda sem Sim nem Não
    # não envia nada — nem pelo JavaScript, nem por pedido feito à mão.
    aptos = [d[0] for d in decididos if d[6] is None]
    trava = equipe.trava_do_envio(request.user, lote_atual, respondidas_agora=aptos) if aptos else None
    travadas = trava['filiais'] if trava else set()

    for eid, exclusion, dono_id, reason, attachment, preenchido_por, motivo in decididos:
        if motivo is None and exclusion.filial in travadas:
            motivo = 'loja_com_pendencia'
        if motivo:
            ignoradas.append({'id': eid, 'motivo': motivo})
            continue

        # Dois envios ao mesmo tempo (o gerente e o supervisor, ou o mesmo
        # pedaço reenviado depois de um "erro de conexão") não podem criar
        # duas: a venda fica travada enquanto confere e cria.
        with transaction.atomic():
            ExclusionRecord.objects.select_for_update().filter(pk=eid).first()
            if (Contestation.objects.filter(exclusion_id=eid)
                    .filter(_open_contestation_filter(sync_state['last_sync_at'])).exists()):
                ignoradas.append({'id': eid, 'motivo': 'ja_contestada'})
                already_contested.add(eid)
                continue
            c = Contestation.objects.create(
                exclusion=exclusion,
                # A contestação é do CN dono da venda. Sem CN no portal, fica com
                # quem preencheu — que era quem sempre aparecia aqui.
                requester_id=dono_id or preenchido_por.pk,
                reason=reason,
                attachment=attachment,
                preenchido_por=preenchido_por,
                enviado_por=request.user,
            )
            ContestationHistory.objects.create(
                contestation=c,
                action='created',
                user=request.user,
                notes=reason,
                extra_data=equipe.historico_extra(
                    exclusion, dono_id, preenchido_por, bulk=True,
                    enviado_por_id=request.user.pk,
                    enviado_por_nome=request.user.get_full_name() or request.user.username),
            )
        created_ids.append(eid)
        already_contested.add(eid)

    # Só sai do carrinho o que virou contestação de verdade. O que ficou de
    # fora continua lá, com motivo e anexo, para a pessoa resolver e reenviar.
    # Sai do carrinho de todo mundo: a venda já está em contestação.
    if created_ids:
        ContestationCartDraft.objects.filter(exclusion_id__in=created_ids).delete()

    resposta = {
        'success': True,
        'created': len(created_ids),
        'criadas': created_ids,
        'ignoradas': ignoradas,
        'enviadas': len(itens),
    }
    if travadas:
        resposta['trava'] = equipe.trava_para_json(equipe.detalhar_trava(trava))
    return JsonResponse(resposta)


def _venda_do_ciclo_para_responder(request, exclusion_id):
    """A venda (do lote atual, no escopo da pessoa) ou a resposta de erro pronta."""
    sync_state = _get_sync_window_state(request.user)
    if sync_state['is_blocked']:
        return None, JsonResponse({'success': False, 'error': (
            'O prazo de contestação terminou.' if sync_state['has_sync']
            else 'É necessário sincronizar a planilha antes de responder.')}, status=400)
    lote = _get_latest_sync_batch()
    venda = None
    if lote is not None:
        venda = _apply_exclusion_scope_for_user(
            _exclusoes().filter(pk=exclusion_id, sync_batch=lote), request.user).first()
    if venda is None:
        return None, JsonResponse({'success': False, 'error': 'Venda não encontrada no seu escopo.'}, status=404)
    if not equipe.pode_responder(request.user, venda):
        return None, JsonResponse({'success': False,
                                   'error': 'Quem responde as vendas é o gerente da loja.'},
                                  status=403)
    return venda, None


@login_required
@require_POST
def responder_nao(request, exclusion_id):
    """O gerente responde "Não" a uma venda: ela não vai ser contestada, e a
    justificativa é obrigatória. Vale para a loja toda (uma resposta por venda)
    e tira a venda do carrinho de quem a tinha — a resposta mais nova é esta.

    O CN dono da venda passa a ter 24 h para dar o de acordo (ou discordar);
    mudar a justificativa reabre o prazo, porque o CN concordou com outra."""
    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissão.'}, status=403)
    venda, erro = _venda_do_ciclo_para_responder(request, exclusion_id)
    if erro is not None:
        return erro

    justificativa = ' '.join((request.POST.get('justificativa') or '').split())
    if len(justificativa) < equipe.MIN_JUSTIFICATIVA:
        return JsonResponse({'success': False, 'campo': 'justificativa',
                             'error': f'Escreva a justificativa do Não (pelo menos {equipe.MIN_JUSTIFICATIVA} letras).'},
                            status=400)
    if Contestation.objects.filter(exclusion=venda).exists():
        return JsonResponse({'success': False, 'error': 'Esta venda já virou contestação.'}, status=409)

    dono_id = equipe.dono_da_venda(venda)
    with transaction.atomic():
        anterior = RespostaNaoContesta.objects.select_for_update().filter(exclusion=venda).first()
        tirados = list(ContestationCartDraft.objects.filter(exclusion=venda)
                       .values_list('user_id', flat=True))
        ContestationCartDraft.objects.filter(exclusion=venda).delete()
        situacao_cn, prazo_cn = equipe.situacao_cn_inicial(dono_id, request.user)
        mesma = (anterior is not None and anterior.justificativa == justificativa
                 and anterior.cn_id == dono_id)
        if mesma:
            # Clicou de novo com o mesmo texto: o de acordo do CN continua valendo.
            resposta = anterior
        else:
            resposta, _criada = RespostaNaoContesta.objects.update_or_create(
                exclusion=venda,
                defaults={'justificativa': justificativa, 'cn_id': dono_id,
                          'preenchido_por': request.user,
                          'situacao_cn': situacao_cn, 'prazo_cn': prazo_cn,
                          'cn_respondido_em': None, 'cn_respondido_por': None, 'cn_motivo': '',
                          'gerente_resposta': '', 'mantido_em': None, 'mantido_por': None})
        ContestationHistory.objects.create(
            action='nao_contesta', user=request.user, notes=justificativa,
            extra_data=equipe.historico_extra(
                venda, dono_id, request.user,
                justificativa_anterior=anterior.justificativa if anterior else '',
                tirada_do_carrinho_de=tirados,
                prazo_cn=resposta.prazo_cn.isoformat() if resposta.prazo_cn else ''))
    # Loja com o de acordo direto nesta rodada (equipe.DE_ACORDO_DIRETO): já sai de acordo, sem esperar as 24 h.
    if equipe.expirar_prazos(ids=[venda.pk]):
        resposta.refresh_from_db()
    return JsonResponse({
        'success': True,
        'exclusion_id': venda.pk,
        'justificativa': resposta.justificativa,
        'preenchido_por': request.user.get_full_name() or request.user.username,
        'em_nome_do_cn': dono_id != request.user.pk,
        'situacao_cn': resposta.situacao_cn,
        'situacao_cn_rotulo': resposta.rotulo_cn,
        'prazo_cn': (timezone.localtime(resposta.prazo_cn).strftime('%d/%m %H:%M')
                     if resposta.prazo_cn else ''),
    })


@login_required
@require_POST
def desfazer_nao(request, exclusion_id):
    """Volta a venda para "sem resposta" (o Não sai, com registro no histórico)."""
    if not _can_access_contestation_module(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissão.'}, status=403)
    venda, erro = _venda_do_ciclo_para_responder(request, exclusion_id)
    if erro is not None:
        return erro
    resposta = RespostaNaoContesta.objects.filter(exclusion=venda).first()
    if resposta is None:
        return JsonResponse({'success': True, 'exclusion_id': venda.pk, 'desfeito': False})
    ContestationHistory.objects.create(
        action='nao_desfeito', user=request.user,
        notes=f'Justificativa anterior: {resposta.justificativa}',
        extra_data=equipe.historico_extra(venda, equipe.dono_da_venda(venda), request.user))
    resposta.delete()
    return JsonResponse({'success': True, 'exclusion_id': venda.pk, 'desfeito': True})


def _voltar_para_lista(request):
    destino = request.POST.get('next') or ''
    if destino.startswith('/contestacao/') and not destino.startswith('//'):
        return redirect(destino)
    return redirect('contestacao:exclusion_list')


@login_required
@require_POST
def cn_de_acordo_nao(request, exclusion_id):
    """O CN responde ao Não que o gerente deu numa venda dele: de acordo, ou
    discordo (com o motivo — a venda volta para o gerente decidir).

    Só o CN dono da venda e só dentro das 24 h; depois disso o de acordo já
    foi automático ("De acordo automático por prazo expirado")."""
    equipe.expirar_prazos(ids=[exclusion_id])
    resposta = (RespostaNaoContesta.objects.select_related('exclusion')
                .filter(exclusion_id=exclusion_id).first())
    if resposta is None:
        messages.error(request, 'Esta venda não tem mais o Não do gerente.')
        return _voltar_para_lista(request)
    acao = request.POST.get('acao')
    pelo_cn = resposta.cn_id != request.user.pk
    if pelo_cn and not (acao == 'de_acordo' and equipe.da_de_acordo_pelo_cn(request.user)):
        messages.error(request, 'Só o CN dono da venda (ou o SUPERADMIN, pelo CN) dá o de acordo no Não.')
        return _voltar_para_lista(request)
    if resposta.situacao_cn == RespostaNaoContesta.AUTOMATICO:
        messages.warning(request, f'{equipe.ROTULO_DIRETO}.' if resposta.automatico_direto
                         else f'O prazo passou: {equipe.ROTULO_AUTOMATICO.lower()}.')
        return _voltar_para_lista(request)
    if not equipe.pode_dar_de_acordo_no_nao(request.user, resposta, acao or 'de_acordo'):
        messages.info(request, 'Este Não já foi respondido.' if pelo_cn else 'Você já respondeu este Não.')
        return _voltar_para_lista(request)

    motivo = ' '.join((request.POST.get('motivo') or '').split())
    if acao not in ('de_acordo', 'discorda'):
        messages.error(request, 'Escolha "De acordo" ou "Discordo".')
        return _voltar_para_lista(request)
    if acao == 'discorda' and len(motivo) < equipe.MIN_JUSTIFICATIVA:
        messages.error(request, f'Diga por que discorda do Não (pelo menos {equipe.MIN_JUSTIFICATIVA} letras).')
        return _voltar_para_lista(request)

    venda = resposta.exclusion
    with transaction.atomic():
        r = (RespostaNaoContesta.objects.select_for_update()
             .filter(pk=resposta.pk, situacao_cn=RespostaNaoContesta.AGUARDANDO).first())
        if r is None:
            messages.info(request, 'Este Não já foi respondido.')
            return _voltar_para_lista(request)
        r.situacao_cn = RespostaNaoContesta.DE_ACORDO if acao == 'de_acordo' else RespostaNaoContesta.DISCORDA
        r.cn_respondido_em = timezone.now()
        r.cn_respondido_por = request.user
        r.cn_motivo = motivo if acao == 'discorda' else ''
        r.save(update_fields=['situacao_cn', 'cn_respondido_em', 'cn_respondido_por', 'cn_motivo',
                              'atualizado_em'])
        ContestationHistory.objects.create(
            action='cn_de_acordo' if acao == 'de_acordo' else 'cn_discorda',
            user=request.user, notes=motivo,
            extra_data=equipe.historico_extra(venda, r.cn_id, request.user,
                                              justificativa_do_gerente=r.justificativa,
                                              gerente_id=r.preenchido_por_id))
    if acao == 'de_acordo':
        messages.success(request, f'De acordo registrado{" pelo CN" if pelo_cn else ""} na venda de '
                                  f'{venda.nome_cliente or venda.pk}.')
    else:
        messages.success(request, 'Discordância registrada. A venda voltou para o gerente decidir.')
    return _voltar_para_lista(request)


@login_required
@require_POST
def manter_nao(request, exclusion_id):
    """O gerente responde à discordância do CN mantendo o Não (com a resposta
    dele). Para contestar, ele clica em Sim na venda: o Não sai e vai para o
    carrinho, como qualquer Sim."""
    if not _can_access_contestation_module(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('home')
    resposta = (RespostaNaoContesta.objects.select_related('exclusion')
                .filter(exclusion_id=exclusion_id).first())
    if resposta is None or not equipe.pode_responder(request.user, resposta.exclusion):
        messages.error(request, 'Só o gerente da loja decide a discordância do CN.')
        return _voltar_para_lista(request)
    if resposta.situacao_cn != RespostaNaoContesta.DISCORDA:
        messages.info(request, 'Esta venda não está com discordância do CN.')
        return _voltar_para_lista(request)
    texto = ' '.join((request.POST.get('resposta') or '').split())
    if len(texto) < equipe.MIN_JUSTIFICATIVA:
        messages.error(request, f'Responda ao CN por que o Não fica (pelo menos {equipe.MIN_JUSTIFICATIVA} letras).')
        return _voltar_para_lista(request)
    venda = resposta.exclusion
    with transaction.atomic():
        r = (RespostaNaoContesta.objects.select_for_update()
             .filter(pk=resposta.pk, situacao_cn=RespostaNaoContesta.DISCORDA).first())
        if r is None:
            messages.info(request, 'Esta discordância já foi decidida.')
            return _voltar_para_lista(request)
        r.situacao_cn = RespostaNaoContesta.MANTIDO
        r.gerente_resposta = texto
        r.mantido_em = timezone.now()
        r.mantido_por = request.user
        r.save(update_fields=['situacao_cn', 'gerente_resposta', 'mantido_em', 'mantido_por',
                              'atualizado_em'])
        ContestationHistory.objects.create(
            action='nao_mantido', user=request.user, notes=texto,
            extra_data=equipe.historico_extra(venda, r.cn_id, request.user,
                                              motivo_do_cn=r.cn_motivo))
    messages.success(request, 'Não mantido. O CN vê a sua resposta.')
    return _voltar_para_lista(request)


@login_required
def my_contestations(request):
    """Minhas contestações (criadas por mim) ou todas visíveis por setor."""
    so_cn = not _can_create_contestations(request.user)
    if so_cn and not equipe.e_cn(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('home')

    qs = Contestation.objects.select_related('exclusion', 'requester', 'reviewed_by')
    rank = HIERARCHY_RANK.get(request.user.hierarchy, 0)

    if so_cn:
        # O CN vê as contestações das vendas dele (o gerente enviou por ele).
        qs = qs.filter(requester=request.user)
    elif rank >= HIERARCHY_RANK['SUPERADMIN'] or _has_global_contestation_access(request.user):
        pass  # vê tudo
    else:
        # Admin+ ou PADRAO veem contestações de seus setores
        user_sectors = list(request.user.sectors.values_list('name', flat=True))
        if request.user.sector:
            user_sectors.append(request.user.sector.name)
        
        if user_sectors:
            # Filtrar contestações cuja filial bate com algum setor do usuário
            matching_ids = []
            for record in qs:
                if _match_sector_to_filial(user_sectors, record.exclusion.filial):
                    matching_ids.append(record.id)
            qs = qs.filter(id__in=matching_ids) if matching_ids else qs.filter(requester=request.user)
        else:
            qs = qs.filter(requester=request.user)

    status_filter = request.GET.get('status', '')
    if status_filter == 'rejected_pending':
        qs = qs.filter(status='rejected', confirmed_by__isnull=True)
    elif status_filter:
        qs = qs.filter(status=status_filter)

    contestations = list(qs.select_related('preenchido_por', 'enviado_por')[:100])
    marcar_de_acordo(contestations, request.user)
    context = {
        'contestations': contestations,
        'so_cn': so_cn,
        'status_filter': status_filter,
        'can_manage': _can_manage_contestations(request.user),
    }
    return render(request, 'contestacao/my_contestations.html', context)


def _pode_dar_de_acordo(contestacao, user, no_escopo=None):
    """Depois do parecer do gestor, o de acordo (ou o "Negar", que questiona o
    time de conferência de vendas) é só do gerente — pedido de 23/11/2026. O
    CN dono da venda vê o parecer, mas não responde.

    Vale o gerente que enviou e qualquer gerente da loja da venda (quem enviou
    pode ter saído). ``no_escopo``: conjunto de exclusion_id já conferidos, para
    a lista não consultar o escopo uma vez por contestação."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if not _can_create_contestations(user):
        return False
    if user.pk == contestacao.enviado_por_id:
        return True
    if contestacao.enviado_por_id is None and user.pk == contestacao.requester_id:
        return True             # contestação de antes do fluxo por equipe: o gerente pedia
    if no_escopo is not None:
        return contestacao.exclusion_id in no_escopo
    return _apply_exclusion_scope_for_user(
        ExclusionRecord.objects.filter(pk=contestacao.exclusion_id), user).exists()


def marcar_de_acordo(contestacoes, user):
    """Põe ``de_acordo_meu`` em cada contestação da lista (uma consulta de escopo só)."""
    pendentes = [c for c in contestacoes if c.status in ('accepted', 'rejected')]
    no_escopo = set()
    if pendentes and _can_create_contestations(user):
        no_escopo = set(_apply_exclusion_scope_for_user(
            ExclusionRecord.objects.filter(pk__in={c.exclusion_id for c in pendentes}), user)
            .values_list('pk', flat=True))
    for c in contestacoes:
        c.de_acordo_meu = (c.status in ('accepted', 'rejected')
                           and _pode_dar_de_acordo(c, user, no_escopo))


@login_required
def manage_contestations(request):
    """Lista de contestações para análise (ADMIN/SUPERADMIN)."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para gerenciar contestações.')
        return redirect('contestacao:my_contestations')

    base_qs = Contestation.objects.select_related('exclusion', 'requester', 'reviewed_by', 'confirmed_by')

    rank = HIERARCHY_RANK.get(request.user.hierarchy, 0)
    can_view_all_scope = _can_view_all_contestation_scope(request.user)
    if not can_view_all_scope:
        user_sectors = list(request.user.sectors.values_list('name', flat=True))
        if request.user.sector:
            user_sectors.append(request.user.sector.name)
        if user_sectors:
            # Filtrar contestações cuja filial bate com algum setor do usuário
            matching_ids = []
            for record in base_qs:
                if _match_sector_to_filial(user_sectors, record.exclusion.filial):
                    matching_ids.append(record.id)
            base_qs = base_qs.filter(id__in=matching_ids) if matching_ids else base_qs.none()
        else:
            base_qs = base_qs.none()

    # Filtro de status
    status_filter = request.GET.get('status', 'pending')

    # Mostrar apenas contestações da rodada corrente por padrão; com ?antigas=1,
    # somente as anteriores (o que é a rodada: ``_rodada_atual``).
    last_sync_at = _get_last_sync_at()
    rodada = _rodada_atual(last_sync_at)
    extrair = extracao.opcoes(base_qs, rodada)

    show_old = request.GET.get('antigas') == '1'
    old_contestations_count = 0
    if rodada is not None:
        if show_old:
            base_qs = base_qs.exclude(rodada)
        else:
            old_contestations_count = base_qs.exclude(rodada).count()
            base_qs = base_qs.filter(rodada)

    # Filtro por mês de abertura (aplicado apenas em "todas").
    # Quando "Todas" está selecionado e nenhum mês foi informado, usa o mês corrente
    # como padrão para evitar listar todo o histórico.
    opened_month_filter = request.GET.get('opened_month', '').strip()
    if status_filter == '' and not opened_month_filter and 'opened_month' not in request.GET:
        opened_month_filter = timezone.localdate().strftime('%Y-%m')
    if status_filter == '' and opened_month_filter:
        try:
            opened_month_date = datetime.datetime.strptime(opened_month_filter, '%Y-%m').date()
            base_qs = base_qs.filter(
                created_at__year=opened_month_date.year,
                created_at__month=opened_month_date.month,
            )
        except ValueError:
            opened_month_filter = ''

    # Filtro de loja/filial
    filial_filter = request.GET.get('filial', '').strip()
    if filial_filter:
        base_qs = base_qs.filter(exclusion__filial__iexact=filial_filter)

    qs = base_qs
    if status_filter == 'awaiting_manager':
        qs = qs.filter(status='rejected', confirmed_by__isnull=True)
    elif status_filter:
        qs = qs.filter(status=status_filter)

    sector_card_statuses = {'', 'pending', 'awaiting_manager', 'confirmed', 'rejected', 'denied'}

    # Para os status com cards de setor, listar apenas quando setor for selecionado.
    selected_sector = request.GET.get('setor', '').strip()
    sector_cards_enabled = status_filter in sector_card_statuses
    sector_cards_base_qs = qs
    pending_sector_cards_data = []

    if sector_cards_enabled:
        pending_sector_cards = (
            sector_cards_base_qs
            .values('exclusion__filial')
            .annotate(total=Count('id'), earliest=Min('created_at'))
            .order_by('earliest', 'exclusion__filial')
        )

        now = timezone.now()
        for item in pending_sector_cards:
            earliest = item.get('earliest')
            deadline = None
            remaining_seconds = 0
            remaining_label = ''
            is_expired = False

            if status_filter == 'pending' and earliest:
                deadline = earliest + timezone.timedelta(days=SECTOR_PENDING_DEADLINE_DAYS)
                remaining_seconds = int((deadline - now).total_seconds())
                remaining_label = _format_remaining_duration(remaining_seconds) if remaining_seconds > 0 else 'Expirado'
                is_expired = remaining_seconds <= 0

            pending_sector_cards_data.append({
                'exclusion__filial': item.get('exclusion__filial'),
                'total': item.get('total', 0),
                'earliest': earliest,
                'deadline': deadline,
                'remaining_seconds': max(remaining_seconds, 0),
                'remaining_label': remaining_label,
                'is_expired': is_expired,
            })

    if sector_cards_enabled:
        if selected_sector:
            qs = qs.filter(exclusion__filial__iexact=selected_sector)
        else:
            qs = qs.none()

    sector_cards_title_map = {
        '': 'Setores (todas as contestações)',
        'pending': 'Setores com pendências',
        'awaiting_manager': 'Setores aguardando gerente',
        'confirmed': 'Setores para pagamento',
        'rejected': 'Setores com rejeitadas',
        'denied': 'Setores negados',
    }
    
    # Get list of filiais for dropdown
    filiais = base_qs.values_list(
        'exclusion__filial', flat=True
    ).exclude(exclusion__filial='').distinct().order_by('exclusion__filial')

    pending_qs = base_qs.filter(status='pending')
    awaiting_manager_qs = base_qs.filter(status='rejected', confirmed_by__isnull=True)
    confirmed_qs = base_qs.filter(status='confirmed', payment_status='pending_payment')
    rejected_qs = base_qs.filter(status='rejected')
    denied_qs = base_qs.filter(status='denied')

    def _status_metrics(queryset):
        lines = queryset.count()
        sectors = queryset.exclude(exclusion__filial='').values('exclusion__filial').distinct().count()
        return {'lines': lines, 'sectors': sectors}

    pending_metrics = _status_metrics(pending_qs)
    awaiting_manager_metrics = _status_metrics(awaiting_manager_qs)
    confirmed_metrics = _status_metrics(confirmed_qs)
    rejected_metrics = _status_metrics(rejected_qs)
    denied_metrics = _status_metrics(denied_qs)
    all_metrics = _status_metrics(base_qs)

    pending_count = pending_metrics['lines']
    confirmed_count = confirmed_metrics['lines']
    awaiting_manager_count = awaiting_manager_metrics['lines']

    exclusions_qs = _apply_exclusion_visibility_filter(_exclusoes(), request.user)
    if filial_filter:
        exclusions_qs = exclusions_qs.filter(filial__iexact=filial_filter)

    all_filiais_set = {
        str(f).strip() for f in exclusions_qs.values_list('filial', flat=True)
        if str(f).strip()
    }
    filiais_com_contestacao_set = {
        str(f).strip() for f in base_qs.values_list('exclusion__filial', flat=True)
        if str(f).strip()
    }
    info_only_no_submission_cards = sorted(all_filiais_set - filiais_com_contestacao_set)

    can_assign_global_managers = _can_assign_global_contestation_managers(request.user)
    global_manager_users = []
    available_manager_users = []
    if can_assign_global_managers:
        config = SystemConfig.get_config()
        global_manager_users = list(
            config.contestacao_global_managers.filter(is_active=True).order_by('first_name', 'last_name')
        )
        global_manager_ids = [u.id for u in global_manager_users]
        available_manager_users = list(
            User.objects.filter(is_active=True)
            .exclude(id__in=global_manager_ids)
            .order_by('first_name', 'last_name', 'email')
        )

    context = {
        'contestations': qs[:100],
        'status_filter': status_filter,
        'opened_month_filter': opened_month_filter,
        'filial_filter': filial_filter,
        'filiais': filiais,
        'pending_count': pending_count,
        'confirmed_count': confirmed_count,
        'awaiting_manager_count': awaiting_manager_count,
        'pending_metrics': pending_metrics,
        'awaiting_manager_metrics': awaiting_manager_metrics,
        'confirmed_metrics': confirmed_metrics,
        'rejected_metrics': rejected_metrics,
        'denied_metrics': denied_metrics,
        'all_metrics': all_metrics,
        'status_choices': Contestation.STATUS_CHOICES,
        'payment_choices': Contestation.PAYMENT_CHOICES,
        'approval_mode_choices': Contestation.APPROVAL_MODE_CHOICES,
        'pending_sector_cards': pending_sector_cards_data,
        'sector_cards_enabled': sector_cards_enabled,
        'sector_cards_title': sector_cards_title_map.get(status_filter, 'Setores'),
        'info_only_no_submission_cards': info_only_no_submission_cards,
        'selected_sector': selected_sector,
        'can_assign_global_managers': can_assign_global_managers,
        'global_manager_users': global_manager_users,
        'available_manager_users': available_manager_users,
        'showing_old_contestations': show_old,
        'old_contestations_count': old_contestations_count,
        'last_sync_at': last_sync_at,
        'extrair': extrair,
        # Loja, mês e "antigas" que os links das situações e das lojas levam junto.
        'filtros_url': ''.join(f'&{urlencode({k: v})}' for k, v in (
            ('filial', filial_filter), ('opened_month', opened_month_filter), ('antigas', '1' if show_old else '')) if v),
        'situacoes': [
            ('pending', 'Pendentes', 'fa-hourglass-half', 'ambar', pending_metrics),
            ('awaiting_manager', 'Aguardando gerente', 'fa-user-clock', 'azul', awaiting_manager_metrics),
            ('confirmed', 'Para pagamento', 'fa-circle-check', 'verde', confirmed_metrics),
            ('rejected', 'Rejeitadas', 'fa-circle-xmark', 'vermelho', rejected_metrics),
            ('denied', 'Negadas', 'fa-ban', 'cinza', denied_metrics),
            ('', 'Todas', 'fa-layer-group', 'roxo', all_metrics),
        ],
        'valores_divergentes': _contagem_valores_divergentes(request.user),
    }
    from .views_carrinho_gestor import _carrinho
    context['carrinho_gestor'] = _carrinho(request.user)
    return render(request, 'contestacao/manage_contestations.html', context)


@login_required
def extrair_contestadas(request):
    """Excel com tudo o que foi contestado na base de exclusão (rodada atual, um mês ou o histórico)."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para extrair as contestações.')
        return redirect('contestacao:my_contestations')

    periodo = extracao.periodo_pedido(request.GET.get('periodo'))
    loja = request.GET.get('loja', '').strip()
    qs = extracao.recortar(
        Contestation.objects.select_related('exclusion', 'requester', 'reviewed_by', 'confirmed_by'),
        periodo, loja, _rodada_atual(_get_last_sync_at()) if periodo == extracao.RODADA else None)
    linhas = list(_apply_sector_visibility_filter(qs, request.user).order_by('exclusion__filial', 'created_at', 'pk'))
    if not linhas:
        messages.warning(request, 'Nenhuma contestação da base de exclusão nesse período.')
        return redirect('contestacao:manage_contestations')

    nome = {extracao.RODADA: f'rodada_{timezone.localdate():%Y-%m-%d}',
            extracao.TUDO: f'historico_{timezone.localdate():%Y-%m-%d}'}.get(periodo, periodo)
    resposta = HttpResponse(extracao.gerar_xlsx(linhas),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="contestadas_base_exclusao_{nome}.xlsx"'
    return resposta


@login_required
def manage_global_contestation_managers(request):
    """Gerencia usuários liberados para gerenciar contestação globalmente."""
    if request.method != 'POST':
        return redirect('contestacao:manage_contestations')

    if not _can_assign_global_contestation_managers(request.user):
        messages.error(request, 'Sem permissão para liberar gestores globais da contestação.')
        return redirect('contestacao:manage_contestations')

    action = request.POST.get('action_type', '').strip()
    user_id = request.POST.get('user_id', '').strip()
    if not user_id:
        messages.warning(request, 'Selecione um usuário.')
        return redirect('contestacao:manage_contestations')

    try:
        target_user = User.objects.get(pk=int(user_id), is_active=True)
    except (TypeError, ValueError, User.DoesNotExist):
        messages.error(request, 'Usuário inválido.')
        return redirect('contestacao:manage_contestations')

    config = SystemConfig.get_config()

    if action == 'remove':
        config.contestacao_global_managers.remove(target_user)
        messages.success(request, f'{target_user.full_name} removido da gestão global de contestação.')
    else:
        config.contestacao_global_managers.add(target_user)
        messages.success(request, f'{target_user.full_name} liberado para gerenciar tudo em contestação.')

    return redirect('contestacao:manage_contestations')


@login_required
def update_contested_sale_value(request, pk):
    """Permite ao gestor atualizar o valor (receita) da venda contestada."""
    if request.method != 'POST':
        return redirect('contestacao:manage_contestations')

    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para alterar valor da venda.')
        return redirect('contestacao:manage_contestations')

    contestation = get_object_or_404(Contestation.objects.select_related('exclusion'), pk=pk)

    # Garante que o usuário só altere valores dentro do escopo permitido.
    allowed_qs = _apply_sector_visibility_filter(Contestation.objects.filter(pk=contestation.pk), request.user)
    if not allowed_qs.exists():
        messages.error(request, 'Você não pode alterar o valor desta contestação.')
        return redirect('contestacao:manage_contestations')

    raw_value = (request.POST.get('new_receita') or '').strip()
    if not raw_value:
        messages.warning(request, 'Informe o novo valor da venda.')
        return redirect('contestacao:manage_contestations')

    normalized = raw_value.replace('R$', '').replace(' ', '')
    if ',' in normalized:
        normalized = normalized.replace('.', '').replace(',', '.')

    try:
        new_value = Decimal(normalized)
    except (InvalidOperation, ValueError):
        messages.error(request, 'Valor inválido. Use um número válido, por exemplo: 1234,56')
        return redirect('contestacao:manage_contestations')

    if new_value < 0:
        messages.error(request, 'O valor não pode ser negativo.')
        return redirect('contestacao:manage_contestations')

    old_value = contestation.exclusion.receita
    if old_value == new_value:
        messages.info(request, f'O valor da contestação #{contestation.pk} já está em R$ {new_value:.2f}.')
        return redirect('contestacao:manage_contestations')

    if not contestation.sale_value_was_edited:
        contestation.sale_value_original = old_value
    contestation.sale_value_was_edited = True
    contestation.sale_value_edited_by = request.user
    contestation.sale_value_edited_at = timezone.now()
    contestation.save(update_fields=[
        'sale_value_original',
        'sale_value_was_edited',
        'sale_value_edited_by',
        'sale_value_edited_at',
        'updated_at',
    ])

    contestation.exclusion.receita = new_value
    contestation.exclusion.save(update_fields=['receita'])

    messages.success(
        request,
        f'Valor da venda da contestação #{contestation.pk} atualizado de R$ {old_value:.2f} para R$ {new_value:.2f}.'
    )
    return redirect('contestacao:manage_contestations')


@login_required
def update_contestation_manage(request, pk):
    """Permite ao gestor editar administrativamente o objeto de contestação."""
    if request.method != 'POST':
        return redirect('contestacao:manage_contestations')

    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para editar a contestação.')
        return redirect('contestacao:manage_contestations')

    contestation = get_object_or_404(Contestation, pk=pk)

    allowed_qs = _apply_sector_visibility_filter(Contestation.objects.filter(pk=contestation.pk), request.user)
    if not allowed_qs.exists():
        messages.error(request, 'Você não pode editar esta contestação.')
        return redirect('contestacao:manage_contestations')

    status = (request.POST.get('status') or '').strip()
    payment_status = (request.POST.get('payment_status') or '').strip()
    approval_mode = (request.POST.get('approval_mode') or '').strip()
    reason = (request.POST.get('reason') or '').strip()
    review_notes = (request.POST.get('review_notes') or '').strip()
    confirmation_notes = (request.POST.get('confirmation_notes') or '').strip()
    attachment_wrong = (request.POST.get('attachment_wrong') or '').lower() in ['1', 'true', 'on', 'yes']

    valid_statuses = {choice[0] for choice in Contestation.STATUS_CHOICES}
    valid_payments = {choice[0] for choice in Contestation.PAYMENT_CHOICES}
    valid_approval_modes = {choice[0] for choice in Contestation.APPROVAL_MODE_CHOICES}

    if status not in valid_statuses:
        messages.error(request, 'Status inválido.')
        return redirect('contestacao:manage_contestations')

    if payment_status not in valid_payments:
        messages.error(request, 'Status de pagamento inválido.')
        return redirect('contestacao:manage_contestations')

    if approval_mode not in valid_approval_modes:
        messages.error(request, 'Modo de aprovação inválido.')
        return redirect('contestacao:manage_contestations')

    def _parse_dtlocal(value):
        text = (value or '').strip()
        if not text:
            return None
        try:
            parsed = datetime.datetime.strptime(text, '%Y-%m-%dT%H:%M')
        except ValueError:
            return None
        return timezone.make_aware(parsed, timezone.get_current_timezone())

    reviewed_at = _parse_dtlocal(request.POST.get('reviewed_at'))
    confirmed_at = _parse_dtlocal(request.POST.get('confirmed_at'))
    paid_at = _parse_dtlocal(request.POST.get('paid_at'))

    attachment = request.FILES.get('attachment')
    review_attachment = request.FILES.get('review_attachment')

    changed_fields = []

    if contestation.status != status:
        contestation.status = status
        changed_fields.append('status')

    if contestation.payment_status != payment_status:
        contestation.payment_status = payment_status
        changed_fields.append('payment_status')

    if contestation.approval_mode != approval_mode:
        contestation.approval_mode = approval_mode
        changed_fields.append('approval_mode')

    if contestation.reason != reason:
        contestation.reason = reason
        changed_fields.append('reason')

    if contestation.review_notes != review_notes:
        contestation.review_notes = review_notes
        changed_fields.append('review_notes')

    if contestation.confirmation_notes != confirmation_notes:
        contestation.confirmation_notes = confirmation_notes
        changed_fields.append('confirmation_notes')

    if contestation.attachment_wrong != attachment_wrong:
        contestation.attachment_wrong = attachment_wrong
        changed_fields.append('attachment_wrong')

    if contestation.reviewed_at != reviewed_at:
        contestation.reviewed_at = reviewed_at
        changed_fields.append('reviewed_at')

    if contestation.confirmed_at != confirmed_at:
        contestation.confirmed_at = confirmed_at
        changed_fields.append('confirmed_at')

    if contestation.paid_at != paid_at:
        contestation.paid_at = paid_at
        changed_fields.append('paid_at')

    if attachment:
        contestation.attachment = attachment
        changed_fields.append('attachment')

    if review_attachment:
        contestation.review_attachment = review_attachment
        changed_fields.append('review_attachment')

    if contestation.reviewed_at and contestation.reviewed_by is None:
        contestation.reviewed_by = request.user
        changed_fields.append('reviewed_by')

    if contestation.confirmed_at and contestation.confirmed_by is None:
        contestation.confirmed_by = request.user
        changed_fields.append('confirmed_by')

    if changed_fields:
        contestation.save(update_fields=changed_fields + ['updated_at'])
        messages.success(request, f'Contestação #{contestation.pk} atualizada com sucesso.')
    else:
        messages.info(request, f'Nenhuma alteração detectada na contestação #{contestation.pk}.')

    return redirect('contestacao:manage_contestations')


@login_required
def release_sector_for_retry(request):
    """Libera um setor para refazer contestação, encerrando as contestações em andamento."""
    if request.method != 'POST':
        return redirect('contestacao:manage_contestations')

    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para gerenciar contestações.')
        return redirect('contestacao:my_contestations')

    sector = request.POST.get('setor', '').strip()
    if not sector:
        messages.warning(request, 'Selecione um setor para liberar o refazer da contestação.')
        return redirect(_url_gerenciar('pending'))

    rank = HIERARCHY_RANK.get(request.user.hierarchy, 0)
    if rank < HIERARCHY_RANK['SUPERADMIN']:
        user_sectors = list(request.user.sectors.values_list('name', flat=True))
        if request.user.sector:
            user_sectors.append(request.user.sector.name)
        allowed_sectors = {s.strip().upper() for s in user_sectors if s}
        if sector.upper() not in allowed_sectors:
            messages.error(request, f'Você não pode liberar o setor {sector}.')
            return redirect(_url_gerenciar('pending'))

    open_qs = Contestation.objects.filter(
        exclusion__filial__iexact=sector
    ).filter(_open_contestation_filter())

    released_count = 0
    now = timezone.now()
    for c in open_qs.select_related('exclusion'):
        c.status = 'denied'
        c.payment_status = 'not_applicable'
        c.confirmed_by = request.user
        c.confirmed_at = now
        c.confirmation_notes = 'Liberada para refazer contestação do setor.'
        c.save(update_fields=['status', 'payment_status', 'confirmed_by', 'confirmed_at', 'confirmation_notes', 'updated_at'])

        ContestationHistory.objects.create(
            contestation=c,
            action='denied',
            user=request.user,
            notes='Liberação manual para refazer contestação do setor.',
            extra_data={'sector_released': sector},
        )
        released_count += 1

    if released_count == 0:
        messages.info(request, f'Nenhuma contestação em andamento encontrada para o setor {sector}.')
    else:
        messages.success(request, f'Setor {sector} liberado para refazer contestação ({released_count} registro(s) encerrado(s)).')

    return redirect('contestacao:manage_contestations')


@login_required
def contested_with_vivo(request):
    """Lista vendas com ação 'Aprovar e Contestar' para envio à Vivo."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para gerenciar contestações.')
        return redirect('contestacao:my_contestations')

    qs = Contestation.objects.filter(approval_mode='approved_and_contested').select_related(
        'exclusion', 'requester', 'reviewed_by', 'confirmed_by'
    )
    qs = _apply_sector_visibility_filter(qs, request.user)

    filial_filter = request.GET.get('filial', '').strip()
    if filial_filter:
        qs = qs.filter(exclusion__filial__iexact=filial_filter)

    filiais = qs.values_list('exclusion__filial', flat=True).exclude(exclusion__filial='').distinct().order_by('exclusion__filial')

    total_sales = qs.count()
    total_value = qs.aggregate(total=Sum('exclusion__receita'))['total'] or 0
    chart_rows = (
        qs.values('exclusion__filial')
        .annotate(total_sales=Count('id'), total_value=Sum('exclusion__receita'))
        .order_by('-total_sales', 'exclusion__filial')[:15]
    )
    chart_labels = [row['exclusion__filial'] or '-' for row in chart_rows]
    chart_totals = [row['total_sales'] for row in chart_rows]

    # Opções do botão "Planilha para a Vivo" (03/12/2026): pilares (MOVEL e MÓVEL juntos) e meses das vendas.
    from . import planilha_vivo
    pilares, meses = {}, set()
    for pilar, data_venda in qs.values_list('exclusion__pilar', 'exclusion__data_venda'):
        if pilar:
            pilares.setdefault(planilha_vivo.chave_pilar(pilar), pilar.strip().upper())
        mes = planilha_vivo.mes_da_venda(data_venda)
        if mes:
            meses.add(mes)

    context = {
        'contestations': qs.order_by('-created_at')[:300],
        'filiais': filiais,
        'filial_filter': filial_filter,
        'total': total_sales,
        'total_value': total_value,
        'chart_labels': chart_labels,
        'chart_totals': chart_totals,
        'vivo_pilares': sorted(pilares.items(), key=lambda p: p[1]),
        'vivo_meses': [(m, f'{m[5:]}/{m[:4]}') for m in sorted(meses, reverse=True)],
        'vivo_padrao': {'cnpj': planilha_vivo.CNPJ_PADRAO, 'motivo': planilha_vivo.MOTIVO_PADRAO,
                        'observacao': planilha_vivo.OBSERVACAO_PADRAO},
    }
    return render(request, 'contestacao/contested_with_vivo.html', context)


@login_required
def contested_with_vivo_planilha(request):
    """Baixa as vendas a contestar no formato da planilha da Vivo (CONT_B2C) (03/12/2026).

    Pedido: "Precisava que tivesse um botão com essas informações (Planilha em anexo)". Mesmo recorte da
    tela (visibilidade por setor e loja) mais pilar, mês da venda e situação escolhidos no botão.
    """
    from . import planilha_vivo
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para gerenciar contestações.')
        return redirect('contestacao:my_contestations')

    qs = Contestation.objects.filter(approval_mode='approved_and_contested').select_related('exclusion')
    qs = _apply_sector_visibility_filter(qs, request.user)
    filial = request.GET.get('filial', '').strip()
    if filial:
        qs = qs.filter(exclusion__filial__iexact=filial)
    pilar = request.GET.get('pilar', '').strip()
    mes = request.GET.get('mes', '').strip()
    situacao = request.GET.get('situacao', 'abertas')
    linhas = planilha_vivo.filtrar(qs.order_by('exclusion__filial', 'exclusion__data_venda', 'id'),
                                   pilar=pilar, mes=mes, situacao=situacao)

    protocolo = request.GET.get('protocolo', '').strip()[:40]
    conteudo, _sem_pdv = planilha_vivo.gerar_csv(
        linhas,
        cnpj=request.GET.get('cnpj', '').strip() or planilha_vivo.CNPJ_PADRAO,
        motivo=request.GET.get('motivo', '').strip()[:120] or planilha_vivo.MOTIVO_PADRAO,
        observacao=request.GET.get('observacao', '').strip()[:200] or planilha_vivo.OBSERVACAO_PADRAO,
        protocolo=protocolo,
    )
    partes = ['CONT_B2C', planilha_vivo.sem_acento(pilar).strip().upper() or 'TODOS']
    partes.append(protocolo or timezone.localdate().strftime('%d%m%Y'))
    nome = ' - '.join(p.replace('/', '-').replace('"', '') for p in partes) + '.csv'
    resposta = HttpResponse(conteudo, content_type='text/csv; charset=windows-1252')
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta


@login_required
def contestation_detail(request, pk):
    """Detalhe de uma contestação."""
    contestation = get_object_or_404(
        Contestation.objects.select_related('exclusion', 'requester', 'reviewed_by',
                                            'preenchido_por', 'enviado_por'), pk=pk
    )

    # Permissão: o CN dono, quem preencheu, quem enviou, o gerente da loja,
    # admin, superadmin.
    rank = HIERARCHY_RANK.get(request.user.hierarchy, 0)
    envolvidos = {contestation.requester_id, contestation.preenchido_por_id, contestation.enviado_por_id}
    if (request.user.pk not in envolvidos and rank < HIERARCHY_RANK['ADMIN']
            and not (_can_create_contestations(request.user)
                     and _apply_exclusion_scope_for_user(
                         ExclusionRecord.objects.filter(pk=contestation.exclusion_id), request.user).exists())):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:my_contestations')

    context = {
        'c': contestation,
        'can_manage': _can_manage_contestations(request.user),
        'de_acordo_meu': _pode_dar_de_acordo(contestation, request.user),
        'sou_o_cn': request.user.pk == contestation.requester_id
                    and not _can_create_contestations(request.user),
    }
    return render(request, 'contestacao/contestation_detail.html', context)


@login_required
def approve_contestation(request, pk):
    """Gestor aprova a contestação e envia direto para pagamento."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:manage_contestations')
    c = get_object_or_404(Contestation, pk=pk, status='pending')
    notes = request.POST.get('review_notes', '')
    attachment = request.FILES.get('review_attachment')
    c.approve(request.user, notes, approval_mode='approved', attachment=attachment)
    ContestationHistory.objects.create(
        contestation=c, action='approved', user=request.user, notes=notes,
    )
    messages.success(request, f'Contestação #{c.pk} aprovada e enviada para pagamento.')
    return redirect('contestacao:manage_contestations')


@login_required
def approve_and_contest_contestation(request, pk):
    """Gestor aprova como 'Aprovar e Contestar' e envia direto para pagamento."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:manage_contestations')
    c = get_object_or_404(Contestation, pk=pk, status='pending')
    notes = request.POST.get('review_notes', '')
    attachment = request.FILES.get('review_attachment')
    c.approve(request.user, notes, approval_mode='approved_and_contested', attachment=attachment)
    ContestationHistory.objects.create(
        contestation=c,
        action='approved_and_contested',
        user=request.user,
        notes=notes,
    )
    messages.success(request, f'Contestação #{c.pk} aprovada como "Aprovar e Contestar" e enviada para pagamento.')
    return redirect('contestacao:manage_contestations')


@login_required
def reject_contestation(request, pk):
    """Gestor rejeita a contestação."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:manage_contestations')
    c = get_object_or_404(Contestation, pk=pk, status='pending')
    notes = request.POST.get('review_notes', '')
    attachment = request.FILES.get('review_attachment')
    c.reject(request.user, notes, attachment=attachment)

    # Rejeitada volta à base com parecer de rejeição no campo observação.
    parecer = notes.strip() if notes else 'Sem parecer informado.'
    c.exclusion.observacao = f'Parecer da rejeição: {parecer}'
    c.exclusion.save(update_fields=['observacao'])

    ContestationHistory.objects.create(
        contestation=c, action='rejected', user=request.user, notes=notes,
    )
    messages.success(request, f'Contestação #{c.pk} rejeitada! Aguardando de acordo do gerente.')
    return redirect('contestacao:manage_contestations')


@login_required
def toggle_attachment_wrong(request, pk):
    """Marca/desmarca 'Anexo veio errado' na contestação."""
    if not _can_manage_contestations(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissão.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método não permitido.'}, status=405)

    c = get_object_or_404(Contestation, pk=pk)
    value = request.POST.get('attachment_wrong', 'false').lower() in ['1', 'true', 'on', 'yes']
    c.attachment_wrong = value
    c.save(update_fields=['attachment_wrong', 'updated_at'])

    return JsonResponse({'success': True, 'attachment_wrong': c.attachment_wrong})


@login_required
def confirm_contestation(request, pk):
    """Gerente dá de acordo para fluxos legados (accepted) e rejeições (rejected)."""
    c = get_object_or_404(Contestation, pk=pk, status__in=['accepted', 'rejected'])
    if not _pode_dar_de_acordo(c, request.user):
        messages.error(request, 'Só o gerente da loja dá o de acordo no parecer do gestor.')
        return redirect('contestacao:my_contestations')
    was_accepted = c.status == 'accepted'
    notes = request.POST.get('confirmation_notes', '')
    c.confirm(request.user, notes)
    ContestationHistory.objects.create(
        contestation=c, action='confirmed', user=request.user, notes=notes,
    )
    if was_accepted:
        messages.success(request, f'Contestação #{c.pk} confirmada e enviada para pagamento.')
    else:
        messages.success(request, f'De acordo registrado na contestação #{c.pk}.')
    return redirect('contestacao:my_contestations')


@login_required
def deny_contestation(request, pk):
    """Gerente discorda da decisão do gestor."""
    c = get_object_or_404(Contestation, pk=pk, status__in=['accepted', 'rejected'])
    if not _pode_dar_de_acordo(c, request.user):
        messages.error(request, 'Só o gerente da loja questiona o parecer junto à conferência de vendas.')
        return redirect('contestacao:my_contestations')
    notes = request.POST.get('confirmation_notes', '')
    c.deny_confirmation(request.user, notes)
    ContestationHistory.objects.create(
        contestation=c, action='denied', user=request.user, notes=notes,
    )
    messages.success(request, f'Contestação #{c.pk} negada.')
    return redirect('contestacao:my_contestations')


@login_required
def move_denied_to_payment(request, pk):
    """Gestor reverte uma contestação negada pelo gerente e envia para pagamento."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:manage_contestations')
    if request.method != 'POST':
        return redirect('contestacao:manage_contestations')

    c = get_object_or_404(Contestation, pk=pk, status='denied')

    # Garante que o usuário só altere contestações dentro do escopo permitido.
    allowed_qs = _apply_sector_visibility_filter(Contestation.objects.filter(pk=c.pk), request.user)
    if not allowed_qs.exists():
        messages.error(request, 'Você não pode alterar esta contestação.')
        return redirect('contestacao:manage_contestations')

    notes = request.POST.get('notes', '').strip()

    c.status = 'confirmed'
    c.payment_status = 'pending_payment'
    c.reviewed_by = request.user
    c.reviewed_at = timezone.now()
    if notes:
        c.review_notes = (c.review_notes + '\n' if c.review_notes else '') + notes
    c.save(update_fields=[
        'status', 'payment_status', 'reviewed_by', 'reviewed_at', 'review_notes', 'updated_at',
    ])
    ContestationHistory.objects.create(
        contestation=c, action='approved', user=request.user,
        notes=notes or 'Negada passada para pagamento pelo gestor.',
    )
    messages.success(request, f'Contestação #{c.pk} passada para pagamento e negada.')
    return redirect('/contestacao/gerenciar/?status=denied')


@login_required
def mark_paid(request, pk):
    """Gestor marca como pago (após confirmação do gerente)."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:manage_contestations')
    c = get_object_or_404(Contestation, pk=pk, status='confirmed')
    c.mark_paid(request.user)
    ContestationHistory.objects.create(
        contestation=c, action='paid', user=request.user,
    )
    messages.success(request, f'Contestação #{c.pk} marcada como paga!')
    return redirect('contestacao:manage_contestations')


def _url_gerenciar(status):
    """URL da tela de gerenciamento já com o filtro de status.

    `redirect('rota?query=x')` não funciona: o Django trata a string inteira
    como nome de rota, não encontra e devolve 500. A querystring entra depois
    do reverse().
    """
    return f"{reverse('contestacao:manage_contestations')}?status={status}"


@login_required
def bulk_mark_paid(request):
    """Marca várias contestações confirmadas como pagas."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão.')
        return redirect('contestacao:manage_contestations')

    if request.method != 'POST':
        return redirect('contestacao:manage_contestations')

    ids = request.POST.getlist('contestation_ids')
    valid_ids = []
    for raw_id in ids:
        try:
            valid_ids.append(int(raw_id))
        except (TypeError, ValueError):
            continue

    if not valid_ids:
        messages.warning(request, 'Selecione ao menos uma contestação para marcar como paga.')
        return redirect(_url_gerenciar('confirmed'))

    contestations = Contestation.objects.filter(
        pk__in=valid_ids,
        status='confirmed',
        payment_status='pending_payment',
    ).select_related('exclusion')

    paid_count = 0
    for c in contestations:
        c.mark_paid(request.user)
        ContestationHistory.objects.create(
            contestation=c,
            action='paid',
            user=request.user,
            notes='Pagamento em lote',
            extra_data={'bulk': True},
        )
        paid_count += 1

    if paid_count == 0:
        messages.warning(request, 'Nenhuma contestação válida foi marcada como paga.')
    else:
        messages.success(request, f'{paid_count} contestação(ões) marcada(s) como paga(s)!')

    return redirect(_url_gerenciar('confirmed'))


@login_required
def contestation_history(request):
    """Histórico de ações em contestações (gestores de contestação)."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para ver o histórico.')
        return redirect('contestacao:exclusion_list')

    qs = ContestationHistory.objects.select_related('contestation', 'contestation__exclusion', 'user')

    action_filter = request.GET.get('action', '').strip()
    if action_filter:
        qs = qs.filter(action=action_filter)

    # Filtro por número da contestação (aceita "#123" ou "123").
    contestation_number = request.GET.get('contestation', '').strip()
    if contestation_number:
        digits = contestation_number.lstrip('#').strip()
        qs = qs.filter(contestation__pk=int(digits)) if digits.isdigit() else qs.none()

    # Filtro por número da venda (registro de exclusão vinculado).
    numero_venda = request.GET.get('numero_venda', '').strip()
    if numero_venda:
        qs = qs.filter(contestation__exclusion__numero_venda__icontains=numero_venda)

    # Filtro por vendedor.
    vendedor = request.GET.get('vendedor', '').strip()
    if vendedor:
        qs = qs.filter(contestation__exclusion__vendedor__icontains=vendedor)

    search = request.GET.get('q', '').strip()
    if search:
        qs = qs.filter(
            Q(user__first_name__icontains=search) |
            Q(user__last_name__icontains=search) |
            Q(contestation__exclusion__vendedor__icontains=search) |
            Q(notes__icontains=search)
        )

    # Escopo por setor: gestores sem visão global veem apenas o histórico das
    # contestações das suas filiais (mesma regra do "Gerenciar Contestações").
    if not _can_view_all_contestation_scope(request.user):
        user_sectors = list(request.user.sectors.values_list('name', flat=True))
        if request.user.sector:
            user_sectors.append(request.user.sector.name)
        if user_sectors:
            matching_ids = [
                record.id
                for record in qs
                if record.contestation and record.contestation.exclusion
                and _match_sector_to_filial(user_sectors, record.contestation.exclusion.filial)
            ]
            qs = qs.filter(id__in=matching_ids) if matching_ids else qs.none()
        else:
            qs = qs.none()

    context = {
        'history': qs[:200],
        'action_filter': action_filter,
        'search': search,
        'contestation_number': contestation_number,
        'numero_venda': numero_venda,
        'vendedor': vendedor,
        'action_choices': ContestationHistory.ACTION_CHOICES,
    }
    return render(request, 'contestacao/contestation_history.html', context)


def _mes_do_filtro(request):
    """O ?month=AAAA-MM da tela, já conferido.

    O dashboard e os três botões de exportar usam esta mesma leitura: era o
    que faltava para o CSV sair com o mesmo recorte que está na tela.
    Devolve ('', None, None) quando não veio mês ou veio bobagem.
    """
    texto = (request.GET.get('month') or '').strip()
    if not texto:
        return '', None, None
    try:
        ano_str, mes_str = texto.split('-')
        ano, mes = int(ano_str), int(mes_str)
        if not (1 <= mes <= 12):
            raise ValueError
    except (ValueError, TypeError):
        return '', None, None
    return texto, ano, mes


def _sufixo_do_mes(selected_month):
    """'_2026-09' para entrar no nome do arquivo, ou '' sem filtro."""
    return f'_{selected_month}' if selected_month else ''


@login_required
def dashboard(request):
    """Dashboard de contestações com métricas e totais."""
    # Apenas ADMIN+ podem acessar o dashboard
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para acessar o dashboard.')
        return redirect('home')

    # Filtro por mês (?month=YYYY-MM)
    selected_month, sel_year, sel_month = _mes_do_filtro(request)

    qs = Contestation.objects.select_related('exclusion')
    if sel_year:
        qs = qs.filter(created_at__year=sel_year, created_at__month=sel_month)
    rank = HIERARCHY_RANK.get(request.user.hierarchy, 0)
    can_view_all_scope = _can_view_all_contestation_scope(request.user)

    # Filtro por setor (mesma lógica do exclusion_list)
    if not can_view_all_scope:
        user_sectors = list(request.user.sectors.values_list('name', flat=True))
        if request.user.sector:
            user_sectors.append(request.user.sector.name)
        if user_sectors:
            # Filtrar contestações cuja filial bate com algum setor do usuário
            matching_ids = []
            for record in qs:
                if _match_sector_to_filial(user_sectors, record.exclusion.filial):
                    matching_ids.append(record.id)
            qs = qs.filter(id__in=matching_ids) if matching_ids else qs.filter(requester=request.user)
        else:
            qs = qs.filter(requester=request.user)

    # Total na base (ExclusionRecord) com mesmo filtro de setor
    base_qs = _exclusoes()
    if sel_year:
        base_qs = base_qs.filter(imported_at__year=sel_year, imported_at__month=sel_month)
    if not can_view_all_scope:
        user_sectors = list(request.user.sectors.values_list('name', flat=True))
        if request.user.sector:
            user_sectors.append(request.user.sector.name)
        if user_sectors:
            matching_ids = []
            for record in base_qs:
                if _match_sector_to_filial(user_sectors, record.filial):
                    matching_ids.append(record.id)
            base_qs = base_qs.filter(id__in=matching_ids) if matching_ids else base_qs.none()
        else:
            base_qs = base_qs.none()
    total_na_base = base_qs.count()
    receita_na_base = base_qs.aggregate(total=Sum('receita'))['total'] or 0

    total_enviado = qs.count()
    total_aceito = qs.filter(status__in=['accepted', 'confirmed']).count()
    total_recusado = qs.filter(status__in=['rejected', 'denied']).count()
    total_pendente = qs.filter(status='pending').count()

    receita_contestada = qs.aggregate(total=Sum('exclusion__receita'))['total'] or 0
    receita_aceita = qs.filter(status__in=['accepted', 'confirmed']).aggregate(total=Sum('exclusion__receita'))['total'] or 0

    # Métricas por pilar
    por_pilar = (
        qs.values('exclusion__pilar')
        .annotate(
            total=Count('id'),
            aceitos=Count('id', filter=Q(status__in=['accepted', 'confirmed'])),
            recusados=Count('id', filter=Q(status__in=['rejected', 'denied'])),
        )
        .order_by('-total')
    )

    base_por_pilar = {
        row['pilar'] or '': row['total']
        for row in base_qs.values('pilar').annotate(total=Count('id'))
    }
    por_pilar = list(por_pilar)
    for item in por_pilar:
        pilar_key = item.get('exclusion__pilar') or ''
        total_base = base_por_pilar.get(pilar_key, 0)
        item['poderiam_ser_contestadas'] = max(total_base - item['total'], 0)

    # Métricas por filial
    por_filial = (
        qs.values('exclusion__filial')
        .annotate(
            total=Count('id'),
            aceitos=Count('id', filter=Q(status__in=['accepted', 'confirmed'])),
            recusados=Count('id', filter=Q(status__in=['rejected', 'denied'])),
        )
        .order_by('-total')
    )

    base_por_filial = {
        row['filial'] or '': row['total']
        for row in base_qs.values('filial').annotate(total=Count('id'))
    }
    por_filial = list(por_filial)
    for item in por_filial:
        filial_key = item.get('exclusion__filial') or ''
        total_base = base_por_filial.get(filial_key, 0)
        item['poderiam_ser_contestadas'] = max(total_base - item['total'], 0)

    # Métricas por status
    por_status = qs.values('status').annotate(total=Count('id')).order_by('-total')

    # Taxa de aprovação
    finalizados = total_aceito + total_recusado
    taxa_aprovacao = round((total_aceito / finalizados * 100), 1) if finalizados > 0 else 0

    # Tempo médio da solicitação do gerente: criado -> analisado pelo gestor
    manager_request_seconds = 0
    manager_request_count = 0
    for c in qs.filter(reviewed_at__isnull=False):
        delta = (c.reviewed_at - c.created_at).total_seconds()
        if delta > 0:
            manager_request_seconds += delta
            manager_request_count += 1

    # Tempo médio aguardando gerente: analisado -> de acordo do gerente
    awaiting_manager_seconds = 0
    awaiting_manager_count = 0
    for c in qs.filter(reviewed_at__isnull=False, confirmed_at__isnull=False):
        delta = (c.confirmed_at - c.reviewed_at).total_seconds()
        if delta > 0:
            awaiting_manager_seconds += delta
            awaiting_manager_count += 1

    # Tempo médio do pagamento: confirmado -> pago
    payment_seconds = 0
    payment_count = 0
    for c in qs.filter(payment_status='paid', paid_at__isnull=False, confirmed_at__isnull=False):
        delta = (c.paid_at - c.confirmed_at).total_seconds()
        if delta > 0:
            payment_seconds += delta
            payment_count += 1

    avg_manager_request_time = _format_avg_duration(manager_request_seconds, manager_request_count)
    avg_awaiting_manager_time = _format_avg_duration(awaiting_manager_seconds, awaiting_manager_count)
    avg_payment_time = _format_avg_duration(payment_seconds, payment_count)

    context = {
        'total_na_base': total_na_base,
        'receita_na_base': receita_na_base,
        'total_enviado': total_enviado,
        'total_aceito': total_aceito,
        'total_recusado': total_recusado,
        'total_pendente': total_pendente,
        'receita_contestada': receita_contestada,
        'receita_aceita': receita_aceita,
        'por_pilar': por_pilar,
        'por_filial': por_filial,
        'por_status': por_status,
        'taxa_aprovacao': taxa_aprovacao,
        'avg_manager_request_time': avg_manager_request_time,
        'avg_awaiting_manager_time': avg_awaiting_manager_time,
        'avg_payment_time': avg_payment_time,
        'selected_month': selected_month,
        # O mês por extenso, para o aviso ao lado dos botões de exportar:
        # "setembro de 2026" se lê melhor do que "2026-09" no meio da frase.
        # Em português o mês é minúsculo no meio da frase.
        'selected_month_label': (date_format(datetime.date(sel_year, sel_month, 1),
                                             r'F \d\e Y').lower() if sel_year else ''),
    }
    return render(request, 'contestacao/dashboard.html', context)


@login_required
def export_contested_sales(request):
    """Exporta CSV detalhado com modelo da base de exclusão + colunas da contestação."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para exportar.')
        return redirect('contestacao:dashboard')

    selected_month, sel_year, sel_month = _mes_do_filtro(request)

    qs = Contestation.objects.select_related(
        'exclusion', 'requester', 'reviewed_by', 'confirmed_by', 'sale_value_edited_by').order_by('-created_at')
    # O mesmo recorte do dashboard: sem isto o botão baixava o histórico
    # inteiro mesmo com um mês escolhido na tela.
    if sel_year:
        qs = qs.filter(created_at__year=sel_year, created_at__month=sel_month)
    qs = _apply_sector_visibility_filter(qs, request.user)

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = (
        f'attachment; filename="vendas_contestadas{_sufixo_do_mes(selected_month)}.csv"')

    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow([
        'FILIAL',
        'Vendedor',
        'RECEITA',
        'Pilar',
        'Gerente',
        'Coordenacao',
        'Nº da Venda',
        'Data da Venda',
        'Nome Cliente',
        'CPF/CNPJ',
        'Plano/Produto',
        'IMEI',
        'Numero Acesso',
        'Observacao',
        # As três a seguir só têm conteúdo nas contestações de valor. Ficam
        # vazias nas de exclusão em vez de virarem zero: zero em "Recebido"
        # seria lido como "não recebeu nada".
        'Origem',
        'Recebido',
        'Divergencia',
        'ID Contestacao',
        'Motivo Contestacao',
        'Parecer Gestor',
        'Parecer Gerente',
        'Ha Evidencia (Solicitante)',
        'Ha Evidencia (Gestor)',
        'Anexo Veio Errado',
        'Status Contestacao',
        'Status Pagamento',
        'Botao Clicado',
        'Solicitante',
        'Gestor',
        'Confirmado Por',
        'Data Criacao',
        'Data Analise',
        'Data Confirmacao',
        'Data Pagamento',
        'Venda Editada',
        'Valor Original Venda',
        'Editada Por',
        'Data Edicao Venda',
    ])

    for c in qs:
        writer.writerow([
            c.exclusion.filial,
            c.exclusion.vendedor,
            f"{c.exclusion.receita:.2f}",
            c.exclusion.pilar,
            c.exclusion.gerente,
            c.exclusion.coordenacao,
            c.exclusion.numero_venda,
            c.exclusion.data_venda,
            c.exclusion.nome_cliente,
            c.exclusion.cpf_cnpj,
            c.exclusion.plano_produto,
            c.exclusion.imei,
            c.exclusion.numero_acesso,
            c.exclusion.observacao,
            c.exclusion.get_record_type_display(),
            '' if c.exclusion.recebido is None else f'{c.exclusion.recebido:.2f}',
            '' if c.exclusion.divergencia is None else f'{c.exclusion.divergencia:.2f}',
            c.pk,
            c.reason,
            c.review_notes,
            c.confirmation_notes,
            'Sim' if c.attachment else 'Nao',
            'Sim' if c.review_attachment else 'Nao',
            'Sim' if c.attachment_wrong else 'Nao',
            _status_label(c.status),
            _payment_status_label(c.payment_status),
            _approval_mode_label(c.approval_mode),
            c.requester.full_name,
            c.reviewed_by.full_name if c.reviewed_by else '',
            c.confirmed_by.full_name if c.confirmed_by else '',
            c.created_at.strftime('%d/%m/%Y %H:%M') if c.created_at else '',
            c.reviewed_at.strftime('%d/%m/%Y %H:%M') if c.reviewed_at else '',
            c.confirmed_at.strftime('%d/%m/%Y %H:%M') if c.confirmed_at else '',
            c.paid_at.strftime('%d/%m/%Y %H:%M') if c.paid_at else '',
            'Sim' if c.sale_value_was_edited else 'Nao',
            f"{c.sale_value_original:.2f}" if c.sale_value_original is not None else '',
            c.sale_value_edited_by.full_name if c.sale_value_edited_by else '',
            c.sale_value_edited_at.strftime('%d/%m/%Y %H:%M') if c.sale_value_edited_at else '',
        ])

    return response


@login_required
def export_contestation_report(request):
    """Exporta CSV de relatório agregado das contestações com botão clicado."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para exportar.')
        return redirect('contestacao:dashboard')

    selected_month, sel_year, sel_month = _mes_do_filtro(request)

    qs = Contestation.objects.select_related('exclusion').order_by('-created_at')
    if sel_year:
        qs = qs.filter(created_at__year=sel_year, created_at__month=sel_month)
    qs = _apply_sector_visibility_filter(qs, request.user)

    grouped = (
        qs.values('exclusion__filial', 'exclusion__pilar', 'status', 'approval_mode')
        .annotate(total_vendas=Count('id'), receita_total=Sum('exclusion__receita'))
        .order_by('exclusion__filial', 'exclusion__pilar', 'status', 'approval_mode')
    )

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = (
        f'attachment; filename="relatorio_contestacoes{_sufixo_do_mes(selected_month)}.csv"')

    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow([
        'Filial',
        'Pilar',
        'Status',
        'Botao Clicado',
        'Total Vendas',
        'Receita Total',
    ])

    for row in grouped:
        writer.writerow([
            row['exclusion__filial'] or '-',
            row['exclusion__pilar'] or '-',
            _status_label(row['status']),
            _approval_mode_label(row['approval_mode']),
            row['total_vendas'] or 0,
            f"{(row['receita_total'] or 0):.2f}",
        ])

    return response


@login_required
def export_all_sales(request):
    """Exporta CSV com TODAS as vendas da base (contestadas e não contestadas)."""
    if not _can_manage_contestations(request.user):
        messages.error(request, 'Sem permissão para exportar.')
        return redirect('contestacao:dashboard')

    # Contestações vinculadas, mais recentes primeiro, com os relacionamentos usados na linha.
    contestations_qs = Contestation.objects.select_related(
        'requester', 'reviewed_by', 'confirmed_by'
    ).order_by('-created_at')

    selected_month, sel_year, sel_month = _mes_do_filtro(request)

    records = (
        _exclusoes()
        .prefetch_related(models.Prefetch('contestations', queryset=contestations_qs))
        .order_by('filial', 'vendedor', '-imported_at')
    )
    # A base é recortada pela data de importação, como no "Total na Base" do
    # dashboard — é o número que a pessoa está vendo quando clica no botão.
    if sel_year:
        records = records.filter(imported_at__year=sel_year, imported_at__month=sel_month)
    records = _apply_exclusion_scope_for_user(records, request.user)

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = (
        f'attachment; filename="todas_vendas{_sufixo_do_mes(selected_month)}.csv"')

    response.write('\ufeff')
    writer = csv.writer(response, delimiter=';')
    writer.writerow([
        'FILIAL',
        'Vendedor',
        'RECEITA',
        'Pilar',
        'Gerente',
        'Coordenacao',
        'Nº da Venda',
        'Data da Venda',
        'Nome Cliente',
        'CPF/CNPJ',
        'Plano/Produto',
        'IMEI',
        'Numero Acesso',
        'Observacao',
        'Contestada',
        'ID Contestacao',
        'Motivo Contestacao',
        'Parecer Gestor',
        'Parecer Gerente',
        'Status Contestacao',
        'Status Pagamento',
        'Botao Clicado',
        'Solicitante',
        'Gestor',
        'Confirmado Por',
        'Data Criacao',
        'Data Analise',
        'Data Confirmacao',
        'Data Pagamento',
    ])

    for record in records:
        base_columns = [
            record.filial,
            record.vendedor,
            f"{record.receita:.2f}",
            record.pilar,
            record.gerente,
            record.coordenacao,
            record.numero_venda,
            record.data_venda,
            record.nome_cliente,
            record.cpf_cnpj,
            record.plano_produto,
            record.imei,
            record.numero_acesso,
            record.observacao,
        ]

        contestations = list(record.contestations.all())
        c = contestations[0] if contestations else None  # mais recente (ordenado por -created_at)

        if c:
            writer.writerow(base_columns + [
                'Sim',
                c.pk,
                c.reason,
                c.review_notes,
                c.confirmation_notes,
                _status_label(c.status),
                _payment_status_label(c.payment_status),
                _approval_mode_label(c.approval_mode),
                c.requester.full_name if c.requester else '',
                c.reviewed_by.full_name if c.reviewed_by else '',
                c.confirmed_by.full_name if c.confirmed_by else '',
                c.created_at.strftime('%d/%m/%Y %H:%M') if c.created_at else '',
                c.reviewed_at.strftime('%d/%m/%Y %H:%M') if c.reviewed_at else '',
                c.confirmed_at.strftime('%d/%m/%Y %H:%M') if c.confirmed_at else '',
                c.paid_at.strftime('%d/%m/%Y %H:%M') if c.paid_at else '',
            ])
        else:
            writer.writerow(base_columns + ['Nao'] + [''] * 14)

    return response


# =========================================================================
# CONTESTAÇÃO DE VALORES — BASE_PAGAMENTO (Contestação)
#
# Mesma tabela e mesmo fluxo de aprovação das exclusões; o que muda é a
# origem (planilha de pagamento) e o motivo: aqui não se contesta a venda ter
# sido excluída, e sim a diferença entre o que a venda gerou de receita e o
# que de fato foi pago.
# =========================================================================

def _contagem_valores_divergentes(user):
    """Vendas com divergência no escopo da pessoa, no lote atual de pagamento.

    Nunca deixa a tela de exclusões cair por causa desta contagem: é um
    indicador, não a razão de a página existir.
    """
    try:
        lote = _get_latest_sync_batch(TipoBase.PAGAMENTO)
        if lote is None:
            return 0
        qs = _apply_exclusion_scope_for_user(
            _pagamentos().filter(sync_batch=lote, recebido__isnull=False), user)
        return qs.exclude(recebido=F('receita')).count()
    except Exception:
        return 0


def _get_last_pagamento_sync_at():
    ultimo = (ContestationHistory.objects
              .filter(action='synced_pagamento').only('created_at')
              .order_by('-created_at').first())
    return ultimo.created_at if ultimo else None


def _pagamento_window_state():
    """Mesma regra de validade das exclusões, com o relógio próprio."""
    agora = timezone.now()
    ultimo = _get_last_pagamento_sync_at()
    if not ultimo:
        return {'has_sync': False, 'is_blocked': True, 'is_expired': True,
                'last_sync_at': None, 'sync_deadline_at': None,
                'remaining_seconds': 0, 'remaining_label': 'Sem sincronização', 'prorrogacao': None}

    prazo, prorrogacao = _prazo_da_rodada(ultimo, 'PAGAMENTO')
    restante = int((prazo - agora).total_seconds())
    expirou = restante <= 0
    return {
        'has_sync': True, 'is_blocked': expirou, 'is_expired': expirou,
        'last_sync_at': ultimo, 'sync_deadline_at': prazo,
        'remaining_seconds': max(restante, 0),
        'remaining_label': _format_remaining_duration(restante) if restante > 0 else 'Expirado',
        'prorrogacao': prorrogacao,
    }


def _envio_de_valores_da_rodada(user, janela):
    """As contestações de valor que esta pessoa já abriu na rodada atual.

    "Rodada" = desde a última sincronização da BASE_PAGAMENTO. Sincronizar de
    novo abre uma rodada nova e devolve o direito de contestar — é assim que a
    regra se reabre, sem precisar de ninguém destravando na mão.
    """
    if not janela.get('has_sync') or not janela.get('last_sync_at'):
        return Contestation.objects.none()
    return (Contestation.objects
            .filter(requester=user,
                    exclusion__record_type=TipoBase.PAGAMENTO,
                    created_at__gte=janela['last_sync_at'])
            .order_by('created_at'))


def _bloqueio_de_envio_unico(user, janela):
    """Mensagem de recusa quando a pessoa já usou o envio da rodada, ou ``''``.

    A regra é por pessoa e por sincronização: quem envia revisa a base inteira
    de uma vez. Por isso a tela avisa antes de mandar, e não depois.
    """
    ja = _envio_de_valores_da_rodada(user, janela)
    quantidade = ja.count()
    if not quantidade:
        return ''
    primeira = ja.first()
    return (f'Você já contestou nesta rodada em {primeira.created_at:%d/%m/%Y às %H:%M} '
            f'({quantidade} venda{"s" if quantidade > 1 else ""}). '
            'Cada pessoa tem um envio por sincronização da planilha — '
            'o próximo abre quando a BASE_PAGAMENTO for sincronizada de novo.')


@login_required
def sync_valores(request):
    """Importa a BASE_PAGAMENTO (Contestação) num lote novo."""
    if not _can_sync_exclusions(request.user):
        messages.error(request, 'Sem permissão para sincronizar.')
        return redirect('contestacao:valores_list')

    if request.method != 'POST':
        return redirect('contestacao:valores_list')

    df, erro = _download_pagamento_spreadsheet()
    if erro or df is None:
        messages.error(request, erro or 'Não foi possível ler a planilha.')
        return redirect('contestacao:valores_list')

    cols, faltando = _detect_pagamento_columns(df)
    if faltando:
        nomes = ', '.join(c.upper() for c in faltando)
        messages.error(request, f'Colunas obrigatórias não encontradas na planilha: {nomes}.')
        return redirect('contestacao:valores_list')

    # Monta as linhas ANTES de criar o lote: um lote vazio viraria "o lote
    # atual" e a tela apareceria sem venda nenhuma, mesmo com a base anterior
    # inteira no banco. Quem estava contestando veria as vendas sumirem.
    campos_das_linhas = []
    for _, row in df.iterrows():
        campos = _row_to_pagamento_fields(row, cols)
        if campos is not None:
            campos_das_linhas.append(campos)

    if not campos_das_linhas:
        anterior = _get_latest_sync_batch(TipoBase.PAGAMENTO)
        messages.error(request, (
            'A planilha foi lida, mas não trouxe nenhuma venda — nada foi alterado. '
            + (f'A base de {anterior.created_at:%d/%m/%Y %H:%M} continua no ar.'
               if anterior else 'Confira se a aba e as colunas estão como o esperado.')))
        return redirect('contestacao:valores_list')

    lote = ExclusionSyncBatch.objects.create(
        created_by=request.user, record_type=TipoBase.PAGAMENTO)
    registros = [ExclusionRecord(sync_batch=lote, **campos) for campos in campos_das_linhas]
    ExclusionRecord.objects.bulk_create(registros, batch_size=500)
    lote.record_count = len(registros)
    lote.save(update_fields=['record_count'])

    com_divergencia = sum(1 for r in registros if r.recebido is not None
                          and (r.receita or 0) != r.recebido)
    ContestationHistory.objects.create(
        action='synced_pagamento',
        user=request.user,
        notes=f'{len(registros)} linhas importadas, {com_divergencia} com divergência',
        extra_data={'sync_batch_id': lote.pk, 'divergentes': com_divergencia},
    )
    messages.success(
        request,
        f'{len(registros)} linhas importadas da BASE_PAGAMENTO. '
        f'{com_divergencia} com divergência entre Receita e Recebido.')
    return redirect('contestacao:valores_list')


@login_required
def valores_list(request):
    """Receita x Recebido, a divergência de cada venda e o que dá para contestar."""
    if not _acesso_ao_modulo_sem_cn(request.user):
        messages.error(request, 'Sem permissão para acessar contestações.')
        return redirect('home')

    qs = _pagamentos()
    lote = _get_latest_sync_batch(TipoBase.PAGAMENTO)
    qs = qs.filter(sync_batch=lote) if lote is not None else qs.none()
    qs = _apply_exclusion_scope_for_user(qs, request.user)

    busca = (request.GET.get('q') or '').strip()
    pilar = (request.GET.get('pilar') or '').strip()
    filial = (request.GET.get('filial') or '').strip()
    # 'divergentes' é o padrão: a tela existe por causa da divergência, e abrir
    # em "todas" enterraria as poucas linhas que importam no meio das milhares
    # que fecharam certo.
    mostrar = (request.GET.get('mostrar') or 'divergentes').strip()

    if busca:
        qs = qs.filter(Q(vendedor__icontains=busca) | Q(nome_cliente__icontains=busca)
                       | Q(cpf_cnpj__icontains=busca) | Q(numero_venda__icontains=busca))
    if pilar:
        qs = qs.filter(pilar__iexact=pilar)
    if filial:
        qs = qs.filter(filial__iexact=filial)

    pilares = qs.values_list('pilar', flat=True).distinct().order_by('pilar')
    filiais = qs.values_list('filial', flat=True).distinct().order_by('filial')

    # Totais do conjunto inteiro, não da página: o topo precisa responder
    # "quanto falta no total", não "quanto falta nestas 50".
    #
    # Os três cartões usam a MESMA base — só as linhas com recebido informado.
    # Antes, receita somava tudo, recebido somava só as informadas e a
    # divergência só as que divergiam: três denominadores diferentes lado a
    # lado, e receita menos recebido não dava a divergência exibida.
    comparaveis = qs.filter(recebido__isnull=False)
    sem_recebido_qs = qs.filter(recebido__isnull=True)
    divergentes_qs = comparaveis.exclude(recebido=F('receita'))

    receita_comparavel = comparaveis.aggregate(v=Sum('receita'))['v'] or Decimal('0')
    recebido = comparaveis.aggregate(v=Sum('recebido'))['v'] or Decimal('0')

    resumo = {
        'linhas': qs.count(),
        'receita_total': qs.aggregate(v=Sum('receita'))['v'] or Decimal('0'),
        'receita': receita_comparavel,
        'recebido': recebido,
        'divergencia': receita_comparavel - recebido,
        'divergentes': divergentes_qs.count(),
        'comparaveis': comparaveis.count(),
        'sem_recebido': sem_recebido_qs.count(),
        'sem_recebido_valor': sem_recebido_qs.aggregate(v=Sum('receita'))['v'] or Decimal('0'),
    }

    # Somar +100 com -40 dá 60 e esconde as duas pontas. Quem vai contestar
    # precisa saber quanto está faltando receber, separado do que veio a mais.
    a_menos = (divergentes_qs.filter(recebido__lt=F('receita'))
               .aggregate(v=Sum(F('receita') - F('recebido')))['v'] or Decimal('0'))
    a_mais = (divergentes_qs.filter(recebido__gt=F('receita'))
              .aggregate(v=Sum(F('recebido') - F('receita')))['v'] or Decimal('0'))
    resumo['a_menos'] = a_menos
    resumo['a_mais'] = a_mais

    if mostrar == 'divergentes':
        qs = divergentes_qs
    elif mostrar == 'sem_recebido':
        qs = qs.filter(recebido__isnull=True)

    qs = qs.order_by('filial', 'vendedor', 'numero_venda')

    janela = _pagamento_window_state()

    paginator = Paginator(qs, 50)
    pagina = paginator.get_page(request.GET.get('page'))

    # Contestações abertas **nesta rodada**, penduradas na própria linha: o
    # template só pergunta `r.contestacao`.
    #
    # O recorte por ciclo é o mesmo da tela de exclusões e não é detalhe: sem
    # ele, uma base re-sincronizada continuaria mostrando a contestação da
    # rodada anterior, a linha não ganharia caixa de seleção e ninguém
    # conseguiria contestar de novo — mesmo com o servidor permitindo.
    ciclo = (Contestation.objects
             .filter(exclusion_id__in=[r.pk for r in pagina])
             .filter(_open_contestation_filter(janela['last_sync_at']))
             if janela['has_sync'] else Contestation.objects.none())

    abertas = {}
    for c in ciclo.order_by('-created_at'):
        abertas.setdefault(c.exclusion_id, c)
    for registro in pagina:
        registro.contestacao = abertas.get(registro.pk)

    return render(request, 'contestacao/valores_list.html', {
        'records': pagina,
        'page_obj': pagina,
        'resumo': resumo,
        'pilares': pilares,
        'filiais': filiais,
        'search': busca,
        'pilar_filter': pilar,
        'filial_filter': filial,
        'mostrar': mostrar,
        'total_contestadas': len(abertas),
        'lote': lote,
        'janela': janela,
        'prazo_estendido': _estender_na_tela(request.user, 'PAGAMENTO', janela),
        'can_sync': _can_sync_exclusions(request.user),
        'can_manage': _can_manage_contestations(request.user),
        'base_configurada': bool(
            (SystemConfig.get_config().excel_contestacao_base_pagamento_url or '').strip()),
        'lote_max': LOTE_VALORES_MAX,
        'envio_usado': _envio_de_valores_da_rodada(request.user, janela).count(),
        'envio_aviso': _bloqueio_de_envio_unico(request.user, janela),
    })


@login_required
def contestar_valor(request, record_id):
    """Abre contestação sobre a diferença entre Receita e Recebido.

    Vira um ``Contestation`` igual ao das exclusões — por isso passa pelo mesmo
    caminho de gestor, gerente e pagamento, sem fluxo paralelo.
    """
    if not _can_create_contestations(request.user):
        messages.error(request, 'Sem permissão para contestar.')
        return redirect('contestacao:valores_list')

    janela = _pagamento_window_state()
    if janela['is_blocked']:
        messages.error(request, (
            'Prazo encerrado para esta base. Sincronize a BASE_PAGAMENTO para abrir uma nova rodada.'
            if janela['has_sync'] else
            'Sincronize a BASE_PAGAMENTO antes de contestar valores.'))
        return redirect('contestacao:valores_list')

    travado = _bloqueio_de_envio_unico(request.user, janela)
    if travado:
        messages.error(request, travado)
        return redirect('contestacao:valores_list')

    # O escopo entra na própria consulta: assim não existe o caminho de carregar
    # a venda de outra loja e só depois conferir se podia.
    registro = _apply_exclusion_scope_for_user(
        _pagamentos().filter(pk=record_id), request.user).first()
    if registro is None:
        messages.error(request, 'Venda não encontrada no seu escopo.')
        return redirect('contestacao:valores_list')

    if not registro.tem_divergencia:
        messages.warning(request, (
            'Esta venda não tem divergência entre Receita e Recebido — não há valor a contestar.'
            if registro.recebido is not None else
            'Esta venda não tem valor recebido informado na planilha.'))
        return redirect('contestacao:valores_list')

    existente = (Contestation.objects
                 .filter(exclusion=registro)
                 .filter(_open_contestation_filter(janela['last_sync_at']))
                 .first())
    if existente:
        messages.warning(request, f'Já existe a contestação #{existente.pk} para esta venda.')
        return redirect('contestacao:valores_list')

    if request.method == 'POST':
        motivo = (request.POST.get('reason') or '').strip()
        anexo = request.FILES.get('attachment')
        if not motivo:
            messages.error(request, 'Informe o motivo da contestação.')
        else:
            contestacao = Contestation.objects.create(
                exclusion=registro,
                requester=request.user,
                reason=motivo,
                attachment=anexo,
            )
            ContestationHistory.objects.create(
                contestation=contestacao,
                action='created',
                user=request.user,
                notes=motivo,
                # Guardar os valores do momento importa: a próxima sincronização
                # sobrescreve o registro, e sem isto ninguém saberia qual era a
                # diferença que originou a contestação.
                extra_data={
                    'exclusion_id': registro.pk,
                    'vendedor': registro.vendedor,
                    'tipo': 'valor',
                    'receita': str(registro.receita),
                    'recebido': str(registro.recebido),
                    'divergencia': str(registro.divergencia),
                },
            )
            messages.success(request, f'Contestação #{contestacao.pk} aberta sobre a diferença de '
                                      f'R$ {registro.divergencia}.')
            return redirect('contestacao:valores_list')

    return render(request, 'contestacao/contestar_valor.html', {
        'registro': registro,
        'janela': janela,
        'prazo_estendido': _estender_na_tela(request.user, 'PAGAMENTO', janela),
    })


@login_required
@require_POST
def contestar_valores_lote(request):
    """Cria as contestações de valor do carrinho de uma vez.

    Diferente do carrinho das exclusões, aqui a evidência é opcional: a prova
    já está na própria planilha — receita, recebido e a diferença entre as duas
    saem do arquivo que a operadora mandou. Exigir anexo por linha impediria
    contestar duzentas divergências de uma vez, que é justamente o caso de uso.
    """
    if not _can_create_contestations(request.user):
        return JsonResponse({'success': False, 'error': 'Sem permissão para contestar.'}, status=403)

    janela = _pagamento_window_state()
    if janela['is_blocked']:
        return JsonResponse({'success': False, 'error': (
            'Prazo encerrado para esta base. Sincronize a BASE_PAGAMENTO para abrir outra rodada.'
            if janela['has_sync'] else
            'Sincronize a BASE_PAGAMENTO antes de contestar valores.')}, status=400)

    travado = _bloqueio_de_envio_unico(request.user, janela)
    if travado:
        return JsonResponse({'success': False, 'error': travado, 'rodada_usada': True}, status=409)

    try:
        quantidade = int(request.POST.get('count', 0))
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'Dados inválidos.'}, status=400)
    if quantidade <= 0:
        return JsonResponse({'success': False, 'error': 'Nenhum item enviado.'}, status=400)
    if quantidade > LOTE_VALORES_MAX:
        return JsonResponse({'success': False, 'error':
                             f'Envie no máximo {LOTE_VALORES_MAX} vendas por vez.'}, status=400)

    motivo_geral = (request.POST.get('reason') or '').strip()
    anexo_geral = request.FILES.get('attachment')

    itens = {}
    for i in range(quantidade):
        bruto = request.POST.get(f'record_id_{i}')
        try:
            rid = int(bruto)
        except (TypeError, ValueError):
            continue
        motivo = (request.POST.get(f'reason_{i}') or '').strip() or motivo_geral
        if motivo:
            itens[rid] = motivo

    if not itens:
        return JsonResponse({'success': False, 'error': 'Informe o motivo da contestação.'}, status=400)

    # O escopo entra na consulta, e não numa checagem depois: uma venda de outra
    # loja simplesmente não é encontrada.
    permitidos = {r.pk: r for r in _apply_exclusion_scope_for_user(
        _pagamentos().filter(pk__in=itens.keys()), request.user)}

    ja_contestadas = set(
        Contestation.objects.filter(exclusion_id__in=permitidos.keys())
        .filter(_open_contestation_filter(janela['last_sync_at']))
        .values_list('exclusion_id', flat=True))

    criadas, ignoradas = [], {'fora_escopo': 0, 'sem_divergencia': 0, 'ja_contestada': 0}
    for rid, motivo in itens.items():
        registro = permitidos.get(rid)
        if registro is None:
            ignoradas['fora_escopo'] += 1
            continue
        if not registro.tem_divergencia:
            ignoradas['sem_divergencia'] += 1
            continue
        if rid in ja_contestadas:
            ignoradas['ja_contestada'] += 1
            continue

        contestacao = Contestation.objects.create(
            exclusion=registro,
            requester=request.user,
            reason=motivo,
            attachment=anexo_geral,
        )
        ContestationHistory.objects.create(
            contestation=contestacao,
            action='created',
            user=request.user,
            notes=motivo,
            extra_data={
                'exclusion_id': registro.pk, 'vendedor': registro.vendedor,
                'tipo': 'valor', 'lote': True,
                'receita': str(registro.receita), 'recebido': str(registro.recebido),
                'divergencia': str(registro.divergencia),
            },
        )
        criadas.append(registro.pk)
        ja_contestadas.add(rid)

    if not criadas:
        return JsonResponse({'success': False, 'error':
                             'Nenhuma contestação criada. As vendas selecionadas já foram '
                             'contestadas, não têm divergência ou estão fora do seu escopo.',
                             'ignoradas': ignoradas})

    return JsonResponse({'success': True, 'created': len(criadas),
                         'ids': criadas, 'ignoradas': ignoradas})


@login_required
def export_valores(request):
    """Relatório só da contestação de valores: a base atual com a divergência.

    Sai a base inteira do lote, não apenas o que foi contestado — quem negocia
    com a operadora precisa mostrar o total conferido junto com o que divergiu;
    um arquivo só com as divergências não prova que o resto fechou.
    """
    if not _acesso_ao_modulo_sem_cn(request.user):
        messages.error(request, 'Sem permissão para exportar.')
        return redirect('contestacao:valores_list')

    lote = _get_latest_sync_batch(TipoBase.PAGAMENTO)
    if lote is None:
        messages.error(request, 'Nenhuma base de pagamento sincronizada para exportar.')
        return redirect('contestacao:valores_list')

    qs = _apply_exclusion_scope_for_user(
        _pagamentos().filter(sync_batch=lote), request.user)

    somente = (request.GET.get('somente') or '').strip()
    if somente == 'divergentes':
        qs = qs.filter(recebido__isnull=False).exclude(recebido=F('receita'))
    elif somente == 'contestadas':
        qs = qs.filter(contestations__isnull=False).distinct()

    qs = qs.prefetch_related('contestations').order_by('filial', 'vendedor', 'numero_venda')

    resposta = HttpResponse(content_type='text/csv; charset=utf-8')
    sufixo = f'_{somente}' if somente else ''
    resposta['Content-Disposition'] = f'attachment; filename="contestacao_valores{sufixo}.csv"'

    resposta.write('﻿')
    writer = csv.writer(resposta, delimiter=';')
    writer.writerow([
        'FILIAL', 'Vendedor', 'Pilar', 'Coordenacao', 'Nº da Venda', 'Data da Venda',
        'Nome Cliente', 'CPF/CNPJ', 'Plano/Produto', 'Numero Acesso',
        'Receita', 'Recebido', 'Divergencia',
        'ID Contestacao', 'Status Contestacao', 'Status Pagamento',
        'Motivo', 'Solicitante', 'Data Abertura',
    ])

    for registro in qs:
        # A mais recente é a que vale — as anteriores são de rodadas passadas.
        contestacao = max(registro.contestations.all(),
                          key=lambda c: c.created_at, default=None)
        writer.writerow([
            registro.filial, registro.vendedor, registro.pilar, registro.coordenacao,
            registro.numero_venda, registro.data_venda, registro.nome_cliente,
            registro.cpf_cnpj, registro.plano_produto, registro.numero_acesso,
            f'{registro.receita:.2f}',
            '' if registro.recebido is None else f'{registro.recebido:.2f}',
            '' if registro.divergencia is None else f'{registro.divergencia:.2f}',
            contestacao.pk if contestacao else '',
            _status_label(contestacao.status) if contestacao else 'Não contestada',
            contestacao.get_payment_status_display() if contestacao else '',
            (contestacao.reason or '').replace('\n', ' ') if contestacao else '',
            (contestacao.requester.get_full_name() or contestacao.requester.username)
            if contestacao and contestacao.requester else '',
            contestacao.created_at.strftime('%d/%m/%Y %H:%M') if contestacao else '',
        ])

    return resposta


@login_required
def liberar_setor(request):
    """Reabre a contestação de um setor por um prazo definido.

    Existe porque a janela padrão é global (três dias da sincronização) e a
    única forma de destravar uma loja atrasada era sincronizar de novo — o que
    reabre a rodada para a rede inteira e embaralha o que já foi decidido.
    """
    if not _can_view_all_contestation_scope(request.user):
        messages.error(request, 'Só quem administra as contestações libera setor.')
        return redirect('contestacao:exclusion_list')

    from .models import LiberacaoContestacao

    if request.method == 'POST':
        acao = request.POST.get('acao')
        if acao == 'revogar':
            lib = LiberacaoContestacao.objects.filter(
                id=_to_int(request.POST.get('liberacao'))).first()
            if lib:
                lib.ativa = False
                lib.save(update_fields=['ativa'])
                messages.success(request, f'Liberação de {lib.setor.name} revogada.')
            return redirect('contestacao:liberar_setor')

        setor = Sector.objects.filter(id=_to_int(request.POST.get('setor'))).first()
        prazo = parse_datetime(request.POST.get('prazo') or '')
        if prazo and timezone.is_naive(prazo):
            prazo = timezone.make_aware(prazo)

        if not setor or not prazo:
            messages.error(request, 'Escolha o setor e o prazo.')
        elif prazo <= timezone.now():
            messages.error(request, 'O prazo precisa ser no futuro.')
        else:
            LiberacaoContestacao.objects.create(
                setor=setor, prazo=prazo,
                motivo=(request.POST.get('motivo') or '').strip()[:200],
                criado_por=request.user)
            messages.success(
                request,
                f'{setor.name} liberado para contestar até '
                f'{timezone.localtime(prazo):%d/%m/%Y às %H:%M}.')
        return redirect('contestacao:liberar_setor')

    agora = timezone.now()
    return render(request, 'contestacao/liberar_setor.html', {
        'setores': Sector.objects.order_by('name'),
        'vigentes': (LiberacaoContestacao.objects
                     .filter(ativa=True, prazo__gt=agora)
                     .select_related('setor', 'criado_por')),
        'encerradas': (LiberacaoContestacao.objects
                       .filter(Q(ativa=False) | Q(prazo__lte=agora))
                       .select_related('setor', 'criado_por')[:15]),
    })


# ---------------------------------------------------------------------------
# Estender o prazo da rede depois da sincronização (só SUPERADMIN, 22/12/2026)
# ---------------------------------------------------------------------------
def _estender_na_tela(user, base, janela):
    """O que o quadro "Estender prazo" precisa; None para quem não é SUPERADMIN ou enquanto não há sincronização."""
    from .views_resumo import e_superadmin
    if not e_superadmin(user) or not janela.get('has_sync'):
        return None
    normal = janela['last_sync_at'] + timezone.timedelta(days=SYNC_VALIDITY_DAYS)
    # O ponto de partida dos atalhos: o prazo atual da rede, ou agora se ele já venceu.
    partida = max(_prazo_da_rodada(janela['last_sync_at'], base)[0], timezone.now())
    return {
        'base': base, 'normal': normal, 'atual': janela.get('prorrogacao'), 'sugerido': partida + timezone.timedelta(days=1),
        'atalhos': [{'rot': f'+{n} dia{"s" if n > 1 else ""}', 'valor': partida + timezone.timedelta(days=n)} for n in (1, 2, 3, 7)],
        'historico': ProrrogacaoContestacao.objects.filter(base=base).select_related('criado_por')[:5],
    }


@login_required
@require_POST
def estender_prazo(request):
    """SUPERADMIN: a contestação da rede fica aberta até a data escolhida, sem sincronizar de novo."""
    from .views_resumo import e_superadmin
    base = request.POST.get('base')
    base = base if base in dict(ProrrogacaoContestacao.BASES) else ProrrogacaoContestacao.EXCLUSAO
    volta = redirect('contestacao:valores_list' if base == ProrrogacaoContestacao.PAGAMENTO else 'contestacao:exclusion_list')
    if not e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN estende o prazo da contestação.')
        return volta
    ultimo = _get_last_pagamento_sync_at() if base == ProrrogacaoContestacao.PAGAMENTO else _get_last_sync_at()
    if not ultimo:
        messages.error(request, 'Sincronize a planilha antes de estender o prazo.')
        return volta
    normal = ultimo + timezone.timedelta(days=SYNC_VALIDITY_DAYS)

    if request.POST.get('acao') == 'voltar':
        if ProrrogacaoContestacao.objects.filter(base=base, ativa=True).update(ativa=False):
            messages.success(request, f'Prazo estendido desfeito. Vale o normal: {timezone.localtime(normal):%d/%m/%Y às %H:%M}.')
        return volta

    try:
        prazo = parse_datetime(request.POST.get('prazo') or '')
    except ValueError:
        prazo = None
    if prazo and timezone.is_naive(prazo):
        prazo = timezone.make_aware(prazo)
    if not prazo:
        messages.error(request, 'Escolha a data e a hora até quando a contestação fica aberta.')
    elif prazo <= timezone.now():
        messages.error(request, 'A nova data precisa ser no futuro.')
    elif prazo <= normal:
        messages.error(request, f'O prazo normal já vai até {timezone.localtime(normal):%d/%m/%Y às %H:%M}. Escolha uma data depois dessa.')
    else:
        with transaction.atomic():
            ProrrogacaoContestacao.objects.filter(base=base, ativa=True).update(ativa=False)
            ProrrogacaoContestacao.objects.create(
                base=base, prazo=prazo, sincronizada_em=ultimo, criado_por=request.user,
                motivo=(request.POST.get('motivo') or '').strip()[:200])
        messages.success(request, f'Contestação aberta para a rede até {timezone.localtime(prazo):%d/%m/%Y às %H:%M}.')
    return volta
