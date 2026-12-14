"""Formulário padronizado de abertura de chamado (13/12/2026).

Pedido: "Reestruturar o processo de abertura de chamados, substituindo o modelo atual de
preenchimento livre, baseado apenas em tópicos sugeridos, por um formulário padronizado com
campos obrigatórios. (Crie um novo modelo, permitindo usar o antigo por enquanto, se baseie pelos
modelos das categorias transformando eles em formulários basicamente)". Motivo: chamados do
Financeiro chegando sem o CNPJ/CPF do fornecedor.

Como funciona:
- Cada categoria pode ter campos (``CampoFormulario``). Com ``Category.usar_formulario`` ligado e
  campos ativos, /tickets/create/ mostra os campos no lugar do texto livre da Descrição Padrão.
- Na abertura, ``ler_respostas`` valida no servidor (obrigatórios, CPF/CNPJ com dígito
  verificador, valor, data, e-mail, telefone, opção da lista) e ``descricao_html`` monta a
  descrição do chamado com os mesmos rótulos do modelo antigo ("CNPJ / CPF: ..."), para o
  DP/Financeiro lerem como sempre e para tickets/conta_pagar.py continuar lendo os rótulos.
- As respostas ficam também estruturadas em ``RespostaFormulario`` (``gravar_respostas``).
- O modelo antigo continua: categoria sem formulário fica no texto livre e, enquanto
  ``permitir_modelo_antigo`` estiver ligado, quem abre pode trocar o formulário pelo texto livre.
- A categoria de Medidas Disciplinares fica de fora: tem o bloco próprio do módulo /advertencias/.

``MODELOS`` = os modelos de texto das categorias (lidos do banco em 13/12/2026) já transformados em
campos; ``aplicar_modelos`` grava nas categorias que ainda não têm campos (migração 0017 e o
comando ``manage.py formularios_chamado``). Para categoria nova, ``sugerir_campos`` lê a Descrição
Padrão ("Rótulo:" por linha) e sugere os campos, que a pessoa revisa no editor.
"""
import html
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.utils.html import escape

TIPOS_VALIDOS = {'texto', 'texto_longo', 'numero', 'data', 'cpf_cnpj', 'moeda', 'selecao', 'arquivo',
                 'email', 'telefone'}
MAX_ARQUIVO = 100 * 1024 * 1024
LIMITE_TEXTO = {'texto': 1000, 'texto_longo': 10000}


# ── Texto ───────────────────────────────────────────────────────────────────
def normalizar(texto):
    """Sem acento, minúsculo e com espaços simples: para comparar nomes e rótulos."""
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto).strip().lower()


def _sem_parenteses(texto):
    return normalizar(re.sub(r'\([^)]*\)', ' ', str(texto or ''))).strip(' :?.')


def gerar_chave(rotulo, usadas=()):
    base = re.sub(r'[^a-z0-9]+', '_', normalizar(re.sub(r'\([^)]*\)', ' ', rotulo))).strip('_')[:50] or 'campo'
    chave, n = base, 2
    while chave in usadas:
        chave = f'{base[:46]}_{n}'
        n += 1
    return chave


def texto_puro(conteudo):
    """HTML do editor → texto, uma linha por linha (o mesmo critério de tickets/conta_pagar.py)."""
    s = str(conteudo or '').replace('\r\n', '\n').replace('\r', '\n')
    s = re.sub(r'(?i)<br\s*/?>|</div>|</p>|<div[^>]*>|<p[^>]*>|</li>|<li[^>]*>', '\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s).replace('\xa0', ' ')
    return '\n'.join(linha.rstrip() for linha in s.split('\n'))


# ── Validações ──────────────────────────────────────────────────────────────
def so_digitos(texto):
    return re.sub(r'\D', '', str(texto or ''))


def cpf_valido(cpf):
    d = so_digitos(cpf)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d[i]) * (tamanho + 1 - i) for i in range(tamanho))
        resto = (soma * 10) % 11
        if resto == 10:
            resto = 0
        if resto != int(d[tamanho]):
            return False
    return True


def _cnpj_limpo(cnpj):
    """Só letras e números, em maiúsculas: o CNPJ alfanumérico (Receita, 07/2026) tem letras nas
    12 primeiras posições; os 2 dígitos verificadores continuam numéricos."""
    return re.sub(r'[^0-9A-Za-z]', '', str(cnpj or '')).upper()


def cnpj_valido(cnpj):
    c = _cnpj_limpo(cnpj)
    if len(c) != 14 or not re.fullmatch(r'[0-9A-Z]{12}[0-9]{2}', c) or c == c[0] * 14:
        return False
    valores = [ord(ch) - 48 for ch in c]          # '0'..'9' = 0..9, 'A' = 17 ... 'Z' = 42
    for tamanho in (12, 13):
        pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2] if tamanho == 12 else [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        soma = sum(v * p for v, p in zip(valores[:tamanho], pesos))
        dv = 0 if soma % 11 < 2 else 11 - soma % 11
        if dv != valores[tamanho]:
            return False
    return True


def documento_formatado(valor):
    """(texto formatado, só dígitos/letras) ou (None, motivo) se não for CPF nem CNPJ válido."""
    d = so_digitos(valor)
    c = _cnpj_limpo(valor)
    if len(c) == 14 and not c.isdigit():
        if cnpj_valido(c):
            return f'{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}', c
        return None, 'CNPJ inválido: confira os números e letras.'
    if len(d) == 11:
        if cpf_valido(d):
            return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}', d
        return None, 'CPF inválido: confira os números.'
    if len(d) == 14:
        if cnpj_valido(d):
            return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}', d
        return None, 'CNPJ inválido: confira os números.'
    return None, 'Informe um CPF (11 dígitos) ou CNPJ (14 dígitos) válido.'


def valor_em_reais(texto):
    """'R$ 1.234,56' / '1234,56' / '1234.56' / '1.500' → Decimal; None se não der."""
    bruto = re.sub(r'[^\d.,]', '', str(texto or ''))
    if not bruto or not re.search(r'\d', bruto):
        return None
    if ',' in bruto:
        bruto = bruto.replace('.', '').replace(',', '.')
    elif bruto.count('.') == 1 and len(bruto.split('.')[1]) <= 2:
        pass
    else:
        bruto = bruto.replace('.', '')
    try:
        return Decimal(bruto).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        return None


def reais(valor):
    texto = f'{valor:,.2f}'.replace(',', '#').replace('.', ',').replace('#', '.')
    return f'R$ {texto}'


def data_do_texto(texto):
    texto = str(texto or '').strip()
    for formato in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%d/%m/%y'):
        try:
            quando = datetime.strptime(texto, formato).date()
        except ValueError:
            continue
        if 1900 <= quando.year <= 2100:
            return quando
    return None


def numero_do_texto(texto):
    bruto = str(texto or '').strip().replace(' ', '')
    if re.fullmatch(r'-?\d{1,3}(\.\d{3})+(,\d+)?', bruto):
        bruto = bruto.replace('.', '')
    bruto = bruto.replace(',', '.')
    try:
        return Decimal(bruto)
    except (InvalidOperation, ValueError):
        return None


_EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


# ── Campos da categoria ─────────────────────────────────────────────────────
def campos_da_categoria(category):
    """Os campos ativos do formulário, ou [] se a categoria abre no texto livre."""
    if category is None or not getattr(category, 'usar_formulario', False):
        return []
    try:
        from advertencias.servicos import categorias_disciplinares
        if category.pk in categorias_disciplinares():
            return []                                   # Medidas Disciplinares: bloco próprio
    except Exception:  # noqa: BLE001 — sem o módulo, segue o formulário
        pass
    return list(category.campos_formulario.filter(ativo=True).order_by('ordem', 'id'))


def campo_json(campo):
    return {
        'chave': campo.chave, 'rotulo': campo.rotulo, 'tipo': campo.tipo,
        'obrigatorio': campo.obrigatorio, 'obrigatorio_quando': campo.obrigatorio_quando,
        'ajuda': campo.ajuda, 'opcoes': campo.lista_opcoes,
    }


def formulario_json(category):
    """O que a tela de abertura (e o app) precisa para desenhar o formulário; None = texto livre."""
    campos = campos_da_categoria(category)
    if not campos:
        return None
    return {
        'campos': [campo_json(c) for c in campos],
        'orientacoes': category.orientacoes_formulario or '',
        'permitir_modelo_antigo': bool(category.permitir_modelo_antigo),
    }


def _condicao(campo):
    """'forma_de_pagamento=PIX|Boleto' → ('forma_de_pagamento', {'pix', 'boleto'})."""
    regra = (campo.obrigatorio_quando or '').strip()
    if '=' not in regra:
        return None
    chave, valores = regra.split('=', 1)
    return chave.strip(), {normalizar(v) for v in valores.split('|') if v.strip()}


def ler_respostas(campos, dados, arquivos=None):
    """Valida o que veio e devolve (respostas, erros).

    ``dados``: algo com .get(nome) — request.POST (nomes ``campo_<chave>``) ou um dict.
    ``arquivos``: request.FILES (``campo_<chave>``). ``respostas``: lista de dicts com
    campo, valor (texto para ler), normalizado e arquivo. ``erros``: {chave: mensagem}.
    """
    arquivos = arquivos or {}
    brutos = {}
    for campo in campos:
        nome = f'campo_{campo.chave}'
        if campo.tipo == 'arquivo':
            brutos[campo.chave] = arquivos.get(nome) if hasattr(arquivos, 'get') else None
        else:
            valor = dados.get(nome)
            if valor is None:
                valor = dados.get(campo.chave)
            brutos[campo.chave] = str(valor if valor is not None else '').strip()

    respostas, erros = [], {}
    for campo in campos:
        bruto = brutos.get(campo.chave)
        vazio = (bruto is None) if campo.tipo == 'arquivo' else (bruto == '')
        exigido = campo.obrigatorio
        condicao = _condicao(campo)
        if condicao:
            outro, valores = condicao
            valor_outro = brutos.get(outro)
            exigido = normalizar(valor_outro if isinstance(valor_outro, str) else '') in valores
        if vazio:
            if exigido:
                erros[campo.chave] = ('Anexe o arquivo.' if campo.tipo == 'arquivo'
                                      else f'Preencha "{campo.rotulo}".')
            continue

        valor, normalizado, arquivo = bruto, '', None
        tipo = campo.tipo
        if tipo in LIMITE_TEXTO:
            if len(bruto) > LIMITE_TEXTO[tipo]:
                erros[campo.chave] = f'Use no máximo {LIMITE_TEXTO[tipo]} caracteres.'
                continue
        elif tipo == 'cpf_cnpj':
            formatado, resto = documento_formatado(bruto)
            if formatado is None:
                erros[campo.chave] = resto
                continue
            valor, normalizado = formatado, resto
        elif tipo == 'moeda':
            dinheiro = valor_em_reais(bruto)
            if dinheiro is None or dinheiro < 0:
                erros[campo.chave] = 'Informe um valor em reais (ex.: 1.234,56).'
                continue
            valor, normalizado = reais(dinheiro), f'{dinheiro:.2f}'
        elif tipo == 'data':
            quando = data_do_texto(bruto)
            if quando is None:
                erros[campo.chave] = 'Informe uma data válida (dia/mês/ano).'
                continue
            valor, normalizado = quando.strftime('%d/%m/%Y'), quando.isoformat()
        elif tipo == 'numero':
            numero = numero_do_texto(bruto)
            if numero is None:
                erros[campo.chave] = 'Informe um número.'
                continue
            normalizado = format(numero.normalize(), 'f') if numero == numero.to_integral() else str(numero)
            valor = normalizado.replace('.', ',')
        elif tipo == 'email':
            if not _EMAIL.match(bruto) or len(bruto) > 254:
                erros[campo.chave] = 'Informe um e-mail válido.'
                continue
            normalizado = bruto.lower()
        elif tipo == 'telefone':
            d = so_digitos(bruto)
            if d.startswith('55') and len(d) in (12, 13):
                d = d[2:]
            if len(d) not in (10, 11):
                erros[campo.chave] = 'Informe o telefone com DDD (10 ou 11 dígitos).'
                continue
            valor = f'({d[:2]}) {d[2:-4]}-{d[-4:]}'
            normalizado = d
        elif tipo == 'selecao':
            opcoes = campo.lista_opcoes
            escolhida = next((o for o in opcoes if normalizar(o) == normalizar(bruto)), None)
            if opcoes and escolhida is None:
                erros[campo.chave] = 'Escolha uma das opções da lista.'
                continue
            valor = escolhida or bruto
            normalizado = valor[:255]
        elif tipo == 'arquivo':
            if getattr(bruto, 'size', 0) > MAX_ARQUIVO:
                erros[campo.chave] = 'O arquivo pode ter até 100 MB.'
                continue
            arquivo, valor = bruto, bruto.name
        respostas.append({'campo': campo, 'valor': valor, 'normalizado': normalizado[:255], 'arquivo': arquivo})
    return respostas, erros


def _linha_da_resposta(resposta):
    campo, valor = resposta['campo'], resposta['valor']
    if campo.tipo == 'selecao' and campo.marcar_opcoes and campo.lista_opcoes:
        texto = '   '.join(('( X ) ' if o == valor else '(   ) ') + escape(o) for o in campo.lista_opcoes)
    elif campo.tipo == 'arquivo':
        texto = f'{escape(valor)} (anexado)'
    else:
        texto = '<br>'.join(escape(l) for l in str(valor).splitlines() if l.strip()) or escape(valor)
    return f'<p><strong>{escape(campo.rotulo)}:</strong> {texto}</p>'


def descricao_html(respostas, complemento_html=''):
    """A descrição do chamado: "Rótulo: resposta" por linha (os rótulos do modelo antigo) e, no fim,
    o que a pessoa escreveu em "Informações adicionais"."""
    partes = [_linha_da_resposta(r) for r in respostas]
    if texto_puro(complemento_html).strip():
        partes.append('<p><strong>Informações adicionais:</strong></p>')
        partes.append(complemento_html)
    return '\n'.join(partes)


def gravar_respostas(ticket, respostas, user):
    """RespostaFormulario de cada campo respondido; o arquivo vira anexo do chamado também."""
    from .models import RespostaFormulario, TicketAttachment
    criadas = []
    for ordem, r in enumerate(respostas, start=1):
        campo, anexo = r['campo'], None
        if r['arquivo'] is not None:
            arquivo = r['arquivo']
            anexo = TicketAttachment.objects.create(
                ticket=ticket, file=arquivo, original_filename=arquivo.name[:255], file_size=arquivo.size,
                content_type=(getattr(arquivo, 'content_type', '') or '')[:255], uploaded_by=user)
        criadas.append(RespostaFormulario.objects.create(
            ticket=ticket, campo=campo, chave=campo.chave, rotulo=campo.rotulo, tipo=campo.tipo, ordem=ordem,
            valor=str(r['valor']), valor_normalizado=r['normalizado'], anexo=anexo))
    return criadas


# ── Modelos das categorias → campos ─────────────────────────────────────────
def C(rotulo, tipo='texto', obrigatorio=True, ajuda='', opcoes=(), marcar=False, quando='', origem=''):
    return {'rotulo': rotulo, 'tipo': tipo, 'obrigatorio': obrigatorio, 'ajuda': ajuda,
            'opcoes': list(opcoes), 'marcar_opcoes': marcar, 'obrigatorio_quando': quando, 'origem': origem}


SIM_NAO = ('Sim', 'Não')
NOME, LOJA_UNIDADE = C('Nome do colaborador'), C('Loja ou Unidade')

# (setor, categoria) normalizados → campos. Os rótulos são os do modelo de texto de cada categoria
# (o Financeiro em maiúsculas, como sempre, e lidos por tickets/conta_pagar.py).
MODELOS = {
    # Financeiro
    ('financeiro', 'contas a pagar'): [
        C('DESCRIÇÃO DETALHADA DO PAGAMENTO', 'texto_longo'),
        C('VENCIMENTO DO PAGAMENTO', 'data'),
        C('FORMA DE PAGAMENTO', 'selecao', opcoes=('PIX', 'BOLETO', 'TRANSFERÊNCIA (TED)', 'DEPÓSITO',
                                                    'DÉBITO AUTOMÁTICO', 'DINHEIRO', 'CARTÃO')),
        C('CHAVE PIX', obrigatorio=False, quando='forma_de_pagamento=PIX', ajuda='Obrigatória quando a forma é PIX.'),
        C('VALOR', 'moeda'),
        C('DANFE OU NF-SERVIÇO', 'selecao', opcoes=('SIM', 'NÃO'), marcar=True),
        C('QUEM VAI RECEBER O PAGAMENTO', ajuda='Nome do fornecedor ou da pessoa.'),
        C('CNPJ / CPF', 'cpf_cnpj', ajuda='Do fornecedor / de quem vai receber o pagamento.'),
        C('EMPRESA', 'selecao', opcoes=('MASTERCEL SERVIÇOS', 'REDE CONFIANÇA', 'ANELLAS', 'ESSENCIAL'), marcar=True),
        C('FILIAL'),
        C('RATEIO', 'texto_longo', obrigatorio=False, ajuda='Se o pagamento for dividido entre lojas.'),
    ],
    ('financeiro', 'compras no cartao de credito'): [
        C('FORNECEDOR (DO SERVIÇO OU PRODUTO)'),
        C('CNPJ / CPF', 'cpf_cnpj', ajuda='Do fornecedor (está na nota ou no comprovante).', origem='CNPJ'),
        C('DESCRIÇÃO DETALHADA DA COMPRA', 'texto_longo'),
        C('LOJA(S)'),
        C('DATA DA COMPRA', 'data'),
        C('VALOR DA COMPRA', 'moeda'),
        C('QTD. PARCELAS', 'numero', ajuda='1 se foi à vista.'),
        C('DANFE OU NF-SERVIÇO', 'selecao', opcoes=('SIM', 'NÃO'), marcar=True),
        C('CARTÃO BANCO'),
        C('CARTÃO 4 ULT. DIGITOS', ajuda='Só os 4 últimos dígitos do cartão.'),
    ],
    ('financeiro', 'sangria'): [
        C('Descrição da sangria', 'texto_longo'),
        C('Valor da nota fiscal ou recibo', 'moeda'),
        C('Nº da sangria'),
    ],
    ('financeiro', 'abertura de conta salario | banco do brasil'): [
        C('Planilha dos novos colaboradores', 'arquivo', ajuda='A planilha de abertura de contas preenchida.'),
    ],
    # Compras
    ('compras', 'compra de suprimentos'): [
        C('Item', 'texto_longo', ajuda='O que precisa e a quantidade.'),
        C('Link de Referencia', obrigatorio=False, ajuda='Link do produto, se tiver.'),
        C('Motivo', 'texto_longo'),
    ],
    # Departamento Pessoal
    ('departamento pessoal', 'beneficio - day off (folga aniversario)'): [
        NOME, LOJA_UNIDADE,
        C('Data de nascimento', 'data'),
        C('Data pretendida para uso', 'data'),
        C('Gestor responsável pela aprovação'),
    ],
    ('departamento pessoal', 'beneficio - petsalut (telemedicina)'): [
        C('Nome completo'), C('CPF', 'cpf_cnpj', ajuda='CPF do titular.'),
        C('Sexo', 'selecao', opcoes=('Masculino', 'Feminino')),
        C('Data de nascimento', 'data'),
        C('Telefone celular com DDD', 'telefone'),
        C('E mail', 'email'),
    ],
    ('departamento pessoal', 'beneficio - plano de saude/odontologico'): [
        NOME, C('Loja'),
        C('Modalidade escolhida', 'selecao', opcoes=('Ambulatorial', 'Regional VIX', 'Amplo Especial',
                                                      'Amplo Executivo', 'Odontológico')),
        C('Dependentes a incluir', 'texto_longo', obrigatorio=False,
          ajuda='Nome completo, CPF, parentesco e data de nascimento. Em branco se não houver.'),
    ],
    ('departamento pessoal', 'beneficio - vale alimentacao'): [
        NOME, LOJA_UNIDADE,
        C('Tipo de solicitação', 'selecao', opcoes=('Crédito incorreto ou não recebido', 'Segunda via de cartão',
                                                     'Alteração por mudança de cargo', 'Dúvidas de uso')),
        C('Detalhamento da solicitação', 'texto_longo'),
    ],
    ('departamento pessoal', 'beneficio - vale transporte'): [
        NOME, LOJA_UNIDADE,
        C('Tipo de solicitação', 'selecao', opcoes=('Segunda via por perda ou dano', 'Inconsistência de saldo',
                                                     'Atualização de itinerário')),
        C('Observações adicionais', 'texto_longo', obrigatorio=False),
    ],
    ('departamento pessoal', 'beneficio - wellhub'): [
        NOME, LOJA_UNIDADE, C('E mail', 'email'), C('Telefone celular com DDD', 'telefone'),
    ],
    ('departamento pessoal', 'movimentacao (troca de cargo, loja e logins)'): [
        C('Nome completo do colaborador'),
        C('Tipo de movimentação', 'selecao', opcoes=('Alteração de Cargo', 'Transferência de Loja', 'Ambas',
                                                      'Ajuste Salarial')),
        C('Data de vigência da alteração', 'data'),
        C('Cargo atual'), C('Loja ou Centro de Custo atual'),
        C('Novo cargo', obrigatorio=False, quando='tipo_de_movimentacao=Alteração de Cargo|Ambas'),
        C('Nova Loja ou Centro de Custo', obrigatorio=False, quando='tipo_de_movimentacao=Transferência de Loja|Ambas'),
        C('Gestor solicitante'),
    ],
    ('departamento pessoal', 'rotinas trabalhistas - programacao/solicitacao de ferias'): [
        C('Nome completo'), LOJA_UNIDADE, C('Gestor responsável pela aprovação'),
        C('Data de início das férias', 'data', ajuda='Pedir com 30 dias de antecedência, no mínimo.'),
        C('Quantidade de dias de descanso', 'numero'),
        C('Deseja vender 10 dias em Abono Pecuniário?', 'selecao', opcoes=SIM_NAO),
        C('Deseja adiantar a 1ª parcela do 13º salário?', 'selecao', opcoes=SIM_NAO,
          ajuda='Requer carta entregue no Departamento Pessoal em janeiro.'),
    ],
    ('departamento pessoal', 'rotinas trabalhistas - solicitacao de adiantamento salarial'): [
        C('Nome completo'), LOJA_UNIDADE, C('CPF', 'cpf_cnpj'),
        C('Tipo de adiantamento', 'selecao', opcoes=('Adiantamento Salarial', 'Despesas Corporativas')),
        C('Valor solicitado (R$)', 'moeda'),
        C('Justificativa detalhada', 'texto_longo'),
        C('Termo de adiantamento preenchido', 'arquivo', obrigatorio=False,
          ajuda='O documento da categoria preenchido (pode anexar também nos anexos do chamado).'),
    ],
    ('departamento pessoal', 'rotinas trabalhistas - solicitacao de desligamento'): [
        C('Nome completo do colaborador'), C('Loja ou Centro de Custo'), C('Gestor imediato'),
        C('Motivo do desligamento', 'selecao', opcoes=('Sem Justa Causa', 'Pedido de Demissão', 'Término de Contrato',
                                                        'Rescisão por Acordo', 'Com Justa Causa')),
        C('Data do último dia trabalhado', 'data'),
        C('Status do aviso prévio', 'selecao', opcoes=('Trabalhado', 'Indenizado', 'Dispensado')),
        C('Carta de próprio punho', 'arquivo', obrigatorio=False, quando='motivo_do_desligamento=Pedido de Demissão',
          ajuda='Obrigatória no Pedido de Demissão (digitalizada).'),
    ],
    ('departamento pessoal', 'solicitacao de documentos e declaracoes'): [
        C('Nome completo'), LOJA_UNIDADE,
        C('Tipo de solicitação', 'selecao', opcoes=('Declaração de Vínculo', 'Segunda Via de Documentos',
                                                     'Esclarecimento de Dúvidas')),
        C('Finalidade do documento', 'selecao', obrigatorio=False,
          opcoes=('Instituição Bancária', 'Fins Acadêmicos', 'Aluguel', 'Outros')),
        C('Detalhamento da solicitação ou dúvida', 'texto_longo'),
    ],
    # Inteligência
    ('inteligencia', 'ajustes no painel diario'): [
        C('Tipo de Ajuste'), C('Numero da Venda'), C('Nome do Consultor'),
    ],
    ('inteligencia', 'novos projetos'): [
        C('Necessidade do Projeto', 'texto_longo'), C('Objetivo do Projeto', 'texto_longo'),
        C('Prioridade', 'selecao', opcoes=('Baixa', 'Média', 'Alta', 'Urgente')),
    ],
    ('inteligencia', 'suporte portal'): [
        C('Mensagem de erro que aparece', 'texto_longo'),
        C('Descreva o caminho para o erro', 'texto_longo'),
        C('Print da tela', 'arquivo', obrigatorio=False),
    ],
    # RENOVA
    ('renova', 'renova allied'): [
        C('Venda no Vivo Go'), C('Nº voucher/ Nº do pedido', ajuda='TC ou TB na frente.'),
        C('Modelo'), C('Memória'), C('IMEI'),
        C('Termo de transferência de propriedade', 'arquivo', obrigatorio=False,
          ajuda='TERMO DE TRANSFERÊNCIA DE PROPRIEDADE DE EQUIPAMENTO ELETRÔNICO (o romaneio vai depois, na coleta).'),
    ],
    ('renova', 'renova vini (confianca)'): [
        C('Venda no Vivo Go'), C('Modelo'), C('Cor'), C('Memória'), C('Saúde da bateria'), C('IMEI'),
        C('Avaliado por'), C('Autorizado por'),
        C('Observações', 'texto_longo', obrigatorio=False),
        C('Termo de transferência de propriedade', 'arquivo', obrigatorio=False,
          ajuda='Via do estabelecimento, assinada por todas as partes (principalmente quem coletou).'),
    ],
    # RH
    ('rh', 'abertura de vaga'): [
        C('CARGO'), C('LOJA'), C('QUANTIDADE DE VAGAS', 'numero'),
    ],
    ('rh', 'cracha/cordinha'): [
        C('Crachá/Cordinha', 'selecao', opcoes=('Novo', 'Substituição')),
        C('Solicitação', 'texto_longo'),
        C('Foto', 'arquivo', ajuda='Sem a foto o chamado é fechado.'),
    ],
    ('rh', 'feedback vivencia'): [
        C('LOJA'), C('AVALIADOR'), C('NOME DO CANDIDATO'),
        C('APROVADO', 'selecao', opcoes=('SIM', 'NÃO'), marcar=True),
        C('MOTIVO', 'texto_longo'),
    ],
    ('rh', 'uniformes'): [
        C('JÁ POSSUI UNIFORME COMPLETO', ajuda='Informe a quantidade que possui.', origem='JÁ POSSUÍ UNIFORME COMPLETO'),
        C('QUAL TAMANHO DA CAMISA'), C('QUAL TAMANHO DA CALÇA'),
        C('MOTIVO DA SUA SOLICITAÇÃO', 'texto_longo'),
    ],
    # Trade/Marketing
    ('trade/marketing', 'solicitacao de criativos'): [
        C('DESCRIÇÃO DETALHADA', 'texto_longo'),
    ],
}

# Linhas da Descrição Padrão que não são orientação (cabeçalhos dos campos e saudações).
_NAO_ORIENTA = re.compile(r'^(dados para|ola\b|segue\b|para solicitacao, por favor)')


def orientacoes_do_modelo(descricao, campos):
    """A Descrição Padrão sem as linhas dos campos: fica o texto de regras/prazos/documentos."""
    rotulos = set()
    for c in campos:
        rotulos.add(_sem_parenteses(c['rotulo']))
        if c.get('origem'):
            rotulos.add(_sem_parenteses(c['origem']))
    linhas = []
    for linha in texto_puro(descricao).split('\n'):
        limpa = linha.strip()
        chave = normalizar(limpa)
        if _sem_parenteses(limpa.split(':', 1)[0]) in rotulos:
            continue                                   # a linha do campo ("Rótulo:" ou só "Rótulo")
        if _NAO_ORIENTA.match(chave):
            continue
        linhas.append(limpa)
    texto = re.sub(r'\n{3,}', '\n\n', '\n'.join(linhas)).strip()
    return texto


_ROTULO_SOLTO = re.compile(r'^\s*[-•*]?\s*([^:\n]{2,80}?)\s*:\s*(.*)$')
_CABECALHO = re.compile(r'^(valores|coparticipacao|documentacao|informacoes|instrucoes|modalidade (?!escolhida)\w+ \()')


def _opcoes_do_rotulo(rotulo):
    """"Tipo (Advertência Escrita ou Suspensão)" → ['Advertência Escrita', 'Suspensão']."""
    m = re.search(r'\(([^)]*\bou\b[^)]*)\)', rotulo)
    if not m:
        return []
    opcoes = [o.strip(' .') for o in re.split(r',|\bou\b', m.group(1)) if o.strip(' .')]
    return opcoes if 2 <= len(opcoes) <= 8 and all(len(o) <= 40 for o in opcoes) else []


def sugerir_campos(descricao):
    """Categoria sem modelo pronto: cada "Rótulo:" sem resposta na Descrição Padrão vira um campo.
    O tipo sai do rótulo (CPF/CNPJ, valor, data, quantidade, e-mail, telefone, "( ) SIM ( ) NÃO")."""
    campos = []
    for linha in texto_puro(descricao).split('\n'):
        m = _ROTULO_SOLTO.match(linha)
        if not m:
            continue
        rotulo, resto = m.group(1).strip(), m.group(2).strip()
        chave = normalizar(rotulo)
        opcoes = [o.strip() for o in re.findall(r'\(\s*\)\s*([^()]+?)(?=\s*\(|$)', resto) if o.strip()]
        if resto and not opcoes:
            continue                                   # "Data de crédito: último dia útil" é informação
        if _NAO_ORIENTA.match(chave) or _CABECALHO.match(chave) or len(_sem_parenteses(rotulo)) > 70:
            continue
        sem = _sem_parenteses(rotulo)
        do_rotulo = _opcoes_do_rotulo(rotulo)
        if opcoes:
            campo = C(rotulo, 'selecao', opcoes=opcoes, marcar=True)
        elif do_rotulo:
            campo = C(re.sub(r'\s*\([^)]*\)', '', rotulo).strip(), 'selecao', opcoes=do_rotulo)
        elif re.search(r'\b(cpf|cnpj)\b', sem):
            campo = C(rotulo, 'cpf_cnpj')
        elif re.search(r'\bvalor\b', sem) or 'r$' in chave:
            campo = C(rotulo, 'moeda')
        elif re.search(r'\bdata\b|vencimento', sem) or 'dia/mes/ano' in chave:
            campo = C(re.sub(r'\s*\(\s*dia/m[êe]s/ano\s*\)', '', rotulo, flags=re.I), 'data')
        elif re.search(r'\b(qtd|quantidade)\b', sem):
            campo = C(rotulo, 'numero')
        elif re.search(r'\be[ -]?mail\b', sem):
            campo = C(rotulo, 'email')
        elif re.search(r'\b(telefone|celular|whatsapp)\b', sem):
            campo = C(rotulo, 'telefone')
        elif re.search(r'\b(descri|detalh|justificativa|relato|motivo)', sem):
            campo = C(rotulo, 'texto_longo')
        else:
            campo = C(rotulo)
        if re.search(r'observa|opcional|se houver|apenas se', chave):
            campo['obrigatorio'] = False
        campos.append(campo)
    return campos


def modelo_da_categoria(nome_setor, nome_categoria):
    return MODELOS.get((normalizar(nome_setor), normalizar(nome_categoria)))


def aplicar_modelos(Category, CampoFormulario, so_estas=None, simular=False, saida=None):
    """Grava os campos de ``MODELOS`` nas categorias que ainda não têm nenhum campo e liga o
    formulário. Funciona com os modelos "históricos" de uma migração. Devolve [(categoria, n)]."""
    feitas = []
    for categoria in Category.objects.select_related('sector').all():
        if so_estas is not None and categoria.pk not in so_estas:
            continue
        if 'medidas disciplinares' in normalizar(categoria.name):
            continue
        campos = modelo_da_categoria(categoria.sector.name, categoria.name)
        if not campos or CampoFormulario.objects.filter(categoria=categoria).exists():
            continue
        feitas.append((categoria, len(campos)))
        if saida:
            saida(f'{categoria.sector.name.strip()} / {categoria.name.strip()}: {len(campos)} campos')
        if simular:
            continue
        usadas = set()
        for ordem, c in enumerate(campos, start=1):
            chave = gerar_chave(c['rotulo'], usadas)
            usadas.add(chave)
            CampoFormulario.objects.create(
                categoria=categoria, rotulo=c['rotulo'], chave=chave, tipo=c['tipo'], obrigatorio=c['obrigatorio'],
                obrigatorio_quando=c['obrigatorio_quando'], ordem=ordem * 10, ajuda=c['ajuda'],
                opcoes='\n'.join(c['opcoes']), marcar_opcoes=c['marcar_opcoes'], ativo=True)
        categoria.usar_formulario = True
        categoria.orientacoes_formulario = orientacoes_do_modelo(categoria.default_description, campos)
        categoria.save(update_fields=['usar_formulario', 'orientacoes_formulario'])
    return feitas
