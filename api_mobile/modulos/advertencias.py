"""Advertências no app (/advertencias/ da web, 08–10/12/2026).

Quem entra é a mesma regra da web (``advertencias.permissoes.pode_ver``): o SUPERADMIN e os gestores que ele
escolher (``GestorAdvertencias``); para os demais o módulo não aparece (e a API responde 403).

Tudo pelo mesmo serviço da web (``advertencias.servicos``), com as travas das views (advertencias/views.py):

- lista → ``views.lista`` (traz os chamados novos com ``servicos.sincronizar``, filtros, resumo, Excel);
- detalhe → ``views.detalhe`` (reincidência, "Advertências do colaborador", "Histórico desta advertência");
- nova / editar → ``views.nova`` / ``views.editar`` (``servicos.preencher``; cancelar só pelo botão, com motivo);
- anexar → ``views.anexar`` (documento para assinatura ou assinado; com chamado vira anexo dele);
- cancelar / reativar → ``views.cancelar`` / ``views.reativar`` (motivo obrigatório para cancelar);
- excluir de vez → ``views.excluir`` (só o SUPERADMIN, com motivo; não volta pelo chamado);
- gestores → ``views.gestores`` / ``gestor_remover`` (só o SUPERADMIN mexe na lista);
- importar → ``views.importar`` (planilha modelo: prévia primeiro, depois só as linhas marcadas).
"""
import io
import secrets
from datetime import date

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

User = get_user_model()
LIMITE_LISTA = 300
VALIDADE_PREVIA = 30 * 60


def pode_entrar(user):
    from advertencias.permissoes import pode_ver
    return pode_ver(user)


MODULO = {'rotulo': 'Advertências', 'descricao': 'Medidas disciplinares, documentos, reincidência e histórico',
          'icone': 'warning-outline', 'cor': '#B91C1C', 'pode_entrar': pode_entrar}

PERM = [permissao('advertencias')]


def api(*metodos):
    def decorar(view):
        view = permission_classes(PERM)(view)
        view = authentication_classes([TokenMobileAuthentication])(view)
        return api_view(list(metodos))(view)
    return decorar


def _A():
    from advertencias.models import Advertencia
    return Advertencia


def erro(texto, status=400):
    return Response({'erro': texto}, status=status)


def _nome(user):
    return (user.get_full_name() or user.email) if user else None


def _data(valor):
    try:
        return date.fromisoformat((valor or '').strip()[:10])
    except (ValueError, AttributeError):
        return None


def _sim(valor):
    return str(valor).lower() in ('1', 'true', 'on', 'sim')


def _corpo(request):
    """O corpo (JSON ou multipart) como dict de texto, no formato do POST da web."""
    d = request.data
    if hasattr(d, 'lists'):
        return {k: (v[-1] if v else '') for k, v in d.lists() if not hasattr(v[-1] if v else '', 'read')}
    return {k: ('1' if v is True else '' if v in (False, None) else str(v)) for k, v in dict(d or {}).items()}


# ── Serialização ─────────────────────────────────────────────────────────────

def _opcoes():
    A = _A()
    return {'motivos': [{'valor': v, 'rotulo': r} for v, r in A.MOTIVOS],
            'status': [{'valor': v, 'rotulo': r} for v, r in A.STATUS],
            'tipos': [{'valor': v, 'rotulo': r} for v, r in A.TIPOS]}


def _arquivo(request, adv, tipo):
    tem = adv.tem_documento if tipo == 'documento' else adv.tem_assinado
    if not tem:
        return None
    _url, nome = adv.documento if tipo == 'documento' else adv.assinado
    return {'nome': nome or tipo, 'url': link(request, 'advertencias_arquivo', f'{adv.pk}:{tipo}')}


def _resumo(request, a):
    return {
        'id': a.pk, 'nome': a.nome, 'colaborador_id': a.colaborador_id, 'loja': a.loja or None,
        'filial': a.filial or None, 'motivo': a.motivo, 'motivo_texto': a.motivo_texto, 'tipo': a.tipo,
        'tipo_nome': a.get_tipo_display(), 'status': a.status, 'status_nome': a.get_status_display(),
        'data_ocorrencia': dados.iso(a.data_ocorrencia), 'data_prevista': dados.iso(a.data_prevista),
        'solicitada_em': dados.iso(a.solicitada_em), 'origem': a.origem, 'origem_nome': a.get_origem_display(),
        'chamado': a.ticket_id, 'numero': getattr(a, 'numero', 1), 'reincidente': bool(getattr(a, 'reincidente', False)),
        'mesmo_motivo': bool(getattr(a, 'mesmo_motivo', False)),
        'tem_documento': a.tem_documento, 'tem_assinado': a.tem_assinado,
    }


def _detalhe(request, adv):
    from advertencias import servicos
    from advertencias.permissoes import e_superadmin
    A = _A()
    servicos.marcar_reincidencia([adv])
    historico = servicos.historico_do_colaborador(adv)
    servicos.marcar_reincidencia(historico)
    cancelada = adv.status == A.CANCELADA
    return {
        **_resumo(request, adv),
        'colaborador': dados.pessoa(request, adv.colaborador) if adv.colaborador_id else None,
        'colaborador_nome': adv.colaborador_nome or None, 'loja_informada': adv.loja_informada or None,
        'motivo_outro': adv.motivo_outro or None, 'relato': adv.relato or None,
        'verbal_anterior': adv.verbal_anterior, 'verbal_data': dados.iso(adv.verbal_data),
        'verbal_obs': adv.verbal_obs or None, 'observacao': adv.observacao or None,
        'solicitante': _nome(adv.solicitante) or adv.solicitante_nome or None,
        'chamado_titulo': adv.ticket.title if adv.ticket_id else None,
        'documento': _arquivo(request, adv, 'documento'), 'assinado': _arquivo(request, adv, 'assinado'),
        'cancelada_por': _nome(adv.cancelada_por), 'cancelada_em': dados.iso(adv.cancelada_em),
        'motivo_cancelamento': adv.motivo_cancelamento or None,
        'anteriores': len(getattr(adv, 'anteriores', [])),
        'historico_colaborador': [_resumo(request, h) for h in historico],
        'eventos': [{'id': e.pk, 'acao': e.acao, 'acao_nome': e.get_acao_display(), 'autor': _nome(e.autor),
                     'texto': e.texto or None, 'alteracoes': e.alteracoes or [], 'em': dados.iso(e.em)}
                    for e in adv.eventos.select_related('autor')],
        # Ações, com as travas das views: cancelar só pelo botão (com motivo); cancelada não recebe anexo.
        'pode_editar': True, 'pode_anexar': not cancelada, 'pode_cancelar': not cancelada, 'pode_reativar': cancelada,
        'e_superadmin': e_superadmin(request.user), 'pode_excluir': e_superadmin(request.user),
        'url_web': f'/advertencias/{adv.pk}/',
    }


def _carregar(pk):
    return get_object_or_404(_A().objects.select_related(
        'colaborador', 'colaborador__sector', 'ticket', 'solicitante', 'documento_anexo', 'assinado_anexo',
        'cancelada_por'), pk=pk)


# ── Lista ────────────────────────────────────────────────────────────────────

def _filtrar(params):
    """O mesmo filtro de views._filtrar (status, motivo, período, busca, loja e reincidente)."""
    from advertencias import servicos
    A = _A()
    qs = A.objects.select_related('colaborador', 'colaborador__sector', 'ticket', 'solicitante',
                                  'documento_anexo', 'assinado_anexo')
    if params.get('status') in dict(A.STATUS):
        qs = qs.filter(status=params['status'])
    if params.get('motivo') in dict(A.MOTIVOS):
        qs = qs.filter(motivo=params['motivo'])
    de, ate = _data(params.get('de')), _data(params.get('ate'))
    if de:
        qs = qs.filter(solicitada_em__date__gte=de)
    if ate:
        qs = qs.filter(solicitada_em__date__lte=ate)
    lista = list(qs)
    busca = servicos.sem_acento(params.get('q') or '').lower().strip()
    if busca:
        lista = [a for a in lista if busca in servicos.sem_acento(
            f'{a.nome} {a.loja} {a.filial} {a.motivo_texto} {a.ticket_id or ""}').lower()]
    loja = (params.get('loja') or '').strip()
    if loja:
        lista = [a for a in lista if a.loja == loja]
    servicos.marcar_reincidencia(lista)
    if params.get('reincidente') == '1':
        lista = [a for a in lista if a.reincidente]
    return lista


_FILTROS = ('q', 'status', 'motivo', 'de', 'ate', 'loja', 'reincidente')


@api('GET')
def lista(request):
    import logging

    from advertencias import servicos
    from advertencias.permissoes import pode_gerir_gestores
    A = _A()
    novos = 0
    try:
        with transaction.atomic():
            novos = servicos.sincronizar()
    except Exception:  # noqa: BLE001 — a lista abre mesmo se a importação falhar (como a web)
        logging.getLogger(__name__).exception('Advertências (app): falha ao trazer os chamados')
    params = {k: request.query_params.get(k, '') for k in _FILTROS}
    advertencias = _filtrar(params)
    todas = list(A.objects.values_list('status', flat=True))
    resumo = {
        'total': len(todas), 'solicitadas': todas.count(A.SOLICITADA), 'enviadas': todas.count(A.DOCUMENTO_ENVIADO),
        'assinadas': todas.count(A.ASSINADA), 'canceladas': todas.count(A.CANCELADA),
        'reincidentes': sum(1 for a in servicos.marcar_reincidencia(
            list(A.objects.exclude(status=A.CANCELADA).only('id', 'colaborador_id', 'colaborador_nome', 'motivo',
                                                           'solicitada_em'))) if a.reincidente),
    }
    lojas = sorted({a.loja for a in A.objects.select_related('colaborador__sector') if a.loja})
    consulta = '&'.join(f'{k}={v}' for k, v in params.items() if v)
    return Response({
        'novos_do_chamado': novos, 'resumo': resumo, 'lojas': lojas, 'filtros': params, **_opcoes(),
        'resultados': [_resumo(request, a) for a in advertencias[:LIMITE_LISTA]],
        'total_filtrado': len(advertencias), 'limitado': len(advertencias) > LIMITE_LISTA,
        'excel': link(request, 'advertencias_xlsx', consulta or '-'),
        'pode_gestores': pode_gerir_gestores(request.user), 'pode_importar': True,
    })


@registrar('advertencias_xlsx')
def _excel(user, obj_id):
    """O mesmo Excel da web (views._exportar), com os filtros da lista e a trava conferida de novo."""
    from urllib.parse import parse_qsl

    from advertencias import views as web
    if not pode_entrar(user):
        raise PermissionDenied
    params = {k: '' for k in _FILTROS}
    params.update(dict(parse_qsl('' if obj_id == '-' else (obj_id or ''))))
    resposta = web._exportar(_filtrar(params))
    return (io.BytesIO(resposta.content), f'advertencias-{timezone.localdate():%Y-%m-%d}.xlsx',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@registrar('advertencias_arquivo')
def _arquivo_protegido(user, obj_id):
    """Documento para assinatura ou assinado (anexo do chamado ou arquivo da advertência), só para quem vê."""
    import mimetypes
    if not pode_entrar(user):
        raise PermissionDenied
    pk, _sep, tipo = str(obj_id).partition(':')
    adv = _A().objects.select_related('documento_anexo', 'assinado_anexo').get(pk=int(pk))
    if tipo == 'documento':
        anexo, arquivo = adv.documento_anexo, adv.documento_arquivo
    elif tipo == 'assinado':
        anexo, arquivo = adv.assinado_anexo, adv.assinado_arquivo
    else:
        raise PermissionDenied
    if anexo is not None:
        nome = anexo.original_filename or 'documento'
        return anexo.file, nome, anexo.content_type or mimetypes.guess_type(nome)[0]
    if not arquivo:
        raise PermissionDenied
    import os
    nome = os.path.basename(arquivo.name)
    return arquivo, nome, mimetypes.guess_type(nome)[0]


# ── Detalhe e ações ──────────────────────────────────────────────────────────

@api('GET')
def detalhe(request, pk):
    return Response(_detalhe(request, _carregar(pk)))


@api('GET')
def formulario(request):
    """Opções do formulário: colaboradores ativos (como views._colaboradores) e as listas."""
    incluir = request.query_params.get('incluir') or ''
    qs = User.objects.filter(is_active=True)
    if incluir.isdigit():
        qs = User.objects.filter(Q(is_active=True) | Q(pk=int(incluir)))
    return Response({
        **_opcoes(),
        'colaboradores': [{'id': u.pk, 'nome': u.get_full_name() or u.email,
                           'detalhe': (u.sector.name if u.sector_id else None)}
                          for u in qs.select_related('sector').order_by('first_name', 'last_name')],
        'hoje': timezone.localdate().isoformat(),
    })


def _validar_arquivo(arquivo):
    from advertencias import views as web
    web._validar_arquivo(arquivo)


@api('POST')
def nova(request):
    """views.nova: preenche, status (nunca Cancelada), observação, abrir chamado para o DP e os anexos."""
    from advertencias import servicos
    A = _A()
    post = _corpo(request)
    adv = A(origem='MODULO')
    try:
        with transaction.atomic():
            servicos.preencher(adv, post)
            adv.solicitante = request.user
            adv.criado_por = request.user
            adv.solicitada_em = timezone.now()
            status = post.get('status') or A.SOLICITADA
            adv.status = status if status in dict(A.STATUS) and status != A.CANCELADA else A.SOLICITADA
            adv.observacao = (post.get('observacao') or '').strip()
            if _sim(post.get('abrir_chamado')):
                servicos.abrir_chamado(adv, request.user)
            adv.save()
            servicos.registrar(adv, request.user, servicos.E.CRIADA, 'Lançada no módulo de Advertências'
                               + (f' com o chamado #{adv.ticket_id} aberto para o DP.' if adv.ticket_id else '.'))
            for tipo in ('documento', 'assinado'):
                arquivo = request.FILES.get(tipo)
                if arquivo:
                    _validar_arquivo(arquivo)
                    servicos.anexar(adv, arquivo, tipo, request.user)
    except servicos.Invalido as exc:
        return erro(str(exc))
    mensagem = (f'Advertência registrada e chamado #{adv.ticket_id} aberto para o DP.' if adv.ticket_id
                else 'Advertência registrada.')
    return Response({'ok': True, 'mensagem': mensagem, 'advertencia': _detalhe(request, _carregar(adv.pk))}, status=201)


@api('POST')
def editar(request, pk):
    """views.editar: o formulário não cancela nem reativa (só o botão, com motivo); mudança vai ao histórico."""
    from advertencias import servicos
    A = _A()
    adv = _carregar(pk)
    post = _corpo(request)
    try:
        with transaction.atomic():
            antes = servicos.foto(adv)
            servicos.preencher(adv, post)
            status = post.get('status')
            if status in dict(A.STATUS) and A.CANCELADA not in (status, adv.status):
                adv.status = status
            adv.observacao = (post.get('observacao') or '').strip()
            adv.save()
            mudou = servicos.diferencas(adv, antes)
            if mudou:
                servicos.registrar(adv, request.user, servicos.E.EDITADA, '', mudou)
    except servicos.Invalido as exc:
        return erro(str(exc))
    return Response({'ok': True, 'mensagem': 'Advertência atualizada.', 'advertencia': _detalhe(request, _carregar(pk))})


@api('POST')
def anexar(request, pk):
    from advertencias import servicos
    adv = _carregar(pk)
    tipo = request.data.get('tipo')
    arquivo = request.FILES.get('arquivo')
    if tipo not in ('documento', 'assinado') or not arquivo:
        return erro('Escolha o arquivo.')
    try:
        _validar_arquivo(arquivo)
        with transaction.atomic():
            servicos.anexar(adv, arquivo, tipo, request.user)
    except servicos.Invalido as exc:
        return erro(str(exc))
    return Response({'ok': True, 'mensagem': 'Documento para assinatura anexado.' if tipo == 'documento'
                     else 'Advertência assinada anexada.', 'advertencia': _detalhe(request, _carregar(pk))})


@api('POST')
def cancelar(request, pk):
    from advertencias import servicos
    adv = _carregar(pk)
    try:
        with transaction.atomic():
            servicos.cancelar(adv, request.user, _corpo(request).get('motivo'))
    except servicos.Invalido as exc:
        return erro(str(exc))
    return Response({'ok': True, 'mensagem': 'Advertência cancelada. Ela continua no módulo, como cancelada, e não '
                     'conta na reincidência.', 'advertencia': _detalhe(request, _carregar(pk))})


@api('POST')
def reativar(request, pk):
    from advertencias import servicos
    adv = _carregar(pk)
    try:
        with transaction.atomic():
            servicos.reativar(adv, request.user, _corpo(request).get('motivo'))
    except servicos.Invalido as exc:
        return erro(str(exc))
    return Response({'ok': True, 'mensagem': 'Advertência reativada.', 'advertencia': _detalhe(request, _carregar(pk))})


@api('POST')
def excluir(request, pk):
    """views.excluir (11/12/2026): só o SUPERADMIN apaga de vez, com motivo; some com histórico e arquivos."""
    from advertencias import servicos
    from advertencias.permissoes import e_superadmin
    if not e_superadmin(request.user):
        raise Http404
    adv = _carregar(pk)
    try:
        with transaction.atomic():
            numero = servicos.excluir(adv, request.user, _corpo(request).get('motivo'))
    except servicos.Invalido as exc:
        return erro(str(exc))
    return Response({'ok': True, 'mensagem': f'Advertência nº {numero} excluída de vez. Ela não volta pelo chamado '
                     'de origem.'})


# ── Gestores (lista do SUPERADMIN) ───────────────────────────────────────────

SO_SUPERADMIN = 'Só o SUPERADMIN escolhe os gestores de advertências.'


@api('GET', 'POST')
def gestores(request):
    from advertencias.models import GestorAdvertencias
    from advertencias.permissoes import e_superadmin, pode_gerir_gestores
    if not pode_gerir_gestores(request.user):
        return erro(SO_SUPERADMIN, 403)
    if request.method == 'POST':
        corpo = _corpo(request)
        valor = str(corpo.get('user') or '')
        escolhido = User.objects.filter(pk=int(valor), is_active=True).first() if valor.isdigit() else None
        if not escolhido:
            return erro('Escolha a pessoa.')
        if e_superadmin(escolhido):
            mensagem = f'{_nome(escolhido)} já é SUPERADMIN e vê as advertências.'
        else:
            _g, criado = GestorAdvertencias.objects.get_or_create(
                user=escolhido, defaults={'liberado_por': request.user,
                                          'observacao': (corpo.get('observacao') or '').strip()[:200]})
            mensagem = (f'{_nome(escolhido)} agora é gestor(a) das advertências.' if criado
                        else 'Esta pessoa já estava na lista.')
        return Response({'ok': True, 'mensagem': mensagem, **_gestores(request)})
    return Response(_gestores(request))


def _gestores(request):
    from advertencias.models import GestorAdvertencias
    liberados = list(GestorAdvertencias.objects.select_related('user', 'user__sector', 'liberado_por'))
    candidatos = (User.objects.filter(is_active=True).exclude(pk__in=[g.user_id for g in liberados])
                  .select_related('sector').order_by('first_name', 'last_name'))
    return {
        'gestores': [{'id': g.pk, 'pessoa': dados.pessoa(request, g.user), 'observacao': g.observacao or None,
                      'liberado_por': _nome(g.liberado_por), 'criado_em': dados.iso(g.criado_em)} for g in liberados],
        'candidatos': [{'id': u.pk, 'nome': u.get_full_name() or u.email,
                        'detalhe': u.sector.name if u.sector_id else None} for u in candidatos],
    }


@api('POST')
def gestor_remover(request, pk):
    from advertencias.models import GestorAdvertencias
    from advertencias.permissoes import pode_gerir_gestores
    if not pode_gerir_gestores(request.user):
        return erro(SO_SUPERADMIN, 403)
    gestor = get_object_or_404(GestorAdvertencias.objects.select_related('user'), pk=pk)
    nome = _nome(gestor.user)
    gestor.delete()
    return Response({'ok': True, 'mensagem': f'{nome} não é mais gestor(a) das advertências.', **_gestores(request)})


# ── Importar a planilha modelo (prévia → só as linhas marcadas) ──────────────

def _chave_previa(user, token):
    return f'api_mobile:advertencias:importar:{user.pk}:{token}'


@api('POST')
def importar(request):
    """views.importar (envio): lê a planilha e devolve a prévia; nada é gravado ainda."""
    from advertencias import servicos
    from advertencias import views as web
    A = _A()
    arquivo = request.FILES.get('arquivo')
    if not arquivo or not arquivo.name.lower().endswith(('.xlsx', '.xlsm')) or arquivo.size > web.TAMANHO_MAXIMO:
        return erro('Envie a planilha modelo em Excel (.xlsx), com até 15 MB.')
    try:
        linhas = servicos.ler_planilha(arquivo)
    except servicos.PlanilhaInvalida as exc:
        return erro(str(exc))
    token = secrets.token_urlsafe(12)
    cache.set(_chave_previa(request.user, token), linhas, VALIDADE_PREVIA)
    status_nomes, tipos_nomes = dict(A.STATUS), dict(A.TIPOS)
    return Response({
        'token': token,
        'resumo': {'total': len(linhas), 'novas': sum(1 for l in linhas if l['marcada']),
                   'repetidas': sum(1 for l in linhas if l['repetida']), 'erros': sum(1 for l in linhas if l['erro']),
                   'sem_cadastro': sum(1 for l in linhas if not l['colaborador_id'] and not l['erro'])},
        'linhas': [{**l, 'status_nome': status_nomes.get(l['status'], l['status']),
                    'tipo_nome': tipos_nomes.get(l['tipo'], l['tipo'])} for l in linhas],
        'aviso': None if linhas else 'A planilha não tem nenhuma advertência preenchida.',
    })


@api('POST')
def importar_aplicar(request):
    """views.importar (confirmar): cria só as linhas marcadas (repetida ou com erro não entra)."""
    from advertencias import servicos
    corpo = request.data
    token = str(corpo.get('token') or '')
    chave = _chave_previa(request.user, token)
    linhas = cache.get(chave) if token else None
    if not linhas:
        return erro('A prévia expirou: envie a planilha de novo.')
    cache.delete(chave)
    escolhidas = {str(v) for v in (corpo.get('linhas') or [])}
    criadas = servicos.importar_linhas([l for l in linhas if str(l['linha']) in escolhidas], request.user)
    return Response({'ok': True, 'criadas': criadas, 'mensagem': f'{criadas} advertência(s) importada(s) da planilha.'})


urlpatterns = [
    path('', lista, name='advertencias_lista'),
    path('formulario/', formulario, name='advertencias_formulario'),
    path('nova/', nova, name='advertencias_nova'),
    path('importar/', importar, name='advertencias_importar'),
    path('importar/aplicar/', importar_aplicar, name='advertencias_importar_aplicar'),
    path('gestores/', gestores, name='advertencias_gestores'),
    path('gestores/<int:pk>/remover/', gestor_remover, name='advertencias_gestor_remover'),
    path('<int:pk>/', detalhe, name='advertencias_detalhe'),
    path('<int:pk>/editar/', editar, name='advertencias_editar'),
    path('<int:pk>/anexar/', anexar, name='advertencias_anexar'),
    path('<int:pk>/cancelar/', cancelar, name='advertencias_cancelar'),
    path('<int:pk>/reativar/', reativar, name='advertencias_reativar'),
    path('<int:pk>/excluir/', excluir, name='advertencias_excluir'),
]
