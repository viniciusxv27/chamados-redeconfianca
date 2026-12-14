"""API do app — Gestão de usuários (30/11/2026): edição rápida (lotação/situação), grupos da pessoa, senha e foto
de outra pessoa, pré-cadastro (criar, link, aprovar, reprovar) e grupos de comunicação (criar, membros, excluir).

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

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-usuarios-gestao-{n}'} for n in _cfg.CACHES}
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
    mock.patch('core.zapi.send_whatsapp_message', return_value=None),
    mock.patch('acess.servicos.entrar_no_fluxo', return_value=None),
    mock.patch.object(User._meta.get_field('profile_picture'), 'storage', memoria),
]
M = f'{BASE}/m/usuarios'
marcador = transaction.atomic()
marcador.__enter__()
try:
    for s in saidas:
        s.start()
    s1 = Sector.objects.create(name='ZZ UG Loja')
    s2 = Sector.objects.create(name='ZZ UG Escritorio')

    def novo(apelido, hierarquia='PADRAO', **kw):
        return User.objects.create_user(
            username=f'zzug.{apelido}', email=f'zzug.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZUg{apelido.title()}', last_name='Teste', sector=s1, hierarchy=hierarquia, **kw)

    alvo = novo('alvo', cpf='52998224725')
    adm = novo('adm', 'ADMIN')
    sup = novo('sup', 'SUPERVISOR')
    chefe = novo('chefe', 'SUPERADMIN')
    outro_chefe = novo('outrochefe', 'SUPERADMIN')

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    cadm, csup, cchefe, calvo = (entrar(u) for u in (adm, sup, chefe, alvo))

    def post(c, url, corpo=None):
        return c.post(url, corpo or {}, content_type='application/json')

    print('== PORTA ==')
    t('PADRÃO não entra no módulo: 403', calvo.get(f'{M}/gestao/').status_code == 403)
    g = csup.get(f'{M}/gestao/').json()
    t('supervisor: gere usuários, mas não edita cadastro', g['pre_cadastro'] and not g['editar'] and g['grupos']
      and len(g['no_portal']) > 5, g)

    print('\n== EDIÇÃO RÁPIDA ==')
    e = csup.get(f'{M}/{alvo.pk}/edicao/').json()
    t('supervisor vê a edição travada com o motivo', e['pode_editar'] is False and 'SUPERADMIN' in e['motivo'])
    t('supervisor não grava: 403', post(csup, f'{M}/{alvo.pk}/editar/', {'cargo': 'X'}).status_code == 403)
    e = cadm.get(f'{M}/{alvo.pk}/edicao/').json()
    t('ADMIN (Administração) edita; hierarquias só até a dele', e['pode_editar']
      and 'SUPERADMIN' not in [h['valor'] for h in e['opcoes']['hierarquias']], e['opcoes']['hierarquias'])
    t('não edita quem está acima (SUPERADMIN): 403', post(cadm, f'{M}/{chefe.pk}/editar/', {'cargo': 'x'}).status_code == 403)
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'hierarquia': 'SUPERADMIN'})
    t('não promove acima da própria: 400', r.status_code == 400 and 'hierarquia' in r.json()['erro'])
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'email': adm.email})
    t('e-mail de outra pessoa: 400', r.status_code == 400)
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'cargo': '  CONSULTOR   ZZ ', 'setor': s2.pk, 'setores': [s1.pk, s2.pk],
                                             'telefone': '27988887777'})
    alvo.refresh_from_db()
    t('muda cargo (espaços limpos), setor, setores e telefone; CPF fica', r.status_code == 200 and alvo.job_title == 'CONSULTOR ZZ'
      and alvo.sector_id == s2.pk and set(alvo.sectors.values_list('pk', flat=True)) == {s1.pk, s2.pk}
      and alvo.phone == '27988887777' and alvo.cpf == '52998224725', (r.status_code, r.content[:300]))
    from users.models import UserChangeLog
    t('histórico de alterações gravado (auditoria da web)', r.json()['alteracoes'] >= 3
      and UserChangeLog.objects.filter(target=alvo, field='job_title').exists())
    t('edição traz a empresa de contratação e as sugestões (09/12/2026)', 'empresa_contratacao' in e['valores']
      and isinstance(e['opcoes'].get('empresas_contratacao'), list))
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'empresa_contratacao': '  ZZ EMPRESA   TESTE LTDA '})
    alvo.refresh_from_db()
    t('grava a empresa de contratação (espaços limpos)', r.status_code == 200 and alvo.empresa_contratacao == 'ZZ EMPRESA TESTE LTDA')
    t('perfil mostra a empresa de contratação', cadm.get(f'{M}/{alvo.pk}/').json().get('empresa_contratacao') == 'ZZ EMPRESA TESTE LTDA')
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'cargo': alvo.job_title})
    alvo.refresh_from_db()
    t('editar sem mandar a empresa não apaga', alvo.empresa_contratacao == 'ZZ EMPRESA TESTE LTDA')
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'situacao': 'INATIVO', 'motivo_inativacao': 'ZZ saiu'})
    alvo.refresh_from_db()
    t('desativar: inativo e sem login', r.status_code == 200 and alvo.status == 'INATIVO' and alvo.is_active is False
      and alvo.inactivation_reason == 'ZZ saiu')
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'situacao': 'FERIAS', 'ferias_inicio': '2026-12-10', 'ferias_fim': '2026-12-01'})
    t('férias com fim antes do início: 400', r.status_code == 400)
    r = post(cadm, f'{M}/{alvo.pk}/editar/', {'situacao': 'ATIVO'})
    alvo.refresh_from_db()
    t('reativar: ativo, login de volta e motivo limpo', alvo.status == 'ATIVO' and alvo.is_active and alvo.inactivation_reason == '')

    print('\n== GRUPOS DA PESSOA ==')
    from communications.models import CommunicationGroup
    gr = CommunicationGroup.objects.create(name='ZZ UG Grupo', created_by=chefe)
    r = post(cadm, f'{M}/{alvo.pk}/grupos/', {'grupo': gr.pk, 'acao': 'adicionar'})
    t('põe no grupo', r.status_code == 200 and gr.members.filter(pk=alvo.pk).exists())
    t('supervisor não pode: 403', post(csup, f'{M}/{alvo.pk}/grupos/', {'grupo': gr.pk, 'acao': 'remover'}).status_code == 403)
    r = post(cadm, f'{M}/{alvo.pk}/grupos/', {'grupo': gr.pk, 'acao': 'remover'})
    t('tira do grupo', r.status_code == 200 and not gr.members.filter(pk=alvo.pk).exists())
    t('ação inválida: 400', post(cadm, f'{M}/{alvo.pk}/grupos/', {'grupo': gr.pk, 'acao': 'x'}).status_code == 400)

    print('\n== SENHA E FOTO DE OUTRA PESSOA ==')
    t('senha curta: 400', post(cadm, f'{M}/{alvo.pk}/senha/', {'nova': '123', 'confirmacao': '123'}).status_code == 400)
    r = post(cadm, f'{M}/{alvo.pk}/senha/', {'nova': 'Outra!123', 'confirmacao': 'Outra!123'})
    alvo.refresh_from_db()
    t('troca a senha da pessoa', r.status_code == 200 and alvo.check_password('Outra!123'))
    t('supervisor não troca senha', post(csup, f'{M}/{alvo.pk}/senha/', {'nova': 'Outra!1234', 'confirmacao': 'Outra!1234'}).status_code == 400)
    r = cadm.post(f'{M}/{alvo.pk}/foto/', {'foto': foto()})
    t('foto de outro: só SUPERADMIN (403)', r.status_code == 403)
    r = cchefe.post(f'{M}/{alvo.pk}/foto/', {'foto': foto()})
    alvo.refresh_from_db()
    t('SUPERADMIN troca a foto', r.status_code == 200 and bool(alvo.profile_picture), r.content[:200])

    print('\n== PRÉ-CADASTRO ==')
    r = post(csup, f'{M}/pre-cadastro/', {'nome': 'ZZUg Novo Colaborador', 'email': 'zzug.novo@exemplo-teste.local',
                                          'setor': s1.pk, 'cargo': 'CONSULTOR', 'telefone': '27900001111',
                                          'empresa_contratacao': 'ZZ EMPRESA PRE LTDA'})
    t('cria o pré-cadastro com o link', r.status_code == 201 and '/users/pre-cadastro/' in (r.json().get('link') or ''),
      (r.status_code, r.content[:300]))
    novo_id = r.json().get('id')
    n = User.objects.get(pk=novo_id)
    t('pendente, sem login', n.pre_registration_status == 'PENDING' and n.is_active is False)
    t('pré-cadastro grava a empresa de contratação', n.empresa_contratacao == 'ZZ EMPRESA PRE LTDA', n.empresa_contratacao)
    r = post(csup, f'{M}/pre-cadastro/', {'nome': 'Outro', 'email': 'zzug.novo@exemplo-teste.local'})
    t('e-mail repetido: 400 com a mensagem da web', r.status_code == 400 and 'e-mail' in r.json()['erro'], r.content[:300])
    r = post(cadm, f'{M}/pre-cadastro/', {'nome': 'X', 'email': 'zzug.x@exemplo-teste.local', 'hierarquia': 'SUPERADMIN'})
    t('hierarquia acima da própria: 400', r.status_code == 400)
    lst = csup.get(f'{M}/pre-cadastro/').json()
    t('aparece nos pendentes', any(x['id'] == novo_id for x in lst['pendentes']) and lst['pode_revisar'])
    t('link do pendente', csup.get(f'{M}/{novo_id}/pre-cadastro/link/').json()['link'])
    r = post(csup, f'{M}/{novo_id}/pre-cadastro/aprovar/')
    t('aprovar antes de o colaborador preencher: 400', r.status_code == 400)
    User.objects.filter(pk=novo_id).update(pre_registration_status='COMPLETED')
    r = post(csup, f'{M}/{novo_id}/pre-cadastro/reprovar/', {'motivo': ''})
    t('reprovar sem motivo: 400', r.status_code == 400)
    r = post(csup, f'{M}/{novo_id}/pre-cadastro/reprovar/', {'motivo': 'ZZ foto ilegível'})
    n.refresh_from_db()
    t('reprova com o motivo', r.status_code == 200 and n.pre_registration_status == 'REJECTED'
      and n.pre_registration_rejection_reason == 'ZZ foto ilegível')
    t('link some depois de analisado: 404', csup.get(f'{M}/{novo_id}/pre-cadastro/link/').status_code == 404)
    User.objects.filter(pk=novo_id).update(pre_registration_status='COMPLETED')
    r = post(csup, f'{M}/{novo_id}/pre-cadastro/aprovar/')
    n.refresh_from_db()
    t('aprova', r.status_code == 200 and n.pre_registration_status == 'APPROVED')

    print('\n== GRUPOS DE COMUNICAÇÃO ==')
    r = post(csup, f'{M}/grupos/', {'nome': 'ZZ UG Novo grupo', 'descricao': 'teste', 'pessoas': [alvo.pk, adm.pk]})
    gid = (r.json().get('grupo') or {}).get('id')
    t('cria com membros', r.status_code == 201 and r.json()['grupo']['membros'] == 2, r.content[:300])
    r = post(csup, f'{M}/grupos/{gid}/', {'adicionar': [sup.pk], 'remover': [adm.pk], 'nome': 'ZZ UG Renomeado'})
    j = r.json()
    t('edita: entra um, sai outro, nome muda', r.status_code == 200 and j['nome'] == 'ZZ UG Renomeado'
      and {p['id'] for p in j['pessoas']} == {alvo.pk, sup.pk}, j)
    t('lista os grupos', any(x['id'] == gid for x in csup.get(f'{M}/grupos/').json()['resultados']))
    t('busca de pessoas', [p['id'] for p in csup.get(f'{M}/gestao/pessoas/', {'busca': 'ZZUgSup'}).json()] == [sup.pk])
    r = post(csup, f'{M}/grupos/{gid}/excluir/')
    t('exclui o grupo', r.status_code == 200 and not CommunicationGroup.objects.filter(pk=gid).exists())
    _ = outro_chefe
    print('\n== EMPRESA DE CONTRATAÇÃO E CARGO ==')
    from users.models import UserChangeLog
    K = f'{M}/categorias'
    c1, c2 = novo('cat1', job_title='ZZCARGO ERRADO', empresa_contratacao='ZZ Empresa Um'), \
        novo('cat2', job_title='zzcargo errado', empresa_contratacao='ZZ Empresa Dois')
    t('capacidade: SUPERADMIN edita, SUPERVISOR não', cchefe.get(f'{M}/gestao/').json()['categorias']
      and not csup.get(f'{M}/gestao/').json()['categorias'])
    j = cchefe.get(f'{K}/cargo/').json()
    item = next((i for i in j['itens'] if i['chave'] == 'zzcargo errado'), None)
    t('lista junta as grafias e conta os cadastros', item and item['usos'] == 2 and j['pode_editar'], item)
    t('SUPERVISOR vê a lista, sem editar', csup.get(f'{K}/cargo/').json()['pode_editar'] is False)
    r = csup.post(f'{K}/cargo/renomear/', {'chave': 'zzcargo errado', 'nome': 'X Y'}, content_type='application/json')
    t('SUPERVISOR não renomeia: 403', r.status_code == 403, r.content[:200])
    r = cchefe.post(f'{K}/cargo/renomear/', {'chave': 'zzcargo errado', 'nome': 'ZZCARGO CERTO'},
                    content_type='application/json')
    c1.refresh_from_db(), c2.refresh_from_db()
    t('renomeia nos dois cadastros, com histórico', r.status_code == 200 and c1.job_title == c2.job_title == 'ZZCARGO CERTO'
      and UserChangeLog.objects.filter(target_id=c1.pk, field='job_title').exists(), r.content[:200])
    r = cchefe.post(f'{K}/empresa/excluir/', {'chave': 'zz empresa um'}, content_type='application/json')
    t('em uso, sem dizer o que fazer: 400', r.status_code == 400 and 'mover ou limpar' in r.json()['erro'])
    r = cchefe.post(f'{K}/empresa/excluir/', {'chave': 'zz empresa um', 'acao': 'mover', 'destino': 'ZZ Empresa Dois'},
                    content_type='application/json')
    c1.refresh_from_db()
    t('move os cadastros e some da lista', r.status_code == 200 and c1.empresa_contratacao == 'ZZ Empresa Dois'
      and not any(i['chave'] == 'zz empresa um' for i in r.json()['itens']), r.content[:200])
    r = cchefe.post(f'{K}/cargo/excluir/', {'chave': 'zzcargo certo', 'acao': 'limpar'}, content_type='application/json')
    c2.refresh_from_db()
    t('limpar deixa o campo vazio', r.status_code == 200 and c2.job_title == '')
    t('tipo desconhecido: 400', cchefe.get(f'{K}/xyz/').status_code == 400)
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
