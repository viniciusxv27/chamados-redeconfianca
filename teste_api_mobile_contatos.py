"""API do app — Contatos do ADM (/contatos/ da web, módulo ``contatos`` do app).

- Quem só consulta: vê Supervisão separada e os setores, sem quem saiu da empresa, sem dados de edição e sem
  o telefone/e-mail do cadastro; qualquer gravação dá 403 e nada muda.
- Gestor (liberado pelo SUPERADMIN pela própria API): cria, edita, ordena, exclui contatos e setores pelas
  views da web; não mexe na lista de gestores.
Cache em LocMem, tudo numa transação desfeita (o banco é o de produção).
"""
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-contatos-{n}'} for n in _cfg.CACHES}
django.setup()

from unittest import mock  # noqa: E402

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import clear_url_caches, include, path  # noqa: E402

import api_mobile.modulos as modulos  # noqa: E402
import api_mobile.urls as urls_app  # noqa: E402
from contatos_adm.models import Contato, GestorContatos, SetorContato  # noqa: E402
from users.models import Sector  # noqa: E402

# Enquanto o módulo não estiver registrado em CHAVES e no urls.py, o teste o pendura sozinho.
if 'contatos' not in modulos.CHAVES:
    modulos.CHAVES.append('contatos')
if not any('contatos' in str(getattr(p, 'pattern', '')) for p in urls_app.urlpatterns):
    urls_app.urlpatterns.append(path('m/contatos/', include('api_mobile.modulos.contatos')))
    clear_url_caches()

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/contatos'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def todos(j):
    return j['supervisao'] + [c for s in j['setores'] for c in s['contatos']]


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch('api_mobile.push._enfileirar'):
        setor_portal = Sector.objects.create(name='ZZ Setor Contatos App')

        def novo(apelido, hierarquia='PADRAO', **kw):
            return User.objects.create_user(
                username=f'zzcon.{apelido}', email=f'zzcon.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZCon{apelido.title()}', last_name='Teste', sector=setor_portal, hierarchy=hierarquia, **kw)

        comum, gestor, chefe = novo('comum'), novo('gestor'), novo('chefe', 'SUPERADMIN')
        ligado = novo('ligado', phone='27988887777')
        saiu = novo('saiu')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        ccomum, cgestor, cchefe = (entrar(u) for u in (comum, gestor, chefe))
        saiu.is_active = False
        saiu.save(update_fields=['is_active'])

        s1 = SetorContato.objects.create(nome='ZZ Setor Um', cor='green', icone='fa-coins', ordem=900)
        s2 = SetorContato.objects.create(nome='ZZ Setor Dois', cor='red', icone='fa-truck', ordem=901)
        sup = Contato.objects.create(nome='ZZ Supervisora', cargo='Supervisora', setor=s1, supervisor=True,
                                     telefone='27999990000', email='zz.sup@exemplo-teste.local')
        sup.lidera.set([s1, s2])
        pessoa = Contato.objects.create(nome='ZZ Pessoa Ligada', cargo='Auxiliar', setor=s1, user=ligado,
                                        responsabilidades='Férias\nPonto')
        sumida = Contato.objects.create(nome='ZZ Saiu Da Empresa', setor=s2, user=saiu)

        print('== QUEM SÓ CONSULTA ==')
        j = ccomum.get(f'{BASE}/modulos/').json()
        chaves = [m['chave'] for m in j]
        t('módulo aparece para quem é comum', 'contatos' in chaves, j)
        r = ccomum.get(f'{M}/')
        j = r.json()
        t('lista: 200, não edita', r.status_code == 200 and j['editor'] is False and j['superadmin'] is False, r.content[:300])
        nomes_sup = [c['nome'] for c in j['supervisao']]
        t('supervisora no tópico Supervisão, fora do setor', 'ZZ Supervisora' in nomes_sup
          and all(c['nome'] != 'ZZ Supervisora' for s in j['setores'] for c in s['contatos']))
        um = next((s for s in j['setores'] if s['id'] == s1.id), None)
        t('setor com cor em hex, ícone do app e quem responde por ele', um and um['cor'] == '#16A34A'
          and um['icone'] == 'cash-outline' and [c['nome'] for c in um['chefia']] == ['ZZ Supervisora'], um)
        lista = {c['nome']: c for c in todos(j)}
        t('quem saiu da empresa some', 'ZZ Saiu Da Empresa' not in lista)
        p = lista.get('ZZ Pessoa Ligada') or {}
        t('itens e busca sem acento', p.get('itens') == ['Férias', 'Ponto'] and 'ferias' in p.get('busca', ''), p)
        t('telefone do cadastro não vai para o contato', p.get('telefone') is None and p.get('whatsapp') is None
          and p.get('email') is None and '988887777' not in r.content.decode() and 'zzcon.ligado@' not in r.content.decode(), p)
        s = lista.get('ZZ Supervisora') or {}
        t('o que o contato publica vai (WhatsApp com 55, e-mail)', s.get('whatsapp') == '5527999990000'
          and s.get('telefone') == '(27) 99999-0000' and s.get('ligar') == '27999990000'
          and s.get('email') == 'zz.sup@exemplo-teste.local', s)
        t('sem dados de edição', 'user' not in p and 'saiu' not in p and 'cores' not in j)

        print('\n== EDIÇÃO NEGADA ==')
        antes = Contato.objects.count()
        r = ccomum.post(f'{M}/salvar/', {'nome': 'ZZ Intruso', 'setor': s1.id}, content_type='application/json')
        t('salvar: 403 com a mensagem da web', r.status_code == 403 and 'permissão' in r.json()['erro'], r.content)
        t('nada criado', Contato.objects.count() == antes)
        t('excluir: 403', ccomum.post(f'{M}/{pessoa.id}/excluir/').status_code == 403 and Contato.objects.filter(pk=pessoa.id).exists())
        t('ordem: 403', ccomum.post(f'{M}/ordem/', {'ids': [pessoa.id]}, content_type='application/json').status_code == 403)
        t('setor: 403', ccomum.post(f'{M}/setores/salvar/', {'nome': 'ZZ X'}, content_type='application/json').status_code == 403)
        t('pessoas: 403', ccomum.get(f'{M}/pessoas/', {'q': 'zzcon'}).status_code == 403)
        t('gestores: 403', ccomum.get(f'{M}/gestores/').status_code == 403)
        t('gestor ainda não liberado: 403', cgestor.post(f'{M}/salvar/', {'nome': 'ZZ X', 'setor': s1.id},
                                                          content_type='application/json').status_code == 403)
        t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))

        print('\n== SUPERADMIN LIBERA O GESTOR ==')
        r = cchefe.get(f'{M}/pessoas/', {'q': 'ZZConLigado'})
        j = r.json()
        t('busca do cadastro sem telefone', r.status_code == 200 and j['resultados']
          and j['resultados'][0]['id'] == ligado.id and 'telefone' not in j['resultados'][0], j)
        r = cchefe.post(f'{M}/gestores/', {'user': gestor.id}, content_type='application/json')
        t('gestor liberado', r.status_code == 200 and any(g['user'] == gestor.id for g in r.json()['gestores'])
          and GestorContatos.objects.filter(user=gestor, liberado_por=chefe).exists(), r.content[:300])
        r = cchefe.post(f'{M}/gestores/', {'user': chefe.id}, content_type='application/json')
        t('SUPERADMIN não vira gestor: 400 com a mensagem da web', r.status_code == 400 and 'SUPERADMIN' in r.json()['erro'])

        print('\n== GESTOR EDITA ==')
        j = cgestor.get(f'{M}/').json()
        t('gestor edita, não é SUPERADMIN, recebe cores e ícones', j['editor'] is True and j['superadmin'] is False
          and len(j['cores']) == 10 and {'chave': 'fa-truck', 'icone': 'bus-outline'} in j['icones'])
        lista = {c['nome']: c for c in todos(j)}
        t('quem saiu aparece para quem edita, marcado', lista.get('ZZ Saiu Da Empresa', {}).get('saiu') is True)
        t('contato ligado traz o cadastro', lista['ZZ Pessoa Ligada']['user'] == ligado.id)
        t('gestor não mexe nos gestores', cgestor.get(f'{M}/gestores/').status_code == 403
          and cgestor.post(f'{M}/gestores/', {'user': comum.id}, content_type='application/json').status_code == 403)

        r = cgestor.post(f'{M}/salvar/', {'nome': 'ZZ Novo Contato', 'setor': s2.id, 'telefone': '123'},
                         content_type='application/json')
        t('telefone inválido: 400 com a mensagem da web', r.status_code == 400 and 'DDD' in r.json()['erro'], r.content)
        r = cgestor.post(f'{M}/salvar/', {
            'nome': '  ZZ   Novo Contato ', 'cargo': 'Analista', 'setor': s2.id, 'regiao': 'ES',
            'responsabilidades': 'Fibra\n\nContas a pagar', 'telefone': '(27) 3333-4444', 'email': 'ZZ.Novo@Exemplo-Teste.local',
            'user': comum.id, 'supervisor': False, 'lidera': [s1.id]}, content_type='application/json')
        j = r.json()
        novo_c = Contato.objects.filter(nome='ZZ Novo Contato').first()
        t('criou pela view da web', r.status_code == 200 and novo_c and j.get('id') == novo_c.id
          and novo_c.telefone == '2733334444' and novo_c.email == 'zz.novo@exemplo-teste.local'
          and novo_c.user_id == comum.id and novo_c.atualizado_por_id == gestor.id
          and list(novo_c.lidera.values_list('id', flat=True)) == [s1.id], r.content[:300])
        t('resposta traz a lista nova', any(c['id'] == novo_c.id for c in todos(j)))
        r = cgestor.post(f'{M}/salvar/', {'pk': novo_c.id, 'nome': 'ZZ Novo Contato', 'setor': s2.id,
                                         'supervisor': True, 'lidera': []}, content_type='application/json')
        novo_c.refresh_from_db()
        t('editou: vira supervisor, sem telefone, sem cadastro', r.status_code == 200 and novo_c.supervisor
          and novo_c.telefone == '' and novo_c.user_id is None and any(c['id'] == novo_c.id for c in r.json()['supervisao']))
        r = cgestor.post(f'{M}/ordem/', {'ids': [sumida.id, pessoa.id], 'setor': s2.id}, content_type='application/json')
        pessoa.refresh_from_db()
        sumida.refresh_from_db()
        t('ordem com setor: muda a ordem e o setor', r.status_code == 200 and pessoa.setor_id == s2.id
          and (sumida.ordem, pessoa.ordem) == (0, 1), r.content[:200])
        r = cgestor.post(f'{M}/setores/salvar/', {'nome': 'ZZ Setor Três', 'cor': 'purple', 'icone': 'fa-laptop'},
                         content_type='application/json')
        s3 = SetorContato.objects.filter(nome='ZZ Setor Três').first()
        t('setor criado', r.status_code == 200 and s3 and s3.cor == 'purple' and s3.icone == 'fa-laptop')
        r = cgestor.post(f'{M}/setores/salvar/', {'nome': 'zz setor tres'}, content_type='application/json')
        t('setor repetido: 400', r.status_code == 400 and 'Já existe' in r.json()['erro'])
        r = cgestor.post(f'{M}/setores/ordem/', {'ids': [s3.id, s2.id, s1.id]}, content_type='application/json')
        t('ordem dos setores', r.status_code == 200 and SetorContato.objects.get(pk=s3.id).ordem == 0)
        r = cgestor.post(f'{M}/setores/{s2.id}/excluir/')
        t('setor com gente não sai: 400', r.status_code == 400 and 'Mude as pessoas' in r.json()['erro'])
        r = cgestor.post(f'{M}/setores/{s3.id}/excluir/')
        t('setor vazio excluído', r.status_code == 200 and not SetorContato.objects.filter(pk=s3.id).exists())
        r = cgestor.post(f'{M}/{novo_c.id}/excluir/')
        t('contato excluído', r.status_code == 200 and not Contato.objects.filter(pk=novo_c.id).exists())
        t('excluir de novo: 404', cgestor.post(f'{M}/{novo_c.id}/excluir/').status_code == 404)

        print('\n== GESTORES ==')
        g = GestorContatos.objects.get(user=gestor)
        r = cchefe.post(f'{M}/gestores/{g.id}/remover/')
        t('SUPERADMIN remove o gestor', r.status_code == 200 and not GestorContatos.objects.filter(pk=g.id).exists())
        t('gestor removido volta a só consultar', cgestor.get(f'{M}/').json()['editor'] is False)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
