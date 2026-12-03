"""Impulso (03/12/2026): atividade criada pelo usuário 41 tem a data travada e vai para o gestor do colaborador.

Pedido: atividade/meta criada pelo usuário de id 41 não pode ter a data (prazo) alterada — por ninguém,
nem por ele — e, quando ele cria uma atividade escolhendo o colaborador, ela fica vinculada ao gestor
responsável daquele colaborador. A regra é por id, em impulso/regras_por_usuario.py.

O que este teste cobre:
- 41 está nos dois conjuntos de impulso/regras_por_usuario.py;
- utils.gestor_responsavel prefere o gestor do setor principal do colaborador;
- criar pela tela, com a regra ligada para o criador, grava o gestor responsável (não o escolhido);
- a tela "Nova meta" manda o mapa colaborador → gestor e a edição mostra a data travada;
- editar o prazo não muda a data — nem quem criou, nem o gestor, nem SUPERADMIN; título muda;
- Meta.save devolve a data gravada; recorrência/ocorrência nova nasce com a própria data;
- atividade de outro criador continua com o prazo editável;
- a API do app devolve manda_no_prazo falso para a atividade travada.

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
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ptr'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ptr-2'},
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
from impulso import regras_por_usuario as regras
from impulso.models import GRUPO_ADM, GRUPO_GESTOR, Meta
from impulso.utils import gestor_responsavel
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


t('41 tem o prazo travado', 41 in regras.CRIADORES_COM_PRAZO_TRAVADO)
t('41 vincula ao gestor do colaborador', 41 in regras.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR)

originais = (regras.CRIADORES_COM_PRAZO_TRAVADO, regras.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR)
marcador = transaction.atomic()
marcador.__enter__()
try:
    area = Sector.objects.create(name='ZZ Area Prazo')
    outra = Sector.objects.create(name='ZZ Outra Prazo')

    def pessoa(apelido, setor, **extra):
        return User.objects.create_user(username=f'zzptr.{apelido}', email=f'zzptr.{apelido}@exemplo-teste.local',
                                        password='x', first_name='ZZ', last_name=apelido.title(),
                                        sector=setor, **extra)

    chefe = pessoa('chefe', outra, hierarchy='SUPERADMIN')
    gestor_area = pessoa('gestorarea', area)
    gestor_sec = pessoa('agestorsec', outra)          # vem antes no alfabeto, mas só tem a área como secundária
    gestor_sec.sectors.add(area)
    colab = pessoa('colab', area)
    outro_criador = pessoa('outrocriador', outra)

    g_gestor = CommunicationGroup.objects.create(name=GRUPO_GESTOR, created_by=chefe)
    g_adm = CommunicationGroup.objects.create(name=GRUPO_ADM, created_by=chefe)
    for p in (chefe, gestor_area, gestor_sec, outro_criador):
        p.communication_groups.add(g_gestor)
    for p in (chefe, gestor_area, gestor_sec, colab, outro_criador):
        p.communication_groups.add(g_adm)

    # A regra liga para o "chefe" do teste, no lugar do 41.
    regras.CRIADORES_COM_PRAZO_TRAVADO = frozenset({chefe.id})
    regras.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR = frozenset({chefe.id})

    print('Gestor responsável')
    t('prefere o gestor do setor principal', gestor_responsavel(colab) == gestor_area,
      str(gestor_responsavel(colab)))
    t('sem o do principal, cai no da área secundária',
      gestor_responsavel(colab, exceto=gestor_area) == gestor_sec)

    c = Client()
    c.force_login(chefe)
    print('Tela de criação')
    r = c.get('/impulso/metas/nova/')
    t('tela abre', r.status_code == 200, r.status_code)
    t('mapa do gestor automático na tela', b'impGestorAutoJson' in r.content)
    gestor_auto = r.context['gestor_auto'] if r.context else {}
    t('mapa aponta o gestor da área', gestor_auto.get(str(colab.id), {}).get('id') == gestor_area.id, gestor_auto.get(str(colab.id)))

    hoje = timezone.localdate()
    prazo = hoje + timedelta(days=5)
    r = c.post('/impulso/metas/nova/', {
        'colaborador': colab.id, 'gestor': chefe.id, 'titulo': 'ZZ atividade travada',
        'descricao': 'teste', 'prazo': prazo.isoformat(), 'recorrencia': 'UNICA',
    })
    meta = Meta.objects.filter(titulo='ZZ atividade travada').first()
    t('meta criada', meta is not None, r.status_code)
    t('gestor = responsável do colaborador (não o escolhido)', meta and meta.gestor_id == gestor_area.id,
      meta and meta.gestor_id)
    t('entra aprovada', meta and meta.aprovacao == Meta.Aprovacao.APROVADA)
    t('prazo travado', meta and meta.prazo_travado)

    print('Edição do prazo')
    novo = prazo + timedelta(days=10)
    for quem, nome in ((chefe, 'quem criou'), (gestor_area, 'gestor')):
        cli = Client()
        cli.force_login(quem)
        r = cli.get(f'/impulso/metas/{meta.id}/editar/')
        t(f'{nome}: edição mostra data travada', r.status_code == 200 and b'n\xc3\xa3o pode ser alterada' in r.content,
          r.status_code)
        cli.post(f'/impulso/metas/{meta.id}/editar/', {
            'titulo': f'ZZ travada por {nome}', 'descricao': 'teste', 'prazo': novo.isoformat(),
            'recorrencia': 'UNICA'})
        meta.refresh_from_db()
        t(f'{nome}: título muda', meta.titulo == f'ZZ travada por {nome}', meta.titulo)
        t(f'{nome}: prazo não muda', meta.prazo == prazo, meta.prazo)

    meta.prazo = novo
    meta.save()
    meta.refresh_from_db()
    t('Meta.save devolve a data gravada', meta.prazo == prazo, meta.prazo)
    Meta.objects.filter(pk=meta.pk).update(recorrencia=Meta.Recorrencia.SEMANAL)
    meta.refresh_from_db()
    proxima = meta.criar_proxima_ocorrencia()
    if proxima is not None:
        t('ocorrência nova nasce com a própria data', proxima.prazo == prazo + timedelta(days=7), proxima.prazo)

    print('Outro criador')
    livre = Meta.objects.create(gestor=outro_criador, colaborador=colab, titulo='ZZ livre', descricao='x',
                                prazo=prazo, created_by=outro_criador)
    cli = Client()
    cli.force_login(outro_criador)
    cli.post(f'/impulso/metas/{livre.id}/editar/', {
        'titulo': 'ZZ livre', 'descricao': 'x', 'prazo': novo.isoformat(), 'recorrencia': 'UNICA'})
    livre.refresh_from_db()
    t('prazo de outro criador continua editável', livre.prazo == novo, livre.prazo)

    print('API do app')
    from rest_framework.test import APIRequestFactory, force_authenticate
    from api_mobile.modulos.impulso_metas import meta_editar as api_editar
    req = APIRequestFactory().get(f'/api/mobile/v1/impulso/metas/{meta.id}/editar/')
    force_authenticate(req, user=chefe)
    try:
        resp = api_editar(req, meta_id=meta.id)
        t('app: manda_no_prazo falso', resp.data.get('manda_no_prazo') is False, resp.data.get('manda_no_prazo'))
        t('app: prazo_travado', resp.data.get('prazo_travado') is True)
    except Exception as e:      # a view do app pode exigir mais do request
        t('app: GET da edição', False, repr(e))
finally:
    regras.CRIADORES_COM_PRAZO_TRAVADO, regras.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR = originais
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
