"""Google Agenda: cada pessoa conecta a própria conta (OAuth 2.0) e vê os compromissos dela em /agenda/.

Só leitura e só para a dona da conta: os compromissos são buscados na hora (cache de 2 minutos), não são gravados no
banco e não aparecem para quem consulta a agenda ou a disponibilidade dela. Mesmo desenho do Canva (apresentacoes/canva.py).

Conferido na documentação do Google (developers.google.com/identity/protocols/oauth2/web-server e /workspace/calendar):
- `access_type=offline` + `prompt=consent` é o que devolve o refresh token; na renovação ele não volta, o antigo continua;
- a pessoa pode desmarcar permissões na tela do Google: o que valeu vem em `scope`;
- com o app em "Testing", o Google derruba a conexão a cada 7 dias (aí ela conecta de novo);
- o endereço de retorno é comparado letra por letra e precisa ser https (menos em localhost).

As mensagens das exceções são para a pessoa ler e nunca levam token, código ou segredo (nem no log).
"""
import base64
import hashlib
import hmac
import logging
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import quote, urlencode, urlsplit

import httpx
from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.utils import timezone

from assistente.crypto import cifrar, decifrar

from .models import ConfigGoogleAgenda, ContaGoogleAgenda

logger = logging.getLogger(__name__)

URL_AUTORIZACAO = 'https://accounts.google.com/o/oauth2/v2/auth'
URL_TOKEN = 'https://oauth2.googleapis.com/token'
URL_REVOGAR = 'https://oauth2.googleapis.com/revoke'
URL_API = 'https://www.googleapis.com/calendar/v3'
ESCOPO_EVENTOS = 'https://www.googleapis.com/auth/calendar.events.readonly'
ESCOPO_LISTA = 'https://www.googleapis.com/auth/calendar.calendarlist.readonly'
ESCOPOS = f'{ESCOPO_EVENTOS} {ESCOPO_LISTA}'

TEMPO_LIMITE = httpx.Timeout(12.0, connect=6.0)
MARGEM = timedelta(minutes=3)
VALIDADE_ESTADO = timedelta(minutes=15)
CACHE_SEGUNDOS = 120
MAX_DIAS = 100
MAX_AGENDAS = 30          # guardadas da conta
MAX_PAGINAS = 4           # de 250 compromissos por agenda e período
COR_PADRAO = '#4285f4'

MSG_NAO_CONFIGURADO = 'O Google Agenda ainda não foi configurado no portal. Fale com o administrador.'
MSG_EXPIRADA = 'A conexão com o Google expirou ou foi retirada. Conecte de novo.'
MSG_REDE = 'Não foi possível falar com o Google agora. Tente de novo em instantes.'

_RE_COR = re.compile(r'^#[0-9a-fA-F]{6}$')


class GoogleErro(Exception):
    """Falha ao falar com o Google. A mensagem é amigável."""


class GoogleNaoConfigurado(GoogleErro):
    """Falta o Client ID ou o segredo."""


class GoogleNaoConectado(GoogleErro):
    """A pessoa não conectou, ou a conexão foi revogada."""


class _Recusado(GoogleErro):
    """O Google recusou o código ou o refresh token (invalid_grant)."""


# ---------------------------------------------------------------------------------------------- HTTP
def _cliente():
    # Ponto único de saída para a rede: os testes trocam por um httpx.MockTransport.
    return httpx.Client(timeout=TEMPO_LIMITE, follow_redirects=False)


def _requisitar(metodo, url, **kw):
    try:
        with _cliente() as c:
            return c.request(metodo, url, **kw)
    except httpx.HTTPError as exc:
        # Só o tipo: a exceção do httpx carrega a requisição, com os cabeçalhos.
        logger.warning('Google Agenda: falha de rede em %s %s (%s)', metodo, urlsplit(url).netloc, exc.__class__.__name__)
        raise GoogleErro(MSG_REDE) from None


def _json(resposta):
    try:
        dados = resposta.json()
    except ValueError:
        return {}
    return dados if isinstance(dados, dict) else {}


def _codigo(resposta):
    erro = _json(resposta).get('error')
    if isinstance(erro, dict):
        erro = erro.get('status') or erro.get('code')
    return re.sub(r'[^A-Za-z0-9_.-]', '', str(erro or ''))[:60]


def _decifrar(valor):
    if not valor:
        return ''
    try:
        return decifrar(valor) or ''
    except Exception:  # noqa: BLE001 — SECRET_KEY trocada
        return ''


# ---------------------------------------------------------------------------------------------- configuração
def _credenciais():
    """(client_id, segredo); vazios enquanto a migração não rodou ou ninguém cadastrou."""
    try:
        with transaction.atomic():
            cfg = ConfigGoogleAgenda.objects.filter(pk=1).first()
    except DatabaseError:
        return '', ''
    if not cfg:
        return '', ''
    return cfg.client_id.strip(), _decifrar(cfg.client_secret_cifrado)


def configurado():
    return all(_credenciais())


def _exigir_credenciais():
    cid, segredo = _credenciais()
    if not (cid and segredo):
        raise GoogleNaoConfigurado(MSG_NAO_CONFIGURADO)
    return cid, segredo


def salvar_config(client_id, segredo, por):
    """Grava o Client ID; segredo vazio mantém o atual."""
    cfg, _ = ConfigGoogleAgenda.objects.get_or_create(pk=1)
    cfg.client_id = str(client_id or '').strip()[:200]
    if str(segredo or '').strip():
        cfg.client_secret_cifrado = cifrar(str(segredo).strip()[:500])
    cfg.atualizado_por = por
    cfg.save()
    return cfg


def endereco_de_retorno(request, caminho):
    """O endereço cadastrado no Google. Atrás do proxy o Django enxerga http; fora de localhost é sempre https."""
    url = request.build_absolute_uri(caminho)
    nome = (urlsplit(url).hostname or '')
    if nome not in ('localhost', '127.0.0.1') and url.startswith('http://'):
        url = 'https://' + url[len('http://'):]
    return url


def conta(user):
    """A conta da pessoa, ou None (inclusive se a tabela ainda não existe)."""
    try:
        with transaction.atomic():
            return ContaGoogleAgenda.objects.filter(user=user).first()
    except DatabaseError:
        return None


# ---------------------------------------------------------------------------------------------- OAuth
def desafio_pkce(verificador):
    return base64.urlsafe_b64encode(hashlib.sha256(verificador.encode('ascii')).digest()).rstrip(b'=').decode('ascii')


def url_de_autorizacao(user, retorno):
    cid, _ = _exigir_credenciais()
    verificador, estado = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    with transaction.atomic():
        c, _ = ContaGoogleAgenda.objects.select_for_update().get_or_create(user=user)
        c.estado, c.verificador_cifrado, c.estado_em = estado, cifrar(verificador), timezone.now()
        c.save(update_fields=['estado', 'verificador_cifrado', 'estado_em', 'atualizado_em'])
    return URL_AUTORIZACAO + '?' + urlencode({
        'client_id': cid, 'redirect_uri': retorno, 'response_type': 'code', 'scope': ESCOPOS, 'state': estado,
        'access_type': 'offline', 'prompt': 'consent', 'code_challenge': desafio_pkce(verificador),
        'code_challenge_method': 'S256'}, quote_via=quote)


def _pedir_token(campos):
    r = _requisitar('POST', URL_TOKEN, data=campos, headers={'Accept': 'application/json'})
    if r.status_code == 200:
        dados = _json(r)
        if dados.get('access_token'):
            return dados
        raise GoogleErro('O Google respondeu de um jeito inesperado. Tente de novo.')
    codigo = _codigo(r)
    logger.warning('Google Agenda: token recusado (%s, HTTP %s, %s)', campos.get('grant_type'), r.status_code, codigo or '-')
    if codigo in ('invalid_client', 'unauthorized_client'):
        raise GoogleErro('O Google recusou as credenciais do portal. O administrador precisa conferir o Client ID e o segredo.')
    if codigo == 'redirect_uri_mismatch':
        raise GoogleErro('O endereço de retorno não está cadastrado no Google. Avise o administrador.')
    if r.status_code == 429 or r.status_code >= 500:
        raise GoogleErro(MSG_REDE)
    raise _Recusado(MSG_EXPIRADA)


def _aplicar_tokens(c, dados):
    c.access_token_cifrado = cifrar(str(dados['access_token']))
    if dados.get('refresh_token'):          # na renovação normalmente não vem: o antigo continua valendo
        c.refresh_token_cifrado = cifrar(str(dados['refresh_token']))
    try:
        validade = int(dados.get('expires_in') or 3600)
    except (TypeError, ValueError):
        validade = 3600
    c.expira_em = timezone.now() + timedelta(seconds=max(validade, 60))
    if dados.get('scope'):
        c.escopos = str(dados['scope'])[:500]


def concluir_autorizacao(user, code, state, retorno):
    """A volta do Google: confere o `state`, troca o código, confere as permissões e guarda tudo cifrado."""
    cid, segredo = _exigir_credenciais()
    state = str(state or '')
    with transaction.atomic():
        c = ContaGoogleAgenda.objects.select_for_update().filter(user=user).first()
        vale = bool(c and c.estado and state and hmac.compare_digest(c.estado.encode(), state.encode())
                    and c.estado_em and timezone.now() - c.estado_em < VALIDADE_ESTADO)
        verificador = _decifrar(c.verificador_cifrado) if vale else ''
        if vale:                             # valem uma vez só, mesmo que a troca falhe
            c.estado = c.verificador_cifrado = ''
            c.save(update_fields=['estado', 'verificador_cifrado', 'atualizado_em'])
    code = str(code or '').strip()
    if not verificador or not code or len(code) > 4000:
        raise GoogleErro('Não deu para confirmar a conexão com o Google (o pedido expirou ou foi aberto em outra aba). Tente de novo.')
    try:
        dados = _pedir_token({'grant_type': 'authorization_code', 'code': code, 'code_verifier': verificador,
                              'client_id': cid, 'client_secret': segredo, 'redirect_uri': retorno})
    except _Recusado:
        raise GoogleErro('O Google não aceitou a autorização (ela pode ter expirado). Tente de novo.') from None
    if ESCOPO_EVENTOS not in str(dados.get('scope') or ESCOPOS).split():
        _revogar(dados.get('refresh_token') or dados['access_token'])
        raise GoogleErro('Faltou marcar a permissão de ver os compromissos na tela do Google. Conecte de novo e deixe-a marcada.')
    with transaction.atomic():
        c = ContaGoogleAgenda.objects.select_for_update().get(user=user)
        c.refresh_token_cifrado = ''         # conta trocada: o refresh da anterior não pode sobrar
        _aplicar_tokens(c, dados)
        c.email, c.agendas = '', []
        c.save()
    try:
        atualizar_agendas(user)
    except GoogleErro:                       # a lista de agendas é um extra: sem ela vale a principal
        pass
    return conta(user)


def _revogar(token):
    if not token:
        return
    try:
        _requisitar('POST', URL_REVOGAR, data={'token': token})
    except GoogleErro:
        pass


def desconectar(user):
    """Retira a autorização no Google (melhor esforço) e apaga a conta do portal."""
    c = conta(user)
    if not c:
        return False
    token = _decifrar(c.refresh_token_cifrado) or _decifrar(c.access_token_cifrado)
    c.delete()
    _revogar(token)
    return True


def _fresco(c):
    return bool(c.access_token_cifrado and c.expira_em and c.expira_em - timezone.now() > MARGEM)


def _token(user, forcar=False, visto=''):
    """(token, cifrado) válido. Renova com a linha travada: duas telas ao mesmo tempo não renovam duas vezes."""
    c = conta(user)
    if not c or not c.conectada:
        raise GoogleNaoConectado('Conecte a sua conta do Google.')
    if not forcar and _fresco(c):
        token = _decifrar(c.access_token_cifrado)
        if token:
            return token, c.access_token_cifrado
    cid, segredo = _exigir_credenciais()
    with transaction.atomic():
        c = ContaGoogleAgenda.objects.select_for_update().filter(user=user).first()
        if not c or not c.conectada:
            raise GoogleNaoConectado('Conecte a sua conta do Google.')
        if _fresco(c) and c.access_token_cifrado != visto:
            token = _decifrar(c.access_token_cifrado)
            if token:
                return token, c.access_token_cifrado
        refresh, dados = _decifrar(c.refresh_token_cifrado), None
        if refresh:
            try:
                dados = _pedir_token({'grant_type': 'refresh_token', 'refresh_token': refresh, 'client_id': cid,
                                      'client_secret': segredo})
            except _Recusado:
                dados = None
        if dados:
            _aplicar_tokens(c, dados)
            c.save(update_fields=['access_token_cifrado', 'refresh_token_cifrado', 'expira_em', 'escopos', 'atualizado_em'])
            return str(dados['access_token']), c.access_token_cifrado
        _derrubar(c)
    raise GoogleNaoConectado(MSG_EXPIRADA)


def _derrubar(c):
    c.access_token_cifrado = c.refresh_token_cifrado = ''
    c.expira_em = None
    c.save(update_fields=['access_token_cifrado', 'refresh_token_cifrado', 'expira_em', 'atualizado_em'])


# ---------------------------------------------------------------------------------------------- API
def _ler(token, caminho, params):
    return _requisitar('GET', URL_API + caminho, params=params,
                       headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json'})


def _cor(valor):
    return valor if isinstance(valor, str) and _RE_COR.match(valor) else COR_PADRAO


def atualizar_agendas(user):
    """Relê a lista de agendas da conta, mantendo o que a pessoa ligou e desligou."""
    token, visto = _token(user)
    r = _ler(token, '/users/me/calendarList', {'maxResults': 250})
    if r.status_code == 401:
        token, visto = _token(user, forcar=True, visto=visto)
        r = _ler(token, '/users/me/calendarList', {'maxResults': 250})
    if r.status_code != 200:                 # permissão da lista desmarcada: segue só com a principal
        logger.info('Google Agenda: lista de agendas respondeu HTTP %s', r.status_code)
        return None
    c = ContaGoogleAgenda.objects.get(user=user)
    antes = {a.get('id'): a.get('ligado') for a in c.agendas or []}
    novas = []
    for a in _json(r).get('items') or []:
        if not isinstance(a, dict) or not a.get('id'):
            continue
        principal = bool(a.get('primary'))
        novas.append({'id': str(a['id'])[:300], 'nome': str(a.get('summaryOverride') or a.get('summary') or a['id'])[:120],
                      'cor': _cor(a.get('backgroundColor')), 'principal': principal,
                      'ligado': antes.get(a['id'], principal or bool(a.get('selected')))})
        if principal:
            c.email = str(a['id'])[:254]
    novas.sort(key=lambda a: (not a['principal'], not a['ligado'], a['nome'].lower()))
    c.agendas = novas[:MAX_AGENDAS]
    c.save(update_fields=['agendas', 'email', 'atualizado_em'])
    return c.agendas


def escolher_agendas(user, ids):
    """Liga só as agendas marcadas (as que são da conta)."""
    c = conta(user)
    if not c or not c.conectada:
        raise GoogleNaoConectado('Conecte a sua conta do Google.')
    ids = {str(i) for i in ids}
    c.agendas = [{**a, 'ligado': a['id'] in ids} for a in c.agendas or []]
    c.save(update_fields=['agendas', 'atualizado_em'])
    return c.agendas


def _um_evento(ev, agenda):
    if not isinstance(ev, dict) or ev.get('status') == 'cancelled' or ev.get('eventType') == 'workingLocation':
        return None
    if any(isinstance(p, dict) and p.get('self') and p.get('responseStatus') == 'declined' for p in ev.get('attendees') or []):
        return None                          # convite que a própria pessoa recusou
    ini, fim = ev.get('start') or {}, ev.get('end') or {}
    dia_todo = bool(ini.get('date'))
    comeco = ini.get('date') or ini.get('dateTime')
    if not comeco:
        return None

    def link(campo):
        v = str(ev.get(campo) or '')
        return v if v.startswith('https://') else ''
    return {'id': 'g-' + hashlib.sha1(f"{agenda['id']}|{ev.get('id')}".encode()).hexdigest()[:16],
            'title': str(ev.get('summary') or '(sem título)')[:300], 'start': comeco,
            'end': fim.get('date') or fim.get('dateTime') or comeco, 'allDay': dia_todo, 'color': agenda['cor'],
            'editable': False,
            'extendedProps': {'google': True, 'event_type': 'google', 'type_display': 'Google Agenda', 'is_owner': False,
                              'agenda': agenda['nome'], 'location': str(ev.get('location') or '')[:300],
                              'description': re.sub(r'<[^>]+>', ' ', str(ev.get('description') or ''))[:1500].strip(),
                              'link': link('hangoutLink'), 'abrir': link('htmlLink')}}


def _da_agenda(token, agenda, ini, fim):
    """(status, eventos) de uma agenda. Não toca no banco: roda em threads."""
    eventos, pagina = [], ''
    for _ in range(MAX_PAGINAS):
        params = {'singleEvents': 'true', 'orderBy': 'startTime', 'maxResults': 250, 'timeMin': ini.isoformat(),
                  'timeMax': fim.isoformat(), 'timeZone': 'America/Sao_Paulo'}
        if pagina:
            params['pageToken'] = pagina
        r = _ler(token, f"/calendars/{quote(agenda['id'], safe='')}/events", params)
        if r.status_code != 200:
            return r.status_code, eventos
        dados = _json(r)
        eventos += [e for e in (_um_evento(x, agenda) for x in dados.get('items') or []) if e]
        pagina = str(dados.get('nextPageToken') or '')
        if not pagina:
            break
    return 200, eventos


def eventos(user, ini, fim):
    """Os compromissos do Google da pessoa no período, no formato do calendário."""
    c = conta(user)
    if not c or not c.conectada:
        raise GoogleNaoConectado('Conecte a sua conta do Google.')
    if fim <= ini or fim - ini > timedelta(days=MAX_DIAS):
        return []
    agendas = ([a for a in c.agendas if a.get('ligado')] if c.agendas
               else [{'id': 'primary', 'nome': 'Google', 'cor': COR_PADRAO}])
    if not agendas:
        return []
    marca = '|'.join([str(c.criado_em.timestamp()), c.email, ini.isoformat(), fim.isoformat()] + [a['id'] for a in agendas])
    chave = f'agenda_google_{user.pk}_{hashlib.sha1(marca.encode()).hexdigest()}'
    pronto = cache.get(chave)
    if pronto is not None:
        return pronto
    token, visto = _token(user)
    for tentativa in (1, 2):
        with ThreadPoolExecutor(max_workers=min(6, len(agendas))) as pool:
            partes = list(pool.map(lambda a: _da_agenda(token, a, ini, fim), agendas))
        if tentativa == 1 and any(s == 401 for s, _ in partes):
            token, visto = _token(user, forcar=True, visto=visto)
            continue
        break
    if all(s != 200 for s, _ in partes):
        pior = partes[0][0]
        logger.warning('Google Agenda: leitura recusada (HTTP %s)', pior)
        if pior == 401:
            with transaction.atomic():
                atual = ContaGoogleAgenda.objects.select_for_update().filter(user=user).first()
                if atual:
                    _derrubar(atual)
            raise GoogleNaoConectado(MSG_EXPIRADA)
        if pior == 403:
            raise GoogleErro('O Google não liberou a leitura agora. Se continuar, desconecte e conecte de novo.')
        raise GoogleErro(MSG_REDE)
    saida = [e for _, lista in partes for e in lista]     # agenda que falhou sozinha não derruba as outras
    if all(s == 200 for s, _ in partes):
        cache.set(chave, saida, CACHE_SEGUNDOS)
    return saida
