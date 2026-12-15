"""As regras do dinheiro: lançar, parcelar, baixar, estornar, cancelar e lançar no banco.

As telas só chamam daqui — assim a regra (e a auditoria) é uma só, venha o
pedido do formulário, do lote ou da entrada de nota fiscal.
"""
import calendar
import uuid
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from . import auditoria
from .importacao_titulos import chave_texto
from .models import Baixa, DespesaMes, DespesaMesTitulo, DespesaRecorrente, MovimentoBancario, Titulo

ZERO = Decimal('0.00')
CENTAVO = Decimal('0.01')


class RegraFinanceira(Exception):
    """A operação não pode ser feita (a mensagem vai para a tela)."""


def somar_meses(dia, meses):
    mes = dia.month - 1 + meses
    ano = dia.year + mes // 12
    mes = mes % 12 + 1
    return date(ano, mes, min(dia.day, calendar.monthrange(ano, mes)[1]))


def dividir(valor, partes):
    """Divide em partes iguais; os centavos que sobram vão para a última."""
    base = (valor / partes).quantize(CENTAVO, rounding=ROUND_DOWN)
    valores = [base] * partes
    valores[-1] = valor - base * (partes - 1)
    return valores


def _area(titulo):
    return 'pagar' if titulo.tipo == 'PAGAR' else 'receber'


# ── Títulos ─────────────────────────────────────────────────────────────────
@transaction.atomic
def criar_titulos(dados, usuario=None, request=None, parcelas=1, intervalo='MENSAL', vencimentos=None,
                  valores=None, anexo=None):
    """Cria o título (ou as parcelas). `dados` são os campos do Titulo.

    `vencimentos`/`valores` (listas) mandam quando vêm de fora — as duplicatas
    da nota fiscal, por exemplo. Senão o valor é dividido em `parcelas` iguais,
    de mês em mês (ou a cada 7/15/30 dias) a partir do vencimento.
    """
    valor = Decimal(dados['valor'])
    if valor <= ZERO:
        raise RegraFinanceira('O valor precisa ser maior que zero.')
    parcelas = max(1, min(int(parcelas or 1), 120))
    if valores:
        parcelas = len(valores)
    elif parcelas > 1:
        valores = dividir(valor, parcelas)
    else:
        valores = [valor]
    if not vencimentos:
        primeiro = dados['vencimento']
        vencimentos = []
        for i in range(parcelas):
            if intervalo == 'MENSAL':
                vencimentos.append(somar_meses(primeiro, i))
            else:
                vencimentos.append(primeiro + timedelta(days=int(intervalo) * i))
    grupo = uuid.uuid4()
    criados = []
    for i, (venc, parte) in enumerate(zip(vencimentos, valores), start=1):
        campos = dict(dados, valor=parte, vencimento=venc, parcela=i, parcelas=parcelas, grupo=grupo,
                      criado_por=usuario)
        titulo = Titulo(**campos)
        if anexo is not None and i == 1:
            titulo.anexo = anexo
            titulo.anexo_nome = getattr(anexo, 'name', '')[:255]
        elif anexo is not None and criados:
            titulo.anexo = criados[0].anexo.name
            titulo.anexo_nome = criados[0].anexo_nome
        titulo.save()
        criados.append(titulo)
        auditoria.registrar(request, 'CRIAR', f'Lançou {titulo.get_tipo_display().lower()}: {titulo.descricao}'
                            + (f' ({titulo.rotulo_parcela})' if titulo.rotulo_parcela else ''),
                            area=_area(titulo), obj=titulo, valor=titulo.valor, depois=auditoria.foto(titulo),
                            usuario=usuario)
    numerar()
    for t in criados:
        t.refresh_from_db(fields=['numero'])
    return criados


def numerar():
    """Dá o Nº a todo título que ainda não tem (lançado aqui, importado ou criado por servidor com código antigo).

    Sequência própria de cada tipo (a pagar e a receber); as parcelas de um lançamento dividem o mesmo número.
    O lock do Postgres evita dois lançamentos ao mesmo tempo com o mesmo número."""
    from django.db import connection
    from django.db.models import Max
    if connection.vendor == 'postgresql':
        with connection.cursor() as c:
            c.execute('SELECT pg_advisory_xact_lock(%s)', [7301202612])
    faltam = list(Titulo.objects.filter(numero__isnull=True).order_by('id').values_list('id', 'tipo', 'grupo'))
    if not faltam:
        return 0
    ultimo = {tipo: Titulo.objects.filter(tipo=tipo).aggregate(m=Max('numero'))['m'] or 0 for tipo in {f[1] for f in faltam}}
    ja = dict(Titulo.objects.filter(grupo__in={f[2] for f in faltam}, numero__isnull=False)
              .values_list('grupo', 'numero'))
    por_numero = {}
    for pk, tipo, grupo in faltam:
        if grupo not in ja:
            ultimo[tipo] += 1
            ja[grupo] = ultimo[tipo]
        por_numero.setdefault(ja[grupo], []).append(pk)
    for numero, ids in por_numero.items():
        Titulo.objects.filter(pk__in=ids).update(numero=numero)
    return len(faltam)


def _cronograma(valor, vencimento, parcelas=1, intervalo='MENSAL', vencimentos=None, valores=None):
    """(vencimentos, valores) do título inteiro, com a mesma regra de criar_titulos."""
    if valores:
        return list(vencimentos), list(valores)
    parcelas = max(1, min(int(parcelas or 1), 120))
    valores = dividir(Decimal(valor), parcelas) if parcelas > 1 else [Decimal(valor)]
    if intervalo == 'MENSAL':
        datas = [somar_meses(vencimento, i) for i in range(parcelas)]
    else:
        datas = [vencimento + timedelta(days=int(intervalo) * i) for i in range(parcelas)]
    return datas, valores


def _partes_do_rateio(valor, rateio):
    """Valor dividido pelas proporções (arredondamento comum; o que sobra fica com a última loja)."""
    partes = [(valor * pct / 100).quantize(CENTAVO, rounding=ROUND_HALF_UP) for _l, pct in rateio[:-1]]
    return partes + [valor - sum(partes)]


def _brl(v):
    return 'R$ ' + f'{v:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def descrever_rateio(titulo):
    return '; '.join(f'{r.nome} {_brl(r.valor)}' for r in titulo.rateios.select_related('loja').order_by('-valor', 'id'))


def aplicar_rateio(titulo, rateio):
    """Grava (substituindo) quanto do título é de cada loja. O título segue um só; a loja dele vira a de maior parte.

    `rateio` = [(loja, proporção em %)]; as partes somam exatamente o valor do título. A loja pode ser um texto
    (loja digitada à mão, fora do cadastro): fica registrada pelo nome e não vira a loja do título.
    """
    from .models import RateioTitulo
    partes = _partes_do_rateio(titulo.valor, rateio)
    if any(v <= ZERO for v in partes):
        raise RegraFinanceira('Com esse rateio alguma loja ficaria com valor zerado'
                              + (f' na parcela {titulo.parcela}.' if titulo.parcelas > 1 else '.'))
    RateioTitulo.objects.filter(titulo=titulo).delete()
    RateioTitulo.objects.bulk_create([
        RateioTitulo(titulo=titulo, loja=None if isinstance(loja, str) else loja,
                     loja_nome=loja[:120] if isinstance(loja, str) else '', valor=v)
        for (loja, _p), v in zip(rateio, partes)])
    cadastradas = [(l, v) for (l, _p), v in zip(rateio, partes) if not isinstance(l, str)]
    principal = max(cadastradas, key=lambda x: x[1])[0] if cadastradas else None
    if principal is not None and titulo.loja_id != principal.pk:
        titulo.loja = principal
        titulo.save(update_fields=['loja', 'atualizado_em'])
    return partes


def ajustar_rateio_ao_valor(titulo):
    """O valor do título mudou: o rateio acompanha, na mesma proporção que tinha."""
    linhas = list(titulo.rateios.select_related('loja').order_by('-valor', 'id'))
    soma = sum(r.valor for r in linhas)
    if not linhas or soma == titulo.valor or soma <= ZERO:
        return
    aplicar_rateio(titulo, [(r.loja or r.loja_nome, r.valor * 100 / soma) for r in linhas])


@transaction.atomic
def criar_titulos_rateados(dados, rateio, usuario=None, request=None, parcelas=1, intervalo='MENSAL',
                           vencimentos=None, valores=None, anexo=None):
    """Lança o título (ou as parcelas) normalmente — uma despesa só — e informa a divisão entre lojas.

    `rateio` = [(loja, proporção em %)]; cada parcela recebe a divisão na mesma proporção.
    """
    primeira = next((l for l, _p in rateio if not isinstance(l, str)), dados.get('loja'))
    criados = criar_titulos(dict(dados, loja=primeira), usuario=usuario, request=request, parcelas=parcelas,
                            intervalo=intervalo, vencimentos=vencimentos, valores=valores, anexo=anexo)
    for t in criados:
        aplicar_rateio(t, rateio)
        auditoria.registrar(request, 'EDITAR', f'Rateio entre {len(rateio)} lojas: {descrever_rateio(t)}',
                            area=_area(t), obj=t, valor=t.valor, usuario=usuario)
    return criados


@transaction.atomic
def ratear_titulo(titulo, rateio, usuario=None, request=None, todas_parcelas=False):
    """Cria ou refaz a divisão de um título entre lojas (o título continua um só).

    Com `todas_parcelas`, as outras parcelas do lançamento (não canceladas) recebem a mesma proporção.
    Devolve (títulos rateados, parcelas puladas).
    """
    alvo = Titulo.objects.select_for_update().get(pk=titulo.pk)
    if alvo.status == 'CANCELADO':
        raise RegraFinanceira('Título cancelado não se rateia.')
    alvos, pulados = [alvo], []
    if todas_parcelas and alvo.parcelas > 1:
        for outro in Titulo.objects.select_for_update().filter(grupo=alvo.grupo).exclude(pk=alvo.pk).order_by('parcela'):
            (pulados if outro.status == 'CANCELADO' else alvos).append(outro)
    for t in sorted(alvos, key=lambda x: x.parcela):
        antes = descrever_rateio(t)
        aplicar_rateio(t, rateio)
        auditoria.registrar(request, 'EDITAR', (f'Refez o rateio' if antes else 'Rateou') + f' entre {len(rateio)} lojas: '
                            f'{descrever_rateio(t)}' + (f' (antes: {antes})' if antes else ''),
                            area=_area(t), obj=t, valor=t.valor, usuario=usuario)
    return alvos, pulados


@transaction.atomic
def tirar_rateio(titulo, loja, usuario=None, request=None, todas_parcelas=False):
    """Volta o título (e, se pedido, as outras parcelas) para uma loja só."""
    from .models import RateioTitulo
    alvos = [Titulo.objects.select_for_update().get(pk=titulo.pk)]
    if todas_parcelas and alvos[0].parcelas > 1:
        alvos += list(Titulo.objects.select_for_update().filter(grupo=alvos[0].grupo).exclude(pk=titulo.pk)
                      .exclude(status='CANCELADO'))
    for t in alvos:
        antes = descrever_rateio(t)
        if not antes:
            continue
        RateioTitulo.objects.filter(titulo=t).delete()
        t.loja = loja
        t.save(update_fields=['loja', 'atualizado_em'])
        auditoria.registrar(request, 'EDITAR', f'Tirou o rateio ({antes}); ficou na loja {loja.name if loja else "—"}',
                            area=_area(t), obj=t, valor=t.valor, usuario=usuario)
    return alvos


@transaction.atomic
def editar_titulo(titulo, campos, usuario=None, request=None):
    titulo = Titulo.objects.select_for_update().get(pk=titulo.pk)
    if titulo.status == 'CANCELADO':
        raise RegraFinanceira('Título cancelado não se edita.')
    antes = auditoria.foto(titulo)
    novo_valor = Decimal(campos.get('valor', titulo.valor))
    if novo_valor < titulo.valor_baixado:
        raise RegraFinanceira(f'O valor não pode ficar abaixo do que já foi baixado (R$ {titulo.valor_baixado}).')
    tinha_rateio = titulo.rateios.exists()
    for nome, valor in campos.items():
        if nome == 'loja' and tinha_rateio:
            continue                # com rateio, a loja é a de maior parte (muda pelo rateio)
        setattr(titulo, nome, valor)
    titulo.save()
    if tinha_rateio:
        ajustar_rateio_ao_valor(titulo)
    atualizar_status(titulo)
    a, d = auditoria.diferenca(antes, auditoria.foto(titulo))
    if d:
        auditoria.registrar(request, 'EDITAR', f'Editou {titulo.get_tipo_display().lower()}: {titulo.descricao}',
                            area=_area(titulo), obj=titulo, valor=titulo.valor, antes=a, depois=d, usuario=usuario)
    return titulo


def atualizar_status(titulo):
    """Recalcula o baixado e a situação a partir das baixas válidas."""
    if titulo.status == 'CANCELADO':
        return titulo
    baixado = titulo.baixas.filter(estornada=False).aggregate(s=Sum('valor'))['s'] or ZERO
    titulo.valor_baixado = baixado
    if baixado <= ZERO:
        titulo.status = 'ABERTO'
    elif baixado >= titulo.valor:
        titulo.status = 'QUITADO'
    else:
        titulo.status = 'PARCIAL'
    titulo.save(update_fields=['valor_baixado', 'status', 'atualizado_em'])
    return titulo


@transaction.atomic
def cancelar_titulo(titulo, motivo, usuario=None, request=None):
    titulo = Titulo.objects.select_for_update().get(pk=titulo.pk)
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise RegraFinanceira('Diga o motivo do cancelamento.')
    if titulo.status == 'CANCELADO':
        raise RegraFinanceira('O título já está cancelado.')
    if titulo.baixas.filter(estornada=False).exists():
        raise RegraFinanceira('O título tem baixa. Estorne a baixa antes de cancelar.')
    antes = auditoria.foto(titulo, ['status'])
    titulo.status = 'CANCELADO'
    titulo.cancelado_por, titulo.cancelado_em, titulo.motivo_cancelamento = usuario, timezone.now(), motivo[:255]
    titulo.save()
    auditoria.registrar(request, 'CANCELAR', f'Cancelou {titulo.get_tipo_display().lower()}: {titulo.descricao} — {motivo}',
                        area=_area(titulo), obj=titulo, valor=titulo.valor, antes=antes,
                        depois={'status': 'CANCELADO', 'motivo': motivo}, usuario=usuario)
    return titulo


@transaction.atomic
def excluir_titulo(titulo, usuario=None, request=None):
    """Só some o que nunca teve baixa (nem estornada): o resto se cancela."""
    if titulo.baixas.exists():
        raise RegraFinanceira('Título que já teve baixa não se exclui — cancele (o histórico fica).')
    foto, descricao, valor, loja = auditoria.foto(titulo), titulo.descricao, titulo.valor, titulo.loja
    area = _area(titulo)
    auditoria.registrar(request, 'EXCLUIR', f'Excluiu {titulo.get_tipo_display().lower()}: {descricao}', area=area,
                        obj=titulo, valor=valor, loja=loja, antes=foto, usuario=usuario)
    titulo.delete()


# ── Baixas ──────────────────────────────────────────────────────────────────
def _sinal(titulo):
    return Decimal('-1') if titulo.tipo == 'PAGAR' else Decimal('1')


def _validar_valores(valor, juros, multa, desconto):
    for nome, v in (('valor', valor), ('juros', juros), ('multa', multa), ('desconto', desconto)):
        if v < ZERO:
            raise RegraFinanceira(f'O campo {nome} não pode ser negativo.')
    if valor <= ZERO:
        raise RegraFinanceira('O valor da baixa precisa ser maior que zero.')
    if valor + juros + multa - desconto <= ZERO:
        raise RegraFinanceira('O desconto não pode ser maior que o valor pago.')


@transaction.atomic
def baixar(titulo, data, valor, conta, forma, juros=ZERO, multa=ZERO, desconto=ZERO, observacao='',
           comprovante=None, usuario=None, request=None):
    """Paga (ou recebe) `valor` do título na conta. Parcial é permitido."""
    titulo = Titulo.objects.select_for_update().get(pk=titulo.pk)
    if titulo.status == 'CANCELADO':
        raise RegraFinanceira('Título cancelado não recebe baixa.')
    if titulo.status == 'QUITADO':
        raise RegraFinanceira('Este título já está quitado.')
    if not conta or not conta.ativa:
        raise RegraFinanceira('Escolha uma conta bancária ativa.')
    if data > timezone.localdate() + timedelta(days=1):
        raise RegraFinanceira('A data da baixa não pode ser no futuro.')
    _validar_valores(valor, juros, multa, desconto)
    if valor > titulo.saldo:
        raise RegraFinanceira(f'O valor passa do saldo do título (R$ {titulo.saldo}). Juros e multa vão nos campos próprios.')
    baixa = Baixa(titulo=titulo, data=data, valor=valor, juros=juros, multa=multa, desconto=desconto, conta=conta,
                  forma=forma or titulo.forma or 'OUTRO', observacao=(observacao or '')[:255], criado_por=usuario)
    if comprovante is not None:
        baixa.comprovante = comprovante
        baixa.comprovante_nome = getattr(comprovante, 'name', '')[:255]
    baixa.save()
    verbo = 'Pagamento' if titulo.tipo == 'PAGAR' else 'Recebimento'
    MovimentoBancario.objects.create(
        conta=conta, data=data, valor=_sinal(titulo) * baixa.total, origem='BAIXA', baixa=baixa,
        descricao=f'{verbo}: {titulo.descricao}'[:200], plano=titulo.plano, criado_por=usuario)
    atualizar_status(titulo)
    auditoria.registrar(request, 'BAIXAR',
                        f'{"Pagou" if titulo.tipo == "PAGAR" else "Recebeu"} {titulo.descricao}'
                        f'{" (" + titulo.rotulo_parcela + ")" if titulo.rotulo_parcela else ""} em {conta.nome}',
                        area='baixas', obj=baixa, valor=baixa.total, loja=titulo.loja,
                        depois=auditoria.foto(baixa), usuario=usuario)
    return baixa


def _desconciliar(movimento, usuario=None, request=None, motivo=''):
    linha = getattr(movimento, 'extrato_linha', None)
    if linha is not None:
        linha.movimento = None
        linha.conciliada_por = linha.conciliada_em = None
        linha.save(update_fields=['movimento', 'conciliada_por', 'conciliada_em'])
        auditoria.registrar(request, 'DESCONCILIAR', f'Desfez a conciliação de "{linha.descricao}" ({motivo})',
                            area='conciliacao', obj=linha, valor=linha.valor, loja=movimento.conta.loja,
                            usuario=usuario)
    if movimento.conciliado:
        movimento.conciliado = False
        movimento.save(update_fields=['conciliado'])


@transaction.atomic
def estornar_baixa(baixa, motivo, usuario=None, request=None):
    """"Cancelar" uma conta paga/recebida: a baixa fica no histórico, estornada."""
    baixa = Baixa.objects.select_for_update().select_related('titulo').get(pk=baixa.pk)
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise RegraFinanceira('Diga o motivo do estorno.')
    if baixa.estornada:
        raise RegraFinanceira('Esta baixa já foi estornada.')
    baixa.estornada, baixa.estornada_por, baixa.estornada_em = True, usuario, timezone.now()
    baixa.motivo_estorno = motivo[:255]
    baixa.save()
    movimento = getattr(baixa, 'movimento', None)
    if movimento is not None:
        _desconciliar(movimento, usuario, request, 'baixa estornada')
        movimento.estornado = True
        movimento.save(update_fields=['estornado'])
    atualizar_status(baixa.titulo)
    auditoria.registrar(request, 'ESTORNAR', f'Estornou a baixa de {baixa.titulo.descricao} — {motivo}',
                        area='baixas', obj=baixa, valor=baixa.total, loja=baixa.titulo.loja,
                        antes={'estornada': False}, depois={'estornada': True, 'motivo': motivo}, usuario=usuario)
    return baixa


@transaction.atomic
def editar_baixa(baixa, campos, usuario=None, request=None):
    """Corrige data, conta, forma, valores ou observação de uma conta paga/recebida."""
    baixa = Baixa.objects.select_for_update().select_related('titulo').get(pk=baixa.pk)
    if baixa.estornada:
        raise RegraFinanceira('Baixa estornada não se edita.')
    antes = auditoria.foto(baixa)
    for nome, valor in campos.items():
        setattr(baixa, nome, valor)
    _validar_valores(baixa.valor, baixa.juros, baixa.multa, baixa.desconto)
    outras = baixa.titulo.baixas.filter(estornada=False).exclude(pk=baixa.pk).aggregate(s=Sum('valor'))['s'] or ZERO
    if outras + baixa.valor > baixa.titulo.valor:
        raise RegraFinanceira('Com esse valor, as baixas passam do valor do título.')
    if not baixa.conta.ativa:
        raise RegraFinanceira('Escolha uma conta bancária ativa.')
    baixa.save()
    movimento = getattr(baixa, 'movimento', None)
    if movimento is not None:
        novo = _sinal(baixa.titulo) * baixa.total
        if (movimento.valor, movimento.data, movimento.conta_id) != (novo, baixa.data, baixa.conta_id):
            _desconciliar(movimento, usuario, request, 'baixa editada')
            movimento.valor, movimento.data, movimento.conta = novo, baixa.data, baixa.conta
            movimento.save(update_fields=['valor', 'data', 'conta'])
    atualizar_status(baixa.titulo)
    a, d = auditoria.diferenca(antes, auditoria.foto(baixa))
    if d:
        auditoria.registrar(request, 'EDITAR_BAIXA', f'Editou a baixa de {baixa.titulo.descricao}', area='baixas',
                            obj=baixa, valor=baixa.total, loja=baixa.titulo.loja, antes=a, depois=d, usuario=usuario)
    return baixa


# ── Banco ───────────────────────────────────────────────────────────────────
@transaction.atomic
def lancar_avulso(conta, data, valor, descricao, plano=None, usuario=None, request=None):
    """Tarifa, rendimento, ajuste: entra direto na conta (+ entrada, − saída)."""
    if not valor:
        raise RegraFinanceira('Informe um valor diferente de zero.')
    if not (descricao or '').strip():
        raise RegraFinanceira('Descreva o lançamento.')
    mov = MovimentoBancario.objects.create(conta=conta, data=data, valor=valor, descricao=descricao.strip()[:200],
                                           origem='AJUSTE', plano=plano, criado_por=usuario)
    auditoria.registrar(request, 'CRIAR', f'Lançou avulso em {conta.nome}: {mov.descricao}', area='bancos',
                        obj=mov, valor=valor, loja=conta.loja, depois=auditoria.foto(mov), usuario=usuario)
    return mov


def _brl(valor):
    texto = f'{abs(valor):,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
    return f'-R$ {texto}' if valor < 0 else f'R$ {texto}'


@transaction.atomic
def ajustar_saldo(conta, data, saldo_correto, motivo='', usuario=None, request=None):
    """Deixa o saldo da conta em `saldo_correto` no fim do dia `data`: lança a diferença como "Ajuste manual de saldo".

    O histórico não muda (é um movimento a mais, que pode ser estornado), e os lançamentos depois da data continuam
    somando por cima. Pedido de 04/12/2026: "Permita editar o saldo das contas manualmente e sinalize".
    """
    from .models import ContaBancaria

    hoje = timezone.localdate()
    if data is None:
        raise RegraFinanceira('Informe a data do saldo.')
    if data > hoje:
        raise RegraFinanceira('O saldo não pode ser ajustado numa data futura.')
    conta = ContaBancaria.objects.select_for_update().get(pk=conta.pk)  # dois ajustes ao mesmo tempo não somam
    if data < conta.data_saldo_inicial:
        raise RegraFinanceira(f'A conta começa em {conta.data_saldo_inicial:%d/%m/%Y}: para antes disso, '
                              'edite o saldo inicial da conta.')
    atual = conta.saldo(ate=data)
    diferenca = saldo_correto - atual
    if not diferenca:
        raise RegraFinanceira(f'O saldo em {data:%d/%m/%Y} já é {_brl(atual)}: nada a ajustar.')
    motivo = ' '.join((motivo or '').split())
    texto = f'Ajuste manual de saldo: {_brl(atual)} → {_brl(saldo_correto)}' + (f' — {motivo}' if motivo else '')
    mov = MovimentoBancario.objects.create(conta=conta, data=data, valor=diferenca, descricao=texto[:200],
                                           origem='SALDO', criado_por=usuario)
    auditoria.registrar(request, 'EDITAR', f'Ajustou à mão o saldo de {conta.nome} em {data:%d/%m/%Y}'
                        + (f' — {motivo}' if motivo else ''), area='bancos', obj=mov, valor=diferenca,
                        loja=conta.loja, antes={'saldo': str(atual)}, depois={'saldo': str(saldo_correto)},
                        usuario=usuario)
    return mov


def ajustes_de_saldo(contas):
    """{conta_id: último "Ajuste manual de saldo" valendo} — o sinal de saldo mexido à mão nas telas."""
    ids = [c.pk if hasattr(c, 'pk') else c for c in contas]
    ultimos = {}
    for mov in (MovimentoBancario.objects.filter(conta_id__in=ids, origem='SALDO', estornado=False)
                .select_related('criado_por').order_by('conta_id', '-data', '-id')):
        ultimos.setdefault(mov.conta_id, mov)
    return ultimos


@transaction.atomic
def transferir(origem, destino, data, valor, descricao='', usuario=None, request=None):
    if origem.pk == destino.pk:
        raise RegraFinanceira('Escolha contas diferentes.')
    if valor <= ZERO:
        raise RegraFinanceira('O valor da transferência precisa ser maior que zero.')
    par = uuid.uuid4()
    texto = (descricao or '').strip() or f'Transferência {origem.nome} → {destino.nome}'
    saida = MovimentoBancario.objects.create(conta=origem, data=data, valor=-valor, descricao=texto[:200],
                                             origem='TRANSFERENCIA', transferencia=par, criado_por=usuario)
    MovimentoBancario.objects.create(conta=destino, data=data, valor=valor, descricao=texto[:200],
                                     origem='TRANSFERENCIA', transferencia=par, criado_por=usuario)
    auditoria.registrar(request, 'CRIAR', f'Transferiu de {origem.nome} para {destino.nome}', area='bancos',
                        obj=saida, valor=valor, loja=origem.loja, usuario=usuario)
    return par


@transaction.atomic
def estornar_movimento(movimento, motivo, usuario=None, request=None):
    """Avulso e transferência se estornam aqui; o de baixa, pela própria baixa."""
    if movimento.origem == 'BAIXA':
        raise RegraFinanceira('Este movimento é de uma baixa: estorne a baixa (Contas pagas/recebidas).')
    if len((motivo or '').strip()) < 5:
        raise RegraFinanceira('Diga o motivo do estorno.')
    alvos = [movimento]
    if movimento.transferencia:
        alvos = list(MovimentoBancario.objects.filter(transferencia=movimento.transferencia))
    for mov in alvos:
        _desconciliar(mov, usuario, request, 'movimento estornado')
        mov.estornado = True
        mov.save(update_fields=['estornado'])
    auditoria.registrar(request, 'ESTORNAR', f'Estornou o lançamento "{movimento.descricao}" — {motivo.strip()}',
                        area='bancos', obj=movimento, valor=movimento.valor, loja=movimento.conta.loja,
                        usuario=usuario)


# ── Despesas recorrentes ────────────────────────────────────────────────────
def _tipo_padronizado(tipo):
    """"agua" e "Água" são o mesmo tipo: vale a grafia que já existe (senão o filtro racha em dois)."""
    tipo = ' '.join((tipo or '').split())[:60]
    if not tipo:
        raise RegraFinanceira('Escolha o tipo da despesa (água, internet, aluguel...).')
    chave = chave_texto(tipo)
    for existente in DespesaRecorrente.objects.order_by('tipo').values_list('tipo', flat=True).distinct():
        if chave_texto(existente) == chave:
            return existente
    return tipo


def _conferir_despesa(campos, despesa=None):
    if not (campos.get('nome') or '').strip():
        raise RegraFinanceira('Dê um nome para a despesa.')
    if Decimal(campos['valor_esperado']) <= ZERO:
        raise RegraFinanceira('O valor esperado precisa ser maior que zero.')
    if not 1 <= int(campos['dia_vencimento']) <= 31:
        raise RegraFinanceira('O dia do vencimento vai de 1 a 31.')
    documento = campos.get('fornecedor_documento') or ''
    if documento and len(documento) not in (11, 14):
        raise RegraFinanceira('O CNPJ/CPF precisa ter 11 ou 14 dígitos.')
    iguais = DespesaRecorrente.objects.filter(nome__iexact=campos['nome'].strip(), loja=campos.get('loja'), ativa=True)
    if despesa is not None:
        iguais = iguais.exclude(pk=despesa.pk)
    if campos.get('ativa', True) and iguais.exists():
        raise RegraFinanceira('Já existe uma despesa ativa com esse nome nessa loja.')


@transaction.atomic
def criar_despesa(campos, usuario=None, request=None):
    _conferir_despesa(campos)
    campos = dict(campos, nome=campos['nome'].strip(), tipo=_tipo_padronizado(campos.get('tipo')),
                  inicio=campos['inicio'].replace(day=1))
    despesa = DespesaRecorrente.objects.create(criado_por=usuario, **campos)
    auditoria.registrar(request, 'CRIAR', f'Cadastrou a despesa recorrente: {despesa.nome}', area='recorrentes',
                        obj=despesa, valor=despesa.valor_esperado, depois=auditoria.foto(despesa), usuario=usuario)
    if despesa.ativa and despesa.lanca_titulo and despesa.titulo_modelo_id is None:
        lancar_recorrentes(despesas=[despesa.pk], usuario=usuario)
    return despesa


@transaction.atomic
def editar_despesa(despesa, campos, usuario=None, request=None):
    despesa = DespesaRecorrente.objects.select_for_update().get(pk=despesa.pk)
    _conferir_despesa(campos, despesa)
    campos = dict(campos, nome=campos['nome'].strip(), tipo=_tipo_padronizado(campos.get('tipo')),
                  inicio=campos['inicio'].replace(day=1))
    ligou = campos.get('lanca_titulo') and not despesa.lanca_titulo
    antes = auditoria.foto(despesa)
    for nome, valor in campos.items():
        setattr(despesa, nome, valor)
    if ligou:
        # Religada depois de um tempo parada: começa no mês de hoje (não lança os meses que passaram).
        anterior = somar_meses(timezone.localdate().replace(day=1), -1)
        if despesa.lancado_ate is None or despesa.lancado_ate < anterior:
            despesa.lancado_ate = anterior
    despesa.save()
    a, d = auditoria.diferenca(antes, auditoria.foto(despesa))
    if d:
        auditoria.registrar(request, 'EDITAR', f'Editou a despesa recorrente: {despesa.nome}', area='recorrentes',
                            obj=despesa, valor=despesa.valor_esperado, antes=a, depois=d, usuario=usuario)
    if despesa.ativa and despesa.lanca_titulo:
        lancar_recorrentes(despesas=[despesa.pk], usuario=usuario)
    return despesa


@transaction.atomic
def excluir_despesa(despesa, usuario=None, request=None):
    """Só some a que não tem nada anotado: a que tem histórico se desativa."""
    despesa = DespesaRecorrente.objects.select_for_update().get(pk=despesa.pk)
    tem_dado = (DespesaMesTitulo.objects.filter(mes__despesa=despesa).exists()
                or despesa.meses.exclude(valor__isnull=True, pago_em__isnull=True, sem_cobranca=False,
                                         observacao='').exists())
    if tem_dado:
        raise RegraFinanceira('Esta despesa já tem histórico: desative em vez de excluir.')
    auditoria.registrar(request, 'EXCLUIR', f'Excluiu a despesa recorrente: {despesa.nome}', area='recorrentes',
                        obj=despesa, valor=despesa.valor_esperado, loja=despesa.loja, antes=auditoria.foto(despesa),
                        usuario=usuario)
    despesa.delete()


def _mes_da_despesa(despesa, competencia, usuario=None):
    return DespesaMes.objects.select_for_update().get_or_create(
        despesa=despesa, competencia=competencia.replace(day=1), defaults={'atualizado_por': usuario})


def _titulos_validos(mes):
    return mes.vinculos.exclude(titulo__status='CANCELADO')


@transaction.atomic
def salvar_mes_despesa(despesa, competencia, valor=None, vencimento=None, pago_em=None, valor_pago=None,
                       sem_cobranca=False, observacao='', usuario=None, request=None):
    """O que se anota à mão num mês. Não dá baixa nem mexe em banco: é só o acompanhamento."""
    mes, _criado = _mes_da_despesa(despesa, competencia, usuario)
    antes = auditoria.foto(mes)
    observacao = (observacao or '').strip()[:255]
    if _titulos_validos(mes).exists():
        if valor is not None or pago_em is not None or valor_pago is not None or vencimento is not None or sem_cobranca:
            raise RegraFinanceira('Este mês tem título vinculado: valor e pagamento vêm dele. '
                                  'Dê a baixa em Contas a Pagar ou desvincule o título.')
    else:
        if sem_cobranca and (valor is not None or pago_em is not None or valor_pago is not None):
            raise RegraFinanceira('Mês sem cobrança não tem valor nem pagamento.')
        if valor is not None and valor <= ZERO:
            raise RegraFinanceira('O valor precisa ser maior que zero. Se não houve conta, marque "sem cobrança".')
        if valor_pago is not None and valor_pago <= ZERO:
            raise RegraFinanceira('O valor pago precisa ser maior que zero.')
        if valor_pago is not None and pago_em is None:
            raise RegraFinanceira('Informe a data do pagamento.')
        if pago_em is not None:
            if pago_em > timezone.localdate():
                raise RegraFinanceira('A data do pagamento não pode ser no futuro.')
            if valor is None and valor_pago is None:
                raise RegraFinanceira('Informe o valor da conta para marcar como paga.')
            valor_pago = valor_pago if valor_pago is not None else valor
            valor = valor if valor is not None else valor_pago
        mes.valor, mes.vencimento, mes.pago_em, mes.valor_pago = valor, vencimento, pago_em, valor_pago
        mes.sem_cobranca = sem_cobranca
    mes.observacao = observacao
    mes.atualizado_por = usuario
    mes.save()
    a, d = auditoria.diferenca(antes, auditoria.foto(mes))
    a, d = {k: v for k, v in a.items() if k != 'atualizado_por'}, {k: v for k, v in d.items() if k != 'atualizado_por'}
    if d:
        auditoria.registrar(request, 'EDITAR', f'Anotou {competencia:%m/%Y} da despesa {despesa.nome}', area='recorrentes',
                            obj=mes, valor=mes.valor, loja=despesa.loja, antes=a, depois=d, usuario=usuario)
    return mes


@transaction.atomic
def vincular_titulo(despesa, competencia, titulo, usuario=None, request=None):
    """Liga um título a um mês: dali em diante valor e situação do mês vêm dele."""
    titulo = Titulo.objects.select_for_update().get(pk=titulo.pk)
    if titulo.tipo != 'PAGAR':
        raise RegraFinanceira('Só título a pagar entra em despesa recorrente.')
    if titulo.status == 'CANCELADO':
        raise RegraFinanceira('Este título está cancelado.')
    existente = DespesaMesTitulo.objects.select_related('mes__despesa').filter(titulo=titulo).first()
    if existente is not None:
        raise RegraFinanceira(f'Este título já está em {existente.mes.despesa.nome} '
                              f'({existente.mes.competencia:%m/%Y}).')
    mes, _criado = _mes_da_despesa(despesa, competencia, usuario)
    if mes.pago_em is not None:
        raise RegraFinanceira('Este mês foi anotado como pago à mão: limpe a anotação antes de vincular.')
    vinculo = DespesaMesTitulo.objects.create(mes=mes, titulo=titulo, vinculado_por=usuario)
    if mes.sem_cobranca:
        mes.sem_cobranca = False
        mes.save(update_fields=['sem_cobranca', 'atualizado_em'])
    auditoria.registrar(request, 'EDITAR', f'Vinculou o título "{titulo.descricao}" a {competencia:%m/%Y} da despesa '
                        f'{despesa.nome}', area='recorrentes', obj=mes, valor=titulo.valor, loja=despesa.loja,
                        depois={'titulo': titulo.pk}, usuario=usuario)
    return vinculo


@transaction.atomic
def desvincular_titulo(vinculo, usuario=None, request=None):
    vinculo = DespesaMesTitulo.objects.select_related('mes__despesa__loja', 'titulo').get(pk=vinculo.pk)
    mes, titulo = vinculo.mes, vinculo.titulo
    vinculo.delete()
    auditoria.registrar(request, 'EDITAR', f'Desvinculou o título "{titulo.descricao}" de {mes.competencia:%m/%Y} da '
                        f'despesa {mes.despesa.nome}', area='recorrentes', obj=mes, valor=titulo.valor,
                        loja=mes.despesa.loja, antes={'titulo': titulo.pk}, usuario=usuario)
    return mes


@transaction.atomic
def lancar_titulo_da_despesa(despesa, competencia, valor, vencimento, usuario=None, request=None):
    """Alguém pediu: abre a conta a pagar do mês e já deixa vinculada. Nunca roda sozinho."""
    mes = DespesaMes.objects.filter(despesa=despesa, competencia=competencia.replace(day=1)).first()
    if mes is not None and mes.pago_em is not None:
        raise RegraFinanceira('Este mês foi anotado como pago à mão: não há o que lançar.')
    if mes is not None and _titulos_validos(mes).exists():
        raise RegraFinanceira('Este mês já tem título vinculado.')
    criados = criar_titulos({
        'tipo': 'PAGAR', 'descricao': f'{despesa.nome} - {competencia:%m/%Y}'[:200],
        'pessoa_nome': despesa.fornecedor[:200], 'pessoa_documento': despesa.fornecedor_documento,
        'plano': despesa.plano, 'loja': despesa.loja, 'vencimento': vencimento, 'valor': valor,
        'competencia': competencia.replace(day=1)}, usuario=usuario, request=request)
    vincular_titulo(despesa, competencia, criados[0], usuario=usuario, request=request)
    return criados[0]


# ── Conta a pagar recorrente (03/12/2026) ───────────────────────────────────
# Pedido: "Ao Lançar uma conta a pagar, adicionar a opção 'recorrente', E aí a partir disso, a despesa
# constará todos os meses no dia do vencimento". O título lançado com "Recorrente" vira uma despesa
# recorrente (a grade de /financeiro/recorrentes/) que lança sozinha a conta a pagar de cada mês, até o
# mês que vem, no dia do vencimento. Para parar: desmarcar "lança sozinha" ou desativar a despesa.
MESES_A_FRENTE = 1


def _rateio_do_modelo(titulo):
    linhas = list(titulo.rateios.select_related('loja').order_by('-valor', 'id')) if titulo else []
    soma = sum(r.valor for r in linhas)
    if len(linhas) < 2 or soma <= ZERO:
        return None
    return [(r.loja or r.loja_nome, r.valor * 100 / soma) for r in linhas]


@transaction.atomic
def tornar_recorrente(titulo, usuario=None, request=None, vencimento=None, antecipar=False):
    """O título lançado com "Recorrente": vira a despesa recorrente que lança a conta todo mês.

    ``vencimento`` é a data que a pessoa digitou: com ``antecipar`` o título pode já ter saído na sexta anterior, e
    é o dia digitado que se repete nos outros meses.
    """
    if titulo.tipo != 'PAGAR':
        raise RegraFinanceira('Só conta a pagar pode ser recorrente.')
    if titulo.parcelas > 1:
        raise RegraFinanceira('Conta recorrente é lançada uma por mês: deixe 1 parcela.')
    vencimento = vencimento or titulo.vencimento
    mes = vencimento.replace(day=1)
    despesa = criar_despesa({
        'nome': titulo.descricao[:120], 'tipo': titulo.plano.nome[:60] if titulo.plano else 'Contas a pagar',
        'fornecedor': titulo.pessoa_nome[:200], 'fornecedor_documento': titulo.pessoa_documento,
        'loja': titulo.loja, 'plano': titulo.plano, 'valor_esperado': titulo.valor,
        'dia_vencimento': vencimento.day, 'inicio': mes, 'ativa': True,
        'antecipar_fim_de_semana': antecipar,
        'observacao': f'Lançada como recorrente em Contas a pagar (título nº {titulo.numero or titulo.pk}).',
        'lanca_titulo': True, 'titulo_modelo': titulo, 'lancado_ate': mes,
    }, usuario=usuario, request=request)
    vincular_titulo(despesa, mes, titulo, usuario=usuario, request=request)
    lancar_recorrentes(despesas=[despesa.pk], usuario=usuario)
    return despesa


def _lancar_mes(despesa, mes, hoje, usuario=None):
    modelo = despesa.titulo_modelo
    base = (modelo.descricao if modelo else despesa.nome).strip()
    dados = {
        'tipo': 'PAGAR', 'descricao': f'{base} - {mes:%m/%Y}'[:200],
        'pessoa_nome': (despesa.fornecedor or (modelo.pessoa_nome if modelo else ''))[:200],
        'pessoa_documento': despesa.fornecedor_documento or (modelo.pessoa_documento if modelo else ''),
        'plano': despesa.plano, 'loja': despesa.loja, 'emissao': hoje,
        'vencimento': despesa.vencimento_em(mes), 'competencia': mes, 'valor': despesa.valor_esperado,
        'origem': 'RECORRENTE',
    }
    if modelo is not None:
        dados.update(conta_prevista=modelo.conta_prevista, forma=modelo.forma,
                     pix_favorecido=modelo.pix_favorecido, observacao=modelo.observacao)
    rateio = _rateio_do_modelo(modelo)
    if rateio:
        titulo = criar_titulos_rateados(dados, rateio, usuario=usuario)[0]
    else:
        titulo = criar_titulos(dados, usuario=usuario)[0]
    vincular_titulo(despesa, mes, titulo, usuario=usuario)
    return titulo


def lancar_recorrentes(hoje=None, despesas=None, usuario=None):
    """Lança as contas a pagar das despesas recorrentes "lança sozinha", até o mês que vem. Devolve os títulos.

    Mês que já tem título (não cancelado), foi anotado como pago ou "sem cobrança" não ganha outro.
    Roda ao abrir Contas a pagar, na tarefa diária e ao marcar uma conta como recorrente.
    """
    hoje = hoje or timezone.localdate()
    limite = somar_meses(hoje.replace(day=1), MESES_A_FRENTE)
    from django.db.models import Q
    qs = (DespesaRecorrente.objects.filter(ativa=True, lanca_titulo=True)
          .filter(Q(lancado_ate__isnull=True) | Q(lancado_ate__lt=limite)))
    if despesas is not None:
        qs = qs.filter(pk__in=list(despesas))
    criados = []
    for pk in list(qs.values_list('pk', flat=True)):
        with transaction.atomic():
            despesa = (DespesaRecorrente.objects.select_for_update(of=('self',)).select_related('titulo_modelo', 'loja', 'plano')
                       .filter(pk=pk, ativa=True, lanca_titulo=True).first())
            if despesa is None:
                continue
            if despesa.lancado_ate:
                mes = somar_meses(despesa.lancado_ate.replace(day=1), 1)
            else:
                mes = max(despesa.inicio.replace(day=1), hoje.replace(day=1))
            while mes <= limite:
                registro = DespesaMes.objects.filter(despesa=despesa, competencia=mes).first()
                ocupado = registro is not None and (registro.sem_cobranca or registro.pago_em is not None
                                                    or _titulos_validos(registro).exists())
                if not ocupado:
                    criados.append(_lancar_mes(despesa, mes, hoje, usuario))
                despesa.lancado_ate = mes
                mes = somar_meses(mes, 1)
            despesa.save(update_fields=['lancado_ate', 'atualizado_em'])
    return criados


def tarefa_recorrentes():
    """Tarefa diária (core.agendador_diario)."""
    return len(lancar_recorrentes())
