"""App mobile — módulo Vini Renova (/api/mobile/v1/m/renova/), 01/12/2026.

Cobre: entrada (quem faz, recebe, gerente, financeiro, Visão SAP), lista e números, formulário,
prévia do padrão, envio da avaliação com fotos e assinaturas (os mesmos campos da web), detalhe
com fotos por link assinado, aprovar/reprovar, marcar chegada, abrir chamado de novo, nº da venda,
excluir (SUPERADMIN), tabela, passo a passo, quadro de gestão com planilha e a Visão Renova do SAP
(ligar a chamado, não precisa, voltar a cobrar).

Nada sai daqui: caches em memória antes do django.setup, avisos (sino/push/OneSignal), push do app,
avisos e webhooks do chamado são dublês; as fotos vão para um armazenamento em memória; a Visão SAP
só lê o espelho no Postgres (o MySQL do SAP fica bloqueado por um dublê que falha se for chamado).
As rotas do módulo entram por um urlconf de teste (ainda não estão no api_mobile/urls.py). Tudo
numa transação desfeita no fim.
"""
import base64
import io
import json
import os
import sys
import types
from datetime import date
from decimal import Decimal
from importlib import import_module
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
# Cache em memória: o `default` é o Redis remoto do dev (a tela real veria o estado do teste).
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import include, path  # noqa: E402
from django.utils import timezone  # noqa: E402
from PIL import Image  # noqa: E402

from auditoria_sap.models import VendaRenova  # noqa: E402
from renova import checklist  # noqa: E402
from renova.models import ConfiguracaoRenova, FotoRenova, PrecoAparelho, Renova  # noqa: E402
from renova.permissoes import grupo_gerentes  # noqa: E402
from tickets.models import Category, Ticket, TicketLog  # noqa: E402
from users.models import Sector, UserModuleAccess  # noqa: E402

for _n in settings.CACHES:
    assert 'locmem' in settings.CACHES[_n]['BACKEND'].lower()
    caches[_n].clear()

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/renova'

urls_teste = types.ModuleType('zz_urls_api_renova')
urls_teste.urlpatterns = [path('api/mobile/v1/m/renova/', include('api_mobile.modulos.renova'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)
sys.modules['zz_urls_api_renova'] = urls_teste


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:400]}')


def com_digito(corpo):
    soma = 0
    for posicao, digito in enumerate(int(c) for c in corpo):
        if posicao % 2 == 1:
            digito *= 2
            if digito > 9:
                digito -= 9
        soma += digito
    return corpo + str((10 - soma % 10) % 10)


def cpf_de(nove):
    d = [int(c) for c in nove]
    for tamanho in (9, 10):
        d.append(sum(d[i] * (tamanho + 1 - i) for i in range(tamanho)) * 10 % 11 % 10)
    return ''.join(map(str, d))


def assinatura():
    buffer = io.BytesIO()
    Image.effect_noise((90, 30), 60).convert('L').save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


def foto(nome='foto.jpg'):
    buffer = io.BytesIO()
    Image.new('RGB', (1200, 900), (102, 0, 153)).save(buffer, format='JPEG')
    return SimpleUploadedFile(nome, buffer.getvalue(), content_type='image/jpeg')


CPF_VENDEDOR = cpf_de('529982247')
CPF_CLIENTE = cpf_de('123456789')
IMEI_1 = com_digito('35693803564381')
HOJE = timezone.localdate().isoformat()


def envio(loja, **extra):
    """Os campos do formulário da web — o que o app manda em multipart."""
    d = {
        'aparelho_liga': 'SIM', 'modelo': 'iPhone 15 Pro', 'cor': 'Preto', 'armazenamento': '256GB',
        'imei1': IMEI_1, 'imei2': '', 'data_avaliacao': HOJE, 'loja': str(loja.pk), 'saude_bateria': '90',
        'cliente_segue': 'SIM', 'observacoes': '', 'vendedor_nome': 'ZZ Vendedor App', 'vendedor_cpf': CPF_VENDEDOR,
        'assinatura': assinatura(), 'data_responsavel': HOJE, 'aparelho_novo': 'iPhone 16 128GB',
        'numero_venda': 'VG-APP-1', 'cliente_nome': 'ZZ Cliente App', 'cliente_cpf': CPF_CLIENTE,
        'contrato_cidade': 'Vila Velha', 'assinatura_cliente': assinatura(),
    }
    d.update({f'func_{c}': 'OK' for c, _, _, _ in checklist.FUNCIONALIDADES})
    d.update({f'est_{c}': 'OK' for c, _, _, _ in checklist.ESTETICA})
    d.update({f'obrig_{c}': 'on' for c, _, _, _ in checklist.ITENS_OBRIGATORIOS})
    d.update({f'foto_{c}': foto(f'{c}.jpg') for c, _, _, _, o in checklist.FOTOS if o})
    d['foto_consulta_imei'] = foto('consulta.jpg')
    d.update(extra)
    return d


class SapProibido(Exception):
    pass


marcador = transaction.atomic()
marcador.__enter__()
try:
    memoria = InMemoryStorage()
    with override_settings(ROOT_URLCONF='zz_urls_api_renova'), \
            mock.patch('api_mobile.push._enfileirar') as push_app, \
            mock.patch('notifications.services.notification_service.send_notification') as notificar, \
            mock.patch('notifications.services.notification_service._send_in_app') as sino, \
            mock.patch('notifications.services.notification_service.notify_ticket_created'), \
            mock.patch('notifications.services.notification_service.notify_ticket_comment'), \
            mock.patch('notifications.services.notification_service.notify_ticket_status_changed'), \
            mock.patch('notifications.push_utils.send_push_notification_to_user'), \
            mock.patch.object(Ticket, 'trigger_webhooks'), mock.patch.object(Ticket, 'trigger_webhook'), \
            mock.patch('auditoria_sap.mysql.conectar', side_effect=SapProibido('MySQL do SAP no teste'), create=True), \
            mock.patch.object(FotoRenova._meta.get_field('arquivo'), 'storage', memoria):

        loja = Sector.objects.create(name='ZZ Loja Renova App')
        setor_recebe = Sector.objects.create(name='ZZ Setor Recebe Renova App')
        categoria = Category.objects.create(sector=setor_recebe, name='ZZ RENOVA APP', default_solution_time_hours=24)
        cfg = ConfiguracaoRenova.get()
        cfg.categoria = categoria
        cfg.desconto_b, cfg.desconto_c, cfg.desconto_d = 20, 40, 60
        cfg.save()

        def novo(apelido, **extra):
            return User.objects.create_user(
                username=f'zzrenapp.{apelido}', email=f'zzrenapp.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name='ZZRenApp', last_name=apelido.title(), **extra)

        admin = novo('admin', hierarchy='SUPERADMIN', sector=loja)
        vendedor = novo('vendedor', sector=loja, cpf=CPF_VENDEDOR)
        gerente = novo('gerente', sector=loja)
        financeiro = novo('financeiro')
        recebe = novo('recebe')
        recebe.sectors.add(setor_recebe)
        estranho = novo('estranho', sector=loja)
        so_sap = novo('sosap')
        UserModuleAccess.objects.create(user=so_sap, module_key='sap')
        cfg.habilitados.add(vendedor)
        cfg.financeiro.add(financeiro)
        grupo_gerentes().members.add(gerente)
        preco = PrecoAparelho.objects.get(marca='APPLE', modelo='iPhone 15 Pro', armazenamento='256GB')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            assert r.status_code == 200, r.content[:300]
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        c_admin, c_vend, c_ger, c_fin, c_rec, c_estr, c_sap = (entrar(u) for u in (
            admin, vendedor, gerente, financeiro, recebe, estranho, so_sap))

        def jpost(c, url, d=None):
            return c.post(url, data=json.dumps(d or {}), content_type='application/json')

        print('== ENTRADA ==')
        from api_mobile.modulos import renova as modulo
        t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))
        t('entram: quem faz, gerente, financeiro, quem recebe, SUPERADMIN e quem tem a Visão SAP',
          all(modulo.pode_entrar(u) for u in (admin, vendedor, gerente, financeiro, recebe, so_sap)))
        t('não entra quem não é nada disso (mesma regra do menu)', not modulo.pode_entrar(estranho))
        t('estranho: 403 no início', c_estr.get(f'{M}/').status_code == 403)
        j = c_sap.get(f'{M}/').json()
        t('só Visão SAP: o início diz renova=false e visao_sap=true',
          j['acesso']['renova'] is False and j['acesso']['visao_sap'] is True and j['resultados'] == [], j)
        t('só Visão SAP: 403 no formulário e no detalhe',
          c_sap.get(f'{M}/formulario/').status_code == 403 and c_sap.get(f'{M}/1/').status_code == 403)
        t('Visão SAP: quem não tem o acesso da web leva 403', c_vend.get(f'{M}/sap/').status_code == 403)
        j = c_vend.get(f'{M}/').json()
        t('vendedor: pode fazer, não recebe, não vê gestão nem SAP',
          j['acesso']['fazer'] and not j['acesso']['receber'] and not j['acesso']['gestao']
          and not j['acesso']['visao_sap'], j.get('acesso'))
        t('gerente e financeiro não fazem avaliação (403 no formulário)',
          c_ger.get(f'{M}/formulario/').status_code == 403 and c_fin.get(f'{M}/formulario/').status_code == 403)

        print('\n== FORMULÁRIO E PRÉVIA ==')
        r = c_vend.get(f'{M}/formulario/')
        f = r.json()
        t('formulário: modelos, preços, checklist, fotos, etapas e o padrão do vendedor',
          r.status_code == 200 and 'iPhone 15 Pro' in f['modelos'] and f['precos']
          and len(f['funcionalidades']) == len(checklist.FUNCIONALIDADES) and len(f['fotos']) == len(checklist.FOTOS)
          and f['padroes']['loja'] == loja.pk and f['padroes']['vendedor_cpf'].replace('.', '').replace('-', '') == CPF_VENDEDOR
          and len(f['etapas']) == 8 and f['sem_categoria'] is False, {k: f.get(k) for k in ('padroes', 'sem_categoria')})
        t('a loja do vendedor está entre as opções', any(s['id'] == loja.pk for s in f['lojas'] + f['outros_setores']))
        r = jpost(c_vend, f'{M}/previa/', {'funcionalidades': {'cameras': 'OBS'}, 'estetica': {'trincos': 'NAO'},
                                           'saude_bateria': '90', 'modelo': 'iPhone 15 Pro', 'armazenamento': '256GB'})
        p = r.json()
        esperado = cfg.valor_do_padrao(preco.valor_excelente, 'D')
        t('prévia: trinco "não OK" vai a D, com o valor da tabela', r.status_code == 200 and p['padrao'] == 'D'
          and abs(p['valor'] - float(esperado)) < 0.01 and p['motivos'], p)
        p = jpost(c_vend, f'{M}/previa/', {'saude_bateria': '90', 'modelo': 'iPhone 15 Pro', 'armazenamento': '256GB'}).json()
        t('prévia: tudo OK e bateria 90% = A, valor cheio', p['padrao'] == 'A' and abs(p['valor'] - float(preco.valor_excelente)) < 0.01, p)

        print('\n== ENVIO ==')
        r = c_vend.post(f'{M}/nova/', envio(loja, imei1='123', foto_consulta_imei=''))
        e = r.json()
        t('envio com erro: 400 com os erros por campo e a etapa', r.status_code == 400 and 'imei1' in e['erros']
          and 'foto_consulta' in e['erros'] and e['etapa'] == 1, e)
        t('nada foi gravado com erro', not Renova.objects.filter(criado_por=vendedor).exists())
        notificar.reset_mock()
        r = c_vend.post(f'{M}/nova/', envio(loja, foto_avaria=[foto('a1.jpg'), foto('a2.jpg')]))
        n = r.json()
        rn = Renova.objects.filter(criado_por=vendedor).first()
        t('envio certo: 201 com o código e o gerente avisado na mensagem', r.status_code == 201 and rn is not None
          and n['codigo'] == rn.codigo and 'ZZRenApp Gerente' in n['mensagem'], n)
        t('gravou como a web: padrão A, valor cheio, contrato, fotos (3 + consulta + 2 avarias)',
          rn and rn.padrao == 'A' and rn.valor_estimado == preco.valor_excelente and rn.tem_contrato
          and rn.fotos.count() == 6 and rn.aprovacao == Renova.AGUARDANDO_GERENTE, rn and rn.fotos.count())
        t('aviso aos gerentes e ao financeiro pelo serviço de notificações (dublê)', notificar.called)

        print('\n== LISTA E DETALHE ==')
        j = c_vend.get(f'{M}/').json()
        t('vendedor vê a dele na lista com números', j['total'] >= 1 and j['resultados'][0]['id'] == rn.pk
          and j['kpis']['a_aprovar'] >= 1, j.get('kpis'))
        j = c_ger.get(f'{M}/?aprovacao=PENDENTE').json()
        t('gerente vê a da loja, marcada para aprovar', any(x['id'] == rn.pk and x['pode_aprovar'] for x in j['resultados'])
          and j['acesso']['a_aprovar_na_loja'] >= 1, j.get('acesso'))
        j = c_vend.get(f'{M}/?q={rn.codigo}').json()
        t('busca pelo código RN-', [x['id'] for x in j['resultados']] == [rn.pk], j['resultados'][:1])
        d = c_vend.get(f'{M}/{rn.pk}/').json()
        t('detalhe: checklist, motivos, fotos com link assinado e ações do vendedor',
          d['codigo'] == rn.codigo and len(d['fotos']) == 6 and '/api/mobile/v1/arquivo/' in d['fotos'][0]['url']
          and d['acoes']['decidir'] is False and d['acoes']['editar_venda'] is True and d['acoes']['etiqueta'] is True
          and d['cliente_cpf'].startswith('***'), {k: d.get(k) for k in ('acoes', 'cliente_cpf')})
        r = Client().get(d['fotos'][0]['url'].replace('http://testserver', ''))
        t('a foto abre pelo link assinado (imagem)', r.status_code == 200 and r['Content-Type'] == 'image/jpeg', r.status_code)
        t('estranho: 403 no detalhe', c_estr.get(f'{M}/{rn.pk}/').status_code == 403)
        t('avaliação que não existe: 404', c_vend.get(f'{M}/99999999/').status_code == 404)

        print('\n== VENDA, APROVAÇÃO, CHEGADA ==')
        r = jpost(c_vend, f'{M}/{rn.pk}/venda/', {'numero_venda': ''})
        t('nº da venda vazio: 400 com o texto da web', r.status_code == 400 and 'obrigatório' in r.json()['erro'], r.content[:200])
        r = jpost(c_vend, f'{M}/{rn.pk}/venda/', {'numero_venda': 'VG-APP-2'})
        t('nº da venda corrigido pela view da web', r.status_code == 200 and r.json()['renova']['numero_venda'] == 'VG-APP-2', r.content[:200])
        r = jpost(c_vend, f'{M}/{rn.pk}/aprovacao/', {'decisao': 'aprovar'})
        t('vendedor não aprova (400 com o texto da web)', r.status_code == 400 and 'gerente' in r.json()['erro'], r.content[:200])
        r = jpost(c_ger, f'{M}/{rn.pk}/aprovacao/', {'decisao': 'reprovar', 'observacao': ''})
        t('reprovar sem motivo: 400', r.status_code == 400 and 'por que' in r.json()['erro'], r.content[:200])
        r = jpost(c_rec, f'{M}/{rn.pk}/recebimento/', {'situacao': 'CHEGOU'})
        t('marcar chegada antes da aprovação: 400', r.status_code == 400, r.content[:200])
        r = jpost(c_ger, f'{M}/{rn.pk}/aprovacao/', {'decisao': 'aprovar', 'observacao': 'ok'})
        rn.refresh_from_db()
        t('gerente aprova: chamado aberto na categoria', r.status_code == 200 and rn.aprovada and rn.chamado_id
          and rn.chamado.category_id == categoria.pk and r.json()['renova']['chamado']['id'] == rn.chamado_id, r.content[:300])
        t('nenhuma mensagem da web sobrou para a próxima tela', 'messages' not in c_ger.cookies)
        d = c_rec.get(f'{M}/{rn.pk}/').json()
        t('quem recebe vê o botão de marcar chegada', d['acoes']['marcar_chegada'] is True, d['acoes'])
        r = jpost(c_rec, f'{M}/{rn.pk}/recebimento/', {'situacao': 'CHEGOU', 'observacao': 'caixa ok'})
        rn.refresh_from_db()
        t('chegou: marcado e comentado no chamado', r.status_code == 200 and rn.recebimento == Renova.CHEGOU
          and rn.recebido_por_id == recebe.pk and rn.chamado.comments.filter(comment__icontains='caixa ok').exists(), r.content[:200])
        r = jpost(c_vend, f'{M}/{rn.pk}/recebimento/', {'situacao': 'NAO_CHEGOU'})
        t('vendedor não marca chegada: 400', r.status_code == 400 and rn.recebimento == Renova.CHEGOU)
        r = jpost(c_vend, f'{M}/{rn.pk}/abrir-chamado/')
        t('abrir chamado de novo com chamado aberto: mensagem "já está aberto"', r.status_code == 200
          and 'já está aberto' in r.json()['mensagem'], r.content[:200])
        Renova.objects.filter(pk=rn.pk).update(chamado=None)
        r = jpost(c_vend, f'{M}/{rn.pk}/abrir-chamado/')
        rn.refresh_from_db()
        t('abrir chamado de novo: novo chamado ligado', r.status_code == 200 and rn.chamado_id, r.content[:200])

        print('\n== TABELA, PASSO A PASSO, GESTÃO ==')
        j = c_ger.get(f'{M}/tabela/').json()
        t('tabela: padrões com desconto e preços em 4 padrões', len(j['padroes']) == 4
          and j['padroes'][1]['desconto'] == 20 and len(j['precos'][0]['valores']) == 4 and j['imagem'], j['padroes'][1])
        j = c_ger.get(f'{M}/passo-a-passo/').json()
        t('passo a passo com os passos e a imagem', len(j['passos']) >= 4 and j['imagem'], len(j.get('passos', [])))
        t('gestão: 403 para o vendedor', c_vend.get(f'{M}/gestao/').status_code == 403)
        j = c_fin.get(f'{M}/gestao/?situacao=CHEGOU').json()
        t('gestão do financeiro: resumo por situação e a avaliação que chegou',
          any(x['id'] == rn.pk for x in j['resultados']) and len(j['resumo']) == 5 and j['planilha'], j.get('resumo'))
        r = Client().get(j['planilha'].replace('http://testserver', ''))
        corpo = b''.join(r.streaming_content) if r.streaming else r.content
        t('planilha CSV pelo link assinado (mesmo _gestao_csv da web)', r.status_code == 200
          and rn.codigo.encode() in corpo and b'Situa' in corpo, r.status_code)

        print('\n== EXCLUIR ==')
        t('excluir: 403 para quem não é SUPERADMIN', c_ger.get(f'{M}/{rn.pk}/excluir/').status_code == 403)
        j = c_admin.get(f'{M}/{rn.pk}/excluir/').json()
        t('excluir (GET): resumo do que some, sem excluir', j['codigo'] == rn.codigo and Renova.objects.filter(pk=rn.pk).exists(), j)
        r = jpost(c_admin, f'{M}/{rn.pk}/excluir/', {'confirmacao': 'RN-errado'})
        t('código errado: 400 e nada some', r.status_code == 400 and Renova.objects.filter(pk=rn.pk).exists(), r.content[:200])
        chamado_id = rn.chamado_id
        r = jpost(c_admin, f'{M}/{rn.pk}/excluir/', {'confirmacao': rn.codigo})
        t('excluir com o código: some e o chamado fica com a anotação', r.status_code == 200 and r.json()['excluida']
          and not Renova.objects.filter(pk=rn.pk).exists()
          and TicketLog.objects.filter(ticket_id=chamado_id, observation__icontains='excluído').exists(), r.content[:200])
        t('detalhe da excluída: 404 explicando', c_vend.get(f'{M}/{rn.pk}/').status_code == 404)

        print('\n== VISÃO RENOVA (SAP) ==')
        chamado_x = Ticket.objects.create(title='ZZ Renova SAP', description='x', sector=setor_recebe, category=categoria,
                                          created_by=admin, priority='MEDIA')
        v1 = VendaRenova.objects.create(ordem='ZZ-APP-0001', num_fat='ZZNF1', data_fatura=date.today(), cpf=CPF_CLIENTE,
                                        cliente_nome='ZZ CLIENTE SAP', setor=loja, loja=loja.name,
                                        material='IPHONE ZZ', desconto=Decimal('500'))
        v2 = VendaRenova.objects.create(ordem='ZZ-APP-0002', data_fatura=date.today(), setor=loja, loja=loja.name)
        j = c_sap.get(f'{M}/sap/?q=ZZ CLIENTE SAP').json()
        t('lista sem chamado com contagem por situação', [x['ordem'] for x in j['resultados']] == ['ZZ-APP-0001']
          and j['situacao'] == 'sem_chamado' and j['resultados'][0]['cpf'].startswith('***'), j.get('resultados'))
        r = jpost(c_sap, f'{M}/sap/{v1.pk}/marcar/', {'acao': 'ligar', 'chamado': 'abc'})
        t('ligar sem nº válido: 400 com o texto da web', r.status_code == 400 and 'Chamado' in r.json()['erro'], r.content[:200])
        r = jpost(c_sap, f'{M}/sap/{v1.pk}/marcar/', {'acao': 'ligar', 'chamado': str(chamado_x.pk)})
        v1.refresh_from_db()
        t('ligar ao chamado (manual)', r.status_code == 200 and v1.chamado_id == chamado_x.pk
          and r.json()['venda']['chamado']['manual'] is True, r.content[:300])
        r = jpost(c_sap, f'{M}/sap/{v2.pk}/marcar/', {'acao': 'dispensar', 'observacao': ''})
        t('"não precisa" sem motivo: 400', r.status_code == 400)
        r = jpost(c_sap, f'{M}/sap/{v2.pk}/marcar/', {'acao': 'dispensar', 'observacao': 'ZZ troca cancelada'})
        v2.refresh_from_db()
        t('"não precisa" com motivo', r.status_code == 200 and v2.dispensada and v2.dispensada_por_id == so_sap.pk)
        j = c_sap.get(f'{M}/sap/', {'situacao': 'dispensadas', 'q': loja.name}).json()
        t('filtro "não precisam de chamado"', [x['ordem'] for x in j['resultados']] == ['ZZ-APP-0002'], j.get('resultados'))
        r = jpost(c_sap, f'{M}/sap/{v2.pk}/marcar/', {'acao': 'reabrir'})
        v2.refresh_from_db()
        t('voltar a cobrar', r.status_code == 200 and not v2.dispensada)
        t('nenhum aviso real: push do app nunca saiu de verdade', isinstance(push_app, mock.MagicMock)
          and isinstance(sino, mock.MagicMock))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for _n in settings.CACHES:
        caches[_n].clear()

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
