"""Quem já apareceu como fornecedor, para o campo "Fornecedor" buscar enquanto se digita.

Pedido (18/12/2026): "Quando for digitando 'Fornecedor', ele busca os que ja foram e mostra as opções, caso
selecionar, deve preencher o CNPJ".

Sai dos títulos a pagar e das despesas recorrentes que a pessoa pode ver (área e loja). O mesmo nome escrito de
outro jeito vira uma opção só; o mesmo nome com dois CNPJs (filiais) vira duas.
"""
import re
import unicodedata
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from suppliers.documento import formatar_documento

from .models import DespesaRecorrente
from .permissoes import exige, filtrar_por_loja, pode

LIMITE = 2000          # a tela recebe a lista uma vez e filtra ali mesmo


def normalizar(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto).strip().upper()


def _usados(user):
    """(nome, documento, vezes, último uso) de cada jeito que o fornecedor foi escrito."""
    from .views import _titulos_visiveis
    linhas = []
    if pode(user, 'pagar'):
        linhas += (_titulos_visiveis(user).filter(tipo='PAGAR').exclude(pessoa_nome='').order_by()
                   .values_list('pessoa_nome', 'pessoa_documento')
                   .annotate(n=Count('id', distinct=True), ultimo=Max('criado_em')))
    if pode(user, 'recorrentes'):
        linhas += (filtrar_por_loja(DespesaRecorrente.objects.exclude(fornecedor=''), user).order_by()
                   .values_list('fornecedor', 'fornecedor_documento')
                   .annotate(n=Count('id'), ultimo=Max('criado_em')))
    return linhas


def usados(user, busca=''):
    """Os fornecedores que a pessoa pode ver, do mais usado para o menos."""
    por_nome = defaultdict(lambda: defaultdict(lambda: {'n': 0, 'nomes': []}))
    for nome, doc, n, ultimo in _usados(user):
        chave = normalizar(nome)
        if not chave:
            continue
        item = por_nome[chave][doc or '']
        item['n'] += n
        item['nomes'].append((n, ultimo, re.sub(r'\s+', ' ', nome).strip()))
    saida = []
    for docs in por_nome.values():
        # Lançado às vezes sem CNPJ: se o nome só tem um, é dele.
        if '' in docs and len(docs) == 2:
            solto = docs.pop('')
            dono = next(iter(docs.values()))
            dono['n'] += solto['n']
        elif '' in docs and len(docs) > 2:
            docs.pop('')
        for doc, item in docs.items():
            nome = max(item['nomes'])[2]
            saida.append({'nome': nome, 'documento': doc, 'documento_formatado': formatar_documento(doc),
                          'vezes': item['n']})
    termos = normalizar(busca).split()
    if termos:
        def casa(f):
            nome, doc = normalizar(f['nome']), f['documento']
            return all(x in nome or (doc and re.sub(r'\D', '', x) and not re.search('[A-Z]', x)
                                     and re.sub(r'\D', '', x) in doc) for x in termos)
        saida = [f for f in saida if casa(f)]
    saida.sort(key=lambda f: (-f['vezes'], normalizar(f['nome']), f['documento']))
    return saida[:LIMITE]


@login_required
@exige('pagar.ver', 'recorrentes.ver')
@require_GET
def fornecedores(request):
    resposta = JsonResponse({'ok': True, 'fornecedores': usados(request.user, request.GET.get('q', ''))})
    resposta['Cache-Control'] = 'private, no-store'
    return resposta
