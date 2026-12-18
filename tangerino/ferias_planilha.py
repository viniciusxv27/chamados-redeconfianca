"""Programação de Férias do DP no /ferias/ (18/12/2026).

Pedido: "em /ferias/ * Deve ser alimentado e ligado aos usuarios pela planilha em anexo".

A planilha é a "Programação de Férias" que a contabilidade exporta do Domínio (.xls antigo, lido por
``core.xls_leitor``; .xlsx também serve). Formato:

* uma linha de cabeçalho (Código, Empregado, Data admissão, Venc. férias, Fér. venc., Fer. pro.,
  Início/Fim aquisitivo, Início gozo férias, Dias, Abono, 13º, Dias dir., Dias goz., Dias rest.,
  Limite p/ gozo, Dias afast., Dias faltas). O Domínio mescla células, então alguns valores caem
  uma coluna antes ou depois do rótulo (Fer. pro., Abono, Dias goz.): ``_resolver_colunas`` acha a
  coluna pelo dado;
* a linha com Código e nome é o 1º período aquisitivo da pessoa; as linhas seguintes sem nome são
  os outros períodos dela;
* "Total de empregados:" fecha um bloco (empresa/filial). O código se repete entre blocos, então a
  identidade de uma pessoa é **nome normalizado + admissão**;
* datas vêm como número de série do Excel (45673 = 16/01/2025) e o gozo como texto "dd/mm/aaaa"
  ("..../..../......" = não programado); dias podem vir "22,5".

O que cada número quer dizer (conferido na planilha real):

* **Dias dir.**: no período completo, o direito (30, ou menos por faltas — art. 130 da CLT); no
  período em andamento, o que já foi adquirido até a data da planilha (avos × direito);
* **Dias rest.**: o que falta gozar do direito do período (já tira gozados e abono);
* **Limite p/ gozo**: último dia para *começar* o gozo e terminar dentro do período concessivo.

Vínculo com o usuário do portal, nesta ordem (medido no banco real em 18/12/2026: 180 de 184):

1. vínculo feito à mão antes (``FeriasPlanilhaVinculo``, por nome + admissão) — sobrevive à reimportação;
2. nome normalizado igual (sem acento, caixa alta, espaços colapsados) a um único usuário;
   mais de um → desempata pela data de admissão do cadastro;
3. ninguém com o nome igual → mesma data de admissão **e** mesmo primeiro nome **e** pelo menos dois
   nomes em comum (sem "de/da/do/dos/das/e"), com um único usuário nessa condição;
4. o resto (ou um usuário pedido por duas linhas) fica "a vincular", para a tela de vínculo manual.
"""
import hashlib
import re
import unicodedata
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.xls_leitor import PlanilhaInvalida, ler_planilha, para_data

from .models import (FeriasPlanilhaPeriodo, FeriasPlanilhaPessoa, FeriasPlanilhaVinculo,
                     ImportacaoFeriasPlanilha)
from .sync import chave_nome

TAMANHO_MAXIMO = 10 * 1024 * 1024
DIAS_ALERTA_LIMITE = 90            # mesmo horizonte do "vencendo" do Tangerino
PARTICULAS = {'DE', 'DA', 'DO', 'DAS', 'DOS', 'E'}
Origem = FeriasPlanilhaPessoa.Origem
Pendencia = FeriasPlanilhaPessoa.Pendencia


class ErroPlanilha(Exception):
    """Mensagem pronta para a tela."""


# ─── Leitura ─────────────────────────────────────────────────────────────────

ROTULOS = {
    'CODIGO': 'codigo',
    'EMPREGADO': 'nome',
    'DATA ADMISSAO': 'admissao',
    'VENC FERIAS': 'vencimento',
    'FER VENC': 'vencidas',
    'FER PRO': 'avos',
    'INICIO AQUISITIVO': 'inicio_aquisitivo',
    'FIM AQUISITIVO': 'fim_aquisitivo',
    'INICIO GOZO FERIAS': 'gozo_inicio',
    'DIAS': 'gozo_dias',
    'ABONO': 'abono',
    '13O': 'decimo_terceiro',
    '13': 'decimo_terceiro',
    'DIAS DIR': 'dias_direito',
    'DIAS GOZ': 'dias_gozados',
    'DIAS REST': 'dias_restantes',
    'LIMITE P GOZO': 'limite_gozo',
    'DIAS AFAST': 'dias_afastamento',
    'DIAS FALTAS': 'dias_faltas',
}
OBRIGATORIOS = ('nome', 'admissao', 'inicio_aquisitivo', 'fim_aquisitivo')
_VAZIO = re.compile(r'^[\s.\-/]*$')            # '', '-', '....', '..../..../......'


def _rotulo(valor):
    texto = unicodedata.normalize('NFKD', str(valor or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Z0-9]+', ' ', texto.upper()).strip()


def _tem_valor(v):
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    return True


def _texto(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _texto_ou_vazio(v):
    t = _texto(v)
    return '' if _VAZIO.match(t) else t


def _numero(v):
    """'22,5' / 22.5 / '30' → Decimal; '-', '....' e vazio → None."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(round(float(v), 2)))
    t = str(v).strip()
    if _VAZIO.match(t):
        return None
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    try:
        return Decimal(t).quantize(Decimal('0.01'))
    except InvalidOperation:
        return None


def _inteiro(v):
    n = _numero(v)
    if n is None or n < 0:
        return None
    return int(n)


def _sim(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v >= 1
    return _rotulo(v) in ('1', 'S', 'SIM', 'X')


def _achar_cabecalho(linhas):
    for i, linha in enumerate(linhas[:40]):
        mapa = {}
        for col, v in enumerate(linha):
            campo = ROTULOS.get(_rotulo(v)) if isinstance(v, str) else None
            if campo and campo not in mapa:
                mapa[campo] = col
        if all(c in mapa for c in OBRIGATORIOS):
            return i, mapa
    return None


def _resolver_colunas(dados, mapa):
    """Coluna de cada campo. O Domínio mescla células: Fer. pro., Abono e Dias goz. ficam com o valor
    uma coluna antes/depois do rótulo. Primeiro fica quem tem dado embaixo do próprio rótulo; os outros
    pegam a vizinha (que não seja rótulo de outro campo) com mais dado."""
    cheias = defaultdict(int)
    for linha in dados:
        for col, v in enumerate(linha):
            if _tem_valor(v):
                cheias[col] += 1
    rotulos = set(mapa.values())
    final, tomadas = {}, set()
    for campo, col in mapa.items():
        if cheias[col]:
            final[campo] = col
            tomadas.add(col)
    for campo, col in mapa.items():
        if campo in final:
            continue
        vizinhas = [c for c in (col - 1, col + 1)
                    if c >= 0 and c not in tomadas and c not in rotulos and cheias[c]]
        if vizinhas:
            escolhida = max(vizinhas, key=lambda c: cheias[c])
            final[campo] = escolhida
            tomadas.add(escolhida)
        else:
            final[campo] = col
    return final


def _e_total(linha):
    return any(isinstance(v, str) and _rotulo(v).startswith('TOTAL DE EMPREGADOS') for v in linha)


def interpretar(abas, data_1904=False):
    """{aba: linhas} → {'pessoas': [...], 'avisos': [...], 'aba', 'grupos', 'periodos'}.

    Cada pessoa é um dicionário (vai para o cache da prévia) com a lista de períodos.
    """
    achado = None
    for nome_aba, linhas in abas.items():
        achado = _achar_cabecalho(linhas)
        if achado:
            break
    if not achado:
        raise ErroPlanilha('Não encontrei o cabeçalho da Programação de Férias (Empregado, Data admissão, '
                           'Início aquisitivo, Fim aquisitivo). Confira se é a planilha exportada do Domínio.')
    i_cab, mapa = achado
    dados = linhas[i_cab + 1:]
    col = _resolver_colunas(dados, mapa)

    def celula(linha, campo):
        c = col.get(campo)
        return linha[c] if c is not None and c < len(linha) else ''

    def data(linha, campo):
        return para_data(celula(linha, campo), data_1904)

    def periodo(linha, ordem):
        return {
            'ordem': ordem,
            'inicio_aquisitivo': data(linha, 'inicio_aquisitivo'),
            'fim_aquisitivo': data(linha, 'fim_aquisitivo'),
            'dias_direito': _numero(celula(linha, 'dias_direito')),
            'dias_gozados': _numero(celula(linha, 'dias_gozados')),
            'dias_restantes': _numero(celula(linha, 'dias_restantes')),
            'limite_gozo': data(linha, 'limite_gozo'),
            'gozo_inicio': data(linha, 'gozo_inicio'),
            'gozo_dias': _inteiro(celula(linha, 'gozo_dias')),
            'abono': _texto_ou_vazio(celula(linha, 'abono'))[:20],
            'decimo_terceiro': _texto_ou_vazio(celula(linha, 'decimo_terceiro'))[:20],
            'dias_faltas': _inteiro(celula(linha, 'dias_faltas')),
            'dias_afastamento': _inteiro(celula(linha, 'dias_afastamento')),
        }

    pessoas, avisos, grupo, atual = [], [], 1, None
    for i, linha in enumerate(dados, start=i_cab + 2):        # número da linha como no Excel
        if _e_total(linha):
            grupo += 1
            atual = None
            continue
        nome = _texto(celula(linha, 'nome'))
        tem_periodo = bool(data(linha, 'inicio_aquisitivo') or data(linha, 'fim_aquisitivo'))
        if nome:
            atual = {
                'linha': i, 'grupo': grupo,
                'codigo': _texto(celula(linha, 'codigo'))[:20],
                'nome': re.sub(r'\s+', ' ', nome)[:200],
                'nome_chave': chave_nome(nome)[:200],
                'admissao': data(linha, 'admissao'),
                'vencimento': data(linha, 'vencimento'),
                'vencidas': _sim(celula(linha, 'vencidas')),
                'avos': _texto_ou_vazio(celula(linha, 'avos'))[:10],
                'periodos': [],
            }
            pessoas.append(atual)
            if tem_periodo:
                atual['periodos'].append(periodo(linha, 1))
            else:
                avisos.append(f'Linha {i}: {atual["nome"]} veio sem período aquisitivo.')
            if not atual['admissao']:
                avisos.append(f'Linha {i}: {atual["nome"]} veio sem data de admissão.')
        elif tem_periodo:
            if atual is None:
                avisos.append(f'Linha {i}: período aquisitivo sem empregado acima — ignorado.')
                continue
            atual['periodos'].append(periodo(linha, len(atual['periodos']) + 1))
    if not pessoas:
        raise ErroPlanilha('A planilha não tem nenhum empregado abaixo do cabeçalho.')
    return {
        'aba': nome_aba,
        'pessoas': pessoas,
        'avisos': avisos,
        'grupos': len({p['grupo'] for p in pessoas}),
        'periodos': sum(len(p['periodos']) for p in pessoas),
    }


def ler_arquivo(dados, nome_arquivo=''):
    """Bytes do arquivo enviado → o que vai para a prévia (sem gravar nada)."""
    if not dados:
        raise ErroPlanilha('Escolha o arquivo da planilha.')
    if len(dados) > TAMANHO_MAXIMO:
        raise ErroPlanilha('Arquivo grande demais (máximo 10 MB).')
    try:
        abas, data_1904 = ler_planilha(dados)
    except PlanilhaInvalida as exc:
        raise ErroPlanilha(f'Não consegui ler o arquivo: {exc}. Envie o .xls (ou .xlsx) exportado do Domínio.')
    except Exception as exc:                 # arquivo corrompido no meio do caminho
        raise ErroPlanilha(f'Não consegui ler o arquivo ({exc.__class__.__name__}). '
                           'Envie o .xls (ou .xlsx) exportado do Domínio.')
    lidos = interpretar(abas, data_1904)
    lidos['arquivo'] = {'nome': (nome_arquivo or '')[:255], 'tamanho': len(dados),
                        'sha256': hashlib.sha256(dados).hexdigest()}
    lidos['lido_em'] = timezone.now()
    return lidos


# ─── Vínculo com os usuários ─────────────────────────────────────────────────

def _significativos(chave):
    return {t for t in chave.split() if t not in PARTICULAS}


def _indice_usuarios():
    User = get_user_model()
    usuarios = list(User.objects.only('id', 'first_name', 'last_name', 'admission_date', 'is_active'))
    por_id, por_nome, por_adm = {}, defaultdict(list), defaultdict(list)
    for u in usuarios:
        por_id[u.id] = u
        k = chave_nome(u.full_name)
        if not k:
            continue
        u._chave_ferias = k
        por_nome[k].append(u)
        if u.admission_date:
            por_adm[u.admission_date].append(u)
    return por_id, por_nome, por_adm


def _parecidos(nome_chave, admissao, por_adm):
    """Mesma admissão, mesmo primeiro nome e ao menos dois nomes em comum."""
    toks = nome_chave.split()
    if not (toks and admissao):
        return []
    sig = _significativos(nome_chave)
    saida = []
    for u in por_adm.get(admissao, []):
        outro = u._chave_ferias.split()
        if outro and outro[0] == toks[0] and len(sig & _significativos(u._chave_ferias)) >= 2:
            saida.append(u)
    return saida


def _candidato_automatico(nome_chave, admissao, por_nome, por_adm):
    """(usuário, origem, pendência, candidatos) pela regra automática."""
    iguais = por_nome.get(nome_chave, [])
    if len(iguais) == 1:
        return iguais[0], Origem.NOME, '', []
    if len(iguais) > 1:
        mesma = [u for u in iguais if admissao and u.admission_date == admissao]
        if len(mesma) == 1:
            return mesma[0], Origem.NOME_ADMISSAO, '', []
        return None, '', Pendencia.AMBIGUO, iguais
    parecidos = _parecidos(nome_chave, admissao, por_adm)
    if len(parecidos) == 1:
        return parecidos[0], Origem.SEMELHANCA, '', []
    if len(parecidos) > 1:
        return None, '', Pendencia.AMBIGUO, parecidos
    return None, '', Pendencia.SEM_CORRESPONDENCIA, []


def casar(pessoas):
    """Anota em cada pessoa (dicionário de ``interpretar``) o usuário, a origem e a pendência."""
    por_id, por_nome, por_adm = _indice_usuarios()
    manuais = {(v.nome_chave, v.admissao): v.usuario_id for v in FeriasPlanilhaVinculo.objects.all()}

    reservados = {}                       # usuário → chave da pessoa ligada à mão
    for p in pessoas:
        p.update(usuario_id=None, origem='', pendencia='', candidatos=[])
        chave = (p['nome_chave'], p['admissao'])
        if chave in manuais:
            uid = manuais[chave] if manuais[chave] in por_id else None
            p.update(usuario_id=uid, origem=Origem.MANUAL, pendencia='', candidatos=[])
            if uid:
                reservados[uid] = chave

    pedidos = defaultdict(set)
    for p in pessoas:
        if p['origem'] == Origem.MANUAL:
            continue
        u, origem, pendencia, candidatos = _candidato_automatico(p['nome_chave'], p['admissao'], por_nome, por_adm)
        p.update(usuario_id=u.id if u else None, origem=origem, pendencia=pendencia,
                 candidatos=[(c.id, c.full_name) for c in candidatos])
        if u:
            pedidos[u.id].add((p['nome_chave'], p['admissao']))

    # Um usuário só pode ser de uma pessoa: pedido por duas linhas (ou já ligado à mão a outra), ninguém leva.
    for p in pessoas:
        uid = p['usuario_id']
        if not uid or p['origem'] == Origem.MANUAL:
            continue
        chave = (p['nome_chave'], p['admissao'])
        if (uid in reservados and reservados[uid] != chave) or len(pedidos[uid]) > 1:
            u = por_id[uid]
            p.update(usuario_id=None, origem='', pendencia=Pendencia.USUARIO_REPETIDO,
                     candidatos=[(u.id, u.full_name)])

    for p in pessoas:
        u = por_id.get(p['usuario_id'])
        p['usuario_nome'] = u.full_name if u else ''
        p['usuario_ativo'] = u.is_active if u else None
        p['admissao_portal'] = u.admission_date if u else None
        p['admissao_diferente'] = bool(u and u.admission_date and p['admissao']
                                       and u.admission_date != p['admissao'])
    return pessoas


def previa(lidos, hoje=None):
    """O que a tela de confirmação mostra: o vínculo é refeito com o banco do momento."""
    hoje = hoje or timezone.localdate()
    pessoas = casar([dict(p) for p in lidos['pessoas']])
    contagem = defaultdict(int)
    for p in pessoas:
        p['gozo_programado'] = [per for per in p['periodos'] if per['gozo_inicio']]
        if p['origem'] != Origem.MANUAL or p['usuario_id']:
            contagem[p['origem'] or p['pendencia']] += 1
        # O que vale conferir num vínculo automático (o feito à mão já foi decidido por alguém).
        p['motivos_conferir'] = [] if p['origem'] == Origem.MANUAL else [m for m, sim in (
            ('mesma admissão e nome parecido', p['origem'] == Origem.SEMELHANCA),
            ('admissão diferente do cadastro', p['admissao_diferente']),
            ('usuário inativo no portal', p['usuario_ativo'] is False)) if sim]
    ligados = [p for p in pessoas if p['usuario_id']]
    return {
        'pessoas': pessoas,
        'ligados': ligados,
        'a_vincular': [p for p in pessoas if not p['usuario_id'] and p['origem'] != Origem.MANUAL],
        'sem_usuario_manual': [p for p in pessoas if not p['usuario_id'] and p['origem'] == Origem.MANUAL],
        'conferir': [p for p in ligados if p['motivos_conferir']],
        'com_gozo': [p for p in pessoas if p['gozo_programado']],
        'contagem': {
            'nome': contagem[Origem.NOME], 'nome_admissao': contagem[Origem.NOME_ADMISSAO],
            'semelhanca': contagem[Origem.SEMELHANCA], 'manual': contagem[Origem.MANUAL],
            'sem_correspondencia': contagem[Pendencia.SEM_CORRESPONDENCIA],
            'ambiguo': contagem[Pendencia.AMBIGUO], 'repetido': contagem[Pendencia.USUARIO_REPETIDO],
        },
        'total_pessoas': len(pessoas),
        'total_periodos': sum(len(p['periodos']) for p in pessoas),
        'grupos': lidos.get('grupos'),
        'avisos': lidos.get('avisos') or [],
        'arquivo': lidos.get('arquivo') or {},
        'lido_em': lidos.get('lido_em'),
        'atual': importacao_atual(),
        'hoje': hoje,
    }


# ─── Gravação ────────────────────────────────────────────────────────────────

CAMPOS_PERIODO = ('ordem', 'inicio_aquisitivo', 'fim_aquisitivo', 'dias_direito', 'dias_gozados',
                  'dias_restantes', 'limite_gozo', 'gozo_inicio', 'gozo_dias', 'abono', 'decimo_terceiro',
                  'dias_faltas', 'dias_afastamento')


def gravar(lidos, por=None):
    """Substitui a foto anterior pela planilha lida. Devolve a ``ImportacaoFeriasPlanilha``."""
    pessoas = casar([dict(p) for p in lidos['pessoas']])
    arquivo = lidos.get('arquivo') or {}
    with transaction.atomic():
        imp = ImportacaoFeriasPlanilha.objects.create(
            criada_por=por if getattr(por, 'pk', None) else None,
            arquivo_nome=arquivo.get('nome', ''), arquivo_tamanho=arquivo.get('tamanho') or 0,
            arquivo_sha256=arquivo.get('sha256', ''), avisos=list(lidos.get('avisos') or [])[:200])
        FeriasPlanilhaPessoa.objects.exclude(importacao=imp).delete()
        objs = [FeriasPlanilhaPessoa(
            importacao=imp, usuario_id=p['usuario_id'], vinculo_origem=p['origem'] or '',
            pendencia=p['pendencia'] or '', linha=p['linha'], grupo=p['grupo'], codigo=p['codigo'],
            nome=p['nome'], nome_chave=p['nome_chave'], admissao=p['admissao'],
            vencimento_ferias=p['vencimento'], ferias_vencidas=p['vencidas'],
            avos_proporcionais=p['avos']) for p in pessoas]
        FeriasPlanilhaPessoa.objects.bulk_create(objs, batch_size=500)
        periodos = [FeriasPlanilhaPeriodo(pessoa=obj, **{k: per[k] for k in CAMPOS_PERIODO})
                    for obj, p in zip(objs, pessoas) for per in p['periodos']]
        FeriasPlanilhaPeriodo.objects.bulk_create(periodos, batch_size=500)
        imp.pessoas = len(objs)
        imp.periodos = len(periodos)
        imp.vinculados = sum(1 for p in pessoas if p['usuario_id'])
        imp.a_vincular = sum(1 for p in pessoas if not p['usuario_id'] and p['origem'] != Origem.MANUAL)
        imp.com_gozo_programado = sum(1 for p in pessoas if any(per['gozo_inicio'] for per in p['periodos']))
        imp.save(update_fields=['pessoas', 'periodos', 'vinculados', 'a_vincular', 'com_gozo_programado'])
    return imp


def importacao_atual():
    return ImportacaoFeriasPlanilha.objects.select_related('criada_por').order_by('-criada_em', '-id').first()


def pendentes(importacao=None):
    imp = importacao or importacao_atual()
    if not imp:
        return FeriasPlanilhaPessoa.objects.none()
    return (FeriasPlanilhaPessoa.objects.filter(importacao=imp, usuario__isnull=True)
            .exclude(vinculo_origem=Origem.MANUAL))


# ─── Vínculo manual ──────────────────────────────────────────────────────────

def sugestoes(pessoa, limite=8):
    """Usuários prováveis para a tela de vínculo: candidatos, mesma admissão, mesmo primeiro e último nome."""
    por_id, por_nome, por_adm = _indice_usuarios()
    vistos, saida = set(), []

    def por(u, motivo):
        if u.id not in vistos and len(saida) < limite:
            vistos.add(u.id)
            saida.append({'usuario': u, 'motivo': motivo})

    for u in por_nome.get(pessoa.nome_chave, []):
        por(u, 'nome igual')
    for u in _parecidos(pessoa.nome_chave, pessoa.admissao, por_adm):
        por(u, 'mesma admissão e nome parecido')
    toks = pessoa.nome_chave.split()
    if pessoa.admissao:
        for u in por_adm.get(pessoa.admissao, []):
            if toks and u._chave_ferias.split()[:1] == toks[:1]:
                por(u, 'mesma admissão e mesmo primeiro nome')
    if len(toks) >= 2:
        for k, us in por_nome.items():
            ks = k.split()
            if ks[0] == toks[0] and ks[-1] == toks[-1]:
                for u in us:
                    por(u, 'mesmo primeiro e último nome')
    if pessoa.admissao:
        for u in por_adm.get(pessoa.admissao, []):
            por(u, 'mesma admissão')
    return saida


def vincular(pessoa, escolha, por=None):
    """``escolha``: id do usuário, 'nenhum' (não é ninguém do portal) ou 'auto' (volta à regra automática).

    O vínculo manual vale para todas as linhas com o mesmo nome + admissão e para as próximas importações.
    Devolve a mensagem para a tela.
    """
    User = get_user_model()
    filtro = {'nome_chave': pessoa.nome_chave, 'admissao': pessoa.admissao}
    mesmas = FeriasPlanilhaPessoa.objects.filter(importacao_id=pessoa.importacao_id, **filtro)
    outras = FeriasPlanilhaPessoa.objects.filter(importacao_id=pessoa.importacao_id).exclude(
        pk__in=mesmas.values('pk'))

    if escolha == 'auto':
        with transaction.atomic():
            FeriasPlanilhaVinculo.objects.filter(**filtro).delete()
            _, por_nome, por_adm = _indice_usuarios()
            u, origem, pendencia, _c = _candidato_automatico(pessoa.nome_chave, pessoa.admissao, por_nome, por_adm)
            if u and outras.filter(usuario=u).exists():
                u, origem, pendencia = None, '', Pendencia.USUARIO_REPETIDO
            mesmas.update(usuario=u, vinculo_origem=origem, pendencia=pendencia)
        if u:
            return f'{pessoa.nome} voltou para o vínculo automático: {u.full_name}.'
        return f'{pessoa.nome} voltou para o vínculo automático e ficou a vincular.'

    if escolha == 'nenhum':
        with transaction.atomic():
            FeriasPlanilhaVinculo.objects.update_or_create(**filtro, defaults={'usuario': None, 'definido_por': por})
            mesmas.update(usuario=None, vinculo_origem=Origem.MANUAL, pendencia='')
        return f'{pessoa.nome} marcado como sem usuário no portal.'

    try:
        usuario = User.objects.get(pk=int(escolha))
    except (TypeError, ValueError, User.DoesNotExist):
        raise ErroPlanilha('Escolha um usuário da lista.')
    outro = outras.filter(usuario=usuario).first()
    if outro:
        raise ErroPlanilha(f'{usuario.full_name} já está ligado a "{outro.nome}" (linha {outro.linha}). '
                           'Troque aquele vínculo primeiro.')
    with transaction.atomic():
        FeriasPlanilhaVinculo.objects.update_or_create(**filtro, defaults={'usuario': usuario, 'definido_por': por})
        mesmas.update(usuario=usuario, vinculo_origem=Origem.MANUAL, pendencia='')
    return f'{pessoa.nome} ligado a {usuario.full_name}.'


# ─── Leitura para as telas ───────────────────────────────────────────────────

def _periodo_na_tela(per, hoje):
    restantes = per.dias_restantes or Decimal(0)
    completo = bool(per.fim_aquisitivo and per.fim_aquisitivo < hoje)
    dias_limite = (per.limite_gozo - hoje).days if per.limite_gozo else None
    gozo_fim = per.gozo_fim
    gozo_passado = bool(per.gozo_inicio and gozo_fim and gozo_fim < hoje)
    # "Dias rest." não desconta o gozo só programado; o que falta programar é o resto. Programação com data
    # que já passou não conta (o DP ainda não baixou o gozo, então os dias seguem a programar).
    a_programar = max(Decimal(0), restantes - (0 if gozo_passado else Decimal(per.gozo_dias or 0)))
    return {
        'obj': per,
        'ordem': per.ordem,
        'inicio': per.inicio_aquisitivo,
        'fim': per.fim_aquisitivo,
        'direito': per.dias_direito,
        'gozados': per.dias_gozados,
        'restantes': per.dias_restantes,
        'limite': per.limite_gozo,
        'gozo_inicio': per.gozo_inicio,
        'gozo_dias': per.gozo_dias,
        'gozo_fim': gozo_fim,
        'abono': per.abono,
        'decimo_terceiro': per.decimo_terceiro,
        'faltas': per.dias_faltas,
        'afastamento': per.dias_afastamento,
        'completo': completo,
        'a_programar': a_programar,
        'dias_para_limite': dias_limite,
        'limite_passou': bool(completo and a_programar > 0 and dias_limite is not None and dias_limite < 0),
        'limite_proximo': bool(a_programar > 0 and dias_limite is not None and 0 <= dias_limite <= DIAS_ALERTA_LIMITE),
        'em_gozo': bool(per.gozo_inicio and gozo_fim and per.gozo_inicio <= hoje <= gozo_fim),
        'gozo_futuro': bool(per.gozo_inicio and per.gozo_inicio > hoje),
        'gozo_passado': gozo_passado,
    }


def resumo(pessoas, hoje=None):
    """Situação de uma pessoa (uma ou mais linhas da planilha com o mesmo usuário)."""
    hoje = hoje or timezone.localdate()
    periodos = sorted((_periodo_na_tela(per, hoje) for p in pessoas for per in p.periodos.all()),
                      key=lambda x: (x['inicio'] or hoje, x['ordem']))
    completos = [p for p in periodos if p['completo']]
    andamento = [p for p in periodos if not p['completo']]
    futuros = sorted((p for p in periodos if p['gozo_futuro']), key=lambda p: p['gozo_inicio'])
    em_gozo = next((p for p in periodos if p['em_gozo']), None)
    com_limite = sorted((p for p in periodos if p['a_programar'] > 0 and p['limite'] and p['limite'] >= hoje),
                        key=lambda p: p['limite'])
    principal = pessoas[0]
    vencidas = any(p.ferias_vencidas for p in pessoas) or any(p['restantes'] and p['restantes'] > 0
                                                              for p in completos)
    return {
        'fonte': 'planilha',
        'pessoa': principal,
        'pessoas': pessoas,
        'importacao': principal.importacao,
        'admissao': principal.admissao,
        'avos': principal.avos_proporcionais,
        'periodos': periodos,
        'saldo': sum((p['restantes'] or Decimal(0) for p in completos), Decimal(0)),
        'em_aquisicao': sum((p['direito'] or Decimal(0) for p in andamento), Decimal(0)),
        'vencidas': vencidas,
        'em_gozo': em_gozo,
        'volta_em': em_gozo['gozo_fim'] + timedelta(days=1) if em_gozo else None,
        'proximo_gozo': futuros[0] if futuros else None,
        'programados': [p for p in periodos if p['gozo_inicio'] and not p['gozo_passado']],
        'limite_proximo': [p for p in periodos if p['limite_proximo']],
        'limite_passou': [p for p in periodos if p['limite_passou']],
        'proximo_limite': com_limite[0] if com_limite else None,
    }


def situacao_do_usuario(usuario, hoje=None):
    """Resumo da planilha para quem está logado, ou None se a pessoa não está ligada a nenhuma linha."""
    if not getattr(usuario, 'is_authenticated', False):
        return None
    pessoas = list(FeriasPlanilhaPessoa.objects.filter(usuario=usuario)
                   .select_related('importacao', 'importacao__criada_por').prefetch_related('periodos')
                   .order_by('linha'))
    if not pessoas:
        return None
    return resumo(pessoas, hoje)


SITUACOES = (
    ('', 'Todas as situações'),
    ('vencida', 'Com férias vencidas'),
    ('limite', 'Limite p/ gozo em 90 dias'),
    ('limite_passou', 'Limite p/ gozo já passou'),
    ('programada', 'Com gozo programado'),
    ('em_gozo', 'De férias hoje'),
    ('a_vincular', 'A vincular'),
)
SEM_SETOR = '__sem__'


def _bate_situacao(linha, situacao):
    r = linha['r']
    return {
        'vencida': r['vencidas'],
        'limite': bool(r['limite_proximo']),
        'limite_passou': bool(r['limite_passou']),
        'programada': bool(r['programados']),
        'em_gozo': bool(r['em_gozo']),
        'a_vincular': linha['pessoa'].a_vincular,
    }.get(situacao, True)


def panorama(hoje=None, busca='', situacao='', setor='', ordem='nome'):
    """Lista do /ferias/equipe/ a partir da planilha, com contagens e filtros."""
    hoje = hoje or timezone.localdate()
    imp = importacao_atual()
    if not imp:
        return None
    pessoas = (FeriasPlanilhaPessoa.objects.filter(importacao=imp)
               .select_related('usuario', 'usuario__sector').prefetch_related('periodos'))
    linhas, opcoes, sem_setor = [], {}, False
    for p in pessoas:
        setor_obj = p.usuario.sector if p.usuario_id and p.usuario.sector_id else None
        if setor_obj:
            opcoes[str(setor_obj.id)] = setor_obj.name
        else:
            sem_setor = True
        p.importacao = imp
        # Nome do portal só aparece quando é outro nome de verdade (não só acento/caixa).
        nome_portal = p.usuario.full_name if p.usuario_id and chave_nome(p.usuario.full_name) != p.nome_chave else ''
        linhas.append({'pessoa': p, 'usuario': p.usuario, 'setor': setor_obj, 'nome_portal': nome_portal,
                       'r': resumo([p], hoje)})

    if setor == SEM_SETOR:
        linhas = [l for l in linhas if not l['setor']]
    elif setor:
        linhas = [l for l in linhas if l['setor'] and str(l['setor'].id) == setor]
    termo = chave_nome(busca)
    if termo:
        linhas = [l for l in linhas if termo in l['pessoa'].nome_chave
                  or (l['usuario'] and termo in chave_nome(l['usuario'].full_name))]

    contagem = {chave: sum(1 for l in linhas if _bate_situacao(l, chave)) for chave, _ in SITUACOES if chave}
    if situacao:
        linhas = [l for l in linhas if _bate_situacao(l, situacao)]
    if ordem == 'limite':
        longe = hoje + timedelta(days=36500)
        linhas.sort(key=lambda l: ((l['r']['proximo_limite'] or {}).get('limite') or longe, l['pessoa'].nome_chave))
    elif ordem == 'gozo':
        longe = hoje + timedelta(days=36500)
        linhas.sort(key=lambda l: ((l['r']['proximo_gozo'] or {}).get('gozo_inicio') or longe,
                                   l['pessoa'].nome_chave))
    else:
        linhas.sort(key=lambda l: l['pessoa'].nome_chave)

    setores = [{'valor': v, 'nome': n} for v, n in sorted(opcoes.items(), key=lambda x: x[1])]
    if sem_setor:
        setores.append({'valor': SEM_SETOR, 'nome': 'Sem setor / a vincular'})
    return {
        'importacao': imp,
        'linhas': linhas,
        'contagem': contagem,
        'total': FeriasPlanilhaPessoa.objects.filter(importacao=imp).count(),
        'pendentes': pendentes(imp).count(),
        'setores': setores,
        'situacoes': SITUACOES,
        'hoje': hoje,
        'dias_alerta': DIAS_ALERTA_LIMITE,
    }


# ─── No formato do Tangerino: popup, bloqueio "em férias", app e assistente ───
# Pedido de 18/12/2026 ("Usar a planilha"): essas partes falam o dicionário de ``ferias.situacao()``; aqui a
# planilha vira esse mesmo formato, e ``tangerino/ferias.py`` passa a perguntar primeiro à planilha.
# "Vencido" aqui é o do Tangerino: o limite para gozar passou e ainda há dias a programar (paga em dobro).
# "Saldo" é o que falta programar: dias restantes menos o gozo já programado (o Tangerino também conta o
# lançamento futuro como gozado).

STATUS_PLANILHA = 'PROGRAMADO'


def _num(valor):
    """Decimal da planilha → int quando inteiro (30), float quando não (22.5). JSON e texto ficam limpos."""
    if valor is None:
        return 0
    d = Decimal(valor)
    return int(d) if d == d.to_integral_value() else float(d)


def _lanc(p):
    return {'id': None, 'employee_id': None, 'nome': '', 'inicio': p['gozo_inicio'], 'fim': p['gozo_fim'],
            'status': STATUS_PLANILHA, 'observacao': 'Programação de Férias do DP', 'origem': 'planilha'}


def _periodo_compat(numero, p, hoje):
    from .ferias import _mais_um_ano
    limite = p['limite'] or (_mais_um_ano(p['fim'] + timedelta(days=1)) - timedelta(days=1))
    programado = p['gozo_dias'] if (p['gozo_inicio'] and not p['gozo_passado']) else 0
    return {
        'numero': numero,
        'inicio': p['inicio'],
        'fim': p['fim'],
        'completo': p['completo'],
        'concessivo_inicio': p['fim'] + timedelta(days=1),
        'concessivo_fim': limite,
        'direito': _num(p['direito']),
        'gozados': _num((p['gozados'] or Decimal(0)) + Decimal(programado or 0)),
        'saldo': _num(p['a_programar']),
        'lancamentos': [_lanc(p)] if p['gozo_inicio'] and p['gozo_fim'] else [],
        'sem_dados': False,
        'vencido': p['limite_passou'],
        'vencendo': p['limite_proximo'] and not p['limite_passou'],
        'dias_para_vencer': (limite - hoje).days,
    }


def situacao_compat_de(pessoas, hoje=None):
    """``resumo()`` de uma pessoa no formato de ``ferias.situacao()`` (chaves e tipos iguais)."""
    hoje = hoje or timezone.localdate()
    r = resumo(pessoas, hoje)
    validos = [p for p in r['periodos'] if p['inicio'] and p['fim']]
    periodos = [_periodo_compat(i, p, hoje) for i, p in enumerate(validos, start=1)]
    vencidos = [p for p in periodos if p['vencido']]
    vencendo = [p for p in periodos if p['vencendo']]
    em_gozo = _lanc(r['em_gozo']) if r['em_gozo'] else None
    com_gozo = [p for p in r['periodos'] if p['gozo_inicio'] and p['gozo_fim']]
    programadas = [_lanc(p) for p in sorted((p for p in com_gozo if p['gozo_futuro']), key=lambda p: p['gozo_inicio'])]
    passadas = [_lanc(p) for p in sorted((p for p in com_gozo if p['gozo_passado']), key=lambda p: p['gozo_inicio'])]
    return {
        'disponivel': True,
        'fonte': 'planilha',
        'importacao': r['importacao'],
        'admissao': r['admissao'],
        'periodos': periodos,
        'vencidos': vencidos,
        'vencendo': vencendo,
        'sem_dados': [],
        'cobertura': None,
        'saldo_total': _num(sum((Decimal(str(p['saldo'])) for p in periodos if p['completo']), Decimal(0))),
        'dias_vencidos': _num(sum((Decimal(str(p['saldo'])) for p in vencidos), Decimal(0))),
        'em_gozo': em_gozo,
        'dias_em_gozo': (em_gozo['fim'] - em_gozo['inicio']).days + 1 if em_gozo else 0,
        'volta_em': em_gozo['fim'] + timedelta(days=1) if em_gozo else None,
        'dias_restantes_gozo': (em_gozo['fim'] - hoje).days + 1 if em_gozo else 0,
        'programadas': programadas,
        'proxima': programadas[0] if programadas else None,
        'passadas': passadas,
        'total_lancamentos': len(com_gozo),
        'precisa_alertar': bool(vencidos or vencendo or em_gozo or programadas),
    }


def situacao_compat(usuario, hoje=None):
    """Situação no formato do Tangerino para quem está ligado à planilha; None para quem não está."""
    if not getattr(usuario, 'pk', None):
        return None
    pessoas = list(FeriasPlanilhaPessoa.objects.filter(usuario=usuario)
                   .select_related('importacao', 'importacao__criada_por').prefetch_related('periodos')
                   .order_by('linha'))
    return situacao_compat_de(pessoas, hoje) if pessoas else None


def lancamento_em_gozo(usuario, hoje=None):
    """Gozo programado na planilha que cobre hoje (para o bloqueio "em férias"), ou None. Uma consulta."""
    if not getattr(usuario, 'pk', None):
        return None
    hoje = hoje or timezone.localdate()
    candidatos = (FeriasPlanilhaPeriodo.objects
                  .filter(pessoa__usuario=usuario, gozo_inicio__lte=hoje, gozo_inicio__gte=hoje - timedelta(days=400),
                          gozo_dias__gt=0)
                  .only('gozo_inicio', 'gozo_dias').order_by('gozo_inicio'))
    for per in candidatos:
        if per.gozo_fim and per.gozo_fim >= hoje:
            return _lanc({'gozo_inicio': per.gozo_inicio, 'gozo_fim': per.gozo_fim})
    return None


def panorama_compat(hoje=None):
    """``ferias.panorama_da_empresa()`` a partir da planilha (None sem importação).

    Cada linha traz ``fonte='planilha'``, o ``usuario`` e o ``setor`` já resolvidos (o filtro de setor das telas
    usa esse setor em vez do vínculo com o Tangerino). ``employee_id`` é o do Tangerino quando a pessoa tem;
    sem ele (ou repetido), vai o id da linha negativo, para a lista do app ter chave única.
    """
    hoje = hoje or timezone.localdate()
    imp = importacao_atual()
    if not imp:
        return None
    pessoas = (FeriasPlanilhaPessoa.objects.filter(importacao=imp)
               .select_related('usuario', 'usuario__sector').prefetch_related('periodos').order_by('nome_chave', 'id'))
    linhas, vistos = [], set()
    for p in pessoas:
        p.importacao = imp
        u = p.usuario if p.usuario_id else None
        eid = getattr(u, 'tangerino_employee_id', None)
        chave = eid if eid and eid not in vistos else -p.pk
        vistos.add(chave)
        linhas.append({
            'fonte': 'planilha',
            'employee_id': chave,
            'usuario': u,
            'setor': u.sector if u and u.sector_id else None,
            'nome': (u.full_name if u else '') or p.nome,
            'admissao': p.admissao,
            'situacao': situacao_compat_de([p], hoje),
        })
    linhas.sort(key=lambda l: chave_nome(l['nome']))
    return {
        'fonte': 'planilha',
        'importacao': imp,
        'hoje': hoje,
        'cobertura': None,
        'linhas': linhas,
        'em_gozo': [l for l in linhas if l['situacao']['em_gozo']],
        'vencidas': sorted([l for l in linhas if l['situacao']['vencidos']], key=lambda l: -l['situacao']['dias_vencidos']),
        'vencendo': [l for l in linhas if l['situacao']['vencendo']],
        'programadas': [l for l in linhas if l['situacao']['programadas']],
        'total_pessoas': len(linhas),
    }
