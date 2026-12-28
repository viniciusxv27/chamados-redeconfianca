"""Os números do Painel Diário e das Parciais (/vendas/painel/, /vendas/parciais/), em D0.

Tudo sai das vendas lançadas no portal (Venda → VendaProduto/VendaServico), sem o que a auditoria
D-1 excluiu, cruzadas com as metas do /gestao-metas/ (MetaLoja por loja e MetaConsultor por CN).

Um "fato" é um item de venda já traduzido para o pilar da meta:

- Serviço FIBRA (alta) → Fixa, em quantidade (a meta da Fixa é em quantidade); troca de plano da fibra
  vira "Upgrade" (aparece no detalhe, não soma na meta).
- Serviço Pós/Controle/Empresas (alta, migração, troca de plano, reativação) → Móvel, em R$. Migração e
  troca de plano contam o delta (o que o plano subiu); alta e reativação, o valor do plano.
- SVA → SVA e Seguro → Seguros, em R$.
- Produto aparelho → Smartphones; eletrônico → Eletrônicos (SimCard à parte, no cartão "SIM Card");
  essencial → Essenciais. Sempre o valor total do item.
- Pré, troca de SimCard, troca de titularidade e de número não entram em pilar.

Cache: os fatos e as metas ficam no cache local do processo, com duas versões no Redis: a das vendas muda a cada
venda/item/verificação salva, e a do cadastro (lojas, metas, gerentes) só quando meta ou loja muda. Assim a tela é
"tempo real" sem refazer a consulta a cada acesso, e lançar uma venda não joga fora o que não depende dela.
"""
import logging
import time as _time
import unicodedata
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import lru_cache

from django.core.cache import cache, caches
from django.utils import timezone

from core.desempenho import esquecer_da_requisicao, memo_da_requisicao

logger = logging.getLogger(__name__)

PILARES = [('movel', 'Móvel'), ('fixa', 'Fixa'), ('seguros', 'Seguro'), ('sva', 'SVA'),
           ('smartphone', 'Smartphones'), ('eletronicos', 'Eletrônicos'), ('essenciais', 'Essenciais')]
ROTULO = dict(PILARES) | {'simcard': 'SIM Card', 'outros': 'Outros'}
SERVICOS = ['movel', 'fixa', 'seguros', 'sva']
PRODUTOS = ['smartphone', 'eletronicos', 'essenciais']
EM_QTD = {'fixa'}
ICONE = {'movel': 'fa-mobile-screen-button', 'fixa': 'fa-wifi', 'seguros': 'fa-shield-alt', 'sva': 'fa-play',
         'smartphone': 'fa-mobile', 'eletronicos': 'fa-headphones', 'essenciais': 'fa-plug', 'simcard': 'fa-sim-card'}

MICROS = [('bl_b2c', 'Banda Larga B2C'), ('bl_b2b', 'Banda Larga B2B'), ('movel_b2b', 'Móvel B2B'),
          ('vale_saude', 'Vale Saúde'), ('seguro_residencial', 'Seguro Residencial'), ('easy_anual', 'Vivo Easy Anual'),
          ('auto_monitoramento', 'Auto Monitoramento'), ('casa_5g', 'Casa 5G'), ('easy_21', 'Easy 21')]
ROTULO_MICRO = dict(MICROS)

# Os microindicadores que dão a estrela do BSC e o "Elegível" da Matinal: os 6 do Power BI (15/12/2026).
MICROS_ELEGIVEL = [('Fixa B2B', {'bl_b2b'}), ('Móvel B2B', {'movel_b2b'}), ('Vale Saúde', {'vale_saude'}),
                   ('Seguro Residencial', {'seguro_residencial'}), ('Vivo Easy', {'easy_anual', 'easy_21'}),
                   ('Auto Monitoramento', {'auto_monitoramento'})]

# BSC: peso de cada pilar na pontuação, para loja com Fixa (com fibra) e sem Fixa (sem fibra).
# 18/12/2026 (planilha "Corrigir no portal", item 1): com fibra, Eletrônicos 8 e SVA 3, como no Power BI.
PESOS_COM_FIBRA = {'movel': 30, 'fixa': 32, 'smartphone': 10, 'eletronicos': 8, 'essenciais': 9, 'seguros': 8, 'sva': 3}
PESOS_SEM_FIBRA = {'movel': 50, 'fixa': 0, 'smartphone': 15, 'eletronicos': 10, 'essenciais': 11, 'seguros': 10, 'sva': 4}
TETO_BSC = 1.5            # cada pilar conta no máximo 150% na pontuação
# Elegível (18/12/2026, item 2): loja do interior (sem Fixa) com os 6 pilares dela na meta; as demais com os 7, Fixa junto.
# As 8 lojas do interior não vendem fibra: a Fixa lançada nelas conta como Móvel (item 7) e o Casa 5G faz as vezes da
# Fibra B2B no "Elegível" dos Zerados (item 11).
LOJAS_SEM_FIBRA = frozenset({'ANCHIETA', 'BOM JESUS DO ITABAPOANA', 'ICONHA', 'MIRACEMA', 'PIUMA', 'QUISSAMA',
                             'SANTO ANTONIO DE PADUA', 'SAO FIDELIS'})
EASY_MENSAL = 0.35        # Vivo Easy Mensal conta 35% do valor (item 4)

# Produtividade (vendas por dia útil, por CN) — a linha "Meta" do Power BI.
META_PRODUTIVIDADE = [('fixa_b2c', 'Fixa B2C', .57), ('fixa_b2b', 'Fixa B2B', 1.8), ('controle', 'Controle', .64),
                      ('pos', 'Pós', 1), ('smartphone', 'Smartphone', 1), ('eletronicos', 'Eletrônicos', 1),
                      ('essenciais', 'Essenciais', 2), ('sva', 'SVA', .6), ('seguros', 'Seguros', .7)]

CHAVE_VERSAO = 'vendas:painel:versao'
CHAVE_CADASTRO = 'vendas:painel:versao_cadastro'
TEMPO_LOCAL = 600


# ---------------------------------------------------------------------------
# versão do cache (muda a cada gravação) — ligada em vendas/signals.py
# ---------------------------------------------------------------------------
def _versao(chave):
    """A versão vale para a requisição inteira: uma ida ao Redis por tela, e todos os blocos contam a mesma coisa."""
    def ler():
        v = cache.get(chave)
        if v is None:
            v = str(_time.time())
            cache.set(chave, v, None)
        return v
    return memo_da_requisicao(chave, ler)


def versao():
    return _versao(CHAVE_VERSAO)


def versao_cadastro():
    return _versao(CHAVE_CADASTRO)


def _renovar(*chaves):
    for chave in chaves:
        esquecer_da_requisicao(chave)
        try:
            cache.set(chave, str(_time.time()), None)
        except Exception as exc:  # noqa: BLE001 — sem Redis a tela só fica até 10 min atrás
            logger.warning('Painel de vendas: não deu para trocar a versão do cache: %s', exc)


def tocar(**_kwargs):
    """Renova tudo (meta ou loja mudou, ou gravação em lote, que não dispara sinal)."""
    _renovar(CHAVE_CADASTRO, CHAVE_VERSAO)


def tocar_vendas(**_kwargs):
    """Renova só o que depende de venda."""
    _renovar(CHAVE_VERSAO)


def _local():
    try:
        return caches['local']
    except Exception:  # noqa: BLE001
        return cache


def _guardado(chave, fazer, qual=versao):
    chave = f'vendas:painel:{qual()}:{chave}'
    local = _local()
    achado = local.get(chave)
    if achado is None:
        achado = fazer()
        local.set(chave, achado, TEMPO_LOCAL)
    return achado


def _do_cadastro(chave, fazer):
    """Guarda o que não depende de venda: sobrevive aos lançamentos."""
    return _guardado(f'cad:{chave}', fazer, versao_cadastro)


def norm(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '').upper())
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).split())


# ---------------------------------------------------------------------------
# calendário
# ---------------------------------------------------------------------------
@lru_cache(maxsize=16)
def livres(ano):
    from quadro_hc.dias_uteis import feriados
    # véspera de Natal e de Ano-Novo não contam como dia útil no painel (20 DU em dez/2026)
    return frozenset(feriados(ano) | {date(ano, 12, 24), date(ano, 12, 31)})


def e_du(d):
    return d.weekday() < 5 and d not in livres(d.year)


@dataclass
class Calendario:
    ref: date
    inicio: date = field(init=False)
    fim: date = field(init=False)
    dus: list = field(init=False)

    def __post_init__(self):
        self.inicio = self.ref.replace(day=1)
        self.fim = self.ref.replace(day=monthrange(self.ref.year, self.ref.month)[1])
        self.dus = [self.inicio + timedelta(days=i) for i in range((self.fim - self.inicio).days + 1)
                    if e_du(self.inicio + timedelta(days=i))]

    @property
    def total(self):
        return len(self.dus) or 1

    @property
    def decorridos(self):
        """Dias úteis até a data (inclusive: o painel é D0)."""
        return sum(1 for d in self.dus if d <= self.ref)

    @property
    def restantes(self):
        """Dias úteis depois da data."""
        return self.total - self.decorridos

    @property
    def restantes_com_hoje(self):
        return sum(1 for d in self.dus if d >= self.ref) or 1

    def mes_anterior_mesmo_dia(self):
        ant = self.inicio - timedelta(days=1)
        return ant.replace(day=min(self.ref.day, monthrange(ant.year, ant.month)[1]))


def _um_mes_antes(d):
    ant = d.replace(day=1) - timedelta(days=1)
    return ant.replace(day=min(d.day, ant.day))


@dataclass
class Periodo(Calendario):
    """O filtro "De – até" (22/12/2026): os dias úteis são os do período e ele já conta inteiro (sem projeção)."""
    de: date

    def __post_init__(self):
        self.inicio, self.fim = self.de, self.ref
        self.dus = [d for d in (self.de + timedelta(days=i) for i in range((self.ref - self.de).days + 1)) if e_du(d)]

    def mes_anterior_mesmo_dia(self):
        return _um_mes_antes(self.ref)


def mes_rotulo(d):
    return ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'][d.month - 1] + f'/{d:%y}'


# ---------------------------------------------------------------------------
# lojas, coordenações e pessoas
# ---------------------------------------------------------------------------
def lojas():
    """{chave: {chave, nome, coord, regiao, setor_id}} — LojaMeta (as lojas com meta) + setores com venda sem LojaMeta."""
    return _do_cadastro('lojas', _lojas)


def _lojas():
    from gestao_metas.models import LojaMeta
    from users.coordenacoes import mapa_pdv_coordenacao
    from users.models import Sector

    from .models import Venda
    try:
        mapa = {norm(k): v for k, v in mapa_pdv_coordenacao().get('pdvs', {}).items()}
    except Exception:  # noqa: BLE001
        mapa = {}
    saida = {}
    for lm in LojaMeta.objects.filter(ativa=True).order_by('ordem', 'nome'):
        chave = f'L{lm.pk}'
        coord = mapa.get(norm(lm.nome)) or mapa.get(norm(lm.chave)) or ('SP' if lm.regiao == 'SP' else 'SEM COORDENAÇÃO')
        saida[chave] = {'chave': chave, 'nome': lm.nome.upper(), 'coord': coord, 'regiao': lm.regiao or '',
                        'setor_id': lm.setor_id, 'sem_fibra': sem_fibra(lm.nome)}
    com_meta = {x['setor_id'] for x in saida.values() if x['setor_id']}
    sem = set(Venda.objects.exclude(loja_id=None).order_by().values_list('loja_id', flat=True).distinct()) - com_meta
    for s in Sector.objects.filter(pk__in=sem):
        nome = norm(s.name).replace('LOJA ', '', 1)
        saida[f'S{s.pk}'] = {'chave': f'S{s.pk}', 'nome': nome, 'coord': mapa.get(nome, 'OUTROS'), 'regiao': '',
                             'setor_id': s.pk, 'sem_fibra': sem_fibra(nome)}
    return saida


def sem_fibra(nome):
    """A loja é uma das 8 do interior, que não vendem fibra (``LOJAS_SEM_FIBRA``)."""
    n = norm(nome)
    return n in LOJAS_SEM_FIBRA or n.replace('LOJA ', '', 1) in LOJAS_SEM_FIBRA


def chaves_sem_fibra():
    return frozenset(k for k, x in lojas().items() if x.get('sem_fibra'))


def hc_ideal():
    """{chave da loja: consultores que a loja deveria ter} — o HC previsto do Quadro de HC (Consultor + Consultor pleno)."""
    def fazer():
        try:
            from quadro_hc.models import HCPrevisto
            l_do_s, saida = loja_do_setor(), defaultdict(int)
            for setor, n in HCPrevisto.objects.filter(funcao__in=('Consultor', 'Consultor pleno')).values_list('setor_id', 'quantidade'):
                if setor in l_do_s:
                    saida[l_do_s[setor]] += n
            return dict(saida)
        except Exception as exc:  # noqa: BLE001 — sem o quadro a produtividade divide só pelos CNs
            logger.warning('Painel de vendas: HC previsto indisponível: %s', exc)
            return {}
    return _do_cadastro('hc_ideal', fazer)


def loja_do_setor():
    return {x['setor_id']: k for k, x in lojas().items() if x['setor_id']}


def fotos_das_lojas():
    """{chave da loja: endereço da foto do setor} — a foto enviada em /users/manage/sectors/."""
    def ler():
        from users.foto_setor import urls
        do_setor = loja_do_setor()
        return {do_setor[s]: url for s, url in urls(list(do_setor)).items()}
    try:
        return _do_cadastro('fotos_lojas', ler)
    except Exception as exc:  # noqa: BLE001 — sem a foto o pódio sai com o ícone de loja
        logger.warning('Painel de vendas: as fotos das lojas não carregaram: %s', exc)
        return {}


def coordenacoes():
    return sorted({x['coord'] for x in lojas().values()})


def gerentes():
    """{user_id: {nome, lojas: [chave]}} pela regra do Quadro de HC."""
    return _do_cadastro('gerentes', _gerentes)


def _gerentes():
    try:
        from quadro_hc.servicos import gerentes_por_loja
        por_setor = gerentes_por_loja()
    except Exception as exc:  # noqa: BLE001
        logger.warning('Painel de vendas: gerentes indisponíveis: %s', exc)
        return {}
    l_do_s = loja_do_setor()
    saida = {}
    for setor_id, pessoas in por_setor.items():
        if setor_id not in l_do_s:
            continue
        for u in pessoas[:1]:
            g = saida.setdefault(u.pk, {'nome': (u.get_full_name() or u.username).upper(), 'lojas': []})
            g['lojas'].append(l_do_s[setor_id])
    return saida


def pessoas(ids):
    """{id: {nome, loja, admissao, foto}} dos vendedores (nome em maiúsculas, como no painel)."""
    from django.contrib.auth import get_user_model
    ids = sorted({i for i in ids if i})
    if not ids:
        return {}
    chave = f'pessoas:{hash(tuple(ids))}'

    def fazer():
        l_do_s = loja_do_setor()
        saida = {}
        for u in get_user_model().objects.filter(pk__in=ids).only(
                'id', 'first_name', 'last_name', 'username', 'sector_id', 'admission_date', 'profile_picture'):
            try:
                foto = u.profile_picture.url if u.profile_picture else ''
            except Exception:  # noqa: BLE001 — storage fora do ar não derruba o painel
                foto = ''
            saida[u.pk] = {'nome': (u.get_full_name() or u.username).upper().strip(), 'loja': l_do_s.get(u.sector_id, ''),
                           'admissao': u.admission_date, 'foto': foto}
        return saida
    return _do_cadastro(chave, fazer)


def coordenadores():
    """{coordenação: {nome, foto}} — a ligação de /users/commission/coordenacoes/; sem ela, a carteira do Quadro de HC
    que tem mais lojas daquela coordenação."""
    return _do_cadastro('coordenadores', _coordenadores)


def _coordenadores():
    from quadro_hc.models import Carteira
    from users.coordenacoes import ligacoes, normalizar
    L, do_setor = lojas(), loja_do_setor()
    dono = {}
    try:
        ligados = {l['chave']: l['user_id'] for l in ligacoes() if l['user_id']}
        votos = defaultdict(lambda: defaultdict(int))
        for uid, setor in Carteira.objects.exclude(coordenador=None).values_list('coordenador_id', 'lojas'):
            if setor in do_setor:
                votos[L[do_setor[setor]]['coord']][uid] += 1
        for coord in {x['coord'] for x in L.values()}:
            uid = ligados.get(normalizar(coord)) or (max(votos[coord], key=votos[coord].get) if votos.get(coord) else None)
            if uid:
                dono[coord] = uid
    except Exception as exc:  # noqa: BLE001 — sem a ligação o pódio sai sem foto
        logger.warning('Painel de vendas: coordenadores indisponíveis: %s', exc)
    quem = pessoas(list(dono.values()))
    return {c: {'nome': quem[u]['nome'], 'foto': quem[u]['foto']} for c, u in dono.items() if u in quem}


def snipers():
    """[{nome, foto, coord}] do grupo SNIPER, com quem coordena cada um (os vínculos são os do Simulador)."""
    return _do_cadastro('snipers', _snipers)


def _snipers():
    try:
        from simulator.models import SniperAssignment
        from simulator.services import get_all_snipers
        ids = [u.pk for u in get_all_snipers()]
        chefe = dict(SniperAssignment.objects.filter(sniper_id__in=ids).values_list('sniper_id', 'coordinator_id'))
    except Exception as exc:  # noqa: BLE001
        logger.warning('Painel de vendas: snipers indisponíveis: %s', exc)
        return []
    quem = pessoas(ids + list(chefe.values()))
    return [{'nome': quem[i]['nome'], 'foto': quem[i]['foto'], 'coord': quem.get(chefe.get(i), {}).get('nome', '')}
            for i in ids if i in quem]


# ---------------------------------------------------------------------------
# fatos (itens de venda traduzidos para pilar)
# ---------------------------------------------------------------------------
def _tem(nome, *palavras):
    n = norm(nome)
    return any(p in n for p in palavras)


def _servico(s, cnpj, interior=False):
    """(pilar, sub, valor, qtd, micros, extras) do serviço, ou None se não entra em pilar.

    18/12/2026 (planilha "Corrigir no portal"): o valor é a receita do Vivo Go quando a venda tem (item 8; às vezes é
    menor que o plano); sem ela, o plano (ou o delta na migração/troca). Vivo Easy Mensal conta 35% (item 4); o volume
    da Fixa é banda larga + TV, o fixo (voz) não soma (item 5); Casa 5G é Móvel em R$ (item 6); e a fibra lançada numa
    loja do interior (``interior``) conta como Móvel em R$ (item 7).
    """
    tipo, seg = s['tipo_servico'], s['segmentacao']
    nome = s['plano_novo'] or s['servico'] or ''
    receita = s.get('receita')
    valor = float(s['valor_plano'] or 0) if receita is None else float(receita)
    micros = []
    if _tem(nome, 'EASY') and (_tem(nome, 'ANUAL') or _tem(nome, 'EASY 21', 'EASY21', 'LITE 21')):
        micros.append('easy_21' if _tem(nome, 'EASY 21', 'EASY21', 'LITE 21') else 'easy_anual')
    if tipo == 'SEGURO':
        resid = _tem(nome, 'RESIDENCIAL')
        if resid:
            micros.append('seguro_residencial')
        return 'seguros', 'Residencial' if resid else 'Celular', valor, 1, micros, {}
    if tipo == 'SVA':
        if _tem(nome, 'VALE SAUDE'):
            micros.append('vale_saude')
        if _tem(nome, 'AUTOMONITORAMENTO', 'AUTO MONITORAMENTO'):
            micros.append('auto_monitoramento')
        return 'sva', 'SVA', valor, 1, micros, {}
    if _tem(nome, 'CASA 5G') and tipo in ('ALTA', 'REATIVACAO'):
        micros.append('casa_5g')
        return 'movel', 'Casa 5G', valor, 1, micros, {'tipo': tipo}
    if seg == 'FIBRA':
        if tipo == 'ALTA':
            if interior:
                return 'movel', 'Fixa (interior)', valor, 1, micros, {'tipo': tipo}
            tv = _tem(nome, ' TV', 'TV ') or norm(nome).startswith('TV')
            fixo = not tv and _tem(nome, 'FIXO')
            sub = 'Alta TV' if tv else ('Alta Fixo' if fixo else ('Portabilidade' if s['portabilidade'] else 'Alta BL'))
            bl = not tv and not fixo
            if bl:
                micros.append('bl_b2b' if cnpj else 'bl_b2c')
            return 'fixa', sub, valor, 0 if fixo else 1, micros, {'tv': tv, 'bl': bl}
        if tipo == 'TROCA_PLANO':
            return 'fixa', 'Upgrade', valor, 0, micros, {}
        return None
    if seg in ('POS', 'CONTROLE', 'EMPRESAS') and tipo in ('ALTA', 'MIGRACAO', 'TROCA_PLANO', 'REATIVACAO'):
        if receita is None and tipo in ('MIGRACAO', 'TROCA_PLANO') and s['delta'] is not None:
            valor = max(0.0, float(s['delta']))
        if _tem(nome, 'EASY') and _tem(nome, 'MENSAL'):
            valor *= EASY_MENSAL
        if seg == 'EMPRESAS' or cnpj:
            micros.append('movel_b2b')
        sub = {'POS': 'Pós', 'CONTROLE': 'Controle', 'EMPRESAS': 'Empresas'}[seg]
        return 'movel', sub, valor, 1, micros, {'tipo': tipo}
    return None


def _produto(p):
    cat = p['categoria_slv']
    total = float(p['valor_venda'] or 0) * (p['qtde'] or 1)
    nome = p['nome_produto'] or ''
    if cat == 'aparelho':
        return 'smartphone', 'Smartphone', total
    if cat == 'eletronico':
        if norm(p['categoria']) == 'SIMCARD' or _tem(nome, 'SIMCARD', 'SIM CARD', 'CHIP'):
            # 18/12/2026 (item 3): o SIM Card soma no pilar Smartphones (continua com o subpilar "SIM Card").
            return 'smartphone', 'SIM Card', total
        return 'eletronicos', 'Eletrônicos', total
    if cat == 'essencial':
        if _tem(nome, 'PELICULA', 'VIDRO'):
            sub = 'Película'
        elif _tem(nome, 'CAPA', 'CAPINHA'):
            sub = 'Capa'
        elif _tem(nome, 'ALCA', 'CORDAO', 'STRAP'):
            sub = 'Alça'
        elif _tem(nome, 'CARREG', 'FONTE', 'CABO'):
            sub = 'Carregadores'
        else:
            sub = 'Outros'
        return 'essenciais', sub, total
    return 'outros', 'Outros', total


def fatos(inicio, fim):
    """Itens de venda com data entre ``inicio`` e ``fim`` (datas), já no pilar. Lista de dicts."""
    return _guardado(f'fatos:{inicio}:{fim}', lambda: _fatos(inicio, fim))


def _fatos(inicio, fim):
    from .models import VendaProduto, VendaServico
    tz = timezone.get_current_timezone()
    a = timezone.make_aware(datetime.combine(inicio, time.min), tz)
    b = timezone.make_aware(datetime.combine(fim + timedelta(days=1), time.min), tz)
    base = ['id', 'venda_id', 'venda__data_venda', 'venda__loja_id', 'venda__vendedor_id', 'venda__created_by_id',
            'venda__cliente_cpf', 'venda__verificacao_d1__status', 'venda__verificacao_d1__revertida']
    no_periodo = dict(venda__data_venda__gte=a, venda__data_venda__lt=b, d1_excluido=False)
    servicos = list(VendaServico.objects.filter(**no_periodo)
                    .values(*base, 'tipo_servico', 'segmentacao', 'servico', 'plano_novo', 'valor_plano', 'delta', 'portabilidade',
                            'receita'))
    produtos = list(VendaProduto.objects.filter(**no_periodo)
                    .values(*base, 'nome_produto', 'categoria_slv', 'categoria', 'valor_venda', 'qtde', 'serial',
                            'venda__forma_pagamento'))
    l_do_s = loja_do_setor()
    if {x['venda__loja_id'] for x in servicos + produtos if x['venda__loja_id']} - set(l_do_s):
        _renovar(CHAVE_CADASTRO)        # primeira venda de uma loja sem meta: ela entra na lista agora
        l_do_s = loja_do_setor()
    interior = chaves_sem_fibra()
    saida = []

    def comum(x):
        quando = timezone.localtime(x['venda__data_venda'], tz)
        st = x['venda__verificacao_d1__status'] or 'PENDENTE'
        if x['venda__verificacao_d1__revertida']:
            st = 'CONTESTADA'
        return {'venda': x['venda_id'], 'dia': quando.date(), 'hora': quando.strftime('%H:%M'),
                'cli': ''.join(c for c in (x['venda__cliente_cpf'] or '') if c.isdigit()),
                'loja': l_do_s.get(x['venda__loja_id'], ''), 'vend': x['venda__vendedor_id'] or x['venda__created_by_id'] or 0,
                'd1': st}

    for s in servicos:
        cnpj = len(''.join(c for c in (s['venda__cliente_cpf'] or '') if c.isdigit())) == 14
        r = _servico(s, cnpj, interior=l_do_s.get(s['venda__loja_id'], '') in interior)
        if r is None:
            continue
        pilar, sub, valor, qtd, micros, extra = r
        f = comum(s)
        f.update({'item': f'S{s["id"]}', 'pilar': pilar, 'sub': sub, 'nome': s['plano_novo'] or s['servico'],
                  'serv': dict(VendaServico.TIPOS).get(s['tipo_servico'], s['tipo_servico']),
                  'valor': valor, 'qtd': qtd, 'n': 1, 'micros': tuple(micros), 'b2b': cnpj or s['segmentacao'] == 'EMPRESAS',
                  'tv': extra.get('tv', False), 'bl': extra.get('bl', False), 'seg': s['segmentacao'], 'serial': '',
                  'pagamento': ''})
        saida.append(f)
    for p in produtos:
        pilar, sub, total = _produto(p)
        f = comum(p)
        f.update({'item': f'P{p["id"]}', 'pilar': pilar, 'sub': sub, 'nome': p['nome_produto'], 'serv': 'Produto',
                  'valor': total, 'qtd': p['qtde'] or 1, 'n': p['qtde'] or 1, 'micros': (), 'b2b': False,
                  'tv': False, 'bl': False, 'seg': '', 'serial': p['serial'] or '',
                  'pagamento': p['venda__forma_pagamento'] or ''})
        saida.append(f)
    saida.sort(key=lambda f: (f['dia'], f['hora'], f['venda']))
    return saida


def fibras_canceladas(inicio, fim):
    """Itens de fibra do período (``'S<id>'``) que o módulo Fibras (Esteira Vivo) diz que foram cancelados.

    Casa pelo número da ordem digitado na venda. Ordem achada em mais de uma venda do Fibras só conta como cancelada
    se todas estiverem canceladas.
    """
    return _guardado(f'canceladas:{inicio}:{fim}', lambda: _fibras_canceladas(inicio, fim))


def _digitos(txt):
    return ''.join(c for c in str(txt or '') if c.isdigit())


def _fibras_canceladas(inicio, fim):
    from .models import VendaServico
    itens = {f['item'] for f in fatos(inicio, fim) if f['pilar'] == 'fixa' and f['qtd']}
    if not itens:
        return frozenset()
    try:
        from fibras.models import Fibra
        status = defaultdict(set)
        for st, *ordens in (Fibra.objects.filter(data_da_venda__gte=inicio - timedelta(days=15),
                                                 data_da_venda__lte=fim + timedelta(days=15))
                            .values_list('status', 'ordem_manual', 'ordem_vinculada', 'numero_protocolo')):
            for o in {_digitos(o) for o in ordens}:
                if o:
                    status[o].add(st)
    except Exception as exc:  # noqa: BLE001 — sem o Fibras a coluna fica zerada, o resto da tela segue
        logger.warning('Painel de vendas: status das fibras indisponível: %s', exc)
        return frozenset()
    ordem = VendaServico.objects.filter(pk__in=[int(i[1:]) for i in itens]).values_list('pk', 'numero_ordem')
    return frozenset(f'S{pk}' for pk, o in ordem if status.get(_digitos(o)) == {Fibra.STATUS_CANCELADO})


def real_de(soma, pilar):
    """O número que se compara com a meta: quantidade na Fixa, R$ nos outros."""
    return soma['qtd'] if pilar in EM_QTD else soma['valor']


def somar(fs, por=lambda f: f['pilar']):
    """{chave: {valor, qtd, n, vendas}} — ``por`` devolve a chave (ou None para pular)."""
    saida = defaultdict(lambda: {'valor': 0.0, 'qtd': 0.0, 'n': 0, 'vendas': set()})
    for f in fs:
        k = por(f)
        if k is None:
            continue
        s = saida[k]
        s['valor'] += f['valor']
        s['qtd'] += f['qtd']
        s['n'] += f['n']
        s['vendas'].add(f['venda'])
    return saida


VAZIO = {'valor': 0.0, 'qtd': 0.0, 'n': 0, 'vendas': frozenset()}


# ---------------------------------------------------------------------------
# metas
# ---------------------------------------------------------------------------
def metas(mes):
    """{'loja': {(chave, pilar): meta}, 'cn': {(uid, pilar): meta}, 'cn_loja': {uid: chave}, 'hc': {chave: n},
        'cn_pct': {(uid, pilar): % da meta cheia}, 'existe': bool} da competência do mês."""
    return _do_cadastro(f'metas:{mes:%Y-%m}', lambda: _metas(mes))


def _metas(mes):
    from gestao_metas.models import Competencia, MetaConsultor, MetaLoja
    comp = Competencia.objects.filter(mes=mes.replace(day=1)).first()
    saida = {'loja': {}, 'cn': {}, 'cn_loja': {}, 'hc': {}, 'existe': comp is not None, 'cn_nome': {}, 'cn_pct': {}}
    if comp is None:
        return saida
    for m in MetaLoja.objects.filter(competencia=comp):
        valor = m.meta_final
        if valor is not None:
            saida['loja'][(f'L{m.loja_id}', m.pilar)] = float(valor)
    cns = defaultdict(set)
    for m in MetaConsultor.objects.filter(competencia=comp).exclude(colaborador=None):
        k = (m.colaborador_id, m.pilar)
        saida['cn'][k] = saida['cn'].get(k, 0.0) + float(m.meta)
        saida['cn_pct'][k] = m.percentual
        saida['cn_loja'][m.colaborador_id] = f'L{m.loja_id}'
        saida['cn_nome'][m.colaborador_id] = (m.colaborador_nome or '').upper()
        cns[f'L{m.loja_id}'].add(m.colaborador_id)
    saida['hc'] = {k: len(v) for k, v in cns.items()}
    return saida


def metas_do_periodo(de, ate):
    """As metas de ``metas`` para um período: a meta de cada mês ÷ dias úteis do mês × dias úteis dele no período."""
    saida = {'loja': {}, 'cn': {}, 'cn_loja': {}, 'hc': {}, 'existe': False, 'cn_nome': {}, 'cn_pct': {}}
    mes = de.replace(day=1)
    while mes <= ate:
        cal, mt = Calendario(mes), metas(mes)
        parte = sum(1 for d in cal.dus if de <= d <= ate) / cal.total
        saida['existe'] = saida['existe'] or mt['existe']
        for quem in ('loja', 'cn'):
            for k, v in mt[quem].items():
                if parte:
                    saida[quem][k] = saida[quem].get(k, 0.0) + v * parte
        for quem in ('cn_loja', 'cn_nome', 'cn_pct', 'hc'):
            saida[quem].update(mt[quem])
        mes = cal.fim + timedelta(days=1)
    return saida


# ---------------------------------------------------------------------------
# recorte (coordenação / loja / gerente / CN) e as contas de meta
# ---------------------------------------------------------------------------
@dataclass
class Recorte:
    coord: str = ''
    loja: str = ''
    cn: int = 0
    gerente: int = 0
    # Lista fechada de lojas (a carteira de um coordenador) e o nome que aparece para ela.
    grupo: tuple = ()
    nome: str = ''

    def lojas(self):
        todas = lojas()
        if self.cn:
            achada = pessoas([self.cn]).get(self.cn, {}).get('loja')
            return [achada] if achada else []
        if self.loja:
            return [self.loja] if self.loja in todas else []
        if self.gerente:
            return list(gerentes().get(self.gerente, {}).get('lojas', []))
        if self.grupo:
            return [k for k in self.grupo if k in todas]
        if self.coord:
            return [k for k, x in todas.items() if x['coord'] == self.coord]
        return list(todas)

    def filtrar(self, fs):
        if self.cn:
            so = set(self.grupo)
            return [f for f in fs if f['vend'] == self.cn and (not so or f['loja'] in so)]
        if not (self.coord or self.loja or self.gerente or self.grupo):
            return fs
        ls = set(self.lojas())
        return [f for f in fs if f['loja'] in ls]

    @property
    def vazio(self):
        return not (self.coord or self.loja or self.cn or self.gerente or self.grupo)

    def meta(self, mt, pilar):
        if self.cn:
            return mt['cn'].get((self.cn, pilar))
        ls = self.lojas()
        vals = [mt['loja'][(l, pilar)] for l in ls if (l, pilar) in mt['loja']]
        return sum(vals) if vals else None

    def rotulo(self):
        if self.cn:
            return pessoas([self.cn]).get(self.cn, {}).get('nome', f'#{self.cn}')
        if self.loja:
            return lojas().get(self.loja, {}).get('nome', self.loja)
        if self.gerente:
            return 'GERENTE ' + gerentes().get(self.gerente, {}).get('nome', '')
        if self.grupo:
            return self.nome or f'{len(self.grupo)} LOJAS'
        if self.coord:
            return self.coord
        return 'REDE'


def conta(real_mes, real_dia, meta_mes, cal):
    """As contas de um pilar no recorte: as mesmas do Power BI, com o dia = D0."""
    meta = meta_mes or 0.0
    total, dec = cal.total, cal.decorridos
    meta_du = meta / total if meta else 0.0
    meta_ate = meta_du * dec
    proj = (real_mes / dec * total) if dec else real_mes
    falta = max(0.0, meta - real_mes)
    gap = falta / cal.restantes if cal.restantes else falta
    return {
        'meta': meta_mes, 'real': real_mes, 'real_dia': real_dia, 'meta_du': meta_du, 'meta_ate': meta_ate,
        'ating_ate': (real_mes / meta_ate) if meta_ate else None, 'ating_mes': (real_mes / meta) if meta else None,
        'ating_dia': (real_dia / meta_du) if meta_du else None, 'proj': proj, 'proj_pct': (proj / meta) if meta else None,
        'falta': falta, 'falta_ate': max(0.0, meta_ate - real_mes),
        'gap': gap,
        # Resultados e Detalhado (18/12/2026, item 15): o GAP nunca fica abaixo da meta do dia; na Matinal vale o ``gap``.
        'gap_min': max(gap, meta_du) if meta else gap,
    }


def cor(pct):
    """Ícone do atingimento: verde na meta, amarelo perto (≥ 70%), vermelho longe."""
    if pct is None:
        return ''
    return 'ok' if pct >= 1 else ('atencao' if pct >= .7 else 'ruim')


def pilares_bsc(com_fibra):
    """Os pilares que contam no BSC: os 7 com fibra; sem fibra, os 6 sem a Fixa."""
    pesos = PESOS_COM_FIBRA if com_fibra else PESOS_SEM_FIBRA
    return [k for k, p in pesos.items() if p]


def bsc(ating, com_fibra):
    """(pontuação, pilares na meta, elegível) — cada pilar pesa o seu % (teto 150%).

    Elegível (18/12/2026): todos os pilares do BSC na meta — 7 de 7 com a Fixa; na loja do interior (sem fibra), 6 de 6.
    """
    pesos = PESOS_COM_FIBRA if com_fibra else PESOS_SEM_FIBRA
    pont = sum(p * min(TETO_BSC, ating.get(k) or 0) for k, p in pesos.items())
    contam = pilares_bsc(com_fibra)
    na_meta = sum(1 for k in contam if (ating.get(k) or 0) >= 1)
    return pont, na_meta, na_meta == len(contam)
