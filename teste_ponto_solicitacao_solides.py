"""Aprovar o ajuste de ponto no DP já grava na Sólides (09/12/2026).

Pedido: "em /ponto/solicitacoes/{id}/ ao aprovar, já deve ser automaticamente ajustado na Sólides
no /ponto/ajustes/". Transação desfeita, cache LocMem, Sólides simulada (nada sai daqui).
"""
import os
import sys
from datetime import datetime, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-dp-sol'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-dp-sol-local'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client
from django.utils import timezone

from solicitacoes_dp.models import Evento, ResponsavelDP, Solicitacao
from tangerino import ajustes
from tangerino.client import TangerinoError
from tangerino.models import ConfiguracaoTangerino, SolicitacaoAjustePonto as Aj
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


DIA = timezone.localdate() - timedelta(days=2)


def h(texto, dia=DIA):
    hh, mm = texto.split(':')
    return timezone.make_aware(datetime.combine(dia, time(int(hh), int(mm))))


def resumo(ops):
    return [(tipo, a and f'{timezone.localtime(a):%H:%M}', f'{timezone.localtime(n):%H:%M}') for tipo, a, n in ops]


print('== planejar ==')
p = ajustes.planejar
t('esqueceu a saída: inclui só ela', resumo(p([h('08:00'), h('12:00'), h('13:00')], [h('18:00')]))
  == [('INCLUIR', None, '18:00')])
t('dia inteiro informado: a batida errada vira a certa e o resto fica',
  resumo(p([h('08:00'), h('12:00'), h('13:00'), h('17:00')], [h('08:00'), h('12:00'), h('13:00'), h('18:00')]))
  == [('ALTERAR', '17:00', '18:00')])
t('dia inteiro com batida a mais e a menos: corrige a mais próxima e inclui o resto',
  resumo(p([h('08:02'), h('12:00')], [h('08:00'), h('12:00'), h('13:00'), h('18:00')]))
  == [('ALTERAR', '08:02', '08:00'), ('INCLUIR', None, '13:00'), ('INCLUIR', None, '18:00')])
t('lista curta com "horário errado": corrige a mais próxima',
  resumo(p([h('08:00'), h('12:00'), h('13:00'), h('17:30')], [h('18:00')], horario_errado=True))
  == [('ALTERAR', '17:30', '18:00')])
t('tudo igual: nada a fazer', p([h('08:00'), h('12:00')], [h('08:00'), h('12:00')]) == [])
t('sem batida no dia: inclui todas', len(p([], [h('08:00'), h('18:00')])) == 2)
t('nunca remove', all(op[0] != 'EXCLUIR' for op in p([h('08:00'), h('12:00'), h('13:00')], [h('08:00')])))

marcador = transaction.atomic()
marcador.__enter__()
try:
    loja = Sector.objects.create(name='ZZ Loja Sol DP')
    setor_aj = Sector.objects.create(name='ZZ Setor Ajustes Sol DP')
    colab = User.objects.create_user(username='zzsol.colab', email='zzsol.colab@exemplo-teste.local', password='S3nha!x',
                                     first_name='Colab', last_name='Teste', hierarchy='PADRAO', sector=loja)
    colab.tangerino_employee_id = 88880077
    colab.save(update_fields=['tangerino_employee_id'])
    analista = User.objects.create_user(username='zzsol.dp', email='zzsol.dp@exemplo-teste.local', password='S3nha!x',
                                        first_name='Ana', last_name='DP', hierarchy='PADRAO', sector=loja)
    ResponsavelDP.objects.create(user=analista)
    cfg = ConfiguracaoTangerino.get()
    cfg.ajustes_ativo, cfg.ajustes_setor = True, setor_aj
    cfg.save()

    def nova(marcacoes, motivo='ESQUECEU'):
        return Solicitacao.objects.create(colaborador=colab, tipo=Solicitacao.AJUSTE, data=DIA, motivo_ajuste=motivo,
                                          marcacoes=[{'rotulo': r, 'hora': x} for r, x in marcacoes],
                                          justificativa='Esqueci de bater a saída', status=Solicitacao.EM_ANALISE)

    BATIDAS = [{'id': 501, 'entrada': h('08:00'), 'saida': h('12:00'), 'status': 'APPROVED'},
               {'id': 502, 'entrada': h('13:00'), 'saida': None, 'status': 'APPROVED'}]
    JUST = [{'id': 1, 'description': 'Esquecimento'}, {'id': 2, 'description': 'Sistema Indisponível'}]
    c = Client()
    c.force_login(analista)
    with mock.patch('tangerino.middleware.decisao_da_jornada', return_value=None), \
         mock.patch('tangerino.ajustes.marcacoes_com_id', return_value=BATIDAS) as ler, \
         mock.patch('tangerino.ajustes.justificativas_edicao', return_value=JUST), \
         mock.patch('tangerino.ajustes.registrar_ponto_atrasado', return_value={'success': True}) as incluir, \
         mock.patch('tangerino.ajustes.alterar_marcacao', return_value={'success': True}) as alterar, \
         mock.patch('tangerino.ajustes.achar_marcacao', return_value=(502, h('13:00'))), \
         mock.patch('tangerino.ajustes.invalidar_cache_marcacoes'), \
         mock.patch('tangerino.ajustes._ressincronizar'):
        print('\n== aprovar grava na Sólides ==')
        s1 = nova([('Saída', '18:00')])
        r = c.post(f'/ponto/solicitacoes/{s1.pk}/acao/', {'acao': 'aprovar', 'texto': 'ok'})
        s1.refresh_from_db()
        aj = list(Aj.objects.filter(origem_dp=s1))
        t('aprovar já grava: inclui a saída das 18:00', r.status_code == 302 and incluir.call_count == 1
          and timezone.localtime(incluir.call_args[0][1]).strftime('%H:%M') == '18:00', incluir.call_args)
        t('com a justificativa "Esquecimento" e o funcionário certo', incluir.call_args[0][0] == 88880077
          and incluir.call_args[0][2] == 1 and incluir.call_args[1].get('aprovada') is True)
        t('aparece em /ponto/ajustes/ como aplicada, ligada à solicitação', len(aj) == 1 and aj[0].status == Aj.APLICADA
          and aj[0].direto and aj[0].decidido_por_id == analista.pk and f'#{s1.pk}' in aj[0].motivo)
        t('a solicitação fica aprovada e lançada no ponto', s1.status == 'APROVADA' and s1.ajustado_no_ponto)
        t('o histórico diz o que foi gravado', Evento.objects.filter(solicitacao=s1, acao=Evento.AJUSTADA,
                                                                    texto__contains='18:00').exists())

        s2 = nova([('Entrada', '08:00'), ('Saída intervalo', '12:00'), ('Volta', '13:00'), ('Saída', '18:00')],
                  motivo='NAO_REGISTROU')
        incluir.reset_mock()
        c.post(f'/ponto/solicitacoes/{s2.pk}/acao/', {'acao': 'aprovar'})
        s2.refresh_from_db()
        t('dia inteiro informado: só a que falta vai, com "Sistema indisponível"', incluir.call_count == 1
          and incluir.call_args[0][2] == 2 and s2.ajustado_no_ponto)

        s3 = nova([('Entrada', '08:00'), ('Saída intervalo', '12:00'), ('Volta', '13:30')], motivo='HORARIO_ERRADO')
        c.post(f'/ponto/solicitacoes/{s3.pk}/acao/', {'acao': 'aprovar'})
        t('horário errado: altera a batida (13:00 → 13:30)', alterar.call_count == 1
          and alterar.call_args[0][1] == 502 and timezone.localtime(alterar.call_args[0][3]).strftime('%H:%M') == '13:30')

        s4 = nova([('Saída', '18:00')])
        incluir.reset_mock()
        c.post(f'/ponto/solicitacoes/{s4.pk}/acao/', {'acao': 'aprovar', 'ajustado': '1'})
        s4.refresh_from_db()
        t('"já lancei à mão": não grava na Sólides', incluir.call_count == 0 and s4.ajustado_no_ponto
          and not Aj.objects.filter(origem_dp=s4).exists())

        print('\n== quando a Sólides recusa ==')
        s5 = nova([('Saída', '18:00')])
        incluir.side_effect = TangerinoError('marcação fora do período aberto')
        r = c.post(f'/ponto/solicitacoes/{s5.pk}/acao/', {'acao': 'aprovar'}, follow=True)
        s5.refresh_from_db()
        t('aprovada, mas não marcada como lançada', s5.status == 'APROVADA' and not s5.ajustado_no_ponto)
        t('o erro aparece para o DP e no histórico', 'fora do período aberto' in r.content.decode()
          and Evento.objects.filter(solicitacao=s5, texto__contains='fora do período').exists())
        t('o ajuste fica com ERRO em /ponto/ajustes/', Aj.objects.filter(origem_dp=s5, status=Aj.ERRO).count() == 1)
        t('a página mostra "Gravar na Sólides agora"', 'Gravar na Sólides agora' in r.content.decode())
        incluir.side_effect = None
        incluir.return_value = {'success': True}
        c.post(f'/ponto/solicitacoes/{s5.pk}/acao/', {'acao': 'solides'})
        s5.refresh_from_db()
        t('tentar de novo grava e cancela a tentativa com erro', s5.ajustado_no_ponto
          and Aj.objects.filter(origem_dp=s5, status=Aj.APLICADA).count() == 1
          and Aj.objects.filter(origem_dp=s5, status=Aj.CANCELADA).count() == 1)

        print('\n== sem como gravar ==')
        ler.side_effect = TangerinoError('fora do ar')
        s6 = nova([('Saída', '18:00')])
        r = c.post(f'/ponto/solicitacoes/{s6.pk}/acao/', {'acao': 'aprovar'}, follow=True)
        s6.refresh_from_db()
        t('Sólides fora do ar: aprova e avisa, sem gravar nada', s6.status == 'APROVADA' and not s6.ajustado_no_ponto
          and 'Não deu para ler o ponto na Sólides' in r.content.decode())
        ler.side_effect = None
        cfg.ajustes_ativo = False
        cfg.save()
        s7 = nova([('Saída', '18:00')])
        r = c.post(f'/ponto/solicitacoes/{s7.pk}/acao/', {'acao': 'aprovar'}, follow=True)
        t('ajuste pelo portal desligado: aprova e diz para lançar à mão', 'desligado' in r.content.decode()
          and not Aj.objects.filter(origem_dp=s7).exists())
        cfg.ajustes_ativo = True
        cfg.save()
        colab.tangerino_employee_id = None
        colab.save(update_fields=['tangerino_employee_id'])
        s8 = nova([('Saída', '18:00')])
        r = c.post(f'/ponto/solicitacoes/{s8.pk}/acao/', {'acao': 'aprovar'}, follow=True)
        t('sem vínculo com a Sólides: avisa', 'não está vinculado' in r.content.decode())
        colab.tangerino_employee_id = 88880077
        colab.save(update_fields=['tangerino_employee_id'])

        outro = Client()
        outro.force_login(colab)
        s9 = nova([('Saída', '18:00')])
        Solicitacao.objects.filter(pk=s9.pk).update(status='APROVADA')
        incluir.reset_mock()
        outro.post(f'/ponto/solicitacoes/{s9.pk}/acao/', {'acao': 'solides'})
        t('o colaborador não grava na Sólides', incluir.call_count == 0)
        r = c.get('/ponto/ajustes/')
        t('/ponto/ajustes/ abre', r.status_code in (200, 302))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
