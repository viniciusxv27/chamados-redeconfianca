"""Ordena o que responde melhor a uma pergunta no conhecimento da Rede (fichas e acervo).

Até 18/12/2026 cada palavra igual valia o mesmo ponto: "regras de baixa prematura" trazia páginas com "regras" e
deixava de fora a página da baixa prematura, e o assistente respondia no genérico. Agora:

* palavra rara vale mais que palavra comum (BM25), no título vale mais que no meio do texto;
* a sigla e o nome por extenso são a mesma coisa (MD = mesmo documento, TFP = três faturas pagas, BL = banda larga);
* duas palavras seguidas da pergunta que aparecem seguidas no texto pesam ("baixa prematura", "linha dependente");
* quem cobre a pergunta inteira passa na frente de quem repete uma palavra só.
"""
import math
import re
from array import array
from collections import Counter, defaultdict

import numpy as np

from .colaborador import _parecido, _singular, normalizar, termos_da_pergunta

K1, B = 1.4, 0.6
PESO_TITULO = 2.5          # cada palavra do título conta como se aparecesse mais 2,5 vezes
PESO_PAR = 1.3             # duas palavras seguidas da pergunta, seguidas no texto
PESO_PARECIDA = 0.6        # "remunera" para "remuneração"

# Jeitos de dizer a mesma coisa. O primeiro de cada grupo não é especial: qualquer um puxa os outros.
# (peso, termos): 1 = é a mesma coisa; menor = costuma responder, mas vem depois de quem diz a palavra.
SINONIMOS = [
    (1.0, ('md', 'mesmo documento')),
    (1.0, ('mn', 'mesmo numero')),
    (1.0, ('tfp', 'tres faturas pagas')),
    (1.0, ('mq', 'multiplicador qualidade')),
    (1.0, ('bl', 'banda larga')),
    (1.0, ('tv', 'iptv')),
    (1.0, ('sva', 'servico digital')),
    (1.0, ('os', 'ordem servico')),
    (1.0, ('ncc', 'nova condicao comercial')),
    (1.0, ('vv', 'vivo v')),
    (1.0, ('vt', 'vivo total')),
    (0.9, ('fator', 'multiplicador')),
    (0.9, ('remunerar', 'remunerado', 'remuneracao', 'comissao', 'comissionamento', 'comissionado')),
    (0.9, ('reemissao', 'reemitir', 'reemitido')),
    (0.9, ('cancelamento', 'cancelar', 'cancelado')),
    (0.9, ('reabilitacao', 'reabilitar', 'reativacao', 'reativar')),
    (0.9, ('titularidade', 'troca titularidade', 'transferencia titularidade')),
    (0.8, ('upgrade', 'up', 'subir plano')),
    (0.8, ('downgrade', 'down', 'reducao plano', 'baixar plano')),
    (0.8, ('fixa', 'fibra', 'banda larga', 'internet')),
    (0.8, ('realta', 'segunda fibra', 'segunda banda', 'mesmo endereco')),
    (0.8, ('dependente', 'familia', 'adicional')),
    (0.8, ('endereco', 'mudanca endereco')),
    (0.8, ('duplicidade', 'duplicada', 'duplicado')),
    (0.8, ('oferta', 'trocar oferta', 'amend')),
    (0.7, ('baixa', 'cancelamento', 'churn')),
    (0.7, ('baixa prematura', 'early churn')),
    (0.7, ('seguro', 'roubo', 'furto', 'franquia')),
    (0.7, ('prazo', 'carencia', 'dias')),
    (0.7, ('migracao', 'migrar', 'jogar', 'passar')),
    (0.8, ('mudanca', 'mudar', 'mudou', 'mudando')),
    (0.6, ('movel', 'pos', 'controle')),
    (0.6, ('pos', 'pos pago', 'pos puro')),
    (0.6, ('estorno', 'estornado', 'deducao', 'penalidade')),
    (0.5, ('celular', 'linha', 'movel')),
]


# Dizem pouco sobre o assunto: contam, mas não decidem.
GENERICAS = {'tempo', 'esperar', 'regra', 'cliente', 'vivo', 'loja', 'rede', 'confianca', 'valor', 'exemplo', 'fica',
             'certo', 'hoje', 'identificar', 'funciona', 'fazer', 'caso', 'venda', 'vender', 'acontece', 'existe',
             'quanto', 'quanta', 'quantos', 'somente', 'apenas', 'tipo', 'novo', 'nova', 'usar', 'plano'}


def tokens(texto):
    return [_singular(t) for t in re.findall(r'[a-z0-9]+', normalizar(texto))]


_LIGACAO = {'de', 'da', 'do', 'dos', 'das', 'a', 'o', 'e', 'em', 'no', 'na', 'com', 'para', 'por'}


def _pares(lista):
    """Pares de palavras seguidas, sem contar as de ligação ("multiplicador de qualidade" = "multiplicador qualidade").
    Três seguidas só entram quando são uma expressão conhecida ("três faturas pagas")."""
    uteis = [t for t in lista if t not in _LIGACAO]
    pares = [f'{a} {b}' for a, b in zip(uteis, uteis[1:])]
    trios = (f'{a} {b} {c}' for a, b, c in zip(uteis, uteis[1:], uteis[2:]))
    return uteis, pares + [t for t in trios if t in _GRUPOS]


def _chave(frase):
    return ' '.join(t for t in tokens(frase) if t not in _LIGACAO)


_GRUPOS = defaultdict(list)
for _peso, _termos in SINONIMOS:
    _chaves = [_chave(t) for t in _termos]
    for _c in _chaves:
        _GRUPOS[_c].append((_peso, [x for x in _chaves if x != _c]))


class Conceito:
    """Uma ideia da pergunta e tudo o que serve para achá-la no texto: {termo: peso}."""

    def __init__(self, termo, fator=1.0):
        self.termo, self.fator, self.formas = termo, fator, {termo: 1.0}
        for peso, outros in _GRUPOS.get(termo, ()):
            for o in outros:
                self.formas[o] = max(self.formas.get(o, 0), peso)


def conceitos_da_pergunta(pergunta):
    """Siglas e expressões conhecidas viram um conceito só; o resto, uma palavra por conceito."""
    termos = termos_da_pergunta(pergunta)
    brutos, pares = _pares(tokens(pergunta))
    conhecidos = [p for p in dict.fromkeys(pares) if p in _GRUPOS]
    usados = {t for p in conhecidos for t in p.split()}
    conceitos = [Conceito(p, 1.2) for p in conhecidos]
    conceitos += [Conceito(t, 0.5 if t in usados else 0.35 if t in GENERICAS else 1.0) for t in termos]
    uteis = set(termos)
    soltos = [p for p in dict.fromkeys(pares) if p not in _GRUPOS and all(t in uteis for t in p.split())]
    return conceitos, soltos


class Indice:
    """Textos prontos para a busca. Cada item: (objeto, título, texto, peso do documento).

    As contagens ficam em três colunas de números (palavra ou par, documento, quantas vezes), ordenadas pela palavra: com
    um dicionário por trecho, cada processo do portal gastava cinco vezes mais memória (23/12/2026).
    """

    def __init__(self, itens):
        self.docs, self.vocab, self._parecidas = [], set(), {}
        chaves, onde, vezes = array('q'), array('I'), array('f')
        for n, (obj, titulo, texto, peso) in enumerate(itens):
            tit, tit_pares = _pares(tokens(titulo))
            corpo, corpo_pares = _pares(tokens(texto))
            freq = Counter(corpo)
            self.vocab.update(freq, tit)
            freq.update(corpo_pares)
            for t in set(tit) | set(tit_pares):
                freq[t] += PESO_TITULO
            chaves.extend(map(hash, freq))
            onde.extend([n] * len(freq))
            vezes.extend(freq.values())
            self.docs.append((obj, len(corpo) + len(tit), peso))
        self.media = (sum(d[1] for d in self.docs) / len(self.docs)) if self.docs else 1
        chaves = np.frombuffer(chaves, dtype=np.int64) if chaves else np.empty(0, np.int64)
        ordem = np.argsort(chaves, kind='stable')
        self._chaves = chaves[ordem]
        self._onde = (np.frombuffer(onde, dtype=np.uint32) if onde else np.empty(0, np.uint32))[ordem]
        self._vezes = (np.frombuffer(vezes, dtype=np.float32) if vezes else np.empty(0, np.float32))[ordem]

    def _faixa(self, termo):
        chave = hash(termo)
        return int(np.searchsorted(self._chaves, chave, 'left')), int(np.searchsorted(self._chaves, chave, 'right'))

    def _onde_aparece(self, termo):
        """[(documento, quantas vezes)]"""
        a, b = self._faixa(termo)
        return zip(self._onde[a:b].tolist(), self._vezes[a:b].tolist())

    def _idf(self, termo):
        a, b = self._faixa(termo)
        n, df = len(self.docs), b - a
        return math.log(1 + (n - df + 0.5) / (df + 0.5)) if df else 0.0

    def _existe(self, termo):
        a, b = self._faixa(termo)
        return b > a

    def formas(self, conceito):
        """As formas do conceito que existem nos textos, incluindo as parecidas (mesma raiz)."""
        if conceito.termo not in self._parecidas:
            formas = {f: p for f, p in conceito.formas.items() if self._existe(f)}
            for f, p in list(conceito.formas.items()):
                if ' ' in f or p < 0.9:
                    continue
                for outra in self.vocab:
                    if outra not in formas and _parecido(f, (outra,)):
                        formas[outra] = p * PESO_PARECIDA
            self._parecidas[conceito.termo] = formas
        return self._parecidas[conceito.termo]

    def buscar(self, pergunta, limite=10, corte=0.35, aceita=None):
        """[(pontos, objeto)] do melhor para o pior. Nada que case: lista vazia."""
        conceitos, pares = conceitos_da_pergunta(pergunta)
        preparados = []
        for c in conceitos:
            formas = self.formas(c)
            if formas:
                # Quão rara é a ideia: pela forma que a pessoa escreveu; sem ela nos textos, pela melhor das outras.
                idf = self._idf(c.termo) or max(self._idf(f) * p for f, p in formas.items())
                preparados.append((idf * c.fator, formas))
        total = sum(i for i, _f in preparados)
        if not total:
            return []
        soma, aceito = {}, {}                          # documento: [pontos, quanto da pergunta ele cobre]
        for idf, formas in preparados:
            tem = {}                                   # documento: [vezes, peso da melhor forma]
            for f, p in formas.items():
                for d, vezes in self._onde_aparece(f):
                    if d in tem:
                        tem[d][0] += vezes * p
                        tem[d][1] = max(tem[d][1], p)
                    else:
                        tem[d] = [vezes * p, p]
            for d, (tf, melhor) in tem.items():
                if aceita and d not in aceito:
                    aceito[d] = aceita(self.docs[d][0])
                if aceita and not aceito[d]:
                    continue
                s = soma.setdefault(d, [0.0, 0.0])
                s[0] += idf * melhor * tf * (K1 + 1) / (tf + K1 * (1 - B + B * self.docs[d][1] / self.media))
                s[1] += idf * melhor
        for par in pares:
            idf = self._idf(par)
            for d, vezes in self._onde_aparece(par):
                if d in soma:
                    soma[d][0] += PESO_PAR * idf * min(vezes, 3) / 2
        achados = [(pontos * (0.35 + 0.65 * coberto / total) * self.docs[d][2], self.docs[d][0])
                   for d, (pontos, coberto) in sorted(soma.items())]
        achados.sort(key=lambda a: -a[0])
        if not achados:
            return []
        minimo = achados[0][0] * corte
        return [a for a in achados if a[0] >= minimo][:limite]


def no_maximo_por_grupo(achados, grupo, maximo, limite):
    """Um documento comprido não ocupa a resposta toda: até ``maximo`` de cada um."""
    contagem, saida = Counter(), []
    for pontos, obj in achados:
        g = grupo(obj)
        if contagem[g] < maximo:
            contagem[g] += 1
            saida.append(obj)
            if len(saida) >= limite:
                break
    return saida
