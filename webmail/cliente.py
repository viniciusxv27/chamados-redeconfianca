"""Conversa com o servidor de e-mail (redeconfianca.com no mail.redeconfianca.com; .com.br no poste.io): IMAP para ler,
SMTP para enviar.

Abrir uma conexão IMAP custa um handshake TLS e um login (~0,5 s). Como cada
clique na caixa vira uma chamada, a conexão de cada pessoa fica aberta por
alguns minutos e é reaproveitada (``_SESSOES``), uma por processo. Uma trava
por sessão serializa as chamadas da mesma pessoa — o IMAP é uma conversa só.

Tudo que vai ao servidor passa por ``executar(conta, funcao)``: se a conexão
caiu no meio (servidor reiniciou, NAT esqueceu), ela é reaberta e a função
roda mais uma vez.
"""
import base64
import email as email_lib
import hashlib
import hmac
import imaplib
import logging
import re
import smtplib
import socket
import ssl
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone as dt_timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesHeaderParser
from email.utils import format_datetime, formataddr, make_msgid, parsedate_to_datetime

from django.conf import settings
from django.utils import timezone

from . import conteudo
from .imap_parser import (chave_body, partes_da_estrutura, pastas_do_list, respostas_fetch,
                          utf7_decodificar, valores)
from .seguranca import (CertificadoNaoConfere, conferir_pino, contexto_pinado,
                        contexto_verificado)

logger = logging.getLogger(__name__)

TIMEOUT = 20
TIMEOUT_TEXTO = 150    # busca no corpo (sem índice de texto no servidor) pode demorar
OCIOSA = 240            # segundos sem uso até a conexão ser fechada
CONFERIR_APOS = 25      # sem uso há mais que isso, um NOOP confirma que está viva
POR_PAGINA = 50
LIMITE_INLINE = 4 * 1024 * 1024      # imagens cid: embutidas na leitura
# O Postfix do mail.redeconfianca.com aceita mensagens de até 10 MB (SIZE 10240000) e o anexo vai em base64
# (+37%): 7 MB de arquivos é o que cabe. Se o servidor anunciar outro SIZE, o envio confere com ele.
LIMITE_ENVIO = 7 * 1024 * 1024       # anexos de um envio
# Arquivo grande (22/12/2026). Pedido: "Preciso que libere envio de anexos e videos até 300mb para qualquer
# usuário". Não cabe no e-mail (o Postfix aceita 10 MB; Gmail e Outlook recusam acima de 25–35 MB): o que passa do
# LIMITE_ENVIO sobe para o MinIO (link público e permanente, caminho aleatório) e vai como link no corpo, como o
# Gmail faz com o Drive. Até 300 MB por arquivo e por envio, somando os links (webmail/views.py api_arquivo_grande).
LIMITE_ARQUIVO_GRANDE = 300 * 1024 * 1024
PASTA_ARQUIVOS_GRANDES = 'webmail/arquivos'
IMAGEM_ASSINATURA = 'webmail/assinatura-rc.png'   # a logo da assinatura padrão (estático do portal)
LIMITE_IMAGEM_EMBUTIDA = 2 * 1024 * 1024


class ErroEmail(Exception):
    status = 400


class SenhaRecusada(ErroEmail):
    status = 401


class ServidorFora(ErroEmail):
    status = 503


class NaoEncontrada(ErroEmail):
    status = 404


def _host_porta(texto, porta_padrao):
    host, _, porta = texto.strip().partition(':')
    return host.strip(), int(porta) if porta.strip().isdigit() else porta_padrao


# O servidor de cada domínio da empresa, fixo no código: um .env antigo apontando para a UNI5 ou para o
# poste.io (WEBMAIL_IMAP_HOST de antes da virada de 24/11) não pode desviar o redeconfianca.com. O servidor
# é o da Central de E-mails (VPS 143.95.186.27, Virtualmin): IMAP 993 e SMTP 465 em mail.redeconfianca.com,
# os mesmos do Outlook e do celular. WEBMAIL_SERVIDORES_POR_DOMINIO ainda pode trocar um domínio de propósito.
SERVIDORES_FIXOS = {
    'redeconfianca.com': (('mail.redeconfianca.com', 993), ('mail.redeconfianca.com', 465)),
    'redeconfianca.com.br': (('mail.redeconfianca.com.br', 993), ('mail.redeconfianca.com.br', 465)),
}
# Servidores que deixaram de ter as caixas: configuração apontando para eles é ignorada.
HOSTS_DESATIVADOS = ('uni5.net',)


def _desativado(host):
    host = (host or '').strip().lower().rstrip('.')
    return any(host == h or host.endswith('.' + h) for h in HOSTS_DESATIVADOS)


def servidores_por_dominio():
    """{domínio: ((imap, porta), (smtp, porta))}: os fixos + WEBMAIL_SERVIDORES_POR_DOMINIO."""
    saida = dict(SERVIDORES_FIXOS)
    for item in (getattr(settings, 'WEBMAIL_SERVIDORES_POR_DOMINIO', '') or '').split(';'):
        dominio, _, hosts = item.partition('=')
        imap, _, smtp = hosts.partition(',')
        if dominio.strip() and imap.strip():
            par = (_host_porta(imap, 993), _host_porta(smtp or imap, 465))
            if _desativado(par[0][0]) or _desativado(par[1][0]):
                logger.warning('E-mail: %s ignorado (servidor desativado) — fica %s', item.strip(),
                               saida.get(dominio.strip().lower()))
                continue
            saida[dominio.strip().lower()] = par
    return saida


def _servidores(email=''):
    """O servidor do domínio do e-mail; domínio sem regra própria vai para WEBMAIL_IMAP_HOST/SMTP_HOST."""
    dominio = (email or '').rpartition('@')[2].strip().lower()
    mapa = servidores_por_dominio()
    if dominio in mapa:
        return mapa[dominio]
    imap = (settings.WEBMAIL_IMAP_HOST, settings.WEBMAIL_IMAP_PORT)
    smtp = (settings.WEBMAIL_SMTP_HOST, settings.WEBMAIL_SMTP_PORT)
    principal = mapa.get(_dominio_principal())
    if principal and (_desativado(imap[0]) or _desativado(smtp[0])):
        return principal
    return imap, smtp


def _dominio_principal():
    return ((getattr(settings, 'WEBMAIL_DOMINIOS', '') or '').split(',')[0] or '').strip().lower()


def _host_imap(email=''):
    return _servidores(email)[0]


def _host_smtp(email=''):
    return _servidores(email)[1]


# ── Conexão ───────────────────────────────────────────────────────────────

_USA_PINO = {}      # host → instante em que a verificação normal falhou


# Servidor que não respondeu fica "em pausa" por FORA_PAUSA segundos: cada caixa aberta confere
# novidades a cada 20 s, e com o servidor fora cada conferência prendia o portal por 20 s
# (TIMEOUT). Na pausa a resposta é imediata; passado o tempo, uma conexão tenta de novo.
FORA_PAUSA = 60
_FORA = {}          # (host, porta) → (instante da falha, mensagem)


def _servidor_em_pausa(chave):
    falha = _FORA.get(chave)
    if falha and time.time() - falha[0] < FORA_PAUSA:
        erro = ServidorFora(falha[1])
        erro.sem_conexao = True
        raise erro
    _FORA.pop(chave, None)


def _marcar_fora(chave, exc):
    if isinstance(exc, ConnectionRefusedError):
        # A porta abre para todo mundo e recusa só o portal: é o bloqueio automático do servidor
        # (fail2ban) depois de senhas erradas vindas do IP do portal — ver "Senha errada" abaixo.
        mensagem = (f'O servidor de e-mail ({chave[0]}) recusou a conexão do portal. Costuma ser o bloqueio '
                    'automático depois de várias senhas erradas; ele libera sozinho em alguns minutos.')
        logger.error('E-mail: %s:%s recusou a conexão (ConnectionRefusedError) — IP do portal bloqueado no '
                     'servidor de e-mail? (fail2ban: incluir o IP do portal em ignoreip)', chave[0], chave[1])
    else:
        mensagem = f'Servidor de e-mail fora do ar ({chave[0]}: {exc.__class__.__name__}).'
    _FORA[chave] = (time.time(), mensagem)
    erro = ServidorFora(mensagem)
    erro.sem_conexao = True               # a porta não abriu (o SMTP tenta a 587)
    return erro


def _abrir_tls(abrir_verificado, abrir_pinado, sock_de, host, porta=None):
    """Tenta o certificado válido; se não houver, só aceita o pinado."""
    chave = (host, porta)
    _servidor_em_pausa(chave)
    pinado_desde = _USA_PINO.get(host)
    if not pinado_desde or time.time() - pinado_desde > 3600:
        try:
            con = abrir_verificado(contexto_verificado())
            _USA_PINO.pop(host, None)
            return con
        except ssl.SSLCertVerificationError:
            _USA_PINO[host] = time.time()
        except (OSError, socket.timeout) as exc:
            raise _marcar_fora(chave, exc) from exc
    ctx = contexto_pinado()
    if ctx is None:
        raise ServidorFora(f'O certificado do servidor de e-mail ({host}) não é válido e o portal não tem '
                           'a impressão digital dele (WEBMAIL_TLS_SHA256).')
    try:
        con = abrir_pinado(ctx)
    except (OSError, socket.timeout) as exc:
        raise _marcar_fora(chave, exc) from exc
    try:
        conferir_pino(sock_de(con))
    except CertificadoNaoConfere as exc:
        _USA_PINO.pop(host, None)          # pode ter ganho o certificado válido
        try:
            sock_de(con).close()
        except OSError:
            pass
        raise ServidorFora(str(exc)) from exc
    return con


def _conectar_imap(email=''):
    host, porta = _host_imap(email)
    return _abrir_tls(
        lambda ctx: imaplib.IMAP4_SSL(host, porta, ssl_context=ctx, timeout=TIMEOUT),
        lambda ctx: imaplib.IMAP4_SSL(host, porta, ssl_context=ctx, timeout=TIMEOUT),
        lambda con: con.sock, host, porta)


def _smtp_starttls(host, porta, ctx):
    con = smtplib.SMTP(host, porta, timeout=TIMEOUT)
    try:
        con.ehlo()
        con.starttls(context=ctx)
    except Exception:
        try:
            con.close()
        except OSError:
            pass
        raise
    return con


def _conectar_smtp(email=''):
    """SMTP com TLS direto (465); se a porta não abrir — rede que barra a 465 —, a 587 com STARTTLS."""
    host, porta = _host_smtp(email)
    try:
        return _abrir_tls(
            lambda ctx: smtplib.SMTP_SSL(host, porta, context=ctx, timeout=TIMEOUT),
            lambda ctx: smtplib.SMTP_SSL(host, porta, context=ctx, timeout=TIMEOUT),
            lambda con: con.sock, host, porta)
    except ServidorFora as exc:
        if porta != 465 or not getattr(exc, 'sem_conexao', False):
            raise
        logger.warning('E-mail: SMTP %s:465 não abriu (%s); tentando a 587', host, exc)
        return _abrir_tls(lambda ctx: _smtp_starttls(host, 587, ctx), lambda ctx: _smtp_starttls(host, 587, ctx),
                          lambda con: con.sock, host, 587)


# ── Senha errada não volta ao servidor ────────────────────────────────────
# O servidor de e-mail (Virtualmin) bloqueia por alguns minutos o IP de onde vêm várias senhas
# erradas (fail2ban) — e o portal inteiro sai por um IP só. Uma pessoa com a senha antiga
# guardada, tentada de novo a cada página (a bolinha do menu), bloqueava o e-mail de todo mundo
# (ConnectionRefusedError, 24–25/11). Por isso a senha recusada fica lembrada no cache
# compartilhado e não vai de novo ao servidor; e senhas digitadas na tela de entrar param
# quando o portal já levou RECUSAS_NO_PORTAL recusas na janela.
RECUSA_LEMBRADA = 15 * 60
RECUSAS_NO_PORTAL = 3
JANELA_RECUSAS = 10 * 60
CHAVE_RECUSAS = 'webmail:recusas_do_portal'
MSG_RECUSADA = 'O servidor recusou o e-mail ou a senha.'
# Respostas do Dovecot que não são senha errada (servidor ocupado, limite de conexões).
_NAO_E_SENHA = ('[UNAVAILABLE]', '[LIMIT]', '[SERVERBUG]', '[INUSE]', 'TEMPORARY', 'MAXIMUM NUMBER OF CONNECTIONS')


def _cache():
    from django.core.cache import cache
    return cache


def _chave_recusa(email, senha):
    bruto = f'{(email or "").strip().lower()}\0{senha or ""}'.encode('utf-8')
    return 'webmail:recusada:' + hmac.new(settings.SECRET_KEY.encode(), bruto, hashlib.sha256).hexdigest()


def conferir_recusa(email, senha):
    """SenhaRecusada na hora, sem ir ao servidor, se essa senha deste e-mail já foi recusada há pouco."""
    try:
        recusada = _cache().get(_chave_recusa(email, senha))
    except Exception:  # noqa: BLE001 — cache fora não impede de entrar
        recusada = None
    if recusada:
        raise SenhaRecusada(MSG_RECUSADA)


def lembrar_recusa(email, senha):
    try:
        cache = _cache()
        cache.set(_chave_recusa(email, senha), 1, RECUSA_LEMBRADA)
        if not cache.add(CHAVE_RECUSAS, 1, JANELA_RECUSAS):
            cache.incr(CHAVE_RECUSAS)
    except Exception:  # noqa: BLE001
        pass
    logger.warning('E-mail: o servidor recusou a senha de %s (não será tentada de novo por %d min)',
                   email, RECUSA_LEMBRADA // 60)


def portal_no_limite():
    """O portal já levou recusas demais na janela: mais uma pode bloquear o IP dele no servidor."""
    try:
        return int(_cache().get(CHAVE_RECUSAS) or 0) >= RECUSAS_NO_PORTAL
    except Exception:  # noqa: BLE001
        return False


def _entrar_imap(con, email, senha):
    conferir_recusa(email, senha)
    try:
        if 'AUTH=PLAIN' in con.capabilities:
            # PLAIN em UTF-8: o LOGIN do imaplib só aceita senha ASCII.
            con.authenticate('PLAIN', lambda _: f'\0{email}\0{senha}'.encode('utf-8'))
        else:
            con.login(email, senha)
    except imaplib.IMAP4.error as exc:
        texto = str(exc)
        if any(m in texto.upper() for m in _NAO_E_SENHA):
            raise ServidorFora(f'O servidor de e-mail não deixou entrar agora ({texto[:150]}). '
                               'Tente de novo em instantes.') from exc
        lembrar_recusa(email, senha)
        raise SenhaRecusada(MSG_RECUSADA) from exc


def _fechar_imap(con):
    try:
        con.shutdown()
    except (OSError, AttributeError):
        pass


def testar_login(email, senha):
    """Confere a credencial sem guardar nada. Usado na tela de entrar."""
    conferir_recusa(email, senha)
    if portal_no_limite():
        raise ServidorFora('Várias senhas erradas foram digitadas no portal nos últimos minutos e o servidor '
                           'de e-mail bloqueia o portal inteiro se vierem mais. Espere uns 10 minutos e '
                           'confira a senha antes de tentar de novo.')
    con = _conectar_imap(email)
    try:
        _entrar_imap(con, email, senha)
    finally:
        try:
            con.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def _q(nome):
    """Nome de pasta entre aspas, como o IMAP pede (o imaplib não põe)."""
    return '"' + nome.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _uids(lista):
    saida = []
    for u in lista or []:
        u = str(u).strip()
        if u.isdigit():
            saida.append(u)
    if not saida:
        raise ErroEmail('Nenhuma mensagem selecionada.')
    return ','.join(saida)


class Sessao:
    def __init__(self, conta):
        self.chave = (conta.pk, conta.credencial_em)
        self.email = conta.email
        self._senha = conta.senha()
        self.con = None
        self.pasta = None
        self.caps = set()
        self.usada = 0.0
        self.trava = threading.RLock()
        self._pastas = None
        self._pastas_em = 0.0
        self.prefixo = ''          # namespace pessoal ("INBOX." na UNI5; "" no servidor novo)
        self.buscas = {}           # (pasta, busca, filtro) → (marca da pasta, UIDs em ordem)
        self.regras_vistas = None  # (regras, marca da entrada) da última aplicação automática

    def abrir(self):
        if not self._senha:
            raise SenhaRecusada('A senha guardada não pôde ser lida. Entre de novo.')
        conferir_recusa(self.email, self._senha)
        con = _conectar_imap(self.email)
        try:
            _entrar_imap(con, self.email, self._senha)
        except ErroEmail:
            _fechar_imap(con)
            raise
        try:
            typ, dados = con.capability()
            self.caps = set((dados[0] or b'').decode().upper().split()) if typ == 'OK' else set()
        except imaplib.IMAP4.error:
            self.caps = set()
        self.prefixo = _prefixo_pessoal(con) if 'NAMESPACE' in self.caps else ''
        self.con, self.pasta, self.usada = con, None, time.time()

    def fechar(self):
        con, self.con, self.pasta = self.con, None, None
        if con is not None:
            try:
                con.shutdown()
            except OSError:
                pass

    def garantir(self):
        if self.con is None:
            self.abrir()
            return
        if time.time() - self.usada > CONFERIR_APOS:
            try:
                self.con.noop()
            except (imaplib.IMAP4.abort, imaplib.IMAP4.error, OSError):
                self.fechar()
                self.abrir()

    def selecionar(self, pasta, forcar=False, sincronizar=False):
        if self.pasta == pasta and not forcar:
            if sincronizar:
                # A pasta já estava aberta: o NOOP traz o que chegou desde então
                # (o servidor só conta mensagem nova quando o cliente pergunta).
                self.con.noop()
            return
        typ, dados = self.con.select(_q(pasta))
        if typ != 'OK':
            self.pasta = None
            raise NaoEncontrada('Pasta não encontrada.')
        self.pasta = pasta

    def uid(self, comando, *args):
        typ, dados = self.con.uid(comando, *args)
        if typ != 'OK':
            raise ErroEmail(f'O servidor recusou {comando}: {(dados or [b""])[0]!r}')
        return dados


def _prefixo_pessoal(con):
    """Prefixo das pastas da pessoa, do NAMESPACE: '(("INBOX." ".")) NIL NIL' → 'INBOX.'."""
    try:
        typ, dados = con.namespace()
    except (imaplib.IMAP4.error, OSError):
        return ''
    texto = (dados[0] or b'').decode('utf-8', 'replace') if typ == 'OK' and dados else ''
    m = re.match(r'\s*\(\("([^"]*)"', texto)
    return m.group(1) if m else ''


_SESSOES = {}
_TRAVA = threading.Lock()


def _sessao(conta):
    agora = time.time()
    with _TRAVA:
        for chave, s in list(_SESSOES.items()):
            if agora - s.usada > OCIOSA and s.trava.acquire(blocking=False):
                try:
                    s.fechar()
                    _SESSOES.pop(chave, None)
                finally:
                    s.trava.release()
        s = _SESSOES.get(conta.pk)
        if s is None or s.chave != (conta.pk, conta.credencial_em):
            if s is not None:
                s.fechar()
            s = Sessao(conta)
            _SESSOES[conta.pk] = s
        return s


def esquecer(conta_pk):
    with _TRAVA:
        s = _SESSOES.pop(conta_pk, None)
    if s is not None:
        s.fechar()


def executar(conta, funcao):
    """Roda ``funcao(sessao)`` com a conexão viva; reabre uma vez se ela cair."""
    s = _sessao(conta)
    with s.trava:
        for tentativa in (1, 2):
            try:
                s.garantir()
                return funcao(s)
            except (imaplib.IMAP4.abort, OSError, ssl.SSLError) as exc:
                s.fechar()
                if tentativa == 2:
                    raise ServidorFora('A conexão com o servidor de e-mail caiu.') from exc
            finally:
                s.usada = time.time()


# ── Pastas ────────────────────────────────────────────────────────────────

PAPEL_POR_FLAG = {'\\sent': 'enviados', '\\drafts': 'rascunhos', '\\trash': 'lixeira',
                  '\\junk': 'spam', '\\archive': 'arquivo'}
PAPEL_POR_NOME = {
    'sent': 'enviados', 'sent items': 'enviados', 'sent messages': 'enviados', 'enviados': 'enviados',
    'itens enviados': 'enviados', 'drafts': 'rascunhos', 'rascunhos': 'rascunhos',
    'trash': 'lixeira', 'deleted items': 'lixeira', 'deleted messages': 'lixeira', 'lixeira': 'lixeira',
    'itens excluídos': 'lixeira', 'junk': 'spam', 'spam': 'spam', 'junk e-mail': 'spam',
    'lixo eletrônico': 'spam', 'archive': 'arquivo', 'arquivo': 'arquivo', 'arquivos': 'arquivo',
}
ROTULO_PAPEL = {'entrada': 'Caixa de entrada', 'enviados': 'Enviados', 'rascunhos': 'Rascunhos',
                'lixeira': 'Lixeira', 'spam': 'Spam', 'arquivo': 'Arquivo'}
ORDEM_PAPEL = ['entrada', 'rascunhos', 'enviados', 'arquivo', 'spam', 'lixeira']
NOME_PADRAO = {'enviados': 'Sent', 'rascunhos': 'Drafts', 'lixeira': 'Trash', 'spam': 'Junk',
               'arquivo': 'Archive'}


def _listar_pastas(s, forcar=False):
    if s._pastas is not None and not forcar and time.time() - s._pastas_em < 60:
        return s._pastas
    typ, dados = s.con.list('""', '"*"')
    if typ != 'OK':
        raise ErroEmail('Não consegui listar as pastas.')
    pastas = []
    vistos = set()
    for p in pastas_do_list(dados):
        if '\\noselect' in p['flags'] or '\\nonexistent' in p['flags']:
            continue
        nome = p['nome']
        legivel = utf7_decodificar(nome)
        # Servidor com namespace "INBOX." (UNI5) guarda tudo abaixo da entrada: "INBOX.Sent"
        # é a pasta Enviados de primeiro nível para quem lê.
        relativo = legivel
        if s.prefixo and nome.upper() != 'INBOX' and legivel.upper().startswith(s.prefixo.upper()):
            relativo = legivel[len(s.prefixo):]
        folha = relativo.split(p['delim'])[-1] if p['delim'] else relativo
        nivel = relativo.count(p['delim']) if p['delim'] else 0
        papel = 'entrada' if nome.upper() == 'INBOX' else None
        if not papel:
            papel = next((PAPEL_POR_FLAG[f] for f in p['flags'] if f in PAPEL_POR_FLAG), None)
        if not papel and nivel == 0:
            papel = PAPEL_POR_NOME.get(folha.strip().lower())
        if papel in vistos and papel != 'entrada':
            papel = None                     # dois "Enviados": o segundo é pasta comum
        if papel:
            vistos.add(papel)
        pastas.append({
            'id': nome,
            'nome': ROTULO_PAPEL.get(papel) or folha,
            'caminho': relativo,
            'nivel': nivel,
            'papel': papel or '',
            'delim': p['delim'] or '',
        })

    def ordem(p):
        if p['papel'] in ORDEM_PAPEL:
            return (ORDEM_PAPEL.index(p['papel']), '')
        return (len(ORDEM_PAPEL), p['caminho'].lower())
    pastas.sort(key=ordem)
    s._pastas, s._pastas_em = pastas, time.time()
    return pastas


def pasta_do_papel(s, papel, criar=True):
    for p in _listar_pastas(s):
        if p['papel'] == papel:
            return p['id']
    if not criar:
        return None
    nome = s.prefixo + NOME_PADRAO[papel]
    typ, _dados = s.con.create(_q(nome))
    try:
        s.con.subscribe(_q(nome))
    except imaplib.IMAP4.error:
        pass
    _listar_pastas(s, forcar=True)
    if typ != 'OK' and nome not in {p['id'] for p in s._pastas or []}:
        raise ErroEmail(f'O servidor não criou a pasta {ROTULO_PAPEL.get(papel, nome)}.')
    return nome


def _status(s, nome, itens='(MESSAGES UNSEEN)'):
    typ, dados = s.con.status(_q(nome), itens)
    if typ != 'OK' or not dados:
        return {}
    vals = valores(dados)
    lista = next((v for v in vals if isinstance(v, list)), [])
    saida = {}
    for i in range(0, len(lista) - 1, 2):
        try:
            saida[str(lista[i]).upper()] = int(lista[i + 1])
        except (TypeError, ValueError):
            pass
    return saida


def pastas(s):
    saida = []
    for p in _listar_pastas(s):
        st = _status(s, p['id'])
        saida.append({**p, 'total': st.get('MESSAGES', 0), 'nao_lidas': st.get('UNSEEN', 0)})
    return saida


def _pasta_por_id(s, pasta_id):
    p = next((p for p in _listar_pastas(s, forcar=True) if p['id'] == pasta_id), None)
    if p is None:
        raise NaoEncontrada('Pasta não encontrada.')
    return p


def pasta_do_sistema(p):
    """Caixa de entrada, Enviados, Rascunhos, Lixeira, Spam e Arquivo: não mudam de nome nem somem."""
    return bool(p.get('papel')) or (p.get('id') or '').upper() == 'INBOX'


MSG_PASTA_SISTEMA = ('Essa é uma pasta do sistema (Caixa de entrada, Enviados, Rascunhos, Lixeira, Spam ou '
                     'Arquivo): ela não pode ser renomeada nem apagada.')


def _esquecer_pasta(s, pasta_id):
    """A pasta mudou de nome ou sumiu: nada guardado na sessão aponta mais para ela."""
    if s.pasta == pasta_id:
        s.pasta = None
    for chave in [k for k in s.buscas if k[0] == pasta_id]:
        s.buscas.pop(chave, None)


def criar_pasta(s, nome, pai=''):
    """Pasta nova no primeiro nível ou, com ``pai`` (id de uma pasta), dentro dela."""
    from .imap_parser import utf7_codificar
    nome = (nome or '').strip().replace('"', '')[:80]
    if not nome:
        raise ErroEmail('Dê um nome à pasta.')
    if pai:
        p = _pasta_por_id(s, pai)
        if not p['delim']:
            raise ErroEmail('O servidor não aceita pastas dentro de outras.')
        bruto = p['id'] + p['delim'] + utf7_codificar(nome)
    else:
        bruto = s.prefixo + utf7_codificar(nome)
    typ, _ = s.con.create(_q(bruto))
    if typ != 'OK':
        raise ErroEmail('O servidor não criou a pasta (o nome já existe?).')
    try:
        s.con.subscribe(_q(bruto))
    except imaplib.IMAP4.error:
        pass
    _listar_pastas(s, forcar=True)
    return bruto


def renomear_pasta(s, pasta_id, nome):
    """Novo nome para uma pasta da pessoa (fica no mesmo lugar; as subpastas vão junto).

    Pedido de 05/12/2026 ("configurar corretamente as pastas pra ficar organizado").
    Devolve ``(id_novo, delimitador)`` — quem guarda o id antigo (as regras) acerta o seu.
    """
    from .imap_parser import utf7_codificar
    p = _pasta_por_id(s, pasta_id)
    if pasta_do_sistema(p):
        raise ErroEmail(MSG_PASTA_SISTEMA)
    nome = (nome or '').strip().replace('"', '')[:80]
    if not nome:
        raise ErroEmail('Dê um nome à pasta.')
    delim = p['delim']
    if delim and delim in nome:
        raise ErroEmail(f'Use só o nome da pasta, sem "{delim}".')
    pai = p['id'].rsplit(delim, 1)[0] + delim if delim and delim in p['id'] else ''
    if not pai and s.prefixo and p['id'].upper().startswith(s.prefixo.upper()):
        pai = p['id'][:len(s.prefixo)]
    return _renomear_para(s, p, pai + utf7_codificar(nome)), delim


def _renomear_para(s, p, novo):
    """RENAME no servidor (as subpastas vão junto) e assinatura acertada. Devolve o id novo."""
    if novo == p['id']:
        return novo
    if s.pasta == p['id'] or (p['delim'] and (s.pasta or '').startswith(p['id'] + p['delim'])):
        s.selecionar('INBOX', forcar=True)       # pasta aberta não muda de lugar em todo servidor
    typ, _ = s.con.rename(_q(p['id']), _q(novo))
    if typ != 'OK':
        raise ErroEmail('O servidor não aceitou (já existe outra pasta com esse nome lá?).')
    for comando, alvo in ((s.con.unsubscribe, p['id']), (s.con.subscribe, novo)):
        try:
            comando(_q(alvo))
        except imaplib.IMAP4.error:
            pass
    _esquecer_pasta(s, p['id'])
    _listar_pastas(s, forcar=True)
    return novo


def mover_pasta(s, pasta_id, pai_id=''):
    """Põe uma pasta da pessoa dentro de outra (``pai_id``) ou no primeiro nível (vazio).

    Pedido de 09/12/2026 ("criar subpastas, renomear, organizar"). Mesmo nome, outro lugar;
    as subpastas vão junto. Devolve ``(id_novo, delimitador)``.
    """
    p = _pasta_por_id(s, pasta_id)
    if pasta_do_sistema(p):
        raise ErroEmail(MSG_PASTA_SISTEMA)
    delim = p['delim']
    if not delim:
        raise ErroEmail('O servidor não aceita pastas dentro de outras.')
    folha = p['id'].rsplit(delim, 1)[-1] if delim in p['id'] else p['id']
    if s.prefixo and folha.upper().startswith(s.prefixo.upper()):
        folha = folha[len(s.prefixo):]
    if pai_id:
        pai = _pasta_por_id(s, pai_id)
        if pai['id'] == p['id'] or pai['id'].startswith(p['id'] + delim):
            raise ErroEmail('Não dá para pôr uma pasta dentro dela mesma.')
        if pasta_do_sistema(pai):
            raise ErroEmail('Pastas novas ficam no primeiro nível ou dentro das suas pastas.')
        novo = pai['id'] + delim + folha
    else:
        novo = s.prefixo + folha
    return _renomear_para(s, p, novo), delim


def apagar_pasta(s, pasta_id):
    """Apaga uma pasta da pessoa — só vazia e sem subpastas (nada se perde sem querer)."""
    p = _pasta_por_id(s, pasta_id)
    if pasta_do_sistema(p):
        raise ErroEmail(MSG_PASTA_SISTEMA)
    filhas = [q for q in s._pastas or [] if p['delim'] and q['id'].startswith(p['id'] + p['delim'])]
    if filhas:
        raise ErroEmail('Essa pasta tem subpastas: apague ou renomeie as subpastas antes.')
    total = _status(s, p['id'], '(MESSAGES)').get('MESSAGES', 0)
    if total:
        raise ErroEmail(f'Só dá para apagar pasta vazia: mova ou exclua as {total} mensage'
                        f'{"ns" if total > 1 else "m"} dela antes.')
    if s.pasta == p['id']:
        s.selecionar('INBOX', forcar=True)       # o servidor não apaga a pasta que está aberta
    typ, _ = s.con.delete(_q(p['id']))
    if typ != 'OK':
        raise ErroEmail('O servidor não apagou a pasta.')
    try:
        s.con.unsubscribe(_q(p['id']))
    except imaplib.IMAP4.error:
        pass
    _esquecer_pasta(s, p['id'])
    _listar_pastas(s, forcar=True)
    return p['id']


# ── Lista de mensagens ────────────────────────────────────────────────────

_MESES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def _data_imap(d):
    return f'{d.day}-{_MESES[d.month - 1]}-{d.year}'


def _internaldate(texto):
    m = re.match(r'\s*(\d{1,2})-(\w{3})-(\d{4}) (\d\d):(\d\d):(\d\d) ([+-])(\d\d)(\d\d)', texto or '')
    if not m:
        return None
    dia, mes, ano, h, mi, se, sinal, oh, om = m.groups()
    try:
        tz = dt_timezone((1 if sinal == '+' else -1) * timedelta(hours=int(oh), minutes=int(om)))
        return datetime(int(ano), _MESES.index(mes.title()) + 1, int(dia), int(h), int(mi), int(se), tzinfo=tz)
    except ValueError:
        return None


def _data_da_mensagem(cab, interna):
    data = None
    if cab.get('Date'):
        try:
            data = parsedate_to_datetime(cab.get('Date'))
            if data.tzinfo is None:
                data = data.replace(tzinfo=dt_timezone.utc)
        except (TypeError, ValueError, IndexError):
            data = None
    return data or _internaldate(interna)


def _tem_anexo(estrutura):
    for p in partes_da_estrutura(estrutura):
        if p['disposicao'] == 'attachment':
            return True
        if p['nome'] and p['tipo'] not in ('text',) and p['disposicao'] != 'inline':
            return True
        if p['tipo'] == 'message':
            return True
    return False


def _previa(dados):
    valor = dados.get('PREVIEW')
    if valor is None and isinstance(dados.get('SNIPPET'), list) and len(dados['SNIPPET']) > 1:
        valor = dados['SNIPPET'][1]
    if isinstance(valor, bytes):
        valor = valor.decode('utf-8', 'replace')
    return re.sub(r'\s+', ' ', valor or '').strip()[:200]


def _itens_previa(s):
    if 'PREVIEW' in s.caps:
        return ' PREVIEW'
    if 'SNIPPET=FUZZY' in s.caps:
        return ' SNIPPET (FUZZY)'
    return ''


def _resumos(s, uids):
    """Cabeçalho e marcas de cada UID (sem baixar o corpo)."""
    if not uids:
        return []
    itens = ('(UID FLAGS INTERNALDATE RFC822.SIZE BODYSTRUCTURE '
             'BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE)]' + _itens_previa(s) + ')')
    dados = s.uid('FETCH', ','.join(uids), itens)
    parser = BytesHeaderParser()
    por_uid = {}
    for r in respostas_fetch(dados):
        uid = str(r.get('UID') or '')
        if not uid:
            continue
        cab = parser.parsebytes(chave_body(r) or b'')
        flags = {str(f).lower() for f in (r.get('FLAGS') or [])}
        data = _data_da_mensagem(cab, r.get('INTERNALDATE'))
        de = conteudo.enderecos(cab.get('From'))
        por_uid[uid] = {
            'uid': int(uid),
            'de': de[0] if de else {'nome': '', 'email': ''},
            'para': conteudo.enderecos(cab.get('To')),
            'assunto': conteudo.cabecalho(cab.get('Subject')) or '(sem assunto)',
            'data': data.isoformat() if data else None,
            'lida': '\\seen' in flags,
            'sinalizada': '\\flagged' in flags,
            'respondida': '\\answered' in flags,
            'encaminhada': '$forwarded' in flags,
            'rascunho': '\\draft' in flags,
            'tamanho': int(r.get('RFC822.SIZE') or 0),
            'anexo': _tem_anexo(r.get('BODYSTRUCTURE')),
            'previa': _previa(r),
        }
    return [por_uid[u] for u in uids if u in por_uid]


CAMPOS_CABECALHO = ('SUBJECT', 'FROM', 'TO', 'CC')
MAX_BUSCAS_GUARDADAS = 24


def _ordenar(s, criterios):
    """UIDs que batem com os critérios, da mensagem mais nova para a mais antiga.

    Com SORT (o Dovecot tem), a ordem é a da data da mensagem — a mesma que a
    lista mostra. Ordenar só por UID põe no topo a mensagem antiga movida de
    pasta (ganha UID novo); e a data de chegada (ARRIVAL) se embaralha quando a
    caixa é migrada de servidor ou a entrega atrasa — foi o que aconteceu na
    troca para o mail.redeconfianca.com em 24/11/2026.
    """
    criterios = list(criterios or []) or ['ALL']
    if 'SORT' in s.caps:
        dados = s.uid('SORT', '(REVERSE DATE)', 'UTF-8', *criterios)
        vistos, ordem = set(), []
        for u in (dados[0] or b'').split():
            if u.isdigit() and int(u) not in vistos:
                vistos.add(int(u))
                ordem.append(int(u))
        return ordem
    dados = s.uid('SEARCH', 'CHARSET', 'UTF-8', *criterios) if any(isinstance(c, bytes) for c in criterios) \
        else s.uid('SEARCH', *criterios)
    return sorted({int(u) for u in (dados[0] or b'').split() if u.isdigit()}, reverse=True)


def _literal_mais(texto):
    """String do IMAP em LITERAL+ ({n+}): vai junto do comando, sem esperar o servidor."""
    dado = texto.encode('utf-8')
    return b'{%d+}\r\n' % len(dado) + dado


def _criterio_cabecalho(s, busca):
    """Critério "assunto, remetente, para ou cópia contém" — como o webmail do servidor busca.

    Os cabeçalhos ficam no índice do Dovecot: 0,2 s numa caixa de 4,7 mil mensagens,
    contra 7 a 12 s do TEXT (que lê o corpo de todas). Com LITERAL+, os quatro campos
    vão numa consulta só; sem ele, uma busca por campo e o resultado vira um conjunto
    de UIDs.
    """
    if 'LITERAL+' in s.caps:
        lit = _literal_mais(busca)
        return [b'OR OR OR SUBJECT ' + lit + b' FROM ' + lit + b' TO ' + lit + b' CC ' + lit]
    achados = set()
    for campo in CAMPOS_CABECALHO:
        s.con.literal = busca.encode('utf-8')
        dados = s.uid('SEARCH', 'CHARSET', 'UTF-8', campo)
        achados.update(int(u) for u in (dados[0] or b'').split() if u.isdigit())
    if not achados:
        return None
    return ['UID', ','.join(str(u) for u in sorted(achados))]


def _buscar(s, criterios, busca=''):
    """UIDs (mais nova primeiro) que batem com os critérios e com a busca nos cabeçalhos."""
    criterios = list(criterios or [])
    busca = (busca or '').strip()
    if busca:
        extra = _criterio_cabecalho(s, busca)
        if extra is None:
            return []
        criterios += extra
    return _ordenar(s, criterios)


def marca(s, pasta):
    """O "estado" da pasta: muda com mensagem nova, apagada ou marca trocada (CONDSTORE).

    Uma consulta de 0,03 s que diz se uma lista ou busca guardada ainda vale.
    """
    itens = '(MESSAGES UIDNEXT UIDVALIDITY' + (' HIGHESTMODSEQ' if 'CONDSTORE' in s.caps else '') + ')'
    st = _status(s, pasta, itens)
    return '|'.join(str(st.get(k, '')) for k in ('MESSAGES', 'UIDNEXT', 'UIDVALIDITY', 'HIGHESTMODSEQ'))


def _criterios_do_filtro(filtro):
    if filtro == 'nao_lidas':
        return ['UNSEEN']
    if filtro in ('importantes', 'sinalizadas'):
        return ['FLAGGED']                 # "Importante" é a marca \\Flagged do IMAP
    if filtro == 'anexos':
        return ['HEADER', 'Content-Type', 'multipart/mixed']
    return []


def listar(s, pasta, pagina=1, busca='', filtro='', no_texto=None):
    """Uma página da pasta (ou da busca).

    ``no_texto``: função ``marca -> UIDs | None`` com o que a busca no TEXTO das
    mensagens já achou (ela roda à parte, ``buscar_no_texto``); o que só aparece lá
    entra na lista e vem marcado em ``so_no_texto``.

    A lista ordenada de UIDs fica guardada na sessão com a marca da pasta: trocar de
    página, voltar para a busca ou atualizar sem nada novo não refaz a busca.
    """
    s.selecionar(pasta, sincronizar=True)
    busca = (busca or '').strip()[:200]
    criterios = _criterios_do_filtro(filtro)
    estado = marca(s, pasta)
    chave = (pasta, busca.lower(), filtro)
    guardada = s.buscas.get(chave)
    if guardada and guardada[0] == estado:
        uids = guardada[1]
    else:
        uids = _buscar(s, criterios, busca)
        s.buscas[chave] = (estado, uids)
        while len(s.buscas) > MAX_BUSCAS_GUARDADAS:
            s.buscas.pop(next(iter(s.buscas)))

    so_no_texto = []
    if busca and no_texto is not None:
        do_texto = no_texto(estado)
        if do_texto:
            extras = set(do_texto) - set(uids)
            if extras:
                juntos = sorted(set(uids) | extras)
                uids = _ordenar(s, criterios + ['UID', ','.join(map(str, juntos))])
                so_no_texto = sorted(extras)

    total = len(uids)
    pagina = max(1, pagina)
    fatia = [str(u) for u in uids[(pagina - 1) * POR_PAGINA: pagina * POR_PAGINA]]
    return {
        'pasta': pasta,
        'total': total,
        'pagina': pagina,
        'paginas': max(1, -(-total // POR_PAGINA)),
        'mensagens': _resumos(s, fatia),
        'marca': estado,
        'so_no_texto': [u for u in so_no_texto if str(u) in fatia],
        'total_no_texto': len(so_no_texto),
    }


# ── Busca em todas as pastas (09/12/2026) ─────────────────────────────────
# Pedido: "A busca deve buscar de todas as pastas e lugares do email, inclusive enviados".
# Assunto, remetente, para e cópia (o índice do servidor responde rápido) em cada pasta; a lista
# junta tudo pela data. As UIDs de cada pasta ficam 60 s na sessão: trocar de página não refaz.

TODAS = '*'
GUARDAR_TODAS_SEGUNDOS = 60


def _datas(s, uids):
    """{uid: datetime} das mensagens da pasta aberta (data da mensagem, como a ordem da lista)."""
    if not uids:
        return {}
    dados = s.uid('FETCH', ','.join(str(u) for u in uids), '(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (DATE)])')
    parser = BytesHeaderParser()
    saida = {}
    for r in respostas_fetch(dados):
        uid = r.get('UID')
        if uid:
            saida[int(uid)] = _data_da_mensagem(parser.parsebytes(chave_body(r) or b''), r.get('INTERNALDATE'))
    return saida


def listar_todas(s, pagina=1, busca='', filtro=''):
    """Uma página da busca em todas as pastas; cada mensagem diz de que pasta é."""
    busca = (busca or '').strip()[:200]
    pagina = max(1, pagina)
    vazio = {'pasta': TODAS, 'total': 0, 'pagina': pagina, 'paginas': 1, 'mensagens': [], 'marca': '',
             'so_no_texto': [], 'total_no_texto': 0, 'pastas_com': {}}
    if len(busca) < 2:
        return vazio
    pastas_ = {p['id']: p for p in _listar_pastas(s)}
    chave = (TODAS, busca.lower(), filtro)
    guardada = s.buscas.get(chave)
    if guardada and time.time() - guardada[0] < GUARDAR_TODAS_SEGUNDOS:
        por_pasta = guardada[1]
    else:
        criterios = _criterios_do_filtro(filtro)
        por_pasta = {}
        for pid in pastas_:
            try:
                s.selecionar(pid)
                uids = _buscar(s, criterios, busca)
            except (NaoEncontrada, imaplib.IMAP4.error):
                continue
            if uids:
                por_pasta[pid] = uids
        s.buscas[chave] = (time.time(), por_pasta)
        while len(s.buscas) > MAX_BUSCAS_GUARDADAS:
            s.buscas.pop(next(iter(s.buscas)))
    total = sum(len(u) for u in por_pasta.values())
    if not total:
        return vazio
    # Cada pasta já vem da mais nova para a mais antiga: as N primeiras da busca toda estão entre
    # as N primeiras de cada pasta.
    limite = pagina * POR_PAGINA
    candidatas = []
    for pid, uids in por_pasta.items():
        s.selecionar(pid)
        datas = _datas(s, uids[:limite])
        candidatas += [(datas.get(u), pid, u) for u in uids[:limite]]
    minimo = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
    candidatas.sort(key=lambda c: (c[0] or minimo), reverse=True)
    fatia = candidatas[(pagina - 1) * POR_PAGINA: limite]
    resumos = {}
    for pid in {c[1] for c in fatia}:
        s.selecionar(pid)
        for m in _resumos(s, [str(c[2]) for c in fatia if c[1] == pid]):
            resumos[(pid, m['uid'])] = m
    mensagens = []
    for _data, pid, uid in fatia:
        m = resumos.get((pid, uid))
        if m:
            p = pastas_[pid]
            mensagens.append({**m, 'pasta': pid, 'pasta_nome': p['nome'] if p['papel'] else p['caminho'],
                              'papel': p['papel']})
    return {**vazio, 'total': total, 'paginas': max(1, -(-total // POR_PAGINA)), 'mensagens': mensagens,
            'pastas_com': {pid: len(u) for pid, u in por_pasta.items()}}


DIAS_TEXTO_RECENTE = 90


def buscar_no_texto(conta, pasta, busca, filtro='', ao_achar=None):
    """Busca no corpo das mensagens, numa conexão SÓ DELA (pasta aberta como leitura).

    O Dovecot do servidor não tem índice de texto: o TEXT lê todas as mensagens
    (7–12 s numa caixa de 4,7 mil). Por isso roda em segundo plano, sem segurar a
    conexão da pessoa — ela continua abrindo e lendo e-mails enquanto isso — e em
    duas etapas: os últimos 90 dias primeiro (~1 s, onde quase sempre está o que se
    procura) e depois o resto. ``ao_achar(uids, parcial)`` recebe cada etapa.
    """
    conferir_recusa(conta.email, conta.senha())
    host, porta = _host_imap(conta.email)
    con = _abrir_tls(
        lambda ctx: imaplib.IMAP4_SSL(host, porta, ssl_context=ctx, timeout=TIMEOUT_TEXTO),
        lambda ctx: imaplib.IMAP4_SSL(host, porta, ssl_context=ctx, timeout=TIMEOUT_TEXTO),
        lambda c: c.sock, host, porta)

    def procurar(*periodo):
        con.literal = busca.encode('utf-8')
        typ, dados = con.uid('SEARCH', 'CHARSET', 'UTF-8', *_criterios_do_filtro(filtro), *periodo, 'TEXT')
        if typ != 'OK':
            raise ErroEmail('O servidor recusou a busca no texto.')
        return {int(u) for u in (dados[0] or b'').split() if u.isdigit()}

    try:
        _entrar_imap(con, conta.email, conta.senha())
        typ, _ = con.select(_q(pasta), readonly=True)
        if typ != 'OK':
            raise NaoEncontrada('Pasta não encontrada.')
        corte = _data_imap(timezone.localdate() - timedelta(days=DIAS_TEXTO_RECENTE))
        achados = procurar('SINCE', corte)
        if ao_achar:
            ao_achar(sorted(achados), True)
        achados |= procurar('BEFORE', corte)
        if ao_achar:
            ao_achar(sorted(achados), False)
        return sorted(achados)
    finally:
        try:
            con.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


# ── Leitura ───────────────────────────────────────────────────────────────

def _estrutura_e_cabecalho(s, uid):
    dados = s.uid('FETCH', uid, '(UID FLAGS INTERNALDATE BODYSTRUCTURE BODY.PEEK[HEADER])')
    for r in respostas_fetch(dados):
        if str(r.get('UID')) == str(uid):
            return r
    raise NaoEncontrada('Essa mensagem não está mais nesta pasta.')


def _baixar_secoes(s, uid, secoes):
    if not secoes:
        return {}
    itens = '(UID ' + ' '.join(f'BODY.PEEK[{sec}]' for sec in secoes) + ')'
    saida = {}
    for r in respostas_fetch(s.uid('FETCH', uid, itens)):
        for chave, valor in r.items():
            m = re.match(r'BODY\[([\d.]+)\]', chave)
            if m:
                saida[m.group(1)] = valor if isinstance(valor, bytes) else (valor or '').encode('utf-8')
    return saida


def _nome_anexo(p):
    nome = conteudo.cabecalho(p['nome']) if p['nome'] else ''
    if nome:
        return nome
    ext = {'pdf': '.pdf', 'jpeg': '.jpg', 'png': '.png', 'gif': '.gif', 'rfc822': '.eml',
           'zip': '.zip', 'plain': '.txt', 'html': '.html', 'calendar': '.ics'}.get(p['subtipo'], '')
    return f'anexo-{p["secao"]}{ext}'


def ler(s, pasta, uid, imagens=False):
    s.selecionar(pasta)
    uid = str(int(uid))
    r = _estrutura_e_cabecalho(s, uid)
    cab = BytesHeaderParser().parsebytes(chave_body(r) or b'')
    partes = partes_da_estrutura(r.get('BODYSTRUCTURE'))

    def texto(sub):
        return next((p for p in partes if p['tipo'] == 'text' and p['subtipo'] == sub
                     and p['disposicao'] != 'attachment'), None)
    parte_html, parte_txt = texto('html'), texto('plain')
    cids_usados = [p for p in partes if p['tipo'] == 'image' and p['id']]
    secoes = [p['secao'] for p in (parte_html, parte_txt) if p]
    soma = 0
    for p in cids_usados:
        if soma + p['tamanho'] <= LIMITE_INLINE:
            secoes.append(p['secao'])
            soma += p['tamanho']
    corpos = _baixar_secoes(s, uid, secoes)

    cids = {}
    for p in cids_usados:
        if p['secao'] in corpos:
            dado = conteudo.decodificar_parte(corpos[p['secao']], p['encoding'])
            cids[p['id']] = f'data:{p["mime"]};base64,{base64.b64encode(dado).decode()}'

    texto_puro = ''
    if parte_txt:
        texto_puro = conteudo.texto_da_parte(
            conteudo.decodificar_parte(corpos.get(parte_txt['secao']), parte_txt['encoding']),
            parte_txt['charset'])
    remota = False
    referenciados = set()
    if parte_html:
        fonte = conteudo.texto_da_parte(
            conteudo.decodificar_parte(corpos.get(parte_html['secao']), parte_html['encoding']),
            parte_html['charset'])
        referenciados = {c.strip('<>') for c in re.findall(r'cid:([^"\'\s>)]+)', fonte, re.I)}
        miolo, remota = conteudo.limpar_html(fonte, cids=cids, imagens=imagens)
        if not texto_puro:
            texto_puro = conteudo.html_para_texto(miolo)
    else:
        miolo = conteudo.texto_para_html(texto_puro)

    anexos = []
    for p in partes:
        if p in (parte_html, parte_txt):
            continue
        # Imagem que aparece dentro do corpo (cid:) não é anexo para quem lê.
        if p['id'] and p['id'] in referenciados and p['disposicao'] != 'attachment':
            continue
        if p['tipo'] == 'multipart':
            continue
        if p['tipo'] == 'text' and not p['nome'] and p['disposicao'] != 'attachment':
            continue
        anexos.append({'secao': p['secao'], 'nome': _nome_anexo(p), 'mime': p['mime'],
                       'tamanho': p['tamanho']})

    flags = {str(f).lower() for f in (r.get('FLAGS') or [])}
    if '\\seen' not in flags:
        try:
            s.uid('STORE', uid, '+FLAGS.SILENT', '(\\Seen)')
        except ErroEmail:
            pass
    data = _data_da_mensagem(cab, r.get('INTERNALDATE'))
    return {
        'uid': int(uid),
        'pasta': pasta,
        'assunto': conteudo.cabecalho(cab.get('Subject')) or '(sem assunto)',
        'de': (conteudo.enderecos(cab.get('From')) or [{'nome': '', 'email': ''}])[0],
        'para': conteudo.enderecos(cab.get('To')),
        'cc': conteudo.enderecos(cab.get('Cc')),
        'responder_para': conteudo.enderecos(cab.get('Reply-To')),
        'data': data.isoformat() if data else None,
        'message_id': (cab.get('Message-ID') or '').strip(),
        'references': ' '.join((cab.get('References') or '').split()),
        'sinalizada': '\\flagged' in flags,
        'rascunho': '\\draft' in flags,
        'era_nao_lida': '\\seen' not in flags,
        'documento': conteudo.documento_do_iframe(miolo, imagens=imagens),
        'citacao': miolo,
        'texto': texto_puro,
        'imagens_bloqueadas': bool(remota and not imagens),
        'anexos': anexos,
    }


def anexo(s, pasta, uid, secao):
    s.selecionar(pasta)
    uid = str(int(uid))
    if not re.fullmatch(r'\d+(\.\d+)*', secao or ''):
        raise NaoEncontrada('Anexo não encontrado.')
    r = _estrutura_e_cabecalho(s, uid)
    parte = next((p for p in partes_da_estrutura(r.get('BODYSTRUCTURE')) if p['secao'] == secao), None)
    if parte is None:
        raise NaoEncontrada('Anexo não encontrado.')
    bruto = _baixar_secoes(s, uid, [secao]).get(secao, b'')
    return _nome_anexo(parte), parte['mime'], conteudo.decodificar_parte(bruto, parte['encoding'])


def original(s, pasta, uid):
    s.selecionar(pasta)
    uid = str(int(uid))
    for r in respostas_fetch(s.uid('FETCH', uid, '(UID BODY.PEEK[])')):
        corpo = chave_body(r)
        if isinstance(corpo, bytes):
            return corpo
    raise NaoEncontrada('Essa mensagem não está mais nesta pasta.')


# ── Conversa (linha do tempo) ─────────────────────────────────────────────

_PREFIXO_ASSUNTO = re.compile(r'^\s*((re|res|enc|fwd?|fw|tr|aw|wg|r)\s*(\[\d+\])?\s*:\s*)+', re.I)
_ID = re.compile(r'<[^<>\s]+>')
CONVERSA_MAX = 40
CONVERSA_CANDIDATOS = 120


def assunto_base(assunto):
    """'RES: Re: Enc: Proposta' → 'proposta' (o assunto que a conversa inteira divide)."""
    texto = _PREFIXO_ASSUNTO.sub('', conteudo.cabecalho(assunto) if assunto else '')
    return re.sub(r'\s+', ' ', texto).strip().lower()


def _ids(*valores):
    saida = []
    for v in valores:
        saida += _ID.findall(v or '')
    return saida


def _cabecalhos_conversa(s, uids):
    """Cabeçalhos que costuram a conversa, de cada UID da pasta aberta."""
    if not uids:
        return {}
    parser = BytesHeaderParser()
    dados = s.uid('FETCH', ','.join(map(str, uids)),
                  '(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID IN-REPLY-TO REFERENCES SUBJECT FROM TO CC)])')
    saida = {}
    for r in respostas_fetch(dados):
        if not r.get('UID'):
            continue
        cab = parser.parsebytes(chave_body(r) or b'')
        pessoas = {e['email'].lower() for campo in ('From', 'To', 'Cc')
                   for e in conteudo.enderecos(cab.get(campo)) if e['email']}
        saida[int(r['UID'])] = {
            'id': (_ids(cab.get('Message-ID')) or [''])[0],
            'refs': set(_ids(cab.get('In-Reply-To'), cab.get('References'))),
            'base': assunto_base(cab.get('Subject')),
            'pessoas': pessoas,
        }
    return saida


def conversa(s, pasta, uid, eu=''):
    """A conversa da mensagem, da mais nova para a mais antiga, juntando Entrada, Enviados,
    Arquivo e a pasta onde ela está — o que a pessoa recebeu e o que respondeu.

    Ordem (08/12/2026): "A Linha do tempo da conversa deve ser ordenada pela mais recente e ir
    indo para a mais antiga" — a última resposta vem no topo, como na lista da caixa (a tela
    do e-mail e o app mostram na ordem que vem daqui).

    Como os clientes de e-mail fazem: o fio são os cabeçalhos Message-ID, In-Reply-To e
    References; o assunto (sem "Re:", "RES:", "Enc:") acha os candidatos numa busca só por
    pasta — o índice de cabeçalhos do servidor responde rápido — e mensagem de mesmo assunto
    sem esse fio só entra se tiver gente da conversa (assunto genérico como "Relatório" não
    puxa e-mails de outras pessoas).
    """
    s.selecionar(pasta)
    uid = int(uid)
    atual = _cabecalhos_conversa(s, [uid]).get(uid)
    if atual is None:
        raise NaoEncontrada('Essa mensagem não está mais nesta pasta.')
    eu = (eu or '').lower()
    base = atual['base']
    if len(base) < 3:
        return []

    pastas_alvo = []
    for p in ['INBOX', pasta_do_papel(s, 'enviados', criar=False), pasta, pasta_do_papel(s, 'arquivo', criar=False)]:
        if p and p not in pastas_alvo:
            pastas_alvo.append(p)

    candidatos = []                    # (pasta, uid, cabeçalhos)
    for p in pastas_alvo:
        try:
            s.selecionar(p)
        except NaoEncontrada:
            continue
        s.con.literal = base.encode('utf-8')
        achados = s.uid('SEARCH', 'CHARSET', 'UTF-8', 'SUBJECT')
        uids = sorted({int(u) for u in (achados[0] or b'').split() if u.isdigit()}, reverse=True)
        uids = uids[:CONVERSA_CANDIDATOS]
        if p == pasta and uid not in uids:
            uids.append(uid)
        for u, cab in _cabecalhos_conversa(s, uids).items():
            if cab['base'] == base:
                candidatos.append((p, u, cab))

    # O fio: começa nos ids da mensagem aberta e cresce com quem aponta para eles (ou é apontado).
    fio = {atual['id']} | atual['refs'] if atual['id'] else set(atual['refs'])
    for _volta in range(3):
        antes = len(fio)
        for _p, _u, cab in candidatos:
            if (cab['id'] and cab['id'] in fio) or (cab['refs'] & fio):
                fio |= cab['refs'] | ({cab['id']} if cab['id'] else set())
        if len(fio) == antes:
            break
    gente = atual['pessoas'] - {eu}

    escolhidos, vistos = [], set()
    for p, u, cab in candidatos:
        no_fio = (cab['id'] and cab['id'] in fio) or bool(cab['refs'] & fio)
        mesma_gente = bool((cab['pessoas'] - {eu}) & gente)
        eh_ela = p == pasta and u == uid
        if not (eh_ela or no_fio or mesma_gente):
            continue
        chave = cab['id'] or (p, u)
        if chave in vistos and not eh_ela:
            continue                   # a mesma mensagem em duas pastas (mandou para si mesmo)
        vistos.add(chave)
        escolhidos.append((p, u))

    if len(escolhidos) <= 1:
        return []
    saida = []
    por_pasta = {}
    for p, u in escolhidos:
        por_pasta.setdefault(p, []).append(u)
    papeis = {pp['id']: pp['papel'] for pp in _listar_pastas(s)}
    for p, lista in por_pasta.items():
        s.selecionar(p)
        for r in _resumos(s, [str(u) for u in sorted(lista, reverse=True)]):
            r['pasta'] = p
            r['papel'] = papeis.get(p, '')
            r['enviada'] = (r['de'].get('email') or '').lower() == eu or papeis.get(p) == 'enviados'
            r['atual'] = p == pasta and r['uid'] == uid
            saida.append(r)
    def quando(r):
        try:
            return datetime.fromisoformat(r['data']).timestamp() if r['data'] else 0
        except ValueError:
            return 0
    saida.sort(key=lambda r: (quando(r), r['uid']), reverse=True)
    if len(saida) > CONVERSA_MAX:
        # Fica a mensagem aberta e as mais perto dela no tempo.
        i = next((k for k, r in enumerate(saida) if r['atual']), 0)
        ini = max(0, min(i - CONVERSA_MAX // 2, len(saida) - CONVERSA_MAX))
        saida = saida[ini:ini + CONVERSA_MAX]
    return saida


# ── Ações ─────────────────────────────────────────────────────────────────

def _apagar(s, uids):
    s.uid('STORE', uids, '+FLAGS.SILENT', '(\\Deleted)')
    if 'UIDPLUS' in s.caps:
        s.uid('EXPUNGE', uids)
    else:
        s.con.expunge()


def _conjunto(texto):
    """'1:3,7' → [1, 2, 3, 7] (os conjuntos de UID que o servidor devolve no COPYUID)."""
    saida = []
    for parte in (texto or '').split(','):
        a, _, b = parte.partition(':')
        if a.isdigit() and (not b or b.isdigit()):
            ini, fim = int(a), int(b or a)
            saida.extend(range(min(ini, fim), max(ini, fim) + 1))
    return saida


def _copyuid(s):
    """UIDs que as mensagens ganharam no destino, do COPYUID (UIDPLUS) do último MOVE/COPY.

    O Dovecot manda ``[COPYUID <validade> <origem> <destino>]``; a ordem casa par a par.
    Devolve {uid_origem: uid_destino} — vazio quando o servidor não informou.
    """
    respostas = (getattr(s.con, 'untagged_responses', None) or {}).pop('COPYUID', None) or []
    mapa = {}
    for r in respostas:
        partes = (r.decode() if isinstance(r, bytes) else str(r)).split()
        if len(partes) >= 3:
            mapa.update(zip(_conjunto(partes[1]), _conjunto(partes[2])))
    return mapa


def _message_ids(s, uids):
    """{uid: Message-ID} das mensagens da pasta aberta."""
    saida = {}
    parser = BytesHeaderParser()
    for r in respostas_fetch(s.uid('FETCH', uids, '(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])')):
        mid = (parser.parsebytes(chave_body(r) or b'').get('Message-ID') or '').strip()
        if r.get('UID') and mid:
            saida[int(r['UID'])] = mid
    return saida


def _mover(s, uids, destino):
    """Move e devolve os UIDs que as mensagens ganharam no destino (para desfazer), se der para saber."""
    _copyuid(s)                                     # descarta resposta velha
    try:
        ids = _message_ids(s, uids)                 # plano B, se o servidor não mandar o COPYUID
        antes = int(_status(s, destino, '(UIDNEXT)').get('UIDNEXT') or 0)
    except (ErroEmail, ValueError):
        ids, antes = {}, 0
    if 'MOVE' in s.caps:
        s.uid('MOVE', uids, _q(destino))
    else:
        s.uid('COPY', uids, _q(destino))
        _apagar(s, uids)
    novos = _copyuid(s)
    if novos:
        return [novos[u] for u in sorted(novos)]
    if not ids or not antes or len(ids) > 100:
        return []
    # Sem UIDPLUS: acha no destino pelo Message-ID (a pasta aberta passa a ser o destino).
    s.selecionar(destino, forcar=True)
    achados = set()
    for mid in ids.values():
        s.con.literal = mid.encode('utf-8')
        dados = s.uid('SEARCH', 'CHARSET', 'UTF-8', 'HEADER', 'Message-ID')
        achados.update(int(u) for u in (dados[0] or b'').split() if u.isdigit() and int(u) >= antes)
    return sorted(achados)


def acao(s, pasta, uids, qual, destino='', volta=None):
    """Lida/não lida, Importante, mover, lixeira, spam, restaurar, apagar.

    ``volta`` (dict, opcional) recebe o caminho de volta das mensagens que mudaram de
    pasta — ``{'pasta': onde estão agora, 'uids': [...], 'destino': de onde vieram}`` —
    é o que o Ctrl+Z da tela usa para desfazer.
    """
    s.selecionar(pasta)
    uids = _uids(uids)

    def mover(alvo):
        novos = _mover(s, uids, alvo)
        if volta is not None and novos:
            volta.update({'pasta': alvo, 'uids': novos, 'destino': pasta})
        return 'movida'

    marcas = {'lida': ('+', '\\Seen'), 'nao_lida': ('-', '\\Seen'),
              'sinalizar': ('+', '\\Flagged'), 'tirar_sinal': ('-', '\\Flagged')}
    if qual in marcas:
        sinal, flag = marcas[qual]
        s.uid('STORE', uids, f'{sinal}FLAGS.SILENT', f'({flag})')
        return 'ok'
    if qual == 'mover':
        if not destino or destino == pasta:
            raise ErroEmail('Escolha outra pasta.')
        if destino not in {p['id'] for p in _listar_pastas(s)}:
            raise NaoEncontrada('Pasta de destino não encontrada.')
        return mover(destino)
    if qual in ('lixeira', 'spam', 'arquivo'):
        papel = qual
        alvo = pasta_do_papel(s, papel)
        if alvo == pasta and qual == 'lixeira':
            _apagar(s, uids)
            return 'apagada'
        if alvo == pasta:
            return 'ok'
        return mover(alvo)
    if qual in ('nao_spam', 'restaurar'):
        # Da lixeira (ou do spam) de volta para a caixa de entrada.
        if pasta == 'INBOX':
            return 'ok'
        return mover('INBOX')
    if qual == 'apagar':
        _apagar(s, uids)
        return 'apagada'
    raise ErroEmail('Ação desconhecida.')


# ── Regras de pasta ("e-mails de X vão sempre para a pasta Y") ────────────
# Pedido de 05/12/2026: "configurar se sempre os emails daquele endereço especifico vai ir para
# a pasta". As regras ficam no banco do portal (models.RegraPasta) e valem na caixa de entrada:
# quando ela é listada, o que chegou e bate com uma regra é movido pelo IMAP (MOVE; sem MOVE,
# COPY + \Deleted + EXPUNGE). A busca no servidor (FROM/SUBJECT, no índice de cabeçalhos) só
# acha candidatos; o remetente é conferido aqui — "ana@x.com" não pode levar "joana@x.com", e o
# domínio "x.com" não leva "x.com.br".

REGRAS_LOTE = 500              # mensagens por MOVE/FETCH
REGRAS_MAX_POR_VEZ = 5000      # teto de uma aplicação (a próxima continua de onde parou)
_RE_ENDERECO = re.compile(r'[a-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[a-z0-9-]+(\.[a-z0-9-]+)+')
_RE_DOMINIO = re.compile(r'[a-z0-9-]+(\.[a-z0-9-]+)+')


def normalizar_remetente(texto):
    """'Fulano <JOAO@Fornecedor.com>' → 'joao@fornecedor.com'; '@fornecedor.com' → 'fornecedor.com'.

    ErroEmail se não for um e-mail nem um domínio (só ASCII: vai entre aspas no SEARCH do IMAP).
    """
    from email.utils import parseaddr
    valor = (texto or '').strip()
    if '<' in valor:
        valor = parseaddr(valor)[1] or valor
    valor = valor.strip().strip('<>').strip().lower()
    if valor.startswith('@'):
        valor = valor[1:]
    if valor.startswith('*.'):
        valor = valor[2:]
    if len(valor) > 254 or not valor.isascii():
        raise ErroEmail('Remetente inválido: use um e-mail (nome@empresa.com) ou um domínio (empresa.com).')
    if _RE_ENDERECO.fullmatch(valor) or ('@' not in valor and _RE_DOMINIO.fullmatch(valor)):
        return valor
    raise ErroEmail('Remetente inválido: use um e-mail (nome@empresa.com) ou um domínio (empresa.com).')


def _sem_acento(texto):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFD', texto or '') if not unicodedata.combining(c)).casefold()


def regra_casa(regra, de_email, assunto=''):
    """A mensagem (e-mail do remetente, assunto) bate com a regra?"""
    de = (de_email or '').strip().lower()
    alvo = (regra.get('remetente') or '').lower()
    if not de or not alvo:
        return False
    if '@' in alvo:
        casou = de == alvo
    else:
        dominio = de.rpartition('@')[2]
        casou = dominio == alvo or dominio.endswith('.' + alvo)
    if casou and regra.get('assunto'):
        casou = _sem_acento(regra['assunto']) in _sem_acento(assunto)
    return casou


def _mover_regra(s, uids, destino):
    """MOVE (RFC 6851); servidor sem MOVE, ou que recusou: COPY + \\Deleted + EXPUNGE."""
    if 'MOVE' in s.caps:
        try:
            s.uid('MOVE', uids, _q(destino))
            return
        except ErroEmail as exc:
            logger.warning('E-mail: MOVE recusado (%s); indo por COPY', exc)
    s.uid('COPY', uids, _q(destino))
    _apagar(s, uids)


def aplicar_regras(s, regras, so_novas=False, ignorar=()):
    """Move da caixa de entrada o que bate com as regras. Devolve ``{id da regra: quantas}``.

    ``regras``: dicts com id, remetente, assunto, pasta e criada_em (models.RegraPasta.como_dict).
    ``so_novas`` (a aplicação automática, ao listar): só o que chegou desde o dia em que a regra
    foi criada, e só quando a caixa mudou desde a última vez nesta conexão — sem novidade, nem
    vai ao servidor. O que já estava antes é com o botão "Aplicar agora" (``so_novas=False``).
    ``ignorar``: UIDs que a própria pessoa pôs de volta na entrada (restaurou, desfez) — ficam.
    A primeira regra que casa vence; pasta de destino que não existe mais é pulada.
    """
    regras = [r for r in regras or [] if r.get('remetente') and r.get('pasta') and r['pasta'].upper() != 'INBOX']
    if not regras:
        return {}
    s.selecionar('INBOX', sincronizar=True)
    assinatura = tuple((r['id'], r['remetente'], r.get('assunto') or '', r['pasta']) for r in regras)
    if so_novas:
        estado = (assinatura, marca(s, 'INBOX'))
        if getattr(s, 'regras_vistas', None) == estado:
            return {}
    existentes = {p['id'] for p in _listar_pastas(s)}
    ignorar = {int(u) for u in ignorar or ()}
    ja, movidas, total = set(), {}, 0
    parser = BytesHeaderParser()
    for r in regras:
        if r['pasta'] not in existentes or total >= REGRAS_MAX_POR_VEZ:
            continue
        criterios = ['FROM', _q(r['remetente'])]
        if so_novas and r.get('criada_em'):
            try:
                desde = timezone.localtime(datetime.fromisoformat(r['criada_em'])).date()
                criterios += ['SINCE', _data_imap(desde)]
            except (TypeError, ValueError):
                pass
        if r.get('assunto'):
            s.con.literal = r['assunto'].encode('utf-8')     # o literal vai no fim do comando
            criterios.append('SUBJECT')
        dados = s.uid('SEARCH', 'CHARSET', 'UTF-8', *criterios)
        candidatos = sorted({int(u) for u in (dados[0] or b'').split() if u.isdigit()} - ja - ignorar)
        candidatos = candidatos[:REGRAS_MAX_POR_VEZ - total]
        certos = []
        for i in range(0, len(candidatos), REGRAS_LOTE):
            lote = ','.join(map(str, candidatos[i:i + REGRAS_LOTE]))
            for resp in respostas_fetch(s.uid('FETCH', lote, '(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])')):
                if not resp.get('UID'):
                    continue
                cab = parser.parsebytes(chave_body(resp) or b'')
                de = (conteudo.enderecos(cab.get('From')) or [{'email': ''}])[0]['email']
                if regra_casa(r, de, conteudo.cabecalho(cab.get('Subject')) or ''):
                    certos.append(int(resp['UID']))
        certos.sort()
        for i in range(0, len(certos), REGRAS_LOTE):
            _mover_regra(s, ','.join(map(str, certos[i:i + REGRAS_LOTE])), r['pasta'])
        if certos:
            ja.update(certos)
            movidas[r['id']] = len(certos)
            total += len(certos)
    s.regras_vistas = (assinatura, marca(s, 'INBOX'))
    return movidas


# ── Visão geral e novidades ───────────────────────────────────────────────

def _quota(s):
    if 'QUOTA' not in s.caps:
        return None
    try:
        typ, dados = s.con.getquotaroot('INBOX')
    except imaplib.IMAP4.error:
        return None
    if typ != 'OK':
        return None
    for linha in (dados[1] if len(dados) > 1 else []) or []:
        m = re.search(rb'STORAGE (\d+) (\d+)', linha if isinstance(linha, bytes) else b'')
        if m:
            usado, limite = int(m.group(1)) * 1024, int(m.group(2)) * 1024
            return {'usado': usado, 'limite': limite,
                    'pct': round(usado * 100 / limite, 1) if limite else 0}
    return None


def resumo(s):
    s.selecionar('INBOX', forcar=True)
    hoje = timezone.localdate()
    nao_lidas = _buscar(s, ['UNSEEN'])
    recebidas_hoje = _buscar(s, ['SINCE', _data_imap(hoje)])
    sinalizadas = _buscar(s, ['FLAGGED'])
    total = _status(s, 'INBOX').get('MESSAGES', 0)

    inicio = hoje - timedelta(days=13)
    ultimos = _buscar(s, ['SINCE', _data_imap(inicio)])[:3000]
    por_dia = Counter()
    if ultimos:
        for r in respostas_fetch(s.uid('FETCH', ','.join(map(str, ultimos)), '(UID INTERNALDATE)')):
            d = _internaldate(r.get('INTERNALDATE'))
            if d:
                por_dia[timezone.localtime(d).date()] += 1
    serie = [{'dia': (inicio + timedelta(days=i)).isoformat(),
              'total': por_dia.get(inicio + timedelta(days=i), 0)} for i in range(14)]

    remetentes = Counter()
    nomes = {}
    mes = _buscar(s, ['SINCE', _data_imap(hoje - timedelta(days=30))])[:400]
    if mes:
        parser = BytesHeaderParser()
        dados = s.uid('FETCH', ','.join(map(str, mes)), '(UID BODY.PEEK[HEADER.FIELDS (FROM)])')
        for r in respostas_fetch(dados):
            for e in conteudo.enderecos(parser.parsebytes(chave_body(r) or b'').get('From')):
                chave = e['email'].lower()
                if chave:
                    remetentes[chave] += 1
                    nomes.setdefault(chave, e['nome'])
    return {
        'total': total,
        'nao_lidas': len(nao_lidas),
        'hoje': len(recebidas_hoje),
        'sinalizadas': len(sinalizadas),
        'serie': serie,
        'remetentes': [{'email': e, 'nome': nomes.get(e) or '', 'total': n}
                       for e, n in remetentes.most_common(6)],
        'recentes': _resumos(s, [str(u) for u in nao_lidas[:6]]),
        # As marcadas como Importante (\\Flagged — a mesma marca do Outlook e do celular).
        'importantes': _resumos(s, [str(u) for u in sinalizadas[:8]]),
        'quota': _quota(s),
    }


def novidades(s):
    if s.pasta == 'INBOX':
        s.con.noop()                       # entrada aberta: sincroniza antes de contar
    st = _status(s, 'INBOX', '(MESSAGES UNSEEN UIDNEXT)')
    return {'uidnext': st.get('UIDNEXT', 0), 'nao_lidas': st.get('UNSEEN', 0),
            'total': st.get('MESSAGES', 0)}


# ── Escrever ──────────────────────────────────────────────────────────────

def _lista_enderecos(texto):
    from email.utils import getaddresses
    saida = []
    for nome, email in getaddresses([texto or '']):
        email = (email or '').strip()
        if not email:
            continue
        if not re.fullmatch(r'[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+', email):
            raise ErroEmail(f'Endereço inválido: {email}')
        saida.append((nome.strip(), email))
    return saida


def montar(conta, para='', cc='', cco='', assunto='', html_corpo='', anexos=(),
           responde_a='', referencias='', rascunho=False):
    """A mensagem pronta (sem Cco no cabeçalho de quem recebe)."""
    destinos = {'para': _lista_enderecos(para), 'cc': _lista_enderecos(cc),
                'cco': _lista_enderecos(cco)}
    if not rascunho and not (destinos['para'] or destinos['cc'] or destinos['cco']):
        raise ErroEmail('Informe pelo menos um destinatário.')
    total = sum(len(a[2]) for a in anexos)
    if total > LIMITE_ENVIO:
        raise ErroEmail(f'Os anexos passam de {LIMITE_ENVIO // (1024 * 1024)} MB.')

    msg = EmailMessage()
    msg['From'] = formataddr((conta.remetente, conta.email)) if conta.remetente else conta.email
    if destinos['para']:
        msg['To'] = ', '.join(formataddr(x) for x in destinos['para'])
    if destinos['cc']:
        msg['Cc'] = ', '.join(formataddr(x) for x in destinos['cc'])
    msg['Subject'] = (assunto or '').strip()
    msg['Date'] = format_datetime(timezone.localtime())
    dominio = conta.email.split('@')[-1]
    msg['Message-ID'] = make_msgid(domain=dominio)
    if responde_a:
        msg['In-Reply-To'] = responde_a.strip()
        msg['References'] = ' '.join(filter(None, [referencias.strip(), responde_a.strip()]))
    msg['X-Mailer'] = 'Portal Rede Confiança'

    html_corpo = conteudo.limpar_html(html_corpo or '', imagens=True)[0]
    html_corpo, embutidas = _embutir_imagens(html_corpo, dominio)
    msg.set_content(conteudo.html_para_texto(html_corpo) or ' ')
    msg.add_alternative(
        '<!doctype html><html><body style="font-family:Arial,Helvetica,sans-serif;font-size:14px;'
        f'color:#1f2937">{html_corpo}</body></html>', subtype='html')
    if embutidas:
        parte_html = msg.get_payload()[1]
        for cid, mime, dado in embutidas:
            principal, _, sub = mime.partition('/')
            parte_html.add_related(dado, maintype=principal, subtype=sub, cid=f'<{cid}>',
                                   disposition='inline', filename=f'{cid.split("@")[0]}.{sub}')
    for nome, mime, dado in anexos:
        if mime == 'message/rfc822':
            # Mensagem encaminhada como anexo: vai como mensagem (8bit), que é como os clientes de
            # e-mail abrem — message/rfc822 em base64 não vale pela norma e o Gmail mostra como arquivo.
            try:
                msg.add_attachment(email_lib.message_from_bytes(dado, policy=policy.default), filename=nome)
                continue
            except (TypeError, ValueError, LookupError):
                mime = 'application/octet-stream'
        principal, _, sub = (mime or 'application/octet-stream').partition('/')
        msg.add_attachment(dado, maintype=principal or 'application',
                           subtype=sub or 'octet-stream', filename=nome)
    return msg, destinos


def _arquivo_estatico(caminho):
    from django.contrib.staticfiles import finders
    achado = finders.find(caminho)
    if not achado:
        raiz = getattr(settings, 'STATIC_ROOT', None)
        achado = str(raiz / caminho) if raiz else None
    try:
        with open(achado, 'rb') as f:
            return f.read()
    except (OSError, TypeError):
        return None


_IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=)(["\'])([^"\']+)\2', re.I)
_DATA_URI = re.compile(r'^data:(image/(?:png|jpe?g|gif|webp));base64,([A-Za-z0-9+/=\s]+)$', re.I)


def _embutir_imagens(html_corpo, dominio):
    """Imagens do corpo viram partes da própria mensagem (cid:), como o Roundcube faz.

    - a logo da assinatura padrão (endereço do estático do portal, com ou sem host);
    - imagem colada como ``data:`` — Gmail e Outlook não mostram ``data:`` em e-mail.
    Devolve ``(html, [(cid, mime, bytes)])``; a mesma imagem repetida vira uma parte só.
    """
    partes, por_chave = [], {}

    def trocar(m):
        src = m.group(3).strip()
        chave = dado = mime = None
        nome_logo = IMAGEM_ASSINATURA.rsplit('/', 1)[-1].rsplit('.', 1)[0]
        if re.search(r'/static/' + re.escape(IMAGEM_ASSINATURA.rsplit('.', 1)[0]) + r'(\.[0-9a-f]{6,})?\.png(\?.*)?$', src):
            chave = 'logo'
            if chave not in por_chave:
                dado, mime = _arquivo_estatico(IMAGEM_ASSINATURA), 'image/png'
        else:
            d = _DATA_URI.match(src)
            if not d:
                return m.group(0)
            chave = hashlib.sha1(src.encode()).hexdigest()
            if chave not in por_chave:
                try:
                    dado = base64.b64decode(re.sub(r'\s', '', d.group(2)), validate=False)
                except ValueError:
                    return m.group(0)
                mime = d.group(1).lower().replace('jpg', 'jpeg')
        if chave not in por_chave:
            if not dado or len(dado) > LIMITE_IMAGEM_EMBUTIDA:
                return m.group(0)
            cid = f'{nome_logo if chave == "logo" else "img" + chave[:10]}.{len(partes) + 1}@{dominio}'
            por_chave[chave] = cid
            partes.append((cid, mime, dado))
        return f'{m.group(1)}{m.group(2)}cid:{por_chave[chave]}{m.group(2)}'

    return _IMG_SRC.sub(trocar, html_corpo or ''), partes


def _appenduid(dados):
    for linha in dados or []:
        m = re.search(rb'APPENDUID \d+ (\d+)', linha if isinstance(linha, bytes) else b'')
        if m:
            return int(m.group(1))
    return None


def _guardar(s, papel, msg, flags):
    pasta = pasta_do_papel(s, papel)
    typ, dados = s.con.append(_q(pasta), flags, imaplib.Time2Internaldate(time.time()), msg.as_bytes())
    if typ != 'OK':
        raise ErroEmail('O servidor não guardou a cópia.')
    if s.pasta == pasta:
        s.pasta = None                     # a pasta aberta mudou: reabrir na próxima
    return pasta, _appenduid(dados)


def _smtp_entrar(con, email, senha):
    try:
        con.ehlo()
        try:
            con.login(email, senha)
        except UnicodeEncodeError:
            token = base64.b64encode(f'\0{email}\0{senha}'.encode('utf-8')).decode()
            codigo, resposta = con.docmd('AUTH', 'PLAIN ' + token)
            if codigo != 235:
                raise smtplib.SMTPAuthenticationError(codigo, resposta)
    except smtplib.SMTPAuthenticationError as exc:
        if exc.smtp_code == 535:
            lembrar_recusa(email, senha)
            raise SenhaRecusada('O servidor de envio recusou o e-mail ou a senha.') from exc
        raise ServidorFora(f'O servidor de envio não deixou entrar agora ({exc.smtp_code}).') from exc


def enviar(conta, msg, destinos):
    """Manda pelo SMTP. A cópia em Enviados é feita depois, pelo IMAP."""
    todos = [e for _n, e in destinos['para'] + destinos['cc'] + destinos['cco']]
    conferir_recusa(conta.email, conta.senha())
    con = _conectar_smtp(conta.email)
    try:
        _smtp_entrar(con, conta.email, conta.senha())
        maximo = (getattr(con, 'esmtp_features', None) or {}).get('size', '')
        maximo = int(maximo) if maximo.isdigit() else 0
        tamanho = len(msg.as_bytes())
        if maximo and tamanho > maximo:
            raise ErroEmail(f'A mensagem ficou com {tamanho / 1048576:.1f} MB e o servidor aceita até '
                            f'{maximo / 1048576:.1f} MB (os anexos crescem cerca de 37% no envio). '
                            'Tire um anexo ou mande um link do Drive.')
        recusados = con.send_message(msg, from_addr=conta.email, to_addrs=todos)
    except smtplib.SMTPRecipientsRefused as exc:
        raise ErroEmail('O servidor recusou: ' + ', '.join(exc.recipients)) from exc
    except smtplib.SMTPSenderRefused as exc:
        raise ErroEmail(f'O servidor recusou o remetente ({exc.smtp_code}).') from exc
    except smtplib.SMTPDataError as exc:
        raise ErroEmail(f'O servidor recusou a mensagem: {exc.smtp_error.decode(errors="replace")[:200]}') from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise ServidorFora(f'Falha no envio ({exc.__class__.__name__}).') from exc
    finally:
        try:
            con.quit()
        except (smtplib.SMTPException, OSError):
            pass
    return recusados or {}


def depois_do_envio(s, msg, destinos, rascunho_uid=None, respondida=None, encaminhadas=()):
    """Cópia em Enviados (com o Cco), rascunho apagado e original marcado como respondido
    (\\Answered) ou encaminhado ($Forwarded — a marca que o Thunderbird e o Roundcube usam)."""
    copia = msg
    aviso = ''
    if destinos['cco']:
        copia = email_lib.message_from_bytes(msg.as_bytes(), policy=policy.default)
        copia['Bcc'] = ', '.join(formataddr(x) for x in destinos['cco'])
    try:
        _guardar(s, 'enviados', copia, '(\\Seen)')
    except (ErroEmail, imaplib.IMAP4.error) as exc:
        logger.warning('E-mail enviado, mas a cópia em Enviados falhou: %s', exc)
        aviso = 'Enviado, mas a cópia não foi guardada em Enviados.'
    if rascunho_uid:
        try:
            s.selecionar(pasta_do_papel(s, 'rascunhos'), forcar=True)
            _apagar(s, str(int(rascunho_uid)))
        except (ErroEmail, ValueError, imaplib.IMAP4.error):
            pass
    if respondida:
        pasta, uid = respondida
        try:
            s.selecionar(pasta, forcar=True)
            s.uid('STORE', str(int(uid)), '+FLAGS.SILENT', '(\\Answered)')
        except (ErroEmail, ValueError, imaplib.IMAP4.error):
            pass
    for pasta, uid in encaminhadas or ():
        try:
            s.selecionar(pasta, forcar=True)
            s.uid('STORE', str(int(uid)), '+FLAGS.SILENT', '($Forwarded)')
        except (ErroEmail, ValueError, imaplib.IMAP4.error):
            pass
    return aviso


def nome_eml(dado, uid):
    """Nome do .eml de uma mensagem encaminhada como anexo: o assunto dela."""
    assunto = conteudo.cabecalho(BytesHeaderParser().parsebytes(dado or b'').get('Subject')) or ''
    assunto = re.sub(r'\s+', ' ', re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', assunto)).strip()[:80]
    return (assunto or f'mensagem-{uid}') + '.eml'


def salvar_rascunho(s, msg, rascunho_uid=None):
    pasta, novo = _guardar(s, 'rascunhos', msg, '(\\Draft \\Seen)')
    if rascunho_uid:
        try:
            s.selecionar(pasta, forcar=True)
            _apagar(s, str(int(rascunho_uid)))
        except (ErroEmail, ValueError, imaplib.IMAP4.error):
            pass
    return novo


def anexos_de(s, pasta, uid):
    """Os anexos de uma mensagem, para encaminhar junto."""
    s.selecionar(pasta)
    uid = str(int(uid))
    r = _estrutura_e_cabecalho(s, uid)
    partes = [p for p in partes_da_estrutura(r.get('BODYSTRUCTURE'))
              if p['disposicao'] == 'attachment' or (p['nome'] and p['tipo'] != 'text')]
    corpos = _baixar_secoes(s, uid, [p['secao'] for p in partes])
    return [(_nome_anexo(p), p['mime'], conteudo.decodificar_parte(corpos.get(p['secao']), p['encoding']))
            for p in partes if p['secao'] in corpos]
