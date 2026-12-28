"""O que o consultor vê a mais na abertura de /vendas/ (28/12/2026).

Pedido: "(para consultores) Somente ajustar a visão com o mesmo layout: trazer posição do BSC, ranking do dia em receita
de serviços e produtos, projeção de comissionamento". As contas já existiam: a posição é a dos Indicadores de desempenho,
a receita é a do Painel Diário e a comissão é a do Simulador, só a da própria pessoa e nunca o fator.
"""
import logging
from collections import defaultdict

from . import indicadores as ind
from .indicadores import PRODUTOS, SERVICOS, Recorte
from .painel_ui import brl, num

logger = logging.getLogger(__name__)

PRIMEIROS = 5
RANKINGS = [('servicos', 'Serviços', SERVICOS), ('produtos', 'Produtos', PRODUTOS)]


def _bsc(user, hoje):
    from .desempenho_indicadores import _posicoes, posicao
    from .painel import Ctx
    rk = _posicoes(Ctx(hoje, Recorte(cn=user.pk), hoje=hoje), 'cn')
    pos, pos_loja, de_loja = posicao(rk, user.pk)
    if not pos:
        return {'pos': 0}
    _chave, _loja, pont, na_meta, _eleg, de = next(r for r in rk if r[0] == user.pk)
    acima = min((round(r[2], 1) for r in rk if round(r[2], 1) > round(pont, 1)), default=None)
    return {'pos': pos, 'de': len(rk), 'pos_loja': pos_loja, 'de_loja': de_loja, 'pont': num(pont, 1) + '%',
            'larg': round(min(100, max(0, pont)), 1), 'na_meta': na_meta, 'pilares': de,
            'subir': num(acima - round(pont, 1), 1) + '%' if acima is not None else ''}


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


def _projecao(user):
    from simulator.tabela import get_tabela_dataset
    from .projecao_comissao import CALCULANDO
    ds = get_tabela_dataset()
    if ds['status'] != 'ready':
        return {'aviso': CALCULANDO}
    # Só a linha da própria pessoa, que ela já vê em /simulator/: não depende da liberação do comissionamento.
    linha = next((x for x in ds['rows'] if x['id'] == user.pk and x['has_data']), None)
    if linha is None:
        return {'aviso': 'O Simulador ainda não tem a sua comissão deste mês.'}
    garantido, projecao = float(linha['realizado'] or 0), float(linha['projecao'] or 0)
    falta = projecao - garantido
    return {'projecao': brl(projecao), 'garantido': brl(garantido), 'falta': brl(abs(falta)), 'cai': falta < -.005,
            'larg': round(min(1, max(0, garantido / projecao)) * 100, 1) if projecao > 0 else 0}


def inicio(user, hoje):
    """Os três quadros, ou ``None`` para quem não é consultor. Um quadro que falha some sozinho; a tela abre."""
    from .meu_resultado import CN, escopo
    try:
        if escopo(user)[0] != CN:
            return None
    except Exception:  # noqa: BLE001 — é um extra; lançar e ver venda não pode parar por ele
        logger.exception('Papel em /vendas/ não saiu para o usuário %s', user.pk)
        return None
    saida = {}
    for nome, fazer in (('bsc', lambda: _bsc(user, hoje)), ('ranking', lambda: _ranking(user, hoje)), ('projecao', lambda: _projecao(user))):
        try:
            saida[nome] = fazer()
        except Exception:  # noqa: BLE001 — idem
            logger.exception('Quadro %s de /vendas/ não montou para o usuário %s', nome, user.pk)
            saida[nome] = None
    return saida
