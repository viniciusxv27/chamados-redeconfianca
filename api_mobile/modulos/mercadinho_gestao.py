"""Gestão do Mercadinho no app (/api/mobile/v1/m/mercadinho/gestao/): o /prizes/manage/ no celular.

Quem entra: ``user.can_manage_prizes()`` — a mesma pergunta de todas as views de gestão
(prizes/views.py:140, 180, 238, 296, 426, 568, 644, 771, 991). Fora disso → 403.

Toda ação passa pela PRÓPRIA view da web (``_chamar_web``), com o corpo traduzido para os
nomes de campo da web:
- prêmio: ``create_prize`` (views.py:236) e ``edit_prize`` (views.py:288 — estoque digitado é
  o DISPONÍVEL; o gravado = disponível + resgates ativos), ``toggle_prize`` (views.py:209),
  ``delete_prize`` (exclusão lógica, views.py:178) e ``restore_prize`` (views.py:194);
- resgate: ``update_redemption_status`` (views.py:566 — aprovar, entregar e cancelar, que devolve
  o C$), ``notify_pickup`` (views.py:642 — prazo de retirada na SEDE + notificação);
- descontos: ``create_discount``/``edit_discount``/``delete_discount`` (views.py:805-924);
- sugestões: ``sugestoes_produto`` (views.py:990, aprovar/recusar com resposta e aviso);
- planilha dos resgates: ``export_redemptions_excel`` (views.py:474) por link assinado.

As listas repetem os filtros das telas (manage_prizes views.py:146-151, manage_redemptions
views.py:433-449, manage_discounts views.py:775-785, sugestoes_produto views.py:1009-1012) —
a web só desenha HTML, então a consulta é refeita aqui com os mesmos filtros.

Categorias: a web não tem tela para cadastrá-las (``manage_categories`` não está em
prizes/urls.py); elas vêm do admin do Django. O app só lista as ativas no formulário.
"""
import json
from decimal import Decimal

from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.db.models import Count, Q, Sum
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

from prizes import views as web
from prizes.models import Prize, PrizeCategory, PrizeDiscount, Redemption, SugestaoProduto

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao

AUTH = [TokenMobileAuthentication]
PERM = [permissao('mercadinho')]
PARSERS = [JSONParser, MultiPartParser, FormParser]
STATUS_ROTULO = dict(Redemption.STATUS_CHOICES)
PRIORIDADES = [{'valor': v, 'rotulo': r} for v, r in Prize.PRIORITY_CHOICES]


def _num(valor):
    return None if valor is None else float(valor)


def _gestor(request):
    if not request.user.can_manage_prizes():
        raise PermissionDenied('A gestão do Mercadinho é de quem administra os prêmios.')


def _pagina(request, itens):
    from .mercadinho import _pagina as pagina_do_modulo   # 20 por página, ?pagina=
    return pagina_do_modulo(request, itens)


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


def _chamar_web(request, view, *args, post=None, arquivos=None):
    """Chama a view da web com o HttpRequest desta chamada, trocando o POST/FILES pelos campos
    com os nomes da web. As mensagens (messages.*) voltam na resposta e não vazam para a web."""
    req = request._request
    request.data                                    # o DRF lê o corpo antes (depois não dá mais)
    guardado = {k: req.__dict__[k] for k in ('_post', '_files', 'content_type', '_messages') if k in req.__dict__}
    try:
        req._post = _qd(post or {})
        req._files = arquivos if arquivos is not None else MultiValueDict()
        # Algumas views leem request.body quando o tipo é JSON (update_redemption_status, notify_pickup):
        # aqui o corpo já foi lido, então o pedido segue como formulário.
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


def _json(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except ValueError:
        return {}


def _erro_ou_ok(resposta, mensagens, padrao):
    """Views de formulário: sucesso = redirect com messages.success; erro = messages.error."""
    erro = next((t for n, t in mensagens if n == 'error'), None)
    if erro:
        return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
    if resposta.status_code not in (200, 302):
        return Response({'erro': padrao}, status=status.HTTP_400_BAD_REQUEST)
    return None


def _sucesso(mensagens, padrao):
    return next((t for n, t in mensagens if n == 'success'), padrao)


def _bool(valor):
    return str(valor).strip().lower() in ('1', 'true', 'on', 'sim', 'yes')


# ── Formato ──────────────────────────────────────────────────────────────────

def _premio(request, p):
    return {
        'id': p.pk,
        'nome': p.name,
        'categoria': {'id': p.category_id, 'nome': p.category.name} if p.category_id else None,
        'imagem': dados.url_absoluta(request, p.image),
        'valor': _num(p.value_cs),
        'valor_final': _num(p.final_value),
        'desconto_percentual': _num(p.discount_percentage) if (p.has_discount and p.discounted_value) else None,
        'prioridade': p.priority,
        'prioridade_nome': p.get_priority_display(),
        'ativo': p.is_active,
        'excluido': p.excluido,
        'excluido_em': dados.iso(p.excluido_em),
        'ilimitado': p.unlimited_stock,
        'estoque_total': p.stock,
        'restantes': p.estoque_restante,
        'esgotado': p.esgotado,
        'disponivel': p.available,
        'valido_ate': p.valid_until.isoformat() if p.valid_until else None,
        'resgates': {
            'ativos': getattr(p, 'n_resgates_ativos', None),
            'pendentes': getattr(p, 'n_pendentes', None),
            'aprovados': getattr(p, 'n_aprovados', None),
            'entregues': getattr(p, 'n_entregues', None),
            'cancelados': getattr(p, 'n_cancelados', None),
        },
    }


def _resgate(request, r):
    valor = r.final_value if r.final_value is not None else r.prize.value_cs
    u = r.user
    setor = u.sector                          # a loja é o setor principal
    return {
        'id': r.pk,
        'premio': {'id': r.prize_id, 'nome': r.prize.name, 'imagem': dados.url_absoluta(request, r.prize.image),
                   'categoria': r.prize.category.name if r.prize.category_id else None},
        'pessoa': {'id': u.pk, 'nome': u.get_full_name() or u.email, 'email': u.email,
                   'telefone': u.phone or None, 'setor': setor.name if setor else None,
                   'foto': dados.url_absoluta(request, getattr(u, 'profile_picture', None))},
        'status': r.status,
        'status_nome': STATUS_ROTULO.get(r.status, r.status),
        'valor': _num(valor),
        'resgatado_em': dados.iso(r.redeemed_at),
        'aprovado_em': dados.iso(r.approved_at),
        'entregue_em': dados.iso(r.delivered_at),
        'atualizado_por': (r.approved_by.get_full_name() or r.approved_by.email) if r.approved_by_id else None,
        'retirar_ate': r.pickup_deadline.isoformat() if r.pickup_deadline else None,
        'avisado_em': dados.iso(r.pickup_notified_at),
        'observacao': (r.notes or r.delivery_notes or '').strip() or None,
        'informacoes': r.respostas_preenchidas,
        # Os botões de manage_redemptions.html:213-233.
        'acoes': {
            'aprovar': r.status == 'PENDENTE',
            'avisar_retirada': r.status == 'APROVADO',
            'entregar': r.status == 'APROVADO',
            'cancelar': r.status != 'CANCELADO',
        },
    }


def _desconto(d):
    return {
        'id': d.pk,
        'nome': d.name,
        'codigo': d.code,
        'descricao': d.description or '',
        'tipo': d.discount_type,
        'tipo_nome': d.get_discount_type_display(),
        'valor': _num(d.discount_value),
        'minimo': _num(d.min_purchase_value),
        'maximo': _num(d.max_discount_value),
        'valido_de': d.valid_from.isoformat() if d.valid_from else None,
        'valido_ate': d.valid_until.isoformat() if d.valid_until else None,
        'usos': d.uses_count,
        'max_usos': d.max_uses,
        'ativo': d.is_active,
        'valido': d.is_valid,
        'categorias': [{'id': c.pk, 'nome': c.name} for c in d.applies_to_categories.all()],
    }


def _sugestao(request, s):
    return {
        'id': s.pk,
        'link': s.link,
        'nome': s.nome or None,
        'observacao': s.observacao or None,
        'status': s.status,
        'status_nome': s.get_status_display(),
        'resposta': s.resposta or None,
        'pessoa': dados.pessoa(request, s.user),
        'analisado_por': (s.analisado_por.get_full_name() or s.analisado_por.email) if s.analisado_por_id else None,
        'analisado_em': dados.iso(s.analisado_em),
        'criado_em': dados.iso(s.criado_em),
    }


def _categorias():
    return [{'id': c.pk, 'nome': c.name} for c in PrizeCategory.objects.filter(active=True)]


# ── Painel ───────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def painel(request):
    """Os números do topo de /prizes/manage/ (views.py:154-172) e das outras telas de gestão."""
    _gestor(request)
    visiveis = Prize.objects.visiveis()
    esgotados = sum(1 for p in visiveis.com_resgates() if p.esgotado)
    contagem = dict(Redemption.objects.order_by().values_list('status').annotate(n=Count('pk')))
    from users.models import User
    return Response({
        'premios': {
            'total': visiveis.count(),
            'ativos': visiveis.filter(is_active=True).count(),
            'pausados': visiveis.filter(is_active=False).count(),
            'excluidos': Prize.objects.filter(excluido_em__isnull=False).count(),
            'esgotados': esgotados,
        },
        'resgates': {s: contagem.get(s, 0) for s in STATUS_ROTULO},
        'cs_em_circulacao': _num(User.objects.aggregate(total=Sum('balance_cs'))['total'] or Decimal('0')),
        'sugestoes_pendentes': SugestaoProduto.objects.filter(status=SugestaoProduto.PENDENTE).count(),
        'descontos_ativos': PrizeDiscount.objects.filter(is_active=True).count(),
        'caminho_web': '/prizes/manage/',
    })


# ── Prêmios ──────────────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def premios(request):
    """GET: lista da gestão (?excluidos=1 &busca= &pagina=). POST: cadastra pelo create_prize."""
    _gestor(request)
    if request.method == 'POST':
        return _salvar_premio(request, None)
    base = Prize.objects.select_related('category')
    if request.query_params.get('excluidos') == '1':
        qs = base.filter(excluido_em__isnull=False).com_resgates().order_by('-excluido_em')
    else:
        qs = base.visiveis().com_resgates().order_by('-created_at')
    busca = (request.query_params.get('busca') or '').strip()
    if busca:
        qs = qs.filter(name__icontains=busca)
    itens, meta = _pagina(request, qs)
    return Response({'resultados': [_premio(request, p) for p in itens], **meta})


@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def premio(request, pk):
    """GET: o formulário de edição (edit_prize, views.py:372-384). POST: salva pelo edit_prize."""
    _gestor(request)
    if request.method == 'POST':
        return _salvar_premio(request, pk)
    p = Prize.objects.com_resgates().select_related('category').filter(pk=pk).first()
    if p is None:
        raise Http404('Prêmio não encontrado.')
    saida = _premio(request, p)
    saida.update({
        'descricao': p.description or '',
        'termos': p.terms or '',
        'campos': p.campos,
        # Na edição o estoque é o que ainda dá para resgatar (edit_prize, views.py:382).
        'estoque_disponivel': p.estoque_restante,
        'resgates_ativos': p.resgates_ativos,
        'resgates_recentes': [_resgate(request, r) for r in
                              Redemption.objects.filter(prize=p).select_related('user', 'user__sector', 'prize', 'prize__category', 'approved_by')
                              .order_by('-redeemed_at')[:15]],
        'categorias': _categorias(),
        'prioridades': PRIORIDADES,
        'caminho_web': f'/prizes/{p.pk}/edit/',
    })
    return Response(saida)


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def formulario(request):
    """O que o formulário de cadastro precisa (create_prize, views.py:281-284)."""
    _gestor(request)
    return Response({'categorias': _categorias(), 'prioridades': PRIORIDADES})


def _salvar_premio(request, pk):
    """App → campos da web (templates/prizes/create.html e edit.html):
    nome, descricao, categoria, valor, desconto (% vazio = sem desconto), prioridade, estoque,
    ilimitado, termos, valido_ate, ativo (só edição), remover_imagem, campos ([{nome, obrigatorio}]
    ou JSON), imagem (arquivo)."""
    d = request.data
    desconto = str(d.get('desconto') or '').strip()
    campos = d.get('campos')
    if isinstance(campos, str):
        try:
            campos = json.loads(campos or '[]')
        except ValueError:
            campos = []
    campos = [c for c in (campos or []) if isinstance(c, dict)]
    post = {
        'name': d.get('nome') or '',
        'description': d.get('descricao') or '',
        'category': d.get('categoria') or '',
        'value_cs': d.get('valor') or '',
        'has_discount': 'on' if desconto else None,
        'discount_percentage': desconto or None,
        'priority': d.get('prioridade') or 'NORMAL',
        'unlimited_stock': 'on' if _bool(d.get('ilimitado')) else None,
        'terms': d.get('termos') or '',
        'valid_until': d.get('valido_ate') or '',
        'campo_nome': [str(c.get('nome') or '') for c in campos],
        'campo_obrigatorio': ['1' if c.get('obrigatorio', True) else '0' for c in campos],
    }
    if pk is None:
        post['stock'] = d.get('estoque') or '0'
    else:
        post['estoque_disponivel'] = d.get('estoque') or '0'
        post['is_active'] = 'on' if _bool(d.get('ativo', '1')) else None
        post['remove_image'] = 'on' if _bool(d.get('remover_imagem')) else None
    arquivos = MultiValueDict()
    if request.FILES.get('imagem'):
        arquivos['image'] = request.FILES['imagem']

    novo = pk is None
    if novo:
        antes = set(Prize.objects.filter(created_by=request.user).values_list('pk', flat=True))
        resposta, mensagens = _chamar_web(request, web.create_prize, post=post, arquivos=arquivos)
    else:
        resposta, mensagens = _chamar_web(request, web.edit_prize, pk, post=post, arquivos=arquivos)
    falha = _erro_ou_ok(resposta, mensagens, 'Não foi possível salvar o prêmio.')
    if falha:
        return falha
    if novo:
        criado = Prize.objects.filter(created_by=request.user).exclude(pk__in=antes).order_by('-pk').first()
        pk = criado.pk if criado else None
    p = Prize.objects.com_resgates().select_related('category').filter(pk=pk).first() if pk else None
    return Response({'mensagem': _sucesso(mensagens, 'Prêmio salvo.'), 'premio': _premio(request, p) if p else None},
                    status=status.HTTP_201_CREATED if novo else status.HTTP_200_OK)


def _acao_json(request, view, pk, padrao):
    resposta, _msgs = _chamar_web(request, view, pk)
    corpo = _json(resposta)
    if resposta.status_code != 200 or not corpo.get('success'):
        return Response({'erro': corpo.get('error') or padrao},
                        status=resposta.status_code if resposta.status_code in (403, 404) else 400)
    p = Prize.objects.com_resgates().select_related('category').filter(pk=pk).first()
    return Response({'mensagem': corpo.get('message') or 'Pronto.', 'premio': _premio(request, p) if p else None})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def premio_status(request, pk):
    """Pausar/ativar (toggle_prize, views.py:209)."""
    _gestor(request)
    return _acao_json(request, web.toggle_prize, pk, 'Não foi possível mudar a situação.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def premio_excluir(request, pk):
    """Exclusão lógica (delete_prize, views.py:178): some da vitrine, os resgates ficam."""
    _gestor(request)
    return _acao_json(request, web.delete_prize, pk, 'Não foi possível excluir.')


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def premio_restaurar(request, pk):
    """Volta pausado (restore_prize, views.py:194)."""
    _gestor(request)
    return _acao_json(request, web.restore_prize, pk, 'Não foi possível restaurar.')


# ── Resgates ─────────────────────────────────────────────────────────────────

def _filtro_resgates(params):
    """Os filtros de manage_redemptions/export_redemptions_excel (views.py:433-449 e 486-502) + prêmio."""
    qs = Redemption.objects.select_related('user', 'user__sector', 'prize', 'prize__category', 'approved_by')
    busca = (params.get('busca') or params.get('search') or '').strip()
    if busca:
        qs = qs.filter(Q(user__first_name__icontains=busca) | Q(user__last_name__icontains=busca)
                       | Q(user__email__icontains=busca) | Q(prize__name__icontains=busca))
    situacao = (params.get('status') or '').strip().upper()
    if situacao in STATUS_ROTULO:
        qs = qs.filter(status=situacao)
    premio_id = str(params.get('premio') or '').strip()
    if premio_id.isdigit():
        qs = qs.filter(prize_id=int(premio_id))
    return qs.order_by('-redeemed_at', '-pk')


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def resgates(request):
    """?status= &busca= &premio= &pagina="""
    _gestor(request)
    params = request.query_params
    itens, meta = _pagina(request, _filtro_resgates(params))
    saida = {'resultados': [_resgate(request, r) for r in itens], **meta}
    if meta['pagina'] == 1:
        contagem = dict(Redemption.objects.order_by().values_list('status').annotate(n=Count('pk')))
        saida['contagem'] = {s: contagem.get(s, 0) for s in STATUS_ROTULO}
        filtros = json.dumps({k: params.get(k) for k in ('status', 'busca', 'premio') if params.get(k)}, separators=(',', ':'))
        saida['planilha'] = link(request, 'mercadinho_resgates_xlsx', filtros)
    return Response(saida)


def _resgate_atual(request, pk):
    r = (Redemption.objects.select_related('user', 'user__sector', 'prize', 'prize__category', 'approved_by')
         .filter(pk=pk).first())
    if r is None:
        raise Http404('Resgate não encontrado.')
    return _resgate(request, r)


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def resgate_status(request, pk):
    """{status: APROVADO|ENTREGUE|CANCELADO, observacao?} pelo update_redemption_status (views.py:566).
    Cancelar devolve o C$ (views.py:609-623)."""
    _gestor(request)
    if not Redemption.objects.filter(pk=pk).exists():
        raise Http404('Resgate não encontrado.')
    novo = str(request.data.get('status') or '').strip().upper()
    resposta, _msgs = _chamar_web(request, web.update_redemption_status, pk,
                                  post={'status': novo, 'delivery_notes': request.data.get('observacao') or ''})
    corpo = _json(resposta)
    if not corpo.get('success'):
        return Response({'erro': corpo.get('error') or 'Não foi possível atualizar.'}, status=status.HTTP_400_BAD_REQUEST)
    rotulo = {'APROVADO': 'Resgate aprovado.', 'ENTREGUE': 'Resgate marcado como entregue.',
              'CANCELADO': 'Resgate cancelado; o C$ voltou para a pessoa.'}.get(novo, 'Resgate atualizado.')
    return Response({'mensagem': rotulo, 'resgate': _resgate_atual(request, pk)})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def resgate_retirada(request, pk):
    """{prazo: AAAA-MM-DD} pelo notify_pickup (views.py:642): grava o prazo e avisa a pessoa."""
    _gestor(request)
    if not Redemption.objects.filter(pk=pk).exists():
        raise Http404('Resgate não encontrado.')
    resposta, _msgs = _chamar_web(request, web.notify_pickup, pk, post={'pickup_deadline': request.data.get('prazo') or ''})
    corpo = _json(resposta)
    if not corpo.get('success'):
        return Response({'erro': corpo.get('error') or 'Não foi possível avisar.'}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'mensagem': 'A pessoa foi avisada da retirada na SEDE.', 'resgate': _resgate_atual(request, pk)})


@registrar('mercadinho_resgates_xlsx')
def _planilha_resgates(user, obj_id):
    """A planilha da web (export_redemptions_excel, views.py:474), com os filtros da tela do app."""
    import io
    if not user.can_manage_prizes():
        raise PermissionDenied
    try:
        filtros = json.loads(obj_id or '{}')
    except ValueError:
        filtros = {}
    consulta = {'search': filtros.get('busca') or '', 'status': filtros.get('status') or ''}
    req = RequestFactory().get('/', consulta)
    req.user = user
    req._messages = CookieStorage(req)
    resposta = web.export_redemptions_excel(req)
    if resposta.status_code != 200:
        raise Http404
    nome = f'resgates_{timezone.localtime():%Y%m%d_%H%M}.xlsx'
    return io.BytesIO(resposta.content), nome, resposta['Content-Type']


# ── Descontos ────────────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def descontos(request):
    """GET ?status=active|inactive|expired|all (manage_discounts, views.py:775-785). POST: create_discount."""
    _gestor(request)
    if request.method == 'POST':
        return _salvar_desconto(request, None)
    filtro = request.query_params.get('status') or 'active'
    qs = PrizeDiscount.objects.prefetch_related('applies_to_categories')
    if filtro == 'active':
        qs = qs.filter(is_active=True)
    elif filtro == 'inactive':
        qs = qs.filter(is_active=False)
    elif filtro == 'expired':
        qs = qs.filter(valid_until__lt=timezone.now().date())
    itens, meta = _pagina(request, qs.order_by('-created_at'))
    saida = {'resultados': [_desconto(d) for d in itens], **meta}
    if meta['pagina'] == 1:
        saida.update({'total': PrizeDiscount.objects.count(),
                      'ativos': PrizeDiscount.objects.filter(is_active=True).count(),
                      'categorias': _categorias(),
                      'tipos': [{'valor': v, 'rotulo': r} for v, r in PrizeDiscount.DISCOUNT_TYPE_CHOICES]})
    return Response(saida)


@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
@parser_classes(PARSERS)
def desconto(request, pk):
    _gestor(request)
    d = PrizeDiscount.objects.prefetch_related('applies_to_categories').filter(pk=pk).first()
    if d is None:
        raise Http404('Desconto não encontrado.')
    if request.method == 'POST':
        return _salvar_desconto(request, pk)
    return Response({**_desconto(d), 'categorias_disponiveis': _categorias(),
                     'tipos': [{'valor': v, 'rotulo': r} for v, r in PrizeDiscount.DISCOUNT_TYPE_CHOICES]})


def _salvar_desconto(request, pk):
    """App → campos de templates/prizes/discount_form.html."""
    d = request.data
    categorias = d.get('categorias') or []
    if hasattr(d, 'getlist') and not isinstance(categorias, list):
        categorias = d.getlist('categorias')
    post = {
        'name': d.get('nome') or '',
        'code': d.get('codigo') or '',
        'description': d.get('descricao') or '',
        'discount_type': d.get('tipo') or 'PERCENTAGE',
        'discount_value': d.get('valor') or '',
        'min_purchase_value': d.get('minimo') or '0',
        'max_discount_value': d.get('maximo') or '',
        'valid_from': d.get('valido_de') or '',
        'valid_until': d.get('valido_ate') or '',
        'max_uses': d.get('max_usos') or '',
        'is_active': 'on' if _bool(d.get('ativo', '1')) else None,
        'categories': [str(c) for c in categorias],
    }
    if pk is None:
        resposta, mensagens = _chamar_web(request, web.create_discount, post=post)
    else:
        resposta, mensagens = _chamar_web(request, web.edit_discount, pk, post=post)
    falha = _erro_ou_ok(resposta, mensagens, 'Não foi possível salvar o desconto.')
    if falha:
        return falha
    codigo = str(post['code']).upper().strip()
    salvo = PrizeDiscount.objects.prefetch_related('applies_to_categories').filter(code=codigo).first()
    return Response({'mensagem': _sucesso(mensagens, 'Desconto salvo.'), 'desconto': _desconto(salvo) if salvo else None},
                    status=status.HTTP_201_CREATED if pk is None else status.HTTP_200_OK)


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def desconto_excluir(request, pk):
    """delete_discount (views.py:892): recusa se algum resgate usa o desconto."""
    _gestor(request)
    resposta, _msgs = _chamar_web(request, web.delete_discount, pk)
    corpo = _json(resposta)
    if not corpo.get('success'):
        return Response({'erro': corpo.get('error') or 'Não foi possível excluir.'}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'mensagem': corpo.get('message') or 'Desconto excluído.'})


# ── Sugestões de produto ─────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def sugestoes(request):
    """?situacao=PENDENTE|APROVADA|RECUSADA|todas (sugestoes_produto, views.py:1009-1016)."""
    _gestor(request)
    situacao = request.query_params.get('situacao') or SugestaoProduto.PENDENTE
    qs = SugestaoProduto.objects.select_related('user', 'user__sector', 'analisado_por')
    if situacao != 'todas':
        qs = qs.filter(status=situacao)
    itens, meta = _pagina(request, qs)
    saida = {'resultados': [_sugestao(request, s) for s in itens], **meta}
    if meta['pagina'] == 1:
        saida['pendentes'] = SugestaoProduto.objects.filter(status=SugestaoProduto.PENDENTE).count()
        saida['situacoes'] = [{'valor': v, 'rotulo': r} for v, r in SugestaoProduto.STATUS]
    return Response(saida)


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def sugestao_responder(request, pk):
    """{decisao: APROVADA|RECUSADA, resposta?} pelo POST de sugestoes_produto (views.py:994-1008)."""
    _gestor(request)
    s = SugestaoProduto.objects.filter(pk=pk).first()
    if s is None:
        raise Http404('Sugestão não encontrada.')
    decisao = str(request.data.get('decisao') or '').strip().upper()
    if decisao not in (SugestaoProduto.APROVADA, SugestaoProduto.RECUSADA):
        return Response({'erro': 'Escolha aprovar ou recusar.'}, status=status.HTTP_400_BAD_REQUEST)
    _resposta, mensagens = _chamar_web(request, web.sugestoes_produto,
                                       post={'sugestao': pk, 'decisao': decisao, 'resposta': request.data.get('resposta') or ''})
    s.refresh_from_db()
    return Response({'mensagem': _sucesso(mensagens, 'Resposta registrada.'), 'sugestao': _sugestao(request, s)})


urlpatterns = [
    path('', painel, name='m_mercadinho_gestao'),
    path('formulario/', formulario, name='m_mercadinho_gestao_formulario'),
    path('premios/', premios, name='m_mercadinho_gestao_premios'),
    path('premios/<int:pk>/', premio, name='m_mercadinho_gestao_premio'),
    path('premios/<int:pk>/status/', premio_status, name='m_mercadinho_gestao_premio_status'),
    path('premios/<int:pk>/excluir/', premio_excluir, name='m_mercadinho_gestao_premio_excluir'),
    path('premios/<int:pk>/restaurar/', premio_restaurar, name='m_mercadinho_gestao_premio_restaurar'),
    path('resgates/', resgates, name='m_mercadinho_gestao_resgates'),
    path('resgates/<int:pk>/status/', resgate_status, name='m_mercadinho_gestao_resgate_status'),
    path('resgates/<int:pk>/retirada/', resgate_retirada, name='m_mercadinho_gestao_resgate_retirada'),
    path('descontos/', descontos, name='m_mercadinho_gestao_descontos'),
    path('descontos/<int:pk>/', desconto, name='m_mercadinho_gestao_desconto'),
    path('descontos/<int:pk>/excluir/', desconto_excluir, name='m_mercadinho_gestao_desconto_excluir'),
    path('sugestoes/', sugestoes, name='m_mercadinho_gestao_sugestoes'),
    path('sugestoes/<int:pk>/', sugestao_responder, name='m_mercadinho_gestao_sugestao'),
]
