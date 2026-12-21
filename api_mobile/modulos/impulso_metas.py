"""Impulso no app — lançar meta e tudo o que a tela da meta faz no portal.

Cada ação chama a própria view de ``impulso/views.py`` (``chamar_view``): quem pode, o que valida, quem
é avisado e a recorrência são os da web. Daqui só sai o JSON para o app.

- lançar meta: ``meta_create`` (GET = ``_contexto_do_form_da_meta``; POST = a view inteira, com
  ``?tarefa=&colaborador=`` gravando ``tarefa_origem``, foto/áudio da descrição, to-do, outros
  responsáveis e convites de parceria);
- editar: ``meta_editar``; excluir: ``meta_excluir``; duplicar: ``meta_duplicar`` /
  ``meta_duplicar_solicitar``; aprovar/recusar: ``meta_decidir``; cancelar pedido:
  ``meta_solicitacao_cancelar``; entregar com link: ``meta_entregar``;
- to-do: ``meta_item_add``/``meta_item_editar``/``meta_item_excluir``/``meta_itens_reordenar``;
- anexos: ``meta_add_anexo``/``meta_anexo_editar``/``meta_anexo_excluir``;
- pessoas: ``meta_participantes_editar`` e ``meta_convidar_parceiro``; comentário: ``meta_excluir_comentario``;
- solicitações: a fila de ``meta_solicitacoes``.
"""
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from . import impulso_dados as fmt
from .impulso_portal import (api, arquivos, chamar_view, destino, erro, infos, json_da_view, lista, marcado,
                             meta_do_destino, meta_visivel, primeiro_erro, sucesso, texto)


# O texto de ajuda da recorrência no formulário web (templates/impulso/meta_form.html, script TEXTOS).
AJUDA_RECORRENCIA = {
    'UNICA': 'Feita uma vez só; ao concluir, encerra.',
    'DIARIA': 'Ao ser concluída, volta para o dia seguinte.',
    'SEMANAL': 'Ao ser concluída, volta 7 dias depois.',
    'QUINZENAL': 'Ao ser concluída, volta 15 dias depois.',
    'MENSAL': 'Ao ser concluída, volta no mesmo dia do mês seguinte.',
}


def _pessoa_curta(u, com_setor=True):
    nome = u.get_full_name() or u.email
    dado = {'id': u.pk, 'nome': nome}
    if com_setor:
        dado['setor'] = u.sector.name if getattr(u, 'sector_id', None) and u.sector else None
    return dado


def _escolhas(choices):
    return [{'valor': v, 'rotulo': r} for v, r in choices]


def _detalhe(request, meta_id):
    from .impulso import _detalhe as detalhe
    return detalhe(request, meta_id, marcar_visto=False)


def _papeis_de_quem_cria(user):
    """Os papéis do topo de impulso/views.py `meta_create` (mesmas cinco linhas)."""
    from impulso.utils import e_superadmin, get_adms_lojas, get_gestores, get_gestores_do_setor, is_impulso_manager

    sou_gestor = is_impulso_manager(user)
    sou_superadmin = e_superadmin(user)
    adms_lojas = get_adms_lojas()
    sou_adm_loja = adms_lojas.filter(id=user.id).exists()
    gestores_do_setor = get_gestores() if sou_adm_loja else get_gestores_do_setor(user)
    return sou_gestor, sou_superadmin, sou_adm_loja, adms_lojas, gestores_do_setor


# ── Lançar meta ───────────────────────────────────────────────────────────────

@api(['GET', 'POST'])
def meta_nova(request):
    if request.method == 'POST':
        return _criar(request)
    return _formulario(request)


def _formulario(request):
    """O que o formulário "Nova meta" do portal oferece a esta pessoa (impulso/views.py `meta_create`, GET)."""
    from impulso.models import Meta
    from impulso.views import _contexto_do_form_da_meta

    user = request.user
    sou_gestor, sou_superadmin, sou_adm_loja, adms_lojas, gestores_do_setor = _papeis_de_quem_cria(user)
    dj = request._request
    dj.user = user
    contexto, ja_tem = _contexto_do_form_da_meta(dj, sou_gestor, sou_superadmin, sou_adm_loja, adms_lojas,
                                                 gestores_do_setor)
    if ja_tem is not None:
        # A tarefa da reunião já está no Impulso da pessoa (a regra do "Importar"): leva até a meta.
        from django.contrib import messages
        aviso = next((str(m) for m in messages.get_messages(dj)), 'Esta tarefa já está no Impulso.')
        return Response({'ja_no_impulso': {'meta_id': meta_do_destino(ja_tem), 'mensagem': aviso}})

    gestores = list(contexto['gestores'])
    gestores_do_setor = list(contexto['gestores_do_setor'])
    adms = contexto['adms_lojas']
    tarefa = contexto['tarefa_agenda']
    preenchido = contexto['preenchido']
    reuniao = tarefa.source_transcription.first() if tarefa is not None else None
    setor = contexto['setor']
    # Sem gestor no setor (e sem ADM de loja para escolher) não há para quem pedir (meta_form.html:9).
    bloqueado = not sou_gestor and not gestores_do_setor and not adms
    return Response({
        'ja_no_impulso': None,
        'bloqueado': bloqueado,
        'mensagem_bloqueio': (
            (f'Seu setor é {setor.name} e nenhum gestor do Impulso está cadastrado nele.' if setor else
             'Seu usuário está sem setor definido, então não dá para saber a quem enviar a solicitação.')
            + ' A solicitação de meta só pode ir para um gestor do mesmo setor — fale com o RH para ajustar o cadastro.'
        ) if bloqueado else None,
        'sou_gestor': sou_gestor,
        'sou_superadmin': sou_superadmin,
        'sou_adm_loja': sou_adm_loja,
        'eu': user.pk,
        'setor': setor.name if setor else None,
        'colaboradores': ([_pessoa_curta(c) for c in contexto['colaboradores'].select_related('sector')]
                          if contexto['colaboradores'] is not None else None),
        'gestores': [{'id': g.pk, 'nome': g.get_full_name() or g.email, 'eu': g.pk == user.pk} for g in gestores],
        'gestores_do_setor': [{'id': g.pk, 'nome': g.get_full_name() or g.email} for g in gestores_do_setor],
        'adms_lojas': [_pessoa_curta(c) for c in adms] if adms is not None else None,
        'colegas_parceria': [_pessoa_curta(c) for c in contexto['colegas_parceria']],
        'fora_da_area': contexto['fora_da_area'],
        'gestores_da_area_sa': contexto['gestores_da_area_sa'],
        # Criador em regras_por_usuario.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR (03/12/2026): {colaborador:
        # {id, nome}} — a atividade fica com o gestor responsável do colaborador (o servidor grava esse de todo jeito).
        'gestor_auto': contexto.get('gestor_auto') or {},
        'prioridades': _escolhas(contexto['prioridades']),
        'prioridade_padrao': Meta.Prioridade.MEDIA,
        'recorrencias': [{'valor': v, 'rotulo': r, 'ajuda': AJUDA_RECORRENCIA.get(v, '')}
                         for v, r in contexto['recorrencias']],
        'hoje': contexto['hoje'].isoformat(),
        'tarefa': ({'id': tarefa.pk, 'titulo': tarefa.title, 'reuniao': reuniao.title if reuniao else None}
                   if tarefa is not None else None),
        'preenchido': {
            'titulo': preenchido.get('titulo') or '',
            'descricao': preenchido.get('descricao') or '',
            'prazo': preenchido['prazo'].isoformat() if preenchido.get('prazo') else None,
        },
        'preencher_colaborador': contexto['preencher_colaborador'] or None,
    })


def _criar(request):
    """POST do formulário: a própria `meta_create` decide se entra direto, vai para aprovação ou é recusada."""
    from impulso.models import Meta
    from impulso.views import meta_create

    user = request.user
    antes = Meta.objects.filter(created_by=user).aggregate(m=Max('id'))['m'] or 0
    post = {
        'titulo': texto(request, 'titulo'),
        'descricao': texto(request, 'descricao'),
        'recorrencia': texto(request, 'recorrencia'),
        'prazo': texto(request, 'prazo'),
        'prioridade': texto(request, 'prioridade'),
        'colaborador': texto(request, 'colaborador'),
        'gestor': texto(request, 'gestor'),
        'gestor_aprovador': texto(request, 'gestor_aprovador'),
        'precisa_aprovacao': texto(request, 'precisa_aprovacao') or 'sim',
        'tarefa': texto(request, 'tarefa'),
        'participantes': lista(request, 'participantes'),
        'parceiros': lista(request, 'parceiros'),
        'itens': lista(request, 'itens'),
    }
    # Caixas de marcar: o formulário web só manda o campo quando está marcado.
    if marcado(request, 'apenas_dias_uteis'):
        post['apenas_dias_uteis'] = 'on'
    if marcado(request, 'enviar_aprovacao'):
        post['enviar_aprovacao'] = 'on'
    if marcado(request, 'criar_outra'):
        post['criar_outra'] = '1'
    resposta, avisos = chamar_view(request, meta_create, post=post, arquivos={
        'descricao_foto': arquivos(request, 'descricao_foto'),
        'descricao_audio': arquivos(request, 'descricao_audio'),
    })
    nova = Meta.objects.filter(created_by=user, id__gt=antes).order_by('-id').first()
    if nova is not None:
        return Response({
            'meta_id': nova.pk,
            'aprovacao': nova.aprovacao,
            'mensagem': sucesso(avisos, 'Meta criada.'),
            'avisos': infos(avisos),
            'criar_outra': '/impulso/metas/nova/' in destino(resposta),
        }, status=status.HTTP_201_CREATED)
    problema = primeiro_erro(avisos)
    if problema:
        return erro(problema)
    # Sem meta nova e sem erro: a tarefa da reunião já estava no Impulso da pessoa (`_tarefa_ja_no_impulso`).
    aviso = next(iter(infos(avisos)), None)
    if aviso:
        return erro(aviso, status.HTTP_409_CONFLICT, meta_id=meta_do_destino(resposta))
    return erro('Não foi possível criar a meta agora.')


# ── Editar ────────────────────────────────────────────────────────────────────

@api(['GET', 'POST'])
def meta_editar(request, meta_id):
    from impulso.models import Meta
    from impulso.views import meta_editar as view_editar

    meta = meta_visivel(request, meta_id)
    user = request.user
    if not meta.pode_editar(user):
        return erro('Você não pode editar esta atividade.', status.HTTP_403_FORBIDDEN)
    # As mesmas três perguntas do topo de impulso/views.py `meta_editar`.
    gerencia = meta.pode_gerenciar(user)
    corrige_cadastro = not gerencia and meta.dono_corrige_cadastro(user)
    manda_no_prazo = gerencia or corrige_cadastro

    if request.method == 'GET':
        ideia = meta.ideias_originadas.first()
        return Response({
            'id': meta.pk,
            'titulo': meta.titulo,
            'descricao': meta.descricao,
            'prazo': meta.prazo.isoformat() if meta.prazo else None,
            'prioridade': meta.prioridade,
            'recorrencia': meta.recorrencia,
            'apenas_dias_uteis': meta.apenas_dias_uteis,
            'descricao_foto': fmt.dados.url_absoluta(request, meta.descricao_foto),
            'descricao_audio': fmt.dados.url_absoluta(request, meta.descricao_audio),
            # Data travada (impulso/regras_por_usuario.py): o app já publicado mostra o prazo
            # fixo quando manda_no_prazo vem falso; o servidor ignora o prazo enviado de todo jeito.
            # Desde 21/12/2026 o prazo também só muda por quem criou a atividade (Meta.pode_mudar_prazo).
            'manda_no_prazo': manda_no_prazo and meta.pode_mudar_prazo(user),
            'prazo_travado': meta.prazo_travado,
            'corrige_cadastro': corrige_cadastro,
            'sou_ponto_focal': meta.e_ponto_focal(user),
            'sou_dono_so_texto': not manda_no_prazo and meta.dono_edita_texto(user),
            'ideia_de_origem': {'id': ideia.pk, 'tipo': ideia.get_tipo_display()} if ideia else None,
            'prioridades': _escolhas(Meta.Prioridade.choices),
            'recorrencias': [{'valor': v, 'rotulo': r, 'ajuda': AJUDA_RECORRENCIA.get(v, '')}
                             for v, r in Meta.Recorrencia.choices],
        })

    post = {
        'titulo': texto(request, 'titulo'),
        'descricao': texto(request, 'descricao'),
        'prazo': texto(request, 'prazo') or (meta.prazo.isoformat() if meta.prazo else ''),
        'recorrencia': texto(request, 'recorrencia') or meta.recorrencia,
        'prioridade': texto(request, 'prioridade') or meta.prioridade,
    }
    if marcado(request, 'apenas_dias_uteis'):
        post['apenas_dias_uteis'] = 'on'
    if marcado(request, 'tirar_foto'):
        post['tirar_foto'] = '1'
    if marcado(request, 'tirar_audio'):
        post['tirar_audio'] = '1'
    resposta, avisos = chamar_view(request, view_editar, meta.pk, post=post, arquivos={
        'descricao_foto': arquivos(request, 'descricao_foto'),
        'descricao_audio': arquivos(request, 'descricao_audio'),
    })
    problema = primeiro_erro(avisos)
    if problema or '/editar/' in destino(resposta):
        return erro(problema or 'Não foi possível salvar agora.')
    return Response({'mensagem': sucesso(avisos, 'Atividade atualizada.'), 'avisos': infos(avisos),
                     'meta': _detalhe(request, meta.pk)})


# ── Ações da meta (cada uma é a view do portal) ───────────────────────────────

def _acao(request, meta, view, *args, post=None, arquivos_=None, padrao='Pronto.', detalhe=True):
    resposta, avisos = chamar_view(request, view, *args, post=post, arquivos=arquivos_)
    problema = primeiro_erro(avisos)
    if problema:
        return erro(problema, status.HTTP_403_FORBIDDEN if resposta.status_code == 403 else 400)
    corpo = {'mensagem': sucesso(avisos, padrao), 'avisos': infos(avisos)}
    if detalhe:
        corpo['meta'] = _detalhe(request, meta.pk)
    return Response(corpo)


@api(['POST'])
def meta_excluir(request, meta_id):
    from impulso.models import Meta
    from impulso.views import meta_excluir as view

    meta = meta_visivel(request, meta_id)
    _resposta, avisos = chamar_view(request, view, meta.pk)
    if Meta.objects.filter(pk=meta.pk).exists():
        return erro(primeiro_erro(avisos) or 'Não foi possível excluir agora.', status.HTTP_403_FORBIDDEN)
    return Response({'mensagem': sucesso(avisos, 'Meta excluída.')})


@api(['POST'])
def meta_decidir(request, meta_id):
    """Aprovar ou recusar a solicitação (impulso/views.py `meta_decidir`)."""
    from impulso.views import meta_decidir as view

    meta = meta_visivel(request, meta_id)
    decisao = texto(request, 'decisao')
    if decisao not in ('aprovar', 'recusar'):
        return erro('Escolha aprovar ou recusar.')
    return _acao(request, meta, view, meta.pk, post={'decisao': decisao,
                                                      'motivo_recusa': texto(request, 'motivo_recusa')})


@api(['POST'])
def meta_cancelar_solicitacao(request, meta_id):
    from impulso.models import Meta
    from impulso.views import meta_solicitacao_cancelar as view

    meta = meta_visivel(request, meta_id)
    _resposta, avisos = chamar_view(request, view, meta.pk)
    if Meta.objects.filter(pk=meta.pk).exists():
        return erro(primeiro_erro(avisos) or 'Não foi possível cancelar agora.')
    return Response({'mensagem': sucesso(avisos, 'Solicitação cancelada.')})


@api(['POST'])
def meta_entregar(request, meta_id):
    """Entregar com o link da entrega (impulso/views.py `meta_entregar`)."""
    from impulso.models import Meta
    from impulso.views import meta_entregar as view

    meta = meta_visivel(request, meta_id)
    if meta.status == Meta.Status.CONCLUIDA:
        return erro('Esta meta já foi concluída.')
    return _acao(request, meta, view, meta.pk, post={'entrega_link': texto(request, 'entrega_link')},
                 padrao='Meta marcada como entregue.')


@api(['POST'])
def meta_duplicar(request, meta_id):
    """Duplicar (quem gerencia): a cópia nasce e abre na edição, como no portal."""
    from impulso.views import meta_duplicar as view

    meta = meta_visivel(request, meta_id)
    if not meta.pode_gerenciar(request.user):
        if meta.pode_solicitar_duplicacao(request.user):
            return erro('Peça a duplicação ao gestor.', status.HTTP_403_FORBIDDEN, solicitar=True)
        return erro('Você não pode duplicar esta atividade.', status.HTTP_403_FORBIDDEN)
    resposta, avisos = chamar_view(request, view, meta.pk, post={'colaborador': texto(request, 'colaborador')})
    copia = meta_do_destino(resposta)
    problema = primeiro_erro(avisos)
    if problema or copia in (None, meta.pk):
        return erro(problema or 'Não foi possível duplicar agora.')
    return Response({'meta_id': copia, 'mensagem': sucesso(avisos, 'Atividade duplicada.')},
                    status=status.HTTP_201_CREATED)


@api(['GET', 'POST'])
def meta_duplicar_solicitar(request, meta_id):
    """Pedir ao gestor para duplicar (impulso/views.py `meta_duplicar_solicitar`)."""
    from impulso.models import Meta
    from impulso.utils import get_gestores_do_setor
    from impulso.views import meta_duplicar_solicitar as view

    meta = meta_visivel(request, meta_id, Meta.objects.select_related('gestor'))
    user = request.user
    if meta.pode_gerenciar(user) or not meta.pode_solicitar_duplicacao(user):
        return erro('Você não pode pedir a duplicação desta atividade.', status.HTTP_403_FORBIDDEN)
    if request.method == 'GET':
        gestores = list(get_gestores_do_setor(user))
        hoje = timezone.localdate()
        ja_pedida = Meta.objects.filter(duplicada_de=meta, solicitada_por=user,
                                        aprovacao=Meta.Aprovacao.PENDENTE).first()
        padrao = next((g for g in gestores if g.pk == meta.gestor_id), gestores[0] if gestores else None)
        return Response({
            'gestores': [{'id': g.pk, 'nome': g.get_full_name() or g.email} for g in gestores],
            'gestor_padrao': padrao.pk if padrao else None,
            'titulo_sugerido': f'Cópia de {meta.titulo}'[:200],
            'prazo_sugerido': (meta.prazo if meta.prazo and meta.prazo >= hoje else hoje).isoformat(),
            'hoje': hoje.isoformat(),
            'passos': [i.texto for i in meta.itens.order_by('ordem', 'id')],
            'ja_pedida': ja_pedida.pk if ja_pedida else None,
        })
    resposta, avisos = chamar_view(request, view, meta.pk, post={
        'titulo': texto(request, 'titulo'), 'prazo': texto(request, 'prazo'), 'gestor': texto(request, 'gestor')})
    copia = meta_do_destino(resposta)
    problema = primeiro_erro(avisos)
    if problema or copia in (None, meta.pk):
        return erro(problema or 'Não foi possível pedir agora.', meta_id=copia if copia != meta.pk else None)
    return Response({'meta_id': copia, 'mensagem': sucesso(avisos, 'Pedido enviado.'), 'avisos': infos(avisos)},
                    status=status.HTTP_201_CREATED)


# ── To-do ─────────────────────────────────────────────────────────────────────

@api(['POST'])
def item_novo(request, meta_id):
    from impulso.views import meta_item_add as view

    meta = meta_visivel(request, meta_id)
    passo = texto(request, 'texto').strip()
    if not passo:
        return erro('Escreva o passo.')
    return _acao(request, meta, view, meta.pk, post={'texto': passo}, padrao='Item adicionado ao to-do.')


def _item(request, item_id):
    from impulso.models import MetaItem

    item = get_object_or_404(MetaItem.objects.select_related('meta'), pk=item_id)
    meta_visivel(request, item.meta_id)
    return item


@api(['POST'])
def item_editar(request, item_id):
    from impulso.views import meta_item_editar as view

    item = _item(request, item_id)
    return _acao(request, item.meta, view, item.pk, post={'texto': texto(request, 'texto')},
                 padrao='Passo atualizado.')


@api(['POST'])
def item_excluir(request, item_id):
    from impulso.views import meta_item_excluir as view

    item = _item(request, item_id)
    return _acao(request, item.meta, view, item.pk, padrao='Passo removido.')


@api(['POST'])
def itens_reordenar(request, meta_id):
    from impulso.views import meta_itens_reordenar as view

    meta = meta_visivel(request, meta_id)
    resposta, _avisos = chamar_view(request, view, meta.pk, post={'ordem': lista(request, 'ordem')})
    problema, _conteudo = json_da_view(resposta)
    if problema:
        return erro(problema, resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': 'Ordem salva.', 'meta': _detalhe(request, meta.pk)})


# ── Anexos ────────────────────────────────────────────────────────────────────

@api(['POST'])
def anexo_novo(request, meta_id):
    """Arquivo (foto, PDF…) ou link na meta (impulso/views.py `meta_add_anexo`)."""
    from impulso.views import meta_add_anexo as view

    meta = meta_visivel(request, meta_id)
    resposta, avisos = chamar_view(request, view, meta.pk, xhr=True, post={
        'titulo': texto(request, 'titulo'), 'url': texto(request, 'url')},
        arquivos={'arquivo': arquivos(request, 'arquivo')[:1]})
    problema, conteudo = json_da_view(resposta)
    if problema:
        return erro(problema, resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': conteudo.get('mensagem') or 'Anexado.', 'meta': _detalhe(request, meta.pk)},
                    status=status.HTTP_201_CREATED)


@api(['POST'])
def anexo_editar(request, meta_id, anexo_id):
    from impulso.views import meta_anexo_editar as view

    meta = meta_visivel(request, meta_id)
    return _acao(request, meta, view, meta.pk, anexo_id,
                 post={'titulo': texto(request, 'titulo'), 'url': texto(request, 'url')},
                 arquivos_={'arquivo': arquivos(request, 'arquivo')[:1]}, padrao='Anexo atualizado.')


@api(['POST'])
def anexo_excluir(request, meta_id, anexo_id):
    from impulso.views import meta_anexo_excluir as view

    meta = meta_visivel(request, meta_id)
    return _acao(request, meta, view, meta.pk, anexo_id, padrao='Anexo excluído.')


# ── Pessoas da meta ───────────────────────────────────────────────────────────

@api()
def meta_pessoas(request, meta_id):
    """Quem dá para escolher em cada seletor da meta — as listas de impulso/views.py `meta_detail`.

    ``para=participantes`` (outros responsáveis: só o gestor da meta), ``parceiros`` (convidar para fazer
    junto) e ``duplicar`` (para quem vai a cópia). Vem separado do detalhe: são centenas de pessoas.
    """
    from impulso.models import ParceriaMeta
    from impulso.utils import get_colaboradores, is_impulso_manager
    from impulso.views import _colegas_para_parceria

    meta = meta_visivel(request, meta_id)
    user = request.user
    para = request.query_params.get('para') or ''
    if para == 'participantes':
        if not (meta.gestor_id == user.id or user.is_superuser):
            return erro('Apenas o gestor da meta muda os responsáveis.', status.HTTP_403_FORBIDDEN)
        pessoas = get_colaboradores().exclude(id=meta.colaborador_id).select_related('sector')
        escolhidos = list(meta.participantes.values_list('id', flat=True))
    elif para == 'parceiros':
        if not (meta.colaborador_id == user.id or meta.gestor_id == user.id or is_impulso_manager(user)):
            return erro('Só quem toca a meta (ou o gestor) chama parceiro.', status.HTTP_403_FORBIDDEN)
        ja = ParceriaMeta.objects.filter(meta=meta).values_list('convidado_id', flat=True)
        pessoas = _colegas_para_parceria(user).exclude(id__in=list(ja)).exclude(id=meta.colaborador_id)
        escolhidos = []
    elif para == 'duplicar':
        if not meta.pode_gerenciar(user):
            return erro('Você não pode duplicar esta atividade.', status.HTTP_403_FORBIDDEN)
        pessoas = get_colaboradores().select_related('sector')
        escolhidos = [meta.colaborador_id]
    else:
        return erro('Diga para qual lista: participantes, parceiros ou duplicar.')
    return Response({'pessoas': [_pessoa_curta(p) for p in pessoas], 'escolhidos': escolhidos})


@api(['POST'])
def meta_responsaveis(request, meta_id):
    from impulso.views import meta_participantes_editar as view

    meta = meta_visivel(request, meta_id)
    return _acao(request, meta, view, meta.pk, post={'participantes': lista(request, 'participantes')},
                 padrao='Responsáveis atualizados.')


@api(['POST'])
def meta_parceiros(request, meta_id):
    from impulso.views import meta_convidar_parceiro as view

    meta = meta_visivel(request, meta_id)
    ids = lista(request, 'parceiros')
    if not ids:
        return erro('Escolha quem chamar.')
    return _acao(request, meta, view, meta.pk, post={'parceiros': ids}, padrao='Convites enviados.')


@api(['POST'])
def comentario_excluir(request, comentario_id):
    from impulso.models import MetaComentario
    from impulso.views import meta_excluir_comentario as view

    comentario = get_object_or_404(MetaComentario.objects.select_related('meta'), pk=comentario_id)
    meta = meta_visivel(request, comentario.meta_id)
    resposta, avisos = chamar_view(request, view, comentario.pk)
    if MetaComentario.objects.filter(pk=comentario.pk).exists():
        return erro(primeiro_erro(avisos) or 'Não foi possível excluir agora.', status.HTTP_403_FORBIDDEN)
    return Response({'mensagem': sucesso(avisos, 'Comentário excluído.'), 'meta': _detalhe(request, meta.pk)})


# ── Solicitações ──────────────────────────────────────────────────────────────

@api()
def solicitacoes(request):
    """A fila de /impulso/metas/solicitacoes/ (impulso/views.py `meta_solicitacoes`), sem os filtros de nome."""
    from django.db.models import Q

    from impulso.models import Meta
    from impulso.utils import is_impulso_manager

    user = request.user
    gestor = is_impulso_manager(user)
    if gestor:
        pendentes = Meta.objects.filter(aprovacao=Meta.Aprovacao.PENDENTE)
        if not user.is_superuser:
            pendentes = pendentes.filter(Q(gestor=user) | Q(solicitada_por=user))
        titulo = 'Solicitações para aprovar'
    else:
        pendentes = Meta.objects.filter(solicitada_por=user, aprovacao=Meta.Aprovacao.PENDENTE)
        titulo = 'Minhas solicitações aguardando aprovação'
    recusadas = (Meta.objects.filter(aprovacao=Meta.Aprovacao.RECUSADA)
                 .filter(Q(gestor=user) | Q(solicitada_por=user))
                 .select_related('colaborador', 'gestor', 'decidida_por').order_by('-decidida_em', '-id')[:20])
    pendentes = list(pendentes.select_related('colaborador', 'gestor', 'solicitada_por', 'duplicada_de')
                     .order_by('prazo', 'id'))

    def linha(m, decide):
        return {
            'id': m.pk, 'titulo': m.titulo, 'prazo': m.prazo.isoformat() if m.prazo else None,
            'prioridade': m.prioridade, 'prioridade_nome': m.get_prioridade_display(),
            'colaborador': fmt.pessoa(request, m.colaborador), 'gestor': fmt.pessoa(request, m.gestor),
            'solicitada_por': fmt.pessoa(request, getattr(m, 'solicitada_por', None)),
            'duplicada_de': ({'id': m.duplicada_de_id, 'titulo': m.duplicada_de.titulo}
                             if getattr(m, 'duplicada_de_id', None) and decide is not None else None),
            'decide_aqui': bool(decide),
            'pode_cancelar': m.pode_cancelar_solicitacao(user) if decide is not None else False,
            'motivo_recusa': m.motivo_recusa or None,
            'decidida_por': fmt.pessoa(request, m.decidida_por) if decide is None else None,
            'decidida_em': fmt.dados.iso(m.decidida_em) if decide is None else None,
        }

    return Response({
        'titulo': titulo, 'is_gestor': gestor,
        'pendentes': [linha(m, m.pode_decidir(user)) for m in pendentes],
        'recusadas': [linha(m, None) for m in recusadas],
    })


urlpatterns = [
    path('metas/nova/', meta_nova, name='impulso_meta_nova'),
    path('metas/solicitacoes/', solicitacoes, name='impulso_solicitacoes'),
    path('metas/<int:meta_id>/editar/', meta_editar, name='impulso_meta_editar'),
    path('metas/<int:meta_id>/excluir/', meta_excluir, name='impulso_meta_excluir'),
    path('metas/<int:meta_id>/decidir/', meta_decidir, name='impulso_meta_decidir'),
    path('metas/<int:meta_id>/cancelar-solicitacao/', meta_cancelar_solicitacao,
         name='impulso_meta_cancelar_solicitacao'),
    path('metas/<int:meta_id>/entregar/', meta_entregar, name='impulso_meta_entregar'),
    path('metas/<int:meta_id>/duplicar/', meta_duplicar, name='impulso_meta_duplicar'),
    path('metas/<int:meta_id>/duplicar/solicitar/', meta_duplicar_solicitar, name='impulso_meta_duplicar_solicitar'),
    path('metas/<int:meta_id>/itens/', item_novo, name='impulso_item_novo'),
    path('metas/<int:meta_id>/itens/reordenar/', itens_reordenar, name='impulso_itens_reordenar'),
    path('metas/itens/<int:item_id>/editar/', item_editar, name='impulso_item_editar'),
    path('metas/itens/<int:item_id>/excluir/', item_excluir, name='impulso_item_excluir'),
    path('metas/<int:meta_id>/anexos/', anexo_novo, name='impulso_anexo_novo'),
    path('metas/<int:meta_id>/anexos/<int:anexo_id>/editar/', anexo_editar, name='impulso_anexo_editar'),
    path('metas/<int:meta_id>/anexos/<int:anexo_id>/excluir/', anexo_excluir, name='impulso_anexo_excluir'),
    path('metas/<int:meta_id>/pessoas/', meta_pessoas, name='impulso_meta_pessoas'),
    path('metas/<int:meta_id>/responsaveis/', meta_responsaveis, name='impulso_meta_responsaveis'),
    path('metas/<int:meta_id>/parceiros/', meta_parceiros, name='impulso_meta_parceiros'),
    path('metas/comentarios/<int:comentario_id>/excluir/', comentario_excluir, name='impulso_comentario_excluir'),
]
