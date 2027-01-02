"""Telas e API da Auditoria D-1 das vendas do portal (/vendas/d1/).

A esteira (e a API dela) é, por enquanto, só do SUPERADMIN (13/12/2026); a função ``d1.gerir`` continua em
/vendas/acessos/ para quando abrir de novo. O vendedor
vê as vendas dele que o D-1 mudou em /vendas/d1/minhas/ e contesta por lá.
"""
import json
import logging
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from users.models import Sector

from . import d1, slv
from .models import (ContestacaoD1, LogD1, Plano, RegistroAlteracao, Venda, VerificacaoD1)
from .permissions import exige, so_superadmin

logger = logging.getLogger(__name__)


def _json(dados, status=200):
    return JsonResponse(dados, status=status, safe=False, json_dumps_params={'ensure_ascii': False})


def _corpo(request):
    try:
        return json.loads(request.body or b'{}') or {}
    except ValueError:
        return {}


def _dia(txt, padrao=None):
    try:
        return datetime.strptime(str(txt or ''), '%Y-%m-%d').date()
    except ValueError:
        return padrao


def _mes(txt, padrao):
    try:
        return datetime.strptime(str(txt or '') + '-01', '%Y-%m-%d').date()
    except ValueError:
        return padrao


def _fim_do_mes(inicio):
    return (inicio.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _n(valor):
    return float(valor) if valor is not None else None


def _pessoa(u):
    return d1._nome(u) if u else ''


PILAR_SERVICO = {'FIBRA': 'Fixa', 'POS': 'Móvel', 'CONTROLE': 'Móvel', 'EMPRESAS': 'Móvel', 'PRE': 'Pré'}
PILAR_PRODUTO = {'aparelho': 'Smartphone', 'eletronico': 'Eletrônicos', 'essencial': 'Essenciais'}


def pilar_do_servico(s):
    if s.tipo_servico == 'SEGURO':
        return 'Seguros'
    if s.tipo_servico == 'SVA':
        return 'SVA'
    return PILAR_SERVICO.get(s.segmentacao, 'Móvel')


def _ver_json(ver):
    if ver is None:
        return None
    contest = ver.contestacoes.all() if ver.pk else []
    return {
        'status': ver.status, 'observacao': ver.observacao, 'revertida': ver.revertida,
        'por': _pessoa(ver.verificado_por), 'em': timezone.localtime(ver.verificado_em).strftime('%d/%m/%Y %H:%M'),
        'receita_antes': _n(ver.receita_antes), 'receita_depois': _n(ver.receita_depois),
        'correcoes': [{'tipo': c.get('tipo'), 'rotulo': c.get('rotulo'), 'acao': c.get('acao'),
                       'item': c.get('item'), 'item_rotulo': c.get('item_rotulo'), 'penalidade': c.get('penalidade'),
                       'resumo': d1.resumo_correcao(c)} for c in ver.correcoes],
        'contestacoes': [{'id': c.pk, 'status': c.status, 'rotulo': c.get_status_display(), 'texto': c.texto,
                          'autor': _pessoa(c.autor), 'em': timezone.localtime(c.criado_em).strftime('%d/%m/%Y %H:%M'),
                          'resposta': c.resposta, 'decidido_por': _pessoa(c.decidido_por),
                          'decidido_em': timezone.localtime(c.decidido_em).strftime('%d/%m/%Y %H:%M')
                          if c.decidido_em else ''} for c in contest],
    }


def _juntas(partes, vers):
    """As conferências das partes numa só, para o aplicativo que ainda mostra a venda inteira. Só quando nenhuma falta."""
    vs = [vers[p] for p in partes if p in vers]
    if len(vs) < len(partes):
        return None
    js = [_ver_json(v) for v in vs]
    if len(js) == 1:
        return js[0]
    pior = next((j for j in js if j['status'] == VerificacaoD1.DIVERGENTE and not j['revertida']), None) or next(
        (j for j in js if j['status'] == VerificacaoD1.DIVERGENTE), js[0])
    return {**pior, 'observacao': ' · '.join(j['observacao'] for j in js if j['observacao']),
            **{k: sum(j[k] or 0 for j in js) for k in ('receita_antes', 'receita_depois')},
            **{k: [x for j in js for x in j[k]] for k in ('correcoes', 'contestacoes')}}


def _parte_json(venda, parte, ver, alertas):
    """Uma linha da fila: a parte da venda com a conferência dela. Alerta da venda inteira (CPF, data…) aparece nas duas."""
    if parte == d1.SERVICOS:
        pilares, itens = {pilar_do_servico(s) for s in venda.servicos.all()}, [s.plano_novo or s.servico for s in venda.servicos.all()]
    else:
        pilares, itens = ({PILAR_PRODUTO.get(p.categoria_slv, 'Produto') for p in venda.produtos.all()},
                          [p.nome_produto for p in venda.produtos.all()])
    return {
        'parte': parte, 'rotulo': d1.PARTES[parte], 'status': d1.situacao(ver), 'pilares': sorted(pilares), 'itens': itens,
        'receita': float(d1.receita_venda(venda, parte)), 'receita_antes': _n(ver.receita_antes) if ver else None,
        'alertas': [a for a in alertas if a.get('item', d1.INICIAL[parte])[:1] == d1.INICIAL[parte]],
        'correcao': ver.correcoes[0]['rotulo'] if ver and ver.correcoes else '',
        'contestacao_aberta': bool(ver and any(c.status == ContestacaoD1.ABERTA for c in ver.contestacoes.all())),
    }


def _resumo(venda, idx):
    """A venda e, em ``partes``, os serviços e os produtos dela com a situação de cada um."""
    alertas, vers = d1.alertas(venda, idx), d1.verificacoes_da_venda(venda)
    partes = [_parte_json(venda, p, vers.get(p), alertas) for p in d1.partes_da_venda(venda)]
    conferida = any(x['receita_antes'] is not None for x in partes)
    return {
        'id': venda.pk, 'hora': timezone.localtime(venda.data_venda).strftime('%H:%M') if venda.data_venda else '',
        'dia': timezone.localtime(venda.data_venda).date().isoformat() if venda.data_venda else '',
        'pdv': venda.pdv_nome or (venda.loja.name if venda.loja_id else ''),
        'loja_id': venda.loja_id,
        'vendedor': _pessoa(venda.vendedor), 'cliente': venda.cliente_nome, 'cpf': slv.so_digitos(venda.cliente_cpf),
        'receita': float(d1.receita_venda(venda)), 'pilares': sorted({p for x in partes for p in x['pilares']}),
        'itens': [i for x in partes for i in x['itens']],
        'status': d1.situacao_geral([x['status'] for x in partes]), 'alertas': alertas,
        'correcao': next((x['correcao'] for x in partes if x['correcao']), ''),
        'contestacao_aberta': any(x['contestacao_aberta'] for x in partes),
        'receita_antes': sum(x['receita'] if x['receita_antes'] is None else x['receita_antes'] for x in partes) if conferida else None,
        'partes': partes,
    }


def _vendas_com_d1(qs):
    return qs.prefetch_related('verificacoes_d1__verificado_por', 'verificacoes_d1__contestacoes__autor',
                               'verificacoes_d1__contestacoes__decidido_por')


# ---------------------------------------------------------------- páginas
@login_required
@so_superadmin
def esteira(request):
    return render(request, 'vendas/d1_esteira.html', {
        'aba': 'd1', 'usuario_nome': _pessoa(request.user), 'hoje': timezone.localdate().isoformat(),
        'ontem': (timezone.localdate() - timedelta(days=1)).isoformat(),
    })


@login_required
@exige('modulo.ver')
def minhas(request):
    """As vendas da pessoa que o D-1 conferiu — com o que mudou e o botão de contestar."""
    u = request.user
    if request.method == 'POST':
        try:
            d1.contestar(int(request.POST.get('verificacao') or 0), u, request.POST.get('texto'))
            messages.success(request, 'Contestação enviada. O gestor de D-1 vai analisar e você recebe a resposta no sino.')
        except (d1.D1Invalido, ValueError) as exc:
            messages.error(request, str(exc) or 'Não deu para contestar.')
        return redirect(f"{request.path}?venda={request.POST.get('venda', '')}")
    qs = (VerificacaoD1.objects.filter(Q(venda__vendedor=u) | Q(venda__created_by=u))
          .select_related('venda', 'venda__loja', 'verificado_por')
          .prefetch_related('contestacoes', 'contestacoes__decidido_por').order_by('-verificado_em'))
    so = request.GET.get('venda', '')
    linhas, vistas = [], set()
    for ver in qs[:300]:
        dados = _ver_json(ver)
        dados['venda'] = ver.venda
        dados['parte'] = ver.get_parte_display()
        dados['ancora'] = '' if ver.venda_id in vistas else f'v{ver.venda_id}'      # serviços e produtos da mesma venda: uma âncora só
        vistas.add(ver.venda_id)
        dados['pode_contestar'] = (ver.status == VerificacaoD1.DIVERGENTE and bool(ver.correcoes)
                                   and not ver.revertida and not ver.contestacoes.exists())
        dados['destaque'] = str(ver.venda_id) == so
        dados['id'] = ver.pk
        linhas.append(dados)
    return render(request, 'vendas/d1_minhas.html', {'aba': 'd1_minhas', 'linhas': linhas,
                                                      'divergentes': sum(1 for x in linhas if x['status'] == 'DIVERGENTE')})


# ---------------------------------------------------------------- API
def _api(view):
    @login_required
    @so_superadmin
    def _v(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except d1.D1Invalido as exc:
            return _json({'ok': False, 'erro': str(exc)}, 400)
        except Venda.DoesNotExist:
            return _json({'ok': False, 'erro': 'Venda não encontrada.'}, 404)
    _v.__name__ = view.__name__
    return _v


@_api
def api_opcoes(request):
    User = get_user_model()
    vendedores = (User.objects.filter(is_active=True).select_related('sector')
                  .order_by('first_name', 'last_name')[:3000])
    return _json({
        'hoje': timezone.localdate().isoformat(),
        'correcoes': [{'tipo': k, 'rotulo': v[0], 'alvo': v[1], 'campos': v[2], 'exclui': v[3], 'acao': v[4],
                       'dica': v[5]} for k, v in d1.CORRECOES.items()],
        'penalidades': d1.PENALIDADES,
        'planos': [{'id': p.pk, 'nome': p.nome, 'seg': p.get_segmentacao_display(), 'valor': float(p.valor)}
                   for p in Plano.objects.filter(ativo=True).order_by('segmentacao', 'nome')],
        'lojas': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.order_by('name')],
        'vendedores': [{'id': u.pk, 'nome': _pessoa(u), 'loja': u.sector.name if u.sector_id else ''}
                       for u in vendedores],
    })


@_api
def api_dias(request):
    hoje = timezone.localdate()
    inicio = _mes(request.GET.get('mes'), hoje.replace(day=1))
    fim = _fim_do_mes(inicio)
    dias = {}
    for v in d1.vendas_entre(inicio, fim).prefetch_related(None).prefetch_related('produtos', 'servicos', 'verificacoes_d1'):
        dia = timezone.localtime(v.data_venda).date().isoformat()
        info = dias.setdefault(dia, {'dia': dia, 'total': 0, 'verificadas': 0, 'divergentes': 0, 'partes': 0, 'partes_verificadas': 0})
        info['total'] += 1
        sts = list(d1.situacoes_da_venda(v).values())
        info['partes'] += len(sts)
        info['partes_verificadas'] += sum(1 for s in sts if s != 'PENDENTE')
        if 'PENDENTE' not in sts:
            info['verificadas'] += 1
        if 'DIVERGENTE' in sts:
            info['divergentes'] += 1
    abertas = ContestacaoD1.objects.filter(status=ContestacaoD1.ABERTA).count()
    return _json({'mes': inicio.strftime('%Y-%m'), 'dias': sorted(dias.values(), key=lambda x: x['dia']),
                  'contestacoes_abertas': abertas})


@_api
def api_vendas(request):
    dia = _dia(request.GET.get('dia'), timezone.localdate() - timedelta(days=1))
    inicio = dia.replace(day=1)
    mes = list(d1.vendas_entre(inicio, _fim_do_mes(inicio)))
    idx = d1.indice_do_mes(mes)
    do_dia = _vendas_com_d1(d1.vendas_entre(dia, dia)).order_by('data_venda', 'id')
    return _json({'dia': dia.isoformat(), 'vendas': [_resumo(v, idx) for v in do_dia]})


@_api
def api_contestacoes(request):
    qs = _vendas_com_d1(Venda.objects.filter(contestacoes_d1__status=ContestacaoD1.ABERTA).distinct()
                        .select_related('loja', 'vendedor').prefetch_related('produtos', 'servicos'))
    vendas = list(qs[:200])
    idx = d1.indice_do_mes(vendas)
    return _json({'vendas': [_resumo(v, idx) for v in vendas]})


@_api
def api_busca(request):
    q = (request.GET.get('q') or '').strip()
    dig = slv.so_digitos(q)
    if not dig:
        return _json({'vendas': []})
    filtro = Q(cliente_cpf__contains=dig) if len(dig) >= 11 else Q(pk=int(dig))
    if 4 <= len(dig) < 11:
        filtro |= Q(servicos__numero_acesso__contains=dig)
    qs = _vendas_com_d1(Venda.objects.do_portal().filter(filtro).distinct().select_related('loja', 'vendedor')
                        .prefetch_related('produtos', 'servicos').order_by('-data_venda'))
    vendas = list(qs[:50])
    idx = d1.indice_do_mes(vendas)
    return _json({'vendas': [_resumo(v, idx) for v in vendas]})


def _rastro(venda):
    """Tudo o que aconteceu com a venda, do lançamento ao último ajuste, em ordem."""
    linhas = [{'quando': venda.created_at, 'quem': _pessoa(venda.created_by), 'tipo': 'lancamento',
               'txt': f'Lançou a venda (data da venda {timezone.localtime(venda.data_venda):%d/%m/%Y %H:%M})'}]
    for r in RegistroAlteracao.objects.filter(venda_id=venda.pk).order_by('quando', 'id'):
        linhas.append({'quando': r.quando, 'quem': r.usuario_nome, 'tipo': 'alteracao',
                       'txt': f'{r.objeto_rotulo}: {r.rotulo} {r.antes or "—"} → {r.depois or "—"}',
                       'motivo': r.motivo})
    for l in LogD1.objects.filter(venda_id=venda.pk).order_by('quando', 'id'):
        linhas.append({'quando': l.quando, 'quem': l.usuario_nome or 'Sistema', 'tipo': 'd1',
                       'txt': f'{l.get_acao_display()}' + (f': {l.texto}' if l.texto else '')})
    linhas.sort(key=lambda x: x['quando'])
    for x in linhas:
        x['quando'] = timezone.localtime(x['quando']).strftime('%d/%m/%Y %H:%M')
    return linhas


@_api
def api_venda(request, pk):
    venda = _vendas_com_d1(Venda.objects.do_portal().select_related('loja', 'vendedor', 'created_by')
                           .prefetch_related('produtos', 'servicos', 'pagamentos', 'servicos__plano')).get(pk=pk)
    inicio = timezone.localtime(venda.data_venda).date().replace(day=1)
    idx = d1.indice_do_mes(list(d1.vendas_entre(inicio, _fim_do_mes(inicio))))
    vers = d1.verificacoes_da_venda(venda)
    dados = _resumo(venda, idx)
    for x in dados['partes']:
        x['verificacao'] = _ver_json(vers.get(x['parte']))
    dados.update({
        'data': timezone.localtime(venda.data_venda).strftime('%d/%m/%Y %H:%M'),
        'lancada_em': timezone.localtime(venda.created_at).strftime('%d/%m/%Y %H:%M'),
        'lancada_por': _pessoa(venda.created_by), 'vendedor_id': venda.vendedor_id,
        'telefone': venda.cliente_telefone, 'tipo_venda': venda.tipo_venda, 'observacao': venda.observacao,
        'comprovante': venda.get_comprovante_fiscal_display() if venda.comprovante_fiscal else '',
        'pagamentos': [{'forma': p.get_forma_display(), 'valor': float(p.valor), 'nsu': p.nsu, 'parcelas': p.parcelas,
                        'contrato': p.contrato}
                       for p in venda.pagamentos.all()],
        'produtos': [{'ref': f'P{p.pk}', 'nome': p.nome_produto, 'pilar': PILAR_PRODUTO.get(p.categoria_slv, 'Produto'),
                      'qtde': p.qtde, 'valor': float(p.valor_venda or 0), 'total': float(p.valor_total),
                      'sugerido': _n(p.valor_sugerido), 'calculado': _n(p.valor_calculado), 'editado': p.valor_editado,
                      'serial': p.serial, 'sku': p.sku, 'excluido': p.d1_excluido} for p in venda.produtos.all()],
        'servicos': [{'ref': f'S{s.pk}', 'nome': s.plano_novo or s.servico, 'tipo': s.get_tipo_servico_display()
                      if s.tipo_servico else s.servico, 'pilar': pilar_do_servico(s),
                      'segmentacao': s.segmentacao, 'valor': float(s.valor_plano or 0), 'acesso': s.numero_acesso,
                      'plano_anterior': s.plano_anterior_nome, 'valor_anterior': _n(s.valor_anterior),
                      'delta': _n(s.delta), 'ordem': s.numero_ordem,
                      'instalacao': f'{s.data_instalacao:%d/%m/%Y}' if s.data_instalacao else '', 'portabilidade': s.portabilidade,
                      'excluido': s.d1_excluido} for s in venda.servicos.all()],
        'verificacao': _juntas(d1.partes_da_venda(venda), vers),
        'rastro': _rastro(venda),
        'url_venda': f'/vendas/{venda.pk}/',
    })
    return _json(dados)


@require_POST
@_api
def api_verificar(request, pk):
    body = _corpo(request)
    vers = d1.verificar(pk, request.user, body.get('status'), body.get('correcoes') or [], body.get('observacao') or '', body.get('parte'))
    return _json({'ok': True, 'status': d1.situacao_geral([v.status for v in vers])})


@require_POST
@_api
def api_reabrir(request, pk):
    body = _corpo(request)
    d1.reabrir(pk, request.user, (body.get('motivo') or '')[:300], body.get('parte'))
    return _json({'ok': True})


@require_POST
@_api
def api_decidir(request, pk):
    body = _corpo(request)
    c = d1.decidir(pk, request.user, bool(body.get('procedente')), body.get('resposta') or '')
    return _json({'ok': True, 'status': c.status})
