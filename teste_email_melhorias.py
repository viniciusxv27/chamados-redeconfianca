"""/email/ — pedido de 30/11/2026: aviso de e-mail novo, anexos em cima, tela inteira, menu
recolhido, linha do tempo da conversa, esconder as pastas, Ctrl+Z, excluir vários, restaurar
da lixeira e a assinatura padrão com a logo.

Reaproveita o servidor de e-mail dublê do teste_webmail.py (o topo dele, até "Os testes":
settings com caches em memória, django.setup e o IMAP/SMTP falsos). Nada sai para a rede:
nenhum e-mail é enviado e o push é trocado por uma lista. Transação desfeita no fim.
"""
import json
import os
import re
import sys
import time
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
_fonte = open(os.path.join(AQUI, 'teste_webmail.py'), encoding='utf-8').read()
exec(compile(_fonte[:_fonte.index('# ── Os testes')], 'teste_webmail.py (topo)', 'exec'))   # noqa: S102

from django.core.cache import cache  # noqa: E402
from django.utils import timezone  # noqa: E402

from webmail import avisos, cliente as wc  # noqa: E402
from webmail import views as wv  # noqa: E402

assert 'locmem' in settings.CACHES['default']['BACKEND'].lower()


class IMAPComUidplus(IMAPFalso):  # noqa: F821
    """O dublê com o que o Dovecot responde a mais: COPYUID no MOVE/COPY e HEADER com literal."""
    copyuid = True

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.untagged_responses = {}

    def uid(self, comando, *args):
        comando = comando.upper()
        if comando in ('MOVE', 'COPY'):
            conjunto, destino = args
            nome = self._nome(destino)
            origem = sorted(m.uid for m in self._msgs(conjunto))
            inicio = SERVIDOR.proximo[nome]  # noqa: F821
            r = super().uid(comando, *args)
            if IMAPComUidplus.copyuid and origem:
                novos = range(inicio, inicio + len(origem))
                self.untagged_responses.setdefault('COPYUID', []).append(
                    f'1 {",".join(map(str, origem))} {",".join(map(str, novos))}'.encode())
            return r
        if comando == 'SEARCH' and any(isinstance(a, str) and a.endswith(':*') for a in args):
            # "UID n:*" (o que chegou desde n); sem nenhuma ≥ n, o IMAP devolve a última.
            caixa = SERVIDOR.pastas[self.sel]  # noqa: F821
            novos = []
            for a in args:
                if isinstance(a, str) and a.endswith(':*'):
                    n = int(a[:-2])
                    quais = [m.uid for m in caixa if m.uid >= n] or [m.uid for m in caixa][-1:]
                    a = ','.join(map(str, quais)) or '0'
                novos.append(a)
            args = tuple(novos)
        if comando == 'SEARCH' and 'HEADER' in args and self.literal is not None and args[-1] == 'Message-ID':
            valor, self.literal = self.literal.decode(), None
            caixa = SERVIDOR.pastas[self.sel]  # noqa: F821
            return 'OK', [' '.join(str(m.uid) for m in caixa if (m.msg.get('Message-ID') or '').strip() == valor).encode()]
        if comando == 'STORE' and '$' in args[2]:
            # Palavra-chave ($Forwarded): o dublê de origem só guarda as marcas com barra.
            for m in self._msgs(args[0]):
                for f in re.findall(r'\$\w+', args[2]):
                    (m.flags.add if args[1].startswith('+') else m.flags.discard)(f)
        return super().uid(comando, *args)


def msg(assunto, de, para, quando, mid, responde=None, refs=None, corpo='Olá'):
    m = EmailMessage()
    m['From'] = de
    m['To'] = para
    m['Subject'] = assunto
    m['Date'] = format_datetime(quando)
    m['Message-ID'] = mid
    if responde:
        m['In-Reply-To'] = responde
    if refs:
        m['References'] = refs
    m.set_content(corpo)
    return crlf(m)


def crlf(m):
    # Como chega do servidor (CRLF): o dublê separa cabeçalho e corpo por \r\n\r\n.
    return m.as_bytes(policy=m.policy.clone(linesep='\r\n'))


ANA = 'ana.souza@redeconfianca.com.br'
original_imap, original_smtp = imaplib.IMAP4_SSL, smtplib.SMTP_SSL  # noqa: F821
imaplib.IMAP4_SSL = IMAPComUidplus  # noqa: F821
smtplib.SMTP_SSL = SMTPFalso  # noqa: F821

marcador = transaction.atomic()  # noqa: F821
marcador.__enter__()
try:
    ana = User.objects.create_user(  # noqa: F821
        username='zz.email30.ana', email='zz.ana30@exemplo-teste.local', password='S3nha!teste',
        first_name='ANA MARIA', last_name='DA SOUZA', job_title='Analista Financeira')
    conta = ContaEmail(usuario=ana, email=ANA)  # noqa: F821
    conta.definir_senha('S3nh@-Çerta')
    conta.save()
    c = Client()  # noqa: F821
    c.force_login(ana)
    j = lambda **kw: c.post('/email/api/acao/', data=json.dumps(kw), content_type='application/json')  # noqa: E731

    print('== TELA ==')
    r = c.get('/email/')
    html = r.content.decode()
    t('a caixa abre', r.status_code == 200 and 'id="wmApp"' in html)  # noqa: F821
    t('botão de tela cheia e de esconder as pastas', 'data-wm="tela-cheia"' in html and 'data-wm="alternar-pastas"' in html)  # noqa: F821
    t('restaurar no lote (aparece na lixeira)', 'data-lote="restaurar"' in html)  # noqa: F821
    t('a área do portal fica sem margem', 'padding: 0 !important' in html)  # noqa: F821
    cfg = json.loads(re.search(r'<script id="wm-config" type="application/json">(.*?)</script>', html, re.S).group(1))
    t('configuração da tela traz conversa, assinatura e o aviso ligado', cfg['urls']['conversa'] == '/email/api/conversa/'  # noqa: F821
      and cfg['urls']['assinatura'] == '/email/assinatura/' and cfg['avisarNovos'] is True and cfg['cargo'] == 'Analista Financeira')
    padrao = json.loads(re.search(r'<script id="wm-assinatura-padrao" type="application/json">(.*?)</script>', html, re.S).group(1))
    t('assinatura padrão com a logo, o nome arrumado e o cargo', 'webmail/assinatura-rc.png' in padrao  # noqa: F821
      and 'Ana Maria da Souza' in padrao and 'Analista Financeira' in padrao and ANA in padrao, padrao[:200])
    t('o base.html sabe recolher o menu sem gravar a escolha', 'window.rcRecolherMenu' in open(os.path.join(AQUI, 'static/js/portal/menu-e-layout.js'), encoding='utf-8').read()
      and 'js/portal/menu-e-layout.js' in open(os.path.join(AQUI, 'templates/base.html'), encoding='utf-8').read())  # noqa: F821
    js = open(os.path.join(AQUI, 'static/webmail/webmail.js'), encoding='utf-8').read()
    t('a barra de leitura age nas marcadas (excluir vários)', 'executarAcao(qual, alvoDaBarra(msg))' in js  # noqa: F821
      and 'if (E.marcadas.size) return Array.from(E.marcadas);' in js)
    t('Ctrl+Z chama o desfazer', "(ev.key === 'z' || ev.key === 'Z')" in js and 'desfazer();' in js)  # noqa: F821
    pos_anexos, pos_quadro = js.index('wm-anexos wm-anexos-topo'), js.index('<div class="wm-quadro mt-4">')
    t('anexos antes do corpo da mensagem', pos_anexos < pos_quadro)  # noqa: F821

    print('\n== EXCLUIR VÁRIOS, DESFAZER E RESTAURAR ==')
    agora = timezone.now()
    for i in range(4):
        SERVIDOR.guardar('INBOX', msg(f'Aviso {i}', 'maria@redeconfianca.com.br', ANA, agora, f'<aviso-{i}@x>'))  # noqa: F821
    uids = [m.uid for m in SERVIDOR.pastas['INBOX']]  # noqa: F821
    d = j(pasta='INBOX', uids=uids[:3], acao='lixeira').json()
    t('3 selecionadas, excluir: as 3 vão para a lixeira', len(SERVIDOR.pastas['INBOX']) == 1  # noqa: F821
      and sorted(m.assunto for m in SERVIDOR.pastas['Trash']) == ['Aviso 0', 'Aviso 1', 'Aviso 2'], d)  # noqa: F821
    volta = d.get('desfazer') or {}
    t('a resposta traz o caminho de volta (COPYUID)', volta.get('pasta') == 'Trash' and volta.get('destino') == 'INBOX'  # noqa: F821
      and sorted(volta.get('uids') or []) == sorted(m.uid for m in SERVIDOR.pastas['Trash']), volta)  # noqa: F821
    d2 = j(pasta=volta['pasta'], uids=volta['uids'], acao='mover', destino=volta['destino']).json()
    t('Ctrl+Z: as 3 voltam para a entrada', len(SERVIDOR.pastas['INBOX']) == 4 and SERVIDOR.pastas['Trash'] == [], d2)  # noqa: F821

    IMAPComUidplus.copyuid = False
    uids = [m.uid for m in SERVIDOR.pastas['INBOX']][:2]  # noqa: F821
    d = j(pasta='INBOX', uids=uids, acao='arquivo').json()
    volta = d.get('desfazer') or {}
    t('sem COPYUID: acha no destino pelo Message-ID', volta.get('pasta') == 'Archive'  # noqa: F821
      and sorted(volta.get('uids') or []) == sorted(m.uid for m in SERVIDOR.pastas['Archive']), (volta, [m.uid for m in SERVIDOR.pastas['Archive']]))  # noqa: F821
    j(pasta=volta['pasta'], uids=volta['uids'], acao='mover', destino=volta['destino'])
    t('e desfaz do mesmo jeito', len(SERVIDOR.pastas['INBOX']) == 4 and SERVIDOR.pastas['Archive'] == [])  # noqa: F821
    IMAPComUidplus.copyuid = True

    d = j(pasta='INBOX', uids=[m.uid for m in SERVIDOR.pastas['INBOX']][:2], acao='lixeira').json()  # noqa: F821
    lixo = [m.uid for m in SERVIDOR.pastas['Trash']]  # noqa: F821
    d = j(pasta='Trash', uids=lixo, acao='restaurar').json()
    t('restaurar da lixeira devolve para a caixa de entrada', d['resultado'] == 'movida' and SERVIDOR.pastas['Trash'] == []  # noqa: F821
      and len(SERVIDOR.pastas['INBOX']) == 4)  # noqa: F821
    t('restaurar também se desfaz', (d.get('desfazer') or {}).get('destino') == 'Trash')  # noqa: F821
    d = j(pasta='INBOX', uids=[m.uid for m in SERVIDOR.pastas['INBOX']][:1], acao='restaurar').json()  # noqa: F821
    t('restaurar o que já está na entrada não faz nada', d['resultado'] == 'ok' and len(SERVIDOR.pastas['INBOX']) == 4)  # noqa: F821
    d = j(pasta='INBOX', uids=[m.uid for m in SERVIDOR.pastas['INBOX']][:2], acao='lida').json()  # noqa: F821
    t('marcar como lida não traz caminho de pasta (a tela inverte a marca)', d['desfazer'] is None)  # noqa: F821
    j(pasta='Trash', uids=[], acao='apagar')
    for p in ('INBOX', 'Trash', 'Archive'):
        SERVIDOR.pastas[p] = []  # noqa: F821

    print('\n== CONVERSA ==')
    base = timezone.now() - timedelta(days=5)
    a = SERVIDOR.guardar('INBOX', msg('Orçamento da loja', '"Carlos" <carlos@fornecedor.com>', ANA, base, '<a@forn>'))  # noqa: F821
    SERVIDOR.guardar('Sent', msg('Re: Orçamento da loja', ANA, 'carlos@fornecedor.com', base + timedelta(hours=2),  # noqa: F821
                                 '<b@rc>', responde='<a@forn>', refs='<a@forn>'), flags=['\\Seen'])
    cc = SERVIDOR.guardar('INBOX', msg('RES: Orçamento da loja', '"Carlos" <carlos@fornecedor.com>', ANA, base + timedelta(hours=5),  # noqa: F821
                                       '<c@forn>', responde='<b@rc>', refs='<a@forn> <b@rc>'))
    SERVIDOR.guardar('INBOX', msg('Orçamento da loja', 'outra@empresa.com', ANA, base + timedelta(hours=1), '<d@outra>'))  # noqa: F821
    SERVIDOR.guardar('INBOX', msg('Outro assunto', '"Carlos" <carlos@fornecedor.com>', ANA, base, '<e@forn>'))  # noqa: F821
    SERVIDOR.guardar('Sent', msg('Re: Orçamento da loja', ANA, 'carlos@fornecedor.com', base + timedelta(hours=7),  # noqa: F821
                                 '<f@rc>', responde='<c@forn>', refs='<a@forn> <b@rc> <c@forn>'), flags=['\\Seen'])
    d = c.get(f'/email/api/conversa/?pasta=INBOX&uid={cc}').json()
    linha = [(m['pasta'], m['assunto'], m['enviada'], m['atual']) for m in d['mensagens']]
    # 08/12/2026: "A Linha do tempo da conversa deve ser ordenada pela mais recente e ir indo para a mais antiga".
    t('a conversa junta entrada e enviados, da mais recente para a mais antiga', linha == [  # noqa: F821
        ('Sent', 'Re: Orçamento da loja', True, False),
        ('INBOX', 'RES: Orçamento da loja', False, True),
        ('Sent', 'Re: Orçamento da loja', True, False),
        ('INBOX', 'Orçamento da loja', False, False)], linha)
    datas = [m['data'] for m in d['mensagens']]
    t('linha do tempo: cada uma mais antiga que a de cima', datas == sorted(datas, reverse=True), datas)  # noqa: F821
    t('mesmo assunto de outra pessoa, sem o fio, fica de fora', all(m['de']['email'] != 'outra@empresa.com' for m in d['mensagens']))  # noqa: F821
    d = c.get(f'/email/api/conversa/?pasta=INBOX&uid={a}').json()
    t('abrindo a primeira, as respostas que vieram depois aparecem (retroativa) — ela fica no fim', len(d['mensagens']) == 4  # noqa: F821
      and d['mensagens'][-1]['atual'] and not any(m['atual'] for m in d['mensagens'][:-1]))
    with mock.patch.object(wc, 'CONVERSA_MAX', 2):
        d = c.get(f'/email/api/conversa/?pasta=INBOX&uid={a}').json()
    datas = [m['data'] for m in d['mensagens']]
    t('conversa comprida: corta em volta da aberta e segue da mais recente para a mais antiga',  # noqa: F821
      len(d['mensagens']) == 2 and d['mensagens'][-1]['atual'] and datas == sorted(datas, reverse=True), datas)
    sozinha = SERVIDOR.guardar('INBOX', msg('Só eu', 'z@z.com', ANA, base, '<z@z>'))  # noqa: F821
    d = c.get(f'/email/api/conversa/?pasta=INBOX&uid={sozinha}').json()
    t('mensagem sem resposta: sem linha do tempo', d['ok'] and d['mensagens'] == [])  # noqa: F821
    t('assunto_base tira Re/RES/Enc/Fwd', wc.assunto_base('RES: Re: ENC: Fwd: Orçamento  da loja') == 'orçamento da loja')  # noqa: F821
    r = c.get('/email/api/conversa/?pasta=INBOX&uid=999')
    t('conversa de mensagem que não existe: 404', r.status_code == 404)  # noqa: F821

    print('\n== ENCAMINHAR ==')
    from email import message_from_bytes as _mfb, policy as _pol
    SERVIDOR.enviados.clear()  # noqa: F821
    u_prop = SERVIDOR.guardar('INBOX', mensagem_html())  # noqa: F821
    r = c.post('/email/api/enviar/', {'para': 'joao@redeconfianca.com.br', 'assunto': 'Enc: Proposta comercial — outubro',
                                      'corpo': '<p>Veja abaixo.</p>', 'encaminhar_pasta': 'INBOX', 'encaminhar_uid': u_prop})
    enviada = SERVIDOR.enviados[-1][0] if SERVIDOR.enviados else None  # noqa: F821
    nomes = sorted(p.get_filename() for p in enviada.walk() if p.get_filename()) if enviada else []
    t('encaminhar uma: sai com os anexos da original', r.status_code == 200 and nomes == ['pagina.html', 'proposta.pdf'], (r.content[:200], nomes))  # noqa: F821
    orig = next(m for m in SERVIDOR.pastas['INBOX'] if m.uid == u_prop)  # noqa: F821
    t('a original fica marcada como encaminhada ($Forwarded)', '$Forwarded' in orig.flags, orig.flags)  # noqa: F821
    item = next(m for m in c.get('/email/api/lista/?pasta=INBOX').json()['mensagens'] if m['uid'] == u_prop)
    t('a lista sabe que ela foi encaminhada', item['encaminhada'] is True)  # noqa: F821
    alvo = [m.uid for m in SERVIDOR.pastas['INBOX'] if m.uid != u_prop][:2]  # noqa: F821
    r = c.post('/email/api/enviar/', {'para': 'joao@redeconfianca.com.br', 'assunto': 'Enc: 2 mensagens', 'corpo': '<p>Seguem.</p>',
                                      'encaminhar_eml': json.dumps([{'pasta': 'INBOX', 'uid': u} for u in alvo])})
    enviada = SERVIDOR.enviados[-1][0]  # noqa: F821
    emls = [p for p in enviada.walk() if p.get_content_type() == 'message/rfc822']
    t('várias de uma vez: cada uma vai inteira como anexo .eml', r.status_code == 200 and len(emls) == 2  # noqa: F821
      and all((p.get_filename() or '').endswith('.eml') for p in emls), [p.get_filename() for p in emls])
    assuntos = {m.assunto for m in SERVIDOR.pastas['INBOX'] if m.uid in alvo}  # noqa: F821
    t('o .eml leva o nome do assunto (sem caractere proibido em nome de arquivo)',
      {p.get_filename()[:-4] for p in emls} == {re.sub(r'\s+', ' ', x.replace(':', ' ')) for x in assuntos}, ([p.get_filename() for p in emls], assuntos))  # noqa: F821
    bruto = SERVIDOR.enviados[-1][0].as_bytes()  # noqa: F821
    lida = _mfb(bruto, policy=_pol.default)
    dentro = [p for p in lida.walk() if p.get_content_type() == 'message/rfc822']
    t('quem recebe abre o .eml (mensagem completa dentro, sem base64)', len(dentro) == 2  # noqa: F821
      and {str(p.get_content()['Subject']) for p in dentro} == assuntos
      and all(p.get('Content-Transfer-Encoding', '7bit').lower() != 'base64' for p in dentro),
      [(p.get('Content-Transfer-Encoding'), str(p.get_content()['Subject'])) for p in dentro])
    t('e as encaminhadas ficam marcadas', all('$Forwarded' in m.flags for m in SERVIDOR.pastas['INBOX'] if m.uid in alvo))  # noqa: F821
    r = c.post('/email/api/enviar/', {'para': 'joao@redeconfianca.com.br', 'assunto': 'x', 'corpo': 'x', 'encaminhar_eml': 'lixo'})
    t('campo estragado não quebra o envio', r.status_code == 200)  # noqa: F821
    js = open(os.path.join(AQUI, 'static/webmail/webmail.js'), encoding='utf-8').read()
    html = c.get('/email/').content.decode()
    t('Encaminhar na barra da mensagem, no menu, na ação rápida e na seleção', 'data-ler="encaminhar" title="Encaminhar (F)"' in js  # noqa: F821
      and "rotulo: 'Encaminhar como anexo (.eml)'" in js and 'data-rapida="encaminhar"' in js and 'data-lote="encaminhar"' in html)
    for p in ('INBOX',):
        SERVIDOR.pastas[p] = []  # noqa: F821

    print('\n== ASSINATURA COM A LOGO ==')
    r = c.get('/email/assinatura/', {'nome': 'JOÃO DOS SANTOS', 'cargo': 'Gerente', 'telefone': '27999998888'}).json()
    t('modelo com nome, cargo, telefone e endereço', 'João dos Santos' in r['html'] and 'Gerente' in r['html']  # noqa: F821
      and '(27) 9 9999-8888' in r['html'] and 'tel:+5527999998888' in r['html'] and 'Rua das Palmeiras' in r['html'])
    corpo = '<p>Segue.</p>' + r['html'] + '<p><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="></p>'
    m, _ = wc.montar(conta, para='carlos@fornecedor.com', assunto='Teste', html_corpo=corpo)
    html_parte = next(p for p in m.walk() if p.get_content_type() == 'text/html').get_content()
    imagens = [p for p in m.walk() if p.get_content_maintype() == 'image']
    logo = next((p for p in imagens if 'assinatura-rc' in (p.get('Content-ID') or '')), None)
    t('a logo vai dentro do e-mail (cid), não como link para o portal', logo is not None  # noqa: F821
      and logo.get_payload(decode=True) == open(os.path.join(AQUI, 'static/webmail/assinatura-rc.png'), 'rb').read()
      and '/static/' not in html_parte and 'cid:assinatura-rc' in html_parte)
    t('imagem colada (data:) também vira parte da mensagem', 'data:image' not in html_parte and len(imagens) == 2)  # noqa: F821
    t('a imagem fica junto do HTML (multipart/related)', any(p.get_content_type() == 'multipart/related' for p in m.walk()))  # noqa: F821
    t('a logo não vira anexo para quem recebe', logo.get_content_disposition() == 'inline')  # noqa: F821
    SERVIDOR.guardar('INBOX', crlf(m))  # noqa: F821
    lida = c.get(f'/email/api/mensagem/?pasta=INBOX&uid={SERVIDOR.proximo["INBOX"] - 1}').json()['mensagem']  # noqa: F821
    t('ao ler, a logo aparece no corpo e não na lista de anexos', 'src="data:image/png;base64,' in lida['documento']  # noqa: F821
      and lida['anexos'] == [], lida['anexos'])

    r = c.post('/email/preferencias/', {'nome_exibicao': 'Ana', 'assinatura': r['html'], 'avisar_novos': '0'}).json()
    conta.refresh_from_db()
    t('preferências: assinatura com a logo salva e aviso desligado', 'assinatura-rc.png' in conta.assinatura  # noqa: F821
      and conta.avisar_novos is False and r['avisar_novos'] is False)
    c.post('/email/preferencias/', {'nome_exibicao': 'Ana', 'assinatura': conta.assinatura, 'avisar_novos': '1'})
    conta.refresh_from_db()
    t('e liga de novo', conta.avisar_novos is True)  # noqa: F821

    print('\n== AVISO DE E-MAIL NOVO ==')
    for p in ('INBOX', 'Sent'):
        SERVIDOR.pastas[p] = []  # noqa: F821
    cache.delete(avisos.chave_ponto(conta.pk))
    enviados = []
    enviar = lambda user, titulo, mensagem, link: enviados.append((user.pk, titulo, mensagem, link))  # noqa: E731
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('primeira olhada só marca o ponto de partida', n == 0 and enviados == [] and cache.get(avisos.chave_ponto(conta.pk)))  # noqa: F821
    u = SERVIDOR.guardar('INBOX', msg('Fechamento do mês', '"Paula Reis" <paula@redeconfianca.com.br>', ANA, timezone.now(), '<n1@rc>'))  # noqa: F821
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('e-mail novo: um aviso com quem mandou e o assunto', n == 1 and enviados and enviados[-1][0] == ana.pk  # noqa: F821
      and enviados[-1][1] == 'Novo e-mail de Paula Reis' and 'Fechamento do mês' in enviados[-1][2]
      and enviados[-1][3] == f'/email/#m={u}', enviados)
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('a mesma mensagem não avisa duas vezes', n == 0 and len(enviados) == 1)  # noqa: F821
    SERVIDOR.guardar('INBOX', msg('Lida no celular', 'x@y.com', ANA, timezone.now(), '<n2@rc>'), flags=['\\Seen'])  # noqa: F821
    SERVIDOR.guardar('INBOX', msg('Antiga restaurada', 'x@y.com', ANA, timezone.now() - timedelta(days=9), '<n3@rc>'))  # noqa: F821
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('já lida ou antiga (movida de volta) não avisa', n == 0 and len(enviados) == 1)  # noqa: F821
    SERVIDOR.guardar('Trash', msg('Excluída sem querer', 'x@y.com', ANA, timezone.now(), '<n9@rc>'))  # noqa: F821
    j(pasta='Trash', uids=[m.uid for m in SERVIDOR.pastas['Trash']], acao='restaurar')  # noqa: F821
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('restaurada da lixeira (ou desfeita) pela pessoa não avisa como nova', n == 0 and len(enviados) == 1  # noqa: F821
      and any(m.assunto == 'Excluída sem querer' and '\\Seen' not in m.flags for m in SERVIDOR.pastas['INBOX']))  # noqa: F821
    for i in range(3):
        SERVIDOR.guardar('INBOX', msg(f'Lote {i}', f'"Pessoa {i}" <p{i}@rc.com>', ANA, timezone.now(), f'<l{i}@rc>'))  # noqa: F821
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('várias de uma vez: um aviso só, com quem mandou', n == 3 and len(enviados) == 2  # noqa: F821
      and enviados[-1][1] == '3 e-mails novos' and 'Pessoa 0' in enviados[-1][2] and enviados[-1][3] == '/email/', enviados[-1])

    from notifications.models import NotificationPreference
    NotificationPreference.objects.update_or_create(user=ana, defaults={'push_enabled': False})
    SERVIDOR.guardar('INBOX', msg('Com push desligado', 'x@y.com', ANA, timezone.now(), '<n4@rc>'))  # noqa: F821
    n = avisos.olhar_conta(conta, enviar=enviar)
    t('push desligado nas preferências: não avisa', len(enviados) == 2)  # noqa: F821
    NotificationPreference.objects.filter(user=ana).update(push_enabled=True)

    ContaEmail.objects.filter(pk=conta.pk).update(avisar_novos=False)  # noqa: F821
    SERVIDOR.guardar('INBOX', msg('Com aviso desligado', 'x@y.com', ANA, timezone.now(), '<n5@rc>'))  # noqa: F821
    cache.delete(avisos.chave_trava(conta.pk))
    avisos.olhar_todas(enviar=enviar, so_contas=[conta.pk])     # só a conta do teste (as reais nem são tocadas)
    t('quem desligou o aviso não é olhado', len(enviados) == 2)  # noqa: F821
    ContaEmail.objects.filter(pk=conta.pk).update(avisar_novos=True)
    cache.delete(avisos.chave_trava(conta.pk))
    avisos.olhar_todas(enviar=enviar, so_contas=[conta.pk])
    t('olhar todas: avisa o que chegou', len(enviados) == 3)  # noqa: F821
    SERVIDOR.guardar('INBOX', msg('Outro worker', 'x@y.com', ANA, timezone.now(), '<n6@rc>'))  # noqa: F821
    avisos.olhar_todas(enviar=enviar, so_contas=[conta.pk])
    t('outro worker no mesmo minuto não olha a mesma conta', len(enviados) == 3)  # noqa: F821

    with mock.patch('notifications.onesignal_service.onesignal_service.send_to_external_users') as os_, \
            mock.patch('notifications.push_utils.send_push_notification_to_users') as wp, \
            mock.patch('api_mobile.push._enfileirar') as app_:
        saiu = avisos.avisar(ana, 'T', 'M', '/email/')
    t('em script de teste o push de verdade nunca sai', saiu == [] and not os_.called and not wp.called and not app_.called)  # noqa: F821
    with mock.patch('core.utils.processo_de_teste', return_value=False), \
            mock.patch('notifications.onesignal_service.onesignal_service.send_to_external_users', return_value={'success': True}) as os_, \
            mock.patch('notifications.push_utils.send_push_notification_to_users', return_value={'success': True, 'sent_count': 1}) as wp, \
            mock.patch('api_mobile.push._enfileirar') as app_:
        with mock.patch('notifications.onesignal_service.onesignal_service.enabled', True):
            saiu = avisos.avisar(ana, 'Novo e-mail de X', 'Assunto', '/email/#m=7')
    t('fora do teste: app do celular, OneSignal e web push, só para a pessoa', sorted(saiu) == ['app', 'onesignal', 'webpush']  # noqa: F821
      and app_.call_args[0][0][0]['user_id'] == ana.pk and os_.call_args[0][0] == [str(ana.pk)]
      and wp.call_args[0][0] == [ana], saiu)
    t('a vigia não liga em script de teste', avisos.deve_rodar() is False)  # noqa: F821

    SERVIDOR.usuarios[ANA] = 'trocada'  # noqa: F821
    wc.esquecer(conta.pk)
    cache.clear()            # LocMem deste teste (nunca o Redis): esquece pontos e travas
    n = avisos.olhar_conta(conta, enviar=enviar)
    conta.refresh_from_db()
    t('senha trocada no servidor: a conta é marcada e não é tentada de novo', n == 0 and conta.senha_recusada)  # noqa: F821
    SERVIDOR.usuarios[ANA] = 'S3nh@-Çerta'  # noqa: F821
finally:
    imaplib.IMAP4_SSL, smtplib.SMTP_SSL = original_imap, original_smtp  # noqa: F821
    transaction.set_rollback(True)  # noqa: F821
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')  # noqa: F821
sys.exit(1 if fail else 0)  # noqa: F821
