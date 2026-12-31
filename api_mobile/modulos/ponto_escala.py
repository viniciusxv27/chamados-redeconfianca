"""As partes da escala no app (09–10/12/2026), além da grade da semana (que mora em ponto_gestao.py).

Cada tela segue a regra única de acesso da web (``tangerino.escala.lojas_permitidas``) e cada gravação passa
pela própria view da web (``chamar_view``), com as mensagens dela:

- grupos de escala por loja → ``views.escala_modelos`` (cartões por loja: carga, 7 dias ou as semanas do
  revezamento, pessoas, cor, checklist, "mudou de loja"); copiar para lojas → ``views.escala_grupo_copiar``.
  Desde 14/12/2026 vem junto o calendário da web (``escala_unificada.com_a_semana``: a semana salva de cada um e,
  no dia em branco, o horário do grupo), os feriados, a carga exigida da loja (ES 40h, RJ e SP 42h), as lojas sem
  escala e as que saíram da escala. Consultor vê só o grupo dele;
- montar os grupos pela escala da semana → ``views.escala_grupos_montar``; aprovação da Diretoria →
  ``views.escala_grupos_aprovacao``; tirar/voltar loja → ``views.escala_loja_fechada`` (SUPERADMIN);
  Criar/editar o grupo, importar da Sólides, ligar pessoas e gravar na Sólides ficam na tela do portal
  (o app abre a página do portal): é lá que a Sólides é chamada;
- pedidos ao DP → ``views.escala_pedidos`` (ver e marcar "Ajustado na Sólides"/reabrir);
- irregularidades (painel do DP) → ``views.escala_irregularidades`` (alertas por loja e sinalizar a loja);
- "Já corrigi" da loja → ``views.escala_sinalizacao_corrigida``;
- horário das lojas → ``views.escala_lojas`` / ``escala_loja_form`` (rua: horário único; shopping: 2 turnos);
- acessos → ``views.escala_acessos`` (só o SUPERADMIN: liberações por pessoa, automáticos e a carga padrão).

Nada aqui fala com a Sólides.
"""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Prefetch, Q
from django.http import Http404
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from .ponto_comum import PERM, chamar_view, dados_do_corpo, erro

User = get_user_model()
DIAS_SEMANA = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo']


def _svc():
    from tangerino import escala as escala_svc
    return escala_svc


def _exigir(user, area, acao='ver'):
    escala_svc = _svc()
    if not escala_svc.lojas_permitidas(user, area, acao):
        raise PermissionDenied('Você não tem acesso a esta parte da escala. Peça ao SUPERADMIN.')


def _resposta_da_view(avisos, padrao='Feito.'):
    """O texto das mensagens da view. Com sucesso e erro juntos (parte feita, parte recusada), é 200 com ``parcial``."""
    erros = [t for n, t in avisos if n == 'error']
    if erros and not any(n == 'success' for n, _t in avisos):
        return erro(erros[0])
    return Response({'ok': True, 'parcial': bool(erros), 'mensagem': ' '.join(t for _n, t in avisos) or padrao})


def _semana(request):
    escala_svc = _svc()
    try:
        base = date.fromisoformat(request.query_params.get('inicio') or '')
    except ValueError:
        base = timezone.localdate()
    return escala_svc.monday_of(base)


def _hm(t):
    return t.strftime('%H:%M') if t else None


def _pode_na_loja(lojas, setor_id):
    return lojas == _svc().TODAS or (setor_id in lojas if setor_id else False)


# ── Grupos de escala por loja ────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def grupos(request):
    """/ponto/escala/grupos/ (views.escala_modelos): os cartões, o calendário com a semana de verdade de cada um,
    os feriados, a carga exigida e, sem loja escolhida, as lojas sem escala. O consultor vê só o grupo em que está."""
    from tangerino import aprovacao_escala, feriados, modelos_escala
    from tangerino import escala_unificada as eu
    from tangerino.models import Escala, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa
    from tangerino.views import _lojas_fechadas_qs, _lojas_qs
    escala_svc = _svc()
    user = request.user
    ver = escala_svc.lojas_permitidas(user, 'grupos', 'ver')
    editar = escala_svc.lojas_permitidas(user, 'grupos', 'editar')
    diretoria = aprovacao_escala.e_diretoria(user)
    meus = []
    if not ver and not editar and not diretoria:
        meus = list(ModeloEscalaPessoa.objects.filter(colaborador=user, modelo__inativo=False)
                    .values_list('modelo_id', flat=True))
        if not meus:
            raise PermissionDenied('Você não tem acesso a esta parte da escala. Peça ao SUPERADMIN.')
    loja = '' if meus else (request.query_params.get('loja') or '').strip()
    hoje = timezone.localdate()
    desde = escala_svc.monday_of(hoje - timedelta(days=190 if loja.isdigit() else 62))
    if ver == escala_svc.TODAS:
        com_semana = Escala.objects.filter(semana_inicio__gte=desde).values_list('colaborador__sector_id', 'setor_id')
        lojas = list(_lojas_qs(ver).filter(Q(grupos_escala__isnull=False)
                                           | Q(pk__in={x for par in com_semana for x in par if x})).distinct())
    else:
        lojas = list(_lojas_qs(ver))
    qs = ModeloEscala.objects.select_related('setor').annotate(n_pessoas=Count('pessoas')).prefetch_related(
        Prefetch('dias', queryset=ModeloEscalaDia.objects.order_by('dia_semana')),
        Prefetch('pessoas', queryset=ModeloEscalaPessoa.objects.select_related('colaborador')))
    if meus:
        qs = qs.filter(pk__in=meus)
    elif ver != escala_svc.TODAS:
        qs = qs.filter(setor_id__in=ver)
    qs = qs.exclude(setor_id__in=modelos_escala.lojas_fechadas())
    if not loja and not meus and len(lojas) == 1:  # quem só tem uma loja já abre nela
        loja = str(lojas[0].pk)
    if loja == 'moldes' and ver == escala_svc.TODAS:
        qs = qs.filter(setor__isnull=True)
    elif loja.isdigit():
        qs = qs.filter(setor_id=int(loja))
    modelos = list(qs.order_by('inativo', 'setor__name', 'nome'))
    saida = []
    uf_loja = ''
    for m in modelos:
        mudou = modelos_escala.mudou_de_loja(m) if m.setor_id else set()
        pode_editar = _pode_na_loja(editar, m.setor_id)
        partes = set() if pode_editar or meus else escala_svc.partes_editaveis(user, m)
        exigida, uf = modelos_escala.carga_exigida(m.setor)
        uf_loja = uf_loja or uf or ''
        passos = [('Horários', m.minutos_semana > 0), ('Pessoas', m.n_pessoas > 0), ('Sólides', bool(m.tangerino_id))]
        saida.append({
            'id': m.pk, 'nome': m.nome, 'descricao': m.descricao or None, 'cor': m.cor_exibida, 'inativo': m.inativo,
            'loja': m.setor.name if m.setor_id else None, 'loja_id': m.setor_id,
            'horas_semana': round(m.horas_semana, 2), 'resumo': modelos_escala.resumo_semana(m),
            'dias': [modelos_escala.celula_curta(m, d) for d in range(7)],
            'semanas': ([{'n': n, 'horas': round(m.minutos_da_semana(n) / 60, 2),
                          'dias': [modelos_escala.celula_curta(m, d, n) for d in range(7)]}
                         for n in range(1, m.n_semanas + 1)] if m.n_semanas > 1 else []),
            'pessoas': [{'id': x.colaborador_id, 'nome': x.colaborador.get_full_name() or x.colaborador.username,
                         'mudou_de_loja': x.colaborador_id in mudou} for x in m.pessoas.all()],
            'n_mudou': len(mudou), 'na_solides': bool(m.tangerino_id),
            'passos': [{'rotulo': r, 'ok': ok} for r, ok in passos], 'pronto': sum(1 for _r, ok in passos if ok),
            'pode_editar': pode_editar, 'partes': sorted(partes),
            'exigida': exigida or None, 'uf': uf or None, 'erros_carga': modelos_escala.erros_da_carga(m),
            'aprovacao': m.aprovacao if m.setor_id else None, 'aprovacao_nome': m.get_aprovacao_display(),
            'aprovacao_motivo': m.aprovacao_motivo or None,
            'url_web': f'/ponto/escala/grupos/{m.pk}/',
        })
    ativos = [g for g in saida if not g['inativo']]
    placar = {'grupos': len(ativos), 'pessoas': sum(len(g['pessoas']) for g in ativos),
              'cargas': sorted({round(g['horas_semana'], 1) for g in ativos if g['horas_semana']}),
              'mudou': sum(g['n_mudou'] for g in ativos)}
    equipe = None
    if loja.isdigit() and not meus and _pode_na_loja(ver, int(loja)):
        elegiveis = list(modelos_escala.pessoas_elegiveis(int(loja)))
        em_grupo = set(ModeloEscalaPessoa.objects.filter(
            colaborador_id__in=[u.pk for u in elegiveis], modelo__setor_id=int(loja), modelo__inativo=False)
            .values_list('colaborador_id', flat=True))
        faltam = [u for u in elegiveis if u.pk not in em_grupo]
        equipe = {'total': len(elegiveis), 'em_grupo': len(em_grupo), 'n_faltam': len(faltam),
                  'faltam': [u.get_full_name() or u.username for u in faltam[:12]],
                  'pct': round(100 * len(em_grupo) / len(elegiveis)) if elegiveis else 0,
                  'pode_montar': bool(faltam) and _pode_na_loja(editar, int(loja))
                  and bool(modelos_escala.carga_exigida(next((x for x in lojas if str(x.pk) == loja), None))[0])}
    lojas_copiar = list(_lojas_qs(editar)) if editar else []
    sem_escala = modelos_escala.lojas_sem_escala(ver) if ver and not loja and not meus else None
    if sem_escala:
        sem_escala = {**sem_escala, 'sem': [{'id': x['loja'].pk, 'nome': x['nome'], 'situacao': x['situacao'],
                                             'grupos': x['grupos'], 'equipe': x['equipe'],
                                             'pode_criar': _pode_na_loja(editar, x['loja'].pk)}
                                            for x in sem_escala['sem']]}
    if meus or loja == 'moldes':
        sem_grupo = None
    elif loja.isdigit():
        sem_grupo = [int(loja)] if _pode_na_loja(ver, int(loja)) else []
    else:
        sem_grupo = 'TODAS' if ver == escala_svc.TODAS else list(ver)
    calendario = eu.com_a_semana(modelos_escala.dados_visao_unida(modelos), modelos, sem_grupo, desde)
    ufs = (uf_loja,) if uf_loja and (loja.isdigit() or meus) else ('ES', 'RJ', 'SP')
    superadmin = modelos_escala.e_superadmin(user)
    return Response({
        'grupos': saida, 'placar': placar, 'equipe': equipe, 'loja': loja,
        'lojas': [{'id': x.pk, 'nome': x.name} for x in lojas], 'na_rede': editar == escala_svc.TODAS,
        'pode_criar': bool(editar), 'lojas_copiar': [{'id': x.pk, 'nome': x.name} for x in lojas_copiar],
        'gravacao_ligada': modelos_escala.gravacao_ligada(),
        'so_meu': bool(meus), 'sem_escala': sem_escala, 'calendario': calendario, 'desde': desde.isoformat(),
        'hoje': hoje.isoformat(),
        'feriados': [f for a in range(hoje.year - 1, hoje.year + 3) for f in feriados.com_nome(a, ufs)],
        'fechadas': [{'id': x.pk, 'nome': x.name} for x in _lojas_fechadas_qs()] if superadmin else [],
        'pode_fechar_loja': superadmin, 'pode_ver_semana': escala_svc.pode_ver_semana(user),
        'e_diretoria': diretoria, 'n_para_aprovar': aprovacao_escala.pendentes().count() if diretoria else 0,
        'url_novo': '/ponto/escala/grupos/novo/' + (f'?loja={loja}' if loja.isdigit() else ''),
    })


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def grupo_copiar(request, pk):
    """Copiar para lojas (views.escala_grupo_copiar): horários, folgas e opções, sem as pessoas. Corpo: {lojas: [ids]}."""
    from tangerino import views as web
    corpo = request.data
    lojas = [str(x) for x in (corpo.get('lojas') or [])]
    _r, avisos = chamar_view(request, web.escala_grupo_copiar, pk, post={'lojas': lojas})
    return _resposta_da_view(avisos)


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def grupo_excluir(request, pk):
    """Excluir o grupo (views.escala_grupo_excluir): as pessoas ficam sem grupo; as semanas salvas ficam. Sem corpo."""
    from tangerino import views as web
    _r, avisos = chamar_view(request, web.escala_grupo_excluir, pk, post={})
    return _resposta_da_view(avisos)


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def grupos_montar(request):
    """"Montar pela escala da semana" (views.escala_grupos_montar): põe em grupo quem já tem a semana montada. {loja}"""
    from tangerino import views as web
    _r, avisos = chamar_view(request, web.escala_grupos_montar, post={'loja': request.data.get('loja') or ''})
    return _resposta_da_view(avisos)


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def loja_fechada(request, setor_id):
    """SUPERADMIN tira da escala a loja que não existe mais, ou a traz de volta (views.escala_loja_fechada). {fechar}"""
    from tangerino import views as web
    fechar = str(request.data.get('fechar')).lower() in ('1', 'true')
    _r, avisos = chamar_view(request, web.escala_loja_fechada, setor_id, post={'fechar': '1' if fechar else '0'})
    return _resposta_da_view(avisos)


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def aprovacao(request):
    """Aprovação dos grupos pela Diretoria (views.escala_grupos_aprovacao). Para os outros a tela não existe (404).

    POST {acao: aprovar|recusar, grupo, motivo?} ou {acao: aprovar_marcados, marcados: [ids]}: a própria view."""
    from tangerino import aprovacao_escala as apr
    from tangerino import modelos_escala
    from tangerino import views as web
    from tangerino.models import ModeloEscala
    if not apr.e_diretoria(request.user):
        raise Http404
    if request.method == 'POST':
        corpo = request.data
        _r, avisos = chamar_view(request, web.escala_grupos_aprovacao, post={
            'acao': corpo.get('acao') or '', 'grupo': corpo.get('grupo') or '', 'motivo': corpo.get('motivo') or '',
            'marcados': [str(x) for x in (corpo.get('marcados') or [])]})
        return _resposta_da_view(avisos)

    def nome(u):
        return (u.get_full_name() or u.username) if u else None

    def preparar(qs):
        saida = []
        for m in (qs.select_related('setor', 'criado_por', 'atualizado_por', 'aprovacao_por')
                  .prefetch_related('dias').annotate(n_pessoas=Count('pessoas'))):
            exigida, uf = modelos_escala.carga_exigida(m.setor)
            saida.append({
                'id': m.pk, 'nome': m.nome, 'cor': m.cor_exibida, 'loja': m.setor.name if m.setor_id else None,
                'loja_id': m.setor_id, 'n_pessoas': m.n_pessoas, 'exigida': exigida or None, 'uf': uf or None,
                'erros_carga': modelos_escala.erros_da_carga(m),
                'semanas': [{'n': n, 'horas': round(m.minutos_da_semana(n) / 60, 2),
                             'dias': [modelos_escala.celula_curta(m, d, n) for d in range(7)]}
                            for n in range(1, m.n_semanas + 1)],
                'montado_por': nome(m.atualizado_por or m.criado_por), 'aprovacao': m.aprovacao,
                'aprovacao_nome': m.get_aprovacao_display(), 'motivo': m.aprovacao_motivo or None,
                'decidido_por': nome(m.aprovacao_por), 'decidido_em': dados.iso(m.aprovacao_em),
                'url_web': f'/ponto/escala/grupos/{m.pk}/',
            })
        return saida

    decididos = (ModeloEscala.objects.exclude(aprovacao=ModeloEscala.PENDENTE).exclude(aprovacao_em=None)
                 .order_by('-aprovacao_em'))
    ultimos = list(decididos.values_list('pk', flat=True)[:20])
    return Response({'pendentes': preparar(apr.pendentes().order_by('setor__name', 'nome')),
                     'decididos': preparar(ModeloEscala.objects.filter(pk__in=ultimos).order_by('-aprovacao_em'))})


# ── Pedidos ao DP ────────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def pedidos(request):
    """GET: os pedidos (views.escala_pedidos). POST {pedido, acao: feito|reabrir, observacao?}: a própria view."""
    from tangerino import views as web
    from tangerino.models import PedidoEscalaDP
    escala_svc = _svc()
    if request.method == 'POST':
        corpo = dados_do_corpo(request)
        _r, avisos = chamar_view(request, web.escala_pedidos, post={
            'pedido': corpo.get('pedido') or '', 'acao': corpo.get('acao') or '',
            'observacao': corpo.get('observacao') or ''})
        return _resposta_da_view(avisos)
    ver = escala_svc.lojas_permitidas(request.user, 'pedidos', 'ver')
    if not ver:
        raise PermissionDenied('Só o Departamento Pessoal (o setor que edita o ponto na Sólides) vê estes pedidos.')
    tratar = escala_svc.lojas_permitidas(request.user, 'pedidos', 'editar')
    status = request.query_params.get('status') or PedidoEscalaDP.PENDENTE
    base = PedidoEscalaDP.objects.all()
    if ver != escala_svc.TODAS:
        base = base.filter(colaborador__sector_id__in=ver)
    contagem = dict(base.order_by().values_list('status').annotate(n=Count('id')))
    qs = base.select_related('colaborador', 'colaborador__sector', 'solicitante', 'atendido_por')
    if status in dict(PedidoEscalaDP.STATUS):
        qs = qs.filter(status=status)

    def nome(u):
        return (u.get_full_name() or u.username) if u else None

    return Response({
        'status': status,
        'status_opcoes': [{'valor': k, 'rotulo': r, 'n': contagem.get(k, 0)} for k, r in PedidoEscalaDP.STATUS],
        'pode_tratar': bool(tratar),
        'pedidos': [{
            'id': p.pk, 'colaborador': dados.pessoa(request, p.colaborador), 'semana_inicio': p.semana_inicio.isoformat(),
            'grupo': p.modelo_nome or None, 'diferencas': p.diferencas or [], 'status': p.status,
            'status_nome': p.get_status_display(), 'solicitante': nome(p.solicitante),
            'atendido_por': nome(p.atendido_por), 'atendido_em': dados.iso(p.atendido_em),
            'observacao': p.observacao or None, 'atualizado_em': dados.iso(p.atualizado_em),
            'pode_tratar': bool(tratar) and _pode_na_loja(tratar, p.colaborador.sector_id),
        } for p in qs.order_by('-atualizado_em')[:300]],
    })


# ── Irregularidades (painel do DP) e sinalizações ────────────────────────────

@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def irregularidades(request):
    """GET: os alertas de cada loja na semana (views.escala_irregularidades). POST {inicio, setor, texto}: sinaliza
    a loja (a própria view; quem pode é pedidos.editar na loja)."""
    from tangerino import alertas_escala as al
    from tangerino import modelos_escala
    from tangerino import views as web
    from tangerino.models import Escala, SinalizacaoEscala
    from users.models import Sector
    escala_svc = _svc()
    _exigir(request.user, 'pedidos', 'ver')
    if request.method == 'POST':
        corpo = dados_do_corpo(request)
        _r, avisos = chamar_view(request, web.escala_irregularidades, post={
            'inicio': corpo.get('inicio') or '', 'setor': corpo.get('setor') or '', 'texto': corpo.get('texto') or ''})
        return _resposta_da_view(avisos)
    semana = _semana(request)
    dias = [semana + timedelta(days=i) for i in range(7)]
    lojas_ver = escala_svc.lojas_permitidas(request.user, 'pedidos', 'ver')
    pessoas = list(escala_svc.pessoas_das_lojas(lojas_ver))
    mapa = web._mapa_escala_dias([c.id for c in pessoas], semana)
    modelos = modelos_escala.modelos_das_pessoas([c.id for c in pessoas])
    avulsas = Escala.objects.filter(semana_inicio=semana, colaborador__isnull=True).select_related('setor')
    if lojas_ver != escala_svc.TODAS:
        avulsas = avulsas.filter(setor_id__in=lojas_ver)
    grade = web._montar_grade(pessoas, dias, mapa, list(avulsas.prefetch_related('dias')), modelos)
    alertas = web._alertas_da_grade(grade, dias, semana, modelos)
    sinal = {}
    for s in SinalizacaoEscala.objects.filter(semana_inicio=semana).select_related(
            'criado_por', 'corrigida_por').order_by('criado_em'):
        sinal.setdefault(s.setor_id, []).append(s)
    nomes = {x.pk: x for x in Sector.objects.filter(pk__in={l['loja_id'] for l in grade if l['loja_id']})}
    por_loja = {}
    com_escala = {l['loja_id'] for l in grade if l['minutos']} | set(sinal)
    for l in grade:
        if l['loja_id'] in nomes and l['loja_id'] in com_escala:
            por_loja.setdefault(l['loja_id'], {'pessoas': 0, 'alertas': []})['pessoas'] += 1
    for a in alertas:
        if a['loja_id'] in por_loja:
            por_loja[a['loja_id']]['alertas'].append(a)

    def nome(u):
        return (u.get_full_name() or u.username) if u else None

    lojas = []
    for sid, info in por_loja.items():
        r = al.resumo(info['alertas'])
        lojas.append({
            'id': sid, 'nome': nomes[sid].name, 'pessoas': info['pessoas'], 'total': r['total'], 'resumo': r,
            'alertas': [{'tipo': a['tipo'], 'nivel': a['nivel'], 'texto': a['texto'],
                         'data': a['data'].isoformat() if a['data'] else None} for a in info['alertas']],
            'sinalizacoes': [{'id': s.pk, 'texto': s.texto, 'por': nome(s.criado_por), 'em': dados.iso(s.criado_em),
                              'corrigida_em': dados.iso(s.corrigida_em), 'corrigida_por': nome(s.corrigida_por)}
                             for s in sinal.get(sid, [])],
            'aberta': any(s.corrigida_em is None for s in sinal.get(sid, [])),
            'pode_sinalizar': escala_svc.pode(request.user, 'pedidos', 'editar', sid),
            'sugestao': '\n'.join('• ' + a['texto'] for a in info['alertas'][:12]),
        })
    lojas.sort(key=lambda x: (-x['total'], x['nome']))
    return Response({
        'semana_inicio': semana.isoformat(), 'semana_fim': (semana + timedelta(days=6)).isoformat(),
        'anterior': (semana - timedelta(days=7)).isoformat(), 'proxima': (semana + timedelta(days=7)).isoformat(),
        'resumo': al.resumo(alertas), 'tipos': al.TIPOS, 'lojas': lojas,
        'lojas_com_alerta': sum(1 for x in lojas if x['total']),
    })


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def sinalizacao_corrigida(request, pk):
    """A loja avisa que corrigiu o que o DP apontou (views.escala_sinalizacao_corrigida)."""
    from tangerino import views as web
    _r, avisos = chamar_view(request, web.escala_sinalizacao_corrigida, pk, post={'voltar': '/ponto/escala/'})
    return _resposta_da_view(avisos)


# ── Horário das lojas ────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def lojas(request):
    """views.escala_lojas: o horário de cada loja que a pessoa vê (só as "Loja…" quando houver)."""
    from tangerino.models import HorarioLoja
    from tangerino.views import _lojas_qs
    escala_svc = _svc()
    _exigir(request.user, 'grupos', 'ver')
    ver = escala_svc.lojas_permitidas(request.user, 'grupos', 'ver')
    editar = escala_svc.lojas_permitidas(request.user, 'grupos', 'editar')
    qs = _lojas_qs(ver)  # sem as lojas que saíram da escala
    setores = [x for x in qs if x.name.lower().startswith('loja')] or list(qs)
    horarios = {h.setor_id: h for h in HorarioLoja.objects.filter(setor_id__in=[x.pk for x in setores])
                .prefetch_related('dias')}
    saida = []
    for x in setores:
        h = horarios.get(x.pk)
        por_dia = {d.dia_semana: d for d in h.dias.all()} if h else {}
        saida.append({
            'id': x.pk, 'nome': x.name, 'tipo': h.tipo if h else None, 'tipo_nome': h.get_tipo_display() if h else None,
            'dias': [{'i': i, 'nome': DIAS_SEMANA[i],
                      'fechada': por_dia[i].fechada if i in por_dia else bool(h),
                      'abre': _hm(por_dia[i].abre) if i in por_dia else None,
                      'fecha': _hm(por_dia[i].fecha) if i in por_dia else None} for i in range(7)],
            'configurada': h is not None, 'pode_editar': _pode_na_loja(editar, x.pk),
        })
    return Response({'lojas': saida, 'configuradas': sum(1 for c in saida if c['configurada']),
                     'tipos': [{'valor': v, 'rotulo': r} for v, r in HorarioLoja.TIPOS]})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def loja_salvar(request, setor_id):
    """views.escala_loja_form (POST). Corpo: {tipo: RUA|SHOPPING, dias: [{i, fechada, abre, fecha}]}."""
    from tangerino import views as web
    corpo = request.data
    post = {'tipo': corpo.get('tipo') or ''}
    for d in corpo.get('dias') or []:
        i = d.get('i')
        if not isinstance(i, int) or not 0 <= i <= 6:
            continue
        if d.get('fechada'):
            post[f'd{i}_fechada'] = 'on'
        post[f'd{i}_abre'] = d.get('abre') or ''
        post[f'd{i}_fecha'] = d.get('fecha') or ''
    _r, avisos = chamar_view(request, web.escala_loja_form, setor_id, post=post)
    return _resposta_da_view(avisos, 'Horário salvo.')


# ── Acessos (só o SUPERADMIN) ────────────────────────────────────────────────

def _so_superadmin(user):
    from tangerino import modelos_escala
    if not modelos_escala.e_superadmin(user):
        raise PermissionDenied('Só o SUPERADMIN define os acessos da escala.')


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def acessos(request):
    """GET: o que /ponto/escala/acessos/ mostra. POST: a própria view (acao=salvar|remover|padrao)."""
    from quadro_hc.models import Carteira
    from tangerino import modelos_escala
    from tangerino import views as web
    from tangerino.models import AcessoEscala, EscalaConfig
    from users.models import Sector
    escala_svc = _svc()
    _so_superadmin(request.user)
    if request.method == 'POST':
        corpo = request.data
        post = {'acao': corpo.get('acao') or '', 'user': str(corpo.get('user') or ''),
                'permissoes': [str(x) for x in (corpo.get('permissoes') or [])],
                'alcance': corpo.get('alcance') or '', 'lojas': [str(x) for x in (corpo.get('lojas') or [])],
                'observacao': corpo.get('observacao') or '', 'horas_padrao': str(corpo.get('horas_padrao') or '')}
        _r, avisos = chamar_view(request, web.escala_acessos, post=post)
        return _resposta_da_view(avisos)

    def nome(u):
        return (u.get_full_name() or u.username) if u else None

    nomes_area, nomes_acao = dict(AcessoEscala.AREAS), dict(AcessoEscala.ACOES)
    liberacoes = []
    for a in (AcessoEscala.objects.select_related('user', 'user__sector', 'concedido_por')
              .prefetch_related('lojas').order_by('user__first_name', 'user__last_name')):
        liberacoes.append({
            'user': dados.pessoa(request, a.user), 'ativo': a.ativo, 'permissoes': a.permissoes or [],
            'rotulos': [f"{nomes_area.get(x.split('.')[0], x)}: {nomes_acao.get(x.split('.')[-1], '')}"
                        for x in a.permissoes or []],
            'alcance': a.alcance, 'lojas': [{'id': s.pk, 'nome': s.name} for s in a.lojas.all()],
            'observacao': a.observacao or None, 'concedido_por': nome(a.concedido_por),
            'atualizado_em': dados.iso(a.atualizado_em)})
    gerentes = (User.objects.filter(is_active=True, communication_groups__name__iexact=escala_svc.GERENTES_GROUP)
                .select_related('sector').prefetch_related('sectors').distinct().order_by('first_name', 'last_name'))
    setor_dp = modelos_escala.setor_dp()
    return Response({
        'areas': [{'valor': v, 'rotulo': r} for v, r in AcessoEscala.AREAS],
        'acoes': [{'valor': v, 'rotulo': r} for v, r in AcessoEscala.ACOES],
        'liberacoes': liberacoes,
        'automaticos': {
            'gerentes': [{'nome': nome(g), 'lojas': ', '.join(sorted({s.name for s in g.sectors.all()}
                                                                  | ({g.sector.name} if g.sector else set())))}
                         for g in gerentes],
            'coordenadores': [{'carteira': c.nome, 'nome': nome(c.coordenador),
                               'lojas': ', '.join(s.name for s in c.lojas.all())}
                              for c in Carteira.objects.select_related('coordenador').prefetch_related('lojas')
                              .order_by('nome')],
            'gestores_globais': [nome(u) for u in EscalaConfig.get().gestores.order_by('first_name')],
            'setor_dp': setor_dp.name if setor_dp else None,
            'pessoas_dp': [nome(u) for u in modelos_escala.pessoas_do_dp()],
            'superadmins': [nome(u) for u in User.objects.filter(is_active=True, hierarchy='SUPERADMIN')
                            .order_by('first_name')],
        },
        'horas_padrao': EscalaConfig.get().horas_padrao,
        'lojas': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.order_by('name')],
        'pessoas': [{'id': u.pk, 'nome': u.get_full_name() or u.email, 'detalhe': u.sector.name if u.sector_id else None}
                    for u in User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name')],
    })


urlpatterns = [
    path('escala/grupos/', grupos, name='ponto_escala_grupos'),
    path('escala/grupos/montar/', grupos_montar, name='ponto_escala_grupos_montar'),
    path('escala/grupos/aprovacao/', aprovacao, name='ponto_escala_aprovacao'),
    path('escala/lojas/<int:setor_id>/fechada/', loja_fechada, name='ponto_escala_loja_fechada'),
    path('escala/grupos/<int:pk>/copiar/', grupo_copiar, name='ponto_escala_grupo_copiar'),
    path('escala/grupos/<int:pk>/excluir/', grupo_excluir, name='ponto_escala_grupo_excluir'),
    path('escala/pedidos/', pedidos, name='ponto_escala_pedidos'),
    path('escala/irregularidades/', irregularidades, name='ponto_escala_irregularidades'),
    path('escala/sinalizacoes/<int:pk>/corrigida/', sinalizacao_corrigida, name='ponto_escala_sinalizacao_corrigida'),
    path('escala/lojas/', lojas, name='ponto_escala_lojas'),
    path('escala/lojas/<int:setor_id>/', loja_salvar, name='ponto_escala_loja_salvar'),
    path('escala/acessos/', acessos, name='ponto_escala_acessos'),
]
