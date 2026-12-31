"""Escala: modelos de escala ligados à Sólides e pedido ao DP (09/12/2026).

Pedido: "um novo campo, diretamente ligado à Sólides para criação de modelos de escala, podendo criar modelos
pré-definidos e definindo as pessoas que vão ter aquela escala; quando o coordenador for mexer em /ponto/escala
já deve estar pré-definido o modelo e ele só altera se quiser; se alterar, deve informar o Departamento Pessoal".

Tudo numa transação desfeita, com cache LocMem. A Sólides é simulada (nada sai daqui).
"""
import os
import sys
from datetime import date, time, timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-modelos'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-modelos-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client

from communications.models import CommunicationGroup
from core.models import Notification
from tangerino import modelos_escala
from tangerino.models import (ConfiguracaoTangerino, Escala, EscalaDia, ModeloEscala, ModeloEscalaPessoa,
                              PedidoEscalaDP)
from users.models import Sector, User

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


H = lambda h, m=0: (h * 60 + m) * 60000  # noqa: E731 — milissegundos do dia, como a Sólides manda

ESCALA_SOLIDES = {
    'id': 990001, 'name': 'ZZ 08 as 17 seg a sex', 'standard': False, 'inactive': False, 'ignoreHoliday': True,
    'preAssignedInterval': True, 'showIntradayInTimeSheet': False,
    'workScheduleTimetableList': [
        {'day': d, 'startShift1': H(8), 'endShift1': H(12), 'startShift2': H(13), 'endShift2': H(17),
         'intervalPreAssigned1And2': True} for d in (2, 3, 4, 5, 6)
    ] + [{'day': 7, 'startShift1': H(8), 'endShift1': H(12)}],
}

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Loja Modelos Escala')
    setor_dp = Sector.objects.create(name='ZZ DP Modelos Escala')
    gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')
    mk = lambda u, h='PADRAO', s=setor: User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Modelo', hierarchy=h, sector=s)
    sa = mk('zzme.super', 'SUPERADMIN')
    gerente = mk('zzme.gerente')
    gerente.communication_groups.add(gerentes)
    colab = mk('zzme.colab')
    colab2 = mk('zzme.outro')
    colab.tangerino_employee_id = 77770001
    colab.save(update_fields=['tangerino_employee_id'])
    dp = mk('zzme.dp', s=setor_dp)
    cfg = ConfiguracaoTangerino.get()
    cfg.ajustes_setor = setor_dp
    cfg.save()

    hoje = date.today()
    segunda = hoje - timedelta(days=hoje.weekday()) + timedelta(days=7)  # semana que vem: sem nada salvo

    print('== IMPORTAR DA SÓLIDES ==')
    with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[ESCALA_SOLIDES]):
        c = Client()
        c.force_login(sa)
        html = c.get('/ponto/escala/grupos/?importar=1').content.decode()
        t('lista as escalas da Sólides', 'ZZ 08 as 17 seg a sex' in html and 'Importar as marcadas' in html)
        r = c.post('/ponto/escala/grupos/importar/', {'escala': ['990001']})
        t('importa e volta', r.status_code == 302)
    modelo = ModeloEscala.objects.get(tangerino_id=990001)
    dias = modelo.dias_por_semana()
    t('origem e opções vêm da Sólides', modelo.origem == 'solides' and modelo.ignorar_feriado
      and modelo.intervalo_pre_assinalado and not modelo.padrao_empresa)
    t('seg = 08–12 · 13–17 (dia 2 da Sólides vira segunda)',
      dias[0].entrada1 == time(8) and dias[0].saida2 == time(17) and dias[0].pre_assinalado_1_2)
    t('sábado meio período, domingo folga', dias[5].saida1 == time(12) and not dias[5].entrada2 and 6 not in dias)
    t('44h na semana', modelo.horas_semana == 44, modelo.horas_semana)
    t('resumo legível', modelos_escala.resumo_semana(modelo) ==
      'seg–sex 08:00–12:00 · 13:00–17:00 · sáb 08:00–12:00 · dom folga', modelos_escala.resumo_semana(modelo))

    print('== LIGAR PESSOAS PELA SÓLIDES ==')
    funcionarios = [{'id': 77770001, 'currentWorkSchedule': {'id': 990001}},
                    {'id': 77770999, 'currentWorkSchedule': {'id': 990001}}]
    with mock.patch('tangerino.client.listar_funcionarios', return_value=funcionarios):
        r = c.post('/ponto/escala/grupos/pessoas-solides/')
    # 09/12/2026: a pessoa vai para o grupo da loja dela ligado à escala (nasce do molde importado).
    t('colaborador entrou no grupo da loja com a escala atual', ModeloEscalaPessoa.objects.filter(
        colaborador=colab, modelo__tangerino_id=990001, modelo__setor=colab.sector).exists())

    print('== CRIAR MODELO NO PORTAL ==')
    with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[]):
        html = c.get('/ponto/escala/grupos/novo/').content.decode()
        t('formulário explica as opções', 'Intervalo pré-assinalado' in html and 'Ignorar feriados' in html
          and '3º turno' in html)
        # 10/12/2026: o gerente (GG/GO) da loja também entra no grupo ("Inclusão dos GGs e GOs na escala").
        dados = {'nome': 'ZZ Tarde', 'descricao': 'quem fecha', 'setor': str(setor.pk),  # grupo é da loja (09/12/2026)
                 'pessoas': [str(colab2.id), str(gerente.id)],
                 'intrajornada_na_folha': 'on'}
        for d in range(7):
            if d < 6:
                dados.update({f'd{d}_entrada1': '13:00', f'd{d}_saida1': '22:00'})
            else:
                dados[f'd{d}_folga'] = 'on'
        dados['d2_saida2'] = '23:00'  # 2º turno só com saída → erro
        r = c.post('/ponto/escala/grupos/novo/', dados)
        t('turno incompleto não grava', r.status_code == 200 and not ModeloEscala.objects.filter(nome='ZZ Tarde').exists())
        t('mostra o erro', 'Quarta: o 2º turno precisa de entrada e saída' in r.content.decode())
        dados.pop('d2_saida2')
        r = c.post('/ponto/escala/grupos/novo/', dados)
        tarde = ModeloEscala.objects.filter(nome='ZZ Tarde').first()
        t('grava o modelo e a pessoa', r.status_code == 302 and tarde and tarde.intrajornada_na_folha
          and tarde.pessoas.filter(colaborador=colab2).exists() and tarde.pessoas.filter(colaborador=gerente).exists())
        t('54h (seg–sáb 9h)', tarde and tarde.horas_semana == 54, tarde and tarde.horas_semana)

    print('== GERENTE NÃO MEXE NOS MODELOS ==')
    cg = Client()
    cg.force_login(gerente)
    # Desde 11/12/2026 o gerente vê os grupos da loja; criar e editar o que não foi liberado, não.
    t('gerente vê, mas não cria grupo', cg.get('/ponto/escala/grupos/').status_code == 200
      and cg.get('/ponto/escala/grupos/novo/').status_code == 302)

    print('== ESCALA JÁ VEM DO MODELO ==')
    url = f'/ponto/escala/?inicio={segunda.isoformat()}'
    html = cg.get(url).content.decode()
    seg = segunda.isoformat()
    t('segunda do colaborador vem 08:00', f'name="entrada_{colab.id}_{seg}" value="08:00"' in html)
    t('volta do almoço 13:00', f'name="volta_almoco_{colab.id}_{seg}" value="13:00"' in html)
    dom = (segunda + timedelta(days=6)).isoformat()
    t('domingo vem folga', f'name="tipo_{colab.id}_{dom}" value="FOLGA"' in html)
    t('marca "do grupo" e explica', 'do grupo · ZZ 08 as 17 seg a sex' in html and 'Departamento Pessoal' in html)

    def post_semana(alterar=None):
        dados = {'inicio': seg, 'setor': '', 'colaborador': [str(colab.id)]}
        for i in range(7):
            d = segunda + timedelta(days=i)
            iso = d.isoformat()
            cel = modelos_escala.celula_do_modelo(modelo, d)
            dados[f'tipo_{colab.id}_{iso}'] = 'FOLGA' if cel['folga'] else 'TRABALHO'
            for k in ('entrada', 'saida_almoco', 'volta_almoco', 'saida'):
                dados[f'{k}_{colab.id}_{iso}'] = cel[k].strftime('%H:%M') if cel[k] else ''
        for k, v in (alterar or {}).items():
            dados[f'{k}_{colab.id}_{seg}'] = v
        return cg.post('/ponto/escala/salvar/', dados)

    print('== SALVAR IGUAL AO MODELO: NADA PARA O DP ==')
    antes = Notification.objects.filter(user=dp).count()
    post_semana()
    t('salvou a semana', Escala.objects.filter(colaborador=colab, semana_inicio=segunda).exists())
    t('sem pedido ao DP', not PedidoEscalaDP.objects.filter(colaborador=colab).exists())
    html = cg.get(url).content.decode()
    t('depois de salvo não é mais "do modelo"', 'do modelo · ZZ 08' not in html and 'ZZ 08 as 17 seg a sex' in html)

    print('== MUDOU: AVISA O DP ==')
    post_semana({'entrada': '09:00'})
    pedido = PedidoEscalaDP.objects.filter(colaborador=colab, semana_inicio=segunda).first()
    t('pedido pendente com a diferença', pedido and pedido.status == 'PENDENTE' and len(pedido.diferencas) == 1
      and pedido.diferencas[0]['escala'].startswith('09:00') and pedido.diferencas[0]['modelo'].startswith('08:00'),
      pedido and pedido.diferencas)
    avisos = Notification.objects.filter(user=dp).count() - antes
    t('o DP foi avisado', avisos == 1, avisos)
    t('o SUPERADMIN não (há DP)', not Notification.objects.filter(user=sa, title__startswith='Escala fora').exists())
    post_semana({'entrada': '09:00'})
    t('salvar de novo igual não repete o aviso', Notification.objects.filter(user=dp).count() - antes == 1)

    print('== TELA DO DP ==')
    cd = Client()
    cd.force_login(dp)
    html = cd.get('/ponto/escala/pedidos-dp/').content.decode()
    t('DP vê o pedido e o botão', 'Ajustado na Sólides' in html and 'Colab Modelo' in html)
    t('gerente não vê', cg.get('/ponto/escala/pedidos-dp/').status_code == 302)

    print('== VOLTOU AO MODELO: CANCELA ==')
    post_semana()
    pedido.refresh_from_db()
    t('pedido cancelado sozinho', pedido.status == 'CANCELADO')

    print('== DP MARCA FEITO ==')
    post_semana({'tipo': 'FOLGA', 'entrada': '', 'saida_almoco': '', 'volta_almoco': '', 'saida': ''})
    pedido.refresh_from_db()
    t('reaberto como pendente (folga na segunda)', pedido.status == 'PENDENTE'
      and pedido.diferencas[0]['escala'] == 'Folga')
    r = cd.post('/ponto/escala/pedidos-dp/', {'pedido': pedido.pk, 'acao': 'feito', 'observacao': 'feito'})
    pedido.refresh_from_db()
    t('marcado como ajustado', pedido.status == 'FEITO' and pedido.atendido_por == dp)
    t('quem pediu é avisado', Notification.objects.filter(user=gerente, title='Escala ajustada na Sólides').exists())
    t('gerente não marca', cg.post('/ponto/escala/pedidos-dp/', {'pedido': pedido.pk, 'acao': 'reabrir'})
      .status_code == 302 and PedidoEscalaDP.objects.get(pk=pedido.pk).status == 'FEITO')

    print('== FERIADO NÃO É DIFERENÇA ==')
    difs = modelos_escala.diferencas(modelo, [(segunda, False, True, (None, None, None, None))])
    t('feriado ignorado', difs == [])

    print('== GRAVAR NA SÓLIDES (simulada) ==')
    from tangerino.models import EnvioEscalaSolides
    falso_post = mock.MagicMock(side_effect=AssertionError('chamada real à Sólides'))
    # 10/12/2026: só grupo aprovado pela Diretoria vai para a Sólides (teste_escala_aprovacao_diretoria).
    ModeloEscala.objects.filter(pk=tarde.pk).update(aprovacao=ModeloEscala.APROVADA)
    with mock.patch('tangerino.client._request', falso_post):
        cfg.escala_solides_ativo = False
        cfg.save()
        r = c.post(f'/ponto/escala/grupos/{tarde.pk}/criar-na-solides/')
        t('desligado: não cria', ModeloEscala.objects.get(pk=tarde.pk).tangerino_id is None
          and not falso_post.called)
        r = cg.post('/ponto/escala/grupos/solides-chave/', {'ligar': '1'})
        cfg.refresh_from_db()
        t('gerente não liga a chave', not cfg.escala_solides_ativo)
        cd2 = Client(); cd2.force_login(dp)
        cd2.post('/ponto/escala/grupos/solides-chave/', {'ligar': '1'})
        cfg.refresh_from_db()
        t('DP não liga a chave (só SUPERADMIN)', not cfg.escala_solides_ativo)
        c.post('/ponto/escala/grupos/solides-chave/', {'ligar': '1'})
        cfg.refresh_from_db()
        t('SUPERADMIN liga', cfg.escala_solides_ativo)
    cfg.ajustes_setor = setor_dp
    cfg.save()

    corpo = modelos_escala.corpo_da_escala(tarde)
    seg_ = [d for d in corpo['workScheduleTimetableList'] if d['day'] == 2][0]
    t('corpo: segunda = dia 2, 13h–22h em ms', seg_['startShift1'] == H(13) and seg_['endShift1'] == H(22))
    t('corpo: domingo (folga) fica de fora', all(d['day'] != 1 for d in corpo['workScheduleTimetableList'])
      and len(corpo['workScheduleTimetableList']) == 6)
    t('corpo: opções', corpo['showIntradayInTimeSheet'] is True and corpo['ignoreHoliday'] is False
      and corpo['name'] == 'ZZ Tarde')

    cd2 = Client(); cd2.force_login(dp)
    with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[{'id': 1, 'name': 'zz tarde'}]), \
         mock.patch('tangerino.client.criar_escala') as criar:
        r = cd2.post(f'/ponto/escala/grupos/{tarde.pk}/criar-na-solides/')
        t('nome repetido na Sólides: não cria', not criar.called and 'Já existe na Sólides' in
          cd2.get(r['Location']).content.decode())
    with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[ESCALA_SOLIDES]), \
         mock.patch('tangerino.client.criar_escala', return_value={'id': 990777, 'name': 'ZZ Tarde'}) as criar:
        t('gerente não cria', cg.post(f'/ponto/escala/grupos/{tarde.pk}/criar-na-solides/').status_code == 302
          and not criar.called)
        cd2.post(f'/ponto/escala/grupos/{tarde.pk}/criar-na-solides/')
        tarde.refresh_from_db()
        t('DP cria e liga o modelo', criar.call_count == 1 and tarde.tangerino_id == 990777)
        t('registra o envio', EnvioEscalaSolides.objects.filter(modelo=tarde, tipo='CRIAR_ESCALA', ok=True,
                                                                tangerino_escala_id=990777).exists())
        cd2.post(f'/ponto/escala/grupos/{tarde.pk}/criar-na-solides/')
        t('não cria duas vezes', criar.call_count == 1)

    colab2.tangerino_employee_id = 77770002
    colab2.save(update_fields=['tangerino_employee_id'])
    with mock.patch('tangerino.client.listar_funcionarios', return_value=[
            {'id': 77770002, 'currentWorkSchedule': {'id': 990001}}]), \
         mock.patch('tangerino.client.trocar_escala_funcionario', return_value={'id': 5}) as trocar:
        ontem = (date.today() - timedelta(days=1)).isoformat()
        cd2.post(f'/ponto/escala/grupos/{tarde.pk}/trocar-na-solides/', {'inicio': ontem})
        t('data no passado recusada', not trocar.called)
        cd2.post(f'/ponto/escala/grupos/{tarde.pk}/trocar-na-solides/', {'inicio': segunda.isoformat()})
        t('troca a escala da pessoa', trocar.call_count == 1 and trocar.call_args[0] == (77770002, 990777, segunda))
        t('registra a troca', EnvioEscalaSolides.objects.filter(tipo='TROCAR_ESCALA', colaborador=colab2, ok=True,
                                                                inicio=segunda).exists())
    with mock.patch('tangerino.client.listar_funcionarios', return_value=[
            {'id': 77770002, 'currentWorkSchedule': {'id': 990777}}]), \
         mock.patch('tangerino.client.trocar_escala_funcionario') as trocar:
        cd2.post(f'/ponto/escala/grupos/{tarde.pk}/trocar-na-solides/', {'inicio': segunda.isoformat()})
        t('quem já está na escala fica como está', not trocar.called)
    from tangerino.client import TangerinoError
    with mock.patch('tangerino.client.listar_funcionarios', return_value=[
            {'id': 77770002, 'currentWorkSchedule': {'id': 1}}]), \
         mock.patch('tangerino.client.trocar_escala_funcionario', side_effect=TangerinoError('400 inválido')):
        r = cd2.post(f'/ponto/escala/grupos/{tarde.pk}/trocar-na-solides/', {'inicio': segunda.isoformat()},
                     follow=True)
        t('erro da Sólides aparece e fica registrado', '400 inválido' in r.content.decode()
          and EnvioEscalaSolides.objects.filter(tipo='TROCAR_ESCALA', ok=False).exists())
    html = cd2.get(f'/ponto/escala/grupos/{tarde.pk}/').content.decode()
    t('tela mostra a escala ligada e os envios', '#990777' in html and 'Envios para a Sólides' in html)

    print('== SALVAR O MODELO NÃO TIRA QUEM ENTROU PELA SÓLIDES ==')
    ModeloEscalaPessoa.objects.update_or_create(colaborador=gerente, defaults={'modelo': tarde})
    # 09/12/2026: quem já está no grupo aparece marcado no formulário (mesmo fora da lista da loja), para dar
    # para tirar; salvar com ele marcado mantém.
    with mock.patch('tangerino.modelos_escala.escalas_da_solides', return_value=[]):
        html = c.get(f'/ponto/escala/grupos/{tarde.pk}/').content.decode()
        t('quem entrou pela Sólides aparece marcado no grupo', f'value="{gerente.id}" checked' in html)
        c.post(f'/ponto/escala/grupos/{tarde.pk}/', {**dados, 'pessoas': [str(colab2.id), str(gerente.id)]})
    t('gerente ligado por fora continua', ModeloEscalaPessoa.objects.filter(colaborador=gerente, modelo=tarde).exists())

    print('== SEM SETOR DO DP: VAI PARA O SUPERADMIN ==')
    cfg.ajustes_setor = None
    cfg.save()
    t('SUPERADMIN recebe', sa in modelos_escala.pessoas_do_dp())

    print('== EXCLUIR O GRUPO (31/12/2026) ==')
    # Pedido: "em /ponto/escala/grupos/ Permita excluir os grupos".
    outra = Sector.objects.create(name='ZZ Outra Loja Modelos')
    coord = mk('zzme.coordexc', s=outra)
    from tangerino.models import AcessoEscala
    ac = AcessoEscala.objects.create(user=coord, permissoes=['grupos.editar'], alcance='LOJAS')
    ac.lojas.set([outra])
    cco, sa_c, cg3 = Client(), Client(), Client()
    cco.force_login(coord)
    sa_c.force_login(sa)
    cg3.force_login(gerente)
    apagar = ModeloEscala.objects.create(nome="ZZ D'água", setor=setor, gerente_horarios=True, gerente_pessoas=True)
    apagar.dias.create(dia_semana=0, entrada1=time(8), saida1=time(12))
    vizinho = ModeloEscala.objects.create(nome='ZZ Vizinho', setor=outra, tangerino_id=880001)
    ModeloEscalaPessoa.objects.update_or_create(colaborador=colab, defaults={'modelo': apagar})
    semana = Escala.objects.create(colaborador=colab, setor=setor, semana_inicio=segunda + timedelta(days=70))
    ped = PedidoEscalaDP.objects.create(colaborador=colab, semana_inicio=segunda + timedelta(days=70), modelo=apagar,
                                        modelo_nome=apagar.nome)
    URL = f'/ponto/escala/grupos/{apagar.pk}/excluir/'
    html = sa_c.get(f'/ponto/escala/grupos/?loja={setor.pk}').content.decode()
    t('a tela tem o botão e avisa quantas pessoas ficam sem grupo', f'form="excluir-{apagar.pk}"' in html
      and URL in html and '1 pessoa fica sem grupo' in html)
    html = cg3.get('/ponto/escala/grupos/').content.decode()
    t('o gerente vê o grupo, mas não o botão', f'data-modelo="{apagar.pk}"' in html and URL not in html)
    cg3.post(URL)
    cco.post(URL)
    t('gerente e quem edita outra loja não excluem', ModeloEscala.objects.filter(pk=apagar.pk).exists())
    t('só por POST', sa_c.get(URL).status_code == 405 and ModeloEscala.objects.filter(pk=apagar.pk).exists())
    r = sa_c.post(URL, {'loja': str(setor.pk)})
    aviso = ' '.join(str(m) for m in sa_c.get(r['Location']).context['messages'])
    t('exclui e volta para a loja', r.status_code == 302 and r['Location'].endswith(f'?loja={setor.pk}')
      and not ModeloEscala.objects.filter(pk=apagar.pk).exists(), r['Location'])
    t('a mensagem diz quem ficou sem grupo', 'excluído' in aviso and colab.get_full_name() in aviso, aviso)
    ped.refresh_from_db()
    t('a pessoa fica sem grupo; a semana salva e o pedido ao DP ficam',
      not ModeloEscalaPessoa.objects.filter(colaborador=colab).exists() and User.objects.filter(pk=colab.pk).exists()
      and Escala.objects.filter(pk=semana.pk).exists() and ped.modelo_id is None and ped.modelo_nome == "ZZ D'água")
    t('excluir de novo não dá erro', sa_c.post(URL).status_code == 302)
    r = cco.post(f'/ponto/escala/grupos/{vizinho.pk}/excluir/', follow=True)
    t('quem edita a loja exclui o grupo dela, com aviso da Sólides', not ModeloEscala.objects.filter(pk=vizinho.pk).exists()
      and '#880001' in r.content.decode())
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
