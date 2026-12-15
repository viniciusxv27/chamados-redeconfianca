"""Chamado de "Contas a Pagar" → título a pagar no Financeiro (tickets/conta_pagar.py).

Pedido: "em /tickets/8487/ — Nesse ticket como exemplo, da categoria 'Contas a
Pagar', deve ter um botão 'Importar Conta a Pagar', para o sistema
/financeiro/pagar/, com os dados que tem lá, e caso precise de mais informações
peça em um Pop Up mas tente pegar a maioria do chamado. (Somente chamados dessa
categoria)".

O que este teste cobre:

- a leitura do modelo da categoria (valor, vencimento, forma, PIX, quem recebe,
  CNPJ/CPF, empresa, filial → loja, texto solto) e do chamado 8487 de verdade;
- o botão só aparece na categoria Contas a Pagar e para quem lança contas a pagar;
- o pop-up vem preenchido e aponta o que faltou (vencimento no 8487);
- lançar cria o título (tipo PAGAR, nº "CHAMADO <id>", anexo do chamado, rastreabilidade);
- não duplica: o botão vira "Já importado" com o link; cancelado libera de novo;
- sem permissão, outra categoria ou faltando campo obrigatório, nada é lançado;
- loja obrigatória e só das lojas liberadas para quem tem recorte de loja.

Roda no banco do dev dentro de uma transação desfeita; arquivos em memória
(o MinIO é real) e nada sai para a rede.
"""
from datetime import date
from decimal import Decimal
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tk-cp'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tk-cp2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import requests

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.db import transaction
from django.test import Client
from django.utils import timezone

from financeiro.models import AcessoFinanceiro, LogFinanceiro, Titulo
from tickets import conta_pagar
from tickets.models import Category, Ticket, TicketAttachment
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


def _sem_rede(*a, **k):
    raise RuntimeError('rede bloqueada no teste')


# Arquivos em memória: o anexo do chamado e o do título não vão para o MinIO.
MEMORIA = InMemoryStorage()
Titulo._meta.get_field('anexo').storage = MEMORIA
TicketAttachment._meta.get_field('file').storage = MEMORIA

MODELO = """DESCRIÇÃO DETALHADA DO PAGAMENTO:&nbsp;<div>Conserto do ar-condicionado da loja.\r
\r
VENCIMENTO DO PAGAMENTO: 15/12\r
FORMA DE PAGAMENTO: PIX\r
CHAVE PIX: 27995005936\r
VALOR: R$ 1.234,56\r
DANFE OU NF-SERVIÇO:     ( X ) SIM   (   ) NÃO\r
QUEM VAI RECEBER O PAGAMENTO:  ZZ CLIMATIZACAO\r
LTDA\r
CNPJ / CPF: 08.179.496/0001-14\r
EMPRESA:   (   ) MASTERCEL SERVIÇOS  <span>( X ) REDE CONFIANÇA  </span><span> (   ) ANELLAS</span><br><div>FILIAL:  zz importa conta\r
RATEIO:  -\r
Pagar até o meio-dia, por favor.</div></div>"""

with mock.patch.object(requests.Session, 'request', _sem_rede), mock.patch('requests.request', _sem_rede):
    marcador = transaction.atomic()
    marcador.__enter__()
    try:
        # ── Leitura do texto ────────────────────────────────────────────────
        print('Leitura do chamado')
        t('valor BR com milhar', conta_pagar.valor_em_reais('R$ 9.548,24') == Decimal('9548.24'))
        t('valor sem R$', conta_pagar.valor_em_reais('35,58') == Decimal('35.58'))
        t('valor colado no R$', conta_pagar.valor_em_reais('R$100,00') == Decimal('100.00'))
        t('valor vazio', conta_pagar.valor_em_reais(' - ') is None)
        t('data completa', conta_pagar.data_do_texto('02/12/2026', date(2026, 12, 1)) == date(2026, 12, 2))
        t('data sem ano usa o ano do chamado', conta_pagar.data_do_texto('02/12', date(2026, 12, 1)) == date(2026, 12, 2))
        t('janeiro pedido em dezembro vai para o ano seguinte',
          conta_pagar.data_do_texto('10/01', date(2026, 12, 20)) == date(2027, 1, 10))
        t('forma FOPAG vira Outro', conta_pagar.forma_do_texto('FOPAG') == 'OUTRO')
        t('opções marcadas', conta_pagar.marcados('( X ) MASTERCEL SERVIÇOS  (   ) REDE CONFIANÇA') == ['MASTERCEL SERVIÇOS'])
        linha = '23790.12345 60000.123456 78901.234567 8 12340000012345'
        t('linha digitável', conta_pagar.linha_digitavel(f'Boleto: {linha}') == ''.join(c for c in linha if c.isdigit()))

        # ── Cenário ─────────────────────────────────────────────────────────
        fin = Sector.objects.create(name='ZZ Financeiro Importa')
        loja = Sector.objects.create(name='Loja ZZ Importa Conta')
        outra_loja = Sector.objects.create(name='Loja ZZ Outra Importa')
        cat = Category.objects.create(name='Contas a Pagar', sector=fin)
        cat_outra = Category.objects.create(name='ZZ Manutenção', sector=fin)
        chefe = User.objects.create_user(
            username='zzcp.chefe', email='zzcp.chefe@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN', is_superuser=True, sector=fin)
        autor = User.objects.create_user(
            username='zzcp.autor', email='zzcp.autor@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Autor', hierarchy='PADRAO', sector=loja)
        so_ve = User.objects.create_user(
            username='zzcp.sove', email='zzcp.sove@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='SoVe', hierarchy='ADMIN', sector=fin)
        AcessoFinanceiro.objects.create(user=so_ve, permissoes=['pagar.ver'])
        lojista = User.objects.create_user(
            username='zzcp.lojista', email='zzcp.lojista@exemplo-teste.local', password='S3nha!teste',
            first_name='ZZ', last_name='Lojista', hierarchy='ADMIN', sector=fin)
        acesso = AcessoFinanceiro.objects.create(user=lojista, permissoes=['pagar.ver', 'pagar.editar'])
        acesso.lojas.add(loja)

        # bulk_create: sem os webhooks e avisos do save() do chamado.
        agora = timezone.now()
        chamado, comum, sem_modelo = Ticket.objects.bulk_create([
            Ticket(title='ZZ Conserto ar-condicionado', description=MODELO, sector=fin, category=cat,
                   created_by=autor, created_at=agora),
            Ticket(title='ZZ Outro assunto', description=MODELO, sector=fin, category=cat_outra,
                   created_by=autor, created_at=agora),
            Ticket(title='ZZ Reembolso livre', description='Paguei R$ 80,50 de táxi. CPF 198.792.087-22',
                   sector=fin, category=cat, created_by=autor, created_at=agora),
        ])
        anexo = TicketAttachment(ticket=chamado, original_filename='boleto-zz.pdf', file_size=12,
                                 content_type='application/pdf', uploaded_by=autor)
        anexo.file.save('boleto-zz.pdf', ContentFile(b'%PDF-1.4 zz'), save=False)
        TicketAttachment.objects.bulk_create([anexo])
        anexo = TicketAttachment.objects.get(ticket=chamado)

        lido = conta_pagar.extrair(Ticket.objects.select_related('category', 'created_by').get(pk=chamado.pk),
                                   [loja, outra_loja])
        c = lido['campos']
        t('valor', c['valor'] == '1234,56', c['valor'])
        t('vencimento dd/mm no ano do chamado', c['vencimento'] == f'{agora.year}-12-15'
          or c['vencimento'] == f'{agora.year + 1}-12-15', c['vencimento'])
        t('forma PIX e chave', c['forma'] == 'PIX' and c['pix_favorecido'] == '27995005936')
        t('quem recebe em duas linhas', c['pessoa_nome'] == 'ZZ CLIMATIZACAO LTDA', c['pessoa_nome'])
        t('CNPJ só dígitos', c['pessoa_documento'] == '08179496000114')
        t('filial vira a loja', c['loja'] == str(loja.pk), c['loja'])
        t('descrição com o nº do chamado', c['descricao'] == f'ZZ Conserto ar-condicionado (chamado #{chamado.pk})')
        t('nº do documento liga ao chamado', c['numero_documento'] == f'CHAMADO {chamado.pk}')
        obs = c['observacao']
        t('observação: empresa, NF, descrição, texto solto',
          'Empresa: REDE CONFIANÇA' in obs and 'DANFE ou NF-serviço: SIM' in obs
          and 'Conserto do ar-condicionado' in obs and 'meio-dia' in obs and f'#{chamado.pk}' in obs, obs)
        t('nada faltando', lido['faltando'] == [], lido['faltando'])

        livre = conta_pagar.extrair(Ticket.objects.select_related('category', 'created_by').get(pk=sem_modelo.pk), [loja])
        t('fora do modelo: valor e CPF do texto', livre['campos']['valor'] == '80,50'
          and livre['campos']['pessoa_documento'] == '19879208722', livre['campos'])
        t('fora do modelo: loja do setor de quem abriu', livre['campos']['loja'] == str(loja.pk))
        t('fora do modelo: pede o vencimento', livre['faltando'] == ['Vencimento'])

        real = Ticket.objects.select_related('category', 'created_by').filter(pk=8487).first()
        if real is not None and conta_pagar.e_conta_pagar(real):
            r = conta_pagar.extrair(real, [])
            t('8487: valor, PIX e CPF do chamado', r['campos']['valor'] == '100,00'
              and r['campos']['pix_favorecido'] == '27995005936' and r['campos']['pessoa_documento'] == '19879208722',
              r['campos'])
            t('8487: quem recebe', r['campos']['pessoa_nome'] == 'Eduarda Arruda Verneck')
            t('8487: sem vencimento no chamado, o pop-up pede', r['faltando'] == ['Vencimento'], r['faltando'])
        else:
            print('  (chamado 8487 fora da categoria ou ausente: pulado)')

        # ── Tela do chamado ─────────────────────────────────────────────────
        print('Tela do chamado')
        cc = Client()
        cc.force_login(chefe)
        h = cc.get(f'/tickets/{chamado.pk}/').content.decode()
        t('botão aparece', 'Inserir despesa através deste chamado' in h and 'id="cp-abrir"' in h)
        t('pop-up preenchido', 'value="1234,56"' in h and 'value="08179496000114"' in h
          and f'value="{loja.pk}" selected' in h and 'ZZ CLIMATIZACAO LTDA' in h)
        t('o campo é Centro de Custos, com lojas e setores', '>Centro de Custos<' in h and '>Loja<' not in h
          and '<optgroup label="Setores">' in h)
        t('anexo do chamado já escolhido', f'value="{anexo.pk}" checked' in h)
        t('comentário Django não vaza', '{#' not in h and '{% comment' not in h)
        h = cc.get(f'/tickets/{comum.pk}/').content.decode()
        t('outra categoria: sem botão', 'Inserir despesa através deste chamado' not in h and 'cp-popup' not in h)
        cv = Client()
        cv.force_login(so_ve)
        h = cv.get(f'/tickets/{chamado.pk}/').content.decode()
        t('quem só vê contas a pagar: sem botão', 'Inserir despesa através deste chamado' not in h)

        # ── Importar ────────────────────────────────────────────────────────
        print('Importar')
        url = f'/tickets/{chamado.pk}/importar-conta-pagar/'
        aj = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        # 08/12/2026: conta a pagar exige o plano de contas.
        from financeiro.models import PlanoConta
        plano_zz = PlanoConta.objects.get_or_create(codigo='ZZ.CH.1', defaults={'nome': 'ZZ Despesa do chamado',
                                                                                'tipo': 'DESPESA'})[0]
        base = {'plano': str(plano_zz.pk), 'descricao': c['descricao'], 'pessoa_nome': c['pessoa_nome'],
                'pessoa_documento': c['pessoa_documento'], 'valor': c['valor'], 'vencimento': c['vencimento'],
                'emissao': c['emissao'], 'forma': c['forma'], 'pix_favorecido': c['pix_favorecido'],
                'codigo_barras': '', 'loja': c['loja'], 'observacao': c['observacao'],
                'numero_documento': 'TENTATIVA DE TROCAR', 'anexo_chamado': str(anexo.pk)}
        r = cv.post(url, base, **aj)
        t('sem pagar.editar: 403', r.status_code == 403 and not Titulo.objects.filter(
            numero_documento=f'CHAMADO {chamado.pk}').exists())
        r = cc.post(f'/tickets/{comum.pk}/importar-conta-pagar/', base, **aj)
        t('outra categoria: recusa', r.status_code == 400)
        r = cc.post(url, dict(base, vencimento=''), **aj)
        t('sem vencimento: erro e nada lançado', r.status_code == 400 and 'vencimento' in r.json()['mensagem']
          and not Titulo.objects.filter(numero_documento=f'CHAMADO {chamado.pk}').exists(), r.content[:200])
        logs_antes = LogFinanceiro.objects.count()
        r = cc.post(url, base, **aj)
        d = r.json()
        tit = Titulo.objects.filter(numero_documento=f'CHAMADO {chamado.pk}').first()
        t('lançou', r.status_code == 200 and d['ok'] and tit is not None and d['titulo'] == tit.pk, r.content[:300])
        tit.refresh_from_db()
        t('a resposta traz o Nº do título (08/12/2026)', tit.numero and d['numero'] == f'Nº {tit.numero}'
          and f'Nº {tit.numero}' in d['mensagem'], d.get('mensagem'))
        t('link do título', d['url'] == f'/financeiro/titulo/{tit.pk}/')
        t('título a pagar com os dados', tit.tipo == 'PAGAR' and tit.valor == Decimal('1234.56')
          and tit.pessoa_documento == '08179496000114' and tit.loja_id == loja.pk and tit.forma == 'PIX'
          and tit.origem == 'IMPORTACAO' and tit.criado_por_id == chefe.pk and tit.status == 'ABERTO')
        t('nº do documento não é trocado pelo formulário', tit.numero_documento == f'CHAMADO {chamado.pk}')
        tit.anexo.open('rb')
        t('anexo do chamado foi junto', tit.anexo_nome == 'boleto-zz.pdf' and tit.anexo.read() == b'%PDF-1.4 zz')
        tit.anexo.close()
        t('rastreabilidade', LogFinanceiro.objects.count() > logs_antes
          and LogFinanceiro.objects.filter(objeto_tipo='titulo', objeto_id=str(tit.pk)).exists())
        r = cc.post(url, base, **aj)
        t('segundo clique não duplica', r.status_code == 409 and r.json()['url'] == f'/financeiro/titulo/{tit.pk}/'
          and Titulo.objects.filter(numero_documento=f'CHAMADO {chamado.pk}').count() == 1)
        h = cc.get(f'/tickets/{chamado.pk}/').content.decode()
        t('vira "Já importado" com o link', 'Já importado' in h and f'/financeiro/titulo/{tit.pk}/' in h
          and 'id="cp-abrir"' not in h and 'cp-popup' not in h)
        Titulo.objects.filter(pk=tit.pk).update(status='CANCELADO')
        h = cc.get(f'/tickets/{chamado.pk}/').content.decode()
        t('título cancelado libera importar de novo', 'id="cp-abrir"' in h)

        # sem JSON: volta para o chamado com a mensagem
        r = cc.post(url, dict(base, anexo_chamado=''))
        t('formulário comum redireciona ao chamado', r.status_code == 302 and r['Location'].endswith(f'/tickets/{chamado.pk}/'))
        Titulo.objects.filter(numero_documento=f'CHAMADO {chamado.pk}').update(status='CANCELADO')

        # ── Quem tem recorte de loja ────────────────────────────────────────
        print('Recorte de loja')
        cl = Client()
        cl.force_login(lojista)
        h = cl.get(f'/tickets/{chamado.pk}/').content.decode()
        t('lojista vê o botão e a loja obrigatória', 'id="cp-abrir"' in h and 'Escolha o centro de custos' in h and '>Centro de Custos *<' in h and '<optgroup label="Setores">' not in h)
        r = cl.post(url, dict(base, loja=''), **aj)
        # 07/12/2026 (24ba91f): o Financeiro passou a chamar a loja de "centro de custo".
        t('sem loja: recusa', r.status_code == 400 and any(p in r.json()['mensagem'].lower() for p in ('loja', 'centro de custo')))
        r = cl.post(url, dict(base, loja=str(outra_loja.pk)), **aj)
        t('loja fora das liberadas: recusa', r.status_code == 400)
        r = cl.post(url, base, **aj)
        t('na loja liberada: lança', r.status_code == 200 and r.json()['ok'])
    finally:
        transaction.set_rollback(True)
        marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
