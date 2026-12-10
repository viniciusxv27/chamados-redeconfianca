"""E-mail institucional no app (/email/ do portal = app Django ``webmail``).

A pessoa usa a MESMA conta que ligou no portal (webmail.models.ContaEmail, senha cifrada):
quem já está conectado não digita a senha de novo; quem não está vê a tela de conectar,
que passa pela própria view da web (webmail/views.py ``conectar``: domínio aceito, 5 senhas
erradas = espera, trava das recusas do fail2ban em cliente.testar_login).

Toda ação roda a view da web (``_rodar``) com a pessoa do token — a conversa com o servidor
IMAP/SMTP, as travas e os caches (bolinha de não lidas, aviso de e-mail novo) são os mesmos.
O que o app faz a mais:
- anexos e o original (.eml) por link assinado (api_mobile/arquivos.py), abertos dentro do app;
- o corpo do envio é montado aqui a partir do texto digitado, com a assinatura e a citação no
  mesmo formato do static/webmail/webmail.js (``blocoAssinatura``, ``citacao``, ``encaminhar``);
- "senha recusada" volta como 409 + ``reconectar`` (o 401 da web faria o app sair da sessão).

Entrada: /email/ só tem @login_required (webmail/views.py ``caixa``) e o menu (base.html) mostra
"E-mail" a todo logado.

Aviso de e-mail novo: webmail/avisos.py já manda o push para os aparelhos do app
(api_mobile.push._enfileirar) com o link ``/email/#m=<uid>`` — nada a duplicar aqui.
"""
import io
import json
import re
from datetime import datetime

from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.http import QueryDict
from django.urls import path
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from django.utils.html import escape
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from webmail import cliente
from webmail import views as web
from webmail.models import ContaEmail

from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao


def pode_entrar(user):
    # webmail/views.py ``caixa``: só @login_required; base.html mostra "E-mail" a todo logado.
    return bool(user and user.is_authenticated and user.is_active)


MODULO = {'rotulo': 'E-mail', 'descricao': 'Seu e-mail institucional', 'icone': 'mail-outline',
          'cor': '#FB923C', 'pode_entrar': pode_entrar}


def api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes([permissao('email')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


# ── Rodar a view da web ────────────────────────────────────────────────────

def _rodar(request, view, metodo='GET', get=None, post=None, arquivos=None, corpo=None):
    """Roda a view de webmail/views.py com a pessoa do token. Devolve (resposta, [(nível, texto)]).

    As mensagens (django.contrib.messages) vão para um armazenamento só desta chamada, como em
    mercadinho.py — não sobram para a próxima tela da web.
    """
    dj = request._request
    dj.user = request.user
    dj.method = metodo
    consulta = QueryDict(mutable=True)
    for chave, valor in (get or {}).items():
        if valor is not None:
            consulta[chave] = str(valor)
    dj.GET = consulta
    formulario = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if isinstance(valor, (list, tuple)):
            formulario.setlist(chave, ['' if v is None else str(v) for v in valor])
        elif valor is not None:
            formulario[chave] = str(valor)
    dj.POST = formulario
    enviados = MultiValueDict()
    for chave, lista in (arquivos or {}).items():
        if lista:
            enviados.setlist(chave, list(lista))
    dj._files = enviados
    if corpo is not None:
        dj._body = json.dumps(corpo).encode()           # api_acao lê request.body (JSON)
    dj.META.pop('HTTP_X_REQUESTED_WITH', None)
    original = getattr(dj, '_messages', None)
    dj._messages = CookieStorage(dj)
    try:
        resposta = view(dj)
        avisos = [(m.level_tag, str(m)) for m in get_messages(dj)]
    finally:
        if original is None:
            del dj._messages
        else:
            dj._messages = original
    return resposta, avisos


def _conteudo(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except ValueError:
        return {}


def _responder(resposta, extra=None):
    """JsonResponse da web → resposta do app. Senha recusada/sem conta: 409 + reconectar."""
    dados = _conteudo(resposta)
    if resposta.status_code == 200 and dados.get('ok'):
        dados.pop('ok', None)
        if extra:
            dados.update(extra(dados) or {})
        return Response(dados)
    if dados.get('reconectar'):
        return _erro(dados.get('erro') or 'Conecte seu e-mail.', status.HTTP_409_CONFLICT, reconectar=True)
    codigo = resposta.status_code if 400 <= resposta.status_code < 600 else 400
    return _erro(dados.get('erro') or 'Não foi possível falar com o servidor de e-mail agora.', codigo)


def _conta_ou_409(request):
    conta = web._conta(request)
    if conta is None or conta.senha_recusada:
        return None, _erro('Conecte seu e-mail.', status.HTTP_409_CONFLICT, reconectar=True)
    return conta, None


def _no_servidor(conta, funcao):
    """cliente.executar com o mesmo tratamento de erro da web (webmail/views.py ``_erro``)."""
    try:
        return cliente.executar(conta, funcao), None
    except cliente.ErroEmail as exc:
        return None, _responder(web._erro(exc, conta))


# ── Conta ──────────────────────────────────────────────────────────────────

def _estado(request):
    conta = web._conta(request)
    dominios = web._dominios()
    user = request.user
    saida = {
        'conectado': bool(conta and not conta.senha_recusada),
        'dominio': (dominios or [''])[0],
        'dominios': dominios,
        'conta': None,
        # Mais de um e-mail por pessoa (webmail 08/12/2026): a lista para trocar no topo da caixa.
        'contas': [{'id': c.pk, 'email': c.email, 'em_uso': bool(conta and c.pk == conta.pk),
                    'senha_recusada': c.senha_recusada} for c in web._contas(request)],
    }
    if conta is not None:
        saida['conta'] = {
            'id': conta.pk,
            'email': conta.email,
            'nome_exibicao': conta.nome_exibicao,
            'assinatura': conta.assinatura,
            'assinatura_padrao': web._assinatura_padrao(user, conta),
            'avisar_novos': conta.avisar_novos,
            'senha_recusada': conta.senha_recusada,
            # Para o formulário da assinatura padrão (webmail.js, "assinatura padrão da Rede Confiança").
            'nome': user.get_full_name() or conta.remetente or user.username,
            'cargo': getattr(user, 'job_title', '') or '',
        }
    return saida


@api(['GET'])
def estado(request):
    return Response(_estado(request))


@api(['POST'])
def conectar(request):
    email = str(request.data.get('email') or '').strip()
    senha = str(request.data.get('senha') or '')
    resposta, avisos = _rodar(request, web.conectar, 'POST', post={'email': email, 'senha': senha})
    erro = next((texto for nivel, texto in avisos if nivel == 'error'), None)
    if erro:
        return _erro(erro)
    if not _estado(request)['conectado']:
        return _erro('Não foi possível conectar agora.')
    return Response({**_estado(request), 'mensagem': next((t for n, t in avisos if n == 'success'), '')})


@api(['POST'])
def desconectar(request):
    """POST {conta?} — sem ``conta``, a aberta (webmail/views.py ``desconectar``: apaga só essa e a caixa
    passa para a outra ligada)."""
    conta = request.data.get('conta')
    _resposta, avisos = _rodar(request, web.desconectar, 'POST', post={'conta': conta} if conta else None)
    return Response({**_estado(request), 'mensagem': next((t for n, t in avisos if n == 'success'), '')})


@api(['POST'])
def trocar(request):
    """POST {conta} — troca a caixa para outro e-mail já ligado (o nome no topo da caixa na web)."""
    _resposta, avisos = _rodar(request, web.trocar, 'POST', post={'conta': request.data.get('conta') or ''})
    erro = next((texto for nivel, texto in avisos if nivel == 'error'), None)
    if erro:
        return _erro(erro)
    return Response(_estado(request))


@api(['POST'])
def preferencias(request):
    conta = web._conta(request)
    if conta is None:
        return _erro('Conecte seu e-mail.', status.HTTP_409_CONFLICT, reconectar=True)
    d = request.data
    # A view da web grava nome e assinatura sempre: o que o app não mandou fica como está.
    post = {
        'nome_exibicao': d.get('nome_exibicao') if 'nome_exibicao' in d else conta.nome_exibicao,
        'assinatura': d.get('assinatura') if 'assinatura' in d else conta.assinatura,
    }
    if 'avisar_novos' in d:
        valor = d.get('avisar_novos')
        post['avisar_novos'] = '1' if (valor is True or str(valor).lower() in ('1', 'true', 'on', 'sim')) else '0'
    resposta, _ = _rodar(request, web.preferencias, 'POST', post=post)
    return _responder(resposta, extra=lambda _d: {'estado': _estado(request)})


@api(['GET'])
def assinatura(request):
    g = request.query_params
    resposta, _ = _rodar(request, web.assinatura, get={k: g.get(k, '') for k in ('nome', 'cargo', 'telefone')})
    return _responder(resposta)


# ── Caixa ──────────────────────────────────────────────────────────────────

@api(['GET'])
def pastas(request):
    return _responder(_rodar(request, web.api_pastas)[0])


@api(['POST'])
def criar_pasta(request):
    """POST {nome, pai?} — ``pai`` = id da pasta-mãe (subpasta, webmail 09/12/2026)."""
    post = {'nome': str(request.data.get('nome') or ''), 'pai': str(request.data.get('pai') or '')}
    return _responder(_rodar(request, web.api_criar_pasta, 'POST', post=post)[0])


def _pasta_post(request, view, *campos):
    post = {c: str(request.data.get(c) if request.data.get(c) is not None else '') for c in ('pasta',) + campos}
    return _responder(_rodar(request, view, 'POST', post=post)[0])


@api(['POST'])
def renomear_pasta(request):
    """POST {pasta, nome} — regras e configuração seguem a pasta (e as subpastas)."""
    return _pasta_post(request, web.api_renomear_pasta, 'nome')


@api(['POST'])
def apagar_pasta(request):
    """POST {pasta} — só vazia; as do sistema ficam protegidas."""
    return _pasta_post(request, web.api_apagar_pasta)


@api(['POST'])
def mover_pasta(request):
    """POST {pasta, pai} — ``pai`` vazio = primeiro nível."""
    return _pasta_post(request, web.api_mover_pasta, 'pai')


@api(['POST'])
def configurar_pasta(request):
    """POST {pasta, cor, contador (nao_lidas|total|nenhum), escondida} — o "Configurar" da pasta."""
    d = request.data
    post = {'pasta': str(d.get('pasta') or ''), 'cor': str(d.get('cor') or ''),
            'contador': str(d.get('contador') or 'nao_lidas'), 'escondida': '1' if _sim(d.get('escondida')) else '0'}
    return _responder(_rodar(request, web.api_config_pasta, 'POST', post=post)[0])


@api(['POST'])
def ordenar_pasta(request):
    """POST {pasta, direcao: subir|descer} — entre as irmãs (as do sistema ficam onde estão)."""
    return _pasta_post(request, web.api_ordenar_pasta, 'direcao')


# ── Regras (e-mails deste endereço ou domínio vão sempre para a pasta X) ──

@api(['GET'])
def regras(request):
    return _responder(_rodar(request, web.api_regras)[0])


@api(['POST'])
def regra_salvar(request):
    """POST {id?, remetente, assunto?, pasta, ativa?, aplicar?}; só {id, ativa} liga/desliga."""
    d = request.data
    post = {}
    if d.get('id'):
        post['id'] = str(d.get('id'))
    for campo in ('remetente', 'assunto', 'pasta'):
        if campo in d:
            post[campo] = str(d.get(campo) or '')
    if 'ativa' in d:
        post['ativa'] = '1' if _sim(d.get('ativa')) else '0'
    if _sim(d.get('aplicar')):
        post['aplicar'] = '1'
    return _responder(_rodar(request, web.api_regra_salvar, 'POST', post=post)[0])


@api(['POST'])
def regra_apagar(request):
    return _responder(_rodar(request, web.api_regra_apagar, 'POST', post={'id': str(request.data.get('id') or '')})[0])


@api(['POST'])
def regras_aplicar(request):
    """POST {id?} — "Aplicar agora" ao que já está na caixa de entrada (todas as ativas ou só uma)."""
    post = {'id': str(request.data.get('id'))} if request.data.get('id') else {}
    return _responder(_rodar(request, web.api_regras_aplicar, 'POST', post=post)[0])


@api(['GET'])
def lista(request):
    g = request.query_params
    resposta, _ = _rodar(request, web.api_lista, get={k: g.get(k) for k in ('pasta', 'pagina', 'busca', 'filtro', 'texto')})
    return _responder(resposta, extra=lambda d: {'tem_mais': d.get('pagina', 1) < d.get('paginas', 1)})


@api(['GET'])
def busca_texto(request):
    g = request.query_params
    if g.get('pasta') == cliente.TODAS:
        # A busca em todas as pastas (webmail 09/12/2026) olha assunto, remetente e destinatários;
        # o texto só na busca de uma pasta ("Só em <pasta>").
        return Response({'estado': 'pronto', 'total': 0})
    resposta, _ = _rodar(request, web.api_busca_texto, get={k: g.get(k) for k in ('pasta', 'busca', 'filtro')})
    return _responder(resposta)


def _prefixo(assunto, p):
    """O ``prefixo`` do webmail.js: 'Re: ' / 'Enc: ' sem repetir nem empilhar."""
    assunto = assunto or ''
    if re.match(rf'^{p}\s*:', assunto, re.I):
        return assunto
    return f'{p}: ' + re.sub(rf'^({p}|re|res|enc|fwd|fw)\s*:\s*', '', assunto, flags=re.I)


def _respostas(m, eu):
    """Quem vai em Responder / Responder a todos — o ``responder`` do webmail.js."""
    eu = (eu or '').lower()
    para = m.get('responder_para') or [m.get('de') or {}]
    para = [p for p in para if p.get('email')]
    ja = {p['email'].lower() for p in para}
    cc, vistos = [], set()
    for p in (m.get('para') or []) + (m.get('cc') or []):
        e = (p.get('email') or '').lower()
        if e and e != eu and e not in ja and e not in vistos:
            vistos.add(e)
            cc.append(p)
    so_eu = [p for p in para if p['email'].lower() != eu or len(para) == 1]
    return {
        'responder': {'para': so_eu, 'cc': [], 'assunto': _prefixo(m.get('assunto'), 'Re')},
        'responder_todos': {'para': so_eu, 'cc': cc, 'assunto': _prefixo(m.get('assunto'), 'Re')},
        'encaminhar': {'para': [], 'cc': [], 'assunto': _prefixo(m.get('assunto'), 'Enc')},
    }


def _id_anexo(pasta, uid, secao, conta=None):
    # A conta vai junto: com mais de um e-mail ligado, o link segue valendo para a caixa de onde saiu.
    return json.dumps([pasta, int(uid), secao or ''] + ([conta.pk] if conta is not None else []))


@api(['GET'])
def mensagem(request):
    g = request.query_params
    pasta = g.get('pasta') or 'INBOX'
    resposta, _ = _rodar(request, web.api_mensagem, get={'pasta': pasta, 'uid': g.get('uid'), 'imagens': g.get('imagens')})

    def completar(d):
        m = d.get('mensagem') or {}
        m.pop('citacao', None)          # só a web usa (o app cita no servidor, em ``enviar``)
        conta = web._conta(request)
        for a in m.get('anexos') or []:
            a['link'] = link(request, 'email_anexo', _id_anexo(pasta, m.get('uid'), a.get('secao'), conta))
        m['original'] = link(request, 'email_anexo', _id_anexo(pasta, m.get('uid'), '', conta))
        m['respostas'] = _respostas(m, conta.email if conta else '')
        return {'mensagem': m}
    return _responder(resposta, extra=completar)


@api(['POST'])
def acao(request):
    d = request.data
    uids = d.get('uids') or []
    if not isinstance(uids, (list, tuple)):
        uids = [uids]
    corpo = {'pasta': d.get('pasta') or 'INBOX', 'uids': list(uids), 'acao': d.get('acao') or '',
             'destino': d.get('destino') or ''}
    return _responder(_rodar(request, web.api_acao, 'POST', corpo=corpo)[0])


@api(['GET'])
def conversa(request):
    g = request.query_params
    return _responder(_rodar(request, web.api_conversa, get={'pasta': g.get('pasta'), 'uid': g.get('uid')})[0])


@api(['GET'])
def resumo(request):
    return _responder(_rodar(request, web.api_resumo)[0])


@api(['GET'])
def novidades(request):
    return _responder(_rodar(request, web.api_novidades)[0])


@api(['GET'])
def contador(request):
    """A bolinha de não lidas (webmail/views.py ``api_contador``: cache de 90 s, trava de recusa)."""
    dados = _conteudo(_rodar(request, web.api_contador)[0])
    return Response({'nao_lidas': dados.get('nao_lidas'), 'conectado': dados.get('conectado', True)})


@api(['GET'])
def contatos(request):
    return _responder(_rodar(request, web.api_contatos, get={'q': request.query_params.get('q', '')})[0])


# ── Escrever ───────────────────────────────────────────────────────────────

MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
DIAS = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo']


def _data_longa(iso):
    """O ``dataLonga`` do webmail.js: 'segunda, 9 de out. de 2026, 14:03'."""
    if not iso:
        return ''
    try:
        d = timezone.localtime(datetime.fromisoformat(iso))
    except (ValueError, TypeError):
        return ''
    return f'{DIAS[d.weekday()]}, {d.day} de {MESES[d.month - 1]}. de {d.year}, {d:%H:%M}'


def _nome_de(p):
    p = p or {}
    return p.get('nome') or p.get('email') or '(sem remetente)'


def _texto_para_html(texto):
    texto = (texto or '').replace('\r\n', '\n').strip('\n')
    if not texto.strip():
        return '<p><br></p>'
    return ''.join(f'<p>{escape(par).replace(chr(10), "<br>")}</p>' for par in re.split(r'\n{2,}', texto))


def _bloco_assinatura(request, conta):
    # webmail.js ``blocoAssinatura``: a da pessoa ou, sem ela, a padrão da Rede Confiança.
    a = conta.assinatura or web._assinatura_padrao(request.user, conta)
    return f'<div class="wm-assinatura"><p>--</p>{a}</div>' if a else ''


def _citacao(m):
    # webmail.js ``citacao``.
    de = m.get('de') or {}
    return (f'<div class="wm-citacao-original"><p>Em {escape(_data_longa(m.get("data")))}, {escape(_nome_de(de))} '
            f'&lt;{escape(de.get("email") or "")}&gt; escreveu:</p><blockquote>{m.get("citacao") or ""}</blockquote></div>')


def _cabecalho_encaminhada(m):
    # webmail.js ``encaminhar``.
    de = m.get('de') or {}
    para = ', '.join(p.get('email') or '' for p in m.get('para') or [])
    return (f'<div class="wm-citacao-original"><p>---------- Mensagem encaminhada ----------<br>'
            f'De: {escape(_nome_de(de))} &lt;{escape(de.get("email") or "")}&gt;<br>'
            f'Data: {escape(_data_longa(m.get("data")))}<br>Assunto: {escape(m.get("assunto") or "")}<br>'
            f'Para: {escape(para)}</p><br>{m.get("citacao") or ""}</div>')


def _lista(request, chave):
    d = request.data
    if hasattr(d, 'getlist'):
        valores = d.getlist(chave) or d.getlist(f'{chave}[]')
        if len(valores) == 1 and isinstance(valores[0], str) and valores[0].startswith('['):
            try:
                valores = json.loads(valores[0])
            except ValueError:
                pass
    else:
        valores = d.get(chave) or []
        if not isinstance(valores, (list, tuple)):
            valores = [valores]
    return [str(v) for v in valores if v is not None]


def _sim(valor):
    return valor is True or str(valor or '').strip().lower() in ('1', 'true', 'on', 'sim')


def _montar_envio(request, conta):
    """O formulário que o compor da web manda (webmail.js ``montarForm``), feito do texto do app.

    ``modo``: novo | responder | responder_todos | encaminhar. Responder cita a mensagem e manda
    In-Reply-To/References; encaminhar leva os anexos dela (``encaminhar_anexo``: os escolhidos;
    nenhum = '__nenhum__', como a web).
    """
    d = request.data
    modo = str(d.get('modo') or 'novo')
    corpo = _texto_para_html(d.get('texto'))
    if _sim(d.get('assinatura', '1')):
        corpo += _bloco_assinatura(request, conta)
    post = {k: str(d.get(k) or '') for k in ('para', 'cc', 'cco', 'assunto')}
    if d.get('rascunho_uid'):
        post['rascunho_uid'] = str(d.get('rascunho_uid'))
    if modo in ('responder', 'responder_todos', 'encaminhar'):
        pasta, uid = str(d.get('pasta') or 'INBOX'), web._int(d.get('uid'), 0)
        if not uid:
            return None, _erro('Mensagem inválida.')
        original, falha = _no_servidor(conta, lambda s: cliente.ler(s, pasta, uid, imagens=True))
        if falha is not None:
            return None, falha
        if modo == 'encaminhar':
            corpo += _cabecalho_encaminhada(original)
            post.update({'encaminhar_pasta': pasta, 'encaminhar_uid': str(uid)})
            post['encaminhar_anexo'] = _lista(request, 'encaminhar_anexo') or ['__nenhum__']
        else:
            corpo += _citacao(original)
            post.update({'responde_a': original.get('message_id') or '', 'referencias': original.get('references') or '',
                         'respondida_pasta': pasta, 'respondida_uid': str(uid)})
    post['corpo'] = corpo
    return post, None


@api(['POST'])
def enviar(request):
    conta, falta = _conta_ou_409(request)
    if falta is not None:
        return falta
    post, falha = _montar_envio(request, conta)
    if falha is not None:
        return falha
    anexos = request.FILES.getlist('anexos') if hasattr(request, 'FILES') else []
    resposta, _ = _rodar(request, web.api_enviar, 'POST', post=post, arquivos={'anexos': anexos})
    return _responder(resposta)


@api(['POST'])
def rascunho(request):
    conta, falta = _conta_ou_409(request)
    if falta is not None:
        return falta
    post, falha = _montar_envio(request, conta)
    if falha is not None:
        return falha
    anexos = request.FILES.getlist('anexos') if hasattr(request, 'FILES') else []
    resposta, _ = _rodar(request, web.api_rascunho, 'POST', post=post, arquivos={'anexos': anexos})
    return _responder(resposta)


# ── Anexo e original (.eml) por link assinado ──────────────────────────────

def _tipo_seguro(mime):
    """Como o ``_baixar`` da web: só imagem (sem SVG), PDF e texto puro abrem; o resto vai como
    arquivo (o link é servido pelo endereço do portal — HTML de e-mail nunca roda lá)."""
    mime = (mime or '').lower()
    if (mime.startswith('image/') and mime != 'image/svg+xml') or mime == 'application/pdf':
        return mime
    if mime in ('text/plain', 'message/rfc822'):
        return 'text/plain; charset=utf-8'
    return 'application/octet-stream'


@registrar('email_anexo')
def _arquivo(user, obj_id):
    pasta, uid, secao, *resto = json.loads(obj_id)
    if not pode_entrar(user):
        raise PermissionError
    contas = ContaEmail.objects.filter(usuario=user, senha_recusada=False).select_related('usuario')
    if resto:
        contas = contas.filter(pk=resto[0])
    conta = contas.first()
    if conta is None:
        raise PermissionError
    try:
        if secao:
            nome, mime, dado = cliente.executar(conta, lambda s: cliente.anexo(s, pasta, int(uid), secao))
        else:
            nome, mime = f'mensagem-{int(uid)}.eml', 'message/rfc822'
            dado = cliente.executar(conta, lambda s: cliente.original(s, pasta, int(uid)))
    except cliente.SenhaRecusada as exc:
        web._erro(exc, conta)           # marca a conta e para de tentar (fail2ban da VPS)
        raise
    return io.BytesIO(dado), nome, _tipo_seguro(mime)


urlpatterns = [
    path('', estado, name='m_email'),
    path('conectar/', conectar, name='m_email_conectar'),
    path('desconectar/', desconectar, name='m_email_desconectar'),
    path('preferencias/', preferencias, name='m_email_preferencias'),
    path('assinatura/', assinatura, name='m_email_assinatura'),
    path('pastas/', pastas, name='m_email_pastas'),
    path('trocar/', trocar, name='m_email_trocar'),
    path('pastas/criar/', criar_pasta, name='m_email_criar_pasta'),
    path('pastas/renomear/', renomear_pasta, name='m_email_renomear_pasta'),
    path('pastas/apagar/', apagar_pasta, name='m_email_apagar_pasta'),
    path('pastas/mover/', mover_pasta, name='m_email_mover_pasta'),
    path('pastas/configurar/', configurar_pasta, name='m_email_configurar_pasta'),
    path('pastas/ordenar/', ordenar_pasta, name='m_email_ordenar_pasta'),
    path('regras/', regras, name='m_email_regras'),
    path('regras/salvar/', regra_salvar, name='m_email_regra_salvar'),
    path('regras/apagar/', regra_apagar, name='m_email_regra_apagar'),
    path('regras/aplicar/', regras_aplicar, name='m_email_regras_aplicar'),
    path('lista/', lista, name='m_email_lista'),
    path('busca-texto/', busca_texto, name='m_email_busca_texto'),
    path('mensagem/', mensagem, name='m_email_mensagem'),
    path('acao/', acao, name='m_email_acao'),
    path('conversa/', conversa, name='m_email_conversa'),
    path('resumo/', resumo, name='m_email_resumo'),
    path('novidades/', novidades, name='m_email_novidades'),
    path('contador/', contador, name='m_email_contador'),
    path('contatos/', contatos, name='m_email_contatos'),
    path('enviar/', enviar, name='m_email_enviar'),
    path('rascunho/', rascunho, name='m_email_rascunho'),
]
