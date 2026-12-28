"""/financeiro/caixa/: o caixa da rede no dia, o de uma loja dia a dia e o botão de fechar (as contas: caixa_loja.py)."""
from datetime import timedelta
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from vendas.permissions import can_access_vendas

from . import caixa_loja as cxl
from . import fechamento as fch
from .models import ConfiguracaoFechamento
from .permissoes import exige, pode
from .views import Invalido, dinheiro, lojas_do

DIAS_NA_LISTA = 10
ORIGENS = {'fechado': 'contado no caixa fechado de {dia}', 'corrente': 'segue o último caixa fechado',
           'contagem': 'saldo da Contagem de Caixa de {dia}', 'fixada': 'abertura fixada do mês',
           'vazia': 'sem saldo anterior'}


def _ler_dia(texto):
    """O dia pedido, nunca no futuro; sem pedido (ou torto), hoje."""
    hoje = timezone.localdate()
    try:
        dia = parse_date((texto or '').strip())
    except ValueError:
        dia = None
    return min(dia, hoje) if dia else hoje


def _url(loja, dia):
    return f"{reverse('financeiro:caixa')}?loja={loja.id}&data={dia.isoformat()}"


def _situar(user, linha, config):
    """O que a tela diz do dia: a situação e se a pessoa pode mexer."""
    f, dia = linha['f'], linha['data']
    estado, prazo = fch.situacao(dia, f, config)
    linha.update(estado=estado, prazo=prazo, pode_alterar=not linha['bloqueado'] and fch.pode_alterar(user, dia, f, config),
                 origem_texto=ORIGENS[linha['origem']].format(dia=f"{linha['abertura_de']:%d/%m}" if linha['abertura_de'] else ''))
    if linha['pendentes']:
        linha['origem_texto'] += f", mais {cxl.reais(linha['pendentes'])} de vendas em dinheiro ainda sem a base do SAP"
    return linha


def contexto_da_rede(request, lojas):
    """Sem loja escolhida: o caixa de todas as lojas da pessoa no dia."""
    dia, hoje, config = _ler_dia(request.GET.get('data')), timezone.localdate(), ConfiguracaoFechamento.atual()
    do_dia = cxl.do_dia(lojas, dia)
    linhas = [{**_situar(request.user, do_dia[l.id], config), 'loja': l} for l in lojas]
    return {'dia': dia, 'hoje': hoje, 'linhas': linhas, 'fechados': sum(1 for x in linhas if x['fechado']),
            'dia_anterior': dia - timedelta(days=1), 'dia_seguinte': dia + timedelta(days=1),
            'totais': {c: sum((x[c] for x in linhas), cxl.ZERO) for c in ('abertura', 'movimento', 'entradas', 'saidas', 'esperado')}}


def contexto_da_loja(request, loja):
    """Os últimos dias da loja, com o dia escolhido aberto para conferir."""
    user, dia, hoje = request.user, _ler_dia(request.GET.get('data')), timezone.localdate()
    config = ConfiguracaoFechamento.atual()
    ate = hoje if dia > hoje - timedelta(days=DIAS_NA_LISTA) else dia + timedelta(days=DIAS_NA_LISTA // 2)
    linhas = cxl.dias([loja], ate - timedelta(days=DIAS_NA_LISTA - 1), ate)[loja.id]
    linhas = [_situar(user, x, config) for x in reversed(linhas)]
    aberto = next(x for x in linhas if x['data'] == dia)
    return {'dia': dia, 'hoje': hoje, 'linhas': linhas, 'aberto': aberto, 'opcoes': cxl.opcoes(user, loja),
            'vendas_dinheiro': cxl.vendas_em_dinheiro(loja.id, dia), 've_vendas': can_access_vendas(user), 'relatorios': _relatorios(user, loja, dia),
            'pode_reabrir': aberto['bloqueado'] and fch.pode_editar(user) and fch.lojas_de(user).filter(pk=loja.id).exists(),
            'url_do_dia': _url(loja, dia)}


def _relatorios(user, loja, dia):
    """As outras telas já na loja e no dia; só as que a pessoa pode abrir."""
    from contagem_caixa.permissions import lojas_das_sangrias, lojas_do_usuario

    iso, volta = dia.isoformat(), quote(_url(loja, dia))
    links = []
    if fch.pode_ver(user) and fch.lojas_de(user).filter(pk=loja.id).exists():
        links.append(('Fechamento de caixa', 'fa-cash-register', f"{reverse('financeiro:fechamento')}?data={iso}&loja={loja.id}"))
    if lojas_do_usuario(user).filter(id=loja.id).exists():
        links.append(('Contagem de Caixa do mês', 'fa-calculator',
                      f"{reverse('contagem_caixa:loja_detalhe', args=[loja.id])}?mes={dia.month}&ano={dia.year}"))
    if lojas_das_sangrias(user).filter(id=loja.id).exists():
        sangrias = f"{reverse('contagem_caixa:sangrias')}?loja={loja.id}&de={iso}&ate={iso}"
        links += [('Sangrias do dia', 'fa-money-bill-wave', sangrias),
                  ('Registrar sangria', 'fa-plus', f'{sangrias}&registrar=1&voltar={volta}')]
    if can_access_vendas(user):
        links.append(('Vendas do dia', 'fa-receipt', f"{reverse('vendas:dashboard')}?loja={loja.id}&date_from={iso}&date_to={iso}"))
    if pode(user, 'cartoes'):
        links.append(('Vendas no cartão', 'fa-credit-card', f"{reverse('financeiro:cartoes')}?loja={loja.id}"))
    return [{'nome': n, 'icone': i, 'url': u} for n, i, u in links]


def _conta(texto):
    return int(texto) if (texto or '').isdigit() else None


@login_required
@exige('caixa.ver')
@require_POST
def caixa_fechar(request):
    """Guarda a contagem do dia (acao=contar) ou fecha o caixa (acao=fechar)."""
    user, p = request.user, request.POST
    try:
        dia = parse_date(p.get('data') or '')
    except ValueError:
        dia = None
    # A loja precisa caber nos dois acessos: o do Financeiro e o do Fechamento de caixa.
    ids = set(lojas_do(user).values_list('id', flat=True))
    loja = fch.lojas_de(user).filter(pk=_conta(p.get('loja')) or 0).first()
    if dia is None or loja is None or loja.id not in ids:
        messages.error(request, 'Loja ou dia inválido, ou fora do seu acesso.')
        return redirect('financeiro:caixa')
    try:
        contado = dinheiro(p.get('contado'), campo='valor contabilizado') if (p.get('contado') or '').strip() else None
        if p.get('acao') == 'fechar':
            f = cxl.fechar(user, loja, dia, contado, baixar=bool(p.get('baixar')),
                           retirar=dinheiro(p.get('retirar_valor'), True, 'valor a retirar') if p.get('retirar') else cxl.ZERO,
                           conta_retirada=_conta(p.get('retirar_conta')),
                           adicionar=dinheiro(p.get('adicionar_valor'), True, 'valor a adicionar') if p.get('adicionar') else cxl.ZERO,
                           conta_suprimento=_conta(p.get('adicionar_conta')), request=request)
            messages.success(request, f'Caixa da {loja.name} de {dia:%d/%m} fechado com {cxl.reais(f.caixa_fisico)} na gaveta.')
        else:
            cxl.contar(user, loja, dia, contado, request=request)
            messages.success(request, f'Contagem de {dia:%d/%m} guardada. O caixa continua aberto.')
    except (cxl.CaixaErro, Invalido) as exc:
        messages.error(request, f'{loja.name}, {dia:%d/%m}: {exc}')
    return redirect(_url(loja, dia))
