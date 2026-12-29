"""As visões do BSC Sniper no Painel Diário (/vendas/painel/bsc/?visao=sniper), 29/12/2026. A conta está em ``sniper.py``.

Os quadros são os do documento "BSC Sniper - Especificação dos cálculos": pódio, ranking, visitas do dia, loja › sniper › visita, variação
de serviços e produtos, impacto por pilar e agenda. É sempre o mês corrente até o D-1; o dia do filtro escolhe as visitas do dia.

A nota e as variações são as mesmas para todos. O que mostra venda de loja em R$ segue o recorte de quem olha: a rede vê tudo,
coordenador e gerente veem as lojas deles, e o consultor fica com o ranking e a agenda.
"""
from . import indicadores as ind
from . import sniper as sn
from .indicadores import PILARES, lojas
from .painel_ui import C, C2, _milhar, aviso, barras, brl, grade, iniciais, kpis, num, pct, podio, secao, tabela, texto, val

ROTULO = dict(PILARES)
RESULTADO = {'PRODUTIVA': ('Produtiva', 'at-ok'), 'PARCIALMENTE_PRODUTIVA': ('Parcial', 'at-atencao'), 'NAO_PRODUTIVA': ('Não produtiva', 'at-ruim')}
DIA = ('seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom')
LIMITE = 3   # acima de 300% a variação não ajuda a comparar: a loja quase não vende o pilar


def variacao(v, casas=0):
    """A variação sem o teto: "+12%", "-3%", "> +300%"."""
    if v is None:
        return '-'
    if v > LIMITE:
        return '> +300%'
    texto_ = _milhar(v * 100, casas)
    if not texto_.strip('-0,'):          # arredondou para zero: sem sinal
        return texto_.lstrip('-') + '%'
    return ('+' if v > 0 else '') + texto_ + '%'


def _cor(v):
    return 'mut' if v is None else 'sobe' if v > .0005 else 'desce' if v < -.0005 else ''


def V(v, casas=0, titulo=''):
    return C(variacao(v, casas), f'num {_cor(v)}', titulo=titulo)


def _pilar(x, p, com_valor=True):
    """A variação de um pilar; com peso zero (a Fixa no interior), um traço. ``com_valor``: a dica leva o vendido das lojas."""
    if not x['peso']:
        return C('-', 'num mut', titulo='As lojas visitadas não vendem fibra: a Fixa não pesa na nota')
    return V(x['var'], titulo=f'Vendido {val(p, x["real"])}; dia normal {val(p, round(x["base"], 2))}' if com_valor else '')


def _vendido(p, real, base):
    """O vendido e, embaixo, a variação sobre o dia normal."""
    at = sn.atingimento(real, base) - 1
    mostra = brl if p == 'total' else lambda v: val(p, round(v, 1) if p == 'fixa' else v)
    if not real and not base:
        return C('-', 'num mut')
    return C2(mostra(real), f'{variacao(at)} sobre {mostra(base)}' if base else 'sem dia normal', f'num {_cor(at)}')


def _curto(txt, limite=110):
    txt = ' '.join(txt.split())
    return txt if len(txt) <= limite else txt[:limite].rsplit(' ', 1)[0] + '…'


def _quem(r):
    """{id: {nome, curto, foto, coord}}: o cadastro do portal ou, sem par lá, o nome do sistema de rotas."""
    portal = sn.no_portal(r['linhas'])
    saida = {}
    for x in r['linhas']:
        p = portal.get(x['id'], {})
        saida[x['id']] = {'nome': x['nome'], 'foto': p.get('foto', ''), 'coord': p.get('coord', '')}
    return saida


def _podio(r, quem):
    melhores = [x for x in r['linhas'] if x['eleg'] and x['nota'] is not None][:3]
    if not melhores:
        return aviso('Pódio do mês', f'Ninguém chegou ainda a {r["minimo"]:.0f} dias de rota, o mínimo para concorrer até aqui.', 'fa-route')
    return podio('Pódio do mês', [(x['nome'], f'impacto {variacao(x["impacto"], 1)}', pct(x['nota'], 1), quem[x['id']]['foto']) for x in melhores])


def _detalhe(x, com_valor):
    """O que abre na linha do ranking: como cada pilar virou pontos."""
    linhas = []
    for p, y in x['pilares'].items():
        valores = [val(p, y['real']), val(p, round(y['base'], 2))] if com_valor else []
        linhas.append([ROTULO[p], *valores, variacao(y['var'], 1) if y['peso'] else '-', pct(y['peso'], 1), f'{variacao(y["pontos"], 2)}'])
    return {'cols': ['Pilar', *(['Vendido nas visitas', 'Dia normal das visitas'] if com_valor else []), 'Variação', 'Peso', 'Pontos'], 'linhas': linhas,
            'nota': f'Pontos = variação (no máximo +50%) × peso. Somados, dão o impacto de {variacao(x["impacto"], 2)}. O peso é a média do BSC das lojas visitadas.'}


def _ranking(r, quem, classe, com_valor):
    linhas = [x for x in r['linhas'] if not classe or x['eleg'] == (classe == 'elegiveis')]
    maior = max([x['nota'] or 0 for x in linhas] + [.01])
    saida = []
    for x in linhas:
        q = quem[x['id']]
        nome = {**C(x['nome'], 'nome'), 'gente': {'nome': x['nome'], 'sub': q['coord'] or f'{x["n"]} visitas', 'foto': q['foto'], 'ini': iniciais(x['nome'])}}
        det = {'det': _detalhe(x, com_valor), 'det_id': str(x['id']), 'det_tit': 'Ver como cada pilar virou pontos'} if x['n'] else {}
        saida.append({'cels': [{**C(f'{x["pos"]}º', f'pos t{x["pos"]}' if x['pos'] <= 3 and x['eleg'] else 'pos'), 'lugar': x['pos']}, nome,
                               {**C(pct(x['nota'], 1) if x['nota'] is not None else '-', 'num forte'), 'barra': round(max(0, x['nota'] or 0) / maior * 100)},
                               V(x['impacto'], 1), C(pct(x['aderencia'], 1), 'num'), C(num(x['dias']), 'num', titulo=f'{x["n"]} visitas, contando o sábado')]
                      + [_pilar(x['pilares'][p], p, com_valor) if x['n'] else C('-', 'num mut') for p in sn.CHAVES]
                      + [C('SIM' if x['eleg'] else 'NÃO', 'at-ok' if x['eleg'] else 'at-ruim')], 'cls': 'top' if x['pos'] <= 3 and x['eleg'] else '', **det})
    tb = tabela('Ranking dos Snipers', [('#', 'num'), ('Sniper', 'txt'), ('Nota', 'num'), ('Impacto', 'num'), ('Aderência', 'num'), ('Dias de rota', 'num')]
                + [(ROTULO[p], 'num') for p in sn.CHAVES] + [('Elegível', 'num')], saida, vazio='Nenhum Sniper neste filtro.',
                sub='Nota = 50% × (100% + Impacto) + 50% × Aderência. Os elegíveis vêm primeiro, da maior para a menor nota; no empate, o maior impacto. '
                    'Em cada pilar, o vendido nas visitas contra o dia normal das lojas; a tabela mostra a variação inteira, e a nota conta até +50%.')
    tb['classe'] = 'bsc bsc-sniper'
    tb['dica'] = 'Clique na linha para ver como cada pilar virou pontos.'
    return tb


def _visitas_do_dia(visitas, quem, dia, d1):
    L = lojas()
    linhas = []
    for v in visitas:
        rot, cls = RESULTADO.get(v['resultado'], ('-', 'mut'))
        linhas.append([C(quem[v['sniper']]['nome'], 'nome'), L[v['loja']]['nome'], C(rot, cls), C(_curto(v['feedback']) or '-', 'fala', titulo=v['feedback'][:900])]
                      + [_vendido(p, v['real'][p], v['base'][p]) if v['peso'][p] else C('-', 'num mut') for p in sn.CHAVES]
                      + [_vendido('total', v['real']['total'], v['base']['total'])])
    qual = f'{DIA[dia.weekday()]}, {dia:%d/%m}' + (' (D-1)' if dia == d1 else '')
    tb = tabela(f'Visitas do dia · {qual}', [('Sniper', 'txt'), ('Loja', 'txt'), ('Visita', 'num'), ('Feedback', 'txt')] + [(ROTULO[p], 'num') for p in sn.CHAVES]
                + [('Total da loja', 'num')], linhas, vazio='Nenhuma visita concluída neste dia. Escolha outro em "Dia que quer ver".',
                sub='O que a loja inteira vendeu no dia e, embaixo, a variação sobre o dia normal dela. O resultado e o feedback da visita não entram na nota.')
    tb['classe'] = 'snp-dia'   # static/vendas/bi.css
    return tb


def _data(d):
    return f'{d:%d/%m} {DIA[d.weekday()]}'


def _por_loja(visitas, quem):
    """Loja › sniper › visita: quantas visitas e a variação da receita total e de cada pilar."""
    L = lojas()

    def lin(nome, vs, cls, **resto):
        r = sn.resumo(vs)
        return {'cels': [C(nome, 'nome'), C(num(len(vs)), 'num'), V(r['receitas']['total']['var'], titulo=f'Vendido {brl(r["receitas"]["total"]["real"])}; dia normal {brl(r["receitas"]["total"]["base"])}')]
                + [_pilar(r['pilares'][p], p) for p in sn.CHAVES], 'cls': cls, **resto}
    linhas = []
    for k in sorted({v['loja'] for v in visitas}, key=lambda k: (-sum(v['loja'] == k for v in visitas), L[k]['nome'])):
        da_loja = [v for v in visitas if v['loja'] == k]
        linhas.append(lin(L[k]['nome'], da_loja, 'grupo', abre=f'l{k}', abre_tit='Ver os snipers e as visitas desta loja'))
        for s in sorted({v['sniper'] for v in da_loja}, key=lambda s: quem[s]['nome']):
            dele = [v for v in da_loja if v['sniper'] == s]
            linhas.append(lin(quem[s]['nome'], dele, 'filho', pai=f'l{k}'))
            linhas += [lin(_data(v['dia']), [v], 'filho cn', pai=f'l{k}') for v in dele]
    tb = tabela('Loja › Sniper › visita', [('Loja', 'txt'), ('Visitas', 'num'), ('Receita total', 'num')] + [(ROTULO[p], 'num') for p in sn.CHAVES], linhas,
                vazio='Nenhuma visita no mês ainda.', alinha=True,
                sub='A receita total é tudo o que a loja vendeu, dentro ou fora dos pilares: é só para acompanhar e não entra na nota.')
    return {**tb, 'arvore': bool(linhas), 'abre_rot': 'Abrir todas as lojas', 'fecha_rot': 'Fechar todas as lojas'}


def _por_pilar(visitas, quem):
    """Pilar › sniper › visita: esperado, vendido, diferença e quanto cada um puxou dos pontos do pilar."""
    L, r, linhas = lojas(), sn.resumo(visitas), []

    def lin(nome, p, base, real, parte, cls, **resto):
        dif = real - base
        return {'cels': [C(nome, 'nome'), C(val(p, round(base, 2)), 'num'), C(val(p, real), 'num'),
                         C(('+' if dif > 0 else '') + val(p, round(dif, 2)), f'num {_cor(dif)}'), C(variacao(parte, 2), f'num forte {_cor(parte)}')], 'cls': cls, **resto}
    for p in sn.CHAVES if visitas else []:
        x = r['pilares'][p]
        if not x['peso']:
            continue

        def cota(dif):
            return x['pontos'] * dif / x['dif'] if abs(x['dif']) > 1e-9 else 0
        linhas.append(lin(ROTULO[p], p, x['base'], x['real'], x['pontos'], 'grupo', abre=f'p{p}', abre_tit='Ver os snipers e as visitas deste pilar'))
        for s in sorted({v['sniper'] for v in visitas}, key=lambda s: quem[s]['nome']):
            dele = [v for v in visitas if v['sniper'] == s]
            base, real = sum(v['base'][p] for v in dele), sum(v['real'][p] for v in dele)
            linhas.append(lin(quem[s]['nome'], p, base, real, cota(real - base), 'filho', pai=f'p{p}'))
            linhas += [lin(f'{_data(v["dia"])} · {L[v["loja"]]["nome"]}', p, v['base'][p], v['real'][p], cota(v['real'][p] - v['base'][p]), 'filho cn', pai=f'p{p}', so_tela=True) for v in dele]
    tb = tabela('Impacto por pilar › Sniper › visita', [('Pilar', 'txt'), ('Esperado', 'num'), ('Vendido', 'num'), ('Diferença', 'num'), ('Contribuição', 'num')], linhas,
                {'cels': [C('Impacto destas visitas', 'nome'), '', '', '', C(variacao(r['impacto'], 2), f'num forte {_cor(r["impacto"])}')]} if linhas else None,
                vazio='Nenhuma visita no mês ainda.', alinha=True,
                sub='Esperado é o dia normal somado uma vez por visita. A contribuição divide os pontos do pilar pela diferença de cada um; ela muda com o filtro e não é a nota da pessoa.')
    return {**tb, 'arvore': bool(linhas), 'abre_rot': 'Abrir todos os pilares', 'fecha_rot': 'Fechar todos os pilares'}


def _barras(visitas, quem, qual, titulo):
    itens = []
    for s in sorted({v['sniper'] for v in visitas}, key=lambda s: quem[s]['nome']):
        x = sn.resumo([v for v in visitas if v['sniper'] == s])['receitas'][qual]
        if x['var'] is not None:
            itens.append((quem[s]['nome'], x['var']))
    return barras(titulo, sorted(itens, key=lambda i: -i[1]), fmt=lambda v: variacao(v, 1), sub='Receita nos dias de visita contra a média do dia normal; aqui o dia sem venda conta como zero.',
                  cor_fn=lambda i: 'ok' if i[1] > 0 else '')


def _agenda(r, quem):
    """Um dia por linha, do mais novo para o mais antigo: o que cada sniper fez de segunda a sexta."""
    linhas = []
    for d in reversed(r['dias']):
        cels = [C(_data(d), 'nome')]
        for x in r['linhas']:
            a = r['agenda'].get(x['id'], {}).get(d)
            if a and a['feita']:
                cels.append(C2('Concluída', ', '.join(a['feita']).title(), 'num at-ok'))
            elif a and a['marcada']:
                cels.append(C2('Agendada', ', '.join(a['marcada']).title(), 'num at-atencao'))
            else:
                cels.append(C('Sem agenda', 'num mut'))
        linhas.append(cels)
    return tabela('Agenda dos Snipers', [('Dia', 'txt')] + [(quem[x['id']]['nome'], 'num') for x in r['linhas']], linhas, alinha=True,
                  sub=f'De segunda a sexta, de {r["inicio"]:%d/%m} até {r["d1"]:%d/%m}. "Agendada" é a rota aprovada que ainda não foi concluída; feriado aparece como sem agenda.')


def _regra(r):
    return texto('Como a nota é feita', [
        ('Impacto em vendas (50%)', ['Vendido na visita: tudo o que a loja inteira vendeu no dia, por pilar.',
                                     'Dia normal: a média da loja, de segunda a sábado, nos dias sem nenhum Sniper.',
                                     'Cada pilar vale até +50%, vezes o peso dele no BSC da loja.'], ''),
        ('Aderência à rota (50%)', ['Dias de segunda a sexta com rota concluída; duas lojas no mesmo dia contam um.',
                                    f'Sobre os dias úteis já passados: {num(r["decorridos"], 1)} de {r["uteis"] or "-"} no mês.', 'No máximo 100%.'], ''),
        ('Quem concorre', [f'Quem tem ao menos 10 dias de rota no mês cheio; até {r["d1"]:%d/%m}, {_minimo(r)}.', 'Os elegíveis ficam na frente, da maior para a menor nota.'], '')])


def _minimo(r):
    """O mínimo de dias de rota é fração no meio do mês: 8,26 pede 9 dias inteiros."""
    n = int(-(-(r['minimo'] - 1e-9) // 1))
    return f'{n} dia{"s" if n != 1 else ""}'


def blocos(ctx):
    r = sn.do_mes(ctx.hoje)
    if r is None:
        return [_equipe(), aviso('Não deu para ler as rotas agora', 'O sistema de rotas dos Snipers não respondeu. A página tenta de novo sozinha em um minuto.', 'fa-plug-circle-xmark')]
    from .painel_acesso import REDE, escopo
    quem, d1 = _quem(r), r['d1']
    da_rede = escopo(ctx.quem)[0] == REDE if ctx.quem else ctx.rec.vazio
    alvo = ctx.p.get('sniper', '')
    alvo = int(alvo) if alvo.isdigit() and int(alvo) in quem else 0
    dia = ctx.ref if r['inicio'] <= ctx.ref < d1 else d1
    visitas = [v for v in r['visitas'] if not alvo or v['sniper'] == alvo]
    if not ctx.rec.vazio:
        dentro = set() if ctx.rec.cn else set(ctx.lojas_rec)
        visitas = [v for v in visitas if v['loja'] in dentro]
    saida = [kpis([('Período', f'{r["inicio"]:%d/%m} a {d1:%d/%m}', 'o mês corrente até o último dia com venda (D-1)'),
                   ('Visitas concluídas', num(len(r['visitas'])), f'{len({v["loja"] for v in r["visitas"]})} lojas'),
                   ('Dias úteis decorridos', num(r['decorridos'], 1), f'de {r["uteis"]} no mês' if r['uteis'] else 'mês sem dias úteis configurados'),
                   ('Para concorrer', _minimo(r), 'de rota, no mínimo, até aqui')])]
    if r['velho']:
        saida.append(aviso('Rotas de mais cedo', f'O sistema de rotas não respondeu agora: a página usa a última leitura, de {ctx_hora(r["lido_em"])}.', 'fa-clock-rotate-left'))
    if r['fora']:
        saida.append(aviso('Loja de rota sem par no portal', f'{", ".join(r["fora"])}: a visita conta na aderência, mas fica fora do impacto porque o nome não existe nas lojas do portal.', 'fa-store-slash'))
    saida += [_podio(r, quem), _ranking(r, quem, ctx.p.get('classe', ''), da_rede)]
    if not ctx.rec.cn:
        do_recorte = '' if ctx.rec.vazio else f' em {ctx.rec.rotulo().title()}'
        do_alvo = f' de {quem[alvo]["nome"]}' if alvo else ''
        saida += [_visitas_do_dia([v for v in visitas if v['dia'] == dia], quem, dia, d1),
                  secao('O mês das visitas', f'{len(visitas)} visita{"s" if len(visitas) != 1 else ""}{do_alvo}{do_recorte}, até {d1:%d/%m}'),
                  grade([_barras(visitas, quem, 'servicos', 'Variação de serviços'), _barras(visitas, quem, 'produtos', 'Variação de produtos')]),
                  _por_loja(visitas, quem), _por_pilar(visitas, quem),
                  {'tipo': 'filtros_extra', 'campos': [{'nome': 'sniper', 'rot': 'Sniper', 'tipo': 'select', 'valor': str(alvo or ''),
                                                        'opcoes': [('', 'Todos')] + [(str(i), q['nome']) for i, q in sorted(quem.items(), key=lambda x: x[1]['nome'])]}]}]
    return saida + [_agenda(r, quem), _regra(r)]


def ctx_hora(quando):
    from django.utils import timezone
    return f'{timezone.localtime(quando):%d/%m às %H:%M}'


def _equipe():
    """Sem as rotas, ao menos quem são os Snipers (o cadastro é do portal)."""
    return {'tipo': 'equipe', 'titulo': 'Nossos Snipers', 'app': [], 'itens': [
        {'nome': s['nome'], 'sub': f'Coordenação: {s["coord"]}' if s['coord'] else '', 'foto': s['foto'], 'ini': iniciais(s['nome'])} for s in ind.snipers()]}
