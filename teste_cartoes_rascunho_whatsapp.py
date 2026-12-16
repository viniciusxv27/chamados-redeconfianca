"""/cartoes/api/gasto/: sem VALOR, PARCELAS e CNPJ do fornecedor, o robô não abre chamado.

Pedido: "Aprimorar o robozinho ... não seja possível abrir chamado em caso de
falta de alguma informação". O robô diz o que falta, guarda o rascunho e só
abre o chamado quando a pessoa completa (texto livre: "R$ 150,90", "3x",
"à vista", CNPJ com ou sem pontuação). "cancelar" descarta; 24 h sem resposta,
expira.

Nada sai daqui: o WhatsApp (Evolution), a IA, o download da foto e a abertura
do chamado são dublês; os arquivos ficam em memória. Roda numa transação
desfeita no fim (a tabela nova do rascunho entra e sai junto).
"""
import json
import os
import sys
from datetime import timedelta
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
django.setup()

from django.conf import settings

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.core.files.storage import InMemoryStorage
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.test.utils import override_settings
from django.utils import timezone

from cartoes import views as cartoes_views
from cartoes.models import Cartao, Gasto, RascunhoGasto
from cartoes.rascunho import ler_texto

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


TOKEN = 'token-de-teste-cartoes'
TELEFONE = '(00) 90000-0303'
CNPJ = '11.222.333/0001-81'
JPEG = b'\xff\xd8\xff\xe0' + b'0' * 64
NOTA_COMPLETA = {'valor': '128,90', 'estabelecimento': 'ZZ Posto', 'documento': CNPJ, 'parcelas': 1,
                 'parcelas_identificadas': True, 'categoria': 'Combustível', 'data': '2026-12-10',
                 'descricao': 'ZZ abastecimento', 'tentativas': 1, 'anexo': 'imagem'}
SEM_VALOR = dict(NOTA_COMPLETA, valor='', faltou=['valor'])
SEM_PARCELAS_E_CNPJ = dict(NOTA_COMPLETA, documento='', parcelas=1, parcelas_identificadas=False)

enviados = []
chamados = []


def envio_falso(numero, texto, **kw):
    enviados.append((numero, texto))
    return True, '{}'


class ChamadoFalso:
    def __init__(self, pk):
        self.id = self.pk = pk


def abrir_falso(cartao, gasto, ator):
    chamados.append(gasto)
    return ChamadoFalso(90000 + len(chamados))


def _cnpj_valido(base12):
    pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    numeros = base12
    for p in (pesos, [6] + pesos):
        resto = sum(int(n) * w for n, w in zip(numeros, p)) % 11
        numeros += str(0 if resto < 2 else 11 - resto)
    return numeros


CNPJ_DA_REDE = _cnpj_valido('091636020001')


def ultima():
    return enviados[-1][1] if enviados else ''


marcador = transaction.atomic()
marcador.__enter__()
try:
    executor = MigrationExecutor(connection)
    alvo = executor.loader.graph.leaf_nodes('cartoes')
    if executor.migration_plan(alvo):
        executor.migrate(alvo)

    assert not [1 for f in User.objects.filter(is_active=True).exclude(phone='').values_list('phone', flat=True)
                if cartoes_views._norm_br_phone(f) == '00900000303'], 'telefone do teste já usado no banco'
    dono = User.objects.create_user(username='zzrasc.dono', email='zzrasc.dono@exemplo-teste.local',
                                    password='S3nha!teste', first_name='ZZ', last_name='Rascunho', phone=TELEFONE)
    cartao = Cartao.objects.create(first4='4111', last4='0303', responsavel=dono, validade_mes=12,
                                   validade_ano=2030, bandeira='VISA')
    c = Client()
    memoria = InMemoryStorage()
    ia_da_vez = [NOTA_COMPLETA]

    def mandar(texto='', foto=False, **extra):
        corpo = {'telefone': TELEFONE, 'descricao': texto}
        if foto:
            corpo['foto_url'] = 'https://mmg.exemplo/nota.jpg'
        corpo.update(extra)
        r = c.post('/cartoes/api/gasto/', data=json.dumps(corpo), content_type='application/json',
                   HTTP_AUTHORIZATION=f'Bearer {TOKEN}')
        return r.status_code, (r.json() if r.status_code < 500 else {})

    def abertos():
        return RascunhoGasto.objects.filter(user=dono, status='ABERTO')

    with override_settings(CARTOES_API_TOKEN=TOKEN), \
            mock.patch.object(cartoes_views, 'enviar_texto', side_effect=envio_falso), \
            mock.patch.object(cartoes_views, 'analyze_expense', side_effect=lambda **kw: dict(ia_da_vez[0])), \
            mock.patch.object(cartoes_views, '_baixar_comprovante', return_value=(JPEG, 'image/jpeg')), \
            mock.patch.object(cartoes_views, 'abrir_chamado_do_gasto', side_effect=abrir_falso), \
            mock.patch.object(Gasto._meta.get_field('foto'), 'storage', memoria), \
            mock.patch.object(RascunhoGasto._meta.get_field('comprovante'), 'storage', memoria):

        print('== NOTA COMPLETA: ABRE DIRETO, COMO ANTES ==')
        antes, n_env = Gasto.objects.count(), len(enviados)
        st, j = mandar(foto=True)
        t('200 com o chamado aberto', st == 200 and j.get('success') and j.get('ticket_id'), (st, j))
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('gasto com valor, à vista e CNPJ', g and str(g.valor) == '128.90' and g.parcelas == 1
          and g.documento_estabelecimento == CNPJ, g and (g.valor, g.parcelas, g.documento_estabelecimento))
        t('sem rascunho e sem mensagem do robô', not abertos().exists() and len(enviados) == n_env
          and Gasto.objects.count() == antes + 1)

        print('\n== FALTA O VALOR: PERGUNTA E NÃO ABRE ==')
        ia_da_vez[0] = SEM_VALOR
        antes, n_ch = Gasto.objects.count(), len(chamados)
        st, j = mandar(foto=True)
        t('200 "Mensagem enviada ao cliente" (como na escolha do cartão)',
          st == 200 and j.get('mensagem') == 'Mensagem enviada ao cliente' and j.get('aguardando_informacao'), j)
        t('diz que falta só o valor', j.get('pendente') == ['valor'], j.get('pendente'))
        t('a mensagem fala do valor e do cancelar', 'Valor total' in ultima() and 'Parcelas' not in ultima()
          and 'cancelar' in ultima(), ultima())
        t('para o número de quem mandou', enviados[-1][0] == TELEFONE)
        t('nenhum gasto, nenhum chamado', Gasto.objects.count() == antes and len(chamados) == n_ch
          and j.get('ticket_id') is None)
        r = abertos().first()
        t('o rascunho guarda o que já veio e o comprovante', r and r.dados.get('documento') == CNPJ
          and r.dados.get('parcelas') == 1 and r.comprovante and r.comprovante_tipo == 'image/jpeg', r and r.dados)

        st, j = mandar('oi, tudo bem?')
        t('resposta sem nada útil: "Não entendi" e repete o que falta',
          j.get('aguardando_informacao') and 'Não entendi' in ultima() and 'Valor total' in ultima(), ultima())
        st, j = mandar('R$ 150,90')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('mandou o valor: abre o chamado', j.get('success') and j.get('ticket_id') and g
          and str(g.valor) == '150.90' and len(chamados) == n_ch + 1, j)
        t('com o comprovante guardado no rascunho', g and g.foto and g.origem == 'FOTO', g and (g.foto, g.origem))
        t('e o rascunho fica concluído, ligado ao gasto',
          RascunhoGasto.objects.filter(pk=r.pk, status='CONCLUIDO', gasto=g).exists())

        print('\n== FALTAM PARCELAS E CNPJ: PERGUNTA OS DOIS ==')
        ia_da_vez[0] = SEM_PARCELAS_E_CNPJ
        antes = Gasto.objects.count()
        st, j = mandar(foto=True)
        t('pendente: parcelas e CNPJ', j.get('pendente') == ['parcelas', 'documento'], j.get('pendente'))
        t('a mensagem lista os dois', 'Parcelas' in ultima() and 'CNPJ do fornecedor' in ultima()
          and 'Valor total' not in ultima(), ultima())
        st, j = mandar('3x')
        t('resposta parcial: anota e pede só o CNPJ', j.get('pendente') == ['documento']
          and 'Anotei: 3x' in ultima() and 'CNPJ do fornecedor' in ultima() and 'Parcelas (' not in ultima(), ultima())
        st, j = mandar('11.222.333/0001-82')
        t('CNPJ inválido: avisa e pede de novo', j.get('pendente') == ['documento'] and 'não confere' in ultima()
          and Gasto.objects.count() == antes, ultima())
        st, j = mandar(CNPJ_DA_REDE)
        t('CNPJ da própria Rede (quem comprou): recusa e pede o de quem vendeu',
          j.get('pendente') == ['documento'] and 'Rede Confiança' in ultima(), ultima())
        st, j = mandar('11222333000181')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('CNPJ certo (sem pontuação): abre, em 3x e com o CNPJ formatado', j.get('success') and g
          and g.parcelas == 3 and g.documento_estabelecimento == CNPJ, g and (g.parcelas, g.documento_estabelecimento))

        print('\n== SEM CNPJ: QUEM VENDEU NÃO INFORMOU (16/12/2026) ==')
        ia_da_vez[0] = dict(NOTA_COMPLETA, documento='')
        st, j = mandar(foto=True)
        t('a pergunta ensina a responder "sem CNPJ"', j.get('pendente') == ['documento'] and 'sem CNPJ' in ultima(), ultima())
        st, j = mandar('03.100.751/0001-75')
        t('CNPJ errado continua recusado, e lembra da saída', j.get('pendente') == ['documento']
          and 'não confere' in ultima() and 'sem CNPJ' in ultima(), ultima())
        antes = Gasto.objects.count()
        st, j = mandar('ainda não tenho o CNPJ, mando depois')
        t('"mando depois" não abre', j.get('pendente') == ['documento'] and Gasto.objects.count() == antes, j)
        st, j = mandar('sem cnpj 03.100.751/0001-75')
        t('"sem cnpj" junto de número errado não abre', j.get('pendente') == ['documento'] and Gasto.objects.count() == antes, j)
        st, j = mandar('Sem CNPJ')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('"Sem CNPJ" abre o chamado, com o comprovante', j.get('success') and j.get('ticket_id') and g
          and g.documento_estabelecimento == '' and g.foto and str(g.valor) == '128.90', j)
        t('a resposta da API e o gasto registram que foi sem documento', j.get('sem_documento') is True
          and g and g.ia_dados.get('sem_documento') is True, j)
        t('o chamado diz que quem lançou informou não ter', g and 'não informado por quem vendeu' in
          cartoes_views.linha_do_documento(g), g and cartoes_views.linha_do_documento(g))
        ia_da_vez[0] = dict(SEM_VALOR, documento='', parcelas_identificadas=False)
        mandar(foto=True)
        st, j = mandar('sem cnpj')
        t('com mais coisa faltando: anota e pede só o resto', j.get('pendente') == ['valor', 'parcelas']
          and 'Anotei: sem CNPJ' in ultima(), ultima())
        st, j = mandar('R$ 35,00 à vista, CNPJ 11.222.333/0001-81')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('se o CNPJ aparecer depois, vale ele', g and g.documento_estabelecimento == CNPJ
          and not j.get('sem_documento') and not g.ia_dados.get('sem_documento'), j)
        ia_da_vez[0] = SEM_VALOR
        mandar(foto=True)
        antes = Gasto.objects.count()
        st, j = mandar('sem cnpj')
        t('"sem CNPJ" não dispensa o valor', j.get('pendente') == ['valor'] and Gasto.objects.count() == antes, j)
        mandar('cancelar')
        ia_da_vez[0] = dict(NOTA_COMPLETA, documento='')
        st, j = mandar('Adesivos, vendedor não tem CNPJ', foto=True)
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('dito já junto da foto: abre direto', j.get('success') and g and g.documento_estabelecimento == '', j)
        ia_da_vez[0] = NOTA_COMPLETA
        st, j = mandar('sem cnpj', foto=True)
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('se o comprovante mostra o CNPJ, ele fica', g and g.documento_estabelecimento == CNPJ and not j.get('sem_documento'), j)
        ia_da_vez[0] = SEM_VALOR
        mandar(foto=True)
        st, j = mandar('R$ 20,00 CPF 529.982.247-25')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('CNPJ lido do comprovante não é trocado pela resposta', g and g.documento_estabelecimento == CNPJ,
          g and g.documento_estabelecimento)
        for frase, espera in (('sem cnpj', True), ('SEM O CPF', True), ('não tem cnpj', True), ('nao tenho o CNPJ', True),
                              ('CNPJ não informado', True), ('o vendedor não informou o cnpj', True), ('sem documento', True),
                              ('não tem', False), ('tem cnpj', False), ('não tenho agora o cnpj', False), ('cnpj amanhã', False),
                              ('material sem defeito', False), ('não sei se tem cnpj', False)):
            t(f'lê "{frase}" → {espera}', ler_texto(frase)['sem_documento'] is espera)

        print('\n== TUDO NUMA RESPOSTA SÓ ==')
        ia_da_vez[0] = dict(SEM_VALOR, documento='', parcelas_identificadas=False)
        st, j = mandar(foto=True)
        t('falta os três', j.get('pendente') == ['valor', 'parcelas', 'documento'], j.get('pendente'))
        st, j = mandar('1.234,56 à vista, CNPJ 11.222.333/0001-81')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('"1.234,56 à vista, CNPJ ..." completa e abre', j.get('success') and g and str(g.valor) == '1234.56'
          and g.parcelas == 1 and g.documento_estabelecimento == CNPJ, j)

        print('\n== O TEXTO DA PRIMEIRA MENSAGEM TAMBÉM VALE ==')
        ia_da_vez[0] = SEM_PARCELAS_E_CNPJ
        st, j = mandar('Material da loja, parcelado em 4x, CNPJ 11.222.333/0001-81', foto=True)
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('parcelas e CNPJ escritos junto da foto: abre direto', j.get('success') and g and g.parcelas == 4
          and g.documento_estabelecimento == CNPJ, j)

        print('\n== CANCELAR ==')
        ia_da_vez[0] = SEM_VALOR
        antes = Gasto.objects.count()
        mandar(foto=True)
        r = abertos().first()
        st, j = mandar('Cancelar')
        t('"cancelar" descarta o rascunho', j.get('cancelado') and RascunhoGasto.objects.get(pk=r.pk).status == 'CANCELADO')
        t('e avisa que nada foi aberto', 'Nenhum chamado' in ultima() and Gasto.objects.count() == antes, ultima())
        st, j = mandar('cancelar')
        t('cancelar sem nada pendente: avisa e não lança nada', 'Não há lançamento pendente' in ultima()
          and Gasto.objects.count() == antes, ultima())

        print('\n== EXPIRA EM 24 H ==')
        mandar(foto=True)
        r = abertos().first()
        RascunhoGasto.objects.filter(pk=r.pk).update(atualizado_em=timezone.now() - timedelta(hours=25))
        st, j = mandar('R$ 99,00')
        t('resposta depois de 24 h: avisa que expirou', j.get('rascunho_expirado') and 'expirou' in ultima(), ultima())
        t('o rascunho vira EXPIRADO e nada é lançado', RascunhoGasto.objects.get(pk=r.pk).status == 'EXPIRADO'
          and Gasto.objects.count() == antes)

        print('\n== COMPROVANTE NOVO COM RASCUNHO ABERTO ==')
        mandar(foto=True)
        velho = abertos().first()
        ia_da_vez[0] = NOTA_COMPLETA
        st, j = mandar(foto=True)
        t('é compra nova: abre e descarta o pendente', j.get('success') and
          RascunhoGasto.objects.get(pk=velho.pk).status == 'CANCELADO', j)

        print('\n== FOTO QUE NÃO CHEGOU ==')
        ia_da_vez[0] = dict(SEM_VALOR, documento='', parcelas_identificadas=False)
        with mock.patch.object(cartoes_views, '_baixar_comprovante', return_value=(None, None)):
            st, j = mandar('material', foto=True)
        t('pede a foto de novo ou os dados', 'Não consegui abrir o comprovante' in ultima()
          and 'Mande a foto de novo' in ultima() and j.get('aviso_comprovante'), ultima())
        mandar('cancelar')

        print('\n== IA VELHA (SEM A MARCA DE PARCELAS) ==')
        ia_da_vez[0] = {k: v for k, v in NOTA_COMPLETA.items() if k not in ('parcelas', 'parcelas_identificadas')}
        st, j = mandar(foto=True)
        t('sem parcelas lidas, pergunta (não assume à vista)', j.get('pendente') == ['parcelas'], j)
        st, j = mandar('2')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('"2" quando só faltam as parcelas: 2x', j.get('success') and g and g.parcelas == 2, j)

        print('\n== MERCADINHO PELA DESCRIÇÃO (14/12/2026) ==')
        ia_da_vez[0] = NOTA_COMPLETA
        st, j = mandar('Cesta para o MERCADINHO', foto=True)
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('lançado pela API com "mercadinho" na descrição: entra marcado', g and g.mercadinho and j.get('mercadinho') is True, j)
        ia_da_vez[0] = dict(SEM_VALOR)
        mandar(foto=True)
        st, j = mandar('R$ 150,90, é do mercadinho')
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('dito na resposta ao robô também vale', g and g.mercadinho, j)
        ia_da_vez[0] = NOTA_COMPLETA
        st, j = mandar('Compras no supermercado', foto=True)
        g = Gasto.objects.filter(pk=j.get('gasto_id')).first()
        t('"supermercado" não marca', g and g.mercadinho is False and j.get('mercadinho') is False, j)

finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
