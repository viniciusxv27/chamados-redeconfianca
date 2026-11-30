"""Folha de Ponto no app (/api/mobile/v1/m/folha_ponto/): minhas folhas, PDF, assinatura e a gestão.

Transação desfeita no fim (nada fica no banco) e o PDF das folhas num storage em memória (nada
sobe nem é apagado no MinIO). As folhas do teste ficam em 2001, ano sem folha real, para a
exclusão do mês inteiro só alcançar as do teste.
"""
import base64
import io
import json
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client

from folhaponto.models import FolhaPonto, FolhaPontoManagerPermission
from users.models import Sector

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/folha_ponto'
ANO = 2001


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


memoria = InMemoryStorage()
FolhaPonto._meta.get_field('pdf_file').storage = memoria


def pdf_de_verdade(texto='ZZ folha'):
    from reportlab.pdfgen import canvas
    saida = io.BytesIO()
    c = canvas.Canvas(saida)
    c.drawString(72, 720, texto)
    c.showPage()
    c.save()
    return saida.getvalue()


def png_assinatura():
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (40, 20), 'white').save(buf, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


dubles = [mock.patch('api_mobile.push._enfileirar'),
          mock.patch('requests.sessions.Session.request', side_effect=RuntimeError('rede bloqueada no teste'))]
for d in dubles:
    d.start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Loja Folha App')

    def novo(apelido, hierarquia='PADRAO', **kw):
        return User.objects.create_user(
            username=f'zzfolha.{apelido}', email=f'zzfolha.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia, **kw)

    colab = novo('colab')
    outro = novo('outro')
    gestora = novo('gestora')
    FolhaPontoManagerPermission.objects.create(user=gestora)
    chefe = novo('chefe', hierarquia='SUPERADMIN')

    def folha(user, mes, **kw):
        return FolhaPonto.objects.create(user=user, month=mes, year=ANO,
                                         pdf_file=ContentFile(pdf_de_verdade(f'{user.pk}-{mes}'), name=f'zz_{mes}.pdf'),
                                         employee_name=user.get_full_name(), total_trabalhadas='170:00',
                                         total_saldo='+02:00', daily_records=[{'dia': '01/10', 'semana': 'segunda',
                                                                               'registro': '08:00 12:00 13:00 17:00'}], **kw)

    out = folha(colab, 10)        # fechamento (mensal): assinável
    nov = folha(colab, 11)        # a mais recente: semanal (prévia)
    alheia = folha(outro, 10)

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'android'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    cc, co, cg, cs = entrar(colab), entrar(outro), entrar(gestora), entrar(chefe)

    def post(c, url, corpo):
        return c.post(url, json.dumps(corpo), content_type='application/json')

    print('== ENTRADA ==')
    t('aparece em /modulos/ para todo logado', 'folha_ponto' in {m['chave'] for m in cc.get(f'{BASE}/modulos/').json()})
    t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))

    print('\n== MINHAS FOLHAS ==')
    r = cc.get(f'{M}/', {'ano': ANO})
    j = r.json()
    ids = [f['id'] for f in j['folhas']]
    t('lista as minhas (mais recente primeiro)', r.status_code == 200 and ids == [nov.pk, out.pk] and j['ano'] == ANO, r.content[:300])
    por_id = {f['id']: f for f in j['folhas']}
    t('periodicidade da web: novembro semanal, outubro assinável',
      por_id[nov.pk]['semanal'] and not por_id[nov.pk]['pode_assinar'] and por_id[out.pk]['pode_assinar']
      and j['pendentes'] == 1, j['folhas'])
    t('colaborador não é gestor', j['gestor'] is False and j['acessos'] is False)
    t('lista de outra pessoa não traz as minhas', alheia.pk not in ids and not ({out.pk, nov.pk} & {
        f['id'] for f in co.get(f'{M}/').json()['folhas']}))

    print('\n== DETALHE E PDF ==')
    r = cc.get(f'{M}/{out.pk}/')
    j = r.json()
    t('detalhe: totais, marcações e PDF', r.status_code == 200 and j['proprio'] and j['pdf'] and j['pdf_assinado'] is None
      and j['marcacoes'][0]['registro'] == '08:00 12:00 13:00 17:00'
      and any(x['rotulo'] == 'Horas trabalhadas' for x in j['totais']), r.content[:300])
    t('folha de outra pessoa: 404', co.get(f'{M}/{out.pk}/').status_code == 404)
    t('quem gere a Folha abre a de qualquer um', cg.get(f'{M}/{out.pk}/').status_code == 200)
    r = Client().get(j['pdf'].split('testserver', 1)[1])
    t('PDF pela view da web (link assinado)', r.status_code == 200 and b''.join(r.streaming_content).startswith(b'%PDF'))
    from django.core import signing
    alheio = signing.dumps({'u': outro.pk, 't': 'folha_ponto', 'i': str(out.pk)}, salt='api_mobile.arquivo', compress=True)
    t('link no nome de outra pessoa: 404', Client().get(f'{BASE}/arquivo/{alheio}/').status_code == 404)

    print('\n== ASSINATURA ==')
    png = png_assinatura()
    r = post(cc, f'{M}/{nov.pk}/assinar/', {'signature': png})
    t('semanal não se assina (409 da view)', r.status_code == 409 and 'semanal' in r.json()['erro'], r.content[:200])
    r = post(cc, f'{M}/{out.pk}/assinar/', {'signature': 'nada'})
    t('formato inválido: 400', r.status_code == 400)
    r = post(cg, f'{M}/{out.pk}/assinar/', {'signature': png})
    t('gestora não assina a folha de outra pessoa (403)', r.status_code == 403)
    r = post(cc, f'{M}/{out.pk}/assinar/', {'signature': png})
    j = r.json()
    out.refresh_from_db()
    t('assinar pela view da web', r.status_code == 200 and j['assinada'] and j['assinatura']['hash']
      and out.signature_user_agent is not None and out.signed_at, r.content[:300])
    t('não assina duas vezes (409)', post(cc, f'{M}/{out.pk}/assinar/', {'signature': png}).status_code == 409)
    r = Client().get(j['pdf_assinado'].split('testserver', 1)[1])
    t('PDF assinado (com certificado)', r.status_code == 200 and b''.join(r.streaming_content).startswith(b'%PDF'))

    print('\n== GESTÃO ==')
    t('colaborador: 403 na lista de gestão', cc.get(f'{M}/admin/').status_code == 403)
    r = cg.get(f'{M}/admin/', {'ano': ANO, 'q': 'ZZColab'})
    j = r.json()
    t('gestão: lista com busca e ano', r.status_code == 200 and {f['id'] for f in j['resultados']} == {out.pk, nov.pk}
      and j['contagem']['assinadas'] == 1 and j['acessos'] is False, r.content[:300])
    j = cg.get(f'{M}/admin/', {'ano': ANO, 'periodicidade': 'semanal', 'q': 'ZZ'}).json()
    t('filtro de periodicidade', {f['id'] for f in j['resultados']} == {nov.pk}, j['resultados'])
    j = cg.get(f'{M}/admin/', {'ano': ANO, 'loja': setor.pk}).json()
    t('filtro de loja (setor principal com "Loja")', {f['id'] for f in j['resultados']} == {out.pk, nov.pk, alheia.pk})
    r = post(cg, f'{M}/{nov.pk}/periodicidade/', {'acao': 'mensal'})
    t('forçar mensal libera a assinatura', r.status_code == 200 and r.json()['folha']['periodicidade_manual'] == 'mensal'
      and cc.get(f'{M}/{nov.pk}/').json()['pode_assinar'], r.content[:300])
    t('colaborador não muda periodicidade (403)', post(cc, f'{M}/{nov.pk}/periodicidade/', {'acao': 'auto'}).status_code == 403)
    r = post(cg, f'{M}/{nov.pk}/periodicidade/', {'acao': 'xyz'})
    t('ação inválida: 400 com a mensagem da view', r.status_code == 400 and 'inválida' in r.json()['erro'])
    r = cg.post(f'{M}/{out.pk}/reenviar-pdf/', {'pdf_file': SimpleUploadedFile('nova.pdf', pdf_de_verdade('nova'),
                                                                                 content_type='application/pdf')})
    out.refresh_from_db()
    t('reenviar o PDF desfaz a assinatura', r.status_code == 200 and not out.is_signed and r.json()['folha']['assinada'] is False,
      r.content[:300])
    r = cg.post(f'{M}/{out.pk}/reenviar-pdf/', {'pdf_file': SimpleUploadedFile('x.txt', b'oi', content_type='text/plain')})
    t('reenviar arquivo que não é PDF: 400', r.status_code == 400)

    r = cg.get(f'{M}/admin/importacao/')
    t('importação: pessoas, meses e anos', r.status_code == 200 and len(r.json()['meses']) == 12
      and colab.pk in {p['id'] for p in r.json()['pessoas']})
    r = cg.post(f'{M}/admin/importar/?modo=individual', {'user_id': outro.pk, 'month': 9, 'year': ANO,
                                                        'pdf_file': SimpleUploadedFile('f.pdf', pdf_de_verdade('set'),
                                                                                       content_type='application/pdf')})
    t('importar individual pela view', r.status_code == 200 and r.json().get('success')
      and FolhaPonto.objects.filter(user=outro, month=9, year=ANO).exists(), r.content[:300])
    r = cg.post(f'{M}/admin/importar/?modo=individual', {'user_id': outro.pk, 'month': 9, 'year': ANO,
                                                        'pdf_file': SimpleUploadedFile('f.pdf', pdf_de_verdade('set'),
                                                                                       content_type='application/pdf')})
    t('já existe sem sobrescrever: 409', r.status_code == 409 and 'Sobrescrever' in r.json()['erro'])
    t('modo inválido: 400', cg.post(f'{M}/admin/importar/?modo=xyz', {}).status_code == 400)
    t('colaborador não importa (403)', cc.post(f'{M}/admin/importar/?modo=individual', {}).status_code == 403)
    r = cg.post(f'{M}/admin/importar/?modo=lote', {'month': 8, 'year': ANO,
                                                  'pdf_files': [SimpleUploadedFile('l.pdf', pdf_de_verdade('lote'),
                                                                                   content_type='application/pdf')]})
    t('importar em lote responde com o resultado por arquivo', r.status_code == 200 and 'results' in r.json(), r.content[:300])

    j = cg.get(f'{M}/admin/', {'ano': ANO, 'mes': 10}).json()
    r = Client().get(j['relatorio'].split('testserver', 1)[1])
    corpo = b''.join(r.streaming_content).decode('utf-8-sig') if r.status_code == 200 else ''
    t('relatório de assinaturas (CSV da web)', r.status_code == 200 and 'Relatório de Assinaturas' in corpo
      and 'ZZColab' in corpo, r.status_code)

    r = post(cg, f'{M}/{alheia.pk}/excluir/', {})
    t('excluir uma folha', r.status_code == 200 and not FolhaPonto.objects.filter(pk=alheia.pk).exists(), r.content[:200])
    r = post(cg, f'{M}/admin/excluir-lote/', {'month': 9, 'year': ANO})
    t('excluir o mês inteiro (só o do teste: 2001)', r.status_code == 200 and r.json()['deleted'] == 1
      and not FolhaPonto.objects.filter(month=9, year=ANO).exists(), r.content[:200])
    r = post(cg, f'{M}/admin/excluir-lote/', {'month': 9, 'year': ANO})
    t('mês vazio: 404 da view', r.status_code == 404)

    print('\n== ACESSOS ==')
    t('quem só gere a Folha não mexe nos acessos (403)', cg.get(f'{M}/admin/acessos/').status_code == 403)
    r = cs.get(f'{M}/admin/acessos/')
    t('SUPERADMIN vê os liberados', r.status_code == 200 and gestora.pk in {p['pessoa']['id'] for p in r.json()['liberados']})
    r = post(cs, f'{M}/admin/acessos/', {'acao': 'grant', 'user_id': colab.pk})
    t('liberar', r.status_code == 200 and FolhaPontoManagerPermission.objects.filter(user=colab).exists(), r.content[:200])
    t('liberado vira gestor', cc.get(f'{M}/').json()['gestor'] is True)
    r = post(cs, f'{M}/admin/acessos/', {'acao': 'revoke', 'user_id': colab.pk})
    t('remover', r.status_code == 200 and not FolhaPontoManagerPermission.objects.filter(user=colab).exists())
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for d in dubles:
        d.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
