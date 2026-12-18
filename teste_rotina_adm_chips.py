"""/rotina-adm/guardiao/chips/ (09/12/2026): Chips e Películas com os consultores, na Visão Guardião.

Cobre:
- serial comparável: ICCID sem o "89" (como a IQ09 guarda), película sem zeros à esquerda; bip/colagem
  com separadores e repetidos;
- acesso igual às abas da Missão Guardião: sem acesso volta para a home; Visualizador vê e registra só a
  loja do setor principal (ignora ?loja=); Gestor e SUPERADMIN escolhem a loja; aba nova no menu da missão;
- entrega: vários ICCIDs de uma vez, chip × película conferidos, repetido/variante não entra duas vezes,
  item com outro consultor pede Transferir, consultor de outra loja não recebe, data futura não vale;
  película sem serial por quantidade; histórico (movimentos) de cada passo;
- transferência, devolução (lote parcial separa), baixa da película sem serial, entrega de novo do devolvido;
- divergências do espelho da Visão SAP (Postgres) a cada abertura, sem SAP: faturado sem Vivo GO, serial
  errado no Vivo GO, Vivo GO sem SAP (com o vendedor);
- conferência completa (vendas Vivo GO × SAP e estoque simulados): vendido pelo próprio consultor (CPF e
  nome), vendido por outro, Vivo GO sem SAP, fora do estoque sem venda, divergência que some quando o SAP é
  corrigido, SAP fora do ar não muda nada; tratar divergência (com evidência; não volta pelo mesmo motivo);
- resumo por consultor, filtros (consultor, tipo, situação, período, busca) e exportação .xlsx;
- renderização no computador e no celular: tabelas com data-rc-wrapped, rótulos para o modo celular.

Roda num sqlite descartável com cache LocMem; nada sai para a rede (o SAP é simulado).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-rotina-adm-chips-'))
(PASTA / 'zz_chips_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403

DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3',
                          'NAME': r'{PASTA}/banco.sqlite3'}}}}


class SemMigrations:
    def __contains__(self, item):
        return True

    def __getitem__(self, item):
        return None


MIGRATION_MODULES = SemMigrations()

USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-chips'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-chips-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_chips_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import io
from datetime import date, timedelta

import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from auditoria_sap.models import LinhaAuditoria
from rotina_adm import chips
from rotina_adm.models import AcessoRotinaAdm, ItemConsultor as I, MovimentoItemConsultor as M
from users.models import Sector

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


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()


def sem_sap(*a, **k):
    raise AssertionError('a abertura da tela não pode consultar o SAP')


mock.patch.object(chips, 'ler_vendas', sem_sap).start()
mock.patch.object(chips, 'ler_estoque', sem_sap).start()

ICCID = ['89551132369003622962', '89551132369003622970', '89551132369003622988', '89551132369003622996',
         '89551132369003623001']
PEL = ['220232620038061', '000220232630036634']


def ch(i):
    return chips.chave_de(ICCID[i])


with transaction.atomic():
    print('Serial comparável')
    t('ICCID perde o 89 (como a IQ09)', chips.chave_de('89551132369003622962') == '551132369003622962')
    t('IQ09 fica igual', chips.chave_de('551132369003622962') == '551132369003622962')
    t('película perde os zeros à esquerda', chips.chave_de('000220232630036634') == '220232630036634')
    t('parece ICCID: 20 dígitos e a forma da IQ09', chips.parece_iccid(ICCID[0]) and chips.parece_iccid('551132369003622962')
      and not chips.parece_iccid(PEL[0]))
    lidos = chips.ler_codigos(f' {ICCID[0]}\n{ICCID[1]}, 551132369003622962 ; {ICCID[1].lower()}\n\n')
    t('bip/colagem: separadores, repetido e variante do mesmo chip contam uma vez', lidos == [ICCID[0], ICCID[1]], lidos)

    gloria = Sector.objects.create(name='Loja Glória')
    serra = Sector.objects.create(name='Loja Serra Sede')
    escritorio = Sector.objects.create(name='Financeiro')

    def usuario(nome, hierarquia='PADRAO', setor=gloria, cpf=''):
        u = User.objects.create_user(username=f'zzch.{nome}', email=f'zzch.{nome}@exemplo-teste.local',
                                     password='S3nha!teste', first_name='Zzch', last_name=nome.title(), sector=setor,
                                     hierarchy=hierarquia, cpf=cpf)
        c = Client()
        c.force_login(u)
        return u, c

    chefe, cs = usuario('super', 'SUPERADMIN', escritorio)
    adm, ca = usuario('adm')
    ana, _ = usuario('ana', cpf='123.456.789-01')
    bia, _ = usuario('bia')
    carlos, _ = usuario('carlos', setor=serra)
    gestor, cg = usuario('gestor', setor=escritorio)
    outro, co = usuario('outro', setor=serra)
    AcessoRotinaAdm.objects.create(user=adm, papel='VISUALIZADOR')
    AcessoRotinaAdm.objects.create(user=gestor, papel='GESTOR')

    print('Acesso e aba')
    r = co.get('/rotina-adm/guardiao/chips/')
    t('sem acesso volta para a home', r.status_code == 302 and '/rotina-adm/' not in r['Location'], r.get('Location'))
    r = ca.get('/rotina-adm/guardiao/chips/')
    h = r.content.decode()
    t('Visualizador abre a aba da loja dele', r.status_code == 200 and 'Loja Glória' in h and 'Entrega ao consultor' in h, r.status_code)
    t('consultores = pessoas ativas da loja', 'Zzch Ana' in h and 'Zzch Bia' in h and 'Zzch Carlos' not in h)
    h = ca.get(f'/rotina-adm/guardiao/chips/?loja={serra.id}').content.decode()
    t('Visualizador ignora ?loja=', 'Zzch Ana' in h and 'Zzch Carlos' not in h)
    h = cg.get(f'/rotina-adm/guardiao/chips/?loja={serra.id}').content.decode()
    t('Gestor escolhe a loja', 'Zzch Carlos' in h and 'Zzch Ana' not in h and 'name="loja"' in h)
    h = cs.get(f'/rotina-adm/guardiao/chips/?pessoa={adm.id}&mes=2026-12').content.decode()
    t('SUPERADMIN vindo de outra aba (?pessoa=) cai na loja da pessoa', 'Zzch Ana' in h)
    h = ca.get('/rotina-adm/guardiao/').content.decode()
    menu = h[h.index('class="ra-menu"'):h.index('</nav>', h.index('class="ra-menu"'))] if 'class="ra-menu"' in h else ''
    abas_g = h[h.index('class="mg-abas"'):h.index('</nav>', h.index('class="mg-abas"'))] if 'class="mg-abas"' in h else ''
    t('"Gestão de Mercadorias" no menu de cima, ao lado da Missão Guardião (18/12/2026)', '/rotina-adm/guardiao/chips/' in menu
      and 'Gestão de Mercadorias' in menu and 'Missão Guardião' in menu and 'Chips e Películas' not in h, len(menu))
    t('e não é mais aba dentro da Missão Guardião', abas_g and 'guardiao/chips/' not in abas_g and 'Mercadorias' not in abas_g)
    h = ca.get('/rotina-adm/guardiao/chips/').content.decode()
    menu = h[h.index('class="ra-menu"'):h.index('</nav>', h.index('class="ra-menu"'))]
    t('na tela de Mercadorias o item dela fica marcado e não há as abas do Guardião',
      'ra-menu-it t-verde ativa' in menu and 'class="mg-abas"' not in h and '<h1>Gestão de Mercadorias</h1>' in h)
    t('cartão de entrega com os seis tipos', all(f'value="{v}"' in h for v in ('CHIP', 'PELICULA', 'APARELHO', 'ELETRO', 'ACESSOR', 'OUTRO')))

    print('Entrega')
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {
        'consultor': ana.id, 'tipo': 'CHIP', 'codigos': f'{ICCID[0]}\n{ICCID[1]}\n551132369003622962\n{PEL[0]}\nabc',
        'data': timezone.localdate().isoformat(), 'observacao': 'kit da semana'}, follow=True)
    h = r.content.decode()
    t('dois chips entregues à Ana', I.objects.filter(loja=gloria, consultor=ana, tipo='CHIP').count() == 2
      and '2 chips entregues a Zzch Ana' in h, h[:0])
    t('película no campo de chip e código curto recusados, com o motivo', 'não parece um ICCID' in h and 'curto demais' in h)
    item0 = I.objects.get(chave=ch(0))
    t('guarda código, chave, quem entregou e quando', item0.codigo == ICCID[0] and item0.entregue_por_id == adm.id
      and item0.situacao == 'COM_CONSULTOR' and item0.observacao == 'kit da semana')
    t('histórico: entrega para a Ana', list(M.objects.filter(item=item0).values_list('acao', 'para_id', 'por_id')) == [('ENTREGA', ana.id, adm.id)])
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'CHIP', 'codigos': ICCID[0]}, follow=True)
    t('item com outro consultor não entra de novo (use Transferir)', 'está com Zzch Ana: use Transferir' in r.content.decode()
      and I.objects.get(chave=ch(0)).consultor_id == ana.id)
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': ana.id, 'tipo': 'CHIP', 'codigos': ICCID[0]}, follow=True)
    t('já com o mesmo consultor: avisa', 'já está com este consultor' in r.content.decode())
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': carlos.id, 'tipo': 'CHIP', 'codigos': ICCID[2]}, follow=True)
    t('consultor de outra loja não recebe', not I.objects.filter(chave=ch(2)).exists() and 'Escolha o consultor' in r.content.decode())
    amanha = (timezone.localdate() + timedelta(days=1)).isoformat()
    ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': ana.id, 'tipo': 'CHIP', 'codigos': ICCID[2], 'data': amanha})
    t('data no futuro não vale', not I.objects.filter(chave=ch(2)).exists())
    ontem = timezone.localdate() - timedelta(days=1)
    ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'CHIP', 'codigos': f'{ICCID[2]} {ICCID[3]} {ICCID[4]}',
                                                     'data': ontem.isoformat()})
    t('três chips para a Bia, com a data de ontem', I.objects.filter(consultor=bia, tipo='CHIP').count() == 3
      and timezone.localtime(I.objects.get(chave=ch(2)).entregue_em).date() == ontem)
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'PELICULA', 'codigos': f'{PEL[0]}\n{PEL[1]}\n{ICCID[0]}'},
                follow=True)
    t('películas com serial entram; ICCID no campo de película é recusado', I.objects.filter(consultor=bia, tipo='PELICULA').count() == 2
      and 'é um ICCID de chip' in r.content.decode())
    t('película guarda a chave sem zeros', I.objects.filter(chave='220232630036634', codigo='000220232630036634').exists())
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'PELICULA', 'modo': 'quantidade',
                                                         'descricao': 'Película de vidro iPhone 15', 'quantidade': '10'}, follow=True)
    lote = I.objects.get(consultor=bia, codigo='')
    t('película sem serial: lote por quantidade', lote.quantidade == 10 and lote.chave == '' and lote.descricao == 'Película de vidro iPhone 15'
      and '10 películas' in r.content.decode())
    ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'PELICULA', 'modo': 'quantidade', 'descricao': '', 'quantidade': '3'})
    t('lote sem descrição não entra', I.objects.filter(codigo='').count() == 1)
    co.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': ana.id, 'tipo': 'CHIP', 'codigos': '89551132369003699999'})
    t('quem não tem acesso não registra', not I.objects.filter(chave='551132369003699999').exists())

    print('Transferência, devolução e baixa')
    item1 = I.objects.get(chave=ch(1))
    r = ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'transferir', 'itens': [item1.id], 'para': bia.id, 'observacao': 'troca de turno'},
                follow=True)
    item1.refresh_from_db()
    t('transfere da Ana para a Bia', item1.consultor_id == bia.id and 'transferido(s) para Zzch Bia' in r.content.decode())
    mov = M.objects.filter(item=item1, acao='TRANSFERENCIA').first()
    t('histórico da transferência (de, para, quem, por quê)', mov and mov.de_id == ana.id and mov.para_id == bia.id
      and mov.por_id == adm.id and mov.observacao == 'troca de turno')
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'devolver', 'itens': [lote.id], 'quantidade': '3'})
    lote.refresh_from_db()
    devolvido = I.objects.filter(codigo='', situacao='DEVOLVIDO').first()
    t('devolução parcial do lote separa as unidades', lote.quantidade == 7 and lote.situacao == 'COM_CONSULTOR'
      and devolvido and devolvido.quantidade == 3 and devolvido.consultor_id == bia.id)
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'baixar', 'itens': [lote.id], 'quantidade': '2'})
    lote.refresh_from_db()
    t('baixa da película sem serial como vendida', lote.quantidade == 5
      and I.objects.filter(codigo='', situacao='VENDIDO', quantidade=2).exists())
    r = ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'baixar', 'itens': [item0.id]}, follow=True)
    t('item com serial não se dá baixa à mão', I.objects.get(pk=item0.pk).situacao == 'COM_CONSULTOR'
      and 'a venda é achada sozinha' in r.content.decode())
    item4 = I.objects.get(chave=ch(4))
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'devolver', 'itens': [item4.id], 'observacao': 'sobrou'})
    item4.refresh_from_db()
    t('devolve o chip', item4.situacao == 'DEVOLVIDO')
    ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': ana.id, 'tipo': 'CHIP', 'codigos': ICCID[4]})
    item4.refresh_from_db()
    t('devolvido pode ser entregue de novo (mesma linha, histórico continua)', item4.situacao == 'COM_CONSULTOR'
      and item4.consultor_id == ana.id and list(M.objects.filter(item=item4).order_by('quando', 'id').values_list('acao', flat=True))
      == ['ENTREGA', 'DEVOLUCAO', 'ENTREGA'])
    serra_item = I.objects.create(loja=serra, tipo='CHIP', codigo='89551132369003655555', chave='551132369003655555',
                                  consultor=carlos, entregue_em=timezone.now())
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'devolver', 'itens': [serra_item.id]})
    t('Visualizador não mexe em item de outra loja', I.objects.get(pk=serra_item.pk).situacao == 'COM_CONSULTOR')

    print('Divergências do espelho da Visão SAP (sem consultar o SAP)')
    hoje = timezone.localdate()
    LinhaAuditoria.objects.create(chave='zz1', tipo_erro='VENDA NÃO ENCONTRADA NO VIVO GO', data_venda=hoje, pdv='GLÓRIA',
                                  serial_sap=ICCID[3], num_fat_sap='9116685783', produto_sap='SIM CARD 5G')
    LinhaAuditoria.objects.create(chave='zz2', tipo_erro='VENDA NÃO ENCONTRADA NO SAP', data_venda=hoje, pdv='GLÓRIA',
                                  id_venda='2768200', serial_vivogo=PEL[1], dados={'VENDEDOR': 'FULANO DE TAL'})
    LinhaAuditoria.objects.create(chave='zz3', tipo_erro='VENDA NÃO ENCONTRADA NO VIVO GO', data_venda=hoje, pdv='GLÓRIA',
                                  serial_sap='89551132369003688888', ativa=False)
    h = ca.get('/rotina-adm/guardiao/chips/').content.decode()
    i3, p1 = I.objects.get(chave=ch(3)), I.objects.get(chave='220232630036634')
    t('faturado no SAP sem venda no Vivo GO vira divergência da Bia', i3.situacao == 'DIVERGENTE' and i3.motivo == 'SAP_SEM_VIVOGO'
      and i3.consultor_id == bia.id and 'NF 9116685783' in i3.detalhe, (i3.situacao, i3.motivo, i3.detalhe))
    t('Vivo GO sem SAP, com o vendedor', p1.motivo == 'VIVOGO_SEM_SAP' and 'Fulano De Tal' in p1.detalhe
      and p1.venda_id == '2768200', p1.detalhe)
    t('a tela mostra as divergências', 'No SAP sem venda no Vivo GO' in h and 'No Vivo GO sem lançamento no SAP' in h
      and 'Tratar divergência' in h)
    t('histórico registra a divergência (conferência automática)', M.objects.filter(item=i3, acao='DIVERGENCIA', por__isnull=True).exists())
    t('o resto segue com o consultor (linha inativa do espelho não conta)', I.objects.get(chave=ch(0)).situacao == 'COM_CONSULTOR')

    print('Conferência completa (vendas Vivo GO × SAP e estoque simulados)')

    def venda(serial, vendedor, cpf='', status='ENCONTRADO', id_venda='2770001', nf='9116700001', dia=None):
        return {'PDV': 'GLÓRIA', 'ID_VENDA': id_venda, 'DATA_VENDA': dia or hoje, 'IMEI_ORIGINAL': serial, 'IMEI_CONSULTA': serial,
                'HEXADECIMAL_SAP': serial if status == 'ENCONTRADO' else None, 'VENDEDOR': vendedor, 'CPF_VENDEDOR': cpf,
                'NUM_FAT_SAP': nf if status == 'ENCONTRADO' else None, 'STATUS_LOCALIZACAO': status}

    vendas = [
        venda(ICCID[0], 'ZZCH ANA', '123.456.789-01'),                        # dela, pelo CPF
        venda(ICCID[1], 'JOAO DA SILVA', '999.888.777-66', id_venda='2770002'),  # chip transferido para a Bia, vendido por outro
        venda('000220232620038061', 'ZZCH BIA', id_venda='2770003'),           # película da Bia, pelo nome (sem CPF no cadastro)
    ]
    estoque = {chips.chave_de(ICCID[3]), chips.chave_de(ICCID[4])}
    pedidos = []

    def ler_vendas_falso(desde):
        pedidos.append(desde)
        return vendas

    with mock.patch.object(chips, 'ler_vendas', ler_vendas_falso), \
            mock.patch.object(chips, 'ler_estoque', lambda: (estoque, {chips.chave_de(ICCID[4]): ('YBSC001J2000', 'SIM CARD 5G')}, timezone.now())):
        r = ca.post('/rotina-adm/guardiao/chips/conferir/', {}, follow=True)
    h = r.content.decode()
    g = {k: I.objects.get(chave=k) for k in (ch(0), ch(1), ch(2), ch(3), ch(4), '220232620038061', '220232630036634')}
    t('lê as vendas desde a primeira entrega (menos 7 dias)', pedidos and pedidos[0] == ontem - timedelta(days=7), pedidos)
    t('vendido pela própria Ana (CPF) → Vendido', g[ch(0)].situacao == 'VENDIDO' and g[ch(0)].venda_id == '2770001'
      and g[ch(0)].venda_nf == '9116700001')
    t('vendido por outro → divergência ligada à Bia', g[ch(1)].situacao == 'DIVERGENTE' and g[ch(1)].motivo == 'VENDIDO_POR_OUTRO'
      and g[ch(1)].consultor_id == bia.id and 'Joao Da Silva' in g[ch(1)].detalhe, g[ch(1)].detalhe)
    t('película vendida pela Bia (nome) → Vendido', g['220232620038061'].situacao == 'VENDIDO')
    t('sem venda e fora do estoque → "Saiu do estoque do SAP sem venda"', g[ch(2)].motivo == 'FORA_DO_ESTOQUE')
    t('divergência do espelho continua enquanto a Visão SAP tiver a linha', g[ch(3)].motivo == 'SAP_SEM_VIVOGO')
    t('no estoque e sem venda → segue com o consultor, nome do produto vem do SAP',
      g[ch(4)].situacao == 'COM_CONSULTOR' and g[ch(4)].material == 'YBSC001J2000' and g[ch(4)].conferido_em is not None)
    t('mensagem com o resumo', 'Conferência com o SAP:' in h and 'venda(s) nova(s)' in h, h[:0])
    t('histórico: venda conciliada', M.objects.filter(item=g[ch(0)], acao='VENDA').exists())

    LinhaAuditoria.objects.filter(chave='zz1').update(ativa=False)
    vendas.append(venda(ICCID[3], 'ZZCH BIA', id_venda='2770009'))
    with mock.patch.object(chips, 'ler_vendas', lambda d: vendas), mock.patch.object(chips, 'ler_estoque', lambda: (estoque, {}, None)):
        res = chips.conferir([gloria])
    i3.refresh_from_db()
    t('corrigido no Vivo GO: a divergência some e vira venda', i3.situacao == 'VENDIDO' and res.get('vendidos') == 1, res)

    extra = ['89551132369003623019', '89551132369003623027']
    ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': ana.id, 'tipo': 'CHIP', 'codigos': ' '.join(extra)})
    vendas += [venda(extra[0], 'ZZCH ANA', '12345678901', status='NÃO ENCONTRADO NA SAP', id_venda='2770010'),
               venda(extra[1], 'ZZCH ANA', '12345678901', status='NÃO ENCONTRADO NA SAP', id_venda='2770011')]
    with mock.patch.object(chips, 'ler_vendas', lambda d: vendas), \
            mock.patch.object(chips, 'ler_estoque', lambda: (estoque | {chips.chave_de(extra[0])}, {}, None)):
        chips.conferir([gloria])
    e0, e1 = I.objects.get(chave=chips.chave_de(extra[0])), I.objects.get(chave=chips.chave_de(extra[1]))
    t('Vivo GO sem SAP e ainda no estoque → divergência', e0.motivo == 'VIVOGO_SEM_SAP' and 'não encontrado no SAP' in e0.detalhe
      and 'não pelo consultor' not in e0.detalhe, e0.detalhe)
    t('Vivo GO sem SAP mas já baixado do estoque → vendido (regra da Visão SAP)', e1.situacao == 'VENDIDO', (e1.situacao, e1.detalhe))

    with mock.patch.object(chips, 'ler_vendas', side_effect=chips.SapForaDoAr('Não deu para ler as vendas do SAP agora.')):
        antes = list(I.objects.order_by('id').values_list('situacao', 'motivo'))
        r = ca.post('/rotina-adm/guardiao/chips/conferir/', {}, follow=True)
    t('SAP fora do ar: avisa e não muda nada', 'Não deu para ler as vendas' in r.content.decode()
      and antes == list(I.objects.order_by('id').values_list('situacao', 'motivo')))
    t('conferência em segundo plano nunca roda em script de teste', chips.conferir_em_segundo_plano(gloria) is False)
    t('precisa conferir: não, acabou de conferir', chips.precisa_conferir(gloria) is False)
    I.objects.filter(chave=ch(4)).update(conferido_em=timezone.now() - timedelta(hours=3))
    t('precisa conferir: sim, passou de 2 horas', chips.precisa_conferir(gloria) is True)

    print('Tratar divergência')
    i2 = I.objects.get(chave=ch(2))
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'tratar', 'itens': [i2.id], 'resolucao': 'COM_CONSULTOR', 'observacao': ''})
    t('sem evidência não trata', I.objects.get(pk=i2.pk).situacao == 'DIVERGENTE')
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'tratar', 'itens': [i2.id], 'resolucao': 'COM_CONSULTOR',
                                                 'observacao': 'chip na gaveta; SAP ajustado'})
    i2.refresh_from_db()
    t('tratada: volta ao consultor, guarda o motivo tratado', i2.situacao == 'COM_CONSULTOR' and i2.tratado_motivo == 'FORA_DO_ESTOQUE')
    t('histórico do tratamento', M.objects.filter(item=i2, acao='TRATADA', por=adm, observacao__contains='chip na gaveta').exists())
    with mock.patch.object(chips, 'ler_vendas', lambda d: vendas), mock.patch.object(chips, 'ler_estoque', lambda: (estoque, {}, None)):
        chips.conferir([gloria])
    t('a conferência não volta a marcar o motivo já tratado', I.objects.get(pk=i2.pk).situacao == 'COM_CONSULTOR')
    i1 = I.objects.get(chave=ch(1))
    ca.post('/rotina-adm/guardiao/chips/acao/', {'acao': 'tratar', 'itens': [i1.id], 'resolucao': 'DEVOLVIDO', 'observacao': 'estorno'})
    t('tratar como devolvido', I.objects.get(pk=i1.pk).situacao == 'DEVOLVIDO')

    print('Resumo, filtros e exportação')

    def so_itens(html):
        return html.split('id="cpItens"')[1].split('id="cpHistorico"')[0]

    linhas = {l['consultor'].id: l for l in chips.resumo_por_consultor(list(I.objects.filter(loja=gloria)))}
    a, b = linhas[ana.id], linhas[bia.id]
    # Ana: ICCID 0 (vendido), 4 (em mãos) e os dois extras (vendidos: na última conferência nenhum está no estoque).
    t('Ana: 4 recebidos (3 vendidos, 1 em mãos)', (a['recebidos'], a['vendidos'], a['em_maos'], a['divergentes']) == (4, 3, 1, 0), a)
    t('Bia: chips + películas + lote em unidades', b['recebidos'] == 2 + 1 + 2 + 10 and b['vendidos'] == 1 + 1 + 2
      and b['devolvidos'] == 1 + 3 and b['divergentes'] == 1 and b['em_maos'] == 1 + 5, b)
    h = so_itens(ca.get('/rotina-adm/guardiao/chips/?situacao=DIVERGENTE').content.decode())
    t('filtro por situação', PEL[1] in h and ICCID[4] not in h)
    h = ca.get(f'/rotina-adm/guardiao/chips/?consultor={ana.id}&tipo=CHIP').content.decode()
    h = so_itens(h)
    t('filtro por consultor e tipo', ICCID[0] in h and ICCID[4] in h and ICCID[2] not in h and PEL[0] not in h)
    h = ca.get('/rotina-adm/guardiao/chips/?busca=551132369003622988').content.decode()
    h = so_itens(h)
    t('busca pela forma da IQ09 acha o ICCID', ICCID[2] in h and ICCID[0] not in h)
    h = ca.get(f'/rotina-adm/guardiao/chips/?de={hoje.isoformat()}&ate={hoje.isoformat()}&tipo=CHIP').content.decode()
    h = so_itens(h)
    t('filtro por período da entrega', ICCID[0] in h and ICCID[2] not in h)
    r = ca.get('/rotina-adm/guardiao/chips/exportar/?tipo=CHIP')
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    ws = wb['Itens']
    cab = [c.value for c in ws[1]]
    t('exporta .xlsx', r.status_code == 200 and 'spreadsheetml' in r['Content-Type'] and 'gestao-de-mercadorias-loja-gloria' in r['Content-Disposition'],
      r.get('Content-Disposition'))
    t('planilha com os chips filtrados e as colunas', ws.max_row == 1 + 7 and cab[:3] == ['Loja', 'Tipo', 'ICCID / serial']
      and 'Vendedor na venda' in cab, (ws.max_row, cab))
    t('aba de resumo por consultor', 'Resumo por consultor' in wb.sheetnames and wb['Resumo por consultor'].max_row >= 3)
    r = cg.get(f'/rotina-adm/guardiao/chips/exportar/?loja={serra.id}')
    t('Gestor exporta outra loja', openpyxl.load_workbook(io.BytesIO(r.content))['Itens'].max_row == 2)

    print('Renderização (computador e celular)')
    for quem, cli in (('SUPERADMIN', cs), ('loja', ca)):
        for tela, ua in (('computador', 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 Chrome/131 Safari/537.36'),
                         ('celular', 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36')):
            url = '/rotina-adm/guardiao/chips/' + (f'?loja={gloria.id}' if quem == 'SUPERADMIN' else '')
            r = cli.get(url, HTTP_USER_AGENT=ua)
            h = r.content.decode()
            tabelas = h.count('<table')
            t(f'{quem} no {tela}: abre, tabelas com data-rc-wrapped e rótulos do modo celular',
              r.status_code == 200 and tabelas == 2 and h.count('data-rc-wrapped="1"') == tabelas
              and 'data-rotulo="Consultor"' in h and '@media (max-width: 760px)' in h and '{#' not in h, (r.status_code, tabelas))
    h = cs.get(f'/rotina-adm/guardiao/chips/?loja={gloria.id}').content.decode()
    t('SUPERADMIN tem o seletor de loja e o botão de conferir', 'aria-label="Loja"' in h and 'Conferir com o SAP' in h)

    print('Outros produtos na entrega (18/12/2026)')
    IMEI = ['356789012345671', '356789012345689']
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': ana.id, 'tipo': 'APARELHO', 'descricao': ' Galaxy  A57 5G ',
                                                         'codigos': f'{IMEI[0]}\n{IMEI[1]}\n89551132369003688888'},
                follow=True)
    h = r.content.decode()
    aps = I.objects.filter(loja=gloria, tipo='APARELHO')
    t('smartphone com serial: um por IMEI, com o produto', aps.count() == 2 and set(aps.values_list('descricao', flat=True)) == {'Galaxy A57 5G'}
      and '2 smartphones entregues a Zzch Ana' in h, list(aps.values_list('codigo', 'descricao')))
    t('ICCID no campo de smartphone é recusado', 'é um ICCID de chip, não smartphone' in h)
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'ACESSOR', 'modo': 'quantidade',
                                                         'descricao': 'Carregador turbo USB-C 25W', 'quantidade': '4'}, follow=True)
    lote_a = I.objects.filter(loja=gloria, tipo='ACESSOR', codigo='').first()
    t('acessório sem serial: lote por quantidade', lote_a is not None and lote_a.quantidade == 4 and lote_a.consultor_id == bia.id
      and '4 acessórios &quot;Carregador turbo USB-C 25W&quot; entregues a Zzch Bia' in r.content.decode())
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'ELETRO', 'codigos': 'JBL5200001'}, follow=True)
    t('eletrônico com serial entra', I.objects.filter(loja=gloria, tipo='ELETRO', chave='JBL5200001').exists()
      and '1 eletrônico entregue a Zzch Bia' in r.content.decode())
    antes = I.objects.filter(loja=gloria).count()
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'CHIP', 'modo': 'quantidade',
                                                         'descricao': 'Chips', 'quantidade': '5'}, follow=True)
    t('chip não entra por quantidade', I.objects.filter(loja=gloria).count() == antes and 'Chip é sempre pelo ICCID' in r.content.decode())
    r = ca.post('/rotina-adm/guardiao/chips/entregar/', {'consultor': bia.id, 'tipo': 'XPTO', 'codigos': 'ABC123456'}, follow=True)
    t('tipo que não existe é recusado', I.objects.filter(loja=gloria).count() == antes and 'Escolha o que está entregando' in r.content.decode())
    lote_a.refresh_from_db()
    feitos, erros = chips.baixar([lote_a], adm, quantidade='1')
    t('baixa de acessório sem serial (parte do lote)', feitos == 1 and I.objects.filter(tipo='ACESSOR', situacao='VENDIDO', quantidade=1).exists())
    linhas = {l['consultor'].id: l for l in chips.resumo_por_consultor(list(I.objects.filter(loja=gloria)))}
    t('resumo conta por tipo', '2 smartphones' in linhas[ana.id]['tipos_txt'] and '4 acessórios' in linhas[bia.id]['tipos_txt']
      and '1 eletrônico' in linhas[bia.id]['tipos_txt'], (linhas[ana.id]['tipos_txt'], linhas[bia.id]['tipos_txt']))
    r = ca.get('/rotina-adm/guardiao/chips/exportar/')
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    cab_r = [c.value for c in wb['Resumo por consultor'][1]]
    t('exportar: resumo com uma coluna por tipo', all(n in cab_r for n in ('Chip', 'Película', 'Smartphone', 'Eletrônico', 'Acessório', 'Outro produto')), cab_r)

    transaction.set_rollback(True)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
