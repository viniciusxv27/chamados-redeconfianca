"""Recarga do Financeiro pelos relatórios do sistema antigo (02/12/2026): limpar, extrato, a pagar e a receber.

Arquivos pequenos montados aqui, no formato dos relatórios. Transação desfeita no fim.
"""
import os
import sys
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cl'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cl2'}}
django.setup()

from django.db import transaction

from financeiro import carga_legado
from financeiro.models import Baixa, ContaBancaria, MovimentoBancario, Titulo
from users.models import Sector

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


BANCO = """Data da Emissão do relatório;02/12/2026 14:13
Período;01/01/2026 a 30/11/2026

Conta;Nº;Data;Filial;Movimento;Descrição;Nº Movimento;Observações;Documento;Valor Receita;Valor Despesa;Data Digitação;Saldo
ZZBANCO - REDE - AG: 777 CC: 99887766;1;05/01/2026;;Transferência entre Contas;;0;"TRANSF";0;1.000,00;0,00;07/01/2026;1.500,00;
ZZBANCO - REDE - AG: 777 CC: 99887766;2;06/01/2026;GLÓRIA;Despesa;;1;"ALUGUEL";9;0,00;200,50;07/01/2026;1.299,50;
ZZNOVO - REDE - AG: 001 CC: 55443322;3;06/01/2026;;Receita;;2;"VENDA";0;10,00;0,00;07/01/2026;30,00;
;;;;;;;;Total;R$ 1.010,00 C;R$ 200,50 D;
"""
PAGAR = """Relatório de Contas a pagar e já pagas

Situação;Data de lançamento;Data de vencimento;Data de pagamento;Forma pagamento;Filial;CNPJ Raiz;Plano de Contas;Despesa;Obs. despesa;Centro de Custo;Status Pagamento Banco;Fornecedor;CNPJ/CPF Fornecedor;Crédito fornecedor;Vendedor;Nº do movimento;Nº do documento / Linha de pagamento;Nota fiscal;Observações;Motivo reversão;Data reversão;Usuário baixa/reversão;Usuário inserção;Débito;Valor total;Juros (%);Juros (R$);Descontos;Valor líquido;Valor Pago;
Pago;01/12/2026;01/12/2026;01/12/2026;PIX;SEDE ADMINISTRATIVA;09.163.602;ZZ GRUPO;ZZ DESPESA;ZZ ALUGUEL;;Nao Efetuado;ZZ FORNECEDOR;12.345.678/0001-90;0,00;;ZZ900001;'123;;ZZ ALUGUEL;;;;ZZ;Conta ( AG: 777 CC: 99887766-1);300,00;0,00;0,00;0,00;300,00;300,00;
A Pagar;01/12/2026;10/12/2026;;Boleto;GLÓRIA;09.163.602;ZZ GRUPO;ZZ DESPESA;ZZ LUZ;;Nao Efetuado;ZZ ENERGIA;12.345.678/0001-91;0,00;;ZZ900002;;;ZZ LUZ;;;;ZZ;Caixa;150,00;0,00;0,00;0,00;150,00;0,00;
"""
RECEBER = """Relatório de Contas a receber e recebidasData de pagamento inícial : ;Data de vencimento inícial : 01/12/2026


Situação;Data de Lançamento;Data de vencimento;Data de pagamento;Forma de pagamento;Filial;Plano de Contas;Receita;Centro de Custo;Fornecedor;CPNJ/CPF Fornecedor;Cliente;CPF Cliente;Contato;Nº do movimento;Nº do documento;Cód. Autorização;Parcela;Vendedor;Observações;Conciliado;Motivo Reversão;Data Reversão;Usuário  Baixa/Reversão;Usuário Inserção;Valor Total;Juros (%);Juros (R$);Taxas (%);Taxas (R$);Valor Líquido;Valor Recebido;
Recebido;01/12/2026;01/12/2026;01/12/2026;Dinheiro;GLÓRIA;;ZZ Venda Teste;;;;ZZ CLIENTE;111.222.333-44;;ZZ800001;;;'1/1';ZZ VENDEDOR;;Não;;;;ZZ;49,00;0,00;0,00;0,00;0,00;49,00;0,00;
A Receber;01/12/2026;05/12/2026;;PIX;GLÓRIA;;ZZ Venda Teste;;;;ZZ OUTRO;;;ZZ800002;;;'1/2';;;Não;;;;ZZ;80,00;0,00;0,00;0,00;0,00;80,00;0,00;
Recebido;01/12/2026;01/12/2026;01/12/2026;Dinheiro;GLÓRIA;;ZZ Venda Teste;;;;ZZ ZERO;;;ZZ800003;;;'1/1';;;Não;;;;ZZ;0,00;0,00;0,00;0,00;0,00;0,00;0,00;
"""

marcador = transaction.atomic()
marcador.__enter__()
try:
    gloria = Sector.objects.filter(name__iexact='Loja Glória').first() or Sector.objects.create(name='Loja Glória')
    sede = carga_legado._sede() or Sector.objects.create(name='Escritório')
    conta = ContaBancaria.objects.create(nome='ZZ BANCO', agencia='777', conta='99887766', saldo_inicial=Decimal('999'))
    antes = carga_legado.limpar()
    t('limpar apaga títulos, baixas e movimentos e zera saldos', Titulo.objects.count() == 0 and Baixa.objects.count() == 0
      and MovimentoBancario.objects.count() == 0 and not ContaBancaria.objects.exclude(saldo_inicial=0).exists(), antes)

    resumo, criadas = carga_legado.carregar_extrato(BANCO)
    conta.refresh_from_db()
    t('abertura = saldo antes do 1º movimento; saldo final igual ao relatório', conta.saldo_inicial == Decimal('500.00')
      and conta.saldo() == Decimal('1299.50'), (conta.saldo_inicial, conta.saldo()))
    t('conta que não existia é criada', criadas == ['ZZNOVO - REDE'] and ContaBancaria.objects.get(conta='55443322').saldo() == Decimal('30.00'))
    m = MovimentoBancario.objects.filter(conta=conta).order_by('data')
    t('transferência e despesa com descrição e filial', m[0].origem == 'TRANSFERENCIA' and m[0].transferencia is not None
      and m[1].valor == Decimal('-200.50') and '[GLÓRIA]' in m[1].descricao)

    pagar, _sem, _rej = carga_legado.carregar_pagar(PAGAR)
    paga = Titulo.objects.get(numero_movimento='ZZ900001')
    aberta = Titulo.objects.get(numero_movimento='ZZ900002')
    t('a pagar: pago entra com baixa na conta do "Débito"', pagar['titulos'] == 2 and paga.status == 'QUITADO'
      and paga.baixas.get().conta_id == conta.id and conta.saldo() == Decimal('999.50'), (pagar, conta.saldo()))
    t('SEDE ADMINISTRATIVA vira a sede (Escritório)', paga.loja_id == sede.id and 'Filial: SEDE' not in paga.observacao)
    t('em aberto fica aberto, na loja certa e com a conta caixa prevista', aberta.status == 'ABERTO' and aberta.loja_id == gloria.id
      and aberta.conta_prevista.tipo == 'CAIXA')

    receber, _sem, rej = carga_legado.carregar_receber(RECEBER)
    recebida = Titulo.objects.get(numero_movimento='ZZ800001')
    t('a receber: recebido em dinheiro entra com baixa no caixa', receber['titulos'] == 2 and recebida.status == 'QUITADO'
      and recebida.baixas.get().conta.tipo == 'CAIXA' and recebida.plano.tipo == 'RECEITA' and recebida.pessoa_nome == 'ZZ CLIENTE')
    t('valor R$ 0,00 fica de fora (com o motivo)', len(rej) == 1 and 'R$ 0,00' in rej[0][1])
    t('parcela 1/2 lida', Titulo.objects.get(numero_movimento='ZZ800002').parcelas == 2)

    # relatório mais novo: a aberta foi recebida e entrou uma linha nova; nada duplica
    MAIS_NOVO = RECEBER.replace('A Receber;01/12/2026;05/12/2026;;PIX', 'Recebido;01/12/2026;05/12/2026;01/12/2026;Dinheiro') + \
        "A Receber;02/12/2026;06/12/2026;;PIX;GLÓRIA;;ZZ Venda Teste;;;;ZZ NOVO;;;ZZ800004;;;'1/1';;;Não;;;;ZZ;25,00;0,00;0,00;0,00;0,00;25,00;0,00;\n"
    novos, planos, _s, _r = carga_legado.itens_receber(MAIS_NOVO)
    r = carga_legado.atualizar(novos, planos, 'RECEBER')
    t('atualizar: existente ganha a baixa, novo é criado, nada duplica',
      r['baixa_nova'] == 1 and r['novos'] == 1 and r['ja_existia'] == 1
      and Titulo.objects.get(numero_movimento='ZZ800002').status == 'QUITADO'
      and Titulo.objects.filter(numero_movimento__startswith='ZZ8').count() == 3, dict(r))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
