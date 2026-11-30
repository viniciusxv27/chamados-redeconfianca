"""Gestão e histórico dos Cursos no app (/api/mobile/v1/m/cursos/...): o resto do /cursos/ no celular.

Quem faz o quê (cursos/views.py):
- Gestão (publicar/editar curso, capacitação inicial, aprovar/recusar comprovante, aprovar em lote,
  planilha do quadro, cobrança no WhatsApp): ``e_gestor`` — a pergunta de ``gestao`` (views.py:219),
  ``curso_form`` (335), ``capacitacao`` (381), ``revisar_comprovante`` (427), ``aprovar_lote`` (481),
  ``exportar`` (305) e ``cobrar_whatsapp`` (544). Fora disso → 403.
- Histórico: quem vê o módulo (``pode_ver``, views.py:978); a visão "todos" com os números é do gestor
  (views.py:982-983) e o analítico também (views.py:1026).
- Configuração do módulo (grupos, setores, gestores, bloqueio, agenda da cobrança, grupos de
  WhatsApp por loja): só SUPERADMIN (views.py:590) — fica no portal, aberto dentro do app.

Toda ação chama a PRÓPRIA view da web (``_chamar_web``), com o corpo traduzido para os nomes de
campo dela. A cobrança no WhatsApp passa por ``cobrar_whatsapp`` → ``cursos.cobranca.cobrar``: se o
canal (Evolution) não está configurado no servidor, nada sai — igual à web.
"""
import io
import json

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.http import Http404, QueryDict
from django.test import RequestFactory
from django.urls import path
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

AUTH = [TokenMobileAuthentication]
PERM = [permissao('cursos')]
PARSERS = [JSONParser, MultiPartParser, FormParser]
User = get_user_model()


def _cfg():
    from cursos.models import ConfiguracaoCursos
    return ConfiguracaoCursos.get()


def _gestor(request, cfg=None):
    from cursos.permissions import e_gestor
    cfg = cfg or _cfg()
    if not e_gestor(request.user, cfg):
        raise PermissionDenied('Área dos gestores do módulo de cursos.')
    return cfg


def _qd(valores):
    q = QueryDict(mutable=True)
    for chave, valor in valores.items():
        if valor is None:
            continue
        if isinstance(valor, (list, tuple)):
            q.setlist(chave, [str(v) for v in valor])
        else:
            q[chave] = str(valor)
    return q


def _chamar_web(request, view, *args, post=None):
    """A view da web com o HttpRequest desta chamada e o POST com os nomes da web. As mensagens
    (messages.*) voltam na resposta e não sobram para a próxima tela da web."""
    req = request._request
    request.data                                    # o DRF lê o corpo antes
    guardado = {k: req.__dict__[k] for k in ('_post', '_files', 'content_type', '_messages') if k in req.__dict__}
    try:
        req._post = _qd(post or {})
        req._files = MultiValueDict()
        req.content_type = 'multipart/form-data'
        req._messages = CookieStorage(req)
        resposta = view(req, *args)
        mensagens = [(m.level_tag, str(m)) for m in get_messages(req)]
    finally:
        for k in ('_post', '_files', 'content_type', '_messages'):
            if k in guardado:
                req.__dict__[k] = guardado[k]
            else:
                req.__dict__.pop(k, None)
    return resposta, mensagens


def _lista(valor):
    if valor is None:
        return []
    if isinstance(valor, (list, tuple)):
        return list(valor)
    if isinstance(valor, str):
        try:
            v = json.loads(valor)
            return v if isinstance(v, list) else [v]
        except ValueError:
            return [x for x in valor.split(',') if x.strip()]
    return [valor]


def _ids(request, campo):
    d = request.data
    bruto = d.getlist(campo) if hasattr(d, 'getlist') and len(d.getlist(campo)) > 1 else _lista(d.get(campo))
    saida = []
    for x in bruto:
        try:
            saida.append(int(x))
        except (TypeError, ValueError):
            continue
    return saida


def _erro(mensagens):
    return next((t for n, t in mensagens if n == 'error'), None)


def _textos(mensagens, nivel):
    return [t for n, t in mensagens if n == nivel]


# ── Formato ──────────────────────────────────────────────────────────────────

def _curso(c):
    return {
        'id': c.pk,
        'tipo': c.tipo,
        'tipo_nome': c.get_tipo_display(),
        'titulo': c.titulo,
        'orientacoes': c.orientacoes or '',
        'link': c.link or '',
        'competencia': c.competencia.strftime('%Y-%m') if c.competencia else None,
        'prazo': c.prazo.isoformat() if c.prazo else None,
        'publicado': c.publicado,
        'vencido': c.vencido,
        'criado_em': dados.iso(c.criado_em),
    }


# ── Cursos (publicar / editar) ───────────────────────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def cursos_lista(request):
    """GET: todos os cursos (publicados e rascunhos). POST: publica pelo curso_form (views.py:332)."""
    from cursos.models import Curso
    cfg = _gestor(request)
    if request.method == 'POST':
        return _salvar(request, None)
    from cursos.permissions import e_superadmin
    cursos = Curso.objects.order_by('-prazo', '-id')
    return Response({
        'cursos': [_curso(c) for c in cursos[:200]],
        'tipos': [{'valor': v, 'rotulo': r} for v, r in Curso.TIPOS],
        'superadmin': e_superadmin(request.user),
        'trava_portal': cfg.bloquear_navegacao,
        'hoje': timezone.localdate().isoformat(),
    })


@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def curso(request, pk):
    from cursos.models import Curso
    _gestor(request)
    c = Curso.objects.filter(pk=pk).first()
    if c is None:
        raise Http404('Curso não encontrado.')
    if request.method == 'POST':
        return _salvar(request, pk)
    return Response({**_curso(c), 'tipos': [{'valor': v, 'rotulo': r} for v, r in Curso.TIPOS],
                     'atribuidos': c.atribuicoes.count() if c.tipo == Curso.CAPACITACAO else None,
                     'caminho_web': f'/cursos/gestao/{c.pk}/editar/'})


def _salvar(request, pk):
    """App → campos de templates/cursos/curso_form.html: tipo, titulo, orientacoes, link, prazo,
    competencia (AAAA-MM), publicado."""
    from cursos import views as web
    from cursos.models import Curso
    d = request.data
    post = {
        'tipo': d.get('tipo') or Curso.FOCO,
        'titulo': d.get('titulo') or '',
        'orientacoes': d.get('orientacoes') or '',
        'link': d.get('link') or '',
        'prazo': d.get('prazo') or '',
        'competencia': d.get('competencia') or '',
        'publicado': 'on' if str(d.get('publicado')).lower() in ('1', 'true', 'on', 'sim') else None,
    }
    antes = set(Curso.objects.values_list('pk', flat=True)) if pk is None else None
    from django.core.exceptions import ValidationError
    from django.db import DatabaseError, transaction
    try:
        with transaction.atomic():
            if pk is None:
                resposta, mensagens = _chamar_web(request, web.curso_form, post=post)
            else:
                resposta, mensagens = _chamar_web(request, web.curso_form, pk, post=post)
    except (ValidationError, DatabaseError, ValueError):                                   # prazo/competência que o banco recusa
        return Response({'erro': 'Confira as datas do prazo e da competência.'}, status=status.HTTP_400_BAD_REQUEST)
    erro = _erro(mensagens)
    if erro or resposta.status_code != 302:
        return Response({'erro': erro or 'Não foi possível salvar o curso.'}, status=status.HTTP_400_BAD_REQUEST)
    if pk is None:
        novo = Curso.objects.exclude(pk__in=antes).order_by('-pk').first()
        pk = novo.pk if novo else None
    c = Curso.objects.filter(pk=pk).first() if pk else None
    return Response({'mensagem': (_textos(mensagens, 'success') or ['Curso salvo.'])[0], 'curso': _curso(c) if c else None},
                    status=status.HTTP_201_CREATED if antes is not None else status.HTTP_200_OK)


# ── Capacitação inicial (quem precisa fazer) ─────────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def capacitacao(request, pk):
    """GET: as pessoas ativas com quem está marcado (views.py:411-420). POST {colaboradores: [ids]}:
    a lista inteira, pela view da web (quem saiu da lista perde a atribuição, menos quem já mandou)."""
    from cursos import views as web
    from cursos.models import Comprovante, Curso
    _gestor(request)
    c = Curso.objects.filter(pk=pk, tipo=Curso.CAPACITACAO).first()
    if c is None:
        raise Http404('Capacitação não encontrada.')
    if request.method == 'POST':
        ids = _ids(request, 'colaboradores')
        resposta, mensagens = _chamar_web(request, web.capacitacao, pk, post={'colaboradores': ids})
        erro = _erro(mensagens)
        if erro:
            return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'mensagem': (_textos(mensagens, 'success') or ['Lista salva.'])[0],
                         'marcados': sorted(c.atribuicoes.values_list('colaborador_id', flat=True))})
    marcados = set(c.atribuicoes.values_list('colaborador_id', flat=True))
    com_envio = set(Comprovante.objects.filter(curso=c).values_list('colaborador_id', flat=True))
    pessoas = User.objects.filter(is_active=True).select_related('sector').order_by('pdv', 'first_name', 'last_name')
    return Response({
        'curso': _curso(c),
        'pessoas': [{'id': u.pk, 'nome': u.get_full_name() or u.username, 'loja': web._loja(u),
                     'marcado': u.pk in marcados, 'com_envio': u.pk in com_envio} for u in pessoas],
    })


# ── Conferir comprovantes ────────────────────────────────────────────────────

@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def revisar(request, pk):
    """{acao: aprovar|recusar, observacao?} → revisar_comprovante (views.py:425): recusar avisa a pessoa."""
    from cursos import views as web
    from cursos.models import Comprovante
    _gestor(request)
    envio = Comprovante.objects.filter(pk=pk).first()
    if envio is None:
        raise Http404('Comprovante não encontrado.')
    acao = str(request.data.get('acao') or '').strip().lower()
    _resposta, mensagens = _chamar_web(request, web.revisar_comprovante, pk,
                                       post={'acao': acao, 'observacao': request.data.get('observacao') or ''})
    erro = _erro(mensagens)
    if erro:
        return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
    envio.refresh_from_db()
    _soltar_bloqueio(envio.colaborador_id)
    return Response({'mensagem': (_textos(mensagens, 'success') or ['Pronto.'])[0],
                     'comprovante': {'id': envio.pk, 'status': envio.status, 'status_nome': envio.get_status_display(),
                                     'observacao': envio.observacao or None}})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def aprovar_lote(request):
    """{comprovantes: [ids]} → aprovar_lote (views.py:471): só o que ainda está pendente vira aprovado."""
    from cursos import views as web
    _gestor(request)
    ids = _ids(request, 'comprovantes')
    _resposta, mensagens = _chamar_web(request, web.aprovar_lote, post={'comprovantes': ids})
    erro = _erro(mensagens)
    if erro:
        return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'mensagem': ' '.join(_textos(mensagens, 'success') + _textos(mensagens, 'info')) or 'Pronto.'})


def _soltar_bloqueio(user_id):
    # O bloqueio do app guarda 60 s (api_mobile/bloqueios); recusa/aprovação muda a trava da pessoa.
    from django.core.cache import caches
    caches['local'].delete(f'api_mobile:bloqueio:{user_id}')


@registrar('cursos_quadro_csv')
def _planilha_quadro(user, obj_id):
    """O CSV de exportar (views.py:300) do curso."""
    from cursos import views as web
    req = RequestFactory().get('/', {'curso': str(obj_id)})
    req.user = user
    req._messages = CookieStorage(req)
    resposta = web.exportar(req)                    # gestor ou Http404
    return io.BytesIO(resposta.content), f'cursos-{obj_id}-{timezone.localdate():%Y-%m-%d}.csv', 'text/csv; charset=utf-8'


# ── Cobrança no WhatsApp das lojas ───────────────────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def cobrar(request):
    """GET ?curso=: a prévia loja por loja (views.py:573-582). POST {curso?, setores: [ids]}: manda
    pela view da web (views.py:552-571)."""
    from cursos import cobranca
    from cursos import views as web
    from cursos.models import CobrancaWhatsapp, Curso
    from cursos.permissions import e_superadmin
    cfg = _gestor(request)
    if request.method == 'POST':
        curso_id = str(request.data.get('curso') or '')
        setores = _ids(request, 'setores')
        _resposta, mensagens = _chamar_web(request, web.cobrar_whatsapp,
                                           post={'curso': curso_id or None, 'setores': setores})
        erro = _erro(mensagens)
        if erro:
            return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'mensagem': ' '.join(_textos(mensagens, 'success') + _textos(mensagens, 'info'))
                         or 'Nenhuma loja com grupo para cobrar.'})

    curso_id = str(request.query_params.get('curso') or '')
    curso_ = Curso.objects.filter(pk=int(curso_id), publicado=True).first() if curso_id.isdigit() else None
    if curso_id.isdigit() and curso_ is None:
        raise Http404('Curso não encontrado.')
    cursos = [curso_] if curso_ else cobranca.cursos_em_aberto()
    previa = cobranca.previa(cursos, cfg)
    historico = (CobrancaWhatsapp.objects.select_related('setor', 'disparado_por').prefetch_related('cursos')[:30])
    return Response({
        'curso': _curso(curso_) if curso_ else None,
        'cursos': [{'id': c.pk, 'titulo': c.titulo, 'prazo': c.prazo.isoformat()} for c in cursos],
        'todos_cursos': [{'id': c.pk, 'titulo': c.titulo, 'prazo': c.prazo.isoformat()}
                         for c in Curso.objects.filter(publicado=True).order_by('-prazo', '-id')[:60]],
        'lojas': [{'setor': {'id': l['setor'].pk, 'nome': l['setor'].name}, 'tem_grupo': bool(l['grupo']),
                   'pessoas': l['pessoas'], 'texto': l['texto']} for l in previa['lojas']],
        'sem_loja': previa['sem_loja'],
        'com_grupo': previa['com_grupo'],
        'sem_canal': cobranca.faltando_no_canal(),
        'automatica': {'ligada': cfg.cobranca_automatica, 'hora': cfg.cobranca_hora.strftime('%H:%M') if cfg.cobranca_hora else None,
                       'dias': [web.DIAS_SEMANA[d] for d in sorted(cfg.dias_da_cobranca)]},
        'historico': [{
            'id': h.pk, 'setor': h.setor.name if h.setor_id else None, 'pessoas': h.pessoas,
            'origem': h.get_origem_display(), 'enviado': h.enviado, 'detalhe': h.detalhe or None,
            'por': (h.disparado_por.get_full_name() or h.disparado_por.username) if h.disparado_por_id else None,
            'em': dados.iso(h.criado_em), 'cursos': [c.titulo for c in h.cursos.all()],
        } for h in historico],
        'superadmin': e_superadmin(request.user),
    })


# ── Histórico e analítico ────────────────────────────────────────────────────

class _GetFalso:
    """``_filtros_historico`` (views.py:911) lê request.GET; aqui o GET são os parâmetros do app."""

    def __init__(self, params):
        self.GET = params


def _envio_curto(request, envio):
    if envio is None:
        return None
    return {'id': envio.pk, 'status': envio.status, 'status_nome': envio.get_status_display(),
            'enviado_em': dados.iso(envio.enviado_em), 'revisado_em': dados.iso(envio.revisado_em),
            'observacao': envio.observacao or None,
            'url': link(request, 'cursos_comprovante', envio.pk) if envio.arquivo else None}


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def historico(request):
    """Cursos encerrados (views.py:973): ?ver=meu|todos &q= &tipo= &de= &ate= &pagina=."""
    from django.core.paginator import Paginator
    from cursos import views as web
    from cursos.models import Curso
    from cursos.permissions import e_gestor
    cfg = _cfg()
    gestor = e_gestor(request.user, cfg)
    modo = 'meu' if (not gestor or request.query_params.get('ver') == 'meu') else 'todos'
    filtros = web._filtros_historico(_GetFalso(request.query_params))
    base = {'gestor': gestor, 'modo': modo, 'tipos': [{'valor': v, 'rotulo': r} for v, r in Curso.TIPOS],
            'filtros': {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in filtros.items()}}
    if modo == 'meu':
        linhas = web._meu_historico(request.user, cfg, filtros)
        aprovados = sum(1 for l in linhas if l['situacao'] == web.APROVADO)
        base.update({
            'meu': {'total': len(linhas), 'aprovados': aprovados,
                    'conferir': sum(1 for l in linhas if l['situacao'] == web.CONFERIR),
                    'faltou': sum(1 for l in linhas if l['situacao'] in (web.NAO_FEZ, web.RECUSADO)),
                    'no_prazo': sum(1 for l in linhas if l['no_prazo'] is True),
                    'conclusao': web._percentual(aprovados, len(linhas))},
            'linhas': [{'curso': _curso(l['curso']), 'situacao': l['situacao'],
                        'situacao_nome': web.ROTULO_SITUACAO[l['situacao']], 'tentativas': l['tentativas'],
                        'no_prazo': l['no_prazo'], 'envio': _envio_curto(request, l['envio'])} for l in linhas],
        })
        return Response(base)

    hoje = timezone.localdate()
    cursos = list(web._aplicar_filtros(Curso.objects.filter(publicado=True, prazo__lt=hoje), filtros).order_by('-prazo', '-id'))
    pagina = Paginator(cursos, web.POR_PAGINA_HISTORICO).get_page(request.query_params.get('pagina'))
    da_pagina = list(pagina.object_list)
    linhas = web._linhas_do_historico(da_pagina, cfg)
    base.update({
        'itens': [{'curso': _curso(c), 'resumo': web._resumo_do_curso(linhas.get(c.id, []))} for c in da_pagina],
        'pagina': pagina.number, 'tem_mais': pagina.has_next(), 'total': len(cursos),
    })
    return Response(base)


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def analitico(request, pk):
    """O analítico de um curso (views.py:1023): resumo, lojas e pessoa por pessoa. Só gestor."""
    from cursos import views as web
    from cursos.models import Curso
    cfg = _gestor(request)
    c = Curso.objects.filter(pk=pk, publicado=True).first()
    if c is None:
        raise Http404('Curso não encontrado.')
    linhas = web._linhas_do_historico([c], cfg).get(c.id, [])
    ordenadas = sorted(linhas, key=lambda l: (web.ORDEM_ANALITICO[l['situacao']], l['loja'],
                                              (l['pessoa'].first_name or '').lower()))
    return Response({
        'curso': _curso(c),
        'encerrado': c.vencido,
        'resumo': web._resumo_do_curso(linhas),
        'lojas': web._por_loja(linhas),
        'linhas': [{'pessoa': {'id': l['pessoa'].pk, 'nome': l['pessoa'].get_full_name() or l['pessoa'].username},
                    'loja': l['loja'], 'situacao': l['situacao'], 'situacao_nome': web.ROTULO_SITUACAO[l['situacao']],
                    'tentativas': l['tentativas'], 'no_prazo': l['no_prazo'],
                    'envio': _envio_curto(request, l['envio'])} for l in ordenadas],
        'planilha': link(request, 'cursos_analitico_csv', c.pk),
    })


@registrar('cursos_analitico_csv')
def _planilha_analitico(user, obj_id):
    from cursos import views as web
    from cursos.models import Curso
    from cursos.permissions import e_gestor
    cfg = _cfg()
    if not e_gestor(user, cfg):
        raise PermissionDenied
    c = Curso.objects.get(pk=int(obj_id), publicado=True)
    resposta = web._analitico_csv(c, web._linhas_do_historico([c], cfg).get(c.id, []))
    return io.BytesIO(resposta.content), f'cursos-analitico-{c.pk}-{timezone.localdate():%Y-%m-%d}.csv', 'text/csv; charset=utf-8'


urlpatterns = [
    path('gestao/cursos/', cursos_lista, name='cursos_gestao_cursos'),
    path('gestao/cursos/<int:pk>/', curso, name='cursos_gestao_curso'),
    path('gestao/cursos/<int:pk>/capacitacao/', capacitacao, name='cursos_gestao_capacitacao'),
    path('gestao/comprovantes/<int:pk>/revisar/', revisar, name='cursos_gestao_revisar'),
    path('gestao/aprovar-lote/', aprovar_lote, name='cursos_gestao_aprovar_lote'),
    path('gestao/cobrar/', cobrar, name='cursos_gestao_cobrar'),
    path('historico/', historico, name='cursos_historico'),
    path('historico/<int:pk>/', analitico, name='cursos_analitico'),
]
