"""Cliente HTTP da API do Tangerino (Sólides Ponto).

São dois serviços diferentes, com hosts distintos e o mesmo token:

* ``employer``  -> cadastros, ajustes/afastamentos (inclusive FÉRIAS)
* ``punch``     -> marcações de ponto

Regra de ouro deste módulo: **o portal nunca pode quebrar porque o Tangerino
caiu**. Toda função de leitura devolve um valor neutro em caso de falha e
registra no log. Só as ações de escrita (bater ponto) propagam o erro, porque
aí o usuário precisa saber que não foi registrado.
"""
import logging
import threading
import time as relogio
from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone

import requests
from django.conf import settings
from django.core.cache import cache, caches
from django.utils import timezone

logger = logging.getLogger(__name__)

# Hosts ficam em settings para poder redirecionar sem alterar o código quando a
# Sólides/Tangerino muda o endereço de um serviço. Vazio no .env = padrão abaixo.
EMPLOYER_BASE = getattr(settings, 'TANGERINO_EMPLOYER_BASE', '') or 'https://employer.tangerino.com.br'
PUNCH_BASE = getattr(settings, 'TANGERINO_PUNCH_BASE', '') or 'https://apis.tangerino.com.br/punch'

TIMEOUT = (5, 25)          # (conexão, leitura) em segundos
# Com alguém esperando a tela (widget do ponto na home, /ponto/): uma tentativa e limite curto.
# Com o Tangerino lento, cada abertura da home segurava o portal por até ~80 s (3 tentativas
# de 25 s + pausas) — 25/11/2026. A sincronização e o relatório continuam com o paciente.
TIMEOUT_INTERATIVO = (4, 10)
PAUSA_SE_FORA = 60         # o Tangerino não respondeu: as telas não tentam de novo por 1 minuto
MOTIVO_FERIAS_ID = 1       # "FÉRIAS" em /adjustment-reason/find-all


class TangerinoError(Exception):
    """Falha ao falar com a API do Tangerino."""


class TangerinoDesligado(TangerinoError):
    """Integração desativada ou sem token configurado."""


# ─── Infraestrutura ──────────────────────────────────────────────────────────

_modo = threading.local()
_fora_desde = {'quando': 0.0}


class interativo:
    """``with client.interativo():`` — chamadas feitas com alguém esperando a tela.

    Uma tentativa só, limite de 10 s, e se o Tangerino falhou por rede no último minuto
    a chamada nem sai (TangerinoError na hora): a tela mostra "indisponível" e o worker
    do portal fica livre. Vale só para a thread atual.
    """

    def __enter__(self):
        self._antes = getattr(_modo, 'interativo', False)
        _modo.interativo = True
        return self

    def __exit__(self, *exc):
        _modo.interativo = self._antes
        return False


def em_modo_interativo():
    return getattr(_modo, 'interativo', False)

def integracao_ativa():
    return bool(getattr(settings, 'TANGERINO_ENABLED', False)
                and getattr(settings, 'TANGERINO_TOKEN', ''))


def _headers():
    token = getattr(settings, 'TANGERINO_TOKEN', '')
    if not token:
        raise TangerinoDesligado('TANGERINO_TOKEN não configurado.')
    return {'Authorization': token, 'Content-Type': 'application/json'}


def _request(metodo, base, caminho, **kwargs):
    if not integracao_ativa():
        raise TangerinoDesligado('Integração com o Tangerino está desligada.')
    url = f"{base}{caminho}"
    interativo_ = em_modo_interativo()
    if interativo_ and relogio.monotonic() - _fora_desde['quando'] < PAUSA_SE_FORA:
        raise TangerinoError('O Tangerino não respondeu há pouco; tente de novo em um minuto.')
    try:
        resp = requests.request(metodo, url, headers=_headers(),
                                timeout=TIMEOUT_INTERATIVO if interativo_ else TIMEOUT, **kwargs)
    except (requests.ConnectionError, requests.Timeout) as exc:
        _fora_desde["quando"] = relogio.monotonic()
        raise TangerinoError(f'Não foi possível falar com o Tangerino: {exc}') from exc
    except requests.RequestException as exc:
        raise TangerinoError(f'Não foi possível falar com o Tangerino: {exc}') from exc

    if resp.status_code >= 400:
        raise TangerinoError(f'Tangerino respondeu {resp.status_code} em {caminho}: '
                             f'{resp.text[:300]}')
    if not resp.content:
        return None
    try:
        return resp.json()
    except ValueError as exc:
        raise TangerinoError(f'Resposta inválida do Tangerino em {caminho}.') from exc


def _get(base, caminho, params=None):
    return _request('GET', base, caminho, params=params or {})


def _post(base, caminho, corpo):
    return _request('POST', base, caminho, json=corpo)


def _paginar(base, caminho, params=None, tamanho=1000, limite_paginas=40):
    """Percorre um endpoint paginado (padrão Spring: content/totalPages).

    A paginação do Tangerino não é confiável e já custou dado de verdade:
    pedindo 200 por página nos lançamentos de FERIADO, a página 1 repetia
    exatamente a página 0 e o ``totalPages`` vinha 2 — mas existia uma página 2
    com os 64 últimos lançamentos. O portal ficava sem eles, e feriado sem
    lançamento vira "não houve nenhuma batida no dia" no relatório de ponto.

    Por isso: página grande (uma chamada costuma bastar — 264 lançamentos vêm
    inteiros), parada pela página curta em vez do ``totalPages``, repetição
    descartada pelo id e um freio quando duas páginas seguidas não trazem nada
    novo.
    """
    params = dict(params or {})
    itens, vistos, pagina, repetidas = [], set(), 0, 0
    while pagina < limite_paginas:
        params.update({'page': pagina, 'size': tamanho})
        dados = _get(base, caminho, params) or {}
        conteudo = dados.get('content') or []
        novos = 0
        for item in conteudo:
            chave = item.get('id') if isinstance(item, dict) else None
            if chave is not None:
                if chave in vistos:
                    continue
                vistos.add(chave)
            itens.append(item)
            novos += 1
        if len(conteudo) < tamanho:
            break                                   # página curta: acabou
        repetidas = repetidas + 1 if not novos else 0
        if repetidas >= 2:
            break                                   # a API está repetindo a mesma página
        pagina += 1
    return itens


# ─── Conversão de datas ──────────────────────────────────────────────────────
# A API troca datas em milissegundos. Os horários são do fuso da empresa, que é
# o mesmo TIME_ZONE do Django — por isso a conversão passa sempre por
# ``timezone.localtime`` em vez de usar UTC direto.

def para_millis(quando):
    """date/datetime -> milissegundos. `date` vira o início do dia local."""
    if isinstance(quando, datetime):
        dt = quando if timezone.is_aware(quando) else timezone.make_aware(quando)
    else:
        dt = timezone.make_aware(datetime.combine(quando, time.min))
    return int(dt.timestamp() * 1000)


def fim_do_dia_millis(dia):
    return int(timezone.make_aware(datetime.combine(dia, time.max)).timestamp() * 1000)


def de_millis(valor):
    """Milissegundos -> datetime no fuso local. None/0 devolve None."""
    if not valor:
        return None
    return timezone.localtime(datetime.fromtimestamp(valor / 1000, tz=dt_timezone.utc))


# ─── Funcionários ────────────────────────────────────────────────────────────

def listar_funcionarios(usar_cache=True):
    """Todos os funcionários cadastrados no Tangerino."""
    chave = 'tangerino:funcionarios'
    if usar_cache:
        em_cache = cache.get(chave)
        if em_cache is not None:
            return em_cache
    itens = _paginar(EMPLOYER_BASE, '/employee/find-all')
    cache.set(chave, itens, 60 * 30)
    return itens


def funcionario(employee_id):
    return _get(EMPLOYER_BASE, '/employee/find', {'id': employee_id})


# ─── Marcações de ponto ──────────────────────────────────────────────────────

# O payssego só obedece ``size``, e no máximo 2000 (ver ``_pedaco_de_marcacoes``).
MARCACOES_POR_PEDIDO = 2000
# O período é quebrado em pedaços curtos: página cheia corta as batidas mais
# antigas sem avisar, e é disso que nasce "não houve nenhuma batida no dia".
DIAS_POR_PEDIDO = 62
TENTATIVAS_POR_PEDIDO = 3
ESPERA_ENTRE_TENTATIVAS = 1.5
MAX_EM_PARALELO = 8


def _ddmmaaaa(quando):
    """date/datetime -> 'dd/MM/yyyy' (formato que o endpoint de marcações aceita)."""
    return quando.strftime('%d/%m/%Y')


def _registro_para_par(r):
    """Adapta um registro do endpoint ``payssego`` (novo) ao par antigo.

    O serviço de marcações mudou: o antigo ``api.tangerino.com.br/api/punch``
    saiu do ar (passou a responder 404) e as batidas agora vêm de
    ``/external/api/v1/payssego/punches/{id}`` no host ``employer``. O novo
    payload traz entrada/saída em milissegundos e o total trabalhado; o resto do
    módulo consome ``dateIn``/``dateOut``, então a tradução mora aqui e nada mais
    precisa mudar.
    """
    return {
        'dateIn': r.get('startDateTimestamp'),
        'dateOut': r.get('endDateTimestamp'),        # ausente = entrou e não saiu
        'employeeId': r.get('employeeId'),
        # O payload novo não traz id de par. Funcionário + instante da entrada
        # identificam a batida e não mudam quando a saída chega: é por esse id
        # que o ``_sem_duplicatas`` e a sincronização descartam a repetição da
        # API. Com ``None``, a sincronização pulava todos os pares.
        'id': f"{r.get('employeeId')}-{r['startDateTimestamp']}" if r.get('startDateTimestamp') else None,
        'editedIn': False, 'editedOut': False, 'nsrIn': None, 'nsrOut': None,
        'status': r.get('status'),
        'workedTimeInSeconds': r.get('workedTimeInSeconds'),
    }


def _bloco_de_dias_inteiros(r):
    """Afastamento/férias/abono que o ``payssego`` devolve no meio das batidas.

    Vem com entrada e saída cravadas na meia-noite, cobrindo dias inteiros, e
    repetido uma vez por dia do período (conferido ao vivo: 7 blocos, de 1 a 29
    dias). Não é marcação de ponto — a tabela sincronizada pelo endpoint antigo
    não tem nenhum — e, lido como par, virava "696 horas trabalhadas" no dia em
    que o bloco começa.
    """
    entrada = de_millis(r.get('startDateTimestamp'))
    saida = de_millis(r.get('endDateTimestamp'))
    return bool(entrada and saida and saida - entrada >= timedelta(days=1)
                and entrada.time() == time.min and saida.time() == time.min)


def _pedaco_de_marcacoes(inicio, fim, employee_id):
    """Marcações de UM funcionário, já no formato de pares entrada/saída.

    Fonte: ``GET /external/api/v1/payssego/punches/{id}`` com datas em dd/MM/yyyy.

    Paginação: o endpoint só obedece ``size`` (até 2000). ``pageSize``,
    ``pageNumber`` e até ``page`` são ignorados — sem ``size`` vêm só as 20
    batidas mais recentes, com ``last=True`` e ``totalElements`` contando só
    essas 20 (conferido ao vivo). Por isso é um pedido só, com a página no
    máximo: 2000 batidas são anos de ponto de uma pessoa.

    ``inicio`` e ``fim`` são inclusivos, como no endpoint antigo. A ``endDate``
    do ``payssego`` não: pedindo até hoje, as batidas de hoje não vêm (conferido
    ao vivo). Por isso a busca vai até o dia seguinte e o recorte é feito aqui,
    pelo dia local da entrada — o mesmo com que o resto do módulo agrupa, e que
    nas batidas coincide com o dia trabalhado pelo qual o endpoint filtra.
    """
    caminho = f'/external/api/v1/payssego/punches/{employee_id}'
    params = {'startDate': _ddmmaaaa(inicio), 'endDate': _ddmmaaaa(fim + timedelta(days=1)),
              'size': MARCACOES_POR_PEDIDO}
    try:
        dados = _get(EMPLOYER_BASE, caminho, params) or {}
    except TangerinoError as exc:
        # O endpoint sinaliza "sem marcações neste período" com 404
        # ("Cant find punches for this employee") — não é erro, é lista vazia.
        if 'respondeu 404' in str(exc):
            return []
        raise
    registros = dados.get('content') or []
    if len(registros) >= MARCACOES_POR_PEDIDO:
        logger.warning('Marcações de %s entre %s e %s vieram com a página cheia (%d); '
                       'as mais antigas podem ter ficado de fora.', employee_id, inicio, fim, len(registros))
    pares = []
    for r in registros:
        entrada = de_millis(r.get('startDateTimestamp'))
        if entrada and inicio <= entrada.date() <= fim and not _bloco_de_dias_inteiros(r):
            pares.append(_registro_para_par(r))
    return pares


def _marcacoes_de_um(inicio, fim, employee_id):
    """Marcações de UM funcionário no período, em pedaços de dois meses.

    Um pedido só para meio ano cabia no ``size`` — mas cabia por sorte: com a
    página cheia o endpoint corta as mais antigas **em silêncio**, e o
    relatório passa a jurar que a pessoa não bateu ponto naqueles dias. Em
    pedaços curtos isso não acontece, e um pedaço que falha é retentado antes
    de desistir (a falha sobe, porque marcar o período como "buscado" sem os
    dados é o que vira falta que não existe).
    """
    pares, dia = [], inicio
    while dia <= fim:
        ate = min(dia + timedelta(days=DIAS_POR_PEDIDO - 1), fim)
        ultimo_erro = None
        tentativas = 1 if em_modo_interativo() else TENTATIVAS_POR_PEDIDO
        for tentativa in range(tentativas):
            try:
                pares.extend(_pedaco_de_marcacoes(dia, ate, employee_id))
                ultimo_erro = None
                break
            except TangerinoError as exc:
                ultimo_erro = exc
                logger.warning('Marcações de %s entre %s e %s falharam (tentativa %d/%d): %s',
                               employee_id, dia, ate, tentativa + 1, tentativas, exc)
                if tentativa + 1 < tentativas:
                    relogio.sleep(ESPERA_ENTRE_TENTATIVAS * (tentativa + 1))
        if ultimo_erro is not None:
            raise ultimo_erro
        dia = ate + timedelta(days=1)
    return pares


def _marcacoes_de_todos(inicio, fim, ids=None, com_falhas=False):
    """Empresa inteira — ou só as pessoas pedidas. O endpoint é por pessoa.

    O painel do gestor consultava todo mundo numa chamada só; como isso não
    existe mais, varremos os funcionários em paralelo (com teto de workers) e
    juntamos. A falha de um não derruba os demais.

    Com ``ids``, varre só esse grupo: é o caso do relatório de ponto, que
    precisa do período inteiro de uma pessoa (ou de uma loja) e não da empresa.
    """
    from concurrent.futures import ThreadPoolExecutor
    if ids is None:
        ids = [f.get('id') for f in listar_funcionarios() if f.get('id')]
    ids = [i for i in ids if i]
    if not ids:
        return []

    def _um(eid):
        try:
            return eid, _marcacoes_de_um(inicio, fim, eid), None
        except TangerinoError as exc:
            return eid, [], exc

    todos, falhas = [], {}
    with ThreadPoolExecutor(max_workers=MAX_EM_PARALELO) as executor:
        for eid, pares, erro in executor.map(_um, ids):
            if erro is not None:
                falhas[eid] = str(erro)[:200]
                continue
            todos.extend(pares)
    if falhas:
        logger.warning('Marcações não vieram de %d funcionário(s): %s',
                       len(falhas), list(falhas)[:5])
    return (todos, falhas) if com_falhas else todos


def listar_marcacoes(inicio, fim, employee_id=None, employee_ids=None, usar_cache=True, ttl=60,
                     com_falhas=False):
    """Marcações num intervalo de dias, no formato de pares entrada/saída.

    Cada item é um PAR (``dateIn``/``dateOut``); ``dateOut`` vazio significa que a
    pessoa entrou e ainda não saiu. Sem ``employee_id``/``employee_ids`` traz a
    empresa inteira (painel do gestor); com ``employee_ids``, só esse grupo. A
    fonte é o endpoint ``payssego`` por funcionário — a tradução para pares fica
    em ``_marcacoes_de_um``.
    """
    if employee_ids is not None and not employee_ids:
        return ([], {}) if com_falhas else []
    quem = (employee_id or (f'g{len(employee_ids)}:{min(employee_ids)}-{max(employee_ids)}'
                            if employee_ids else 'todos'))
    chave = f"tangerino:marcacoes:{quem}:{inicio}:{fim}"
    if usar_cache:
        em_cache = cache.get(chave)
        if em_cache is not None:
            return (em_cache, {}) if com_falhas else em_cache

    falhas = {}
    if employee_id:
        itens = _marcacoes_de_um(inicio, fim, employee_id)
    else:
        itens, falhas = _marcacoes_de_todos(inicio, fim, ids=employee_ids, com_falhas=True)
    # Resultado com falha não vai para o cache: senão o buraco de uma consulta
    # ruim ficaria de pé até o cache vencer.
    if not falhas:
        cache.set(chave, itens, ttl)
    return (itens, falhas) if com_falhas else itens


def listar_saldo_horas(inicio, fim, employee_id=None, tentativas=3):
    """Saldo de banco de horas de cada funcionário no período.

    Devolve o cálculo do próprio Tangerino (``hoursBalanceInMinutes``).

    A retentativa não é decorativa: este endpoint às vezes responde com um XML
    de erro do storage em vez do JSON — foi visto voltando vazio numa chamada e
    completo na seguinte, com os mesmos parâmetros. Sem isso, uma sincronização
    gravaria "sem saldo" para a empresa inteira por causa de um soluço.
    """
    params = {'startDate': para_millis(inicio), 'endDate': fim_do_dia_millis(fim)}
    if employee_id:
        params['employeeId'] = employee_id

    ultimo_erro = None
    for tentativa in range(tentativas):
        try:
            dados = _get(PUNCH_BASE, '/hoursBalance', params)
            if isinstance(dados, list):
                return dados
            ultimo_erro = TangerinoError('Resposta inesperada no saldo de horas.')
        except TangerinoError as exc:
            ultimo_erro = exc
        logger.warning('Saldo de horas falhou (tentativa %d/%d): %s',
                       tentativa + 1, tentativas, ultimo_erro)
    raise ultimo_erro


def justificativas_edicao():
    """Motivos válidos para uma marcação retroativa.

    Vive no host antigo de ``punch`` (o de marcação retroativa/escrita), que
    hoje responde 404. É leitura auxiliar — se falhar, devolve lista vazia (só
    desabilita o seletor de justificativa) em vez de derrubar a tela de ponto.
    """
    chave = 'tangerino:justificativas'
    em_cache = cache.get(chave)
    if em_cache is not None:
        return em_cache
    try:
        dados = _get(PUNCH_BASE, '/manual-editing-justification-punch/', {'page': 0, 'size': 100})
    except TangerinoError as exc:
        logger.warning('Justificativas de edição indisponíveis: %s', exc)
        return []
    itens = (dados or {}).get('content') if isinstance(dados, dict) else (dados or [])
    itens = itens or []
    cache.set(chave, itens, 60 * 60)
    return itens


def limpar_base64(valor):
    """Tira o prefixo "data:image/jpeg;base64," que o canvas do navegador manda.

    A API espera o conteúdo puro em base64; com o prefixo ela rejeita a foto.
    """
    if not valor:
        return ''
    texto = str(valor).strip()
    if texto.startswith('data:'):
        _, _, texto = texto.partition(',')
    return texto.strip()


def para_wire(quando):
    """Formata a data do jeito que a API do Tangerino espera: **em UTC**.

    Descoberto na marra, comparando o que foi enviado com o que ficou gravado:
    um clique às 15:54:50 (São Paulo) enviado como "2026-08-17T15:54:50"
    virou 12:54:50 lá dentro. Ou seja, eles leem a string sem fuso como UTC e
    exibem convertido para o fuso da empresa — o que subtraía 3 horas de toda
    marcação. Mandando o horário já em UTC, grava certo.
    """
    if timezone.is_naive(quando):
        quando = timezone.make_aware(quando)
    return quando.astimezone(dt_timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')


def enviar_foto(foto_base64):
    """Sobe a foto e devolve a URL dela no storage do Tangerino.

    O ponto não guarda os bytes da imagem: guarda uma referência
    (``photoIn.photoURL``). Mandar só ``photoContent`` passava na validação de
    "tem foto?", mas a imagem não ficava anexada à marcação — era o que fazia a
    foto sumir. O caminho certo é subir aqui e depois registrar o ponto com o
    ``photoURL`` devolvido.

    O corpo vai como text/plain puro, não JSON: é o que o endpoint aceita
    (com JSON ele responde 406).
    """
    conteudo = limpar_base64(foto_base64)
    if not conteudo:
        return ''
    if not integracao_ativa():
        raise TangerinoDesligado('Integração com o Tangerino está desligada.')

    token = getattr(settings, 'TANGERINO_TOKEN', '')
    try:
        resp = requests.post(
            f'{PUNCH_BASE}/upload-pic-files',
            headers={'Authorization': token, 'Content-Type': 'text/plain;charset=UTF-8'},
            data=conteudo.encode('utf-8'), timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise TangerinoError(f'Falha ao enviar a foto: {exc}') from exc

    if resp.status_code >= 400:
        raise TangerinoError(f'O Tangerino recusou a foto ({resp.status_code}): '
                             f'{resp.text[:200]}')
    url = (resp.text or '').strip()
    if not url.startswith('http'):
        raise TangerinoError('O Tangerino não devolveu a URL da foto.')
    return url


# ─── Disponibilidade do registro pelo portal ─────────────────────────────────
# Relógio web oficial da Sólides: para onde a pessoa vai quando o portal não
# consegue registrar. Lá o registro é direto com a Sólides (código do
# empregador + PIN), sem passar pelo portal.
URL_RELOGIO_WEB = 'https://app.tangerino.com.br/Tangerino/pages/baterPonto/'
_CHAVE_REGISTRO_WEB = 'tangerino:registro-web-disponivel'
_REGISTRO_WEB_TTL = 60 * 10


def url_relogio_web():
    return getattr(settings, 'TANGERINO_RELOGIO_WEB_URL', '') or URL_RELOGIO_WEB


def registro_web_disponivel(usar_cache=True):
    """O serviço que recebe a batida pelo portal está no ar?

    Em 14/09/2026 a Sólides desligou o host ``api.tangerino.com.br`` inteiro —
    todo caminho responde 404, inclusive o de registro — e não publicou um
    substituto que aceite o token de integração: o relógio web deles passou a
    exigir o PIN do colaborador e reCAPTCHA. Sem esta checagem a pessoa abria a
    câmera, tirava a foto e só então descobria que não dava; e a trava de
    jornada mandava todo mundo justamente para essa tela.

    Sonda com GET, que não registra nada (o endpoint só aceita POST): 404 ou
    falha de conexão = fora do ar; qualquer outra resposta (405, 400, 401…) =
    o endpoint existe. O resultado fica 10 minutos no cache local do processo,
    então o botão volta sozinho quando ``TANGERINO_PUNCH_BASE`` apontar para um
    serviço que responda.
    """
    if not integracao_ativa():
        return False
    local = caches['local']
    if usar_cache:
        guardado = local.get(_CHAVE_REGISTRO_WEB)
        if guardado is not None:
            return guardado
    try:
        resp = requests.get(f'{PUNCH_BASE}/register/web/1.1', headers=_headers(),
                            timeout=(3, 6), allow_redirects=False)
        disponivel = resp.status_code != 404
    except (requests.RequestException, TangerinoError):
        disponivel = False
    local.set(_CHAVE_REGISTRO_WEB, disponivel, _REGISTRO_WEB_TTL)
    return disponivel


def marcar_registro_web_indisponivel():
    """Uma batida de verdade voltou 404: as próximas telas já nascem sabendo."""
    caches['local'].set(_CHAVE_REGISTRO_WEB, False, _REGISTRO_WEB_TTL)


def registrar_ponto(employee_id, quando=None, latitude=None, longitude=None,
                    endereco='', origem='PORTAL RC', foto_base64=''):
    """Registra uma marcação AGORA (ou no horário informado).

    A foto não é enfeite: esta empresa tem o Tangerino configurado para recusar
    marcação pela web sem ela — "O Colaborador não está autorizado a registrar
    Ponto pela Web sem envio de Foto". Sem `photoContent` a marcação falha.

    Escrita: propaga erro de propósito. A API responde 200 mesmo quando recusa,
    sinalizando em ``success`` — por isso o resultado é inspecionado aqui.
    """
    quando = quando or timezone.localtime()
    corpo = {
        'employeeId': employee_id,
        'date': para_wire(quando),
        'origin': origem,
        'timezoneId': str(timezone.get_current_timezone()),
        'validTimezone': True,
        'platform': 'WEB',
    }

    # Foto: sobe primeiro e referencia pela URL. O photoContent segue junto
    # porque é o que satisfaz a validação de "marcação web precisa de foto";
    # a URL é o que faz a imagem realmente ficar anexada ao registro.
    foto_url = ''
    foto = limpar_base64(foto_base64)
    if foto:
        corpo['photoContent'] = foto
        try:
            foto_url = enviar_foto(foto)
            corpo['photoURL'] = foto_url
        except TangerinoError as exc:
            # Não trava a marcação por causa do storage de imagem: o ponto é o
            # que não pode se perder. Quem chamou recebe o aviso e decide.
            logger.warning('Foto não subiu, seguindo só com photoContent: %s', exc)

    if latitude is not None and longitude is not None:
        corpo.update({'latitude': latitude, 'longitude': longitude, 'gpsDisable': False,
                      'mockLocationEnabled': False})
    else:
        corpo['gpsDisable'] = True
    if endereco:
        corpo['address'] = endereco[:250]

    resposta = _post(PUNCH_BASE, '/register/web/1.1', corpo) or {}
    if resposta.get('success') is False:
        raise TangerinoError(resposta.get('message') or 'O Tangerino recusou a marcação.')
    resposta['_foto_url'] = foto_url
    resposta['_enviou_local'] = latitude is not None and longitude is not None
    return resposta


def registrar_ponto_atrasado(employee_id, quando, justificativa_id, observacao='',
                             foto_base64='', aprovada=False):
    """Marcação retroativa (ponto esquecido), que exige justificativa.

    ``aprovada``: veio do ajuste de ponto já aprovado no portal; vai com ``status=APPROVED``.
    """
    corpo = {
        'employeeId': employee_id,
        'date': para_wire(quando),          # em UTC, mesmo motivo do ponto normal
        'manualEditingJustificationId': justificativa_id,
        'latePunch': True,
        'origin': 'PORTAL RC',
        'platform': 'WEB',
        'gpsDisable': True,
        'timezoneId': str(timezone.get_current_timezone()),
    }
    foto = limpar_base64(foto_base64)
    if foto:
        corpo['photoContent'] = foto
        try:
            corpo['photoURL'] = enviar_foto(foto)
        except TangerinoError as exc:
            logger.warning('Foto da marcação retroativa não subiu: %s', exc)
    if observacao:
        corpo['observationEmployee'] = observacao[:250]
        corpo['comments'] = observacao[:250]
    if aprovada:
        corpo['status'] = 'APPROVED'
    resposta = _post(PUNCH_BASE, '/register/late/1.1', corpo) or {}
    if resposta.get('success') is False:
        raise TangerinoError(resposta.get('message') or 'O Tangerino recusou a marcação.')
    return resposta


# ─── Ajuste de marcações (API de ponto: apis.tangerino.com.br/punch) ─────────
# Conforme o Swagger (v2/api-docs) lido em 23/10/2026. Até o primeiro uso real não se sabe se
# a Sólides aplica na hora ou deixa a alteração pendente lá dentro — o retorno fica guardado.

def _instante(valor):
    """dateIn/dateOut da API de ponto: millis ou texto ISO -> datetime local."""
    if valor in (None, ''):
        return None
    if isinstance(valor, (int, float)):
        return de_millis(valor)
    from django.utils.dateparse import parse_datetime
    dt = parse_datetime(str(valor))
    if dt is None:
        return None
    return timezone.localtime(dt if timezone.is_aware(dt) else timezone.make_aware(dt))


def marcacoes_com_id(employee_id, dia):
    """As marcações do dia com o id da API de ponto (o espelho do portal não traz esse id)."""
    params = {'employeeId': employee_id, 'startDateInMillis': para_millis(dia),
              'endDateInMillis': fim_do_dia_millis(dia), 'size': 200, 'page': 0}
    dados = _get(PUNCH_BASE, '/', params) or {}
    itens = dados.get('content') if isinstance(dados, dict) else dados
    saida = []
    for p in itens or []:
        saida.append({'id': p.get('id'), 'entrada': _instante(p.get('dateIn')),
                      'saida': _instante(p.get('dateOut')), 'status': p.get('status')})
    return saida


def achar_marcacao(employee_id, quando):
    """O id da marcação que tem esta batida (entrada ou saída), no mesmo minuto."""
    alvo = timezone.localtime(quando).replace(second=0, microsecond=0)
    for p in marcacoes_com_id(employee_id, timezone.localtime(quando).date()):
        for lado in ('entrada', 'saida'):
            if p[lado] and p[lado].replace(second=0, microsecond=0) == alvo:
                return p['id'], p[lado]
    raise TangerinoError(f'Não achei na Sólides a batida das {alvo:%H:%M} de {alvo:%d/%m/%Y} '
                         '(ela pode já ter sido alterada).')


def alterar_marcacao(employee_id, punch_id, antigo, novo, observacao=''):
    """POST /modify/punch/1.1: troca o horário de uma batida (entrada ou saída) da marcação."""
    corpo = {'employeeId': employee_id, 'punchId': punch_id, 'punchOldDateHour': para_millis(antigo),
             'punchNewDateHour': para_millis(novo)}
    if observacao:
        corpo['observation'] = observacao[:250]
    resposta = _post(PUNCH_BASE, '/modify/punch/1.1', corpo) or {}
    if isinstance(resposta, dict) and resposta.get('success') is False:
        raise TangerinoError(resposta.get('message') or 'A Sólides recusou a alteração.')
    return resposta


def excluir_marcacao(employee_id, punch_id):
    """DELETE /punches/{punchId}/employee/{employeeId}: remove a marcação (o par entrada/saída)."""
    return _request('DELETE', PUNCH_BASE, f'/punches/{punch_id}/employee/{employee_id}') or {}


# ─── Ajustes / Férias ────────────────────────────────────────────────────────

def listar_ferias(usar_cache=True, ttl=60 * 10):
    """Todos os lançamentos de FÉRIAS da empresa.

    O endpoint não filtra por data — devolve a lista inteira, que é pequena
    (dezenas de registros). O recorte por período é feito em memória.
    """
    chave = 'tangerino:ferias'
    if usar_cache:
        em_cache = cache.get(chave)
        if em_cache is not None:
            return em_cache
    itens = _paginar(EMPLOYER_BASE, '/adjustment/find-all',
                     {'adjustmentReasonId': MOTIVO_FERIAS_ID, 'ignoreExcluded': True})
    cache.set(chave, itens, ttl)
    return itens


def jornada(schedule_id, usar_cache=True, ttl=60 * 60 * 6):
    """A escala contratada de uma pessoa, com os turnos de cada dia da semana.

    Este endpoint não aparece junto dos outros ``find-all``: ele responde por
    ``/work-schedule/{id}``, e o id vem em ``currentWorkSchedule`` do
    funcionário. É o que permite dizer quantas horas alguém **deveria** ter
    trabalhado — sem ele, só dava para mostrar o que a pessoa fez.

    Os horários vêm em milissegundos contados do início do dia
    (``54000000`` = 15:00) e o campo ``day`` segue o padrão do Java:
    1 = domingo … 7 = sábado. Dia sem linha na grade é folga.
    """
    chave = f'tangerino:jornada:{schedule_id}'
    if usar_cache:
        em_cache = cache.get(chave)
        if em_cache is not None:
            return em_cache
    dados = _get(EMPLOYER_BASE, f'/work-schedule/{schedule_id}')
    cache.set(chave, dados, ttl)
    return dados


def listar_ajustes(motivo_id, usar_cache=True, ttl=60 * 10):
    """Lançamentos de um motivo de ajuste (feriado, atestado, folga…).

    Mesmo endpoint das férias, trocando o motivo. Serve para descontar do
    previsto os dias em que a pessoa não devia mesmo estar trabalhando.
    """
    chave = f'tangerino:ajustes:{motivo_id}'
    if usar_cache:
        em_cache = cache.get(chave)
        if em_cache is not None:
            return em_cache
    itens = _paginar(EMPLOYER_BASE, '/adjustment/find-all',
                     {'adjustmentReasonId': motivo_id, 'ignoreExcluded': True})
    cache.set(chave, itens, ttl)
    return itens


def motivos_de_ajuste():
    chave = 'tangerino:motivos'
    em_cache = cache.get(chave)
    if em_cache is not None:
        return em_cache
    itens = _paginar(EMPLOYER_BASE, '/adjustment-reason/find-all')
    cache.set(chave, itens, 60 * 60 * 6)
    return itens


def invalidar_cache_ferias():
    cache.delete('tangerino:ferias')


def invalidar_cache_marcacoes(employee_id, dia=None):
    dia = dia or timezone.localdate()
    for alvo in (employee_id, 'todos'):
        cache.delete(f"tangerino:marcacoes:{alvo}:{dia}:{dia}")
        # A visão semanal do widget também precisa cair.
        inicio_semana = dia - timedelta(days=dia.weekday())
        cache.delete(f"tangerino:marcacoes:{alvo}:{inicio_semana}:{dia}")


# ─── Escalas (gravação, 09/12/2026) ─────────────────────────────────────────
# Do Swagger público da Sólides (employer /v2/api-docs). A API só CRIA escala (não há PUT nem DELETE)
# e troca a escala de uma pessoa a partir de uma data. A "escala livre" (dia a dia) pede login web
# (cabeçalho TNG-WEB-TOKEN) e não funciona com o token da integração.

def criar_escala(corpo):
    """POST /work-schedule/register — devolve a escala criada (com o ``id`` novo). Erro propaga."""
    return _post(EMPLOYER_BASE, '/work-schedule/register', corpo)


def trocar_escala_funcionario(employee_id, work_schedule_id, inicio):
    """POST /employee-work-schedule/register — a pessoa passa para a escala a partir de ``inicio`` (date)."""
    return _post(EMPLOYER_BASE, '/employee-work-schedule/register', {
        'employeeId': int(employee_id), 'workScheduleId': int(work_schedule_id), 'startDate': para_millis(inicio)})


# ─── Diagnóstico ─────────────────────────────────────────────────────────────

def testar_conexao():
    """Usado pela tela de administração para checar o token."""
    try:
        dados = _get(EMPLOYER_BASE, '/employee/find-all', {'page': 0, 'size': 1}) or {}
        return True, f"Conectado. {dados.get('totalElements', 0)} funcionários no Tangerino."
    except TangerinoError as exc:
        return False, str(exc)
