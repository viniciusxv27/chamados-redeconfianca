"""Injeta o popup pendente do usuário em todas as páginas do portal.

Regras (herdadas do gate original da Pesquisa de Clima):
- Enquanto um popup ainda pode ser pulado, ele aparece apenas na home.
- Quando um popup passa a bloquear, ele aparece em qualquer página (menos as
  essenciais), sem opção de pular — travando a navegação de quem não concluiu.
- Nada aparece enquanto a pessoa ainda precisa bater o ponto: a jornada vem
  primeiro, o comunicado depois.
"""

# Prefixos de caminho onde um popup bloqueante nunca pode aparecer, senão o
# usuário não conseguiria concluir a tarefa nem sair do portal.
ESSENTIAL_PREFIXES = ('/admin', '/login', '/logout', '/static', '/media')

# A tela de ponto e a de bloqueio de jornada entram na mesma lista por um
# motivo concreto: sem isso as duas travas se mordiam. O popup exigia o "de
# acordo" para liberar o portal, o bloqueio de jornada exigia a batida do ponto
# para liberar o portal, e a batida ficava atrás do popup. Ninguém entrava.
PONTO_PREFIXES = ('/ponto/', '/api/tangerino/')


def _e_superadmin(user):
    return bool(user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN')


def _is_essential(path):
    return any(path.startswith(p) for p in ESSENTIAL_PREFIXES + PONTO_PREFIXES)


def _deve_bater_ponto(user):
    """A pessoa está com a jornada trancada agora (falta bater o ponto)?

    Lê a mesma decisão que o middleware de jornada guardou em cache, então na
    prática não custa consulta nenhuma. Em qualquer erro responde ``False`` —
    é o mesmo lado para o qual `decidir_bloqueio` já falha: sem dado confiável,
    não se inventa bloqueio.
    """
    try:
        from tangerino.middleware import decisao_da_jornada

        if user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN':
            return False
        return bool(decisao_da_jornada(user))
    except Exception:
        return False


def pendentes(user):
    """Popups no ar, para a audiência de ``user`` e ainda não concluídos, na ordem.

    [{'id', 'modo', 'depois', 'acao'}] — dado pronto, guardado no cache por página
    (core/cache_por_pagina.py): o mesmo cálculo servia ao bloqueio de curso e ao
    gate, em toda página, com uma consulta por checker. Responder o popup, ler o
    comunicado, assinar o documento, concluir a trilha etc. sobem a versão e a
    lista é refeita na hora. Com bloqueante pendente, vale só 10 s (os checkers de
    acess e rotina_adm têm cache próprio de 15 s no processo). Erro sobe para quem chama,
    que trata como "nada pendente" (fail-open) — e nada é guardado.
    """
    from core.cache_por_pagina import guardado

    def calcular():
        from .models import PortalPopup
        itens = []
        # Sem prefetch: quando o popup é target_all (caso do clima), applies_to
        # retorna sem tocar nas relações — prefetch aqui só adicionaria queries.
        for popup in PortalPopup.objects.filter(is_active=True).order_by('order', 'id'):
            if popup.is_within_window() and popup.applies_to(user) and not popup.is_completed_by(user):
                itens.append({'id': popup.pk, 'modo': popup.blocking_mode, 'depois': popup.block_after,
                              'acao': popup.action_url or ''})
        return itens
    return guardado(user, 'popups.pendentes', calcular, areas=('popups', 'acessos'),
                    segundos=lambda itens: 10 if any(_bloqueia_agora(i) for i in itens) else 60)


def _bloqueia_agora(item):
    from .models import PortalPopup
    return PortalPopup(blocking_mode=item['modo'], block_after=item['depois']).is_blocking_now()


def tem_popup_bloqueante_pendente(user):
    """Há um popup BLOQUEANTE pendente para o usuário agora? (independe da rota)

    Outras travas do portal chamam isto para CEDER a vez ao comunicado —
    "primeiro o comunicado, depois o resto". Ex.: o bloqueio de curso não
    redireciona enquanto um comunicado obrigatório não foi lido, senão as duas
    travas se mordem (o popup cobre a tela do curso e, ao abrir o comunicado, o
    curso jogava a pessoa de volta). Falha para ``False`` — na dúvida, não
    inventa prioridade.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if _e_superadmin(user):
        return False
    try:
        return any(_bloqueia_agora(item) for item in pendentes(user))
    except Exception:
        return False


def avisos_ocultos_do_superadmin(user):
    """O que a regra "nada trava o SUPERADMIN" deixou de mostrar a ele (botão da home).

    [{titulo, texto, url, rotulo, icone, bloqueante}] — os popups do portal no ar para a
    audiência dele e ainda não concluídos, e a pergunta do Acess sobre login com erro.
    Falha para lista vazia.
    """
    if not (user and getattr(user, 'is_authenticated', False) and _e_superadmin(user)):
        return []
    itens = []
    try:
        from .models import PortalPopup
        for popup in PortalPopup.objects.filter(is_active=True).order_by('order', 'id'):
            if popup.is_within_window() and popup.applies_to(user) and not popup.is_completed_by(user):
                itens.append({'titulo': popup.title, 'texto': popup.message, 'url': popup.action_url or '',
                              'rotulo': popup.action_label or 'Abrir', 'icone': 'fa-window-maximize',
                              'bloqueante': popup.is_blocking_now()})
    except Exception:
        pass
    try:
        from acess.popup_login import campanha_pendente
        campanha = campanha_pendente(user)
        if campanha:
            itens.append({'titulo': campanha.get('titulo') or 'Login com erro', 'texto': campanha.get('pergunta') or '',
                          'url': '/?ver_avisos=1', 'rotulo': 'Responder', 'icone': 'fa-key', 'bloqueante': False})
    except Exception:
        pass
    return itens


def _com_popup_do_acess(ctx, user, is_home):
    """Na home, sem popup de /popups/ na vez: o popup "login com erro" do Acess, se houver.

    Fica atrás dos popups daqui (um por vez, sem sobrepor) e só roda na home — nas outras páginas não
    custa nada. Qualquer erro some com ele em silêncio, como o resto desta camada.
    """
    if not is_home:
        return ctx
    try:
        from acess.popup_login import campanha_pendente
        campanha = campanha_pendente(user)
    except Exception:
        campanha = None
    return dict(ctx, acess_popup_login=campanha) if campanha else ctx


def portal_popup_gate(request):
    """O gate de /popups/ e, na home, o aviso de C$ para aprovar (prizes/aprovacao_cs.py, 04/12/2026)."""
    ctx = _gate_dos_popups(request)
    resolver = getattr(request, 'resolver_match', None)
    if not (resolver and resolver.url_name == 'home' and not resolver.namespace):
        return ctx
    # Escala dos grupos para a Diretoria aprovar (tangerino/aprovacao_escala.py, 10/12/2026): entra mesmo com outro
    # popup na fila — o script dele espera os outros fecharem (um popup por vez na tela).
    try:
        from tangerino.aprovacao_escala import popup_para
        escala = popup_para(getattr(request, 'user', None))
    except Exception:
        escala = None
    if escala:
        ctx = dict(ctx, escala_aprovar_popup=escala)
    if ctx.get('portal_popup') or ctx.get('acess_popup_login'):
        return ctx                      # um popup por vez
    try:
        from prizes.aprovacao_cs import pendentes_para_aprovar
        cs = pendentes_para_aprovar(getattr(request, 'user', None))
    except Exception:
        cs = None
    return dict(ctx, cs_aprovar_popup=cs) if cs else ctx


def _gate_dos_popups(request):
    empty = {'portal_popup': None, 'portal_popup_blocking': False}

    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return empty

    path = request.path or ''
    resolver = getattr(request, 'resolver_match', None)
    is_home = bool(resolver) and resolver.url_name == 'home' and not resolver.namespace

    # Nenhum popup nem trava para o SUPERADMIN (23/11/2026). Ele vê o que ficou de
    # fora pelo botão "avisos não mostrados" da home; o "Mostrar como popup" de lá
    # (?ver_avisos=1) abre o popup na home, sempre pulável.
    so_pulavel = False
    if _e_superadmin(user):
        if not (is_home and request.GET.get('ver_avisos') == '1'):
            return empty
        so_pulavel = True

    if _is_essential(path):
        return empty

    # Comunicado só depois do ponto batido: primeiro a pessoa regulariza a
    # jornada, aí o portal cobra o "de acordo".
    if _deve_bater_ponto(user):
        return empty

    try:
        from .models import PortalPopup

        def on_action_page(item):
            return bool(item['acao']) and path.startswith(item['acao'])

        pending = pendentes(user)
        if not pending:
            return _com_popup_do_acess(empty, user, is_home)

        # Bloqueantes têm prioridade e são exigidos em sequência (por 'order').
        # Se o usuário está na página de ação do primeiro bloqueante pendente,
        # libera a navegação para ele concluir a tarefa — sem deixar um segundo
        # bloqueante prender justamente essa página.
        for item in pending:
            if _bloqueia_agora(item):
                if on_action_page(item):
                    return empty
                return {'portal_popup': PortalPopup.objects.get(pk=item['id']),
                        'portal_popup_blocking': not so_pulavel}

        # Nenhum bloqueante pendente: mostra o primeiro pulável, apenas na home.
        if is_home:
            first = pending[0]
            if not on_action_page(first):
                return {'portal_popup': PortalPopup.objects.get(pk=first['id']), 'portal_popup_blocking': False}
        return empty
    except Exception:
        # Nunca prende o usuário no portal por erro nesta camada.
        return empty
