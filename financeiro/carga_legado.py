"""Recarga do Financeiro a partir dos relatórios do sistema antigo (pedido de 02/12/2026).

Três arquivos CSV (ponto e vírgula, Latin-1):
- "Relatório de Contas a pagar e já pagas"  → títulos a pagar (os pagos entram com a baixa);
- "Relatório de Contas a receber e recebidas" → títulos a receber (os recebidos entram com a baixa);
- "Relatório de conta bancária" → saldo de abertura e todos os movimentos de cada conta.

`limpar()` apaga títulos, rateios, baixas e movimentos e zera o saldo inicial das contas;
`carregar_*` gravam. Tudo dentro de uma transação no comando `recarregar_financeiro_legado`,
que antes guarda uma cópia (JSON) do que vai apagar.
"""
import csv
import io
import re
import uuid
from collections import Counter, defaultdict, OrderedDict
from datetime import date
from decimal import Decimal

from django.core import serializers

from . import importacao_titulos as imp
from . import servicos
from .models import Baixa, ContaBancaria, MovimentoBancario, PlanoConta, RateioTitulo, Titulo

INICIO_EXTRATO = date(2026, 1, 1)
CONTA_NO_TEXTO = re.compile(r'AG:\s*([\w-]+)\s*CC:\s*(\d+)')
NAMESPACE_TRANSFERENCIA = uuid.UUID('0b8f7a4e-6c2d-4f1a-9a33-5d2e8c1b7f40')
NAMESPACE_RECEBER = uuid.UUID('3c4a9e21-77b5-4d0e-8f6a-1b2c3d4e5f60')
SEDE = 'SEDE ADMINISTRATIVA'


# ── Cópia e limpeza ─────────────────────────────────────────────────────────
def copia(caminho):
    """Guarda em JSON (formato do Django) tudo o que limpar() apaga ou muda."""
    objetos = (list(ContaBancaria.objects.all()) + list(Titulo.objects.all()) + list(RateioTitulo.objects.all())
               + list(Baixa.objects.all()) + list(MovimentoBancario.objects.all()))
    with open(caminho, 'w') as f:
        f.write(serializers.serialize('json', objetos, indent=1))
    return len(objetos)


def limpar():
    contagem = {'movimentos': MovimentoBancario.objects.count(), 'baixas': Baixa.objects.count(),
                'titulos': Titulo.objects.count(), 'rateios': RateioTitulo.objects.count()}
    MovimentoBancario.objects.all().delete()
    Baixa.objects.all().delete()
    RateioTitulo.objects.all().delete()
    Titulo.objects.all().delete()
    ContaBancaria.objects.update(saldo_inicial=Decimal('0'), data_saldo_inicial=INICIO_EXTRATO)
    return contagem


# ── Apoio ───────────────────────────────────────────────────────────────────
def _ler(texto, comeco):
    linhas = texto.splitlines()
    inicio = next(i for i, l in enumerate(linhas) if imp.chave_texto(l).startswith(comeco))
    leitor = csv.reader(io.StringIO('\n'.join(linhas[inicio:])), delimiter=';')
    cabecalho = [imp.chave_texto(c) for c in next(leitor)]
    for n, valores in enumerate(leitor, start=inicio + 2):
        if valores and valores[0].strip():
            yield n, {c: v.strip() for c, v in zip(cabecalho, valores)}


def _sede():
    from users.models import Sector
    return (Sector.objects.filter(name__iregex=r'^\s*(escrit[oó]rio|sede\s+adm)').exclude(name__istartswith='loja')
            .first())


def conta_caixa():
    conta, _ = ContaBancaria.objects.get_or_create(
        tipo='CAIXA', nome='CAIXA (dinheiro)',
        defaults={'saldo_inicial': Decimal('0'), 'data_saldo_inicial': INICIO_EXTRATO,
                  'observacao': 'Dinheiro: recebimentos e pagamentos em espécie dos relatórios do sistema antigo.'})
    return conta


def _conta_do_texto(texto, contas):
    """'Conta ( AG: 301 CC: 203409-3)' ou 'BRADESCO … AG: 2612 CC: 36365' → ContaBancaria; 'Caixa' → conta caixa."""
    if imp.chave_texto(texto) == 'caixa':
        return conta_caixa()
    m = CONTA_NO_TEXTO.search(texto or '')
    return contas.get(m.group(2)) if m else None


# ── Extrato bancário ────────────────────────────────────────────────────────
def carregar_extrato(texto, usuario=None):
    """Abertura (saldo antes do 1º movimento) e todos os movimentos de cada conta do relatório."""
    contas = {c.conta: c for c in ContaBancaria.objects.all() if c.conta}
    por_conta = OrderedDict()
    for _n, d in _ler(texto, 'conta;no;data'):
        por_conta.setdefault(d['conta'], []).append(d)
    resumo, criadas = [], []
    for nome, linhas in por_conta.items():
        m = CONTA_NO_TEXTO.search(nome)
        conta = contas.get(m.group(2)) if m else None
        if conta is None:
            apelido = re.split(r'\s+-\s+AG:', nome)[0].strip()[:80]
            conta = ContaBancaria.objects.create(
                nome=apelido, banco_nome=apelido.split(' - ')[0][:80], agencia=m.group(1)[:10] if m else '',
                conta=m.group(2)[:20] if m else '', saldo_inicial=Decimal('0'), data_saldo_inicial=INICIO_EXTRATO,
                observacao='Criada na recarga do relatório de conta bancária do sistema antigo.')
            contas[conta.conta] = conta
            criadas.append(conta.nome)
        primeiro = linhas[0]
        abertura = (imp._dinheiro(primeiro['saldo']) or Decimal('0')) - (imp._dinheiro(primeiro['valor receita']) or 0) \
            + (imp._dinheiro(primeiro['valor despesa']) or 0)
        conta.saldo_inicial, conta.data_saldo_inicial = abertura, INICIO_EXTRATO
        conta.save(update_fields=['saldo_inicial', 'data_saldo_inicial', 'atualizado_em'])
        movimentos = []
        for d in linhas:
            valor = (imp._dinheiro(d['valor receita']) or Decimal('0')) - (imp._dinheiro(d['valor despesa']) or Decimal('0'))
            texto_mov = d.get('observacoes') or d.get('descricao') or ''
            transferencia = imp.chave_texto(d['movimento']).startswith('transferencia entre contas')
            descricao = ' · '.join(x for x in (d['movimento'], texto_mov) if x)
            if d.get('filial'):
                descricao += f" [{d['filial']}]"
            movimentos.append(MovimentoBancario(
                conta=conta, data=imp._data(d['data']), valor=valor, descricao=descricao[:200],
                origem='TRANSFERENCIA' if transferencia else 'AJUSTE', criado_por=usuario,
                transferencia=uuid.uuid5(NAMESPACE_TRANSFERENCIA, f"{d['data']}|{abs(valor)}|{texto_mov}")
                if transferencia else None))
        MovimentoBancario.objects.bulk_create(movimentos, batch_size=500)
        final = imp._dinheiro(linhas[-1]['saldo'])
        resumo.append((conta.nome, len(movimentos), abertura, final, conta.saldo()))
    return resumo, criadas


# ── Contas a pagar ──────────────────────────────────────────────────────────
def carregar_pagar(texto, usuario=None):
    """Todas as linhas: em aberto como título; pagas como título + baixa na conta do "Débito"."""
    novos, planos, sem_loja, rejeitadas = itens_pagar(texto)
    return _gravar(novos, planos, usuario), sem_loja, rejeitadas


def itens_pagar(texto, pular_existentes=True):
    sede = _sede()
    contas = {c.conta: c for c in ContaBancaria.objects.all() if c.conta}
    analise = imp.analisar(texto, incluir_pagas=True, pular_existentes=pular_existentes)
    for item in analise.novos:
        if item['conta_prevista'] is None and 'Débito: Caixa' in (item['observacao'] or '').split('\n'):
            item['conta_prevista'] = conta_caixa()
        d = item.pop('_pago', None)
        if d is not None:
            item['_baixa'] = {'data': imp._data(d.get('data de pagamento')) or item['vencimento'],
                              'valor': min(imp._dinheiro(d.get('valor pago')) or item['valor'], item['valor']),
                              'juros': imp._dinheiro(d.get('juros (r$)')) or Decimal('0'),
                              'desconto': imp._dinheiro(d.get('descontos')) or Decimal('0'),
                              'conta': _conta_do_texto(d.get('debito'), contas)}
        if sede is not None and item['loja'] is None and f'Filial: {SEDE}' in (item['observacao'] or ''):
            item['loja'] = sede
            item['observacao'] = '\n'.join(l for l in item['observacao'].split('\n') if l != f'Filial: {SEDE}')
    planos = imp._criar_planos({n['_plano'] for n in analise.novos if n['_plano']})
    sem_loja = Counter({k: v for k, v in analise.sem_loja.items() if k.upper() != SEDE})
    return analise.novos, planos, sem_loja, analise.rejeitadas + [
        (n, f'linha repetida no arquivo ({f}, {v:%d/%m/%Y}, R$ {val})') for n, f, v, val in analise.repetidas]


# ── Contas a receber ────────────────────────────────────────────────────────
def _forma_receber(texto):
    chave = imp.chave_texto(texto)
    if chave == 'dinheiro':
        return 'DINHEIRO'
    if chave == 'pix':
        return 'PIX'
    if chave == 'boleto':
        return 'BOLETO'
    return 'OUTRO'


def _planos_receita(nomes):
    """Receita → plano RECEITA (1 Receitas › 1.01 Vendas › nome). Devolve {chave: PlanoConta}."""
    raiz = PlanoConta.objects.filter(codigo='1').first() or PlanoConta.objects.create(
        codigo='1', nome='Receitas', tipo='RECEITA', analitica=False)
    grupo = PlanoConta.objects.filter(codigo='1.01').first() or PlanoConta.objects.create(
        codigo='1.01', nome='Vendas', tipo='RECEITA', pai=raiz, analitica=False)
    existentes = {imp.chave_texto(p.nome): p for p in PlanoConta.objects.filter(pai=grupo)}
    usados = set(PlanoConta.objects.values_list('codigo', flat=True))
    saida = {}
    for nome in sorted(nomes):
        chave = imp.chave_texto(nome)
        if chave not in existentes:
            codigo = imp._proximo_codigo('1.01', usados)
            usados.add(codigo)
            existentes[chave] = PlanoConta.objects.create(codigo=codigo, nome=nome[:120], tipo='RECEITA', pai=grupo,
                                                          analitica=True)
        saida[chave] = existentes[chave]
    return saida


def carregar_receber(texto, usuario=None):
    novos, planos, sem_loja, rejeitadas = itens_receber(texto)
    return _gravar(novos, planos, usuario), sem_loja, rejeitadas


def itens_receber(texto):
    lojas, normalizar = imp._lojas_por_nome()
    sede = _sede()
    caixa = conta_caixa()
    linhas = list(_ler(texto, 'situacao;data de lancamento'))
    planos = _planos_receita({(d.get('receita') or 'Venda').strip() for _n, d in linhas})
    novos, sem_loja, rejeitadas = [], Counter(), []
    for n, d in linhas:
        vencimento = imp._data(d.get('data de vencimento'))
        valor = imp._dinheiro(d.get('valor total'))
        if vencimento is None:
            rejeitadas.append((n, f'vencimento inválido: "{d.get("data de vencimento", "")}"'))
            continue
        if not valor or valor <= 0:
            rejeitadas.append((n, 'valor R$ 0,00 no relatório'))
            continue
        filial = d.get('filial', '')
        loja = lojas.get(normalizar(filial)) or (sede if filial.upper() == SEDE else None)
        if loja is None and filial:
            sem_loja[filial] += 1
        pessoa = d.get('cliente') or d.get('fornecedor') or ''
        documento = re.sub(r'\D', '', d.get('cpf cliente') or d.get('cpnj/cpf fornecedor') or '')[:14]
        receita = (d.get('receita') or 'Venda').strip()
        movimento = d.get('no do movimento', '')[:30]
        parcela, parcelas = 1, 1
        m = re.match(r"'?(\d{1,3})/(\d{1,3})'?$", d.get('parcela', ''))
        if m and 1 <= int(m.group(1)) <= int(m.group(2)) <= 120:
            parcela, parcelas = int(m.group(1)), int(m.group(2))
        forma = _forma_receber(d.get('forma de pagamento'))
        obs = []
        if forma == 'OUTRO' and d.get('forma de pagamento'):
            obs.append(f"Forma na planilha: {d['forma de pagamento']}")
        if loja is None and filial:
            obs.append(f'Filial: {filial}')
        for coluna, rotulo in (('observacoes', 'Observações'), ('vendedor', 'Vendedor'), ('contato', 'Contato'),
                               ('cod. autorizacao', 'Cód. autorização'), ('centro de custo', 'Centro de custo'),
                               ('usuario insercao', 'Lançado por')):
            if d.get(coluna):
                obs.append(f'{rotulo}: {d[coluna]}')
        item = {
            'tipo': 'RECEBER', 'descricao': f'{receita} — {pessoa}'[:200] if pessoa else receita[:200],
            'pessoa_nome': pessoa[:200], 'pessoa_documento': documento,
            'numero_documento': d.get('no do documento', '').lstrip("'")[:60], 'numero_movimento': movimento,
            'loja': loja, 'conta_prevista': caixa if forma == 'DINHEIRO' else None, 'forma': forma,
            'emissao': imp._data(d.get('data de lancamento')) or vencimento, 'vencimento': vencimento, 'valor': valor,
            'parcela': parcela, 'parcelas': parcelas, 'origem': 'IMPORTACAO',
            'grupo': uuid.uuid5(NAMESPACE_RECEBER, movimento) if movimento else uuid.uuid4(),
            'observacao': '\n'.join(obs), '_plano': imp.chave_texto(receita),
        }
        if imp.chave_texto(d.get('situacao')) == 'recebido':
            recebido = imp._dinheiro(d.get('valor recebido')) or imp._dinheiro(d.get('valor liquido')) or valor
            item['_baixa'] = {'data': imp._data(d.get('data de pagamento')) or vencimento, 'valor': min(recebido, valor),
                              'juros': imp._dinheiro(d.get('juros (r$)')) or Decimal('0'), 'desconto': Decimal('0'),
                              'conta': caixa}
        novos.append(item)
    return novos, planos, sem_loja, rejeitadas


# ── Gravar títulos e baixas ─────────────────────────────────────────────────
def _gravar(novos, planos, usuario):
    titulos, baixas = [], []
    for n in novos:
        campos = {k: v for k, v in n.items() if not k.startswith('_')}
        titulos.append(Titulo(plano=planos.get(n['_plano']), criado_por=usuario, **campos))
        baixas.append(n.get('_baixa'))
    Titulo.objects.bulk_create(titulos, batch_size=300)
    servicos.numerar()
    feitas, sem_conta = 0, []
    for titulo, baixa in zip(titulos, baixas):
        if not baixa:
            continue
        if baixa['conta'] is None:
            sem_conta.append(titulo.descricao)
            continue
        servicos.baixar(titulo, baixa['data'], baixa['valor'], baixa['conta'], titulo.forma, juros=baixa['juros'],
                        desconto=baixa['desconto'], observacao='Baixa importada do relatório do sistema antigo',
                        usuario=usuario)
        feitas += 1
    return {'titulos': len(titulos), 'baixas': feitas, 'sem_conta': sem_conta,
            'valor': sum((t.valor for t in titulos), Decimal('0'))}


# ── Atualizar com um relatório mais novo (sem apagar nada) ─────────────────
def atualizar(novos, planos, tipo, usuario=None):
    """Relatório mais novo do mesmo período. O par é Nº do movimento + vencimento + valor (o mesmo movimento
    tem várias linhas no mesmo dia, uma por forma de pagamento). O que já existe ganha a baixa se agora está
    pago/recebido; o que não existe é criado. Nada é apagado nem tem o valor trocado. Devolve o resumo."""
    existentes = defaultdict(list)
    for t in Titulo.objects.filter(tipo=tipo).exclude(status='CANCELADO').order_by('id'):
        existentes[(t.numero_movimento, t.vencimento, t.valor)].append(t)
    criar, resumo = [], Counter()
    for n in novos:
        par = existentes.get((n['numero_movimento'], n['vencimento'], n['valor']))
        if not par:
            criar.append(n)
            continue
        t = par.pop(0)
        b = n.get('_baixa')
        if b and t.status in ('ABERTO', 'PARCIAL'):
            if b['conta'] is None:
                resumo['pago_sem_conta'] += 1
            else:
                servicos.baixar(t, b['data'], min(b['valor'], t.saldo), b['conta'], t.forma, juros=b['juros'],
                                desconto=b['desconto'], observacao='Baixa importada do relatório do sistema antigo',
                                usuario=usuario)
                resumo['baixa_nova'] += 1
                continue
        resumo['ja_existia'] += 1
    gravado = _gravar(criar, planos, usuario)
    resumo['novos'] = gravado['titulos']
    resumo['novos_com_baixa'] = gravado['baixas']
    resumo['valor_novos'] = gravado['valor']
    return resumo
