"""IMEI errado: a venda do SAP e a do Vivo GO que são a mesma, com o serial digitado errado (15/12/2026).

Pedido: "ele não tá identificando certo o IMEI errado, ele precisa fazer todas as verificações de nome,
SKU, faturamento e etc. pra definir se é o provável produto e jogar como IMEI errado e não como
'lançada no SAP e não no Vivo GO'".

Por que escapava (medido nos dados de 01/06 a 14/12/2026):
- O serial errado EXISTE no SAP (é de outro aparelho da loja): o Vivo GO "acha" o serial, o item sai como
  "encontrado" e a venda certa do SAP sobra sozinha como "não encontrada no Vivo GO". Só olhar as sobras
  dos dois lados não via isso — aqui entram também os itens do Vivo GO casados com a nota de OUTRO cliente.
- O nome/SKU não ajudava quando o cadastro é outro (carregador Apple 22019815 no Vivo GO, 22022526 no SAP;
  o mesmo Galaxy em outra cor). A equivalência é aprendida das vendas que bateram pelo serial.
- A distância de 3 dias valia até com o mesmo CPF e o serial a um dígito.
- E o contrário: "2 de 3 indícios" da query bastava para sumir com a venda sem nenhum item do Vivo GO que a
  explicasse (o cliente comprou uma TV no mesmo dia e o chip não lançado sumia da lista).

O cruzamento é um para um: cada item do Vivo GO explica uma venda do SAP, a prova mais forte primeiro. Cada
par diz por que casou. Prova fraca (mesmo produto e valor na loja com outro cliente e outro candidato, ou o
mesmo cliente e valor com outro produto) não casa: a linha continua na lista dela com o aviso para conferir.
Quando dois seriais vizinhos servem igualmente (chips da mesma cartela), um só vira IMEI errado, marcado para
conferir qual é, e o outro continua na lista dele, avisado: nenhuma venda some.
"""
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

from .models import (CHAVE_CONFERIR_IMEI, CHAVE_IMEI, MARCA_POSSIVEL_SERIAL, TIPO_NAO_ENCONTRADA_NO_VIVOGO,
                     TIPO_NAO_LANCADA_NO_SAP, TIPOS_SERIAL, chave_de)
from .permissions import normalizar_loja

# Até quantos dias entre a venda no Vivo GO e a do SAP o par ainda é a mesma venda.
DIAS_DO_PAR = 3
# Com o mesmo CPF e o serial a um ou dois dígitos não há dúvida: só mudou o dia do lançamento.
DIAS_COM_CPF_E_SERIAL = 45
# Serial com dígito a mais ou a menos não existe no estoque (todos os da peça têm o mesmo tamanho).
DIAS_SERIAL_IMPOSSIVEL = 30
DIAS_COM_CPF_PRODUTO_E_VALOR = 7
SERIAL_PARECIDO = 0.7
DIGITOS_DO_SERIAL = 2
SERIAL_MINIMO = 12          # serial curto demais (código interno, "1") não prova nada
UM_REAL = Decimal('1.00')

# O item do Vivo GO e a venda do SAP, de onde cada um veio.
SOBRA = 'sobra'             # está na auditoria como "não encontrada" do outro lado
DE_OUTRO = 'de outro'       # o serial bateu, mas com a nota/venda de outro cliente
REPETIDA = 'repetida'       # a mesma unidade já foi lançada certo, para o mesmo cliente
NA_TELA = 'na tela'         # a venda do SAP já está na lista como serial errado


def texto(valor):
    return '' if valor is None else str(valor).strip()


def so_letras_e_numeros(valor):
    return re.sub(r'[^0-9A-Z]', '', texto(valor).upper())


def so_digitos(valor):
    return re.sub(r'\D', '', texto(valor))


def _data(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    for formato in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(texto(valor)[:10], formato).date()
        except ValueError:
            continue
    return None


def _valor(valor):
    try:
        return Decimal(str(valor)) if valor not in (None, '') else None
    except (InvalidOperation, ValueError):
        return None


def serial_limpo(valor):
    """O serial sem o que o leitor põe ou tira: o "S" do código de barras da Apple e zeros na frente."""
    serial = so_letras_e_numeros(valor)
    if serial.startswith('S') and not serial[1:].isdigit():
        serial = serial[1:]
    return serial.lstrip('0')


def distancia_ate(a, b, limite):
    """Distância entre ``a`` e ``b`` (trocado, faltando, sobrando ou dois vizinhos invertidos), ou ``limite + 1``."""
    if abs(len(a) - len(b)) > limite:
        return limite + 1
    antes, anterior = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            atual[j] = min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + (ca != cb))
            if antes is not None and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                atual[j] = min(atual[j], antes[j - 2] + 1)
        if min(atual) > limite:
            return limite + 1
        antes, anterior = anterior, atual
    return min(anterior[-1], limite + 1)


class Peca:
    """Um item do Vivo GO ou uma venda do SAP, com o que se compara."""

    __slots__ = ('origem', 'linha', 'dia', 'loja', 'cpf', 'codigo', 'nome', 'serial', 'mostrar', 'chip',
                 'valor', 'vendedor', 'venda', 'nota')

    def __init__(self, origem, linha=None, dia=None, loja='', cpf='', codigo='', nome='', serial='', valor=None,
                 vendedor='', venda='', nota='', tipo=''):
        self.origem, self.linha = origem, linha
        self.dia, self.loja, self.cpf = _data(dia), normalizar_loja(loja), so_digitos(cpf).lstrip('0')
        self.codigo, self.nome = so_letras_e_numeros(codigo), texto(nome)
        self.mostrar, self.serial = texto(serial), serial_limpo(serial)
        # Todo chip começa com 8955.
        self.chip = self.serial.startswith('8955') or 'SIM CARD' in f'{texto(tipo)} {self.nome}'.upper()
        self.valor, self.vendedor = _valor(valor), ' '.join(texto(vendedor).upper().split())
        self.venda, self.nota = texto(venda), texto(nota)


class Catalogo:
    """Que material do SAP é cada produto do Vivo GO, aprendido das vendas em que o serial bateu."""

    def __init__(self, itens=()):
        vezes = Counter()
        for item in itens:
            if texto(item.get('STATUS_LOCALIZACAO')) != 'ENCONTRADO' or not _mesmo_cliente(item):
                continue
            material = so_letras_e_numeros(item.get('COD_MATERIAL_SAP'))
            if material:
                vezes.update(((chave, material) for chave in self._chaves(item.get('NOME_COMERCIAL_PRODUTO'),
                                                                          item.get('SKU'))))
        self.materiais = defaultdict(set)
        for (chave, material), n in vezes.items():
            if n >= 2:                                # uma vez só pode ser justamente um serial errado
                self.materiais[chave].add(material)

    @staticmethod
    def _chaves(nome, sku):
        nome, sku = ' '.join(texto(nome).upper().split()), so_letras_e_numeros(sku)
        return [c for c in (nome and ('nome', nome), sku and ('sku', sku)) if c]

    def compara(self, vg, sap):
        """'mesmo SKU', 'mesmo produto (nome)', 'outro' (o produto é conhecido e não é esse) ou ''."""
        if vg.codigo and vg.codigo == sap.codigo:
            return 'mesmo SKU'
        chaves = self._chaves(vg.nome, vg.codigo)
        if any(sap.codigo in self.materiais.get(c, ()) for c in chaves):
            return 'mesmo produto (nome)'
        conhecido = any(self.materiais.get(c) for c in chaves)
        # Galaxy TGSA609B2000 × TGSA609C4000: o mesmo aparelho em outra cor.
        if re.match(r'TGSA\d{3}', vg.codigo) and vg.codigo[:7] == sap.codigo[:7]:
            return 'mesmo produto (nome)'
        return 'outro' if conhecido or (vg.codigo and sap.codigo and vg.codigo[:4] != sap.codigo[:4]) else ''


def _mesmo_cliente(item):
    a, b = so_digitos(item.get('CPF_VIVOGO_NORMALIZADO')).lstrip('0'), so_digitos(item.get('CPF_SAP_NORMALIZADO')).lstrip('0')
    return bool(a) and a == b


def _proximo(a, b, quanto):
    return a is not None and b is not None and a > 0 and b > 0 and abs(a - b) <= quanto


def provar(vg, sap, catalogo):
    """``(força, motivo, certeza)`` — certeza False é só para conferir; força 0 é "não é a mesma venda"."""
    nada = (0, '', False)
    if not vg.dia or not sap.dia or vg.chip != sap.chip:
        return nada
    dias = abs((vg.dia - sap.dia).days)
    if dias > DIAS_COM_CPF_E_SERIAL:
        return nada
    cpf, loja = bool(vg.cpf) and vg.cpf == sap.cpf, bool(vg.loja) and vg.loja == sap.loja
    if not cpf and not loja:
        return nada
    digitos = DIGITOS_DO_SERIAL + 1
    if min(len(vg.serial), len(sap.serial)) >= SERIAL_MINIMO - 1:
        digitos = distancia_ate(vg.serial, sap.serial, DIGITOS_DO_SERIAL)
    quase_igual = digitos <= DIGITOS_DO_SERIAL
    if not quase_igual and dias > DIAS_COM_CPF_PRODUTO_E_VALOR:
        return nada
    produto = 'chip × chip' if vg.chip else catalogo.compara(vg, sap)
    mesmo_produto = produto not in ('', 'outro')
    mesmo_valor = _proximo(vg.valor, sap.valor, UM_REAL)
    vendedores = bool(vg.vendedor and sap.vendedor)
    mesmo_vendedor = vendedores and vg.vendedor == sap.vendedor
    parecido = SequenceMatcher(None, vg.serial, sap.serial).ratio() if vg.serial and sap.serial else 0.0

    razoes = ['mesmo CPF'] if cpf else []
    if mesmo_produto:
        razoes.append(produto)
    if quase_igual:
        razoes.append(f'serial a {digitos} dígito{"s" if digitos > 1 else ""} de diferença' if digitos
                      else 'mesmo serial, escrito de outro jeito')
    elif parecido >= SERIAL_PARECIDO and not vg.chip:
        razoes.append(f'serial {round(parecido * 100)}% parecido')
    if mesmo_valor and not vg.chip:
        razoes.append('mesmo valor')
    if loja:
        razoes.append('mesma loja')
    if mesmo_vendedor:
        razoes.append('mesmo vendedor')
    razoes.append('mesmo dia' if not dias else f'{dias} dia{"s" if dias > 1 else ""} de diferença')
    motivo = ', '.join(razoes)
    # Desempate dentro da mesma prova: serial mais parecido, mesmo valor, loja, vendedor e dia mais perto.
    ajuste = parecido * 4 + mesmo_valor * 2 + loja + mesmo_vendedor - dias * 0.2

    if quase_igual and cpf:
        return 100 - digitos * 4 + ajuste, motivo, True
    if sap.origem in (REPETIDA, NA_TELA):
        return nada                                   # a unidade já tem a venda dela: só o serial quase igual explica
    perto = dias <= DIAS_DO_PAR
    if quase_igual and loja:
        if len(vg.serial) != len(sap.serial) and dias <= DIAS_SERIAL_IMPOSSIVEL and produto != 'outro':
            return 84 - digitos * 4 + ajuste, motivo, True
        if perto:
            return 80 - digitos * 4 + ajuste, motivo, produto != 'outro'
    if cpf and mesmo_produto and (perto or (mesmo_valor and not vg.chip)):
        return 60 + ajuste, motivo, True
    if cpf and perto and produto != 'outro' and (parecido >= SERIAL_PARECIDO or mesmo_valor):
        return 45 + ajuste, motivo, True
    if cpf and perto and mesmo_valor:
        return 30 + ajuste, motivo + ', mas o produto é outro', False
    # Sem o CPF, só produto + valor + loja + dia: pode ser a venda de outro cliente.
    if not cpf and loja and mesmo_produto and not vg.chip and mesmo_valor and dias <= 1:
        return 20 + ajuste, motivo, not vendedores or mesmo_vendedor
    return nada


def _brl(valor):
    return f'R$ {valor:,.2f}'.replace(',', 'x').replace('.', ',').replace('x', '.') if valor is not None else '—'


def _do_vivogo(p):
    return (f'NO VIVO GO: VENDA {p.venda or "—"} | {p.nome or "—"} | SERIAL VIVO GO = {p.mostrar or "—"} | '
            f'{_brl(p.valor)} | {p.dia:%d/%m/%Y}')


def _do_sap(p):
    return (f'NO SAP: {p.nome or "—"} | SERIAL SAP = {p.mostrar or "—"} | NF {p.nota or "—"} | '
            f'{_brl(p.valor)} | {p.dia:%d/%m/%Y}')


# Abaixo disto a prova não tem CPF nem serial: só vale se não houver outro candidato.
FORCA_SOZINHA = 40
# Sem o CPF, dois seriais vizinhos (chip da mesma cartela) podem servir igualmente: com diferença de força
# menor que esta não dá para garantir qual é, e o par sai marcado para a loja conferir.
EMPATE = 0.75


def _parear(vgs, saps, catalogo):
    """Pares um para um, a prova mais forte primeiro.

    Devolve ``(pares, conferir)``: ``(motivo, vg, sap, duvida)`` do que casou e ``(motivo, vg, sap)`` do que não.
    """
    por_cpf, por_loja = defaultdict(list), defaultdict(list)
    for sap in saps:
        if sap.cpf:
            por_cpf[sap.cpf].append(sap)
        if sap.origem == SOBRA:                        # sem o CPF, só a sobra com a sobra
            por_loja[sap.loja].append(sap)
    candidatos = []
    for vg in vgs:
        vistos = {id(s): s for s in por_cpf.get(vg.cpf, ())} if vg.cpf else {}
        if vg.origem == SOBRA:
            vistos.update((id(s), s) for s in por_loja.get(vg.loja, ()))
        for sap in vistos.values():
            if vg.origem != SOBRA and sap.origem != SOBRA:
                continue                               # sem linha em lista nenhuma: não há o que explicar
            if vg.venda and sap.venda and vg.venda == sap.venda and sap.origem == DE_OUTRO:
                continue
            forca, motivo, certeza = provar(vg, sap, catalogo)
            if forca:
                candidatos.append((forca, motivo, certeza, vg, sap))
    candidatos.sort(key=lambda c: c[0], reverse=True)

    usados, certos, fracos = set(), [], []
    for candidato in candidatos:
        forca, motivo, certeza, vg, sap = candidato
        if id(vg) in usados or id(sap) in usados:
            continue
        if not certeza or forca < FORCA_SOZINHA:
            fracos.append((motivo, certeza, vg, sap))
            continue
        usados.update((id(vg), id(sap)))
        certos.append(candidato)

    # O par sem CPF que tinha outro candidato tão bom quanto, e que ficou sem par: a tela diz os dois.
    por_peca = defaultdict(list)
    for candidato in candidatos:
        por_peca[id(candidato[3])].append(candidato)
        por_peca[id(candidato[4])].append(candidato)
    pares, conferir = [], []
    for forca, motivo, _certeza, vg, sap in certos:
        duvidas = []
        if not vg.cpf or vg.cpf != sap.cpf:
            for peca, lado in ((vg, 4), (sap, 3)):
                for outro in por_peca[id(peca)]:
                    rival = outro[lado]
                    if id(rival) not in usados and outro[2] and forca - outro[0] < EMPATE:
                        duvidas.append(_do_sap(rival) if lado == 4 else _do_vivogo(rival))
                        conferir.append((f'{outro[1]}; pode ser esta, mas casou com '
                                         + (f'a NF {sap.nota or "—"}' if lado == 4 else f'a venda {vg.venda or "—"}'),
                                         outro[3], outro[4]))
        pares.append((motivo, vg, sap, '; '.join(duvidas[:3])))

    fracos = [f for f in fracos if id(f[2]) not in usados and id(f[3]) not in usados]
    vezes = Counter()
    for _m, _c, vg, sap in fracos:
        vezes.update((id(vg), id(sap)))
    for motivo, certeza, vg, sap in fracos:
        if certeza and vezes[id(vg)] == 1 and vezes[id(sap)] == 1:
            pares.append((motivo + ', único candidato', vg, sap, ''))
        else:
            conferir.append((motivo, vg, sap))
    return pares, conferir


def _pecas(brutas, itens_vivogo, notas_sap):
    """As peças dos dois lados que ainda precisam de par."""
    notas = {}
    for nota in notas_sap:                             # a carga mais nova vem depois e vale
        serial = so_letras_e_numeros(nota.get('hexadecimal'))
        if serial:
            notas[(serial, texto(nota.get('num_fat')))] = nota
    vgs, saps, na_auditoria, vistas = [], [], {}, set()
    for bruta in brutas:
        tipo = texto(bruta.get('TIPO_ERRO'))
        if tipo in (TIPO_NAO_LANCADA_NO_SAP, TIPO_NAO_ENCONTRADA_NO_VIVOGO):
            chave = chave_de(bruta)                    # repetida na view é uma linha só no espelho
            if chave in vistas:
                continue
            vistas.add(chave)
        if tipo == TIPO_NAO_LANCADA_NO_SAP:
            vgs.append(Peca(SOBRA, bruta, bruta.get('DATA_VENDA'), bruta.get('PDV'), bruta.get('DOCUMENTO_VIVOGO'),
                            bruta.get('SKU_VIVOGO'), bruta.get('PRODUTO_VIVOGO'), bruta.get('SERIAL_VIVOGO'),
                            bruta.get('VALOR_VIVO_GO'), bruta.get('VENDEDOR'), bruta.get('ID_VENDA'),
                            tipo=bruta.get('TIPO_PRODUTO')))
            continue
        chave = (so_letras_e_numeros(bruta.get('SERIAL_SAP')), texto(bruta.get('NUM_FAT_SAP')))
        if tipo in TIPOS_SERIAL:
            na_auditoria[chave] = bruta
        elif tipo == TIPO_NAO_ENCONTRADA_NO_VIVOGO:
            na_auditoria[chave] = bruta
            saps.append(Peca(SOBRA, bruta, bruta.get('DATA_VENDA') or bruta.get('DATA_FATURA_SAP'), bruta.get('PDV'),
                             bruta.get('DOCUMENTO_SAP'), bruta.get('COD_MATERIAL_SAP'), bruta.get('PRODUTO_SAP'),
                             bruta.get('SERIAL_SAP'), bruta.get('VALOR_SAP'),
                             (notas.get(chave) or {}).get('vendedor'), nota=bruta.get('NUM_FAT_SAP')))

    # O serial do item existe no SAP, mas na nota de outro cliente: o item e a nota seguem sem dono certo.
    donos = defaultdict(list)
    for item in itens_vivogo:
        if texto(item.get('STATUS_LOCALIZACAO')) != 'ENCONTRADO':
            continue
        donos[(so_letras_e_numeros(item.get('HEXADECIMAL_SAP')), texto(item.get('NUM_FAT_SAP')))].append(item)
        if not _mesmo_cliente(item):
            vgs.append(Peca(DE_OUTRO, None, item.get('DATA_VENDA'), item.get('PDV'), item.get('CPF_VIVOGO_NORMALIZADO'),
                            item.get('SKU'), item.get('NOME_COMERCIAL_PRODUTO'), item.get('IMEI_ORIGINAL'),
                            item.get('RECEITA_VIVOGO'), item.get('VENDEDOR'), item.get('ID_VENDA'),
                            tipo=item.get('TIPO_PRODUTO')))
    sobras_por_cpf = {p.cpf for p in vgs if p.origem == SOBRA and p.cpf}
    for (serial, num), nota in notas.items():
        cpf = so_digitos(nota.get('cnpj_cpf')).lstrip('0')
        linha = na_auditoria.get((serial, num))
        if cpf not in sobras_por_cpf or (linha is not None and texto(linha.get('TIPO_ERRO')) not in TIPOS_SERIAL):
            continue
        itens = donos.get((serial, num), ())
        if linha is not None:
            origem = NA_TELA
        elif any(_mesmo_cliente(i) for i in itens):
            origem = REPETIDA
        else:
            origem = DE_OUTRO
        saps.append(Peca(origem, linha, nota.get('dt_fatura'), '', cpf, nota.get('cod_mat'), nota.get('desc_material'),
                         nota.get('hexadecimal'), nota.get('vl_faturado'), nota.get('vendedor'),
                         venda=linha.get('ID_VENDA') if linha is not None else itens[0].get('ID_VENDA') if itens else '',
                         nota=num))
    return vgs, saps


def _ficha(motivo, vg, sap, duvida=''):
    """O par, para a tela mostrar os dois seriais e por que casou."""
    return {'serial_vivogo': vg.mostrar, 'serial_sap': sap.mostrar, 'venda': vg.venda, 'nota': sap.nota,
            'produto_vivogo': vg.nome, 'produto_sap': sap.nome,
            'valor_vivogo': str(vg.valor) if vg.valor is not None else '',
            'valor_sap': str(sap.valor) if sap.valor is not None else '',
            'data_vivogo': f'{vg.dia:%d/%m/%Y}', 'data_sap': f'{sap.dia:%d/%m/%Y}', 'motivo': motivo, 'duvida': duvida}


def marcar(brutas, itens_vivogo=(), notas_sap=()):
    """Marca nas linhas da auditoria o que é IMEI errado e o que é para conferir. Devolve a conta.

    ``itens_vivogo`` (todos os itens vendidos, ``mysql.ler_itens_vivogo``) e ``notas_sap`` (todas as vendas,
    ``mysql.ler_notas_sap``) são o que permite ver o serial que bateu com a venda errada. Sem eles o
    cruzamento fica só entre as sobras dos dois lados.

    Os dois lados levam ``MARCA_POSSIVEL_SERIAL``; ``CHAVE_IMEI`` (a ficha do par) vai só na linha que a tela
    mostra, para o par contar uma vez: a do SAP. A do Vivo GO aparece quando a venda do SAP não está na lista
    ou é de outra loja (cada loja vê só a dela).
    """
    for bruta in brutas:
        for chave in (MARCA_POSSIVEL_SERIAL, CHAVE_IMEI, CHAVE_CONFERIR_IMEI):
            bruta.pop(chave, None)
    vgs, saps = _pecas(brutas, itens_vivogo, notas_sap)
    pares, conferir = _parear(vgs, saps, Catalogo(itens_vivogo))
    for motivo, vg, sap, duvida in pares:
        if vg.origem == DE_OUTRO:
            motivo += '; o serial lançado no Vivo GO é de uma nota de outro cliente'
        elif sap.origem == REPETIDA or (sap.origem == NA_TELA and sap.venda != vg.venda):
            motivo += f'; a mesma unidade já está na venda {sap.venda or "—"} do Vivo GO'
        elif sap.origem == DE_OUTRO and sap.venda:
            motivo += f'; o serial da nota foi usado na venda {sap.venda}, de outro cliente'
        ficha = _ficha(motivo, vg, sap, duvida)
        if sap.origem == SOBRA:
            sap.linha[MARCA_POSSIVEL_SERIAL] = f'IMEI ERRADO ({motivo}) | {_do_vivogo(vg)}'
            sap.linha[CHAVE_IMEI] = ficha
        if vg.origem == SOBRA:
            vg.linha[MARCA_POSSIVEL_SERIAL] = f'IMEI ERRADO ({motivo}) | {_do_sap(sap)}'
            # Só sai da tela o item que já está nela pela linha do SAP: a do par ou a da própria venda.
            if not (sap.origem == SOBRA and sap.loja == vg.loja) and not (sap.origem == NA_TELA and sap.venda == vg.venda):
                vg.linha[CHAVE_IMEI] = ficha
    avisados = set()
    for motivo, vg, sap in conferir:                  # já vem do mais forte para o mais fraco
        for peca, outro in ((sap, _do_vivogo(vg)), (vg, _do_sap(sap))):
            if peca.origem == SOBRA and MARCA_POSSIVEL_SERIAL not in peca.linha and id(peca) not in avisados:
                avisados.add(id(peca))
                peca.linha[CHAVE_CONFERIR_IMEI] = f'{motivo} | {outro}'
    # A query da auditoria achou a venda no Vivo GO por 2 de 3 indícios (19/11/2026), mas nenhum item de lá a
    # explica: a linha fica na lista, com o que a query viu. Sozinhos, os indícios erram (o cliente comprou
    # outra coisa no dia; outro cliente levou a mesma película): 264 vendas saíam da lista só por eles.
    for bruta in brutas:
        if (texto(bruta.get('TIPO_ERRO')) == TIPO_NAO_ENCONTRADA_NO_VIVOGO and MARCA_POSSIVEL_SERIAL not in bruta
                and CHAVE_CONFERIR_IMEI not in bruta and texto(bruta.get('PONTUACAO_INDICIOS')) in ('2', '3')):
            avisados.add(id(bruta))
            bruta[CHAVE_CONFERIR_IMEI] = ('a auditoria do SAP achou 2 de 3 indícios '
                                          f'({texto(bruta.get("INDICIOS_LOCALIZACAO")) or "—"}), '
                                          'mas nenhum item do Vivo GO confirma')
    return {'pares': len(pares), 'conferir': len(avisados)}
