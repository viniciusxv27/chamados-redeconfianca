"""As ofertas da Vivo por pilar, para o resumo estratégico da Matinal (23/12/2026).

A fonte são as matérias do Conteúdos Vivo que o robô já lê (``assistente.ItemConteudo``): só as vigentes e abertas a todos.
Matéria que fala de remuneração é do SUPERADMIN e nunca entra. O pilar sai do título; o prazo, do título ou do resumo.
Nada é inventado: pilar sem matéria vigente fica sem oferta.
"""
import re
from datetime import date, timedelta

from django.core.cache import cache

from .indicadores import norm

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


def _chave(ref):
    return f'vendas:ofertas:1:{ref.isoformat()}'


def esquecer():
    """Uma matéria mudou de visibilidade: as ofertas guardadas de ontem, hoje e amanhã são relidas."""
    hoje = date.today()
    cache.delete_many([_chave(hoje + timedelta(days=n)) for n in (-1, 0, 1)])


def por_pilar(ref):
    """{pilar: [{id, titulo, resumo, ate}]} vigentes no dia ``ref``."""
    return cache.get_or_set(_chave(ref), lambda: _ler(ref), 900)
