"""O resultado de quem está olhando: o resumo da abertura de /vendas/ e o detalhado por CN (/vendas/resultado/).

14/12/2026: "Na parte inicial do sistema de lançar vendas, trazer o resumo do resultado do cara igual no painel de
resultados. Quando for CN traz o individual, quando for gerente da loja, coordenador da carteira" + "Criar detalhado
por CN". As contas e os cartões são os do Painel Diário (``painel`` e ``indicadores``); aqui só se decide **de quem**
é o número: CN → o dele; gerente → a loja; coordenador → as lojas da carteira; SUPERADMIN e quem vê a rede → tudo.
O recorte sai do servidor: loja e CN na URL só valem dentro do que a pessoa já enxerga.
"""
import logging

from . import indicadores as ind
from . import painel as pn
from .indicadores import PILARES, PRODUTOS, ROTULO, SERVICOS, VAZIO, Recorte, cor, lojas, mes_rotulo, somar
from .painel_ui import brl, kpis, num
from .permissions import is_superadmin, ve_rede

logger = logging.getLogger(__name__)

CN, GERENTE, COORDENADOR, REDE = 'cn', 'gerente', 'coordenador', 'rede'
TITULO = {CN: 'Meu resultado', GERENTE: 'Resultado da minha loja', COORDENADOR: 'Resultado da minha carteira',
          REDE: 'Resultado da rede'}


def _lojas_do_coordenador(user):
    """Chaves das lojas da carteira dele no Quadro de HC; sem carteira, as da coordenação da comissão."""
    from quadro_hc.models import Carteira
    from users.coordenacoes import coordenacoes_do_usuario, normalizar
    do_setor = ind.loja_do_setor()
    setores = Carteira.objects.filter(coordenador=user).values_list('lojas', flat=True)
    chaves = {do_setor[s] for s in setores if s in do_setor}
    if not chaves:
        coords = {normalizar(c) for c in coordenacoes_do_usuario(user)}
        chaves = {k for k, x in lojas().items() if normalizar(x['coord']) in coords} if coords else set()
    return chaves


def _loja_do_gerente(user):
    """Chave da loja de quem é gerente pela regra do Quadro de HC (ajuste manual, grupo GERENTES ou cargo)."""
    from quadro_hc.models import AjusteHC
    from quadro_hc.servicos import GRUPOS_DE_GERENTE, funcao_da_pessoa
    ajuste = AjusteHC.objects.filter(colaborador=user).first()
    setor = ajuste.setor_id if ajuste and ajuste.setor_id else user.sector_id
    chave = ind.loja_do_setor().get(setor)
    if not chave:
        return ''
    grupos = {g.upper() for g in user.communication_groups.values_list('name', flat=True)}
    no_grupo = {user.pk} if grupos & set(GRUPOS_DE_GERENTE) else set()
    return chave if funcao_da_pessoa(user, ajuste, no_grupo)[0] in (1, 2) else ''


def escopo(user):
    """(papel, Recorte) — o maior recorte que a pessoa enxerga na abertura e no detalhado."""
    if not hasattr(user, '_vendas_escopo'):
        user._vendas_escopo = _escopo(user)
    return user._vendas_escopo


def _escopo(user):
    if is_superadmin(user):
        return REDE, Recorte()
    carteira = _lojas_do_coordenador(user)
    if carteira:
        return COORDENADOR, Recorte(grupo=tuple(sorted(carteira)), nome='MINHA CARTEIRA')
    loja = _loja_do_gerente(user)
    if loja:
        return GERENTE, Recorte(loja=loja)
    if ve_rede(user):
        return REDE, Recorte()
    return CN, Recorte(cn=user.pk)


def dentro(user, ref, hoje, loja='', cn=0):
    """O recorte pedido na URL, sem sair do da pessoa: loja ou CN de fora são ignorados."""
    papel, base = escopo(user)
    if papel == CN:
        return papel, base
    rec = base
    if papel != GERENTE and loja in base.lojas():
        rec = Recorte(loja=loja)
    if cn and cn in pn.Ctx(ref, rec, hoje=hoje).cn_ids:
        # CN de outra loja que vendeu aqui: só o que ele vendeu nas lojas de quem olha.
        rec = Recorte(cn=cn, grupo=tuple(rec.lojas()) if not base.vazio else ())
    return papel, rec


def _kpis(ctx, c):
    dia = somar(ctx.fs_dia, lambda f: 'x').get('x', VAZIO)
    mes = somar(ctx.fs_mes, lambda f: 'x').get('x', VAZIO)
    com_meta = [p for p, _ in PILARES if c[p]['meta']]
    batendo = sum(1 for p in com_meta if (c[p]['proj_pct'] or 0) >= 1)
    return kpis([
        ('Vendido hoje' if ctx.ref == ctx.hoje else f'Vendido em {ctx.ref:%d/%m}', brl(dia['valor']),
         f'{num(len(dia["vendas"]))} venda(s)'),
        ('Vendido no mês', brl(mes['valor']), f'{num(len(mes["vendas"]))} venda(s)'),
        ('Pilares no ritmo da meta', f'{batendo} de {len(com_meta)}' if com_meta else '—',
         'no ritmo de hoje, fecham o mês na meta' if com_meta else 'sem meta cadastrada no mês',
         cor(batendo / len(com_meta)) if com_meta else ''),
        ('Dias úteis', f'{ctx.cal.decorridos} de {ctx.cal.total}', f'{ctx.cal.restantes} pela frente')])


def cartoes(ctx):
    """Os números do topo e os 7 cartões de pilar, iguais aos de Resultados do Painel Diário."""
    return [_kpis(ctx, ctx.total()), pn._bloco_pilares(ctx, SERVICOS, 'SERVIÇOS'),
            pn._bloco_pilares(ctx, PRODUTOS, 'PRODUTOS')]


def resumo(user, hoje):
    """O bloco da abertura de /vendas/. Nunca derruba a tela de vendas: se algo falhar, volta ``None``."""
    try:
        papel, rec = escopo(user)
        ctx = pn.Ctx(hoje, rec, hoje=hoje)
        return {'papel': papel, 'titulo': TITULO[papel], 'recorte': rec.rotulo(), 'mes': mes_rotulo(hoje),
                'lojas': len(rec.lojas()) if papel == COORDENADOR else 0, 'tem_meta': ctx.mt['existe'],
                'blocos': cartoes(ctx)}
    except Exception:  # noqa: BLE001 — o resumo é um extra; lançar e ver venda não pode parar por ele
        logger.exception('Resumo do resultado em /vendas/ não montou para o usuário %s', getattr(user, 'pk', None))
        return None


def _indicadores(ctx):
    """O bloco "Indicadores de desempenho" (28/12/2026). Se a conta falhar, a tela abre sem ele."""
    from .desempenho_indicadores import indicadores
    try:
        return indicadores(ctx)
    except Exception:  # noqa: BLE001 — é um extra; meta e vendido não podem parar por ele
        logger.exception('Indicadores de desempenho não montaram em /vendas/resultado/')
        return []


def detalhado(ctx, papel):
    """Os blocos de /vendas/resultado/: cartões, indicadores de desempenho, % por pilar de cada CN e a tabela por pilar."""
    b = cartoes(ctx) + _indicadores(ctx)
    if ctx.rec.cn:
        linhas = [pn._linha_det(ROTULO[p], p, c) for p, c in ctx.total().items()]
        tb = pn.tabela('Detalhado por pilar', [('Pilar', 'txt')] + pn.COLS_DET[1:], [], larga=True)
        tb['linhas'] = linhas
        return b + [tb] + pn._detalhado_servico(ctx)[1:]
    return b + pn.detalhado_por_cn(ctx)
