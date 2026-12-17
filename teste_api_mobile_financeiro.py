"""API do app — módulo Financeiro (/api/mobile/v1/m/financeiro/), 30/11/2026.

Pedido: "todas as funções do /financeiro/ dentro do app", com a mesma regra de acesso (SUPERADMIN +
AcessoFinanceiro por área.ação e loja) e o LogFinanceiro registrando tudo, como na web.

- Entrada e menu: quem não tem acesso não vê o módulo; o menu é o da web, só com o que a pessoa abre.
- Títulos: lançar (parcelas, loja obrigatória para quem tem lojas, loja fora das liberadas), rateio por valor em
  R$ (soma tem de bater, a mensagem diz quanto falta), editar, cancelar, excluir, baixar com comprovante, baixa em
  lote, estornar; recorte por loja e por ação; anexo/comprovante por link assinado.
- Bancos (avulso, transferência, estorno), plano de contas, rastreabilidade, caixa das lojas, fechamento de caixa.
- NF-e: a SEFAZ é FALSA (transporte trocado e requests bloqueado — emitir é ato fiscal real) e a configuração
  do banco é zerada dentro da transação; sem a confirmação do app nada vai à SEFAZ; DANFE e XML por link.
Storage em memória, cache LocMem, push trocado por mock; tudo numa transação desfeita no fim.
"""
import io
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from unittest import mock
from urllib.parse import urlparse

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-fin-{n}'}
               for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests  # noqa: E402
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402
from lxml import etree  # noqa: E402
from PIL import Image  # noqa: E402

from financeiro import nfe  # noqa: E402
from financeiro.models import (AcessoFechamento, AcessoFinanceiro, Baixa, ContaBancaria, FechamentoCaixa,  # noqa: E402
                               LogFinanceiro, MovimentoBancario, PlanoConta, Titulo)
from financeiro.models_nfe import ConfiguracaoNFe, EmitenteNFe, ItemNotaFiscal, NotaFiscalEmitida  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/financeiro'
NS = nfe.NS


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


def png(nome='comprovante.png'):
    buf = io.BytesIO()
    Image.new('RGB', (40, 30), (14, 165, 233)).save(buf, 'PNG')
    return SimpleUploadedFile(nome, buf.getvalue(), content_type='image/png')


def cnpj_de(base12):
    d = [int(c) for c in base12]
    for tamanho in (12, 13):
        pesos = list(range(tamanho - 7, 1, -1)) + list(range(9, 1, -1))
        resto = sum(d[i] * pesos[i] for i in range(tamanho)) % 11
        d.append(0 if resto < 2 else 11 - resto)
    return ''.join(map(str, d))


MATRIZ, CLIENTE = cnpj_de('393939390001'), cnpj_de('445556660001')


def certificado(cnpj, senha=b'senha-teste'):
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'ZZ EMPRESA TESTE:{cnpj}')])
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(11).not_valid_before(datetime(2020, 1, 1)).not_valid_after(datetime.now() + timedelta(days=90))
            .sign(chave, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(b'zz', chave, cert, None, BestAvailableEncryption(senha))


class SefazFalsa:
    """Autoriza a nota e registra eventos, conferindo a assinatura — nunca sai daqui."""

    def __init__(self):
        self.chamadas, self.n = [], 0

    def _soap(self, corpo):
        return ('<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">'
                f'<soap:Body><nfeResultMsg>{corpo}</nfeResultMsg></soap:Body></soap:Envelope>').encode()

    def __call__(self, servico, uf, ambiente, corpo, config):
        self.chamadas.append((servico, uf, ambiente))
        raiz = etree.fromstring(corpo.encode('utf-8'))
        self.n += 1
        if servico == 'autorizacao':
            el = raiz.find(f'.//{{{NS}}}NFe')
            assert nfe.verificar_assinatura(el, 'infNFe')
            chave = el.find(f'{{{NS}}}infNFe').get('Id')[3:]
            prot = (f'<protNFe versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>ZZ</verAplic><chNFe>{chave}</chNFe>'
                    f'<dhRecbto>2026-11-30T10:00:00-03:00</dhRecbto><nProt>13226{self.n:010d}</nProt><digVal>x</digVal>'
                    '<cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe>')
            return self._soap(f'<retEnviNFe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><cStat>104</cStat>'
                              f'<xMotivo>Lote processado</xMotivo>{prot}</retEnviNFe>')
        if servico == 'evento':
            el = raiz.find(f'.//{{{NS}}}evento')
            assert nfe.verificar_assinatura(el, 'infEvento')
            tipo = el.find(f'.//{{{NS}}}tpEvento').text
            return self._soap(f'<retEnvEvento xmlns="{NS}" versao="1.00"><idLote>1</idLote><tpAmb>2</tpAmb>'
                              '<cOrgao>32</cOrgao><cStat>128</cStat><xMotivo>Lote de evento processado</xMotivo>'
                              '<retEvento versao="1.00"><infEvento><tpAmb>2</tpAmb><cOrgao>32</cOrgao><cStat>135</cStat>'
                              f'<xMotivo>Evento registrado e vinculado a NF-e</xMotivo><tpEvento>{tipo}</tpEvento>'
                              f'<nProt>13226{self.n:010d}</nProt></infEvento></retEvento></retEnvEvento>')
        raise AssertionError(f'serviço inesperado: {servico}')


def caminho(url):
    return urlparse(url).path


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()

memoria = InMemoryStorage(base_url='https://midia.exemplo-teste.local/')
sefaz = SefazFalsa()
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(Titulo._meta.get_field('anexo'), 'storage', memoria), \
            mock.patch.object(Baixa._meta.get_field('comprovante'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'), \
            mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(nfe, '_transporte_https', sefaz):
        loja_a = Sector.objects.create(name='Loja ZZ Fin App A')
        loja_b = Sector.objects.create(name='Loja ZZ Fin App B')

        def novo(apelido, hierarquia='PADRAO', setor=loja_a):
            return User.objects.create_user(
                username=f'zzfin.{apelido}', email=f'zzfin.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZFin{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

        chefe, ana, beto, caio, dani = (novo('chefe', 'SUPERADMIN'), novo('ana'), novo('beto'), novo('caio', setor=loja_b),
                                        novo('dani'))
        acesso = AcessoFinanceiro.objects.create(user=ana, permissoes=['pagar.editar', 'baixas.baixar'], concedido_por=chefe)
        acesso.lojas.set([loja_a])
        acesso_c = AcessoFinanceiro.objects.create(user=caio, permissoes=['pagar.ver'], concedido_por=chefe)
        acesso_c.lojas.set([loja_b])
        AcessoFechamento.objects.create(user=dani, papel='GESTOR', liberado_por=chefe)

        conta = ContaBancaria.objects.create(nome='ZZ Banco App', saldo_inicial=Decimal('1000'),
                                             data_saldo_inicial=timezone.localdate() - timedelta(days=60))
        conta2 = ContaBancaria.objects.create(nome='ZZ Banco App 2', data_saldo_inicial=timezone.localdate() - timedelta(days=60))
        despesa = PlanoConta.objects.create(codigo='998877001', nome='ZZ Despesa App', tipo='DESPESA', analitica=True)

        def entrar(u):
            r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

        cchefe, ca, cb, cc, cd = (entrar(u) for u in (chefe, ana, beto, caio, dani))

        def post(cliente, url, corpo=None, **kw):
            return cliente.post(url, corpo or {}, content_type='application/json', **kw)

        print('== ENTRADA E MENU ==')
        chaves = {m['chave'] for m in ca.get(f'{BASE}/modulos/').json()}
        t('quem tem AcessoFinanceiro vê o módulo', 'financeiro' in chaves, chaves)
        t('quem não tem não vê', 'financeiro' not in {m['chave'] for m in cb.get(f'{BASE}/modulos/').json()})
        t('e o servidor recusa (403)', cb.get(f'{M}/').status_code == 403)
        t('sem token: 401/403', Client().get(f'{M}/').status_code in (401, 403))
        t('só com o Fechamento entra', 'financeiro' in {m['chave'] for m in cd.get(f'{BASE}/modulos/').json()})
        j = ca.get(f'{M}/').json()
        itens = {i['chave']: i for g in j['menu'] for i in g['itens']}
        t('menu da web: a pagar, pagas e baixa de títulos', {'pagar', 'pagas', 'baixas'} <= set(itens), list(itens))
        t('menu sem o que não está liberado (receber, bancos, acessos, notas)',
          not ({'receber', 'bancos', 'acessos', 'notas'} & set(itens)))
        t('a pagar abre nativo; importar CSV abre o portal', itens['pagar']['rota'].startswith('/modulo/financeiro/titulos')
          and itens['importar']['rota'] is None and itens['importar']['caminho_web'] == '/financeiro/pagar/importar/')
        t('painel com a pagar e sem receber', j['pagar'] is not None and j['receber'] is None and j['somente'] is None)
        jd = cd.get(f'{M}/').json()
        t('só fechamento: o painel manda para o fechamento', jd['somente'] == 'fechamento'
          and {i['chave'] for g in jd['menu'] for i in g['itens']} >= {'fechamento'}, jd.get('somente'))
        jc = cchefe.get(f'{M}/').json()
        itens_c = {i['chave']: i for g in jc['menu'] for i in g['itens']}
        t('SUPERADMIN vê tudo, acessos e conciliação no portal', {'acessos', 'conciliacao', 'notas', 'bancos'} <= set(itens_c)
          and itens_c['acessos']['rota'] is None and itens_c['notas']['rota'] == '/modulo/financeiro/notas')

        print('\n== OPÇÕES ==')
        j = ca.get(f'{M}/opcoes/', {'tipo': 'PAGAR'}).json()
        t('lojas só as liberadas e loja obrigatória', [l['id'] for l in j['lojas']] == [loja_a.pk] and j['loja_obrigatoria'])
        t('plano de despesa ativo no formulário', any(p['id'] == despesa.pk for p in j['planos']))
        t('SUPERADMIN: loja não obrigatória', cchefe.get(f'{M}/opcoes/').json()['loja_obrigatoria'] is False)
        # 01/12/2026: "Depósito bancário" na forma e a sede administrativa (Escritório) nas linhas do rateio.
        t('forma "Depósito bancário" nas opções', {'valor': 'DEPOSITO', 'rotulo': 'Depósito bancário'} in j['formas'])
        t('rateio de quem tem lojas: só as liberadas, sem a sede', [l['id'] for l in j['lojas_rateio']] == [loja_a.pk], j['lojas_rateio'])
        sede = Sector.objects.filter(name__iregex=r'^\s*(escrit[oó]rio|sede\s+adm)').exclude(name__istartswith='loja').first() \
            or Sector.objects.create(name='Escritório')
        jr = cchefe.get(f'{M}/opcoes/').json()
        t('quem vê todas: a sede administrativa no topo do rateio (com o rótulo da web)',
          jr['lojas_rateio'] and jr['lojas_rateio'][0]['nome'].startswith('Sede administrativa')
          and sede.pk in [l['id'] for l in jr['lojas_rateio']] and sede.pk not in [l['id'] for l in jr['lojas']], jr['lojas_rateio'][:2])

        print('\n== LANÇAR ==')
        hoje = timezone.localdate()
        base = {'tipo': 'PAGAR', 'descricao': 'ZZ Aluguel app', 'valor': '300,00', 'vencimento': hoje.isoformat(),
                'loja': loja_a.pk, 'plano': despesa.pk, 'forma': 'BOLETO', 'pessoa_nome': 'ZZ Imobiliária'}
        r = post(ca, f'{M}/titulos/novo/', {**base, 'parcelas': 3})
        j = r.json()
        t('3 parcelas lançadas pela view da web', r.status_code == 201 and len(j['ids']) == 3, (r.status_code, j))
        parcelas = list(Titulo.objects.filter(pk__in=j.get('ids', [])).order_by('parcela'))
        t('valor dividido e mensal', [p.valor for p in parcelas] == [Decimal('100.00')] * 3
          and parcelas[1].vencimento.month != parcelas[0].vencimento.month)
        # 08/12/2026: "Outro intervalo (dias)" e "Escolher a data de cada parcela".
        t('opções trazem os intervalos novos', {'DIAS', 'DATAS'} <= {i['valor'] for i in jr['intervalos']}, jr['intervalos'])
        r = post(ca, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Dias app', 'pessoa_nome': 'ZZ Parcelas Ltda', 'parcelas': 2, 'intervalo': 'DIAS', 'intervalo_dias': '45'})
        dd = list(Titulo.objects.filter(pk__in=r.json().get('ids', [])).order_by('parcela'))
        t('outro intervalo: 45 dias entre as parcelas', r.status_code == 201 and len(dd) == 2
          and (dd[1].vencimento - dd[0].vencimento).days == 45, (r.status_code, r.content[:200]))
        r = post(ca, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Dias app', 'pessoa_nome': 'ZZ Parcelas Ltda', 'parcelas': 2, 'intervalo': 'DIAS', 'intervalo_dias': '0'})
        t('intervalo de 0 dias: recusado pela web', r.status_code == 400, r.status_code)
        d1, d2 = hoje + timedelta(days=3), hoje + timedelta(days=50)
        r = post(ca, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Datas app', 'pessoa_nome': 'ZZ Parcelas Ltda', 'parcelas': 2, 'intervalo': 'DATAS',
                                            'parcela_data': [d1.isoformat(), d2.isoformat()]})
        dd = list(Titulo.objects.filter(pk__in=r.json().get('ids', [])).order_by('parcela'))
        t('data de cada parcela', r.status_code == 201 and [x.vencimento for x in dd] == [d1, d2], (r.status_code, r.content[:200]))
        r = post(ca, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Datas app', 'pessoa_nome': 'ZZ Parcelas Ltda', 'parcelas': 2, 'intervalo': 'DATAS',
                                            'parcela_data': [d2.isoformat(), d1.isoformat()]})
        t('datas fora de ordem: recusado', r.status_code == 400 and 'ordem' in str(r.content), r.content[:200])
        r = post(ca, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Sem plano app', 'pessoa_nome': 'ZZ Parcelas Ltda', 'plano': ''})
        t('conta a pagar sem plano de contas: recusada (08/12/2026)', r.status_code == 400 and 'plano' in str(r.content).lower(), r.content[:200])
        reg = LogFinanceiro.objects.filter(objeto_tipo='titulo', objeto_id=str(parcelas[0].pk), acao='CRIAR').first()
        t('LogFinanceiro registra quem, de onde (rota da API) e o aparelho', reg and reg.usuario_id == ana.pk
          and reg.rota.startswith('/api/mobile/v1/m/financeiro/') and reg.usuario_setor == loja_a.name,
          reg and (reg.rota, reg.usuario_id))
        r = post(ca, f'{M}/titulos/novo/', {**base, 'loja': ''})
        t('sem loja (quem tem lojas): 400 com a frase da web', r.status_code == 400 and ('loja' in r.json()['erro'].lower() or 'centro de custo' in r.json()['erro'].lower()), r.content)
        r = post(ca, f'{M}/titulos/novo/', {**base, 'loja': loja_b.pk})
        t('loja fora das liberadas: 400', r.status_code == 400 and 'liberadas' in r.json()['erro'], r.content)
        r = post(ca, f'{M}/titulos/novo/', {**base, 'tipo': 'RECEBER'})
        t('a receber sem liberação: 403', r.status_code == 403)
        r = post(cc, f'{M}/titulos/novo/', {**base, 'loja': loja_b.pk})
        t('só ver: não lança (403)', r.status_code == 403)
        r = post(ca, f'{M}/titulos/novo/', {**base, 'valor': ''})
        t('sem valor: 400', r.status_code == 400 and 'valor' in r.json()['erro'])

        print('\n== RATEIO POR VALOR (R$) ==')
        rateio = {**base, 'loja': '', 'valor': '1.000,00', 'ratear': True, 'descricao': 'ZZ Internet rateada',
                  'rateio_loja': [loja_a.pk, loja_b.pk], 'rateio_valor': ['600,00', '300,00']}
        r = post(cchefe, f'{M}/titulos/novo/', rateio)
        t('soma não bate: 400 dizendo quanto falta', r.status_code == 400 and 'faltam R$ 100,00' in r.json()['erro'], r.content)
        r = post(cchefe, f'{M}/titulos/novo/', {**rateio, 'rateio_valor': ['600,00', '400,00']})
        j = r.json()
        rateado = Titulo.objects.filter(pk__in=j.get('ids', [])).first()
        t('rateio certo: um título só, com a parte de cada loja (a principal é a de maior parte)',
          r.status_code == 201 and len(j['ids']) == 1 and rateado.valor == Decimal('1000.00') and rateado.loja_id == loja_a.pk
          and sorted((x.loja_id, x.valor) for x in rateado.rateios.all())
          == sorted([(loja_a.pk, Decimal('600.00')), (loja_b.pk, Decimal('400.00'))]), (r.status_code, j))
        r = post(ca, f'{M}/titulos/novo/', {**rateio, 'rateio_valor': ['600,00', '400,00']})
        t('rateio com loja não liberada: 400', r.status_code == 400 and 'liberadas' in r.json()['erro'], r.content)
        r = post(cchefe, f'{M}/titulos/novo/', {**rateio, 'descricao': 'ZZ Internet sede app', 'valor': '200,00', 'forma': 'DEPOSITO', 'pessoa_nome': 'ZZ Provedor',
                                                 'rateio_loja': [sede.pk, loja_a.pk], 'rateio_valor': ['150,00', '50,00']})
        zs = Titulo.objects.filter(pk__in=r.json().get('ids', [])).first()
        t('rateio com a sede administrativa e "Depósito bancário" pelo app', r.status_code == 201 and zs and zs.forma == 'DEPOSITO'
          and zs.loja_id == sede.pk and {x.loja_id: x.valor for x in zs.rateios.all()} == {sede.pk: Decimal('150.00'), loja_a.pk: Decimal('50.00')},
          r.content[:300])
        # 07/12/2026: quem vê todas tem também os setores no rateio (grupo "Setores"); 02/12: "Outra loja (digitar)".
        setor_rh = Sector.objects.create(name='ZZ Setor RH App')
        jr = cchefe.get(f'{M}/opcoes/', {'tipo': 'PAGAR'}).json()
        grupos = {l['id']: l.get('grupo') for l in jr['lojas_rateio']}
        t('rateio de quem vê todas: setores no grupo "Setores", lojas em "Lojas", sede em "Sede"',
          grupos.get(setor_rh.pk) == 'Setores' and grupos.get(loja_a.pk) == 'Lojas' and grupos.get(sede.pk) == 'Sede'
          and jr['rateio_outra_loja'] and jr['pode_recorrente'], (grupos.get(setor_rh.pk), grupos.get(loja_a.pk)))
        t('filtro "Loja / setor": setores para quem vê todas, nada para quem tem lojas',
          setor_rh.pk in [x['id'] for x in jr['setores_filtro']] and ca.get(f'{M}/opcoes/').json()['setores_filtro'] == [])
        t('filtro de forma com "Sem forma informada"', {'valor': 'sem', 'rotulo': 'Sem forma informada'} in jr['formas_filtro'])
        r = post(cchefe, f'{M}/titulos/novo/', {**rateio, 'descricao': 'ZZ Frete outra loja app', 'valor': '300,00', 'pessoa_nome': 'ZZ Transportadora',
                                                 'rateio_loja': [loja_a.pk, 'outra', setor_rh.pk],
                                                 'rateio_outra': ['', 'ZZ Loja Parceira', ''],
                                                 'rateio_valor': ['100,00', '120,00', '80,00']})
        zo = Titulo.objects.filter(pk__in=r.json().get('ids', [])).first()
        t('rateio com loja digitada e setor pelo app (a loja do título é a cadastrada de maior parte)',
          r.status_code == 201 and zo and zo.loja_id == loja_a.pk
          and sorted((x.loja_id or 0, x.loja_nome, x.valor) for x in zo.rateios.all())
          == sorted([(loja_a.pk, '', Decimal('100.00')), (0, 'ZZ Loja Parceira', Decimal('120.00')),
                     (setor_rh.pk, '', Decimal('80.00'))]), r.content[:300])
        jo = cchefe.get(f'{M}/titulos/{zo.pk}/').json()
        t('detalhe devolve a loja digitada (id nulo, com o nome)',
          {'loja': {'id': None, 'nome': 'ZZ Loja Parceira'}, 'valor': 120.0} in jo['rateios'], jo['rateios'])
        r = post(cchefe, f'{M}/titulos/novo/', {**rateio, 'descricao': 'ZZ sem nome', 'valor': '100,00',
                                                 'rateio_loja': [loja_a.pk, 'outra'], 'rateio_outra': ['', ''],
                                                 'rateio_valor': ['50,00', '50,00']})
        t('"outra" sem o nome: 400 com a frase da web', r.status_code == 400 and 'nome da outra loja' in r.json()['erro'], r.content)
        jf = cchefe.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'loja': setor_rh.pk}).json()
        t('lista filtrada pelo setor traz o rateado para ele', [x['id'] for x in jf['resultados']] == [zo.pk], jf.get('resultados'))
        # 03/12/2026: conta recorrente (1 parcela só).
        r = post(cchefe, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Recorrente app', 'pessoa_nome': 'ZZ Recorrente Ltda', 'recorrente': True, 'parcelas': 2})
        t('recorrente com 2 parcelas: 400 da web', r.status_code == 400 and 'Recorrente' in r.json()['erro'], r.content)
        r = post(cchefe, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Recorrente app', 'pessoa_nome': 'ZZ Recorrente Ltda', 'recorrente': True})
        t('recorrente lançada pelo app', r.status_code == 201 and 'volta todo mês' in r.json()['mensagem'], r.content[:300])

        print('\n== LISTA E RECORTE ==')
        j = ca.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': 'ZZ'}).json()
        ids = {x['id'] for x in j['resultados']}
        t('ana vê os da loja A (dela e o rateado)', {p.pk for p in parcelas} <= ids and rateado.pk in ids, ids)
        item = next(x for x in j['resultados'] if x['id'] == rateado.pk)
        t('lista mostra as partes do rateio', sorted(r_['valor'] for r_ in item['rateios']) == [400.0, 600.0], item['rateios'])
        t('totais da lista', j['totais']['n'] == len(ids) and j['pode_lancar'] is True)
        j = cc.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': 'ZZ'}).json()
        t('caio (loja B) vê só o rateado (tem parte da B)', {x['id'] for x in j['resultados']} == {rateado.pk}, j.get('resultados'))
        t('caio não abre título da loja A (404)', cc.get(f'{M}/titulos/{parcelas[0].pk}/').status_code == 404)
        t('a receber sem liberação: 403', ca.get(f'{M}/titulos/', {'tipo': 'RECEBER'}).status_code == 403)
        j = ca.get(f'{M}/titulos/', {'situacao': 'abertos', 'q': 'ZZ'}).json()
        t('baixa de títulos (sem tipo) para quem baixa', {p.pk for p in parcelas} <= {x['id'] for x in j['resultados']})
        t('caio não abre a baixa de títulos', cc.get(f'{M}/titulos/').status_code == 403)
        t('busca pelo nome', ca.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'q': 'Imobiliária'}).json()['total'] == 4)
        # 03/12/2026: Nº do lançamento (as parcelas dividem o número) e a busca "Nº 123".
        jn = ca.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': 'Imobiliária'}).json()
        numeros = {x['numero'] for x in jn['resultados'] if x['id'] in {p.pk for p in parcelas}}
        t('Nº do lançamento na lista (as 3 parcelas com o mesmo)', len(numeros) == 1 and None not in numeros, numeros)
        jn = ca.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': f'Nº {next(iter(numeros))}'}).json()
        t('busca "Nº 123" acha o lançamento', {p.pk for p in parcelas} <= {x['id'] for x in jn['resultados']})
        # 07/12/2026: filtro "Forma de pagamento" (prevista ou de alguma baixa; "sem" = sem forma).
        jf = ca.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': 'ZZ', 'forma': 'BOLETO'}).json()
        t('filtro de forma: só os de boleto', jf['total'] and all(x['forma'] == 'BOLETO' for x in jf['resultados'])
          and jf['filtro']['forma'] == 'BOLETO', jf.get('filtro'))
        t('filtro de forma "pix": nenhum (nada previsto nem baixado em PIX)',
          ca.get(f'{M}/titulos/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': 'ZZ', 'forma': 'PIX'}).json()['total'] == 0)
        # 050e9be5: Exportar (Excel com os filtros da tela), por link assinado.
        je = ca.get(f'{M}/titulos/exportar/', {'tipo': 'PAGAR', 'situacao': 'todos', 'q': 'Aluguel app'}).json()
        r = ca.get(caminho(je['url']))
        corpo_xlsx = b''.join(r.streaming_content) if r.status_code == 200 else b''
        from openpyxl import load_workbook
        linhas_x = list(load_workbook(io.BytesIO(corpo_xlsx)).active.iter_rows(values_only=True)) if corpo_xlsx else []
        t('exportar: link do .xlsx com os filtros (3 parcelas + total)', je['nome'].endswith('.xlsx') and r.status_code == 200
          and linhas_x and linhas_x[0][0] == 'Nº' and len([l for l in linhas_x[1:] if l[0]]) == 3, (r.status_code, len(linhas_x)))
        t('exportar fica no LogFinanceiro', LogFinanceiro.objects.filter(acao='EXPORTAR', usuario=ana).exists())
        t('exportar a receber sem liberação: 403', ca.get(f'{M}/titulos/exportar/', {'tipo': 'RECEBER'}).status_code == 403)

        print('\n== O TÍTULO ==')
        p1 = parcelas[0]
        j = ca.get(f'{M}/titulos/{p1.pk}/').json()
        t('detalhe com parcelas irmãs e botões da web', len(j['irmaos']) == 2 and j['pode']['baixar']
          and j['pode']['editar'] and not j['pode']['cancelar'] and j['historico'] is None, j.get('pode'))
        t('SUPERADMIN vê o histórico', cchefe.get(f'{M}/titulos/{p1.pk}/').json()['historico'])
        r = post(ca, f'{M}/titulos/{p1.pk}/editar/', {'descricao': 'ZZ Aluguel app (editado)'})
        p1.refresh_from_db()
        t('editar só a descrição mantém o resto', r.status_code == 200 and p1.descricao == 'ZZ Aluguel app (editado)'
          and p1.valor == Decimal('100.00') and p1.loja_id == loja_a.pk and p1.plano_id == despesa.pk, r.content)
        t('edição registrada', LogFinanceiro.objects.filter(objeto_tipo='titulo', objeto_id=str(p1.pk), acao='EDITAR',
                                                            usuario=ana).exists())
        r = ca.post(f'{M}/titulos/{p1.pk}/editar/', {'anexo': SimpleUploadedFile('boleto.pdf', b'%PDF-1.4 zz', 'application/pdf')})
        p1.refresh_from_db()
        t('anexo pelo app (arquivo)', r.status_code == 200 and p1.anexo and p1.anexo_nome == 'boleto.pdf', r.content)
        j = ca.get(f'{M}/titulos/{p1.pk}/').json()
        r = ca.get(caminho(j['anexo']))
        t('anexo abre pelo link assinado', r.status_code == 200 and b''.join(r.streaming_content).startswith(b'%PDF'))
        r = ca.post(f'{M}/titulos/{p1.pk}/editar/', {'anexo': SimpleUploadedFile('x.exe', b'MZ', 'application/octet-stream')})
        t('anexo de tipo não aceito: 400', r.status_code == 400 and 'Anexo aceito' in r.json()['erro'])

        print('\n== BAIXA ==')
        r = ca.post(f'{M}/titulos/{p1.pk}/baixar/', {'data': hoje.isoformat(), 'conta': conta.pk, 'forma': 'PIX',
                                                      'valor': '100,00', 'comprovante': png()})
        p1.refresh_from_db()
        baixa = p1.baixas.first()
        t('baixa com comprovante (foto)', r.status_code == 200 and p1.status == 'QUITADO' and baixa and baixa.comprovante,
          r.content)
        t('baixa gera movimento no banco (pagar = saída)', MovimentoBancario.objects.filter(baixa=baixa, valor=Decimal('-100.00')).exists())
        j = ca.get(f'{M}/titulos/{p1.pk}/').json()
        r = ca.get(caminho(j['baixas'][0]['comprovante']))
        t('comprovante abre dentro do app', r.status_code == 200 and r['Content-Type'].startswith('image/'), r.status_code)
        r = ca.post(f'{M}/titulos/{p1.pk}/baixar/', {'data': hoje.isoformat(), 'conta': conta.pk, 'forma': 'PIX', 'valor': '1'})
        t('baixar título quitado: 400 da regra', r.status_code == 400, r.content)
        # 07/12/2026 (web): título com forma indicada baixa nela; só o título sem forma pede a forma.
        r = post(cchefe, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Sem forma app', 'pessoa_nome': 'ZZ Sem Forma', 'forma': ''})
        sem_forma = Titulo.objects.get(pk=r.json()['ids'][0])
        r = post(ca, f'{M}/titulos/{sem_forma.pk}/baixar/', {'data': hoje.isoformat(), 'conta': conta.pk, 'valor': '10'})
        t('título sem forma indicada, baixa sem forma: 400', r.status_code == 400 and 'forma' in r.json()['erro'], r.content[:200])
        r = post(ca, f'{M}/baixas/{baixa.pk}/estornar/', {'motivo': 'errado'})
        t('estornar sem liberação: 403', r.status_code == 403)
        r = post(cchefe, f'{M}/baixas/{baixa.pk}/estornar/', {'motivo': ''})
        t('estornar sem motivo: 400', r.status_code == 400, r.content)
        r = post(cchefe, f'{M}/baixas/{baixa.pk}/editar/', {'observacao': 'ZZ corrigida'})
        baixa.refresh_from_db()
        t('editar baixa mantém valor e conta', r.status_code == 200 and baixa.observacao == 'ZZ corrigida'
          and baixa.valor == Decimal('100.00') and baixa.conta_id == conta.pk, r.content)
        j = ca.get(f'{M}/baixas/', {'tipo': 'PAGAR'}).json()
        t('pagas do mês com a baixa', any(b['id'] == baixa.pk for b in j['resultados']) and j['total'] >= 100, j.get('total'))
        # 08/12/2026: "Exportar" de /financeiro/pagas/ (link assinado do Excel com os filtros).
        jx = ca.get(f'{M}/baixas/exportar/', {'tipo': 'PAGAR', 'q': 'ZZ'}).json()
        r = ca.get(caminho(jx['url']))
        corpo_xlsx = b''.join(r.streaming_content) if r.status_code == 200 else b''
        linhas_x = list(load_workbook(io.BytesIO(corpo_xlsx)).active.iter_rows(values_only=True)) if corpo_xlsx else []
        t('exportar pagas: .xlsx com a baixa', jx['nome'].startswith('contas-pagas') and r.status_code == 200
          and linhas_x and linhas_x[0][0] == 'Data do pagamento' and len(linhas_x) >= 2, (r.status_code, linhas_x[:2]))
        t('exportar recebidas sem liberação: 403', ca.get(f'{M}/baixas/exportar/', {'tipo': 'RECEBER'}).status_code == 403)
        r = post(cchefe, f'{M}/baixas/{baixa.pk}/estornar/', {'motivo': 'ZZ pagamento duplicado'})
        p1.refresh_from_db()
        t('estornou: título volta a ficar em aberto', r.status_code == 200 and p1.status == 'ABERTO', r.content)
        # 02/12/2026: baixa pelo valor pago — pago a mais vira juros; a menos com "quitar" vira desconto.
        r = post(cchefe, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Pago app', 'valor': '100,00'})
        pg1 = Titulo.objects.get(pk=r.json()['ids'][0])
        r = post(ca, f'{M}/titulos/{pg1.pk}/baixar/', {'data': hoje.isoformat(), 'conta': conta.pk, 'forma': 'PIX', 'pago': '105,00'})
        b1 = pg1.baixas.first()
        pg1.refresh_from_db()
        t('pago a mais: quita e a diferença vira juros', r.status_code == 200 and pg1.status == 'QUITADO' and b1
          and b1.valor == Decimal('100.00') and b1.juros == Decimal('5.00'), r.content)
        r = post(cchefe, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Pago menos app', 'valor': '100,00'})
        pg2 = Titulo.objects.get(pk=r.json()['ids'][0])
        r = post(ca, f'{M}/titulos/{pg2.pk}/baixar/', {'data': hoje.isoformat(), 'conta': conta.pk, 'forma': 'PIX',
                                                        'pago': '90,00', 'quitar': True})
        b2 = pg2.baixas.first()
        pg2.refresh_from_db()
        t('pago a menos com "quitar": a diferença vira desconto', r.status_code == 200 and pg2.status == 'QUITADO'
          and b2.valor == Decimal('100.00') and b2.desconto == Decimal('10.00'), r.content)
        r = post(cchefe, f'{M}/baixas/{b1.pk}/editar/', {'pago': '103,00', 'juros': '3,00'})
        b1.refresh_from_db()
        t('corrigir a baixa pelo valor pago', r.status_code == 200 and b1.valor == Decimal('100.00') and b1.juros == Decimal('3.00'),
          r.content)
        r = post(ca, f'{M}/titulos/baixar-lote/', {'titulos': [parcelas[1].pk, parcelas[2].pk], 'data': hoje.isoformat(),
                                                   'conta': conta.pk, 'forma': 'BOLETO'})
        t('baixa em lote', r.status_code == 200 and '2 título(s) baixado(s)' in r.json()['mensagem'], r.content)
        r = post(ca, f'{M}/titulos/baixar-lote/', {'titulos': [], 'conta': conta.pk})
        t('lote vazio: 400', r.status_code == 400)

        print('\n== CANCELAR E EXCLUIR ==')
        r = post(ca, f'{M}/titulos/{p1.pk}/cancelar/', {'motivo': 'ZZ não devido'})
        t('cancelar sem liberação: 403', r.status_code == 403)
        r = post(cchefe, f'{M}/titulos/{p1.pk}/cancelar/', {'motivo': 'x'})
        t('motivo curto: 400', r.status_code == 400)
        r = post(cchefe, f'{M}/titulos/{p1.pk}/cancelar/', {'motivo': 'ZZ não era devido'})
        p1.refresh_from_db()
        t('cancelado', r.status_code == 200 and p1.status == 'CANCELADO')
        r = post(cchefe, f'{M}/titulos/{p1.pk}/excluir/')
        t('título que teve baixa não se exclui', r.status_code == 400 and Titulo.objects.filter(pk=p1.pk).exists())
        r = post(cchefe, f'{M}/titulos/{rateado.pk}/excluir/')
        t('sem baixa: excluído', r.status_code == 200 and not Titulo.objects.filter(pk=rateado.pk).exists(), r.content)
        t('exclusão no LogFinanceiro', LogFinanceiro.objects.filter(acao='EXCLUIR', objeto_id=str(rateado.pk)).exists())

        print('\n== RATEAR DEPOIS ==')
        r = post(cchefe, f'{M}/titulos/novo/', {**base, 'descricao': 'ZZ Luz app', 'valor': '200'})
        luz = Titulo.objects.get(pk=r.json()['ids'][0])
        r = post(cchefe, f'{M}/titulos/{luz.pk}/ratear/', {'rateio_loja': [loja_a.pk, loja_b.pk], 'rateio_valor': ['150', '20']})
        t('ratear com soma errada: 400 com o que falta', r.status_code == 400 and 'faltam R$ 30,00' in r.json()['erro'], r.content)
        r = post(cchefe, f'{M}/titulos/{luz.pk}/ratear/', {'rateio_loja': [loja_a.pk, loja_b.pk], 'rateio_valor': ['150', '50']})
        luz.refresh_from_db()
        t('rateado depois: segue um título só com as partes', r.status_code == 200 and luz.valor == Decimal('200.00')
          and sorted(x.valor for x in luz.rateios.all()) == [Decimal('50.00'), Decimal('150.00')], r.content)
        j = cchefe.get(f'{M}/titulos/{luz.pk}/').json()
        t('detalhe traz o rateio e deixa refazer', len(j['rateios']) == 2 and j['pode']['ratear'], j.get('rateios'))
        r = post(cchefe, f'{M}/titulos/{luz.pk}/ratear/', {'tirar': True, 'loja': loja_b.pk})
        luz.refresh_from_db()
        t('tirar o rateio: fica numa loja só', r.status_code == 200 and not luz.rateios.exists() and luz.loja_id == loja_b.pk,
          r.content)

        print('\n== CAIXA DAS LOJAS ==')
        t('sem caixa.ver: 403', ca.get(f'{M}/caixa/').status_code == 403)
        j = cchefe.get(f'{M}/caixa/', {'loja': loja_a.pk}).json()
        blocos = {b['chave']: b for b in j['blocos']}
        t('blocos da loja (a pagar, pagas…)', j['loja']['id'] == loja_a.pk and {'pagar', 'pagas', 'receber'} <= set(blocos), list(blocos))

        print('\n== BANCOS ==')
        t('bancos sem liberação: 403', ca.get(f'{M}/bancos/').status_code == 403)
        j = cchefe.get(f'{M}/bancos/').json()
        t('contas com saldo', any(c['id'] == conta.pk for c in j['contas']) and j['pode_lancar'])
        r = post(cchefe, f'{M}/bancos/{conta.pk}/avulso/', {'data': hoje.isoformat(), 'valor': '12,34', 'sentido': 'saida',
                                                             'descricao': 'ZZ Tarifa app'})
        t('lançamento avulso (saída)', r.status_code == 200 and MovimentoBancario.objects.filter(
            conta=conta, valor=Decimal('-12.34'), descricao='ZZ Tarifa app').exists(), r.content)
        r = post(cchefe, f'{M}/bancos/{conta.pk}/transferir/', {'destino': conta2.pk, 'data': hoje.isoformat(), 'valor': '50'})
        t('transferência entre contas', r.status_code == 200 and MovimentoBancario.objects.filter(conta=conta2, valor=Decimal('50')).exists(),
          r.content)
        j = cchefe.get(f'{M}/bancos/{conta.pk}/').json()
        tarifa = next(m for m in j['movimentos'] if m['descricao'] == 'ZZ Tarifa app')
        da_baixa = next((m for m in j['movimentos'] if m['origem'] == 'BAIXA'), None)
        t('extrato com saldo corrente e o que dá para estornar', tarifa['estornavel'] and (da_baixa is None or not da_baixa['estornavel'])
          and j['saldo_anterior'] == 1000.0, (j['saldo_anterior'], da_baixa))
        r = post(cchefe, f'{M}/bancos/movimento/{tarifa["id"]}/estornar/', {'motivo': 'ZZ tarifa indevida'})
        t('estornar movimento', r.status_code == 200 and MovimentoBancario.objects.get(pk=tarifa['id']).estornado, r.content)
        # 04/12/2026: "Ajustar saldo" — a diferença vira "Ajuste manual de saldo" e a conta fica sinalizada.
        antes = conta.saldo()
        r = post(cchefe, f'{M}/bancos/{conta.pk}/saldo/', {'saldo': '5.000,00', 'data': hoje.isoformat(), 'motivo': 'ZZ extrato'})
        aj = MovimentoBancario.objects.filter(conta=conta, origem='SALDO').first()
        t('ajustar saldo: lança a diferença', r.status_code == 200 and aj and aj.valor == Decimal('5000.00') - antes
          and conta.saldo() == Decimal('5000.00'), r.content)
        j = cchefe.get(f'{M}/bancos/').json()
        cj = next(c for c in j['contas'] if c['id'] == conta.pk)
        t('conta sinalizada "Ajustado à mão" na lista e no extrato', cj['ajuste_manual'] and cj['ajuste_manual']['id'] == aj.pk
          and j['qtd_ajustadas'] >= 1 and cchefe.get(f'{M}/bancos/{conta.pk}/').json()['conta']['ajuste_manual'], cj.get('ajuste_manual'))
        r = post(cchefe, f'{M}/bancos/{conta.pk}/saldo/', {'saldo': '5000', 'data': hoje.isoformat()})
        t('mesmo saldo: 400 "nada a ajustar"', r.status_code == 400 and 'nada a ajustar' in r.json()['erro'], r.content)
        t('ajustar saldo sem bancos.lancar: 403', post(ca, f'{M}/bancos/{conta.pk}/saldo/', {'saldo': '1'}).status_code == 403)

        print('\n== PLANO DE CONTAS ==')
        t('plano sem liberação: 403', ca.get(f'{M}/plano/').status_code == 403)
        j = cchefe.get(f'{M}/plano/').json()
        t('lista o plano', any(p['id'] == despesa.pk for p in j['contas']) and j['pode_editar'])
        r = post(cchefe, f'{M}/plano/nova/', {'codigo': 'ZZ', 'nome': 'x'})
        t('código inválido: 400 da web', r.status_code == 400 and 'números' in r.json()['erro'], r.content)
        r = post(cchefe, f'{M}/plano/nova/', {'codigo': '998877002', 'nome': 'ZZ Receita App', 'tipo': 'RECEITA'})
        nova = PlanoConta.objects.filter(codigo='998877002').first()
        t('conta criada', r.status_code == 200 and nova and nova.tipo == 'RECEITA', r.content)
        r = post(cchefe, f'{M}/plano/{nova.pk}/ativar/')
        nova.refresh_from_db()
        t('desativada', r.status_code == 200 and not nova.ativa)

        print('\n== RASTREABILIDADE ==')
        t('sem liberação: 403', ca.get(f'{M}/auditoria/').status_code == 403)
        j = cchefe.get(f'{M}/auditoria/', {'q': 'ZZ', 'area': 'pagar'}).json()
        t('registros com filtro de área', j['total'] > 0 and all(r['area'] == 'pagar' for r in j['resultados'])
          and j['acoes'] and j['areas'])

        print('\n== FECHAMENTO DE CAIXA ==')
        ontem = (hoje - timedelta(days=1)).isoformat()
        t('sem acesso ao fechamento: 403', ca.get(f'{M}/fechamento/').status_code == 403)
        j = cd.get(f'{M}/fechamento/', {'data': ontem}).json()
        linha = next((l for l in j['linhas'] if l['loja']['id'] == loja_a.pk), None)
        t('gestor vê as lojas do dia', j['papel'] == 'GESTOR' and linha is not None and j['data'] == ontem)
        r = post(cd, f'{M}/fechamento/salvar/', {'data': ontem, 'loja': loja_a.pk, 'entradas': '1.234,50', 'sangrias': '100',
                                                 'renova_allied_qtd': '2', 'observacao': 'ZZ app'})
        f = FechamentoCaixa.objects.filter(loja=loja_a, data=ontem).first()
        if linha and linha['pode_alterar']:
            t('fechamento salvo pela web', r.status_code == 200 and f and f.entradas == Decimal('1234.50')
              and f.renova_allied_qtd == 2, r.content)
        else:
            t('prazo vencido: a web recusa', r.status_code == 400, r.content)
        r = post(cd, f'{M}/fechamento/salvar/', {'data': ontem, 'loja': loja_a.pk, 'renova_allied_qtd': 'dois'})
        t('quantidade inválida: 400', r.status_code == 400, r.content)
        r = post(cd, f'{M}/fechamento/bloquear/', {'data': ontem, 'loja': loja_a.pk, 'acao': 'bloquear'})
        t('bloquear o dia', r.status_code == 200 and FechamentoCaixa.objects.get(loja=loja_a, data=ontem).bloqueado, r.content)
        t('fechamento no LogFinanceiro', LogFinanceiro.objects.filter(area='fechamento', acao='BLOQUEAR', usuario=dani).exists())

        print('\n== NF-e (SEFAZ falsa) ==')
        ConfiguracaoNFe.objects.filter(pk=1).delete()          # o dev tem a configuração real: parte do zero
        config = ConfiguracaoNFe.atual()
        t('configuração zerada: desligada e em homologação', not config.ligado and config.ambiente == '2')
        emit = EmitenteNFe.objects.create(loja=loja_a, cnpj=MATRIZ, razao_social='ZZ REDE TELECOM LTDA', ie='083000002',
                                          crt='3', logradouro='Av B', numero='1', bairro='Praia',
                                          codigo_municipio='3205309', municipio='Vitoria', uf='ES', cep='29000000')
        nota = NotaFiscalEmitida.objects.create(
            emitente=emit, loja=loja_a, tipo_operacao='1', finalidade='1', natureza='Venda de mercadoria',
            dest_documento=CLIENTE, dest_nome='ZZ CLIENTE COMPRADOR LTDA', dest_ie='081234567', dest_ind_ie='1',
            dest_logradouro='Rua do Cliente', dest_numero='50', dest_bairro='Centro', dest_codigo_municipio='3205200',
            dest_municipio='Vila Velha', dest_uf='ES', dest_cep='29100000', presenca='1', ambiente='2', criado_por=chefe)
        ItemNotaFiscal.objects.create(nota=nota, ordem=1, codigo='A1', descricao='ZZ CAPA SILICONE', ncm='39269090',
                                      cfop='5102', quantidade=Decimal('10'), valor_unitario=Decimal('15'), cst_icms='00',
                                      aliquota_icms=Decimal('17'))
        t('notas sem liberação: 403', ca.get(f'{M}/notas/').status_code == 403)
        j = cchefe.get(f'{M}/notas/').json()
        t('lista com o rascunho e a configuração', any(n['id'] == nota.pk for n in j['resultados'])
          and j['config']['ligado'] is False and j['pode_emitir'])
        j = cchefe.get(f'{M}/notas/{nota.pk}/').json()
        t('rascunho: pode enviar, mas a emissão está desligada', j['pode']['enviar'] and j['pode']['enviar_motivo'] == 'Emissão desligada'
          and j['pode']['excluir'] and not j['pode']['cancelar'] and j['danfe'] and j['danfe_previa'], j.get('pode'))
        r = cchefe.get(caminho(j['danfe']))
        t('prévia da DANFE abre (PDF)', r.status_code == 200 and r['Content-Type'] == 'application/pdf')
        r = post(cchefe, f'{M}/notas/{nota.pk}/enviar/')
        t('sem a confirmação do app: 400 e nada vai à SEFAZ', r.status_code == 400 and sefaz.chamadas == [], r.content)
        r = post(cchefe, f'{M}/notas/{nota.pk}/enviar/', {'confirmacao': 'EMITIR'})
        t('emissão desligada: 400 com a frase da regra', r.status_code == 400 and 'desligada' in r.json()['erro']
          and sefaz.chamadas == [], r.content)
        nfe.guardar_certificado(config, certificado(MATRIZ), 'senha-teste')
        config.refresh_from_db()
        config.ligado = True
        config.resp_tec_cnpj, config.resp_tec_contato, config.resp_tec_email = MATRIZ, 'TI ZZ', 'ti@zz.local'
        config.save()
        r = post(cchefe, f'{M}/notas/{nota.pk}/enviar/', {'confirmacao': 'EMITIR'})
        nota.refresh_from_db()
        t('autorizada (SEFAZ falsa, homologação)', r.status_code == 200 and nota.status == 'AUTORIZADA'
          and 'autorizada' in r.json()['mensagem'] and sefaz.chamadas == [('autorizacao', 'ES', '2')], (r.content, nota.status))
        reg = LogFinanceiro.objects.filter(area='notas', acao='EMITIR', objeto_id=str(nota.pk)).first()
        t('emissão no LogFinanceiro pela rota do app', reg and reg.usuario_id == chefe.pk and '/api/mobile/' in reg.rota)
        j = cchefe.get(f'{M}/notas/{nota.pk}/').json()
        t('autorizada: cancelar, corrigir e lançar; DANFE e XML', j['pode']['cancelar'] and j['pode']['corrigir']
          and j['pode']['lancar'] and j['xml'] and not j['danfe_previa'] and j['previa_lancamento'], j.get('pode'))
        r = cchefe.get(caminho(j['danfe']))
        t('DANFE da autorizada', r.status_code == 200 and b''.join(r.streaming_content)[:4] == b'%PDF')
        r = cchefe.get(caminho(j['xml']))
        t('XML autorizado', r.status_code == 200 and b'nfeProc' in b''.join(r.streaming_content))
        t('download do XML registrado', LogFinanceiro.objects.filter(acao='EXPORTAR', objeto_id=str(nota.pk), usuario=chefe).exists())
        pre = j['previa_lancamento']
        r = post(cchefe, f'{M}/notas/{nota.pk}/lancar/', {
            'descricao': pre['descricao'], 'valor': str(pre['valor']), 'vencimento': pre['vencimento'], 'loja': loja_a.pk,
            'pessoa_nome': pre['pessoa_nome'], 'pessoa_documento': pre['pessoa_documento'], 'forma': 'BOLETO'})
        lancados = Titulo.objects.filter(nota_fiscal=nota)
        t('lançada em contas a receber (saída)', r.status_code == 201 and lancados.count() == 1
          and lancados.first().tipo == 'RECEBER' and lancados.first().origem == 'NFE', r.content)
        r = post(cchefe, f'{M}/notas/{nota.pk}/lancar/', {'descricao': 'x', 'valor': '1', 'vencimento': hoje.isoformat()})
        t('não lança duas vezes', r.status_code == 400 and 'já foi lançada' in r.json()['erro'])
        r = post(cchefe, f'{M}/notas/{nota.pk}/correcao/', {'correcao': 'ZZ Corrigir o endereco do destinatario para Rua do Cliente 50'})
        t('carta de correção registrada', r.status_code == 200 and 'Carta de correção' in r.json()['mensagem'], r.content)
        r = post(cchefe, f'{M}/notas/{nota.pk}/cancelar/', {'justificativa': 'ZZ cancelamento de teste do app mobile'})
        t('cancelar sem confirmação: 400', r.status_code == 400 and 'Confirme' in r.json()['erro'])
        r = post(cchefe, f'{M}/notas/{nota.pk}/cancelar/', {'justificativa': 'ZZ cancelamento de teste do app mobile',
                                                            'confirmacao': 'CANCELAR'})
        nota.refresh_from_db()
        t('cancelada na SEFAZ falsa', r.status_code == 200 and 'cancelada' in r.json()['mensagem'].lower(), (r.content, nota.status))
        t('só a SEFAZ falsa foi chamada', all(c[0] in ('autorizacao', 'evento') for c in sefaz.chamadas), sefaz.chamadas)
        r = post(cchefe, f'{M}/notas/{nota.pk}/excluir/')
        t('nota numerada não se exclui', r.status_code == 400 and NotaFiscalEmitida.objects.filter(pk=nota.pk).exists())
        r = post(cchefe, f'{M}/notas/importar-sefaz/', {'competencia': '2001-01'})
        t('puxar da SEFAZ (mês sem notas): aviso, sem erro', r.status_code == 200 and 'Nenhuma' in r.json()['mensagem'], r.content)
        r = cchefe.post(f'{M}/notas/importar-xml/', {})
        t('importar sem arquivo: 400', r.status_code == 400 and 'XML' in r.json()['erro'], r.content)
        r = cchefe.post(f'{M}/notas/importar-xml/', {'xml': SimpleUploadedFile('lixo.xml', b'<nada/>', 'text/xml')})
        t('XML que não é NF-e: resumo com erro', r.status_code == 200 and r.json()['conta']['erro'] == 1, r.content)

        print('\n== VENDAS: AGORA CRED E RENOVA (16/12/2026) ==')
        from vendas.models import PagamentoVenda, Venda, VendaProduto
        rita = novo('rita')
        AcessoFinanceiro.objects.create(user=rita, permissoes=['receber.ver'], concedido_por=chefe).lojas.set([loja_a])
        cr = entrar(rita)
        quando = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0)

        def vrec(cliente, loja):
            return Venda.objects.create(cliente_nome=cliente, cliente_cpf='52998224725', loja=loja, vendedor=ana,
                                        data_venda=quando, forma_pagamento='MISTO')
        va = vrec('ZZRec Agora', loja_a)
        PagamentoVenda.objects.create(venda=va, ordem=1, forma='AGORACRED', valor=Decimal('800'), contrato='ZZ43597')
        PagamentoVenda.objects.create(venda=va, ordem=2, forma='PIX', valor=Decimal('200'))
        VendaProduto.objects.create(venda=va, nome_produto='ZZ Galaxy Rec', valor_venda=Decimal('1000'), renova_alied=True,
                                    renova_alied_valor=Decimal('500'), renova_alied_pedido='ZZTC8878')
        vx = vrec('ZZRec Excluida', loja_a)
        VendaProduto.objects.create(venda=vx, nome_produto='ZZ Galaxy Rec', valor_venda=Decimal('1000'), renova_vini=True,
                                    renova_vini_valor=Decimal('70'), renova_codigo='ZZRV1', d1_excluido=True)
        vb = vrec('ZZRec Outra Loja', loja_b)
        PagamentoVenda.objects.create(venda=vb, forma='AGORACRED', valor=Decimal('50'), contrato='ZZ11122')
        tit = Titulo.objects.create(tipo='RECEBER', descricao='AGORACRED - ZZ43597', numero_documento='ZZ43597',
                                    valor=Decimal('800'), vencimento=timezone.localdate(), loja=loja_a)
        R = f'{M}/receber/vendas/'
        t('receber/vendas: sem receber.ver é 403', ca.get(R).status_code == 403 and cb.get(R).status_code == 403)
        r = cr.get(R, {'q': 'zzrec'})
        j = r.json() if r.status_code == 200 else {}
        por = {(x['venda']['id'], x['tipo']): x for x in j.get('resultados', [])}
        t('lista o Agora Cred e o Renova da loja liberada (não a outra loja)', r.status_code == 200
          and {(va.pk, 'AGORACRED'), (va.pk, 'RENOVA_ALIED'), (vx.pk, 'RENOVA_VINI')} <= set(por)
          and vb.pk not in {k[0] for k in por}, (r.status_code, list(por)))
        ag = por.get((va.pk, 'AGORACRED'), {})
        t('Agora Cred casa o título pelo contrato', ag.get('valor') == 800.0 and ag.get('numero') == 'ZZ43597'
          and (ag.get('titulo') or {}).get('id') == tit.pk and ag.get('lancar') is None, ag)
        al = por.get((va.pk, 'RENOVA_ALIED'), {})
        t('Renova Alied sem título; quem só vê não ganha o "lançar"', al.get('valor') == 500.0 and al.get('titulo') is None
          and al.get('lancar') is None and j.get('pode_lancar') is False, al)
        ex = por.get((vx.pk, 'RENOVA_VINI'), {})
        t('excluída no D-1 aparece e não soma', ex.get('excluida') is True and j['totais']['valor'] == 1300.0, (ex, j.get('totais')))
        t('filtro sem título e por tipo', {x['tipo'] for x in cr.get(R, {'q': 'zzrec', 'titulo': 'sem'}).json()['resultados']}
          == {'RENOVA_ALIED', 'RENOVA_VINI'} and [x['tipo'] for x in cr.get(R, {'q': 'zzrec', 'tipo': 'AGORACRED'}).json()['resultados']]
          == ['AGORACRED'])
        r = cchefe.get(R, {'q': 'zzrec', 'tipo': 'RENOVA_ALIED'})
        al = (r.json().get('resultados') or [{}])[0]
        t('quem edita a receber ganha o "lançar título" (a conta a receber preenchida no portal)', r.json().get('pode_lancar') is True
          and (al.get('lancar') or '').startswith('/financeiro/receber/?') and 'lancar_venda=' in al['lancar'], al.get('lancar'))
        u = urlparse(j.get('excel', ''))
        x = Client().get(u.path)
        corpo = b''.join(x.streaming_content) if getattr(x, 'streaming', False) else x.content
        t('Excel pelo link assinado', x.status_code == 200 and corpo[:2] == b'PK', (x.status_code, corpo[:60]))

        print('\n== NADA FICA PARA A WEB ==')
        t('API não deixa cookie de mensagens', 'messages' not in r.cookies)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
