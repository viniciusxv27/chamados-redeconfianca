"""API do app — aprovar o ajuste de ponto no DP já grava na Sólides (5cb6136e, 09/12/2026).

/api/mobile/v1/m/ponto/solicitacoes/<id>/acao/: "aprovar" um AJUSTE chama ``servicos.lancar_na_solides`` (como a
web) e a resposta traz ``solides`` {ok, mensagem}; "solides" é o "Gravar na Sólides agora"; "já lancei à mão"
(ajustado) não grava. O detalhe mostra as tentativas (``ajustes_solides``).

A Sólides é SEMPRE simulada (leitura e escrita por mock): nada sai daqui. Cache LocMem; transação desfeita.
"""
import os
import sys
from datetime import datetime, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-pt-sol-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from solicitacoes_dp.models import Evento, ResponsavelDP, Solicitacao  # noqa: E402
from tangerino.client import TangerinoError  # noqa: E402
from tangerino.models import ConfiguracaoTangerino, SolicitacaoAjustePonto as Aj  # noqa: E402
from users.models import Sector, User  # noqa: E402

BASE = '/api/mobile/v1'
M = f'{BASE}/m/ponto'
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


DIA = timezone.localdate() - timedelta(days=2)


def h(texto):
    hh, mm = texto.split(':')
    return timezone.make_aware(datetime.combine(DIA, time(int(hh), int(mm))))


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

BATIDAS = [{'id': 501, 'entrada': h('08:00'), 'saida': h('12:00'), 'status': 'APPROVED'},
           {'id': 502, 'entrada': h('13:00'), 'saida': None, 'status': 'APPROVED'}]
JUST = [{'id': 1, 'description': 'Esquecimento'}, {'id': 2, 'description': 'Sistema Indisponível'}]

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch('tangerino.middleware.decisao_da_jornada', return_value=None), \
            mock.patch('api_mobile.modulos.bloqueio_do_usuario', return_value=None), \
            mock.patch('api_mobile.modulos.ponto_comum.bloqueio_do_usuario', return_value=None), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('tangerino.client._request', side_effect=AssertionError('nada vai à Sólides de verdade')), \
            mock.patch('tangerino.ajustes.marcacoes_com_id', return_value=BATIDAS) as ler, \
            mock.patch('tangerino.ajustes.justificativas_edicao', return_value=JUST), \
            mock.patch('tangerino.ajustes.registrar_ponto_atrasado', return_value={'success': True}) as incluir, \
            mock.patch('tangerino.ajustes.alterar_marcacao', return_value={'success': True}) as alterar, \
            mock.patch('tangerino.ajustes.achar_marcacao', return_value=(502, h('13:00'))), \
            mock.patch('tangerino.ajustes.invalidar_cache_marcacoes'), \
            mock.patch('tangerino.ajustes._ressincronizar'):
        loja = Sector.objects.create(name='ZZ Loja Sol App')
        setor_aj = Sector.objects.create(name='ZZ Setor Ajustes Sol App')

        def novo(apelido):
            return User.objects.create_user(username=f'zzpsol.{apelido}', email=f'zzpsol.{apelido}@exemplo-teste.local',
                                            password='S3nha!teste', first_name=f'ZZPSol{apelido.title()}',
                                            last_name='Teste', hierarchy='PADRAO', sector=loja)

        colab, analista = novo('colab'), novo('dp')
        colab.tangerino_employee_id = 88880177
        colab.save(update_fields=['tangerino_employee_id'])
        ResponsavelDP.objects.create(user=analista)
        cfg = ConfiguracaoTangerino.get()
        cfg.ajustes_ativo, cfg.ajustes_setor = True, setor_aj
        cfg.save()

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        c_dp, c_co = entrar(analista), entrar(colab)

        def nova(marcacoes, motivo='ESQUECEU'):
            return Solicitacao.objects.create(colaborador=colab, tipo=Solicitacao.AJUSTE, data=DIA, motivo_ajuste=motivo,
                                              marcacoes=[{'rotulo': r, 'hora': x} for r, x in marcacoes],
                                              justificativa='ZZ esqueci de bater', status=Solicitacao.EM_ANALISE)

        def acao(c, sol, **corpo):
            return c.post(f'{M}/solicitacoes/{sol.pk}/acao/', corpo, content_type='application/json')

        print('== APROVAR GRAVA NA SÓLIDES ==')
        s1 = nova([('Saída', '18:00')])
        j = c_dp.get(f'{M}/solicitacoes/{s1.pk}/').json()
        t('detalhe avisa que aprovar grava na Sólides', j.get('aprovar_grava_solides') is True and j['pode_analisar'], j)
        r = acao(c_dp, s1, acao='aprovar', texto='ok')
        s1.refresh_from_db()
        j = r.json()
        t('aprovar inclui a saída das 18:00 com "Esquecimento"', r.status_code == 200 and incluir.call_count == 1
          and timezone.localtime(incluir.call_args[0][1]).strftime('%H:%M') == '18:00'
          and incluir.call_args[0][0] == 88880177 and incluir.call_args[0][2] == 1, (r.status_code, incluir.call_args))
        t('resposta traz o resultado da Sólides', j.get('solides', {}).get('ok') is True
          and '18:00' in j['solides']['mensagem'], j.get('solides'))
        t('aprovada e lançada no ponto; some o "lançar"', s1.status == 'APROVADA' and s1.ajustado_no_ponto
          and not j['pode_lancar'])
        t('o ajuste aparece em /ponto/ajustes/ (aplicado) e no detalhe', Aj.objects.filter(origem_dp=s1, status=Aj.APLICADA).count() == 1
          and len(j['ajustes_solides']) == 1 and j['ajustes_solides'][0]['status'] == Aj.APLICADA)
        t('histórico: "Gravado na Sólides"', Evento.objects.filter(solicitacao=s1, acao=Evento.AJUSTADA, texto__contains='18:00').exists())

        s2 = nova([('Entrada', '08:00'), ('Saída intervalo', '12:00'), ('Volta', '13:30')], motivo='HORARIO_ERRADO')
        acao(c_dp, s2, acao='aprovar')
        t('horário errado: corrige a batida mais próxima (13:00 → 13:30)', alterar.call_count == 1
          and alterar.call_args[0][1] == 502)

        s3 = nova([('Saída', '18:00')])
        incluir.reset_mock()
        r = acao(c_dp, s3, acao='aprovar', ajustado=True)
        s3.refresh_from_db()
        t('"já lancei à mão": não grava na Sólides', incluir.call_count == 0 and s3.ajustado_no_ponto
          and r.json().get('solides') is None and not Aj.objects.filter(origem_dp=s3).exists())

        print('\n== QUANDO A SÓLIDES RECUSA ==')
        s4 = nova([('Saída', '18:00')])
        incluir.side_effect = TangerinoError('marcação fora do período aberto')
        r = acao(c_dp, s4, acao='aprovar')
        s4.refresh_from_db()
        j = r.json()
        t('aprova, mas não marca como lançada; o app recebe o motivo', r.status_code == 200 and s4.status == 'APROVADA'
          and not s4.ajustado_no_ponto and j['solides']['ok'] is False and 'fora do período' in j['solides']['mensagem'])
        t('o "Gravar na Sólides agora" fica disponível', j['pode_lancar'] and j['ajustes_solides'][0]['status'] == Aj.ERRO)
        incluir.side_effect = None
        incluir.return_value = {'success': True}
        r = acao(c_dp, s4, acao='solides')
        s4.refresh_from_db()
        t('"Gravar na Sólides agora" grava', r.status_code == 200 and r.json()['solides']['ok'] and s4.ajustado_no_ponto
          and Aj.objects.filter(origem_dp=s4, status=Aj.APLICADA).count() == 1)

        ler.side_effect = TangerinoError('fora do ar')
        s5 = nova([('Saída', '18:00')])
        r = acao(c_dp, s5, acao='aprovar')
        s5.refresh_from_db()
        t('Sólides fora do ar: aprova e avisa', s5.status == 'APROVADA' and not s5.ajustado_no_ponto
          and r.json()['solides']['ok'] is False)
        ler.side_effect = None

        print('\n== QUEM NÃO É DP ==')
        s6 = nova([('Saída', '18:00')])
        Solicitacao.objects.filter(pk=s6.pk).update(status='APROVADA')
        incluir.reset_mock()
        r = acao(c_co, s6, acao='solides')
        t('o colaborador não grava na Sólides', r.status_code in (400, 403, 404) and incluir.call_count == 0, r.status_code)
        j = c_co.get(f'{M}/solicitacoes/{s6.pk}/').json()
        t('o colaborador não vê as tentativas', j.get('ajustes_solides') == [])
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
