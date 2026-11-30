"""API do app — E-mail institucional (/api/mobile/v1/m/email/), 30/11/2026.

A mesma conta ligada no portal (ContaEmail): conectar pela view da web, pastas, lista, leitura com
anexos por link assinado, ações (lida, Importante, lixeira, restaurar), conversa, enviar /
responder / encaminhar com a assinatura e a citação montadas no servidor, rascunho, preferências,
senha recusada virando 409 (o 401 tiraria a pessoa do app) e desconectar.

O servidor de e-mail é o dublê do teste_webmail.py (executa o topo dele: caches em memória antes
do django.setup, IMAP/SMTP falsos). Nada sai para a rede: nenhum e-mail real é lido nem enviado,
o push é mock. As rotas do módulo entram por um urlconf de teste (ainda não estão no
api_mobile/urls.py). Tudo numa transação desfeita.
"""
import json
import os
import sys
import types
from email import message_from_bytes, policy
from importlib import import_module
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
_fonte = open(os.path.join(AQUI, 'teste_webmail.py'), encoding='utf-8').read()
exec(compile(_fonte[:_fonte.index('# ── Os testes')], 'teste_webmail.py (topo)', 'exec'))   # noqa: S102

from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import override_settings  # noqa: E402
from django.urls import include, path  # noqa: E402

from users.models import Sector  # noqa: E402
from webmail import avisos  # noqa: E402

for _n in settings.CACHES:  # noqa: F821
    assert 'locmem' in settings.CACHES[_n]['BACKEND'].lower()  # noqa: F821
    caches[_n].clear()

BASE = '/api/mobile/v1'
M = f'{BASE}/m/email'
ANA = 'ana.souza@redeconfianca.com.br'

urls_teste = types.ModuleType('zz_urls_api_email')
urls_teste.urlpatterns = [path('api/mobile/v1/m/email/', include('api_mobile.modulos.email'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)  # noqa: F821
sys.modules['zz_urls_api_email'] = urls_teste


def enviada(i=-1):
    msg, de, para = SERVIDOR.enviados[i]  # noqa: F821
    return message_from_bytes(msg.as_bytes(), policy=policy.default), de, para


def html_de(m):
    return m.get_body(preferencelist=('html',)).get_content()


original_imap, original_smtp = imaplib.IMAP4_SSL, smtplib.SMTP_SSL  # noqa: F821
imaplib.IMAP4_SSL = IMAPFalso  # noqa: F821
smtplib.SMTP_SSL = SMTPFalso  # noqa: F821

marcador = transaction.atomic()  # noqa: F821
marcador.__enter__()
try:
    with override_settings(ROOT_URLCONF='zz_urls_api_email', WEBMAIL_DOMINIOS='redeconfianca.com.br,redeconfianca.com'), \
            mock.patch('api_mobile.push._enfileirar') as push_mock:
        setor = Sector.objects.create(name='ZZ Setor Email App')
        ana = User.objects.create_user(  # noqa: F821
            username='zz.apimail.ana', email='zz.apimail.ana@exemplo-teste.local', password='S3nha!teste',
            first_name='ANA', last_name='SOUZA', job_title='Analista', sector=setor, hierarchy='PADRAO')
        beto = User.objects.create_user(  # noqa: F821
            username='zz.apimail.beto', email='zz.apimail.beto@exemplo-teste.local', password='S3nha!teste',
            first_name='Beto', last_name='Reis', sector=setor, hierarchy='PADRAO')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},  # noqa: F821
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")  # noqa: F821

        ca, cb = entrar(ana), entrar(beto)
        jpost = lambda c, url, d: c.post(url, data=json.dumps(d), content_type='application/json')  # noqa: E731

        print('== ENTRADA E CONECTAR ==')
        t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))  # noqa: F821
        from api_mobile.modulos import email as modulo
        t('todo logado entra (como o menu da web)', modulo.pode_entrar(ana) and modulo.MODULO['icone'] == 'mail-outline')  # noqa: F821
        r = ca.get(f'{M}/')
        j = r.json()
        t('sem conta: conectado = false, com o domínio', r.status_code == 200 and j['conectado'] is False  # noqa: F821
          and j['dominio'] == 'redeconfianca.com.br' and j['conta'] is None, j)
        r = ca.get(f'{M}/lista/')
        t('sem conta, a lista pede para conectar com 409 (não 401)', r.status_code == 409 and r.json().get('reconectar'), r.content[:200])  # noqa: F821
        r = jpost(ca, f'{M}/conectar/', {'email': 'ana@gmail.com', 'senha': 'x'})
        t('domínio de fora: 400 com a mensagem da web', r.status_code == 400 and 'institucional' in r.json()['erro'], r.content[:200])  # noqa: F821
        r = jpost(ca, f'{M}/conectar/', {'email': ANA, 'senha': 'errada'})
        t('senha errada (dublê): 400 sem gravar', r.status_code == 400 and 'não conferem' in r.json()['erro']  # noqa: F821
          and not ContaEmail.objects.filter(usuario=ana).exists(), r.content[:200])  # noqa: F821
        r = jpost(ca, f'{M}/conectar/', {'email': 'ana.souza', 'senha': 'S3nh@-Çerta'})
        j = r.json()
        t('só o nome + senha certa: conecta e devolve o estado', r.status_code == 200 and j['conectado']  # noqa: F821
          and j['conta']['email'] == ANA and j['conta']['avisar_novos'] is True, j)
        t('assinatura padrão com a logo e o nome arrumado', 'webmail/assinatura-rc' in j['conta']['assinatura_padrao']  # noqa: F821
          and 'Ana Souza' in j['conta']['assinatura_padrao'] and j['conta']['cargo'] == 'Analista')
        conta = ContaEmail.objects.get(usuario=ana)  # noqa: F821
        t('senha guardada cifrada (a mesma conta da web)', 'S3nh@' not in conta.senha_cifrada and conta.senha() == 'S3nh@-Çerta')  # noqa: F821
        t('nenhuma mensagem do conectar sobrou para a próxima tela da web', 'messages' not in ca.cookies)  # noqa: F821

        print('\n== CAIXA ==')
        u_html = SERVIDOR.guardar('INBOX', mensagem_html())  # noqa: F821
        u_txt = SERVIDOR.guardar('INBOX', mensagem_texto('Reunião de segunda'), flags=['\\Seen'])  # noqa: F821
        SERVIDOR.guardar('INBOX', mensagem_texto('Café amanhã?', de='"João Pedro" <joao@redeconfianca.com.br>'), flags=['\\Flagged'])  # noqa: F821
        j = ca.get(f'{M}/pastas/').json()
        entrada = j['pastas'][0]
        t('pastas com a entrada primeiro e não lidas', entrada['id'] == 'INBOX' and entrada['nao_lidas'] == 2  # noqa: F821
          and entrada['papel'] == 'entrada', entrada)
        j = ca.get(f'{M}/lista/', {'pasta': 'INBOX'}).json()
        t('lista mais nova primeiro, sem próxima página', [m['uid'] for m in j['mensagens']] == [3, 2, 1]  # noqa: F821
          and j['tem_mais'] is False and j['total'] == 3, j)
        j = ca.get(f'{M}/lista/', {'pasta': 'INBOX', 'filtro': 'nao_lidas'}).json()
        t('filtro não lidas', sorted(m['uid'] for m in j['mensagens']) == [1, 3])  # noqa: F821
        j = ca.get(f'{M}/lista/', {'pasta': 'INBOX', 'busca': 'café'}).json()
        t('busca (assunto/remetente)', [m['uid'] for m in j['mensagens']] == [3], j)  # noqa: F821
        with mock.patch('threading.Thread') as thread_mock:
            j = ca.get(f'{M}/busca-texto/', {'pasta': 'INBOX', 'busca': 'proposta'}).json()
        t('busca no texto começa em segundo plano', j.get('estado') == 'procurando' and thread_mock.return_value.start.called, j)  # noqa: F821

        print('\n== LEITURA ==')
        r = ca.get(f'{M}/mensagem/', {'pasta': 'INBOX', 'uid': u_html})
        m = r.json()['mensagem']
        doc = m['documento']
        t('documento limpo (sem script/iframe/form/on*) e com CSP', r.status_code == 200 and '<script' not in doc  # noqa: F821
          and '<iframe' not in doc and '<form' not in doc and 'onclick' not in doc and 'Content-Security-Policy' in doc)
        t('imagem remota bloqueada até pedir', m['imagens_bloqueadas'] and 'src="data:image/png;base64,' in doc)  # noqa: F821
        t('a citação HTML da web não vem para o app', 'citacao' not in m)  # noqa: F821
        nomes = sorted(a['nome'] for a in m['anexos'])
        t('anexos com link assinado do app', nomes == ['pagina.html', 'proposta.pdf']  # noqa: F821
          and all(a['link'].startswith('http://testserver/api/mobile/v1/arquivo/') for a in m['anexos']), m['anexos'])
        resp = m['respostas']
        t('Responder: para o remetente, assunto com Re:', [p['email'] for p in resp['responder']['para']] == ['carlos@fornecedor.com']  # noqa: F821
          and resp['responder']['assunto'] == 'Re: Proposta comercial — outubro', resp['responder'])
        t('Responder a todos: cópia para os outros, sem mim', sorted(p['email'] for p in resp['responder_todos']['cc'])  # noqa: F821
          == ['financeiro@redeconfianca.com.br', 'joao@redeconfianca.com.br'], resp['responder_todos'])
        t('Encaminhar: Enc:', resp['encaminhar']['assunto'] == 'Enc: Proposta comercial — outubro')  # noqa: F821
        t('abrir marca como lida', '\\Seen' in SERVIDOR.pastas['INBOX'][0].flags)  # noqa: F821
        m2 = ca.get(f'{M}/mensagem/', {'pasta': 'INBOX', 'uid': u_html, 'imagens': '1'}).json()['mensagem']
        t('pedir as imagens libera', not m2['imagens_bloqueadas'] and 'src="https://rastreio.com/pixel.gif"' in m2['documento'])  # noqa: F821
        r = ca.get(f'{M}/mensagem/', {'pasta': 'INBOX', 'uid': 999})
        t('mensagem que não existe: erro sem derrubar', r.status_code in (400, 404) and r.json().get('erro'), r.content[:200])  # noqa: F821

        pdf = next(a for a in m['anexos'] if a['nome'] == 'proposta.pdf')
        r = Client().get(pdf['link'].replace('http://testserver', ''))  # noqa: F821
        t('link do PDF abre (sem token) com o arquivo decodificado', r.status_code == 200  # noqa: F821
          and b''.join(r.streaming_content) == b'%PDF-1.4 conteudo do pdf' and r['Content-Type'] == 'application/pdf')
        pag = next(a for a in m['anexos'] if a['nome'] == 'pagina.html')
        r = Client().get(pag['link'].replace('http://testserver', ''))  # noqa: F821
        t('anexo HTML nunca é servido como página', r.status_code == 200 and r['Content-Type'] == 'application/octet-stream', r.get('Content-Type'))  # noqa: F821
        r = Client().get(m['original'].replace('http://testserver', ''))  # noqa: F821
        t('original (.eml) como texto', r.status_code == 200 and r['Content-Type'].startswith('text/plain')  # noqa: F821
          and b'Proposta' in b''.join(r.streaming_content))
        r = Client().get(pdf['link'].replace('http://testserver', '')[:-6] + 'xxxxx/')  # noqa: F821
        t('link adulterado: 404', r.status_code == 404)  # noqa: F821
        from api_mobile.arquivos import RESOLVEDORES
        try:
            RESOLVEDORES['email_anexo'](beto, json.dumps(['INBOX', u_html, pdf['secao']]))
            t('outra pessoa (sem conta) não abre o anexo de ninguém', False)  # noqa: F821
        except Exception:  # noqa: BLE001
            t('outra pessoa (sem conta) não abre o anexo de ninguém', True)  # noqa: F821

        print('\n== AÇÕES ==')
        j = jpost(ca, f'{M}/acao/', {'pasta': 'INBOX', 'uids': [u_html], 'acao': 'nao_lida'}).json()
        t('marcar não lida', j.get('resultado') == 'ok' and '\\Seen' not in SERVIDOR.pastas['INBOX'][0].flags, j)  # noqa: F821
        jpost(ca, f'{M}/acao/', {'pasta': 'INBOX', 'uids': [u_html, u_txt], 'acao': 'sinalizar'})
        t('Importante em várias', all('\\Flagged' in x.flags for x in SERVIDOR.pastas['INBOX'][:2]))  # noqa: F821
        j = jpost(ca, f'{M}/acao/', {'pasta': 'INBOX', 'uids': [u_txt, 3], 'acao': 'lixeira'}).json()
        t('excluir várias: vão para a lixeira', j.get('resultado') == 'movida' and len(SERVIDOR.pastas['Trash']) == 2  # noqa: F821
          and [x.uid for x in SERVIDOR.pastas['INBOX']] == [u_html], j)
        lixo = [x.uid for x in SERVIDOR.pastas['Trash']]  # noqa: F821
        j = jpost(ca, f'{M}/acao/', {'pasta': 'Trash', 'uids': lixo[:1], 'acao': 'restaurar'}).json()
        t('restaurar da lixeira para a entrada', j.get('resultado') == 'movida' and len(SERVIDOR.pastas['INBOX']) == 2, j)  # noqa: F821
        r = jpost(ca, f'{M}/acao/', {'pasta': 'INBOX', 'uids': [u_html], 'acao': 'inventada'})
        t('ação desconhecida: 400', r.status_code == 400 and r.json()['erro'] == 'Ação desconhecida.')  # noqa: F821
        r = jpost(ca, f'{M}/pastas/criar/', {'nome': 'ZZ Clientes'})
        t('criar pasta', r.status_code == 200 and 'ZZ Clientes' in SERVIDOR.pastas, r.content[:200])  # noqa: F821
        j = ca.get(f'{M}/conversa/', {'pasta': 'INBOX', 'uid': u_html}).json()
        t('linha do tempo da conversa responde', isinstance(j.get('mensagens'), list), j)  # noqa: F821
        j = ca.get(f'{M}/resumo/').json()
        t('visão geral (total, não lidas, importantes)', {'total', 'nao_lidas', 'importantes', 'serie'} <= set(j), list(j))  # noqa: F821
        j = ca.get(f'{M}/novidades/').json()
        t('novidades com não lidas', 'nao_lidas' in j and 'uidnext' in j, j)  # noqa: F821
        j = ca.get(f'{M}/contador/').json()
        t('contador da bolinha', isinstance(j.get('nao_lidas'), int), j)  # noqa: F821

        print('\n== ESCREVER ==')
        SERVIDOR.enviados.clear()  # noqa: F821
        anexo = SimpleUploadedFile('nota.txt', b'conteudo da nota', content_type='text/plain')
        r = ca.post(f'{M}/enviar/', {'para': 'carlos@fornecedor.com', 'assunto': 'ZZ Olá', 'texto': 'Linha <b>1</b>\nLinha 2',
                                     'assinatura': '1', 'anexos': anexo})
        t('enviar novo: 200 e saiu pelo SMTP dublê', r.status_code == 200 and len(SERVIDOR.enviados) == 1, r.content[:300])  # noqa: F821
        em, _de, para = enviada()
        corpo = html_de(em)
        t('texto escapado com quebra de linha', 'Linha &lt;b&gt;1&lt;/b&gt;<br>Linha 2' in corpo, corpo[:300])  # noqa: F821
        t('assinatura padrão com a logo embutida (cid)', 'Atenciosamente' in corpo and 'cid:assinatura-rc' in corpo)  # noqa: F821
        t('anexo da câmera/arquivo vai junto', [a.get_filename() for a in em.iter_attachments()] == ['nota.txt'])  # noqa: F821
        t('cópia guardada em Enviados', len(SERVIDOR.pastas['Sent']) == 1)  # noqa: F821
        r = ca.post(f'{M}/enviar/', {'para': 'x@y.com', 'assunto': 'sem assinatura', 'texto': 'oi', 'assinatura': '0'})
        t('sem assinatura quando a pessoa tira', r.status_code == 200 and 'Atenciosamente' not in html_de(enviada()[0]))  # noqa: F821
        r = ca.post(f'{M}/enviar/', {'assunto': 'sem ninguém', 'texto': 'oi'})
        t('sem destinatário: 400 com a mensagem da web', r.status_code == 400 and 'destinatário' in r.json()['erro'])  # noqa: F821

        r = ca.post(f'{M}/enviar/', {'modo': 'responder', 'pasta': 'INBOX', 'uid': u_html, 'para': 'carlos@fornecedor.com',
                                     'assunto': 'Re: Proposta comercial — outubro', 'texto': 'Recebido!'})
        em = enviada()[0]
        t('responder: In-Reply-To e References', r.status_code == 200 and em['In-Reply-To'] == '<proposta-1@fornecedor.com>'  # noqa: F821
          and '<proposta-1@fornecedor.com>' in em['References'], (r.content[:200], em['In-Reply-To']))
        corpo = html_de(em)
        t('responder: cita a mensagem como a web', 'escreveu:</p><blockquote>' in corpo and 'proposta' in corpo  # noqa: F821
          and 'carlos@fornecedor.com' in corpo)
        t('a original fica marcada como respondida', '\\Answered' in SERVIDOR.pastas['INBOX'][0].flags)  # noqa: F821

        r = ca.post(f'{M}/enviar/', {'modo': 'encaminhar', 'pasta': 'INBOX', 'uid': u_html, 'para': 'joao@redeconfianca.com.br',
                                     'assunto': 'Enc: Proposta', 'texto': 'Veja', 'encaminhar_anexo': ['proposta.pdf']})
        em = enviada()[0]
        t('encaminhar: só os anexos escolhidos', r.status_code == 200  # noqa: F821
          and [a.get_filename() for a in em.iter_attachments()] == ['proposta.pdf'], r.content[:200])
        t('encaminhar: cabeçalho da mensagem encaminhada', 'Mensagem encaminhada' in html_de(em))  # noqa: F821
        r = ca.post(f'{M}/enviar/', {'modo': 'encaminhar', 'pasta': 'INBOX', 'uid': u_html, 'para': 'joao@redeconfianca.com.br',
                                     'assunto': 'Enc: sem anexos', 'texto': 'Veja'})
        t('encaminhar sem escolher anexos: nenhum vai', not list(enviada()[0].iter_attachments()))  # noqa: F821
        r = ca.post(f'{M}/enviar/', {'modo': 'responder', 'pasta': 'INBOX', 'uid': 999, 'para': 'a@b.com', 'texto': 'x'})
        t('responder mensagem sumida: erro claro', r.status_code in (400, 404) and r.json().get('erro'), r.content[:200])  # noqa: F821

        r = ca.post(f'{M}/rascunho/', {'para': 'carlos@fornecedor.com', 'assunto': 'ZZ rascunho', 'texto': 'meio do caminho'})
        uid_r = r.json().get('uid')
        t('rascunho guardado em Rascunhos', r.status_code == 200 and uid_r and len(SERVIDOR.pastas['Drafts']) == 1, r.content[:200])  # noqa: F821
        r = ca.post(f'{M}/rascunho/', {'para': 'carlos@fornecedor.com', 'assunto': 'ZZ rascunho 2', 'texto': 'mais', 'rascunho_uid': uid_r})
        t('salvar de novo troca o rascunho (não duplica)', r.status_code == 200 and len(SERVIDOR.pastas['Drafts']) == 1)  # noqa: F821
        j = ca.get(f'{M}/contatos/', {'q': 'be'}).json()
        t('contatos responde', isinstance(j.get('contatos'), list), j)  # noqa: F821

        print('\n== PREFERÊNCIAS ==')
        conta.assinatura = '<p>ZZ minha assinatura</p>'
        conta.save()
        r = jpost(ca, f'{M}/preferencias/', {'avisar_novos': False})
        conta.refresh_from_db()
        t('desligar o aviso sem apagar nome nem assinatura', r.status_code == 200 and conta.avisar_novos is False  # noqa: F821
          and 'ZZ minha assinatura' in conta.assinatura and r.json()['estado']['conta']['avisar_novos'] is False, r.content[:200])
        r = jpost(ca, f'{M}/preferencias/', {'nome_exibicao': 'Ana S.', 'assinatura': '<p>Nova<script>x</script></p>', 'avisar_novos': True})
        conta.refresh_from_db()
        t('assinatura limpa pela web e nome gravado', conta.nome_exibicao == 'Ana S.' and '<script' not in conta.assinatura  # noqa: F821
          and conta.avisar_novos is True)
        j = ca.get(f'{M}/assinatura/', {'nome': 'ANA SOUZA', 'cargo': 'Gerente', 'telefone': '27999998888'}).json()
        t('assinatura padrão com os dados digitados', 'Ana Souza' in j.get('html', '') and 'Gerente' in j['html'] and '(27) 9 9999-8888' in j['html'])  # noqa: F821
        r = ca.post(f'{M}/enviar/', {'para': 'x@y.com', 'assunto': 'com a minha', 'texto': 'oi'})
        t('envio usa a assinatura da pessoa quando ela tem', 'Nova' in html_de(enviada()[0]))  # noqa: F821

        print('\n== AVISO DE E-MAIL NOVO ==')
        titulo, texto_aviso, link_aviso = avisos.texto_do_aviso([{'uid': 7, 'de': {'nome': 'Carlos', 'email': 'c@x'}, 'assunto': 'Oi', 'previa': ''}])
        t('push do e-mail novo leva /email/#m=<uid> (o app mapeia para /modulo/email/<uid>)', link_aviso == '/email/#m=7')  # noqa: F821
        t('nenhum push saiu deste teste', not push_mock.called)  # noqa: F821

        print('\n== SENHA TROCADA NO SERVIDOR ==')
        SERVIDOR.usuarios[ANA] = 'outra-senha'  # noqa: F821
        cliente.esquecer(conta.pk)  # noqa: F821
        r = ca.get(f'{M}/lista/', {'pasta': 'INBOX'})
        conta.refresh_from_db()
        t('senha recusada: 409 + reconectar e a conta marcada', r.status_code == 409 and r.json().get('reconectar')  # noqa: F821
          and conta.senha_recusada, (r.status_code, r.content[:200]))
        j = ca.get(f'{M}/').json()
        t('estado pede para conectar de novo, mas lembra o e-mail', j['conectado'] is False and j['conta']['email'] == ANA  # noqa: F821
          and j['conta']['senha_recusada'] is True)
        conexoes = SERVIDOR.conexoes  # noqa: F821
        r = ca.get(f'{M}/lista/', {'pasta': 'INBOX'})
        t('e não tenta de novo a senha antiga (fail2ban)', r.status_code == 409 and SERVIDOR.conexoes == conexoes)  # noqa: F821
        r = jpost(ca, f'{M}/conectar/', {'email': ANA, 'senha': 'S3nh@-Çerta'})
        t('a senha antiga recusada nem vai ao servidor (lembrada 15 min)', r.status_code == 400  # noqa: F821
          and SERVIDOR.conexoes == conexoes, r.content[:200])  # noqa: F821
        r = jpost(ca, f'{M}/conectar/', {'email': ANA, 'senha': 'outra-senha'})
        t('entrar com a senha nova pelo app volta a ler', r.status_code == 200 and ca.get(f'{M}/lista/').status_code == 200, r.content[:200])  # noqa: F821

        print('\n== OUTRA PESSOA E DESCONECTAR ==')
        r = cb.get(f'{M}/lista/', {'pasta': 'INBOX'})
        t('quem não conectou não lê caixa nenhuma', r.status_code == 409)  # noqa: F821
        r = ca.post(f'{M}/desconectar/')
        t('desconectar apaga a conta do portal', r.status_code == 200 and r.json()['conectado'] is False  # noqa: F821
          and not ContaEmail.objects.filter(usuario=ana).exists())  # noqa: F821
finally:
    imaplib.IMAP4_SSL, smtplib.SMTP_SSL = original_imap, original_smtp  # noqa: F821
    transaction.set_rollback(True)  # noqa: F821
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')  # noqa: F821
sys.exit(1 if fail else 0)  # noqa: F821
