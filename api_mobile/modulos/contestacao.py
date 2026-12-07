"""Módulo Contestação no app (/api/mobile/v1/m/contestacao/): o /contestacao/ do portal no celular.

Regras de onde vieram (contestacao/views.py, salvo indicação):
- Entrada: ``_can_access_contestation_module`` (views.py:97) — a mesma da ``exclusion_list`` e do
  menu (context_processors.py): quem contesta, ADMINISTRATIVO+, Ilha de Qualidade, gestão global,
  liberação individual do módulo e o CN (vendedor com venda na base do ciclo, ``equipe.e_cn``).
- Base do mês da loja: o lote mais novo, no escopo da pessoa (``_apply_exclusion_scope_for_user``,
  views.py:312), com os filtros da tela (``exclusion_list``, views.py:1036-1090).
- Sim (motivo + evidência): a PRÓPRIA ``cart_draft_upsert`` (views.py:1403) — a evidência sobe uma a
  uma, na hora, pela câmera ou arquivo; Não/desfazer/de acordo do CN/manter o Não: as próprias views
  (``responder_nao``, ``desfazer_nao``, ``cn_de_acordo_nao``, ``manter_nao``).
- Carrinho: ``cart_draft_list`` (solta o que já está contestado ou respondido Não), ``cart_check``
  (conferência no servidor antes de enviar, também a da loja inteira) e ``bulk_create_contestation``
  em JSON — o app manda em pedaços de ``LOTE_CARRINHO`` (5) e só sai do carrinho o que virou
  contestação (o servidor apaga o rascunho das ``criadas``).
- Balanço do ciclo: ``_balanco_do_ciclo`` (views.py:393) e o painel da equipe ``_painel_da_equipe``.
- Minhas contestações, detalhe, de acordo/negar do gerente: ``my_contestations``,
  ``contestation_detail``, ``confirm_contestation``, ``deny_contestation``.

Gestão (/gestao/: lista, aprovar, rejeitar, pagar, carrinho do gestor, reiniciar loja, dashboard,
exportações, histórico, sincronizar) em ``contestacao_gestao.py``.
"""
import mimetypes

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.urls import include, path
from rest_framework import status
from rest_framework.response import Response

from contestacao import equipe
from contestacao import views as web
from contestacao.models import (Contestation, ContestationCartDraft, ExclusionRecord,
                                RespostaNaoContesta)

from .. import dados
from ..arquivos import link, registrar
from ..permissoes import e_superadmin
from . import contestacao_comum as cm

POR_PAGINA = 50          # a tela da web pagina de 50 em 50 (views.py:1112)


def pode_entrar(user):
    return web._can_access_contestation_module(user)


MODULO = {'rotulo': 'Contestação', 'descricao': 'Exclusões da Vivo, carrinho e análise',
          'icone': 'git-pull-request-outline', 'cor': '#9A3412', 'pode_entrar': pode_entrar}

api = cm.api


# ── Apoio ─────────────────────────────────────────────────────────────────────

def _rotulo(situacao):
    if situacao == 'falhou':
        return 'Não chegou ao servidor: confira e tente de novo'
    return web.ROTULO_SITUACAO.get(situacao, situacao)


def _com_rotulos(itens, chave='situacao'):
    for item in itens or []:
        item[f'{chave}_rotulo'] = _rotulo(item.get(chave))
    return itens


def _nao(r, user, pode_responder, com_venda=False):
    """O Não de uma venda (``RespostaNaoContesta``) como a tela mostra (_nao_info.html)."""
    saida = {
        'justificativa': r.justificativa,
        'respondido_por': cm.nome(r.preenchido_por) if r.preenchido_por_id else None,
        'em': dados.iso(r.atualizado_em),
        'cn': cm.nome(r.cn) if r.cn_id else None,
        'situacao_cn': r.situacao_cn,
        'situacao_cn_rotulo': r.get_situacao_cn_display(),
        'prazo_cn': dados.iso(r.prazo_cn),
        'cn_respondido_em': dados.iso(r.cn_respondido_em),
        'cn_motivo': r.cn_motivo or '',
        'gerente_resposta': r.gerente_resposta or '',
        'mantido_por': cm.nome(r.mantido_por) if r.mantido_por_id else None,
        # O de acordo é do CN dono da venda, dentro do prazo (equipe.pode_dar_de_acordo_no_nao); desde 03/12/2026 o
        # SUPERADMIN também dá o de acordo "pelo CN" — discordar segue só do CN.
        'eu_dou_de_acordo': equipe.pode_dar_de_acordo_no_nao(user, r),
        'eu_discordo': equipe.pode_dar_de_acordo_no_nao(user, r, 'discorda'),
        'pelo_cn': bool(r.cn_id and r.cn_id != user.pk and equipe.pode_dar_de_acordo_no_nao(user, r)),
        # "(dado por X, pelo CN)" quando o de acordo foi de outra pessoa (_nao_info.html).
        'de_acordo_dado_por': cm.nome(r.cn_respondido_por)
        if r.cn_respondido_por_id and r.cn_respondido_por_id != r.cn_id else None,
        # A discordância do CN volta para o gerente decidir (manter_nao, views.py:2236).
        'posso_manter': bool(pode_responder and r.situacao_cn == RespostaNaoContesta.DISCORDA),
    }
    if com_venda:
        saida['venda'] = cm.venda_basica(r.exclusion)
    return saida


def _participante(p):
    return {
        'vendedor': p['vendedor'], 'cn': cm.nome(p['cn']) if p.get('cn') else None,
        **{k: p.get(k, 0) for k in ('total', 'contestada', 'sim', 'nao', 'sim_incompleto', 'pendente', 'faltam',
                                     'cn_aguardando', 'cn_de_acordo', 'cn_automatico', 'cn_discorda', 'cn_mantido')},
        'respondido': p.get('respondido', False),
    }


def _painel(user, painel, pode_responder):
    """``_painel_da_equipe`` (views.py:1186) em JSON."""
    trava = painel.get('trava')
    return {
        'papel': painel['papel'],
        'pode_enviar': painel.get('pode_enviar', False),
        'para_enviar': painel.get('para_enviar', 0),
        'para_enviar_liberado': painel.get('para_enviar_liberado', 0),
        'lojas_livres': painel.get('lojas_livres', 0),
        'faltam': painel.get('faltam', 0),
        'aguardando': painel.get('aguardando', 0),
        'prazo_horas': painel.get('prazo_horas', int(equipe.PRAZO_CN.total_seconds() // 3600)),
        'sim_do_cn': painel.get('sim_do_cn', 0),
        'pendentes_do_gerente': painel.get('pendentes_do_gerente', 0),
        'total_do_cn': painel.get('total_do_cn', 0),
        'trava': equipe.trava_para_json(trava) if trava else None,
        'lojas': [{
            'filial': loja['filial'], 'faltam': loja.get('faltam', 0), 'para_enviar': loja.get('para_enviar', 0),
            'cn_aguardando': loja.get('cn_aguardando', 0), 'cn_discorda': loja.get('cn_discorda', 0),
            'cn_automatico': loja.get('cn_automatico', 0), 'travada': loja.get('travada', False),
            'participantes': [_participante(p) for p in loja.get('participantes', [])],
        } for loja in painel.get('lojas', [])],
        'naos': [_nao(r, user, False, com_venda=True) for r in painel.get('naos', [])],
        'discordancias': [_nao(r, user, pode_responder, com_venda=True) for r in painel.get('discordancias', [])],
    }


def _balanco(b):
    return {
        'enviadas': b['enviadas'], 'valor_enviado': cm.num(b['valor_enviado']),
        'no_carrinho': b['no_carrinho'], 'prontas': b['prontas'], 'paradas': b['paradas'],
        'paradas_detalhe': b['paradas_detalhe'], 'desde': dados.iso(b['desde']),
    }


# ── Resumo (o topo do /contestacao/) ──────────────────────────────────────────

@api()
def resumo(request):
    user = request.user
    estado = web._get_sync_window_state(user)
    lote = web._get_latest_sync_batch()
    escopo = (None if lote is None
              else web._apply_exclusion_scope_for_user(web._exclusoes().filter(sync_batch=lote), user))
    painel = web._painel_da_equipe(user, lote, qs_escopo_lote=escopo)
    pode_contestar = web._can_create_contestations(user)
    pode_gerenciar = web._can_manage_contestations(user)
    antigas = web._exclusoes().exclude(sync_batch=lote).count() if lote is not None else 0
    return Response({
        'papel': painel['papel'],
        'janela': cm.janela(estado),
        'lote': ({'id': lote.pk, 'criado_em': dados.iso(lote.created_at), 'registros': lote.record_count}
                 if lote else None),
        'balanco': _balanco(web._balanco_do_ciclo(user, estado)),
        'equipe': _painel(user, painel, pode_contestar),
        'valores_divergentes': web._contagem_valores_divergentes(user),
        'antigas': antigas,
        'min_justificativa': equipe.MIN_JUSTIFICATIVA,
        'lote_envio': web.LOTE_CARRINHO,
        'permissoes': {
            'contestar': pode_contestar,
            'gerenciar': pode_gerenciar,
            'dashboard': pode_gerenciar,
            'sincronizar': web._can_sync_exclusions(user),
            'liberar_setor': web._can_view_all_contestation_scope(user),
            'gestores_globais': web._can_assign_global_contestation_managers(user),
            # Resumo do ciclo no WhatsApp: só SUPERADMIN (urls.py:39).
            'resumo_whatsapp': e_superadmin(user),
            # Contestação de valores segue com a regra antiga (views.py:114).
            'valores': web._acesso_ao_modulo_sem_cn(user),
            'minhas': pode_contestar or equipe.e_cn(user),
        },
    })


# ── Base do mês da loja ───────────────────────────────────────────────────────

def _vendas_filtradas(request, user):
    """O mesmo recorte de ``exclusion_list`` (views.py:1036-1090)."""
    qs = web._exclusoes()
    lote = web._get_latest_sync_batch()
    antigas = request.query_params.get('antigas') == '1'
    if lote is not None:
        qs = qs.exclude(sync_batch=lote) if antigas else qs.filter(sync_batch=lote)
    elif not antigas:
        qs = qs.none()
    qs = web._apply_exclusion_scope_for_user(qs, user)
    p = request.query_params
    busca = (p.get('q') or '').strip()
    if busca:
        qs = qs.filter(Q(vendedor__icontains=busca) | Q(nome_cliente__icontains=busca) | Q(cpf_cnpj__icontains=busca))
    if (p.get('pilar') or '').strip():
        qs = qs.filter(pilar__iexact=p['pilar'].strip())
    if (p.get('filial') or '').strip():
        qs = qs.filter(filial__iexact=p['filial'].strip())
    if (p.get('vendedor') or '').strip():
        qs = qs.filter(vendedor__iexact=p['vendedor'].strip())
    venda = (p.get('venda') or '').strip()
    if venda.isdigit():
        qs = qs.filter(pk=int(venda))
    if p.get('sem_resposta') == '1' and not antigas:
        qs = qs.filter(pk__in=equipe.ids_sem_resposta(list(qs.values_list('pk', flat=True))))
    return qs, lote, antigas


def _itens_da_pagina(request, user, registros, estado, pode_responder):
    ids = [r.pk for r in registros]
    # O Não de cada venda (com o de acordo do CN); prazo vencido vira automático antes (views.py:1101).
    equipe.expirar_prazos(ids=ids)
    respostas = {r.exclusion_id: r for r in RespostaNaoContesta.objects.filter(exclusion_id__in=ids)
                 .select_related('preenchido_por', 'cn', 'cn_respondido_por', 'mantido_por')}
    filtro_ciclo = (web._open_contestation_filter(estado['last_sync_at']) if estado['has_sync']
                    else Q(pk__in=[]))
    abertas = {c['exclusion_id']: c for c in Contestation.objects.filter(exclusion_id__in=ids)
               .filter(filtro_ciclo).values('exclusion_id', 'status', 'pk')}
    meus = {d.exclusion_id: d for d in ContestationCartDraft.objects.filter(user=user, exclusion_id__in=ids)}
    # O Sim no carrinho de OUTRA pessoa (views.py:1110).
    de_outros = {}
    for d in (ContestationCartDraft.objects.filter(exclusion_id__in=ids).exclude(user=user)
              .exclude(reason='').select_related('user').order_by('updated_at')):
        de_outros[d.exclusion_id] = d
    situacoes = equipe.situacao_das_vendas(ids)
    status_rotulo = dict(Contestation.STATUS_CHOICES)
    saida = []
    for r in registros:
        aberta = abertas.get(r.pk)
        meu = meus.get(r.pk)
        outro = de_outros.get(r.pk)
        situacao = situacoes.get(r.pk, 'pendente')
        resposta = respostas.get(r.pk)
        saida.append({
            **cm.venda_basica(r),
            'situacao': situacao,
            'situacao_rotulo': equipe.ROTULO_RESPOSTA.get(situacao, situacao),
            'contestacao': ({'id': aberta['pk'], 'status': aberta['status'],
                             'status_rotulo': status_rotulo.get(aberta['status'], aberta['status'])}
                            if aberta else None),
            'meu_rascunho': ({'motivo': meu.reason or '', 'tem_evidencia': bool(meu.attachment),
                              'evidencia_nome': meu.attachment.name.split('/')[-1] if meu.attachment else '',
                              'evidencia': link(request, 'contestacao', f'd{r.pk}') if meu.attachment else None}
                             if meu else None),
            'sim_de_outro': ({'nome': cm.nome(outro.user), 'em': dados.iso(outro.updated_at),
                              'tem_evidencia': bool(outro.attachment)} if outro else None),
            'nao': _nao(resposta, user, pode_responder) if resposta else None,
            'pode_responder': bool(pode_responder and not aberta),
        })
    return saida


@api()
def vendas(request):
    user = request.user
    qs, lote, antigas = _vendas_filtradas(request, user)
    estado = web._get_sync_window_state(user)
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(qs, POR_PAGINA)
    if numero > paginador.num_pages:
        registros, tem_mais = [], False
    else:
        pagina = paginador.page(numero)
        registros, tem_mais = list(pagina.object_list), pagina.has_next()
    # Quem responde a venda é o gerente (equipe.pode_responder): as vendas da lista já estão no
    # escopo dele, então basta o "pode contestar" (sem uma consulta de escopo por venda).
    pode_responder = web._can_create_contestations(user) and not antigas and not estado['is_blocked']
    corpo = {
        'resultados': _itens_da_pagina(request, user, registros, estado, pode_responder),
        'pagina': numero, 'total': paginador.count, 'tem_mais': tem_mais,
    }
    if numero == 1:
        corpo.update({
            'receita_total': cm.num(qs.aggregate(t=Sum('receita'))['t'] or 0),
            'pilares': [p for p in qs.values_list('pilar', flat=True).distinct().order_by('pilar') if p],
            'filiais': [f for f in qs.values_list('filial', flat=True).distinct().order_by('filial') if f],
            'antigas': antigas,
            'bloqueada': estado['is_blocked'],
        })
    return Response(corpo)


@api()
def venda(request, pk):
    user = request.user
    estado = web._get_sync_window_state(user)
    lote = web._get_latest_sync_batch()
    registro = web._apply_exclusion_scope_for_user(web._exclusoes().filter(pk=pk), user).first()
    if registro is None:
        return cm.erro('Venda não encontrada no seu escopo.', status.HTTP_404_NOT_FOUND)
    do_ciclo = lote is not None and registro.sync_batch_id == lote.pk
    pode_responder = web._can_create_contestations(user) and do_ciclo and not estado['is_blocked']
    item = _itens_da_pagina(request, user, [registro], estado, pode_responder)[0]
    item['do_ciclo'] = do_ciclo
    item['historico'] = [{
        'id': c.pk, 'status_rotulo': c.get_status_display(), 'criada_em': dados.iso(c.created_at),
    } for c in Contestation.objects.filter(exclusion=registro).order_by('-created_at')[:10]]
    return Response(item)


# ── Sim / Não da venda (o gerente responde; o CN dá o de acordo no Não) ───────

def _situacao_no_carrinho(user, pk):
    linhas, _ = web._conferir_itens_do_carrinho(user, [pk])
    situacao = linhas[0]['situacao'] if linhas else 'pronta'
    return {'situacao': situacao, 'situacao_rotulo': _rotulo(situacao)}


@api(['POST'])
def venda_sim(request, pk):
    """Sim: motivo e/ou evidência no carrinho (a evidência sobe agora, uma por vez)."""
    evidencia = request.FILES.get('evidencia') if hasattr(request, 'FILES') else None
    resposta, _ = cm.chamar(request, web.cart_draft_upsert, post={
        'exclusion_id': pk, 'reason': str(request.data.get('motivo') or '').strip(),
        'substituir_nao': '1' if str(request.data.get('substituir_nao') or '') in ('1', 'true', 'True') else '',
    }, arquivos={'attachment': evidencia})
    conteudo = cm.json_de(resposta)
    if resposta.status_code != 200 or not conteudo.get('success'):
        return cm.resposta_json(resposta)
    return Response({'item': conteudo.get('item'), **_situacao_no_carrinho(request.user, pk)})


@api(['POST'])
def venda_nao(request, pk):
    resposta, _ = cm.chamar(request, web.responder_nao, pk,
                            post={'justificativa': request.data.get('justificativa') or ''})
    return cm.resposta_json(resposta)


@api(['POST'])
def venda_nao_desfazer(request, pk):
    resposta, _ = cm.chamar(request, web.desfazer_nao, pk)
    return cm.resposta_json(resposta)


@api(['POST'])
def venda_nao_de_acordo(request, pk):
    """O CN: {acao: 'de_acordo' | 'discorda', motivo}."""
    resposta, avisos = cm.chamar(request, web.cn_de_acordo_nao, pk, post={
        'acao': request.data.get('acao') or '', 'motivo': request.data.get('motivo') or ''})
    return cm.resposta_mensagens(resposta, avisos)


@api(['POST'])
def venda_nao_manter(request, pk):
    """O gerente mantém o Não depois da discordância do CN: {resposta}."""
    resposta, avisos = cm.chamar(request, web.manter_nao, pk, post={'resposta': request.data.get('resposta') or ''})
    return cm.resposta_mensagens(resposta, avisos)


# ── Carrinho ──────────────────────────────────────────────────────────────────

@api()
def carrinho(request):
    user = request.user
    resposta, _ = cm.chamar(request, web.cart_draft_list, metodo='GET')
    conteudo = cm.json_de(resposta)
    if resposta.status_code != 200 or not conteudo.get('success'):
        return cm.resposta_json(resposta)
    itens = _com_rotulos(conteudo.get('items') or [])
    for item in itens:
        item['evidencia'] = (link(request, 'contestacao', f"d{item['exclusion_id']}")
                             if item.get('has_attachment') else None)
    resumo = conteudo.get('resumo') or {}
    resumo['paradas_detalhe'] = [{'situacao': k, 'rotulo': _rotulo(k), 'quantas': n}
                                 for k, n in sorted((resumo.get('paradas') or {}).items(), key=lambda kv: -kv[1])]
    estado = web._get_sync_window_state(user)
    return Response({
        'itens': itens, 'resumo': resumo,
        'removidos_por_ja_contestada': conteudo.get('removidos_por_ja_contestada', 0),
        'removidos_por_nao': conteudo.get('removidos_por_nao', 0),
        'balanco': _balanco(web._balanco_do_ciclo(user, estado)),
        'janela': cm.janela(estado),
        'pode_enviar': web._can_create_contestations(user),
        'lote_envio': web.LOTE_CARRINHO,
    })


def _ids(valor):
    saida = []
    for item in valor if isinstance(valor, (list, tuple)) else []:
        try:
            saida.append(int(item))
        except (TypeError, ValueError):
            continue
    return list(dict.fromkeys(saida))


@api(['POST'])
def carrinho_conferir(request):
    """A conferência antes do envio (``cart_check``): {ids} do carrinho, ou {loja: true} (o gerente)."""
    loja = bool(request.data.get('loja'))
    ids = _ids(request.data.get('ids'))
    if not loja and not ids:
        # Sem ids: o carrinho todo da pessoa (o que a web manda é o carrinho dela).
        ids = list(ContestationCartDraft.objects.filter(user=request.user).values_list('exclusion_id', flat=True))
    resposta, _ = cm.chamar(request, web.cart_check, corpo_json={'ids': ids, 'loja': loja})
    conteudo = cm.json_de(resposta)
    if resposta.status_code == 200 and conteudo.get('success'):
        _com_rotulos(conteudo.get('itens'))
    return cm.resposta_json(resposta, conteudo)


@api(['POST'])
def carrinho_enviar(request):
    """Um pedaço do envio: {ids} (até ``LOTE_CARRINHO``). Motivo e evidência vêm do rascunho do servidor."""
    ids = _ids(request.data.get('ids'))
    if not ids:
        return cm.erro('Nenhum item enviado.')
    if len(ids) > web.LOTE_CARRINHO:
        return cm.erro(f'Envie em pedaços de até {web.LOTE_CARRINHO} vendas.')
    resposta, _ = cm.chamar(request, web.bulk_create_contestation, corpo_json={'ids': ids})
    conteudo = cm.json_de(resposta)
    if resposta.status_code == 200 and conteudo.get('success'):
        for item in conteudo.get('ignoradas') or []:
            item['motivo_rotulo'] = _rotulo(item.get('motivo'))
    return cm.resposta_json(resposta, conteudo)


@api(['POST'])
def carrinho_remover(request):
    resposta, _ = cm.chamar(request, web.cart_draft_delete, post={'exclusion_id': request.data.get('id') or ''})
    return cm.resposta_json(resposta)


@api(['POST'])
def carrinho_limpar(request):
    resposta, _ = cm.chamar(request, web.cart_draft_clear)
    return cm.resposta_json(resposta)


# ── Minhas contestações e o detalhe ───────────────────────────────────────────

STATUS_MINHAS = [('', 'Todas'), ('pending', 'Pendentes'), ('accepted', 'Aprovadas'),
                 ('rejected_pending', 'Rejeitadas (aguardando de acordo)'), ('rejected', 'Rejeitadas'),
                 ('confirmed', 'Confirmadas'), ('denied', 'Negadas')]


@api()
def minhas(request):
    """``my_contestations`` (views.py:2277): o CN vê as dele; o resto, as das suas lojas."""
    user = request.user
    so_cn = not web._can_create_contestations(user)
    if so_cn and not equipe.e_cn(user):
        return cm.erro('Sem permissão.', status.HTTP_403_FORBIDDEN)
    qs = Contestation.objects.select_related('exclusion', 'requester', 'reviewed_by')
    rank = web.HIERARCHY_RANK.get(user.hierarchy, 0)
    if so_cn:
        qs = qs.filter(requester=user)
    elif rank >= web.HIERARCHY_RANK['SUPERADMIN'] or web._has_global_contestation_access(user):
        pass
    else:
        setores = list(user.sectors.values_list('name', flat=True))
        if user.sector:
            setores.append(user.sector.name)
        if setores:
            ids = [c.id for c in qs if web._match_sector_to_filial(setores, c.exclusion.filial)]
            qs = qs.filter(id__in=ids) if ids else qs.filter(requester=user)
        else:
            qs = qs.filter(requester=user)
    filtro = (request.query_params.get('status') or '').strip()
    if filtro == 'rejected_pending':
        qs = qs.filter(status='rejected', confirmed_by__isnull=True)
    elif filtro:
        qs = qs.filter(status=filtro)
    lista = list(qs.select_related('preenchido_por', 'enviado_por')[:100])
    web.marcar_de_acordo(lista, user)
    return Response({
        'resultados': [cm.contestacao(request, c, de_acordo_meu=c.de_acordo_meu) for c in lista],
        'so_cn': so_cn, 'status': filtro,
        'filtros': [{'valor': v, 'rotulo': r} for v, r in STATUS_MINHAS],
        'pode_gerenciar': web._can_manage_contestations(user),
    })


def pode_ver_contestacao(user, c):
    """A regra de ``contestation_detail`` (views.py:2905): o CN dono, quem preencheu, quem enviou,
    ADMIN+ ou quem contesta na loja da venda."""
    rank = web.HIERARCHY_RANK.get(user.hierarchy, 0)
    envolvidos = {c.requester_id, c.preenchido_por_id, c.enviado_por_id}
    if user.pk in envolvidos or rank >= web.HIERARCHY_RANK['ADMIN']:
        return True
    return bool(web._can_create_contestations(user) and web._apply_exclusion_scope_for_user(
        ExclusionRecord.objects.filter(pk=c.exclusion_id), user).exists())


@api()
def contestacao_detalhe(request, pk):
    user = request.user
    c = get_object_or_404(Contestation.objects.select_related(
        'exclusion', 'requester', 'reviewed_by', 'preenchido_por', 'enviado_por', 'confirmed_by',
        'sale_value_edited_by'), pk=pk)
    if not pode_ver_contestacao(user, c):
        return cm.erro('Sem permissão.', status.HTTP_403_FORBIDDEN)
    pode_gerenciar = web._can_manage_contestations(user)
    no_escopo_gestao = pode_gerenciar and web._apply_sector_visibility_filter(
        Contestation.objects.filter(pk=c.pk).select_related('exclusion'), user).exists()
    corpo = cm.contestacao(request, c, de_acordo_meu=web._pode_dar_de_acordo(c, user), completo=True)
    corpo.update({
        'historico': [cm.historico(h) for h in c.history.select_related('user').order_by('-created_at')[:50]],
        'sou_o_cn': user.pk == c.requester_id and not web._can_create_contestations(user),
        'acoes': {
            # Os botões da gestão (manage_contestations.html): pendente → aprovar/rejeitar;
            # confirmada aguardando pagamento → pagar; negada → passar para pagamento.
            'analisar': pode_gerenciar and c.status == 'pending',
            'pagar': pode_gerenciar and c.status == 'confirmed' and c.payment_status == 'pending_payment',
            'passar_para_pagamento': bool(no_escopo_gestao and c.status == 'denied'),
            'anexo_errado': pode_gerenciar,
            'editar_valor': bool(no_escopo_gestao),
            'na_fila_do_gestor': pode_gerenciar,
        },
        'caminho_web': f'/contestacao/{c.pk}/',
    })
    return Response(corpo)


@api(['POST'])
def contestacao_de_acordo(request, pk):
    """O gerente no parecer do gestor: {acao: 'confirmar' | 'negar', observacao}."""
    acao = request.data.get('acao')
    view = {'confirmar': web.confirm_contestation, 'negar': web.deny_contestation}.get(acao)
    if view is None:
        return cm.erro('Escolha "De acordo" ou "Negar".')
    resposta, avisos = cm.chamar(request, view, pk, post={'confirmation_notes': request.data.get('observacao') or ''})
    return cm.resposta_mensagens(resposta, avisos)


# ── Arquivos (evidência, parecer, rascunho) ───────────────────────────────────

@registrar('contestacao')
def _arquivo(user, ident):
    tipo, pk = ident[:1], int(ident[1:])
    if tipo in ('c', 'r'):
        c = Contestation.objects.select_related('exclusion').get(pk=pk)
        if not pode_ver_contestacao(user, c):
            raise PermissionDenied
        campo = c.attachment if tipo == 'c' else c.review_attachment
    elif tipo == 'd':
        # Só o rascunho da própria pessoa (o carrinho é de cada um: cart_draft_list filtra por user).
        if not web._can_access_contestation_module(user):
            raise PermissionDenied
        campo = ContestationCartDraft.objects.get(user=user, exclusion_id=pk).attachment
    else:
        raise PermissionDenied
    if not campo:
        raise PermissionDenied
    nome = campo.name.split('/')[-1]
    return campo, nome, mimetypes.guess_type(nome)[0] or 'application/octet-stream'


urlpatterns = [
    path('', resumo),
    path('vendas/', vendas),
    path('vendas/<int:pk>/', venda),
    path('vendas/<int:pk>/sim/', venda_sim),
    path('vendas/<int:pk>/nao/', venda_nao),
    path('vendas/<int:pk>/nao/desfazer/', venda_nao_desfazer),
    path('vendas/<int:pk>/nao/de-acordo/', venda_nao_de_acordo),
    path('vendas/<int:pk>/nao/manter/', venda_nao_manter),
    path('carrinho/', carrinho),
    path('carrinho/conferir/', carrinho_conferir),
    path('carrinho/enviar/', carrinho_enviar),
    path('carrinho/remover/', carrinho_remover),
    path('carrinho/limpar/', carrinho_limpar),
    path('minhas/', minhas),
    path('contestacoes/<int:pk>/', contestacao_detalhe),
    path('contestacoes/<int:pk>/de-acordo/', contestacao_de_acordo),
    path('gestao/', include('api_mobile.modulos.contestacao_gestao')),
]
