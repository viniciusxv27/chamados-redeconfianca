"""Vendas (/vendas/d1/): Auditoria D-1 das vendas do portal (10/12/2026).

Pedido: "D-1 -> Uma visão praticamente identica a (/auditoria-d1/) para auditoria d-1 das vendas e ter toda a
rastreabilidade da venda, e tudo que o SUPERADMIN ou a pessoa que o SUPERADMIN colocar como gestor de d-1, estiver
fazendo em cima daquela venda. A Pessoa que fez a venda deve ser informada caso uma venda tenha sido alterada no D-1
Podendo contestar ela".

Cobre: acesso (13/12/2026: por enquanto só o SUPERADMIN — o "Gestor de D-1" e os outros voltam para /vendas/ e a
API responde 403); dias/fila/detalhe com alertas
(documento fake, serial repetido, duplicidade); conforme e reabrir; divergente corrige a venda (valor e delta,
exclusão do item, loja, vendedor, data, documento, plano) com antes/depois no histórico da venda e no log do D-1;
aviso no sino só para o vendedor; item excluído sai da conta do dashboard; o vendedor contesta uma vez (outro não
contesta); improcedente exige resposta e mantém; procedente desfaz tudo; reabrir travado com contestação aberta;
tela /vendas/d1/minhas/ e o selo na venda. Banco descartável; nada sai.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-d1-'))
(PASTA / 'zz_vendas_d1_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403
DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3',
                          'NAME': r'{PASTA}/banco.sqlite3'}}}}
class SemMigrations:
    def __contains__(self, item):
        return True
    def __getitem__(self, item):
        return None
MIGRATION_MODULES = SemMigrations()
USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-d1'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-d1-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_d1_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from core.models import Notification  # noqa: E402
from users.models import Sector  # noqa: E402
from vendas import d1, views  # noqa: E402
from vendas.models import (AcessoVendas, ContestacaoD1, LogD1, Plano, RegistroAlteracao, Venda,  # noqa: E402
                           VendaProduto, VendaServico, VerificacaoD1)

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


def gerar_cpf(base9):
    d = [int(c) for c in base9]
    for tamanho in (9, 10):
        soma = sum(d[i] * (tamanho + 1 - i) for i in range(tamanho))
        d.append((soma * 10) % 11 % 10)
    return ''.join(map(str, d))


CPF, CPF2 = gerar_cpf('529982247'), gerar_cpf('111444777')
loja = Sector.objects.create(name='Loja ZZ D1')
loja2 = Sector.objects.create(name='Loja ZZ D1 Outra')
admin = User.objects.create_user(username='zz.d1.adm', email='zz.d1.adm@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Ana', last_name='Super', hierarchy='SUPERADMIN', sector=loja)
gestor = User.objects.create_user(username='zz.d1.gestor', email='zz.d1.gestor@exemplo-teste.local', password='S3nha!teste',
                                  first_name='Gil', last_name='Gestor', hierarchy='PADRAO', sector=loja)
vend = User.objects.create_user(username='zz.d1.vend', email='zz.d1.vend@exemplo-teste.local', password='S3nha!teste',
                                first_name='Beto', last_name='Vendedor', hierarchy='PADRAO', sector=loja)
vend2 = User.objects.create_user(username='zz.d1.vend2', email='zz.d1.vend2@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Cida', last_name='Outra', hierarchy='PADRAO', sector=loja2)
AcessoVendas.objects.create(user=gestor, permissoes=['modulo.ver', 'd1.gerir'])
AcessoVendas.objects.create(user=vend, permissoes=['modulo.ver', 'vendas.lancar'])
AcessoVendas.objects.create(user=vend2, permissoes=['modulo.ver', 'vendas.lancar'])
ca, cg, cv, cv2 = Client(), Client(), Client(), Client()
ca.force_login(admin)
cg.force_login(gestor)
cv.force_login(vend)
cv2.force_login(vend2)

ontem = timezone.localdate() - timedelta(days=1)
quando = timezone.make_aware(datetime.combine(ontem, datetime.min.time()).replace(hour=10))
plano_a = Plano.objects.create(nome='Controle 20GB', segmentacao='CONTROLE', valor=D('55.00'))
plano_b = Plano.objects.create(nome='Controle 40GB', segmentacao='CONTROLE', valor=D('75.00'))


def nova_venda(cpf=CPF, nome='Maria Cliente', serial='SER-001', valor_plano=D('55.00'), vendedor=vend):
    v = Venda.objects.create(loja=loja, pdv_nome=loja.name, vendedor=vendedor, created_by=vendedor, cliente_nome=nome,
                             cliente_cpf=cpf, data_venda=quando)
    p = VendaProduto.objects.create(venda=v, nome_produto='Galaxy A15', categoria_slv='aparelho', valor_venda=D('1000.00'),
                                    qtde=1, serial=serial)
    s = VendaServico.objects.create(venda=v, servico='Controle', tipo_servico='MIGRACAO', segmentacao='CONTROLE',
                                    plano=plano_a, plano_novo=plano_a.nome, valor_plano=valor_plano, numero_acesso='27999887766',
                                    valor_anterior=D('40.00'), delta=valor_plano - D('40.00'))
    return v, p, s


v1, p1, s1 = nova_venda()
v2, p2, s2 = nova_venda(cpf='11111111111', nome='Joao Fake', serial='SER-001')   # doc fake + serial repetido
v3, p3, s3 = nova_venda(cpf=CPF2, nome='Lia', serial='SER-003')

print('Acesso')
t('vendedor sem D-1 não abre a esteira', cv.get('/vendas/d1/').status_code in (302, 403))
t('vendedor sem D-1 não chama a API', cv.get('/vendas/d1/api/dias/').status_code in (302, 403))
r = cg.get('/vendas/d1/')
t('gestor de D-1 não abre a esteira (só SUPERADMIN por enquanto)', r.status_code == 302 and r['Location'] == '/vendas/', r.status_code)
t('gestor de D-1 não chama a API (403 em JSON)', cg.get('/vendas/d1/api/dias/', HTTP_ACCEPT='application/json').status_code == 403)
t('gestor de D-1 não grava pela API', cg.post('/vendas/d1/api/venda/1/verificar/', data='{}', content_type='application/json').status_code == 403)
t('SUPERADMIN abre a esteira', ca.get('/vendas/d1/').status_code == 200)
t('aba D-1 aparece para o SUPERADMIN', 'Auditoria D-1' in ca.get('/vendas/d1/minhas/').content.decode())
t('aba D-1 some para o vendedor', 'href="/vendas/d1/"' not in cv.get('/vendas/d1/minhas/').content.decode())
t('"Gestor de D-1" na lista de funções', any(f[0] == 'd1.gerir' for f in __import__('vendas.permissions', fromlist=['x']).FUNCOES))

print('Fila e alertas')
j = ca.get('/vendas/d1/api/opcoes/').json()
t('opções trazem correções, penalidades, planos e lojas', len(j['correcoes']) == len(d1.CORRECOES) and j['penalidades']
  and any(p['id'] == plano_b.pk for p in j['planos']) and any(l['id'] == loja2.pk for l in j['lojas']))
j = ca.get(f'/vendas/d1/api/dias/?mes={ontem:%Y-%m}').json()
dia = next((d for d in j['dias'] if d['dia'] == ontem.isoformat()), None)
t('dia de ontem com 3 vendas pendentes', dia and dia['total'] == 3 and dia['verificadas'] == 0, dia)
j = ca.get(f'/vendas/d1/api/vendas/?dia={ontem}').json()
porid = {v['id']: v for v in j['vendas']}
t('fila do dia com as 3 vendas', set(porid) == {v1.pk, v2.pk, v3.pk})
t('documento fake vira alerta alto', any(a['nivel'] == 'alto' and 'fake' in a['txt'] for a in porid[v2.pk]['alertas']))
t('serial repetido em outra venda vira alerta', any('serial também' in a['txt'] for a in porid[v2.pk]['alertas']))
t('receita da venda = produto + serviço', porid[v1.pk]['receita'] == 1055.0, porid[v1.pk]['receita'])
j = ca.get(f'/vendas/d1/api/venda/{v1.pk}/').json()
t('detalhe com produtos, serviços e rastro do lançamento', len(j['produtos']) == 1 and len(j['servicos']) == 1
  and j['rastro'] and 'Lançou a venda' in j['rastro'][0]['txt'])
t('busca por nº da venda acha', any(x['id'] == v3.pk for x in ca.get(f'/vendas/d1/api/busca/?q={v3.pk}').json()['vendas']))
t('busca por CPF acha', any(x['id'] == v3.pk for x in ca.get(f'/vendas/d1/api/busca/?q={CPF2}').json()['vendas']))


def post(cli, url, corpo):
    return cli.post(url, json.dumps(corpo), content_type='application/json')


print('Conforme e reabrir')
r = post(ca, f'/vendas/d1/api/venda/{v3.pk}/verificar/', {'status': 'CONFORME'})
t('conforme grava', r.status_code == 200 and VerificacaoD1.objects.get(venda=v3).status == 'CONFORME', r.content[:200])
r = post(ca, f'/vendas/d1/api/venda/{v3.pk}/verificar/', {'status': 'CONFORME'})
t('verificar de novo sem reabrir é recusado', r.status_code == 400 and 'Reabra' in r.json()['erro'])
t('conforme não avisa ninguém', not Notification.objects.filter(related_object_id=v3.pk).exists())
r = post(ca, f'/vendas/d1/api/venda/{v3.pk}/reabrir/', {'motivo': 'olhar de novo'})
t('reabrir volta para pendente', r.status_code == 200 and not VerificacaoD1.objects.filter(venda=v3).exists())
t('log guarda conforme e reabertura', list(LogD1.objects.filter(venda_id=v3.pk).order_by('id').values_list('acao', flat=True))
  == ['CONFORME', 'REABRIU'])
r = post(ca, f'/vendas/d1/api/venda/{v3.pk}/verificar/', {'status': 'DIVERGENTE'})
t('divergente sem correção nem observação é recusado', r.status_code == 400)

print('Divergente corrige a venda e avisa')
antes_ind = views._indicadores(Venda.objects.filter(pk=v1.pk), admin)
r = post(ca, f'/vendas/d1/api/venda/{v1.pk}/verificar/', {
    'status': 'DIVERGENTE', 'observacao': 'conferido no VivoGo',
    'correcoes': [{'tipo': 'VALOR_INCORRETO', 'item': f'S{s1.pk}', 'valor': '45,90'},
                  {'tipo': 'DUPLICIDADE', 'item': f'P{p1.pk}'}]})
t('divergente com 2 correções grava', r.status_code == 200, r.content[:300])
s1.refresh_from_db()
p1.refresh_from_db()
t('valor do plano corrigido', s1.valor_plano == D('45.90'), s1.valor_plano)
t('delta recalculado', s1.delta == D('5.90'), s1.delta)
t('produto marcado como excluído no D-1', p1.d1_excluido)
ver = VerificacaoD1.objects.get(venda=v1)
t('receita antes/depois guardada', ver.receita_antes == D('1055.00') and ver.receita_depois == D('45.90'),
  (ver.receita_antes, ver.receita_depois))
hist = RegistroAlteracao.objects.filter(venda_id=v1.pk)
t('histórico da venda com antes/depois e o motivo do D-1',
  hist.filter(campo='valor_plano', motivo__startswith='Auditoria D-1 · Valor incorreto').exists()
  and hist.filter(campo='d1_excluido', motivo__contains='duplicidade').exists(), list(hist.values('campo', 'motivo')))
t('mesmo lote nas correções da verificação', hist.values('lote').distinct().count() == 1)
avisos = Notification.objects.filter(related_object_id=v1.pk)
t('vendedor avisado no sino', avisos.filter(user=vend).count() == 1 and '/vendas/d1/minhas/' in avisos.first().related_url)
t('ninguém mais avisado', avisos.count() == 1)
t('log com DIVERGENTE e AVISOU', set(LogD1.objects.filter(venda_id=v1.pk).values_list('acao', flat=True)) == {'DIVERGENTE', 'AVISOU'})
depois_ind = views._indicadores(Venda.objects.filter(pk=v1.pk), admin)
t('item excluído sai da conta do dashboard', str(antes_ind) != str(depois_ind))
j = ca.get(f'/vendas/d1/api/venda/{v1.pk}/').json()
t('rastro mostra a alteração e a ação do D-1', any(x['tipo'] == 'alteracao' for x in j['rastro'])
  and any(x['tipo'] == 'd1' for x in j['rastro']))
t('detalhe marca o item excluído', j['produtos'][0]['excluido'] is True)
html = cv.get(f'/vendas/{v1.pk}/').content.decode()
t('venda mostra o selo da auditoria e o item excluído', 'data-venda-d1' in html and 'excluído no D-1' in html)

print('Contestação')
html = cv.get('/vendas/d1/minhas/').content.decode()
t('vendedor vê a venda alterada e o botão de contestar', f'Venda #{v1.pk}' in html and 'Contestar esta alteração' in html)
t('outro vendedor não vê a venda', f'Venda #{v1.pk}' not in cv2.get('/vendas/d1/minhas/').content.decode())
cv2.post('/vendas/d1/minhas/', {'verificacao': ver.pk, 'venda': v1.pk, 'texto': 'não fui eu mas quero contestar'})
t('outro vendedor não contesta', not ContestacaoD1.objects.exists())
cv.post('/vendas/d1/minhas/', {'verificacao': ver.pk, 'venda': v1.pk, 'texto': 'curto'})
t('contestação curta recusada', not ContestacaoD1.objects.exists())
cv.post('/vendas/d1/minhas/', {'verificacao': ver.pk, 'venda': v1.pk, 'texto': 'O aparelho foi vendido sim, tem a nota 123.'})
c = ContestacaoD1.objects.filter(verificacao=ver).first()
t('vendedor contesta', c is not None and c.status == 'ABERTA' and c.autor == vend)
cv.post('/vendas/d1/minhas/', {'verificacao': ver.pk, 'venda': v1.pk, 'texto': 'Contestando de novo a mesma coisa'})
t('só uma contestação por verificação', ContestacaoD1.objects.filter(verificacao=ver).count() == 1)
j = ca.get(f'/vendas/d1/api/dias/?mes={ontem:%Y-%m}').json()
t('contador de contestações abertas', j['contestacoes_abertas'] == 1)
t('fila de contestações traz a venda', [x['id'] for x in ca.get('/vendas/d1/api/contestacoes/').json()['vendas']] == [v1.pk])
r = post(ca, f'/vendas/d1/api/venda/{v1.pk}/reabrir/', {})
t('reabrir travado com contestação aberta', r.status_code == 400)
r = post(ca, f'/vendas/d1/api/contestacao/{c.pk}/decidir/', {'procedente': False, 'resposta': ''})
t('improcedente sem resposta recusado', r.status_code == 400)
r = post(ca, f'/vendas/d1/api/contestacao/{c.pk}/decidir/', {'procedente': False, 'resposta': 'A nota é de outra venda.'})
c.refresh_from_db()
s1.refresh_from_db()
t('improcedente mantém a correção', r.status_code == 200 and c.status == 'IMPROCEDENTE' and s1.valor_plano == D('45.90'))
t('vendedor avisado da decisão', Notification.objects.filter(user=vend, title__contains='improcedente').exists())
r = post(ca, f'/vendas/d1/api/contestacao/{c.pk}/decidir/', {'procedente': True})
t('decidir de novo recusado', r.status_code == 400)

print('Procedente desfaz')
r = post(ca, f'/vendas/d1/api/venda/{v2.pk}/verificar/', {
    'status': 'DIVERGENTE',
    'correcoes': [{'tipo': 'DOCUMENTO_INCORRETO', 'documento': '123'}]})
t('documento inválido recusado', r.status_code == 400 and not VerificacaoD1.objects.filter(venda=v2).exists())
r = post(ca, f'/vendas/d1/api/venda/{v2.pk}/verificar/', {
    'status': 'DIVERGENTE',
    'correcoes': [{'tipo': 'DOCUMENTO_INCORRETO', 'documento': CPF2},
                  {'tipo': 'LOJA_INCORRETA', 'loja': loja2.pk},
                  {'tipo': 'VENDEDOR_INCORRETO', 'vendedor': vend2.pk},
                  {'tipo': 'DATA_INCORRETA', 'data': (ontem - timedelta(days=1)).isoformat()},
                  {'tipo': 'PLANO_INCORRETO', 'item': f'S{s2.pk}', 'plano': plano_b.pk},
                  {'tipo': 'MOVIMENTO_INELEGIVEL', 'item': f'S{s2.pk}', 'penalidade': 'REALTA'}]})
t('SUPERADMIN corrige seis coisas de uma vez', r.status_code == 200, r.content[:300])
v2.refresh_from_db()
s2.refresh_from_db()
t('documento, loja, vendedor e data trocados', v2.cliente_cpf == CPF2 and v2.loja_id == loja2.pk and v2.vendedor_id == vend2.pk
  and timezone.localtime(v2.data_venda).date() == ontem - timedelta(days=1))
t('plano trocado com o valor do plano', s2.plano_id == plano_b.pk and s2.valor_plano == D('75.00') and s2.d1_excluido)
t('aviso vai para quem fez a venda (vendedor antigo foi trocado: avisa o novo)',
  Notification.objects.filter(related_object_id=v2.pk, user=vend2).exists())
ver2 = VerificacaoD1.objects.get(venda=v2)
c2 = d1.contestar(ver2.pk, vend2, 'A venda era da minha loja, conferir o sistema.')
r = post(ca, f'/vendas/d1/api/contestacao/{c2.pk}/decidir/', {'procedente': True, 'resposta': 'ok'})
v2.refresh_from_db()
s2.refresh_from_db()
ver2.refresh_from_db()
t('procedente desfaz tudo', r.status_code == 200 and v2.cliente_cpf == '11111111111' and v2.loja_id == loja.pk
  and v2.vendedor_id == vend.pk and timezone.localtime(v2.data_venda).date() == ontem and s2.plano_id == plano_a.pk
  and s2.valor_plano == D('55.00') and not s2.d1_excluido, (v2.cliente_cpf, v2.loja_id, v2.vendedor_id, s2.valor_plano))
t('verificação fica marcada como desfeita', ver2.revertida)
j = ca.get(f'/vendas/d1/api/vendas/?dia={ontem}').json()
t('venda desfeita aparece como CONTESTADA na fila', any(x['id'] == v2.pk and x['status'] == 'CONTESTADA' for x in j['vendas']))
t('não dá para contestar de novo o que foi desfeito', 'Contestar esta alteração' not in cv2.get('/vendas/d1/minhas/').content.decode())

print('Reabrir desfaz a correção')
r = post(ca, f'/vendas/d1/api/venda/{v3.pk}/verificar/', {'status': 'DIVERGENTE', 'correcoes': [
    {'tipo': 'SERIAL_INCORRETO', 'item': f'P{p3.pk}', 'serial': 'NOVO-999'},
    {'tipo': 'LINHA_INCORRETA', 'item': f'S{s3.pk}', 'linha': '(27) 98888-7777'}]})
p3.refresh_from_db()
s3.refresh_from_db()
t('serial e linha corrigidos', r.status_code == 200 and p3.serial == 'NOVO-999' and s3.numero_acesso == '27988887777')
post(ca, f'/vendas/d1/api/venda/{v3.pk}/reabrir/', {'motivo': 'errei'})
p3.refresh_from_db()
s3.refresh_from_db()
t('reabrir volta serial e linha', p3.serial == 'SER-003' and s3.numero_acesso == '27999887766')

print('Templates')
pastas = pathlib.Path(__file__).resolve().parent / 'templates' / 'vendas'
multilinha = []
for nome in ('d1_esteira.html', 'd1_minhas.html', '_base_vendas.html', 'venda_detail.html'):
    texto = (pastas / nome).read_text()
    for m in re.finditer(r'\{#(.*?)#\}', texto, re.S):
        if '\n' in m.group(1):
            multilinha.append(nome)
t('nenhum {# #} em várias linhas', not multilinha, multilinha)
paginas = [ca.get('/vendas/d1/').content.decode(), cv.get('/vendas/d1/minhas/').content.decode()]
t('nenhum comentário vazando na tela', all('{#' not in p and '#}' not in p and '{% comment' not in p for p in paginas))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
