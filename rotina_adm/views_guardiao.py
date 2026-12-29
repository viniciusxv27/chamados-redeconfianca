"""Telas da Missão Guardião (26/11/2026) dentro da Rotina ADM. Regras em ``guardiao.py``.

Acesso igual ao resto da Rotina ADM: o Visualizador vê a própria missão (a loja é o setor principal) e
registra o que é da loja dele; Gestor e SUPERADMIN escolhem o Guardião (?pessoa=), lançam a Segurança de Estoque,
avaliam as fotos da Organização de Loja e fecham o mês (validação do DP e homologação).
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from users.models import User

from . import guardiao, guardiao_fotos, guardiao_ideias, ranking, servicos
from .models import ContagemEstoque, EvidenciaGuardiao, LancamentoGuardiao, MissaoAgenda
from .permissoes import e_superadmin, exige_acesso, papel, pode_gerir, pode_marcar as _pode_marcar, tem_varias_lojas

ABAS = (
    ('visao', 'Visão geral', 'fa-gem'),
    ('missoes', 'Minhas missões', 'fa-check'),
    ('inovar', 'Inovar', 'fa-lightbulb'),
    ('lvut', 'Proteção LVUT', 'fa-shield-alt'),
    ('agenda', 'Agenda de Missões', 'fa-calendar-alt'),
    ('destaque', 'Guardiões em Destaque', 'fa-star'),
)
# A Gestão de Mercadorias (views_chips.py) era a última aba daqui; desde 18/12/2026 é um item do menu de cima da
# Rotina ADM, ao lado da Missão Guardião (a URL continua /rotina-adm/guardiao/chips/).


def _pessoa(request):
    """Visualizador: ele mesmo. Gestor/SUPERADMIN: o pedido, ou ele (se é de loja), ou o primeiro Guardião."""
    if not pode_gerir(request.user):
        return request.user
    pedido = request.GET.get('pessoa') or request.POST.get('pessoa') or ''
    if pedido.isdigit():
        p = User.objects.filter(pk=int(pedido), is_active=True).select_related('sector').first()
        if p:
            return p
    if servicos.e_loja(request.user.sector):
        return request.user
    return guardiao.guardioes().order_by('first_name', 'last_name').first() or request.user


def _mes(request):
    return (request.GET.get('mes') or request.POST.get('mes') or '').strip()


def _lojas(request, pessoa):
    """(lojas da pessoa, a escolhida na tela). Num envio para loja que não é dela, a escolhida é None."""
    lojas = servicos.lojas_da_pessoa(pessoa)
    return lojas, servicos.loja_pedida(request, lojas)


def _url(aba, pessoa=None, mes='', ancora='', loja=None):
    nome = 'rotina_adm:guardiao' if aba == 'visao' else f'rotina_adm:guardiao_{aba}'
    params = {}
    if pessoa is not None:
        params['pessoa'] = pessoa.id
    if mes:
        params['mes'] = mes
    if loja is not None:
        params['loja'] = loja.id
    return reverse(nome) + (f'?{urlencode(params)}' if params else '') + (f'#{ancora}' if ancora else '')


def _volta(request, pessoa, padrao='visao'):
    aba = request.POST.get('aba') or padrao
    if aba not in dict((a[0], a) for a in ABAS):
        aba = padrao
    lojas, loja = _lojas(request, pessoa)
    return redirect(_url(aba, pessoa if pode_gerir(request.user) else None, _mes(request),
                         request.POST.get('ancora') or '', loja if len(lojas) > 1 else None))


@login_required
@exige_acesso()
def guardiao_tela(request, aba='visao', extra=None):
    pessoa = _pessoa(request)
    mes = _mes(request)
    gestor = pode_gerir(request.user)
    lojas, loja = _lojas(request, pessoa)
    principal = servicos.loja_principal(pessoa)
    dados = guardiao.calcular(pessoa, mes, loja=loja)
    media = guardiao.media_das_lojas(pessoa, mes, pronto=dados) if len(lojas) > 1 else None
    # O que se compara com o ranking e com o mês homologado: a média das lojas ou, sem ela, a loja principal.
    no_ranking = media['total'] if media else (dados['total'] if dados['loja'] == principal else None)
    mes_escolhido = f'{dados["inicio"].year:04d}-{dados["inicio"].month:02d}'
    contexto = {
        **dados, 'aba': 'guardiao', 'aba_g': aba, 'abas': ABAS, 'gestor': gestor,
        'superadmin': e_superadmin(request.user), 'papel': papel(request.user),
        'mes': mes_escolhido, 'meses': ranking.meses_para_escolher(),
        'mes_atual': dados['inicio'] == timezone.localdate().replace(day=1),
        'q': urlencode({**({'pessoa': pessoa.id} if gestor else {}), **({'mes': mes} if mes else {}),
                        **({'loja': dados['loja'].id} if len(lojas) > 1 else {})}),
        'lojas': lojas if len(lojas) > 1 else [], 'varias_lojas': tem_varias_lojas(request.user),
        'media_lojas': media, 'loja_extra': dados['loja'] != principal, 'loja_principal': principal,
        'proprio': pessoa.id == request.user.id,
        'pode_marcar': _pode_marcar(request.user, dados['loja']),
        'categorias': ContagemEstoque.CATEGORIAS, 'origens': MissaoAgenda.ORIGENS,
        'por_contagem': guardiao.por_contagem_txt(dados['inicio']),
        'pilares_def': guardiao.PILARES,
        'homologado': False,
        'inovar_fila': guardiao_ideias.na_fila(request.user),
    }
    fech = guardiao.fechamento(dados['inicio'])
    if fech is not None and fech.homologado_em:
        # Mês homologado: vale o que foi guardado. A tela continua mostrando a conta de hoje, missão a missão.
        meu = next((l for l in fech.linhas if l['id'] == pessoa.id), None)
        contexto['homologado'] = True
        contexto['homologado_em'] = fech.homologado_em
        contexto['homologado_total'] = guardiao.fmt(meu['total']) if meu else ''
        contexto['homologado_difere'] = bool(meu and no_ranking is not None and abs(meu['total'] - no_ranking) >= 0.01)
    sufixo = f'?{contexto["q"]}' if contexto['q'] else ''
    for c in dados.get('cartoes', []):
        if c['manual']:
            c['href'] = reverse('rotina_adm:guardiao_agenda') + sufixo
        elif c['link'] == 'lvut':
            c['href'] = reverse('rotina_adm:guardiao_lvut') + sufixo
        elif c['link'].startswith('missoes#'):
            c['href'] = reverse('rotina_adm:guardiao_missoes') + sufixo + '#' + c['link'][8:]
        else:
            c['href'] = c['link']
    if gestor:
        contexto['guardioes'] = list(guardiao.guardioes().order_by('first_name', 'last_name'))
        if pessoa not in contexto['guardioes']:
            contexto['guardioes'].insert(0, pessoa)
    if aba == 'inovar':
        contexto.update(guardiao_ideias.contexto(request.user, pessoa, dados['inicio'], dados['fim']))
        contexto['m'] = dados['por_chave'].get('melhoria')
        contexto['minimo'] = guardiao.MELHORIA_MINIMO
        if contexto['envia']:
            contexto.update(guardiao_ideias.formulario(request.user))
        contexto.update(extra or {})
    if aba == 'destaque':
        rk = guardiao.ranking_do_mes(mes)
        contexto['ranking'] = rk['linhas']
        contexto['podio'] = guardiao.podio(rk['linhas'], rk['inicio'])
        contexto['fechamento'] = rk['fechamento']
        contexto['destaque_minimo'] = guardiao.DESTAQUE_MINIMO
        contexto['premios'] = guardiao.PREMIOS
        contexto['jornada'] = guardiao.jornada_do_ciclo(pessoa, rk['inicio'])
        contexto['bonificacao'] = [{'nome': n[1], 'classe': n[2], 'icone': n[3], 'texto': guardiao.BONIFICACAO[n[2]]}
                                   for n in guardiao.NIVEIS]
        if gestor and dados['regras_novas']:
            contexto['pode_fechar'] = not guardiao.erro_para_fechar(rk['inicio'])
            contexto['fotos_sem_avaliacao'] = guardiao.fotos_sem_avaliacao(rk['inicio'])
        contexto['minha_linha'] = next((l for l in rk['linhas'] if l['pessoa'].id == pessoa.id), None)
        # Embaixo do pódio, as barras dos demais (com a pessoa em destaque); ao lado, as faixas (NIVEIS).
        no_podio = {l['pessoa'].id for l in contexto['podio']}
        contexto['demais'] = [l for l in rk['linhas'] if l['pessoa'].id not in no_podio]
        # Faixa do card: a do ranking (que é a homologada, quando o mês já fechou).
        contexto['faixas'] = guardiao.faixas(contexto['minha_linha']['total'] if contexto['minha_linha'] else dados['total'])
        contexto['marcos'] = [n[0] for n in guardiao.NIVEIS[1:] if n[0] < 100]  # 100 é a borda da barra
        lider = rk['linhas'][0]['total'] if rk['linhas'] else 0
        for l in rk['linhas']:
            l['atras_do_lider'] = guardiao.fmt(max(lider - l['total'], 0))
            l['pct_total'] = round(min(max(l['total'], 0), 100), 1)
            for pl in l['pilares']:
                pl['w'] = round(pl['pct'] * pl['maximo'] / 100, 2)  # largura na barra de 0 a 100 pontos
    if aba == 'lvut' and dados['loja'] is not None:
        contexto['estoque_semana'] = servicos.contagem_estoque(dados['loja'])
    if aba == 'agenda':
        hoje = timezone.localdate()
        if dados['loja'] is not None:
            contexto['checklist_hoje'] = servicos.itens_do_dia(dados['loja'], hoje)
            contexto['checklist_feitos'] = sum(1 for l in contexto['checklist_hoje'] if l['marcacao'])
        agenda = servicos.agenda_da_semana(pessoa, hoje - timedelta(days=hoje.weekday()))
        contexto['rotina_hoje'] = next((d for d in agenda['dias'] if d['hoje']), None) if agenda else None
    if not dados['loja']:
        contexto['sem_loja'] = True
    return render(request, f'rotina_adm/guardiao/{aba}.html', contexto)


def guardiao_codigo(request):
    """/rotina-adm/guardiao/codigo/ saiu em 27/11/2026: o link antigo cai na Visão geral (com a pessoa e o mês)."""
    destino = reverse('rotina_adm:guardiao')
    return redirect(destino + (f'?{request.GET.urlencode()}' if request.GET else ''))


@login_required
@exige_acesso()
@require_POST
def guardiao_lancar(request):
    """CheckLojas (a loja registra) e Estoque Total (quem gere lança o %)."""
    pessoa = _pessoa(request)
    lojas, loja = _lojas(request, pessoa)
    acao = request.POST.get('acao') or ''
    gestor = pode_gerir(request.user)
    inicio, fim, hoje = guardiao.periodo(_mes(request))
    if loja is None:
        messages.error(request, 'Você só lança na sua loja.' if lojas else 'Este Guardião não tem loja nos setores.')
        return _volta(request, pessoa, 'missoes')
    if guardiao.homologado(inicio):
        messages.error(request, MES_HOMOLOGADO)
        return _volta(request, pessoa, 'missoes')

    if acao == 'checklojas':
        if not _pode_marcar(request.user, loja):
            messages.error(request, 'Você só registra o CheckLojas da sua loja.')
        elif inicio != hoje.replace(day=1) and not gestor:
            messages.error(request, 'O CheckLojas se registra dentro do próprio mês.')
        else:
            data = hoje if inicio == hoje.replace(day=1) else _data(request.POST.get('data'), fim)
            LancamentoGuardiao.objects.update_or_create(
                loja=loja, competencia=inicio, missao=LancamentoGuardiao.CHECKLOJAS,
                defaults={'data': min(data, fim), 'observacao': (request.POST.get('observacao') or '').strip()[:2000],
                          'lancado_por': request.user})
            messages.success(request, f'CheckLojas de {inicio:%m/%Y} registrado: +5 pontos na Missão Guardião!')
    elif acao == 'estoque_total':
        if not gestor:
            messages.error(request, 'Só quem gere lança o resultado do inventário.')
        else:
            novo = guardiao.ciclo_novo(inicio)
            valor = _pct(request.POST.get('valor'))
            chips = _pct(request.POST.get('valor_chips')) if novo else None
            if novo and (valor is None or chips is None):
                messages.error(request, 'Informe os dois índices em % (de 0 a 100): o dos chips e o das demais categorias.')
            elif valor is None:
                messages.error(request, 'Informe a conformidade em % (de 0 a 100).')
            else:
                LancamentoGuardiao.objects.update_or_create(
                    loja=loja, competencia=inicio, missao=LancamentoGuardiao.ESTOQUE_TOTAL,
                    defaults={'data': _data(request.POST.get('data'), min(hoje, fim)), 'valor': valor, 'valor_chips': chips,
                              'observacao': (request.POST.get('observacao') or '').strip()[:2000],
                              'lancado_por': request.user})
                texto = f'chips {guardiao.fmt(chips)}% e demais {guardiao.fmt(valor)}%' if novo else f'{guardiao.fmt(valor)}%'
                messages.success(request, f'Contagem do estoque de {loja.name} em {inicio:%m/%Y}: {texto}.')
    elif acao in ('remover_checklojas', 'remover_estoque_total'):
        if not gestor:
            messages.error(request, 'Só quem gere remove um lançamento.')
        else:
            missao = LancamentoGuardiao.CHECKLOJAS if acao == 'remover_checklojas' else LancamentoGuardiao.ESTOQUE_TOTAL
            LancamentoGuardiao.objects.filter(loja=loja, competencia=inicio, missao=missao).delete()
            messages.success(request, 'Lançamento removido.')
    else:
        messages.error(request, 'Ação inválida.')
    return _volta(request, pessoa, 'missoes')


MES_HOMOLOGADO = 'Este mês já foi homologado e não muda mais. Se precisar corrigir, um SUPERADMIN reabre em Guardiões em Destaque.'


def _pct(texto):
    """'92,5' → Decimal('92.50'); vazio, texto ou fora de 0 a 100 → None."""
    try:
        valor = Decimal((texto or '').replace(',', '.').strip())
    except InvalidOperation:
        return None
    return valor.quantize(Decimal('0.01')) if valor.is_finite() and 0 <= valor <= 100 else None


def _data(texto, padrao):
    try:
        return date.fromisoformat(texto or '')
    except ValueError:
        return padrao


@login_required
@exige_acesso()
@require_POST
def guardiao_contagem(request):
    """Registra a contagem LVUT de uma categoria (hoje), pela tela da Proteção LVUT."""
    pessoa = _pessoa(request)
    _todas, loja = _lojas(request, pessoa)
    if loja is None or not _pode_marcar(request.user, loja):
        messages.error(request, 'Você só registra a contagem da sua loja.')
        return _volta(request, pessoa, 'lvut')
    categoria = request.POST.get('categoria') or ''
    itens, divergencias, erro = servicos.numeros_da_contagem(request.POST)
    if categoria not in dict(ContagemEstoque.CATEGORIAS):
        messages.error(request, 'Escolha a categoria contada.')
    elif erro:
        messages.error(request, erro)
    else:
        c = ContagemEstoque.objects.create(loja=loja, categoria=categoria, data=timezone.localdate(),
                                           divergencias=divergencias, itens_contados=itens, feito_por=request.user,
                                           observacao=(request.POST.get('observacao') or '').strip()[:2000])
        if c.divergencias:
            messages.success(request, f'Contagem de {c.get_categoria_display()} registrada com {c.divergencias} '
                                      'divergência(s): a conquista fica bloqueada e a Recuperação LVUT perde pontos até a '
                                      'regularização.')
        else:
            messages.success(request, f'Contagem de {c.get_categoria_display()} registrada sem divergência: '
                                      f'+{guardiao.por_contagem_txt(c.data.replace(day=1))} na Missão Guardião!')
    return _volta(request, pessoa, 'lvut')


@login_required
@exige_acesso()
@require_POST
def guardiao_regularizar(request, contagem_id):
    """Dá as divergências de uma contagem como regularizadas (o número original fica)."""
    contagem = get_object_or_404(ContagemEstoque, pk=contagem_id)
    pessoa = _pessoa(request)
    if not _pode_marcar(request.user, contagem.loja):
        messages.error(request, 'Você só regulariza a contagem da sua loja.')
    elif not contagem.divergencias or contagem.regularizada_em:
        messages.error(request, 'Esta contagem não tem divergência em aberto.')
    else:
        texto = (request.POST.get('regularizacao') or '').strip()[:2000]
        if not texto:
            messages.error(request, 'Conte o que foi feito para regularizar (é a evidência).')
        else:
            contagem.regularizada_em = timezone.now()
            contagem.regularizada_por = request.user
            contagem.regularizacao = texto
            contagem.save(update_fields=['regularizada_em', 'regularizada_por', 'regularizacao'])
            messages.success(request, f'Divergências de {contagem.get_categoria_display()} regularizadas: '
                                      'conquista recuperada!')
    return _volta(request, pessoa, 'lvut')


@login_required
@exige_acesso()
@require_POST
def guardiao_missao(request):
    """Agenda de Missões: incluir, mover entre colunas e excluir missão manual."""
    pessoa = _pessoa(request)
    acao = request.POST.get('acao') or ''
    gestor = pode_gerir(request.user)
    if acao == 'nova':
        if pessoa.id != request.user.id and not gestor:
            messages.error(request, 'Você só inclui missões na sua agenda.')
            return _volta(request, pessoa, 'agenda')
        titulo = (request.POST.get('titulo') or '').strip()[:200]
        prazo = _data(request.POST.get('prazo'), None)
        origem = request.POST.get('origem') if request.POST.get('origem') in dict(MissaoAgenda.ORIGENS) else MissaoAgenda.GERENTE
        if not titulo or prazo is None:
            messages.error(request, 'Escreva a missão e o prazo.')
        else:
            MissaoAgenda.objects.create(pessoa=pessoa, titulo=titulo, origem=origem, prazo=prazo, criado_por=request.user)
            messages.success(request, 'Missão incluída na agenda.')
        return _volta(request, pessoa, 'agenda')

    obj = get_object_or_404(MissaoAgenda, pk=request.POST.get('missao') or 0)
    if obj.pessoa_id != request.user.id and not gestor:
        messages.error(request, 'Esta missão não é sua.')
    elif acao == 'mover':
        status = request.POST.get('status')
        if status in dict(MissaoAgenda.STATUS):
            obj.status = status
            obj.cumprida_em = timezone.now() if status == MissaoAgenda.CUMPRIDA else None
            obj.save(update_fields=['status', 'cumprida_em', 'atualizado_em'])
    elif acao == 'excluir':
        obj.delete()
        messages.success(request, 'Missão excluída.')
    return _volta(request, obj.pessoa, 'agenda')


@login_required
@exige_acesso()
@require_POST
def guardiao_foto(request):
    """Organização de Loja: a loja envia e exclui fotos; quem gere aprova ou reprova."""
    pessoa = _pessoa(request)
    acao = request.POST.get('acao') or ''
    gestor = pode_gerir(request.user)
    hoje = timezone.localdate()

    if acao == 'enviar':
        _todas, loja = _lojas(request, pessoa)
        inicio, _fim, _hoje = guardiao.periodo(_mes(request))
        if loja is None or not _pode_marcar(request.user, loja):
            messages.error(request, 'Você só envia as fotos da sua loja.')
        elif not guardiao.ciclo_novo(inicio):
            messages.error(request, 'A Organização de Loja vale a partir de dezembro/2026.')
        elif inicio != hoje.replace(day=1):
            messages.error(request, 'O prazo das fotos é o último dia do mês: este mês já fechou.')
        else:
            n, erros = guardiao_fotos.enviar(loja, inicio, request.POST.get('ambiente') or '',
                                             request.FILES.getlist('fotos'), request.user)
            if n:
                messages.success(request, f'{n} foto{"s" if n > 1 else ""} enviada{"s" if n > 1 else ""}: '
                                          'agora é com a aprovação de Operações.')
            for erro in erros:
                messages.error(request, erro)
        return _volta(request, pessoa, 'missoes')

    ev = get_object_or_404(EvidenciaGuardiao.objects.select_related('loja'),
                           pk=int(request.POST['foto']) if (request.POST.get('foto') or '').isdigit() else 0)
    if guardiao.homologado(ev.competencia):
        messages.error(request, MES_HOMOLOGADO)
    elif acao == 'excluir':
        if not _pode_marcar(request.user, ev.loja):
            messages.error(request, 'Esta foto é de outra loja.')
        elif ev.competencia != hoje.replace(day=1):
            messages.error(request, 'O mês desta foto já fechou: ela fica guardada.')
        elif ev.status != EvidenciaGuardiao.PENDENTE:
            messages.error(request, 'Foto já avaliada fica guardada. Envie outra se precisar trocar.')
        else:
            guardiao_fotos.excluir(ev)
            messages.success(request, 'Foto excluída.')
    elif acao in ('aprovar', 'reprovar'):
        if not gestor:
            messages.error(request, 'Só Operações avalia as fotos.')
        else:
            erro = guardiao_fotos.avaliar(ev, acao == 'aprovar', request.POST.get('motivo'), request.user)
            if erro:
                messages.error(request, erro)
            else:
                messages.success(request, f'Foto de {ev.loja.name} {"aprovada" if acao == "aprovar" else "reprovada"}.'
                                          + (' O ADM foi avisado.' if ev.avisados else ''))
    else:
        messages.error(request, 'Ação inválida.')
    return _volta(request, pessoa, 'missoes')


@login_required
@exige_acesso(gerir=True)
@require_POST
def guardiao_fechamento(request):
    """Fechamento do mês: validação do DP, homologação por Operações e reabertura (só SUPERADMIN)."""
    pessoa = _pessoa(request)
    acao = request.POST.get('acao') or ''
    inicio, _fim, _hoje = guardiao.periodo(_mes(request))
    if acao == 'validar_dp':
        erro = guardiao.validar_dp(inicio, request.user)
        ok = 'Assiduidade do mês registrada como validada pelo DP.'
    elif acao == 'homologar':
        erro = guardiao.homologar(inicio, request.user)
        ok = f'Missão Guardião de {inicio:%m/%Y} homologada: o ranking do mês está guardado.'
    elif acao == 'reabrir':
        erro = '' if e_superadmin(request.user) else 'Só o SUPERADMIN reabre um mês homologado.'
        ok = 'Mês reaberto: os pontos voltam a ser calculados na hora.'
        if not erro and not guardiao.reabrir(inicio):
            erro = 'Este mês não tem fechamento para reabrir.'
    else:
        erro, ok = 'Ação inválida.', ''
    if erro:
        messages.error(request, erro)
    else:
        messages.success(request, ok)
    return _volta(request, pessoa, 'destaque')


def _inovar(request):
    """A aba Inovar, na loja que a pessoa estava vendo."""
    lojas, loja = _lojas(request, request.user)
    return _url('inovar', loja=loja if len(lojas) > 1 else None)


@login_required
@exige_acesso()
def guardiao_ideia(request, pk=None):
    """O Guardião envia (sem ``pk``) ou edita a própria ideia. Recusada, a aba volta com o que foi digitado."""
    from impulso.models import Ideia
    volta = _inovar(request)
    if not guardiao_ideias.envia(request.user):
        messages.error(request, 'Por aqui enviam os Guardiões das lojas. Quem participa do Impulso usa o Inovar de lá.')
        return redirect(volta)
    ideia = None
    if pk is not None:
        ideia = get_object_or_404(Ideia, pk=pk, autor=request.user)
        if not ideia.editavel:
            messages.error(request, 'Esta ideia já foi avaliada e não pode mais ser editada.')
            return redirect(volta)
    escolhidos = list(ideia.participantes.values_list('pk', flat=True)) if ideia else []
    if request.method == 'POST':
        salva, erro = guardiao_ideias.gravar(request, volta, ideia)
        if not erro:
            messages.success(request, 'Ideia atualizada.' if ideia else 'Ideia enviada. Agora é esperar a avaliação.')
            return redirect(volta)
        messages.error(request, erro)
        ideia, escolhidos = salva, [int(x) for x in request.POST.getlist('participantes') if x.isdigit()]
    elif ideia is None:
        return redirect(volta)
    return guardiao_tela(request, 'inovar', guardiao_ideias.formulario(request.user, ideia, escolhidos))


@login_required
@exige_acesso(gerir=True)
@require_POST
def guardiao_ideia_avaliar(request, pk):
    feito, erro = guardiao_ideias.avaliar(request.user, pk, request.POST, _url('inovar'))
    messages.error(request, erro) if erro else messages.success(request, feito)
    return redirect(_url('inovar', mes=_mes(request)))
