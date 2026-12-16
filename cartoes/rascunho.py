"""Robô dos cartões: sem VALOR, PARCELAS e CNPJ do fornecedor, não há chamado.

O que chega pelo WhatsApp (via n8n → ``/cartoes/api/gasto/``) e não traz os
três dados vira um ``RascunhoGasto``: o robô diz o que falta, a pessoa
responde em texto livre ("R$ 150,90", "3x", "à vista", o CNPJ com ou sem
pontuação) e o chamado só é aberto quando tudo estiver lá. Se quem vendeu não
informa o documento, "sem CNPJ" dispensa só ele, e o chamado diz isso.
"cancelar" descarta; sem resposta em 24 h, o rascunho expira.

Aqui ficam a leitura da resposta e as mensagens; a view decide o fluxo.
"""
import re
import unicodedata
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from .ai import documento_valido, e_da_empresa, formatar_documento
from .models import PARCELAS_MAX, RascunhoGasto

OBRIGATORIOS = ('valor', 'parcelas', 'documento')

ROTULOS = {
    'valor': 'Valor total (ex.: R$ 150,90)',
    'parcelas': 'Parcelas (ex.: 3x ou à vista)',
    'documento': 'CNPJ do fornecedor ou CPF (com ou sem pontuação; se não tiver, responda *sem CNPJ*)',
}

_CANCELAR = re.compile(r'^\s*\*?(cancelar|cancela|cancele|cancelado|cancelada|desisto|desistir)\b', re.I)
_DATA_HORA = re.compile(r'\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}:\d{2}\b|\b\d{1,2}h\d{0,2}\b')
_DOC = re.compile(r'(?<![\d,])\d[\d./\-]{8,20}\d(?![\d,])')
_X_DE = re.compile(r'(?<![\d.,])(\d{1,3})\s*x\s*de\s*(?:r\$\s*)?(\d[\d.]*(?:,\d{1,2})?)', re.I)
_PARCELAS = (
    re.compile(r'(?<![\d.,])(\d{1,3})\s*(?:x|vezes|parcelas?)(?![a-z])', re.I),
    re.compile(r'parcelad[oa]s?\s*(?:em\s*)?(\d{1,3})(?![\d.,])', re.I),
)
_A_VISTA = re.compile(r'\b(?:a\s*vista|avista|sem\s*parcelamento|nao\s*(?:foi\s*)?parcelad[oa])\b', re.I)
# "sem CNPJ", "não tem CNPJ", "o vendedor não informou o CNPJ", "CNPJ não informado".
_SEM_DOCUMENTO = re.compile(
    r'\bsem\s+(?:o\s+|nenhum\s+)?(?:cnpj|cpf|documento)\b'
    r'|\bnao\s+(?:tem|tenho|temos|possui|informou|informaram|informa|passou|consta|aparece)\s+'
    r'(?:o\s+|um\s+|nenhum\s+)?(?:cnpj|cpf|documento)\b'
    r'|\b(?:cnpj|cpf|documento)\s+nao\s+(?:foi\s+)?(?:informado|tem|consta|aparece)\b')
# "Ainda não tenho o CNPJ, mando depois" é pedido de prazo, não dispensa.
_MANDA_DEPOIS = re.compile(r'\b(?:ainda|agora|depois|logo|amanha|mais\s+tarde|por\s+enquanto|mando|vou|aguard\w*|espera\w*)\b')
_VALOR_RS = re.compile(r'r\$\s*(\d[\d.]*(?:,\d{1,2})?)', re.I)
_NUMERO = re.compile(r'(?<![\w.,])\d[\d.,]*')


def sem_acento(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', str(texto or ''))
                   if unicodedata.category(c) != 'Mn').lower()


def e_cancelamento(texto):
    return bool(_CANCELAR.match(sem_acento(texto)))


def valor_br(bruto):
    """'1.234,56', '150,90', '150.90', '1.234', '150' → Decimal; formato estranho → None."""
    s = str(bruto or '').strip().rstrip('.,')
    if not s:
        return None
    if ',' in s:
        if not re.fullmatch(r'\d{1,3}(?:\.\d{3})+,\d{1,2}|\d+,\d{1,2}', s):
            return None
        s = s.replace('.', '').replace(',', '.')
    elif '.' in s:
        if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', s):
            s = s.replace('.', '')
        elif not re.fullmatch(r'\d+\.\d{1,2}', s):
            return None
    try:
        valor = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    return valor.quantize(Decimal('0.01')) if valor > 0 else None


def ler_texto(texto, pendentes=OBRIGATORIOS, resposta=True):
    """Tira do texto livre o valor, as parcelas e o CNPJ/CPF.

    ``resposta``: o texto é a resposta a uma pergunta do robô — aí vale número
    solto ("150,90", "3") para o que estiver faltando. Na primeira mensagem
    (a descrição do gasto) só vale o que vier marcado ("R$ 150", "3x").

    Devolve ``{'valor', 'parcelas', 'documento', 'sem_documento', 'erros'}`` (o que
    não achou fica None); ``erros`` explica o que veio errado (CNPJ que não confere
    etc.) e ``sem_documento`` diz se a pessoa avisou que quem vendeu não o informou.
    """
    t = sem_acento(texto)
    t = _DATA_HORA.sub(' ', t)
    achou = {'valor': None, 'parcelas': None, 'documento': None, 'sem_documento': False, 'erros': {}}

    # 1) CNPJ/CPF — antes de tudo, para os dígitos não virarem valor.
    for m in list(_DOC.finditer(t)):
        digitos = re.sub(r'\D', '', m.group())
        if len(digitos) < 10:
            continue
        t = t.replace(m.group(), ' ', 1)
        if achou['documento']:
            continue
        doc = documento_valido(digitos) if len(digitos) in (11, 14) else ''
        if doc and e_da_empresa(doc):
            achou['erros']['documento'] = (f'O CNPJ {doc} é da Rede Confiança (quem comprou). '
                                           'Mande o CNPJ de quem vendeu.')
        elif doc:
            achou['documento'] = doc
            achou['erros'].pop('documento', None)
        else:
            mostra = formatar_documento(digitos) if len(digitos) in (11, 14) else m.group()
            achou['erros']['documento'] = (f'O CNPJ {mostra} não confere (dígitos inválidos ou faltando). '
                                           'Confira e mande de novo.')

    # Junto de um número (certo ou errado) quem manda é o número.
    achou['sem_documento'] = bool(not achou['documento'] and 'documento' not in achou['erros']
                                  and _SEM_DOCUMENTO.search(t) and not _MANDA_DEPOIS.search(t))

    # 2) Parcelas: "3x de R$ 50" (traz o valor da parcela), "3x", "em 3 vezes", "à vista".
    valor_da_parcela = None
    m = _X_DE.search(t)
    if m:
        achou['parcelas'] = int(m.group(1))
        valor_da_parcela = valor_br(m.group(2))
        t = t.replace(m.group(), ' ', 1)
    if achou['parcelas'] is None:
        for padrao in _PARCELAS:
            m = padrao.search(t)
            if m:
                achou['parcelas'] = int(m.group(1))
                t = t.replace(m.group(), ' ', 1)
                break
    if achou['parcelas'] is None and _A_VISTA.search(t):
        achou['parcelas'] = 1
        t = _A_VISTA.sub(' ', t)

    # 3) Valor: o marcado com R$ vale sempre; número solto só na resposta.
    m = _VALOR_RS.search(t)
    if m:
        achou['valor'] = valor_br(m.group(1))
        t = t.replace(m.group(), ' ', 1)
    if achou['valor'] is None and valor_da_parcela and achou['parcelas']:
        achou['valor'] = valor_da_parcela * achou['parcelas']

    if resposta:
        for bruto in _NUMERO.findall(t):
            numero = valor_br(bruto)
            if numero is None:
                continue
            inteiro = numero == numero.to_integral_value() and not re.search(r'[.,]\d{1,2}$', bruto.rstrip('.,'))
            falta_valor = 'valor' in pendentes and achou['valor'] is None
            falta_parcelas = 'parcelas' in pendentes and achou['parcelas'] is None
            if inteiro and falta_parcelas and not falta_valor:
                achou['parcelas'] = int(numero)
            elif falta_valor and not (inteiro and falta_parcelas and numero <= PARCELAS_MAX):
                # "12" com valor e parcelas faltando é ambíguo: fica para perguntar de novo.
                achou['valor'] = numero
            else:
                continue
            break

    if achou['parcelas'] is not None and not 1 <= achou['parcelas'] <= PARCELAS_MAX:
        achou['erros']['parcelas'] = f'Parcelas vão de 1x (à vista) a {PARCELAS_MAX}x.'
        achou['parcelas'] = None
    return achou


def pendentes_de(dados):
    """O que ainda falta no rascunho, na ordem em que se pergunta."""
    falta = []
    if not dados.get('valor'):
        falta.append('valor')
    if dados.get('parcelas') in (None, ''):
        falta.append('parcelas')
    if not dados.get('documento') and not dados.get('sem_documento'):
        falta.append('documento')
    return falta


def _lista(falta):
    return '\n'.join(f'• {ROTULOS[c]}' for c in falta)


def _rodape():
    return 'Responda aqui com o que falta ou mande *cancelar*.'


def texto_pedido(falta, com_comprovante=True, comprovante_perdido=False, descartou_anterior=False):
    """Primeira mensagem: recebeu, mas não abriu o chamado por falta de dados."""
    linhas = []
    if comprovante_perdido:
        linhas.append('Não consegui abrir o comprovante que você mandou.')
    recebido = 'o comprovante' if com_comprovante and not comprovante_perdido else 'a mensagem'
    linhas.append(f'Recebi {recebido}, mas ainda não abri o chamado. Falta:')
    linhas.append(_lista(falta))
    linhas.append('')
    linhas.append('Mande a foto de novo ou responda com o que falta (ou *cancelar*).'
                  if comprovante_perdido else _rodape())
    if descartou_anterior:
        linhas.append('(O lançamento anterior, que estava incompleto, foi descartado.)')
    return '\n'.join(linhas)


def resumo_do_que_veio(novos):
    partes = []
    if 'valor' in novos:
        partes.append(f'valor R$ {formatar_reais(novos["valor"])}')
    if 'parcelas' in novos:
        n = int(novos['parcelas'])
        partes.append('à vista' if n == 1 else f'{n}x')
    if 'documento' in novos:
        partes.append(f'CNPJ {novos["documento"]}')
    elif 'sem_documento' in novos:
        partes.append('sem CNPJ')
    return ', '.join(partes)


def texto_continua(falta, novos, erros):
    """Resposta parcial, errada ou que não deu para entender: pede o que falta."""
    linhas = []
    if novos:
        linhas.append(f'Anotei: {resumo_do_que_veio(novos)}.')
    linhas.extend(erros[c] for c in OBRIGATORIOS if c in erros)
    if not novos and not erros:
        linhas.append('Não entendi.')
    linhas.append('Ainda falta:')
    linhas.append(_lista(falta))
    linhas.append('')
    linhas.append(_rodape())
    return '\n'.join(linhas)


TEXTO_CANCELADO = 'Ok, lançamento cancelado. Nenhum chamado foi aberto.'
TEXTO_NADA_PARA_CANCELAR = 'Não há lançamento pendente para cancelar.'
TEXTO_EXPIRADO = (f'Seu lançamento pendente expirou ({RascunhoGasto.VALIDADE_HORAS} h sem resposta) '
                  'e nenhum chamado foi aberto. Mande o comprovante de novo.')


def formatar_reais(valor):
    v = Decimal(str(valor)).quantize(Decimal('0.01'))
    inteiro, centavos = f'{v:.2f}'.split('.')
    return f'{int(inteiro):,}'.replace(',', '.') + ',' + centavos


def rascunho_da_pessoa(user, agora=None):
    """(rascunho aberto ou None, expirou_agora). Os vencidos viram EXPIRADO aqui."""
    agora = agora or timezone.now()
    limite = agora - timedelta(hours=RascunhoGasto.VALIDADE_HORAS)
    abertos = list(RascunhoGasto.objects.filter(user=user, status='ABERTO').order_by('-criado_em', '-id'))
    vencidos = [r for r in abertos if r.atualizado_em < limite]
    if vencidos:
        RascunhoGasto.objects.filter(pk__in=[r.pk for r in vencidos]).update(status='EXPIRADO')
    valido = next((r for r in abertos if r.atualizado_em >= limite), None)
    return valido, bool(vencidos) and valido is None
