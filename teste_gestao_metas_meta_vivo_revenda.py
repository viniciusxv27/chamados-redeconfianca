"""Gerenciamento de metas — "Arquivo de metas da Vivo" no formato "Metas Revenda" (30/11/2026).

Pedido: "em /gestao-metas/importar/ * no card 'Arquivo de metas da Vivo', deve ser como a planilha anexada
(Metas Revenda - Dezembro.xlsx), a relação com cada loja está na imagem anexada".

- uma aba por pilar: Móvel Total → móvel, Smartphones, Eletronicos, Fibra (Líquida) → fixa (FTTH + IPTV em
  quantidade, "Meta (Fis)"), Seguros, SVA; Pós Puro, Controle, NN, B2B, Contestação, Totalização e CAPA ficam de fora;
- a loja vem do CREDENC = ADABAS da loja no portal (o NOME PDV da Vivo é ignorado: "MASTERCEL VIANA" é a
  Marcílio de Noronha); sem ADABAS, vale o de-para fixo da imagem; CREDENC desconhecido aparece como não
  reconhecido; "Total" / "Total Geral" não entram;
- o mês do cabeçalho diferente da competência escolhida vira aviso na prévia;
- prévia e aplicar pela tela gravam a meta Vivo; o formato antigo (uma coluna por pilar) continua lendo.
- se a planilha real de dezembro estiver em ~/Downloads, confere as 20 lojas da imagem.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import io
import os
import sys
from datetime import date, datetime
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gmr'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gmr2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import openpyxl
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client

from gestao_metas import importacao
from gestao_metas.models import Competencia, ImportacaoMetas, LojaMeta, MetaLoja
from users.models import Sector

User = get_user_model()
ok = fail = 0
REAL = os.path.expanduser('~/Downloads/Metas Revenda - Dezembro.xlsx')
DEZ = date(2026, 12, 1)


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


CAB = ['TERR', 'GV', 'GA', 'REDE', 'CREDENC', 'NOME PDV']


def aba(wb, titulo, linhas, rotulos=('Meta (R$)',), colunas_mes=1, mes=datetime(2026, 12, 1)):
    ws = wb.create_sheet(titulo)
    ws.append([titulo] + [None] * (5 + colunas_mes))
    ws.append([None] * 6 + list(rotulos))
    ws.append(CAB + [mes] * colunas_mes)
    for credenc, nome, *valores in linhas:
        ws.append(['Espírito Santo', 'SERRA', 0, 'MASTERCEL', credenc, nome] + list(valores))
    ws.append([None, None, None, None, None, 'Total Geral'] + [99999] * colunas_mes)
    return ws


def planilha(mes=datetime(2026, 12, 1)):
    wb = openpyxl.Workbook()
    wb.active.title = 'CAPA'
    wb.active['T8'] = 'Mês:'
    lojas = [('ZZGMR-001', 'MASTERCEL VIANA'), ('ZZGMR-002', 'MASTERCEL ZZ SEM SETOR'), ('ZZGMR-404', 'MASTERCEL NAO EXISTE')]
    aba(wb, 'Móvel Pós Puro', [(c, n, 111) for c, n in lojas], mes=mes)
    aba(wb, 'Móvel Controle', [(c, n, 222) for c, n in lojas], mes=mes)
    aba(wb, 'Móvel Total', [(c, n, 333.5) for c, n in lojas], mes=mes)
    aba(wb, 'Smartphones', [(c, n, 125000) for c, n in lojas], ('Meta (R$)',), mes=mes)
    aba(wb, 'Eletronicos', [(c, n, 41000) for c, n in lojas], mes=mes)
    w = aba(wb, 'Fibra (Líquida)', [(c, n, 6786.5, 75.25, None, 555.4, 3.75) for c, n in lojas],
            ('Meta (R$)', 'Meta (Fis)', None, 'Meta (R$)', 'Meta (Fis)'), colunas_mes=5, mes=mes)
    for linha in w.iter_rows(min_row=3, max_row=3):
        linha[8].value = None  # a coluna vazia entre FTTH e IPTV
    aba(wb, 'NN', [(c, n, 194) for c, n in lojas], mes=mes)
    aba(wb, 'Seguros', [(c, n, 1202.25) for c, n in lojas], mes=mes)
    aba(wb, 'SVA', [(c, n, 991.5) for c, n in lojas], mes=mes)
    aba(wb, 'B2B', [(c, n, 154, None, 0) for c, n in lojas], ('Meta (Rec)', None, 'Meta (Rec)'), colunas_mes=3, mes=mes)
    aba(wb, 'Contestação', [(c, n, 0.01) for c, n in lojas], ('Meta (%)',), mes=mes)
    aba(wb, 'Totalização', [(c, n, 0.9) for c, n in lojas], ('Meta (%)',), mes=mes)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        chefe = User.objects.create_user(username='zz.gmr.chefe', email='zz.gmr.chefe@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
        ce = Client()
        ce.force_login(chefe)
        setor = Sector.objects.create(name='Loja ZZ Revenda', adabas='ZZGMR-001')
        loja = LojaMeta.objects.create(nome='ZZ REVENDA', chave='ZZ REVENDA', setor=setor, ordem=999)
        sem_setor = LojaMeta.objects.create(nome='ZZ SEM SETOR', chave='ZZ SEM SETOR', ordem=999)
        comp = Competencia.objects.filter(mes=DEZ).first() or Competencia.objects.create(mes=DEZ, criada_por=chefe)
        Competencia.objects.filter(pk=comp.pk).update(status=Competencia.ABERTA)
        outra = Competencia.objects.create(mes=date(2031, 5, 1), criada_por=chefe)

        print('== LEITURA ==')
        with mock.patch.dict(importacao.CREDENC_DA_LOJA, {'ZZGMR-002': 'ZZ SEM SETOR'}):
            metas, abas, extra = importacao.ler_meta_vivo(io.BytesIO(planilha()))
            por = {(m[0], m[1]): m[2] for m in metas}
            t('lê só as abas de pilar', abas == 'Móvel Total, Smartphones, Eletronicos, Fibra (Líquida), Seguros, SVA', abas)
            t('mês do cabeçalho', extra == {'meses': [DEZ]}, extra)
            t('loja pelo CREDENC = ADABAS (nome Vivo "MASTERCEL VIANA" ignorado)',
              por.get(('ZZ REVENDA', 'movel')) == 333.5 and not any('VIANA' in m[0] for m in metas), sorted(por)[:8])
            t('sem ADABAS: de-para fixo da imagem', por.get(('ZZ SEM SETOR', 'sva')) == 991.5)
            t('CREDENC desconhecido fica com o código e o nome da Vivo',
              por.get(('ZZGMR-404 · MASTERCEL NAO EXISTE', 'seguros')) == 1202.25)
            t('Móvel = Móvel Total (Pós Puro e Controle fora)', por[('ZZ REVENDA', 'movel')] == 333.5)
            t('Fixa = FTTH + IPTV em quantidade (Meta Fis)', abs(por[('ZZ REVENDA', 'fixa')] - 79.0) < 1e-9,
              por[('ZZ REVENDA', 'fixa')])
            t('Smartphone, Eletrônicos, Seguros, SVA', por[('ZZ REVENDA', 'smartphone')] == 125000
              and por[('ZZ REVENDA', 'eletronicos')] == 41000 and por[('ZZ REVENDA', 'seguros')] == 1202.25
              and por[('ZZ REVENDA', 'sva')] == 991.5)
            t('6 pilares × 3 linhas, sem Total Geral nem NN/B2B/%', len(metas) == 18
              and not any(v in (99999, 194, 154, 0.01, 0.9) for v in por.values()), len(metas))

            print('== PRÉVIA E APLICAR PELA TELA ==')
            r = ce.post('/gestao-metas/importar/', {'tipo': 'meta_vivo', 'competencia_id': comp.id,
                                                    'arquivo': SimpleUploadedFile('Metas Revenda - Dezembro.xlsx', planilha())})
            imp = ImportacaoMetas.objects.filter(tipo='META_VIVO', criado_por=chefe).order_by('-id').first()
            t('prévia criada', r.status_code == 302 and imp is not None, r.status_code)
            t('não reconhecida só a loja que não existe', imp and imp.dados['nao_reconhecidas'] == ['ZZGMR-404 · MASTERCEL NAO EXISTE'],
              imp and imp.dados['nao_reconhecidas'])
            t('mesmo mês: sem aviso', imp and not imp.dados['aviso_mes'])
            h = ce.get(f'/gestao-metas/importacoes/{imp.pk}/')
            texto = h.content.decode()
            t('tela da prévia abre e mostra as lojas', h.status_code == 200 and 'ZZ REVENDA' in texto and 'ZZGMR-404' in texto)
            ce.post(f'/gestao-metas/importacoes/{imp.pk}/', {'acao': 'aplicar'})
            gravado = {m.pilar: float(m.meta_vivo) for m in MetaLoja.objects.filter(competencia=comp, loja=loja)}
            t('aplicar grava a meta Vivo da loja', gravado == {'movel': 333.5, 'smartphone': 125000.0, 'eletronicos': 41000.0,
                                                                 'fixa': 79.0, 'seguros': 1202.25, 'sva': 991.5}, gravado)
            t('… e a loja do de-para fixo', float(MetaLoja.objects.get(competencia=comp, loja=sem_setor, pilar='movel').meta_vivo) == 333.5)

            r = ce.post('/gestao-metas/importar/', {'tipo': 'meta_vivo', 'competencia_id': outra.id,
                                                    'arquivo': SimpleUploadedFile('m.xlsx', planilha())})
            imp2 = ImportacaoMetas.objects.filter(tipo='META_VIVO', criado_por=chefe).order_by('-id').first()
            t('competência diferente do mês do arquivo: aviso na prévia', imp2 and imp2.pk != imp.pk
              and 'dez' in imp2.dados['aviso_mes'].lower() and 'mai' in imp2.dados['aviso_mes'].lower(), imp2 and imp2.dados)
            t('… e a tela mostra o aviso', 'Confira antes de aplicar' in ce.get(f'/gestao-metas/importacoes/{imp2.pk}/').content.decode())

        print('== FORMATO ANTIGO CONTINUA ==')
        wb = openpyxl.Workbook()
        wb.active.title = 'META PDV REAL'
        wb.active.append(['CN', 'PDV', 'SVA', 'FIXA', 'MOVEL', 'SEGURO'])
        wb.active.append([4, 'ZZ REVENDA', 1750, 96.13, 16753.82, 1800])
        b = io.BytesIO()
        wb.save(b)
        metas, abas, extra = importacao.ler_meta_vivo(io.BytesIO(b.getvalue()))
        t('uma coluna por pilar ainda lê', abas == 'META PDV REAL' and ['ZZ REVENDA', 'movel', 16753.82] in metas
          and extra == {}, (abas, metas))

        print('== PLANILHA REAL DE DEZEMBRO ==')
        if os.path.exists(REAL):
            metas, abas, extra = importacao.ler_meta_vivo(open(REAL, 'rb'))
            lojas = {m[0] for m in metas}
            imagem = set(importacao.CREDENC_DA_LOJA.values())
            t('as 20 lojas da imagem, nenhuma a mais', lojas == imagem, sorted(lojas ^ imagem))
            t('6 pilares × 20 lojas', len(metas) == 120 and extra == {'meses': [DEZ]}, (len(metas), extra))
            por = {(m[0], m[1]): m[2] for m in metas}
            t('Marcílio de Noronha = linha "MASTERCEL VIANA" (SVA 447,99)', round(por[('MARCILIO DE NORONHA', 'sva')], 2) == 447.99)
            t('Itacibá = linha "MASTERCEL ALTO LAGE" (SVA 436,57)', round(por[('ITACIBA', 'sva')], 2) == 436.57)
            t('Montserrat: Móvel Total 26.893,63 e Fixa 114,53 + 6,85',
              round(por[('MONTSERRAT', 'movel')], 2) == 26893.63 and round(por[('MONTSERRAT', 'fixa')], 2) == 121.39)
        else:
            print('  (pulado: planilha real não está em ~/Downloads)')
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s). Rollback: nada deste teste foi gravado.')
sys.exit(1 if fail else 0)
