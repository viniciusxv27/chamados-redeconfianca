"""Cola entre as regras, o Postgres do portal e o MySQL do histórico."""
import re
from datetime import date

from django.db import transaction
from django.utils import timezone

from . import mysql, regras
from .models import (Categoria, ConfiguracaoContasPagar, ContaBancaria, LogContasPagar, Rascunho, SaldoRascunho,
                     TituloRascunho)


# ── Contas bancárias: vêm do Financeiro (/financeiro/bancos/) ────────────────
def _agencia_sem_digito(agencia):
    """'301-0' → '301', '21-3' → '21': o campo Débito da BASE VIVOGO traz a agência sem o dígito."""
    return (agencia or '').split('-')[0].strip()[:20]


def sincronizar_contas():
    """Espelha as contas do Financeiro (menos Caixa) no Contas a Pagar.

    Conta nova no Financeiro entra no fim da ordem, já em uso. Nome, agência e conta acompanham o
    Financeiro. A ordem e o "usar no Contas a Pagar" (``ativo``) são só daqui e não são mexidos.
    """
    from financeiro.models import ContaBancaria as ContaFinanceiro
    from django.db.models import Max

    ligadas = {c.conta_financeiro_id: c for c in ContaBancaria.objects.filter(conta_financeiro__isnull=False)}
    proxima = None
    for f in ContaFinanceiro.objects.exclude(tipo='CAIXA').order_by('nome', 'id'):
        dados = {'banco': (f.nome or f.banco_nome or '').strip().upper()[:200],
                 'agencia': _agencia_sem_digito(f.agencia),
                 'conta': re.sub(r'\D', '', (f.conta or '').split('-')[0])[:30]}
        atual = ligadas.get(f.id)
        if atual is None:
            if proxima is None:
                proxima = (ContaBancaria.objects.aggregate(m=Max('ordem'))['m'] or 0) + 1
            ContaBancaria.objects.create(conta_financeiro=f, ordem=proxima, ativo=True, **dados)
            proxima += 1
        elif any(getattr(atual, k) != v for k, v in dados.items()):
            ContaBancaria.objects.filter(pk=atual.pk).update(**dados)


def contas_do_financeiro():
    """As contas que o Contas a Pagar enxerga: espelho de conta ATIVA do Financeiro, na ordem daqui."""
    sincronizar_contas()
    return (ContaBancaria.objects.filter(conta_financeiro__isnull=False, conta_financeiro__ativa=True)
            .exclude(conta_financeiro__tipo='CAIXA').select_related('conta_financeiro').order_by('ordem', 'id'))


# ── Saldo das contas no Contas a Pagar (08/12/2026) ────────────────────────
# "em /financeiro/bancos/ ... não deve contar os ajustes manuais de "Contas a Pagar", só conta em
# /contas-a-pagar/": o saldo editado aqui fica em AjusteSaldo e soma só aqui, por cima do Financeiro.
def saldo_da_conta(conta, ate=None):
    """Saldo da conta do Financeiro no Contas a Pagar: o de lá + os ajustes feitos aqui até a data."""
    from django.db.models import Sum

    from .models import AjusteSaldo

    saldo = conta.saldo(ate=ate)
    ajustes = AjusteSaldo.objects.filter(conta=conta, data__gte=conta.data_saldo_inicial)
    if ate:
        ajustes = ajustes.filter(data__lte=ate)
    return saldo + (ajustes.aggregate(s=Sum('valor'))['s'] or regras.ZERO)


def ajustes_de_saldo(contas):
    """{conta_id: último ajuste de saldo valendo} — o feito aqui (AjusteSaldo) ou o "Ajuste manual de saldo" do
    próprio Financeiro, o que for mais recente. É o sinal de "ajustado à mão" no card e nas Configurações."""
    from financeiro.servicos import ajustes_de_saldo as do_financeiro

    from .models import AjusteSaldo

    ids = [c.pk if hasattr(c, 'pk') else c for c in contas]
    ultimos = dict(do_financeiro(ids))
    for a in AjusteSaldo.objects.filter(conta_id__in=ids).select_related('criado_por').order_by('conta_id', '-data', '-id'):
        atual = ultimos.get(a.conta_id)
        if atual is None or (a.data, a.criado_em) >= (atual.data, atual.criado_em):
            ultimos[a.conta_id] = a
    return ultimos


@transaction.atomic
def ajustar_saldo(conta, data, saldo_correto, motivo='', usuario=None):
    """Deixa o saldo da conta no Contas a Pagar em ``saldo_correto`` no fim do dia ``data`` — só aqui.

    A diferença entre o saldo daqui (Financeiro + ajustes daqui) e o informado vira um AjusteSaldo; o
    Financeiro não muda. Mesmas regras do ajuste de lá: sem data futura, nem antes do saldo inicial da conta.
    """
    from financeiro.models import ContaBancaria as ContaFinanceiro
    from financeiro.servicos import RegraFinanceira, _brl

    from .models import AjusteSaldo

    hoje = timezone.localdate()
    if data is None:
        raise RegraFinanceira('Informe a data do saldo.')
    if data > hoje:
        raise RegraFinanceira('O saldo não pode ser ajustado numa data futura.')
    conta = ContaFinanceiro.objects.select_for_update().get(pk=conta.pk)  # dois ajustes ao mesmo tempo não somam
    if data < conta.data_saldo_inicial:
        raise RegraFinanceira(f'A conta começa em {conta.data_saldo_inicial:%d/%m/%Y}: para antes disso, '
                              'edite o saldo inicial da conta no Financeiro.')
    atual = saldo_da_conta(conta, ate=data)
    diferenca = saldo_correto - atual
    if not diferenca:
        raise RegraFinanceira(f'O saldo em {data:%d/%m/%Y} já é {_brl(atual)}: nada a ajustar.')
    return AjusteSaldo.objects.create(conta=conta, data=data, valor=diferenca, saldo_antes=atual,
                                      saldo_depois=saldo_correto, motivo=' '.join((motivo or '').split())[:255],
                                      criado_por=usuario)


def saldos_do_financeiro(contas):
    """Põe em cada conta o saldo de hoje no Financeiro (``saldo_financeiro``) e o último ajuste feito à mão lá
    (``ajuste_manual``, ou None). Devolve a soma das contas em uso. Pedido de 04/12/2026: "Precisa refletir o
    saldo das contas puxadas de lá também"."""
    from decimal import Decimal

    ajustes = ajustes_de_saldo([c.conta_financeiro_id for c in contas])
    total = Decimal('0.00')
    for c in contas:
        c.saldo_financeiro = saldo_da_conta(c.conta_financeiro)   # com os ajustes feitos aqui (08/12/2026)
        c.ajuste_manual = ajustes.get(c.conta_financeiro_id)
        if c.ativo:
            total += c.saldo_financeiro
    return total


def contexto_regras():
    """(bancos, categorias, config) como o carregar_ctx() antigo."""
    bancos = [b.como_dict() for b in contas_do_financeiro()]
    cats = regras.mapa_categorias(Categoria.objects.values_list('tipo', 'categoria'))
    cfg = ConfiguracaoContasPagar.atual().como_dict()
    return bancos, cats, cfg


def _num(v):
    return float(v) if v is not None else 0.0


# ── Contas lançadas no Financeiro (/financeiro/pagar/) ─────────────────────
# Pedido de 03/12/2026: "Sempre que for lançado [em /financeiro/pagar/], além do que já existe, deve vir para
# /contas-a-pagar/". Entram no rascunho como uma linha a mais da base, com as mesmas colunas do relatório.
# Só as lançadas no portal: as que vieram do sistema antigo (com Nº do movimento) já estão na BASE VIVOGO.
MARCA_FINANCEIRO = '_financeiro_id'
ARQUIVO_SO_FINANCEIRO = 'Contas lançadas no Financeiro'


def _br(d):
    return d.strftime('%d/%m/%Y') if d else ''


def _valor_br(v):
    return f'{v:.2f}'.replace('.', ',')


def abertos_do_financeiro():
    from financeiro.models import Titulo
    return (Titulo.objects.filter(tipo='PAGAR', status__in=('ABERTO', 'PARCIAL'), numero_movimento='')
            .select_related('loja', 'plano', 'plano__pai', 'conta_prevista').order_by('vencimento', 'id'))


def linha_do_financeiro(t):
    """O título do Financeiro com as colunas da BASE VIVOGO (o que as regras daqui leem)."""
    conta = t.conta_prevista
    if conta is None:
        debito = ''
    elif conta.tipo == 'CAIXA':
        debito = 'Caixa'
    else:
        debito = 'Conta ( AG: %s CC: %s)' % (_agencia_sem_digito(conta.agencia),
                                             re.sub(r'\D', '', (conta.conta or '').split('-')[0]))
    plano = t.plano
    return {
        MARCA_FINANCEIRO: t.pk,
        'Situação': 'A Pagar',
        'Data de lançamento': _br(timezone.localtime(t.criado_em).date() if t.criado_em else None),
        'Data de vencimento': _br(t.vencimento),
        'Forma pagamento': t.get_forma_display() if t.forma else '',
        'Filial': t.loja.name if t.loja_id else '',
        'Plano de Contas': (plano.pai.nome if plano and plano.pai_id else (plano.nome if plano else '')),
        'Despesa': plano.nome if plano else t.descricao,
        'Obs. despesa': t.descricao,
        'Fornecedor': t.pessoa_nome,
        'CNPJ/CPF Fornecedor': t.pessoa_documento,
        'Nº do movimento': f'FIN {t.numero}' if t.numero else f'FIN #{t.pk}',
        'Nº do documento / Linha de pagamento': t.codigo_barras or t.numero_documento,
        'Nota fiscal': t.numero_documento,
        'Observações': (t.descricao + (f' ({t.rotulo_parcela})' if t.rotulo_parcela else '')
                        + (f' - Nº Chamado {t.numero_chamado}' if t.numero_chamado else '')),
        'Débito': debito,
        'Valor total': _valor_br(t.valor),
        'Valor líquido': _valor_br(t.saldo),
    }


def trazer_do_financeiro(r):
    """Põe no rascunho as contas em aberto lançadas no Financeiro; as que foram pagas ou canceladas lá saem,
    e as que mudaram (valor, vencimento, conta…) são atualizadas. Devolve quantas estão no rascunho."""
    abertos = {t.pk: t for t in abertos_do_financeiro()}
    ja = {}
    for tr in r.titulos.all():
        fid = (tr.dados or {}).get(MARCA_FINANCEIRO)
        if fid:
            ja[fid] = tr
    sair = [tr.pk for fid, tr in ja.items() if fid not in abertos]
    if sair:
        TituloRascunho.objects.filter(pk__in=sair).delete()
    novos = []
    for fid, t in abertos.items():
        linha = linha_do_financeiro(t)
        if fid in ja:
            tr = ja[fid]
            if tr.dados != linha or tr.vencimento != t.vencimento or tr.valor != t.saldo:
                TituloRascunho.objects.filter(pk=tr.pk).update(dados=linha, vencimento=t.vencimento, valor=t.saldo)
        else:
            novos.append(TituloRascunho(rascunho=r, vencimento=t.vencimento, valor=t.saldo, dados=linha))
    TituloRascunho.objects.bulk_create(novos)
    return len(abertos)


# ── Rascunho ───────────────────────────────────────────────────────────────
@transaction.atomic
def importar(user, nome, conteudo):
    """Lê a BASE VIVOGO e cria o rascunho (levanta ``regras.ArquivoInvalido``). Sem arquivo
    (``conteudo`` None), o rascunho nasce só com as contas lançadas no Financeiro."""
    if conteudo is None:
        linhas = []
        nome = ARQUIVO_SO_FINANCEIRO
    else:
        linhas = regras.ler_arquivo(nome, conteudo)
        regras.validar_linhas(linhas)
    hoje = timezone.localdate()
    r = Rascunho.objects.create(user=user, arquivo=(nome or '')[:255], data_pagamento=hoje, venc_ini=hoje,
                                venc_fim=hoje, qtd_linhas=len(linhas))
    TituloRascunho.objects.bulk_create([
        TituloRascunho(rascunho=r, vencimento=regras.parse_data(row.get('Data de vencimento')),
                       valor=regras.dinheiro(regras.parse_num(row.get('Valor líquido'))), dados=row)
        for row in linhas], batch_size=500)
    do_financeiro = trazer_do_financeiro(r)
    if do_financeiro or conteudo is None:
        r.qtd_linhas = len(linhas) + do_financeiro
        r.save(update_fields=['qtd_linhas'])
    aviso = ''
    try:  # pré-preenche os saldos (sem transferência) com o último dia publicado
        por_nome = {c.nome: c for c in contas_do_financeiro()}
        novos = []
        for s in mysql.ultimos_saldos():
            conta = por_nome.get(s['banco'])
            if conta:
                novos.append(SaldoRascunho(rascunho=r, conta=conta, aplicacao=regras.dinheiro(s.get('aplicacao') or 0),
                                           garantida=regras.dinheiro(s.get('conta_garantida') or 0),
                                           saldo=regras.dinheiro(s.get('saldo') or 0)))
        SaldoRascunho.objects.bulk_create(novos)
    except mysql.ContasPagarIndisponivel as exc:
        aviso = f'Os saldos não vieram pré-preenchidos: {exc}'
    return r, aviso


def titulos_do_rascunho(r, ctx=None):
    bancos, cats, cfg = ctx or contexto_regras()
    return [regras.titulo_tratado(t.id, t.vencimento, t.valor, t.excluido, t.dados, bancos, cats, cfg)
            for t in r.titulos.all()]


def detalhe(r):
    """O que a tela de montagem precisa (JSON)."""
    trazer_do_financeiro(r)
    ctx = contexto_regras()
    titulos = titulos_do_rascunho(r, ctx)
    for t in titulos:
        t['valor'] = float(t['valor'])
    bancos = [dict(b, nome=regras.nome_banco(b)) for b in ctx[0] if b['ativo']]
    saldos = [{'banco_id': s.conta_id, 'aplicacao': _num(s.aplicacao), 'garantida': _num(s.garantida),
               'saldo': _num(s.saldo), 'transferencia': _num(s.transferencia)} for s in r.saldos.all()]
    return {'upload': {'id': r.id, 'arquivo': r.arquivo, 'criado_em': timezone.localtime(r.criado_em).isoformat(),
                       'data_pagamento': r.data_pagamento.isoformat(), 'venc_ini': r.venc_ini.isoformat(),
                       'venc_fim': r.venc_fim.isoformat(), 'qtd_linhas': r.qtd_linhas},
            'titulos': titulos, 'saldos': saldos, 'bancos': bancos}


def _data(v, campo):
    d = regras.parse_data(v)
    if d is None:
        raise ValueError(f'Data inválida em {campo}.')
    return d


@transaction.atomic
def salvar(r, dados):
    """Grava datas, títulos desmarcados e saldos (o PUT /uploads/<id> antigo)."""
    campos = []
    for k, rotulo in (('data_pagamento', 'data de pagamento'), ('venc_ini', 'vencimento de'),
                      ('venc_fim', 'vencimento até')):
        if k in dados:
            setattr(r, k, _data(dados[k], rotulo))
            campos.append(k)
    if r.venc_ini > r.venc_fim:
        raise ValueError('O vencimento inicial está depois do final.')
    if campos:
        r.save(update_fields=campos)
    if 'excluidos' in dados:
        ids = {int(i) for i in dados.get('excluidos') or [] if str(i).lstrip('-').isdigit()}
        r.titulos.update(excluido=False)
        if ids:
            r.titulos.filter(id__in=ids).update(excluido=True)
    if 'saldos' in dados:
        validas = set(contas_do_financeiro().values_list('id', flat=True))
        r.saldos.all().delete()
        vistos = set()
        novos = []
        for s in dados.get('saldos') or []:
            try:
                bid = int(s.get('banco_id'))
            except (TypeError, ValueError):
                continue
            if bid not in validas or bid in vistos:
                continue
            vistos.add(bid)
            novos.append(SaldoRascunho(rascunho=r, conta_id=bid,
                                       **{k: regras.dinheiro(regras.parse_num(s.get(k)))
                                          for k in ('aplicacao', 'garantida', 'saldo', 'transferencia')}))
        SaldoRascunho.objects.bulk_create(novos)


def calcular_publicacao(r, agora=None):
    """(selecionados, linhas de títulos, linhas de saldo) do rascunho (atualiza só as contas do Financeiro)."""
    trazer_do_financeiro(r)
    ctx = contexto_regras()
    titulos = titulos_do_rascunho(r, ctx)
    sel = regras.selecionados(titulos, r.venc_ini, r.venc_fim)
    saldos = {s.conta_id: {'aplicacao': s.aplicacao, 'garantida': s.garantida, 'saldo': s.saldo,
                           'transferencia': s.transferencia} for s in r.saldos.all()}
    agora = agora or timezone.localtime().replace(tzinfo=None, microsecond=0)
    lt, ls = regras.linhas_para_publicar(r.data_pagamento, sel, ctx[0], saldos, agora)
    return sel, lt, ls


def publicar(r, user):
    """Grava o dia no MySQL (substituindo o que havia), registra no log e apaga o rascunho."""
    sel, lt, ls = calcular_publicacao(r)
    antes = mysql.gravar_dia(r.data_pagamento, lt, ls)
    valor = sum((t['valor'] for t in sel), regras.ZERO)
    venc = sorted(t['vencimento'] for t in sel if t['vencimento'])
    with transaction.atomic():
        LogContasPagar.objects.create(
            acao=LogContasPagar.PUBLICOU, user=user, data_pagamento=r.data_pagamento, qtd_titulos=len(sel),
            valor=valor, arquivo=r.arquivo[:255],
            detalhe={'venc_ini': r.venc_ini.isoformat(), 'venc_fim': r.venc_fim.isoformat(),
                     'vencimentos': [venc[0], venc[-1]] if venc else [],
                     'substituiu': {'qtd': int((antes or {}).get('qtd') or 0),
                                    'valor': float((antes or {}).get('valor') or 0)},
                     'saldos': [{'banco': l[1], 'pagamentos': float(l[7]), 'saldo_final': float(l[9])} for l in ls]})
        r.delete()  # o arquivo importado não fica no histórico
    return {'data_pagamento': r.data_pagamento.isoformat(), 'titulos': len(sel), 'valor': float(valor)}


def excluir_dia(dia, user):
    antes = mysql.excluir_dia(dia)
    LogContasPagar.objects.create(acao=LogContasPagar.EXCLUIU_DIA, user=user, data_pagamento=dia,
                                  qtd_titulos=int(antes.get('qtd') or 0), valor=regras.dinheiro(antes.get('valor') or 0),
                                  detalhe={'saldos': int(antes.get('saldos') or 0)})
    return antes


def sem_categoria():
    """Tipos (Agging) dos rascunhos que ainda não têm categoria: [(tipo, qtd)]."""
    bancos, cats, cfg = contexto_regras()
    faltando = {}
    for dados in TituloRascunho.objects.values_list('dados', flat=True).iterator():
        ag, _, _ = regras.tratar(dados, bancos, cats, cfg)
        if ag.strip().upper() not in cats:
            faltando[ag] = faltando.get(ag, 0) + 1
    return sorted(faltando.items(), key=lambda x: (-x[1], x[0]))


# ── Painel e histórico ─────────────────────────────────────────────────────
ORIGEM_PROGRAMADO = 'Programado'
ORIGEM_FINANCEIRO = 'Financeiro'


def _movimentos_do_titulo(t):
    """Os Nº do movimento com que este título pode ter sido publicado: o do sistema antigo e o "FIN …" daqui."""
    saida = {f'FIN {t.numero}' if t.numero else f'FIN #{t.pk}'}
    if t.numero_movimento:
        saida.add(t.numero_movimento.strip())
    return saida


def _debito_da_conta(conta):
    if conta is None:
        return ''
    if conta.tipo == 'CAIXA':
        return 'Caixa'
    return 'Conta ( AG: %s CC: %s)' % (_agencia_sem_digito(conta.agencia),
                                       re.sub(r'\D', '', (conta.conta or '').split('-')[0]))


def do_financeiro_no_periodo(ini, fim, publicados=(), ctx=None):
    """Tudo do /financeiro/pagar/ que cai no período, no formato das linhas do painel.

    Pedido de 04/12/2026: "/contas-a-pagar/ deve mostrar automaticamente tudo do /financeiro/pagar/".
    - em aberto (ABERTO/PARCIAL): pela data de vencimento, valor = saldo, banco = conta prevista;
    - pago: cada baixa não estornada, pela data do pagamento, valor = o que saiu, banco = conta da baixa.
    O que já foi publicado pelo "Pagar hoje" (mesmo Nº do movimento e vencimento) não se repete.
    Cancelado não entra. Tipo macro, agging e banco saem das mesmas regras do rascunho.
    """
    from financeiro.models import Baixa, Titulo

    bancos, cats, cfg = ctx or contexto_regras()
    ja = {(str(m or '').strip(), str(v or '')[:10]) for m, v in publicados}

    def publicado(t):
        venc = t.vencimento.isoformat() if t.vencimento else ''
        return any((m, venc) in ja for m in _movimentos_do_titulo(t))

    def linha(t, dia, valor, situacao, conta):
        row = linha_do_financeiro(t)
        row['Débito'] = _debito_da_conta(conta)
        row['Valor líquido'] = _valor_br(valor)
        tr = regras.titulo_tratado(t.pk, t.vencimento, valor, False, row, bancos, cats, cfg)
        return {'data_pagamento': dia.isoformat(), 'vencimento': tr['vencimento'], 'fornecedor': tr['fornecedor'],
                'filial': tr['filial'], 'observacoes': tr['observacoes'], 'tipo_macro': tr['tipo_macro'],
                'banco': tr['banco'], 'valor': regras.dinheiro(valor), 'despesa': tr['despesa'],
                'plano_conta': f'{t.plano.codigo} · {t.plano.nome}' if t.plano_id else '',
                'plano_grupo': t.plano.pai.nome if t.plano_id and t.plano.pai_id else '',
                'origem': ORIGEM_FINANCEIRO, 'situacao_financeiro': situacao, 'titulo_id': t.pk}

    saida = []
    relacionados = ('loja', 'plano', 'plano__pai', 'conta_prevista')
    for t in (Titulo.objects.filter(tipo='PAGAR', status__in=('ABERTO', 'PARCIAL'), vencimento__range=(ini, fim))
              .select_related(*relacionados).order_by('vencimento', 'id')):
        if t.saldo > 0 and not publicado(t):
            saida.append(linha(t, t.vencimento, t.saldo, 'Em aberto', t.conta_prevista))
    for b in (Baixa.objects.filter(titulo__tipo='PAGAR', estornada=False, data__range=(ini, fim))
              .select_related('conta', *[f'titulo__{r}' for r in relacionados]).order_by('data', 'id')):
        if b.total > 0 and not publicado(b.titulo):
            saida.append(linha(b.titulo, b.data, b.total, 'Pago', b.conta))
    return saida


def painel(ini, fim):
    """O painel do período: o que o "Pagar hoje" publicou no MySQL e tudo do /financeiro/pagar/.

    Os saldos dos bancos vêm do Financeiro (saldos_no_acompanhamento). Sem o MySQL, o painel mostra o Financeiro e
    devolve o motivo em ``aviso`` (antes a tela ficava só com o erro).
    """
    aviso = ''
    try:
        titulos, saldos = mysql.ler_periodo(ini, fim)
    except mysql.ContasPagarIndisponivel as exc:
        titulos, saldos, aviso = [], [], str(exc)
    ctx = contexto_regras()
    bancos_cad = ctx[0]
    dados = regras.montar_painel(ini, fim, titulos, saldos, bancos_cad)
    for t in dados['titulos']:
        t['origem'] = ORIGEM_PROGRAMADO
    do_fin = do_financeiro_no_periodo(ini, fim, [(t.get('num_movimento'), t.get('vencimento')) for t in titulos], ctx)
    dados['titulos'] += do_fin
    dados['dias'] = sorted(set(dados['dias']) | {t['data_pagamento'] for t in do_fin})
    dados['financeiro'] = {
        'qtd': len(do_fin),
        'aberto': sum((t['valor'] for t in do_fin if t['situacao_financeiro'] == 'Em aberto'), regras.ZERO),
        'pago': sum((t['valor'] for t in do_fin if t['situacao_financeiro'] == 'Pago'), regras.ZERO),
        'qtd_aberto': sum(1 for t in do_fin if t['situacao_financeiro'] == 'Em aberto'),
        'qtd_pago': sum(1 for t in do_fin if t['situacao_financeiro'] == 'Pago'),
    }
    dados['qtd_programados'] = len(titulos)
    dados['aviso'] = aviso
    saldos_no_acompanhamento(dados['bancos'], do_fin, ini, fim, bancos_cad)
    aplicar_ajustes_do_acompanhamento(dados['bancos'], ini, fim)
    return dados


def aplicar_ajustes_do_acompanhamento(linhas, ini, fim):
    """Pagamentos/transferência/aplicação editados à mão no card (AjusteAcompanhamento do mesmo período) por cima do calculado.

    Cada linha guarda o calculado em ``pagamentos_calculado``/``transferencia_calculado`` e o ajuste em ``ajuste_card``;
    o saldo final é refeito com os valores editados. ``base`` = aplicação + garantida + saldo (o que o saldo final parte).
    """
    from .models import AjusteAcompanhamento

    ajustes = {a.banco: a for a in AjusteAcompanhamento.objects.filter(ini=ini, fim=fim).select_related('atualizado_por')}
    for b in linhas:
        b['pagamentos_calculado'], b['transferencia_calculado'] = b['pagamentos'], b['transferencia']
        b['aplicacao_calculado'] = b['aplicacao']
        # A aplicação de uma conta do tipo Aplicação no Financeiro tem o lápis do saldo; as outras, o do card.
        b['aplicacao_no_card'] = b.get('tipo_financeiro') != 'APLICACAO'
        a = ajustes.get(b['banco'])
        b['ajuste_card'] = a
        if a is not None and a.aplicacao is not None and b['aplicacao_no_card']:
            b['aplicacao'] = a.aplicacao
            b['total'] = b['aplicacao'] + b['garantida'] + b['saldo']
        b['base'] = b['aplicacao'] + b['garantida'] + b['saldo']
        b['base_sem_aplicacao'] = b['garantida'] + b['saldo']
        if a is None:
            continue
        if a.pagamentos is not None:
            b['pagamentos'] = a.pagamentos
        if a.transferencia is not None:
            b['transferencia'] = a.transferencia
        b['saldo_final'] = regras.saldo_final(b['aplicacao'], b['garantida'], b['saldo'], b['pagamentos'],
                                              b['transferencia'])


class AjusteInvalido(ValueError):
    pass


def salvar_ajuste_do_acompanhamento(ini, fim, banco, pagamentos, transferencia, calculado, user, aplicacao=None):
    """Grava (ou apaga, se tudo vier vazio) o que foi editado no card. ``calculado`` = (pagamentos, transf.[, aplicação])."""
    from .models import AjusteAcompanhamento

    banco = (banco or '').strip()[:200]
    if not banco:
        raise AjusteInvalido('Banco não informado.')
    if ini is None or fim is None or fim < ini:
        raise AjusteInvalido('Período inválido.')
    if pagamentos is not None and pagamentos < 0:
        raise AjusteInvalido('Pagamentos não podem ser negativos.')
    if aplicacao is not None and aplicacao < 0:
        raise AjusteInvalido('A aplicação não pode ser negativa.')
    limite = regras.ZERO + 10 ** 12
    for v in (pagamentos, transferencia, aplicacao):
        if v is not None and abs(v) > limite:
            raise AjusteInvalido('Valor alto demais.')
    if pagamentos is None and transferencia is None and aplicacao is None:
        AjusteAcompanhamento.objects.filter(ini=ini, fim=fim, banco=banco).delete()
        return None
    ajuste, _ = AjusteAcompanhamento.objects.update_or_create(
        ini=ini, fim=fim, banco=banco,
        defaults={'pagamentos': pagamentos, 'transferencia': transferencia, 'aplicacao': aplicacao,
                  'pagamentos_calculado': calculado[0], 'transferencia_calculado': calculado[1],
                  'aplicacao_calculado': calculado[2] if len(calculado) > 2 else None, 'atualizado_por': user})
    return ajuste


def saldos_no_acompanhamento(linhas, do_fin, ini, fim, bancos_cad, hoje=None):
    """O card "Acompanhamento de contas" com o saldo de cada conta no Financeiro (editável lá e daqui).

    Pedido de 04/12/2026: "No card 'Acompanhamento de contas', deve refletir os saldos e poder editar também".
    - período que chega a hoje ou adiante: saldo = o de hoje no Financeiro (já sem o que foi pago); pagamentos =
      a programação publicada + o que está em aberto no Financeiro para a conta no período;
    - período todo no passado: saldo = o da véspera do período; pagamentos = publicada + tudo do Financeiro no período.
    Conta do tipo Aplicação entra na coluna Aplicação. Aplicação/garantida/transferência publicadas continuam.
    Cada linha ganha ``conta_financeiro_id``, ``saldo_em``, ``editavel`` e ``ajuste_manual``.
    """
    from datetime import timedelta

    hoje = hoje or timezone.localdate()
    por_nome = {regras.nome_banco(b): b['id'] for b in bancos_cad}
    espelhos = {c.pk: c for c in ContaBancaria.objects.filter(pk__in=por_nome.values(), conta_financeiro__isnull=False)
                .select_related('conta_financeiro')}
    passado = fim < hoje
    saldo_em = (ini - timedelta(days=1)) if passado else hoje
    ajustes = ajustes_de_saldo([c.conta_financeiro_id for c in espelhos.values()])
    for b in linhas:
        espelho = espelhos.get(por_nome.get(b['banco']))
        if espelho is None:
            continue
        conta = espelho.conta_financeiro
        saldo = saldo_da_conta(conta, ate=saldo_em) if saldo_em >= conta.data_saldo_inicial else conta.saldo_inicial
        do_banco = [t for t in do_fin if t['banco'] == b['banco'] and (passado or t['situacao_financeiro'] == 'Em aberto')]
        if conta.tipo == 'APLICACAO':
            b['aplicacao'] = saldo
        else:
            b['saldo'] = saldo
        b['pagamentos'] = b['pagamentos'] + sum((t['valor'] for t in do_banco), regras.ZERO)
        b['saldo_final'] = regras.saldo_final(b['aplicacao'], b['garantida'], b['saldo'], b['pagamentos'],
                                              b['transferencia'])
        b['total'] = b['aplicacao'] + b['garantida'] + b['saldo']
        b.update({'conta_financeiro_id': conta.pk, 'saldo_em': saldo_em, 'editavel': not passado and conta.ativa,
                  'saldo_atual': saldo, 'ajuste_manual': ajustes.get(conta.pk), 'tipo_financeiro': conta.tipo})


def historico():
    saida = []
    for h in mysql.historico():
        saida.append({'data_pagamento': _como_data(h['data_pagamento']), 'qtd': int(h['qtd'] or 0),
                      'valor': regras.dinheiro(h['valor'] or 0), 'venc_ini': _como_data(h.get('venc_ini')),
                      'venc_fim': _como_data(h.get('venc_fim')), 'publicado_em': h.get('publicado_em')})
    return saida


def _como_data(v):
    if v is None or isinstance(v, date):
        return v
    return regras.parse_data(v)
