"""Bundles: o acessório sai mais barato para quem leva o aparelho da campanha (14/12/2026).

Pedido: "Crie uma aba de Bundle, onde o SUPERADMIN deve poder importar imagens como essa, fazer a conferência dos
produtos que batem e poder ajustar se for o caso, e colocar até quando a vigência, que é o valor que aquele bundle sai
comprando o produto principal; na hora de lançar a venda, deve subir como sugestão os bundles disponíveis para aquele
produto".

Uma campanha (``BundleCampanha``) é uma imagem do fabricante lida pela IA e conferida à mão:

- **grupos** (as colunas da imagem): para que aparelhos vale — "S26+ e S26", "moto g, moto edge 40…", "iPhone 14…18";
- **ofertas** (as linhas): o acessório e quanto ele sai em cada grupo — célula vazia = não vale para aquele grupo.

Cada nome lido é ligado aos produtos da tabela de preços (``ligar``) e a pessoa corrige o que não bateu. O produto
fica guardado pelo id e pelo nome: a importação da tabela mantém o id de quem continua com o mesmo nome, e se o
produto sumir e voltar, o nome acha o novo.

Na venda, o preço do bundle é FECHADO (não leva Vivo+ por cima: é "o valor que o bundle sai") e cada acessório em
bundle precisa de um aparelho da campanha na mesma venda — um acessório por aparelho.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')

# ── Nomes: do jeito que a imagem escreve para o jeito que a tabela escreve ────────────────────────────────
# Palavras que não diferenciam um produto do outro ("Fone de Ouvido Bluetooth Moto Buds" = "moto buds").
RUIDO = {'samsung', 'galaxy', 'motorola', 'moto', 'apple', 'smartphone', 'celular', 'fone', 'de', 'do', 'da', 'ouvido',
         'bluetooth', 'caixa', 'som', 'relogio', 'smartwatch', '5g', '4g', 'e', 'com', 'o', 'a', 'tws', 'sem', 'fio'}
# Sobra que não muda o produto quando a imagem não fala dela ("Galaxy Watch8 Classic" = "… Classic LTE 46mm").
SOBRA_TOLERADA = {'lte'}
# Quem diz a marca: o produto precisa ser da mesma.
MARCAS = {'moto': 'motorola', 'motorola': 'motorola', 'samsung': 'samsung', 'galaxy': 'samsung', 'apple': 'apple',
          'iphone': 'apple', 'airpods': 'apple'}
# Palavras que separam a palavra do número colado ("Watch9", "Buds4", "Ultra2", "ZFold 8").
COLADOS = re.compile(r'\b([a-z]{3,})(\d+)\b')


def _sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c)).lower()


def tamanhos(texto):
    """Os tamanhos citados (40mm, 44mm, 256gb, 1tb) — "40mm/44mm" vale os dois."""
    t = _sem_acento(texto)
    return set(re.findall(r'\b\d+\s?(?:mm|gb|tb)\b', t.replace(' mm', 'mm').replace(' gb', 'gb').replace(' tb', 'tb')))


def palavras(texto):
    """As palavras que importam do nome, sem tamanho, marca solta e ruído."""
    t = _sem_acento(texto)
    t = re.sub(r'\b[pmg]/[mg]\b', ' ', t)                            # "P/M", "M/G": tamanho da pulseira
    t = re.sub(r'\b\d+\s?(?:mm|gb|tb)\b', ' ', t)
    t = re.sub(r'\bz\s?(fold|flip)', r'z \1', t)
    t = re.sub(r'(?<=[a-z0-9])\+', ' plus ', t)                       # "S26+", "buds+" (o "+" solto é só "e")
    t = t.replace('+', ' ')
    t = COLADOS.sub(r'\1 \2', t)
    t = re.sub(r'[^a-z0-9]+', ' ', t)
    return [p for p in t.split() if p not in RUIDO]


def marca(texto):
    for p in re.findall(r'[a-z]+', _sem_acento(texto)):
        if p in MARCAS:
            return MARCAS[p]
    return ''


def _casa_palavra(procurada, do_produto):
    """"g" sozinho é a linha ("moto g" casa G04, G56…); o resto, palavra inteira."""
    if procurada in do_produto:
        return True
    if len(procurada) == 1 and procurada.isalpha():
        return any(re.fullmatch(procurada + r'\d+', p) for p in do_produto)
    return False


def nota(rotulo, nome_produto, familia=False):
    """Quanto o produto casa com o nome lido: None (não casa) ou (exato, palavras casadas).

    Exato: todas as palavras do rótulo estão no produto e não sobra nada que diferencie (S26 ≠ S26+).
    Família ("iPhone 17", "moto edge 50"): sobra é permitida — Pro, Max, Fusion, Neo.
    """
    procuradas, do_produto = palavras(rotulo), palavras(nome_produto)
    if not procuradas or not all(_casa_palavra(p, do_produto) for p in procuradas):
        return None
    m = marca(rotulo)
    if m and marca(nome_produto) != m:
        return None
    pedidos = tamanhos(rotulo)
    if pedidos and tamanhos(nome_produto) and not (tamanhos(nome_produto) & pedidos):
        return None
    sobra = [p for p in do_produto if p not in procuradas and not any(_casa_palavra(q, [p]) for q in procuradas)]
    exato = not [p for p in sobra if p not in SOBRA_TOLERADA]
    if not exato and not familia:
        return None
    return (exato, len(procuradas))


def _candidatos():
    """(aparelhos, acessórios) da tabela de preços ativa: [(id, nome)]."""
    from . import slv
    from .models import ItemPreco
    aparelhos, acessorios = [], []
    for item in ItemPreco.objects.filter(ativo=True).only('id', 'nome', 'categoria', 'extra'):
        tipo = str((item.extra or {}).get('CATEGORIA') or '').strip().lower()
        if tipo == 'smartphone':
            aparelhos.append((item.id, item.nome))
        elif slv.categoria_slv(item) != 'essencial' and tipo != 'essenciais':
            acessorios.append((item.id, item.nome))
    return aparelhos, acessorios


def _ligar_lista(rotulos, candidatos, familia_de=lambda r: False):
    """Para cada rótulo, os produtos que batem. Produto que casa com dois rótulos fica com o mais específico.

    ``rotulos``: [(chave, texto)]. Devolve {chave: [{'id', 'nome'}]}.
    """
    melhor = {}            # id do produto → (exato, palavras, chave)
    for chave, texto in rotulos:
        achados = [(pid, nome, nota(texto, nome)) for pid, nome in candidatos]
        exatos = [(pid, nome, n) for pid, nome, n in achados if n]
        if not exatos or familia_de(chave):
            exatos = exatos + [(pid, nome, n) for pid, nome in candidatos
                               if (n := nota(texto, nome, familia=True)) and (pid, nome, n) not in exatos]
        if not exatos:
            # O nome da imagem tem palavra a mais que a tabela não usa ("moto sound flow by Bose" =
            # "Caixa de Som Moto Sound Flow"): vale o produto cujas palavras (2 ou mais) estão todas no nome lido.
            procuradas, m = palavras(texto), marca(texto)
            for pid, nome in candidatos:
                do_produto = palavras(nome)
                if (len(do_produto) >= 2 and all(p in procuradas for p in do_produto)
                        and (not m or marca(nome) == m)):
                    exatos.append((pid, nome, (False, len(do_produto))))
        for pid, nome, n in exatos:
            pontos = (n[1], n[0])
            if pid not in melhor or pontos > melhor[pid][0]:
                melhor[pid] = (pontos, chave, nome)
    saida = {chave: [] for chave, _t in rotulos}
    for pid, (_p, chave, nome) in sorted(melhor.items(), key=lambda x: x[1][2]):
        saida[chave].append({'id': pid, 'nome': nome})
    return saida


def separar_modelos(rotulo):
    """"moto g, moto edge 40 e moto edge 50" → cada aparelho. A marca do primeiro vale para os que vêm sem ela
    ("Galaxy A36, A27 e A26" → Galaxy A36, Galaxy A27, Galaxy A26)."""
    texto = re.sub(r'^.*?\(\s*fam[ií]lias?\s*', '', str(rotulo or ''), flags=re.I).rstrip(') ')
    partes = [p.strip() for p in re.split(r',|/|\s+e\s+', texto) if p.strip()]
    if not partes:
        return []
    m = re.match(r'(galaxy|iphone|moto(?:rola)?)\b', partes[0], flags=re.I)
    saida = []
    for p in partes:
        if m and not marca(p):
            p = f'{m.group(1)} {p}'
        saida.append(p[:120])
    return saida[:40]


def ligar(dados):
    """Liga os nomes lidos (grupos e ofertas) aos produtos da tabela. Mexe em ``dados`` e devolve ele."""
    aparelhos, acessorios = _candidatos()
    grupos = dados.get('grupos') or []
    rotulos = []
    familia = {}
    for g in grupos:
        modelos = g.get('modelos') or separar_modelos(g.get('rotulo') or '')
        g['modelos'] = modelos
        for n, m in enumerate(modelos):
            chave = f'{g["id"]}:{n}'
            rotulos.append((chave, m))
            familia[chave] = bool(g.get('familia'))
    ligados = _ligar_lista(rotulos, aparelhos, lambda c: familia.get(c, False))
    for g in grupos:
        itens, vistos = [], set()
        for n in range(len(g['modelos'])):
            for i in ligados.get(f'{g["id"]}:{n}', []):
                if i['id'] not in vistos:
                    vistos.add(i['id'])
                    itens.append(i)
        g['itens'] = itens
    ofertas = dados.get('ofertas') or []
    ligadas = _ligar_lista([(o['id'], o.get('rotulo') or '') for o in ofertas], acessorios)
    for o in ofertas:
        o['itens'] = ligadas.get(o['id'], [])
    return dados


# ── A leitura da imagem ──────────────────────────────────────────────────────────────────────────────────
# O primeiro que responder com grupos e ofertas vale. O gpt-5.5 lê a tabela miúda da Samsung sem trocar Watch8 por
# Watch6 (o gpt-4o trocava); os outros ficam de reserva se ele não existir na conta ou estiver fora do ar.
MODELOS_IA = ('gpt-5.5', 'gpt-4.1', 'gpt-4o')

_SISTEMA = (
    'Você lê imagens de campanhas de BUNDLE de operadora: o acessório (relógio, fone, caixa de som) sai por um preço '
    'especial para quem compra um aparelho elegível. Responda APENAS com JSON válido.'
)
_PEDIDO = '''Leia a imagem e devolva um objeto JSON com:
- "titulo": nome curto da campanha (ex.: "Bundle Samsung", "Bundle Motorola", "Bundle Apple");
- "marca": fabricante dos aparelhos (Samsung, Motorola, Apple…);
- "vigencia_ate": data final da campanha se estiver escrita (AAAA-MM-DD), senão null;
- "grupos": as ELEGIBILIDADES, na ordem em que aparecem. Numa TABELA, cada COLUNA de aparelhos (cabeçalho do topo) é
  um grupo, da esquerda para a direita; em BLOCOS, cada bloco "ELEGIBILIDADE" é um grupo, de cima para baixo.
  Cada grupo: {"rotulo": o texto como está na imagem, "modelos": os aparelhos separados (ex.: "S26+ e S26" →
  ["Galaxy S26+", "Galaxy S26"]; "A36, A27 e A26" → ["Galaxy A36", "Galaxy A27", "Galaxy A26"]; "ZFold 8 Ultra" →
  ["Galaxy Z Fold 8 Ultra"]; "moto g, moto edge 40" → ["moto g", "moto edge 40"]; "Famílias iPhone 14, 15 e iPhone
  Air" → ["iPhone 14", "iPhone 15", "iPhone Air"]), "familia": true quando fala de famílias/linhas interiras
  ("moto g", "Famílias iPhone"), false quando cita modelos exatos};
- "ofertas": cada ACESSÓRIO, uma vez só mesmo que apareça em vários blocos. Numa tabela, cada LINHA é um acessório;
  transcreva linha por linha, de cima para baixo. Cada oferta: {"produto": o nome COMPLETO como está escrito, com
  números e tamanhos (ex.: "Galaxy Watch9 LTE 40mm/44mm", "Galaxy Buds4 Pro", "moto buds loop swarovski sound by
  Bose", "Apple Watch SE 3 GPS 44mm"), "de": o preço riscado ou marcado "DE:" (número) — só se estiver escrito;
  nunca repita o preço da oferta aqui —, "precos": uma LISTA com exatamente um valor para cada grupo, na MESMA
  ORDEM dos grupos: o preço "POR" daquele acessório naquele grupo (número), ou null quando a célula tem "-", está
  vazia ou o acessório não aparece no bloco daquele grupo}.
Confira: toda lista "precos" tem o mesmo tamanho da lista "grupos"; o preço de cada célula vai na posição da
coluna dela. Preços em reais; na imagem o ponto separa o milhar (R$ 1.699 = 1699).'''


def _imagem_para_ia(conteudo, mime):
    """JPEG/PNG/WEBP como a API aceita; outro formato vira PNG. Imagem muito grande é reduzida."""
    from PIL import Image
    imagem = Image.open(io.BytesIO(conteudo))
    maior = max(imagem.size)
    if maior > 2600:
        imagem.thumbnail((2600, 2600))
    elif maior < 2000:
        # Tabela pequena (texto de 10 px) a IA lê melhor ampliada: até 2x, sem passar de 2000 px.
        fator = min(2.0, 2000 / maior)
        imagem = imagem.resize((round(imagem.size[0] * fator), round(imagem.size[1] * fator)), Image.LANCZOS)
    elif (mime or '').lower() in ('image/jpeg', 'image/png', 'image/webp'):
        return conteudo, mime.lower()
    saida = io.BytesIO()
    imagem.convert('RGB').save(saida, 'PNG')
    return saida.getvalue(), 'image/png'


def _numero(valor):
    if valor in (None, '', '-'):
        return None
    if isinstance(valor, (int, float, Decimal)):
        n = Decimal(str(valor))
    else:
        texto = re.sub(r'[^\d,.]', '', str(valor))
        if not texto:
            return None
        if ',' in texto:
            texto = texto.replace('.', '').replace(',', '.')
        elif re.fullmatch(r'\d{1,3}(\.\d{3})+', texto):
            texto = texto.replace('.', '')
        try:
            n = Decimal(texto)
        except InvalidOperation:
            return None
    return n.quantize(Decimal('0.01')) if n > 0 else None


def normalizar_leitura(bruto):
    """A resposta da IA no formato da campanha: ids próprios, preço em texto, rótulos limpos."""
    grupos, chave_do_rotulo = [], {}
    for n, g in enumerate(bruto.get('grupos') or [], start=1):
        if not isinstance(g, dict):
            continue
        rotulo = str(g.get('rotulo') or '').strip()[:300]
        modelos = [str(m).strip()[:120] for m in (g.get('modelos') or []) if str(m).strip()][:40] or separar_modelos(rotulo)
        gid = f'g{n}'
        grupos.append({'id': gid, 'rotulo': rotulo or ', '.join(modelos), 'modelos': modelos,
                       'familia': bool(g.get('familia')), 'itens': []})
        chave_do_rotulo[_sem_acento(rotulo)] = gid
    ofertas = []
    for n, o in enumerate(bruto.get('ofertas') or [], start=1):
        if not isinstance(o, dict) or not str(o.get('produto') or '').strip():
            continue
        precos = {}
        brutos = o.get('precos') or {}
        if isinstance(brutos, list):          # um por grupo, na ordem dos grupos (o formato pedido)
            pares = [(grupos[n]['id'], valor) for n, valor in enumerate(brutos[:len(grupos)])]
        elif isinstance(brutos, dict):        # pelo rótulo do grupo
            pares = [(chave_do_rotulo.get(_sem_acento(rotulo)), valor) for rotulo, valor in brutos.items()]
        else:
            pares = []
        for gid, valor in pares:
            v = _numero(valor)
            if gid and v is not None:
                precos[gid] = str(v)
        de = _numero(o.get('de'))
        if de is not None and precos and de <= max(Decimal(v) for v in precos.values()):
            de = None                         # "de" que não é maior que o preço do bundle é leitura errada
        ofertas.append({'id': f'o{n}', 'rotulo': str(o['produto']).strip()[:200], 'de': str(de) if de else '',
                        'precos': precos, 'itens': []})
    ate = None
    try:
        ate = date.fromisoformat(str(bruto.get('vigencia_ate') or '')[:10]).isoformat()
    except ValueError:
        pass
    return {'titulo': str(bruto.get('titulo') or '').strip()[:120], 'marca': str(bruto.get('marca') or '').strip()[:60],
            'vigencia_ate': ate, 'grupos': grupos, 'ofertas': ofertas}


def ler_imagem(conteudo, mime='image/jpeg'):
    """Manda a imagem para a IA e devolve a campanha lida (sem ligar à tabela). Erro vira ``ValueError``."""
    chave = getattr(settings, 'OPENAI_API_KEY', '') or ''
    if not chave:
        raise ValueError('A leitura por IA não está configurada (OPENAI_API_KEY). Monte a campanha à mão.')
    conteudo, mime = _imagem_para_ia(conteudo, mime)
    import openai
    cliente = openai.OpenAI(api_key=chave, timeout=120)
    mensagens = [{'role': 'system', 'content': _SISTEMA},
                 {'role': 'user', 'content': [
                     {'type': 'text', 'text': _PEDIDO},
                     {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,{base64.b64encode(conteudo).decode()}',
                                                         'detail': 'high'}}]}]
    ultimo = None
    for modelo in MODELOS_IA:
        try:
            if modelo.startswith(('gpt-5', 'o')):    # modelos que raciocinam: sem temperatura, limite próprio
                extra = {'max_completion_tokens': 16000, 'reasoning_effort': 'low'}
            else:
                extra = {'temperature': 0, 'max_tokens': 6000}
            resposta = cliente.chat.completions.create(model=modelo, messages=mensagens,
                                                       response_format={'type': 'json_object'}, **extra)
            bruto = json.loads(resposta.choices[0].message.content or '{}')
            lido = normalizar_leitura(bruto if isinstance(bruto, dict) else {})
            if lido['ofertas'] and lido['grupos']:
                return lido
            ultimo = 'a IA não achou acessórios e aparelhos na imagem'
        except Exception as exc:  # noqa: BLE001 — tenta o próximo modelo
            ultimo = str(exc)[:300]
            logger.warning('Bundle: leitura com %s falhou: %s', modelo, ultimo)
    raise ValueError(f'Não deu para ler a imagem ({ultimo}). Monte a campanha à mão ou tente outra imagem.')


# ── Conferência: o que a tela manda de volta ─────────────────────────────────────────────────────────────
def limpar_dados(dados):
    """Os grupos e ofertas como a tela mandou, só com o que vale guardar. Ids de produto conferidos na tabela."""
    from .models import ItemPreco
    dados = dados if isinstance(dados, dict) else {}
    ids = set()
    for bloco in ('grupos', 'ofertas'):
        for x in dados.get(bloco) or []:
            for i in (x.get('itens') or []) if isinstance(x, dict) else []:
                if str((i or {}).get('id') or '').isdigit():
                    ids.add(int(i['id']))
    nomes = dict(ItemPreco.objects.filter(pk__in=ids).values_list('id', 'nome'))

    def itens(lista):
        saida, vistos = [], set()
        for i in lista or []:
            pid = int(i['id']) if str((i or {}).get('id') or '').isdigit() else None
            if pid in nomes and pid not in vistos:
                vistos.add(pid)
                saida.append({'id': pid, 'nome': nomes[pid]})
        return saida

    grupos, gids = [], set()
    for g in (dados.get('grupos') or [])[:60]:
        if not isinstance(g, dict) or not re.fullmatch(r'g\d{1,4}', str(g.get('id') or '')) or g['id'] in gids:
            continue
        gids.add(g['id'])
        grupos.append({'id': g['id'], 'rotulo': str(g.get('rotulo') or '').strip()[:300],
                       'modelos': [str(m)[:120] for m in (g.get('modelos') or [])][:40],
                       'familia': bool(g.get('familia')), 'itens': itens(g.get('itens'))})
    ofertas, oids = [], set()
    for o in (dados.get('ofertas') or [])[:200]:
        if not isinstance(o, dict) or not re.fullmatch(r'o\d{1,4}', str(o.get('id') or '')) or o['id'] in oids:
            continue
        oids.add(o['id'])
        precos = {}
        for gid, valor in (o.get('precos') or {}).items():
            v = _numero(valor)
            if gid in gids and v is not None:
                precos[gid] = str(v)
        de = _numero(o.get('de'))
        ofertas.append({'id': o['id'], 'rotulo': str(o.get('rotulo') or '').strip()[:200], 'de': str(de) if de else '',
                        'precos': precos, 'itens': itens(o.get('itens'))})
    return {'grupos': grupos, 'ofertas': ofertas}


def pendencias(campanha):
    """O que impede publicar: lista de textos (vazia = pode)."""
    faltas = []
    dados = campanha.dados or {}
    hoje = timezone.localdate()
    if not campanha.fim:
        faltas.append('Informe até quando vale (fim da vigência).')
    elif campanha.fim < hoje:
        faltas.append('O fim da vigência já passou.')
    if campanha.inicio and campanha.fim and campanha.inicio > campanha.fim:
        faltas.append('O início da vigência é depois do fim.')
    grupos, ofertas = dados.get('grupos') or [], dados.get('ofertas') or []
    if not grupos:
        faltas.append('Nenhum grupo de aparelhos (elegibilidade).')
    if not ofertas:
        faltas.append('Nenhum acessório.')
    for g in grupos:
        if not g.get('itens'):
            faltas.append(f'Grupo "{g.get("rotulo") or g["id"]}": escolha os aparelhos da tabela.')
    for o in ofertas:
        if not o.get('itens'):
            faltas.append(f'"{o.get("rotulo") or o["id"]}": escolha o produto da tabela.')
        if not o.get('precos'):
            faltas.append(f'"{o.get("rotulo") or o["id"]}": sem preço em nenhum grupo.')
    return faltas


# ── Na venda ─────────────────────────────────────────────────────────────────────────────────────────────
def vigentes(dia=None):
    from .models import BundleCampanha
    dia = dia or timezone.localdate()
    return list(BundleCampanha.objects.filter(status=BundleCampanha.PUBLICADA, inicio__lte=dia, fim__gte=dia)
                .order_by('fim', 'id'))


def _tem(itens, item):
    """O produto está na lista? Pelo id e, se o produto voltou com outro id, pelo nome."""
    return any(i.get('id') == item.id or _sem_acento(i.get('nome')) == _sem_acento(item.nome) for i in itens or [])


def ofertas_para(principal, campanhas=None):
    """O que o aparelho ``principal`` (ItemPreco) libera: [(campanha, oferta, grupo, valor)], o menor preço por oferta."""
    saida = []
    for c in campanhas if campanhas is not None else vigentes():
        dados = c.dados or {}
        grupos = [g for g in dados.get('grupos') or [] if _tem(g.get('itens'), principal)]
        for o in dados.get('ofertas') or []:
            precos = [(Decimal(o['precos'][g['id']]), g) for g in grupos if g['id'] in (o.get('precos') or {})]
            if precos:
                valor, grupo = min(precos, key=lambda x: x[0])
                saida.append((c, o, grupo, valor))
    return saida


def sugestoes(principais):
    """Para a tela da venda: {id do aparelho: [sugestão]} — cada produto de cada oferta vira uma sugestão."""
    from .models import ItemPreco
    campanhas = vigentes()
    if not campanhas:
        return {}
    ids_acessorios, por_principal = set(), {}
    for p in principais:
        lista = ofertas_para(p, campanhas)
        por_principal[p.id] = lista
        for _c, o, _g, _v in lista:
            ids_acessorios.update(i['id'] for i in o.get('itens') or [])
    por_nome = {}
    produtos = ItemPreco.objects.in_bulk(ids_acessorios)
    for c in campanhas:          # produto que voltou com outro id: acha pelo nome
        for o in (c.dados or {}).get('ofertas') or []:
            for i in o.get('itens') or []:
                if i['id'] not in produtos:
                    por_nome[_sem_acento(i['nome'])] = None
    if por_nome:
        for item in ItemPreco.objects.filter(ativo=True):
            if _sem_acento(item.nome) in por_nome:
                por_nome[_sem_acento(item.nome)] = item
    saida = {}
    for pid, lista in por_principal.items():
        linhas = []
        for c, o, g, valor in lista:
            for i in o.get('itens') or []:
                item = produtos.get(i['id']) or por_nome.get(_sem_acento(i['nome']))
                if item is None or not item.ativo:
                    continue
                linhas.append({'campanha_id': c.id, 'campanha': c.titulo, 'ate': c.fim.strftime('%d/%m/%Y'),
                               'oferta_id': o['id'], 'oferta': o.get('rotulo') or '', 'grupo': g.get('rotulo') or '',
                               'preco_id': item.id, 'nome': item.nome, 'valor': str(valor),
                               'de': o.get('de') or '', 'tabela': str(item.valor) if item.valor is not None else ''})
        linhas.sort(key=lambda x: (Decimal(x['valor']), x['nome']))
        saida[pid] = linhas
    return saida


class ContextoBundle:
    """Os aparelhos da venda e quantos acessórios em bundle cada oferta já usou (um por aparelho)."""

    def __init__(self, principais):
        self.principais = [p for p in principais if p is not None]
        self.usados = {}          # (campanha, oferta) → aparelhos já usados (índices em self.principais)
        self.campanhas = {c.id: c for c in vigentes()}

    def preco(self, item, pedido):
        """(valor, regra, campanha) do acessório ``item`` no bundle pedido, ou (None, erro, None)."""
        try:
            cid = int(pedido.get('campanha_id'))
        except (TypeError, ValueError, AttributeError):
            return None, 'bundle inválido', None
        oid = str(pedido.get('oferta_id') or '')
        campanha = self.campanhas.get(cid)
        if campanha is None:
            return None, 'o bundle escolhido não está mais valendo — tire o item e adicione de novo', None
        oferta = next((o for o in (campanha.dados or {}).get('ofertas') or [] if o['id'] == oid), None)
        if oferta is None or not _tem(oferta.get('itens'), item):
            return None, f'este produto não faz parte do bundle {campanha.titulo}', None
        usados = self.usados.setdefault((cid, oid), set())
        opcoes = []
        for n, p in enumerate(self.principais):
            if n in usados:
                continue
            for g in (campanha.dados or {}).get('grupos') or []:
                if g['id'] in (oferta.get('precos') or {}) and _tem(g.get('itens'), p):
                    opcoes.append((Decimal(oferta['precos'][g['id']]), n, p))
        if not opcoes:
            if any(True for _ in self.principais) and usados:
                return None, (f'o bundle {campanha.titulo} vale um por aparelho elegível — '
                              'há mais acessórios em bundle do que aparelhos'), None
            return None, f'o bundle {campanha.titulo} pede um aparelho elegível na mesma venda', None
        valor, n, principal = min(opcoes, key=lambda x: x[0])
        usados.add(n)
        return valor, f'Bundle {campanha.titulo} com {principal.nome}'[:120], campanha
