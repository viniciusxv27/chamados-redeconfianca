"""Os blocos da abertura de /vendas/ (29/12/2026).

Pedido: serviços e produtos no desenho do slide de metas, abrindo por tipo; "invés de longe da meta, usar os dados como
oportunidade", com as ofertas e os argumentos; no lugar dos quatro números de antes, o pior pilar da pessoa, as vendas do
D-1 e as novidades; BSC com a posição da pessoa e os que estão em volta; e a projeção de comissão no lugar do ticket médio.

As contas são as do Painel Diário (``painel``, ``indicadores``), a comissão é a do Simulador e as ofertas e os argumentos
são os que a Vivo publicou (``ofertas``). Aqui só se decide de quem é o número (o recorte de ``equipe``) e o que se mostra.
O layout por nível está em ``layout_inicio`` e o quadro principal, que passa sozinho, em ``vinheta``. Um bloco que falha some
sozinho: a tela de vendas abre.
"""
import logging
from collections import Counter
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from . import indicadores as ind
from . import layout_inicio as lay
from . import meu_resultado as mr
from . import painel as pn
from . import vinheta as vin
from .consultor_inicio import _nome as nome_de_gente
from .consultor_inicio import _ranking
from .indicadores import EM_QTD, ICONE, PILARES, PRODUTOS, ROTULO, SERVICOS, Recorte, cor, lojas, mes_rotulo, somar
from .painel_ui import brl, iniciais, num, pct, val, var

logger = logging.getLogger(__name__)
PAPEL = {mr.CN: lay.CONSULTOR, mr.GERENTE: lay.GERENTE, mr.COORDENADOR: lay.COORDENADOR, mr.REDE: lay.REDE}
VIZINHOS = 5          # linhas da tabela de BSC em volta da pessoa
VENDAS_D1 = 40        # vendas do D-1 que abrem na tela; o resto abre na lista
CLIENTES = 4          # clientes para oferecer, por pilar


# ---------------------------------------------------------------------------
# Pilar por tipo
# ---------------------------------------------------------------------------
# {pilar: [(tipo, subpilares, soma na meta)]}. A Banda Larga B2B sai da Alta Banda Larga e da Portabilidade para os tipos
# somarem o pilar sem contar duas vezes.
B2B = 'Banda Larga B2B'
TIPOS = {
    'movel': [('Pós', {'Pós'}, True), ('Controle', {'Controle'}, True), ('Outros', {'Empresas', 'Casa 5G', 'Fixa (interior)'}, True)],
    'fixa': [('Alta Banda Larga', {'Alta BL'}, True), ('Portabilidade Fixa', {'Portabilidade'}, True), ('Alta TV', {'Alta TV'}, True),
             ('Alta Fixo', {'Alta Fixo'}, False), ('Upgrade Fixa', {'Upgrade'}, False), (B2B, set(), True)],
    'seguros': [('Seguro residencial', {'Residencial'}, True), ('Seguro celular', {'Celular'}, True)],
    'smartphone': [('Aparelhos', {'Smartphone'}, True), ('SIM Card', {'SIM Card'}, True)],
    'essenciais': [('Película', {'Película'}, True), ('Outros', {'Capa', 'Alça', 'Carregadores', 'Outros'}, True)],
}
DO_SUB = {(p, s): nome for p, tipos in TIPOS.items() for nome, subs, _m in tipos for s in subs}
SOBRA = {'movel': 'Outros'}       # só aparece quando tem venda


def tipo_de(f):
    """O tipo do item dentro do pilar, ou ``None`` se o pilar não abre por tipo."""
    if f['pilar'] == 'fixa' and 'bl_b2b' in f['micros']:
        return B2B
    return DO_SUB.get((f['pilar'], f['sub']))


def _comparado(p, agora, antes):
    """``vinheta.contra`` com a base na unidade do pilar (na Fixa, a quantidade)."""
    return {**vin.contra(agora, antes), 'antes': val(p, antes)}


def _tipos(ctx, p):
    if p not in TIPOS:
        return []

    def soma(fs):
        return somar((f for f in fs if f['pilar'] == p), tipo_de)
    mes, d1, ant, ano = soma(ctx.fs_mes), soma(ctx.fs_d1), soma(ctx.fs_ant), soma(ctx.fs_ano)
    qtd = p in EM_QTD

    def real(s, nome):       # na Fixa conta o item (o fixo e o upgrade têm quantidade zero na meta); nos outros, R$
        return (s[nome]['n'] if qtd else s[nome]['valor']) if nome in s else 0
    total = sum(real(mes, nome) for nome, _s, conta in TIPOS[p] if conta) or 0
    saida = []
    for nome, _subs, conta in TIPOS[p]:
        r, a, n = real(mes, nome), real(ant, nome), mes[nome]['n'] if nome in mes else 0
        if SOBRA.get(p) == nome and not r and not a:
            continue
        dec = ctx.cal.decorridos
        saida.append({
            'rot': nome, 'real': val(p, r), 'n': n, 'qtd': qtd, 'receita': brl(mes[nome]['valor']) if qtd and nome in mes else '',
            'fatia': round(r / total * 100) if total and conta else 0, 'conta': conta, 'ontem': val(p, real(d1, nome)),
            'proj': val(p, round(r / dec * ctx.cal.total) if qtd and dec else (r / dec * ctx.cal.total if dec else r)),
            'antes': val(p, a), 'var': var(r / a - 1) if a else ('novo' if r else '—'), 'ano': _comparado(p, r, real(ano, nome)),
            'sobe': bool(r > a), 'cai': bool(a and r < a), '_real': r, '_ant': a})
    return saida


# ---------------------------------------------------------------------------
# Oportunidades: o que os dados mostram que dá para vender
# ---------------------------------------------------------------------------
def _movel_da_pessoa(f):
    return f['pilar'] == 'movel' and f['sub'] in ('Pós', 'Controle')


# {pilar: (quem já comprou, o que falta oferecer, "levaram …", "sem …")}
CRUZA = {
    'movel': (pn.e_aparelho, lambda f: f['pilar'] == 'movel', 'levaram smartphone', 'plano móvel'),
    'fixa': (_movel_da_pessoa, lambda f: f['pilar'] == 'fixa', 'ativaram Pós ou Controle', 'Fixa'),
    'seguros': (pn.e_aparelho, lambda f: f['pilar'] == 'seguros' and f['sub'] == 'Celular', 'levaram smartphone', 'seguro celular'),
    'sva': (_movel_da_pessoa, lambda f: f['pilar'] == 'sva', 'ativaram Pós ou Controle', 'SVA'),
    'smartphone': (_movel_da_pessoa, pn.e_aparelho, 'ativaram Pós ou Controle', 'smartphone'),
    'eletronicos': (pn.e_aparelho, lambda f: f['pilar'] == 'eletronicos', 'levaram smartphone', 'eletrônico'),
    'essenciais': (pn.e_aparelho, lambda f: f['pilar'] == 'essenciais' and f['sub'] == 'Película', 'levaram smartphone', 'película'),
}


def _cruzar(fs, p):
    """(clientes que já compraram a base, os que levaram também o pilar, {cliente que falta: última venda da base}) no mês."""
    base, tem = {}, set()
    e_base, e_alvo = CRUZA[p][:2]
    for f in fs:
        quem = f['cli'] or ('v', f['venda'])
        if e_base(f):
            base[quem] = max(base.get(quem, 0), f['venda'])
        if e_alvo(f):
            tem.add(quem)
    return len(base), sum(1 for q in base if q in tem), {q: v for q, v in base.items() if q not in tem}


def _taxas_da_rede(ref):
    """{pilar: parte dos clientes da base que levou também o pilar} da rede no mês."""
    def fazer():
        fs = ind.fatos(ref.replace(day=1), ref)
        saida = {}
        for p in CRUZA:
            n, com, _falta = _cruzar(fs, p)
            saida[p] = com / n if n else None
        return saida
    return ind._guardado(f'cruza_rede:{ref}', fazer)


def _plural(n, um, varios):
    return um if n == 1 else varios


def _oportunidades(ctx, p, c, tipos, cruz, rede, eu):
    """[{ic, forte, txt}]: frases curtas, cada uma com o número de onde saiu."""
    o = []
    if c['meta']:
        if c['falta'] > 0:
            r = ctx.cal.restantes
            quando = (f'vender {val(p, c["gap_min"])} por dia nos {r} dias úteis que restam fecha a meta' if r > 1 else 'falta 1 dia útil no mês' if r
                      else 'hoje é o último dia útil do mês')
            o.append({'ic': 'fa-bullseye', 'forte': f'{val(p, c["falta"])} para a meta do mês', 'txt': quando})
        else:
            o.append({'ic': 'fa-circle-check', 'forte': 'Meta do mês batida', 'txt': f'com {val(p, c["real"] - c["meta"])} a mais; o que vier agora é acelerador'
                      if c['real'] > c['meta'] else 'o que vier agora passa da meta'})
    n, com, falta = cruz
    if falta:
        _b, _a, levou, sem = CRUZA[p]
        taxa, da_rede = com / n, rede.get(p)
        txt = f'de {n} {_plural(n, "cliente", "clientes")} que {levou if n != 1 else levou.replace("levaram", "levou").replace("ativaram", "ativou")} no mês'
        if da_rede is not None and not ctx.rec.vazio:
            txt += f'. {"Você vende junto" if eu else "Vendido junto"} em {pct(taxa)}; na rede, {pct(da_rede)}'
        else:
            txt += f'. Vendido junto em {pct(taxa)}'
        o.append({'ic': 'fa-user-plus', 'forte': f'{len(falta)} {_plural(len(falta), "cliente", "clientes")} sem {sem}', 'txt': txt})
    caiu = max((t for t in tipos if t['cai'] and t['conta']), key=lambda t: t['_ant'] - t['_real'], default=None)
    if caiu:
        o.append({'ic': 'fa-arrow-trend-up', 'forte': f'{caiu["rot"]}: {val(p, caiu["_ant"] - caiu["_real"])} para voltar ao mês passado',
                  'txt': f'{caiu["real"]} agora contra {caiu["antes"]} até {ctx.ant:%d/%m}'})
    return o


def _cartao(ctx, p, c, cruz, rede, ofertas, argumentos, eu):
    meta, batida = c['meta'], bool(c['meta']) and c['falta'] <= 0
    d1 = ctx.d1_por_pilar.get(p, 0)
    tipos = _tipos(ctx, p)
    n = len(cruz[2])
    return {
        'p': p, 'rot': ROTULO[p], 'ic': ICONE.get(p, 'fa-circle'), 'sem_meta': not meta, 'batida': batida,
        # Atingimento até a data e projeção do mês são a mesma conta: vendido ÷ a meta dos dias úteis que já passaram.
        'ating': pct(c['ating_ate'], 1), 'cor': cor(c['ating_ate']), 'larg': round(min(1, c['ating_mes'] or 0) * 100, 1),
        'meta': val(p, meta), 'real': val(p, c['real']), 'real_pct': pct(c['ating_mes']) if meta else '',
        'falta': val(p, c['falta']), 'meta_dia': val(p, c['gap_min']), 'ontem': val(p, d1),
        'ontem_cor': ('ok' if d1 >= c['gap_min'] else 'ruim') if meta else '', 'proj': val(p, c['proj']),
        'selo': f'{n} {_plural(n, "oportunidade", "oportunidades")}' if n else 'Ver oportunidades',
        'mxm': _comparado(p, c['real'], ind.real_de(ctx.somas_ant.get(p, ind.VAZIO), p)),
        'axa': _comparado(p, c['real'], ind.real_de(ctx.somas_ano.get(p, ind.VAZIO), p)),
        'tipos': tipos, 'oportunidades': _oportunidades(ctx, p, c, tipos, cruz, rede, eu), 'clientes': [],
        'ofertas': ofertas.get(p, []), 'argumentos': argumentos.get(p, []), '_c': c, '_faltam': cruz[2]}


def _clientes(user, cartoes):
    """Os últimos clientes de cada oportunidade, só das vendas que a pessoa pode abrir (uma consulta para todos os pilares)."""
    from .models import Venda
    from .permissions import vendas_do_usuario
    ultimas = {c['p']: sorted(c['_faltam'].values(), reverse=True)[:CLIENTES] for c in cartoes}
    ids = {v for x in ultimas.values() for v in x}
    if not ids:
        return
    achadas = {v['pk']: v for v in vendas_do_usuario(user, Venda.objects.filter(pk__in=ids)).values('pk', 'cliente_nome', 'data_venda', 'vendedor__first_name')}
    for c in cartoes:
        c['clientes'] = [{'pk': v, 'nome': nome_de_gente((achadas[v]['cliente_nome'] or 'Sem nome').upper()),
                          'dia': timezone.localtime(achadas[v]['data_venda']), 'vend': (achadas[v]['vendedor__first_name'] or '').title()}
                         for v in ultimas[c['p']] if v in achadas]


def pilares(user, ctx, eu):
    """{pilar: cartão} dos sete pilares no recorte, com tipos, oportunidades, ofertas e argumentos."""
    from . import ofertas as of
    try:
        ofertas, argumentos = of.por_pilar(ctx.hoje), of.argumentos(ctx.hoje)
    except Exception:  # noqa: BLE001 — sem o Conteúdos Vivo o cartão sai com os números
        logger.exception('Ofertas e argumentos da Vivo não leram em /vendas/')
        ofertas, argumentos = {}, {}
    ctx.d1_por_pilar = {p: ind.real_de(s, p) for p, s in somar(ctx.fs_d1).items()}
    rede, total = _taxas_da_rede(ctx.ref), ctx.total()
    L = lojas()
    sem_fibra = ctx.lojas_rec and all(L.get(k, {}).get('sem_fibra') for k in ctx.lojas_rec)
    cartoes = []
    for p, _rot in PILARES:
        # Loja do interior não vende fibra: não há a quem oferecer.
        cruz = (0, 0, {}) if p == 'fixa' and sem_fibra else _cruzar(ctx.fs_mes, p)
        cartoes.append(_cartao(ctx, p, total[p], cruz, rede, ofertas, argumentos, eu))
    try:
        _clientes(user, cartoes)
    except Exception:  # noqa: BLE001 — idem
        logger.exception('Clientes das oportunidades não leram em /vendas/')
    return {c['p']: c for c in cartoes}


def pior_pilar(cartoes):
    """O pilar com meta mais longe dela no ritmo de hoje, ou ``None`` sem meta no mês."""
    com_meta = [c for c in cartoes.values() if not c['sem_meta']]
    return min(com_meta, key=lambda c: c['_c']['proj_pct'] or 0) if com_meta else None


# ---------------------------------------------------------------------------
# D-1 e novidades
# ---------------------------------------------------------------------------
SITUACAO_D1 = {'DIVERGENTE': ('Divergente', 'ruim', 0), 'CONTESTADA': ('Correção desfeita', 'info', 1), 'PENDENTE': ('Pendente', 'atencao', 2),
               'CONFORME': ('Conforme', 'ok', 3)}


def d1(user, escolha, ctx):
    """As vendas do dia anterior que a Auditoria D-1 conferiu ou vai conferir, no recorte. Na segunda entram sábado e domingo."""
    from .d1 import PARTES, receita_venda, situacao_geral, situacoes_da_venda
    from .models import Venda
    from .permissions import vendas_do_usuario
    de, ate = ctx.d1, ctx.hoje - timedelta(days=1)
    qs = vendas_do_usuario(user, Venda.objects.do_portal().filter(data_venda__date__gte=de, data_venda__date__lte=ate)).filter(escolha.q)
    todas, partes = [], {}
    for v in qs.prefetch_related('produtos', 'servicos', 'verificacoes_d1'):
        partes[v.pk] = situacoes_da_venda(v)
        st = situacao_geral(partes[v.pk].values())
        todas.append((SITUACAO_D1[st][2], -v.data_venda.timestamp(), v.pk, st))
    todas.sort()
    conta = {k: sum(1 for x in todas if x[3] == k) for k in SITUACAO_D1}
    mostra = {x[2]: x[3] for x in todas[:VENDAS_D1]}
    achadas = Venda.objects.filter(pk__in=mostra).select_related('loja', 'vendedor').prefetch_related('produtos', 'servicos')
    por_pk = {v.pk: v for v in achadas}
    linhas = []
    for pk, st in mostra.items():
        v = por_pk[pk]
        itens = [s.plano_novo or s.servico for s in v.servicos.all()] + [x.nome_produto for x in v.produtos.all()]
        linhas.append({'pk': pk, 'quando': timezone.localtime(v.data_venda), 'cliente': nome_de_gente((v.cliente_nome or 'Sem cliente').upper()),
                       'vend': nome_de_gente(v.vendedor.get_full_name().upper()) if v.vendedor else '', 'loja': v.loja.name if v.loja_id else v.pdv_nome,
                       'itens': ', '.join(i for i in itens if i), 'valor': brl(receita_venda(v)), 'rot': SITUACAO_D1[st][0], 'cor': SITUACAO_D1[st][1],
                       # Serviço e produto na mesma venda: uma situação para cada.
                       'partes': [{'nome': PARTES[p], 'rot': SITUACAO_D1[s][0], 'cor': SITUACAO_D1[s][1]} for p, s in partes[pk].items()]
                       if len(partes[pk]) > 1 else []})
    resumo = [{'rot': SITUACAO_D1[k][0], 'cor': SITUACAO_D1[k][1], 'n': n} for k, n in conta.items() if n]
    return {'n': len(todas), 'de': de, 'ate': ate, 'um_dia': de == ate, 'linhas': linhas, 'mais': len(todas) - len(linhas), 'resumo': resumo,
            'divergentes': conta['DIVERGENTE']}


def novidades(user):
    """As últimas matérias do Conteúdos Vivo; o número de não lidas é o do menu (``novidades_nao_lidas``)."""
    from assistente.models import Novidade, RoboConteudo
    from assistente.robo_conteudos import novidades_visiveis
    itens = []
    for n in novidades_visiveis(user).filter(item__robo__fonte=RoboConteudo.CONTEUDOS_VIVO).exclude(tipo=Novidade.ENCERRADO)[:6]:
        itens.append({'titulo': n.titulo, 'tipo': n.get_tipo_display(), 'novo': n.tipo == Novidade.NOVO, 'secao': n.secao, 'quando': n.publicada_em,
                      'url': reverse('assistente:novidade', args=[n.pk])})
    return {'itens': itens, 'url': reverse('assistente:novidades')}


# ---------------------------------------------------------------------------
# BSC: a posição e quem está em volta
# ---------------------------------------------------------------------------
def pesos(fibra):
    return ind.PESOS_COM_FIBRA if fibra else ind.PESOS_SEM_FIBRA


def _projecao_curta(p, c):
    """A projeção do mês do pilar no recorte de quem olha, para caber na coluna: "4,7 mi", "230 mil", "845"; na Fixa, a quantidade."""
    v = c['proj']
    if p in EM_QTD or v < 1000:
        return num(v, 0)
    return f'{num(v / 1e6, 1)} mi' if v >= 999500 else f'{num(v / 1000, 1 if v < 9950 else 0)} mil'


def _bsc(ctx, nivel, meus, dono):
    """``meus``: as chaves da pessoa no ranking da rede. Uma chave: ela no meio dos vizinhos; várias (a carteira): só elas;
    nenhuma: os primeiros."""
    from .desempenho_indicadores import _posicoes, posicao
    rk = _posicoes(ctx, nivel)
    if not rk:
        return {'linhas': [], 'nivel': nivel}
    rede = pn.Ctx(ctx.ref, Recorte(), hoje=ctx.hoje)
    pontos = [round(r[2], 1) for r in rk]
    lugar = {r[0]: 1 + sum(1 for x in pontos if x > round(r[2], 1)) for r in rk}
    indices = [i for i, r in enumerate(rk) if r[0] in meus]
    if len(indices) == 1:
        ini = max(0, min(indices[0] - VIZINHOS // 2, len(rk) - VIZINHOS))
        mostra = rk[ini:ini + VIZINHOS]
    elif indices:
        mostra = [rk[i] for i in indices][:8]
    else:
        mostra = rk[:VIZINHOS]
    L = lojas()
    fotos = ind.fotos_das_lojas() if nivel == 'loja' else {}
    chefes = ind.coordenadores() if nivel == 'coordenacao' else {}
    linhas = []
    for chave, _loja, pont, na_meta, eleg, de, proj, fibra in mostra:
        if nivel == 'cn':
            i = rede.cn_info.get(chave, {})
            nome, sub, foto = nome_de_gente(i.get('nome', '—')), i.get('loja_nome', ''), i.get('foto', '')
        elif nivel == 'loja':
            x = L.get(chave, {})
            nome, sub, foto = nome_de_gente(x.get('nome', '—')), nome_de_gente(x.get('coord', '')), fotos.get(chave, '')
        else:
            chefe = chefes.get(chave, {})
            nome, sub, foto = nome_de_gente(str(chave)), nome_de_gente(chefe.get('nome', '')), chefe.get('foto', '')
        linhas.append({'pos': lugar[chave], 'nome': nome, 'sub': sub, 'foto': foto, 'ini': iniciais(nome), 'pont': num(pont, 1), 'eleg': eleg,
                       'larg': round(min(100, max(0, pont)), 1), 'pilares': f'{na_meta}/{de}', 'eu': chave in meus,
                       # 29/12/2026: a projeção do mês de cada pilar, em % da meta, e o peso dele na pontuação de quem está na linha
                       'proj': [{'rot': rot, 'v': pct(proj[p]) if pesos(fibra)[p] and proj[p] is not None else '—', 'cor': cor(proj[p]) if pesos(fibra)[p] else '',
                                 'peso': pesos(fibra)[p]} for p, rot in PILARES], 'fibra': fibra})
    saida = {'nivel': nivel, 'linhas': linhas, 'de': len(rk), 'pos': 0, 'dono': dono, 'varias': len(indices) > 1, 'mais': len(indices) - len(linhas) if len(indices) > 1 else 0}
    saida['recorte'] = nome_de_gente(ctx.rec.rotulo())
    tipos = {x['fibra'] for x in linhas}
    total = ctx.total()
    saida['pilares'] = [{'p': p, 'rot': rot, 'curto': vin.CURTO.get(p, rot), 'ic': ICONE.get(p, 'fa-circle'), 'peso': pesos(True)[p],
                         'peso_sem': pesos(False)[p] if False in tipos else None, 'minha': _projecao_curta(p, total[p])} for p, rot in PILARES]
    if len(indices) == 1:
        eu = rk[indices[0]]
        pos, pos_loja, de_loja = posicao(rk, eu[0])
        acima = min((x for x in pontos if x > round(eu[2], 1)), default=None)
        saida.update(pos=pos, pos_loja=pos_loja if nivel == 'cn' else 0, de_loja=de_loja,
                     subir=num(acima - round(eu[2], 1), 1) if acima is not None else '')
    return saida


# ---------------------------------------------------------------------------
# Comissão: o cartão que abre o Simulador
# ---------------------------------------------------------------------------
def comissao(user, papel, rec):
    """A projeção do mês, pela mesma conta da tabela do Simulador. SUPERADMIN: a soma da rede. Com um consultor escolhido no
    filtro, a dele, se o Simulador já deixa quem olha ver essa linha."""
    from simulator.tabela import get_tabela_dataset

    from .projecao_comissao import linhas_visiveis
    url = reverse('simulator:dashboard')
    base = {'url': url, 'valor': '—', 'sub': '', 'rot': 'Projeção de comissão'}
    ds = get_tabela_dataset()
    if ds['status'] != 'ready':
        return {**base, 'sub': 'sendo calculada, um ou dois minutos'}
    if papel == mr.REDE:
        linhas = [r for r in ds['rows'] if r['has_data']]
        if not linhas:
            return {**base, 'sub': 'sem comissão no Simulador'}
        return {**base, 'valor': brl(sum(float(r['projecao'] or 0) for r in linhas)), 'sub': f'soma da rede · {len(linhas)} pessoas'}
    alvo = rec.cn or user.pk
    linha = next((r for r in (ds['rows'] if alvo == user.pk else linhas_visiveis(user) or []) if r['id'] == alvo and r['has_data']), None)
    if linha is None:
        return {**base, 'sub': 'o Simulador ainda não tem a sua' if alvo == user.pk else 'sem comissão no Simulador'}
    if alvo != user.pk:
        base['url'] = f'{url}?user_id={alvo}'
    garantido, projecao = float(linha['realizado'] or 0), float(linha['projecao'] or 0)
    de_quem = '' if alvo == user.pk else nome_de_gente(linha['name'].upper())
    return {**base, 'valor': brl(projecao), 'sub': f'{brl(garantido)} já garantidos' + (f' · {de_quem}' if de_quem else ''),
            'visao': 'projeção do mês' + (f' · {de_quem}' if de_quem else '')}      # na visão do quadro, sem o garantido (29/12/2026)


# ---------------------------------------------------------------------------
# A tela
# ---------------------------------------------------------------------------
def _setor(user, papel, rec):
    if papel == mr.GERENTE:
        return lojas().get(rec.loja, {}).get('setor_id') or user.sector_id
    return user.sector_id if papel == mr.CN else None


def _em_linhas(blocos):
    """Cada bloco com quantas das 6 colunas ocupa: três pequenos por linha; se sobrarem dois ou um, eles crescem."""
    saida, fila = [], []

    def fecha():
        for b in fila:
            saida.append({**b, 'span': 6 // len(fila), 'linha': len(fila)})
        fila.clear()
    for b in blocos:
        if b['tamanho'] == lay.INTEIRO:
            fecha()
            saida.append({**b, 'span': 6, 'linha': 1})
            continue
        fila.append(b)
        if len(fila) == 3:
            fecha()
    fecha()
    return saida


def montar(user, hoje, escolha):
    """O que a abertura mostra: o cartão da comissão e os blocos, na ordem e com o que o layout deixa aparecer."""
    papel, base = mr.escopo(user)
    rec = escolha.rec or base
    ctx = pn.Ctx(hoje, rec, hoje=hoje, quem=user)
    eu = rec.cn == user.pk
    guardado = {}

    def seguro(nome, fazer):
        try:
            return fazer()
        except Exception:  # noqa: BLE001 — é um extra; lançar e ver venda não pode parar por ele
            logger.exception('Bloco %s de /vendas/ não montou para o usuário %s', nome, user.pk)
            return None

    def cartoes():
        if 'pilares' not in guardado:
            guardado['pilares'] = pilares(user, ctx, eu)
        return guardado['pilares']

    def meus(nivel):
        if papel == mr.REDE:
            return set()
        if nivel == 'cn':      # quem tem equipe vê os consultores dela
            return {rec.cn or user.pk} if papel == mr.CN or rec.cn else set(ctx.cn_ids)
        chaves = set(rec.lojas()) or ({ctx.cn_info[rec.cn]['loja']} if rec.cn else set())
        if nivel == 'loja':
            return chaves
        # Carteira com uma loja de outra coordenação: vale a coordenação da maioria.
        L = lojas()
        return {c for c, _n in Counter(L[k]['coord'] for k in sorted(chaves) if k in L).most_common(1)}

    def bsc(nivel):
        if nivel not in guardado:
            guardado[nivel] = _bsc(ctx, nivel, meus(nivel), {'cn': 'você' if eu else '', 'loja': 'sua loja', 'coordenacao': 'sua coordenação'}[nivel])
        return guardado[nivel]

    def pilar():
        # Cópia: o cartão também sai em Serviços ou Produtos, e cada painel precisa do próprio id.
        p = pior_pilar(cartoes())
        return {'c': p and {**p, 'uid': 'pior'}, 'mes': mes_rotulo(hoje)}

    def cena(quais):
        receita = sum(f['valor'] for f in ctx.fs_mes if f['pilar'] in quais)
        return {'cartoes': [{**cartoes()[p], 'uid': p} for p in quais], 'receita': receita,
                'proj': receita / ctx.cal.decorridos * ctx.cal.total if ctx.cal.decorridos else receita}
    fazer = {
        'pior_pilar': pilar, 'd1': lambda: d1(user, escolha, ctx), 'novidades': lambda: novidades(user),
        'bsc_cn': lambda: bsc('cn'), 'bsc_pdv': lambda: bsc('loja'), 'bsc_coord': lambda: bsc('coordenacao'),
        'ranking_dia': lambda: _ranking(user, hoje),
        'servicos': lambda: cena(SERVICOS), 'produtos': lambda: cena(PRODUTOS),
        'ranking': lambda: True,       # os dados vêm dos números do filtro da tela
    }
    ids = seguro('layout', lambda: lay.visiveis(PAPEL[papel], _setor(user, papel, base), user.pk if papel == mr.COORDENADOR else None)) or []
    com = seguro('comissao', lambda: comissao(user, papel, rec))
    vinheta = vin.montar(user, ctx, papel, escolha, bsc, com, set(lay.blocos_do(PAPEL[papel])) - set(ids), seguro)
    blocos = []
    for i in ids:
        dados = seguro(i, fazer[i])
        if dados is not None:
            _id, nome, desc, ic, tamanho, _p = lay.POR_ID[i]
            blocos.append({'id': i, 'nome': nome, 'desc': desc, 'ic': ic, 'tamanho': tamanho, 'd': dados})
    return {'papel': papel, 'titulo': escolha.rotulo if escolha.valor else mr.TITULO[papel], 'recorte': rec.rotulo(), 'mes': mes_rotulo(hoje), 'hoje': hoje,
            'restantes': ctx.cal.restantes, 'ontem_rot': 'Ontem' if ctx.d1 == hoje - timedelta(days=1) else f'Em {ctx.d1:%d/%m}',
            'tem_meta': ctx.mt['existe'], 'comissao': com, 'inicio_mes': ctx.cal.inicio,
            'vinheta': vinheta, 'comissao_abre': next((v['d'] for v in vinheta if v['k'] == 'comissao'), None),
            'quadros': seguro('quadros', lambda: vin.quadros(ctx, bsc)), 'ids': ids,
            'de_mes': f'{ctx.ant_inicio:%d/%m} a {ctx.ant:%d/%m}', 'de_ano': f'{ctx.ano_inicio:%d/%m} a {ctx.ano:%d/%m/%Y}',
            'blocos': _em_linhas(blocos), 'edita': lay.quem_edita(user) is not None}
