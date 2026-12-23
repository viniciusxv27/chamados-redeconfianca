"""API do app — Impulso: lançar meta e as ações da tela da meta, solicitações, Conectar e Inovar (30/11/2026).

Tudo passa pelas views do portal (impulso/views.py); aqui se confere que o app chega nelas com as mesmas
regras. Roda numa transação desfeita; caches LocMem antes do setup; arquivos em InMemoryStorage; push
trocado por mock; as listas de gente do Impulso (colaboradores, gestores, ADM's LOJAS, participantes)
ficam só com as pessoas do teste (mesma consulta do portal + filtro pelo prefixo).
"""
import io
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-impm-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402
from PIL import Image  # noqa: E402

from agenda.models import MeetingTranscription  # noqa: E402
from communications.models import CommunicationGroup  # noqa: E402
from core.models import Notification, TaskActivity  # noqa: E402
from impulso import utils as iutils  # noqa: E402
from impulso import views as iviews  # noqa: E402
from impulso.models import (GRUPO_ADM, GRUPO_ADM_LOJAS, GRUPO_GESTOR, ConclusaoConteudo, ConteudoConectar,  # noqa: E402
                            EntregaConteudo, Ideia, IdeiaAnexo, Meta, MetaAnexo, MetaComentario, MetaItem,
                            ParceriaMeta)
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/impulso'
PREFIXO = 'zzimpm.'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def foto(nome='foto.png'):
    buf = io.BytesIO()
    Image.new('RGB', (40, 30), (255, 107, 53)).save(buf, 'PNG')
    return SimpleUploadedFile(nome, buf.getvalue(), content_type='image/png')


def pdf(nome='prova.pdf'):
    return SimpleUploadedFile(nome, b'%PDF-1.4 ZZ teste\n%%EOF', content_type='application/pdf')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

# As listas do Impulso com a consulta do portal, mas só com a gente do teste (o banco do dev tem a rede toda).
_reais = {n: getattr(iutils, n) for n in ('get_colaboradores', 'get_gestores', 'get_adms_lojas',
                                         'get_participantes_impulso')}


def _so_do_teste(nome):
    return lambda *a, **kw: _reais[nome](*a, **kw).filter(username__startswith=PREFIXO)


remendos = [mock.patch('api_mobile.push._enfileirar')]
for nome in _reais:
    remendos.append(mock.patch.object(iutils, nome, side_effect=_so_do_teste(nome)))
    if hasattr(iviews, nome):
        remendos.append(mock.patch.object(iviews, nome, side_effect=_so_do_teste(nome)))
memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
for modelo, campo in ((Meta, 'descricao_foto'), (Meta, 'descricao_audio'), (MetaAnexo, 'arquivo'),
                      (EntregaConteudo, 'arquivo'), (IdeiaAnexo, 'arquivo'), (ConclusaoConteudo, 'certificado')):
    remendos.append(mock.patch.object(modelo._meta.get_field(campo), 'storage', memoria))

# Os ADM's LOJAS saíram do Impulso em 23/12/2026; a regra deles segue pronta caso voltem, e é ela que este teste cobre.
from impulso import utils as _iutils  # noqa: E402
_iutils.GRUPOS_ADM = (GRUPO_ADM, GRUPO_ADM_LOJAS)
marcador = transaction.atomic()
marcador.__enter__()
for r_ in remendos:
    r_.start()
try:
    s1 = Sector.objects.create(name='ZZ ImpM S1')
    s2 = Sector.objects.create(name='ZZ ImpM S2')
    s3 = Sector.objects.create(name='ZZ ImpM Loja')
    s4 = Sector.objects.create(name='ZZ ImpM Sem gestor')

    def novo(apelido, setor, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'{PREFIXO}{apelido}', email=f'{PREFIXO}{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZM{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

    ana, bia, caio, dan, lia = novo('ana', s1), novo('bia', s1), novo('caio', s2), novo('dan', s4), novo('lia', s3)
    gil, gus = novo('gil', s1), novo('gus', s2)
    chefe = novo('chefe', s1, 'SUPERADMIN')
    fora = novo('fora', s1)

    def grupo(nome):
        g = CommunicationGroup.objects.filter(name__iexact=nome).first()
        return g or CommunicationGroup.objects.create(name=nome, created_by=gil)

    grupo(GRUPO_ADM).members.add(ana, bia, caio, dan)
    grupo(GRUPO_ADM_LOJAS).members.add(lia)
    grupo(GRUPO_GESTOR).members.add(gil, gus)

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    ca, cb, cc, cd, cl, cg, cgus, cchefe, cf = (entrar(u) for u in (ana, bia, caio, dan, lia, gil, gus, chefe, fora))

    def post(c, url, corpo=None):
        return c.post(url, corpo or {}, content_type='application/json')

    hoje = timezone.localdate()
    daqui = (hoje + timedelta(days=5)).isoformat()

    print('== FORMULÁRIO ==')
    t('fora do Impulso: 403 no formulário', cf.get(f'{M}/metas/nova/').status_code == 403)
    r = ca.get(f'{M}/metas/nova/')
    j = r.json()
    t('colaborador abre o formulário', r.status_code == 200 and j['sou_gestor'] is False and j['colaboradores'] is None
      and not j['bloqueado'], r.content[:300])
    t('colaborador pede ao gestor do setor', [g['id'] for g in j['gestores_do_setor']] == [gil.pk], j.get('gestores_do_setor'))
    t("colaborador pode criar para ADM's LOJAS", [p['id'] for p in j['adms_lojas']] == [lia.pk], j.get('adms_lojas'))
    t('colegas de parceria: o meu setor primeiro, sem mim', ana.pk not in [p['id'] for p in j['colegas_parceria']]
      and j['colegas_parceria'][0]['setor'] == s1.name, j.get('colegas_parceria'))
    t('recorrências com o texto de ajuda', any(x['valor'] == 'DIARIA' and 'seguinte' in x['ajuda'] for x in j['recorrencias']))
    j = cd.get(f'{M}/metas/nova/').json()
    t('sem gestor no setor: lista vazia (pode pedir para ADM de loja)', j['gestores_do_setor'] == [] and not j['bloqueado'])
    r = cg.get(f'{M}/metas/nova/')
    j = r.json()
    t('gestor: lista de colaboradores', r.status_code == 200 and j['sou_gestor']
      and {ana.pk, caio.pk, lia.pk} <= {c['id'] for c in j['colaboradores']}, r.content[:300])
    t('gestor: colaborador de outra área vem marcado com o gestor de lá',
      [g['id'] for g in j['fora_da_area'].get(str(caio.pk), {}).get('gestores', [])] == [gus.pk], j.get('fora_da_area'))
    t("gestor: ADM de loja de outra área vem marcado", j['fora_da_area'].get(str(lia.pk), {}).get('adm_loja') is True)
    t('gestor: ele mesmo marcado na lista de gestores', any(g['eu'] and g['id'] == gil.pk for g in j['gestores']))
    # b22c7317 (03/12/2026): quem está em regras_por_usuario.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR (o 41) não
    # escolhe o gestor — o formulário recebe o gestor responsável de cada colaborador para mostrar travado.
    t('gestor comum: sem gestor travado', j.get('gestor_auto') == {}, j.get('gestor_auto'))
    with mock.patch('impulso.views.vincula_ao_gestor_do_colaborador', lambda uid: uid == gil.pk):
        ja = cg.get(f'{M}/metas/nova/').json()
    t('criador vinculado: gestor responsável de cada colaborador (outra área = o gestor de lá)',
      (ja.get('gestor_auto') or {}).get(str(caio.pk), {}).get('id') == gus.pk, ja.get('gestor_auto'))

    reuniao = MeetingTranscription.objects.create(owner=gil, title='ZZ Reunião do app', status='completed')
    tarefa = TaskActivity.objects.create(title='ZZ Tarefa da reunião', assigned_to=ana, created_by=gil, status='PENDING',
                                         description='ZZ contexto da tarefa', due_date=timezone.now() + timedelta(days=3))
    reuniao.tasks_created.add(tarefa)
    j = cg.get(f'{M}/metas/nova/', {'tarefa': tarefa.pk, 'colaborador': ana.pk}).json()
    t('?tarefa=&colaborador= preenche o formulário', j['tarefa'] and j['tarefa']['id'] == tarefa.pk
      and j['tarefa']['reuniao'] == 'ZZ Reunião do app' and j['preenchido']['titulo'] == 'ZZ Tarefa da reunião'
      and j['preencher_colaborador'] == ana.pk, j)
    j = ca.get(f'{M}/metas/nova/', {'tarefa': tarefa.pk}).json()
    t('tarefa de reunião que a pessoa não vê: ignorada', j['tarefa'] is None)

    print('\n== LANÇAR META ==')
    avisos_ana = Notification.objects.filter(user=ana).count()
    r = post(cg, f'{M}/metas/nova/', {
        'colaborador': ana.pk, 'titulo': 'ZZ Meta do app', 'descricao': '**Negrito** e lista\n- um', 'prazo': daqui,
        'prioridade': 'ALTA', 'itens': ['ZZ passo 1', ' ', 'ZZ passo 2'], 'participantes': [bia.pk], 'parceiros': [caio.pk]})
    j = r.json()
    m1 = Meta.objects.filter(pk=j.get('meta_id')).first()
    t('gestor lança para a equipe: entra aprovada', r.status_code == 201 and m1 and m1.aprovacao == 'APROVADA'
      and m1.gestor_id == gil.pk and m1.colaborador_id == ana.pk and m1.prioridade == 'ALTA', r.content[:300])
    t('to-do na ordem, sem linha vazia', m1 and list(m1.itens.order_by('ordem').values_list('texto', flat=True))
      == ['ZZ passo 1', 'ZZ passo 2'])
    t('outros responsáveis e convite de parceria', m1 and list(m1.participantes.values_list('id', flat=True)) == [bia.pk]
      and ParceriaMeta.objects.filter(meta=m1, convidado=caio, status='PENDENTE').exists())
    t('o colaborador foi avisado', Notification.objects.filter(user=ana).count() > avisos_ana)
    t('texto formatado guardado como veio', m1 and m1.descricao.startswith('**Negrito**'))

    r = post(cg, f'{M}/metas/nova/', {'colaborador': caio.pk, 'titulo': 'ZZ para outra área', 'descricao': 'x',
                                      'prazo': daqui, 'gestor_aprovador': gus.pk})
    m_area = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('outra área: vai para o gestor de lá aprovar', r.status_code == 201 and m_area.aprovacao == 'PENDENTE'
      and m_area.gestor_id == gus.pk and m_area.solicitada_por_id == gil.pk, r.content[:300])

    r = post(ca, f'{M}/metas/nova/', {'titulo': 'ZZ pedido da Ana', 'descricao': 'y', 'prazo': daqui, 'gestor': gil.pk,
                                      'precisa_aprovacao': 'sim'})
    m_pedido = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('colaborador pede: fica pendente com o gestor', r.status_code == 201 and m_pedido.aprovacao == 'PENDENTE'
      and m_pedido.solicitada_por_id == ana.pk and 'Solicitação enviada' in r.json()['mensagem'], r.content[:300])
    r = post(ca, f'{M}/metas/nova/', {'titulo': 'ZZ atividade minha', 'descricao': 'y', 'prazo': daqui, 'gestor': gil.pk,
                                      'precisa_aprovacao': 'nao'})
    m_minha = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('colaborador sem pedir autorização: já entra', r.status_code == 201 and m_minha.aprovacao == 'APROVADA')
    r = post(ca, f'{M}/metas/nova/', {'colaborador': lia.pk, 'titulo': 'ZZ para a loja', 'descricao': 'z', 'prazo': daqui,
                                      'gestor_aprovador': gus.pk})
    m_loja = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t("para ADM de loja: o gestor escolhido aprova", r.status_code == 201 and m_loja.colaborador_id == lia.pk
      and m_loja.gestor_id == gus.pk and m_loja.aprovacao == 'PENDENTE', r.content[:300])
    r = post(ca, f'{M}/metas/nova/', {'colaborador': caio.pk, 'titulo': 'ZZ não pode', 'descricao': 'z', 'prazo': daqui,
                                      'gestor_aprovador': gus.pk})
    t("para colega fora de ADM's LOJAS: recusado com a mensagem do portal", r.status_code == 400
      and "ADM's LOJAS" in r.json()['erro'], r.content[:300])
    r = post(ca, f'{M}/metas/nova/', {'titulo': '', 'descricao': 'z', 'prazo': daqui, 'gestor': gil.pk})
    t('sem título: 400 "Preencha"', r.status_code == 400 and 'Preencha' in r.json()['erro'], r.content[:200])
    r = post(ca, f'{M}/metas/nova/', {'titulo': 'ZZ vencida', 'descricao': 'z', 'gestor': gil.pk,
                                      'prazo': (hoje - timedelta(days=1)).isoformat()})
    t('prazo no passado: 400', r.status_code == 400 and 'anterior a hoje' in r.json()['erro'], r.content[:200])
    r = post(cd, f'{M}/metas/nova/', {'titulo': 'ZZ sem gestor', 'descricao': 'z', 'prazo': daqui})
    t('sem gestor no setor: 400', r.status_code == 400 and 'gestor' in r.json()['erro'].lower(), r.content[:200])

    sabado = hoje + timedelta(days=(5 - hoje.weekday()) % 7 or 7)
    r = post(cg, f'{M}/metas/nova/', {'colaborador': bia.pk, 'titulo': 'ZZ diária', 'descricao': 'd', 'prazo': sabado.isoformat(),
                                      'recorrencia': 'DIARIA', 'apenas_dias_uteis': True})
    m_dia = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('dias úteis: prazo no sábado vai para segunda e avisa', r.status_code == 201 and m_dia.prazo == sabado + timedelta(days=2)
      and m_dia.apenas_dias_uteis and any('fim de semana' in a for a in r.json()['avisos']), r.content[:300])

    r = post(cg, f'{M}/metas/nova/', {'colaborador': ana.pk, 'titulo': 'ZZ da reunião', 'descricao': 'r', 'prazo': daqui,
                                      'tarefa': tarefa.pk})
    m_tarefa = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('tarefa da reunião grava tarefa_origem', r.status_code == 201 and m_tarefa.tarefa_origem_id == tarefa.pk, r.content[:300])
    r = post(cg, f'{M}/metas/nova/', {'colaborador': ana.pk, 'titulo': 'ZZ da reunião 2', 'descricao': 'r', 'prazo': daqui,
                                      'tarefa': tarefa.pk})
    t('a mesma tarefa de novo: 409 levando à meta', r.status_code == 409 and r.json().get('meta_id') == m_tarefa.pk,
      r.content[:300])
    j = cg.get(f'{M}/metas/nova/', {'tarefa': tarefa.pk, 'colaborador': ana.pk}).json()
    t('formulário avisa que a tarefa já está no Impulso', j['ja_no_impulso'] and j['ja_no_impulso']['meta_id'] == m_tarefa.pk, j)
    web = Client()
    web.force_login(gil)
    r = web.get('/impulso/metas/nova/')
    t('web: o formulário do portal continua abrindo', r.status_code == 200 and b'impMetaForm' in r.content, r.status_code)
    r = web.get('/impulso/metas/nova/', {'tarefa': tarefa.pk, 'colaborador': ana.pk})
    t('web: tarefa já no Impulso leva à meta', r.status_code == 302 and f'/impulso/metas/{m_tarefa.pk}/' in r.url, r.status_code)
    r = post(cg, f'{M}/metas/nova/', {'colaborador': bia.pk, 'titulo': 'ZZ e outra', 'descricao': 'o', 'prazo': daqui,
                                      'criar_outra': True})
    t('"Criar e criar outra" volta avisando', r.status_code == 201 and r.json()['criar_outra'] is True, r.content[:200])

    r = cg.post(f'{M}/metas/nova/', {'colaborador': bia.pk, 'titulo': 'ZZ com foto', 'descricao': 'f', 'prazo': daqui,
                                     'itens': ['ZZ a', 'ZZ b'], 'descricao_foto': foto()})
    m_foto = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('multipart: foto da descrição e lista do to-do', r.status_code == 201 and m_foto.descricao_foto
      and m_foto.itens.count() == 2, r.content[:300])
    r = cg.post(f'{M}/metas/nova/', {'colaborador': bia.pk, 'titulo': 'ZZ foto ruim', 'descricao': 'f', 'prazo': daqui,
                                     'descricao_foto': pdf()})
    t('foto que não é imagem: 400 do portal', r.status_code == 400 and 'imagem' in r.json()['erro'], r.content[:200])

    r = post(cchefe, f'{M}/metas/nova/', {'titulo': 'ZZ do SUPERADMIN', 'descricao': 's', 'prazo': daqui, 'gestor': gil.pk})
    m_sa = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('SUPERADMIN sem "enviar para aprovação": nasce aprovada por ele', r.status_code == 201
      and m_sa.aprovacao == 'APROVADA' and m_sa.decidida_por_id == chefe.pk, r.content[:300])
    t('fora do Impulso não lança', post(cf, f'{M}/metas/nova/', {'titulo': 'x'}).status_code == 403)

    print('\n== DETALHE (o que cada um pode) ==')
    j = ca.get(f'{M}/metas/{m1.pk}/').json()
    t('dona: edita o texto, entrega, põe passo; não exclui nem duplica', j['pode_editar'] and j['pode_entregar']
      and j['pode_adicionar_item'] and not j['pode_excluir'] and not j['pode_duplicar'] and j['pode_solicitar_duplicacao'], j)
    j = cg.get(f'{M}/metas/{m1.pk}/').json()
    t('gestor: edita, exclui, duplica e muda responsáveis', j['pode_editar'] and j['pode_excluir'] and j['pode_duplicar']
      and j['pode_editar_participantes'])
    j = cg.get(f'{M}/metas/{m_tarefa.pk}/').json()
    t('detalhe traz a tarefa de origem', j['tarefa_origem'] and j['tarefa_origem']['id'] == tarefa.pk)
    j = cg.get(f'{M}/metas/{m_pedido.pk}/').json()
    t('pedido: o gestor decide; quem pediu aparece', j['pode_decidir'] and j['solicitada_por']['id'] == ana.pk)

    print('\n== EDITAR ==')
    j = ca.get(f'{M}/metas/{m1.pk}/editar/').json()
    t('dona: só o texto (sem prazo)', j['manda_no_prazo'] is False and j['sou_dono_so_texto'] is True, j)
    novo_prazo = (hoje + timedelta(days=9)).isoformat()
    r = post(ca, f'{M}/metas/{m1.pk}/editar/', {'titulo': 'ZZ Meta do app (ajustada)', 'descricao': m1.descricao,
                                                'prazo': novo_prazo, 'prioridade': 'ALTA'})
    m1.refresh_from_db()
    t('dona muda o título; o prazo fica', r.status_code == 200 and m1.titulo == 'ZZ Meta do app (ajustada)'
      and m1.prazo.isoformat() == daqui and r.json()['meta']['titulo'] == m1.titulo, r.content[:300])
    t('a edição vira comentário', MetaComentario.objects.filter(meta=m1, autor=ana, mensagem__contains='editou').exists())
    r = post(cg, f'{M}/metas/{m1.pk}/editar/', {'titulo': m1.titulo, 'descricao': m1.descricao, 'prazo': novo_prazo})
    m1.refresh_from_db()
    t('gestor muda o prazo', r.status_code == 200 and m1.prazo.isoformat() == novo_prazo, r.content[:200])
    r = post(cg, f'{M}/metas/{m1.pk}/editar/', {'titulo': '', 'descricao': 'x', 'prazo': novo_prazo})
    t('sem título: 400', r.status_code == 400 and 'obrigatórios' in r.json()['erro'])
    t('quem não vê a meta: 404', cl.get(f'{M}/metas/{m1.pk}/editar/').status_code == 404)  # Caio foi convidado: vê
    j = cb.get(f'{M}/metas/{m1.pk}/').json()
    t('participante não edita', j['pode_editar'] is False and post(cb, f'{M}/metas/{m1.pk}/editar/', {'titulo': 'x'}).status_code == 403)

    print('\n== TO-DO ==')
    r = post(ca, f'{M}/metas/{m1.pk}/itens/', {'texto': 'ZZ passo 3'})
    t('dona põe passo', r.status_code == 200 and len(r.json()['meta']['itens']) == 3, r.content[:200])
    r = post(cb, f'{M}/metas/{m1.pk}/itens/', {'texto': 'ZZ passo da Bia'})
    t('participante não põe passo (régua de meta_item_add)', r.status_code in (400, 403) and m1.itens.count() == 3, r.content[:200])
    item = m1.itens.order_by('ordem').first()
    r = post(cb, f'{M}/metas/itens/{item.pk}/editar/', {'texto': 'ZZ passo 1 corrigido'})
    item.refresh_from_db()
    t('participante corrige o passo', r.status_code == 200 and item.texto == 'ZZ passo 1 corrigido', r.content[:200])
    t('passo vazio: 400', post(ca, f'{M}/metas/itens/{item.pk}/editar/', {'texto': ' '}).status_code == 400)
    t('quem não vê a meta: 404 no passo', post(cl, f'{M}/metas/itens/{item.pk}/excluir/').status_code == 404)
    ids = list(m1.itens.order_by('ordem').values_list('id', flat=True))
    r = post(ca, f'{M}/metas/{m1.pk}/itens/reordenar/', {'ordem': list(reversed(ids))})
    t('reordenar', r.status_code == 200 and [i['id'] for i in r.json()['meta']['itens']] == list(reversed(ids)), r.content[:200])
    r = post(ca, f'{M}/metas/itens/{ids[-1]}/excluir/')
    t('excluir passo', r.status_code == 200 and not MetaItem.objects.filter(pk=ids[-1]).exists())

    print('\n== ANEXOS ==')
    r = post(ca, f'{M}/metas/{m1.pk}/anexos/', {'url': 'https://exemplo-teste.local/doc', 'titulo': 'ZZ link'})
    t('anexar link', r.status_code == 201 and any(a['nome'] == 'ZZ link' and a['tipo'] == 'LINK'
                                                   for a in r.json()['meta']['anexos']), r.content[:200])
    r = ca.post(f'{M}/metas/{m1.pk}/anexos/', {'arquivo': pdf(), 'titulo': 'ZZ PDF'})
    t('anexar arquivo', r.status_code == 201 and any(a['nome'] == 'ZZ PDF' and a['pode_mexer'] for a in r.json()['meta']['anexos']),
      r.content[:200])
    t('anexo vazio: 400', post(ca, f'{M}/metas/{m1.pk}/anexos/', {}).status_code == 400)
    a_link = MetaAnexo.objects.get(meta=m1, titulo='ZZ link')
    r = post(cb, f'{M}/metas/{m1.pk}/anexos/{a_link.pk}/excluir/')
    t('participante não apaga anexo de outro', r.status_code == 400 and MetaAnexo.objects.filter(pk=a_link.pk).exists(), r.content[:200])
    r = post(ca, f'{M}/metas/{m1.pk}/anexos/{a_link.pk}/editar/', {'titulo': 'ZZ link novo', 'url': 'https://exemplo-teste.local/2'})
    a_link.refresh_from_db()
    t('quem anexou renomeia', r.status_code == 200 and a_link.titulo == 'ZZ link novo' and a_link.url.endswith('/2'))
    r = post(cg, f'{M}/metas/{m1.pk}/anexos/{a_link.pk}/excluir/')
    t('gestor da meta apaga', r.status_code == 200 and not MetaAnexo.objects.filter(pk=a_link.pk).exists(), r.content[:200])

    print('\n== PESSOAS ==')
    r = cg.get(f'{M}/metas/{m1.pk}/pessoas/', {'para': 'participantes'})
    t('gestor: candidatos a responsável', r.status_code == 200 and bia.pk in r.json()['escolhidos']
      and ana.pk not in [p['id'] for p in r.json()['pessoas']], r.content[:200])
    t('dona não muda responsáveis', ca.get(f'{M}/metas/{m1.pk}/pessoas/', {'para': 'participantes'}).status_code == 403)
    r = post(cg, f'{M}/metas/{m1.pk}/responsaveis/', {'participantes': []})
    t('gestor tira a participante (vira comentário)', r.status_code == 200 and not m1.participantes.exists()
      and MetaComentario.objects.filter(meta=m1, mensagem__startswith='Responsáveis').exists(), r.content[:200])
    r = ca.get(f'{M}/metas/{m1.pk}/pessoas/', {'para': 'parceiros'})
    t('parceiros: sem quem já foi chamado', r.status_code == 200 and caio.pk not in [p['id'] for p in r.json()['pessoas']])
    r = post(ca, f'{M}/metas/{m1.pk}/parceiros/', {'parceiros': [dan.pk]})
    t('dona chama parceiro', r.status_code == 200 and ParceriaMeta.objects.filter(meta=m1, convidado=dan).exists(), r.content[:200])

    print('\n== COMENTÁRIO ==')
    m1.participantes.add(bia)
    r = post(cb, f'{M}/metas/{m1.pk}/comentarios/', {'mensagem': 'ZZ comentário da Bia'})
    cid = r.json()['id']
    t('o comentário diz quem pode excluir', next(c for c in cb.get(f'{M}/metas/{m1.pk}/').json()['comentarios']
                                                 if c['id'] == cid)['pode_excluir'] is True)
    r = post(ca, f'{M}/metas/comentarios/{cid}/excluir/')
    t('outra pessoa não exclui', r.status_code == 403 and MetaComentario.objects.filter(pk=cid).exists())
    r = post(cb, f'{M}/metas/comentarios/{cid}/excluir/')
    t('o autor exclui', r.status_code == 200 and not MetaComentario.objects.filter(pk=cid).exists())

    print('\n== SOLICITAÇÕES ==')
    j = cg.get(f'{M}/metas/solicitacoes/').json()
    linha = next((p for p in j['pendentes'] if p['id'] == m_pedido.pk), None)
    t('gestor vê o pedido e decide ali', linha and linha['decide_aqui'] is True)
    t('o que o gestor pediu para outra área aparece sem decidir', any(p['id'] == m_area.pk and not p['decide_aqui']
                                                                      for p in j['pendentes']))
    j = ca.get(f'{M}/metas/solicitacoes/').json()
    t('quem pediu pode cancelar', any(p['id'] == m_pedido.pk and p['pode_cancelar'] for p in j['pendentes']))
    r = post(cg, f'{M}/metas/{m_loja.pk}/decidir/', {'decisao': 'aprovar'})
    t('outro gestor não decide (404: nem abre a meta)', r.status_code in (400, 403, 404)
      and Meta.objects.get(pk=m_loja.pk).aprovacao == 'PENDENTE', r.content[:200])
    r = post(cgus, f'{M}/metas/{m_loja.pk}/decidir/', {'decisao': 'aprovar'})
    t('o gestor escolhido aprova', r.status_code == 200 and r.json()['meta']['aprovacao'] == 'APROVADA', r.content[:200])
    r = post(cg, f'{M}/metas/{m_pedido.pk}/decidir/', {'decisao': 'recusar', 'motivo_recusa': 'ZZ já existe'})
    m_pedido.refresh_from_db()
    t('recusar com motivo', r.status_code == 200 and m_pedido.aprovacao == 'RECUSADA'
      and m_pedido.motivo_recusa == 'ZZ já existe', r.content[:200])
    t('recusada aparece na lista de quem pediu', any(p['id'] == m_pedido.pk for p in ca.get(f'{M}/metas/solicitacoes/').json()['recusadas']))
    r = post(ca, f'{M}/metas/nova/', {'titulo': 'ZZ vou desistir', 'descricao': 'y', 'prazo': daqui, 'gestor': gil.pk})
    m_desiste = r.json()['meta_id']
    t('outra pessoa não cancela', post(cg, f'{M}/metas/{m_desiste}/cancelar-solicitacao/').status_code == 400)
    r = post(ca, f'{M}/metas/{m_desiste}/cancelar-solicitacao/')
    t('quem pediu cancela', r.status_code == 200 and not Meta.objects.filter(pk=m_desiste).exists(), r.content[:200])

    print('\n== ENTREGAR ==')
    t('participante não entrega', post(cb, f'{M}/metas/{m1.pk}/entregar/', {'entrega_link': 'x'}).status_code == 400)
    r = post(ca, f'{M}/metas/{m1.pk}/entregar/', {'entrega_link': 'https://exemplo-teste.local/entrega'})
    m1.refresh_from_db()
    t('dona entrega com link', r.status_code == 200 and m1.status == 'ENTREGUE' and m1.entrega_link.endswith('/entrega'),
      r.content[:200])

    print('\n== DUPLICAR ==')
    r = cg.get(f'{M}/metas/{m1.pk}/pessoas/', {'para': 'duplicar'})
    t('gestor: para quem vai a cópia', r.status_code == 200 and r.json()['escolhidos'] == [ana.pk])
    r = post(cg, f'{M}/metas/{m1.pk}/duplicar/', {'colaborador': bia.pk})
    copia = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('gestor duplica para outra pessoa', r.status_code == 201 and copia and copia.colaborador_id == bia.pk
      and copia.duplicada_de_id == m1.pk and copia.status == 'A_FAZER', r.content[:200])
    r = post(ca, f'{M}/metas/{m1.pk}/duplicar/')
    t('dona não duplica direto: pede', r.status_code == 403 and r.json().get('solicitar') is True)
    j = ca.get(f'{M}/metas/{m1.pk}/duplicar/solicitar/').json()
    t('pedido de duplicação: gestores e sugestões', [g['id'] for g in j['gestores']] == [gil.pk]
      and j['titulo_sugerido'].startswith('Cópia de'), j)
    r = post(ca, f'{M}/metas/{m1.pk}/duplicar/solicitar/', {'titulo': 'ZZ cópia pedida', 'prazo': daqui, 'gestor': gil.pk})
    pedida = Meta.objects.filter(pk=r.json().get('meta_id')).first()
    t('pedido de duplicação vira solicitação', r.status_code == 201 and pedida.aprovacao == 'PENDENTE'
      and pedida.duplicada_de_id == m1.pk, r.content[:200])
    r = post(ca, f'{M}/metas/{m1.pk}/duplicar/solicitar/', {'titulo': 'ZZ de novo', 'prazo': daqui, 'gestor': gil.pk})
    t('pedir de novo: 400', r.status_code == 400 and 'já pediu' in r.json()['erro'], r.content[:200])

    print('\n== EXCLUIR ==')
    r = post(ca, f'{M}/metas/{m_minha.pk}/excluir/')
    t('dona exclui o que cadastrou e não começou', r.status_code == 200 and not Meta.objects.filter(pk=m_minha.pk).exists(),
      r.content[:200])
    r = post(ca, f'{M}/metas/{copia.pk}/excluir/')
    t('quem não vê a cópia: 404', r.status_code == 404)
    r = post(cb, f'{M}/metas/{copia.pk}/excluir/')
    t('dona da cópia feita pelo gestor não exclui', r.status_code == 403 and Meta.objects.filter(pk=copia.pk).exists())
    r = post(cg, f'{M}/metas/{copia.pk}/excluir/')
    t('gestor exclui', r.status_code == 200 and not Meta.objects.filter(pk=copia.pk).exists())

    print('\n== CONECTAR ==')
    pop = ConteudoConectar.objects.create(tipo='POP', titulo='ZZ POP da Ana', criado_por=gil, exige_entrega=True)
    pop.obrigatorio_para.add(ana)
    j = ca.get(f'{M}/conectar/').json()
    t('a Ana vê o POP dela', any(c['id'] == pop.pk and c['exige_entrega'] for c in j['videos_pops']), j)
    t('quem não recebeu: 404', cb.get(f'{M}/conectar/{pop.pk}/').status_code == 404)
    r = post(ca, f'{M}/conectar/{pop.pk}/concluir/')
    t('concluir sem entrega: 400 do portal', r.status_code == 400 and 'entrega' in r.json()['erro'], r.content[:200])
    r = post(ca, f'{M}/conectar/{pop.pk}/entregas/', {'url': 'https://exemplo-teste.local/prova', 'titulo': 'ZZ link'})
    t('entrega por link', r.status_code == 201 and len(r.json()['conteudo']['meus_itens']) == 1, r.content[:200])
    r = ca.post(f'{M}/conectar/{pop.pk}/entregas/', {'arquivos': [pdf('a.pdf'), foto('b.png')]})
    itens = r.json()['conteudo']['meus_itens'] if r.status_code == 201 else []
    t('entrega com vários arquivos', r.status_code == 201 and len(itens) == 3
      and {'documento', 'imagem'} <= {i['especie'] for i in itens}, r.content[:300])
    r = post(ca, f'{M}/conectar/entregas/{itens[0]["id"]}/remover/')
    t('tirar um item', r.status_code == 200 and len(r.json()['conteudo']['meus_itens']) == 2, r.content[:200])
    r = post(ca, f'{M}/conectar/{pop.pk}/concluir/')
    t('concluir com entrega: aguardando conferência', r.status_code == 200
      and r.json()['conteudo']['minha_conclusao']['aprovacao'] == 'PENDENTE', r.content[:200])
    # Curso pede o que aprendeu, o que vai implementar e a nota (04/12/2026).
    curso_m = ConteudoConectar.objects.create(tipo='CURSO', titulo='ZZ Curso da Ana', criado_por=gil)
    curso_m.obrigatorio_para.add(ana)
    j = ca.get(f'{M}/conectar/{curso_m.pk}/').json()
    t('curso avisa que pede relato', j.get('pede_relato_curso') is True, j)
    r = post(ca, f'{M}/conectar/{curso_m.pk}/concluir/')
    t('curso sem relato: 400 com o porquê', r.status_code == 400 and 'aprendeu' in r.json()['erro'], r.content[:200])
    r = post(ca, f'{M}/conectar/{curso_m.pk}/concluir/', {'aprendizado': 'ZZ aprendi a ouvir o cliente primeiro.',
                                                          'aplicacao': 'ZZ vou perguntar antes de oferecer.',
                                                          'nota_curso': 8})
    t('curso com relato e nota conclui', r.status_code == 200
      and r.json()['conteudo']['relato_curso']['nota_curso'] == 8, r.content[:200])
    t('colaborador não confere', ca.get(f'{M}/conectar/conferir/').status_code == 403)
    j = cg.get(f'{M}/conectar/conferir/').json()
    linha = next((l for l in j['linhas'] if l['conteudo']['id'] == pop.pk), None)
    t('gestor vê a conclusão com os itens', linha and linha['pode_decidir'] and len(linha['itens']) == 2, j)
    lc = next((l for l in j['linhas'] if l['conteudo']['id'] == curso_m.pk), None)
    t('conferência do curso traz o relato e a nota', lc and lc['relato_curso']
      and lc['relato_curso']['nota_curso'] == 8 and 'ouvir' in lc['relato_curso']['aprendizado'], lc)
    t('POP sem relato', linha['relato_curso'] is None)
    # 349ab378: o card do gestor mostra o status de quem o conteúdo é (não o dele, que não fez).
    jg = cg.get(f'{M}/conectar/').json()
    cg_pop = next((c for c in jg['videos_pops'] + jg['cursos'] if c['id'] == pop.pk), None)
    t('card do gestor: status da Ana (aguardando), não "pendente" dele', cg_pop and cg_pop['status_card']['estado'] == 'aguardando'
      and cg_pop['status_card']['quem'], cg_pop and cg_pop.get('status_card'))
    ja = ca.get(f'{M}/conectar/').json()
    ca_pop = next((c for c in ja['videos_pops'] if c['id'] == pop.pk), None)
    t('card da Ana: o status dela (quem = eu)', ca_pop and ca_pop['status_card']['estado'] == 'aguardando'
      and ca_pop['status_card']['quem'] is None, ca_pop and ca_pop.get('status_card'))
    t('recusar sem motivo: 400', post(cg, f'{M}/conectar/conclusoes/{linha["id"]}/decidir/', {'decisao': 'recusar'}).status_code == 400)
    r = post(cg, f'{M}/conectar/conclusoes/{linha["id"]}/decidir/', {'decisao': 'aprovar'})
    t('gestor aprova', r.status_code == 200 and r.json()['aprovacao'] == 'APROVADA', r.content[:200])
    resto = EntregaConteudo.objects.filter(conclusao_id=linha['id']).first()
    t('depois de aprovada, o item não sai', post(ca, f'{M}/conectar/entregas/{resto.pk}/remover/').status_code == 403)

    print('\n== INOVAR ==')
    r = post(ca, f'{M}/inovar/nova/', {'tipo': 'MELHORIA', 'descricao': 'ZZ ideia boa', 'setor_impacto': 'ZZ Loja',
                                       'motivo': 'ZZ porque sim', 'participantes': [bia.pk]})
    ideia = Ideia.objects.filter(pk=r.json().get('id')).first()
    t('enviar ideia com quem participou', r.status_code == 201 and ideia and list(ideia.participantes.values_list('id', flat=True))
      == [bia.pk], r.content[:200])
    r = post(ca, f'{M}/inovar/nova/', {'tipo': 'PROJETO', 'descricao': 'ZZ projeto', 'setor_impacto': 'x', 'motivo': 'y'})
    t('projeto sem o antes/depois: 400 do portal', r.status_code == 400 and 'Projeto' in r.json()['erro'], r.content[:200])
    r = post(ca, f'{M}/inovar/nova/', {'descricao': 'ZZ demais', 'setor_impacto': 'x', 'motivo': 'y',
                                       'participantes': [bia.pk, caio.pk, dan.pk, lia.pk]})
    t('mais de 3 pessoas: 400', r.status_code == 400 and 'no máximo' in r.json()['erro'], r.content[:200])
    r = ca.post(f'{M}/inovar/nova/', {'tipo': 'MELHORIA', 'descricao': 'ZZ com anexo', 'setor_impacto': 'x', 'motivo': 'y',
                                      'anexos': [pdf()]})
    t('ideia com anexo', r.status_code == 201 and IdeiaAnexo.objects.filter(ideia_id=r.json()['id']).count() == 1, r.content[:200])
    j = ca.get(f'{M}/inovar/').json()
    minha = next((i for i in j['ideias'] if i['id'] == ideia.pk), None)
    t('a autora vê o próprio nome', minha and minha['autor']['id'] == ana.pk and minha['pode_editar'])
    j = cb.get(f'{M}/inovar/').json()
    t('quem participou vê a ideia', any(i['id'] == ideia.pk and i['sou_participante'] for i in j['ideias']))
    t('quem não participou não vê', all(i['id'] != ideia.pk for i in cc.get(f'{M}/inovar/').json()['ideias']))
    j = cg.get(f'{M}/inovar/', {'status': 'NOVA'}).json()
    vista = next((i for i in j['ideias'] if i['id'] == ideia.pk), None)
    t('gestor vê a ideia sem o autor', vista and vista['autor'] is None and vista['equipe'] == [] and j['executores'] is not None,
      vista)
    r = post(cg, f'{M}/inovar/{ideia.pk}/decidir/', {'status': 'APROVADA'})
    t('aprovar sem executor/prazo: 400', r.status_code == 400 and 'executar' in r.json()['erro'], r.content[:200])
    r = post(cg, f'{M}/inovar/{ideia.pk}/decidir/', {'status': 'APROVADA', 'executor': bia.pk, 'prazo': daqui,
                                                       'resposta_gestor': 'ZZ vamos'})
    ideia.refresh_from_db()
    t('aprovar com executor e prazo abre a atividade', r.status_code == 200 and ideia.status == 'APROVADA'
      and ideia.meta_gerada and ideia.meta_gerada.colaborador_id == bia.pk, r.content[:300])
    t('colaborador não decide', post(ca, f'{M}/inovar/{ideia.pk}/decidir/', {'status': 'ARQUIVADA'}).status_code == 403)
    t('pessoas para a ideia', ca.get(f'{M}/inovar/pessoas/').json()['max_participantes'] == 3)

    print('\n== O QUE FICA NO PORTAL ==')
    j = ca.get(f'{M}/resumo/').json()
    caminhos = {i['caminho'] for i in j['no_portal']}
    t('colaborador: acompanhamento e ciclos, sem as telas de gestor', '/impulso/acompanhamento/' in caminhos
      and '/impulso/ciclos/' in caminhos and '/impulso/feedbacks/novo/' not in caminhos
      and '/impulso/inovar/adm/' not in caminhos, caminhos)
    caminhos = {i['caminho'] for i in cg.get(f'{M}/resumo/').json()['no_portal']}
    t('gestor: feedback, cobertura e lote do Inovar', {'/impulso/feedbacks/novo/', '/impulso/conectar/conferir/',
                                                       '/impulso/inovar/'} <= caminhos, caminhos)
    caminhos = {i['caminho'] for i in cchefe.get(f'{M}/resumo/').json()['no_portal']}
    t('SUPERADMIN: a tela escondida da autoria', '/impulso/inovar/adm/' in caminhos)
finally:
    for r_ in remendos:
        r_.stop()
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK / {fail} falha(s)')
sys.exit(1 if fail else 0)
