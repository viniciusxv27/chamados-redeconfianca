"""Gestão de metas no app — a parte de gestão do /gestao-metas/: abrir competência, importações,
lojas e acessos (antes só no portal).

Tudo passa pelas views do próprio portal (``gestao_metas/views.py``), chamadas com a pessoa do token:

- ``abrir`` (``views.abrir``): ``@exige(editar=True)`` — só Editor/SUPERADMIN abre o mês.
- ``importar`` (``views.importar``): sobe as bases (vários arquivos), busca no banco de vendas, o arquivo de
  metas da Vivo ou a planilha antiga; a view cria a prévia (``importacao.previa_*``) e devolve o redirect
  para a conferência — daqui sai o id da prévia.
- ``importacao_ver`` (``views.importacao_ver``): aplicar ("Conferi — gravar") ou descartar; a conferência
  mostra o mesmo que a tela do portal (``views.contexto_da_previa``).
- ``lojas`` (``views.lojas``): editar uma loja (os mesmos campos ``l<id>_*`` do formulário) e incluir loja.
- ``acessos`` (``views.acessos``): ``@exige(superadmin=True)`` — liberar pessoa/grupo, trocar papel, remover.

As listas (GET) repetem o que as views montam para o template, citando a linha de onde vem.
"""
from urllib.parse import urlparse

from django.contrib import messages
from django.http import Http404, QueryDict
from django.urls import Resolver404, path, resolve
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from ..autenticacao import TokenMobileAuthentication
from ..dados import iso
from . import permissao


def _api(metodos=('GET',), multipart=False):
    def decorar(funcao):
        parsers = [JSONParser, FormParser] + ([MultiPartParser] if multipart else [])
        funcao = parser_classes(parsers)(funcao)
        funcao = permission_classes([permissao('gestao_metas')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def _web():
    from gestao_metas import views
    return views


def _nome(user):
    if not user:
        return None
    return (getattr(user, 'full_name', '') or user.get_full_name() or user.get_username()).strip() or None


# ── Ponte com as views de formulário do portal ───────────────────────────────

def _chamar_form(request, view, *args, post=None, arquivos=None):
    """Roda uma view de formulário do portal (POST → mensagem → redirect) com a pessoa do token.

    Devolve (resposta, [(nível, texto)]). Listas viram ``getlist`` (meses do banco, trilhas…) e os arquivos
    entram em ``request.FILES`` como no formulário da web. As mensagens são lidas aqui (não ficam na sessão).
    """
    dj = request._request
    dj.user = request.user
    dj.method = 'POST'
    corpo = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if isinstance(valor, (list, tuple)):
            corpo.setlist(chave, ['' if v is None else str(v) for v in valor])
        else:
            corpo[chave] = '' if valor is None else str(valor)
    dj.POST = corpo
    dj._files = arquivos if arquivos is not None else MultiValueDict()
    resposta = view(dj, *args)
    return resposta, [(m.level_tag, str(m)) for m in messages.get_messages(dj)]


def _destino(resposta):
    """(nome da rota, kwargs) do redirect da view, ou (None, {})."""
    url = getattr(resposta, 'url', None)
    if not url or getattr(resposta, 'status_code', 0) not in (301, 302, 303):
        return None, {}
    try:
        achou = resolve(urlparse(url).path)
    except Resolver404:
        return None, {}
    return achou.url_name, achou.kwargs


def _resultado(resposta, avisos, padrao_ok, **extra):
    """Mensagens da view → resposta da API (erro = 400 com o texto do portal)."""
    import json
    if getattr(resposta, 'status_code', 200) >= 400:
        try:
            conteudo = json.loads(resposta.content or b'{}')
        except ValueError:
            conteudo = {}
        return _erro(conteudo.get('erro') or 'Não foi possível concluir.', resposta.status_code)
    erro = next((t for n, t in avisos if n == 'error'), None)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': next((t for n, t in avisos if n in ('success', 'info')), padrao_ok),
                     **extra})


def _dados(request):
    return request.data if hasattr(request.data, 'get') else {}


# ── Abrir competência ────────────────────────────────────────────────────────

@_api(('POST',))
def abrir(request):
    """Abre o mês da meta (``views.abrir``): a janela anda sozinha e CNs/decisão vêm do mês anterior."""
    mes = (_dados(request).get('mes') or '').strip()
    resposta, avisos = _chamar_form(request, _web().abrir, post={'mes': mes})
    rota, kwargs = _destino(resposta)
    if rota == 'competencia':
        return _resultado(resposta, avisos, 'Competência já existia: abrindo.', codigo=kwargs.get('codigo'))
    return _resultado(resposta, avisos or [('error', 'Não foi possível abrir a competência.')], '')


# ── Importações ──────────────────────────────────────────────────────────────

def _importacao_resumo(imp):
    from gestao_metas.servicos import rotulo_mes
    return {
        'id': imp.pk, 'tipo': imp.tipo, 'tipo_nome': imp.get_tipo_display(), 'status': imp.status,
        'status_nome': imp.get_status_display(), 'arquivo': imp.arquivo_nome or None, 'resumo': imp.resumo or None,
        'competencia': imp.competencia.codigo if imp.competencia_id else None,
        'competencia_rotulo': rotulo_mes(imp.competencia.mes, True) if imp.competencia_id else None,
        'substituir': imp.substituir, 'criado_em': iso(imp.criado_em), 'aplicado_em': iso(imp.aplicado_em),
        'criado_por': _nome(imp.criado_por),
    }


@_api(('GET', 'POST'), multipart=True)
def importar(request):
    """GET: o que a tela "Importar dados" mostra (``views.importar``, ramo GET). POST: lê o arquivo / busca no
    banco e devolve a prévia criada pela própria view (o redirect dela aponta a conferência)."""
    from gestao_metas import servicos
    from gestao_metas.models import Competencia, ImportacaoMetas, Realizado
    from gestao_metas.permissoes import pode_editar

    if request.method == 'POST':
        d = request.data
        post = {'tipo': d.get('tipo') or '', 'substituir': '1' if str(d.get('substituir') or '') in ('1', 'true', 'True') else '',
                'competencia_id': d.get('competencia_id') or '', 'competencia_planilha': d.get('competencia_planilha') or ''}
        meses = d.getlist('meses') if hasattr(d, 'getlist') else (d.get('meses') or [])
        if isinstance(meses, str):
            meses = [m for m in meses.split(',') if m]
        post['meses'] = list(meses)
        arquivos = MultiValueDict()
        for chave in ('arquivos', 'arquivo'):
            lista = request.FILES.getlist(chave)
            if lista:
                arquivos.setlist(chave, lista)
        resposta, avisos = _chamar_form(request, _web().importar, post=post, arquivos=arquivos)
        rota, kwargs = _destino(resposta)
        if rota == 'importacao' and kwargs.get('pk'):
            imp = ImportacaoMetas.objects.filter(pk=kwargs['pk']).first()
            return Response({'ok': True, 'id': kwargs['pk'], 'importacao': _importacao_resumo(imp) if imp else None})
        return _resultado(resposta, avisos or [('error', 'Não foi possível ler o arquivo.')], '')

    # GET — gestao_metas/views.py importar(), depois do POST: competência escolhida, meses do banco e os outros.
    competencias = list(Competencia.objects.order_by('-mes'))
    escolhida = request.query_params.get('competencia') or ''
    comp = None
    if escolhida:
        try:
            comp = next((c for c in competencias if c.mes == servicos.mes_do_codigo(escolhida)), None)
        except (ValueError, TypeError):
            comp = None
    comp = comp or (competencias[0] if competencias else None)
    meses_banco = []
    if comp:
        alvo = [servicos.somar_meses(comp.mes, -i) for i in (1, 2, 3, 4)] + [servicos.somar_meses(comp.mes, -12)]
        com_dado = set(Realizado.objects.filter(mes__in=alvo).values_list('mes', flat=True))
        meses_banco = [{'codigo': m.strftime('%Y-%m'), 'rotulo': servicos.rotulo_mes(m), 'tem': m in com_dado}
                       for m in sorted(alvo)]
    hoje = timezone.localdate()
    from datetime import date
    outros = [servicos.somar_meses(date(hoje.year, hoje.month, 1), -i) for i in range(0, 20)]
    return Response({
        'pode_editar': pode_editar(request.user),
        'competencias': [{'id': c.pk, 'codigo': c.codigo, 'rotulo': servicos.rotulo_mes(c.mes, True),
                          'fechada': c.fechada} for c in competencias],
        'competencia': comp.codigo if comp else None,
        'competencia_id': comp.pk if comp else None,
        'meses_banco': meses_banco,
        'outros_meses': [{'codigo': m.strftime('%Y-%m'), 'rotulo': servicos.rotulo_mes(m)} for m in outros],
        'importacoes': [_importacao_resumo(i) for i in
                        ImportacaoMetas.objects.select_related('competencia', 'criado_por')[:30]],
    })


def _num(v):
    try:
        return None if v is None else round(float(v), 4)
    except (TypeError, ValueError):
        return None


@_api(('GET', 'POST'))
def importacao(request, pk):
    """A conferência da prévia (``views.importacao_ver``). POST {acao: aplicar|descartar} pela própria view."""
    from gestao_metas.models import PILARES, ImportacaoMetas
    from gestao_metas.permissoes import pode_editar
    from gestao_metas.servicos import rotulo_mes

    imp = ImportacaoMetas.objects.select_related('competencia', 'criado_por').filter(pk=pk).first()
    if imp is None:
        raise Http404
    if request.method == 'POST':
        acao = _dados(request).get('acao')
        if acao not in ('aplicar', 'descartar'):
            return _erro('Escolha gravar ou descartar.')
        if acao == 'descartar' and imp.status != ImportacaoMetas.PREVIA:
            return _erro('Essa importação já foi {}.'.format(imp.get_status_display().lower()))
        resposta, avisos = _chamar_form(request, _web().importacao_ver, imp.pk, post={'acao': acao})
        rota, kwargs = _destino(resposta)
        return _resultado(resposta, avisos, 'Pronto.', competencia=kwargs.get('codigo') if rota == 'competencia' else None)

    ctx = _web().contexto_da_previa(imp)
    dados = imp.dados or {}
    nomes = dict(PILARES)
    saida = {**_importacao_resumo(imp), 'pode_editar': pode_editar(request.user),
             'nao_reconhecidas': dados.get('nao_reconhecidas') or [], 'falhas': dados.get('falhas') or [],
             # Arquivo da Vivo de outro mês que o da competência (importacao.previa_meta_vivo).
             'aviso_mes': dados.get('aviso_mes') or None,
             # Base sem "Serviço Técnico": cada venda de Fixa conta 1 como banda larga (importacao.py, 01/12/2026).
             'aviso_fixa': dados.get('aviso_fixa') or None,
             'ignoradas': [{'motivo': k, 'n': v} for k, v in (dados.get('ignoradas') or {}).items()],
             'pilares': [{'valor': p, 'rotulo': n} for p, n in ctx.get('pilares_da_previa', [])]}
    if 'grades' in ctx:
        saida['grades'] = [{
            'mes': g['mes'].strftime('%Y-%m'), 'rotulo': rotulo_mes(g['mes'], True),
            'linhas': [{'nome': nome, 'reconhecida': linha['loja'] is not None,
                        'pilares': {p: {k: _num(v) for k, v in c.items()} for p, c in linha['pilares'].items()}}
                       for nome, linha in g['linhas']],
        } for g in ctx['grades']]
    if 'linhas_vivo' in ctx:
        saida['aba'] = dados.get('aba')
        saida['linhas_vivo'] = [{'nome': nome, 'reconhecida': linha['loja'] is not None,
                                 'pilares': {p: {k: _num(v) for k, v in c.items()} for p, c in linha['pilares'].items()}}
                                for nome, linha in ctx['linhas_vivo']]
    if imp.tipo == ImportacaoMetas.PLANILHA:
        meses = dados.get('meses') or []
        saida['planilha'] = {
            'mes': ctx.get('mes_planilha'), 'mes_anterior': ctx.get('mes_anterior_planilha'),
            'n_vivo': ctx.get('n_vivo'), 'n_metas': ctx.get('n_metas'), 'n_anteriores': ctx.get('n_anteriores'),
            'por_pilar': [{'rotulo': n, 'n': q} for n, q in ctx.get('por_pilar', [])],
            'primeiro_mes': meses[0] if meses else None, 'ultimo_mes': meses[-1] if meses else None,
            'lojas': [{'nome': loja.get('nome'), 'pdv_vivo': loja.get('pdv_vivo') or None} for loja in dados.get('lojas', [])],
            'novas_lojas': dados.get('novas_lojas') or [],
        }
    saida['pilares_nomes'] = nomes
    return Response(saida)


# ── Lojas ────────────────────────────────────────────────────────────────────

def _loja(loja):
    return {'id': loja.pk, 'nome': loja.nome, 'pdv_vivo': loja.pdv_vivo or '', 'apelidos': loja.apelidos or '',
            'setor_id': loja.setor_id, 'setor': loja.setor.name if loja.setor_id else None,
            'regiao': loja.regiao or '', 'ordem': loja.ordem, 'ativa': loja.ativa}


@_api(('GET', 'POST'))
def lojas(request):
    """GET: a tela "Lojas" (``views.lojas``). POST: incluir ({acao: 'nova', nome}) ou salvar UMA loja
    ({loja, nome, pdv_vivo, apelidos, setor, regiao, ordem, ativa}) — vira os campos ``l<id>_*`` do formulário."""
    from gestao_metas import servicos
    from gestao_metas.models import REGIOES, LojaMeta
    from gestao_metas.permissoes import pode_editar
    from users.models import Sector

    if request.method == 'POST':
        d = _dados(request)
        if d.get('acao') == 'nova':
            resposta, avisos = _chamar_form(request, _web().lojas, post={'acao': 'nova', 'nome': d.get('nome') or ''})
            return _resultado(resposta, avisos, 'Loja incluída.')
        try:
            loja = LojaMeta.objects.get(pk=int(d.get('loja')))
        except (TypeError, ValueError, LojaMeta.DoesNotExist):
            return _erro('Loja não encontrada.')
        p = 'l{}_'.format(loja.pk)
        ativa = d.get('ativa')
        post = {p + 'nome': d.get('nome', loja.nome), p + 'pdv_vivo': d.get('pdv_vivo', loja.pdv_vivo),
                p + 'apelidos': d.get('apelidos', loja.apelidos), p + 'regiao': d.get('regiao', loja.regiao),
                p + 'ordem': d.get('ordem', loja.ordem),
                p + 'setor': d.get('setor', loja.setor_id) or '',
                p + 'ativa': '1' if (loja.ativa if ativa is None else ativa in (True, 'true', '1', 1)) else ''}
        resposta, avisos = _chamar_form(request, _web().lojas, post=post)
        loja.refresh_from_db()
        return _resultado(resposta, avisos, 'Lojas salvas.', loja=_loja(loja))

    servicos.garantir_lojas()
    return Response({
        'pode_editar': pode_editar(request.user),
        'lojas': [_loja(x) for x in LojaMeta.objects.select_related('setor').order_by('-ativa', 'ordem', 'nome')],
        'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.filter(name__istartswith='loja').order_by('name')],
        'regioes': [{'valor': v, 'rotulo': r} for v, r in REGIOES],
    })


# ── Acessos (só SUPERADMIN) ──────────────────────────────────────────────────

@_api(('GET', 'POST'))
def acessos(request):
    """Quem acessa o módulo (``views.acessos``, ``@exige(superadmin=True)``). POST: {acao: adicionar, alvo:
    'u:<id>'|'g:<id>', papel} · {acao: papel, acesso, papel} · {acao: remover, acesso}."""
    from communications.models import CommunicationGroup
    from django.contrib.auth import get_user_model
    from gestao_metas.models import AcessoGestaoMetas
    from gestao_metas.permissoes import e_superadmin

    if not e_superadmin(request.user):
        return _erro('Só o SUPERADMIN faz isso.', status.HTTP_403_FORBIDDEN)
    if request.method == 'POST':
        d = _dados(request)
        post = {k: d.get(k) or '' for k in ('acao', 'alvo', 'papel', 'acesso')}
        acesso_id = str(post['acesso'])
        if post['acao'] in ('papel', 'remover') and not (
                acesso_id.isdigit() and AcessoGestaoMetas.objects.filter(pk=int(acesso_id)).exists()):
            # A view faria get_object_or_404 (id torto daria 500 lá).
            return _erro('Acesso não encontrado.', status.HTTP_404_NOT_FOUND)
        resposta, avisos = _chamar_form(request, _web().acessos, post=post)
        return _resultado(resposta, avisos, 'Pronto.')

    User = get_user_model()
    lista = list(AcessoGestaoMetas.objects.select_related('user', 'user__sector', 'grupo').order_by('-papel', 'id'))
    saida = []
    for a in lista:
        item = {'id': a.pk, 'papel': a.papel, 'papel_nome': a.get_papel_display()}
        if a.grupo_id:
            item.update({'tipo': 'grupo', 'nome': a.grupo.name,
                         'detalhe': '{} pessoa(s)'.format(a.grupo.members.filter(is_active=True).count())})
        else:
            item.update({'tipo': 'pessoa', 'nome': _nome(a.user) or '—',
                         'detalhe': a.user.sector.name if a.user and a.user.sector_id else None})
        saida.append(item)
    usuarios = (User.objects.filter(is_active=True).exclude(pk__in=[a.user_id for a in lista if a.user_id])
                .select_related('sector').order_by('first_name', 'last_name'))
    return Response({
        'acessos': saida,
        'papeis': [{'valor': v, 'rotulo': r} for v, r in AcessoGestaoMetas.PAPEIS],
        'grupos': [{'id': g.pk, 'nome': g.name} for g in
                   CommunicationGroup.objects.exclude(pk__in=[a.grupo_id for a in lista if a.grupo_id]).order_by('name')],
        'pessoas': [{'id': u.pk, 'nome': _nome(u) or u.get_username(), 'detalhe': u.sector.name if u.sector_id else None}
                    for u in usuarios],
    })


urlpatterns = [
    path('abrir/', abrir, name='gestao_metas_abrir'),
    path('importar/', importar, name='gestao_metas_importar'),
    path('importacoes/<int:pk>/', importacao, name='gestao_metas_importacao'),
    path('lojas/', lojas, name='gestao_metas_lojas'),
    path('acessos/', acessos, name='gestao_metas_acessos'),
]
