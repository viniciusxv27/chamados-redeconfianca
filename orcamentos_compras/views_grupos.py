"""Os grupos do WhatsApp (Evolution) para o SUPERADMIN escolher o grupo de compras."""
from django.core.cache import cache

CHAVE = 'orcamentos_compras:grupos_whatsapp'


def grupos_do_whatsapp(atualizar=False):
    """(grupos, erro) — os grupos do número do portal, guardados por 10 min (a consulta é lenta)."""
    from core import evolution
    if not atualizar:
        guardado = cache.get(CHAVE)
        if guardado is not None:
            return guardado, ''
    ok, grupos, detalhe = evolution.listar_grupos()
    if ok:
        cache.set(CHAVE, grupos, 600)
        return grupos, ''
    return [], detalhe


def nome_do_grupo(jid):
    grupos, _ = grupos_do_whatsapp()
    return next((g['nome'] for g in grupos if g['id'] == jid), '')
