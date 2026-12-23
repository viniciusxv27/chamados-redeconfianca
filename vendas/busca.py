"""Busca de produtos da tabela de preços (tela de venda e tabela de preços).

O `icontains` do nome achava só o texto exato, na ordem: "galaxy a15 128" não
achava "SAMSUNG GALAXY A15 128GB", "eletronico" não achava "Eletrônico" e uma
busca por "iphone 16" trazia as 30 capas antes do aparelho.

Aqui cada palavra digitada precisa aparecer (em qualquer ordem, sem acento,
maiúscula ou minúscula) no nome, na marca, na categoria ou no SKU (qualquer um
dos SKUs do produto, que costuma ter um por cor). O SKU exato vem primeiro. A ordem dá
preferência a quem começa pelo que foi digitado, aos aparelhos e conectados e
aos produtos em linha — e empurra capa/película para baixo, a menos que a
pessoa tenha pedido por elas.

A tabela tem ~2 mil itens: o índice fica na memória do processo e é refeito
quando a tabela muda (importação ou edição).
"""
import re
import unicodedata

from django.core.cache import caches
from django.db.models import Count, Max, Q

from .models import ItemPreco

ACESSORIOS = {'capa', 'capinha', 'case', 'pelicula', 'cabo', 'carregador', 'fone', 'suporte', 'adaptador', 'kit'}


def normalizar(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', texto).split())


def palavras(texto):
    """'Galaxy A15 128GB' → ['galaxy', 'a15', '128gb']; e '128 gb' casa com '128gb'."""
    return normalizar(texto).split()


def assinatura():
    """Muda quando a tabela muda. Conta os ativos à parte: a importação inativa em lote, sem mexer no updated_at."""
    agregado = ItemPreco.objects.aggregate(n=Count('id'), ativos=Count('id', filter=Q(ativo=True)), ultimo=Max('id'),
                                           mudou=Max('updated_at'))
    return f"{agregado['n']}-{agregado['ativos']}-{agregado['ultimo']}-{agregado['mudou']}"


def _so_letras_e_numeros(texto):
    return normalizar(texto).replace(' ', '')


def _codigos(item, extra):
    """SKUs e IDs do produto, para a busca: cada produto pode ter um SKU por cor."""
    variantes = [v for v in (extra.get('skus') or []) if isinstance(v, dict)]
    brutos = [item.cod_sap, item.cod_sistema, extra.get('ID DPGC', '')]
    brutos += [v.get('sku', '') for v in variantes] + [v.get('dpgc', '') for v in variantes]
    return sorted({c for c in map(_so_letras_e_numeros, brutos) if c})


def _indice():
    memoria = caches['local']
    atual = assinatura()
    guardado = memoria.get('vendas_busca_indice')
    if guardado and guardado[0] == atual:
        return guardado[1]
    from . import slv
    linhas = []
    for item in ItemPreco.objects.filter(ativo=True).exclude(categoria='PLANOS'):
        extra = item.extra if isinstance(item.extra, dict) else {}
        nome = normalizar(item.nome)
        resto = normalizar(' '.join(str(x) for x in (
            extra.get('MARCA', ''), extra.get('FABRICANTE', ''), extra.get('CATEGORIA', ''), item.plano)))
        linhas.append({
            'id': item.id, 'nome': nome, 'texto': f'{nome} {resto}', 'compacto': (nome + resto).replace(' ', ''),
            'codigos': _codigos(item, extra),
            'categoria_slv': slv.categoria_slv(item), 'categoria': item.categoria,
            'portfolio': str(extra.get('PORTFÓLIO', '')), 'tamanho': len(nome),
        })
    memoria.set('vendas_busca_indice', (atual, linhas), 600)
    return linhas


def _casa_codigo(palavra, linha):
    # Código é comparado à parte, com um mínimo de tamanho: senão "128" acharia todo
    # produto com 128 no meio do SKU, e a busca por "iphone 128" encheria de modelo errado.
    if len(palavra) < 4:
        return False
    return any(c.startswith(palavra) or (len(palavra) >= 6 and palavra in c) for c in linha['codigos'])


def _casa(palavra, linha):
    if palavra in linha['texto']:
        return True
    # "128 gb" digitado junto ("128gb") ou separado do nome
    if len(palavra) >= 3 and palavra in linha['compacto']:
        return True
    return _casa_codigo(palavra, linha)


def sku_digitado(consulta, skus):
    """A variante cujo SKU é exatamente o que foi digitado, ou None."""
    alvo = _so_letras_e_numeros(consulta)
    if not alvo:
        return None
    return next((v for v in skus if _so_letras_e_numeros(v.get('sku', '')) == alvo), None)


def buscar(consulta, limite=30, categoria=None):
    """Os ids dos produtos que casam com a busca, do melhor para o pior."""
    termos = palavras(consulta)
    if not termos:
        return []
    frase = ' '.join(termos)
    frase_compacta = frase.replace(' ', '')
    quer_acessorio = any(t in ACESSORIOS for t in termos)
    resultado = []
    for linha in _indice():
        if categoria and linha['categoria'] != categoria:
            continue
        if not all(_casa(t, linha) for t in termos):
            continue
        nota = 1000 if frase_compacta in linha['codigos'] else 0   # o SKU exato vem primeiro
        if linha['nome'].startswith(frase):
            nota += 100
        elif frase in linha['nome']:
            nota += 60
        inicios = sum(1 for t in termos if re.search(r'(^| )' + re.escape(t), linha['nome']))
        nota += 10 * inicios
        if linha['categoria_slv'] == 'aparelho':
            nota += 30
        elif linha['categoria'] == 'ELETRÔNICOS_LP_Conectados':
            nota += 20
        if linha['portfolio'] == 'In':
            nota += 8
        elif linha['portfolio'] in ('Out', 'EOL'):
            nota -= 8
        if not quer_acessorio and linha['categoria_slv'] == 'essencial':
            nota -= 45
        nota -= linha['tamanho'] / 40          # nome mais curto (o próprio produto) antes das variações
        resultado.append((nota, linha['nome'], linha['id']))
    resultado.sort(key=lambda r: (-r[0], r[1]))
    return [r[2] for r in resultado[:limite]]
