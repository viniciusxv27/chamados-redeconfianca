"""Todas as vendas do SAP (/sap/vendas/, 17/12/2026) — a ZS103 (``zs103_final``) item a item.

Pedido: "Precisa de uma nova aba 'Todas as vendas', e deve poder filtrar por ordem 'zs103', um campo de
filtro pra buscar por cpf, por Imei, por data e etc… para superadmin aparece todas as vendas e pro gerente e
consultor, só aparece o da própria loja, indicar também a venda sem NF ali. Zvnb = renova, Zlvc = manual,
Zlvv = vendas do projeto varejo (deixar bem claro), todas as outras, venda normal" + mini dash no topo.

- **Fonte:** a ``zs103_final`` do MySQL do SAP, lida na hora (só SELECT). São ~44 mil itens desde 06/2026 e
  cada consulta da tela leva menos de 1 s, então não há espelho no Postgres. O resultado fica 2 min no cache.
- **Ordem:** o tipo de faturamento (``tp_fat``) dá a categoria: ZVNB Renova, ZLVC Manual, ZLVV Projeto Varejo e
  o resto (ZFAN, ZLCF, vazio…) venda normal. O filtro aceita a categoria ou o código exato.
- **Venda:** a ordem de venda (``doc_vendas``). A tela lista item a item (cada IMEI), o dash conta vendas.
- **Loja:** o escritório de vendas (``escr_vend``, E047) é o centro do estoque (047E) com a letra na frente.
  Quem vê a rede (SUPERADMIN ou liberado na Visão SAP) vê tudo; os outros, só o escritório da loja do setor
  principal ([[loja-e-setor-principal]]). Setor que não é loja não vê nada.
- **Sem NF:** ``status_nf`` = "SEM NF".
- **Cliente:** a coluna ``cliente`` traz o código do cliente no SAP (58999422), não o nome; o CPF vem em ``cnpj_cpf``.
"""
import hashlib
import json
import re
from datetime import date

from django.core.cache import cache
from django.utils import timezone

from . import estoque as est
from . import mysql
from .permissions import ve_a_rede

TABELA = 'zs103_final'
POR_PAGINA = 50
CACHE_SEGUNDOS = 120

# chave: (rótulo, códigos). "normal" é tudo o que não estiver nas outras.
CATEGORIAS = {
    'manual': ('Venda manual', ('ZLVC',)),
    'renova': ('Renova', ('ZVNB',)),
    'varejo': ('Projeto Varejo', ('ZLVV',)),
}
ROTULO_NORMAL = 'Venda normal'
ORDEM_CATEGORIAS = ('normal', 'manual', 'renova', 'varejo')
_CODIGOS_ESPECIAIS = tuple(c for _, cods in CATEGORIAS.values() for c in cods)


def categoria_do_tipo(tp_fat):
    codigo = str(tp_fat or '').strip().upper()
    for chave, (_, codigos) in CATEGORIAS.items():
        if codigo in codigos:
            return chave
    return 'normal'


def rotulo_da_categoria(chave):
    return CATEGORIAS[chave][0] if chave in CATEGORIAS else ROTULO_NORMAL


def _sql_categoria():
    partes = ' '.join(f"WHEN '{c}' THEN '{chave}'" for chave, (_, cods) in CATEGORIAS.items() for c in cods)
    return f"CASE UPPER(COALESCE(tp_fat, '')) {partes} ELSE 'normal' END"


# ---------------------------------------------------------------------------
# Loja ↔ escritório de vendas
# ---------------------------------------------------------------------------
def escritorio_do_centro(centro):
    """'047E' → 'E047' (a letra do centro vai para a frente)."""
    centro = str(centro or '').strip().upper()
    return f'{centro[-1]}{centro[:-1]}' if len(centro) == 4 else ''


def escritorio_da_loja(nome):
    return escritorio_do_centro(est.centro_da_loja(nome))


def nome_do_escritorio(escritorio):
    escritorio = str(escritorio or '').strip().upper()
    if len(escritorio) == 4:
        loja = est.POR_CENTRO.get(f'{escritorio[1:]}{escritorio[0]}')
        if loja:
            return loja.nome
    return escritorio or '—'


def lojas_para_filtro():
    """[(escritório, nome)] das lojas da rede, em ordem de nome."""
    return sorted(((escritorio_do_centro(l.centro), l.nome) for l in est.LOJAS), key=lambda x: x[1])


def escopo(user):
    """(None, '') para quem vê a rede; senão ([escritório], nome da loja) — lista vazia se o setor não é loja."""
    if ve_a_rede(user):
        return None, ''
    setor = getattr(user, 'sector', None)
    nome = (getattr(setor, 'name', '') or '').strip()
    escritorio = escritorio_da_loja(nome) if nome else ''
    return ([escritorio] if escritorio else []), (nome_do_escritorio(escritorio) if escritorio else nome)


# ---------------------------------------------------------------------------
# Filtros
# ---------------------------------------------------------------------------
def _data(valor):
    try:
        return date.fromisoformat(str(valor or '').strip())
    except ValueError:
        return None


def filtros_do_request(get):
    hoje = timezone.localdate()
    de, ate = _data(get.get('de')), _data(get.get('ate'))
    if 'de' not in get and 'ate' not in get:
        de, ate = hoje.replace(day=1), hoje
    if de and ate and de > ate:
        de, ate = ate, de
    tipo = str(get.get('tipo') or '').strip()
    tipo = tipo.lower() if tipo.lower() in ORDEM_CATEGORIAS else tipo.upper()[:10]
    nf = str(get.get('nf') or '').strip().lower()
    return {
        'de': de, 'ate': ate,
        'q': ' '.join(str(get.get('q') or '').split())[:80],
        'tipo': tipo,
        'loja': str(get.get('loja') or '').strip().upper()[:4],
        'nf': nf if nf in ('sem', 'com') else '',
        'pagamento': str(get.get('pagamento') or '').strip()[:40],
    }


def _where(filtros, escritorios, com_tipo=True):
    cond, par = [], []
    if escritorios is not None:
        if not escritorios:
            return '1 = 0', []
        cond.append('escr_vend IN (' + ','.join(['%s'] * len(escritorios)) + ')')
        par += list(escritorios)
    elif filtros.get('loja'):
        cond.append('escr_vend = %s')
        par.append(filtros['loja'])
    if filtros.get('de'):
        cond.append('dt_fatura >= %s')
        par.append(filtros['de'])
    if filtros.get('ate'):
        cond.append('dt_fatura <= %s')
        par.append(filtros['ate'])
    if filtros.get('nf') == 'sem':
        cond.append("status_nf = 'SEM NF'")
    elif filtros.get('nf') == 'com':
        cond.append("COALESCE(status_nf, '') <> 'SEM NF'")
    if filtros.get('pagamento'):
        cond.append('forma_pagamento = %s')
        par.append(filtros['pagamento'])
    tipo = filtros.get('tipo') if com_tipo else ''
    if tipo == 'normal':
        cond.append("UPPER(COALESCE(tp_fat, '')) NOT IN (" + ','.join(['%s'] * len(_CODIGOS_ESPECIAIS)) + ')')
        par += list(_CODIGOS_ESPECIAIS)
    elif tipo in CATEGORIAS:
        codigos = CATEGORIAS[tipo][1]
        cond.append('UPPER(tp_fat) IN (' + ','.join(['%s'] * len(codigos)) + ')')
        par += list(codigos)
    elif tipo == 'SEM':
        cond.append("COALESCE(tp_fat, '') = ''")
    elif tipo:
        cond.append('UPPER(tp_fat) = %s')
        par.append(tipo)
    q = filtros.get('q') or ''
    if q:
        digitos = re.sub(r'\D', '', q)
        if digitos and re.fullmatch(r'[\d.\-/\s]+', q):
            # Só número: CPF/CNPJ (com ou sem pontuação), IMEI/ICCID, nota, ordem ou material.
            like = f'%{digitos}%'
            cond.append("(REPLACE(REPLACE(REPLACE(COALESCE(cnpj_cpf, ''), '.', ''), '-', ''), '/', '') LIKE %s "
                        "OR hexadecimal LIKE %s OR num_fat LIKE %s OR doc_vendas LIKE %s OR cod_mat LIKE %s)")
            par += [like] * 5
        else:
            for palavra in q.split()[:5]:
                like = f'%{palavra}%'
                cond.append('(cliente LIKE %s OR vendedor LIKE %s OR desc_material LIKE %s OR hexadecimal LIKE %s '
                            'OR doc_vendas LIKE %s OR num_fat LIKE %s OR forma_pagamento LIKE %s OR tp_fat LIKE %s)')
                par += [like] * 8
    return (' AND '.join(cond) or '1 = 1'), par


def _chave_cache(*partes):
    bruto = json.dumps(partes, default=str, sort_keys=True)
    return 'sap:vendas:' + hashlib.sha1(bruto.encode()).hexdigest()


def _no_cache(chave, buscar):
    valor = cache.get(chave)
    if valor is None:
        valor = buscar()
        cache.set(chave, valor, CACHE_SEGUNDOS)
    return valor


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
def painel(filtros, escritorios):
    """O mini dash: vendas (ordens distintas), itens e valor por categoria, e as sem NF — sem o filtro de tipo,
    para os cartões mostrarem sempre as quatro categorias do recorte."""
    where, par = _where(filtros, escritorios, com_tipo=False)

    def _buscar():
        linhas = mysql._consultar(
            f"SELECT {_sql_categoria()} AS cat, COUNT(DISTINCT doc_vendas) AS vendas, COUNT(*) AS itens, "
            f"COALESCE(SUM(vl_faturado), 0) AS valor, "
            f"COUNT(DISTINCT CASE WHEN status_nf = 'SEM NF' THEN doc_vendas END) AS sem_nf "
            f"FROM {TABELA} WHERE {where} GROUP BY 1", par)
        total = mysql._consultar(
            f"SELECT COUNT(DISTINCT doc_vendas) AS vendas, COUNT(*) AS itens, COALESCE(SUM(vl_faturado), 0) AS valor, "
            f"COUNT(DISTINCT CASE WHEN status_nf = 'SEM NF' THEN doc_vendas END) AS sem_nf, "
            f"COALESCE(SUM(CASE WHEN status_nf = 'SEM NF' THEN vl_faturado END), 0) AS valor_sem_nf "
            f"FROM {TABELA} WHERE {where}", par)
        por = {r['cat']: r for r in linhas}
        cartoes = []
        for chave in ORDEM_CATEGORIAS:
            r = por.get(chave) or {}
            cartoes.append({'chave': chave, 'rotulo': rotulo_da_categoria(chave),
                            'codigos': ', '.join(CATEGORIAS[chave][1]) if chave in CATEGORIAS else 'demais ordens',
                            'vendas': int(r.get('vendas') or 0), 'itens': int(r.get('itens') or 0),
                            'valor': r.get('valor') or 0, 'sem_nf': int(r.get('sem_nf') or 0)})
        t = total[0] if total else {}
        return {'cartoes': cartoes, 'vendas': int(t.get('vendas') or 0), 'itens': int(t.get('itens') or 0),
                'valor': t.get('valor') or 0, 'sem_nf': int(t.get('sem_nf') or 0),
                'valor_sem_nf': t.get('valor_sem_nf') or 0}

    return _no_cache(_chave_cache('painel', filtros, escritorios), _buscar)


def _linha(r):
    cat = categoria_do_tipo(r.get('tp_fat'))
    return {
        'id': r.get('id'),
        'data': _data(r.get('dt_fatura')) if isinstance(r.get('dt_fatura'), str) else r.get('dt_fatura'),
        'ordem': str(r.get('doc_vendas') or '').strip(),
        'nota': str(r.get('num_fat') or '').strip(),
        'tipo': str(r.get('tp_fat') or '').strip().upper(),
        'categoria': cat,
        'categoria_rotulo': rotulo_da_categoria(cat),
        'sem_nf': str(r.get('status_nf') or '').strip().upper() == 'SEM NF',
        'status_nf': str(r.get('status_nf') or '').strip(),
        'escritorio': str(r.get('escr_vend') or '').strip().upper(),
        'loja': nome_do_escritorio(r.get('escr_vend')),
        'cliente': str(r.get('cliente') or '').strip(),
        'cpf': str(r.get('cnpj_cpf') or '').strip(),
        'material': str(r.get('desc_material') or '').strip(),
        'cod_mat': str(r.get('cod_mat') or '').strip(),
        'imei': str(r.get('hexadecimal') or '').strip(),
        'valor_bruto': r.get('valor_bruto'),
        'desconto': abs(r.get('desconto')) if r.get('desconto') else None,
        'valor': r.get('vl_faturado'),
        'pagamento': str(r.get('forma_pagamento') or '').strip(),
        'vendedor': str(r.get('vendedor') or '').strip(),
    }


def itens(filtros, escritorios, pagina=1):
    """(linhas da página, total de itens) — mais novo primeiro, os itens da mesma ordem juntos."""
    where, par = _where(filtros, escritorios)
    pagina = max(1, int(pagina or 1))

    def _buscar():
        total = mysql._consultar(f'SELECT COUNT(*) AS n FROM {TABELA} WHERE {where}', par)
        total = int(total[0]['n']) if total else 0
        linhas = mysql._consultar(
            f"SELECT id, dt_fatura, doc_vendas, num_fat, tp_fat, status_nf, escr_vend, cliente, cnpj_cpf, "
            f"desc_material, cod_mat, hexadecimal, valor_bruto, desconto, vl_faturado, forma_pagamento, vendedor "
            f"FROM {TABELA} WHERE {where} ORDER BY dt_fatura DESC, doc_vendas DESC, id DESC LIMIT %s OFFSET %s",
            par + [POR_PAGINA, (pagina - 1) * POR_PAGINA])
        return [_linha(r) for r in linhas], total

    return _no_cache(_chave_cache('itens', filtros, escritorios, pagina), _buscar)


def opcoes():
    """Os códigos de ordem, as formas de pagamento e a última carga da tabela (10 min no cache)."""
    def _buscar():
        tipos = [str(r['t']).strip().upper() for r in mysql._consultar(
            f"SELECT DISTINCT tp_fat AS t FROM {TABELA} WHERE COALESCE(tp_fat, '') <> '' ORDER BY 1")]
        pagamentos = [str(r['p']).strip() for r in mysql._consultar(
            f"SELECT forma_pagamento AS p, COUNT(*) AS n FROM {TABELA} WHERE COALESCE(forma_pagamento, '') <> '' "
            f"GROUP BY 1 ORDER BY 2 DESC")]
        ultima = mysql._consultar(f'SELECT MAX(data_carga) AS m FROM {TABELA}')
        return {'tipos': tipos, 'pagamentos': pagamentos, 'ultima_carga': ultima[0]['m'] if ultima else None}

    chave = 'sap:vendas:opcoes'
    valor = cache.get(chave)
    if valor is None:
        valor = _buscar()
        cache.set(chave, valor, 600)
    return valor


# ---------------------------------------------------------------------------
# Projeto Varejo: o que o cliente levou junto (17/12/2026)
# ---------------------------------------------------------------------------
# Pedido: "Quando clicar no projeto varejo: identificar pelo cpf do cliente todos os possíveis produtos que o cliente
# levou junto, pegar as vendas no mesmo dia dele e caso não tenha comprado nada, destacar isso. Pode colocar indicação
# de serviço convertido também. Puxando do vivo go, só o nome do serviço e o número da venda".
#
# - Produtos: os outros itens da ZS103 com o mesmo CPF/CNPJ no mesmo dia de faturamento (de outra ordem; os itens da
#   própria ordem ZLVV são o Projeto Varejo). Quem vê só a loja vê só o que saiu pelas lojas dele.
# - Serviços: as vendas de serviço do Vivo GO do mesmo CPF no mesmo dia (``vendas.CompraVivoGo``, o espelho que o
#   portal lê do MySQL do Vivo GO a cada 5 min — a view de lá não tem índice e buscar um CPF varre tudo). Só o nome do
#   serviço (sem nome no Vivo GO — o pré-pago — vale o plano) e o número da venda; serviço cancelado sai marcado.
_CPF_SQL = "REPLACE(REPLACE(REPLACE(REPLACE(COALESCE(cnpj_cpf, ''), '.', ''), '-', ''), '/', ''), ' ', '')"


def _so_digitos(valor):
    return re.sub(r'\D', '', str(valor or ''))


def _dia(valor):
    if isinstance(valor, str):
        valor = _data(valor[:10])
    if hasattr(valor, 'date') and callable(valor.date):
        valor = valor.date()
    return valor


def junto_do_varejo(linhas, escritorios):
    """{ordem ZLVV: {'produtos': [...], 'servicos': [...], 'nada': bool, 'cpf': ..., 'dia': ...}} das linhas da página."""
    alvos = {}
    for l in linhas:
        cpf, dia = _so_digitos(l.get('cpf')), _dia(l.get('data'))
        if l.get('categoria') == 'varejo' and l.get('ordem') and cpf and dia:
            alvos[l['ordem']] = (cpf, dia)
    if not alvos:
        return {}

    def _buscar():
        pares = sorted(set(alvos.values()))
        dias = sorted({d for _c, d in pares})
        cpfs = sorted({c for c, _d in pares})
        cond = [f'dt_fatura IN ({",".join(["%s"] * len(dias))})', f'{_CPF_SQL} IN ({",".join(["%s"] * len(cpfs))})']
        par = list(dias) + cpfs
        if escritorios is not None:
            if not escritorios:
                return {}
            cond.append('escr_vend IN (' + ','.join(['%s'] * len(escritorios)) + ')')
            par += list(escritorios)
        brutos = mysql._consultar(
            f"SELECT id, dt_fatura, doc_vendas, num_fat, tp_fat, status_nf, escr_vend, cliente, cnpj_cpf, "
            f"desc_material, cod_mat, hexadecimal, valor_bruto, desconto, vl_faturado, forma_pagamento, vendedor "
            f"FROM {TABELA} WHERE {' AND '.join(cond)} ORDER BY dt_fatura, doc_vendas, id", par)
        do_par = {}
        for r in brutos:
            l = _linha(r)
            do_par.setdefault((_so_digitos(l['cpf']), _dia(l['data'])), []).append(l)
        servicos = {}
        try:
            from vendas.models import CompraVivoGo
            for s in (CompraVivoGo.objects.filter(tipo='S', cpf__in=cpfs, data_venda__in=dias)
                      .order_by('id_venda', 'item').values('cpf', 'data_venda', 'item', 'plano', 'pilar', 'id_venda',
                                                                   'data_cancelamento')):
                chave = (s['cpf'], s['data_venda'])
                lista = servicos.setdefault(chave, [])
                # o pré-pago vem sem SERVICO no Vivo GO: vale o plano
                item = {'servico': s['item'] or s['plano'] or s['pilar'] or '(sem nome)',
                        'venda': s['id_venda'] or '—', 'cancelado': bool(s['data_cancelamento'])}
                if item not in lista:
                    lista.append(item)
        except Exception:  # noqa: BLE001 — sem o espelho do Vivo GO, os produtos continuam aparecendo
            servicos = None
        saida = {}
        for ordem, (cpf, dia) in alvos.items():
            produtos = [p for p in do_par.get((cpf, dia), []) if p['ordem'] != ordem]
            serv = (servicos or {}).get((cpf, dia), [])
            ativos = [s for s in serv if not s['cancelado']]
            saida[ordem] = {'produtos': produtos, 'servicos': serv, 'sem_vivogo': servicos is None,
                            'n_produtos': len(produtos), 'n_servicos': len(ativos),
                            'valor_produtos': sum((p['valor'] or 0) for p in produtos),
                            'nada': not produtos and not ativos, 'cpf': cpf, 'dia': dia}
        return saida

    return _no_cache(_chave_cache('varejo', sorted(alvos.items()), escritorios), _buscar)
