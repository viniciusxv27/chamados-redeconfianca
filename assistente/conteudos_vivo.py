"""Leitor do Conteúdos Vivo (www.conteudosvivo.com.br): entra com a conta da revenda e lê o portal inteiro.

Pedido de 21/12/2026 (com o documento "Claude_Rede_Confianca_Conteudos_Vivo_v1.4"): ler todo o Conteúdos Vivo —
ICs (IC1 a IC6), POPs, Se Liga, Alerta Máximo, Ofertas Vigentes, Guia B2B, Novidades da Semana e os anexos — às 6h,
12h e 17h, e num botão "Fazer varredura".

Como o portal funciona (lido nos scripts públicos dele em 21/12/2026):

* o login é um POST em ``/_sys/portal-login/login.php`` (``acao=logar``, ``canal``, ``uf``, ``us_login``, ``senha``),
  que devolve ``access_token`` e ``revista_canal`` (o "módulo"). O canal Revenda é o 6;
* o conteúdo vem da API GraphQL ``https://apisunr.before.com.br/graphql/revista`` com ``Authorization: Bearer``:
  ``categorias(modulo)`` → ``noticias(modulo, canal, uf, categoriaSlug, paginate, page)`` → ``noticias(slug)`` com o
  ``conteudo`` (HTML) da matéria;
* a rota de uma matéria no portal é ``/_sys/portal/#/<categoria>/post/<slug>``;
* a capa de cada matéria vem na lista como ``imagem(resolucao: "330x186")`` — o portal põe esse endereço direto no
  ``<img src>`` (sem token). O leitor pede também a de 660x371; se a API recusar a consulta com imagem, a lista é lida
  de novo sem ela e a leitura segue (``ConsultaRecusada``). A imagem é baixada sem enviar o token (``imagem()``).

Regras do documento que valem aqui: rota com ``#`` é distinta (a chave do item é a rota inteira); token e assinatura
saem de todo link guardado (``sem_token``), e o link que vai para a tela é a rota do portal, nunca o endereço
temporário do arquivo; resposta vazia com sessão válida não é "tudo foi removido"; erro técnico tenta de novo com
espera e nunca pede senha; acesso recusado ou verificação em duas etapas param o robô (``AcessoRecusado`` /
``PedeVerificacao``) sem insistir. POP que diz para não baixar o arquivo fica só com título, resumo e link.

Este módulo só fala com o portal; o que fazer com o que veio (acervo, novidades) está em robo_conteudos.py.
O ``http`` é injetável (um objeto com ``get``/``post`` como o ``requests.Session``): o teste usa um portal falso.
"""
import logging
import re
import time
from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

logger = logging.getLogger(__name__)

LOGIN_PADRAO = 'https://www.conteudosvivo.com.br/_sys/portal-login/?redirect=Lw%3D%3D'
API_PADRAO = 'https://apisunr.before.com.br'
CANAL_REVENDA = 6
CATEGORIA_INICIAL = 'ics'
# Rotas que o documento manda ler sempre (e os POPs que ele cita pelo nome).
ROTAS_OBRIGATORIAS = (
    'saiba/post/novidades-da-semana-parceiro-lojas',
    'operacao-de-lojas/post/procedimento-operacional-padrao-vivo-pop',
    'pop/post/pop-guia-de-fidelidade-e-movimentacoes',
    'fixa/post/pop-manual-de-processos-da-fixa',
    'sap/post/pop-manual-sap-lojas-parceiras-ea',
)
TEMPO = 30                     # segundos por pedido
POR_PAGINA = 50
MAX_PAGINAS = 80               # por listagem (a API pode repetir a última página)
MAX_DETALHES = 600             # matérias lidas por inteiro numa leitura; o resto fica para a próxima (cursor)
MAX_ANEXO = 25 * 1024 * 1024
MAX_PAGINAS_ANEXO = 120
MAX_IMAGEM = 6 * 1024 * 1024
ESPERAS = (1, 3, 9)            # segundos entre as tentativas de um pedido que falhou por erro técnico
UA = 'Mozilla/5.0 (compatible; PortalRedeConfianca/1.0; leitura agendada)'


class AcessoRecusado(Exception):
    """O portal recusou a conta (senha, bloqueio, perfil). O robô pausa e avisa; não tenta de novo sozinho."""


class PedeVerificacao(Exception):
    """O portal pediu código ou verificação em duas etapas. O robô pausa e avisa."""


class FalhaTecnica(Exception):
    """Rede, tempo esgotado ou erro do servidor. Tenta no próximo horário; nunca pede senha por isso."""


class ConsultaRecusada(FalhaTecnica):
    """A API recusou a consulta (campo ou argumento que ela não conhece) — não é rede nem senha."""


# ---------------------------------------------------------------------------
# Endereços
# ---------------------------------------------------------------------------
def _origem(url):
    partes = urlsplit((url or '').strip() or LOGIN_PADRAO)
    if partes.scheme not in ('http', 'https') or not partes.netloc:
        partes = urlsplit(LOGIN_PADRAO)
    return f'{partes.scheme}://{partes.netloc}'


def endereco_do_login(url):
    return f'{_origem(url)}/_sys/portal-login/login.php'


def base_do_portal(url):
    return f'{_origem(url)}/_sys/portal/'


def rota_da_materia(url, categoria, slug):
    return f'{base_do_portal(url)}#/{categoria}/post/{slug}'


_PARAMETRO_SECRETO = re.compile(r'token|sig|signature|expires?|key|auth|credential|session|hash|policy|^x-amz-|^x-goog-',
                                re.IGNORECASE)


def sem_token(url):
    """O endereço sem token, assinatura ou validade na consulta (o arquivo continua achável, o segredo não fica)."""
    url = (url or '').strip()
    if not url:
        return ''
    partes = urlsplit(url)
    consulta = [(k, v) for k, v in parse_qsl(partes.query, keep_blank_values=True) if not _PARAMETRO_SECRETO.search(k)]
    return urlunsplit((partes.scheme, partes.netloc, partes.path, urlencode(consulta), partes.fragment))


# ---------------------------------------------------------------------------
# Texto da matéria
# ---------------------------------------------------------------------------
_BLOCOS = {'p', 'div', 'br', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'ul', 'ol', 'section', 'article',
           'blockquote', 'hr'}


class _Leitura(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes, self.links, self._fora = [], [], 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style'):
            self._fora += 1
        if tag in _BLOCOS:
            self.partes.append('\n')
        if tag == 'li':
            self.partes.append('• ')
        if tag in ('td', 'th'):
            self.partes.append(' | ')
        alvo = attrs.get('href') if tag == 'a' else attrs.get('src') if tag in ('iframe', 'embed', 'source', 'video') else None
        if alvo and not alvo.startswith(('mailto:', 'tel:', 'javascript:', '#')):
            self.links.append((tag, alvo))

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self._fora:
            self._fora -= 1
        if tag in _BLOCOS:
            self.partes.append('\n')

    def handle_data(self, data):
        if not self._fora:
            self.partes.append(data)


def texto_do_html(conteudo):
    """(texto, [(tipo, endereço)]) de uma matéria em HTML."""
    leitor = _Leitura()
    try:
        leitor.feed(conteudo or '')
        leitor.close()
    except Exception:  # noqa: BLE001 — HTML quebrado: o que deu para ler vale
        pass
    texto = ''.join(leitor.partes).replace('\xa0', ' ')
    texto = re.sub(r'[ \t]+', ' ', texto)
    texto = re.sub(r' *\n *', '\n', texto)
    texto = re.sub(r'\n{3,}', '\n\n', texto).strip()
    return texto, leitor.links


_SEM_DOWNLOAD = re.compile(
    r'n[ãa]o (?:é |e )?(?:permitid[oa]|autorizad[oa]) (?:o |fazer o |realizar o )?(?:download|baixar)|'
    r'proibid[oa] (?:o |fazer o )?(?:download|baixar)|vedad[oa] (?:o )?(?:download|baixar)|'
    r'n[ãa]o (?:fa[çc]a|realize|efetue) (?:o )?download|n[ãa]o baix(?:e|ar) (?:o|este|esse|os)|'
    r'n[ãa]o (?:pode|deve)m? ser baixad', re.IGNORECASE)


def pede_sem_download(texto):
    return bool(_SEM_DOWNLOAD.search(texto or ''))


def e_anexo(endereco):
    caminho = urlsplit(endereco).path.lower()
    return caminho.endswith(('.pdf', '.docx', '.pptx', '.xlsx')) or '/arquivo' in caminho or '/download' in caminho


# ---------------------------------------------------------------------------
# Seções
# ---------------------------------------------------------------------------
_SECOES = (
    (r'\bic ?1\b|^servi[çc]os', 'IC1 Serviços'),
    (r'\bic ?2\b|^produtos', 'IC2 Produtos'),
    (r'\bic ?3\b|multiplicador de qualidade', 'IC3 Multiplicador de Qualidade'),
    (r'\bic ?4\b|experi[êe]ncia vivo', 'IC4 Experiência Vivo'),
    (r'\bic ?5\b|^procedimentos', 'IC5 Procedimentos'),
    (r'\bic ?6\b|bonifica[çc][õo]es|campanhas', 'IC6 Bonificações e Campanhas'),
    (r'\bpops?\b|procedimento operacional', 'POP'),
    (r'se ?liga', 'Se Liga'),
    (r'alerta', 'Alerta Máximo'),
    (r'ofertas?', 'Ofertas Vigentes'),
    (r'b2b', 'Guia B2B'),
    (r'novidades', 'Novidades da Semana'),
    (r'v[íi]deo', 'Vídeos'),
    (r'tabela', 'Tabelas'),
)


def secao_de(*textos):
    for texto in textos:
        alvo = re.sub(r'[-_]+', ' ', (texto or '').strip().lower())
        if not alvo:
            continue
        for padrao, rotulo in _SECOES:
            if re.search(padrao, alvo):
                return rotulo
    return next((t.strip() for t in textos if t and t.strip()), 'Outros')[:120]


# ---------------------------------------------------------------------------
# Datas e vigência
# ---------------------------------------------------------------------------
def data_de(valor):
    """date de '2026-12-18', '18/12/2026', '18/12/26' ou None."""
    texto = str(valor or '').strip()
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', texto)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r'(\d{1,2})/(\d{1,2})/(\d{2,4})', texto)
        if m:
            ano = int(m.group(3))
            return date(ano + 2000 if ano < 100 else ano, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return None


def vigencia_de(valor):
    """(inicio, fim) de um texto de vigência: 'de 01/12/2026 a 31/12/2026', 'até 31/12/2026', '2026-12-31'."""
    texto = str(valor or '')
    datas = [d for d in (data_de(x.group(0)) for x in re.finditer(r'\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}', texto)) if d]
    if not datas:
        return None, None
    if len(datas) >= 2:
        return min(datas[:2]), max(datas[:2])
    if re.search(r'\b(a partir|desde|in[íi]cio)\b', texto, re.IGNORECASE):
        return datas[0], None
    return None, datas[0]


def vigente_de(valor):
    if isinstance(valor, bool):
        return valor
    texto = str(valor if valor is not None else '').strip().lower()
    if texto in ('1', 'true', 's', 'sim', 'vigente', 'ativo'):
        return True
    if texto in ('0', 'false', 'n', 'nao', 'não', 'encerrado', 'inativo', 'expirado'):
        return False
    return None


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------
Q_CATEGORIAS = ('query Categorias($modulo: String!) { categorias(modulo: $modulo, categoriaId: 0, ativo: "1", '
                'paginate: 1000) { data { id categoria slug subcategorias { id categoria slug } } } }')
# Com as categorias que ficam dentro das subcategorias (24/12/2026). Se a API recusar, vale a de cima.
Q_CATEGORIAS_FUNDA = Q_CATEGORIAS.replace(
    'subcategorias { id categoria slug }',
    'subcategorias { id categoria slug subcategorias { id categoria slug subcategorias { id categoria slug } } }')
Q_LISTA = ('query Lista($modulo: String!, $canal: Int, $categoriaSlug: String, $uf: [String], $paginate: Int, '
           '$page: Int) { noticias(modulo: $modulo, canal: $canal, categoriaSlug: $categoriaSlug, uf: $uf, '
           'paginate: $paginate, page: $page, ativo: "1") { current_page per_page total data { id titulo slug resumo '
           'vigente vigencia data_publicacao categoria { descricao: categoria slug } } } }')
# A mesma lista com as capas (sm é a do portal; md, maior, para o carrossel e a matéria aberta).
Q_LISTA_IMAGEM = Q_LISTA.replace('data { id titulo slug resumo ',
                                 'data { id titulo slug resumo sm: imagem(resolucao: "330x186") '
                                 'md: imagem(resolucao: "660x371") ')
Q_MATERIA = ('query Materia($modulo: String!, $canal: Int, $slug: String, $uf: [String]) { noticias(modulo: $modulo, '
             'canal: $canal, slug: $slug, uf: $uf, ativo: "1") { data { id titulo slug resumo vigente vigencia '
             'data_publicacao conteudo categoria { descricao: categoria slug } } } }')
# A matéria com o que a página dela mostra (os mesmos campos e apelidos do portal: expira, hora, quem publicou, tags,
# leitura obrigatória). Se a API recusar, volta para a Q_MATERIA e segue.
Q_MATERIA_COMPLETA = Q_MATERIA.replace(
    'conteudo categoria { descricao: categoria slug } } } }',
    'conteudo categoria { descricao: categoria slug } dataExpiracao: data_expiracao hora_publicacao '
    'informe: informe_comercial leitura_obrigatoria prazo_leitura dias_restantes user: publicadoPor { nome: us_nome } '
    'tags { descricao: tag slug } } } }')

_RECUSA = re.compile(r'senha|inv[áa]lid|incorret|bloquead|n[ãa]o autorizad|n[ãa]o encontrad|inexistente|inativ|'
                     r'expirad|sem permiss|negad|perfil', re.IGNORECASE)
_VERIFICACAO = re.compile(r'c[óo]digo|verifica[çc][ãa]o|duas etapas|2 etapas|dois fatores|2fa|mfa|otp|token de acesso|'
                          r'autenticador|sms', re.IGNORECASE)


# Os banners do portal (carrossel da página inicial, informativo e Vivo em Pauta): a mesma consulta "midias" do portal.
# O carrossel e o Vivo em Pauta vão na API principal (/graphql); o informativo, na da revista (/graphql/revista).
Q_BANNERS = ('query midias($modulo: String!, $uf: String, $tipoMidia: TipoMidia, $paginate: Int, $canal: Int) { '
             'midia: midias(modulo: $modulo, uf: $uf, tipo_midia: $tipoMidia, paginate: $paginate, canal: $canal, '
             'ativo: true) { data { id midia imagem link tab: tipo_link } } }')
API_DO_BANNER = {'banner_vivo': ('/graphql/revista', '/graphql')}
API_DO_BANNER_PADRAO = ('/graphql', '/graphql/revista')


def _http_padrao():
    import requests
    sessao = requests.Session()
    sessao.headers.update({'User-Agent': UA, 'Accept': 'application/json, text/html;q=0.9'})
    return sessao


class Leitor:
    """Uma sessão no Conteúdos Vivo. ``entrar()`` antes de tudo."""

    def __init__(self, url, canal, uf, login, senha, http=None, api=API_PADRAO, espera=time.sleep, tentativas=4):
        self.url, self.canal, self.uf = url or LOGIN_PADRAO, int(canal or CANAL_REVENDA), (uf or 'ES').upper()
        self.login, self._senha = (login or '').strip(), senha or ''
        self.http = http or _http_padrao()
        self.api = (api or API_PADRAO).rstrip('/')
        self.espera, self.tentativas = espera, max(1, int(tentativas))
        self.token = self.modulo = ''
        self.com_imagem = True          # vira False se a API recusar a lista com imagem
        self.materia_completa = True    # vira False se a API recusar a matéria com os campos da página

    # -- pedidos ---------------------------------------------------------
    def _pedir(self, metodo, url, **kw):
        kw.setdefault('timeout', TEMPO)
        ultimo = None
        for segundos in ((0,) + ESPERAS)[:self.tentativas]:
            if segundos:
                self.espera(segundos)
            try:
                r = getattr(self.http, metodo)(url, **kw)
            except Exception as exc:  # noqa: BLE001 — rede, DNS, tempo
                ultimo = f'{type(exc).__name__}: {exc}'
                continue
            if r.status_code >= 500 or r.status_code == 429:
                ultimo = f'HTTP {r.status_code}'
                continue
            return r
        raise FalhaTecnica(f'O Conteúdos Vivo não respondeu ({ultimo}) depois de {self.tentativas} tentativa(s).')

    @staticmethod
    def _json(r):
        try:
            return r.json()
        except Exception:  # noqa: BLE001
            return None

    # -- entrada ---------------------------------------------------------
    def entrar(self):
        if not self.login or not self._senha:
            raise AcessoRecusado('Login e senha do Conteúdos Vivo não estão configurados.')
        r = self._pedir('post', endereco_do_login(self.url), data={
            'acao': 'logar', 'canal': str(self.canal), 'uf': self.uf, 'us_login': self.login, 'senha': self._senha})
        dados = self._json(r) or {}
        token = dados.get('access_token') if isinstance(dados, dict) else None
        if r.status_code < 400 and token:
            self.token = token
            self.modulo = str(dados.get('revista_canal') or 'revista')
            return True
        mensagem = ''
        if isinstance(dados, dict):
            mensagem = str(dados.get('error') or dados.get('message') or dados.get('mensagem') or '')[:300]
        if _VERIFICACAO.search(mensagem):
            raise PedeVerificacao(mensagem or 'O portal pediu verificação.')
        if r.status_code in (400, 401, 403, 404, 422) or _RECUSA.search(mensagem):
            raise AcessoRecusado(mensagem or f'O portal recusou o acesso (HTTP {r.status_code}).')
        raise FalhaTecnica(mensagem or f'Resposta inesperada do login (HTTP {r.status_code}).')

    def _endereco_graphql(self, caminho='/graphql/revista'):
        sufixo = f'?estado={self.uf}' if self.modulo == 'syscor' else ''
        return f'{self.api}{caminho}{sufixo}'

    def graphql(self, consulta, variaveis, de_novo=True, caminho='/graphql/revista'):
        r = self._pedir('post', self._endereco_graphql(caminho), json={'query': consulta, 'variables': variaveis},
                        headers={'Authorization': f'Bearer {self.token}', 'Accept': 'application/json'})
        dados = self._json(r)
        if r.status_code in (401, 403) or (isinstance(dados, dict) and any(
                'unauthenticated' in str(e).lower() or 'unauthorized' in str(e).lower() for e in dados.get('errors') or [])):
            if de_novo:                     # a sessão venceu no meio da leitura: entra de novo uma vez
                self.entrar()
                return self.graphql(consulta, variaveis, de_novo=False, caminho=caminho)
            raise AcessoRecusado('A sessão foi recusada pela API do Conteúdos Vivo.')
        if not isinstance(dados, dict):
            raise FalhaTecnica(f'A API do Conteúdos Vivo respondeu algo que não é JSON (HTTP {r.status_code}).')
        if dados.get('errors') and not dados.get('data'):
            raise ConsultaRecusada('A API do Conteúdos Vivo recusou a consulta: '
                               + '; '.join(str(e.get('message', e))[:160] for e in dados['errors'][:3]))
        return dados.get('data') or {}

    def _base(self):
        return {'modulo': self.modulo, 'canal': self.canal, 'uf': [self.uf]}

    # -- o portal --------------------------------------------------------
    def categorias(self):
        """[(slug, nome)] de todas as categorias ativas, com as de dentro delas; [] se a API não aceitar a consulta."""
        dados = {}
        for consulta in (Q_CATEGORIAS_FUNDA, Q_CATEGORIAS):
            try:
                dados = self.graphql(consulta, {'modulo': self.modulo})
            except FalhaTecnica as exc:
                logger.warning('Conteúdos Vivo: categorias não vieram: %s', exc)
                continue
            if (dados.get('categorias') or {}).get('data'):
                break
        if not dados:
            return []
        saida, vistos = [], set()

        def junta(categorias):
            for x in categorias or []:
                slug = (x.get('slug') or '').strip()
                if slug and slug not in vistos:
                    vistos.add(slug)
                    saida.append((slug, (x.get('categoria') or slug).strip()))
                junta(x.get('subcategorias'))

        junta((dados.get('categorias') or {}).get('data'))
        if CATEGORIA_INICIAL not in vistos:
            saida.insert(0, (CATEGORIA_INICIAL, 'ICs'))
        return saida

    def listar(self, categoria=None):
        """As matérias de uma categoria (ou de todas), página a página. Para quando a página vem vazia ou repete."""
        vistos, saida = set(), []
        for pagina in range(1, MAX_PAGINAS + 1):
            variaveis = self._base() | {'paginate': POR_PAGINA, 'page': pagina}
            if categoria:
                variaveis['categoriaSlug'] = categoria
            try:
                bloco = (self.graphql(Q_LISTA_IMAGEM if self.com_imagem else Q_LISTA, variaveis).get('noticias') or {})
            except ConsultaRecusada:
                if not self.com_imagem:
                    raise
                logger.warning('Conteúdos Vivo: a lista com imagem foi recusada; segue sem imagem.')
                self.com_imagem = False
                bloco = (self.graphql(Q_LISTA, variaveis).get('noticias') or {})
            itens = [x for x in (bloco.get('data') or []) if x.get('slug')]
            novos = [x for x in itens if x['slug'] not in vistos]
            if not novos:
                break
            for x in novos:
                vistos.add(x['slug'])
                saida.append(x)
            total, por = int(bloco.get('total') or 0), int(bloco.get('per_page') or POR_PAGINA)
            if total and pagina * por >= total:
                break
        return saida

    def materia(self, slug):
        variaveis = self._base() | {'slug': slug}
        try:
            dados = self.graphql(Q_MATERIA_COMPLETA if self.materia_completa else Q_MATERIA, variaveis)
        except ConsultaRecusada:
            if not self.materia_completa:
                raise
            logger.warning('Conteúdos Vivo: a matéria com os campos da página foi recusada; segue com a simples.')
            self.materia_completa = False
            dados = self.graphql(Q_MATERIA, variaveis)
        lista = ((dados.get('noticias') or {}).get('data') or [])
        return next((x for x in lista if x.get('slug') == slug), lista[0] if lista else None)

    def banners(self, tipo, quantos=10):
        """Os banners ativos de um tipo (banner_principal, banner_vivo, pauta). Tenta a API que o portal usa e depois a
        outra; recusa ou 401 aqui vira ``ConsultaRecusada`` (nunca entra de novo nem pausa o robô por causa disso)."""
        variaveis = {'modulo': self.modulo, 'uf': self.uf, 'tipoMidia': tipo, 'paginate': int(quantos),
                     'canal': self.canal}
        motivos = []
        for caminho in API_DO_BANNER.get(tipo, API_DO_BANNER_PADRAO):
            try:
                dados = self.graphql(Q_BANNERS, variaveis, de_novo=False, caminho=caminho)
            except (FalhaTecnica, AcessoRecusado) as exc:
                motivos.append(f'{caminho}: {str(exc)[:120]}')
                continue
            return [x for x in ((dados.get('midia') or {}).get('data') or []) if isinstance(x, dict)]
        raise ConsultaRecusada(f'Os banners ({tipo}) não vieram: ' + '; '.join(motivos))

    def anexo(self, endereco):
        """Os bytes de um anexo (até MAX_ANEXO), ou None. O endereço pode ser temporário: nunca é guardado assim."""
        try:
            r = self._pedir('get', urljoin(base_do_portal(self.url), endereco),
                            headers={'Authorization': f'Bearer {self.token}'}, stream=True)
        except FalhaTecnica:
            return None
        if r.status_code != 200:
            return None
        tamanho = int(r.headers.get('Content-Length') or 0) if hasattr(r, 'headers') else 0
        if tamanho > MAX_ANEXO:
            return None
        dados = r.content
        return dados if len(dados) <= MAX_ANEXO else None

    def baixar(self, endereco, destino, limite):
        """Grava o arquivo em ``destino``, aos pedaços (manual de mais de 100 MB não cabe na memória). True se veio."""
        endereco = urljoin(base_do_portal(self.url), endereco)
        cabecalho = {'Authorization': f'Bearer {self.token}'} if self._e_do_portal(endereco) else {}
        try:
            r = self._pedir('get', endereco, headers=cabecalho, stream=True)
        except FalhaTecnica:
            return False
        if r.status_code != 200 or int(r.headers.get('Content-Length') or 0) > limite:
            return False
        total = 0
        with open(destino, 'wb') as saida:
            for pedaco in r.iter_content(1024 * 1024):
                total += len(pedaco)
                if total > limite:
                    return False
                saida.write(pedaco)
        return total > 0

    def _e_do_portal(self, endereco):
        host = urlsplit(endereco).netloc.lower()
        return bool(host) and host in {urlsplit(self.api).netloc.lower(), urlsplit(_origem(self.url)).netloc.lower()}

    def imagem(self, endereco):
        """Os bytes da capa (até MAX_IMAGEM), ou None. Sem o token: o portal usa o endereço direto no <img>."""
        endereco = endereco_da_imagem(endereco, self.url)
        if not endereco:
            return None
        try:
            r = self._pedir('get', endereco, headers={'Accept': 'image/*'}, stream=True)
            if r.status_code in (401, 403) and self.token and self._e_do_portal(endereco):
                # imagem do próprio portal que pede login: o token só vai para o host do portal ou da API
                r = self._pedir('get', endereco, headers={'Accept': 'image/*', 'Authorization': f'Bearer {self.token}'},
                                stream=True)
        except FalhaTecnica:
            return None
        tipo = (r.headers.get('Content-Type') or '') if hasattr(r, 'headers') else ''
        if r.status_code != 200 or (tipo and not tipo.lower().startswith('image/')):
            return None
        if int((r.headers.get('Content-Length') if hasattr(r, 'headers') else 0) or 0) > MAX_IMAGEM:
            return None
        dados = b''
        for pedaco in (r.iter_content(65536) if hasattr(r, 'iter_content') else [r.content]):
            dados += pedaco or b''
            if len(dados) > MAX_IMAGEM:          # sem Content-Length: para de ler ao passar do limite
                return None
        return dados or None


def endereco_da_imagem(valor, url_portal=LOGIN_PADRAO):
    """O endereço absoluto da capa ("" se não houver). Aceita o que vem da lista (md, sm) ou o próprio endereço."""
    if isinstance(valor, dict):
        valor = next((valor.get(k) for k in ('md', 'sm') if isinstance(valor.get(k), str) and valor.get(k).strip()), '')
    valor = (valor or '').strip() if isinstance(valor, str) else ''
    if not valor or valor.startswith('data:'):
        return ''
    if valor.startswith('//'):
        return 'https:' + valor
    if not valor.startswith(('http://', 'https://')):
        return urljoin(base_do_portal(url_portal), valor)
    return valor


def texto_do_pdf(dados):
    """O texto de um PDF, página a página ('' se não der para ler)."""
    if not dados or not dados[:5].startswith(b'%PDF'):
        return ''
    try:
        import pypdfium2
        pdf = pypdfium2.PdfDocument(dados)
    except Exception:  # noqa: BLE001
        return ''
    try:
        paginas = []
        for n in range(min(len(pdf), MAX_PAGINAS_ANEXO)):
            texto = pdf[n].get_textpage().get_text_bounded().replace('\r\n', '\n')
            texto = re.sub(r'\n\s*\n+', '\n', texto).strip()
            if texto:
                paginas.append(texto)
        return '\n\n'.join(paginas)
    except Exception:  # noqa: BLE001
        return ''
    finally:
        pdf.close()

