"""Leitor mínimo de planilhas: .xls antigo (BIFF8 dentro de OLE2) e .xlsx (openpyxl).

O venv não tem ``xlrd`` e não dá para instalar pacote, então o .xls é lido à mão:
só os **valores** das células (texto, número, booleano e o resultado guardado
das fórmulas), sem formatação. Datas chegam como número de série do Excel —
quem chama converte com :func:`data_do_excel`, olhando ``data_1904``.

Uso::

    abas = ler_planilha(arquivo.read())          # {nome da aba: [[valores], ...]}
    abas, data_1904 = ler_xls_completo(dados)    # só .xls, com o sistema de datas

Criado para a "Programação de Férias" exportada pelo Domínio (18/12/2026).
"""
import io
import struct
from datetime import date, datetime, timedelta

ASSINATURA_OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
ASSINATURA_ZIP = b'PK\x03\x04'


class PlanilhaInvalida(ValueError):
    """O arquivo não é uma planilha que este leitor entende."""


# ─── Datas ───────────────────────────────────────────────────────────────────

def data_do_excel(serial, data_1904=False):
    """Número de série do Excel → ``date`` (None se não for uma data plausível).

    Sistema 1900 (o padrão): 45658 = 01/01/2025. O "29/02/1900" que o Excel
    inventou só afeta seriais abaixo de 61, que nenhuma planilha de RH usa.
    """
    if isinstance(serial, bool) or not isinstance(serial, (int, float)):
        return None
    if not 0 < serial < 2958466:          # 31/12/9999
        return None
    base = date(1904, 1, 1) if data_1904 else date(1899, 12, 30)
    return base + timedelta(days=int(serial))


# ─── OLE2 (o "pacote" do .xls) ───────────────────────────────────────────────

def _ole_stream(dados, nome='Workbook'):
    if dados[:8] != ASSINATURA_OLE:
        raise PlanilhaInvalida('não é um .xls (OLE2)')
    if len(dados) < 512:
        raise PlanilhaInvalida('arquivo .xls truncado')
    ssz = 1 << struct.unpack_from('<H', dados, 30)[0]
    mssz = 1 << struct.unpack_from('<H', dados, 32)[0]
    n_fat, dir_ini = struct.unpack_from('<II', dados, 44)
    corte_mini = struct.unpack_from('<I', dados, 56)[0]
    mfat_ini, n_mfat = struct.unpack_from('<II', dados, 60)
    difat_ini, n_difat = struct.unpack_from('<II', dados, 68)

    def setor(i):
        # O cabeçalho ocupa um setor inteiro: 512 bytes na versão 3, 4096 na 4.
        return dados[(i + 1) * ssz: (i + 2) * ssz]

    difat = list(struct.unpack_from('<109I', dados, 76))
    s = difat_ini
    for _ in range(n_difat):
        if s >= 0xFFFFFFFA:
            break
        blk = setor(s)
        if len(blk) < ssz:
            break
        vals = struct.unpack('<%dI' % (ssz // 4), blk)
        difat += vals[:-1]
        s = vals[-1]
    fat = []
    for s in difat[:n_fat]:
        blk = setor(s)
        if len(blk) == ssz:
            fat += struct.unpack('<%dI' % (ssz // 4), blk)

    def cadeia(ini, tab, ler):
        out, s, vistos = [], ini, set()
        while s < 0xFFFFFFFA and s not in vistos and s < len(tab):
            vistos.add(s)
            out.append(ler(s))
            s = tab[s]
        return b''.join(out)

    diretorio = cadeia(dir_ini, fat, setor)
    entradas = []
    for i in range(len(diretorio) // 128):
        e = diretorio[i * 128:(i + 1) * 128]
        tam_nome = struct.unpack_from('<H', e, 64)[0]
        n = e[:max(tam_nome - 2, 0)].decode('utf-16-le', 'ignore')
        tipo = e[66]
        ini, tam = struct.unpack_from('<II', e, 116)
        entradas.append((n, tipo, ini, tam))
    raiz = next((e for e in entradas if e[1] == 5), None)
    alvo = next((e for e in entradas if e[0] in (nome, 'Book') and e[1] == 2), None)
    if not raiz or not alvo:
        raise PlanilhaInvalida('planilha sem a parte Workbook')
    _, _, ini, tam = alvo
    if tam >= corte_mini:
        return cadeia(ini, fat, setor)[:tam]
    mini = cadeia(raiz[2], fat, setor)
    mfat = []
    if n_mfat:
        bruto = cadeia(mfat_ini, fat, setor)
        mfat = list(struct.unpack('<%dI' % (len(bruto) // 4), bruto[:len(bruto) // 4 * 4]))
    return cadeia(ini, mfat, lambda i: mini[i * mssz:(i + 1) * mssz])[:tam]


# ─── BIFF8 ───────────────────────────────────────────────────────────────────

BOF, EOF, CONTINUE = 0x0809, 0x000A, 0x003C
BOUNDSHEET, SST, DATEMODE = 0x0085, 0x00FC, 0x0022
LABELSST, NUMBER, RK, MULRK = 0x00FD, 0x0203, 0x027E, 0x00BD
LABEL, RSTRING, FORMULA, STRING, BOOLERR = 0x0204, 0x00D6, 0x0006, 0x0207, 0x0205
SHRFMLA, ARRAY, TABLE = 0x04BC, 0x0221, 0x0236


def _rk(v):
    x100, inteiro = v & 1, v & 2
    if inteiro:
        n = v >> 2
        if n & (1 << 29):
            n -= 1 << 30
        n = float(n)
    else:
        n = struct.unpack('<d', struct.pack('<Q', (v & 0xFFFFFFFC) << 32))[0]
    return n / 100 if x100 else n


def _texto_curto(c, pos):
    """XLUnicodeString (cch de 2 bytes + opção) a partir de ``pos``."""
    if len(c) < pos + 3:
        return ''
    n, f = struct.unpack_from('<HB', c, pos)
    ini = pos + 3
    if f & 1:
        return c[ini:ini + 2 * n].decode('utf-16-le', 'ignore')
    return c[ini:ini + n].decode('latin-1')


def ler_xls_completo(dados):
    """({nome da aba: [[valores da linha], ...]}, data_1904) de um .xls BIFF8.

    Números saem como float, texto como str, booleanos como bool; célula vazia é ''.
    Só abas de planilha comum (gráficos e macros ficam de fora).
    """
    wb = _ole_stream(dados)
    registros, pos = [], 0
    while pos + 4 <= len(wb):
        tipo, tam = struct.unpack_from('<HH', wb, pos)
        registros.append((tipo, wb[pos + 4: pos + 4 + tam], pos))
        pos += 4 + tam

    sst, abas, data_1904 = [], [], False
    for i, (tipo, corpo, _p) in enumerate(registros):
        if tipo == BOUNDSHEET and len(corpo) >= 8:
            ini = struct.unpack_from('<I', corpo, 0)[0]
            n = corpo[6]
            if corpo[7] & 1:
                nome = corpo[8:8 + 2 * n].decode('utf-16-le', 'ignore')
            else:
                nome = corpo[8:8 + n].decode('latin-1')
            abas.append((nome, ini, corpo[5]))
        elif tipo == SST and len(corpo) >= 8:
            partes = [corpo]
            j = i + 1
            while j < len(registros) and registros[j][0] == CONTINUE:
                partes.append(registros[j][1])
                j += 1
            sst = _ler_sst(partes)
        elif tipo == DATEMODE and len(corpo) >= 2:
            data_1904 = bool(struct.unpack_from('<H', corpo)[0])
        elif tipo == EOF:
            break          # fim do globals: as abas vêm depois

    pos_reg = {p: k for k, (_, _, p) in enumerate(registros)}
    saida = {}
    for nome, ini, tipo_aba in abas:
        if tipo_aba != 0:          # 0 = planilha; 2 = gráfico, 6 = VB…
            continue
        k = pos_reg.get(ini)
        if k is None:
            continue
        celulas = {}
        profundidade = 0
        while k < len(registros):
            tipo, c, _ = registros[k]
            if tipo == BOF:
                profundidade += 1       # gráfico embutido abre um BOF/EOF dentro da aba
            elif tipo == EOF:
                profundidade -= 1
                if profundidade <= 0:
                    break
            elif profundidade > 1:
                pass
            elif tipo == LABELSST and len(c) >= 10:
                r, col, _xf, idx = struct.unpack_from('<HHHI', c)
                celulas[(r, col)] = sst[idx] if idx < len(sst) else ''
            elif tipo == NUMBER and len(c) >= 14:
                r, col, _xf = struct.unpack_from('<HHH', c)
                celulas[(r, col)] = struct.unpack_from('<d', c, 6)[0]
            elif tipo == RK and len(c) >= 10:
                r, col, _xf, v = struct.unpack_from('<HHHI', c)
                celulas[(r, col)] = _rk(v)
            elif tipo == MULRK and len(c) >= 6:
                r, c0 = struct.unpack_from('<HH', c)
                for m in range((len(c) - 6) // 6):
                    _xf, v = struct.unpack_from('<HI', c, 4 + m * 6)
                    celulas[(r, c0 + m)] = _rk(v)
            elif tipo in (LABEL, RSTRING) and len(c) >= 8:
                r, col, _xf = struct.unpack_from('<HHH', c)
                if len(c) > 8 and c[8] in (0, 1):
                    celulas[(r, col)] = _texto_curto(c, 6)
                else:                    # BIFF5: sem o byte de opção
                    n = struct.unpack_from('<H', c, 6)[0]
                    celulas[(r, col)] = c[8:8 + n].decode('latin-1')
            elif tipo == FORMULA and len(c) >= 14:
                r, col, _xf = struct.unpack_from('<HHH', c)
                if c[12:14] == b'\xff\xff':
                    if c[6] == 0:        # texto: vem no próximo STRING (pode ter SHRFMLA/ARRAY no meio)
                        j = k + 1
                        while j < len(registros) and registros[j][0] in (SHRFMLA, ARRAY, TABLE):
                            j += 1
                        if j < len(registros) and registros[j][0] == STRING:
                            celulas[(r, col)] = _texto_curto(registros[j][1], 0)
                    elif c[6] == 1:
                        celulas[(r, col)] = bool(c[8])
                    elif c[6] == 3:
                        celulas[(r, col)] = ''
                else:
                    celulas[(r, col)] = struct.unpack_from('<d', c, 6)[0]
            elif tipo == BOOLERR and len(c) >= 8:
                r, col, _xf, v, e = struct.unpack_from('<HHHBB', c)
                if not e:
                    celulas[(r, col)] = bool(v)
            k += 1
        saida[nome] = _matriz(celulas)
    return saida, data_1904


def _matriz(celulas):
    if not celulas:
        return []
    nl = max(r for r, _ in celulas) + 1
    nc = max(c for _, c in celulas) + 1
    linhas = [[''] * nc for _ in range(nl)]
    for (r, col), v in celulas.items():
        linhas[r][col] = v
    return linhas


def _ler_sst(partes):
    """Tabela de textos compartilhados, que pode continuar em registros CONTINUE.

    Um texto pode ser cortado no meio entre dois registros; o pedaço seguinte
    recomeça com um byte de opção dizendo se os caracteres são de 1 ou 2 bytes.
    """
    total = struct.unpack_from('<I', partes[0], 4)[0]
    textos = []
    pi, pos = 0, 8
    buf = partes[0]

    def proximo_se_acabou():
        nonlocal pi, pos, buf
        if pos >= len(buf) and pi + 1 < len(partes):
            pi += 1
            buf = partes[pi]
            pos = 0

    while len(textos) < total:
        proximo_se_acabou()
        if pos + 3 > len(buf):
            break
        n, flags = struct.unpack_from('<HB', buf, pos)
        pos += 3
        rich = ext = 0
        if flags & 8:
            proximo_se_acabou()
            rich = struct.unpack_from('<H', buf, pos)[0]
            pos += 2
        if flags & 4:
            proximo_se_acabou()
            ext = struct.unpack_from('<I', buf, pos)[0]
            pos += 4
        largo = flags & 1
        pedacos, falta = [], n
        while falta > 0:
            if pos >= len(buf):
                if pi + 1 >= len(partes):
                    break
                pi += 1
                buf = partes[pi]
                largo = buf[0] & 1       # cada CONTINUE recomeça com o byte de opção
                pos = 1
            cabe = (len(buf) - pos) // (2 if largo else 1)
            if cabe <= 0:
                pos = len(buf)
                continue
            k = min(falta, cabe)
            if largo:
                pedacos.append(buf[pos:pos + 2 * k].decode('utf-16-le', 'ignore'))
                pos += 2 * k
            else:
                pedacos.append(buf[pos:pos + k].decode('latin-1'))
                pos += k
            falta -= k
        textos.append(''.join(pedacos))
        pular = rich * 4 + ext
        while pular > 0:
            if pos >= len(buf):
                if pi + 1 >= len(partes):
                    break
                pi += 1
                buf = partes[pi]
                pos = 0
            k = min(pular, len(buf) - pos)
            pos += k
            pular -= k
    return textos


def ler(dados):
    """{nome da aba: [[valores da linha], ...]} de um .xls (BIFF8)."""
    return ler_xls_completo(dados)[0]


# ─── .xlsx ───────────────────────────────────────────────────────────────────

def ler_xlsx(dados):
    """{nome da aba: [[valores], ...]} de um .xlsx. Datas formatadas chegam como ``datetime``."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
    except Exception as exc:                       # zip quebrado, não é xlsx…
        raise PlanilhaInvalida(f'não deu para abrir o .xlsx: {exc}') from exc
    saida = {}
    try:
        for ws in wb.worksheets:
            linhas = [['' if v is None else v for v in linha]
                      for linha in ws.iter_rows(values_only=True)]
            largura = max((len(l) for l in linhas), default=0)
            saida[ws.title] = [l + [''] * (largura - len(l)) for l in linhas]
    finally:
        wb.close()
    return saida


def ler_planilha(dados):
    """Lê .xls ou .xlsx pelo conteúdo (não pela extensão): ``(abas, data_1904)``."""
    if dados[:8] == ASSINATURA_OLE:
        return ler_xls_completo(dados)
    if dados[:4] == ASSINATURA_ZIP:
        return ler_xlsx(dados), False
    raise PlanilhaInvalida('o arquivo não é .xls nem .xlsx')


def para_data(valor, data_1904=False):
    """Valor de célula → ``date``: datetime/date, serial do Excel ou texto dd/mm/aaaa."""
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return data_do_excel(valor, data_1904)
    if isinstance(valor, str):
        texto = valor.strip()
        for formato in ('%d/%m/%Y', '%Y-%m-%d', '%d/%m/%y'):
            try:
                return datetime.strptime(texto, formato).date()
            except ValueError:
                continue
    return None
