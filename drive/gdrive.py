"""Cliente do Google Drive — dois modos de autenticação.

Degrada com elegância: sem credencial configurada tudo levanta
``DriveNaoConfigurado`` e as telas mostram o guia de configuração em vez de
quebrar (mesmo padrão do resto do portal com serviços externos).

**Conta de serviço** (padrão, server-to-server): a empresa compartilha as
pastas com o e-mail da conta de serviço. Ela só enxerga o que foi compartilhado
com ela. Para ver TODOS os arquivos de uma conta existe a delegação em todo o
domínio — que exige Google Workspace (Admin console). Config em settings:

    GOOGLE_DRIVE_SA_FILE   caminho do JSON da chave da service account, OU
    GOOGLE_DRIVE_SA_JSON   o próprio JSON (conteúdo) da chave
    GOOGLE_DRIVE_IMPERSONATE  (opcional) e-mail para delegação em todo o domínio

**Conta própria (OAuth)**: para quem NÃO tem Workspace. O dono da conta
autoriza o portal uma vez na tela de consentimento do Google e o portal guarda
um refresh token; a partir daí age como ele e enxerga o Meu Drive inteiro, sem
precisar compartilhar pasta nenhuma. Configurado em /drive/configuracao/.

O fluxo OAuth é feito com HTTP direto (montar a URL de consentimento e trocar o
código por token são duas chamadas simples). Assim o portal não ganha a
dependência `google-auth-oauthlib` só para isso — `google-auth`, que já está no
requirements, dá conta de renovar o token sozinho a partir do refresh token.
"""
import io
import json
import logging
import os
import threading

from django.conf import settings

logger = logging.getLogger(__name__)

SCOPES = ['https://www.googleapis.com/auth/drive']
FOLDER_MIME = 'application/vnd.google-apps.folder'

# Endpoints do OAuth do Google (fluxo de código de autorização).
OAUTH_AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
OAUTH_TOKEN_URL = 'https://oauth2.googleapis.com/token'
OAUTH_REVOKE_URL = 'https://oauth2.googleapis.com/revoke'

# A raiz do "Meu Drive" na API é o id literal 'root'.
RAIZ_MEU_DRIVE = 'root'

# Campos pedidos à API em cada arquivo/pasta.
FIELDS = ('id,name,mimeType,size,modifiedTime,createdTime,iconLink,thumbnailLink,'
          'webViewLink,webContentLink,parents,trashed,version,'
          'lastModifyingUser(displayName,emailAddress),owners(displayName),md5Checksum,'
          'shortcutDetails(targetId,targetMimeType)')

SHORTCUT_MIME = 'application/vnd.google-apps.shortcut'

_lock = threading.Lock()
_geracao = 0          # sobe a cada resetar(): os clientes das outras threads ficam velhos


class DriveError(Exception):
    """Falha genérica ao falar com o Google Drive."""


class DriveNaoConfigurado(DriveError):
    """Credencial do Google Drive ausente/ inválida."""


# ─── Autenticação ────────────────────────────────────────────────────────────

def _config():
    """DriveConfig (id=1), sem quebrar se a tabela ainda não existir.

    É lida duas vezes por chamada ao Google (credencial configurada? mudou?).
    Isso só pesava porque a subida da árvore fazia uma chamada por arquivo;
    com os pais vindo em lote (`pais_de`), sobram poucas chamadas por tela e
    a leitura pode continuar direta — assim a troca de credencial pela tela
    vale na hora, sem janela de configuração velha.
    """
    try:
        from .models import DriveConfig
        return DriveConfig.objects.filter(pk=1).first()
    except Exception:
        return None


def configurado() -> bool:
    """Há credencial — conta própria conectada, JSON na tela ou no .env?"""
    cfg = _config()
    if cfg and cfg.usa_conta_propria:
        return cfg.oauth_pronto
    if cfg and cfg.sa_json:
        return True
    return bool((getattr(settings, 'GOOGLE_DRIVE_SA_JSON', '') or '').strip()
                or (getattr(settings, 'GOOGLE_DRIVE_SA_FILE', '') or '').strip())


def _marca():
    """Impressão digital BARATA da credencial vigente (não lê o arquivo).

    Serve para refazer o cliente quando o SUPERADMIN troca a chave pela tela —
    mesmo em outro worker do gunicorn, que só vê a mudança pelo banco.
    """
    cfg = _config()
    if cfg and cfg.usa_conta_propria:
        ts = cfg.oauth_conectado_em.isoformat() if cfg.oauth_conectado_em else ''
        # O refresh token não entra na marca: ela vai para log/erro e nada que
        # identifique o segredo pode passar por aí. Conta + data já mudam
        # sempre que a conexão é refeita.
        return f'oauth:{cfg.oauth_client_id}:{cfg.oauth_email}:{ts}'
    if cfg and cfg.sa_json:
        ts = cfg.atualizado_em.isoformat() if cfg.atualizado_em else ''
        return f'db:{cfg.sa_json.name}:{cfg.impersonate_email}:{ts}'
    return 'env:' + '|'.join([
        (getattr(settings, 'GOOGLE_DRIVE_SA_JSON', '') or '')[:24],
        getattr(settings, 'GOOGLE_DRIVE_SA_FILE', '') or '',
        getattr(settings, 'GOOGLE_DRIVE_IMPERSONATE', '') or '',
    ])


def _credenciais():
    """Credencial vigente: conta própria (OAuth) ou conta de serviço."""
    cfg = _config()
    if cfg and cfg.usa_conta_propria:
        return _credenciais_oauth(cfg)

    from google.oauth2 import service_account

    info, arquivo, subject = None, '', ''
    if cfg and cfg.sa_json:
        try:
            cfg.sa_json.open('rb')
            dados = cfg.sa_json.read()
            cfg.sa_json.close()
            info = json.loads(dados.decode('utf-8'))
        except Exception as exc:  # noqa: BLE001
            raise DriveNaoConfigurado(f'Credencial enviada inválida: {exc}')
        subject = (cfg.impersonate_email or '').strip()
    else:
        raw = (getattr(settings, 'GOOGLE_DRIVE_SA_JSON', '') or '').strip()
        arquivo = (getattr(settings, 'GOOGLE_DRIVE_SA_FILE', '') or '').strip()
        subject = (getattr(settings, 'GOOGLE_DRIVE_IMPERSONATE', '') or '').strip()
        if raw.startswith('{'):
            info = json.loads(raw)
        elif raw and not arquivo and os.path.exists(raw):
            arquivo = raw

    if info is not None:
        cred = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    elif arquivo and os.path.exists(arquivo):
        cred = service_account.Credentials.from_service_account_file(arquivo, scopes=SCOPES)
    else:
        raise DriveNaoConfigurado('Credencial do Google Drive não configurada.')

    if subject:
        cred = cred.with_subject(subject)
    return cred


def _credenciais_oauth(cfg):
    """Credencial de usuário a partir do refresh token guardado.

    `google-auth` renova o access token sozinho quando ele vence — só precisa
    do refresh token, do client id e do segredo.
    """
    from google.oauth2.credentials import Credentials

    if not cfg.oauth_pronto:
        raise DriveNaoConfigurado(
            'Conta Google não conectada. Vá em Drive → Configuração e clique '
            'em "Conectar minha conta Google".')
    return Credentials(
        token=None,
        refresh_token=cfg.oauth_refresh_token,
        client_id=cfg.oauth_client_id,
        client_secret=cfg.oauth_client_secret,
        token_uri=OAUTH_TOKEN_URL,
        scopes=SCOPES,
    )


# ─── OAuth: consentimento e troca de código ──────────────────────────────────

def url_de_consentimento(client_id, redirect_uri, state):
    """A URL para onde mandar o dono da conta autorizar o portal.

    `access_type=offline` + `prompt=consent` são o que garantem o refresh
    token: sem os dois, uma segunda autorização volta sem refresh token e a
    conexão morre quando o access token vence (uma hora depois).
    """
    from urllib.parse import urlencode

    return OAUTH_AUTH_URL + '?' + urlencode({
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': ' '.join(SCOPES),
        'access_type': 'offline',
        'prompt': 'consent',
        'include_granted_scopes': 'true',
        'state': state,
    })


def trocar_codigo(codigo, client_id, client_secret, redirect_uri):
    """Troca o código do callback por tokens. Devolve o dict do Google."""
    import requests

    try:
        resp = requests.post(OAUTH_TOKEN_URL, timeout=30, data={
            'code': codigo,
            'client_id': client_id,
            'client_secret': client_secret,
            'redirect_uri': redirect_uri,
            'grant_type': 'authorization_code',
        })
    except Exception as exc:  # noqa: BLE001
        raise DriveError(f'Falha ao falar com o Google: {exc}') from exc

    dados = {}
    try:
        dados = resp.json()
    except Exception:  # noqa: BLE001
        pass
    if resp.status_code != 200:
        # `error_description` do Google é texto de diagnóstico, não segredo.
        motivo = dados.get('error_description') or dados.get('error') or resp.text[:200]
        raise DriveError(f'O Google recusou a autorização: {motivo}')
    if not dados.get('refresh_token'):
        raise DriveError(
            'O Google não devolveu o refresh token. Isso acontece quando a conta '
            'já havia autorizado o app antes: remova o acesso em '
            'myaccount.google.com/permissions e conecte de novo.')
    return dados


def revogar(refresh_token):
    """Desfaz a autorização no lado do Google. Falha em silêncio."""
    import requests

    try:
        requests.post(OAUTH_REVOKE_URL, timeout=15,
                      data={'token': refresh_token})
    except Exception:  # noqa: BLE001
        pass


_por_thread = threading.local()


def service():
    """Cliente da API v3, um por thread — refeito se a credencial mudar.

    O cliente do Google fala por um httplib2, que não aguenta duas threads ao mesmo tempo
    (o portal roda com threads no gunicorn desde 25/11/2026, e o ZIP baixa em paralelo).
    """
    if not configurado():
        raise DriveNaoConfigurado('Credencial do Google Drive não configurada.')
    marca = _marca()
    if getattr(_por_thread, 'service', None) is None or getattr(_por_thread, 'marca', None) != marca \
            or getattr(_por_thread, 'geracao', None) != _geracao:
        from googleapiclient.discovery import build
        _por_thread.service = build('drive', 'v3', credentials=_credenciais(), cache_discovery=False)
        _por_thread.marca = marca
        _por_thread.geracao = _geracao
    return _por_thread.service


def resetar():
    """Esquece os clientes (chamado após trocar a credencial pela tela): cada thread refaz o seu."""
    global _geracao
    with _lock:
        _geracao += 1
    _por_thread.service = None


def testar_conexao():
    """(ok, mensagem) — usada na tela de configuração."""
    if not configurado():
        return False, 'Credencial não configurada. Siga o guia do Google Cloud Console.'
    try:
        sobre = service().about().get(fields='user(emailAddress),storageQuota').execute()
        email = (sobre.get('user') or {}).get('emailAddress', '?')
        return True, f'Conectado como {email}.'
    except DriveError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f'Falha ao conectar: {exc}'


def _params():
    """Parâmetro aceito por TODA chamada de arquivo (get, update, create…).

    `includeItemsFromAllDrives` ficava aqui junto e só existe em `files.list`.
    Nas outras, a biblioteca do Google recusa o parâmetro ao MONTAR a
    requisição (TypeError), antes de `_executar` poder traduzir o erro — e
    abrir pasta, abrir arquivo ou baixar virava erro 500.
    """
    return {'supportsAllDrives': True}


def _params_lista():
    """Parâmetros de `files.list`: aí sim cabe incluir os Drives Compartilhados."""
    return {'supportsAllDrives': True, 'includeItemsFromAllDrives': True}


def _executar(req):
    """Executa uma chamada, traduzindo erros da API para DriveError."""
    try:
        return req.execute()
    except DriveNaoConfigurado:
        raise
    except Exception as exc:  # noqa: BLE001
        from googleapiclient.errors import HttpError
        if isinstance(exc, HttpError):
            raise DriveError(f'Google Drive respondeu {exc.resp.status}: {exc._get_reason()}') from exc
        raise DriveError(str(exc)) from exc


# ─── Leitura ─────────────────────────────────────────────────────────────────

# ── Cache: cada ida ao Google custa ~1 s ───────────────────────────────────
# Abrir uma subpasta pedia o mesmo id três vezes (validar que está dentro da
# raiz, resolver a permissão e montar a trilha) e o "voltar" pagava tudo de
# novo. Nome e pai de uma pasta quase não mudam, então ficam guardados; as
# ações que os mudam (renomear, mover, lixeira) esquecem o id na hora.
TTL_META = 900
TTL_LISTA = 60          # a listagem muda o tempo todo: cache curto, e só a 1ª página
CAMPOS_LEVES = 'id,name,parents,mimeType'
# Abaixo disso o lote não compensa (montá-lo custa mais que os pedidos soltos).
MINIMO_PARA_LOTE = 4


def _cache():
    from django.core.cache import cache
    return cache


def _chave_meta(file_id):
    return f'drive:meta:{file_id}'


def _versao_da_lista(folder_id):
    """Número que entra na chave da listagem. Mudar de número aposenta as
    chaves antigas de uma vez — mais simples (e portátil) que sair apagando
    chave por combinação de ordem/tamanho/página."""
    return _cache().get(f'drive:lista:v:{folder_id}') or 0


def _chave_lista(folder_id, order, page_size, trashed, apenas_pastas):
    return (f'drive:lista:{folder_id}:{_versao_da_lista(folder_id)}:'
            f'{order}:{page_size}:{int(trashed)}:{int(apenas_pastas)}')


def esquecer(*ids):
    """Tira do cache o que acabou de mudar (nome, pai, conteúdo da pasta)."""
    cache = _cache()
    for file_id in ids:
        if not file_id:
            continue
        cache.delete(_chave_meta(file_id))
        chave = f'drive:lista:v:{file_id}'
        try:
            cache.incr(chave)
        except ValueError:                      # ainda não existia
            cache.set(chave, 1, TTL_META)


def meta_leve(file_id, usar_cache=True):
    """``{id, name, parents, mimeType}`` de um item — do cache quando possível."""
    if not file_id:
        return None
    cache, chave = _cache(), _chave_meta(file_id)
    if usar_cache:
        guardado = cache.get(chave)
        if guardado is not None:
            return guardado
    try:
        # Passa por `obter` de propósito: é a porta que os testes substituem
        # pelo Drive falso — um `service()` direto aqui furaria o dublê.
        meta = obter(file_id, fields=CAMPOS_LEVES)
    except DriveError:
        return None
    leve = {'id': meta.get('id') or file_id, 'name': meta.get('name', ''),
            'parents': meta.get('parents') or [], 'mimeType': meta.get('mimeType', '')}
    cache.set(chave, leve, TTL_META)
    return leve


def metas_leves(ids):
    """``{id: meta leve}`` de vários itens: o que está no cache sai de graça, o
    resto vai num `batch` só."""
    cache = _cache()
    achados, faltando = {}, []
    for file_id in dict.fromkeys(i for i in ids if i):
        guardado = cache.get(_chave_meta(file_id))
        if guardado is not None:
            achados[file_id] = guardado
        else:
            faltando.append(file_id)
    if not faltando:
        return achados

    def guardar(request_id, resposta, excecao):
        if excecao is None and resposta is not None:
            leve = {'id': resposta.get('id') or request_id, 'name': resposta.get('name', ''),
                    'parents': resposta.get('parents') or [],
                    'mimeType': resposta.get('mimeType', '')}
            achados[request_id] = leve
            cache.set(_chave_meta(request_id), leve, TTL_META)

    for inicio in range(0, len(faltando), LOTE_MAXIMO):
        pedaco = faltando[inicio:inicio + LOTE_MAXIMO]
        if len(pedaco) < MINIMO_PARA_LOTE:
            # Um ida-e-volta por item é mais barato que montar o lote — e é o
            # caminho que passa por `obter`, que os testes substituem.
            for file_id in pedaco:
                leve = meta_leve(file_id)
                if leve is not None:
                    achados[file_id] = leve
            continue
        try:
            servico = service()
            lote = servico.new_batch_http_request(callback=guardar)
            for file_id in pedaco:
                lote.add(servico.files().get(fileId=file_id, fields=CAMPOS_LEVES, **_params()),
                         request_id=file_id)
            lote.execute()
        except Exception as exc:  # noqa: BLE001
            logger.debug('Lote de metadados indisponível (%s); indo um a um.', exc)
        # O lote pode voltar vazio (ids que o Google não conhece, dublê sem
        # `batch`): o que não veio ainda tem a chance do caminho um a um.
        for file_id in pedaco:
            if file_id in achados:
                continue
            leve = meta_leve(file_id)
            if leve is not None:
                achados[file_id] = leve
    return achados


def listar(folder_id, page_token=None, page_size=100, trashed=False, apenas_pastas=False,
           order='folder,name'):
    """Filhos diretos de uma pasta (pastas primeiro por padrão). Paginado.

    A primeira página fica guardada por ``TTL_LISTA``: é o que faz o "voltar"
    responder na hora. As páginas seguintes não entram no cache (têm token) e
    quem escreve na pasta chama ``esquecer(folder_id)``.
    """
    cache = _cache()
    chave = _chave_lista(folder_id, order, page_size, trashed, apenas_pastas)
    if not page_token:
        guardado = cache.get(chave)
        if guardado is not None:
            return guardado[0], guardado[1]

    q = f"'{folder_id}' in parents and trashed={str(trashed).lower()}"
    if apenas_pastas:
        q += f" and mimeType='{FOLDER_MIME}'"
    resp = _executar(service().files().list(
        q=q, pageSize=page_size, pageToken=page_token, orderBy=order,
        fields=f'nextPageToken, files({FIELDS})', **_params_lista()))
    itens, prox = resp.get('files', []), resp.get('nextPageToken')
    if not page_token:
        cache.set(chave, (itens, prox), TTL_LISTA)
        # De quebra, cada filho listado já entra no cache de metadados: descer
        # uma pasta depois disso não custa nada.
        for item in itens:
            cache.set(_chave_meta(item['id']),
                      {'id': item['id'], 'name': item.get('name', ''),
                       'parents': item.get('parents') or [folder_id],
                       'mimeType': item.get('mimeType', '')}, TTL_META)
    return itens, prox


def obter(file_id, fields=FIELDS):
    return _executar(service().files().get(fileId=file_id, fields=fields, **_params()))


# ── Quantos itens tem cada pasta (01/12/2026) ───────────────────────────────
# A grade mostra "3 arquivos · 2 pastas" (ou "vazia") em cada pasta. Contar é
# listar os filhos: um pedido por pasta seria uma ida ao Google (~1 s) por
# cartão. Então: o que está no cache sai de graça e o resto vai num `batch` só
# (até 100 pastas por chamada). A chave leva a versão da listagem da pasta —
# enviar/criar/mover/excluir nela (``esquecer``) já aposenta a contagem velha.
TTL_CONTAGEM = 600
TETO_CONTAGEM = 1000     # uma página do Google; acima disso a tela mostra "1000+"
PAGINA_DA_GRADE = 60     # o tamanho de página da grade (drive/views.py)


_ORDENS_DA_GRADE = ('folder,name', 'folder,name desc', 'folder,modifiedTime desc', 'folder,modifiedTime',
                    'folder,quotaBytesUsed desc', 'folder,quotaBytesUsed')


def _contar(itens, tem_mais=False):
    pastas = sum(1 for i in itens if i.get('mimeType') == FOLDER_MIME)
    return {'arquivos': len(itens) - pastas, 'pastas': pastas, 'mais': bool(tem_mais)}


def contagens(ids, so_cache=False):
    """``{id: {'arquivos': n, 'pastas': m, 'mais': bool}}`` dos filhos diretos de cada pasta.

    ``so_cache=True`` não vai ao Google: devolve só o que já se sabe (a tela usa
    para desenhar na hora e pede o resto depois). Pasta que o Google não
    respondeu fica de fora — quem chama mostra sem contagem. Sabido = contagem
    guardada ou a 1ª página da listagem guardada sem 2ª página (pasta aberta há
    pouco); tudo lido do cache em duas idas, para qualquer número de pastas.
    """
    cache = _cache()
    ids = list(dict.fromkeys(i for i in ids if i))
    if not ids:
        return {}
    versoes = cache.get_many([f'drive:lista:v:{i}' for i in ids])
    chaves, das_listas = {}, {}
    for i in ids:
        v = versoes.get(f'drive:lista:v:{i}') or 0
        chaves[i] = f'drive:contagem:{i}:{v}'
        das_listas[i] = [f'drive:lista:{i}:{v}:{order}:{tamanho}:0:0'
                         for order in _ORDENS_DA_GRADE for tamanho in (PAGINA_DA_GRADE, 100)]
    guardados = cache.get_many(list(chaves.values()) + [k for ks in das_listas.values() for k in ks])
    achados, faltando = {}, []
    for i in ids:
        valor = guardados.get(chaves[i])
        if valor is None:
            for k in das_listas[i]:
                lista = guardados.get(k)
                if lista is not None and not lista[1]:
                    valor = _contar(lista[0])
                    break
        if valor is not None:
            achados[i] = valor
        else:
            faltando.append(i)
    if so_cache or not faltando:
        return achados

    novos = {}

    def guardar(request_id, resposta, excecao):
        if excecao is None and resposta is not None:
            novos[request_id] = _contar(resposta.get('files', []), resposta.get('nextPageToken'))

    for inicio in range(0, len(faltando), LOTE_MAXIMO):
        pedaco = faltando[inicio:inicio + LOTE_MAXIMO]
        if len(pedaco) >= MINIMO_PARA_LOTE:
            try:
                servico = service()
                lote = servico.new_batch_http_request(callback=guardar)
                for folder_id in pedaco:
                    lote.add(servico.files().list(
                        q=f"'{folder_id}' in parents and trashed=false", pageSize=TETO_CONTAGEM,
                        fields='nextPageToken, files(mimeType)', **_params_lista()), request_id=folder_id)
                lote.execute()
            except Exception as exc:  # noqa: BLE001
                logger.debug('Lote de contagens indisponível (%s); indo um a um.', exc)
        # Poucas pastas (ou o lote falhou / dublê sem `batch`): pela `listar`, na mesma página de 60 que
        # a grade abre — a listagem fica no cache para quando a pessoa entrar na pasta.
        for folder_id in pedaco:
            if folder_id in novos:
                continue
            try:
                itens, prox = listar(folder_id, page_size=PAGINA_DA_GRADE)
            except DriveError:
                continue
            if prox:
                try:
                    resp = _executar(service().files().list(
                        q=f"'{folder_id}' in parents and trashed=false", pageSize=TETO_CONTAGEM,
                        fields='nextPageToken, files(mimeType)', **_params_lista()))
                    itens, prox = resp.get('files', []), resp.get('nextPageToken')
                except Exception:  # noqa: BLE001 — fica o "60+" da primeira página
                    pass
            novos[folder_id] = _contar(itens, prox)
    if novos:
        cache.set_many({chaves[i]: v for i, v in novos.items()}, TTL_CONTAGEM)
    achados.update(novos)
    return achados


def cadeia(file_id, ate_root=None, limite=30):
    """Sobe pelos pais uma vez só e devolve ``[meta leve, ...]`` do item ao topo.

    É a subida única que `ancestrais`, `dentro_de` e `caminho` compartilham —
    com o cache, uma pasta já visitada não custa chamada nenhuma.
    """
    cadeia_, atual, visto = [], file_id, set()
    for _ in range(limite):
        if not atual or atual in visto:
            break
        visto.add(atual)
        meta = meta_leve(atual)
        if meta is None:
            break
        cadeia_.append(meta)
        if ate_root and meta['id'] == ate_root:
            break
        pais = meta.get('parents') or []
        atual = pais[0] if pais else None
    return cadeia_


def ancestrais(file_id, limite=30):
    """Cadeia de ids do próprio arquivo subindo pelos ``parents`` até o topo.

    Base do controle contra URL direta (RNF05): valida a que setor um arquivo
    pertence. Limitado em profundidade para nunca virar loop.
    """
    return [meta['id'] for meta in cadeia(file_id, limite=limite)]


def dentro_de(file_id, root_id):
    """``file_id`` é, ou está abaixo de, ``root_id``?"""
    if not file_id or not root_id:
        return False
    if file_id == root_id:
        return True
    # Para de subir assim que encontra a raiz: pasta funda não paga a árvore toda.
    return any(meta['id'] == root_id for meta in cadeia(file_id, ate_root=root_id))


def caminho(file_id, ate_root=None, limite=30):
    """Lista [(id, nome), ...] do root (ou topo) até o item — para breadcrumbs."""
    trilha = [(meta['id'], meta['name']) for meta in cadeia(file_id, ate_root, limite)]
    return list(reversed(trilha))


def baixar(file_id, preview=False):
    """(BytesIO, nome, mimetype).

    Google Docs/Sheets/Slides são exportados: para ``preview`` vira PDF (bom para
    ver no navegador); para download vira o Office equivalente (docx/xlsx/pptx).
    """
    meta = obter(file_id, fields='id,name,mimeType')
    mime = meta.get('mimeType', '')
    svc = service()
    if mime.startswith('application/vnd.google-apps'):
        if preview:
            alvo_mime, ext = 'application/pdf', '.pdf'
        else:
            export = {
                'application/vnd.google-apps.document':
                    ('application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.docx'),
                'application/vnd.google-apps.spreadsheet':
                    ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', '.xlsx'),
                'application/vnd.google-apps.presentation':
                    ('application/vnd.openxmlformats-officedocument.presentationml.presentation', '.pptx'),
            }
            alvo_mime, ext = export.get(mime, ('application/pdf', '.pdf'))
        req = svc.files().export_media(fileId=file_id, mimeType=alvo_mime)
        nome = meta['name'] + ext
    else:
        req = svc.files().get_media(fileId=file_id, **_params())
        nome, alvo_mime = meta['name'], mime or 'application/octet-stream'

    return _baixar_em_pedacos(req), nome, alvo_mime


# Download em pedaços para um arquivo temporário: até EM_MEMORIA_ATE fica na memória, o resto
# vai para o disco. Antes o arquivo inteiro ia para a memória (e era copiado de novo no
# `.read()` de quem chamava): um vídeo de 500 MB pelo "Baixar", pelo ZIP ou pelo "Usar
# localmente" ocupava mais de 1 GB do worker — o bastante para derrubar o portal (25/11/2026).
EM_MEMORIA_ATE = 8 * 1024 * 1024
PEDACO_DOWNLOAD = 4 * 1024 * 1024


def _baixar_em_pedacos(req):
    """O conteúdo num arquivo temporário (memória até 8 MB, depois disco), já no começo."""
    import tempfile

    from googleapiclient.http import MediaIoBaseDownload

    buf = tempfile.SpooledTemporaryFile(max_size=EM_MEMORIA_ATE)
    downloader = MediaIoBaseDownload(buf, req, chunksize=PEDACO_DOWNLOAD)
    done = False
    try:
        while not done:
            _, done = downloader.next_chunk()
    except Exception as exc:  # noqa: BLE001
        buf.close()
        raise DriveError(f'Falha no download: {exc}') from exc
    buf.seek(0)
    return buf


_baixar_para_memoria = _baixar_em_pedacos     # nome antigo (testes e chamadas antigas)


def exportar(file_id, mime_alvo):
    """Bytes de um arquivo nativo do Google (Doc, Planilha…) exportado para `mime_alvo`.

    `export_media` não aceita `supportsAllDrives`: passar o parâmetro quebra ao
    montar a requisição — o mesmo tipo de erro que já derrubou o Meu Drive.
    """
    req = service().files().export_media(fileId=file_id, mimeType=mime_alvo)
    buf = _baixar_em_pedacos(req)
    try:
        return buf.read()            # exportação do Google é pequena (limite de 10 MB dele)
    finally:
        buf.close()


def converter_para_pdf(file_id, mime_google, nome=''):
    """PDF de um Word/Excel/PowerPoint, convertido pelo próprio Google Drive.

    Copia o arquivo como Doc/Planilha/Apresentação, exporta a cópia em PDF e
    apaga a cópia — que sai mesmo quando a exportação falha. Com a conta
    própria, a cópia vai para a raiz, e não para a pasta da equipe, onde
    apareceria por alguns segundos. Conta de serviço não tem cota para guardar
    a cópia na raiz dela: aí a cópia herda a pasta do original.
    """
    corpo = {'name': f'Visualização temporária do portal — {nome}'[:200], 'mimeType': mime_google}
    cfg = _config()
    if cfg and cfg.usa_conta_propria:
        corpo['parents'] = [RAIZ_MEU_DRIVE]
    copia = _executar(service().files().copy(fileId=file_id, fields='id', body=corpo, **_params()))
    try:
        return exportar(copia['id'], 'application/pdf')
    finally:
        try:
            excluir_definitivo(copia['id'])
        except DriveError:
            try:
                para_lixeira(copia['id'])
            except DriveError as exc:
                logger.warning('Cópia temporária de visualização não removida (%s): %s',
                               copia['id'], exc)


def pai_de(file_id):
    """Primeira pasta-pai de um item: '' no topo, None quando o Google não respondeu.

    A diferença importa para o cache da lixeira: o topo pode ser guardado; uma
    falha passageira, não — esconderia os itens daquela pasta por minutos.
    """
    meta = meta_leve(file_id)
    if meta is None:
        return None
    return (meta.get('parents') or [''])[0]


# O `batch` do Google aceita até 100 sub-pedidos por chamada.
LOTE_MAXIMO = 100


def pais_de(ids):
    """{id: pasta-pai} de vários itens de uma vez, pelo `batch` do Google.

    Mesma resposta de `pai_de` para cada item ('' no topo), só que sem pagar um
    ida-e-volta por arquivo: 60 itens levavam ~21 s um a um e levam ~1,2 s num
    lote só. O id que o Google não responder fica de fora do dicionário — quem
    chama decide (o cache da subida, por exemplo, não guarda falha).
    """
    metas = metas_leves(ids)
    return {file_id: (meta.get('parents') or [''])[0] for file_id, meta in metas.items()}


def baixar_trecho(file_id, inicio, fim):
    """Bytes de `inicio` a `fim` (inclusive): vídeo e áudio tocam sem baixar o arquivo todo."""
    req = service().files().get_media(fileId=file_id, **_params())
    req.headers['Range'] = f'bytes={inicio}-{fim}'
    return _executar(req)


_raizes = {}


def id_da_raiz():
    """O id real do "Meu Drive" da conta conectada.

    A API aceita o apelido 'root' para listar, mas os `parents` dos arquivos
    trazem o id verdadeiro. Sem ele a trilha de navegação mostrava "Meu Drive"
    duas vezes. Guardado por credencial: trocar de conta troca a raiz.
    """
    marca = _marca()
    if marca not in _raizes:
        try:
            _raizes[marca] = obter(RAIZ_MEU_DRIVE, fields='id').get('id', '')
        except DriveError:
            return ''
    return _raizes[marca]


def revisoes(file_id):
    resp = _executar(service().revisions().list(
        fileId=file_id,
        fields='revisions(id,modifiedTime,size,keepForever,lastModifyingUser(displayName))'))
    return resp.get('revisions', [])


def buscar(nome='', mime='', page_token=None, page_size=50, so_pastas=None):
    """Busca por nome (contains) opcionalmente filtrada por tipo. O recorte por
    setor/pasta é feito no back (por descendência), nunca só aqui.

    ``so_pastas`` (10/12/2026): True = só pastas; False = só arquivos; None = os dois.
    """
    partes = ['trashed=false']
    if nome:
        seguro = nome.replace("'", "\\'")
        partes.append(f"name contains '{seguro}'")
    if mime:
        partes.append(f"mimeType='{mime}'")
    if so_pastas is True:
        partes.append(f"mimeType='{FOLDER_MIME}'")
    elif so_pastas is False:
        partes.append(f"mimeType!='{FOLDER_MIME}'")
    resp = _executar(service().files().list(
        q=' and '.join(partes), pageSize=page_size, pageToken=page_token,
        orderBy='modifiedTime desc', fields=f'nextPageToken, files({FIELDS})', **_params_lista()))
    return resp.get('files', []), resp.get('nextPageToken')


def listar_lixeira(page_token=None, page_size=100):
    resp = _executar(service().files().list(
        q='trashed=true', pageSize=page_size, pageToken=page_token,
        orderBy='modifiedTime desc', fields=f'nextPageToken, files({FIELDS})', **_params_lista()))
    return resp.get('files', []), resp.get('nextPageToken')


# ─── Escrita ─────────────────────────────────────────────────────────────────

def criar_pasta(nome, parent_id):
    body = {'name': nome, 'mimeType': FOLDER_MIME, 'parents': [parent_id]}
    novo = _executar(service().files().create(body=body, fields=FIELDS, **_params()))
    esquecer(parent_id)                      # a pasta nova precisa aparecer já
    return novo


def enviar(nome, mimetype, stream, parent_id):
    from googleapiclient.http import MediaIoBaseUpload
    media = MediaIoBaseUpload(stream, mimetype=mimetype or 'application/octet-stream', resumable=True)
    body = {'name': nome, 'parents': [parent_id]}
    novo = _executar(service().files().create(body=body, media_body=media, fields=FIELDS, **_params()))
    esquecer(parent_id)                      # quem acabou de enviar tem que ver
    return novo


def nova_versao(file_id, stream, mimetype=None):
    """Substitui o conteúdo — o Google guarda a anterior como revisão (RF20)."""
    from googleapiclient.http import MediaIoBaseUpload
    media = MediaIoBaseUpload(stream, mimetype=mimetype or 'application/octet-stream', resumable=True)
    return _executar(service().files().update(fileId=file_id, media_body=media, fields=FIELDS, **_params()))


def renomear(file_id, novo_nome):
    resposta = _executar(service().files().update(
        fileId=file_id, body={'name': novo_nome}, fields=FIELDS, **_params()))
    esquecer(file_id, pai_de(file_id))
    return resposta


def mover(file_id, novo_parent, parent_atual=None):
    if not parent_atual:
        meta = obter(file_id, fields='parents')
        parent_atual = ','.join(meta.get('parents') or [])
    resposta = _executar(service().files().update(
        fileId=file_id, addParents=novo_parent, removeParents=parent_atual,
        fields=FIELDS, **_params()))
    esquecer(file_id, novo_parent, *(parent_atual or '').split(','))
    return resposta


def para_lixeira(file_id, trashed=True):
    pai = pai_de(file_id)
    resposta = _executar(service().files().update(
        fileId=file_id, body={'trashed': trashed}, fields=FIELDS, **_params()))
    esquecer(file_id, pai)
    return resposta


def excluir_definitivo(file_id):
    pai = pai_de(file_id)
    resposta = _executar(service().files().delete(fileId=file_id, **_params()))
    esquecer(file_id, pai)
    return resposta
