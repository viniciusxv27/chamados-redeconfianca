"""Espelho das contagens LVUT no banco do sistema de auditoria (21/12/2026).

Pedido: "quero que todas as contagens, seja contada tambem em ... rede_confianca_auditoria na estrutura do
banco que esta la, sem alterar nada que ja foi feito naquele banco, somente sincronizar as leituras la".

Cada ``ContagemLVUT`` vira uma auditoria lá, no formato que o sistema de auditoria já grava:

* ``Auditorias``: uma linha (id = uuid5 fixo da contagem), loja como lá ("ANCHIETA", "CENTRO VIX"), tipo pela
  categoria ("Smartphone", "SIM CARD", "Eletrônicos", "Peliculas"), ``draft`` enquanto conta e ``finalizada``
  depois;
* ``AuditoriaProdutos``: o que o SAP esperava (a lista congelada), uma linha por unidade, depósito LVUT;
* ``AuditoriaBips``: cada bip (``encontrado`` 1 = estava na lista, 0 = fora da lista); bip desfeito sai;
* ``AuditoriaResultados``: ao finalizar, o relatório e as discrepâncias (faltando = "Pendente", fora da lista
  = "Extra (Não encontrado)"), com a resolução do Centro de Recuperação como justificativa.

Só se escreve nas linhas da própria contagem (pelo id dela): nada do que o sistema de auditoria gravou é
alterado. A tabela ``Base`` (envio com fotos e valores) fica de fora: o portal não tem o preço dos itens.

Quando: depois de cada começo, bip, desfazer, finalização e resolução (numa thread, depois do commit) e às
6h30 para as contagens dos últimos 45 dias (o que falhou entra aí). É idempotente: compara o que está lá com o
que está aqui. Vários servidores no mesmo banco: ``GET_LOCK`` do MySQL por contagem.

Conexão: ``AUDITORIA_MYSQL_URL`` se existir; senão o servidor e o usuário da ``VIVOGO_MYSQL_URL`` com o banco
``rede_confianca_auditoria``. Nos testes só roda com ``RC_TESTE_ESPELHO_AUDITORIA=1``.
"""
import json
import logging
import os
import threading
import uuid
from collections import defaultdict
from datetime import timedelta
from urllib.parse import unquote, urlparse

from django.core.cache import cache
from django.db import close_old_connections, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

BANCO = 'rede_confianca_auditoria'
DIAS_DA_TAREFA = 45
ESPERA_TRAVA = 15
NAMESPACE = uuid.UUID('6f1d3c52-8a0e-4b8e-9c3f-2d7a5e4b1c90')

TIPO = {'SMARTPHONES': 'Smartphone', 'ELETRONICOS': 'Eletrônicos', 'SIMCARD': 'SIM CARD', 'PELICULAS': 'Peliculas'}
# Classe do item como o sistema de auditoria escreve (películas lá são "Essenciais").
CLASSE = {'SMARTPHONES': 'Smartphone', 'ELETRONICOS': 'Eletrônicos', 'SIMCARD': 'SIM CARD',
          'PELICULAS': 'Essenciais'}
# Grafia da loja lá que difere do pdv de auditoria_sap.estoque.LOJAS.
LOJA_LA = {'222L': 'CARAPICUÍBA'}


def ligado():
    from core.utils import processo_de_teste
    return not processo_de_teste() or os.environ.get('RC_TESTE_ESPELHO_AUDITORIA') == '1'


def id_da_auditoria(contagem_id):
    return str(uuid.uuid5(NAMESPACE, f'portal-rotina-adm-lvut-{contagem_id}'))


def loja_la(contagem):
    from auditoria_sap.estoque import POR_CENTRO
    if contagem.centro in LOJA_LA:
        return LOJA_LA[contagem.centro]
    loja = POR_CENTRO.get(contagem.centro)
    if loja:
        return loja.pdv
    nome = ' '.join((contagem.loja.name if contagem.loja_id else '').split()).upper()
    return nome[5:] if nome.startswith('LOJA ') else nome


def _config():
    from decouple import config
    url = (config('AUDITORIA_MYSQL_URL', default='') or '').strip()
    banco = None
    if not url:
        url, banco = (config('VIVOGO_MYSQL_URL', default='') or '').strip(), BANCO
    p = urlparse(url)
    if not p.hostname:
        raise RuntimeError('Sem AUDITORIA_MYSQL_URL nem VIVOGO_MYSQL_URL: não há onde espelhar a contagem.')
    return {'host': p.hostname, 'port': p.port or 3306, 'user': unquote(p.username or ''),
            'password': unquote(p.password or ''), 'database': banco or p.path.lstrip('/') or BANCO,
            'charset': 'utf8mb4', 'connect_timeout': 10, 'read_timeout': 60, 'write_timeout': 60}


def _conectar():
    import pymysql
    return pymysql.connect(autocommit=False, **_config())


def _travar(cur, nome):
    cur.execute('SELECT GET_LOCK(%s, %s)', (nome, ESPERA_TRAVA))
    linha = cur.fetchone()
    return bool(linha and linha[0] == 1)


def _soltar(cur, nome):
    cur.execute('SELECT RELEASE_LOCK(%s)', (nome,))
    cur.fetchone()


def _hora(dt):
    """Hora local sem fuso (como o sistema de auditoria grava)."""
    return timezone.localtime(dt).replace(tzinfo=None, microsecond=0) if dt else None


def _texto(v, n):
    return (v or '')[:n]


def _codigo_do_bip(leitura):
    if leitura.chave[:2] in ('S:', 'Q:'):
        return leitura.chave[2:].split('#', 1)[0]
    return leitura.codigo


# ── As quatro tabelas ──────────────────────────────────────────────────────
def _auditoria(cur, c, aid):
    from .models import ContagemLVUT
    status = 'finalizada' if c.status == ContagemLVUT.FINALIZADA else 'draft'
    agora = _hora(c.finalizada_em or timezone.now())
    cur.execute('SELECT id FROM `Auditorias` WHERE id = %s', (aid,))
    if cur.fetchone():
        cur.execute('UPDATE `Auditorias` SET status = %s, total_produtos = %s, atualizado_em = %s WHERE id = %s',
                    (status, c.total_esperado, agora, aid))
    else:
        cur.execute('INSERT INTO `Auditorias` (id, loja, tipo_auditoria, status, total_produtos, classe_filtro, '
                    'criado_em, atualizado_em) VALUES (%s, %s, %s, %s, %s, NULL, %s, %s)',
                    (aid, _texto(loja_la(c), 100), TIPO.get(c.categoria, c.categoria), status, c.total_esperado,
                     _hora(c.iniciada_em), agora))


def _produtos(cur, c, aid):
    """O esperado do SAP (congelado ao começar): grava uma vez, uma linha por unidade."""
    cur.execute('SELECT COUNT(*) FROM `AuditoriaProdutos` WHERE auditoria_id = %s', (aid,))
    if cur.fetchone()[0]:
        return 0
    classe = CLASSE.get(c.categoria, '')
    linhas = []
    for e in c.esperado or []:
        serial = e.get('t') != 'q'
        for _ in range(1 if serial else int(e.get('q') or 0)):
            linhas.append((aid, _texto(e.get('c'), 100), _texto(e.get('m'), 50), _texto(e.get('n'), 255), 1, classe,
                           'LVUT', 'DEPS', _texto(e.get('c'), 100) if serial else '', ''))
    if linhas:
        cur.executemany('INSERT INTO `AuditoriaProdutos` (auditoria_id, codigo, codigo_material, nome, quantidade, '
                        'classe, deposito, status_sistema, imei_inicial, imei_final) '
                        'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)', linhas)
    return len(linhas)


def _bips(cur, c, aid, leituras):
    """Deixa os bips de lá iguais aos daqui: põe o que falta e tira o que foi desfeito (só desta contagem)."""
    from .models import LeituraLVUT
    classe = CLASSE.get(c.categoria, '')
    querer = defaultdict(list)
    for l in leituras:
        achou = 1 if l.resultado == LeituraLVUT.CONTADO else 0
        querer[(_codigo_do_bip(l)[:100], achou)].append(l)
    cur.execute('SELECT id, codigo, encontrado FROM `AuditoriaBips` WHERE auditoria_id = %s ORDER BY id', (aid,))
    sobrando = []
    tem = defaultdict(int)
    for bid, codigo, achou in cur.fetchall():
        chave = (codigo, int(achou))
        if tem[chave] < len(querer.get(chave, ())):
            tem[chave] += 1
        else:
            sobrando.append(bid)
    if sobrando:
        cur.execute('DELETE FROM `AuditoriaBips` WHERE auditoria_id = %s AND id IN (%s)'
                    % ('%s', ', '.join(['%s'] * len(sobrando))), (aid, *sobrando))
    novos = []
    for (codigo, achou), lista in querer.items():
        for l in lista[tem[(codigo, achou)]:]:
            novos.append((aid, codigo, _texto(l.codigo, 100), _texto(l.nome, 255) or 'N/A', achou, 1,
                          classe if achou else '', _texto(l.codigo, 255), 'simples', '', '', _hora(l.lido_em)))
    novos.sort(key=lambda x: x[-1] or timezone.now().replace(tzinfo=None))
    if novos:
        cur.executemany('INSERT INTO `AuditoriaBips` (auditoria_id, codigo, codigo_original, nome, encontrado, '
                        'quantidade, classe, imei_info, tipo_bip, imei_inicial_bip, imei_final_bip, criado_em) '
                        'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)', novos)
    return len(novos), len(sobrando)


def _discrepancias(c, leituras):
    from . import lvut
    from .models import DivergenciaLVUT, LeituraLVUT

    def item(codigo, nome, tipo, esperada, encontrada, justificativa='', descricao=''):
        return {'codigo': codigo, 'nome': nome, 'tipo': tipo, 'quantidade_esperada': esperada,
                'quantidade_encontrada': encontrada, 'justificativa': justificativa, 'protocolo_ztroca': '',
                'numero_chamado': '', 'rpar': '', 'descricao': descricao}

    if c.resultado_id:
        saida = []
        for d in DivergenciaLVUT.objects.filter(contagem_id=c.resultado_id).order_by('tipo', 'id'):
            falta = d.tipo == DivergenciaLVUT.FALTA
            just = d.get_resolucao_display() if d.resolucao else ('Produto não encontrado' if falta else '')
            saida.append(item(d.codigo, d.nome, 'Pendente' if falta else 'Extra (Não encontrado)', 1 if falta else 0,
                              0 if falta else 1, just, d.observacao or ''))
        return saida
    lidas = {l.chave for l in leituras if l.resultado == LeituraLVUT.CONTADO}
    saida = [item(e['c'], e['n'], 'Pendente', 1, 0, 'Produto não encontrado')
             for e, q in lvut.pendentes(c, lidas) for _ in range(q)]
    saida += [item(l.codigo, l.nome, 'Extra (Não encontrado)', 0, 1) for l in leituras
              if l.resultado == LeituraLVUT.SOBRA]
    return saida


def _resultado(cur, c, aid, leituras):
    from .models import LeituraLVUT
    esperado = c.total_esperado
    contados = sum(1 for l in leituras if l.resultado == LeituraLVUT.CONTADO)
    extras = sum(1 for l in leituras if l.resultado == LeituraLVUT.SOBRA)
    faltantes = max(esperado - contados, 0)
    relatorio = {'loja': loja_la(c), 'quantidade_esperada': esperado, 'quantidade_encontrada': contados,
                 'percentual_auditoria': round(contados * 100 / esperado, 2) if esperado else 0.0,
                 'produtos_faltantes': faltantes, 'produtos_extras': extras, 'produtos_com_discrepancia': 0,
                 'valor_bipado': 0, 'valor_pendente': 0,
                 'status': 'completo' if not faltantes and not extras else 'com_discrepancias'}
    rel = json.dumps(relatorio, ensure_ascii=False)
    dis = json.dumps(_discrepancias(c, leituras), ensure_ascii=False)
    cur.execute('SELECT id FROM `AuditoriaResultados` WHERE auditoria_id = %s ORDER BY id', (aid,))
    linha = cur.fetchone()
    if linha:
        cur.execute('UPDATE `AuditoriaResultados` SET relatorio_json = %s, discrepancias_json = %s WHERE id = %s '
                    'AND auditoria_id = %s', (rel, dis, linha[0], aid))
    else:
        cur.execute('INSERT INTO `AuditoriaResultados` (auditoria_id, relatorio_json, discrepancias_json, criado_em) '
                    'VALUES (%s, %s, %s, %s)', (aid, rel, dis, _hora(c.finalizada_em)))
    return relatorio


def sincronizar(contagem_id):
    """Deixa a auditoria da contagem lá igual à daqui. Devolve um resumo, ou None se não rodou."""
    if not ligado():
        return None
    from .models import ContagemLVUT
    c = ContagemLVUT.objects.select_related('loja').filter(pk=contagem_id).first()
    if c is None:
        return None
    leituras = list(c.leituras.order_by('lido_em', 'id'))
    aid = id_da_auditoria(c.pk)
    con = _conectar()
    try:
        cur = con.cursor()
        trava = f'portal_lvut_{c.pk}'
        if not _travar(cur, trava):
            logger.warning('Espelho LVUT: contagem %s ocupada em outro servidor; fica para a próxima', c.pk)
            return None
        try:
            _auditoria(cur, c, aid)
            produtos = _produtos(cur, c, aid)
            postos, tirados = _bips(cur, c, aid, leituras)
            rel = _resultado(cur, c, aid, leituras) if c.status == ContagemLVUT.FINALIZADA else None
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            _soltar(cur, trava)
    finally:
        con.close()
    return {'auditoria_id': aid, 'produtos': produtos, 'bips_postos': postos, 'bips_tirados': tirados,
            'resultado': rel}


def _rodar(contagem_id):
    chave, de_novo = f'rotina_adm:espelho_lvut:{contagem_id}', f'rotina_adm:espelho_lvut:{contagem_id}:de_novo'
    if not cache.add(chave, 1, 300):
        cache.set(de_novo, 1, 300)          # quem está rodando dá mais uma volta
        return
    try:
        for _ in range(5):
            cache.delete(de_novo)
            sincronizar(contagem_id)
            if not cache.get(de_novo):
                break
    except Exception:  # noqa: BLE001 — o espelho nunca atrapalha a contagem
        logger.exception('Espelho LVUT: contagem %s não foi para o banco da auditoria', contagem_id)
    finally:
        cache.delete(chave)


def _na_thread(contagem_id):
    try:
        _rodar(contagem_id)
    finally:
        close_old_connections()


def depois(contagem_id):
    """Chamado por quem mexe na contagem: espelha depois do commit (numa thread; no teste, na hora)."""
    if not contagem_id or not ligado():
        return
    from core.utils import processo_de_teste
    if processo_de_teste():
        transaction.on_commit(lambda: _rodar(contagem_id))
    else:
        transaction.on_commit(lambda: threading.Thread(target=_na_thread, args=(contagem_id,),
                                                       name='lvut-espelho', daemon=False).start())


def tarefa_diaria():
    """Espelha as contagens dos últimos 45 dias (pega o que falhou na hora)."""
    from .models import ContagemLVUT
    desde = timezone.now() - timedelta(days=DIAS_DA_TAREFA)
    feitas = falhas = 0
    for pk in ContagemLVUT.objects.filter(iniciada_em__gte=desde).order_by('id').values_list('pk', flat=True):
        try:
            sincronizar(pk)
            feitas += 1
        except Exception:  # noqa: BLE001
            falhas += 1
            logger.exception('Espelho LVUT: contagem %s falhou na rodada diária', pk)
    return {'contagens': feitas, 'falhas': falhas}
