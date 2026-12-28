"""Rotina ADM › Gestão de Mercadorias (antes "Chips e Películas", 09/12/2026; nome novo em 17/12/2026 porque
vai controlar a entrada de qualquer mercadoria; desde 18/12/2026 é item do menu de cima, ao lado da Missão Guardião,
e a entrega aceita smartphone, eletrônico, acessório e outro produto). Regras em ``chips.py``.

Acesso igual às outras abas da Missão Guardião (``exige_acesso``): o Visualizador vê e registra só a loja
do setor principal; Gestor e SUPERADMIN escolhem a loja (?loja=, ou a loja do ?pessoa= que vem das outras
abas). Consultores = pessoas ativas com setor principal na loja.
"""
from datetime import date, datetime, time, timedelta
from io import BytesIO
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from users.models import User

from . import chips, servicos
from .models import ItemConsultor, MovimentoItemConsultor
from .permissoes import e_superadmin, exige_acesso, papel, pode_gerir, pode_marcar, tem_varias_lojas

LIMITE_LISTA = 400


def _loja(request):
    """Visualizador: ?loja= entre as lojas dele, ou a principal. Gestor/SUPERADMIN: ?loja=, a loja do ?pessoa=, a dele ou a primeira."""
    if not pode_gerir(request.user):
        return servicos.loja_pedida(request, servicos.lojas_da_pessoa(request.user))
    proprio = servicos.loja_principal(request.user)
    pedido = request.GET.get('loja') or request.POST.get('loja') or ''
    if pedido.isdigit():
        loja = servicos.lojas().filter(pk=int(pedido)).first()
        if loja:
            return loja
    pessoa = request.GET.get('pessoa') or ''
    if pessoa.isdigit():
        p = User.objects.filter(pk=int(pessoa)).select_related('sector').first()
        if p and servicos.e_loja(p.sector):
            return p.sector
    return proprio or servicos.lojas().first()


def _pode_registrar(user, loja):
    return loja is not None and pode_marcar(user, loja)


def _consultores(loja):
    return list(User.objects.filter(is_active=True, sector=loja).order_by('first_name', 'last_name'))


def _data(texto):
    try:
        return date.fromisoformat(str(texto or '').strip())
    except ValueError:
        return None


def _filtros(request):
    g = request.GET
    f = {'consultor': g.get('consultor') or '', 'tipo': g.get('tipo') or '', 'situacao': g.get('situacao') or '',
         'motivo': g.get('motivo') or '', 'de': g.get('de') or '', 'ate': g.get('ate') or '',
         'busca': (g.get('busca') or '').strip()[:60]}
    if f['tipo'] not in dict(ItemConsultor.TIPOS):
        f['tipo'] = ''
    if f['situacao'] not in dict(ItemConsultor.SITUACOES):
        f['situacao'] = ''
    if f['motivo'] not in dict(ItemConsultor.MOTIVOS):
        f['motivo'] = ''
    if not f['consultor'].isdigit():
        f['consultor'] = ''
    return f


def _itens(loja, f, sem_situacao=False):
    qs = ItemConsultor.objects.filter(loja=loja).select_related('consultor', 'entregue_por')
    if f['consultor']:
        qs = qs.filter(consultor_id=int(f['consultor']))
    if f['tipo']:
        qs = qs.filter(tipo=f['tipo'])
    if f['situacao'] and not sem_situacao:
        qs = qs.filter(situacao=f['situacao'])
    if f['motivo'] and not sem_situacao:
        qs = qs.filter(motivo=f['motivo'])
    tz = timezone.get_current_timezone()
    de, ate = _data(f['de']), _data(f['ate'])
    if de:
        qs = qs.filter(entregue_em__gte=timezone.make_aware(datetime.combine(de, time.min), tz))
    if ate:
        qs = qs.filter(entregue_em__lt=timezone.make_aware(datetime.combine(ate + timedelta(days=1), time.min), tz))
    if f['busca']:
        b = chips.normalizar(f['busca'])
        qs = qs.filter(Q(codigo__icontains=b) | Q(chave__icontains=chips.chave_de(b)) | Q(descricao__icontains=f['busca'])
                       | Q(venda_id__icontains=f['busca']))
    return qs


def _url(loja, request, ancora='', **extra):
    params = {}
    if loja is not None and (pode_gerir(request.user) or tem_varias_lojas(request.user)):
        params['loja'] = loja.id
    params.update({k: v for k, v in extra.items() if v})
    return reverse('rotina_adm:guardiao_chips') + (f'?{urlencode(params)}' if params else '') + (f'#{ancora}' if ancora else '')


def _volta(request, loja, ancora=''):
    filtros = request.POST.get('filtros') or ''
    destino = _url(loja, request)
    if filtros:
        destino += ('&' if '?' in destino else '?') + filtros
    return redirect(destino + (f'#{ancora}' if ancora else ''))


@login_required
@exige_acesso()
def chips_tela(request):
    loja = _loja(request)
    gestor = pode_gerir(request.user)
    varias = tem_varias_lojas(request.user)
    f = _filtros(request)
    contexto = {
        'aba': 'mercadorias', 'aba_g': 'chips', 'abas': (), 'gestor': gestor, 'superadmin': e_superadmin(request.user),
        'papel': papel(request.user), 'loja': loja, 'pessoa': request.user, 'proprio': True,
        'lojas': list(servicos.lojas()) if gestor else (servicos.lojas_da_pessoa(request.user) if varias else []),
        'varias_lojas': varias, 'f': f, 'tipos': ItemConsultor.TIPOS, 'tipos_entrega': chips.TIPOS_ENTREGA,
        'situacoes': ItemConsultor.SITUACOES, 'motivos': ItemConsultor.MOTIVOS, 'resolucoes': chips.RESOLUCOES,
        'hoje': timezone.localdate(), 'q': urlencode({'loja': loja.id}) if ((gestor or varias) and loja) else '',
    }
    if loja is None:
        return render(request, 'rotina_adm/guardiao/chips.html', contexto)

    # Divergências que a Visão SAP já guarda no Postgres: cruzamento a cada abertura (sem consultar o SAP).
    try:
        chips.conferir([loja], com_sap=False)
    except Exception:  # noqa: BLE001 — a tela abre mesmo se o espelho falhar
        pass
    disparou = False
    if chips.precisa_conferir(loja):
        disparou = chips.conferir_em_segundo_plano(loja)

    todos = list(_itens(loja, f, sem_situacao=True))
    filtrados = [i for i in todos if (not f['situacao'] or i.situacao == f['situacao'])
                 and (not f['motivo'] or i.motivo == f['motivo'])]
    da_loja = list(ItemConsultor.objects.filter(loja=loja).only('situacao', 'quantidade', 'conferido_em', 'chave'))
    divergentes = [i for i in ItemConsultor.objects.filter(loja=loja, situacao=ItemConsultor.DIVERGENTE)
                   .select_related('consultor').order_by('consultor__first_name', 'motivo', 'entregue_em')]
    ultima = max((i.conferido_em for i in da_loja if i.conferido_em), default=None)
    parametros = urlencode({k: v for k, v in f.items() if v})
    contexto.update({
        'consultores': _consultores(loja), 'pode_registrar': _pode_registrar(request.user, loja),
        'totais': chips.totais(da_loja), 'totais_filtro': chips.totais(todos),
        'resumo': chips.resumo_por_consultor(todos), 'itens': filtrados[:LIMITE_LISTA],
        'itens_total': len(filtrados), 'limite': LIMITE_LISTA, 'divergentes': divergentes,
        'ultima_conferencia': ultima, 'conferindo': disparou or chips.conferindo(loja),
        'com_serial_aberto': any(i.chave and i.situacao in (ItemConsultor.COM_CONSULTOR, ItemConsultor.DIVERGENTE)
                                 for i in da_loja),
        'filtros_q': parametros, 'filtrando': bool(parametros),
        'movimentos': list(MovimentoItemConsultor.objects.filter(item__loja=loja)
                           .select_related('item', 'de', 'para', 'por').order_by('-quando', '-id')[:40]),
        'exportar_url': reverse('rotina_adm:guardiao_chips_exportar') + '?' + urlencode(
            {**({'loja': loja.id} if gestor or varias else {}), **{k: v for k, v in f.items() if v}}),
    })
    return render(request, 'rotina_adm/guardiao/chips.html', contexto)


@login_required
@exige_acesso()
@require_POST
def chips_entregar(request):
    loja = _loja(request)
    if not _pode_registrar(request.user, loja):
        messages.error(request, 'Você só registra entregas da sua loja.')
        return _volta(request, loja)
    consultor = next((c for c in _consultores(loja) if str(c.id) == (request.POST.get('consultor') or '')), None)
    if consultor is None:
        messages.error(request, 'Escolha o consultor que recebeu (pessoa ativa da loja).')
        return _volta(request, loja, 'cpEntrega')
    dia = _data(request.POST.get('data')) or timezone.localdate()
    if dia > timezone.localdate():
        messages.error(request, 'A data da entrega não pode ser no futuro.')
        return _volta(request, loja, 'cpEntrega')
    agora = timezone.localtime()
    quando = agora if dia == agora.date() else timezone.make_aware(datetime.combine(dia, time(12, 0)))
    observacao = (request.POST.get('observacao') or '').strip()
    tipo = request.POST.get('tipo') or ''
    if not tipo and request.POST.get('modo') == 'quantidade':
        tipo = ItemConsultor.PELICULA     # o app manda o lote sem tipo (até 18/12/2026 só havia película sem serial)
    if tipo not in dict(ItemConsultor.TIPOS):
        messages.error(request, 'Escolha o que está entregando (chip, película, smartphone, eletrônico, acessório ou outro).')
        return _volta(request, loja, 'cpEntrega')
    if request.POST.get('modo') == 'quantidade':
        try:
            qtd = int(request.POST.get('quantidade') or 0)
        except ValueError:
            qtd = 0
        item, erro = chips.entregar_quantidade(loja, consultor, request.POST.get('descricao'), qtd, request.user,
                                               quando, observacao, tipo=tipo)
        if erro:
            messages.error(request, erro)
        else:
            n = item.quantidade
            messages.success(request, f'{n} {chips.nome_tipo(tipo, n)} "{item.descricao}" {"entregue" if n == 1 else "entregues"} '
                                      f'a {chips.nome_de(consultor)}.')
        return _volta(request, loja, 'cpEntrega')
    r = chips.entregar(loja, consultor, tipo, request.POST.get('codigos'), request.user, quando, observacao,
                       descricao=request.POST.get('descricao'))
    if r['entregues']:
        n = len(r['entregues'])
        messages.success(request, f'{n} {chips.nome_tipo(tipo, n)} {"entregue" if n == 1 else "entregues"} a {chips.nome_de(consultor)}.')
    if r['recusados']:
        lista = '; '.join(f'{c} ({p})' if c else p for c, p in r['recusados'][:15])
        mais = f' … e mais {len(r["recusados"]) - 15}' if len(r['recusados']) > 15 else ''
        messages.error(request, f'{len(r["recusados"])} não entraram: {lista}{mais}')
    return _volta(request, loja, 'cpEntrega')


@login_required
@exige_acesso()
@require_POST
def chips_acao(request):
    """Transferir, devolver, dar baixa (película por quantidade) ou tratar divergência."""
    loja = _loja(request)
    if not _pode_registrar(request.user, loja):
        messages.error(request, 'Você só mexe nos itens da sua loja.')
        return _volta(request, loja)
    acao = request.POST.get('acao') or ''
    ids = [int(x) for x in request.POST.getlist('itens') if str(x).isdigit()]
    itens = list(ItemConsultor.objects.filter(loja=loja, pk__in=ids).select_related('consultor'))
    observacao = (request.POST.get('observacao') or '').strip()
    if not itens:
        messages.error(request, 'Marque ao menos um item.')
        return _volta(request, loja, 'cpItens')
    if acao == 'tratar':
        erro = chips.tratar(itens[0], request.POST.get('resolucao'), observacao, request.user)
        (messages.error if erro else messages.success)(request, erro or
                                                        f'{itens[0].codigo or itens[0].descricao}: divergência tratada.')
        return _volta(request, loja, 'cpDivergencias')
    quantidade = request.POST.get('quantidade') if len(itens) == 1 else ''
    if acao == 'transferir':
        para = next((c for c in _consultores(loja) if str(c.id) == (request.POST.get('para') or '')), None)
        if para is None:
            messages.error(request, 'Escolha para quem transferir.')
            return _volta(request, loja, 'cpItens')
        feitos, erros = chips.transferir(itens, para, request.user, quantidade, observacao)
        texto = f'{feitos} item(ns) transferido(s) para {chips.nome_de(para)}.'
    elif acao == 'devolver':
        feitos, erros = chips.devolver(itens, request.user, quantidade, observacao)
        texto = f'{feitos} item(ns) devolvido(s) à loja.'
    elif acao == 'baixar':
        feitos, erros = chips.baixar(itens, request.user, quantidade, observacao)
        texto = f'{feitos} lote(s) de película dado(s) como vendido(s).'
    else:
        messages.error(request, 'Escolha a ação.')
        return _volta(request, loja, 'cpItens')
    if feitos:
        messages.success(request, texto)
    if erros:
        messages.error(request, 'Não feito: ' + '; '.join(erros[:10]) + (f' … e mais {len(erros) - 10}' if len(erros) > 10 else ''))
    return _volta(request, loja, 'cpItens')


@login_required
@exige_acesso()
@require_POST
def chips_conferir(request):
    """Conferência completa agora: vendas do Vivo GO × SAP (MySQL), espelho da Visão SAP e estoque."""
    loja = _loja(request)
    if not _pode_registrar(request.user, loja):
        messages.error(request, 'Você só confere a sua loja.')
        return _volta(request, loja)
    try:
        r = chips.conferir([loja])
    except chips.SapForaDoAr as exc:
        messages.error(request, str(exc))
        return _volta(request, loja)
    if not r.get('conferidos'):
        messages.success(request, 'Nenhuma mercadoria com serial em aberto para conferir.')
    else:
        partes = [f'{r["conferidos"]} item(ns) conferido(s)']
        if r.get('vendidos'):
            partes.append(f'{r["vendidos"]} venda(s) nova(s)')
        if r.get('divergentes'):
            partes.append(f'{r["divergentes"]} divergência(s) nova(s)')
        if r.get('normalizados'):
            partes.append(f'{r["normalizados"]} divergência(s) resolvida(s) no SAP/Vivo GO')
        messages.success(request, 'Conferência com o SAP: ' + ', '.join(partes) + '.')
    return _volta(request, loja, 'cpDivergencias' if r.get('divergentes') else '')


@login_required
@exige_acesso()
def chips_exportar(request):
    """Os itens filtrados e o resumo por consultor em .xlsx."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    loja = _loja(request)
    if loja is None:
        messages.error(request, 'Seu setor principal não é uma loja.')
        return redirect('rotina_adm:guardiao_chips')
    f = _filtros(request)
    itens = list(_itens(loja, f))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Itens'
    cab = ['Loja', 'Tipo', 'ICCID / serial', 'Produto', 'Qtd', 'Consultor', 'Situação', 'Divergência',
           'O que a conferência achou', 'Entregue em', 'Entregue por', 'Venda Vivo GO', 'Data da venda',
           'Vendedor na venda', 'NF', 'Conferido com o SAP em', 'Observação']
    ws.append(cab)

    def dt(v):
        return timezone.localtime(v).replace(tzinfo=None) if v else None

    for i in itens:
        ws.append([loja.name, i.get_tipo_display(), i.codigo or '(sem serial)', i.descricao or i.material, i.quantidade,
                   chips.nome_de(i.consultor), i.get_situacao_display(), i.get_motivo_display() if i.motivo else '',
                   i.detalhe, dt(i.entregue_em), chips.nome_de(i.entregue_por), i.venda_id, i.venda_data,
                   i.venda_vendedor, i.venda_nf, dt(i.conferido_em), i.observacao])
    r = wb.create_sheet('Resumo por consultor')
    r.append(['Consultor', 'Recebidos', *[n for _t, n in ItemConsultor.TIPOS], 'Vendidos', 'Em mãos', 'Divergentes',
              'Devolvidos'])
    for l in chips.resumo_por_consultor(list(_itens(loja, f, sem_situacao=True))):
        r.append([chips.nome_de(l['consultor']) or '—', l['recebidos'], *[l['por_tipo'][t] for t, _n in ItemConsultor.TIPOS],
                  l['vendidos'], l['em_maos'], l['divergentes'], l['devolvidos']])
    for folha in (ws, r):
        for c in folha[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='EA580C')
            c.alignment = Alignment(vertical='center', wrap_text=True)
        folha.freeze_panes = 'A2'
        for n, col in enumerate(folha.columns, 1):
            largura = max(len(str(c.value or '')) for c in list(col)[:300])
            folha.column_dimensions[get_column_letter(n)].width = min(max(10, largura + 2), 60)
    for linha in ws.iter_rows(min_row=2):
        for idx in (9, 15):
            if linha[idx].value:
                linha[idx].number_format = 'DD/MM/YYYY HH:MM'
        if linha[12].value:
            linha[12].number_format = 'DD/MM/YYYY'
    buf = BytesIO()
    wb.save(buf)
    nome = f'gestao-de-mercadorias-{slugify(loja.name) or loja.pk}'
    resp = HttpResponse(buf.getvalue(),
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{nome}-{timezone.localdate():%Y%m%d}.xlsx"'
    return resp
