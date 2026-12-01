"""Conexão direta com gravadores Intelbras, sem agente (30/11/2026).

Pedido: "para as câmeras Intelbras tente usar o SDK com as credenciais que já tem, para não
precisar ficar instalando os agentes nos computadores" — e, em seguida, "use a API
https://portal-integracao.intelbras.com.br/cameras-and-gravadores".

A API da Intelbras fala com o gravador pelo IP, e o portal está na nuvem: não alcança o
gravador atrás do roteador da loja. O que a API tem que funciona assim é o **Upload HTTP**
(``PictureHttpUpload``): o próprio gravador manda cada evento, com a foto, para um endereço na
internet. Configurado uma vez no gravador (menu Evento › Upload Automático, ou pelo link de
configuração que a tela monta), ele chama ``/cameras/intelbras/<chave>/`` — sem computador na loja
e sem abrir porta.

**O que chega** (portal-integracao.intelbras.com.br › cameras-e-gravadores › upload-http):

- com foto: ``multipart/x-mixed-replace`` (às vezes ``multipart/form-data``): uma parte JSON
  ``{"Channel", "Time"/"TIme", "Events": [{"Code", "Action", "Index", "Data": {"UTC"}}]}`` e
  uma parte ``image/jpeg``;
- sem foto: o JSON do evento (``{"Code", "Action", "Index", "Data"}``);
- eventos inteligentes podem vir em texto ``chave=valor`` (``Events[0].EventBaseInfo.Code=...``
  ou ``Code=VideoMotion;action=Start;index=0``);
- o gravador espera a resposta ``OK``.

A documentação tem nomes trocados ("TIme", exemplos com o código errado) e o exemplo de
receptor da própria Intelbras não segue esse formato: a leitura aqui é tolerante — acha a
parte JSON, a de texto e a imagem onde estiverem, e recorta o JPEG do início ao fim.

**O que vira alerta** (o mesmo ``servicos.registrar_alerta`` do agente: horário da loja,
tolerância, tipos ligados, limite por hora, agrupamento, IA e avisos):

- movimento, pessoa, cruzamento de linha ou entrada em área com a loja fechada →
  "Pessoa com a loja fechada";
- permanência/atitude suspeita com a loja aberta → "Permanência longa na área";
- objeto retirado → "Aparelho saiu do mostruário".

Toda foto que chega também atualiza a miniatura da câmera. Vídeo ao vivo e os 3 minutos em
volta do alerta continuam só com o agente: pelo Upload HTTP o gravador manda foto, não vídeo.
"""
import json
import logging
import re
from urllib.parse import quote, urlencode

from django.utils import timezone

from . import servicos
from .models import AlertaCamera, Canal

logger = logging.getLogger(__name__)

TAMANHO_MAX = 8 * 1024 * 1024          # um envio com foto em alta não passa disso
FOTO_MAX = servicos.FOTO_TAMANHO_MAX * 5

# Eventos que indicam gente na área (com a loja fechada, é alerta).
PRESENCA = {
    'VideoMotion': ('Movimento', 55),
    'SmartMotionHuman': ('Pessoa detectada', 80),
    'CrossLineDetection': ('Cruzamento de linha', 80),
    'CrossRegionDetection': ('Entrada na área', 80),
    'HumanTrait': ('Pessoa detectada', 75),
    'WanderDetection': ('Atitude suspeita', 70),
    'StayDetection': ('Permanência na área', 70),
}
PERMANENCIA = {'StayDetection', 'WanderDetection'}
ITEM_SUMIU = {'TakenAwayDetection': ('Objeto retirado', 75)}
SEM_IMAGEM = {'VideoLoss': 'sem sinal de vídeo', 'VideoBlind': 'com a lente tapada'}
ACOES_QUE_VALEM = {'start', 'pulse', ''}

# O que o link de configuração pede para o gravador mandar.
EVENTOS_ENVIADOS = ('VideoMotion', 'SmartMotionHuman', 'CrossLineDetection', 'CrossRegionDetection',
                    'StayDetection', 'WanderDetection', 'TakenAwayDetection', 'VideoLoss', 'VideoBlind')


# ---------------------------------------------------------------------------
# Ler o que o gravador mandou
# ---------------------------------------------------------------------------

def recortar_jpeg(dados):
    """Do primeiro FF D8 FF ao último FF D9: o gravador às vezes manda bytes a mais em volta."""
    if not dados:
        return None
    inicio = dados.find(b'\xff\xd8\xff')
    if inicio < 0:
        return None
    fim = dados.rfind(b'\xff\xd9')
    if fim <= inicio:
        return None
    return dados[inicio:fim + 2]


def _boundary(content_type):
    m = re.search(r'boundary="?([^";]+)"?', content_type or '', re.I)
    return m.group(1).strip() if m else ''


def _partes(content_type, corpo):
    """[(cabeçalhos em minúsculas, conteúdo)] de um multipart; [] se não for."""
    limite = _boundary(content_type)
    if not limite:
        # Sem boundary no cabeçalho: o corpo pode começar com "--algo".
        m = re.match(rb'\s*--([^\r\n]+)\r?\n', corpo)
        if not m:
            return []
        limite = m.group(1).decode('latin-1').strip()
    marca = ('--' + limite.lstrip('-')).encode('latin-1')
    pedacos = corpo.split(marca)
    if len(pedacos) < 2 and limite.startswith('--'):
        pedacos = corpo.split(limite.encode('latin-1'))
    partes = []
    for pedaco in pedacos:
        pedaco = pedaco.lstrip(b'\r\n')
        if not pedaco or pedaco.startswith(b'--'):
            continue
        cabeca, sep, conteudo = pedaco.partition(b'\r\n\r\n')
        if not sep:
            cabeca, sep, conteudo = pedaco.partition(b'\n\n')
        if not sep:
            continue
        cabecalhos = {}
        for linha in cabeca.decode('latin-1').splitlines():
            nome, _, valor = linha.partition(':')
            if valor:
                cabecalhos[nome.strip().lower()] = valor.strip()
        tamanho = cabecalhos.get('content-length', '')
        if tamanho.isdigit() and int(tamanho) <= len(conteudo):
            conteudo = conteudo[:int(tamanho)]
        else:
            conteudo = conteudo.rstrip(b'\r\n')
        partes.append((cabecalhos, conteudo))
    return partes


def _numero(valor):
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return None


def _evento(code, action='', index=None, channel=None, dados=None):
    code = str(code or '').strip()
    if not code:
        return None
    return {'code': code, 'action': str(action or '').strip(), 'index': _numero(index),
            'channel': _numero(channel), 'dados': dados if isinstance(dados, dict) else {}}


def eventos_do_json(obj):
    """Os eventos de um JSON do Upload HTTP (em lote, avulso ou com EventBaseInfo)."""
    if isinstance(obj, list):
        saida = []
        for item in obj:
            saida += eventos_do_json(item)
        return saida
    if not isinstance(obj, dict):
        return []
    canal_lote = obj.get('Channel', obj.get('channel'))
    lista = obj.get('Events') or obj.get('events')
    if isinstance(lista, list):
        saida = []
        for item in lista:
            if not isinstance(item, dict):
                continue
            base = item.get('EventBaseInfo') if isinstance(item.get('EventBaseInfo'), dict) else item
            ev = _evento(base.get('Code', base.get('code')), base.get('Action', base.get('action')),
                         base.get('Index', base.get('index')),
                         item.get('Channel', item.get('channel', canal_lote)),
                         item.get('Data', item.get('data')))
            if ev:
                saida.append(ev)
        return saida
    if 'Code' in obj or 'code' in obj:
        ev = _evento(obj.get('Code', obj.get('code')), obj.get('Action', obj.get('action')),
                     obj.get('Index', obj.get('index')), canal_lote, obj.get('Data', obj.get('data')))
        return [ev] if ev else []
    return []        # relatórios (NumberStat, HeatMap...) e o que mais vier: não é alerta


def eventos_do_texto(texto):
    """``Code=VideoMotion;action=Start;index=0`` ou ``Events[0].EventBaseInfo.Code=...`` (um por linha)."""
    por_indice = {}
    soltos = []
    for linha in texto.replace('\r', '').split('\n'):
        linha = linha.strip()
        if not linha or linha.lower() == 'heartbeat':
            continue
        pares = [p for p in linha.split(';') if '=' in p] if ';' in linha else [linha]
        atual = {}
        for par in pares:
            chave, _, valor = par.partition('=')
            chave = chave.strip()
            m = re.match(r'Events\[(\d+)\]\.(?:EventBaseInfo\.)?(\w+)$', chave, re.I)
            if m:
                por_indice.setdefault(int(m.group(1)), {})[m.group(2).lower()] = valor.strip()
            elif chave:
                atual[chave.split('.')[-1].lower()] = valor.strip()
        if atual.get('code'):
            soltos.append(atual)
    saida = []
    for campos in [por_indice[i] for i in sorted(por_indice)] + soltos:
        ev = _evento(campos.get('code'), campos.get('action'), campos.get('index'), campos.get('channel'))
        if ev:
            saida.append(ev)
    return saida


def _eventos_de(conteudo):
    texto = conteudo.decode('utf-8', 'replace').strip()
    if not texto:
        return []
    if texto[:1] in '{[':
        try:
            return eventos_do_json(json.loads(texto))
        except ValueError:
            pass
    return eventos_do_texto(texto)


def ler_envio(content_type, corpo):
    """``(eventos, foto)`` de um envio do gravador. Nunca levanta: o que não entende fica de fora."""
    corpo = corpo or b''
    if len(corpo) > TAMANHO_MAX:
        return [], None
    eventos, foto = [], None
    partes = _partes(content_type, corpo) if 'multipart' in (content_type or '').lower() or corpo[:2] == b'--' else []
    if partes:
        for cabecalhos, conteudo in partes:
            tipo = cabecalhos.get('content-type', '').lower()
            if 'image' in tipo or conteudo[:3] == b'\xff\xd8\xff' or b'\xff\xd8\xff' in conteudo[:64]:
                foto = foto or recortar_jpeg(conteudo)
            else:
                eventos += _eventos_de(conteudo)
        return eventos, foto
    if corpo[:3] == b'\xff\xd8\xff' or 'image' in (content_type or '').lower():
        return [], recortar_jpeg(corpo)
    return _eventos_de(corpo), None


# ---------------------------------------------------------------------------
# O que fazer com cada evento
# ---------------------------------------------------------------------------

def numero_do_canal(evento):
    """Canal do portal (1, 2, 3...). No gravador o índice começa em 0."""
    for campo in ('index', 'channel'):
        valor = evento.get(campo)
        if valor is not None and valor >= 0:
            return valor + 1
    return 0


def processar(gravador, eventos, foto=None, agora=None):
    """Grava foto e alertas de um envio. Devolve o resumo (para o log e para o teste)."""
    from . import avisos, ia

    agora = agora or timezone.now()
    resumo = {'eventos': len(eventos), 'alertas': [], 'ignorados': 0, 'foto': False, 'sem_imagem': []}
    if foto and len(foto) > FOTO_MAX:
        foto = None
    canais = {c.numero: c for c in Canal.objects.filter(gravador=gravador)}
    if foto:
        numeros = {numero_do_canal(e) for e in eventos} or {0}
        for numero in numeros:
            canal = canais.get(numero)
            if canal and canal.ativo and len(foto) <= servicos.FOTO_TAMANHO_MAX:
                servicos.guardar_foto(canal.id, foto)
                resumo['foto'] = True
    fechada = gravador.loja_fechada(agora)
    for evento in eventos:
        if evento['action'].lower() not in ACOES_QUE_VALEM:
            continue                                     # o fim de um evento não é outro alerta
        code, numero = evento['code'], numero_do_canal(evento)
        nome_canal = (canais[numero].nome if numero in canais and canais[numero].nome else f'câmera {numero}')
        if code in SEM_IMAGEM:
            resumo['sem_imagem'].append(f'{nome_canal} {SEM_IMAGEM[code]}')
            continue
        if code in ITEM_SUMIU:
            tipo, (rotulo, confianca) = AlertaCamera.Tipo.ITEM_SUMIU, ITEM_SUMIU[code]
            motivo = f'{rotulo} na {nome_canal} (gravador Intelbras)'
        elif code in PRESENCA and fechada:
            tipo, (rotulo, confianca) = AlertaCamera.Tipo.FORA_HORARIO, PRESENCA[code]
            motivo = f'{rotulo} na {nome_canal} com a loja fechada (gravador Intelbras)'
        elif code in PERMANENCIA:
            tipo, (rotulo, confianca) = AlertaCamera.Tipo.PERMANENCIA, PRESENCA[code]
            motivo = f'{rotulo} na {nome_canal} (gravador Intelbras)'
        else:
            continue                                     # movimento com a loja aberta: só a foto
        detalhes = {'origem': 'intelbras', 'evento': code, 'acao': evento['action'] or 'Pulse'}
        utc = evento['dados'].get('UTC') if isinstance(evento['dados'], dict) else None
        if utc is not None:
            detalhes['utc_gravador'] = utc
        try:
            alerta, _ = servicos.registrar_alerta(gravador, numero, tipo, confianca, motivo, foto, detalhes=detalhes)
        except servicos.AlertaIgnorado:
            resumo['ignorados'] += 1
            continue
        except servicos.AlertaRecusado as erro:
            logger.info('Câmeras %s: alerta Intelbras recusado: %s', gravador.loja, erro)
            resumo['ignorados'] += 1
            continue
        resumo['alertas'].append(alerta.id)
        if alerta.repeticoes == 1:
            if alerta.foto:
                ia.disparar(alerta.id)
            avisos.avisar_alerta(alerta.id)
    return resumo


# ---------------------------------------------------------------------------
# Configurar o gravador
# ---------------------------------------------------------------------------

def caminho_de_envio(chave):
    return f'/cameras/intelbras/{chave}/'


def campos_de_configuracao(gravador, servidor, chave, porta=443, https=True):
    """Os campos do ``setConfig`` (API Intelbras) que ligam o Upload HTTP no gravador.

    O link da tela e a conexão automática do agente (01/12/2026) usam os mesmos. Liga também o envio de
    foto na detecção de movimento de cada câmera; o gravador responde "OK".
    """
    base = 'PictureHttpUpload'
    servidor0 = f'{base}.UploadServerList[0]'
    campos = [
        (f'{base}.Enable', 'true'),
        (f'{base}.Type', 'basic'),
        (f'{base}.DeviceId', f'RC{gravador.pk}'),
        (f'{servidor0}.Address', servidor),
        (f'{servidor0}.Port', str(porta)),
        (f'{servidor0}.HttpsEnable', 'true' if https else 'false'),
        (f'{servidor0}.UserName', 'portal'),
        (f'{servidor0}.Password', chave),
        (f'{servidor0}.Uploadpath', caminho_de_envio(chave)),
    ]
    campos += [(f'{servidor0}.EventType[{i}]', codigo) for i, codigo in enumerate(EVENTOS_ENVIADOS)]
    quantos = max([c.numero for c in gravador.canais.filter(ativo=True)] or [1])
    for i in range(quantos):
        campos.append((f'MotionDetect[{i}].EventHandler.PictureHttpUploadEnable', 'true'))
        campos.append((f'MotionDetect[{i}].EventHandler.SnapshotEnable', 'true'))
    return campos


def link_de_configuracao(gravador, servidor, chave, porta=443, https=True):
    """O link que, aberto num navegador na rede da loja, configura o Upload HTTP no gravador."""
    if not gravador.ip_local:
        return ''
    campos = campos_de_configuracao(gravador, servidor, chave, porta, https)
    consulta = urlencode(campos, safe='[]', quote_via=quote)
    return f'http://{gravador.ip_local}/cgi-bin/configManager.cgi?action=setConfig&{consulta}'


# ---------------------------------------------------------------------------
# Conexão automática pelo agente (01/12/2026)
# ---------------------------------------------------------------------------

def tarefa_para_o_agente(gravador, servidor):
    """O que vai no sinal quando a tela pediu "Conectar automaticamente" e o agente ainda não respondeu."""
    if not gravador.api_esperando:
        return None
    chave = gravador.chave_upload if gravador.conexao_direta else ''
    return {
        'pedido': gravador.api_pedido_em.isoformat(),
        'upload': {'campos': campos_de_configuracao(gravador, servidor, chave)} if chave and servidor else None,
    }


def _texto(valor, tamanho):
    return str(valor or '').strip()[:tamanho]


def registrar_resultado_da_api(gravador, dados):
    """Guarda o que o agente leu do gravador. Nome de câmera só entra onde está vazio (o da tela manda)."""
    from django.utils import timezone
    from .models import Canal, Gravador

    if not isinstance(dados, dict) or not gravador.api_pedido_em:
        return False
    if _texto(dados.get('pedido'), 40) != gravador.api_pedido_em.isoformat()[:40]:
        return False                                    # resposta de um pedido antigo
    dispositivo = dados.get('dispositivo') if isinstance(dados.get('dispositivo'), dict) else {}
    upload = dados.get('upload') if isinstance(dados.get('upload'), dict) else {}
    canais = []
    for c in dados.get('canais') if isinstance(dados.get('canais'), list) else []:
        try:
            numero = int(c.get('numero'))
        except (AttributeError, TypeError, ValueError):
            continue
        if 1 <= numero <= 64:
            canais.append({'numero': numero, 'nome': _texto(c.get('nome'), 80)})
    resultado = {
        'erro': _texto(dados.get('erro'), 255),
        'modelo': _texto(dispositivo.get('modelo'), 80), 'firmware': _texto(dispositivo.get('firmware'), 80),
        'serial': _texto(dispositivo.get('serial'), 60),
        'canais': canais,
        'upload': {'estado': _texto(upload.get('estado'), 20), 'mensagem': _texto(upload.get('mensagem'), 200)},
    }
    campos = {'api_em': timezone.now(), 'api_resultado': resultado}
    if resultado['modelo']:
        campos['modelo_detectado'] = resultado['modelo']
    if resultado['serial']:
        campos['serial_detectado'] = resultado['serial']
    Gravador.objects.filter(pk=gravador.pk).update(**campos)
    for c in canais:
        canal, _ = Canal.objects.get_or_create(gravador=gravador, numero=c['numero'])
        if c['nome'] and not canal.nome:
            Canal.objects.filter(pk=canal.pk).update(nome=c['nome'])
    return True
