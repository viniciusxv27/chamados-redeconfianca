"""Gasto do cartão ligado às compras do Mercadinho de C$ (14/12/2026).

Ao marcar "Mercadinho" no gasto, quem lança escolhe os resgates que aquela compra atende: um ou vários, de uma
ou várias pessoas. Daí saem os compradores, os IDs, o total de Confianças e quanto isso dá em dinheiro.

A conversão tem duas taxas (Confianças por R$ 1,00), guardadas em ``ConfigMercadinho``: a do item que a rede não
vende e a do item que nós vendemos. O servidor sempre refaz a conta: da tela só vêm o ID e a marca "a rede vende".
"""
import json
import re
from decimal import ROUND_HALF_UP, Decimal

from .models import ConfigMercadinho, GastoResgate

CENTAVO = Decimal('0.01')
MAX_RESGATES = 30
LIMITE_BUSCA = 20
MAX_VARRIDOS = 3000


class ResgateInvalido(ValueError):
    pass


def confiancas_de(resgate):
    """Quanto a pessoa gastou em C$ (já com o desconto do cupom, se houve)."""
    for valor in (resgate.final_value, resgate.original_value):
        if valor is not None:
            return Decimal(valor)
    return Decimal(resgate.prize.final_value or 0)


def em_reais(confiancas, taxa):
    if not taxa:
        return Decimal('0.00')
    return (Decimal(confiancas) / Decimal(taxa)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def a_rede_vende(resgate, ja_marcados=None):
    """Sugestão para a marca "a rede vende": a última escolha para o mesmo prêmio ou, sem ela, se ele está na
    tabela de preços de Vendas. Quem lança confere e troca."""
    if ja_marcados is not None and resgate.prize_id in ja_marcados:
        return ja_marcados[resgate.prize_id]
    from vendas.busca import buscar
    nome = re.sub(r'\([^)]*\)', ' ', resgate.prize.name or '')
    try:
        return bool(buscar(nome, limite=1))
    except Exception:  # noqa: BLE001 — sem a tabela de preços, a pessoa marca à mão
        return False


def _ja_marcados(resgates):
    """{prêmio: última marca "a rede vende"} dos gastos anteriores."""
    marcas = (GastoResgate.objects.filter(resgate__prize_id__in={r.prize_id for r in resgates})
              .order_by('id').values_list('resgate__prize_id', 'vendido_pela_rede'))
    return dict(marcas)


def para_a_tela(resgates, marcas=None):
    """Os resgates como a tela usa. ``marcas`` = {id: bool} quando a pessoa já escolheu."""
    resgates = list(resgates)
    anteriores = _ja_marcados(resgates)
    usados = {}
    for rid, gid in (GastoResgate.objects.filter(resgate_id__in=[r.pk for r in resgates])
                     .order_by('id').values_list('resgate_id', 'gasto_id')):
        usados[rid] = gid
    return [{
        'id': r.pk, 'comprador': r.user.full_name or r.user.email, 'premio': r.prize.name,
        'confiancas': float(confiancas_de(r)), 'data': f'{r.redeemed_at:%d/%m/%Y}',
        'status': r.get_status_display(),
        'rede': marcas[r.pk] if marcas and r.pk in marcas else a_rede_vende(r, anteriores),
        'outro_gasto': usados.get(r.pk),
    } for r in resgates]


def buscar_resgates(consulta):
    """Por ID (um ou vários: "473, 471"), comprador ou prêmio. Sem busca: os que esperam compra primeiro."""
    from prizes.models import Redemption
    from vendas.busca import normalizar
    qs = Redemption.objects.exclude(status='CANCELADO').select_related('user', 'prize')
    consulta = (consulta or '').strip()
    if consulta and re.fullmatch(r'[\d#,;\s]+', consulta):
        ids = [int(n) for n in re.findall(r'\d{1,9}', consulta)][:MAX_RESGATES]
        return list(qs.filter(pk__in=ids).order_by('-pk'))
    # São poucas centenas de resgates: a comparação é aqui, para "tenis" achar "Tênis".
    palavras = normalizar(consulta).split()
    achados = []
    for r in qs.order_by('-redeemed_at')[:MAX_VARRIDOS]:
        texto = normalizar(f'{r.user.full_name} {r.prize.name}')
        if all(p in texto for p in palavras):
            achados.append(r)
    achados.sort(key=lambda r: r.status not in ('PENDENTE', 'APROVADO'))
    return achados[:LIMITE_BUSCA]


def ler_resgates(bruto):
    """O campo ``resgates_json`` ([{"id", "rede"}]) → [(Redemption, bool)], na ordem da tela."""
    from prizes.models import Redemption
    try:
        lista = json.loads(bruto or '[]')
    except (TypeError, ValueError):
        raise ResgateInvalido('Não entendi as compras do Mercadinho escolhidas. Escolha de novo.')
    marcas = {}
    for item in lista if isinstance(lista, list) else []:
        if isinstance(item, dict) and str(item.get('id') or '').isdigit():
            marcas[int(item['id'])] = bool(item.get('rede'))
    if len(marcas) > MAX_RESGATES:
        raise ResgateInvalido(f'No máximo {MAX_RESGATES} compras do Mercadinho por gasto.')
    achados = {r.pk: r for r in Redemption.objects.filter(pk__in=marcas).select_related('user', 'prize')}
    faltam = [f'#{i}' for i in marcas if i not in achados]
    if faltam:
        raise ResgateInvalido(f'Compra do Mercadinho não encontrada: {", ".join(faltam)}.')
    canceladas = [f'#{i}' for i in marcas if achados[i].status == 'CANCELADO']
    if canceladas:
        raise ResgateInvalido(f'Compra do Mercadinho cancelada: {", ".join(canceladas)}. Tire da lista.')
    return [(achados[i], rede) for i, rede in marcas.items()]


def guardar(gasto, escolhidos):
    """Grava a foto de cada compra no gasto (nome, prêmio, C$, taxa e reais do dia)."""
    config = ConfigMercadinho.atual()
    for resgate, rede in escolhidos:
        taxa = config.taxa_rede if rede else config.taxa_fora
        confiancas = confiancas_de(resgate)
        GastoResgate.objects.create(
            gasto=gasto, resgate=resgate, numero=resgate.pk,
            comprador=(resgate.user.full_name or resgate.user.email or '')[:200], premio=resgate.prize.name[:255],
            confiancas=confiancas, vendido_pela_rede=rede, taxa=taxa, valor_reais=em_reais(confiancas, taxa))


def numero_br(valor, casas=2):
    texto = f'{Decimal(valor):,.{casas}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return texto[:-3] if casas == 2 and texto.endswith(',00') else texto


def texto_do_chamado(gasto):
    """As linhas do Mercadinho na descrição do chamado ('' quando a compra é para o estoque)."""
    linhas = list(gasto.resgates.all())
    if not linhas:
        return ''
    r = gasto.resumo_resgates
    texto = [
        f'Compradores: {", ".join(r["compradores"])}',
        f'ID da(s) compra(s): {", ".join(f"#{n}" for n in r["numeros"])}',
        f'Total de Confianças gastas: C$ {numero_br(r["confiancas"])}',
        f'Confianças convertidas em dinheiro: R$ {numero_br(r["reais"]) if r["reais"] % 1 else numero_br(r["reais"]) + ",00"}',
    ]
    for l in linhas:
        origem = 'item que a rede vende' if l.vendido_pela_rede else 'item de fora'
        texto.append(f'- #{l.numero} {l.comprador}: {l.premio} — C$ {numero_br(l.confiancas)} '
                     f'({origem}, {numero_br(l.taxa)} C$ por R$ 1,00)')
    return '\n'.join(texto) + '\n'
