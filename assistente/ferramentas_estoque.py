"""Estoque na Conf.IA, sempre pela visão SAP (24/12/2026).

Pedido: "sempre quando for uma pergunta sobre estoque, sempre puxar da visão SAP e sempre trazer algo nesse teor, falando
sobre possiveis vendas, estoque LP só para super admin". Antes ela lia a tela /sap/estoque/ como texto: não sabia que
046E é Norte Sul, não achava um serial e não dizia nada sobre venda.

Usa as mesmas contas da tela (``auditoria_sap.estoque``): saldo livre e em trânsito da MB52, seriais da IQ09, vendas de
30 e 90 dias do Vivo GO, preço de /vendas/precos/ e voucher Renova. O que é daqui é o recorte e as **possíveis vendas**:

* previsão de 30 dias = o maior entre a venda dos últimos 30 dias e a média mensal dos 90 (a conta do relatório de pedido);
* dá para vender = o menor entre o saldo livre e a previsão; em risco = o que a previsão pede e não há, nem a caminho;
* a conta é por loja e por produto com todas as cores: a cor que sobra cobre a que falta, a loja que sobra não cobre a outra.

O Estoque LP só entra na resposta do SUPERADMIN (na tela, os coordenadores também veem: decisão de 23/12/2026).
"""
import json
import re
from urllib.parse import urlencode

from .comum import Invalido, _normal, _obj, _txt

MAX_PRODUTOS, MAX_LOJAS, MAX_LINHAS = 8, 6, 8
DIAS_PARADO = 60
REDE = {'', 'rede', 'toda', 'todas', 'todos', 'rede toda', 'toda a rede', 'todas as lojas', 'a rede toda', 'geral'}
# Só o aparelho troca de lugar com outro: a capa do iPhone 17 não serve a quem procura a do A57.
SEM_PARECIDO = {'essenciais', 'outros', 'sem categoria'}
_VAZIAS = {'o', 'a', 'os', 'as', 'de', 'do', 'da', 'dos', 'das', 'e', 'em', 'no', 'na', 'um', 'uma', 'para', 'pra', 'com',
           'estoque', 'produto', 'produtos', 'modelo', 'aparelho', 'aparelhos', 'celular', 'celulares', 'loja', 'sap'}
_IGUAIS = {'capinha': 'capa', 'case': 'capa', 'chip': 'sim card', 'simcard': 'sim card', 'cel': 'celular'}
_CATEGORIAS = {'celular': 'smartphone', 'celulares': 'smartphone', 'aparelho': 'smartphone', 'aparelhos': 'smartphone',
               'acessorio': 'essenciais', 'acessorios': 'essenciais'}
_CODIGO = re.compile(r'(?<![A-Z0-9])(?:(\d{3})([A-Z])|([A-Z])(\d{3}))(?![A-Z0-9])')
_INDICE = {}
SEM_VENDAS = 'Sem as vendas do Vivo GO destas lojas: diga só o saldo, sem previsão.'


def _e_superadmin(user):
    from auditoria_sap.permissions import _e_superadmin as regra
    return regra(user)


def _reais(valor):
    return None if valor is None else 'R$ ' + f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _limpo(dados):
    """Sem os campos vazios: menos texto para o Claude ler."""
    return {k: v for k, v in dados.items() if v not in (None, '', [], {})}


# ── a loja ─────────────────────────────────────────────────────────────────
def _achar_centros(foto, texto):
    """Os centros da fotografia que o texto aponta, pelo código (046E, E046) ou pelo nome."""
    from auditoria_sap import estoque as est
    centros = est.centros_da_foto(foto)
    codigo = _CODIGO.search(texto.upper())
    if codigo:
        c = codigo.group(1) + codigo.group(2) if codigo.group(1) else codigo.group(4) + codigo.group(3)
        return [c] if c in centros else []
    direto = est.centro_da_loja(texto)
    if direto in centros:
        return [direto]
    nomes = {c: _normal(est.nome_do_centro(foto, c)) for c in centros}
    exatos = [c for c in centros if nomes[c] == _normal(texto)]
    if exatos:
        return exatos
    partes = [p for p in re.findall(r'\w+', _normal(texto)) if p not in ('loja', 'shopping', 'de', 'do', 'da')]
    return [c for c in centros if partes and all(p in nomes[c].split() for p in partes)]


def _rotulo(foto, centro):
    from auditoria_sap import estoque as est
    return f'{est.nome_do_centro(foto, centro)} ({centro})'


def _escolher_loja(user, texto):
    """(foto, centro ou '', é LP). Sem texto, a loja de quem pergunta; escritório, a rede toda."""
    from auditoria_sap import estoque as est
    foto = est.fotografia()
    texto = ' '.join(str(texto or '').split())
    if not texto:
        setor = getattr(user, 'sector', None)
        centro = est.centro_da_loja(setor.name) if setor else ''
        return foto, centro if centro in est.centros_da_foto(foto) else '', False
    if _normal(texto) in REDE:
        return foto, '', False
    achados = _achar_centros(foto, texto)
    if len(achados) > 1:
        raise Invalido(f'"{texto}" serve para mais de uma loja: ' + ', '.join(_rotulo(foto, c) for c in achados)
                       + '. Pergunte qual delas.')
    if achados:
        return foto, achados[0], False
    lp = est.fotografia(lp=True)
    achados = _achar_centros(lp, texto)
    if achados and not _e_superadmin(user):
        raise Invalido('Essa loja não é da consulta aberta: só o SUPERADMIN vê o estoque dela por aqui.')
    if len(achados) > 1:
        raise Invalido(f'"{texto}" serve para mais de uma loja do Estoque LP: '
                       + ', '.join(_rotulo(lp, c) for c in achados) + '. Pergunte qual delas.')
    if achados:
        return lp, achados[0], True
    raise Invalido(f'Não achei a loja "{texto}" no SAP. Lojas: '
                   + ', '.join(_rotulo(foto, c) for c in est.centros_da_foto(foto)) + '.')


# ── o produto ──────────────────────────────────────────────────────────────
def _arrumar(texto):
    """"256 GB" e "256gb" iguais; acento, maiúscula e espaço duplo não contam."""
    return re.sub(r'(\d)\s+(gb|tb|mb|w|mm)\b', r'\1\2', ' '.join(_normal(texto).replace('\xa0', ' ').split()))


def _indice(foto):
    """{material: texto onde se procura} — refeito quando chega carga nova."""
    from auditoria_sap import estoque as est
    chave = (foto['mb52'], foto['iq09'], foto['hoje'])
    guardado = _INDICE.get(bool(foto.get('lp')))
    if guardado and guardado[0] == chave:
        return guardado[1]
    materiais = ({m for _c, m in foto['saldos']} | {m for _c, m in foto['transito']} | set(foto['catalogo'])
                 | {m for _c, m in (foto['vendas'] or {})})
    indice = {}
    for m in materiais:
        cat = foto['catalogo'].get(m) or {}
        nome = cat.get('nome_comercial') or (foto.get('nomes_vendas') or {}).get(m) or ''
        indice[m] = _arrumar(' '.join((nome, foto['descricoes'].get(m, ''), cat.get('cor', '') or '',
                                       cat.get('fabricante', '') or '')))
    _INDICE[bool(foto.get('lp'))] = (chave, indice)
    est.logger.debug('Conf.IA: índice de estoque com %d materiais', len(indice))
    return indice


def _palavras(busca):
    saida = []
    for p in re.findall(r'[a-z0-9+]+', _arrumar(busca)):
        if p in _VAZIAS:
            continue
        if len(p) > 4 and p.endswith('s') and not p[-2].isdigit():
            p = p[:-1]
        p = _IGUAIS.get(p, p)
        if p not in saida:
            saida.append(p)
    return saida


def _tem(palavra, alvo):
    # Número só vale inteiro: "iphone 1" não é o 17, e "17" não é o 170.
    if palavra.isdigit():
        return re.search(rf'(?<!\d){palavra}(?!\d)', alvo) is not None
    if palavra[-1].isdigit():
        return re.search(rf'{re.escape(palavra)}(?!\d)', alvo) is not None
    return palavra in alvo


def _procurar(foto, busca):
    """(materiais que batem com tudo, parecidos). Vários produtos separados por ";" ou ","."""
    indice = _indice(foto)
    achados, parecidos = [], []
    for termo in re.split(r'[;,]', busca):
        codigo = termo.strip().upper()
        if codigo in indice:
            achados.append(codigo)
            continue
        palavras = _palavras(termo)
        if not palavras:
            continue
        notas = {m: sum(_tem(p, alvo) for p in palavras) for m, alvo in indice.items()}
        exatos = [m for m, n in notas.items() if n == len(palavras)]
        achados += exatos
        if not exatos:
            melhor = max(notas.values(), default=0)
            parecidos += [m for m, n in notas.items() if n and n == melhor]
    return list(dict.fromkeys(achados)), list(dict.fromkeys(parecidos))


def _grupos(foto, materiais):
    """{nome: [produto de cada material]} — as cores do mesmo aparelho são um produto só."""
    from auditoria_sap import estoque as est
    grupos = {}
    for m in materiais:
        p = est.produto(foto, m)
        grupos.setdefault(_arrumar(p['nome']), []).append(p)
    for grupo in grupos.values():                  # nome e categoria saem do código com cadastro, não do que veio só da venda
        grupo.sort(key=lambda p: (not p['tem_cadastro'], p['material']))
    return grupos


# ── as contas ──────────────────────────────────────────────────────────────
def _soma(foto, centros, materiais):
    from auditoria_sap import estoque as est
    livre = sum(est.livre_para_venda(foto, c, m) for c in centros for m in materiais)
    chegando = sum(est.em_transito(foto, c, m) for c in centros for m in materiais)
    return int(livre), int(chegando)


def _vendidos(foto, centros, materiais):
    pares = [(foto['vendas'] or {}).get((c, m), (0, 0)) for c in centros for m in materiais]
    return int(sum(p[0] for p in pares)), int(sum(p[1] for p in pares))


def _contas(foto, centros, materiais):
    """Saldo e possíveis vendas somados loja a loja; ``falta`` = {centro: vendas em risco}."""
    from auditoria_sap.views_estoque import _base_do_mes
    total = dict.fromkeys(('livre', 'chegando', 'v30', 'v90', 'previsao', 'da', 'risco'), 0)
    falta = {}
    for c in centros:
        livre, chegando = _soma(foto, [c], materiais)
        v30, v90 = _vendidos(foto, [c], materiais)
        previsao = int(_base_do_mes(v30, v90))
        risco = max(0, previsao - livre - chegando)
        if risco:
            falta[c] = risco
        for chave, valor in (('livre', livre), ('chegando', chegando), ('v30', v30), ('v90', v90), ('previsao', previsao),
                             ('da', min(livre, previsao)), ('risco', risco)):
            total[chave] += valor
    return {**total, 'falta': falta}


def _lojas_em_falta(foto, falta):
    return [f'{_rotulo(foto, c)}: {n}' for c, n in sorted(falta.items(), key=lambda x: -x[1])[:MAX_LOJAS]]


def _com_precos(foto):
    """A fotografia com a tabela de preços lida uma vez: a cópia é desta pergunta, a original é de todos."""
    from auditoria_sap.views_estoque import indices_de_precos
    return {**foto, 'precos': indices_de_precos()}


def _preco(foto, produtos):
    """(preço de vitrine, o que vai para a resposta) do primeiro material com preço na tabela."""
    from auditoria_sap import views_estoque as tela
    preco = next((x for x in (tela.preco_do_material(p['material'], p['nome'], foto['precos']) for p in produtos) if x), None)
    renova = next((p['renova'] for p in produtos if p.get('renova')), None)
    valor = preco['valor'] if preco else None
    desconto = float(renova['desconto']) if renova and renova.get('desconto') else None
    return valor, _limpo({
        'vitrine': _reais(valor), 'pix': _reais(preco.get('pix')) if preco else None,
        'parcela_21x': _reais(preco.get('parcela21')) if preco else None,
        'renova': _reais(desconto), 'com_renova': _reais(valor - desconto) if valor and desconto else None,
        'tabela_de': preco.get('atualizado') if preco else None})


def _possiveis_vendas(foto, contas, valor):
    if foto['vendas'] is None:
        return {'aviso': SEM_VENDAS, 'valor_do_saldo': _reais(contas['livre'] * valor) if valor and contas['livre'] else None}
    previsao, da, risco = contas['previsao'], contas['da'], contas['risco']
    return {'vendidos_30_dias': contas['v30'], 'vendidos_90_dias': contas['v90'], 'previsao_30_dias': previsao,
            'da_para_vender': da, 'valor_possivel': _reais(da * valor) if valor and da else None,
            'dura_dias': round(contas['livre'] * 30 / previsao) if previsao else None,
            'vendas_em_risco': risco, 'valor_em_risco': _reais(risco * valor) if valor and risco else None}


def _onde_buscar(foto, centro, materiais):
    """A loja mais perto com sobra (livre acima do que ela mesma vende em 30 dias), até o limite de transferência."""
    from auditoria_sap import estoque as est
    for outro, km in est.vizinhas(centro, quantas=0, centros=est.centros_da_foto(foto)):
        if km > est.LIMITE_TRANSFERENCIA_KM:
            return ''
        sobra = _soma(foto, [outro], materiais)[0] - _vendidos(foto, [outro], materiais)[0]
        if sobra >= 1:
            return f'{_rotulo(foto, outro)}, a {round(km)} km, com {sobra} de sobra'
    return ''


def _parecidos_na_loja(foto, centro, produtos, valor):
    """O que a loja tem para oferecer no lugar: mesma categoria e preço próximo, o que mais vende primeiro."""
    from auditoria_sap import estoque as est
    categoria = produtos[0]['categoria']
    if _normal(categoria) in SEM_PARECIDO:
        return []
    nome = _arrumar(produtos[0]['nome'])
    com_saldo = [m for c, m in foto['saldos'] if c == centro and est.livre_para_venda(foto, c, m) > 0]
    opcoes = []
    for chave, grupo in _grupos(foto, com_saldo).items():
        if chave == nome or grupo[0]['categoria'] != categoria:
            continue
        v = _preco(foto, grupo)[0]
        if valor and (not v or abs(v - valor) > valor * .5):
            continue
        materiais = [p['material'] for p in grupo]
        opcoes.append((_vendidos(foto, [centro], materiais)[0], _limpo({
            'produto': grupo[0]['nome'], 'livre_na_loja': _soma(foto, [centro], materiais)[0], 'vitrine': _reais(v)})))
    opcoes.sort(key=lambda o: (-o[0], -o[1]['livre_na_loja']))
    return [o for _v, o in opcoes[:3]]


def _lp(user, busca_ou_materiais=None, categoria=''):
    """O mesmo recorte no Estoque LP, só para o SUPERADMIN; None para os outros."""
    if not _e_superadmin(user):
        return None
    from auditoria_sap import estoque as est
    foto = est.fotografia(lp=True)
    centros = est.centros_da_foto(foto)
    materiais = busca_ou_materiais
    if materiais is None:
        materiais = {m for _c, m in foto['saldos']} | {m for _c, m in foto['transito']}
        if categoria:
            materiais = {m for m in materiais if est.produto(foto, m)['categoria'] == categoria}
    lojas = []
    for c in centros:
        livre, chegando = _soma(foto, [c], materiais)
        if livre or chegando:
            lojas.append(_limpo({'loja': _rotulo(foto, c), 'livre': livre, 'chegando': chegando or None}))
    lojas.sort(key=lambda l: -l.get('livre', 0))
    livre, chegando = _soma(foto, centros, materiais)
    return {'livre': livre, 'chegando': chegando, 'lojas': lojas[:MAX_LOJAS],
            'mais_lojas': max(0, len(lojas) - MAX_LOJAS)}


def _ficha(user, foto, centro, produtos, e_lp, quantas_lojas=MAX_LOJAS):
    """Tudo de um produto (todas as cores): saldo, onde tem, preço, possíveis vendas e o próximo passo."""
    from auditoria_sap import estoque as est
    materiais = [p['material'] for p in produtos]
    centros = est.centros_da_foto(foto)
    rede = _soma(foto, centros, materiais)
    valor, preco = _preco(foto, produtos)
    contas = _contas(foto, [centro] if centro else centros, materiais)
    aqui = (contas['livre'], contas['chegando'])
    ficha = {'produto': produtos[0]['nome'], 'categoria': produtos[0]['categoria']}
    if centro:
        ficha.update(livre_na_loja=aqui[0], chegando_na_loja=aqui[1])
    ficha.update(livre_na_rede=rede[0], chegando_na_rede=rede[1])
    cores = []
    for p in produtos:
        livre, chegando = _soma(foto, [centro] if centro else centros, [p['material']])
        if livre or chegando or len(produtos) == 1:
            cores.append(_limpo({'cor': p['cor'], 'material': p['material'], 'livre': livre, 'chegando': chegando or None}))
    ficha['cores'] = cores[:10]
    onde = []
    for outro in centros:
        livre, chegando = _soma(foto, [outro], materiais)
        if outro == centro or not (livre or chegando):
            continue
        km = est.distancia_km(est.POR_CENTRO.get(centro), est.POR_CENTRO.get(outro)) if centro else None
        onde.append({'loja': _rotulo(foto, outro), 'livre': livre, 'chegando': chegando, 'km': None if km is None else round(km)})
    onde.sort(key=lambda o: (o['km'] if o['km'] is not None else 99999, -o['livre']))
    ficha['onde_tem'] = [{k: v for k, v in o.items() if v is not None} for o in onde[:quantas_lojas]]
    if len(onde) > quantas_lojas:
        ficha['mais_lojas_com_o_produto'] = len(onde) - quantas_lojas
    ficha['preco'] = preco
    vendas = _possiveis_vendas(foto, contas, valor)
    ficha['possiveis_vendas'] = {k: v for k, v in vendas.items() if v is not None}
    if not centro and foto['vendas'] is not None:
        ficha['falta_em'] = _lojas_em_falta(foto, contas['falta'])
    if centro and foto['vendas'] is not None:
        falta = vendas['vendas_em_risco'] or (1 if not aqui[0] and rede[0] else 0)
        buscar = _onde_buscar(foto, centro, materiais) if falta else ''
        if buscar:
            ficha['proximo_passo'] = f'Pedir transferência de {buscar}.'
        elif vendas['vendas_em_risco']:
            ficha['proximo_passo'] = f'Nenhuma loja próxima com sobra: pedir {vendas["vendas_em_risco"]} unidade(s) na reposição.'
        elif aqui[0] and not contas['v90']:
            ficha['proximo_passo'] = 'Sem venda em 90 dias nesta loja: bom para oferta ativa ou para mandar a quem vende.'
        elif aqui[0]:
            ficha['proximo_passo'] = 'O saldo cobre a previsão de 30 dias: é vender o que está na loja.'
    if centro and not aqui[0] and not e_lp:
        ficha['parecidos_na_loja'] = _parecidos_na_loja(foto, centro, produtos, valor)
    if not e_lp:
        ficha['estoque_lp'] = _lp(user, materiais)
    # Zero é resposta; vazio não.
    return {k: v for k, v in ficha.items() if v not in (None, '', [], {})}


def _produtos(user, foto, centro, busca, e_lp, categoria):
    achados, parecidos = _procurar(foto, busca)
    grupos = _grupos(foto, achados)
    if categoria:
        grupos = {k: g for k, g in grupos.items() if g[0]['categoria'] == categoria}
    from auditoria_sap import estoque as est
    centros, palavras = est.centros_da_foto(foto), _palavras(busca)

    def ordem(par):
        materiais = [p['material'] for p in par[1]]
        inteiras = sum(p in par[0].split() for p in palavras)       # "iphone 17" antes do "17e"
        aqui = sum(_soma(foto, [centro], materiais)) if centro else 0
        return (-inteiras, -aqui, -sum(_soma(foto, centros, materiais)), par[0])

    lista = sorted(grupos.items(), key=ordem)
    saida = {'produtos': [_ficha(user, foto, centro, g, e_lp, MAX_LOJAS if len(lista) <= 2 else 3)
                          for _n, g in lista[:MAX_PRODUTOS]]}
    if len(lista) > MAX_PRODUTOS:
        saida['mais_produtos'] = (f'Há mais {len(lista) - MAX_PRODUTOS} produto(s) com esse nome: peça o modelo completo '
                                  'ou mande a pessoa ao link.')
    if not lista:
        saida['nao_encontrado'] = f'Nenhum produto com "{busca}" no SAP.'
        proximos = sorted(_grupos(foto, parecidos[:400]).items(), key=ordem)[:5]
        saida['parecidos'] = [{'produto': g[0]['nome'], 'livre_na_rede': _soma(foto, centros, [p['material'] for p in g])[0]}
                              for _n, g in proximos]
    return saida


def _visao(user, foto, centro, categoria, e_lp):
    """A loja (ou a rede) sem produto: quanto tem, o que dá para vender, o que está em risco e o que está parado."""
    from auditoria_sap import estoque as est
    centros = [centro] if centro else est.centros_da_foto(foto)
    dentro = set(centros)
    info = {}

    def produto(m):
        if m not in info:
            info[m] = est.produto(foto, m)
        return info[m]

    por_categoria, total, chegando, materiais = {}, 0, 0, set()
    for (c, m) in foto['saldos']:
        livre = est.livre_para_venda(foto, c, m) if c in dentro else 0
        if livre and (not categoria or produto(m)['categoria'] == categoria):
            total += livre
            materiais.add(m)
            por_categoria[produto(m)['categoria']] = por_categoria.get(produto(m)['categoria'], 0) + livre
    for (c, m), q in foto['transito'].items():
        if c in dentro and (not categoria or produto(m)['categoria'] == categoria):
            chegando += q
    saida = {'resumo': {'livres_para_venda': int(total), 'chegando': int(chegando), 'produtos_diferentes': len(materiais),
                        'por_categoria': [{'categoria': k, 'livre': int(v)}
                                          for k, v in sorted(por_categoria.items(), key=lambda x: -x[1])]}}
    precos = {}

    def preco(p):
        if p['material'] not in precos:
            precos[p['material']] = _preco(foto, [p])[0]
        return precos[p['material']]

    if foto['vendas'] is None:
        saida['aviso'] = SEM_VENDAS
    else:
        grupos = {}
        for m in {m for c, m in foto['vendas'] if c in dentro}:
            grupos.setdefault(_arrumar(produto(m)['nome']), set()).add(m)
        # As outras cores do mesmo produto, mesmo sem venda: o saldo delas também atende.
        for m in {m for c, m in foto['saldos'] if c in dentro} | {m for c, m in foto['transito'] if c in dentro}:
            grupos.get(_arrumar(produto(m)['nome']), set()).add(m)
        chances, riscos = [], []
        for materiais in grupos.values():
            materiais = sorted(materiais, key=lambda m: (not produto(m)['tem_cadastro'], m))
            p = produto(materiais[0])
            if categoria and p['categoria'] != categoria:
                continue
            contas = _contas(foto, centros, materiais)
            valor = next((v for v in (preco(produto(m)) for m in materiais) if v), 0)
            linha = {'produto': p['nome'], 'livre': contas['livre'], 'vendidos_30_dias': contas['v30']}
            if contas['da']:
                chances.append({**linha, 'da_para_vender': contas['da'], '_valor': contas['da'] * valor})
            if contas['risco']:
                riscos.append({**linha, 'chegando': contas['chegando'], 'vendas_em_risco': contas['risco'],
                               '_valor': contas['risco'] * valor, '_de': (contas['falta'], materiais)})
        soma_chances, soma_riscos = sum(g['_valor'] for g in chances), sum(r['_valor'] for r in riscos)
        saida['total_possivel_30_dias'] = _limpo({
            'unidades': sum(g['da_para_vender'] for g in chances), 'valor': _reais(soma_chances) if soma_chances else None,
            'unidades_em_risco': sum(r['vendas_em_risco'] for r in riscos),
            'valor_em_risco': _reais(soma_riscos) if soma_riscos else None})

        def melhores(lista, unidades, rotulo):
            lista = sorted(lista, key=lambda x: (-x['_valor'], -x[unidades], x['produto']))[:MAX_LINHAS]
            saida = []
            for x in lista:
                linha = {k: v for k, v in x.items() if not k.startswith('_')}
                if x['_valor']:
                    linha[rotulo] = _reais(x['_valor'])
                if '_de' in x and centro:
                    linha['buscar_em'] = _onde_buscar(foto, centro, x['_de'][1]) or 'sem sobra perto: reposição'
                elif '_de' in x:
                    linha['lojas'] = _lojas_em_falta(foto, x['_de'][0])
                saida.append(linha)
            return saida

        saida['possiveis_vendas'] = melhores(chances, 'da_para_vender', 'valor_possivel')
        saida['vendas_em_risco'] = melhores(riscos, 'vendas_em_risco', 'valor_em_risco')
    parados = {}
    for u in est.unidades_de(foto, centro or None):
        if (u['dias'] or 0) < DIAS_PARADO or (categoria and produto(u['material'])['categoria'] != categoria):
            continue
        p = produto(u['material'])
        g = parados.setdefault(_arrumar(p['nome']), {'produto': p['nome'], 'unidades': 0, 'dias': 0, '_valor': 0})
        g['unidades'] += 1
        g['dias'] = max(g['dias'], u['dias'])
        g['_valor'] += preco(p) or 0
    saida['parados'] = [{**{k: v for k, v in g.items() if k != '_valor'}, **({'valor': _reais(g['_valor'])} if g['_valor'] else {})}
                        for g in sorted(parados.values(), key=lambda g: (-g['_valor'], -g['dias']))[:MAX_LINHAS]]
    lp = None if e_lp else _lp(user, categoria=categoria)
    if lp:
        saida['estoque_lp'] = {'livres_para_venda': lp['livre'], 'chegando': lp['chegando'], 'lojas': lp['lojas'],
                               'mais_lojas': lp['mais_lojas']}
    return saida


# ── o serial ───────────────────────────────────────────────────────────────
def _parece_serial(texto, foto):
    texto = re.sub(r'[\s.-]', '', texto or '').upper()
    return (texto if len(texto) >= 10 and texto.isalnum() and sum(c.isdigit() for c in texto) >= 6
            and texto not in _indice(foto) else '')


def _serial(user, serial):
    from auditoria_sap import espelho, estoque as est, mysql
    from auditoria_sap.permissions import pode_ver
    serial = re.sub(r'[\s.-]', '', serial).upper()
    if len(serial) < 6:
        raise Invalido('Informe o serial ou IMEI completo (ao menos 6 caracteres).')
    foto = _com_precos(est.fotografia())
    variantes = espelho._seriais_da_linha(serial) | {serial}
    unidades = {u['serial']: u for v in variantes for u in est.unidades_de(foto, modo='todas', serial=v)}
    saida = {'serial': serial, 'unidades': []}
    for u in list(unidades.values())[:MAX_LINHAS]:
        p = est.produto(foto, u['material'])
        livre = u['deposito'] == est.DEPOSITO_VENDA and u['tipo'] == '01'
        saida['unidades'].append(_limpo({
            'serial': u['serial'], 'produto': p['nome'], 'cor': p['cor'], 'material': u['material'],
            'loja': _rotulo(foto, u['centro']),
            'situacao': (est.DEPOSITOS['LVUT'] if livre else 'A caminho desta loja' if u['tipo'] == est.TIPO_TRANSITO
                         else u['deposito_nome'] + ('' if u['tipo'] == '01' else f" · {u['tipo_nome']}")),
            'dias_parado': u['dias'], 'preco': _preco(foto, [p])[1]}))
    if unidades:
        return saida
    texto = f'O serial {serial} não está no estoque de nenhuma loja nesta carga do SAP.'
    if serial[:8] in _indice(foto):                # o serial de casa inteligente começa pelo código do material
        texto += f' Pelo começo do número, ele é do produto {est.produto(foto, serial[:8])["nome"]} (material {serial[:8]}).'
    if pode_ver(user):                             # fatura é da auditoria do SAP, não do estoque aberto a todos
        try:
            faturas = mysql.ler_seriais_faturados(variantes)
            texto += (f' O SAP já faturou esse serial em {espelho._rotulo_da_fatura(min(faturas.values(), key=lambda f: str(f[0])))}.'
                      if faturas else ' Também não há fatura dele no SAP.')
        except Exception:                          # noqa: BLE001 — sem a fatura, o resto da resposta vale
            est.logger.warning('Conf.IA: faturas do serial não lidas', exc_info=True)
    if _e_superadmin(user):
        texto += ' O SAP não traz os seriais das lojas de LP.'
    saida['nao_encontrado'] = texto
    return saida


# ── a ferramenta ───────────────────────────────────────────────────────────
def _achar_categoria(foto, texto):
    from auditoria_sap import estoque as est
    procurada = _normal(texto).strip()
    if not procurada:
        return ''
    procurada = _CATEGORIAS.get(procurada, procurada)
    opcoes = est.categorias(foto)
    for c in opcoes:
        n = _normal(c)
        if procurada in n or n in procurada or procurada.rstrip('s') in n:
            return c
    raise Invalido(f'Não há a categoria "{texto}" no SAP. Categorias: ' + ', '.join(opcoes) + '.')


def _como_responder(user, tem_vendas=True):
    texto = ('Responda em até 4 partes curtas: 1) em negrito, a quantidade livre (na loja e na rede) ou onde está; '
             '2) POSSÍVEIS VENDAS: o que dá para vender em 30 dias, em unidades e R$, e o que está em risco; '
             '3) o próximo passo (transferência com a distância, parecido para oferecer, parado para girar)')
    if not tem_vendas:
        texto = 'Responda com a quantidade e onde está; sem previsão de venda, porque não há vendas destas lojas'
    if _e_superadmin(user):
        texto += '; 4) o Estoque LP numa linha separada, sem somar ao da rede'
    return texto + ('. Diga o dia e a hora da carga. Previsão é estimativa pelo ritmo de venda, não promessa. '
                    'Só números daqui; tabela só para 3 ou mais itens.')


def consultar(user, args):
    from auditoria_sap import estoque as est
    from auditoria_sap.mysql import SapIndisponivel
    args = args or {}
    produto, serial = str(args.get('produto') or '').strip()[:200], str(args.get('serial') or '').strip()[:60]
    try:
        foto, centro, e_lp = _escolher_loja(user, args.get('loja'))
        foto = _com_precos(foto)
        quando = foto.get('quando_mb52')
        saida = {'fonte': 'Visão SAP, estoque' + (f' da carga de {quando:%d/%m/%Y às %H:%M}' if quando else '')}
        serial = serial or _parece_serial(produto, foto)
        if serial:
            saida.update(_serial(user, serial))
            saida['link'] = '/sap/estoque/?' + urlencode({'aba': 'detalhado', 'loja': 'todas', 'serial': saida['serial']})
            return json.dumps(saida, ensure_ascii=False)
        categoria = _achar_categoria(foto, str(args.get('categoria') or ''))
        saida['loja'] = (_rotulo(foto, centro) + (', Estoque LP' if e_lp else '')) if centro else 'Rede toda'
        saida['link'] = ('/sap/estoque-lp/?' if e_lp else '/sap/estoque/?') + urlencode(
            {k: v for k, v in (('aba', 'disponivel'), ('loja', centro or 'todas'), ('q', produto), ('categoria', categoria)) if v})
        if produto:
            saida.update(_produtos(user, foto, centro, produto, e_lp, categoria))
        else:
            saida.update(_visao(user, foto, centro, categoria, e_lp))
        saida['como_responder'] = _como_responder(user, foto['vendas'] is not None)
    except Invalido as exc:
        return json.dumps({'erro': str(exc)}, ensure_ascii=False)
    except SapIndisponivel as exc:
        return json.dumps({'erro': f'O SAP não respondeu agora ({exc}). Diga que não deu para ver o estoque e passe o link '
                                   '/sap/estoque/; não use número de outra conversa.'}, ensure_ascii=False)
    return json.dumps(saida, ensure_ascii=False)


TOOLS = {
    'estoque_sap': {
        'fn': consultar,
        'description': (
            'Estoque dos produtos à venda na Rede, direto da visão SAP (última carga), com as possíveis vendas. Use em TODA '
            'pergunta de estoque, saldo, disponibilidade, "tem na loja?", "onde tem?", o que está parado, o que repor ou '
            'transferir, e para saber onde está um serial/IMEI. Traz saldo livre e a caminho (loja e rede), lojas mais '
            'perto com a distância, preço e voucher Renova, previsão de venda de 30 dias, o que dá para vender, o que está '
            'em risco e de onde trazer. Sem produto nem serial, traz a visão da loja. Aberta a todos.'),
        'input_schema': _obj(
            [],
            produto=_txt('Nome, modelo ou código do material; vários separados por ";". Ex.: "galaxy a57 256gb", "lampada". '
                         'Vazio = visão geral da loja.'),
            loja=_txt('Nome da loja ou código do centro SAP (046E). "rede" = todas. Vazio = a loja de quem pergunta.'),
            categoria=_txt('Só uma categoria: smartphone, essenciais (acessórios), áudio, casa inteligente, TV...'),
            serial=_txt('Serial ou IMEI de uma unidade, para saber em que loja está.')),
    },
}
