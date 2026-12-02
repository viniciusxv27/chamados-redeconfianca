"""Escala: pessoa que ainda não está no portal entra na semana só pelo nome (02/12/2026).

Pedido: "Tem gente que ainda não está no portal, adicione uma função para adicionar somente o nome
para adicionar naquela escala da semana".

Tudo numa transação desfeita, com cache LocMem.
"""
import os
import sys
from datetime import date, time, timedelta

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-avulsa'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-avulsa-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client

from tangerino.models import Escala, EscalaDia
from tangerino import pendencias  # noqa: F401  (só garante que o módulo carrega com o campo novo)
from communications.models import CommunicationGroup
from users.models import Sector, User

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


with transaction.atomic():
    setor = Sector.objects.create(name='ZZ Setor Escala Sem Cadastro')
    outro_setor = Sector.objects.create(name='ZZ Outro Setor Escala')
    gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')
    gerente = User.objects.create_user(username='esc.avulsa.ger', email='esc.avulsa.ger@exemplo-teste.local',
                                       password='S3nha!teste', first_name='Gerente', last_name='Avulsa',
                                       hierarchy='PADRAO')
    colab = User.objects.create_user(username='esc.avulsa.col', email='esc.avulsa.col@exemplo-teste.local',
                                     password='S3nha!teste', first_name='Colab', last_name='Avulsa',
                                     hierarchy='PADRAO')
    for u in (gerente, colab):
        u.sector = setor
        u.save(update_fields=['sector'])
    gerente.communication_groups.add(gerentes)
    # Pessoa sem cadastro de outra loja: o gerente não pode enxergar.
    hoje = date.today()
    segunda = hoje - timedelta(days=hoje.weekday())
    alheia = Escala.objects.create(nome_avulso='Fulano De Outra Loja', setor=outro_setor, semana_inicio=segunda)

    c = Client()
    c.force_login(gerente)
    url = f'/ponto/escala/?inicio={segunda.isoformat()}'

    print('== ADICIONAR ==')
    html = c.get(url).content.decode()
    t('a tela tem o campo de nome', 'name="nome"' in html and 'Pessoa que ainda não está no portal' in html)
    r = c.post('/ponto/escala/sem-cadastro/', {'inicio': segunda.isoformat(), 'nome': '  Maria   da Silva '})
    t('adiciona e volta para a semana', r.status_code == 302 and segunda.isoformat() in r['Location'], r)
    nova = Escala.objects.filter(colaborador__isnull=True, nome_avulso='Maria da Silva').first()
    t('criou só com o nome, no setor do gerente, na semana', nova and nova.setor_id == setor.id
      and nova.semana_inicio == segunda, nova and (nova.setor_id, nova.semana_inicio))
    c.post('/ponto/escala/sem-cadastro/', {'inicio': segunda.isoformat(), 'nome': 'maria DA silva'})
    t('mesmo nome na mesma semana não duplica',
      Escala.objects.filter(colaborador__isnull=True, nome_avulso__iexact='maria da silva').count() == 1)
    c.post('/ponto/escala/sem-cadastro/', {'inicio': segunda.isoformat(), 'nome': 'X'})
    t('nome curto demais é recusado', not Escala.objects.filter(nome_avulso='X').exists())
    c.post('/ponto/escala/sem-cadastro/', {'inicio': segunda.isoformat(), 'nome': 'Intruso',
                                          'setor_pessoa': str(outro_setor.id)})
    t('setor que o gerente não tem não vale (cai no dele)',
      Escala.objects.get(nome_avulso='Intruso').setor_id == setor.id)
    Escala.objects.filter(nome_avulso='Intruso').delete()

    html = c.get(url).content.decode()
    chave = f'a{nova.id}'
    t('aparece na grade com os campos do dia', f'name="entrada_{chave}_{segunda.isoformat()}"' in html
      and 'Maria da Silva' in html and 'sem cadastro' in html)
    t('o colaborador do portal continua na grade', f'name="entrada_{colab.id}_{segunda.isoformat()}"' in html)
    t('pessoa sem cadastro de outra loja não aparece', 'Fulano De Outra Loja' not in html)

    print('== SALVAR ==')
    dados = {'inicio': segunda.isoformat(), 'colaborador': str(colab.id), 'avulsa': [str(nova.id), str(alheia.id)]}
    for pessoa in (str(colab.id), chave, f'a{alheia.id}'):
        dados[f'entrada_{pessoa}_{segunda.isoformat()}'] = '08:00'
        dados[f'saida_{pessoa}_{segunda.isoformat()}'] = '17:00'
    dados[f'tipo_{chave}_{(segunda + timedelta(days=6)).isoformat()}'] = 'FOLGA'
    r = c.post('/ponto/escala/salvar/', dados)
    t('salva a grade', r.status_code == 302)
    d = EscalaDia.objects.filter(escala=nova, data=segunda).first()
    t('gravou o horário da pessoa sem cadastro', d and d.entrada == time(8) and d.saida == time(17))
    t('gravou a folga dela', EscalaDia.objects.filter(escala=nova, data=segunda + timedelta(days=6), folga=True).exists())
    t('o colaborador do portal também gravou',
      EscalaDia.objects.filter(escala__colaborador=colab, data=segunda, entrada=time(8)).exists())
    t('não mexe na pessoa de outra loja mesmo vindo no POST', not alheia.dias.exists())

    print('== REPLICAR ==')
    proxima = segunda + timedelta(days=7)
    r = c.post('/ponto/escala/replicar/', {'inicio': proxima.isoformat()})
    copia = Escala.objects.filter(colaborador__isnull=True, semana_inicio=proxima, nome_avulso='Maria da Silva').first()
    t('replicar traz a pessoa sem cadastro para a semana seguinte', copia is not None and copia.setor_id == setor.id)
    t('com os mesmos dias', copia and EscalaDia.objects.filter(escala=copia, data=proxima, entrada=time(8)).exists()
      and EscalaDia.objects.filter(escala=copia, data=proxima + timedelta(days=6), folga=True).exists())
    c.post('/ponto/escala/replicar/', {'inicio': proxima.isoformat()})
    t('replicar de novo não duplica',
      Escala.objects.filter(colaborador__isnull=True, semana_inicio=proxima, nome_avulso='Maria da Silva').count() == 1)

    print('== TIRAR ==')
    r = c.post(f'/ponto/escala/sem-cadastro/{alheia.id}/remover/')
    t('não tira pessoa de outra loja', Escala.objects.filter(pk=alheia.pk).exists())
    r = c.post(f'/ponto/escala/sem-cadastro/{nova.id}/remover/')
    t('tira da semana (com os dias)', not Escala.objects.filter(pk=nova.pk).exists()
      and not EscalaDia.objects.filter(escala_id=nova.id).exists())
    t('a semana seguinte continua com a cópia', Escala.objects.filter(pk=copia.pk).exists())

    print('== PERMISSÃO ==')
    cc = Client()
    cc.force_login(colab)
    cc.post('/ponto/escala/sem-cadastro/', {'inicio': segunda.isoformat(), 'nome': 'Sem Permissão'})
    t('colaborador comum não adiciona', not Escala.objects.filter(nome_avulso='Sem Permissão').exists())
    html = cc.get(url).content.decode()
    t('colaborador comum não vê o formulário', 'name="nome"' not in html)
    transaction.set_rollback(True)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
