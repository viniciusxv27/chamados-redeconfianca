"""{% static_v 'js/portal/menu.js' %}: o endereço do estático com ?v=<hash do conteúdo>.

O navegador guarda o arquivo (WHITENOISE_MAX_AGE) e, quando o conteúdo muda no
deploy, o endereço muda junto — ninguém precisa lembrar de trocar o ?v= à mão.
O hash é calculado uma vez por processo (o deploy sobe processos novos).
"""
import hashlib
from functools import lru_cache

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@lru_cache(maxsize=256)
def _versao(caminho):
    arquivo = finders.find(caminho)
    if not arquivo:
        return ''
    try:
        with open(arquivo, 'rb') as f:
            return hashlib.md5(f.read()).hexdigest()[:10]
    except OSError:
        return ''


@register.simple_tag
def static_v(caminho):
    url = static(caminho)
    v = _versao(caminho)
    return f'{url}?v={v}' if v else url
