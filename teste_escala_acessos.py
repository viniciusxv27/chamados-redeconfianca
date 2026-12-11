"""Escala: quem vê e quem edita cada parte (09/12/2026).

Pedido: "Eu posso, como superadmin também, definir quem vai poder ver o quê, de todas as partes, e também preciso
que os coordenadores das carteiras possam definir as escalas das suas lojas, assim como os gerentes".

Uma regra só (``tangerino.escala.lojas_permitidas``) soma: SUPERADMIN, gestor global, DP, gerente, coordenador da
carteira (Quadro de HC) e a liberação do SUPERADMIN (``AcessoEscala``). Tudo numa transação desfeita, cache LocMem.
"""
import os
import sys
from datetime import date, timedelta

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-acessos'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-esc-acessos-local'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client

from communications.models import CommunicationGroup
from quadro_hc.models import Carteira
from tangerino import escala as esc
from tangerino.models import AcessoEscala, ConfiguracaoTangerino, EscalaConfig
from users.models import Sector, User

ok = fail = 0
ETAPA = (sys.argv[1] if len(sys.argv) > 1 else 'tudo')


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def fresco(u):
    """O mesmo usuário sem o cache de permissões da requisição."""
    return User.objects.get(pk=u.pk)


marcador = transaction.atomic()
marcador.__enter__()
try:
    A = Sector.objects.create(name='ZZ Acesso Loja A')
    B = Sector.objects.create(name='ZZ Acesso Loja B')
    C = Sector.objects.create(name='ZZ Acesso Loja C')
    setor_dp = Sector.objects.create(name='ZZ Acesso DP')
    gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES')
    mk = lambda u, h='PADRAO', s=A: User.objects.create_user(  # noqa: E731
        username=u, email=f'{u}@exemplo-teste.local', password='S3nha!teste', first_name=u.split('.')[-1].title(),
        last_name='Acesso', hierarchy=h, sector=s)
    sa = mk('zzac.super', 'SUPERADMIN')
    gerente = mk('zzac.gerente')
    gerente.communication_groups.add(gerentes)
    coord = mk('zzac.coord')
    Carteira.objects.create(nome='ZZ Carteira', coordenador=coord).lojas.set([B, C])
    colab_a = mk('zzac.colaba')
    colab_b = mk('zzac.colabb', s=B)
    dp = mk('zzac.dp', s=setor_dp)
    cfg = ConfiguracaoTangerino.get()
    cfg.ajustes_setor = setor_dp
    cfg.save()
    global_ = mk('zzac.global')
    EscalaConfig.get().gestores.add(global_)
    x = mk('zzac.liberado', s=C)
    comum = mk('zzac.comum')

    def liberar(u, permissoes, alcance=AcessoEscala.LOJAS, lojas=(), ativo=True):
        acesso, _ = AcessoEscala.objects.update_or_create(user=u, defaults={
            'permissoes': permissoes, 'alcance': alcance, 'ativo': ativo})
        acesso.lojas.set(lojas)
        return acesso

    print('== REGRA ÚNICA ==')
    t('SUPERADMIN: tudo, em todas as lojas', esc.lojas_permitidas(sa, 'grupos', 'editar') == esc.TODAS)
    t('gerente: escala da semana da loja dele', esc.lojas_permitidas(gerente, 'semana', 'editar') == {A.pk},
      esc.lojas_permitidas(gerente, 'semana', 'editar'))
    # Desde 11/12/2026 o gerente vê os grupos da loja dele; editar continua sem liberação.
    t('gerente vê os grupos da loja dele, mas não edita', esc.lojas_permitidas(gerente, 'grupos', 'ver') == {A.pk}
      and not esc.pode(gerente, 'grupos', 'editar'), esc.lojas_permitidas(gerente, 'grupos', 'ver'))
    t('coordenador: lojas da carteira', esc.lojas_permitidas(coord, 'semana', 'editar') == {B.pk, C.pk},
      esc.lojas_permitidas(coord, 'semana', 'editar'))
    geridos = set(esc.colaboradores_geridos(coord).values_list('pk', flat=True))
    t('coordenador escala quem é das lojas dele', colab_b.pk in geridos and colab_a.pk not in geridos)
    Carteira.objects.create(nome='ZZ Carteira 2', coordenador=gerente).lojas.set([B, C])
    t('gerente que também coordena: soma das lojas', esc.lojas_permitidas(fresco(gerente), 'semana', 'editar')
      == {A.pk, B.pk, C.pk})
    liberar(x, ['semana.ver'])
    t('liberação "lojas" sem loja marcada não vê nada', esc.lojas_permitidas(fresco(x), 'semana', 'ver') == set()
      and not esc.pode_ver_semana(fresco(x)))
    liberar(x, ['semana.ver'], lojas=[A])
    t('liberação "ver" na loja A: vê a A', esc.lojas_permitidas(fresco(x), 'semana', 'ver') == {A.pk})
    t('mas não edita', not esc.pode_gerenciar(fresco(x)))
    liberar(x, ['grupos.editar'], alcance=AcessoEscala.REDE)
    t('liberação na rede: editar inclui ver', esc.lojas_permitidas(fresco(x), 'grupos', 'ver') == esc.TODAS)
    liberar(x, ['grupos.editar'], alcance=AcessoEscala.REDE, ativo=False)
    t('liberação desativada não vale', not esc.pode(fresco(x), 'grupos'))
    t('DP: grupos e Sólides na rede', esc.lojas_permitidas(dp, 'grupos', 'editar') == esc.TODAS
      and esc.lojas_permitidas(dp, 'solides', 'editar') == esc.TODAS)
    t('gestor global: vê os pedidos ao DP, não marca', esc.lojas_permitidas(global_, 'pedidos', 'ver') == esc.TODAS
      and not esc.pode(global_, 'pedidos', 'editar'))
    t('gestor global continua editando a semana e os grupos', esc.pode_gerenciar(global_)
      and esc.lojas_permitidas(global_, 'grupos', 'editar') == esc.TODAS)
    t('colaborador comum não vê a escala de ninguém', not esc.pode_ver_semana(comum))
    t('pode() com loja', esc.pode(coord, 'semana', 'editar', B.pk) and not esc.pode(coord, 'semana', 'editar', A.pk))
    filtro = set(esc.setores_para_filtro(coord).values_list('pk', flat=True))
    t('filtro de lojas do coordenador', filtro == {B.pk, C.pk}, filtro)

    if ETAPA in ('tudo', 'tela'):
        print('== TELA DA SEMANA: VER × EDITAR ==')
        from tangerino.models import Escala
        segunda = date.today() - timedelta(days=date.today().weekday()) + timedelta(days=14)
        liberar(x, ['semana.ver'], lojas=[A])
        cx = Client()
        cx.force_login(x)
        r = cx.get(f'/ponto/escala/?inicio={segunda.isoformat()}')
        html = r.content.decode()
        t('quem só vê enxerga a grade da loja', r.status_code == 200 and 'grade' in r.context
          and any(l['colaborador'] and l['colaborador'].pk == colab_a.pk for l in r.context['grade']))
        t('sem campos para editar', r.context.get('pode_editar') is False and 'name="entrada_' not in html)
        cx.post('/ponto/escala/salvar/', {'inicio': segunda.isoformat(), 'colaborador': [str(colab_a.pk)],
                                          f'entrada_{colab_a.pk}_{segunda.isoformat()}': '08:00',
                                          f'saida_{colab_a.pk}_{segunda.isoformat()}': '17:00'})
        t('POST de quem só vê não grava nada', not Escala.objects.filter(colaborador=colab_a,
                                                                          semana_inicio=segunda).exists())
        cg = Client()
        cg.force_login(gerente)
        gerente.carteiras_hc.all().delete()  # volta a ser só gerente da loja A
        cg.post('/ponto/escala/salvar/', {'inicio': segunda.isoformat(), 'colaborador': [str(colab_b.pk)],
                                          f'entrada_{colab_b.pk}_{segunda.isoformat()}': '08:00',
                                          f'saida_{colab_b.pk}_{segunda.isoformat()}': '17:00'})
        t('gerente não grava escala de outra loja', not Escala.objects.filter(colaborador=colab_b,
                                                                               semana_inicio=segunda).exists())
        r = cg.get(f'/ponto/escala/?inicio={segunda.isoformat()}')
        t('gerente continua editando a dele', r.context.get('pode_editar') is True)
        cg.post('/ponto/escala/salvar/', {'inicio': segunda.isoformat(), 'colaborador': [str(colab_a.pk)],
                                          f'entrada_{colab_a.pk}_{segunda.isoformat()}': '08:00',
                                          f'saida_{colab_a.pk}_{segunda.isoformat()}': '17:00'})
        t('e o salvar do gerente grava (o POST do teste é válido)',
          Escala.objects.filter(colaborador=colab_a, semana_inicio=segunda).exists())

    if ETAPA in ('tudo', 'acessos'):
        print('== TELA DE ACESSOS (SUPERADMIN) ==')
        csa, cg2, cgl = Client(), Client(), Client()
        csa.force_login(sa)
        cg2.force_login(gerente)
        cgl.force_login(global_)
        t('gerente e gestor global não abrem', cg2.get('/ponto/escala/acessos/').status_code == 404
          and cgl.get('/ponto/escala/acessos/').status_code == 404)
        r = csa.get('/ponto/escala/acessos/')
        html = r.content.decode()
        t('SUPERADMIN abre e vê os automáticos', r.status_code == 200 and 'Gerente Acesso' in html
          and 'Coord Acesso' in html and 'ZZ Carteira' in html)
        AcessoEscala.objects.filter(user=x).delete()
        r = csa.post('/ponto/escala/acessos/', {'acao': 'salvar', 'user': x.pk, 'alcance': 'LOJAS',
                                                'lojas': [A.pk], 'observacao': 'RH',
                                                'permissoes': ['semana.ver', 'grupos.editar', 'foo.bar']})
        acesso = AcessoEscala.objects.filter(user=x).first()
        t('grava a liberação', r.status_code == 302 and acesso and sorted(acesso.permissoes)
          == ['grupos.editar', 'semana.ver'], acesso and acesso.permissoes)
        t('e ela vale', esc.pode(fresco(x), 'grupos', 'editar', A.pk) and not esc.pode(fresco(x), 'grupos', 'editar', B.pk))
        csa.post('/ponto/escala/acessos/', {'acao': 'remover', 'user': x.pk})
        t('remover tira o acesso', not esc.pode_ver_semana(fresco(x)))
        csa.post('/ponto/escala/acessos/', {'acao': 'padrao', 'horas_padrao': '40'})
        t('carga padrão muda para 40h', EscalaConfig.get().horas_padrao == 40)
        csa.post('/ponto/escala/acessos/', {'acao': 'padrao', 'horas_padrao': '0'})
        t('carga padrão inválida é recusada', EscalaConfig.get().horas_padrao == 40)
        t('gestor global abre os pedidos ao DP', cgl.get('/ponto/escala/pedidos-dp/').status_code == 200)
        from tangerino.models import PedidoEscalaDP
        pedido = PedidoEscalaDP.objects.create(colaborador=colab_a, semana_inicio=date(2030, 1, 7))
        cgl.post('/ponto/escala/pedidos-dp/', {'pedido': pedido.pk, 'acao': 'feito'})
        pedido.refresh_from_db()
        t('mas não marca o pedido como feito', pedido.status == PedidoEscalaDP.PENDENTE)
        t('o SUPERADMIN vê o link "Acessos" na escala', '/ponto/escala/acessos/' in csa.get('/ponto/escala/').content.decode())
        t('o gerente não vê', '/ponto/escala/acessos/' not in cg2.get('/ponto/escala/').content.decode())
    if ETAPA in ('tudo', 'revisao'):
        print('== REVISÃO FINAL (09/12/2026) ==')
        from tangerino.models import Escala
        from tangerino import modelos_escala as me
        segunda = date.today() - timedelta(days=date.today().weekday()) + timedelta(days=21)
        # gerente só de A (o "gerente" acima também coordena) que ganhou "ver" em B
        ger_a = mk('zzac.gerentea')
        ger_a.communication_groups.add(gerentes)
        liberar(ger_a, ['semana.ver'], lojas=[B])
        cg3 = Client()
        cg3.force_login(ger_a)
        r = cg3.post('/ponto/escala/sem-cadastro/', {'inicio': segunda.isoformat(), 'nome': 'ZZ Forjada B',
                                                          'setor_pessoa': str(B.pk)})
        t('pessoa sem cadastro não entra em loja que ele só vê',
          not Escala.objects.filter(nome_avulso='ZZ Forjada B', setor=B).exists())
        r = cg3.get(f'/ponto/escala/?inicio={segunda.isoformat()}')
        linhas = {l['colaborador'].pk: l for l in r.context['grade'] if l['colaborador']}
        t('com editar em A e ver em B, a grade mostra as duas lojas', colab_a.pk in linhas and colab_b.pk in linhas,
          sorted(linhas))
        t('e só a de A fica editável', linhas.get(colab_a.pk, {}).get('editavel') is True
          and linhas.get(colab_b.pk, {}).get('editavel') is False)
        # liberação "Envio para a Sólides" vale para gravar
        liberar(x, ['solides.editar'], lojas=[A])
        cfg.escala_solides_ativo = True
        cfg.save()
        t('liberação solides.editar pode gravar na loja dela', me.pode_gravar(fresco(x), A.pk)
          and not me.pode_gravar(fresco(x), B.pk))
        t('quem não tem a liberação não grava', not me.pode_gravar(fresco(gerente), A.pk))
        cfg.escala_solides_ativo = False
        cfg.save()

finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
