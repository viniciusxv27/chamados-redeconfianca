"""O ranking do dia do consultor na abertura de /vendas/ (28/12/2026): receita de serviços e de produtos na rede.

A receita é a do Painel Diário. A posição no BSC e a projeção de comissão, que nasceram aqui, estão em ``abertura``
desde 29/12/2026.
"""
from collections import defaultdict

from . import indicadores as ind
from .indicadores import PRODUTOS, SERVICOS, Recorte
from .painel_ui import brl

PRIMEIROS = 5
RANKINGS = [('servicos', 'Serviços', SERVICOS), ('produtos', 'Produtos', PRODUTOS)]


def _do_dia(hoje):
    """{'servicos'|'produtos': [(posição, vendedor, receita)]} da rede no dia, do maior para o menor. Empate divide a posição."""
    def fazer():
        soma = {chave: defaultdict(float) for chave, _r, _p in RANKINGS}
        for f in ind.fatos(hoje.replace(day=1), hoje):
            if f['dia'] == hoje and f['vend']:
                for chave, _rotulo, pilares in RANKINGS:
                    if f['pilar'] in pilares:
                        soma[chave][f['vend']] += float(f['valor'] or 0)
        saida = {}
        for chave, por_cn in soma.items():
            linhas, pos, antes = [], 0, None
            for i, (uid, v) in enumerate(sorted(((u, round(v, 2)) for u, v in por_cn.items() if v > 0), key=lambda x: (-x[1], x[0])), 1):
                pos, antes = (pos if v == antes else i), v
                linhas.append((pos, uid, v))
            saida[chave] = linhas
        return saida
    return ind._guardado(f'ranking_do_dia:{hoje}', fazer)


def _nome(nome):
    """"MARIA DOS SANTOS" → "Maria dos Santos"."""
    return ' '.join(p.lower() if p in ('DA', 'DAS', 'DE', 'DO', 'DOS', 'E') else p.capitalize() for p in nome.split())


def _ranking(user, hoje):
    """Posição, nome e loja de todos; o valor sai só na linha da própria pessoa: consultor não vê o número do colega."""
    from .painel import Ctx
    dia = _do_dia(hoje)
    info = Ctx(hoje, Recorte(), hoje=hoje).cn_info
    minha_loja = info.get(user.pk, {}).get('loja') or ind.loja_do_setor().get(user.sector_id, '')
    saida = []
    for chave, rotulo, _pilares in RANKINGS:
        todos = dia[chave]
        minha = next((x for x in todos if x[1] == user.pk), None)
        mostra = todos[:PRIMEIROS]
        if minha and minha not in mostra:
            mostra = mostra + [minha]
        da_loja = [x for x in todos if minha_loja and info.get(x[1], {}).get('loja') == minha_loja]
        saida.append({
            'chave': chave, 'rotulo': rotulo, 'total': len(todos), 'minha': minha[0] if minha else 0,
            'pos_loja': 1 + sum(1 for x in da_loja if x[2] > minha[2]) if minha and da_loja else 0, 'de_loja': len(da_loja),
            'linhas': [{'pos': p, 'id': uid, 'eu': uid == user.pk, 'nome': _nome(info.get(uid, {}).get('nome', '—')),
                        'loja': info.get(uid, {}).get('loja_nome', ''), 'valor': brl(v) if uid == user.pk else ''}
                       for p, uid, v in mostra]})
    return saida
