"""Aba Clientes (/vendas/clientes/): a base do Vivo GO espelhada (vendas/vivogo.py) + o cadastro do portal.

Recorte ([Segurança.NF003]): o SUPERADMIN vê a base inteira; o vendedor vê os
clientes que compraram na loja dele (PDV do Vivo GO = loja do cadastro) ou que
foram lançados no portal pela loja dele.
"""
import re
import unicodedata
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import caches
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import slv, vivogo
from .models import Cliente, CompraVivoGo, RegistroAlteracao, SincronizacaoVivoGo, Venda
from .permissions import exige, ve_rede


def _normal(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().upper()
    texto = re.sub(r'^LOJA\s+', '', texto.strip())
    return ' '.join(re.sub(r'[^A-Z0-9]+', ' ', texto).split())


def pdv_da_loja(loja):
    """O nome do PDV no Vivo GO para a loja do portal ("Loja Norte Sul" → "NORTE SUL")."""
    if not loja:
        return None
    alvo = _normal(loja.name)
    chave, memoria = f'vendas:pdv_vivogo:{alvo.replace(" ", "_")}', caches['local']
    achado = memoria.get(chave)
    if achado is None:
        # order_by(): com a ordem do modelo (data, id) o distinct devolvia as 159 mil linhas, não os nomes.
        pdvs = CompraVivoGo.objects.order_by().values_list('pdv', flat=True).distinct()
        achado = next((p for p in pdvs if _normal(p) == alvo), '')
        if achado:
            memoria.set(chave, achado, 3600)
    return achado or None


def clientes_do_usuario(user):
    qs = Cliente.objects.all()
    if ve_rede(user):
        return qs
    loja = getattr(user, 'sector', None)
    pdv = pdv_da_loja(loja)
    # Por subconsulta, não por join: o cliente sai uma vez só, sem DISTINCT em cima de cada contagem.
    filtro = Q(pk__in=Venda.objects.do_portal().filter(loja=loja).exclude(cliente=None).values('cliente')) if loja else Q(pk__in=[])
    if pdv:
        filtro |= Q(cpf__in=CompraVivoGo.objects.filter(pdv=pdv).values('cpf'))
    return qs.filter(filtro)


@login_required
@exige('clientes.ver')
def clientes(request):
    base = clientes_do_usuario(request.user)
    qs = base
    q = (request.GET.get('q') or '').strip()
    if q:
        digitos = slv.so_digitos(q)
        filtro = Q(nome__icontains=q)
        if len(digitos) >= 4:
            filtro |= Q(cpf__startswith=digitos) | Q(telefone__contains=digitos) | Q(linha__contains=digitos)
        qs = qs.filter(filtro)
    hoje = timezone.localdate()
    inicio_mes = hoje.replace(day=1)
    situacao = request.GET.get('situacao') or ''
    if situacao == 'novos':
        qs = qs.filter(primeira_compra__gte=inicio_mes)
    elif situacao == 'ativos':
        qs = qs.filter(ultima_compra__gte=hoje - timedelta(days=30))
    elif situacao == 'sumidos':
        qs = qs.filter(ultima_compra__lt=hoje - timedelta(days=180))
    elif situacao == 'recorrentes':
        qs = qs.filter(qtd_vendas__gte=2)
    elif situacao == 'portal':
        qs = qs.filter(origem='PORTAL')
    pdv = request.GET.get('pdv') or ''
    if pdv and ve_rede(request.user):
        qs = qs.filter(pdv_ultimo=pdv)
    ordem = request.GET.get('ordem') or 'recentes'
    ordens = {'recentes': ['-ultima_compra', 'nome'], 'receita': ['-total_gasto', 'nome'], 'nome': ['nome'],
              'vendas': ['-qtd_vendas', 'nome']}
    qs = qs.order_by(*ordens.get(ordem, ordens['recentes']))
    pagina = Paginator(qs, 30).get_page(request.GET.get('page'))
    parametros = request.GET.copy()
    parametros.pop('page', None)
    sinc = SincronizacaoVivoGo.get()
    kpis = base.aggregate(total=Count('pk'), novos=Count('pk', filter=Q(primeira_compra__gte=inicio_mes)),
                          ativos=Count('pk', filter=Q(ultima_compra__gte=hoje - timedelta(days=30))),
                          recorrentes=Count('pk', filter=Q(qtd_vendas__gte=2)))
    return render(request, 'vendas/clientes.html', {
        'aba': 'clientes',
        'pagina': pagina,
        'filtro': {'q': q, 'situacao': situacao, 'pdv': pdv, 'ordem': ordem},
        'query': parametros.urlencode(),
        'total_base': kpis['total'],
        'kpi_novos': kpis['novos'],
        'kpi_ativos': kpis['ativos'],
        'kpi_recorrentes': kpis['recorrentes'],
        'pdvs': (list(Cliente.objects.exclude(pdv_ultimo='').values_list('pdv_ultimo', flat=True).distinct()
                      .order_by('pdv_ultimo')) if ve_rede(request.user) else []),
        'sinc': sinc,
        'vivogo_configurado': vivogo.configurado(),
    })


@login_required
@exige('clientes.ver')
def cliente_detalhe(request, cpf):
    cpf = slv.so_digitos(cpf)
    cliente = get_object_or_404(clientes_do_usuario(request.user), cpf=cpf)
    compras = list(CompraVivoGo.objects.filter(cpf=cpf).order_by('-data_venda', '-data_insercao')[:300])
    # Agrupa por venda do Vivo GO: uma venda pode ter produto e serviço.
    vendas_vivogo, indice = [], {}
    for c in compras:
        chave = c.id_venda or c.chave
        if chave not in indice:
            indice[chave] = {'id': c.id_venda, 'data': c.data_venda, 'pdv': c.pdv, 'vendedor': c.vendedor, 'itens': []}
            vendas_vivogo.append(indice[chave])
        indice[chave]['itens'].append(c)
    return render(request, 'vendas/cliente_detalhe.html', {
        'aba': 'clientes',
        'cliente': cliente,
        'vendas_vivogo': vendas_vivogo,
        'vendas_portal': Venda.objects.filter(cliente=cliente).fora_do_espelho().prefetch_related('produtos', 'servicos')
        .select_related('loja', 'vendedor').order_by('-data_venda')[:50],
        'historico': RegistroAlteracao.objects.filter(tipo='CLIENTE', objeto_id=cliente.pk)[:100],
        'telefone': slv.formatar_telefone(cliente.telefone),
        'linha': slv.formatar_telefone(cliente.linha),
    })


@login_required
@require_POST
@exige('clientes.sincronizar')
def clientes_sincronizar(request):
    """Quem tem a função atualiza na hora (o automático roda de 5 em 5 minutos)."""
    try:
        resumo = vivogo.sincronizar()
        messages.success(request, f'Base do Vivo GO atualizada — {resumo}.')
    except vivogo.VivoGoIndisponivel as exc:
        messages.error(request, f'Não deu para ler o Vivo GO agora: {exc}')
    return redirect('vendas:clientes')
