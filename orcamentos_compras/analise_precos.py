"""Análise de preços com IA (Orçamentos de Compras).

- PRÉ-análise: descreve o item → faixa de preço (mín–máx), preço justo e premissas.
- PÓS-análise: a mesma estimativa e, para cada cotação, barato/justo/caro + custo-benefício
  (prazo, parcelamento, garantia).

Indicadores do dia (sem chave, fontes públicas oficiais):
- Dólar PTAX de venda — Banco Central (olinda.bcb.gov.br), com a variação de ~30 dias.
- IPCA no mês e em 12 meses, e gasolina, óleo diesel e etanol do IPCA — IBGE/SIDRA (tabela 7060).
  A ANP não tem API simples de preço de bomba; a variação dos combustíveis no IPCA é a fonte
  oficial e estável que entra no lugar.
- Selic meta — Banco Central (SGS 432), para pesar o custo do parcelamento.
Cada fonte tem cache; se cair, entra o último valor bom (marcado como antigo) ou fica de fora,
sem derrubar a análise. Os testes trocam `_baixar` e `_chamar_ia` por dublês.
"""
import json
import logging
import urllib.request
from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

MODELO = 'gpt-4o-mini'
TIMEOUT_FONTE = 8            # s por fonte de indicador
CACHE_BOM = 6 * 3600         # indicador fresco
CACHE_ULTIMO = 15 * 86400    # último valor bom (reserva se a fonte cair)
CACHE_FALHA = 30 * 60        # fonte fora do ar: não tenta de novo a cada análise
REGIAO = 'Grande Vitória / Espírito Santo'
AVISO = 'Estimativa da IA com base em indicadores públicos — não substitui cotação com fornecedores.'


class IAIndisponivel(Exception):
    """A IA não respondeu; a mensagem é para a pessoa ler."""


# ---------------------------------------------------------------------------
# Indicadores
# ---------------------------------------------------------------------------

def _baixar(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (portal)', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=TIMEOUT_FONTE) as resp:
        return json.loads(resp.read().decode('utf-8', 'replace'))


def _num(v):
    try:
        return float(str(v).replace(',', '.'))
    except (TypeError, ValueError):
        return None


def _pct(v):
    return f'{v:+.2f}%'.replace('.', ',')


def _mes(aaaamm):
    nomes = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
    s = str(aaaamm)
    try:
        return f'{nomes[int(s[4:6]) - 1]}/{s[:4]}'
    except (ValueError, IndexError):
        return s


def _fonte_ptax():
    hoje = timezone.localdate()
    ini = (hoje - timedelta(days=40)).strftime('%m-%d-%Y')
    fim = hoje.strftime('%m-%d-%Y')
    url = ('https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/'
           'CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)'
           f"?@dataInicial='{ini}'&@dataFinalCotacao='{fim}'&$format=json"
           '&$select=cotacaoVenda,dataHoraCotacao')
    valores = [(v['dataHoraCotacao'][:10], _num(v['cotacaoVenda'])) for v in _baixar(url).get('value', [])]
    valores = [v for v in valores if v[1]]
    if not valores:
        raise ValueError('PTAX sem cotação no período')
    dia, atual = valores[-1]
    item = {'chave': 'dolar', 'nome': 'Dólar PTAX (venda)', 'valor': atual,
            'texto': f'R$ {atual:.4f}'.replace('.', ','), 'referencia': datetime.strptime(dia, '%Y-%m-%d').strftime('%d/%m/%Y'),
            'fonte': 'Banco Central (PTAX)'}
    if len(valores) > 15:
        antes = valores[0][1]
        item['variacao'] = round((atual / antes - 1) * 100, 2)
        item['texto'] += f' ({_pct(item["variacao"])} em ~30 dias)'
    return [item]


SIDRA_CATEGORIAS = {'7169': ('ipca', 'IPCA (índice geral)'), '7657': ('gasolina', 'Gasolina (IPCA)'),
                    '7659': ('diesel', 'Óleo diesel (IPCA)'), '7658': ('etanol', 'Etanol (IPCA)')}


def _fonte_sidra():
    url = ('https://apisidra.ibge.gov.br/values/t/7060/n1/all/v/63,2265/p/last%201/c315/'
           + ','.join(SIDRA_CATEGORIAS) + '/f/c')
    linhas = _baixar(url)[1:]
    por_cat = {}
    for l in linhas:
        cat, var, valor = str(l.get('D4C')), str(l.get('D2C')), _num(l.get('V'))
        if cat in SIDRA_CATEGORIAS and valor is not None:
            por_cat.setdefault(cat, {'mes': l.get('D3C')})[('m' if var == '63' else 'a')] = valor
    itens = []
    for cat, (chave, nome) in SIDRA_CATEGORIAS.items():
        d = por_cat.get(cat)
        if not d or 'a' not in d:
            continue
        texto = f'{_pct(d["a"])} em 12 meses' + (f' · {_pct(d["m"])} no mês' if 'm' in d else '')
        itens.append({'chave': chave, 'nome': nome, 'valor': d['a'], 'mensal': d.get('m'), 'texto': texto,
                      'referencia': _mes(d['mes']), 'fonte': 'IBGE (IPCA / SIDRA)'})
    if not itens:
        raise ValueError('SIDRA sem dados')
    return itens


def _fonte_selic():
    # A série 432 repete a meta até a próxima reunião do Copom: corta em hoje para a data fazer sentido.
    hoje = timezone.localdate()
    dados = _baixar('https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados?formato=json'
                    f'&dataInicial={(hoje - timedelta(days=15)).strftime("%d/%m/%Y")}&dataFinal={hoje.strftime("%d/%m/%Y")}')
    if not dados:
        raise ValueError('Selic sem dados')
    v = _num(dados[-1]['valor'])
    if v is None:
        raise ValueError('Selic sem valor')
    return [{'chave': 'selic', 'nome': 'Selic (meta)', 'valor': v, 'texto': f'{v:.2f}% ao ano'.replace('.', ','),
             'referencia': dados[-1]['data'], 'fonte': 'Banco Central (SGS 432)'}]


FONTES = [('ptax', 'Dólar PTAX', _fonte_ptax), ('sidra', 'IPCA e combustíveis', _fonte_sidra),
          ('selic', 'Selic', _fonte_selic)]


def indicadores(usar_cache=True):
    """Lista de indicadores; cada fonte que falhar entra com o último valor bom (antigo) ou como indisponível."""
    saida = []
    for chave, nome, func in FONTES:
        k_bom, k_ult, k_falha = f'oc_ind:{chave}', f'oc_ind_ult:{chave}', f'oc_ind_falha:{chave}'
        itens = cache.get(k_bom) if usar_cache else None
        if itens is None and not (usar_cache and cache.get(k_falha)):
            try:
                itens = func()
                cache.set(k_bom, itens, CACHE_BOM)
                cache.set(k_ult, itens, CACHE_ULTIMO)
            except Exception as exc:  # fonte fora do ar não derruba a análise
                logger.warning('Indicador %s indisponível: %s', chave, exc)
                cache.set(k_falha, 1, CACHE_FALHA)
                itens = None
        if itens is None:
            ultimo = cache.get(k_ult)
            if ultimo:
                itens = [dict(i, antigo=True) for i in ultimo]
            else:
                saida.append({'chave': chave, 'nome': nome, 'indisponivel': True,
                              'texto': 'fonte fora do ar agora — não entrou na análise'})
                continue
        saida.extend(itens)
    return saida


# ---------------------------------------------------------------------------
# IA
# ---------------------------------------------------------------------------

ESQUEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['resumo', 'unidade', 'faixa_min', 'preco_justo', 'faixa_max', 'confianca', 'premissas', 'fatores',
                 'cotacoes', 'melhor_indice', 'recomendacao', 'ressalvas'],
    'properties': {
        'resumo': {'type': 'string'},
        'unidade': {'type': 'string', 'description': 'A que o preço se refere: "valor total", "por unidade", "por mês"…'},
        'faixa_min': {'type': 'number'},
        'preco_justo': {'type': 'number'},
        'faixa_max': {'type': 'number'},
        'confianca': {'type': 'string', 'enum': ['baixa', 'media', 'alta']},
        'premissas': {'type': 'array', 'items': {'type': 'string'}},
        'fatores': {'type': 'array', 'items': {
            'type': 'object', 'additionalProperties': False, 'required': ['fator', 'efeito', 'comentario'],
            'properties': {'fator': {'type': 'string'}, 'efeito': {'type': 'string', 'enum': ['sobe', 'desce', 'neutro']},
                           'comentario': {'type': 'string'}}}},
        'cotacoes': {'type': 'array', 'items': {
            'type': 'object', 'additionalProperties': False, 'required': ['indice', 'veredito', 'nota', 'custo_beneficio'],
            'properties': {'indice': {'type': 'integer'},
                           'veredito': {'type': 'string', 'enum': ['barato', 'justo', 'caro']},
                           'nota': {'type': 'integer', 'description': '0 a 10, custo-benefício'},
                           'custo_beneficio': {'type': 'string'}}}},
        'melhor_indice': {'type': ['integer', 'null']},
        'recomendacao': {'type': 'string'},
        'ressalvas': {'type': 'array', 'items': {'type': 'string'}},
    },
}

SISTEMA = (
    'Você é analista de compras de uma rede de lojas no {regiao}. Estime o preço de mercado em reais (BRL) '
    'do serviço ou produto descrito, para compra por empresa, na data de hoje ({hoje}). '
    'Use os indicadores informados quando fizerem sentido: dólar para itens importados ou com componentes '
    'cotados em dólar (eletrônicos, equipamentos, peças); combustíveis para frete, deslocamento e serviços '
    'de campo; IPCA para reajuste de serviços e mão de obra; Selic para julgar se o parcelamento compensa. '
    'Dê uma faixa realista (faixa_min ≤ preco_justo ≤ faixa_max) na mesma unidade das cotações '
    '(normalmente o valor total do pedido). Seja honesto na confiança: descrição vaga = confiança baixa e faixa larga. '
    'Não invente lojas, sites ou cotações. Nas premissas diga o que você supôs (quantidade, marca/padrão, '
    'instalação, frete). Se houver cotações, avalie cada uma pelo índice informado: barato/justo/caro em '
    'relação à sua faixa, nota de custo-benefício de 0 a 10 considerando preço, prazo de entrega, '
    'parcelamento (acréscimo sobre o à vista frente à Selic) e garantia/observações; '
    'melhor_indice = a de melhor custo-benefício (null se não houver cotações). '
    'Escreva tudo em português do Brasil, frases curtas e simples, para quem não é da área.'
)


def _cliente():
    chave = getattr(settings, 'OPENAI_API_KEY', '') or ''
    if not chave:
        raise IAIndisponivel('IA indisponível: a chave da OpenAI não está configurada no portal.')
    import openai
    return openai.OpenAI(api_key=chave, timeout=60, max_retries=1)


def _mensagem_de_erro(exc):
    if isinstance(exc, IAIndisponivel):
        return str(exc)
    nome, texto = type(exc).__name__, str(exc)
    if 'insufficient_quota' in texto or 'billing' in texto.lower():
        return 'IA indisponível: a conta da OpenAI está sem crédito. Avise o responsável pelo portal.'
    if nome in ('AuthenticationError', 'PermissionDeniedError'):
        return 'IA indisponível: a OpenAI recusou a chave do portal. Avise o responsável pelo portal.'
    if nome == 'RateLimitError':
        return 'IA indisponível agora (limite de pedidos). Tente de novo em alguns minutos.'
    if nome in ('APITimeoutError', 'APIConnectionError'):
        return 'IA indisponível: não foi possível falar com a OpenAI. Tente de novo.'
    return 'IA indisponível: a análise não foi concluída. Tente de novo.'


def _chamar_ia(sistema, usuario, esquema=None, nome='analise_preco'):
    """Uma chamada com JSON Schema estrito → dict. Os testes trocam esta função."""
    resp = _cliente().chat.completions.create(
        model=MODELO, temperature=0.2,
        messages=[{'role': 'system', 'content': sistema}, {'role': 'user', 'content': usuario}],
        response_format={'type': 'json_schema',
                         'json_schema': {'name': nome, 'strict': True, 'schema': esquema or ESQUEMA}})
    return json.loads(resp.choices[0].message.content or '{}')


def _brl(v):
    if v is None:
        return '—'
    return 'R$ ' + f'{float(v):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _valor_ref(c):
    """O valor que se compara com a faixa: à vista; sem à vista, o total parcelado."""
    return _num(c.get('avista')) if c.get('avista') not in (None, '') else _num(c.get('parcelado'))


def _texto_usuario(item, detalhes, cotacoes, inds):
    linhas = [f'Serviço ou produto: {item}']
    if detalhes:
        linhas.append(f'Detalhes: {detalhes}')
    usados = [i for i in inds if not i.get('indisponivel')]
    if usados:
        linhas.append('Indicadores de hoje:')
        linhas += [f'- {i["nome"]}: {i["texto"]} (ref. {i["referencia"]}{", valor antigo" if i.get("antigo") else ""})'
                   for i in usados]
    if cotacoes:
        linhas.append('Cotações recebidas:')
        for n, c in enumerate(cotacoes):
            partes = [f'índice {n}', f'fornecedor {c.get("fornecedor") or "?"}']
            if c.get('avista') not in (None, ''):
                partes.append(f'à vista {_brl(c["avista"])}')
            if c.get('parcelado') not in (None, ''):
                partes.append(f'parcelado {_brl(c["parcelado"])} em {c.get("parcelas") or "?"}x')
            if c.get('prazo'):
                partes.append(f'prazo {c["prazo"]}')
            if c.get('obs'):
                partes.append(f'obs.: {c["obs"]}')
            linhas.append('- ' + '; '.join(partes))
    else:
        linhas.append('Ainda não há cotações: faça só a estimativa (cotacoes = [], melhor_indice = null).')
    return '\n'.join(linhas)


def _limpar(bruto, cotacoes):
    """Confere o que a IA devolveu e calcula as diferenças em cima da faixa (o semáforo segue a faixa mostrada)."""
    r = {'resumo': str(bruto.get('resumo') or ''), 'unidade': str(bruto.get('unidade') or 'valor total'),
         'confianca': bruto.get('confianca') if bruto.get('confianca') in ('baixa', 'media', 'alta') else 'baixa',
         'premissas': [str(p) for p in (bruto.get('premissas') or [])][:10],
         'ressalvas': [str(p) for p in (bruto.get('ressalvas') or [])][:8],
         'recomendacao': str(bruto.get('recomendacao') or ''),
         'fatores': [{'fator': str(f.get('fator') or ''), 'efeito': f.get('efeito') if f.get('efeito') in ('sobe', 'desce') else 'neutro',
                      'comentario': str(f.get('comentario') or '')} for f in (bruto.get('fatores') or []) if isinstance(f, dict)][:8]}
    valores = sorted(v for v in (_num(bruto.get('faixa_min')), _num(bruto.get('preco_justo')), _num(bruto.get('faixa_max')))
                     if v is not None and v >= 0)
    if len(valores) != 3 or valores[2] <= 0:
        raise IAIndisponivel('IA indisponível: a resposta veio sem faixa de preço. Tente de novo.')
    r['faixa_min'], r['preco_justo'], r['faixa_max'] = [round(v, 2) for v in valores]
    da_ia = {c.get('indice'): c for c in (bruto.get('cotacoes') or []) if isinstance(c, dict)}
    r['cotacoes'] = []
    for n, c in enumerate(cotacoes):
        valor = _valor_ref(c)
        ia = da_ia.get(n, {})
        if valor is None:
            veredito = ia.get('veredito') if ia.get('veredito') in ('barato', 'justo', 'caro') else 'justo'
        elif valor > r['faixa_max']:
            veredito = 'caro'
        elif valor < r['faixa_min']:
            veredito = 'barato'
        else:
            veredito = 'justo'
        avista, parcelado = _num(c.get('avista')), _num(c.get('parcelado'))
        r['cotacoes'].append({
            'indice': n, 'fornecedor': c.get('fornecedor') or f'Cotação {n + 1}', 'valor': valor,
            'veredito': veredito,
            'diferenca_pct': round((valor / r['preco_justo'] - 1) * 100, 1) if valor and r['preco_justo'] else None,
            'acrescimo_parcelado_pct': round((parcelado / avista - 1) * 100, 1) if avista and parcelado else None,
            'nota': max(0, min(10, int(ia.get('nota') or 0))) if ia else None,
            'custo_beneficio': str(ia.get('custo_beneficio') or ''),
        })
    melhor = bruto.get('melhor_indice')
    r['melhor_indice'] = melhor if isinstance(melhor, int) and 0 <= melhor < len(cotacoes) else None
    return r


def analisar(item, detalhes='', cotacoes=None, usuario=None, pedido=None):
    """Roda a análise e salva no histórico. Levanta IAIndisponivel com a frase para a tela."""
    from .models import AnalisePreco
    item = (item or '').strip()[:200]
    if not item:
        raise IAIndisponivel('Descreva o serviço ou produto para a IA analisar.')
    cotacoes = [c for c in (cotacoes or []) if c.get('fornecedor') or _valor_ref(c) is not None]
    inds = indicadores()
    sistema = SISTEMA.format(regiao=REGIAO, hoje=timezone.localdate().strftime('%d/%m/%Y'))
    try:
        bruto = _chamar_ia(sistema, _texto_usuario(item, (detalhes or '').strip(), cotacoes, inds))
    except Exception as exc:
        logger.warning('Análise de preço sem IA: %s: %s', type(exc).__name__, str(exc)[:200])
        raise IAIndisponivel(_mensagem_de_erro(exc)) from exc
    resultado = _limpar(bruto if isinstance(bruto, dict) else {}, cotacoes)
    return AnalisePreco.objects.create(
        modo=AnalisePreco.POS if cotacoes else AnalisePreco.PRE, item=item, detalhes=(detalhes or '').strip(),
        cotacoes=cotacoes, indicadores=inds, resultado=resultado, modelo=MODELO, pedido=pedido, criado_por=usuario)


def cotacoes_do_pedido(pedido):
    def s(v):
        return None if v is None else str(v)
    return [{'fornecedor': o.fornecedor, 'avista': s(o.valor_avista), 'parcelado': s(o.valor_parcelado),
             'parcelas': o.parcelas, 'prazo': o.prazo_entrega, 'obs': o.observacao} for o in pedido.opcoes.all()]


def cotacoes_do_form(dados, maximo=6):
    from .servicos import ler_valor, Invalido
    saida = []
    for i in range(maximo):
        c = {k: (dados.get(f'cot-{i}-{k}') or '').strip() for k in ('fornecedor', 'avista', 'parcelado', 'parcelas', 'prazo', 'obs')}
        if not any(c.values()):
            continue
        for campo in ('avista', 'parcelado'):
            try:
                v = ler_valor(c[campo]) if c[campo] else None
            except Invalido:
                v = None
            c[campo] = None if v is None else str(v)
        c['parcelas'] = int(c['parcelas']) if c['parcelas'].isdigit() else None
        saida.append(c)
    return saida


# ---------------------------------------------------------------------------
# Para a tela
# ---------------------------------------------------------------------------

COR = {'barato': 'verde', 'justo': 'amarelo', 'caro': 'vermelho'}
ROTULO = {'barato': 'Barato', 'justo': 'Preço justo', 'caro': 'Caro'}


def exibir(analise):
    """Dados prontos para o template: a régua da faixa com as cotações marcadas e o semáforo."""
    r = analise.resultado or {}
    if not r.get('faixa_max'):
        return None
    cots = r.get('cotacoes') or []
    pontos = [r['faixa_min'], r['faixa_max']] + [c['valor'] for c in cots if c.get('valor')]
    ini, fim = min(pontos) * 0.9, max(pontos) * 1.1
    largura = (fim - ini) or 1

    def pos(v):
        # Texto com ponto: o template em pt-BR escreveria "42,0" e o CSS não entende.
        return f'{max(0, min(100, (v - ini) / largura * 100)):.1f}'

    cotacoes = []
    for c in cots:
        cotacoes.append(dict(c, cor=COR.get(c['veredito'], 'amarelo'), rotulo=ROTULO.get(c['veredito'], ''),
                             valor_txt=_brl(c.get('valor')), pos=pos(c['valor']) if c.get('valor') else None,
                             melhor=c['indice'] == r.get('melhor_indice'),
                             dif_txt=(f"{c['diferenca_pct']:+.0f}%" if c.get('diferenca_pct') is not None else ''),
                             letra=chr(65 + c['indice'])))
    return {
        'faixa_min': _brl(r['faixa_min']), 'faixa_max': _brl(r['faixa_max']), 'preco_justo': _brl(r['preco_justo']),
        'pos_min': pos(r['faixa_min']), 'pos_max': pos(r['faixa_max']), 'pos_justo': pos(r['preco_justo']),
        'cotacoes': cotacoes, 'confianca': {'baixa': 'Baixa', 'media': 'Média', 'alta': 'Alta'}.get(r.get('confianca'), ''),
        'aviso': AVISO,
    }


def chave_configurada():
    return bool(getattr(settings, 'OPENAI_API_KEY', '') or '')
