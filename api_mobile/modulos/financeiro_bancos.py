"""Financeiro no app — contas bancárias (saldo, extrato, avulso, transferência, estorno), plano de contas,
rastreabilidade (LogFinanceiro) e fechamento de caixa.

De onde vem cada regra:
- Contas: ``financeiro/views_banco.py`` — ``_contas`` (recorte por loja), ``bancos`` (saldo de cada uma e linhas do
  extrato pendentes), ``conta`` (extrato do período com o saldo corrente), e as views de gravar ``conta_avulso``,
  ``conta_transferir``, ``movimento_estornar`` chamadas como estão.
- Plano: ``financeiro/views_admin.py`` ``plano`` (lista), ``plano_salvar`` e ``plano_ativar`` (as próprias views).
- Rastreabilidade: os filtros de ``auditoria_lista`` (views_admin.py:262), inclusive o recorte por loja.
- Fechamento: ``financeiro/fechamento.py`` (papel, lojas, prazo, sugestões) e as views ``fechamento_salvar`` e
  ``fechamento_bloquear`` (views_fechamento.py) chamadas como estão. Regra do prazo e acessos ficam no portal.
"""
from datetime import timedelta

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from financeiro import fechamento as fch
from financeiro import servicos, views_admin, views_banco, views_fechamento
from financeiro.models import (ConfiguracaoFechamento, ContaBancaria, ExtratoLinha, FechamentoCaixa, LogFinanceiro,
                               PlanoConta)
from financeiro.permissoes import AREAS, lojas_permitidas, pode

from .financeiro_apoio import (ZERO, api, chamar_web, dia, exigir, iso, log, loja, num, pagina, pessoa_nome,
                               resposta_da_web)


# ── Contas bancárias ─────────────────────────────────────────────────────────
def _ajuste(mov):
    """O sinal "Ajustado à mão" (04/12/2026): o último "Ajuste manual de saldo" valendo (servicos.ajustes_de_saldo)."""
    if mov is None:
        return None
    return {'id': mov.pk, 'data': dia(mov.data), 'valor': num(mov.valor), 'descricao': mov.descricao,
            'por': pessoa_nome(mov.criado_por), 'em': iso(mov.criado_em)}


def _conta(c, saldo=None, pendentes=None, ajuste=None):
    return {'ajuste_manual': _ajuste(ajuste),'id': c.pk, 'nome': c.nome, 'tipo': c.tipo, 'tipo_nome': c.get_tipo_display(),
            'banco': ' '.join(x for x in (c.banco_codigo, c.banco_nome) if x) or None,
            'agencia': c.agencia or None, 'numero': f'{c.conta}-{c.digito}' if c.digito else (c.conta or None),
            'titular': c.titular_nome or None, 'chave_pix': c.chave_pix or None, 'loja': loja(c.loja),
            'ativa': c.ativa, 'saldo': num(saldo), 'pendentes': pendentes,
            'saldo_inicial': num(c.saldo_inicial), 'data_saldo_inicial': dia(c.data_saldo_inicial)}


@api()
def bancos(request):
    exigir(request.user, 'bancos.ver')
    contas = list(views_banco._contas(request.user).select_related('loja'))
    pendentes = dict(ExtratoLinha.objects.filter(movimento__isnull=True, ignorada=False)
                     .values('conta').annotate(n=Count('id')).values_list('conta', 'n'))
    ajustes = servicos.ajustes_de_saldo(contas)
    saida = [_conta(c, c.saldo(), pendentes.get(c.id, 0), ajustes.get(c.id)) for c in contas]
    return Response({
        'contas': saida, 'qtd_ajustadas': len(ajustes),
        'saldo_total': num(sum((c.saldo() for c in contas if c.ativa), ZERO)),
        'pode_editar': pode(request.user, 'bancos.editar'), 'pode_lancar': pode(request.user, 'bancos.lancar'),
        'planos': [{'id': p.pk, 'nome': f'{p.codigo} {p.nome}'}
                   for p in PlanoConta.objects.filter(ativa=True, analitica=True).order_by('codigo')],
    })


@api()
def conta(request, pk):
    """Extrato do portal (views_banco.py:115). ?de &ate (padrão: mês corrente) &estornados=1"""
    exigir(request.user, 'bancos.ver')
    c = get_object_or_404(views_banco._contas(request.user).select_related('loja'), pk=pk)
    hoje = timezone.localdate()
    de = parse_date(request.query_params.get('de') or '') or hoje.replace(day=1)
    ate = parse_date(request.query_params.get('ate') or '') or hoje
    movs = c.movimentos.filter(data__gte=de, data__lte=ate)
    if request.query_params.get('estornados') != '1':
        movs = movs.filter(estornado=False)
    saldo_anterior = c.saldo(ate=de - timedelta(days=1)) if de > c.data_saldo_inicial else c.saldo_inicial
    linhas = list(movs.select_related('baixa__titulo', 'plano', 'criado_por').order_by('data', 'id'))
    corrente = saldo_anterior
    saida = []
    for m in linhas:
        if not m.estornado and m.data >= c.data_saldo_inicial:
            corrente += m.valor
        saida.append({
            'id': m.pk, 'data': dia(m.data), 'valor': num(m.valor), 'descricao': m.descricao, 'origem': m.origem,
            'origem_nome': m.get_origem_display(), 'estornado': m.estornado, 'conciliado': m.conciliado,
            'saldo': num(corrente), 'plano': f'{m.plano.codigo} {m.plano.nome}' if m.plano_id else None,
            'titulo_id': m.baixa.titulo_id if m.baixa_id else None, 'por': pessoa_nome(m.criado_por),
            # Como a web (conta.html:90): movimento de baixa se estorna pela baixa (servicos.estornar_movimento).
            'estornavel': not m.estornado and m.origem != 'BAIXA',
        })
    entradas = sum((m.valor for m in linhas if m.valor > 0 and not m.estornado), ZERO)
    saidas = sum((m.valor for m in linhas if m.valor < 0 and not m.estornado), ZERO)
    return Response({
        'conta': _conta(c, c.saldo(), ajuste=servicos.ajustes_de_saldo([c]).get(c.pk)), 'de': dia(de), 'ate': dia(ate), 'saldo_anterior': num(saldo_anterior),
        'saldo_final': num(corrente), 'entradas': num(entradas), 'saidas': num(saidas),
        'movimentos': list(reversed(saida)),
        'destinos': [{'id': d.pk, 'nome': d.nome} for d in ContaBancaria.objects.filter(ativa=True).exclude(pk=c.pk)],
        'pode_lancar': pode(request.user, 'bancos.lancar'),
    })


@api(['POST'])
def conta_avulso(request, pk):
    """{data, valor, sentido=entrada|saida, descricao, plano} (views_banco.py:150)."""
    exigir(request.user, 'bancos.lancar')
    _r, mensagens = chamar_web(request, views_banco.conta_avulso, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def conta_ajustar_saldo(request, pk):
    """{saldo (pode ser negativo), data (padrão hoje), motivo} — "Ajustar saldo" (views_banco.conta_ajustar_saldo):
    a diferença vira um "Ajuste manual de saldo" estornável e a conta fica sinalizada."""
    exigir(request.user, 'bancos.lancar')
    _r, mensagens = chamar_web(request, views_banco.conta_ajustar_saldo, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def conta_transferir(request, pk):
    """{destino, data, valor, descricao} (views_banco.py:169)."""
    exigir(request.user, 'bancos.lancar')
    _r, mensagens = chamar_web(request, views_banco.conta_transferir, pk)
    return resposta_da_web(mensagens)


@api(['POST'])
def movimento_estornar(request, pk):
    """{motivo} (views_banco.py:187)."""
    exigir(request.user, 'bancos.lancar')
    _r, mensagens = chamar_web(request, views_banco.movimento_estornar, pk)
    return resposta_da_web(mensagens)


# ── Plano de contas ──────────────────────────────────────────────────────────
@api()
def plano(request):
    exigir(request.user, 'plano.ver')
    contas = PlanoConta.objects.annotate(n_titulos=Count('titulos')).order_by('codigo')
    return Response({
        'contas': [{'id': p.pk, 'codigo': p.codigo, 'nome': p.nome, 'tipo': p.tipo, 'tipo_nome': p.get_tipo_display(),
                    'analitica': p.analitica, 'ativa': p.ativa, 'descricao': p.descricao or None,
                    'nivel': p.codigo.count('.'), 'titulos': p.n_titulos} for p in contas],
        'pode_editar': pode(request.user, 'plano.editar'),
    })


@api(['POST'])
def plano_salvar(request, pk=None):
    """{codigo, nome, tipo=RECEITA|DESPESA, descricao} — nova (sem pk) ou editar (views_admin.py:41)."""
    exigir(request.user, 'plano.editar')
    _r, mensagens = chamar_web(request, views_admin.plano_salvar, *([pk] if pk else []))
    return resposta_da_web(mensagens)


@api(['POST'])
def plano_ativar(request, pk):
    exigir(request.user, 'plano.editar')
    _r, mensagens = chamar_web(request, views_admin.plano_ativar, pk)
    return resposta_da_web(mensagens)


# ── Rastreabilidade ──────────────────────────────────────────────────────────
@api()
def auditoria(request):
    """?de &ate &acao &area &q &objeto &id &pagina — os filtros da web (views_admin.py:262)."""
    exigir(request.user, 'auditoria.ver')
    qs = LogFinanceiro.objects.all()
    ids = lojas_permitidas(request.user)
    if ids is not None:
        qs = qs.filter(Q(loja_id__in=ids) | Q(usuario=request.user))
    g = request.query_params
    f = {k: (g.get(k) or '').strip() for k in ('de', 'ate', 'usuario', 'acao', 'area', 'q', 'objeto', 'id')}
    if f['de'] and parse_date(f['de']):
        qs = qs.filter(quando__date__gte=parse_date(f['de']))
    if f['ate'] and parse_date(f['ate']):
        qs = qs.filter(quando__date__lte=parse_date(f['ate']))
    if f['usuario'].isdigit():
        qs = qs.filter(usuario_id=int(f['usuario']))
    if f['acao'] in dict(LogFinanceiro.ACOES):
        qs = qs.filter(acao=f['acao'])
    if f['area'] in {a[0] for a in AREAS}:
        qs = qs.filter(area=f['area'])
    if f['objeto'] and f['id']:
        qs = qs.filter(objeto_tipo=f['objeto'], objeto_id=f['id'])
    if f['q']:
        qs = qs.filter(Q(descricao__icontains=f['q']) | Q(usuario_nome__icontains=f['q']) | Q(ip__startswith=f['q']))
    itens, meta = pagina(request, qs.select_related('loja'), 50)
    saida = {'resultados': [log(r) for r in itens], **meta}
    if meta['pagina'] == 1:
        saida['acoes'] = [{'valor': v, 'rotulo': r} for v, r in LogFinanceiro.ACOES]
        saida['areas'] = [{'valor': a[0], 'rotulo': a[1]} for a in AREAS]
    return Response(saida)


# ── Fechamento de caixa ──────────────────────────────────────────────────────
def _fechamento(f):
    if f is None:
        return None
    return {'entradas': num(f.entradas), 'sangrias': num(f.sangrias), 'caixa_fisico': num(f.caixa_fisico),
            'agoracred': num(f.agoracred), 'renova_allied_qtd': f.renova_allied_qtd,
            'renova_vini_valor': num(f.renova_vini_valor), 'renova_vini_qtd': f.renova_vini_qtd,
            'observacao': f.observacao or None, 'bloqueado': f.bloqueado, 'bloqueado_por': pessoa_nome(f.bloqueado_por),
            'bloqueado_em': iso(f.bloqueado_em), 'atualizado_por': pessoa_nome(f.atualizado_por),
            'atualizado_em': iso(f.atualizado_em)}


def _sugestao(s):
    return {k: (num(v) if k not in ('renova_allied_qtd', 'renova_vini_qtd') else v) for k, v in (s or {}).items()}


def _movimento(m):
    """As sangrias e os depósitos do dia (área de Sangrias) e o saldo em caixa da loja."""
    def linha(s):
        return {'id': s.id, 'valor': num(s.valor), 'categoria': s.categoria.nome, 'descricao': s.descricao,
                'favorecido': s.favorecido or None, 'conferida': s.conferida}
    return {'sangrias_registradas': num(m['registradas']), 'sangrias': [linha(s) for s in m['sangrias']],
            'depositos': num(m['depositos']), 'lista_depositos': [linha(s) for s in m['lista_depositos']],
            'saldo': num(m['saldo']), 'saldo_dia': dia(m['saldo_dia']) if m['saldo_dia'] else None}


@api()
def fechamento(request):
    """O dia de cada loja (views_fechamento.py:37). ?data=AAAA-MM-DD (padrão: ontem; nunca depois de hoje)."""
    user = request.user
    if not fch.pode_ver(user):
        raise PermissionDenied('O Fechamento de caixa não está liberado para o seu usuário.')
    config = ConfiguracaoFechamento.atual()
    hoje = timezone.localdate()
    pedido = parse_date(request.query_params.get('data') or '')
    o_dia = min(pedido, hoje) if pedido else hoje - timedelta(days=1)
    lojas = list(fch.lojas_de(user))
    existentes = {f.loja_id: f for f in FechamentoCaixa.objects.filter(data=o_dia, loja__in=lojas)
                  .select_related('atualizado_por', 'bloqueado_por')}
    sugestoes, movimento = fch.sugestoes(lojas, o_dia), fch.movimento(lojas, o_dia)
    linhas = []
    for l in lojas:
        f = existentes.get(l.id)
        estado, prazo = fch.situacao(o_dia, f, config)
        linhas.append({'loja': loja(l), 'fechamento': _fechamento(f), 'estado': estado, 'prazo': iso(prazo),
                       'sugestao': _sugestao(sugestoes.get(l.id)), 'movimento': _movimento(movimento[l.id]), 'pode_alterar': fch.pode_alterar(user, o_dia, f, config)})
    saida = {
        'data': dia(o_dia), 'hoje': dia(hoje), 'anterior': dia(o_dia - timedelta(days=1)),
        'seguinte': dia(o_dia + timedelta(days=1)) if o_dia < hoje else None,
        'papel': fch.papel(user), 'pode_editar': fch.pode_editar(user), 'linhas': linhas,
        'preenchidos': sum(1 for x in linhas if x['fechamento']),
        'bloqueados': sum(1 for x in linhas if x['fechamento'] and x['fechamento']['bloqueado']),
        'prazo': iso(fch.prazo_do_dia(o_dia, config)), 'estado_dia': fch.situacao(o_dia, None, config)[0],
        'travar_apos_prazo': config.travar_apos_prazo, 'hora_limite': config.hora_limite.strftime('%H:%M'),
        'e_superadmin': fch.papel(user) == fch.SUPERADMIN,
    }
    if len(lojas) == 1:
        saida['historico'] = [{'data': dia(f.data), **_fechamento(f)} for f in
                              FechamentoCaixa.objects.filter(loja=lojas[0]).order_by('-data')[:views_fechamento.DIAS_NO_HISTORICO]]
    return Response(saida)


@api(['POST'])
def fechamento_salvar(request):
    """{data, loja, entradas, sangrias, caixa_fisico, agoracred, renova_allied_qtd, renova_vini_valor,
    renova_vini_qtd, observacao} (views_fechamento.py:74: prazo, bloqueio e papel conferidos lá)."""
    if not fch.pode_ver(request.user):
        raise PermissionDenied('O Fechamento de caixa não está liberado para o seu usuário.')
    _r, mensagens = chamar_web(request, views_fechamento.fechamento_salvar)
    return resposta_da_web(mensagens)


@api(['POST'])
def fechamento_bloquear(request):
    """{data, loja, acao=bloquear|desbloquear} (views_fechamento.py:123: gestor e SUPERADMIN)."""
    if not fch.pode_ver(request.user):
        raise PermissionDenied('O Fechamento de caixa não está liberado para o seu usuário.')
    _r, mensagens = chamar_web(request, views_fechamento.fechamento_bloquear)
    return resposta_da_web(mensagens)


urlpatterns = [
    path('bancos/', bancos, name='m_fin_bancos'),
    path('bancos/<int:pk>/', conta, name='m_fin_conta'),
    path('bancos/<int:pk>/avulso/', conta_avulso, name='m_fin_conta_avulso'),
    path('bancos/<int:pk>/saldo/', conta_ajustar_saldo, name='m_fin_conta_ajustar_saldo'),
    path('bancos/<int:pk>/transferir/', conta_transferir, name='m_fin_conta_transferir'),
    path('bancos/movimento/<int:pk>/estornar/', movimento_estornar, name='m_fin_movimento_estornar'),
    path('plano/', plano, name='m_fin_plano'),
    path('plano/nova/', plano_salvar, name='m_fin_plano_nova'),
    path('plano/<int:pk>/', plano_salvar, name='m_fin_plano_editar'),
    path('plano/<int:pk>/ativar/', plano_ativar, name='m_fin_plano_ativar'),
    path('auditoria/', auditoria, name='m_fin_auditoria'),
    path('fechamento/', fechamento, name='m_fin_fechamento'),
    path('fechamento/salvar/', fechamento_salvar, name='m_fin_fechamento_salvar'),
    path('fechamento/bloquear/', fechamento_bloquear, name='m_fin_fechamento_bloquear'),
]
