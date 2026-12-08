from dataclasses import dataclass
from datetime import date, timedelta
import calendar
import functools
import logging
import os
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from django.conf import settings
from django.core.cache import cache, caches
from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from communications.models import CommunicationGroup
from users.models import User, Sector
from .models import SimulatorFactorSet, CoordinatorStoreAccess
from .sql_realizado import get_realized_sales_from_mysql, get_network_realized_sales_from_mysql, memo_do_request


logger = logging.getLogger(__name__)


def _local_cache():
    """Cache em memória local (por processo). Os helpers pequenos e muito
    frequentes NÃO devem ir ao Redis remoto (~200ms/op seria mais lento que a
    própria consulta). Cai no cache padrão se 'local' não estiver configurado."""
    try:
        return caches['local']
    except Exception:
        return cache


def _ttl_cache(ttl: int):
    """Cache leve por processo para lookups puros e repetidos.

    Muitos helpers de papel/grupo são chamados dezenas de vezes por request
    (ex.: ``get_user_role`` por usuário ao montar a lista de alvos). Eles só
    dependem de leituras que não mudam no meio do request, então um cache curto
    elimina as consultas duplicadas. Usa o cache LOCAL (memória do processo),
    nunca o Redis remoto. NÃO usar em funções cujo resultado precise refletir
    uma escrita imediata. Não afeta os valores de comissão calculados.
    """
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args):
            local = _local_cache()
            cache_key = 'simsvc:%s:%s' % (
                fn.__name__,
                ':'.join(str(getattr(a, 'id', a)) for a in args),
            )
            sentinel = object()
            hit = local.get(cache_key, sentinel)
            if hit is not sentinel:
                return hit
            value = fn(*args)
            local.set(cache_key, value, ttl)
            return value
        return wrapper
    return decorator


ROLE_CONSULTOR = 'consultor'
ROLE_GERENTE = 'gerente'
ROLE_COORDENADOR = 'coordenador'
ROLE_SUPERADMIN = 'superadmin'
ROLE_APART = 'aparte'

# Nome do grupo de comunicação que identifica usuários com comissionamento "A parte".
APARTE_GROUP_NAME = 'A PARTE'

# Pilares do comissionamento "A parte" (unificados, sem split A/B).
APARTE_PILLAR_ORDER = ['movel', 'fixa', 'smartphones', 'eletronicos', 'essenciais', 'seguros', 'sva']
APARTE_PILLAR_LABELS = {
    'movel': 'Móvel',
    'fixa': 'Fixa',
    'smartphones': 'Smartphones',
    'eletronicos': 'Eletrônicos',
    'essenciais': 'Essenciais',
    'seguros': 'Seguros',
    'sva': 'SVA',
}

# Grupo de comunicação SNIPER (configurado em /users/manage/groups/).
# Coordenadores neste grupo recebem 75% da comissão padrão.
SNIPER_GROUP_ID = 22

# Modos de visualização do simulador (espelham as três áreas das planilhas
# por loja/coordenador: PROJEÇÃO, REALIZADO e SIMULADOR).
VIEW_PROJECAO = 'projecao'
VIEW_REALIZADO = 'realizado'
VIEW_SIMULADOR = 'simulador'

VIEW_CHOICES = [
    (VIEW_PROJECAO, 'Projeção'),
    (VIEW_REALIZADO, 'Realizado'),
    (VIEW_SIMULADOR, 'Simulador'),
]

# Pilares utilizados no formulário do simulador (mesmas chaves de hunter)
SIMULATOR_INPUT_PILLARS = [
    ('movel', 'Móvel'),
    ('fixa', 'Fixa'),
    ('smartphones', 'Smartphones'),
    ('eletronicos_a', 'Eletrônicos - A'),
    ('eletronicos_b', 'Eletrônicos - B'),
    ('essenciais_a', 'Essenciais - A'),
    ('essenciais_b', 'Essenciais - B'),
    ('seguros', 'Seguros'),
    ('sva', 'SVA'),
]

# Versão exibida na UI: Eletrônicos A/B e Essenciais A/B aparecem unificados.
# As chaves continuam usando "_a" para que o backend trate o valor digitado
# como o total do pilar (B fica zero).
SIMULATOR_INPUT_PILLARS_DISPLAY = [
    ('movel', 'Móvel'),
    ('fixa', 'Fixa'),
    ('smartphones', 'Smartphones'),
    ('eletronicos_a', 'Eletrônicos'),
    ('essenciais_a', 'Essenciais'),
    ('seguros', 'Seguros'),
    ('sva', 'SVA'),
]

# Pilares usados nos seletores de Hunter (também unificam A/B).
HUNTER_PILLARS = [
    ('movel', 'Móvel'),
    ('fixa', 'Fixa'),
    ('smartphones', 'Smartphones'),
    ('eletronicos', 'Eletrônicos'),
    ('essenciais', 'Essenciais'),
    ('seguros', 'Seguros'),
    ('sva', 'SVA'),
]

WORKBOOK_FILES = {
    ROLE_CONSULTOR: 'CONSULTOR.xlsx',
    ROLE_GERENTE: 'GERENTE.xlsx',
    ROLE_COORDENADOR: 'COORDENADOR.xlsx',
}


@dataclass(frozen=True)
class FactorRangeSpec:
    key: str
    label: str
    cell_range: str
    columns: Tuple[str, ...] = ()


# Rótulos de coluna padrão por tipo de tabela (mais intuitivo na edição).
_COLS_3_PCT = ('Ating. Mín (%)', 'Ating. Máx (%)', 'Taxa (%)')
_COLS_4_PCT = ('Ating. Mín (%)', 'Ating. Máx (%)', 'Taxa A (%)', 'Taxa B (%)')
_COLS_PDV_3 = ('Ating. PDV Mín (%)', 'Ating. PDV Máx (%)', 'Taxa (%)')
_COLS_PDV_4 = ('Ating. PDV Mín (%)', 'Ating. PDV Máx (%)', 'Taxa A (%)', 'Taxa B (%)')
_COLS_SVA_PREMIUM = ('Qtd Mínima', 'Receita Mín (R$)', 'Taxa (%)')
_COLS_SVA_FIXED = ('Taxa Fixa (%)',)


FACTOR_RANGE_SPECS = {
    ROLE_CONSULTOR: [
        FactorRangeSpec('essenciais_commission', 'Essenciais - Comissão', 'B6:E8', _COLS_4_PCT),
        FactorRangeSpec('essenciais_premium_individual', 'Essenciais - Premiação Individual', 'B9:E10', _COLS_4_PCT),
        FactorRangeSpec('essenciais_premium_pdv', 'Essenciais - Premiação PDV', 'B11:E11', _COLS_PDV_4),
        FactorRangeSpec('movel_commission', 'Móvel - Comissão', 'I4:K6', _COLS_3_PCT),
        FactorRangeSpec('movel_premium_individual', 'Móvel - Premiação Individual', 'I7:K8', _COLS_3_PCT),
        FactorRangeSpec('movel_premium_pdv', 'Móvel - Premiação PDV', 'I9:K9', _COLS_PDV_3),
        FactorRangeSpec('fixa_commission', 'Fixa - Comissão', 'I12:K14', _COLS_3_PCT),
        FactorRangeSpec('fixa_premium_individual', 'Fixa - Premiação Individual', 'I15:K16', _COLS_3_PCT),
        FactorRangeSpec('fixa_premium_pdv', 'Fixa - Premiação PDV', 'I17:K17', _COLS_PDV_3),
        FactorRangeSpec('eletronicos_commission', 'Eletrônicos - Comissão', 'B16:E18', _COLS_4_PCT),
        FactorRangeSpec('eletronicos_premium_individual', 'Eletrônicos - Premiação Individual', 'B19:E20', _COLS_4_PCT),
        FactorRangeSpec('eletronicos_premium_pdv', 'Eletrônicos - Premiação PDV', 'B21:E21', _COLS_PDV_4),
        FactorRangeSpec('smartphones_commission', 'Smartphones - Comissão', 'B25:D26', _COLS_3_PCT),
        FactorRangeSpec('smartphones_premium_individual', 'Smartphones - Premiação Individual', 'B27:D27', _COLS_3_PCT),
        FactorRangeSpec('smartphones_premium_pdv', 'Smartphones - Premiação PDV', 'B28:D28', _COLS_PDV_3),
        FactorRangeSpec('seguros_commission', 'Seguros - Comissão', 'O4:Q6', _COLS_3_PCT),
        FactorRangeSpec('seguros_premium_individual', 'Seguros - Premiação Individual', 'O7:Q8', _COLS_3_PCT),
        FactorRangeSpec('seguros_premium_pdv', 'Seguros - Premiação PDV', 'O9:Q9', _COLS_PDV_3),
        FactorRangeSpec('sva_commission', 'SVA - Comissão (Vendeu Ganhou)', 'Q12:Q12', _COLS_SVA_FIXED),
        FactorRangeSpec('sva_premium_individual', 'SVA - Premiação Individual', 'O15:Q16', _COLS_SVA_PREMIUM),
        FactorRangeSpec('sva_premium_pdv', 'SVA - Premiação PDV', 'O17:Q17', _COLS_SVA_PREMIUM),
    ],
    ROLE_GERENTE: [
        FactorRangeSpec('essenciais_commission', 'Essenciais - Comissão', 'B34:E36', _COLS_4_PCT),
        FactorRangeSpec('essenciais_premium_individual', 'Essenciais - Premiação Individual', 'B37:E38', _COLS_4_PCT),
        FactorRangeSpec('essenciais_premium_pdv', 'Essenciais - Premiação PDV', 'B39:E39', _COLS_PDV_4),
        FactorRangeSpec('movel_commission', 'Móvel - Comissão', 'I32:K34', _COLS_3_PCT),
        FactorRangeSpec('movel_premium_individual', 'Móvel - Premiação Individual', 'I35:K36', _COLS_3_PCT),
        FactorRangeSpec('movel_premium_pdv', 'Móvel - Premiação PDV', 'I37:K37', _COLS_PDV_3),
        FactorRangeSpec('fixa_commission', 'Fixa - Comissão', 'I40:K42', _COLS_3_PCT),
        FactorRangeSpec('fixa_premium_individual', 'Fixa - Premiação Individual', 'I43:K44', _COLS_3_PCT),
        FactorRangeSpec('fixa_premium_pdv', 'Fixa - Premiação PDV', 'I45:K45', _COLS_PDV_3),
        FactorRangeSpec('eletronicos_commission', 'Eletrônicos - Comissão', 'B44:E46', _COLS_4_PCT),
        FactorRangeSpec('eletronicos_premium_individual', 'Eletrônicos - Premiação Individual', 'B47:E48', _COLS_4_PCT),
        FactorRangeSpec('eletronicos_premium_pdv', 'Eletrônicos - Premiação PDV', 'B49:E49', _COLS_PDV_4),
        FactorRangeSpec('smartphones_commission', 'Smartphones - Comissão', 'B53:D54', _COLS_3_PCT),
        FactorRangeSpec('smartphones_premium_individual', 'Smartphones - Premiação Individual', 'B55:D55', _COLS_3_PCT),
        FactorRangeSpec('smartphones_premium_pdv', 'Smartphones - Premiação PDV', 'B56:D56', _COLS_PDV_3),
        FactorRangeSpec('seguros_commission', 'Seguros - Comissão', 'O32:Q34', _COLS_3_PCT),
        FactorRangeSpec('seguros_premium_individual', 'Seguros - Premiação Individual', 'O35:Q36', _COLS_3_PCT),
        FactorRangeSpec('seguros_premium_pdv', 'Seguros - Premiação PDV', 'O37:Q37', _COLS_PDV_3),
        FactorRangeSpec('sva_commission', 'SVA - Comissão (Vendeu Ganhou)', 'Q40:Q40', _COLS_SVA_FIXED),
        FactorRangeSpec('sva_premium_individual', 'SVA - Premiação Individual', 'O43:Q44', _COLS_SVA_PREMIUM),
        FactorRangeSpec('sva_premium_pdv', 'SVA - Premiação PDV', 'O45:Q45', _COLS_SVA_PREMIUM),
    ],
    ROLE_COORDENADOR: [
        FactorRangeSpec('essenciais_commission', 'Essenciais - Comissão', 'B63:E67', _COLS_4_PCT),
        FactorRangeSpec('movel_commission', 'Móvel - Comissão', 'I61:K65', _COLS_3_PCT),
        FactorRangeSpec('fixa_commission', 'Fixa - Comissão', 'I68:K72', _COLS_3_PCT),
        FactorRangeSpec('eletronicos_commission', 'Eletrônicos - Comissão', 'B72:E76', _COLS_4_PCT),
        FactorRangeSpec('smartphones_commission', 'Smartphones - Comissão', 'B80:D83', _COLS_3_PCT),
        FactorRangeSpec('seguros_commission', 'Seguros - Comissão', 'O61:Q65', _COLS_3_PCT),
        FactorRangeSpec('sva_commission', 'SVA - Comissão (Vendeu Ganhou)', 'Q68:Q68', _COLS_SVA_FIXED),
    ],
}


DEFAULT_META_BY_ROLE = {
    ROLE_CONSULTOR: {
        'bonus_6_7_rate': 0.1,
        'hunter2_rate': 0.05,
        'hunter3_rate': 0.15,
    },
    ROLE_GERENTE: {
        'bonus_6_7_rate': 0.1,
        'hunter2_rate': 0.05,
        'hunter3_rate': 0.15,
        # Gerente operacional: fração da comissão do gerente de vendas da loja.
        'operacional_rate': 0.75,
    },
    ROLE_COORDENADOR: {
        'bonus_6_7_rate': 0.1,
        'hunter2_rate': 0.05,
        'hunter3_rate': 0.05,
        'sniper_rate': 0.75,
    },
}


PILLAR_ORDER = [
    'movel',
    'fixa',
    'smartphones',
    'eletronicos_a',
    'eletronicos_b',
    'essenciais_a',
    'essenciais_b',
    'seguros',
    'sva',
]


PILLAR_LABELS = {
    'movel': 'Móvel',
    'fixa': 'Fixa',
    'smartphones': 'Smartphones',
    'eletronicos_a': 'Eletrônicos - A',
    'eletronicos_b': 'Eletrônicos - B',
    'essenciais_a': 'Essenciais - A',
    'essenciais_b': 'Essenciais - B',
    'seguros': 'Seguros',
    'sva': 'SVA',
}


PILLAR_CONFIG_CONSULTOR = {
    'movel': {
        'meta_col': 'META_MOVEL',
        'proj_col': 'PROJ_MOVEL',
        'commission_key': 'movel_commission',
        'premium_key': 'movel_premium_individual',
        'pdv_premium_key': 'movel_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
    'fixa': {
        'meta_col': 'META_FIXA',
        'proj_col': 'PROJ_FIXA',
        'commission_key': 'fixa_commission',
        'premium_key': 'fixa_premium_individual',
        'pdv_premium_key': 'fixa_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
    'smartphones': {
        'meta_col': 'META_SMARTPHONE',
        'proj_col': 'PROJ_APARELHO',
        'commission_key': 'smartphones_commission',
        'premium_key': 'smartphones_premium_individual',
        'pdv_premium_key': 'smartphones_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
    'eletronicos_a': {
        'meta_col': 'META_ACESSORIO',
        'proj_col': 'PROJ_ELETRO_A',
        'proj_col_b': 'PROJ_ELETRO_B',
        'commission_key': 'eletronicos_commission',
        'premium_key': 'eletronicos_premium_individual',
        'pdv_premium_key': 'eletronicos_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
    'eletronicos_b': {
        'meta_col': 'META_ACESSORIO',
        'proj_col': 'PROJ_ELETRO_B',
        'commission_key': 'eletronicos_commission',
        'premium_key': 'eletronicos_premium_individual',
        'pdv_premium_key': 'eletronicos_premium_pdv',
        'rate_col': 4,
        'pdv_rate_col': 4,
    },
    'essenciais_a': {
        'meta_col': 'META_ESSENCIAIS',
        'proj_col': 'PROJ_ESSEN_A',
        'proj_col_b': 'PROJ_ESSEN_B',
        'commission_key': 'essenciais_commission',
        'premium_key': 'essenciais_premium_individual',
        'pdv_premium_key': 'essenciais_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
    'essenciais_b': {
        'meta_col': 'META_ESSENCIAIS',
        'proj_col': 'PROJ_ESSEN_B',
        'commission_key': 'essenciais_commission',
        'premium_key': 'essenciais_premium_individual',
        'pdv_premium_key': 'essenciais_premium_pdv',
        'rate_col': 4,
        'pdv_rate_col': 4,
    },
    'seguros': {
        'meta_col': 'META_SEGUROS',
        'proj_col': 'PROJ_SEGURO',
        'commission_key': 'seguros_commission',
        'premium_key': 'seguros_premium_individual',
        'pdv_premium_key': 'seguros_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
    'sva': {
        'meta_col': 'META_SVA',
        'proj_col': 'PROJ_SVA',
        'commission_key': 'sva_commission',
        'premium_key': 'sva_premium_individual',
        'pdv_premium_key': 'sva_premium_pdv',
        'rate_col': 3,
        'pdv_rate_col': 3,
    },
}

PILLAR_CONFIG_GERENTE = {
    **PILLAR_CONFIG_CONSULTOR,
}

PILLAR_CONFIG_COORDENADOR = {
    'movel': {
        'meta_col': 'META_MOVEL',
        'proj_col': 'PROJ_MOVEL',
        'commission_key': 'movel_commission',
        'rate_col': 3,
    },
    'fixa': {
        'meta_col': 'META_FIXA',
        'proj_col': 'PROJ_FIXA',
        'commission_key': 'fixa_commission',
        'rate_col': 3,
    },
    'smartphones': {
        'meta_col': 'META_SMARTPHONE',
        'proj_col': 'PROJ_APARELHO',
        'commission_key': 'smartphones_commission',
        'rate_col': 3,
    },
    'eletronicos_a': {
        'meta_col': 'META_ACESSORIO',
        'proj_col': 'PROJ_ELETRO_A',
        'proj_col_b': 'PROJ_ELETRO_B',
        'commission_key': 'eletronicos_commission',
        'rate_col': 3,
    },
    'eletronicos_b': {
        'meta_col': 'META_ACESSORIO',
        'proj_col': 'PROJ_ELETRO_B',
        'commission_key': 'eletronicos_commission',
        'rate_col': 4,
    },
    'essenciais_a': {
        'meta_col': 'META_ESSENCIAIS',
        'proj_col': 'PROJ_ESSEN_A',
        'proj_col_b': 'PROJ_ESSEN_B',
        'commission_key': 'essenciais_commission',
        'rate_col': 3,
    },
    'essenciais_b': {
        'meta_col': 'META_ESSENCIAIS',
        'proj_col': 'PROJ_ESSEN_B',
        'commission_key': 'essenciais_commission',
        'rate_col': 4,
    },
    'seguros': {
        'meta_col': 'META_SEGUROS',
        'proj_col': 'PROJ_SEGURO',
        'commission_key': 'seguros_commission',
        'rate_col': 3,
    },
    'sva': {
        'meta_col': 'META_SVA',
        'proj_col': 'PROJ_SVA',
        'commission_key': 'sva_commission',
        'rate_col': 1,
    },
}


def normalize_text(value: Any) -> str:
    raw = str(value or '').strip().upper()
    raw = unicodedata.normalize('NFKD', raw)
    return ''.join(ch for ch in raw if not unicodedata.combining(ch))


def to_float(value: Any) -> float:
    try:
        if value is None:
            return 0.0
        if isinstance(value, str):
            s = value.strip()
            if not s:
                return 0.0
            # remove prefixo monetário e espaços
            s = s.replace('R$', '').replace('r$', '').replace(' ', '')
            # aceita formato brasileiro "1.234,56" e formato simples "1234.56"
            if ',' in s:
                s = s.replace('.', '').replace(',', '.')
            return float(s)
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def get_workbook_path(role: str) -> str:
    filename = WORKBOOK_FILES.get(role)
    if not filename:
        raise ValueError(f"Arquivo de planilha não definido para role {role}.")
    return str(settings.BASE_DIR / filename)


def read_range(ws, cell_range: str) -> List[List[Optional[float]]]:
    values: List[List[Optional[float]]] = []
    for row in ws[cell_range]:
        row_values = []
        for cell in row:
            if cell.value is None:
                row_values.append(None)
            else:
                try:
                    row_values.append(float(cell.value))
                except (TypeError, ValueError):
                    row_values.append(None)
        values.append(row_values)
    return values


def load_default_factor_data(role: str) -> Dict[str, Any]:
    path = get_workbook_path(role)
    workbook = load_workbook(path, data_only=True)
    sheet = workbook['FATORES']
    ranges = {}
    for spec in FACTOR_RANGE_SPECS[role]:
        ranges[spec.key] = read_range(sheet, spec.cell_range)

    meta = DEFAULT_META_BY_ROLE.get(role, {}).copy()
    simulator_sheet = workbook.sheetnames[4] if len(workbook.sheetnames) > 4 else workbook.sheetnames[-1]
    simulator_ws = workbook[simulator_sheet]

    if role in (ROLE_CONSULTOR, ROLE_GERENTE):
        bonus_value = simulator_ws['S15'].value
        meta['bonus_6_7_rate'] = to_float(bonus_value) or meta.get('bonus_6_7_rate', 0.1)
    elif role == ROLE_COORDENADOR:
        bonus_value = simulator_ws['J15'].value
        meta['bonus_6_7_rate'] = to_float(bonus_value) or meta.get('bonus_6_7_rate', 0.1)

    return {
        'ranges': ranges,
        'meta': meta,
    }


def get_default_factor_data(role: str) -> Dict[str, Any]:
    """``load_default_factor_data`` com cache invalidado pelo mtime do arquivo.

    Abrir o XLSX com openpyxl custa ~2,5s e o resultado só muda quando a
    planilha é substituída. Sem cache, esse custo era pago em toda chamada de
    ``get_factor_set`` — inclusive uma vez por usuário nas telas que calculam
    várias pessoas de uma vez.
    """
    path = get_workbook_path(role)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        stamp = 0
    cache_key = f'simulator_default_factors_{role}_{stamp}'
    # Memória do processo antes do Redis remoto (a chave já muda com a planilha).
    local = _local_cache()
    cached = local.get(cache_key)
    if cached is not None:
        return cached
    cached = cache.get(cache_key)
    if cached is not None:
        local.set(cache_key, cached, 3600)
        return cached
    data = load_default_factor_data(role)
    cache.set(cache_key, data, 3600)
    local.set(cache_key, data, 3600)
    return data


def get_factor_set(role: str, updated_by: Optional[User] = None) -> SimulatorFactorSet:
    defaults = get_default_factor_data(role)
    factor_set, created = SimulatorFactorSet.objects.get_or_create(
        role=role,
        defaults={
            'data': defaults,
            'updated_by': updated_by,
        },
    )

    if not created:
        data = factor_set.data or {}
        ranges = data.get('ranges', {})
        meta = data.get('meta', {})
        refreshed = False
        for spec in FACTOR_RANGE_SPECS[role]:
            if spec.key not in ranges:
                ranges[spec.key] = defaults['ranges'].get(spec.key, [])
                refreshed = True
        for key, value in defaults.get('meta', {}).items():
            if key not in meta:
                meta[key] = value
                refreshed = True
        if refreshed:
            factor_set.data = {'ranges': ranges, 'meta': meta}
            if updated_by:
                factor_set.updated_by = updated_by
            factor_set.save()

    return factor_set


def load_dataframe(role: str, sheet_name: str) -> pd.DataFrame:
    cache_key = f"simulator_df_{role}_{sheet_name}"
    # Memória do processo primeiro: buscar o DataFrame no Redis remoto a cada
    # cálculo custava uma ida e volta de rede por planilha (08/12/2026). A chave
    # local leva o mtime do arquivo, então planilha trocada não usa a cópia velha.
    path = get_workbook_path(role)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        stamp = 0
    local_key = f'{cache_key}_{stamp}'
    local = _local_cache()
    df = local.get(local_key)
    if df is not None:
        return df
    df = cache.get(cache_key)
    if df is None:
        df = pd.read_excel(path, sheet_name=sheet_name, engine='openpyxl')
        cache.set(cache_key, df, 300)
    local.set(local_key, df, 300)
    return df


def find_row_by_name(df: pd.DataFrame, col: str, name: str) -> Optional[pd.Series]:
    if col not in df.columns:
        return None
    target = normalize_text(name)
    for _, row in df.iterrows():
        value = normalize_text(row.get(col, ''))
        if value == target:
            return row
    for _, row in df.iterrows():
        value = normalize_text(row.get(col, ''))
        if target and value and (target in value or value in target):
            return row
    return None


def sumifs(df: pd.DataFrame, sum_col: str, filter_col: str, filter_value: str) -> float:
    if sum_col not in df.columns or filter_col not in df.columns:
        return 0.0
    target = normalize_text(filter_value)
    total = 0.0
    for _, row in df.iterrows():
        value = normalize_text(row.get(filter_col, ''))
        if value == target:
            total += to_float(row.get(sum_col))
    return total


def get_pdvs_of_coord(df: pd.DataFrame, coord_name: str) -> List[str]:
    """Lista PDVs únicos (normalizados) da planilha que pertencem a uma COORDENAÇÃO."""
    if not coord_name or 'COORDENAÇÃO' not in df.columns or 'PDV' not in df.columns:
        return []
    target = normalize_text(coord_name)
    seen: set = set()
    result: List[str] = []
    for _, row in df.iterrows():
        if normalize_text(row.get('COORDENAÇÃO', '')) != target:
            continue
        pdv_val = str(row.get('PDV') or '').strip()
        if not pdv_val:
            continue
        key = normalize_text(pdv_val)
        if key in seen:
            continue
        seen.add(key)
        result.append(pdv_val)
    return result


def vlookup(value: float, table: List[List[Optional[float]]], col_index: int) -> float:
    if not table:
        return 0.0
    best_row = None
    for row in table:
        if not row:
            continue
        threshold = row[0] if row[0] is not None else None
        if threshold is None:
            continue
        if value >= threshold:
            best_row = row
    if best_row is None:
        return 0.0
    idx = col_index - 1
    if idx < 0 or idx >= len(best_row):
        return 0.0
    return to_float(best_row[idx])


def pdv_threshold_rate(table: List[List[Optional[float]]], col_index: int) -> Tuple[float, float]:
    if not table or not table[0]:
        return 0.0, 0.0
    threshold = to_float(table[0][0])
    idx = col_index - 1
    rate = 0.0
    if 0 <= idx < len(table[0]):
        rate = to_float(table[0][idx])
    return threshold, rate


@_ttl_cache(60)
def get_aparte_group_id() -> Optional[int]:
    """ID do grupo 'A PARTE' (cacheável; o objeto em si é recarregado sob demanda)."""
    group = CommunicationGroup.objects.filter(name__iexact=APARTE_GROUP_NAME).first()
    if not group:
        group = CommunicationGroup.objects.filter(name__icontains=APARTE_GROUP_NAME).first()
    return group.id if group else None


def get_aparte_group() -> Optional['CommunicationGroup']:
    """Retorna o grupo de comunicação 'A PARTE' (comissionamento à parte)."""
    group_id = get_aparte_group_id()
    if not group_id:
        return None
    return CommunicationGroup.objects.filter(id=group_id).first()


def is_aparte_user(user: User) -> bool:
    """Indica se o usuário pertence ao grupo 'A PARTE'."""
    group = get_aparte_group()
    if not group:
        return False
    try:
        return group.members.filter(id=user.id).exists()
    except Exception:
        return False


def get_all_aparte_users() -> List[User]:
    """Usuários com comissionamento 'A parte' (membros do grupo 'A PARTE')."""
    group = get_aparte_group()
    if not group:
        return []
    return list(
        group.members.filter(is_active=True).order_by('first_name', 'last_name')
    )


@_ttl_cache(60)
def get_user_role(user: User) -> str:
    if user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN':
        return ROLE_SUPERADMIN

    # Comissionamento "A parte" tem prioridade: o usuário usa o modelo de fatores
    # sobre o atingimento da rede, independente de ser CN/gerente.
    if is_aparte_user(user):
        return ROLE_APART

    # Grupo SNIPER (id=22) tem prioridade sobre COORDENADORES: snipers usam o
    # cálculo de coordenador (75% do coordenador atribuído).
    if is_sniper_user(user):
        return ROLE_COORDENADOR

    # Grupo COORDENADORES tem prioridade (membros podem ter qualquer hierarquia).
    coord_group = CommunicationGroup.objects.filter(name__icontains='COORDENADORES').first()
    if coord_group and coord_group.members.filter(id=user.id).exists():
        return ROLE_COORDENADOR

    if getattr(user, 'hierarchy', None) == 'SUPERVISOR':
        primary_sector = getattr(user, 'primary_sector', None)
        sector_name = (primary_sector.name if primary_sector else '').lower()
        if 'comercial' in sector_name:
            return ROLE_COORDENADOR

    # Gerente operacional (pelo cargo, mesmo fora do grupo GERENTES) usa o cálculo
    # de gerente: recebe 75% da comissão do gerente de vendas da mesma loja.
    if is_gerente_operacional(user):
        return ROLE_GERENTE

    if getattr(user, 'hierarchy', None) == 'PADRAO':
        gerente_group = CommunicationGroup.objects.filter(name__icontains='GERENTES').first()
        if gerente_group and gerente_group.members.filter(id=user.id).exists():
            return ROLE_GERENTE
        return ROLE_CONSULTOR

    return ROLE_CONSULTOR


def _nome_do_setor_principal(user) -> str:
    primary_sector = getattr(user, 'primary_sector', None)
    return primary_sector.name if primary_sector else ''


def get_user_roles(users) -> Dict[int, str]:
    """``{user.id: papel}`` de vários usuários — a mesma regra de ``get_user_role``.

    A lista do seletor do simulador chamava ``get_user_role`` pessoa a pessoa
    (~6 consultas cada: grupos A PARTE, SNIPER, COORDENADORES e GERENTES); aqui
    cada grupo é lido uma vez para a lista toda (08/12/2026).
    """
    users = list(users)
    if not users:
        return {}
    # Mesmo cache por processo do get_user_role (60 s): quem já está lá não é
    # recalculado, e o que for calculado aqui também serve ao get_user_role.
    local = _local_cache()
    chaves = {u.id: 'simsvc:get_user_role:%s' % u.id for u in users}
    em_cache = local.get_many(list(chaves.values()))
    papeis: Dict[int, str] = {uid: em_cache[k] for uid, k in chaves.items() if k in em_cache}
    users = [u for u in users if u.id not in papeis]
    if not users:
        return papeis
    ids = [u.id for u in users]

    def membros(group) -> set:
        if not group:
            return set()
        return set(group.members.filter(id__in=ids).values_list('id', flat=True))

    aparte_ids = membros(get_aparte_group())
    sniper_ids = set(User.objects.filter(id__in=ids, communication_groups__id=SNIPER_GROUP_ID)
                     .values_list('id', flat=True))
    coord_ids = membros(CommunicationGroup.objects.filter(name__icontains='COORDENADORES').first())
    gerente_ids = None  # só lido se houver alguém PADRÃO que chegue lá

    novos: Dict[int, str] = {}
    for user in users:
        hierarchy = getattr(user, 'hierarchy', None)
        if user.is_superuser or hierarchy == 'SUPERADMIN':
            papel = ROLE_SUPERADMIN
        elif user.id in aparte_ids:
            papel = ROLE_APART
        elif user.id in sniper_ids or user.id in coord_ids:
            papel = ROLE_COORDENADOR
        elif hierarchy == 'SUPERVISOR' and 'comercial' in _nome_do_setor_principal(user).lower():
            papel = ROLE_COORDENADOR
        elif is_gerente_operacional(user):
            papel = ROLE_GERENTE
        elif hierarchy == 'PADRAO':
            if gerente_ids is None:
                gerente_ids = membros(CommunicationGroup.objects.filter(name__icontains='GERENTES').first())
            papel = ROLE_GERENTE if user.id in gerente_ids else ROLE_CONSULTOR
        else:
            papel = ROLE_CONSULTOR
        novos[user.id] = papel
    local.set_many({chaves[uid]: papel for uid, papel in novos.items()}, 60)
    papeis.update(novos)
    return papeis


def get_coordinator_sectors(user: User) -> List[Sector]:
    access = CoordinatorStoreAccess.objects.filter(coordinator=user).first()
    if access and access.sectors.exists():
        return list(access.sectors.all())
    return list(Sector.objects.filter(name__icontains='loja'))


def _group_member_ids(name_filter: str, exact: bool = False) -> List[int]:
    """Retorna ids dos membros de um CommunicationGroup pelo nome."""
    qs = CommunicationGroup.objects.all()
    if exact:
        qs = qs.filter(name__iexact=name_filter)
    else:
        qs = qs.filter(name__icontains=name_filter)
    group = qs.first()
    if not group:
        return []
    return list(group.members.values_list('id', flat=True))


@_ttl_cache(60)
def get_simulator_excluded_user_ids() -> set:
    """IDs de usuários que devem ser ocultados na seleção do /simulator:
    - PADRÃO que pertencem aos grupos ADMINS ou RECEPCIONISTAS
    """
    admin_ids = set(_group_member_ids('ADMINS', exact=True))
    recep_ids = set(_group_member_ids('RECEPCIONISTAS'))

    excluded: set = set()
    padrao_in_admin_or_recep = User.objects.filter(
        hierarchy='PADRAO', id__in=(admin_ids | recep_ids)
    ).values_list('id', flat=True)
    excluded.update(padrao_in_admin_or_recep)
    return excluded


def get_all_consultors() -> List[User]:
    gerente_group = CommunicationGroup.objects.filter(name__icontains='GERENTES').first()
    gerente_ids = []
    if gerente_group:
        gerente_ids = list(gerente_group.members.values_list('id', flat=True))
    coord_group = CommunicationGroup.objects.filter(name__icontains='COORDENADORES').first()
    coord_ids = []
    if coord_group:
        coord_ids = list(coord_group.members.values_list('id', flat=True))
    excluded = get_simulator_excluded_user_ids()
    return list(
        User.objects.filter(hierarchy='PADRAO', is_active=True)
        .exclude(id__in=gerente_ids)
        .exclude(id__in=coord_ids)
        .exclude(id__in=excluded)
        .order_by('first_name', 'last_name')
    )


def get_all_gerentes() -> List[User]:
    gerente_group = CommunicationGroup.objects.filter(name__icontains='GERENTES').first()
    if not gerente_group:
        return []
    coord_group = CommunicationGroup.objects.filter(name__icontains='COORDENADORES').first()
    coord_ids = []
    if coord_group:
        coord_ids = list(coord_group.members.values_list('id', flat=True))
    excluded = get_simulator_excluded_user_ids()
    # Gerente operacional entra pelo cargo, mesmo fora do grupo: ele precisa
    # aparecer no seletor para ver os 75% do gerente de vendas da loja.
    ids = set(gerente_group.members.filter(is_active=True).values_list('id', flat=True))
    ids |= {u.id for u in User.objects.filter(is_active=True, job_title__icontains='OPERACIONAL')
            if is_gerente_operacional(u)}
    return list(
        User.objects.filter(id__in=ids, is_active=True)
        .exclude(id__in=coord_ids)
        .exclude(id__in=excluded)
        .order_by('first_name', 'last_name')
    )


def get_all_coordinators() -> List[User]:
    """Coordenadores = membros do grupo COORDENADORES (CommunicationGroup)."""
    coord_group = CommunicationGroup.objects.filter(name__icontains='COORDENADORES').first()
    if not coord_group:
        return []
    excluded = get_simulator_excluded_user_ids()
    return list(
        coord_group.members.filter(is_active=True)
        .exclude(id__in=excluded)
        .order_by('first_name', 'last_name')
    )


def get_all_snipers() -> List[User]:
    """Snipers = membros do grupo SNIPER (id=22)."""
    sniper_group = CommunicationGroup.objects.filter(id=SNIPER_GROUP_ID).first()
    if not sniper_group:
        return []
    return list(
        sniper_group.members.filter(is_active=True)
        .order_by('first_name', 'last_name')
    )


def is_sniper_user(user: User) -> bool:
    """Indica se o usuário pertence ao grupo SNIPER (id=22)."""
    try:
        return user.communication_groups.filter(id=SNIPER_GROUP_ID).exists()
    except Exception:
        return False


def get_sniper_coordinator(user: User) -> Optional[User]:
    """Retorna o coordenador atribuído ao sniper (ou None)."""
    from .models import SniperAssignment
    assignment = (
        SniperAssignment.objects
        .filter(sniper=user)
        .select_related('coordinator')
        .first()
    )
    return assignment.coordinator if assignment else None


# Grupos "carteira" usados para descobrir o coordenador de consultores que não
# têm COORDENAÇÃO preenchida na planilha. O nome retornado bate com o valor da
# coluna COORDENAÇÃO da planilha (ex.: 'ARIEL'), pois é o mesmo usado por
# all_pillars_ok / bonus_6_7_ok e pelos sumifs de meta da coordenação.
CARTEIRA_COORDINATOR_GROUPS = [
    ('CN CARTEIRA ARIEL', 'ARIEL'),
    ('CN CARTEIRA THAYANDRA', 'THAYANDRA'),
    ('CN CARTEIRA LUIZ', 'LUIZ'),
]


def get_coordinator_from_carteira_group(user: User) -> str:
    """Resolve o coordenador de um consultor pelos grupos 'CN CARTEIRA <nome>'.

    Fallback para quando a planilha não traz a COORDENAÇÃO do consultor.
    Retorna o nome do coordenador (ex.: 'ARIEL') ou '' se não pertencer a nenhum.
    """
    for group_name, coord_name in CARTEIRA_COORDINATOR_GROUPS:
        group = CommunicationGroup.objects.filter(name__iexact=group_name).first()
        if not group:
            group = CommunicationGroup.objects.filter(name__icontains=group_name).first()
        if group and group.members.filter(id=user.id).exists():
            return coord_name
    return ''


def get_hunter_levels_from_request(request) -> Dict[str, int]:
    levels = {}
    for key in ['movel', 'fixa', 'smartphones', 'eletronicos', 'essenciais', 'seguros', 'sva']:
        value = request.GET.get(f'hunter_{key}', request.POST.get(f'hunter_{key}', '0'))
        try:
            levels[key] = int(value)
        except (TypeError, ValueError):
            levels[key] = 0
    return levels


# Acelerador de Microindicadores (visão de consultor): marcado no simulador, soma
# esta fração ao ganho total. É uma opção da tela, como os níveis Hunter — viaja
# na URL (?acelerador=1), não fica gravada e não entra nas médias da rede.
ACELERADOR_MICROINDICADORES_RATE = 0.10


def get_acelerador_from_request(request) -> bool:
    """Checkbox "Acelerador de Microindicadores": marcado, chega como ``acelerador=1``."""
    value = request.GET.get('acelerador', request.POST.get('acelerador', ''))
    return str(value).strip().lower() in ('1', 'on', 'true')


def all_pillars_ok(att_map: Dict[str, float], coordinator_name: str, threshold: float,
                   exige_fixa: Optional[bool] = None) -> bool:
    is_ariel = normalize_text(coordinator_name) == 'ARIEL' if exige_fixa is None else not exige_fixa
    if is_ariel:
        required = ['movel', 'smartphones', 'eletronicos', 'essenciais', 'seguros', 'sva']
    else:
        required = ['movel', 'fixa', 'smartphones', 'eletronicos', 'essenciais', 'seguros', 'sva']
    return all(att_map.get(key, 0.0) >= threshold for key in required)


def bonus_6_7_ok(att_map: Dict[str, float], coordinator_name: str,
                 exige_fixa: Optional[bool] = None) -> bool:
    """Todos os pilares a 100%.

    A coordenação do interior não tem meta de Fixa, então Fixa não conta para
    ela. Antes isso era reconhecido pelo nome ("ARIEL"); quem passa
    ``exige_fixa`` decide pelas lojas — carteira sem meta de Fixa não exige Fixa.
    """
    is_ariel = normalize_text(coordinator_name) == 'ARIEL' if exige_fixa is None else not exige_fixa
    if is_ariel:
        required = ['movel', 'smartphones', 'eletronicos', 'essenciais', 'seguros', 'sva']
    else:
        required = ['movel', 'fixa', 'smartphones', 'eletronicos', 'essenciais', 'seguros', 'sva']
    if not required:
        return False
    return min(att_map.get(key, 0.0) for key in required) >= 1.0


def build_pillar_values(meta: float, proj: float) -> Tuple[float, float, float]:
    attainment = proj / meta if meta else 0.0
    return meta, proj, attainment


def build_group_values(meta: float, proj_a: float, proj_b: float) -> Tuple[float, float, float, float]:
    total_proj = proj_a + proj_b
    attainment = total_proj / meta if meta else 0.0
    return meta, proj_a, proj_b, attainment


def _easter_sunday(year: int) -> date:
    """Calcula o domingo de Páscoa (algoritmo de Meeus/Jones/Butcher)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _br_national_holidays(year: int) -> set:
    """Feriados nacionais brasileiros (fixos + móveis baseados na Páscoa)."""
    easter = _easter_sunday(year)
    return {
        date(year, 1, 1),   # Confraternização Universal
        easter - timedelta(days=48),  # Carnaval (segunda)
        easter - timedelta(days=47),  # Carnaval (terça)
        easter - timedelta(days=2),   # Sexta-feira Santa
        date(year, 4, 21),  # Tiradentes
        date(year, 5, 1),   # Dia do Trabalho
        easter + timedelta(days=60),  # Corpus Christi
        date(year, 9, 7),   # Independência
        date(year, 10, 12), # N. S. Aparecida
        date(year, 11, 2),  # Finados
        date(year, 11, 15), # Proclamação da República
        date(year, 12, 25), # Natal
    }


def get_business_days_info(reference_date: Optional[date] = None) -> Tuple[int, int]:
    """Retorna (dias_uteis_passados_ate_ontem, dias_uteis_totais_no_mes).

    Considera seg-sex e exclui feriados nacionais brasileiros (fixos + móveis).
    Usa sempre D-1 (ontem) como corte — o dia atual não conta porque os
    dados de venda só ficam consolidados no fechamento do dia anterior.
    """
    if reference_date is None:
        reference_date = timezone.localdate()
    cutoff = reference_date - timedelta(days=1)
    year, month = reference_date.year, reference_date.month
    _, days_in_month = calendar.monthrange(year, month)
    br_holidays = _br_national_holidays(year)

    total_du = 0
    passed_du = 0
    for day in range(1, days_in_month + 1):
        d = date(year, month, day)
        if d.weekday() >= 5:  # sáb/dom
            continue
        if d in br_holidays:
            continue
        total_du += 1
        if d <= cutoff:
            passed_du += 1
    return passed_du, total_du


def project_from_realized(realized_value: float, du_passed: int, du_total: int) -> float:
    """Projeta valor mensal: realizado / DU_passados * DU_totais.

    Se ainda não houve dia útil no mês, retorna o próprio realizado.
    """
    if du_passed <= 0:
        return float(realized_value or 0.0)
    return float(realized_value or 0.0) / du_passed * du_total


def _get_sim_input(simulator_inputs: Optional[Dict[str, Any]], pillar: str, field: str, default: float = 0.0) -> float:
    """Lê um valor enviado pelo formulário 'Simulador' para um pilar."""
    if not simulator_inputs:
        return default
    raw = simulator_inputs.get(f"{pillar}__{field}")
    if raw is None or raw == '':
        return default
    return to_float(raw)


def _get_sim_input_optional(simulator_inputs: Optional[Dict[str, Any]], pillar: str, field: str) -> Optional[float]:
    """Igual ao _get_sim_input, mas devolve None se o usuário não preencheu."""
    if not simulator_inputs:
        return None
    raw = simulator_inputs.get(f"{pillar}__{field}")
    if raw is None or raw == '':
        return None
    return to_float(raw)


# O formulário exibe Eletrônicos/Essenciais unificados, mas envia os valores na
# chave "_a" (ver SIMULATOR_INPUT_PILLARS_DISPLAY). Os cálculos, por outro lado,
# guardam a meta na chave unificada. O alias abaixo liga os dois lados.
SIMULATOR_META_INPUT_ALIASES = {
    'eletronicos': ('eletronicos', 'eletronicos_a'),
    'essenciais': ('essenciais', 'essenciais_a'),
}


def _get_sim_meta_override(simulator_inputs: Optional[Dict[str, Any]], pillar: str) -> Optional[float]:
    """Meta digitada no simulador, aceitando a chave unificada e a variante "_a"."""
    for key in SIMULATOR_META_INPUT_ALIASES.get(pillar, (pillar,)):
        value = _get_sim_input_optional(simulator_inputs, key, 'meta')
        if value is not None:
            return value
    return None


# ---------------------------------------------------------------------------
# Metas vindas do módulo Power BI (/power-bi/metas/)
# ---------------------------------------------------------------------------

POWER_BI_PILAR_MAP = {
    'MOVEL': 'movel',
    'MÓVEL': 'movel',
    'FIXA': 'fixa',
    'SMARTPHONE': 'smartphones',
    'SMARTPHONES': 'smartphones',
    'ELETRONICOS': 'eletronicos',
    'ELETRÔNICOS': 'eletronicos',
    'ESSENCIAIS': 'essenciais',
    'SEGURO': 'seguros',
    'SEGUROS': 'seguros',
    'SVA': 'sva',
}


def get_store_name_from_user(user) -> str:
    """Extrai o nome da loja a partir do setor do usuário.

    Aceita setores como "Loja Anchieta", "LOJA - JARDIM CAMBURI", etc.
    Retorna a string normalizada (maiúsculas, sem acentos extras) usada nas
    planilhas Power BI / Simulador.
    """
    sector = getattr(user, 'sector', None) or getattr(user, 'primary_sector', None)
    return nome_da_loja(sector)


def nome_da_loja(sector) -> str:
    """"Loja Glória" → "GLÓRIA": o nome da loja como as planilhas e o MySQL escrevem."""
    if not sector:
        return ''
    raw = (sector.name or '').strip()
    if not raw:
        return ''
    lowered = raw.lower()
    if 'loja' not in lowered:
        return raw.upper()
    cleaned = raw
    for prefix in ('Loja', 'LOJA', 'loja'):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
            break
    cleaned = cleaned.lstrip(' -–—:').strip()
    return cleaned.upper()


def _latest_goal_upload():
    from power_bi.models import GoalUpload
    # Uma consulta por cálculo (dentro do realized_prefetch), não uma por pilar/loja.
    return memo_do_request('latest_goal_upload',
                           lambda: GoalUpload.objects.order_by('-year', '-month').first())


def _power_bi_goal_maps() -> Dict[str, Dict[str, Dict[str, float]]]:
    """Índices ``{nome_normalizado: {pilar: meta}}`` da carga mais recente.

    Evita uma varredura de GoalEntry por usuário: telas que calculam muita
    gente (ex.: médias da rede) fariam centenas de consultas idênticas.
    A chave inclui ``updated_at``, então reimportar a carga invalida o cache.
    """
    # O cálculo de uma pessoa pede estes mapas ~10-17 vezes: dentro do
    # realized_prefetch eles são montados uma vez só (08/12/2026).
    return memo_do_request('pb_goal_maps', _power_bi_goal_maps_carregar)


def _power_bi_goal_maps_carregar() -> Dict[str, Dict[str, Dict[str, float]]]:
    from power_bi.models import GoalEntry

    upload = _latest_goal_upload()
    if not upload:
        return {'cn': {}, 'pdv': {}}

    cache_key = f'simulator_pb_goal_maps_{upload.id}_{upload.updated_at.timestamp()}'
    local = _local_cache()
    cached = local.get(cache_key)
    if cached is not None:
        return cached
    cached = cache.get(cache_key)
    if cached is not None:
        local.set(cache_key, cached, 300)
        return cached

    cn: Dict[str, Dict[str, float]] = {}
    pdv: Dict[str, Dict[str, float]] = {}
    for entry in GoalEntry.objects.filter(upload=upload).only(
        'sheet_type', 'user_name', 'store_name', 'pilar', 'goal_value'
    ):
        pilar_key = POWER_BI_PILAR_MAP.get((entry.pilar or '').upper().strip())
        if not pilar_key:
            continue
        if entry.sheet_type == 'METAS_CN_REAL':
            bucket = cn.setdefault(normalize_text(entry.user_name), {})
        elif entry.sheet_type == 'META_PDV_REAL':
            bucket = pdv.setdefault(normalize_text(entry.store_name), {})
        else:
            continue
        try:
            value = float(entry.goal_value or 0)
        except (TypeError, ValueError):
            value = 0.0
        bucket[pilar_key] = bucket.get(pilar_key, 0.0) + value

    maps = {'cn': cn, 'pdv': pdv}
    cache.set(cache_key, maps, 300)
    local.set(cache_key, maps, 300)
    return maps


def get_metas_from_power_bi(user_name: str = '', store_name: str = '') -> Dict[str, float]:
    """Devolve metas (chave: pilar do simulador) para o consultor ou para o PDV.

    - Se ``user_name`` for fornecido, busca em METAS_CN_REAL.
    - Se ``store_name`` for fornecido, busca em META_PDV_REAL.
    - Pilares ausentes ficam em 0.0.
    """
    maps = _power_bi_goal_maps()
    if user_name:
        return dict(maps['cn'].get(normalize_text(user_name), {}))
    if store_name:
        return dict(maps['pdv'].get(normalize_text(store_name), {}))
    return {}


def pdvs_da_carteira(user) -> List[str]:
    """Lojas que o coordenador tem em /simulator/admin/stores/ (CoordinatorStoreAccess).

    É a fonte do cálculo do coordenador. A coluna COORDENAÇÃO da planilha
    guarda o nome de quem coordenava em maio: coordenador novo (Pedro, João)
    não aparecia lá e saía zerado, e quem trocou de lojas (Luiz) continuava
    calculado com as antigas. Sem carteira cadastrada devolve lista vazia — aí
    o cálculo volta para a planilha, como antes. Diferente de
    ``get_coordinator_sectors``, que sem carteira libera todas as lojas para a
    tela: aqui isso somaria a rede inteira na comissão.
    """
    access = CoordinatorStoreAccess.objects.filter(coordinator=user).first()
    if not access:
        return []
    nomes = []
    for sector in access.sectors.order_by('name'):
        nome = nome_da_loja(sector)
        if nome and nome not in nomes:
            nomes.append(nome)
    return nomes


# Pilar do simulador → coluna de meta da planilha (reserva quando a loja não
# tem meta no Power BI). Fixa fica de fora de propósito: ver meta_fixa_da_coordenacao.
COLUNAS_META_PLANILHA = {
    'movel': 'META_MOVEL',
    'smartphones': 'META_SMARTPHONE',
    'eletronicos': 'META_ACESSORIO',
    'essenciais': 'META_ESSENCIAIS',
    'seguros': 'META_SEGUROS',
    'sva': 'META_SVA',
}


def coordenacao_pela_carteira(pdv: str) -> Tuple[str, List[str]]:
    """(coordenador, lojas) da carteira de /simulator/admin/stores/ que tem esta loja.

    Reserva para loja que a planilha de comissão não traz — as de SP (Itaim
    Paulista, Embu das Artes, Carapicuíba) não têm linha nela, então a
    coluna COORDENAÇÃO não existia e "Meta / Proj. / Ating. Coord." saíam em
    branco. A carteira do coordenador já é a fonte do cálculo dele mesmo.
    Com mais de uma carteira com a loja, vale a do coordenador ativo.
    """
    alvo = normalize_text(pdv)
    if not alvo:
        return '', []
    # "Loja Serra Sede" (o setor de quem não está na planilha) e "SERRA SEDE" são a mesma loja.
    if alvo.startswith('LOJA '):
        alvo = alvo[5:].lstrip(' -:').strip()
    # As lojas de cada carteira já vêm ordenadas pelo nome no prefetch: antes o
    # ``order_by`` no laço ignorava o prefetch e fazia uma consulta por carteira.
    from django.db.models import Prefetch
    acessos = (CoordinatorStoreAccess.objects.select_related('coordinator')
               .prefetch_related(Prefetch('sectors', queryset=Sector.objects.order_by('name')))
               .order_by('-coordinator__is_active', 'id'))
    for acesso in acessos:
        lojas = []
        for sector in acesso.sectors.all():
            nome = nome_da_loja(sector)
            if nome and nome not in lojas:
                lojas.append(nome)
        if alvo in {normalize_text(n) for n in lojas}:
            c = acesso.coordinator
            return (c.first_name or c.get_full_name() or c.email or '').strip().upper(), lojas
    return '', []


def metas_das_lojas(pdvs: List[str], realized: pd.DataFrame) -> Dict[str, float]:
    """Meta da coordenação = soma das metas das lojas dela.

    Cada pilar soma META_PDV_REAL do Power BI (a carga mais recente). Pilar que
    o Power BI não trouxe para nenhuma das lojas cai na planilha, somando as
    linhas dessas lojas — a mesma reserva que existia antes. Fixa é quantidade
    e só vem do Power BI.
    """
    meta = {chave: 0.0 for chave in list(COLUNAS_META_PLANILHA) + ['fixa']}
    for pdv in pdvs:
        oficial = get_metas_from_power_bi(store_name=pdv) or {}
        for chave in meta:
            meta[chave] += float(oficial.get(chave) or 0)
    for chave, coluna in COLUNAS_META_PLANILHA.items():
        if not meta[chave]:
            meta[chave] = sum(sumifs(realized, coluna, 'PDV', pdv) for pdv in pdvs)
    return meta



def loja_exige_fixa(pdv: str, *planilhas: pd.DataFrame) -> Optional[bool]:
    """A loja tem Fixa (fibra)? Decide se Fixa entra na trava de 69,5% e no bônus 6/7.

    Lojas de "6 pilares" (o interior: Anchieta, Bom Jesus, Iconha, Miracema, Piúma,
    Quissamã, Santo Antônio de Pádua, São Fidélis) não vendem fibra e não têm meta
    de Fixa — sem isso o atingimento de Fixa é 0% e trava a comissão inteira.
    Antes isso era reconhecido só pelo nome da coordenação ("ARIEL"), o que falhava
    para quem vinha do grupo CN CARTEIRA LUIZ, sem linha na planilha, etc. (09/11/2026).

    True: tem meta de Fixa no Power BI (META_PDV_REAL) ou na planilha (META_FIXA).
    False: a loja é conhecida (Power BI ou planilha) e não tem meta de Fixa.
    None: loja desconhecida — quem chama cai na regra antiga, pelo nome.
    """
    alvo = normalize_text(pdv or '')
    if not alvo:
        return None
    oficial = _power_bi_goal_maps()['pdv'].get(alvo)
    if oficial and float(oficial.get('fixa') or 0) > 0:
        return True
    conhecida = bool(oficial)
    for df in planilhas:
        if df is None or getattr(df, 'empty', True) or 'PDV' not in df.columns:
            continue
        linhas = df[df['PDV'].map(lambda v: normalize_text(str(v or ''))) == alvo]
        if linhas.empty:
            continue
        conhecida = True
        if 'META_FIXA' in df.columns and sum(to_float(v) for v in linhas['META_FIXA']) > 0:
            return True
    return False if conhecida else None


def lojas_seis_pilares(setores) -> Dict[int, Optional[bool]]:
    """{sector.id: exige Fixa?} para a tela /simulator/admin/stores/ (False = 6 pilares)."""
    planilhas = []
    for role in (ROLE_CONSULTOR, ROLE_GERENTE):
        try:
            planilhas.append(load_dataframe(role, 'REALIZADO'))
        except Exception:  # noqa: BLE001 — sem planilha a tela ainda abre (usa só o Power BI)
            logger.warning('Planilha %s indisponível para marcar lojas de 6 pilares', role, exc_info=True)
    return {sec.id: loja_exige_fixa(nome_da_loja(sec), *planilhas) for sec in setores}


def get_pdv_metas_for_coordinator(coord_name: str) -> Dict[str, float]:
    """Soma metas de PDV (META_PDV_REAL) para todos os PDVs do coordenador."""
    from power_bi.models import GoalEntry

    upload = _latest_goal_upload()
    if not upload:
        return {}

    target = normalize_text(coord_name)
    result: Dict[str, float] = {}
    qs = GoalEntry.objects.filter(upload=upload, sheet_type='META_PDV_REAL')
    for entry in qs:
        coord_in_row = normalize_text((entry.row_data or {}).get('COORDENAÇÃO') or '')
        if coord_in_row != target:
            continue
        pilar_key = POWER_BI_PILAR_MAP.get((entry.pilar or '').upper().strip())
        if not pilar_key:
            continue
        try:
            value = float(entry.goal_value or 0)
        except (TypeError, ValueError):
            value = 0.0
        result[pilar_key] = result.get(pilar_key, 0.0) + value
    return result


def _goal_upload_for(year: Optional[int], month: Optional[int]):
    """Retorna o GoalUpload de um mês específico (fallback para o mais recente)."""
    from power_bi.models import GoalUpload
    upload = None
    if year and month:
        upload = GoalUpload.objects.filter(year=year, month=month).first()
    if not upload:
        upload = _latest_goal_upload()
    return upload


def get_network_metas_from_power_bi(year: Optional[int] = None, month: Optional[int] = None) -> Dict[str, float]:
    """Soma as metas de PDV (META_PDV_REAL) de TODA a rede para um mês.

    Usada pelo comissionamento "A parte" (atingimento medido sobre a meta total
    da rede). Fallback para o upload de metas mais recente.
    """
    from power_bi.models import GoalEntry

    upload = _goal_upload_for(year, month)
    if not upload:
        return {}

    result: Dict[str, float] = {}
    qs = GoalEntry.objects.filter(upload=upload, sheet_type='META_PDV_REAL')
    for entry in qs:
        pilar_key = POWER_BI_PILAR_MAP.get((entry.pilar or '').upper().strip())
        if not pilar_key:
            continue
        try:
            value = float(entry.goal_value or 0)
        except (TypeError, ValueError):
            value = 0.0
        result[pilar_key] = result.get(pilar_key, 0.0) + value
    return result


# ---------------------------------------------------------------------------
# Pós-processamento para unir Eletrônicos A/B e Essenciais A/B em uma única
# linha de exibição (mantendo os cálculos internos com taxas distintas).
# ---------------------------------------------------------------------------

_MERGE_GROUPS = {
    'eletronicos': ('eletronicos_a', 'eletronicos_b', 'Eletrônicos'),
    'essenciais': ('essenciais_a', 'essenciais_b', 'Essenciais'),
}


def _merge_grouped_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Une linhas A+B (Eletrônicos / Essenciais) em uma única linha somada."""
    by_key = {row.get('key'): row for row in rows}
    new_rows: List[Dict[str, Any]] = []
    consumed = set()

    for row in rows:
        key = row.get('key')
        if key in consumed:
            continue
        merge_pair = None
        for base, (key_a, key_b, label) in _MERGE_GROUPS.items():
            if key == key_a:
                merge_pair = (base, key_a, key_b, label)
                break
            if key == key_b:
                merge_pair = (base, key_a, key_b, label)
                break
        if not merge_pair:
            new_rows.append(row)
            continue

        base, key_a, key_b, label = merge_pair
        a = by_key.get(key_a)
        b = by_key.get(key_b)
        consumed.add(key_a)
        consumed.add(key_b)
        if a is None and b is None:
            continue

        def _sum(field, default=0.0):
            va = (a or {}).get(field) if a else None
            vb = (b or {}).get(field) if b else None
            va = va if isinstance(va, (int, float)) else default
            vb = vb if isinstance(vb, (int, float)) else default
            return va + vb

        meta = (a or {}).get('meta') if a else (b or {}).get('meta')
        if meta is None:
            meta = (b or {}).get('meta', 0.0)
        proj = _sum('proj')
        attainment = (proj / meta) if meta else 0.0
        commission_value = _sum('commission_value')
        premium_value = _sum('premium_value')
        total_individual = _sum('total_individual')
        pdv_premium_value = _sum('pdv_premium_value')
        total_with_pdv = _sum('total_with_pdv')
        hunter2_value = _sum('hunter2_value')
        hunter3_value = _sum('hunter3_value')
        # Taxas efetivas combinadas (R$ / base)
        commission_rate = (commission_value / proj) if proj else 0.0
        premium_rate = (premium_value / proj) if proj else 0.0

        merged = {
            'key': base,
            'label': label,
            'meta': meta or 0.0,
            'proj': proj,
            'attainment': attainment,
            'commission_rate': commission_rate,
            'premium_rate': premium_rate,
            'commission_value': commission_value,
            'premium_value': premium_value,
            'total_individual': total_individual,
            'pdv_meta': (a or {}).get('pdv_meta') if a else (b or {}).get('pdv_meta'),
            'pdv_proj': (a or {}).get('pdv_proj') if a else (b or {}).get('pdv_proj'),
            'pdv_attainment': (a or {}).get('pdv_attainment') if a else (b or {}).get('pdv_attainment'),
            'pdv_premium_rate': (a or {}).get('pdv_premium_rate') if a else (b or {}).get('pdv_premium_rate'),
            'pdv_premium_value': pdv_premium_value,
            'total_with_pdv': total_with_pdv,
            'coord_meta': (a or {}).get('coord_meta') if a else (b or {}).get('coord_meta'),
            'coord_proj': (a or {}).get('coord_proj') if a else (b or {}).get('coord_proj'),
            'coord_attainment': (a or {}).get('coord_attainment') if a else (b or {}).get('coord_attainment'),
            'hunter2_value': hunter2_value,
            'hunter3_value': hunter3_value,
        }
        new_rows.append(merged)

    return new_rows



def compute_consultor_simulation(
    user: User,
    factor_data: Dict[str, Any],
    hunter_levels: Optional[Dict[str, int]] = None,
    view_mode: str = VIEW_PROJECAO,
    simulator_inputs: Optional[Dict[str, Any]] = None,
    acelerador_microindicadores: bool = False,
) -> Dict[str, Any]:
    realized = load_dataframe(ROLE_CONSULTOR, 'REALIZADO')
    projection = load_dataframe(ROLE_CONSULTOR, 'PROJEÇÃO')

    user_name = user.get_full_name() or user.first_name or user.email
    real_row = find_row_by_name(realized, 'CONSULTOR', user_name)
    proj_row = find_row_by_name(projection, 'CONSULTOR', user_name)

    # Se o usuário não existir na planilha, ainda permitimos o cálculo: as
    # informações ficam em zero (modo Realizado/Projeção) ou vêm dos inputs do
    # próprio usuário (modo Simulador). O motor de comissionamento aplica os
    # mesmos fatores carregados do XLSX.
    user_in_sheet = real_row is not None or proj_row is not None
    if real_row is None:
        real_row = pd.Series(dtype=object)
    if proj_row is None:
        proj_row = pd.Series(dtype=object)

    pdv = str(real_row.get('PDV') or proj_row.get('PDV') or '').strip()
    if not pdv and getattr(user, 'sector', None):
        pdv = user.sector.name or ''
    coord_name = str(proj_row.get('COORDENAÇÃO') or real_row.get('COORDENAÇÃO') or '').strip()
    # Alguns consultores não têm COORDENAÇÃO na planilha: descobre o coordenador
    # pelos grupos de carteira (CN CARTEIRA ARIEL/THAYANDRA/LUIZ).
    if not coord_name:
        coord_name = get_coordinator_from_carteira_group(user)
    # 16/11/2026: a coordenação vem da carteira de /simulator/admin/stores/ (quem coordena a loja hoje);
    # a coluna COORDENAÇÃO da planilha guarda a coordenação antiga (ARIEL/LUIZ/THAYANDRA). A planilha
    # fica de reserva para loja sem carteira.
    coord_pdvs_carteira: List[str] = []
    if pdv:
        nome_carteira, coord_pdvs_carteira = coordenacao_pela_carteira(pdv)
        if nome_carteira:
            coord_name = nome_carteira

    # Metas vêm sempre da planilha REALIZADO (META_*), mas no modo Simulador
    # podem ser sobrescritas pelo usuário.
    base_meta = {
        'movel': to_float(real_row.get('META_MOVEL')),
        'fixa': to_float(real_row.get('META_FIXA')),
        'smartphones': to_float(real_row.get('META_SMARTPHONE')),
        'eletronicos': to_float(real_row.get('META_ACESSORIO')),
        'essenciais': to_float(real_row.get('META_ESSENCIAIS')),
        'seguros': to_float(real_row.get('META_SEGUROS')),
        'sva': to_float(real_row.get('META_SVA')),
    }

    # Sobrescreve com as metas oficiais cadastradas em /power-bi/metas/.
    pb_metas = get_metas_from_power_bi(user_name=user_name)
    if not pb_metas:
        store_name = get_store_name_from_user(user) or pdv
        if store_name:
            pb_metas = get_metas_from_power_bi(store_name=store_name)
    for k, v in (pb_metas or {}).items():
        if v:
            base_meta[k] = v

    # Valores do indivíduo conforme o modo selecionado.
    if view_mode == VIEW_REALIZADO:
        # Realizado individual: agora vem do MySQL (vendas_produtos + vendas_servicos).
        mysql_real = get_realized_sales_from_mysql(vendor=user_name)
        ind_values = {
            'movel': mysql_real.get('movel', 0.0),
            'fixa': mysql_real.get('fixa', 0.0),
            'smartphones': mysql_real.get('smartphones', 0.0),
            # MySQL não separa A/B: todo o valor vai em _a, _b = 0 (a soma A+B é o que importa).
            'eletronicos_a': mysql_real.get('eletronicos', 0.0),
            'eletronicos_b': 0.0,
            'essenciais_a': mysql_real.get('essenciais', 0.0),
            'essenciais_b': 0.0,
            'seguros': mysql_real.get('seguros', 0.0),
            'sva': mysql_real.get('sva', 0.0),
        }
        fixa_quantity = mysql_real.get('fixa_qty', 0.0)
        fixa_revenue = ind_values['fixa']
    elif view_mode == VIEW_SIMULADOR:
        # Simulador: usa valores informados pelo usuário.
        # Aceita chaves unificadas para Eletrônicos/Essenciais (campo "_a" recebe o total).
        ind_values = {p: _get_sim_input(simulator_inputs, p, 'real') for p, _ in SIMULATOR_INPUT_PILLARS}
        # Permite sobrescrever metas individuais
        for key in base_meta:
            override = _get_sim_meta_override(simulator_inputs, key)
            if override is not None:
                base_meta[key] = override
        fixa_quantity = _get_sim_input(simulator_inputs, 'fixa', 'qty')
        # Receita estimada de Fixa = qtd simulada × ticket médio do realizado até o momento.
        _real_consultor = get_realized_sales_from_mysql(vendor=user_name)
        _real_fixa_qty = _real_consultor.get('fixa_qty', 0.0) or 0.0
        _real_fixa_rev = _real_consultor.get('fixa', 0.0) or 0.0
        _ticket_medio_fixa = (_real_fixa_rev / _real_fixa_qty) if _real_fixa_qty > 0 else 0.0
        fixa_revenue = fixa_quantity * _ticket_medio_fixa
        # Receita informada manualmente tem prioridade sobre a estimativa
        # (qtd × ticket médio). O atingimento de Fixa continua sendo por quantidade.
        _fixa_receita_input = _get_sim_input_optional(simulator_inputs, 'fixa', 'receita')
        if _fixa_receita_input is not None:
            fixa_revenue = _fixa_receita_input
        ind_values['fixa'] = fixa_revenue
    else:  # VIEW_PROJECAO
        # Projeção dinâmica: pega o realizado do MySQL e projeta pelo DU.
        # Fórmula: projeção = realizado / DU_passados_até_hoje * DU_totais_do_mês
        mysql_real = get_realized_sales_from_mysql(vendor=user_name)
        du_passed, du_total = get_business_days_info()
        ind_values = {
            'movel': project_from_realized(mysql_real.get('movel', 0.0), du_passed, du_total),
            'fixa': project_from_realized(mysql_real.get('fixa', 0.0), du_passed, du_total),
            'smartphones': project_from_realized(mysql_real.get('smartphones', 0.0), du_passed, du_total),
            # MySQL não separa A/B: todo o valor projetado vai em _a, _b = 0.
            'eletronicos_a': project_from_realized(mysql_real.get('eletronicos', 0.0), du_passed, du_total),
            'eletronicos_b': 0.0,
            'essenciais_a': project_from_realized(mysql_real.get('essenciais', 0.0), du_passed, du_total),
            'essenciais_b': 0.0,
            'seguros': project_from_realized(mysql_real.get('seguros', 0.0), du_passed, du_total),
            'sva': project_from_realized(mysql_real.get('sva', 0.0), du_passed, du_total),
        }
        fixa_quantity = project_from_realized(mysql_real.get('fixa_qty', 0.0), du_passed, du_total)
        fixa_revenue = ind_values['fixa']

    meta_movel, proj_movel, att_movel = build_pillar_values(base_meta['movel'], ind_values['movel'])
    meta_fixa, proj_fixa, att_fixa = build_pillar_values(base_meta['fixa'], ind_values['fixa'])
    # Fixa: o atingimento é calculado pela quantidade vendida ÷ meta (que também está em quantidade).
    att_fixa = (fixa_quantity / meta_fixa) if meta_fixa else 0.0
    meta_smart, proj_smart, att_smart = build_pillar_values(base_meta['smartphones'], ind_values['smartphones'])
    meta_eletro, proj_eletro_a, proj_eletro_b, att_eletro = build_group_values(
        base_meta['eletronicos'], ind_values['eletronicos_a'], ind_values['eletronicos_b'],
    )
    meta_ess, proj_ess_a, proj_ess_b, att_ess = build_group_values(
        base_meta['essenciais'], ind_values['essenciais_a'], ind_values['essenciais_b'],
    )
    meta_seg, proj_seg, att_seg = build_pillar_values(base_meta['seguros'], ind_values['seguros'])
    meta_sva, proj_sva, att_sva = build_pillar_values(base_meta['sva'], ind_values['sva'])

    att_map = {
        'movel': att_movel,
        'fixa': att_fixa,
        'smartphones': att_smart,
        'eletronicos': att_eletro,
        'essenciais': att_ess,
        'seguros': att_seg,
        'sva': att_sva,
    }

    # PDV: meta sempre = soma das metas dos consultores do PDV
    pdv_meta = {
        'movel': sumifs(realized, 'META_MOVEL', 'PDV', pdv),
        'fixa': sumifs(realized, 'META_FIXA', 'PDV', pdv),
        'smartphones': sumifs(realized, 'META_SMARTPHONE', 'PDV', pdv),
        'eletronicos': sumifs(realized, 'META_ACESSORIO', 'PDV', pdv),
        'essenciais': sumifs(realized, 'META_ESSENCIAIS', 'PDV', pdv),
        'seguros': sumifs(realized, 'META_SEGUROS', 'PDV', pdv),
        'sva': sumifs(realized, 'META_SVA', 'PDV', pdv),
    }

    # Sobrescreve metas do PDV com valores do Power BI (META_PDV_REAL)
    store_for_pdv = get_store_name_from_user(user) or pdv
    if store_for_pdv:
        pdv_pb = get_metas_from_power_bi(store_name=store_for_pdv)
        for k, v in (pdv_pb or {}).items():
            if v:
                pdv_meta[k] = v

    # PDV: realizado conforme o modo
    if view_mode == VIEW_REALIZADO:
        # Realizado do PDV vem do MySQL (loja do consultor).
        pdv_lookup = get_store_name_from_user(user) or pdv
        mysql_pdv = get_realized_sales_from_mysql(pdv=pdv_lookup)
        pdv_proj = {
            'movel': mysql_pdv.get('movel', 0.0),
            # Fixa é contagem de vendas, não receita — a meta ('META_FIXA')
            # também é quantidade, e comparar reais com unidades dava um
            # atingimento sem sentido. Mesmo critério já usado no individual.
            'fixa': mysql_pdv.get('fixa_qty', 0.0),
            'smartphones': mysql_pdv.get('smartphones', 0.0),
            'eletronicos': mysql_pdv.get('eletronicos', 0.0),
            'essenciais': mysql_pdv.get('essenciais', 0.0),
            'seguros': mysql_pdv.get('seguros', 0.0),
            'sva': mysql_pdv.get('sva', 0.0),
        }
    elif view_mode == VIEW_SIMULADOR:
        pdv_proj = {
            'movel': _get_sim_input(simulator_inputs, 'movel', 'realpdv'),
            # Fixa: PDV é em QUANTIDADE de vendas (campo 'qtypdv'), não receita.
            'fixa': _get_sim_input(simulator_inputs, 'fixa', 'qtypdv'),
            'smartphones': _get_sim_input(simulator_inputs, 'smartphones', 'realpdv'),
            'eletronicos': _get_sim_input(simulator_inputs, 'eletronicos_a', 'realpdv')
                + _get_sim_input(simulator_inputs, 'eletronicos_b', 'realpdv'),
            'essenciais': _get_sim_input(simulator_inputs, 'essenciais_a', 'realpdv')
                + _get_sim_input(simulator_inputs, 'essenciais_b', 'realpdv'),
            'seguros': _get_sim_input(simulator_inputs, 'seguros', 'realpdv'),
            'sva': _get_sim_input(simulator_inputs, 'sva', 'realpdv'),
        }
    else:
        # VIEW_PROJECAO: projeção dinâmica do PDV via MySQL D-1 (ontem) projetado por DU.
        pdv_lookup = get_store_name_from_user(user) or pdv
        mysql_pdv = get_realized_sales_from_mysql(pdv=pdv_lookup)
        du_passed, du_total = get_business_days_info()
        pdv_proj = {
            'movel': project_from_realized(mysql_pdv.get('movel', 0.0), du_passed, du_total),
            # Projeta a QUANTIDADE de vendas fixa, não a receita — ver acima.
            'fixa': project_from_realized(mysql_pdv.get('fixa_qty', 0.0), du_passed, du_total),
            'smartphones': project_from_realized(mysql_pdv.get('smartphones', 0.0), du_passed, du_total),
            'eletronicos': project_from_realized(mysql_pdv.get('eletronicos', 0.0), du_passed, du_total),
            'essenciais': project_from_realized(mysql_pdv.get('essenciais', 0.0), du_passed, du_total),
            'seguros': project_from_realized(mysql_pdv.get('seguros', 0.0), du_passed, du_total),
            'sva': project_from_realized(mysql_pdv.get('sva', 0.0), du_passed, du_total),
        }
    pdv_att = {
        key: (pdv_proj[key] / pdv_meta[key] if pdv_meta[key] else 0.0)
        for key in pdv_meta
    }

    # COORDENAÇÃO: meta = soma das metas dos consultores da coordenação.
    coord_meta = {
        'movel': sumifs(realized, 'META_MOVEL', 'COORDENAÇÃO', coord_name),
        'fixa': sumifs(realized, 'META_FIXA', 'COORDENAÇÃO', coord_name),
        'smartphones': sumifs(realized, 'META_SMARTPHONE', 'COORDENAÇÃO', coord_name),
        'eletronicos': sumifs(realized, 'META_ACESSORIO', 'COORDENAÇÃO', coord_name),
        'essenciais': sumifs(realized, 'META_ESSENCIAIS', 'COORDENAÇÃO', coord_name),
        'seguros': sumifs(realized, 'META_SEGUROS', 'COORDENAÇÃO', coord_name),
        'sva': sumifs(realized, 'META_SVA', 'COORDENAÇÃO', coord_name),
    }
    coord_meta['fixa'] = meta_fixa_da_coordenacao(realized, projection, coord_name)
    if coord_pdvs_carteira:
        # Carteira: meta = soma das metas das lojas dela (Power BI), como no cálculo do coordenador.
        coord_meta = metas_das_lojas(coord_pdvs_carteira, realized)
    if view_mode == VIEW_REALIZADO:
        coord_pdvs = coord_pdvs_carteira or get_pdvs_of_coord(realized, coord_name) or get_pdvs_of_coord(projection, coord_name)
        mysql_coord = get_realized_sales_from_mysql(pdvs=coord_pdvs) if coord_pdvs else get_realized_sales_from_mysql(coord_name=coord_name)
        coord_proj = {k: mysql_coord.get(k, 0.0) for k in ['movel','smartphones','eletronicos','essenciais','seguros','sva']}
        # Fixa fora do laço porque a chave é outra: quantidade, não receita.
        coord_proj['fixa'] = mysql_coord.get('fixa_qty', 0.0)
    else:
        # VIEW_PROJECAO / VIEW_SIMULADOR: projeção dinâmica da Coordenação via MySQL D-1 projetado por DU.
        coord_pdvs = coord_pdvs_carteira or get_pdvs_of_coord(realized, coord_name) or get_pdvs_of_coord(projection, coord_name)
        mysql_coord = get_realized_sales_from_mysql(pdvs=coord_pdvs) if coord_pdvs else get_realized_sales_from_mysql(coord_name=coord_name)
        du_passed_c, du_total_c = get_business_days_info()
        coord_proj = {
            'movel': project_from_realized(mysql_coord.get('movel', 0.0), du_passed_c, du_total_c),
            # Projeta a QUANTIDADE de vendas fixa, não a receita.
            'fixa': project_from_realized(mysql_coord.get('fixa_qty', 0.0), du_passed_c, du_total_c),
            'smartphones': project_from_realized(mysql_coord.get('smartphones', 0.0), du_passed_c, du_total_c),
            'eletronicos': project_from_realized(mysql_coord.get('eletronicos', 0.0), du_passed_c, du_total_c),
            'essenciais': project_from_realized(mysql_coord.get('essenciais', 0.0), du_passed_c, du_total_c),
            'seguros': project_from_realized(mysql_coord.get('seguros', 0.0), du_passed_c, du_total_c),
            'sva': project_from_realized(mysql_coord.get('sva', 0.0), du_passed_c, du_total_c),
        }
    coord_att = {
        key: (coord_proj[key] / coord_meta[key] if coord_meta[key] else 0.0)
        for key in coord_meta
    }

    meta_config = factor_data.get('meta', {})
    ranges = factor_data.get('ranges', {})
    hunter_levels = hunter_levels or {}

    # Loja de 6 pilares (sem fibra): Fixa não trava nem conta no bônus 6/7.
    exige_fixa = loja_exige_fixa(pdv, realized)
    if exige_fixa is None:
        exige_fixa = loja_exige_fixa(get_store_name_from_user(user), realized)
    all_ok = all_pillars_ok(att_map, coord_name, 0.695, exige_fixa)

    rows = []
    total_p = 0.0
    total_h2 = 0.0
    total_h3 = 0.0

    for key in PILLAR_ORDER:
        config = PILLAR_CONFIG_CONSULTOR.get(key)
        if not config:
            continue

        label = PILLAR_LABELS.get(key, key)
        rate_col = config.get('rate_col', 3)
        pdv_rate_col = config.get('pdv_rate_col', rate_col)
        commission_key = config.get('commission_key')
        premium_key = config.get('premium_key')
        pdv_premium_key = config.get('pdv_premium_key')

        if key == 'movel':
            meta = meta_movel
            proj = proj_movel
            att = att_movel
            pdv_att_ref = pdv_att['movel']
        elif key == 'fixa':
            meta = meta_fixa
            proj = proj_fixa
            att = att_fixa
            pdv_att_ref = pdv_att['smartphones']
        elif key == 'smartphones':
            meta = meta_smart
            proj = proj_smart
            att = att_smart
            pdv_att_ref = pdv_att['smartphones']
        elif key == 'eletronicos_a':
            meta = meta_eletro
            proj = proj_eletro_a
            att = att_eletro
            pdv_att_ref = pdv_att['eletronicos']
        elif key == 'eletronicos_b':
            meta = None
            proj = proj_eletro_b
            att = att_eletro
            pdv_att_ref = pdv_att['eletronicos']
        elif key == 'essenciais_a':
            meta = meta_ess
            proj = proj_ess_a
            att = att_ess
            pdv_att_ref = pdv_att['essenciais']
        elif key == 'essenciais_b':
            meta = None
            proj = proj_ess_b
            att = att_ess
            pdv_att_ref = pdv_att['essenciais']
        elif key == 'seguros':
            meta = meta_seg
            proj = proj_seg
            att = att_seg
            pdv_att_ref = pdv_att['seguros']
        else:
            meta = meta_sva
            proj = proj_sva
            att = att_sva
            pdv_att_ref = pdv_att['sva']

        commission_rate = 0.0
        if commission_key == 'sva_commission':
            commission_range = ranges.get(commission_key, [[0.0]])
            commission_rate = to_float(commission_range[0][0]) if att >= 0 else 0.0
        else:
            commission_rate = vlookup(att, ranges.get(commission_key, []), rate_col)

        premium_rate = 0.0
        if premium_key:
            premium_rate = vlookup(att, ranges.get(premium_key, []), rate_col)

        commission_value = proj * commission_rate
        premium_value = proj * premium_rate if all_ok else 0.0
        total_individual = commission_value + premium_value

        pdv_group_key = 'sva' if key == 'sva' else key.replace('_a', '').replace('_b', '')
        pdv_meta_value = pdv_meta.get(pdv_group_key, 0.0)
        pdv_proj_value = pdv_proj.get(pdv_group_key, 0.0)
        pdv_att_value = pdv_proj_value / pdv_meta_value if pdv_meta_value else 0.0
        coord_meta_value = coord_meta.get(pdv_group_key, 0.0)
        coord_proj_value = coord_proj.get(pdv_group_key, 0.0)
        coord_att_value = coord_proj_value / coord_meta_value if coord_meta_value else 0.0
        if key.endswith('_b'):
            pdv_meta_value = None
            pdv_proj_value = None
            pdv_att_value = None
            coord_meta_value = None
            coord_proj_value = None
            coord_att_value = None
        pdv_threshold, pdv_rate = pdv_threshold_rate(ranges.get(pdv_premium_key, []), pdv_rate_col)
        pdv_rate_value = pdv_rate if pdv_att_ref >= pdv_threshold else 0.0
        pdv_premium_value = proj * pdv_rate_value if (att >= 1.0 and all_ok) else 0.0

        total_with_pdv = total_individual + pdv_premium_value

        hunter_key = key.replace('_a', '').replace('_b', '')
        hunter_level = hunter_levels.get(hunter_key, 0)
        hunter2_rate = meta_config.get('hunter2_rate', 0.0)
        hunter3_rate = meta_config.get('hunter3_rate', 0.0)
        hunter2_value = total_with_pdv * hunter2_rate if hunter_level == 2 else 0.0
        hunter3_value = total_with_pdv * hunter3_rate if hunter_level == 3 else 0.0

        total_p += total_with_pdv
        total_h2 += hunter2_value
        total_h3 += hunter3_value

        rows.append({
            'key': key,
            'label': label,
            'meta': meta,
            'proj': proj,
            'attainment': att,
            'commission_rate': commission_rate,
            'premium_rate': premium_rate,
            'commission_value': commission_value,
            'premium_value': premium_value,
            'total_individual': total_individual,
            'pdv_meta': pdv_meta_value,
            'pdv_proj': pdv_proj_value,
            'pdv_attainment': pdv_att_value,
            'pdv_premium_rate': pdv_rate_value,
            'pdv_premium_value': pdv_premium_value,
            'total_with_pdv': total_with_pdv,
            'coord_meta': coord_meta_value,
            'coord_proj': coord_proj_value,
            'coord_attainment': coord_att_value,
            'hunter2_value': hunter2_value,
            'hunter3_value': hunter3_value,
            'quantity': fixa_quantity if key == 'fixa' else None,
            'revenue': fixa_revenue if key == 'fixa' else None,
        })

    bonus_rate = meta_config.get('bonus_6_7_rate', 0.0)
    bonus_value = (total_p + total_h2 + total_h3) * bonus_rate if bonus_6_7_ok(att_map, coord_name, exige_fixa) else 0.0
    ganho_total = total_p + total_h2 + total_h3 + bonus_value
    # Acelerador de Microindicadores: +10% sobre o ganho total, já com Hunter e
    # bônus 6/7. Desmarcado é zero e o ganho sai exatamente como antes.
    acelerador_value = ganho_total * ACELERADOR_MICROINDICADORES_RATE if acelerador_microindicadores else 0.0

    rows = _merge_grouped_rows(rows)
    return {
        'user_name': user_name,
        'first_name': user.first_name or user_name.split(' ')[0],
        'pdv': pdv,
        'coordinator': coord_name,
        'view_mode': view_mode,
        'rows': rows,
        'totals': {
            'total_with_pdv': total_p,
            'hunter2': total_h2,
            'hunter3': total_h3,
            'bonus_6_7': bonus_value,
            'ganho_total_sem_acelerador': ganho_total,
            'acelerador_microindicadores': acelerador_value,
            'ganho_total': ganho_total + acelerador_value,
        },
        'acelerador_microindicadores': bool(acelerador_microindicadores),
        'acelerador_microindicadores_pct': round(ACELERADOR_MICROINDICADORES_RATE * 100),
    }


GERENTE_OPERACIONAL = 'GERENTE OPERACIONAL'
GERENTE_DE_VENDAS = 'GERENTE DE VENDAS'
# O que é dinheiro no resultado do gerente: é isso que leva o percentual do
# gerente operacional. Metas, realizado e atingimentos são os da loja.
CAMPOS_EM_REAIS_DA_LINHA = ('commission_value', 'premium_value', 'total_individual', 'pdv_premium_value',
                            'total_with_pdv', 'hunter2_value', 'hunter3_value')
CAMPOS_EM_REAIS_DOS_TOTAIS = ('total_with_pdv', 'hunter2', 'hunter3', 'bonus_6_7', 'ganho_total')


def _cargo(user) -> str:
    """Cargo em maiúsculas e com espaços simples — "Gerente  Operacional I" vira "GERENTE OPERACIONAL I"."""
    return ' '.join(str(getattr(user, 'job_title', '') or '').upper().split())


def is_gerente_operacional(user) -> bool:
    """Cargo com "GERENTE OPERACIONAL", em qualquer nível (I, II, III)."""
    return GERENTE_OPERACIONAL in _cargo(user)


def is_gerente_de_vendas(user) -> bool:
    """Cargo com "GERENTE DE VENDAS", em qualquer nível."""
    return GERENTE_DE_VENDAS in _cargo(user)


def get_gerente_de_vendas_do_setor(user) -> Optional[User]:
    """Gerente de vendas da mesma loja (setor principal): a base do gerente operacional.

    Com mais de um no setor, vale quem está no grupo GERENTES; persistindo o
    empate, o cargo sem nível ("GERENTE DE VENDAS" antes de "GERENTE DE VENDAS
    II") e, por fim, o cadastro mais antigo. A tela mostra quem foi usado.
    """
    setor_id = getattr(user, 'sector_id', None)
    if not setor_id:
        return None
    # O banco só pré-filtra; quem decide é is_gerente_de_vendas (espaços e caixa normalizados).
    candidatos = [c for c in User.objects.filter(is_active=True, sector_id=setor_id, job_title__icontains='VENDAS')
                  .exclude(pk=user.pk) if is_gerente_de_vendas(c)]
    if not candidatos:
        return None
    grupo = CommunicationGroup.objects.filter(name__icontains='GERENTES').first()
    no_grupo = (set(grupo.members.filter(pk__in=[c.pk for c in candidatos]).values_list('pk', flat=True))
                if grupo else set())
    candidatos.sort(key=lambda c: (c.pk not in no_grupo, len(' '.join((c.job_title or '').split())), c.pk))
    return candidatos[0]


COORDENADOR_DE_VENDAS = 'COORDENADOR DE VENDAS'


def coordenadores_de_vendas_da_loja(sector) -> List[User]:
    """Quem tem cargo COORDENADOR DE VENDAS (ativo) e cobre esta loja — só para EXIBIR na tela.

    Ninguém da coordenação tem a loja como setor principal (ficam em Comercial/Escritório) e o
    M2M ``sectors`` tem lojas antigas e, no Escritório, quase todas. Então, do mais forte ao
    mais fraco, vale o primeiro grupo não vazio:
      1. setor principal = a loja;
      2. a loja no M2M ``sectors`` E na carteira de /simulator/admin/stores/;
      3. a loja só na carteira;
      4. a loja só no M2M.
    Mais de um no mesmo grupo: todos, em ordem alfabética. Não mexe no cálculo da coordenação.
    """
    if not sector or 'loja' not in (getattr(sector, 'name', '') or '').lower():
        return []
    # O banco só pré-filtra; quem decide é o cargo normalizado (espaços e caixa).
    candidatos = [c for c in User.objects.filter(is_active=True, job_title__icontains='COORDENADOR')
                  .prefetch_related('sectors') if COORDENADOR_DE_VENDAS in _cargo(c)]
    if not candidatos:
        return []
    na_carteira = set(CoordinatorStoreAccess.objects.filter(
        coordinator__in=candidatos, sectors=sector).values_list('coordinator_id', flat=True))
    no_m2m = {c.pk for c in candidatos if any(s.pk == sector.pk for s in c.sectors.all())}
    grupos = (
        {c.pk for c in candidatos if c.sector_id == sector.pk},
        no_m2m & na_carteira,
        na_carteira,
        no_m2m,
    )
    for grupo in grupos:
        if grupo:
            escolhidos = [c for c in candidatos if c.pk in grupo]
            return sorted(escolhidos, key=lambda c: (normalize_text(c.get_full_name() or c.email), c.pk))
    return []


def coordenador_para_exibir(user) -> Tuple[str, str]:
    """(primeiros nomes, nomes completos) dos coordenadores de vendas da loja de ``user``.

    Vazio quando a loja não tem — a tela segue com a coordenação do cálculo.
    """
    coords = coordenadores_de_vendas_da_loja(getattr(user, 'sector', None))
    coords = [c for c in coords if c.pk != getattr(user, 'pk', None)]
    curto = ', '.join((c.first_name or c.get_full_name() or c.email).split(' ')[0] for c in coords)
    completo = ', '.join(c.get_full_name() or c.email for c in coords)
    return curto, completo


def meta_fixa_da_coordenacao(realized, projection, coord_name) -> float:
    """Meta de FIXA da coordenação em QUANTIDADE: soma das metas oficiais das lojas dela.

    A planilha traz META_FIXA em reais por consultor (a coordenação THAYANDRA
    somava 36.850), enquanto o realizado e a projeção da coordenação são contados
    em quantidade de vendas — o atingimento saía perto de 0% e a premiação de
    coordenação na Fixa nunca vinha. Na loja a meta já sai do Power BI
    (META_PDV_REAL, em quantidade); a coordenação passa a usar a mesma fonte,
    somando as lojas. Loja sem meta oficial não soma: misturar reais com
    quantidade era justamente o erro.
    """
    pdvs = get_pdvs_of_coord(realized, coord_name) or get_pdvs_of_coord(projection, coord_name)
    total = 0.0
    for pdv in pdvs or []:
        meta = (get_metas_from_power_bi(store_name=pdv) or {}).get('fixa')
        total += float(meta or 0)
    return total


def compute_gerente_simulation(
    user: User,
    factor_data: Dict[str, Any],
    hunter_levels: Optional[Dict[str, int]] = None,
    view_mode: str = VIEW_PROJECAO,
    simulator_inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Simulação do gerente — e do gerente operacional, que recebe um percentual
    (75%) da comissão do gerente de vendas da mesma loja: calcula-se a do gerente
    de vendas e o percentual vale para todo valor em reais."""
    if not is_gerente_operacional(user):
        return _compute_gerente_simulation_base(user, factor_data, hunter_levels, view_mode, simulator_inputs)

    setor = user.sector.name if getattr(user, 'sector', None) else 'sem setor'
    base = get_gerente_de_vendas_do_setor(user)
    if base is None:
        return {
            'error': (f'{user.get_full_name() or user.email} é gerente operacional, mas não há gerente de vendas '
                      f'ativo em {setor} para servir de base à comissão.'),
            'is_gerente_operacional': True, 'rows': [], 'totals': {},
        }
    padrao = DEFAULT_META_BY_ROLE[ROLE_GERENTE]['operacional_rate']
    taxa = float(((factor_data or {}).get('meta') or {}).get('operacional_rate', padrao))

    sim = _compute_gerente_simulation_base(base, factor_data, hunter_levels, view_mode, simulator_inputs)
    if sim.get('error'):
        return sim
    ganho_base = (sim.get('totals') or {}).get('ganho_total', 0.0)
    for row in sim.get('rows') or []:
        for campo in CAMPOS_EM_REAIS_DA_LINHA:
            if isinstance(row.get(campo), (int, float)):
                row[campo] = row[campo] * taxa
    totais = sim.setdefault('totals', {})
    for campo in CAMPOS_EM_REAIS_DOS_TOTAIS:
        if isinstance(totais.get(campo), (int, float)):
            totais[campo] = totais[campo] * taxa
    sim.update({
        # A conta é a do gerente de vendas, mas a tela é de quem foi selecionado: sem isto o
        # card "Usuário" mostrava o gerente de vendas da loja (17/11/2026).
        'user_name': user.get_full_name() or user.first_name or user.email,
        'first_name': user.first_name or (user.get_full_name() or user.email).split(' ')[0],
        'is_gerente_operacional': True,
        'gerente_de_vendas_base': f"{base.get_full_name() or base.email} ({' '.join((base.job_title or '').split())})",
        'percentual_operacional': taxa,
        'percentual_operacional_pct': round(taxa * 100),
        'ganho_total_base': ganho_base,
    })
    return sim


def _compute_gerente_simulation_base(
    user: User,
    factor_data: Dict[str, Any],
    hunter_levels: Optional[Dict[str, int]] = None,
    view_mode: str = VIEW_PROJECAO,
    simulator_inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    realized = load_dataframe(ROLE_GERENTE, 'REALIZADO')
    projection = load_dataframe(ROLE_GERENTE, 'PROJEÇÃO')

    # Resolve PDV usando o nome de loja normalizado (ex.: "Loja Anchieta" → "ANCHIETA")
    # para que bata com o valor das planilhas.
    store_name = get_store_name_from_user(user)
    pdv = store_name
    if not pdv and getattr(user, 'sector', None):
        pdv = (user.sector.name or '').strip()
    # Sem PDV vinculado: o gerente ainda pode usar o Simulador (valores
    # informados manualmente). As metas/projeções da planilha ficarão zeradas.

    # 16/11/2026: a coordenação vem da carteira de /simulator/admin/stores/ (quem coordena a loja hoje).
    # A coluna COORDENAÇÃO da planilha guarda a coordenação antiga; fica de reserva para loja sem carteira.
    coord_name, coord_pdvs_carteira = coordenacao_pela_carteira(pdv) if pdv else ('', [])
    if pdv and not coord_name:
        target_pdv = normalize_text(pdv)
        for _, row in realized.iterrows():
            if normalize_text(row.get('PDV', '')) == target_pdv:
                coord_name = str(row.get('COORDENAÇÃO') or '').strip()
                if coord_name:
                    break
        # Fallback: tenta na planilha de PROJEÇÃO se não achou em REALIZADO.
        if not coord_name:
            for _, row in projection.iterrows():
                if normalize_text(row.get('PDV', '')) == target_pdv:
                    coord_name = str(row.get('COORDENAÇÃO') or '').strip()
                    if coord_name:
                        break

    meta_map = {
        'movel': sumifs(realized, 'META_MOVEL', 'PDV', pdv),
        'fixa': sumifs(realized, 'META_FIXA', 'PDV', pdv),
        'smartphones': sumifs(realized, 'META_SMARTPHONE', 'PDV', pdv),
        'eletronicos': sumifs(realized, 'META_ACESSORIO', 'PDV', pdv),
        'essenciais': sumifs(realized, 'META_ESSENCIAIS', 'PDV', pdv),
        'seguros': sumifs(realized, 'META_SEGUROS', 'PDV', pdv),
        'sva': sumifs(realized, 'META_SVA', 'PDV', pdv),
    }
    # Sobrescreve com metas oficiais (META_PDV_REAL)
    store_for_pdv = store_name or pdv
    if store_for_pdv:
        pdv_pb = get_metas_from_power_bi(store_name=store_for_pdv)
        for k, v in (pdv_pb or {}).items():
            if v:
                meta_map[k] = v

    if view_mode == VIEW_REALIZADO:
        # Gerente: realizado da loja inteira via MySQL.
        mysql_pdv = get_realized_sales_from_mysql(pdv=pdv)
        proj_map = {
            'movel': mysql_pdv.get('movel', 0.0),
            'fixa': mysql_pdv.get('fixa', 0.0),
            'smartphones': mysql_pdv.get('smartphones', 0.0),
            'eletronicos': mysql_pdv.get('eletronicos', 0.0),
            'essenciais': mysql_pdv.get('essenciais', 0.0),
            'seguros': mysql_pdv.get('seguros', 0.0),
            'sva': mysql_pdv.get('sva', 0.0),
        }
        eletro_a_pdv = mysql_pdv.get('eletronicos', 0.0)
        eletro_b_pdv = 0.0
        ess_a_pdv = mysql_pdv.get('essenciais', 0.0)
        ess_b_pdv = 0.0
        fixa_quantity = mysql_pdv.get('fixa_qty', 0.0)
        fixa_revenue = proj_map['fixa']
    elif view_mode == VIEW_SIMULADOR:
        # Para Gerente em modo Simulador: usuário define real (PDV) por pilar.
        # Aceita tanto a chave unificada ('eletronicos'/'essenciais') quanto _a/_b.
        eletro_a_in = _get_sim_input(simulator_inputs, 'eletronicos_a', 'real')
        eletro_b_in = _get_sim_input(simulator_inputs, 'eletronicos_b', 'real')
        ess_a_in = _get_sim_input(simulator_inputs, 'essenciais_a', 'real')
        ess_b_in = _get_sim_input(simulator_inputs, 'essenciais_b', 'real')
        proj_map = {
            'movel': _get_sim_input(simulator_inputs, 'movel', 'real'),
            # Fixa: input do gerente para PDV/coordenação é em QUANTIDADE ('qty').
            'fixa': _get_sim_input(simulator_inputs, 'fixa', 'qty'),
            'smartphones': _get_sim_input(simulator_inputs, 'smartphones', 'real'),
            'eletronicos': eletro_a_in + eletro_b_in,
            'essenciais': ess_a_in + ess_b_in,
            'seguros': _get_sim_input(simulator_inputs, 'seguros', 'real'),
            'sva': _get_sim_input(simulator_inputs, 'sva', 'real'),
        }
        eletro_a_pdv = eletro_a_in
        eletro_b_pdv = eletro_b_in
        ess_a_pdv = ess_a_in
        ess_b_pdv = ess_b_in
        fixa_quantity = _get_sim_input(simulator_inputs, 'fixa', 'qty')
        # Receita estimada de Fixa = qtd simulada × ticket médio do realizado da loja.
        _real_pdv = get_realized_sales_from_mysql(pdv=pdv)
        _real_fixa_qty = _real_pdv.get('fixa_qty', 0.0) or 0.0
        _real_fixa_rev = _real_pdv.get('fixa', 0.0) or 0.0
        _ticket_medio_fixa = (_real_fixa_rev / _real_fixa_qty) if _real_fixa_qty > 0 else 0.0
        fixa_revenue = fixa_quantity * _ticket_medio_fixa
        # Receita informada manualmente tem prioridade sobre a estimativa
        # (qtd × ticket médio). O atingimento de Fixa continua sendo por quantidade.
        _fixa_receita_input = _get_sim_input_optional(simulator_inputs, 'fixa', 'receita')
        if _fixa_receita_input is not None:
            fixa_revenue = _fixa_receita_input
        proj_map['fixa'] = fixa_revenue
        # Permite sobrescrever metas
        for key in list(meta_map.keys()):
            override = _get_sim_meta_override(simulator_inputs, key)
            if override is not None:
                meta_map[key] = override
    else:
        # Projeção dinâmica do PDV: realizado MySQL × DU.
        mysql_pdv = get_realized_sales_from_mysql(pdv=pdv)
        du_passed, du_total = get_business_days_info()
        proj_map = {
            'movel': project_from_realized(mysql_pdv.get('movel', 0.0), du_passed, du_total),
            'fixa': project_from_realized(mysql_pdv.get('fixa', 0.0), du_passed, du_total),
            'smartphones': project_from_realized(mysql_pdv.get('smartphones', 0.0), du_passed, du_total),
            'eletronicos': project_from_realized(mysql_pdv.get('eletronicos', 0.0), du_passed, du_total),
            'essenciais': project_from_realized(mysql_pdv.get('essenciais', 0.0), du_passed, du_total),
            'seguros': project_from_realized(mysql_pdv.get('seguros', 0.0), du_passed, du_total),
            'sva': project_from_realized(mysql_pdv.get('sva', 0.0), du_passed, du_total),
        }
        eletro_a_pdv = proj_map['eletronicos']
        eletro_b_pdv = 0.0
        ess_a_pdv = proj_map['essenciais']
        ess_b_pdv = 0.0
        fixa_quantity = project_from_realized(mysql_pdv.get('fixa_qty', 0.0), du_passed, du_total)
        fixa_revenue = proj_map['fixa']

    coord_meta = {
        'movel': sumifs(realized, 'META_MOVEL', 'COORDENAÇÃO', coord_name),
        'fixa': sumifs(realized, 'META_FIXA', 'COORDENAÇÃO', coord_name),
        'smartphones': sumifs(realized, 'META_SMARTPHONE', 'COORDENAÇÃO', coord_name),
        'eletronicos': sumifs(realized, 'META_ACESSORIO', 'COORDENAÇÃO', coord_name),
        'essenciais': sumifs(realized, 'META_ESSENCIAIS', 'COORDENAÇÃO', coord_name),
        'seguros': sumifs(realized, 'META_SEGUROS', 'COORDENAÇÃO', coord_name),
        'sva': sumifs(realized, 'META_SVA', 'COORDENAÇÃO', coord_name),
    }
    coord_meta['fixa'] = meta_fixa_da_coordenacao(realized, projection, coord_name)
    if coord_pdvs_carteira:
        # SP: soma as metas das lojas da carteira (Power BI), como o cálculo do coordenador.
        coord_meta = metas_das_lojas(coord_pdvs_carteira, realized)
    if view_mode == VIEW_REALIZADO:
        # Realizado do coordenador via MySQL (soma de todas as lojas que ele coordena).
        coord_pdvs = coord_pdvs_carteira or get_pdvs_of_coord(realized, coord_name) or get_pdvs_of_coord(projection, coord_name)
        mysql_coord = get_realized_sales_from_mysql(pdvs=coord_pdvs) if coord_pdvs else get_realized_sales_from_mysql(coord_name=coord_name)
        coord_proj = {
            'movel': mysql_coord.get('movel', 0.0),
            # Fixa em quantidade, igual ao PDV e ao individual.
            'fixa': mysql_coord.get('fixa_qty', 0.0),
            'smartphones': mysql_coord.get('smartphones', 0.0),
            'eletronicos': mysql_coord.get('eletronicos', 0.0),
            'essenciais': mysql_coord.get('essenciais', 0.0),
            'seguros': mysql_coord.get('seguros', 0.0),
            'sva': mysql_coord.get('sva', 0.0),
        }
    else:
        # VIEW_PROJECAO / VIEW_SIMULADOR: coord_proj via MySQL D-1 projetado por DU.
        coord_pdvs = coord_pdvs_carteira or get_pdvs_of_coord(realized, coord_name) or get_pdvs_of_coord(projection, coord_name)
        mysql_coord = get_realized_sales_from_mysql(pdvs=coord_pdvs) if coord_pdvs else get_realized_sales_from_mysql(coord_name=coord_name)
        du_passed_c, du_total_c = get_business_days_info()
        coord_proj = {
            'movel': project_from_realized(mysql_coord.get('movel', 0.0), du_passed_c, du_total_c),
            # Projeta a QUANTIDADE de vendas fixa, não a receita.
            'fixa': project_from_realized(mysql_coord.get('fixa_qty', 0.0), du_passed_c, du_total_c),
            'smartphones': project_from_realized(mysql_coord.get('smartphones', 0.0), du_passed_c, du_total_c),
            'eletronicos': project_from_realized(mysql_coord.get('eletronicos', 0.0), du_passed_c, du_total_c),
            'essenciais': project_from_realized(mysql_coord.get('essenciais', 0.0), du_passed_c, du_total_c),
            'seguros': project_from_realized(mysql_coord.get('seguros', 0.0), du_passed_c, du_total_c),
            'sva': project_from_realized(mysql_coord.get('sva', 0.0), du_passed_c, du_total_c),
        }
        if view_mode == VIEW_SIMULADOR:
            # "Real Coordenação" digitado no Simulador vale no lugar da projeção (11/11/2026).
            # Campo em branco = a projeção atual (é com ela que o campo vem preenchido).
            for chave, campos in (('movel', [('movel', 'realpdv')]), ('fixa', [('fixa', 'qtypdv')]),
                                  ('smartphones', [('smartphones', 'realpdv')]),
                                  ('eletronicos', [('eletronicos_a', 'realpdv'), ('eletronicos_b', 'realpdv')]),
                                  ('essenciais', [('essenciais_a', 'realpdv'), ('essenciais_b', 'realpdv')]),
                                  ('seguros', [('seguros', 'realpdv')]), ('sva', [('sva', 'realpdv')])):
                digitados = [_get_sim_input_optional(simulator_inputs, pilar, campo) for pilar, campo in campos]
                if any(v is not None for v in digitados):
                    coord_proj[chave] = sum(v or 0.0 for v in digitados)

    att_map = {
        key: (proj_map[key] / meta_map[key] if meta_map[key] else 0.0)
        for key in meta_map
    }
    # Fixa: atingimento por quantidade (qty_vendida ÷ meta_qty).
    att_map['fixa'] = (fixa_quantity / meta_map['fixa']) if meta_map['fixa'] else 0.0

    meta_config = factor_data.get('meta', {})
    ranges = factor_data.get('ranges', {})
    hunter_levels = hunter_levels or {}

    # Loja de 6 pilares (sem fibra): Fixa não trava nem conta no bônus 6/7.
    exige_fixa = loja_exige_fixa(pdv, realized, projection)
    all_ok = all_pillars_ok(att_map, coord_name, 0.695, exige_fixa)

    rows = []
    total_p = 0.0
    total_h2 = 0.0
    total_h3 = 0.0

    for key in PILLAR_ORDER:
        config = PILLAR_CONFIG_GERENTE.get(key)
        if not config:
            continue

        label = PILLAR_LABELS.get(key, key)
        rate_col = config.get('rate_col', 3)
        pdv_rate_col = config.get('pdv_rate_col', rate_col)
        commission_key = config.get('commission_key')
        premium_key = config.get('premium_key')
        pdv_premium_key = config.get('pdv_premium_key')

        if key == 'movel':
            meta = meta_map['movel']
            proj = proj_map['movel']
            att = att_map['movel']
            pdv_att_ref = coord_proj['movel'] / coord_meta['movel'] if coord_meta['movel'] else 0.0
        elif key == 'fixa':
            meta = meta_map['fixa']
            proj = proj_map['fixa']
            att = att_map['fixa']
            pdv_att_ref = coord_proj['fixa'] / coord_meta['fixa'] if coord_meta['fixa'] else 0.0
        elif key == 'smartphones':
            meta = meta_map['smartphones']
            proj = proj_map['smartphones']
            att = att_map['smartphones']
            pdv_att_ref = coord_proj['smartphones'] / coord_meta['smartphones'] if coord_meta['smartphones'] else 0.0
        elif key == 'eletronicos_a':
            meta = meta_map['eletronicos']
            proj = eletro_a_pdv
            att = att_map['eletronicos']
            pdv_att_ref = coord_proj['eletronicos'] / coord_meta['eletronicos'] if coord_meta['eletronicos'] else 0.0
        elif key == 'eletronicos_b':
            meta = None
            proj = eletro_b_pdv
            att = att_map['eletronicos']
            pdv_att_ref = coord_proj['eletronicos'] / coord_meta['eletronicos'] if coord_meta['eletronicos'] else 0.0
        elif key == 'essenciais_a':
            meta = meta_map['essenciais']
            proj = ess_a_pdv
            att = att_map['essenciais']
            pdv_att_ref = coord_proj['essenciais'] / coord_meta['essenciais'] if coord_meta['essenciais'] else 0.0
        elif key == 'essenciais_b':
            meta = None
            proj = ess_b_pdv
            att = att_map['essenciais']
            pdv_att_ref = coord_proj['essenciais'] / coord_meta['essenciais'] if coord_meta['essenciais'] else 0.0
        elif key == 'seguros':
            meta = meta_map['seguros']
            proj = proj_map['seguros']
            att = att_map['seguros']
            pdv_att_ref = coord_proj['seguros'] / coord_meta['seguros'] if coord_meta['seguros'] else 0.0
        else:
            meta = meta_map['sva']
            proj = proj_map['sva']
            att = att_map['sva']
            pdv_att_ref = coord_proj['sva'] / coord_meta['sva'] if coord_meta['sva'] else 0.0

        commission_rate = 0.0
        if commission_key == 'sva_commission':
            commission_range = ranges.get(commission_key, [[0.0]])
            commission_rate = to_float(commission_range[0][0]) if att >= 0 else 0.0
        else:
            commission_rate = vlookup(att, ranges.get(commission_key, []), rate_col)

        premium_rate = 0.0
        if premium_key:
            premium_rate = vlookup(att, ranges.get(premium_key, []), rate_col)

        commission_value = proj * commission_rate
        premium_value = proj * premium_rate if all_ok else 0.0
        total_individual = commission_value + premium_value

        pdv_group_key = 'sva' if key == 'sva' else key.replace('_a', '').replace('_b', '')
        pdv_meta_value = coord_meta.get(pdv_group_key, 0.0)
        pdv_proj_value = coord_proj.get(pdv_group_key, 0.0)
        pdv_att_value = pdv_proj_value / pdv_meta_value if pdv_meta_value else 0.0
        if key.endswith('_b'):
            pdv_meta_value = None
            pdv_proj_value = None
            pdv_att_value = None
        pdv_threshold, pdv_rate = pdv_threshold_rate(ranges.get(pdv_premium_key, []), pdv_rate_col)
        pdv_rate_value = pdv_rate if pdv_att_ref >= pdv_threshold else 0.0
        pdv_premium_value = proj * pdv_rate_value if (att >= 1.0 and all_ok) else 0.0

        total_with_pdv = total_individual + pdv_premium_value

        hunter_key = key.replace('_a', '').replace('_b', '')
        hunter_level = hunter_levels.get(hunter_key, 0)
        hunter2_rate = meta_config.get('hunter2_rate', 0.0)
        hunter3_rate = meta_config.get('hunter3_rate', 0.0)
        hunter2_value = total_with_pdv * hunter2_rate if hunter_level == 2 else 0.0
        hunter3_value = total_with_pdv * hunter3_rate if hunter_level == 3 else 0.0

        total_p += total_with_pdv
        total_h2 += hunter2_value
        total_h3 += hunter3_value

        rows.append({
            'key': key,
            'label': label,
            'meta': meta,
            'proj': proj,
            'attainment': att,
            'commission_rate': commission_rate,
            'premium_rate': premium_rate,
            'commission_value': commission_value,
            'premium_value': premium_value,
            'total_individual': total_individual,
            'pdv_meta': pdv_meta_value,
            'pdv_proj': pdv_proj_value,
            'pdv_attainment': pdv_att_value,
            'pdv_premium_rate': pdv_rate_value,
            'pdv_premium_value': pdv_premium_value,
            'total_with_pdv': total_with_pdv,
            'coord_meta': pdv_meta_value,
            'coord_proj': pdv_proj_value,
            'coord_attainment': pdv_att_value,
            'hunter2_value': hunter2_value,
            'hunter3_value': hunter3_value,
            'quantity': fixa_quantity if key == 'fixa' else None,
            'revenue': fixa_revenue if key == 'fixa' else None,
        })

    bonus_rate = meta_config.get('bonus_6_7_rate', 0.0)
    bonus_value = (total_p + total_h2 + total_h3) * bonus_rate if bonus_6_7_ok(att_map, coord_name, exige_fixa) else 0.0

    rows = _merge_grouped_rows(rows)
    return {
        'user_name': user.get_full_name() or user.first_name or user.email,
        'first_name': user.first_name or (user.get_full_name() or user.email).split(' ')[0],
        'pdv': pdv,
        'coordinator': coord_name,
        'view_mode': view_mode,
        'rows': rows,
        'totals': {
            'total_with_pdv': total_p,
            'hunter2': total_h2,
            'hunter3': total_h3,
            'bonus_6_7': bonus_value,
            'ganho_total': total_p + total_h2 + total_h3 + bonus_value,
        },
    }


def _realizado_da_coordenacao(coord_pdvs: List[str], coord_name: str) -> Dict[str, float]:
    if coord_pdvs:
        return get_realized_sales_from_mysql(pdvs=coord_pdvs)
    return get_realized_sales_from_mysql(coord_name=coord_name)


def compute_coordenador_simulation(
    user: User,
    factor_data: Dict[str, Any],
    hunter_levels: Optional[Dict[str, int]] = None,
    view_mode: str = VIEW_PROJECAO,
    simulator_inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    realized = load_dataframe(ROLE_COORDENADOR, 'REALIZADO')
    projection = load_dataframe(ROLE_COORDENADOR, 'PROJEÇÃO')

    # Snipers recebem 75% da comissão de um coordenador específico, atribuído
    # pelo super admin. Nesse caso, a base de cálculo é o coordenador atribuído.
    is_sniper = is_sniper_user(user)
    sniper_coordinator = get_sniper_coordinator(user) if is_sniper else None
    commission_source = sniper_coordinator or user

    coord_name = commission_source.first_name or commission_source.get_full_name() or commission_source.email

    # As lojas da coordenação saem da carteira cadastrada em /simulator/admin/stores/.
    # Só quem não tem carteira continua resolvido pelo nome na coluna COORDENAÇÃO
    # da planilha (o caminho antigo).
    carteira = pdvs_da_carteira(commission_source)
    if carteira:
        coord_pdvs = carteira
        meta_map = metas_das_lojas(coord_pdvs, realized)

        def _proj(col: str) -> float:
            return sum(sumifs(projection, col, 'PDV', pdv) for pdv in coord_pdvs)
    else:
        coord_pdvs = get_pdvs_of_coord(realized, coord_name) or get_pdvs_of_coord(projection, coord_name)
        meta_map = {
            'movel': sumifs(realized, 'META_MOVEL', 'COORDENAÇÃO', coord_name),
            'fixa': sumifs(realized, 'META_FIXA', 'COORDENAÇÃO', coord_name),
            'smartphones': sumifs(realized, 'META_SMARTPHONE', 'COORDENAÇÃO', coord_name),
            'eletronicos': sumifs(realized, 'META_ACESSORIO', 'COORDENAÇÃO', coord_name),
            'essenciais': sumifs(realized, 'META_ESSENCIAIS', 'COORDENAÇÃO', coord_name),
            'seguros': sumifs(realized, 'META_SEGUROS', 'COORDENAÇÃO', coord_name),
            'sva': sumifs(realized, 'META_SVA', 'COORDENAÇÃO', coord_name),
        }
        # Sobrescreve com soma das metas de PDV cadastradas em /power-bi/metas/
        coord_pb = get_pdv_metas_for_coordinator(coord_name)
        for k, v in (coord_pb or {}).items():
            if v:
                meta_map[k] = v
        # Fixa é QUANTIDADE: a soma das metas das lojas da coordenação — a mesma conta
        # do consultor e do gerente. A coluna META_FIXA da planilha é em reais por
        # consultor: somada, dava 34.210 onde a meta das lojas era 314, e o
        # atingimento de Fixa do coordenador ficava perto de 0%.
        meta_map['fixa'] = meta_fixa_da_coordenacao(realized, projection, coord_name)

        def _proj(col: str) -> float:
            return sumifs(projection, col, 'COORDENAÇÃO', coord_name)

    proj_map = {
        'movel': _proj('PROJ_MOVEL'),
        'fixa': _proj('PROJ_FIXA'),
        'smartphones': _proj('PROJ_APARELHO'),
        'eletronicos': _proj('PROJ_ELETRO_A') + _proj('PROJ_ELETRO_B'),
        'essenciais': _proj('PROJ_ESSEN_A') + _proj('PROJ_ESSEN_B'),
        'seguros': _proj('PROJ_SEGURO'),
        'sva': _proj('PROJ_SVA'),
    }
    eletro_a = _proj('PROJ_ELETRO_A')
    eletro_b = _proj('PROJ_ELETRO_B')
    ess_a = _proj('PROJ_ESSEN_A')
    ess_b = _proj('PROJ_ESSEN_B')
    fixa_quantity = _proj('PROJ_BL') if 'PROJ_BL' in projection.columns else 0.0
    fixa_revenue = proj_map['fixa']

    if view_mode == VIEW_REALIZADO:
        # Coordenador: realizado de todas as lojas coordenadas via MySQL.
        mysql_coord = _realizado_da_coordenacao(coord_pdvs, coord_name)
        proj_map = {
            'movel': mysql_coord.get('movel', 0.0),
            'fixa': mysql_coord.get('fixa', 0.0),
            'smartphones': mysql_coord.get('smartphones', 0.0),
            'eletronicos': mysql_coord.get('eletronicos', 0.0),
            'essenciais': mysql_coord.get('essenciais', 0.0),
            'seguros': mysql_coord.get('seguros', 0.0),
            'sva': mysql_coord.get('sva', 0.0),
        }
        eletro_a = mysql_coord.get('eletronicos', 0.0)
        eletro_b = 0.0
        ess_a = mysql_coord.get('essenciais', 0.0)
        ess_b = 0.0
        fixa_quantity = mysql_coord.get('fixa_qty', 0.0)
        fixa_revenue = proj_map['fixa']
    elif view_mode == VIEW_SIMULADOR:
        eletro_a_in = _get_sim_input(simulator_inputs, 'eletronicos_a', 'real')
        eletro_b_in = _get_sim_input(simulator_inputs, 'eletronicos_b', 'real')
        ess_a_in = _get_sim_input(simulator_inputs, 'essenciais_a', 'real')
        ess_b_in = _get_sim_input(simulator_inputs, 'essenciais_b', 'real')
        proj_map = {
            'movel': _get_sim_input(simulator_inputs, 'movel', 'real'),
            # Fixa: coordenador informa QUANTIDADE de vendas ('qty'), não receita.
            'fixa': _get_sim_input(simulator_inputs, 'fixa', 'qty'),
            'smartphones': _get_sim_input(simulator_inputs, 'smartphones', 'real'),
            'eletronicos': eletro_a_in + eletro_b_in,
            'essenciais': ess_a_in + ess_b_in,
            'seguros': _get_sim_input(simulator_inputs, 'seguros', 'real'),
            'sva': _get_sim_input(simulator_inputs, 'sva', 'real'),
        }
        eletro_a = eletro_a_in
        eletro_b = eletro_b_in
        ess_a = ess_a_in
        ess_b = ess_b_in
        fixa_quantity = _get_sim_input(simulator_inputs, 'fixa', 'qty')
        # Receita estimada de Fixa = qtd simulada × ticket médio do realizado da coordenação.
        _real_coord = _realizado_da_coordenacao(coord_pdvs, coord_name)
        _real_fixa_qty = _real_coord.get('fixa_qty', 0.0) or 0.0
        _real_fixa_rev = _real_coord.get('fixa', 0.0) or 0.0
        _ticket_medio_fixa = (_real_fixa_rev / _real_fixa_qty) if _real_fixa_qty > 0 else 0.0
        fixa_revenue = fixa_quantity * _ticket_medio_fixa
        # Receita informada manualmente tem prioridade sobre a estimativa
        # (qtd × ticket médio). O atingimento de Fixa continua sendo por quantidade.
        _fixa_receita_input = _get_sim_input_optional(simulator_inputs, 'fixa', 'receita')
        if _fixa_receita_input is not None:
            fixa_revenue = _fixa_receita_input
        proj_map['fixa'] = fixa_revenue
        for key in list(meta_map.keys()):
            override = _get_sim_meta_override(simulator_inputs, key)
            if override is not None:
                meta_map[key] = override
    else:
        # VIEW_PROJECAO: projeção dinâmica = realizado MySQL / DU_passados * DU_totais.
        mysql_coord = _realizado_da_coordenacao(coord_pdvs, coord_name)
        du_passed, du_total = get_business_days_info()
        proj_map = {
            'movel': project_from_realized(mysql_coord.get('movel', 0.0), du_passed, du_total),
            'fixa': project_from_realized(mysql_coord.get('fixa', 0.0), du_passed, du_total),
            'smartphones': project_from_realized(mysql_coord.get('smartphones', 0.0), du_passed, du_total),
            'eletronicos': project_from_realized(mysql_coord.get('eletronicos', 0.0), du_passed, du_total),
            'essenciais': project_from_realized(mysql_coord.get('essenciais', 0.0), du_passed, du_total),
            'seguros': project_from_realized(mysql_coord.get('seguros', 0.0), du_passed, du_total),
            'sva': project_from_realized(mysql_coord.get('sva', 0.0), du_passed, du_total),
        }
        eletro_a = proj_map['eletronicos']
        eletro_b = 0.0
        ess_a = proj_map['essenciais']
        ess_b = 0.0
        fixa_quantity = project_from_realized(mysql_coord.get('fixa_qty', 0.0), du_passed, du_total)
        fixa_revenue = proj_map['fixa']

    att_map = {
        key: (proj_map[key] / meta_map[key] if meta_map[key] else 0.0)
        for key in meta_map
    }
    # Fixa: atingimento por quantidade (qty_vendida ÷ meta_qty).
    att_map['fixa'] = (fixa_quantity / meta_map['fixa']) if meta_map['fixa'] else 0.0

    meta_config = factor_data.get('meta', {})
    ranges = factor_data.get('ranges', {})
    hunter_levels = hunter_levels or {}

    rows = []
    total_commission = 0.0
    total_h2 = 0.0
    total_h3 = 0.0

    for key in PILLAR_ORDER:
        config = PILLAR_CONFIG_COORDENADOR.get(key)
        if not config:
            continue

        label = PILLAR_LABELS.get(key, key)
        rate_col = config.get('rate_col', 3)
        commission_key = config.get('commission_key')

        if key == 'movel':
            meta = meta_map['movel']
            proj = proj_map['movel']
            att = att_map['movel']
        elif key == 'fixa':
            meta = meta_map['fixa']
            proj = proj_map['fixa']
            att = att_map['fixa']
        elif key == 'smartphones':
            meta = meta_map['smartphones']
            proj = proj_map['smartphones']
            att = att_map['smartphones']
        elif key == 'eletronicos_a':
            meta = meta_map['eletronicos']
            proj = eletro_a
            att = att_map['eletronicos']
        elif key == 'eletronicos_b':
            meta = None
            proj = eletro_b
            att = att_map['eletronicos']
        elif key == 'essenciais_a':
            meta = meta_map['essenciais']
            proj = ess_a
            att = att_map['essenciais']
        elif key == 'essenciais_b':
            meta = None
            proj = ess_b
            att = att_map['essenciais']
        elif key == 'seguros':
            meta = meta_map['seguros']
            proj = proj_map['seguros']
            att = att_map['seguros']
        else:
            meta = meta_map['sva']
            proj = proj_map['sva']
            att = att_map['sva']

        if commission_key == 'sva_commission':
            commission_range = ranges.get(commission_key, [[0.0]])
            commission_rate = to_float(commission_range[0][0]) if att >= 0 else 0.0
        else:
            commission_rate = vlookup(att, ranges.get(commission_key, []), rate_col)

        commission_value = proj * commission_rate

        hunter_key = key.replace('_a', '').replace('_b', '')
        hunter_level = hunter_levels.get(hunter_key, 0)
        hunter2_rate = meta_config.get('hunter2_rate', 0.0)
        hunter3_rate = meta_config.get('hunter3_rate', 0.0)
        hunter2_value = commission_value * hunter2_rate if hunter_level == 2 else 0.0
        hunter3_value = commission_value * hunter3_rate if hunter_level == 3 else 0.0

        total_commission += commission_value
        total_h2 += hunter2_value
        total_h3 += hunter3_value

        rows.append({
            'key': key,
            'label': label,
            'meta': meta,
            'proj': proj,
            'attainment': att,
            'commission_rate': commission_rate,
            'commission_value': commission_value,
            'hunter2_value': hunter2_value,
            'hunter3_value': hunter3_value,
            'quantity': fixa_quantity if key == 'fixa' else None,
            'revenue': fixa_revenue if key == 'fixa' else None,
        })

    bonus_rate = meta_config.get('bonus_6_7_rate', 0.0)
    # Com carteira, quem diz se Fixa conta é a meta das lojas (o interior não tem);
    # sem carteira vale a regra antiga, pelo nome.
    exige_fixa = bool(meta_map['fixa']) if carteira else None
    bonus_value = total_commission * bonus_rate if bonus_6_7_ok(att_map, coord_name, exige_fixa) else 0.0
    total_coordinator = total_commission + total_h2 + total_h3 + bonus_value
    sniper_rate = meta_config.get('sniper_rate', 0.75)

    # Snipers recebem 75% da comissão do coordenador atribuído (is_sniper e
    # sniper_coordinator foram resolvidos no início da função).
    if is_sniper:
        for row in rows:
            row['commission_value'] = row.get('commission_value', 0.0) * sniper_rate
            row['hunter2_value'] = row.get('hunter2_value', 0.0) * sniper_rate
            row['hunter3_value'] = row.get('hunter3_value', 0.0) * sniper_rate
        total_commission *= sniper_rate
        total_h2 *= sniper_rate
        total_h3 *= sniper_rate
        bonus_value *= sniper_rate
        total_coordinator *= sniper_rate

    rows = _merge_grouped_rows(rows)
    return {
        'user_name': user.get_full_name() or user.first_name or user.email,
        'first_name': user.first_name or (user.get_full_name() or user.email).split(' ')[0],
        'coordinator': coord_name,
        'coord_pdvs': coord_pdvs,
        'carteira': bool(carteira),
        'view_mode': view_mode,
        'rows': rows,
        'is_sniper': is_sniper,
        'sniper_coordinator': (sniper_coordinator.get_full_name() or sniper_coordinator.email) if sniper_coordinator else None,
        'totals': {
            'total_commission': total_commission,
            'hunter2': total_h2,
            'hunter3': total_h3,
            'bonus_6_7': bonus_value,
            'ganho_total': total_coordinator,
            'ganho_total_sniper': total_coordinator if is_sniper else total_coordinator * sniper_rate,
        },
    }


def get_aparte_factors(config) -> Dict[str, Any]:
    """Devolve os fatores do usuário "A parte" (config) ou os padrões."""
    from users.models import APARTE_DEFAULT_FACTORS
    factors = getattr(config, 'factors', None) if config else None
    if not factors:
        import copy
        return copy.deepcopy(APARTE_DEFAULT_FACTORS)
    return factors


def compute_aparte_commission(
    base_salary: Any,
    factors: Dict[str, Any],
    metas: Dict[str, float],
    realized: Dict[str, float],
) -> Dict[str, Any]:
    """Núcleo do comissionamento "A parte".

    Para cada pilar: atingimento = realizado_rede / meta_rede; fator pela faixa;
    comissão = fator × salário base. Fixa usa atingimento por quantidade.
    Retorna ``{rows: [...], total: float}``.
    """
    base = to_float(base_salary)
    metas = metas or {}
    realized = realized or {}
    rows: List[Dict[str, Any]] = []
    total = 0.0

    for key in APARTE_PILLAR_ORDER:
        meta = to_float(metas.get(key, 0.0))
        table = factors.get(key, []) if factors else []

        if key == 'fixa':
            qty = to_float(realized.get('fixa_qty', 0.0))
            revenue = to_float(realized.get('fixa', 0.0))
            att = (qty / meta) if meta else 0.0
            display_proj = qty
        else:
            revenue = to_float(realized.get(key, 0.0))
            att = (revenue / meta) if meta else 0.0
            display_proj = revenue
            qty = None

        rate = vlookup(att, table, 3)
        commission_value = rate * base
        total += commission_value

        rows.append({
            'key': key,
            'label': APARTE_PILLAR_LABELS.get(key, key),
            'meta': meta,
            'proj': display_proj,
            'attainment': att,
            'commission_rate': rate,
            'commission_value': commission_value,
            'hunter2_value': 0.0,
            'hunter3_value': 0.0,
            'quantity': qty if key == 'fixa' else None,
            'revenue': revenue if key == 'fixa' else None,
        })

    return {'rows': rows, 'total': total}


# Mapeia o pilar unificado "A parte" → chave usada no formulário do simulador
# (SIMULATOR_INPUT_PILLARS_DISPLAY usa _a para eletrônicos/essenciais).
_APARTE_SIM_INPUT_KEY = {
    'movel': 'movel',
    'fixa': 'fixa',
    'smartphones': 'smartphones',
    'eletronicos': 'eletronicos_a',
    'essenciais': 'essenciais_a',
    'seguros': 'seguros',
    'sva': 'sva',
}


def compute_aparte_simulation(
    user: User,
    config,
    hunter_levels: Optional[Dict[str, int]] = None,
    view_mode: str = VIEW_PROJECAO,
    simulator_inputs: Optional[Dict[str, Any]] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
) -> Dict[str, Any]:
    """Simulação do comissionamento "A parte" para o dashboard do simulador."""
    now = timezone.now()
    year = year or now.year
    month = month or now.month

    base_salary = getattr(config, 'base_salary', 0) if config else 0
    factors = get_aparte_factors(config)
    metas = get_network_metas_from_power_bi(year, month)

    if view_mode == VIEW_REALIZADO:
        realized = get_network_realized_sales_from_mysql(year=year, month=month)
    elif view_mode == VIEW_SIMULADOR:
        realized = {}
        for key in APARTE_PILLAR_ORDER:
            sim_key = _APARTE_SIM_INPUT_KEY.get(key, key)
            if key == 'fixa':
                realized['fixa_qty'] = _get_sim_input(simulator_inputs, 'fixa', 'qty')
                realized['fixa'] = _get_sim_input(simulator_inputs, 'fixa', 'real')
            else:
                realized[key] = _get_sim_input(simulator_inputs, sim_key, 'real')
        # Permite sobrescrever a meta da rede por pilar.
        metas = dict(metas or {})
        for key in APARTE_PILLAR_ORDER:
            override = _get_sim_meta_override(simulator_inputs, key)
            if override is not None:
                metas[key] = override
    else:  # VIEW_PROJECAO
        net = get_network_realized_sales_from_mysql(year=year, month=month)
        du_passed, du_total = get_business_days_info()
        realized = {
            key: project_from_realized(net.get(key, 0.0), du_passed, du_total)
            for key in APARTE_PILLAR_ORDER
        }
        realized['fixa_qty'] = project_from_realized(net.get('fixa_qty', 0.0), du_passed, du_total)

    result = compute_aparte_commission(base_salary, factors, metas, realized)
    rows = result['rows']
    total = result['total']

    return {
        'user_name': user.get_full_name() or user.first_name or user.email,
        'first_name': user.first_name or (user.get_full_name() or user.email).split(' ')[0],
        'pdv': get_store_name_from_user(user),
        'coordinator': '',
        'view_mode': view_mode,
        'base_salary': float(to_float(base_salary)),
        'rows': rows,
        'totals': {
            'total_commission': total,
            'hunter2': 0.0,
            'hunter3': 0.0,
            'bonus_6_7': 0.0,
            'ganho_total': total,
        },
    }


def update_factor_sets_from_post(post_data: Dict[str, Any], updated_by: User) -> None:
    """Atualiza os fatores a partir do formulário interativo (campos numéricos).

    Se o usuário marcar reset__<role>, o conjunto será recarregado a partir do
    arquivo XLSX correspondente.
    """
    with transaction.atomic():
        for role in [ROLE_CONSULTOR, ROLE_GERENTE, ROLE_COORDENADOR]:
            factor_set = get_factor_set(role, updated_by=updated_by)

            if post_data.get(f"reset__{role}"):
                fresh = load_default_factor_data(role)
                factor_set.data = fresh
                factor_set.updated_by = updated_by
                factor_set.save()
                continue

            data = factor_set.data or {}
            ranges = data.get('ranges', {})
            meta = data.get('meta', {})

            for spec in FACTOR_RANGE_SPECS[role]:
                key = spec.key
                rows = [list(r) for r in ranges.get(key, [])]
                for r_index, row in enumerate(rows):
                    for c_index, _ in enumerate(row):
                        field = f"range__{role}__{key}__{r_index}__{c_index}"
                        if field in post_data:
                            raw = post_data.get(field)
                            if raw == '' or raw is None:
                                rows[r_index][c_index] = None
                            else:
                                rows[r_index][c_index] = to_float(raw)
                ranges[key] = rows

            for meta_key in DEFAULT_META_BY_ROLE.get(role, {}):
                field = f"meta__{role}__{meta_key}"
                if field in post_data:
                    raw = post_data.get(field)
                    if raw == '' or raw is None:
                        continue
                    meta[meta_key] = to_float(raw)

            data['ranges'] = ranges
            data['meta'] = meta
            factor_set.data = data
            factor_set.updated_by = updated_by
            factor_set.save()


# ---------------------------------------------------------------------------
# Pré-preenchimento do Simulador a partir do realizado + metas p/ meta-diária
# ---------------------------------------------------------------------------

# Pilar de exibição do formulário do Simulador → chave da row calculada.
_PREFILL_DISPLAY_TO_ROW = {
    'movel': 'movel', 'fixa': 'fixa', 'smartphones': 'smartphones',
    'eletronicos_a': 'eletronicos', 'essenciais_a': 'essenciais',
    'seguros': 'seguros', 'sva': 'sva',
}


def _prefill_num(value) -> str:
    """Número para preencher input: sem separador de milhar, ponto decimal, '' se 0."""
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return ''
    if not v:
        return ''
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f'{v:.2f}'


def _prefill_qtd(value) -> str:
    """Quantidade (Fixa): sem arredondar, até 6 casas e sem zeros à direita; '' se 0.

    Antes virava inteiro (o campo era step=1) e isso mudava o resultado: meta da
    Fixa 8,63 copiada como 9 tirava a Fixa de 69,52% para 66,67% (abaixo dos
    69,5% que liberam as premiações), e a quantidade projetada 13,33 virava 13.
    Desde 12/11/2026 os campos de quantidade da Fixa aceitam casas decimais
    (step="any"), então a cópia leva o valor exato — igual a deixar o campo vazio
    (meta oficial) ou à aba Projeção.
    """
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return ''
    if not v or v != v:
        return ''
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f'{v:.6f}'.rstrip('0').rstrip('.')


# Colunas da tabela de inputs do Simulador → campos de cada uma (Fixa à parte).
SIMULADOR_COLUNAS = ('meta', 'real', 'realpdv')


def build_simulador_valores(simulation: Dict[str, Any], target_role: str,
                            projetar_coordenacao: bool = False) -> Dict[str, Dict[str, str]]:
    """Valores de TODA a tabela de inputs do Simulador, a partir de uma simulação
    de qualquer visão (Realizado ou Projeção). Base do pré-preenchimento e dos
    botões "Copiar Projeção" / "Copiar Realizado" (12/11/2026).

    Devolve ``{'meta': {...}, 'real': {...}, 'realpdv': {...}}`` com as chaves
    dos campos (sem o prefixo ``sim__``) e ``''`` onde o valor é zero — copiar a
    coluna inteira limpa o que não tem valor naquela visão.

    - Meta: ``<pilar>__meta`` (Fixa em quantidade).
    - Real Individual: ``<pilar>__real``; Fixa → ``fixa__qty`` e ``fixa__receita``.
    - Real Coordenação (gerente) / Real PDV (consultor): ``<pilar>__realpdv`` e
      ``fixa__qtypdv`` (quantidade). Coordenador e "A parte" não têm essa coluna
      no cálculo — volta vazia.

    Gerente: ``coord_proj`` é o realizado da coordenação na visão REALIZADO e a
    projeção na PROJEÇÃO. ``projetar_coordenacao=True`` projeta pelo DU um
    ``coord_proj`` que veio realizado (é o que o 1º carregamento faz).
    """
    valores: Dict[str, Dict[str, str]] = {col: {} for col in SIMULADOR_COLUNAS}
    if not simulation or simulation.get('error'):
        return valores
    rows_by_key = {r.get('key'): r for r in simulation.get('rows', [])}
    tem_terceira = target_role in (ROLE_CONSULTOR, ROLE_GERENTE)
    du_passed, du_total = (get_business_days_info()
                           if (target_role == ROLE_GERENTE and projetar_coordenacao) else (0, 0))
    for disp, rk in _PREFILL_DISPLAY_TO_ROW.items():
        row = rows_by_key.get(rk) or {}
        fixa = rk == 'fixa'

        valores['meta'][f'{disp}__meta'] = (_prefill_qtd if fixa else _prefill_num)(row.get('meta'))

        if fixa:
            valores['real']['fixa__qty'] = _prefill_qtd(row.get('quantity'))
            valores['real']['fixa__receita'] = _prefill_num(row.get('revenue'))
        else:
            valores['real'][f'{disp}__real'] = _prefill_num(row.get('proj'))

        if not tem_terceira:
            continue
        if target_role == ROLE_GERENTE:
            terceira = row.get('coord_proj')
            if terceira is not None and projetar_coordenacao:
                terceira = project_from_realized(terceira, du_passed, du_total)
        else:
            terceira = row.get('pdv_proj')
        if fixa:
            valores['realpdv']['fixa__qtypdv'] = _prefill_qtd(terceira)
        else:
            valores['realpdv'][f'{disp}__realpdv'] = _prefill_num(terceira)
    return valores


def build_simulador_prefill(simulation: Dict[str, Any], target_role: str) -> Dict[str, str]:
    """De uma simulação em modo REALIZADO → valores para pré-preencher o Simulador.

    Individual/"carteira" → ``<pilar>__real``; PDV/"loja" → ``<pilar>__realpdv``
    (apenas consultor); Fixa → ``fixa__qty`` (quantidade) e ``fixa__receita`` (R$).
    Gerente: ``<pilar>__realpdv`` / ``fixa__qtypdv`` = Real Coordenação, com a projeção
    atual da coordenação. Devolve ``{'<pilar>__<campo>': 'valor'}``.

    Mesma montagem de ``build_simulador_valores``; a meta fica de fora (o campo é
    opcional e, vazio, vale a meta oficial) e só entra o que tem valor.
    """
    # Gerente: "Real Coordenação" vem com a PROJEÇÃO atual da coordenação (11/11/2026) —
    # realizado da coordenação (MySQL D-1) ÷ DU passados × DU do mês, a mesma conta da
    # visão Projeção. A simulação do 1º carregamento é REALIZADO, então projeta aqui.
    valores = build_simulador_valores(simulation, target_role,
                                      projetar_coordenacao=(target_role == ROLE_GERENTE))
    prefill: Dict[str, str] = {}
    for chave, valor in list(valores['real'].items()) + list(valores['realpdv'].items()):
        # Consultor: a Fixa do PDV nunca veio pré-preenchida (o cálculo do consultor
        # não usa a Fixa do PDV); continua assim — o botão de copiar preenche.
        if target_role == ROLE_CONSULTOR and chave == 'fixa__qtypdv':
            continue
        if valor:
            prefill[chave] = valor
    return prefill


def build_simulador_metas(simulation: Dict[str, Any]) -> Dict[str, float]:
    """Metas por pilar de exibição, para o cálculo de meta-diária ao vivo.

    ``{'<pilar_display>': meta_float}`` — o JS usa (meta − real)/dias_úteis_restantes.
    """
    metas: Dict[str, float] = {}
    if not simulation or simulation.get('error'):
        return metas
    rows_by_key = {r.get('key'): r for r in simulation.get('rows', [])}
    for disp, rk in _PREFILL_DISPLAY_TO_ROW.items():
        row = rows_by_key.get(rk)
        if row and row.get('meta'):
            try:
                metas[disp] = float(row.get('meta'))
            except (TypeError, ValueError):
                continue
    return metas
