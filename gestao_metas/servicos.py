"""Regras do Gerenciamento de metas — as fórmulas da planilha, sem arrastar nada.

Para a competência M (o mês da meta):

- últimos 4 meses = M-4 … M-1; ``MEDIA QUAD`` = média dos que têm valor
  (o AVERAGE do Excel ignora célula vazia);
- ``REAL ANO ANTERIOR`` = realizado em M-12;
- ``META MÊS ANTERIOR`` = meta final da competência M-1 (Fixa: a nova meta, em
  quantidade); sem M-1 no módulo, o valor trazido da planilha antiga;
- comparações (todas IFERROR → 0, como na planilha):
  M×M = meta / realizado de M-1 − 1; Y×Y = meta / real ano anterior − 1;
  Meta×Quad = meta / média quad − 1; Meta×Meta ant. = meta / meta mês anterior − 1.

Fixa: SEMPRE em quantidade, nunca em R$ (01/12/2026). A meta digitada já é a
quantidade (TV + Fixa): QTD = a meta arredondada para cima; por consultor, para
cima e para baixo; a nova meta é o valor por consultor escolhido (Cima/Baixo) ×
consultores. As comparações da Fixa usam a nova meta contra quantidades. Antes a
meta era lida como R$ e dividida pelo ticket médio — a meta 90 de novembro virou
nova meta 6 e a "meta do mês anterior" de dezembro saiu errada.

O ticket médio (o XLOOKUP da planilha estava com #REF!) é o R$ da Fixa ÷ a
quantidade (TV + Fixa) somados nos 4 meses mais recentes antes de M em que a
loja tem os dois; sem isso, o ticket da rede no mesmo critério.
"""
import logging
import math
import re
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .models import (PILARES, Competencia, HistoricoMeta, LojaMeta, MetaLoja, Realizado)

MESES_CURTOS = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
MESES_LONGOS = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
                'outubro', 'novembro', 'dezembro']
ORDEM_REGIOES = ['RJ', 'ES', 'SP']

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Datas e números
# ---------------------------------------------------------------------------
def somar_meses(d, n):
    total = d.year * 12 + (d.month - 1) + n
    return date(total // 12, total % 12 + 1, 1)


def primeiro_dia(d):
    return date(d.year, d.month, 1)


def rotulo_mes(d, longo=False):
    if longo:
        return '{} de {}'.format(MESES_LONGOS[d.month - 1], d.year)
    return '{}/{}'.format(MESES_CURTOS[d.month - 1], str(d.year)[2:])


def mes_do_codigo(codigo):
    """'2026-11' → date(2026, 11, 1); ValueError se não for um mês."""
    ano, mes = str(codigo or '').split('-')
    return date(int(ano), int(mes), 1)


def numero(valor):
    """Texto digitado ("15.700,50", "15700.5", "R$ 1.000") → Decimal; vazio → None."""
    if valor is None:
        return None
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, (int, float)):
        if isinstance(valor, float) and (math.isnan(valor) or math.isinf(valor)):
            return None
        return Decimal(str(valor))
    texto = str(valor).strip().replace('R$', '').replace(' ', '').replace('\xa0', '')
    if not texto or texto in ('-', '—'):
        return None
    if ',' in texto and '.' in texto:
        if texto.rfind(',') > texto.rfind('.'):
            texto = texto.replace('.', '').replace(',', '.')
        else:
            texto = texto.replace(',', '')
    elif ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'-?[1-9]\d{0,2}(\.\d{3})+', texto):
        # "17.000" digitado é dezessete mil (ponto de milhar), não 17.
        texto = texto.replace('.', '')
    try:
        return Decimal(texto)
    except (InvalidOperation, ValueError):
        raise ValueError('Número inválido: {}'.format(valor))


def _f(valor):
    return None if valor is None else float(valor)


def variacao(meta, base):
    """IFERROR(meta / base − 1, 0). Sem meta digitada não há comparação (None)."""
    if meta is None:
        return None
    if not base:
        return 0.0
    return float(meta) / float(base) - 1


def media(valores):
    """AVERAGE do Excel: ignora o que está vazio; nada preenchido → None."""
    cheios = [float(v) for v in valores if v is not None]
    if not cheios:
        return None
    return sum(cheios) / len(cheios)


def _arred_cima(x):
    return int(math.ceil(x - 1e-9))


def _arred_baixo(x):
    return int(math.floor(x + 1e-9))


def calcular_fixa(meta, ticket, qtd_cns, decisao):
    """QTD, por consultor (cima/baixo) e a nova meta — as colunas E, F, G e I da aba FIXA.

    A meta da Fixa é quantidade (01/12/2026): o ``ticket`` não entra mais na conta (fica no parâmetro só
    para quem ainda o passa).
    """
    saida = {'qtd': None, 'cima': None, 'baixo': None, 'nova_meta': None}
    if meta is None:
        return saida
    qtd = _arred_cima(float(meta))
    saida['qtd'] = qtd
    if qtd_cns:
        cima = _arred_cima(qtd / qtd_cns)
        baixo = _arred_baixo(qtd / qtd_cns)
        saida.update(cima=cima, baixo=baixo,
                     nova_meta=(baixo if decisao == MetaLoja.BAIXO else cima) * int(qtd_cns))
    else:
        # Sem consultor informado não há o que dividir: vale a quantidade inteira.
        saida['nova_meta'] = qtd
    return saida


# ---------------------------------------------------------------------------
# Lojas
# ---------------------------------------------------------------------------
def normalizar(nome):
    """Mesma chave da Visão SAP: sem "Loja", sem acento, maiúsculas ("L220" vira ITAIM PAULISTA)."""
    from auditoria_sap.permissions import normalizar_loja
    return ' '.join(normalizar_loja(nome).split())


def regiao_do_setor(setor):
    if not setor:
        return ''
    adabas = (setor.adabas or '').strip().upper()
    if adabas[:2] in ('RJ', 'ES', 'SP'):
        return adabas[:2]
    vivo = (setor.nome_loja_vivo or '').strip().upper()
    if vivo[-3:] in (' RJ', ' ES', ' SP'):
        return vivo[-2:]
    return ''


def garantir_lojas():
    """Na primeira vez, cria as lojas a partir dos setores "Loja …" do portal."""
    if LojaMeta.objects.exists():
        return
    from users.models import Sector
    for i, setor in enumerate(Sector.objects.filter(name__istartswith='loja').order_by('name')):
        chave = normalizar(setor.name)
        if not chave:
            continue
        LojaMeta.objects.get_or_create(chave=chave, defaults={
            'nome': chave, 'setor': setor, 'regiao': regiao_do_setor(setor), 'ordem': (i + 1) * 10,
            'pdv_vivo': setor.nome_loja_vivo or ''})


class MapaLojas:
    """Acha a loja por qualquer nome conhecido: PDV rede, PDV Vivo, outros nomes, setor do portal."""

    def __init__(self):
        self.por_chave = {}
        self.lojas = list(LojaMeta.objects.select_related('setor'))
        for loja in self.lojas:
            nomes = [loja.chave, loja.nome, loja.pdv_vivo] + (loja.apelidos or '').split(',')
            if loja.setor_id:
                nomes += [loja.setor.name, loja.setor.nome_loja_vivo or '']
            for nome in nomes:
                chave = normalizar(nome)
                if chave:
                    self.por_chave.setdefault(chave, loja)

    def achar(self, nome):
        return self.por_chave.get(normalizar(nome))

    def criar(self, nome, pdv_vivo='', ordem=0):
        """Loja nova a partir de uma planilha; liga ao setor do portal de mesmo nome, se houver."""
        from users.models import Sector
        chave = normalizar(nome)
        setor = None
        for s in Sector.objects.filter(name__istartswith='loja'):
            if normalizar(s.name) == chave:
                setor = s
                break
        loja, _ = LojaMeta.objects.get_or_create(chave=chave, defaults={
            'nome': ' '.join(str(nome).split()).upper(), 'pdv_vivo': pdv_vivo or '', 'setor': setor,
            'regiao': regiao_do_setor(setor), 'ordem': ordem})
        self.lojas.append(loja)
        self.por_chave[chave] = loja
        return loja


def lojas_da_competencia(competencia):
    """Lojas ativas mais as que já têm meta nesta competência (mesmo desativadas depois)."""
    com_meta = set(MetaLoja.objects.filter(competencia=competencia).values_list('loja_id', flat=True))
    lojas = [l for l in LojaMeta.objects.select_related('setor').order_by('ordem', 'nome')
             if l.ativa or l.id in com_meta]
    return lojas


# ---------------------------------------------------------------------------
# Competências
# ---------------------------------------------------------------------------
def competencia_anterior(competencia):
    return Competencia.objects.filter(mes=somar_meses(competencia.mes, -1)).first()


@transaction.atomic
def abrir_competencia(mes, user):
    """Cria a competência. A Fixa herda consultores e decisão do mês anterior."""
    mes = primeiro_dia(mes)
    competencia, criada = Competencia.objects.get_or_create(mes=mes, defaults={'criada_por': user})
    if criada:
        anterior = competencia_anterior(competencia)
        if anterior:
            for m in MetaLoja.objects.filter(competencia=anterior, pilar='fixa'):
                MetaLoja.objects.get_or_create(competencia=competencia, loja_id=m.loja_id, pilar='fixa',
                                               defaults={'qtd_cns': m.qtd_cns, 'decisao': m.decisao})
    return competencia, criada


def metas_anteriores(competencia):
    """{(loja_id, pilar): meta final de M-1} — e se M-1 está fechada."""
    anterior = competencia_anterior(competencia)
    if not anterior:
        return {}, None
    mapa = {}
    for m in MetaLoja.objects.filter(competencia=anterior):
        if m.meta_final is not None:
            mapa[(m.loja_id, m.pilar)] = Decimal(m.meta_final)
    return mapa, anterior


# ---------------------------------------------------------------------------
# Montagem da tabela de um pilar
# ---------------------------------------------------------------------------
def _realizados(lojas_ids, meses, pilares=None):
    qs = Realizado.objects.filter(loja_id__in=lojas_ids, mes__in=meses)
    if pilares:
        qs = qs.filter(pilar__in=pilares)
    return {(r.loja_id, r.mes, r.pilar): r for r in qs}


def _ticket(valores_qtds):
    """[(valor, qtd), …] do mais recente para o mais antigo → R$ ÷ quantidade nos 4 primeiros com os dois."""
    usados = [(v, q) for v, q in valores_qtds if v and q][:4]
    if not usados:
        return None
    soma_q = sum(q for _, q in usados)
    return float(sum(float(v) for v, _ in usados)) / soma_q if soma_q else None


BANCO_FIXA_CACHE = 6 * 3600


def quantidades_fixa_do_banco(mes):
    """{loja_id: vendas de Fixa (TV + banda larga)} do mês, direto do banco de vendas (Vivo GO).

    01/12/2026: o realizado de dez/2025 veio da planilha antiga só com o R$ da Fixa, e o Y × Y da Fixa
    (que é em quantidade) ficava zerado. Mês sem a quantidade gravada usa esta contagem, com as mesmas
    regras da busca no banco da importação. Guardado 6 h; banco fora do ar → None (guardado 10 min).
    """
    from django.core.cache import cache

    from . import importacao
    mes = primeiro_dia(mes)
    chave = f'gestao_metas:fixa_banco:{mes:%Y-%m}'
    guardado = cache.get(chave)
    if guardado is not None:
        return guardado or None
    try:
        agregado = importacao.buscar_mes_no_banco(mes)
    except Exception:  # noqa: BLE001 — sem banco a tela segue com o que tem
        logger.warning('Gestão de metas: quantidade da Fixa de %s não lida no banco', mes, exc_info=True)
        cache.set(chave, {}, 600)
        return None
    mapa = MapaLojas()
    saida = {}
    for (pdv, _m, pilar), (_valor, tv, fx) in agregado.items():
        loja = mapa.achar(pdv) if pilar == 'fixa' else None
        if loja is not None:
            saida[loja.id] = saida.get(loja.id, 0) + int(tv or 0) + int(fx or 0)
    saida = {'lojas': saida}
    cache.set(chave, saida, BANCO_FIXA_CACHE)
    return saida


def hc_das_lojas():
    """{setor_id: consultores no Quadro de HC hoje}. Quadro fora do ar não derruba a tela: fica vazio."""
    try:
        from quadro_hc.servicos import quantidade_de_consultores_por_setor
        return quantidade_de_consultores_por_setor()
    except Exception:  # noqa: BLE001
        logger.warning('Gestão de metas: Quadro de HC não lido para a meta por consultor', exc_info=True)
        return {}


def _por_consultor(valor, hc):
    """Meta por consultor (01/12/2026): a meta da loja ÷ HC, todos como 100% — só para referência."""
    if valor is None or not hc:
        return None
    return float(valor) / hc


def montar(competencia, pilares=None):
    """Tudo o que a tela (e o Excel) precisam: {pilar: {'linhas': [...], 'grupos': [...], 'rede': {...}}}."""
    pilares = pilares or [p for p, _ in PILARES]
    M = competencia.mes
    meses_quad = [somar_meses(M, -i) for i in (4, 3, 2, 1)]
    mes_ano = somar_meses(M, -12)
    meses_ticket = [somar_meses(M, -i) for i in range(1, 13)]
    lojas = lojas_da_competencia(competencia)
    ids = [l.id for l in lojas]
    reais = _realizados(ids, set(meses_quad + [mes_ano] + meses_ticket), pilares)
    metas = {(m.loja_id, m.pilar): m for m in MetaLoja.objects.filter(competencia=competencia, loja_id__in=ids)}
    anteriores, comp_anterior = metas_anteriores(competencia)
    hc = hc_das_lojas()
    # Y × Y da Fixa: loja sem a quantidade do mesmo mês do ano anterior (só o R$ da planilha antiga)
    # usa a contagem do banco de vendas.
    fixa_ano_banco = None
    if 'fixa' in pilares and any(r.quantidade is None for (_l, m, p), r in reais.items() if m == mes_ano and p == 'fixa'):
        fixa_ano_banco = quantidades_fixa_do_banco(mes_ano)

    # Ticket da rede (reserva para loja sem histórico de Fixa).
    rede_pares = []
    for mes in meses_ticket:
        v = sum(float(r.valor or 0) for (lid, m, p), r in reais.items() if m == mes and p == 'fixa')
        q = sum((r.quantidade or 0) for (lid, m, p), r in reais.items() if m == mes and p == 'fixa')
        rede_pares.append((v, q))
    ticket_rede = _ticket(rede_pares)

    saida = {}
    for pilar in pilares:
        fixa = pilar == 'fixa'
        linhas = []
        for loja in lojas:
            m = metas.get((loja.id, pilar))

            def real(mes, campo='valor'):
                r = reais.get((loja.id, mes, pilar))
                if r is None:
                    return None
                if campo == 'qtd':
                    return r.quantidade
                return _f(r.valor)

            campo = 'qtd' if fixa else 'valor'
            meses = [real(mes, campo) for mes in meses_quad]
            anterior = anteriores.get((loja.id, pilar))
            if anterior is None and m is not None and m.meta_anterior_manual is not None:
                anterior = m.meta_anterior_manual
            linha = {
                'loja': loja, 'loja_id': loja.id, 'regiao': loja.regiao or '',
                'meses': meses, 'ultimo': meses[-1], 'media_quad': media(meses),
                'real_ano_anterior': real(mes_ano, campo),
                'meta_vivo': _f(m.meta_vivo) if m else None,
                'meta_anterior': _f(anterior),
                'meta': _f(m.meta) if m else None,
            }
            if fixa:
                rs = reais
                linha['meses_valor'] = [real(mes) for mes in meses_quad]
                linha['media_quad_valor'] = media(linha['meses_valor'])
                linha['meses_tv'] = [getattr(rs.get((loja.id, mes, 'fixa')), 'qtd_tv', None) for mes in meses_quad]
                linha['meses_fixa'] = [getattr(rs.get((loja.id, mes, 'fixa')), 'qtd_fixa', None) for mes in meses_quad]
                linha['real_ano_anterior_valor'] = real(mes_ano)
                linha['ano_do_banco'] = False
                # Sem venda no banco: 0 se a loja tinha o mês gravado (só sem a quantidade); loja que nem
                # existia (sem realizado e sem venda) continua sem o dado.
                if (linha['real_ano_anterior'] is None and fixa_ano_banco is not None
                        and (loja.id in fixa_ano_banco['lojas'] or (loja.id, mes_ano, 'fixa') in reais)):
                    linha['real_ano_anterior'] = fixa_ano_banco['lojas'].get(loja.id, 0)
                    linha['ano_do_banco'] = True
                pares = [(real(mes), real(mes, 'qtd')) for mes in meses_ticket]
                ticket = _ticket(pares)
                linha['ticket_da_rede'] = ticket is None and ticket_rede is not None
                linha['ticket'] = ticket if ticket is not None else ticket_rede
                linha['qtd_cns'] = m.qtd_cns if m else None
                linha['decisao'] = m.decisao if m else MetaLoja.CIMA
                calc = calcular_fixa(linha['meta'], linha['ticket'], linha['qtd_cns'], linha['decisao'])
                linha.update(calc)
                alvo = calc['nova_meta']
            else:
                alvo = linha['meta']
            linha['alvo'] = alvo
            linha['hc'] = hc.get(loja.setor_id) if loja.setor_id else None
            linha['meta_por_cn'] = _por_consultor(alvo, linha['hc'])
            if fixa:
                linha['meta_por_cn_valor'] = _por_consultor(linha['meta'], linha['hc'])
            linha.update(_comparacoes(alvo, linha))
            linhas.append(linha)

        grupos = []
        for regiao in ORDEM_REGIOES + ['']:
            do_grupo = [l for l in linhas if l['regiao'] == regiao]
            if do_grupo and (regiao or len(do_grupo) != len(linhas)):
                grupos.append(_somar(do_grupo, regiao or 'Sem região', fixa))
        saida[pilar] = {
            'linhas': linhas, 'grupos': grupos, 'rede': _somar(linhas, 'REDE', fixa), 'fixa': fixa,
        }
    contexto = {
        'meses_quad': meses_quad, 'mes_ano': mes_ano, 'mes_anterior': somar_meses(M, -1),
        'competencia_anterior': comp_anterior, 'ticket_rede': ticket_rede,
    }
    return saida, contexto


def _comparacoes(alvo, linha):
    return {
        'mxm': variacao(alvo, linha['ultimo']),
        'yxy': variacao(alvo, linha['real_ano_anterior']),
        'mxquad': variacao(alvo, linha['media_quad']),
        'mxmeta': variacao(alvo, linha['meta_anterior']),
    }


def _soma(valores):
    cheios = [v for v in valores if v is not None]
    return sum(cheios) if cheios else None


def _somar(linhas, titulo, fixa):
    """Subtotal (RJ, ES, SP) ou REDE: soma coluna a coluna, como o SUM da planilha; comparações refeitas."""
    t = {'titulo': titulo, 'qtd_lojas': len(linhas)}
    t['meses'] = [_soma(l['meses'][i] for l in linhas) for i in range(4)]
    t['ultimo'] = t['meses'][-1]
    for campo in ('media_quad', 'real_ano_anterior', 'meta_vivo', 'meta_anterior', 'meta'):
        t[campo] = _soma(l[campo] for l in linhas)
    if fixa:
        t['meses_valor'] = [_soma(l['meses_valor'][i] for l in linhas) for i in range(4)]
        t['meses_tv'] = [_soma(l['meses_tv'][i] for l in linhas) for i in range(4)]
        t['meses_fixa'] = [_soma(l['meses_fixa'][i] for l in linhas) for i in range(4)]
        t['media_quad_valor'] = _soma(l['media_quad_valor'] for l in linhas)
        for campo in ('qtd_cns', 'qtd', 'cima', 'baixo', 'nova_meta'):
            t[campo] = _soma(l[campo] for l in linhas)
        t['alvo'] = t['nova_meta']
    else:
        t['alvo'] = t['meta']
    t['hc'] = _soma(l.get('hc') for l in linhas)
    t['meta_por_cn'] = _por_consultor(t['alvo'], t['hc'])
    if fixa:
        t['meta_por_cn_valor'] = _por_consultor(t['meta'], t['hc'])
    t.update(_comparacoes(t['alvo'], t))
    return t


def linha_da_loja(competencia, loja, pilar):
    """A linha recalculada de uma loja (a resposta do salvamento automático)."""
    dados, _ = montar(competencia, [pilar])
    for linha in dados[pilar]['linhas']:
        if linha['loja_id'] == loja.id:
            return linha
    return None


# ---------------------------------------------------------------------------
# Gravação (com histórico)
# ---------------------------------------------------------------------------
def _txt(valor):
    if valor is None:
        return ''
    if isinstance(valor, Decimal):
        valor = valor.normalize()
        return '{:f}'.format(valor)
    return str(valor)


def registrar(competencia, loja, pilar, campo, antes, depois, user, origem):
    if _txt(antes) == _txt(depois):
        return
    HistoricoMeta.objects.create(
        competencia=competencia, loja=loja, loja_nome=loja.nome if loja else '', pilar=pilar or '', campo=campo,
        antes=_txt(antes)[:60], depois=_txt(depois)[:60], origem=origem[:60],
        por=user if getattr(user, 'is_authenticated', False) else None,
        por_nome=((user.get_full_name() or user.username) if getattr(user, 'is_authenticated', False) else '')[:200])


CAMPOS_EDITAVEIS = ('meta', 'qtd_cns', 'decisao')


@transaction.atomic
def salvar_campo(competencia, loja, pilar, campo, valor, user, origem='Digitado'):
    """Grava um campo de uma linha. Fixa: a nova meta é recalculada e guardada junto."""
    if competencia.fechada:
        raise PermissionError('A competência está fechada.')
    if campo not in CAMPOS_EDITAVEIS:
        raise ValueError('Campo desconhecido.')
    if pilar not in dict(PILARES):
        raise ValueError('Pilar desconhecido.')
    if campo in ('qtd_cns', 'decisao') and pilar != 'fixa':
        raise ValueError('Esse campo só existe na Fixa.')
    m, _ = MetaLoja.objects.select_for_update().get_or_create(competencia=competencia, loja=loja, pilar=pilar)
    if campo == 'meta':
        novo = numero(valor)
        if novo is not None:
            if novo < 0:
                raise ValueError('A meta não pode ser negativa.')
            if novo >= Decimal('1e12'):
                raise ValueError('Valor grande demais.')
            novo = novo.quantize(Decimal('0.01'))
    elif campo == 'qtd_cns':
        novo = numero(valor)
        if novo is not None:
            if novo < 0 or novo != novo.to_integral_value() or novo > 999:
                raise ValueError('Consultores: um número inteiro de 0 a 999.')
            novo = int(novo)
    else:
        novo = str(valor or '').upper()
        if novo not in (MetaLoja.CIMA, MetaLoja.BAIXO):
            raise ValueError('Decisão: Cima ou Baixo.')
    antes = getattr(m, campo)
    setattr(m, campo, novo)
    m.atualizado_por = user if getattr(user, 'is_authenticated', False) else None
    m.save()
    registrar(competencia, loja, pilar, campo, antes, novo, user, origem)
    if pilar == 'fixa':
        atualizar_nova_meta(competencia, loja, m, user, origem)
    return m


def avisar_painel_de_vendas():
    """update() e bulk_create() não disparam sinal: sem isto /vendas/ mostraria a meta antiga por até 10 minutos."""
    from django.db import transaction

    from vendas.indicadores import tocar
    transaction.on_commit(tocar)


def atualizar_nova_meta(competencia, loja, m, user, origem):
    linha = linha_da_loja(competencia, loja, 'fixa')
    nova = linha['nova_meta'] if linha else None
    if m.nova_meta != nova:
        antes = m.nova_meta
        MetaLoja.objects.filter(pk=m.pk).update(nova_meta=nova)
        m.nova_meta = nova
        avisar_painel_de_vendas()
        registrar(competencia, loja, 'fixa', 'nova_meta', antes, nova, user, origem)


ORIGENS = {
    'meta_vivo': 'Meta Vivo',
    'media_quad': 'Média do quadrimestre',
    'meta_anterior': 'Meta do mês anterior',
    'real_ano_anterior': 'Real do ano anterior',
    'ultimo': 'Realizado do último mês',
}


@transaction.atomic
def preencher(competencia, pilar, origem, percentual=0, arredondar=0, somente_vazias=False, user=None):
    """Preenchimento rápido: a meta de todas as lojas = referência × (1 + x%), arredondada.

    Na Fixa tudo é quantidade (01/12/2026): média, último mês, ano anterior, meta Vivo e meta anterior entram
    como estão, e a meta sai inteira (para cima).
    """
    if competencia.fechada:
        raise PermissionError('A competência está fechada.')
    if origem not in ORIGENS:
        raise ValueError('Origem desconhecida.')
    dados, _ = montar(competencia, [pilar])
    fator = 1 + float(percentual or 0) / 100
    alteradas = 0
    rotulo = 'Preenchimento: {}{}'.format(ORIGENS[origem], ' {:+g}%'.format(float(percentual)) if percentual else '')
    for linha in dados[pilar]['linhas']:
        if somente_vazias and linha['meta'] is not None:
            continue
        base = linha[origem]
        if base is None:
            continue
        valor = base * fator
        if arredondar:
            valor = round(valor / arredondar) * arredondar
        valor = Decimal(_arred_cima(valor)) if pilar == 'fixa' else Decimal(str(round(valor, 2)))
        salvar_campo(competencia, linha['loja'], pilar, 'meta', valor, user, origem=rotulo[:60])
        alteradas += 1
    return alteradas


@transaction.atomic
def fechar(competencia, user):
    """Fecha a competência. Antes, a loja/pilar que ainda não foi dividida entre os consultores ganha a
    divisão do Quadro de HC (01/12/2026: depois do fechamento, o quadro mostra a meta de cada um)."""
    divididas = completar_divisoes(competencia, user)
    competencia.status = Competencia.FECHADA
    competencia.fechada_por = user
    competencia.fechada_em = timezone.now()
    competencia.save(update_fields=['status', 'fechada_por', 'fechada_em'])
    registrar(competencia, None, '', 'status', 'Aberta', 'Fechada', user, 'Fechar competência')
    return divididas


def completar_divisoes(competencia, user, hoje=None):
    """Divide (como o botão Salvar) cada loja/pilar com meta e sem divisão gravada. Não refaz o que já
    foi dividido — a não ser que a regra de meta de algum CN tenha mudado depois da divisão
    (``aplicar_regras_de_meta``, 03/12/2026). Devolve quantas loja/pilar foram divididas agora."""
    from quadro_hc.servicos import consultores_por_setor, desligados_para_meta

    from .models import MetaConsultor
    ja, na_loja = set(), defaultdict(set)
    for loja_id, pilar, uid in (MetaConsultor.objects.filter(competencia=competencia)
                                .values_list('loja_id', 'pilar', 'colaborador_id')):
        ja.add((loja_id, pilar))
        na_loja[loja_id].add(uid)
    por_setor = desligados = None
    feitas = 0
    for loja in LojaMeta.objects.filter(ativa=True, setor__isnull=False).select_related('setor'):
        for pilar, _nome in PILARES:
            if (loja.id, pilar) in ja:
                continue
            total, _casas = total_para_dividir(competencia, loja, pilar)
            if total is None:
                continue
            if por_setor is None:
                por_setor = consultores_por_setor(hoje)
                desligados = desligados_para_meta(competencia.mes, hoje)
            consultores = _com_desligados(por_setor.get(loja.setor_id), desligados.get(loja.setor_id),
                                          na_loja[loja.id])
            if not consultores:
                continue
            _gravar_divisao(competencia, loja, pilar, user, consultores, 'Fechar competência')
            feitas += 1
    return feitas + len(aplicar_regras_de_meta(competencia, user, hoje=hoje, por_setor=por_setor))


def _com_desligados(consultores, desligados, ids_na_divisao):
    """Os consultores do quadro mais quem foi desligado no mês da competência e ainda recebe a meta dela
    (30/12/2026): quem já estava na divisão (``ids_na_divisao``) ou ganhou meta no quadro depois de sair.
    Para tirar alguém daqui, escolha "Sem meta" no Quadro de HC. Vêm no fim: o centavo que sobra é de quem está."""
    return [*(consultores or []),
            *(d for d in desligados or [] if d['user'].id in ids_na_divisao or d['escolhida'])]


ORIGEM_REGRAS = 'Regra de meta do CN mudou'


def aplicar_regras_de_meta(competencia, user, lojas=None, pilares=None, hoje=None, por_setor=None, pessoa_id=None):
    """Divide de novo a loja/pilar em que a regra de meta de algum CN mudou depois da divisão (03/12/2026).

    Pedido: "Ao Sincronizar as metas, deve lembrar das regras de meta de cada CN, 100%, 80%, 60%, sem Meta
    e Proporcional. Dividindo de forma Correta para refletir certo em /power-bi/metas/".

    A ``MetaConsultor`` guarda o percentual do CN no momento da divisão. Quando a regra muda depois no
    Quadro de HC (ex.: 100% → Sem meta, ou os dias úteis do Proporcional), a divisão gravada ficava velha e
    a sincronização levava a velha para o Power BI. Aqui a loja/pilar é refeita como no botão Salvar
    (consultores e regras de hoje no quadro). Loja/pilar em que ninguém mudou de regra fica como está: o
    que foi acertado à mão continua. Devolve [(LojaMeta, pilar)] refeitas.

    ``pessoa_id`` (03/12/2026, a % do CN mudou no Quadro de HC): a loja/pilar também é refeita quando essa
    pessoa é consultora da loja no quadro e não tem meta nenhuma dela na loja naquela competência (chegou
    depois da divisão). Quem foi tirado à mão de um pilar, mas está nos outros, continua fora dele.

    Quem foi desligado no mês da competência continua na divisão em que estava (``_com_desligados``).
    """
    from quadro_hc.servicos import desligados_para_meta

    from .models import MetaConsultor

    qs = MetaConsultor.objects.filter(competencia=competencia, colaborador__isnull=False)
    if lojas is not None:
        qs = qs.filter(loja_id__in=list(lojas))
    if pilares is not None:
        qs = qs.filter(pilar__in=list(pilares))
    gravadas = defaultdict(dict)
    for loja_id, pilar, colaborador_id, pct in qs.values_list('loja_id', 'pilar', 'colaborador_id', 'percentual'):
        gravadas[(loja_id, pilar)][colaborador_id] = pct
    if not gravadas:
        return []
    lojas_da_pessoa = set()
    if pessoa_id is not None:
        lojas_da_pessoa = set(MetaConsultor.objects.filter(competencia=competencia, colaborador_id=pessoa_id)
                              .values_list('loja_id', flat=True))
    if por_setor is None:
        from quadro_hc.servicos import consultores_por_setor
        por_setor = consultores_por_setor(hoje)
    desligados = desligados_para_meta(competencia.mes, hoje)
    lojas_meta = {l.id: l for l in LojaMeta.objects.filter(pk__in={k[0] for k in gravadas}, ativa=True,
                                                            setor__isnull=False).select_related('setor')}
    ordem = {p: i for i, (p, _n) in enumerate(PILARES)}
    refeitas = []
    for (loja_id, pilar), pcts in sorted(gravadas.items(), key=lambda kv: (kv[0][0], ordem.get(kv[0][1], 99))):
        loja = lojas_meta.get(loja_id)
        if not loja:
            continue
        consultores = _com_desligados(por_setor.get(loja.setor_id), desligados.get(loja.setor_id), pcts)
        regra = {c['user'].id: int(round(c['percentual'])) for c in consultores}
        mudou = any(uid in regra and regra[uid] != pct for uid, pct in pcts.items())
        faltava = pessoa_id is not None and pessoa_id in regra and loja_id not in lojas_da_pessoa
        if not (mudou or faltava):
            continue
        if total_para_dividir(competencia, loja, pilar)[0] is None:
            continue
        _gravar_divisao(competencia, loja, pilar, user, consultores, ORIGEM_REGRAS)
        refeitas.append((loja, pilar))
    return refeitas


def reabrir(competencia, user):
    competencia.status = Competencia.ABERTA
    competencia.save(update_fields=['status'])
    registrar(competencia, None, '', 'status', 'Fechada', 'Aberta', user, 'Reabrir competência')


def recalcular_fixa(competencia, user=None, origem='Recalculado'):
    """Depois de importar realizado (o ticket muda), a nova meta da Fixa é refeita."""
    if competencia.fechada:
        return
    dados, _ = montar(competencia, ['fixa'])
    metas = {m.loja_id: m for m in MetaLoja.objects.filter(competencia=competencia, pilar='fixa')}
    for linha in dados['fixa']['linhas']:
        m = metas.get(linha['loja_id'])
        if m and m.nova_meta != linha['nova_meta']:
            antes = m.nova_meta
            MetaLoja.objects.filter(pk=m.pk).update(nova_meta=linha['nova_meta'])
            registrar(competencia, linha['loja'], 'fixa', 'nova_meta', antes, linha['nova_meta'], user, origem)
            avisar_painel_de_vendas()


def sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c))


# ---------------------------------------------------------------------------
# Divisão da meta da loja entre os consultores (botão "Salvar" da linha)
# ---------------------------------------------------------------------------
CHEIA = 100


def dividir_meta_loja(total, consultores, casas=2):
    """Divide ``total`` entre ``consultores`` = [(chave, percentual), …] → [(chave, percentual, parte), …].

    Regra do dono (07/12/2026): a meta da loja é dividida pelo PESO (% CN) de cada consultor.
    - peso = percentual ÷ 100 (100% = 1; 80% = 0,8; 60% = 0,6; Proporcional = DU ÷ DU do mês; Sem meta = 0);
    - parte = total ÷ soma dos pesos × peso do consultor. Com todos em 100%, a soma dos pesos é o
      número de consultores e a divisão fica igual (total ÷ N);
      ex.: 1.000 com 100%, 100% e 50% (soma 2,5) → 400, 400 e 200;
    - todos com Sem meta: ninguém recebe (o quadro mostra a falta);
    - arredondamento: ``casas`` = 2 (centavos) ou 0 (quantidade inteira), para baixo. A soma bate
      exatamente com o total: o resto sai uma unidade (centavo ou inteiro) por vez a partir de quem
      tem o maior peso, na ordem da lista.

    Antes (17/11 a 07/12/2026) o 80%/60% era tirado da divisão igual e a sobra ia para os de 100%,
    o que deixava o 80% com ~77% da meta de quem tem 100%.

    Função pura (sem banco): a ordem da saída é a da entrada.
    """
    unidade = Decimal(1).scaleb(-int(casas))
    total = Decimal(str(total)) if not isinstance(total, Decimal) else total
    if total < 0:
        raise ValueError('A meta não pode ser negativa.')
    total = total.quantize(unidade)
    # O percentual pode ser fracionário (Proporcional: 100 × DU que vai trabalhar ÷ DU do mês)
    # e 0 (Sem meta: fica com 0, e a parte dele se divide entre os outros pelo peso).
    itens = [(chave, Decimal(str(pct))) for chave, pct in consultores]
    if not itens:
        return []
    if any(p < 0 or p > CHEIA for _, p in itens):
        raise ValueError('Percentual de meta inválido.')

    soma_pct = sum(p for _, p in itens)
    if not soma_pct:  # todos sem meta: ninguém recebe (o quadro mostra a falta)
        return [(chave, p, Decimal(0).quantize(unidade)) for chave, p in itens]
    partes = [(total * p / soma_pct).quantize(unidade, rounding='ROUND_FLOOR') for _, p in itens]
    recebem = sorted((i for i, (_, p) in enumerate(itens) if p > 0), key=lambda i: (-itens[i][1], i))
    falta = total - sum(partes)
    k = 0
    while falta > 0:
        partes[recebem[k % len(recebem)]] += unidade
        falta -= unidade
        k += 1
    return [(chave, p, partes[i]) for i, (chave, p) in enumerate(itens)]


def total_para_dividir(competencia, loja, pilar):
    """(total, casas): Fixa divide a nova meta (quantidade inteira); os outros pilares, a meta em R$."""
    m = MetaLoja.objects.filter(competencia=competencia, loja=loja, pilar=pilar).first()
    if pilar == 'fixa':
        return (Decimal(m.nova_meta) if m and m.nova_meta is not None else None), 0
    return (m.meta if m else None), 2


@transaction.atomic
def dividir_e_gravar(competencia, loja, pilar, user, hoje=None):
    """Pega os consultores da loja no Quadro de HC e grava a meta de cada um (refaz a divisão inteira)."""
    from quadro_hc.servicos import consultores_da_loja, desligados_para_meta

    from .models import MetaConsultor

    if competencia.fechada:
        raise PermissionError('A competência está fechada.')
    if pilar not in dict(PILARES):
        raise ValueError('Pilar desconhecido.')
    total, casas = total_para_dividir(competencia, loja, pilar)
    if total is None:
        raise ValueError('Defina a meta da loja antes de salvar.' if pilar != 'fixa' else
                         'A Fixa ainda não tem nova meta (meta R$ e ticket médio): nada a dividir.')
    if not loja.setor_id:
        raise ValueError('A loja {} não está ligada a um setor do portal (aba Lojas): não dá para achar os '
                         'consultores no Quadro de HC.'.format(loja.nome))
    da_loja = MetaConsultor.objects.filter(competencia=competencia, loja=loja)
    ids = set(da_loja.filter(pilar=pilar).values_list('colaborador_id', flat=True)
              or da_loja.values_list('colaborador_id', flat=True))
    consultores = _com_desligados(consultores_da_loja(loja.setor_id, hoje),
                                  desligados_para_meta(competencia.mes, hoje).get(loja.setor_id), ids)
    if not consultores:
        raise ValueError('O Quadro de HC não tem consultor na {}.'.format(loja.setor.name))
    return _gravar_divisao(competencia, loja, pilar, user, consultores, 'Botão Salvar (Quadro de HC)')


def _gravar_divisao(competencia, loja, pilar, user, consultores, origem):
    from .models import MetaConsultor
    total, casas = total_para_dividir(competencia, loja, pilar)
    partes = dividir_meta_loja(total, [(c['user'], c['percentual']) for c in consultores], casas)
    antes = MetaConsultor.objects.filter(competencia=competencia, loja=loja, pilar=pilar)
    n_antes = antes.count()
    antes.delete()
    autor = user if getattr(user, 'is_authenticated', False) else None
    MetaConsultor.objects.bulk_create([
        MetaConsultor(competencia=competencia, loja=loja, pilar=pilar, colaborador=u,
                      colaborador_nome=(u.get_full_name() or u.username)[:200], percentual=int(round(pct)), meta=parte,
                      meta_loja=total, qtd_consultores=len(partes), gerado_por=autor)
        for u, pct, parte in partes])
    avisar_painel_de_vendas()
    registrar(competencia, loja, pilar, 'divisao_consultores',
              '{} consultor(es)'.format(n_antes) if n_antes else '',
              '{} consultor(es) · {}'.format(len(partes), _txt(total)), user, origem)
    n = len(partes)
    # Regra por peso (07/12/2026): "base" = meta de quem tem 100% = total ÷ soma dos pesos.
    soma_pesos = sum(Decimal(str(p)) for _, p, _v in partes) / CHEIA
    base = total / soma_pesos if soma_pesos else Decimal(0)
    return {
        'total': float(total), 'casas': casas, 'n': n, 'base': float(base),
        'soma_pesos': float(round(soma_pesos, 4)),
        'cheios': sum(1 for _, p, _v in partes if p == CHEIA),
        'itens': [{'id': u.id, 'nome': u.get_full_name() or u.username, 'percentual': float(round(p, 1)), 'meta': float(v)}
                  for u, p, v in partes],
        'qtd_cns': (MetaLoja.objects.filter(competencia=competencia, loja=loja, pilar='fixa')
                    .values_list('qtd_cns', flat=True).first() if pilar == 'fixa' else None),
    }


def divisoes_da_competencia(competencia):
    """{(loja_id, pilar): [MetaConsultor, …]} — para a tela mostrar o que já foi dividido."""
    from django.db import DatabaseError

    from .models import MetaConsultor
    mapa = {}
    try:
        with transaction.atomic():  # servidor sem a tabela (migrate pendente) não derruba a tela
            for mc in MetaConsultor.objects.filter(competencia=competencia).order_by('id'):
                mapa.setdefault((mc.loja_id, mc.pilar), []).append(mc)
    except DatabaseError:
        return {}
    return mapa


# ---------------------------------------------------------------------------
# Realizado até o momento (o mês da competência, ao vivo do banco de vendas)
# ---------------------------------------------------------------------------
AGORA_CACHE_SEGUNDOS = 600


def realizado_ate_agora(competencia, forcar=False, hoje=None):
    """O que cada loja já vendeu no mês da competência, pilar a pilar.

    Vem do banco de vendas (Vivo GO), com as mesmas regras do realizado importado, guardado
    por 10 minutos. Sem banco, usa o realizado já gravado do mês (se houver).
    Devolve {'situacao': 'banco'|'gravado'|'futuro'|'sem_dados', 'lojas': {pilar: {loja_id: {...}}},
    'atualizado_em': iso, 'erro': ''}.
    """
    from django.core.cache import cache

    from . import importacao

    hoje = hoje or timezone.localdate()
    mes = primeiro_dia(competencia.mes)
    if mes > hoje:
        return {'situacao': 'futuro', 'lojas': {}, 'atualizado_em': None, 'erro': ''}
    chave = f'gestao_metas:ate_agora:{mes:%Y-%m}'
    guardado = None if forcar else cache.get(chave)
    if guardado is not None:
        return guardado
    lojas = {p: {} for p, _ in PILARES}
    erro = ''
    try:
        agregado = importacao.buscar_mes_no_banco(mes)
        mapa = MapaLojas()
        for (pdv, _mes, pilar), (valor, tv, fx) in agregado.items():
            loja = mapa.achar(pdv)
            if loja is None or pilar not in lojas:
                continue
            atual = lojas[pilar].setdefault(loja.id, {'valor': 0.0, 'tv': 0, 'fixa': 0})
            atual['valor'] += float(valor or 0)
            atual['tv'] += int(tv or 0)
            atual['fixa'] += int(fx or 0)
        situacao = 'banco'
    except Exception as exc:  # noqa: BLE001 — banco fora do ar: mostra o que já foi gravado
        erro = str(exc)[:200]
        for r in Realizado.objects.filter(mes=mes):
            if r.pilar in lojas:
                lojas[r.pilar][r.loja_id] = {'valor': _f(r.valor) or 0.0, 'tv': r.qtd_tv or 0, 'fixa': r.qtd_fixa or 0,
                                             'qtd': r.quantidade}
        situacao = 'gravado' if any(lojas.values()) else 'sem_dados'
    for por_loja in lojas.values():
        for dados in por_loja.values():
            dados['valor'] = round(dados['valor'], 2)
            dados.setdefault('qtd', dados['tv'] + dados['fixa'])
    resultado = {'situacao': situacao, 'lojas': lojas, 'atualizado_em': timezone.localtime().isoformat(), 'erro': erro,
                 'mes': f'{mes:%Y-%m}'}
    if situacao == 'banco':
        cache.set(chave, resultado, AGORA_CACHE_SEGUNDOS)
    return resultado
