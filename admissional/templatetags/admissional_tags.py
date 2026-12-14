"""Pedaços das telas de criação e pré-cadastro de usuário que vêm deste app, sem mexer nas views delas."""
from django import template

from ..permissoes import pode_emitir_guia, pode_gerir_categorias

register = template.Library()


@register.simple_tag
def pode_gerir_categorias_cadastro(user):
    return pode_gerir_categorias(user)


@register.inclusion_tag('admissional/_aprovados_guia.html', takes_context=True)
def aprovados_para_guia(context, limite=30):
    """Pré-cadastros aprovados (os mais recentes) com o botão da guia de exame admissional."""
    from django.db.models import Count, F, Max

    from users.models import User
    request = context.get('request')
    user = request.user if request else context.get('user')
    if not user or not pode_emitir_guia(user):
        return {'mostrar': False}
    from django.db import transaction
    try:
        with transaction.atomic():   # sem a tabela das guias (antes do migrate), a tela segue sem o bloco
            aprovados = list(
                User.objects.filter(pre_registration_status=User.PRE_REG_APPROVED)
                .select_related('sector', 'pre_registration_reviewed_by')
                .annotate(n_guias=Count('guias_exame_admissional'),
                          ultima_guia=Max('guias_exame_admissional__emitida_em'))
                .order_by(F('pre_registration_reviewed_at').desc(nulls_last=True), '-id')[:limite]
            )
    except Exception:  # noqa: BLE001
        return {'mostrar': False}
    return {'mostrar': True, 'request': request, 'aprovados': aprovados, 'sem_guia': sum(1 for u in aprovados if not u.n_guias)}
