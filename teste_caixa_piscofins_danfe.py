"""PIS/Cofins · DANFE em PDF da nota (/contagem-caixa/pis-cofins/nota/<id>/danfe/).

Pedido de 30/11/2026: "botão para baixar o PDF da nota no formato de DANFE de
verdade, igual ao conversor de XML para DANFE". O PDF sai do XML completo que o
portal guarda (NotaRecebida.xml_completo) pelo gerador do Financeiro
(financeiro/danfe.py, reportlab), sem serviço externo.

Cache LocMem e tudo numa transação desfeita: nada fica no banco, nada vai à rede.
"""
import base64
import os
import random
import re
import sys
import zlib
from datetime import datetime
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-danfe'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-danfe-2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from contagem_caixa.models import NotaRecebida
from financeiro import danfe

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK  {nome}')
    else:
        fail += 1
        print(f'  FALHA  {nome} {extra}')


def texto_do_pdf(pdf):
    """Junta os fluxos de conteúdo (comprimidos ou não) para procurar o texto desenhado."""
    partes = []
    for bruto in re.findall(rb'(?<!end)stream\r?\n(.*?)endstream', pdf, re.S):
        bruto = bruto.strip()
        if bruto.endswith(b'~>'):  # reportlab: ASCII85 + Flate
            try:
                bruto = base64.a85decode(bruto[2:-2] if bruto.startswith(b'<~') else bruto[:-2])
            except ValueError:
                pass
        try:
            partes.append(zlib.decompress(bruto))
        except zlib.error:
            partes.append(bruto)
    return b'\n'.join(partes)


def folhas(pdf):
    return len(re.findall(rb'/Type\s*/Page(?!s)', pdf))


NOSSO, FORN = '09163602002501', '12345678000190'
TZ = datetime.now().astimezone().tzinfo


def chave_nova():
    while True:
        corpo = '3219051234567800019055001' + ''.join(random.choice('0123456789') for _ in range(19))
        if not NotaRecebida.objects.filter(chave=corpo).exists():
            return corpo


def xml_nfe(chave, itens=3, protocolo=True, declaracao='<?xml version="1.0" encoding="UTF-8"?>'):
    dets = []
    for i in range(1, itens + 1):
        codigo = 'CODIGOMUITOLONGOSEMESPACO-12345' if i == 1 else f'P{i:03d}'
        dets.append(f'''<det nItem="{i}"><prod><cProd>{codigo}</cProd><cEAN>SEM GTIN</cEAN>
<xProd>Produto de teste número {i} com descrição comprida para quebrar a linha da coluna</xProd><NCM>85176299</NCM>
<CFOP>6102</CFOP><uCom>UN</uCom><qCom>2.0000</qCom><vUnCom>50.0000000000</vUnCom><vProd>100.00</vProd>
<cEANTrib>SEM GTIN</cEANTrib><uTrib>UN</uTrib><qTrib>2.0000</qTrib><vUnTrib>50.0000000000</vUnTrib><vDesc>5.00</vDesc>
<indTot>1</indTot></prod><imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST><modBC>3</modBC><vBC>95.00</vBC>
<pICMS>12.00</pICMS><vICMS>11.40</vICMS></ICMS00></ICMS><IPI><cEnq>999</cEnq><IPITrib><CST>50</CST><vBC>95.00</vBC>
<pIPI>5.00</pIPI><vIPI>4.75</vIPI></IPITrib></IPI></imposto><infAdProd>Lote ZZ-{i}</infAdProd></det>''')
    total = Decimal('95.00') * itens
    prot = (f'<protNFe versao="4.00"><infProt><tpAmb>1</tpAmb><verAplic>SVRS</verAplic><chNFe>{chave}</chNFe>'
            f'<dhRecbto>2019-05-03T09:10:11-03:00</dhRecbto><nProt>332190000123456</nProt><digVal>x</digVal>'
            f'<cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe>') if protocolo else ''
    return f'''{declaracao}<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><NFe><infNFe Id="NFe{chave}" versao="4.00">
<ide><cUF>32</cUF><cNF>00000901</cNF><natOp>Venda de mercadoria</natOp><mod>55</mod><serie>1</serie><nNF>901</nNF>
<dhEmi>2019-05-03T09:00:00-03:00</dhEmi><dhSaiEnt>2019-05-03T10:30:00-03:00</dhSaiEnt><tpNF>1</tpNF><tpAmb>1</tpAmb></ide>
<emit><CNPJ>{FORN}</CNPJ><xNome>ZZ DISTRIBUIDORA DE TESTE LTDA</xNome><enderEmit><xLgr>Rua das Flores</xLgr><nro>10</nro>
<xBairro>Centro</xBairro><xMun>Vitoria</xMun><UF>ES</UF><CEP>29000000</CEP><fone>2733334444</fone></enderEmit>
<IE>081234567</IE><IM>99887</IM><CRT>3</CRT></emit>
<dest><CNPJ>{NOSSO}</CNPJ><xNome>REDE CONFIANCA TELECOM LTDA</xNome><enderDest><xLgr>Rua das Palmeiras</xLgr><nro>710</nro>
<xBairro>Santa Lucia</xBairro><xMun>Vitoria</xMun><UF>ES</UF><CEP>29056210</CEP></enderDest><indIEDest>9</indIEDest></dest>
{''.join(dets)}
<total><ICMSTot><vBC>{total}</vBC><vICMS>{Decimal('11.40') * itens}</vICMS><vBCST>0.00</vBCST><vST>0.00</vST>
<vProd>{Decimal('100.00') * itens}</vProd><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vDesc>{Decimal('5.00') * itens}</vDesc>
<vII>0.00</vII><vIPI>{Decimal('4.75') * itens}</vIPI><vPIS>1.57</vPIS><vCOFINS>7.22</vCOFINS><vOutro>0.00</vOutro>
<vNF>{total + Decimal('4.75') * itens}</vNF><vTotTrib>33.10</vTotTrib></ICMSTot>
<ISSQNtot><vServ>40.00</vServ><vBC>40.00</vBC><vISS>2.00</vISS></ISSQNtot></total>
<transp><modFrete>0</modFrete><transporta><CNPJ>11222333000181</CNPJ><xNome>ZZ TRANSPORTES LTDA</xNome><IE>123456</IE>
<xEnder>Av. Central 100</xEnder><xMun>Serra</xMun><UF>ES</UF></transporta>
<veicTransp><placa>ABC1D23</placa><UF>ES</UF><RNTC>12345678</RNTC></veicTransp>
<vol><qVol>2</qVol><esp>CAIXA</esp><marca>ZZ</marca><nVol>1-2</nVol><pesoL>3.500</pesoL><pesoB>4.000</pesoB></vol>
<vol><qVol>1</qVol><esp>CAIXA</esp><pesoL>1.000</pesoL><pesoB>1.250</pesoB></vol></transp>
<cobr><fat><nFat>901</nFat><vOrig>300.00</vOrig><vDesc>0.00</vDesc><vLiq>300.00</vLiq></fat>
<dup><nDup>001</nDup><dVenc>2019-06-03</dVenc><vDup>150.00</vDup></dup><dup><nDup>002</nDup><dVenc>2019-07-03</dVenc><vDup>150.00</vDup></dup></cobr>
<infAdic><infAdFisco>Fisco ZZ</infAdFisco><infCpl>Pedido ZZ-777. Mercadoria de teste.</infCpl></infAdic>
</infNFe></NFe>{prot}</nfeProc>'''


marcador = transaction.atomic()
marcador.__enter__()
try:
    print('== O GERADOR (financeiro/danfe.py) ==')
    ch = chave_nova()
    pdf = danfe.gerar(xml_nfe(ch, itens=3))
    texto = texto_do_pdf(pdf)
    t('é PDF A4 retrato', pdf[:5] == b'%PDF-' and b'/MediaBox [ 0 0 595.2756 841.8898 ]' in pdf)
    t('uma folha para 3 itens', folhas(pdf) == 1, folhas(pdf))
    for rotulo, procurado in [
        ('quadro DANFE', b'(DANFE)'), ('chave formatada de 4 em 4', ' '.join(ch[i:i + 4] for i in range(0, 44, 4)).encode()),
        ('protocolo de autorização com data', b'332190000123456 - 03/05/2019 09:10:11'),
        ('emitente', b'ZZ DISTRIBUIDORA DE TESTE LTDA'), ('destinatário', b'REDE CONFIANCA TELECOM LTDA'),
        ('CNPJ do destinatário formatado', b'09.163.602/0025-01'), ('número 000.000.901', b'000.000.901'),
        ('série 001', b'001'), ('folha 1/1', b'1/1'), ('transportadora', b'ZZ TRANSPORTES LTDA'),
        ('placa', b'ABC1D23'), ('código ANTT', b'12345678'), ('volumes somados (2 + 1)', b'(3)'),
        ('peso bruto somado', b'5,25'), ('duplicata 002', b'(002)'), ('vencimento da duplicata', b'03/07/2019'),
        ('valor total da nota', b'(299,25)'), ('IPI do item', b'4,75'), ('desconto do item', b'5,00'),
        ('ISSQN', b'(2,00)'), ('inscrição municipal', b'99887'), ('dados adicionais', b'Pedido ZZ-777'),
        ('informação do fisco', b'Fisco ZZ'), ('informação adicional do produto', b'Lote ZZ-1'),
    ]:
        t(f'tem {rotulo}', procurado in texto)
    t('código de barras desenhado (muitas barras)', texto.count(b' re') > 150)
    t('código sem espaço maior que a coluna é quebrado', b'(CODIGOMUITOLONGOSEMESPACO-12345)' not in texto
      and b'CODIGOM' in texto)
    t('autorizada sem marca SEM VALOR FISCAL', b'SEM VALOR FISCAL' not in texto)

    pdf_muitos = danfe.gerar(xml_nfe(ch, itens=70))
    t('muitos itens continuam em mais folhas', folhas(pdf_muitos) >= 2, folhas(pdf_muitos))
    n_folhas = folhas(pdf_muitos)
    t('"FOLHA x/total" com o total certo', f'FOLHA {n_folhas}/{n_folhas}'.encode() in texto_do_pdf(pdf_muitos))

    texto_canc = texto_do_pdf(danfe.gerar(xml_nfe(ch), cancelada=True))
    t('cancelada sai com a marca CANCELADA', b'(CANCELADA)' in texto_canc)
    texto_sem = texto_do_pdf(danfe.gerar(xml_nfe(ch, protocolo=False)))
    t('sem protocolo avisa no quadro', b'SEM PROTOCOLO DE AUTORIZA' in texto_sem)
    t('XML com declaração ISO-8859-1 guardado como texto é lido',
      danfe.gerar(xml_nfe(ch, declaracao='<?xml version="1.0" encoding="ISO-8859-1"?>'))[:5] == b'%PDF-')
    t('XML em bytes com BOM é lido', danfe.gerar(('﻿' + xml_nfe(ch)).encode('utf-8'))[:5] == b'%PDF-')
    try:
        danfe.gerar('<resNFe xmlns="http://www.portalfiscal.inf.br/nfe"><chNFe>1</chNFe></resNFe>')
        t('resumo (sem infNFe) é recusado', False)
    except ValueError:
        t('resumo (sem infNFe) é recusado', True)

    print('\n== A TELA DA NOTA ==')
    chefe = User.objects.create_user(username='zzz.danfechefe', email='zzz.danfechefe@exemplo-teste.local',
                                     password='S3nha!teste', first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN',
                                     is_superuser=True)
    c = Client(HTTP_USER_AGENT='ZZ-Teste', REMOTE_ADDR='10.1.1.1')
    c.force_login(chefe)
    comum = dict(cnpj_destinatario=NOSSO, emitente_cnpj=FORN, emitente_nome='ZZ DISTRIBUIDORA DE TESTE LTDA',
                 serie='1', modelo='55', valor=Decimal('299.25'), emissao=datetime(2019, 5, 3, 9, tzinfo=TZ))
    completa = NotaRecebida.objects.create(chave=ch, numero='901', xml_completo=xml_nfe(ch), **comum)
    ch2 = chave_nova()
    resumo = NotaRecebida.objects.create(chave=ch2, numero='902', xml_resumo=f'<resNFe><chNFe>{ch2}</chNFe></resNFe>',
                                         **comum)
    ch3 = chave_nova()
    cancelada = NotaRecebida.objects.create(chave=ch3, numero='903', xml_completo=xml_nfe(ch3), situacao='CANCELADA',
                                            **comum)
    ch4 = chave_nova()
    quebrada = NotaRecebida.objects.create(chave=ch4, numero='904', xml_completo='<isto não é xml', **comum)

    url_danfe = f'/contagem-caixa/pis-cofins/nota/{completa.id}/danfe/'
    r = c.get(f'/contagem-caixa/pis-cofins/nota/{completa.id}/')
    corpo = r.content.decode()
    t('tela da nota abre', r.status_code == 200)
    t('botão "Baixar DANFE (PDF)" aponta para o PDF', 'Baixar DANFE (PDF)' in corpo and f'href="{url_danfe}"' in corpo)
    r = c.get(url_danfe)
    t('baixa o PDF', r.status_code == 200 and r['Content-Type'] == 'application/pdf' and r.content[:5] == b'%PDF-')
    t('nome DANFE-901.pdf como anexo', r['Content-Disposition'] == 'attachment; filename="DANFE-901.pdf"',
      r.get('Content-Disposition'))
    t('PDF é a DANFE desta nota', ' '.join(ch[i:i + 4] for i in range(0, 44, 4)).encode() in texto_do_pdf(r.content))

    r = c.get(f'/contagem-caixa/pis-cofins/nota/{resumo.id}/')
    corpo = r.content.decode()
    t('nota só com resumo não mostra o botão', 'Baixar DANFE (PDF)' not in corpo)
    t('… e avisa que falta o XML completo', 'DANFE indisponível' in corpo and 'falta o XML completo' in corpo)
    r = c.get(f'/contagem-caixa/pis-cofins/nota/{resumo.id}/danfe/', follow=True)
    t('pedir a DANFE dela volta para a nota com o aviso', r.redirect_chain
      and r.redirect_chain[-1][0].endswith(f'/pis-cofins/nota/{resumo.id}/')
      and 'sem ele não dá para gerar a DANFE' in r.content.decode())

    r = c.get(f'/contagem-caixa/pis-cofins/nota/{cancelada.id}/danfe/')
    t('cancelada baixa com a marca CANCELADA', r.status_code == 200 and b'(CANCELADA)' in texto_do_pdf(r.content))
    r = c.get(f'/contagem-caixa/pis-cofins/nota/{quebrada.id}/danfe/', follow=True)
    t('XML estragado não dá erro 500: volta com aviso', r.status_code == 200
      and 'Não foi possível montar a DANFE' in r.content.decode())
    t('nota inexistente: 404', c.get('/contagem-caixa/pis-cofins/nota/999999999/danfe/').status_code == 404)

    nfse = NotaRecebida.objects.create(chave=chave_nova() + '123456', numero='77', tipo_documento='NFSE',
                                       xml_completo='<NFSe><infNFSe/></NFSe>', **comum)
    r = c.get(f'/contagem-caixa/pis-cofins/nota/{nfse.id}/')
    t('NFS-e não ganha botão de DANFE', r.status_code == 200 and 'Baixar DANFE (PDF)' not in r.content.decode()
      and 'DANFE indisponível' not in r.content.decode())
    r = c.get(f'/contagem-caixa/pis-cofins/nota/{nfse.id}/danfe/')
    t('NFS-e pedida direto volta para a nota', r.status_code == 302)

    print('\n== QUEM PODE (a mesma regra de ver a nota) ==')
    sem = User.objects.create_user(username='zzz.danfesem', email='zzz.danfesem@exemplo-teste.local',
                                   password='S3nha!teste', first_name='ZZ', hierarchy='SUPERVISOR')
    cs = Client()
    cs.force_login(sem)
    t('sem acesso ao PIS/Cofins não vê a nota', cs.get(f'/contagem-caixa/pis-cofins/nota/{completa.id}/').status_code == 302)
    r = cs.get(url_danfe)
    t('… nem baixa a DANFE', r.status_code == 302 and r.get('Content-Type', '') != 'application/pdf')
    t('deslogado vai para o login', Client().get(url_danfe).status_code == 302)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
