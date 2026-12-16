"""Análise de despesa de cartão de crédito via OpenAI (visão + texto).

Recebe o comprovante — **imagem ou PDF** — e/ou o texto que a pessoa digitou, e
devolve os dados do gasto: valor, categoria e descrição (além de
estabelecimento e data). Enquanto faltar alguma dessas três coisas, insiste:
tenta de novo dizendo o que não veio, sobe para um modelo mais forte e, na
última rodada, pede o mínimo necessário. Uma resposta incompleta não é o fim —
é a entrada da tentativa seguinte.

PDF não passa pela API de visão como imagem: o texto sai com `pdfplumber` e as
páginas viram PNG com `pypdfium2` (as duas bibliotecas já estão no projeto,
em `experiencia/pdf_parser.py` e `apresentacoes/importacao.py`). Comprovante em
PDF costuma ter as duas coisas, e mandar texto **e** imagem é o que faz a IA
acertar o valor de um cupom mal escaneado.

Degrada com elegância: sem chave, ou depois de esgotar as tentativas, devolve o
que conseguiu com a chave ``error``/``faltou`` — quem chama registra o gasto
com "valor a confirmar" em vez de perder o lançamento.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import time

from django.conf import settings

logger = logging.getLogger(__name__)

# Rodadas, na ordem. A primeira é a barata; se faltar dado, a insistência sobe
# de modelo. A última pede só o essencial — melhor um valor com categoria
# "Outros" do que um chamado vazio.
RODADAS = (
    {'modelo': 'gpt-4o-mini', 'temperatura': 0.2},
    {'modelo': 'gpt-4o-mini', 'temperatura': 0.0},
    {'modelo': 'gpt-4o', 'temperatura': 0.0},
    {'modelo': 'gpt-4o', 'temperatura': 0.0, 'essencial': True},
)
MODELO_RESERVA = 'gpt-4o-mini'          # quando o modelo pedido não existe na conta
ESPERA_ENTRE_RODADAS = 0.6              # segundos; erro passageiro costuma passar
PAGINAS_DO_PDF = 3                      # comprovante é curto; não vale mandar 40 páginas
TEXTO_MAXIMO = 8000

MIMES_DE_IMAGEM = ('image/jpeg', 'image/png', 'image/webp', 'image/gif')


_SYSTEM_PROMPT = (
    'Você é um analista financeiro. A partir de um comprovante de despesa de '
    'cartão de crédito (foto, PDF e/ou texto), extraia os dados e gere uma descrição '
    'clara e completa para abertura de um chamado interno. Responda APENAS com '
    'JSON válido, sem markdown e sem cercas de código.'
)

_USER_INSTRUCTION = (
    'Retorne um objeto JSON com as chaves: '
    '"estabelecimento" (string: o nome de quem VENDEU — loja, site, posto; nunca "Rede Confiança", '
    'que é quem comprou; "loja de X" no texto é a loja da Rede que recebeu a compra, não quem vendeu — '
    'sem comprovante e sem o nome do vendedor no texto, deixe vazio), '
    '"documento" (CNPJ ou CPF do ESTABELECIMENTO onde a compra foi feita — o que aparece no cabeçalho '
    'do cupom/nota, perto do nome da loja, de "CNPJ", "CPF", "C.N.P.J." ou "CNPJ/CPF do emitente". '
    'NUNCA use o "CPF do consumidor"/"CPF do cliente" nem o CNPJ da operadora do cartão. '
    'O COMPRADOR somos nós, a Rede Confiança: ignore todo CNPJ que comece com 09.163.602 ou '
    '09.163.602 (aparece como destinatário/tomador/cliente na nota) — queremos o de quem VENDEU. '
    'Só os números, ou "" se não aparecer), '
    '"valor" (número em reais, ex.: 123.45, use ponto decimal), '
    '"data" (data do gasto no formato YYYY-MM-DD, ou "" se não identificar), '
    '"parcelas" (em quantas vezes a compra foi parcelada no cartão, número inteiro: procure "PARCELADO", '
    '"3X", "PARC 3", "EM 3 VEZES"; use 1 se o comprovante disser à vista, crédito à vista ou débito; '
    'use "" se não aparecer — não chute), '
    '"categoria" (string curta, ex.: "Alimentação", "Combustível", "Hospedagem"), '
    '"descricao" (texto em português, 1 a 3 frases, pronto para o chamado), '
    '"confianca" ("alta", "media" ou "baixa"), '
    '"observacoes" (string com o que estiver ilegível ou faltando), '
    '"itens" (lista com cada produto/serviço da nota, na ordem: objetos com "produto" (nome como está '
    'na nota), "quantidade" (número), "valor_unitario" (número) e "valor_total" (número, ponto decimal). '
    'Use [] quando o comprovante não listar itens — por exemplo, só o comprovante da maquininha). '
    'Não invente valores: se algo não estiver claro, deixe vazio e registre em "observacoes".'
)

_MERCADINHO = (
    'Esta compra é para o Mercadinho de C$ — a loja interna onde os colaboradores trocam a moeda interna '
    '(C$) por produtos. Liste TODOS os itens da nota em "itens", um por linha, com quantidade e valores, '
    'e use a categoria "Mercadinho C$". Em cada item, inclua "mercadinho": true; use false só quando o texto de quem '
    'lançou disser que aquele item é para outra coisa (ex.: "o papel é para o escritório").'
)

_REFORCO = (
    'A tentativa anterior não trouxe: {faltou}. Olhe o comprovante de novo com '
    'atenção — o valor total costuma ser o maior número com duas casas, perto de '
    '"TOTAL", "VALOR", "R$" ou do nome da bandeira. Se houver mais de um valor '
    '(subtotal, troco, parcelas), use o TOTAL PAGO.'
)

_ESSENCIAL = (
    'Última tentativa: o que importa é não deixar o chamado vazio. Preencha '
    '"valor" com o total pago (número, ponto decimal) mesmo que precise ler um '
    'número borrado — nesse caso diga em "observacoes" que a leitura é incerta. '
    'Preencha "categoria" com a melhor aproximação (use "Outros" se não der para '
    'saber) e "descricao" com o que dá para ver no comprovante. Só deixe "valor" '
    'vazio se realmente não houver nenhum número de dinheiro no material.'
)

# O que o chamado precisa ter. É isto que decide se vale insistir. O documento
# da loja (CNPJ/CPF) é buscado, mas não é obrigatório: muito comprovante de
# maquininha não traz, e insistir por ele só gastaria rodadas.
OBRIGATORIOS = ('valor', 'categoria', 'descricao')


# ---------------------------------------------------------------------------
# CNPJ / CPF do estabelecimento
# ---------------------------------------------------------------------------
def _digitos_ok(numeros: str) -> bool:
    """Confere os dígitos verificadores de CPF (11) ou CNPJ (14)."""
    if len(numeros) not in (11, 14) or len(set(numeros)) == 1:
        return False
    if len(numeros) == 11:
        for tamanho in (9, 10):
            soma = sum(int(numeros[i]) * (tamanho + 1 - i) for i in range(tamanho))
            if (soma * 10 % 11) % 10 != int(numeros[tamanho]):
                return False
        return True
    pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    for tamanho in (12, 13):
        p = pesos if tamanho == 12 else [6] + pesos
        resto = sum(int(numeros[i]) * p[i] for i in range(tamanho)) % 11
        if (0 if resto < 2 else 11 - resto) != int(numeros[tamanho]):
            return False
    return True


def formatar_documento(numeros: str) -> str:
    if len(numeros) == 14:
        return f'{numeros[:2]}.{numeros[2:5]}.{numeros[5:8]}/{numeros[8:12]}-{numeros[12:]}'
    if len(numeros) == 11:
        return f'{numeros[:3]}.{numeros[3:6]}.{numeros[6:9]}-{numeros[9:]}'
    return numeros


# O comprador é a própria rede: o CNPJ dela aparece na nota como destinatário e
# a IA às vezes o devolvia como se fosse a loja. Fica de fora tudo o que tiver a
# raiz (8 primeiros dígitos) da empresa — a matriz e as filiais da SEFAZ_CNPJS.
RAIZES_DA_EMPRESA = {'09163602'}


def raizes_da_empresa() -> set:
    raizes = set(RAIZES_DA_EMPRESA)
    for item in str(getattr(settings, 'SEFAZ_CNPJS', '') or '').split(','):
        numeros = re.sub(r'\D', '', item.split(':')[0])
        if len(numeros) == 14:
            raizes.add(numeros[:8])
    extra = str(getattr(settings, 'CARTOES_CNPJS_PROPRIOS', '') or '')
    for item in extra.split(','):
        numeros = re.sub(r'\D', '', item)
        if len(numeros) >= 8:
            raizes.add(numeros[:8])
    return raizes


def e_da_empresa(documento: str) -> bool:
    numeros = re.sub(r'\D', '', str(documento or ''))
    return len(numeros) == 14 and numeros[:8] in raizes_da_empresa()


def documento_do_vendedor(bruto) -> str:
    """O CNPJ/CPF válido de quem vendeu — nunca o da própria Rede Confiança."""
    documento = documento_valido(bruto)
    return '' if e_da_empresa(documento) else documento


def documento_valido(bruto) -> str:
    """'12.345.678/0001-95' formatado se os dígitos conferem; '' se não."""
    numeros = re.sub(r'\D', '', str(bruto or ''))
    return formatar_documento(numeros) if _digitos_ok(numeros) else ''


_DOC_NO_TEXTO = re.compile(r'(?<!\d)(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}|\d{3}\.?\d{3}\.?\d{3}-?\d{2})(?!\d)')
_CONSUMIDOR = re.compile(r'consumidor|cliente|destinat|comprador|portador', re.I)


def documento_no_texto(texto: str) -> str:
    """O primeiro CNPJ/CPF válido do texto que não seja o do consumidor.

    Reserva para quando a IA não devolve o documento: o texto do PDF quase
    sempre traz o CNPJ do emitente nas primeiras linhas.
    """
    for linha in (texto or '').splitlines():
        if _CONSUMIDOR.search(linha):
            continue
        for achado in _DOC_NO_TEXTO.findall(linha):
            doc = documento_do_vendedor(achado)
            if doc:
                return doc
    return ''


def _extract_json_payload(text: str) -> dict:
    """Tira cercas ``` e faz fallback via regex (igual a agenda/views.py)."""
    cleaned = (text or '').strip()
    if cleaned.startswith('```'):
        lines = cleaned.split('\n')
        if lines and lines[0].startswith('```'):
            lines = lines[1:]
        if lines and lines[-1].strip() == '```':
            lines = lines[:-1]
        cleaned = '\n'.join(lines).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r'\{[\s\S]*\}', cleaned)
        if not match:
            raise
        return json.loads(match.group(0))


def _modelo_inexistente(exc) -> bool:
    texto = str(exc)
    return (type(exc).__name__ == 'NotFoundError' or 'model_not_found' in texto
            or 'does not exist' in texto)


# ---------------------------------------------------------------------------
# O anexo: imagem, PDF ou nada
# ---------------------------------------------------------------------------
def e_pdf(conteudo: bytes | None, mime: str = '') -> bool:
    """PDF pelo conteúdo, não pelo rótulo — o mime que chega do WhatsApp mente."""
    if (mime or '').lower().startswith('application/pdf'):
        return True
    return bool(conteudo) and conteudo[:5] == b'%PDF-'


def texto_do_pdf(conteudo: bytes, limite: int = TEXTO_MAXIMO) -> str:
    """O texto do PDF, quando ele não é só imagem escaneada."""
    try:
        import pdfplumber
        partes = []
        with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
            for pagina in pdf.pages[:PAGINAS_DO_PDF]:
                partes.append(pagina.extract_text() or '')
                if sum(len(p) for p in partes) > limite:
                    break
        return '\n'.join(p for p in partes if p).strip()[:limite]
    except Exception as exc:                                    # noqa: BLE001
        logger.warning('Texto do PDF do comprovante não saiu: %s', exc)
        return ''


def paginas_do_pdf(conteudo: bytes, limite: int = PAGINAS_DO_PDF, largura: int = 1400) -> list[bytes]:
    """As páginas do PDF como PNG — o caminho do comprovante escaneado."""
    try:
        import pypdfium2 as pdfium
        documento = pdfium.PdfDocument(conteudo)
        paginas = []
        try:
            for indice in range(min(len(documento), limite)):
                pagina = documento[indice]
                largura_pt = pagina.get_width() or 960
                imagem = pagina.render(scale=largura / largura_pt).to_pil()
                saida = io.BytesIO()
                imagem.convert('RGB').save(saida, 'PNG')
                paginas.append(saida.getvalue())
        finally:
            documento.close()
        return paginas
    except Exception as exc:                                    # noqa: BLE001
        logger.warning('Páginas do PDF do comprovante não renderizaram: %s', exc)
        return []


def _imagem_aceita(conteudo: bytes, mime: str) -> tuple[bytes, str] | None:
    """A imagem como a API de visão aceita — convertendo o formato exótico."""
    if (mime or '').lower() in MIMES_DE_IMAGEM:
        return conteudo, mime.lower()
    try:
        from PIL import Image
        imagem = Image.open(io.BytesIO(conteudo))
        saida = io.BytesIO()
        imagem.convert('RGB').save(saida, 'PNG')
        return saida.getvalue(), 'image/png'
    except Exception as exc:                                    # noqa: BLE001
        logger.warning('Comprovante em formato que não dá para ler (%s): %s', mime, exc)
        return None


def preparar_anexo(conteudo: bytes | None, mime: str = '') -> dict:
    """Traduz o que chegou para o que a IA consegue ler.

    Devolve ``{'tipo', 'imagens': [(bytes, mime)], 'texto': str}``. PDF vira
    texto **e** páginas em PNG: o texto acerta o valor quando existe, e a
    imagem salva o comprovante que é só um escaneado.
    """
    vazio = {'tipo': '', 'imagens': [], 'texto': ''}
    if not conteudo:
        return vazio

    if e_pdf(conteudo, mime):
        paginas = paginas_do_pdf(conteudo)
        return {'tipo': 'pdf',
                'imagens': [(pagina, 'image/png') for pagina in paginas],
                'texto': texto_do_pdf(conteudo)}

    imagem = _imagem_aceita(conteudo, mime or 'image/jpeg')
    if not imagem:
        return vazio
    return {'tipo': 'imagem', 'imagens': [imagem], 'texto': ''}


MAX_COMPROVANTES = 6
MAX_IMAGENS = 10                         # somando as páginas dos PDFs


def preparar_anexos(arquivos) -> dict:
    """Vários comprovantes do MESMO gasto → um anexo só, com cada parte identificada.

    ``arquivos``: lista de (bytes, mime). As imagens levam o número do comprovante
    (``Comprovante 2``) e o texto dos PDFs vem separado por comprovante.
    """
    imagens, textos, tipos = [], [], []
    for numero, (conteudo, mime) in enumerate((arquivos or [])[:MAX_COMPROVANTES], start=1):
        anexo = preparar_anexo(conteudo, mime)
        if not anexo.get('tipo'):
            continue
        tipos.append(anexo['tipo'])
        for imagem, tipo_imagem in anexo['imagens']:
            if len(imagens) < MAX_IMAGENS:
                imagens.append((imagem, tipo_imagem, f'Comprovante {numero}'))
        if anexo.get('texto'):
            textos.append(f'[Comprovante {numero}]\n{anexo["texto"]}')
    if not tipos:
        return {'tipo': '', 'imagens': [], 'texto': '', 'quantidade': 0}
    tipo = tipos[0] if len(set(tipos)) == 1 else 'misto'
    return {'tipo': tipo, 'imagens': imagens, 'texto': '\n\n'.join(textos), 'quantidade': len(tipos)}


_VARIOS = (
    'Estes {n} comprovantes são do MESMO gasto (por exemplo: a nota fiscal e o comprovante da maquininha, '
    'ou o pedido e o recibo). Junte o que cada um mostra para preencher um gasto só. O "valor" é o total '
    'efetivamente pago no cartão: não some o mesmo pagamento duas vezes quando ele aparece em mais de um '
    'comprovante; só some se forem cobranças diferentes. Use a data e o estabelecimento da compra.'
)


# ---------------------------------------------------------------------------
# A conversa com a IA
# ---------------------------------------------------------------------------
def _valor_valido(bruto) -> bool:
    if bruto in (None, '', False):
        return False
    try:
        texto = str(bruto).replace('R$', '').strip()
        # Aceita tanto 1234.56 quanto 1.234,56.
        if ',' in texto and '.' in texto:
            texto = texto.replace('.', '').replace(',', '.')
        elif ',' in texto:
            texto = texto.replace(',', '.')
        return float(texto) > 0
    except (TypeError, ValueError):
        return False


def faltando(dados: dict) -> list:
    """O que ainda não foi identificado — é o que faz valer outra tentativa."""
    if not isinstance(dados, dict) or dados.get('error'):
        return list(OBRIGATORIOS)
    falta = []
    if not _valor_valido(dados.get('valor')):
        falta.append('valor')
    if not str(dados.get('categoria') or '').strip():
        falta.append('categoria')
    if not str(dados.get('descricao') or '').strip():
        falta.append('descricao')
    return falta


def _mensagem_do_usuario(anexo: dict, manual_text: str, falta: list, essencial: bool,
                         mercadinho: bool = False) -> list:
    partes: list = [{'type': 'text', 'text': _USER_INSTRUCTION}]
    if mercadinho:
        partes.append({'type': 'text', 'text': _MERCADINHO})
    if falta:
        partes.append({'type': 'text', 'text': _REFORCO.format(faltou=', '.join(falta))})
    if essencial:
        partes.append({'type': 'text', 'text': _ESSENCIAL})
    if (anexo.get('quantidade') or 0) > 1:
        partes.append({'type': 'text', 'text': _VARIOS.format(n=anexo['quantidade'])})
    if manual_text and manual_text.strip():
        partes.append({'type': 'text',
                       'text': f'Texto informado pelo usuário:\n{manual_text.strip()}'})
    if anexo.get('texto'):
        partes.append({'type': 'text',
                       'text': f'Texto extraído do PDF do comprovante:\n{anexo["texto"]}'})
    rotulo_anterior = None
    for item in anexo.get('imagens') or []:
        conteudo, mime = item[0], item[1]
        rotulo = item[2] if len(item) > 2 else None
        if rotulo and rotulo != rotulo_anterior and (anexo.get('quantidade') or 0) > 1:
            partes.append({'type': 'text', 'text': f'{rotulo}:'})
            rotulo_anterior = rotulo
        b64 = base64.b64encode(conteudo).decode('ascii')
        partes.append({'type': 'image_url',
                       'image_url': {'url': f'data:{mime};base64,{b64}',
                                     # 'high' para ler valores pequenos no cupom
                                     'detail': 'high'}})
    return partes


def _uma_rodada(cliente, rodada: dict, anexo: dict, manual_text: str, falta: list,
                mercadinho: bool = False) -> dict:
    mensagens = [
        {'role': 'system', 'content': _SYSTEM_PROMPT},
        {'role': 'user', 'content': _mensagem_do_usuario(
            anexo, manual_text, falta, rodada.get('essencial', False), mercadinho)},
    ]

    def pedir(modelo):
        return cliente.chat.completions.create(
            model=modelo, messages=mensagens,
            temperature=rodada.get('temperatura', 0.2),
            max_tokens=2500, response_format={'type': 'json_object'})

    try:
        resposta = pedir(rodada['modelo'])
    except Exception as exc:                                    # noqa: BLE001
        if rodada['modelo'] != MODELO_RESERVA and _modelo_inexistente(exc):
            logger.warning('Modelo %s indisponível; usando %s', rodada['modelo'], MODELO_RESERVA)
            resposta = pedir(MODELO_RESERVA)
        else:
            raise
    dados = _extract_json_payload((resposta.choices[0].message.content or '').strip())
    if not isinstance(dados, dict):
        raise ValueError('a IA respondeu algo que não é um objeto JSON')
    return dados


MAX_ITENS = 200


def _numero(bruto):
    """'1.234,56' / '12,5' / 12.5 → float (ou None)."""
    if isinstance(bruto, bool) or bruto in (None, ''):
        return None
    if isinstance(bruto, (int, float)):
        return float(bruto)
    texto = str(bruto).replace('R$', '').strip()
    if ',' in texto and '.' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    elif ',' in texto:
        texto = texto.replace(',', '.')
    try:
        return float(texto)
    except ValueError:
        return None


def parcelas_identificadas(valor, maximo=24):
    """As parcelas que de fato aparecem ("3", 3, "3X", "à vista" → 1); None quando não dá para saber."""
    texto = str(valor if valor is not None else '').strip().lower()
    if isinstance(valor, bool) or not texto:
        return None
    if 'vista' in texto:
        return 1
    import re as _re
    achado = _re.search(r'\d+', texto)
    n = int(achado.group()) if achado else 0
    return n if 1 <= n <= maximo else None


def parcelas_lidas(valor, maximo=24) -> int:
    """Número de parcelas que a IA leu ("3", 3, "3X"); fora de 1..maximo, ou ilegível, vale 1 (à vista)."""
    import re as _re
    achado = _re.search(r'\d+', str(valor or ''))
    n = int(achado.group()) if achado else 1
    return n if 1 <= n <= maximo else 1


def limpar_itens(itens) -> list:
    """Os itens da nota numa forma segura: produto, quantidade, unitário e total (o total se calcula se faltar)."""
    limpos = []
    for item in (itens if isinstance(itens, list) else [])[:MAX_ITENS]:
        if not isinstance(item, dict):
            continue
        produto = ' '.join(str(item.get('produto') or '').split())[:200]
        if not produto:
            continue
        quantidade = _numero(item.get('quantidade'))
        unitario = _numero(item.get('valor_unitario'))
        total = _numero(item.get('valor_total'))
        if quantidade is None or quantidade <= 0:
            quantidade = 1.0
        if total is None and unitario is not None:
            total = unitario * quantidade
        if unitario is None and total is not None:
            unitario = total / quantidade
        limpo = {'produto': produto, 'quantidade': round(quantidade, 3),
                 'valor_unitario': round(unitario or 0, 2), 'valor_total': round(total or 0, 2)}
        if item.get('mercadinho') is not None:
            # Compra misturada (16/12/2026): este item é ou não do Mercadinho de C$.
            limpo['mercadinho'] = str(item['mercadinho']).strip().lower() not in ('false', 'nao', 'não', '0', '')
        limpos.append(limpo)
    return limpos


def _mais_completo(atual: dict | None, novo: dict) -> dict:
    """Junta o que cada rodada trouxe: o que já veio não se perde na seguinte."""
    if not atual:
        return dict(novo)
    juntos = dict(atual)
    for chave, valor in novo.items():
        if chave == 'error':
            continue
        if str(valor or '').strip() and not str(juntos.get(chave) or '').strip():
            juntos[chave] = valor
    # Itens: fica a lista da rodada que leu mais itens (uma lista vazia não apaga a anterior).
    if isinstance(novo.get('itens'), list):
        anteriores = juntos.get('itens') if isinstance(juntos.get('itens'), list) else []
        if len(novo['itens']) > len(anteriores):
            juntos['itens'] = novo['itens']
    # O valor só é substituído por um valor de verdade.
    if not _valor_valido(juntos.get('valor')) and _valor_valido(novo.get('valor')):
        juntos['valor'] = novo['valor']
    return juntos


def analyze_expense(image_bytes: bytes | None = None, manual_text: str = '',
                    mime: str = 'image/jpeg', rodadas=RODADAS, anexos=None, mercadinho: bool = False) -> dict:
    """Analisa uma despesa (imagem, PDF e/ou texto) e devolve dados estruturados.

    ``anexos``: vários comprovantes do mesmo gasto, como lista de (bytes, mime) —
    a IA lê todos juntos. ``image_bytes`` continua valendo para um só.

    Insiste enquanto faltar valor, categoria ou descrição — e o que uma rodada
    achou é aproveitado pela seguinte. Sempre devolve um dict: com ``error``
    quando não deu para falar com a IA, e com ``faltou`` quando ela respondeu
    mas alguma coisa continuou sem identificar.
    """
    if anexos is None:
        anexos = [(image_bytes, mime)] if image_bytes else []
    anexo = preparar_anexos(anexos)
    tem_texto = bool((manual_text or '').strip()) or bool(anexo.get('texto'))
    if not anexo.get('imagens') and not tem_texto:
        return {'error': 'Envie a foto (ou o PDF) do comprovante ou descreva o gasto.'}

    api_key = getattr(settings, 'OPENAI_API_KEY', '') or ''
    if not api_key:
        return {'error': 'OPENAI_API_KEY não configurada.'}

    try:
        import openai
        cliente = openai.OpenAI(api_key=api_key, timeout=60)
    except Exception as exc:                                    # noqa: BLE001
        logger.exception('Não deu para falar com a OpenAI')
        return {'error': str(exc)[:500]}

    melhor: dict | None = None
    falta = list(OBRIGATORIOS)
    ultimo_erro = ''
    tentativas = 0

    for indice, rodada in enumerate(rodadas):
        tentativas += 1
        try:
            dados = _uma_rodada(cliente, rodada, anexo, manual_text, falta if indice else [], mercadinho)
            melhor = _mais_completo(melhor, dados)
            ultimo_erro = ''
        except Exception as exc:                                # noqa: BLE001
            ultimo_erro = str(exc)[:500]
            logger.warning('Tentativa %d de ler o comprovante falhou (%s): %s',
                           tentativas, rodada['modelo'], ultimo_erro)

        falta = faltando(melhor or {})
        if not falta:
            break
        if indice < len(rodadas) - 1:
            time.sleep(ESPERA_ENTRE_RODADAS)

    if melhor is None:
        logger.error('A IA não conseguiu ler o comprovante em %d tentativa(s)', tentativas)
        return {'error': ultimo_erro or 'A IA não respondeu.', 'tentativas': tentativas}

    for chave in ('estabelecimento', 'categoria', 'data', 'descricao'):
        melhor.setdefault(chave, '')
    # CNPJ/CPF do estabelecimento: o da IA só vale se os dígitos conferem; sem
    # ele, procura no texto do PDF. Leitura errada vira vazio, não chute.
    documento = documento_do_vendedor(melhor.get('documento')) or documento_no_texto(anexo.get('texto') or '')
    melhor['documento'] = documento
    melhor['tentativas'] = tentativas
    melhor['anexo'] = anexo.get('tipo')
    melhor['comprovantes'] = anexo.get('quantidade') or 0
    melhor['itens'] = limpar_itens(melhor.get('itens'))
    # O robô do WhatsApp só abre o chamado com as parcelas: guarda se elas
    # apareceram mesmo (o número abaixo vale 1 também quando não aparecem).
    melhor['parcelas_identificadas'] = parcelas_identificadas(melhor.get('parcelas')) is not None
    melhor['parcelas'] = parcelas_lidas(melhor.get('parcelas'))
    if falta:
        melhor['faltou'] = falta
    return melhor
