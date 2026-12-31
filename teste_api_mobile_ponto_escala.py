"""API do app — a escala no Ponto (09–10/12/2026): regra única de acesso, quem só vê, GG/GO e alertas, grupos por
loja (carga e revezamento), pedidos ao DP, irregularidades/sinalizações, horário das lojas e acessos.

Endpoints em /api/mobile/v1/m/ponto/: escala/equipe/ (grade), escala/salvar/, escala/grupos/ (+ copiar),
escala/pedidos/, escala/irregularidades/, escala/sinalizacoes/<id>/corrigida/, escala/lojas/ (+ salvar) e
escala/acessos/. Gravações passam pelas views da web.

A Sólides é SEMPRE bloqueada (tangerino.client._request levanta erro): nada daqui fala com ela.
Cache LocMem; usuários "ZZ"; tudo numa transação desfeita.
"""
import os
import sys
from datetime import time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-pt-esc-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from tangerino import escala as esc  # noqa: E402
from tangerino.models import (AcessoEscala, ConfiguracaoTangerino, EscalaConfig, Escala, HorarioLoja,  # noqa: E402
                              ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa, PedidoEscalaDP, SinalizacaoEscala)
from users.models import Sector, User  # noqa: E402

BASE = '/api/mobile/v1'
M = f'{BASE}/m/ponto'
ok = fail = 0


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

SEMANA = esc.monday_of(timezone.localdate()) + timedelta(days=14)  # semana futura: nada real nela

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch('tangerino.client._request', side_effect=AssertionError('nada vai à Sólides de verdade')) as sol, \
            mock.patch('tangerino.middleware.decisao_da_jornada', return_value=None), \
            mock.patch('api_mobile.modulos.bloqueio_do_usuario', return_value=None), \
            mock.patch('api_mobile.modulos.ponto_comum.bloqueio_do_usuario', return_value=None), \
            mock.patch('api_mobile.push._enfileirar'):
        A = Sector.objects.create(name='Loja ZZ Escala App A')
        B = Sector.objects.create(name='Loja ZZ Escala App B')
        setor_dp = Sector.objects.create(name='ZZ Escala App DP')
        cfg = ConfiguracaoTangerino.get()
        cfg.ajustes_setor = setor_dp
        cfg.escala_solides_ativo = False
        cfg.save()
        gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')

        def novo(apelido, hierarquia='PADRAO', setor=A, cargo=''):
            return User.objects.create_user(
                username=f'zzpesc.{apelido}', email=f'zzpesc.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZPEsc{apelido.title()}', last_name='Teste', hierarchy=hierarquia, sector=setor,
                job_title=cargo)

        sa = novo('sa', 'SUPERADMIN', setor_dp)
        gerente = novo('gerente', cargo='GERENTE DE LOJA')
        gerente.communication_groups.add(gerentes)
        go = novo('go', cargo='GERENTE OPERACIONAL')
        ana, beto = novo('ana', cargo='CONSULTOR'), novo('beto', cargo='CONSULTOR')
        so_ve = novo('sove', setor=B)
        dp = novo('dp', setor=setor_dp)
        fora = novo('fora', setor=B)
        acesso = AcessoEscala.objects.create(user=so_ve, permissoes=['semana.ver'], alcance=AcessoEscala.LOJAS)
        acesso.lojas.set([A])

        # Grupo de 42h da loja A com a Ana (seg–sex 08–12/13–17, sáb 08–10, dom folga).
        g = ModeloEscala.objects.create(nome='ZZ Abertura', setor=A, cor='#123456')
        for d in range(5):
            ModeloEscalaDia.objects.create(modelo=g, dia_semana=d, entrada1=time(8), saida1=time(12),
                                           entrada2=time(13), saida2=time(17))
        ModeloEscalaDia.objects.create(modelo=g, dia_semana=5, entrada1=time(8), saida1=time(10))
        ModeloEscalaDia.objects.create(modelo=g, dia_semana=6, folga=True)
        ModeloEscalaPessoa.objects.create(colaborador=ana, modelo=g)

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        c_sa, c_ge, c_sv, c_dp, c_fo = (entrar(u) for u in (sa, gerente, so_ve, dp, fora))

        def post(c, url, corpo=None):
            return c.post(url, corpo or {}, content_type='application/json')

        print('== PAPÉIS (regra única) ==')
        p = c_ge.get(f'{M}/gestao/').json()
        # Desde 11/12/2026 o gerente vê os grupos da loja dele (editar, só o que o grupo liberar).
        t('gerente: vê e edita a semana, vê os grupos; sem pedidos/acessos', p['escala_equipe'] and p['escala_edita']
          and p['escala_grupos'] and not p['escala_pedidos'] and not p['escala_acessos'], p)
        p = c_sv.get(f'{M}/gestao/').json()
        t('liberação "ver": vê a grade, não edita', p['escala_equipe'] and not p['escala_edita'], p)
        p = c_dp.get(f'{M}/gestao/').json()
        t('DP: grupos, pedidos, irregularidades e lojas', p['escala_grupos'] and p['escala_pedidos']
          and p['escala_irregularidades'] and p['escala_lojas'] and not p['escala_acessos'], p)
        t('SUPERADMIN: acessos', c_sa.get(f'{M}/gestao/').json()['escala_acessos'])
        t('quem não tem nada: sem escala', not c_fo.get(f'{M}/gestao/').json()['escala_equipe'])

        print('\n== GRADE DA SEMANA ==')
        r = c_ge.get(f'{M}/escala/equipe/', {'inicio': SEMANA.isoformat(), 'setor': A.pk})
        j = r.json()
        linhas = {l['colaborador']['id']: l for l in j.get('linhas', [])}
        t('gerente vê a loja e edita', r.status_code == 200 and j['pode_editar'] and ana.pk in linhas
          and linhas[ana.pk]['editavel'], r.content[:300])
        la = linhas.get(ana.pk, {})
        t('a Ana vem do grupo (cor, nome, meta 42h)', la.get('do_grupo') and la.get('grupo') == 'ZZ Abertura'
          and la.get('cor') == '#123456' and la.get('horas_meta') == 42.0, la)
        t('GG e GO entram na grade com o papel', linhas.get(gerente.pk, {}).get('papel') == 'GG'
          and linhas.get(go.pk, {}).get('papel') == 'GO', {k: v.get('papel') for k, v in linhas.items()})
        t('alertas da semana com resumo e tipos', isinstance(j['alertas'], list) and 'total' in j['alertas_resumo']
          and 'carga' in j['alertas_tipos'])
        t('Beto sem escala: semana vazia não alerta carga', not any(a['tipo'] == 'carga' for a in linhas.get(beto.pk, {}).get('alertas', [])))
        r = c_sv.get(f'{M}/escala/equipe/', {'inicio': SEMANA.isoformat()})
        j = r.json()
        t('quem só vê: grade da loja liberada, sem editar', r.status_code == 200 and not j['pode_editar']
          and j['linhas'] and not any(l['editavel'] for l in j['linhas']), r.content[:300])
        t('fora da escala: 403', c_fo.get(f'{M}/escala/equipe/').status_code == 403)

        dias = [{'data': (SEMANA + timedelta(days=i)).isoformat(), 'tipo': 'TRABALHO', 'entrada': '09:00',
                 'saida_almoco': '12:00', 'volta_almoco': '13:00', 'saida': '18:00'} for i in range(5)]
        dias += [{'data': (SEMANA + timedelta(days=5)).isoformat(), 'tipo': 'FOLGA'},
                 {'data': (SEMANA + timedelta(days=6)).isoformat(), 'tipo': 'FOLGA'}]
        r = post(c_sv, f'{M}/escala/salvar/', {'inicio': SEMANA.isoformat(), 'colaborador': ana.pk, 'dias': dias})
        t('quem só vê não salva (403)', r.status_code == 403)
        r = post(c_ge, f'{M}/escala/salvar/', {'inicio': SEMANA.isoformat(), 'colaborador': ana.pk, 'dias': dias})
        esc_ana = Escala.objects.filter(colaborador=ana, semana_inicio=SEMANA).first()
        t('gerente salva pela view da web', r.status_code == 200 and esc_ana and esc_ana.dias.count() == 7, r.content[:300])
        ped = PedidoEscalaDP.objects.filter(colaborador=ana, semana_inicio=SEMANA).first()
        t('diferente do grupo: vira pedido ao DP (avisado na resposta)', ped and ped.status == PedidoEscalaDP.PENDENTE
          and 'Departamento Pessoal' in r.json()['mensagem'], r.json())
        j = c_ge.get(f'{M}/escala/equipe/', {'inicio': SEMANA.isoformat(), 'setor': A.pk}).json()
        t('a grade conta o pedido da semana', j['pedidos_dp_semana'] == 1)
        la = next(l for l in j['linhas'] if l['colaborador']['id'] == ana.pk)
        t('40h salvas contra a meta de 42h: alerta de carga na linha', not la['do_grupo'] and la['horas'] == 40.0
          and any(a['tipo'] == 'carga' and 'abaixo' in a['texto'] for a in la['alertas']), la['alertas'])

        av = Escala.objects.create(nome_avulso='ZZ Sem Cadastro', setor=A, semana_inicio=SEMANA, criado_por=gerente)
        r = post(c_ge, f'{M}/escala/salvar/', {'inicio': SEMANA.isoformat(), 'avulsa': av.pk, 'dias': dias[:1]})
        t('pessoa sem cadastro: os dias se editam no app', r.status_code == 200 and av.dias.count() == 1, r.content[:300])

        print('\n== GRUPOS DE ESCALA POR LOJA ==')
        t('gerente vê os grupos da loja dele no app', c_ge.get(f'{M}/escala/grupos/').status_code == 200)
        j = c_dp.get(f'{M}/escala/grupos/', {'loja': A.pk}).json()
        cart = next((x for x in j['grupos'] if x['id'] == g.pk), None)
        t('DP vê o cartão do grupo: carga, 7 dias, pessoas e checklist', cart and cart['horas_semana'] == 42.0
          and len(cart['dias']) == 7 and cart['dias'][6]['folga'] and cart['pessoas'][0]['id'] == ana.pk
          and cart['pronto'] == 2 and cart['pode_editar'], cart)
        t('placar e equipe da loja (quem falta no grupo)', j['placar']['grupos'] >= 1 and j['equipe']['total'] >= 3
          and j['equipe']['em_grupo'] == 1, j.get('equipe'))
        ModeloEscala.objects.filter(pk=g.pk).update(semanas=2)
        j = c_dp.get(f'{M}/escala/grupos/', {'loja': A.pk}).json()
        cart = next(x for x in j['grupos'] if x['id'] == g.pk)
        t('revezamento: uma linha por semana com a carga', len(cart['semanas']) == 2 and cart['semanas'][0]['horas'] == 42.0)
        ModeloEscala.objects.filter(pk=g.pk).update(semanas=1)
        r = post(c_dp, f'{M}/escala/grupos/{g.pk}/copiar/', {'lojas': [B.pk]})
        copia = ModeloEscala.objects.filter(setor=B, nome='ZZ Abertura').first()
        t('copiar para lojas (sem as pessoas)', r.status_code == 200 and copia and not copia.pessoas.exists()
          and copia.dias.count() == 7, r.content[:300])
        r = post(c_dp, f'{M}/escala/grupos/{g.pk}/copiar/', {'lojas': [B.pk]})
        t('loja que já tem o nome é pulada', r.status_code == 200 and ModeloEscala.objects.filter(setor=B, nome='ZZ Abertura').count() == 1)

        print('\n== CALENDÁRIO, CARGA, MONTAR, APROVAÇÃO E LOJA QUE SAI (14/12/2026) ==')
        from tangerino import aprovacao_escala, modelos_escala
        cargas = {A.pk: (42, 'RJ'), B.pk: (40, 'ES')}
        with mock.patch.object(modelos_escala, 'carga_exigida', side_effect=lambda s: cargas.get(getattr(s, 'pk', None), (None, ''))):
            j = c_dp.get(f'{M}/escala/grupos/', {'loja': A.pk}).json()
            cal = next(x for x in j['calendario'] if x['id'] == g.pk)
            gente = {p['n']: p['s'] for p in cal['gente']}
            semana_ana = next(iter(gente.values()), {}).get(SEMANA.isoformat())
            t('calendário: a semana salva da Ana vence o horário do grupo', semana_ana and semana_ana[0]['t'][0][0] == 540
              and semana_ana[5] == 0 and cal['dias']['1']['0']['t'][0][0] == 480, semana_ana)
            t('traz os feriados do estado, o limite e as lojas', any(f['d'].endswith('-12-25') for f in j['feriados'])
              and j['desde'] < j['hoje'] and not j['so_meu'] and j['sem_escala'] is None)
            cart = next(x for x in j['grupos'] if x['id'] == g.pk)
            t('carga exigida certa (42h RJ) e aguardando a Diretoria', cart['exigida'] == 42 and cart['uf'] == 'RJ'
              and cart['erros_carga'] == [] and cart['aprovacao'] == 'PENDENTE', cart)
            jb = c_dp.get(f'{M}/escala/grupos/', {'loja': B.pk}).json()
            t('o mesmo grupo na loja de 40h: diz o que sobra', any(x['erros_carga'] for x in jb['grupos']), jb['grupos'])
            j = c_dp.get(f'{M}/escala/grupos/').json()
            t('rede: as lojas sem escala', j['sem_escala'] and j['sem_escala']['total'] >= 2 and 'sem' in j['sem_escala'])

            c_ana = entrar(ana)
            j = c_ana.get(f'{M}/escala/grupos/', {'loja': B.pk}).json()
            t('consultora vê só o grupo dela, sem editar', j['so_meu'] and [x['id'] for x in j['grupos']] == [g.pk]
              and not j['pode_criar'] and not j['grupos'][0]['pode_editar'] and j['equipe'] is None, j.get('so_meu'))
            t('e o atalho aparece para ela', c_ana.get(f'{M}/gestao/').json()['escala_grupos'])
            t('quem não tem grupo nem acesso: 403', c_fo.get(f'{M}/escala/grupos/').status_code == 403)

            # Carga exata ao salvar: 40h na loja de 42h não entra; sem nada salvo, é erro com o motivo.
            r = post(c_ge, f'{M}/escala/salvar/', {'inicio': SEMANA.isoformat(), 'colaborador': beto.pk, 'dias': dias})
            t('fora da carga da loja não salva e diz quanto', r.status_code == 400 and 'carga' in r.json()['erro']
              and not Escala.objects.filter(colaborador=beto).exists(), r.content[:300])
            certos = [dict(d) for d in dias]
            certos[5] = {'data': dias[5]['data'], 'tipo': 'TRABALHO', 'entrada': '09:00', 'saida': '11:00'}
            r = post(c_ge, f'{M}/escala/salvar/', {'inicio': SEMANA.isoformat(), 'colaborador': beto.pk, 'dias': certos})
            t('com 42h salva', r.status_code == 200 and Escala.objects.filter(colaborador=beto).exists(), r.content[:300])
            j = c_ge.get(f'{M}/escala/equipe/', {'inicio': SEMANA.isoformat(), 'setor': A.pk}).json()
            lb = next(l for l in j['linhas'] if l['colaborador']['id'] == beto.pk)
            lg = next(l for l in j['linhas'] if l['colaborador']['id'] == ana.pk)
            t('a grade traz a carga da loja', lb['carga']['horas'] == 42 and not lb['fora'] and lg['fora'], (lb['carga'], lg['fora']))

            t('gerente não monta os grupos', post(c_ge, f'{M}/escala/grupos/montar/', {'loja': A.pk}).status_code == 400)
            j = c_dp.get(f'{M}/escala/grupos/', {'loja': A.pk}).json()
            t('o Beto aparece em "Sem grupo" e o DP pode montar', j['equipe']['pode_montar']
              and any(x.get('sem_grupo') for x in j['calendario']), j['equipe'])
            r = post(c_dp, f'{M}/escala/grupos/montar/', {'loja': A.pk})
            do_beto = ModeloEscalaPessoa.objects.filter(colaborador=beto).select_related('modelo').first()
            t('montar pela escala da semana põe o Beto em grupo', r.status_code == 200 and do_beto
              and do_beto.modelo.setor_id == A.pk and do_beto.modelo.aprovacao == 'PENDENTE', r.content[:300])
            r = post(c_dp, f'{M}/escala/grupos/{g.pk}/copiar/', {'lojas': [B.pk, setor_dp.pk]})
            t('copiar: quem já tem o nome fica, e a resposta diz', r.status_code == 200 and r.json()['mensagem'], r.content[:300])

            t('aprovação não existe para quem não é da Diretoria', c_sa.get(f'{M}/escala/grupos/aprovacao/').status_code == 404)
            with mock.patch.object(aprovacao_escala, 'SETOR_DIRETORIA_ID', setor_dp.pk):
                j = c_dp.get(f'{M}/gestao/').json()
                t('Diretoria: atalho com o número', j['escala_aprovacao'] and j['escala_para_aprovar'] >= 2, j)
                j = c_dp.get(f'{M}/escala/grupos/aprovacao/').json()
                x = next(i for i in j['pendentes'] if i['id'] == g.pk)
                t('lista o pendente com as semanas e a carga', x['semanas'][0]['horas'] == 42.0 and x['exigida'] == 42
                  and x['n_pessoas'] == 1, x)
                r = post(c_dp, f'{M}/escala/grupos/aprovacao/', {'acao': 'recusar', 'grupo': g.pk, 'motivo': ''})
                t('recusar sem motivo: 400', r.status_code == 400 and 'motivo' in r.json()['erro'])
                r = post(c_dp, f'{M}/escala/grupos/aprovacao/', {'acao': 'recusar', 'grupo': g.pk, 'motivo': 'ZZ sábado curto'})
                g.refresh_from_db()
                t('recusa com o motivo', r.status_code == 200 and g.aprovacao == 'RECUSADA' and g.aprovacao_motivo == 'ZZ sábado curto')
                t('a recusa aparece nos decididos', any(i['id'] == g.pk and i['motivo'] for i in
                  c_dp.get(f'{M}/escala/grupos/aprovacao/').json()['decididos']))
                r = post(c_dp, f'{M}/escala/grupos/aprovacao/', {'acao': 'aprovar_marcados', 'marcados': [do_beto.modelo_id]})
                do_beto.modelo.refresh_from_db()
                t('aprovar marcados', r.status_code == 200 and do_beto.modelo.aprovacao == 'APROVADA', r.content[:200])

        t('só o SUPERADMIN tira a loja da escala', post(c_dp, f'{M}/escala/lojas/{B.pk}/fechada/', {'fechar': True}).status_code == 404)
        r = post(c_sa, f'{M}/escala/lojas/{B.pk}/fechada/', {'fechar': True})
        t('loja com grupo ativo não sai', r.status_code == 400 and 'ativo' in r.json()['erro'], r.content[:200])
        ModeloEscala.objects.filter(setor=B).update(inativo=True)
        r = post(c_sa, f'{M}/escala/lojas/{B.pk}/fechada/', {'fechar': True})
        j = c_sa.get(f'{M}/escala/grupos/').json()
        t('sem grupo ativo, sai da escala', r.status_code == 200 and any(x['id'] == B.pk for x in j['fechadas'])
          and not any(x['id'] == B.pk for x in j['lojas_copiar'])
          and not any(l['id'] == B.pk for l in c_dp.get(f'{M}/escala/lojas/').json()['lojas']))
        r = post(c_sa, f'{M}/escala/lojas/{B.pk}/fechada/', {'fechar': False})
        t('e volta', r.status_code == 200 and not any(x['id'] == B.pk for x in c_sa.get(f'{M}/escala/grupos/').json()['fechadas']))

        print('\n== PEDIDOS AO DP ==')
        t('gerente não vê os pedidos (403)', c_ge.get(f'{M}/escala/pedidos/').status_code == 403)
        j = c_dp.get(f'{M}/escala/pedidos/').json()
        item = next((x for x in j['pedidos'] if x['id'] == ped.pk), None)
        t('DP vê o pedido com as diferenças', item and item['diferencas'] and item['pode_tratar'] and j['pode_tratar'], item)
        r = post(c_dp, f'{M}/escala/pedidos/', {'pedido': ped.pk, 'acao': 'feito', 'observacao': 'ZZ ok'})
        ped.refresh_from_db()
        t('marca "Ajustado na Sólides" (sem chamar a Sólides)', r.status_code == 200 and ped.status == PedidoEscalaDP.FEITO
          and ped.atendido_por == dp and sol.call_count == 0, r.content[:200])
        r = post(c_dp, f'{M}/escala/pedidos/', {'pedido': ped.pk, 'acao': 'reabrir'})
        ped.refresh_from_db()
        t('reabre', ped.status == PedidoEscalaDP.PENDENTE)

        print('\n== IRREGULARIDADES E SINALIZAÇÃO ==')
        t('gerente não abre o painel do DP (403)', c_ge.get(f'{M}/escala/irregularidades/').status_code == 403)
        j = c_dp.get(f'{M}/escala/irregularidades/', {'inicio': SEMANA.isoformat()}).json()
        la = next((x for x in j['lojas'] if x['id'] == A.pk), None)
        t('DP vê a loja A com alertas e a sugestão', la and la['total'] >= 1 and la['pode_sinalizar'] and la['sugestao'], la)
        r = post(c_dp, f'{M}/escala/irregularidades/', {'inicio': SEMANA.isoformat(), 'setor': A.pk, 'texto': 'ZZ corrigir o Beto'})
        s = SinalizacaoEscala.objects.filter(setor=A, semana_inicio=SEMANA).first()
        t('sinaliza a loja', r.status_code == 200 and s and s.texto == 'ZZ corrigir o Beto', r.content[:200])
        r = post(c_dp, f'{M}/escala/irregularidades/', {'inicio': SEMANA.isoformat(), 'setor': A.pk, 'texto': ''})
        t('sem texto: 400', r.status_code == 400)
        j = c_ge.get(f'{M}/escala/equipe/', {'inicio': SEMANA.isoformat(), 'setor': A.pk}).json()
        sx = next((x for x in j['sinalizacoes'] if x['id'] == s.pk), None)
        t('a loja vê a sinalização no topo da grade', sx and sx['pode_corrigir'])
        t('quem só vê não marca "Já corrigi"', post(c_sv, f'{M}/escala/sinalizacoes/{s.pk}/corrigida/').status_code == 400)
        r = post(c_ge, f'{M}/escala/sinalizacoes/{s.pk}/corrigida/')
        s.refresh_from_db()
        t('gerente marca "Já corrigi"', r.status_code == 200 and s.corrigida_por == gerente, r.content[:200])

        print('\n== HORÁRIO DAS LOJAS ==')
        dias_loja = [{'i': i, 'abre': '10:00', 'fecha': '22:00'} for i in range(6)] + [{'i': 6, 'fechada': True}]
        t('gerente sem grupos não edita horário', post(c_ge, f'{M}/escala/lojas/{A.pk}/', {'tipo': 'SHOPPING', 'dias': dias_loja}).status_code in (400, 403))
        r = post(c_dp, f'{M}/escala/lojas/{A.pk}/', {'tipo': 'SHOPPING', 'dias': dias_loja})
        hl = HorarioLoja.objects.filter(setor=A).first()
        t('DP salva o horário (shopping, domingo fechado)', r.status_code == 200 and hl and hl.tipo == 'SHOPPING'
          and hl.dias.get(dia_semana=6).fechada, r.content[:200])
        r = post(c_dp, f'{M}/escala/lojas/{A.pk}/', {'tipo': 'RUA', 'dias': [{'i': 0, 'abre': '18:00', 'fecha': '08:00'}]})
        t('fechar antes de abrir: 400 com a mensagem da web', r.status_code == 400 and 'abrir antes' in r.json()['erro'])
        j = c_dp.get(f'{M}/escala/lojas/').json()
        x = next((l for l in j['lojas'] if l['id'] == A.pk), None)
        t('lista mostra o horário da loja', x and x['tipo'] == 'SHOPPING' and x['dias'][0]['abre'] == '10:00'
          and x['dias'][6]['fechada'] and x['pode_editar'])

        print('\n== ACESSOS (só o SUPERADMIN) ==')
        t('DP não abre os acessos (403)', c_dp.get(f'{M}/escala/acessos/').status_code == 403)
        j = c_sa.get(f'{M}/escala/acessos/').json()
        t('SUPERADMIN vê liberações e automáticos', any(l['user']['id'] == so_ve.pk for l in j['liberacoes'])
          and any(g['nome'] == gerente.get_full_name() for g in j['automaticos']['gerentes'])
          and j['automaticos']['setor_dp'] == setor_dp.name and len(j['areas']) == 4, j.get('automaticos'))
        r = post(c_sa, f'{M}/escala/acessos/', {'acao': 'salvar', 'user': fora.pk, 'permissoes': ['grupos.ver', 'xx.yy'],
                                               'alcance': 'LOJAS', 'lojas': [B.pk], 'observacao': 'ZZ'})
        ac = AcessoEscala.objects.filter(user=fora).first()
        t('salva liberação (só as chaves válidas)', r.status_code == 200 and ac and ac.permissoes == ['grupos.ver']
          and list(ac.lojas.values_list('pk', flat=True)) == [B.pk], r.content[:200])
        t('liberado passa a ver os grupos da loja B', entrar(fora).get(f'{M}/escala/grupos/').status_code == 200)
        r = post(c_sa, f'{M}/escala/acessos/', {'acao': 'salvar', 'user': fora.pk, 'permissoes': ['grupos.ver'], 'alcance': 'LOJAS'})
        t('lojas sem loja marcada: 400', r.status_code == 400)
        r = post(c_sa, f'{M}/escala/acessos/', {'acao': 'padrao', 'horas_padrao': 40})
        t('carga padrão', r.status_code == 200 and EscalaConfig.get().horas_padrao == 40)
        r = post(c_sa, f'{M}/escala/acessos/', {'acao': 'remover', 'user': fora.pk})
        t('remove a liberação', r.status_code == 200 and not AcessoEscala.objects.filter(user=fora).exists())

        print('\n== EXCLUIR O GRUPO ==')
        gx = ModeloEscala.objects.create(nome='ZZ Excluir', setor=B)
        r = post(entrar(fora), f'{M}/escala/grupos/{gx.pk}/excluir/', {})
        t('sem acesso não exclui', r.status_code >= 400 and ModeloEscala.objects.filter(pk=gx.pk).exists(), r.status_code)
        r = post(c_sa, f'{M}/escala/grupos/{gx.pk}/excluir/', {})
        t('exclui e devolve a mensagem', r.status_code == 200 and 'excluído' in r.json()['mensagem']
          and not ModeloEscala.objects.filter(pk=gx.pk).exists(), r.content[:200])

        print('\n== NADA FOI PARA A SÓLIDES ==')
        t('nenhuma chamada à Sólides', sol.call_count == 0, sol.call_args_list)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
