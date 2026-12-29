"""Painel Diário (/vendas/painel/) e Parciais (/vendas/parciais/): D0, no recorte do cargo de quem olha.

Quem entra e o que vê está em ``painel_acesso`` (28/12/2026: as duas liberadas para todos os que entram em Vendas).

``resultado`` (/vendas/resultado/) é de todo mundo que tem Vendas, mas cada um só vê o que é seu: o CN o dele,
o gerente a loja, o coordenador a carteira (ver ``meu_resultado``).

Não mostram nome nem telefone de cliente — só loja, vendedor, item e valor. A exceção (15/12/2026) é o CPF/CNPJ nas
consultas venda a venda do Painel (Conferência D-1 e Consultar Vendas), que só o SUPERADMIN abre. A tela se atualiza
sozinha: o JS pede o mesmo endereço com o cabeçalho ``X-Painel-Parcial`` e troca só o miolo. Com ``?formato=pdf`` o
mesmo endereço devolve o PDF da página (``painel_pdf``).
"""
from datetime import date, timedelta
from functools import lru_cache
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from . import indicadores as ind
from . import meu_resultado as mr
from . import painel as pn
from . import painel_acesso as pa
from . import parciais as pc
from . import parciais_tela as pt
from .indicadores import PILARES, Recorte, lojas, pessoas
from .permissions import exige, is_superadmin
from .projecao_comissao import mes_tem_projecao


# Uma linha em português simples para quem abre a tela (13/12/2026).
AJUDA_PARCIAIS = {
    'resultados': 'Quanto foi vendido hoje e no mês, pilar por pilar, comparado com a meta.',
    'banda-larga': 'As altas de internet (fibra) do dia e do mês.',
    'meta-dia': 'A meta de hoje, o que já foi vendido e o que falta.',
    'regressiva': 'O que falta para a meta do mês: meta do mês menos o real até a data.',
    'ranking': 'Quem está vendendo mais no período, por loja e por consultor.',
    'campeonato': 'Cada pilar que a loja bateu a meta do dia vira um gol ⚽.',
    'metas': 'A meta do mês, o realizado e o que falta em cada pilar.',
    'vendedor': 'O resultado de cada vendedor, com o detalhe ao clicar.',
    'coordenador': 'O resultado de cada coordenação.',
    'gerentes': 'O resultado das lojas de cada gerente.',
}


LIMITE_PERIODO = 366   # dias do filtro "De – até" do Painel Diário
MAX_ABAS_CN = 6         # consultores abertos em aba ao mesmo tempo


def _ref(request):
    hoje = timezone.localdate()
    try:
        ref = date.fromisoformat(request.GET.get('data') or '')
    except ValueError:
        ref = hoje
    return min(ref, hoje), hoje


def _periodo(request, hoje):
    """(de, até) do filtro "De – até", ou (None, None). Só um dos dois preenchido vale como um dia; invertido, troca."""
    datas = []
    for nome in ('de', 'ate'):
        try:
            datas.append(min(date.fromisoformat(request.GET.get(nome) or ''), hoje))
        except ValueError:
            datas.append(None)
    de, ate = datas
    if not (de or ate):
        return None, None
    de, ate = sorted((de or ate, ate or de))
    return max(de, ate - timedelta(days=LIMITE_PERIODO - 1)), ate


def _int(txt):
    return int(txt) if str(txt or '').isdigit() else 0


def _hrefs(blocos, base_q):
    """Troca os ``q`` (dicts de filtros) por ``href`` prontos, em linhas de tabela, chips e "voltar"."""
    for b in blocos:
        t = b.get('tipo')
        if t == 'grade':
            _hrefs(b['blocos'], base_q)
        elif t == 'tabela':
            for l in b['linhas']:
                if l.get('q') is not None:
                    l['href'] = '?' + urlencode({k: v for k, v in l['q'].items() if v not in ('', None)})
        elif t == 'chips':
            for c in b['itens']:
                c['href'] = '?' + urlencode({k: v for k, v in c['q'].items() if v not in ('', None)})
        elif t == 'voltar':
            b['href'] = '?' + urlencode({k: v for k, v in b['q'].items() if v not in ('', None)})


def _separar_extras(blocos):
    extras = [c for b in blocos if b.get('tipo') == 'filtros_extra' for c in b['campos']]
    return [b for b in blocos if b.get('tipo') != 'filtros_extra'], extras


def _responder(request, template, parcial, contexto):
    contexto['agora'] = timezone.localtime()
    if request.GET.get('formato') == 'pdf':
        from .painel_pdf import resposta
        return resposta(contexto)
    contexto['pdf_href'] = '?' + urlencode({**request.GET.dict(), 'formato': 'pdf'})
    if request.headers.get('X-Painel-Parcial'):
        return render(request, parcial, contexto)
    return render(request, template, contexto)


@login_required
@pa.exige_painel
def painel(request, pagina='home'):
    if pagina == 'oportunidade':   # no Power BI o botão "Oportunidade" sempre abriu o Attach; a página vazia saiu
        pagina = 'attach'
    if pagina == 'desafios':       # a página saiu em 22/12/2026; o endereço antigo cai no BSC
        pagina = 'bsc'
    if pagina not in pn.PAGINA_FN:
        raise Http404
    u = request.user
    super_ = is_superadmin(u)
    if pagina in pa.SO_SUPERADMIN and not super_:   # CPF/CNPJ venda a venda
        raise Http404
    ref, hoje = _ref(request)
    de, ate = _periodo(request, hoje)
    if ate:
        ref = ate
    com_periodo = pagina in pn.COM_PERIODO and (pagina, request.GET.get('visao', '')) not in pn.SEM_PERIODO
    if not com_periodo:   # a página tem o próprio tempo: vale só a data do fim
        de = None
    L = lojas()
    # 17/12/2026: o recorte é o do cargo de quem olha (painel_acesso); coordenação, loja e CN da URL só dentro dele.
    papel, _base = pa.escopo(u)
    rec, fv = pa.recorte_pedido(u, ref, hoje, coord=request.GET.get('coord', ''), loja=request.GET.get('loja', ''),
                                cn=_int(request.GET.get('cn')))
    coord, loja, cn = fv['coord'], fv['loja'], fv['cn']
    pilar = request.GET.get('pilar', '')
    pilar = pilar if pilar in dict(PILARES) else ''
    visoes = pn.VISOES.get(pagina, [])
    visao = request.GET.get('visao', '')
    visao = visao if visao in dict(visoes) else (visoes[0][0] if visoes else '')
    vers = pn.VER.get(visao if pagina == 'resultados' else pagina, [])
    ver = request.GET.get('ver', '')
    ver = ver if ver in dict(vers) else (vers[0][0] if vers else '')
    if de and vers == pn.O_QUE:   # num período fechado não há projeção: só o % da meta
        vers, ver = [], 'ate'
    params = {k: v for k, v in request.GET.dict().items() if k not in ('coord', 'loja', 'cn')}
    janela = params.pop('janela', '')
    params.update({k: v for k, v in (('coord', coord), ('loja', loja), ('cn', str(cn) if cn else '')) if v})
    if ate:
        params.pop('data', None)
    # opções dos filtros (CN dentro da loja/coordenação escolhida)
    rec_op = Recorte(coord=coord, loja=loja) if papel == pa.REDE else (Recorte(loja=loja) if loja else _base)
    ctx_op = pn.Ctx(ref, rec_op, params={}, hoje=hoje, de=de)
    # Os consultores abertos em abas (22/12/2026): só quem está no recorte de quem olha, na ordem em que foram abertos.
    abertos = []
    if papel != pa.CN:
        no_recorte = set(ctx_op.cn_ids)
        for x in [_int(i) for i in params.pop('abas', '').split(',')] + [cn]:
            if x and x not in abertos and (x in no_recorte or x == cn):
                abertos.append(x)
        abertos = abertos[-MAX_ABAS_CN:]
        if abertos:
            params['abas'] = ','.join(map(str, abertos))
    else:
        params.pop('abas', None)
    ctx = pn.Ctx(ref, rec, pilar=pilar, ver=ver, params=params, hoje=hoje, de=de, quem=u)
    if pagina == 'resultados' and janela in pn.TODOS:   # 23/12/2026: o miolo da janela "Ver detalhes" do pilar
        from .painel_pilar import janela as montar
        j = montar(ctx, visao, janela)
        for x in j['quem']:
            x['href'] = '?' + urlencode({k: v for k, v in x['q'].items() if v not in ('', None)})
        return render(request, 'vendas/painel/_pilar_janela.html', {'j': j})
    blocos, extras = _separar_extras(pn.PAGINA_FN[pagina](ctx, visao))
    if de:
        blocos = pn.dizer_periodo(blocos)
    if not super_:   # o atalho do Início também não leva às páginas com CPF
        for b in blocos:
            if b.get('tipo') == 'home':
                b['secoes'] = [{**sc, 'paginas': [p for p in sc['paginas'] if p['slug'] not in pa.SO_SUPERADMIN]}
                               for sc in b['secoes']]
    _hrefs(blocos, params)
    for c in extras:
        c.setdefault('valor', params.get(c['nome'], ''))
    cns = sorted(((x, ctx_op.cn_info[x]['nome']) for x in ctx_op.cn_ids), key=lambda x: x[1]) if papel != pa.CN else []
    lojas_op = list(L) if papel == pa.REDE else _base.lojas()
    secoes = pn.SECOES if super_ else [(s_, [p for p in ps if p[0] not in pa.SO_SUPERADMIN]) for s_, ps in pn.SECOES]

    def link(**muda):
        q = {k: v for k, v in params.items() if k not in muda}
        q.update({k: v for k, v in muda.items() if v})
        return '?' + urlencode(q)
    nomes_cn = pessoas(abertos)
    abas_cn = [{'k': 0, 'rot': 'Todos os consultores', 'ativo': not cn, 'href': link(cn='')}] + [
        {'k': x, 'rot': nomes_cn.get(x, {}).get('nome') or f'#{x}', 'ativo': x == cn, 'href': link(cn=str(x)),
         'fechar': link(cn='' if x == cn else (str(cn) if cn else ''), abas=','.join(str(y) for y in abertos if y != x))}
        for x in abertos] if abertos else []
    inicio = SimpleLazyObject(lambda: pn.inicio_tela(ctx, blocos, link)) if pagina == 'home' else None   # só a tela usa
    base_q = {k: params[k] for k in ('data', 'de', 'ate', 'coord', 'loja', 'cn', 'abas') if params.get(k)}
    return _responder(request, 'vendas/painel.html', 'vendas/painel/_conteudo.html', {
        'inicio': inicio, 'abas_cn': abas_cn, 'de': de, 'com_periodo': com_periodo,
        'quando': f'{de:%d/%m/%Y} a {ref:%d/%m/%Y}' if de else '',
        'descricao': (pn.DESCRICAO_DA_VISAO.get((pagina, visao)) or pn.DESCRICAO.get(pagina) if pagina != 'home'
                      else 'O resumo do mês num olhar só. Clique numa página abaixo para ver o detalhe.'),
        'aba': 'painel', 'pagina': pagina, 'pagina_ic': pn.PAGINAS.get(pagina, ('', ''))[1], 'titulo': pn.PAGINAS.get(pagina, ('Painel Diário', ''))[0] if pagina != 'home' else 'Painel Diário',
        'secoes': secoes, 'blocos': blocos, 'papel': papel, 'base_rotulo': _base.rotulo(), 'extras': extras, 'ref': ref, 'hoje': hoje,
        'visoes': [{'k': k, 'rot': r, 'ativo': k == visao, 'href': link(visao=k, ver='')} for k, r in visoes],
        'vers': [{'k': k, 'rot': r, 'ativo': k == ver, 'href': link(ver=k)} for k, r in vers],
        'filtros': pa.filtros_da_pessoa(u, pn.FILTROS.get(pagina, [])), 'f': {'coord': coord, 'loja': loja, 'cn': cn, 'pilar': pilar,
                                                    'periodo': params.get('periodo', '6'), 'classe': params.get('classe', ''),
                                                    'visao': visao, 'ver': ver, 'abas': params.get('abas', '')},
        'op_coord': ind.coordenacoes(),
        'op_loja': sorted(((k, L[k]['nome']) for k in lojas_op if not coord or L[k]['coord'] == coord), key=lambda x: x[1]),
        'op_cn': cns, 'op_pilar': PILARES, 'mes_nome': ref.strftime('%m/%Y'), 'recorte': rec.rotulo(),
        'tem_meta': ctx.mt['existe'], 'ver_rot': 'A tabela mostra' if vers == pn.O_QUE else 'Ver por',
        'query_base': '?' + urlencode(base_q) if base_q else '',
    })


@login_required
@exige('modulo.ver')
def resultado(request):
    """O resultado de quem olha, em detalhe: cartões dos pilares e o detalhado por CN (14/12/2026)."""
    ref, hoje = _ref(request)
    pilar = request.GET.get('pilar', '')
    pilar = pilar if pilar in dict(PILARES) else ''
    papel, rec = mr.dentro(request.user, ref, hoje, loja=request.GET.get('loja', ''), cn=_int(request.GET.get('cn')))
    _papel, base = mr.escopo(request.user)
    loja = rec.loja if papel not in (mr.CN, mr.GERENTE) else ''
    if not loja and rec.cn and papel not in (mr.CN, mr.GERENTE) and request.GET.get('loja') in base.lojas():
        loja = request.GET['loja']
    cn = rec.cn if papel != mr.CN else 0
    params = {k: v for k, v in (('data', request.GET.get('data', '') and ref.isoformat()), ('loja', loja), ('cn', cn),
                                ('pilar', pilar)) if v}
    ctx = pn.Ctx(ref, rec, pilar=pilar, params=params, hoje=hoje, quem=request.user)
    projecao = request.GET.get('projecao', '')
    if projecao in pn.TODOS:   # 28/12/2026: o miolo da janela "Ver Projeção" (a comissão do pilar)
        from .projecao_comissao import janela
        return render(request, 'vendas/_projecao_janela.html', {'j': janela(ctx, papel, projecao)})
    blocos = mr.detalhado(ctx, papel)
    if cn:
        blocos.insert(0, {'tipo': 'voltar', 'rot': 'Voltar para todos os CNs', 'q': {**params, 'cn': ''}})
    _hrefs(blocos, params)
    L = lojas()
    op_cn = []
    if papel != mr.CN:
        todos = pn.Ctx(ref, Recorte(loja=loja) if loja else base, hoje=hoje)
        op_cn = [(u, nome) for u, nome, _sub in todos.membros('cn')]
    return _responder(request, 'vendas/resultado.html', 'vendas/painel/_conteudo.html', {
        'com_projecao': mes_tem_projecao(ref),   # o Simulador só calcula o mês corrente
        'aba': 'resultado', 'titulo': mr.TITULO[papel], 'papel': papel, 'recorte': rec.rotulo(), 'blocos': blocos,
        'ref': ref, 'hoje': hoje, 'tem_meta': ctx.mt['existe'], 'mes_nome': ref.strftime('%m/%Y'),
        'f': {'loja': loja, 'cn': cn, 'pilar': pilar}, 'op_pilar': PILARES, 'op_cn': op_cn,
        'op_loja': (sorted(((k, L[k]['nome']) for k in base.lojas()), key=lambda x: x[1])
                    if papel in (mr.COORDENADOR, mr.REDE) else []),
    })


def _recorte_escopo(escopo):
    L = lojas()
    if escopo.startswith('c:') and escopo[2:] in ind.coordenacoes():
        return Recorte(coord=escopo[2:])
    if escopo.startswith('l:') and escopo[2:] in L:
        return Recorte(loja=escopo[2:])
    if escopo.startswith('g:') and _int(escopo[2:]) in ind.gerentes():
        return Recorte(gerente=_int(escopo[2:]))
    return Recorte()


@login_required
@pa.exige_painel
def parciais(request, pagina='indicadores'):
    # 28/12/2026: liberada para todos; o recorte é o do cargo (painel_acesso) e nada da URL sai dele.
    paginas = pa.paginas_das_parciais(request.user, pc.PAGINAS)
    if pagina not in [p[0] for p in paginas]:
        raise Http404
    ref, hoje = _ref(request)
    papel, base = pa.escopo(request.user)
    da_rede = papel == pa.REDE
    minhas = lojas() if da_rede else base.lojas()
    rec, valeu = pa.recorte_das_parciais(request.user, _recorte_escopo(request.GET.get('escopo', 'rede')))
    escopo = request.GET['escopo'] if valeu else 'rede'
    pilar = request.GET.get('pilar', '')
    pilar = pilar if pilar in dict(PILARES) else ''
    params = request.GET.dict()
    aba = params.get('aba', 'resultados').replace('_', '-')   # o painel externo escreve "meta_dia"
    aba = aba if aba in pc.ABA_FN else 'resultados'
    if 'aba' in params:
        params['aba'] = aba
    if not da_rede:
        params.pop('c', None)
        if params.get('l') not in minhas:
            params.pop('l', None)
        if escopo == 'rede':
            params.pop('escopo', None)
    if papel == pa.CN:
        params.pop('vendedor', None)
        if pagina == 'vendedor':
            params['id'] = str(base.cn)
    foco = papel != pa.CN and len(minhas) > 1   # PDV Foco compara lojas
    if not foco and params.get('ver') == 'foco':
        params.pop('ver')
    ctx = pc.PCtx(ref, rec, pilar=pilar, params=params, hoje=hoje, base=base, foco=foco)
    # 28/12/2026: o filtro por vendedor, dentro do escopo. O PDV Foco é uma lista de lojas: lá ele não se aplica.
    com_vendedor = pagina == 'indicadores' or (pagina == 'metas' and params.get('ver') != 'foco')
    vendedor = _int(params.pop('vendedor', ''))
    op_vend = [(u, f'{n} · {l}') for u, n, l in ctx.membros('cn')] if com_vendedor and papel != pa.CN else []
    if vendedor in dict(op_vend):
        params['vendedor'] = str(vendedor)
        # CN de outra loja que vendeu aqui: só o que ele vendeu nas lojas de quem olha (como no Painel)
        rec = Recorte(cn=vendedor, grupo=() if da_rede else tuple(rec.lojas()))
        ctx = pc.PCtx(ref, rec, pilar=pilar, params=params, hoje=hoje, base=base, foco=foco)
    else:
        vendedor = 0
    # A janela da loja clicada: os consultores dela no pilar (22/12/2026).
    if request.GET.get('cns') in minhas and pilar and papel != pa.CN:
        loja = request.GET['cns']
        return render(request, 'vendas/parciais/_consultores.html',
                      {'c': pt.consultores(pc.PCtx(ref, Recorte(loja=loja), pilar=pilar, params=params, hoje=hoje), loja, pilar)})

    @lru_cache(maxsize=None)
    def montar():
        """Os blocos genéricos: só o PDF e o app pedem (a web desenha ``tela``)."""
        blocos, extras = _separar_extras((pc.ABA_FN[aba] if pagina == 'indicadores' else pc.PAGINA_FN[pagina])(ctx))
        _hrefs(blocos, params)
        if op_vend:   # o app desenha os filtros que vêm aqui
            extras.insert(0, {'nome': 'vendedor', 'rot': 'Vendedor', 'tipo': 'select', 'opcoes': [(str(u), n) for u, n in op_vend]})
        for c in extras:
            c.setdefault('valor', params.get(c['nome'], ''))
        return blocos, extras
    L = lojas()
    G = ind.gerentes() if da_rede else {}

    def link(**muda):
        q = {k: v for k, v in params.items() if k not in muda}
        q.update({k: v for k, v in muda.items() if v})
        return '?' + urlencode(q)

    def link_aba(k):   # a visão, o pilar e a loja da Meta Dia valem na Regressiva, não nas outras abas
        sai = aba in pc.ABAS_META and k not in pc.ABAS_META
        return link(aba=k, **(dict.fromkeys(('ver', 'pilar', 'loja'), '') if sai else {}))
    return _responder(request, 'vendas/parciais.html', 'vendas/painel/_conteudo_parciais.html', {
        'descricao': AJUDA_PARCIAIS.get(aba if pagina == 'indicadores' else pagina, ''),
        'aba': 'parciais', 'pagina': pagina, 'paginas': paginas, 'ref': ref,
        'blocos': SimpleLazyObject(lambda: montar()[0]), 'extras': SimpleLazyObject(lambda: montar()[1]),
        'tela': SimpleLazyObject(lambda: pt.tela(pagina, aba, ctx)), 'busca': params.get('q', ''),
        'paginas_nav': [{'slug': s_, 'rot': r_, 'ic': i_, 'sub': 'Acumulado do mês' if s_ == 'metas' and not foco else pc.SUB_PAGINA.get(s_, '')} for s_, r_, i_ in paginas],
        'titulo_pc': dict((s_, r_) for s_, r_, _i in pc.PAGINAS).get(pagina, 'Parciais'),
        'icone_pc': dict((s_, i_) for s_, _r, i_ in pc.PAGINAS).get(pagina, 'fa-stopwatch'),
        'hoje': hoje, 'escopo': escopo, 'recorte': rec.rotulo(), 'escopo_nome': 'Rede' if rec.vazio else rec.rotulo(), 'pilar': pilar,
        'vendedor': vendedor, 'op_vend': op_vend, 'op_pilar': PILARES,
        'abas': [{'k': k, 'rot': r, 'ativo': k == aba, 'href': link_aba(k)} for k, r in pc.ABAS] if pagina == 'indicadores' else [],
        'aba_atual': aba,
        'da_rede': da_rede, 'foco': foco, 'todo': 'Rede' if da_rede else base.rotulo(),   # o nome do recorte inteiro da pessoa
        'op_coord': [(f'c:{c}', c) for c in ind.coordenacoes()] if da_rede else [],
        'op_ger': sorted(((f'g:{u}', g['nome']) for u, g in G.items()), key=lambda x: x[1]),
        'op_loja': sorted(((f'l:{k}', L[k]['nome']) for k in minhas), key=lambda x: x[1]) if len(minhas) > 1 and papel != pa.CN else [],
        'mostra_pilar': pagina == 'indicadores' and aba == 'ranking',
    })
