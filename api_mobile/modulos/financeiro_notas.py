"""Financeiro no app — Notas fiscais (NF-e): lista, a nota, DANFE/XML, enviar à SEFAZ, consultar, cancelar, carta
de correção, excluir, lançar em contas a pagar/receber, importar XML e puxar da SEFAZ (PIS/Cofins).

De onde vem cada regra (``financeiro/views_nfe.py``):
- Quem vê: ``_notas_visiveis`` (recorte por loja); filtros da lista: ``notas`` (views_nfe.py:176).
- Os botões da nota seguem ``templates/financeiro/nota.html`` (enviar só ``editavel`` com ``notas.emitir`` e emissão
  ligada; cancelar com ``notas.cancelar``; correção com ``notas.emitir``; excluir rascunho nunca enviado ou importada).
- Toda ação roda a PRÓPRIA view (``nota_enviar``, ``nota_consultar``, ``nota_cancelar``, ``nota_correcao``,
  ``nota_excluir``, ``nota_lancar``, ``importar_xml``, ``importar_sefaz``): a regra de ``financeiro/nfe.py`` e o
  LogFinanceiro são os da web.
- Emitir é ato fiscal: além de ``notas.emitir``, o app manda ``confirmacao=EMITIR`` depois da confirmação na tela
  (a web pede ``confirm()`` antes de enviar, nota.html:141). Sem ela, nada vai à SEFAZ.
- DANFE e XML: o que ``nota_danfe``/``nota_xml`` devolvem (views_nfe.py:731-771), por link assinado do app.
"""
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import status
from rest_framework.response import Response

from financeiro import auditoria, danfe, nfe, views_nfe
from financeiro.models import Titulo
from financeiro.models_nfe import ConfiguracaoNFe, NotaFiscalEmitida
from financeiro.permissoes import e_superadmin, pode

from ..arquivos import link, registrar
from .financeiro_apoio import (api, chamar_web, dia, erro, exigir, iso, json_da_web, loja, num, pagina, pessoa_nome,
                               resposta_da_web)
from .financeiro_titulos import titulo_resumo

STATUS = dict(NotaFiscalEmitida.STATUS)


def _config():
    c = ConfiguracaoNFe.atual()
    return {'ligado': c.ligado, 'ambiente': c.ambiente, 'producao': c.producao,
            'ambiente_nome': 'Produção' if c.producao else 'Homologação'}


def _nota_resumo(n, lancada=None):
    return {
        'id': n.pk, 'numero': n.numero, 'serie': n.serie, 'chave': n.chave or None, 'status': n.status,
        'status_nome': STATUS.get(n.status, n.status), 'tipo_operacao': n.tipo_operacao, 'rotulo_tipo': n.rotulo_tipo,
        'devolucao': n.devolucao, 'origem': n.origem, 'origem_nome': n.get_origem_display(),
        'dest_nome': n.dest_nome, 'dest_documento': n.dest_documento_formatado or None, 'natureza': n.natureza,
        'valor_total': num(n.valor_total), 'emitida_em': iso(n.emitida_em), 'criado_em': iso(n.criado_em),
        'ambiente': n.ambiente, 'loja': loja(n.loja), 'nosso': n.nosso_rotulo if (n.emitente_id or n.nosso_cnpj) else None,
        'so_resumo': n.so_resumo, 'lancada': lancada,
    }


def _nota_ou_404(request, pk):
    return get_object_or_404(views_nfe._notas_visiveis(request.user), pk=pk)


@api()
def notas(request):
    """?status &tipo=saida|entrada|devolucao &origem=PORTAL|PROPRIA|TERCEIRO &q &pagina (views_nfe.py:176)."""
    user = request.user
    exigir(user, 'notas.ver')
    qs = views_nfe._notas_visiveis(user)
    contagem = dict(qs.values_list('status').annotate(n=Count('id')))
    g = request.query_params
    st = g.get('status', '')
    if st in STATUS:
        qs = qs.filter(status=st)
    tipo = g.get('tipo', '')
    if tipo == 'saida':
        qs = qs.filter(tipo_operacao='1').exclude(finalidade='4')
    elif tipo == 'entrada':
        qs = qs.filter(tipo_operacao='0').exclude(finalidade='4')
    elif tipo == 'devolucao':
        qs = qs.filter(finalidade='4')
    origem = g.get('origem', '')
    if origem in dict(NotaFiscalEmitida.ORIGENS):
        qs = qs.filter(origem=origem)
    busca = (g.get('q') or '').strip()
    if busca:
        digitos = nfe.so_digitos(busca)
        filtro = Q(dest_nome__icontains=busca) | Q(natureza__icontains=busca)
        if digitos:
            filtro |= Q(dest_documento__contains=digitos) | Q(chave__contains=digitos)
            if len(digitos) <= 9:
                filtro |= Q(numero=int(digitos))
        qs = qs.filter(filtro)
    qs = qs.annotate(lancada=Exists(Titulo.objects.exclude(status='CANCELADO').filter(
        Q(nota_fiscal=OuterRef('pk')) | Q(nota__chave=OuterRef('chave')))))
    itens, meta = pagina(request, qs, 30)
    saida = {'resultados': [_nota_resumo(n, n.lancada) for n in itens], **meta}
    if meta['pagina'] == 1:
        inicio, fim = views_nfe._mes(g.get('competencia'))
        na_lista = NotaFiscalEmitida.objects.exclude(chave='')
        pendentes = (views_nfe._recebidas_da_sefaz(user, inicio, fim)
                     .exclude(chave__in=na_lista.exclude(xml_autorizado='').values('chave'))
                     .exclude(Q(chave__in=na_lista.filter(xml_autorizado='').values('chave')) & Q(xml_completo='')))
        saida.update({
            'contagem': [{'valor': v, 'rotulo': r, 'n': contagem.get(v, 0)} for v, r in NotaFiscalEmitida.STATUS],
            'total_geral': sum(contagem.values()),
            'origens': [{'valor': v, 'rotulo': r} for v, r in NotaFiscalEmitida.ORIGENS],
            'config': _config(), 'pode_emitir': pode(user, 'notas.emitir'),
            'tem_emitente': views_nfe._emitentes_do(user).exists(), 'e_superadmin': e_superadmin(user),
            'sefaz_competencia': inicio.strftime('%Y-%m'), 'sefaz_pendentes': pendentes.count(),
        })
    return Response(saida)


def _item(i):
    return {'ordem': i.ordem, 'codigo': i.codigo, 'descricao': i.descricao, 'ncm': i.ncm, 'cfop': i.cfop,
            'unidade': i.unidade, 'quantidade': num(i.quantidade), 'valor_unitario': num(i.valor_unitario),
            'valor_desconto': num(i.valor_desconto), 'valor_total': num(i.valor_total), 'cst_icms': i.cst_icms,
            'aliquota_icms': num(i.aliquota_icms), 'valor_icms': num(i.valor_icms)}


def _previa(request, n):
    """O que o modal "Lançar" da web abre (views_nfe.py:465 ``_previa_do_lancamento``)."""
    previa, parcelas = views_nfe._previa_do_lancamento(n)
    return {
        'tipo': previa.tipo, 'descricao': previa.descricao, 'pessoa_nome': previa.pessoa_nome,
        'pessoa_documento': previa.pessoa_documento, 'numero_documento': previa.numero_documento,
        'emissao': dia(previa.emissao), 'competencia': previa.competencia.strftime('%Y-%m') if previa.competencia else None,
        'vencimento': dia(previa.vencimento), 'valor': num(previa.valor), 'loja': previa.loja_id,
        'forma': previa.forma or None, 'plano': previa.plano_id, 'conta_prevista': previa.conta_prevista_id,
        'parcelas': [{'numero': p['numero'], 'vencimento': dia(p['vencimento']), 'valor': num(p['valor'])}
                     for p in parcelas],
    }


@api()
def nota(request, pk):
    user = request.user
    exigir(user, 'notas.ver')
    n = _nota_ou_404(request, pk)
    config = ConfiguracaoNFe.atual()
    itens = list(n.itens.all())
    problemas = nfe.validar(n, itens) if n.editavel else []
    eventos = list(n.eventos.select_related('enviado_por'))
    tipo, area = views_nfe._tipo_do_titulo(n)
    titulos = list(views_nfe._titulos_da_nota(n).select_related('loja', 'plano').prefetch_related('rateios__loja'))
    ativos = [t for t in titulos if t.status != 'CANCELADO']
    pode_lancar = views_nfe._pode_lancar(user, n) and not ativos
    emitir = pode(user, 'notas.emitir')
    pode_excluir = (n.status == 'RASCUNHO' and n.numero is None) or n.importada
    saida = _nota_resumo(n, bool(ativos))
    saida.update({
        'finalidade': n.finalidade, 'finalidade_nome': n.get_finalidade_display(),
        'chave_referenciada': n.chave_referenciada or None, 'cstat': n.cstat or None, 'motivo': n.motivo or None,
        'protocolo': n.protocolo or None, 'autorizada_em': iso(n.autorizada_em), 'cancelada_em': iso(n.cancelada_em),
        'pode_cancelar_ate': iso(n.pode_cancelar_ate),
        'emitente': {'nome': n.nosso_rotulo, 'cnpj': n.nosso_cnpj_formatado} if (n.emitente_id or n.nosso_cnpj) else None,
        'dest': {'nome': n.dest_nome, 'documento': n.dest_documento_formatado, 'ie': n.dest_ie or None,
                 'endereco': ', '.join(x for x in (n.dest_logradouro, n.dest_numero, n.dest_complemento, n.dest_bairro) if x),
                 'municipio': f'{n.dest_municipio}/{n.dest_uf}' if n.dest_municipio else None,
                 'email': n.dest_email or None, 'telefone': n.dest_telefone or None},
        'totais': {'produtos': num(n.valor_produtos), 'desconto': num(n.valor_desconto), 'frete': num(n.valor_frete),
                   'icms': num(n.valor_icms), 'pis': num(n.valor_pis), 'cofins': num(n.valor_cofins),
                   'total': num(n.valor_total)},
        'info_complementar': n.info_complementar or None,
        'itens': [_item(i) for i in itens],
        'problemas': problemas,
        'eventos': [{'id': e.pk, 'tipo': e.tipo, 'tipo_nome': e.get_tipo_display(), 'sequencia': e.sequencia,
                     'texto': e.texto, 'sucesso': e.sucesso, 'cstat': e.cstat or None, 'motivo': e.motivo or None,
                     'protocolo': e.protocolo or None, 'por': pessoa_nome(e.enviado_por), 'em': iso(e.enviado_em)}
                    for e in eventos],
        'historico': [{'quando': h.get('quando'), 'operacao': h.get('operacao'), 'cstat': h.get('cstat'),
                       'motivo': h.get('motivo')} for h in views_nfe._historico_para_tela(n)],
        'titulos': [titulo_resumo(t) for t in titulos], 'titulos_tipo': tipo, 'titulos_area': area,
        'danfe': link(request, 'financeiro_danfe', n.pk) if (n.xml_autorizado or (not n.importada and n.emitente_id)) else None,
        'danfe_previa': not n.xml_autorizado,
        'xml': link(request, 'financeiro_xml', n.pk) if (n.xml_autorizado or n.xml_assinado) else None,
        'config': _config(),
        'pode': {
            'enviar': n.editavel and emitir,
            'enviar_motivo': None if config.ligado and not problemas else (
                'Emissão desligada' if not config.ligado else 'Acerte os pontos da lista antes'),
            'consultar': bool(n.chave) and n.status != 'RASCUNHO' and not n.recebida and bool(n.emitente_id),
            'cancelar': n.status == 'AUTORIZADA' and not n.importada and pode(user, 'notas.cancelar'),
            'corrigir': n.status == 'AUTORIZADA' and not n.importada and emitir,
            'excluir': pode_excluir and emitir,
            'editar': n.editavel and emitir,
            'lancar': pode_lancar,
            'devolver': n.status == 'AUTORIZADA' and emitir and not n.devolucao and bool(n.emitente_id) and not n.so_resumo,
            'copiar': emitir and not n.recebida and bool(n.emitente_id),
        },
        'previa_lancamento': _previa(request, n) if pode_lancar else None,
        'caminho_web': f'/financeiro/notas/{n.pk}/',
    })
    return Response(saida)


@api(['POST'])
def nota_enviar(request, pk):
    """{confirmacao: "EMITIR"} — só depois da confirmação na tela do app. A regra é a de ``nfe.enviar``."""
    exigir(request.user, 'notas.emitir')
    _nota_ou_404(request, pk)
    if (request.data.get('confirmacao') or '') != 'EMITIR':
        return erro('Confirme o envio da nota à SEFAZ.')
    _r, mensagens = chamar_web(request, views_nfe.nota_enviar, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def nota_consultar(request, pk):
    exigir(request.user, 'notas.ver')
    _nota_ou_404(request, pk)
    _r, mensagens = chamar_web(request, views_nfe.nota_consultar, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def nota_cancelar(request, pk):
    """{justificativa, confirmacao: "CANCELAR"} — cancelamento na SEFAZ não tem volta."""
    exigir(request.user, 'notas.cancelar')
    _nota_ou_404(request, pk)
    if (request.data.get('confirmacao') or '') != 'CANCELAR':
        return erro('Confirme o cancelamento da nota na SEFAZ.')
    _r, mensagens = chamar_web(request, views_nfe.nota_cancelar, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def nota_correcao(request, pk):
    """{correcao} — carta de correção na SEFAZ."""
    exigir(request.user, 'notas.emitir')
    _nota_ou_404(request, pk)
    _r, mensagens = chamar_web(request, views_nfe.nota_correcao, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def nota_excluir(request, pk):
    exigir(request.user, 'notas.emitir')
    _nota_ou_404(request, pk)
    _r, mensagens = chamar_web(request, views_nfe.nota_excluir, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def nota_lancar(request, pk):
    """Lança a nota em contas a pagar/receber (views_nfe.py:503). Corpo = o do título novo, mais
    parcela_vencimento[] e parcela_valor[] (as duplicatas da nota), e o rateio por valor em R$."""
    exigir(request.user, 'notas.ver')
    _nota_ou_404(request, pk)
    ultimo = Titulo.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    _r, mensagens = chamar_web(request, views_nfe.nota_lancar, pk)
    novos = list(Titulo.objects.filter(pk__gt=ultimo, criado_por=request.user, nota_fiscal_id=pk)
                 .values_list('pk', flat=True))
    return resposta_da_web(mensagens, status.HTTP_201_CREATED, ids=novos)


@api(['POST'])
def importar_xml(request):
    """Arquivos ``xml`` (um ou vários XML, ou .zip) — a resposta é o resumo por arquivo da web."""
    exigir(request.user, 'notas.emitir')
    resposta, mensagens = chamar_web(request, views_nfe.importar_xml, json_web=True)
    corpo = json_da_web(resposta)
    if resposta.status_code != 200:
        return erro(corpo.get('erro') or next((t for n, t in mensagens if n == 'error'), 'Não foi possível importar.'))
    return Response(corpo)


@api(['POST'])
def importar_sefaz(request):
    """{competencia: AAAA-MM} — puxa as NF-e recebidas na SEFAZ do mês (já baixadas no PIS/Cofins)."""
    exigir(request.user, 'notas.emitir')
    _r, mensagens = chamar_web(request, views_nfe.importar_sefaz)
    return resposta_da_web(mensagens)


# ── DANFE e XML dentro do app ────────────────────────────────────────────────
def _nota_do_link(user, obj_id):
    if not pode(user, 'notas.ver'):
        raise Http404
    return views_nfe._notas_visiveis(user).get(pk=int(obj_id))


@registrar('financeiro_danfe')
def _arquivo_danfe(user, obj_id):
    from django.core.files.base import ContentFile
    n = _nota_do_link(user, obj_id)
    if not n.xml_autorizado and (n.importada or not n.emitente_id):
        raise Http404
    if n.xml_autorizado:
        pdf = danfe.gerar(n.xml_autorizado, previa='NF-E CANCELADA' if n.status == 'CANCELADA' else '')
        nome = f'DANFE-{n.chave}.pdf'
    else:
        pdf = danfe.gerar(views_nfe._xml_de_previa(n), previa='PRÉVIA — NOTA NÃO AUTORIZADA, SEM VALOR FISCAL')
        nome = f'DANFE-previa-{n.pk}.pdf'
    return ContentFile(pdf, name=nome), nome, 'application/pdf'


@registrar('financeiro_xml')
def _arquivo_xml(user, obj_id):
    from django.core.files.base import ContentFile
    n = _nota_do_link(user, obj_id)
    if n.xml_autorizado:
        conteudo, nome = n.xml_autorizado, f'{n.chave}-procNFe.xml'
    elif n.xml_assinado:
        conteudo, nome = '<?xml version="1.0" encoding="UTF-8"?>' + n.xml_assinado, f'{n.chave}-NAO-AUTORIZADA.xml'
    else:
        raise Http404
    # A web registra o download do XML (views_nfe.py:741); aqui também, com a pessoa do link.
    auditoria.registrar(None, 'EXPORTAR', f'Baixou o XML da NF-e {n.chave} (app)', area='notas', obj=n, loja=n.loja,
                        usuario=user)
    return ContentFile(conteudo.encode('utf-8'), name=nome), nome, 'application/xml'


urlpatterns = [
    path('notas/', notas, name='m_fin_notas'),
    path('notas/importar-xml/', importar_xml, name='m_fin_notas_importar_xml'),
    path('notas/importar-sefaz/', importar_sefaz, name='m_fin_notas_importar_sefaz'),
    path('notas/<int:pk>/', nota, name='m_fin_nota'),
    path('notas/<int:pk>/enviar/', nota_enviar, name='m_fin_nota_enviar'),
    path('notas/<int:pk>/consultar/', nota_consultar, name='m_fin_nota_consultar'),
    path('notas/<int:pk>/cancelar/', nota_cancelar, name='m_fin_nota_cancelar'),
    path('notas/<int:pk>/correcao/', nota_correcao, name='m_fin_nota_correcao'),
    path('notas/<int:pk>/excluir/', nota_excluir, name='m_fin_nota_excluir'),
    path('notas/<int:pk>/lancar/', nota_lancar, name='m_fin_nota_lancar'),
]
