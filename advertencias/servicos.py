"""Regras das advertências: o que vem do chamado, o status pelos anexos e a reincidência."""
import html
import logging
import re
import time
import unicodedata
from collections import defaultdict
from datetime import date

from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from .models import Advertencia, AdvertenciaExcluida, EventoAdvertencia

logger = logging.getLogger(__name__)
A = Advertencia


# ---------------------------------------------------------------------------
# Histórico de cada advertência (09/12/2026): "Toda advertência deve ter o histórico de tudo"
# ---------------------------------------------------------------------------
E = EventoAdvertencia

CAMPOS_HISTORICO = [
    ('colaborador_id', 'Colaborador'), ('motivo', 'Motivo'), ('motivo_outro', 'Qual motivo'),
    ('relato', 'Relato'), ('data_ocorrencia', 'Data da ocorrência'), ('data_prevista', 'Data prevista de aplicação'),
    ('verbal_anterior', 'Advertência verbal anterior'), ('verbal_data', 'Data da advertência verbal'),
    ('verbal_obs', 'Sobre a advertência verbal'), ('status', 'Status'), ('observacao', 'Observação do DP'),
]


def _mostrar(adv, campo, valor):
    if valor in (None, ''):
        return '—'
    if campo == 'colaborador_id':
        from users.models import User
        u = User.objects.filter(pk=valor).first()
        return (u.get_full_name() or u.email) if u else f'#{valor}'
    if campo == 'motivo':
        return dict(A.MOTIVOS).get(valor, valor)
    if campo == 'status':
        return dict(A.STATUS).get(valor, valor)
    if isinstance(valor, bool):
        return 'Sim' if valor else 'Não'
    if isinstance(valor, date):
        return valor.strftime('%d/%m/%Y')
    return str(valor)[:500]


def foto(adv):
    """Os campos como estão agora (para comparar depois de editar)."""
    return {campo: getattr(adv, campo) for campo, _rotulo in CAMPOS_HISTORICO}


def diferencas(adv, antes):
    saida = []
    for campo, rotulo in CAMPOS_HISTORICO:
        velho, novo = antes.get(campo), getattr(adv, campo)
        if (velho or None) != (novo or None):
            saida.append({'campo': rotulo, 'antes': _mostrar(adv, campo, velho), 'depois': _mostrar(adv, campo, novo)})
    return saida


def registrar(adv, autor, acao, texto='', alteracoes=None, em=None):
    """Grava um passo no histórico. Nunca derruba o que está sendo feito."""
    try:
        with transaction.atomic():
            return E.objects.create(advertencia=adv, autor=autor if getattr(autor, 'pk', None) else None, acao=acao,
                                    texto=(texto or '')[:2000], alteracoes=alteracoes or [], em=em or timezone.now())
    except Exception:  # noqa: BLE001
        logger.exception('Advertências: histórico da advertência %s não gravado', getattr(adv, 'pk', None))
        return None


def cancelar(adv, usuario, motivo):
    """Cancela sem apagar: fica na lista como cancelada, com quem, quando e por quê. Levanta Invalido."""
    motivo = ' '.join((motivo or '').split())
    if adv.status == A.CANCELADA:
        raise Invalido('Esta advertência já está cancelada.')
    if len(motivo) < 5:
        raise Invalido('Diga o motivo do cancelamento.')
    antes = adv.status
    adv.status = A.CANCELADA
    adv.cancelada_por, adv.cancelada_em, adv.motivo_cancelamento = usuario, timezone.now(), motivo[:2000]
    adv.save()
    registrar(adv, usuario, E.CANCELADA, motivo,
              [{'campo': 'Status', 'antes': dict(A.STATUS).get(antes, antes), 'depois': 'Cancelada'}])
    return adv


def excluir(adv, usuario, motivo):
    """Exclui de vez (11/12/2026): a advertência, o histórico e os arquivos enviados pelo módulo somem.

    Fica só o registro ``AdvertenciaExcluida`` (quem, quando, por quê e uma cópia dos dados), que também
    impede o chamado de origem de trazê-la de volta. O chamado e os anexos dele não são tocados.
    Levanta Invalido.
    """
    motivo = ' '.join((motivo or '').split())
    if len(motivo) < 5:
        raise Invalido('Diga o motivo da exclusão.')
    dados = {campo: (valor.isoformat() if hasattr(valor, 'isoformat') else valor)
             for campo, valor in foto(adv).items()}
    dados.update({'status': adv.status, 'origem': adv.origem, 'nome': adv.nome, 'loja': adv.loja,
                  'colaborador_id': adv.colaborador_id,
                  'solicitada_em': adv.solicitada_em.isoformat() if adv.solicitada_em else None,
                  'historico': [{'acao': e.get_acao_display(), 'em': e.em.isoformat(), 'texto': e.texto,
                                 'autor': (e.autor.get_full_name() or e.autor.email) if e.autor_id else ''}
                                for e in adv.eventos.select_related('autor').order_by('em', 'id')]})
    arquivos = [f for f in (adv.documento_arquivo, adv.assinado_arquivo) if f]
    nomes = [(f.storage, f.name) for f in arquivos]
    AdvertenciaExcluida.objects.create(advertencia_id=adv.pk, ticket_id=adv.ticket_id,
                                       colaborador_nome=adv.nome[:200], dados=dados, motivo=motivo[:2000],
                                       excluida_por=usuario if getattr(usuario, 'pk', None) else None)
    numero = adv.pk
    adv.delete()

    def _apagar_arquivos():
        for storage, nome in nomes:
            try:
                storage.delete(nome)
            except Exception:  # noqa: BLE001
                logger.exception('Advertências: arquivo %s da advertência %s não apagado', nome, numero)
    transaction.on_commit(_apagar_arquivos)
    logger.info('Advertências: advertência %s excluída por %s', numero, getattr(usuario, 'pk', None))
    return numero


def reativar(adv, usuario, motivo=''):
    """Desfaz o cancelamento: o status volta pelo que a advertência já tem (documento, assinatura)."""
    if adv.status != A.CANCELADA:
        raise Invalido('Esta advertência não está cancelada.')
    adv.status = A.SOLICITADA
    _avancar_status(adv)
    adv.cancelada_por, adv.cancelada_em, adv.motivo_cancelamento = None, None, ''
    adv.save()
    registrar(adv, usuario, E.REATIVADA, ' '.join((motivo or '').split()),
              [{'campo': 'Status', 'antes': 'Cancelada', 'depois': adv.get_status_display()}])
    return adv


# ---------------------------------------------------------------------------
# Texto
# ---------------------------------------------------------------------------
def sem_acento(texto):
    texto = unicodedata.normalize('NFKD', texto or '')
    return ''.join(c for c in texto if not unicodedata.combining(c))


PALAVRAS_DE_LIGACAO = {'de', 'da', 'do', 'das', 'dos', 'e'}


def normalizar_nome(nome):
    """'Maria  da Silva 123' -> 'maria da silva' (sem acento, sem número, espaços simples)."""
    nome = re.sub(r'[^a-z ]', ' ', sem_acento(nome).lower())
    return ' '.join(nome.split())


def _tokens(nome):
    return {p for p in normalizar_nome(nome).split() if p not in PALAVRAS_DE_LIGACAO}


def texto_puro(valor):
    """HTML do editor do chamado -> texto corrido."""
    valor = re.sub(r'<br\s*/?>|</p>|</li>|</div>', '\n', valor or '', flags=re.I)
    valor = html.unescape(re.sub(r'<[^>]+>', ' ', valor))
    return re.sub(r'[ \t\r\f\v]+', ' ', valor).strip()


# ---------------------------------------------------------------------------
# Que chamados são de advertência
# ---------------------------------------------------------------------------
_CATEGORIAS = {'em': 0.0, 'ids': []}


def categorias_disciplinares():
    """Ids das categorias "… Medidas Disciplinares" (guardados 5 min: todo chamado salvo pergunta)."""
    if time.monotonic() - _CATEGORIAS['em'] > 300:
        from tickets.models import Category
        ids = [c.pk for c in Category.objects.filter(name__icontains='disciplinar').only('id', 'name')
               if 'medidas disciplinares' in sem_acento(c.name).lower()]
        _CATEGORIAS.update(em=time.monotonic(), ids=ids)
    return _CATEGORIAS['ids']


def esquecer_categorias():
    _CATEGORIAS['em'] = 0.0


# O modelo da categoria cita "(Advertência Escrita ou Suspensão Disciplinar)" como opção: isso não
# faz de todo chamado uma advertência. Conta o que a pessoa escreveu.
_PARENTESE_DO_MODELO = re.compile(r'\([^)]*advert[eê]ncia escrita[^)]*\)', re.I)
MARCA_SUSPENSAO = 'Medida solicitada: Suspensão disciplinar'


def fala_de_advertencia(ticket):
    texto = f'{ticket.title or ""} {texto_puro(ticket.description)}'
    texto = sem_acento(_PARENTESE_DO_MODELO.sub(' ', texto)).lower()
    if sem_acento(MARCA_SUSPENSAO).lower() in texto:
        return False
    return 'advertencia' in texto


def e_chamado_de_advertencia(ticket):
    return bool(ticket.category_id and ticket.category_id in categorias_disciplinares()
                and fala_de_advertencia(ticket))


# ---------------------------------------------------------------------------
# Leitura da descrição dos chamados (os antigos e os abertos sem o formulário)
# ---------------------------------------------------------------------------
_ROTULOS = [
    ('nome', r'nome completo do colaborador\s*:'),
    ('loja', r'(?:\bpdv|loja ou centro de custo)\s*:'),
    ('motivo', r'motivo da advert[eê]ncia\s*:'),
    ('tipificacao', r'tipifica[cç][aã]o da falta[^:\n]*:'),
    ('medida', r'tipo de medida solicitada[^:\n]*:'),
    ('dias', r'dias de suspens[aã]o[^:\n]*:'),
    ('data', r'data da ocorr[eê]ncia[^:\n]*:'),
    ('relato', r'relato detalhado da ocorr[eê]ncia\s*:'),
    ('fim', r'dados para emiss[aã]o do termo disciplinar\s*:'),
]
_DATA = re.compile(r'(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})')


def _data(texto):
    m = _DATA.search(texto or '')
    if not m:
        return None
    dia, mes, ano = (int(x) for x in m.groups())
    if ano < 100:
        ano += 2000
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def ler_descricao(texto):
    """Os campos que o gestor preencheu no texto do chamado (o que não achar fica vazio)."""
    marcas = []
    for chave, padrao in _ROTULOS:
        for m in re.finditer(padrao, texto, flags=re.I):
            marcas.append((m.start(), m.end(), chave))
    marcas.sort()
    campos = {}
    for i, (_, fim, chave) in enumerate(marcas):
        proximo = marcas[i + 1][0] if i + 1 < len(marcas) else len(texto)
        valor = ' '.join(texto[fim:proximo].split()).strip(' .;:-')
        if valor and chave not in campos:
            campos[chave] = valor
    campos.pop('fim', None)
    if 'data' in campos:
        campos['data'] = _data(campos['data'])
    return campos


def motivo_do_texto(texto):
    """Texto livre -> (código, "qual motivo" quando é Outro)."""
    t = sem_acento(texto or '').lower()
    if not t.strip():
        return A.OUTRO, ''
    if 'insubordin' in t:
        return A.INSUBORDINACAO, ''
    if 'atraso' in t:
        return A.ATRASO, ''
    if 'falta' in t or re.search(r'ausencias? (?:nao )?(?:injustificad|sem justificativa)', t):
        return A.FALTA, ''
    if 'desidia' in t or 'neglig' in t:
        return A.DESIDIA, ''
    if 'norma' in t:
        return A.NORMA, ''
    return A.OUTRO, ' '.join(texto.split())[:255]


_PALAVRAS_DO_TITULO = re.compile(
    r'\b(solicita[cç][aã]o|formaliza[cç][aã]o|pedido|advert[eê]ncia|disciplinar|de|para|a|o|loja|consultora?)\b',
    re.I)


def nome_pelo_titulo(titulo):
    resto = _PALAVRAS_DO_TITULO.sub(' ', titulo or '')
    resto = ' '.join(re.sub(r'[^\w ]', ' ', resto).split())
    return resto if len(resto) >= 3 else ''


def achar_colaborador(nome):
    """Pessoa do cadastro com esse nome — só quando é uma só (ativo vale mais que inativo)."""
    from users.models import User
    procurado = normalizar_nome(nome)
    if not procurado:
        return None
    palavras = _tokens(nome)
    pessoas = list(User.objects.only('id', 'first_name', 'last_name', 'is_active'))
    exatos = [u for u in pessoas if normalizar_nome(u.get_full_name()) == procurado]
    if not exatos and len(palavras) >= 2:
        # "Carlos Lucas Freire" acha "Carlos Lucas Freire Santana Pereira".
        exatos = [u for u in pessoas if palavras <= _tokens(u.get_full_name())]
    if len(exatos) > 1:
        exatos = [u for u in exatos if u.is_active] or exatos
    return exatos[0] if len(exatos) == 1 else None


# ---------------------------------------------------------------------------
# Chamado -> advertência
# ---------------------------------------------------------------------------
def importar_chamado(ticket, forcar=False):
    """Cria a advertência do chamado (uma só por chamado). Devolve a advertência ou None."""
    existente = A.objects.filter(ticket=ticket).first()
    if existente:
        return existente
    if not forcar and (not e_chamado_de_advertencia(ticket)
                       or AdvertenciaExcluida.objects.filter(ticket_id=ticket.pk).exists()):
        return None  # excluída de vez: o chamado não a traz de volta
    campos = ler_descricao(texto_puro(ticket.description))
    nome = campos.get('nome') or nome_pelo_titulo(ticket.title)
    nome = re.sub(r'\d', '', nome).strip()
    motivo, outro = motivo_do_texto(campos.get('tipificacao') or campos.get('motivo') or '')
    relato = campos.get('relato') or campos.get('motivo') or ''
    adv = A(ticket=ticket, colaborador=achar_colaborador(nome), colaborador_nome=nome[:200],
            loja_informada=(campos.get('loja') or ticket.store_location or '')[:200],
            motivo=motivo, motivo_outro=outro, relato=relato[:5000], data_ocorrencia=campos.get('data'),
            solicitante_id=ticket.created_by_id, solicitada_em=ticket.created_at or timezone.now(),
            origem='CHAMADO')
    adv.save()
    registrar(adv, ticket.created_by if ticket.created_by_id else None, E.CRIADA,
              f'Trazida do chamado #{ticket.pk} ({ticket.title[:120]}).', em=ticket.created_at)
    atualizar_pelos_anexos(adv)
    return adv


def sincronizar():
    """Traz os chamados de advertência que ainda não estão no módulo. Devolve quantos vieram."""
    from tickets.models import Ticket
    ids = categorias_disciplinares()
    if not ids:
        return 0
    novos = 0
    excluidos = AdvertenciaExcluida.objects.filter(ticket_id__isnull=False).values('ticket_id')
    for ticket in (Ticket.objects.filter(category_id__in=ids, advertencia__isnull=True).exclude(pk__in=excluidos)
                   .only('id', 'title', 'description', 'category_id', 'store_location', 'created_by_id',
                         'created_at')):
        if e_chamado_de_advertencia(ticket):
            with transaction.atomic():
                importar_chamado(ticket)
            novos += 1
    return novos


def atualizar_pelos_anexos(adv, salvar=True):
    """O status anda sozinho com os anexos do chamado.

    - Primeiro anexo de alguém que não abriu o chamado (o DP) = documento para assinatura.
    - Anexo de quem abriu o chamado depois disso = documento assinado.
    Só anda para a frente e não mexe em advertência marcada como não aplicada.
    """
    if adv.status == A.CANCELADA or not adv.ticket_id:
        return False
    status_antes, doc_antes, ass_antes = adv.status, adv.documento_anexo_id, adv.assinado_anexo_id
    ticket = adv.ticket
    anexos = sorted(ticket.attachments.all(), key=lambda a: (a.uploaded_at, a.id))
    usados = {adv.documento_anexo_id, adv.assinado_anexo_id} - {None}
    mudou = False
    if not adv.tem_documento:
        doc = next((a for a in anexos if a.uploaded_by_id != ticket.created_by_id and a.id not in usados), None)
        if doc:
            adv.documento_anexo = doc
            usados.add(doc.id)
            mudou = True
    if not adv.tem_assinado and adv.documento_anexo_id:
        depois = [a for a in anexos if a.uploaded_by_id == ticket.created_by_id and a.id not in usados
                  and a.uploaded_at >= adv.documento_anexo.uploaded_at]
        if depois:
            adv.assinado_anexo = depois[-1]
            mudou = True
    mudou = _avancar_status(adv) or mudou
    if mudou and salvar:
        adv.save()
        for anexo_id, antes, rotulo in ((adv.documento_anexo_id, doc_antes, 'Documento para assinatura'),
                                        (adv.assinado_anexo_id, ass_antes, 'Documento assinado')):
            if anexo_id and anexo_id != antes:
                anexo = next((a for a in anexos if a.id == anexo_id), None)
                registrar(adv, anexo.uploaded_by if anexo else None, E.ANEXO,
                          f'{rotulo} anexado no chamado #{ticket.pk}: {anexo.original_filename if anexo else ""}',
                          em=anexo.uploaded_at if anexo else None)
        if adv.status != status_antes:
            registrar(adv, None, E.STATUS, 'Andou sozinho com os anexos do chamado.',
                      [{'campo': 'Status', 'antes': dict(A.STATUS).get(status_antes, status_antes),
                        'depois': adv.get_status_display()}])
    return mudou


def _avancar_status(adv):
    novo = A.ASSINADA if adv.tem_assinado else (A.DOCUMENTO_ENVIADO if adv.tem_documento else A.SOLICITADA)
    if adv.status != A.CANCELADA and A.ORDEM[novo] > A.ORDEM.get(adv.status, 0):
        adv.status = novo
        return True
    return False


# ---------------------------------------------------------------------------
# Reincidência
# ---------------------------------------------------------------------------
def chave_do_colaborador(adv):
    if adv.colaborador_id:
        return ('u', adv.colaborador_id)
    nome = normalizar_nome(adv.colaborador_nome)
    return ('n', nome) if nome else None


def marcar_reincidencia(lista):
    """Põe em cada advertência: ``anteriores`` (as aplicadas antes à mesma pessoa), ``numero``
    (1ª, 2ª…), ``reincidente`` e ``mesmo_motivo``. As não aplicadas não contam."""
    historico = defaultdict(list)
    for a in (A.objects.exclude(status=A.CANCELADA)
              .only('id', 'colaborador_id', 'colaborador_nome', 'motivo', 'solicitada_em')
              .order_by('solicitada_em', 'id')):
        chave = chave_do_colaborador(a)
        if chave:
            historico[chave].append(a)
    for adv in lista:
        chave = chave_do_colaborador(adv)
        anteriores = [a for a in historico.get(chave, [])
                      if (a.solicitada_em, a.id) < (adv.solicitada_em, adv.id)] if chave else []
        adv.anteriores = anteriores
        adv.numero = len(anteriores) + 1
        adv.reincidente = bool(anteriores)
        adv.mesmo_motivo = any(a.motivo == adv.motivo for a in anteriores) and adv.motivo != A.OUTRO
    return lista


def data_de_aplicacao(adv):
    return adv.data_prevista or timezone.localtime(adv.solicitada_em).date()


def ultima_assinada(user, depois_de):
    """Data da última advertência assinada da pessoa depois de ``depois_de``."""
    datas = [data_de_aplicacao(a) for a in A.objects.filter(colaborador=user, status=A.ASSINADA)
             .only('data_prevista', 'solicitada_em')]
    datas = [d for d in datas if d > depois_de]
    return max(datas) if datas else None


# Conduta do Plano de Carreira (/progresso/, 09/12/2026: "A etapa de 'Conduta', deve ser medido conforme
# /advertencias/"): conta a advertência APLICADA — documento enviado para assinar ou já assinado. A que
# só foi solicitada (o DP ainda não aplicou) aparece como aviso; a "Não aplicada" não conta.
APLICADAS = (A.DOCUMENTO_ENVIADO, A.ASSINADA)


def do_colaborador_para_carreira(user):
    """As advertências da pessoa no /advertencias/ (mais recente primeiro), menos as não aplicadas."""
    lista = list(A.objects.filter(colaborador=user).exclude(status=A.CANCELADA)
                 .only('id', 'status', 'motivo', 'motivo_outro', 'data_prevista', 'solicitada_em'))
    for a in lista:
        a.data_aplicacao = data_de_aplicacao(a)
        a.aplicada = a.status in APLICADAS
    return sorted(lista, key=lambda a: (a.data_aplicacao, a.id), reverse=True)


def conduta(user, depois_de):
    """(data da última aplicada depois de ``depois_de`` ou None, quantas estão só solicitadas)."""
    lista = do_colaborador_para_carreira(user)
    aplicadas = [a.data_aplicacao for a in lista if a.aplicada and a.data_aplicacao > depois_de]
    solicitadas = sum(1 for a in lista if a.status == A.SOLICITADA)
    return (max(aplicadas) if aplicadas else None), solicitadas


def historico_do_colaborador(adv):
    chave = chave_do_colaborador(adv)
    if not chave:
        return []
    if chave[0] == 'u':
        qs = A.objects.filter(colaborador_id=chave[1])
    else:
        qs = [a for a in A.objects.filter(colaborador__isnull=True) if chave_do_colaborador(a) == chave]
        return sorted(qs, key=lambda a: (a.solicitada_em, a.id))
    return list(qs.select_related('ticket').order_by('solicitada_em', 'id'))


# ---------------------------------------------------------------------------
# Texto que vai para o chamado
# ---------------------------------------------------------------------------
def _d(valor):
    return valor.strftime('%d/%m/%Y') if valor else '—'


def resumo_html(adv):
    verbal = 'Não'
    if adv.verbal_anterior:
        verbal = 'Sim' + (f' ({_d(adv.verbal_data)})' if adv.verbal_data else '')
        if adv.verbal_obs:
            verbal += f' — {adv.verbal_obs}'
    linhas = [
        ('Colaborador', adv.nome), ('Loja', adv.loja or '—'), ('Filial (CNPJ)', adv.filial or '—'),
        ('Motivo', adv.motivo_texto), ('Data da ocorrência', _d(adv.data_ocorrencia)),
        ('Data prevista de aplicação', _d(adv.data_prevista)), ('Advertência verbal anterior', verbal),
    ]
    corpo = '<br>'.join(f'<b>{escape(r)}:</b> {escape(v)}' for r, v in linhas)
    if adv.relato:
        corpo += f'<br><b>Relato:</b> {escape(adv.relato)}'
    return f'<p><b>Solicitação de advertência</b><br>{corpo}</p>'


# ---------------------------------------------------------------------------
# Formulário do chamado e lançamento pelo módulo
# ---------------------------------------------------------------------------
def _data_iso(valor):
    try:
        return date.fromisoformat((valor or '').strip())
    except ValueError:
        return None


class Invalido(Exception):
    pass


def preencher(adv, dados):
    """Campos do formulário (do chamado ou do módulo) -> advertência. Levanta Invalido."""
    from users.models import User
    valor = (dados.get('adv_colaborador') or '').strip()
    colaborador = User.objects.select_related('sector').filter(pk=int(valor)).first() if valor.isdigit() else None
    if not colaborador:
        raise Invalido('Escolha o colaborador.')
    motivo = (dados.get('adv_motivo') or '').strip()
    if motivo not in dict(A.MOTIVOS):
        raise Invalido('Escolha o motivo.')
    outro = ' '.join((dados.get('adv_motivo_outro') or '').split())[:255]
    if motivo == A.OUTRO and not outro:
        raise Invalido('Descreva o motivo (opção "Outro").')
    adv.colaborador = colaborador
    adv.colaborador_nome = (colaborador.get_full_name() or colaborador.email)[:200]
    adv.loja_informada = (colaborador.sector.name if colaborador.sector_id else '')[:200]
    adv.motivo = motivo
    adv.motivo_outro = outro if motivo == A.OUTRO else ''
    adv.data_prevista = _data_iso(dados.get('adv_data_prevista'))
    adv.data_ocorrencia = _data_iso(dados.get('adv_data_ocorrencia'))
    adv.verbal_anterior = dados.get('adv_verbal_anterior') in ('1', 'on', 'true', 'sim')
    adv.verbal_data = _data_iso(dados.get('adv_verbal_data')) if adv.verbal_anterior else None
    adv.verbal_obs = (dados.get('adv_verbal_obs') or '').strip()[:255] if adv.verbal_anterior else ''
    if 'adv_relato' in dados:
        adv.relato = (dados.get('adv_relato') or '').strip()[:5000]
    return adv


def registrar_do_formulario(ticket, dados, usuario):
    """Chamado aberto com o bloco "Dados da advertência" preenchido. Nunca derruba a abertura."""
    medida = (dados.get('adv_medida') or '').strip()
    if not medida:
        return None
    from tickets.models import Ticket
    if medida == 'SUSPENSAO':
        # Não é advertência: marca no texto para o módulo não trazer este chamado.
        A.objects.filter(ticket=ticket, origem='CHAMADO').delete()
        Ticket.objects.filter(pk=ticket.pk).update(
            description=f'<p><b>{escape(MARCA_SUSPENSAO)}</b></p>' + (ticket.description or ''))
        return None
    adv = A.objects.filter(ticket=ticket).first() or A(ticket=ticket, origem='CHAMADO')
    nova = adv.pk is None
    antes = foto(adv)
    try:
        preencher(adv, dados)
    except Invalido:
        # Sem os campos, a advertência fica com o que der para ler do texto (como as antigas).
        return importar_chamado(ticket, forcar=True) if not adv.pk else adv
    adv.solicitante = usuario
    adv.solicitada_em = ticket.created_at or timezone.now()
    adv.save()
    if nova:
        registrar(adv, usuario, E.CRIADA, f'Aberta pelo formulário do chamado #{ticket.pk}.')
    else:
        registrar(adv, usuario, E.EDITADA, f'Dados preenchidos no formulário do chamado #{ticket.pk}.',
                  diferencas(adv, antes))
    novo_texto = resumo_html(adv) + (ticket.description or '')
    campos = {'description': novo_texto}
    if not ticket.store_location and adv.loja:
        campos['store_location'] = adv.loja[:200]
    Ticket.objects.filter(pk=ticket.pk).update(**campos)
    ticket.description = novo_texto
    atualizar_pelos_anexos(adv)
    return adv


def abrir_chamado(adv, usuario):
    """Advertência lançada no módulo com "abrir chamado para o DP": o chamado nasce ligado a ela."""
    from tickets.models import Category, Ticket, TicketLog
    categoria = (Category.objects.select_related('sector').filter(pk__in=categorias_disciplinares(), is_active=True)
                 .order_by('id').first())
    if categoria is None:
        raise Invalido('A categoria "Relações Trabalhistas - Aplicação de Medidas Disciplinares" não existe mais.')
    ticket = Ticket(title=f'Advertência — {adv.nome}'[:200], description=resumo_html(adv), sector=categoria.sector,
                    category=categoria, created_by=usuario, store_location=(adv.loja or '')[:200] or None,
                    solution_time_hours=categoria.default_solution_time_hours or 24,
                    requires_approval=categoria.requires_approval)
    ticket._advertencia_pronta = True  # o sinal não cria outra
    ticket.save()
    TicketLog.objects.create(ticket=ticket, user=usuario, new_status='ABERTO',
                             observation='Chamado criado pelo módulo de Advertências')
    adv.ticket = ticket
    return ticket


def anexar(adv, arquivo, tipo, usuario):
    """Documento para assinatura (tipo='documento') ou assinado (tipo='assinado').

    Com chamado, o arquivo vira anexo dele (e um comentário avisa quem acompanha);
    sem chamado, fica guardado na própria advertência.
    """
    from tickets.models import TicketAttachment, TicketComment
    if adv.status == A.CANCELADA:
        raise Invalido('Esta advertência está cancelada: reative antes de anexar.')
    if adv.ticket_id:
        anexo = TicketAttachment(ticket=adv.ticket, file=arquivo, original_filename=arquivo.name[:255],
                                 file_size=arquivo.size, content_type=getattr(arquivo, 'content_type', '') or '',
                                 uploaded_by=usuario)
        anexo._advertencia_manual = True
        anexo.save()
        if tipo == 'documento':
            adv.documento_anexo = anexo
            texto = 'Documento da advertência para assinatura anexado pelo módulo de Advertências.'
        else:
            adv.assinado_anexo = anexo
            texto = 'Advertência assinada anexada pelo módulo de Advertências.'
        TicketComment.objects.create(ticket=adv.ticket, user=usuario, comment=texto)
    elif tipo == 'documento':
        adv.documento_arquivo = arquivo
    else:
        adv.assinado_arquivo = arquivo
    status_antes = adv.status
    _avancar_status(adv)
    adv.save()
    rotulo = 'Documento para assinatura' if tipo == 'documento' else 'Documento assinado'
    alteracoes = ([{'campo': 'Status', 'antes': dict(A.STATUS).get(status_antes, status_antes),
                    'depois': adv.get_status_display()}] if adv.status != status_antes else [])
    registrar(adv, usuario, E.ANEXO, f'{rotulo} anexado pelo módulo: {getattr(arquivo, "name", "")}'
              + (f' (vai também para o chamado #{adv.ticket_id})' if adv.ticket_id else ''), alteracoes)
    return adv


# ---------------------------------------------------------------------------
# Importar a planilha modelo (10/12/2026)
# ---------------------------------------------------------------------------
# Pedido: "Permita importar as advertencias da planilha modelo". A planilha é a que o DP mantinha antes do módulo
# (aba "Advertências"): GESTOR QUE APLICOU, EM QUEM, LOJA / FILIAL, QUANDO, MOTIVO, TIPO, SITUAÇÃO, REINCIDENTE?,
# OBSERVAÇÕES. A reincidência não é lida: o portal calcula pelo histórico.
COLUNAS = {
    'gestor': ('gestor que aplicou', 'quem aplicou', 'gestor'),
    'colaborador': ('em quem', 'colaborador', 'nome'),
    'loja': ('loja / filial', 'loja', 'filial'),
    'quando': ('quando', 'data'),
    'motivo': ('motivo',),
    'tipo': ('tipo',),
    'situacao': ('situacao', 'status'),
    'observacoes': ('observacoes', 'observacao', 'relato'),
}
SITUACOES = {'assinada': A.ASSINADA, 'emitida': A.DOCUMENTO_ENVIADO, 'enviada': A.DOCUMENTO_ENVIADO,
             'documento enviado': A.DOCUMENTO_ENVIADO, 'cancelada': A.CANCELADA, 'solicitada': A.SOLICITADA}


class PlanilhaInvalida(Exception):
    pass


def _cabecalho(valor):
    return ' '.join(sem_acento(str(valor or '')).lower().replace('?', ' ').split())


def _data_planilha(valor):
    from datetime import datetime
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or '').strip()
    m = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{2,4})', texto)
    if m:
        return _data(texto)
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})(?:[ T].*)?', texto)
    if m:
        try:
            return date(*map(int, m.groups()))
        except ValueError:
            return None
    return None


def _tipo_planilha(valor):
    t = sem_acento(str(valor or '')).lower()
    if 'susp' in t:
        return A.SUSPENSAO
    if 'verbal' in t:
        return A.VERBAL
    return A.ESCRITA


def _motivo_planilha(motivo, observacoes):
    texto = ' '.join(str(motivo or '').split())
    if sem_acento(texto).lower() in ('outros', 'outro', ''):
        return A.OUTRO, (' '.join(str(observacoes or '').split()) or 'Outro')[:255]
    codigo, outro = motivo_do_texto(texto)
    return codigo, (outro if codigo == A.OUTRO else '')


def _chave_repetida(colaborador_id, nome, data, motivo, motivo_outro):
    pessoa = ('u', colaborador_id) if colaborador_id else ('n', normalizar_nome(nome))
    return (pessoa, data.isoformat() if data else '', motivo, sem_acento(motivo_outro or '').lower())


def ler_planilha(arquivo):
    """Linhas da planilha prontas para a prévia: [{linha, colaborador_id, colaborador_nome, gestor_id, gestor_nome,
    loja, quando (iso), motivo, motivo_outro, tipo, status, observacoes, erro, repetida, marcada}]."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(arquivo, data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001 — qualquer arquivo que não abre é "não é a planilha"
        raise PlanilhaInvalida('Não consegui abrir o arquivo como planilha do Excel (.xlsx).') from exc
    aba = next((ws for ws in wb.worksheets if 'advert' in sem_acento(ws.title).lower()), wb.worksheets[0])
    linhas_brutas = aba.iter_rows(values_only=True)
    cab = [_cabecalho(c) for c in (next(linhas_brutas, None) or [])]
    indice = {}
    for chave, nomes in COLUNAS.items():
        for i, c in enumerate(cab):
            if c in nomes and chave not in indice:
                indice[chave] = i
    if 'colaborador' not in indice or 'quando' not in indice:
        raise PlanilhaInvalida('A planilha precisa das colunas "EM QUEM" e "QUANDO" (use a planilha modelo).')

    def campo(r, chave):
        i = indice.get(chave)
        return r[i] if i is not None and i < len(r) else None

    existentes = set()
    for a in A.objects.exclude(status=A.CANCELADA).only('colaborador_id', 'colaborador_nome', 'data_prevista',
                                                        'motivo', 'motivo_outro'):
        existentes.add(_chave_repetida(a.colaborador_id, a.colaborador_nome, a.data_prevista, a.motivo,
                                       a.motivo_outro))
    saida, vistas = [], set()
    for n, r in enumerate(linhas_brutas, start=2):
        nome = ' '.join(str(campo(r, 'colaborador') or '').split())
        if not nome and not campo(r, 'quando') and not campo(r, 'motivo'):
            continue
        quando = _data_planilha(campo(r, 'quando'))
        colaborador = achar_colaborador(nome) if nome else None
        gestor_nome = ' '.join(str(campo(r, 'gestor') or '').split())
        gestor = achar_colaborador(gestor_nome) if gestor_nome else None
        motivo, motivo_outro = _motivo_planilha(campo(r, 'motivo'), campo(r, 'observacoes'))
        erro = ''
        if not nome:
            erro = 'Sem o nome de quem recebeu.'
        elif not quando:
            erro = 'Data (QUANDO) inválida.'
        chave = _chave_repetida(colaborador.pk if colaborador else None, nome, quando, motivo, motivo_outro)
        repetida = chave in existentes or chave in vistas
        vistas.add(chave)
        saida.append({
            'linha': n, 'colaborador_id': colaborador.pk if colaborador else None,
            'colaborador_nome': nome[:200], 'cadastro_nome': colaborador.get_full_name() if colaborador else '',
            'gestor_id': gestor.pk if gestor else None, 'gestor_nome': gestor_nome[:200],
            'loja': ' '.join(str(campo(r, 'loja') or '').split())[:200],
            'quando': quando.isoformat() if quando else '', 'quando_br': f'{quando:%d/%m/%Y}' if quando else '',
            'motivo': motivo, 'motivo_outro': motivo_outro,
            'motivo_texto': motivo_outro if motivo == A.OUTRO else dict(A.MOTIVOS)[motivo],
            'tipo': _tipo_planilha(campo(r, 'tipo')),
            'status': SITUACOES.get(sem_acento(str(campo(r, 'situacao') or '')).lower().strip(), A.SOLICITADA),
            'observacoes': ' '.join(str(campo(r, 'observacoes') or '').split())[:5000],
            'erro': erro, 'repetida': repetida, 'marcada': not erro and not repetida,
        })
    wb.close()
    return saida


@transaction.atomic
def importar_linhas(linhas, usuario):
    """Cria as advertências das ``linhas`` (já lidas por ``ler_planilha``). Repetida ou com erro não entra."""
    from datetime import datetime, time as _time

    from users.models import User
    existentes = {_chave_repetida(a.colaborador_id, a.colaborador_nome, a.data_prevista, a.motivo, a.motivo_outro)
                  for a in A.objects.exclude(status=A.CANCELADA).only(
                      'colaborador_id', 'colaborador_nome', 'data_prevista', 'motivo', 'motivo_outro')}
    criadas = 0
    for l in linhas:
        if l.get('erro') or not l.get('quando'):
            continue
        quando = date.fromisoformat(l['quando'])
        chave = _chave_repetida(l.get('colaborador_id'), l['colaborador_nome'], quando, l['motivo'],
                                l['motivo_outro'])
        if chave in existentes:
            continue
        existentes.add(chave)
        colaborador = User.objects.select_related('sector').filter(pk=l.get('colaborador_id')).first() \
            if l.get('colaborador_id') else None
        adv = A(origem='PLANILHA', colaborador=colaborador,
                colaborador_nome=((colaborador.get_full_name() if colaborador else '') or l['colaborador_nome'])[:200],
                loja_informada=l.get('loja', '')[:200], motivo=l['motivo'], motivo_outro=l['motivo_outro'],
                relato=l.get('observacoes', ''), data_prevista=quando, data_ocorrencia=None, tipo=l['tipo'],
                status=l['status'], solicitante_id=l.get('gestor_id'), solicitante_nome=l.get('gestor_nome', ''),
                solicitada_em=timezone.make_aware(datetime.combine(quando, _time(12))), criado_por=usuario)
        if adv.status == A.CANCELADA:
            adv.cancelada_por, adv.cancelada_em = usuario, timezone.now()
            adv.motivo_cancelamento = 'Cancelada na planilha importada.'
        adv.save()
        registrar(adv, usuario, E.CRIADA, f'Importada da planilha (linha {l["linha"]}).')
        criadas += 1
    return criadas
