"""A projeção de comissão de um pilar, do botão "Ver Projeção" de /vendas/resultado/ (28/12/2026).

Pedido: "Ao lado de "Ver detalhes", deve ter um botão "Ver Projeção", que deve ser para ver a projeção de comissão
daquele pilar para aquele vendedor".

O valor é o do Simulador (``simulator.tabela``, calculado em segundo plano uma vez por dia), que só existe no mês
corrente. Cada um vê aqui exatamente quem já vê na tabela do Simulador: superadmin todos, coordenador e gerente as lojas
deles, vendedor só a dele. Sai R$ e % da meta; o fator da comissão nunca.
"""
from .indicadores import ROTULO, cor
from .painel_ui import brl, pct

# Só o Smartphone muda de nome entre os dois módulos. O consultor junta A + B na mesma linha; os outros papéis podem não.
CHAVE_NO_SIMULADOR = {'smartphone': 'smartphones'}
CALCULANDO = 'A comissão está sendo calculada; aparece aqui em um ou dois minutos.'


def linhas_visiveis(quem, com_pilares=False):
    """As linhas do Simulador que ``quem`` pode ver; ``None`` enquanto o cálculo do dia não fica pronto."""
    from simulator.tabela import get_tabela_dataset, tem_pilares
    from users.commission_projection_views import _scope_rows
    from users.commission_views import get_user_role, pode_ver_comissionamento
    ds = get_tabela_dataset()
    if ds['status'] != 'ready' or (com_pilares and not tem_pilares(ds)):
        return None
    libera = pode_ver_comissionamento(quem)   # sem isso, só a própria, que a pessoa já vê em /simulator/
    linhas = _scope_rows(quem, get_user_role(quem), ds['rows'])[0] if libera else ds['rows']
    return [r for r in linhas if r['has_data'] and (libera or r['id'] == quem.pk)]


def mes_tem_projecao(ref):
    from .painel import _mes_do_simulador
    return ref.replace(day=1) == _mes_do_simulador()


def do_pilar(linha, pilar):
    """{garantido, projecao, ating} do pilar na linha do Simulador, ou ``None`` se ele não conta para a pessoa."""
    chave = CHAVE_NO_SIMULADOR.get(pilar, pilar)
    partes = [v for k, v in (linha.get('pilares') or {}).items() if k in (chave, f'{chave}_a', f'{chave}_b')]
    if not partes:
        return None
    meta = max(p['meta'] for p in partes)   # A e B dividem a mesma meta
    return {'garantido': sum(p['realizado'] for p in partes), 'projecao': sum(p['projecao'] for p in partes),
            'ating': sum(p['fechamento'] for p in partes) / meta if meta else None}


def _valores(v):
    falta = v['projecao'] - v['garantido']
    return {'garantido': brl(v['garantido']), 'projecao': brl(v['projecao']), 'falta': brl(abs(falta)), 'cai': falta < -.005,
            'ating': pct(v['ating']) if v['ating'] is not None else '-', 'cor': cor(v['ating']),
            'larg': round(min(1, v['garantido'] / v['projecao']) * 100, 1) if v['projecao'] > 0 else (100 if v['garantido'] else 0)}


def _da_pessoa(linha, pilar, pilares):
    """A janela de um vendedor: o pilar em destaque, os outros para comparar, os bônus e o total."""
    v = do_pilar(linha, pilar)
    todos = [(p, do_pilar(linha, p)) for p in pilares]
    maior = max([x['projecao'] for _p, x in todos if x] + [0]) or 1
    total = linha.get('projecao') or 0
    return {
        'nome': linha['name'], 'v': _valores(v) if v else None,
        'peso': pct(v['projecao'] / total) if v and total > 0 else '',
        'pilares': [{'p': p, 'rot': ROTULO[p], 'ativo': p == pilar, 'proj': brl(x['projecao']), 'gar': brl(x['garantido']),
                     'parte': pct(x['projecao'] / total) if total > 0 and x['projecao'] > 0 else '',
                     'larg': round(max(0, x['projecao']) / maior * 100, 1),
                     'larg_g': round(max(0, min(x['garantido'], x['projecao'])) / maior * 100, 1)} for p, x in todos if x],
        'extras': [{'rot': e['label'], 'gar': brl(e['realizado']), 'proj': brl(e['projecao'])} for e in linha.get('extras') or []],
        'total': {'gar': brl(linha.get('realizado')), 'proj': brl(total)},
    }


def janela(ctx, papel, pilar):
    """O miolo da janela. ``ctx`` já vem no recorte de quem olha (``meu_resultado.dentro``) e com ``quem``."""
    from .meu_resultado import CN
    from .painel import ICONE, TODOS
    j = {'p': pilar, 'rot': ROTULO[pilar], 'icone': ICONE.get(pilar, 'fa-circle'), 'mes': f'{ctx.ref:%m/%Y}',
         'aviso': '', 'pessoa': None, 'lista': [], 'minha': None, 'recorte': ctx.rec.rotulo()}
    if not mes_tem_projecao(ctx.ref):
        j['aviso'] = 'A projeção de comissão existe só para o mês corrente.'
        return j
    linhas = linhas_visiveis(ctx.quem, com_pilares=True)
    if linhas is None:
        j.update(aviso=CALCULANDO, espera=True)
        return j
    por_id = {r['id']: r for r in linhas}
    if ctx.rec.cn:
        linha = por_id.get(ctx.rec.cn)
        if linha is None:
            j['aviso'] = ('O Simulador ainda não tem a sua comissão deste mês.' if papel == CN
                          else 'O Simulador não tem a comissão deste vendedor neste mês, ou ela não está liberada para você.')
        else:
            j['pessoa'] = _da_pessoa(linha, pilar, TODOS)
            j['recorte'] = j['pessoa']['nome']
        return j
    minha = por_id.get(ctx.quem.pk)
    if minha and do_pilar(minha, pilar):
        j['minha'] = _valores(do_pilar(minha, pilar))
    achados = []
    for uid in ctx.cn_ids:
        v = do_pilar(por_id[uid], pilar) if uid in por_id and uid != ctx.quem.pk else None
        if v:
            achados.append((uid, ctx.cn_info[uid], v))
    achados.sort(key=lambda x: (-x[2]['projecao'], x[1]['nome']))
    j['lista'] = [{'id': uid, 'nome': i['nome'], 'loja': i['loja_nome'], **_valores(v)} for uid, i, v in achados]
    if achados:
        g, pj = sum(v['garantido'] for _u, _i, v in achados), sum(v['projecao'] for _u, _i, v in achados)
        j['total'] = {**_valores({'garantido': g, 'projecao': pj, 'ating': None}), 'n': len(achados)}
    elif not j['minha']:
        j['aviso'] = 'O Simulador não tem comissão deste pilar para as pessoas deste recorte, ou ela não está liberada para você.'
    return j
