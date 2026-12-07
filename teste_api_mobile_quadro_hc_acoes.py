"""API do app — Quadro de HC: as ações da web (api_mobile/modulos/quadro_hc_acoes.py).

Movimentações (simular, aplicar hoje, agendar, aplicar agendada, cancelar → Solicitação no /acess),
observação, vagas, meta proporcional, carteiras, acessos (só SUPERADMIN), importar a planilha
(prévia por loja, aplicar só o marcado) e exportar .xlsx por link assinado.

Cache em LocMem, storage em memória, push/WhatsApp/e-mail/aviso trocados por dublê; tudo numa
transação desfeita no fim (nada fica no banco).
"""
import io
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-hcacoes-{n}'} for n in _cfg.CACHES}
_cfg.STORAGES = {**getattr(_cfg, 'STORAGES', {}), 'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'}}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from acess.models import Solicitacao  # noqa: E402
from quadro_hc import servicos  # noqa: E402
from quadro_hc.models import AcessoQuadroHC, Carteira, MetaProporcional, MovimentacaoHC, ObservacaoHC, VagaHC  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/quadro_hc'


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

CAB = ',Cargo,Nome,CIDADE ONDE RESIDE,Login,Nascimento,Contratação,Experiência 1º Janela,Experiência 2º Janela,OBS,NÚMERO DO COLABORADOR'
PLANILHA = '\n'.join([
    'j,,,,,,,,,,',
    ',ZZ HCAPP ALFA - ES,,,,,,,,,',
    CAB,
    ',Consultor(a),ZZHCAPP CIDADE NOVA,JACARAIPE - SERRA,,,,,,,',
    ',Consultor(a),ZZHCAPP VEM DA BETA,,,,,,,,',
    ',Consultor(a),VAGA EM ABERTO,,,,,,,,',
]) + '\n'

hoje = timezone.localdate()
dubles = [mock.patch('api_mobile.push._enfileirar'),
          mock.patch('core.zapi.send_whatsapp_message', return_value=(False, 'teste')),
          mock.patch('users.resend_email.enviar', return_value=False),
          mock.patch('notifications.push_utils.send_push_notification_to_user', return_value={}),
          mock.patch('quadro_hc.servicos._avisar', return_value=True)]
for d in dubles:
    d.start()

marcador = transaction.atomic()
marcador.__enter__()
try:
    loja_a = Sector.objects.create(name='Loja ZZ Hcapp Alfa')
    loja_b = Sector.objects.create(name='Loja ZZ Hcapp Beta')
    escritorio = Sector.objects.create(name='ZZ Escritorio Hcapp')

    def novo(apelido, setor=escritorio, hierarquia='PADRAO', **kw):
        u = User.objects.create_user(
            username=f'zzhca.{apelido}', email=f'zzhca.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZHCAPP', last_name=apelido.upper(), sector=setor, hierarchy=hierarquia, **kw)
        if setor:
            u.sectors.add(setor)
        return u

    chefe = novo('chefe', hierarquia='SUPERADMIN')
    vendo = novo('ver')
    gestor = novo('gerenciar')
    padrao = novo('padrao')
    AcessoQuadroHC.objects.create(user=vendo, papel=AcessoQuadroHC.VER, liberado_por=chefe)
    AcessoQuadroHC.objects.create(user=gestor, papel=AcessoQuadroHC.GERENCIAR, liberado_por=chefe)
    gerente_a = novo('gerente', loja_a, job_title='GERENTE DE LOJA')
    cons1 = novo('mover', loja_a, job_title='CONSULTOR DE VENDAS')
    cons2 = novo('agendar', loja_a, job_title='CONSULTOR DE VENDAS')
    cons3 = novo('cidade nova', loja_a, job_title='CONSULTOR DE VENDAS', city='VITORIA')
    cons4 = novo('vem da beta', loja_b, job_title='CONSULTOR DE VENDAS')

    def entrar(user):
        r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'android',
                                                   'dispositivo': 'ZZ Pixel'}, content_type='application/json')
        assert r.status_code == 200, r.content[:300]
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

    cc, cv, cg, cp = entrar(chefe), entrar(vendo), entrar(gestor), entrar(padrao)

    def post(cli, rota, corpo=None):
        return cli.post(f'{M}/{rota}', corpo or {}, content_type='application/json')

    print('== ACESSO ==')
    for rota in ('movimentacoes/', 'movimentacoes/opcoes/', 'carteiras/', 'acessos/', 'exportar/'):
        r = cp.get(f'{M}/{rota}')
        t(f'PADRÃO sem acesso: GET /{rota} = 403', r.status_code == 403, r.status_code)
    for rota in ('movimentacoes/simular/', 'movimentacoes/nova/', 'observacao/', 'vagas/', 'meta/', 'carteiras/salvar/', 'importar/'):
        r = post(cp, rota, {'colaborador': cons1.pk})
        t(f'PADRÃO sem acesso: POST /{rota} = 403', r.status_code == 403, r.status_code)
    for rota in ('movimentacoes/', 'movimentacoes/opcoes/', 'carteiras/', 'exportar/'):
        r = cv.get(f'{M}/{rota}')
        t(f'Ver: GET /{rota} = 200', r.status_code == 200, r.status_code)
    antes = MovimentacaoHC.objects.count()
    for rota, corpo in [('movimentacoes/simular/', {'colaborador': cons1.pk, 'novo_setor': loja_b.pk}),
                        ('movimentacoes/nova/', {'colaborador': cons1.pk, 'novo_setor': loja_b.pk}),
                        ('observacao/', {'colaborador': cons1.pk, 'texto': 'x'}),
                        ('vagas/', {'setor': loja_a.pk, 'cargo': 'CONSULTOR'}),
                        ('meta/', {'colaborador': cons1.pk, 'percentual': 80}),
                        ('carteiras/salvar/', {'nome': 'ZZ x'}),
                        ('importar/', {'link': 'https://docs.google.com/spreadsheets/d/zz/edit'})]:
        r = post(cv, rota, corpo)
        t(f'Ver: POST /{rota} = 403 com a frase da web', r.status_code == 403
          and r.json().get('erro') == 'Seu acesso ao Quadro de HC é só para ver.', (r.status_code, r.content[:120]))
    t('Ver: nada gravado', MovimentacaoHC.objects.count() == antes and not ObservacaoHC.objects.filter(colaborador=cons1).exists())
    r = cv.get(f'{M}/acessos/')
    t('Ver (não SUPERADMIN): GET /acessos/ = 403', r.status_code == 403, r.status_code)
    r = cg.get(f'{M}/acessos/')
    t('Gerenciar (não SUPERADMIN): GET /acessos/ = 403', r.status_code == 403, r.status_code)

    print('\n== OPÇÕES DA MOVIMENTAÇÃO ==')
    r = cg.get(f'{M}/movimentacoes/opcoes/')
    d = r.json()
    ids = {p['id'] for p in d['pessoas']}
    t('pessoas do quadro (as da loja)', {cons1.pk, cons2.pk, gerente_a.pk} <= ids)
    t('setores e cargos', any(s['id'] == loja_b.pk for s in d['setores']) and 'CONSULTOR DE VENDAS' in d['cargos'])

    print('\n== SIMULAR (nada gravado) ==')
    antes = MovimentacaoHC.objects.count()
    r = post(cg, 'movimentacoes/simular/', {'colaborador': cons1.pk, 'novo_setor': loja_b.pk, 'data': hoje.isoformat()})
    d = r.json()
    t('simular = 200', r.status_code == 200, r.content[:200])
    t('mudança de loja no antes × depois', any(m['campo'] == 'Loja' and m['depois'] == loja_b.name for m in d.get('mudancas', [])), d)
    t('aplicar agora (não agenda)', d.get('agendar') is False)
    t('impacto nas duas lojas', {i['loja'] for i in d.get('impacto', [])} == {loja_a.name, loja_b.name}, d.get('impacto'))
    t('simular não grava movimentação', MovimentacaoHC.objects.count() == antes)
    r = post(cg, 'movimentacoes/simular/', {'colaborador': cons1.pk})
    t('nada muda → 400 com a frase de servicos.ler_movimentacao', r.status_code == 400 and 'Nada muda' in r.json().get('erro', ''), r.content[:200])
    r = post(cg, 'movimentacoes/simular/', {'colaborador': cons1.pk, 'desligar': True, 'novo_setor': loja_b.pk})
    t('desligar + loja → 400', r.status_code == 400, r.status_code)

    print('\n== MOVIMENTAR HOJE (aplica no cadastro + Solicitação no /acess) ==')
    r = post(cg, 'movimentacoes/nova/', {'colaborador': cons1.pk, 'novo_setor': loja_b.pk, 'data': hoje.isoformat(),
                                         'observacao': 'ZZ teste app'})
    d = r.json()
    t('movimentar = 200 aplicada', r.status_code == 200 and d.get('situacao') == 'APLICADA', r.content[:200])
    m1 = MovimentacaoHC.objects.get(pk=d['id'])
    cons1.refresh_from_db()
    t('cadastro mudou de loja', cons1.sector_id == loja_b.pk)
    t('autor = quem gerencia', m1.criado_por_id == gestor.pk and m1.aplicado_por_id == gestor.pk)
    sol = Solicitacao.objects.filter(movimentacao_hc=m1).first()
    t('virou Solicitação de transferência no /acess', sol is not None and sol.transferir_para_id == loja_b.pk, sol)

    print('\n== AGENDAR, CANCELAR, APLICAR ==')
    futuro = hoje + timedelta(days=10)
    r = post(cg, 'movimentacoes/nova/', {'colaborador': cons2.pk, 'novo_setor': loja_b.pk, 'data': futuro.isoformat()})
    d = r.json()
    t('agendada', r.status_code == 200 and d.get('situacao') == 'AGENDADA', r.content[:200])
    m2 = MovimentacaoHC.objects.get(pk=d['id'])
    cons2.refresh_from_db()
    t('cadastro ainda não mudou', cons2.sector_id == loja_a.pk)
    sol2 = Solicitacao.objects.filter(movimentacao_hc=m2).first()
    t('agendada também vira Solicitação', sol2 is not None and sol2.status != Solicitacao.RECUSADA, sol2)
    r = cv.get(f'{M}/movimentacoes/')
    d = r.json()
    t('lista: agendada aparece', any(a['id'] == m2.pk and a['situacao'] == 'AGENDADA' for a in d['agendadas']))
    t('lista: aplicada no histórico', any(a['id'] == m1.pk for a in d['historico']))
    t('lista: Ver não gerencia', d['pode_gerenciar'] is False)
    r = post(cv, f'movimentacoes/{m2.pk}/cancelar/')
    t('Ver cancelar = 403', r.status_code == 403, r.status_code)
    r = post(cg, f'movimentacoes/{m2.pk}/cancelar/')
    t('cancelar = 200', r.status_code == 200 and r.json().get('ok'), r.content[:200])
    m2.refresh_from_db()
    sol2.refresh_from_db()
    t('movimentação cancelada', m2.situacao == MovimentacaoHC.CANCELADA and m2.cancelado_por_id == gestor.pk)
    t('Solicitação recusada no /acess', sol2.status == Solicitacao.RECUSADA, sol2.status)
    r = post(cg, f'movimentacoes/{m2.pk}/cancelar/')
    t('cancelar de novo = 400 (só agendada)', r.status_code == 400, r.status_code)
    r = post(cg, 'movimentacoes/nova/', {'colaborador': cons2.pk, 'novo_cargo': 'CONSULTOR DE VENDAS PL', 'data': futuro.isoformat()})
    m3 = MovimentacaoHC.objects.get(pk=r.json()['id'])
    r = post(cg, f'movimentacoes/{m3.pk}/aplicar/')
    m3.refresh_from_db()
    cons2.refresh_from_db()
    t('aplicar agendada = 200', r.status_code == 200 and m3.situacao == MovimentacaoHC.APLICADA, r.content[:200])
    t('cargo mudou no cadastro', cons2.job_title == 'CONSULTOR DE VENDAS PL')
    t('mudança só de cargo não vira Solicitação', not Solicitacao.objects.filter(movimentacao_hc=m3).exists())
    r = post(cg, 'movimentacoes/999999999/aplicar/')
    t('aplicar inexistente = 404', r.status_code == 404, r.status_code)
    r = post(cg, 'movimentacoes/nova/', {'lembrete': 'ZZ lembrete do app', 'data': futuro.isoformat()})
    t('lembrete livre sem colaborador = agendado', r.status_code == 200 and r.json().get('situacao') == 'AGENDADA', r.content[:200])

    print('\n== OBSERVAÇÃO, VAGA, META ==')
    r = post(cg, 'observacao/', {'colaborador': cons3.pk, 'texto': 'ZZ obs do app'})
    t('observação salva', r.status_code == 200 and ObservacaoHC.objects.get(colaborador=cons3).texto == 'ZZ obs do app')
    r = cg.get(f'{M}/pessoa/{cons3.pk}/')
    t('observação aparece na pessoa', r.json().get('observacao') == 'ZZ obs do app')
    r = post(cg, 'observacao/', {'colaborador': 999999999, 'texto': 'x'})
    t('observação de quem não existe = 400', r.status_code == 400)
    r = post(cg, 'vagas/', {'setor': loja_a.pk, 'cargo': 'CONSULTOR  DE VENDAS', 'observacao': 'ZZ vaga'})
    vaga = VagaHC.objects.filter(setor=loja_a, fechada_em__isnull=True).first()
    t('vaga aberta (cargo sem espaço duplo)', r.status_code == 200 and vaga and vaga.cargo == 'CONSULTOR DE VENDAS', r.content[:200])
    r = cg.get(f'{M}/loja/{loja_a.pk}/')
    t('vaga aparece na loja', any(v['id'] == vaga.pk for v in r.json()['vagas']))
    r = post(cg, 'vagas/', {'setor': loja_a.pk})
    t('vaga sem cargo = 400', r.status_code == 400)
    r = post(cg, f'vagas/{vaga.pk}/fechar/')
    vaga.refresh_from_db()
    t('vaga fechada', r.status_code == 200 and vaga.fechada_em is not None and vaga.fechada_por_id == gestor.pk)
    r = post(cg, f'vagas/{vaga.pk}/fechar/')
    t('fechar de novo = 404', r.status_code == 404, r.status_code)
    r = post(cg, 'meta/', {'colaborador': cons3.pk, 'percentual': 80})
    t('meta 80% do consultor', r.status_code == 200 and MetaProporcional.objects.get(colaborador=cons3).percentual == 80, r.content[:200])
    r = post(cg, 'meta/', {'colaborador': gerente_a.pk, 'percentual': 80})
    t('meta do gerente = 400 (só consultor)', r.status_code == 400, r.content[:200])
    r = post(cg, 'meta/', {'colaborador': cons3.pk, 'percentual': 50})
    t('meta 50% = 400', r.status_code == 400)

    print('\n== META PROPORCIONAL (DIAS ÚTEIS) E SEM META ==')
    r = post(cg, 'meta/', {'colaborador': cons2.pk, 'modo': 'PROPORCIONAL', 'dias_uteis': 13, 'dias_uteis_mes': 26})
    mp2 = MetaProporcional.objects.get(colaborador=cons2)
    t('Proporcional 13 de 26 DU = 50% da meta', r.status_code == 200 and r.json().get('escolha') == 'PROPORCIONAL'
      and float(r.json().get('fator')) == 50 and mp2.modo == 'PROPORCIONAL' and mp2.dias_uteis == 13, r.content[:200])
    r = post(cg, 'meta/', {'colaborador': cons2.pk, 'modo': 'PROPORCIONAL', 'dias_uteis_mes': 26})
    t('Proporcional sem os dias úteis = 400 com a frase da web', r.status_code == 400 and 'dias úteis' in r.json().get('erro', ''))
    r = post(cg, 'meta/', {'colaborador': cons1.pk, 'modo': 'SEM_META'})
    t('Sem meta = fator 0', r.status_code == 200 and r.json().get('escolha') == 'SEM_META' and float(r.json().get('fator')) == 0,
      r.content[:200])
    r = post(cv, 'meta/', {'colaborador': cons1.pk, 'modo': 'SEM_META'})
    t('Ver: Sem meta = 403', r.status_code == 403)
    r = cg.get(f'{M}/pessoa/{cons2.pk}/')
    j = r.json()
    t('pessoa traz a escolha, os DU e a sugestão do mês', j.get('meta_escolha') == 'PROPORCIONAL' and j.get('meta_du') == 13
      and j.get('meta_du_mes') == 26 and isinstance(j.get('du_do_mes'), int) and j.get('meta_rotulo') == 'Proporcional · 13 de 26 DU', j)
    r = cg.get(f'{M}/loja/{loja_a.pk}/')
    j = r.json()
    p1 = cg.get(f'{M}/pessoa/{cons1.pk}/').json()
    t('Sem meta no consultor e du_do_mes na loja', p1.get('meta_escolha') == 'SEM_META' and p1.get('meta_pct') == 0
      and isinstance(j.get('du_do_mes'), int), p1.get('meta_escolha'))
    t('loja sem competência fechada no Gerenciamento: sem "Metas do mês"', j.get('metas_mes') is None)

    print('\n== METAS DO MÊS (competência fechada) ==')
    from datetime import date
    from decimal import Decimal
    from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja
    from quadro_hc import metas_mes
    comp_zz = Competencia.objects.create(mes=date(2099, 1, 1), status=Competencia.FECHADA)
    lm_a = LojaMeta.objects.create(nome='ZZ HCAPP ALFA', chave='ZZ HCAPP ALFA', setor=loja_a, regiao='ES', ordem=9990)
    MetaLoja.objects.create(competencia=comp_zz, loja=lm_a, pilar='movel', meta=Decimal('9000'))
    MetaLoja.objects.create(competencia=comp_zz, loja=lm_a, pilar='fixa', meta=Decimal('30'), nova_meta=30)
    MetaConsultor.objects.create(competencia=comp_zz, loja=lm_a, pilar='movel', colaborador=cons3, colaborador_nome='ZZ cons3',
                                 percentual=80, meta=Decimal('3000'), meta_loja=Decimal('9000'), qtd_consultores=1)
    so_esta = mock.patch.object(metas_mes, 'competencia_do_mes', lambda hoje=None: comp_zz)
    sync = mock.patch('gestao_metas.power_bi_sync.sincronizar', return_value={'upload': None})
    so_esta.start()
    sincronizar = sync.start()
    try:
        r = cg.get(f'{M}/loja/{loja_a.pk}/')
        mm = r.json().get('metas_mes') or {}
        movel = next((p for p in mm.get('pilares', []) if p['chave'] == 'movel'), {})
        l3 = next((l for l in mm.get('linhas', []) if l['id'] == cons3.pk), {})
        t('loja mostra "Metas de janeiro/2099"', mm.get('mes_nome') == 'janeiro/2099' and mm.get('competencia') == '2099-01', mm)
        t('Móvel: meta 9.000, distribuído 3.000, falta 6.000', movel.get('total') == 9000 and movel.get('soma') == 3000
          and movel.get('situacao') == 'falta' and movel.get('falta') == 6000, movel)
        t('linha do consultor com o valor do campo', any(v['pilar'] == 'movel' and v['campo'] == '3000' for v in l3.get('valores', [])), l3)
        t('a Fixa vai marcada como quantidade', any(p['chave'] == 'fixa' and p['fixa'] for p in mm.get('pilares', [])))
        r = cg.get(f'{M}/')
        topo = r.json().get('metas_mes') or {}
        t('topo do quadro: a loja aparece com falta', any(x['setor'] == loja_a.pk for x in topo.get('com_falta', [])), topo)
        corpo = {'setor': loja_a.pk, 'colaborador': cons2.pk, 'pilar': 'movel', 'meta': '6.000', 'competencia': '2099-01'}
        r = post(cv, 'meta-do-mes/', corpo)
        t('Ver: editar a meta do mês = 403', r.status_code == 403)
        r = post(cg, 'meta-do-mes/', corpo)
        j = r.json()
        t('Gerenciar: grava e fecha a conta da loja', r.status_code == 200 and j.get('situacao') == 'ok' and j.get('soma') == 9000
          and MetaConsultor.objects.get(competencia=comp_zz, loja=lm_a, pilar='movel', colaborador=cons2).meta == Decimal('6000'), j)
        t('sincroniza o mês no Power BI (dublê)', sincronizar.called)
        r = post(cg, 'meta-do-mes/', {**corpo, 'competencia': '2098-12'})
        t('outra competência = 400', r.status_code == 400 and 'Só a meta do mês' in r.json().get('erro', ''))
        r = post(cg, 'meta-do-mes/', {**corpo, 'pilar': 'fixa', 'meta': '2,5'})
        t('Fixa com decimal = 400 (é quantidade)', r.status_code == 400 and 'quantidade' in r.json().get('erro', ''))
        r = post(cg, 'meta-do-mes/', {**corpo, 'pilar': 'xyz'})
        t('pilar desconhecido = 400', r.status_code == 400)
        r = post(cg, 'meta-do-mes/', {**corpo, 'meta': ''})
        t('campo vazio tira a meta da pessoa no pilar', r.status_code == 200 and r.json().get('situacao') == 'falta'
          and not MetaConsultor.objects.filter(competencia=comp_zz, loja=lm_a, pilar='movel', colaborador=cons2).exists())
        # 30ab8891 (03/12/2026): trocar a % meta do CN refaz a divisão (mês atual em diante) e diz onde.
        sincronizar.reset_mock()
        r = post(cg, 'meta/', {'colaborador': cons3.pk, 'percentual': 60})
        j = r.json()
        t('trocar a % meta refaz a divisão e devolve o que foi refeito', r.status_code == 200 and (j.get('metas_mes') or {}).get('refeitas')
          and 'Meta dividida de novo' in j.get('msg', '') and 'janeiro/2099' in j.get('msg', '')
          and MetaConsultor.objects.get(competencia=comp_zz, loja=lm_a, pilar='movel', colaborador=cons3).percentual == 60
          and sincronizar.called, j)
        comp_zz.status = Competencia.ABERTA
        comp_zz.save(update_fields=['status'])
        r = post(cg, 'meta-do-mes/', corpo)
        t('competência aberta = 400', r.status_code == 400 and 'aberta' in r.json().get('erro', ''))
        t('competência aberta: a loja não mostra as metas do mês', cg.get(f'{M}/loja/{loja_a.pk}/').json().get('metas_mes') is None)
    finally:
        so_esta.stop()
        sync.stop()

    print('\n== AFASTADO NO AJUSTE MANUAL ==')
    r = cg.post(f'{BASE}/m/quadro_hc/ajuste/', {'colaborador': cons3.pk, 'funcao': '', 'setor': None, 'situacao': 'AUTO',
                                               'motivo': '', 'afastamento': 'LICENCA_MEDICA'}, content_type='application/json')
    t('só o afastamento: grava (o tipo vira o motivo)', r.status_code == 200, r.content[:200])
    j = cg.get(f'{M}/pessoa/{cons3.pk}/').json()
    t('pessoa afastada, com o nome do afastamento', j.get('afastado') is True
      and (j.get('ajuste') or {}).get('afastamento_nome') == 'Licença médica / INSS', j.get('ajuste'))
    t('opções trazem os tipos de afastamento', any(a['valor'] == 'LICENCA_MEDICA' for a in cg.get(f'{M}/opcoes/').json().get('afastamentos', [])))
    r = cg.post(f'{BASE}/m/quadro_hc/ajuste/', {'colaborador': cons3.pk, 'funcao': '', 'setor': None, 'situacao': 'AUTO',
                                               'motivo': '', 'afastamento': ''}, content_type='application/json')
    t('tirar o ajuste tira o afastamento', r.status_code == 200 and cg.get(f'{M}/pessoa/{cons3.pk}/').json().get('afastado') is False)

    print('\n== CARTEIRAS ==')
    r = post(cg, 'carteiras/salvar/', {'nome': 'ZZ Carteira App', 'coordenador_nome': 'ZZ Coord', 'ordem': 998,
                                       'lojas': [loja_a.pk, loja_b.pk]})
    cart = Carteira.objects.filter(nome='ZZ Carteira App').first()
    t('carteira criada com as lojas', r.status_code == 200 and cart and set(cart.lojas.values_list('id', flat=True)) == {loja_a.pk, loja_b.pk}, r.content[:200])
    r = cv.get(f'{M}/carteiras/')
    d = r.json()
    t('lista de carteiras', any(c['id'] == cart.pk and c['coordenacao'] == 'ZZ Coord' for c in d['carteiras']))
    t('lojas dizem a carteira', any(s['id'] == loja_a.pk and s['carteira'] == cart.pk for s in d['lojas']))
    r = post(cg, 'carteiras/salvar/', {'id': cart.pk, 'nome': 'ZZ Carteira App 2', 'lojas': [loja_a.pk]})
    cart.refresh_from_db()
    t('carteira editada', cart.nome == 'ZZ Carteira App 2' and list(cart.lojas.values_list('id', flat=True)) == [loja_a.pk])
    r = post(cg, 'carteiras/salvar/', {'nome': ''})
    t('sem nome = 400', r.status_code == 400)
    r = post(cv, f'carteiras/{cart.pk}/excluir/')
    t('Ver excluir = 403', r.status_code == 403)
    r = post(cg, f'carteiras/{cart.pk}/excluir/')
    t('carteira excluída', r.status_code == 200 and not Carteira.objects.filter(pk=cart.pk).exists())

    print('\n== ACESSOS (SUPERADMIN) ==')
    r = cc.get(f'{M}/acessos/')
    d = r.json()
    t('lista com Ver e Gerenciar', {a['pessoa']['id'] for a in d['acessos']} >= {vendo.pk, gestor.pk})
    t('padrão entre os que dá para liberar', any(u['id'] == padrao.pk for u in d['usuarios']))
    r = post(cc, 'acessos/', {'acao': 'adicionar', 'user': padrao.pk, 'papel': 'QUALQUER'})
    a = AcessoQuadroHC.objects.get(user=padrao)
    t('papel fora da lista vira VER', r.status_code == 200 and a.papel == 'VER' and a.liberado_por_id == chefe.pk)
    t('padrão agora entra', cp.get(f'{M}/').status_code == 200)
    r = post(cc, 'acessos/', {'acao': 'salvar', 'user': padrao.pk, 'papel': 'GERENCIAR'})
    a.refresh_from_db()
    t('papel trocado para Gerenciar', a.papel == 'GERENCIAR')
    r = post(cc, 'acessos/', {'acao': 'remover', 'acesso': a.pk})
    t('acesso removido', r.status_code == 200 and not AcessoQuadroHC.objects.filter(user=padrao).exists())
    t('padrão volta a 403', cp.get(f'{M}/').status_code == 403)
    r = post(cc, 'acessos/', {'acao': 'adicionar', 'user': 999999999})
    t('pessoa inexistente = 400', r.status_code == 400)
    r = post(cg, 'acessos/', {'acao': 'adicionar', 'user': padrao.pk})
    t('Gerenciar não libera acesso = 403', r.status_code == 403 and not AcessoQuadroHC.objects.filter(user=padrao).exists())

    print('\n== IMPORTAR A PLANILHA ==')
    arquivo = SimpleUploadedFile('zz-quadro.csv', PLANILHA.encode('utf-8'), content_type='text/csv')
    r = cg.post(f'{M}/importar/', {'arquivo': arquivo})
    d = r.json()
    t('ler planilha = 200', r.status_code == 200 and d.get('token'), r.content[:300])
    token = d.get('token', '')
    bloco = (d.get('blocos') or [{}])[0]
    t('bloco casou com a loja', (bloco.get('setor') or {}).get('id') == loja_a.pk, bloco.get('setor'))
    pessoas = {p['nome']: p for p in bloco.get('pessoas', [])}
    cidade = pessoas.get('ZZHCAPP CIDADE NOVA') or {}
    t('campo de cidade proposto', any(c['campo'] == 'city' for c in cidade.get('campos', [])), cidade)
    beta = pessoas.get('ZZHCAPP VEM DA BETA') or {}
    t('movimentação proposta (loja), marcada', beta.get('mov') and beta['mov']['marcado'], beta)
    t('vaga proposta', any(v['chave'] for v in bloco.get('vagas', [])), bloco.get('vagas'))
    t('prévia no cache pela chave da web', caches['default'].get(f'quadro_hc:importacao:{gestor.pk}:{token}') is not None)
    r = post(cg, f'importar/{token}/previa/', {'escolhas': {str(bloco['i']): '0'}})
    d2 = r.json()
    t('escolher "sem loja" muda a prévia', r.status_code == 200 and d2['blocos'][0]['setor'] is None
      and d2['blocos'][0]['escolha'] == '0', r.content[:200])
    t('sem loja: nenhuma movimentação', all(not p['mov'] for p in d2['blocos'][0]['pessoas']))
    r = post(cv, f'importar/{token}/previa/', {})
    t('Ver: prévia = 403', r.status_code == 403)
    r = post(cp, f'importar/{token}/previa/', {})
    t('outra pessoa não acha a prévia (token é por pessoa)', r.status_code in (403, 410))
    so_cidade = [c['chave'] for c in cidade['campos'] if c['campo'] == 'city']
    antes_mov = MovimentacaoHC.objects.count()
    antes_vagas = VagaHC.objects.filter(setor=loja_a).count()
    r = post(cg, f'importar/{token}/aplicar/', {'escolhas': {}, 'itens': so_cidade})
    d3 = r.json()
    cons3.refresh_from_db()
    cons4.refresh_from_db()
    t('aplicar = 200', r.status_code == 200, r.content[:300])
    t('só o marcado: cidade mudou', d3.get('campos') == 1 and (cons3.city or '').upper() == 'SERRA', (d3.get('campos'), cons3.city))
    t('desmarcado não aplicado (movimentação e vaga)', cons4.sector_id == loja_b.pk and MovimentacaoHC.objects.count() == antes_mov
      and VagaHC.objects.filter(setor=loja_a).count() == antes_vagas)
    t('contagem de não marcados', d3.get('nao_marcados', 0) >= 2, d3.get('nao_marcados'))
    r = post(cg, f'importar/{token}/aplicar/', {'itens': so_cidade})
    t('aplicar 2x = 410 (prévia apagada antes de gravar)', r.status_code == 410, r.status_code)
    r = post(cg, 'importar/', {})
    t('sem arquivo nem link = 400', r.status_code == 400 and r.json().get('erro'), r.content[:200])
    arquivo = SimpleUploadedFile('zz.pdf', b'%PDF-1.4', content_type='application/pdf')
    r = cg.post(f'{M}/importar/', {'arquivo': arquivo})
    t('arquivo que não é planilha = 400', r.status_code == 400, r.status_code)
    arquivo = SimpleUploadedFile('zz-quadro.csv', PLANILHA.encode('utf-8'), content_type='text/csv')
    token2 = cg.post(f'{M}/importar/', {'arquivo': arquivo}).json()['token']
    r = post(cg, f'importar/{token2}/descartar/')
    t('descartar apaga a prévia', r.status_code == 200 and post(cg, f'importar/{token2}/previa/').status_code == 410)

    print('\n== EXPORTAR .xlsx ==')
    r = cv.get(f'{M}/exportar/', {'loja': loja_a.pk, 'rapido': 'xx'})
    d = r.json()
    t('link assinado', r.status_code == 200 and '/api/mobile/v1/arquivo/' in d.get('url', '') and d['nome'].endswith('.xlsx'))
    caminho = d['url'].split('testserver', 1)[-1]
    r = Client().get(caminho)
    corpo = b''.join(r.streaming_content) if hasattr(r, 'streaming_content') else r.content
    t('baixa o .xlsx (sem token: o link é a credencial)', r.status_code == 200 and corpo[:2] == b'PK', (r.status_code, corpo[:20]))
    t('tipo xlsx', 'spreadsheetml' in r.get('Content-Type', ''))
    AcessoQuadroHC.objects.filter(user=vendo).delete()
    r = Client().get(caminho)
    t('perdeu o acesso: o link não abre mais (404)', r.status_code == 404, r.status_code)

finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for d in dubles:
        d.stop()

print(f'\n{ok} OK, {fail} falhas')
sys.exit(1 if fail else 0)
