"""Guia de Encaminhamento de Exame Admissional.

Os dados do colaborador saem do cadastro (pré-cadastro aprovado); o RH só confirma a
clínica e informa a data/hora de comparecimento. A clínica é sugerida pelo endereço do
colaborador: bairro listado na clínica > mesma cidade > cidade vizinha conhecida da
Grande Vitória > loja (setor) com o nome da cidade > nenhuma.
"""
import io
import re

from django.utils import timezone

from .categorias import chave

# Cidades sem clínica → cidade da clínica mais perto (Grande Vitória e arredores).
CIDADE_MAIS_PROXIMA = {
    'fundao': 'serra', 'aracruz': 'serra', 'ibiracu': 'serra', 'joao neiva': 'serra',
    'viana': 'cariacica', 'santa leopoldina': 'cariacica', 'domingos martins': 'cariacica',
    'marechal floriano': 'cariacica',
    'guarapari': 'vila velha', 'anchieta': 'vila velha',
}


def _cidade(valor):
    k = chave(valor)
    return re.sub(r'\s+es$', '', k).strip()      # "Vitória - ES", "Serra/ES"


def _lista(texto):
    return [k for k in (_cidade(p) for p in re.split(r'[\n,;]+', texto or '')) if k]


def sugerir_clinica(colaborador, clinicas):
    """(clínica ou None, motivo em texto)."""
    clinicas = [c for c in clinicas if c.ativa]
    bairro = _cidade(getattr(colaborador, 'neighborhood', ''))
    cidade = _cidade(getattr(colaborador, 'city', ''))
    if bairro:
        for c in clinicas:
            if bairro in _lista(c.bairros_atendidos):
                return c, f'o bairro {colaborador.neighborhood.strip()} é atendido por esta clínica'
    if cidade:
        for c in clinicas:
            if _cidade(c.cidade) == cidade:
                return c, f'mesma cidade do colaborador ({colaborador.city.strip()})'
        for c in clinicas:
            if cidade in _lista(c.bairros_atendidos):
                return c, f'{colaborador.city.strip()} está na lista atendida por esta clínica'
        vizinha = CIDADE_MAIS_PROXIMA.get(cidade)
        if vizinha:
            for c in clinicas:
                if _cidade(c.cidade) == vizinha:
                    return c, f'clínica mais próxima de {colaborador.city.strip()}'
        return None, f'nenhuma clínica conveniada para {colaborador.city.strip()}: escolha manualmente'
    setor = getattr(colaborador, 'sector', None)
    nome_setor = f' {chave(setor.name)} ' if setor else ''
    for c in clinicas:
        if nome_setor and f' {_cidade(c.cidade)} ' in nome_setor:
            return c, f'cadastro sem cidade; pela loja ({setor.name})'
    return None, 'cadastro sem cidade: escolha a clínica'


def _data(d):
    return d.strftime('%d/%m/%Y') if d else ''


def _cpf(valor):
    d = re.sub(r'\D', '', valor or '')
    return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}' if len(d) == 11 else (valor or '')


def _cnpj(valor):
    d = re.sub(r'\D', '', valor or '')
    return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}' if len(d) == 14 else (valor or '')


# Campos do colaborador na guia: (chave, rótulo). A ordem é a da tela e do PDF.
CAMPOS_COLABORADOR = [
    ('nome', 'Nome completo'), ('cpf', 'CPF'), ('rg', 'RG'), ('rg_orgao', 'Órgão emissor'),
    ('nascimento', 'Data de nascimento'), ('sexo', 'Sexo'), ('mae', 'Nome da mãe'),
    ('telefone', 'Telefone'), ('endereco', 'Endereço'),
]
CAMPOS_PROFISSIONAIS = [
    ('cargo', 'Cargo / função'), ('setor', 'Setor / loja'), ('admissao', 'Data de admissão'),
    ('contrato', 'Modelo de contratação'),
]
CAMPOS_EMPRESA = [('empresa', 'Empresa (razão social)'), ('cnpj', 'CNPJ')]
CAMPOS_CLINICA = [('clinica_nome', 'Clínica'), ('clinica_endereco', 'Endereço da clínica'),
                  ('clinica_telefone', 'Telefone da clínica'), ('clinica_horario', 'Horário de atendimento')]
TODOS_OS_CAMPOS = CAMPOS_EMPRESA + CAMPOS_COLABORADOR + CAMPOS_PROFISSIONAIS + CAMPOS_CLINICA + [
    ('tipo_exame', 'Tipo de exame'), ('exames', 'Exames solicitados'), ('orientacoes', 'Orientações'),
]
EMPRESA_PADRAO = 'Rede Confiança'


def dados_do_colaborador(u):
    endereco = ', '.join(p for p in [
        ' '.join(p for p in [u.address, u.address_number] if p).strip(), u.address_complement,
        u.neighborhood, ' - '.join(p for p in [u.city, u.state] if p), f'CEP {u.cep}' if u.cep else '',
    ] if p)
    return {
        'empresa': u.empresa_contratacao or EMPRESA_PADRAO,
        'cnpj': _cnpj(u.branch_cnpj),
        'nome': u.get_full_name() or u.username,
        'cpf': _cpf(u.cpf), 'rg': u.rg, 'rg_orgao': u.rg_issuer,
        'nascimento': _data(u.birth_date), 'sexo': u.get_sex_display() if u.sex else '',
        'mae': u.mother_name, 'telefone': u.phone, 'endereco': endereco,
        'cargo': u.job_title, 'setor': u.sector.name if u.sector_id else '',
        'admissao': _data(u.admission_date),
        'contrato': u.get_contract_type_display() if u.contract_type else '',
    }


def dados_da_emissao(quem, colaborador):
    """Os campos que só os modelos Word do convênio têm: setor, responsável pela emissão e data."""
    from .guia_word import CONTATO_DP, setor_da_guia
    telefone = (quem.phone or '').strip() or CONTATO_DP
    return {'setor_guia': setor_da_guia(colaborador), 'responsavel': quem.get_full_name() or quem.username,
            'resp_telefone': telefone, 'resp_celular': telefone, 'emissao': _data(timezone.localdate())}


def dados_da_clinica(c):
    if not c:
        return {'clinica_nome': '', 'clinica_endereco': '', 'clinica_telefone': '', 'clinica_horario': '',
                'exames': '', 'orientacoes': '', 'modelo': ''}
    return {'clinica_nome': c.nome, 'clinica_endereco': c.endereco, 'clinica_telefone': c.telefone,
            'clinica_horario': c.horario, 'exames': c.exames, 'orientacoes': c.observacoes,
            'modelo': c.modelo}


ORIENTACAO_FIXA = ('Apresentar-se na data e hora indicadas com documento oficial com foto e esta guia. '
                   'O resultado (ASO) deve ser entregue ao RH/DP antes do início das atividades.')


def _seguro(texto):
    from xml.sax.saxutils import escape
    return escape(str(texto or '').encode('cp1252', 'replace').decode('cp1252'))


def gerar_pdf(dados, numero='', emitida_em=None, emitida_por=''):
    """``dados``: as chaves de TODOS_OS_CAMPOS + data/hora. Devolve os bytes do PDF (A4)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    azul = colors.HexColor('#1e3a8a')
    laranja = colors.HexColor('#f97316')
    cinza = colors.HexColor('#6b7280')
    linha = colors.HexColor('#d1d5db')
    faixa = colors.HexColor('#f3f4f6')
    largura = A4[0] - 30 * mm

    base = ParagraphStyle('base', fontName='Helvetica', fontSize=9, leading=11.5)
    rotulo = ParagraphStyle('rotulo', parent=base, fontSize=7, leading=8.5, textColor=cinza)
    valor = ParagraphStyle('valor', parent=base, fontName='Helvetica-Bold', fontSize=9.5, leading=12)
    titulo = ParagraphStyle('titulo', fontName='Helvetica-Bold', fontSize=13.5, leading=17, textColor=azul,
                            alignment=TA_CENTER)
    sub = ParagraphStyle('sub', parent=base, fontSize=8, leading=10, textColor=cinza, alignment=TA_CENTER)
    direita = ParagraphStyle('direita', parent=base, fontSize=8, leading=10, alignment=TA_RIGHT)
    secao = ParagraphStyle('secao', fontName='Helvetica-Bold', fontSize=9, leading=11, textColor=colors.white)
    empresa_st = ParagraphStyle('empresa', fontName='Helvetica-Bold', fontSize=11, leading=14, textColor=azul)

    def v(k):
        return dados.get(k) or ''

    def celula(rot, val):
        return [Paragraph(_seguro(rot).upper(), rotulo), Paragraph(_seguro(val) or '&nbsp;', valor)]

    def bloco(titulo_secao, pares, colunas=2):
        """Faixa com o título e uma grade rótulo/valor."""
        larg = largura / colunas
        linhas, atual = [], []
        for rot, val, span in pares:
            atual.append((rot, val, span))
            if sum(s for _, _, s in atual) >= colunas:
                linhas.append(atual)
                atual = []
        if atual:
            linhas.append(atual)
        dados_t, estilos = [[Paragraph(_seguro(titulo_secao).upper(), secao)] + [''] * (colunas - 1)], [
            ('SPAN', (0, 0), (-1, 0)), ('BACKGROUND', (0, 0), (-1, 0), azul),
            ('BOX', (0, 0), (-1, -1), 0.6, linha), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ]
        for r, itens in enumerate(linhas, start=1):
            fila, col = [], 0
            for rot, val, span in itens:
                fila.append(celula(rot, val))
                fila += [''] * (span - 1)
                if span > 1:
                    estilos.append(('SPAN', (col, r), (col + span - 1, r)))
                col += span
            fila += [''] * (colunas - len(fila))
            dados_t.append(fila)
            estilos.append(('LINEBELOW', (0, r), (-1, r), 0.3, linha))
            for c in range(1, colunas):
                estilos.append(('LINEBEFORE', (c, r), (c, r), 0.3, linha))
        t = Table(dados_t, colWidths=[larg] * colunas)
        t.setStyle(TableStyle(estilos))
        return t

    emitida_em = emitida_em or timezone.now()
    corpo = []

    # Cabeçalho: empresa à esquerda; nº e emissão à direita.
    # Sem logo: a guia sai em nome da empresa de contratação, que nem sempre é a da marca do portal.
    esquerda = [Paragraph(_seguro(v('empresa')), empresa_st)]
    if v('cnpj'):
        esquerda.append(Paragraph(f'CNPJ {_seguro(v("cnpj"))}', base))
    direita_txt = [Paragraph(f'<b>Guia nº {_seguro(numero or "—")}</b>', direita),
                   Paragraph(f'Emitida em {timezone.localtime(emitida_em):%d/%m/%Y %H:%M}', direita)]
    if emitida_por:
        direita_txt.append(Paragraph(f'por {_seguro(emitida_por)}', direita))
    cab = Table([[esquerda, direita_txt]], colWidths=[largura * 0.68, largura * 0.32])
    cab.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LINEBELOW', (0, 0), (-1, 0), 2, laranja),
                             ('BOTTOMPADDING', (0, 0), (-1, -1), 6), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    corpo += [cab, Spacer(1, 5 * mm),
              Paragraph('GUIA DE ENCAMINHAMENTO PARA EXAME ADMISSIONAL', titulo),
              Paragraph('Encaminhamos o(a) candidato(a) abaixo para realização do exame médico ocupacional '
                        '(NR-7 / PCMSO).', sub),
              Spacer(1, 4 * mm)]

    corpo += [bloco('1. Empresa', [('Empresa (razão social)', v('empresa'), 1), ('CNPJ', v('cnpj'), 1)]),
              Spacer(1, 3 * mm)]
    corpo += [bloco('2. Dados do colaborador', [
        ('Nome completo', v('nome'), 2),
        ('CPF', v('cpf'), 1), ('RG / órgão emissor', ' / '.join(p for p in [v('rg'), v('rg_orgao')] if p), 1),
        ('Data de nascimento', v('nascimento'), 1), ('Sexo', v('sexo'), 1),
        ('Nome da mãe', v('mae'), 1), ('Telefone', v('telefone'), 1),
        ('Endereço', v('endereco'), 2),
    ]), Spacer(1, 3 * mm)]
    corpo += [bloco('3. Dados profissionais', [
        ('Cargo / função', v('cargo'), 1), ('Setor / loja', v('setor'), 1),
        ('Data de admissão prevista', v('admissao'), 1), ('Modelo de contratação', v('contrato'), 1),
    ]), Spacer(1, 3 * mm)]

    quando = v('data_br')
    if v('hora'):
        quando += f' às {v("hora")}'
    corpo += [bloco('4. Clínica e agendamento', [
        ('Clínica', v('clinica_nome'), 2),
        ('Endereço', v('clinica_endereco'), 2),
        ('Telefone', v('clinica_telefone'), 1), ('Horário de atendimento', v('clinica_horario'), 1),
        ('Data e hora de comparecimento', quando, 1), ('Tipo de exame', v('tipo_exame') or 'Admissional', 1),
    ]), Spacer(1, 3 * mm)]

    exames = [e.strip(' -•\t') for e in (v('exames') or '').splitlines() if e.strip(' -•\t')]
    linhas_ex = [[Paragraph('5. EXAMES SOLICITADOS', secao)]]
    linhas_ex += [[Paragraph(f'[ X ]&nbsp;&nbsp;{_seguro(e)}', base)] for e in (exames or ['Exame clínico ocupacional (ASO)'])]
    t = Table(linhas_ex, colWidths=[largura])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), azul), ('BOX', (0, 0), (-1, -1), 0.6, linha),
                           ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                           ('LEFTPADDING', (0, 0), (-1, -1), 5)]))
    corpo += [t, Spacer(1, 3 * mm)]

    orient = [o for o in [v('orientacoes'), ORIENTACAO_FIXA] if o]
    t = Table([[Paragraph('6. ORIENTAÇÕES', secao)]] +
              [[Paragraph(_seguro(o).replace('\n', '<br/>'), base)] for o in orient], colWidths=[largura])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), azul), ('BOX', (0, 0), (-1, -1), 0.6, linha),
                           ('BACKGROUND', (0, 1), (-1, -1), faixa),
                           ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                           ('LEFTPADDING', (0, 0), (-1, -1), 5)]))
    corpo.append(t)

    def assinatura(texto):
        return Paragraph(_seguro(texto), ParagraphStyle('a', parent=rotulo, fontSize=7.5, alignment=TA_CENTER))
    ass = Table([[assinatura('Responsável RH/DP — carimbo e assinatura'), '',
                  assinatura('Colaborador(a) — ciente'), '',
                  assinatura('Clínica — recebido em ___/___/______')]],
                colWidths=[largura * 0.3, largura * 0.05, largura * 0.3, largura * 0.05, largura * 0.3])
    ass.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 3),
                             ('LINEABOVE', (0, 0), (0, 0), 0.8, colors.black),
                             ('LINEABOVE', (2, 0), (2, 0), 0.8, colors.black),
                             ('LINEABOVE', (4, 0), (4, 0), 0.8, colors.black)]))
    corpo.append(KeepTogether([Spacer(1, 14 * mm), ass]))

    def rodape(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(cinza)
        canvas.drawString(15 * mm, 9 * mm, f'{v("empresa")} · Guia de exame admissional · documento interno')
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f'Guia nº {numero or "—"} · página {doc.page}')
        canvas.restoreState()

    saida = io.BytesIO()
    SimpleDocTemplate(saida, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm,
                      bottomMargin=15 * mm, title=f'Guia de exame admissional - {v("nome")}',
                      author=v('empresa')).build(corpo, onFirstPage=rodape, onLaterPages=rodape)
    return saida.getvalue()
