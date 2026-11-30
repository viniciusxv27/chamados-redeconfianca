"""API do app — Perfil e conta (30/11/2026): dados, foto, senha, tema, notificações, popup de experiência.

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

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-perfil-{n}'} for n in _cfg.CACHES}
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
saidas = [
    mock.patch('api_mobile.push._enfileirar'),
    mock.patch('requests.sessions.Session.request', return_value=_RespostaFalsa()),
    mock.patch.object(User._meta.get_field('profile_picture'), 'storage', memoria),
]
marcador = transaction.atomic()
marcador.__enter__()
try:
    for s in saidas:
        s.start()
    setor = Sector.objects.create(name='ZZ Perfil Setor')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzper.{apelido}', email=f'zzper.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZPer{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia,
            phone='27900000000', job_title='Consultor')

    ana, beto = novo('ana'), novo('beto')

    def entrar(u, senha='S3nha!teste'):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': senha, 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}") if r.status_code == 200 else None

    ca = entrar(ana)

    def post(url, corpo=None):
        return ca.post(url, corpo or {}, content_type='application/json')

    print('== DADOS ==')
    j = ca.get(f'{N}/perfil/').json()
    t('perfil: editáveis, cadastro e preferências', j['editaveis']['telefone'] == '27900000000'
      and j['cadastro']['cargo'] == 'Consultor' and len(j['notificacoes']['canais']) == 3
      and len(j['notificacoes']['tipos']) == 5 and j['url_configuracoes'] == '/users/settings/', j)
    r = post(f'{N}/perfil/', {'telefone': '27911112222', 'blusa': 'GG', 'disc': 'DISCXX'})
    ana.refresh_from_db()
    t('salva telefone/uniforme; DISC cortado em 5; nome e e-mail ficam', r.status_code == 200
      and ana.phone == '27911112222' and ana.uniform_size_shirt == 'GG' and ana.disc_profile == 'DISCX'
      and ana.first_name == 'ZZPerAna' and ana.email == 'zzper.ana@exemplo-teste.local', (r.status_code, r.content[:200]))
    r = post(f'{N}/perfil/', {'email': beto.email})
    t('e-mail de outra pessoa: 400', r.status_code == 400)

    print('\n== FOTO ==')
    r = ca.post(f'{N}/perfil/foto/', {'foto': foto()})
    ana.refresh_from_db()
    t('troca a foto', r.status_code == 200 and bool(ana.profile_picture) and r.json()['foto'], r.content[:200])
    r = ca.post(f'{N}/perfil/foto/', {'foto': SimpleUploadedFile('x.svg', b'<svg/>', content_type='image/svg+xml')})
    t('SVG recusado (regra da web)', r.status_code == 400 and 'SVG' in r.json()['erro'])
    t('sem arquivo: 400', ca.post(f'{N}/perfil/foto/', {}).status_code == 400)

    print('\n== SENHA ==')
    t('senha atual errada: 400', post(f'{N}/perfil/senha/', {'atual': 'errada', 'nova': 'NovaSenha1', 'confirmacao': 'NovaSenha1'}).json()['erro'] == 'Senha atual incorreta.')
    t('não coincide: 400', post(f'{N}/perfil/senha/', {'atual': 'S3nha!teste', 'nova': 'NovaSenha1', 'confirmacao': 'Outra111'}).status_code == 400)
    t('curta: 400', post(f'{N}/perfil/senha/', {'atual': 'S3nha!teste', 'nova': 'curta', 'confirmacao': 'curta'}).status_code == 400)
    t('igual à atual: 400', post(f'{N}/perfil/senha/', {'atual': 'S3nha!teste', 'nova': 'S3nha!teste', 'confirmacao': 'S3nha!teste'}).status_code == 400)
    r = post(f'{N}/perfil/senha/', {'atual': 'S3nha!teste', 'nova': 'NovaSenha!1', 'confirmacao': 'NovaSenha!1'})
    t('troca a senha e entra com a nova', r.status_code == 200 and entrar(ana, 'NovaSenha!1') is not None
      and entrar(ana) is None)

    print('\n== TEMA E NOTIFICAÇÕES ==')
    r = post(f'{N}/perfil/tema/', {'tema': 'dark'})
    ana.refresh_from_db()
    t('tema escuro gravado no cadastro', r.status_code == 200 and ana.theme == 'dark')
    post(f'{N}/perfil/tema/', {'tema': 'roxo'})
    ana.refresh_from_db()
    t('tema desconhecido vira claro (regra da web)', ana.theme == 'light')
    r = post(f'{N}/perfil/notificacoes/', {'email_enabled': False, 'quiet_hours_enabled': True,
                                           'quiet_hours_start': '22:00', 'quiet_hours_end': '07:00'})
    p = r.json()['notificacoes'] if r.status_code == 200 else {}
    canais = {c['chave']: c['ligado'] for c in p.get('canais', [])}
    t('desliga e-mail, mantém o resto e liga o silêncio', r.status_code == 200 and canais == {
        'in_app_enabled': True, 'push_enabled': True, 'email_enabled': False}
      and p['silencio'] == {'ligado': True, 'inicio': '22:00', 'fim': '07:00'}, (r.status_code, p))
    t('horário inválido: 400', post(f'{N}/perfil/notificacoes/', {'quiet_hours_start': '25:99'}).status_code == 400)
    with mock.patch('communications.views._ve_painel_de_experiencia', return_value=False):
        t('popup de experiência: só para quem recebe (403)', post(f'{N}/perfil/popup-experiencia/', {'ligado': False}).status_code == 403)
    with mock.patch('communications.views._ve_painel_de_experiencia', return_value=True):
        r = post(f'{N}/perfil/popup-experiencia/', {'ligado': False})
        ana.refresh_from_db()
        t('desliga o popup de experiência', r.status_code == 200 and ana.popup_janela_experiencia is False, r.content[:200])
finally:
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
