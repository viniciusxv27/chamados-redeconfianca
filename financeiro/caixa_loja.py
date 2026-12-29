"""O caixa da loja, dia a dia: abertura, movimento, entradas, saídas, valor contabilizado e o fechamento.

    esperado = abertura + movimento + entradas − saídas        diferença = contabilizado − esperado

- **Entradas**: só as vendas com forma de pagamento Dinheiro (a mesma leitura das "Vendas Portal" da Contagem
  de Caixa). Cartão, Pix, Vivo Pay e AgoraCred não passam pela gaveta.
- **Saídas**: as sangrias e os depósitos da área de Sangrias.
- **Movimento**: o Ajuste de Caixa da Contagem, com o sinal da gaveta (lá, positivo tira dinheiro).
- **Abertura**: o que foi contado no último caixa fechado, seguido dos dias depois dele. Loja que nunca fechou
  um caixa abre com o saldo da Contagem, mais as vendas em dinheiro dos dias que a base do SAP ainda não trouxe
  (o saldo de lá só as recebe na importação). A abertura fixada do mês (gestor) vale nos dois casos, no dia 1.

- **Contagem de Caixa**: o "Valor real" que o gerente registra em /contagem-caixa/, ao lado do dinheiro, só para
  comparar: não entra na conta nem impede de fechar. Ver ``_contagem``.

Fechar grava e bloqueia o mesmo ``FechamentoCaixa`` de /financeiro/fechamento/: é um registro só, com o mesmo
prazo e os mesmos acessos. ``caixa_fisico`` é o que fica na gaveta depois das retiradas e dos suprimentos.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max, OuterRef, Q, Subquery
from django.utils import timezone

from . import fechamento as fch
from .auditoria import registrar
from .models import ConfiguracaoFechamento, FechamentoCaixa

ZERO = Decimal('0.00')
UM_DIA = timedelta(days=1)


class CaixaErro(Exception):
    """O caixa não pode ser gravado; a mensagem vai para a tela."""


def reais(valor):
    texto = f'{abs(valor):,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
    return f'-R$ {texto}' if valor < 0 else f'R$ {texto}'


# ── As contas ────────────────────────────────────────────────────────────────
def _ultimo_antes(qs, campo_dia, de):
    """A última linha de cada loja antes de ``de``."""
    ultimo = qs.filter(loja_id=OuterRef('loja_id'), data__lt=de).order_by('-data').values('data')[:1]
    return qs.filter(data__lt=de).filter(data=Subquery(ultimo)).values_list('loja_id', 'data', campo_dia)


def dias(lojas, de, ate):
    """{loja_id: [o caixa de cada dia, de ``de`` a ``ate``]}. Só lê; poucas consultas, quantas lojas forem."""
    from contagem_caixa.models import ContagemCaixaDia, SaldoInicialMes
    from contagem_caixa.vendas_portal import INICIO, detalhes

    ids = [l.id for l in lojas]
    if not ids or de > ate:
        return {i: [] for i in ids}
    fechados = FechamentoCaixa.objects.filter(loja_id__in=ids, bloqueado=True, caixa_fisico__isnull=False)
    base = {loja: (dia, valor) for loja, dia, valor in _ultimo_antes(fechados, 'caixa_fisico', de)}
    # A corrente de quem já fechou um caixa começa no dia seguinte ao último fechado.
    comeco = {i: base[i][0] + UM_DIA if i in base else de for i in ids}
    inicio = min(comeco.values())

    contagem = ContagemCaixaDia.objects.filter(loja_id__in=ids)
    saldo_antes = {loja: (dia, valor) for loja, dia, valor in _ultimo_antes(contagem, 'saldo', inicio)}
    contados = {(c.loja_id, c.data): c for c in contagem.filter(data__range=(inicio, ate)).select_related('atualizado_por')}
    fixadas = {(a.loja_id, a.ano, a.mes): a.valor for a in SaldoInicialMes.objects.filter(
        loja_id__in=ids, ano__range=(inicio.year, ate.year))}
    fechamentos = {(f.loja_id, f.data): f for f in FechamentoCaixa.objects.filter(
        loja_id__in=ids, data__range=(inicio, ate)).select_related('bloqueado_por', 'atualizado_por')}
    # Os dias depois da última base do SAP: o dinheiro deles ainda não está no saldo da Contagem.
    ultimo_sap = ContagemCaixaDia.objects.exclude(valor_sap=0).aggregate(m=Max('data'))['m']
    sem_sap = max(ultimo_sap + UM_DIA, INICIO) if ultimo_sap else INICIO
    portal = detalhes(ids, max(min(inicio, sem_sap), INICIO), ate)

    saida = {}
    for i in ids:
        linhas, corrente = [], None
        saldo = saldo_antes.get(i)                             # (dia, saldo) da Contagem antes do dia da vez
        if i in base:
            corrente = (base[i][1], 'fechado', base[i][0])
        dia = inicio
        while dia <= ate:
            c, f = contados.get((i, dia)), fechamentos.get((i, dia))
            if dia >= comeco[i]:
                fixada = fixadas.get((i, dia.year, dia.month))
                abertura, origem, desde = _abertura(corrente, saldo, fixada, dia)
                pendentes = ZERO
                if corrente is None:
                    pendentes = _dinheiro_entre(portal, i, max(sem_sap, dia.replace(day=1)) if fixada is not None else sem_sap, dia)
                linha = _linha(i, dia, c, f, portal.get((i, dia)), abertura + pendentes, origem, desde)
                linha['pendentes'] = pendentes
                # A abertura da Contagem é a de lá, com a mesma emenda dos dias que o SAP ainda não trouxe.
                de_la = _abertura(None, saldo, fixada, dia)[0] + _dinheiro_entre(
                    portal, i, max(sem_sap, dia.replace(day=1)) if fixada is not None else sem_sap, dia)
                linha['contagem'] = _contagem(c, linha, de_la, tem_sap=dia < sem_sap)
                if linha['fechado']:
                    corrente = (linha['contado'], 'fechado', dia)
                elif corrente is not None:
                    corrente = (linha['esperado'], 'corrente', dia)
                if dia >= de:
                    linhas.append(linha)
            if c is not None:
                saldo = (dia, c.saldo)
            dia += UM_DIA
        saida[i] = linhas
    return saida


def _dinheiro_entre(portal, loja_id, de, antes_de):
    total, dia = ZERO, de
    while dia < antes_de:
        info = portal.get((loja_id, dia))
        total += info['dinheiro'] if info else ZERO
        dia += UM_DIA
    return total


def _abertura(corrente, saldo, fixada, dia):
    """(valor, origem, de que dia veio)."""
    primeiro = dia.replace(day=1)
    if fixada is not None and (dia == primeiro or (corrente is None and (saldo is None or saldo[0] < primeiro))):
        return fixada, 'fixada', primeiro
    if corrente is not None:
        return corrente
    if saldo is not None:
        return saldo[1], 'contagem', saldo[0]
    return ZERO, 'vazia', None


def _linha(loja_id, dia, c, f, portal, abertura, origem, desde):
    from contagem_caixa.vendas_portal import automatico

    if automatico(dia):
        entradas, vendas = (portal['dinheiro'], portal['dinheiro_vendas']) if portal else (ZERO, 0)
    else:
        entradas, vendas = (c.valor_vivogo or ZERO) if c else ZERO, None      # antes de dezembro/2026: o digitado
    movimento = -(c.transferencias or ZERO) if c else ZERO
    depositos = (c.deposito or ZERO) if c else ZERO
    # Sem nenhuma registrada na área de Sangrias, vale a digitada no Fechamento.
    sangrias = (c.sangrias_total if c else ZERO) or (f.sangrias if f else ZERO)
    saidas = sangrias + depositos
    esperado = abertura + movimento + entradas - saidas
    contado = f.caixa_fisico if f else None
    diferenca = None if contado is None else contado - esperado
    fechado = bool(f and f.bloqueado and contado is not None)
    return {'loja_id': loja_id, 'data': dia, 'abertura': abertura, 'origem': origem, 'abertura_de': desde,
            'movimento': movimento, 'entradas': entradas, 'vendas': vendas, 'sangrias': sangrias,
            'depositos': depositos, 'saidas': saidas, 'esperado': esperado, 'contado': contado, 'diferenca': diferenca,
            'fechado': fechado, 'bloqueado': bool(f and f.bloqueado), 'mudou': bool(fechado and diferenca), 'f': f}


def _contagem(c, linha, abertura, tem_sap):
    """O dia na Contagem de Caixa, para comparar com o caixa. ``None`` quando não há nada lançado lá.

    O "Valor real" do gerente é o dinheiro do dia, já sem as sangrias e com o Ajuste (lá, Diferença = Entrada −
    Valor real). Para comparar com a gaveta: abertura do caixa + Valor real − depósitos. O campo começa em zero,
    então zero é dia ainda não contado.
    """
    if c is None:
        return None
    entradas = c.sap_comparavel if tem_sap or c.valor_sap else None      # sem a base do SAP não há o que mostrar
    saidas = c.sangrias_total + (c.deposito or ZERO)
    contou = bool(c.valor_real)
    total = linha['abertura'] + c.valor_real - linha['depositos'] if contou else None
    bate = total - (linha['esperado'] if linha['contado'] is None else linha['contado']) if contou else None
    return {'abertura': abertura, 'movimento': -(c.transferencias or ZERO), 'entradas': entradas, 'saidas': saidas,
            'contou': contou, 'valor_real': c.valor_real, 'total': total, 'por': c.atualizado_por if contou else None,
            'observacao': c.observacao.strip(),
            'diferenca': total - linha['esperado'] if contou else None,          # a mesma régua da linha do Dinheiro
            'bate': bate, 'bate_abs': abs(bate or ZERO),                         # contra o contabilizado, se já houver
            'outra_abertura': abertura != linha['abertura'],
            'outras_entradas': entradas is not None and entradas != linha['entradas'],
            'outras_saidas': saidas != linha['saidas']}


def do_dia(lojas, dia):
    """{loja_id: o caixa do dia}."""
    return {i: linhas[0] for i, linhas in dias(lojas, dia, dia).items()}


def vendas_em_dinheiro(loja_id, dia):
    """As vendas do dia que entraram na gaveta, com a parte paga em Dinheiro."""
    from contagem_caixa.vendas_portal import automatico
    from django.urls import reverse
    from vendas.models import Venda

    if not automatico(dia):
        return []
    vendas = (Venda.objects.filter(loja_id=loja_id, data_venda__date=dia)
              .filter(Q(pagamentos__forma='DINHEIRO') | Q(forma_pagamento='DINHEIRO', pagamentos__isnull=True))
              .distinct().select_related('vendedor').prefetch_related('pagamentos', 'produtos', 'servicos')
              .order_by('data_venda', 'id'))
    saida = []
    for v in vendas:
        pagamentos = list(v.pagamentos.all())
        valor = sum((p.valor or ZERO for p in pagamentos if p.forma == 'DINHEIRO'), ZERO) if pagamentos else (v.total or ZERO)
        saida.append({'id': v.id, 'valor': valor, 'hora': v.data_venda, 'vendedor': v.vendedor,
                      'dividida': len(pagamentos) > 1, 'url': reverse('vendas:venda_detail', args=[v.id])})
    return saida


# ── O que a pessoa pode fazer ────────────────────────────────────────────────
def opcoes(user, loja):
    """O que cabe a esta pessoa ao fechar o caixa: cada opção segue o acesso da tela de onde ela vem."""
    from contagem_caixa.models import CategoriaSangria
    from contagem_caixa.permissions import lojas_do_usuario
    from contagem_caixa.sangrias import pode_registrar

    from .permissoes import pode
    categoria = CategoriaSangria.objects.filter(vai_para_deposito=True, ativa=True).order_by('id').first()
    return {'retirar': pode_registrar(user, loja) and categoria is not None, 'categoria': categoria,
            'adicionar': lojas_do_usuario(user).filter(id=loja.id).exists(),
            'contas': list(_contas(user)) if pode(user, 'bancos.lancar') else []}


def _contas(user):
    from .models import ContaBancaria
    from .permissoes import filtrar_por_loja
    return filtrar_por_loja(ContaBancaria.objects.filter(ativa=True), user)


# ── Guardar a contagem e fechar ──────────────────────────────────────────────
def _travar(user, loja, dia):
    """O fechamento do dia, preso para esta gravação, se a pessoa pode alterar."""
    config = ConfiguracaoFechamento.atual()
    existente = FechamentoCaixa.objects.filter(loja=loja, data=dia).first()
    if not fch.pode_editar(user):
        raise CaixaErro('seu acesso ao caixa é só de leitura.')
    if existente is not None and existente.bloqueado:
        raise CaixaErro('este caixa já está fechado. Reabra para alterar.')
    if not fch.pode_alterar(user, dia, existente, config):
        estado, prazo = fch.situacao(dia, existente, config)
        raise CaixaErro('o dia ainda não chegou.' if estado == 'futuro' else
                        f'o prazo acabou em {timezone.localtime(prazo):%d/%m às %H:%M}.')
    f, criado = FechamentoCaixa.objects.get_or_create(loja=loja, data=dia, defaults={'criado_por': user})
    f = FechamentoCaixa.objects.select_for_update().get(pk=f.pk)
    if f.bloqueado:                                            # dois cliques, ou duas pessoas, ao mesmo tempo
        raise CaixaErro('este caixa já está fechado. Reabra para alterar.')
    return f, criado


def _preencher(f, linha, contado, user, baixar=False):
    f.entradas, f.sangrias, f.caixa_fisico = linha['entradas'], linha['sangrias'], contado
    if baixar:
        # O que a loja vendeu fora do dinheiro e o Fechamento de caixa acompanha.
        do_sistema = fch.sugestoes([f.loja], f.data)[f.loja_id]
        f.agoracred = do_sistema['agoracred'] or ZERO
        for campo in ('renova_allied_qtd', 'renova_vini_valor', 'renova_vini_qtd'):
            setattr(f, campo, do_sistema[campo])
    f.atualizado_por = user


@transaction.atomic
def contar(user, loja, dia, contado, request=None):
    """Guarda o valor contado sem fechar (com ou sem diferença). ``None`` apaga a contagem."""
    f, criado = _travar(user, loja, dia)
    antes = None if criado else f.retrato()
    _preencher(f, do_dia([loja], dia)[loja.id], contado, user)
    f.save()
    registrar(request, 'CRIAR' if criado else 'EDITAR', f'Contagem do caixa {loja.name} {dia:%d/%m/%Y}', area='fechamento',
              obj=f, loja=loja, valor=contado, antes=antes, depois=f.retrato(), usuario=user)
    return f


@transaction.atomic
def fechar(user, loja, dia, contado, baixar=False, retirar=ZERO, conta_retirada=None, adicionar=ZERO,
           conta_suprimento=None, request=None):
    """Fecha o caixa do dia: só com o contado igual ao esperado. Tudo ou nada."""
    if contado is None:
        raise CaixaErro('informe o valor contabilizado para fechar.')
    if contado < 0 or retirar < 0 or adicionar < 0:
        raise CaixaErro('os valores não podem ser negativos.')
    f, criado = _travar(user, loja, dia)
    antes = None if criado else f.retrato()
    diferenca = contado - do_dia([loja], dia)[loja.id]['esperado']
    if diferenca:
        raise CaixaErro(f'{"sobram" if diferenca > 0 else "faltam"} {reais(abs(diferenca))}. '
                        'O caixa só fecha quando a diferença for zero.')
    if retirar > contado + adicionar:
        raise CaixaErro(f'não dá para retirar {reais(retirar)}: há {reais(contado + adicionar)} no caixa.')
    pode = opcoes(user, loja)
    if adicionar:
        if not pode['adicionar']:
            raise CaixaErro('adicionar dinheiro precisa do acesso à Contagem de Caixa da loja.')
        _suprimento(loja, dia, adicionar, user)
    if retirar:
        if not pode['retirar']:
            raise CaixaErro('retirar dinheiro precisa do acesso às Sangrias da loja e de uma categoria de depósito.')
        _retirada(loja, dia, retirar, pode['categoria'], user)
    for valor, conta_id, texto in ((retirar, conta_retirada, 'Depósito do caixa'), (-adicionar, conta_suprimento, 'Suprimento do caixa')):
        if valor and conta_id:
            _na_conta(conta_id, pode['contas'], valor, f'{texto} {loja.name} {dia:%d/%m/%Y}', dia, user, request)
    _preencher(f, do_dia([loja], dia)[loja.id], contado + adicionar - retirar, user, baixar)
    f.bloqueado, f.bloqueado_por, f.bloqueado_em = True, user, timezone.now()
    f.save()
    registrar(request, 'BLOQUEAR', f'Fechou o caixa {loja.name} {dia:%d/%m/%Y}: ficou {reais(f.caixa_fisico)}',
              area='fechamento', obj=f, loja=loja, valor=f.caixa_fisico, antes=antes,
              depois={**f.retrato(), 'retirado': str(retirar), 'suprimento': str(adicionar)}, usuario=user)
    return f


def _retirada(loja, dia, valor, categoria, user):
    from contagem_caixa.models import Sangria
    from contagem_caixa.sangrias import sincronizar_dia
    Sangria.objects.create(loja=loja, data=dia, valor=valor, categoria=categoria, registrada_por=user,
                           descricao=f'Retirada para depósito no fechamento do caixa de {dia:%d/%m/%Y}')
    sincronizar_dia(loja.id, dia)


def _suprimento(loja, dia, valor, user):
    """Dinheiro que entra na gaveta: no Ajuste de Caixa da Contagem, o negativo soma."""
    from contagem_caixa.models import ContagemCaixaDia
    from contagem_caixa.servicos import recalcular_saldos
    c, _ = ContagemCaixaDia.objects.get_or_create(loja=loja, data=dia)
    c.transferencias = (c.transferencias or ZERO) - valor
    nota = f'Suprimento de {reais(valor)} no fechamento do caixa.'
    c.observacao = f'{c.observacao}\n{nota}'.strip()[-2000:]
    c.atualizado_por = user
    c.save(update_fields=['transferencias', 'observacao', 'atualizado_por', 'atualizado_em'])
    recalcular_saldos(loja.id, desde=dia)


def _na_conta(conta_id, contas, valor, descricao, dia, user, request):
    from .servicos import lancar_avulso
    conta = next((c for c in contas if c.id == conta_id), None)
    if conta is None:
        raise CaixaErro('conta bancária fora do seu acesso.')
    lancar_avulso(conta, dia, valor, descricao, usuario=user, request=request)
