"""/cartoes (10/12/2026): inativar o cartão (some da escolha do WhatsApp) e trocar o responsável mantendo o
histórico (os gastos continuam no cartão; CartaoHistorico guarda quem era o responsável e quando mudou).

Nada sai daqui: envio da Evolution, IA, download e chamado são dublês. Transação desfeita no fim.
"""
import json
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ci'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ci2'}}
django.setup()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.test.utils import override_settings

from cartoes import views as cartoes_views
from cartoes.models import Cartao, CartaoHistorico, Gasto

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


TOKEN = 'token-de-teste-cartoes'
TELEFONE = '(00) 90000-0202'
IA = {'valor': '10,00', 'estabelecimento': 'ZZ Loja', 'categoria': 'Outros', 'data': '', 'descricao': 'ZZ compra'}
enviados = []


class Desfaz(Exception):
    pass


try:
    with transaction.atomic(), override_settings(CARTOES_API_TOKEN=TOKEN), \
            mock.patch.object(cartoes_views, 'enviar_texto', side_effect=lambda n, txt, **k: enviados.append(txt) or (True, 'ok')), \
            mock.patch.object(cartoes_views, 'analyze_expense', return_value=IA), \
            mock.patch.object(cartoes_views, '_baixar_comprovante', return_value=(None, None)), \
            mock.patch.object(cartoes_views, 'abrir_chamado_do_gasto', return_value=None):
        assert not [1 for f in User.objects.filter(is_active=True).exclude(phone='').values_list('phone', flat=True)
                    if cartoes_views._norm_br_phone(f) == '00900000202'], 'telefone do teste já em uso'
        gestor = User.objects.create_user(username='zzci.gestor', email='zzci.gestor@exemplo-teste.local', password='x',
                                          first_name='ZZ', last_name='Gestor', hierarchy='SUPERADMIN')
        dono = User.objects.create_user(username='zzci.dono', email='zzci.dono@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Dono', phone=TELEFONE)
        novo = User.objects.create_user(username='zzci.novo', email='zzci.novo@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Novo')
        visa = Cartao.objects.create(first4='4111', last4='0700', responsavel=dono, validade_mes=12, validade_ano=2030,
                                     bandeira='VISA')
        master = Cartao.objects.create(first4='5555', last4='0701', responsavel=dono, validade_mes=11, validade_ano=2031,
                                       bandeira='MASTERCARD')
        cg, cd, api = Client(), Client(), Client()
        cg.force_login(gestor)
        cd.force_login(dono)

        def lancar(**dados):
            return api.post('/cartoes/api/gasto/', data=json.dumps({'telefone': TELEFONE, 'descricao': 'ZZ compra', **dados}),
                            content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {TOKEN}')

        print('== INATIVAR ==')
        r = cd.post(f'/cartoes/{visa.pk}/ativo/', {'ativo': '0'})
        visa.refresh_from_db()
        t('responsável que não gere o módulo não inativa', r.status_code == 302 and visa.ativo)
        r = cg.post(f'/cartoes/{visa.pk}/ativo/', {'ativo': '0', 'motivo': 'cartão perdido'})
        visa.refresh_from_db()
        h = visa.historico.first()
        t('quem gere inativa', r.status_code == 302 and not visa.ativo)
        t('histórico: INATIVADO com motivo e quem fez', h and (h.evento, h.motivo, h.por_id) == ('INATIVADO', 'cartão perdido', gestor.pk), h)
        r = lancar()
        t('WhatsApp: com um ativo só, não pede escolha e lança no ativo', r.status_code in (200, 201) and not enviados
          and Gasto.objects.filter(cartao=master).count() == 1 and not Gasto.objects.filter(cartao=visa).exists(),
          (r.status_code, r.content[:200], enviados))
        t('texto da escolha não lista o inativo', '0700' not in cartoes_views.texto_escolha_do_cartao(
            list(Cartao.objects.filter(responsavel=dono, ativo=True))))
        r = cg.post(f'/cartoes/{visa.pk}/ativo/', {'ativo': '1'})
        visa.refresh_from_db()
        t('reativar volta o cartão e grava REATIVADO', visa.ativo and visa.historico.first().evento == 'REATIVADO')

        print('== TROCAR O RESPONSÁVEL ==')
        r = cd.post(f'/cartoes/{master.pk}/responsavel/', {'responsavel': novo.pk})
        master.refresh_from_db()
        t('responsável que não gere o módulo não troca', master.responsavel_id == dono.pk)
        r = cg.post(f'/cartoes/{master.pk}/responsavel/', {'responsavel': novo.pk, 'motivo': 'mudou de loja'})
        master.refresh_from_db()
        h = master.historico.first()
        t('quem gere troca o responsável', r.status_code == 302 and master.responsavel_id == novo.pk)
        t('histórico: de quem para quem, motivo e quem fez',
          h and (h.evento, h.responsavel_anterior_id, h.responsavel_novo_id, h.motivo, h.por_id)
          == ('RESPONSAVEL', dono.pk, novo.pk, 'mudou de loja', gestor.pk), h)
        t('gastos lançados antes continuam no cartão', Gasto.objects.filter(cartao=master).count() == 1)
        r = cg.post(f'/cartoes/{master.pk}/responsavel/', {'responsavel': ''})
        t('sem escolher a pessoa: não muda nada', Cartao.objects.get(pk=master.pk).responsavel_id == novo.pk
          and master.historico.count() == 1)
        r = lancar()
        t('WhatsApp do antigo dono: só o cartão que ficou com ele', r.status_code in (200, 201) and not enviados
          and Gasto.objects.filter(cartao=visa).count() == 1, (r.status_code, r.content[:200]))

        print('== TELA ==')
        html = cg.get(f'/cartoes/{master.pk}/').content.decode()
        t('quem gere vê a gestão do cartão e o histórico', 'data-gestao-cartao' in html and 'data-historico-cartao' in html
          and 'Responsável trocado' in html and 'mudou de loja' in html)
        t('lista de troca não oferece o responsável atual', f'<option value="{novo.pk}">' not in html
          and f'<option value="{dono.pk}">' in html)
        html = Client()
        html.force_login(novo)
        pg = html.get(f'/cartoes/{master.pk}/').content.decode()
        t('o novo responsável vê o cartão, sem a gestão', 'data-gestao-cartao' not in pg and 'Lançar gasto' in pg)
        raise Desfaz
except Desfaz:
    pass

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
