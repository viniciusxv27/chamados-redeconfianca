"""API do app — Comunicados (criar, editar, excluir, comentar) e Reconhecimento (dar) — 30/11/2026.

Criar passa pela view web (create_communication_view): quem pode, pessoas e grupos de comunicação,
fixado/obrigatório, anexos conferidos (PDF falso recusado sem deixar comunicado pela metade). Editar
(edit_communication_view) não perde o que o app não mandou; o corpo só muda quando o texto mudou.
Excluir só quem enviou ou o SUPERADMIN. Comentários do detalhe da web. Reconhecimento pela
create_compliment (pessoa ou setor, estrelas, sem elogiar a si mesmo).

Transação desfeita, cache LocMem, storage em memória; WhatsApp, sino/push, webhook e e-mail em mock.
"""
import io
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-comunic-{n}'} for n in _cfg.CACHES}
_cfg.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.urls import clear_url_caches, include, path  # noqa: E402

import api_mobile.urls as _urls  # noqa: E402

if not any(getattr(p.pattern, '_route', '') == 'n/' for p in _urls.urlpatterns):
    _urls.urlpatterns.append(path('n/', include('api_mobile.nucleo_rotas')))
    clear_url_caches()

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from PIL import Image  # noqa: E402

from communications.models import Communication, CommunicationComment, CommunicationGroup, CommunicationImage  # noqa: E402
from compliments.models import Compliment  # noqa: E402
from notifications.services import NotificationService  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
N = f'{BASE}/n'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


class _RespostaFalsa:
    status_code = 200
    text = '{}'
    content = b'{}'
    ok = True

    def json(self):
        return {}

    def raise_for_status(self):
        return None


def foto(nome='foto.png'):
    buf = io.BytesIO()
    Image.new('RGB', (40, 30), (255, 107, 53)).save(buf, 'PNG')
    return SimpleUploadedFile(nome, buf.getvalue(), content_type='image/png')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
whatsapp = mock.patch('communications.whatsapp.enviar_whatsapp_comunicado', return_value=0)
saidas = [
    mock.patch('api_mobile.push._enfileirar'),
    mock.patch('requests.sessions.Session.request', return_value=_RespostaFalsa()),
    mock.patch('core.zapi.send_whatsapp_message', return_value=None),
    mock.patch.object(CommunicationImage._meta.get_field('image'), 'storage', memoria),
    mock.patch.object(Communication._meta.get_field('image'), 'storage', memoria),
]
for nome_metodo in ('send_notification', 'notify_communication_created'):
    saidas.append(mock.patch.object(NotificationService, nome_metodo, return_value={}))

marcador = transaction.atomic()
marcador.__enter__()
try:
    for s in saidas:
        s.start()
    zap = whatsapp.start()
    setor = Sector.objects.create(name='ZZ Com Setor')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzcom.{apelido}', email=f'zzcom.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZCom{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

    ana, beto, caio = novo('ana'), novo('beto'), novo('caio')
    gestora = novo('gestora', 'ADMINISTRATIVO')
    chefe = novo('chefe', 'SUPERADMIN')
    grupo = CommunicationGroup.objects.create(name='ZZ Com Grupo', created_by=chefe)
    grupo.members.add(beto, caio)

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    ca, cb, cc, cg, cchefe = (entrar(u) for u in (ana, beto, caio, gestora, chefe))

    def post(cliente, url, corpo=None):
        return cliente.post(url, corpo or {}, content_type='application/json')

    print('== CRIAR ==')
    t('PADRÃO não cria: 403', post(ca, f'{N}/comunicados/criar/', {'titulo': 'x', 'texto': 'y', 'pessoas': [beto.pk]}).status_code == 403)
    t('PADRÃO não vê as opções: 403', ca.get(f'{N}/comunicados/opcoes/').status_code == 403)
    t('home diz quem pode criar (can_create_communications)', ca.get(f'{BASE}/inicio/').json()['pode_criar_comunicado'] is False
      and cg.get(f'{BASE}/inicio/').json()['pode_criar_comunicado'] is True)
    o = cg.get(f'{N}/comunicados/opcoes/').json()
    t('opções: grupos com o total de membros', any(g['id'] == grupo.pk and g['membros'] == 2 for g in o['grupos']))
    t('sem destinatário: 400', post(cg, f'{N}/comunicados/criar/', {'titulo': 'x', 'texto': 'y'}).status_code == 400)
    r = cg.post(f'{N}/comunicados/criar/', {
        'titulo': 'ZZCOM aviso', 'texto': 'Linha 1\nLinha 2\n\n<b>Parágrafo</b>', 'grupos': str(grupo.pk),
        'fixado': 'true', 'obrigatorio': '1', 'cor_titulo': '#FF0000', 'anexos': [foto()]})
    t('cria para um grupo, com imagem', r.status_code == 201, (r.status_code, r.content[:300]))
    c = Communication.objects.get(pk=r.json()['id'])
    t('destinatários = membros do grupo; fixado e obrigatório', set(c.recipients.all()) == {beto, caio}
      and c.is_pinned and c.obrigatorio and c.title_color == '#FF0000' and c.images.count() == 1)
    t('texto vira HTML escapado (nada de tag do app)', c.message == '<p>Linha 1<br>Linha 2</p><p>&lt;b&gt;Parágrafo&lt;/b&gt;</p>', c.message)
    t('aviso no WhatsApp como na web (mock)', zap.called)
    t('beto recebe; ana não', cb.get(f'{BASE}/comunicados/{c.pk}/').status_code == 200
      and ca.get(f'{BASE}/comunicados/{c.pk}/').status_code == 404)
    antes = Communication.objects.count()
    r = cg.post(f'{N}/comunicados/criar/', {'titulo': 'ZZCOM pdf', 'texto': 'x', 'pessoas': f'{ana.pk},{beto.pk}',
                                            'anexos': [SimpleUploadedFile('falso.pdf', b'nao sou pdf', content_type='application/pdf')]})
    t('PDF falso: 400 com a mensagem da web e nada criado', r.status_code == 400 and 'PDF' in r.json()['erro']
      and Communication.objects.count() == antes, r.content[:200])
    r = post(cg, f'{N}/comunicados/criar/', {'titulo': 'ZZCOM pessoas', 'texto': 'oi', 'pessoas': [ana.pk]})
    c2 = Communication.objects.get(pk=r.json()['id'])
    t('cria para pessoas', r.status_code == 201 and list(c2.recipients.all()) == [ana])

    print('\n== DETALHE / EDITAR ==')
    j = cg.get(f'{BASE}/comunicados/{c.pk}/').json()
    t('quem enviou pode editar e ver destinatários', j['pode_editar'] and j['pode_ver_destinatarios'])
    t('destinatário não edita', cb.get(f'{BASE}/comunicados/{c.pk}/').json()['pode_editar'] is False)
    t('outro não abre a edição: 404', cb.get(f'{N}/comunicados/{c.pk}/editar/').status_code == 404)
    e = cg.get(f'{N}/comunicados/{c.pk}/editar/').json()
    t('edição traz o texto e os destinatários', e['texto'].startswith('Linha 1') and e['total_destinatarios'] == 2 and e['fixado'])
    html_antes = c.message
    r = post(cg, f'{N}/comunicados/{c.pk}/editar/', {'titulo': 'ZZCOM aviso 2', 'texto': e['texto'], 'fixado': False})
    c.refresh_from_db()
    t('editar só o título e desafixar: corpo HTML intacto, resto mantido', r.status_code == 200 and c.title == 'ZZCOM aviso 2'
      and not c.is_pinned and c.obrigatorio and c.message == html_antes and set(c.recipients.all()) == {beto, caio}
      and c.title_color == '#FF0000', (r.status_code, r.content[:200]))
    r = post(cg, f'{N}/comunicados/{c.pk}/editar/', {'texto': 'Novo texto', 'pessoas': [ana.pk]})
    c.refresh_from_db()
    t('texto novo vira HTML e os destinatários trocam', c.message == '<p>Novo texto</p>' and list(c.recipients.all()) == [ana])
    r = post(cchefe, f'{N}/comunicados/{c.pk}/editar/', {'titulo': 'ZZCOM pelo chefe'})
    t('SUPERADMIN edita o de outro', r.status_code == 200)
    e = cg.get(f'{N}/comunicados/{c.pk}/editar/').json()
    foto_id = c.images.get().pk
    t('edição traz os anexos atuais', [a['id'] for a in e.get('anexos', [])] == [foto_id]
      and e['anexos'][0]['tipo'] == 'imagem', e.get('anexos'))
    docx = SimpleUploadedFile('ZZ planilha.xlsx', b'PK\x03\x04' + b'0' * 64,
                              content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r = cg.post(f'{N}/comunicados/{c.pk}/editar/', {'remover_anexo': str(foto_id), 'anexos': [docx]})
    tipos = [(a.tipo, a.nome_arquivo) for a in c.images.all()]
    t('editar: tira a imagem e põe um Excel (09/12/2026)', r.status_code == 200 and tipos == [('documento', 'ZZ planilha.xlsx')],
      (r.status_code, r.content[:200], tipos))
    ana_ve = ca.get(f'{BASE}/comunicados/{c.pk}/').json()
    ax = ana_ve.get('anexos') or [{}]
    t('detalhe mostra o Excel com rótulo, nome do arquivo e tamanho', ax[0].get('tipo') == 'documento'
      and ax[0].get('rotulo') == 'Excel' and ax[0].get('arquivo') == 'ZZ planilha.xlsx' and ax[0].get('tamanho'), ax)
    r = cg.post(f'{N}/comunicados/{c.pk}/editar/', {'anexos': [SimpleUploadedFile('falso.docx', b'nao sou word')]})
    t('Word falso na edição: 400 com a mensagem da web', r.status_code == 400 and 'Word' in r.json().get('erro', ''), r.content[:200])

    print('\n== COMENTÁRIOS ==')
    r = post(ca, f'{N}/comunicados/{c.pk}/comentarios/', {'texto': ''})
    t('comentário vazio: 400 da web', r.status_code == 400)
    r = post(ca, f'{N}/comunicados/{c.pk}/comentarios/', {'texto': 'ZZ entendi'})
    t('destinatária comenta', r.status_code == 201 and r.json()['resultados'][-1]['texto'] == 'ZZ entendi')
    cm = CommunicationComment.objects.get(communication=c, user=ana)
    t('outro PADRÃO não apaga o comentário dela', post(cb, f'{N}/comunicados/comentario/{cm.pk}/apagar/').status_code in (403, 404))
    t('a autora apaga', post(ca, f'{N}/comunicados/comentario/{cm.pk}/apagar/').status_code == 200
      and not CommunicationComment.objects.filter(pk=cm.pk).exists())
    t('lista vazia de novo', ca.get(f'{N}/comunicados/{c.pk}/comentarios/').json()['resultados'] == [])

    print('\n== EXCLUIR ==')
    t('destinatário não exclui', post(ca, f'{N}/comunicados/{c2.pk}/excluir/').status_code == 404)
    t('quem enviou exclui', post(cg, f'{N}/comunicados/{c2.pk}/excluir/').status_code == 200
      and not Communication.objects.filter(pk=c2.pk).exists())

    print('\n== RECONHECIMENTO ==')
    d = ca.get(f'{N}/reconhecimentos/destinos/', {'busca': 'ZZComBeto'}).json()
    t('busca de pessoas (sem a própria)', [p['id'] for p in d['pessoas']] == [beto.pk], d)
    t('busca não traz a própria pessoa', ca.get(f'{N}/reconhecimentos/destinos/', {'busca': 'ZZComAna'}).json()['pessoas'] == [])
    r = post(ca, f'{N}/reconhecimentos/criar/', {'tipo': 'pessoa', 'alvo': ana.pk, 'estrelas': 5, 'comentario': 'eu'})
    t('elogiar a si mesmo: 400 da web', r.status_code == 400 and 'si mesmo' in r.json()['erro'], r.content[:200])
    r = post(ca, f'{N}/reconhecimentos/criar/', {'tipo': 'pessoa', 'alvo': beto.pk, 'estrelas': 9, 'comentario': 'x'})
    t('estrelas fora de 1-5: 400', r.status_code == 400)
    r = post(ca, f'{N}/reconhecimentos/criar/', {'tipo': 'pessoa', 'alvo': beto.pk, 'estrelas': 5, 'comentario': ''})
    t('sem comentário: 400', r.status_code == 400)
    r = post(ca, f'{N}/reconhecimentos/criar/', {'tipo': 'pessoa', 'alvo': beto.pk, 'estrelas': 5, 'comentario': 'ZZ valeu!'})
    t('reconhece uma pessoa', r.status_code == 201 and r.json()['reconhecimento']['para_pessoa']['id'] == beto.pk
      and Compliment.objects.filter(from_user=ana, to_user=beto, rating=5).exists(), r.content[:300])
    r = post(ca, f'{N}/reconhecimentos/criar/', {'tipo': 'setor', 'alvo': setor.pk, 'estrelas': 4, 'comentario': 'ZZ time'})
    t('reconhece um setor', r.status_code == 201 and r.json()['reconhecimento']['para_setor'] == setor.name)
    r = post(ca, f'{N}/reconhecimentos/criar/', {'tipo': 'pessoa', 'alvo': 999999999, 'estrelas': 4, 'comentario': 'x'})
    t('pessoa que não existe: 400', r.status_code == 400)
    j = cb.get(f'{BASE}/reconhecimentos/', {'ver': 'para_mim'}).json()
    t('aparece no mural de quem recebeu', any(x['comentario'] == 'ZZ valeu!' for x in j['resultados']))
finally:
    whatsapp.stop()
    for s in saidas:
        try:
            s.stop()
        except RuntimeError:
            pass
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
