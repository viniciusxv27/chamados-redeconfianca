"""A carga única das vendas do Vivo GO para /vendas/ (29/12/2026).

Pedido: "suba todas as vendas do banco vivogo tabelas vendas_produto e vendas_servicos para o nosso sistema atual de todo o
período", com as condições: serviços com Status do Serviço Confirmado, Venda_ativa 1 e Status nulo; produtos com
venda_ativa 1. Decidido com quem pediu:

- até 29/07/2025 o Vivo GO não preenchia o Status do Serviço: dessa época entram as vendas ativas com ele em branco;
- venda que já está no portal fica a do portal (tem pagamento, caixa e auditoria): a cópia do Vivo GO do mesmo cliente, com
  um dia de diferença no máximo, não entra. As da Loja Montserrat, que já tinham vindo do relatório de serviços do Vivo GO
  (vendas/importar_servicos.py), são reconhecidas pelo número da venda: os serviços já estão lá e entram só os produtos;
- é uma carga só: não há sincronização. Vai até o último dia fechado (ontem), para nenhum dia entrar pela metade. Carregar
  de novo pula o que já entrou (``Venda.id_vivogo`` é único).

O banco do Vivo GO é só lido. Cada número de venda vira uma ``Venda`` com origem VIVOGO, que a Auditoria D-1, o caixa e o
financeiro não enxergam. Nada aqui dispara sinal, aviso nem mensagem.
"""
import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .importar_servicos import MARCA, OPERADORAS, _dig, _limpo, _norm

STATUS_DESDE = date(2025, 7, 30)      # o primeiro dia com o Status do Serviço preenchido no Vivo GO
PRIMEIRO_MES = date(2023, 10, 1)
LOTE = 1500
ZERO = Decimal('0')

SQL_SERVICOS = """
SELECT ID_da_venda venda, data_da_venda dia, `Data_de_inserção_da_venda` quando, PDV pdv, UF uf, `Serviço` servico,
 `Serviço_Técnico` tecnico, Plano_novo plano, Valor_do_plano_novo valor, Plano_antigo antigo, Valor_do_plano_antigo valor_antigo,
 Tipo_do_plano tipo_plano, Nome_do_vendedor vendedor, CPF_do_vendedor cpf_vendedor, `Nº_acesso` acesso,
 `Nº_portabilidade` portado, Operadora_Origem operadora, COALESCE(NULLIF(CPF_do_cliente, ''), Documento_do_cliente) doc,
 Nome_do_cliente cliente, Receita receita, `Status_do_Serviço` status, pilar, iccid_3_g iccid,
 IF(pilar = 'Fixa', `Nº_protocolo`, NULL) protocolo, IF(pilar = 'Fixa', `Data_da_instalação`, NULL) instalacao
FROM vendas_servicos
WHERE data_da_venda >= %s AND data_da_venda < %s AND Venda_ativa = '1' AND Status IS NULL
 AND (`Status_do_Serviço` = 'Confirmado' OR (COALESCE(`Status_do_Serviço`, '') = '' AND data_da_venda < %s))"""
SQL_PRODUTOS = """
SELECT id_da_venda venda, data_da_venda dia, data_sys quando, pdv, pdv_uf uf, tipo_de_produto tipo, subcategoria_do_produto subcategoria,
 nome_do_produto nome, `nome_técnico_do_produto` tecnico, cor_do_produto cor, marca_do_produto marca, sku_do_produto sku,
 serial_do_produto serial, custo_do_produto custo, qtde_vendida_do_produto qtde, `valor_líquido_de_venda_do_produto` valor, plano,
 `tabela_de_preço` tabela, nome_do_vendedor vendedor, cpf_do_vendedor cpf_vendedor,
 COALESCE(NULLIF(cpf_do_cliente, ''), documento_do_cliente) doc, nome_do_cliente cliente, pilar
FROM vendas_produto
WHERE data_da_venda >= %s AND data_da_venda < %s AND venda_ativa = '1'"""


# ---------------------------------------------------------------------------
# Traduzir as linhas do Vivo GO
# ---------------------------------------------------------------------------
SEGMENTO = {'CONTROLE': 'CONTROLE', 'PRE': 'PRE', 'POS': 'POS', 'VIVO EMPRESAS': 'EMPRESAS'}
TIPO = {'ALTA': 'ALTA', 'REATIVACAO': 'REATIVACAO', 'MIGRACAO': 'MIGRACAO', 'TROCA DE PLANO': 'TROCA_PLANO',
        'TROCA DE SIMCARD': 'TROCA_SIMCARD', 'SEGURO': 'SEGURO', 'SVA': 'SVA'}


def classificar_servico(r):
    """(tipo de serviço, segmentação) do portal. Troca de aparelho e recarga ficam sem tipo: aparecem na venda, fora dos pilares."""
    tipo = TIPO.get(_norm(r['servico']), '')
    if tipo in ('SEGURO', 'SVA'):
        return tipo, ''
    tipo_plano = _norm(r['tipo_plano'])
    return tipo, 'FIBRA' if r['pilar'] == 'Fixa' or tipo_plano.startswith('FIXA') else SEGMENTO.get(tipo_plano, '')


def classificar_produto(r):
    """(categoria do portal, categoria da tabela). Até 22/07/2025 o Vivo GO marcava o pilar dos acessórios e do SIM Card avançado
    como "Erro": vale o tipo do produto."""
    tipo, pilar = _norm(r['tipo']), _norm(r['pilar'])
    if tipo.startswith('SIM CARD'):
        return 'eletronico', 'SimCard'
    if tipo == 'RECARGA':
        return '', 'Recarga'
    if pilar == 'SMARTPHONE':
        return 'aparelho', 'SMARTPHONES'
    if pilar == 'ELETRONICOS':
        return 'eletronico', 'ELETRÔNICOS'
    if pilar == 'ESSENCIAIS' or tipo == 'ACESSORIOS':
        return 'essencial', 'ACESSÓRIOS'
    return '', str(r['tipo'] or '').strip()[:120]


def _txt(valor, tamanho):
    return str(valor or '').replace('\x00', '').strip()[:tamanho]


def _servico(r):
    tipo, seg = classificar_servico(r)
    valor, acesso, portado = r['valor'] or ZERO, _dig(r['acesso'])[:40], _dig(r['portado'])
    anterior_nome, anterior, delta = '', None, None
    if tipo in ('MIGRACAO', 'TROCA_PLANO') and _txt(r['antigo'], 200):
        anterior_nome = 'Pré-pago' if _norm(r['antigo']) == 'PRE PAGO' else _txt(r['antigo'], 200)
        anterior = r['valor_antigo'] or ZERO
        delta = valor - anterior
    tecnico = _txt(r['tecnico'], 200)
    porta = bool(portado) or _norm(tecnico).startswith('PORTABILIDADE')
    instalacao = r['instalacao']
    return dict(
        servico=tecnico or _txt(r['servico'], 200) or 'Serviço', servico_tecnico=tecnico, tipo_servico=tipo, segmentacao=seg, tipo_plano=seg,
        plano_novo=_txt(r['plano'], 200), numero_acesso=acesso, linhas=[acesso] if acesso else [], valor_plano=valor,
        receita=r['receita'] if r['receita'] is not None else ZERO, status_servico=_txt(r['status'], 60), pilar=_txt(r['pilar'], 40),
        plano_anterior_nome=anterior_nome, valor_anterior=anterior, delta=delta, serial_simcard=_limpo(r['iccid'])[:30],
        ativacao_confirmada=r['status'] == 'Confirmado', portabilidade=porta,
        operadora_origem=OPERADORAS.get(_norm(r['operadora']), 'OUTROS') if portado else '', numero_anterior=portado[:20],
        numero_ordem=_limpo(r['protocolo'])[:40], data_instalacao=instalacao.date() if isinstance(instalacao, datetime) else instalacao)


def _produto(r):
    categoria_slv, categoria = classificar_produto(r)
    qtde = max(1, int(r['qtde'] or 1))
    return dict(
        tipo_produto=_txt(r['tipo'], 120), categoria=categoria, subcategoria=_txt(r['subcategoria'], 120),
        nome_produto=_txt(r['nome'], 200) or _txt(r['tecnico'], 200) or 'Produto', modelo=_txt(r['tecnico'], 200), marca=_txt(r['marca'], 80),
        sku=_txt(r['sku'], 60), serial=_limpo(r['serial'])[:120], cor=_txt(r['cor'], 60), qtde=qtde, custo=r['custo'],
        # O Vivo GO guarda o valor do item inteiro; no portal o valor é o da unidade.
        valor_venda=((r['valor'] or ZERO) / qtde).quantize(Decimal('0.01')), plano=_txt(r['plano'], 200), tabela_preco=_txt(r['tabela'], 120),
        pilar=_txt(r['pilar'], 40), categoria_slv=categoria_slv)


def _quando(dia, inserida, utc):
    """A data da venda com a hora em que ela foi lançada no Vivo GO; lançada em outro dia, meio-dia."""
    hora = time(12)
    if isinstance(inserida, datetime):
        local = inserida - timedelta(hours=3) if utc else inserida
        if local.date() == dia:
            hora = local.time().replace(microsecond=0)
    return timezone.make_aware(datetime.combine(dia, hora))


# ---------------------------------------------------------------------------
# O que o portal já sabe
# ---------------------------------------------------------------------------
class Apoio:
    """Lojas, pessoas, clientes e as vendas que já estão no portal (lido uma vez para a carga inteira)."""

    def __init__(self):
        from django.contrib.auth import get_user_model

        from gestao_metas.models import LojaMeta

        from .indicadores import norm
        from .models import Cliente, Venda
        self.lojas = {}
        for lm in LojaMeta.objects.exclude(setor=None).select_related('setor'):
            for nome in (lm.nome, lm.chave):
                self.lojas[norm(nome)] = lm.setor
        self.por_cpf, por_nome = {}, defaultdict(list)
        for u in get_user_model().objects.order_by('-is_active', 'pk').only('id', 'cpf', 'first_name', 'last_name'):
            if _dig(u.cpf):
                self.por_cpf.setdefault(_dig(u.cpf), u.pk)
            else:
                por_nome[norm(f'{u.first_name} {u.last_name}')].append(u.pk)
        # Cadastro sem CPF: vale o nome completo, se só uma pessoa tem esse nome.
        self.por_nome = {n: ids[0] for n, ids in por_nome.items() if len(ids) == 1 and ' ' in n}
        self.clientes = dict(Cliente.objects.values_list('cpf', 'pk'))
        self.do_relatorio, self.do_portal = set(), defaultdict(set)
        for doc, quando, obs in Venda.objects.do_portal().values_list('cliente_cpf', 'data_venda', 'observacao'):
            if obs.startswith(MARCA):
                m = re.search(r'venda nº (\d+)', obs)
                if m:
                    self.do_relatorio.add(int(m.group(1)))
            elif _dig(doc):
                self.do_portal[_dig(doc)].add(timezone.localtime(quando).date())
        self.sem_loja, self.sem_cadastro = Counter(), Counter()

    def loja(self, pdv):
        from .indicadores import norm
        setor = self.lojas.get(norm(pdv))
        if setor is None:
            self.sem_loja[pdv] += 1
        return setor

    def vendedor(self, cpf, nome):
        """(id do usuário ou None, nome quando não há cadastro)."""
        from .indicadores import norm
        achado = self.por_cpf.get(_dig(cpf)) or self.por_nome.get(norm(nome))
        if achado is None:
            self.sem_cadastro[_txt(nome, 150)] += 1
        return achado, '' if achado else _txt(nome, 150)

    def ja_no_portal(self, doc, dia):
        return any(abs((dia - d).days) <= 1 for d in self.do_portal.get(doc, ()))


# ---------------------------------------------------------------------------
# A carga
# ---------------------------------------------------------------------------
def conectar():
    import pymysql

    from simulator.sql_realizado import _mysql_config
    config = {**_mysql_config(), 'read_timeout': 300, 'cursorclass': pymysql.cursors.DictCursor}
    conn = pymysql.connect(**config)
    with conn.cursor() as cur:
        cur.execute('SET SESSION TRANSACTION READ ONLY')
    return conn


def ler(conn, inicio, fim):
    """(linhas de serviço, linhas de produto) com data entre ``inicio`` e ``fim`` (sem o fim)."""
    with conn.cursor() as cur:
        cur.execute(SQL_SERVICOS, (inicio, fim, STATUS_DESDE))
        servicos = list(cur.fetchall())
        cur.execute(SQL_PRODUTOS, (inicio, fim))
        return servicos, list(cur.fetchall())


def montar(servicos, produtos, apoio, resumo):
    """[(campos da venda, [serviços], [produtos])], uma por número de venda do Vivo GO, sem o que o portal já tem."""
    from .slv import formatar_cpf
    vendas = {}
    for utc, linhas in ((False, servicos), (True, produtos)):
        for r in linhas:
            v = vendas.setdefault(int(r['venda']), {'cab': r, 'utc': utc, 's': [], 'p': []})
            v['p' if utc else 's'].append(r)
    saida = []
    for numero, v in sorted(vendas.items(), key=lambda x: (x[1]['cab']['dia'], x[0])):
        cab, doc = v['cab'], _dig(v['cab']['doc'])
        if numero in apoio.do_relatorio:
            resumo['servicos_do_relatorio'] += len(v['s'])
            v['s'] = []
        elif doc and apoio.ja_no_portal(doc, cab['dia']):
            resumo['no_portal'] += 1
            resumo['no_portal_valor'] += sum((r['receita'] or ZERO for r in v['s']), ZERO) + sum((r['valor'] or ZERO for r in v['p']), ZERO)
            continue
        if not v['s'] and not v['p']:
            continue
        loja = apoio.loja(cab['pdv'])
        vendedor, sem_cadastro = apoio.vendedor(cab['cpf_vendedor'], cab['vendedor'])
        campos = dict(
            origem='VIVOGO', id_vivogo=numero, loja_id=loja.pk if loja else None, pdv_nome=loja.name if loja else _txt(cab['pdv'], 120),
            uf=_txt(cab['uf'], 2), vendedor_id=vendedor, vendedor_nome=sem_cadastro, cliente_id=apoio.clientes.get(doc),
            cliente_nome=_txt(cab['cliente'], 200), cliente_cpf=(formatar_cpf(doc) if doc else _txt(cab['doc'], 20))[:20], comprovante_fiscal='',
            tipo_venda=' + '.join(x for x in ('Produto' if v['p'] else '', 'Serviço' if v['s'] else '') if x),
            data_venda=_quando(cab['dia'], cab['quando'], v['utc']))
        saida.append((campos, [_servico(r) for r in v['s']], [_produto(r) for r in v['p']]))
        resumo['vendas'] += 1
        resumo['servicos'] += len(v['s'])
        resumo['produtos'] += len(v['p'])
        resumo['receita_servicos'] += sum((r['receita'] or ZERO for r in v['s']), ZERO)
        resumo['receita_produtos'] += sum((r['valor'] or ZERO for r in v['p']), ZERO)
    return saida


def gravar(vendas, resumo):
    """Grava em lotes; cada lote entra inteiro ou não entra. Número de venda que já entrou é pulado."""
    from .models import Venda, VendaProduto, VendaServico
    ids = [c['id_vivogo'] for c, _s, _p in vendas]
    ja = set()
    for i in range(0, len(ids), 5000):
        ja |= set(Venda.objects.filter(id_vivogo__in=ids[i:i + 5000]).values_list('id_vivogo', flat=True))
    novas = [v for v in vendas if v[0]['id_vivogo'] not in ja]
    resumo['ja_carregadas'] += len(vendas) - len(novas)
    for i in range(0, len(novas), LOTE):
        parte = novas[i:i + LOTE]
        with transaction.atomic():
            criadas = Venda.objects.bulk_create([Venda(**c) for c, _s, _p in parte], batch_size=LOTE)
            VendaServico.objects.bulk_create([VendaServico(venda_id=v.pk, **s) for v, (_c, ss, _p) in zip(criadas, parte) for s in ss], batch_size=LOTE)
            VendaProduto.objects.bulk_create([VendaProduto(venda_id=v.pk, **p) for v, (_c, _s, ps) in zip(criadas, parte) for p in ps], batch_size=LOTE)
        resumo['gravadas'] += len(parte)


def meses(de, ate):
    """(primeiro dia, dia seguinte ao último) de cada mês entre ``de`` e ``ate``, sem passar de ``ate``."""
    m = de.replace(day=1)
    while m <= ate:
        prox = (m + timedelta(days=32)).replace(day=1)
        yield m, min(prox, ate + timedelta(days=1))
        m = prox


def carregar(de=PRIMEIRO_MES, ate=None, valendo=False, diz=print, conn=None):
    """A carga dos meses de ``de`` a ``ate``. Sem ``valendo`` só conta. Devolve (resumo total, apoio)."""
    from .indicadores import tocar_carga
    ontem = timezone.localdate() - timedelta(days=1)
    ate, apoio, total, minha = min(ate or ontem, ontem), Apoio(), Counter(), conn is None
    conn = conn or conectar()
    try:
        for inicio, fim in meses(de, ate):
            resumo = Counter()
            vendas = montar(*ler(conn, inicio, fim), apoio, resumo)
            if valendo:
                try:
                    gravar(vendas, resumo)
                finally:
                    tocar_carga(inicio)
            total.update(resumo)
            diz(f'{inicio:%m/%Y}: {resumo["vendas"]} vendas, {resumo["servicos"]} serviços (R$ {resumo["receita_servicos"] or 0:,.2f}), '
                f'{resumo["produtos"]} produtos (R$ {resumo["receita_produtos"] or 0:,.2f}) · já no portal {resumo["no_portal"]}'
                + (f' · gravadas {resumo["gravadas"]}, já carregadas {resumo["ja_carregadas"]}' if valendo else ''))
    finally:
        if minha:
            conn.close()
    return total, apoio
