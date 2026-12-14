"""API do app — Advertências (/api/mobile/v1/m/advertencias/), 10/12/2026.

O /advertencias/ da web no app, com o mesmo acesso (SUPERADMIN e os gestores que ele escolher; o resto 403):
lista (filtros, resumo, Excel), detalhe (reincidência, histórico do colaborador e da advertência), nova (com ou sem
chamado para o DP, com anexos), editar (o formulário não cancela), anexar, cancelar (motivo obrigatório) e
reativar, gestores (só o SUPERADMIN) e importar a planilha modelo (prévia → só o marcado).

Enquanto a chave não está em api_mobile/urls.py, o teste monta a rota sozinho (só na memória).
Cache LocMem, arquivos em memória, push/avisos do chamado por mock; tudo numa transação desfeita.
"""
import io
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-adv-app-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import clear_url_caches, include, path, resolve  # noqa: E402
from django.urls.exceptions import Resolver404  # noqa: E402
from django.utils import timezone  # noqa: E402

import api_mobile.urls as rotas_app  # noqa: E402
from advertencias.models import Advertencia, EventoAdvertencia, GestorAdvertencias  # noqa: E402
from api_mobile.modulos import advertencias as mod  # noqa: E402
from tickets.models import Ticket, TicketAttachment  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
A = Advertencia
BASE = '/api/mobile/v1'
M = f'{BASE}/m/advertencias'
try:
    resolve(f'{M}/')
except Resolver404:
    rotas_app.urlpatterns.append(path('m/advertencias/', include('api_mobile.modulos.advertencias')))
    clear_url_caches()

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def pdf(nome='documento.pdf'):
    return SimpleUploadedFile(nome, b'%PDF-1.4 zz teste', content_type='application/pdf')


def planilha(linhas):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Advertências'
    ws.append(['GESTOR QUE APLICOU', 'EM QUEM', 'LOJA / FILIAL', 'QUANDO', 'MOTIVO', 'TIPO', 'SITUAÇÃO',
               'REINCIDENTE?', 'OBSERVAÇÕES'])
    for l in linhas:
        ws.append(l)
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile('modelo.xlsx', buf.getvalue(),
                              content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(A._meta.get_field('documento_arquivo'), 'storage', memoria), \
            mock.patch.object(A._meta.get_field('assinado_arquivo'), 'storage', memoria), \
            mock.patch.object(TicketAttachment._meta.get_field('file'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('notifications.push_utils.send_push_notification_to_user'), \
            mock.patch('core.utils.em_segundo_plano'):
        loja = Sector.objects.create(name='ZZ Loja Adv App')

        def novo(apelido, hierarquia='PADRAO', **kw):
            return User.objects.create_user(
                username=f'zzadv.{apelido}', email=f'zzadv.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZAdv{apelido.title()}', last_name='Teste', sector=loja, hierarchy=hierarquia, **kw)

        sa, gestor, comum, colab = novo('sa', 'SUPERADMIN'), novo('gestor'), novo('comum'), novo('colab')
        GestorAdvertencias.objects.create(user=gestor, liberado_por=sa)

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        c_sa, c_ge, c_co = (entrar(u) for u in (sa, gestor, comum))

        def post(c, url, corpo=None):
            return c.post(url, corpo or {}, content_type='application/json')

        print('== ENTRADA (a mesma regra da web) ==')
        t('pode_entrar = advertencias.permissoes.pode_ver', mod.pode_entrar(sa) and mod.pode_entrar(gestor)
          and not mod.pode_entrar(comum))
        t('quem não é gestor: 403 na lista e no detalhe', c_co.get(f'{M}/').status_code == 403)
        r = c_ge.get(f'{M}/')
        j = r.json()
        t('gestor abre a lista com resumo, opções e Excel', r.status_code == 200 and 'resumo' in j
          and len(j['motivos']) == 6 and j['excel'].startswith('http') and j['pode_gestores'] is False, r.content[:300])

        print('\n== NOVA (views.nova) ==')
        base = {'adv_colaborador': colab.pk, 'adv_motivo': 'ATRASO', 'adv_data_ocorrencia': '2026-12-03',
                'adv_data_prevista': '2026-12-05', 'adv_verbal_anterior': True, 'adv_verbal_data': '2026-11-02',
                'adv_relato': 'ZZ chegou 40 min atrasado', 'status': 'CANCELADA'}
        r = post(c_ge, f'{M}/nova/', {**base, 'adv_motivo': ''})
        t('sem motivo: 400 com a mensagem do serviço', r.status_code == 400 and 'motivo' in r.json()['erro'])
        r = post(c_ge, f'{M}/nova/', {**base, 'adv_motivo': 'OUTRO'})
        t('"Outro" sem descrição: 400', r.status_code == 400 and 'Outro' in r.json()['erro'])
        r = post(c_ge, f'{M}/nova/', base)
        j = r.json()
        a1 = A.objects.filter(colaborador=colab).order_by('id').last()
        t('registra pelo módulo (201), sem chamado e nunca nasce cancelada', r.status_code == 201 and a1
          and a1.origem == 'MODULO' and a1.status == A.SOLICITADA and a1.ticket_id is None
          and a1.solicitante == gestor and a1.verbal_anterior, r.content[:300])
        t('nome e loja vêm do cadastro', j['advertencia']['nome'] == colab.get_full_name()
          and j['advertencia']['loja'] == loja.name)
        t('histórico: "Registrou"', a1.eventos.filter(acao=EventoAdvertencia.CRIADA).exists())

        r = c_ge.post(f'{M}/nova/', {**{k: ('1' if v is True else v) for k, v in base.items()}, 'adv_motivo': 'ATRASO',
                                    'abrir_chamado': '1', 'documento': pdf()})
        j = r.json()
        a2 = A.objects.get(pk=j['advertencia']['id']) if r.status_code == 201 else None
        t('com "abrir chamado para o DP": chamado ligado e o documento vira anexo dele',
          a2 and a2.ticket_id and Ticket.objects.filter(pk=a2.ticket_id).exists() and a2.documento_anexo_id
          and a2.status == A.DOCUMENTO_ENVIADO, r.content[:400])
        t('a 2ª do mesmo colaborador sai como reincidente (mesmo motivo)', j['advertencia']['reincidente']
          and j['advertencia']['numero'] == 2 and j['advertencia']['mesmo_motivo'])
        r = c_ge.post(f'{M}/nova/', {'adv_colaborador': colab.pk, 'adv_motivo': 'FALTA',
                                     'documento': SimpleUploadedFile('x.exe', b'MZ')})
        t('arquivo de tipo não aceito: 400 e nada fica', r.status_code == 400
          and 'PDF' in r.json()['erro'] and A.objects.filter(colaborador=colab).count() == 2, r.content[:200])

        print('\n== FORMULÁRIO, LISTA E FILTROS ==')
        j = c_ge.get(f'{M}/formulario/').json()
        t('formulário: colaboradores ativos e opções', any(p['id'] == colab.pk for p in j['colaboradores'])
          and len(j['status']) == 4)
        j = c_ge.get(f'{M}/', {'q': 'zzadvcolab', 'reincidente': '1'}).json()
        t('busca + só reincidentes', [x['id'] for x in j['resultados']] == [a2.pk], j['resultados'])
        j = c_ge.get(f'{M}/', {'status': 'DOCUMENTO_ENVIADO', 'loja': loja.name}).json()
        t('filtro de status e loja', [x['id'] for x in j['resultados']] == [a2.pk])
        r = c_ge.get(j['excel'].split('testserver')[-1])
        t('Excel pelo link assinado (mesma planilha da web)', r.status_code == 200
          and 'spreadsheetml' in r['Content-Type'], (r.status_code, r.get('Content-Type')))

        print('\n== DETALHE ==')
        j = c_ge.get(f'{M}/{a2.pk}/').json()
        t('detalhe: chamado, documento com link, histórico do colaborador e eventos', j['chamado'] == a2.ticket_id
          and j['documento'] and j['documento']['url'].startswith('http') and j['assinado'] is None
          and len(j['historico_colaborador']) == 2 and j['eventos'], j.get('documento'))
        r = c_ge.get(j['documento']['url'].split('testserver')[-1])
        t('documento abre pelo link (anexo do chamado)', r.status_code == 200 and b''.join(r.streaming_content).startswith(b'%PDF'))
        t('ações: anexar e cancelar liberados, reativar não', j['pode_anexar'] and j['pode_cancelar'] and not j['pode_reativar'])
        t('detalhe de quem não é gestor: 403', c_co.get(f'{M}/{a2.pk}/').status_code == 403)

        print('\n== EDITAR (views.editar) ==')
        r = post(c_ge, f'{M}/{a1.pk}/editar/', {'adv_colaborador': colab.pk, 'adv_motivo': 'FALTA',
                                                'status': 'CANCELADA', 'observacao': 'ZZ conferido'})
        a1.refresh_from_db()
        ev = a1.eventos.filter(acao=EventoAdvertencia.EDITADA).first()
        t('edita, mas o formulário não cancela', r.status_code == 200 and a1.motivo == 'FALTA'
          and a1.status == A.SOLICITADA and a1.observacao == 'ZZ conferido', r.content[:300])
        t('histórico campo a campo (antes e depois)', ev and any(x['campo'] == 'Motivo' and x['antes'] == 'Atraso'
                                                               and x['depois'] == 'Falta injustificada'
                                                               for x in ev.alteracoes), ev and ev.alteracoes)

        print('\n== ANEXAR ==')
        r = c_ge.post(f'{M}/{a1.pk}/anexar/', {'tipo': 'assinado', 'arquivo': pdf('assinado.pdf')})
        a1.refresh_from_db()
        t('assinado sem chamado fica na advertência e o status anda', r.status_code == 200 and a1.assinado_arquivo
          and a1.status == A.ASSINADA, r.content[:300])
        r = c_ge.post(f'{M}/{a1.pk}/anexar/', {'tipo': 'xxx', 'arquivo': pdf()})
        t('tipo inválido: 400', r.status_code == 400)

        print('\n== CANCELAR E REATIVAR ==')
        r = post(c_ge, f'{M}/{a1.pk}/cancelar/', {'motivo': 'x'})
        t('sem motivo: 400', r.status_code == 400 and 'motivo' in r.json()['erro'])
        r = post(c_ge, f'{M}/{a1.pk}/cancelar/', {'motivo': 'ZZ lançada por engano'})
        a1.refresh_from_db()
        j = r.json()
        t('cancela: continua no módulo, com quem e por quê', r.status_code == 200 and a1.status == A.CANCELADA
          and a1.cancelada_por == gestor and j['advertencia']['motivo_cancelamento'] == 'ZZ lançada por engano'
          and j['advertencia']['pode_reativar'] and not j['advertencia']['pode_anexar'])
        j2 = c_ge.get(f'{M}/{a2.pk}/').json()
        t('cancelada sai da reincidência', j2['numero'] == 1 and not j2['reincidente'], (j2['numero'], j2['reincidente']))
        r = c_ge.post(f'{M}/{a1.pk}/anexar/', {'tipo': 'documento', 'arquivo': pdf()})
        t('cancelada não recebe anexo', r.status_code == 400 and 'cancelada' in r.json()['erro'])
        r = post(c_ge, f'{M}/{a1.pk}/reativar/', {'motivo': 'ZZ era válida'})
        a1.refresh_from_db()
        t('reativa: o status volta pelo que ela tem (assinada)', r.status_code == 200 and a1.status == A.ASSINADA
          and a1.eventos.filter(acao=EventoAdvertencia.REATIVADA).exists())

        print('\n== EXCLUIR DE VEZ (só o SUPERADMIN) ==')
        from advertencias.models import AdvertenciaExcluida
        exc = A.objects.create(colaborador=colab, motivo='ATRASO', origem='MODULO', criado_por=gestor)
        t('o detalhe só oferece a quem pode', c_sa.get(f'{M}/{exc.pk}/').json()['pode_excluir']
          and not c_ge.get(f'{M}/{exc.pk}/').json()['pode_excluir'])
        r = post(c_ge, f'{M}/{exc.pk}/excluir/', {'motivo': 'ZZ teste de exclusão'})
        t('gestor não exclui: 404', r.status_code == 404 and A.objects.filter(pk=exc.pk).exists(), r.status_code)
        r = post(c_sa, f'{M}/{exc.pk}/excluir/', {'motivo': 'x'})
        t('sem motivo: 400', r.status_code == 400 and A.objects.filter(pk=exc.pk).exists())
        r = post(c_sa, f'{M}/{exc.pk}/excluir/', {'motivo': 'ZZ lançada em duplicidade'})
        t('exclui e guarda o registro', r.status_code == 200 and not A.objects.filter(pk=exc.pk).exists()
          and AdvertenciaExcluida.objects.filter(advertencia_id=exc.pk, excluida_por=sa).exists(), r.content[:200])

        print('\n== GESTORES (só o SUPERADMIN) ==')
        t('gestor não mexe na lista: 403', c_ge.get(f'{M}/gestores/').status_code == 403)
        j = c_sa.get(f'{M}/gestores/').json()
        t('SUPERADMIN vê os gestores e os candidatos', any(g['pessoa']['id'] == gestor.pk for g in j['gestores'])
          and any(p['id'] == comum.pk for p in j['candidatos']))
        r = post(c_sa, f'{M}/gestores/', {'user': comum.pk, 'observacao': 'ZZ DP'})
        t('libera um gestor novo', r.status_code == 200 and GestorAdvertencias.objects.filter(user=comum).exists())
        c_co2 = entrar(comum)
        t('o liberado já entra no módulo', c_co2.get(f'{M}/').status_code == 200)
        r = post(c_sa, f'{M}/gestores/', {'user': sa.pk})
        t('SUPERADMIN já vê (não entra na lista)', 'SUPERADMIN' in r.json()['mensagem']
          and not GestorAdvertencias.objects.filter(user=sa).exists())
        g = GestorAdvertencias.objects.get(user=comum)
        r = post(c_sa, f'{M}/gestores/{g.pk}/remover/')
        t('remove o gestor', r.status_code == 200 and not GestorAdvertencias.objects.filter(user=comum).exists())
        t('gestor não remove: 403', post(c_ge, f'{M}/gestores/{gestor.gestor_advertencias.pk}/remover/').status_code == 403)

        print('\n== IMPORTAR A PLANILHA MODELO ==')
        quando = (timezone.localdate() - timedelta(days=20))
        arq = planilha([
            ['ZZAdvSa Teste', 'ZZAdvColab Teste', loja.name, quando, 'Atraso', 'Escrita', 'Assinada', 'Não', ''],
            ['', 'Fulano ZZ Sem Cadastro', 'Loja X', quando, 'Uso de celular', 'Verbal', 'Solicitada', '', 'ZZ celular'],
            ['', 'ZZ Sem Data', 'Loja X', 'ontem?', 'Falta', '', '', '', ''],
        ])
        r = c_ge.post(f'{M}/importar/', {'arquivo': arq})
        j = r.json()
        t('prévia: 3 linhas, 2 marcadas, 1 com erro', r.status_code == 200 and j['resumo']['total'] == 3
          and j['resumo']['novas'] == 2 and j['resumo']['erros'] == 1 and j['token'], r.content[:400])
        t('nada gravado na prévia', not A.objects.filter(origem='PLANILHA', colaborador_nome__icontains='zz').exists())
        primeira = j['linhas'][0]
        t('colaborador achado no cadastro e o status lido', primeira['colaborador_id'] == colab.pk
          and primeira['status'] == A.ASSINADA and primeira['status_nome'] == 'Assinada')
        r = c_ge.post(f'{M}/importar/', {'arquivo': SimpleUploadedFile('x.csv', b'a,b')})
        t('arquivo que não é .xlsx: 400', r.status_code == 400)
        r = post(c_ge, f'{M}/importar/aplicar/', {'token': j['token'], 'linhas': [primeira['linha']]})
        t('aplica só a linha marcada', r.status_code == 200 and r.json()['criadas'] == 1
          and A.objects.filter(origem='PLANILHA', colaborador=colab).count() == 1, r.content[:300])
        r = post(c_ge, f'{M}/importar/aplicar/', {'token': j['token'], 'linhas': [primeira['linha']]})
        t('a prévia vale uma vez só', r.status_code == 400 and 'expirou' in r.json()['erro'])
        r = post(c_sa, f'{M}/importar/aplicar/', {'token': 'outro', 'linhas': [2]})
        t('token de outra pessoa/inexistente não aplica', r.status_code == 400)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
