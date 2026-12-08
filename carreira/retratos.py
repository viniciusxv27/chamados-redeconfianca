"""Calcula a jornada de todo o comercial de uma vez (08/12/2026).

Pedido: "em /progresso/painel/ calcule todos os usuários". O painel lê o retrato guardado no perfil de cada
consultor, e o retrato só nascia quando a pessoa (ou o SUPERADMIN) abria a jornada — 100 dos 103 consultores
apareciam como "Sem cálculo". Aqui a jornada de todos é refeita com as mesmas regras de ``regras.avaliar``:

* o D-1 (MySQL) e o ponto do Tangerino são lidos **uma vez para todo mundo** (uma consulta agrupada por vendedor e
  um ``linhas_do_periodo`` com todas as pessoas), em vez de uma leitura por consultor;
* cada pessoa ganha o retrato (``guardar_retrato``) e, se cumpriu tudo, o pedido de promoção — igual a abrir a jornada.

Roda numa thread (o botão "Calcular todos" e o próprio painel quando há retrato faltando ou de outro dia) e na
tarefa diária (``core/agendador_diario.py``), depois da leitura do comissionamento.
"""
import logging
import threading
import unicodedata
from datetime import timedelta

from django.core.cache import cache
from django.db import close_old_connections
from django.utils import timezone

from . import regras

logger = logging.getLogger(__name__)

CHAVE_ANDAMENTO = 'carreira:retratos:andamento'   # {'feitos', 'total'} enquanto roda
CHAVE_RODANDO = 'carreira:retratos:rodando'       # trava entre os processos (gunicorn)
CHAVE_RECENTE = 'carreira:retratos:recente'       # o painel não redispara logo depois de uma rodada
RECENTE_SEGUNDOS = 15 * 60
LIMITE_SEGUNDOS = 30 * 60
NOMES_POR_CONSULTA = 200
_trava = threading.Lock()


def _chave_nome(nome):
    """Como o MySQL compara o nome do vendedor (collation *_ci): sem acento, sem caixa, espaços normalizados."""
    texto = unicodedata.normalize('NFKD', nome or '')
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).casefold().split())


def _nomes(user):
    """Os nomes do vendedor no D-1, na ordem em que ``regras.erro_d1`` tenta."""
    nomes = []
    for nome in ((user.full_name or '').strip(), f'{user.first_name} {user.last_name}'.strip()):
        if nome and nome not in nomes:
            nomes.append(nome)
    return nomes


def d1_em_lote(pessoas, hoje):
    """{user_id: (vendas, erros)} dos últimos 90 dias, numa consulta agrupada; {} se o D-1 não respondeu."""
    nomes = sorted({n for p in pessoas for n in _nomes(p)})
    if not nomes:
        return {}
    por_nome = {}
    try:
        from auditoria_d1 import mysql as d1
        esc, params = d1.filtro_escopo()
        inicio, fim = hoje - timedelta(days=regras.JANELA_DIAS), hoje - timedelta(days=1)
        for i in range(0, len(nomes), NOMES_POR_CONSULTA):
            parte = nomes[i:i + NOMES_POR_CONSULTA]
            linhas = d1.consultar(
                f"""SELECT s.`Nome_do_vendedor` AS nome, COUNT(*) AS vendas,
                           COALESCE(SUM(v.status = 'DIVERGENTE'), 0) AS erros
                    FROM vendas_servicos s
                    LEFT JOIN verificacao_vendas v ON v.id_servico = s.`ID_do_serviço`
                    WHERE s.`data_da_venda` BETWEEN %s AND %s
                      AND s.`Nome_do_vendedor` IN ({', '.join(['%s'] * len(parte))}) AND {esc}
                    GROUP BY s.`Nome_do_vendedor`""",
                [inicio, fim] + parte + list(params))
            for linha in linhas:
                vendas, erros = por_nome.get(_chave_nome(linha['nome']), (0, 0))
                por_nome[_chave_nome(linha['nome'])] = (vendas + int(linha['vendas'] or 0),
                                                       erros + int(linha['erros'] or 0))
    except Exception:  # noqa: BLE001 — sem o D-1, a Qualidade fica aguardando (como na jornada)
        logger.warning('Progresso: D-1 não lido para o cálculo de todos', exc_info=True)
        return {}
    resultado, guardar = {}, {}
    for p in pessoas:
        achado = next((por_nome[_chave_nome(n)] for n in _nomes(p)
                       if por_nome.get(_chave_nome(n), (0, 0))[0]), None)
        if achado:
            resultado[p.pk] = achado
        guardar[f'carreira:d1:{p.pk}:{hoje:%Y%m%d}'] = list(achado) if achado else []
    cache.set_many(guardar, regras.TEMPO_CACHE)       # a jornada aberta depois não relê
    return resultado


def ponto_em_lote(pessoas, hoje):
    """{user_id: {'pct', 'dias_sem_batida', 'minutos_atraso'}} dos últimos 90 dias, numa leitura só."""
    com_ponto = [p for p in pessoas if getattr(p, 'tangerino_employee_id', None)]
    if not com_ponto:
        return {}
    try:
        from tangerino import pendencias
        linhas = pendencias.linhas_do_periodo(hoje - timedelta(days=regras.JANELA_DIAS), hoje - timedelta(days=1),
                                              usuarios=com_ponto, buscar=False)
        contas = pendencias.absenteismo_das_linhas(linhas, regras.TOLERANCIA_DIA)
    except Exception:  # noqa: BLE001 — sem o ponto, a Assiduidade fica aguardando (como na jornada)
        logger.warning('Progresso: ponto não lido para o cálculo de todos', exc_info=True)
        return {}
    resultado, guardar = {}, {}
    for p in com_ponto:
        conta = contas.get(p.pk)
        valor = ({'pct': conta['pct'], 'dias_sem_batida': conta['dias_sem_batida'],
                  'minutos_atraso': conta['minutos_atraso']} if conta else None)
        if valor:
            resultado[p.pk] = valor
        guardar[f'carreira:ponto:v2:{p.pk}:{hoje:%Y%m%d}'] = {**valor, 'pct': str(valor['pct'])} if valor else {}
    cache.set_many(guardar, regras.TEMPO_CACHE)
    return resultado


def calcular_todos(pessoas=None, hoje=None):
    """Refaz a jornada e grava o retrato de cada consultor do painel. Devolve (calculados, com erro, pedidos novos)."""
    from django.db.models import prefetch_related_objects

    from .models import ConfigCarreira
    from .views import _comercial

    hoje = hoje or timezone.localdate()
    pessoas = list(_comercial()) if pessoas is None else list(pessoas)
    calculados = erros = pedidos = 0
    try:
        cache.set(CHAVE_ANDAMENTO, {'feitos': 0, 'total': len(pessoas)}, LIMITE_SEGUNDOS)
        lote = {'d1': d1_em_lote(pessoas, hoje), 'ponto': ponto_em_lote(pessoas, hoje)}
        config = ConfigCarreira.atual()
        prefetch_related_objects([config], 'trilhas')       # as trilhas da Formação: uma leitura para todos
        for i, pessoa in enumerate(pessoas, 1):
            try:
                jornada = regras.avaliar(pessoa, hoje=hoje, lote=lote, config=config)
                regras.guardar_retrato(jornada)
                pedidos += bool(regras.pedir_promocao_se_concluiu(pessoa, jornada))
                calculados += 1
            except Exception:  # noqa: BLE001 — uma pessoa com problema não segura as outras
                erros += 1
                logger.exception('Progresso: jornada de %s não calculada', pessoa.pk)
            if i % 10 == 0 or i == len(pessoas):
                cache.set(CHAVE_ANDAMENTO, {'feitos': i, 'total': len(pessoas)}, LIMITE_SEGUNDOS)
    finally:
        cache.delete(CHAVE_ANDAMENTO)
    logger.info('Progresso: jornada de todos — %s calculados, %s com erro, %s pedido(s) novo(s)',
                calculados, erros, pedidos)
    return calculados, erros, pedidos


def rodando():
    return _trava.locked() or bool(cache.get(CHAVE_RODANDO)) or cache.get(CHAVE_ANDAMENTO) is not None


def andamento():
    """{'rodando', 'feitos', 'total'} para a tela."""
    passo = cache.get(CHAVE_ANDAMENTO) or {}
    return {'rodando': rodando(), 'feitos': passo.get('feitos', 0), 'total': passo.get('total', 0)}


def calcular_com_trava():
    """Roda na thread atual, a menos que já esteja rodando (neste ou noutro processo). None se não rodou."""
    if not _trava.acquire(blocking=False):
        return None
    try:
        if cache.add(CHAVE_RODANDO, 1, LIMITE_SEGUNDOS) is False:   # None = cache fora do ar: segue
            return None
        try:
            return calcular_todos()
        finally:
            cache.delete(CHAVE_RODANDO)
            cache.delete(CHAVE_ANDAMENTO)
            cache.set(CHAVE_RECENTE, 1, RECENTE_SEGUNDOS)
    finally:
        _trava.release()


def calcular_em_segundo_plano():
    """O botão "Calcular todos" e o painel: roda numa thread. False se já está rodando."""
    if rodando():
        return False

    def _rodar():
        try:
            close_old_connections()
            calcular_com_trava()
        except Exception:  # noqa: BLE001
            logger.exception('Progresso: cálculo de todos falhou')
        finally:
            close_old_connections()

    cache.set(CHAVE_ANDAMENTO, {'feitos': 0, 'total': 0}, LIMITE_SEGUNDOS)
    threading.Thread(target=_rodar, daemon=True, name='progresso-retratos').start()
    return True


def precisa_calcular(pessoas, hoje=None):
    """O painel dispara sozinho quando alguém está sem retrato ou com retrato de outro dia (e não acabou de rodar)."""
    if not pessoas or rodando() or cache.get(CHAVE_RECENTE):
        return False
    hoje = hoje or timezone.localdate()
    for p in pessoas:
        perfil = getattr(p, 'perfil_carreira', None)
        if (perfil is None or not (perfil.retrato or {}).get('requisitos') or perfil.retrato_em is None
                or timezone.localtime(perfil.retrato_em).date() < hoje):
            return True
    return False


def tarefa_diaria():
    """Chamada pelo agendador diário (core/agendador_diario.py)."""
    return calcular_com_trava()
