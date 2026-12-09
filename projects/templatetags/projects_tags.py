from django import template
from projects.models import ProjectSectorAccess

register = template.Library()


@register.filter
def can_access_projects(user):
    """Verifica se o usuário pode acessar o sistema de projetos.

    O menu pergunta em toda página: a resposta fica no cache por página
    (core/cache_por_pagina.py; mudar o acesso do setor ou o setor da pessoa
    refaz na hora).
    """
    if not user or not user.is_authenticated:
        return False
    from core.cache_por_pagina import guardado
    return guardado(user, 'menu:projects.can_access_projects', lambda: _pode_acessar_projetos(user))


def _pode_acessar_projetos(user):
    if user.is_superuser:
        return True

    from users.module_access import user_has_module
    if user_has_module(user, 'projetos'):
        return True

    try:
        access = ProjectSectorAccess.objects.get(sector=user.sector)
        return access.can_view_projects
    except (ProjectSectorAccess.DoesNotExist, AttributeError):
        return False


@register.filter
def can_create_projects(user):
    """Verifica se o usuário pode criar projetos"""
    if not user or not user.is_authenticated:
        return False
    
    if user.is_superuser:
        return True
    
    try:
        access = ProjectSectorAccess.objects.get(sector=user.sector)
        return access.can_create_projects
    except (ProjectSectorAccess.DoesNotExist, AttributeError):
        return False


@register.filter
def can_manage_all_projects(user):
    """Verifica se o usuário pode gerenciar todos os projetos"""
    if not user or not user.is_authenticated:
        return False
    
    if user.is_superuser:
        return True
    
    try:
        access = ProjectSectorAccess.objects.get(sector=user.sector)
        return access.can_manage_all_projects
    except (ProjectSectorAccess.DoesNotExist, AttributeError):
        return False