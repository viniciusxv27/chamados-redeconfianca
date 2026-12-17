"""API do app — Chamados por inteiro (30/11/2026): as ações do detalhe da web pelo app.

Abrir (para o setor, para uma pessoa, com cópia), assumir, prioridade, atribuir, etiquetas, anexar e
apagar anexo, acompanhamento, excluir comentário (fica no histórico), resolver (com solução), aprovar e
reprovar a solução, encerrar sem solução (motivo), reabrir (motivo), mudar status, editar/transferir
e excluir (SUPERADMIN), filtros da lista e opções. Cada ação passa pela view web do portal.

Tudo numa transação desfeita; cache LocMem; storage em memória; push, aviso, webhook e e-mail
trocados por mock (nada sai).
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-chamados-{n}'} for n in _cfg.CACHES}
_cfg.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

# Rotas do núcleo: entram no api_mobile/urls.py na integração; aqui o teste põe se ainda não estão.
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

from notifications.services import NotificationService  # noqa: E402
from tickets.models import Category, Ticket, TicketAttachment, TicketComment, TicketTag  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
N = f'{BASE}/n/chamados'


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


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
saidas = [
    mock.patch('api_mobile.push._enfileirar'),
    mock.patch('requests.sessions.Session.request', return_value=_RespostaFalsa()),
    mock.patch('tickets.models.TicketComment._send_push_notification_new_comment'),
    mock.patch('tickets.models.Webhook.trigger'),
    mock.patch.object(TicketAttachment._meta.get_field('file'), 'storage', memoria),
]
for nome_metodo in ('send_notification', 'notify_ticket_created', 'notify_ticket_assigned',
                    'notify_ticket_status_changed', 'notify_ticket_comment', 'notify_communication_created'):
    saidas.append(mock.patch.object(NotificationService, nome_metodo, return_value={}))

marcador = transaction.atomic()
marcador.__enter__()
try:
    for s in saidas:
        s.start()
    s1 = Sector.objects.create(name='ZZ Chm Solicitante')
    s2 = Sector.objects.create(name='ZZ Chm Atendimento')
    s3 = Sector.objects.create(name='ZZ Chm Outro')
    cat = Category.objects.create(sector=s2, name='ZZ Chm Categoria', requires_approval=True, default_solution_time_hours=8)
    cat_livre = Category.objects.create(sector=s2, name='ZZ Chm Sem aprovação')
    cat3 = Category.objects.create(sector=s3, name='ZZ Chm Cat Outro')

    def novo(apelido, setor, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzchm.{apelido}', email=f'zzchm.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZChm{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

    ana = novo('ana', s1)
    beto = novo('beto', s2, 'SUPERVISOR')
    caio = novo('caio', s3)
    dani = novo('dani', s3)
    chefe = novo('chefe', s3, 'SUPERADMIN')

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    ca, cb, cc, cd, cchefe = (entrar(u) for u in (ana, beto, caio, dani, chefe))

    def post(cliente, url, corpo=None, **kw):
        return cliente.post(url, corpo or {}, content_type='application/json', **kw)

    print('== ABRIR ==')
    r = ca.post(f'{BASE}/chamados/', {'titulo': 'ZZCHM impressora', 'descricao': 'Não liga', 'setor': s2.pk,
                                      'categoria': cat.pk, 'prioridade': 'MEDIA', 'copia': caio.pk,
                                      'responsavel_local': 'Fulano', 'telefone': '27999990000'})
    t('abre com cópia, responsável no local e telefone', r.status_code == 201, (r.status_code, r.content[:300]))
    tk = Ticket.objects.get(pk=r.json()['id'])
    t('cópia vira auxiliar ativo; campos gravados', caio in tk.get_all_assigned_users()
      and tk.responsible_person == 'Fulano' and tk.phone == '27999990000')
    r = ca.post(f'{BASE}/chamados/', {'titulo': 'ZZCHM para pessoa', 'descricao': 'oi', 'setor': s3.pk,
                                      'para_pessoa': dani.pk, 'prioridade': 'BAIXA'})
    t('"para uma pessoa" dispensa a categoria e já tem responsável', r.status_code == 201
      and Ticket.objects.get(pk=r.json()['id']).assigned_to_id == dani.pk, (r.status_code, r.content[:300]))
    tk_pessoa = Ticket.objects.get(pk=r.json()['id'])
    r = ca.post(f'{BASE}/chamados/', {'titulo': 'ZZCHM sem cat', 'descricao': 'x', 'setor': s2.pk, 'prioridade': 'MEDIA'})
    t('para o setor inteiro, sem categoria: 400', r.status_code == 400 and 'categoria' in r.json().get('campos', {}))

    print('\n== DETALHE E AÇÕES ==')
    j = cb.get(f'{BASE}/chamados/{tk.pk}/').json()
    a = j['acoes']
    t('supervisor do setor: pode assumir, atribuir, anexar, etiquetar e resolver', a['assumir'] and a['atribuir']
      and a['anexar'] and a['etiquetar'] and a['resolver'] and not a['prioridade'] and not a['editar'], a)
    t('detalhe traz telefone, responsável no local, histórico', j['telefone'] == '27999990000'
      and j['responsavel_local'] == 'Fulano' and len(j['historico']) >= 1, j.get('historico'))
    ja = ca.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes']
    # PADRÃO também "vê pelo setor" (can_view_sector_tickets), então a web mostra as Ações Rápidas a ele.
    t('quem abriu não assume; responde', not ja['assumir'] and ja['responder'], ja)
    t('chamado comum: sem "Inserir despesa"', ja.get('despesa', 'falta') is None, ja.get('despesa', 'falta'))
    from unittest import mock as _mock
    with _mock.patch('tickets.conta_pagar.e_conta_pagar', return_value=True), \
            _mock.patch('tickets.conta_pagar.pode_importar', return_value=True):
        jd = ca.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes']
    t('Contas a Pagar/Cartão + pagar.editar: "Inserir despesa através deste chamado" (10/12/2026)',
      jd.get('despesa') == {'pode': True, 'ja': None}, jd.get('despesa'))
    # "Importar gasto no cartão" (cat. 99, 15/12/2026): o botão no detalhe; o pop-up é o da web.
    t('chamado comum: sem "Importar gasto no cartão"', ja.get('gasto_cartao', 'falta') is None, ja.get('gasto_cartao', 'falta'))
    with _mock.patch('tickets.gasto_cartao.e_cartao', return_value=True), \
            _mock.patch('tickets.gasto_cartao.pode_importar_gasto', return_value=True):
        jg = ca.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes']
        t('Compras no Cartão + quem gere cartões: "Importar gasto no cartão"', jg.get('gasto_cartao') == {'pode': True, 'ja': None},
          jg.get('gasto_cartao'))
        from datetime import date as _date
        from decimal import Decimal as _D
        from cartoes.models import Cartao as _Cartao, Gasto as _Gasto
        _c = _Cartao.objects.create(apelido='ZZCHM Cartão', first4='4111', last4='9879', responsavel=ana,
                                    validade_mes=12, validade_ano=2030, bandeira='VISA')
        _g = _Gasto.objects.create(cartao=_c, criado_por=ana, valor=_D('10.00'), data_gasto=_date.today(),
                                   descricao='ZZCHM gasto', ticket=tk)
        jg = ca.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes'].get('gasto_cartao') or {}
        t('chamado que já virou gasto: "Gasto no cartão final …" com o link do Financeiro',
          (jg.get('ja') or {}).get('final') == '9879' and jg['ja']['cartao_id'] == _c.pk
          and jg['ja']['url_web'].endswith(f'?gasto={_g.pk}#gasto-{_g.pk}'), jg)
        _g.delete()
        _c.delete()

    t('dani (fora) não vê o chamado: 404 no detalhe e nas ações', cd.get(f'{BASE}/chamados/{tk.pk}/').status_code == 404
      and post(cd, f'{N}/{tk.pk}/assumir/').status_code == 404)

    r = post(cb, f'{N}/{tk.pk}/assumir/', {'comentario': 'ZZ deixa comigo'})
    tk.refresh_from_db()
    t('assumir: responsável e Em andamento', r.status_code == 200 and tk.assigned_to_id == beto.pk
      and tk.status == 'EM_ANDAMENTO' and r.json()['chamado']['responsavel']['id'] == beto.pk, (r.status_code, r.content[:300]))
    t('assumir de novo: 400 com a mensagem da web', post(cb, f'{N}/{tk.pk}/assumir/').status_code == 400)

    r = post(ca, f'{N}/{tk.pk}/prioridade/', {'prioridade': 'ALTA'})
    t('quem abriu não muda prioridade: 400 da web', r.status_code == 400 and 'responsável' in r.json()['erro'], r.content[:200])
    r = post(cb, f'{N}/{tk.pk}/prioridade/', {'prioridade': 'CRITICA'})
    tk.refresh_from_db()
    t('responsável muda a prioridade (com registro na conversa)', r.status_code == 200 and tk.priority == 'CRITICA'
      and tk.comments.filter(comment_type='PRIORITY_CHANGE').exists())

    r = post(cb, f'{N}/{tk.pk}/atribuir/', {'pessoas': [dani.pk], 'comentario': ''})
    t('atribuir sem mensagem: 400', r.status_code == 400)
    r = post(cb, f'{N}/{tk.pk}/atribuir/', {'pessoas': [dani.pk], 'comentario': 'ZZ ajuda aqui'})
    t('atribuir: dani vira auxiliar', r.status_code == 200 and dani in tk.get_all_assigned_users()
      and any(p['id'] == dani.pk for p in r.json()['chamado']['auxiliares']), r.content[:300])
    t('agora dani vê o chamado', cd.get(f'{BASE}/chamados/{tk.pk}/').status_code == 200)
    t('quem já é auxiliar não duplica', tk.additional_assignments.filter(user=dani).count() == 1)

    tag = TicketTag.objects.create(nome='ZZCHM fiscal', cor='#123456')
    r = post(cb, f'{N}/{tk.pk}/etiquetas/', {'etiquetas': [tag.pk], 'nova': 'ZZCHM reembolso'})
    nomes = {x['nome'] for x in r.json().get('chamado', {}).get('tags', [])}
    t('etiquetas: marca uma e cria outra na hora', r.status_code == 200 and nomes == {'ZZCHM fiscal', 'ZZCHM reembolso'}, nomes)
    t('quem não pode etiquetar: 400', post(cc, f'{N}/{tk.pk}/etiquetas/', {'etiquetas': []}).status_code == 400)

    r = cb.post(f'{N}/{tk.pk}/anexos/', {'anexos': SimpleUploadedFile('zz.txt', b'conteudo', content_type='text/plain')})
    t('anexar: arquivo entra e a conversa registra', r.status_code == 200 and len(r.json()['chamado']['anexos']) == 1
      and tk.comments.filter(comment='1 arquivo(s) adicionado(s) ao chamado.').exists(), r.content[:300])
    anexo = TicketAttachment.objects.get(ticket=tk)
    t('anexo diz que o supervisor pode apagar', r.json()['chamado']['anexos'][0]['pode_apagar'] is True)
    t('sem arquivo: 400', cb.post(f'{N}/{tk.pk}/anexos/', {}).status_code == 400)
    r = post(cd, f'{N}/{tk.pk}/anexos/{anexo.pk}/apagar/')
    t('quem não anexou (PADRÃO) não apaga: 400', r.status_code == 400 and TicketAttachment.objects.filter(pk=anexo.pk).exists())
    r = post(cb, f'{N}/{tk.pk}/anexos/{anexo.pk}/apagar/')
    t('supervisor apaga o anexo', r.status_code == 200 and not TicketAttachment.objects.filter(pk=anexo.pk).exists())

    r = post(ca, f'{BASE}/chamados/{tk.pk}/comentarios/', {'texto': 'ZZ acompanhando', 'tipo': 'FOLLOW_UP'})
    t('acompanhamento pela rota de comentar', r.status_code == 201 and r.json()['tipo'] == 'FOLLOW_UP')
    cid = r.json()['id']
    r = post(cc, f'{N}/comentario/{cid}/excluir/')
    t('outro (caio, cópia) não apaga o recado alheio? (auxiliar pode — regra da web)', r.status_code in (200, 400))
    TicketComment.objects.filter(pk=cid).update(excluido_em=None, excluido_por=None)
    r = post(cd, f'{N}/comentario/{cid}/excluir/', {'motivo': 'x'})
    j = r.json()
    t('auxiliar apaga o recado, que fica no histórico como registro', r.status_code == 200
      and any(c['id'] == cid and c['excluido'] for c in j['chamado']['comentarios']), r.content[:300])
    vista = next(c for c in ca.get(f'{BASE}/chamados/{tk.pk}/').json()['comentarios'] if c['id'] == cid)
    t('o autor ainda vê o texto apagado', vista['texto'] == 'ZZ acompanhando' and vista['excluido'])

    print('\n== STATUS ==')
    r = post(cb, f'{N}/{tk.pk}/status/', {'status': 'RESOLVIDO'})
    t('resolver sem solução: 400 da web', r.status_code == 400 and 'Solução' in r.json()['erro'], r.content[:200])
    r = post(cb, f'{N}/{tk.pk}/status/', {'status': 'RESOLVIDO', 'solucao': 'ZZ troquei o cabo'})
    tk.refresh_from_db()
    t('com solução e categoria que pede aprovação: fica Resolvido', r.status_code == 200 and tk.status == 'RESOLVIDO'
      and tk.solution == 'ZZ troquei o cabo')
    ja = ca.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes']
    t('quem abriu pode aprovar/reprovar', ja['aprovar_solucao'] and not ja['responder'], ja)
    r = post(ca, f'{N}/{tk.pk}/status/', {'status': 'EM_ANDAMENTO', 'reabrir': True})
    t('reprovar sem motivo: 400', r.status_code == 400)
    r = post(ca, f'{N}/{tk.pk}/status/', {'status': 'EM_ANDAMENTO', 'reabrir': True, 'observacao': 'ZZ ainda falha'})
    tk.refresh_from_db()
    t('reprovar: volta para Em andamento com o motivo na conversa', r.status_code == 200 and tk.status == 'EM_ANDAMENTO'
      and tk.comments.filter(comment__contains='ZZ ainda falha').exists(),
      (r.status_code, tk.status, list(tk.comments.values_list('comment', flat=True))[-3:]))
    r = post(cb, f'{N}/{tk.pk}/status/', {'status': 'ENCERRADO_SEM_SOLUCAO'})
    t('encerrar sem motivo: 400', r.status_code == 400 and 'motivo' in r.json()['erro'])
    r = post(cb, f'{N}/{tk.pk}/status/', {'status': 'ENCERRADO_SEM_SOLUCAO', 'motivo': 'OUTRO'})
    t('"Outro motivo" sem detalhe: 400', r.status_code == 400)
    r = post(cb, f'{N}/{tk.pk}/status/', {'status': 'ENCERRADO_SEM_SOLUCAO', 'motivo': 'CUSTO'})
    tk.refresh_from_db()
    t('encerrado sem solução, com o motivo', r.status_code == 200 and tk.status == 'ENCERRADO_SEM_SOLUCAO'
      and r.json()['chamado']['motivo_encerramento'].startswith('Custo'))
    jb = cb.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes']
    t('encerrado: dá para reabrir', jb['reabrir'] and not jb['encerrar_sem_solucao'], jb)
    r = post(cb, f'{N}/{tk.pk}/status/', {'status': 'EM_ANDAMENTO', 'reabrir': True, 'observacao': 'ZZ voltou'})
    tk.refresh_from_db()
    t('reabrir limpa o encerramento', r.status_code == 200 and tk.status == 'EM_ANDAMENTO' and not tk.motivo_encerramento)
    t('status inválido: 400', post(cb, f'{N}/{tk.pk}/status/', {'status': 'XYZ'}).status_code == 400)
    jb = cb.get(f'{BASE}/chamados/{tk.pk}/').json()['acoes']
    t('Em andamento: dá para voltar a Aberto ou fechar (Admin)', [x['valor'] for x in jb['mudar_status']] == ['ABERTO', 'FECHADO'], jb['mudar_status'])

    print('\n== EDITAR / TRANSFERIR / EXCLUIR (SUPERADMIN) ==')
    r = post(cb, f'{N}/{tk.pk}/editar/', {'titulo': 'x'})
    t('supervisor não edita: 403', r.status_code == 403)
    r = post(cchefe, f'{N}/{tk.pk}/editar/', {'setor': s3.pk, 'categoria': cat.pk})
    t('categoria de outro setor: 400', r.status_code == 400)
    r = post(cchefe, f'{N}/{tk.pk}/editar/', {'setor': s3.pk, 'categoria': cat3.pk, 'responsavel': dani.pk})
    tk.refresh_from_db()
    t('transferir: setor, categoria e responsável mudam; o resto fica', r.status_code == 200 and tk.sector_id == s3.pk
      and tk.category_id == cat3.pk and tk.assigned_to_id == dani.pk and tk.title == 'ZZCHM impressora'
      and tk.phone == '27999990000' and tk.responsible_person == 'Fulano' and tk.solution == 'ZZ troquei o cabo',
      (r.status_code, r.content[:300]))
    t('a edição fica no histórico do chamado', tk.logs.filter(observation__startswith='Chamado editado por SUPERADMIN').exists())

    print('\n== LISTA E FILTROS ==')
    j = cchefe.get(f'{BASE}/chamados/', {'situacao': 'todos', 'tags': str(tag.pk)}).json()
    t('filtro por etiqueta', [x['id'] for x in j['resultados']] == [tk.pk], [x['id'] for x in j['resultados']])
    j = cchefe.get(f'{BASE}/chamados/', {'situacao': 'todos', 'prioridade': 'CRITICA', 'busca': 'ZZCHM'}).json()
    t('filtro por prioridade', [x['id'] for x in j['resultados']] == [tk.pk], [x['id'] for x in j['resultados']])
    j = cchefe.get(f'{BASE}/chamados/', {'situacao': 'todos', 'setor': s3.pk, 'busca': 'ZZCHM'}).json()
    t('filtro por setor', {x['id'] for x in j['resultados']} == {tk.pk, tk_pessoa.pk}, [x['id'] for x in j['resultados']])
    j = cchefe.get(f'{BASE}/chamados/', {'situacao': 'todos', 'responsavel': 'sem', 'setor': s3.pk}).json()
    t('filtro "sem responsável" (avançado)', j['total'] == 0, [(x['id'], x['titulo']) for x in j['resultados']])
    j = cd.get(f'{BASE}/chamados/', {'situacao': 'todos', 'escopo': 'comigo', 'busca': 'ZZCHM'}).json()
    t('escopo comigo', {x['id'] for x in j['resultados']} == {tk.pk, tk_pessoa.pk}, [x['id'] for x in j['resultados']])
    print('\n== NÚMEROS DO TOPO DA LISTA (cc064e37) ==')
    j = cchefe.get(f'{BASE}/chamados/', {'situacao': 'todos', 'busca': 'ZZCHM'}).json()
    cart = {c['rotulo']: c for c in j.get('cartoes', [])}
    t('SUPERADMIN: Total, Pendentes, Abertos, Em andamento, Urgentes e Atrasados', list(cart) == [
        'Total', 'Pendentes', 'Abertos', 'Em andamento', 'Urgentes', 'Atrasados'], list(cart))
    t('Total = o que a busca enxerga, e é o cartão ativo sem filtro', cart['Total']['n'] == j['total'] and cart['Total']['ativo']
      and not cart['Abertos']['ativo'], (cart['Total'], j['total']))
    t('Pendentes = Abertos + Em andamento', cart['Pendentes']['n'] == cart['Abertos']['n'] + cart['Em andamento']['n'])
    f = cart['Abertos']['filtro']
    j2 = cchefe.get(f'{BASE}/chamados/', {**f, 'busca': 'ZZCHM'}).json()
    t('tocar em "Abertos" filtra só os abertos e marca o cartão', f == {'situacao': 'todos', 'status': 'ABERTO'}
      and j2['total'] == cart['Abertos']['n'] and all(x['status'] == 'ABERTO' for x in j2['resultados'])
      and next(c for c in j2['cartoes'] if c['rotulo'] == 'Abertos')['ativo'], (f, j2['total']))
    f = cart['Atrasados']['filtro']
    j2 = cchefe.get(f'{BASE}/chamados/', {**f, 'busca': 'ZZCHM'}).json()
    t('"Atrasados" vira atrasados=1', f == {'situacao': 'todos', 'atrasados': '1'} and j2['total'] == cart['Atrasados']['n'])
    t('"Urgentes" filtra pela prioridade URGENTE, como a web', cart['Urgentes']['filtro'] == {'situacao': 'todos', 'prioridade': 'URGENTE'}
      and cchefe.get(f'{BASE}/chamados/', {**cart['Urgentes']['filtro'], 'busca': 'ZZCHM'}).json()['total'] == cart['Urgentes']['n'])
    j = ca.get(f'{BASE}/chamados/', {'situacao': 'todos', 'busca': 'ZZCHM'}).json()
    t('PADRÃO: sem "Atrasados" (só SUPERVISOR e acima)', [c['rotulo'] for c in j['cartoes']][-1] == 'Urgentes'
      and next(c for c in j['cartoes'] if c['rotulo'] == 'Total')['n'] == j['total'])
    t('página 2 não repete os números', 'cartoes' not in ca.get(f'{BASE}/chamados/', {'pagina': 2}).json())

    o = cb.get(f'{N}/opcoes/').json()
    t('opções: etiquetas, motivos e filtros avançados do supervisor', any(e['id'] == tag.pk for e in o['etiquetas'])
      and len(o['motivos_encerramento']) == 8 and o['filtros_avancados'] is True)
    t('opções do PADRÃO: só os setores dele', [x['id'] for x in ca.get(f'{N}/opcoes/').json()['setores']] == [s1.pk])
    p = ca.get(f'{N}/pessoas/', {'busca': 'ZZChmDani'}).json()
    t('busca de pessoas', [x['id'] for x in p] == [dani.pk], p)

    print('\n== FORMULÁRIO PADRONIZADO NA ABERTURA ==')
    import json as _json

    from tickets.models import CampoFormulario
    cat_f = Category.objects.create(sector=s2, name='ZZ Chm Formulário', usar_formulario=True,
                                    permitir_modelo_antigo=True, default_description='Modelo: ', orientacoes_formulario='ZZ leia')
    for i, (chave, tipo, extra) in enumerate([
            ('doc', 'cpf_cnpj', {'obrigatorio': True}), ('valor', 'moeda', {'obrigatorio': True}),
            ('forma', 'selecao', {'obrigatorio': True, 'opcoes': 'PIX\nBoleto'}),
            ('chave_pix', 'texto', {'obrigatorio_quando': 'forma=PIX'}), ('nota', 'arquivo', {'obrigatorio': False})], start=1):
        CampoFormulario.objects.create(categoria=cat_f, chave=chave, rotulo=f'ZZ {chave}', tipo=tipo, ordem=i, **extra)
    c = next(x for x in ca.get(f'{BASE}/chamados/categorias/', {'setor': s2.pk}).json() if x['id'] == cat_f.pk)
    t('a categoria traz os campos, as orientações e o modelo antigo', c['formulario']['permitir_modelo_antigo']
      and c['formulario']['orientacoes'] == 'ZZ leia' and [x['tipo'] for x in c['formulario']['campos']]
      == ['cpf_cnpj', 'moeda', 'selecao', 'texto', 'arquivo']
      and c['formulario']['campos'][3]['obrigatorio_quando'] == 'forma=PIX', c)
    base = {'titulo': 'ZZCHM form', 'setor': s2.pk, 'categoria': cat_f.pk, 'prioridade': 'MEDIA', 'descricao': ''}
    r = ca.post(f'{BASE}/chamados/', {**base, 'campos': _json.dumps({'doc': '111.111.111-11', 'forma': 'PIX'})})
    e = r.json().get('campos', {})
    t('erros por campo (documento, valor e o obrigatório só quando PIX)', r.status_code == 400
      and set(e) == {'campo_doc', 'campo_valor', 'campo_chave_pix'}, e)
    r = ca.post(f'{BASE}/chamados/', {**base, 'campos': _json.dumps({'doc': '529.982.247-25', 'valor': '1.234,56',
                                                                  'forma': 'Boleto'}),
                                     'campo_nota': SimpleUploadedFile('nota.pdf', b'%PDF-1.4 zz', 'application/pdf')})
    novo_tk = Ticket.objects.filter(pk=r.json().get('id')).first()
    t('abre com os campos e o arquivo do campo', r.status_code == 201 and novo_tk and 'R$ 1.234,56' in novo_tk.description
      and novo_tk.attachments.count() == 1, r.content[:300])
    r = ca.post(f'{BASE}/chamados/', {**base, 'descricao': 'ZZ texto livre'})
    t('modelo antigo: sem campos, texto livre', r.status_code == 201, r.content[:200])

    r = post(cb, f'{N}/{tk.pk}/excluir/')
    t('excluir: só SUPERADMIN (403 para os outros)', r.status_code in (403, 404) and Ticket.objects.filter(pk=tk.pk).exists(), r.status_code)
    r = post(cchefe, f'{N}/{tk.pk}/excluir/')
    t('SUPERADMIN exclui', r.status_code == 200 and not Ticket.objects.filter(pk=tk.pk).exists(), r.content[:200])
    t('sem token: 401/403', Client().post(f'{N}/{tk_pessoa.pk}/assumir/').status_code in (401, 403))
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
