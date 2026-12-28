"""A ficha que abre ao clicar no nome de alguém no Quadro de HC (28/12/2026).

Pedido: "Quando clicar no nome da pessoa: Mostre Quais são os atingimentos em porcentagem e receita, valor de
remuneração total que ganhou e se teve histórico".

* **Mês fechado**: o retrato mensal da planilha de comissão (``CommissionUserReferenceHistory``) dá a % por pilar e a
  remuneração; a receita é a da base de pagamento da mesma versão. São as fontes de /users/commission/.
* **Mês corrente**: os números de /vendas/ (Painel), porque a planilha do mês ainda não existe.
* **Quem vê**: a ficha é de quem acessa o quadro; a **remuneração** segue o recorte do comissionamento
  (``commission_historico._escopo``) e a versão "Somente atingimentos" não mostra nenhum R$.
"""
import logging
from datetime import date

from django.db.models import Q
from django.utils import timezone

from .models import MovimentacaoHC
from .servicos import historico_por_pessoa, nome_completo

logger = logging.getLogger(__name__)

# (pilar na planilha, pilar na base de pagamento, rótulo), na ordem da tela de comissão.
PILARES = [('MOVEL', 'movel', 'Móvel'), ('FIXA', 'fixa', 'Fixa'), ('SMART', 'smartphone', 'Smartphone'),
           ('ELETRO', 'eletronicos', 'Eletrônicos'), ('ESSEN', 'essenciais', 'Essenciais'), ('SEG', 'seguro', 'Seguro'),
           ('SVA', 'sva', 'SVA')]


def _cor(pct):
    return '' if pct is None else ('ok' if pct >= 100 else ('atencao' if pct >= 70 else 'ruim'))


def _pct(v):
    """87,3% · 112%"""
    if v is None:
        return '—'
    v = round(float(v), 1)
    return (f'{v:.0f}' if v == int(v) else f'{v:.1f}'.replace('.', ',')) + '%'


def _comissoes(pessoa, quem):
    """As linhas de comissão da pessoa que ``quem`` pode conhecer, da mais nova para a mais velha."""
    from users import commission_historico as ch
    from users.commission_liberacao import pode_ver_versao
    from users.commission_views import get_user_role, is_user_superadmin
    nome = ch.normalizar(nome_completo(pessoa))
    linhas = ch.linhas_do_historico(ver_rascunho=is_user_superadmin(quem), filtro=Q(user=pessoa) | Q(user=None))
    linhas = [x for x in linhas if (x['user_id'] == pessoa.pk or ch.normalizar(x['pessoa']) == nome)
              and pode_ver_versao(quem, x['versao'])]
    com_valor = {id(x) for x in ch._escopo(quem, get_user_role(quem), linhas)}
    for x in linhas:
        x['ve_remuneracao'] = id(x) in com_valor
        x['so_atingimentos'] = bool(x['versao'] and x['versao'].somente_atingimentos)
        x['valor'] = x['recebido'] if x['ve_remuneracao'] and not x['so_atingimentos'] else None
        x['cargo_rotulo'] = ch.CARGOS.get(x['cargo'], x['cargo'])
    return sorted(linhas, key=lambda x: x['chave_mes'], reverse=True)


def _receita_da_base(pessoa, linha):
    """{pilar: {total, pago, exclusao}} da base de pagamento da versão daquele mês, ou ``None`` se ela não abrir."""
    from users import commission_views as cv
    v = linha['versao']
    urls = {'comissao': v.excel_comissao_url, 'vendas': v.excel_vendas_url, 'base_pagamento': v.excel_base_pagamento_url,
            'base_exclusao': v.excel_base_exclusao_url}
    sufixo = f"{v.year}_{v.month:02d}_{v.contestacao_phase or 'pos'}"
    try:
        if linha['papel'] == 'coordenador':
            return cv.fetch_metas_por_pilar_coordenador(nome_completo(pessoa), urls=urls, cache_suffix=sufixo)
        gerente = linha['papel'] == 'gerente'
        return cv.fetch_metas_por_pilar(linha['pessoa'], gerente, str(linha['dados'].get('PDV') or '').strip() or None,
                                        urls=urls, cache_suffix=sufixo)
    except Exception:  # noqa: BLE001 — a % e a remuneração vêm do banco; sem a planilha, só a receita falta
        logger.exception('Ficha do quadro: a base de pagamento de %s não abriu', linha['chave_mes'])
        return None


def _mes_fechado(pessoa, linha):
    from users.commission_views import convert_percentage, e_numero, safe_float
    base = None if linha['so_atingimentos'] else _receita_da_base(pessoa, linha)
    # Sem conseguir baixar a planilha, a leitura devolve tudo zerado em vez de falhar.
    if base and not any(r.get('total') for r in base.values()) and linha['recebido']:
        base = None
    sem_ligacao = False
    if base is None and linha['papel'] == 'coordenador' and not linha['so_atingimentos']:
        from users.coordenacoes import coordenacoes_do_usuario
        sem_ligacao = not coordenacoes_do_usuario(pessoa)
    pilares = []
    for coluna, chave, rotulo in PILARES:
        bruto = linha['dados'].get(f'%ATING_{coluna}_1')
        pct = convert_percentage(safe_float(bruto)) if e_numero(bruto) else None
        r = (base or {}).get(chave) or {}
        pilares.append({'rotulo': rotulo, 'pct': pct, 'pct_txt': _pct(pct), 'cor': _cor(pct),
                        'barra': round(min(pct or 0, 100)), 'receita': r.get('total') if base else None,
                        'excluida': r.get('exclusao') or 0})
    aviso = ''
    if linha['so_atingimentos']:
        aviso = 'Esta versão está em "Somente atingimentos": os valores em R$ não aparecem.'
    elif sem_ligacao:
        aviso = ('Sem receita: falta ligar a coordenação a esta pessoa em Comissão > Coordenações '
                 '(a planilha traz o nome da coordenação).')
    elif base is None:
        aviso = 'Não deu para ler a receita na planilha agora. Tente de novo em instantes.'
    return {'chave': linha['chave_mes'], 'rotulo': linha['rotulo_mes'], 'corrente': False, 'pilares': pilares,
            'total': sum(p['receita'] or 0 for p in pilares) if base else None, 'aviso': aviso,
            'de_quem': 'da loja' if linha['papel'] == 'gerente' else ('da carteira' if linha['papel'] == 'coordenador' else '')}


def _mes_corrente(pessoa, hoje):
    """O mês em andamento pelo painel de Vendas; ``None`` sem venda nem meta (ou para quem não vende)."""
    try:
        from users.commission_historico import MONTH_NAMES_PT
        from vendas import indicadores as ind
        from vendas import meu_resultado as mr
        from vendas import painel as pn
        papel, rec = mr.escopo(pessoa)
        if papel == mr.REDE:
            return None
        ctx = pn.Ctx(hoje, rec, hoje=hoje)
        contas, somas = ctx.total(), ind.somar(ctx.fs_mes)
    except Exception:  # noqa: BLE001 — a ficha abre mesmo sem o módulo de vendas
        logger.exception('Ficha do quadro: o mês corrente de %s não montou', pessoa.pk)
        return None
    if not any(c['real'] or c['meta'] for c in contas.values()):
        return None
    pilares = []
    for p, rotulo in ind.PILARES:
        c = contas[p]
        ate = c['ating_ate'] * 100 if c['ating_ate'] is not None else None
        em_qtd = p in ind.EM_QTD
        pilares.append({'rotulo': rotulo, 'pct': c['ating_mes'] * 100 if c['ating_mes'] is not None else None, 'ate': ate,
                        'pct_txt': _pct(c['ating_mes'] * 100 if c['ating_mes'] is not None else None), 'ate_txt': _pct(ate),
                        'cor': _cor(ate), 'barra': round(min((c['ating_mes'] or 0) * 100, 100)), 'receita': None if em_qtd else c['real'],
                        'qtd': int(c['real'] or 0) if em_qtd else None, 'excluida': 0})
    return {'chave': f'{hoje:%Y-%m}', 'rotulo': f'{MONTH_NAMES_PT[hoje.month][:3]}/{hoje.year}', 'corrente': True, 'vendeu': any(c['real'] for c in contas.values()),
            'pilares': pilares,
            'total': sum(s['valor'] for p, s in somas.items() if p not in ind.EM_QTD), 'aviso': '',
            'de_quem': {mr.GERENTE: 'da loja', mr.COORDENADOR: 'da carteira'}.get(papel, '')}


def montar(pessoa, quem, mes='', hoje=None):
    hoje = hoje or timezone.localdate()
    linhas = _comissoes(pessoa, quem)
    fechados = {}
    for x in linhas:                                   # duas abas no mesmo mês (mudou de cargo): vale a primeira
        fechados.setdefault(x['chave_mes'], x)
    corrente = _mes_corrente(pessoa, hoje)
    if corrente and corrente['chave'] in fechados:     # a planilha do mês já saiu: é ela que vale
        corrente = None
    meses = ([{'chave': corrente['chave'], 'rotulo': corrente['rotulo']}] if corrente else []) + \
            [{'chave': k, 'rotulo': x['rotulo_mes']} for k, x in fechados.items()]
    if mes in fechados:
        aberto = _mes_fechado(pessoa, fechados[mes])
    elif corrente and (mes == corrente['chave'] or corrente['vendeu'] or not fechados):
        aberto = corrente          # sem venda no mês, a ficha abre no último mês fechado
    else:
        aberto = _mes_fechado(pessoa, next(iter(fechados.values()))) if fechados else None
    # Rascunho ainda não foi pago: aparece no histórico, mas não entra no que a pessoa ganhou.
    pagos = [x for x in linhas if x['valor'] is not None and not x['rascunho']]
    movimentos = historico_por_pessoa([pessoa.pk], limite=30).get(pessoa.pk, [])
    agendadas = MovimentacaoHC.objects.filter(colaborador=pessoa, situacao=MovimentacaoHC.AGENDADA).order_by('data', 'id')
    casa = (hoje - pessoa.admission_date).days if isinstance(pessoa.admission_date, date) else None
    return {
        'pessoa': pessoa, 'nome': nome_completo(pessoa), 'loja': pessoa.sector.name if pessoa.sector_id else 'sem loja',
        'dias_de_casa': casa if casa is not None and casa >= 0 else None,
        'meses': meses, 'aberto': aberto,
        'linhas': linhas, 've_remuneracao': not linhas or any(x['ve_remuneracao'] for x in linhas),
        'ultima': pagos[0] if pagos else None, 'soma': sum(x['valor'] for x in pagos),
        'media': sum(x['valor'] for x in pagos) / len({x['chave_mes'] for x in pagos}) if pagos else 0,
        'desde': pagos[-1]['rotulo_mes'] if pagos else '', 'n_meses': len({x['chave_mes'] for x in pagos}),
        'movimentos': movimentos, 'agendadas': agendadas,
    }
