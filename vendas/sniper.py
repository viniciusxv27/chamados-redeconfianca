"""O BSC Sniper (/vendas/painel/bsc/?visao=sniper), 29/12/2026.

A regra é a do documento "BSC Sniper - Especificação dos cálculos", só do mês corrente até o D-1:

    Nota = 50% × (100% + Impacto) + 50% × Aderência

- Impacto: por pilar, o que a loja inteira vendeu nos dias de visita contra o dia normal dela (a média diária, de segunda a sábado, dos
  dias sem nenhum sniper), com no máximo +50%, vezes o peso do pilar no BSC da loja. A Fixa é em quantidade; o resto, em receita.
- Aderência: dias de segunda a sexta com rota concluída sobre os dias úteis já decorridos, com no máximo 100%.

As rotas vêm do MySQL ``sniper_management`` (só leitura; o portal nunca grava lá) e as vendas são as do Painel Diário (``ind.fatos``).
Aqui fica a conta; as tabelas da página estão em ``painel_sniper.py``.
"""
import calendar
import logging
from collections import defaultdict
from datetime import timedelta
from urllib.parse import unquote, urlparse

from django.core.cache import cache
from django.utils import timezone

from . import indicadores as ind
from .indicadores import PILARES, SERVICOS

logger = logging.getLogger(__name__)

BANCO = 'sniper_management'
RELER = timedelta(minutes=5)          # a página se atualiza sozinha a cada minuto; as rotas mudam poucas vezes por dia
GUARDAR = 3 * 24 * 3600               # a última leitura boa cobre o MySQL fora do ar
TETO = ind.TETO_BSC                   # 150%: +50% por pilar
MINIMO_DE_DIAS = 3                    # menos de 3 dias sem sniper: o dia normal usa todos
DIAS_PARA_ELEGIVEL, DIAS_UTEIS_PADRAO = 10, 20
CONCLUIDA, AGENDADA = 'COMPLETED', 'APPROVED'
CHAVES = [p for p, _r in PILARES]
RECEITAS = ('servicos', 'produtos', 'total')


# ---------------------------------------------------------------------------
# As rotas (MySQL)
# ---------------------------------------------------------------------------
class SniperIndisponivel(RuntimeError):
    """Não deu para ler as rotas no MySQL."""


def _configs():
    """As credenciais a tentar: ``SNIPER_MYSQL_URL``, se existir; sem ela, a do Vivo GO e a do Simulador (o mesmo servidor), trocando
    só o banco. São duas porque um usuário pode abrir o banco do Vivo GO e não o dos snipers."""
    from decouple import config
    from django.conf import settings
    propria = getattr(settings, 'SNIPER_MYSQL_URL', '') or config('SNIPER_MYSQL_URL', default='')
    url, saida = propria or getattr(settings, 'VIVOGO_MYSQL_URL', ''), []
    p = urlparse(url)
    if p.hostname:
        saida.append({'host': p.hostname, 'port': p.port or 3306, 'user': unquote(p.username or ''), 'password': unquote(p.password or ''),
                      'database': (p.path or '').lstrip('/') or BANCO if propria else BANCO, 'charset': 'utf8mb4'})
    if not propria:
        from simulator.sql_realizado import _mysql_config
        saida.append({**_mysql_config(), 'database': BANCO})
    return saida


def conectar():
    import pymysql
    erro = None
    for cfg in _configs():
        try:
            con = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, **{**cfg, 'connect_timeout': 6, 'read_timeout': 20, 'write_timeout': 20})
            with con.cursor() as cur:
                cur.execute('SET SESSION TRANSACTION READ ONLY')
            return con
        except Exception as exc:  # noqa: BLE001
            erro = exc
    raise SniperIndisponivel(f'MySQL dos snipers fora do ar: {type(erro).__name__ if erro else "sem credencial"}') from erro


def ler(mes):
    """As rotas concluídas e agendadas do mês, os snipers ativos e os dias úteis configurados. Levanta se o MySQL não responder."""
    fim = mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])
    con = conectar()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT id, name, login FROM users WHERE role = 'SNIPER' AND is_active = 1 AND COALESCE(is_test, 0) <> 1 "
                        "AND LOWER(name) NOT LIKE %s ORDER BY name", ('%teste%',))
            gente = [{'id': r['id'], 'nome': (r['name'] or '').strip(), 'login': (r['login'] or '').strip().lower()} for r in cur.fetchall()]
            cur.execute("SELECT s.id, s.user_id, st.name AS loja, s.start_date, s.end_date, s.status, s.visit_result, s.feedback_text "
                        "FROM schedules s JOIN users u ON u.id = s.user_id JOIN stores st ON st.id = s.store_id "
                        "WHERE u.role = 'SNIPER' AND u.is_active = 1 AND COALESCE(u.is_test, 0) <> 1 AND LOWER(u.name) NOT LIKE %s "
                        "AND COALESCE(st.is_office, 0) <> 1 AND s.status IN (%s, %s) AND s.start_date <= %s AND s.end_date >= %s "
                        "ORDER BY s.start_date, s.id", ('%teste%', CONCLUIDA, AGENDADA, fim, mes))
            rotas = [{'id': r['id'], 'sniper': r['user_id'], 'loja': r['loja'] or '', 'de': r['start_date'], 'ate': r['end_date'],
                      'status': r['status'], 'resultado': r['visit_result'] or '', 'feedback': (r['feedback_text'] or '').strip()}
                     for r in cur.fetchall()]
            por_dia = {}
            if rotas:
                cur.execute("SELECT schedule_id, feedback_date, visit_result, feedback_text FROM schedule_day_feedbacks "
                            "WHERE feedback_date BETWEEN %s AND %s ORDER BY id", (mes, fim))
                por_dia = {(r['schedule_id'], r['feedback_date']): ((r['visit_result'] or ''), (r['feedback_text'] or '').strip())
                           for r in cur.fetchall()}
            cur.execute('SELECT working_days FROM working_days_config WHERE year = %s AND month = %s', (mes.year, mes.month))
            du = cur.fetchone()
    except Exception as exc:  # noqa: BLE001
        raise SniperIndisponivel(f'Leitura das rotas falhou: {type(exc).__name__}') from exc
    finally:
        con.close()
    return {'snipers': gente, 'rotas': rotas, 'por_dia': por_dia, 'dias_uteis': int(du['working_days']) if du and du['working_days'] else None,
            'lido_em': timezone.now()}


def rotas_do_mes(mes):
    """O que ``ler`` devolve, guardado por 5 minutos. Com o MySQL fora do ar, a última leitura boa (``velho``) ou ``None``."""
    chave = f'vendas:sniper:{mes:%Y-%m}'
    bom = cache.get(chave)
    if bom and timezone.now() - bom['lido_em'] < RELER:
        return bom
    if not cache.get(f'{chave}:falhou'):
        try:
            bom = ler(mes)
            cache.set(chave, bom, GUARDAR)
            return bom
        except SniperIndisponivel as exc:
            logger.warning('BSC Sniper: %s', exc)
            cache.set(f'{chave}:falhou', 1, 60)   # não tenta de novo a cada tela aberta
    return {**bom, 'velho': True} if bom else None


# ---------------------------------------------------------------------------
# A conta
# ---------------------------------------------------------------------------
def ultimo_dia(hoje):
    """O D-1: o último dia com venda até ontem. No dia 1º ainda é o mês que acabou de fechar."""
    ontem = hoje - timedelta(days=1)
    return max((f['dia'] for f in ind.fatos(ontem.replace(day=1), ontem)), default=ontem)


def _dias(de, ate):
    return [de + timedelta(days=i) for i in range((ate - de).days + 1)]


def _uteis(de, ate):
    return sum(1 for d in _dias(de, ate) if d.weekday() < 5)


def atingimento(real, base):
    """Vendido ÷ dia normal. Sem dia normal: 150% se vendeu, 100% (neutro) se não."""
    if base:
        return real / base
    return TETO if real else 1.0


def resumo(visitas):
    """Soma as visitas: por pilar, vendido, dia normal, variação, peso e pontos; o impacto e as receitas. Vazio sem visita."""
    if not visitas:
        return {'n': 0, 'pilares': {}, 'impacto': None, 'receitas': {}}
    pilares = {}
    for p in CHAVES:
        real, base = sum(v['real'][p] for v in visitas), sum(v['base'][p] for v in visitas)
        at, peso = atingimento(real, base), sum(v['peso'][p] for v in visitas) / len(visitas)
        pilares[p] = {'real': real, 'base': base, 'dif': real - base, 'var': at - 1, 'peso': peso, 'pontos': (min(at, TETO) - 1) * peso}
    receitas = {}
    for r in RECEITAS:
        real, base = sum(v['real'][r] for v in visitas), sum(v['base'][r] for v in visitas)
        receitas[r] = {'real': real, 'base': base, 'var': real / base - 1 if base else None}
    return {'n': len(visitas), 'pilares': pilares, 'impacto': sum(x['pontos'] for x in pilares.values()), 'receitas': receitas}


def calcular(dados, fs, d1, L=None):
    """O mês de ``d1`` até ele. ``dados``: o de ``ler``; ``fs``: os fatos do mês; ``L``: as lojas do portal.

    Devolve {visitas, linhas (o ranking), agenda, dias, uteis, decorridos, minimo, inicio, d1, fora (lojas sem par no portal)}.
    """
    L = L if L is not None else ind.lojas()
    inicio, fim = d1.replace(day=1), d1.replace(day=calendar.monthrange(d1.year, d1.month)[1])
    chave_da_loja = {ind.norm(x['nome']): k for k, x in L.items()}

    vendido = defaultdict(float)
    for f in fs:
        if f['loja'] and inicio <= f['dia'] <= d1:
            vendido[f['loja'], f['dia'], f['pilar']] += f['qtd'] if f['pilar'] == 'fixa' else f['valor']
            vendido[f['loja'], f['dia'], 'servicos' if f['pilar'] in SERVICOS else 'produtos'] += f['valor']
            vendido[f['loja'], f['dia'], 'total'] += f['valor']

    # Rota de vários dias vira uma linha por dia, dentro do mês; a mesma loja no mesmo dia conta uma visita só por sniper.
    com_sniper, visitas, agenda, fora = defaultdict(set), {}, defaultdict(dict), set()
    for r in dados['rotas']:
        loja = chave_da_loja.get(ind.norm(r['loja']))
        for dia in _dias(max(r['de'], inicio), min(r['ate'], fim)):
            na_agenda = agenda[r['sniper']].setdefault(dia, {'feita': [], 'marcada': []})
            lista = na_agenda['feita' if r['status'] == CONCLUIDA else 'marcada']
            if r['loja'] not in lista:
                lista.append(r['loja'])
            if r['status'] != CONCLUIDA:
                continue
            if not loja:
                fora.add(r['loja'])
                continue
            com_sniper[loja].add(dia)
            if dia > d1:
                continue
            v = visitas.setdefault((r['sniper'], loja, dia), {'sniper': r['sniper'], 'loja': loja, 'dia': dia, 'resultado': '', 'feedback': ''})
            resultado, feedback = dados['por_dia'].get((r['id'], dia)) or (r['resultado'], r['feedback'])
            v['resultado'], v['feedback'] = v['resultado'] or resultado, v['feedback'] or feedback

    candidatos = [d for d in _dias(inicio, d1) if d.weekday() < 6]
    normais = {}

    def dia_normal(loja):
        if loja not in normais:
            livres = [d for d in candidatos if d not in com_sniper[loja]]
            dias = livres if len(livres) >= MINIMO_DE_DIAS else candidatos
            base = {}
            for m in CHAVES + list(RECEITAS):
                # Fora a Fixa, o dia sem venda do pilar não entra na média (é a regra em vigor, seção 7.1 do documento).
                valores = [vendido[loja, d, m] for d in dias if (loja, d, m) in vendido]
                divisor = len(valores) if m in CHAVES and m != 'fixa' else len(dias)
                base[m] = sum(valores) / divisor if divisor else 0.0
            normais[loja] = {'base': base, 'dias': len(dias), 'todos': len(livres) < MINIMO_DE_DIAS}
        return normais[loja]

    for (_s, loja, dia), v in visitas.items():
        v['real'] = {m: vendido.get((loja, dia, m), 0.0) for m in CHAVES + list(RECEITAS)}
        v['base'] = dia_normal(loja)['base']
        pesos = ind.PESOS_SEM_FIBRA if L[loja]['sem_fibra'] else ind.PESOS_COM_FIBRA
        v['peso'] = {p: pesos[p] / 100 for p in CHAVES}
        v['var_total'] = v['real']['total'] / v['base']['total'] - 1 if v['base']['total'] else None
    todas = sorted(visitas.values(), key=lambda v: (v['dia'], v['loja'], v['sniper']))

    passados, uteis = _uteis(inicio, d1), dados['dias_uteis']
    decorridos = uteis * passados / _uteis(inicio, fim) if uteis else float(passados)
    minimo = DIAS_PARA_ELEGIVEL * decorridos / (uteis or DIAS_UTEIS_PADRAO)
    linhas = []
    for s in dados['snipers']:
        r = resumo([v for v in todas if v['sniper'] == s['id']])
        dias = sum(1 for d, a in agenda[s['id']].items() if a['feita'] and d <= d1 and d.weekday() < 5)
        aderencia = min(1.0, dias / decorridos) if decorridos else 0.0
        vazio = r['impacto'] is None
        nota = None if vazio and not dias else (0 if vazio else .5 * (1 + r['impacto'])) + .5 * aderencia
        linhas.append({**s, **r, 'dias': dias, 'aderencia': aderencia, 'nota': nota, 'eleg': dias > 0 and dias >= minimo - 1e-9})
    linhas.sort(key=lambda x: (x['nota'] is None, not x['eleg'], -(x['nota'] or 0), -(x['impacto'] or 0), x['nome']))
    for i, x in enumerate(linhas, 1):
        x['pos'] = i
    return {'visitas': todas, 'linhas': linhas, 'agenda': agenda, 'normais': normais, 'dias': [d for d in _dias(inicio, d1) if d.weekday() < 5],
            'uteis': uteis, 'decorridos': decorridos, 'minimo': minimo, 'inicio': inicio, 'd1': d1, 'fora': sorted(fora)}


def do_mes(hoje):
    """A conta do mês corrente até o D-1, com ``lido_em`` e ``velho`` da leitura das rotas; ``None`` sem as rotas."""
    d1 = ultimo_dia(hoje)
    dados = rotas_do_mes(d1.replace(day=1))
    if not dados:
        return None
    return {**calcular(dados, ind.fatos(d1.replace(day=1), d1), d1), 'lido_em': dados['lido_em'], 'velho': bool(dados.get('velho'))}


def no_portal(gente):
    """{id do sniper: {nome, foto, coord}} do cadastro do portal: o login de lá é "nome.sobrenome" ("carlos.silva")."""
    saida = {}
    for s in gente:
        partes = [ind.norm(x) for x in s['login'].split('.') if x] or ind.norm(s['nome']).split()
        achados = [x for x in ind.snipers() if ind.norm(x['nome']).split()[:1] == partes[:1] and set(partes) <= set(ind.norm(x['nome']).split())]
        if len(achados) == 1:
            saida[s['id']] = achados[0]
    return saida
