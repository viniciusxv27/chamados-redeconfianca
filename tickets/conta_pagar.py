"""Chamado de "Contas a Pagar" vira título a pagar no Financeiro (/financeiro/pagar/).

Pedido: "Nesse ticket como exemplo, da categoria 'Contas a Pagar', deve ter um
botão 'Importar Conta a Pagar', para o sistema /financeiro/pagar/, com os dados
que tem lá, e caso precise de mais informações peça em um Pop Up mas tente
pegar a maioria do chamado. (Somente chamados dessa categoria)".

O chamado dessa categoria nasce do modelo da categoria (DESCRIÇÃO DETALHADA DO
PAGAMENTO, VENCIMENTO, FORMA, CHAVE PIX, VALOR, DANFE, QUEM VAI RECEBER,
CNPJ / CPF, EMPRESA, FILIAL, RATEIO). `extrair` lê esses rótulos do texto e
devolve o que der para preencher; o que faltar a pessoa completa no pop-up.

O vínculo chamado → título fica no próprio título, sem coluna nova:
``numero_documento = "CHAMADO <id>"`` (e o nº também vai na observação). É por
ele que o botão vira "Já importado". Título cancelado não conta: dá para
importar de novo.
"""
import html
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import Ticket
from .permissions import pode_ver_chamado

CATEGORIA = 'contas a pagar'
# 10/12/2026: "Inserir despesa através deste chamado" também nas Compras no Cartão de Crédito (categoria 99).
CATEGORIA_CARTAO = 'compras no cartao de credito'
CATEGORIAS = {CATEGORIA, CATEGORIA_CARTAO}


# ── Quem e qual chamado ─────────────────────────────────────────────────────
def _chave(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto).strip().lower()


def e_conta_pagar(ticket):
    """Só as categorias "Contas a Pagar" e "Compras no Cartão de Crédito" (do Financeiro) têm o botão."""
    return bool(ticket.category_id) and _chave(ticket.category.name) in CATEGORIAS


def e_cartao(ticket):
    return bool(ticket.category_id) and _chave(ticket.category.name) == CATEGORIA_CARTAO


def pode_importar(user):
    from financeiro.permissoes import pode
    return bool(user and user.is_authenticated and pode(user, 'pagar.editar'))


def marca(ticket):
    return f'CHAMADO {ticket.pk}'


def titulo_importado(ticket):
    """O título (1ª parcela) que já saiu deste chamado, se houver e não estiver cancelado."""
    from financeiro.models import Titulo
    return (Titulo.objects.filter(tipo='PAGAR', numero_documento=marca(ticket))
            .exclude(status='CANCELADO').order_by('parcela', 'pk').first())


# ── Leitura do texto do chamado ─────────────────────────────────────────────
def texto_puro(conteudo):
    """O HTML do editor do chamado em texto, uma linha por linha."""
    s = str(conteudo or '').replace('\r\n', '\n').replace('\r', '\n')
    s = re.sub(r'(?i)<br\s*/?>|</div>|</p>|<div[^>]*>|<p[^>]*>|</li>|<li[^>]*>', '\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s).replace('\xa0', ' ')
    return '\n'.join(linha.rstrip() for linha in s.split('\n'))


# (campo, rótulo no modelo da categoria, vale mais de uma linha)
_ROTULOS = [
    ('descricao', r'DESCRI[ÇC][ÃA]O(?:\s+DETALHADA)?(?:\s+D[OA]\s+(?:PAGAMENTO|COMPRA))?', True),
    ('vencimento', r'(?:DATA\s+DE\s+)?VENCIMENTO(?:\s+DO\s+PAGAMENTO)?|DATA\s+DE\s+PAGAMENTO', False),
    # Compras no cartão (10/12/2026): modelo da categoria 99 e o texto do Robô de Cartões.
    ('data_compra', r'DATA(?:\s+DA\s+COMPRA)?', False),
    ('forma', r'FORMA\s+DE\s+PAGAMENTO', False),
    ('pix', r'CHAVE\s+PIX', False),
    ('valor', r'VALOR(?:\s+TOTAL|\s+DA\s+COMPRA)?', False),
    ('nf', r'DANFE\s+OU\s+NF[\s-]*SERVI[ÇC]O|NOTA\s+FISCAL', False),
    ('recebedor', r'QUEM\s+VAI\s+RECEBER(?:\s+O\s+PAGAMENTO)?|FORNECEDOR(?:\s*\([^)\n]*\))?|ESTABELECIMENTO', True),
    ('documento', r'CNPJ(?:\s*/\s*CPF)?(?:\s+DO\s+ESTABELECIMENTO)?', False),
    ('empresa', r'EMPRESA', False),
    ('filial', r'(?:LOJA\s*/\s*)?FILIAL|LOJA\s*\(\s*S\s*\)|LOJAS?', False),
    ('rateio', r'RATEIO(?:\s*/\s*CNPJ\s+LOJA)?', False),
    ('parcelas', r'QTD\.?\s+(?:DE\s+)?PARCELAS|PARCELAS', False),
    ('cartao_final', r'CART[ÃA]O\s+4\s+ULT\.?\s+D[IÍ]GITOS', False),
    ('cartao', r'CART[ÃA]O(?:\s+BANCO)?', False),
    ('responsavel', r'RESPONS[ÁA]VEL', False),
    ('categoria', r'CATEGORIA', False),
    ('codigo_barras', r'(?:LINHA\s+DIGIT[ÁA]VEL|C[ÓO]DIGO\s+DE\s+BARRAS)', False),
]
_MULTILINHA = {c for c, _r, m in _ROTULOS if m}
_ACHA_ROTULO = re.compile(
    r'(?im)^[ \t•·*\-]*(?:' + '|'.join(f'(?P<{c}>{r})' for c, r, _m in _ROTULOS) + r')\s*:')

_VAZIOS = {'', '-', '--', '—', 'n/a', 'na', 'nao', 'nao se aplica', 'x', '.', 'nenhum', 'nenhuma'}


def ler_campos(texto):
    """{campo: valor} dos rótulos do modelo + 'extra' (o texto solto depois de um campo de uma linha)."""
    achados = list(_ACHA_ROTULO.finditer(texto))
    campos, extras = {}, []
    for i, m in enumerate(achados):
        campo = m.lastgroup
        fim = achados[i + 1].start() if i + 1 < len(achados) else len(texto)
        bruto = texto[m.end():fim]
        if campo in _MULTILINHA:
            valor = ' '.join(l.strip() for l in bruto.split('\n') if l.strip())
        else:
            linhas = bruto.split('\n')
            valor = linhas[0].strip()
            sobra = '\n'.join(l.strip() for l in linhas[1:] if l.strip())
            if sobra:
                extras.append(sobra)
        if campo not in campos or not campos[campo]:
            campos[campo] = valor
    campos['extra'] = '\n'.join(extras)
    campos['_tem_modelo'] = bool(achados)
    return campos


def _vazio(valor):
    return _chave(valor).strip(' .:-') in _VAZIOS


def valor_em_reais(texto):
    """'R$ 9.548,24' → Decimal('9548.24'); '35,58'; 'R$100,00'; '1500'. None se não houver número."""
    m = re.search(r'\d[\d.,]*', str(texto or ''))
    if not m:
        return None
    bruto = m.group(0).rstrip('.,')
    if ',' in bruto:
        bruto = bruto.replace('.', '').replace(',', '.')
    elif bruto.count('.') == 1 and len(bruto.split('.')[1]) <= 2:
        pass                                                   # 100.50 = cem e cinquenta
    else:
        bruto = bruto.replace('.', '')                         # 1.500 = mil e quinhentos
    try:
        valor = Decimal(bruto).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return None
    return valor if valor > 0 else None


def data_do_texto(texto, referencia):
    """dd/mm/aaaa, dd/mm/aa, dd-mm-aaaa, dd.mm.aaaa ou só dd/mm (ano da abertura do chamado)."""
    m = re.search(r'(\d{1,2})\s*[/.\-]\s*(\d{1,2})(?:\s*[/.\-]\s*(\d{2,4}))?', str(texto or ''))
    if not m:
        return None
    dia, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
    if ano:
        ano = int(ano) + (2000 if len(ano) == 2 else 0)
    else:
        ano = referencia.year
    try:
        quando = date(ano, mes, dia)
    except ValueError:
        return None
    if not m.group(3) and quando < referencia - timedelta(days=180):
        try:
            quando = date(ano + 1, mes, dia)               # pedido de dezembro vencendo em janeiro
        except ValueError:
            return None
    return quando


_FORMAS = [
    (r'\bPIX\b', 'PIX'), (r'BOLETO', 'BOLETO'), (r'\bTED\b|\bDOC\b|TRANSFER', 'TED'),
    (r'D[ÉE]BITO\s+AUTOM', 'DEBITO'), (r'DEP[ÓO]SITO', 'DEPOSITO'), (r'DINHEIRO|ESP[ÉE]CIE', 'DINHEIRO'),
    (r'CART[ÃA]O|CR[ÉE]DITO', 'CARTAO'), (r'CHEQUE', 'CHEQUE'),
]


def forma_do_texto(texto):
    t = str(texto or '').upper()
    for padrao, forma in _FORMAS:
        if re.search(padrao, t):
            return forma
    return 'OUTRO' if not _vazio(texto) else ''


def marcados(texto):
    """As opções marcadas com X em "( X ) OPÇÃO   (   ) OUTRA"."""
    return [re.sub(r'\s+', ' ', o).strip() for o in
            re.findall(r'\(\s*[xX✓✔]\s*\)\s*([^()\n]+?)(?=\s*\(|$)', str(texto or ''))]


def linha_digitavel(texto):
    """A linha digitável (47 ou 48 dígitos) ou o código de barras (44) que estiver no texto."""
    for bruto in re.findall(r'\d[\d. \-]{42,70}\d', str(texto or '')):
        d = re.sub(r'\D', '', bruto)
        if len(d) in (44, 47, 48):
            return d
    return ''


def _documento(texto):
    d = re.sub(r'\D', '', str(texto or ''))
    return d if len(d) in (11, 14) else ''


def _chave_pix(texto):
    valor = str(texto or '').strip()
    if _vazio(valor) or re.search(r'(?i)planilha|anexo|em foto|boleto', valor):
        return ''
    return valor


def loja_do_texto(texto, lojas):
    """A loja cujo nome (sem 'Loja ', sem acento) aparece no texto da filial."""
    alvo = _chave(texto)
    if not alvo or _vazio(texto):
        return None
    melhores = []
    for loja in lojas:
        nome = _chave(re.sub(r'(?i)^\s*loja\s+', '', loja.name))
        if nome and (nome == alvo or re.search(rf'\b{re.escape(nome)}\b', alvo) or
                     re.search(rf'\b{re.escape(alvo)}\b', nome)):
            melhores.append((len(nome), loja))
    melhores.sort(key=lambda x: -x[0])
    return melhores[0][1] if melhores else None


def extrair(ticket, lojas=()):
    """O que dá para preencher no título a partir do chamado.

    Devolve {'campos': {...nomes do formulário do Financeiro...}, 'faltando': [rótulos],
    'achados': {campo: True}} — 'achados' marca o que veio do chamado.
    """
    texto = texto_puro(ticket.description)
    texto = re.sub(r'(?im)^\s*-\s*Aberto por .*$', '', texto)   # rodapé do Robô de Cartões
    lido = ler_campos(texto)
    aberto_em = ticket.created_at.date() if ticket.created_at else date.today()
    cartao = e_cartao(ticket)
    data_compra = data_do_texto(lido.get('data_compra'), aberto_em) if lido.get('data_compra') else None
    m = re.search(r'\d+', lido.get('parcelas') or '')
    parcelas = min(max(int(m.group(0)), 1), 120) if m else 1

    valor = valor_em_reais(lido.get('valor')) if not _vazio(lido.get('valor')) else None
    vencimento = data_do_texto(lido.get('vencimento'), aberto_em) if lido.get('vencimento') else None
    vencimento = vencimento or data_compra       # compra no cartão: o 1º vencimento nasce na data da compra
    documento = _documento(lido.get('documento'))
    recebedor = '' if _vazio(lido.get('recebedor')) else lido.get('recebedor', '')
    pix = _chave_pix(lido.get('pix'))
    barras = re.sub(r'\D', '', lido.get('codigo_barras') or '') or linha_digitavel(texto)
    if len(barras) not in (44, 47, 48):
        barras = ''
    forma = forma_do_texto(lido.get('forma'))
    if cartao and forma in ('', 'OUTRO'):
        forma = 'CARTAO'
    if not forma:
        forma = 'BOLETO' if barras else ('PIX' if pix else '')

    if not lido['_tem_modelo']:
        # Chamado fora do modelo: o primeiro valor em R$ e o primeiro CPF/CNPJ do texto.
        m = re.search(r'R\$\s*(\d[\d.,]*)', texto)
        valor = valor_em_reais(m.group(1)) if m else None
        m = re.search(r'\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}|\d{3}\.?\d{3}\.?\d{3}-?\d{2}', texto)
        documento = _documento(m.group(0)) if m else ''

    loja = loja_do_texto(lido.get('filial'), lojas)
    if loja is None and ticket.created_by_id:
        setor_id = getattr(ticket.created_by, 'sector_id', None)
        loja = next((l for l in lojas if l.pk == setor_id), None)

    # Observação: o que não tem campo próprio no título, para ninguém precisar abrir o chamado.
    obs = [f'Importado do chamado #{ticket.pk} ({ticket.category.name})'
           + (f', aberto por {ticket.created_by.get_full_name() or ticket.created_by.username}'
              if ticket.created_by_id else '')
           + f' em {aberto_em:%d/%m/%Y}.']
    detalhe = lido.get('descricao') if lido['_tem_modelo'] else re.sub(r'\n{3,}', '\n\n', texto).strip()
    if detalhe and not _vazio(detalhe):
        obs.append(f'Descrição: {detalhe}')
    empresas = marcados(lido.get('empresa'))
    if empresas:
        obs.append('Empresa: ' + ', '.join(empresas))
    nf = marcados(lido.get('nf'))
    if nf:
        obs.append('DANFE ou NF-serviço: ' + ', '.join(nf))
    if lido.get('forma') and not _vazio(lido['forma']) and forma == 'OUTRO':
        obs.append(f'Forma de pagamento no chamado: {lido["forma"]}')
    if lido.get('pix') and not pix and not _vazio(lido['pix']):
        obs.append(f'Chave PIX no chamado: {lido["pix"]}')
    if pix and len(pix) > 120:                                 # PIX copia e cola: não cabe no campo
        obs.append(f'PIX copia e cola: {pix}')
        pix = ''
    for campo, rotulo in (('filial', 'Filial'), ('rateio', 'Rateio'), ('cartao', 'Cartão'),
                          ('cartao_final', 'Cartão (4 últimos dígitos)'), ('responsavel', 'Responsável pelo cartão'),
                          ('categoria', 'Categoria do gasto')):
        if lido.get(campo) and not _vazio(lido[campo]):
            obs.append(f'{rotulo}: {lido[campo]}')
    if lido.get('documento') and not documento and not _vazio(lido['documento']):
        obs.append(f'CNPJ/CPF no chamado: {lido["documento"]}')
    if lido.get('extra'):
        obs.append(lido['extra'])

    titulo = re.sub(r'\s+', ' ', ticket.title or '').strip() or 'Conta a pagar'
    sufixo = f' (chamado #{ticket.pk})'
    campos = {
        'descricao': titulo[:200 - len(sufixo)] + sufixo,
        'pessoa_nome': recebedor[:200],
        'pessoa_documento': documento,
        'numero_documento': marca(ticket),
        'emissao': (data_compra or aberto_em).isoformat(),
        'vencimento': vencimento.isoformat() if vencimento else '',
        'competencia': '',
        'valor': f'{valor:.2f}'.replace('.', ',') if valor else '',
        'forma': forma,
        'codigo_barras': barras,
        'pix_favorecido': pix[:120],
        'loja': str(loja.pk) if loja else '',
        'observacao': '\n'.join(obs),
        'parcelas': str(parcelas),
    }
    achados = {c: bool(v) for c, v in campos.items()}
    faltando = [rotulo for c, rotulo in (('descricao', 'Descrição'), ('vencimento', 'Vencimento'),
                                          ('valor', 'Valor')) if not campos[c]]
    return {'campos': campos, 'achados': achados, 'faltando': faltando}


def anexos_aproveitaveis(ticket):
    """Anexos do chamado que o título aceita (PDF, imagem ou XML até 15 MB)."""
    from financeiro.views import EXTENSOES, TAMANHO_MAXIMO
    return [a for a in ticket.attachments.all()
            if (a.original_filename or a.file.name or '').lower().endswith(EXTENSOES)
            and (a.file_size or 0) <= TAMANHO_MAXIMO]


def contexto_do_chamado(ticket, user):
    """O que a tela do chamado precisa para o botão e o pop-up (None = sem botão)."""
    if not e_conta_pagar(ticket) or not pode_importar(user):
        return None
    ja = titulo_importado(ticket)
    if ja is not None:
        return {'ja': ja, 'url_titulo': reverse('financeiro:titulo', args=[ja.pk])}
    from financeiro.models import ContaBancaria, PlanoConta, Titulo
    from financeiro.permissoes import lojas_permitidas
    from financeiro.views import lojas_do, setores_do_filtro
    lojas = list(lojas_do(user))
    lido = extrair(ticket, lojas)
    anexos = anexos_aproveitaveis(ticket)
    return {
        'ja': None,
        'campos': lido['campos'],
        'achados': lido['achados'],
        'faltando': lido['faltando'],
        'lojas': lojas,
        'setores': setores_do_filtro(user),       # centro de custos: lojas e, para quem vê todas, os setores
        'loja_obrigatoria': lojas_permitidas(user) is not None,
        'planos': PlanoConta.objects.filter(ativa=True, analitica=True, tipo='DESPESA').order_by('codigo'),
        'contas': ContaBancaria.objects.filter(ativa=True).order_by('nome'),
        'formas': Titulo.FORMAS,
        'anexos': anexos,
        'anexo_padrao': anexos[0].pk if len(anexos) == 1 else '',
        'url': reverse('ticket_importar_conta_pagar', args=[ticket.pk]),
    }


# ── A importação ────────────────────────────────────────────────────────────
def _numero_do_titulo(titulo):
    """'Nº 123' (o número que o Financeiro mostra; vem do servicos.numerar, gravado depois da criação) — 08/12/2026."""
    from financeiro.models import Titulo
    numero = Titulo.objects.filter(pk=titulo.pk).values_list('numero', flat=True).first()
    return f'Nº {numero}' if numero else f'título #{titulo.pk}'


def _resposta(request, ok, mensagem, ticket, titulo=None, status=200):
    quer_json = (request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                 or 'application/json' in request.headers.get('Accept', ''))
    url = reverse('financeiro:titulo', args=[titulo.pk]) if titulo is not None else ''
    if quer_json:
        return JsonResponse({'ok': ok, 'mensagem': mensagem, 'url': url,
                             'titulo': titulo.pk if titulo is not None else None,
                             'numero': _numero_do_titulo(titulo) if titulo is not None else ''}, status=status)
    (messages.success if ok else messages.error)(request, mensagem)
    return redirect('ticket_detail', ticket_id=ticket.pk)


def _anexo_do_chamado(ticket, anexo_id):
    from financeiro.views import Invalido
    anexo = next((a for a in anexos_aproveitaveis(ticket) if str(a.pk) == str(anexo_id)), None)
    if anexo is None:
        raise Invalido('O anexo escolhido não é deste chamado (ou não é PDF, imagem ou XML até 15 MB).')
    try:
        with anexo.file.open('rb') as arq:
            conteudo = arq.read()
    except Exception:
        raise Invalido(f'Não consegui ler o anexo "{anexo.original_filename}" do chamado. '
                       'Baixe e suba o arquivo no campo de anexo.')
    nome = anexo.original_filename or anexo.file.name.rsplit('/', 1)[-1]
    return ContentFile(conteudo, name=nome)


@login_required
@require_POST
def importar_conta_pagar_view(request, ticket_id):
    from financeiro import servicos
    from financeiro.views import Invalido, _ler_titulo, arquivo_ok
    from core.middleware import log_action

    ticket = get_object_or_404(Ticket.objects.select_related('category', 'created_by'), pk=ticket_id)
    if not pode_ver_chamado(request.user, ticket):
        return _resposta(request, False, 'Você não tem permissão para ver este chamado.', ticket, status=403)
    if not e_conta_pagar(ticket):
        return _resposta(request, False, 'Só chamados da categoria Contas a Pagar viram conta a pagar.',
                         ticket, status=400)
    if not pode_importar(request.user):
        return _resposta(request, False, 'Lançar contas a pagar no Financeiro não está liberado para o seu usuário.',
                         ticket, status=403)
    try:
        with transaction.atomic():
            Ticket.objects.select_for_update().filter(pk=ticket.pk).first()   # um clique duplo não lança duas vezes
            ja = titulo_importado(ticket)
            if ja is not None:
                return _resposta(request, False, f'Este chamado já foi importado ({_numero_do_titulo(ja)}).',
                                 ticket, titulo=ja, status=409)
            campos = _ler_titulo(request, 'PAGAR')
            campos['numero_documento'] = marca(ticket)
            if f'#{ticket.pk}' not in campos['observacao']:
                campos['observacao'] = (f'Importado do chamado #{ticket.pk}.\n' + campos['observacao']).strip()
            anexo = arquivo_ok(request.FILES.get('anexo'))
            if anexo is None and (request.POST.get('anexo_chamado') or '').isdigit():
                anexo = _anexo_do_chamado(ticket, request.POST['anexo_chamado'])
            bruto = (request.POST.get('parcelas') or '1').strip()
            if not bruto.isdigit() or not 1 <= int(bruto) <= 120:
                raise Invalido('Parcelas: informe de 1 a 120.')
            # O valor do formulário é o total; as parcelas vencem mês a mês a partir do 1º vencimento.
            criados = servicos.criar_titulos(dict(campos, tipo='PAGAR', origem='IMPORTACAO'),
                                             usuario=request.user, request=request, anexo=anexo,
                                             parcelas=int(bruto), intervalo='MENSAL')
    except (Invalido, servicos.RegraFinanceira, ValueError) as exc:
        return _resposta(request, False, str(exc), ticket, status=400)
    titulo = criados[0]
    log_action(request.user, 'TICKET_UPDATE',
               f'Chamado #{ticket.pk} importado como conta a pagar no Financeiro (título #{titulo.pk})', request)
    return _resposta(request, True, f'Conta a pagar lançada no Financeiro: {_numero_do_titulo(titulo)}.', ticket, titulo=titulo)
