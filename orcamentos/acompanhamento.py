"""Acompanhamento das negociações (09/12/2026): do orçamento enviado até a venda.

Cada orçamento (``vendas.Orcamento``) tem um status de acompanhamento, a data de
retorno ao cliente e um histórico (quem mudou o quê e quando). O registro
(``AcompanhamentoOrcamento``) nasce na primeira gravação; antes disso o orçamento
conta como "Orçamento enviado" — assim os orçamentos de antes do módulo e os que
saírem por outro caminho entram sem migração de dados.

Quem vê (e mexe):
- o consultor: os orçamentos que ele mesmo fez na loja onde está lotado (``user.sector``);
- o gestor: os da equipe — as lojas do ``GestorOrcamentos`` (nenhuma marcada = todas)
  e, para o gerente da loja (cargo com "Gerente" ou grupo GERENTES / "GERENTE / ADM"),
  a loja dele;
- o SUPERADMIN: todos.
"""
import unicodedata
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from vendas.models import Orcamento

from .models import AcompanhamentoOrcamento as Acomp
from .models import EventoAcompanhamento
from .permissoes import e_loja, e_superadmin, lojas_geridas, pode_gerir, todas_as_lojas

LIMITE_OBSERVACAO = 1000
PERIODO_PADRAO = 90          # dias para trás quando a tela abre
# Mesmos grupos que o portal usa para "gerente da loja" (comissão, contestação, quadro de HC).
GRUPOS_DE_GERENTE = ('GERENTES', 'GERENTE / ADM')
# "Orçamento" que não saiu (envio antigo pelo número do portal que falhou) não é negociação.
FORA = ('FALHA',)


class ErroAcompanhamento(Exception):
    pass


def _norm(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).upper().split())


# ── Quem vê o quê ───────────────────────────────────────────────────────────
def e_gerente_da_loja(user):
    if not (user and getattr(user, 'is_authenticated', False) and e_loja(user.sector)):
        return False
    if 'GERENTE' in _norm(user.job_title):
        return True
    nomes = Q()
    for n in GRUPOS_DE_GERENTE:
        nomes |= Q(name__iexact=n)
    return user.communication_groups.filter(nomes).exists()


def lojas_da_equipe(user):
    """Ids das lojas que a pessoa acompanha como gestor (None = todas, SUPERADMIN)."""
    if e_superadmin(user):
        return None
    if not hasattr(user, '_orc_lojas_equipe'):
        ids = {l.id for l in lojas_geridas(user)} if pode_gerir(user) else set()
        if e_gerente_da_loja(user):
            ids.add(user.sector_id)
        user._orc_lojas_equipe = ids
    return user._orc_lojas_equipe


def e_gestor(user):
    return lojas_da_equipe(user) is None or bool(lojas_da_equipe(user))


def visiveis(user):
    """Os orçamentos que a pessoa acompanha."""
    qs = Orcamento.objects.exclude(status__in=FORA)
    if e_superadmin(user):
        return qs
    proprios = Q(vendedor=user, loja_id=user.sector_id) if user.sector_id else Q(vendedor=user, loja__isnull=True)
    ids = lojas_da_equipe(user)
    return qs.filter(proprios | Q(loja_id__in=ids)) if ids else qs.filter(proprios)


def lojas_do_filtro(user):
    """As lojas que aparecem no filtro (só para quem acompanha equipe)."""
    ids = lojas_da_equipe(user)
    if ids is None:
        return todas_as_lojas()
    if not ids:
        return []
    return [l for l in todas_as_lojas() if l.id in ids]


# ── Lista ───────────────────────────────────────────────────────────────────
def anotar(qs, hoje=None):
    """Status (com o padrão), retorno e a ordem: pendentes antes, retorno de hoje/atrasado no topo."""
    hoje = hoje or timezone.localdate()
    qs = qs.annotate(
        acomp_status=Coalesce('acompanhamento__status', Value(Acomp.ENVIADO)),
        acomp_retorno=F('acompanhamento__retorno_em'),
    )
    return qs.annotate(
        acomp_concluido=Case(When(acomp_status__in=Acomp.CONCLUIDOS, then=Value(1)), default=Value(0),
                             output_field=IntegerField()),
        acomp_urgencia=Case(When(acomp_retorno__lte=hoje, then=Value(0)),
                            When(acomp_retorno__isnull=False, then=Value(1)), default=Value(2),
                            output_field=IntegerField()),
    )


def ordenar(qs):
    return qs.order_by('acomp_concluido', 'acomp_urgencia', F('acomp_retorno').asc(nulls_last=True),
                       '-criado_em', '-id')


def ler_filtros(get, hoje=None):
    hoje = hoje or timezone.localdate()

    def data(campo):
        try:
            return date.fromisoformat(get.get(campo) or '')
        except ValueError:
            return None
    de, ate = data('de'), data('ate')
    if 'de' not in get and 'ate' not in get:
        de, ate = hoje - timedelta(days=PERIODO_PADRAO - 1), hoje
    if de and ate and de > ate:
        de, ate = ate, de
    status = get.get('status') or 'pendentes'
    if status not in dict(Acomp.STATUS) and status not in ('pendentes', 'retorno', 'todos'):
        status = 'pendentes'
    pilar = get.get('pilar') or ''
    if pilar not in dict(Orcamento.PILARES):
        pilar = ''
    return {'de': de, 'ate': ate, 'status': status, 'pilar': pilar,
            'loja': (get.get('loja') or '') if (get.get('loja') or '').isdigit() else '',
            'consultor': (get.get('consultor') or '') if (get.get('consultor') or '').isdigit() else '',
            'q': (get.get('q') or '').strip()[:100]}


def filtrar_base(qs, f):
    """Período, pilar, loja, consultor e busca (tudo menos o status: os números do topo usam isto)."""
    if f['de']:
        qs = qs.filter(criado_em__gte=timezone.make_aware(datetime.combine(f['de'], time.min)))
    if f['ate']:
        qs = qs.filter(criado_em__lt=timezone.make_aware(datetime.combine(f['ate'] + timedelta(days=1), time.min)))
    if f['pilar']:
        qs = qs.filter(pilar=f['pilar'])
    if f['loja']:
        qs = qs.filter(loja_id=int(f['loja']))
    if f['consultor']:
        qs = qs.filter(vendedor_id=int(f['consultor']))
    if f['q']:
        digitos = ''.join(c for c in f['q'] if c.isdigit())
        filtro = Q(cliente_nome__icontains=f['q'])
        qs = qs.filter(filtro | Q(numero__contains=digitos) if digitos else filtro)
    return qs


def filtrar_status(qs, status, hoje=None):
    hoje = hoje or timezone.localdate()
    if status == 'pendentes':
        return qs.exclude(acomp_status__in=Acomp.CONCLUIDOS)
    if status == 'retorno':
        return qs.exclude(acomp_status__in=Acomp.CONCLUIDOS).filter(acomp_retorno__lte=hoje)
    if status in dict(Acomp.STATUS):
        return qs.filter(acomp_status=status)
    return qs


def resumo(qs, hoje=None):
    """Os números do topo, num select só (qs já anotado e filtrado, sem o status)."""
    hoje = hoje or timezone.localdate()
    pend = ~Q(acomp_status__in=Acomp.CONCLUIDOS)
    r = qs.order_by().aggregate(
        total=Count('id'),
        pendentes=Count('id', filter=pend),
        atrasados=Count('id', filter=pend & Q(acomp_retorno__lt=hoje)),
        hoje=Count('id', filter=pend & Q(acomp_retorno=hoje)),
        vendas=Count('id', filter=Q(acomp_status=Acomp.VENDA)),
        perdidas=Count('id', filter=Q(acomp_status=Acomp.NAO_VENDA)),
        **{f's_{v}': Count('id', filter=Q(acomp_status=v)) for v, _ in Acomp.STATUS},
    )
    concluidos = r['vendas'] + r['perdidas']
    r['conversao'] = round(r['vendas'] * 100 / concluidos) if concluidos else None
    r['por_status'] = {v: r[f's_{v}'] for v, _ in Acomp.STATUS}
    return r


def montar_itens(pagina, hoje=None):
    """Junta o acompanhamento e o histórico de cada orçamento da página (2 consultas)."""
    hoje = hoje or timezone.localdate()
    itens = list(pagina)
    acomps = {a.orcamento_id: a for a in Acomp.objects.filter(orcamento_id__in=[o.id for o in itens])}
    eventos = {}
    for ev in (EventoAcompanhamento.objects.filter(acompanhamento_id__in=[a.id for a in acomps.values()])
               .order_by('-criado_em', '-id')):
        eventos.setdefault(ev.acompanhamento_id, []).append(ev)
    rotulos = dict(Acomp.STATUS)
    for o in itens:
        a = acomps.get(o.id)
        o.acomp = a
        o.acomp_rotulo = rotulos.get(o.acomp_status, o.acomp_status)
        o.eventos = eventos.get(a.id, []) if a else []
        o.retorno_situacao = situacao_retorno(o.acomp_retorno, o.acomp_status, hoje)
    return itens


def situacao_retorno(retorno, status, hoje):
    if not retorno or status in Acomp.CONCLUIDOS:
        return ''
    if retorno < hoje:
        return 'atrasado'
    return 'hoje' if retorno == hoje else 'futuro'


# ── Gravar ──────────────────────────────────────────────────────────────────
def obter(orcamento):
    """O acompanhamento do orçamento (sem gravar: o padrão é "Orçamento enviado")."""
    try:
        return orcamento.acompanhamento
    except Acomp.DoesNotExist:
        return Acomp(orcamento=orcamento)


def atualizar(orcamento, user, status=None, retorno=None, observacao='', mexer_retorno=False, hoje=None):
    """Grava status, retorno e observação e deixa um evento no histórico. Devolve (acompanhamento, evento|None).

    - ``retorno``: a data nova (``None`` com ``mexer_retorno`` = tirar a data);
    - concluir (venda realizada ou não) tira a data de retorno;
    - "Venda não realizada" pede o motivo na observação;
    - marcar data de retorno no passado não vale (a data atrasada que já estava fica).
    """
    hoje = hoje or timezone.localdate()
    observacao = (observacao or '').strip()
    if len(observacao) > LIMITE_OBSERVACAO:
        raise ErroAcompanhamento(f'A observação passa de {LIMITE_OBSERVACAO} caracteres.')
    if status is not None and status not in dict(Acomp.STATUS):
        raise ErroAcompanhamento('Status inválido.')
    with transaction.atomic():
        Acomp.objects.get_or_create(orcamento=orcamento)
        a = Acomp.objects.select_for_update(of=('self',)).get(orcamento=orcamento)
        status_novo = status or a.status
        retorno_novo = retorno if mexer_retorno else a.retorno_em
        if retorno_novo is not None and retorno_novo != a.retorno_em and retorno_novo < hoje:
            # A data que já passou (retorno atrasado) pode continuar lá; o que não vale é marcar no passado.
            raise ErroAcompanhamento('A data de retorno não pode ficar no passado.')
        if status_novo in Acomp.CONCLUIDOS:
            retorno_novo = None
        if status_novo == Acomp.NAO_VENDA and a.status != Acomp.NAO_VENDA and not observacao:
            raise ErroAcompanhamento('Conte na observação por que a venda não saiu.')
        mudou_status = status_novo != a.status
        mudou_retorno = retorno_novo != a.retorno_em
        if not (mudou_status or mudou_retorno or observacao):
            return a, None
        ev = EventoAcompanhamento(acompanhamento=a, observacao=observacao, autor=user,
                                  autor_nome=((user.get_full_name() or user.get_username()) if user else '')[:200])
        if mudou_status:
            ev.status_de, ev.status_para = a.status, status_novo
            a.status = status_novo
            a.concluido_em = timezone.now() if status_novo in Acomp.CONCLUIDOS else None
        if mudou_retorno:
            ev.mudou_retorno, ev.retorno_de, ev.retorno_para = True, a.retorno_em, retorno_novo
            a.retorno_em = retorno_novo
        if observacao:
            a.ultima_observacao = observacao[:300]
        a.atualizado_por = user
        a.save()
        ev.save()
    return a, ev


def ler_data(texto):
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        raise ErroAcompanhamento('Data de retorno inválida.')

