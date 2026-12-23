"""O catálogo da tabela de preços (/vendas/precos/ e o app): filtra e ordena sem carregar os produtos inteiros.

23/12/2026: cada produto traz a matriz de preço inteira (grupo × condição) e a tela lia as 2.366 a cada abertura para
mostrar 48. O índice com o que filtra e ordena fica na memória do processo e se refaz quando a tabela muda.
"""
from collections import Counter
from decimal import Decimal

from django.core.cache import caches
from django.db.models import Case, IntegerField, When

from . import busca, slv
from .models import ItemPreco

CHAVE = 'vendas_catalogo_indice'
SEM_PRECO = Decimal('999999999')


def produtos():
    """O que aparece no catálogo: ativos, sem a aba PLANOS."""
    return ItemPreco.objects.filter(ativo=True).exclude(categoria='PLANOS')


def a_partir_de(item):
    """O menor preço base entre os grupos de plano; sem a tabela, o valor do produto."""
    extra = item.extra if isinstance(item.extra, dict) else {}
    tabela = extra.get('tabela') or {}
    grupos = [g for g in (extra.get('grupos') or tabela) if g in tabela]
    precos = [slv.dinheiro(tabela[g].get(slv.COND_BASE)) for g in grupos]
    return min((p for p in precos if p), default=item.valor)


def _indice():
    """[{id, nome, categoria, sub, marca, a_partir}] na ordem do catálogo: aparelhos, conectados e o resto, por nome."""
    memoria, assinatura = caches['local'], busca.assinatura()
    guardado = memoria.get(CHAVE)
    if guardado and guardado[0] == assinatura:
        return guardado[1]
    linhas = []
    for i in produtos().order_by(Case(When(categoria='SMARTPHONES', then=0), When(categoria='ELETRÔNICOS_LP_Conectados', then=1),
                                      default=2, output_field=IntegerField()), 'nome'):
        extra = i.extra if isinstance(i.extra, dict) else {}
        linhas.append({'id': i.pk, 'nome': i.nome.lower(), 'categoria': i.categoria, 'a_partir': a_partir_de(i),
                       'sub': str(extra.get('CATEGORIA') or '').strip(), 'marca': str(extra.get('MARCA') or '').strip()})
    memoria.set(CHAVE, (assinatura, linhas), 3600)
    return linhas


def escolher(categoria='', sub='', marca='', procura='', ordem=''):
    """(ids na ordem pedida, {subcategoria: quantos}, {marca: quantos}). As contagens são da aba, antes dos filtros."""
    linhas = [x for x in _indice() if not categoria or x['categoria'] == categoria]
    subs = Counter(x['sub'] for x in linhas if x['sub'])
    marcas = Counter(x['marca'] for x in linhas if x['marca'])
    if sub:
        linhas = [x for x in linhas if x['sub'].casefold() == sub.casefold()]
    if marca:
        linhas = [x for x in linhas if x['marca'].casefold() == marca.casefold()]
    if procura:
        por_id = {x['id']: x for x in linhas}
        linhas = [por_id[i] for i in busca.buscar(procura, limite=600, categoria=categoria or None) if i in por_id]
    if ordem == 'nome':
        linhas.sort(key=lambda x: x['nome'])
    elif ordem in ('menor', 'maior'):
        linhas.sort(key=lambda x: SEM_PRECO if x['a_partir'] is None else x['a_partir'], reverse=ordem == 'maior')
    return [x['id'] for x in linhas], subs, marcas


def carregar(ids):
    """Os produtos destes ids, na mesma ordem."""
    achados = produtos().in_bulk(list(ids))
    return [achados[i] for i in ids if i in achados]
