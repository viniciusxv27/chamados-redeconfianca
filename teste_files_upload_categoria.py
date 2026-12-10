"""/files/upload/ (10/12/2026): subir sem categoria ou criar a categoria na própria tela; visual da home.

Pedido: "em files/upload/?folder={id} permita subir sem categoria ou criar nessa propria tela" e
"Melhore o visual igual fizemos na home (/)" em /files/, /files/upload/ e /files/create-folder/.

Roda dentro de uma transação desfeita no fim; arquivos em memória, cache local, nenhuma notificação sai.
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings  # noqa: E402

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-files-up'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-files-up-2'},
}
django.setup()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


marcador = transaction.atomic()
marcador.__enter__()
try:
    from files.models import FileCategory, Folder, SharedFile
    SharedFile._meta.get_field('file').storage = InMemoryStorage()
    pilha = [mock.patch('files.views.create_file_notifications', lambda *a, **k: None)]
    for p in pilha:
        p.start()

    def novo(username, **kw):
        return User.objects.create_user(username=username, email=f'{username}@exemplo-teste.local',
                                        password='S3nha!teste', first_name='Zz', last_name=username, **kw)

    adm = novo('zzfu.adm', hierarchy='ADMIN')
    comum = novo('zzfu.comum', hierarchy='PADRAO')
    pasta = Folder.objects.create(name='ZZ Pasta Upload', created_by=adm)
    cat = FileCategory.objects.create(name='ZZ Contratos', folder=pasta)
    c = Client()
    c.force_login(adm)

    def arquivo(nome='zz.pdf'):
        return SimpleUploadedFile(nome, b'%PDF-1.4 zz', content_type='application/pdf')

    print('== Tela de envio ==')
    r = c.get(f'/files/upload/?folder={pasta.id}')
    html = r.content.decode()
    t('abre a tela de envio na pasta', r.status_code == 200)
    t('visual da home (topo em degradê e animações)', 'rc-hero' in html and 'rc-sobe' in html)
    t('categoria não é obrigatória: "Sem categoria" já vem marcada',
      'value="" checked' in html.replace('  ', ' ') and 'Sem categoria' in html, html[:0])
    t('dá para criar a categoria ali mesmo', 'name="nova_categoria"' in html and '+ Nova categoria' in html.replace('<i class="fas fa-plus"></i> ', '+ '))
    t('a categoria da pasta aparece como opção', f'value="{cat.id}"' in html and 'ZZ Contratos' in html)

    print('== Subir sem categoria ==')
    r = c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ sem cat', 'category': '', 'visibility': 'ALL',
                                  'files': arquivo()})
    sf = SharedFile.objects.filter(title='ZZ sem cat').select_related('category').first()
    t('sobe sem categoria e volta para a pasta', r.status_code == 302 and sf is not None
      and r['Location'].endswith(f'?folder={pasta.id}'), getattr(r, 'status_code', None))
    t('vai para a "Sem categoria" da própria pasta', sf and sf.category.name == 'Sem categoria'
      and sf.category.folder_id == pasta.id)
    c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ sem cat 2', 'visibility': 'ALL', 'files': arquivo()})
    t('a segunda reaproveita a mesma "Sem categoria"',
      FileCategory.objects.filter(folder=pasta, name='Sem categoria', excluido_em__isnull=True).count() == 1)
    lista = c.get(f'/files/?folder={pasta.id}').content.decode()
    t('o arquivo sem categoria aparece na pasta', 'ZZ sem cat' in lista)
    r = c.post('/files/upload/', {'title': 'ZZ raiz', 'visibility': 'ALL', 'files': arquivo()})
    sf = SharedFile.objects.filter(title='ZZ raiz').select_related('category').first()
    t('na raiz também sobe sem categoria', sf and sf.category.folder_id is None and sf.category.name == 'Sem categoria')

    print('== Criar categoria na tela ==')
    r = c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ nova cat', 'category': 'nova',
                                  'nova_categoria': '  ZZ Notas Fiscais ', 'visibility': 'ALL', 'files': arquivo()})
    sf = SharedFile.objects.filter(title='ZZ nova cat').select_related('category').first()
    t('cria a categoria na pasta e sobe nela', r.status_code == 302 and sf and sf.category.name == 'ZZ Notas Fiscais'
      and sf.category.folder_id == pasta.id)
    c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ nova cat 2', 'category': 'nova',
                              'nova_categoria': 'zz notas fiscais', 'visibility': 'ALL', 'files': arquivo()})
    t('mesmo nome (sem diferença de maiúscula) reaproveita a categoria',
      FileCategory.objects.filter(folder=pasta, name__iexact='ZZ Notas Fiscais').count() == 1)
    r = c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ sem nome', 'category': 'nova',
                                  'nova_categoria': '  ', 'visibility': 'ALL', 'files': arquivo()})
    t('"Nova categoria" sem nome avisa e não sobe', r.status_code == 200
      and not SharedFile.objects.filter(title='ZZ sem nome').exists() and 'nome da nova categoria' in r.content.decode())
    r = c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ cat existente', 'category': str(cat.id),
                                  'visibility': 'ALL', 'files': arquivo()})
    t('categoria existente continua funcionando',
      SharedFile.objects.filter(title='ZZ cat existente', category=cat).exists())

    print('== Visibilidade e acesso ==')
    r = c.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ sem vis', 'files': arquivo()})
    t('sem escolher quem vê, vale "Todos"', SharedFile.objects.filter(title='ZZ sem vis', visibility='ALL').exists())
    cc = Client()
    cc.force_login(comum)
    r = cc.post('/files/upload/', {'folder': pasta.id, 'title': 'ZZ comum', 'category': 'nova',
                                   'nova_categoria': 'ZZ Hack', 'visibility': 'ALL', 'files': arquivo()})
    t('quem não envia arquivos não cria categoria nem sobe', not FileCategory.objects.filter(name='ZZ Hack').exists()
      and not SharedFile.objects.filter(title='ZZ comum').exists())

    print('== Visual da home nas outras telas ==')
    html = c.get(f'/files/create-folder/?parent={pasta.id}').content.decode()
    t('nova pasta com o visual da home e a pasta-mãe', 'rc-hero' in html and 'ZZ Pasta Upload' in html)
    html = c.get('/files/').content.decode()
    t('lista de arquivos com o visual da home', 'rc-hero' in html and 'rc-sobe' in html)
finally:
    for p in pilha if 'pilha' in dir() else []:
        p.stop()
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
