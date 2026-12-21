"""Leitor do Trade Marketing Leste (trademarketing-leste.vercel.app): os materiais publicados e o mural.

Pedido de 21/12/2026: "faça também uma busca diaria no https://trademarketing-leste.vercel.app/ e sempre pegue somente
as informações atualizadas e se atente a vigência".

A página é pública e monta a lista no navegador: ela traz no próprio HTML o endereço e a chave pública (de leitura)
do banco onde os materiais ficam (tabela ``materials``: título, categoria, território, canal, data, arquivo, formato;
e ``settings`` com o mural). O leitor faz o mesmo que a página: lê o HTML, acha esse endereço e lê as duas tabelas.
Nada é gravado lá.

"Somente as informações atualizadas": de cada material (mesma categoria, território e título sem datas) o mais novo é
o atual; os mais velhos viram "substituídos" — a não ser que a vigência deles ainda esteja em dia (pedido de
21/12/2026: "puxar tudo que tem no site que está vigente": a lâmina desta semana continua enquanto a da próxima ainda
não começou). "Vigência": a data final vem do título ("de 15/12 a 21/12", "até 31/12/2026", "Dezembro/2026") ou do
texto do PDF ("Vigência: ..."); vencido sai da consulta e do feed. Desde 21/12/2026 entram todos os canais (Revenda,
Loja Própria, PAP...), cada um com o canal na tela.
"""
import logging
import re
import unicodedata
from calendar import monthrange
from datetime import date

from .conteudos_vivo import MAX_ANEXO, FalhaTecnica, data_de, sem_token, texto_do_pdf

logger = logging.getLogger(__name__)

URL_PADRAO = 'https://trademarketing-leste.vercel.app/'
TEMPO = 30
UA = 'Mozilla/5.0 (compatible; PortalRedeConfianca/1.0; leitura diaria)'
MARCA_PDF = '### Texto do arquivo'
MESES = {'jan': 1, 'fev': 2, 'mar': 3, 'abr': 4, 'mai': 5, 'jun': 6, 'jul': 7, 'ago': 8, 'set': 9, 'out': 10,
         'nov': 11, 'dez': 12}


def _sem_acento(texto):
    return ''.join(c for c in unicodedata.normalize('NFKD', texto or '') if not unicodedata.combining(c)).lower()


def _http_padrao():
    import requests
    sessao = requests.Session()
    sessao.headers.update({'User-Agent': UA})
    return sessao


def _pedir(http, url, **kw):
    kw.setdefault('timeout', TEMPO)
    ultimo = None
    for _tentativa in range(3):
        try:
            r = http.get(url, **kw)
        except Exception as exc:  # noqa: BLE001
            ultimo = f'{type(exc).__name__}: {exc}'
            continue
        if r.status_code >= 500 or r.status_code == 429:
            ultimo = f'HTTP {r.status_code}'
            continue
        return r
    raise FalhaTecnica(f'O Trade Marketing não respondeu ({ultimo}).')


def onde_estao_os_dados(html):
    """(endereço do banco, chave pública) que a própria página usa para ler os materiais."""
    url = re.search(r'SUPABASE_URL\s*=\s*["\'](https://[^"\']+)["\']', html or '')
    chave = re.search(r'SUPABASE_ANON_KEY\s*=\s*["\']([^"\']+)["\']', html or '')
    if not (url and chave):
        raise FalhaTecnica('A página do Trade Marketing mudou: não achei de onde ela lê os materiais.')
    return url.group(1).rstrip('/'), chave.group(1)


def ler(url=URL_PADRAO, http=None):
    """{'materiais': [...], 'mural': {...} ou None} como a página mostra."""
    http = http or _http_padrao()
    pagina = _pedir(http, url or URL_PADRAO)
    if pagina.status_code != 200:
        raise FalhaTecnica(f'A página do Trade Marketing respondeu HTTP {pagina.status_code}.')
    banco, chave = onde_estao_os_dados(pagina.text)
    cabecalho = {'apikey': chave, 'Authorization': f'Bearer {chave}', 'Accept': 'application/json'}
    r = _pedir(http, f'{banco}/rest/v1/materials', params={'select': '*', 'order': 'id.desc'}, headers=cabecalho)
    if r.status_code != 200:
        raise FalhaTecnica(f'A lista de materiais respondeu HTTP {r.status_code}.')
    materiais = r.json() if isinstance(r.json(), list) else []
    mural = None
    try:
        m = _pedir(http, f'{banco}/rest/v1/settings', params={'select': '*', 'id': 'eq.mural'}, headers=cabecalho)
        dados = m.json() if m.status_code == 200 else []
        mural = dados[0] if isinstance(dados, list) and dados else None
    except FalhaTecnica:
        mural = None
    return {'materiais': materiais, 'mural': mural}


def baixar_pdf(http, endereco):
    """O texto do PDF do material ('' se não for PDF, for grande demais ou não abrir)."""
    if not endereco or not endereco.lower().split('?')[0].endswith('.pdf'):
        return ''
    try:
        r = _pedir(http or _http_padrao(), endereco)
    except FalhaTecnica:
        return ''
    if r.status_code != 200 or len(r.content) > MAX_ANEXO:
        return ''
    return texto_do_pdf(r.content)


def baixar_arquivo(http, endereco, maximo=MAX_ANEXO):
    """Os bytes do arquivo do material (para a capa), ou None."""
    if not endereco:
        return None
    try:
        r = _pedir(http or _http_padrao(), endereco)
    except FalhaTecnica:
        return None
    if r.status_code != 200 or not r.content or len(r.content) > maximo:
        return None
    return r.content


# ---------------------------------------------------------------------------
# Vigência e "só o atualizado"
# ---------------------------------------------------------------------------
def _ano(texto, referencia):
    if not texto:
        return referencia.year
    ano = int(texto)
    return ano + 2000 if ano < 100 else ano


def vigencia_do_texto(texto, referencia):
    """(inicio, fim, texto achado) de um título ou do texto do PDF. ``referencia`` é a data do material."""
    alvo = _sem_acento(texto)
    # "de 15/12 a 21/12/2026", "15/12 à 21/12", "15/12 - 21/12"
    m = re.search(r'(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s*(?:a|ate|-|–)\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?', alvo)
    try:
        if m:
            fim = date(_ano(m.group(6), referencia), int(m.group(5)), int(m.group(4)))
            ini = date(_ano(m.group(3) or m.group(6), referencia), int(m.group(2)), int(m.group(1)))
            if ini > fim:            # virada de ano: "28/12 a 03/01"
                ini = ini.replace(year=ini.year - 1)
            return ini, fim, m.group(0)
        m = re.search(r'(?:ate|validade|valid[oa]s? ate|vigencia ate|vigente ate|encerra(?:m)? em)\s*:?\s*'
                      r'(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?', alvo)
        if m:
            return None, date(_ano(m.group(3), referencia), int(m.group(2)), int(m.group(1))), m.group(0)
        m = re.search(r'vigencia\s*:?\s*(\d{1,2})/(\d{1,2})/(\d{2,4})', alvo)
        if m:
            return None, date(_ano(m.group(3), referencia), int(m.group(2)), int(m.group(1))), m.group(0)
        # "Dezembro", "dezembro de 2026", "Dez/26" (abreviado só com o ano, para "mar" e "set" não virarem mês)
        m = (re.search(r'\b(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)\b'
                       r'(?:\s*(?:/|de)\s*(\d{2,4}))?', alvo)
             or re.search(r'\b(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\s*/\s*(\d{2,4})\b', alvo))
        if m:
            mes, ano = MESES[m.group(1)[:3]], _ano(m.group(2), referencia)
            return date(ano, mes, 1), date(ano, mes, monthrange(ano, mes)[1]), m.group(0)
    except ValueError:
        return None, None, ''
    return None, None, ''


def grupo_do_material(m):
    """Mesmo material em versões diferentes: categoria, território e título sem datas, números e meses."""
    titulo = _sem_acento(m.get('title') or '')
    titulo = re.sub(r'\d{1,2}/\d{1,2}(?:/\d{2,4})?|\b\d+\b', ' ', titulo)
    titulo = re.sub(r'\b(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)[a-z]*\b', ' ', titulo)
    titulo = re.sub(r'\b(de|a|ate|semana|semanal|v|versao|atualizad[oa])\b', ' ', titulo)
    titulo = re.sub(r'[^a-z]+', ' ', titulo).strip()
    return (_sem_acento(m.get('category') or 'geral'), _sem_acento(m.get('territorio') or 'geral'), titulo)


def pode_estar_valendo(m, hoje, atual=True):
    """Antes de baixar o arquivo: vale (ou vai valer) pela data do título? Sem data, só o atual."""
    publicado = data_de(m.get('date')) or data_de(m.get('created_at')) or hoje
    _ini, fim, _achado = vigencia_do_texto(m.get('title') or '', publicado)
    return fim >= hoje if fim else bool(atual)


def nome_do_arquivo(m):
    """O nome para baixar: o título do material com a extensão do arquivo."""
    endereco = (m.get('fileurl') or m.get('fileUrl') or '').split('?')[0]
    ultimo = endereco.rstrip('/').rsplit('/', 1)[-1]
    ext = ultimo.rsplit('.', 1)[-1].lower() if '.' in ultimo else ''
    if not re.fullmatch(r'[a-z0-9]{1,5}', ext):
        ext = re.sub(r'[^a-z0-9]', '', (m.get('format') or '').lower())[:5]
    titulo = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', ' ', m.get('title') or 'material').strip()[:100] or 'material'
    return f'{titulo}.{ext}' if ext else titulo


def para_revenda(m):
    canal = _sem_acento(m.get('channel') or '')
    return not canal or 'revenda' in canal or 'todos' in canal


def materiais_atuais(materiais):
    """{id: True/False} — True para o mais novo de cada grupo (pelo id, que cresce a cada envio)."""
    melhor = {}
    for m in materiais:
        g = grupo_do_material(m)
        if g not in melhor or _id(m) > _id(melhor[g]):
            melhor[g] = m
    escolhidos = {_id(m) for m in melhor.values()}
    return {_id(m): _id(m) in escolhidos for m in materiais}


def _id(m):
    try:
        return int(m.get('id'))
    except (TypeError, ValueError):
        return 0


def dados_do_material(m, atual, texto_pdf='', hoje=None):
    """O material no formato do robô (robo_conteudos.registrar)."""
    hoje = hoje or date.today()
    publicado = data_de(m.get('date')) or data_de(m.get('created_at'))
    referencia = publicado or hoje
    ini, fim, achado = vigencia_do_texto(m.get('title') or '', referencia)
    if not fim and texto_pdf:
        ini2, fim2, achado2 = vigencia_do_texto(texto_pdf[:4000], referencia)
        if fim2:
            ini, fim, achado = ini2, fim2, f'no PDF: {achado2}'
    arquivo = sem_token(m.get('fileurl') or m.get('fileUrl') or '')
    titulo = (m.get('title') or 'Material sem título').strip()
    partes = [titulo, f'Categoria: {m.get("category") or "Geral"}', f'Território: {m.get("territorio") or "Geral"}',
              f'Canal: {m.get("channel") or "Todos os canais"}']
    if publicado:
        partes.append(f'Publicado em {publicado:%d/%m/%Y}')
    if fim:
        partes.append(f'Vigência: {"de " + format(ini, "%d/%m/%Y") + " " if ini else ""}até {fim:%d/%m/%Y}')
    if texto_pdf:
        partes.append(f'{MARCA_PDF}\n{texto_pdf}')
    return {
        'chave': f'material/{_id(m)}', 'titulo': titulo[:300], 'secao': (m.get('category') or 'Trade Marketing')[:120],
        'categoria': f'{m.get("territorio") or "Geral"} · {m.get("channel") or "Todos os canais"}'[:200],
        'link': arquivo, 'resumo': f'{m.get("category") or "Material"} · {m.get("territorio") or "Geral"}'
                                   + (f' · publicado em {publicado:%d/%m/%Y}' if publicado else ''),
        'conteudo': '\n'.join(partes), 'extra': {'territorio': m.get('territorio') or 'Geral',
                                                  'canal': m.get('channel') or '', 'formato': m.get('format') or ''},
        'vigente': (fim >= hoje) if fim else None, 'vigencia_texto': achado[:160],
        'vigencia_inicio': ini, 'vigencia_fim': fim, 'publicado_em': publicado,
        'substituido': not atual and not (fim and fim >= hoje), 'so_metadados': False,
    }


def dados_do_mural(mural):
    titulo = (mural.get('title') or 'Mural do Trade Marketing').strip()
    texto = (mural.get('desc') or '').strip()
    return {'chave': 'mural', 'titulo': titulo[:300], 'secao': 'Mural', 'categoria': 'Trade Marketing Leste',
            'link': URL_PADRAO, 'resumo': texto[:600], 'conteudo': f'{titulo}\n{texto}', 'extra': {},
            'vigente': None, 'vigencia_texto': '', 'vigencia_inicio': None, 'vigencia_fim': None,
            'publicado_em': None, 'substituido': False, 'so_metadados': False}
