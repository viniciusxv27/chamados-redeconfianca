"""Exportar o Quadro de HC em planilha (.xlsx) — o quadro como está na tela.

Os filtros da tela rodam no navegador; o botão "Exportar planilha" manda o
estado deles na URL e aqui a mesma regra é repetida (ver `filtrar()` no
quadro.html):

- loja (card): carteira, loja e "sem gerente" (do KPI);
- linha (pessoa ou vaga): busca (nome, login, cargo, cidade — sem acento e
  caixa), cargo exato e o filtro rápido (alerta, vaga, novo, experiência,
  demissão no cadastro, ajustado);
- com busca, cargo ou filtro rápido, a loja sem nenhuma linha some.

Abas: "Quadro" (uma linha por colaborador e por vaga em aberto, como a tabela
da tela), "Resumo por loja" (os números do cabeçalho de cada loja, mais a
linha TOTAL) e "Filtros" (quando, quem e o que estava filtrado).
"""
from __future__ import annotations

import io
import unicodedata

from django.utils import timezone

from .servicos import _ORDEM_GRUPOS, nome_completo

RAPIDOS = {'alerta': 'Com alerta', 'vaga': 'Vagas', 'novo': 'Novos', 'experiencia': 'Experiência em 7 dias',
           'demissao': 'Demissão no cadastro', 'ajustado': 'Ajustados'}

COLUNAS = ['Carteira', 'Loja', 'ADABAS', 'Tipo', 'Nome', 'Cargo', 'Função no quadro', 'Função vem de', 'Meta',
           'Situação', 'Cidade onde reside', 'Login', 'Nascimento', 'Contratação', 'Exp. 1ª', 'Exp. 2ª', 'Obs.',
           'Telefone', 'Ajuste manual', 'Movimentação agendada', 'Último histórico']
LARGURAS = [24, 28, 14, 16, 34, 28, 20, 18, 11, 30, 28, 12, 12, 12, 11, 11, 30, 17, 36, 40, 50]

COLUNAS_RESUMO = (['Carteira', 'Loja', 'ADABAS', 'Pessoas'] + _ORDEM_GRUPOS
                  + ['HC previsto', 'Falta para o previsto', 'Vagas em aberto', 'Sem gerente', 'Linhas exportadas'])

ORIGEM = {'cargo': 'cargo do cadastro', 'grupo': 'grupo GERENTES', 'manual': 'ajuste manual'}


def _norm(texto) -> str:
    """Igual ao `norm` do quadro.html: sem acento e em minúsculas."""
    texto = unicodedata.normalize('NFD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c)).lower()


def ler_filtros(get) -> dict:
    rapido = (get.get('rapido') or '').strip()
    return {'busca': (get.get('busca') or '').strip(), 'loja': (get.get('loja') or '').strip(),
            'cargo': get.get('cargo') or '', 'carteira': (get.get('carteira') or '').strip(),
            'rapido': rapido if rapido in RAPIDOS else '', 'sem_gerente': get.get('sem_gerente') == '1'}


# ---------------------------------------------------------------------------
# As linhas (cada uma com os mesmos "data-*" da tela)
# ---------------------------------------------------------------------------
def _linha_pessoa(p):
    alerta_exp = 'proxima' in (p['exp1_alerta'], p['exp2_alerta'])
    return {
        'tipo': 'Colaborador', 'p': p, 'cargo_filtro': p['cargo'],
        'busca': f"{(p['nome'] or '').lower()} {p['login']} {(p['cargo'] or '').lower()} {(p['cidade'] or '').lower()}",
        'alerta': bool(alerta_exp or p['agendadas'] or p['sai_em']), 'vaga': False, 'novo': p['novo'],
        'experiencia': alerta_exp, 'demissao': bool(p['demissao_antiga']),
        'ajustado': bool(p['ajuste'] or p['origem_funcao'] != 'cargo'),
    }


def _linha_vaga(v):
    return {'tipo': 'Vaga em aberto', 'v': v, 'cargo_filtro': v.cargo, 'busca': f'vaga em aberto {v.cargo.lower()}',
            'alerta': True, 'vaga': True, 'novo': False, 'experiencia': False, 'demissao': False, 'ajustado': False}


def _linha_prevista(v):
    return {'tipo': 'Vaga pelo HC previsto', 'prev': v, 'cargo_filtro': '',
            'busca': f"vaga em aberto {v['grupo'].lower()} hc previsto",
            'alerta': True, 'vaga': True, 'novo': False, 'experiencia': False, 'demissao': False, 'ajustado': False}


def linhas_do_bloco(b):
    return ([_linha_pessoa(p) for p in b['pessoas']] + [_linha_vaga(v) for v in b['vagas']]
            + [_linha_prevista(v) for v in b['vagas_previstas']])


def _linha_passa(linha, f) -> bool:
    termo = _norm(f['busca'])
    if termo and termo not in _norm(linha['busca']):
        return False
    if f['cargo'] and linha['cargo_filtro'] != f['cargo']:
        return False
    return not f['rapido'] or bool(linha.get(f['rapido']))


def filtrar(q: dict, f: dict) -> dict:
    """{'lojas': [(carteira, bloco, linhas visíveis)], 'sem_loja': [linhas]} como a tela mostra."""
    filtrando = bool(f['busca'] or f['cargo'] or f['rapido'])
    lojas = []
    for c in q['carteiras']:
        if f['carteira'] and str(c['id']) != f['carteira']:
            continue
        for b in c['lojas']:
            if f['loja'] and str(b['setor'].id) != f['loja']:
                continue
            if f['sem_gerente'] and not b['sem_gerente']:
                continue
            linhas = [x for x in linhas_do_bloco(b) if _linha_passa(x, f)]
            if filtrando and not linhas:
                continue
            lojas.append((c, b, linhas))
    # "Sem loja no cadastro" fica fora dos cards (a tela sempre mostra); só sai sem filtro de loja.
    sem_loja = []
    if not (f['carteira'] or f['loja'] or f['sem_gerente']):
        sem_loja = [x for x in (_linha_pessoa(p) for p in q['sem_loja']) if _linha_passa(x, f)]
    return {'lojas': lojas, 'sem_loja': sem_loja}


# ---------------------------------------------------------------------------
# Planilha
# ---------------------------------------------------------------------------
def _situacao(p) -> str:
    partes = [p['status'] or 'Ativo']
    if p['novo']:
        partes.append('novo')
    if p['sai_em']:
        partes.append(f"sai em {p['sai_em']:%d/%m/%Y}")
    if p['demissao_antiga']:
        partes.append(f"demissão {p['demissao_antiga']:%d/%m/%Y} no cadastro")
    return ' · '.join(partes)


def _ajuste(p) -> str:
    a = p['ajuste']
    if not a:
        return ''
    partes = []
    if a['funcao']:
        partes.append(f"função {a['funcao']}")
    if a['setor_nome']:
        partes.append(f"conta na {a['setor_nome']}")
    if a['situacao'] == 'INCLUIR' and not partes:
        partes.append('contado à mão')
    if a.get('afastamento_nome'):
        partes.append(f"afastado ({a['afastamento_nome'].lower()})")
    return ' · '.join(partes) + (f" — {a['motivo']}" if a['motivo'] else '')


def _valores(carteira_nome, loja_nome, adabas, linha):
    if 'p' in linha:
        p = linha['p']
        return [carteira_nome, loja_nome, adabas, linha['tipo'], p['nome'], p['cargo'] or 'sem cargo', p['grupo'],
                ORIGEM.get(p['origem_funcao'], p['origem_funcao']),
                ((f"{p['meta_pct']}%" if p['meta_escolha'].isdigit() else p['meta_rotulo']) if p['e_consultor'] else ''), _situacao(p), p['cidade'], p['login'],
                p['nascimento'], p['contratacao'], p['exp1'], p['exp2'], p['observacao'], p['telefone'] or '',
                _ajuste(p), ' | '.join(f"{a['data']:%d/%m/%Y}: {a['resumo']}" for a in p['agendadas']),
                (f"{p['historico'][0]['frase']} · {p['historico'][0]['quando']}" if p['historico'] else '')]
    if 'v' in linha:
        v = linha['v']
        quem = nome_completo(v.criado_por) if v.criado_por else ''
        situacao = f"aberta em {timezone.localtime(v.criado_em):%d/%m/%Y}" + (f' por {quem}' if quem else '')
        return [carteira_nome, loja_nome, adabas, linha['tipo'], 'VAGA EM ABERTO', v.cargo, '', 'vaga aberta à mão',
                '', situacao, '', '', None, None, None, None, v.observacao, '', '', '', '']
    prev = linha['prev']
    return [carteira_nome, loja_nome, adabas, linha['tipo'], 'VAGA EM ABERTO', '', prev['grupo'], 'HC previsto', '',
            f"{prev['real']} de {prev['previsto']} {prev['grupo'].lower()}", '', '', None, None, None, None,
            'Falta gente para o quadro ideal da loja.', '', '', '', '']


def _cabecalho(ws, larguras):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    fonte, fundo = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='FF6B35')
    for i, largura in enumerate(larguras, 1):
        ws.column_dimensions[get_column_letter(i)].width = largura
        celula = ws.cell(row=1, column=i)
        celula.font, celula.fill = fonte, fundo
        celula.alignment = Alignment(vertical='center', wrap_text=True)
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions


def descrever_filtros(q, f) -> list[str]:
    nomes_carteira = {str(c['id']): c['nome'] for c in q['carteiras']}
    nomes_loja = {str(b['setor'].id): b['setor'].name for c in q['carteiras'] for b in c['lojas']}
    saida = []
    if f['carteira']:
        saida.append(f"Carteira: {nomes_carteira.get(f['carteira'], f['carteira'])}")
    if f['loja']:
        saida.append(f"Loja: {nomes_loja.get(f['loja'], f['loja'])}")
    if f['cargo']:
        saida.append(f"Cargo: {f['cargo']}")
    if f['busca']:
        saida.append(f"Busca: {f['busca']}")
    if f['rapido']:
        saida.append(f"Filtro rápido: {RAPIDOS[f['rapido']]}")
    if f['sem_gerente']:
        saida.append('Só lojas sem gerente')
    return saida


def montar_planilha(q: dict, f: dict, autor=None) -> tuple[bytes, dict]:
    """(bytes do .xlsx, contagens) do quadro `q` (servicos.montar_quadro) com os filtros `f`."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    vis = filtrar(q, f)
    wb = Workbook()
    ws = wb.active
    ws.title = 'Quadro'
    ws.append(COLUNAS)
    colaboradores = vagas = 0
    for c, b, linhas in vis['lojas']:
        for linha in linhas:
            ws.append(_valores(c['nome'], b['setor'].name, b['setor'].adabas or '', linha))
            colaboradores += linha['tipo'] == 'Colaborador'
            vagas += linha['tipo'] != 'Colaborador'
    for linha in vis['sem_loja']:
        ws.append(_valores('', 'Sem loja no cadastro', '', linha))
        colaboradores += 1
    for col in range(13, 17):  # Nascimento, Contratação, Exp. 1ª e 2ª
        for (celula,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            celula.number_format = 'DD/MM/YYYY'
    _cabecalho(ws, LARGURAS)

    r = wb.create_sheet('Resumo por loja')
    r.append(COLUNAS_RESUMO)
    soma = [0] * (len(COLUNAS_RESUMO) - 3)
    for c, b, linhas in vis['lojas']:
        contagem = dict(b['resumo'])
        numeros = ([b['total']] + [contagem.get(g, 0) for g in _ORDEM_GRUPOS]
                   + [b['total_previsto'], b['falta'], b['total_vagas']])
        r.append([c['nome'], b['setor'].name, b['setor'].adabas or ''] + numeros
                 + ['Sim' if b['sem_gerente'] else '', len(linhas)])
        for i, n in enumerate(numeros):
            soma[i] += n
        soma[-2] += 1 if b['sem_gerente'] else 0
        soma[-1] += len(linhas)
    if vis['sem_loja']:
        contagem = {}
        for linha in vis['sem_loja']:
            contagem[linha['p']['grupo']] = contagem.get(linha['p']['grupo'], 0) + 1
        numeros = [len(vis['sem_loja'])] + [contagem.get(g, 0) for g in _ORDEM_GRUPOS] + [0, 0, 0]
        r.append(['', 'Sem loja no cadastro', ''] + numeros + ['', len(vis['sem_loja'])])
        for i, n in enumerate(numeros):
            soma[i] += n
        soma[-1] += len(vis['sem_loja'])
    _cabecalho(r, [24, 28, 14, 10] + [12] * len(_ORDEM_GRUPOS) + [12, 12, 12, 12, 12])
    r.append(['TOTAL', f"{len(vis['lojas'])} loja(s)", ''] + soma)
    for celula in r[r.max_row]:
        celula.font = Font(bold=True)
    r.auto_filter.ref = f'A1:{r.cell(row=r.max_row - 1, column=len(COLUNAS_RESUMO)).coordinate}'

    o = wb.create_sheet('Filtros')
    agora = timezone.localtime()
    o.append(['Quadro de HC', ''])
    o.append(['Gerado em', agora.strftime('%d/%m/%Y %H:%M')])
    if autor is not None:
        o.append(['Por', nome_completo(autor)])
    filtros = descrever_filtros(q, f)
    o.append(['Filtros', ' · '.join(filtros) if filtros else 'Nenhum: o quadro inteiro'])
    o.append(['Colaboradores', colaboradores])
    o.append(['Vagas em aberto', vagas])
    o.append(['Lojas', len(vis['lojas'])])
    o.append(['', 'Mesma regra da tela: ativos e não desligados, ajuste manual de função/loja, gerente pelo grupo '
                  'GERENTES; quem está "fora do quadro por ajuste manual" não entra.'])
    o.column_dimensions['A'].width = 18
    o.column_dimensions['B'].width = 90
    o['A1'].font = Font(bold=True, size=13)

    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue(), {'colaboradores': colaboradores, 'vagas': vagas, 'lojas': len(vis['lojas'])}
