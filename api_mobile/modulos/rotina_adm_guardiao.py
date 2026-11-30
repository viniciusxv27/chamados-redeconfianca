"""Rotina ADM no app — Missão Guardião (rotina_adm/views_guardiao.py, regras em rotina_adm/guardiao.py).

- GET ``guardiao/?pessoa=&mes=``: a missão da pessoa no ciclo — as 9 missões em 3 pilares, total, nível,
  faixas, o quadro da Agenda de Missões, a grade da Proteção LVUT, o Protocolo de Recuperação e o
  check-list/Rotina de hoje. É o ``guardiao.calcular`` que as 4 abas da web usam
  (views_guardiao.py:72 ``guardiao_tela``), com a mesma escolha de pessoa (``_pessoa``: Visualizador vê
  a própria; Gestor/SUPERADMIN escolhem).
- GET ``guardiao/destaque/``: Guardiões em Destaque (``guardiao.ranking_do_mes``, guardado 5 min).
- POST ``guardiao/lancar/`` (CheckLojas, Estoque Total), ``guardiao/contagem/<id>/regularizar/`` e
  ``guardiao/missao/`` (incluir, mover, excluir): as próprias views web.
"""
from django.urls import path
from rest_framework.response import Response

from .. import dados
from . import rotina_adm_comum as c

SITUACAO_NOME = {'conquistada': 'Conquistada', 'recuperada': 'Recuperada', 'bloqueada': 'Bloqueada',
                 'pendente': 'Pendente', 'perdida': 'Não regularizada', 'nao_realizada': 'Não realizada'}
STATUS_NOME = {'cumprida': 'Cumprida', 'parcial': 'Em andamento', 'perdida': 'Não cumprida', 'pendente': 'Pendente'}


def _lancamento(l):
    if l is None:
        return None
    return {'data': dados.iso(l.data), 'valor': float(l.valor) if l.valor is not None else None,
            'observacao': l.observacao or '', 'lancado_por': c.nome(l.lancado_por)}


def _missao(m):
    """Uma missão (guardiao._resultado + os extras de cada uma), sem objeto do banco."""
    saida = {k: m.get(k) for k in ('chave', 'numero', 'pilar', 'nome', 'descricao', 'maximo', 'pontos', 'pontos_txt',
                                   'pct_barra', 'fonte', 'aviso', 'resumo', 'status', 'pct', 'link')}
    saida['status_nome'] = STATUS_NOME.get(m.get('status'), '')
    if 'lancamento' in m:
        saida['lancamento'] = _lancamento(m['lancamento'])
    if m['chave'] == 'evolucao':
        saida['cursos'] = [{'id': x['curso'].id, 'titulo': x['curso'].titulo, 'prazo': dados.iso(x['curso'].prazo),
                            'situacao': x['situacao'], 'rotulo': x['rotulo']} for x in m.get('cursos', [])]
    if m['chave'] == 'recuperacao':
        saida['abertas'] = [c.contagem_estoque(x) for x in m.get('abertas', [])]
        for k in ('contado', 'div_aberto', 'div_resolvidas'):
            saida[k] = m.get(k)
    if m['chave'] == 'agenda':
        saida['detalhe'] = m.get('detalhe')
    if m['chave'] == 'melhoria':
        saida['aprovadas'], saida['em_analise'] = m.get('aprovadas'), m.get('em_analise')
    if m['chave'] == 'lvut':
        for k in ('conquistadas', 'bloqueadas', 'pendentes', 'perdidas', 'total_contagens'):
            saida[k] = m.get(k)
        saida['janelas'] = [{'n': n, 'de': dados.iso(de), 'ate': dados.iso(ate)} for n, de, ate in m.get('janelas', [])]
        saida['grade'] = [{
            'chave': g['chave'], 'nome': g['nome'], 'pontos': g['pontos'],
            'celulas': [{'janela': x['janela'], 'de': dados.iso(x['de']), 'ate': dados.iso(x['ate']),
                         'situacao': x['situacao'], 'situacao_nome': SITUACAO_NOME.get(x['situacao'], ''),
                         'atual': x['atual'], 'contagem': c.contagem_estoque(x['contagem'])} for x in g['celulas']],
        } for g in m.get('grade', [])]
    return saida


def _cartao(x):
    """Cartão da Agenda de Missões (guardiao.cartoes_da_agenda). ``destino``: aba do app aonde ele leva."""
    link = x.get('link') or ''
    if x['manual']:
        destino = 'agenda'
    elif link == 'lvut':
        destino = 'lvut'
    elif link.startswith('missoes#'):
        destino = 'missoes'
    else:
        destino = 'portal' if link else ''
    return {'titulo': x['titulo'], 'tipo': x['tipo'], 'prazo': dados.iso(x['prazo']), 'status': x['status'],
            'manual': x['manual'], 'id': x['obj'].id if x['obj'] is not None else None, 'atrasada': x['atrasada'],
            'destino': destino, 'link': link if destino == 'portal' else ''}


def _faixas(f):
    return {'lista': [{k: v for k, v in x.items()} for x in f['lista']], 'atual': f['atual'], 'proxima': f['proxima'],
            'falta_txt': f['falta_txt'], 'pct_na_faixa': f['pct_na_faixa'], 'total_txt': f['total_txt'],
            'pct_total': f['pct_total']}


@c.api()
def guardiao(request):
    """A Missão Guardião da pessoa no ciclo (views_guardiao.py:72 ``guardiao_tela``, todas as abas menos a
    de destaque)."""
    from datetime import timedelta

    from django.utils import timezone

    from rotina_adm import guardiao as g, ranking, servicos
    from rotina_adm import views_guardiao as vg
    from rotina_adm.models import ContagemEstoque, MissaoAgenda
    from rotina_adm.permissoes import e_superadmin, pode_gerir
    bruto = c.dj(request)
    pessoa = vg._pessoa(bruto)
    mes = vg._mes(bruto)
    gestor = pode_gerir(request.user)
    d = g.calcular(pessoa, mes)
    hoje = timezone.localdate()
    loja = d['loja']
    saida = {
        'pessoa': {'id': pessoa.id, 'nome': c.nome(pessoa)}, 'loja': c.loja(loja),
        'gestor': gestor, 'superadmin': e_superadmin(request.user), 'proprio': pessoa.id == request.user.id,
        'pode_marcar': vg._pode_marcar(request.user, loja),
        'mes': f'{d["inicio"].year:04d}-{d["inicio"].month:02d}', 'mes_atual': d['inicio'] == hoje.replace(day=1),
        'meses': [{'valor': v, 'nome': n} for v, n in ranking.meses_para_escolher()],
        'inicio': dados.iso(d['inicio']), 'fim': dados.iso(d['fim']), 'hoje': dados.iso(hoje), 'aberto': d['aberto'],
        'ciclo': d['ciclo'], 'mes_extenso': d['mes_extenso'],
        'total': d['total'], 'total_txt': d['total_txt'], 'faltam_txt': d['faltam_txt'], 'nivel': d['nivel'],
        'faixas': _faixas(g.faixas(d['total'])),
        'pilares': [{'chave': p['chave'], 'nome': p['nome'], 'maximo': p['maximo'], 'lema': p['lema'],
                     'pontos': p['pontos'], 'pontos_txt': p['pontos_txt'], 'pct': p['pct'],
                     'missoes': [_missao(m) for m in p['missoes']]} for p in d['pilares']],
        'cartoes': [_cartao(x) for x in d['cartoes']],
        'colunas': [{'status': col['status'], 'nome': col['nome'], 'total': len(col['cartoes'])} for col in d['colunas']],
        'abertas': d['abertas'], 'concluidas': d['concluidas'],
        'atrasadas': [_cartao(x) for x in d['atrasadas']], 'proximas': [_cartao(x) for x in d['proximas']],
        'categorias': [{'valor': v, 'nome': n} for v, n in ContagemEstoque.CATEGORIAS],
        'origens': [{'valor': v, 'nome': n} for v, n in MissaoAgenda.ORIGENS],
        'por_contagem': g.fmt(g.LVUT_POR_CONTAGEM),
        'minimo_estoque_total': g.ESTOQUE_TOTAL_MINIMO,
    }
    if gestor:
        guardioes = list(g.guardioes().order_by('first_name', 'last_name'))
        if pessoa not in guardioes:
            guardioes.insert(0, pessoa)
        saida['guardioes'] = [{'id': u.id, 'nome': c.nome(u), 'detalhe': u.sector.name if u.sector_id else ''}
                              for u in guardioes]
    # Aba Proteção LVUT: a situação da semana por categoria (views_guardiao.py:117).
    if loja is not None:
        saida['estoque_semana'] = c.categorias_estoque(servicos.contagem_estoque(loja))
        # Aba Agenda: check-list de hoje (marca pela mesma rota da central) e a Rotina de hoje.
        saida['checklist_hoje'] = [c.linha_checklist(l) for l in servicos.itens_do_dia(loja, hoje)]
    else:
        saida['estoque_semana'], saida['checklist_hoje'] = [], []
    agenda = servicos.agenda_da_semana(pessoa, hoje - timedelta(days=hoje.weekday()))
    dia = next((x for x in agenda['dias'] if x['hoje']), None) if agenda else None
    saida['tem_rotina'] = agenda is not None
    saida['rotina_hoje'] = ([{'id': i['atividade'].id, 'titulo': i['atividade'].titulo,
                              'inicio': c.hora(i['atividade'].inicio), 'fim': c.hora(i['atividade'].fim),
                              'feita': i['feita']} for i in dia['itens']] if dia else [])
    return Response(saida)


@c.api()
def destaque(request):
    """Guardiões em Destaque (views_guardiao.py:104-116)."""
    from rotina_adm import guardiao as g
    from rotina_adm import views_guardiao as vg
    bruto = c.dj(request)
    pessoa = vg._pessoa(bruto)
    mes = vg._mes(bruto)
    rk = g.ranking_do_mes(mes)
    lider = rk['linhas'][0]['total'] if rk['linhas'] else 0
    linhas = [{
        'posicao': l['posicao'], 'id': l['pessoa'].id, 'nome': l['nome'], 'loja': l['loja'], 'total': l['total'],
        'total_txt': l['total_txt'], 'nivel': l['nivel'], 'atras_do_lider': g.fmt(max(lider - l['total'], 0)),
        'pct_total': round(min(max(l['total'], 0), 100), 1),
        'pilares': [{**pl, 'w': round(pl['pct'] * pl['maximo'] / 100, 2)} for pl in l['pilares']],
        'eu': l['pessoa'].id == pessoa.id,
    } for l in rk['linhas']]
    minha = next((l for l in linhas if l['eu']), None)
    total = minha['total'] if minha else g.calcular(pessoa, mes, com_cartoes=False)['total']
    return Response({
        'mes': f"{rk['inicio'].year:04d}-{rk['inicio'].month:02d}", 'inicio': dados.iso(rk['inicio']),
        'fim': dados.iso(rk['fim']), 'pessoa': {'id': pessoa.id, 'nome': c.nome(pessoa)},
        'linhas': linhas, 'podio': [l for l in linhas[:3] if l['total'] > 0], 'minha': minha,
        'faixas': _faixas(g.faixas(total)),
        'pilares': [{'chave': ch, 'nome': n, 'maximo': mx} for ch, n, mx, _l in g.PILARES],
    })


def _repassar(request, view, campos, *args):
    _resposta, textos = c.chamar_portal(request, view, *args, post=campos)
    problema, mensagem = c.separar(textos)
    if problema:
        return c.erro(problema)
    return Response({'mensagem': mensagem or 'Feito.'})


@c.api(['POST'])
def lancar(request):
    """CheckLojas (a loja registra) e Estoque Total (quem gere lança o %): views_guardiao.py:151."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('acao', 'pessoa', 'mes', 'data', 'valor', 'observacao')}
    return _repassar(request, vg.guardiao_lancar, campos)


@c.api(['POST'])
def regularizar(request, contagem_id):
    """Dá as divergências de uma contagem como regularizadas (views_guardiao.py:247)."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('pessoa', 'mes', 'regularizacao')}
    return _repassar(request, vg.guardiao_regularizar, campos, contagem_id)


@c.api(['POST'])
def missao(request):
    """Agenda de Missões: incluir, mover entre colunas e excluir missão manual (views_guardiao.py:271)."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('acao', 'pessoa', 'mes', 'titulo', 'prazo', 'origem', 'missao', 'status')}
    return _repassar(request, vg.guardiao_missao, campos)


urlpatterns = [
    path('guardiao/', guardiao),
    path('guardiao/destaque/', destaque),
    path('guardiao/lancar/', lancar),
    path('guardiao/contagem/<int:contagem_id>/regularizar/', regularizar),
    path('guardiao/missao/', missao),
]
