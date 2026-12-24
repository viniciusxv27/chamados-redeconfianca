"""Tela de estoque da Visão SAP (23/11/2026) — a regra mora em ``auditoria_sap/estoque.py``.

Uma tela só, com a loja escolhida no topo ("Minha loja", que já abre na loja de
quem entra) e cinco abas: Disponível, Em trânsito, Reposição, Detalhado e
Produtos. Clicar numa quantidade abre a gaveta com as unidades (IMEI/serial,
depósito, desde quando, dias) — é o serial que a loja pede na transferência.

Estoque não tem cliente nem documento: quem abre a Visão SAP (a administração e
o gerente de loja) vê o estoque da rede inteira — é o que precisa para achar a
peça na loja vizinha.
"""
import csv
import logging
import re

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.views.decorators.gzip import gzip_page

from . import estoque as est
from .mysql import SapIndisponivel
from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect

from .permissions import pode_escolher_gestores, pode_ver_estoque, pode_ver_estoque_lp, so_estoque


def so_quem_ve_estoque(view):
    """Quem vê a Visão SAP, ou quem foi liberado só para o estoque (sap.estoque)."""
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not pode_ver_estoque(request.user):
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': False, 'erro': 'Sem acesso ao estoque SAP.'}, status=403)
            messages.error(request, 'O estoque SAP é restrito: peça a liberação ao SUPERADMIN.')
            return redirect('home')
        return view(request, *args, **kwargs)
    return _view



def so_quem_ve_lp(view):
    """A aba Estoque LP (26/11/2026): o SUPERADMIN e os coordenadores. O ``lp=True`` vai para a view."""
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not pode_ver_estoque_lp(request.user):
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.headers.get('X-Estoque-Parcial'):
                return JsonResponse({'ok': False, 'erro': 'O estoque LP é só do SUPERADMIN e dos coordenadores.'}, status=403)
            messages.error(request, 'O estoque LP é só do SUPERADMIN e dos coordenadores.')
            return redirect('auditoria_sap:estoque')
        return view(request, *args, lp=True, **kwargs)
    return _view


logger = logging.getLogger(__name__)

# Panorama (24/11/2026, "mais intuitiva e dinâmica, com melhor visualização"): a abertura
# vira uma aba — números, estoque por loja em barras, saúde da reposição, tempo parado e categorias.
ABAS = (
    ('inicio', 'Panorama', 'fa-chart-pie'),
    ('disponivel', 'Disponível', 'fa-boxes-stacked'),
    # 04/12/2026: "Visão Simplificada com ícone de tartaruga" — o disponível em cartões (o ícone é o 🐢: o
    # Font Awesome gratuito não tem tartaruga; o template troca 'tartaruga' pelo emoji).
    ('simples', 'Visão Simplificada', 'tartaruga'),
    ('transito', 'Em trânsito', 'fa-truck-fast'),
    ('reposicao', 'Reposição', 'fa-cart-plus'),
    ('detalhado', 'Detalhado', 'fa-list'),
    ('produtos', 'Produtos', 'fa-tags'),
)
# LP: só o saldo da MB52 — sem vendas no Vivo GO (sem reposição) e sem seriais na IQ09 (sem Detalhado).
ABAS_LP = tuple(a for a in ABAS if a[0] not in ('reposicao', 'detalhado'))
SITUACOES_REPOSICAO = (
    ('', 'Todas'), ('critico', 'Críticos'), ('ruptura', 'Em ruptura'),
    ('insuficiente', 'Insuficiente'), ('ok', 'Coberto'),
)
# A cor e a explicação de cada situação (barra da saúde, chips e selos).
SAUDE = (
    ('critico', 'Crítico', '#EF4444', 'zerado e vende 5+ por mês'),
    ('ruptura', 'Em ruptura', '#EC4899', 'zerado, mas vende'),
    ('insuficiente', 'Insuficiente', '#F97316', 'não cobre 30 dias'),
    ('ok', 'Coberto', '#22C55E', 'cobre o mês'),
)
# Há quanto tempo a unidade livre não se mexe (última movimentação da IQ09): o que encalhou.
IDADES = (
    ('ate30', 'Até 30 dias', 0, 30, '#22C55E'),
    ('31a60', '31 a 60 dias', 31, 60, '#84CC16'),
    ('61a90', '61 a 90 dias', 61, 90, '#F59E0B'),
    ('mais90', 'Mais de 90 dias', 91, None, '#EF4444'),
)
FILTROS_DE_TELA = ('aba', 'q', 'categoria', 'serial', 'loja', 'pagina', 'situacao', 'deposito', 'fabricante',
                   'ordem', 'formato', 'idade', 'filtro')
# A tabela rola dentro do cartão (cabeçalho e produto fixos), então cabe muito mais
# numa página; ordenar e filtrar é na hora, no navegador, sobre o que está na tela.
LINHAS_POR_PAGINA = 600
UNIDADES_POR_PAGINA = 500
CARTOES_POR_PAGINA = 48
LOJAS_NO_CARTAO = 3
# Uma cor por loja (na ordem de ``LOJAS``): o nome pintado no cabeçalho, nos chips e na gaveta.
CORES_DAS_LOJAS = (
    ('#0EA5E9', '#E0F2FE'), ('#8B5CF6', '#EDE9FE'), ('#F97316', '#FFEDD5'), ('#10B981', '#D1FAE5'),
    ('#EC4899', '#FCE7F3'), ('#EAB308', '#FEF9C3'), ('#6366F1', '#E0E7FF'), ('#14B8A6', '#CCFBF1'),
    ('#EF4444', '#FEE2E2'), ('#84CC16', '#ECFCCB'), ('#06B6D4', '#CFFAFE'), ('#D946EF', '#FAE8FF'),
)


def cor_da_loja(centro):
    ordem = [loja.centro for loja in est.LOJAS]
    i = ordem.index(centro) if centro in ordem else sum(map(ord, centro or 'x'))
    forte, clara = CORES_DAS_LOJAS[i % len(CORES_DAS_LOJAS)]
    return {'forte': forte, 'clara': clara}


def faixa_de_distancia(km):
    """perto (até 30 km), media (até 120 km) ou longe — a cor do chip da distância."""
    if km is None:
        return ''
    return 'perto' if km <= 30 else ('media' if km <= 120 else 'longe')


def _loja_padrao(user):
    """A loja de quem entra (setor principal), para abrir já nela."""
    setor = getattr(user, 'sector', None)
    return est.centro_da_loja(setor.name) if setor else ''


def _filtros(request, foto, abas=ABAS):
    g = request.GET
    centros = est.centros_da_foto(foto)
    loja = (g.get('loja') or '').strip().upper()
    if loja == 'TODAS':
        loja = ''
    elif loja not in centros:
        loja = '' if 'loja' in g else _loja_padrao(request.user)
        if loja not in centros:
            loja = ''
    aba = g.get('aba') if g.get('aba') in {a for a, _r, _i in abas} else ''
    if not aba:
        # Abriu sem escolher nada: o Panorama. Com filtro (busca, loja...), a tabela.
        aba = 'disponivel' if any(g.get(k) for k in FILTROS_DE_TELA) else 'inicio'
    if aba == 'inicio' and any((g.get(k) or '').strip() for k in ('q', 'categoria', 'serial')):
        aba = 'disponivel'               # buscou um produto no Panorama: mostra onde tem
    idade = g.get('idade') if g.get('idade') in {i[0] for i in IDADES} else ''
    return {
        'aba': aba,
        'loja': loja,
        'q': (g.get('q') or '').strip()[:300],
        'categoria': (g.get('categoria') or '').strip(),
        'serial': (g.get('serial') or '').strip()[:40],
        'situacao': g.get('situacao') if g.get('situacao') in {s for s, _r in SITUACOES_REPOSICAO} else '',
        'deposito': (g.get('deposito') or '').strip().upper(),
        'fabricante': (g.get('fabricante') or '').strip(),
        'ordem': 'rede' if g.get('ordem') == 'rede' else 'nome',
        'idade': idade,
        # "Filtrar nesta lista" (05/12/2026): com a lista em várias páginas, o filtro vem para cá e vale
        # para todas as páginas, não só para a que está na tela.
        'filtro': (g.get('filtro') or '').strip()[:200],
    }


def _grupos_do_filtro(texto):
    """'fone preto; capa' → [['fone', 'preto'], ['capa']]: bate quem tiver todos os termos de algum grupo."""
    grupos = [est._sem_acento(g).split() for g in re.split(r'[;,]', texto or '')]
    return [g for g in grupos if g]


def _filtrar_lista(itens, texto):
    """O mesmo filtro do navegador (``data-busca`` das linhas e cartões), aplicado à lista inteira.

    Pedido (05/12/2026): "Em qualquer categoria, o filtro de 'Filtrar nesta lista...' não está pegando" —
    ele só olhava a página aberta (48 cartões, 600 linhas); o produto da página seguinte não aparecia.
    """
    grupos = _grupos_do_filtro(texto)
    if not grupos:
        return itens
    saida = []
    for item in itens:
        p = item.get('produto') or {}
        alvo = est._sem_acento(' '.join(str(x or '') for x in (
            p.get('nome'), p.get('cor'), p.get('material'), p.get('categoria'), p.get('fabricante'),
            p.get('descricao_sap'), item.get('material'), item.get('serial'), item.get('loja'), item.get('deposito'))))
        if any(all(t in alvo for t in g) for g in grupos):
            saida.append(item)
    return saida


def _query(filtros, **troca):
    from urllib.parse import urlencode
    f = {**filtros, **troca}
    f['loja'] = f['loja'] or 'todas'
    return urlencode({k: v for k, v in f.items() if v and not (k == 'ordem' and v == 'nome')})


def _lojas_para_escolher(foto):
    """As lojas do seletor, por estado (ES, RJ, SP)."""
    grupos = {}
    for centro in est.centros_da_foto(foto):
        loja = est.POR_CENTRO.get(centro)
        uf = est.uf_do_centro(centro) or 'Outras'
        grupos.setdefault(uf, []).append({'centro': centro, 'nome': est.nome_do_centro(foto, centro),
                                          'cidade': loja.cidade if loja else ''})
    return sorted(grupos.items(), key=lambda par: ('ES', 'RJ', 'SP').index(par[0]) if par[0] in ('ES', 'RJ', 'SP') else 9)


def _reposicao_da_loja(foto, loja):
    return est.reposicao(foto, loja or None) if foto['vendas'] is not None else []


def _resumo_da_loja(foto, loja, repos=None):
    """Os quatro números do topo: livre, em trânsito, rupturas e sugestão (da loja ou da rede)."""
    centros = set([loja] if loja else est.centros_da_foto(foto))
    livre = sum(deps.get(est.DEPOSITO_VENDA, (0, 0))[0] for (c, _m), deps in foto['saldos'].items() if c in centros)
    transito = sum(q for (c, _m), q in foto['transito'].items() if c in centros)
    if repos is None:
        repos = _reposicao_da_loja(foto, loja)
    return {
        'livre': int(livre),
        'transito': int(transito),
        'ruptura': sum(1 for r in repos if r['situacao'] in ('ruptura', 'critico')),
        'criticos': sum(1 for r in repos if r['situacao'] == 'critico'),
        'sugestao': sum(r['sugestao'] for r in repos),
    }


# Visão inicial (25/11/2026): cartões das categorias, com nome e ícone, para escolher por onde começar.
ICONES_DAS_CATEGORIAS = {
    'smartphone': ('fa-mobile-screen-button', '#2563EB'), 'games': ('fa-gamepad', '#7C3AED'),
    'audio': ('fa-headphones', '#DB2777'), 'bem estar': ('fa-heart-pulse', '#E11D48'),
    'box e modem e fwt': ('fa-wifi', '#0891B2'), 'casa inteligente': ('fa-house', '#059669'),
    'demais eletronicos': ('fa-plug', '#EA580C'), 'essenciais': ('fa-battery-full', '#16A34A'),
    'notebook e tablets': ('fa-laptop', '#4F46E5'), 'tv': ('fa-tv', '#0F766E'),
    'outros': ('fa-box', '#64748B'), 'sem categoria': ('fa-circle-question', '#94A3B8'),
}


def icone_da_categoria(nome):
    """(ícone, cor) da categoria; aceita plural e variação de grafia ("Smartphones", "Games e Consoles")."""
    alvo = ' '.join(est._sem_acento(nome).split())
    if alvo in ICONES_DAS_CATEGORIAS:
        return ICONES_DAS_CATEGORIAS[alvo]
    for chave, valor in ICONES_DAS_CATEGORIAS.items():
        if alvo.rstrip('s') == chave.rstrip('s') or alvo.startswith(chave.split()[0].rstrip('s')):
            return valor
    return ('fa-tag', '#0EA5E9')


def faixa_de_idade(dias):
    if dias is None:
        return ''
    for chave, _rotulo, de, ate, _cor in IDADES:
        if dias >= de and (ate is None or dias <= ate):
            return chave
    return ''


def _contar_situacoes(linhas):
    contagem = {chave: 0 for chave, *_r in SAUDE}
    for linha in linhas:
        contagem[linha['situacao']] = contagem.get(linha['situacao'], 0) + 1
    return contagem


def _fatias(itens, total):
    """Põe ``pct`` (0–100) em cada item; a soma fecha em 100 quando há total."""
    for item in itens:
        item['pct'] = round(item['qtd'] * 100 / total, 1) if total else 0
    return itens


def _panorama(foto, loja, repos):
    """O que a abertura desenha: estoque por loja, saúde da reposição, tempo parado e os mais urgentes."""
    livre, transito = {}, {}
    for (centro, _m), deps in foto['saldos'].items():
        livre[centro] = livre.get(centro, 0) + deps.get(est.DEPOSITO_VENDA, (0, 0))[0]
    for (centro, _m), qtd in foto['transito'].items():
        transito[centro] = transito.get(centro, 0) + qtd
    lojas = []
    for centro in est.centros_da_foto(foto):
        info = est.POR_CENTRO.get(centro)
        lojas.append({'centro': centro, 'nome': est.nome_do_centro(foto, centro), 'uf': est.uf_do_centro(centro),
                      'cidade': info.cidade if info else '', 'cor': cor_da_loja(centro),
                      'livre': int(livre.get(centro, 0)), 'transito': int(transito.get(centro, 0)),
                      'minha': centro == loja})
    lojas.sort(key=lambda l: (-l['livre'], -l['transito'], l['nome']))
    maior = max((l['livre'] + l['transito'] for l in lojas), default=0) or 1
    for l in lojas:
        l['pct_livre'] = round(l['livre'] * 100 / maior, 1)
        l['pct_transito'] = round(l['transito'] * 100 / maior, 1)

    contagem = _contar_situacoes(repos)
    saude = _fatias([{'chave': chave, 'rotulo': rotulo, 'cor': cor, 'dica': dica, 'qtd': contagem.get(chave, 0)}
                     for chave, rotulo, cor, dica in SAUDE], sum(contagem.values()))

    hoje, por_faixa, sem_data = foto['hoje'], {}, 0
    for (_mat, _num, centro, dep, tipo, _s, _su, quando) in foto['unidades']:
        if dep != est.DEPOSITO_VENDA or tipo != '01' or (loja and centro != loja):
            continue
        faixa = faixa_de_idade(est.dias_desde(quando, hoje))
        if faixa:
            por_faixa[faixa] = por_faixa.get(faixa, 0) + 1
        else:
            sem_data += 1
    idades = _fatias([{'chave': chave, 'rotulo': rotulo, 'cor': cor, 'qtd': por_faixa.get(chave, 0)}
                      for chave, rotulo, _de, _ate, cor in IDADES], sum(por_faixa.values()))
    maior_idade = max((i['qtd'] for i in idades), default=0) or 1
    for i in idades:
        i['barra'] = round(i['qtd'] * 100 / maior_idade, 1)

    urgentes = [r for r in repos if r['situacao'] in ('critico', 'ruptura')][:6]
    for r in urgentes:
        r['cor'] = cor_da_loja(r['centro'])
        if r['buscar_em']:
            r['buscar_em']['cor'] = cor_da_loja(r['buscar_em']['centro'])
    return {'lojas': lojas, 'saude': saude, 'saude_total': sum(contagem.values()), 'idades': idades,
            'idades_total': sum(por_faixa.values()), 'sem_data': sem_data, 'urgentes': urgentes,
            'parados': por_faixa.get('mais90', 0)}


def _cartoes_das_categorias(foto, loja):
    """Um cartão por categoria: ícone, cor, unidades livres na loja escolhida e na rede, e quantos produtos."""
    livre_rede, livre_loja, produtos = {}, {}, {}
    for (centro, material), deps in foto['saldos'].items():
        qtd = deps.get(est.DEPOSITO_VENDA, (0, 0))[0]
        if not qtd:
            continue
        cat = est.produto(foto, material)['categoria']
        livre_rede[cat] = livre_rede.get(cat, 0) + qtd
        produtos.setdefault(cat, set()).add(material)
        if loja and centro == loja:
            livre_loja[cat] = livre_loja.get(cat, 0) + qtd
    cartoes = []
    for nome in est.categorias(foto):
        icone, cor = icone_da_categoria(nome)
        cartoes.append({'nome': nome, 'icone': icone, 'cor': cor, 'rede': int(livre_rede.get(nome, 0)),
                        'loja': int(livre_loja.get(nome, 0)), 'produtos': len(produtos.get(nome, ()))})
    # A barra do cartão: a fatia da categoria no estoque (da loja escolhida, ou da rede).
    chave = 'loja' if loja else 'rede'
    total = sum(c[chave] for c in cartoes) or 1
    for c in cartoes:
        c['pct'] = round(c[chave] * 100 / total, 1)
    # Quem tem mais estoque primeiro; "Sem categoria" sempre no fim.
    cartoes.sort(key=lambda c: (c['nome'] == 'Sem categoria', c['rede'] == 0, -c[chave], est._sem_acento(c['nome'])))
    return cartoes


def _matriz(foto, filtros, modo):
    colunas = est.colunas_da_matriz(foto, filtros['loja'])
    for c in colunas:
        c['cor'] = cor_da_loja(c['centro'])
        c['faixa'] = faixa_de_distancia(c['km'])
    linhas = est.matriz(foto, colunas, modo=modo, busca=filtros['q'], categoria=filtros['categoria'])
    if filtros['ordem'] == 'rede':
        linhas.sort(key=lambda l: (-l['rede'], l['produto']['nome']))
    else:
        linhas.sort(key=lambda l: (l['produto']['nome'].lower(), l['produto']['cor']))
    if modo == 'disponivel' and filtros['loja']:
        # Zerado na loja escolhida: diz onde está a mais perto (mesmo fora das seis colunas).
        for linha in linhas:
            if not linha['qtds'][0]:
                linha['mais_perto'] = est.mais_perto_com_saldo(foto, filtros['loja'], linha['produto']['material'])
    return colunas, linhas


def _cartoes_simples(foto, filtros):
    """A Visão Simplificada (04/12/2026): um cartão por produto com saldo livre na rede.

    Com loja escolhida, o que tem nela vem primeiro. O preço e as lojas do cartão só se calculam para a
    página que aparece (``_completar_cartao``)."""
    todas = est.colunas_da_matriz(foto, '')
    linhas = est.matriz(foto, todas, modo='disponivel', busca=filtros['q'], categoria=filtros['categoria'])
    loja = filtros['loja']
    centros = [c['centro'] for c in todas]
    indice = centros.index(loja) if loja in centros else None
    cartoes = []
    for linha in linhas:
        por_loja = {c: q for c, q in zip(centros, linha['qtds']) if q}
        cartoes.append({'produto': linha['produto'], 'rede': linha['rede'], 'por_loja': por_loja,
                        'na_loja': linha['qtds'][indice] if indice is not None else None,
                        'lojas_com_saldo': len(por_loja)})
    if loja:
        cartoes.sort(key=lambda c: (not c['na_loja'], c['produto']['nome'].lower(), c['produto']['cor']))
    else:
        cartoes.sort(key=lambda c: (c['produto']['nome'].lower(), c['produto']['cor']))
    return cartoes


def _completar_cartao(foto, cartao, loja):
    """Preço da tabela, cor/ícone da categoria e as lojas com saldo (as mais perto da loja escolhida)."""
    p = cartao['produto']
    cartao['preco'] = preco_do_material(p['material'], p['nome'])
    renova = p.get('renova')
    cartao['com_voucher'] = (round(max(cartao['preco']['valor'] - renova['desconto'], 0), 2)
                             if renova and cartao['preco'] and cartao['preco'].get('valor') else None)
    cartao['icone'], cartao['cor_categoria'] = icone_da_categoria(p['categoria'] or 'Sem categoria')
    por_loja = cartao.pop('por_loja')
    if loja:
        km = dict(est.vizinhas(loja, quantas=0, centros=list(por_loja)))
        ordem = sorted((c for c in por_loja if c != loja), key=lambda c: km.get(c, 99999))
    else:
        km = {}
        ordem = sorted(por_loja, key=lambda c: -por_loja[c])
    cartao['onde'] = [{'centro': c, 'nome': est.nome_do_centro(foto, c), 'qtd': por_loja[c], 'km': km.get(c),
                       'cor': cor_da_loja(c)} for c in ordem[:LOJAS_NO_CARTAO]]
    cartao['outras_lojas'] = max(len(ordem) - LOJAS_NO_CARTAO, 0)


# A matriz da rede passa de 2 MB de HTML e vira ~100 KB comprimida (o portal não
# comprime as respostas por padrão).
@gzip_page
@login_required
@so_quem_ve_estoque
def estoque(request, lp=False):
    abas = ABAS_LP if lp else ABAS
    aba_do_topo = 'estoque_lp' if lp else 'estoque'
    try:
        foto = est.fotografia(lp=lp)
    except SapIndisponivel as exc:
        logger.warning('Estoque SAP indisponível', exc_info=True)
        return render(request, 'auditoria_sap/estoque.html', {
            'aba': aba_do_topo, 'erro': str(exc), 'abas': abas, 'so_estoque': so_estoque(request.user),
            'lp': lp, 'pode_escolher_gestores': pode_escolher_gestores(request.user)})

    filtros = _filtros(request, foto, abas)
    aba = filtros['aba']
    inicial = aba == 'inicio'
    repos = _reposicao_da_loja(foto, filtros['loja'])
    contexto = {
        'inicial': inicial,
        'aba': aba_do_topo,
        'abas': abas,
        'lp': lp,
        'f': filtros,
        'foto': foto,
        'lojas': _lojas_para_escolher(foto),
        'loja_nome': est.nome_do_centro(foto, filtros['loja']) if filtros['loja'] else '',
        'loja_info': est.POR_CENTRO.get(filtros['loja']),
        'loja_cor': cor_da_loja(filtros['loja']) if filtros['loja'] else None,
        'vizinhas': [{'centro': c, 'nome': est.nome_do_centro(foto, c), 'km': km, 'faixa': faixa_de_distancia(km),
                      'cor': cor_da_loja(c)}
                     for c, km in est.vizinhas(filtros['loja'], centros=est.centros_da_foto(foto))]
                    if filtros['loja'] else [],
        'minha_loja': '' if lp else _loja_padrao(request.user),
        'categorias': est.categorias(foto),
        'resumo': _resumo_da_loja(foto, filtros['loja'], repos),
        'sem_vendas': foto['vendas'] is None and not lp,
        'pode_escolher_gestores': pode_escolher_gestores(request.user),
        'so_estoque': so_estoque(request.user),
        'q_base': _query(filtros, aba='', situacao='', deposito='', fabricante='', idade=''),
        'q_atual': _query(filtros),
    }
    if inicial:
        contexto['cartoes'] = _cartoes_das_categorias(foto, filtros['loja'])
        contexto['panorama'] = _panorama(foto, filtros['loja'], repos)
        return _responder(request, contexto)
    if filtros['serial']:
        contexto['achados'] = est.unidades_de(foto, modo='todas', serial=filtros['serial'])[:30]
        for u in contexto['achados']:
            u['cor'] = cor_da_loja(u['centro'])
            u['produto'] = est.produto(foto, u['material'])

    if aba == 'simples':
        cartoes = _filtrar_lista(_cartoes_simples(foto, filtros), filtros['filtro'])
        pagina = Paginator(cartoes, CARTOES_POR_PAGINA).get_page(request.GET.get('pagina'))
        for c in pagina.object_list:
            _completar_cartao(foto, c, filtros['loja'])
        contexto.update(pagina=pagina, total_linhas=len(cartoes),
                        total_unidades=int(sum(c['rede'] for c in cartoes)))
    elif aba in ('disponivel', 'transito'):
        colunas, linhas = _matriz(foto, filtros, aba)
        linhas = _filtrar_lista(linhas, filtros['filtro'])
        pagina = Paginator(linhas, LINHAS_POR_PAGINA).get_page(request.GET.get('pagina'))
        contexto.update(colunas=colunas, pagina=pagina, total_linhas=len(linhas),
                        total_unidades=int(sum(l['total'] for l in linhas)))
    elif aba == 'reposicao':
        todas = est.reposicao(foto, filtros['loja'] or None, busca=filtros['q'], categoria=filtros['categoria'])
        contagem = _contar_situacoes(todas)
        linhas = _filtrar_lista([l for l in todas if not filtros['situacao'] or l['situacao'] == filtros['situacao']],
                                filtros['filtro'])
        for linha in linhas:
            linha['cor'] = cor_da_loja(linha['centro'])
            if linha['buscar_em']:
                linha['buscar_em']['cor'] = cor_da_loja(linha['buscar_em']['centro'])
        contexto.update(pagina=Paginator(linhas, LINHAS_POR_PAGINA).get_page(request.GET.get('pagina')),
                        total_linhas=len(linhas),
                        situacoes=[(chave, rotulo, len(todas) if not chave else contagem.get(chave, 0),
                                    next((c for k, _r, c, _d in SAUDE if k == chave), ''))
                                   for chave, rotulo in SITUACOES_REPOSICAO],
                        sugestao_filtrada=sum(l['sugestao'] for l in linhas))
    elif aba == 'detalhado':
        unidades = _filtrar_lista(_detalhado(foto, filtros), filtros['filtro'])
        if request.GET.get('formato') == 'csv':
            return _csv_detalhado(foto, unidades)
        depositos = sorted({u[3] for u in foto['unidades']} - {''})
        contexto.update(pagina=Paginator(unidades, UNIDADES_POR_PAGINA).get_page(request.GET.get('pagina')),
                        total_linhas=len(unidades), idades=IDADES,
                        depositos=[(d, est.DEPOSITOS.get(d, d)) for d in depositos] + [('TRANSITO', 'Em trânsito')])
    else:
        linhas = _filtrar_lista(est.catalogo(foto, busca=filtros['q'], categoria=filtros['categoria'],
                                             fabricante=filtros['fabricante']), filtros['filtro'])
        contexto.update(pagina=Paginator(linhas, LINHAS_POR_PAGINA).get_page(request.GET.get('pagina')),
                        total_linhas=len(linhas), fabricantes=est.fabricantes(foto))
    return _responder(request, contexto)


def _responder(request, contexto):
    """A página inteira, ou só o miolo quando a própria tela pede (trocar aba/filtro sem recarregar)."""
    if request.headers.get('X-Estoque-Parcial'):
        resposta = render(request, 'auditoria_sap/_estoque_conteudo.html', contexto)
        resposta['X-Estoque-Parcial'] = '1'
    else:
        resposta = render(request, 'auditoria_sap/estoque.html', contexto)
    patch_vary_headers(resposta, ('X-Estoque-Parcial',))
    return resposta


def _detalhado(foto, filtros):
    unidades = est.unidades_de(foto, centro=filtros['loja'] or None, modo='todas', serial=filtros['serial'])
    if filtros['deposito'] == 'TRANSITO':
        unidades = [u for u in unidades if u['tipo'] == est.TIPO_TRANSITO]
    elif filtros['deposito']:
        unidades = [u for u in unidades if u['deposito'] == filtros['deposito']]
    if filtros['idade']:
        unidades = [u for u in unidades if faixa_de_idade(u['dias']) == filtros['idade']]
    if filtros['q'] or filtros['categoria']:
        cache_bate = {}
        saida = []
        for u in unidades:
            m = u['material']
            if m not in cache_bate:
                p = est.produto(foto, m)
                cache_bate[m] = (est.bate_busca(foto, m, filtros['q'])
                                 and (not filtros['categoria'] or p['categoria'] == filtros['categoria']))
            if cache_bate[m]:
                saida.append(u)
        unidades = saida
    nomes = {}
    for u in unidades:
        if u['material'] not in nomes:
            nomes[u['material']] = est.produto(foto, u['material'])
        u['produto'] = nomes[u['material']]
    unidades.sort(key=lambda u: (u['loja'], u['produto']['nome'], -(u['dias'] or 0)))
    for u in unidades:
        u['cor'] = cor_da_loja(u['centro'])
    return unidades


def _csv_detalhado(foto, unidades):
    resposta = HttpResponse(content_type='text/csv; charset=utf-8')
    resposta['Content-Disposition'] = (
        f'attachment; filename="estoque_detalhado_{timezone.localdate():%Y%m%d}.csv"')
    resposta.write('﻿')
    w = csv.writer(resposta, delimiter=';')
    w.writerow(['Centro', 'Loja', 'Produto', 'Cor', 'Material', 'Descrição SAP', 'IMEI / serial', 'Depósito',
                'Tipo de estoque', 'Status sistema', 'Status usuário', 'Última movimentação', 'Dias'])
    for u in unidades:
        p = u['produto']
        w.writerow([u['centro'], u['loja'], p['nome'], p['cor'], u['material'], p['descricao_sap'], u['serial'],
                    f"{u['deposito']} ({u['deposito_nome']})", u['tipo_nome'], u['status_sistema'],
                    u['status_usuario'], u['desde'].strftime('%d/%m/%Y') if u['desde'] else '',
                    '' if u['dias'] is None else u['dias']])
    return resposta


# ---------------------------------------------------------------------------
# Preço e Renova (24/11/2026): "faltou adicionar o valor do produto, quando clicar em cima,
# e se tiver desconto do Renova, avisar".
# ---------------------------------------------------------------------------
GRUPO_DE_REFERENCIA = 'PRÉ'        # o preço "de vitrine" é o do bloco PRÉ da tabela da Vivo
_PRECOS = {}


def _dinheiro(valor):
    try:
        texto = str(valor).strip()
        if not texto or texto == '-':
            return None
        return round(float(texto.replace(',', '.')), 2)
    except (TypeError, ValueError):
        return None


def _indice_de_precos():
    """{SKU/material: preço} da tabela de preços importada em /vendas/precos/ (vendas.ItemPreco).

    O SKU da tabela é o material do SAP (um por cor, em ``extra['skus']``). Guardado em
    memória até a tabela mudar (nova importação ou edição)."""
    from django.db.models import Count, Max
    from vendas.models import ItemPreco

    ativos = ItemPreco.objects.filter(ativo=True)
    marca = tuple(ativos.aggregate(n=Count('id'), i=Max('importado_em'), u=Max('updated_at')).values())
    if _PRECOS.get('marca') == marca:
        return _PRECOS['indice']
    indice = {}
    for item in ativos.only('id', 'nome', 'categoria', 'cod_sap', 'valor', 'extra', 'importado_em'):
        extra = item.extra or {}
        grupos = []
        for grupo, valores in (extra.get('tabela') or {}).items():
            if not isinstance(valores, dict):
                continue
            preco = _dinheiro(valores.get('Preço'))
            if preco is None:
                continue
            t12, t21 = _dinheiro(valores.get('12x')), _dinheiro(valores.get('21x'))
            grupos.append({'grupo': grupo, 'preco': preco, 'pix': _dinheiro(valores.get('PIX e Vivo Pay')),
                           'parcela12': round(t12 / 12, 2) if t12 else None,
                           'parcela21': round(t21 / 21, 2) if t21 else None, 'total21': t21})
        base = next((g for g in grupos if g['grupo'].upper() == GRUPO_DE_REFERENCIA), grupos[0] if grupos else None)
        valor = float(item.valor) if item.valor is not None else (base['preco'] if base else None)
        if valor is None:
            continue
        preco = {
            'nome': item.nome, 'tabela': item.categoria, 'valor': valor,
            'pix': base['pix'] if base else None,
            'parcela12': base['parcela12'] if base else None,
            'parcela21': base['parcela21'] if base else None,
            'total21': base['total21'] if base else None,
            'grupo': base['grupo'] if base else '',
            'grupos': grupos,
            'portfolio': extra.get('PORTFÓLIO') or '',
            'atualizado': item.importado_em.strftime('%d/%m/%Y') if item.importado_em else '',
        }
        skus = [item.cod_sap] + [s.get('sku') for s in (extra.get('skus') or []) if isinstance(s, dict)]
        for sku in skus:
            if sku:
                indice.setdefault(str(sku).strip().upper(), preco)
    _PRECOS.clear()
    _PRECOS.update(marca=marca, indice=indice)
    return indice


def _nome_para_preco(nome):
    """'iPhone 17 256GB (Demo)' → 'iphone 17 256gb': sem acento, caixa, parênteses e espaços repetidos."""
    import re
    texto = est._sem_acento(re.sub(r'\([^)]*\)', ' ', nome or ''))
    return ' '.join(re.sub(r'[^a-z0-9+]+', ' ', texto).split())


def _indice_por_nome():
    """{nome normalizado: preço} da mesma tabela — a reserva quando o material não está nos SKUs."""
    indice = _indice_de_precos()
    if _PRECOS.get('por_nome_de') is not indice:
        por_nome = {}
        for preco in indice.values():
            por_nome.setdefault(_nome_para_preco(preco['nome']), preco)
        _PRECOS.update(por_nome=por_nome, por_nome_de=indice)
    return _PRECOS['por_nome']


def indices_de_precos():
    """(por SKU, por nome) lidos uma vez, para quem precifica muitos produtos: cada leitura confere a tabela no banco."""
    try:
        return _indice_de_precos(), _indice_por_nome()
    except Exception:                                            # noqa: BLE001 — sem preço, o estoque sai igual
        logger.warning('Estoque SAP: tabela de preços não lida', exc_info=True)
        return {}, {}


def preco_do_material(material, nome='', indices=None):
    """Preço pelo SKU (material) na tabela de valores de /vendas/precos/; sem SKU, pelo nome do produto (25/11/2026)."""
    try:
        preco = (indices[0] if indices else _indice_de_precos()).get((material or '').upper())
        if preco is None and nome:
            achado = (indices[1] if indices else _indice_por_nome()).get(_nome_para_preco(nome))
            if achado is not None:
                preco = {**achado, 'pelo_nome': True}
        return preco
    except Exception:                                            # noqa: BLE001 — sem preço, a gaveta abre igual
        logger.warning('Estoque SAP: tabela de preços não lida', exc_info=True)
        return None


def _historico_renova_json(nome):
    """Os vouchers Renova guardados para o produto (05/12/2026), para a gaveta mostrar o último vencido."""
    try:
        hoje = timezone.localdate()
        return [{'desconto': float(h.desconto), 'de': h.inicio.strftime('%d/%m/%Y'), 'ate': h.fim.strftime('%d/%m/%Y'),
                 'vigente': h.inicio <= hoje <= h.fim} for h in est.historico_renova(nome)]
    except Exception:                                            # noqa: BLE001 — sem histórico, a gaveta abre igual
        logger.warning('Estoque SAP: histórico do Renova não lido', exc_info=True)
        return []


def _renova_para_json(renova, preco):
    if not renova:
        return None
    valor = preco['valor'] if preco else None
    fim, desde = renova.get('fim'), renova.get('desde')
    return {
        'desconto': renova['desconto'],
        # Da tabela de preços (05/12/2026) não há data de fim: vale enquanto a tabela valer.
        'ate': fim.strftime('%d/%m/%Y') if hasattr(fim, 'strftime') else (str(fim) if fim else ''),
        'desde': desde.strftime('%d/%m/%Y') if hasattr(desde, 'strftime') else '',
        'fonte': renova.get('fonte') or 'sap',
        'modelo': renova['modelo'],
        'com_renova': round(valor - renova['desconto'], 2) if valor else None,
    }


@login_required
@so_quem_ve_estoque
def estoque_produto(request, lp=False):
    """A gaveta do produto: preço (base, PIX/Vivo Pay, 12x, 21x, por plano), Renova e onde tem."""
    try:
        foto = est.fotografia(lp=lp)
    except SapIndisponivel as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=503)
    material = (request.GET.get('material') or '').strip().upper()
    minha = (request.GET.get('minha') or '').strip().upper()
    if not material:
        return JsonResponse({'ok': False, 'erro': 'Produto inválido.'}, status=400)
    p = est.produto(foto, material)
    preco = preco_do_material(material, p['nome'])
    lojas = est.lojas_com_o_produto(foto, material, minha)
    for loja in lojas:
        loja['cor'] = cor_da_loja(loja['centro'])
    return JsonResponse({
        'ok': True,
        'produto': {k: p[k] for k in ('nome', 'cor', 'material', 'categoria', 'subcategoria', 'fabricante',
                                      'descricao_sap')},
        'preco': preco,
        'renova': _renova_para_json(p.get('renova'), preco),
        'renova_historico': _historico_renova_json(p['nome']),
        'lojas': lojas,
        'livre_rede': sum(l['livre'] for l in lojas),
        'transito_rede': sum(l['transito'] for l in lojas),
        'minha': est.nome_do_centro(foto, minha) if minha in est.centros_da_foto(foto) else '',
    })


@login_required
@so_quem_ve_estoque
def estoque_renova_historico(request):
    """Consulta dos vouchers Vivo Renova já guardados no portal (05/12/2026).

    Pedido: "deve ser possível guardar o valor do desconto renova num banco pra casos de consulta antiga".
    Busca pelo aparelho (vários termos, em qualquer ordem) e, se quiser, só o que valia numa data.
    """
    from datetime import datetime as _dt

    from django.db.models import Q

    from .models import DescontoRenovaHistorico as Historico
    q = (request.GET.get('q') or '').strip()[:120]
    data_txt = (request.GET.get('data') or '').strip()
    try:
        data = _dt.strptime(data_txt, '%Y-%m-%d').date() if data_txt else None
    except ValueError:
        data = None
    qs = Historico.objects.all()
    for termo in q.split():
        qs = qs.filter(Q(modelo__icontains=termo) | Q(nome_comercial__icontains=termo) | Q(fabricante__icontains=termo))
    if data:
        qs = qs.filter(inicio__lte=data, fim__gte=data)
    erro = ''
    try:
        with transaction.atomic():                               # savepoint: sem a tabela, mostra o aviso
            pagina = Paginator(qs.order_by('-fim', '-inicio', 'modelo'), 100).get_page(request.GET.get('pagina'))
            total = pagina.paginator.count
            pagina.object_list = list(pagina.object_list)
    except Exception:                                            # noqa: BLE001 — tabela ainda não criada (antes do migrate)
        logger.warning('Histórico Renova indisponível', exc_info=True)
        pagina, total, erro = None, 0, 'O histórico do Renova ainda não está disponível.'
    from urllib.parse import urlencode
    return render(request, 'auditoria_sap/renova_historico.html', {
        'aba': 'estoque', 'so_estoque': so_estoque(request.user), 'pagina': pagina, 'total': total, 'erro': erro,
        'q': q, 'data': data, 'data_txt': data.isoformat() if data else '', 'hoje': timezone.localdate(),
        'q_atual': urlencode({k: v for k, v in (('q', q), ('data', data.isoformat() if data else '')) if v}),
    })


# Base do pedido no relatório (05/12/2026): o maior entre a venda dos últimos 30 dias e a média mensal
# dos 90 dias — um mês fraco não zera o pedido de quem vende bem, e um mês forte puxa o pedido para cima.
def _base_do_mes(v30, v90):
    import math
    return max(v30 or 0, math.ceil((v90 or 0) / 3))


def _adabas_por_centro():
    """{centro SAP: código ADABAS} a partir do cadastro de setores (o setor casado pelo nome da loja)."""
    from users.models import Sector
    saida = {}
    for nome, codigo in Sector.objects.exclude(adabas='').values_list('name', 'adabas'):
        centro = est.centro_da_loja(nome)
        if centro and centro not in saida:
            saida[centro] = codigo.strip()
    return saida


@login_required
@so_quem_ve_estoque
def estoque_reposicao_relatorio(request):
    """Excel do que pedir para cada loja, pelas vendas de 30 e 90 dias (05/12/2026).

    Pedido: no card "Saúde da reposição", "fazer um botão no qual ele gera um relatório do que pedir pra
    cada loja de acordo com a quantidade vendida nos últimos 30 e 90 dias". Pedir = (o maior entre a venda
    de 30 dias e a média mensal dos 90 dias) − (livre + em trânsito). Uma aba de resumo, uma com a rede
    toda e uma por loja; vale a loja, a categoria e o produto escolhidos na tela.
    """
    import io
    import re as _re

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    try:
        foto = est.fotografia()
    except SapIndisponivel as exc:
        messages.error(request, f'Estoque SAP indisponível agora: {exc}')
        return redirect('auditoria_sap:estoque')
    if foto.get('vendas') is None:
        messages.error(request, 'Sem as vendas do Vivo GO agora: não dá para montar o pedido.')
        return redirect('auditoria_sap:estoque')
    filtros = _filtros(request, foto)
    rotulos = {chave: rotulo for chave, rotulo, _c, _d in SAUDE}
    linhas = []
    for l in est.reposicao(foto, filtros['loja'] or None, busca=filtros['q'], categoria=filtros['categoria']):
        base = _base_do_mes(l['v30'], l['v90'])
        pedir = max(0, int(-(-(base - l['estoque']) // 1)))
        if pedir <= 0:
            continue
        b = l['buscar_em']
        linhas.append({**l, 'base': base, 'pedir': pedir, 'media90': round((l['v90'] or 0) / 3, 1),
                       'buscar': (f"{b['nome']} ({b['sobra']} sobrando" + (f", {b['km']:.0f} km)" if b.get('km') is not None else ')'))
                       if b else ''})
    ordem = {'critico': 0, 'ruptura': 1, 'insuficiente': 2, 'ok': 3}
    linhas.sort(key=lambda l: (l['loja'], ordem.get(l['situacao'], 9), -l['pedir'], l['produto']['nome']))

    wb = Workbook()
    cab_fonte, cab_fundo = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='0369A1')
    cores = {'critico': 'FEE2E2', 'ruptura': 'FCE7F3', 'insuficiente': 'FFEDD5'}

    def cabecalho(ws, nomes, larguras):
        ws.append(nomes)
        for i, largura in enumerate(larguras, start=1):
            c = ws.cell(row=ws.max_row, column=i)
            c.font, c.fill = cab_fonte, cab_fundo
            c.alignment = Alignment(vertical='center', wrap_text=True)
            ws.column_dimensions[get_column_letter(i)].width = largura
        # Por texto: ws.cell() criaria a linha de baixo vazia e os dados começariam uma linha depois.
        ws.freeze_panes = f'A{ws.max_row + 1}'

    colunas = ['Produto', 'Cor', 'Material', 'Categoria', 'Situação', 'Vendas 30 dias', 'Vendas 90 dias',
               'Média mês (90 d)', 'Base do mês', 'Livre', 'Em trânsito', 'PEDIR', 'Pode buscar antes em']
    larguras = [42, 14, 12, 16, 13, 10, 10, 11, 10, 8, 10, 9, 36]

    def linha_produto(l):
        p = l['produto']
        return [p['nome'], p.get('cor', ''), p['material'], p.get('categoria', ''), rotulos.get(l['situacao'], l['situacao']),
                l['v30'], l['v90'], l['media90'], l['base'], l['livre'], l['transito'], l['pedir'], l['buscar']]

    def pintar(ws, linha_n, situacao, col_situacao, col_pedir):
        if situacao in cores:
            ws.cell(row=linha_n, column=col_situacao).fill = PatternFill('solid', fgColor=cores[situacao])
        ws.cell(row=linha_n, column=col_pedir).font = Font(bold=True)

    # ADABAS da loja (09/12/2026), do cadastro de setores: pedido "add uma coluna com adabas aqui onde
    # exporto o pedido (puxar de setores)". O setor é casado com o centro SAP pelo nome (centro_da_loja).
    adabas = _adabas_por_centro()

    # Resumo
    ws = wb.active
    ws.title = 'Resumo'
    agora = timezone.localtime()
    ws.append([f'Pedido sugerido por loja · {agora:%d/%m/%Y %H:%M}'])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append(['Pedir = o maior entre a venda dos últimos 30 dias e a média mensal dos 90 dias, menos o livre e o '
               'que está em trânsito. "Pode buscar antes em": loja perto com sobra (transferência antes do pedido).'])
    ws['A2'].alignment = Alignment(wrap_text=True)
    ws.merge_cells('A2:F2')
    ws.row_dimensions[2].height = 45
    filtros_txt = ', '.join(x for x in (est.nome_do_centro(foto, filtros['loja']) if filtros['loja'] else 'Todas as lojas',
                                        filtros['categoria'] and f"categoria {filtros['categoria']}",
                                        filtros['q'] and f"produto {filtros['q']}") if x)
    ws.append([f'Filtro: {filtros_txt}'])
    ws.append([])
    cabecalho(ws, ['Loja', 'ADABAS', 'Produtos a pedir', 'Unidades a pedir', 'Críticos', 'Em ruptura', 'Insuficientes'],
              [34, 16, 14, 14, 10, 11, 12])
    por_loja = {}
    for l in linhas:
        por_loja.setdefault(l['loja'], []).append(l)
    for loja, itens in por_loja.items():
        conta = lambda s: sum(1 for i in itens if i['situacao'] == s)  # noqa: E731
        ws.append([loja, adabas.get(itens[0]['centro'], ''), len(itens), sum(i['pedir'] for i in itens),
                   conta('critico'), conta('ruptura'), conta('insuficiente')])
    ws.append(['TOTAL', '', len(linhas), sum(l['pedir'] for l in linhas)])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)

    # A rede toda (uma linha por loja × produto)
    if len(por_loja) > 1:
        ws = wb.create_sheet('Todas as lojas')
        cabecalho(ws, ['Loja', 'ADABAS'] + colunas, [26, 16] + larguras)
        for l in linhas:
            ws.append([l['loja'], adabas.get(l['centro'], '')] + linha_produto(l))
            pintar(ws, ws.max_row, l['situacao'], 7, 14)
        ws.auto_filter.ref = ws.dimensions

    usados = set()
    for loja, itens in por_loja.items():
        nome = _re.sub(r'[\\/*?:\[\]]', ' ', loja)[:28].strip() or 'Loja'
        base_nome, n = nome, 2
        while nome.lower() in usados:
            nome, n = f'{base_nome[:25]} {n}', n + 1
        usados.add(nome.lower())
        ws = wb.create_sheet(nome)
        cabecalho(ws, ['ADABAS'] + colunas, [16] + larguras)
        codigo = adabas.get(itens[0]['centro'], '')
        for l in itens:
            ws.append([codigo] + linha_produto(l))
            pintar(ws, ws.max_row, l['situacao'], 6, 13)
        ws.append([])
        ws.append(['Total a pedir'] + [''] * 11 + [sum(i['pedir'] for i in itens)])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        ws.auto_filter.ref = f'A1:{get_column_letter(len(colunas) + 1)}{len(itens) + 1}'

    saida = io.BytesIO()
    wb.save(saida)
    sufixo = _re.sub(r'[^A-Za-z0-9]+', '-', est.nome_do_centro(foto, filtros['loja'])).strip('-') if filtros['loja'] else 'todas-as-lojas'
    resposta = HttpResponse(saida.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="pedido-reposicao-{sufixo}-{agora:%Y%m%d}.xlsx"'
    return resposta


@login_required
@so_quem_ve_estoque
def estoque_sugestoes(request, lp=False):
    """O campo Produto se autopreenche (25/11/2026): até 12 produtos que batem com o que foi digitado.

    Um por nome (as cores do mesmo aparelho viram uma sugestão só), quem tem mais estoque primeiro."""
    # Com vários produtos na busca ("a; b"), sugere só para o último que está sendo digitado.
    termo = re.split(r'[;,]', (request.GET.get('q') or ''))[-1].strip()[:80]
    if len(termo) < 2:
        return JsonResponse({'ok': True, 'sugestoes': []})
    try:
        foto = est.fotografia(lp=lp)
    except SapIndisponivel:
        return JsonResponse({'ok': True, 'sugestoes': []})
    categoria = (request.GET.get('categoria') or '').strip()
    vistos, saida = {}, []
    for linha in est.catalogo(foto, busca=termo, categoria=categoria):
        p = linha['produto']
        chave = est._sem_acento(p['nome'])
        if chave in vistos:
            item = vistos[chave]
            item['livre'] += int(linha['livre'])
            if p['cor'] and p['cor'] not in item['cores']:
                item['cores'].append(p['cor'])
            continue
        if len(saida) >= 12:
            continue
        item = {'nome': p['nome'], 'categoria': p['categoria'], 'fabricante': p['fabricante'],
                'cores': [p['cor']] if p['cor'] else [], 'livre': int(linha['livre'])}
        vistos[chave] = item
        saida.append(item)
    return JsonResponse({'ok': True, 'sugestoes': saida})


@login_required
@so_quem_ve_estoque
def estoque_unidades(request, lp=False):
    """A gaveta: as unidades de uma loja e um material (disponível ou em trânsito)."""
    try:
        foto = est.fotografia(lp=lp)
    except SapIndisponivel as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=503)
    centro = (request.GET.get('centro') or '').strip().upper()
    material = (request.GET.get('material') or '').strip().upper()
    modo = 'transito' if request.GET.get('modo') == 'transito' else 'disponivel'
    minha = (request.GET.get('minha') or '').strip().upper()
    if centro not in est.centros_da_foto(foto) or not material:
        return JsonResponse({'ok': False, 'erro': 'Loja ou produto inválido.'}, status=400)
    unidades = est.unidades_de(foto, centro, material, modo=modo)
    qtd = est.em_transito(foto, centro, material) if modo == 'transito' else est.livre_para_venda(foto, centro, material)
    km = None
    if minha and minha != centro:
        km = est.distancia_km(est.POR_CENTRO.get(minha), est.POR_CENTRO.get(centro))
    p = est.produto(foto, material)
    return JsonResponse({
        'ok': True,
        'modo': modo,
        'loja': est.nome_do_centro(foto, centro),
        'centro': centro,
        'cor': cor_da_loja(centro),
        'km': round(km) if km is not None else None,
        'produto': {k: p[k] for k in ('nome', 'cor', 'material', 'categoria', 'descricao_sap')},
        'preco': preco_do_material(material, p['nome']),
        'renova': _renova_para_json(p.get('renova'), preco_do_material(material, p['nome'])),
        'renova_historico': _historico_renova_json(p['nome']),
        'quantidade': int(qtd),
        'sem_serial': max(0, int(qtd) - len(unidades)),
        'unidades': [{
            'serial': u['serial'], 'deposito': u['deposito'], 'deposito_nome': u['deposito_nome'],
            'status': ' '.join(x for x in (u['status_sistema'], u['status_usuario']) if x),
            'desde': u['desde'].strftime('%d/%m/%Y') if u['desde'] else '', 'dias': u['dias'],
        } for u in unidades],
    })


# ── Estoque LP (26/11/2026): a mesma tela e as mesmas gavetas, com a fotografia só do LP ──
estoque_lp = gzip_page(login_required(so_quem_ve_lp(estoque.__wrapped__.__wrapped__.__wrapped__)))
estoque_lp_produto = login_required(so_quem_ve_lp(estoque_produto.__wrapped__.__wrapped__))
estoque_lp_sugestoes = login_required(so_quem_ve_lp(estoque_sugestoes.__wrapped__.__wrapped__))
estoque_lp_unidades = login_required(so_quem_ve_lp(estoque_unidades.__wrapped__.__wrapped__))
