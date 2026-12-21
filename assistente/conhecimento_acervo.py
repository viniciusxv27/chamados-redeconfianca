"""O acervo da gestão: importar (pasta, .zip ou arquivo solto), listar e ler os documentos inteiros.

O texto fica no banco, só a gestão vê, e os arquivos não vão para o repositório.

18/12/2026: entra tudo o que veio nos anexos. Antes, arquivo fora do mapa era pulado em silêncio; agora o que não é
código do projeto vira documento, e o PDF que já está em texto diz em qual documento ele está. PDF e Word soltos
também entram, com aviso das páginas que são só imagem (elas não têm texto para pesquisar).
"""
import hashlib
import io
import json
import logging
import re
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

from django.db import transaction
from django.utils import timezone

from .colaborador import normalizar
from .comum import Invalido
from .models import FichaConhecimento, FonteConhecimento, TrechoConhecimento

logger = logging.getLogger(__name__)
F = FichaConhecimento
PEDACO_TXT = 1800         # tamanho do pedaço de POP/treinamento na importação
SOBRA_TXT = 200
TAMANHO_MAXIMO = 60 * 1024 * 1024

NOMES = {
    'Book/Book_por_pagina.md': ('Book de Comissionamento Parceiros Lojas e Vendas Externas', FonteConhecimento.BOOK,
                                'Nov/2024 (histórico; sem prova de ser a última edição)'),
    'Book/Book_tabelas.md': ('Book de Comissionamento — tabelas e quadros que são imagem no PDF', FonteConhecimento.BOOK,
                             'Nov/2024 (transcrição conferida página a página)'),
    'Memoria.md': ('Memória operacional da Rede (Confi.IA)', FonteConhecimento.MEMORIA, ''),
    'Fontes.md': ('Referências da Rede', FonteConhecimento.REFERENCIA, ''),
    'Casos/Manual_operacional.md': ('Manual operacional da gestão — casos práticos', FonteConhecimento.CASO, ''),
    'POPs/Vivo_Total_V45.txt': ('POP Vivo Total', FonteConhecimento.POP, 'Versão 45'),
    'POPs/Cancelamento_base.txt': ('POP Cancelamento da Fixa — cliente base', FonteConhecimento.POP, ''),
    'POPs/Cancelamento_ordem.txt': ('POP Cancelamento de ordem em voo (Fixa)', FonteConhecimento.POP, ''),
    'POPs/Correcao_AMEND.txt': ('POP Corrigir ordem — trocar oferta (AMEND)', FonteConhecimento.POP, ''),
    'POPs/Duplicidade.txt': ('POP Venda em duplicidade (Fixa)', FonteConhecimento.POP, ''),
    'POPs/MOTF.txt': ('POP MOTF — Migração On The Fly', FonteConhecimento.POP, ''),
    'POPs/Manual_Fixa_B2C.txt': ('POP Manual de Processos da Fixa B2C', FonteConhecimento.POP, ''),
    'POPs/Mudanca_endereco.txt': ('POP Mudança de endereço (Fixa)', FonteConhecimento.POP, ''),
    'POPs/Realta.txt': ('POP Realta', FonteConhecimento.POP, ''),
    'Treinamentos/Empresarios.txt': ('Giro Empresários', FonteConhecimento.TREINAMENTO, 'Dez/2026'),
    'Treinamentos/Vendedores.txt': ('Giro Vendedores', FonteConhecimento.TREINAMENTO, 'Dez/2026'),
    'Treinamentos/Riscos_SiTef.txt': ('Giro Gestão de Riscos — SiTef × ZCAIXA020', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/fixa_fala.txt': ('Giro Fixa — nova instalação × realta', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/movnovo.txt': ('Giro Movimentos indevidos (móvel)', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/rcleg.txt': ('Giro Fibra na prática', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/realta.txt': ('Giro Triagem de realta', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/sva.txt': ('Giro SVA', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/vgrupos.txt': ('Giro Vivo V — grupos', FonteConhecimento.TREINAMENTO, ''),
    'Treinamentos/voz.txt': ('Giro Mudanças de dezembro (lojas parceiras)', FonteConhecimento.TREINAMENTO, 'Dez/2026'),
    'ConfiIA/README.md': ('Projeto Confi.IA original (fora do portal) — como funciona', FonteConhecimento.REFERENCIA, 'v3'),
    'ConfiIA/V3.md': ('Projeto Confi.IA original (fora do portal) — versão 3', FonteConhecimento.REFERENCIA, 'v3'),
    'ConfiIA/Consulta_Vivo_Ligado.md': ('Projeto Confi.IA original (fora do portal) — consulta ao Vivo Ligado', FonteConhecimento.REFERENCIA, 'v3'),
}
# PDF cujo texto já entrou por outro arquivo do mesmo pacote (conferido página a página): não duplica a busca.
JA_EM_TEXTO = {'regras gerais book revenda': 'Book/Book_por_pagina.md',
               'confiia memoria': 'Memoria.md'}
TEXTOS = ('.md', '.txt', '.pdf', '.docx')
# Ordens para quem instala o projeto ("não envie a base ao modelo", "execute os testes"): não são regra comercial, e
# dentro da busca fariam o assistente recusar o que a gestão pode saber.
INSTRUCOES = ('CLAUDE.md', 'AGENTS.md')
# Pasta do pacote -> tipo, para arquivo novo que ainda não está no mapa.
PASTAS = {'book': FonteConhecimento.BOOK, 'pops': FonteConhecimento.POP, 'pop': FonteConhecimento.POP,
          'treinamentos': FonteConhecimento.TREINAMENTO, 'casos': FonteConhecimento.CASO,
          'confiia': FonteConhecimento.REFERENCIA}
# Os documentos do projeto explicam a ferramenta, não a regra comercial: entram, mas não passam na frente.
PESO_DO_TIPO = {FonteConhecimento.REFERENCIA: 0.6}

# Divergências que a memória manda reconhecer: entram como fichas da gestão "em conflito" (não vão a consultor).
CONFLITOS_DA_MEMORIA = [
    ('gestao/conflito/mn-prazo', 'MN • 30 dias (Book) × 60 dias (orientação da Rede)', 'mn mesmo numero prazo 30 60 61',
     'O Book de nov/2024 traz MN de 30 dias e uma regra histórica de carência até M+4. A orientação posterior informada '
     'pela Rede é MN de 60 dias, com reavaliação no 61º dia. Guarde os dois contextos e, para aplicação contratual, '
     'localize a IC vigente do período.'),
    ('gestao/conflito/upgrade-downgrade', 'Upgrade após downgrade • 120 × 60 dias', 'upgrade downgrade carencia 120 60',
     'A Rede atualizou a referência de 120 para 60 dias após o último downgrade da linha (reavaliar no 61º dia). '
     'O Book histórico trazia carência até M+4. Confirme a IC da competência do evento.'),
    ('gestao/conflito/md-10-reais', 'MD • ganho de exatamente R$ 10', 'md mesmo documento ganho 10 excecao',
     'A página 42 do Book usa ganho superior a R$ 10; as páginas 45, 51 e 53 mostram maior ou igual a R$ 10. A '
     'afirmação anterior de que R$ 10 nunca atende deve ser desconsiderada. No valor exato, encaminhe à gestão e exija '
     'a versão aplicável; refaça a aritmética dos exemplos.'),
    ('gestao/conflito/origem-dependente', 'Origem dependente e Controle (Book p. 26)', 'controle pos puro dependente upgrade origem ppl',
     'A página 26 classifica Controle para Pós-Puro, Controle Cartão para Controle Fatura ou Pós-Puro e reabilitação '
     'com adequação como upgrade, e restringe o upgrade com origem dependente (paga ou gratuita). É regra histórica: '
     'não confundir com o indicador do PPL.'),
]


def _hoje():
    return timezone.localdate()


def _assinatura(texto):
    return hashlib.sha1(texto.encode('utf-8')).hexdigest()


def _secoes_md(texto, nivel='## '):
    """[(titulo, texto)] por título de seção; seção grande é cortada em pedaços."""
    partes, titulo, atual = [], '', []
    for linha in texto.splitlines():
        if linha.startswith(nivel):
            if ''.join(atual).strip():
                partes.append((titulo, '\n'.join(atual).strip()))
            titulo, atual = linha[len(nivel):].strip(), []
        elif linha.startswith('# ') and not titulo:
            continue
        else:
            atual.append(linha)
    if ''.join(atual).strip():
        partes.append((titulo, '\n'.join(atual).strip()))
    saida = []
    for titulo, corpo in partes:
        pedacos = _pedacos(corpo, 2600, 200) if len(corpo) > 3000 else [corpo]
        for i, p in enumerate(pedacos, 1):
            saida.append((titulo + (f' (parte {i})' if len(pedacos) > 1 else ''), p))
    return saida


def _pedacos(texto, tamanho=PEDACO_TXT, sobra=SOBRA_TXT):
    """Corta em pedaços no fim de frase, com sobreposição (regra que cai no corte aparece nos dois)."""
    texto = re.sub(r'[ \t]+', ' ', texto).strip()
    saida, inicio = [], 0
    while inicio < len(texto):
        fim = min(len(texto), inicio + tamanho)
        if fim < len(texto):
            corte = max(texto.rfind('. ', inicio, fim), texto.rfind('\n', inicio, fim))
            if corte > inicio + tamanho // 2:
                fim = corte + 1
        saida.append(texto[inicio:fim].strip())
        if fim >= len(texto):
            break
        inicio = max(fim - sobra, inicio + 1)
    return [s for s in saida if s]


def trechos_do_arquivo(caminho, texto):
    """[(referencia, titulo, texto)] de um arquivo do acervo."""
    if caminho.endswith('Book_por_pagina.md'):
        saida = []
        for titulo, corpo in _secoes_md(texto):
            pagina = re.sub(r'\D', '', titulo.split('(')[0]) or titulo
            saida.append((f'Book nov/2024 · PDF p. {pagina}', titulo, corpo))
        return saida
    if caminho.endswith('.md'):
        return [(titulo, titulo, corpo) for titulo, corpo in _secoes_md(texto)]
    nome = PurePosixPath(caminho).stem
    pedacos = _pedacos(texto)
    return [(f'parte {i} de {len(pedacos)}', f'{nome} · parte {i}', p) for i, p in enumerate(pedacos, 1)]


def _ler_pacote(origem):
    """{caminho relativo: bytes} de uma pasta, de um .zip (caminho ou bytes) ou de vários .zip."""
    arquivos = {}

    def do_zip(dados):
        with zipfile.ZipFile(io.BytesIO(dados)) as z:
            for info in z.infolist():
                if info.is_dir() or info.file_size > 30 * 1024 * 1024 or '__MACOSX' in info.filename:
                    continue
                arquivos[info.filename] = z.read(info)

    for item in (origem if isinstance(origem, (list, tuple)) else [origem]):
        if isinstance(item, bytes):
            do_zip(item)
            continue
        p = Path(item)
        if p.is_dir():
            for f in p.rglob('*'):
                if f.is_file() and f.stat().st_size <= 30 * 1024 * 1024:
                    arquivos[str(f.relative_to(p.parent))] = f.read_bytes()
        elif p.suffix.lower() == '.zip':
            do_zip(p.read_bytes())
    return arquivos


def _relativo(caminho):
    """'Acervo_Gestao/POPs/MOTF.txt' -> 'POPs/MOTF.txt'; 'ConfiIA/base.json' -> 'ConfiIA/base.json'."""
    partes = PurePosixPath(caminho.replace('\\', '/')).parts
    if 'Acervo_Gestao' in partes:
        return '/'.join(partes[partes.index('Acervo_Gestao') + 1:])
    if 'ConfiIA' in partes:
        return 'ConfiIA/' + '/'.join(partes[partes.index('ConfiIA') + 1:])
    return '/'.join(partes)


def _slug(texto):
    return re.sub(r'[^a-z0-9]+', '-', normalizar(texto)).strip('-')[:80]


def chave_normal(texto):
    """'Móvel / MN / Revenda / Brasil' -> 'movel/mn/revenda/brasil' (a mesma chave liga as versões da regra)."""
    return '/'.join(p for p in (_slug(x) for x in str(texto or '').split('/')) if p)[:160]


# ---------------------------------------------------------------------------
# Texto de cada formato
# ---------------------------------------------------------------------------
def _figura_da_pagina(pagina):
    """Quanto da página a maior imagem ocupa (0 a 1)."""
    import pypdfium2.raw as cru
    largura, altura = pagina.get_size()
    maior = 0.0
    for obj in pagina.get_objects(filter=[cru.FPDF_PAGEOBJ_IMAGE], max_depth=3):
        esq, baixo, dir_, cima = obj.get_bounds() if hasattr(obj, 'get_bounds') else obj.get_pos()
        lado_x, lado_y = min(largura, dir_) - max(0, esq), min(altura, cima) - max(0, baixo)
        maior = max(maior, max(0, lado_x) * max(0, lado_y) / ((largura * altura) or 1))
    return round(maior, 2)


def _do_pdf(dados):
    """([(referencia, titulo, texto)], aviso) de um PDF, página a página."""
    import pypdfium2
    trechos, vazias, figuras, curtas = [], [], Counter(), {}
    pdf = pypdfium2.PdfDocument(dados)
    try:
        total = len(pdf)
        for n in range(1, total + 1):
            pagina = pdf[n - 1]
            texto = re.sub(r'\n\s*\n+', '\n', pagina.get_textpage().get_text_bounded().replace('\r\n', '\n')).strip()
            figura = _figura_da_pagina(pagina)
            figuras[figura] += 1
            if len(texto) < 25:
                vazias.append(n)
            elif len(texto) < 350 and figura > 0.2:
                curtas[n] = figura
            primeira = next((x.strip() for x in texto.splitlines() if len(x.strip()) > 3), '')[:120]
            pedacos = _pedacos(texto, 2600, 200) if len(texto) > 3000 else ([texto] if texto else [])
            for i, p in enumerate(pedacos, 1):
                trechos.append((f'p. {n}' + (f' ({i}/{len(pedacos)})' if len(pedacos) > 1 else ''), primeira, p))
    finally:
        pdf.close()
    if not trechos:
        raise Invalido(f'O PDF tem {total} página(s) e nenhuma com texto: é só imagem. Cole o texto em "Colar texto".')
    # Imagem do mesmo tamanho em várias páginas é o fundo do modelo, não uma tabela.
    com_figura = [n for n, figura in curtas.items() if figuras[figura] <= 2]
    avisos = []
    if vazias:
        avisos.append('Página(s) sem texto (só imagem ou em branco): ' + ', '.join(map(str, vazias)) + '.')
    if com_figura:
        avisos.append('Página(s) com pouco texto e figura grande — se for tabela, o conteúdo dela não entrou: '
                      + ', '.join(map(str, com_figura)) + '. Dá para completar em "Colar texto".')
    return trechos, ' '.join(avisos)


def _do_docx(dados):
    import docx
    doc = docx.Document(io.BytesIO(dados))
    linhas = []
    for p in doc.paragraphs:
        if p.text.strip():
            nivel = (p.style.name or '') if p.style is not None else ''
            linhas.append(('## ' if nivel.lower().startswith(('heading', 'título', 'titulo')) else '') + p.text.strip())
    for tabela in doc.tables:
        linhas.append('')
        linhas += [' | '.join(c.text.strip() for c in linha.cells) for linha in tabela.rows]
    return '\n'.join(linhas)


def extrair(nome, dados):
    """(trechos, aviso, assinatura) de um arquivo .md, .txt, .pdf ou .docx."""
    ext = PurePosixPath(nome).suffix.lower()
    aviso = ''
    try:
        if ext == '.pdf':
            trechos, aviso = _do_pdf(dados)
        else:
            texto = _do_docx(dados) if ext == '.docx' else dados.decode('utf-8', 'replace').replace('\r\n', '\n')
            if not texto.strip():
                raise Invalido('O arquivo não tem texto.')
            if ext == '.docx':
                nome = nome[:-5] + ('.md' if '\n## ' in f'\n{texto}' else '.txt')
            trechos = trechos_do_arquivo(nome, texto)
            return trechos, aviso, _assinatura(texto)
    except Invalido:
        raise
    except Exception as exc:  # noqa: BLE001 — arquivo quebrado ou leitor ausente vira aviso
        logger.warning('Conhecimento: não li %s: %s', nome, exc)
        raise Invalido(f'Não consegui ler {PurePosixPath(nome).name}: o arquivo está protegido ou corrompido.') from exc
    return trechos, aviso, _assinatura('\n'.join(t[2] for t in trechos))


# ---------------------------------------------------------------------------
# Gravar
# ---------------------------------------------------------------------------
def gravar_fonte(caminho, titulo, tipo, edicao, trechos, assinatura, autor=None, observacao=''):
    """('nova' | 'atualizada' | 'igual', fonte). Texto mudado guarda a versão anterior, fora da busca."""
    with transaction.atomic():
        atual = FonteConhecimento.objects.select_for_update().filter(caminho=caminho).first()
        if atual and atual.assinatura == assinatura:
            if not atual.ativa:                       # tinha sido tirada da busca: subir de novo traz de volta
                atual.ativa = True
                atual.save(update_fields=['ativa', 'atualizada_em'])
            return 'igual', atual
        if atual:
            arquivo = f'{caminho}@{atual.assinatura[:10]}'
            if FonteConhecimento.objects.filter(caminho=arquivo).exists():
                arquivo = f'{arquivo}-{atual.pk}'
            atual.caminho = arquivo[:255]
            atual.ativa = False
            atual.observacao = (f'Versão anterior, substituída na importação de {_hoje():%d/%m/%Y}. '
                                + atual.observacao).strip()
            atual.save()
        fonte = FonteConhecimento.objects.create(caminho=caminho, titulo=titulo[:200], tipo=tipo, edicao=edicao[:80],
                                                 assinatura=assinatura, importada_por=autor, observacao=observacao)
        TrechoConhecimento.objects.bulk_create([
            TrechoConhecimento(fonte=fonte, ordem=i, referencia=ref[:120], titulo=tit[:255], texto=txt)
            for i, (ref, tit, txt) in enumerate(trechos, 1)])
    return ('atualizada' if atual else 'nova'), fonte


def _nome_limpo(caminho):
    return re.sub(r'[^a-z0-9]+', ' ', normalizar(PurePosixPath(caminho).stem)).strip()


def _identificar(caminho):
    """(titulo, tipo, edicao) de um arquivo do pacote, ou None se ele não é documento (código, imagem, configuração)."""
    if caminho in NOMES:
        return NOMES[caminho]
    partes = PurePosixPath(caminho).parts
    if partes[-1] in INSTRUCOES:
        return None
    if caminho.startswith('ConfiIA/') or PurePosixPath(caminho).suffix.lower() not in TEXTOS or partes[-1].startswith('.'):
        return None
    pasta = normalizar(partes[0]) if len(partes) > 1 else ''
    titulo = re.sub(r'[_\-]+', ' ', PurePosixPath(caminho).stem).strip()
    return titulo, PASTAS.get(pasta, FonteConhecimento.OUTRO), ''


def importar(origem, autor=None):
    """Importa o Acervo_Gestao e o pacote Confi.IA (pastas, .zip ou bytes de .zip). Rodar de novo não duplica:
    texto igual é pulado, texto mudado arquiva a versão anterior da fonte (ativa=False) e grava a nova."""
    resumo = {'fontes_novas': 0, 'fontes_atualizadas': 0, 'fontes_iguais': 0, 'trechos': 0, 'fichas_novas': 0,
              'fichas_existentes': 0, 'ignorados': [], 'ja_em_texto': [], 'avisos': []}
    pacote = {_relativo(bruto): dados for bruto, dados in sorted(_ler_pacote(origem).items())}
    for caminho, dados in pacote.items():
        if caminho == 'ConfiIA/base.json':
            _importar_fichas(dados, autor, resumo)
            continue
        equivalente = JA_EM_TEXTO.get(_nome_limpo(caminho)) if caminho.lower().endswith('.pdf') else None
        if equivalente and (equivalente in pacote or FonteConhecimento.objects.filter(caminho=equivalente).exists()):
            resumo['ja_em_texto'].append((caminho, NOMES[equivalente][0]))
            continue
        dono = _identificar(caminho)
        if not dono:
            resumo['ignorados'].append(caminho)
            continue
        try:
            trechos, aviso, assinatura = extrair(caminho, dados)
        except Invalido as exc:
            resumo['avisos'].append(str(exc))
            continue
        feito, fonte = gravar_fonte(caminho, *dono, trechos, assinatura, autor, aviso)
        resumo[{'nova': 'fontes_novas', 'atualizada': 'fontes_atualizadas', 'igual': 'fontes_iguais'}[feito]] += 1
        if feito != 'igual':
            resumo['trechos'] += len(trechos)
            if aviso:
                resumo['avisos'].append(f'{fonte.titulo}: {aviso}')
    _criar_conflitos(autor, resumo)
    return resumo


def _dados_do_envio(nome, titulo, tipo, edicao):
    titulo = (titulo or '').strip() or re.sub(r'[_\-]+', ' ', PurePosixPath(nome).stem).strip() or 'Documento'
    return titulo, (tipo if tipo in dict(FonteConhecimento.TIPOS) else FonteConhecimento.OUTRO), (edicao or '').strip()


def importar_arquivo(nome, dados, autor=None, titulo='', tipo='', edicao=''):
    """Um documento solto (PDF, Word, .txt ou .md). Mesmo nome com texto novo vira versão nova."""
    nome = PurePosixPath(nome.replace('\\', '/')).name
    if PurePosixPath(nome).suffix.lower() not in TEXTOS:
        raise Invalido('Envie PDF, Word (.docx), .txt, .md ou o .zip do acervo.')
    if len(dados) > TAMANHO_MAXIMO:
        raise Invalido('O arquivo passa de 60 MB.')
    trechos, aviso, assinatura = extrair(nome, dados)
    feito, fonte = gravar_fonte(f'Envios/{nome}'[:240], *_dados_do_envio(nome, titulo, tipo, edicao), trechos, assinatura,
                                autor, aviso)
    return feito, fonte, aviso


def importar_texto(titulo, texto, autor=None, tipo='', edicao=''):
    """Texto colado (comunicado, trecho de POP, quadro que no PDF é imagem)."""
    titulo, texto = (titulo or '').strip(), (texto or '').strip()
    if not titulo or not texto:
        raise Invalido('Dê um título e cole o texto.')
    nome = f'{_slug(titulo)}.' + ('md' if re.search(r'^## ', texto, re.M) else 'txt')
    return importar_arquivo(nome, texto.encode('utf-8'), autor, titulo, tipo, edicao)


# ---------------------------------------------------------------------------
# Ler
# ---------------------------------------------------------------------------
def documentos_ativos():
    from django.db.models import Count
    return FonteConhecimento.objects.filter(ativa=True).annotate(n=Count('trechos')).order_by('tipo', 'titulo')


def achar_documento(valor, sem_book=False):
    """Documento pelo id ou por um pedaço do título ('POP Realta'). ``sem_book``: o Book não abre (21/12/2026)."""
    valor = str(valor or '').strip()
    qs = FonteConhecimento.objects.filter(ativa=True)
    if sem_book:
        qs = qs.exclude(tipo=FonteConhecimento.BOOK)
    if valor.isdigit():
        return qs.filter(pk=int(valor)).first()
    alvo = normalizar(valor)
    if not alvo:
        return None
    todos = list(qs)
    for teste in (lambda t: t == alvo, lambda t: t.startswith(alvo), lambda t: alvo in t,
                  lambda t: all(p in t for p in alvo.split())):
        achados = [f for f in todos if teste(normalizar(f.titulo))]
        if achados:
            return min(achados, key=lambda f: len(f.titulo))
    return None


def _importar_fichas(dados, autor, resumo):
    """As 24 fichas do pacote entram EM REVISÃO: a gestão confere data e fonte antes de valer para consultor."""
    for item in json.loads(dados.decode('utf-8')):
        titulo, termos, orientacao, fonte = (list(item) + ['', '', '', ''])[:4]
        chave = f'confiia/{_slug(titulo)}'
        if F.objects.filter(chave=chave).exists():
            resumo['fichas_existentes'] += 1
            continue
        F.objects.create(chave=chave, titulo=titulo[:200], termos=termos[:500], orientacao=orientacao,
                         fonte=fonte[:300], publico=F.CONSULTOR, status=F.RASCUNHO, origem='Pacote Confi.IA v3',
                         motivo='Rascunho inicial do Confi.IA: conferir data, canal e fonte vigente antes de publicar.',
                         criada_por=autor)
        resumo['fichas_novas'] += 1


def _criar_conflitos(autor, resumo):
    for chave, titulo, termos, texto in CONFLITOS_DA_MEMORIA:
        if F.objects.filter(chave=chave).exists():
            continue
        F.objects.create(chave=chave, titulo=titulo, termos=termos, orientacao=texto, publico=F.GESTAO,
                         status=F.CONFLITO, fonte='Memória operacional da Rede · Conflitos que o Claude deve reconhecer',
                         origem='Memória operacional', criada_por=autor,
                         motivo='Divergência entre o Book histórico e a orientação posterior da Rede: decidir pela IC vigente.')
        resumo['fichas_novas'] += 1
