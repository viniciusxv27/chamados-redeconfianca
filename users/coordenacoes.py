"""Coordenações da planilha de comissão e quem coordena cada uma.

Até setembro/2026 a coluna "COORDENADOR (A)" da planilha de comissão (e a
COORDENAÇÃO das bases de pagamento e exclusão) trazia o primeiro nome de quem
coordenava (ARIEL, LUIZ, THAYANDRA). Desde outubro ela traz a coordenação:
GRANDE VITÓRIA, INTERIOR ES/RJ, SERRA ou SP. O nome de quem coordena saiu da
planilha, então o SUPERADMIN liga cada coordenação a um usuário
(``CoordenacaoComercial``, tela /users/commission/coordenacoes/).

Tudo que procura "as linhas deste coordenador" na planilha passa por
``casa_coordenador``: vale a coordenação ligada a ele e, para as planilhas
antigas, o primeiro nome (como era antes).
"""
import hashlib
import logging
import time
import unicodedata

from django.core.cache import cache, caches

from core.utils import em_segundo_plano

logger = logging.getLogger(__name__)

COORDENACOES = ['GRANDE VITÓRIA', 'INTERIOR ES/RJ', 'SERRA', 'SP']

SEGUNDOS_LIGACOES = 60
CHAVE_MAPA = 'users:coordenacoes:mapa_pdv:v2'
CHAVE_LOCAL = f'{CHAVE_MAPA}:local'
SEGUNDOS_MAPA = 6 * 3600        # quanto vale uma leitura da planilha
SEGUNDOS_SEM_MAPA = 300         # a leitura falhou: tenta de novo em 5 min
SEGUNDOS_MAPA_LOCAL = 300       # cópia do processo, para não ir ao Redis a cada tela
SEGUNDOS_RELENDO = 120          # um processo só relê por vez
VERSOES_OLHADAS = 4


def normalizar(texto) -> str:
    """Maiúsculas, sem acento e com um espaço só. NaN/None viram ''."""
    if texto is None:
        return ''
    texto = str(texto).strip()
    if not texto or texto.upper() == 'NAN':
        return ''
    texto = unicodedata.normalize('NFKD', texto.upper())
    texto = ''.join(ch for ch in texto if not unicodedata.combining(ch))
    return ' '.join(texto.split())


def _primeira(texto) -> str:
    partes = normalizar(texto).split()
    return partes[0] if partes else ''


def _cache_local():
    try:
        return caches['local']
    except Exception:  # noqa: BLE001 — sem cache "local" configurado
        return cache


# ── ligações (SUPERADMIN) ──────────────────────────────────────────────────
def garantir_coordenacoes():
    """Cria as quatro coordenações que ainda não existem (a tela chama; leitura nunca grava)."""
    from .models import CoordenacaoComercial
    existentes = {normalizar(n) for n in CoordenacaoComercial.objects.values_list('nome', flat=True)}
    for ordem, nome in enumerate(COORDENACOES, start=1):
        if normalizar(nome) not in existentes:
            CoordenacaoComercial.objects.get_or_create(nome=nome, defaults={'ordem': ordem})


_memo = {'ate': 0.0, 'lista': None, 'chaves': frozenset()}


def ligacoes() -> list:
    """[{nome, chave, user_id, nome_completo, primeiro}] das coordenações (60 s em memória do processo).

    Fica num dicionário do processo e não no cache: ``casa_coordenador`` roda linha a linha nas
    bases de pagamento (11 mil linhas) e o LocMem desserializa a lista a cada leitura.
    """
    agora = time.monotonic()
    if _memo['lista'] is not None and agora < _memo['ate']:
        return _memo['lista']
    from .models import CoordenacaoComercial
    lista = []
    try:
        for c in CoordenacaoComercial.objects.select_related('coordenador').order_by('ordem', 'nome'):
            u = c.coordenador
            lista.append({
                'nome': c.nome, 'chave': normalizar(c.nome), 'user_id': u.id if u else None,
                'nome_completo': normalizar(u.get_full_name()) if u else '',
                'primeiro': normalizar(u.first_name) if u else '',
            })
    except Exception as exc:  # noqa: BLE001 — sem tabela/banco: fica como antes (primeiro nome)
        logger.warning('Coordenações da comissão indisponíveis: %s', exc)
        lista = []
    _memo.update(ate=agora + SEGUNDOS_LIGACOES, lista=lista,
                 chaves=frozenset({normalizar(c) for c in COORDENACOES} | {l['chave'] for l in lista}))
    return lista


def limpar_cache():
    _memo.update(ate=0.0, lista=None)


def versao() -> str:
    """Muda quando muda alguma ligação: entra nas chaves de cache por coordenador."""
    base = '|'.join(f"{l['chave']}={l['user_id']}" for l in ligacoes())
    return hashlib.sha1(base.encode()).hexdigest()[:8]


def chaves_conhecidas() -> frozenset:
    ligacoes()
    return _memo['chaves']


def e_coordenacao(valor) -> bool:
    """O valor da coluna é o nome de uma coordenação (e não o primeiro nome de alguém)?"""
    v = normalizar(valor)
    return bool(v) and v in chaves_conhecidas()


def coordenacoes_do_nome(nome) -> set:
    """Chaves das coordenações ligadas a quem tem este nome (completo ou primeiro nome)."""
    n = normalizar(nome)
    if not n:
        return set()
    return {l['chave'] for l in ligacoes() if l['user_id'] and n in (l['nome_completo'], l['primeiro'])}


def coordenacoes_do_usuario(user) -> list:
    """Nomes das coordenações ligadas a este usuário."""
    uid = getattr(user, 'id', None)
    return [l['nome'] for l in ligacoes() if uid and l['user_id'] == uid]


def casa_coordenador(valor_coluna, nome) -> bool:
    """A linha (pelo valor de COORDENADOR (A) / COORDENAÇÃO) é deste coordenador?

    Coordenação ligada a ele → sim. Outra coordenação → não. Senão (planilhas até
    setembro/2026), compara o primeiro nome, como sempre foi.
    """
    v, n = normalizar(valor_coluna), normalizar(nome)
    if not v or not n:
        return False
    if v in coordenacoes_do_nome(n):
        return True
    if v in chaves_conhecidas():
        return False
    return v.split()[0] == n.split()[0]


# ── lojas de cada coordenação (pela planilha) ─────────────────────────────
def _ler_pdvs(url):
    """{PDV: coordenação} da aba REMUNERAÇÃO GERENTE + CN da planilha, só se a coluna já traz coordenação."""
    import pandas as pd

    from .commission_views import SHEET_CN, SHEET_GERENTE, download_excel_file

    arquivo, erro = download_excel_file(url, 'coordenacoes')
    if erro or arquivo is None:
        return None
    mapa = {}
    for aba in (SHEET_GERENTE, SHEET_CN):
        try:
            arquivo.seek(0)
            df = pd.read_excel(arquivo, sheet_name=aba, engine='openpyxl')
        except Exception:  # noqa: BLE001
            continue
        coluna = next((c for c in df.columns if 'COORDENADOR' in str(c).upper()), None)
        if coluna is None or 'PDV' not in df.columns:
            continue
        for pdv, valor in zip(df['PDV'], df[coluna]):
            p, v = str(pdv or '').strip(), str(valor or '').strip()
            if normalizar(p) and e_coordenacao(v):
                mapa.setdefault(p, v)
    return mapa or None


def mapa_pdv_coordenacao() -> dict:
    """{'versao': 'out/2026', 'pdvs': {PDV: coordenação}} da planilha liberada mais nova que já traz coordenação.

    Sem planilha assim: pdvs vazio. 23/12/2026: ler custa baixar a planilha do OneDrive (2 a 20 s), e cada processo do
    servidor fazia isso por conta própria, no meio da abertura de /vendas/. Agora o mapa é um só, no Redis, e quando
    vence (6 h) quem abre a tela recebe o que já havia enquanto um processo relê em segundo plano.
    """
    local = _cache_local()
    achado = local.get(CHAVE_LOCAL)
    if achado is None:
        achado = cache.get(CHAVE_MAPA)
        if achado is None:              # nunca lido (ou sem Redis): só aqui alguém espera
            achado = _renovar_mapa()
        elif achado['ate'] < time.time() and cache.add(f'{CHAVE_MAPA}:relendo', 1, SEGUNDOS_RELENDO):
            em_segundo_plano(_renovar_mapa, achado, nome='mapa-coordenacoes')
        local.set(CHAVE_LOCAL, achado, SEGUNDOS_MAPA_LOCAL)
    return {'versao': achado['versao'], 'pdvs': achado['pdvs']}


def _renovar_mapa(anterior=None) -> dict:
    """Lê a planilha e guarda o mapa para todos os processos. Se a leitura falhar, fica o último que deu certo."""
    from .models import CommissionSpreadsheetVersion as Versao
    achado = {'versao': '', 'pdvs': {}}
    try:
        versoes = (Versao.objects.filter(status=Versao.STATUS_RELEASED).exclude(excel_comissao_url='')
                   .order_by('-year', '-month', '-id')[:VERSOES_OLHADAS])
        for v in versoes:
            mapa = _ler_pdvs(v.excel_comissao_url)
            if mapa:
                achado = {'versao': f'{v.month:02d}/{v.year}', 'pdvs': mapa}
                break
    except Exception as exc:  # noqa: BLE001
        logger.warning('Mapa loja → coordenação indisponível: %s', exc)
    espera = SEGUNDOS_MAPA if achado['pdvs'] else SEGUNDOS_SEM_MAPA
    if not achado['pdvs'] and anterior:
        achado = anterior
    achado = {**achado, 'ate': time.time() + espera}
    cache.set(CHAVE_MAPA, achado, None)
    return achado


def pdvs_por_coordenacao() -> dict:
    """{coordenação: [PDVs]} pela planilha liberada mais nova que já traz coordenação."""
    saida = {}
    for pdv, coord in sorted(mapa_pdv_coordenacao()['pdvs'].items()):
        saida.setdefault(normalizar(coord), []).append(pdv)
    return saida


def rotulo(valor, pdv=None) -> str:
    """O que a tela mostra em "Coordenador(a)": sempre a coordenação.

    Valor que já é coordenação vai como está. Primeiro nome (planilhas até
    setembro/2026) vira a coordenação da loja (PDV) da linha; sem como saber, fica o valor.
    """
    texto = str(valor or '').strip()
    if texto.upper() == 'NAN':
        texto = ''
    if not texto or e_coordenacao(texto) or not pdv:
        return texto
    try:
        pdvs = mapa_pdv_coordenacao()['pdvs']
        alvo = normalizar(pdv)
        for p, coord in pdvs.items():
            if normalizar(p) == alvo:
                return coord
    except Exception:  # noqa: BLE001
        pass
    return texto


# ── sugestão para a tela (carteiras já cadastradas) ───────────────────────
def _loja(nome) -> str:
    n = normalizar(nome)
    return n[5:] if n.startswith('LOJA ') else n


def sugestoes(pdvs_por_coord=None) -> dict:
    """{chave da coordenação: user} de quem já tem essas lojas na carteira (Quadro de HC e /simulator/admin/stores/).

    Só sugere quando a pessoa está ativa e cobre pelo menos metade das lojas da coordenação.
    """
    from django.contrib.auth import get_user_model
    pdvs_por_coord = pdvs_por_coordenacao() if pdvs_por_coord is None else pdvs_por_coord
    carteiras = []
    try:
        from quadro_hc.models import Carteira
        for c in Carteira.objects.filter(coordenador__is_active=True).prefetch_related('lojas'):
            carteiras.append((c.coordenador_id, {_loja(s.name) for s in c.lojas.all()}, 2))
    except Exception:  # noqa: BLE001
        pass
    try:
        from simulator.models import CoordinatorStoreAccess
        for c in (CoordinatorStoreAccess.objects.filter(coordinator__is_active=True,
                                                        coordinator__job_title__icontains='COORDENADOR')
                  .prefetch_related('sectors')):
            carteiras.append((c.coordinator_id, {_loja(s.name) for s in c.sectors.all()}, 1))
    except Exception:  # noqa: BLE001
        pass
    escolhas = {}
    for chave, pdvs in pdvs_por_coord.items():
        lojas = {_loja(p) for p in pdvs}
        if not lojas:
            continue
        placar = {}
        for uid, cobre, peso in carteiras:
            n = len(lojas & cobre)
            if n * 2 >= len(lojas):
                placar[uid] = placar.get(uid, 0) + n * peso
        if placar:
            escolhas[chave] = max(placar, key=lambda uid: (placar[uid], -uid))
    usuarios = get_user_model().objects.in_bulk(set(escolhas.values()))
    return {k: usuarios[v] for k, v in escolhas.items() if v in usuarios}
