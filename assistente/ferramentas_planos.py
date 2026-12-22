"""Preço dos planos Vivo, seguros e SVAs para a Conf.IA (22/12/2026: "ler as informações de preço dos planos de forma
separada do sistema de vendas ... 'Quanto custa a móvel do vivo total ultra?'").

A fonte é a Parametrização mantida pela gestão (vendas.Plano e vendas.ServicoAdicional), mas a consulta é à parte: não
passa pelo módulo de Vendas nem pelo acesso a ele, então qualquer colaborador recebe o preço. O Vivo Total está
cadastrado em duas linhas com o mesmo nome, uma no Pós (a parte móvel) e outra na Fibra: aqui viram um plano só, com o
preço de cada parte e o total. Plano fora do portfólio e plano desativado não entram.
"""
import json
import re
from decimal import Decimal

from .comum import _normal, _obj, _txt

MOVEL, FIBRA, EMPRESAS = 'movel', 'fibra', 'empresas'
PARTE = {'POS': MOVEL, 'CONTROLE': MOVEL, 'PRE': MOVEL, 'FIBRA': FIBRA, 'EMPRESAS': EMPRESAS}
MAX_RESULTADOS = 15
# Palavras da pergunta que não ajudam a achar o plano pelo nome.
_VAZIAS = {'quanto', 'custa', 'custam', 'qual', 'quais', 'preco', 'precos', 'valor', 'valores', 'plano', 'planos', 'o', 'a',
           'os', 'as', 'do', 'da', 'dos', 'das', 'de', 'e', 'no', 'na', 'em', 'um', 'uma', 'por', 'mes', 'mensal', 'mensais',
           'parte', 'ta', 'esta', 'sai', 'fica', 'cliente', 'com', 'para', 'pra', 'so', 'somente', 'apenas', 'movel', 'reais'}
_IGUAIS = {'mb': 'mega', 'megas': 'mega', 'giga': 'gb', 'gigas': 'gb', 'vt': 'total', 'fam': 'familia', 'seguros': 'seguro',
           'svas': 'sva', 'ultimate': 'ultra', 'internet': 'fibra'}


def _moeda(valor):
    return 'R$ ' + f'{Decimal(valor):,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _palavras(texto):
    """'700MEGA' e '700 mega' iguais; acento e maiúscula não contam."""
    texto = re.sub(r'(\d)([a-z])', r'\1 \2', _normal(texto))
    return [_IGUAIS.get(p, p) for p in re.findall(r'[a-z0-9+]+', texto)]


def planos():
    """Os planos ativos, com o Vivo Total juntado: [{nome, partes: {parte: valor}, segmentos}]."""
    from vendas.models import Plano
    juntos = {}
    for p in Plano.objects.filter(ativo=True).order_by('segmentacao', 'valor', 'nome'):
        chave = (_normal(p.nome), p.segmentacao == 'EMPRESAS')
        g = juntos.setdefault(chave, {'nome': p.nome, 'partes': {}, 'segmentos': []})
        g['partes'][PARTE.get(p.segmentacao, MOVEL)] = p.valor
        if p.get_segmentacao_display() not in g['segmentos']:
            g['segmentos'].append(p.get_segmentacao_display())
    return list(juntos.values())


def _para_o_claude(g):
    partes, saida = g['partes'], {'plano': g['nome'], 'segmento': ' + '.join(g['segmentos'])}
    if MOVEL in partes and FIBRA in partes:
        saida.update(preco_movel=_moeda(partes[MOVEL]), preco_fibra=_moeda(partes[FIBRA]),
                     preco_total=_moeda(partes[MOVEL] + partes[FIBRA]))
    elif MOVEL in partes:
        saida['preco_movel'] = _moeda(partes[MOVEL])
    elif FIBRA in partes:
        # A segmentação "Fibra e TV" traz também a TV e o fixo: o nome diz o que é.
        saida['preco'] = _moeda(partes[FIBRA])
    else:
        saida['preco'] = _moeda(partes[EMPRESAS])
    return saida


def _adicionais():
    from vendas.models import ServicoAdicional
    vistos, saida = set(), []
    for s in ServicoAdicional.objects.filter(ativo=True).order_by('tipo', 'nome', 'valor'):
        if (_normal(s.nome), s.valor) not in vistos:
            vistos.add((_normal(s.nome), s.valor))
            saida.append({'nome': s.nome, 'tipo': s.get_tipo_display(), 'preco': _moeda(s.valor)})
    return saida


def _achar(itens, texto_de, procuradas):
    """Todas as palavras no nome; se nada tiver todas, os que têm mais delas (como parecidos)."""
    com_nota = [(sum(p in set(_palavras(texto_de(i))) for p in procuradas), i) for i in itens]
    exatos = [i for n, i in com_nota if n == len(procuradas)]
    if exatos:
        return exatos, []
    melhor = max((n for n, _ in com_nota), default=0)
    return [], [i for n, i in com_nota if n and n == melhor]


def consultar(user, args):
    busca = str((args or {}).get('busca') or '').strip()
    procuradas = [p for p in dict.fromkeys(_palavras(busca)) if p not in _VAZIAS]
    todos, adicionais = planos(), _adicionais()
    pede_empresas = 'empresas' in procuradas or 'empresa' in procuradas
    if pede_empresas:
        procuradas = [p for p in procuradas if p not in ('empresa', 'empresas')]
    grupo = [g for g in todos if (EMPRESAS in g['partes']) == pede_empresas]
    nota = 'Valores mensais da tabela de planos da Rede, em vigor hoje.'
    if not procuradas:
        return json.dumps({'planos': [_para_o_claude(g) for g in grupo], 'seguros_e_svas': adicionais, 'observacao': nota},
                          ensure_ascii=False)
    texto_plano = lambda g: f"{g['nome']} {' '.join(g['segmentos'])}"  # noqa: E731
    texto_adicional = lambda s: f"{s['nome']} {s['tipo']}"             # noqa: E731
    achados, parecidos = _achar(grupo, texto_plano, procuradas)
    if not achados and not pede_empresas:       # "smart 6gb": só existe em empresas, e a pessoa não disse
        achados = _achar([g for g in todos if EMPRESAS in g['partes']], texto_plano, procuradas)[0]
    extras, extras_parecidos = _achar(adicionais, texto_adicional, procuradas)
    saida = {'planos': [_para_o_claude(g) for g in achados[:MAX_RESULTADOS]], 'seguros_e_svas': extras[:MAX_RESULTADOS],
             'observacao': nota}
    if len(achados) > MAX_RESULTADOS:
        saida['mais'] = f'Há mais {len(achados) - MAX_RESULTADOS} plano(s): procure com o nome mais completo.'
    if not achados and not extras:
        saida['nao_encontrado'] = f'Nenhum plano, seguro ou SVA com "{busca}". Parecidos:'
        saida['parecidos'] = [_para_o_claude(g) for g in parecidos[:MAX_RESULTADOS]] + extras_parecidos[:5]
    return json.dumps(saida, ensure_ascii=False)


TOOLS = {
    'planos_precos': {
        'fn': consultar,
        'description': (
            'Preço mensal dos planos Vivo vendidos hoje (Vivo Total com a parte MÓVEL e a parte FIBRA separadas e o total, '
            'Pós, Família, Controle, Pré, Fibra avulsa, TV, fixo e Vivo Empresas), dos seguros e dos SVAs (Netflix, Vale '
            'Saúde, McAfee...). Use em qualquer "quanto custa", "qual o valor" ou "preço" de plano, seguro ou SVA. Aberta '
            'a todos: não depende do acesso ao módulo de Vendas. Passe em busca só o nome ("vivo total ultra", "fibra '
            '600", "controle netflix"); para plano de empresa, inclua "empresas"; vazio traz a lista inteira. Preço de '
            'aparelho não é aqui.'),
        'input_schema': _obj([], busca=_txt('Nome do plano, seguro ou SVA. Ex.: vivo total ultra.')),
    },
}
