"""Quem mexe em quê.

- Categorias do cadastro (renomear/excluir Empresa de contratação e Cargo): mudam vários
  cadastros de uma vez, então só quem edita cadastro (SUPERADMIN e ADMINISTRAÇÃO).
- Guia de exame admissional e clínicas conveniadas: quem gere usuários (a mesma regra
  de aprovar o pré-cadastro).
"""


def pode_gerir_categorias(user):
    return bool(user.is_authenticated and (user.is_superuser or user.can_edit_users()))


def pode_emitir_guia(user):
    return bool(user.is_authenticated and (user.is_superuser or user.can_review_pre_registrations()))


def pode_editar_clinicas(user):
    return pode_emitir_guia(user)
