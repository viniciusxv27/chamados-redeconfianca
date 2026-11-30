"""Checklists no app — gestão (/api/mobile/v1/m/checklists/…): atribuir, modelos, aprovações,
atribuições pendentes, aprovadores, execuções do admin, relatório e exportar.

Tudo dentro de uma transação desfeita no fim (nada gravado), caches em memória antes do setup,
arquivos num storage em memória (nada sobe para o MinIO) e todo envio externo trocado por dublê
que anota e falha. As ações "em lote" que pegam todos os setores de quem é gestor rodam com o
recorte de setores do teste (dublê de get_user_visible_sector_ids), para não tocar linha real.
"""
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
# Caches em memória ANTES do setup: o 'default' é o Redis remoto compartilhado (clear() nele = FLUSHDB).
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client
from django.utils import timezone

from checklists.models import (ChecklistAssignment, ChecklistAssignmentApprover, ChecklistExecution,
                               ChecklistPendingAssignment, ChecklistTask, ChecklistTaskEvidence,
                               ChecklistTaskExecution, ChecklistTaskInstructionMedia, ChecklistTemplate)
from checklists.views import create_executions_for_assignment
from communications.models import CommunicationGroup
from users.models import Sector

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/checklists'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:400]}')


# Nada sobe para o MinIO.
memoria = InMemoryStorage()
ChecklistTaskEvidence._meta.get_field('file').storage = memoria
ChecklistTaskInstructionMedia._meta.get_field('file').storage = memoria
for campo in ('instruction_image', 'instruction_video', 'instruction_document'):
    ChecklistTask._meta.get_field(campo).storage = memoria

envios = []


def _envio(nome):
    def falso(*a, **k):
        envios.append(nome)
        raise RuntimeError(f'{nome} desligado no teste')
    return falso


dubles = [mock.patch(alvo, side_effect=_envio(alvo)) for alvo in (
    'django.core.mail.EmailMessage.send',
    'requests.post',
    'api_mobile.push._enfileirar',
    'core.zapi.send_whatsapp_message',
)]
for d in dubles:
    d.start()

hoje = timezone.localdate()
ontem = hoje - timedelta(days=1)

marcador = transaction.atomic()
marcador.__enter__()
try:
    loja = Sector.objects.create(name='ZZ Loja Gestao Checklist')
    loja2 = Sector.objects.create(name='ZZ Loja Gestao Checklist 2')
    sessoes_antes = Session.objects.count()

    def novo(apelido, hierarquia='PADRAO', setor=loja):
        return User.objects.create_user(
            username=f'zzchg.{apelido}', email=f'zzchg.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZG{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

    gerentes = CommunicationGroup.objects.filter(name__iexact='GERENTES').first()
    executor = novo('executor')
    outro = novo('outro', setor=loja2)
    supervisor = novo('supervisor', 'SUPERVISOR')
    atribuidor = novo('atribuidor', 'ADMINISTRATIVO')
    chefe = novo('chefe', 'SUPERADMIN')
    if gerentes is None:
        gerentes = CommunicationGroup.objects.create(name='GERENTES', created_by=supervisor)
    gerentes.members.add(executor, outro)
    grupo = CommunicationGroup.objects.create(name='ZZ Grupo Checklist Gestao', created_by=chefe)
    grupo.members.add(executor, outro)

    modelo = ChecklistTemplate.objects.create(name='ZZ Fechamento do caixa', sector=loja, created_by=atribuidor)
    t1 = ChecklistTask.objects.create(template=modelo, title='ZZ Contar o caixa', order=1, is_required=True)
    t2 = ChecklistTask.objects.create(template=modelo, title='ZZ Porta trancada?', order=2, is_required=True, task_type='yes_no')

    def atribuir(pessoa, datas, por=atribuidor, tpl=modelo):
        a = ChecklistAssignment.objects.create(template=tpl, assigned_to=pessoa, assigned_by=por,
                                               schedule_type='custom', period='morning',
                                               custom_dates=[d.isoformat() for d in datas],
                                               start_date=min(datas), end_date=max(datas))
        create_executions_for_assignment(a)
        return a

    a_exec = atribuir(executor, [ontem, hoje])
    a_outro = atribuir(outro, [hoje])
    ex_hoje = ChecklistExecution.objects.get(assignment=a_exec, execution_date=hoje)
    ex_ontem = ChecklistExecution.objects.get(assignment=a_exec, execution_date=ontem)
    ex_outro = ChecklistExecution.objects.get(assignment=a_outro)

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'android'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    ce, co, cs, ca, cc = (entrar(u) for u in (executor, outro, supervisor, atribuidor, chefe))
    J = {'content_type': 'application/json'}
    so_zz = mock.patch('checklists.views.get_user_visible_sector_ids', return_value=[loja.pk, loja2.pk])

    print('== O QUE CADA UM PODE ==')
    g = ce.get(f'{M}/gestao/').json()
    t('executor (PADRÃO com setor): só atribuir', g['pode']['atribuir'] and not g['pode']['modelos']
      and not g['pode']['aprovar'] and not g['pode']['aprovadores'], g)
    g = cs.get(f'{M}/gestao/').json()
    t('supervisor: modelos, aprovar, relatório, execuções', all(g['pode'][k] for k in ('modelos', 'aprovar', 'relatorio', 'execucoes', 'exportar'))
      and not g['pode']['aprovadores'], g)
    g = cc.get(f'{M}/gestao/').json()
    t('SUPERADMIN: aprovadores e atribuições pendentes', g['pode']['aprovadores'] and g['pode']['atribuicoes_pendentes']
      and g['pode']['decidir_pendentes'], g)
    t('detalhe: supervisor pode aprovar, executor não',
      cs.get(f'{M}/execucoes/{ex_hoje.pk}/').json()['pode_aprovar'] is True
      and ce.get(f'{M}/execucoes/{ex_hoje.pk}/').json()['pode_aprovar'] is False)

    print('\n== MODELOS ==')
    t('executor: lista de modelos 403', ce.get(f'{M}/modelos/').status_code == 403)
    r = cs.get(f'{M}/modelos/', {'busca': 'ZZ Fechamento'})
    t('supervisor: lista com busca', r.status_code == 200 and [x['id'] for x in r.json()['resultados']] == [modelo.pk]
      and 'setores' in r.json(), r.content[:300])
    corpo = {'nome': 'ZZ Modelo novo app', 'descricao': 'desc', 'setor': loja.pk, 'tarefas': [
        {'titulo': 'ZZ Tarefa A', 'tipo': 'normal', 'pontos': 3, 'obrigatoria': True},
        {'titulo': 'ZZ Tarefa B', 'tipo': 'yes_no', 'obrigatoria': False},
        {'titulo': 'ZZ Tarefa C', 'tipo': 'dropdown', 'obrigatoria': True}]}
    t('executor não cria modelo', ce.post(f'{M}/modelos/novo/', corpo, **J).status_code == 403)
    r = cs.post(f'{M}/modelos/novo/', corpo, **J)
    novo_m = ChecklistTemplate.objects.filter(name='ZZ Modelo novo app').first()
    t('cria pela view do portal', r.status_code == 200 and novo_m is not None, r.content[:300])
    tarefas = list(novo_m.tasks.order_by('order')) if novo_m else []
    t('tarefas com tipo, pontos e obrigatória', [(x.title, x.task_type, x.points, x.is_required) for x in tarefas]
      == [('ZZ Tarefa A', 'normal', 3, True), ('ZZ Tarefa B', 'yes_no', 0, False), ('ZZ Tarefa C', 'dropdown', 0, True)], tarefas)
    t('sem tarefa: 400', cs.post(f'{M}/modelos/novo/', {**corpo, 'tarefas': []}, **J).status_code == 400)
    t('sem setor: 400', cs.post(f'{M}/modelos/novo/', {**corpo, 'setor': None}, **J).status_code == 400)
    import json as _json
    foto = SimpleUploadedFile('instrucao.jpg', b'\xff\xd8\xff\xe0' + b'0' * 64, content_type='image/jpeg')
    r = cs.post(f'{M}/modelos/novo/', {'dados': _json.dumps({**corpo, 'nome': 'ZZ Modelo com foto'}), 'task_images_0[]': foto})
    com_foto = ChecklistTemplate.objects.filter(name='ZZ Modelo com foto').first()
    t('multipart: material de instrução sobe', r.status_code == 200 and com_foto is not None
      and ChecklistTaskInstructionMedia.objects.filter(task__template=com_foto, media_type='image').count() == 1, r.content[:300])
    d = cs.get(f'{M}/modelos/{com_foto.pk}/').json() if com_foto else {}
    t('detalhe do modelo: tarefas e materiais', d.get('tarefas') and d['tarefas'][0]['materiais'][0]['tipo'] == 'image'
      and d['pode_editar'] is True, d)
    t('executor vê o modelo do setor dele (atribuir), sem editar',
      ce.get(f'{M}/modelos/{modelo.pk}/').status_code == 200 and ce.get(f'{M}/modelos/{modelo.pk}/').json()['pode_editar'] is False)
    t('outro (loja2) não vê modelo da loja: 404', co.get(f'{M}/modelos/{modelo.pk}/').status_code == 404)
    # Duplicar = criar com as tarefas do modelo.
    base_d = cs.get(f'{M}/modelos/{modelo.pk}/').json()
    r = cs.post(f'{M}/modelos/novo/', {'nome': f'Cópia de {base_d["nome"]}', 'setor': base_d['setor_id'], 'descricao': base_d['descricao'],
                                       'tarefas': [{'titulo': x['titulo'], 'tipo': x['tipo'], 'pontos': x['pontos'],
                                                    'obrigatoria': x['obrigatoria'], 'descricao': x['descricao']} for x in base_d['tarefas']]}, **J)
    copia = ChecklistTemplate.objects.filter(name='Cópia de ZZ Fechamento do caixa').first()
    t('duplicar: cópia com as mesmas tarefas', r.status_code == 200 and copia and
      list(copia.tasks.order_by('order').values_list('title', 'task_type')) == [('ZZ Contar o caixa', 'normal'), ('ZZ Porta trancada?', 'yes_no')])
    # Editar com respostas gravadas → pede confirmação.
    edicao = {'nome': 'ZZ Fechamento do caixa', 'setor': loja.pk, 'ativo': True,
              'tarefas': [{'titulo': 'ZZ Contar o caixa', 'tipo': 'normal', 'obrigatoria': True}]}
    r = cs.post(f'{M}/modelos/{modelo.pk}/editar/', edicao, **J)
    t('editar com respostas gravadas: 409 pedindo confirmação', r.status_code == 409 and r.json()['perde']['respostas_gravadas'] > 0, r.content[:300])
    t('nada mudou sem confirmar', modelo.tasks.count() == 2)
    r = cs.post(f'{M}/modelos/{novo_m.pk}/editar/', {**edicao, 'nome': 'ZZ Modelo novo app editado', 'ativo': False}, **J)
    novo_m.refresh_from_db()
    t('editar modelo sem uso: salva (nome, inativo, 1 tarefa)', r.status_code == 200 and novo_m.name == 'ZZ Modelo novo app editado'
      and novo_m.is_active is False and novo_m.tasks.count() == 1, r.content[:300])
    t('executor não edita', ce.post(f'{M}/modelos/{novo_m.pk}/editar/', {**edicao, 'confirmar': True}, **J).status_code == 403)
    r = cs.post(f'{M}/modelos/{modelo.pk}/excluir/')
    t('excluir com atribuição ativa: recusa (regra da web)', r.status_code == 400 and ChecklistTemplate.objects.filter(pk=modelo.pk).exists(), r.content[:300])
    r = cs.post(f'{M}/modelos/{novo_m.pk}/excluir/')
    t('excluir modelo sem uso', r.status_code == 200 and not ChecklistTemplate.objects.filter(pk=novo_m.pk).exists(), r.content[:300])

    print('\n== ATRIBUIR ==')
    o = ce.get(f'{M}/atribuir/opcoes/').json()
    ids_modelos = [x['id'] for x in o['modelos']]
    t('opções: modelo do setor, agendas e período; PADRÃO precisa de aprovação',
      modelo.pk in ids_modelos and o['precisa_aprovacao'] is True and {a['valor'] for a in o['agendas']} >= {'custom', 'daily'}, o.get('agendas'))
    t('SUPERADMIN não precisa de aprovação', cc.get(f'{M}/atribuir/opcoes/').json()['precisa_aprovacao'] is False)
    r = ce.get(f'{M}/atribuir/pessoas/', {'q': 'ZZGOutro'}).json()
    t('busca de pessoas (2+ letras)', [p['id'] for p in r['pessoas']] == [outro.pk], r)
    r = ce.get(f'{M}/atribuir/grupos/{grupo.pk}/').json()
    t('membros do grupo', {p['id'] for p in r['membros']} == {executor.pk, outro.pk} and r['total'] == 2, r)
    amanha = hoje + timedelta(days=1)
    pedido = {'modelos': [modelo.pk], 'tipo': 'user', 'pessoa': outro.pk, 'agenda': 'custom', 'periodo': 'afternoon',
              'datas': [amanha.isoformat()]}
    antes = ChecklistAssignment.objects.filter(assigned_to=outro).count()
    r = ce.post(f'{M}/atribuir/', pedido, **J)
    pend = ChecklistPendingAssignment.objects.filter(assigned_to=outro, assigned_by=executor, status='pending').first()
    t('PADRÃO atribui: vira pendente de aprovação', r.status_code == 200 and r.json()['aguardando_aprovacao'] is True and pend is not None
      and ChecklistAssignment.objects.filter(assigned_to=outro).count() == antes, r.content[:300])
    r = cc.post(f'{M}/atribuir/', {**pedido, 'tipo': 'group', 'grupo': grupo.pk, 'pessoa': None}, **J)
    t('SUPERADMIN atribui ao grupo: cria direto com execuções', r.status_code == 200 and r.json()['aguardando_aprovacao'] is False
      and ChecklistExecution.objects.filter(assignment__assigned_by=chefe, execution_date=amanha, period='afternoon').count() == 2, r.content[:300])
    r = ce.post(f'{M}/atribuir/', {**pedido, 'modelos': []}, **J)
    t('sem modelo: 400 com a mensagem do portal', r.status_code == 400 and 'obrigatórios' in r.json()['erro'], r.content[:200])
    r = ce.post(f'{M}/atribuir/', {**pedido, 'agenda': 'daily', 'datas': []}, **J)
    t('sem datas de início/fim: 400', r.status_code == 400, r.content[:200])

    print('\n== ATRIBUIÇÕES PENDENTES ==')
    t('executor não abre a fila: 403', ce.get(f'{M}/atribuicoes-pendentes/').status_code == 403)
    r = cc.get(f'{M}/atribuicoes-pendentes/').json()
    t('SUPERADMIN vê a pendente', pend.pk in [p['id'] for p in r['pendentes']] and r['pode_decidir'] is True)
    r = cc.post(f'{M}/atribuicoes-pendentes/{pend.pk}/aprovar/')
    pend.refresh_from_db()
    t('aprovar cria a atribuição de verdade', r.status_code == 200 and pend.status == 'approved'
      and ChecklistExecution.objects.filter(assignment__assigned_to=outro, assignment__assigned_by=executor, execution_date=amanha).exists(), r.content[:300])
    p2 = ChecklistPendingAssignment.objects.create(template=modelo, assigned_to=executor, assigned_by=outro, schedule_type='custom',
                                                   period='morning', start_date=amanha, end_date=amanha, custom_dates=[amanha.isoformat()])
    r = cc.post(f'{M}/atribuicoes-pendentes/{p2.pk}/reprovar/', {'motivo': 'ZZ não precisa'}, **J)
    p2.refresh_from_db()
    t('rejeitar com motivo', r.status_code == 200 and p2.status == 'rejected' and p2.rejection_reason == 'ZZ não precisa', r.content[:300])
    t('aprovador sem papel: supervisor não decide (403)', cs.post(f'{M}/atribuicoes-pendentes/{p2.pk}/aprovar/').status_code in (403, 404))

    print('\n== APROVADORES ==')
    t('supervisor não abre aprovadores: 403', cs.get(f'{M}/aprovadores/').status_code == 403)
    r = cc.post(f'{M}/aprovadores/adicionar/', {'pessoa': supervisor.pk, 'setor': loja.pk}, **J)
    ap = ChecklistAssignmentApprover.objects.filter(user=supervisor, sector=loja, is_active=True).first()
    t('SUPERADMIN adiciona aprovador da loja', r.status_code == 200 and ap is not None, r.content[:300])
    t('repetido: 400', cc.post(f'{M}/aprovadores/adicionar/', {'pessoa': supervisor.pk, 'setor': loja.pk}, **J).status_code == 400)
    lista = cc.get(f'{M}/aprovadores/').json()
    t('lista e disponíveis', ap.pk in [a['id'] for a in lista['aprovadores']]
      and supervisor.pk not in [p['id'] for p in lista['disponiveis']])
    t('agora o supervisor (aprovador da loja) pula a aprovação', cs.get(f'{M}/atribuir/opcoes/').json()['precisa_aprovacao'] is False)
    p3 = ChecklistPendingAssignment.objects.create(template=modelo, assigned_to=executor, assigned_by=outro, schedule_type='custom',
                                                   period='morning', start_date=amanha, end_date=amanha, custom_dates=[amanha.isoformat()])
    t('aprovador da loja vê a pendente da loja', p3.pk in [p['id'] for p in cs.get(f'{M}/atribuicoes-pendentes/').json()['pendentes']])
    r = cc.post(f'{M}/aprovadores/{ap.pk}/remover/')
    t('remover aprovador', r.status_code == 200 and not ChecklistAssignmentApprover.objects.filter(pk=ap.pk).exists(), r.content[:200])

    print('\n== DIA E DESATRIBUIR ==')
    r = cs.get(f'{M}/dia/', {'data': hoje.isoformat()})
    itens = {i['id']: i for i in r.json().get('itens', [])}
    t('agenda do dia: supervisor vê', r.status_code == 200 and ex_hoje.pk in itens and itens[ex_hoje.pk]['pode_desatribuir'] is False, r.content[:200])
    t('executor: agenda do dia 403', ce.get(f'{M}/dia/', {'data': hoje.isoformat()}).status_code == 403)
    t('quem não atribuiu não desatribui (403)', cs.post(f'{M}/atribuicoes/{a_outro.pk}/desatribuir/').status_code == 403)
    r = ca.post(f'{M}/atribuicoes/{a_outro.pk}/desatribuir/')
    a_outro.refresh_from_db()
    t('quem atribuiu desatribui (fica inativa)', r.status_code == 200 and a_outro.is_active is False, r.content[:200])

    print('\n== APROVAÇÕES ==')
    ChecklistExecution.objects.filter(pk__in=[ex_hoje.pk, ex_ontem.pk]).update(status='awaiting_approval', submitted_at=timezone.now())
    t('executor não abre aprovações: 403', ce.get(f'{M}/aprovacoes/').status_code == 403)
    r = cs.get(f'{M}/aprovacoes/', {'modelo': modelo.pk}).json()
    t('fila: os dois aguardando', {e['id'] for e in r['resultados']} == {ex_hoje.pk, ex_ontem.pk} and r['totais']['aguardando'] >= 2, r)
    r = cs.post(f'{M}/execucoes/{ex_hoje.pk}/aprovar/')
    ex_hoje.refresh_from_db()
    t('aprovar checklist', r.status_code == 200 and ex_hoje.status == 'completed' and r.json()['execucao']['status'] == 'completed', r.content[:300])
    t('aprovar de novo: 400 (não está aguardando)', cs.post(f'{M}/execucoes/{ex_hoje.pk}/aprovar/').status_code == 400)
    r = cs.post(f'{M}/execucoes/{ex_ontem.pk}/reprovar/', {'motivo': 'ZZ faltou foto'}, **J)
    ex_ontem.refresh_from_db()
    nota = ex_ontem.task_executions.first().notes
    t('reprovar volta para correção com o motivo', r.status_code == 200 and ex_ontem.status == 'in_progress' and 'ZZ faltou foto' in nota, r.content[:300])
    t('executor não aprova o próprio', ce.post(f'{M}/execucoes/{ex_ontem.pk}/aprovar/').status_code == 400)
    te = ChecklistTaskExecution.objects.get(execution=ex_hoje, task=t1)
    r = cs.post(f'{M}/tarefas/{te.pk}/reprovar/', {'motivo': 'ZZ refazer'}, **J)
    te.refresh_from_db()
    t('reprovar tarefa', r.status_code == 200 and te.approval_status == 'rejected' and te.approval_notes == 'ZZ refazer', r.content[:300])
    r = cs.post(f'{M}/tarefas/{te.pk}/aprovar/')
    te.refresh_from_db()
    t('aprovar tarefa', r.status_code == 200 and te.approval_status == 'approved' and te.approved_by_id == supervisor.pk)
    r = cs.post(f'{M}/tarefas/{te.pk}/desfazer/')
    te.refresh_from_db()
    aprov = next(x for x in r.json()['execucao']['tarefas'] if x['id'] == te.pk)['aprovacao']['status'] if r.status_code == 200 else None
    t('desfazer volta a pendente (e devolve o detalhe)', te.approval_status == 'pending' and aprov == 'pending', r.content[:300])
    t('executor não aprova tarefa', ce.post(f'{M}/tarefas/{te.pk}/aprovar/').status_code == 400)
    ex2 = ChecklistExecution.objects.create(assignment=a_exec, execution_date=hoje - timedelta(days=3), period='morning',
                                            status='awaiting_approval', submitted_at=timezone.now())
    ex3 = ChecklistExecution.objects.create(assignment=a_exec, execution_date=hoje - timedelta(days=4), period='morning',
                                            status='awaiting_approval', submitted_at=timezone.now())
    with so_zz:
        r = cs.post(f'{M}/aprovacoes/aprovar-todos/')
    ex2.refresh_from_db()
    ex3.refresh_from_db()
    t('aprovar todos (recorte da loja)', r.status_code == 200 and ex2.status == 'completed' and ex3.status == 'completed', r.content[:300])
    ChecklistExecution.objects.filter(pk__in=[ex2.pk, ex3.pk]).update(status='awaiting_approval')
    with so_zz:
        r = cs.post(f'{M}/aprovacoes/reprovar-todos/', {'motivo': 'ZZ lote'}, **J)
    ex2.refresh_from_db()
    t('reprovar todos', r.status_code == 200 and ex2.status == 'in_progress', r.content[:300])

    print('\n== EXECUÇÕES DO ADMIN ==')
    filtro = {'modelo': modelo.pk, 'de': (hoje - timedelta(days=10)).isoformat(), 'ate': (hoje + timedelta(days=2)).isoformat()}
    r = cs.get(f'{M}/admin/execucoes/', filtro)
    lista = r.json()
    t('lista filtrada com números e opções', r.status_code == 200 and lista['totais']['total'] == lista['total'] >= 4
      and 'pessoas' in lista and 'modelos' in lista, r.content[:300])
    t('executor: 403', ce.get(f'{M}/admin/execucoes/').status_code == 403)
    # Duplicada: outra atribuição do mesmo modelo/pessoa/dia/turno.
    a_dup = atribuir(executor, [hoje - timedelta(days=5)])
    a_dup2 = atribuir(executor, [hoje - timedelta(days=5)])
    with so_zz:
        r = cs.post(f'{M}/admin/execucoes/excluir-duplicadas/', filtro, **J)
    t('excluir duplicadas mantém a mais nova', r.status_code == 200 and r.json().get('deleted_count', 0) >= 1
      and ChecklistExecution.objects.filter(assignment__in=[a_dup, a_dup2]).count() == 1, r.content[:300])
    r = cs.post(f'{M}/admin/execucoes/excluir/', {'ids': [ex3.pk]}, **J)
    t('excluir escolhidas', r.status_code == 200 and not ChecklistExecution.objects.filter(pk=ex3.pk).exists(), r.content[:300])
    filtro_amanha = {'modelo': modelo.pk, 'de': amanha.isoformat(), 'ate': amanha.isoformat()}
    with so_zz:
        total = cs.get(f'{M}/admin/execucoes/', filtro_amanha).json()['total']
        r1 = cs.post(f'{M}/admin/execucoes/excluir-filtradas/', {**filtro_amanha, 'total': total + 1}, **J)
        no_banco = ChecklistExecution.objects.filter(assignment__template=modelo, execution_date=amanha).count()
        r2 = cs.post(f'{M}/admin/execucoes/excluir-filtradas/', {**filtro_amanha, 'total': total}, **J)
    t('excluir filtradas: total diferente → 409 e nada some', r1.status_code == 409 and no_banco == total,
      (r1.content[:200], no_banco, total))
    t('excluir filtradas com o total confirmado', total > 0 and r2.status_code == 200
      and not ChecklistExecution.objects.filter(assignment__template=modelo, execution_date=amanha).exists(), r2.content[:200])

    print('\n== RELATÓRIO E EXPORTAR ==')
    r = cs.get(f'{M}/relatorio/', filtro)
    linhas = {x['pessoa']['id']: x for x in r.json().get('pessoas', [])}
    t('relatório por pessoa', r.status_code == 200 and executor.pk in linhas and linhas[executor.pk]['feitos'] >= 1
      and r.json()['totais']['total'] == sum(x['total'] for x in linhas.values()), r.content[:300])
    t('executor: relatório 403', ce.get(f'{M}/relatorio/').status_code == 403)
    r = cs.get(f'{M}/exportar/', filtro)
    texto = r.content.decode('utf-8-sig') if r.status_code == 200 else ''
    t('exportar: CSV do portal', r.status_code == 200 and r['Content-Type'].startswith('text/csv')
      and 'ZZ Fechamento do caixa' in texto and 'attachment' in r['Content-Disposition'], r.content[:200])
    t('executor: exportar 403', ce.get(f'{M}/exportar/').status_code == 403)

    print('\n== SEM EFEITO COLATERAL ==')
    t('nenhum envio externo', envios == [], envios)
    t('a API não criou sessão web', Session.objects.count() == sessoes_antes)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for d in dubles:
        d.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
