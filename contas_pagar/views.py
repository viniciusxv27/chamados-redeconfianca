import json
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from users.models import User

from . import mysql, regras, servicos
from .models import (AcessoContasPagar, Categoria, ConfiguracaoContasPagar, ContaBancaria, LogContasPagar,
                     Rascunho)
from .permissoes import (CONFIGURADOR, CONSULTA, OPERADOR, SUPERADMIN, contexto, e_superadmin, exige,
                         pode_operar)

MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
         'outubro', 'novembro', 'dezembro']
DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
DIAS_CURTOS = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
MAX_DIAS_PAINEL = 400
MAX_ARQUIVO = 15 * 1024 * 1024


def _ctx(request, aba, **extra):
    c = _casca_financeiro(request)
    c.update(contexto(request.user))
    c['cp_aba'] = aba
    c.update(extra)
    return c


def _casca_financeiro(request):
    """Menu do Financeiro em volta da tela (07/12/2026: "Contas a Pagar" virou "Fluxo Diário" do Financeiro)."""
    from financeiro.views import _contexto_base
    return _contexto_base(request, 'fluxo')


def _data(v):
    try:
        return date.fromisoformat(str(v or '')[:10])
    except ValueError:
        return None


# ── Painel ─────────────────────────────────────────────────────────────────
def _rotulo_periodo(modo, ini, fim, hoje):
    if ini == fim:
        texto = f'{DIAS[ini.weekday()]}, {ini.day:02d} de {MESES[ini.month - 1]} de {ini.year}'
        return ('Hoje · ' if ini == hoje else '') + texto[:1].upper() + texto[1:]
    if modo == 'mes':
        return f'{MESES[ini.month - 1].capitalize()} de {ini.year}'
    return f'{ini:%d/%m/%Y} a {fim:%d/%m/%Y}'


def _periodo_pedido(request, hoje):
    modo = request.GET.get('modo') or 'hoje'
    if modo not in regras.MODOS:
        modo = 'hoje'
    ini, fim = _data(request.GET.get('ini')), _data(request.GET.get('fim'))
    if modo == 'hoje' and not ini:
        ini = fim = hoje
    ini = ini or hoje
    fim = fim or ini
    if fim < ini:
        ini, fim = fim, ini
    if modo in ('semana', 'quinzena', 'mes'):
        ini, fim = regras.periodo(modo, ini)
    elif modo == 'hoje' and not (ini == fim == hoje):
        modo = 'custom'
    if (fim - ini).days > MAX_DIAS_PAINEL:
        fim = ini + timedelta(days=MAX_DIAS_PAINEL)
    return modo, ini, fim


@login_required
@exige(CONSULTA)
def painel(request):
    hoje = timezone.localdate()
    modo, ini, fim = _periodo_pedido(request, hoje)
    filtros = {k: (request.GET.get(k) or '').strip() for k in ('banco', 'categoria', 'filial', 'origem')}

    def link(**mudar):
        q = {'modo': modo, 'ini': ini.isoformat(), 'fim': fim.isoformat(), **{k: v for k, v in filtros.items() if v}}
        q.update(mudar)
        q = {k: v for k, v in q.items() if v not in (None, '')}
        return reverse('contas_pagar:painel') + '?' + urlencode(q)

    def alternar(chave, valor):
        return link(**{chave: '' if filtros[chave] == valor else valor})

    modos = []
    for m, rotulo in (('hoje', 'Hoje'), ('semana', 'Semana'), ('quinzena', 'Quinzena'), ('mes', 'Mês')):
        a, b = regras.periodo(m, hoje if m == 'hoje' else ini)
        modos.append({'modo': m, 'rotulo': rotulo, 'ativo': m == modo,
                      'url': reverse('contas_pagar:painel') + '?' + urlencode({'modo': m, 'ini': a.isoformat(),
                                                                               'fim': b.isoformat()})})
    setas = {}
    for nome, d in (('anterior', -1), ('seguinte', 1)):
        m2, a, b = regras.deslocar(modo, ini, fim, d, hoje)
        setas[nome] = link(modo=m2, ini=a.isoformat(), fim=b.isoformat())

    c = _ctx(request, 'painel', modo=modo, ini=ini, fim=fim, hoje=hoje, modos=modos, setas=setas, filtros=filtros,
             rotulo=_rotulo_periodo(modo, ini, fim, hoje), limpar=link(banco='', categoria='', filial='', origem=''))
    # 04/12/2026: o painel também traz tudo do /financeiro/pagar/ (servicos.painel); sem o MySQL, mostra o
    # Financeiro com o aviso em vez de parar no erro.
    dados = servicos.painel(ini, fim)
    try:
        dias_programados = [h['data_pagamento'].isoformat() for h in servicos.historico() if h['data_pagamento']]
    except mysql.ContasPagarIndisponivel:
        dias_programados = []
    c['aviso_mysql'] = dados.get('aviso') or ''
    from financeiro.permissoes import pode as pode_financeiro
    c['pode_ajustar_saldo'] = pode_financeiro(request.user, 'bancos.lancar')

    todos = dados['titulos']
    titulos = sorted(regras.filtrar_titulos(todos, **filtros), key=lambda t: t['valor'])  # como o original: por valor
    tot = regras.totais_bancos(dados['bancos'])
    multi = len(dados['dias']) > 1 or ini != fim
    for b in dados['bancos']:
        b['url'] = alternar('banco', b['banco'])
        b['ativo'] = filtros['banco'] == b['banco']
        b['em_conta'] = b['saldo'] + b['garantida']
    # categorias e filiais: somam os títulos já filtrados pelos outros dois cliques
    por_cat = [{'rotulo': k, 'qtd': q, 'valor': v, 'url': alternar('categoria', k), 'ativo': filtros['categoria'] == k}
               for k, q, v in regras.agrupar(regras.filtrar_titulos(todos, banco=filtros['banco'],
                                                                    filial=filtros['filial'],
                                                                    origem=filtros['origem']), 'tipo_macro')]
    por_fil = [{'rotulo': k, 'qtd': q, 'valor': v, 'url': alternar('filial', k), 'ativo': filtros['filial'] == k}
               for k, q, v in regras.agrupar(regras.filtrar_titulos(todos, banco=filtros['banco'],
                                                                    categoria=filtros['categoria'],
                                                                    origem=filtros['origem']), 'filial')]
    origens = []
    for rotulo in (servicos.ORIGEM_PROGRAMADO, servicos.ORIGEM_FINANCEIRO):
        do_tipo = [t for t in regras.filtrar_titulos(todos, banco=filtros['banco'], categoria=filtros['categoria'],
                                                     filial=filtros['filial']) if t.get('origem') == rotulo]
        origens.append({'rotulo': rotulo, 'qtd': len(do_tipo), 'valor': sum((t['valor'] for t in do_tipo), regras.ZERO),
                        'url': alternar('origem', rotulo), 'ativo': filtros['origem'] == rotulo})
    # Nº do chamado na observação vira link para o chamado (08/12/2026) — só os que existem.
    for t in titulos:
        t['obs_partes'] = regras.partes_da_observacao(t.get('observacoes'))
    ids = {i for t in titulos for _txt, i in t['obs_partes'] if i}
    if ids:
        from tickets.models import Ticket
        existem = set(Ticket.objects.filter(pk__in=ids).values_list('pk', flat=True))
        for t in titulos:
            t['obs_partes'] = [(txt, reverse('ticket_detail', args=[i]) if i in existem else None)
                               for txt, i in t['obs_partes']]
    for t in titulos:
        t['url_cat'] = alternar('categoria', t['tipo_macro'])
        t['url_fil'] = alternar('filial', t['filial'])
        t['url_banco'] = alternar('banco', t['banco'])
        t['banco_nome'] = regras.separar_banco(t['banco'])[0]
    dias = []
    if multi:
        por_dia = {}
        for t in todos:
            por_dia[t['data_pagamento']] = por_dia.get(t['data_pagamento'], regras.ZERO) + t['valor']
        maior = max(por_dia.values(), default=regras.ZERO) or 1
        d = ini
        while d <= fim and len(dias) < 62:
            v = por_dia.get(d.isoformat(), regras.ZERO)
            dias.append({'data': d, 'valor': v, 'pct': float(v / maior * 100) if v else 0,
                         'semana': DIAS_CURTOS[d.weekday()], 'url': link(modo='hoje' if d == hoje else 'custom',
                                                                         ini=d.isoformat(), fim=d.isoformat())})
            d += timedelta(days=1)
    c.update({'dados': dados, 'titulos': titulos, 'tot': tot, 'multi': multi, 'por_cat': por_cat, 'por_fil': por_fil,
              'dias': dias, 'dias_curtos': len(dias) <= 16, 'qtd_todos': len(todos), 'origens': origens,
              'qtd_programados': dados['qtd_programados'], 'fin': dados['financeiro'], 'origem_fin': origens[1],
              'valor_filtrado': sum((t['valor'] for t in titulos), regras.ZERO),
              'algum_filtro': any(filtros.values()), 'dias_programados': dias_programados,
              'banco_filtro_nome': regras.separar_banco(filtros['banco'])[0]})
    return render(request, 'contas_pagar/painel.html', c)


@login_required
@exige(OPERADOR)
@require_POST
def acompanhamento_ajustar(request):
    """Editar pagamentos, transferência e aplicação de um banco no card "Acompanhamento de contas" (vale para o período da tela).

    acao=limpar volta ao calculado. O saldo final da linha passa a usar os valores editados.
    """
    from datetime import date as _date

    from financeiro.views import Invalido
    P = request.POST
    voltar = P.get('voltar') or ''
    destino = voltar if voltar.startswith('/contas-a-pagar/') else reverse('contas_pagar:painel')
    try:
        ini, fim = _date.fromisoformat(P.get('ini') or ''), _date.fromisoformat(P.get('fim') or '')
    except ValueError:
        messages.error(request, 'Período inválido.')
        return redirect(destino)
    banco = (P.get('banco') or '').strip()
    linha = next((b for b in servicos.painel(ini, fim)['bancos'] if b['banco'] == banco), None)
    if linha is None:
        messages.error(request, 'Banco não encontrado no acompanhamento deste período.')
        return redirect(destino)

    def valor(campo, rotulo):
        bruto = (P.get(campo) or '').strip()
        return None if not bruto else conta_de_valores(bruto, rotulo)

    try:
        if P.get('acao') == 'limpar':
            pag = transf = apl = None
        else:
            pag, transf = valor('pagamentos', 'valor de pagamentos'), valor('transferencia', 'valor da transferência')
            # 07/12/2026: saldo em Aplicação pelo card (a conta do tipo Aplicação no Financeiro segue pelo lápis do saldo).
            apl = valor('aplicacao', 'valor da aplicação') if linha.get('aplicacao_no_card') else None
            if apl is not None and apl == linha['aplicacao_calculado']:
                apl = None
            # Igual ao calculado não é ajuste: fica vazio (continua acompanhando o cálculo).
            if pag is not None and pag == linha['pagamentos_calculado']:
                pag = None
            if transf is not None and transf == linha['transferencia_calculado']:
                transf = None
        servicos.salvar_ajuste_do_acompanhamento(ini, fim, banco, pag, transf,
                                                 (linha['pagamentos_calculado'], linha['transferencia_calculado'],
                                                  linha['aplicacao_calculado']),
                                                 request.user, aplicacao=apl)
        messages.success(request, f'{linha["nome"]}: ' + ('valores calculados de volta.'
                                                          if pag is None and transf is None and apl is None
                                                          else 'aplicação/pagamentos/transferência atualizados.'))
    except (Invalido, servicos.AjusteInvalido) as exc:
        messages.error(request, str(exc))
    return redirect(destino)


def conta_de_valores(texto, rotulo='valor'):
    """'-100-100' → -200; '1.000,50+20' → 1020,50 (07/12/2026: "devo poder colocar, exemplo -100-100 e dar o
    resultado"). Só soma e subtração; cada parcela no formato da tela (1.234,56). Levanta Invalido."""
    import re as _re
    from decimal import Decimal as _D

    from financeiro.views import Invalido, dinheiro
    bruto = str(texto or '').replace('R$', '').replace(' ', '')
    if not bruto:
        raise Invalido(f'Informe o {rotulo}.')
    partes = _re.findall(r'([+-]?)([^+-]*)', bruto)
    total, alguma = _D(0), False
    for sinal, numero in partes:
        if not sinal and not numero:
            continue
        if not numero:
            raise Invalido(f'{rotulo.capitalize()}: conta incompleta ("{bruto[:30]}").')
        v = dinheiro(numero, campo=rotulo, obrigatorio=True)
        total += -v if sinal == '-' else v
        alguma = True
    if not alguma:
        raise Invalido(f'Informe o {rotulo}.')
    return total


@login_required
@exige(CONSULTA)
@require_POST
def saldo_ajustar(request):
    """Editar o saldo de uma conta pelo card "Acompanhamento de contas", com a data de hoje.

    Desde 08/12/2026 o ajuste vale só no Contas a Pagar (servicos.ajustar_saldo → AjusteSaldo): o saldo em
    /financeiro/bancos/ não muda. Continua pedindo a permissão de lançar em Financeiro › Bancos."""
    from financeiro import servicos as fin_servicos
    from financeiro.models import ContaBancaria as ContaFinanceiro
    from financeiro.permissoes import filtrar_por_loja, pode as pode_financeiro
    from financeiro.views import Invalido
    from financeiro.views_banco import _com_sinal

    voltar = request.POST.get('voltar') or ''
    destino = voltar if voltar.startswith('/contas-a-pagar/') else reverse('contas_pagar:painel')
    if not pode_financeiro(request.user, 'bancos.lancar'):
        messages.error(request, 'Editar saldo precisa da permissão de lançar em Financeiro › Bancos.')
        return redirect(destino)
    pk = request.POST.get('conta') or ''
    conta = filtrar_por_loja(ContaFinanceiro.objects.filter(ativa=True), request.user).filter(
        pk=int(pk) if pk.isdigit() else 0).first()
    if conta is None:
        messages.error(request, 'Conta não encontrada no Financeiro.')
        return redirect(destino)
    try:
        saldo = _com_sinal(request.POST.get('saldo'), campo='saldo', obrigatorio=True)
        servicos.ajustar_saldo(conta, timezone.localdate(), saldo, request.POST.get('motivo') or '',
                               usuario=request.user)
        messages.success(request, f'Saldo de {conta.nome} atualizado para {fin_servicos._brl(saldo)} no Contas a Pagar '
                                  f'(o saldo em Financeiro › Bancos não muda).')
    except (Invalido, fin_servicos.RegraFinanceira) as exc:
        messages.error(request, str(exc))
    return redirect(destino)


@login_required
@exige(CONSULTA, api=True)
@require_GET
def api_painel(request):
    """O painel em JSON (mesmos parâmetros da tela: ini, fim, banco, categoria, filial, busca)."""
    hoje = timezone.localdate()
    _, ini, fim = _periodo_pedido(request, hoje)
    d = servicos.painel(ini, fim)
    d['titulos'] = regras.filtrar_titulos(d['titulos'], banco=request.GET.get('banco'),
                                          categoria=request.GET.get('categoria'), filial=request.GET.get('filial'),
                                          busca=request.GET.get('busca', ''), origem=request.GET.get('origem'))
    d['totais'] = regras.totais_bancos(d['bancos'])
    return JsonResponse(_json(d))


def _json(v):
    if isinstance(v, dict):
        return {k: _json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json(x) for x in v]
    if isinstance(v, regras.Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


# ── Pagar hoje ─────────────────────────────────────────────────────────────
def _meus_rascunhos(user):
    qs = Rascunho.objects.select_related('user').order_by('-id')
    return qs if e_superadmin(user) else qs.filter(user=user)


def _rascunho(request, pk):
    r = Rascunho.objects.filter(pk=pk).first()
    if r is None or not (r.user_id == request.user.id or e_superadmin(request.user)):
        raise Http404('Rascunho não encontrado.')
    return r


@login_required
@exige(OPERADOR)
def pagar_hoje(request):
    hoje = timezone.localdate()
    pub_hoje = None
    try:
        pub_hoje = next((h for h in servicos.historico() if h['data_pagamento'] == hoje), None)
    except mysql.ContasPagarIndisponivel as exc:
        messages.warning(request, str(exc))
    abertos = servicos.abertos_do_financeiro()
    return render(request, 'contas_pagar/pagar_hoje.html', _ctx(
        request, 'pagar', rascunhos=list(_meus_rascunhos(request.user)[:10]), pub_hoje=pub_hoje,
        do_financeiro=abertos.count()))


@login_required
@exige(OPERADOR)
def pagar_hoje_montar(request, pk):
    r = _rascunho(request, pk)
    return render(request, 'contas_pagar/montar.html', _ctx(request, 'pagar', rascunho=r))


@login_required
@exige(OPERADOR, api=True)
@require_POST
def api_importar(request):
    arq = request.FILES.get('arquivo')
    if not arq and request.POST.get('so_financeiro') == '1':
        r, aviso = servicos.importar(request.user, '', None)
        return JsonResponse({'id': r.id, 'aviso': aviso,
                             'url': reverse('contas_pagar:pagar_hoje_montar', args=[r.id])})
    if not arq:
        return JsonResponse({'erro': 'Escolha o arquivo da BASE VIVOGO.'}, status=400)
    if arq.size > MAX_ARQUIVO:
        return JsonResponse({'erro': 'Arquivo grande demais (máx. 15 MB).'}, status=400)
    nome = arq.name or 'arquivo.csv'
    if not nome.lower().endswith(('.csv', '.xlsx', '.xlsm', '.txt')):
        return JsonResponse({'erro': 'Envie o relatório em .csv ou .xlsx.'}, status=400)
    try:
        r, aviso = servicos.importar(request.user, nome, arq.read())
    except regras.ArquivoInvalido as exc:
        return JsonResponse({'erro': str(exc)}, status=400)
    return JsonResponse({'id': r.id, 'aviso': aviso,
                         'url': reverse('contas_pagar:pagar_hoje_montar', args=[r.id])})


@login_required
@exige(OPERADOR, api=True)
def api_rascunho(request, pk):
    r = _rascunho(request, pk)
    if request.method == 'GET':
        return JsonResponse(servicos.detalhe(r))
    if request.method != 'POST':
        return JsonResponse({'erro': 'Método não permitido.'}, status=405)
    try:
        dados = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'erro': 'Envio inválido.'}, status=400)
    try:
        servicos.salvar(r, dados)
    except ValueError as exc:
        return JsonResponse({'erro': str(exc)}, status=400)
    if dados.get('status') == 'publicado':
        r.refresh_from_db()
        try:
            res = servicos.publicar(r, request.user)
        except mysql.ContasPagarIndisponivel as exc:
            return JsonResponse({'erro': str(exc) + ' O rascunho foi salvo.'}, status=503)
        res['ok'] = True
        res['url'] = reverse('contas_pagar:painel') + '?' + urlencode(
            {'modo': 'hoje' if res['data_pagamento'] == timezone.localdate().isoformat() else 'custom',
             'ini': res['data_pagamento'], 'fim': res['data_pagamento']})
        return JsonResponse(res)
    return JsonResponse({'ok': True})


@login_required
@exige(OPERADOR, api=True)
@require_POST
def api_descartar(request, pk):
    r = _rascunho(request, pk)
    r.delete()
    return JsonResponse({'ok': True})


@login_required
@exige(OPERADOR)
@require_POST
def descartar(request, pk):
    r = _rascunho(request, pk)
    r.delete()
    messages.success(request, 'Rascunho descartado.')
    return redirect(request.POST.get('volta') == 'historico' and 'contas_pagar:historico' or 'contas_pagar:pagar_hoje')


# ── Histórico ──────────────────────────────────────────────────────────────
@login_required
@exige(CONSULTA)
def historico(request):
    c = _ctx(request, 'historico', dias=[], rascunhos=[])
    try:
        dias = servicos.historico()
    except mysql.ContasPagarIndisponivel as exc:
        c['erro'] = str(exc)
        dias = []
    for h in dias:
        d = h['data_pagamento']
        h['semana'] = DIAS_CURTOS[d.weekday()] if d else ''
        h['url'] = reverse('contas_pagar:painel') + '?' + urlencode(
            {'modo': 'custom', 'ini': d.isoformat(), 'fim': d.isoformat()}) if d else ''
        p = h.get('publicado_em')
        if isinstance(p, str):
            try:
                h['publicado_em'] = datetime.fromisoformat(p)
            except ValueError:
                pass
    c['dias'] = dias
    if pode_operar(request.user):
        c['rascunhos'] = list(_meus_rascunhos(request.user)[:50])
    c['log'] = LogContasPagar.objects.select_related('user')[:30]
    return render(request, 'contas_pagar/historico.html', c)


@login_required
@exige(OPERADOR)
@require_POST
def historico_excluir(request):
    dia = _data(request.POST.get('dia'))
    if not dia:
        messages.error(request, 'Data inválida.')
        return redirect('contas_pagar:historico')
    try:
        antes = servicos.excluir_dia(dia, request.user)
    except mysql.ContasPagarIndisponivel as exc:
        messages.error(request, str(exc))
        return redirect('contas_pagar:historico')
    messages.success(request, f'{dia:%d/%m/%Y} excluído do histórico ({int(antes.get("qtd") or 0)} títulos).')
    return redirect('contas_pagar:historico')


# ── Configurações ──────────────────────────────────────────────────────────
ABAS_CONFIG = ('bancos', 'categorias', 'regras')


@login_required
@exige(CONFIGURADOR)
def configuracoes(request):
    aba = request.GET.get('aba') or request.POST.get('aba') or 'bancos'
    if aba not in ABAS_CONFIG:
        aba = 'bancos'
    if request.method == 'POST':
        _configuracoes_post(request)
        return redirect(reverse('contas_pagar:configuracoes') + '?aba=' + aba)
    cats = list(Categoria.objects.order_by('tipo'))
    from financeiro.permissoes import pode as pode_financeiro
    bancos = list(servicos.contas_do_financeiro())
    saldo_em_uso = servicos.saldos_do_financeiro(bancos)
    c = _ctx(request, 'config', aba_config=aba, bancos=bancos, saldo_em_uso=saldo_em_uso,
             pode_financeiro_bancos=pode_financeiro(request.user, 'bancos.ver'),
             categorias=cats, opcoes=sorted({x.categoria for x in cats if not regras.nao_classificado(x.categoria)}), cfg=ConfiguracaoContasPagar.atual())
    if aba == 'categorias':
        c['faltando'] = servicos.sem_categoria()
    return render(request, 'contas_pagar/configuracoes.html', c)


def _configuracoes_post(request):
    acao = request.POST.get('acao')
    P = request.POST
    if acao in ('conta_usar', 'conta_subir', 'conta_descer'):
        # Banco, agência e conta vêm do Financeiro (/financeiro/bancos/): aqui só "usar" e a ordem.
        contas = list(servicos.contas_do_financeiro())
        conta = next((c for c in contas if str(c.pk) == str(P.get('id'))), None)
        if conta is None:
            messages.error(request, 'Conta não encontrada (pode ter sido desativada no Financeiro).')
            return
        if acao == 'conta_usar':
            usar = P.get('ativo') == 'on'
            if conta.ativo != usar:
                ContaBancaria.objects.filter(pk=conta.pk).update(ativo=usar)
            messages.success(request, f'{conta.banco}: {"em uso" if usar else "fora do Contas a Pagar"}.')
        else:
            i = contas.index(conta)
            j = i - 1 if acao == 'conta_subir' else i + 1
            if 0 <= j < len(contas):
                contas[i], contas[j] = contas[j], contas[i]
                for n, ct in enumerate(contas):
                    if ct.ordem != n:
                        ContaBancaria.objects.filter(pk=ct.pk).update(ordem=n)
    elif acao == 'categoria_salvar':
        tipo, cat = (P.get('tipo') or '').strip()[:255], (P.get('categoria') or '').strip()[:120]
        if not tipo or not cat:
            messages.error(request, 'Informe o tipo de conta e a categoria.')
            return
        if regras.nao_classificado(cat):
            messages.error(request, f'"{cat}" não é categoria: escolha a classificação da despesa.')
            return
        with transaction.atomic():
            antigo = (P.get('tipo_antigo') or '').strip()
            if antigo and antigo != tipo:
                Categoria.objects.filter(tipo=antigo).delete()
            Categoria.objects.update_or_create(tipo=tipo, defaults={'categoria': cat})
        messages.success(request, 'Categoria salva.')
    elif acao == 'categoria_remover':
        Categoria.objects.filter(tipo=P.get('tipo') or '').delete()
        messages.success(request, 'Categoria removida.')
    elif acao == 'categoria_importar':
        arq = request.FILES.get('arquivo')
        if not arq:
            messages.error(request, 'Escolha a planilha.')
            return
        try:
            pares = regras.ler_aba_dados(arq.read())
        except regras.ArquivoInvalido as exc:
            messages.error(request, str(exc))
            return
        with transaction.atomic():
            for tipo, cat in pares:
                if regras.nao_classificado(cat):   # sem classificação: vale o grupo do plano de contas
                    continue
                Categoria.objects.update_or_create(tipo=tipo[:255], defaults={'categoria': cat[:120]})
        messages.success(request, f'{len(pares)} categorias importadas.')
    elif acao == 'regras_salvar':
        cfg = ConfiguracaoContasPagar.atual()
        cfg.agging_despesa_contem = (P.get('agging_despesa_contem') or '')[:120]
        cfg.agging_fornecedor_contem = (P.get('agging_fornecedor_contem') or '')[:120]
        cfg.atualizado_por = request.user
        cfg.save()
        messages.success(request, 'Regras salvas.')
    else:
        messages.error(request, 'Ação desconhecida.')


# ── Acessos ────────────────────────────────────────────────────────────────
@login_required
@exige(SUPERADMIN)
def acessos(request):
    papeis = dict(AcessoContasPagar.PAPEIS)
    if request.method == 'POST':
        acao = request.POST.get('acao')
        novo = request.POST.get('papel')
        if novo not in papeis:
            novo = AcessoContasPagar.CONSULTA
        if acao == 'adicionar':
            pk = request.POST.get('user') or ''
            if pk.isdigit() and User.objects.filter(pk=pk, is_active=True).exists():
                try:
                    AcessoContasPagar.objects.update_or_create(user_id=int(pk),
                                                               defaults={'papel': novo, 'criado_por': request.user})
                    messages.success(request, 'Pessoa liberada.')
                except IntegrityError:
                    messages.error(request, 'Não deu para liberar essa pessoa.')
            else:
                messages.error(request, 'Escolha uma pessoa.')
        elif acao in ('papel', 'remover'):
            a = get_object_or_404(AcessoContasPagar, pk=request.POST.get('acesso'))
            if acao == 'remover':
                a.delete()
                messages.success(request, 'Acesso removido.')
            else:
                a.papel = novo
                a.save(update_fields=['papel', 'atualizado_em'])
                messages.success(request, 'Papel atualizado.')
        return redirect('contas_pagar:acessos')
    lista = list(AcessoContasPagar.objects.select_related('user', 'user__sector').order_by('user__first_name',
                                                                                         'user__last_name'))
    usados = {a.user_id for a in lista}
    return render(request, 'contas_pagar/acessos.html', _ctx(
        request, 'acessos', acessos=lista, papeis=AcessoContasPagar.PAPEIS,
        usuarios=User.objects.filter(is_active=True).exclude(pk__in=usados).select_related('sector')
                             .order_by('first_name', 'last_name')))
