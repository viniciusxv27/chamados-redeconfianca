"""API do app — módulo Plano de Carreira (/api/mobile/v1/m/progresso/).

- Entrada: ``carreira.regras.pode_ver_modulo`` (SUPERADMIN sempre; o comercial só depois de liberado — nasce
  escondido). Tudo que muda passa pelas views do portal (liberar, trilhas, atualizar_resultado, pessoa_salvar,
  advertencia, decidir).
- D-1 (MySQL) e ponto (Tangerino) viram dublê; a releitura do comissionamento (thread) também; push mockado.
- Usuários "ZZ"; cache em LocMem (nunca o Redis do dev); tudo numa transação desfeita no fim.
"""
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-pg-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from api_mobile.modulos import progresso as mod  # noqa: E402
from carreira.models import Advertencia, ConfigCarreira, PedidoPromocao, PerfilCarreira  # noqa: E402
from core.models import Notification  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/progresso'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

consultores = set()
dubles = []
for alvo, kw in (('carreira.regras.erro_d1', {'return_value': (100, 2)}),
                 ('carreira.regras.absenteismo', {'return_value': {'pct': Decimal('1.0'), 'dias_sem_batida': 0,
                                                                   'minutos_atraso': 30}}),
                 ('carreira.resultado.atualizar_em_segundo_plano', {'return_value': True}),
                 ('quadro_hc.servicos.ids_por_funcao', {'side_effect': lambda *a, **k: set(consultores)}),
                 ('api_mobile.push._enfileirar', {'return_value': None})):
    p = mock.patch(alvo, **kw)
    dubles.append((p, p.start()))
m_resultado = dubles[2][1]

marcador = transaction.atomic()
marcador.__enter__()
try:
    # Nasce escondido: garante o estado inicial dentro da transação (o real não muda).
    config = ConfigCarreira.atual()
    config.liberado = False
    config.save()
    config.trilhas.clear()
    from django.core.cache import cache
    cache.clear()  # LocMem (conferido no topo)

    loja = Sector.objects.create(name='Loja ZZ Progresso App')
    escritorio = Sector.objects.create(name='ZZ Escritório Progresso App')

    def novo(apelido, hierarquia='PADRAO', setor=loja, admissao=None):
        return User.objects.create_user(
            username=f'zzpg.{apelido}', email=f'zzpg.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZPg{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia,
            admission_date=admissao)

    sa = novo('sa', 'SUPERADMIN', escritorio)
    cn = novo('cn', admissao=timezone.localdate() - timedelta(days=800))
    novato = novo('novato', admissao=timezone.localdate() - timedelta(days=60))
    fora = novo('fora', setor=escritorio)
    consultores.update({cn.pk, novato.pk})

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    c_sa, c_cn, c_nv, c_fo = (entrar(u) for u in (sa, cn, novato, fora))

    def post(c, url, corpo=None):
        return c.post(url, corpo or {}, content_type='application/json')

    def ve(c):
        return 'progresso' in {m['chave'] for m in c.get(f'{BASE}/modulos/').json()}

    print('== ENTRADA (nasce escondido) ==')
    t('rótulo "Plano de Carreira"', mod.MODULO['rotulo'] == 'Plano de Carreira')
    t('escondido: só o SUPERADMIN vê', ve(c_sa) and not ve(c_cn) and not ve(c_fo))
    t('escondido: consultor recebe 403', c_cn.get(f'{M}/').status_code == 403)
    t('consultor não libera (403)', post(c_cn, f'{M}/painel/liberar/', {'liberado': True}).status_code == 403)
    j = c_sa.get(f'{M}/').json()
    t('SUPERADMIN fora do comercial cai no painel (como na web)', j.get('modo') == 'painel', j)
    r = post(c_sa, f'{M}/painel/liberar/', {'liberado': True})
    t('SUPERADMIN libera pela view do portal', r.status_code == 200 and ConfigCarreira.atual().liberado
      and 'liberado' in r.json().get('mensagem', '').lower(), r.content[:200])
    t('liberado: o comercial vê; escritório não', ve(c_cn) and ve(c_nv) and not ve(c_fo))
    t('regra de entrada = pode_ver_modulo do portal', all(mod.pode_entrar(u) == (u is not fora) for u in (sa, cn, novato, fora)))

    print('\n== A JORNADA DO CONSULTOR ==')
    r = c_cn.get(f'{M}/')
    j = r.json()
    reqs = {x['chave']: x for x in j.get('requisitos', [])}
    t('jornada: 7 requisitos na ordem da web', r.status_code == 200 and j['modo'] == 'jornada'
      and list(reqs) == ['tempo', 'resultado', 'satisfacao', 'qualidade', 'assiduidade', 'conduta', 'formacao'], r.content[:300])
    t('tempo cumprido (admissão há 2 anos)', reqs['tempo']['situacao'] == 'ok' and reqs['tempo']['progresso_pct'] == 100)
    t('qualidade pelo D-1 (2% de erro) e assiduidade pelo ponto (1%)', reqs['qualidade']['situacao'] == 'ok'
      and '2 erro(s) em 100' in reqs['qualidade']['valor'] and reqs['assiduidade']['situacao'] == 'ok')
    t('resultado e satisfação aguardando lançamento', reqs['resultado']['situacao'] == 'aguardando'
      and reqs['satisfacao']['situacao'] == 'aguardando')
    t('formação sem trilhas: aguardando', reqs['formacao']['situacao'] == 'aguardando' and reqs['formacao']['trilhas'] == [])
    t('resumo: cumpridos, XP, nível Jr, sem certificado', j['cumpridos'] == 4 and j['total'] == 7 and j['xp_total'] == 1000
      and j['nivel'] == 'JR' and j['certificado'] is None and j['pedido'] is None and j['pessoa']['setor'] == loja.name, j)
    # b1ab67a3 (03/12/2026): o resumo do visual novo — 4 ok, 0 em andamento, 3 aguardando.
    t('resumo visual da jornada (ok / em andamento / aguardando)', j['resumo']['n_ok'] == 4 and j['resumo']['n_falta'] == 0
      and j['resumo']['n_aguardando'] == 3 and j['resumo']['mais_perto'] is None, j.get('resumo'))
    perfil = PerfilCarreira.objects.get(user=cn)
    t('o retrato fica guardado (o painel lê dele)', perfil.retrato.get('cumpridos') == 4 and perfil.retrato_em is not None)
    t('consultor não abre o painel nem a jornada de outro', c_cn.get(f'{M}/painel/').status_code == 403
      and c_cn.get(f'{M}/pessoa/{novato.pk}/').status_code == 403)

    print('\n== PAINEL DO SUPERADMIN ==')
    j = c_sa.get(f'{M}/painel/').json()
    pc = next((p for p in j['pessoas'] if p['id'] == cn.pk), None)
    t('painel traz o andamento do "Calcular todos" (08/12/2026)', set(j.get('calculo') or {}) == {'rodando', 'feitos', 'total'}
      and 'calculado_em' in j, j.get('calculo'))
    with mock.patch('carreira.retratos.calcular_em_segundo_plano', return_value=True) as calc:
        r = c_sa.post(f'{M}/painel/calcular/')
    t('"Calcular todos" dispara o cálculo (thread simulada)', r.status_code == 200 and calc.called and 'Calculando' in r.json()['mensagem'],
      r.content[:200])
    t('andamento do cálculo: só o SUPERADMIN', c_sa.get(f'{M}/painel/calcular/andamento/').status_code == 200
      and c_cn.get(f'{M}/painel/calcular/andamento/').status_code == 403 and c_cn.post(f'{M}/painel/calcular/').status_code == 403)
    t('painel: consultores do quadro com o último retrato', j['liberado'] is True and pc and pc['cumpridos'] == 4
      and pc['total'] == 7 and len(pc['requisitos']) == 7 and not any(p['id'] == fora.pk for p in j['pessoas']), j.get('pessoas'))
    t('painel: ordenado por cumpridos', [p['id'] for p in j['pessoas']][:1] == [cn.pk])
    v = j.get('visao') or {}
    t('painel: visão da equipe (grupo, o que falta, gargalos dos 7 requisitos)', pc.get('grupo') == 'caminho'
      and len(pc.get('faltando') or []) == 3 and pc.get('pct') == 57 and len(v.get('gargalos') or []) == 7
      and v['resumo']['calculados'] >= 1 and isinstance(v.get('perto_de_subir'), list), (pc, v.get('resumo')))
    r = post(c_sa, f'{M}/painel/resultado/')
    t('"Atualizar agora": a view do portal pede a releitura (dublê)', r.status_code == 200 and m_resultado.called
      and 'comissionamento' in r.json().get('mensagem', ''), r.content[:200])

    from knowledge_trails.models import KnowledgeTrail, TrailProgress
    trilha = KnowledgeTrail.objects.order_by('pk').first()
    if trilha is not None:
        r = post(c_sa, f'{M}/painel/trilhas/', {'trilhas': [trilha.pk]})
        t('trilhas da Formação pela view', r.status_code == 200 and list(ConfigCarreira.atual().trilhas.values_list('pk', flat=True)) == [trilha.pk])
        t('painel marca a trilha escolhida', any(x['id'] == trilha.pk and x['escolhida'] for x in c_sa.get(f'{M}/painel/').json()['trilhas']))
    else:
        t('trilhas: nenhuma no banco (pulado)', True)

    print('\n== A PESSOA PELO SUPERADMIN: LANÇAMENTOS ==')
    url = f'{M}/pessoa/{cn.pk}/'
    j = c_sa.get(url).json()
    t('jornada da pessoa com os lançamentos', j['pessoa']['id'] == cn.pk and j['lancamentos']['resultado_media'] is None
      and j['lancamentos']['admissao'] == cn.admission_date.isoformat() and j['advertencias'] == [] and j['pedidos'] == [])
    r = post(c_sa, url + 'salvar/', {'resultado_media': '104,5', 'resultado_referencia': 'jun–nov/26', 'satisfacao_nota': 4.6,
                                     'qualidade_manual': '', 'assiduidade_manual': None, 'ultima_promocao': ''})
    perfil.refresh_from_db()
    t('lança resultado e satisfação (formato brasileiro)', r.status_code == 200 and perfil.resultado_media == Decimal('104.5')
      and perfil.satisfacao_nota == Decimal('4.6') and perfil.resultado_referencia == 'jun–nov/26', r.content[:200])
    r = post(c_sa, url + 'salvar/', {'satisfacao_nota': '7'})
    perfil.refresh_from_db()
    t('nota fora de 0 a 5: 400 e nada muda', r.status_code == 400 and 'intervalo' in r.json().get('erro', '')
      and perfil.satisfacao_nota == Decimal('4.6') and perfil.resultado_media == Decimal('104.5'), r.content[:200])
    if trilha is not None:
        TrailProgress.objects.update_or_create(user=cn, trail=trilha, defaults={'status': 'completed'})
    j = c_cn.get(f'{M}/').json()
    if trilha is not None:
        pedido = PedidoPromocao.objects.filter(user=cn).first()
        t('7/7: vira pedido para o SUPERADMIN (com aviso) e o certificado aparece', j['concluiu'] and j['cumpridos'] == 7
          and j['novo_pedido'] and pedido and pedido.situacao == 'ANALISE' and j['certificado'] == '/progresso/certificado/'
          and Notification.objects.filter(user=sa, related_object_id=pedido.pk).exists(), j)
    else:
        pedido = PedidoPromocao.objects.create(user=cn, requisitos=[])
        t('pedido criado à mão (sem trilha no banco)', True)

    print('\n== ADVERTÊNCIA (view advertencia) ==')
    # 09/12/2026: a Conduta é medida pelo módulo /advertencias/; registrar aqui devolve o aviso e não grava.
    from advertencias.models import Advertencia as AdvModulo
    r = post(c_sa, url + 'advertencia/', {'data': (timezone.localdate() - timedelta(days=5)).isoformat(), 'motivo': 'ZZ atraso'})
    t('registrar pela carreira: 400 com o aviso e nada gravado', r.status_code == 400
      and 'Advertências' in r.json().get('erro', '') and not Advertencia.objects.filter(user=cn).exists(), r.content[:200])
    adv = AdvModulo.objects.create(colaborador=cn, status=AdvModulo.ASSINADA, motivo=AdvModulo.ATRASO,
                                   data_prevista=timezone.localdate() - timedelta(days=5))
    j = c_sa.get(url).json()
    reqs = {x['chave']: x for x in j['requisitos']}
    t('conduta cai para "falta" e a advertência do módulo aparece', reqs['conduta']['situacao'] == 'falta'
      and j['advertencias'][0]['motivo'] == 'Atraso' and j['advertencias'][0]['aplicada'] and len(j['pedidos']) == 1, j['advertencias'])
    adv.delete()

    print('\n== DECIDIR O PEDIDO (view decidir) ==')
    durl = f'{M}/pedido/{pedido.pk}/decidir/'
    t('consultor não decide: 403', post(c_cn, durl, {'decisao': 'PROMOVIDO'}).status_code == 403)
    r = post(c_sa, durl, {'decisao': 'NAO_AGORA', 'parecer': ''})
    pedido.refresh_from_db()
    t('"ainda não" sem parecer: 400 e continua em análise', r.status_code == 400 and 'parecer' in r.json().get('erro', '')
      and pedido.situacao == 'ANALISE', r.content[:200])
    r = post(c_sa, durl, {'decisao': 'XYZ'})
    t('decisão torta: 400', r.status_code == 400)
    j = c_sa.get(f'{M}/painel/').json()
    t('painel lista o pedido em análise com os requisitos', any(p['id'] == pedido.pk and p['pessoa_id'] == cn.pk for p in j['pedidos']))
    r = post(c_sa, durl, {'decisao': 'PROMOVIDO', 'parecer': 'Parabéns'})
    pedido.refresh_from_db()
    perfil.refresh_from_db()
    t('promove: Pleno, aviso ao consultor', r.status_code == 200 and pedido.situacao == 'PROMOVIDO' and perfil.nivel == 'PLENO'
      and Notification.objects.filter(user=cn, title__icontains='Pleno').exists(), r.content[:200])
    t('decidir de novo: 404 (já não está em análise)', post(c_sa, durl, {'decisao': 'PROMOVIDO'}).status_code == 404)
    j = c_cn.get(f'{M}/').json()
    t('consultor vê Pleno e o certificado', j['pleno'] and j['nivel_nome'] == 'Consultor Pleno'
      and j['certificado'] == '/progresso/certificado/' and j['pedido']['situacao'] == 'PROMOVIDO')
    t('pessoa que não existe: 404', c_sa.get(f'{M}/pessoa/999999999/').status_code == 404)

    print('\n== ESCONDER DE NOVO ==')
    r = post(c_sa, f'{M}/painel/liberar/', {'liberado': False})
    t('escondido: consultor perde o módulo', r.status_code == 200 and not ve(c_cn) and c_cn.get(f'{M}/').status_code == 403)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for p, _m in dubles:
        p.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
