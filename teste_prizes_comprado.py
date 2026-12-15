"""Check "Comprado" em /prizes/redemptions/ (14/12/2026).

Pedido: "Adiciona uma opção de check tbm para cada item para eu saber que já foi comprado".

Roda dentro de uma transação desfeita no fim (nada fica no banco) e com cache em memória.
Nada sai para fora (o resgate só grava SystemLog).
"""
import io
import os
import sys
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.http import QueryDict  # noqa: E402
from django.test import Client  # noqa: E402

from prizes.models import Prize, Redemption  # noqa: E402
from users.models import Sector  # noqa: E402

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
    setor = Sector.objects.create(name='ZZ Setor Comprado Teste')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzcomprado.{apelido}', email=f'zzcomprado.{apelido}@exemplo-teste.local',
            password='S3nha!teste', first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor,
            hierarchy=hierarquia)

    gestor = novo('gestor', 'SUPERADMIN')
    ana = novo('ana')
    cg = Client(); cg.force_login(gestor)
    ca = Client(); ca.force_login(ana)
    premio = Prize.objects.create(name='ZZ Fone Comprado', description='x', value_cs=Decimal('10'), stock=5,
                                  created_by=gestor)
    r1 = Redemption.objects.create(user=ana, prize=premio, status='APROVADO')
    r2 = Redemption.objects.create(user=ana, prize=premio, status='PENDENTE')
    t('nasce sem comprado', not r1.comprado and r1.comprado_em is None)

    print('== MARCAR ==')
    url = f'/prizes/redemptions/{r1.pk}/comprado/'
    t('colaborador comum não marca', ca.post(url, {'comprado': '1'}).status_code in (302, 403))
    r1.refresh_from_db(); t('... e nada mudou', not r1.comprado)
    t('GET recusado', cg.get(url).status_code == 405)
    j = cg.post(url, {'comprado': '1'}).json()
    r1.refresh_from_db()
    t('gestor marca', j.get('success') and j.get('comprado') is True and r1.comprado, j)
    t('guarda quem e quando', r1.comprado_por_id == gestor.pk and r1.comprado_em is not None)
    t('status não muda', r1.status == 'APROVADO')
    t('texto com quem marcou', 'ZZGestor' in j.get('texto', ''), j)

    print('== TELA ==')
    html = cg.get('/prizes/redemptions/').content.decode()
    t('coluna Comprado', '>\n                                Comprado\n' in html or 'Comprado' in html)
    t('check marcado do r1', f'data-comprado="{r1.pk}" checked' in html, html[html.find(f'data-comprado="{r1.pk}"'):][:60])
    t('check desmarcado do r2', f'data-comprado="{r2.pk}" checked' not in html and f'data-comprado="{r2.pk}"' in html)
    html = cg.get('/prizes/redemptions/?comprado=nao').content.decode()
    t('filtro Falta comprar tira o comprado', f'data-comprado="{r1.pk}"' not in html and f'data-comprado="{r2.pk}"' in html)
    html = cg.get('/prizes/redemptions/?comprado=sim').content.decode()
    t('filtro Já comprados', f'data-comprado="{r1.pk}"' in html and f'data-comprado="{r2.pk}"' not in html)

    print('== DESMARCAR ==')
    j = cg.post(url, {'comprado': '0'}).json()
    r1.refresh_from_db()
    t('desmarca e limpa quem/quando', j.get('comprado') is False and not r1.comprado
      and r1.comprado_por_id is None and r1.comprado_em is None)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
