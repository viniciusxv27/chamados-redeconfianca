"""Impulso (01/12/2026): meta que sai de "Concluída" volta a poder ser aprovada normalmente.

Pedido: "em /impulso/metas tudo que for aprovado do mes passado, até sexta feira, deve ser aprovado
normalmente. Exemplo: Meta 6530 e 6514". As duas (prazo em novembro) foram avaliadas em 01/12 e depois
tiradas da coluna Concluída; as notas antigas ficaram gravadas, o "Avaliar" sumiu da tela (ela só mostra o
formulário para meta sem nota) e a nota desfeita ainda contava na pontuação.

O que este teste cobre:
- meta com prazo no mês passado, avaliada hoje: conclui e conta no mês do prazo;
- tirar da Concluída (status pelo Kanban) apaga a avaliação; o "Avaliar" volta e aprova de novo;
- entregar de novo uma meta concluída também apaga a avaliação;
- mover entre colunas abertas não mexe em nada da avaliação (não há);
- a pontuação do mês não conta nota de meta reaberta.

Roda contra o Postgres, em transação desfeita; cache LocMem. Nada é gravado.
"""
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-rav'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-rav-2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from communications.models import CommunicationGroup
from impulso import scoring
from impulso.models import Meta
from users.models import Sector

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
    loja = Sector.objects.create(name='ZZ Loja Reabrir')
    gestor = User.objects.create_user(username='zzrav.gestor', email='zzrav.gestor@exemplo-teste.local',
                                      password='x', first_name='ZZ', last_name='Gestor', sector=loja)
    colab = User.objects.create_user(username='zzrav.colab', email='zzrav.colab@exemplo-teste.local',
                                     password='x', first_name='ZZ', last_name='Colab', sector=loja)
    chefe = User.objects.create_user(username='zzrav.chefe', email='zzrav.chefe@exemplo-teste.local',
                                     password='x', first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN',
                                     sector=loja)
    adm = CommunicationGroup.objects.create(name='ESCRITÓRIO (ADM)', created_by=gestor)
    for p in (gestor, colab, chefe):
        p.communication_groups.add(adm)

    hoje = timezone.localdate()
    fim_mes_passado = hoje.replace(day=1) - timedelta(days=1)
    inicio_mes_passado = fim_mes_passado.replace(day=1)
    meta = Meta.objects.create(gestor=gestor, colaborador=colab, titulo='ZZ Meta do mês passado', descricao='ZZ',
                               prazo=fim_mes_passado, created_by=gestor, status=Meta.Status.ENTREGUE,
                               entregue_em=timezone.now())
    cg = Client(); cg.force_login(gestor)
    cc = Client(); cc.force_login(colab)
    cs = Client(); cs.force_login(chefe)
    url = f'/impulso/metas/{meta.id}/'

    print('== META DO MÊS PASSADO, AVALIADA HOJE ==')
    t('o "Avaliar" aparece', 'name="nota_qualidade"' in cg.get(url).content.decode())
    cg.post(url + 'avaliar/', {'nota_qualidade': '5', 'nota_prazo': '5'})
    meta.refresh_from_db()
    t('conclui normalmente', meta.status == Meta.Status.CONCLUIDA and meta.nota_qualidade == 5)
    nota = scoring._nota_metas(colab, inicio_mes_passado, fim_mes_passado)
    t('e conta no mês do prazo (concluída e com nota)', nota[0] > 0 and nota[1] > 0, nota[:4])

    print('\n== TIRAR DA CONCLUÍDA ==')
    r = cs.post(url + 'status/', {'status': 'EM_ANDAMENTO'})
    meta.refresh_from_db()
    t('o SUPERADMIN tira da Concluída', r.status_code == 200 and meta.status == Meta.Status.EM_ANDAMENTO,
      (r.status_code, meta.status))
    t('e a avaliação antiga sai junto', meta.nota_qualidade is None and meta.nota_prazo is None
      and meta.avaliado_em is None and meta.avaliado_por_id is None and meta.avaliacao_comentario == '')
    nota = scoring._nota_metas(colab, inicio_mes_passado, fim_mes_passado)
    t('a pontuação não conta mais a nota desfeita', nota[0] == 0 and nota[1] == 0, nota[:4])
    cc.post(url + 'entregar/', {})
    meta.refresh_from_db()
    t('o colaborador entrega de novo', meta.status == Meta.Status.ENTREGUE)
    html = cs.get(url).content.decode()
    t('o "Avaliar" volta para quem avalia', 'name="nota_qualidade"' in html)
    cs.post(url + 'avaliar/', {'nota_qualidade': '4', 'nota_prazo': '3'})
    meta.refresh_from_db()
    t('e aprova de novo normalmente', meta.status == Meta.Status.CONCLUIDA and meta.nota_qualidade == 4
      and meta.nota_prazo == 3 and meta.avaliado_por_id == chefe.id)

    print('\n== ENTREGAR DE NOVO UMA CONCLUÍDA ==')
    cc.post(url + 'entregar/', {})
    meta.refresh_from_db()
    t('volta para Entregue sem a avaliação antiga', meta.status == Meta.Status.ENTREGUE
      and meta.nota_qualidade is None and meta.avaliado_em is None)
    t('e o "Avaliar" aparece', 'name="nota_qualidade"' in cg.get(url).content.decode())

    print('\n== ENTRE COLUNAS ABERTAS ==')
    outra = Meta.objects.create(gestor=gestor, colaborador=colab, titulo='ZZ Aberta', descricao='ZZ',
                                prazo=hoje + timedelta(days=3), created_by=gestor)
    r = cc.post(f'/impulso/metas/{outra.id}/status/', {'status': 'EM_ANDAMENTO'})
    outra.refresh_from_db()
    t('A fazer → Em andamento continua igual', r.status_code == 200 and outra.status == Meta.Status.EM_ANDAMENTO)

    print('\n== SUPERADMIN QUE CRIOU MOVE PARA QUALQUER COLUNA ==')
    r = cs.post(f'/impulso/metas/{outra.id}/status/', {'status': 'CONCLUIDA'})
    outra.refresh_from_db()
    t('SUPERADMIN que não criou a meta não joga em Concluída', r.status_code == 400 and outra.status == Meta.Status.EM_ANDAMENTO)
    dele = Meta.objects.create(gestor=gestor, colaborador=colab, titulo='ZZ Do chefe', descricao='ZZ',
                               prazo=hoje + timedelta(days=3), created_by=chefe)
    r = cs.post(f'/impulso/metas/{dele.id}/status/', {'status': 'CONCLUIDA'})
    dele.refresh_from_db()
    t('SUPERADMIN que criou joga em Concluída', r.status_code == 200 and dele.status == Meta.Status.CONCLUIDA, r.content[:200])
    r = cs.post(f'/impulso/metas/{dele.id}/status/', {'status': 'A_FAZER'})
    dele.refresh_from_db()
    t('e tira de Concluída para A fazer', r.status_code == 200 and dele.status == Meta.Status.A_FAZER)
    r = cg.post(f'/impulso/metas/{dele.id}/status/', {'status': 'CONCLUIDA'})
    dele.refresh_from_db()
    t('o gestor continua sem jogar em Concluída', r.status_code == 400 and dele.status == Meta.Status.A_FAZER)
    cs.post(f'/impulso/metas/{dele.id}/status/', {'status': 'CONCLUIDA'})
    from django.template.loader import render_to_string
    from django.test import RequestFactory
    rq = RequestFactory().get('/impulso/metas/'); rq.user = chefe
    card = render_to_string('impulso/_card_meta.html', {'m': dele, 'col': {'status': 'CONCLUIDA'},
                                                        'eu_superadmin': True, 'user': chefe}, request=rq)
    t('no Kanban o card concluído dele fica arrastável', 'data-livre="1"' in card and 'draggable="true"' in card)
    rq.user = gestor
    card = render_to_string('impulso/_card_meta.html', {'m': dele, 'col': {'status': 'CONCLUIDA'},
                                                        'eu_superadmin': False, 'user': gestor}, request=rq)
    t('para os outros o concluído segue parado', 'data-livre' not in card and 'draggable="false"' in card)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
