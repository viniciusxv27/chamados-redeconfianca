"""Alerta de estoque baixo de uniformes (02/12/2026).

Pedido: ao abrir /uniformes/, um popup com os uniformes "próximos de atingir
1/3 do estoque disponível", separando nível baixo e crítico.

A regra fica toda aqui:

* **Referência ("estoque cheio")** — o item não guarda um estoque cheio, então a
  referência é o **maior estoque na prateleira (novas + usadas) que o item já
  teve**, refeito a partir do livro de movimentos. É o estoque que a rede já
  achou certo ter daquela peça; cresce sozinho quando chega um lote maior.
* **Crítico** — quantidade atual ≤ 1/3 da referência, ou item ativo zerado
  (mesmo o que nunca teve peça: está cadastrado e não há nenhuma para entregar).
* **Baixo** — acima de 1/3, mas ≤ 1/2 da referência (a margem "perto de 1/3").
* A quantidade atual é o que está na prateleira: novas + usadas
  (`ItemUniforme.total_estoque`), a mesma conta do "estoque mínimo".
* Itens inativos ficam de fora.
"""
import re
from dataclasses import dataclass
from fractions import Fraction

from .models import ItemUniforme, MovimentoUniforme

CRITICO = 'CRITICO'
BAIXO = 'BAIXO'

FRACAO_CRITICO = Fraction(1, 3)
FRACAO_BAIXO = Fraction(1, 2)

MODELOS = ('CN', 'GER')
PUBLICOS = {'MASCULINO': 'Masculino', 'FEMININO': 'Feminino', 'UNISSEX': 'Unissex'}
ORDEM_TAMANHO = ['PP', 'P', 'M', 'G', 'GG', 'XG', 'EG', 'EG1', 'EGG', 'G1', 'G2', 'G3', 'G4', 'G5']


def nivel(atual, referencia):
    """CRITICO, BAIXO ou None para uma quantidade atual frente à referência."""
    atual = max(int(atual or 0), 0)
    if atual == 0:
        return CRITICO
    if not referencia or referencia <= 0:
        return None
    if atual <= referencia * FRACAO_CRITICO:
        return CRITICO
    if atual <= referencia * FRACAO_BAIXO:
        return BAIXO
    return None


def separar_descricao(descricao):
    """"CN Masculino" → ('CN', 'Masculino', ''). O que sobrar volta como resto."""
    modelo = publico = ''
    resto = []
    for parte in re.split(r'[\s\-·/]+', (descricao or '').strip()):
        if not parte:
            continue
        chave = parte.upper()
        if not modelo and chave in MODELOS:
            modelo = chave
        elif not publico and chave in PUBLICOS:
            publico = PUBLICOS[chave]
        else:
            resto.append(parte)
    return modelo, publico, ' '.join(resto)


def chave_tamanho(tamanho):
    t = (tamanho or '').strip().upper()
    if t.isdigit():
        return (1, int(t), t)
    if t in ORDEM_TAMANHO:
        return (0, ORDEM_TAMANHO.index(t), t)
    return (2, 0, t)


def picos_de_estoque(item_ids=None) -> dict:
    """{item_id: maior (novas + usadas) já alcançado}, refazendo o livro em ordem."""
    movimentos = MovimentoUniforme.objects.all()
    if item_ids is not None:
        movimentos = movimentos.filter(item_id__in=list(item_ids))
    saldos, picos = {}, {}
    for item_id, condicao, delta in movimentos.order_by('registrado_em', 'id').values_list(
            'item_id', 'condicao', 'delta').iterator():
        novo, usado = saldos.get(item_id, (0, 0))
        if condicao == MovimentoUniforme.USADO:
            usado += delta
        else:
            novo += delta
        saldos[item_id] = (novo, usado)
        if novo + usado > picos.get(item_id, 0):
            picos[item_id] = novo + usado
    return picos


@dataclass
class Alerta:
    item: ItemUniforme
    nivel: str
    referencia: int
    peca: str
    modelo: str
    publico: str
    tamanho: str
    complemento: str

    @property
    def atual(self):
        return self.item.total_estoque

    @property
    def critico(self):
        return self.nivel == CRITICO

    @property
    def limite_critico(self):
        """Até quantas peças é crítico (1/3 da referência, arredondado para baixo)."""
        return int(self.referencia * FRACAO_CRITICO)

    @property
    def percentual(self):
        return round(100 * self.atual / self.referencia) if self.referencia else 0

    @property
    def esgotado(self):
        return self.atual == 0


def alertas_de_estoque():
    """Itens ativos em nível crítico ou baixo, os críticos primeiro."""
    itens = list(ItemUniforme.objects.filter(ativo=True))
    picos = picos_de_estoque(i.id for i in itens)
    alertas = []
    for item in itens:
        referencia = max(picos.get(item.id, 0), item.total_estoque)
        n = nivel(item.total_estoque, referencia)
        if not n:
            continue
        modelo, publico, resto = separar_descricao(item.descricao)
        alertas.append(Alerta(item=item, nivel=n, referencia=referencia, peca=item.tipo,
                              modelo=modelo, publico=publico, tamanho=item.tamanho, complemento=resto))
    alertas.sort(key=lambda a: (a.nivel != CRITICO, a.peca, a.modelo, a.publico,
                                chave_tamanho(a.tamanho), a.complemento))
    return alertas


def resumo_de_alertas(alertas):
    criticos = sum(1 for a in alertas if a.critico)
    return {'total': len(alertas), 'criticos': criticos, 'baixos': len(alertas) - criticos,
            # Muda quando muda a lista: o popup fechado nesta aba volta se surgir alerta novo.
            'assinatura': '-'.join(f'{a.item.id}:{a.nivel}:{a.atual}' for a in alertas)}
