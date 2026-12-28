"""O SUPERADMIN configura e escolhe os gestores; o gestor aprova e reprova; cada pessoa vê só o que é dela."""


def e_superadmin(user):
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'))


def e_gestor(user):
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if e_superadmin(user):
        return True
    if not hasattr(user, '_gestor_evidencias'):
        from .models import GestorEvidencias
        user._gestor_evidencias = GestorEvidencias.objects.filter(user=user).exists()
    return user._gestor_evidencias
