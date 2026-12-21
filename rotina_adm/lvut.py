"""Contagem LVUT por bipagem e Centro de Recuperação LVUT (30/11/2026).

Pedido: o botão "Registrar contagem" da /rotina-adm/ abre uma contagem que, depois de começada, não para
nem se abandona. Os itens a contar saem do SAP, por loja:

    SELECT * FROM estoque_mb52 WHERE centro LIKE "<centro>" AND deposito = "LVUT"
    SELECT * FROM estoque_iq09 WHERE centro LIKE "<centro>" AND deposito = "LVUT"

com a conexão da ``VIVOGO_MYSQL_URL`` trocando o banco para ``SAP``. As duas tabelas guardam todas as
cargas (90 em 30/11/2026, 7–8 por dia): as consultas ficam só na última (``execucao_id`` mais alto), senão
cada serial viria 90 vezes. O centro de cada loja é o de-para que o portal já tinha
(``auditoria_sap.estoque.LOJAS``, igual à planilha "Acompanhamento E.A e Vivo +").

Como se conta:
- cada unidade da IQ09 tem serial (IMEI/ICCID): conta bipando o serial;
- a MB52 dá a quantidade por material; o que passa das unidades com serial (quase só acessório sem
  serial — 60 unidades na Masterplace em 30/11) conta bipando o código do material, uma vez por unidade;
- cada bip é gravado na hora (``LeituraLVUT``): é o rascunho;
- bip fora da lista vira sobra; bip de item de outra categoria da loja só avisa; código de material de
  produto com serial pede o serial.

Ao finalizar, o que não foi bipado é "faltando", o que sobrou é "sobrando"; viram ``DivergenciaLVUT`` e a
``ContagemEstoque`` (a que a Missão Guardião pontua) com itens = esperados + sobras e divergências =
faltando + sobrando. No Centro de Recuperação a loja resolve item a item; com todos resolvidos a contagem
fica regularizada e o Protocolo de Recuperação devolve os pontos.
"""
import logging
import re
from collections import Counter
from datetime import datetime
from urllib.parse import unquote, urlparse

from django.db import IntegrityError, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

DEPOSITO = 'LVUT'
BANCO = 'SAP'
TEMPO_DE_CONEXAO = 10
TEMPO_DE_LEITURA = 120
MAX_CODIGO = 64


def _espelhar(contagem_id):
    """Leva a contagem para o banco do sistema de auditoria (espelho_auditoria.py), depois do commit."""
    from .espelho_auditoria import depois
    depois(contagem_id)


class SapForaDoAr(RuntimeError):
    """Não deu para ler o estoque do SAP agora."""


# ── Conexão e leitura ──────────────────────────────────────────────────────
def _config_sap():
    from decouple import config
    url = (config('VIVOGO_MYSQL_URL', default='') or '').strip()
    if url:
        p = urlparse(url)
        if p.hostname:
            return {'host': p.hostname, 'port': p.port or 3306, 'user': unquote(p.username or ''),
                    'password': unquote(p.password or ''), 'database': BANCO, 'charset': 'utf8mb4',
                    'connect_timeout': TEMPO_DE_CONEXAO, 'read_timeout': TEMPO_DE_LEITURA}
    # Sem VIVOGO_MYSQL_URL: a mesma credencial que a /sap/ já usa (mesmo servidor e usuário).
    from auditoria_sap import mysql
    return mysql._config()


def _conectar():
    try:
        import pymysql
        from pymysql.cursors import DictCursor
        return pymysql.connect(cursorclass=DictCursor, **_config_sap())
    except Exception as exc:  # noqa: BLE001
        logger.warning('Contagem LVUT: SAP fora do ar: %s', exc)
        raise SapForaDoAr('Não deu para ler o estoque do SAP agora. Tente de novo em alguns minutos.') from exc


def ler_lvut(centro):
    """(linhas da MB52, linhas da IQ09, carga da MB52, carga da IQ09) do LVUT do centro, na última carga."""
    con = _conectar()
    try:
        with con.cursor() as cur:
            cur.execute('SELECT (SELECT MAX(execucao_id) FROM estoque_mb52) AS mb52, '
                        '(SELECT MAX(execucao_id) FROM estoque_iq09) AS iq09')
            cargas = cur.fetchone() or {}
            mb52, iq09 = cargas.get('mb52') or '', cargas.get('iq09') or ''
            cur.execute('SELECT * FROM estoque_mb52 WHERE centro LIKE %s AND deposito = %s AND execucao_id = %s',
                        (centro, DEPOSITO, mb52))
            linhas_mb52 = list(cur.fetchall())
            cur.execute('SELECT * FROM estoque_iq09 WHERE centro LIKE %s AND deposito = %s AND execucao_id = %s',
                        (centro, DEPOSITO, iq09))
            linhas_iq09 = list(cur.fetchall())
        return linhas_mb52, linhas_iq09, mb52, iq09
    except SapForaDoAr:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning('Contagem LVUT: falha lendo o SAP: %s', exc)
        raise SapForaDoAr('Não deu para ler o estoque do SAP agora. Tente de novo em alguns minutos.') from exc
    finally:
        try:
            con.close()
        except Exception:  # noqa: BLE001
            pass


def centro_da_loja(loja):
    from auditoria_sap.estoque import centro_da_loja as centro
    return centro(getattr(loja, 'name', '') or '')


def normalizar(codigo):
    """O que o leitor manda (com espaço, quebra de linha, minúsculas) vira o código comparável."""
    return re.sub(r'\s+', '', str(codigo or '')).upper()[:MAX_CODIGO]


def _sem_zeros(codigo):
    return codigo.lstrip('0') or codigo


def _texto(v):
    return ' '.join(str(v if v is not None else '').split())


def _numero(v):
    """A quantidade da MB52 vem em texto ("2", "1,0"): mesma leitura do /sap/estoque/."""
    from auditoria_sap.estoque import _numero as numero
    return int(round(numero(v)))


def _data_da_carga(execucao):
    m = re.search(r'(\d{8})_(\d{6})', execucao or '')
    if not m:
        return None
    return timezone.make_aware(datetime.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S'))


# ── Categoria (as 4 da contagem) ───────────────────────────────────────────
def _sem_acento(texto):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFKD', str(texto or '').lower()) if not unicodedata.combining(c))


# As mesmas do /sap/estoque/ (auditoria_sap.estoque.SIM_CARD). "recarga" sozinha não: "APPLE CABO RECARGA
# TRANÇADO" é cabo.
PALAVRAS_SIM = ('sim card', 'simcard', 'chip ', 'e-sim', 'esim ', 'cartao rec', 'iccid')
PALAVRAS_PELICULA = ('pelicula',)
PALAVRAS_ACESSORIO = ('capa ', 'case ', 'capinha', 'cabo ', 'carregador', 'fone', 'suporte', 'kit ')
PALAVRAS_CELULAR = ('smartphone', 'iphone', 'galaxy', 'moto g', 'motorola', 'redmi', 'xiaomi', 'poco ')


def _foto():
    """A fotografia do /sap/estoque/ (nome comercial e categoria), se der; None se não."""
    try:
        from auditoria_sap import estoque
        return estoque.fotografia()
    except Exception:  # noqa: BLE001 — sem catálogo, decide pela descrição do SAP
        logger.info('Contagem LVUT: fotografia do estoque indisponível; categoria pela descrição', exc_info=True)
        return None


def categoria_do_item(material, descricao, foto=None):
    """SMARTPHONES | ELETRONICOS | SIMCARD | PELICULAS, pela categoria do /sap/estoque/ ou pela descrição."""
    from .models import ContagemEstoque as C
    nome, categoria, sub = descricao, '', ''
    if foto is not None:
        try:
            from auditoria_sap import estoque
            p = estoque.produto(foto, material)
            nome, categoria, sub = f"{p['nome']} {descricao}", p['categoria'], p['subcategoria']
        except Exception:  # noqa: BLE001
            pass
    texto = f' {_sem_acento(nome)} '
    if any(p in texto for p in PALAVRAS_SIM) or _sem_acento(sub) == 'chip':
        return C.SIMCARD
    if any(p in texto for p in PALAVRAS_PELICULA) or _sem_acento(sub) == 'peliculas':
        return C.PELICULAS
    if categoria:
        return C.SMARTPHONES if _sem_acento(categoria) == 'smartphone' else C.ELETRONICOS
    if any(p in texto for p in PALAVRAS_ACESSORIO):
        return C.ELETRONICOS
    if any(p in texto for p in PALAVRAS_CELULAR):
        return C.SMARTPHONES
    return C.ELETRONICOS


def _nome(material, descricao, foto):
    if foto is not None:
        try:
            from auditoria_sap import estoque
            return estoque.produto(foto, material)['nome'][:200]
        except Exception:  # noqa: BLE001
            pass
    return (descricao or material).title()[:200]


def montar_lista(linhas_mb52, linhas_iq09, foto=None):
    """{categoria: [itens esperados]} e {código: categoria} do LVUT da loja (a partir das duas consultas)."""
    descricoes, qtd_mb52 = {}, Counter()
    for r in linhas_mb52:
        material = _texto(r.get('material'))
        if not material:
            continue
        descricoes.setdefault(material, _texto(r.get('texto_breve_material')))
        qtd_mb52[material] += _numero(r.get('utilizacao_livre'))
    seriais, vistos = [], set()
    for r in linhas_iq09:
        material, serial = _texto(r.get('material')), normalizar(r.get('n_de_serie'))
        if not material or not serial or serial in vistos:
            continue
        vistos.add(serial)
        descricoes.setdefault(material, _texto(r.get('denominacao')))
        seriais.append((material, serial))
    com_serial = Counter(m for m, _s in seriais)
    cache_cat, cache_nome = {}, {}

    def cat(m):
        if m not in cache_cat:
            cache_cat[m] = categoria_do_item(m, descricoes.get(m, ''), foto)
        return cache_cat[m]

    def nome(m):
        if m not in cache_nome:
            cache_nome[m] = _nome(m, descricoes.get(m, ''), foto)
        return cache_nome[m]

    por_categoria = {}
    for material, serial in seriais:
        por_categoria.setdefault(cat(material), []).append({'t': 's', 'c': serial, 'm': material, 'n': nome(material)})
    for material, qtd in sorted(qtd_mb52.items()):
        resto = qtd - com_serial.get(material, 0)
        if resto > 0:
            por_categoria.setdefault(cat(material), []).append(
                {'t': 'q', 'c': normalizar(material), 'm': material, 'n': nome(material), 'q': resto})
    codigos = {}
    for categoria, itens in por_categoria.items():
        for e in itens:
            codigos.setdefault(e['c'], categoria)
            codigos.setdefault(normalizar(e['m']), categoria)
    for itens in por_categoria.values():
        itens.sort(key=lambda e: (e['n'], e['c']))
    return por_categoria, codigos


# ── Começar ────────────────────────────────────────────────────────────────
def aberta_de(user):
    from .models import ContagemLVUT
    return (ContagemLVUT.objects.filter(status=ContagemLVUT.ABERTA, iniciada_por=user)
            .select_related('loja').order_by('iniciada_em').first())


def aberta_da_loja(loja, categoria):
    from .models import ContagemLVUT
    return ContagemLVUT.objects.filter(status=ContagemLVUT.ABERTA, loja=loja, categoria=categoria).first()


def iniciar(loja, categoria, user):
    """(contagem, erro). Lê o SAP e congela a lista; se a loja já tem essa categoria em contagem, devolve ela."""
    from .models import ContagemEstoque, ContagemLVUT
    if categoria not in dict(ContagemEstoque.CATEGORIAS):
        return None, 'Escolha a categoria a contar.'
    existente = aberta_da_loja(loja, categoria)
    if existente:
        return existente, ''
    centro = centro_da_loja(loja)
    if not centro:
        return None, (f'A {loja.name} não tem centro SAP no de-para das lojas: não dá para puxar o estoque LVUT. '
                      'Peça ao suporte para cadastrar o centro da loja.')
    try:
        mb52, iq09, carga_mb52, carga_iq09 = ler_lvut(centro)
    except SapForaDoAr as exc:
        return None, str(exc)
    por_categoria, codigos = montar_lista(mb52, iq09, _foto())
    esperado = por_categoria.get(categoria) or []
    if not esperado:
        return None, (f'O SAP não tem nada de {dict(ContagemEstoque.CATEGORIAS)[categoria]} no LVUT da '
                      f'{loja.name} (centro {centro}) na última carga: não há o que contar.')
    outros = {c: cat for c, cat in codigos.items() if cat != categoria}
    try:
        with transaction.atomic():
            contagem = ContagemLVUT.objects.create(
                loja=loja, categoria=categoria, centro=centro, carga_mb52=carga_mb52, carga_iq09=carga_iq09,
                carga_em=_data_da_carga(carga_iq09) or _data_da_carga(carga_mb52), esperado=esperado,
                outros=outros, iniciada_por=user)
    except IntegrityError:          # outra pessoa da loja começou a mesma categoria no mesmo segundo
        return aberta_da_loja(loja, categoria), ''
    limpar_cache_popup()
    _espelhar(contagem.pk)
    return contagem, ''


# ── Bipar ──────────────────────────────────────────────────────────────────
def indice(contagem):
    """{'serial': {código: item}, 'qtd': {código do material: item}, 'material_com_serial': {código: item}}."""
    serial, qtd, material_s = {}, {}, {}
    for e in contagem.esperado or []:
        if e.get('t') == 'q':
            qtd[e['c']] = e
            qtd.setdefault(_sem_zeros(e['c']), e)
        else:
            serial[e['c']] = e
            serial.setdefault(_sem_zeros(e['c']), e)
            material_s.setdefault(normalizar(e['m']), e)
            material_s.setdefault(_sem_zeros(normalizar(e['m'])), e)
    return {'serial': serial, 'qtd': qtd, 'material_com_serial': material_s}


def totais(contagem):
    from .models import LeituraLVUT
    feitos = Counter(LeituraLVUT.objects.filter(contagem=contagem).values_list('resultado', flat=True))
    esperado = contagem.total_esperado
    contados = feitos.get(LeituraLVUT.CONTADO, 0)
    return {'esperado': esperado, 'contados': contados, 'faltando': max(esperado - contados, 0),
            'sobras': feitos.get(LeituraLVUT.SOBRA, 0),
            'pct': round(contados * 100 / esperado, 1) if esperado else 0}


def leitura_json(l):
    return {'id': l.id, 'chave': l.chave, 'codigo': l.codigo, 'material': l.material, 'nome': l.nome,
            'resultado': l.resultado, 'quando': timezone.localtime(l.lido_em).strftime('%H:%M:%S'),
            'quem': (l.lido_por.first_name or l.lido_por.username).title() if l.lido_por_id and l.lido_por else ''}


def _gravar(contagem, user, chave, codigo, e, resultado):
    from .models import LeituraLVUT
    with transaction.atomic():
        return LeituraLVUT.objects.create(contagem=contagem, chave=chave, codigo=codigo, resultado=resultado,
                                          material=(e or {}).get('m', '')[:40], nome=(e or {}).get('n', '')[:200],
                                          lido_por=user)


def _proxima_unidade(contagem, user, prefixo, codigo, e, resultado, limite=None):
    """Grava a próxima unidade livre ("Q:<material>#n"/"X:<material>#n"). None quando passa do limite."""
    from .models import LeituraLVUT
    for _tentativa in range(5):
        usadas = LeituraLVUT.objects.filter(contagem=contagem, chave__startswith=prefixo).count()
        if limite is not None and usadas >= limite:
            return None
        try:
            return _gravar(contagem, user, f'{prefixo}{usadas + 1}', codigo, e, resultado)
        except IntegrityError:          # outro aparelho gravou a mesma unidade: tenta a seguinte
            continue
    raise IntegrityError('Muitos bips ao mesmo tempo neste material.')


def bipar(contagem, codigo_lido, user):
    """Registra um bip. Devolve {'resultado', 'mensagem', 'leitura'?} — resultado: contado | sobra |
    repetido | serial | outra_categoria | vazio | fechada."""
    from .models import ContagemEstoque, ContagemLVUT, LeituraLVUT
    codigo = normalizar(codigo_lido)
    if not codigo:
        return {'resultado': 'vazio', 'mensagem': 'Bipe ou digite um código.'}
    if contagem.status != ContagemLVUT.ABERTA:
        return {'resultado': 'fechada', 'mensagem': 'Esta contagem já foi finalizada.'}
    ix = indice(contagem)
    e = ix['serial'].get(codigo) or ix['serial'].get(_sem_zeros(codigo))
    if e:
        try:
            l = _gravar(contagem, user, f"S:{e['c']}", codigo, e, LeituraLVUT.CONTADO)
        except IntegrityError:
            antes = LeituraLVUT.objects.filter(contagem=contagem, chave=f"S:{e['c']}").select_related('lido_por').first()
            quem = f" por {leitura_json(antes)['quem']} às {leitura_json(antes)['quando']}" if antes else ''
            return {'resultado': 'repetido', 'mensagem': f"Já contado{quem}: {e['n']}.", 'item': e}
        _espelhar(contagem.pk)
        return {'resultado': 'contado', 'mensagem': f"Contado: {e['n']}.", 'leitura': leitura_json(l), 'item': e}
    e = ix['qtd'].get(codigo) or ix['qtd'].get(_sem_zeros(codigo))
    if e:
        l = _proxima_unidade(contagem, user, f"Q:{e['m']}#", codigo, e, LeituraLVUT.CONTADO, limite=e['q'])
        if l is not None:
            n = int(l.chave.rsplit('#', 1)[1])
            _espelhar(contagem.pk)
            return {'resultado': 'contado', 'mensagem': f"Contado: {e['n']} ({n} de {e['q']}).",
                    'leitura': leitura_json(l), 'item': e}
        l = _proxima_unidade(contagem, user, f"X:{e['m']}#", codigo, e, LeituraLVUT.SOBRA)
        _espelhar(contagem.pk)
        return {'resultado': 'sobra', 'leitura': leitura_json(l), 'item': e,
                'mensagem': f"Sobrando: o SAP tem {e['q']} unidade(s) de {e['n']} e todas já foram contadas."}
    e = ix['material_com_serial'].get(codigo) or ix['material_com_serial'].get(_sem_zeros(codigo))
    if e:
        return {'resultado': 'serial', 'item': e,
                'mensagem': f"{e['n']} tem serial: bipe o serial/IMEI da unidade, não o código do produto."}
    outra = (contagem.outros or {}).get(codigo) or (contagem.outros or {}).get(_sem_zeros(codigo))
    if outra:
        nome = dict(ContagemEstoque.CATEGORIAS).get(outra, outra)
        return {'resultado': 'outra_categoria', 'mensagem': f'Este item é de {nome}: conte na contagem dessa categoria.'}
    try:
        l = _gravar(contagem, user, f'X:{codigo}', codigo, None, LeituraLVUT.SOBRA)
    except IntegrityError:
        return {'resultado': 'repetido', 'mensagem': f'{codigo} já está na lista dos fora da lista.'}
    _espelhar(contagem.pk)
    return {'resultado': 'sobra', 'leitura': leitura_json(l),
            'mensagem': f'{codigo} não está no LVUT da loja no SAP: entrou como sobra. Se foi bip errado, desfaça.'}


def desfazer(contagem, leitura_id):
    """Apaga um bip (bip errado). Unidade sem serial: apaga a última do material, para a numeração não furar."""
    from .models import ContagemLVUT, LeituraLVUT
    if contagem.status != ContagemLVUT.ABERTA:
        return False
    l = LeituraLVUT.objects.filter(contagem=contagem, pk=leitura_id).first()
    if l is None:
        return False
    if l.chave[:2] in ('Q:', 'X:') and '#' in l.chave:
        # Unidade sem serial: a última do material passa a ocupar o número apagado, para não furar a conta.
        prefixo = l.chave.rsplit('#', 1)[0] + '#'
        ultima = max(LeituraLVUT.objects.filter(contagem=contagem, chave__startswith=prefixo),
                     key=lambda x: int(x.chave.rsplit('#', 1)[1]))
        with transaction.atomic():
            chave = l.chave
            l.delete()
            if ultima.pk != l.pk:
                LeituraLVUT.objects.filter(pk=ultima.pk).update(chave=chave)
        _espelhar(contagem.pk)
        return True
    l.delete()
    _espelhar(contagem.pk)
    return True


# ── Finalizar ──────────────────────────────────────────────────────────────
def pendentes(contagem, lidas=None):
    """[(item, unidades que faltam)] do que ainda não foi bipado."""
    from .models import LeituraLVUT
    if lidas is None:
        lidas = set(LeituraLVUT.objects.filter(contagem=contagem, resultado=LeituraLVUT.CONTADO)
                    .values_list('chave', flat=True))
    por_material = Counter(k.split('#', 1)[0][2:] for k in lidas if k.startswith('Q:'))
    saida = []
    for e in contagem.esperado or []:
        if e.get('t') == 'q':
            falta = e['q'] - por_material.get(e['m'], 0)
            if falta > 0:
                saida.append((e, falta))
        elif f"S:{e['c']}" not in lidas:
            saida.append((e, 1))
    return saida


def finalizar(contagem_id, user):
    """(ContagemEstoque, erro). Fecha a contagem e grava o resultado e as divergências, item a item."""
    from .models import ContagemEstoque, ContagemLVUT, DivergenciaLVUT, LeituraLVUT
    with transaction.atomic():
        contagem = ContagemLVUT.objects.select_for_update(of=('self',)).get(pk=contagem_id)
        if contagem.status != ContagemLVUT.ABERTA:
            return contagem.resultado, 'Esta contagem já foi finalizada.'
        leituras = list(LeituraLVUT.objects.filter(contagem=contagem))
        faltas = pendentes(contagem, {l.chave for l in leituras if l.resultado == LeituraLVUT.CONTADO})
        sobras = [l for l in leituras if l.resultado == LeituraLVUT.SOBRA]
        n_faltas = sum(q for _e, q in faltas)
        esperado = contagem.total_esperado
        contados = sum(1 for l in leituras if l.resultado == LeituraLVUT.CONTADO)
        quando = timezone.localtime(contagem.carga_em).strftime('%d/%m %H:%M') if contagem.carga_em else '—'
        resultado = ContagemEstoque.objects.create(
            loja=contagem.loja, categoria=contagem.categoria, data=timezone.localdate(),
            itens_contados=esperado + len(sobras), divergencias=n_faltas + len(sobras),
            feito_por=contagem.iniciada_por or user,
            observacao=(f'Contagem por bipagem: {contados} de {esperado} item(ns) do SAP bipado(s); '
                        f'{n_faltas} faltando, {len(sobras)} fora da lista. Carga do SAP de {quando} '
                        f'(centro {contagem.centro}).'))
        novas = []
        for e, q in faltas:
            for _ in range(q):
                novas.append(DivergenciaLVUT(contagem=resultado, tipo=DivergenciaLVUT.FALTA, codigo=e['c'],
                                             material=e['m'][:40], nome=e['n'][:200], com_serial=e.get('t') != 'q'))
        for l in sobras:
            novas.append(DivergenciaLVUT(contagem=resultado, tipo=DivergenciaLVUT.SOBRA, codigo=l.codigo,
                                         material=l.material, nome=l.nome, com_serial='#' not in l.chave))
        DivergenciaLVUT.objects.bulk_create(novas)
        contagem.status = ContagemLVUT.FINALIZADA
        contagem.finalizada_por = user
        contagem.finalizada_em = timezone.now()
        contagem.resultado = resultado
        contagem.save(update_fields=['status', 'finalizada_por', 'finalizada_em', 'resultado'])
    limpar_cache_popup()
    _espelhar(contagem.pk)
    return resultado, ''


# ── Centro de Recuperação ──────────────────────────────────────────────────
def em_aberto(loja):
    """Contagens da loja com divergência não regularizada, cada uma com os itens em aberto e resolvidos."""
    from .models import ContagemEstoque
    contagens = list(ContagemEstoque.objects.filter(loja=loja, divergencias__gt=0, regularizada_em__isnull=True)
                     .select_related('feito_por').prefetch_related('itens_divergentes__resolvida_por')
                     .order_by('data', 'feito_em'))
    saida = []
    for c in contagens:
        itens = list(c.itens_divergentes.all())
        saida.append({'contagem': c, 'abertos': [i for i in itens if not i.resolvida_em],
                      'resolvidos': [i for i in itens if i.resolvida_em], 'por_item': bool(itens)})
    return saida


def _fechar_se_completa(contagem, user):
    """Regulariza a ContagemEstoque quando a última divergência dela é resolvida."""
    if contagem.regularizada_em or contagem.itens_divergentes.filter(resolvida_em__isnull=True).exists():
        return False
    itens = list(contagem.itens_divergentes.all())
    from .models import DivergenciaLVUT
    nomes = dict(DivergenciaLVUT.RESOLUCOES)
    conta = Counter(i.resolucao for i in itens)
    contagem.regularizada_em = timezone.now()
    contagem.regularizada_por = user
    contagem.regularizacao = (f'{len(itens)} item(ns) resolvido(s) no Centro de Recuperação LVUT: '
                              + '; '.join(f'{n} {nomes.get(r, r).lower()}' for r, n in conta.most_common()) + '.')[:2000]
    contagem.save(update_fields=['regularizada_em', 'regularizada_por', 'regularizacao'])
    return True


def resolver(div, resolucao, observacao, user):
    """(fechou a contagem?, erro)."""
    from .models import ContagemLVUT, DivergenciaLVUT
    if resolucao not in dict(DivergenciaLVUT.RESOLUCOES):
        return False, 'Escolha o que foi feito.'
    if resolucao == DivergenciaLVUT.LOCALIZADO and div.tipo != DivergenciaLVUT.FALTA:
        return False, 'Só item que faltava pode ser dado como localizado.'
    observacao = (observacao or '').strip()[:2000]
    if resolucao != DivergenciaLVUT.LOCALIZADO and not observacao:
        return False, 'Conte o que foi feito (é a evidência da regularização).'
    with transaction.atomic():
        atual = DivergenciaLVUT.objects.select_for_update(of=('self',)).select_related('contagem').get(pk=div.pk)
        if atual.resolvida_em:
            return False, 'Este item já foi resolvido.'
        atual.resolvida_em, atual.resolvida_por = timezone.now(), user
        atual.resolucao, atual.observacao = resolucao, observacao
        atual.save(update_fields=['resolvida_em', 'resolvida_por', 'resolucao', 'observacao'])
        fechou = _fechar_se_completa(atual.contagem, user)
        bipagem = ContagemLVUT.objects.filter(resultado_id=atual.contagem_id).values_list('pk', flat=True).first()
        _espelhar(bipagem)              # a resolução vira a justificativa lá
    return fechou, ''


def localizar(loja, codigo_lido, user):
    """Bip no Centro de Recuperação: o item que faltava apareceu. (divergência ou None, fechou?, mensagem)."""
    from .models import DivergenciaLVUT
    codigo = normalizar(codigo_lido)
    if not codigo:
        return None, False, 'Bipe ou digite o serial/IMEI (ou o código do produto sem serial).'
    candidatos = (DivergenciaLVUT.objects.filter(contagem__loja=loja, contagem__regularizada_em__isnull=True,
                                                 tipo=DivergenciaLVUT.FALTA, resolvida_em__isnull=True)
                  .order_by('contagem__data', 'id'))
    div = (candidatos.filter(codigo__in={codigo, _sem_zeros(codigo)}).first()
           or candidatos.filter(com_serial=False, material__in={codigo, _sem_zeros(codigo)}).first())
    if div is None:
        return None, False, f'{codigo} não está entre os itens faltando da loja.'
    fechou, erro = resolver(div, DivergenciaLVUT.LOCALIZADO, 'Bipado no Centro de Recuperação LVUT.', user)
    if erro:
        return None, False, erro
    return div, fechou, f'Localizado: {div.nome or div.material} ({div.codigo}).'


def regularizar_contagem(contagem, texto, user):
    """Contagem antiga (números digitados, sem itens): regulariza inteira com a evidência."""
    texto = (texto or '').strip()[:2000]
    if not contagem.divergencias or contagem.regularizada_em:
        return 'Esta contagem não tem divergência em aberto.'
    if contagem.itens_divergentes.exists():
        return 'Esta contagem é por item: resolva cada item.'
    if not texto:
        return 'Conte o que foi feito para regularizar (é a evidência).'
    contagem.regularizada_em, contagem.regularizada_por, contagem.regularizacao = timezone.now(), user, texto
    contagem.save(update_fields=['regularizada_em', 'regularizada_por', 'regularizacao'])
    return ''


def protocolo_do_mes(loja, hoje=None):
    """O Protocolo de Recuperação LVUT da Missão Guardião no ciclo de hoje (mesma conta da missão 6)."""
    from . import guardiao
    inicio, fim, hoje = guardiao.periodo(None, hoje)
    base = guardiao.Base(inicio, fim, hoje)
    return guardiao.m_recuperacao(base, base.contagens(loja))


# ── Popup do portal ────────────────────────────────────────────────────────
CHAVE_POPUP = 'rotina_adm:lvut_abertas'
SEGUNDOS_POPUP = 15


def _local():
    from django.core.cache import cache, caches
    try:
        return caches['local']
    except Exception:  # noqa: BLE001
        return cache


def ids_com_contagem_aberta():
    """Quem começou uma contagem LVUT e não finalizou (cache local de 15 s: o checker roda em toda página)."""
    local = _local()
    ids = local.get(CHAVE_POPUP)
    if ids is None:
        from .models import ContagemLVUT
        ids = set(ContagemLVUT.objects.filter(status=ContagemLVUT.ABERTA, iniciada_por__isnull=False)
                  .values_list('iniciada_por_id', flat=True))
        local.set(CHAVE_POPUP, ids, SEGUNDOS_POPUP)
    return ids


def limpar_cache_popup():
    try:
        _local().delete(CHAVE_POPUP)
    except Exception:  # noqa: BLE001
        pass
