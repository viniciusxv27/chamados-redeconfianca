"""Gestão do ponto no app: equipe do dia, folha do mês, relatório, faltas, assiduidade, férias da
equipe e a escala da loja.

Cada endpoint repete a trava da view web (citada) e usa o mesmo serviço do ``tangerino``:

- equipe → ``views.ponto_equipe`` (tangerino/views.py:390): ``modulo_liberado`` + ``e_gestor`` ou o gerente da loja
  (tangerino/acesso_loja.py), que em equipe, relatório, faltas e assiduidade só vê a loja dele;
- folha do mês → ``views.folhas_sincronizadas`` (tangerino/views.py:983): ``modulo_liberado``;
  o gestor escolhe a pessoa;
- relatório (+ Excel) → ``views.relatorio``/``relatorio_excel`` (tangerino/views.py:1080):
  ``modulo_liberado`` + ``recorte_do_relatorio``;
- faltas → ``views.faltas_semana`` (tangerino/views.py:1640): a prévia é a mesma
  (``alerta_faltas.previa``); configurar e mandar agora passam pela própria view (só SUPERADMIN,
  ``pode_configurar_analise``);
- assiduidade → ``views.assiduidade`` (tangerino/views.py:1734) / ``assiduidade.visao``;
- férias da equipe → ``views.ferias_equipe`` (tangerino/views.py:906): ``ferias_liberadas`` + ``e_gestor``;
- escala da loja → ``views.escala`` (grade, tangerino/views.py:689), ``escala_salvar`` (:756) e
  ``escala_replicar`` (:826), chamadas como a web chama (``escala.pode_gerenciar``).
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode

from django.contrib.auth import get_user_model
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from .ponto_comum import PERM, chamar_view, dados_do_corpo, erro

User = get_user_model()
DIAS_PT = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']
LINHAS_NO_APP = 300


def _config():
    from tangerino.models import ConfiguracaoTangerino
    return ConfiguracaoTangerino.get()


def _exigir_ponto(user):
    if not _config().libera_ponto(user):                 # modulo_liberado (tangerino/views.py:58)
        raise PermissionDenied('O Ponto não está liberado para você.')


def _exigir_gestor(user):
    from tangerino.views import e_gestor
    _exigir_ponto(user)
    if not e_gestor(user):
        raise PermissionDenied('Apenas administradores veem o ponto de toda a equipe.')


def _exigir_relatorio(user):
    """Devolve a loja a que a pessoa está presa (gerente) ou ``None`` (vê a rede)."""
    from tangerino.views import recorte_do_relatorio
    _exigir_ponto(user)
    abre, loja = recorte_do_relatorio(user)
    if not abre:
        raise PermissionDenied('Apenas quem administra o ponto ou a folha de ponto e o gerente da loja abrem o relatório.')
    return loja


def _exigir_equipe(user):
    """views.ponto_equipe: quem administra vê todos (``None``); o gerente, a loja dele (id)."""
    from tangerino.acesso_loja import loja_do_gerente
    from tangerino.views import e_gestor
    _exigir_ponto(user)
    if e_gestor(user):
        return None
    loja = loja_do_gerente(user)
    if not loja:
        raise PermissionDenied('Apenas administradores veem o ponto de toda a equipe.')
    return loja


def _hhmm(dt):
    if not dt:
        return None
    return (timezone.localtime(dt) if timezone.is_aware(dt) else dt).strftime('%H:%M')


def _hhmm_t(t):
    return t.strftime('%H:%M') if t else None


def _num(valor):
    if isinstance(valor, Decimal):
        return float(valor)
    return valor


def _evento(e):
    return {'tipo': e['tipo'], 'hora': _hhmm(e['quando']), 'iso': dados.iso(e['quando']), 'editado': bool(e.get('editado'))}


def _e_superadmin_escala(user):
    from tangerino import modelos_escala
    return modelos_escala.e_superadmin(user)


def _tem_grupo(user):
    from tangerino.models import ModeloEscalaPessoa
    return ModeloEscalaPessoa.objects.filter(colaborador=user, modelo__inativo=False).exists()


def _papeis(user):
    """Quais telas de gestão a pessoa abre (o app mostra só esses atalhos)."""
    from tangerino import ajustes as ajustes_svc
    from tangerino import aprovacao_escala
    from tangerino import escala as escala_svc
    from tangerino.acesso_loja import loja_do_gerente
    from tangerino.views import e_gestor, pode_configurar_analise, recorte_do_relatorio
    config = _config()
    ponto = config.libera_ponto(user)
    gestor = e_gestor(user)
    relatorio_ok = ponto and recorte_do_relatorio(user)[0]
    diretoria = aprovacao_escala.e_diretoria(user)
    return {
        'equipe': ponto and (gestor or bool(loja_do_gerente(user))),
        'folha_mes': ponto,
        'escolhe_pessoa': ponto and gestor,
        'relatorio': relatorio_ok,
        'faltas': relatorio_ok,
        'configura_faltas': relatorio_ok and pode_configurar_analise(user),
        'assiduidade': relatorio_ok,
        'ferias_equipe': config.libera_ferias(user) and gestor,
        # Escala (regra única, 09/12/2026): ver a grade da semana; editar; e as partes da escala.
        'escala_equipe': escala_svc.pode_ver_semana(user),
        'escala_edita': escala_svc.pode_gerenciar(user),
        # Consultor com grupo vê só o grupo dele; a Diretoria (que aprova) também abre (14/12/2026).
        'escala_grupos': escala_svc.pode(user, 'grupos', 'ver') or diretoria or _tem_grupo(user),
        'escala_aprovacao': diretoria,
        'escala_para_aprovar': aprovacao_escala.pendentes().count() if diretoria else 0,
        'escala_pedidos': escala_svc.pode(user, 'pedidos', 'ver'),
        'escala_irregularidades': escala_svc.pode(user, 'pedidos', 'ver'),
        'escala_lojas': escala_svc.pode(user, 'grupos', 'ver'),
        'escala_acessos': _e_superadmin_escala(user),
        'ajustes_responsavel': ajustes_svc.e_responsavel(user, config),
        # Administração (liga/desliga, vínculos, sincronização, análise no WhatsApp): só no portal.
        'administracao': ponto and gestor,
    }


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def papeis(request):
    return Response(_papeis(request.user))


# ── Ponto da equipe (dia) ────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def equipe(request):
    """O painel do dia de todo mundo, com filtro de setor (o mesmo de views.ponto_equipe)."""
    from tangerino import ponto as ponto_svc
    from tangerino.client import TangerinoError, interativo, listar_funcionarios
    from tangerino.views import SEM_SETOR, _aplicar_filtro_setor, _setores_por_employee
    loja = _exigir_equipe(request.user)
    hoje = timezone.localdate()
    try:
        dia = date.fromisoformat(request.query_params.get('dia')) if request.query_params.get('dia') else hoje
    except ValueError:
        dia = hoje
    escolhido = str(loja) if loja else (request.query_params.get('setor') or '')
    saida = {'dia': dia.isoformat(), 'hoje': hoje.isoformat(), 'erro': None, 'setor': escolhido,
             'linhas': [], 'sem_marcacao': [], 'setores': [], 'totais': {}}
    try:
        with interativo():
            painel = ponto_svc.painel_da_empresa(dia=dia)
            funcionarios = {f['id']: f for f in listar_funcionarios()}
        vinculados = {u.tangerino_employee_id: u for u in
                      User.objects.exclude(tangerino_employee_id__isnull=True).select_related('sector')}
        linhas = [{'employee_id': eid,
                   'nome': (funcionarios.get(eid) or {}).get('name') or (vinculados[eid].full_name if eid in vinculados else f'ID {eid}'),
                   'status': status} for eid, status in painel.items()]
        sem = [{'employee_id': f['id'], 'nome': f.get('name') or '', 'status': None}
               for f in funcionarios.values() if f['id'] not in painel]
        mapa = _setores_por_employee()
        linhas, opcoes = _aplicar_filtro_setor(linhas, escolhido, mapa)
        sem, opcoes_sem = _aplicar_filtro_setor(sem, escolhido, mapa)
        vistos = {o['valor']: o for o in opcoes}
        vistos.update({o['valor']: o for o in opcoes_sem})
        saida['setores'] = sorted((o for o in vistos.values() if not loja or o['valor'] == escolhido),
                                  key=lambda o: ('zzz' if o['valor'] == SEM_SETOR else o['nome'].upper()))

        def pessoa(l):
            u = vinculados.get(l['employee_id'])
            st = l['status']
            return {'employee_id': l['employee_id'], 'nome': l['nome'], 'usuario_id': u.pk if u else None,
                    'setor': l['setor'].name if l.get('setor') else None,
                    'situacao': st['situacao'] if st else None, 'rotulo': st['rotulo'] if st else None,
                    'trabalhado': st['trabalhado_hhmm'] if st else None, 'dentro': bool(st and st['dentro']),
                    'eventos': [_evento(e) for e in st['eventos']] if st else []}

        saida['linhas'] = [pessoa(l) for l in sorted(linhas, key=lambda l: l['nome'])]
        saida['sem_marcacao'] = [pessoa(l) for l in sorted(sem, key=lambda l: l['nome'])]
        saida['totais'] = {s.lower(): sum(1 for l in linhas if l['status']['situacao'] == s)
                           for s in ('TRABALHANDO', 'EM_INTERVALO', 'ENCERRADO')}
        saida['totais']['sem_marcacao'] = len(sem)
    except TangerinoError as exc:
        saida['erro'] = str(exc)
    return Response(saida)


# ── Folha do mês (ao vivo do Tangerino) ──────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def folha_mes(request):
    """views.folhas_sincronizadas: o mês dia a dia, com previsto × feito; o gestor escolhe a pessoa."""
    from tangerino import ponto as ponto_svc
    from tangerino.client import TangerinoError, integracao_ativa, interativo, listar_marcacoes
    from tangerino.acesso_loja import sem_saldo, ve_banco_de_horas
    from tangerino.views import (_dias_com_marcacoes, _jornada_do_usuario, _previsto_x_feito,
                                 _resumo_da_jornada, e_gestor)
    from .ponto_relogio import _dia
    _exigir_ponto(request.user)
    hoje = timezone.localdate()
    try:
        ano = int(request.query_params.get('ano') or hoje.year)
        mes = int(request.query_params.get('mes') or hoje.month)
        if not 1 <= mes <= 12:
            raise ValueError
    except ValueError:
        ano, mes = hoje.year, hoje.month
    gestor = e_gestor(request.user)
    alvo = request.user
    if gestor and request.query_params.get('usuario'):
        alvo = User.objects.filter(pk=request.query_params['usuario']).first() or request.user
    primeiro = date(ano, mes, 1)
    ultimo = date(ano, mes, calendar.monthrange(ano, mes)[1])
    saida = {'ano': ano, 'mes': mes, 'hoje': hoje.isoformat(), 'alvo': dados.pessoa(request, alvo),
             'proprio': alvo.pk == request.user.pk, 'e_gestor': gestor,
             'integracao_ativa': integracao_ativa(), 'vinculado': bool(alvo.tangerino_employee_id),
             'erro': None, 'dias': [], 'totais': None, 'jornada': None, 'tem_jornada': False,
             'dias_trabalhados': 0, 'dias_em_aberto': 0, 'pessoas': [], 'futuro': primeiro > hoje}
    if gestor:
        saida['pessoas'] = [{'id': u.pk, 'nome': u.get_full_name() or u.email,
                             'detalhe': u.sector.name if u.sector_id else None}
                            for u in (User.objects.exclude(tangerino_employee_id__isnull=True).filter(is_active=True)
                                      .select_related('sector').order_by('first_name', 'last_name'))]
    if saida['vinculado'] and saida['integracao_ativa'] and primeiro <= hoje:
        try:
            with interativo():
                grade = _jornada_do_usuario(alvo)
                pares = listar_marcacoes(primeiro, min(ultimo, hoje), employee_id=alvo.tangerino_employee_id, ttl=300)
                dias = _dias_com_marcacoes(pares, primeiro, min(ultimo, hoje), grade=grade,
                                           employee_id=alvo.tangerino_employee_id)
            dias.reverse()
            ctx = _previsto_x_feito(dias, hoje, rotulo='mes')
            ve_banco = ve_banco_de_horas(request.user)
            if not ve_banco:
                ctx = sem_saldo(ctx)
            jornada = _resumo_da_jornada(alvo)
            saida.update({
                'dias': [_dia(d, ve_banco) for d in dias],
                'tem_jornada': bool(grade),
                'jornada': {'nome': jornada.nome, 'horas_semana': jornada.horas_semana} if jornada else None,
                'totais': {'feito': ctx['feito_mes'], 'previsto': ctx['previsto_mes'], 'diferenca': ctx['diferenca_mes'],
                           'diferenca_segundos': ctx['diferenca_mes_segundos'],
                           'total': ponto_svc.formata_hhmm(sum(d['segundos'] for d in dias))},
                'dias_trabalhados': sum(1 for d in dias if d['segundos'] > 0),
                'dias_em_aberto': sum(1 for d in dias if d['aberto']),
                'atualizado_em': dados.iso(timezone.localtime()),
            })
        except TangerinoError as exc:
            saida['erro'] = str(exc)
    return Response(saida)


# ── Relatório de ponto ───────────────────────────────────────────────────────

def _linha_relatorio(l):
    return {'usuario_id': l['usuario'].pk, 'nome': l['nome'], 'loja': l['loja'], 'data': l['data'].isoformat(),
            'semana': DIAS_PT[l['data'].weekday()], 'batidas': list(l['batidas']), 'extras': list(l.get('extras') or []),
            'previsto': l['previsto'], 'trabalhado': l['trabalhado'], 'intervalo': l['intervalo'],
            'horas_extras': l['horas_extras'], 'pendencias': list(l['pendencias']), 'tem_pendencia': l['tem_pendencia']}


def _consulta_do_relatorio(params):
    chaves = ('de', 'ate', 'setor', 'usuario', 'pendencias')
    return urlencode({k: params.get(k) for k in chaves if params.get(k)})


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def relatorio(request):
    """views.relatorio: as linhas do período (as primeiras no app, todas no Excel), o resumo e os filtros."""
    from tangerino import pendencias as pendencias_svc
    from tangerino import relatorio as relatorio_svc
    from tangerino.acesso_loja import prender_filtros
    loja = _exigir_relatorio(request.user)
    filtros = prender_filtros(relatorio_svc.ler_filtros(request.query_params), loja)
    aviso = {}
    linhas = relatorio_svc.linhas(filtros, aviso=aviso)
    todas = pendencias_svc.pessoas_do_ponto(setor_id=loja)
    setores = sorted({(p.sector_id, p.sector.name) for p in todas if p.sector_id}, key=lambda s: s[1].upper())
    pessoas = pendencias_svc.pessoas_do_ponto(setor_id=filtros['setor'])
    consulta = _consulta_do_relatorio({**request.query_params.dict(), 'de': filtros['de'].isoformat(),
                                       'ate': filtros['ate'].isoformat()})
    return Response({
        'filtros': {'de': filtros['de'].isoformat(), 'ate': filtros['ate'].isoformat(), 'encurtado': filtros['encurtado'],
                    'setor': filtros['setor'], 'usuario': filtros['usuario'], 'pendencias': filtros['pendencias']},
        'resumo': pendencias_svc.resumo(linhas),
        'linhas': [_linha_relatorio(l) for l in linhas[:LINHAS_NO_APP]],
        'total_linhas': len(linhas),
        'limitado': len(linhas) > LINHAS_NO_APP,
        'aviso': {'erro': aviso.get('erro') or None, 'buscou': aviso.get('buscou') or 0},
        'setores': [{'id': i, 'nome': n} for i, n in setores],
        'pessoas': [{'id': p.pk, 'nome': p.get_full_name() or p.email, 'detalhe': p.sector.name if p.sector_id else None}
                    for p in pessoas],
        'maximo_de_dias': relatorio_svc.MAXIMO_DE_DIAS,
        'excel': link(request, 'ponto_relatorio_xlsx', consulta),
    })


@registrar('ponto_relatorio_xlsx')
def _relatorio_xlsx(user, obj_id):
    """O mesmo Excel de views.relatorio_excel (tangerino/views.py:1117), conferindo a trava de novo."""
    import io

    from tangerino import relatorio as relatorio_svc
    from tangerino.views import _rotulos_do_filtro
    from tangerino.acesso_loja import prender_filtros
    loja = _exigir_relatorio(user)
    filtros = prender_filtros(relatorio_svc.ler_filtros(dict(parse_qsl(obj_id or ''))), loja)
    conteudo = relatorio_svc.planilha(relatorio_svc.linhas(filtros), filtros, _rotulos_do_filtro(filtros))
    return (io.BytesIO(conteudo), relatorio_svc.nome_do_arquivo(filtros),
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ── Faltas da semana ─────────────────────────────────────────────────────────

def _semanas():
    from tangerino import alerta_faltas
    segunda = alerta_faltas.semana_fechada(timezone.localdate())[0]
    return [{'inicio': (segunda - timedelta(weeks=i)).isoformat(),
             'fim': (segunda - timedelta(weeks=i) + timedelta(days=6)).isoformat()} for i in range(8)]


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def faltas(request):
    """GET: prévia da semana (lojas, quem falta, a quem vai). POST: configurar/mandar pela view da web."""
    from core.evolution import normalizar_numero
    from tangerino import alerta_faltas
    from tangerino import views as web
    from tangerino.analise import faltando_no_canal
    from tangerino.models import AlertaFaltasConfig, EnvioAlertaFaltas
    loja = _exigir_relatorio(request.user)
    pode_configurar = web.pode_configurar_analise(request.user)

    if request.method == 'POST':
        if not pode_configurar:
            raise PermissionDenied('Só o SUPERADMIN configura e dispara o alerta de faltas.')
        corpo = dados_do_corpo(request)
        secao = corpo.get('secao')
        if secao not in ('config', 'enviar'):
            return erro('Escolha o que fazer.')
        post = {'secao': secao}
        if secao == 'config':
            for campo in ('ativo', 'gerentes', 'grupo_da_loja'):
                if str(corpo.get(campo)).lower() in ('1', 'true', 'on', 'sim'):
                    post[campo] = 'on'
            for campo in ('dia_semana', 'hora_envio', 'orientacao'):
                if corpo.get(campo) is not None:
                    post[campo] = corpo.get(campo)
            dp = corpo.get('dp') or []
            post['dp'] = [str(i) for i in (dp if isinstance(dp, (list, tuple)) else [dp])]
        else:
            post['semana'] = corpo.get('semana') or ''
            if corpo.get('para') == 'eu':
                post['para'] = 'eu'
            if str(corpo.get('reenviar')).lower() in ('1', 'true', 'on', 'sim'):
                post['reenviar'] = 'on'
        _resposta, avisos = chamar_view(request, web.faltas_semana, post=post)
        erros = [t for n, t in avisos if n == 'error']
        if erros:
            return erro(erros[0])
        return Response({'ok': True, 'mensagem': ' '.join(t for _n, t in avisos) or 'Feito.',
                         'nivel': avisos[0][0] if avisos else 'success'})

    config = AlertaFaltasConfig.get()
    inicio, fim = web._semana_pedida(request.query_params.get('semana'))
    previa = alerta_faltas.previa(inicio, fim, config=config, setor_id=loja)
    saida = {
        'inicio': inicio.isoformat(), 'fim': fim.isoformat(), 'semanas': _semanas(),
        'faltas': previa['faltas'], 'pessoas': previa['pessoas'],
        'aviso': {'erro': (previa.get('aviso') or {}).get('erro') or None},
        'lojas': [{'setor_id': l['setor_id'], 'nome': l['nome'], 'e_loja': l['e_loja'], 'faltas': l['faltas'],
                   'destino': l['destino'], 'texto': l['texto'] or None,
                   'gerentes': [{'nome': g['nome'], 'tem_telefone': bool(g['numero'])} for g in l['gerentes']],
                   'pessoas': [{'id': p['user'].pk, 'nome': p['nome'], 'dias': [d.isoformat() for d in p['dias']]}
                               for p in l['pessoas']]} for l in previa['lojas']],
        'texto_dp': '' if loja else previa['texto_dp'],          # o geral fala de todas as lojas
        'pode_configurar': pode_configurar,
        'config': {'ativo': config.ativo, 'dia_semana': config.dia_semana, 'dia_nome': config.get_dia_semana_display(),
                   'hora_envio': _hhmm_t(config.hora_envio), 'gerentes': config.gerentes,
                   'grupo_da_loja': config.grupo_da_loja, 'orientacao': config.orientacao or '',
                   'dp': [] if loja else list(config.dp.values_list('id', flat=True))},
        'dias': [{'valor': v, 'rotulo': r} for v, r in AlertaFaltasConfig.DIAS],
        'dp_com_telefone': [] if loja else [u.get_full_name() or u.email for u, _n in alerta_faltas.destinatarios_dp(config)],
        'sem_canal': bool(faltando_no_canal()),
        'envios': [],
        'pessoas_dp': [],
    }
    if pode_configurar:
        saida['envios'] = [{'quando': dados.iso(e.criado_em), 'destino': e.get_destino_display(),
                            'para': (e.user.get_full_name() if e.user_id else (e.loja.name if e.loja_id else '')) or None,
                            'periodo': f'{e.periodo_inicio:%d/%m} a {e.periodo_fim:%d/%m}', 'faltas': e.faltas,
                            'enviado': e.enviado, 'manual': e.manual, 'detalhe': e.detalhe or None}
                           for e in EnvioAlertaFaltas.objects.select_related('user', 'loja')[:30]]
        saida['pessoas_dp'] = [{'id': u.pk, 'nome': u.get_full_name() or u.email,
                                'detalhe': 'com WhatsApp' if normalizar_numero(getattr(u, 'phone', '') or '') else 'sem telefone'}
                               for u in User.objects.filter(is_active=True).order_by('first_name', 'last_name')]
    return Response(saida)


# ── Assiduidade ──────────────────────────────────────────────────────────────

def _metricas(m):
    if not m:
        return None
    return {k: _num(m.get(k)) for k in ('absenteismo', 'marcacao_correta', 'faixa', 'faixa_classe', 'faltas',
                                        'esquecimentos', 'ajustes', 'dias_previstos', 'trabalhados', 'corretos')}


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def assiduidade(request):
    from tangerino import assiduidade as svc
    preso = _exigir_relatorio(request.user)
    meses = request.query_params.get('meses', '3')
    setor = str(preso) if preso else request.query_params.get('setor', '')
    v = svc.visao(meses=int(meses) if meses.isdigit() else 3, setor_id=int(setor) if setor.isdigit() else None,
                  so_loja=bool(preso))

    def loja(l):
        return {'id': l['id'], 'nome': l['nome'], 'pessoas': l['pessoas'], 'meses': [_metricas(m) for m in l['meses']],
                'evolucao_correta': _num(l['evolucao_correta']), 'evolucao_absenteismo': _num(l['evolucao_absenteismo'])}

    return Response({
        'rotulos': v['rotulos'], 'ref': v['ref'], 'ref_rotulo': v['ref_rotulo'],
        'rede': [dict(_metricas(m), rotulo=m['rotulo']) for m in v['rede']],
        'lojas': [loja(l) for l in v['lojas']],
        'pessoas': [{'id': p['user'].pk, 'nome': p['nome'], 'loja': p['loja'], 'ref': _metricas(p['ref']),
                     'meses': [_metricas(m) for m in p['meses']], 'evolucao_correta': _num(p['evolucao_correta'])}
                    for p in v['pessoas']],
        'destaques': [{'id': p['user'].pk, 'nome': p['nome'], 'loja': p['loja']} for p in v['destaques']],
        'evolucao': [loja(l) for l in v['evolucao']],
        'piora': [loja(l) for l in v['piora']],
        'setores': [{'id': i, 'nome': n} for i, n in v['setores']],
        'meses': int(meses) if meses.isdigit() else 3, 'setor': int(setor) if setor.isdigit() else None,
        'gerado_em': dados.iso(v['gerado_em']),
        'faixas': [{'rotulo': 'Excelente', 'limite': '0%'}, {'rotulo': 'Boa', 'limite': 'até 2%'},
                   {'rotulo': 'Regular', 'limite': 'até 5%'}, {'rotulo': 'Atenção', 'limite': 'acima de 5%'}],
    })


# ── Férias da equipe ─────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def ferias_equipe(request):
    """views.ferias_equipe: panorama da empresa (ferias.panorama_da_empresa) com filtro de setor."""
    from tangerino import ferias as ferias_svc
    from tangerino.client import TangerinoError
    from tangerino.views import _aplicar_filtro_setor, e_gestor
    from .ponto_relogio import _lancamento
    if not _config().libera_ferias(request.user):
        raise PermissionDenied('As Férias não estão liberadas para você.')
    if not e_gestor(request.user):
        raise PermissionDenied('Apenas administradores veem as férias de toda a equipe.')
    escolhido = request.query_params.get('setor') or ''
    saida = {'erro': None, 'setor': escolhido, 'setores': [], 'linhas': [], 'total_pessoas': 0,
             'em_gozo': 0, 'vencidas': 0, 'vencendo': 0, 'programadas': 0, 'fonte': 'tangerino'}
    try:
        panorama = ferias_svc.panorama_da_empresa()   # planilha do DP quando importada (18/12/2026)
        saida['fonte'] = panorama.get('fonte') or 'tangerino'
        linhas, opcoes = _aplicar_filtro_setor(panorama['linhas'], escolhido)
    except TangerinoError as exc:
        saida['erro'] = str(exc)
        return Response(saida)

    def linha(l):
        s = l['situacao']
        return {'employee_id': l['employee_id'], 'nome': l['nome'], 'setor': l['setor'].name if l.get('setor') else None,
                'admissao': dados.iso(l['admissao']), 'saldo_total': s['saldo_total'], 'dias_vencidos': s['dias_vencidos'],
                'em_gozo': _lancamento(s['em_gozo']), 'proxima': _lancamento(s['proxima']),
                'volta_em': dados.iso(s['volta_em']),
                'vencendo': [{'fim': p['concessivo_fim'].isoformat(), 'saldo': p['saldo'], 'dias': p['dias_para_vencer']}
                             for p in s['vencendo']]}

    saida.update({'setores': opcoes, 'linhas': [linha(l) for l in linhas], 'total_pessoas': len(linhas),
                  'em_gozo': sum(1 for l in linhas if l['situacao']['em_gozo']),
                  'vencidas': sum(1 for l in linhas if l['situacao']['vencidos']),
                  'vencendo': sum(1 for l in linhas if l['situacao']['vencendo']),
                  'programadas': sum(1 for l in linhas if l['situacao']['programadas'])})
    return Response(saida)


# ── Escala da loja (quem monta) ──────────────────────────────────────────────

def _exigir_escala(user):
    from tangerino import escala as escala_svc
    if not escala_svc.pode_gerenciar(user):
        raise PermissionDenied('Você não tem acesso para editar escalas.')


def _exigir_ver_escala(user):
    from tangerino import escala as escala_svc
    if not escala_svc.pode_ver_semana(user):
        raise PermissionDenied('Você não tem acesso à escala da equipe.')


def _celula(c, dias_alerta=()):
    return {'data': c['data'].isoformat(), 'tipo': c['tipo'] or None,
            'entrada': _hhmm_t(c['entrada']), 'saida_almoco': _hhmm_t(c['saida_almoco']),
            'volta_almoco': _hhmm_t(c['volta_almoco']), 'saida': _hhmm_t(c['saida']),
            'horas': round(c['horas'], 2), 'alerta': c['data'] in dias_alerta,
            # dia em branco que vale o horário do grupo (14/12/2026)
            'do_grupo': bool(c.get('do_grupo'))}


def _alerta_app(a):
    return {'tipo': a['tipo'], 'nivel': a['nivel'], 'texto': a['texto'], 'chave': a['chave'],
            'data': a['data'].isoformat() if a['data'] else None, 'loja_id': a['loja_id']}


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def escala_equipe(request):
    """A grade da semana (views.escala, 09–10/12/2026): quem só tem "ver" enxerga a grade das lojas liberadas sem
    editar; cada linha diz se a pessoa edita. Vêm junto o grupo (cor, "do grupo"), o papel GG/GO, os alertas
    automáticos (loja descoberta, uma pessoa só, mais de 8h24, 7 dias sem folga, carga), a folga da gerência de
    hoje ("não acionar"), as sinalizações do DP e os pedidos ao DP da semana."""
    from tangerino import alertas_escala as al
    from tangerino import escala as escala_svc
    from tangerino import modelos_escala
    from tangerino.models import PedidoEscalaDP
    from tangerino.views import _alertas_da_grade, _grade_da_semana, _sinalizacoes_abertas
    _exigir_ver_escala(request.user)
    user = request.user
    hoje = timezone.localdate()
    try:
        base = date.fromisoformat(request.query_params['inicio']) if request.query_params.get('inicio') else hoje
    except ValueError:
        base = hoje
    semana = escala_svc.monday_of(base)
    dias = [semana + timedelta(days=i) for i in range(7)]
    setor_id = (request.query_params.get('setor') or '').strip()
    grade, colaboradores, avulsas, modelos = _grade_da_semana(user, semana, setor_id, 'ver')
    alertas = _alertas_da_grade(grade, dias, semana, modelos)
    pode_editar = escala_svc.pode_gerenciar(user)
    if pode_editar:
        ed_colabs = set(escala_svc.colaboradores_geridos(user, setor_id=setor_id or None, acao='editar')
                        .values_list('id', flat=True))
        ed_avulsas = set(escala_svc.avulsas_da_semana(user, semana, setor_id or None, acao='editar')
                         .values_list('id', flat=True))
    else:
        ed_colabs, ed_avulsas = set(), set()
    candidatos = {}
    linhas, sem_cadastro = [], []
    i_hoje = dias.index(hoje) if hoje in dias else None
    gerencia_de_folga = []
    for l in grade:
        editavel = (l['avulsa'].id in ed_avulsas) if l['avulsa'] else (l['colaborador'].id in ed_colabs)
        comum = {
            'horas': round(l['horas'], 2), 'abaixo': l['abaixo'], 'fora': l['fora'],
            'carga': ({k: l['carga'][k] for k in ('horas', 'uf', 'base', 'credito', 'feriados', 'total', 'meta', 'vazios')}
                      if l['carga'] else None), 'horas_meta': round(l['meta_horas'], 2),
            'pct': min(100, round(100 * l['minutos'] / l['meta_minutos'])) if l['meta_minutos'] else 100,
            'editavel': editavel, 'papel': l.get('papel') or None,
            'grupo': l['modelo'].nome if l.get('modelo') is not None else None, 'cor': l.get('cor') or None,
            'do_grupo': bool(l.get('do_modelo')),
            'alertas': [_alerta_app(a) for a in l.get('alertas', [])],
            'celulas': [_celula(c, l.get('dias_alerta', set())) for c in l['celulas']],
        }
        if i_hoje is not None and l.get('papel') and l['celulas'][i_hoje]['tipo'] in ('FOLGA', 'FERIADO'):
            gerencia_de_folga.append({'nome': l['nome'], 'papel': l['papel'], 'setor': l['setor_nome'] or None})
        if l['avulsa']:
            sid = l['avulsa'].setor_id
            if editavel and sid not in candidatos:
                candidatos[sid] = [{'id': u.pk, 'nome': u.get_full_name() or u.username}
                                   for u in escala_svc.usuarios_para_atrelar(user, sid)]
            sem_cadastro.append({'id': l['avulsa'].pk, 'nome': l['nome'], 'setor': l['setor_nome'] or None, **comum,
                                 'atrelar': candidatos.get(sid, []) if editavel else []})
        else:
            linhas.append({'colaborador': dados.pessoa(request, l['colaborador']), **comum})
    sinalizacoes = _sinalizacoes_abertas(user, semana, setor_id)
    n = len(grade)
    abaixo = sum(1 for l in grade if l['fora'])
    return Response({
        'semana_inicio': semana.isoformat(), 'semana_fim': (semana + timedelta(days=6)).isoformat(),
        'anterior': (semana - timedelta(days=7)).isoformat(), 'proxima': (semana + timedelta(days=7)).isoformat(),
        'hoje': hoje.isoformat(),
        'dias': [{'data': d.isoformat(), 'nome': DIAS_PT[i]} for i, d in enumerate(dias)],
        'horas_meta': modelos_escala.minutos_padrao() / 60,
        'setor': setor_id,
        'setores': [{'id': s.pk, 'nome': s.name} for s in escala_svc.setores_para_filtro(user, acao='ver')],
        'e_global': escala_svc.lojas_permitidas(user, 'semana', 'ver') == escala_svc.TODAS,
        'pode_editar': pode_editar,
        'so_ver_algumas': pode_editar and any(not x['editavel'] for x in linhas + sem_cadastro),
        'abaixo_da_meta': abaixo, 'na_meta': n - abaixo, 'pct_na_meta': round(100 * (n - abaixo) / n) if n else 0,
        'vindas_do_grupo': sum(1 for l in grade if l.get('do_modelo')),
        'alertas': [_alerta_app(a) for a in alertas],
        'alertas_resumo': al.resumo(alertas), 'alertas_tipos': al.TIPOS,
        'alertas_tem_horario': bool(al.horarios_das_lojas({l['loja_id'] for l in grade})),
        'gerencia_de_folga': gerencia_de_folga,
        'sinalizacoes': [{'id': x.pk, 'setor': x.setor.name if x.setor_id else None, 'texto': x.texto,
                          'por': (x.criado_por.get_full_name() if x.criado_por_id else None),
                          'em': dados.iso(x.criado_em), 'pode_corrigir': x.pode_corrigir} for x in sinalizacoes],
        'pedidos_dp_semana': PedidoEscalaDP.objects.filter(
            semana_inicio=semana, status=PedidoEscalaDP.PENDENTE,
            colaborador_id__in=[c.id for c in colaboradores]).count(),
        'linhas': linhas,
        'sem_cadastro': sem_cadastro,
    })


def _resposta_da_escala(avisos, padrao):
    """Parte salva e parte recusada pela carga da loja: 200 com ``parcial`` e as duas mensagens."""
    from .ponto_escala import _resposta_da_view
    return _resposta_da_view(avisos, padrao)


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def escala_salvar(request):
    """Grava a semana de UMA pessoa pela view ``escala_salvar`` (mesma trava de quem pode ser escalado).

    Corpo: {inicio, colaborador | avulsa, setor?, dias: [{data, tipo: TRABALHO|FOLGA|FERIADO|'', entrada,
    saida_almoco, volta_almoco, saida}]} — vira os campos ``tipo_<id>_<data>``… do formulário da web.
    """
    from tangerino import views as web
    _exigir_escala(request.user)
    corpo = request.data
    uid = str(corpo.get('colaborador') or '')
    avulsa = str(corpo.get('avulsa') or '')
    post = {'inicio': corpo.get('inicio') or '', 'setor': corpo.get('setor') or ''}
    if avulsa.isdigit():
        # Pessoa sem cadastro (só o nome): a chave dos campos na web é "a<id da escala>" (views.escala_salvar).
        post['avulsa'] = avulsa
        uid = f'a{avulsa}'
    elif uid.isdigit():
        post['colaborador'] = uid
    else:
        return erro('Escolha o colaborador.')
    for d in corpo.get('dias') or []:
        iso = str(d.get('data') or '')[:10]
        if not iso:
            continue
        post[f'tipo_{uid}_{iso}'] = (d.get('tipo') or '').upper()
        for campo in ('entrada', 'saida_almoco', 'volta_almoco', 'saida'):
            post[f'{campo}_{uid}_{iso}'] = d.get(campo) or ''
    _resposta, avisos = chamar_view(request, web.escala_salvar, post=post)
    return _resposta_da_escala(avisos, 'Escala salva.')


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def escala_replicar(request):
    """"Replicar semana passada" (views.escala_replicar) para quem a pessoa escala no setor filtrado."""
    from tangerino import views as web
    _exigir_escala(request.user)
    corpo = dados_do_corpo(request)
    _resposta, avisos = chamar_view(request, web.escala_replicar,
                                    post={'inicio': corpo.get('inicio') or '', 'setor': corpo.get('setor') or ''})
    return _resposta_da_escala(avisos, 'Feito.')


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def escala_atrelar(request, pk):
    """Atrela a pessoa sem cadastro a um usuário PADRÃO do setor dela (views.escala_avulsa_atrelar, 03/12/2026).

    Corpo: {usuario, setor?}. Todas as semanas dela (mesmo nome e setor) passam para o cadastro; o que o usuário já
    tinha preenchido fica. O servidor confere setor, PADRÃO e acesso de quem monta a escala (a própria view)."""
    from tangerino import views as web
    _exigir_escala(request.user)
    corpo = dados_do_corpo(request)
    _resposta, avisos = chamar_view(request, web.escala_avulsa_atrelar, pk,
                                    post={'usuario': str(corpo.get('usuario') or ''), 'setor': corpo.get('setor') or ''})
    erros = [t for n, t in avisos if n == 'error']
    if erros:
        return erro(erros[0])
    return Response({'ok': True, 'mensagem': ' '.join(t for _n, t in avisos) or 'Feito.'})


urlpatterns = [
    path('gestao/', papeis, name='ponto_gestao'),
    path('equipe/', equipe, name='ponto_equipe'),
    path('folha-mes/', folha_mes, name='ponto_folha_mes'),
    path('relatorio/', relatorio, name='ponto_relatorio'),
    path('faltas/', faltas, name='ponto_faltas'),
    path('assiduidade/', assiduidade, name='ponto_assiduidade'),
    path('ferias-equipe/', ferias_equipe, name='ponto_ferias_equipe'),
    path('escala/equipe/', escala_equipe, name='ponto_escala_equipe'),
    path('escala/salvar/', escala_salvar, name='ponto_escala_salvar'),
    path('escala/replicar/', escala_replicar, name='ponto_escala_replicar'),
    path('escala/sem-cadastro/<int:pk>/atrelar/', escala_atrelar, name='ponto_escala_atrelar'),
]
