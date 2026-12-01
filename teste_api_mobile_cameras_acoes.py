"""App mobile — Câmeras: ações (/api/mobile/v1/m/cameras/ … cameras_acoes.py).

Lote de alertas, nova análise da IA, câmera (nome/análise/áreas), aprendizado, configuração,
ajustes da loja, token, instalador, importar planilha, CSV dos indicadores e estado.

Roda dentro de uma transação desfeita no fim; fotos e vídeos num storage em memória; cache LocMem
antes do setup. A IA (cameras.ia.disparar), push, WhatsApp (Z-API/Evolution) e e-mail são dublês.
Nenhuma loja é tocada: o portal nunca chama o agente — tudo aqui é gravado no banco (e desfeito).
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

from django.conf import settings  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import openpyxl  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.base import ContentFile  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from cameras import servicos  # noqa: E402
from cameras.models import AcessoCamera, AlertaCamera, Canal, ConfigCameras, Gravador  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/cameras'
JPG = b'\xff\xd8\xff\xe0' + b'0' * 200 + b'\xff\xd9'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def corpo(r):
    return b''.join(r.streaming_content) if getattr(r, 'streaming', False) else r.content


memoria = InMemoryStorage()
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(AlertaCamera._meta.get_field('foto'), 'storage', memoria), \
            mock.patch.object(AlertaCamera._meta.get_field('video'), 'storage', memoria), \
            mock.patch('cameras.ia.disparar') as ia_disparar, \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('core.zapi.send_whatsapp_message') as zapi, \
            mock.patch('core.evolution.enviar_texto') as evolution, \
            mock.patch('users.resend_email.enviar') as email:
        setor = Sector.objects.create(name='ZZ Setor Cameras Acoes')

        def novo(apelido, hierarquia='PADRAO', **kw):
            return User.objects.create_user(
                username=f'zzcamac.{apelido}', email=f'zzcamac.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia, **kw)

        chefe = novo('chefe', 'SUPERADMIN')
        comum = novo('comum')
        agora = timezone.now()
        g = Gravador.objects.create(loja='ZZ Loja Acoes App', coordenador='ZZ Coord', token_hash='x' * 64,
                                    ultimo_contato=agora, versao_agente='3.1.0', serial='ZZSERIAL', usuario='admin',
                                    ip_local='192.0.2.10')
        g.definir_senha('zz-senha-gravador')
        g.save()
        c1 = Canal.objects.create(gravador=g, numero=1, nome='Porta')
        c2 = Canal.objects.create(gravador=g, numero=2)
        alertas = []
        for i in range(4):
            a = AlertaCamera(gravador=g, canal=c2, tipo='ITEM_SUMIU', confianca=70 + i, motivo='ZZ teste', prioridade=50 + i)
            a.foto.save(f'zz{i}.jpg', ContentFile(JPG), save=False)
            a.save()
            alertas.append(a)

        def entrar(user):
            r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste',
                                                      'plataforma': 'android', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

        cc, cm = entrar(chefe), entrar(comum)

        print('== ENTRADA (cameras/permissoes.py:7 e_superadmin em tudo) ==')
        rotas_get = ('estado/', f'alertas/{alertas[0].pk}/ia/', f'canais/{c1.pk}/', 'aprendizado/', 'configuracao/',
                     f'gravadores/{g.pk}/', 'indicadores/csv/')
        for rota in rotas_get:
            r = cm.get(f'{M}/{rota}')
            t(f'colaborador: 403 em GET /{rota}', r.status_code == 403, r.status_code)
        rotas_post = ('alertas/lote/', f'alertas/{alertas[0].pk}/ia/', f'canais/{c1.pk}/', 'configuracao/',
                      'configuracao/importar/', f'gravadores/{g.pk}/', f'gravadores/{g.pk}/token/',
                      f'gravadores/{g.pk}/instalador/', f'gravadores/{g.pk}/conexao-direta/',
                      f'gravadores/{g.pk}/conectar-api/')
        for rota in rotas_post:
            r = cm.post(f'{M}/{rota}', {}, content_type='application/json')
            t(f'colaborador: 403 em POST /{rota}', r.status_code == 403, r.status_code)
        t('colaborador não apagou nada', AlertaCamera.objects.filter(gravador=g).count() == 4)
        t('sem token: 401/403', Client().get(f'{M}/estado/').status_code in (401, 403))

        print('\n== ESTADO (cameras/views.py:58) ==')
        r = cc.get(f'{M}/estado/')
        js = r.json()
        t('estado: 200 com novos e situação das lojas', r.status_code == 200 and js['novos'] >= 4
          and js['lojas'][str(g.pk)] == 'online', js if r.status_code == 200 else r.content[:200])
        t('estado: último alerta novo', js['ultimo'] and js['ultimo']['id'] == alertas[-1].pk, js.get('ultimo'))

        print('\n== NOVA ANÁLISE DA IA (cameras/views.py:363) ==')
        r = cc.get(f'{M}/alertas/{alertas[0].pk}/ia/')
        t('GET ia: situação da análise', r.status_code == 200 and 'ia_status' in r.json(), r.content[:200])
        antes = AcessoCamera.objects.filter(user=chefe, acao='reanalisar_alerta').count()
        r = cc.post(f'{M}/alertas/{alertas[0].pk}/ia/', {}, content_type='application/json')
        t('POST ia: 200 com a mensagem da web', r.status_code == 200 and 'Análise da IA pedida' in r.json().get('mensagem', ''),
          r.content[:300])
        t('POST ia: a IA foi disparada (dublê) com o alerta certo', ia_disparar.call_args and ia_disparar.call_args[0][0] == alertas[0].pk)
        reg = AcessoCamera.objects.filter(user=chefe, acao='reanalisar_alerta').order_by('-id').first()
        t('POST ia: registro LGPD da view, marcado "pelo app"',
          AcessoCamera.objects.filter(user=chefe, acao='reanalisar_alerta').count() == antes + 1
          and reg.detalhe.endswith('pelo app') and reg.gravador_id == g.pk, reg and reg.detalhe)
        t('alerta inexistente: 404', cc.post(f'{M}/alertas/999999999/ia/', {}, content_type='application/json').status_code == 404)

        print('\n== ALERTAS EM LOTE (cameras/views.py:268) ==')
        r = cc.post(f'{M}/alertas/lote/', {'acao': 'FALSO', 'ids': [alertas[0].pk, alertas[1].pk]}, content_type='application/json')
        t('falso em lote sem motivo: 400 com o texto da web', r.status_code == 400 and 'é com isso que a análise aprende' in r.json().get('erro', ''),
          r.content[:300])
        t('…e nada mudou', AlertaCamera.objects.filter(pk__in=[alertas[0].pk, alertas[1].pk], status='NOVO').count() == 2)
        motivo = AlertaCamera.MotivoFalso.values[0]
        r = cc.post(f'{M}/alertas/lote/', {'acao': 'FALSO', 'motivo_falso': motivo, 'ids': [alertas[0].pk, alertas[1].pk]},
                    content_type='application/json')
        t('falso em lote com motivo: 200', r.status_code == 200 and '2 alerta(s)' in r.json().get('mensagem', ''), r.content[:300])
        marcados = AlertaCamera.objects.filter(pk__in=[alertas[0].pk, alertas[1].pk])
        t('…marcados FALSO com motivo e quem tratou', all(a.status == 'FALSO' and a.motivo_falso == motivo
                                                          and a.tratado_por_id == chefe.pk for a in marcados))
        t('…registro tratar_alertas_lote pelo app', AcessoCamera.objects.filter(
            user=chefe, acao='tratar_alertas_lote', detalhe__endswith='pelo app').exists())
        r = cc.post(f'{M}/alertas/lote/', {'acao': 'ANALISE', 'todos_do_filtro': '1',
                                           'filtros': {'status': 'abertos', 'loja': str(g.pk)}}, content_type='application/json')
        t('em análise em todos do filtro (abertos da loja): 200', r.status_code == 200, r.content[:300])
        t('…só os abertos da loja viraram ANALISE', AlertaCamera.objects.filter(gravador=g, status='ANALISE').count() == 2
          and AlertaCamera.objects.filter(gravador=g, status='FALSO').count() == 2)
        r = cc.post(f'{M}/alertas/lote/', {'acao': 'apagar', 'ids': []}, content_type='application/json')
        t('lote sem nada marcado: 400 "Nenhum alerta selecionado."', r.status_code == 400 and 'Nenhum alerta' in r.json().get('erro', ''))
        r = cc.post(f'{M}/alertas/lote/', {'acao': 'xpto', 'ids': [alertas[0].pk]}, content_type='application/json')
        t('ação desconhecida: 400', r.status_code == 400)
        r = cc.post(f'{M}/alertas/lote/', {'acao': 'apagar', 'ids': [alertas[2].pk]}, content_type='application/json')
        t('apagar em lote: 200 e some com a foto', r.status_code == 200 and not AlertaCamera.objects.filter(pk=alertas[2].pk).exists(),
          r.content[:300])
        t('…registro apagar_alertas pelo app', AcessoCamera.objects.filter(user=chefe, acao='apagar_alertas',
                                                                           detalhe__endswith='pelo app').exists())

        print('\n== CÂMERA: nome, análise e áreas (cameras/views.py:132) ==')
        servicos.guardar_foto(c1.pk, JPG)
        r = cc.get(f'{M}/canais/{c1.pk}/')
        js = r.json()
        t('GET câmera: 200 com áreas, tipos e foto', r.status_code == 200 and js['titulo'] and js['tipos_zona']
          and js['foto'] and js['sentidos'] == ['direita', 'esquerda', 'cima', 'baixo'], r.content[:300])
        zonas = [{'nome': 'Porta', 'tipo': 'PORTA', 'x': .1, 'y': .1, 'w': .3, 'h': .4, 'sentido': 'esquerda'},
                 {'nome': 'Mesa', 'tipo': 'MESA', 'x': .5, 'y': .5, 'w': .2, 'h': .2},
                 {'nome': 'Mesa', 'tipo': 'MESA', 'x': .7, 'y': .1, 'w': .2, 'h': .2},
                 {'nome': 'Minúscula', 'tipo': 'MESA', 'x': .1, 'y': .1, 'w': .001, 'h': .2},
                 {'nome': 'Tipo ruim', 'tipo': 'XPTO', 'x': 1.5, 'y': -1, 'w': .5, 'h': .5}]
        r = cc.post(f'{M}/canais/{c1.pk}/', {'nome': 'ZZ Entrada', 'ia_ativa': False, 'zonas': zonas}, content_type='application/json')
        js = r.json()
        c1.refresh_from_db()
        t('POST câmera: 200', r.status_code == 200, r.content[:300])
        t('…nome e análise gravados', c1.nome == 'ZZ Entrada' and c1.ia_ativa is False)
        t('…áreas validadas pela regra da web (minúscula fora, nome repetido numerado, tipo ruim vira mostruário)',
          [z['nome'] for z in c1.zonas] == ['Porta', 'Mesa', 'Mesa 2', 'Tipo ruim'] and c1.zonas[3]['tipo'] == 'MOSTRUARIO'
          and c1.zonas[3]['x'] == 1.0 and c1.zonas[0]['sentido'] == 'esquerda', c1.zonas)
        t('…resposta com as áreas salvas', len(js.get('zonas', [])) == 4 and 'próximo sinal' in js.get('mensagem', ''))
        r = cc.post(f'{M}/canais/{c1.pk}/', {'ia_ativa': True}, content_type='application/json')
        c1.refresh_from_db()
        t('só ligar a análise não mexe nas áreas', r.status_code == 200 and c1.ia_ativa and len(c1.zonas) == 4)
        t('POST vazio: 400', cc.post(f'{M}/canais/{c1.pk}/', {}, content_type='application/json').status_code == 400)
        t('câmera inexistente: 404', cc.get(f'{M}/canais/999999999/').status_code == 404)

        print('\n== APRENDIZADO (cameras/views.py:444) ==')
        r = cc.get(f'{M}/aprendizado/')
        js = r.json()
        t('aprendizado: 200', r.status_code == 200, r.content[:300])
        t('…conta os falsos decididos da loja', js['falsos'] >= 2 and any(l['loja_id'] == g.pk and l['falsos'] == 2 for l in js['linhas']),
          [l for l in js.get('linhas', []) if l['loja_id'] == g.pk])
        t('…motivos de falso alarme com rótulo', any(m['quantos'] >= 2 for m in js['motivos']))

        print('\n== CONFIGURAÇÃO (cameras/views.py:472) ==')
        config = ConfigCameras.atual()
        ativo_antes = config.ativo
        r = cc.get(f'{M}/configuracao/')
        js = r.json()
        t('GET configuração: 200 com lojas, avisos e acessos', r.status_code == 200 and any(x['id'] == g.pk for x in js['gravadores'])
          and 'avisos' in js and isinstance(js['acessos'], list), r.content[:300])
        t('…não devolve senha de gravador', b'zz-senha-gravador' not in r.content)
        r = cc.post(f'{M}/configuracao/', {'bloco': 'modulo', 'ativo': not ativo_antes}, content_type='application/json')
        t('ligar/desligar o módulo: 200 com a mensagem da web', r.status_code == 200 and 'Módulo' in r.json().get('mensagem', ''),
          r.content[:300])
        t('…gravado e registrado pelo app', ConfigCameras.atual().ativo is (not ativo_antes) and AcessoCamera.objects.filter(
            user=chefe, acao='ligar' if not ativo_antes else 'desligar', detalhe__endswith='pelo app').exists())
        r = cc.post(f'{M}/configuracao/', {'bloco': 'atualizacao', 'atualizar_agentes': True}, content_type='application/json')
        t('atualização automática: 200 e ligada', r.status_code == 200 and ConfigCameras.atual().atualizar_agentes is True, r.content[:300])
        r = cc.post(f'{M}/configuracao/', {'bloco': 'avisos', 'aviso_whatsapp': True, 'aviso_destino': '',
                                           'aviso_prioridade': 70, 'aviso_offline': False, 'aviso_offline_minutos': 45},
                    content_type='application/json')
        js = r.json()
        cfg = ConfigCameras.atual()
        t('avisos: 200 com o aviso da web (sem destino)', r.status_code == 200 and js['avisos']
          and 'WhatsApp de destino' in js['avisos'][0], r.content[:300])
        t('…gravados', cfg.aviso_whatsapp and cfg.aviso_prioridade == 70 and cfg.aviso_offline_minutos == 45)
        r = cc.post(f'{M}/configuracao/', {'bloco': 'avisos', 'aviso_prioridade': 'abc'}, content_type='application/json')
        t('avisos com número inválido: 400 com o texto da web', r.status_code == 400 and 'números' in r.json().get('erro', ''))
        t('bloco desconhecido: 400', cc.post(f'{M}/configuracao/', {'bloco': 'x'}, content_type='application/json').status_code == 400)
        t('nenhum envio externo nos avisos', not zapi.called and not evolution.called and not email.called)

        print('\n== IMPORTAR PLANILHA (cameras/views.py:522) ==')
        livro = openpyxl.Workbook()
        folha = livro.active
        folha.append(['Loja', 'Coordenados', 'app', 'Login', 'Serial', 'Senha'])
        folha.append(['ZZ Loja Importada App', 'ZZ Coord', 'ISIC', 'admin', 'ZZSER2', 'zz-senha-2'])
        folha.append(['ZZ Loja Sem Gravador App', 'ZZ Coord', '', '', '0', ''])
        saida = io.BytesIO()
        livro.save(saida)
        planilha = SimpleUploadedFile('lojas.xlsx', saida.getvalue(),
                                      content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        r = cc.post(f'{M}/configuracao/importar/', {'planilha': planilha})
        t('importar: 200 com o resumo da web', r.status_code == 200 and '2 loja(s) nova(s)' in r.json().get('mensagem', ''), r.content[:300])
        nova = Gravador.objects.filter(loja='ZZ Loja Importada App').first()
        t('…loja criada com 4 câmeras e senha cifrada', nova and nova.canais.count() == 4 and nova.senha == 'zz-senha-2'
          and 'zz-senha-2' not in nova.senha_cifrada)
        r = cc.post(f'{M}/configuracao/importar/', {'planilha': SimpleUploadedFile('x.xlsx', b'nada')})
        t('arquivo que não é planilha: 400 com o texto da web', r.status_code == 400 and 'Não consegui ler' in r.json().get('erro', ''))
        t('sem arquivo: 400', cc.post(f'{M}/configuracao/importar/', {}).status_code == 400)

        print('\n== AJUSTES DA LOJA (cameras/views.py:543) ==')
        r = cc.get(f'{M}/gravadores/{g.pk}/')
        js = r.json()
        t('GET gravador: 200, sem senha (só tem_senha)', r.status_code == 200 and js['tem_senha'] is True
          and b'zz-senha-gravador' not in r.content and js['serial'] == 'ZZSERIAL', r.content[:300])
        r = cc.post(f'{M}/gravadores/{g.pk}/', {'abre_as': '09:00', 'canais': 3, 'alerta_permanencia': True,
                                                'tolerancia_horario': 30}, content_type='application/json')
        g.refresh_from_db()
        t('POST parcial: 200 com "salva"', r.status_code == 200 and 'salva' in r.json().get('mensagem', ''), r.content[:300])
        t('…o que não veio ficou como estava (serial, usuário, IP, senha)', g.serial == 'ZZSERIAL' and g.usuario == 'admin'
          and g.ip_local == '192.0.2.10' and g.senha == 'zz-senha-gravador' and g.coordenador == 'ZZ Coord')
        t('…o que veio foi gravado', g.abre_as.strftime('%H:%M') == '09:00' and g.alerta_permanencia and g.tolerancia_horario == 30
          and g.alerta_fora_horario)
        t('…3 câmeras ativas (a 3ª criada)', g.canais.filter(ativo=True).count() == 3)
        t('…registro editar_gravador pelo app', AcessoCamera.objects.filter(user=chefe, acao='editar_gravador', gravador=g,
                                                                            detalhe__endswith='pelo app').exists())
        r = cc.post(f'{M}/gravadores/{g.pk}/', {'senha': 'zz-nova', 'canais': 2}, content_type='application/json')
        g.refresh_from_db()
        t('senha nova troca; canais 2 desativa a 3ª', r.status_code == 200 and g.senha == 'zz-nova'
          and g.canais.filter(ativo=True).count() == 2)
        r = cc.post(f'{M}/gravadores/{g.pk}/', {'porta_rtsp': 'abc'}, content_type='application/json')
        t('porta inválida: 400 com o texto da web', r.status_code == 400 and 'números' in r.json().get('erro', ''), r.content[:300])
        t('gravador inexistente: 404', cc.get(f'{M}/gravadores/999999999/').status_code == 404)

        print('\n== TOKEN E INSTALADOR (cameras/views.py:592 e :603) ==')
        hash_antes = Gravador.objects.get(pk=g.pk).token_hash
        r = cc.post(f'{M}/gravadores/{g.pk}/token/', {}, content_type='application/json')
        js = r.json()
        t('token novo: 200 e volta uma vez', r.status_code == 200 and len(js.get('token', '')) > 20, r.content[:200])
        t('…no banco só o resumo, e mudou', Gravador.objects.get(pk=g.pk).token_hash == Gravador.resumo(js['token']) != hash_antes)
        t('…registro gerar_token pelo app', AcessoCamera.objects.filter(user=chefe, acao='gerar_token', detalhe__endswith='pelo app').exists())
        ConfigCameras.objects.filter(pk=ConfigCameras.atual().pk).update(instalador_arquivo='')
        r = cc.post(f'{M}/gravadores/{g.pk}/instalador/', {}, content_type='application/json')
        t('instalador não publicado: 400 com o texto da web', r.status_code == 400 and 'ainda não foi publicado' in r.json().get('erro', ''),
          r.content[:300])
        ConfigCameras.objects.filter(pk=ConfigCameras.atual().pk).update(instalador_arquivo='cameras/zz-instalador.exe')
        storages = {**settings.STORAGES, 'default': {**settings.STORAGES['default'], 'BACKEND': 'storages.backends.s3.S3Storage'}}
        with mock.patch.object(settings, 'STORAGES', storages), \
                mock.patch('cameras.servicos.link_do_instalador', return_value='https://minio.exemplo-teste.local/zz.exe?assinado') as gerar:
            r = cc.post(f'{M}/gravadores/{g.pk}/instalador/', {}, content_type='application/json')
        js = r.json()
        t('instalador: 200 com o link temporário', r.status_code == 200 and js['link'].startswith('https://minio.exemplo-teste.local/'),
          r.content[:300])
        t('…nome do arquivo com o código da loja', gerar.called and gerar.call_args[0][1].startswith('Instalar-Cameras-ZZ-LOJA-ACOES-APP-'))
        t('…código da loja renovado (vale 7 dias)', Gravador.objects.get(pk=g.pk).codigo_validade is not None)
        t('…registro baixar_instalador pelo app', AcessoCamera.objects.filter(user=chefe, acao='baixar_instalador', detalhe__endswith='pelo app').exists())
        sem = Gravador.objects.create(loja='ZZ Sem Equip App', tem_equipamento=False)
        t('instalador de loja sem gravador: 404', cc.post(f'{M}/gravadores/{sem.pk}/instalador/', {}, content_type='application/json').status_code == 404)

        print('\n== CONEXÃO DIRETA INTELBRAS (cameras/views.py gravador_conexao_direta) ==')
        cd = f'{M}/gravadores/{g.pk}/conexao-direta/'
        j = cc.get(f'{M}/gravadores/{g.pk}/').json()['conexao_direta']
        t('desligada no começo', j['ligada'] is False and j['chave'] is None and j['envios'] == 0, j)
        t('ação inválida: 400', cc.post(cd, {'acao': 'x'}, content_type='application/json').status_code == 400)
        r = cc.post(cd, {'acao': 'ligar'}, content_type='application/json')
        j = r.json()
        gd = Gravador.objects.get(pk=g.pk)
        t('ligar: 200, chave nova e caminho/link da web', r.status_code == 200 and j['gravador']['conexao_direta']['ligada']
          and gd.conexao_direta and j['gravador']['conexao_direta']['caminho'] == f'/cameras/intelbras/{gd.chave_upload}/'
          and 'configManager.cgi' in (j['gravador']['conexao_direta']['link_configuracao'] or ''), r.content[:300])
        chave1 = gd.chave_upload
        r = cc.post(cd, {'acao': 'trocar'}, content_type='application/json')
        t('trocar: chave diferente', r.status_code == 200 and Gravador.objects.get(pk=g.pk).chave_upload not in ('', chave1))
        r = cc.post(cd, {'acao': 'desligar'}, content_type='application/json')
        t('desligar: sem chave', r.status_code == 200 and not Gravador.objects.get(pk=g.pk).conexao_direta)
        t('…registros conexao_direta_* pelo app', AcessoCamera.objects.filter(
            user=chefe, acao__startswith='conexao_direta_', detalhe__endswith='pelo app').count() == 3)

        print('\n== CONEXÃO AUTOMÁTICA PELA API INTELBRAS (cameras/views.py gravador_conectar_api) ==')
        from cameras.intelbras import registrar_resultado_da_api
        j = cc.get(f'{M}/gravadores/{g.pk}/').json()['conexao_api']
        t('antes do pedido: nada lido, agente 3.1 sem a conexão automática', j['esperando'] is False and j['lido_em'] is None
          and j['resultado'] is None and j['versao_ok'] is False and j['versao_minima'] == '3.2' and j['pode_pedir'], j)
        r = cc.post(f'{M}/gravadores/{g.pk}/conectar-api/', {}, content_type='application/json')
        j = r.json()
        t('pedido feito com o aviso do agente antigo (o da web)', r.status_code == 200 and j['gravador']['conexao_api']['esperando']
          and any('3.2' in a for a in j.get('avisos', [])) and Gravador.objects.get(pk=g.pk).api_pedido_em is not None, r.content[:300])
        t('…registro conectar_api pelo app', AcessoCamera.objects.filter(user=chefe, acao='conectar_api', detalhe__endswith='pelo app').exists())
        Gravador.objects.filter(pk=g.pk).update(versao_agente='3.2.0')
        r = cc.post(f'{M}/gravadores/{g.pk}/conectar-api/', {}, content_type='application/json')
        t('agente 3.2: mensagem de sucesso, sem aviso', r.status_code == 200 and 'Pedido enviado' in r.json()['mensagem']
          and not r.json()['avisos'], r.content[:300])
        gp = Gravador.objects.get(pk=g.pk)
        registrar_resultado_da_api(gp, {'pedido': gp.api_pedido_em.isoformat(),
                                        'dispositivo': {'modelo': 'ZZ MHDX', 'firmware': '4.0', 'serial': 'ZZS1'},
                                        'canais': [{'numero': 1, 'nome': 'CAM 1'}, {'numero': 2, 'nome': 'CAM 2'}],
                                        'upload': {'estado': 'SEM_SUPORTE', 'mensagem': 'ZZ sem Upload HTTP'}})
        j = cc.get(f'{M}/gravadores/{g.pk}/').json()['conexao_api']
        t('resultado do agente: modelo, câmeras e envio', j['esperando'] is False and j['lido_em'] and j['resultado']['modelo'] == 'ZZ MHDX'
          and len(j['resultado']['canais']) == 2 and j['resultado']['upload_estado'] == 'SEM_SUPORTE' and j['versao_ok'], j)
        Gravador.objects.filter(pk=g.pk).update(ip_local='')
        t('sem IP do gravador: não dá para pedir', cc.get(f'{M}/gravadores/{g.pk}/').json()['conexao_api']['pode_pedir'] is False)
        Gravador.objects.filter(pk=g.pk).update(ip_local='192.0.2.10')
        t('loja sem gravador: 404', cc.post(f'{M}/gravadores/{sem.pk}/conectar-api/', {}, content_type='application/json').status_code == 404)

        print('\n== CSV DOS INDICADORES (cameras/views.py:203) ==')
        hoje = timezone.localdate().isoformat()
        r = cc.get(f'{M}/indicadores/csv/', {'de': hoje, 'ate': hoje, 'loja': g.pk})
        js = r.json()
        t('csv: 200 com link assinado e nome', r.status_code == 200 and '/api/mobile/v1/arquivo/' in js['link']
          and js['nome'].endswith('.csv'), r.content[:300])
        caminho = js['link'].split('testserver', 1)[-1] if 'testserver' in js['link'] else js['link']
        r = Client().get(caminho)
        t('…link baixa o CSV da web', r.status_code == 200 and 'text/csv' in r['Content-Type'] and len(corpo(r)) > 10,
          (r.status_code, r.get('Content-Type')))
        t('…registro exportar_indicadores', AcessoCamera.objects.filter(user=chefe, acao='exportar_indicadores').exists())
        chefe.hierarchy = 'PADRAO'
        chefe.save(update_fields=['hierarchy'])
        r = Client().get(caminho)
        t('…link de quem perdeu o SUPERADMIN: 404', r.status_code == 404, r.status_code)
        chefe.hierarchy = 'SUPERADMIN'
        chefe.save(update_fields=['hierarchy'])

        print('\n== BLOQUEIO ==')
        with mock.patch('api_mobile.permissoes.bloqueio_atual',
                        return_value={'tipo': 'ferias', 'titulo': 'x', 'mensagem': 'x', 'caminho_web': '/'}):
            t('bloqueado no portal: 423 nas ações', cc.post(f'{M}/alertas/lote/', {'acao': 'apagar', 'ids': [alertas[3].pk]},
                                                            content_type='application/json').status_code == 423)
        t('nenhum envio externo no teste inteiro', not zapi.called and not evolution.called and not email.called)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco (imagens só em memória, cache local).')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
