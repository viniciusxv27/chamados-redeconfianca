"""Rotina ADM no app — Missão Guardião (rotina_adm/views_guardiao.py, regras em rotina_adm/guardiao.py).

- GET ``guardiao/?pessoa=&mes=``: a missão da pessoa no ciclo — as missões em 3 pilares (11 desde dez/2026), total, nível,
  faixas, o quadro da Agenda de Missões, a grade da Proteção LVUT, o Protocolo de Recuperação e o
  check-list/Rotina de hoje. É o ``guardiao.calcular`` que as 4 abas da web usam
  (views_guardiao.py:72 ``guardiao_tela``), com a mesma escolha de pessoa (``_pessoa``: Visualizador vê
  a própria; Gestor/SUPERADMIN escolhem).
- GET ``guardiao/destaque/``: Guardiões em Destaque (``guardiao.ranking_do_mes``, guardado 5 min).
- POST ``guardiao/lancar/`` (CheckLojas, Segurança de Estoque), ``guardiao/contagem/<id>/regularizar/`` e
  ``guardiao/missao/`` (incluir, mover, excluir): as próprias views web.
- Ciclo 1 (dez/2026, de2b351d): POST ``guardiao/foto/`` (Organização de Loja: enviar fotos em multipart, excluir,
  aprovar, reprovar com motivo — ``views_guardiao.guardiao_foto``) e ``guardiao/fechamento/`` (DP valida, Operações
  homologa, SUPERADMIN reabre — ``guardiao_fechamento``). O destaque traz o Top 3 com os prêmios, a jornada do ciclo
  com a bonificação e o passo a passo do fechamento.
- ``guardiao/chips/`` (GET) e ``entregar/``, ``acao/``, ``conferir/`` (POST): a aba "Gestão de Mercadorias" (antes "Chips e Películas")
  (rotina_adm/views_chips.py, 09/12/2026) — as próprias views web.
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
            'valor_chips': float(l.valor_chips) if l.valor_chips is not None else None,
            'observacao': l.observacao or '', 'lancado_por': c.nome(l.lancado_por)}


def _url_foto(request, e):
    url = e.url
    return dados.absoluta(request, url) if url.startswith('/') else url


def _missao(m, request=None):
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
    if m['chave'] == 'estoque_total':
        saida['indices'] = m.get('indices', [])
    if m['chave'] == 'organizacao':
        saida['ambientes'] = [{
            'chave': a['chave'], 'nome': a['nome'], 'ok': a['ok'], 'aprovado': a['aprovado'], 'reprovado': a['reprovado'],
            'fotos': [{'id': e.id, 'url': _url_foto(request, e) if request else e.url, 'status': e.status, 'status_nome': e.get_status_display(),
                       'motivo': e.motivo, 'enviada_em': dados.iso(e.enviada_em), 'enviada_por': c.nome(e.enviada_por)}
                      for e in a['fotos']],
        } for a in m.get('ambientes', [])]
    if m['chave'] == 'assiduidade':
        p = m.get('ponto')
        saida['ponto'] = None if not p else {
            **{k: p.get(k) for k in ('elegiveis', 'cumpridos', 'trabalhados', 'conformes', 'presenca_txt', 'pontual_txt')},
            'faltas': [dados.iso(d) for d in p['faltas']], 'esquecidos': [dados.iso(d) for d in p['esquecidos']],
            'atrasos': [{'data': dados.iso(d), 'minutos': n} for d, n in p['atrasos']]}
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
    from rotina_adm import guardiao_fotos as gf
    from rotina_adm import views_guardiao as vg
    from rotina_adm.models import ContagemEstoque, MissaoAgenda
    from rotina_adm.permissoes import e_superadmin, pode_gerir
    bruto = c.dj(request)
    pessoa = vg._pessoa(bruto)
    mes = vg._mes(bruto)
    gestor = pode_gerir(request.user)
    lojas, escolhida = vg._lojas(bruto, pessoa)          # ?loja= de quem atende mais de uma, como na web
    principal = servicos.loja_principal(pessoa)
    d = g.calcular(pessoa, mes, loja=escolhida)
    media = g.media_das_lojas(pessoa, mes, pronto=d) if len(lojas) > 1 else None
    no_ranking = media['total'] if media else (d['total'] if d['loja'] == principal else None)
    hoje = timezone.localdate()
    loja = d['loja']
    saida = {
        'pessoa': {'id': pessoa.id, 'nome': c.nome(pessoa)}, 'loja': c.loja(loja),
        'lojas': [c.loja(l) for l in lojas] if len(lojas) > 1 else [], 'loja_do_ranking': c.loja(principal),
        'media_lojas': media and {**media, 'lojas': [{**c.loja(x['loja']), 'total_txt': x['total_txt']} for x in media['lojas']]},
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
                     'missoes': [_missao(m, request) for m in p['missoes']]} for p in d['pilares']],
        'cartoes': [_cartao(x) for x in d['cartoes']],
        'colunas': [{'status': col['status'], 'nome': col['nome'], 'total': len(col['cartoes'])} for col in d['colunas']],
        'abertas': d['abertas'], 'concluidas': d['concluidas'],
        'atrasadas': [_cartao(x) for x in d['atrasadas']], 'proximas': [_cartao(x) for x in d['proximas']],
        'categorias': [{'valor': v, 'nome': n} for v, n in ContagemEstoque.CATEGORIAS],
        'origens': [{'valor': v, 'nome': n} for v, n in MissaoAgenda.ORIGENS],
        'por_contagem': g.fmt(g.LVUT_POR_CONTAGEM),
        'minimo_estoque_total': g.ESTOQUE_TOTAL_MINIMO,
        'minimo_estoque_chips': g.ESTOQUE_CHIPS_MINIMO if d['regras_novas'] else None,
        'url_missoes': f'/rotina-adm/guardiao/missoes/?mes={d["inicio"]:%Y-%m}' + (f'&pessoa={pessoa.id}' if gestor else '')
                       + (f'&loja={loja.id}' if loja and len(lojas) > 1 else ''),
        'regras_novas': bool(d['regras_novas']),
        # Organização de Loja: a loja envia dentro do próprio mês, até 10 fotos por ambiente (guardiao_fotos.py).
        'fotos_por_ambiente': gf.LIMITE_POR_AMBIENTE,
        'homologado': False, 'homologado_em': None, 'homologado_total': '', 'homologado_difere': False,
    }
    # Mês homologado: vale o que foi guardado; a tela mostra a conta de hoje (views_guardiao.py guardiao_tela).
    fech = g.fechamento(d['inicio'])
    if fech is not None and fech.homologado_em:
        meu = next((l for l in fech.linhas if l['id'] == pessoa.id), None)
        saida.update(homologado=True, homologado_em=dados.iso(fech.homologado_em),
                     homologado_total=g.fmt(meu['total']) if meu else '',
                     homologado_difere=bool(meu and no_ranking is not None and abs(meu['total'] - no_ranking) >= 0.01))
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
    """Guardiões em Destaque (views_guardiao.py ``guardiao_tela`` aba destaque): ranking, Top 3 com os prêmios,
    jornada do ciclo com a bonificação e, para quem gere, o fechamento do mês."""
    from django.utils import timezone

    from rotina_adm import guardiao as g
    from rotina_adm import views_guardiao as vg
    from rotina_adm.permissoes import e_superadmin, pode_gerir
    bruto = c.dj(request)
    pessoa = vg._pessoa(bruto)
    mes = vg._mes(bruto)
    rk = g.ranking_do_mes(mes)
    lider = rk['linhas'][0]['total'] if rk['linhas'] else 0
    premios = {l['pessoa'].id: l.get('premio') for l in g.podio(rk['linhas'], rk['inicio'])}
    linhas = [{
        'posicao': l['posicao'], 'id': l['pessoa'].id, 'nome': l['nome'], 'loja': l['loja'], 'total': l['total'],
        'total_txt': l['total_txt'], 'nivel': l['nivel'], 'atras_do_lider': g.fmt(max(lider - l['total'], 0)),
        'pct_total': round(min(max(l['total'], 0), 100), 1),
        'pilares': [{**pl, 'w': round(pl['pct'] * pl['maximo'] / 100, 2)} for pl in l['pilares']],
        'eu': l['pessoa'].id == pessoa.id, 'elegivel': l['pessoa'].id in premios, 'premio': premios.get(l['pessoa'].id),
        'aprovacao_txt': l.get('aprovacao_txt') or '',
    } for l in rk['linhas']]
    novo = g.ciclo_novo(rk['inicio'])
    gestor = pode_gerir(request.user)
    hoje = timezone.localdate()
    fech = rk['fechamento']
    jornada = g.jornada_do_ciclo(pessoa, rk['inicio']) if novo else None
    fechamento = None
    if gestor and novo:
        fechamento = {
            'dp_validado_em': dados.iso(fech.dp_validado_em) if fech else None,
            'dp_validado_por': c.nome(fech.dp_validado_por) if fech and fech.dp_validado_por_id else None,
            'homologado_em': dados.iso(fech.homologado_em) if fech else None,
            'homologado_por': c.nome(fech.homologado_por) if fech and fech.homologado_por_id else None,
            'fotos_sem_avaliacao': g.fotos_sem_avaliacao(rk['inicio']),
            'pode_fechar': not g.erro_para_fechar(rk['inicio']),
            'existe': fech is not None,
            'aberto': rk['inicio'] >= hoje.replace(day=1),
        }
    minha = next((l for l in linhas if l['eu']), None)
    total = minha['total'] if minha else g.calcular(pessoa, mes, com_cartoes=False)['total']
    return Response({
        'mes': f"{rk['inicio'].year:04d}-{rk['inicio'].month:02d}", 'inicio': dados.iso(rk['inicio']),
        'fim': dados.iso(rk['fim']), 'pessoa': {'id': pessoa.id, 'nome': c.nome(pessoa)},
        'linhas': linhas, 'podio': [l for l in linhas if l['id'] in premios],
        'homologado': bool(rk['fechamento'] and rk['fechamento'].homologado_em),
        'destaque_minimo': g.DESTAQUE_MINIMO if g.ciclo_novo(rk['inicio']) else None, 'minha': minha,
        'faixas': _faixas(g.faixas(total)),
        'pilares': [{'chave': ch, 'nome': n, 'maximo': mx} for ch, n, mx, _l in g.PILARES],
        'regras_novas': novo, 'gestor': gestor, 'superadmin': e_superadmin(request.user),
        'proprio': pessoa.id == request.user.id, 'aberto': rk['inicio'] >= hoje.replace(day=1),
        'homologado_em': dados.iso(fech.homologado_em) if fech and fech.homologado_em else None,
        'premios': [dict(p) for p in g.PREMIOS] if novo else [],
        'jornada': None if not jornada else {
            'numero': jornada['numero'], 'media_txt': jornada['media_txt'], 'parcial': jornada['parcial'],
            'nivel': jornada['nivel'], 'bonificacao': jornada['bonificacao'],
            'meses': [{'mes': f"{x['inicio']:%Y-%m}", 'nome': x['nome'], 'ano': x['ano'], 'total_txt': x['total_txt'],
                       'homologado': x['homologado'], 'futuro': x['futuro'], 'atual': x['atual'], 'foco': x['foco']}
                      for x in jornada['meses']],
        },
        'bonificacao': ([{'nome': n[1], 'classe': n[2], 'texto': g.BONIFICACAO[n[2]]} for n in g.NIVEIS] if novo else []),
        'fechamento': fechamento,
    })


def _repassar(request, view, campos, *args, arquivos=None):
    _resposta, textos = c.chamar_portal(request, view, *args, post=campos, arquivos=arquivos)
    problema, mensagem = c.separar(textos)
    if problema:
        return c.erro(problema)
    return Response({'mensagem': mensagem or 'Feito.'})


@c.api(['POST'])
def lancar(request):
    """CheckLojas (a loja registra) e Segurança de Estoque (quem gere lança; desde dez/2026, ``valor`` e ``valor_chips``): views_guardiao.py:151."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('acao', 'pessoa', 'mes', 'loja', 'data', 'valor', 'valor_chips', 'observacao')}
    return _repassar(request, vg.guardiao_lancar, campos)


@c.api(['POST'])
def regularizar(request, contagem_id):
    """Dá as divergências de uma contagem como regularizadas (views_guardiao.py:247)."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('pessoa', 'mes', 'loja', 'regularizacao')}
    return _repassar(request, vg.guardiao_regularizar, campos, contagem_id)


@c.api(['POST'])
def missao(request):
    """Agenda de Missões: incluir, mover entre colunas e excluir missão manual (views_guardiao.py:271)."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('acao', 'pessoa', 'mes', 'loja', 'titulo', 'prazo', 'origem', 'missao', 'status')}
    return _repassar(request, vg.guardiao_missao, campos)


def _api_com_arquivos(metodos):
    """``c.api`` aceitando também multipart (as fotos da Organização de Loja)."""
    from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
    from rest_framework.parsers import FormParser, JSONParser, MultiPartParser

    from ..autenticacao import TokenMobileAuthentication
    from . import permissao

    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao(c.CHAVE)])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


@_api_com_arquivos(['POST'])
def foto(request):
    """Organização de Loja (views_guardiao.py ``guardiao_foto``): ``acao`` enviar (``ambiente`` LOJA|ESTOQUE +
    ``fotos`` em multipart), excluir, aprovar ou reprovar (``foto`` + ``motivo``)."""
    from rotina_adm import guardiao as g
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('acao', 'pessoa', 'mes', 'loja', 'ambiente', 'foto', 'motivo')}
    if campos['acao'] == 'enviar':
        # A view da web só esconde o envio no mês homologado (não confere no POST); aqui a trava é explícita.
        inicio, _fim, _hoje = g.periodo(str(campos['mes'] or '').strip())
        if g.homologado(inicio):
            return c.erro(vg.MES_HOMOLOGADO)
    fotos = request.FILES.getlist('fotos') if hasattr(request, 'FILES') else []
    return _repassar(request, vg.guardiao_foto, campos, arquivos={'fotos': fotos})


@c.api(['POST'])
def fechamento(request):
    """Fechamento do mês (views_guardiao.py ``guardiao_fechamento``): ``acao`` validar_dp, homologar ou reabrir."""
    from rotina_adm import views_guardiao as vg
    campos = {k: request.data.get(k) for k in ('acao', 'pessoa', 'mes')}
    return _repassar(request, vg.guardiao_fechamento, campos)


# ── Chips e Películas com os consultores (rotina_adm/views_chips.py, 09/12/2026) ──────────────────────
LIMITE_ITENS_APP = 150


def _item_chip(i):
    return {
        'id': i.id, 'tipo': i.tipo, 'tipo_nome': i.get_tipo_display(), 'codigo': i.codigo, 'descricao': i.descricao,
        'quantidade': i.quantidade, 'consultor': {'id': i.consultor_id, 'nome': c.nome(i.consultor)} if i.consultor_id else None,
        'situacao': i.situacao, 'situacao_nome': i.get_situacao_display(),
        'motivo': i.motivo, 'motivo_nome': i.get_motivo_display() if i.motivo else '', 'detalhe': i.detalhe,
        'entregue_em': dados.iso(i.entregue_em), 'entregue_por': c.nome(i.entregue_por),
        'observacao': i.observacao, 'venda_id': i.venda_id, 'venda_data': dados.iso(i.venda_data),
        'venda_vendedor': i.venda_vendedor, 'venda_nf': i.venda_nf, 'conferido_em': dados.iso(i.conferido_em),
    }


@c.api()
def chips(request):
    """A aba "Gestão de Mercadorias" da Visão Guardião (views_chips.py ``chips_tela``): entrega por consultor
    (ICCID/serial ou película por quantidade), situação de cada item e as divergências com a conciliação
    SAP × Vivo GO. ?loja= (gestor, ou quem atende mais de uma) &consultor= &tipo= &situacao= &motivo= &de= &ate= &busca=."""
    from rotina_adm import chips as ch
    from rotina_adm import servicos
    from rotina_adm import views_chips as vc
    from rotina_adm.models import ItemConsultor
    from rotina_adm.permissoes import pode_gerir, tem_varias_lojas
    bruto = c.dj(request)
    loja = vc._loja(bruto)
    gestor = pode_gerir(request.user)
    varias = tem_varias_lojas(request.user)
    f = vc._filtros(bruto)
    base = {
        'loja': c.loja(loja), 'gestor': gestor,
        'lojas': [c.loja(x) for x in (servicos.lojas() if gestor else servicos.lojas_da_pessoa(request.user) if varias else [])],
        'tipos': [{'valor': v, 'nome': n} for v, n in ItemConsultor.TIPOS],
        'situacoes': [{'valor': v, 'nome': n} for v, n in ItemConsultor.SITUACOES],
        'motivos': [{'valor': v, 'nome': n} for v, n in ItemConsultor.MOTIVOS],
        'resolucoes': [{'valor': v, 'nome': n} for v, n in ch.RESOLUCOES],
        'filtros': f,
    }
    if loja is None:
        return Response({**base, 'pode_registrar': False, 'consultores': [], 'totais': None, 'resumo': [],
                         'itens': [], 'itens_total': 0, 'divergentes': []})
    # Como a web: cruza com o espelho da Visão SAP a cada abertura (sem ir ao SAP) e, se faz tempo, confere
    # em segundo plano.
    try:
        ch.conferir([loja], com_sap=False)
    except Exception:  # noqa: BLE001 — a tela abre mesmo se o espelho falhar
        pass
    disparou = ch.conferir_em_segundo_plano(loja) if ch.precisa_conferir(loja) else False
    todos = list(vc._itens(loja, f, sem_situacao=True))
    filtrados = [i for i in todos if (not f['situacao'] or i.situacao == f['situacao'])
                 and (not f['motivo'] or i.motivo == f['motivo'])]
    da_loja = list(ItemConsultor.objects.filter(loja=loja).only('situacao', 'quantidade', 'conferido_em', 'chave'))
    divergentes = list(ItemConsultor.objects.filter(loja=loja, situacao=ItemConsultor.DIVERGENTE)
                       .select_related('consultor', 'entregue_por').order_by('consultor__first_name', 'motivo', 'entregue_em'))
    ultima = max((i.conferido_em for i in da_loja if i.conferido_em), default=None)
    return Response({
        **base,
        'pode_registrar': vc._pode_registrar(request.user, loja),
        'consultores': [{'id': u.id, 'nome': c.nome(u)} for u in vc._consultores(loja)],
        'totais': ch.totais(da_loja), 'totais_filtro': ch.totais(todos),
        'resumo': [{'consultor': {'id': l['consultor'].id, 'nome': c.nome(l['consultor'])} if l['consultor'] else None,
                    **{k: l[k] for k in ('recebidos', 'vendidos', 'em_maos', 'divergentes', 'devolvidos', 'chips', 'peliculas')}}
                   for l in ch.resumo_por_consultor(todos)],
        'itens': [_item_chip(i) for i in filtrados[:LIMITE_ITENS_APP]], 'itens_total': len(filtrados),
        'limite': LIMITE_ITENS_APP,
        'divergentes': [_item_chip(i) for i in divergentes[:LIMITE_ITENS_APP]],
        'ultima_conferencia': dados.iso(ultima), 'conferindo': bool(disparou or ch.conferindo(loja)),
        'url_web': '/rotina-adm/guardiao/chips/' + (f'?loja={loja.id}' if gestor or varias else ''),
    })


@c.api(['POST'])
def chips_entregar(request):
    """Entrega a um consultor (views_chips.py ``chips_entregar``): {loja?, consultor, data, observacao, tipo +
    codigos (um ICCID/serial por linha)} ou {modo: quantidade, descricao, quantidade} (película sem serial)."""
    from rotina_adm import views_chips as vc
    campos = {k: request.data.get(k) for k in ('loja', 'consultor', 'data', 'observacao', 'tipo', 'codigos', 'modo',
                                                'descricao', 'quantidade')}
    return _repassar(request, vc.chips_entregar, campos)


@c.api(['POST'])
def chips_acao(request):
    """Transferir, devolver, dar baixa (película por quantidade) ou tratar divergência (views_chips.py
    ``chips_acao``): {loja?, acao, itens: [ids], para?, quantidade?, resolucao?, observacao}."""
    from rotina_adm import views_chips as vc
    itens = request.data.get('itens') or []
    if not isinstance(itens, (list, tuple)):
        itens = [itens]
    campos = {k: request.data.get(k) for k in ('loja', 'acao', 'para', 'quantidade', 'resolucao', 'observacao')}
    campos['itens'] = [str(i) for i in itens]
    return _repassar(request, vc.chips_acao, campos)


@c.api(['POST'])
def chips_conferir(request):
    """Conferência completa agora (vendas do Vivo GO × SAP, espelho da Visão SAP e estoque)."""
    from rotina_adm import views_chips as vc
    return _repassar(request, vc.chips_conferir, {'loja': request.data.get('loja')})


urlpatterns = [
    path('guardiao/chips/', chips),
    path('guardiao/chips/entregar/', chips_entregar),
    path('guardiao/chips/acao/', chips_acao),
    path('guardiao/chips/conferir/', chips_conferir),
    path('guardiao/', guardiao),
    path('guardiao/destaque/', destaque),
    path('guardiao/lancar/', lancar),
    path('guardiao/contagem/<int:contagem_id>/regularizar/', regularizar),
    path('guardiao/missao/', missao),
    path('guardiao/foto/', foto),
    path('guardiao/fechamento/', fechamento),
]
