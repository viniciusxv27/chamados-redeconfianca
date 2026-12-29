import logging
import re
from calendar import monthrange
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin

from users.models import Sector, User
from .dias_uteis import contar, dias_padrao, feriados_nacionais
from .models import CalendarioDiasUteis, CoordinatorStoreAccess, SniperAssignment
from .services import (
    ACELERADOR_MICROINDICADORES_RATE,
    FACTOR_RANGE_SPECS,
    DEFAULT_META_BY_ROLE,
    HUNTER_PILLARS,
    SIMULATOR_INPUT_PILLARS_DISPLAY,
    VIEW_CHOICES,
    VIEW_PROJECAO,
    VIEW_REALIZADO,
    VIEW_SIMULADOR,
    ROLE_CONSULTOR,
    ROLE_COORDENADOR,
    ROLE_GERENTE,
    ROLE_SUPERADMIN,
    ROLE_APART,
    get_all_coordinators,
    lojas_seis_pilares,
    get_all_consultors,
    get_all_gerentes,
    get_all_snipers,
    get_all_aparte_users,
    get_coordinator_sectors,
    get_acelerador_from_request,
    get_factor_set,
    get_hunter_levels_from_request,
    get_simulator_excluded_user_ids,
    get_user_role,
    get_user_roles,
    is_sniper_user,
    compute_consultor_simulation,
    compute_gerente_simulation,
    compute_coordenador_simulation,
    compute_aparte_simulation,
    coordenador_para_exibir,
    update_factor_sets_from_post,
    get_business_days_info,
    build_simulador_prefill,
    build_simulador_metas,
    build_simulador_valores,
)
from .sql_realizado import realized_prefetch

logger = logging.getLogger(__name__)


def is_superadmin(user: User) -> bool:
    return user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN'


def get_sector_users(user: User) -> list[User]:
    if not user.sector:
        return []
    excluded = get_simulator_excluded_user_ids()
    return list(
        User.objects.filter(is_active=True, sector=user.sector)
        .exclude(id__in=excluded)
        .order_by('first_name', 'last_name')
    )


def get_sector_consultors(user: User) -> list[User]:
    if not user.sector:
        return []
    excluded = get_simulator_excluded_user_ids()
    return list(
        User.objects.filter(is_active=True, sector=user.sector, hierarchy='PADRAO')
        .exclude(id__in=excluded)
        .order_by('first_name', 'last_name')
    )


@login_required
@xframe_options_sameorigin      # abre na lateral de /vendas/ (29/12/2026); de outro endereço continua barrado
def simulator_dashboard(request):
    current_user = request.user
    role = get_user_role(current_user)
    hunter_levels = get_hunter_levels_from_request(request)
    # Checkbox da visão de consultor; só o cálculo de consultor recebe.
    acelerador = get_acelerador_from_request(request)

    # Modo de visualização (Realizado / Projeção / Simulador)
    view_mode = request.GET.get('view') or VIEW_PROJECAO
    if view_mode not in {VIEW_PROJECAO, VIEW_REALIZADO, VIEW_SIMULADOR}:
        view_mode = VIEW_PROJECAO

    # Inputs do simulador (campos sim__<pilar>__<campo>)
    simulator_inputs = {}
    if view_mode == VIEW_SIMULADOR:
        for key in request.GET:
            if key.startswith('sim__'):
                simulator_inputs[key[len('sim__'):]] = request.GET.get(key)

    # A lista de pessoas do seletor só aparece na casca da página: o fragmento
    # de resultados (e o JSON de "Copiar") não a usa, e montá-la custava ~25
    # consultas a cada troca de visão (08/12/2026). Cada perfil guarda aqui como
    # montá-la; só a casca chama.
    montar_alvos = list
    target_user = None
    target_role = None
    show_summary_only = False

    if role == ROLE_SUPERADMIN:
        def montar_alvos():
            coordinators = get_all_coordinators()
            gerentes = get_all_gerentes()
            consultors = get_all_consultors()
            snipers = get_all_snipers()
            aparte_users = get_all_aparte_users()

            coordinator_ids = {u.id for u in coordinators}
            aparte_ids = {u.id for u in aparte_users}
            sniper_targets = [
                {'id': user.id, 'label': f"{user.get_full_name()} (Sniper)", 'role': ROLE_COORDENADOR}
                for user in snipers if user.id not in coordinator_ids
            ]

            return (
                [{'id': user.id, 'label': f"{user.get_full_name()} (A parte)", 'role': ROLE_APART} for user in aparte_users]
                + [{'id': user.id, 'label': f"{user.get_full_name()} (Coordenador)", 'role': ROLE_COORDENADOR} for user in coordinators if user.id not in aparte_ids]
                + sniper_targets
                + [{'id': user.id, 'label': f"{user.get_full_name()} (Gerente)", 'role': ROLE_GERENTE} for user in gerentes if user.id not in aparte_ids]
                + [{'id': user.id, 'label': f"{user.get_full_name()} (Consultor)", 'role': ROLE_CONSULTOR} for user in consultors if user.id not in aparte_ids]
            )

        target_user_id = request.GET.get('user_id')
        if target_user_id:
            target_user = get_object_or_404(User, id=target_user_id, is_active=True)
            target_role = get_user_role(target_user)
            # Snipers usam o cálculo de coordenador (75% do coordenador atribuído).
            if is_sniper_user(target_user):
                target_role = ROLE_COORDENADOR
        else:
            show_summary_only = True
    elif role == ROLE_COORDENADOR:
        sectors = get_coordinator_sectors(current_user)

        def montar_alvos():
            excluded = get_simulator_excluded_user_ids()
            users_qs = list(
                User.objects.filter(is_active=True, sector__in=sectors)
                .exclude(id__in=excluded)
                .exclude(id=current_user.id)
                .order_by('first_name', 'last_name')
            )
            papeis = get_user_roles(users_qs)

            def _role_label(u):
                r = papeis[u.id]
                if r == ROLE_CONSULTOR:
                    return 'Consultor'
                if r == ROLE_GERENTE:
                    return 'Gerente'
                if r == ROLE_COORDENADOR:
                    return 'Coordenador'
                return ''

            # O próprio coordenador aparece primeiro, para ver seu comissionamento.
            alvos = [{
                'id': current_user.id,
                'label': f"{current_user.get_full_name() or current_user.email} (Coordenador)",
                'role': ROLE_COORDENADOR,
            }]
            for user in users_qs:
                label_role = _role_label(user)
                base_label = user.get_full_name() or user.email
                label = f"{base_label} ({label_role})" if label_role else base_label
                alvos.append({
                    'id': user.id,
                    'label': label,
                    'role': papeis[user.id],
                })
            return alvos

        target_user_id = request.GET.get('user_id')
        if target_user_id:
            target_user = get_object_or_404(User, id=target_user_id, is_active=True)
            if target_user.id != current_user.id and target_user.sector not in sectors:
                messages.error(request, 'Este usuário não pertence às suas lojas.')
                return redirect('simulator:dashboard')
            target_role = get_user_role(target_user)
        else:
            target_user = current_user
            target_role = ROLE_COORDENADOR
    elif role == ROLE_GERENTE:
        def montar_alvos():
            pessoas = get_sector_users(current_user)
            papeis = get_user_roles(pessoas)
            return [
                {'id': user.id, 'label': user.get_full_name() or user.email, 'role': papeis[user.id]}
                for user in pessoas
            ]

        target_user_id = request.GET.get('user_id')
        if target_user_id:
            target_user = get_object_or_404(User, id=target_user_id, is_active=True)
            if target_user.sector != current_user.sector:
                messages.error(request, 'Este usuário não pertence ao seu setor.')
                return redirect('simulator:dashboard')
            target_role = get_user_role(target_user)
        else:
            target_user = current_user
            target_role = ROLE_GERENTE
    elif role == ROLE_APART:
        # Usuário "A parte" vê apenas o próprio comissionamento.
        def montar_alvos():
            return [{
                'id': current_user.id,
                'label': f"{current_user.get_full_name() or current_user.email} (A parte)",
                'role': ROLE_APART,
            }]
        target_user = current_user
        target_role = ROLE_APART
    else:
        def montar_alvos():
            pessoas = get_sector_consultors(current_user)
            papeis = get_user_roles(pessoas)
            return [
                {'id': user.id, 'label': user.get_full_name() or user.email, 'role': papeis[user.id]}
                for user in pessoas
            ]
        target_user_id = request.GET.get('user_id')
        if target_user_id:
            target_user = get_object_or_404(User, id=target_user_id, is_active=True)
            if target_user.sector != current_user.sector:
                messages.error(request, 'Este usuário não pertence ao seu setor.')
                return redirect('simulator:dashboard')
            target_role = ROLE_CONSULTOR
        else:
            target_user = current_user
            target_role = ROLE_CONSULTOR

    # ------------------------------------------------------------------
    # Split shell / fragmento assíncrono.
    # O cálculo pesado (compute_* + MySQL) só roda no fragmento; o shell abre
    # instantâneo com skeleton e o JS busca o fragmento em seguida.
    # ------------------------------------------------------------------
    has_target = bool(target_user and target_role) and not show_summary_only

    # Botões "Copiar Projeção" / "Copiar Realizado" da tabela do Simulador: JSON
    # com os valores da coluna na visão pedida, para a mesma pessoa (12/11/2026).
    if request.GET.get('fragment') == 'valores':
        return _simulador_valores_json(request, target_user, target_role, has_target)

    is_fragment = (
        request.GET.get('fragment') == 'results'
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    )

    # Dias úteis restantes no mês (base da meta-diária) — barato; serve os dois.
    passed_du, total_du = get_business_days_info()
    remaining_business_days = max(total_du - passed_du, 0)

    if not is_fragment:
        # SHELL: sem cálculo pesado.
        context = {
            'user': current_user,
            'role': role,
            'available_targets': montar_alvos(),
            'target_user': target_user,
            'target_role': target_role,
            'simulation': None,
            'show_summary_only': show_summary_only,
            'is_superadmin': is_superadmin(current_user),
            'hunter_levels': hunter_levels,
            'acelerador_microindicadores': acelerador,
            'acelerador_microindicadores_pct': round(ACELERADOR_MICROINDICADORES_RATE * 100),
            'pillars': HUNTER_PILLARS,
            'view_mode': view_mode,
            'view_choices': VIEW_CHOICES,
            'simulator_input_pillars': SIMULATOR_INPUT_PILLARS_DISPLAY,
            'simulator_inputs': simulator_inputs,
            'remaining_business_days': remaining_business_days,
            'load_async': has_target,
        }
        return render(request, 'simulator/dashboard.html', context)

    # FRAGMENTO: calcula dentro do prefetch (colapsa as chamadas MySQL
    # redundantes e cacheia o mês inteiro por 15 min).
    simulation = None
    prefill = None
    daily_metas = {}
    standard_role = target_role in (ROLE_CONSULTOR, ROLE_GERENTE, ROLE_COORDENADOR)
    # 1ª entrada no Simulador (sem valores digitados): calcula o REALIZADO — ele
    # serve tanto para exibir quanto para pré-preencher os campos (editáveis).
    first_sim_load = view_mode == VIEW_SIMULADOR and not simulator_inputs and standard_role
    compute_view = VIEW_REALIZADO if first_sim_load else view_mode

    if has_target:
        with realized_prefetch():
            if target_role == ROLE_APART:
                from users.models import AParteCommissionConfig
                aparte_config = AParteCommissionConfig.objects.filter(user=target_user).first()
                simulation = compute_aparte_simulation(
                    target_user, aparte_config, hunter_levels,
                    view_mode=compute_view, simulator_inputs=simulator_inputs,
                )
            else:
                factor_set = get_factor_set(target_role)
                if target_role == ROLE_CONSULTOR:
                    simulation = compute_consultor_simulation(target_user, factor_set.data, hunter_levels, view_mode=compute_view, simulator_inputs=simulator_inputs, acelerador_microindicadores=acelerador)
                elif target_role == ROLE_GERENTE:
                    simulation = compute_gerente_simulation(target_user, factor_set.data, hunter_levels, view_mode=compute_view, simulator_inputs=simulator_inputs)
                elif target_role == ROLE_COORDENADOR:
                    simulation = compute_coordenador_simulation(target_user, factor_set.data, hunter_levels, view_mode=compute_view, simulator_inputs=simulator_inputs)

        # Meta-diária (display-only) em cada pilar: quanto falta por dia útil
        # restante para bater 100% da meta. Não altera nenhum valor de comissão.
        if simulation and not simulation.get('error') and simulation.get('rows'):
            for row in simulation['rows']:
                meta_v = row.get('meta') or 0
                real_v = (row.get('quantity') if row.get('key') == 'fixa' else row.get('proj')) or 0
                gap = meta_v - real_v
                row['daily_needed'] = (gap / remaining_business_days) if (remaining_business_days > 0 and gap > 0) else 0

        # Cards "Usuário" e "Coordenador" (17/11/2026), em toda visão: o nome é sempre o da pessoa
        # selecionada, e o coordenador é quem tem cargo COORDENADOR DE VENDAS na loja dela. Só
        # exibição — simulation['coordinator'] segue sendo a coordenação do cálculo (e a reserva).
        # Coordenador e sniper continuam mostrando a própria coordenação.
        if simulation and not simulation.get('error'):
            simulation['user_name'] = target_user.get_full_name() or target_user.first_name or target_user.email
            simulation['first_name'] = target_user.first_name or simulation['user_name'].split(' ')[0]
            if target_role != ROLE_COORDENADOR and not simulation.get('is_sniper'):
                curto, completo = coordenador_para_exibir(target_user)
                if curto:
                    simulation['coordenador_exibido'] = curto
                    simulation['coordenador_exibido_completo'] = completo

        if view_mode == VIEW_SIMULADOR and standard_role and simulation and not simulation.get('error'):
            daily_metas = build_simulador_metas(simulation)
            if first_sim_load:
                prefill = build_simulador_prefill(simulation, target_role)

    context = {
        'role': role,
        'target_user': target_user,
        'target_role': target_role,
        'simulation': simulation,
        'is_superadmin': is_superadmin(current_user),
        'view_mode': view_mode,
        'view_choices': VIEW_CHOICES,
        'remaining_business_days': remaining_business_days,
        'simulator_prefill': prefill or {},
        'simulator_daily_metas': daily_metas,
    }
    # Fragmento sem os context processors do portal (menus, avisos, e-mail...):
    # o _results.html não usa nenhum deles e eram ~6 consultas a cada visão.
    return HttpResponse(render_to_string('simulator/_results.html', context))


_VISOES_PARA_COPIAR = {'projecao': VIEW_PROJECAO, 'realizado': VIEW_REALIZADO}


def _simulador_valores_json(request, target_user, target_role, has_target):
    """Valores de toda a tabela de inputs do Simulador numa visão (Projeção ou
    Realizado), para a pessoa já resolvida pelas regras de acesso do dashboard.

    Mesmo cálculo das abas Projeção/Realizado, dentro do ``realized_prefetch``
    (mapa do mês em cache), e a mesma montagem do pré-preenchimento.
    """
    visao = _VISOES_PARA_COPIAR.get((request.GET.get('visao') or '').strip().lower())
    if not visao:
        return JsonResponse({'ok': False, 'erro': 'Visão inválida: use Projeção ou Realizado.'}, status=400)
    if not has_target:
        return JsonResponse({'ok': False, 'erro': 'Selecione um usuário para copiar os valores.'}, status=400)
    if target_role not in (ROLE_CONSULTOR, ROLE_GERENTE, ROLE_COORDENADOR, ROLE_APART):
        return JsonResponse({'ok': False, 'erro': 'Este perfil não tem valores para copiar.'}, status=400)

    try:
        with realized_prefetch():
            if target_role == ROLE_APART:
                from users.models import AParteCommissionConfig
                aparte_config = AParteCommissionConfig.objects.filter(user=target_user).first()
                simulation = compute_aparte_simulation(target_user, aparte_config, {}, view_mode=visao)
            else:
                factor_set = get_factor_set(target_role)
                calcular = {
                    ROLE_CONSULTOR: compute_consultor_simulation,
                    ROLE_GERENTE: compute_gerente_simulation,
                    ROLE_COORDENADOR: compute_coordenador_simulation,
                }[target_role]
                simulation = calcular(target_user, factor_set.data, {}, view_mode=visao)
    except Exception:
        logger.exception('Simulador: falha ao calcular valores para copiar (user=%s, visao=%s)',
                         getattr(target_user, 'id', None), visao)
        return JsonResponse({'ok': False, 'erro': 'Não foi possível buscar os valores agora. '
                                                  'Tente de novo em instantes.'}, status=503)

    if not simulation or simulation.get('error'):
        erro = (simulation or {}).get('error') or 'Não há valores calculados para esta pessoa.'
        return JsonResponse({'ok': False, 'erro': erro}, status=200)

    valores = build_simulador_valores(simulation, target_role)
    return JsonResponse({
        'ok': True,
        'visao': visao,
        'valores': valores,
        'metas': build_simulador_metas(simulation),
    })


@login_required
def simulator_admin_factors(request):
    if not is_superadmin(request.user):
        messages.error(request, 'Acesso negado.')
        return redirect('simulator:dashboard')

    if request.method == 'POST':
        update_factor_sets_from_post(request.POST, request.user)
        messages.success(request, 'Fatores atualizados com sucesso.')
        return redirect('simulator:admin_factors')

    factor_sets = {
        ROLE_CONSULTOR: get_factor_set(ROLE_CONSULTOR),
        ROLE_GERENTE: get_factor_set(ROLE_GERENTE),
        ROLE_COORDENADOR: get_factor_set(ROLE_COORDENADOR),
    }

    context = {
        'factor_sets': factor_sets,
        'range_specs': FACTOR_RANGE_SPECS,
        'meta_specs': DEFAULT_META_BY_ROLE,
    }
    return render(request, 'simulator/admin_factors.html', context)


@login_required
def simulator_admin_stores(request):
    if not is_superadmin(request.user):
        messages.error(request, 'Acesso negado.')
        return redirect('simulator:dashboard')

    coordinators = get_all_coordinators()
    selected_coordinator = None
    sectors = []
    selected_sectors = []

    # Lojas de 6 pilares (sem fibra): Fixa não trava nem conta no bônus 6/7 (services.loja_exige_fixa).
    todos_setores = list(Sector.objects.all().order_by('name'))
    exige = lojas_seis_pilares(todos_setores)
    seis_pilares = [sec for sec in todos_setores if exige.get(sec.id) is False]
    sem_fixa_ids = {sec.id for sec in seis_pilares}

    coordinator_id = request.GET.get('coordinator_id')
    if coordinator_id:
        selected_coordinator = get_object_or_404(User, id=coordinator_id, is_active=True)
        sectors = todos_setores
        access = CoordinatorStoreAccess.objects.filter(coordinator=selected_coordinator).first()
        if access:
            selected_sectors = list(access.sectors.values_list('id', flat=True))

    if request.method == 'POST':
        coordinator_id = request.POST.get('coordinator_id')
        selected_coordinator = get_object_or_404(User, id=coordinator_id, is_active=True)
        sector_ids = request.POST.getlist('sectors')
        access, _ = CoordinatorStoreAccess.objects.get_or_create(coordinator=selected_coordinator)
        access.sectors.set(Sector.objects.filter(id__in=sector_ids))
        access.updated_by = request.user
        access.save()
        messages.success(request, 'Lojas atualizadas com sucesso.')
        return redirect(f"simulator:admin_stores?coordinator_id={selected_coordinator.id}")

    context = {
        'coordinators': coordinators,
        'selected_coordinator': selected_coordinator,
        'sectors': sectors,
        'selected_sectors': selected_sectors,
        'seis_pilares': seis_pilares,
        'sem_fixa_ids': sem_fixa_ids,
    }
    return render(request, 'simulator/admin_stores.html', context)


@login_required
def simulator_admin_snipers(request):
    if not is_superadmin(request.user):
        messages.error(request, 'Acesso negado.')
        return redirect('simulator:dashboard')

    if request.method == 'POST':
        sniper_id = request.POST.get('sniper_id')
        coordinator_id = request.POST.get('coordinator_id')
        sniper = get_object_or_404(User, id=sniper_id, is_active=True)

        if coordinator_id:
            coordinator = get_object_or_404(User, id=coordinator_id, is_active=True)
            SniperAssignment.objects.update_or_create(
                sniper=sniper,
                defaults={'coordinator': coordinator, 'updated_by': request.user},
            )
            messages.success(request, 'Coordenador atribuído ao sniper com sucesso.')
        else:
            SniperAssignment.objects.filter(sniper=sniper).delete()
            messages.success(request, 'Atribuição removida com sucesso.')
        return redirect('simulator:admin_snipers')

    snipers = get_all_snipers()
    coordinators = get_all_coordinators()
    assignments = {
        a.sniper_id: a.coordinator_id
        for a in SniperAssignment.objects.all()
    }

    sniper_rows = [
        {'user': sniper, 'coordinator_id': assignments.get(sniper.id)}
        for sniper in snipers
    ]

    context = {
        'sniper_rows': sniper_rows,
        'coordinators': coordinators,
    }
    return render(request, 'simulator/admin_snipers.html', context)


MESES = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro',
         'Outubro', 'Novembro', 'Dezembro']


def _ler_mes(texto):
    """'2026-12' → (2026, 12); None se não for um mês."""
    achado = re.fullmatch(r'(20\d{2})-(0[1-9]|1[0-2])', (texto or '').strip())
    return (int(achado[1]), int(achado[2])) if achado else None


@login_required
def simulator_admin_dias_uteis(request):
    """Calendário do mês: quais dias contam na projeção. Só SUPERADMIN.

    Dia marcado conta; dia de semana desmarcado é feriado, com nome opcional.
    """
    if not is_superadmin(request.user):
        messages.error(request, 'Acesso negado.')
        return redirect('simulator:dashboard')

    hoje = timezone.localdate()
    escolhido = _ler_mes(request.POST.get('mes') if request.method == 'POST' else request.GET.get('mes'))
    if request.method == 'POST' and not escolhido:
        messages.error(request, 'Mês inválido.')
        return redirect('simulator:admin_dias_uteis')
    ano, mes = escolhido or (hoje.year, hoje.month)
    ultimo = monthrange(ano, mes)[1]
    rotulo = f'{MESES[mes - 1]} de {ano}'

    if request.method == 'POST':
        volta = redirect(f"{reverse('simulator:admin_dias_uteis')}?mes={ano}-{mes:02d}")
        if request.POST.get('acao') == 'padrao':
            CalendarioDiasUteis.objects.filter(ano=ano, mes=mes).delete()
            messages.success(request, f'{rotulo} voltou ao padrão: segunda a sexta, menos os feriados nacionais.')
            return volta
        marcados = {int(d) for d in request.POST.getlist('util') if re.fullmatch(r'[0-9]{1,2}', d)}
        dias = sorted(d for d in marcados if 1 <= d <= ultimo)
        if not dias:
            messages.error(request, 'Deixe pelo menos um dia útil no mês.')
            return volta
        nomes = {}
        for d in range(1, ultimo + 1):
            nome = ' '.join(request.POST.get(f'nome_{d}', '').split())[:60]
            if nome and d not in dias and date(ano, mes, d).weekday() < 5:
                nomes[str(d)] = nome
        CalendarioDiasUteis.objects.update_or_create(
            ano=ano, mes=mes, defaults={'dias_uteis': dias, 'nomes': nomes, 'updated_by': request.user})
        messages.success(request, f'{rotulo} agora tem {len(dias)} dias úteis. A projeção já usa esse calendário; '
                                  'a Tabela da rede e as médias são recalculadas na próxima abertura.')
        return volta

    calendario = CalendarioDiasUteis.objects.select_related('updated_by').filter(ano=ano, mes=mes).first()
    uteis = calendario.dias_uteis if calendario else dias_padrao(ano, mes)
    nacionais = {d.day: nome for d, nome in feriados_nacionais(ano).items() if d.month == mes}
    nomes = {int(d): nome for d, nome in calendario.nomes.items()} if calendario else nacionais
    dias = []
    for numero in range(1, ultimo + 1):
        dia = date(ano, mes, numero)
        dias.append({
            'numero': numero, 'data': dia, 'util': numero in uteis, 'fim_de_semana': dia.weekday() >= 5,
            'sabado': dia.weekday() == 5, 'nome': nomes.get(numero) or nacionais.get(numero, ''),
            'nacional': numero in nacionais, 'passou': dia < hoje, 'hoje': dia == hoje,
        })
    # Passados até ontem: mês encerrado conta inteiro; mês futuro, nada.
    if (ano, mes) == (hoje.year, hoje.month):
        passados = contar(uteis, hoje)[0]
    else:
        passados = len(uteis) if date(ano, mes, ultimo) < hoje else 0
    anterior = (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    seguinte = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return render(request, 'simulator/admin_dias_uteis.html', {
        'mes': f'{ano}-{mes:02d}', 'rotulo': rotulo, 'dias': dias, 'calendario': calendario,
        'vazios': range(date(ano, mes, 1).weekday()),
        'total': len(uteis), 'passados': passados, 'faltam': len(uteis) - passados,
        'mes_atual': (ano, mes) == (hoje.year, hoje.month),
        'anterior': '%d-%02d' % anterior if anterior[0] >= 2000 else '',
        'seguinte': '%d-%02d' % seguinte if seguinte[0] <= 2099 else '',
    })


@login_required
def simulator_tabela(request):
    """Tabela da rede: realizado, projeção, diferença e o motivo, por colaborador.

    Mesma porta e mesmo recorte de visão do comissionamento — é o mesmo dado,
    só disposto em tabela e com as duas visões lado a lado.
    """
    # Importes locais: `users` já importa `simulator`, então subir esses módulos
    # no topo fecharia um ciclo.
    from users.commission_views import (
        MONTH_NAMES_PT, pode_ver_comissionamento,
        get_user_role as get_commission_role,
    )
    from users.commission_projection_views import _scope_rows
    from .tabela import get_tabela_dataset, resumir

    user = request.user
    if not pode_ver_comissionamento(user):
        messages.error(request, 'O comissionamento fica disponível para gerentes e '
                                'coordenadores.')
        return redirect('home')

    viewer_role = get_commission_role(user)
    dataset = get_tabela_dataset(force_refresh=request.GET.get('refresh') == '1')
    rows, _referencia = _scope_rows(user, viewer_role, dataset['rows'])

    generated_at = dataset['generated_at']
    role_counts: dict = {}
    for row in rows:
        role_counts[row['role_key']] = role_counts.get(row['role_key'], 0) + 1

    from .averages import ROLE_LABELS as LABELS, ROLE_ORDER
    context = {
        'rows': rows,
        'summary': resumir(rows),
        'coordinator_options': sorted({r['coordinator'] for r in rows if r['coordinator']}),
        'sector_options': sorted({r['sector'] for r in rows if r['sector']}),
        'role_filters': [
            {'key': key, 'label': LABELS[key], 'count': role_counts[key]}
            for key in ROLE_ORDER if role_counts.get(key)
        ],
        'status': dataset['status'],
        'is_stale': dataset['is_stale'],
        'generated_at': generated_at,
        'reference_label': (
            f"{MONTH_NAMES_PT.get(generated_at.month, generated_at.month)} {generated_at.year}"
            if generated_at else ''
        ),
        'sem_dados': sum(1 for r in rows if not r['has_data']),
    }
    return render(request, 'simulator/tabela.html', context)
