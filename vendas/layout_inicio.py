"""O layout da abertura de /vendas/ por nível (29/12/2026).

Pedido: "permita o gerente alterar o layout das informações e escolher o que vai aparecer pro consultor, o coordenador
editar o layout dos gerentes e dos consultores com prioridade maior do que o gerente e do ADM acima do coordenador".

Decide-se bloco a bloco. Cada nível marca o bloco como obrigatório, escondido ou livre, e o nível de baixo só mexe no que
ficou livre: SUPERADMIN (a rede) → coordenador (a carteira dele) → gerente (a loja). A ordem que vale é a do nível mais
perto da pessoa que salvou uma, a não ser que alguém acima tenha travado a dele.
"""
import logging

from django.db import transaction

from .models import LayoutInicio

logger = logging.getLogger(__name__)

CONSULTOR, GERENTE, COORDENADOR, REDE = 'consultor', 'gerente', 'coordenador', 'rede'
OBRIGATORIO, LIVRE, ESCONDIDO = 'obrigatorio', 'livre', 'escondido'
MODOS = (OBRIGATORIO, LIVRE, ESCONDIDO)
TERCO, INTEIRO = 'terco', 'inteiro'
TODOS = (CONSULTOR, GERENTE, COORDENADOR, REDE)

# (id, nome, o que mostra, ícone, tamanho, papéis) na ordem de saída.
BLOCOS = [
    ('pior_pilar', 'Pior pilar', 'O pilar mais longe da meta, com o desafio do mês, as oportunidades e as ofertas.', 'fa-bullseye', TERCO, TODOS),
    ('d1', 'Vendas no D-1', 'Quantas vendas estão na Auditoria D-1 e a situação de cada uma.', 'fa-scale-balanced', TERCO, TODOS),
    ('novidades', 'Novidades', 'O que entrou no Conteúdos Vivo e ainda não foi lido.', 'fa-newspaper', TERCO, TODOS),
    ('bsc_cn', 'BSC CN', 'A posição do consultor na rede e os que estão em volta.', 'fa-medal', TERCO, (CONSULTOR,)),
    ('bsc_pdv', 'BSC PDV', 'A posição da loja na rede e as que estão em volta.', 'fa-store', TERCO, TODOS),
    ('bsc_coord', 'BSC Coordenação', 'A posição da coordenação na rede e as que estão em volta.', 'fa-sitemap', TERCO, (GERENTE, COORDENADOR, REDE)),
    ('ranking_dia', 'Ranking do dia', 'Quem mais vendeu hoje em serviços e em produtos.', 'fa-bolt', TERCO, (CONSULTOR,)),
    ('ranking', 'Ranking de vendas', 'Lojas e vendedores com mais vendas no filtro.', 'fa-trophy', TERCO, (REDE,)),
    ('servicos', 'Serviços', 'Móvel, Fixa, Seguros e SVA: meta, realizado, falta, meta do dia e ontem.', 'fa-headset', INTEIRO, TODOS),
    ('produtos', 'Produtos', 'Smartphones, Eletrônicos e Essenciais: meta, realizado, falta, meta do dia e ontem.', 'fa-box', INTEIRO, TODOS),
    ('mais_vendidos', 'Serviços mais vendidos', 'Os serviços que mais somaram no filtro da tela.', 'fa-sim-card', TERCO, (CONSULTOR, GERENTE, COORDENADOR)),
]
POR_ID = {b[0]: b for b in BLOCOS}
PAPEL_NOME = {CONSULTOR: 'Consultor', GERENTE: 'Gerente', COORDENADOR: 'Coordenador'}
QUEM = {REDE: 'SUPERADMIN', COORDENADOR: 'coordenador', GERENTE: 'gerente'}


class LayoutInvalido(Exception):
    pass


def blocos_do(papel):
    return [b[0] for b in BLOCOS if papel in b[5]]


def _coordenadores_da_loja(setor):
    from quadro_hc.models import Carteira
    vistos = []
    for uid in Carteira.objects.filter(lojas=setor).exclude(coordenador=None).order_by('ordem', 'nome', 'pk').values_list('coordenador_id', flat=True):
        if uid not in vistos:
            vistos.append(uid)
    return vistos


def niveis_acima(papel, setor=None, coordenador=None):
    """[(nível, chave)] que decidem o layout da pessoa, do mais forte para o mais fraco.

    Loja em duas carteiras: vale a primeira, na ordem do Quadro de HC."""
    niveis = [(REDE, f'rede:{papel}')]
    if papel in (CONSULTOR, GERENTE):
        if not coordenador and setor:
            coordenador = next(iter(_coordenadores_da_loja(setor)), None)
        if coordenador:
            niveis.append((COORDENADOR, f'coord:{coordenador}:{papel}'))
    if papel == CONSULTOR and setor:
        niveis.append((GERENTE, f'loja:{setor}:{papel}'))
    return niveis


def _salvos(chaves):
    """{chave: LayoutInicio}. Tabela ainda sem migração ou banco fora: ninguém mexeu em nada."""
    try:
        with transaction.atomic():
            return {x.chave: x for x in LayoutInicio.objects.filter(chave__in=chaves)}
    except Exception:  # noqa: BLE001 — sem o layout a tela abre no padrão
        logger.exception('Layout da abertura de Vendas não leu')
        return {}


def _limpos(blocos, papel):
    """Só os blocos que existem para o papel, sem repetir, com um modo conhecido."""
    valem, saida, vistos = set(blocos_do(papel)), [], set()
    for b in blocos if isinstance(blocos, list) else []:
        i, modo = (b.get('id'), b.get('modo')) if isinstance(b, dict) else (None, None)
        if i in valem and i not in vistos:
            vistos.add(i)
            saida.append({'id': i, 'modo': modo if modo in MODOS else LIVRE})
    return saida


def _com_os_novos(ordem, papel):
    """Bloco criado depois de o layout ser salvo entra no lugar dele do padrão (depois do vizinho de cima)."""
    padrao, ordem = blocos_do(papel), list(ordem)
    for i, b in enumerate(padrao):
        if b not in ordem:
            antes = next((ordem.index(a) + 1 for a in reversed(padrao[:i]) if a in ordem), 0)
            ordem.insert(antes, b)
    return ordem


def resolver(papel, niveis, salvos=None):
    """{'ordem': [ids], 'decidido': {id: (nível, modo)}, 'ordem_de': nível ou ''} juntando os níveis, do mais forte ao mais fraco."""
    salvos = _salvos([c for _n, c in niveis]) if salvos is None else salvos
    decidido, ordem, ordem_de, travada = {}, [], '', False
    for nivel, chave in niveis:
        lay = salvos.get(chave)
        if lay is None:
            continue
        blocos = _limpos(lay.blocos, papel)
        for b in blocos:
            if b['modo'] != LIVRE and b['id'] not in decidido:
                decidido[b['id']] = (nivel, b['modo'])
        if blocos and not travada:
            ordem, ordem_de, travada = [b['id'] for b in blocos], nivel, bool(lay.ordem_travada)
    return {'ordem': _com_os_novos(ordem, papel), 'decidido': decidido, 'ordem_de': ordem_de, 'travada': travada}


def visiveis(papel, setor=None, coordenador=None):
    """Os ids dos blocos que aparecem para a pessoa, na ordem. O SUPERADMIN vê todos os dele."""
    if papel == REDE:
        return blocos_do(REDE)
    r = resolver(papel, niveis_acima(papel, setor, coordenador))
    return [b for b in r['ordem'] if r['decidido'].get(b, ('', LIVRE))[1] != ESCONDIDO]


# ---------------------------------------------------------------------------
# O editor (/vendas/organizar/)
# ---------------------------------------------------------------------------
def quem_edita(user):
    """(nível, [papéis que edita], setor, usuário coordenador) ou ``None``: consultor não edita."""
    from . import meu_resultado as mr
    from .indicadores import lojas
    from .permissions import is_superadmin
    if is_superadmin(user):
        return REDE, [CONSULTOR, GERENTE, COORDENADOR], None, None
    papel, rec = mr.escopo(user)
    if papel == mr.COORDENADOR:
        return COORDENADOR, [CONSULTOR, GERENTE], None, user.pk
    if papel == mr.GERENTE:
        setor = lojas().get(rec.loja, {}).get('setor_id') or user.sector_id
        return (GERENTE, [CONSULTOR], setor, None) if setor else None
    return None


def _minha_chave(nivel, papel, setor, coordenador):
    return {REDE: f'rede:{papel}', COORDENADOR: f'coord:{coordenador}:{papel}', GERENTE: f'loja:{setor}:{papel}'}[nivel]


def tem_nivel_abaixo(nivel, papel):
    """Alguém abaixo ainda decide o bloco livre? Sem ninguém, só existe mostrar ou esconder."""
    return {REDE: papel in (CONSULTOR, GERENTE), COORDENADOR: papel == CONSULTOR, GERENTE: False}[nivel]


def _niveis_do_editor(nivel, papel, setor, coordenador):
    """Os níveis acima de quem edita (para saber o que já veio decidido)."""
    if nivel == REDE:
        return []
    if nivel == COORDENADOR:
        return [(REDE, f'rede:{papel}')]
    return [n for n in niveis_acima(papel, setor) if n[0] != GERENTE]


def para_editar(user, papel):
    """O que a tela mostra: cada bloco com o modo salvo por este nível e, se veio de cima, quem decidiu."""
    dados = quem_edita(user)
    if dados is None or papel not in dados[1]:
        return None
    nivel, _papeis, setor, coordenador = dados
    chave = _minha_chave(nivel, papel, setor, coordenador)
    acima = _niveis_do_editor(nivel, papel, setor, coordenador)
    salvos = _salvos([chave] + [c for _n, c in acima])
    r, meu = resolver(papel, acima, salvos), salvos.get(chave)
    meus = _limpos(meu.blocos, papel) if meu else []
    modos = {b['id']: b['modo'] for b in meus}
    ordem = r['ordem'] if r['travada'] or not meus else _com_os_novos([b['id'] for b in meus], papel)
    escolhe = tem_nivel_abaixo(nivel, papel)
    blocos = []
    for i in ordem:
        _id, nome, desc, ic, tamanho, _p = POR_ID[i]
        de, modo_acima = r['decidido'].get(i, ('', ''))
        blocos.append({'id': i, 'nome': nome, 'desc': desc, 'ic': ic, 'tamanho': tamanho, 'travado_por': QUEM.get(de, ''),
                       'modo': modo_acima or modos.get(i, LIVRE)})
    return {'papel': papel, 'nivel': nivel, 'escolhe': escolhe, 'blocos': blocos, 'salvo': meu,
            'ordem_travada': bool(meu and meu.ordem_travada), 'ordem_de_cima': QUEM.get(r['ordem_de'], '') if r['travada'] else ''}


def salvar(user, papel, blocos, ordem_travada=False, padrao=False):
    """Grava a escolha deste nível. O que veio decidido de cima não muda: fica livre aqui e o de cima continua valendo."""
    dados = quem_edita(user)
    if dados is None or papel not in dados[1]:
        raise LayoutInvalido('Você não pode mudar o layout desse cargo.')
    nivel, _papeis, setor, coordenador = dados
    chave = _minha_chave(nivel, papel, setor, coordenador)
    if padrao:
        LayoutInicio.objects.filter(chave=chave).delete()
        return None
    limpos = _limpos(blocos, papel)
    if {b['id'] for b in limpos} != set(blocos_do(papel)):
        raise LayoutInvalido('A lista de blocos chegou incompleta. Recarregue a página e tente de novo.')
    decidido = resolver(papel, _niveis_do_editor(nivel, papel, setor, coordenador))['decidido']
    escolhe = tem_nivel_abaixo(nivel, papel)
    for b in limpos:
        if b['id'] in decidido or (not escolhe and b['modo'] == OBRIGATORIO):
            b['modo'] = LIVRE
    lay, _novo = LayoutInicio.objects.update_or_create(chave=chave, defaults={
        'blocos': limpos, 'ordem_travada': bool(ordem_travada) and escolhe, 'atualizado_por': user})
    return lay
