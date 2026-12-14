"""Nome clicável do colaborador: ``{{ u.get_full_name|default:u.username|colab:u }}``.

Embrulha o texto que já ia para a tela num link para a ficha (``/users/colaborador/<id>/``), que
mostra só o que o nível de quem clica deixa ver. Se o argumento não for um usuário (string, dict,
None, outro model com ``full_name``), devolve o texto como estava. Com autoescape desligado
(e-mails em texto, WhatsApp) não gera link. Registrado como builtin em settings (TEMPLATES).
"""
from django import template
from django.urls import NoReverseMatch, reverse
from django.utils.html import conditional_escape, format_html

register = template.Library()


@register.filter(needs_autoescape=True)
def colab(valor, usuario, autoescape=True):
    from django.contrib.auth import get_user_model
    if not autoescape or not isinstance(usuario, get_user_model()) or not usuario.pk:
        return valor
    texto = conditional_escape(valor)
    if not str(texto).strip():
        return valor
    try:
        url = reverse('colaborador', args=[usuario.pk])
    except NoReverseMatch:
        return valor
    return format_html('<a href="{}" class="colab-link" data-colab="{}" title="Ver cadastro">{}</a>',
                       url, usuario.pk, texto)
