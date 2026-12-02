"""Quem entra no Acompanhamento de Fibras e quais fibras cada um enxerga.

- SUPERADMIN: sempre; vê a rede inteira e liga/desliga a liberação dos gerentes.
- Gerente (hierarquia PADRAO com "Gerente" no cargo): só depois da liberação, e
  só as fibras da loja dele (setor principal). Ver e "Tratar Fibra"; nada mais.

O PDV da venda vem do Vivo GO em caixa alta e sem o "Loja" ("CARAPICUIBA"); o
setor é "Loja Carapicuíba". A comparação tira acento, caixa e o "Loja".
"""
import unicodedata

from django.core.cache import cache

CHAVE_CACHE = 'acomp_fibras:liberado_gerentes'


def is_superadmin(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN'))


def e_gerente(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False)
                and getattr(user, 'hierarchy', None) == 'PADRAO'
                and 'gerente' in (getattr(user, 'job_title', '') or '').lower())


def liberado_para_gerentes() -> bool:
    """Lido do Redis (o menu pergunta em toda tela); o botão de liberar apaga a chave."""
    valor = cache.get(CHAVE_CACHE)
    if valor is None:
        from .models import ConfiguracaoAcompanhamento
        try:
            valor = ConfiguracaoAcompanhamento.objects.filter(liberado_gerentes=True).exists()
        except Exception:  # noqa: BLE001 — tabela ainda não migrada noutro servidor
            return False
        cache.set(CHAVE_CACHE, valor, 600)
    return bool(valor)


def limpar_cache():
    cache.delete(CHAVE_CACHE)


def pode_ver(user) -> bool:
    if is_superadmin(user):
        return True
    return e_gerente(user) and liberado_para_gerentes()


def normalizar_loja(nome) -> str:
    s = unicodedata.normalize('NFKD', str(nome or '')).encode('ascii', 'ignore').decode().upper()
    s = ' '.join(s.replace('-', ' ').split())
    if s.startswith('LOJA '):
        s = s[5:]
    return s


def pdvs_da_loja(setor, pdvs):
    """Dos PDVs que existem em Fibras, os que são desta loja (mesmo nome sem acento e sem "Loja")."""
    if not setor:
        return []
    alvo = normalizar_loja(setor.name)
    if not alvo:
        return []
    return [p for p in pdvs if p and normalizar_loja(p) == alvo]


def fibras_do_usuario(user):
    """As fibras que a pessoa enxerga aqui (vazio se não pode)."""
    from fibras.models import Fibra

    qs = Fibra.objects.all()
    if is_superadmin(user):
        return qs
    if not pode_ver(user):
        return qs.none()
    pdvs = Fibra.objects.order_by().values_list('pdv', flat=True).distinct()
    meus = pdvs_da_loja(getattr(user, 'sector', None), list(pdvs))
    return qs.filter(pdv__in=meus) if meus else qs.none()
