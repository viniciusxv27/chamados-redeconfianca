"""Quem entra no Acompanhamento de Fibras e quais fibras cada um enxerga.

- SUPERADMIN: sempre; vê a rede inteira e liga/desliga a liberação dos gerentes.
- Gerente (hierarquia PADRAO com "Gerente" no cargo): só depois da liberação, e
  só as fibras da loja dele (setor principal). Ver e "Tratar Fibra"; nada mais.
- Coordenador (07/12/2026: "Coordenadores devem ter acesso a toda sua carteira"): quem é o
  coordenador de uma carteira do Quadro de HC (/quadro-hc/) vê, depois da mesma liberação,
  as fibras de todas as lojas das carteiras dele.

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


def carteiras_do_coordenador(user):
    """Ids das carteiras do Quadro de HC em que a pessoa é a coordenadora (cache de 10 min: o menu pergunta)."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return []
    chave = f'acomp_fibras:coord:{user.pk}'
    ids = cache.get(chave)
    if ids is None:
        try:
            from quadro_hc.models import Carteira
            ids = list(Carteira.objects.filter(coordenador=user).order_by('ordem', 'nome').values_list('id', flat=True))
        except Exception:  # noqa: BLE001 — sem o Quadro de HC, ninguém é coordenador
            return []
        cache.set(chave, ids, 600)
    return ids


def e_coordenador(user) -> bool:
    return bool(carteiras_do_coordenador(user))


def pode_ver(user) -> bool:
    if is_superadmin(user):
        return True
    if not (user and getattr(user, 'is_authenticated', False)) or not liberado_para_gerentes():
        return False
    return e_gerente(user) or e_coordenador(user)


def pdvs_das_carteiras(carteira_ids, pdvs):
    """Os PDVs de Fibras das lojas destas carteiras."""
    from users.models import Sector
    alvos = {normalizar_loja(n) for n in Sector.objects.filter(carteiras_hc__id__in=carteira_ids)
             .values_list('name', flat=True)}
    alvos.discard('')
    return [p for p in pdvs if p and normalizar_loja(p) in alvos]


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
    return qs.filter(pdv__in=meus) if (meus := pdvs_do_usuario(user)) else qs.none()


def pdvs_do_usuario(user):
    """Os PDVs que a pessoa (não SUPERADMIN) enxerga: os da carteira, se coordena, e o da própria loja, se gerente."""
    from fibras.models import Fibra

    pdvs = [p for p in Fibra.objects.order_by().values_list('pdv', flat=True).distinct() if p]
    meus = set()
    carteiras = carteiras_do_coordenador(user)
    if carteiras:
        meus.update(pdvs_das_carteiras(carteiras, pdvs))
    if e_gerente(user):
        meus.update(pdvs_da_loja(getattr(user, 'sector', None), pdvs))
    return sorted(meus)
