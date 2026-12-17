"""Módulo Fibras no app (/api/mobile/v1/m/fibras/), 01/12/2026.

Tudo do /fibras/ da web, com o MESMO acesso: só SUPERADMIN + AcessoFibras por função
(fibras/permissoes.py: ``pode``/``chaves_de``), e as vendas no recorte da pessoa
(``fibras_visiveis``: só as dela → loja → rede).

- **Lista** (``lista/``): a tela principal da web (fibras/views.py `lista`) — mesmo período padrão
  (``_periodo_ou_mes``), mesmos filtros (``quadro.ler_filtros``/``aplicar_filtros``), mesmas categorias
  (``quadro.colunas``: um status por coluna + "Não localizado"), mesmo "Por quê" (``quadro.explicar``),
  a faixa da validação Base × Esteira (``_validacao_do_quadro``) e o filtro por cartão da faixa, que na web
  é feito no navegador (templates/fibras/lista.html:416 ``passaValidacao``), e a busca livre nos mesmos
  campos do ``data-busca`` da linha (lista.html:331).
- **Venda** (``<id>/``): a ficha (views.py `detail`), com histórico, tratativas e o "Por quê".
- **Edição à mão**: status + retorno (``change_status_view``), agendamento (``change_agendamento_ajax``)
  e "voltar a seguir a Esteira" (``seguir_esteira_view``) — as próprias views da web são chamadas, com as
  travas contra a Esteira e o sync que elas gravam (status_manual/agendamento_manual).
- **Tratativa e chat** (``<id>/incidente/``, ``<id>/chat/``): ``abrir_incidente``/``chat_post`` da web; a
  leitura do chat segue ``chat_view`` (SupportChat vinculado ou o chat legado).
- **Relatório** (``relatorio/``): ``views.contexto_relatorio`` — a mesma conta da tela.
- **Ordens inconsistentes** (``inconsistencias/``) e **exportações** (Excel e CSV de canceladas, por link
  assinado de 5 min que roda a própria view de exportação com o dono do link).
- Validação (Cruzar, Sincronizar, Importar Esteira, ORDEM à mão…) em ``fibras_validacao.py``;
  acessos (só SUPERADMIN) em ``fibras_acessos.py``.
"""
import io
import re
import unicodedata
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode

from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.test import RequestFactory
from django.urls import include, path
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from fibras.permissoes import chaves_de, fibras_visiveis, is_superadmin, pode

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .impulso_portal import chamar_view, json_da_view, primeiro_erro, sucesso


def pode_entrar(user):
    """A porta da web: ``@exige('modulo.ver')`` da lista (fibras/views.py `lista`) e o ``fibras_liberado`` do
    menu (fibras/context_processors.py:12) — SUPERADMIN ou AcessoFibras ativo com "Ver módulo"."""
    return pode(user, 'modulo.ver')


MODULO = {'rotulo': 'Fibras', 'descricao': 'Vendas de fibra, Esteira Vivo e validação',
          'icone': 'git-network-outline', 'cor': '#7C3AED', 'pode_entrar': pode_entrar}

POR_PAGINA = 30


def api(*metodos):
    """Endpoint do módulo: token do app + a porta de Fibras (conferida a cada chamada)."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes([permissao('fibras')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos or ('GET',)))(funcao)
    return decorar


def erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


SEM_PERMISSAO = 'Esta parte de Fibras não está liberada para o seu usuário.'  # fibras/permissoes.py `exige`


def exige(request, *chaves):
    """None se a pessoa tem alguma das chaves; senão o 403 com o aviso da web (permissoes.exige)."""
    if any(pode(request.user, c) for c in chaves):
        return None
    return erro(SEM_PERMISSAO, status.HTTP_403_FORBIDDEN)


def pode_json(user):
    """As funções liberadas (permissoes.pode_no_template), com nomes de campo do app."""
    c = chaves_de(user)
    return {
        'ver': 'modulo.ver' in c, 'loja': 'loja.ver' in c, 'rede': 'rede.ver' in c,
        'status': 'status.alterar' in c, 'importar': 'planilha.importar' in c, 'validacao': 'validacao.usar' in c,
        'exportar': 'exportar' in c, 'tratativa': 'tratativa.abrir' in c, 'acessos': is_superadmin(user),
    }


def _num(v):
    return float(v or 0)


def _data(d):
    return d.isoformat() if d else None


def _nome(user):
    if not user:
        return None
    return (user.get_full_name() or user.get_username()).strip() or None


def _normalizar(texto):
    """Sem acento e em minúsculas — o FB.normalizar da busca da lista (templates/fibras/_fb_comum.html)."""
    t = unicodedata.normalize('NFD', str(texto or ''))
    return ''.join(c for c in t if unicodedata.category(c) != 'Mn').lower()


def _end_div(f):
    # lista.html:327 — data-end="div" para Divergente/Parcialmente divergente
    return f.conferencia_endereco in ('Divergente', 'Parcialmente divergente')


def venda_resumo(f):
    """Uma linha da lista (as colunas da tabela de templates/fibras/lista.html)."""
    from fibras import quadro
    from fibras.models import Fibra

    return {
        'id': f.pk,
        'venda': f.numero_da_venda,
        'ordem': f.ordem_vinculada or '',
        'protocolo': f.numero_protocolo or '',
        'assertividade': f.assertividade or '',
        'endereco_divergente': _end_div(f),
        'detalhe_endereco': f.detalhe_endereco or '',
        'b2b': bool(getattr(f, 'e_b2b', False)),
        'cliente': f.cliente or '',
        'endereco': f.endereco or '',
        'cpf': f.cpf_digitos,
        'acesso': f.numero_acesso or '',
        'plano': f.plano or '',
        'valor': _num(f.valor),
        'vendedor': f.vendedor or '',
        'pdv': f.pdv or '',
        'data': _data(f.data_da_venda),
        'agendamento': _data(f.data_agendamento),
        'agendamento_manual': bool(f.agendamento_manual),
        'status': f.status,
        'status_rotulo': f.get_status_display(),
        'status_manual': bool(f.status_manual),
        'status_esteira_bruto': f.status_planilha_raw or '',
        'categoria': getattr(f, 'coluna', f.status),
        'nao_localizado': getattr(f, 'coluna', '') == quadro.NAO_LOCALIZADO,
        'pendente_antigo': f.status == Fibra.STATUS_PENDENTE,
        'porque': getattr(f, 'porque', ''),
        'porque_detalhes': list(getattr(f, 'porque_detalhes', []) or []),
        'retorno': f.retorno_myrella or '',
        'nova_resposta': bool(getattr(f, 'nova_resposta', False)),
    }


def _casa_busca(linha, termos):
    return all(t in linha or (dig and dig in linha) for t, dig in termos)


def _busca_da_linha(f):
    """Os campos do data-busca da linha (templates/fibras/lista.html:331)."""
    partes = [f.numero_da_venda, f.cliente, f.cpf, f.cpf_digitos, f.numero_acesso, f.plano, f.vendedor, f.pdv,
              f.numero_protocolo, f.ordem_vinculada, f.retorno_myrella, f.endereco]
    if getattr(f, 'e_b2b', False):
        partes.append('B2B')
    return _normalizar(' '.join(str(p or '') for p in partes))


def _passa_validacao(f, filtro):
    """O clique num cartão da faixa (lista.html:416 `passaValidacao`): tipo|valor."""
    if not filtro or '|' not in filtro:
        return True
    tipo, valor = filtro.split('|', 1)
    campo = {'assert': f.assertividade or '', 'cruz': _cruz_da_linha(f),
             'end': 'div' if _end_div(f) else ''}.get(tipo)
    return (campo or '') == valor


def _cruz_da_linha(f):
    """O data-cruz da linha (lista.html, 10/12/2026): "Não localizada" decidida à mão (status ou ORDEM) fica
    de fora do cartão "Não localizadas" da faixa (fibras/views.py ``_validacao_do_quadro``)."""
    cruz = f.status_cruzamento or ''
    if cruz == 'Não localizada' and (f.status_manual or f.ordem_manual):
        return 'Não localizada (resolvida à mão)'
    return cruz


def status_escolha():
    from fibras.models import Fibra
    return [{'valor': k, 'rotulo': r} for k, r in Fibra.STATUS_ESCOLHA]


def _periodo_json(web, de, ate):
    from fibras import views as fv
    ctx = fv._ctx_periodo(web, de, ate)
    return {'de': _data(de), 'ate': _data(ate), 'rotulo': ctx['periodo_rotulo'] or 'Todo o período'}


# ── Lista ────────────────────────────────────────────────────────────────────

@api('GET')
def lista(request):
    """GET ?de=&ate=&periodo=todos&pdv=&vendedor=&venda=&ordem=&b2b=1&status=<categoria>&val=<tipo|valor>&busca=&pagina=

    Mesma conta da fibras/views.py `lista` (linhas 179-240): recorte → filtros → período → colunas.
    """
    from fibras import quadro
    from fibras import views as fv
    from fibras.models import Fibra, PlanilhaOrdemInconsistente

    web = request._request
    user = request.user
    filtros = quadro.ler_filtros(web)
    de, ate = fv._periodo_ou_mes(web)
    qs = fv._filtrar_periodo(quadro.aplicar_filtros(fibras_visiveis(user), filtros), de, ate)
    colunas = quadro.colunas(quadro.carregar(qs, user), Fibra.STATUS_CHOICES)

    val = (request.query_params.get('val') or '').strip()
    # CPF colado com pontos (090.260.267-57) acha o CPF só com os números, e vice-versa (lista.html, 08/12/2026).
    termos = [(t, re.sub(r'\D', '', t) if re.fullmatch(r'[\d./-]+', t) and re.search(r'[./-]', t) else '')
              for t in _normalizar(request.query_params.get('busca') or '').split() if t]
    situacao = filtros['status']
    if situacao and situacao not in {c['key'] for c in colunas}:
        situacao = ''

    # Os contadores por categoria seguem a busca e o cartão da faixa, como na web (lista.html:423-445).
    situacoes, linhas = [], []
    for c in colunas:
        itens = [f for f in c['items'] if _passa_validacao(f, val)
                 and (not termos or _casa_busca(_busca_da_linha(f), termos))]
        situacoes.append({'chave': c['key'], 'rotulo': c['label'], 'n': len(itens),
                          'total': _num(sum((f.valor or Decimal('0') for f in itens), Decimal('0')))})
        if not situacao or c['key'] == situacao:
            linhas += itens
    linhas.sort(key=quadro._ordem_quadro)

    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(linhas, POR_PAGINA)
    if numero > max(paginador.num_pages, 1):
        pagina_itens, tem_mais = [], False
    else:
        pg = paginador.page(numero)
        pagina_itens, tem_mais = list(pg.object_list), pg.has_next()

    resposta = {
        'pagina': numero,
        'total': paginador.count,
        'tem_mais': tem_mais,
        'resultados': [venda_resumo(f) for f in pagina_itens],
    }
    if numero == 1:
        is_ilha = pode(user, 'validacao.usar')
        val_ctx = quadro.em_cache('validacao', lambda: fv._validacao_do_quadro(qs, de, ate, is_ilha),
                                  qs=qs, extra=f'ilha={is_ilha}')
        hoje = timezone.localdate()
        # O botão "Cruzar" usa o período da tela (views.py:220-223).
        cruzar_ini = de or (ate or hoje).replace(day=1)
        cruzar_fim = ate or (hoje if cruzar_ini <= hoje <= fv._fim_do_mes(cruzar_ini) else fv._fim_do_mes(cruzar_ini))
        imp, cruz = val_ctx.get('importacao'), val_ctx.get('cruzamento')
        resposta.update({
            'pode': pode_json(user),
            'periodo': _periodo_json(web, de, ate),
            'filtros': {'pdv': filtros['pdv'], 'vendedor': filtros['vendedor'], 'venda': filtros['venda'],
                        'ordem': filtros['ordem'], 'b2b': filtros['b2b'], 'status': situacao, 'val': val},
            'situacoes': situacoes,
            'total_valor': _num(sum((f.valor or Decimal('0') for f in linhas), Decimal('0'))),
            'status_escolha': status_escolha(),
            'validacao': {
                'cartoes': [{'chave': c['chave'], 'rotulo': c['rotulo'], 'detalhe': c['detalhe'], 'n': c['n'],
                             'filtro': f"{c['tipo']}|{c['valor']}"} for c in val_ctx['cards']],
                'nao_lancada': val_ctx.get('nao_lancada'),
                'importacao': ({'nome': imp.nome_arquivo, 'em': dados.iso(imp.importado_em),
                                'por': _nome(imp.importado_por)} if imp else None),
                'cruzamento': ({'em': dados.iso(cruz.executado_em), 'por': _nome(cruz.executado_por),
                                'origem': cruz.get_origem_display()} if cruz else None),
            },
            'cruzar': {'ini': _data(cruzar_ini), 'fim': _data(cruzar_fim)},
            'fim_esteira': _data(fv._fim_da_esteira()),
            'inconsistencias': quadro.em_cache(
                'inconsistencias_n', lambda: PlanilhaOrdemInconsistente.objects.count()),
        })
    return Response(resposta)


@api('GET')
def inconsistencias(request):
    """As ordens inconsistentes da lista (views.py:214-215: as 200 mais recentes)."""
    from fibras import quadro
    from fibras.models import PlanilhaOrdemInconsistente

    itens = quadro.em_cache(
        'inconsistencias', lambda: list(PlanilhaOrdemInconsistente.objects.order_by('-last_seen_at')[:200]))
    return Response({'resultados': [{
        'id': i.pk, 'ordem': i.ordem, 'status': i.status_raw, 'vezes': i.occurrences,
        'primeira': dados.iso(i.first_seen_at), 'ultima': dados.iso(i.last_seen_at),
    } for i in itens]})


# ── Venda ────────────────────────────────────────────────────────────────────

def _venda_visivel(request, pk):
    return get_object_or_404(fibras_visiveis(request.user).select_related(
        'status_manual_por', 'agendamento_manual_por'), pk=pk)


def _porque(f):
    """A mesma frase da lista: coluna (Não localizado ou status), B2B e quadro.explicar."""
    from fibras import quadro
    from fibras.models import Fibra

    ultimo = quadro.ultimo_import()
    f.coluna = quadro.NAO_LOCALIZADO if quadro.e_nao_localizado(f, ultimo) else f.status
    f.e_b2b = quadro.e_b2b(f)
    f.porque, f.porque_detalhes = quadro.explicar(f, ultimo, dict(Fibra.STATUS_CHOICES))
    return f


def detalhe_json(request, f):
    """A ficha (views.py `detail` + templates/fibras/detail.html)."""
    from fibras.models import Fibra

    _porque(f)
    user = request.user
    esteira = f.esteira_atual() if f.agendamento_manual else None
    rotulos = dict(Fibra.STATUS_CHOICES)
    incidentes = list(f.incidentes.select_related('aberto_por', 'respondido_por').all())
    historico = list(f.status_history.select_related('alterado_por')[:50])
    status_esteira = f.status_esteira
    saida = venda_resumo(f)
    saida.update({
        'cpf_formatado': f.cpf or '',
        'pilar': f.pilar or '',
        'servico_tecnico': f.servico_tecnico or '',
        'adabas': f.adabas or '',
        'ordem_planilha': f.ordem_planilha,
        'sla_agenda': f.sla_agenda or '',
        'motivo_esteira': f.motivo_planilha or '',
        'etapa_instalacao': f.etapa_instalacao or '',
        'status_esteira': status_esteira,
        'status_esteira_rotulo': rotulos.get(status_esteira, '') if status_esteira else '',
        'status_manual_por': _nome(f.status_manual_por),
        'status_manual_em': dados.iso(f.status_manual_em),
        'agendamento_manual_por': _nome(f.agendamento_manual_por),
        'agendamento_manual_em': dados.iso(f.agendamento_manual_em),
        'agendamento_esteira': _data(esteira.data_agenda) if esteira else None,
        'tem_esteira': esteira is not None,
        'ordem_manual': f.ordem_manual or '',
        'cruzamento': {
            'status': f.status_cruzamento or '', 'metodo': f.metodo_cruzamento or '',
            'motivo': f.motivo_cruzamento or '', 'observacao': f.observacao_cruzamento or '',
            'comentario': f.comentario_cruzamento or '', 'endereco': f.conferencia_endereco or '',
        },
        'primeira_sincronizacao': dados.iso(f.first_seen_at),
        'ultima_sincronizacao': dados.iso(f.last_synced_at),
        'ultima_esteira': dados.iso(f.last_planilha_at),
        'incidentes': [{
            'id': i.pk, 'observacao': i.observacao, 'status': i.status, 'status_rotulo': i.get_status_display(),
            'resposta': i.resposta or '', 'aberto_por': _nome(i.aberto_por), 'aberto_em': dados.iso(i.aberto_em),
            'respondido_por': _nome(i.respondido_por), 'atualizado_em': dados.iso(i.atualizado_em),
            'suporte': bool(i.support_chat_id),
        } for i in incidentes],
        'historico': [{
            'id': h.pk, 'de': h.status_anterior, 'de_rotulo': rotulos.get(h.status_anterior, h.status_anterior),
            'para': h.status_novo, 'para_rotulo': rotulos.get(h.status_novo, h.status_novo), 'retorno': h.retorno or '',
            'por': _nome(h.alterado_por), 'em': dados.iso(h.alterado_em),
        } for h in historico],
        'status_escolha': status_escolha(),
        'pode': pode_json(user),
    })
    return saida


@api('GET')
def venda(request, pk):
    return Response(detalhe_json(request, _venda_visivel(request, pk)))


def _responder_com_venda(request, pk, mensagem):
    f = _venda_visivel(request, pk)
    return Response({'ok': True, 'mensagem': mensagem, 'venda': detalhe_json(request, f)})


@api('POST')
def mudar_status(request, pk):
    """POST {status, retorno?} — fibras/views.py `change_status_view` (vira status "à mão").

    Sem ``retorno`` o retorno da Ilha fica como está (como o seletor da lista); com ele (até vazio), grava.
    """
    from fibras import views as fv

    negado = exige(request, 'status.alterar')
    if negado:
        return negado
    _venda_visivel(request, pk)
    post = {'status': str(request.data.get('status') or '')}
    if 'retorno' in request.data:
        post['retorno'] = str(request.data.get('retorno') or '')
    resposta, avisos = chamar_view(request, fv.change_status_view, pk, post=post)
    falha = primeiro_erro(avisos)
    if falha or resposta.status_code not in (200, 302):
        return erro(falha or 'Não deu para mudar o status agora.')
    return _responder_com_venda(request, pk, sucesso(avisos, 'Status atualizado.'))


@api('POST')
def mudar_agendamento(request, pk):
    """POST {data: AAAA-MM-DD | ''} — fibras/views.py `change_agendamento_ajax` (vazio limpa; vira "à mão")."""
    from fibras import views as fv

    negado = exige(request, 'status.alterar')
    if negado:
        return negado
    _venda_visivel(request, pk)
    resposta, _ = chamar_view(request, fv.change_agendamento_ajax, pk,
                              post={'data_agendamento': str(request.data.get('data') or '')}, xhr=True)
    falha, conteudo = json_da_view(resposta)
    if falha:
        return erro(falha)
    fmt = conteudo.get('data_agendamento_fmt') or ''
    return _responder_com_venda(request, pk, f'Agendamento {fmt}.' if fmt else 'Agendamento removido.')


@api('POST')
def seguir_esteira(request, pk):
    """POST {campo: status|agendamento|''} — fibras/views.py `seguir_esteira_view` (desliga o "à mão")."""
    from fibras import views as fv

    negado = exige(request, 'status.alterar')
    if negado:
        return negado
    _venda_visivel(request, pk)
    resposta, avisos = chamar_view(request, fv.seguir_esteira_view, pk,
                                   post={'campo': str(request.data.get('campo') or '')})
    falha = primeiro_erro(avisos)
    if falha or resposta.status_code not in (200, 302):
        return erro(falha or 'Não deu para voltar a seguir a Esteira agora.')
    return _responder_com_venda(request, pk, sucesso(avisos, 'A venda voltou a seguir a Esteira.'))


@api('POST')
def abrir_incidente(request, pk):
    """POST {observacao} — fibras/views.py `abrir_incidente` (tratativa para a Ilha + SUPORTE FIXA)."""
    from fibras import views as fv

    negado = exige(request, 'tratativa.abrir')
    if negado:
        return negado
    _venda_visivel(request, pk)
    resposta, avisos = chamar_view(request, fv.abrir_incidente, pk,
                                   post={'observacao': str(request.data.get('observacao') or '')})
    falha = primeiro_erro(avisos)
    if falha or resposta.status_code not in (200, 302):
        return erro(falha or 'Não deu para abrir a tratativa agora.')
    return _responder_com_venda(request, pk, sucesso(avisos, 'Tratativa aberta para a Ilha.'))


def _chat_json(request, f):
    """A leitura do chat_view (views.py:443-475): SupportChat vinculado ou o chat legado (FibraChat)."""
    from fibras.models import FibraChat

    uid = request.user.pk
    incidente = f.incidentes.filter(support_chat__isnull=False).order_by('-aberto_em').first()
    if incidente and incidente.support_chat_id:
        chat = incidente.support_chat
        msgs = chat.messages.select_related('user').all()
        if incidente.aberto_por_id == uid:
            incidente.last_opener_view_at = timezone.now()
            incidente.save(update_fields=['last_opener_view_at'])
        return {'suporte': True, 'protocolo': getattr(chat, 'protocol', '') or '', 'mensagens': [{
            'id': m.pk, 'autor': _nome(m.user), 'minha': m.user_id == uid, 'texto': m.message,
            'em': dados.iso(m.created_at)} for m in msgs]}
    chat, _ = FibraChat.objects.get_or_create(fibra=f)
    msgs = list(chat.mensagens.select_related('autor').all())
    chat.mensagens.filter(lida_em__isnull=True).exclude(autor=request.user).update(lida_em=timezone.now())
    return {'suporte': False, 'protocolo': '', 'mensagens': [{
        'id': m.pk, 'autor': _nome(m.autor), 'minha': m.autor_id == uid, 'texto': m.texto,
        'em': dados.iso(m.criado_em)} for m in msgs]}


@api('GET', 'POST')
def chat(request, pk):
    """GET: as mensagens. POST {texto}: fibras/views.py `chat_post` e devolve a conversa."""
    from fibras import views as fv

    negado = exige(request, 'tratativa.abrir')
    if negado:
        return negado
    f = _venda_visivel(request, pk)
    if request.method == 'POST':
        texto = str(request.data.get('texto') or '').strip()
        if not texto:
            return erro('Escreva a mensagem.')
        chamar_view(request, fv.chat_post, pk, post={'texto': texto})
    return Response({'venda': f.numero_da_venda, 'cliente': f.cliente or '', **_chat_json(request, f)})


# ── Relatório ────────────────────────────────────────────────────────────────

@api('GET')
def relatorio(request):
    """GET ?de=&ate= — fibras/views.py `contexto_relatorio` (a mesma conta da tela, sem período = tudo)."""
    from fibras import views as fv

    web = request._request
    de, ate = fv._periodo(web)
    ctx = fv.contexto_relatorio(fv._filtrar_periodo(fibras_visiveis(request.user), de, ate))
    return Response({
        'periodo': _periodo_json(web, de, ate),
        'total': ctx['total'], 'receita_total': _num(ctx['receita_total']),
        'blocos': [{'chave': b['key'], 'rotulo': b['label'], 'n': b['qtd'], 'receita': _num(b['receita']),
                    'percentual': b['percent']} for b in ctx['blocos']],
        'cancelados': {'n': ctx['qtd_cancel'], 'receita': _num(ctx['receita_cancel']), 'percentual': ctx['percent_cancel']},
        'instalados': {'n': ctx['qtd_install'], 'receita': _num(ctx['receita_install']),
                       'percentual': ctx['percent_install']},
        'nao_localizados': {'n': ctx['qtd_nao_loc'], 'receita': _num(ctx['receita_nao_loc']),
                            'percentual': ctx['percent_nao_loc'],
                            'itens': [{'venda': x['numero_da_venda'], 'pdv': x['pdv'], 'vendedor': x['vendedor']}
                                      for x in ctx['nao_loc_detalhes'][:200]]},
        'motivos': [{'motivo': m['retorno_myrella'], 'n': m['n']} for m in ctx['motivos']],
        'top_vendedores': [{'vendedor': v['vendedor'], 'n': v['qtd'], 'receita': _num(v['receita'])}
                           for v in ctx['top_vendedores']],
    })


# ── Exportações (link assinado de 5 min) ─────────────────────────────────────

EXPORTACOES = {
    # tipo: (view, permissão da web)
    'excel': ('export_excel', 'exportar'),
    'canceladas': ('export_canceladas_csv', 'exportar'),
    'todas': ('export_todas', 'exportar'),
    'validacao': ('validacao_baixar', 'validacao.usar'),
}


@registrar('fibras_planilha')
def _planilha(user, obj_id):
    """Roda a própria view de exportação da web com o dono do link (permissão conferida de novo nela)."""
    from fibras import views as fv

    params = dict(parse_qsl(obj_id or ''))
    tipo = params.pop('tipo', '')
    if tipo not in EXPORTACOES:
        raise Http404
    nome_view, chave = EXPORTACOES[tipo]
    if not pode(user, chave):
        raise PermissionError
    web = RequestFactory().get('/fibras/', params, HTTP_ACCEPT='application/json')
    web.user = user
    resposta = getattr(fv, nome_view)(web)
    if resposta.status_code != 200:
        raise PermissionError
    disp = resposta.get('Content-Disposition', '')
    nome = 'fibras.xlsx'
    if "filename*=UTF-8''" in disp:
        from urllib.parse import unquote
        nome = unquote(disp.split("filename*=UTF-8''", 1)[1])
    elif 'filename="' in disp:
        nome = disp.split('filename="', 1)[1].rstrip('"')
    return io.BytesIO(resposta.content), nome, resposta.get('Content-Type', '').split(';')[0] or None


@api('GET')
def exportar(request):
    """GET ?tipo=excel|canceladas|todas|validacao&de=&ate=&status=&o= — link (5 min) do arquivo da web.

    excel: views.export_excel (``status`` opcional); canceladas: views.export_canceladas_csv;
    todas: views.export_todas (todas as vendas, todo o período, sem filtro);
    validacao: views.validacao_baixar (``o`` = resultado|go|an|lj).
    """
    tipo = str(request.query_params.get('tipo') or '')
    if tipo not in EXPORTACOES:
        return erro('Exportação desconhecida.')
    negado = exige(request, EXPORTACOES[tipo][1])
    if negado:
        return negado
    params = {'tipo': tipo}
    for chave in ('de', 'ate', 'status', 'o'):
        valor = str(request.query_params.get(chave) or '').strip()
        if valor:
            params[chave] = valor[:20]
    agora = timezone.localtime()
    nomes = {'excel': f'fibras_{agora:%Y%m%d_%H%M}.xlsx', 'canceladas': f'fibras_canceladas_{agora:%Y%m%d_%H%M}.csv',
             'validacao': f'validacao_fibras_{agora:%Y%m%d_%H%M}.xlsx'}
    return Response({'url': link(request, 'fibras_planilha', urlencode(params)), 'nome': nomes[tipo]})


urlpatterns = [
    path('lista/', lista, name='fibras_lista'),
    path('inconsistencias/', inconsistencias, name='fibras_inconsistencias'),
    path('relatorio/', relatorio, name='fibras_relatorio'),
    path('exportar/', exportar, name='fibras_exportar'),
    path('<int:pk>/', venda, name='fibras_venda'),
    path('<int:pk>/status/', mudar_status, name='fibras_status'),
    path('<int:pk>/agendamento/', mudar_agendamento, name='fibras_agendamento'),
    path('<int:pk>/seguir-esteira/', seguir_esteira, name='fibras_seguir_esteira'),
    path('<int:pk>/incidente/', abrir_incidente, name='fibras_incidente'),
    path('<int:pk>/chat/', chat, name='fibras_chat'),
    path('', include('api_mobile.modulos.fibras_validacao')),
    path('', include('api_mobile.modulos.fibras_acessos')),
]
