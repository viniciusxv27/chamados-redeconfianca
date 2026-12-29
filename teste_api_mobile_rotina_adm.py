"""API do app — Rotina ADM (/api/mobile/v1/m/rotina_adm/): central da loja, check-list, agenda, contagem
LVUT por bipagem (SAP mockado), Centro de Recuperação LVUT, Missão Guardião e acessos.

O SAP (MySQL) NÃO é lido: ``rotina_adm.lvut.ler_lvut`` devolve linhas de teste e o centro da loja é
fixo. Caches em LocMem, push trocado por mock, tudo numa transação desfeita (dados "ZZ").
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-rotadm-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from rotina_adm.models import (AcessoRotinaAdm, ContagemEstoque, ContagemLVUT, DivergenciaLVUT, ItemChecklist,  # noqa: E402
                               LancamentoGuardiao, LeituraLVUT, MarcacaoChecklist, MissaoAgenda)
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/rotina_adm'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


# O SAP de mentira: 2 iPhones com serial (IQ09) + 2 na MB52; 3 películas sem serial (só MB52).
MB52 = [
    {'material': '000000000000ZZIP15', 'texto_breve_material': 'SMARTPHONE APPLE IPHONE ZZ 128GB', 'utilizacao_livre': '2'},
    {'material': 'ZZPEL01', 'texto_breve_material': 'PELICULA ZZ VIDRO', 'utilizacao_livre': '3'},
]
IQ09 = [
    {'material': '000000000000ZZIP15', 'n_de_serie': 'ZZSERIAL0001', 'denominacao': 'SMARTPHONE APPLE IPHONE ZZ 128GB'},
    {'material': '000000000000ZZIP15', 'n_de_serie': 'ZZSERIAL0002', 'denominacao': 'SMARTPHONE APPLE IPHONE ZZ 128GB'},
]


def sap_falso(centro):
    return MB52, IQ09, 'carga_20261130_101500', 'carga_20261130_101500'


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch('api_mobile.push._enfileirar'), \
            mock.patch('rotina_adm.lvut.ler_lvut', side_effect=sap_falso) as ler, \
            mock.patch('rotina_adm.lvut._foto', return_value=None), \
            mock.patch('rotina_adm.lvut.centro_da_loja', return_value='ZZ01'), \
            mock.patch('rotina_adm.lvut._conectar', side_effect=AssertionError('não pode ler o SAP de verdade')):
        loja_a = Sector.objects.create(name='Loja ZZ Rotina App A')
        loja_b = Sector.objects.create(name='Loja ZZ Rotina App B')
        escritorio = Sector.objects.create(name='ZZ Escritório Rotina App')

        def novo(apelido, setor, hierarquia='PADRAO'):
            return User.objects.create_user(
                username=f'zzrot.{apelido}', email=f'zzrot.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZRot{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

        ana = novo('ana', loja_a)          # Visualizador direto (analista da loja A)
        bia = novo('bia', loja_b)          # Visualizador pelo grupo (loja B)
        gil = novo('gil', escritorio)      # Gestor
        zeca = novo('zeca', loja_a)        # sem acesso
        chefe = novo('chefe', escritorio, 'SUPERADMIN')
        grupo = CommunicationGroup.objects.create(name='ZZ Grupo Rotina App', created_by=chefe)
        grupo.members.add(bia)
        AcessoRotinaAdm.objects.create(user=ana, papel=AcessoRotinaAdm.VISUALIZADOR)
        AcessoRotinaAdm.objects.create(grupo=grupo, papel=AcessoRotinaAdm.VISUALIZADOR)
        AcessoRotinaAdm.objects.create(user=gil, papel=AcessoRotinaAdm.GESTOR)

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        ca, cb, cg, cz, cchefe = (entrar(u) for u in (ana, bia, gil, zeca, chefe))
        J = 'application/json'

        print('== ENTRADA ==')
        chaves = lambda cl: [m['chave'] for m in cl.get(f'{BASE}/modulos/').json()]  # noqa: E731
        t('Visualizador (pessoa) vê o módulo', 'rotina_adm' in chaves(ca))
        t('Visualizador pelo grupo vê o módulo', 'rotina_adm' in chaves(cb))
        t('sem acesso não vê o módulo', 'rotina_adm' not in chaves(cz))
        t('sem acesso: 403 na central', cz.get(f'{M}/inicio/').status_code == 403)
        t('sem token: 401/403', Client().get(f'{M}/inicio/').status_code in (401, 403))

        print('\n== CENTRAL ==')
        r = ca.get(f'{M}/inicio/')
        j = r.json()
        t('central da loja do setor principal', r.status_code == 200 and j['loja']['id'] == loja_a.id
          and j['papel'] == 'VISUALIZADOR' and j['gestor'] is False and j['lojas'] == [] and j['pode_marcar'] is True,
          (r.status_code, str(j)[:300]))
        t('Visualizador não troca de loja pelo ?loja=', ca.get(f'{M}/inicio/', {'loja': loja_b.id}).json()['loja']['id'] == loja_a.id)
        t('4 categorias do estoque, nenhuma em contagem', [e['chave'] for e in j['estoque']]
          == ['SMARTPHONES', 'ELETRONICOS', 'SIMCARD', 'PELICULAS'] and all(e['aberta'] is None for e in j['estoque']))
        t('números da central presentes', all(k in j for k in ('chamados_total', 'fiscal', 'renova', 'sap_renova',
                                                               'checklist', 'recuperacao'))
          and j['recuperacao']['aberto'] == 0 and j['minha_contagem'] is None, list(j))
        r = cg.get(f'{M}/inicio/', {'loja': loja_b.id})
        j = r.json()
        t('Gestor escolhe a loja e recebe a lista de lojas', r.status_code == 200 and j['loja']['id'] == loja_b.id
          and j['gestor'] is True and any(l['id'] == loja_a.id for l in j['lojas']), (r.status_code, str(j)[:200]))

        print('\n== CHECK-LIST ==')
        t('Visualizador não monta o check-list', ca.get(f'{M}/checklist/editar/').status_code == 403)
        r = cg.post(f'{M}/checklist/editar/', {'acao': 'adicionar', 'loja': loja_a.id, 'titulo': 'ZZ Abrir o caixa',
                                                'horario': '09:00'}, content_type=J)
        j = r.json()
        t('Gestor adiciona item (view da web)', r.status_code == 200 and j['mensagem'] == 'Item adicionado.'
          and [i['titulo'] for i in j['itens']] == ['ZZ Abrir o caixa'] and j['itens'][0]['horario'] == '09:00', (r.status_code, j))
        cg.post(f'{M}/checklist/editar/', {'acao': 'adicionar', 'loja': loja_a.id, 'titulo': 'ZZ Conferir vitrine'}, content_type=J)
        r = cg.post(f'{M}/checklist/editar/', {'acao': 'adicionar', 'loja': loja_a.id, 'titulo': '  '}, content_type=J)
        t('item vazio: 400 com a mensagem da web', r.status_code == 400 and r.json()['erro'] == 'Escreva o item.', r.content[:200])
        segundo = ItemChecklist.objects.get(loja=loja_a, titulo='ZZ Conferir vitrine')
        r = cg.post(f'{M}/checklist/editar/', {'acao': 'subir', 'loja': loja_a.id, 'item': segundo.id}, content_type=J)
        t('subir muda a ordem', [i['titulo'] for i in r.json()['itens']] == ['ZZ Conferir vitrine', 'ZZ Abrir o caixa'])
        r = cg.post(f'{M}/checklist/editar/', {'acao': 'salvar', 'loja': loja_a.id, 'item': segundo.id,
                                                'titulo': 'ZZ Conferir a vitrine', 'horario': ''}, content_type=J)
        t('salvar troca o título', r.status_code == 200 and r.json()['itens'][0]['titulo'] == 'ZZ Conferir a vitrine')
        r = cg.post(f'{M}/checklist/editar/', {'acao': 'copiar', 'loja': loja_b.id, 'origem': loja_a.id}, content_type=J)
        t('copiar da loja A para a B', r.status_code == 200 and len(r.json()['itens']) == 2 and 'copiado' in r.json()['mensagem'],
          r.content[:200])
        r = cg.get(f'{M}/checklist/editar/', {'loja': loja_b.id})
        t('GET da montagem com a contagem de itens por loja', r.status_code == 200
          and next(l for l in r.json()['lojas'] if l['id'] == loja_b.id)['itens'] == 2)
        item_b = ItemChecklist.objects.filter(loja=loja_b).first()
        r = cg.post(f'{M}/checklist/editar/', {'acao': 'remover', 'loja': loja_b.id, 'item': item_b.id}, content_type=J)
        t('remover deixa inativo', r.status_code == 200 and len(r.json()['itens']) == 1
          and not ItemChecklist.objects.get(pk=item_b.id).ativo)

        item = ItemChecklist.objects.get(loja=loja_a, titulo='ZZ Abrir o caixa')
        r = ca.post(f'{M}/checklist/{item.id}/marcar/', {'feito': True}, content_type=J)
        t('Visualizador marca o item da loja dele (view da web)', r.status_code == 200 and r.json()['feito'] is True
          and MarcacaoChecklist.objects.filter(item=item, data=timezone.localdate()).exists(), r.content[:200])
        j = ca.get(f'{M}/inicio/').json()
        t('central mostra o item feito', j['checklist_feitos'] == 1 and j['checklist_pct'] == 50
          and next(x for x in j['checklist'] if x['id'] == item.id)['feito_por'].startswith('ZZRotAna'))
        outro = ItemChecklist.objects.filter(loja=loja_b, ativo=True).first()
        r = ca.post(f'{M}/checklist/{outro.id}/marcar/', {'feito': True}, content_type=J)
        t('item de outra loja: 403 com a mensagem da web', r.status_code == 403
          and 'sua loja' in r.json()['erro'], r.content[:200])
        r = ca.post(f'{M}/checklist/{item.id}/marcar/', {'feito': False}, content_type=J)
        t('desmarcar', r.status_code == 200 and r.json()['feito'] is False
          and not MarcacaoChecklist.objects.filter(item=item).exists())

        print('\n== AGENDA ==')
        r = ca.get(f'{M}/agenda/')
        j = r.json()
        t('agenda sem Rotina Gerencial: vazia, semana certa', r.status_code == 200 and j['agenda'] is None
          and j['propria'] and j['semana_atual'] and 'pessoas' not in j, (r.status_code, str(j)[:200]))
        r = cg.get(f'{M}/agenda/', {'pessoa': ana.id, 'semana': '2026-11-18'})
        j = r.json()
        t('Gestor olha a agenda de outra pessoa e outra semana', j['pessoa']['id'] == ana.id and j['segunda'] == '2026-11-16'
          and isinstance(j['pessoas'], list) and not j['semana_atual'], str(j)[:200])
        t('Visualizador não olha a de outra pessoa', ca.get(f'{M}/agenda/', {'pessoa': gil.id}).json()['pessoa']['id'] == ana.id)

        print('\n== CONTAGEM LVUT ==')
        r = ca.post(f'{M}/lvut/iniciar/', {'categoria': 'NADA'}, content_type=J)
        t('categoria inválida: 400', r.status_code == 400 and r.json()['erro'] == 'Escolha a categoria a contar.', r.content[:200])
        r = ca.post(f'{M}/lvut/iniciar/', {'categoria': 'SMARTPHONES'}, content_type=J)
        j = r.json()
        cont = j.get('contagem') or {}
        t('começa pela view da web, lista do SAP congelada', r.status_code == 200 and cont.get('aberta') is True
          and cont['totais']['esperado'] == 2 and {e['c'] for e in cont['esperado']} == {'ZZSERIAL0001', 'ZZSERIAL0002'}
          and cont['loja']['id'] == loja_a.id and ler.called, (r.status_code, str(j)[:300]))
        cid = cont.get('id')
        t('central avisa da contagem em andamento', ca.get(f'{M}/inicio/').json()['minha_contagem']['id'] == cid)
        t('retomar leva à contagem aberta', ca.get(f'{M}/lvut/retomar/').json()['contagem'] == cid)
        r = ca.post(f'{M}/lvut/iniciar/', {'categoria': 'PELICULAS'}, content_type=J)
        t('outra categoria com uma aberta: 400 e aponta a aberta', r.status_code == 400 and r.json()['contagem'] == cid
          and 'finalize' in r.json()['erro'], r.content[:300])
        r = cb.get(f'{M}/lvut/{cid}/')
        t('contagem de outra loja: 403', r.status_code == 403)
        t('bip de outra loja: 403', cb.post(f'{M}/lvut/{cid}/bipar/', {'codigo': 'ZZSERIAL0001'}, content_type=J).status_code == 403)

        r = ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': ' zzserial0001\n'}, content_type=J)
        j = r.json()
        t('bip do serial conta (rascunho gravado)', r.status_code == 200 and j['ok'] and j['resultado'] == 'contado'
          and j['totais']['contados'] == 1 and LeituraLVUT.objects.filter(contagem_id=cid).count() == 1, j)
        r = ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': 'ZZSERIAL0001'}, content_type=J)
        t('mesmo serial de novo: repetido', r.json()['resultado'] == 'repetido')
        r = ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': 'ZZPEL01'}, content_type=J)
        t('código de outra categoria só avisa', r.json()['resultado'] == 'outra_categoria')
        r = ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': 'ZZIP15'}, content_type=J)
        t('código do material com serial pede o serial', r.json()['resultado'] == 'serial')
        r = ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': 'ZZFORADALISTA'}, content_type=J)
        j = r.json()
        t('fora da lista vira sobra', j['resultado'] == 'sobra' and j['totais']['sobras'] == 1)
        r = ca.post(f'{M}/lvut/{cid}/desfazer/', {'leitura': j['leitura']['id']}, content_type=J)
        t('desfazer apaga o bip', r.status_code == 200 and r.json()['ok'] and r.json()['totais']['sobras'] == 0)
        r = ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': ''}, content_type=J)
        t('bip vazio: aviso', r.json()['resultado'] == 'vazio')
        r = ca.get(f'{M}/lvut/{cid}/estado/')
        t('estado traz os bips gravados', r.status_code == 200 and r.json()['status'] == 'ABERTA'
          and len(r.json()['leituras']) == 1, r.content[:200])
        r = ca.get(f'{M}/lvut/{cid}/')
        t('detalhe com leituras e totais', r.status_code == 200 and r.json()['totais']['faltando'] == 1
          and r.json()['leituras'][0]['codigo'] == 'ZZSERIAL0001')
        r = ca.post(f'{M}/lvut/{cid}/finalizar/', content_type=J)
        j = r.json()
        t('finalizar pela view da web: 1 faltando vira divergência', r.status_code == 200 and j['contagem']['aberta'] is False
          and j['contagem']['resultado']['divergencias'] == 1 and len(j['contagem']['divergencias']) == 1
          and j['contagem']['divergencias'][0]['codigo'] == 'ZZSERIAL0002' and 'divergência' in j['mensagem'], (r.status_code, str(j)[:300]))
        t('finalizada não aceita bip', ca.post(f'{M}/lvut/{cid}/bipar/', {'codigo': 'ZZSERIAL0002'}, content_type=J).json()['resultado'] == 'fechada')
        r = ca.post(f'{M}/lvut/{cid}/finalizar/', content_type=J)
        t('finalizar de novo: 400', r.status_code == 400 and 'já foi finalizada' in r.json()['erro'])
        t('central sem contagem presa', ca.get(f'{M}/inicio/').json()['minha_contagem'] is None)

        r = ca.post(f'{M}/lvut/iniciar/', {'categoria': 'PELICULAS'}, content_type=J)
        c2 = r.json()['contagem']
        t('películas: material sem serial, 3 unidades', c2['totais']['esperado'] == 3 and c2['esperado'][0]['t'] == 'q')
        for _ in range(3):
            ultimo = ca.post(f'{M}/lvut/{c2["id"]}/bipar/', {'codigo': 'ZZPEL01'}, content_type=J).json()
        t('3 bips do material contam 3 de 3', ultimo['resultado'] == 'contado' and '3 de 3' in ultimo['mensagem'])
        r = ca.post(f'{M}/lvut/{c2["id"]}/bipar/', {'codigo': 'ZZPEL01'}, content_type=J)
        t('4º bip do material vira sobra', r.json()['resultado'] == 'sobra')
        ca.post(f'{M}/lvut/{c2["id"]}/finalizar/', content_type=J)

        print('\n== CENTRO DE RECUPERAÇÃO ==')
        r = ca.get(f'{M}/recuperacao/')
        j = r.json()
        t('2 contagens com divergência em aberto (1 faltando, 1 sobrando)', r.status_code == 200 and len(j['contagens']) == 2
          and j['faltando'] == 1 and j['sobrando'] == 1 and j['aberto'] == 2 and j['pode_marcar'], str(j)[:300])
        sobra = next(i for x in j['contagens'] for i in x['abertos'] if i['tipo'] == 'SOBRA')
        r = ca.post(f'{M}/recuperacao/', {'divergencia': sobra['id'], 'resolucao': 'ENGANO'}, content_type=J)
        t('resolver sem evidência: 400 da web', r.status_code == 400 and 'evidência' in r.json()['erro'], r.content[:200])
        r = ca.post(f'{M}/recuperacao/', {'divergencia': sobra['id'], 'resolucao': 'LOCALIZADO'}, content_type=J)
        t('sobra não pode ser "localizado"', r.status_code == 400)
        r = cb.post(f'{M}/recuperacao/', {'divergencia': sobra['id'], 'resolucao': 'ENGANO', 'observacao': 'x'}, content_type=J)
        t('outra loja não resolve', r.status_code == 400 and 'sua loja' in r.json()['erro'])
        r = ca.post(f'{M}/recuperacao/', {'divergencia': sobra['id'], 'resolucao': 'ENGANO',
                                          'observacao': 'Bipei a caixa'}, content_type=J)
        j = r.json()
        t('resolve a sobra e regulariza a contagem', r.status_code == 200 and 'regularizada' in j['mensagem']
          and j['sobrando'] == 0 and len(j['contagens']) == 1, (r.status_code, str(j)[:300]))
        r = ca.post(f'{M}/recuperacao/', {'acao': 'localizar', 'codigo': 'ZZNAOEXISTE'}, content_type=J)
        t('localizar código que não falta: 400', r.status_code == 400 and 'não está entre' in r.json()['erro'])
        r = ca.post(f'{M}/recuperacao/', {'acao': 'localizar', 'codigo': 'zzserial0002'}, content_type=J)
        j = r.json()
        t('localizar por bip resolve o item que faltava', r.status_code == 200 and j['mensagem'].startswith('Localizado')
          and j['aberto'] == 0 and j['contagens'] == [], (r.status_code, str(j)[:300]))
        antiga = ContagemEstoque.objects.create(loja=loja_a, categoria='SIMCARD', data=timezone.localdate(), divergencias=2,
                                                itens_contados=10, feito_por=ana)
        r = ca.post(f'{M}/recuperacao/', {'acao': 'contagem', 'contagem': antiga.id, 'regularizacao': ''}, content_type=J)
        t('contagem antiga sem evidência: 400', r.status_code == 400)
        r = ca.post(f'{M}/recuperacao/', {'acao': 'contagem', 'contagem': antiga.id, 'regularizacao': 'ZZ ajuste'}, content_type=J)
        antiga.refresh_from_db()
        t('contagem antiga regularizada inteira', r.status_code == 200 and antiga.regularizada_em is not None)

        print('\n== MISSÃO GUARDIÃO ==')
        r = ca.get(f'{M}/guardiao/')
        j = r.json()
        missoes = [m for p in j.get('pilares', []) for m in p['missoes']]
        t('11 missões em 3 pilares, da própria pessoa (Ciclo 1)', r.status_code == 200 and len(j['pilares']) == 3 and len(missoes) == 11
          and j['pessoa']['id'] == ana.id and j['proprio'] and j['loja']['id'] == loja_a.id, (r.status_code, str(j)[:300]))
        lvutm = next(m for m in missoes if m['chave'] == 'lvut')
        from rotina_adm import guardiao as regras
        so_ultima = timezone.localdate().replace(day=1) in regras.LVUT_SO_A_ULTIMA        # dezembro/2026
        t('grade da Proteção LVUT: 4 categorias × as janelas que valem no mês', len(lvutm['grade']) == 4
          and all(len(g['celulas']) == (1 if so_ultima else 4) for g in lvutm['grade']) and j['por_contagem'] == ('5' if so_ultima else '1,25'))
        t('check-list de hoje e categorias para começar', len(j['checklist_hoje']) == 2 and len(j['categorias']) == 4
          and len(j['estoque_semana']) == 4)
        t('Visualizador não escolhe outra pessoa', ca.get(f'{M}/guardiao/', {'pessoa': bia.id}).json()['pessoa']['id'] == ana.id)
        t('Gestor escolhe a pessoa e recebe os Guardiões', (lambda x: x['pessoa']['id'] == bia.id and x['gestor']
                                                            and any(g['id'] == ana.id for g in x['guardioes']))(
            cg.get(f'{M}/guardiao/', {'pessoa': bia.id}).json()))
        r = ca.post(f'{M}/guardiao/lancar/', {'acao': 'checklojas', 'observacao': 'ZZ tudo ok'}, content_type=J)
        t('CheckLojas registrado pela loja', r.status_code == 200 and 'CheckLojas' in r.json()['mensagem']
          and LancamentoGuardiao.objects.filter(loja=loja_a, missao='CHECKLOJAS').exists(), r.content[:200])
        j = ca.get(f'{M}/guardiao/').json()
        ck = next(m for p in j['pilares'] for m in p['missoes'] if m['chave'] == 'checklojas')
        t('missão 2 cumprida com o lançamento', ck['pontos'] == 5 and ck['lancamento']['observacao'] == 'ZZ tudo ok')
        r = ca.post(f'{M}/guardiao/lancar/', {'acao': 'estoque_total', 'valor': '90'}, content_type=J)
        t('Visualizador não lança Estoque Total', r.status_code == 400 and 'Só quem gere' in r.json()['erro'])
        r = cg.post(f'{M}/guardiao/lancar/', {'acao': 'estoque_total', 'pessoa': ana.id, 'valor': '150'}, content_type=J)
        t('Gestor: % fora de 0–100 é recusado', r.status_code == 400)
        r = cg.post(f'{M}/guardiao/lancar/', {'acao': 'estoque_total', 'pessoa': ana.id, 'valor': '85,5'}, content_type=J)
        t('Ciclo 1: sem o índice dos chips é recusado', r.status_code == 400 and 'dois índices' in r.json()['erro'], r.content[:200])
        r = cg.post(f'{M}/guardiao/lancar/', {'acao': 'estoque_total', 'pessoa': ana.id, 'valor': '85,5', 'valor_chips': '97'},
                    content_type=J)
        l = LancamentoGuardiao.objects.filter(loja=loja_a, missao='ESTOQUE_TOTAL').first()
        t('Gestor lança os dois índices da loja do Guardião', r.status_code == 200 and l
          and (l.valor, l.valor_chips) == (85.5, 97), r.content[:200])
        j = ca.get(f'{M}/guardiao/').json()
        por = {m['chave']: m for p in j['pilares'] for m in p['missoes']}
        t('app recebe índices, fotos e o mínimo dos chips', len(por['estoque_total']['indices']) == 2 and j['minimo_estoque_chips'] == 95
          and [a['chave'] for a in por['organizacao']['ambientes']] == ['LOJA', 'ESTOQUE'] and 'ponto' in por['assiduidade'],
          str(por['organizacao'])[:300])
        r = cg.post(f'{M}/guardiao/lancar/', {'acao': 'remover_checklojas', 'pessoa': ana.id}, content_type=J)
        t('Gestor desfaz o CheckLojas', r.status_code == 200 and not LancamentoGuardiao.objects.filter(
            loja=loja_a, missao='CHECKLOJAS').exists())

        r = ca.post(f'{M}/guardiao/missao/', {'acao': 'nova', 'titulo': 'ZZ Organizar acessórios', 'origem': 'GERENTE',
                                              'prazo': timezone.localdate().isoformat()}, content_type=J)
        t('inclui missão na agenda', r.status_code == 200 and MissaoAgenda.objects.filter(pessoa=ana).count() == 1, r.content[:200])
        mid = MissaoAgenda.objects.get(pessoa=ana).id
        r = ca.post(f'{M}/guardiao/missao/', {'acao': 'nova', 'titulo': '', 'prazo': ''}, content_type=J)
        t('missão sem título: 400', r.status_code == 400)
        r = cb.post(f'{M}/guardiao/missao/', {'acao': 'mover', 'missao': mid, 'status': 'EM_ACAO'}, content_type=J)
        t('missão de outra pessoa: 400', r.status_code == 400 and 'não é sua' in r.json()['erro'])
        r = ca.post(f'{M}/guardiao/missao/', {'acao': 'mover', 'missao': mid, 'status': 'CUMPRIDA'}, content_type=J)
        t('move para cumprida', r.status_code == 200 and MissaoAgenda.objects.get(pk=mid).status == 'CUMPRIDA')
        j = ca.get(f'{M}/guardiao/').json()
        t('cartão manual aparece no quadro', any(x['manual'] and x['id'] == mid and x['status'] == 'CUMPRIDA' for x in j['cartoes']))
        r = ca.post(f'{M}/guardiao/missao/', {'acao': 'excluir', 'missao': mid}, content_type=J)
        t('exclui a missão', r.status_code == 200 and not MissaoAgenda.objects.filter(pk=mid).exists())

        presa = ContagemEstoque.objects.create(loja=loja_a, categoria='ELETRONICOS', data=timezone.localdate(),
                                               divergencias=1, itens_contados=5, feito_por=ana)
        r = ca.post(f'{M}/guardiao/contagem/{presa.id}/regularizar/', {'regularizacao': ''}, content_type=J)
        t('regularizar sem evidência: 400', r.status_code == 400)
        r = ca.post(f'{M}/guardiao/contagem/{presa.id}/regularizar/', {'regularizacao': 'ZZ nota'}, content_type=J)
        presa.refresh_from_db()
        t('regulariza pela Proteção LVUT', r.status_code == 200 and presa.regularizada_em is not None)

        r = ca.get(f'{M}/guardiao/destaque/')
        j = r.json()
        t('Guardiões em Destaque com a pessoa marcada', r.status_code == 200 and j['minha'] and j['minha']['id'] == ana.id
          and any(l['id'] == bia.id for l in j['linhas']) and len(j['pilares']) == 3, (r.status_code, str(j)[:300]))

        print('\n== MISSÃO GUARDIÃO · CICLO 1 NO APP (fotos, ponto, destaque, fechamento) ==')
        from io import BytesIO

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from rotina_adm.models import EvidenciaGuardiao, FechamentoGuardiao

        def png(nome):
            buf = BytesIO()
            Image.new('RGB', (40, 30), (200, 30, 30)).save(buf, 'PNG')
            return SimpleUploadedFile(nome, buf.getvalue(), content_type='image/png')

        j = ca.get(f'{M}/guardiao/').json()
        t('guardião traz regras_novas, limite de fotos e o estado da homologação', j.get('regras_novas') is True
          and j.get('fotos_por_ambiente') == 10 and j.get('homologado') is False and j.get('homologado_difere') is False, str(j)[:200])
        por = {m['chave']: m for p in j['pilares'] for m in p['missoes']}
        t('assiduidade só com a presença; ``ponto`` vazio para o app antigo', por['assiduidade']['ponto'] is None and 'presenca' in por['assiduidade']
          and (por['assiduidade']['presenca'] is None or set(por['assiduidade']['presenca']) == {'elegiveis', 'cumpridos', 'faltas'}), str(por['assiduidade'])[:200])
        t('agenda com o detalhe das demandas atribuídas', 'dem_prev' in (por['agenda'].get('detalhe') or {}),
          str(por['agenda'].get('detalhe')))
        with mock.patch.object(EvidenciaGuardiao._meta.get_field('foto'), 'storage', memoria):
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'fotos': [png('a.png'), png('b.png')]})
            t('loja envia 2 fotos pelo app (multipart, view da web)', r.status_code == 200 and '2 fotos' in r.json()['mensagem']
              and EvidenciaGuardiao.objects.filter(loja=loja_a, ambiente='LOJA').count() == 2, r.content[:200])
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'enviar', 'ambiente': 'LOJA'})
            t('enviar sem foto: 400 da web', r.status_code == 400 and 'ao menos uma foto' in r.json()['erro'], r.content[:200])
            r = cb.post(f'{M}/guardiao/foto/', {'acao': 'enviar', 'ambiente': 'XX', 'fotos': [png('c.png')]})
            t('ambiente inválido: 400', r.status_code == 400)
            j = ca.get(f'{M}/guardiao/').json()
            org = next(m for p in j['pilares'] for m in p['missoes'] if m['chave'] == 'organizacao')
            loja_amb = next(a for a in org['ambientes'] if a['chave'] == 'LOJA')
            t('app recebe as fotos com link absoluto e "Aguardando aprovação"', len(loja_amb['fotos']) == 2 and loja_amb['ok']
              and all(f['url'].startswith('https://') and f['status'] == 'PENDENTE' for f in loja_amb['fotos']), str(loja_amb)[:300])
            f1, f2 = [f['id'] for f in loja_amb['fotos']]
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'aprovar', 'foto': f1}, content_type=J)
            t('Visualizador não avalia foto', r.status_code == 400 and 'Operações' in r.json()['erro'])
            r = cg.post(f'{M}/guardiao/foto/', {'acao': 'reprovar', 'foto': f1, 'pessoa': ana.id}, content_type=J)
            t('reprovar sem motivo: 400', r.status_code == 400 and 'motivo' in r.json()['erro'])
            r = cg.post(f'{M}/guardiao/foto/', {'acao': 'reprovar', 'foto': f1, 'pessoa': ana.id, 'motivo': 'ZZ vitrine bagunçada'},
                        content_type=J)
            t('Gestor reprova com motivo', r.status_code == 200 and EvidenciaGuardiao.objects.get(pk=f1).status == 'REPROVADA')
            r = cg.post(f'{M}/guardiao/foto/', {'acao': 'aprovar', 'foto': f2, 'pessoa': ana.id}, content_type=J)
            t('Gestor aprova', r.status_code == 200 and EvidenciaGuardiao.objects.get(pk=f2).status == 'APROVADA')
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'excluir', 'foto': f1}, content_type=J)
            t('foto já avaliada não se exclui', r.status_code == 400 and 'avaliada' in r.json()['erro'])
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'enviar', 'ambiente': 'ESTOQUE', 'fotos': [png('d.png')]})
            f3 = EvidenciaGuardiao.objects.filter(loja=loja_a, ambiente='ESTOQUE').values_list('id', flat=True).first()
            r = cb.post(f'{M}/guardiao/foto/', {'acao': 'excluir', 'foto': f3}, content_type=J)
            t('outra loja não exclui', r.status_code == 400 and 'outra loja' in r.json()['erro'])
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'excluir', 'foto': f3}, content_type=J)
            t('a loja exclui a foto pendente', r.status_code == 200 and not EvidenciaGuardiao.objects.filter(pk=f3).exists())

            r = ca.get(f'{M}/guardiao/destaque/')
            j = r.json()
            t('destaque do Ciclo 1: prêmios, bonificação e jornada de 4 meses', r.status_code == 200 and j['regras_novas']
              and [p['confiancas'] for p in j['premios']] == [300, 200, 100] and len(j['bonificacao']) == 3
              and j['jornada'] and len(j['jornada']['meses']) == 4 and j['fechamento'] is None, str(j)[:300])
            t('linhas com o % de aprovação do estoque (desempate)', all('aprovacao_txt' in l for l in j['linhas']))
            j = cg.get(f'{M}/guardiao/destaque/', {'pessoa': ana.id}).json()
            t('Gestor vê o fechamento, que só abre no mês seguinte', j['fechamento'] and j['fechamento']['pode_fechar'] is False
              and j['fechamento']['aberto'] is True and j['fechamento']['existe'] is False, str(j.get('fechamento')))
            r = cg.post(f'{M}/guardiao/fechamento/', {'acao': 'validar_dp', 'pessoa': ana.id}, content_type=J)
            t('validar o mês em andamento: 400', r.status_code == 400 and 'não terminou' in r.json()['erro'], r.content[:200])
            r = ca.post(f'{M}/guardiao/fechamento/', {'acao': 'validar_dp'}, content_type=J)
            t('Visualizador não fecha o mês', r.status_code == 400 and 'não está liberada' in r.json()['erro'], r.content[:200])

            # Mês homologado (gravado direto: o fechamento de verdade só abre no dia 1º do mês seguinte).
            inicio = timezone.localdate().replace(day=1)
            fech = FechamentoGuardiao.objects.create(competencia=inicio, dp_validado_por=gil, dp_validado_em=timezone.now(),
                                                     homologado_por=gil, homologado_em=timezone.now(),
                                                     linhas=[{'id': ana.id, 'nome': 'ZZ', 'loja': 'ZZ', 'total': 1.0,
                                                              'pilares': {}, 'aprovacao': None}])
            caches['default'].clear()
            j = ca.get(f'{M}/guardiao/').json()
            t('mês homologado: aviso com os pontos guardados', j['homologado'] and j['homologado_total']
              and j['homologado_difere'] is True, str({k: j.get(k) for k in ('homologado', 'homologado_total', 'homologado_difere')}))
            r = ca.post(f'{M}/guardiao/foto/', {'acao': 'enviar', 'ambiente': 'ESTOQUE', 'fotos': [png('e.png')]})
            t('mês homologado não recebe foto', r.status_code == 400 and 'homologado' in r.json()['erro'], r.content[:200])
            j = cg.get(f'{M}/guardiao/destaque/', {'pessoa': ana.id}).json()
            t('destaque homologado com o passo a passo feito', j['homologado'] and j['fechamento']['existe']
              and j['fechamento']['homologado_por'] and j['fechamento']['dp_validado_em'], str(j.get('fechamento')))
            r = cg.post(f'{M}/guardiao/fechamento/', {'acao': 'reabrir', 'pessoa': ana.id}, content_type=J)
            t('só o SUPERADMIN reabre', r.status_code == 400 and 'SUPERADMIN' in r.json()['erro'])
            AcessoRotinaAdm.objects.get_or_create(user=chefe, defaults={'papel': AcessoRotinaAdm.GESTOR})
            r = cchefe.post(f'{M}/guardiao/fechamento/', {'acao': 'reabrir', 'pessoa': ana.id}, content_type=J)
            t('SUPERADMIN reabre o mês', r.status_code == 200 and 'reaberto' in r.json()['mensagem']
              and not FechamentoGuardiao.objects.filter(pk=fech.pk).exists(), r.content[:200])

        print('\n== CHIPS E PELÍCULAS (Visão Guardião, 09/12/2026) ==')
        from rotina_adm.models import ItemConsultor
        r = ca.get(f'{M}/guardiao/chips/')
        j = r.json()
        t('aba Chips e Películas: a loja da pessoa e os consultores dela', r.status_code == 200
          and j['loja']['id'] == loja_a.id and j['pode_registrar'] is True
          and {ana.id, zeca.id} <= {x['id'] for x in j['consultores']} and j['totais']['total'] == 0, str(j)[:300])
        iccid = '8955' + '101234567890123'
        r = ca.post(f'{M}/guardiao/chips/entregar/', {'consultor': zeca.id, 'tipo': 'CHIP', 'codigos': iccid,
                                                       'data': timezone.localdate().isoformat()}, content_type=J)
        item = ItemConsultor.objects.filter(loja=loja_a, consultor=zeca).first()
        t('entregar chip pelo ICCID (view da web)', r.status_code == 200 and item is not None
          and item.situacao == 'COM_CONSULTOR', r.content[:200])
        r = ca.post(f'{M}/guardiao/chips/entregar/', {'consultor': zeca.id, 'tipo': 'CHIP', 'codigos': '123'}, content_type=J)
        t('código que não é ICCID: recusado com o motivo', r.status_code == 400 and 'não entraram' in r.json().get('erro', ''), r.content[:200])
        r = ca.post(f'{M}/guardiao/chips/entregar/', {'consultor': zeca.id, 'modo': 'quantidade', 'descricao': 'ZZ Película 3D',
                                                       'quantidade': 5}, content_type=J)
        t('película por quantidade', r.status_code == 200
          and ItemConsultor.objects.filter(loja=loja_a, descricao='ZZ Película 3D', quantidade=5).exists(), r.content[:200])
        j = ca.get(f'{M}/guardiao/chips/').json()
        t('totais e resumo por consultor', j['totais']['em_maos'] == 6 and j['resumo'][0]['consultor']['id'] == zeca.id
          and j['resumo'][0]['chips'] == 1 and j['resumo'][0]['peliculas'] == 5, (j.get('totais'), j.get('resumo')))
        r = ca.post(f'{M}/guardiao/chips/acao/', {'acao': 'transferir', 'itens': [item.id], 'para': ana.id}, content_type=J)
        item.refresh_from_db()
        t('transferir para outro consultor', r.status_code == 200 and item.consultor_id == ana.id, r.content[:200])
        r = ca.post(f'{M}/guardiao/chips/acao/', {'acao': 'devolver', 'itens': [item.id]}, content_type=J)
        item.refresh_from_db()
        t('devolver à loja', r.status_code == 200 and item.situacao == 'DEVOLVIDO', r.content[:200])
        r = ca.post(f'{M}/guardiao/chips/acao/', {'acao': 'tratar', 'itens': [item.id], 'resolucao': 'VENDIDO', 'observacao': 'x'},
                    content_type=J)
        t('tratar item que não está divergente: 400 da regra', r.status_code == 400, r.content[:200])
        j = cb.get(f'{M}/guardiao/chips/').json()
        t('outra loja não vê os itens da loja A', j['loja']['id'] == loja_b.id and j['totais']['total'] == 0, str(j)[:200])

        print('\n== ACESSOS ==')
        t('Visualizador não abre acessos', ca.get(f'{M}/acessos/').status_code == 403)
        t('Gestor não abre acessos', cg.get(f'{M}/acessos/').status_code == 403)
        r = cchefe.get(f'{M}/acessos/')
        j = r.json()
        t('SUPERADMIN vê os acessos', r.status_code == 200 and any(a['nome'] == 'ZZ Grupo Rotina App' for a in j['acessos'])
          and not any(u['id'] == ana.id for u in j['usuarios']), r.content[:200])
        r = cchefe.post(f'{M}/acessos/', {'acao': 'adicionar', 'alvo': f'u:{zeca.id}', 'papel': 'GESTOR'}, content_type=J)
        t('libera pessoa como Gestor (view da web)', r.status_code == 200 and r.json()['mensagem'] == 'Pessoa liberada.'
          and AcessoRotinaAdm.objects.get(user=zeca).papel == 'GESTOR')
        zeca = User.objects.get(pk=zeca.pk)
        t('quem foi liberado entra', cz.get(f'{M}/inicio/').status_code == 200)
        ac = AcessoRotinaAdm.objects.get(user=zeca)
        r = cchefe.post(f'{M}/acessos/', {'acao': 'papel', 'acesso': ac.id, 'papel': 'VISUALIZADOR'}, content_type=J)
        t('troca o papel', r.status_code == 200 and AcessoRotinaAdm.objects.get(pk=ac.id).papel == 'VISUALIZADOR')
        r = cchefe.post(f'{M}/acessos/', {'acao': 'link_grupo', 'link_grupo_whatsapp': 'http://x'}, content_type=J)
        t('link do grupo sem https: 400', r.status_code == 400)
        r = cchefe.post(f'{M}/acessos/', {'acao': 'remover', 'acesso': ac.id}, content_type=J)
        t('remove o acesso', r.status_code == 200 and not AcessoRotinaAdm.objects.filter(pk=ac.id).exists())
        t('nenhuma divergência ficou sem contagem', not DivergenciaLVUT.objects.filter(contagem__loja=loja_a,
                                                                                         resolvida_em__isnull=True).exists())
        t('nenhuma contagem aberta sobrou', not ContagemLVUT.objects.filter(loja=loja_a, status='ABERTA').exists())
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
