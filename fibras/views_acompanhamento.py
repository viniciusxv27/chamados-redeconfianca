"""Telas do acompanhamento das canceladas e pendentes (/fibras/acompanhamento/). Regras em acompanhamento.py."""
import csv
from collections import defaultdict
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from . import acompanhamento as ac
from .models import AcompanhamentoFibra as A, ContatoRecuperacao as C, Fibra
from .permissoes import exige

FILTRO_MES = [('ambos', 'Mês anterior + atual'), ('anterior', 'Só o mês anterior'), ('atual', 'Só o mês atual')]
MESES_PT = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
            'novembro', 'dezembro']


def _nome_mes(d):
    return f'{MESES_PT[d.month - 1]}/{d.year}'


def _filtrar(request, qs):
    anterior, atual = ac.meses()
    mes = request.GET.get('mes', 'ambos')
    if mes == 'anterior':
        qs = qs.filter(mes=anterior)
    elif mes == 'atual':
        qs = qs.filter(mes=atual)
    entrada = request.GET.get('entrada', '')
    if entrada == 'cancelada':
        qs = qs.filter(status_entrada=Fibra.STATUS_CANCELADO)
    elif entrada == 'problema':
        qs = qs.filter(status_entrada=Fibra.STATUS_PROBLEMA)
    elif entrada == 'pendente':
        qs = qs.filter(status_entrada__in=ac.PENDENTES)
    loja = request.GET.get('loja', '').strip()
    if loja:
        qs = qs.filter(fibra__pdv=loja)
    q = request.GET.get('q', '').strip()
    if q:
        digitos = ''.join(c for c in q if c.isdigit())
        cond = Q(fibra__cliente__icontains=q) | Q(fibra__numero_da_venda__icontains=q) | Q(fibra__vendedor__icontains=q)
        if len(digitos) >= 4:
            cond |= Q(fibra__cpf__icontains=digitos)
        qs = qs.filter(cond)
    return qs, mes


@login_required
@exige('acompanhamento.gerir')
def painel(request):
    ac.sincronizar_se_preciso(forcar=request.GET.get('atualizar') == '1')
    anterior, atual = ac.meses()
    base, mes = _filtrar(request, ac.acompanhadas())
    resultado = request.GET.get('resultado', '')
    contato = request.GET.get('contato', '')
    reinput = request.GET.get('reinput', '')

    kpis = ac.indicadores(base)
    por_mes = [{'rotulo': _nome_mes(m), 'chave': k, **ac.indicadores(base.filter(mes=m))}
               for k, m in (('anterior', anterior), ('atual', atual)) if mes in ('ambos', k)]

    lista = base.select_related('fibra', 'ultimo_reinput', 'reinput_manual').annotate(
        n_contatos=Count('contatos', distinct=True), ultimo_contato=Max('contatos__quando'))
    if resultado in dict(A.RESULTADOS):
        lista = lista.filter(resultado=resultado)
    com_contato = ac.cabecas_com_contato(base.values_list('id', flat=True))
    if contato == 'sim':
        lista = lista.filter(id__in=com_contato)
    elif contato == 'nao':
        lista = lista.exclude(id__in=com_contato)
    if reinput == 'sim':
        lista = lista.filter(Q(reinputs__gt=0) | Q(reinput_manual__isnull=False))
    elif reinput == 'nao':
        lista = lista.filter(reinputs=0, reinput_manual__isnull=True)
    lista = list(lista.order_by('-mes', 'fibra__pdv', '-fibra__data_da_venda')[:600])
    ultimos = {}
    for c in C.objects.filter(acompanhamento_id__in=[a.id for a in lista]).select_related('autor').order_by('-quando'):
        ultimos.setdefault(c.acompanhamento_id, []).append(c)
    for a in lista:
        a.st_resultado = ac.COR[a.resultado]
        a.lista_contatos = ultimos.get(a.id, [])
        a.teve_contato = a.id in com_contato

    # Por loja: a mesma conta do topo, no recorte de mês/entrada/busca.
    lojas = defaultdict(lambda: {k: 0 for k in ['total', *dict(A.RESULTADOS), 'reinput', 'contato']})
    for pdv, res, rein, man, pk in base.values_list('fibra__pdv', 'resultado', 'reinputs', 'reinput_manual_id', 'id'):
        linha = lojas[pdv or '(sem PDV)']
        linha['total'] += 1
        linha[res] += 1
        linha['reinput'] += 1 if (rein or man) else 0
        linha['contato'] += 1 if pk in com_contato else 0
    por_loja = sorted(({'loja': k, **v, 'conv_pct': round(v[A.INSTALADA] * 100 / v['total'], 1)}
                       for k, v in lojas.items()), key=lambda x: (-x['total'], x['loja']))

    return render(request, 'fibras/acompanhamento.html', {
        'kpis': kpis, 'por_mes': por_mes, 'lista': lista, 'por_loja': por_loja,
        'mes_anterior': _nome_mes(anterior), 'mes_atual': _nome_mes(atual),
        'filtro_mes': FILTRO_MES, 'resultados': A.RESULTADOS,
        'canais': C.CANAIS, 'resultados_contato': C.RESULTADOS,
        'lojas_opcoes': sorted({x['loja'] for x in por_loja if x['loja'] != '(sem PDV)'}),
        'f': {'mes': mes, 'resultado': resultado, 'contato': contato, 'reinput': reinput,
              'entrada': request.GET.get('entrada', ''), 'loja': request.GET.get('loja', ''),
              'q': request.GET.get('q', '')},
        'limite': len(lista) >= 600,
    })


def _erro(msg, status=400):
    return JsonResponse({'ok': False, 'erro': msg}, status=status)


@login_required
@exige('acompanhamento.gerir')
@require_POST
def registrar_contato(request, pk):
    a = get_object_or_404(A, pk=pk)
    canal = request.POST.get('canal', '')
    resultado = request.POST.get('resultado', '')
    if canal not in dict(C.CANAIS) or resultado not in dict(C.RESULTADOS):
        return _erro('Escolha o canal e o resultado do contato.')
    quando = parse_datetime(request.POST.get('quando', '') or '')
    if quando and timezone.is_naive(quando):
        quando = timezone.make_aware(quando)
    if quando and quando > timezone.now() + timedelta(minutes=5):
        return _erro('O contato não pode ser no futuro.')
    C.objects.create(acompanhamento=a, canal=canal, resultado=resultado, quando=quando or timezone.now(),
                     observacao=(request.POST.get('observacao') or '').strip()[:2000], autor=request.user)
    return JsonResponse({'ok': True})


@login_required
@exige('acompanhamento.gerir')
@require_POST
def vincular_reinput(request, pk):
    """Reinput feito em outro documento: liga a venda nova à mão (vazio desfaz)."""
    a = get_object_or_404(A, pk=pk)
    numero = (request.POST.get('numero_da_venda') or '').strip()
    if not numero:
        a.reinput_manual = None
    else:
        nova = Fibra.objects.filter(numero_da_venda=numero).first()
        if not nova:
            return _erro('Não achei essa venda no /fibras (confira o número da venda).')
        if nova.pk == a.fibra_id:
            return _erro('O reinput tem de ser outra venda.')
        if nova.data_da_venda and a.fibra.data_da_venda and nova.data_da_venda < a.fibra.data_da_venda:
            return _erro('O reinput é uma venda feita depois da original.')
        a.reinput_manual = nova
    a.save(update_fields=['reinput_manual', 'atualizado_em'])
    ac.sincronizar()
    return JsonResponse({'ok': True})


@login_required
@exige('acompanhamento.gerir')
def exportar(request):
    base, _mes = _filtrar(request, ac.acompanhadas())
    com_contato = ac.cabecas_com_contato(base.values_list('id', flat=True))
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="fibras_acompanhamento.csv"'
    resp.write('﻿')
    w = csv.writer(resp, delimiter=';')
    w.writerow(['Mês', 'Nº venda', 'Data', 'PDV', 'Vendedor', 'Cliente', 'CPF', 'Status quando entrou', 'Status hoje',
                'Resultado', 'Reinputs', 'Último reinput', 'Reinput à mão', 'Teve contato', 'Contatos'])
    status = dict(Fibra.STATUS_CHOICES)
    for a in base.select_related('fibra', 'ultimo_reinput', 'reinput_manual').annotate(n=Count('contatos')):
        f = a.fibra
        w.writerow([_nome_mes(a.mes), f.numero_da_venda, f.data_da_venda.strftime('%d/%m/%Y') if f.data_da_venda else '',
                    f.pdv, f.vendedor, f.cliente, f.cpf, status.get(a.status_entrada, a.status_entrada),
                    status.get(f.status, f.status), a.get_resultado_display(), a.reinputs,
                    a.ultimo_reinput.numero_da_venda if a.ultimo_reinput else '',
                    a.reinput_manual.numero_da_venda if a.reinput_manual else '',
                    'Sim' if a.id in com_contato else 'Não', a.n])
    return resp
