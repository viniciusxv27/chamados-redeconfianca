"""Telas da Visão SAP: a lista da auditoria e o painel administrativo."""
import logging
import calendar
from datetime import date, datetime
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, F, Q, Sum, Value
from django.db.models.functions import Abs, Coalesce, TruncMonth
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .espelho import sincronizar, ultima_sincronizacao
from .models import (CHAVE_IMEI, GRUPOS_DA_TELA, LIMITE_VALOR_DESPREZIVEL, TIPO_NAO_LANCADA_NO_SAP, LinhaAuditoria,
                     SincronizacaoAuditoria, com_tipo_principal, filtro_aguardando_leitura,
                     filtro_resolvidas_pendentes, inicio_da_ultima_leitura, q_da_tela, q_serial_tirado_da_tela,
                     q_valor_desprezivel)
from .mysql import SapIndisponivel
from .permissions import e_gestor as _e_gestor
from .permissions import (CHAVE_ACESSO, CHAVE_GESTOR, gestores_escolhidos, lojas_visiveis, nome_da_loja, normalizar_loja,
                          pode_escolher_gestores)
from .permissions import pode_ver as _pode_ver

logger = logging.getLogger(__name__)
ZERO = Decimal('0.00')
POR_PAGINA = 50

SITUACOES = (('abertas', 'Só as abertas'), ('pendentes', 'Resolvidas, mas ainda pendentes'),
             ('aguardando', 'Resolvidas, aguardando a próxima leitura'), ('resolvidas', 'Só as resolvidas'),
             ('todas', 'Todas'))
PRESENCAS = (('na', 'Ainda na auditoria'), ('sairam', 'Já saíram do SAP'), ('todas', 'Todas'))
ORDENS = (
    ('recente', 'Venda mais recente'),
    ('antiga', 'Venda mais antiga'),
    ('diferenca', 'Maior diferença de valor'),
    ('loja', 'Loja'),
    ('tipo', 'Tipo do erro'),
)
COLUNAS_DE_BUSCA = ('id_venda', 'nome_cliente', 'documento_vivogo', 'serial_vivogo',
                    'serial_sap', 'produto_vivogo', 'produto_sap', 'num_fat_sap',
                    'sku_vivogo', 'ordem_sap', 'pdv',
                    # IMEI errado: a linha é de um lado só, mas se acha também pelo outro.
                    *(f'dados__{CHAVE_IMEI}__{c}' for c in ('venda', 'nota', 'serial_vivogo', 'serial_sap')))
COMPARACOES = (('documento', 'status_documento'), ('produto', 'status_produto'),
               ('valor', 'status_valor'), ('loja', 'status_loja'), ('data', 'status_data'))


def so_auditoria(view):
    """Trava de tela: quem não pode ver a auditoria não entra nem pela URL."""
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not _pode_ver(request.user):
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': False, 'erro': 'Sem acesso à Visão SAP.'}, status=403)
            # Todo mundo entra na Visão SAP pelo Estoque (26/11/2026); o resto é liberado pelo SUPERADMIN.
            messages.info(request, 'Auditoria, Painel e Visão Renova são liberados pelo SUPERADMIN '
                                   '(Visão SAP → Acessos e gestores). Aqui está o estoque.')
            return redirect('auditoria_sap:estoque')
        return view(request, *args, **kwargs)
    return _view


def pdvs_visiveis(user):
    """None quando a pessoa vê a rede; senão os PDVs do espelho que são dela.

    O SAP escreve a loja do seu jeito ("GLÓRIA", "ITACIBA") e o cadastro do
    portal do dele ("Loja Glória", "Loja Itacibá"): a comparação é sem "Loja",
    sem acento e em maiúsculas. Loja sem nenhuma linha no espelho dá lista
    vazia — e a tela fica vazia, não aberta.
    """
    lojas = lojas_visiveis(user)
    if lojas is None:
        return None
    todos = LinhaAuditoria.objects.exclude(pdv='').values_list('pdv', flat=True).distinct()
    return sorted(p for p in todos if normalizar_loja(p) in lojas)


def _data(texto):
    try:
        return datetime.strptime((texto or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


MESES_PT = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
            'setembro', 'outubro', 'novembro', 'dezembro']
TODOS_OS_MESES = 'todos'


def rotulo_mes(chave):
    """'2026-10' → 'Outubro de 2026'."""
    ano, mes = int(chave[:4]), int(chave[5:7])
    return f'{MESES_PT[mes - 1].capitalize()} de {ano}'


def _mes_valido(texto):
    try:
        ano, mes = int(texto[:4]), int(texto[5:7])
        return f'{ano:04d}-{mes:02d}' if len(texto) == 7 and texto[4] == '-' and 1 <= mes <= 12 else ''
    except (TypeError, ValueError):
        return ''


def ler_filtros(request, grupo_padrao=''):
    """O que a tela está filtrando — os mesmos filtros na lista e no painel.

    O período começa no **mês atual**: ninguém precisa escolher nada para ver o
    mês corrente. O menu de mês troca para outro mês, para "todos os meses" ou,
    com De/Até preenchidos, para um período livre.
    """
    de, ate = _data(request.GET.get('de')), _data(request.GET.get('ate'))
    if de and ate and de > ate:
        de, ate = ate, de
    pedido = (request.GET.get('mes') or '').strip()
    if pedido == TODOS_OS_MESES:
        mes = TODOS_OS_MESES
    elif _mes_valido(pedido):
        mes = _mes_valido(pedido)
    elif de or ate:
        mes = ''                                 # período personalizado (De/Até)
    else:
        mes = timezone.localdate().strftime('%Y-%m')
    if mes and mes != TODOS_OS_MESES:
        ano, numero = int(mes[:4]), int(mes[5:7])
        de = date(ano, numero, 1)
        ate = date(ano, numero, calendar.monthrange(ano, numero)[1])
    elif mes == TODOS_OS_MESES:
        de = ate = None
    situacao = request.GET.get('situacao') or 'abertas'
    if situacao not in dict(SITUACOES):
        situacao = 'abertas'
    presenca = request.GET.get('presenca') or 'na'
    if presenca not in dict(PRESENCAS):
        presenca = 'na'
    ordem = request.GET.get('ordem') or 'recente'
    if ordem not in dict(ORDENS):
        ordem = 'recente'
    comparacao = request.GET.get('comparacao') or ''
    if comparacao not in dict(COMPARACOES):
        comparacao = ''
    # A aba (serial / lançado no SAP e não no Vivo GO / sem NF). "todos" junta as três.
    grupo = request.GET.get('grupo')
    if grupo is None or (grupo not in {c for c, _r, _t in GRUPOS_DA_TELA} and grupo != 'todos'):
        grupo = grupo_padrao or 'todos'
    return {
        'grupo': grupo,
        'tipo': (request.GET.get('tipo') or '').strip(),
        'loja': (request.GET.get('loja') or '').strip(),
        'de': de, 'ate': ate,
        'mes': mes,
        'situacao': situacao,
        'presenca': presenca,
        'comparacao': comparacao,
        'q': (request.GET.get('q') or '').strip(),
        'ordem': ordem,
    }


def filtrar(filtros, corte=None, pdvs=None, base=None):
    """A consulta do espelho já com os filtros da tela (e só as lojas de quem vê).

    Divergência de valor abaixo de R$ 1 fica de fora de tudo (``q_valor_desprezivel``).
    Cada linha leva o ``tipo_principal`` (SEM NF na frente de tudo): é ele que o
    filtro de tipo, as contagens e a lista usam.
    """
    if base is None:
        base = q_da_tela('' if filtros.get('grupo', 'todos') == 'todos' else filtros['grupo'])
    qs = com_tipo_principal(LinhaAuditoria.objects.filter(base))
    qs = qs.exclude(q_valor_desprezivel())
    if pdvs is not None:
        qs = qs.filter(pdv__in=pdvs)
    if filtros['presenca'] == 'na':
        qs = qs.filter(ativa=True)
    elif filtros['presenca'] == 'sairam':
        qs = qs.filter(ativa=False)
    if filtros['situacao'] == 'abertas':
        qs = qs.filter(resolvida=False)
    elif filtros['situacao'] == 'resolvidas':
        qs = qs.filter(resolvida=True)
    elif filtros['situacao'] == 'pendentes':
        qs = qs.filter(filtro_resolvidas_pendentes(corte if corte is not None else inicio_da_ultima_leitura()))
    elif filtros['situacao'] == 'aguardando':
        qs = qs.filter(filtro_aguardando_leitura(corte if corte is not None else inicio_da_ultima_leitura()))
    if filtros['tipo']:
        qs = qs.filter(tipo_principal=filtros['tipo'])
    if filtros['loja']:
        # A loja escolhida pega todas as grafias dela no SAP ("ITAIM PAULISTA" e "L220").
        alvo = normalizar_loja(filtros['loja'])
        grafias = [p for p in LinhaAuditoria.objects.exclude(pdv='').values_list('pdv', flat=True).distinct()
                   if normalizar_loja(p) == alvo]
        qs = qs.filter(pdv__in=grafias or [filtros['loja']])
    if filtros['de']:
        qs = qs.filter(data_venda__gte=filtros['de'])
    if filtros['ate']:
        qs = qs.filter(data_venda__lte=filtros['ate'])
    if filtros['comparacao']:
        campo = dict(COMPARACOES)[filtros['comparacao']]
        # "Divergente" é o que interessa; OK e "não comparado" ficam de fora.
        qs = qs.filter(**{f'{campo}__icontains': 'DIVERG'})
        if filtros['comparacao'] == 'valor':
            # "Valor divergente" por centavos, em qualquer tipo de erro, não é o que se procura aqui.
            limite = LIMITE_VALOR_DESPREZIVEL
            qs = qs.exclude(diferenca_valor__gt=-limite, diferenca_valor__lt=limite)
    if filtros['q']:
        procura = Q()
        for coluna in COLUNAS_DE_BUSCA:
            procura |= Q(**{f'{coluna}__icontains': filtros['q']})
        qs = qs.filter(procura)
    return qs


def ordenar(qs, ordem):
    if ordem == 'antiga':
        return qs.order_by('data_venda', 'pdv', 'id_venda')
    if ordem == 'diferenca':
        return (qs.annotate(peso=Abs(Coalesce('diferenca_valor', Value(ZERO))))
                  .order_by('-peso', '-data_venda'))
    if ordem == 'loja':
        return qs.order_by('pdv', '-data_venda', 'id_venda')
    if ordem == 'tipo':
        return qs.order_by('tipo_principal', '-data_venda', 'id_venda')
    return qs.order_by('-data_venda', 'pdv', 'id_venda')


def _resumo(qs):
    """Os números do topo, numa consulta só."""
    dados = qs.aggregate(
        total=Count('id'),
        resolvidas=Count('id', filter=Q(resolvida=True)),
        em_risco=Coalesce(Sum(Abs(Coalesce('diferenca_valor', Value(ZERO)))),
                          Value(ZERO), output_field=DecimalField(max_digits=16, decimal_places=2)),
    )
    dados['abertas'] = dados['total'] - dados['resolvidas']
    dados['percentual'] = round(dados['resolvidas'] * 100 / dados['total']) if dados['total'] else 0
    return dados


def _lojas_do_filtro(visiveis):
    """Uma opção por loja, com o nome dela — "L220" entra como "ITAIM PAULISTA"."""
    nomes = {nome_da_loja(p) for p in visiveis.exclude(pdv='').values_list('pdv', flat=True).distinct()}
    return sorted(nomes)


def _query_sem(request, *chaves):
    """Os filtros da URL sem algumas chaves (para os links que trocam só elas)."""
    parametros = request.GET.copy()
    for chave in chaves:
        parametros.pop(chave, None)
    return parametros.urlencode()


def _contexto_comum(request, filtros, pdvs=None):
    """O que lista e painel mostram igual: filtros, listas de escolha, espelho."""
    visiveis = LinhaAuditoria.objects.filter(q_da_tela(), ativa=True).exclude(q_valor_desprezivel())
    if pdvs is not None:
        visiveis = visiveis.filter(pdv__in=pdvs)
    # As abas, com o que está aberto em cada uma nos demais filtros (mês, loja, busca…).
    sem_aba = filtrar({**filtros, 'grupo': 'todos', 'tipo': ''}, pdvs=pdvs)
    contagem = dict(sem_aba.order_by().values_list('tipo_principal').annotate(n=Count('id'))
                    .values_list('tipo_principal', 'n'))
    grupos = [{'chave': c, 'rotulo': r, 'n': sum(contagem.get(t, 0) for t in tipos)} for c, r, tipos in GRUPOS_DA_TELA]
    # Lançadas no Vivo GO e não no SAP: além das linhas (itens), quantas vendas e quanto dinheiro.
    nao_sap = sem_aba.filter(tipo_principal=TIPO_NAO_LANCADA_NO_SAP).aggregate(
        vendas=Count('id_venda', distinct=True),
        valor=Coalesce(Sum('valor_vivogo'), Value(ZERO), output_field=DecimalField(max_digits=16, decimal_places=2)))
    for g in grupos:
        if g['chave'] == 'nao_sap':
            g.update(nao_sap)
    tipos_da_aba = dict((c, t) for c, _r, t in GRUPOS_DA_TELA).get(filtros['grupo'])
    atual = timezone.localdate().strftime('%Y-%m')
    com_venda = {m.strftime('%Y-%m') for m in (visiveis.exclude(data_venda__isnull=True)
                                                .annotate(m=TruncMonth('data_venda'))
                                                .values_list('m', flat=True).distinct()) if m}
    chaves = sorted(com_venda | {atual} | ({filtros['mes']} if _mes_valido(filtros['mes']) else set()), reverse=True)
    # Olhando um mês, o que ficou aberto antes dele sairia de vista: a tela avisa.
    abertas_antes = 0
    if _mes_valido(filtros['mes']) and filtros['de']:
        abertas_antes = visiveis.filter(resolvida=False, data_venda__lt=filtros['de']).count()
    # A outra ponta de cada IMEI errado (o par conta uma vez): a tela diz quantas, nos mesmos filtros.
    serial_tirados = filtrar({**filtros, 'grupo': 'todos', 'tipo': ''}, pdvs=pdvs,
                             base=q_serial_tirado_da_tela()).count()
    return {
        'abertas_antes': abertas_antes,
        'serial_tirados': serial_tirados,
        'filtros': filtros,
        'meses': [{'chave': c, 'rotulo': rotulo_mes(c), 'atual': c == atual} for c in chaves],
        'mes_atual': atual,
        'rotulo_periodo': (rotulo_mes(filtros['mes']) if _mes_valido(filtros['mes'])
                           else 'Todos os meses' if filtros['mes'] == TODOS_OS_MESES
                           else 'Período personalizado'),
        'grupos': grupos,
        'query_sem_grupo': _query_sem(request, 'grupo', 'tipo', 'pagina'),
        'total_grupos': sum(g['n'] for g in grupos),
        # Tipo do erro só faz sentido dentro da aba (Serial tem dois: errado e ausente).
        'tipos': (com_tipo_principal(visiveis.filter(q_da_tela(filtros['grupo'])) if tipos_da_aba else visiveis)
                  .exclude(tipo_erro='').values_list('tipo_principal', flat=True).distinct().order_by('tipo_principal')),
        'lojas': _lojas_do_filtro(visiveis),
        # O gerente vê só a loja dele: a tela diz isso em vez de oferecer um
        # filtro de loja com uma opção só.
        'so_da_loja': pdvs is not None,
        'loja_do_usuario': (request.user.sector.name if pdvs is not None and request.user.sector_id
                            else ''),
        'situacoes': SITUACOES,
        'presencas': PRESENCAS,
        'ordens': ORDENS,
        'comparacoes': COMPARACOES,
        'ultima': ultima_sincronizacao(),
        'e_gestor': _e_gestor(request.user),
        'pode_escolher_gestores': pode_escolher_gestores(request.user),
        'limite_desprezivel': LIMITE_VALOR_DESPREZIVEL,
        'tem_espelho': LinhaAuditoria.objects.exists(),
    }


@login_required
@so_auditoria
def lista(request):
    """A auditoria linha a linha, com filtro, ordem e o botão de resolver. Abre na aba Serial."""
    filtros = ler_filtros(request, grupo_padrao='serial')
    pdvs = pdvs_visiveis(request.user)
    qs = ordenar(filtrar(filtros, pdvs=pdvs), filtros['ordem'])
    resumo = _resumo(qs)

    pagina = Paginator(qs.select_related('resolvida_por'), POR_PAGINA).get_page(request.GET.get('pagina'))
    corte = inicio_da_ultima_leitura()
    for linha in pagina:
        linha.estado = linha.estado_da_resolucao(corte)

    # A paginação precisa manter os filtros e trocar só a página.
    parametros = request.GET.copy()
    parametros.pop('pagina', None)

    contexto = _contexto_comum(request, filtros, pdvs)
    contexto.update({
        'pagina': pagina,
        'resumo': resumo,
        'aba': 'lista',
        'query': parametros.urlencode(),
    })
    return render(request, 'auditoria_sap/lista.html', contexto)


@login_required
@so_auditoria
def painel(request):
    """O painel: o que está aberto, o que foi tratado e se o tratamento pegou.

    O ciclo é: alguém marca "resolvido"; na leitura seguinte do SAP, se a linha
    sumiu, ela foi corrigida; se continua lá, entra em "Resolvidas, mas ainda
    pendentes" — alguém disse que resolveu e não resolveu. Até a leitura seguinte
    ela fica "aguardando". O painel mostra as três coisas — e quem tratou o quê.
    """
    from datetime import timedelta

    from django.db.models.functions import TruncDate

    from .models import MarcacaoAuditoria

    filtros = ler_filtros(request)
    pdvs = pdvs_visiveis(request.user)
    corte = inicio_da_ultima_leitura()
    hoje = timezone.localdate()
    # O painel conta todas as situações; o filtro de situação vale só para a lista.
    base = filtrar({**filtros, 'situacao': 'todas', 'presenca': 'na'}, corte, pdvs)
    todas_presencas = filtrar({**filtros, 'situacao': 'todas', 'presenca': 'todas'}, corte, pdvs)

    q_abertas = Q(resolvida=False)
    q_pendentes = filtro_resolvidas_pendentes(corte)
    q_aguardando = filtro_aguardando_leitura(corte)
    valor = Coalesce(Sum(Abs(Coalesce('diferenca_valor', Value(ZERO)))), Value(ZERO),
                     output_field=DecimalField(max_digits=16, decimal_places=2))
    valor_aberto = Coalesce(Sum(Abs(Coalesce('diferenca_valor', Value(ZERO))), filter=q_abertas), Value(ZERO),
                            output_field=DecimalField(max_digits=16, decimal_places=2))

    numeros = base.aggregate(total=Count('id'), abertas=Count('id', filter=q_abertas),
                             pendentes=Count('id', filter=q_pendentes),
                             aguardando=Count('id', filter=q_aguardando), valor_aberto=valor_aberto)
    corrigidas_qs = todas_presencas.filter(ativa=False)
    numeros['corrigidas'] = corrigidas_qs.count()
    numeros['corrigidas_marcadas'] = corrigidas_qs.filter(resolvida=True).count()
    tratadas = numeros['total'] - numeros['abertas']
    numeros['percentual'] = round(tratadas * 100 / numeros['total'], 1) if numeros['total'] else 0

    # Pendências por loja.
    por_loja = list(base.values('pdv')
                    .annotate(abertas=Count('id', filter=q_abertas), pendentes=Count('id', filter=q_pendentes),
                              aguardando=Count('id', filter=q_aguardando), valor=valor_aberto)
                    .filter(Q(abertas__gt=0) | Q(pendentes__gt=0) | Q(aguardando__gt=0))
                    .order_by('-pendentes', '-abertas', 'pdv'))
    # "L220" e "ITAIM PAULISTA" são a mesma loja: soma numa linha só, com o nome.
    juntas = {}
    for loja in por_loja:
        nome = nome_da_loja(loja['pdv'])
        alvo = juntas.setdefault(nome, {'pdv': nome, 'abertas': 0, 'pendentes': 0, 'aguardando': 0, 'valor': ZERO})
        for campo in ('abertas', 'pendentes', 'aguardando'):
            alvo[campo] += loja[campo]
        alvo['valor'] += loja['valor'] or ZERO
    por_loja = sorted(juntas.values(), key=lambda l: (-l['pendentes'], -l['abertas'], l['pdv']))
    for loja in por_loja:
        loja['total'] = loja['abertas'] + loja['pendentes']
    maior_loja = max((l['total'] for l in por_loja), default=0)

    # Por tipo de erro.
    por_tipo = list(base.order_by().values('tipo_principal')
                    .annotate(abertas=Count('id', filter=q_abertas), tratadas=Count('id', filter=Q(resolvida=True)),
                              valor=valor_aberto)
                    .order_by('-abertas', 'tipo_principal'))
    for tipo in por_tipo:
        tipo['tipo_erro'] = tipo['tipo_principal']      # o nome antigo do quadro, para quem já lia por ele
    maior_tipo = max((t['abertas'] + t['tratadas'] for t in por_tipo), default=0)

    # Idade das abertas, pela data da venda.
    faixas = (('Até 7 dias', 0, 7), ('8 a 30 dias', 8, 30), ('31 a 60 dias', 31, 60), ('Mais de 60 dias', 61, None))
    abertas = base.filter(q_abertas)
    idade = []
    for rotulo, de, ate in faixas:
        qs = abertas.filter(data_venda__lte=hoje - timedelta(days=de))
        if ate is not None:
            qs = qs.filter(data_venda__gte=hoje - timedelta(days=ate))
        idade.append({'rotulo': rotulo, 'n': qs.count()})
    sem_data = abertas.filter(data_venda__isnull=True).count()
    if sem_data:
        idade.append({'rotulo': 'Sem data', 'n': sem_data})
    maior_idade = max((i['n'] for i in idade), default=0)

    # O que foi marcado como resolvido, e o que aconteceu depois.
    resolvidas = list(todas_presencas.filter(resolvida=True).select_related('resolvida_por')
                      .order_by('-resolvida_em')[:40])
    for linha in resolvidas:
        linha.estado = 'corrigida' if not linha.ativa else linha.estado_da_resolucao(corte)

    # Quem tratou: resolvidas por pessoa e se o SAP confirmou.
    quem = list(todas_presencas.filter(resolvida=True, resolvida_por__isnull=False)
                .values('resolvida_por', 'resolvida_por__first_name', 'resolvida_por__last_name')
                .annotate(n=Count('id'), corrigidas=Count('id', filter=Q(ativa=False)),
                          pendentes=Count('id', filter=q_pendentes), aguardando=Count('id', filter=q_aguardando))
                .order_by('-n')[:15])

    # Ritmo: linhas marcadas como resolvidas por dia, nos últimos 30 dias.
    inicio_ritmo = hoje - timedelta(days=29)
    marcadas = dict(MarcacaoAuditoria.objects.filter(resolvida=True, linha__in=todas_presencas,
                                                     quando__date__gte=inicio_ritmo)
                    .annotate(dia=TruncDate('quando')).values('dia').annotate(n=Count('id'))
                    .values_list('dia', 'n'))
    ritmo = [{'dia': inicio_ritmo + timedelta(days=i), 'n': marcadas.get(inicio_ritmo + timedelta(days=i), 0)}
             for i in range(30)]
    maior_ritmo = max((d['n'] for d in ritmo), default=0)

    maiores = list(ordenar(base.filter(q_abertas), 'diferenca')[:10])

    resolvidas_pendentes = list(base.filter(q_pendentes).select_related('resolvida_por')
                                .order_by('pdv', '-resolvida_em')[:100])

    from .agendador import proxima_leitura
    from .models import AgendaLeituraSap

    agenda = AgendaLeituraSap.get()
    ultima_ok = SincronizacaoAuditoria.objects.filter(erro='').first()
    # Atrasada: passou do intervalo da leitura automática com folga de 1 h (ou de um dia, se desligada).
    tolerancia = timedelta(hours=(agenda.intervalo_horas + 1) if agenda.ativo else 24)
    leitura_atrasada = bool(ultima_ok and (timezone.now() - ultima_ok.quando) > tolerancia)

    parametros = request.GET.copy()
    for chave in ('situacao', 'presenca', 'loja', 'pagina'):
        parametros.pop(chave, None)

    contexto = _contexto_comum(request, filtros, pdvs)
    contexto.update({
        'numeros': numeros,
        'por_loja': por_loja,
        'maior_loja': maior_loja,
        'por_tipo': por_tipo,
        'maior_tipo': maior_tipo,
        'idade': idade,
        'maior_idade': maior_idade,
        'resolvidas': resolvidas,
        'quem': quem,
        'ritmo': ritmo,
        'maior_ritmo': maior_ritmo,
        'ritmo_total': sum(d['n'] for d in ritmo),
        'maiores': maiores,
        'resolvidas_pendentes': resolvidas_pendentes,
        'corte': corte,
        'ultima_ok': ultima_ok,
        'leitura_atrasada': leitura_atrasada,
        'agenda': agenda,
        'proxima': proxima_leitura(agenda),
        'aba': 'painel',
        # Para os links de detalhe: os filtros do painel, sem situação/loja (cada link põe a sua).
        'query': parametros.urlencode(),
    })
    return render(request, 'auditoria_sap/painel.html', contexto)


def _linha_visivel(user, linha_id):
    """A linha, se ela for de uma loja que a pessoa vê — senão 404, nem pela URL."""
    pdvs = pdvs_visiveis(user)
    qs = LinhaAuditoria.objects.filter(q_da_tela())
    if pdvs is not None:
        qs = qs.filter(pdv__in=pdvs)
    return get_object_or_404(qs, id=linha_id)


@login_required
@so_auditoria
def detalhe(request, linha_id):
    """A linha inteira, como veio do SAP, mais o histórico de quem marcou."""
    linha = _linha_visivel(request.user, linha_id)
    historico = [{
        'quem': m.usuario.full_name if m.usuario else 'Usuário removido',
        'resolvida': m.resolvida,
        'quando': timezone.localtime(m.quando).strftime('%d/%m/%Y %H:%M'),
        'observacao': m.observacao,
    } for m in linha.marcacoes.select_related('usuario')[:20]]
    return JsonResponse({
        'ok': True,
        'campos': [{'coluna': c, 'valor': v} for c, v in (linha.dados or {}).items() if c != CHAVE_IMEI],
        'historico': historico,
        'resolvida': linha.resolvida,
        'observacao': linha.observacao,
        'ativa': linha.ativa,
    })


@login_required
@so_auditoria
def marcar(request, linha_id):
    """Marca (ou desmarca) a linha como resolvida, guardando quem foi."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'erro': 'Use POST.'}, status=405)
    linha = _linha_visivel(request.user, linha_id)
    resolvida = (request.POST.get('resolvida') or '').lower() in ('1', 'true', 'sim', 'on')
    marcacao = linha.marcar(request.user, resolvida, request.POST.get('observacao') or '')
    if resolvida:
        from .avisos import avisar_resolvida
        avisar_resolvida(linha, request.user)
    return JsonResponse({
        'ok': True,
        'resolvida': linha.resolvida,
        'quem': marcacao.usuario.full_name if marcacao.usuario else '',
        'quando': timezone.localtime(marcacao.quando).strftime('%d/%m/%Y %H:%M'),
        'observacao': linha.observacao,
    })


@login_required
@so_auditoria
def atualizar(request):
    """Relê a view do SAP. Demora ~30 s: é ação de botão, não de abrir tela."""
    if request.method != 'POST':
        return redirect('auditoria_sap:lista')
    if not _e_gestor(request.user):
        messages.error(request, 'Só a administração atualiza a auditoria do SAP.')
        return redirect('auditoria_sap:lista')
    try:
        resumo = sincronizar(por=request.user)
    except SapIndisponivel as exc:
        messages.error(request, f'Não deu para ler o SAP agora: {exc}')
        return redirect(request.POST.get('voltar') or 'auditoria_sap:lista')
    messages.success(request, (
        f"Auditoria atualizada: {resumo['total']} linhas — {resumo['novas']} novas, "
        f"{resumo['atualizadas']} alteradas e {resumo['sumiram']} que saíram "
        f"({resumo['segundos']:.0f} s)."))
    return redirect(request.POST.get('voltar') or 'auditoria_sap:lista')


@login_required
def gestores(request):
    """O SUPERADMIN escolhe quem gere a Visão SAP (e recebe aviso a cada linha resolvida)."""
    if not pode_escolher_gestores(request.user):
        messages.error(request, 'Só o SUPERADMIN escolhe quem gere a Visão SAP.')
        return redirect('auditoria_sap:lista')
    from django.contrib.auth import get_user_model

    from users.models import UserModuleAccess
    from .agendador import proxima_leitura
    from .models import AgendaLeituraSap

    User = get_user_model()
    agenda = AgendaLeituraSap.get()
    if request.method == 'POST' and request.POST.get('secao') == 'agenda':
        agenda.ativo = request.POST.get('ativo') == 'on'
        try:
            agenda.intervalo_horas = max(1, min(24, int(request.POST.get('intervalo_horas') or 3)))
        except ValueError:
            agenda.intervalo_horas = 3
        agenda.atualizado_por = request.user
        agenda.save()
        messages.success(request, f'Leitura automática do SAP a cada {agenda.intervalo_horas} h.' if agenda.ativo
                         else 'Leitura automática do SAP desligada: só pelo botão "Atualizar do SAP".')
        return redirect('auditoria_sap:gestores')
    # O SUPERADMIN libera pessoa a pessoa a Visão SAP inteira (24/11/2026). O estoque é de todos desde 24/11/2026.
    LIBERACOES = {'acessos': (CHAVE_ACESSO, 'Acesso à Visão SAP')}

    def liberados(chave):
        return set(UserModuleAccess.objects.filter(module_key=chave, user__is_active=True)
                   .values_list('user_id', flat=True))

    if request.method == 'POST' and request.POST.get('secao') in LIBERACOES:
        secao = request.POST['secao']
        chave, rotulo = LIBERACOES[secao]
        antes = liberados(chave)
        escolhidos = {int(i) for i in request.POST.getlist(secao) if str(i).isdigit()}
        escolhidos = set(User.objects.filter(pk__in=escolhidos, is_active=True).values_list('pk', flat=True))
        saem, entram = antes - escolhidos, escolhidos - antes
        UserModuleAccess.objects.filter(user_id__in=saem, module_key=chave).delete()
        for pk in entram:
            UserModuleAccess.objects.get_or_create(user_id=pk, module_key=chave,
                                                   defaults={'granted_by': request.user})
        try:
            from core.models import SystemLog
            nomes = lambda ids: ', '.join(u.full_name for u in User.objects.filter(pk__in=ids)) or '—'
            SystemLog.objects.create(user=request.user, action_type='ADMIN_ACTION',
                                     description=(f'{rotulo} — liberado: {nomes(entram)}; '
                                                  f'retirado: {nomes(saem)}')[:1000])
        except Exception:                                       # noqa: BLE001 — o log não segura a escolha
            logger.warning('Log do acesso à Visão SAP não foi gravado', exc_info=True)
        messages.success(request, f'{rotulo} salvo: {len(escolhidos)} pessoa(s) liberada(s).')
        return redirect('auditoria_sap:gestores')
    com_acesso = liberados(CHAVE_ACESSO)
    atuais = set(gestores_escolhidos().values_list('pk', flat=True))
    if request.method == 'POST':
        escolhidos = {int(i) for i in request.POST.getlist('gestores') if str(i).isdigit()}
        escolhidos = set(User.objects.filter(pk__in=escolhidos, is_active=True).values_list('pk', flat=True))
        saem = atuais - escolhidos
        entram = escolhidos - atuais
        UserModuleAccess.objects.filter(user_id__in=saem, module_key=CHAVE_GESTOR).delete()
        for pk in entram:
            UserModuleAccess.objects.get_or_create(user_id=pk, module_key=CHAVE_GESTOR,
                                                   defaults={'granted_by': request.user})
        try:
            from core.models import SystemLog
            nomes = lambda ids: ', '.join(u.full_name for u in User.objects.filter(pk__in=ids)) or '—'
            SystemLog.objects.create(user=request.user, action_type='ADMIN_ACTION',
                                     description=(f'Gestores da Visão SAP — entraram: {nomes(entram)}; '
                                                  f'saíram: {nomes(saem)}')[:1000])
        except Exception:                                       # noqa: BLE001 — o log não segura a escolha
            logger.warning('Log da escolha de gestores do SAP não foi gravado', exc_info=True)
        messages.success(request, f'Gestores da Visão SAP salvos: {len(escolhidos)} pessoa(s).')
        return redirect('auditoria_sap:gestores')
    pessoas = list(User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name'))
    pessoas_acesso = sorted(pessoas, key=lambda u: (u.pk not in com_acesso, (u.first_name or '').upper()))
    pessoas.sort(key=lambda u: (u.pk not in atuais, (u.first_name or '').upper()))
    return render(request, 'auditoria_sap/gestores.html', {
        'pessoas': pessoas, 'atuais': atuais, 'aba': 'gestores',
        'pessoas_acesso': pessoas_acesso, 'com_acesso': com_acesso,
        'agenda': agenda, 'proxima': proxima_leitura(agenda),
        'pode_escolher_gestores': True, 'e_gestor': True, 'ultima': ultima_sincronizacao(),
    })


# ---------------------------------------------------------------------------
# Visão Renova (auditoria_sap/renova.py)
# ---------------------------------------------------------------------------
SITUACOES_RENOVA = (('sem_chamado', 'Sem chamado'), ('com_chamado', 'Chamado em andamento'),
                    ('concluidas', 'Concluídos'), ('dispensadas', 'Não precisam de chamado'), ('todas', 'Todas'))
# Chamado de Renova encerrado (11/11/2026): sai de "em andamento" e vai para "Concluídos".
STATUS_CHAMADO_CONCLUIDO = ('RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO', 'REJEITADO')


def _renovas_visiveis(user):
    from .models import VendaRenova
    qs = VendaRenova.objects.all()
    lojas = lojas_visiveis(user)
    if lojas is None:
        return qs
    ids = [s.id for s in _setores_das_lojas(lojas)]
    return qs.filter(setor_id__in=ids)


def _lojas_de_sp_visiveis(user):
    """As lojas de SP (CODIGOS_DE_LOJA) que a pessoa vê — todas, para quem vê a rede."""
    from .permissions import CODIGOS_DE_LOJA
    sp = {normalizar_loja(n) for n in CODIGOS_DE_LOJA.values()}
    minhas = lojas_visiveis(user)
    return sp if minhas is None else sp & set(minhas)


def _setores_das_lojas(lojas):
    from users.models import Sector
    return [s for s in Sector.objects.all() if normalizar_loja(s.name) in lojas]


@login_required
@so_auditoria
def renova(request):
    """Vendas com Renova no SAP (ZVNB) e o chamado de cada uma."""
    from .models import CobrancaRenova, ConfiguracaoRenovaSap
    from .renova import faltando_no_canal, previa

    base = _renovas_visiveis(request.user)
    situacao = request.GET.get('situacao') or 'sem_chamado'
    if situacao not in dict(SITUACOES_RENOVA):
        situacao = 'sem_chamado'
    mes = (request.GET.get('mes') or '').strip()
    loja = (request.GET.get('loja') or '').strip()
    busca = (request.GET.get('q') or '').strip()

    qs = base.filter(ativa=True)
    if _mes_valido(mes):
        ano, m = (int(x) for x in mes.split('-'))
        qs = qs.filter(data_fatura__year=ano, data_fatura__month=m)
    if loja:
        qs = qs.filter(setor_id=loja) if loja.isdigit() else qs.filter(setor__isnull=True)
    if busca:
        digitos_busca = ''.join(c for c in busca if c.isdigit())
        filtro = Q(cliente_nome__icontains=busca) | Q(material__icontains=busca) | Q(loja__icontains=busca)
        if digitos_busca:
            filtro |= (Q(ordem__icontains=digitos_busca) | Q(num_fat__icontains=digitos_busca)
                       | Q(cpf__icontains=digitos_busca) | Q(imei__icontains=digitos_busca)
                       | Q(vendas_vivogo__icontains=digitos_busca) | Q(chamado_id=int(digitos_busca[:9])))
        qs = qs.filter(filtro)
    concluido = Q(chamado__status__in=STATUS_CHAMADO_CONCLUIDO)
    em_andamento = Q(chamado__isnull=False) & ~concluido
    contagem = {
        'sem_chamado': qs.filter(chamado__isnull=True, dispensada=False).count(),
        'com_chamado': qs.filter(em_andamento).count(),
        'concluidas': qs.filter(concluido).count(),
        'dispensadas': qs.filter(chamado__isnull=True, dispensada=True).count(),
    }
    contagem['todas'] = qs.count()
    ordem = ('-data_fatura', '-ordem')
    if situacao == 'sem_chamado':
        qs = qs.filter(chamado__isnull=True, dispensada=False)
    elif situacao == 'com_chamado':
        qs = qs.filter(em_andamento)
    elif situacao == 'concluidas':
        # O que acabou de ser concluído primeiro.
        qs = qs.filter(concluido).annotate(concluido_em=Coalesce('chamado__closed_at', 'chamado__resolved_at'))
        ordem = (F('concluido_em').desc(nulls_last=True), '-data_fatura', '-ordem')
    elif situacao == 'dispensadas':
        qs = qs.filter(chamado__isnull=True, dispensada=True)

    pagina = Paginator(qs.select_related('setor', 'chamado', 'dispensada_por')
                       .order_by(*ordem), POR_PAGINA).get_page(request.GET.get('pagina'))
    parametros = request.GET.copy()
    parametros.pop('pagina', None)

    meses = sorted({d.strftime('%Y-%m') for d in base.exclude(data_fatura__isnull=True)
                    .annotate(m=TruncMonth('data_fatura')).values_list('m', flat=True) if d}, reverse=True)
    lojas_ids = base.exclude(setor__isnull=True).values_list('setor_id', flat=True).distinct()
    from users.models import Sector
    e_gestor = _e_gestor(request.user)
    contexto = {
        'aba': 'renova',
        'pagina': pagina,
        'query': '',
        'query_renova': parametros.urlencode(),
        'situacao': situacao,
        'situacoes': [{'chave': c, 'rotulo': r, 'n': contagem[c]} for c, r in SITUACOES_RENOVA],
        'status_concluido': STATUS_CHAMADO_CONCLUIDO,
        'mes': mes,
        'meses': [{'chave': c, 'rotulo': rotulo_mes(c)} for c in meses],
        'loja': loja,
        # As lojas de SP entram no filtro mesmo sem venda ainda (19/11/2026).
        'lojas': Sector.objects.filter(
            Q(id__in=lojas_ids) | Q(id__in=[x.id for x in _setores_das_lojas(_lojas_de_sp_visiveis(request.user))])
        ).order_by('name'),
        'tem_sem_loja': base.filter(setor__isnull=True).exists() and lojas_visiveis(request.user) is None,
        'busca': busca,
        'ultima': ultima_sincronizacao(),
        'e_gestor': e_gestor,
        'pode_escolher_gestores': pode_escolher_gestores(request.user),
        'so_da_loja': lojas_visiveis(request.user) is not None,
        'loja_do_usuario': request.user.sector.name if getattr(request.user, 'sector_id', None) else '',
        'tem_espelho': base.exists(),
    }
    if e_gestor:
        cfg = ConfiguracaoRenovaSap.get()
        dados = previa(cfg)
        contexto.update({
            'cfg': cfg,
            'previa': dados,
            'previa_total': sum(len(l['vendas']) for l in dados['lojas']) + len(dados['sem_loja']),
            'sem_canal': faltando_no_canal(),
            'cobrancas': CobrancaRenova.objects.select_related('setor', 'disparado_por')[:15],
        })
    return render(request, 'auditoria_sap/renova.html', contexto)


@login_required
@so_auditoria
def renova_marcar(request, venda_id):
    """Não precisa de chamado (ou volta a precisar), ou liga a venda a um chamado pelo número."""
    from tickets.models import Ticket

    from .models import VendaRenova
    voltar = request.POST.get('voltar') or 'auditoria_sap:renova'
    if request.method != 'POST':
        return redirect('auditoria_sap:renova')
    venda = get_object_or_404(_renovas_visiveis(request.user), id=venda_id)
    acao = request.POST.get('acao')
    observacao = (request.POST.get('observacao') or '').strip()[:1000]
    if acao == 'dispensar':
        if not observacao:
            messages.error(request, 'Diga por que esta venda não precisa de chamado.')
            return redirect(voltar)
        VendaRenova.objects.filter(pk=venda.pk).update(
            dispensada=True, dispensada_por=request.user, dispensada_em=timezone.now(), observacao=observacao)
        messages.success(request, f'Ordem {venda.ordem}: marcada como "não precisa de chamado".')
    elif acao == 'reabrir':
        VendaRenova.objects.filter(pk=venda.pk).update(
            dispensada=False, dispensada_por=None, dispensada_em=None,
            chamado=None, chamado_como='', chamado_achado_em=None)
        messages.success(request, f'Ordem {venda.ordem} voltou para "sem chamado".')
    elif acao == 'ligar':
        numero = ''.join(c for c in (request.POST.get('chamado') or '') if c.isdigit())
        chamado = Ticket.objects.filter(pk=int(numero)).first() if numero else None
        if not chamado:
            messages.error(request, 'Chamado não encontrado. Informe o número do chamado (ex.: 8104).')
            return redirect(voltar)
        VendaRenova.objects.filter(pk=venda.pk).update(
            chamado=chamado, chamado_como=VendaRenova.COMO_MANUAL, chamado_achado_em=timezone.now(),
            dispensada=False, observacao=observacao or venda.observacao)
        messages.success(request, f'Ordem {venda.ordem} ligada ao chamado #{chamado.pk}.')
    return redirect(voltar)


@login_required
@so_auditoria
def renova_config(request):
    """Gestor: liga/desliga a cobrança das 15h, janela de dias e "cobrar agora"."""
    from .models import CobrancaRenova, ConfiguracaoRenovaSap
    from .renova import casar_chamados, cobrar, ler_do_sap

    if request.method != 'POST' or not _e_gestor(request.user):
        messages.error(request, 'Só a gestão da Visão SAP configura a cobrança de Renova.')
        return redirect('auditoria_sap:renova')
    acao = request.POST.get('acao') or 'salvar'
    try:
        if acao == 'salvar':
            try:
                janela = max(1, min(60, int(request.POST.get('janela_dias') or 7)))
            except ValueError:
                janela = 7
            ConfiguracaoRenovaSap.objects.filter(pk=ConfiguracaoRenovaSap.get().pk).update(
                cobranca_ativa=request.POST.get('cobranca_ativa') == 'on', janela_dias=janela,
                atualizado_por=request.user, atualizado_em=timezone.now())
            messages.success(request, 'Cobrança de Renova salva.')
        elif acao == 'ler':
            r = ler_do_sap()
            messages.success(request, f"Renova relido do SAP: {r['ordens']} ordens ZVNB, {r['novas']} novas, "
                                      f"{r['chamados_achados']} chamado(s) achado(s) agora.")
        elif acao == 'cobrar':
            casar_chamados()
            r = cobrar(CobrancaRenova.MANUAL, user=request.user)
            if r['sem_canal']:
                messages.error(request, 'O WhatsApp (Evolution) não está configurado neste servidor.')
            else:
                messages.success(request, f"{len(r['gravadas'])} loja(s) cobradas: {r['resumo']['enviados']} "
                                          f"enviada(s), {r['resumo']['falhas']} falha(s). "
                                          f"{len(r['recentes'])} já cobradas há menos de 30 min; "
                                          f"{len(r['sem_grupo'])} sem grupo.")
    except SapIndisponivel as exc:
        messages.error(request, f'Não deu para ler o SAP agora: {exc}')
    except Exception as exc:  # noqa: BLE001 — a tela mostra o erro em vez de 500
        logger.exception('Visão Renova: falha em %s', acao)
        messages.error(request, f'Não deu para concluir ({exc.__class__.__name__}: {str(exc)[:300]}).')
    return redirect('auditoria_sap:renova')
