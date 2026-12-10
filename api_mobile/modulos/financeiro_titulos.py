"""Financeiro no app — contas a pagar e a receber, baixas (pagas/recebidas), caixa das lojas e anexos.

De onde vem cada regra (nada novo aqui):
- Quem vê o quê: ``financeiro/views.py:_titulos_visiveis`` (tipo pela área liberada + lojas do AcessoFinanceiro,
  contando a loja do título e as do rateio dele — ``titulos_da_loja``),
  ``filtrar_titulos`` (situação, datas, loja, plano, busca), ``_totais``; baixas: ``_lista_baixas`` (views.py:675).
- Gravar: as PRÓPRIAS views da web, com o usuário do token — ``titulo_novo`` (views.py:464, parcelas, intervalo,
  valor por parcela e rateio entre lojas por valor em R$ que tem de somar o total: ``ler_rateio``, views.py:424),
  ``titulo_editar``, ``titulo_ratear``, ``titulo_cancelar``, ``titulo_excluir``, ``titulo_baixar`` (com o
  comprovante), ``baixar_lote``, ``baixa_editar``, ``baixa_estornar``. Cada uma grava o LogFinanceiro.
- Anexo do título e comprovante da baixa: o mesmo recorte do ``anexo`` da web (views.py:761), servido por link
  assinado do app (api_mobile/arquivos.py) e aberto dentro do app.
"""
import io
from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.response import Response

from financeiro import views as web
from financeiro.models import Baixa, ContaBancaria, LogFinanceiro, PlanoConta, RecebivelCartao, Titulo
from financeiro.permissoes import filtrar_por_loja, lojas_permitidas, pode

from ..arquivos import link, registrar
from .financeiro_apoio import (ZERO, api, chamar_web, corpo_da_web, dia, erro, exigir, iso, log, loja, num, pagina,
                               pessoa_nome, resposta_da_web)

AREA_DO_TIPO = {'PAGAR': 'pagar', 'RECEBER': 'receber'}
FORMAS = dict(Titulo.FORMAS)
STATUS = dict(Titulo.STATUS)
# Os intervalos que a web aceita entre parcelas (financeiro/views.py ``_ler_intervalo``). Desde 08/12/2026 também
# "Outro intervalo (dias)" (DIAS + intervalo_dias, 1 a 366) e "Escolher a data de cada parcela" (DATAS + parcela_data[]).
INTERVALOS = [('MENSAL', 'Mensal'), ('7', 'A cada 7 dias'), ('14', 'A cada 14 dias'), ('15', 'A cada 15 dias'),
              ('21', 'A cada 21 dias'), ('28', 'A cada 28 dias'), ('30', 'A cada 30 dias'),
              ('DIAS', 'Outro intervalo (dias)'), ('DATAS', 'Escolher a data de cada parcela')]


class _Get:
    """``filtrar_titulos`` e as listas da web leem ``request.GET``: entrega os parâmetros da chamada do app."""

    def __init__(self, request):
        self.GET = request.query_params
        self.user = request.user


# ── Formatação ───────────────────────────────────────────────────────────────
def _plano(p):
    return {'id': p.pk, 'codigo': p.codigo, 'nome': p.nome} if p else None


def titulo_resumo(t):
    return {
        # Nº do lançamento (Titulo.numero, 03/12/2026): as parcelas de um lançamento dividem o mesmo número.
        'id': t.pk, 'numero': t.numero, 'tipo': t.tipo, 'descricao': t.descricao, 'pessoa_nome': t.pessoa_nome or None,
        'pessoa_documento': t.pessoa_documento or None, 'numero_documento': t.numero_documento or None,
        'loja': loja(t.loja), 'plano': _plano(t.plano), 'vencimento': dia(t.vencimento), 'emissao': dia(t.emissao),
        'competencia': t.competencia.strftime('%Y-%m') if t.competencia else None,
        'valor': num(t.valor), 'valor_baixado': num(t.valor_baixado), 'saldo': num(t.saldo),
        'status': 'VENCIDO' if t.vencido else t.status, 'status_nome': 'Vencido' if t.vencido else STATUS.get(t.status, t.status),
        'parcela': t.parcela, 'parcelas': t.parcelas, 'rotulo_parcela': t.rotulo_parcela or None,
        'forma': t.forma or None, 'forma_nome': FORMAS.get(t.forma) if t.forma else None,
        'origem': t.origem, 'tem_anexo': bool(t.anexo),
        # Rateio entre lojas: o título é um só e informa quanto é de cada loja (financeiro.RateioTitulo).
        # Loja digitada à mão (RateioTitulo.loja vazia, 02/12/2026) vem com id nulo e o nome digitado.
        'rateios': [{'loja': loja(r.loja) or {'id': None, 'nome': r.loja_nome}, 'valor': num(r.valor)} for r in t.rateios.all()],
    }


def _baixa(request, b, com_titulo=False):
    saida = {
        'id': b.pk, 'data': dia(b.data), 'valor': num(b.valor), 'juros': num(b.juros), 'multa': num(b.multa),
        'desconto': num(b.desconto), 'total': num(b.total),
        'conta': {'id': b.conta_id, 'nome': b.conta.nome} if b.conta_id else None,
        'forma': b.forma, 'forma_nome': FORMAS.get(b.forma, b.forma), 'observacao': b.observacao or None,
        'comprovante': link(request, 'financeiro_comprovante', b.pk) if b.comprovante else None,
        'comprovante_nome': (b.comprovante_nome or 'comprovante') if b.comprovante else None,
        'por': pessoa_nome(b.criado_por), 'em': iso(b.criado_em),
        'estornada': b.estornada, 'estornada_por': pessoa_nome(b.estornada_por), 'estornada_em': iso(b.estornada_em),
        'motivo_estorno': b.motivo_estorno or None,
    }
    if com_titulo:
        t = b.titulo
        saida['titulo'] = {'id': t.pk, 'descricao': t.descricao, 'pessoa_nome': t.pessoa_nome or None,
                           'loja': loja(t.loja), 'tipo': t.tipo, 'rotulo_parcela': t.rotulo_parcela or None}
    return saida


def _titulo_ou_404(request, pk):
    return get_object_or_404(web._titulos_visiveis(request.user).select_related(
        'loja', 'plano', 'conta_prevista', 'cancelado_por', 'nota', 'nota_fiscal').prefetch_related('rateios__loja'), pk=pk)


# ── Opções dos formulários ───────────────────────────────────────────────────
@api()
def opcoes(request):
    """O que os formulários da web oferecem (``_formulario_basico``, views.py:144). ?tipo=PAGAR|RECEBER"""
    tipo = request.query_params.get('tipo')
    tipo = tipo if tipo in AREA_DO_TIPO else None
    planos = PlanoConta.objects.filter(ativa=True, analitica=True,
                                       **({'tipo': 'DESPESA' if tipo == 'PAGAR' else 'RECEITA'} if tipo else {}))
    # Filtro da lista: também as contas-grupo (views.py:357).
    planos_filtro = PlanoConta.objects.filter(ativa=True, **({'tipo': 'DESPESA' if tipo == 'PAGAR' else 'RECEITA'}
                                                            if tipo else {}))
    return Response({
        'lojas': [loja(l) for l in web.lojas_do(request.user)],
        # Linhas do rateio (``lojas_do_rateio``, financeiro/views.py:150): quem tem lojas restritas, só as dele;
        # quem vê todas, a sede administrativa no topo, as lojas e todos os setores do portal (07/12/2026), com o
        # grupo do <optgroup> da web (Sede / Lojas / Setores) e o mesmo rótulo ("Sede administrativa (Escritório)").
        'lojas_rateio': [{'id': l.pk, 'nome': getattr(l, 'rotulo_rateio', None) or l.name,
                          'grupo': getattr(l, 'grupo_rateio', 'Lojas')}
                         for l in web.lojas_do_rateio(request.user)],
        # "Outra loja (digitar)…" no rateio (02/12/2026): rateio_loja=outra + rateio_outra=<nome> na mesma linha.
        'rateio_outra_loja': True,
        # Filtro "Loja / setor" da lista: os setores (não lojas), só para quem vê todas (``setores_do_filtro``).
        'setores_filtro': [{'id': s.pk, 'nome': s.name} for s in web.setores_do_filtro(request.user)],
        # "Recorrente" ao lançar conta a pagar (03/12/2026): volta todo mês no dia do vencimento (1 parcela só).
        'pode_recorrente': tipo == 'PAGAR',
        # Sem loja escolhida só quem vê todas as lojas lança (views.py:417).
        'loja_obrigatoria': lojas_permitidas(request.user) is not None,
        'contas': [{'id': c.pk, 'nome': c.nome, 'loja': c.loja.name if c.loja_id else None}
                   for c in ContaBancaria.objects.filter(ativa=True).select_related('loja')],
        'planos': [{'id': p.pk, 'nome': f'{p.codigo} {p.nome}'} for p in planos.order_by('codigo')],
        'planos_filtro': [{'id': p.pk, 'nome': f'{p.codigo} {p.nome}', 'analitica': p.analitica}
                          for p in planos_filtro.order_by('codigo')],
        'formas': [{'valor': v, 'rotulo': r} for v, r in Titulo.FORMAS],
        # Filtro "Forma de pagamento" da lista (07/12/2026): as formas e "Sem forma informada" (filtrar_titulos).
        'formas_filtro': [{'valor': v, 'rotulo': r} for v, r in Titulo.FORMAS] + [{'valor': 'sem', 'rotulo': 'Sem forma informada'}],
        'intervalos': [{'valor': v, 'rotulo': r} for v, r in INTERVALOS],
        'situacoes': [{'valor': v, 'rotulo': r} for v, r in web.SITUACOES],
        'hoje': dia(timezone.localdate()),
    })


# ── Títulos ──────────────────────────────────────────────────────────────────
@api()
def titulos(request):
    """Lista como /financeiro/pagar/, /receber/ e /baixas/ (``_lista_titulos``, views.py:342).

    ?tipo=PAGAR|RECEBER (sem tipo = a Baixa de títulos: pagar e receber juntos, exige baixas.baixar)
    &situacao=abertos|vencidos|hoje|semana|quitados|cancelados|todos &de &ate &loja=<id do setor>|sem &plano
    &forma=<forma>|sem &q (aceita "Nº 123") &pagina — os filtros são os de ``filtrar_titulos`` da web.
    """
    user = request.user
    tipo = request.query_params.get('tipo')
    if tipo in AREA_DO_TIPO:
        exigir(user, f'{AREA_DO_TIPO[tipo]}.ver')
        qs = web._titulos_visiveis(user).filter(tipo=tipo)
    else:
        exigir(user, 'baixas.baixar')
        tipo = None
        qs = web._titulos_visiveis(user)
    qs, filtro = web.filtrar_titulos(_Get(request), qs)
    ordem = 'vencimento' if filtro['situacao'] not in ('quitados', 'cancelados', 'todos') else '-vencimento'
    itens, meta = pagina(request, qs.select_related('loja', 'plano').prefetch_related('rateios__loja').order_by(ordem, 'id'))
    totais = web._totais(qs)
    return Response({
        'resultados': [titulo_resumo(t) for t in itens], **meta, 'filtro': filtro,
        'totais': {'valor': num(totais['valor']), 'baixado': num(totais['baixado']), 'saldo': num(totais['saldo']),
                   'n': totais['n']},
        'pode_lancar': bool(tipo) and pode(user, f'{AREA_DO_TIPO[tipo]}.editar'),
        'pode_baixar': pode(user, 'baixas.baixar'),
    })


@api()
def titulo(request, pk):
    """A tela do título (views.py:501): dados, pagamentos, parcelas irmãs e o histórico (quem tem auditoria)."""
    user = request.user
    exigir(user, 'pagar.ver', 'receber.ver', 'baixas.baixar')
    t = _titulo_ou_404(request, pk)
    area = AREA_DO_TIPO[t.tipo]
    baixas = list(t.baixas.select_related('conta', 'criado_por', 'estornada_por').order_by('data', 'id'))
    irmaos = list(Titulo.objects.filter(grupo=t.grupo).exclude(pk=t.pk).select_related('loja', 'plano')
                  .prefetch_related('rateios__loja').order_by('parcela')) if t.parcelas > 1 else []
    historico = None
    if pode(user, 'auditoria'):
        historico = [log(r) for r in LogFinanceiro.objects.filter(
            Q(objeto_tipo='titulo', objeto_id=str(t.pk))
            | Q(objeto_tipo='baixa', objeto_id__in=[str(b.pk) for b in baixas])).select_related('loja')[:60]]
    pode_editar = pode(user, f'{area}.editar')
    saida = titulo_resumo(t)
    saida.update({
        'codigo_barras': t.codigo_barras or None, 'pix_favorecido': t.pix_favorecido or None,
        'observacao': t.observacao or None, 'origem_nome': t.get_origem_display(),
        'nota': {'numero': t.nota.numero} if t.nota_id and t.nota else None,
        'nota_fiscal_id': t.nota_fiscal_id,
        'conta_prevista': {'id': t.conta_prevista_id, 'nome': t.conta_prevista.nome} if t.conta_prevista_id else None,
        'anexo': link(request, 'financeiro_anexo', t.pk) if t.anexo else None,
        'anexo_nome': (t.anexo_nome or 'anexo') if t.anexo else None,
        'cancelado': {'por': pessoa_nome(t.cancelado_por), 'em': iso(t.cancelado_em), 'motivo': t.motivo_cancelamento}
        if t.status == 'CANCELADO' else None,
        'baixas': [_baixa(request, b) for b in baixas],
        'irmaos': [titulo_resumo(i) for i in irmaos],
        'historico': historico,
        'pode': {
            # Os botões da tela da web (financeiro/titulo.html:8-11 e 76).
            'editar': pode_editar and t.status != 'CANCELADO',
            # Desde 02/12/2026 a web mostra o ratear mesmo com uma loja só (dá para digitar outra loja).
            'ratear': pode_editar and t.status != 'CANCELADO',
            'ratear_parcelas': any(i.status != 'CANCELADO' for i in irmaos),
            'baixar': pode(user, 'baixas.baixar') and t.status not in ('QUITADO', 'CANCELADO'),
            'estornar': pode(user, 'baixas.estornar'),
            'cancelar': pode(user, f'{area}.cancelar') and t.status != 'CANCELADO',
            'excluir': pode(user, f'{area}.cancelar') and not baixas,
        },
        'caminho_web': f'/financeiro/titulo/{t.pk}/',
    })
    return Response(saida)


def _ids_novos(user, antes):
    return list(Titulo.objects.filter(pk__gt=antes, criado_por=user).order_by('pk').values_list('pk', flat=True))


@api(['POST'])
def titulo_novo(request):
    """Lança pela view da web (views.py:464). Corpo = o formulário da web:

    tipo=PAGAR|RECEBER, descricao, valor, vencimento, emissao, competencia (AAAA-MM), loja, plano, conta_prevista,
    forma, pessoa_nome, pessoa_documento, numero_documento, codigo_barras, pix_favorecido, observacao,
    parcelas, intervalo, valor_modo=total|parcela, ratear=1 + rateio_loja[] (id ou "outra") + rateio_valor[] (R$)
    + rateio_outra[] (nome digitado, um por linha), recorrente=1 (só PAGAR, 1 parcela), anexo (arquivo).
    """
    tipo = (request.data.get('tipo') or '').upper()
    if tipo not in AREA_DO_TIPO:
        return erro('Diga se é conta a pagar ou a receber.')
    area = AREA_DO_TIPO[tipo]
    exigir(request.user, f'{area}.editar')
    ultimo = Titulo.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    _resposta, mensagens = chamar_web(request, web.titulo_novo, area)
    novos = _ids_novos(request.user, ultimo)
    return resposta_da_web(mensagens, status.HTTP_201_CREATED, ids=novos)


@api(['POST'])
def titulo_editar(request, pk):
    t = _titulo_ou_404(request, pk)
    exigir(request.user, f'{AREA_DO_TIPO[t.tipo]}.editar')
    # A web regrava o formulário inteiro (views.py:383): o que o app não mandar fica como está.
    atual = {'descricao': t.descricao, 'pessoa_nome': t.pessoa_nome, 'pessoa_documento': t.pessoa_documento,
             'numero_documento': t.numero_documento, 'emissao': dia(t.emissao), 'vencimento': dia(t.vencimento),
             'competencia': t.competencia.strftime('%Y-%m') if t.competencia else '', 'valor': str(t.valor),
             'forma': t.forma, 'codigo_barras': t.codigo_barras, 'pix_favorecido': t.pix_favorecido,
             'observacao': t.observacao, 'plano': t.plano_id or '', 'loja': t.loja_id or '',
             'conta_prevista': t.conta_prevista_id or ''}
    corpo = corpo_da_web(request)
    for chave, valor in atual.items():
        if chave not in corpo:
            corpo[chave] = '' if valor is None else str(valor)
    _resposta, mensagens = chamar_web(request, web.titulo_editar, pk, post=corpo)
    return resposta_da_web(mensagens)


@api(['POST'])
def titulo_ratear(request, pk):
    """Cria/refaz o rateio: {rateio_loja: [ids ou "outra"], rateio_valor: [R$], rateio_outra: [nome digitado, um por
    linha], todas_parcelas: bool} — os valores somam o
    valor do título. Tirar o rateio: {tirar: true, loja: <id que fica com o título>, todas_parcelas}."""
    t = _titulo_ou_404(request, pk)
    exigir(request.user, f'{AREA_DO_TIPO[t.tipo]}.editar')
    extra = {} if str(request.data.get('tirar') or '').lower() in ('1', 'true') else {'ratear': '1'}
    _resposta, mensagens = chamar_web(request, web.titulo_ratear, pk, post=corpo_da_web(request, extra))
    return resposta_da_web(mensagens)


@api(['POST'])
def titulo_cancelar(request, pk):
    """{motivo} — a web exige motivo e recusa título com baixa (servicos.cancelar_titulo)."""
    t = _titulo_ou_404(request, pk)
    exigir(request.user, f'{AREA_DO_TIPO[t.tipo]}.cancelar')
    _resposta, mensagens = chamar_web(request, web.titulo_cancelar, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def titulo_excluir(request, pk):
    t = _titulo_ou_404(request, pk)
    exigir(request.user, f'{AREA_DO_TIPO[t.tipo]}.cancelar')
    _resposta, mensagens = chamar_web(request, web.titulo_excluir, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def titulo_baixar(request, pk):
    """{data, conta, forma, pago, juros, multa, desconto, quitar, observacao} + comprovante (foto ou PDF).

    Baixa pelo valor pago (02/12/2026, ``_ler_baixa``): ``pago`` é o que saiu/entrou na conta; o principal é
    pago − juros − multa + desconto. Pago a mais vira juros; a menos é parcial, ou ``quitar=1`` põe a diferença como
    desconto. ``valor`` (principal) continua aceito no lugar de ``pago``."""
    exigir(request.user, 'baixas.baixar')
    _titulo_ou_404(request, pk)
    _resposta, mensagens = chamar_web(request, web.titulo_baixar, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def baixar_lote(request):
    """{titulos: [ids], data, conta, forma} — baixa pelo saldo, como a Baixa de títulos da web (views.py:639)."""
    exigir(request.user, 'baixas.baixar')
    _resposta, mensagens = chamar_web(request, web.baixar_lote)
    erros = [t for n, t in mensagens if n == 'error']
    feitos = [t for n, t in mensagens if n == 'success']
    if erros and not feitos:
        return resposta_da_web(mensagens)
    return Response({'mensagem': feitos[0] if feitos else 'Nada baixado.', 'erros': erros})


# ── Exportar (Excel com os filtros da tela) ──────────────────────────────────
FILTROS_EXPORTACAO = ('situacao', 'de', 'ate', 'loja', 'plano', 'forma', 'q')


@registrar('financeiro_titulos_xlsx')
def _planilha_titulos(user, filtros):
    """O Excel de ``_exportar_titulos`` (financeiro/views.py:428), com os filtros guardados no link assinado.

    A permissão é conferida de novo com o dono do link; o LogFinanceiro "Exportou" é gravado na hora de baixar."""
    from django.test import RequestFactory

    from financeiro.permissoes import pode_entrar
    q = QueryDict(filtros or '')
    tipo = q.get('tipo')
    if tipo not in AREA_DO_TIPO or not pode_entrar(user) or not pode(user, f'{AREA_DO_TIPO[tipo]}.ver'):
        raise Http404
    pedido = RequestFactory().get(f'/financeiro/{AREA_DO_TIPO[tipo]}/', data=q)
    pedido.user = user
    qs, filtro = web.filtrar_titulos(pedido, web._titulos_visiveis(user).filter(tipo=tipo))
    ordem = 'vencimento' if filtro['situacao'] not in ('quitados', 'cancelados', 'todos') else '-vencimento'
    resposta = web._exportar_titulos(pedido, tipo, qs.order_by(ordem, 'id'), filtro)
    nome = f'contas-a-{AREA_DO_TIPO[tipo]}-{timezone.localdate():%Y-%m-%d}.xlsx'
    return io.BytesIO(resposta.content), nome, resposta['Content-Type']


@api()
def titulos_exportar(request):
    """Botão Exportar de /financeiro/pagar/ e /receber/ (050e9be5): ?tipo=PAGAR|RECEBER + os filtros da lista.
    Devolve o link (assinado, poucos minutos) do .xlsx; o app baixa e compartilha."""
    tipo = request.query_params.get('tipo')
    if tipo not in AREA_DO_TIPO:
        return erro('Diga se é conta a pagar ou a receber.')
    exigir(request.user, f'{AREA_DO_TIPO[tipo]}.ver')
    q = QueryDict(mutable=True)
    q['tipo'] = tipo
    for chave in FILTROS_EXPORTACAO:
        valor = str(request.query_params.get(chave) or '').strip()
        if valor:
            q[chave] = valor
    return Response({'url': link(request, 'financeiro_titulos_xlsx', q.urlencode()),
                     'nome': f'contas-a-{AREA_DO_TIPO[tipo]}-{timezone.localdate():%Y-%m-%d}.xlsx'})


# ── Pagas / recebidas ────────────────────────────────────────────────────────
FILTROS_BAIXAS = ('de', 'ate', 'loja', 'conta', 'q', 'estornadas')


@registrar('financeiro_baixas_xlsx')
def _planilha_baixas(user, filtros):
    """O Excel do "Exportar" de /financeiro/pagas/ e /recebidas/ (financeiro/views.py ``_exportar_baixas``, 08/12/2026),
    com os filtros guardados no link assinado; a permissão é conferida de novo com o dono do link."""
    from django.test import RequestFactory

    from financeiro.permissoes import pode_entrar
    q = QueryDict(filtros or '', mutable=True)
    tipo = q.pop('tipo', [''])[0]
    if tipo not in AREA_DO_TIPO or not pode_entrar(user) or not pode(user, f'{AREA_DO_TIPO[tipo]}.ver'):
        raise Http404
    q['exportar'] = 'xlsx'
    pedido = RequestFactory().get('/financeiro/pagas/' if tipo == 'PAGAR' else '/financeiro/recebidas/', data=q)
    pedido.user = user
    resposta = web._lista_baixas(pedido, tipo, 'pagas' if tipo == 'PAGAR' else 'recebidas')
    nome = resposta.get('Content-Disposition', '').split('filename="')[-1].rstrip('"') or 'contas-pagas.xlsx'
    return io.BytesIO(resposta.content), nome, resposta['Content-Type']


@api()
def baixas_exportar(request):
    """Botão Exportar de /financeiro/pagas/ e /recebidas/: ?tipo=PAGAR|RECEBER + os filtros da lista (todas as
    linhas, total sem as estornadas). Devolve o link assinado do .xlsx; o app baixa e compartilha."""
    tipo = request.query_params.get('tipo')
    if tipo not in AREA_DO_TIPO:
        return erro('Escolha pagas ou recebidas.')
    exigir(request.user, f'{AREA_DO_TIPO[tipo]}.ver')
    q = QueryDict(mutable=True)
    q['tipo'] = tipo
    for chave in FILTROS_BAIXAS:
        valor = str(request.query_params.get(chave) or '').strip()
        if valor:
            q[chave] = valor
    return Response({'url': link(request, 'financeiro_baixas_xlsx', q.urlencode()),
                     'nome': f'contas-{"pagas" if tipo == "PAGAR" else "recebidas"}-{timezone.localdate():%Y-%m-%d}.xlsx'})


@api()
def baixas(request):
    """Contas pagas/recebidas (``_lista_baixas``, views.py:675). ?tipo=PAGAR|RECEBER &de &ate &loja &conta &q
    &estornadas=1|todas — sem datas, do dia 1º do mês até hoje; no máximo 500, como a web."""
    user = request.user
    tipo = request.query_params.get('tipo')
    if tipo not in AREA_DO_TIPO:
        return erro('Escolha pagas ou recebidas.')
    exigir(user, f'{AREA_DO_TIPO[tipo]}.ver')
    qs = filtrar_por_loja(Baixa.objects.filter(titulo__tipo=tipo), user, 'titulo__loja')
    g = request.query_params
    f = {k: (g.get(k) or '').strip() for k in ('de', 'ate', 'loja', 'conta', 'q', 'estornadas')}
    hoje = timezone.localdate()
    de = parse_date(f['de']) if f['de'] else hoje.replace(day=1)
    ate = parse_date(f['ate']) if f['ate'] else hoje
    de, ate = de or hoje.replace(day=1), ate or hoje
    f['de'], f['ate'] = de.isoformat(), ate.isoformat()
    qs = qs.filter(data__gte=de, data__lte=ate)
    if f['estornadas'] == '1':
        qs = qs.filter(estornada=True)
    elif f['estornadas'] != 'todas':
        qs = qs.filter(estornada=False)
    if f['loja'].isdigit():
        qs = qs.filter(titulo__loja_id=int(f['loja']))
    if f['conta'].isdigit():
        qs = qs.filter(conta_id=int(f['conta']))
    if f['q']:
        qs = qs.filter(Q(titulo__descricao__icontains=f['q']) | Q(titulo__pessoa_nome__icontains=f['q'])
                       | Q(titulo__numero_documento__icontains=f['q']) | Q(observacao__icontains=f['q']))
    lista = list(qs.select_related('titulo', 'titulo__loja', 'conta', 'criado_por', 'estornada_por')
                 .order_by('-data', '-id')[:500])
    validas = [b for b in lista if not b.estornada]
    return Response({
        'resultados': [_baixa(request, b, com_titulo=True) for b in lista], 'filtro': f,
        'total': num(sum((b.total for b in validas), ZERO)),
        'total_juros': num(sum((b.juros + b.multa for b in validas), ZERO)),
        'total_desconto': num(sum((b.desconto for b in validas), ZERO)),
        'limitado': len(lista) == 500,
        'pode_estornar': pode(user, 'baixas.estornar'),
    })


@api(['POST'])
def baixa_editar(request, pk):
    """Corrige a baixa pela web: {data, conta, forma, pago (ou valor), juros, multa, desconto, observacao} +
    comprovante. O que o app não mandar fica como está."""
    exigir(request.user, 'baixas.estornar')
    request._request.user = request.user
    b = web._baixa_ou_404(request._request, pk)
    atual = {'data': dia(b.data), 'conta': b.conta_id, 'forma': b.forma, 'valor': str(b.valor), 'juros': str(b.juros),
             'multa': str(b.multa), 'desconto': str(b.desconto), 'observacao': b.observacao}
    corpo = corpo_da_web(request)
    for chave, valor in atual.items():
        if chave not in corpo:
            corpo[chave] = '' if valor is None else str(valor)
    _resposta, mensagens = chamar_web(request, web.baixa_editar, pk, post=corpo)
    return resposta_da_web(mensagens)


@api(['POST'])
def baixa_estornar(request, pk):
    """{motivo} — o título volta a ficar em aberto (servicos.estornar_baixa)."""
    exigir(request.user, 'baixas.estornar')
    _resposta, mensagens = chamar_web(request, web.baixa_estornar, pk)
    return resposta_da_web(mensagens)


# ── Caixa das lojas ──────────────────────────────────────────────────────────
@api()
def caixa(request):
    """Visão por loja (views.py:239): cartões a conferir, a pagar/receber em aberto, pagas/recebidas em 30 dias."""
    user = request.user
    exigir(user, 'caixa.ver')
    lojas = list(web.lojas_do(user))
    escolhida = None
    if (request.query_params.get('loja') or '').isdigit():
        escolhida = next((l for l in lojas if l.id == int(request.query_params['loja'])), None)
    if escolhida is None and len(lojas) == 1:
        escolhida = lojas[0]
    hoje = timezone.localdate()
    blocos = []
    if escolhida:
        abertos = Titulo.objects.filter(loja=escolhida, status__in=('ABERTO', 'PARCIAL'))
        baixas_30 = Baixa.objects.filter(titulo__loja=escolhida, estornada=False, data__gte=hoje - timedelta(days=30))
        if pode(user, 'cartoes'):
            rec = RecebivelCartao.objects.filter(loja=escolhida)
            pend = rec.filter(status__in=('PENDENTE', 'DIVERGENTE')).count()
            blocos.append({'chave': 'cartoes', 'titulo': 'Conciliação de cartões', 'valor': None,
                           'numero': f'{pend} a conferir', 'detalhe': f'{rec.count()} venda(s) da adquirente',
                           'alerta': pend > 0, 'caminho_web': f'/financeiro/cartoes/?loja={escolhida.id}'})
        for tipo, nome in (('PAGAR', 'Contas a pagar'), ('RECEBER', 'Contas a receber')):
            if pode(user, AREA_DO_TIPO[tipo]):
                agg = abertos.filter(tipo=tipo).aggregate(v=Sum('valor'), b=Sum('valor_baixado'), n=Count('id'))
                vencidos = abertos.filter(tipo=tipo, vencimento__lt=hoje).count()
                blocos.append({'chave': AREA_DO_TIPO[tipo], 'tipo': tipo, 'titulo': nome,
                               'valor': num((agg['v'] or ZERO) - (agg['b'] or ZERO)),
                               'numero': f'{agg["n"] or 0} em aberto',
                               'detalhe': f'{vencidos} vencido(s)' if vencidos else 'nada vencido', 'alerta': vencidos > 0})
        for tipo, nome in (('PAGAR', 'Contas pagas'), ('RECEBER', 'Contas recebidas')):
            if pode(user, AREA_DO_TIPO[tipo]):
                qs = list(baixas_30.filter(titulo__tipo=tipo))
                blocos.append({'chave': 'pagas' if tipo == 'PAGAR' else 'recebidas', 'tipo': tipo, 'titulo': nome,
                               'valor': num(sum((b.total for b in qs), ZERO)), 'numero': f'{len(qs)} nos últimos 30 dias',
                               'detalhe': '', 'alerta': False})
    return Response({'lojas': [loja(l) for l in lojas], 'loja': loja(escolhida), 'blocos': blocos})


# ── Arquivos (abertos dentro do app) ─────────────────────────────────────────
class _Pedido:
    def __init__(self, user):
        self.user = user


@registrar('financeiro_anexo')
def _arquivo_anexo(user, obj_id):
    # O mesmo recorte do ``anexo`` da web (views.py:761): título que a pessoa vê.
    from financeiro.permissoes import pode_entrar
    if not pode_entrar(user):
        raise Http404
    t = web._titulos_visiveis(user).get(pk=int(obj_id))
    if not t.anexo:
        raise Http404
    return t.anexo, t.anexo_nome or t.anexo.name.rsplit('/', 1)[-1], None


@registrar('financeiro_comprovante')
def _arquivo_comprovante(user, obj_id):
    from financeiro.permissoes import pode_entrar
    if not pode_entrar(user):
        raise Http404
    b = web._baixa_ou_404(_Pedido(user), int(obj_id))
    if not b.comprovante:
        raise Http404
    return b.comprovante, b.comprovante_nome or b.comprovante.name.rsplit('/', 1)[-1], None


urlpatterns = [
    path('opcoes/', opcoes, name='m_fin_opcoes'),
    path('titulos/', titulos, name='m_fin_titulos'),
    path('titulos/novo/', titulo_novo, name='m_fin_titulo_novo'),
    path('titulos/exportar/', titulos_exportar, name='m_fin_titulos_exportar'),
    path('titulos/<int:pk>/', titulo, name='m_fin_titulo'),
    path('titulos/<int:pk>/editar/', titulo_editar, name='m_fin_titulo_editar'),
    path('titulos/<int:pk>/ratear/', titulo_ratear, name='m_fin_titulo_ratear'),
    path('titulos/<int:pk>/cancelar/', titulo_cancelar, name='m_fin_titulo_cancelar'),
    path('titulos/<int:pk>/excluir/', titulo_excluir, name='m_fin_titulo_excluir'),
    path('titulos/<int:pk>/baixar/', titulo_baixar, name='m_fin_titulo_baixar'),
    path('titulos/baixar-lote/', baixar_lote, name='m_fin_baixar_lote'),
    path('baixas/', baixas, name='m_fin_baixas'),
    path('baixas/exportar/', baixas_exportar, name='m_fin_baixas_exportar'),
    path('baixas/<int:pk>/editar/', baixa_editar, name='m_fin_baixa_editar'),
    path('baixas/<int:pk>/estornar/', baixa_estornar, name='m_fin_baixa_estornar'),
    path('caixa/', caixa, name='m_fin_caixa'),
]
