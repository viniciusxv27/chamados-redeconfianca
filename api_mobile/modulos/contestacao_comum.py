"""Contestação no app — o que todos os ``contestacao*.py`` usam.

A regra de cada ação do /contestacao/ está dentro da view web (permissão, janela de 3 dias,
trava do envio, histórico). O app roda a PRÓPRIA view com a pessoa do token e lê o que ela
devolve (JSON, mensagens, redirect). As mensagens vão para um armazenamento só desta chamada
(não sobram para a próxima tela da web) — o mesmo cuidado de ``mercadinho._chamar_web``.
"""
import json

from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.http import QueryDict
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .. import dados
from ..arquivos import link
from ..autenticacao import TokenMobileAuthentication
from . import permissao

CHAVE = 'contestacao'


def api(metodos=('GET',)):
    """Endpoint do módulo: token do app, gate do /contestacao/ e JSON/formulário/arquivo."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes([permissao(CHAVE)])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def chamar(request, view, *args, post=None, arquivos=None, get=None, corpo_json=None, metodo='POST'):
    """Roda a view web com a pessoa do token. Devolve (resposta, [(nível, texto)]).

    ``post``: campos do formulário; ``arquivos``: {campo: UploadedFile}; ``get``: querystring;
    ``corpo_json``: corpo JSON (as views do carrinho leem ``request.body``).
    """
    dj = request._request
    dj.user = request.user
    dj.method = metodo
    form = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if isinstance(valor, (list, tuple)):
            form.setlist(chave, ['' if v is None else str(v) for v in valor])
        else:
            form[chave] = '' if valor is None else str(valor)
    dj.POST = form
    enviados = MultiValueDict()
    for chave, arquivo in (arquivos or {}).items():
        if arquivo is not None:
            enviados.setlist(chave, [arquivo])
    dj._files = enviados
    consulta = QueryDict(mutable=True)
    for chave, valor in (get or {}).items():
        consulta[chave] = '' if valor is None else str(valor)
    dj.GET = consulta
    if corpo_json is not None:
        dj._body = json.dumps(corpo_json).encode('utf-8')
        dj.META['CONTENT_TYPE'] = 'application/json'
        dj.content_type = 'application/json'
    else:
        dj._body = b''
        dj.content_type = 'multipart/form-data' if enviados else 'application/x-www-form-urlencoded'
    original = getattr(dj, '_messages', None)
    dj._messages = CookieStorage(dj)
    try:
        resposta = view(dj, *args)
        avisos = [(m.level_tag, str(m)) for m in get_messages(dj)]
    finally:
        if original is None:
            del dj._messages
        else:
            dj._messages = original
    return resposta, avisos


def json_de(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except ValueError:
        return {}


def resposta_json(resposta, conteudo=None, **extra):
    """Repassa o JSON da view web (``{success|ok, error|erro}``) no formato do app."""
    conteudo = json_de(resposta) if conteudo is None else conteudo
    certo = resposta.status_code == 200 and (conteudo.get('success') or conteudo.get('ok'))
    if certo:
        conteudo.update(extra)
        return Response(conteudo)
    mensagem = conteudo.get('error') or conteudo.get('erro') or 'Não foi possível concluir agora.'
    codigo = resposta.status_code if resposta.status_code >= 400 else 400
    return Response({**conteudo, 'erro': mensagem}, status=codigo)


def resposta_mensagens(resposta, avisos, padrao='Feito.', **extra):
    """View web que responde com messages + redirect: erro → 400; aviso/info sem sucesso → 409."""
    erros = [t for n, t in avisos if n == 'error']
    if erros:
        return erro(erros[0], **extra)
    sucessos = [t for n, t in avisos if n == 'success']
    if sucessos:
        return Response({'mensagem': sucessos[0], **extra})
    outros = [t for n, t in avisos if n in ('warning', 'info')]
    if outros:
        return erro(outros[0], status.HTTP_409_CONFLICT, **extra)
    if resposta.status_code >= 400:
        return erro('Não foi possível concluir agora.', resposta.status_code, **extra)
    return Response({'mensagem': padrao, **extra})


# ── Formatos ──────────────────────────────────────────────────────────────────

def num(valor):
    return None if valor is None else float(valor)


def nome(user):
    if user is None:
        return None
    return user.get_full_name() or getattr(user, 'username', '') or user.email


def pessoa_curta(user):
    return {'id': user.pk, 'nome': nome(user)} if user else None


def venda_basica(e):
    """Os campos da venda (ExclusionRecord) que a tela da web mostra (exclusion_list.html)."""
    return {
        'id': e.pk,
        'filial': e.filial or '',
        'vendedor': e.vendedor or '',
        'cliente': e.nome_cliente or '',
        'cpf_cnpj': e.cpf_cnpj or '',
        'pilar': e.pilar or '',
        'plano': e.plano_produto or '',
        'receita': num(e.receita),
        'recebido': num(getattr(e, 'recebido', None)),
        'data_venda': e.data_venda or '',
        'numero_venda': e.numero_venda or '',
        'numero_acesso': e.numero_acesso or '',
        'imei': e.imei or '',
        'gerente': e.gerente or '',
        'coordenacao': e.coordenacao or '',
        'observacao': e.observacao or '',
        'tipo': e.record_type,
    }


def janela(estado):
    """``_get_sync_window_state`` (contestacao/views.py:569) em JSON."""
    lib = estado.get('liberacao')
    return {
        'tem_sincronizacao': estado['has_sync'],
        'bloqueada': estado['is_blocked'],
        'expirada': estado['is_expired'],
        'ultima_sincronizacao': dados.iso(estado['last_sync_at']),
        'prazo': dados.iso(estado['sync_deadline_at']),
        'restante_segundos': estado['remaining_seconds'],
        'restante': estado['remaining_label'],
        'liberacao_avulsa': ({'setor': lib.setor.name if lib.setor_id else '', 'prazo': dados.iso(lib.prazo),
                              'motivo': lib.motivo or ''} if lib else None),
    }


def contestacao(request, c, de_acordo_meu=False, completo=False):
    """Uma contestação (``Contestation``) para a lista e o detalhe."""
    e = c.exclusion
    saida = {
        'id': c.pk,
        'status': c.status,
        'status_rotulo': c.get_status_display(),
        'pagamento': c.payment_status,
        'pagamento_rotulo': c.get_payment_status_display(),
        'modo_aprovacao': c.approval_mode or '',
        'modo_aprovacao_rotulo': c.get_approval_mode_display() if c.approval_mode else '',
        'motivo': c.reason or '',
        'criada_em': dados.iso(c.created_at),
        'atualizada_em': dados.iso(c.updated_at),
        'solicitante': pessoa_curta(c.requester),
        'venda': venda_basica(e),
        'anexo_errado': c.attachment_wrong,
        'tem_anexo': bool(c.attachment),
        'parecer': c.review_notes or '',
        'analisada_por': pessoa_curta(c.reviewed_by) if c.reviewed_by_id else None,
        'analisada_em': dados.iso(c.reviewed_at),
        # Rejeitada e ainda sem o de acordo do gerente (o filtro "awaiting_manager" da gestão).
        'aguardando_gerente': c.status == 'rejected' and c.confirmed_by_id is None,
        'de_acordo_meu': bool(de_acordo_meu),
        'valor_editado': c.sale_value_was_edited,
        'valor_original': num(c.sale_value_original),
    }
    if completo:
        saida.update({
            'preenchido_por': pessoa_curta(c.preenchido_por) if c.preenchido_por_id else None,
            'enviado_por': pessoa_curta(c.enviado_por) if c.enviado_por_id else None,
            'anexo': link(request, 'contestacao', f'c{c.pk}') if c.attachment else None,
            'anexo_nome': c.attachment.name.split('/')[-1] if c.attachment else None,
            'anexo_parecer': link(request, 'contestacao', f'r{c.pk}') if c.review_attachment else None,
            'anexo_parecer_nome': c.review_attachment.name.split('/')[-1] if c.review_attachment else None,
            'confirmada_por': pessoa_curta(c.confirmed_by) if c.confirmed_by_id else None,
            'confirmada_em': dados.iso(c.confirmed_at),
            'observacao_confirmacao': c.confirmation_notes or '',
            'paga_em': dados.iso(c.paid_at),
            'valor_editado_por': pessoa_curta(c.sale_value_edited_by) if c.sale_value_edited_by_id else None,
            'valor_editado_em': dados.iso(c.sale_value_edited_at),
        })
    return saida


def historico(h):
    return {
        'id': h.pk,
        'acao': h.action,
        'acao_rotulo': h.get_action_display(),
        'pessoa': pessoa_curta(h.user) if h.user_id else None,
        'observacao': h.notes or '',
        'em': dados.iso(h.created_at),
        'contestacao': h.contestation_id,
        'venda': (venda_basica(h.contestation.exclusion)
                  if h.contestation_id and h.contestation and h.contestation.exclusion_id else None),
        'pelo_carrinho': bool((h.extra_data or {}).get('pelo_carrinho')),
    }


def hora_local(valor, formato='%d/%m %H:%M'):
    return timezone.localtime(valor).strftime(formato) if valor else ''
