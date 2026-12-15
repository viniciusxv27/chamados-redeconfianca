"""PIS/Cofins: baixar as notas em PDF (14/12/2026).

Pedido: "em /financeiro/pis-cofins/ — Permita baixar as Notas (em PDF)".

Cobre: a DANFE da NF-e e a NFS-e montada do XML; nota só com o resumo não tem PDF e diz por quê; o documento lançado
(nota ligada, XML anexado, PDF anexado, imagem); o pacote da aba com os filtros e o "NOTAS SEM PDF.txt"; as marcadas
(uma sai direto em PDF, várias em .zip); os botões na tela; e quem não tem acesso. Banco descartável; nada sai.
"""
import io
import zipfile
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-piscofins-pdf-'))
(PASTA / 'zz_piscofins_pdf_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-piscofins-pdf'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-piscofins-pdf-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_piscofins_pdf_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import date, datetime, timedelta  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from contagem_caixa import cnpj as receita  # noqa: E402
from contagem_caixa import pdf_notas  # noqa: E402
from contagem_caixa.models import DocumentoPisCofins, NotaRecebida  # noqa: E402
from financeiro.models import PlanoConta  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def com_digitos(base):
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        r = sum(int(d) * p for d, p in zip(base, pesos)) % 11
        base += '0' if r < 2 else str(11 - r)
    return base


consultas = []


def receita_falsa(v):
    consultas.append(v)
    return {'cnpj': receita.so_digitos(v), 'razao_social': f'ZZ FORNECEDOR {v[:4]} LTDA', 'nome_fantasia': '', 'situacao': 'ATIVA',
            'atividade': '', 'simples': False, 'municipio': '', 'uf': 'ES'}


receita.buscar = receita_falsa
A, B, NOSSO = com_digitos('111122220001'), com_digitos('333344440001'), com_digitos('555566660001')
loja = Sector.objects.create(name='Loja ZZ Lote')
chefe = User.objects.create_user(username='zz.pdf.chefe', email='zz.pdf.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Zz', last_name='Chefe', hierarchy='SUPERADMIN', is_superuser=True)
outro = User.objects.create_user(username='zz.pdf.outro', email='zz.pdf.outro@exemplo-teste.local', password='S3nha!teste', first_name='Zz')
plano = PlanoConta.objects.filter(ativa=True, analitica=True, tipo='DESPESA').first() \
    or PlanoConta.objects.create(codigo='9.99', nome='ZZ Despesa', tipo='DESPESA', analitica=True, ativa=True)
n_chave = 0


def nota(forn, numero, valor, emissao=date(2026, 11, 10), **kw):
    global n_chave
    n_chave += 1
    campos = {'chave': f'{n_chave:044d}', 'cnpj_destinatario': NOSSO, 'emitente_cnpj': forn, 'emitente_nome': 'ZZ EMITENTE',
              'numero': numero, 'valor': D(valor), 'xml_resumo': f'<resNFe>{numero}</resNFe>',
              'emissao': timezone.make_aware(datetime.combine(emissao, datetime.min.time()).replace(hour=12))}
    return NotaRecebida.objects.create(**{**campos, **kw})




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
    total = D('95.00') * itens
    prot = (f'<protNFe versao="4.00"><infProt><tpAmb>1</tpAmb><verAplic>SVRS</verAplic><chNFe>{chave}</chNFe>'
            f'<dhRecbto>2019-05-03T09:10:11-03:00</dhRecbto><nProt>332190000123456</nProt><digVal>x</digVal>'
            f'<cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe>') if protocolo else ''
    return f'''{declaracao}<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><NFe><infNFe Id="NFe{chave}" versao="4.00">
<ide><cUF>32</cUF><cNF>00000901</cNF><natOp>Venda de mercadoria</natOp><mod>55</mod><serie>1</serie><nNF>901</nNF>
<dhEmi>2019-05-03T09:00:00-03:00</dhEmi><dhSaiEnt>2019-05-03T10:30:00-03:00</dhSaiEnt><tpNF>1</tpNF><tpAmb>1</tpAmb></ide>
<emit><CNPJ>{A}</CNPJ><xNome>ZZ DISTRIBUIDORA DE TESTE LTDA</xNome><enderEmit><xLgr>Rua das Flores</xLgr><nro>10</nro>
<xBairro>Centro</xBairro><xMun>Vitoria</xMun><UF>ES</UF><CEP>29000000</CEP><fone>2733334444</fone></enderEmit>
<IE>081234567</IE><IM>99887</IM><CRT>3</CRT></emit>
<dest><CNPJ>{NOSSO}</CNPJ><xNome>REDE CONFIANCA TELECOM LTDA</xNome><enderDest><xLgr>Rua das Palmeiras</xLgr><nro>710</nro>
<xBairro>Santa Lucia</xBairro><xMun>Vitoria</xMun><UF>ES</UF><CEP>29056210</CEP></enderDest><indIEDest>9</indIEDest></dest>
{''.join(dets)}
<total><ICMSTot><vBC>{total}</vBC><vICMS>{D('11.40') * itens}</vICMS><vBCST>0.00</vBCST><vST>0.00</vST>
<vProd>{D('100.00') * itens}</vProd><vFrete>0.00</vFrete><vSeg>0.00</vSeg><vDesc>{D('5.00') * itens}</vDesc>
<vII>0.00</vII><vIPI>{D('4.75') * itens}</vIPI><vPIS>1.57</vPIS><vCOFINS>7.22</vCOFINS><vOutro>0.00</vOutro>
<vNF>{total + D('4.75') * itens}</vNF><vTotTrib>33.10</vTotTrib></ICMSTot>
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


NS_NFSE = 'http://www.sped.fazenda.gov.br/nfse'


def nfse_xml(chave, prest, nome, toma, valor, compet, numero, descricao):
    return (f'<NFSe versao="1.00" xmlns="{NS_NFSE}"><infNFSe Id="NFS{chave}"><nNFSe>{numero}</nNFSe>'
            f'<xTribNac>Serviço</xTribNac><dhProc>{compet}T10:00:00-03:00</dhProc>'
            f'<emit><CNPJ>{prest}</CNPJ><xNome>{nome}</xNome><email>pessoal@exemplo-teste.local</email></emit>'
            f'<valores><vLiq>{valor}</vLiq></valores><DPS versao="1.00"><infDPS Id="DPS1"><dhEmi>{compet}T09:00:00-03:00</dhEmi>'
            f'<serie>900</serie><dCompet>{compet}</dCompet><prest><CNPJ>{prest}</CNPJ></prest><toma><CNPJ>{toma}</CNPJ></toma>'
            f'<serv><cServ><xDescServ>{descricao}</xDescServ></cServ></serv>'
            f'<valores><vServPrest><vServ>{valor}</vServ></vServPrest></valores></infDPS></DPS></infNFSe></NFSe>')


c, co = Client(), Client()
c.force_login(chefe)
co.force_login(outro)
P = '/contagem-caixa/pis-cofins/'
DEZ = '?competencia=2026-11&visao=sefaz'


def abrir(r):
    return zipfile.ZipFile(io.BytesIO(r.content))


def anexo(r):
    return r['Content-Disposition'].split('"')[1]


danfe_ = nota(A, '901', '299.25', xml_completo=xml_nfe('3' * 44))
servico = nota(B, '77', '300.00', tipo_documento='NFSE', competencia=date(2026, 11, 1),
               xml_completo=nfse_xml('3205309' + '1' * 43, B, 'ZZ SERVIÇOS &amp; CIA &lt;LTDA&gt;', NOSSO, '300.00', '2026-11-10', '77', 'Manutenção &lt;b&gt; ' * 900))
resumo = nota(A, '55', '10.00')
quebrada = nota(A, '56', '10.00', xml_completo='<nfeProc><infNFe>')
cancelada = nota(A, '902', '1.00', situacao='CANCELADA', xml_completo=xml_nfe('4' * 44))

print('Uma nota')
r = c.get(f'{P}nota/{danfe_.pk}/pdf/')
t('NF-e: DANFE em PDF', r.status_code == 200 and r['Content-Type'] == 'application/pdf' and r.content[:5] == b'%PDF-' and anexo(r) == 'DANFE-901.pdf', r.get('Content-Disposition'))
r = c.get(f'{P}nota/{servico.pk}/pdf/')
t('NFS-e: PDF montado do XML, mesmo com texto comprido e sinais', r.status_code == 200 and r.content[:5] == b'%PDF-' and anexo(r) == 'NFSe-77.pdf')
try:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(r.content)) as pdf:
        texto = ''.join(p.extract_text() or '' for p in pdf.pages)
        t('… com número, prestador, tomador e valor, em mais de uma folha', len(pdf.pages) > 1 and all(
            x in texto for x in ('77', 'ZZ SERVIÇOS & CIA <LTDA>', receita.formatar(B), receita.formatar(NOSSO), 'R$ 300,00')), texto[:400])
except ImportError:
    print('  (pdfplumber não instalado: texto do PDF não conferido)')
r = c.get(f'{P}nota/{resumo.pk}/pdf/', follow=True)
t('só com o resumo: avisa o que falta', 'só há o resumo da SEFAZ' in r.content.decode())
t('XML quebrado: avisa, sem erro 500', c.get(f'{P}nota/{quebrada.pk}/pdf/').status_code == 302)
t('cancelada também sai', c.get(f'{P}nota/{cancelada.pk}/pdf/').status_code == 200)

print('Várias')
r = c.get(f'{P}pdfs/{DEZ}')
z = abrir(r)
t('a aba inteira em .zip', anexo(r) == 'notas_pdf_sefaz_2026-11.zip'
  and sorted(z.namelist()) == ['DANFE-901.pdf', 'DANFE-902.pdf', 'NFSe-77.pdf', 'NOTAS SEM PDF.txt'], z.namelist())
faltas = z.read('NOTAS SEM PDF.txt').decode('utf-8-sig')
t('as que faltam vêm listadas com o motivo', '55 · ZZ EMITENTE' in faltas and 'ciência' in faltas and '56' in faltas, faltas)
t('segue o filtro da aba', abrir(c.get(f'{P}pdfs/{DEZ}&doc=NFSE')).namelist() == ['NFSe-77.pdf'])
r = c.post(f'{P}pdfs/', {'competencia': '2026-11', 'notas': [danfe_.pk]})
t('uma marcada: o PDF direto', r['Content-Type'] == 'application/pdf' and anexo(r) == 'DANFE-901.pdf')
r = c.post(f'{P}pdfs/', {'competencia': '2026-11', 'notas': [danfe_.pk, servico.pk, 'x']})
t('várias marcadas: .zip só com elas', sorted(abrir(r).namelist()) == ['DANFE-901.pdf', 'NFSe-77.pdf'])
r = c.post(f'{P}pdfs/', {'competencia': '2026-11', 'notas': [resumo.pk]}, follow=True)
t('nenhuma com PDF: volta com o motivo', 'Nenhuma destas notas tem PDF' in r.content.decode() and 'ciência' in r.content.decode())
t('nomes repetidos não se cobrem', zipfile.ZipFile(io.BytesIO(pdf_notas.zipar([('a.pdf', b'1'), ('A.pdf', b'2')]))).namelist() == ['a.pdf', 'A (2).pdf'])

print('Documentos lançados')
from django.core.files.base import ContentFile  # noqa: E402
from PIL import Image  # noqa: E402
from contagem_caixa.models import FornecedorPisCofins  # noqa: E402
forn = FornecedorPisCofins.objects.create(cnpj=A, razao_social='ZZ FORNECEDOR')
foto = io.BytesIO()
Image.new('RGBA', (60, 80), 'red').save(foto, 'PNG')


def lancado(numero, nome='', conteudo=b''):
    d = DocumentoPisCofins(competencia=date(2026, 11, 1), tipo='NF', fornecedor=forn, numero=numero, valor=D('10'), registrado_por=chefe, nome_arquivo=nome)
    if nome:
        d.arquivo.save(nome, ContentFile(conteudo), save=False)
    d.save()
    return d


ligado, com_xml = lancado('1', 'nota1.xml', b'<x/>'), lancado('2', 'nota.xml', xml_nfe('5' * 44).encode())
com_pdf, com_foto, com_nada, com_txt = lancado('3', 'boleto.pdf', b'%PDF-1.4 zz'), lancado('4', 'recibo.png', foto.getvalue()), lancado('5'), lancado('6', 'x.heic', b'lixo')
NotaRecebida.objects.filter(pk=danfe_.pk).update(documento=ligado)
for d, nome in ((ligado, 'DANFE-901.pdf'), (com_xml, 'DANFE-901.pdf'), (com_pdf, 'boleto.pdf'), (com_foto, 'recibo.pdf')):
    r = c.get(f'{P}{d.pk}/pdf/')
    t(f'documento {d.numero}: {nome}', r.status_code == 200 and r.content[:5] == b'%PDF-' and anexo(r) == nome, r.get('Content-Disposition'))
t('PDF anexado sai como está', c.get(f'{P}{com_pdf.pk}/pdf/').content == b'%PDF-1.4 zz')
t('sem arquivo ou arquivo que não vira PDF: avisa', all(c.get(f'{P}{d.pk}/pdf/').status_code == 302 for d in (com_nada, com_txt)))
z = abrir(c.get(f'{P}pdfs/?competencia=2026-11'))
t('a lista inteira em .zip', sorted(z.namelist()) == ['DANFE-901 (2).pdf', 'DANFE-901.pdf', 'NOTAS SEM PDF.txt', 'boleto.pdf', 'recibo.pdf'], z.namelist())

print('Tela e acesso')
com_nada.delete()   # na tela o arquivo é obrigatório
h = c.get(f'/financeiro/pis-cofins/{DEZ}').content.decode()
t('aba das notas: PDF na linha, todos e marcadas', f'{P}nota/{servico.pk}/pdf/' in h and 'Baixar PDFs' in h and 'id="plPdf"' in h
  and 'sem PDF ainda' in h and f'{P}nota/{resumo.pk}/pdf/' not in h and '{#' not in h)
h = c.get('/financeiro/pis-cofins/?competencia=2026-11').content.decode()
t('aba dos lançados: PDF na linha e todos', f'{P}{com_xml.pk}/pdf/' in h and 'Baixar PDFs' in h)
t('tela da NFS-e tem o botão', 'id="nfBaixarNfse"' in c.get(f'{P}nota/{servico.pk}/').content.decode())
t('os XMLs continuam saindo', sorted(abrir(c.get(f'{P}xmls/{DEZ}')).namelist())[0].endswith('.xml'))
t('sem competência não quebra', c.get(f'{P}pdfs/').status_code == 302)
t('sem acesso ninguém baixa', all(co.get(u).status_code in (302, 403) for u in (
    f'{P}nota/{danfe_.pk}/pdf/', f'{P}{com_pdf.pk}/pdf/', f'{P}pdfs/{DEZ}')))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
