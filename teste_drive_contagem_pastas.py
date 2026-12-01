"""Drive: cada pasta da grade mostra quantos arquivos e subpastas tem (ou "vazia").

Pedido (01/12/2026): "em cada pasta da listagem, mostre quantos arquivos e quantas
subpastas ela tem, ou 'vazia' quando não tiver nada" — sem pesar a tela.

O que este teste cobre:

- a página da pasta NÃO vai ao Google para contar: mostra o que o cache já sabe e
  marca o resto para a tela pedir depois (data-dv-contar);
- drive:contagem_pastas conta várias pastas num lote só (um `batch`, nunca um
  pedido por pasta) e a segunda vez sai do cache, sem Google;
- a listagem guardada da pasta (aberta há pouco) também serve de contagem;
- enviar dentro de uma pasta aposenta a contagem dela (versão da listagem);
- só conta pasta que está mesmo dentro da pasta aberta, e só para quem vê a pasta;
- o texto: singular/plural, "vazia" e "1.000+ itens".

Google Drive é um dublê em memória. Cache LocMem. Transação desfeita no fim.
"""
import json
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-dv-cont'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-dv-cont-2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.test import Client

from drive import gdrive
from drive.models import DriveConfig, DrivePermission, SectorDriveMapping
from drive.templatetags.drive_extras import texto_contagem
from users.models import Sector

User = get_user_model()
FOLDER = gdrive.FOLDER_MIME
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


class DriveFalso:
    """Guarda os itens e conta o que o portal pede: listagens soltas, lotes e pedidos dentro do lote."""

    def __init__(self):
        self.itens = {}
        self.listagens, self.lotes, self.no_lote = [], 0, []

    def add(self, id_, nome, mime, pai):
        self.itens[id_] = dict(id=id_, name=nome, mimeType=mime, parents=[pai] if pai else [],
                               trashed=False, size='10', modifiedTime='2026-12-01T10:00:00Z')

    def filhos(self, folder_id):
        return [dict(i) for i in self.itens.values() if folder_id in i['parents'] and not i['trashed']]

    def obter(self, file_id, fields=None):
        if file_id not in self.itens:
            raise gdrive.DriveError('404')
        return dict(self.itens[file_id])

    def listar(self, folder_id, page_token=None, page_size=100, trashed=False,
               apenas_pastas=False, order='folder,name'):
        self.listagens.append(folder_id)
        return self.filhos(folder_id), None

    def enviar(self, nome, mimetype, stream, parent_id):
        self.add(f'ENV{len(self.itens)}', nome, mimetype or 'application/pdf', parent_id)
        gdrive.esquecer(parent_id)
        return dict(self.itens[f'ENV{len(self.itens) - 1}'])

    def id_da_raiz(self):
        return 'RAIZ'

    # O `service()` do Google, só com o que a contagem em lote usa.
    def service(self):
        falso = self

        class Pedido(dict):
            pass

        class Arquivos:
            def list(self, **kw):
                return Pedido(kw)

        class Lote:
            def __init__(self, callback):
                self.callback, self.pedidos = callback, []

            def add(self, pedido, request_id=None):
                self.pedidos.append((request_id, pedido))

            def execute(self):
                falso.lotes += 1
                for rid, pedido in self.pedidos:
                    falso.no_lote.append(rid)
                    pai = pedido['q'].split("'")[1]
                    filhos = falso.filhos(pai)
                    tam = pedido['pageSize']
                    resp = {'files': [{'mimeType': f['mimeType']} for f in filhos[:tam]]}
                    if len(filhos) > tam:
                        resp['nextPageToken'] = 'mais'
                    self.callback(rid, resp, None)

        class Servico:
            def files(self):
                return Arquivos()

            def new_batch_http_request(self, callback=None):
                return Lote(callback)

        return Servico()


falso = DriveFalso()
falso.add('RAIZ', 'Meu Drive', FOLDER, None)
falso.add('SETOR', 'ZZ Comercial', FOLDER, 'RAIZ')
falso.add('CONTRATOS', 'Contratos', FOLDER, 'SETOR')       # 2 arquivos + 1 subpasta
falso.add('ASSINADOS', 'Assinados', FOLDER, 'CONTRATOS')
falso.add('A1', 'contrato.pdf', 'application/pdf', 'CONTRATOS')
falso.add('A2', 'aditivo.pdf', 'application/pdf', 'CONTRATOS')
falso.add('VAZIA', 'Vazia', FOLDER, 'SETOR')               # nada
falso.add('UMA', 'Só uma', FOLDER, 'SETOR')                # 1 arquivo
falso.add('U1', 'um.pdf', 'application/pdf', 'UMA')
falso.add('SUBS', 'Só pastas', FOLDER, 'SETOR')            # 2 subpastas
falso.add('S1', 'S1', FOLDER, 'SUBS')
falso.add('S2', 'S2', FOLDER, 'SUBS')
falso.add('GRANDE', 'Grande', FOLDER, 'SETOR')             # 1.005 arquivos: passa da página
for n in range(1005):
    falso.add(f'G{n}', f'g{n}.pdf', 'application/pdf', 'GRANDE')
falso.add('B1', 'solto.pdf', 'application/pdf', 'SETOR')
falso.add('FORA', 'Outro setor', FOLDER, 'RAIZ')
falso.add('F1', 'sigiloso.pdf', 'application/pdf', 'FORA')

FALSOS = {n: getattr(falso, n) for n in ('obter', 'listar', 'enviar', 'id_da_raiz', 'service')}
PASTAS_DO_SETOR = ['CONTRATOS', 'VAZIA', 'UMA', 'SUBS', 'GRANDE']

print('== O TEXTO ==')
t('plural e singular', texto_contagem({'arquivos': 2, 'pastas': 1}) == '2 arquivos · 1 subpasta',
  texto_contagem({'arquivos': 2, 'pastas': 1}))
t('só um arquivo', texto_contagem({'arquivos': 1, 'pastas': 0}) == '1 arquivo')
t('só subpastas', texto_contagem({'arquivos': 0, 'pastas': 3}) == '3 subpastas')
t('sem nada = "vazia"', texto_contagem({'arquivos': 0, 'pastas': 0}) == 'vazia')
t('passou da página = "1.000+ itens"', texto_contagem({'arquivos': 990, 'pastas': 10, 'mais': True}) == '1.000+ itens',
  texto_contagem({'arquivos': 990, 'pastas': 10, 'mais': True}))
t('sem contagem = nada', texto_contagem(None) == '')

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Setor da Contagem')
    outro = Sector.objects.create(name='ZZ Setor de fora (contagem)')
    ana = User.objects.create_user(
        username='zzc.ana', email='zzc.ana@exemplo-teste.local', password='S3nha!teste',
        first_name='ZZC', last_name='Ana', sector=setor)
    estranho = User.objects.create_user(
        username='zzc.estranho', email='zzc.estranho@exemplo-teste.local', password='S3nha!teste',
        first_name='ZZC', last_name='Estranho', sector=outro)
    cfg = DriveConfig.get(); cfg.ativo = True; cfg.save()
    mapa = SectorDriveMapping.objects.create(sector=setor, folder_id='SETOR', folder_name='ZZ Comercial')
    SectorDriveMapping.objects.create(sector=outro, folder_id='FORA', folder_name='Outro setor')
    DrivePermission.objects.create(mapping=mapa, alvo='USER', target_user=ana, nivel='UPLOAD')

    c = Client(); c.force_login(ana)
    ce = Client(); ce.force_login(estranho)
    raiz = f'/drive/s/{setor.id}/'

    def contar(cliente, pasta, ids):
        r = cliente.get('/drive/contagem/', {'pasta': pasta, 'id': ids})
        try:
            return r.status_code, json.loads(r.content)
        except Exception:
            return r.status_code, {}

    with mock.patch.multiple(gdrive, **FALSOS):
        print('\n== A PÁGINA NÃO VAI AO GOOGLE PARA CONTAR ==')
        cache.clear()
        falso.listagens.clear(); falso.lotes = 0; falso.no_lote.clear()
        html = c.get(raiz).content.decode()
        t('a pasta abre com as subpastas', 'Contratos' in html and 'Grande' in html)
        t('só a listagem da pasta aberta foi pedida (nenhuma por subpasta)', falso.listagens == ['SETOR'],
          falso.listagens)
        t('e nenhum lote de contagem', falso.lotes == 0, falso.lotes)
        t('cada pasta fica marcada para a tela pedir a contagem',
          all(f'data-dv-contar="{p}"' in html for p in PASTAS_DO_SETOR))
        t('e arquivo não ganha contagem', 'data-dv-contar="B1"' not in html)
        t('a tela pede as contagens num pedido só', 'dvContarPastas' in html and '/drive/contagem/' in html)

        print('\n== A CONTAGEM VAI NUM LOTE SÓ ==')
        falso.listagens.clear(); falso.lotes = 0; falso.no_lote.clear()
        status, dado = contar(c, 'SETOR', PASTAS_DO_SETOR)
        cont = dado.get('contagens', {})
        t('responde', status == 200 and dado.get('ok'), (status, dado))
        t('Contratos: 2 arquivos · 1 subpasta', cont.get('CONTRATOS', {}).get('texto') == '2 arquivos · 1 subpasta',
          cont.get('CONTRATOS'))
        t('Vazia: "vazia"', cont.get('VAZIA', {}).get('texto') == 'vazia', cont.get('VAZIA'))
        t('Só uma: 1 arquivo', cont.get('UMA', {}).get('texto') == '1 arquivo', cont.get('UMA'))
        t('Só pastas: 2 subpastas', cont.get('SUBS', {}).get('texto') == '2 subpastas', cont.get('SUBS'))
        t('Grande: passa de uma página → "1.000+ itens"', cont.get('GRANDE', {}).get('texto') == '1.000+ itens',
          cont.get('GRANDE'))
        t('as 5 pastas foram num lote só', falso.lotes == 1 and sorted(falso.no_lote) == sorted(PASTAS_DO_SETOR),
          (falso.lotes, falso.no_lote))
        t('sem nenhuma listagem solta', falso.listagens == [], falso.listagens)

        falso.lotes = 0; falso.no_lote.clear()
        status, dado = contar(c, 'SETOR', PASTAS_DO_SETOR)
        t('a segunda vez sai do cache (nenhuma ida ao Google)', falso.lotes == 0 and falso.listagens == []
          and len(dado.get('contagens', {})) == 5, (falso.lotes, falso.listagens))
        html = c.get(raiz).content.decode()
        t('e a página já vem com a contagem escrita', '2 arquivos · 1 subpasta' in html and 'data-pronta="1"' in html)
        t('a vazia vem marcada em itálico', 'dv-contagem dv-vazia' in html)

        print('\n== ENVIAR DENTRO DA PASTA ATUALIZA A CONTA ==')
        falso.enviar('novo.pdf', 'application/pdf', None, 'VAZIA')
        falso.listagens.clear(); falso.lotes = 0
        status, dado = contar(c, 'SETOR', ['VAZIA', 'UMA'])
        t('a pasta que recebeu o arquivo deixou de ser "vazia"',
          dado.get('contagens', {}).get('VAZIA', {}).get('texto') == '1 arquivo', dado.get('contagens'))
        t('poucas pastas vão uma a uma, pela listagem (sem lote)', falso.listagens == ['VAZIA'] and falso.lotes == 0,
          (falso.listagens, falso.lotes))

        print('\n== A LISTAGEM GUARDADA TAMBÉM CONTA ==')
        cache.clear()
        falso.listagens.clear(); falso.lotes = 0
        # Abrir a pasta guarda a 1ª página dela (o dublê troca `listar` inteiro, então a chave é gravada
        # aqui como o `listar` de verdade grava).
        cache.set(gdrive._chave_lista('CONTRATOS', 'folder,name', 60, False, False),
                  (falso.filhos('CONTRATOS'), None), 60)
        falso.listagens.clear()
        t('quem acabou de abrir a pasta já tem a contagem dela sem pedir nada',
          gdrive.contagens(['CONTRATOS'], so_cache=True).get('CONTRATOS') == {'arquivos': 2, 'pastas': 1, 'mais': False},
          gdrive.contagens(['CONTRATOS'], so_cache=True))
        t('so_cache não pede nada ao Google', falso.listagens == [] and falso.lotes == 0)

        print('\n== QUEM PODE E O QUE ENTRA ==')
        status, dado = contar(c, 'SETOR', ['CONTRATOS', 'FORA', 'ASSINADOS'])
        t('pasta de fora da pasta aberta não é contada (nem dá erro)',
          status == 200 and set(dado.get('contagens', {})) == {'CONTRATOS'}, dado)
        status, dado = contar(ce, 'SETOR', ['CONTRATOS'])
        t('quem não vê a pasta não recebe contagem', status == 403 and not dado.get('contagens'), (status, dado))
        status, dado = contar(c, "SETOR' or '1", ['CONTRATOS'])
        t('id fora do formato é recusado', status == 400, status)
        status, dado = contar(c, 'SETOR', [])
        t('sem ids, resposta vazia', status == 200 and dado.get('contagens') == {}, dado)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado; nada saiu para o Google.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
