"""Extrato do banco: ler OFX/CSV e casar cada linha com um movimento.

OFX é o que todo internet banking exporta ("Money", "OFX"): cada lançamento
traz FITID, que identifica a linha e evita importar duas vezes. CSV varia de
banco para banco; aqui vale o mínimo comum — uma coluna de data, uma de
descrição e uma de valor (ou crédito e débito separados) —, reconhecidas pelo
nome no cabeçalho.

Sugestão de par: mesmo valor (centavo a centavo), data a até 3 dias e ainda
sem conciliação. Quando sobra um só candidato, ele vem marcado.
"""
import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from . import auditoria
from .models import ExtratoImportacao, ExtratoLinha, MovimentoBancario

JANELA_DIAS = 3


class ExtratoInvalido(Exception):
    pass


def _sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c)).lower().strip()


def valor_br(texto):
    """'1.234,56' / '-1234.56' / 'R$ 10,00 D' → Decimal."""
    bruto = str(texto or '').strip()
    if not bruto:
        raise InvalidOperation
    negativo = bruto.startswith('-') or bruto.endswith('-') or bruto.upper().endswith(' D') or (
        bruto.startswith('(') and bruto.endswith(')'))
    limpo = re.sub(r'[^0-9,.-]', '', bruto).strip('-')
    if ',' in limpo and '.' in limpo:
        limpo = limpo.replace('.', '').replace(',', '.') if limpo.rfind(',') > limpo.rfind('.') else limpo.replace(',', '')
    elif ',' in limpo:
        limpo = limpo.replace(',', '.')
    numero = Decimal(limpo).quantize(Decimal('0.01'))
    return -numero if negativo else numero


def data_br(texto):
    texto = str(texto or '').strip()[:10]
    for formato in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y', '%d/%m/%y', '%d.%m.%Y'):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    raise ValueError(f'data ilegível: {texto!r}')


# ── Leitura ─────────────────────────────────────────────────────────────────
def ler_ofx(conteudo):
    texto = conteudo.decode('latin-1', errors='replace') if isinstance(conteudo, bytes) else conteudo
    linhas = []
    for bloco in re.findall(r'<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|</BANKTRANLIST>)', texto, re.S | re.I):
        def campo(nome):
            achado = re.search(rf'<{nome}>([^<\r\n]*)', bloco, re.I)
            return achado.group(1).strip() if achado else ''
        bruto_data = campo('DTPOSTED')
        if not bruto_data or not campo('TRNAMT'):
            continue
        data = date(int(bruto_data[:4]), int(bruto_data[4:6]), int(bruto_data[6:8]))
        valor = Decimal(campo('TRNAMT').replace(',', '.')).quantize(Decimal('0.01'))
        descricao = ' '.join(x for x in (campo('MEMO'), campo('NAME')) if x) or campo('TRNTYPE')
        fitid = campo('FITID')
        linhas.append({'data': data, 'valor': valor, 'descricao': descricao[:255],
                       'documento': (campo('CHECKNUM') or campo('REFNUM') or fitid)[:80], 'fitid': fitid})
    if not linhas:
        raise ExtratoInvalido('Não achei lançamentos neste OFX (bloco <STMTTRN>).')
    return linhas


COLUNAS = {
    'data': ('data', 'data lancamento', 'data do lancamento', 'dt lancamento', 'date', 'data mov', 'data movimento'),
    'descricao': ('descricao', 'historico', 'lancamento', 'descricao do lancamento', 'memo', 'detalhes', 'description'),
    'valor': ('valor', 'valor (r$)', 'valor r$', 'amount', 'montante'),
    'credito': ('credito', 'entrada', 'creditos', 'credito (r$)'),
    'debito': ('debito', 'saida', 'debitos', 'debito (r$)'),
    'documento': ('documento', 'doc', 'n documento', 'numero documento', 'nr documento', 'id'),
}


def _achar(cabecalho, nomes):
    for i, nome in enumerate(cabecalho):
        if _sem_acento(nome) in nomes:
            return i
    return None


def ler_csv(conteudo):
    texto = conteudo.decode('utf-8-sig', errors='replace') if isinstance(conteudo, bytes) else conteudo
    if texto.count('�') > 3 and isinstance(conteudo, bytes):
        texto = conteudo.decode('latin-1')
    amostra = texto[:4000]
    separador = ';' if amostra.count(';') >= amostra.count(',') else ','
    registros = list(csv.reader(io.StringIO(texto), delimiter=separador))
    for inicio, cab in enumerate(registros[:15]):
        indices = {chave: _achar(cab, nomes) for chave, nomes in COLUNAS.items()}
        if indices['data'] is not None and (indices['valor'] is not None or indices['credito'] is not None):
            break
    else:
        raise ExtratoInvalido('O CSV precisa de cabeçalho com "Data", "Descrição"/"Histórico" e "Valor" '
                              '(ou "Crédito" e "Débito").')
    linhas = []
    for registro in registros[inicio + 1:]:
        if not registro or not any(c.strip() for c in registro):
            continue
        def pega(chave):
            i = indices[chave]
            return registro[i] if i is not None and i < len(registro) else ''
        try:
            data = data_br(pega('data'))
        except ValueError:
            continue  # linha de saldo, rodapé…
        try:
            if indices['valor'] is not None and pega('valor').strip():
                valor = valor_br(pega('valor'))
            else:
                credito = valor_br(pega('credito')) if pega('credito').strip() else Decimal('0')
                debito = valor_br(pega('debito')) if pega('debito').strip() else Decimal('0')
                valor = abs(credito) - abs(debito)
        except InvalidOperation:
            continue
        descricao = pega('descricao').strip()
        if not valor or _sem_acento(descricao).startswith('saldo'):
            continue
        linhas.append({'data': data, 'valor': valor, 'descricao': descricao[:255],
                       'documento': pega('documento').strip()[:80], 'fitid': ''})
    if not linhas:
        raise ExtratoInvalido('Não achei lançamentos no CSV.')
    return linhas


def ler_arquivo(nome, conteudo):
    eh_ofx = nome.lower().endswith(('.ofx', '.qfx')) or b'<OFX>' in conteudo[:5000].upper()
    return ('OFX', ler_ofx(conteudo)) if eh_ofx else ('CSV', ler_csv(conteudo))


def _identificador(linha, repeticao):
    if linha['fitid']:
        return f"F:{linha['fitid']}"[:120]
    base = f"{linha['data']}|{linha['valor']}|{_sem_acento(linha['descricao'])}|{linha['documento']}|{repeticao}"
    return 'H:' + hashlib.sha1(base.encode()).hexdigest()


@transaction.atomic
def importar(conta, nome, conteudo, usuario=None, request=None):
    formato, linhas = ler_arquivo(nome, conteudo)
    imp = ExtratoImportacao.objects.create(
        conta=conta, arquivo_nome=nome[:255], formato=formato, importado_por=usuario,
        inicio=min(l['data'] for l in linhas), fim=max(l['data'] for l in linhas))
    vistos, novas, repetidas = {}, 0, 0
    for linha in linhas:
        chave = (linha['data'], linha['valor'], linha['descricao'], linha['documento'])
        vistos[chave] = vistos.get(chave, 0) + 1
        ident = _identificador(linha, vistos[chave])
        _obj, criada = ExtratoLinha.objects.get_or_create(
            conta=conta, identificador=ident,
            defaults={'importacao': imp, 'data': linha['data'], 'valor': linha['valor'],
                      'descricao': linha['descricao'], 'documento': linha['documento']})
        if criada:
            novas += 1
        else:
            repetidas += 1
    imp.linhas_novas, imp.linhas_repetidas = novas, repetidas
    imp.save(update_fields=['linhas_novas', 'linhas_repetidas'])
    auditoria.registrar(request, 'IMPORTAR', f'Importou extrato {formato} de {conta.nome}: {novas} linha(s) nova(s)',
                        area='conciliacao', obj=imp, loja=conta.loja, usuario=usuario,
                        depois={'arquivo': nome, 'novas': novas, 'repetidas': repetidas})
    conciliados = conciliar_automatico(conta, usuario=usuario, request=request)
    return imp, conciliados


# ── Conciliação ─────────────────────────────────────────────────────────────
# O "Ajuste manual de saldo" (origem SALDO) é o saldo/transferência/depósito acertado à mão — quase sempre
# no card "Acompanhamento de contas" do /contas-a-pagar/. Não passou pelo banco, então não tem par no
# extrato: fica fora da conciliação (08/12/2026). Pedido: "Tudo que for alterado, seja de transferência
# de saldo, deposito, que tenha a ver com conta bancaria deve ser desconsiderado na /financeiro/conciliacao/".
FORA_DA_CONCILIACAO = ('SALDO',)


def movimentos_para_conciliar(conta):
    """Os movimentos do portal que esperam par no extrato: sem estorno, sem conciliar e sem os ajustes de saldo."""
    return MovimentoBancario.objects.filter(conta=conta, estornado=False, conciliado=False)         .exclude(origem__in=FORA_DA_CONCILIACAO)


def candidatos(linha, livres=None):
    qs = livres if livres is not None else movimentos_para_conciliar(linha.conta)
    return [m for m in qs if m.valor == linha.valor and abs((m.data - linha.data).days) <= JANELA_DIAS]


@transaction.atomic
def conciliar(linha, movimento, usuario=None, request=None, automatico=False):
    linha = ExtratoLinha.objects.select_for_update().get(pk=linha.pk)
    movimento = MovimentoBancario.objects.select_for_update().get(pk=movimento.pk)
    if linha.movimento_id:
        raise ValueError('Esta linha do extrato já está conciliada.')
    if movimento.conciliado or movimento.estornado:
        raise ValueError('Este movimento já está conciliado (ou foi estornado).')
    if movimento.conta_id != linha.conta_id:
        raise ValueError('O movimento é de outra conta.')
    if movimento.origem in FORA_DA_CONCILIACAO:
        raise ValueError('Ajuste manual de saldo não entra na conciliação: ele não passou pelo banco.')
    linha.movimento, linha.conciliada_por, linha.conciliada_em, linha.ignorada = movimento, usuario, timezone.now(), False
    linha.save(update_fields=['movimento', 'conciliada_por', 'conciliada_em', 'ignorada'])
    movimento.conciliado = True
    movimento.save(update_fields=['conciliado'])
    auditoria.registrar(request, 'CONCILIAR',
                        f'{"Conciliou sozinho" if automatico else "Conciliou"} "{linha.descricao}" com "{movimento.descricao}"',
                        area='conciliacao', obj=linha, valor=linha.valor, loja=linha.conta.loja, usuario=usuario)


def desconciliar(linha, usuario=None, request=None):
    from .servicos import _desconciliar
    if linha.movimento_id:
        with transaction.atomic():
            _desconciliar(linha.movimento, usuario, request, 'desfeita na tela')


def conciliar_automatico(conta, usuario=None, request=None):
    """Casa as linhas que têm exatamente um candidato (e o candidato, uma linha só)."""
    livres = list(movimentos_para_conciliar(conta))
    linhas = list(ExtratoLinha.objects.filter(conta=conta, movimento__isnull=True, ignorada=False))
    usados, feitos = set(), 0
    for linha in linhas:
        opcoes = [m for m in candidatos(linha, livres) if m.pk not in usados]
        if len(opcoes) != 1:
            continue
        mov = opcoes[0]
        disputada = [l for l in linhas if l is not linha and not l.movimento_id and l.valor == mov.valor
                     and abs((l.data - mov.data).days) <= JANELA_DIAS]
        if disputada:
            continue
        conciliar(linha, mov, usuario=usuario, request=request, automatico=True)
        usados.add(mov.pk)
        feitos += 1
    return feitos


def criar_movimento_da_linha(linha, plano=None, descricao='', usuario=None, request=None):
    """Tarifa, rendimento… que só apareceu no extrato: vira lançamento já conciliado."""
    from .servicos import lancar_avulso
    with transaction.atomic():
        mov = lancar_avulso(linha.conta, linha.data, linha.valor, descricao or linha.descricao or 'Lançamento do extrato',
                            plano=plano, usuario=usuario, request=request)
        conciliar(linha, mov, usuario=usuario, request=request)
    return mov


def periodo_padrao():
    hoje = timezone.localdate()
    return hoje - timedelta(days=45), hoje


# ── Comparação com contas a pagar e a receber ───────────────────────────────
# Linha negativa do banco é saída: compara com A PAGAR. Positiva é entrada: com A RECEBER.
MARCA_BAIXA = 'Conciliação do extrato'     # a baixa nascida aqui é estornada ao desfazer a conciliação
PARES_POR_LINHA = 12
PALAVRAS_DO_BANCO = {
    'pix', 'emitido', 'recebido', 'outra', 'mesma', 'pagamento', 'recebimento', 'cred', 'debito', 'credito', 'transf',
    'contas', 'conta', 'tit', 'titulo', 'boleto', 'pago', 'ted', 'doc', 'str', 'fav', 'favorecido', 'tarifa',
    'ltda', 'brasil', 'loja', 'para', 'referente', 'servicos', 'comercio', 'cobranca', 'liquidacao', 'intercredis',
}
CNPJ_NO_TEXTO = re.compile(r'\b(\d{2})\.?(\d{3})\.?(\d{3})\b')
CPF_MASCARADO = re.compile(r'\*{3}\.?(\d{3})\.?(\d{3})-?\*{2}')


def _palavras(texto):
    limpo = re.sub(r'[^a-z0-9 ]', ' ', _sem_acento(texto or '').lower())
    return {p for p in limpo.split() if len(p) >= 4 and not p.isdigit() and p not in PALAVRAS_DO_BANCO}


def _documentos_no_texto(texto):
    """Raízes de CNPJ (8 dígitos) e o miolo de CPF mascarado (6) que o banco escreve na descrição."""
    return ({''.join(m) for m in CNPJ_NO_TEXTO.findall(texto or '')}, {''.join(m) for m in CPF_MASCARADO.findall(texto or '')})


def comparar(linhas, titulos):
    """{linha.id: {'situacao', 'pares'}}: os títulos do lado certo, do que mais bate ao que menos bate.

    situacao: 'bate' (valor e descrição/documento), 'valor' (só valor), 'descricao' (só descrição/documento)
    ou '' (nada parecido). Cada par diz o que bateu, para a tela mostrar sem adivinhar.
    """
    preparados = []
    for t in titulos:
        doc = t.pessoa_documento or ''
        preparados.append((t, t.saldo, _palavras(f'{t.pessoa_nome} {t.descricao}'),
                           doc[:8] if len(doc) == 14 else '', doc[3:9] if len(doc) == 11 else ''))
    saida = {}
    for linha in linhas:
        tipo = 'PAGAR' if linha.valor < 0 else 'RECEBER'
        alvo = abs(linha.valor)
        palavras = _palavras(linha.descricao)
        cnpjs, cpfs = _documentos_no_texto(linha.descricao)
        pares = []
        for t, saldo, nomes, raiz, miolo in preparados:
            if t.tipo != tipo or saldo <= 0:
                continue
            valor = saldo == alvo
            documento = bool((raiz and raiz in cnpjs) or (miolo and miolo in cpfs))
            comuns = palavras & nomes
            if not (valor or documento or comuns):
                continue
            dias = abs((t.vencimento - linha.data).days)
            chave = (valor and (documento or bool(comuns)), valor, documento, len(comuns), -dias)
            pares.append((chave, {'id': t.id, 'valor': valor, 'documento': documento, 'descricao': bool(comuns),
                                  'dias': dias}))
        pares.sort(key=lambda p: p[0], reverse=True)
        melhor = pares[0][1] if pares else None
        situacao = ''
        if melhor:
            parecida = melhor['documento'] or melhor['descricao']
            situacao = 'bate' if melhor['valor'] and parecida else ('valor' if melhor['valor'] else 'descricao')
        saida[linha.id] = {'situacao': situacao, 'pares': [p[1] for p in pares[:PARES_POR_LINHA]]}
    return saida


def _forma_da_linha(linha, titulo):
    texto = _sem_acento(linha.descricao or '').upper()
    if 'PIX' in texto:
        return 'PIX'
    if 'TED' in texto or 'TRANSF' in texto:
        return 'TED'
    if 'BOLETO' in texto or 'LIQUIDACAO' in texto:
        return 'BOLETO'
    return titulo.forma or 'OUTRO'


def conciliar_com_titulo(linha, titulo, usuario=None, request=None):
    """Dá a baixa do título com o valor do banco e liga a linha ao movimento gerado.

    O movimento sai sempre igual à linha: menor que o saldo é baixa parcial; maior, a
    diferença entra como juros.
    """
    from .servicos import baixar
    if linha.movimento_id:
        raise ValueError('Esta linha do extrato já está conciliada.')
    esperado = 'PAGAR' if linha.valor < 0 else 'RECEBER'
    if titulo.tipo != esperado:
        raise ValueError('Valor negativo concilia com conta a pagar; positivo, com conta a receber.')
    alvo = abs(linha.valor)
    with transaction.atomic():
        principal = min(alvo, titulo.saldo)
        baixa = baixar(titulo, linha.data, principal, linha.conta, _forma_da_linha(linha, titulo),
                       juros=alvo - principal, observacao=MARCA_BAIXA, usuario=usuario, request=request)
        conciliar(linha, baixa.movimento, usuario=usuario, request=request)
    return baixa


def desfazer_conciliacao(linha, usuario=None, request=None):
    """A baixa criada pela conciliação é estornada junto; movimento lançado fora daqui só se solta."""
    from .servicos import estornar_baixa
    movimento = linha.movimento
    if movimento is None:
        return False
    baixa = movimento.baixa
    if baixa is not None and baixa.observacao == MARCA_BAIXA and not baixa.estornada:
        estornar_baixa(baixa, 'Conciliação do extrato desfeita', usuario=usuario, request=request)
        return True
    desconciliar(linha, usuario=usuario, request=request)
    return False


def excluir_importacao(importacao, usuario=None, request=None):
    """Apaga o extrato importado (a importação e as linhas), se nada dele foi conciliado."""
    linhas = importacao.linhas.all()
    if linhas.filter(movimento__isnull=False).exists():
        raise ValueError('Este extrato tem linha conciliada: desfaça a conciliação antes de excluir.')
    with transaction.atomic():
        n = linhas.count()
        auditoria.registrar(request, 'EXCLUIR', f'Excluiu o extrato {importacao.arquivo_nome} ({n} linha(s)) de {importacao.conta.nome}'[:300],
                            area='conciliacao', loja=importacao.conta.loja, usuario=usuario)
        linhas.delete()
        importacao.delete()
    return n
