"""Vendas a receber (/financeiro/receber/vendas/) — 16/12/2026.

Pedido: "Deve vir as vendas de /vendas, com forma de pagamento Agora Cred, ou vendas que teve Renova Vini ou
Renova Alied, podendo filtrar e ver elas aqui".

Só lê /vendas/: nenhum título nasce sozinho, porque o Financeiro já lança à mão os do Agora Cred
("AGORACRED - 435971004") e criar de novo dobraria o a receber. Cada linha é um valor a receber de terceiro (a parte
paga no Agora Cred ou o aparelho usado do Renova) e mostra o título que já tem o mesmo contrato/pedido. Sem título,
"Lançar" abre a conta a receber já preenchida.
"""
import re
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from vendas.busca import normalizar as normalizar_busca
from vendas.models import PagamentoVenda, Venda, VendaProduto

from . import auditoria
from .models import PlanoConta, Titulo
from .permissoes import exige, filtrar_por_loja, pode

TIPOS = [('AGORACRED', 'Agora Cred', 'contrato'), ('RENOVA_VINI', 'Renova Vini', 'código'),
         ('RENOVA_ALIED', 'Renova Alied', 'pedido')]
ROTULO = {t: r for t, r, _n in TIPOS}
NUMERO = {t: n for t, _r, n in TIPOS}
ICONES = {'AGORACRED': 'fa-handshake', 'RENOVA_VINI': 'fa-recycle', 'RENOVA_ALIED': 'fa-mobile-screen-button'}


def _data(texto):
    try:
        return parse_date(texto) if texto else None
    except ValueError:
        return None


def filtros(get):
    """Os filtros da tela; sem período, do dia 1º do mês passado até hoje."""
    hoje = timezone.localdate()
    f = {k: (get.get(k) or '').strip() for k in ('de', 'ate', 'tipo', 'loja', 'titulo', 'q')}
    f['de'] = _data(f['de']) or (hoje.replace(day=1) - timedelta(days=1)).replace(day=1)
    f['ate'] = _data(f['ate']) or hoje
    f['tipo'] = f['tipo'] if f['tipo'] in ROTULO else ''
    f['titulo'] = f['titulo'] if f['titulo'] in ('com', 'sem') else ''
    f['loja'] = f['loja'] if f['loja'].isdigit() else ''
    return f


def _linha(prefixo, pk, tipo, venda, valor, numero, aparelho='', excluida=False):
    return {'chave': f'{prefixo}-{pk}', 'tipo': tipo, 'rotulo': ROTULO[tipo], 'icone': ICONES[tipo],
            'numero_rotulo': NUMERO[tipo], 'venda': venda, 'valor': valor or Decimal('0'), 'numero': (numero or '').strip(),
            'aparelho': aparelho, 'excluida': excluida, 'titulo': None, 'titulo_aberto': False}


def _linhas_de(vendas):
    """As linhas das vendas de ``vendas`` (queryset). Três consultas, qualquer que seja o número de vendas."""
    ids = vendas.order_by().values('pk')
    linhas = []
    for p in (PagamentoVenda.objects.filter(venda__in=ids, forma='AGORACRED')
              .select_related('venda', 'venda__loja', 'venda__vendedor')):
        linhas.append(_linha('p', p.pk, 'AGORACRED', p.venda, p.valor, p.contrato))
    # Venda de antes da divisão do pagamento: a forma está só na própria venda.
    for v in (vendas.filter(forma_pagamento='AGORACRED', pagamentos__isnull=True)
              .select_related('loja', 'vendedor').prefetch_related('produtos')):
        linhas.append(_linha('a', v.pk, 'AGORACRED', v, v.total, ''))
    for i in (VendaProduto.objects.filter(Q(renova_vini=True) | Q(renova_alied=True), venda__in=ids)
              .select_related('venda', 'venda__loja', 'venda__vendedor')):
        if i.renova_vini:
            linhas.append(_linha('v', i.pk, 'RENOVA_VINI', i.venda, i.renova_vini_valor, i.renova_codigo, i.nome_produto,
                                 i.d1_excluido))
        if i.renova_alied:
            linhas.append(_linha('l', i.pk, 'RENOVA_ALIED', i.venda, i.renova_alied_valor, i.renova_alied_pedido,
                                 i.nome_produto, i.d1_excluido))
    return linhas


def _casar_titulos(user, linhas):
    """Põe em cada linha a conta a receber (não cancelada) que traz o mesmo contrato, pedido ou código."""
    from .views import titulos_da_loja
    numeros = {l['numero'].upper() for l in linhas if len(l['numero']) >= 4}
    if not numeros:
        return
    base = Titulo.objects.filter(tipo='RECEBER').exclude(status='CANCELADO').order_by('-id')
    # O número vem no campo próprio ou escrito na descrição. Na importação do sistema antigo não há contrato.
    achados = {}
    for t in base.exclude(origem='IMPORTACAO').only('descricao', 'numero_documento', 'numero', 'status', 'valor',
                                                    'valor_baixado', 'vencimento'):
        for numero in {t.numero_documento.strip().upper(), *re.findall(r'[\w./-]{4,}', t.descricao.upper())} & numeros:
            achados[numero] = t
    if not achados:
        return
    visiveis = set(titulos_da_loja(Titulo.objects.filter(pk__in=[t.pk for t in achados.values()]), user)
                   .values_list('pk', flat=True))
    for l in linhas:
        l['titulo'] = achados.get(l['numero'].upper())
        l['titulo_aberto'] = bool(l['titulo']) and l['titulo'].pk in visiveis


def listar(user, f):
    vendas = filtrar_por_loja(Venda.objects.filter(data_venda__date__range=(f['de'], f['ate'])), user)
    if f['loja']:
        vendas = vendas.filter(loja_id=int(f['loja']))
    linhas = _linhas_de(vendas)
    if f['tipo']:
        linhas = [l for l in linhas if l['tipo'] == f['tipo']]
    if f['q']:
        linhas = [l for l in linhas if _acha(l, f['q'])]
    _casar_titulos(user, linhas)
    if f['titulo']:
        linhas = [l for l in linhas if bool(l['titulo']) == (f['titulo'] == 'com')]
    linhas.sort(key=lambda l: (l['venda'].data_venda, l['venda'].pk, l['chave']), reverse=True)
    return linhas


def _acha(linha, q):
    v = linha['venda']
    if re.fullmatch(r'#\d+', q):
        return v.pk == int(q[1:])
    digitos = re.sub(r'\D', '', q)
    if digitos and re.fullmatch(r'[\d.\-/ ]+', q):
        return (digitos in re.sub(r'\D', '', v.cliente_cpf or '') or digitos in linha['numero'] or digitos == str(v.pk))
    vendedor = v.vendedor.get_full_name() if v.vendedor_id else ''
    texto = normalizar_busca(' '.join([v.cliente_nome or '', vendedor, linha['numero'], linha['aparelho'],
                                       v.loja.name if v.loja_id else '']))
    return all(p in texto for p in normalizar_busca(q).split())


def totais(linhas):
    """Excluída no D-1 (venda inexistente, duplicada…) aparece na lista, mas não soma."""
    valem = [l for l in linhas if not l['excluida']]

    def soma(itens):
        return sum((l['valor'] for l in itens), Decimal('0'))
    sem = [l for l in valem if not l['titulo']]
    return {'n': len(valem), 'valor': soma(valem), 'sem_titulo': soma(sem), 'n_sem_titulo': len(sem),
            'tipos': [{'tipo': t, 'rotulo': r, 'n': len(d), 'valor': soma(d)} for t, r, _n in TIPOS
                      for d in [[l for l in valem if l['tipo'] == t]]]}


def previa(user, chave):
    """A conta a receber da linha, preenchida e não gravada. None se a chave não existe, a loja não é da pessoa ou o
    título já foi lançado."""
    m = re.fullmatch(r'([pavl])-(\d{1,15})', chave or '')
    if not m:
        return None
    prefixo, pk = m.group(1), int(m.group(2))
    onde = {'p': {'pagamentos__pk': pk}, 'a': {'pk': pk}}.get(prefixo, {'produtos__pk': pk})
    linhas = _linhas_de(filtrar_por_loja(Venda.objects.filter(**onde), user))
    linha = next((l for l in linhas if l['chave'] == chave), None)
    if linha is None:
        return None
    _casar_titulos(user, [linha])
    if linha['titulo']:
        return None
    v, dia = linha['venda'], timezone.localdate(linha['venda'].data_venda)
    nome = 'AGORACRED' if linha['tipo'] == 'AGORACRED' else linha['rotulo'].upper()
    plano = PlanoConta.objects.filter(tipo='RECEITA', analitica=True, ativa=True,
                                      nome__icontains=nome).order_by('codigo').first()
    return Titulo(tipo='RECEBER', descricao=f'{nome} - {linha["numero"] or f"venda {v.pk}"}'[:200],
                  pessoa_nome=(v.cliente_nome or '')[:200], pessoa_documento=re.sub(r'\D', '', v.cliente_cpf or '')[:14],
                  numero_documento=linha['numero'][:60], valor=linha['valor'], loja=v.loja, plano=plano, emissao=dia,
                  competencia=dia.replace(day=1), observacao=f'Venda {v.pk} de /vendas/, {dia:%d/%m/%Y}.')


def _exportar(request, linhas, f):
    from io import BytesIO

    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    from .recorrentes import _texto_seguro as txt

    livro = Workbook()
    folha = livro.active
    folha.title = 'Vendas a receber'
    cab = [('Data da venda', 16), ('Nº da venda', 12), ('Tipo', 14), ('Cliente', 34), ('CPF/CNPJ', 18), ('Loja', 24),
           ('Vendedor', 30), ('Contrato / pedido / código', 26), ('Aparelho vendido', 34), ('Valor', 14),
           ('Excluída no D-1', 14), ('Título', 40), ('Vencimento do título', 18), ('Situação do título', 18)]
    folha.append([c for c, _w in cab])
    for i, c in enumerate(folha[1], start=1):
        c.font, c.fill = Font(bold=True, color='FFFFFFFF'), PatternFill('solid', fgColor='FF065F46')
        folha.column_dimensions[get_column_letter(i)].width = cab[i - 1][1]
    for l in linhas:
        v, t = l['venda'], l['titulo']
        folha.append([timezone.localtime(v.data_venda).replace(tzinfo=None), v.pk, l['rotulo'], txt(v.cliente_nome or ''),
                      v.cliente_cpf or '', v.loja.name if v.loja_id else '',
                      (v.vendedor.get_full_name() or v.vendedor.username) if v.vendedor_id else '', txt(l['numero']),
                      txt(l['aparelho']), l['valor'], 'Sim' if l['excluida'] else '', txt(t.descricao) if t else '',
                      t.vencimento if t else None, t.get_status_display() if t else 'Sem título'])
        n = folha.max_row
        folha.cell(n, 1).number_format, folha.cell(n, 10).number_format = 'DD/MM/YYYY HH:MM', 'R$ #,##0.00'
        folha.cell(n, 13).number_format = 'DD/MM/YYYY'
    ultima = folha.max_row
    if linhas:
        folha.cell(ultima + 1, 9, 'Total (sem as excluídas no D-1)').font = Font(bold=True)
        c = folha.cell(ultima + 1, 10, f'=SUMIFS(J2:J{ultima},K2:K{ultima},"<>Sim")')
        c.font, c.number_format = Font(bold=True), 'R$ #,##0.00'
    folha.freeze_panes = 'A2'
    folha.auto_filter.ref = f'A1:{get_column_letter(len(cab))}{ultima}'
    saida = BytesIO()
    livro.save(saida)
    auditoria.registrar(request, 'EXPORTAR', f'Exportou {len(linhas)} linha(s) de vendas a receber '
                        f'({f["de"]:%d/%m/%Y} a {f["ate"]:%d/%m/%Y})', area='receber')
    resposta = HttpResponse(saida.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="vendas-a-receber-{f["de"]:%Y-%m-%d}-a-{f["ate"]:%Y-%m-%d}.xlsx"'
    return resposta


@login_required
@exige('receber.ver')
def receber_vendas(request):
    from vendas.permissions import can_access_vendas, vendas_do_usuario

    from .views import _contexto_base, lojas_do
    user, f = request.user, filtros(request.GET)
    linhas = listar(user, f)
    if request.GET.get('exportar') == 'xlsx':
        return _exportar(request, linhas, f)
    pagina = Paginator(linhas, 100).get_page(request.GET.get('p'))
    parametros = request.GET.copy()
    parametros.pop('p', None)
    # O nº da venda só vira link para quem pode abrir aquela venda em /vendas/.
    abre = set(vendas_do_usuario(user, Venda.objects.filter(pk__in=[l['venda'].pk for l in pagina]))
               .values_list('pk', flat=True)) if can_access_vendas(user) else set()
    lancar = reverse('financeiro:receber') + '?'
    for l in pagina:
        l['abre_venda'] = l['venda'].pk in abre
        l['lancar'] = '' if l['titulo'] or l['excluida'] else lancar + urlencode(
            {'lancar_venda': l['chave'], 'novo': '1', 'voltar': request.get_full_path()})
    contexto = _contexto_base(request, 'receber')
    contexto.update({'sub': 'vendas', 'linhas': pagina.object_list, 'pagina': pagina, 'filtro': f, 'totais': totais(linhas),
                     'tipos': TIPOS, 'lojas': lojas_do(user), 'query': parametros.urlencode(),
                     'pode_lancar': pode(user, 'receber.editar')})
    return render(request, 'financeiro/receber_vendas.html', contexto)
