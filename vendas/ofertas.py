"""As ofertas da Vivo por pilar, para o resumo estratégico da Matinal (23/12/2026).

A fonte são as matérias do Conteúdos Vivo que o robô já lê (``assistente.ItemConteudo``): só as vigentes e abertas a todos.
Matéria que fala de remuneração é do SUPERADMIN e nunca entra. O pilar sai do título; o prazo, do título ou do resumo.
Nada é inventado: pilar sem matéria vigente fica sem oferta.

Fixa (29/12/2026): em vez das matérias, as ofertas mais vendidas na rede ("deve vir as mais vendidas no fixo").
"""
import logging
import re
from collections import Counter
from datetime import date, timedelta

from django.core.cache import cache

from .indicadores import norm

logger = logging.getLogger(__name__)

MAXIMO = 4                    # ofertas por pilar
SEM_PRAZO = 60                # dias: matéria que não diz até quando vale só entra enquanto é recente
SECOES = ('Ofertas Vigentes', 'Alavancas Comerciais', 'Novidades da Semana', 'Móvel', 'Fixa', 'Aparelhos', 'IC1 Serviços', 'Guia B2B',
          'Processos')

PILAR = {
    'movel': r'\bMOVEL\b|\bCONTROLE\b|\bPOS(-PAGO)?\b|\bPRE-?PAGO\b|VIVO LITE|VIVO TOTAL|SMART EMPRESAS|SATELITE|\bBOX 5G\b|CASA 5G',
    'fixa': r'\bFIBRA\b|VIVO TOTAL|BANDA LARGA|\bGIGA\b|WI-?FI|VIVO TV|FIXA BASICA',
    'smartphone': r'IPHONE|SMARTPHONE|\bMOTO G|MOTOROLA|GALAXY [SAZ]\d|\bJOVI\b|VIVO RENOVA|BUNDLE SAMSUNG',
    'eletronicos': r'\bTVS\b|SMART TV|WATCH|TABLETS?|\bTAB\b|AIRPODS|\bFONES?\b|CAIXA DE SOM|\bECHO\b|\bJBL\b|MASSAGE|RELAXMEDIC|TECH OFERTAS'
                   r'|STARLINK|GTA|ZELDA|SUPER MARIO',
    'essenciais': r'\bOVVI\b|\bCAPAS?\b|\bALCAS?\b|PELICULA|CARREGADOR|ACESSORIO|BUNDLE (APPLE|SAMSUNG|MOTOROLA|JOVI)|BUNDLES JOVI',
    'sva': r'VALE SAUDE|AUTOMONITORAMENTO|COMBOS? DE APPS|STREAMING|MCAFEE|DISNEY|GLOBOPLAY|NETFLIX|YOUTUBE',
    'seguros': r'\bSEGUROS?\b|APPLECARE',
}
# Remuneração, rotina interna e campanha para o vendedor não são oferta para o cliente.
FORA = re.compile(r'COMISSION|REMUNERA|\bFATOR|MULTIPLICADOR|BIBLIOTECH|COMPARATIV|POS-VENDA|DEFEITO|ATRASO|ORIENTAC|ALTERACAO|USO INDEVIDO'
                  r'|DESCONTINUA|MANUAL|RELATORIO|FLUXO|POLITICA|LIVELO|PIX AUTOMATICO|LIMITE DE COMPRA')
CANAL = re.compile(r'\s*[-–]\s*(estoque avan[çc]ado|parceiros?( lojas?)?)\s*$', re.I)
PRAZO = re.compile(r'\b(?:at[ée]|a|e)\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?', re.I)


def _ate(texto, publicado, ref):
    """O último dia que a matéria cita como fim ("de 01 a 28/12/2026", "até 31/12"); None se não diz."""
    achadas = []
    for d, m, a in PRAZO.findall(texto):
        try:
            achadas.append(date(int(a or (publicado or ref).year), int(m), int(d)))
        except ValueError:
            continue
    return max(achadas) if achadas else None


def _ler(ref):
    from assistente.models import ItemConteudo
    itens = ItemConteudo.objects.filter(vigente=True, restrito=False, substituido=False, secao__in=SECOES, robo__fonte='CONTEUDOS_VIVO') \
        .order_by('-publicado_em', '-pk').values('id', 'titulo', 'secao', 'resumo', 'publicado_em', 'vigencia_fim')
    saida = {p: [] for p in PILAR}
    vistos = set()
    for i in itens:
        titulo = CANAL.sub('', i['titulo']).strip()
        T, resumo = norm(titulo), ' '.join((i['resumo'] or '').split())
        if T in vistos or FORA.search(T) or FORA.search(norm(resumo)) or ('PURPLE FRIDAY' in T and ref.month != 11):
            continue
        ate = i['vigencia_fim'] or _ate(f'{titulo} {resumo}', i['publicado_em'], ref)
        if ate and ate < ref or not ate and (not i['publicado_em'] or i['publicado_em'] < ref - timedelta(days=SEM_PRAZO)):
            continue
        vistos.add(T)
        oferta = {'id': i['id'], 'titulo': titulo, 'resumo': '' if norm(resumo) == T else resumo[:220], 'ate': ate,
                  'ordem': (0 if i['secao'] == 'Ofertas Vigentes' else (1 if ate else 2))}
        for p, regra in PILAR.items():
            if (i['secao'] != 'Processos' or p == 'seguros') and re.search(regra, T):
                saida[p].append(oferta)
    return {p: sorted(x, key=lambda o: o['ordem'])[:MAXIMO] for p, x in saida.items()}


# ---------------------------------------------------------------------------
# Fixa: as mais vendidas
# ---------------------------------------------------------------------------
DIAS_MAIS_VENDIDAS = 30
VELOCIDADE = re.compile(r'(\d+(?:[.,]\d+)?)\s*(GIGA|GBPS|MBPS|MEGAS?|MB)\b')


def oferta_da_fixa(nome, tv=False):
    """O nome da oferta sem as variações do cadastro: "Vivo Total 500 Mbps (Total essencial)", "Vivo Total Essencial 500 MEGA 80GB" e
    "Vivo Total Essencial 500Mbps (oferta)" são a mesma, "Vivo Total 500 Mbps"."""
    limpo = ' '.join(re.sub(r'\([^)]*\)', ' ', nome or '').split()).strip(' -–')
    if tv:
        return limpo or 'TV'
    N = norm(nome)
    v = VELOCIDADE.search(N)
    if not v:
        return limpo or 'Internet Fibra'
    familia = 'Vivo Total' if 'VIVO TOTAL' in N else 'Internet Fibra Empresas' if 'EMPRESAS' in N else 'Internet Fibra'
    return f'{familia} {v[1]} {"Giga" if v[2][0] == "G" else "Mbps"}'


def mais_vendidas_da_fixa(ref):
    """As ofertas de banda larga e TV mais vendidas na rede nos últimos 30 dias, no formato das matérias (sem ``id``: não abrem nada)."""
    from . import indicadores as ind
    conta = Counter()
    for f in ind.fatos(ref - timedelta(days=DIAS_MAIS_VENDIDAS - 1), ref):
        if f['pilar'] == 'fixa' and (f['bl'] or f['tv']):
            conta[oferta_da_fixa(f['nome'], f['tv'])] += f['qtd']
    total = sum(conta.values())
    return [{'id': None, 'titulo': nome, 'n': n, 'resumo': f'{n} {"vendida" if n == 1 else "vendidas"} na rede em {DIAS_MAIS_VENDIDAS} dias, {n / total * 100:.0f}% da Fixa',
             'ate': None, 'ordem': i} for i, (nome, n) in enumerate(sorted(conta.items(), key=lambda x: (-x[1], x[0]))[:MAXIMO]) if n > 0]


def _com_a_fixa(ref):
    saida = _ler(ref)
    try:
        saida['fixa'] = mais_vendidas_da_fixa(ref) or saida['fixa']      # sem venda no período, as matérias
    except Exception:  # noqa: BLE001 — as ofertas dos outros pilares não dependem disto
        logger.exception('As ofertas mais vendidas da Fixa não foram calculadas')
    return saida


def _chave(ref, o_que='ofertas:2'):
    return f'vendas:{o_que}:{ref.isoformat()}'


def esquecer():
    """Uma matéria mudou de visibilidade: as ofertas guardadas de ontem, hoje e amanhã são relidas."""
    hoje = date.today()
    cache.delete_many([_chave(hoje + timedelta(days=n), q) for n in (-1, 0, 1) for q in ('ofertas:2', ARGUMENTOS)])


def por_pilar(ref):
    """{pilar: [{id, titulo, resumo, ate}]} vigentes no dia ``ref``; na Fixa, as mais vendidas (``id`` None)."""
    return cache.get_or_set(_chave(ref), lambda: _com_a_fixa(ref), 900)


# ---------------------------------------------------------------------------
# Argumentos de venda (29/12/2026): "oportunidades e ofertas com os argumentativos", só o que a Vivo publicou
# ---------------------------------------------------------------------------
ARGUMENTOS = 'argumentos:1'
MATERIAS, TRECHOS = 3, 4      # matérias por pilar e trechos por matéria
# A linha que abre uma lista de argumentos. A primeira regra vale mais: é a Vivo dizendo "use isto na venda".
ABRE_FORTE = re.compile(r'ARGUMENT|DICAS? (DE|PARA|DA) (VENDA|VENDER|OFERTA)|DICAS DE ARGUMENTACAO')
ABRE = re.compile(ABRE_FORTE.pattern + r'|VANTAGE|BENEFICIO|DIFERENCIA|DESTAQUES? D|POR QUE (OFERECER|VENDER|TER)|TUDO O QUE O CLIENTE'
                  r'|INFORMACOES IMPORTANTES PARA VOCE')
NAO_ABRE = re.compile(r'ORIENTAC|ORDEM DE|REGRA|PROCEDIMENTO|ELEGIB|PERGUNTA|DUVIDA|PONTA DA LINGUA|BONUS DE|COMISSION|REMUNERA')
MARCA = re.compile(r'^(?:[•▪●·*]|[-–](?=\s)|\d{1,2}[.)])\s*')
# Procedimento de loja, aviso e link não são argumento para o cliente.
OPERACAO = re.compile(r'PRATELEIRA INFINITA|ESTOQUE|REGULAMENTO|PARCELAMENTO|ACESSE|BAIXE|CONFIRA|CONSULTE|VERIFIQUE|REPARO|SALESFORCE|\bNEXT\b|\bSAP\b'
                      r'|NAO E PERMITID|VIDEO QUE|HTTP|WWW\.|VOUCHER|COMISSION|REMUNERA|\bFATOR|SOLICITAC|COR(ES)? DISPONIVE|\*\*|TELEFONICA')
SOLTA = re.compile(r'\b(DE|DA|DO|DAS|DOS|E|A|O|EM|PARA|COM|POR|OU|SEM|QUE|UMA?|AS?|OS?)$')   # frase cortada pela quebra de linha


def trechos(texto):
    """(vale mais?, [trechos]) dos argumentos publicados na matéria: os itens da lista que vem logo depois da chamada
    ("dicas de venda", "vantagens", "diferenciais"). O texto é o da Vivo, sem mudar nada além de juntar a linha quebrada."""
    achados, forte, dentro, ultimo = [], False, False, -1
    for crua in (texto or '').split('\n'):
        linha = ' '.join(crua.split())
        if not linha:
            continue
        marca = MARCA.match(linha)
        if marca:
            if dentro:
                achados.append(linha[marca.end():].strip())
                ultimo = len(achados) - 1
            continue
        if dentro and ultimo >= 0 and (linha[0].islower() or SOLTA.search(norm(achados[ultimo]))) and len(achados[ultimo]) < 400:
            achados[ultimo] += ' ' + linha          # continuação do item anterior
            continue
        L = norm(linha)
        dentro, ultimo = bool(ABRE.search(L)) and not NAO_ABRE.search(L) and len(linha) < 420, -1
        forte = forte or bool(dentro and ABRE_FORTE.search(L))
    bons, vistos = [], set()
    for a in achados:
        a = a.strip(' "“”;')
        N = norm(a)
        if a.endswith(':'):           # abre uma sublista: o rótulo só não é argumento; a frase com o próprio argumento fica
            if ABRE.search(N):
                continue
            a = a[:-1].rstrip()
        if not 22 <= len(a) <= 420 or OPERACAO.search(N) or SOLTA.search(N) or N in vistos:
            continue
        vistos.add(N)
        bons.append(a[0].upper() + a[1:])
    return forte, bons


def _ler_argumentos(ref):
    from assistente.models import ItemConteudo
    itens = ItemConteudo.objects.filter(vigente=True, restrito=False, substituido=False, secao__in=SECOES, robo__fonte='CONTEUDOS_VIVO') \
        .order_by('-publicado_em', '-pk').values('id', 'titulo', 'resumo', 'conteudo', 'publicado_em', 'vigencia_fim')
    na_oferta = {p: {o['id'] for o in lista} for p, lista in por_pilar(ref).items()}
    saida, vistos = {p: [] for p in PILAR}, set()
    for i in itens:
        titulo = CANAL.sub('', i['titulo']).strip()
        T = norm(titulo)
        # O argumento não vence como a oferta: vale enquanto a matéria está no ar. Só sai a que diz até quando valia.
        ate = i['vigencia_fim'] or _ate(titulo, i['publicado_em'], ref)
        if T in vistos or FORA.search(T) or (ate and ate < ref):
            continue
        do_titulo = [p for p, regra in PILAR.items() if re.search(regra, T)]
        if not do_titulo:
            continue
        forte, achados = trechos(i['conteudo'])
        if not achados:
            continue
        vistos.add(T)
        for p in do_titulo:
            saida[p].append({'id': i['id'], 'titulo': titulo, 'trechos': achados[:TRECHOS],
                             'ordem': (not forte, i['id'] not in na_oferta[p])})
    return {p: sorted(x, key=lambda a: a['ordem'])[:MATERIAS] for p, x in saida.items()}


def argumentos(ref):
    """{pilar: [{id, titulo, trechos}]}: o que a própria Vivo publicou para usar na venda. Pilar sem matéria fica vazio."""
    return cache.get_or_set(_chave(ref, ARGUMENTOS), lambda: _ler_argumentos(ref), 900)
