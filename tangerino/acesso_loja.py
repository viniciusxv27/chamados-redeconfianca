"""O ponto da equipe para o gerente de loja e o banco de horas fora da vista do vendedor (23/12/2026).

Pedido: "O Gerente (somente da loja dele) deve ter visão: /ponto/equipe/, /ponto/faltas/, /ponto/assiduidade/ e
/ponto/relatorio/" e "Os vendedores não devem ter acesso ao banco de horas deles".

* **Gerente**: "gerente" no cargo ou no grupo GERENTES, lotado numa loja. O grupo "Gerente / ADM" não entra: nele
  estão também os auxiliares da loja. Vale a loja principal do cadastro (o M2M de setores de muita gente tem a rede
  inteira). Só leitura: não configura nem envia.
* **Vendedor**: "consultor" ou "vendedor" no cargo. Continua vendo as batidas e as horas trabalhadas; o saldo, a
  diferença e o previsto somado (que é o saldo com uma conta de menos) não aparecem no portal, no aplicativo nem
  no assistente. O PDF da folha, que ele precisa conferir para assinar, segue como a Sólides emite.
"""


def _administra(user):
    return bool(getattr(user, 'is_superuser', False) or getattr(user, 'can_manage_rh', lambda: False)())


def e_gerente_de_loja(user):
    from quadro_hc.servicos import e_loja
    from users.module_access import e_do_grupo_gerentes
    if not (user and getattr(user, 'is_authenticated', False)) or not user.sector_id or not e_loja(user.sector):
        return False
    return 'gerente' in (user.job_title or '').lower() or bool(e_do_grupo_gerentes(user))


def loja_do_gerente(user):
    """O id da loja que o gerente acompanha no ponto, ou ``None`` (não é gerente, ou já administra o ponto)."""
    if not (user and getattr(user, 'is_authenticated', False)) or _administra(user):
        return None
    if '_ponto_loja_gerente' not in user.__dict__:
        user._ponto_loja_gerente = user.sector_id if e_gerente_de_loja(user) else None
    return user._ponto_loja_gerente


def prender_filtros(filtros, loja):
    """Os filtros do relatório presos à ``loja`` (id): outra loja vira a dele, e pessoa de fora sai do filtro."""
    if not loja:
        return filtros
    from .pendencias import pessoas_do_ponto
    usuario = filtros['usuario']
    if usuario and not pessoas_do_ponto(setor_id=loja, usuarios=[usuario]):
        usuario = None
    return {**filtros, 'setor': loja, 'usuario': usuario}


def ve_banco_de_horas(user):
    """Todo mundo vê o próprio saldo, menos o vendedor. Quem administra o ponto ou gerencia a loja continua vendo."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    cargo = (user.job_title or '').lower()
    if 'consultor' not in cargo and 'vendedor' not in cargo:
        return True
    if _administra(user) or loja_do_gerente(user):
        return True
    from .views import pode_ver_relatorio
    return pode_ver_relatorio(user)


def sem_saldo(totais):
    """Os totais de ``_previsto_x_feito`` sem o que entrega o saldo: fica só o trabalhado."""
    return {k: (None if k.startswith(('previsto', 'diferenca')) else v) for k, v in totais.items()}
