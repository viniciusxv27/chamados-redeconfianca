"""SLV — as regras do Documento de Requisitos v1.0 (out/2026), num lugar só.

A tela calcula para mostrar na hora ([Desempenho.NF002]); o servidor calcula de
novo para gravar. Nenhum total que chega do navegador é aceito como verdade:
o que vale é sugerido (tabela) − Renova − Vivo+, a menos que o vendedor tenha
editado o valor final — e aí fica gravado quem editou e o que o sistema tinha
calculado ([Confiabilidade.NF002]).

Referências entre colchetes apontam para os requisitos do documento.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

ZERO = Decimal('0.00')
CENTAVO = Decimal('0.01')


# ── Documentos e telefones ──────────────────────────────────────────────────
def so_digitos(valor):
    return re.sub(r'\D', '', str(valor or ''))


def cpf_valido(valor):
    """[Início da venda.RF002] / [NF001]: 11 dígitos, com os verificadores certos."""
    d = so_digitos(valor)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(d[tamanho]):
            return False
    return True


def formatar_cpf(valor):
    """CPF ou CNPJ, com a pontuação de cada um (o resto volta como veio)."""
    d = so_digitos(valor)
    if len(d) == 14:
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}' if len(d) == 11 else d


def cnpj_valido(valor):
    """14 dígitos, com os dois verificadores certos (pesos 5..2,9..2 e 6..2,9..2)."""
    d = so_digitos(valor)
    if len(d) != 14 or d == d[0] * 14:
        return False
    for tamanho in (12, 13):
        pesos = list(range(tamanho - 7, 1, -1)) + list(range(9, 1, -1))
        resto = sum(int(d[i]) * pesos[i] for i in range(tamanho)) % 11
        if (0 if resto < 2 else 11 - resto) != int(d[tamanho]):
            return False
    return True


def documento_valido(valor):
    """Cliente pode ser pessoa física (CPF) ou empresa (CNPJ)."""
    return cpf_valido(valor) or cnpj_valido(valor)


def telefone_valido(valor):
    """DDD (11–99) + 8 ou 9 dígitos."""
    d = so_digitos(valor)
    if d.startswith('55') and len(d) in (12, 13):
        d = d[2:]
    return len(d) in (10, 11) and 11 <= int(d[:2]) <= 99


def numero_fake(valor):
    """[Venda de serviços.RF001] Número fictício: 999999999, 9000000000 e parecidos.

    Fictício é o número cuja parte depois do DDD é toda igual (99999-9999,
    0000-0000) ou um dígito seguido só de zeros (9000-0000, 90000-0000) — ou que
    nem chega a ter o tamanho de um telefone.
    """
    d = so_digitos(valor)
    if not d:
        return False
    if d in ('999999999', '9000000000') or len(d) < 8:
        return True
    corpo = d[2:] if len(d) in (10, 11) else d
    return len(set(corpo)) == 1 or bool(re.fullmatch(r'\d0+', corpo))


def formatar_telefone(valor):
    d = so_digitos(valor)
    if len(d) == 11:
        return f'({d[:2]}) {d[2:7]}-{d[7:]}'
    if len(d) == 10:
        return f'({d[:2]}) {d[2:6]}-{d[6:]}'
    return d


# ── Dinheiro ────────────────────────────────────────────────────────────────
def dinheiro(valor):
    """'1.234,56', '1234.56', 1234.56 → Decimal('1234.56'); vazio/inválido → None."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, Decimal):
        return valor.quantize(CENTAVO, ROUND_HALF_UP)
    if isinstance(valor, (int, float)):
        return Decimal(str(valor)).quantize(CENTAVO, ROUND_HALF_UP)
    texto = str(valor).replace('R$', '').replace(' ', '').strip()
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    try:
        return Decimal(texto).quantize(CENTAVO, ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


# ── Tabela de produtos ──────────────────────────────────────────────────────
APARELHOS = ('SMARTPHONES', 'SMARTPHONES_Demo', 'WATCHES_PL', 'DEVICES_ESPECIAIS')
ESSENCIAIS = ('PRODUTOS',)
# Coluna da tabela de aparelhos que diz a condição em cada grupo de plano
# ("3x", "10x"…). "-" ou vazio = aparelho não sai naquele plano.
SEM_CONDICAO = ('', '-', '--', 'N/A', 'NA', 'NÃO', 'NAO', 'X', '0')


# Pela coluna "Categoria" das abas que misturam tudo (PRODUTOS B2B): acessório é essencial.
CATEGORIAS_APARELHO = ('smartphone', 'smartwatch', 'celular')
CATEGORIAS_ESSENCIAL = ('essencia', 'capa', 'cabo', 'carregador', 'película', 'pelicula', 'acessório', 'acessorio', 'chip')


def categoria_slv(item):
    """Aparelho, eletrônico ou essencial — [Venda de produtos.RF002] passo 1."""
    extra = item.extra or {}
    rotulo = str(extra.get('CATEGORIA') or extra.get('Categoria') or '').strip().lower()
    if item.categoria in APARELHOS or rotulo in CATEGORIAS_APARELHO:
        return 'aparelho'
    if item.categoria in ESSENCIAIS or any(rotulo.startswith(c) for c in CATEGORIAS_ESSENCIAL):
        return 'essencial'
    return 'eletronico'


# Serial obrigatório fora dos aparelhos (que têm o IMEI): por categoria da planilha.
# A Parametrização escolhe; sem escolha, valem as categorias de eletrônicos —
# Essenciais (capa, película, cabo) não têm serial na caixa.
CATEGORIAS_SERIAL_PADRAO = ('Áudio', 'Bem Estar', 'Box e Modem e FWT', 'Casa Inteligente', 'Demais Eletrônicos',
                            'Games', 'Notebook e Tablets', 'TV')


def _chave_categoria(texto):
    import unicodedata
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).lower().split())


def categorias_com_serial(config=None):
    """As categorias (já normalizadas) em que o serial é obrigatório."""
    from .models import ConfiguracaoVendas
    escolhidas = (config or ConfiguracaoVendas.atual()).categorias_com_serial
    if escolhidas is None:
        escolhidas = CATEGORIAS_SERIAL_PADRAO
    return {_chave_categoria(c) for c in escolhidas}


# "Vendeu CHIP" no lançamento do serviço (18/12/2026): cada ICCID vira um item deste produto na mesma venda.
NOME_DO_CHIP = 'sim card 5g'


def produto_do_chip():
    """O "Sim Card 5g" ativo da tabela (cadastrado à mão: a importação da planilha não mexe nele) ou None."""
    from .models import ItemPreco
    return next((i for i in ItemPreco.objects.filter(ativo=True, nome__icontains='sim').order_by('-pk')
                 if _chave_categoria(i.nome) == NOME_DO_CHIP), None)


def eh_chip(nome):
    """É o "Sim Card 5g"? O serial dele é o ICCID, sempre obrigatório, venha da busca ou do "Vendeu CHIP" (02/01/2027)."""
    return _chave_categoria(nome) == NOME_DO_CHIP


def iccid_valido(digitos):
    """O ICCID do SimCard: 19 ou 20 números começando por 89."""
    return bool(re.fullmatch(r'89\d{17,18}', digitos or ''))


def skus_do_item(item):
    """As variantes do produto ([{'sku', 'cor'}]) lidas da aba PRODUTOS. Pode vir vazia."""
    extra = item.extra if isinstance(getattr(item, 'extra', None), dict) else {}
    return [{'sku': str(v['sku']), 'cor': str(v.get('cor') or '')}
            for v in (extra.get('skus') or []) if isinstance(v, dict) and v.get('sku')]


def sku_e_cor(item, pedido=''):
    """(sku, cor) que a venda grava. O pedido só vale se for mesmo um SKU deste produto.

    Produto com vários SKUs e nenhum escolhido fica sem SKU: gravar o primeiro diria a
    cor errada na venda. Produto sem a lista (cadastro manual) segue com o código dele.
    """
    if not item:
        return '', ''
    variantes = skus_do_item(item)
    pedido = str(pedido or '').strip().casefold()
    if pedido:
        for v in variantes:
            if v['sku'].casefold() == pedido:
                return v['sku'], v['cor']
    if len(variantes) == 1:
        return variantes[0]['sku'], variantes[0]['cor']
    if variantes:
        return '', ''
    extra = item.extra if isinstance(item.extra, dict) else {}
    return (item.cod_sap or item.cod_sistema or extra.get('ID DPGC', '')), ''


def exige_serial(item, categorias=None):
    """O produto (que não é aparelho) precisa de serial na venda?"""
    if item is None or categoria_slv(item) == 'aparelho':
        return False
    if eh_chip(item.nome):
        return True
    rotulo = (item.extra or {}).get('CATEGORIA') or (item.extra or {}).get('Categoria') or ''
    return _chave_categoria(rotulo) in (categorias if categorias is not None else categorias_com_serial())


def _texto_extra(item, *chaves):
    extra = item.extra or {}
    for chave in chaves:
        if chave in extra and str(extra[chave]).strip():
            return str(extra[chave]).strip()
    return ''


# Condições da TABELA REGULAR (vendas/services.py): o preço do grupo, o PIX e as parcelas.
COND_BASE = 'Preço'
COND_PIX = 'PIX e Vivo Pay'
ROTULOS_CONDICAO = {COND_BASE: 'Preço (cartão sem juros)', COND_PIX: 'PIX e Vivo Pay'}


def condicoes(item, grupo):
    """As condições de pagamento do grupo, na ordem da planilha: Preço, PIX, 2x … 21x."""
    linha = ((item.extra or {}).get('tabela') or {}).get(grupo) or {}
    ordem = [COND_BASE, COND_PIX] + [f'{n}x' for n in range(2, 25)]
    return [c for c in ordem if c in linha]


def grupo_padrao(item, segmentacao=''):
    """O grupo que já vem escolhido: PRÉ para cliente Pré (ou sem plano) quando o produto tem PRÉ."""
    grupos = (item.extra or {}).get('grupos') or []
    if segmentacao in ('PRE', '') and grupos and grupos[0].upper().startswith('PR'):
        return grupos[0]
    return ''


def preco_sugerido(item, segmentacao='', grupamento='', condicao=''):
    """[Venda de produtos.RF002] O valor do produto conforme o plano do cliente.

    Produto importado com a TABELA REGULAR (smartphones e eletrônicos
    conectados): o valor sai do grupo do plano + condição de pagamento que o
    vendedor escolhe no item (padrão: o preço do grupo). Sem grupo escolhido,
    o cliente Pré (ou sem plano) cai no grupo PRÉ; os demais precisam escolher.
    "-" na planilha = o produto não sai naquele grupo.

    Produto de valor único (Não Conectados: PVP Base): o valor da tabela.

    Devolve ``(valor ou None, regra)``. Eletrônico e essencial: o valor da
    tabela pelo SKU. Aparelho: cliente Pré (ou sem plano) paga o preço Pré da
    tabela; os demais, o preço com plano — e, se a coluna do grupo do plano do
    cliente diz que o aparelho não sai nele, não há valor (o vendedor preenche,
    [Apêndice A, item 8]).
    """
    tabela = (item.extra or {}).get('tabela')
    if tabela:
        grupo = grupamento or grupo_padrao(item, segmentacao)
        if not grupo:
            return None, 'escolha o grupo do plano'
        linha = tabela.get(grupo)
        if not linha:
            return None, f'não disponível no grupo {grupo}'
        cond = condicao or COND_BASE
        valor = dinheiro(linha.get(cond))
        if valor is None:
            return None, f'sem valor em {grupo} · {cond}'
        return valor, f'{grupo} · {ROTULOS_CONDICAO.get(cond, cond)}'
    if categoria_slv(item) != 'aparelho':
        return (item.valor, 'tabela pelo SKU') if item.valor is not None else (None, 'sem valor na tabela')
    tem_coluna_pre = any(k in (item.extra or {}) for k in ('PRÉ', 'PRE-PAGO', 'PRÉ-PAGO'))
    if segmentacao in ('PRE', '') and tem_coluna_pre:
        pre = dinheiro(_texto_extra(item, 'PRÉ', 'PRE-PAGO', 'PRÉ-PAGO'))
        if pre:
            return pre, 'preço Pré da tabela' if segmentacao == 'PRE' else 'preço Pré (cliente sem plano)'
        if segmentacao == 'PRE':
            return None, 'sem preço Pré na tabela'
    if grupamento:
        condicao = _texto_extra(item, grupamento, grupamento.upper())
        if (item.extra or {}).get(grupamento) is not None and condicao.upper() in SEM_CONDICAO:
            return None, f'não disponível no plano {grupamento}'
    if item.valor is None:
        return None, 'sem valor na tabela'
    return item.valor, 'preço com plano'


# ── Cálculo do item ─────────────────────────────────────────────────────────
def imei_valido(imei):
    """15 números com o dígito verificador certo (Luhn) — o IMEI de um aparelho."""
    if not re.fullmatch(r'\d{15}', imei or ''):
        return False
    soma = 0
    for posicao, digito in enumerate(int(c) for c in imei[:14]):
        if posicao % 2:
            digito *= 2
            if digito > 9:
                digito -= 9
        soma += digito
    return (10 - soma % 10) % 10 == int(imei[14])


def calcular_item(sugerido, renova_vini=ZERO, renova_alied=ZERO, vivo_mais_percentual=None, qtde=1,
                  renova_assurant=ZERO):
    """[Venda de produtos.RF003/RF004/RF005] valor do produto − Renova − Vivo+ (por unidade).

    O Vivo+ incide sobre o que sobra depois do Renova (Vini, Alied e Assurant).
    Devolve ``{'desconto_vivo_mais', 'valor_calculado'}``.
    """
    base = (sugerido or ZERO) - (renova_vini or ZERO) - (renova_alied or ZERO) - (renova_assurant or ZERO)
    desconto = ZERO
    if vivo_mais_percentual:
        desconto = (max(base, ZERO) * vivo_mais_percentual / Decimal('100')).quantize(CENTAVO, ROUND_HALF_UP)
    return {'desconto_vivo_mais': desconto, 'valor_calculado': (base - desconto).quantize(CENTAVO, ROUND_HALF_UP)}


def delta(valor_novo, valor_anterior):
    """[Início da venda.RF005] Novo plano menos o que pagava; sem plano anterior, conta zero."""
    if valor_novo is None:
        return None
    return (valor_novo - (valor_anterior or ZERO)).quantize(CENTAVO, ROUND_HALF_UP)


def renova_existe(codigo):
    """Código do Renova Vini: 'RN-000123' (ou só o número) de um checklist do portal."""
    numero = so_digitos(codigo)
    if not numero:
        return None
    try:
        from renova.models import Renova
        return Renova.objects.filter(pk=int(numero)).first()
    except Exception:  # noqa: BLE001
        return None


def renova_codigo(codigo):
    numero = so_digitos(codigo)
    return f'RN-{int(numero):06d}' if numero else ''


# ── Histórico ([Confiabilidade.NF001]) ──────────────────────────────────────
def _nome(usuario):
    if not usuario:
        return ''
    return ((usuario.get_full_name() or '').strip() or usuario.username)[:200]


def registrar_alteracoes(tipo, objeto, mudancas, usuario, pdv='', rotulo='', extra=None):
    """``mudancas``: [(campo, rótulo, antes, depois)] — grava só o que mudou de fato.

    ``extra``: campos a mais em todas as linhas (``venda_id``, ``motivo``, ``lote`` — edição de venda).
    """
    from .models import RegistroAlteracao
    extra = extra or {}
    linhas = [RegistroAlteracao(tipo=tipo, objeto_id=getattr(objeto, 'pk', None),
                                objeto_rotulo=(rotulo or str(objeto))[:200], campo=campo[:40], rotulo=rot[:80],
                                antes='' if antes is None else str(antes), depois='' if depois is None else str(depois),
                                usuario=usuario, usuario_nome=_nome(usuario), pdv=(pdv or '')[:120], **extra)
              for campo, rot, antes, depois in mudancas
              if ('' if antes is None else str(antes)) != ('' if depois is None else str(depois))]
    RegistroAlteracao.objects.bulk_create(linhas)
    return len(linhas)


CAMPOS_CLIENTE = [('nome', 'Nome'), ('telefone', 'Telefone'), ('cep', 'CEP'), ('logradouro', 'Logradouro'),
                  ('numero', 'Número'), ('complemento', 'Complemento'), ('bairro', 'Bairro'),
                  ('cidade', 'Cidade'), ('uf', 'UF')]


CAMPOS_ENDERECO = ('cep', 'logradouro', 'numero', 'complemento', 'bairro', 'cidade', 'uf')


def nome_padrao(nome):
    """O nome do cliente como o portal guarda e mostra (28/12/2026): maiúsculas, sem espaço sobrando."""
    return ' '.join(str(nome or '').split()).upper()


def _limpar_campo_cliente(campo, valor):
    from .models import Cliente
    valor = str(valor or '').strip()
    if campo == 'nome':
        valor = nome_padrao(valor)
    elif campo == 'telefone':
        valor = so_digitos(valor)[:13]
    elif campo == 'cep':
        valor = so_digitos(valor)[:8]
    elif campo == 'uf':
        valor = valor.upper()[:2]
    return valor[:Cliente._meta.get_field(campo).max_length]


def _sem_endereco_velho(limpos, base):
    """Vale sempre o último endereço cadastrado (15/12/2026): tira o endereço do envio quando ele não é novo.

    ``base``: o endereço que a tela mostrou ao abrir. Igual ao enviado, o vendedor não mexeu — e o cadastro pode
    ter mudado depois disso (outra aba, outra loja). Endereço todo em branco também não apaga o que existe.
    """
    enviado = {c: limpos[c] for c in CAMPOS_ENDERECO if c in limpos}
    if not enviado:
        return limpos
    parado = isinstance(base, dict) and all(v == _limpar_campo_cliente(c, base.get(c)) for c, v in enviado.items())
    if parado or not any(enviado.values()):
        return {c: v for c, v in limpos.items() if c not in CAMPOS_ENDERECO}
    return limpos


def salvar_cliente(cpf, dados, usuario, pdv=''):
    """[Início da venda.RF002 (novo cliente) / RF003] Cria ou atualiza, guardando o anterior.

    ``dados['endereco_base']`` (opcional): o endereço que a tela mostrou — ver ``_sem_endereco_velho``.
    Devolve ``(cliente, criado, quantos_campos_mudaram)``.
    """
    from .models import Cliente
    cpf = so_digitos(cpf)
    limpos = {campo: _limpar_campo_cliente(campo, dados.get(campo)) for campo, _ in CAMPOS_CLIENTE if campo in dados}
    with transaction.atomic():
        cliente = Cliente.objects.select_for_update().filter(cpf=cpf).first()
        if cliente is None:
            cliente = Cliente.objects.create(cpf=cpf, criado_por=usuario, **limpos)
            return cliente, True, 0
        limpos = _sem_endereco_velho(limpos, dados.get('endereco_base'))
        if cliente.nome != nome_padrao(cliente.nome)[:200]:
            # Cadastro de antes do padrão: acerta a caixa sem contar como alteração de quem está vendendo.
            cliente.nome = nome_padrao(cliente.nome)[:200]
            cliente.save(update_fields=['nome'])
        mudancas = [(campo, rotulo, getattr(cliente, campo), limpos[campo])
                    for campo, rotulo in CAMPOS_CLIENTE if campo in limpos and getattr(cliente, campo) != limpos[campo]]
        if not mudancas:
            return cliente, False, 0                     # "Sem alteração": nada é gravado
        for campo, _r, _a, depois in mudancas:
            setattr(cliente, campo, depois)
        cliente.save()
        registrar_alteracoes('CLIENTE', cliente, mudancas, usuario, pdv=pdv, rotulo=f'{cliente.nome} ({cliente.cpf_formatado})')
        return cliente, False, len(mudancas)


# ── Pré-análise ([Início da venda.RF004]) ───────────────────────────────────
COMPRAS_NA_PRE_ANALISE = 5      # [Apêndice A, item 6] — a validar


def pre_analise(cliente):
    """Plano atual (ou o último) e as últimas compras de produto lançadas no portal."""
    from .models import Venda, VendaProduto, VendaServico
    plano = None
    if cliente.plano_nome or cliente.plano_id:
        plano = {'nome': cliente.plano.nome if cliente.plano else cliente.plano_nome,
                 'segmentacao': cliente.segmentacao, 'valor': cliente.valor_pago,
                 'fonte': 'Vivo GO' if cliente.origem == 'VIVOGO' and not cliente.plano_id else 'cadastro'}
    else:
        ultimo = (VendaServico.objects.filter(venda__cliente=cliente).exclude(plano=None)
                  .select_related('plano', 'venda').order_by('-venda__data_venda').first())
        if ultimo:
            plano = {'nome': ultimo.plano.nome, 'segmentacao': ultimo.plano.segmentacao,
                     'valor': ultimo.valor_plano, 'fonte': 'última venda'}
    compras = [{'data': p.venda.data_venda, 'produto': p.nome_produto, 'valor': p.valor_total, 'venda': p.venda_id}
               for p in VendaProduto.objects.filter(venda__in=Venda.objects.filter(cliente=cliente).fora_do_espelho()).select_related('venda')
               .order_by('-venda__data_venda')[:COMPRAS_NA_PRE_ANALISE]]
    # Compras de produto no Vivo GO (espelho no Postgres — vendas/vivogo.py).
    from datetime import datetime, time as hora

    from .models import CompraVivoGo
    for c in CompraVivoGo.objects.filter(cpf=cliente.cpf, tipo='P').order_by('-data_venda')[:COMPRAS_NA_PRE_ANALISE]:
        compras.append({'data': timezone.make_aware(datetime.combine(c.data_venda, hora(12))) if c.data_venda else None,
                        'produto': c.item, 'valor': c.receita or ZERO, 'venda': None, 'pdv': c.pdv})
    compras = sorted([c for c in compras if c['data']], key=lambda c: c['data'], reverse=True)[:COMPRAS_NA_PRE_ANALISE]
    return {'plano': plano, 'compras': compras, 'vazio': not plano and not compras}


# ── Gravar a venda ──────────────────────────────────────────────────────────
def _brl(valor):
    return 'R$ ' + f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


FORMAS_VALIDAS = ('CARTAO', 'DEBITO', 'PIX', 'DINHEIRO', 'VIVO_PAY', 'AGORACRED')
FORMAS_COM_NSU = ('CARTAO', 'DEBITO')      # passam na maquininha: o comprovante concilia com o extrato
# Crédito contratado: o número do contrato é obrigatório. O Pix não tem contrato (16/12/2026: separado do Vivo Pay).
FORMAS_COM_CONTRATO = ('AGORACRED', 'VIVO_PAY')


def limpar_contrato(valor):
    return re.sub(r'[^0-9A-Za-z./-]', '', str(valor or '')).upper()[:40]


def _tem_pix(dados):
    brutos = dados.get('pagamentos')
    if isinstance(brutos, list) and brutos:
        return any(isinstance(b, dict) and str(b.get('forma') or '').upper() == 'PIX' for b in brutos)
    return str(dados.get('forma_pagamento') or '').upper() == 'PIX'


def aplicar_desconto_pix(dados, itens, erros):
    """Reparte o desconto entre os itens, na proporção do valor. Devolve o desconto aplicado.

    Fica no item porque o relatório e a receita somam os itens: um desconto só na venda sairia em
    um lugar e não em outro. Os centavos que sobram da divisão vão para o último item.
    """
    bruto = dados.get('desconto_pix')
    if bruto in (None, ''):
        return ZERO
    desconto = dinheiro(bruto)
    if desconto is None or desconto < 0:
        erros.append('Desconto no Pix: valor inválido.')
        return ZERO
    if not desconto:
        return ZERO
    if not _tem_pix(dados):
        erros.append('O desconto no Pix só vale quando parte da venda é paga no Pix.')
        return ZERO
    total = sum((i['final'] * i['qtde'] for i in itens), ZERO)
    if desconto >= total:
        erros.append(f'O desconto no Pix ({_brl(desconto)}) não pode chegar ao total da venda ({_brl(total)}).')
        return ZERO
    restante = desconto
    for n, item in enumerate(itens, start=1):
        parte = restante if n == len(itens) else (desconto * item['final'] * item['qtde'] / total).quantize(CENTAVO, ROUND_HALF_UP)
        parte = min(parte, restante)
        if item['final'] - parte <= 0:
            erros.append(f'{item["nome"]}: o desconto no Pix zeraria o item — reduza o desconto.')
            return ZERO
        item['desconto_pix'] = parte
        item['final'] -= parte
        restante -= parte
    return desconto


def ler_pagamentos(dados, total, erros):
    """As partes do pagamento: [{forma, valor, nsu, parcelas, contrato}], somando o total dos produtos.

    A tela manda ``pagamentos``; quem ainda manda a forma única (``forma_pagamento``/``nsu``/
    ``parcelas``) vira um pagamento só, do valor inteiro.
    """
    brutos = dados.get('pagamentos')
    if not isinstance(brutos, list) or not brutos:
        brutos = [{'forma': dados.get('forma_pagamento') or '', 'valor': total,
                   'nsu': dados.get('nsu'), 'parcelas': dados.get('parcelas'),
                   **({'contrato': dados['contrato']} if 'contrato' in dados else {})}] if dados.get('forma_pagamento') else []
    if not brutos:
        erros.append('Escolha a forma de pagamento.')
        return []
    saida, nsus = [], set()
    for n, b in enumerate(b for b in brutos if isinstance(b, dict)):
        rotulo = f'Pagamento {n + 1}' if len(brutos) > 1 else 'Pagamento'
        forma = str(b.get('forma') or '').upper()
        if forma not in FORMAS_VALIDAS:
            erros.append(f'{rotulo}: escolha a forma de pagamento.')
            continue
        valor = dinheiro(b.get('valor'))
        if valor is None or valor <= 0:
            erros.append(f'{rotulo}: informe o valor.')
            continue
        pg = {'forma': forma, 'valor': valor, 'nsu': '', 'parcelas': None, 'contrato': ''}
        if forma in FORMAS_COM_CONTRATO:
            pg['contrato'] = limpar_contrato(b.get('contrato'))
            # Só cobra de quem tem o campo: o app ainda não atualizado não manda "contrato" e continua vendendo.
            if 'contrato' in b and len(pg['contrato']) < 4:
                nome_forma = 'Agora Cred' if forma == 'AGORACRED' else 'Vivo Pay'
                erros.append((f'{rotulo} ({nome_forma})' if len(brutos) > 1 else nome_forma) + ': informe o número do contrato.')
        if forma in FORMAS_COM_NSU:
            nome_forma = 'Cartão' if forma == 'CARTAO' else 'Débito'
            rotulo = f'{nome_forma} {sum(1 for x in saida if x["forma"] == forma) + 1}' if len(brutos) > 1 else nome_forma
            # O comprovante da maquininha: sem NSU não dá para conciliar a venda com o extrato.
            nsu = re.sub(r'[^0-9A-Za-z]', '', str(b.get('nsu') or '')).upper()[:30]
            if len(nsu) < 4:
                erros.append(f'{rotulo}: informe o NSU do comprovante da maquininha.')
            elif nsu in nsus:
                erros.append(f'{rotulo}: o NSU {nsu} já está em outro cartão desta venda.')
            nsus.add(nsu)
            parcelas = None
            if forma == 'CARTAO':       # Débito é sempre à vista.
                try:
                    parcelas = int(b.get('parcelas') or 0)
                except (TypeError, ValueError):
                    parcelas = 0
                if not 1 <= parcelas <= 24:
                    erros.append(f'{rotulo}: informe em quantas parcelas (1 a 24).')
                    parcelas = None
            pg.update(nsu=nsu, parcelas=parcelas)
        saida.append(pg)
    pago = sum((pg['valor'] for pg in saida), Decimal('0'))
    if saida and len(saida) == len(brutos) and pago != total:
        erros.append(f'Os pagamentos somam {_brl(pago)} e a venda dá {_brl(total)} — '
                     f'{"falta" if pago < total else "sobra"} {_brl(abs(total - pago))}.')
    return saida


# Serviços em que o plano anterior pode ser um plano fora do portfólio.
TIPOS_COM_PLANO_FORA = ('REATIVACAO', 'MIGRACAO', 'TROCA_PLANO')
CLIENTE_SEM_PLANO = 'Cliente sem plano'


class VendaInvalida(Exception):
    def __init__(self, erros):
        super().__init__('; '.join(erros))
        self.erros = erros


def ler_produto(p, n, *, segmentacao_cliente, percentual, com_serial, imeis_da_venda, erros, ignorar_produtos=None,
                bundles=None):
    """Valida e calcula UM produto da tela (o dict do JSON). Devolve o item pronto ou None (erro em ``erros``).

    É a regra do lançamento — e a da inclusão de produto pela edição (vendas/edicao.py, 11/11/2026).
    ``ignorar_produtos``: ids de VendaProduto que a edição está removendo (o IMEI deles pode voltar).
    ``bundles``: ``bundles.ContextoBundle`` da venda — o item que pede bundle sai pelo preço da campanha
    (fechado: sem Vivo+), conferido contra os aparelhos da mesma venda.
    """
    from .models import ItemPreco, VendaProduto

    item = ItemPreco.objects.filter(pk=p.get('preco_id')).first() if str(p.get('preco_id') or '').isdigit() else None
    nome = (item.nome if item else str(p.get('nome') or '')).strip()
    if not nome:
        erros.append(f'Produto {n}: escolha o produto.')
        return None
    qtde = 1
    categoria = categoria_slv(item) if item else str(p.get('categoria_slv') or 'eletronico')
    serial = str(p.get('imei') or p.get('serial') or '').strip()[:120]
    # Prateleira infinita: o produto vem depois, ainda não há serial para informar. Se informar, vale a conferência.
    prateleira = bool(p.get('prateleira_infinita'))
    if categoria == 'aparelho':
        serial = so_digitos(serial)
        if prateleira and not serial:
            pass
        elif not imei_valido(serial):
            erros.append(f'{nome}: informe o IMEI do aparelho — 15 números (confira o dígito final) '
                         'ou marque Prateleira infinita.')
        elif serial in imeis_da_venda:
            erros.append(f'{nome}: o IMEI {serial} está repetido nesta venda (cada aparelho tem o seu).')
        else:
            imeis_da_venda[serial] = nome
            # Só as lançadas aqui: a mesma venda pode já ter vindo do Vivo GO, e isso não impede lançá-la.
            ja = (VendaProduto.objects.filter(serial=serial, categoria_slv='aparelho', venda__origem='PORTAL')
                  .exclude(pk__in=ignorar_produtos or ()).select_related('venda').first())
            if ja:
                erros.append(f'{nome}: o IMEI {serial} já foi vendido na venda #{ja.venda_id} '
                             f'({timezone.localtime(ja.venda.data_venda):%d/%m/%Y}).')
    elif p.get('chip') or eh_chip(nome):
        # Sim Card 5g, da busca ou do "Vendeu CHIP" no serviço: o ICCID é obrigatório e cada chip sai uma vez só.
        serial = so_digitos(serial)
        prateleira = False
        if not iccid_valido(serial):
            erros.append(f'{nome}: informe o ICCID do chip — 19 ou 20 números começando por 89.')
        elif serial in imeis_da_venda:
            erros.append(f'{nome}: o ICCID {serial} está repetido nesta venda (cada chip tem o seu).')
        else:
            imeis_da_venda[serial] = nome
            ja = (VendaProduto.objects.filter(serial=serial, venda__origem='PORTAL').exclude(pk__in=ignorar_produtos or ())
                  .select_related('venda').first())
            if ja:
                erros.append(f'{nome}: o ICCID {serial} já foi vendido na venda #{ja.venda_id} '
                             f'({timezone.localtime(ja.venda.data_venda):%d/%m/%Y}).')
    elif not serial and not prateleira and exige_serial(item, com_serial):
        erros.append(f'{nome}: informe o serial do produto (está na caixa ou na etiqueta) '
                     'ou marque Prateleira infinita.')
    if item:
        sugerido, regra = preco_sugerido(item, segmentacao_cliente, p.get('grupamento') or '', p.get('condicao') or '')
    else:
        sugerido, regra = None, 'produto fora da tabela'
    campanha = None
    if isinstance(p.get('bundle'), dict) and bundles is not None:
        if item is None:
            erros.append(f'{nome}: o bundle vale só para produto da tabela.')
            return None
        valor_bundle, motivo, campanha = bundles.preco(item, p['bundle'])
        if valor_bundle is None:
            erros.append(f'{nome}: {motivo}.')
            return None
        sugerido, regra = valor_bundle, motivo
    rv = bool(p.get('renova_vini'))
    ra = bool(p.get('renova_alied'))
    ras = bool(p.get('renova_assurant'))
    rv_valor = dinheiro(p.get('renova_vini_valor')) or ZERO if rv else ZERO
    ra_valor = dinheiro(p.get('renova_alied_valor')) or ZERO if ra else ZERO
    ras_valor = dinheiro(p.get('renova_assurant_valor')) or ZERO if ras else ZERO
    ra_pedido = str(p.get('renova_alied_pedido') or '').strip()[:40] if ra else ''
    ras_pedido = str(p.get('renova_assurant_pedido') or '').strip()[:40] if ras else ''
    codigo = ''
    if rv:
        if not renova_existe(p.get('renova_codigo')):
            erros.append(f'{nome}: o Código do Renova Vini é obrigatório e precisa existir no portal (RN-000000).')
        codigo = renova_codigo(p.get('renova_codigo'))
        if rv_valor <= 0:
            erros.append(f'{nome}: informe o valor do Renova Vini.')
    if ra and ra_valor <= 0:
        erros.append(f'{nome}: informe o valor do Renova Alied.')
    if ra and not ra_pedido:
        erros.append(f'{nome}: informe o número do pedido do Renova Alied.')
    if ras and ras_valor <= 0:
        erros.append(f'{nome}: informe o valor do Renova Assurant.')
    informado = dinheiro(p.get('valor_sugerido'))
    if sugerido is None:
        if informado is None or informado <= 0:
            erros.append(f'{nome}: sem valor na tabela para este plano — informe o valor.')
            return None
        sugerido, regra = informado, f'{regra} (valor informado)'
    conta = calcular_item(sugerido, rv_valor, ra_valor, None if campanha else percentual, renova_assurant=ras_valor)
    final = conta['valor_calculado']
    editado = False
    if p.get('valor_final') not in (None, ''):
        digitado = dinheiro(p.get('valor_final'))
        if digitado is None:
            erros.append(f'{nome}: valor final inválido.')
            return None
        editado = digitado != final
        final = digitado
    if final <= 0:
        erros.append(f'{nome}: o valor final ficou zerado ou negativo — corrija o item.')
    return dict(
        item=item, nome=nome, qtde=qtde, sugerido=sugerido, regra=regra[:120], final=final, editado=editado,
        rv=rv, rv_valor=rv_valor, ra=ra, ra_valor=ra_valor, ra_pedido=ra_pedido,
        ras=ras, ras_valor=ras_valor, ras_pedido=ras_pedido, codigo=codigo, conta=conta,
        prateleira=prateleira, serial=serial, categoria=categoria, desconto_pix=ZERO,
        sku_cor=sku_e_cor(item, p.get('sku')), bundle=campanha)


def criar_produto(venda, i, usuario, plano_anterior_nome=''):
    """Grava o item de ``ler_produto`` na venda (lançamento e inclusão pela edição)."""
    from .models import VendaProduto
    item = i['item']
    return VendaProduto.objects.create(
        venda=venda, preco=item, nome_produto=i['nome'][:200], qtde=i['qtde'], serial=i['serial'],
        categoria=(item.categoria if item else '')[:120], tipo_produto=i['categoria'],
        sku=i['sku_cor'][0][:60], cor=i['sku_cor'][1][:60],
        plano=(plano_anterior_nome or '')[:200],
        categoria_slv=i['categoria'], prateleira_infinita=i['prateleira'], valor_sugerido=i['sugerido'],
        regra_preco=i['regra'], renova_vini=i['rv'], renova_vini_valor=i['rv_valor'], renova_codigo=i['codigo'],
        renova_alied=i['ra'], renova_alied_valor=i['ra_valor'], renova_alied_pedido=i['ra_pedido'],
        renova_assurant=i['ras'], renova_assurant_valor=i['ras_valor'], renova_assurant_pedido=i['ras_pedido'],
        desconto_vivo_mais=i['conta']['desconto_vivo_mais'], desconto_pix=i['desconto_pix'],
        valor_calculado=i['conta']['valor_calculado'],
        valor_venda=i['final'], valor_editado=i['editado'], editado_por=usuario if i['editado'] else None,
        bundle=i.get('bundle'))


def ler_data_instalacao(valor, rotulo, erros, obrigatoria=True, desde=None):
    """O dia da instalação da fibra (AAAA-MM-DD) ou None, com o erro em ``erros``.

    ``desde``: a partir de que dia vale (hoje no lançamento; o dia da venda na edição).
    """
    texto = str(valor or '').strip()
    if not texto:
        if obrigatoria:
            erros.append(f'{rotulo}: alta de fibra — informe o dia da instalação.')
        return None
    try:
        dia = date.fromisoformat(texto[:10])
    except ValueError:
        erros.append(f'{rotulo}: dia da instalação inválido.')
        return None
    desde = desde or timezone.localdate()
    if hasattr(desde, 'hour'):
        desde = timezone.localdate(desde) if timezone.is_aware(desde) else desde.date()
    if dia < desde:
        erros.append(f'{rotulo}: o dia da instalação não pode ser antes de {desde:%d/%m/%Y}.')
        return None
    if dia > timezone.localdate() + timedelta(days=366):
        erros.append(f'{rotulo}: confira o ano do dia da instalação ({dia:%d/%m/%Y}).')
        return None
    return dia


def registrar_venda(dados, usuario, loja, vendedor=None, exige_instalacao=True):
    """Valida e grava a venda inteira (cliente, produtos, serviços). Tudo ou nada.

    ``dados`` é o JSON da tela. Erros vão juntos em ``VendaInvalida`` — o
    vendedor vê tudo que falta de uma vez, não um erro por envio.
    ``exige_instalacao=False``: o app já publicado, que ainda não tem o campo do dia da instalação.
    """
    from .models import (ConfiguracaoVendas, ItemPreco, PagamentoVenda, Plano, PlanoForaPortfolio, ServicoAdicional, Venda,
                         VendaProduto, VendaServico)

    erros = []
    vendedor = vendedor or usuario
    if loja is None:
        erros.append('Seu usuário não tem PDV vinculado: procure o administrador do portal.')

    # Cliente
    c = dados.get('cliente') or {}
    cpf = so_digitos(c.get('cpf'))
    if not documento_valido(cpf):
        erros.append('CPF/CNPJ do cliente inválido.')
    elif not str(c.get('nome') or '').strip():
        erros.append('Informe o nome do cliente.')
    telefone = so_digitos(c.get('telefone'))

    produtos = [p for p in (dados.get('produtos') or []) if isinstance(p, dict)]
    servicos = [s for s in (dados.get('servicos') or []) if isinstance(s, dict)]
    if not produtos and not servicos:
        erros.append('Adicione ao menos um produto ou serviço.')

    vivo_mais = bool(dados.get('vivo_mais')) and bool(produtos)
    percentual = ConfiguracaoVendas.atual().vivo_mais_percentual if vivo_mais else None

    # Plano anterior ([Início da venda.RF005])
    pa = dados.get('plano_anterior') or {}
    plano_anterior = Plano.objects.filter(pk=pa.get('id')).first() if str(pa.get('id') or '').isdigit() else None
    valor_anterior = dinheiro(pa.get('valor'))
    if valor_anterior is None and plano_anterior:
        valor_anterior = plano_anterior.valor
    segmentacao_cliente = (plano_anterior.segmentacao if plano_anterior else (pa.get('segmentacao') or ''))

    # Produtos — um item por peça: cada aparelho tem o seu IMEI, então não existe "quantidade".
    itens_produto = []
    imeis_da_venda = {}
    com_serial = categorias_com_serial()
    contexto_bundle = None
    if any(isinstance(p.get('bundle'), dict) for p in produtos):
        from .bundles import ContextoBundle
        ids = [int(p['preco_id']) for p in produtos if not isinstance(p.get('bundle'), dict)
               and str(p.get('preco_id') or '').isdigit()]
        por_id = ItemPreco.objects.in_bulk(ids)
        # Um aparelho por linha da tela (cada um libera um acessório de cada oferta).
        contexto_bundle = ContextoBundle([por_id.get(i) for i in ids])
    for n, p in enumerate(produtos, start=1):
        i = ler_produto(p, n, segmentacao_cliente=segmentacao_cliente, percentual=percentual, com_serial=com_serial,
                        imeis_da_venda=imeis_da_venda, erros=erros, bundles=contexto_bundle)
        if i is not None:
            itens_produto.append(i)

    # Pagamento ([Venda de produtos.RF004]) — só faz sentido com produto, e fecha com o total dos produtos.
    desconto_pix = aplicar_desconto_pix(dados, itens_produto, erros) if produtos else ZERO
    pagamentos = ler_pagamentos(dados, sum((i['final'] * i['qtde'] for i in itens_produto), Decimal('0')),
                                erros) if produtos else []
    formas = {pg['forma'] for pg in pagamentos}
    forma = (formas.pop() if len(formas) == 1 else 'MISTO') if pagamentos else ''
    cartao = next((pg for pg in pagamentos if pg['forma'] in FORMAS_COM_NSU), None)
    nsu, parcelas = (cartao['nsu'], cartao['parcelas']) if cartao else ('', None)

    # Serviços
    itens_servico = []
    tipos = dict(VendaServico.TIPOS)
    linhas_cliente = [so_digitos(x) for x in (dados.get('linhas') or []) if so_digitos(x)]
    if servicos and not linhas_cliente:
        erros.append('Informe a linha do cliente para o serviço.')
    for linha in linhas_cliente:
        if not numero_fake(linha) and not telefone_valido(linha):
            erros.append(f'Linha {linha}: use DDD + número.')
    fake = any(numero_fake(x) for x in linhas_cliente) or (bool(telefone) and numero_fake(telefone))
    for n, s in enumerate(servicos, start=1):
        tipo = s.get('tipo') or ''
        if tipo not in tipos:
            erros.append(f'Serviço {n}: escolha o tipo de serviço.')
            continue
        rotulo = tipos[tipo]
        reg = dict(tipo=tipo, rotulo=rotulo, plano=None, plano_anterior=None, segmentacao='', valor_anterior=None,
                   adicional=None, serial='', novo_titular_cpf='', novo_titular_nome='', numero_novo='',
                   ativacao=False, valor=ZERO, fora=None, sem_plano=False, portabilidade=False, operadora='',
                   numero_ordem='', data_instalacao=None)
        if tipo in ('ALTA', 'REATIVACAO', 'TROCA_PLANO', 'MIGRACAO', 'TROCA_SIMCARD', 'TROCA_TITULARIDADE'):
            plano = Plano.objects.filter(pk=s.get('plano_id')).first() if str(s.get('plano_id') or '').isdigit() else None
            if plano is None:
                erros.append(f'{rotulo}: escolha a segmentação e o plano.')
            elif tipo == 'REATIVACAO' and plano.segmentacao not in ('POS', 'CONTROLE'):
                erros.append('Reativação: só Pós ou Controle.')
            elif not plano.ativo:
                erros.append(f'{rotulo}: o plano {plano.nome} está inativo.')
            reg.update(plano=plano, segmentacao=plano.segmentacao if plano else '', valor=plano.valor if plano else ZERO)
            if plano is not None and plano.segmentacao == 'FIBRA':
                # Fibra: o número da ordem é obrigatório (10/11/2026).
                ordem = re.sub(r'\s+', '', str(s.get('numero_ordem') or ''))[:40]
                if not ordem:
                    erros.append(f'{rotulo}: venda de fibra — informe o número da ordem.')
                elif not re.fullmatch(r'[0-9A-Za-z./-]{4,40}', ordem):
                    erros.append(f'{rotulo}: número da ordem inválido (use só letras e números).')
                reg['numero_ordem'] = ordem
                if tipo == 'ALTA':
                    reg['data_instalacao'] = ler_data_instalacao(
                        s.get('data_instalacao'), rotulo, erros, obrigatoria=exige_instalacao)
        # Plano que o cliente tem e a Vivo não vende mais: vale como plano anterior (27/10/2026).
        fora = (PlanoForaPortfolio.objects.filter(pk=s.get('plano_fora_id')).first()
                if tipo in TIPOS_COM_PLANO_FORA and str(s.get('plano_fora_id') or '').isdigit() else None)
        # "Cliente sem Plano" (03/11/2026): não tinha plano antes; o delta é o valor inteiro do plano novo.
        sem_plano = tipo in TIPOS_COM_PLANO_FORA and bool(s.get('sem_plano'))
        if tipo in TIPOS_COM_PLANO_FORA and s.get('plano_fora_id') and fora is None and not sem_plano:
            erros.append(f'{rotulo}: o plano fora do portfólio escolhido não existe mais — escolha de novo.')
        if sem_plano:
            reg.update(sem_plano=True, fora=None, plano_anterior=None, valor_anterior=ZERO)
        elif fora is not None:
            reg.update(fora=fora, plano_anterior=None, valor_anterior=fora.valor)
        elif tipo in ('TROCA_PLANO', 'MIGRACAO'):
            anterior = (Plano.objects.filter(pk=s.get('plano_anterior_id')).first()
                        if str(s.get('plano_anterior_id') or '').isdigit() else None) or plano_anterior
            if anterior is None and valor_anterior is None:
                erros.append(f'{rotulo}: informe o plano anterior do cliente.')
            reg.update(plano_anterior=anterior,
                       valor_anterior=(anterior.valor if anterior and anterior != plano_anterior else valor_anterior))
        elif tipo in ('ALTA', 'REATIVACAO'):
            reg.update(plano_anterior=plano_anterior, valor_anterior=valor_anterior)
        if tipo == 'TROCA_SIMCARD':
            serial = so_digitos(s.get('serial'))
            # [Apêndice A, item 9] O estoque de SimCard da loja ainda não está no portal:
            # confere o formato do ICCID (19–20 dígitos, começando por 89).
            if not iccid_valido(serial):
                erros.append('Troca de SimCard: informe o serial (ICCID) do SimCard — 19 ou 20 números começando por 89.')
            reg['serial'] = serial
        if tipo in ('SEGURO', 'SVA'):
            adicional = (ServicoAdicional.objects.filter(pk=s.get('servico_adicional_id'), tipo=tipo, ativo=True).first()
                         if str(s.get('servico_adicional_id') or '').isdigit() else None)
            if adicional is None:
                erros.append(f'{rotulo}: escolha o serviço contratado.')
            if not s.get('ativacao_confirmada'):
                erros.append(f'{rotulo}: confirme que o serviço foi ativado antes de concluir.')
            reg.update(adicional=adicional, ativacao=bool(s.get('ativacao_confirmada')),
                       valor=adicional.valor if adicional else ZERO)
        if tipo == 'TROCA_TITULARIDADE':
            novo = so_digitos(s.get('novo_titular_cpf'))
            if not cpf_valido(novo):
                erros.append('Troca de titularidade: CPF do novo titular inválido.')
            elif novo == cpf:
                erros.append('Troca de titularidade: o novo titular é o próprio cliente.')
            if not str(s.get('novo_titular_nome') or '').strip():
                erros.append('Troca de titularidade: informe o nome do novo titular.')
            reg.update(novo_titular_cpf=novo, novo_titular_nome=str(s.get('novo_titular_nome') or '').strip()[:200])
        if tipo == 'ALTA' and s.get('portabilidade'):
            # Alta por portabilidade: a operadora de onde o número veio é obrigatória (09/11/2026).
            operadora = str(s.get('operadora_origem') or '').strip().upper()
            if operadora not in dict(VendaServico.OPERADORAS):
                erros.append('Alta: é portabilidade — escolha a operadora de origem (Claro, Oi, Tim ou Outros).')
            reg.update(portabilidade=True, operadora=operadora if operadora in dict(VendaServico.OPERADORAS) else '')
        if tipo == 'TROCA_NUMERO':
            novo = so_digitos(s.get('numero_novo'))
            if not telefone_valido(novo):
                erros.append('Troca de número: o número novo precisa de DDD + número.')
            elif linhas_cliente and novo == linhas_cliente[0]:
                erros.append('Troca de número: o número novo é igual ao atual.')
            reg['numero_novo'] = novo
        reg['delta'] = delta(reg['valor'], reg['valor_anterior']) if reg['plano'] else None
        itens_servico.append(reg)

    if erros:
        raise VendaInvalida(erros)

    with transaction.atomic():
        cliente, _criado, _ = salvar_cliente(cpf, {k: c.get(k) for k in [*dict(CAMPOS_CLIENTE), 'endereco_base'] if k in c},
                                             usuario, pdv=loja.name if loja else '')
        venda = Venda.objects.create(
            loja=loja, pdv_nome=loja.name if loja else '', vendedor=vendedor, created_by=usuario,
            data_venda=timezone.now(), cliente=cliente, cliente_nome=cliente.nome, cliente_cpf=formatar_cpf(cpf),
            cliente_telefone=cliente.telefone,
            tipo_venda=' + '.join(x for x in ('Produto' if itens_produto else '', 'Serviço' if itens_servico else '') if x),
            forma_pagamento=forma, desconto_pix=desconto_pix, vivo_mais=vivo_mais, vivo_mais_percentual=percentual,
            nsu=nsu, parcelas=parcelas,
            plano_anterior=plano_anterior, plano_anterior_nome=(plano_anterior.nome if plano_anterior else str(pa.get('nome') or ''))[:200],
            segmentacao_anterior=segmentacao_cliente[:10], valor_anterior=valor_anterior, numero_fake=fake,
            observacao=str(dados.get('observacao') or '').strip()[:2000],
        )
        for n, pg in enumerate(pagamentos, start=1):
            PagamentoVenda.objects.create(venda=venda, ordem=n, **pg)
        for i in itens_produto:
            item = i['item']
            criar_produto(venda, i, usuario, plano_anterior.nome if plano_anterior else '')
        ultimo_plano = None
        for s in itens_servico:
            VendaServico.objects.create(
                venda=venda, servico=s['rotulo'], tipo_servico=s['tipo'], segmentacao=s['segmentacao'],
                plano=s['plano'], plano_novo=(s['plano'].nome if s['plano'] else (s['adicional'].nome if s['adicional'] else ''))[:200],
                tipo_plano=s['segmentacao'], plano_anterior=s['plano_anterior'],
                plano_anterior_nome=(CLIENTE_SEM_PLANO if s['sem_plano'] else s['fora'].nome if s['fora']
                                     else (s['plano_anterior'].nome if s['plano_anterior'] else venda.plano_anterior_nome))[:200],
                plano_anterior_fora=s['fora'],
                valor_anterior=s['valor_anterior'], valor_plano=s['valor'], delta=s['delta'],
                linhas=linhas_cliente, numero_acesso=(linhas_cliente[0] if linhas_cliente else '')[:40],
                numero_fake=fake, serial_simcard=s['serial'], servico_adicional=s['adicional'],
                ativacao_confirmada=s['ativacao'], novo_titular_cpf=s['novo_titular_cpf'],
                novo_titular_nome=s['novo_titular_nome'],
                numero_anterior=(linhas_cliente[0] if s['tipo'] == 'TROCA_NUMERO' and linhas_cliente else ''),
                numero_novo=s['numero_novo'], portabilidade=s['portabilidade'],
                operadora_origem=s['operadora'], numero_ordem=s['numero_ordem'],
                data_instalacao=s['data_instalacao'])
            if s['plano'] and s['tipo'] != 'TROCA_TITULARIDADE':
                ultimo_plano = s['plano']
            if s['tipo'] == 'TROCA_NUMERO':
                # [Venda de serviços.RF010] cadastro atualizado, mantendo o histórico.
                salvar_cliente(cpf, {'telefone': s['numero_novo']}, usuario, pdv=venda.pdv_nome)
        if ultimo_plano:
            cliente.plano, cliente.plano_nome = ultimo_plano, ultimo_plano.nome
            cliente.segmentacao, cliente.valor_pago = ultimo_plano.segmentacao, ultimo_plano.valor
            cliente.save(update_fields=['plano', 'plano_nome', 'segmentacao', 'valor_pago', 'atualizado_em'])
    return venda
