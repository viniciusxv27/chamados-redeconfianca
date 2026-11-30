"""Quadro de HC → planilha (30/11/2026): botão "Exportar planilha" baixa o quadro como está na tela.

Pedido: "em /quadro-hc/ * Adicione um botão para exportar planilha do quadro".

- mesma permissão de quem vê o quadro (SUPERADMIN ou acesso Ver/Gerenciar); quem não tem volta para o início;
- .xlsx com o nome datado; cabeçalho laranja FF6B35 em negrito, congelado e com filtro automático;
- aba "Quadro": uma linha por colaborador e por vaga em aberto (manual e pelo HC previsto), com loja, cargo,
  função, situação, meta do consultor e as colunas da tabela; sem filtro, as contagens batem com o quadro;
- aba "Resumo por loja": os números do cabeçalho de cada loja e a linha TOTAL;
- filtros da tela na URL (busca, loja, cargo, carteira, filtro rápido, sem gerente) com a mesma regra do navegador;
- o botão aparece para quem gerencia e para quem só vê.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import io
import os
import re
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhx'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhx2'}}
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
from quadro_hc.models import AcessoQuadroHC, AjusteHC, Carteira, HCPrevisto, MetaProporcional, VagaHC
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


def baixar(cliente, **filtros):
    r = cliente.get('/quadro-hc/exportar/', filtros)
    if r.status_code != 200:
        return r, None
    return r, load_workbook(io.BytesIO(b''.join(r.streaming_content) if r.streaming else r.content))


def linhas(wb, aba='Quadro'):
    ws = wb[aba]
    cab = [c.value for c in ws[1]]
    return [dict(zip(cab, v)) for v in ws.iter_rows(min_row=2, values_only=True)]


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        hoje = timezone.localdate()
        A = Sector.objects.create(name='Loja ZZ Exporta Alfa', adabas='ZZEXP01')
        B = Sector.objects.create(name='Loja ZZ Exporta Beta', adabas='ZZEXP02')
        cart = Carteira.objects.create(nome='ZZ Carteira Exporta')
        cart.lojas.set([A, B])

        def pessoa(username, setor, cargo, **kw):
            u = User.objects.create_user(username=username, email=f'{username}@exemplo-teste.local', password='x',
                                         first_name=kw.pop('first_name', 'ZZ'), last_name=kw.pop('last_name', username),
                                         sector=setor, job_title=cargo, **kw)
            if setor:
                u.sectors.add(setor)
            return u

        chefe = pessoa('zzqhx.super', None, 'DIRETOR', hierarchy='SUPERADMIN')
        leitor = pessoa('zzqhx.leitor', None, 'ANALISTA')
        AcessoQuadroHC.objects.create(user=leitor, papel=AcessoQuadroHC.VER)
        comum = pessoa('zzqhx.comum', None, 'ANALISTA')
        ger = pessoa('zzqhx.ger', A, 'GERENTE DE VENDAS', first_name='Zeca', last_name='Gerente Alfa')
        c1 = pessoa('zzqhx.c1', A, 'CONSULTOR DE VENDAS', first_name='Zuleica', last_name='Consultora',
                    admission_date=hoje - timedelta(days=10), city='SERRA', neighborhood='JACARAÍPE',
                    login_code='81099001', phone='27 99999-0001')
        MetaProporcional.objects.create(colaborador=c1, percentual=80)
        c2 = pessoa('zzqhx.c2', B, 'CONSULTOR DE VENDAS', first_name='Zélia', last_name='Beta')
        c3 = pessoa('zzqhx.c3', B, 'RECEPCIONISTA', first_name='Zoraide', last_name='Ajustada')
        AjusteHC.objects.create(colaborador=c3, funcao='Administrativo', motivo='ZZ cobre o ADM')
        VagaHC.objects.create(setor=A, cargo='CONSULTOR DE VENDAS', observacao='ZZ vaga manual', criado_por=chefe)
        HCPrevisto.objects.create(setor=B, funcao='Consultor', quantidade=3)  # B tem 1 → 2 vagas previstas

        ca, cl, cc = Client(), Client(), Client()
        ca.force_login(chefe)
        cl.force_login(leitor)
        cc.force_login(comum)
        q = qs.montar_quadro(hoje)
        bloco = {b['setor'].id: b for c in q['carteiras'] for b in c['lojas']}

        print('== ACESSO E BOTÃO ==')
        r = cc.get('/quadro-hc/exportar/')
        t('quem não vê o quadro não baixa (volta para o início)', r.status_code == 302, r.status_code)
        r, wb = baixar(cl)
        t('quem só vê o quadro baixa', r.status_code == 200 and wb is not None, r.status_code)
        r, wb = baixar(ca)
        t('SUPERADMIN baixa', r.status_code == 200 and wb is not None, r.status_code)
        t('é .xlsx', r['Content-Type'].startswith('application/vnd.openxmlformats'), r['Content-Type'])
        t('nome com a data', re.search(rf'filename="quadro-hc-{hoje:%Y-%m-%d}_\d{{4}}\.xlsx"',
                                        r['Content-Disposition']) is not None, r['Content-Disposition'])
        for cliente, quem in ((ca, 'SUPERADMIN'), (cl, 'quem só vê')):
            html = cliente.get('/quadro-hc/').content.decode()
            t(f'o botão "Exportar planilha" aparece para {quem}',
              'id="btExportar"' in html and 'href="/quadro-hc/exportar/"' in html)

        print('== PLANILHA SEM FILTRO ==')
        t('abas Quadro, Resumo por loja e Filtros', wb.sheetnames == ['Quadro', 'Resumo por loja', 'Filtros'],
          wb.sheetnames)
        for aba in ('Quadro', 'Resumo por loja'):
            ws = wb[aba]
            c = ws['A1']
            t(f'{aba}: cabeçalho laranja em negrito', c.font.bold and c.fill.fgColor.rgb.endswith('FF6B35'),
              (c.font.bold, c.fill.fgColor.rgb))
            t(f'{aba}: congelado e com filtro automático', ws.freeze_panes == 'A2' and bool(ws.auto_filter.ref),
              (ws.freeze_panes, ws.auto_filter.ref))
        todas = linhas(wb)
        colab = [x for x in todas if x['Tipo'] == 'Colaborador']
        vagas = [x for x in todas if x['Tipo'] != 'Colaborador']
        t('uma linha por colaborador do quadro', len(colab) == q['total'], (len(colab), q['total']))
        t('uma linha por vaga em aberto (manual + HC previsto)', len(vagas) == q['vagas'], (len(vagas), q['vagas']))
        t('ninguém repetido', len({(x['Nome'], x['Login'], x['Loja']) for x in colab}) == len(colab))
        z1 = next((x for x in colab if x['Nome'] == 'Zuleica Consultora'), None)
        t('colaborador com carteira, loja, ADABAS, cargo, função e situação',
          z1 and z1['Carteira'] == 'ZZ Carteira Exporta' and z1['Loja'] == A.name and z1['ADABAS'] == 'ZZEXP01'
          and z1['Cargo'] == 'CONSULTOR DE VENDAS' and z1['Função no quadro'] == 'Consultor'
          and z1['Situação'] == 'Ativo · novo', z1)
        t('… meta do consultor, login, cidade, telefone e datas',
          z1 and z1['Meta'] == '80%' and z1['Login'] == '81099001' and z1['Cidade onde reside'] == 'JACARAÍPE - SERRA'
          and z1['Telefone'] == '27 99999-0001' and z1['Contratação'].date() == hoje - timedelta(days=10)
          and z1['Exp. 1ª'].date() == hoje - timedelta(days=10) + timedelta(days=qs.EXPERIENCIA_1), z1)
        zg = next((x for x in colab if x['Nome'] == 'Zeca Gerente Alfa'), None)
        t('gerente sem meta (não é consultor)', zg and zg['Função no quadro'] == 'Gerente' and not zg['Meta'], zg)
        z3 = next((x for x in colab if x['Nome'] == 'Zoraide Ajustada'), None)
        t('ajuste manual: função do ajuste e o motivo',
          z3 and z3['Função no quadro'] == 'Administrativo' and z3['Função vem de'] == 'ajuste manual'
          and 'ZZ cobre o ADM' in (z3['Ajuste manual'] or ''), z3)
        vz = [x for x in vagas if x['Loja'] in (A.name, B.name)]
        t('vaga manual e 2 vagas pelo HC previsto',
          sorted(x['Tipo'] for x in vz) == ['Vaga em aberto', 'Vaga pelo HC previsto', 'Vaga pelo HC previsto']
          and any(x['Obs.'] == 'ZZ vaga manual' for x in vz), vz)

        res = linhas(wb, 'Resumo por loja')
        ra = next((x for x in res if x['Loja'] == A.name), None)
        rb = next((x for x in res if x['Loja'] == B.name), None)
        t('resumo da loja A = cabeçalho da tela',
          ra and ra['Pessoas'] == bloco[A.id]['total'] == 2 and ra['Gerente'] == 1 and ra['Consultor'] == 1
          and ra['Vagas em aberto'] == 1 and not ra['Sem gerente'], ra)
        t('resumo da loja B: previsto, falta, sem gerente',
          rb and rb['Pessoas'] == 2 and rb['HC previsto'] == 3 and rb['Falta para o previsto'] == 2
          and rb['Vagas em aberto'] == 2 and rb['Sem gerente'] == 'Sim' and rb['Administrativo'] == 1, rb)
        total = res[-1]
        t('linha TOTAL soma o quadro', total['Carteira'] == 'TOTAL' and total['Pessoas'] == q['total']
          and total['Vagas em aberto'] == q['vagas'] and total['Sem gerente'] == q['sem_gerente']
          and total['Linhas exportadas'] == len(todas), total)

        print('== FILTROS DA TELA ==')
        _, wb = baixar(ca, loja=str(A.id))
        lx = linhas(wb)
        t('loja: só a loja escolhida (pessoas + vagas)', {x['Loja'] for x in lx} == {A.name} and len(lx) == 3, lx)
        _, wb = baixar(ca, carteira=str(cart.id))
        t('carteira: só as lojas dela', {x['Loja'] for x in linhas(wb)} == {A.name, B.name})
        _, wb = baixar(ca, busca='zelia')
        lx = linhas(wb)
        t('busca sem acento/caixa acha "Zélia"', [x['Nome'] for x in lx] == ['Zélia Beta'], lx)
        _, wb = baixar(ca, cargo='RECEPCIONISTA', carteira=str(cart.id))
        lx = linhas(wb)
        t('cargo exato (vaga prevista não entra)', [x['Nome'] for x in lx] == ['Zoraide Ajustada'], lx)
        _, wb = baixar(ca, rapido='vaga', carteira=str(cart.id))
        lx = linhas(wb)
        t('filtro rápido "Vagas"', len(lx) == 3 and all(x['Nome'] == 'VAGA EM ABERTO' for x in lx), lx)
        _, wb = baixar(ca, rapido='ajustado', carteira=str(cart.id))
        t('filtro rápido "Ajustados"', [x['Nome'] for x in linhas(wb)] == ['Zoraide Ajustada'])
        _, wb = baixar(ca, rapido='novo', carteira=str(cart.id))
        t('filtro rápido "Novos"', [x['Nome'] for x in linhas(wb)] == ['Zuleica Consultora'])
        _, wb = baixar(ca, sem_gerente='1', carteira=str(cart.id))
        t('sem gerente (KPI)', {x['Loja'] for x in linhas(wb)} == {B.name})
        _, wb = baixar(ca, busca='zz-nada-com-isso')
        t('nada encontrado: planilha só com o cabeçalho e TOTAL zerado',
          linhas(wb) == [] and linhas(wb, 'Resumo por loja')[-1]['Pessoas'] == 0)
        _, wb = baixar(ca, busca='zuleica', loja=str(A.id))
        filtros = {r[0]: r[1] for r in wb['Filtros'].iter_rows(values_only=True)}
        t('aba Filtros diz o que estava filtrado e quem baixou',
          f'Loja: {A.name}' in filtros.get('Filtros', '') and 'Busca: zuleica' in filtros.get('Filtros', '')
          and filtros.get('Por') == 'ZZ zzqhx.super' and filtros.get('Colaboradores') == 1, filtros)
        _, wb = baixar(ca, rapido='qualquer-coisa', carteira=str(cart.id))
        t('filtro rápido desconhecido é ignorado', len(linhas(wb)) == 7, len(linhas(wb)))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s). Rollback: nada deste teste foi gravado.')
sys.exit(1 if fail else 0)
