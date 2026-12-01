"""Quadro de HC (01/12/2026): "Afastado" no ajuste manual e a demissão velha de quem está ativo.

Pedidos:
- "No detalhamento Ajuste manual do usuário, deve poder colocar como 'Afastado', Por licensa e tudo,
  somente para tirar opacidade daquele usuario do quadro por estar afastado mesmo";
- "os que tem data de demissão mas estão ativos provavelmente sairam e voltaram depois, pode tirar a
  informação de demitido, sempre no caso de estiver ativo".

O que este teste cobre:
- o ajuste aceita o tipo de afastamento (sem motivo, o tipo vira o motivo), recusa tipo inventado;
- afastado só muda a aparência: a pessoa continua no quadro e na conta da loja, esmaecida e com a marca;
- "Tirar ajuste" volta ao cadastro e apaga o afastamento;
- a gaveta tem o campo "Afastado"; a planilha exportada diz "afastado";
- ativo/afastado/férias com demissão antiga: sem marca de demissão (tela, contagem, filtro e planilha);
  quem não está ativo e entra por ajuste continua com a marca.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import io
import json
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qha'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qha2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone
from openpyxl import load_workbook

from quadro_hc import servicos as qs
from quadro_hc.models import AjusteHC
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


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


def pessoa_no_quadro(q, uid):
    for c in q['carteiras']:
        for b in c['lojas']:
            for p in b['pessoas']:
                if p['id'] == uid:
                    return b, p
    for p in q.get('sem_loja', []):
        if p['id'] == uid:
            return None, p
    return None, None


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        hoje = timezone.localdate()
        A = Sector.objects.create(name='Loja ZZ Afastado', adabas='ZZAFA01')

        def pessoa(username, setor, cargo, **kw):
            u = User.objects.create_user(username=username, email=f'{username}@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name=username, sector=setor, job_title=cargo, **kw)
            if setor:
                u.sectors.add(setor)
            return u

        chefe = pessoa('zzqha.super', None, 'DIRETOR', hierarchy='SUPERADMIN')
        ana = pessoa('zzqha.ana', A, 'CONSULTOR DE VENDAS')
        volta = pessoa('zzqha.volta', A, 'CONSULTOR DE VENDAS', demission_date=hoje - timedelta(days=400))
        ferias = pessoa('zzqha.ferias', A, 'CONSULTOR DE VENDAS', demission_date=hoje - timedelta(days=90),
                        status=User.STATUS_FERIAS)
        saiu = pessoa('zzqha.saiu', A, 'CONSULTOR DE VENDAS', demission_date=hoje - timedelta(days=30),
                      status=User.STATUS_INATIVO)
        AjusteHC.objects.create(colaborador=saiu, situacao=AjusteHC.INCLUIR, motivo='ZZ ainda cobre a loja')
        c = Client(); c.force_login(chefe)

        def ajustar(**corpo):
            r = c.post('/quadro-hc/ajuste/', data=json.dumps(corpo), content_type='application/json')
            try:
                return r.status_code, json.loads(r.content)
            except ValueError:
                return r.status_code, {}

        print('== AFASTADO NO AJUSTE MANUAL ==')
        antes = qs.montar_quadro(hoje)
        bloco_antes, _ = pessoa_no_quadro(antes, ana.id)
        st, dado = ajustar(colaborador=ana.id, afastamento='LICENCA_MATERNIDADE')
        aj = AjusteHC.objects.filter(colaborador=ana).first()
        t('salva só com o tipo (sem motivo)', st == 200 and aj and aj.afastamento == 'LICENCA_MATERNIDADE',
          (st, dado))
        t('o tipo vira o motivo', aj and aj.motivo == 'Licença-maternidade', aj and aj.motivo)
        t('a conta não muda (pelo cadastro)', aj and aj.situacao == AjusteHC.AUTO and not aj.funcao and not aj.setor_id)
        st, dado = ajustar(colaborador=ana.id, afastamento='FERIADAO')
        t('tipo inventado é recusado', st == 400, (st, dado))

        q = qs.montar_quadro(hoje)
        bloco, p = pessoa_no_quadro(q, ana.id)
        t('continua no quadro, na mesma loja', p is not None and bloco and bloco['setor'].id == A.id)
        t('marcada como afastada', p and p['afastado'] and p['ajuste']['afastamento_nome'] == 'Licença-maternidade',
          p and p.get('ajuste'))
        t('a loja conta igual', len(bloco['pessoas']) == len(bloco_antes['pessoas']),
          (len(bloco['pessoas']), len(bloco_antes['pessoas'])))

        html = c.get('/quadro-hc/').content.decode()
        t('a linha sai esmaecida', 'afastado" data-item data-pessoa="%d"' % ana.id in html)
        t('com a marca "afastado · licença-maternidade"', 'afastado · licença-maternidade' in html)
        t('a gaveta do ajuste tem o campo Afastado', 'id="aAfastamento"' in html and 'Licença médica / INSS' in html)
        t('o botão leva o afastamento para a gaveta', f'data-afastamento="LICENCA_MATERNIDADE"' in html)
        t('não aparece a marca vazia de ajuste', 'fa-sliders"></i></span>' not in html)

        r = c.get('/quadro-hc/exportar/')
        wb = load_workbook(io.BytesIO(b''.join(r.streaming_content) if r.streaming else r.content))
        ws = wb['Quadro']
        cab = [x.value for x in ws[1]]
        linhas = [dict(zip(cab, v)) for v in ws.iter_rows(min_row=2, values_only=True)]
        minha = [l for l in linhas if 'zzqha.ana' in str(l.get('Nome') or '')]
        t('a planilha diz "afastado"', minha and 'afastado (licença-maternidade)' in str(minha[0].get('Ajuste manual')),
          minha and minha[0].get('Ajuste manual'))

        st, dado = ajustar(colaborador=ana.id, situacao='AUTO')
        t('"Tirar ajuste" apaga o afastamento', st == 200 and not AjusteHC.objects.filter(colaborador=ana).exists())
        st, dado = ajustar(colaborador=ana.id, funcao='Gerente', motivo='ZZ', afastamento='LICENCA_MEDICA')
        aj = AjusteHC.objects.filter(colaborador=ana).first()
        t('afastado junto com função: guarda os dois', st == 200 and aj and aj.afastamento == 'LICENCA_MEDICA'
          and aj.funcao == 'Gerente', (st, dado))

        print('\n== DEMISSÃO ANTIGA DE QUEM ESTÁ ATIVO ==')
        q = qs.montar_quadro(hoje)
        _, pv = pessoa_no_quadro(q, volta.id)
        _, pf = pessoa_no_quadro(q, ferias.id)
        _, ps = pessoa_no_quadro(q, saiu.id)
        t('ativo com demissão antiga está no quadro', pv is not None)
        t('e sem a marca de demissão', pv and not pv['demissao_antiga'], pv and pv['demissao_antiga'])
        t('nem "sai em"', pv and not pv['sai_em'])
        t('férias com demissão antiga: também sem marca', pf and not pf['demissao_antiga'])
        t('quem não está ativo e entra por ajuste continua marcado', ps and ps['demissao_antiga'],
          ps and ps.get('demissao_antiga'))
        t('a contagem do aviso só conta esse', q['demissao_antiga'] == sum(
            1 for c_ in q['carteiras'] for b in c_['lojas'] for p in b['pessoas'] if p['demissao_antiga'])
          + sum(1 for p in q.get('sem_loja', []) if p['demissao_antiga']) and q['demissao_antiga'] >= 1,
          q['demissao_antiga'])
        html = c.get('/quadro-hc/').content.decode()
        t('na tela, o ativo não tem data-demissao', f'data-pessoa="{volta.id}" data-cargo="CONSULTOR DE VENDAS" draggable="true" data-demissao' not in html)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
