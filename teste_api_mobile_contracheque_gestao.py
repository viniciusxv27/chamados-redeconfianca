"""App mobile — administração do Contracheque (/api/mobile/v1/m/contracheque/gestao/).

Transação desfeita no fim; PDFs só em memória (InMemoryStorage). O leitor de PDF da importação em
lote é trocado por um dublê (o PDF de teste é em branco): o que se testa é o caminho app → view da
web → banco. Meses/anos usados nas exclusões em lote (2098/2099) não existem nos dados reais.
"""
import io
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings
from django.core.cache import caches

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pypdfium2 as pdfium
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client
from django.utils import timezone

from contracheque.models import IncomeReport, Payslip
from users.models import Sector

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
G = f'{BASE}/m/contracheque/gestao'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def pdf_bytes(paginas=1):
    doc = pdfium.PdfDocument.new()
    for _ in range(paginas):
        doc.new_page(200, 200)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def pdf(nome='holerite.pdf', paginas=1):
    return SimpleUploadedFile(nome, pdf_bytes(paginas), content_type='application/pdf')


def caminho(url):
    return url.split('testserver', 1)[-1]


for nome in settings.CACHES:
    caches[nome].clear()

memoria = InMemoryStorage()
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(Payslip._meta.get_field('pdf_file'), 'storage', memoria), \
            mock.patch.object(IncomeReport._meta.get_field('pdf_file'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'):
        setor = Sector.objects.create(name='ZZ Setor Contracheque Gestão')

        def novo(apelido, hierarquia='PADRAO', **kw):
            return User.objects.create_user(
                username=f'zzccg.{apelido}', email=f'zzccg.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZCcg{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia, **kw)

        ana = novo('ana')
        beto = novo('beto')
        admin = novo('admin', 'ADMIN')

        def holerite(user, mes, ano, assinado=False):
            p = Payslip(user=user, month=mes, year=ano, net_pay='1000.00')
            p.pdf_file.save(f'zz-ccg-{user.pk}-{ano}-{mes}.pdf', ContentFile(pdf_bytes()), save=False)
            if assinado:
                p.signed_at = timezone.now()
                p.signature_image = 'data:image/png;base64,AAAA'
                p.signature_hash = 'x' * 64
            p.save()
            return p

        h_ana = holerite(ana, 3, 2099, assinado=True)
        h_beto = holerite(beto, 3, 2099)

        def entrar(user):
            r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste',
                                                      'plataforma': 'android', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

        ca, cadm = entrar(ana), entrar(admin)

        print('== ACESSO ==')
        for rota in ('', 'pessoas/', 'holerites/', 'assinaturas/', 'informes/'):
            t(f'PADRÃO: 403 em gestao/{rota}', ca.get(f'{G}/{rota}').status_code == 403)
        t('PADRÃO: 403 ao excluir', ca.post(f'{G}/holerites/{h_beto.pk}/excluir/').status_code == 403)
        r = cadm.get(f'{G}/')
        t('admin: painel 200 com meses (13º incluído)', r.status_code == 200 and len(r.json().get('meses', [])) == 14
          and 2099 in r.json().get('anos', []), r.content[:300])
        t('admin: pessoas ativas', any(p['id'] == ana.pk for p in cadm.get(f'{G}/pessoas/').json()['pessoas']))
        t('início do módulo diz que administra', cadm.get(f'{BASE}/m/contracheque/').json().get('administra') is True)

        print('\n== LISTA ==')
        js = cadm.get(f'{G}/holerites/?ano=2099&mes=3').json()
        ids = {h['id'] for h in js['resultados']}
        t('lista: filtra ano/mês', ids == {h_ana.pk, h_beto.pk}, ids)
        t('lista: resumo assinados/pendentes', js['resumo'] == {'total': 2, 'assinados': 1, 'pendentes': 1}, js['resumo'])
        t('lista: busca por nome', {h['id'] for h in cadm.get(f'{G}/holerites/?q=ZZCcgBeto').json()['resultados']} == {h_beto.pk})
        t('lista: só não assinados', {h['id'] for h in cadm.get(f'{G}/holerites/?ano=2099&assinado=0').json()['resultados']} == {h_beto.pk})
        t('admin abre o detalhe do holerite de outra pessoa', cadm.get(f'{BASE}/m/contracheque/{h_beto.pk}/').status_code == 200)

        print('\n== IMPORTAR UM (api_import_payslip) ==')
        r = cadm.post(f'{G}/holerites/importar/', {'pessoa': str(ana.pk), 'mes': '4', 'ano': '2099', 'pdf': pdf()})
        t('importar: 200', r.status_code == 200 and r.json().get('importados') == 1, r.content[:300])
        novo_h = Payslip.objects.filter(user=ana, month=4, year=2099).first()
        t('importar: gravou com quem enviou', novo_h is not None and novo_h.uploaded_by_id == admin.pk and memoria.exists(novo_h.pdf_file.name))
        r = cadm.post(f'{G}/holerites/importar/', {'pessoa': str(ana.pk), 'mes': '4', 'ano': '2099', 'pdf': pdf()})
        t('importar repetido: 409 com o aviso da web', r.status_code == 409 and 'Já existe' in r.json().get('erro', ''), r.content[:200])
        r = cadm.post(f'{G}/holerites/importar/', {'pessoa': str(ana.pk), 'mes': '99', 'ano': '2099', 'pdf': pdf()})
        t('mês inválido: 400', r.status_code == 400)
        r = cadm.post(f'{G}/holerites/importar/', {'pessoa': str(ana.pk), 'mes': '5', 'ano': '2099'})
        t('sem PDF: 400', r.status_code == 400 and 'Preencha' in r.json().get('erro', ''))

        print('\n== IMPORTAR EM LOTE (api_bulk_import) ==')
        lido = [{'employee_name': 'ZZCcgBeto Teste', 'cpf': '', '_page_number': 0, 'net_pay': '1500.00'},
                {'employee_name': 'ZZ Pessoa Que Nao Existe Xyzw', 'cpf': '', '_page_number': 1}]
        with mock.patch('contracheque.views.extract_all_payslips', return_value=[dict(x) for x in lido]):
            r = cadm.post(f'{G}/holerites/importar-lote/', {'mes': '5', 'ano': '2099', 'pdfs': [pdf('mes.pdf', 2)]})
        js = r.json()
        t('lote: 200, 1 importado de 2', r.status_code == 200 and js.get('importados') == 1 and js.get('total') == 2, r.content[:400])
        t('lote: gravou o do Beto', Payslip.objects.filter(user=beto, month=5, year=2099).exists())
        t('lote: não encontrado listado', [n['nome'] for n in js.get('nao_encontrados', [])] == ['ZZ Pessoa Que Nao Existe Xyzw'])
        r = Client().get(caminho(js.get('planilha_nao_encontrados') or ''))
        t('lote: planilha dos não encontrados (xlsx)', r.status_code == 200 and 'spreadsheet' in r['Content-Type'], r.status_code)

        print('\n== REIMPORTAR O MÊS (api_reimport_full_month_pdf) ==')
        with mock.patch('contracheque.views.extract_all_payslips',
                        return_value=[{'employee_name': 'ZZCcgAna Teste', 'cpf': '', '_page_number': 0, 'net_pay': '1111.00'}]):
            r = cadm.post(f'{G}/holerites/reimportar-mes/', {'mes': '3', 'ano': '2099', 'pdf': pdf('mes.pdf')})
        js = r.json()
        h_ana.refresh_from_db()
        t('reimportar: atualizado', r.status_code == 200 and js.get('atualizados') == 1, r.content[:300])
        t('reimportar: assinatura desfeita (o arquivo mudou)', h_ana.signed_at is None and h_ana.signature_hash == '')

        print('\n== REENVIAR PDF / EXCLUIR ==')
        h_beto.signed_at = timezone.now()
        h_beto.save(update_fields=['signed_at'])
        r = cadm.post(f'{G}/holerites/{h_beto.pk}/reenviar-pdf/', {'pdf': pdf('novo.pdf')})
        h_beto.refresh_from_db()
        t('reenviar: 200 e assinatura volta a ser pedida', r.status_code == 200 and h_beto.signed_at is None
          and r.json()['contracheque']['assinado'] is False, r.content[:300])
        r = cadm.post(f'{G}/holerites/{h_beto.pk}/reenviar-pdf/', {'pdf': SimpleUploadedFile('x.txt', b'x')})
        t('reenviar não-PDF: 400', r.status_code == 400 and 'PDF' in r.json().get('erro', ''), r.content[:200])
        r = cadm.post(f'{G}/holerites/{novo_h.pk}/excluir/')
        t('excluir um: 200', r.status_code == 200 and not Payslip.objects.filter(pk=novo_h.pk).exists(), r.content[:200])
        t('excluir inexistente: 404', cadm.post(f'{G}/holerites/{novo_h.pk}/excluir/').status_code == 404)

        print('\n== ASSINATURAS ==')
        js = cadm.get(f'{G}/assinaturas/?mes=3&ano=2099').json()
        t('assinaturas: contas do mês', js.get('total') == 2 and js.get('assinados') == 0 and js.get('nao_assinados') == 2, js)
        t('assinaturas: setores pendentes e quem falta', 'ZZ Setor Contracheque Gestão' in js.get('setores_pendentes', [])
          and {h['pessoa']['id'] for h in js.get('pendentes', [])} == {ana.pk, beto.pk})
        t('assinaturas: ativos sem contracheque', any(p['id'] == admin.pk for p in js.get('pessoas_sem_contracheque', [])))
        r = Client().get(caminho(js['relatorio']))
        t('relatório CSV', r.status_code == 200 and 'csv' in r['Content-Type'] and 'Relatório de Assinaturas' in b''.join(r.streaming_content).decode('utf-8-sig'),
          r.status_code)

        print('\n== EXCLUIR O MÊS (api_bulk_delete) ==')
        r = cadm.post(f'{G}/holerites/excluir-mes/', {'mes': 3, 'ano': 2099}, content_type='application/json')
        t('excluir mês: 2 excluídos', r.status_code == 200 and r.json().get('excluidos') == 2, r.content[:200])
        r = cadm.post(f'{G}/holerites/excluir-mes/', {'mes': 3, 'ano': 2099}, content_type='application/json')
        t('excluir mês vazio: 404 com o aviso', r.status_code == 404 and 'Nenhum' in r.json().get('erro', ''))

        print('\n== INFORMES ==')
        lido_ir = [{'employee_name': 'ZZCcgAna Teste', 'cpf': '', 'base_year': 2098, 'exercise_year': 2099,
                    '_page_number': 0, 'total_rendimentos': '12000.00'}]
        with mock.patch('contracheque.views.extract_all_income_reports', return_value=lido_ir):
            r = cadm.post(f'{G}/informes/importar/', {'pdfs': [pdf('ir.pdf')]})
        t('informes: importado', r.status_code == 200 and r.json().get('importados') == 1, r.content[:300])
        inf = IncomeReport.objects.filter(user=ana, base_year=2098).first()
        t('informes: gravado', inf is not None and str(inf.total_rendimentos) == '12000.00')
        t('informes: lista', {i['id'] for i in cadm.get(f'{G}/informes/?ano=2098').json()['resultados']} == {inf.pk})
        r = cadm.post(f'{G}/informes/{inf.pk}/excluir/')
        t('informes: excluir um', r.status_code == 200 and not IncomeReport.objects.filter(pk=inf.pk).exists())
        with mock.patch('contracheque.views.extract_all_income_reports', return_value=[dict(x) for x in lido_ir]):
            cadm.post(f'{G}/informes/importar/', {'pdfs': [pdf('ir.pdf')]})
        r = cadm.post(f'{G}/informes/excluir-ano/', {'ano': 2098}, content_type='application/json')
        t('informes: excluir o ano', r.status_code == 200 and r.json().get('excluidos') == 1, r.content[:200])
        t('PADRÃO não importa', ca.post(f'{G}/informes/importar/', {'pdfs': [pdf()]}).status_code == 403)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
