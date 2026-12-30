"""Peças de tela das evidências: o ícone de cada sistema, o prazo em palavras e a foto da pessoa."""
from django import template
from django.utils import timezone

register = template.Library()

ICONES = {
    '360': 'fa-rotate', 'GEFAC': 'fa-file-invoice', 'CITRIX': 'fa-cloud', 'TREINAMENTO': 'fa-graduation-cap',
    'NEXT': 'fa-forward', 'VIVO+': 'fa-mobile-screen-button', 'SAP': 'fa-boxes-stacked', 'SALESFORCE': 'fa-handshake',
    'SIMPLIFIQUE': 'fa-wand-magic-sparkles', 'POOL DE COBRANÇA': 'fa-coins', 'VIVO CRÉDITO': 'fa-credit-card',
    'VIVO GED': 'fa-folder-open', 'SAV - RENOVA': 'fa-recycle',
}
SITUACAO = {'PENDENTE': 'fa-hourglass-half', 'EM_ANALISE': 'fa-magnifying-glass', 'REPROVADA': 'fa-rotate-left',
            'APROVADA': 'fa-circle-check', 'DISPENSADA': 'fa-ban'}


@register.filter
def ev_icone(sistema):
    return ICONES.get(sistema, 'fa-desktop')


@register.filter
def ev_situacao(status):
    return SITUACAO.get(status, 'fa-circle')


@register.filter
def ev_prazo(p):
    """"faltam 2 dias", "é hoje", "venceu há 3 dias"."""
    n = (p.prazo - timezone.localdate()).days
    if n < 0:
        return 'venceu ontem' if n == -1 else f'venceu há {-n} dias'
    return {0: 'o prazo é hoje', 1: 'o prazo é amanhã'}.get(n, f'faltam {n} dias')


@register.filter
def ev_tempo(p):
    """Quanto do prazo já passou, de 0 a 100, contando os dias inteiros da segunda-feira até o prazo."""
    total = max((p.prazo - p.semana).days + 1, 1)
    return max(0, min(100, round(100 * ((timezone.localdate() - p.semana).days + 1) / total)))


@register.filter
def ev_iniciais(u):
    return (((u.first_name or u.username or '?')[:1]) + (u.last_name or '')[:1]).upper() if u else '?'


@register.inclusion_tag('evidencias/_foto.html')
def ev_foto(u, classe=''):
    return {'u': u, 'classe': classe}
