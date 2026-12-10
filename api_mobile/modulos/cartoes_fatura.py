"""Cartões no app — fatura Itaú: conciliação de um cartão e a conciliação geral (vários cartões por fatura).

A leitura é a da web (``cartoes.fatura.ler_fatura``: vários cartões, seção internacional + IOF, parcelas
futuras fora) e a conciliação também (``views._conciliar_cartao`` e ``views._conciliacao_geral``). Como na
web, nada vai para o banco: a fatura lida fica guardada para a pessoa (cartoes_comum.SessaoNoCache, as
mesmas chaves da sessão da web), o que deixa abrir cada cartão da fatura e exportar sem subir o PDF de novo.

- ``fatura/`` GET: a última fatura geral lida; POST (multipart ``fatura`` + ``referencia`` opcional): lê e
  concilia todos os finais. Só quem gere os cartões (``pode_gerir_cartoes``), como a web.
- ``fatura/exportar/``: link (5 min) da planilha geral. ``fatura/limpar/``: só SUPERADMIN, como a web.
- ``<pk>/fatura/`` GET ``?geral=1`` (vindo da geral) ou a última deste cartão; POST: lê o PDF só para ele.
- ``<pk>/fatura/exportar/``: link da planilha da última conciliação deste cartão.
"""
import io
import logging

from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.response import Response

from cartoes import views as web
from cartoes.fatura import janela_do_portal, ler_fatura
from cartoes.models import Cartao
from cartoes.permissions import can_manage_cartao, is_superadmin, pode_gerir_cartoes

from ..arquivos import link, registrar
from .cartoes_comum import (SessaoNoCache, api, cartao_resumo, decimal_ou_none, dia, erro, gasto_curto,
                            item_da_fatura, num)

logger = logging.getLogger(__name__)

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
SO_QUEM_GERE = 'A conciliação geral é de quem gere os cartões.'
SITUACOES = ('conferido', 'divergente', 'nao_lancado', 'sem_cobranca')


def _ler_pdf(request):
    """Mesmo caminho de views._ler_pdf_enviado: (leitura, None) ou (None, mensagem de erro)."""
    arquivo = request.FILES.get('fatura') if hasattr(request, 'FILES') else None
    if not arquivo:
        return None, 'Escolha o PDF da fatura.'
    # Sem mês informado, vale o vencimento impresso na própria fatura.
    referencia = parse_date(str(request.data.get('referencia') or ''))
    try:
        leitura = ler_fatura(arquivo, referencia=referencia.replace(day=1) if referencia else None)
    except Exception as exc:                                    # noqa: BLE001
        logger.warning('Falha lendo a fatura (app): %s', exc)
        return None, f'Não consegui ler esta fatura: {exc}'
    if not leitura['lancamentos']:
        return None, 'Não encontrei lançamentos neste PDF. É a fatura do cartão (Itaú)?'
    leitura['arquivo'] = arquivo.name
    return leitura, None


def _leitura(dados_final):
    """O resumo lido de um final (cartoes/fatura.py:ler_fatura → cartoes[final])."""
    if not dados_final:
        return None
    return {
        'nome': dados_final.get('nome', ''),
        'declarado': decimal_ou_none(dados_final.get('declarado')),
        'declarado_nacional': decimal_ou_none(dados_final.get('declarado_nacional')),
        'declarado_internacional': decimal_ou_none(dados_final.get('declarado_internacional')),
        'lido': decimal_ou_none(dados_final.get('lido')),
        'lido_nacional': decimal_ou_none(dados_final.get('lido_nacional')),
        'lido_internacional': decimal_ou_none(dados_final.get('lido_internacional')),
        'lancamentos': dados_final.get('lancamentos', 0),
        'internacionais': dados_final.get('internacionais', 0),
        'confere': bool(dados_final.get('confere')),
        'diferenca': decimal_ou_none(dados_final.get('diferenca')),
    }


def _contagem(relatorio):
    return {s: sum(1 for l in relatorio['linhas'] if l['situacao'] == s) for s in SITUACOES}


def _relatorio(relatorio, com_linhas=True):
    saida = {
        'total_fatura': num(relatorio['total_fatura']), 'total_extrato': num(relatorio['total_extrato']),
        'total_conferido': num(relatorio['total_conferido']),
        'percentual_conciliado': relatorio['percentual_conciliado'],
        'diferenca_total': num(relatorio['diferenca_total']),
        'total_divergencia': num(relatorio['total_divergencia']),
        'total_so_na_fatura': num(relatorio['total_so_na_fatura']),
        'total_so_no_extrato': num(relatorio['total_so_no_extrato']),
        'contagem': _contagem(relatorio),
        'por_categoria': [{'categoria': c.get('categoria'), 'valor': num(c.get('valor'))}
                          for c in relatorio.get('por_categoria') or []],
    }
    if com_linhas:
        saida['linhas'] = [{
            'situacao': l['situacao'], 'fatura': item_da_fatura(l['fatura']), 'gasto': gasto_curto(l['gasto']),
            'diferenca': num(l.get('diferenca')), 'parcelado': bool(l.get('parcelado')),
            'total_parcelado': num(l.get('total_parcelado')),
        } for l in relatorio['linhas']]
    return saida


# ── Conciliação geral (views.fatura_geral) ───────────────────────────────────
def _geral_em_json(user, geral):
    contexto = web._conciliacao_geral(user, geral)
    return {
        'referencia': dia(geral['referencia']), 'vencimento': dia(geral.get('vencimento')),
        'arquivo': geral.get('arquivo', ''),
        'total_declarado': num(geral.get('total_declarado')), 'total_lido': num(geral['total_lido']),
        'confere_total': geral.get('total_declarado') is not None and geral['total_lido'] == geral['total_declarado'],
        'total_portal': num(contexto['total_portal']), 'total_conferido': num(contexto['total_conferido']),
        'percentual_conciliado': contexto['percentual_conciliado'],
        'total_nao_cadastrados': num(contexto['total_nao_cadastrados']),
        'finais': [{
            'final': l['final'], 'leitura': _leitura(l['leitura']),
            'cartao': cartao_resumo(l['cartao']) if l['cartao'] else None,
            'ambiguo': l['ambiguo'],
            'candidatos': [{'id': c.pk, 'titulo': c.titulo, 'ativo': c.ativo} for c in l['candidatos']],
            'relatorio': _relatorio(l['relatorio'], com_linhas=False) if l['relatorio'] else None,
        } for l in contexto['linhas_geral']],
        'fora_da_fatura': [cartao_resumo(c) for c in contexto['fora_da_fatura']],
    }


@api(('GET', 'POST'))
def fatura_geral(request):
    user = request.user
    if not pode_gerir_cartoes(user):
        return erro(SO_QUEM_GERE, status.HTTP_403_FORBIDDEN)
    sessao = SessaoNoCache(user)
    avisos = []
    if request.method == 'POST':
        leitura, problema = _ler_pdf(request)
        if problema:
            return erro(problema)
        web._guardar_fatura_geral(sessao, leitura, leitura['arquivo'])
        sessao.salvar()
        if not leitura['confere_total'] and leitura.get('total_declarado') is not None:
            avisos.append(f"A leitura somou R$ {leitura['total_lido']}, mas a fatura declara "
                          f"R$ {leitura['total_declarado']}. Confira os cartões marcados antes de usar o relatório.")
    geral = web._fatura_geral_da_sessao(sessao)
    return Response({'geral': _geral_em_json(user, geral) if geral else None, 'avisos': avisos,
                     'pode_limpar': is_superadmin(user)})


@registrar('cartoes_fatura_geral')
def _xlsx_geral(user, _obj_id):
    if not pode_gerir_cartoes(user):
        raise PermissionError
    geral = web._fatura_geral_da_sessao(SessaoNoCache(user))
    if not geral:
        raise LookupError
    resposta = web.conciliacao_geral_excel(web._conciliacao_geral(user, geral))
    return io.BytesIO(resposta.content), f"conciliacao_geral_{geral['referencia']:%Y%m}.xlsx", XLSX


@api()
def fatura_geral_exportar(request):
    if not pode_gerir_cartoes(request.user):
        return erro(SO_QUEM_GERE, status.HTTP_403_FORBIDDEN)
    geral = web._fatura_geral_da_sessao(SessaoNoCache(request.user))
    if not geral:
        return erro('Envie a fatura primeiro para gerar o relatório.')
    return Response({'url': link(request, 'cartoes_fatura_geral', 0),
                     'nome': f"conciliacao_geral_{geral['referencia']:%Y%m}.xlsx"})


@api(('POST',))
def fatura_limpar(request):
    """POST {cartao?} — limpa a fatura inteira ou só a conciliação de um cartão (views.fatura_limpar)."""
    if not is_superadmin(request.user):
        return erro('Só o SUPERADMIN limpa a conciliação.', status.HTTP_403_FORBIDDEN)
    sessao = SessaoNoCache(request.user)
    cartao_id = str(request.data.get('cartao') or '').strip()
    if cartao_id.isdigit():
        guardadas = sessao.session.get('cartoes_conciliacao') or {}
        guardadas.pop(cartao_id, None)
        sessao.session['cartoes_conciliacao'] = guardadas
        sessao.salvar()
        return Response({'mensagem': 'Conciliação deste cartão limpa.'})
    sessao.session.pop('cartoes_fatura_geral', None)
    sessao.session.pop('cartoes_conciliacao', None)
    sessao.salvar()
    return Response({'mensagem': 'Conciliação da fatura limpa. Envie outra fatura para conciliar de novo.'})


# ── Conciliação de um cartão (views.fatura_conciliar) ────────────────────────
@api(('GET', 'POST'))
def fatura_cartao(request, pk):
    user = request.user
    cartao = get_object_or_404(Cartao.objects.select_related('responsavel__sector'), pk=pk)
    if not can_manage_cartao(user, cartao):
        return erro('Você não tem acesso a este cartão.', status.HTTP_403_FORBIDDEN)
    sessao = SessaoNoCache(user)
    leitura_cartoes, referencia, arquivo, do_cartao = None, None, '', None
    if request.method == 'POST':
        leitura, problema = _ler_pdf(request)
        if problema:
            return erro(problema)
        leitura_cartoes, referencia, arquivo = leitura['cartoes'], leitura['referencia'], leitura['arquivo']
        do_cartao = [i for i in leitura['lancamentos'] if i['last4'] == cartao.last4]
        # A fatura inteira também fica guardada: dá para abrir os outros cartões dela sem subir o PDF de novo.
        if pode_gerir_cartoes(user):
            web._guardar_fatura_geral(sessao, leitura, arquivo)
    elif request.query_params.get('geral'):
        geral = web._fatura_geral_da_sessao(sessao)
        if geral:
            leitura_cartoes, referencia, arquivo = geral['cartoes'], geral['referencia'], geral['arquivo']
            do_cartao = [i for i in geral['lancamentos'] if i['last4'] == cartao.last4]
    else:
        guardado = web._fatura_da_sessao(sessao, cartao)
        if guardado:
            referencia, do_cartao, leitura_um, arquivo = guardado
            leitura_cartoes = {cartao.last4: leitura_um} if leitura_um else {}

    base = {'cartao': cartao_resumo(cartao), 'pode_gerir': pode_gerir_cartoes(user),
            'pode_limpar': is_superadmin(user), 'conciliacao': None, 'avisos': []}
    if do_cartao is None:
        sessao.salvar()
        return Response(base)
    if not do_cartao:
        sessao.salvar()
        return erro(f'A fatura não tem lançamentos do final {cartao.last4}. '
                    f"Cartões encontrados no arquivo: {', '.join(sorted(leitura_cartoes or {})) or 'nenhum'}.")

    conferencia = (leitura_cartoes or {}).get(cartao.last4)
    web._guardar_fatura(sessao, cartao, referencia, do_cartao, conferencia, arquivo)
    sessao.salvar()
    relatorio = web._conciliar_cartao(cartao, do_cartao)
    inicio, fim = janela_do_portal(do_cartao)
    outros = (web._outros_cartoes_da_fatura(user, leitura_cartoes, cartao.last4)
              if leitura_cartoes and len(leitura_cartoes) > 1 else [])
    if conferencia and not conferencia['confere']:
        base['avisos'].append(
            'A soma dos lançamentos lidos não bateu com o total que a fatura declara para o final '
            f"{cartao.last4} (diferença de R$ {conferencia['diferenca']}). Confira o relatório antes de usá-lo.")
    base['conciliacao'] = {
        'referencia': dia(referencia), 'arquivo': arquivo, 'janela': {'de': dia(inicio), 'ate': dia(fim)},
        'internacionais': sum(1 for i in do_cartao if i.get('internacional')),
        'conferencia': _leitura(conferencia),
        'relatorio': _relatorio(relatorio),
        'outros_cartoes': [{'final': o['final'], 'nome': o['nome'], 'total': num(o['total']),
                            'cartao': ({'id': o['cartao'].pk, 'titulo': o['cartao'].titulo} if o['cartao'] else None)}
                           for o in outros],
    }
    return Response(base)


@registrar('cartoes_fatura_cartao')
def _xlsx_cartao(user, obj_id):
    cartao = Cartao.objects.get(pk=int(obj_id))
    if not can_manage_cartao(user, cartao):
        raise PermissionError
    guardado = web._fatura_da_sessao(SessaoNoCache(user), cartao)
    if not guardado:
        raise LookupError
    referencia, lancamentos, leitura, arquivo = guardado
    relatorio = web._conciliar_cartao(cartao, lancamentos)
    resposta = web.conciliacao_excel(cartao, relatorio, referencia, leitura=leitura, arquivo=arquivo,
                                     janela=janela_do_portal(lancamentos))
    return io.BytesIO(resposta.content), f'conciliacao_cartao_{cartao.last4}.xlsx', XLSX


@api()
def fatura_cartao_exportar(request, pk):
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        return erro('Você não tem acesso a este cartão.', status.HTTP_403_FORBIDDEN)
    if not web._fatura_da_sessao(SessaoNoCache(request.user), cartao):
        return erro('Envie a fatura primeiro para gerar o relatório.')
    return Response({'url': link(request, 'cartoes_fatura_cartao', cartao.pk),
                     'nome': f'conciliacao_cartao_{cartao.last4}.xlsx'})


urlpatterns = [
    path('fatura/', fatura_geral, name='m_cartoes_fatura'),
    path('fatura/exportar/', fatura_geral_exportar, name='m_cartoes_fatura_exportar'),
    path('fatura/limpar/', fatura_limpar, name='m_cartoes_fatura_limpar'),
    path('<int:pk>/fatura/', fatura_cartao, name='m_cartoes_fatura_cartao'),
    path('<int:pk>/fatura/exportar/', fatura_cartao_exportar, name='m_cartoes_fatura_cartao_exportar'),
]
