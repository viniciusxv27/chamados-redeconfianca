"""Impulso no app — CONECTAR: cursos, vídeos e POPs; a entrega (vários itens, arquivo ou link); a conferência.

Quem vê o quê é o do portal (impulso/views.py ``conteudos_para``/``pode_ver_conteudo``); anexar, tirar
item, concluir e conferir chamam a própria view (``entrega_add``, ``entrega_remover``, ``conteudo_concluir``,
``conclusao_decidir``). O vídeo hospedado (que precisa ser assistido até o fim) e publicar/editar conteúdo
abrem a página do portal dentro do app.
"""
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from . import impulso_dados as fmt
from .impulso_portal import api, arquivos, chamar_view, erro, json_da_view, primeiro_erro, sucesso, texto


def _url(request, link):
    if not link:
        return None
    return fmt.dados.absoluta(request, link) if link.startswith('/') else link


def _conclusao(c):
    if c is None:
        return None
    return {
        'id': c.pk, 'concluido': c.concluido, 'concluido_em': fmt.dados.iso(c.concluido_em),
        'aprovacao': c.aprovacao, 'aprovacao_nome': c.get_aprovacao_display(),
        'observacao': c.observacao or None, 'video_concluido': c.video_concluido,
    }


def _item(request, item, user):
    return {'id': item.id, 'nome': item.nome, 'especie': item.especie, 'link': _url(request, item.link),
            'pode_remover': bool(item.id) and item.pode_remover(user)}


def _status_card(c, user):
    """De quem é o status do card e qual é (impulso/views.py ``_status_do_card``, 04/12/2026): conteúdo dirigido a
    outras pessoas mostra o status delas ("x/y concluíram" com vários destinatários); o resto, o meu."""
    from impulso.views import _status_do_card
    s = _status_do_card(c, user)
    return {'estado': s['estado'], 'quem': s['quem'], 'total': s['total'], 'aprovados': s['aprovados'],
            'aguardando': s['aguardando']}


def _conteudo_card(c, conclusao, status_card=None):
    return {
        'status_card': status_card,
        'id': c.pk, 'titulo': c.titulo, 'tipo': c.tipo, 'rotulo': c.rotulo, 'grupo': c.grupo,
        'obrigatorio': c.obrigatorio, 'exige_entrega': c.exige_entrega,
        'inicio': c.inicio.isoformat() if c.inicio else None, 'fim': c.fim.isoformat() if c.fim else None,
        'no_periodo': c.periodo_ativo(),
        'minha_conclusao': _conclusao(conclusao),
    }


@api()
def conectar(request):
    """O catálogo de /impulso/conectar/ (impulso/views.py `conectar_list`), sem os filtros de pessoa."""
    from impulso.models import ConclusaoConteudo, ConteudoConectar
    from impulso.utils import get_colaboradores_do_gestor, is_impulso_manager
    from impulso.views import conteudos_para

    user = request.user
    gestor = is_impulso_manager(user)
    conteudos = list(conteudos_para(user, gestor).order_by('-criado_em')
                     .prefetch_related('obrigatorio_para', 'conclusoes'))
    minhas = {c.conteudo_id: c for c in ConclusaoConteudo.objects.filter(user=user)}
    grupos = {ConteudoConectar.GRUPO_CURSO: [], ConteudoConectar.GRUPO_POP_VIDEO: []}
    for c in conteudos:
        c.minha_conclusao = minhas.get(c.id)
        grupos[c.grupo].append(_conteudo_card(c, minhas.get(c.id), _status_card(c, user)))

    a_conferir = 0
    if gestor:
        pendentes = ConclusaoConteudo.objects.filter(concluido=True, aprovacao=ConclusaoConteudo.Aprovacao.PENDENTE)
        if not user.is_superuser:
            pendentes = pendentes.filter(user_id__in=get_colaboradores_do_gestor(user).values('id'))
        a_conferir = pendentes.count()
    return Response({
        'is_gestor': gestor,
        'cursos': grupos[ConteudoConectar.GRUPO_CURSO],
        'videos_pops': grupos[ConteudoConectar.GRUPO_POP_VIDEO],
        'a_conferir': a_conferir,
        'aguardando': sum(1 for c in minhas.values() if c.aguardando),
        'recusadas': sum(1 for c in minhas.values() if c.aprovacao == ConclusaoConteudo.Aprovacao.RECUSADA),
    })


def _conteudo_visivel(request, conteudo_id):
    from impulso.models import ConteudoConectar
    from impulso.views import pode_ver_conteudo

    conteudo = get_object_or_404(ConteudoConectar, pk=conteudo_id)
    if not pode_ver_conteudo(request.user, conteudo):
        return None
    return conteudo


def _detalhe(request, conteudo):
    from impulso.models import ConclusaoConteudo

    user = request.user
    conclusao = ConclusaoConteudo.objects.filter(conteudo=conteudo, user=user).first()
    video = conteudo.arquivo_de_video
    documento = conteudo.documento
    return {
        **_conteudo_card(conteudo, conclusao),
        'descricao': conteudo.descricao or '',
        'link_externo': conteudo.url or None,
        'documento': fmt.dados.url_absoluta(request, documento) if documento else None,
        # Vídeo hospedado só conclui assistido até o fim: o portal acompanha (conteudo_progresso_video).
        'video': fmt.dados.url_absoluta(request, video) if video else None,
        'video_reproduzivel': conteudo.video_reproduzivel,
        'meus_itens': [_item(request, i, user) for i in (conclusao.itens_entregues() if conclusao else [])],
        # Item entregue só sai antes de alguém aprovar (conteudo_detail: pode_mexer_na_entrega).
        'pode_mexer_na_entrega': not (conclusao and conclusao.aprovada),
        'pode_concluir': not (conclusao and conclusao.concluido and conclusao.aprovacao != ConclusaoConteudo.Aprovacao.RECUSADA),
        # Curso pede relato e nota para concluir (views._ler_relato_do_curso).
        'pede_relato_curso': conteudo.tipo == conteudo.Tipo.CURSO,
        'minimo_relato_curso': ConclusaoConteudo.MINIMO_RELATO_CURSO,
        'relato_curso': ({'aprendizado': conclusao.aprendizado, 'aplicacao': conclusao.aplicacao,
                          'nota_curso': conclusao.nota_curso} if conclusao else None),
        'url_web': f'/impulso/conectar/{conteudo.pk}/',
    }


@api()
def conteudo(request, conteudo_id):
    c = _conteudo_visivel(request, conteudo_id)
    if c is None:
        return erro('Este conteúdo não foi direcionado para você.', status.HTTP_404_NOT_FOUND)
    return Response(_detalhe(request, c))


@api(['POST'])
def entrega_nova(request, conteudo_id):
    """Anexa arquivo(s) e/ou link à própria entrega (impulso/views.py `entrega_add`)."""
    from impulso.views import entrega_add

    c = _conteudo_visivel(request, conteudo_id)
    if c is None:
        return erro('Este conteúdo não foi direcionado para você.', status.HTTP_404_NOT_FOUND)
    resposta, _avisos = chamar_view(request, entrega_add, c.pk, xhr=True,
                                    post={'url': texto(request, 'url'), 'titulo': texto(request, 'titulo')},
                                    arquivos={'arquivos': arquivos(request, 'arquivos') or arquivos(request, 'arquivo')})
    problema, _conteudo = json_da_view(resposta)
    if problema:
        return erro(problema, resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': 'Item(ns) anexado(s) à sua entrega.', 'conteudo': _detalhe(request, c)},
                    status=status.HTTP_201_CREATED)


@api(['POST'])
def entrega_remover(request, entrega_id):
    from impulso.models import EntregaConteudo
    from impulso.views import entrega_remover as view

    entrega = get_object_or_404(EntregaConteudo.objects.select_related('conclusao__conteudo'), pk=entrega_id)
    conteudo_ = entrega.conclusao.conteudo
    resposta, _avisos = chamar_view(request, view, entrega.pk, xhr=True)
    problema, _c = json_da_view(resposta)
    if problema:
        return erro(problema, resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': 'Item removido da entrega.', 'conteudo': _detalhe(request, conteudo_)})


@api(['POST'])
def conteudo_concluir(request, conteudo_id):
    """Marcar como concluído (impulso/views.py `conteudo_concluir`): exige entrega quando o conteúdo pede."""
    from impulso.models import ConclusaoConteudo
    from impulso.views import conteudo_concluir as view

    c = _conteudo_visivel(request, conteudo_id)
    if c is None:
        return erro('Este conteúdo não foi direcionado para você.', status.HTTP_404_NOT_FOUND)
    # Curso (04/12/2026): o que aprendeu, o que vai implementar e a nota (0 a 10) vão junto.
    _resposta, avisos = chamar_view(request, view, c.pk, post={'url': texto(request, 'url'),
                                                               'aprendizado': texto(request, 'aprendizado'),
                                                               'aplicacao': texto(request, 'aplicacao'),
                                                               'nota_curso': texto(request, 'nota_curso')},
                                    arquivos={'arquivos': arquivos(request, 'arquivos')})
    problema = primeiro_erro(avisos)
    feito = ConclusaoConteudo.objects.filter(conteudo=c, user=request.user, concluido=True,
                                             aprovacao=ConclusaoConteudo.Aprovacao.PENDENTE).exists()
    if problema or not feito:
        return erro(problema or 'Não foi possível concluir agora.')
    return Response({'mensagem': sucesso(avisos, 'Conteúdo marcado como concluído.'), 'conteudo': _detalhe(request, c)})


@api()
def conferir(request):
    """A fila de /impulso/conectar/conferir/ (impulso/views.py `conectar_conferir`): só a aba "quem fez".

    ``status=PENDENTE`` (padrão), ``APROVADA``, ``RECUSADA`` ou ``todas``. A cobertura por conteúdo (quem está
    devendo) fica no portal, aberto dentro do app.
    """
    from impulso.models import ConclusaoConteudo
    from impulso.models import entregas_disponiveis
    from impulso.utils import get_colaboradores_do_gestor, is_impulso_manager

    user = request.user
    if not is_impulso_manager(user):
        return erro('A conferência é dos gestores do Impulso.', status.HTTP_403_FORBIDDEN)
    filtro = (request.query_params.get('status') or 'PENDENTE').upper()
    conclusoes = (ConclusaoConteudo.objects.filter(concluido=True)
                  .select_related('user', 'user__sector', 'conteudo', 'decidida_por')
                  .prefetch_related(*(['entregas'] if entregas_disponiveis() else []))
                  .order_by('-concluido_em'))
    if not user.is_superuser:
        conclusoes = conclusoes.filter(user_id__in=get_colaboradores_do_gestor(user).values('id'))
    contagem = {s: conclusoes.filter(aprovacao=s).count() for s in ConclusaoConteudo.Aprovacao.values}
    if filtro in ConclusaoConteudo.Aprovacao.values:
        conclusoes = conclusoes.filter(aprovacao=filtro)
    linhas = []
    for c in conclusoes[:100]:
        linhas.append({
            'id': c.pk,
            'pessoa': fmt.pessoa(request, c.user),
            'loja': getattr(c.user.sector, 'name', '') or None,
            'conteudo': {'id': c.conteudo_id, 'titulo': c.conteudo.titulo, 'rotulo': c.conteudo.rotulo},
            'quando': fmt.dados.iso(c.concluido_em),
            'aprovacao': c.aprovacao, 'aprovacao_nome': c.get_aprovacao_display(),
            'observacao': c.observacao or None,
            'decidida_por': fmt.pessoa(request, c.decidida_por),
            'decidida_em': fmt.dados.iso(c.decidida_em),
            'itens': [_item(request, i, user) for i in c.itens_entregues()],
            'pode_decidir': c.pode_decidir(user),
            'video_ok': c.video_concluido,
            # Curso: o relato e a nota entram na conferência (_relato_curso.html, 04/12/2026).
            'relato_curso': ({'aprendizado': c.aprendizado, 'aplicacao': c.aplicacao or None, 'nota_curso': c.nota_curso}
                             if c.conteudo.tipo == c.conteudo.Tipo.CURSO and c.aprendizado else None),
        })
    return Response({'linhas': linhas, 'contagem': contagem, 'status': filtro,
                     'hoje': timezone.localdate().isoformat()})


@api(['POST'])
def conclusao_decidir(request, conclusao_id):
    """Aprovar ou recusar (com motivo) a conclusão (impulso/views.py `conclusao_decidir`)."""
    from impulso.views import conclusao_decidir as view

    decisao = texto(request, 'decisao')
    if decisao not in ('aprovar', 'recusar'):
        return erro('Escolha aprovar ou recusar.')
    resposta, _avisos = chamar_view(request, view, conclusao_id, xhr=True,
                                    post={'decisao': decisao, 'observacao': texto(request, 'observacao')})
    if resposta.status_code == 404:
        return erro('Conclusão não encontrada.', status.HTTP_404_NOT_FOUND)
    problema, conteudo_ = json_da_view(resposta)
    if problema:
        return erro(problema, resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'id': conteudo_['id'], 'aprovacao': conteudo_['aprovacao'], 'aprovacao_nome': conteudo_['rotulo'],
                     'mensagem': 'Aprovado.' if decisao == 'aprovar' else 'Recusado — a pessoa foi avisada do motivo.'})


urlpatterns = [
    path('conectar/', conectar, name='impulso_conectar'),
    path('conectar/conferir/', conferir, name='impulso_conectar_conferir'),
    path('conectar/<int:conteudo_id>/', conteudo, name='impulso_conectar_conteudo'),
    path('conectar/<int:conteudo_id>/entregas/', entrega_nova, name='impulso_conectar_entrega_nova'),
    path('conectar/<int:conteudo_id>/concluir/', conteudo_concluir, name='impulso_conectar_concluir'),
    path('conectar/entregas/<int:entrega_id>/remover/', entrega_remover, name='impulso_conectar_entrega_remover'),
    path('conectar/conclusoes/<int:conclusao_id>/decidir/', conclusao_decidir, name='impulso_conectar_decidir'),
]
