"""Conexão automática pela API HTTP da Intelbras (CGI do gravador), feita pelo agente da loja (01/12/2026).

Pedido: "em /cameras/configuracao/{id}/ deve fazer automaticamente a conexão das câmeras, pela API da
Intelbras". O portal está na nuvem e não alcança o gravador atrás do roteador da loja; o agente está na
mesma rede. Quando a tela pede ("Conectar automaticamente"), o próximo sinal traz a tarefa e o agente:

1. lê o aparelho: modelo (``magicBox.cgi?action=getDeviceType``), firmware e serial;
2. lê o nome de cada câmera (``configManager.cgi?action=getConfig&name=ChannelTitle``);
3. confere se o gravador tem o Upload HTTP (``getConfig&name=PictureHttpUpload``: 200 tem, 400 não tem —
   o MHDX 1108 do Escritório responde "Bad Request");
4. com a conexão direta ligada e o recurso presente, aplica a configuração que o portal mandou
   (``setConfig``, os mesmos campos do link da tela). Sem o recurso, não manda nada ao gravador.

Só Digest (a senha nunca vai aberta na rede). Nada aqui grava senha nem a manda ao portal.
"""
import re
from urllib.parse import quote, urlencode

import requests
from requests.auth import HTTPDigestAuth

TIMEOUT = 10
SEM_RECURSO = 'SEM_SUPORTE'


class ErroGravador(Exception):
    pass


def _tabela(texto):
    """``table.X[0].Name=Loja`` / ``type=MHDX 1108`` → {chave sem "table.": valor}."""
    saida = {}
    for linha in (texto or '').splitlines():
        if '=' not in linha:
            continue
        chave, valor = linha.split('=', 1)
        chave = chave.strip()
        if chave.startswith('table.'):
            chave = chave[6:]
        saida[chave] = valor.strip()
    return saida


class Gravador:
    def __init__(self, ip, usuario, senha, porta=80, sessao=None):
        if not ip:
            raise ErroGravador('Sem o IP do gravador.')
        self.base = f'http://{ip}:{int(porta or 80)}/cgi-bin/'
        self.sessao = sessao or requests.Session()
        self.sessao.auth = HTTPDigestAuth(usuario or '', senha or '')

    def _get(self, caminho):
        try:
            r = self.sessao.get(self.base + caminho, timeout=TIMEOUT)
        except requests.RequestException as erro:
            raise ErroGravador(f'O gravador não respondeu ({type(erro).__name__}).') from erro
        if r.status_code == 401:
            raise ErroGravador('O gravador recusou o usuário/senha (ou só aceita senha sem proteção).')
        return r

    def info(self):
        dados = {}
        for acao, chave in (('getDeviceType', 'type'), ('getSoftwareVersion', 'version'), ('getSerialNo', 'sn')):
            r = self._get(f'magicBox.cgi?action={acao}')
            if r.status_code == 200:
                dados[chave] = _tabela(r.text).get(chave, '')
        return {'modelo': dados.get('type', '')[:80], 'firmware': dados.get('version', '')[:80],
                'serial': dados.get('sn', '')[:60]}

    def canais(self):
        """[{numero (1..N), nome}] na ordem do gravador."""
        r = self._get('configManager.cgi?action=getConfig&name=ChannelTitle')
        if r.status_code != 200:
            return []
        nomes = {}
        for chave, valor in _tabela(r.text).items():
            m = re.fullmatch(r'ChannelTitle\[(\d+)\]\.Name', chave)
            if m:
                nomes[int(m.group(1)) + 1] = valor[:80]
        return [{'numero': n, 'nome': nomes[n]} for n in sorted(nomes)]

    def tem_upload_http(self):
        r = self._get('configManager.cgi?action=getConfig&name=PictureHttpUpload')
        return r.status_code == 200 and 'PictureHttpUpload' in r.text

    def configurar(self, campos):
        consulta = urlencode([(str(k), str(v)) for k, v in campos], safe='[]', quote_via=quote)
        r = self._get('configManager.cgi?action=setConfig&' + consulta)
        if r.status_code != 200 or 'OK' not in r.text:
            raise ErroGravador(f'O gravador não aceitou a configuração (HTTP {r.status_code}).')


def executar(gravador, tarefa, sessao=None):
    """A tarefa do portal → o resultado para devolver. Nunca levanta: o erro vai no resultado."""
    resultado = {'pedido': (tarefa or {}).get('pedido', ''), 'dispositivo': {}, 'canais': [], 'upload': {}, 'erro': ''}
    try:
        g = Gravador(gravador.get('ip'), gravador.get('usuario'), gravador.get('senha'),
                     (tarefa or {}).get('porta_http') or 80, sessao=sessao)
        resultado['dispositivo'] = g.info()
        resultado['canais'] = g.canais()
        upload = (tarefa or {}).get('upload')
        suporte = g.tem_upload_http()
        if not suporte:
            resultado['upload'] = {'estado': SEM_RECURSO,
                                   'mensagem': 'Este gravador não tem Upload HTTP: a conexão direta não funciona nele.'}
        elif not upload:
            resultado['upload'] = {'estado': 'DISPONIVEL', 'mensagem': 'Tem Upload HTTP (a conexão direta está desligada).'}
        else:
            g.configurar(upload.get('campos') or [])
            resultado['upload'] = {'estado': 'OK', 'mensagem': 'Upload HTTP configurado no gravador.'}
    except ErroGravador as erro:
        resultado['erro'] = str(erro)[:255]
    except Exception as erro:  # noqa: BLE001 — nunca derruba o agente
        resultado['erro'] = f'Erro inesperado: {type(erro).__name__}'
    return resultado
