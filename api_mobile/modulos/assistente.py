"""Módulo Assistente no app — o /assistente/ (app Django ``assistente``) no celular.

As regras são as do portal, chamadas daqui:

- Entrada: a página /assistente/ é ``@login_required`` e a janelinha do assistente está em toda página para
  quem está logado (``templates/base.html``, include de ``assistente/_widget.html``) — então todo mundo entra.
  O que muda é o MODO, pela regra da view ``chat`` (``assistente/views.py`` ``tem_modo_claude``): quem tem o
  Claude (SUPERADMIN, ou ``claude_client.pode_usar`` — chave da empresa, que vale para todos, ou a pessoal)
  conversa com o Claude; os outros ficam no modo colaborador (orientação: POPs, páginas e chamado pronto).
- Conversa: a própria view ``enviar`` do portal roda (mesmas travas: ``pode_usar``, 4.000 caracteres, as
  10 falas anteriores como contexto, grava as duas falas). Com ``stream`` ela responde NDJSON (status
  "Consultando…", pedaços do texto, limpar, fim/erro) e o app lê aos poucos.
  "Nova conversa" = ``limpar`` (a web guarda uma conversa só por pessoa: ``AssistenteMensagem``).
- Modo colaborador: a view ``colaborador_perguntar``.
- Documentos que o assistente criou (``documentos``/``documento``/``documento_excluir`` e o Word/Excel/
  Markdown de ``assistente/documentos.py`` por link assinado).
- Chave pessoal (``conectar``/``desconectar``/``testar``) e, para o SUPERADMIN, a chave da empresa
  (``empresa_salvar``/``empresa_remover``/``empresa_testar``) — na web ficam em /users/settings/.
"""
import io
import json

from django.contrib import messages
from django.http import Http404, HttpRequest, QueryDict
from django.urls import path
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.response import Response

from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from ..dados import iso
from . import permissao


def pode_entrar(user):
    """Todo mundo logado (a página e a janelinha da web são de todos); o modo sai de ``tem_modo_claude``."""
    return bool(user and user.is_authenticated and user.is_active)


MODULO = {'rotulo': 'Assistente', 'descricao': 'Pergunte ao Claude sobre o portal',
          'icone': 'sparkles-outline', 'cor': '#8B5CF6', 'pode_entrar': pode_entrar}

# As sugestões da tela vazia do chat (templates/assistente/chat.html).
SUGESTOES = [
    'O que eu tenho pendente em todo o portal?',
    'Faça uma análise detalhada do meu comissionamento deste mês',
    'Crie um relatório em Word dos meus chamados em aberto',
    'Meus chamados abertos',
    'Tenho cursos pendentes?',
    'Documentos que preciso assinar',
    'Minha última folha de ponto',
    'Minhas reuniões desta semana',
    'Resuma a última ata de reunião',
]


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser])(funcao)
        funcao = permission_classes([permissao('assistente')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def _web():
    from assistente import views
    return views


def _dados(request):
    return request.data if hasattr(request.data, 'get') else {}


def _e_superadmin(user):
    return bool(user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN')


# ── Ponte com as views do portal ─────────────────────────────────────────────

def _requisicao_json(request, corpo):
    """Requisição nova (o DRF já leu o corpo) para as views que leem ``request.body`` em JSON."""
    dj = request._request
    nova = HttpRequest()
    nova.method = 'POST'
    nova.path = dj.path
    nova.path_info = dj.path_info
    nova.META = {**dj.META, 'REQUEST_METHOD': 'POST', 'CONTENT_TYPE': 'application/json',
                 'HTTP_ACCEPT': 'application/json'}
    nova.content_type = 'application/json'
    nova._body = json.dumps(corpo or {}).encode('utf-8')
    nova.user = request.user
    if hasattr(dj, 'session'):
        nova.session = dj.session
    if hasattr(dj, '_messages'):
        nova._messages = dj._messages
    return nova


def _chamar_form(request, view, *args, post=None):
    """View de formulário do portal (POST → mensagem → redirect): devolve (resposta, [(nível, texto)])."""
    dj = request._request
    dj.user = request.user
    dj.method = 'POST'
    corpo = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        corpo[chave] = '' if valor is None else str(valor)
    dj.POST = corpo
    dj._files = MultiValueDict()
    resposta = view(dj, *args)
    return resposta, [(m.level_tag, str(m)) for m in messages.get_messages(dj)]


def _resultado(resposta, avisos, padrao_ok):
    erro = next((t for n, t in avisos if n == 'error'), None)
    if erro:
        return _erro(erro)
    if getattr(resposta, 'status_code', 200) >= 400:
        return _erro('Não foi possível concluir.', resposta.status_code)
    return Response({'ok': True, 'mensagem': next((t for n, t in avisos if n in ('success', 'info')), padrao_ok)})


# ── Estado e conversa ────────────────────────────────────────────────────────

def _conexao(request):
    from assistente import claude_client
    from assistente.models import MODELOS, ChaveClaudeEmpresa

    user = request.user
    conx = claude_client.conexao(user)
    saida = {
        'conectado': conx.conectado, 'key_hint': conx.key_hint or None, 'modelo': conx.modelo,
        'ultimo_ok_em': iso(conx.ultimo_ok_em),
        'modelos': [{'valor': v, 'rotulo': r} for v, r in MODELOS],
        'chave_empresa': claude_client.empresa_configurada(),
        'e_superadmin': _e_superadmin(user),
    }
    if saida['e_superadmin']:
        empresa = ChaveClaudeEmpresa.objects.filter(pk=1).select_related('definida_por').first()
        saida['empresa'] = {
            'configurada': bool(empresa and empresa.configurada), 'key_hint': (empresa.key_hint or None) if empresa else None,
            'modelo': empresa.modelo if empresa else None, 'ultimo_ok_em': iso(empresa.ultimo_ok_em) if empresa else None,
            'definida_por': (empresa.definida_por.full_name if empresa and empresa.definida_por_id else None),
            'definida_em': iso(empresa.definida_em) if empresa else None,
        }
    return saida


@_api()
def estado(request):
    """O que a tela /assistente/ mostra (``views.chat``): o modo, se pode usar, as últimas 60 falas."""
    from assistente import claude_client
    from assistente.models import AssistenteDocumento, AssistenteMensagem
    from assistente.ressalvas import conversa_sem_ressalva

    user = request.user
    modo = 'claude' if _web().tem_modo_claude(user) else 'colaborador'
    historico = []
    if modo == 'claude':
        historico = list(AssistenteMensagem.objects.filter(user=user).order_by('-criado_em')[:60])[::-1]
        historico = conversa_sem_ressalva(historico)
    return Response({
        'modo': modo,
        'pode_usar': claude_client.pode_usar(user),
        'historico': [{'id': m.pk, 'papel': m.papel, 'conteudo': m.conteudo, 'criado_em': iso(m.criado_em)}
                      for m in historico],
        'sugestoes': SUGESTOES if modo == 'claude' else [],
        'documentos': AssistenteDocumento.objects.filter(user=user).count() if modo == 'claude' else 0,
        'conexao': _conexao(request),
    })


@_api(('POST',))
def enviar(request):
    """A pergunta ao Claude pela view ``enviar`` do portal. Com ``stream: true`` a resposta é NDJSON
    (uma linha por evento: ``status``, ``texto``, ``limpar``, ``fim``, ``erro``), como na web."""
    d = _dados(request)
    mensagem = d.get('mensagem')
    corpo = {'mensagem': mensagem if isinstance(mensagem, str) else '', 'stream': bool(d.get('stream'))}
    return _web().enviar(_requisicao_json(request, corpo))


@_api(('POST',))
def limpar(request):
    """"Nova conversa": apaga a conversa (``views.limpar``, o botão Limpar da web)."""
    resposta, avisos = _chamar_form(request, _web().limpar)
    return _resultado(resposta, avisos, 'Conversa apagada.')


@_api(('POST',))
def colaborador(request):
    """Modo colaborador (``views.colaborador_perguntar``): orientação com POPs, páginas e o chamado pronto."""
    d = _dados(request)
    resposta = _web().colaborador_perguntar(_requisicao_json(request, {
        'mensagem': d.get('mensagem'), 'historico': d.get('historico') or []}))
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    if resposta.status_code >= 400:
        return _erro(conteudo.get('erro') or 'Não consegui responder agora.', resposta.status_code)
    return Response(conteudo)


# ── Documentos ───────────────────────────────────────────────────────────────

FORMATOS = (('docx', 'Word'), ('xlsx', 'Excel'), ('md', 'Markdown'))


def _documento(doc):
    return {'id': doc.pk, 'titulo': doc.titulo, 'versao': doc.versao, 'criado_em': iso(doc.criado_em),
            'atualizado_em': iso(doc.atualizado_em), 'tabelas': len(doc.tabelas or [])}


@_api()
def documentos(request):
    """Documentos que o assistente criou para a pessoa (``views.documentos``: os 200 mais recentes)."""
    from assistente.models import AssistenteDocumento
    return Response({'resultados': [_documento(d) for d in AssistenteDocumento.objects.filter(user=request.user)[:200]]})


@_api()
def documento(request, pk):
    """Um documento (``views.documento``): o Markdown, as tabelas e os arquivos para baixar."""
    from assistente.models import AssistenteDocumento
    doc = AssistenteDocumento.objects.filter(pk=pk, user=request.user).first()
    if doc is None:
        raise Http404
    tabelas = []
    for t in doc.tabelas or []:
        if isinstance(t, dict):
            tabelas.append({'titulo': t.get('titulo') or t.get('nome') or '',
                            'colunas': [str(c) for c in (t.get('colunas') or [])],
                            'linhas': [[('' if c is None else str(c)) for c in linha] for linha in (t.get('linhas') or [])
                                       if isinstance(linha, (list, tuple))]})
    return Response({**_documento(doc), 'conteudo': doc.conteudo or '', 'tabelas_dados': tabelas,
                     'arquivos': [{'formato': f, 'rotulo': r, 'url': link(request, 'assistente_documento', f'{doc.pk}.{f}')}
                                  for f, r in FORMATOS]})


@_api(('POST',))
def documento_excluir(request, pk):
    """Excluir (``views.documento_excluir``: só o dono)."""
    from assistente.models import AssistenteDocumento
    if not AssistenteDocumento.objects.filter(pk=pk, user=request.user).exists():
        raise Http404
    resposta, avisos = _chamar_form(request, _web().documento_excluir, pk)
    return _resultado(resposta, avisos, 'Documento excluído.')


@registrar('assistente_documento')
def _arquivo_documento(user, chave):
    """Word/Excel/Markdown do documento (``views.documento_baixar``), só do dono."""
    from assistente import documentos as gerador
    from assistente.models import AssistenteDocumento
    pk, _, formato = str(chave).partition('.')
    if formato not in _web().FORMATOS:
        raise PermissionError
    doc = AssistenteDocumento.objects.get(pk=int(pk), user=user)
    conteudo = {'docx': gerador.gerar_docx, 'xlsx': gerador.gerar_xlsx, 'md': gerador.gerar_md}[formato](doc)
    if isinstance(conteudo, str):
        conteudo = conteudo.encode('utf-8')
    return io.BytesIO(conteudo), gerador.nome_de_arquivo(doc, formato), _web().FORMATOS[formato]


# ── Chave do Claude (pessoal e da empresa) ───────────────────────────────────

def _depois(request, resposta, avisos, padrao):
    r = _resultado(resposta, avisos, padrao)
    if r.status_code == 200:
        r.data['conexao'] = _conexao(request)
    return r


@_api(('POST',))
def conectar(request):
    """Conectar/atualizar a própria chave (``views.conectar``: testa antes de gravar; sem chave troca o modelo)."""
    d = _dados(request)
    resposta, avisos = _chamar_form(request, _web().conectar, post={'api_key': d.get('api_key') or '',
                                                                     'modelo': d.get('modelo') or ''})
    return _depois(request, resposta, avisos, 'Claude conectado.')


@_api(('POST',))
def desconectar(request):
    resposta, avisos = _chamar_form(request, _web().desconectar)
    return _depois(request, resposta, avisos, 'Claude desconectado.')


@_api(('POST',))
def testar(request):
    resposta, avisos = _chamar_form(request, _web().testar)
    return _depois(request, resposta, avisos, 'Conexão com o Claude OK.')


def _so_superadmin(request):
    if _e_superadmin(request.user):
        return None
    return _erro('Só o SUPERADMIN configura a chave da empresa.', status.HTTP_403_FORBIDDEN)


@_api(('POST',))
def empresa_salvar(request):
    """Chave da empresa (``views.empresa_salvar``): vale para todos no lugar da pessoal."""
    if (barra := _so_superadmin(request)) is not None:
        return barra
    d = _dados(request)
    resposta, avisos = _chamar_form(request, _web().empresa_salvar, post={'api_key': d.get('api_key') or '',
                                                                           'modelo': d.get('modelo') or ''})
    return _depois(request, resposta, avisos, 'Chave da empresa salva.')


@_api(('POST',))
def empresa_remover(request):
    if (barra := _so_superadmin(request)) is not None:
        return barra
    resposta, avisos = _chamar_form(request, _web().empresa_remover)
    return _depois(request, resposta, avisos, 'Chave da empresa removida.')


@_api(('POST',))
def empresa_testar(request):
    if (barra := _so_superadmin(request)) is not None:
        return barra
    resposta, avisos = _chamar_form(request, _web().empresa_testar)
    return _depois(request, resposta, avisos, 'Chave da empresa OK.')


urlpatterns = [
    path('', estado, name='assistente_estado'),
    path('enviar/', enviar, name='assistente_enviar'),
    path('limpar/', limpar, name='assistente_limpar'),
    path('colaborador/', colaborador, name='assistente_colaborador'),
    path('documentos/', documentos, name='assistente_documentos'),
    path('documentos/<int:pk>/', documento, name='assistente_documento'),
    path('documentos/<int:pk>/excluir/', documento_excluir, name='assistente_documento_excluir'),
    path('conectar/', conectar, name='assistente_conectar'),
    path('desconectar/', desconectar, name='assistente_desconectar'),
    path('testar/', testar, name='assistente_testar'),
    path('empresa/salvar/', empresa_salvar, name='assistente_empresa_salvar'),
    path('empresa/remover/', empresa_remover, name='assistente_empresa_remover'),
    path('empresa/testar/', empresa_testar, name='assistente_empresa_testar'),
]
