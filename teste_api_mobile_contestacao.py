"""API do app — módulo Contestação (/api/mobile/v1/m/contestacao/), 01/12/2026.

Cobre, sempre pelas próprias views do /contestacao/:
- o gate (o mesmo do menu/exclusion_list) e o recorte da base: o gerente vê a loja, o CN só as dele;
- Sim com motivo e evidência (sobe na hora), Não com justificativa, desfazer, de acordo/discordância do
  CN e o gerente mantendo o Não;
- carrinho: lista com a situação, conferência no servidor (trava da loja), envio em pedaços de até 5,
  só sai do carrinho o que virou contestação, reenvio não duplica; balanço do ciclo;
- minhas, detalhe, anexo por link assinado, de acordo/negar do gerente no parecer;
- gestão: lista com cartões por loja, carrinho do gestor (aplicar em lote), aprovar com anexo,
  passar negada para pagamento, pagar e pagar em lote, editar valor, reiniciar loja;
- dashboard igual ao da web (mesmo mês), exportações em CSV com ?month, histórico, sincronizar.

Caches em LocMem antes do setup, storage em memória, push/WhatsApp mockados, planilha do OneDrive
mockada (nada sai para a rede) e tudo numa transação desfeita. As rotas do módulo entram por um
urlconf de teste (ainda não estão no api_mobile/urls.py).
"""
import os
import sys
import types
from importlib import import_module
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-contest-app-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()          # response.context nas views da web (para comparar o dashboard)
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import include, path  # noqa: E402
from django.utils import timezone  # noqa: E402

from contestacao.models import (Contestation, ContestationCartDraft, ContestationHistory,  # noqa: E402
                                DecisaoNoCarrinho, ExclusionRecord, ExclusionSyncBatch,
                                RespostaNaoContesta, TipoBase)
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/contestacao'

urls_teste = types.ModuleType('zz_urls_api_contestacao')
urls_teste.urlpatterns = [path('api/mobile/v1/m/contestacao/', include('api_mobile.modulos.contestacao'))] + list(
    import_module(settings.ROOT_URLCONF).urlpatterns)
sys.modules['zz_urls_api_contestacao'] = urls_teste


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def foto(nome='prova.png'):
    return SimpleUploadedFile(nome, b'\x89PNG\r\n\x1a\n' + b'\x00' * 300, content_type='image/png')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
campos = [ContestationCartDraft._meta.get_field('attachment'), Contestation._meta.get_field('attachment'),
          Contestation._meta.get_field('review_attachment')]
marcador = transaction.atomic()
marcador.__enter__()
try:
    with override_settings(ROOT_URLCONF='zz_urls_api_contestacao'), \
            mock.patch.object(campos[0], 'storage', memoria), mock.patch.object(campos[1], 'storage', memoria), \
            mock.patch.object(campos[2], 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('contestacao.resumo_whatsapp.ao_salvar_contestacao') as resumo_mock, \
            mock.patch('core.evolution.enviar_texto', side_effect=AssertionError('WhatsApp não pode sair no teste')), \
            mock.patch('contestacao.views._download_exclusion_spreadsheet',
                       return_value=(None, 'ZZ planilha simulada indisponível')) as planilha_mock:
        LOJA = 'ZZ LOJA CONTESTA APP'
        setor = Sector.objects.create(name=LOJA)
        outro_setor = Sector.objects.create(name='ZZ OUTRO SETOR CONTESTA')

        def novo(apelido, hierarquia, primeiro, ultimo, s=setor):
            return User.objects.create_user(
                username=f'zzctapp.{apelido}', email=f'zzctapp.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=primeiro, last_name=ultimo, sector=s, hierarchy=hierarquia)

        gerente = novo('gerente', 'SUPERVISOR', 'ZZGER', 'CONTESTA APP')
        cn = novo('cn', 'PADRAO', 'ZZCN', 'CONTESTA APP')
        gestor = novo('gestor', 'ADMIN', 'ZZGESTOR', 'CONTESTA APP')
        estranho = novo('estranho', 'PADRAO', 'ZZFORA', 'CONTESTA APP', s=outro_setor)

        lote = ExclusionSyncBatch.objects.create(created_by=gestor, record_type=TipoBase.EXCLUSAO, record_count=5)
        ContestationHistory.objects.create(action='synced', user=gestor, notes='ZZ teste', extra_data={'sync_batch_id': lote.pk})

        def venda(n, vendedor, receita='100.00'):
            return ExclusionRecord.objects.create(
                sync_batch=lote, record_type=TipoBase.EXCLUSAO, filial=LOJA, vendedor=vendedor, receita=receita,
                pilar='ZZPILAR', numero_venda=f'ZZX{n}', nome_cliente=f'ZZ Cliente {n}', plano_produto='ZZ Plano')

        v1, v2 = venda(1, 'ZZCN Contesta App'), venda(2, 'ZZCN Contesta App', '50.50')
        v3, v4 = venda(3, 'ZZ Vendedor Sem Cadastro'), venda(4, 'ZZCN Contesta App')
        v5 = venda(5, 'ZZ Vendedor Sem Cadastro')

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cg, ccn, cgs, cfora = (entrar(u) for u in (gerente, cn, gestor, estranho))

        print('== ENTRADA ==')
        from api_mobile.modulos import contestacao as mod
        t('gate = _can_access_contestation_module (gerente, CN, gestor sim; outro não)',
          mod.pode_entrar(gerente) and mod.pode_entrar(cn) and mod.pode_entrar(gestor) and not mod.pode_entrar(estranho))
        t('quem não entra: 403', cfora.get(f'{M}/').status_code == 403)
        t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))

        r = cg.get(f'{M}/')
        j = r.json()
        t('resumo do gerente: papel, janela aberta, lote atual', r.status_code == 200 and j['papel'] == 'gerente'
          and j['janela']['bloqueada'] is False and j['lote']['id'] == lote.pk and j['permissoes']['contestar']
          and not j['permissoes']['gerenciar'], (r.status_code, j.get('papel'), j.get('janela')))
        loja = next((x for x in j['equipe']['lojas'] if x['filial'] == LOJA), None)
        t('painel da equipe: a loja com 5 faltando e a trava ligada', loja and loja['faltam'] == 5
          and j['equipe']['trava'] and j['equipe']['trava']['travado'], (loja, j['equipe'].get('trava')))
        r = ccn.get(f'{M}/')
        t('resumo do CN: papel cn', r.status_code == 200 and r.json()['papel'] == 'cn', r.content[:200])

        print('\n== BASE DA LOJA ==')
        j = cg.get(f'{M}/vendas/').json()
        ids = {x['id'] for x in j['resultados']}
        t('gerente vê as 5 vendas do lote, todas "Sem resposta" e respondíveis', ids == {v1.pk, v2.pk, v3.pk, v4.pk, v5.pk}
          and all(x['situacao'] == 'pendente' and x['pode_responder'] for x in j['resultados'])
          and j['filiais'] == [LOJA] and abs(j['receita_total'] - 450.5) < 0.01, (ids, j.get('receita_total')))
        j = ccn.get(f'{M}/vendas/').json()
        t('CN vê só as dele (3) e não responde', {x['id'] for x in j['resultados']} == {v1.pk, v2.pk, v4.pk}
          and not any(x['pode_responder'] for x in j['resultados']), [x['id'] for x in j['resultados']])
        t('filtro de busca (cliente)', [x['id'] for x in cg.get(f'{M}/vendas/', {'q': 'ZZ Cliente 3'}).json()['resultados']] == [v3.pk])
        t('venda de fora do escopo: 404', cfora.get(f'{M}/vendas/{v1.pk}/').status_code == 403
          and ccn.get(f'{M}/vendas/{v3.pk}/').status_code == 404)
        r = ccn.post(f'{M}/vendas/{v1.pk}/sim/', {'motivo': 'quero contestar'})
        t('CN não responde Sim: 403 do portal', r.status_code == 403 and 'gerente' in r.json()['erro'], r.content[:200])

        print('\n== SIM / NÃO ==')
        r = cg.post(f'{M}/vendas/{v1.pk}/sim/', {'motivo': 'ZZ cliente ativo na base', 'evidencia': foto()})
        j = r.json()
        t('Sim com motivo e evidência: pronta', r.status_code == 200 and j['situacao'] == 'pronta'
          and j['item']['has_attachment'], (r.status_code, j))
        r = cg.post(f'{M}/vendas/{v2.pk}/sim/', {'motivo': 'ZZ falta a foto'})
        t('Sim sem evidência: fica "Falta anexar a evidência"', r.status_code == 200 and r.json()['situacao'] == 'sem_evidencia'
          and r.json()['situacao_rotulo'] == 'Falta anexar a evidência', r.content[:200])
        r = cg.post(f'{M}/vendas/{v3.pk}/nao/', {'justificativa': 'não'}, content_type='application/json')
        t('Não com justificativa curta: 400 do portal', r.status_code == 400 and 'justificativa' in r.json()['erro'].lower())
        r = cg.post(f'{M}/vendas/{v3.pk}/nao/', {'justificativa': 'ZZ venda correta, não contesta'}, content_type='application/json')
        t('Não de venda sem CN no portal: de acordo automático', r.status_code == 200
          and r.json()['situacao_cn'] == RespostaNaoContesta.AUTOMATICO, r.content[:300])
        r = cg.post(f'{M}/vendas/{v4.pk}/nao/', {'justificativa': 'ZZ cliente cancelou mesmo'}, content_type='application/json')
        t('Não na venda do CN: aguardando o de acordo (24 h)', r.status_code == 200
          and r.json()['situacao_cn'] == RespostaNaoContesta.AGUARDANDO, r.content[:300])
        j = cg.get(f'{M}/vendas/{v4.pk}/').json()
        t('detalhe da venda mostra o Não e quem respondeu', j['situacao'] == 'nao' and j['nao']['justificativa']
          == 'ZZ cliente cancelou mesmo' and j['nao']['respondido_por'], j.get('nao'))
        r = cg.post(f'{M}/vendas/{v4.pk}/sim/', {'motivo': 'ZZ mudei de ideia'})
        t('Sim em venda com Não sem substituir: 409', r.status_code == 409, r.status_code)

        print('\n== CARRINHO ==')
        j = cg.get(f'{M}/carrinho/').json()
        t('carrinho: 2 itens, 1 pronta, situação com rótulo e link da evidência',
          j['resumo']['total'] == 2 and j['resumo']['prontas'] == 1
          and any(i['evidencia'] for i in j['itens']) and all(i.get('situacao_rotulo') for i in j['itens']), j.get('resumo'))
        r = cg.post(f'{M}/carrinho/conferir/', {}, content_type='application/json')
        j = r.json()
        sit = {i['id']: i['situacao'] for i in j['itens']}
        t('conferência: a loja ainda tem venda sem resposta → a pronta fica travada',
          r.status_code == 200 and sit.get(v1.pk) == 'loja_com_pendencia' and sit.get(v2.pk) == 'sem_evidencia'
          and j['prontas'] == [] and j['trava']['travado'], (r.status_code, sit, j.get('trava')))
        r = cg.post(f'{M}/carrinho/enviar/', {'ids': [1, 2, 3, 4, 5, 6]}, content_type='application/json')
        t('pedaço maior que 5: 400', r.status_code == 400)
        r = cg.post(f'{M}/carrinho/enviar/', {'ids': [v1.pk]}, content_type='application/json')
        t('envio com a loja travada: nada criado, motivo loja_com_pendencia', r.status_code == 200 and r.json()['criadas'] == []
          and r.json()['ignoradas'][0]['motivo'] == 'loja_com_pendencia' and r.json()['ignoradas'][0]['motivo_rotulo'],
          r.content[:300])
        cg.post(f'{M}/vendas/{v2.pk}/sim/', {'evidencia': foto('b.png')})
        cg.post(f'{M}/vendas/{v5.pk}/nao/', {'justificativa': 'ZZ venda correta também'}, content_type='application/json')
        r = cg.post(f'{M}/carrinho/conferir/', {'loja': True}, content_type='application/json')
        j = r.json()
        t('conferência da loja (gerente): as 2 Sim prontas', r.status_code == 200
          and sorted(j['prontas']) == sorted([v1.pk, v2.pk]) and not j['trava']['travado'], (r.status_code, j))
        r = cg.post(f'{M}/carrinho/enviar/', {'ids': [v1.pk, v2.pk]}, content_type='application/json')
        j = r.json()
        t('envio: as 2 viram contestação no nome do CN', r.status_code == 200 and sorted(j['criadas']) == sorted([v1.pk, v2.pk])
          and Contestation.objects.filter(exclusion__in=[v1, v2], requester=cn, enviado_por=gerente).count() == 2, j)
        t('só sai do carrinho o que virou contestação', not ContestationCartDraft.objects.filter(exclusion__in=[v1, v2]).exists())
        r = cg.post(f'{M}/carrinho/enviar/', {'ids': [v1.pk]}, content_type='application/json')
        t('reenviar não duplica (já contestada)', r.json()['ignoradas'][0]['motivo'] == 'ja_contestada'
          and Contestation.objects.filter(exclusion=v1).count() == 1, r.content[:300])
        j = cg.get(f'{M}/').json()
        t('balanço do ciclo: 2 enviadas, R$ 150,50, carrinho vazio', j['balanco']['enviadas'] == 2
          and abs(j['balanco']['valor_enviado'] - 150.5) < 0.01 and j['balanco']['no_carrinho'] == 0, j['balanco'])
        j = cg.get(f'{M}/vendas/{v1.pk}/').json()
        t('venda enviada aparece contestada e sem responder', j['situacao'] == 'contestada' and j['contestacao']
          and not j['pode_responder'], j.get('situacao'))
        ContestationCartDraft.objects.create(user=gerente, exclusion=v1, reason='ZZ sobra')
        j = cg.get(f'{M}/carrinho/').json()
        t('carrinho solta o que já está contestado', j['removidos_por_ja_contestada'] == 1 and j['resumo']['total'] == 0, j)
        ContestationCartDraft.objects.create(user=gerente, exclusion=v3, reason='ZZ tirar')
        t('remover do carrinho', cg.post(f'{M}/carrinho/remover/', {'id': v3.pk}, content_type='application/json').json()['deleted'])
        t('limpar o carrinho', cg.post(f'{M}/carrinho/limpar/').status_code == 200)

        print('\n== DE ACORDO DO CN ==')
        j = ccn.get(f'{M}/').json()
        nao = next((n for n in j['equipe']['naos'] if n['venda']['id'] == v4.pk), None)
        t('o CN vê o Não do gerente para dar o de acordo', nao and nao['eu_dou_de_acordo'], j['equipe'].get('naos'))
        r = ccn.post(f'{M}/vendas/{v4.pk}/nao/de-acordo/', {'acao': 'discorda', 'motivo': 'x'}, content_type='application/json')
        t('discordar sem motivo: 400', r.status_code == 400, r.content[:200])
        r = cg.post(f'{M}/vendas/{v4.pk}/nao/de-acordo/', {'acao': 'de_acordo'}, content_type='application/json')
        t('o gerente não dá o de acordo do CN: 400', r.status_code == 400, r.content[:200])
        r = ccn.post(f'{M}/vendas/{v4.pk}/nao/de-acordo/', {'acao': 'discorda', 'motivo': 'ZZ o cliente pagou'},
                     content_type='application/json')
        t('CN discorda: volta para o gerente', r.status_code == 200
          and RespostaNaoContesta.objects.get(exclusion=v4).situacao_cn == RespostaNaoContesta.DISCORDA, r.content[:200])
        j = cg.get(f'{M}/').json()
        t('a discordância aparece para o gerente decidir', any(d['venda']['id'] == v4.pk and d['posso_manter']
                                                               for d in j['equipe']['discordancias']))
        r = cg.post(f'{M}/vendas/{v4.pk}/nao/manter/', {'resposta': 'ZZ o pagamento não caiu'}, content_type='application/json')
        t('gerente mantém o Não', r.status_code == 200
          and RespostaNaoContesta.objects.get(exclusion=v4).situacao_cn == RespostaNaoContesta.MANTIDO, r.content[:200])
        r = cg.post(f'{M}/vendas/{v3.pk}/nao/desfazer/')
        t('desfazer o Não', r.status_code == 200 and r.json()['desfeito']
          and not RespostaNaoContesta.objects.filter(exclusion=v3).exists(), r.content[:200])

        print('\n== DE ACORDO PELO CN (SUPERADMIN, 03/12/2026) ==')
        chefe = novo('chefe', 'SUPERADMIN', 'ZZCHEFE', 'CONTESTA APP')
        cchefe = entrar(chefe)
        v6 = venda(6, 'ZZCN Contesta App')
        r = cg.post(f'{M}/vendas/{v6.pk}/nao/', {'justificativa': 'ZZ venda correta, sem contestar'}, content_type='application/json')
        t('gerente responde Não na venda do CN', r.status_code == 200, r.content[:200])
        n6 = cchefe.get(f'{M}/vendas/{v6.pk}/').json()['nao']
        t('SUPERADMIN: dá o de acordo pelo CN, mas não discorda', n6 and n6['eu_dou_de_acordo'] and n6['pelo_cn']
          and not n6['eu_discordo'], n6)
        n6cn = ccn.get(f'{M}/vendas/{v6.pk}/').json()['nao']
        t('o CN: de acordo e discordar, sem "pelo CN"', n6cn['eu_dou_de_acordo'] and n6cn['eu_discordo'] and not n6cn['pelo_cn'], n6cn)
        r = cchefe.post(f'{M}/vendas/{v6.pk}/nao/de-acordo/', {'acao': 'discorda', 'motivo': 'ZZ discordo pelo CN'},
                        content_type='application/json')
        t('SUPERADMIN não discorda pelo CN: 400', r.status_code == 400
          and RespostaNaoContesta.objects.get(exclusion=v6).situacao_cn == RespostaNaoContesta.AGUARDANDO, r.content[:200])
        r = cchefe.post(f'{M}/vendas/{v6.pk}/nao/de-acordo/', {'acao': 'de_acordo'}, content_type='application/json')
        r6 = RespostaNaoContesta.objects.get(exclusion=v6)
        t('SUPERADMIN dá o de acordo pelo CN', r.status_code == 200 and r6.situacao_cn == RespostaNaoContesta.DE_ACORDO
          and r6.cn_respondido_por_id == chefe.pk, r.content[:200])
        n6 = ccn.get(f'{M}/vendas/{v6.pk}/').json()['nao']
        t('a tela mostra "dado por X, pelo CN"', n6['de_acordo_dado_por'] and 'ZZCHEFE' in n6['de_acordo_dado_por'], n6)

        print('\n== MINHAS E DETALHE ==')
        c1, c2 = Contestation.objects.get(exclusion=v1), Contestation.objects.get(exclusion=v2)
        j = cg.get(f'{M}/minhas/').json()
        t('gerente: as 2 da loja', {x['id'] for x in j['resultados']} >= {c1.pk, c2.pk} and not j['so_cn'])
        j = ccn.get(f'{M}/minhas/').json()
        t('CN: as 2 dele (só leitura)', {x['id'] for x in j['resultados']} == {c1.pk, c2.pk} and j['so_cn'])
        j = ccn.get(f'{M}/contestacoes/{c1.pk}/').json()
        t('detalhe para o CN, com histórico e link da evidência', j['id'] == c1.pk and j['anexo']
          and j['historico'] and j['sou_o_cn'] and not j['de_acordo_meu'], {k: j.get(k) for k in ('id', 'sou_o_cn')})
        r = Client().get(j['anexo'])
        t('link da evidência abre (200) com o arquivo', r.status_code == 200
          and b''.join(r.streaming_content).startswith(b'\x89PNG'), r.status_code)
        t('o link usa o https do proxy quando o pedido veio dele',
          ccn.get(f'{M}/contestacoes/{c1.pk}/', HTTP_X_FORWARDED_PROTO='https').json()['anexo'].startswith('https://'))

        print('\n== GESTÃO ==')
        t('gerente (SUPERVISOR) não entra na gestão: 403', cg.get(f'{M}/gestao/').status_code == 403)
        j = cgs.get(f'{M}/gestao/', {'status': 'pending'}).json()
        cartao = next((c for c in j['cartoes'] if c['filial'] == LOJA), None)
        t('lista pendente: cartão da loja com 2 e lista vazia sem setor', cartao and cartao['total'] == 2
          and j['resultados'] == [] and j['metricas']['pending']['linhas'] >= 2, (cartao, len(j.get('resultados', []))))
        j = cgs.get(f'{M}/gestao/', {'status': 'pending', 'setor': LOJA}).json()
        t('com a loja escolhida: as 2 pendentes', {x['id'] for x in j['resultados']} == {c1.pk, c2.pk})
        # dc1c7124 (01/12/2026): venda do lote mais recente é da rodada mesmo enviada noutro mês.
        criada_em = c2.created_at
        Contestation.objects.filter(pk=c2.pk).update(created_at=criada_em - __import__("datetime").timedelta(days=70))
        j = cgs.get(f'{M}/gestao/', {'status': 'pending', 'setor': LOJA}).json()
        t('contestação do lote atual criada noutro mês continua na rodada', c2.pk in {x['id'] for x in j['resultados']}
          and c2.pk not in {x['id'] for x in cgs.get(f'{M}/gestao/', {'status': 'pending', 'setor': LOJA, 'antigas': '1'}).json()['resultados']})
        Contestation.objects.filter(pk=c2.pk).update(created_at=criada_em)
        r = cgs.post(f'{M}/gestao/carrinho/salvar/', {'ids': [c1.pk], 'decisao': 'rejected', 'observacao': 'ZZ sem prova'},
                     content_type='application/json')
        t('carrinho do gestor: marcou negar', r.status_code == 200 and r.json()['total'] == 1 and r.json()['decisoes'], r.content[:200])
        r = cgs.post(f'{M}/gestao/carrinho/observacao/', {'id': c1.pk, 'observacao': 'ZZ prova ilegível'},
                     content_type='application/json')
        t('parecer do item no carrinho', r.status_code == 200 and r.json()['itens'][0]['observacao'] == 'ZZ prova ilegível')
        r = cgs.post(f'{M}/gestao/carrinho/aplicar/', {}, content_type='application/json')
        c1.refresh_from_db()
        t('aplicar: rejeitada com o parecer, sai do carrinho', r.status_code == 200 and c1.status == 'rejected'
          and c1.review_notes == 'ZZ prova ilegível' and not DecisaoNoCarrinho.objects.filter(gestor=gestor).exists(),
          (r.content[:200], c1.status))
        r = cgs.post(f'{M}/gestao/contestacoes/{c2.pk}/aprovar/', {'observacao': 'ZZ ok', 'anexo': foto('parecer.png')})
        c2.refresh_from_db()
        t('aprovar com anexo do parecer: confirmada, aguardando pagamento', r.status_code == 200
          and c2.status == 'confirmed' and c2.payment_status == 'pending_payment' and bool(c2.review_attachment), r.content[:200])
        r = cgs.post(f'{M}/gestao/contestacoes/{c2.pk}/rejeitar/', {'observacao': 'ZZ'})
        t('rejeitar o que não está pendente: 404', r.status_code == 404, r.status_code)
        t('ação inválida: 404', cgs.post(f'{M}/gestao/contestacoes/{c2.pk}/zzz/').status_code == 404)
        j = cg.get(f'{M}/contestacoes/{c1.pk}/').json()
        t('gerente pode dar o de acordo no parecer; o CN não', j['de_acordo_meu']
          and not ccn.get(f'{M}/contestacoes/{c1.pk}/').json()['de_acordo_meu'])
        r = ccn.post(f'{M}/contestacoes/{c1.pk}/de-acordo/', {'acao': 'negar'}, content_type='application/json')
        t('CN não questiona o parecer: 400', r.status_code == 400, r.content[:200])
        r = cg.post(f'{M}/contestacoes/{c1.pk}/de-acordo/', {'acao': 'negar', 'observacao': 'ZZ tem prova'},
                    content_type='application/json')
        c1.refresh_from_db()
        t('gerente nega o parecer: negada', r.status_code == 200 and c1.status == 'denied', r.content[:200])
        j = cgs.get(f'{M}/contestacoes/{c1.pk}/').json()
        t('ações do gestor no detalhe (negada → passar para pagamento)', j['acoes']['passar_para_pagamento']
          and not j['acoes']['analisar'], j.get('acoes'))
        r = cgs.post(f'{M}/gestao/contestacoes/{c1.pk}/passar-para-pagamento/', {'observacao': 'ZZ revisado'},
                     content_type='application/json')
        c1.refresh_from_db()
        t('passar negada para pagamento', r.status_code == 200 and c1.status == 'confirmed'
          and c1.payment_status == 'pending_payment', r.content[:200])
        r = cgs.post(f'{M}/gestao/contestacoes/{c2.pk}/pagar/')
        c2.refresh_from_db()
        t('marcar paga', r.status_code == 200 and c2.payment_status == 'paid', r.content[:200])
        r = cgs.post(f'{M}/gestao/pagar-lote/', {'ids': [c1.pk]}, content_type='application/json')
        c1.refresh_from_db()
        t('pagar em lote', r.status_code == 200 and c1.payment_status == 'paid', r.content[:200])
        r = cgs.post(f'{M}/gestao/contestacoes/{c1.pk}/anexo-errado/', {'valor': True}, content_type='application/json')
        c1.refresh_from_db()
        t('anexo veio errado', r.status_code == 200 and c1.attachment_wrong)
        r = cgs.post(f'{M}/gestao/contestacoes/{c1.pk}/valor/', {'valor': '123,45'}, content_type='application/json')
        v1.refresh_from_db()
        c1.refresh_from_db()
        t('editar valor da venda (guarda o original)', r.status_code == 200 and str(v1.receita) == '123.45'
          and c1.sale_value_was_edited and str(c1.sale_value_original) == '100.00', r.content[:200])
        aberta = Contestation.objects.create(exclusion=v5, requester=gerente, reason='ZZ aberta', enviado_por=gerente)
        r = cgs.post(f'{M}/gestao/reiniciar-loja/', {'setor': LOJA}, content_type='application/json')
        aberta.refresh_from_db()
        t('reiniciar a loja: aberta vira negada com histórico', r.status_code == 200 and aberta.status == 'denied'
          and ContestationHistory.objects.filter(contestation=aberta, action='denied').exists(), r.content[:200])
        r = cgs.post(f'{M}/gestao/reiniciar-loja/', {'setor': 'ZZ LOJA DE OUTRO'}, content_type='application/json')
        t('reiniciar loja de fora: 400', r.status_code == 400, r.content[:200])

        print('\n== DASHBOARD, EXPORTAÇÃO, HISTÓRICO ==')
        mes = timezone.localdate().strftime('%Y-%m')
        j = cgs.get(f'{M}/gestao/dashboard/', {'month': mes}).json()
        web = Client()
        web.force_login(gestor)
        ctx = web.get('/contestacao/dashboard/', {'month': mes}).context
        t('dashboard igual ao da web (mesmo mês)', ctx is not None and j['total_enviado'] == ctx['total_enviado']
          and j['total_na_base'] == ctx['total_na_base'] and j['total_aceito'] == ctx['total_aceito']
          and abs(j['receita_contestada'] - float(ctx['receita_contestada'])) < 0.01
          and j['mes_rotulo'] == ctx['selected_month_label'], (j.get('total_enviado'), ctx and ctx['total_enviado']))
        t('gerente sem dashboard: 403', cg.get(f'{M}/gestao/dashboard/').status_code == 403)
        r = cgs.get(f'{M}/gestao/exportar/vendas-contestadas/', {'month': mes})
        corpo = r.content.decode('utf-8-sig')
        t('CSV de vendas contestadas com o mês no nome e as nossas vendas', r.status_code == 200
          and 'text/csv' in r['Content-Type'] and f'_{mes}.csv' in r['Content-Disposition'] and 'ZZX1' in corpo,
          (r.status_code, r.get('Content-Disposition')))
        r = cgs.get(f'{M}/gestao/exportar/todas-vendas/', {'month': mes})
        t('CSV de todas as vendas', r.status_code == 200 and 'ZZX3' in r.content.decode('utf-8-sig'))
        t('CSV do relatório', cgs.get(f'{M}/gestao/exportar/relatorio/').status_code == 200)
        r = cgs.get(f'{M}/gestao/exportar/relatorio/', HTTP_ACCEPT='application/json')
        t('CSV sai mesmo com o Accept JSON do app (sem 406)', r.status_code == 200 and 'text/csv' in r['Content-Type'], r.status_code)
        t('exportação inválida: 404', cgs.get(f'{M}/gestao/exportar/zzz/').status_code == 404)
        t('gerente não exporta: 403', cg.get(f'{M}/gestao/exportar/relatorio/').status_code == 403)
        j = cgs.get(f'{M}/gestao/historico/', {'contestacao': str(c1.pk)}).json()
        acoes = {h['acao'] for h in j['resultados']}
        t('histórico da contestação (criada, rejeitada pelo carrinho, negada, paga)',
          {'created', 'rejected', 'denied', 'paid'} <= acoes and any(h['pelo_carrinho'] for h in j['resultados']), acoes)

        print('\n== SINCRONIZAR E OUTROS ==')
        r = ccn.post(f'{M}/gestao/sincronizar/')
        t('CN não sincroniza: 400 com a mensagem do portal', r.status_code == 400 and 'permiss' in r.json()['erro'].lower(),
          r.content[:200])
        r = cg.post(f'{M}/gestao/sincronizar/')
        t('sincronizar com a planilha fora: 400, nada criado', r.status_code == 400 and 'ZZ planilha' in r.json()['erro']
          and planilha_mock.called and ExclusionSyncBatch.objects.filter(pk__gt=lote.pk).count() == 0, r.content[:200])
        t('gestores globais: ADMIN sem Ilha de Qualidade: 403', cgs.get(f'{M}/gestao/gestores-globais/').status_code == 403)
        t('nenhum WhatsApp saiu (resumo do ciclo só chamado pelo sinal, mockado)', resumo_mock.called)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
