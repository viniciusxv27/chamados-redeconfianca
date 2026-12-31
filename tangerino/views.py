"""Telas da integração com o Tangerino: ponto, férias e folhas sincronizadas."""
import calendar
import json
import re
import logging
from datetime import date, timedelta

from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time
from django.views.decorators.http import require_POST

from . import acesso_loja
from . import escala as escala_svc
from . import ferias as ferias_svc
from . import ferias_planilha
from . import jornada as jornada_svc
from . import pendencias as pendencias_svc
from . import ponto as ponto_svc
from . import regras_jornada as regras
from . import relatorio as relatorio_svc
from .middleware import limpar_decisao
from .client import (TangerinoError, de_millis, integracao_ativa, listar_funcionarios,
                     listar_marcacoes, invalidar_cache_marcacoes, justificativas_edicao,
                     marcar_registro_web_indisponivel, registrar_ponto,
                     registrar_ponto_atrasado, registro_web_disponivel, testar_conexao,
                     url_relogio_web)
from .models import (HORAS_SEMANAIS, ConfiguracaoTangerino, Escala, EscalaConfig, EscalaDia,
                     FeriasLancamento, FeriasPlanilhaPessoa, ImportacaoFeriasPlanilha,
                     JornadaTrabalho, MarcacaoPonto, RegistroPontoPortal, SaldoHoras,
                     SincronizacaoTangerino)
from .sync import (funcionarios_disponiveis, sincronizar_ferias, sincronizar_jornadas,
                   sincronizar_marcacoes, sincronizar_saldos, sincronizar_vinculos)

logger = logging.getLogger(__name__)
User = get_user_model()

# O relatório de ponto mostra as primeiras linhas na tela; o resto sai no Excel.
LINHAS_NA_TELA = 500


def e_gestor(user):
    """Quem enxerga e gere o ponto/férias de todo mundo.

    SUPERADMIN e a hierarquia ADMINISTRAÇÃO (ver User.can_manage_rh). Abre o
    ponto da equipe, as férias da equipe, os vínculos com o Tangerino e a
    sincronização. Não abre a configuração do módulo: aquela tela liga e
    desliga o bloqueio de navegação e o registro de ponto, e continua só com o
    superusuário.
    """
    if not getattr(user, 'is_authenticated', False):
        return False
    return bool(getattr(user, 'can_manage_rh', lambda: False)())


def modulo_liberado(view_func):
    """Fecha a view para quem não está no grupo liberado.

    O módulo nasce restrito: só superusuários e membros do grupo configurado
    enxergam ponto e férias. Abrir para o portal inteiro é uma decisão que se
    toma na tela de configuração, não no código.
    """
    from functools import wraps

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not ConfiguracaoTangerino.get().libera_ponto(request.user):
            messages.error(request, 'O Ponto não está liberado para você.')
            return redirect('home')
        return view_func(request, *args, **kwargs)
    return _wrapped


def ferias_liberadas(view_func):
    """Como ``modulo_liberado``, para as telas de férias (que ligam e desligam à parte do ponto)."""
    from functools import wraps

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not ConfiguracaoTangerino.get().libera_ferias(request.user):
            messages.error(request, 'As Férias não estão liberadas para você.')
            return redirect('home')
        return view_func(request, *args, **kwargs)
    return _wrapped


def _ip(request):
    encaminhado = request.META.get('HTTP_X_FORWARDED_FOR')
    return (encaminhado.split(',')[0].strip() if encaminhado
            else request.META.get('REMOTE_ADDR'))


# ─── Filtro por setor ────────────────────────────────────────────────────────
# O Tangerino não tem setor: o `workplaceList` dele só devolve ids sem nome.
# O setor vem do cadastro do portal, pelo usuário vinculado — cobre 164 dos
# 168 funcionários. Os quatro restantes caem em "Sem setor", que é uma opção
# de verdade no filtro em vez de sumirem da lista.

SEM_SETOR = '__sem__'


def _setores_por_employee():
    """{employee_id: Sector} a partir dos usuários vinculados."""
    return {u.tangerino_employee_id: u.sector
            for u in (User.objects.exclude(tangerino_employee_id__isnull=True)
                      .select_related('sector'))}


def _aplicar_filtro_setor(linhas, setor_escolhido, mapa=None):
    """Anota o setor em cada linha, monta as opções e filtra.

    Devolve (linhas_filtradas, opções_para_o_select). As opções saem da lista
    inteira, antes do filtro — senão, ao escolher um setor, os outros sumiriam
    do próprio seletor e não teria como voltar.
    """
    # Linha da planilha do DP (ferias_planilha.panorama_compat) já vem com o setor do usuário ligado.
    if mapa is None and not all(l.get('fonte') == 'planilha' for l in linhas):
        mapa = _setores_por_employee()

    opcoes, sem_setor = {}, False
    for linha in linhas:
        setor = linha.get('setor') if linha.get('fonte') == 'planilha' else mapa.get(linha.get('employee_id'))
        linha['setor'] = setor
        if setor:
            opcoes[setor.id] = setor.name
        else:
            sem_setor = True

    lista = sorted(({'valor': str(i), 'nome': n} for i, n in opcoes.items()),
                   key=lambda o: o['nome'].upper())
    if sem_setor:
        lista.append({'valor': SEM_SETOR, 'nome': 'Sem setor'})

    if setor_escolhido == SEM_SETOR:
        linhas = [l for l in linhas if not l['setor']]
    elif setor_escolhido and setor_escolhido.isdigit():
        alvo = int(setor_escolhido)
        linhas = [l for l in linhas if l['setor'] and l['setor'].id == alvo]

    return linhas, lista


def _nome_do_setor(opcoes, escolhido):
    if not escolhido:
        return ''
    return next((o['nome'] for o in opcoes if o['valor'] == escolhido), '')


# ─── Ponto ───────────────────────────────────────────────────────────────────

def _registro_pelo_portal(config):
    """O que a tela pode oferecer: bater ponto e marcação retroativa pelo portal.

    A configuração diz se o RH liga o registro pelo portal; a checagem diz se o
    serviço da Sólides que recebe a batida está no ar. O botão só aparece
    quando os dois concordam — senão a pessoa é mandada direto para o relógio
    da Sólides, em vez de tirar a foto para descobrir no fim que não entrou.
    """
    quer = config.permitir_bater_ponto or config.permitir_ponto_atrasado
    no_ar = registro_web_disponivel() if quer else False
    return {
        'pode_bater_ponto': config.permitir_bater_ponto and no_ar,
        'pode_ponto_atrasado': config.permitir_ponto_atrasado and no_ar,
        'registro_indisponivel': quer and not no_ar,
        'url_relogio_web': url_relogio_web(),
    }


@modulo_liberado
@login_required
def meu_ponto(request):
    """Painel de ponto do próprio colaborador."""
    from .client import interativo
    with interativo():          # a pessoa espera a tela: uma tentativa e limite curto no Tangerino
        return _meu_ponto(request)


def _meu_ponto(request):
    hoje = timezone.localdate()
    inicio = hoje - timedelta(days=hoje.weekday())      # segunda desta semana
    config = ConfiguracaoTangerino.get()
    contexto = {
        'aba': 'ponto',
        'config': config,
        **_registro_pelo_portal(config),
        'integracao_ativa': integracao_ativa(),
        'vinculado': bool(request.user.tangerino_employee_id),
        'e_gestor': e_gestor(request.user),
        'hoje': hoje,
        'inicio_semana': inicio,
    }

    if contexto['vinculado'] and contexto['integracao_ativa']:
        try:
            pares = listar_marcacoes(inicio - timedelta(days=28), hoje,
                                     employee_id=request.user.tangerino_employee_id, ttl=120)
            status = ponto_svc.status_do_dia(
                request.user.tangerino_employee_id, dia=hoje, pares=pares)
            contexto['status'] = status
            contexto['marcos'] = [
                ('Entrada', status['bateu_entrada']),
                ('Saída para intervalo', status['saiu_almoco']),
                ('Volta do intervalo', status['voltou_almoco']),
            ]
            contexto['pendencias'] = ponto_svc.pendencias(
                request.user.tangerino_employee_id, pares=pares)
            grade = _jornada_do_usuario(request.user)
            contexto['tem_jornada'] = bool(grade)
            contexto['dias'] = _dias_com_marcacoes(
                pares, inicio - timedelta(days=28), hoje,
                grade=grade, employee_id=request.user.tangerino_employee_id)
            contexto['semana'] = [d for d in contexto['dias'] if d['dia'] >= inicio]
            contexto['total_semana'] = ponto_svc.formata_hhmm(
                sum(d['segundos'] for d in contexto['semana']))
            contexto.update(_previsto_x_feito(contexto['semana'], hoje, rotulo='semana'))
            contexto.update(_previsto_x_feito(contexto['dias'], hoje, rotulo='periodo'))
            contexto['ve_banco'] = acesso_loja.ve_banco_de_horas(request.user)
            if not contexto['ve_banco']:            # vendedor: as batidas ficam, o saldo não
                contexto.update(acesso_loja.sem_saldo({k: v for k, v in contexto.items()
                                                       if k.startswith(('previsto_', 'diferenca_'))}))
            contexto['jornada'] = _resumo_da_jornada(request.user)
            contexto['justificativas'] = justificativas_edicao()
            contexto['ajuste_eventos'] = _eventos_por_dia(contexto['dias'])
        except TangerinoError as exc:
            contexto['erro'] = str(exc)

    from . import ajustes as ajustes_svc
    contexto['ajustes_ligado'] = ajustes_svc.ligado(config) and contexto['vinculado']
    if contexto['ajustes_ligado']:
        contexto['meus_ajustes'] = list(request.user.ajustes_de_ponto.select_related('decidido_por')[:10])
        if 'justificativas' not in contexto:
            contexto['justificativas'] = justificativas_edicao()

    from .models import nao_bate_ponto
    contexto['isento_de_ponto'] = nao_bate_ponto(request.user)

    return render(request, 'tangerino/meu_ponto.html', contexto)


def _eventos_por_dia(dias):
    """{'AAAA-MM-DD': [{tipo, iso, hhmm}]} das batidas de cada dia, para o modal de ajuste."""
    return {d['dia'].isoformat(): [{'tipo': e['tipo'], 'iso': e['quando'].isoformat(), 'hhmm': e['quando'].strftime('%H:%M')}
                                   for e in d['eventos']] for d in dias}


def _previsto_x_feito(dias, hoje, rotulo):
    """Totais de previsto e realizado de uma lista de dias.

    O dia de hoje fica **fora do previsto**: a jornada ainda está correndo, e
    somá-la inteira faria a pessoa parecer devendo horas às nove da manhã. O
    trabalhado de hoje continua contando, que é o que ela já fez.
    """
    previsto = sum(d['previsto_segundos'] or 0 for d in dias
                   if d['previsto_segundos'] is not None and d['dia'] < hoje)
    feito = sum(d['segundos'] for d in dias)
    tem = any(d['previsto_segundos'] is not None for d in dias)
    return {
        f'previsto_{rotulo}_segundos': previsto if tem else None,
        f'previsto_{rotulo}': jornada_svc.formata_hhmm(previsto) if tem else None,
        f'feito_{rotulo}': jornada_svc.formata_hhmm(feito),
        f'diferenca_{rotulo}': jornada_svc.formata_hhmm(feito - previsto) if tem else None,
        f'diferenca_{rotulo}_segundos': (feito - previsto) if tem else None,
    }


def _resumo_da_jornada(usuario):
    """A escala contratada da pessoa, para a tela dizer de onde vem o previsto."""
    eid = getattr(usuario, 'tangerino_employee_id', None)
    if not eid:
        return None
    try:
        escala = next(((f.get('currentWorkSchedule') or {}).get('id')
                       for f in listar_funcionarios() if f.get('id') == eid), None)
    except TangerinoError:
        return None
    return JornadaTrabalho.objects.filter(tangerino_id=escala).first() if escala else None


def _jornada_do_usuario(usuario):
    """Grade contratada da pessoa: {dia_tangerino: segundos}, ou None.

    Lê da tabela local (JornadaTrabalho), sincronizada de
    ``/work-schedule/{id}``. Se ainda não foi sincronizada, devolve None e a
    tela mostra só o realizado — melhor não exibir previsto do que exibir um
    previsto inventado.
    """
    eid = getattr(usuario, 'tangerino_employee_id', None)
    if not eid:
        return None
    try:
        escala = next(((f.get('currentWorkSchedule') or {}).get('id')
                       for f in listar_funcionarios() if f.get('id') == eid), None)
        if not escala:
            return None
        registro = JornadaTrabalho.objects.filter(tangerino_id=escala).first()
        if not registro:
            return None
        return {int(dia): seg for dia, seg in (registro.horas_por_dia or {}).items()}
    except TangerinoError:
        return None


def _dias_com_marcacoes(pares, inicio, fim, grade=None, employee_id=None):
    """Agrupa os pares por dia, do mais recente para o mais antigo.

    Com ``grade``, cada dia também informa quanto a pessoa **deveria** ter
    trabalhado, já descontando feriado, férias e abonos.
    """
    por_dia = {}
    for par in pares:
        entrada = de_millis(par.get('dateIn'))
        if not entrada:
            continue
        por_dia.setdefault(entrada.date(), []).append(par)

    abonos = {}
    if grade:
        try:
            abonos = jornada_svc.carregar_abonos(inicio, fim)
        except TangerinoError:
            abonos = {}

    dias = []
    atual = fim
    while atual >= inicio:
        do_dia = por_dia.get(atual, [])
        eventos = ponto_svc._eventos(do_dia)
        segundos = ponto_svc._segundos_trabalhados(do_dia)
        aberto = any(de_millis(p.get('dateIn')) and not de_millis(p.get('dateOut'))
                     for p in do_dia)
        previsto = (jornada_svc.previsto_liquido(
            grade, atual, abonos.get((employee_id, atual), 0)) if grade else None)
        dias.append({
            'dia': atual,
            'eventos': eventos,
            'segundos': segundos,
            'horas': ponto_svc.formata_hhmm(segundos),
            'previsto_segundos': previsto,
            'previsto': jornada_svc.formata_hhmm(previsto) if previsto else None,
            # Só faz sentido comparar dia já encerrado: o de hoje ainda corre.
            'diferenca': (segundos - previsto) if previsto is not None else None,
            'aberto': aberto and atual < timezone.localdate(),
            'fim_de_semana': atual.weekday() >= 5,
            'sem_marcacao': not eventos,
        })
        atual -= timedelta(days=1)
    return dias


@login_required
def bloqueado(request):
    """Tela que a pessoa vê enquanto a jornada do dia estiver irregular.

    Sempre oferece uma saída: bater a marcação (quando o portal permite) ou
    reconferir depois de bater no relógio/app. Uma tela de bloqueio sem saída
    seria uma porta trancada por dentro.
    """
    from .middleware import decidir_bloqueio, limpar_decisao

    if request.GET.get('reconferir'):
        # A pessoa diz que bateu: derruba o cache e olha de novo na API.
        limpar_decisao(request.user)
        invalidar_cache_marcacoes(request.user.tangerino_employee_id)
        # O portal libera na hora, sem esperar o cache da decisão expirar.
        limpar_decisao(request.user)

    try:
        motivo = decidir_bloqueio(request.user)
    except Exception:
        motivo = None

    if not motivo:
        # Esta tela consulta ao vivo; o middleware decide por um cache de até
        # 60s. Sem derrubar o cache aqui, quem bateu no relógio físico entrava
        # em pingue-pongue: a tela mandava para a home e o middleware mandava
        # de volta, até o cache vencer sozinho.
        limpar_decisao(request.user)
        messages.success(request, 'Ponto em dia. Bom trabalho!')
        return redirect('home')

    config = ConfiguracaoTangerino.get()
    return render(request, 'tangerino/bloqueado.html', {
        'motivo': motivo,
        'config': config,
        **_registro_pelo_portal(config),
        'exige_foto': config.exigir_foto,
    })


@modulo_liberado
@login_required
def ponto_equipe(request):
    """Painel de ponto do dia: a empresa para quem administra o ponto, a loja dele para o gerente."""
    loja = None if e_gestor(request.user) else acesso_loja.loja_do_gerente(request.user)
    if not (loja or e_gestor(request.user)):
        messages.error(request, 'Apenas administradores veem o ponto de toda a equipe.')
        return redirect('tangerino:meu_ponto')

    try:
        dia = date.fromisoformat(request.GET.get('dia')) if request.GET.get('dia') else timezone.localdate()
    except ValueError:
        dia = timezone.localdate()

    contexto = {'aba': 'ponto_equipe', 'dia': dia, 'e_gestor': not loja, 'so_loja': loja, 'hoje': timezone.localdate()}
    try:
        painel = ponto_svc.painel_da_empresa(dia=dia)
        funcionarios = {f['id']: f for f in listar_funcionarios()}
        vinculados = {u.tangerino_employee_id: u for u in
                      User.objects.exclude(tangerino_employee_id__isnull=True)}

        linhas = []
        for eid, status in painel.items():
            func = funcionarios.get(eid) or {}
            linhas.append({
                'employee_id': eid,
                'nome': func.get('name') or (vinculados.get(eid).full_name if eid in vinculados else f'ID {eid}'),
                'usuario': vinculados.get(eid),
                'status': status,
            })
        # Quem não marcou nada no dia também precisa aparecer.
        sem_marcacao = [
            {'employee_id': f['id'], 'nome': f.get('name') or '', 'usuario': vinculados.get(f['id']),
             'status': None}
            for f in funcionarios.values() if f['id'] not in painel
        ]

        # Filtro por setor: aplicado ANTES dos contadores, senão os números do
        # topo continuariam falando da empresa inteira enquanto a tabela mostra
        # um setor só.
        escolhido = str(loja) if loja else (request.GET.get('setor') or '')
        mapa = _setores_por_employee()
        linhas, opcoes = _aplicar_filtro_setor(linhas, escolhido, mapa)
        sem_marcacao, opcoes_sem = _aplicar_filtro_setor(sem_marcacao, escolhido, mapa)
        # As opções saem das duas listas juntas: quem não bateu ponto no dia
        # também precisa poder ser filtrado pelo setor dele.
        vistos = {o['valor']: o for o in opcoes}
        vistos.update({o['valor']: o for o in opcoes_sem})
        opcoes = sorted(vistos.values(),
                        key=lambda o: ('zzz' if o['valor'] == SEM_SETOR else o['nome'].upper()))
        if loja:
            opcoes = [o for o in opcoes if o['valor'] == escolhido]

        contexto.update({
            'linhas': sorted(linhas, key=lambda l: l['nome']),
            'sem_marcacao': sorted(sem_marcacao, key=lambda l: l['nome']),
            'setores': opcoes,
            'setor_escolhido': escolhido,
            'setor_nome': _nome_do_setor(opcoes, escolhido),
            'total_trabalhando': sum(1 for l in linhas if l['status']['situacao'] == 'TRABALHANDO'),
            'total_intervalo': sum(1 for l in linhas if l['status']['situacao'] == 'EM_INTERVALO'),
            'total_encerrado': sum(1 for l in linhas if l['status']['situacao'] == 'ENCERRADO'),
        })
    except TangerinoError as exc:
        contexto['erro'] = str(exc)

    return render(request, 'tangerino/ponto_equipe.html', contexto)


@modulo_liberado
@login_required
def api_ponto_status(request):
    """JSON do widget da home. Sempre 200: a home não pode quebrar por causa disto."""
    resumo = ponto_svc.resumo_para_usuario(request.user)
    if not resumo.get('disponivel'):
        return JsonResponse({'disponivel': False, 'motivo': resumo.get('motivo')})

    config = ConfiguracaoTangerino.get()
    portal = _registro_pelo_portal(config)
    return JsonResponse({
        'disponivel': True,
        'pode_bater': portal['pode_bater_ponto'],
        'registro_indisponivel': portal['registro_indisponivel'],
        'url_relogio_web': portal['url_relogio_web'],
        'situacao': resumo['situacao'],
        'rotulo': resumo['rotulo'],
        'bateu_entrada': resumo['bateu_entrada'],
        'saiu_almoco': resumo['saiu_almoco'],
        'voltou_almoco': resumo['voltou_almoco'],
        'dentro': resumo['dentro'],
        'proxima_acao': resumo['proxima_acao'],
        'desde': resumo['desde'].isoformat() if resumo['desde'] else None,
        'trabalhado_segundos': resumo['trabalhado_segundos'],
        'trabalhado_hhmm': resumo['trabalhado_hhmm'],
        'agora': timezone.localtime().isoformat(),
        'eventos': [{'tipo': e['tipo'], 'hora': e['quando'].strftime('%H:%M')}
                    for e in resumo['eventos']],
        'pendencias': [{'dia': p['dia'].strftime('%d/%m'),
                        'entrada': p['entrada'].strftime('%H:%M')}
                       for p in resumo['pendencias']],
        # Popups de intervalo: almoço esquecido e almoço passando do limite.
        'avisos': regras.avisos(resumo, config),
        'volta_liberada': regras.volta_do_almoco_liberada(resumo, config)[0],
        'falta_para_volta': regras.volta_do_almoco_liberada(resumo, config)[1],
        'url_ponto': '/ponto/',
    })


def _motivo_legivel(exc):
    """Traduz a falha do Tangerino para quem está com o dedo no botão.

    O texto cru ("Tangerino respondeu 404 em /register/web/1.1") não ajuda
    ninguém na loja: o que a pessoa precisa saber é se o ponto entrou e o que
    fazer agora.
    """
    texto = str(exc)
    if 'respondeu 404' in texto:
        return ('O registro de ponto pelo portal está fora do ar: a Sólides (Tangerino) desativou o '
                'serviço que recebia a batida. O seu ponto NÃO foi registrado — bata agora pelo '
                'aplicativo Sólides Ponto (Tangerino) ou pelo relógio web da Sólides.')
    if 'respondeu 5' in texto or '504' in texto or '502' in texto:
        return ('O Tangerino não respondeu a tempo. O seu ponto pode NÃO ter sido registrado: '
                'confira na lista abaixo e, se não aparecer, bata pelo aplicativo do Tangerino.')
    if 'Não foi possível falar com o Tangerino' in texto:
        return ('Não conseguimos falar com o Tangerino agora. O seu ponto NÃO foi registrado: '
                'tente de novo em instantes ou use o aplicativo do Tangerino.')
    if 'Já existe um ponto cadastrado' in texto:
        return 'Já existe uma marcação neste mesmo horário no Tangerino. Confira a lista abaixo.'
    if 'não está autorizado' in texto.lower() or 'não Registra Ponto' in texto:
        return 'O Tangerino não autoriza o seu registro de ponto pela web. Fale com o RH.'
    return texto


@modulo_liberado
@login_required
@require_POST
def api_bater_ponto(request):
    """Registra a marcação no Tangerino a partir do portal."""
    config = ConfiguracaoTangerino.get()
    if not config.permitir_bater_ponto:
        return JsonResponse(
            {'sucesso': False,
             'erro': 'O registro de ponto pelo portal está desligado. Use o app do Tangerino.'},
            status=403)
    if not request.user.tangerino_employee_id:
        return JsonResponse({'sucesso': False,
                             'erro': 'Seu usuário ainda não está vinculado ao Tangerino.'}, status=400)

    try:
        corpo = json.loads(request.body or '{}')
    except ValueError:
        corpo = {}

    latitude, longitude = corpo.get('latitude'), corpo.get('longitude')
    atrasado = bool(corpo.get('atrasado'))
    foto = corpo.get('foto') or ''

    if atrasado and not config.permitir_ponto_atrasado:
        return JsonResponse(
            {'sucesso': False, 'erro': 'A marcação retroativa pelo portal está desligada.'},
            status=403)
    # O Tangerino desta empresa recusa marcação web sem foto. Barrar aqui evita
    # uma ida à API só para receber a recusa de volta.
    if config.exigir_foto and not foto:
        return JsonResponse(
            {'sucesso': False,
             'erro': 'Esta empresa exige foto para registrar ponto pela web. '
                     'Autorize a câmera e tente de novo.'},
            status=400)

    # A volta do almoço tem duração mínima: bater antes disso cria um intervalo
    # inválido na folha, que alguém vai ter de ajustar à mão depois.
    if not atrasado:
        resumo = ponto_svc.resumo_para_usuario(request.user)
        if resumo.get('disponivel'):
            liberado, faltam = regras.volta_do_almoco_liberada(resumo, config)
            if not liberado:
                return JsonResponse(
                    {'sucesso': False, 'motivo': 'ALMOCO_CURTO', 'faltam_minutos': faltam,
                     'erro': f'O intervalo precisa ter pelo menos '
                             f'{regras.intervalo_do_dia(config)[0]} minutos. '
                             f'Faltam {faltam} minuto(s) para você poder '
                             f'registrar a volta.'},
                    status=400)

    registro = RegistroPontoPortal(
        usuario=request.user, employee_id=request.user.tangerino_employee_id,
        momento=timezone.localtime(), atrasado=atrasado, com_foto=bool(foto),
        latitude=latitude, longitude=longitude,
        ip=_ip(request), user_agent=request.META.get('HTTP_USER_AGENT', '')[:500])

    try:
        if atrasado:
            quando = timezone.localtime().fromisoformat(corpo['quando'])
            if timezone.is_naive(quando):
                quando = timezone.make_aware(quando)
            if quando > timezone.localtime():
                return JsonResponse({'sucesso': False,
                                     'erro': 'Não dá para registrar um ponto no futuro.'}, status=400)
            justificativa_id = int(corpo.get('justificativa_id') or 0)
            if not justificativa_id:
                return JsonResponse({'sucesso': False,
                                     'erro': 'Escolha a justificativa da marcação retroativa.'}, status=400)
            registro.momento = quando
            registro.justificativa = str(corpo.get('justificativa_texto', ''))[:200]
            resposta = registrar_ponto_atrasado(
                request.user.tangerino_employee_id, quando, justificativa_id,
                observacao=corpo.get('observacao', ''), foto_base64=foto)
        else:
            resposta = registrar_ponto(
                request.user.tangerino_employee_id,
                latitude=latitude, longitude=longitude,
                endereco=corpo.get('endereco', ''), foto_base64=foto)

        registro.sucesso = True
        registro.foto_url = (resposta or {}).get('_foto_url', '') or ''
        registro.retorno = json.dumps(resposta, ensure_ascii=False)[:2000]
        registro.save()
        invalidar_cache_marcacoes(request.user.tangerino_employee_id)

        # Avisos honestos: o ponto entrou, mas se a foto ou a localização não
        # foram junto a pessoa precisa saber na hora, não no fim do mês.
        avisos = []
        if foto and not registro.foto_url:
            avisos.append('a foto não subiu')
        if not atrasado and latitude is None:
            avisos.append('a localização não foi enviada (o navegador não liberou)')

        status = ponto_svc.resumo_para_usuario(request.user)
        return JsonResponse({
            'sucesso': True,
            'mensagem': 'Ponto registrado no Tangerino.',
            'nsr': (resposta or {}).get('nsr'),
            'hora': registro.momento.strftime('%H:%M'),
            'avisos': avisos,
            'situacao': status.get('situacao'),
            'rotulo': status.get('rotulo'),
        })
    except (TangerinoError, ValueError, KeyError) as exc:
        registro.sucesso = False
        registro.retorno = str(exc)[:2000]
        registro.save()
        logger.warning('Falha ao bater ponto de %s: %s', request.user, exc)
        # 200 de propósito: o pedido chegou e foi tratado — o que falhou foi o
        # Tangerino. Com 5xx, o proxy troca este JSON por uma página HTML e a
        # tela cai no "erro de conexão", escondendo o motivo de quem bateu.
        falha = {'sucesso': False, 'erro': _motivo_legivel(exc), 'detalhe': str(exc)[:300]}
        if 'respondeu 404' in str(exc):
            # Serviço fora do ar: as próximas telas já escondem a câmera e
            # mostram o relógio da Sólides; esta recebe o link para ir agora.
            marcar_registro_web_indisponivel()
            falha['url_relogio_web'] = url_relogio_web()
        return JsonResponse(falha)


# ─── Escala (quadro semanal montado no portal) ───────────────────────────────

MESES_PT = ['', 'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
            'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro']
DIAS_PT = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']


def _mapa_escala_dias(colaborador_ids, semana_inicio):
    """{(colaborador_id, data): EscalaDia} para uma semana, numa consulta só."""
    if not colaborador_ids:
        return {}
    qs = (EscalaDia.objects
          .filter(escala__colaborador_id__in=colaborador_ids,
                  escala__semana_inicio=semana_inicio)
          .select_related('escala'))
    return {(d.escala.colaborador_id, d.data): d for d in qs}


def _montar_grade(colaboradores, dias, mapa, avulsas=(), modelos=None):
    """Uma linha por colaborador; uma célula por dia, mais o total da semana.

    ``avulsas``: escalas de pessoas sem cadastro no portal (só o nome), com os dias já
    carregados; entram depois dos colaboradores, com a chave ``a<id da escala>``.

    ``modelos`` ({colaborador_id: ModeloEscala}, 09/12/2026): quem segue um modelo e ainda não tem nada
    salvo na semana já vem com a semana do modelo preenchida (``do_modelo``); o coordenador só muda se quiser.
    """
    from . import escala_unificada as eu
    from . import modelos_escala

    modelos = modelos or {}
    padrao = modelos_escala.minutos_padrao()
    grade = []
    linhas = [(c, str(c.id), {(c.id, d): mapa.get((c.id, d)) for d in dias}) for c in colaboradores]
    for e in avulsas:
        por_data = {x.data: x for x in e.dias.all()}
        linhas.append((e, f'a{e.id}', {(e.id, d): por_data.get(d) for d in dias}))
    for c, chave, mapa_linha in linhas:
        avulsa = chave.startswith('a')
        modelo = None if avulsa else modelos.get(c.id)
        # O que vale em cada dia é a mesma conta do calendário dos grupos (14/12/2026).
        celulas, do_modelo = eu.celulas_da_semana({d: mapa_linha.get((c.id, d)) for d in dias}, modelo, dias)
        minutos = sum(x['minutos'] for x in celulas)
        # Meta da semana (09/12/2026): a gravada quando foi salva; senão a carga do grupo; senão o padrão.
        salva = c if avulsa else next((x.escala for x in mapa_linha.values() if x is not None), None)
        if salva is not None and salva.meta_minutos is not None:
            meta = salva.meta_minutos
        else:
            meta = modelo.minutos_na_data(dias[0]) if modelo is not None and dias else padrao
        # Desde 14/12/2026 vale a carga da loja: ES 40h, RJ e SP 42h, com o feriado descontado.
        carga = eu.carga(c.setor if avulsa else c.sector, dias[0], celulas)
        if carga:
            meta = carga['meta']
        grade.append({
            'colaborador': None if avulsa else c,
            'chave': chave,
            'avulsa': c if avulsa else None,
            'nome': c.nome if avulsa else c.full_name,
            'modelo': modelo,
            'do_modelo': do_modelo,
            'setor_nome': (c.setor.name if c.setor_id else '') if avulsa else (c.sector.name if c.sector_id else ''),
            'loja_id': c.setor_id if avulsa else c.sector_id,
            'cor': modelo.cor_exibida if modelo is not None else '',
            'celulas': celulas,
            'minutos': minutos,
            'horas': minutos / 60,
            'meta_minutos': meta,
            'meta_horas': meta / 60,
            'carga': carga,
            'abaixo': minutos < meta,
            'fora': minutos < meta or (carga is not None and minutos > meta),
        })
    return grade


def _alertas_da_grade(grade, dias, semana_inicio, modelos=None):
    """Papel (GG/GO) em cada linha e os alertas automáticos da semana (10/12/2026)."""
    from users.models import Sector

    from . import alertas_escala as al
    papel = al.papeis([l['colaborador'] for l in grade if l['colaborador']])
    for l in grade:
        l['papel'] = papel.get(l['colaborador'].pk, '') if l['colaborador'] else ''
    lojas = {l['loja_id'] for l in grade if l['loja_id']}
    nomes = dict(Sector.objects.filter(pk__in=lojas).values_list('pk', 'name'))
    anteriores = al.dias_anteriores([l['colaborador'].pk for l in grade if l['colaborador']], semana_inicio,
                                    modelos or {})
    alertas = al.calcular(grade, dias, horarios=al.horarios_das_lojas(lojas), anteriores=anteriores,
                          nomes_lojas=nomes if len(lojas) > 1 else {})
    por_linha = {}
    for a in alertas:
        if a['chave']:
            por_linha.setdefault(a['chave'], []).append(a)
    for l in grade:
        l['alertas'] = por_linha.get(l['chave'], [])
        l['dias_alerta'] = {a['data'] for a in l['alertas'] if a['data'] and a['tipo'] == 'jornada'}
    return alertas


def _grade_da_semana(user, semana_inicio, setor_id, acao='ver'):
    """(grade, colaboradores, avulsas, modelos) da semana, como a tela mostra."""
    from . import modelos_escala
    dias = [semana_inicio + timedelta(days=i) for i in range(7)]
    colaboradores = list(escala_svc.colaboradores_geridos(user, setor_id=setor_id or None, acao=acao))
    mapa = _mapa_escala_dias([c.id for c in colaboradores], semana_inicio)
    avulsas = list(escala_svc.avulsas_da_semana(user, semana_inicio, setor_id or None, acao=acao)
                   .prefetch_related('dias'))
    modelos = modelos_escala.modelos_das_pessoas([c.id for c in colaboradores])
    return _montar_grade(colaboradores, dias, mapa, avulsas, modelos), colaboradores, avulsas, modelos


@login_required
def escala(request):
    """Aba Escala: gerente monta a da loja; gestor global vê tudo; colaborador vê a sua."""
    hoje = timezone.localdate()
    try:
        base = date.fromisoformat(request.GET['inicio']) if request.GET.get('inicio') else hoje
    except ValueError:
        base = hoje
    semana_inicio = escala_svc.monday_of(base)
    dias = [semana_inicio + timedelta(days=i) for i in range(7)]
    ano, mes = escala_svc.mes_de_referencia(semana_inicio)

    pode_gerenciar = escala_svc.pode_gerenciar(request.user)
    # Quem só tem "ver" a escala da semana (liberação do SUPERADMIN) enxerga a grade sem editar (09/12/2026).
    pode_ver_grade = escala_svc.pode_ver_semana(request.user)
    acao_grade = 'ver'  # a grade mostra tudo o que ele vê; cada linha diz se ele edita (09/12/2026)
    e_superadmin = e_gestor(request.user)

    contexto = {
        'aba': 'escala',
        'e_gestor': e_superadmin,
        # Esconde as abas de ponto/férias de quem não tem o módulo liberado: o
        # colaborador comum entra aqui só para ver a própria escala.
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
        'hoje': hoje,
        'semana_inicio': semana_inicio,
        'semana_fim': semana_inicio + timedelta(days=6),
        'dias': list(zip(dias, DIAS_PT)),
        'semana_anterior': (semana_inicio - timedelta(days=7)).isoformat(),
        'semana_proxima': (semana_inicio + timedelta(days=7)).isoformat(),
        'semana_anterior_rotulo': f"{semana_inicio - timedelta(days=7):%d/%m} a {semana_inicio - timedelta(days=1):%d/%m}",
        'ano': ano, 'mes': mes, 'mes_nome': MESES_PT[mes],
        'semanas': escala_svc.semanas_do_mes(ano, mes),
        'pode_gerenciar': pode_gerenciar,
        'pode_editar': pode_gerenciar,
        'pode_ver_grade': pode_ver_grade,
        'np': '' if pode_gerenciar else 'ver_',
        'e_global': escala_svc.lojas_permitidas(request.user, 'semana', acao_grade) == escala_svc.TODAS,
        'e_superadmin': e_superadmin,
        'horas_meta': HORAS_SEMANAIS,
    }
    from . import modelos_escala as _metas
    contexto['horas_padrao'] = _metas.minutos_padrao() / 60
    contexto['horas_meta'] = contexto['horas_padrao']
    from . import escala_unificada as eu
    contexto['regra_da_carga'] = eu.vale_a_regra(semana_inicio)
    contexto['pode_modelos'] = escala_svc.pode(request.user, 'grupos', 'ver')
    contexto['pode_pedidos'] = escala_svc.pode(request.user, 'pedidos', 'ver')
    contexto['pode_acessos'] = _metas.e_superadmin(request.user)

    if pode_ver_grade:
        setor_id = (request.GET.get('setor') or '').strip()
        contexto['grade'], colaboradores, avulsas, modelos = _grade_da_semana(
            request.user, semana_inicio, setor_id, acao_grade)
        # Alertas automáticos e a folga da gerência (10/12/2026).
        contexto['alertas'] = _alertas_da_grade(contexto['grade'], dias, semana_inicio, modelos)
        from . import alertas_escala as _al
        contexto['alertas_resumo'] = _al.resumo(contexto['alertas'])
        contexto['alertas_tipos'] = _al.TIPOS
        contexto['alertas_tipos_json'] = json.dumps(_al.TIPOS, ensure_ascii=False)
        contexto['alertas_tem_horario'] = bool(_al.horarios_das_lojas({l['loja_id'] for l in contexto['grade']}))
        if hoje in dias:
            i_hoje = dias.index(hoje)
            contexto['gerencia_de_folga'] = [
                l for l in contexto['grade']
                if l.get('papel') and l['celulas'][i_hoje]['tipo'] in ('FOLGA', 'FERIADO')]
        contexto['sinalizacoes'] = _sinalizacoes_abertas(request.user, semana_inicio, setor_id)
        if pode_gerenciar:
            ed_colabs = set(escala_svc.colaboradores_geridos(request.user, setor_id=setor_id or None, acao='editar')
                            .values_list('id', flat=True))
            ed_avulsas = set(escala_svc.avulsas_da_semana(request.user, semana_inicio, setor_id or None, acao='editar')
                             .values_list('id', flat=True))
        else:
            ed_colabs, ed_avulsas = set(), set()
        for linha in contexto['grade']:
            linha['editavel'] = (linha['avulsa'].id in ed_avulsas) if linha['avulsa'] else (linha['colaborador'].id in ed_colabs)
            linha['np'] = '' if linha['editavel'] else 'ver_'
        contexto['so_ver_algumas'] = pode_gerenciar and any(not l['editavel'] for l in contexto['grade'])
        contexto['vindas_do_modelo'] = sum(1 for l in contexto['grade'] if l.get('do_modelo'))
        # Pessoa sem cadastro pode ser atrelada a um usuário PADRÃO do setor dela (03/12/2026).
        candidatos = {}
        for linha in contexto['grade']:
            if linha['avulsa'] and linha['editavel']:
                sid = linha['avulsa'].setor_id
                if sid not in candidatos:
                    candidatos[sid] = list(escala_svc.usuarios_para_atrelar(request.user, sid))
                linha['atrelar'] = candidatos[sid]
        contexto['total_colaboradores'] = len(colaboradores)
        contexto['total_avulsas'] = len(avulsas)
        contexto['abaixo_da_meta'] = sum(1 for l in contexto['grade'] if l['fora'])
        for l in contexto['grade']:
            if l['carga']:  # a tela refaz a conta enquanto a pessoa digita
                l['carga_json'] = json.dumps({'base': l['carga']['base'], 'credito': l['carga']['credito'],
                                              'feriados': l['carga']['feriados'],
                                              'menos_ok': escala_svc.aceita_abaixo_da_carga(request.user, l['loja_id'])})
            if l['modelo'] is not None and contexto['regra_da_carga']:
                l['grupo_json'] = json.dumps(eu.grupo_para_a_grade(l['modelo'], dias))
            l['pct'] = min(100, round(100 * l['minutos'] / l['meta_minutos'])) if l['meta_minutos'] else 100
        n_linhas = len(contexto['grade'])
        contexto['na_meta'] = n_linhas - contexto['abaixo_da_meta']
        contexto['pct_na_meta'] = round(100 * contexto['na_meta'] / n_linhas) if n_linhas else 0
        contexto['setores'] = escala_svc.setores_para_filtro(request.user, acao=acao_grade)
        contexto['setor_escolhido'] = setor_id
        from .models import PedidoEscalaDP
        contexto['pedidos_dp_semana'] = PedidoEscalaDP.objects.filter(
            semana_inicio=semana_inicio, status=PedidoEscalaDP.PENDENTE,
            colaborador_id__in=[c.id for c in colaboradores]).count()
    else:
        minha = eu.semana_da_pessoa(request.user, semana_inicio)
        contexto['minha_escala'] = [{'data': c['data'], 'nome': DIAS_PT[i], 'dia': c}
                                    for i, c in enumerate(minha['celulas'])]
        contexto['tem_escala'] = minha['tem_escala']
        contexto['minhas_horas'] = minha['minutos'] / 60
        contexto['horas_meta'] = minha['meta'] / 60
        contexto['minhas_horas_abaixo'] = minha['minutos'] < minha['meta']

    from . import modelos_escala as _me
    contexto['e_dp'] = _me.e_dp(request.user)
    if contexto['e_dp']:
        from .models import PedidoEscalaDP
        contexto['pedidos_dp_pendentes'] = PedidoEscalaDP.objects.filter(status=PedidoEscalaDP.PENDENTE).count()

    if e_superadmin:
        cfg = EscalaConfig.get()
        contexto['gestores_atuais'] = cfg.gestores.all()
        contexto['gestores_ids'] = set(cfg.gestores.values_list('id', flat=True))
        contexto['usuarios_para_gestor'] = (User.objects.filter(is_active=True)
                                            .order_by('first_name', 'last_name'))

    return render(request, 'tangerino/escala.html', contexto)


def _lista_curta(textos, limite=8):
    resto = len(textos) - limite
    return '; '.join(textos[:limite]) + (f'; e mais {resto}' if resto > 0 else '')


@login_required
@require_POST
def escala_salvar(request):
    """Grava a semana inteira de uma vez (grade de colaboradores × dias)."""
    if not escala_svc.pode_gerenciar(request.user):
        messages.error(request, 'Você não tem acesso para editar escalas.')
        return redirect('tangerino:escala')

    try:
        semana_inicio = escala_svc.monday_of(date.fromisoformat(request.POST['inicio']))
    except (KeyError, ValueError):
        messages.error(request, 'Semana inválida.')
        return redirect('tangerino:escala')

    dias = [semana_inicio + timedelta(days=i) for i in range(7)]
    # Trava de segurança: só grava quem o gestor de fato pode escalar, mesmo que
    # o POST traga outros ids.
    geridos = {c.id: c for c in escala_svc.colaboradores_geridos(request.user)}
    permitidos = set(geridos)
    alvos = {int(v) for v in request.POST.getlist('colaborador') if v.isdigit()} & permitidos
    # Pessoas sem cadastro (só o nome): a chave dos campos é "a<id da escala>".
    ids_avulsas = {int(v) for v in request.POST.getlist('avulsa') if v.isdigit()}
    avulsas = {e.id: e for e in escala_svc.avulsas_da_semana(request.user, semana_inicio)
               .filter(id__in=ids_avulsas)} if ids_avulsas else {}

    from . import modelos_escala
    modelos = modelos_escala.modelos_das_pessoas(alvos)
    from . import escala_unificada as eu
    salvos, pedidos_dp, cancelados_dp, recusados, abaixo = 0, 0, 0, [], []
    for uid in list(alvos) + [f'a{i}' for i in avulsas]:
        planos = []
        for d in dias:
            iso = d.isoformat()
            # Tipo do dia: Trabalho, Folga ou Feriado (o checkbox antigo de folga ainda vale).
            tipo = (request.POST.get(f'tipo_{uid}_{iso}') or '').upper()
            folga = tipo == 'FOLGA' or (not tipo and request.POST.get(f'folga_{uid}_{iso}') == 'on')
            feriado = tipo == 'FERIADO'
            entrada = parse_time(request.POST.get(f'entrada_{uid}_{iso}') or '')
            saida_almoco = parse_time(request.POST.get(f'saida_almoco_{uid}_{iso}') or '')
            volta_almoco = parse_time(request.POST.get(f'volta_almoco_{uid}_{iso}') or '')
            saida = parse_time(request.POST.get(f'saida_{uid}_{iso}') or '')
            horarios = (entrada, saida_almoco, volta_almoco, saida)
            planos.append((d, folga, feriado, horarios, bool(folga or feriado or any(horarios))))

        if isinstance(uid, str):
            obj = avulsas[int(uid[1:])]
        else:
            obj = Escala.objects.filter(colaborador_id=uid, semana_inicio=semana_inicio).first()
        algo = any(p[4] for p in planos)
        if not obj and not algo:
            continue
        modelo = modelos.get(uid) if isinstance(uid, int) else None
        meta = modelo.minutos_na_data(semana_inicio) if modelo else modelos_escala.minutos_padrao()
        # A carga da loja é exata, nem mais e nem menos (14/12/2026): fora dela a pessoa não é salva.
        celulas = eu.celulas_do_post(planos, modelo, semana_inicio)
        setor_da_pessoa = geridos[uid].sector if isinstance(uid, int) else obj.setor
        carga = eu.carga(setor_da_pessoa, semana_inicio, celulas)
        menos_ok = escala_svc.aceita_abaixo_da_carga(request.user, getattr(setor_da_pessoa, 'pk', None))
        erro = eu.erro_da_semana(carga, aceita_menos=menos_ok)
        if erro:
            antes, _ = eu.celulas_da_semana({x.data: x for x in obj.dias.all()} if obj else {}, modelo, dias)
            if not eu.mesma_semana(antes, celulas):  # o que já estava fora, e ninguém mexeu, só aparece nos alertas
                recusados.append(f'{geridos[uid].full_name if isinstance(uid, int) else obj.nome}: {erro}')
            continue
        meta = carga['meta'] if carga else meta
        if carga and carga['total'] and carga['total'] < carga['meta'] and not carga['vazios']:
            abaixo.append(f'{geridos[uid].full_name if isinstance(uid, int) else obj.nome}: '
                          f'{modelos_escala._hmin(carga["total"])} de {modelos_escala._hmin(carga["meta"])}')
        if not obj:
            obj = Escala.objects.create(
                colaborador_id=uid, semana_inicio=semana_inicio, meta_minutos=meta,
                criado_por=request.user, atualizado_por=request.user)
        else:
            obj.atualizado_por = request.user
            obj.meta_minutos = meta
            obj.save(update_fields=['atualizado_por', 'atualizado_em', 'meta_minutos'])

        for d, folga, feriado, horarios, tem in planos:
            if tem:
                entrada, saida_almoco, volta_almoco, saida = horarios
                livre = folga or feriado
                EscalaDia.objects.update_or_create(
                    escala=obj, data=d,
                    defaults={'entrada': None if livre else entrada,
                              'saida_almoco': None if livre else saida_almoco,
                              'volta_almoco': None if livre else volta_almoco,
                              'saida': None if livre else saida, 'folga': folga and not feriado,
                              'feriado': feriado})
            else:
                EscalaDia.objects.filter(escala=obj, data=d).delete()
        salvos += 1
        # Saiu do modelo? O DP é quem ajusta a escala na Sólides (09/12/2026).
        if modelo is not None:
            difs = modelos_escala.diferencas(modelo, [(d, folga, feriado, h) for d, folga, feriado, h, _ in planos])
            feito = modelos_escala.registrar_pedido(obj.colaborador, semana_inicio, modelo, difs, request.user)
            pedidos_dp += feito in ('novo', 'atualizado')
            cancelados_dp += feito == 'cancelado'

    if salvos or not recusados:
        messages.success(request, f'Escala salva para {salvos} colaborador(es).')
    if recusados:
        messages.error(request, 'Não salvei quem ficou fora da carga da loja (ES 40h, RJ e SP 42h, nem mais e nem '
                                f'menos): {_lista_curta(recusados)}.')
    if abaixo:
        messages.warning(request, f'Salvei abaixo da carga da loja (liberado para coordenador, DP e gestão): '
                                  f'{_lista_curta(abaixo)}. Continua aparecendo nos alertas da escala.')
    if pedidos_dp:
        messages.info(request, f'{pedidos_dp} escala(s) ficaram diferentes do modelo: o Departamento Pessoal foi '
                               'avisado para ajustar na Sólides.')
    if cancelados_dp:
        messages.info(request, f'{cancelados_dp} escala(s) voltaram a ficar iguais ao modelo: o pedido ao '
                               'Departamento Pessoal foi cancelado.')
    return redirect(_url_da_escala(semana_inicio, request.POST.get('setor')))


def _exige(area, acao='ver', rede=False):
    """Trava das telas de grupos/Sólides pela regra única (``escala.lojas_permitidas``, 09/12/2026).

    ``rede``: só quem tem a ``area`` em todas as lojas (importar e ligar pessoas pela Sólides mexem na rede).
    """
    from functools import wraps

    def decorador(view):
        @wraps(view)
        def _view(request, *args, **kwargs):
            lojas = escala_svc.lojas_permitidas(request.user, area, acao)
            if (rede and lojas != escala_svc.TODAS) or not lojas:
                messages.error(request, 'Você não tem acesso a esta parte da escala. Peça ao SUPERADMIN.')
                return redirect('tangerino:escala')
            return view(request, *args, **kwargs)
        return login_required(_view)
    return decorador


def _sinalizacoes_abertas(user, semana_inicio, setor_id=''):
    """Sinalizações do DP ainda sem correção, nas lojas que ``user`` vê na escala desta semana."""
    from .models import SinalizacaoEscala
    lojas = escala_svc.lojas_permitidas(user, 'semana', 'ver')
    qs = SinalizacaoEscala.objects.filter(semana_inicio=semana_inicio, corrigida_em__isnull=True).select_related(
        'setor', 'criado_por')
    if lojas != escala_svc.TODAS:
        qs = qs.filter(setor_id__in=lojas)
    if str(setor_id).isdigit():
        qs = qs.filter(setor_id=int(setor_id))
    saida = list(qs)
    for x in saida:
        x.pode_corrigir = _pode_corrigir(user, x)
    return saida


def _pode_corrigir(user, sinalizacao):
    return (escala_svc.pode(user, 'semana', 'editar', sinalizacao.setor_id)
            or escala_svc.pode(user, 'pedidos', 'editar', sinalizacao.setor_id))


@login_required
@require_POST
def escala_alertas(request):
    """Alertas ao vivo: recalcula com o que está digitado na grade, antes de salvar (10/12/2026)."""
    if not escala_svc.pode_ver_semana(request.user):
        return JsonResponse({'erro': 'sem acesso'}, status=403)
    try:
        semana_inicio = escala_svc.monday_of(date.fromisoformat(request.POST['inicio']))
    except (KeyError, ValueError):
        return JsonResponse({'erro': 'semana inválida'}, status=400)
    from . import escala_unificada as eu
    from .models import minutos_do_dia
    dias = [semana_inicio + timedelta(days=i) for i in range(7)]
    setor_id = (request.POST.get('setor') or '').strip()
    grade, _c, _a, modelos = _grade_da_semana(request.user, semana_inicio, setor_id, 'ver')
    enviados = set(request.POST.getlist('colaborador')) | {f'a{v}' for v in request.POST.getlist('avulsa')}
    for linha in grade:
        uid = linha['chave']
        if uid not in enviados:
            continue
        total = 0
        for c in linha['celulas']:
            iso = c['data'].isoformat()
            tipo = (request.POST.get(f'tipo_{uid}_{iso}') or '').upper()
            campos = {k: parse_time(request.POST.get(f'{k}_{uid}_{iso}') or '')
                      for k in ('entrada', 'saida_almoco', 'volta_almoco', 'saida')}
            if tipo in ('FOLGA', 'FERIADO'):
                campos = dict.fromkeys(campos)
            elif any(campos.values()):
                tipo = 'TRABALHO'
            c.update(campos, tipo=tipo)
            c['minutos'] = minutos_do_dia(campos['entrada'], campos['saida_almoco'], campos['volta_almoco'],
                                          campos['saida'], tipo in ('FOLGA', 'FERIADO'))
            total += c['minutos']
        linha['minutos'] = total
        pessoa = linha['avulsa'] or linha['colaborador']
        linha['meta_minutos'] = eu.meta(pessoa.setor if linha['avulsa'] else pessoa.sector, semana_inicio,
                                        linha['celulas'], linha['meta_minutos'])
    from . import alertas_escala as al
    alertas = _alertas_da_grade(grade, dias, semana_inicio, modelos)
    return JsonResponse({'alertas': [dict(a, data=a['data'].isoformat() if a['data'] else None) for a in alertas],
                         'resumo': al.resumo(alertas)})


@login_required
@require_POST
def escala_sinalizacao_corrigida(request, pk):
    """A loja avisa que corrigiu o que o DP apontou."""
    from .models import SinalizacaoEscala
    s = get_object_or_404(SinalizacaoEscala, pk=pk)
    if not _pode_corrigir(request.user, s):
        messages.error(request, 'Você não edita a escala desta loja.')
    elif s.corrigida_em is None:
        s.corrigida_em = timezone.now()
        s.corrigida_por = request.user
        s.save(update_fields=['corrigida_em', 'corrigida_por'])
        messages.success(request, 'Pronto: o Departamento Pessoal vai ver que a escala foi corrigida.')
    destino = request.POST.get('voltar') or ''
    if not destino.startswith('/ponto/'):
        destino = _url_da_escala(s.semana_inicio, s.setor_id)
    return redirect(destino)


DIAS_SEMANA_NOMES = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo']


@_exige('grupos', 'ver')
def escala_lojas(request):
    """Horário de cada loja (rua: horário único; shopping: 2 turnos) — 10/12/2026."""
    from . import alertas_escala as al
    ver = escala_svc.lojas_permitidas(request.user, 'grupos', 'ver')
    editar = escala_svc.lojas_permitidas(request.user, 'grupos', 'editar')
    lojas = [x for x in _lojas_qs(ver) if x.name.lower().startswith('loja')] or list(_lojas_qs(ver))
    horarios = al.horarios_das_lojas([x.pk for x in lojas])
    cartoes = []
    for x in lojas:
        hl = horarios.get(x.pk)
        dias = [{'nome': DIAS_SEMANA_NOMES[i][:3], 'faixa': hl['dias'][i] if hl else None} for i in range(7)]
        cartoes.append({'setor': x, 'horario': hl, 'dias': dias,
                        'pode_editar': editar == escala_svc.TODAS or x.pk in editar})
    return render(request, 'tangerino/escala_lojas.html', {
        'aba': 'escala', 'e_gestor': e_gestor(request.user), 'cartoes': cartoes,
        'configuradas': sum(1 for c in cartoes if c['horario']),
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
    })


def _lojas_fechadas_qs():
    from users.models import Sector

    from . import modelos_escala
    return Sector.objects.filter(pk__in=modelos_escala.lojas_fechadas()).order_by('name')


@login_required
@require_POST
def escala_loja_fechada(request, setor_id):
    """SUPERADMIN tira da escala a loja que não existe mais, ou a traz de volta (14/12/2026).

    Mexe só na escala: o setor, as pessoas e o histórico da loja no resto do portal ficam como estão.
    """
    from django.http import Http404

    from users.models import Sector

    from . import modelos_escala
    from .models import EscalaConfig, ModeloEscala
    if not modelos_escala.e_superadmin(request.user):
        raise Http404
    setor = get_object_or_404(Sector, pk=setor_id)
    cfg = EscalaConfig.get()
    if request.POST.get('fechar') == '1':
        n = ModeloEscala.objects.filter(setor=setor, inativo=False).count()
        if n:
            messages.error(request, f'{setor.name} ainda tem {n} grupo(s) ativo(s). Inative os grupos antes.')
        else:
            cfg.lojas_fechadas.add(setor)
            messages.success(request, f'{setor.name} saiu da escala.')
    else:
        cfg.lojas_fechadas.remove(setor)
        messages.success(request, f'{setor.name} voltou para a escala.')
    return redirect('tangerino:escala_grupos')


@_exige('grupos', 'editar')
def escala_loja_form(request, setor_id):
    """Tipo da loja e o horário de abrir e fechar de cada dia."""
    from users.models import Sector

    from .models import HorarioLoja, HorarioLojaDia
    setor = get_object_or_404(Sector, pk=setor_id)
    if not escala_svc.pode(request.user, 'grupos', 'editar', setor.pk):
        messages.error(request, 'Você não edita o horário desta loja.')
        return redirect('tangerino:escala_lojas')
    hl = HorarioLoja.objects.filter(setor=setor).first()
    if request.method == 'POST':
        p = request.POST
        tipo = p.get('tipo') if p.get('tipo') in (HorarioLoja.RUA, HorarioLoja.SHOPPING) else HorarioLoja.RUA
        linhas, erros = [], []
        for i in range(7):
            fechada = p.get(f'd{i}_fechada') == 'on'
            abre, fecha = parse_time(p.get(f'd{i}_abre') or ''), parse_time(p.get(f'd{i}_fecha') or '')
            if not fechada and not (abre and fecha):
                fechada = True
            if not fechada and fecha <= abre:
                erros.append(f'{DIAS_SEMANA_NOMES[i]}: a loja precisa abrir antes de fechar.')
            linhas.append((i, fechada, None if fechada else abre, None if fechada else fecha))
        if erros:
            for e in erros:
                messages.error(request, e)
        else:
            with transaction.atomic():
                hl, _ = HorarioLoja.objects.update_or_create(setor=setor, defaults={
                    'tipo': tipo, 'atualizado_por': request.user})
                for i, fechada, abre, fecha in linhas:
                    HorarioLojaDia.objects.update_or_create(horario=hl, dia_semana=i, defaults={
                        'fechada': fechada, 'abre': abre, 'fecha': fecha})
            messages.success(request, f'Horário de {setor.name} salvo.')
            return redirect('tangerino:escala_lojas')
        dias = [{'i': i, 'nome': DIAS_SEMANA_NOMES[i], 'fechada': f, 'abre': a, 'fecha': b}
                for i, f, a, b in linhas]
        tipo_atual = tipo
    else:
        por_dia = {d.dia_semana: d for d in hl.dias.all()} if hl else {}
        dias = [{'i': i, 'nome': DIAS_SEMANA_NOMES[i], 'fechada': por_dia[i].fechada if i in por_dia else False,
                 'abre': por_dia[i].abre if i in por_dia else None,
                 'fecha': por_dia[i].fecha if i in por_dia else None} for i in range(7)]
        tipo_atual = hl.tipo if hl else ''
    return render(request, 'tangerino/escala_loja_form.html', {
        'aba': 'escala', 'e_gestor': e_gestor(request.user), 'setor': setor, 'dias': dias, 'tipo': tipo_atual,
        'novo': hl is None, 'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
    })


@_exige('pedidos', 'ver')
def escala_irregularidades(request):
    """Painel do DP: alertas da escala de cada loja na semana e a sinalização para a loja corrigir."""
    from users.models import Sector

    from . import alertas_escala as al
    from .models import SinalizacaoEscala
    hoje = timezone.localdate()
    try:
        base = date.fromisoformat(request.GET.get('inicio') or request.POST.get('inicio') or '')
    except ValueError:
        base = hoje
    semana_inicio = escala_svc.monday_of(base)
    dias = [semana_inicio + timedelta(days=i) for i in range(7)]
    lojas_ver = escala_svc.lojas_permitidas(request.user, 'pedidos', 'ver')

    if request.method == 'POST':
        sid = request.POST.get('setor') or ''
        texto = (request.POST.get('texto') or '').strip()[:2000]
        if not (sid.isdigit() and escala_svc.pode(request.user, 'pedidos', 'editar', int(sid))):
            messages.error(request, 'Você não sinaliza a escala desta loja.')
        elif not texto:
            messages.error(request, 'Escreva o que a loja precisa corrigir.')
        else:
            SinalizacaoEscala.objects.create(setor_id=int(sid), semana_inicio=semana_inicio, texto=texto,
                                             criado_por=request.user)
            messages.success(request, 'Sinalizado: a loja vê o aviso no topo da escala da semana.')
        return redirect(f"{reverse('tangerino:escala_irregularidades')}?inicio={semana_inicio.isoformat()}")

    pessoas = list(escala_svc.pessoas_das_lojas(lojas_ver))
    mapa = _mapa_escala_dias([c.id for c in pessoas], semana_inicio)
    from . import modelos_escala
    modelos = modelos_escala.modelos_das_pessoas([c.id for c in pessoas])
    from .models import Escala as _Escala
    avulsas = _Escala.objects.filter(semana_inicio=semana_inicio, colaborador__isnull=True).select_related('setor')
    if lojas_ver != escala_svc.TODAS:
        avulsas = avulsas.filter(setor_id__in=lojas_ver)
    grade = _montar_grade(pessoas, dias, mapa, list(avulsas.prefetch_related('dias')), modelos)
    alertas = _alertas_da_grade(grade, dias, semana_inicio, modelos)
    sinal = {}
    for s in SinalizacaoEscala.objects.filter(semana_inicio=semana_inicio).select_related(
            'criado_por', 'corrigida_por').order_by('criado_em'):
        sinal.setdefault(s.setor_id, []).append(s)
    nomes = {x.pk: x for x in Sector.objects.filter(pk__in={l['loja_id'] for l in grade if l['loja_id']})}
    por_loja = {}
    # Só entra loja com alguém escalado na semana (ou já sinalizada): setor de escritório sem escala fica de fora.
    com_escala = {l['loja_id'] for l in grade if l['minutos']} | set(sinal)
    for l in grade:
        if l['loja_id'] in nomes and l['loja_id'] in com_escala:
            por_loja.setdefault(l['loja_id'], {'pessoas': 0, 'alertas': []})['pessoas'] += 1
    for a in alertas:
        if a['loja_id'] in por_loja:
            por_loja[a['loja_id']]['alertas'].append(a)
    lojas = []
    for sid, info in por_loja.items():
        r = al.resumo(info['alertas'])
        lojas.append({'setor': nomes[sid], 'pessoas': info['pessoas'], 'alertas': info['alertas'],
                      'total': r['total'], 'resumo': r, 'sinalizacoes': sinal.get(sid, []),
                      'aberta': any(s.corrigida_em is None for s in sinal.get(sid, [])),
                      'pode_sinalizar': escala_svc.pode(request.user, 'pedidos', 'editar', sid),
                      'sugestao': '\n'.join('• ' + a['texto'] for a in info['alertas'][:12])})
    lojas.sort(key=lambda x: (-x['total'], x['setor'].name))
    resumo = al.resumo(alertas)
    return render(request, 'tangerino/escala_irregularidades.html', {
        'aba': 'escala', 'e_gestor': e_gestor(request.user), 'lojas': lojas, 'resumo': resumo,
        'tipos': al.TIPOS, 'semana_inicio': semana_inicio, 'semana_fim': semana_inicio + timedelta(days=6),
        'semana_anterior': (semana_inicio - timedelta(days=7)).isoformat(),
        'semana_proxima': (semana_inicio + timedelta(days=7)).isoformat(),
        'lojas_com_alerta': sum(1 for x in lojas if x['total']),
        'pode_ver_semana': escala_svc.pode_ver_semana(request.user),
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
    })


def _url_da_escala(semana_inicio, setor=None):
    destino = f"{reverse('tangerino:escala')}?inicio={semana_inicio.isoformat()}"
    if setor and str(setor).isdigit():
        destino += f"&setor={setor}"
    return destino


@login_required
@require_POST
def escala_avulsa_adicionar(request):
    """Põe na escala da semana uma pessoa que ainda não está no portal, só pelo nome (02/12/2026)."""
    if not escala_svc.pode_gerenciar(request.user):
        messages.error(request, 'Você não tem acesso para editar escalas.')
        return redirect('tangerino:escala')
    try:
        semana_inicio = escala_svc.monday_of(date.fromisoformat(request.POST['inicio']))
    except (KeyError, ValueError):
        messages.error(request, 'Semana inválida.')
        return redirect('tangerino:escala')
    filtro = (request.POST.get('setor') or '').strip()
    destino = _url_da_escala(semana_inicio, filtro)
    nome = ' '.join((request.POST.get('nome') or '').split())[:120]
    if len(nome) < 2:
        messages.error(request, 'Digite o nome da pessoa.')
        return redirect(destino)
    # O setor é o escolhido no formulário; precisa ser um que o gestor enxerga.
    validos = set(escala_svc.setores_para_filtro(request.user, acao='editar').values_list('id', flat=True))
    escolhido = (request.POST.get('setor_pessoa') or filtro or '').strip()
    setor_id = int(escolhido) if escolhido.isdigit() and int(escolhido) in validos else None
    if setor_id is None and len(validos) == 1:
        setor_id = next(iter(validos))
    if setor_id is None:
        messages.error(request, 'Escolha o setor (loja) da pessoa.')
        return redirect(destino)
    if Escala.objects.filter(colaborador__isnull=True, semana_inicio=semana_inicio, setor_id=setor_id,
                             nome_avulso__iexact=nome).exists():
        messages.info(request, f'{nome} já está na escala desta semana.')
        return redirect(destino)
    Escala.objects.create(nome_avulso=nome, setor_id=setor_id, semana_inicio=semana_inicio,
                          criado_por=request.user, atualizado_por=request.user)
    messages.success(request, f'{nome} entrou na escala da semana (sem cadastro no portal). Preencha os dias e salve.')
    return redirect(destino)


@login_required
@require_POST
def escala_avulsa_remover(request, pk):
    """Tira da semana uma pessoa sem cadastro (some com os dias dela)."""
    if not escala_svc.pode_gerenciar(request.user):
        messages.error(request, 'Você não tem acesso para editar escalas.')
        return redirect('tangerino:escala')
    obj = Escala.objects.filter(pk=pk, colaborador__isnull=True).first()
    if not obj or not escala_svc.avulsas_da_semana(request.user, obj.semana_inicio).filter(pk=pk).exists():
        messages.error(request, 'Pessoa não encontrada na sua escala.')
        return redirect('tangerino:escala')
    nome, semana = obj.nome, obj.semana_inicio
    obj.delete()
    messages.success(request, f'{nome} saiu da escala desta semana.')
    return redirect(_url_da_escala(semana, request.POST.get('setor')))


@login_required
@require_POST
def escala_avulsa_atrelar(request, pk):
    """Atrela a pessoa sem cadastro a um usuário PADRÃO do setor dela (03/12/2026).

    Pedido: "Quando o usuário não tiver cadastro, devo poder atrelar ele a qualquer usuário do portal
    (usuário PADRÃO, somente do setor dele)". Todas as semanas dela (mesmo nome e setor) passam para o
    cadastro do usuário; nada do que ele já tinha preenchido é apagado.
    """
    if not escala_svc.pode_gerenciar(request.user):
        messages.error(request, 'Você não tem acesso para editar escalas.')
        return redirect('tangerino:escala')
    obj = Escala.objects.filter(pk=pk, colaborador__isnull=True).select_related('setor').first()
    if not obj or not escala_svc.avulsas_da_semana(request.user, obj.semana_inicio).filter(pk=pk).exists():
        messages.error(request, 'Pessoa não encontrada na sua escala.')
        return redirect('tangerino:escala')
    destino = _url_da_escala(obj.semana_inicio, request.POST.get('setor'))
    uid = (request.POST.get('usuario') or '').strip()
    usuario = (escala_svc.usuarios_para_atrelar(request.user, obj.setor_id).filter(pk=int(uid)).first()
               if uid.isdigit() else None)
    if usuario is None:
        setor = obj.setor.name if obj.setor_id else 'do setor dela'
        messages.error(request, f'Escolha um usuário PADRÃO de {setor} para atrelar {obj.nome}.')
        return redirect(destino)
    nome = obj.nome
    semanas = escala_svc.atrelar_avulsa(obj, usuario, request.user)
    messages.success(request, f'{nome} foi atrelado(a) a {usuario.get_full_name() or usuario.username}: '
                              f'{semanas} semana(s) de escala passaram para o cadastro.')
    return redirect(destino)


@login_required
@require_POST
def escala_replicar(request):
    """Copia a escala da semana anterior para a semana escolhida (quem o gestor escala, no setor filtrado).

    Para cada pessoa que tem escala na semana anterior, a semana escolhida passa a ser igual:
    mesmos tipos de dia e horários, dia a dia (segunda → segunda...). Quem não tinha escala
    na semana anterior fica como está.
    """
    if not escala_svc.pode_gerenciar(request.user):
        messages.error(request, 'Você não tem acesso para editar escalas.')
        return redirect('tangerino:escala')
    try:
        semana_inicio = escala_svc.monday_of(date.fromisoformat(request.POST['inicio']))
    except (KeyError, ValueError):
        messages.error(request, 'Semana inválida.')
        return redirect('tangerino:escala')
    setor_id = (request.POST.get('setor') or '').strip()
    anterior = semana_inicio - timedelta(days=7)
    geridos = {c.id: c for c in escala_svc.colaboradores_geridos(request.user, setor_id=setor_id or None)}
    ids = list(geridos)
    copiadas, recusados = 0, []
    from . import escala_unificada as eu
    from . import modelos_escala
    modelos = modelos_escala.modelos_das_pessoas(ids)
    copiadas_de_modelo = []
    with transaction.atomic():
        for origem in (Escala.objects.filter(colaborador_id__in=ids, semana_inicio=anterior)
                       .prefetch_related('dias')):
            dias = [d for d in origem.dias.all() if d.preenchido]
            if not dias:
                continue
            pessoa, modelo = geridos[origem.colaborador_id], modelos.get(origem.colaborador_id)
            dias, carga = eu.dias_para_copiar(dias, pessoa.sector, modelo, semana_inicio)
            if erro := eu.erro_da_semana(carga, escala_svc.aceita_abaixo_da_carga(request.user, pessoa.sector_id)):
                recusados.append(f'{pessoa.full_name}: {erro}')
                continue
            meta = (carga['meta'] if carga else modelo.minutos_na_data(semana_inicio) if modelo
                    else modelos_escala.minutos_padrao())
            destino, criada = Escala.objects.get_or_create(
                colaborador_id=origem.colaborador_id, semana_inicio=semana_inicio,
                defaults={'criado_por': request.user, 'atualizado_por': request.user, 'meta_minutos': meta})
            if not criada:
                destino.atualizado_por = request.user
                destino.meta_minutos = meta
                destino.save(update_fields=['atualizado_por', 'atualizado_em', 'meta_minutos'])
            destino.dias.all().delete()
            EscalaDia.objects.bulk_create([EscalaDia(
                escala=destino, data=d.data + timedelta(days=7), entrada=d.entrada, saida_almoco=d.saida_almoco,
                volta_almoco=d.volta_almoco, saida=d.saida, folga=d.folga, feriado=d.feriado,
                observacao=d.observacao) for d in dias])
            copiadas += 1
            if origem.colaborador_id in modelos:
                copiadas_de_modelo.append(destino)
        # Pessoas sem cadastro da semana anterior vêm junto (mesmo nome e setor).
        for origem in escala_svc.avulsas_da_semana(request.user, anterior, setor_id or None).prefetch_related('dias'):
            dias, carga = eu.dias_para_copiar([d for d in origem.dias.all() if d.preenchido], origem.setor, None,
                                              semana_inicio)
            if erro := eu.erro_da_semana(carga, escala_svc.aceita_abaixo_da_carga(request.user, origem.setor_id)):
                recusados.append(f'{origem.nome}: {erro}')
                continue
            meta = carga['meta'] if carga else modelos_escala.minutos_padrao()
            destino = (Escala.objects.filter(colaborador__isnull=True, semana_inicio=semana_inicio,
                                             setor_id=origem.setor_id, nome_avulso__iexact=origem.nome_avulso)
                       .first())
            if destino:
                destino.atualizado_por = request.user
                destino.meta_minutos = meta
                destino.save(update_fields=['atualizado_por', 'atualizado_em', 'meta_minutos'])
            else:
                destino = Escala.objects.create(nome_avulso=origem.nome_avulso, setor_id=origem.setor_id,
                                                semana_inicio=semana_inicio, criado_por=request.user,
                                                atualizado_por=request.user,
                                                meta_minutos=meta)
            destino.dias.all().delete()
            EscalaDia.objects.bulk_create([EscalaDia(
                escala=destino, data=d.data + timedelta(days=7), entrada=d.entrada, saida_almoco=d.saida_almoco,
                volta_almoco=d.volta_almoco, saida=d.saida, folga=d.folga, feriado=d.feriado,
                observacao=d.observacao) for d in dias])
            copiadas += 1
    # A semana copiada também é conferida contra o modelo de cada pessoa (09/12/2026).
    avisados = 0
    for destino in copiadas_de_modelo:
        modelo = modelos[destino.colaborador_id]
        difs = modelos_escala.diferencas(modelo, modelos_escala.planos_da_escala(destino, semana_inicio))
        avisados += modelos_escala.registrar_pedido(destino.colaborador, semana_inicio, modelo, difs,
                                                    request.user) in ('novo', 'atualizado')
    if avisados:
        messages.info(request, f'{avisados} escala(s) copiadas ficaram diferentes do modelo: o Departamento Pessoal '
                               'foi avisado para ajustar na Sólides.')
    if recusados:
        messages.error(request, 'Não copiei quem ficaria fora da carga da loja (ES 40h, RJ e SP 42h): '
                                f'{_lista_curta(recusados)}.')
    if copiadas:
        messages.success(request, f'Escala da semana de {anterior:%d/%m} replicada para {copiadas} colaborador(es).')
    elif not recusados:
        messages.info(request, f'Ninguém desta lista tinha escala na semana de {anterior:%d/%m}: nada foi copiado.')
    destino_url = f"{reverse('tangerino:escala')}?inicio={semana_inicio.isoformat()}"
    if setor_id:
        destino_url += f"&setor={setor_id}"
    return redirect(destino_url)


@login_required
@require_POST
def escala_gestores(request):
    """Quem administra o ponto define quem mais gere todas as escalas."""
    if not e_gestor(request.user):
        messages.error(request, 'Apenas quem administra o ponto define os gestores '
                                'de escala.')
        return redirect('tangerino:escala')

    ids = [int(v) for v in request.POST.getlist('gestores') if v.isdigit()]
    EscalaConfig.get().gestores.set(User.objects.filter(id__in=ids))
    messages.success(request, 'Gestores de escala atualizados.')
    return redirect('tangerino:escala')


# ─── Modelos de escala ligados à Sólides (09/12/2026) ────────────────────────

_so_gestor_global = _exige('grupos', 'editar', rede=True)


@login_required
def escala_modelos_antigo(request):
    """/ponto/escala/modelos/ virou /ponto/escala/grupos/ (09/12/2026)."""
    from django.http import HttpResponsePermanentRedirect
    destino = reverse('tangerino:escala_grupos')
    if request.META.get('QUERY_STRING'):
        destino += '?' + request.META['QUERY_STRING']
    return HttpResponsePermanentRedirect(destino)


def _lojas_qs(lojas):
    from users.models import Sector
    from . import modelos_escala
    qs = Sector.objects.exclude(pk__in=modelos_escala.lojas_fechadas()).order_by('name')
    return qs if lojas == escala_svc.TODAS else qs.filter(pk__in=lojas)


@login_required
def escala_modelos(request):
    """Grupos de escala por loja (antes "modelos"), importação da Sólides e ligação automática das pessoas.

    Desde 11/12/2026: o gerente vê os grupos da loja dele (edita o que cada grupo liberar) e o consultor vê só
    o grupo em que está, sem editar.
    """
    from django.db.models import Count, Prefetch

    from . import modelos_escala
    from .models import ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa

    from . import aprovacao_escala

    ver = escala_svc.lojas_permitidas(request.user, 'grupos', 'ver')
    editar = escala_svc.lojas_permitidas(request.user, 'grupos', 'editar')
    # Grupos é a tela principal da escala (10/12/2026): o menu abre aqui; quem não vê grupos vai para a semana.
    meus = []
    if not ver and not editar and not aprovacao_escala.e_diretoria(request.user):
        meus = list(ModeloEscalaPessoa.objects.filter(colaborador=request.user, modelo__inativo=False)
                    .values_list('modelo_id', flat=True))
        if not meus:
            return redirect('tangerino:escala')
    # O calendário mostra a semana de verdade de cada um, a mesma da /ponto/escala/ (14/12/2026).
    from django.db.models import Q

    from . import escala_unificada as eu
    loja = (request.GET.get('loja') or '').strip()
    desde = escala_svc.monday_of(timezone.localdate() - timedelta(days=190 if loja.isdigit() else 62))
    if ver == escala_svc.TODAS:
        com_semana = Escala.objects.filter(semana_inicio__gte=desde).values_list('colaborador__sector_id', 'setor_id')
        lojas = list(_lojas_qs(ver).filter(Q(grupos_escala__isnull=False) | Q(pk__in={x for par in com_semana for x in par if x}))
                     .distinct())
    else:
        lojas = list(_lojas_qs(ver))
    qs = ModeloEscala.objects.select_related('setor').annotate(n_pessoas=Count('pessoas')).prefetch_related(
        Prefetch('dias', queryset=ModeloEscalaDia.objects.order_by('dia_semana')),
        Prefetch('pessoas', queryset=ModeloEscalaPessoa.objects.select_related('colaborador')))
    if meus:  # consultor: só o grupo dele
        qs = qs.filter(pk__in=meus)
    elif ver != escala_svc.TODAS:
        qs = qs.filter(setor_id__in=ver)
    fechadas = modelos_escala.lojas_fechadas()
    qs = qs.exclude(setor_id__in=fechadas)
    if not loja and not meus and len(lojas) == 1:  # quem só tem uma loja já abre nela
        loja = str(lojas[0].pk)
    if loja == 'moldes' and ver == escala_svc.TODAS:
        qs = qs.filter(setor__isnull=True)
    elif loja.isdigit():
        qs = qs.filter(setor_id=int(loja))
    modelos = list(qs.order_by('inativo', 'setor__name', 'nome'))
    for m in modelos:
        m.resumo = modelos_escala.resumo_semana(m)
        m.semana = [modelos_escala.celula_curta(m, d) for d in range(7)]
        # Revezamento (10/12/2026): uma linha por semana, com a carga de cada uma.
        m.semanas_rev = ([{'n': n, 'horas': m.minutos_da_semana(n) / 60,
                           'dias': [modelos_escala.celula_curta(m, d, n) for d in range(7)]}
                          for n in range(1, m.n_semanas + 1)] if m.n_semanas > 1 else [])
        mudou = modelos_escala.mudou_de_loja(m) if m.setor_id else set()
        m.membros = [{'nome': x.colaborador.get_full_name() or x.colaborador.username,
                      'mudou': x.colaborador_id in mudou} for x in m.pessoas.all()]
        m.n_mudou = len(mudou)
        m.pode_editar = editar == escala_svc.TODAS or (m.setor_id in editar if m.setor_id else False)
        # Gerente da loja: entra no grupo para mexer só no que foi liberado (11/12/2026).
        m.partes_gerente = set() if (m.pode_editar or meus) else escala_svc.partes_editaveis(request.user, m)
        for p in m.membros:
            partes = p['nome'].split()
            p['ini'] = ((partes[0][:1] + (partes[-1][:1] if len(partes) > 1 else '')) if partes else '?').upper()
        m.exigida, m.uf = modelos_escala.carga_exigida(m.setor)
        m.erros_carga = modelos_escala.erros_da_carga(m)  # nem mais, nem menos, semana a semana (14/12/2026)
    # Placar do topo e, com uma loja escolhida, quanto da equipe dela já está em grupo.
    ativos = [m for m in modelos if not m.inativo]
    placar = {'grupos': len(ativos), 'pessoas': sum(m.n_pessoas for m in ativos),
              'mudou': sum(m.n_mudou for m in ativos)}
    # A lista por loja: cada loja é uma linha que abre nos grupos dela (14/12/2026, "simplifique mais essa visão").
    por_loja = []
    for m in modelos:
        if not por_loja or por_loja[-1]['setor_id'] != m.setor_id or por_loja[-1]['inativos'] != m.inativo:
            por_loja.append({'setor_id': m.setor_id, 'setor': m.setor, 'inativos': m.inativo, 'grupos': [],
                             'pessoas': 0, 'fora': 0, 'pendentes': 0})
        b = por_loja[-1]
        b['grupos'].append(m)
        b['pessoas'] += m.n_pessoas
        b['fora'] += bool(m.erros_carga and not m.inativo)
        b['pendentes'] += bool(m.setor_id and not m.inativo and m.aprovacao == ModeloEscala.PENDENTE)
    from . import feriados as _feriados
    ano = timezone.localdate().year
    uf_loja = next((m.uf for m in modelos if m.uf), '') if (loja.isdigit() or meus) else ''
    lista_feriados = [f for a in (ano - 1, ano, ano + 1, ano + 2)
                      for f in _feriados.com_nome(a, (uf_loja,) if uf_loja else ('ES', 'RJ', 'SP'))]
    equipe = None
    if loja.isdigit() and not meus:
        elegiveis = list(modelos_escala.pessoas_elegiveis(int(loja)))
        em_grupo = set(ModeloEscalaPessoa.objects.filter(
            colaborador_id__in=[u.pk for u in elegiveis], modelo__setor_id=int(loja), modelo__inativo=False)
            .values_list('colaborador_id', flat=True))
        faltam = [u for u in elegiveis if u.pk not in em_grupo]
        equipe = {'total': len(elegiveis), 'em_grupo': len(em_grupo), 'faltam': faltam[:12], 'n_faltam': len(faltam),
                  'pct': round(100 * len(em_grupo) / len(elegiveis)) if elegiveis else 0,
                  'loja': next((l for l in lojas if str(l.pk) == loja), None)}
    # Lojas sem escala e a escala unida dos grupos de cada loja (11/12/2026).
    sem_escala = modelos_escala.lojas_sem_escala(ver) if not loja else None
    if sem_escala:
        for x in sem_escala['sem']:
            x['pode_criar'] = editar == escala_svc.TODAS or x['loja'].pk in (editar or ())
    if meus or loja == 'moldes':
        lojas_sem_grupo = None
    elif loja.isdigit():
        lojas_sem_grupo = [int(loja)] if ver == escala_svc.TODAS or int(loja) in ver else []
    else:
        lojas_sem_grupo = 'TODAS' if ver == escala_svc.TODAS else list(ver)
    unida = eu.com_a_semana(modelos_escala.dados_visao_unida(modelos), modelos, lojas_sem_grupo, desde)
    if equipe and equipe['n_faltam'] and equipe['loja']:
        equipe['pode_montar'] = ((editar == escala_svc.TODAS or int(loja) in (editar or ()))
                                 and bool(modelos_escala.carga_exigida(equipe['loja'])[0]))
    contexto = {'aba': 'escala', 'e_gestor': e_gestor(request.user), 'modelos': modelos, 'so_meu': bool(meus),
                'sem_escala': sem_escala, 'visao_unida': unida, 'calendario_desde': desde.isoformat(),
                'pode_ver_semana': escala_svc.pode_ver_semana(request.user),
                'loja_unida': loja if loja.isdigit() else (str(modelos[0].setor_id) if meus and modelos else ''),
                'por_loja': por_loja, 'fora_da_carga': [m for m in ativos if m.erros_carga],
                'feriados': lista_feriados,
                'fechadas': list(_lojas_fechadas_qs()) if modelos_escala.e_superadmin(request.user) else [],
                'hoje_iso': timezone.localdate().isoformat(),
                'lojas': lojas, 'loja': loja, 'na_rede': editar == escala_svc.TODAS,
                'placar': placar, 'equipe': equipe,
                'pode_criar': bool(editar), 'lojas_copiar': list(_lojas_qs(editar)) if editar else [],
                'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
                'integracao_ativa': integracao_ativa(), 'setor_dp': modelos_escala.setor_dp(),
                'gravacao_ligada': modelos_escala.gravacao_ligada(), 'pode_gravar': modelos_escala.pode_gravar(request.user),
                'e_superadmin': modelos_escala.e_superadmin(request.user),
                'e_diretoria': aprovacao_escala.e_diretoria(request.user),
                'n_para_aprovar': aprovacao_escala.pendentes().count() if aprovacao_escala.e_diretoria(request.user) else 0}
    if request.GET.get('importar'):
        try:
            ja = set(ModeloEscala.objects.exclude(tangerino_id=None).values_list('tangerino_id', flat=True))
            contexto['solides'] = [{'id': e['id'], 'nome': e.get('name') or '', 'inativa': bool(e.get('inactive')),
                                    'ja': e['id'] in ja,
                                    'dias': len(e.get('workScheduleTimetableList') or [])}
                                   for e in modelos_escala.escalas_da_solides()]
        except TangerinoError as exc:
            messages.error(request, f'Não consegui ler as escalas da Sólides: {exc}')
    return render(request, 'tangerino/escala_modelos.html', contexto)


@login_required
@require_POST
def escala_grupos_montar(request):
    """Põe em grupo quem já tem a semana montada na /ponto/escala/ e está sem grupo na loja (14/12/2026)."""
    from . import escala_unificada as eu
    loja = (request.POST.get('loja') or '').strip()
    if not loja.isdigit() or not escala_svc.pode(request.user, 'grupos', 'editar', int(loja)):
        messages.error(request, 'Você não edita os grupos desta loja.')
        return redirect('tangerino:escala_grupos')
    feito = eu.montar_grupos([int(loja)], autor=request.user, aplicar=True)
    grupos = [g for l in feito for g in l['grupos']]
    ficaram = [f'{nome} ({motivo})' for l in feito for nome, motivo in l['ficaram']]
    if grupos:
        novos = sum(1 for g in grupos if not g['ja_existe'])
        messages.success(request, f'{sum(len(g["pessoas"]) for g in grupos)} pessoa(s) entraram em grupo pela escala '
                                  f'da semana; {novos} grupo(s) novo(s) aguardam a aprovação da Diretoria.')
    if ficaram:
        messages.warning(request, f'Ficaram sem grupo: {_lista_curta(ficaram)}. Corrija a escala da semana delas.')
    if not grupos and not ficaram:
        messages.info(request, 'Ninguém sem grupo nesta loja tem a semana montada na escala.')
    return redirect(f"{reverse('tangerino:escala_grupos')}?loja={loja}")


@login_required
def escala_grupos_aprovacao(request):
    """Aprovação da escala dos grupos pela Diretoria (10/12/2026). Para quem não é da Diretoria, a tela não existe."""
    from django.http import Http404

    from . import aprovacao_escala as apr
    from . import modelos_escala
    from .models import ModeloEscala

    if not apr.e_diretoria(request.user):
        raise Http404
    if request.method == 'POST':
        p = request.POST
        acao = p.get('acao')
        if acao == 'aprovar_marcados':
            ids = [int(v) for v in p.getlist('marcados') if v.isdigit()]
            n = 0
            for m in apr.pendentes().filter(pk__in=ids).select_related('setor'):
                apr.decidir(m, request.user, True)
                n += 1
            (messages.success if n else messages.error)(
                request, f'{n} grupo(s) aprovado(s).' if n else 'Marque ao menos um grupo para aprovar.')
        elif acao in ('aprovar', 'recusar'):
            m = get_object_or_404(ModeloEscala.objects.select_related('setor'), pk=p.get('grupo') or 0)
            try:
                apr.decidir(m, request.user, acao == 'aprovar', p.get('motivo') or '')
            except apr.AprovacaoInvalida as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, f'Escala do grupo "{m.nome}" ' + ('aprovada.' if acao == 'aprovar'
                                                                              else 'recusada; quem montou foi avisado.'))
        return redirect('tangerino:escala_grupos_aprovacao')

    def preparar(qs, limite=None):
        qs = (qs.select_related('setor', 'criado_por', 'atualizado_por', 'aprovacao_por')
              .prefetch_related('dias').annotate(n_pessoas=Count('pessoas')))
        itens = list(qs[:limite] if limite else qs)
        for m in itens:
            m.semanas_rev = [{'n': n, 'horas': m.minutos_da_semana(n) / 60,
                              'dias': [modelos_escala.celula_curta(m, d, n) for d in range(7)]}
                             for n in range(1, m.n_semanas + 1)]
            m.exigida, m.uf = modelos_escala.carga_exigida(m.setor)
            m.erros_carga = modelos_escala.erros_da_carga(m)
            m.fora_da_carga = bool(m.erros_carga)
        return itens

    pendentes = preparar(apr.pendentes().order_by('setor__name', 'nome'))
    decididos = preparar(ModeloEscala.objects.exclude(aprovacao=ModeloEscala.PENDENTE).exclude(aprovacao_em=None)
                         .order_by('-aprovacao_em'), 20)
    return render(request, 'tangerino/escala_grupos_aprovacao.html', {
        'aba': 'escala', 'e_gestor': e_gestor(request.user), 'pendentes': pendentes, 'decididos': decididos,
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user)})


@_so_gestor_global
@require_POST
def escala_modelos_importar(request):
    """Importa da Sólides as escalas marcadas (cria o modelo ou atualiza o que já veio de lá)."""
    from . import modelos_escala
    ids = {int(v) for v in request.POST.getlist('escala') if v.isdigit()}
    if not ids:
        messages.error(request, 'Marque ao menos uma escala da Sólides.')
        return redirect(f"{reverse('tangerino:escala_modelos')}?importar=1")
    try:
        escalas = [e for e in modelos_escala.escalas_da_solides() if e['id'] in ids]
    except TangerinoError as exc:
        messages.error(request, f'Não consegui ler as escalas da Sólides: {exc}')
        return redirect('tangerino:escala_modelos')
    novos = atualizados = 0
    for e in escalas:
        _, criado = modelos_escala.importar_da_solides(e, request.user)
        novos += criado
        atualizados += not criado
    messages.success(request, f'Da Sólides: {novos} modelo(s) novo(s) e {atualizados} atualizado(s).')
    return redirect('tangerino:escala_modelos')


@_so_gestor_global
@require_POST
def escala_modelos_pessoas_solides(request):
    """Põe cada pessoa no modelo da escala que ela tem hoje na Sólides."""
    from . import modelos_escala
    try:
        sem_carga = []
        ligados = modelos_escala.pessoas_pela_solides(request.user, so_sem_modelo=request.POST.get('todos') != '1',
                                                      sem_carga=sem_carga)
    except TangerinoError as exc:
        messages.error(request, f'Não consegui ler os funcionários da Sólides: {exc}')
        return redirect('tangerino:escala_modelos')
    messages.success(request, f'{ligados} pessoa(s) ligada(s) ao modelo da escala que têm na Sólides.')
    if sem_carga:
        messages.warning(request, f'{len(sem_carga)} pessoa(s) ficaram sem grupo porque a escala delas na Sólides não '
                                  f'tem a carga exigida da loja: {", ".join(sem_carga[:15])}'
                                  f'{"…" if len(sem_carga) > 15 else "."}')
    return redirect('tangerino:escala_modelos')


def _mes_do_ciclo(ciclo):
    """'AAAA-MM' do mês cuja 1ª semana começa na segunda ``ciclo`` (a semana que tem o dia 1)."""
    from datetime import timedelta as _td
    fim = ciclo + _td(days=6)
    return f'{fim.year:04d}-{fim.month:02d}'


def _segunda_do_mes(valor):
    """'AAAA-MM' → a segunda-feira da semana que tem o dia 1 (a semana 1 do revezamento). None se inválido."""
    from datetime import timedelta as _td
    m = re.fullmatch(r'(\d{4})-(\d{2})', (valor or '').strip())
    if not m or not 1 <= int(m.group(2)) <= 12:
        return None
    primeiro = date(int(m.group(1)), int(m.group(2)), 1)
    return primeiro - _td(days=primeiro.weekday())


def _opcoes_de_mes(atual):
    """Do mês passado até 12 meses à frente (e o mês do grupo, se estiver fora): [{'valor', 'rotulo', 'segunda'}]."""
    meses_pt = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
                'outubro', 'novembro', 'dezembro']
    hoje = timezone.localdate()
    a, m = hoje.year, hoje.month - 1
    if m == 0:
        a, m = a - 1, 12
    valores = []
    for _ in range(14):
        valores.append(f'{a:04d}-{m:02d}')
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    if atual and atual not in valores:
        valores = sorted(valores + [atual])
    return [{'valor': v, 'rotulo': f'{meses_pt[int(v[5:]) - 1]}/{v[:4]}', 'segunda': _segunda_do_mes(v)}
            for v in valores]


@login_required
def escala_modelo_form(request, pk=None):
    """Criar ou editar um grupo da loja: os 7 dias (até 3 turnos e o intervalo, como na Sólides), as opções e as pessoas.

    Desde 11/12/2026 o gerente da loja também entra, para mexer só no que o grupo liberou para ele
    (``escala.partes_editaveis``); criar grupo continua de quem edita os grupos da loja.
    """
    from . import modelos_escala
    from .models import ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa

    editar = escala_svc.lojas_permitidas(request.user, 'grupos', 'editar')
    na_rede = editar == escala_svc.TODAS
    modelo = get_object_or_404(ModeloEscala, pk=pk) if pk else ModeloEscala()
    partes = (escala_svc.partes_editaveis(request.user, modelo) if modelo.pk
              else ({'tudo', *escala_svc.PARTES_DO_GRUPO} if editar else set()))
    if not partes:
        if modelo.pk and escala_svc.pode(request.user, 'grupos', 'ver', modelo.setor_id):
            messages.error(request, 'Este grupo não tem nada liberado para você editar. Fale com o coordenador.')
            return redirect(f"{reverse('tangerino:escala_grupos')}?loja={modelo.setor_id}")
        if modelo.pk and editar:
            messages.error(request, 'Este grupo é de uma loja que você não pode editar.')
            return redirect('tangerino:escala_grupos')
        messages.error(request, 'Você não tem acesso a esta parte da escala. Peça ao SUPERADMIN.')
        return redirect('tangerino:escala')
    tudo = 'tudo' in partes
    if not modelo.pk:
        modelo.semanas = 4  # grupo novo nasce com 4 semanas (11/12/2026); dá para trocar
    # A loja do grupo: a do POST, a da URL (?loja=) ou a que ele já tem. Molde sem loja só para quem edita a rede.
    bruto = (request.POST.get('setor') if request.method == 'POST' else request.GET.get('loja', '')) or ''
    if request.method != 'POST' and modelo.pk:
        bruto = str(modelo.setor_id or '')
    setor_id = int(bruto) if str(bruto).isdigit() else None
    if setor_id is not None and not (na_rede or setor_id in editar):
        setor_id = None
    if setor_id in modelos_escala.lojas_fechadas():  # loja que não existe mais
        setor_id = None
    if not tudo:  # o gerente não troca a loja do grupo
        setor_id = modelo.setor_id
    lojas_editaveis = list(_lojas_qs(editar)) if tudo else [modelo.setor]
    pessoas_disponiveis = list(modelos_escala.pessoas_elegiveis(setor_id))
    if modelo.pk:  # quem já está no grupo continua na lista (para poder tirar), mesmo que tenha mudado de loja
        ja = [x.colaborador for x in modelo.pessoas.select_related('colaborador__sector')]
        vistos = {u.pk for u in pessoas_disponiveis}
        pessoas_disponiveis += [u for u in ja if u.pk not in vistos]
    if request.method == 'POST':
        p = request.POST
        antes_assinatura = modelos_escala.assinatura(modelo) if modelo.pk else None
        tangerino_antes = modelo.tangerino_id
        setor_antes = modelo.setor_id
        # Para a carga exigida: só o que já estava assim, e não foi mexido, passa fora dela.
        horarios_antes = (modelos_escala.horarios_do_grupo(modelo), modelo.inativo) if modelo.pk else None
        modelo.setor_id = setor_id
        if tudo:
            modelo.nome = ' '.join((p.get('nome') or '').split())[:120]
            modelo.descricao = (p.get('descricao') or '').strip()[:300]
            tid = (p.get('tangerino_id') or '').strip()
            # Trocar a ligação com a Sólides é do envio (DP/liberação "Envio para a Sólides"); quem só edita o grupo
            # da loja mantém a que está (09/12/2026).
            lojas_solides = escala_svc.lojas_permitidas(request.user, 'solides', 'editar')
            if lojas_solides == escala_svc.TODAS or (setor_id is not None and setor_id in lojas_solides):
                modelo.tangerino_id = int(tid) if tid.isdigit() else None
            for campo in ('padrao_empresa', 'ignorar_feriado', 'intervalo_pre_assinalado', 'intrajornada_na_folha',
                          'inativo', 'gerente_horarios', 'gerente_pessoas'):
                setattr(modelo, campo, p.get(campo) == 'on')
            cor = (p.get('cor') or '').strip().upper()
            if cor in modelos_escala.PALETA:
                modelo.cor = cor
            elif not modelo.cor:
                modelo.cor = modelos_escala.cor_livre(setor_id, modelo.pk)
        if 'horarios' in partes:
            # Revezamento (10/12/2026): até 4 semanas. Desde 11/12/2026 escolhe-se o mês: a semana 1 é a que tem
            # o dia 1. Mês que não mudou mantém o início que o grupo já tinha (não desloca o revezamento).
            bruto_semanas = (p.get('semanas') or '1').strip()
            modelo.semanas = max(1, min(int(bruto_semanas) if bruto_semanas.isdigit() else 1,
                                        ModeloEscala.MAX_SEMANAS))
            ciclo = modelo.ciclo_inicio
            mes = _segunda_do_mes(p.get('mes'))
            if mes and ((p.get('mes') or '').strip() != (p.get('mes_antes') or '').strip() or ciclo is None):
                ciclo = mes
            elif not mes and (p.get('ciclo_inicio') or '').strip():
                try:
                    ciclo = date.fromisoformat(p.get('ciclo_inicio').strip())
                except ValueError:
                    pass
            if modelo.semanas > 1 and ciclo is None:
                ciclo = _segunda_do_mes(timezone.localdate().strftime('%Y-%m'))
            modelo.ciclo_inicio = (ciclo - timedelta(days=ciclo.weekday())) if ciclo else None
        modelo.atualizado_por = request.user
        erros = [] if modelo.nome else ['Dê um nome ao grupo.']
        if setor_id is None and not (na_rede and modelo.pk and modelo.origem == 'solides'):
            erros.append('Escolha a loja do grupo.')
        if not erros:
            novo = modelo.pk is None
            if novo:
                modelo.criado_por = request.user
            with transaction.atomic():
                modelo.save()
                erros = modelos_escala.salvar_dias(modelo, p) if 'horarios' in partes else []
                gravado = ModeloEscala.objects.select_related('setor').prefetch_related('dias').get(pk=modelo.pk)
                fora = [] if modelo.inativo else modelos_escala.erros_da_carga(gravado)
                intocado = (not novo and setor_antes == modelo.setor_id and not horarios_antes[1]
                            and modelos_escala.horarios_do_grupo(gravado) == horarios_antes[0])
                if not erros and fora and not intocado:
                    exigida, uf = modelos_escala.carga_exigida(gravado.setor)
                    erros = [f'Não salvei: loja do {uf} trabalha {exigida}h por semana, nem mais e nem menos. '
                             + '; '.join(fora) + '.']
                if erros:
                    transaction.set_rollback(True)
                else:
                    if modelos_escala.desligar_se_mudou(modelo, antes_assinatura, tangerino_antes, request.user):
                        messages.warning(request, 'Os horários mudaram: este grupo deixou de estar ligado à escala '
                                                  f'#{tangerino_antes} da Sólides. Crie ou religue a escala dele lá.')
                    from . import aprovacao_escala
                    reaberto = (not novo and aprovacao_escala.reabrir_se_preciso(modelo, antes_assinatura, setor_antes))
                    if novo or reaberto:
                        messages.info(request, f'A escala do grupo "{modelo.nome}" foi para a aprovação da Diretoria. '
                                               'Enquanto isso ela já vale na escala da semana, mas não vai para a Sólides.')
            if not erros:
                permitidos = {u.id for u in pessoas_disponiveis} if 'pessoas' in partes else set()
                escolhidos = {int(v) for v in p.getlist('pessoas') if v.isdigit()} & permitidos
                # Só tira quem aparecia na lista: gente ligada por fora dela (pela Sólides) fica.
                (ModeloEscalaPessoa.objects.filter(modelo=modelo, colaborador_id__in=permitidos)
                 .exclude(colaborador_id__in=escolhidos).delete())
                for uid in escolhidos:
                    ModeloEscalaPessoa.objects.update_or_create(colaborador_id=uid, defaults={
                        'modelo': modelo, 'definido_por': request.user})
                n_pessoas = len(escolhidos) if 'pessoas' in partes else modelo.pessoas.count()
                messages.success(request, f'Grupo "{modelo.nome}" salvo com {n_pessoas} pessoa(s).')
                if fora:
                    messages.warning(request, 'Este grupo continua fora da carga exigida: ' + '; '.join(fora)
                                              + '. Corrija os horários.')
                destino = reverse('tangerino:escala_grupos')
                return redirect(f'{destino}?loja={modelo.setor_id}' if modelo.setor_id else destino)
            if novo:
                modelo.pk = None
        for e in erros:
            messages.error(request, e)
        semanas_form = [{'n': n, 'pre': modelos_escala.prefixo_da_semana(n),
                         'dias': _dias_do_post(p, modelos_escala.prefixo_da_semana(n))}
                        for n in range(1, ModeloEscala.MAX_SEMANAS + 1)]
        escolhidos = {int(v) for v in p.getlist('pessoas') if v.isdigit()}
    else:
        semanas_form = []
        for n in range(1, ModeloEscala.MAX_SEMANAS + 1):
            # Semana do revezamento ainda não usada nasce igual à semana 1 (é só marcar as folgas diferentes).
            fonte = n if (modelo.pk and n <= modelo.n_semanas) else 1
            por_dia = modelo.dias_por_semana(fonte) if modelo.pk else {}
            dias_form = []
            for dia, nome in ModeloEscalaDia.DIAS:
                x = por_dia.get(dia)
                dias_form.append({'dia': dia, 'nome': nome,
                                  'folga': (x.folga or not x.turnos()) if x else bool(modelo.pk),
                                  'feriado': bool(x and x.feriado),
                                  **{c: (getattr(x, c) if x else None) for c in (
                                      'entrada1', 'saida1', 'entrada2', 'saida2', 'entrada3', 'saida3',
                                      'intervalo_inicio', 'intervalo_fim')},
                                  'pre_1_2': bool(x and x.pre_assinalado_1_2),
                                  'pre_2_3': bool(x and x.pre_assinalado_2_3)})
            semanas_form.append({'n': n, 'pre': modelos_escala.prefixo_da_semana(n), 'dias': dias_form})
        escolhidos = set(modelo.pessoas.values_list('colaborador_id', flat=True)) if modelo.pk else set()
    outros = dict(ModeloEscalaPessoa.objects.exclude(modelo_id=modelo.pk).values_list('colaborador_id', 'modelo__nome'))
    pessoas = [{'u': u, 'marcado': u.id in escolhidos, 'outro': outros.get(u.id, ''),
                'setor': u.sector.name if u.sector_id else ''} for u in pessoas_disponiveis]
    try:
        escalas_solides = [{'id': e['id'], 'nome': e.get('name') or ''} for e in modelos_escala.escalas_da_solides()]
    except TangerinoError:
        escalas_solides = []
    # A escala ligada aparece sempre (a lista da Sólides pode vir sem ela): salvar não desliga sem querer.
    if modelo.tangerino_id and not any(e['id'] == modelo.tangerino_id for e in escalas_solides):
        escalas_solides.insert(0, {'id': modelo.tangerino_id, 'nome': 'Escala ligada'})
    lojas_solides = escala_svc.lojas_permitidas(request.user, 'solides', 'editar')
    pode_ligar = lojas_solides == escala_svc.TODAS or (setor_id is not None and setor_id in lojas_solides)
    from datetime import timedelta as _td
    hoje = timezone.localdate()
    if request.method == 'POST' and _segunda_do_mes(request.POST.get('mes')):
        mes_atual = request.POST.get('mes').strip()
    elif modelo.ciclo_inicio and modelo.n_semanas > 1:
        mes_atual = _mes_do_ciclo(modelo.ciclo_inicio)
    else:
        mes_atual = hoje.strftime('%Y-%m')
    envios = list(modelo.envios_solides.select_related('colaborador', 'autor')[:30]) if modelo.pk else []
    com_solides = (modelo.pessoas.exclude(colaborador__tangerino_employee_id=None).count() if modelo.pk else 0)
    mudou = modelos_escala.mudou_de_loja(modelo) if modelo.pk else set()
    for x in pessoas:
        x['mudou'] = x['u'].id in mudou
    from . import alertas_escala as _al
    horarios = _al.horarios_das_lojas([x.pk for x in lojas_editaveis])
    horarios_json = json.dumps({str(k): {'tipo': v['tipo'], 'dias': {
        str(i): ([f.strftime('%H:%M') for f in faixa] if faixa else None) for i, faixa in v['dias'].items()}}
        for k, v in horarios.items()})
    # Carga exigida de cada loja (10/12/2026): ES 40h, RJ e SP 42h — o formulário monta a semana sozinho.
    cargas = {}
    for loja_ in lojas_editaveis:
        h_, uf_ = modelos_escala.carga_exigida(loja_)
        if h_:
            cargas[str(loja_.pk)] = {'horas': h_, 'uf': uf_}
    return render(request, 'tangerino/escala_modelo_form.html', {
        'paleta': modelos_escala.PALETA, 'horarios_json': horarios_json, 'cargas_json': json.dumps(cargas),
        'cor_atual': (request.POST.get('cor') if request.method == 'POST' and request.POST.get('cor')
                      in modelos_escala.PALETA else (modelo.cor or modelos_escala.cor_livre(setor_id, modelo.pk))),
        'lojas_editaveis': lojas_editaveis, 'setor_id': setor_id, 'na_rede': na_rede,
        'gravacao_ligada': modelos_escala.gravacao_ligada(),
        'pode_gravar': modelos_escala.pode_gravar(request.user, modelo.setor_id), 'pode_ligar': pode_ligar,
        'envios': envios, 'com_solides': com_solides, 'hoje': hoje,
        'proxima_segunda': hoje + _td(days=7 - hoje.weekday()),
        'aba': 'escala', 'e_gestor': e_gestor(request.user), 'modelo': modelo,
        'semanas_form': semanas_form, 'dias_form': semanas_form[0]['dias'],
        'opcoes_semanas': range(1, ModeloEscala.MAX_SEMANAS + 1),
        'ciclo_inicio': modelo.ciclo_inicio or (hoje - _td(days=hoje.weekday())),
        'mes_atual': mes_atual, 'opcoes_mes': _opcoes_de_mes(mes_atual),
        'partes': partes, 'tudo': tudo, 'edita_horarios': 'horarios' in partes, 'edita_pessoas': 'pessoas' in partes,
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
        'pessoas': pessoas, 'escalas_solides': escalas_solides, 'setor_dp': modelos_escala.setor_dp(),
    })


@_exige('grupos', 'ver')
@require_POST
def escala_modelos_solides_chave(request):
    """SUPERADMIN liga/desliga a gravação dos modelos de escala na Sólides."""
    from . import modelos_escala
    if not modelos_escala.e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN liga a gravação na Sólides.')
        return redirect('tangerino:escala_modelos')
    cfg = ConfiguracaoTangerino.get()
    cfg.escala_solides_ativo = request.POST.get('ligar') == '1'
    cfg.atualizado_por = request.user
    cfg.save(update_fields=['escala_solides_ativo', 'atualizado_por', 'atualizado_em'])
    messages.success(request, 'Gravação na Sólides ligada.' if cfg.escala_solides_ativo
                     else 'Gravação na Sólides desligada.')
    return redirect('tangerino:escala_modelos')


@_exige('solides', 'editar')
@require_POST
def escala_modelo_criar_solides(request, pk):
    """Cria na Sólides a escala do modelo (só modelo sem escala ligada)."""
    from . import modelos_escala
    from .models import ModeloEscala
    modelo = get_object_or_404(ModeloEscala, pk=pk)
    ok_, msg = modelos_escala.criar_na_solides(modelo, request.user)
    (messages.success if ok_ else messages.error)(request, msg)
    return redirect('tangerino:escala_modelo_editar', pk=modelo.pk)


@_exige('solides', 'editar')
@require_POST
def escala_modelo_trocar_solides(request, pk):
    """Passa as pessoas do modelo para a escala dele na Sólides a partir da data escolhida."""
    from . import modelos_escala
    from .models import ModeloEscala
    modelo = get_object_or_404(ModeloEscala, pk=pk)
    inicio = parse_date(request.POST.get('inicio') or '')
    if not inicio:
        messages.error(request, 'Escolha a data a partir da qual vale a escala.')
        return redirect('tangerino:escala_modelo_editar', pk=modelo.pk)
    trocadas, puladas, erros = modelos_escala.trocar_na_solides(modelo, inicio, request.user)
    if trocadas:
        messages.success(request, f'{trocadas} pessoa(s) passaram para a escala na Sólides a partir de {inicio:%d/%m/%Y}.')
    if puladas:
        messages.info(request, f'{puladas} pessoa(s) ficaram como estavam (já nessa escala ou sem cadastro na Sólides).')
    for e in erros[:10]:
        messages.error(request, e)
    return redirect('tangerino:escala_modelo_editar', pk=modelo.pk)


@_exige('grupos', 'editar')
@require_POST
def escala_grupo_copiar(request, pk):
    """Copia o grupo (horários, folgas e opções; sem as pessoas) para as lojas escolhidas."""
    from . import modelos_escala
    from .models import ModeloEscala
    modelo = get_object_or_404(ModeloEscala, pk=pk)
    editar = escala_svc.lojas_permitidas(request.user, 'grupos', 'editar')
    ids = {int(v) for v in request.POST.getlist('lojas') if v.isdigit()}
    if editar != escala_svc.TODAS:
        fora = ids - set(editar)
        if fora or (modelo.setor_id not in editar):
            messages.error(request, 'Você só copia grupos entre lojas que pode editar.')
            return redirect('tangerino:escala_grupos')
    if not ids:
        messages.error(request, 'Escolha ao menos uma loja.')
        return redirect('tangerino:escala_grupos')
    sem_carga = []
    criados, pulados = modelos_escala.copiar_para_lojas(modelo, ids - modelos_escala.lojas_fechadas(), request.user,
                                                        sem_carga=sem_carga)
    if criados:
        messages.success(request, f'Grupo "{modelo.nome}" copiado para {len(criados)} loja(s). '
                                  'Agora ponha as pessoas de cada loja.')
    if pulados:
        messages.info(request, 'Já tinham um grupo com este nome (ficaram como estavam): ' + ', '.join(pulados) + '.')
    if sem_carga:
        messages.error(request, 'Não copiei para ' + ', '.join(sem_carga) + ': a carga deste grupo não é a exigida lá '
                                '(ES 40h; RJ e SP 42h).')
    destino = reverse('tangerino:escala_grupos')
    return redirect(f'{destino}?loja={modelo.setor_id}' if modelo.setor_id else destino)


@_exige('grupos', 'editar')
@require_POST
def escala_grupo_excluir(request, pk):
    """Exclui o grupo de vez (31/12/2026). Só quem edita o grupo inteiro; o gerente com parte liberada não.

    Saem os horários do grupo e a ligação das pessoas com ele. As semanas já salvas na escala, os pedidos ao DP e os
    envios para a Sólides ficam. Nada muda na Sólides (a API dela não apaga escala).
    """
    from . import modelos_escala
    from .models import ModeloEscala
    destino = reverse('tangerino:escala_grupos')
    loja = (request.POST.get('loja') or '').strip()
    if loja.isdigit() or loja == 'moldes':
        destino += f'?loja={loja}'
    modelo = ModeloEscala.objects.filter(pk=pk).select_related('setor').first()
    if modelo is None:
        messages.info(request, 'Este grupo já foi excluído.')
        return redirect(destino)
    editar = escala_svc.lojas_permitidas(request.user, 'grupos', 'editar')
    if editar != escala_svc.TODAS and modelo.setor_id not in editar:
        messages.error(request, 'Este grupo é de uma loja que você não pode editar.')
        return redirect('tangerino:escala_grupos')
    nome, na_solides = modelo.nome, modelo.tangerino_id
    pessoas = [p.colaborador.get_full_name() or p.colaborador.username
               for p in modelo.pessoas.select_related('colaborador')]
    # Fica no registro do servidor o bastante para refazer o grupo, se foi engano.
    logger.warning('Escala: grupo %s "%s" (loja %s) excluído por %s. Horários: %s. Pessoas: %s', modelo.pk, nome,
                   modelo.setor.name if modelo.setor_id else '-', request.user.pk,
                   modelos_escala.resumo_semana(modelo), list(modelo.pessoas.values_list('colaborador_id', flat=True)))
    modelo.delete()
    messages.success(request, f'Grupo "{nome}" excluído.'
                     + (f' {len(pessoas)} pessoa(s) ficaram sem grupo: {_lista_curta(pessoas)}.' if pessoas else ''))
    if na_solides:
        messages.info(request, f'A escala #{na_solides} continua na Sólides: para tirar de lá, só no site dela.')
    return redirect(destino)


def _dias_do_post(p, prefixo='d'):
    """Os 7 dias como vieram no POST (para devolver o formulário com o que a pessoa digitou)."""
    from django.utils.dateparse import parse_time

    from .models import ModeloEscalaDia
    saida = []
    for dia, nome in ModeloEscalaDia.DIAS:
        pre = f'{prefixo}{dia}_'
        saida.append({'dia': dia, 'nome': nome, 'folga': p.get(pre + 'folga') == 'on',
                      'feriado': p.get(pre + 'feriado') == 'on',
                      **{c: parse_time(p.get(pre + c) or '') for c in (
                          'entrada1', 'saida1', 'entrada2', 'saida2', 'entrada3', 'saida3',
                          'intervalo_inicio', 'intervalo_fim')},
                      'pre_1_2': p.get(pre + 'pre_1_2') == 'on', 'pre_2_3': p.get(pre + 'pre_2_3') == 'on'})
    return saida


@login_required
def escala_pedidos(request):
    """Pedidos ao DP: escalas salvas diferentes do modelo, para ajustar na Sólides (09/12/2026)."""
    from . import modelos_escala
    from .models import PedidoEscalaDP

    # Regra única (09/12/2026): ver = pedidos.ver; marcar = pedidos.editar (DP, SUPERADMIN ou liberação).
    ver = escala_svc.lojas_permitidas(request.user, 'pedidos', 'ver')
    tratar = escala_svc.lojas_permitidas(request.user, 'pedidos', 'editar')
    pode_tratar = bool(tratar)
    if not ver:
        messages.error(request, 'Só o Departamento Pessoal (o setor que edita o ponto na Sólides) vê estes pedidos.')
        return redirect('tangerino:escala')
    if request.method == 'POST':
        if not pode_tratar:
            messages.error(request, 'Só o Departamento Pessoal marca os pedidos.')
            return redirect('tangerino:escala_pedidos')
        pedido = get_object_or_404(PedidoEscalaDP.objects.select_related('colaborador'), pk=request.POST.get('pedido') or 0)
        if tratar != escala_svc.TODAS and pedido.colaborador.sector_id not in tratar:
            messages.error(request, 'Este pedido é de uma loja que você não trata.')
            return redirect('tangerino:escala_pedidos')
        acao = request.POST.get('acao')
        if acao == 'feito':
            pedido.status, pedido.atendido_por, pedido.atendido_em = PedidoEscalaDP.FEITO, request.user, timezone.now()
            pedido.observacao = (request.POST.get('observacao') or '').strip()[:500]
            pedido.save()
            if pedido.solicitante_id:
                modelos_escala._avisar([pedido.solicitante], 'Escala ajustada na Sólides',
                                       f'O DP ajustou na Sólides a escala de {pedido.colaborador.get_full_name()} '
                                       f'(semana de {pedido.semana_inicio:%d/%m/%Y}).',
                                       f"{reverse('tangerino:escala')}?inicio={pedido.semana_inicio.isoformat()}")
            messages.success(request, 'Pedido marcado como ajustado na Sólides.')
        elif acao == 'reabrir':
            pedido.status, pedido.atendido_por, pedido.atendido_em = PedidoEscalaDP.PENDENTE, None, None
            pedido.save()
            messages.success(request, 'Pedido reaberto.')
        return redirect(f"{reverse('tangerino:escala_pedidos')}?status={request.POST.get('voltar') or ''}")
    status = request.GET.get('status') or PedidoEscalaDP.PENDENTE
    contagem = dict(PedidoEscalaDP.objects.order_by().values_list('status').annotate(n=Count('id')))
    qs = PedidoEscalaDP.objects.select_related('colaborador', 'colaborador__sector', 'solicitante', 'atendido_por')
    if ver != escala_svc.TODAS:
        qs = qs.filter(colaborador__sector_id__in=ver)
    if status in dict(PedidoEscalaDP.STATUS):
        qs = qs.filter(status=status)
    return render(request, 'tangerino/escala_pedidos.html', {
        'aba': 'escala', 'e_gestor': e_gestor(request.user), 'pedidos': qs.order_by('-atualizado_em')[:300],
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
        'status': status, 'pode_tratar': pode_tratar, 'setor_dp': modelos_escala.setor_dp(),
        'status_opcoes': [(k, rotulo, contagem.get(k, 0)) for k, rotulo in PedidoEscalaDP.STATUS],
    })


@login_required
def escala_acessos(request):
    """Quem vê e quem edita cada parte da escala (09/12/2026). Só o SUPERADMIN; para os outros a tela não existe.

    Mostra os acessos automáticos (gerente, coordenador, gestor global, DP) e grava as liberações por pessoa
    (``AcessoEscala``) e a carga padrão de quem não está em grupo.
    """
    from django.http import Http404

    from quadro_hc.models import Carteira
    from users.models import Sector

    from . import modelos_escala
    from .models import AcessoEscala

    if not modelos_escala.e_superadmin(request.user):
        raise Http404
    validas = {f'{a}.{b}' for a, _ in AcessoEscala.AREAS for b, _ in AcessoEscala.ACOES}
    if request.method == 'POST':
        p = request.POST
        acao = p.get('acao')
        if acao == 'salvar':
            alvo = get_object_or_404(User, pk=p.get('user') or 0)
            permissoes = sorted({v for v in p.getlist('permissoes') if v in validas})
            if not permissoes:
                messages.error(request, 'Marque ao menos uma parte (ver ou editar).')
                return redirect('tangerino:escala_acessos')
            alcance = AcessoEscala.REDE if p.get('alcance') == AcessoEscala.REDE else AcessoEscala.LOJAS
            lojas = list(Sector.objects.filter(pk__in=[v for v in p.getlist('lojas') if v.isdigit()]))
            if alcance == AcessoEscala.LOJAS and not lojas:
                messages.error(request, 'Escolha as lojas (ou marque "Toda a rede").')
                return redirect('tangerino:escala_acessos')
            acesso, _ = AcessoEscala.objects.update_or_create(user=alvo, defaults={
                'ativo': True, 'permissoes': permissoes, 'alcance': alcance,
                'observacao': (p.get('observacao') or '').strip()[:200], 'concedido_por': request.user})
            acesso.lojas.set(lojas if alcance == AcessoEscala.LOJAS else [])
            messages.success(request, f'Acesso de {alvo.get_full_name() or alvo.username} salvo.')
        elif acao == 'remover':
            n, _ = AcessoEscala.objects.filter(user_id=p.get('user') or 0).delete()
            messages.success(request, 'Liberação removida.' if n else 'Não havia liberação para esta pessoa.')
        elif acao == 'padrao':
            bruto = (p.get('horas_padrao') or '').strip()
            if bruto.isdigit() and 1 <= int(bruto) <= 60:
                cfg = EscalaConfig.get()
                cfg.horas_padrao = int(bruto)
                cfg.save(update_fields=['horas_padrao'])
                messages.success(request, f'Carga padrão agora é {bruto}h por semana.')
            else:
                messages.error(request, 'A carga padrão vai de 1 a 60 horas.')
        return redirect('tangerino:escala_acessos')

    nomes_area = dict(AcessoEscala.AREAS)
    nomes_acao = dict(AcessoEscala.ACOES)
    liberacoes = []
    for a in (AcessoEscala.objects.select_related('user', 'user__sector', 'concedido_por')
              .prefetch_related('lojas').order_by('user__first_name', 'user__last_name')):
        a.rotulos = [f"{nomes_area.get(x.split('.')[0], x)}: {nomes_acao.get(x.split('.')[-1], '')}"
                     for x in a.permissoes or []]
        a.ids_lojas = ','.join(str(l.pk) for l in a.lojas.all())
        liberacoes.append(a)
    gerentes = (User.objects.filter(is_active=True, communication_groups__name__iexact=escala_svc.GERENTES_GROUP)
                .select_related('sector').prefetch_related('sectors').distinct().order_by('first_name', 'last_name'))
    for g in gerentes:
        g.lojas_txt = ', '.join(sorted({s.name for s in g.sectors.all()} | ({g.sector.name} if g.sector else set())))
    contexto = {
        'aba': 'escala', 'e_gestor': e_gestor(request.user),
        'esconder_abas_ponto': not ConfiguracaoTangerino.get().libera(request.user),
        'liberacoes': liberacoes, 'gerentes': gerentes,
        'carteiras': Carteira.objects.select_related('coordenador').prefetch_related('lojas').order_by('nome'),
        'gestores_globais': EscalaConfig.get().gestores.order_by('first_name'),
        'setor_dp': modelos_escala.setor_dp(), 'pessoas_dp': modelos_escala.pessoas_do_dp(),
        'superadmins': User.objects.filter(is_active=True, hierarchy='SUPERADMIN').order_by('first_name'),
        'horas_padrao': EscalaConfig.get().horas_padrao,
        'areas': AcessoEscala.AREAS, 'lojas': Sector.objects.order_by('name'),
        'pessoas': User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name'),
    }
    return render(request, 'tangerino/escala_acessos.html', contexto)


# ─── Férias ──────────────────────────────────────────────────────────────────

@ferias_liberadas
@login_required
def minhas_ferias(request):
    # Desde 18/12/2026 vale a Programação de Férias do DP (planilha importada) para quem está ligado a ela;
    # sem linha na planilha (ou com ?fonte=tangerino), segue o cálculo antigo pelo Tangerino.
    planilha = ferias_planilha.situacao_do_usuario(request.user)
    fonte = 'tangerino' if (not planilha or request.GET.get('fonte') == 'tangerino') else 'planilha'
    contexto = {
        'aba': 'ferias',
        'integracao_ativa': integracao_ativa(),
        'vinculado': bool(request.user.tangerino_employee_id),
        'e_gestor': e_gestor(request.user),
        'hoje': timezone.localdate(),
        'planilha': planilha,
        'fonte': fonte,
        'dias_alerta_limite': ferias_planilha.DIAS_ALERTA_LIMITE,
    }
    if fonte == 'tangerino':
        contexto['situacao'] = ferias_svc.situacao_tangerino(request.user)
    return render(request, 'tangerino/minhas_ferias.html', contexto)


@ferias_liberadas
@login_required
def ferias_equipe(request):
    if not e_gestor(request.user):
        messages.error(request, 'Apenas administradores veem as férias de toda a equipe.')
        return redirect('tangerino:minhas_ferias')

    contexto = {'aba': 'ferias_equipe', 'e_gestor': True, 'hoje': timezone.localdate(),
                'integracao_ativa': integracao_ativa()}

    # Com a Programação de Férias importada, a lista é a da planilha do DP (não chama a API do Tangerino).
    # ?fonte=tangerino mostra a visão antiga.
    importacao = ferias_planilha.importacao_atual()
    contexto['importacao_planilha'] = importacao
    if importacao and request.GET.get('fonte') != 'tangerino':
        filtros = {'busca': (request.GET.get('q') or '').strip(), 'situacao': request.GET.get('situacao') or '',
                   'setor': request.GET.get('setor') or '', 'ordem': request.GET.get('ordem') or 'nome'}
        contexto.update(fonte='planilha', planilha=ferias_planilha.panorama(**filtros), filtros=filtros)
        return render(request, 'tangerino/ferias_equipe.html', contexto)
    contexto['fonte'] = 'tangerino'
    try:
        panorama = ferias_svc.panorama_tangerino()
        escolhido = request.GET.get('setor') or ''
        linhas, opcoes = _aplicar_filtro_setor(panorama['linhas'], escolhido)

        # Os agrupamentos do topo são recalculados a partir das linhas já
        # filtradas — "3 de férias hoje" precisa ser 3 no setor escolhido.
        panorama = dict(panorama, linhas=linhas, total_pessoas=len(linhas))
        panorama['em_gozo'] = [l for l in linhas if l['situacao']['em_gozo']]
        panorama['vencidas'] = sorted([l for l in linhas if l['situacao']['vencidos']],
                                      key=lambda l: -l['situacao']['dias_vencidos'])
        panorama['vencendo'] = [l for l in linhas if l['situacao']['vencendo']]
        panorama['programadas'] = [l for l in linhas if l['situacao']['programadas']]

        contexto['panorama'] = panorama
        contexto['setores'] = opcoes
        contexto['setor_escolhido'] = escolhido
        contexto['setor_nome'] = _nome_do_setor(opcoes, escolhido)
    except TangerinoError as exc:
        contexto['erro'] = str(exc)
    return render(request, 'tangerino/ferias_equipe.html', contexto)


@login_required
def em_ferias(request):
    """Tela mostrada a quem está de férias, no lugar do portal."""
    lanc = ferias_svc.esta_de_ferias(request.user)
    if not lanc:
        return redirect('home')
    return render(request, 'tangerino/em_ferias.html', {
        'ferias': lanc,
        'volta_em': lanc['fim'] + timedelta(days=1),
        'dias_restantes': (lanc['fim'] - timezone.localdate()).days + 1,
    })


@ferias_liberadas
@login_required
def api_ferias_popup(request):
    """Conteúdo do popup de férias (JSON), consultado uma vez por dia."""
    dados = ferias_svc.situacao_do_usuario(request.user)
    if not dados.get('disponivel') or not dados.get('precisa_alertar'):
        return JsonResponse({'mostrar': False})

    def _lanc(l):
        return None if not l else {
            'inicio': l['inicio'].strftime('%d/%m/%Y'),
            'fim': l['fim'].strftime('%d/%m/%Y'),
            'dias': (l['fim'] - l['inicio']).days + 1,
            'status': l['status'],
        }

    return JsonResponse({
        'mostrar': True,
        'em_gozo': _lanc(dados['em_gozo']),
        'dias_restantes_gozo': dados['dias_restantes_gozo'],
        'volta_em': dados['volta_em'].strftime('%d/%m/%Y') if dados['volta_em'] else None,
        'proxima': _lanc(dados['proxima']),
        'dias_vencidos': dados['dias_vencidos'],
        'saldo_total': dados['saldo_total'],
        'vencendo': [{'fim': p['concessivo_fim'].strftime('%d/%m/%Y'),
                      'dias': p['dias_para_vencer'], 'saldo': p['saldo']}
                     for p in dados['vencendo']],
        'url': '/ferias/',
    })


# ─── Programação de Férias do DP (planilha) ──────────────────────────────────
# Entrada (subir o .xls/.xlsx) → prévia (nada gravado; quem casou e quem não) → gravar.
# Quem vê /ferias/equipe/ (e_gestor, SUPERADMIN incluso) importa e vincula.

SESSAO_FERIAS_PLANILHA = 'ferias_planilha_previa'
PREVIA_FERIAS_DURA = 2 * 3600


def _chave_previa_ferias(user, token):
    return f'tangerino:ferias-planilha:{user.pk}:{token}'


@ferias_liberadas
@login_required
def ferias_planilha_importar(request):
    import uuid

    from django.core.cache import cache

    if not e_gestor(request.user):
        messages.error(request, 'Importar a Programação de Férias é para quem vê as férias da equipe.')
        return redirect('tangerino:minhas_ferias')

    sessao = request.session.get(SESSAO_FERIAS_PLANILHA) or {}
    token = sessao.get('token')
    lidos = cache.get(_chave_previa_ferias(request.user, token)) if token else None
    contexto = {'aba': 'ferias_equipe', 'e_gestor': True, 'etapa': 'entrada',
                'atual': ferias_planilha.importacao_atual()}

    if request.method == 'POST':
        acao = request.POST.get('acao')
        if acao == 'ler':
            arquivo = request.FILES.get('arquivo')
            try:
                if not arquivo:
                    raise ferias_planilha.ErroPlanilha('Escolha o arquivo da planilha.')
                if arquivo.size > ferias_planilha.TAMANHO_MAXIMO:
                    raise ferias_planilha.ErroPlanilha('Arquivo grande demais (máximo 10 MB).')
                novos = ferias_planilha.ler_arquivo(arquivo.read(), arquivo.name)
            except ferias_planilha.ErroPlanilha as exc:
                contexto['erro_planilha'] = str(exc)
                contexto['historico'] = ImportacaoFeriasPlanilha.objects.select_related('criada_por')[:10]
                return render(request, 'tangerino/ferias_planilha.html', contexto, status=400)
            if token:
                cache.delete(_chave_previa_ferias(request.user, token))
            token = uuid.uuid4().hex
            cache.set(_chave_previa_ferias(request.user, token), novos, PREVIA_FERIAS_DURA)
            request.session[SESSAO_FERIAS_PLANILHA] = {'token': token}
            return redirect('tangerino:ferias_planilha')
        if acao == 'descartar':
            if token:
                cache.delete(_chave_previa_ferias(request.user, token))
            request.session.pop(SESSAO_FERIAS_PLANILHA, None)
            return redirect('tangerino:ferias_planilha')
        if acao == 'gravar':
            if lidos is None or not token or request.POST.get('token') != token:
                messages.error(request, 'Esta prévia não vale mais (já foi gravada, trocada ou passou de 2 horas). '
                                        'Envie a planilha de novo.')
                return redirect('tangerino:ferias_planilha')
            # Sai do cache antes de gravar: um segundo clique não grava duas vezes.
            cache.delete(_chave_previa_ferias(request.user, token))
            request.session.pop(SESSAO_FERIAS_PLANILHA, None)
            imp = ferias_planilha.gravar(lidos, request.user)
            messages.success(request, f'Programação de Férias importada: {imp.pessoas} pessoas, '
                                      f'{imp.vinculados} ligadas a usuários e {imp.a_vincular} a vincular.')
            if imp.a_vincular:
                return redirect('tangerino:ferias_planilha_vinculos')
            return redirect('tangerino:ferias_equipe')
        return redirect('tangerino:ferias_planilha')

    if lidos is not None and request.GET.get('novo') != '1':
        contexto.update(etapa='previa', previa=ferias_planilha.previa(lidos), token=token)
    else:
        if token and lidos is None:
            request.session.pop(SESSAO_FERIAS_PLANILHA, None)
        contexto['historico'] = ImportacaoFeriasPlanilha.objects.select_related('criada_por')[:10]
    return render(request, 'tangerino/ferias_planilha.html', contexto)


@ferias_liberadas
@login_required
def ferias_planilha_vinculos(request):
    """Liga à mão as linhas da planilha que não casaram sozinhas (ou troca um vínculo errado)."""
    if not e_gestor(request.user):
        messages.error(request, 'Vincular a Programação de Férias é para quem vê as férias da equipe.')
        return redirect('tangerino:minhas_ferias')
    imp = ferias_planilha.importacao_atual()
    if not imp:
        messages.info(request, 'Importe a Programação de Férias primeiro.')
        return redirect('tangerino:ferias_planilha')

    mostrar = request.GET.get('mostrar') or request.POST.get('mostrar') or ''
    if request.method == 'POST':
        pessoa = get_object_or_404(FeriasPlanilhaPessoa, pk=request.POST.get('pessoa'), importacao=imp)
        try:
            messages.success(request, ferias_planilha.vincular(pessoa, request.POST.get('usuario'), request.user))
        except ferias_planilha.ErroPlanilha as exc:
            messages.error(request, str(exc))
            return redirect(f"{reverse('tangerino:ferias_planilha_vinculos')}?pessoa={pessoa.pk}&mostrar={mostrar}")
        return redirect(f"{reverse('tangerino:ferias_planilha_vinculos')}?mostrar={mostrar}")

    todas = (FeriasPlanilhaPessoa.objects.filter(importacao=imp)
             .select_related('usuario', 'usuario__sector').order_by('nome'))
    pendentes = [p for p in todas if p.a_vincular]
    if not mostrar:
        mostrar = 'pendentes' if pendentes else 'todos'
    busca = (request.GET.get('q') or '').strip()
    if mostrar == 'pendentes':
        lista = pendentes
    elif mostrar == 'conferir':
        # Vínculo automático que vale olhar: nome parecido, usuário inativo ou admissão diferente do cadastro.
        lista = [p for p in todas if p.usuario_id and p.vinculo_origem != FeriasPlanilhaPessoa.Origem.MANUAL and (
                 p.vinculo_origem == FeriasPlanilhaPessoa.Origem.SEMELHANCA or not p.usuario.is_active
                 or (p.usuario.admission_date and p.admissao and p.usuario.admission_date != p.admissao))]
    elif mostrar == 'manuais':
        lista = [p for p in todas if p.vinculo_origem == FeriasPlanilhaPessoa.Origem.MANUAL]
    else:
        lista = list(todas)
    if busca:
        from .sync import chave_nome
        termo = chave_nome(busca)
        lista = [p for p in lista if termo in p.nome_chave
                 or (p.usuario_id and termo in chave_nome(p.usuario.full_name))]

    contexto = {
        'aba': 'ferias_equipe', 'e_gestor': True, 'importacao': imp, 'lista': lista,
        'mostrar': mostrar, 'busca': busca, 'total': len(todas), 'total_pendentes': len(pendentes),
    }
    escolhida = request.GET.get('pessoa')
    if escolhida:
        pessoa = FeriasPlanilhaPessoa.objects.filter(pk=escolhida, importacao=imp).select_related('usuario').first()
        if pessoa:
            contexto['pessoa'] = pessoa
            contexto['sugestoes'] = ferias_planilha.sugestoes(pessoa)
            contexto['usuarios'] = (User.objects.order_by('-is_active', 'first_name', 'last_name')
                                    .only('id', 'first_name', 'last_name', 'is_active', 'admission_date', 'email'))
    return render(request, 'tangerino/ferias_planilha_vinculos.html', contexto)


# ─── Folhas sincronizadas ────────────────────────────────────────────────────

@modulo_liberado
@login_required
def folhas_sincronizadas(request):
    """Folha de ponto montada ao vivo a partir do Tangerino.

    Tela NOVA: a importação por PDF em /folha-ponto/ continua existindo e
    intocada. Aqui os dados vêm da API, então estão sempre atualizados.
    """
    hoje = timezone.localdate()
    try:
        ano = int(request.GET.get('ano') or hoje.year)
        mes = int(request.GET.get('mes') or hoje.month)
        if not 1 <= mes <= 12:
            raise ValueError
    except ValueError:
        ano, mes = hoje.year, hoje.month

    alvo = request.user
    if e_gestor(request.user) and request.GET.get('usuario'):
        alvo = User.objects.filter(pk=request.GET['usuario']).first() or request.user

    primeiro = date(ano, mes, 1)
    ultimo = date(ano, mes, calendar.monthrange(ano, mes)[1])

    contexto = {
        'aba': 'folhas',
        'integracao_ativa': integracao_ativa(),
        'vinculado': bool(alvo.tangerino_employee_id),
        'e_gestor': e_gestor(request.user),
        'alvo': alvo,
        'ano': ano, 'mes': mes,
        'primeiro': primeiro, 'ultimo': ultimo,
        # calendar.month_name segue o locale do processo (vem em inglês no
        # servidor), então os nomes são fixados aqui em pt-BR.
        'meses': list(enumerate(
            ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho',
             'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'], start=1)),
        'anos': list(range(hoje.year - 3, hoje.year + 1)),
        'hoje': hoje,
    }
    if e_gestor(request.user):
        contexto['pessoas'] = (User.objects.exclude(tangerino_employee_id__isnull=True)
                               .filter(is_active=True).order_by('first_name', 'last_name'))

    if contexto['vinculado'] and contexto['integracao_ativa']:
        try:
            grade = _jornada_do_usuario(alvo)
            pares = listar_marcacoes(primeiro, min(ultimo, hoje),
                                     employee_id=alvo.tangerino_employee_id, ttl=300)
            dias = _dias_com_marcacoes(pares, primeiro, min(ultimo, hoje),
                                       grade=grade, employee_id=alvo.tangerino_employee_id)
            dias.reverse()                       # do dia 1 para o fim do mês
            contexto['dias'] = dias
            contexto['tem_jornada'] = bool(grade)
            contexto['jornada'] = _resumo_da_jornada(alvo)
            contexto.update(_previsto_x_feito(dias, hoje, rotulo='mes'))
            contexto['total_segundos'] = sum(d['segundos'] for d in dias)
            contexto['total_horas'] = ponto_svc.formata_hhmm(contexto['total_segundos'])
            contexto['dias_trabalhados'] = sum(1 for d in dias if d['segundos'] > 0)
            contexto['dias_em_aberto'] = [d for d in dias if d['aberto']]
            contexto['atualizado_em'] = timezone.localtime()
        except TangerinoError as exc:
            contexto['erro'] = str(exc)

    return render(request, 'tangerino/folhas_sincronizadas.html', contexto)


def pode_ver_relatorio(user):
    """Quem abre e exporta o relatório de ponto.

    Quem administra o ponto (``e_gestor``) e quem gere a Folha de Ponto — são as
    mesmas pessoas que hoje conferem o cartão de cada um, só que aqui o período
    inteiro sai numa planilha.
    """
    if e_gestor(user):
        return True
    try:
        from folhaponto.views import can_manage_folhaponto
        return can_manage_folhaponto(user)
    except Exception:                                               # noqa: BLE001 — nunca derruba a tela
        return False


def recorte_do_relatorio(user):
    """(abre, loja): ``loja`` ``None`` é a rede; para o gerente, o id da loja dele (tangerino/acesso_loja.py)."""
    if pode_ver_relatorio(user):
        return True, None
    loja = acesso_loja.loja_do_gerente(user)
    return bool(loja), loja


def _recusa_relatorio(request):
    messages.error(request, 'Apenas quem administra o ponto ou a folha de ponto e o gerente da loja abrem o relatório.')
    return redirect('tangerino:meu_ponto')


def _rotulos_do_filtro(filtros):
    """Os nomes por trás dos ids escolhidos, para a tela e o cabeçalho da planilha."""
    from users.models import Sector

    setor = Sector.objects.filter(pk=filtros['setor']).first() if filtros['setor'] else None
    pessoa = User.objects.filter(pk=filtros['usuario']).first() if filtros['usuario'] else None
    return {'setor': setor.name if setor else '', 'usuario': pessoa.full_name if pessoa else ''}


@modulo_liberado
@login_required
def relatorio(request):
    """Relatório de batidas do período, com filtro de loja e pessoa — e o Excel."""
    abre, loja = recorte_do_relatorio(request.user)
    if not abre:
        return _recusa_relatorio(request)

    filtros = acesso_loja.prender_filtros(relatorio_svc.ler_filtros(request.GET), loja)
    # O que faltar do período é buscado no Tangerino aqui (ver
    # pendencias.garantir_cobertura); `aviso` volta com o que aconteceu.
    aviso = {}
    linhas = relatorio_svc.linhas(filtros, aviso=aviso)
    pessoas = pendencias_svc.pessoas_do_ponto(setor_id=filtros['setor'])
    setores = sorted({(p.sector_id, p.sector.name) for p in pendencias_svc.pessoas_do_ponto(setor_id=loja)
                      if p.sector_id}, key=lambda s: s[1].upper())
    return render(request, 'tangerino/relatorio.html', {
        'aba': 'relatorio',
        'e_gestor': e_gestor(request.user),
        'filtros': filtros,
        'so_loja': loja,
        'rotulos': _rotulos_do_filtro(filtros),
        'linhas': linhas[:LINHAS_NA_TELA],
        'total_linhas': len(linhas),
        'limitado': len(linhas) > LINHAS_NA_TELA,
        'resumo': pendencias_svc.resumo(linhas),
        'setores': [{'id': i, 'nome': nome} for i, nome in setores],
        'pessoas': pessoas,
        'consulta': request.GET.urlencode(),
        'maximo_de_dias': relatorio_svc.MAXIMO_DE_DIAS,
        'aviso': aviso,
        # Filtrando uma pessoa (ou uma loja), repetir o nome dela em cada linha
        # só rouba largura da coluna de pendência, que é a que se lê. No Excel
        # as colunas continuam todas.
        'mostra_nome': len({l['nome'] for l in linhas[:LINHAS_NA_TELA]}) > 1,
        'mostra_loja': len({l['loja'] for l in linhas[:LINHAS_NA_TELA]}) > 1,
    })


@modulo_liberado
@login_required
def relatorio_excel(request):
    """O mesmo relatório da tela, em .xlsx."""
    abre, loja = recorte_do_relatorio(request.user)
    if not abre:
        return _recusa_relatorio(request)

    filtros = acesso_loja.prender_filtros(relatorio_svc.ler_filtros(request.GET), loja)
    conteudo = relatorio_svc.planilha(relatorio_svc.linhas(filtros), filtros, _rotulos_do_filtro(filtros))
    resposta = HttpResponse(
        conteudo, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="{relatorio_svc.nome_do_arquivo(filtros)}"'
    return resposta


# ─── Administração do vínculo ────────────────────────────────────────────────

@modulo_liberado
@login_required
def vinculos(request):
    if not e_gestor(request.user):
        messages.error(request, 'Apenas administradores gerenciam a integração.')
        return redirect('home')

    ok, mensagem = testar_conexao() if integracao_ativa() else (False, 'Integração desligada.')
    sem_vinculo = (User.objects.filter(is_active=True, tangerino_employee_id__isnull=True)
                   .order_by('first_name', 'last_name'))
    contexto = {
        'aba': 'vinculos',
        'conexao_ok': ok, 'conexao_msg': mensagem,
        'integracao_ativa': integracao_ativa(),
        'sem_vinculo': sem_vinculo,
        'total_vinculados': User.objects.exclude(tangerino_employee_id__isnull=True).count(),
        'ultimas': SincronizacaoTangerino.objects.all()[:5],
        'e_gestor': True,
    }
    if ok:
        try:
            contexto['disponiveis'] = funcionarios_disponiveis()
        except TangerinoError as exc:
            contexto['conexao_msg'] = str(exc)
    return render(request, 'tangerino/vinculos.html', contexto)


@modulo_liberado
@login_required
@require_POST
def sincronizar(request):
    if not e_gestor(request.user):
        messages.error(request, 'Apenas administradores podem sincronizar.')
        return redirect('home')

    registro = SincronizacaoTangerino(executada_por=request.user)
    try:
        resultado = sincronizar_vinculos(revincular=request.POST.get('revincular') == 'on')
        registro.casados_cpf = resultado['casados_cpf']
        registro.casados_nome = resultado['casados_nome']
        registro.ja_vinculados = resultado['ja_vinculados']
        registro.sem_correspondencia = resultado['sem_correspondencia']
        registro.sucesso = True
        registro.save()
        messages.success(
            request,
            f"Sincronização concluída: {resultado['casados_cpf']} por CPF, "
            f"{resultado['casados_nome']} por nome, {resultado['ja_vinculados']} já vinculados. "
            f"{resultado['sem_correspondencia']} sem correspondência.")
    except TangerinoError as exc:
        registro.sucesso = False
        registro.detalhe = str(exc)[:2000]
        registro.save()
        messages.error(request, f'Falha na sincronização: {exc}')
    return redirect('tangerino:vinculos')


@modulo_liberado
@login_required
def configuracao(request):
    """Liga/desliga do módulo — quem administra o ponto (ver User.can_manage_rh)."""
    if not e_gestor(request.user):
        messages.error(request, 'Apenas quem administra o ponto altera a configuração '
                                'do módulo.')
        return redirect('tangerino:meu_ponto')

    from communications.models import CommunicationGroup
    config = ConfiguracaoTangerino.get()

    if request.method == 'POST' and request.POST.get('secao') == 'analise':
        return _salvar_analise(request)

    if request.method == 'POST' and request.POST.get('secao') == 'analise_manual':
        return _disparar_analise(request)

    if request.method == 'POST' and request.POST.get('secao') == 'ajustes':
        # Formulário próprio (como o do agendamento) e só do SUPERADMIN: escolhe o setor que aprova
        # os ajustes de ponto e edita o ponto de qualquer pessoa.
        from . import ajustes as ajustes_svc
        if not ajustes_svc.e_superadmin(request.user):
            messages.error(request, 'Só o SUPERADMIN define quem controla os ajustes de ponto.')
            return redirect('tangerino:configuracao')
        from users.models import Sector
        setor_id = request.POST.get('ajustes_setor') or ''
        config.ajustes_setor = Sector.objects.filter(pk=setor_id).first() if setor_id.isdigit() else None
        config.ajustes_ativo = request.POST.get('ajustes_ativo') == 'on'
        if config.ajustes_ativo and not config.ajustes_setor:
            messages.error(request, 'Escolha o setor responsável antes de ligar o ajuste de ponto.')
            return redirect('tangerino:configuracao')
        config.atualizado_por = request.user
        config.save(update_fields=['ajustes_setor', 'ajustes_ativo', 'atualizado_por', 'atualizado_em'])
        messages.success(request, (f'Ajuste de ponto ligado; quem controla é o setor {config.ajustes_setor.name}.'
                                   if config.ajustes_ativo else 'Ajuste de ponto pelo portal desligado.'))
        return redirect('tangerino:configuracao')

    if request.method == 'POST' and request.POST.get('secao') == 'agendamento':
        # Formulário próprio, com os campos do agendamento e mais nada. Sem este
        # desvio ele cairia no bloco de baixo, que lê 12 checkboxes de uma vez —
        # e todas as que não vêm neste POST virariam False em silêncio.
        config.sincronizar_automatico = request.POST.get('sincronizar_automatico') == 'on'
        hora = parse_time(request.POST.get('hora_sincronizacao') or '')
        if hora:
            config.hora_sincronizacao = hora
        bruto = (request.POST.get('dias_sincronizacao') or '').strip()
        if bruto.isdigit() and 1 <= int(bruto) <= 365:
            config.dias_sincronizacao = int(bruto)
        config.atualizado_por = request.user
        config.save()
        if config.sincronizar_automatico:
            messages.success(
                request,
                f'Sincronização automática ligada para todo dia às '
                f'{config.hora_sincronizacao:%H:%M}.')
        else:
            messages.success(request, 'Sincronização automática desligada.')
        return redirect('tangerino:configuracao')

    if request.method == 'POST':
        for campo in ('ativo', 'ferias_ativo', 'restrito_ao_grupo', 'permitir_bater_ponto', 'exigir_foto',
                      'permitir_ponto_atrasado', 'mostrar_widget_home',
                      'mostrar_popup_ferias', 'bloquear_navegacao_ferias',
                      'bloquear_sem_entrada', 'bloquear_durante_almoco',
                      'bloquear_saida_pendente', 'avisar_almoco'):
            setattr(config, campo, request.POST.get(campo) == 'on')

        # Parâmetros do intervalo: número inválido não pode virar zero em
        # silêncio — zero desligaria a duração mínima sem ninguém perceber.
        for campo, minimo, maximo in (('almoco_minimo_minutos', 1, 240),
                                      ('almoco_maximo_minutos', 1, 240)):
            bruto = (request.POST.get(campo) or '').strip()
            if bruto.isdigit() and minimo <= int(bruto) <= maximo:
                setattr(config, campo, int(bruto))
        # Intervalo por dia da semana (02/12/2026): vazio = usa o geral; fora de 1–240 é ignorado.
        por_dia = {}
        for i in range(7):
            dia = {}
            for chave, nome in (('minimo', f'intervalo_minimo_{i}'), ('maximo', f'intervalo_longo_{i}')):
                bruto = (request.POST.get(nome) or '').strip()
                if bruto.isdigit() and 1 <= int(bruto) <= 240:
                    dia[chave] = int(bruto)
            if dia:
                por_dia[str(i)] = dia
        config.intervalos_por_dia = por_dia or None
        for campo in ('lembrete_almoco_hora', 'entrada_manha_de', 'entrada_manha_ate'):
            hora = parse_time(request.POST.get(campo) or '')
            if hora:
                setattr(config, campo, hora)

        grupo_id = request.POST.get('grupo') or ''
        config.grupo_id = int(grupo_id) if grupo_id.isdigit() else None
        config.atualizado_por = request.user
        config.save()
        messages.success(request, 'Configuração salva.')
        return redirect('tangerino:configuracao')

    contexto = {
        'aba': 'configuracao',
        'e_gestor': True,
        'config': config,
        'grupos': CommunicationGroup.objects.all().order_by('name'),
        'marcacoes_no_banco': MarcacaoPonto.objects.count(),
        'ferias_no_banco': FeriasLancamento.objects.count(),
        'saldos_no_banco': SaldoHoras.objects.count(),
        'saldo_exemplo': SaldoHoras.objects.order_by('saldo_minutos').first(),
        'ultima_saldo': SincronizacaoTangerino.objects.filter(
            tipo=SincronizacaoTangerino.Tipo.SALDO).first(),
        'ultima_ponto': SincronizacaoTangerino.objects.filter(
            tipo=SincronizacaoTangerino.Tipo.PONTO).first(),
        'ultima_ferias': SincronizacaoTangerino.objects.filter(
            tipo=SincronizacaoTangerino.Tipo.FERIAS).first(),
        'tentativas_ponto': RegistroPontoPortal.objects.all()[:10],
    }
    from users.models import Sector

    from . import ajustes as ajustes_svc
    from .models import SolicitacaoAjustePonto
    contexto.update({
        'pode_definir_ajustes': ajustes_svc.e_superadmin(request.user),
        'setores': Sector.objects.order_by('name'),
        'ajustes_responsaveis': ajustes_svc.responsaveis(config),
        'ajustes_pendentes': SolicitacaoAjustePonto.objects.filter(status=SolicitacaoAjustePonto.PENDENTE).count(),
    })
    contexto.update(_contexto_da_analise(request))
    return render(request, 'tangerino/configuracao.html', contexto)


def pode_configurar_analise(user):
    """Quem escolhe os destinatários da análise: o SUPERADMIN, como ele pediu."""
    return bool(getattr(user, 'is_superuser', False) or getattr(user, 'hierarchy', '') == 'SUPERADMIN')


def _contexto_da_analise(request):
    """A seção de análise de ponto no WhatsApp dentro da configuração do módulo."""
    from core.evolution import normalizar_numero

    from .models import AnalisePontoConfig, EnvioAnalisePonto

    analise = AnalisePontoConfig.get()
    escolhidos = set(analise.destinatarios.values_list('id', flat=True))
    pessoas = list(User.objects.filter(is_active=True).select_related('sector')
                   .order_by('first_name', 'last_name'))
    for pessoa in pessoas:
        pessoa.tem_telefone = bool(normalizar_numero(getattr(pessoa, 'phone', '') or ''))

    contexto = {
        'analise': analise,
        'pode_configurar_analise': pode_configurar_analise(request.user),
        'pessoas_analise': pessoas,
        'destinatarios_escolhidos': escolhidos,
        'envios_analise': EnvioAnalisePonto.objects.select_related('user')[:10],
    }
    ontem = timezone.localdate() - timedelta(days=1)
    dia = parse_date(request.GET.get('dia') or '')
    contexto['manual_dia'] = dia or ontem
    contexto['manual_tipos'] = EnvioAnalisePonto.Tipo.choices
    contexto['manual_tipo'] = (request.GET.get('previa') or 'DIARIO').upper()
    contexto['hoje'] = timezone.localdate()
    pedida = (request.GET.get('previa') or '').upper()
    if pedida in EnvioAnalisePonto.Tipo.values and contexto['pode_configurar_analise']:
        from . import analise as analise_svc
        contexto['previa'] = analise_svc.previa(pedida, dia=dia if dia and dia <= timezone.localdate() else None)
        contexto['previa_do_dia'] = bool(dia)
    return contexto


@require_POST
def _disparar_analise(request):
    """O SUPERADMIN manda a análise de um dia escolhido agora, sem esperar o horário."""
    from core.evolution import normalizar_numero

    from . import analise as analise_svc
    from .models import EnvioAnalisePonto

    if not pode_configurar_analise(request.user):
        messages.error(request, 'Só o SUPERADMIN dispara a análise de ponto no WhatsApp.')
        return redirect('tangerino:configuracao')
    tipo = (request.POST.get('tipo') or '').upper()
    dia = parse_date(request.POST.get('dia') or '')
    hoje = timezone.localdate()
    if tipo not in EnvioAnalisePonto.Tipo.values or not dia:
        messages.error(request, 'Escolha a cadência e o dia da análise.')
        return redirect('tangerino:configuracao')
    if dia > hoje:
        messages.error(request, 'O dia da análise não pode ser no futuro.')
        return redirect('tangerino:configuracao')

    pessoas = None
    if request.POST.get('para') == 'eu':
        numero = normalizar_numero(getattr(request.user, 'phone', '') or '')
        if not numero:
            messages.error(request, 'Seu cadastro está sem telefone: não dá para mandar o teste para você.')
            return redirect('tangerino:configuracao')
        pessoas = [(request.user, numero)]
    resumo = analise_svc.enviar_manual(tipo, dia, pessoas=pessoas,
                                       reenviar=request.POST.get('reenviar') == 'on')
    periodo = (f"{resumo['inicio']:%d/%m/%Y}" if resumo.get('inicio') == resumo.get('fim')
               else f"{resumo.get('inicio'):%d/%m} a {resumo.get('fim'):%d/%m/%Y}") if resumo.get('inicio') else ''
    if resumo.get('sem_canal'):
        messages.error(request, 'O WhatsApp (Evolution) não está configurado neste servidor: nada foi enviado.')
    elif not (resumo['enviados'] or resumo['falhas'] or resumo['ja_enviados']):
        messages.warning(request, 'Ninguém para receber: marque quem recebe (com telefone no cadastro) e salve.')
    else:
        partes = [f"{resumo['enviados']} enviada(s)"]
        if resumo['falhas']:
            partes.append(f"{resumo['falhas']} falha(s)")
        if resumo['ja_enviados']:
            partes.append(f"{resumo['ja_enviados']} já tinha(m) recebido este período (marque \"reenviar\" para mandar de novo)")
        if resumo['sem_telefone']:
            partes.append(f"{resumo['sem_telefone']} sem telefone")
        nivel = messages.success if resumo['enviados'] and not resumo['falhas'] else messages.warning
        nivel(request, f"Análise {dict(EnvioAnalisePonto.Tipo.choices)[tipo].split(' (')[0].lower()} de {periodo}: "
                       + '; '.join(partes) + '.')
    return redirect('tangerino:configuracao')


@require_POST
def _salvar_analise(request):
    """Grava a seção da análise — só o SUPERADMIN mexe em quem recebe mensagem."""
    from .models import AnalisePontoConfig

    if not pode_configurar_analise(request.user):
        messages.error(request, 'Só o SUPERADMIN configura a análise de ponto no WhatsApp.')
        return redirect('tangerino:configuracao')

    analise = AnalisePontoConfig.get()
    for campo in ('ativo', 'diario', 'semanal', 'mensal', 'somente_com_pendencia'):
        setattr(analise, campo, request.POST.get(campo) == 'on')
    hora = parse_time(request.POST.get('hora_envio') or '')
    if hora:
        analise.hora_envio = hora
    analise.atualizado_por = request.user
    analise.save()
    ids = [int(i) for i in request.POST.getlist('destinatarios') if str(i).isdigit()]
    analise.destinatarios.set(User.objects.filter(pk__in=ids, is_active=True))

    quantos = len(ids)
    if analise.ativo:
        messages.success(
            request,
            f'Análise de ponto ligada para {quantos} pessoa(s), às '
            f'{analise.hora_envio:%H:%M}.' if quantos else
            'Análise ligada, mas ninguém foi escolhido para receber.')
    else:
        messages.success(request, 'Análise de ponto no WhatsApp desligada.')
    return redirect('tangerino:configuracao')


@modulo_liberado
@login_required
@require_POST
def sincronizar_dados(request):
    """Puxa marcações e/ou férias da API para as tabelas locais."""
    if not e_gestor(request.user):
        messages.error(request, 'Apenas administradores podem sincronizar.')
        return redirect('tangerino:meu_ponto')

    alvo = request.POST.get('alvo')
    try:
        dias = max(1, min(365, int(request.POST.get('dias') or 30)))
    except ValueError:
        dias = 30

    tarefas = []
    # A jornada vem primeiro: o previsto de cada dia depende dela.
    if alvo in ('jornada', 'ponto', 'tudo'):
        tarefas.append((SincronizacaoTangerino.Tipo.JORNADA, 'Jornadas contratadas',
                        sincronizar_jornadas))
    if alvo in ('ponto', 'tudo'):
        tarefas.append((SincronizacaoTangerino.Tipo.PONTO, 'Marcações',
                        lambda: sincronizar_marcacoes(dias=dias)))
    if alvo in ('ferias', 'tudo'):
        tarefas.append((SincronizacaoTangerino.Tipo.FERIAS, 'Férias', sincronizar_ferias))
    if alvo in ('saldo', 'tudo'):
        tarefas.append((SincronizacaoTangerino.Tipo.SALDO, 'Saldo de horas', sincronizar_saldos))
    if not tarefas:
        messages.error(request, 'Escolha o que sincronizar.')
        return redirect('tangerino:configuracao')

    for tipo, rotulo, funcao in tarefas:
        registro = SincronizacaoTangerino(tipo=tipo, executada_por=request.user)
        try:
            resultado = funcao()
            registro.criados = resultado['criados']
            registro.atualizados = resultado['atualizados']
            registro.sucesso = True
            registro.save()
            messages.success(
                request,
                f"{rotulo}: {resultado.get('lidos', resultado.get('escalas', 0))} lidos, "
                f"{resultado['criados']} novos, {resultado['atualizados']} atualizados.")
        except TangerinoError as exc:
            registro.sucesso = False
            registro.detalhe = str(exc)[:2000]
            registro.save()
            messages.error(request, f'{rotulo}: falha na sincronização — {exc}')

    return redirect('tangerino:configuracao')


@modulo_liberado
@login_required
@require_POST
def vincular_manual(request):
    if not e_gestor(request.user):
        messages.error(request, 'Apenas administradores podem vincular.')
        return redirect('home')

    usuario = User.objects.filter(pk=request.POST.get('user_id')).first()
    bruto = (request.POST.get('employee_id') or '').strip()
    if not usuario:
        messages.error(request, 'Usuário não encontrado.')
        return redirect('tangerino:vinculos')

    if not bruto:
        usuario.tangerino_employee_id = None
        usuario.tangerino_synced_at = None
        usuario.save(update_fields=['tangerino_employee_id', 'tangerino_synced_at'])
        messages.success(request, f'Vínculo de {usuario.full_name} removido.')
        return redirect('tangerino:vinculos')

    employee_id = int(bruto)
    ocupado = User.objects.filter(tangerino_employee_id=employee_id).exclude(pk=usuario.pk).first()
    if ocupado:
        messages.error(request, f'Esse funcionário já está vinculado a {ocupado.full_name}.')
        return redirect('tangerino:vinculos')

    usuario.tangerino_employee_id = employee_id
    usuario.tangerino_synced_at = timezone.now()
    usuario.save(update_fields=['tangerino_employee_id', 'tangerino_synced_at'])
    messages.success(request, f'{usuario.full_name} vinculado ao funcionário {employee_id}.')
    return redirect('tangerino:vinculos')



# ─── Ajuste de ponto pelo portal ─────────────────────────────────────────────

def _instante_do_post(valor):
    """'2026-10-20T08:01' ou ISO completo -> datetime aware (None se vazio/inválido)."""
    from django.utils.dateparse import parse_datetime
    dt = parse_datetime(str(valor or '').strip()) if valor else None
    if dt is None:
        return None
    return dt if timezone.is_aware(dt) else timezone.make_aware(dt)


@login_required
@require_POST
def ajuste_solicitar(request):
    """Pedido de ajuste (o próprio ponto) ou edição direta do setor responsável (qualquer pessoa)."""
    from . import ajustes as ajustes_svc
    try:
        corpo = json.loads(request.body or b'{}') if request.content_type == 'application/json' else request.POST
        direto = str(corpo.get('direto') or '') in ('1', 'true', 'True')
        alvo = request.user
        if direto and corpo.get('usuario_id'):
            alvo = get_user_model().objects.filter(pk=int(corpo.get('usuario_id'))).first()
            if alvo is None:
                raise ajustes_svc.RegraAjuste('Pessoa não encontrada.')
        sol = ajustes_svc.criar(
            alvo, request.user, corpo.get('tipo'), parse_date(str(corpo.get('dia') or '')),
            antigo=_instante_do_post(corpo.get('antigo')), novo=_instante_do_post(corpo.get('novo')),
            motivo=corpo.get('motivo'), justificativa_id=int(corpo.get('justificativa_id') or 0) or None,
            justificativa_texto=corpo.get('justificativa_texto') or '', direto=direto)
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'erro': 'Envio inválido.'}, status=400)
    except ajustes_svc.RegraAjuste as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=400)
    if sol.status == sol.ERRO:
        return JsonResponse({'ok': False, 'erro': f'A Sólides recusou: {sol.retorno_solides[:300]}',
                             'id': sol.id}, status=200)
    msg = ('Ajuste gravado na Sólides.' if sol.status == sol.APLICADA
           else 'Pedido enviado ao setor responsável. Você recebe um aviso quando for decidido.')
    return JsonResponse({'ok': True, 'id': sol.id, 'status': sol.status, 'msg': msg})


@login_required
def ajustes(request):
    """Tela do setor responsável: pedidos para aprovar e edição direta do ponto de qualquer pessoa."""
    from . import ajustes as ajustes_svc
    from .models import SolicitacaoAjustePonto as Sol
    config = ConfiguracaoTangerino.get()
    if not ajustes_svc.e_responsavel(request.user, config):
        messages.error(request, 'A tela de ajustes de ponto é do setor responsável.')
        return redirect('tangerino:meu_ponto')
    base = Sol.objects.select_related('usuario', 'solicitante', 'decidido_por')
    pessoas = (get_user_model().objects.filter(is_active=True, tangerino_employee_id__isnull=False)
               .select_related('sector').order_by('first_name', 'last_name'))
    return render(request, 'tangerino/ajustes.html', {
        'aba': 'ajustes', 'config': config, 'e_gestor': e_gestor(request.user),
        'pendentes': list(base.filter(status__in=[Sol.PENDENTE, Sol.ERRO]).order_by('criado_em')),
        'historico': list(base.exclude(status__in=[Sol.PENDENTE, Sol.ERRO])[:60]),
        'pessoas': pessoas, 'tipos': Sol.TIPOS, 'justificativas': justificativas_edicao(),
        'hoje': timezone.localdate(),
    })


@login_required
def ajuste_dia(request):
    """As batidas de uma pessoa num dia (JSON), para o setor responsável editar."""
    from . import ajustes as ajustes_svc
    if not ajustes_svc.e_responsavel(request.user):
        return JsonResponse({'ok': False, 'erro': 'Sem permissão.'}, status=403)
    pessoa = get_user_model().objects.filter(pk=request.GET.get('usuario_id') or 0).first()
    dia = parse_date(request.GET.get('dia') or '')
    if not pessoa or not pessoa.tangerino_employee_id or not dia:
        return JsonResponse({'ok': False, 'erro': 'Escolha a pessoa (vinculada à Sólides) e o dia.'}, status=400)
    try:
        pares = listar_marcacoes(dia, dia, employee_id=pessoa.tangerino_employee_id, usar_cache=False)
    except TangerinoError as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=200)
    eventos = ponto_svc._eventos(pares)
    return JsonResponse({'ok': True, 'nome': pessoa.get_full_name(), 'eventos': [
        {'tipo': e['tipo'], 'iso': e['quando'].isoformat(), 'hhmm': e['quando'].strftime('%H:%M')} for e in eventos]})


@login_required
@require_POST
def ajuste_decidir(request, pk):
    from . import ajustes as ajustes_svc
    from .models import SolicitacaoAjustePonto as Sol
    sol = Sol.objects.filter(pk=pk).first()
    if sol is None:
        messages.error(request, 'Pedido não encontrado.')
        return redirect('tangerino:ajustes')
    acao = request.POST.get('acao')
    try:
        if acao == 'aprovar':
            sol = ajustes_svc.aprovar(sol, request.user)
            if sol.status == Sol.APLICADA:
                messages.success(request, f'Ajuste de {sol.usuario.get_full_name()} gravado na Sólides.')
            else:
                messages.error(request, f'A Sólides recusou: {sol.retorno_solides[:300]}')
        elif acao == 'recusar':
            ajustes_svc.recusar(sol, request.user, request.POST.get('resposta'))
            messages.success(request, 'Pedido recusado; a pessoa foi avisada.')
        elif acao == 'cancelar':
            ajustes_svc.cancelar(sol, request.user)
            messages.success(request, 'Pedido cancelado.')
            return redirect('tangerino:meu_ponto')
    except ajustes_svc.RegraAjuste as exc:
        messages.error(request, str(exc))
        if acao == 'cancelar':
            return redirect('tangerino:meu_ponto')
    return redirect('tangerino:ajustes')


# ─── Alerta semanal de faltas (DP + gestor de cada loja) ─────────────────────

def _semana_pedida(valor):
    from . import alerta_faltas
    dia = parse_date(valor or '')
    hoje = timezone.localdate()
    if dia and dia <= hoje:
        return alerta_faltas.semana_do_dia(dia)
    return alerta_faltas.semana_fechada(hoje)


@modulo_liberado
@login_required
def faltas_semana(request):
    """Faltas da semana por loja, quem será avisado, a configuração do envio e o histórico."""
    from core.evolution import normalizar_numero

    from . import alerta_faltas
    from .analise import faltando_no_canal
    from .models import AlertaFaltasConfig, EnvioAlertaFaltas

    abre, loja = recorte_do_relatorio(request.user)
    if not abre:
        return _recusa_relatorio(request)
    config = AlertaFaltasConfig.get()
    pode_configurar = pode_configurar_analise(request.user)

    if request.method == 'POST':
        if not pode_configurar:
            messages.error(request, 'Só o SUPERADMIN configura e dispara o alerta de faltas.')
            return redirect('tangerino:faltas_semana')
        if request.POST.get('secao') == 'config':
            for campo in ('ativo', 'gerentes', 'grupo_da_loja'):
                setattr(config, campo, request.POST.get(campo) == 'on')
            dia = request.POST.get('dia_semana', '')
            if dia.isdigit() and int(dia) in dict(AlertaFaltasConfig.DIAS):
                config.dia_semana = int(dia)
            hora = parse_time(request.POST.get('hora_envio') or '')
            if hora:
                config.hora_envio = hora
            config.orientacao = (request.POST.get('orientacao') or '').strip()[:1000]
            config.atualizado_por = request.user
            config.save()
            ids = [int(i) for i in request.POST.getlist('dp') if str(i).isdigit()]
            config.dp.set(User.objects.filter(pk__in=ids, is_active=True))
            if config.ativo:
                messages.success(request, f'Alerta ligado: toda {config.get_dia_semana_display().lower()}, '
                                          f'às {config.hora_envio:%H:%M}, sobre a semana anterior.')
            else:
                messages.success(request, 'Configuração salva. O alerta automático está desligado.')
            return redirect('tangerino:faltas_semana')
        if request.POST.get('secao') == 'enviar':
            inicio, fim = _semana_pedida(request.POST.get('semana'))
            so_para = None
            if request.POST.get('para') == 'eu':
                numero = normalizar_numero(getattr(request.user, 'phone', '') or '')
                if not numero:
                    messages.error(request, 'Seu cadastro está sem telefone: não dá para mandar o teste para você.')
                    return redirect(f"{reverse('tangerino:faltas_semana')}?semana={inicio:%Y-%m-%d}")
                so_para = [(request.user, numero)]
            resumo = alerta_faltas.enviar(inicio, fim, config=config, manual=True,
                                          reenviar=request.POST.get('reenviar') == 'on', so_para=so_para)
            if resumo.get('sem_canal'):
                messages.error(request, 'O WhatsApp (Evolution) não está configurado neste servidor: nada foi enviado.')
            else:
                partes = [f"{resumo['enviados']} mensagem(ns) enviada(s)"]
                if resumo['falhas']:
                    partes.append(f"{resumo['falhas']} falha(s)")
                if resumo['ja_enviados']:
                    partes.append(f"{resumo['ja_enviados']} já tinha(m) recebido esta semana (marque \"reenviar\")")
                if resumo['sem_telefone']:
                    partes.append(f"{resumo['sem_telefone']} sem telefone no cadastro")
                nivel = messages.success if resumo['enviados'] and not resumo['falhas'] else messages.warning
                nivel(request, f'Faltas de {inicio:%d/%m} a {fim:%d/%m/%Y}: ' + '; '.join(partes) + '.')
            return redirect(f"{reverse('tangerino:faltas_semana')}?semana={inicio:%Y-%m-%d}")

    inicio, fim = _semana_pedida(request.GET.get('semana'))
    previa = alerta_faltas.previa(inicio, fim, config=config, setor_id=loja)
    escolhidos = set(config.dp.values_list('id', flat=True))
    pessoas = []
    if pode_configurar:
        pessoas = list(User.objects.filter(is_active=True).order_by('first_name', 'last_name'))
        for p in pessoas:
            p.tem_telefone = bool(normalizar_numero(getattr(p, 'phone', '') or ''))
    semanas = []
    segunda = alerta_faltas.semana_fechada(timezone.localdate())[0]
    for i in range(8):
        s = segunda - timedelta(weeks=i)
        semanas.append({'inicio': s, 'fim': s + timedelta(days=6)})
    envios = EnvioAlertaFaltas.objects.select_related('user', 'loja')
    if loja:
        envios = envios.filter(loja_id=loja)
    return render(request, 'tangerino/faltas_semana.html', {
        'aba': 'faltas_semana',
        'e_gestor': e_gestor(request.user),
        'so_loja': loja,
        'config': config,
        'dias': AlertaFaltasConfig.DIAS,
        'previa': previa,
        'inicio': inicio, 'fim': fim,
        'semanas': semanas,
        'pode_configurar': pode_configurar,
        'pessoas': pessoas,
        'escolhidos': escolhidos,
        'dp_com_telefone': [u for u, _n in alerta_faltas.destinatarios_dp(config)],
        'sem_canal': faltando_no_canal(),
        'envios': envios[:30],
    })


@modulo_liberado
@login_required
def assiduidade(request):
    """Assiduidade e marcação correta do ponto na rede — mês a mês, por loja e por pessoa."""
    from . import assiduidade as assiduidade_svc

    abre, loja = recorte_do_relatorio(request.user)
    if not abre:
        return _recusa_relatorio(request)
    meses = request.GET.get('meses', '3')
    setor = str(loja) if loja else request.GET.get('setor', '')
    visao = assiduidade_svc.visao(meses=int(meses) if meses.isdigit() else 3,
                                  setor_id=int(setor) if setor.isdigit() else None, **({'so_loja': True} if loja else {}))
    return render(request, 'tangerino/assiduidade.html', {
        'aba': 'assiduidade',
        'so_loja': loja,
        'e_gestor': e_gestor(request.user),
        'v': visao,
        'meses': int(meses) if meses.isdigit() else 3,
        'setor': int(setor) if setor.isdigit() else None,
        'faixas': [('Excelente', '0%', 'excelente'), ('Boa', 'até 2%', 'boa'),
                   ('Regular', 'até 5%', 'regular'), ('Atenção', 'acima de 5%', 'atencao')],
    })
