"""Impulso no app — INOVAR: as ideias (melhoria contínua ou projeto), enviar e a decisão do gestor.

Quem vê o quê é o de impulso/views.py ``inovar_list``: cada um vê as suas (e as em que foi incluído); o
gestor vê todas **sem o autor** — o nome só aparece na própria ideia ou para quem foi liberado em
/impulso/inovar/adm/ (``AcessoAutoriaIdeia.pode_ver``). Enviar chama ``ideia_create``; decidir uma ideia
chama ``ideia_update_status`` (aprovar exige executor e prazo e abre a atividade no Kanban dele). Editar a
ideia, a decisão em lote com rascunho e a tela escondida do SUPERADMIN abrem o portal dentro do app.
"""
from django.urls import path
from rest_framework import status
from rest_framework.response import Response

from . import impulso_dados as fmt
from .impulso_portal import api, arquivos, chamar_view, erro, lista, primeiro_erro, sucesso, texto


def _ideia(request, ideia, user, ve_autoria):
    equipe = list(ideia.participantes.all())
    minha = ideia.autor_id == user.id
    return {
        'id': ideia.pk,
        'tipo': ideia.tipo, 'tipo_nome': ideia.get_tipo_display(),
        'status': ideia.status, 'status_nome': ideia.get_status_display(),
        'descricao': ideia.descricao, 'setor_impacto': ideia.setor_impacto, 'motivo': ideia.motivo,
        'como_funciona_hoje': ideia.como_funciona_hoje or None, 'como_deveria_ser': ideia.como_deveria_ser or None,
        'resposta_gestor': ideia.resposta_gestor or None,
        'criado_em': fmt.dados.iso(ideia.criado_em),
        'minha': minha,
        # A autoria fica escondida do gestor de propósito (inovar_list): nome só na própria ou para quem foi liberado.
        'autor': fmt.pessoa(request, ideia.autor) if (minha or ve_autoria) else None,
        'equipe': [fmt.pessoa(request, p) for p in equipe] if (minha or ve_autoria) else [],
        'sou_participante': any(p.id == user.id for p in equipe),
        'executor': fmt.pessoa(request, ideia.executor) if ideia.executor_id else None,
        'prazo': ideia.prazo.isoformat() if ideia.prazo else None,
        'meta_gerada': ideia.meta_gerada_id,
        'anexos': [{'id': a.pk, 'nome': a.nome or 'Anexo', 'url': fmt.dados.url_absoluta(request, a.arquivo)}
                   for a in ideia.anexos.all()],
        'pode_editar': ideia.pode_editar(user),
        'url_editar': f'/impulso/inovar/{ideia.pk}/editar/',
    }


@api()
def inovar(request):
    """A lista de /impulso/inovar/ com os mesmos filtros da tela (status, tipo, impacto, mais antigas)."""
    from django.db.models import Q

    from impulso.models import AcessoAutoriaIdeia, Ideia
    from impulso.utils import e_superadmin, get_colaboradores, ideias_do_impulso, is_impulso_manager

    user = request.user
    gestor = is_impulso_manager(user)
    ve_autoria = AcessoAutoriaIdeia.pode_ver(user)
    if gestor or ve_autoria:
        ideias = ideias_do_impulso()
    else:
        ideias = Ideia.objects.filter(Q(autor=user) | Q(participantes=user)).distinct()
    status_filtro = (request.query_params.get('status') or '').strip().upper()
    if status_filtro in Ideia.Status.values:
        ideias = ideias.filter(status=status_filtro)
    tipo = (request.query_params.get('tipo') or '').strip().upper()
    if tipo in Ideia.Tipo.values:
        ideias = ideias.filter(tipo=tipo)
    impacto = (request.query_params.get('impacto') or '').strip()
    if impacto:
        ideias = ideias.filter(setor_impacto__icontains=impacto)
    antigas = request.query_params.get('ordem') == 'antigas'
    ideias = ideias.order_by('criado_em' if antigas else '-criado_em')
    try:
        limite = min(max(int(request.query_params.get('limite') or 60), 1), 200)
    except ValueError:
        limite = 60
    total = ideias.count()
    lote = list(ideias.select_related('autor', 'executor').prefetch_related('participantes', 'anexos')[:limite])
    return Response({
        'is_gestor': gestor,
        've_autoria': ve_autoria,
        # A tela escondida de autoria (inovar_adm) só existe para o SUPERADMIN.
        'pode_adm': e_superadmin(user),
        'total': total,
        'ideias': [_ideia(request, i, user, ve_autoria) for i in lote],
        'nao_decididas': ideias_do_impulso().filter(status=Ideia.Status.NOVA).count() if gestor else None,
        'status': [{'valor': v, 'rotulo': r} for v, r in Ideia.Status.choices],
        'tipos': [{'valor': v, 'rotulo': r} for v, r in Ideia.Tipo.choices],
        # Aprovar pede executor (impulso/views.py `inovar_list`: 'colaboradores' só para o gestor).
        'executores': ([{'id': c.pk, 'nome': c.get_full_name() or c.email} for c in get_colaboradores()]
                       if gestor else None),
    })


@api()
def ideia_pessoas(request):
    """Quem pode assinar a ideia junto (impulso/views.py `_form_da_ideia`: candidatos e o limite)."""
    from impulso.models import Ideia
    from impulso.utils import get_colaboradores

    pessoas = get_colaboradores().exclude(id=request.user.id).select_related('sector')
    return Response({
        'pessoas': [{'id': p.pk, 'nome': p.get_full_name() or p.email,
                     'setor': p.sector.name if p.sector_id else None} for p in pessoas],
        'max_participantes': Ideia.MAX_PARTICIPANTES,
        'max_anexos': 5,
    })


@api(['POST'])
def ideia_nova(request):
    """Envia a ideia (impulso/views.py `ideia_create`: campos, limite de pessoas e anexos conferidos lá)."""
    from impulso.models import Ideia
    from impulso.views import ideia_create

    antes = Ideia.objects.filter(autor=request.user).order_by('-id').values_list('id', flat=True).first() or 0
    post = {campo: texto(request, campo) for campo in
            ('tipo', 'descricao', 'setor_impacto', 'motivo', 'como_funciona_hoje', 'como_deveria_ser')}
    post['participantes'] = lista(request, 'participantes')
    _resposta, avisos = chamar_view(request, ideia_create, post=post, arquivos={'anexos': arquivos(request, 'anexos')})
    nova = Ideia.objects.filter(autor=request.user, id__gt=antes).order_by('-id').first()
    if nova is None:
        return erro(primeiro_erro(avisos) or 'Não foi possível enviar agora.')
    return Response({'id': nova.pk, 'mensagem': sucesso(avisos, 'Ideia enviada. Obrigado por inovar!')},
                    status=status.HTTP_201_CREATED)


@api(['POST'])
def ideia_decidir(request, ideia_id):
    """Decisão de uma ideia pelo gestor (impulso/views.py `ideia_update_status`)."""
    from django.shortcuts import get_object_or_404

    from impulso.models import AcessoAutoriaIdeia, Ideia
    from impulso.utils import is_impulso_manager
    from impulso.views import ideia_update_status

    if not is_impulso_manager(request.user):
        return erro('Ação disponível apenas para gestores do Impulso.', status.HTTP_403_FORBIDDEN)
    ideia = get_object_or_404(Ideia, pk=ideia_id)
    novo = texto(request, 'status').upper()
    if novo not in Ideia.Status.values:
        return erro('Escolha a nova situação da ideia.')
    _resposta, avisos = chamar_view(request, ideia_update_status, ideia.pk, post={
        'status': novo, 'resposta_gestor': texto(request, 'resposta_gestor'),
        'executor': texto(request, 'executor'), 'prazo': texto(request, 'prazo')})
    problema = primeiro_erro(avisos)
    if problema:
        return erro(problema)
    ideia.refresh_from_db()
    return Response({'mensagem': sucesso(avisos, 'Ideia atualizada.'),
                     'ideia': _ideia(request, ideia, request.user, AcessoAutoriaIdeia.pode_ver(request.user))})


urlpatterns = [
    path('inovar/', inovar, name='impulso_inovar'),
    path('inovar/pessoas/', ideia_pessoas, name='impulso_inovar_pessoas'),
    path('inovar/nova/', ideia_nova, name='impulso_inovar_nova'),
    path('inovar/<int:ideia_id>/decidir/', ideia_decidir, name='impulso_inovar_decidir'),
]
