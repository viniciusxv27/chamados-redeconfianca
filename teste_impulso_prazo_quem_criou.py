"""Impulso (21/12/2026): o prazo da meta só é alterado por quem criou a atividade.

Pedido: "O Prazo das metas só podem ser alterados por quem criou a atividade".

O que este teste cobre:
- Meta.pode_mudar_prazo: só quem criou (e nunca com a data travada de regras_por_usuario);
- gestor da meta que não a criou e SUPERADMIN: a tela não oferece o campo e o POST não muda a data
  (o título muda; a recorrência continua com quem gerencia);
- o dono que não criou não muda; quem criou muda; quem cadastrou a própria atividade segue a regra antiga
  (corrige dentro do mesmo mês enquanto está em "A Fazer");
- o app devolve manda_no_prazo conforme quem criou;
- o assistente recusa a troca de prazo de quem não criou e aceita a de título.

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
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pqc'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pqc-2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from calendar import monthrange
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from communications.models import CommunicationGroup
from impulso import regras_por_usuario as regras
from impulso.models import GRUPO_ADM, GRUPO_GESTOR, Meta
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


originais = regras.CRIADORES_COM_PRAZO_TRAVADO
marcador = transaction.atomic()
marcador.__enter__()
try:
    area = Sector.objects.create(name='ZZ Area PQC')

    def pessoa(apelido, **extra):
        return User.objects.create_user(username=f'zzpqc.{apelido}', email=f'zzpqc.{apelido}@exemplo-teste.local',
                                        password='x', first_name='ZZ', last_name=apelido.title(),
                                        sector=area, **extra)

    chefe = pessoa('chefe', hierarchy='SUPERADMIN', is_superuser=True)
    criador = pessoa('criador')
    gestor = pessoa('gestor')
    colab = pessoa('colab')

    g_gestor = CommunicationGroup.objects.create(name=GRUPO_GESTOR, created_by=chefe)
    g_adm = CommunicationGroup.objects.create(name=GRUPO_ADM, created_by=chefe)
    for p in (chefe, criador, gestor):
        p.communication_groups.add(g_gestor)
    for p in (chefe, criador, gestor, colab):
        p.communication_groups.add(g_adm)
    regras.CRIADORES_COM_PRAZO_TRAVADO = frozenset()

    hoje = timezone.localdate()
    prazo = hoje + timedelta(days=3)
    novo = prazo + timedelta(days=7)
    meta = Meta.objects.create(gestor=gestor, colaborador=colab, titulo='ZZ meta do criador', descricao='x',
                               prazo=prazo, created_by=criador, aprovacao=Meta.Aprovacao.APROVADA)

    def editar(quem, **campos):
        cli = Client()
        cli.force_login(quem)
        dados = {'titulo': meta.titulo, 'descricao': 'x', 'prazo': novo.isoformat(), 'recorrencia': 'UNICA'}
        dados.update(campos)
        cli.post(f'/impulso/metas/{meta.id}/editar/', dados)
        meta.refresh_from_db()

    def tela(quem):
        cli = Client()
        cli.force_login(quem)
        return cli.get(f'/impulso/metas/{meta.id}/editar/')

    print('Regra no modelo')
    t('quem criou muda o prazo', meta.pode_mudar_prazo(criador))
    t('gestor da meta não muda', not meta.pode_mudar_prazo(gestor))
    t('SUPERADMIN não muda', not meta.pode_mudar_prazo(chefe))
    t('dono não muda', not meta.pode_mudar_prazo(colab))
    regras.CRIADORES_COM_PRAZO_TRAVADO = frozenset({criador.id})
    t('data travada: nem quem criou', not meta.pode_mudar_prazo(criador))
    regras.CRIADORES_COM_PRAZO_TRAVADO = frozenset()

    print('Tela de edição')
    r = tela(gestor)
    t('gestor: tela abre', r.status_code == 200, r.status_code)
    t('gestor: sem campo de prazo', b'name="prazo"' not in r.content)
    t('gestor: diz que só quem criou altera', 'só quem criou a atividade'.encode() in r.content)
    t('gestor: recorrência continua na tela', b'name="recorrencia"' in r.content)
    r = tela(criador)
    t('quem criou: campo de prazo na tela', r.status_code == 200 and b'name="prazo"' in r.content, r.status_code)

    print('Gravação')
    editar(gestor, titulo='ZZ editada pelo gestor', recorrencia='SEMANAL')
    t('gestor: título muda', meta.titulo == 'ZZ editada pelo gestor', meta.titulo)
    t('gestor: prazo não muda', meta.prazo == prazo, meta.prazo)
    t('gestor: recorrência muda', meta.recorrencia == Meta.Recorrencia.SEMANAL, meta.recorrencia)
    editar(chefe, titulo='ZZ editada pelo chefe', recorrencia='SEMANAL')
    t('SUPERADMIN: título muda', meta.titulo == 'ZZ editada pelo chefe', meta.titulo)
    t('SUPERADMIN: prazo não muda', meta.prazo == prazo, meta.prazo)
    editar(colab, recorrencia='SEMANAL')
    t('dono: prazo não muda', meta.prazo == prazo, meta.prazo)
    editar(criador, recorrencia='UNICA')
    t('quem criou: prazo muda', meta.prazo == novo, meta.prazo)

    print('Quem cadastrou a própria atividade')
    ultimo = monthrange(hoje.year, hoje.month)[1]
    propria_prazo = hoje.replace(day=min(hoje.day + 1, ultimo))
    propria = Meta.objects.create(gestor=gestor, colaborador=colab, titulo='ZZ própria', descricao='x',
                                  prazo=propria_prazo, created_by=colab)
    cli = Client()
    cli.force_login(colab)
    cli.post(f'/impulso/metas/{propria.id}/editar/', {
        'titulo': 'ZZ própria', 'descricao': 'x', 'prazo': hoje.replace(day=ultimo).isoformat(), 'recorrencia': 'UNICA'})
    propria.refresh_from_db()
    t('dono que criou corrige dentro do mês', propria.prazo == hoje.replace(day=ultimo), propria.prazo)

    print('App')
    from rest_framework.test import APIRequestFactory, force_authenticate

    from api_mobile.modulos.impulso_metas import meta_editar as api_editar

    def app_get(quem):
        req = APIRequestFactory().get(f'/api/mobile/v1/impulso/metas/{meta.id}/editar/')
        force_authenticate(req, user=quem)
        return api_editar(req, meta_id=meta.id).data

    try:
        t('app: gestor sem prazo', app_get(gestor).get('manda_no_prazo') is False, app_get(gestor).get('manda_no_prazo'))
        t('app: quem criou com prazo', app_get(criador).get('manda_no_prazo') is True,
          app_get(criador).get('manda_no_prazo'))
    except Exception as e:  # noqa: BLE001
        t('app: GET da edição', False, repr(e))

    print('Assistente')
    from assistente.comum import Invalido
    from assistente.ferramentas_impulso import _previa_alterar_meta
    try:
        _previa_alterar_meta(gestor, {'meta_id': meta.id, 'prazo': (novo + timedelta(days=2)).isoformat()})
        t('assistente: gestor que não criou é barrado no prazo', False, 'não levantou Invalido')
    except Invalido as e:
        t('assistente: gestor que não criou é barrado no prazo', 'quem criou' in str(e), str(e))
    try:
        texto, _dados = _previa_alterar_meta(gestor, {'meta_id': meta.id, 'titulo': 'ZZ título pelo assistente'})
        t('assistente: gestor muda o título', 'título' in texto, texto)
    except Invalido as e:
        t('assistente: gestor muda o título', False, str(e))
finally:
    regras.CRIADORES_COM_PRAZO_TRAVADO = originais
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
