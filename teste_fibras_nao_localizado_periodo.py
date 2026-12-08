"""/fibras "Não localizado" por período (08/12/2026): cruzar só dezembro não joga em "Não localizado" as
vendas de novembro que o cruzamento de novembro achou minutos antes. Sem banco: régua montada à mão.

    venv/bin/python teste_fibras_nao_localizado_periodo.py
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone as tz
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import django  # noqa: E402

django.setup()
from fibras import quadro  # noqa: E402
from fibras.models import Fibra  # noqa: E402

ok = falhas = 0


def t(nome, cond, info=''):
    global ok, falhas
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        falhas += 1
        print(f'  FALHA {nome} {info}')


nov = datetime(2026, 12, 8, 11, 18, 44, tzinfo=tz.utc)      # cruzou 01/11–02/12
dez = datetime(2026, 12, 8, 11, 20, 38, tzinfo=tz.utc)      # cruzou só 01/12–31/12
f10 = timedelta(seconds=quadro.Cortes.FOLGA)
# Mais novo primeiro, sem sobreposição (o que calcular_cortes monta): dezembro manda de 30/11 em diante.
cortes = quadro.Cortes([(date(2026, 11, 30), date(2027, 1, 1), dez - f10),
                        (date(2026, 10, 31), date(2026, 11, 29), nov - f10)], dez)


def venda(d, visto, **kw):
    base = dict(pilar='FIXA', status=Fibra.STATUS_AGENDADO, status_manual=False, ordem_manual='', cpf='',
                numero_protocolo='8300000001', status_cruzamento='', data_da_venda=d, last_planilha_at=visto)
    base.update(kw)
    return SimpleNamespace(**base)


print('== régua por período ==')
t('novembro achado no cruzamento de novembro não é "Não localizado"',
  not quadro.e_nao_localizado(venda(date(2026, 11, 20), nov), cortes))
t('a régua antiga (uma data só) jogava em "Não localizado"',
  quadro.e_nao_localizado(venda(date(2026, 11, 20), nov), dez))
t('dezembro que o cruzamento de dezembro não trouxe é "Não localizado"',
  quadro.e_nao_localizado(venda(date(2026, 12, 3), nov), cortes))
t('nunca casou: "Não localizado"', quadro.e_nao_localizado(venda(date(2026, 11, 20), None), cortes))
t('novembro sem aparecer desde outubro: "Não localizado"',
  quadro.e_nao_localizado(venda(date(2026, 11, 20), nov - timedelta(days=30)), cortes))
t('data fora de todo cruzamento usa o último de todos',
  quadro.e_nao_localizado(venda(date(2026, 6, 1), nov), cortes)
  and not quadro.e_nao_localizado(venda(date(2026, 6, 1), dez), cortes))

print('== o que foi posto à mão manda ==')
t('status à mão não é "Não localizado"',
  not quadro.e_nao_localizado(venda(date(2026, 12, 3), None, status=Fibra.STATUS_PENDENTE_AGENDAMENTO,
                                    status_manual=True), cortes))
t('ORDEM à mão não é "Não localizado"',
  not quadro.e_nao_localizado(venda(date(2026, 12, 3), None, ordem_manual='8300000009'), cortes))

print('== consulta (relatório e releitura) bate com a regra ==')
q = str(cortes.fora_da_esteira())
t('Q tem um trecho por período', q.count('data_da_venda__gte') >= 2, q[:200])

print('== calcular_cortes no banco (só leitura) ==')
reais = quadro.calcular_cortes()
trechos = sorted(reais.trechos)
t('trechos não se sobrepõem', all(a[1] < b[0] for a, b in zip(trechos, trechos[1:])), trechos[:3])

print(f'{ok} OK, {falhas} falha(s)')
sys.exit(1 if falhas else 0)
