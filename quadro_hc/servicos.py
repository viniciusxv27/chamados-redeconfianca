"""Regras do Quadro de HC: montar o quadro, simular, aplicar, agendar e lembrar."""
from __future__ import annotations

import logging
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone

from users.models import Sector, User, UserChangeLog

from .dias_uteis import dias_uteis_do_mes, dias_uteis_entre
from . import miniatura
from .models import AjusteHC, Carteira, FotoQuadroHC, HCPrevisto, MetaProporcional, MovimentacaoHC, ObservacaoHC, VagaHC

logger = logging.getLogger(__name__)

# Janela de experiência: 45 e 90 dias contando o 1º dia (igual à planilha do quadro).
EXPERIENCIA_1, EXPERIENCIA_2 = 44, 89
LEMBRETE_DIAS_ANTES = 2
CAMPOS_HISTORICO = ('sector', 'job_title', 'first_name', 'last_name', 'demission_date', 'is_active')


def e_superadmin(user) -> bool:
    return bool(user and user.is_authenticated
                and (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'))


def _papel_liberado(user):
    """'GERENCIAR', 'VER' ou None, guardado no usuário: o menu pergunta em toda página."""
    if not (user and user.is_authenticated):
        return None
    if not hasattr(user, '_quadro_hc_papel'):
        from .models import AcessoQuadroHC
        try:
            user._quadro_hc_papel = AcessoQuadroHC.objects.filter(user=user).values_list('papel', flat=True).first()
        except DatabaseError:  # servidor que ainda não rodou o migrate
            user._quadro_hc_papel = None
    return user._quadro_hc_papel


def pode_acessar(user) -> bool:
    return e_superadmin(user) or _papel_liberado(user) is not None


def pode_gerenciar(user) -> bool:
    return e_superadmin(user) or _papel_liberado(user) == 'GERENCIAR'


def _norm(texto) -> str:
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).upper().split())


# ---------------------------------------------------------------------------
# Cargos
# ---------------------------------------------------------------------------
# (ordem, grupo) — a ordem da planilha do quadro: gerente, operacional, adm,
# recepção, consultor pleno, consultor; o resto vem depois.
def grupo_do_cargo(cargo) -> tuple[int, str]:
    n = _norm(cargo)
    if not n:
        return 9, 'Sem cargo'
    if 'GERENTE' in n and 'OPERACIONAL' in n:
        return 2, 'Gerente operacional'
    if 'GERENTE' in n:
        return 1, 'Gerente'
    if 'COORDENADOR' in n or 'SUPERVISOR' in n:
        return 0, 'Coordenação'
    if 'ADMINISTRATIV' in n or n == 'ADM' or 'BKO' in n:
        return 3, 'Administrativo'
    if 'RECEPCION' in n:
        return 4, 'Recepção'
    if 'CONSULTOR' in n and (' PL' in f' {n}' or 'PLENO' in n or 'SENIOR' in n or n.endswith(' PL')):
        return 5, 'Consultor pleno'
    if 'CONSULTOR' in n:
        return 6, 'Consultor'
    if 'SNIPER' in n or 'ITINERANTE' in n:
        return 7, 'Sniper / itinerante'
    return 8, 'Outros'


def cargos_disponiveis() -> list[str]:
    """Os cargos que existem no cadastro (e nas vagas), sem repetir por espaço ou caixa."""
    vistos = {}
    fontes = list(User.objects.filter(is_active=True).exclude(job_title='').values_list('job_title', flat=True))
    fontes += list(VagaHC.objects.filter(fechada_em__isnull=True).values_list('cargo', flat=True))
    for c in fontes:
        limpo = ' '.join(str(c).split())
        if limpo:
            vistos.setdefault(_norm(limpo), limpo)
    return sorted(vistos.values(), key=lambda c: (grupo_do_cargo(c)[0], _norm(c)))


# ---------------------------------------------------------------------------
# Quem está no quadro
# ---------------------------------------------------------------------------
# Grupos de comunicação que o portal usa para "gerente da loja" (o mesmo GERENTES
# de comissão, contestação e caixa; "Gerente / ADM" é o das lojas com gerente-adm).
GRUPOS_DE_GERENTE = ('GERENTES', 'GERENTE / ADM')
STATUS_TRABALHANDO = (User.STATUS_ATIVO, User.STATUS_AFASTADO, User.STATUS_FERIAS)


def ativos(hoje=None):
    """Quem está no quadro: login ativo e não desligado.

    Desligado é quem tem demissão até hoje **e** status que não é de quem
    trabalha. Em 20/10/2026 eram 20 pessoas com login ativo, status ATIVO,
    entrando no portal na semana — e demissão antiga no cadastro (quase todas
    01/11/2024, algumas antes da própria admissão). O quadro as escondia, 7
    delas gerentes: daí as lojas "sem gerente". Agora elas aparecem, marcadas
    para conferir a demissão.
    """
    hoje = hoje or timezone.localdate()
    return (User.objects.filter(is_active=True)
            .filter(Q(demission_date__isnull=True) | Q(demission_date__gt=hoje)
                    | Q(status__in=STATUS_TRABALHANDO)))


def ids_gerentes_por_grupo(so_ativos=True) -> set:
    nomes = Q()
    for n in GRUPOS_DE_GERENTE:
        nomes |= Q(communication_groups__name__iexact=n)
    qs = User.objects.filter(is_active=True) if so_ativos else User.objects.all()
    return set(qs.filter(nomes).values_list('id', flat=True))


def funcao_da_pessoa(u, ajuste=None, gerentes=frozenset()) -> tuple[int, str, str]:
    """(ordem, grupo, de onde veio): o ajuste manual manda; depois o grupo GERENTES na loja; depois o cargo."""
    if ajuste is not None and ajuste.funcao:
        return _ORDEM_POR_GRUPO.get(ajuste.funcao, 8), ajuste.funcao, 'manual'
    ordem, grupo = grupo_do_cargo(u.job_title)
    if u.id in gerentes and ordem not in (1, 2) and u.sector_id and e_loja(u.sector):
        # Está no grupo de gerentes e lotado numa loja: é o gerente dela, seja qual for o cargo escrito.
        return 1, 'Gerente', 'grupo'
    return ordem, grupo, 'cargo'


def _login(valor) -> str:
    """O login veio de planilha como número: "81079439.0" vira "81079439"."""
    texto = str(valor or '').strip()
    if texto.endswith('.0') and texto[:-2].isdigit():
        return texto[:-2]
    return texto


def e_loja(setor) -> bool:
    return bool(setor.adabas) or _norm(setor.name).startswith('LOJA')


def nome_completo(u) -> str:
    return (u.get_full_name() or u.username or '').strip()


def _quem(u) -> str:
    return nome_completo(u) if u else 'sistema'


def historico_por_pessoa(ids, limite=6) -> dict:
    """{user_id: [frases do mais novo para o mais velho]} — movimentações do quadro e alterações do cadastro."""
    eventos = defaultdict(list)
    for m in (MovimentacaoHC.objects.filter(colaborador_id__in=ids, situacao=MovimentacaoHC.APLICADA)
              .select_related('aplicado_por', 'setor_origem', 'novo_setor').order_by('-aplicado_em')):
        eventos[m.colaborador_id].append((m.aplicado_em, f'{m.resumo} — por {_quem(m.aplicado_por)}', 'quadro'))
    rotulos = {'sector': 'Loja', 'job_title': 'Cargo', 'first_name': 'Nome', 'last_name': 'Sobrenome',
               'demission_date': 'Demissão', 'is_active': 'Login ativo'}
    for log in (UserChangeLog.objects.filter(target_id__in=ids, field__in=CAMPOS_HISTORICO)
                .select_related('changed_by').order_by('-created_at')):
        frase = f'{rotulos.get(log.field, log.field_label)}: {log.old_value} → {log.new_value} — por {_quem(log.changed_by)}'
        eventos[log.target_id].append((log.created_at, frase, 'cadastro'))
    saida = {}
    for uid, lista in eventos.items():
        lista.sort(key=lambda e: e[0], reverse=True)
        # A movimentação do quadro também gera linhas no cadastro (mesmo instante): fica só a do quadro.
        filtrada, instantes_quadro = [], [e[0] for e in lista if e[2] == 'quadro']
        for quando, frase, origem in lista:
            if origem == 'cadastro' and any(abs((quando - q).total_seconds()) < 5 for q in instantes_quadro):
                continue
            filtrada.append({'quando': timezone.localtime(quando).strftime('%d/%m/%Y %H:%M'), 'frase': frase,
                             'origem': origem})
        saida[uid] = filtrada[:limite]
    return saida


def _pessoa(u, obs, hist, agendadas, hoje, ajuste=None, gerentes=frozenset(), metas=None):
    adm = u.admission_date
    exp1 = adm + timedelta(days=EXPERIENCIA_1) if adm else None
    exp2 = adm + timedelta(days=EXPERIENCIA_2) if adm else None

    def alerta(d):
        if not d:
            return ''
        if hoje <= d <= hoje + timedelta(days=7):
            return 'proxima'
        return 'passou' if d < hoje else ''
    ordem, grupo, origem_funcao = funcao_da_pessoa(u, ajuste, gerentes)
    # Ativo (ou afastado/férias) com demissão antiga no cadastro saiu e voltou: a demissão velha não aparece
    # (01/12/2026, pedido: "pode tirar a informação de demitido, sempre no caso de estiver ativo").
    demissao_antiga = bool(u.demission_date and u.demission_date <= hoje and u.status not in STATUS_TRABALHANDO)
    return {
        'id': u.id, 'nome': nome_completo(u), 'cargo': ' '.join((u.job_title or '').split()), 'grupo': grupo,
        'ordem': ordem, 'cidade': ' - '.join(x for x in (u.neighborhood, u.city) if x), 'login': _login(u.login_code),
        'nascimento': u.birth_date, 'contratacao': adm, 'exp1': exp1, 'exp2': exp2,
        'exp1_alerta': alerta(exp1), 'exp2_alerta': alerta(exp2), 'telefone': u.phone,
        'observacao': obs.get(u.id, ''), 'historico': hist.get(u.id, []), 'agendadas': agendadas.get(u.id, []),
        'sai_em': u.demission_date if u.demission_date and u.demission_date > hoje else None, 'demissao_antiga': u.demission_date if demissao_antiga else None,
        'origem_funcao': origem_funcao, 'cargo_grupo': grupo_do_cargo(u.job_title)[1],
        'ajuste': ({'funcao': ajuste.funcao, 'setor': ajuste.setor_id, 'setor_nome': ajuste.setor.name if ajuste.setor else '',
                    'situacao': ajuste.situacao, 'motivo': ajuste.motivo, 'afastamento': ajuste.afastamento,
                    'afastamento_nome': ajuste.get_afastamento_display() if ajuste.afastamento else ''}
                   if ajuste else None),
        'afastado': bool(ajuste and ajuste.afastamento),
        'status': u.get_status_display() if u.status != User.STATUS_ATIVO else '',
        'novo': bool(adm and adm >= hoje - timedelta(days=30)),
        'setor_id': (ajuste.setor_id if ajuste and ajuste.setor_id else u.sector_id), 'setor_cadastro': u.sector_id,
        'iniciais': ''.join(x[:1] for x in nome_completo(u).split()[:2]).upper() or '?', 'foto': miniatura.url(u),
        # Consultor tem o select "Meta" (100/80/60%, Proporcional por dias úteis ou Sem meta) usado ao dividir
        # a meta da loja no Gerenciamento de metas.
        'e_consultor': grupo in GRUPOS_CONSULTOR,
        **dados_da_meta((metas or {}).get(u.id)),
    }


def _numero(valor):
    """Decimal → int quando inteiro (100), senão float com 1 casa (46,2)."""
    valor = Decimal(valor)
    return int(valor) if valor == valor.to_integral_value() else float(round(valor, 1))


def dados_da_meta(mp) -> dict:
    """Campos da meta do consultor para a tela (``mp`` = MetaProporcional ou None = meta cheia)."""
    if mp is None:
        return {'meta_pct': MetaProporcional.CHEIA, 'meta_escolha': '100', 'meta_rotulo': 'Meta de 100%',
                'meta_du': None, 'meta_du_mes': None}
    escolha = mp.modo or str(mp.percentual)
    return {'meta_pct': _numero(mp.fator), 'meta_escolha': escolha, 'meta_rotulo': mp.rotulo,
            'meta_du': mp.dias_uteis, 'meta_du_mes': mp.dias_uteis_mes}


def pessoas_do_quadro(hoje=None):
    """(pessoas, fora, ajustes): quem entra no quadro (ativos + incluídos à mão, menos os excluídos à mão)."""
    hoje = hoje or timezone.localdate()
    ajustes = {a.colaborador_id: a for a in AjusteHC.objects.select_related('setor')}
    incluir = [cid for cid, a in ajustes.items() if a.situacao == AjusteHC.INCLUIR]
    pessoas = list(User.objects.filter(Q(pk__in=ativos(hoje).values('pk')) | Q(pk__in=incluir))
                   .select_related('sector').order_by('first_name', 'last_name'))
    fora = [u for u in pessoas if getattr(ajustes.get(u.id), 'situacao', '') == AjusteHC.EXCLUIR]
    pessoas = [u for u in pessoas if u not in fora]
    return pessoas, fora, ajustes


# ---------------------------------------------------------------------------
# Meta proporcional do consultor (100%, 80% ou 60% da meta cheia)
# ---------------------------------------------------------------------------
GRUPOS_CONSULTOR = ('Consultor pleno', 'Consultor')


def metas_de_consultor(ids=None) -> dict:
    """{user_id: MetaProporcional} de quem tem a meta escolhida no quadro (quem não está aqui = 100%)."""
    qs = MetaProporcional.objects.all()
    if ids is not None:
        qs = qs.filter(colaborador_id__in=list(ids))
    try:
        with transaction.atomic():  # savepoint: servidor sem a tabela (migrate pendente) não derruba a página
            return {m.colaborador_id: m for m in qs}
    except DatabaseError:
        return {}


def percentuais_de_meta(ids=None) -> dict:
    """{user_id: quanto da meta cheia (Decimal 0–100)}: 80/60%, proporcional (DU ÷ DU do mês) ou 0 (sem meta)."""
    return {uid: m.fator for uid, m in metas_de_consultor(ids).items()}


def ids_por_funcao(funcoes, hoje=None) -> set:
    """Ids de quem o quadro mostra numa destas funções (mesma regra da tela: ativos, ajuste
    manual de função e de contar, gerente pelo grupo GERENTES). Usado pelo Progresso (24/11/2026)."""
    pessoas, _fora, ajustes = pessoas_do_quadro(hoje)
    gerentes = ids_gerentes_por_grupo()
    return {u.id for u in pessoas if funcao_da_pessoa(u, ajustes.get(u.id), gerentes)[1] in funcoes}


def consultores_por_setor(hoje=None) -> dict:
    """{setor_id: [consultores]} numa leitura só do quadro (ver ``consultores_da_loja``)."""
    hoje = hoje or timezone.localdate()
    pessoas, _fora, ajustes = pessoas_do_quadro(hoje)
    gerentes = ids_gerentes_por_grupo()
    por_setor = defaultdict(list)
    for u in pessoas:
        aj = ajustes.get(u.id)
        setor_id = aj.setor_id if aj and aj.setor_id else u.sector_id
        if setor_id and funcao_da_pessoa(u, aj, gerentes)[1] in GRUPOS_CONSULTOR:
            por_setor[setor_id].append(u)
    metas = metas_de_consultor([u.id for lista in por_setor.values() for u in lista])
    saida = {}
    for setor_id, lista in por_setor.items():
        lista.sort(key=lambda u: _norm(nome_completo(u)))
        saida[setor_id] = [{'user': u, 'nome': nome_completo(u),
                            'percentual': metas[u.id].fator if u.id in metas else Decimal(MetaProporcional.CHEIA),
                            'rotulo': metas[u.id].rotulo if u.id in metas else 'Meta de 100%'} for u in lista]
    return saida


def consultores_da_loja(setor, hoje=None) -> list[dict]:
    """Os consultores (consultor e consultor pleno) que o quadro mostra na loja, com o percentual de meta.

    Mesma regra do quadro: ativos (demissão antiga com status de quem trabalha
    conta), ajuste manual de função/loja/contar, gerente pelo grupo GERENTES
    não é consultor. "Sem meta" entra com 0 (a parte dele vai para quem tem meta cheia).
    """
    return consultores_por_setor(hoje).get(getattr(setor, 'pk', setor), [])


def quantidade_de_consultores_por_setor(hoje=None) -> dict:
    """{setor_id: quantos consultores o quadro mostra na loja} — a regra de ``consultores_da_loja``,
    numa leitura só do quadro (a tela de metas pergunta por todas as lojas de uma vez)."""
    hoje = hoje or timezone.localdate()
    pessoas, _fora, ajustes = pessoas_do_quadro(hoje)
    gerentes = ids_gerentes_por_grupo()
    contagem = {}
    for u in pessoas:
        aj = ajustes.get(u.id)
        setor_id = aj.setor_id if aj and aj.setor_id else u.sector_id
        if setor_id and funcao_da_pessoa(u, aj, gerentes)[1] in GRUPOS_CONSULTOR:
            contagem[setor_id] = contagem.get(setor_id, 0) + 1
    return contagem


def esta_no_quadro(pessoa, hoje=None) -> bool:
    return (ativos(hoje).filter(pk=pessoa.pk).exists()
            or AjusteHC.objects.filter(colaborador=pessoa, situacao=AjusteHC.INCLUIR).exists())


def _escolhida_depois_de_sair(mp, u) -> bool:
    """A meta foi escolhida no quadro com a pessoa já desligada (e não é "Sem meta")."""
    return bool(mp and mp.fator and mp.atualizado_em and u.demission_date
                and timezone.localdate(mp.atualizado_em) >= u.demission_date)


def desligados_para_meta(mes, hoje=None) -> dict:
    """{setor_id: [consultores]} desligados no mês ``mes`` (o da competência): ainda podem receber a meta dele.

    30/12/2026, pedido: "Quando a pessoa estiver desligada e tiver saido esse mes eu ainda posso distribuir a
    meta com aquela pessoa". Mesmo formato de ``consultores_por_setor`` mais ``escolhida`` (alguém deu meta a
    ela depois da saída). Quem entra de fato na conta é decidido em ``gestao_metas.servicos``: quem já estava na
    divisão da loja ou foi ``escolhida``. Mês futuro: ninguém (quem saiu em dezembro não entra em janeiro).
    """
    hoje = hoje or timezone.localdate()
    inicio = mes.replace(day=1)
    if inicio > hoje:
        return {}
    fim = (inicio + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    ajustes = {a.colaborador_id: a for a in AjusteHC.objects.all()}
    # Incluído à mão já está no quadro; "Não contar no quadro" continua fora.
    pulam = [cid for cid, a in ajustes.items() if a.situacao != AjusteHC.AUTO]
    pessoas = desligados_do_mes(min(hoje, fim), pulam)
    if not pessoas:
        return {}
    gerentes = ids_gerentes_por_grupo(so_ativos=False)
    metas = metas_de_consultor([u.id for u in pessoas])
    saida = defaultdict(list)
    for u in pessoas:
        aj, mp = ajustes.get(u.id), metas.get(u.id)
        setor_id = aj.setor_id if aj and aj.setor_id else u.sector_id
        if not setor_id or funcao_da_pessoa(u, aj, gerentes)[1] not in GRUPOS_CONSULTOR:
            continue
        saida[setor_id].append({'user': u, 'nome': nome_completo(u), 'desligado': u.demission_date,
                                'percentual': mp.fator if mp else Decimal(MetaProporcional.CHEIA),
                                'rotulo': mp.rotulo if mp else 'Meta de 100%', 'regra': mp,
                                'escolhida': _escolhida_depois_de_sair(mp, u)})
    return dict(saida)


def _na_divisao_do_mes(ids, hoje) -> set:
    """{(user_id, setor_id)} de quem está na divisão da meta do mês de ``hoje`` naquela loja."""
    from gestao_metas.models import MetaConsultor
    try:
        with transaction.atomic():
            return set(MetaConsultor.objects.filter(competencia__mes=hoje.replace(day=1), colaborador_id__in=list(ids))
                       .values_list('colaborador_id', 'loja__setor_id').distinct())
    except DatabaseError:
        return set()


def salvar_meta_proporcional(dados: dict, autor) -> MetaProporcional:
    """Grava o select "Meta" de um consultor do quadro (com quem alterou e quando).

    Vale também para quem foi desligado neste mês (30/12/2026): ainda pode receber a meta do mês."""
    pessoa = User.objects.filter(pk=dados.get('colaborador') or 0).select_related('sector').first()
    if not pessoa:
        raise ErroQuadro('Colaborador não encontrado.')
    no_quadro = esta_no_quadro(pessoa)
    if not no_quadro and pessoa.pk not in {u.pk for u in desligados_do_mes()}:
        raise ErroQuadro('Esta pessoa não está no quadro. Com quem foi desligado, dá para distribuir a meta só no '
                         'mês da saída.')
    escolha = str(dados.get('modo') or dados.get('percentual') or '').strip().rstrip('%').upper()
    valores = {'percentual': MetaProporcional.CHEIA, 'modo': '', 'dias_uteis': None, 'dias_uteis_mes': None,
               'atualizado_por': autor}
    if escolha in (MetaProporcional.PROPORCIONAL, MetaProporcional.SEM_META):
        valores['modo'] = escolha
    elif escolha.isdigit() and int(escolha) in dict(MetaProporcional.PERCENTUAIS):
        valores['percentual'] = int(escolha)
    else:
        raise ErroQuadro('Meta inválida: escolha 100%, 80%, 60%, Proporcional ou Sem meta.')
    if escolha == MetaProporcional.PROPORCIONAL:
        def inteiro(campo):
            try:
                return int(str(dados.get(campo) or '').strip())
            except ValueError:
                return None
        hoje = timezone.localdate()
        du_mes = inteiro('dias_uteis_mes') or dias_uteis_do_mes(hoje.year, hoje.month)
        du = inteiro('dias_uteis')
        if not 1 <= du_mes <= 31:
            raise ErroQuadro('Dias úteis do mês: de 1 a 31.')
        if du is None or not 1 <= du <= du_mes:
            raise ErroQuadro(f'Proporcional: informe de quantos dias úteis (de 1 a {du_mes}).')
        valores.update(dias_uteis=du, dias_uteis_mes=du_mes)
    ajuste = AjusteHC.objects.filter(colaborador=pessoa).first()
    if funcao_da_pessoa(pessoa, ajuste, ids_gerentes_por_grupo(so_ativos=no_quadro))[1] not in GRUPOS_CONSULTOR:
        raise ErroQuadro('A meta proporcional é só para consultor.')
    meta, _ = MetaProporcional.objects.update_or_create(colaborador=pessoa, defaults=valores)
    return meta


def entrar_sem_meta(pessoa, autor=None):
    """Pessoa nova (cadastro ou pré-cadastro) entra "Sem meta" (18/12/2026): quem gerencia o quadro libera a
    meta depois. Nunca trava o cadastro; quem já tem meta escolhida não muda."""
    try:
        with transaction.atomic():
            MetaProporcional.objects.get_or_create(
                colaborador=pessoa, defaults={'modo': MetaProporcional.SEM_META, 'atualizado_por': autor})
    except Exception:  # noqa: BLE001 — [Confiabilidade] o cadastro já foi gravado
        logger.exception('Quadro de HC: pessoa nova %s não ficou "Sem meta"', getattr(pessoa, 'pk', None))


def desligados_do_mes(hoje=None, fora_ids=()):
    """Quem foi inativado e tem a demissão no mês de ``hoje`` (até hoje), fora do quadro.

    Só o SUPERADMIN os vê, meio apagados (18/12/2026); não entram na conta de pessoas da loja. O consultor
    ainda pode receber a meta do mês em que saiu (``desligados_para_meta``, 30/12/2026).
    """
    hoje = hoje or timezone.localdate()
    return list(User.objects.filter(demission_date__gte=hoje.replace(day=1), demission_date__lte=hoje)
                .filter(Q(is_active=False) | ~Q(status__in=STATUS_TRABALHANDO))
                .exclude(pk__in=list(fora_ids)).select_related('sector').order_by('first_name', 'last_name'))


def montar_quadro(hoje=None, com_desligados=False) -> dict:
    """Carteira → loja → pessoas (ordenadas por cargo), com vagas, observações e histórico.

    ``com_desligados`` (SUPERADMIN): cada loja traz também ``desligados`` — inativados com demissão no mês.
    """
    hoje = hoje or timezone.localdate()
    pessoas, fora, ajustes = pessoas_do_quadro(hoje)
    gerentes = ids_gerentes_por_grupo()
    ids = [p.id for p in pessoas]
    metas = metas_de_consultor(ids)
    obs = dict(ObservacaoHC.objects.filter(colaborador_id__in=ids).values_list('colaborador_id', 'texto'))
    hist = historico_por_pessoa(ids)
    agendadas = defaultdict(list)
    for m in MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.AGENDADA, colaborador_id__in=ids):
        agendadas[m.colaborador_id].append({'id': m.id, 'data': m.data, 'resumo': m.resumo})
    vagas = defaultdict(list)
    for v in VagaHC.objects.filter(fechada_em__isnull=True).select_related('criado_por'):
        vagas[v.setor_id].append(v)

    por_setor = defaultdict(list)
    sem_loja = []
    for u in pessoas:
        linha = _pessoa(u, obs, hist, agendadas, hoje, ajustes.get(u.id), gerentes, metas)
        (por_setor[linha['setor_id']] if linha['setor_id'] else sem_loja).append(linha)
    desligados = defaultdict(list)
    total_desligados = 0
    if com_desligados:
        recebem = {d['user'].id: (sid, d) for sid, lista in desligados_para_meta(hoje, hoje).items() for d in lista}
        na_divisao = _na_divisao_do_mes(recebem, hoje)
        for u in desligados_do_mes(hoje, [p.id for p in pessoas] + [p.id for p in fora]):
            linha = _pessoa(u, {}, {}, {}, hoje, ajustes.get(u.id), gerentes, {})
            linha.update(desligado=u.demission_date, demissao_antiga=None, sai_em=None, novo=False, e_consultor=False,
                         recebe_meta=u.id in recebem)
            if u.id in recebem:
                # O select mostra a regra de quem está na divisão do mês; quem ficou de fora aparece "Sem meta".
                sid, d = recebem[u.id]
                dentro = (u.id, sid) in na_divisao or d['escolhida']
                linha.update(dados_da_meta(d['regra'] if dentro else MetaProporcional(modo=MetaProporcional.SEM_META)))
                if linha['meta_du'] is None:  # sugestão do Proporcional: os dias úteis do mês até a saída
                    entrou = max(hoje.replace(day=1), u.admission_date or date.min)
                    linha['meta_du'] = dias_uteis_entre(entrou, u.demission_date) or None
            desligados[linha['setor_id'] or 0].append(linha)
            total_desligados += 1
    previsto = defaultdict(dict)
    for h in HCPrevisto.objects.filter(quantidade__gt=0):
        previsto[h.setor_id][h.funcao] = h.quantidade

    def bloco(setor):
        gente = sorted(por_setor.get(setor.id, []), key=lambda p: (p['ordem'], _norm(p['cargo']), _norm(p['nome'])))
        contagem = Counter(p['grupo'] for p in gente)
        abertas = vagas.get(setor.id, [])
        prev = previsto.get(setor.id, {})
        comparacao = [{'grupo': g, 'real': contagem.get(g, 0), 'previsto': prev[g], 'falta': prev[g] - contagem.get(g, 0)}
                      for g in sorted(prev, key=grupo_ordem)]
        # Abaixo do HC previsto: uma "Vaga em aberto" para cada pessoa que falta na função. A vaga
        # aberta à mão para a mesma função já conta (não aparece duas vezes).
        manuais = Counter(grupo_do_cargo(v.cargo)[1] for v in abertas)
        previstas = [{'grupo': c['grupo'], 'real': c['real'], 'previsto': c['previsto']} for c in comparacao
                     for _ in range(max(0, c['falta'] - manuais.get(c['grupo'], 0)))]
        return {'setor': setor, 'pessoas': gente, 'vagas': abertas, 'total': len(gente),
                'desligados': sorted(desligados.get(setor.id, []), key=lambda p: (p['ordem'], _norm(p['nome']))),
                'resumo': sorted(contagem.items(), key=lambda kv: grupo_ordem(kv[0])),
                # Gerente de vendas ou operacional — pelo cargo, pelo grupo GERENTES ou por ajuste manual.
                'sem_gerente': e_loja(setor) and not any(p['ordem'] in (1, 2) for p in gente),
                'previsto': prev, 'comparacao': comparacao, 'total_previsto': sum(prev.values()),
                'falta': sum(max(c['falta'], 0) for c in comparacao), 'vagas_previstas': previstas,
                'total_vagas': len(abertas) + len(previstas)}

    carteiras = []
    usados = set()
    for c in Carteira.objects.prefetch_related('lojas').select_related('coordenador'):
        lojas = sorted(c.lojas.all(), key=lambda s: _norm(s.name))
        usados.update(s.id for s in lojas)
        blocos = [bloco(s) for s in lojas]
        carteiras.append({'id': c.id, 'nome': c.nome, 'coordenacao': c.coordenacao, 'lojas': blocos,
                          'total': sum(b['total'] for b in blocos), 'vagas': sum(b['total_vagas'] for b in blocos)})
    restantes = [s for s in Sector.objects.order_by('name') if s.id not in usados]
    tem = lambda s: por_setor.get(s.id) or vagas.get(s.id) or previsto.get(s.id) or desligados.get(s.id)  # noqa: E731
    lojas_soltas = [bloco(s) for s in restantes if e_loja(s) and tem(s)]
    apoio = [bloco(s) for s in restantes if not e_loja(s) and tem(s)]
    if lojas_soltas:
        carteiras.append({'id': 0, 'nome': 'Lojas sem carteira', 'coordenacao': '', 'lojas': lojas_soltas,
                          'total': sum(b['total'] for b in lojas_soltas),
                          'vagas': sum(b['total_vagas'] for b in lojas_soltas)})
    if apoio:
        carteiras.append({'id': -1, 'nome': 'Escritório e áreas de apoio', 'coordenacao': '', 'lojas': apoio,
                          'total': sum(b['total'] for b in apoio), 'vagas': sum(b['total_vagas'] for b in apoio)})
    todas = [b for c in carteiras for b in c['lojas']]
    return {'carteiras': carteiras, 'sem_loja': sem_loja, 'total': len(pessoas),
            'desligados': total_desligados, 'desligados_sem_loja': desligados.get(0, []),
            'fora': [{'id': u.id, 'nome': nome_completo(u), 'cargo': u.job_title or '', 'loja': _loja(u.sector),
                      'motivo': ajustes[u.id].motivo} for u in fora],
            'demissao_antiga': sum(1 for b in todas for p in b['pessoas'] if p['demissao_antiga'])
            + sum(1 for p in sem_loja if p['demissao_antiga']),
            'ajustes': sum(1 for a in ajustes.values()
                           if a.funcao or a.setor_id or a.situacao != AjusteHC.AUTO or a.afastamento),
            'sem_gerente': sum(1 for b in todas if b['sem_gerente']),
            'exp_proximas': sum(1 for b in todas for p in b['pessoas']
                                if 'proxima' in (p['exp1_alerta'], p['exp2_alerta'])),
            'vagas': sum(b['total_vagas'] for b in todas),
            'vagas_previstas': sum(len(b['vagas_previstas']) for b in todas),
            'lojas': sum(1 for c in carteiras for b in c['lojas'] if e_loja(b['setor']))}


_ORDEM_GRUPOS = ['Coordenação', 'Gerente', 'Gerente operacional', 'Administrativo', 'Recepção', 'Consultor pleno',
                 'Consultor', 'Sniper / itinerante', 'Outros', 'Sem cargo']


def grupo_ordem(grupo):
    return _ORDEM_GRUPOS.index(grupo) if grupo in _ORDEM_GRUPOS else 99


# Ordem da tabela (a do grupo_do_cargo) para a função escolhida à mão.
_ORDEM_POR_GRUPO = {'Coordenação': 0, 'Gerente': 1, 'Gerente operacional': 2, 'Administrativo': 3, 'Recepção': 4,
                    'Consultor pleno': 5, 'Consultor': 6, 'Sniper / itinerante': 7, 'Outros': 8, 'Sem cargo': 9}


# ---------------------------------------------------------------------------
# Ajuste manual
# ---------------------------------------------------------------------------
def salvar_ajuste(dados: dict, autor) -> AjusteHC | None:
    pessoa = User.objects.filter(pk=dados.get('colaborador') or 0).first()
    if not pessoa:
        raise ErroQuadro('Colaborador não encontrado.')
    funcao = str(dados.get('funcao') or '').strip()
    if funcao and funcao not in _ORDEM_POR_GRUPO:
        raise ErroQuadro('Função inválida.')
    situacao = str(dados.get('situacao') or AjusteHC.AUTO)
    if situacao not in dict(AjusteHC.SITUACOES):
        raise ErroQuadro('Situação inválida.')
    setor = Sector.objects.filter(pk=dados.get('setor')).first() if str(dados.get('setor') or '').isdigit() else None
    if setor and setor.id == pessoa.sector_id:
        setor = None
    afastamento = str(dados.get('afastamento') or '').strip()
    if afastamento and afastamento not in dict(AjusteHC.AFASTAMENTOS):
        raise ErroQuadro('Tipo de afastamento inválido.')
    motivo = str(dados.get('motivo') or '').strip()[:300]
    if not funcao and not setor and situacao == AjusteHC.AUTO and not afastamento:
        AjusteHC.objects.filter(colaborador=pessoa).delete()
        return None
    if not motivo and afastamento and not funcao and not setor and situacao == AjusteHC.AUTO:
        motivo = dict(AjusteHC.AFASTAMENTOS)[afastamento]   # só o afastamento: o tipo já diz o motivo
    if not motivo:
        raise ErroQuadro('Diga o motivo do ajuste (fica registrado no quadro).')
    ajuste, _ = AjusteHC.objects.update_or_create(colaborador=pessoa, defaults={
        'funcao': funcao, 'setor': setor, 'situacao': situacao, 'motivo': motivo, 'afastamento': afastamento,
        'atualizado_por': autor})
    return ajuste


def salvar_previsto(setor_id, quantidades: dict, autor) -> int:
    setor = Sector.objects.filter(pk=setor_id or 0).first()
    if not setor:
        raise ErroQuadro('Loja não encontrada.')
    total = 0
    for funcao, valor in (quantidades or {}).items():
        if funcao not in _ORDEM_POR_GRUPO:
            continue
        try:
            n = max(0, min(int(valor or 0), 99))
        except (TypeError, ValueError):
            raise ErroQuadro(f'Quantidade inválida para {funcao}.')
        if n:
            HCPrevisto.objects.update_or_create(setor=setor, funcao=funcao, defaults={'quantidade': n, 'atualizado_por': autor})
        else:
            HCPrevisto.objects.filter(setor=setor, funcao=funcao).delete()
        total += n
    return total


# ---------------------------------------------------------------------------
# Simulação
# ---------------------------------------------------------------------------
class ErroQuadro(Exception):
    """Mensagem para a tela."""


def ler_movimentacao(dados: dict, autor=None) -> MovimentacaoHC:
    """Monta (sem gravar) a movimentação a partir do que veio da tela."""
    hoje = timezone.localdate()
    try:
        data = date.fromisoformat(str(dados.get('data') or hoje.isoformat())[:10])
    except ValueError:
        raise ErroQuadro('Data inválida.')
    colaborador = None
    if dados.get('colaborador'):
        colaborador = User.objects.filter(pk=dados.get('colaborador')).select_related('sector').first()
        if not colaborador:
            raise ErroQuadro('Colaborador não encontrado.')
    novo_setor = None
    if dados.get('novo_setor'):
        novo_setor = Sector.objects.filter(pk=dados.get('novo_setor')).first()
        if not novo_setor:
            raise ErroQuadro('Loja não encontrada.')
    m = MovimentacaoHC(
        colaborador=colaborador, data=data, novo_setor=novo_setor,
        novo_cargo=' '.join(str(dados.get('novo_cargo') or '').split())[:100],
        novo_nome=' '.join(str(dados.get('novo_nome') or '').split())[:150],
        desligar=bool(dados.get('desligar')), lembrete=str(dados.get('lembrete') or '').strip()[:200],
        observacao=str(dados.get('observacao') or '').strip()[:500], criado_por=autor)
    if colaborador:
        m.setor_origem = colaborador.sector
        m.cargo_origem = colaborador.job_title or ''
        m.nome_origem = nome_completo(colaborador)
        # O que não muda não entra.
        if m.novo_setor and m.novo_setor.id == colaborador.sector_id:
            m.novo_setor = None
        if m.novo_cargo and _norm(m.novo_cargo) == _norm(colaborador.job_title):
            m.novo_cargo = ''
        if m.novo_nome and _norm(m.novo_nome) == _norm(nome_completo(colaborador)):
            m.novo_nome = ''
    if not colaborador and not m.lembrete:
        raise ErroQuadro('Escolha o colaborador (ou escreva um lembrete).')
    if colaborador and not (m.novo_setor or m.novo_cargo or m.novo_nome or m.desligar or m.lembrete):
        raise ErroQuadro('Nada muda: escolha a nova loja, o novo cargo, o nome, o desligamento ou um lembrete.')
    if m.desligar and (m.novo_setor or m.novo_cargo):
        raise ErroQuadro('Desligamento não se combina com mudança de loja ou de cargo.')
    m.resumo = descrever(m)
    return m


def _loja(s):
    return s.name if s else 'sem loja'


def descrever(m: MovimentacaoHC) -> str:
    """A frase do histórico: "João veio como CONSULTOR da Loja Montserrat"."""
    quem = m.nome_origem or 'Lembrete'
    if m.desligar:
        return f'{quem} desligado(a) da {_loja(m.setor_origem)} ({m.cargo_origem or "sem cargo"})'
    partes = []
    if m.novo_setor and m.novo_cargo:
        partes.append(f'foi para a {_loja(m.novo_setor)} como {m.novo_cargo} (era {m.cargo_origem or "sem cargo"} '
                      f'da {_loja(m.setor_origem)})')
    elif m.novo_setor:
        partes.append(f'veio como {m.cargo_origem or "sem cargo"} da {_loja(m.setor_origem)} para a {_loja(m.novo_setor)}')
    elif m.novo_cargo:
        partes.append(f'passou de {m.cargo_origem or "sem cargo"} a {m.novo_cargo} na {_loja(m.setor_origem)}')
    if m.novo_nome:
        partes.append(f'nome corrigido para {m.novo_nome}')
    if m.lembrete:
        partes.append(m.lembrete)
    return (f'{quem} ' + '; '.join(partes))[:300] if m.colaborador_id or m.nome_origem else (m.lembrete or '')[:300]


def _contagem_por_loja(data, ignorar_id=None, lista=()) -> dict:
    """{setor_id: Counter(grupo)} como o quadro estará na data, com as agendadas até lá e as da ``lista`` em rascunho."""
    contagem = defaultdict(Counter)
    estado = {u.id: (u.sector_id, grupo_do_cargo(u.job_title)[1]) for u in ativos(timezone.localdate())}
    agendadas = MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.AGENDADA, data__lte=data,
                                              colaborador__isnull=False).order_by('data', 'id')
    if ignorar_id:
        agendadas = agendadas.exclude(pk=ignorar_id)
    for m in [*agendadas, *(x for x in lista if x.data <= data)]:
        if m.colaborador_id not in estado:
            continue
        setor, grupo = estado[m.colaborador_id]
        if m.desligar:
            estado.pop(m.colaborador_id)
            continue
        estado[m.colaborador_id] = (m.novo_setor_id or setor, grupo_do_cargo(m.novo_cargo)[1] if m.novo_cargo else grupo)
    for setor, grupo in estado.values():
        contagem[setor][grupo] += 1
    return contagem, estado


def simular(m: MovimentacaoHC, lista=()) -> dict:
    """Antes x depois: o que muda no cadastro e o efeito no quadro das lojas envolvidas.

    ``lista``: as outras movimentações em rascunho (28/12/2026). Entram na conta das
    lojas, para a troca de dois gerentes não avisar que uma delas fica sem gerente.
    """
    hoje = timezone.localdate()
    agendar = m.data > hoje
    mudancas = []
    c = m.colaborador
    if c:
        if m.novo_setor:
            mudancas.append({'campo': 'Loja', 'antes': _loja(c.sector), 'depois': m.novo_setor.name})
        if m.novo_cargo:
            mudancas.append({'campo': 'Cargo', 'antes': c.job_title or '—', 'depois': m.novo_cargo})
        if m.novo_nome:
            mudancas.append({'campo': 'Nome', 'antes': nome_completo(c), 'depois': m.novo_nome})
        if m.desligar:
            mudancas.append({'campo': 'Situação', 'antes': 'Ativo', 'depois': f'Desligado em {m.data:%d/%m/%Y}'})
    impacto, avisos = [], []
    if c and (m.novo_setor or m.novo_cargo or m.desligar):
        contagem, estado = _contagem_por_loja(m.data, ignorar_id=m.pk, lista=lista)
        setor_atual, grupo_atual = estado.get(c.id, (c.sector_id, grupo_do_cargo(c.job_title)[1]))
        depois = {k: Counter(v) for k, v in contagem.items()}
        if c.id in estado:
            depois.setdefault(setor_atual, Counter())[grupo_atual] -= 1
        if not m.desligar:
            destino = m.novo_setor.id if m.novo_setor else setor_atual
            grupo_novo = grupo_do_cargo(m.novo_cargo)[1] if m.novo_cargo else grupo_atual
            depois.setdefault(destino, Counter())[grupo_novo] += 1
        envolvidos = [s for s in dict.fromkeys([setor_atual, m.novo_setor.id if m.novo_setor else None]) if s]
        setores = {s.id: s for s in Sector.objects.filter(id__in=envolvidos)}
        for sid in envolvidos:
            antes_c, depois_c = contagem.get(sid, Counter()), depois.get(sid, Counter())
            grupos = sorted(set(antes_c) | set(depois_c), key=grupo_ordem)
            impacto.append({'loja': setores[sid].name if sid in setores else 'sem loja',
                            'linhas': [{'grupo': g, 'antes': antes_c.get(g, 0), 'depois': depois_c.get(g, 0)}
                                       for g in grupos if antes_c.get(g, 0) or depois_c.get(g, 0)],
                            'total_antes': sum(antes_c.values()), 'total_depois': sum(depois_c.values())})
            s = setores.get(sid)
            if s and e_loja(s) and antes_c.get('Gerente', 0) and not depois_c.get('Gerente', 0):
                avisos.append(f'A {s.name} fica sem gerente.')
        if m.novo_setor and grupo_do_cargo(m.novo_cargo or c.job_title)[1] == 'Gerente' \
                and contagem.get(m.novo_setor.id, Counter()).get('Gerente', 0):
            avisos.append(f'A {m.novo_setor.name} já tem gerente.')
    if c:
        outras = MovimentacaoHC.objects.filter(colaborador=c, situacao=MovimentacaoHC.AGENDADA).exclude(pk=m.pk)
        for o in outras:
            avisos.append(f'Já existe movimentação agendada para {o.data:%d/%m/%Y}: {o.resumo}')
        for o in lista:
            if o.colaborador_id == c.id:
                avisos.append(f'Esta pessoa já está no rascunho: {o.resumo} ({o.data:%d/%m/%Y})')
        if c.demission_date and not m.desligar:
            avisos.append(f'Esta pessoa já tem demissão marcada para {c.demission_date:%d/%m/%Y}.')
    if m.novo_cargo and _norm(m.novo_cargo) not in {_norm(x) for x in cargos_disponiveis()}:
        avisos.append(f'"{m.novo_cargo}" é um cargo novo: ainda não existe no cadastro.')
    return {'resumo': m.resumo, 'agendar': agendar, 'data': m.data.isoformat(),
            'quando': (f'Agendada para {m.data:%d/%m/%Y} (lembrete em {m.data - timedelta(days=LEMBRETE_DIAS_ANTES):%d/%m})'
                       if agendar else 'Aplicada agora no cadastro'),
            'mudancas': mudancas, 'impacto': impacto, 'avisos': avisos}


# ---------------------------------------------------------------------------
# Aplicar / agendar / cancelar
# ---------------------------------------------------------------------------
def aplicar(m: MovimentacaoHC, autor, ip=None) -> MovimentacaoHC:
    """Grava no cadastro (com o histórico de alterações) e marca a movimentação como aplicada."""
    from users.auditoria import fotografar, registrar

    with transaction.atomic():
        c = m.colaborador
        if c and (m.novo_setor or m.novo_cargo or m.novo_nome or m.desligar):
            c = User.objects.select_for_update().get(pk=c.pk)
            antes = fotografar(c)
            anterior = c.sector
            if m.novo_setor:
                c.sector = m.novo_setor
            if m.novo_cargo:
                c.job_title = m.novo_cargo
            if m.novo_nome:
                partes = m.novo_nome.split(' ', 1)
                c.first_name, c.last_name = partes[0][:150], (partes[1] if len(partes) > 1 else '')[:150]
            if m.desligar:
                c.demission_date = m.data
                c.is_active = False
                c.status = User.STATUS_INATIVO
                c.inactivation_reason = ('Desligamento pelo Quadro de HC'
                                         + (f': {m.observacao}' if m.observacao else '')).strip()
            c.save()
            if m.novo_setor:
                if anterior and anterior.id != m.novo_setor.id:
                    c.sectors.remove(anterior)
                c.sectors.add(m.novo_setor)
            registrar(c, antes, autor, ip=ip)
            if m.desligar:
                outras = list(MovimentacaoHC.objects.filter(colaborador=c, situacao=MovimentacaoHC.AGENDADA)
                              .exclude(pk=m.pk))
                MovimentacaoHC.objects.filter(pk__in=[o.pk for o in outras]) \
                    .update(situacao=MovimentacaoHC.CANCELADA, cancelado_em=timezone.now(), cancelado_por=autor)
                for o in outras:
                    try:
                        from acess.servicos import cancelar_transferencia
                        with transaction.atomic():
                            cancelar_transferencia(o, autor)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning('Cancelamento da transferência %s não chegou ao Acess: %s', o.pk, exc)
        m.situacao = MovimentacaoHC.APLICADA
        m.aplicado_por = autor
        m.aplicado_em = timezone.now()
        m.save()
    return m


def registrar_movimentacao(dados: dict, autor, ip=None) -> tuple[MovimentacaoHC, dict]:
    """Confirma o que foi simulado: aplica hoje (ou data passada) ou agenda."""
    m = ler_movimentacao(dados, autor)
    sim = simular(m)
    m.simulacao = sim
    if sim['agendar']:
        m.situacao = MovimentacaoHC.AGENDADA
        m.save()
    else:
        m.save()
        aplicar(m, autor, ip)
    _transferencia_no_acess(m)
    return m, sim


# ---------------------------------------------------------------------------
# Rascunho: montado por um, visto e confirmado por qualquer um que gerencia (28/12/2026)
# ---------------------------------------------------------------------------
CAMPOS_DA_MOVIMENTACAO = ('data', 'novo_setor', 'novo_cargo', 'novo_nome', 'desligar', 'lembrete', 'observacao',
                          'setor_origem', 'cargo_origem', 'nome_origem', 'resumo')


def rascunhos():
    return (MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.RASCUNHO)
            .select_related('colaborador', 'novo_setor', 'criado_por').order_by('criado_em', 'id'))


def _dados(m) -> dict:
    """O que a pessoa preencheu, no formato que ``ler_movimentacao`` entende."""
    return {'colaborador': m.colaborador_id or '', 'data': m.data.isoformat(), 'novo_setor': m.novo_setor_id or '',
            'novo_cargo': m.novo_cargo, 'novo_nome': m.novo_nome, 'desligar': m.desligar, 'lembrete': m.lembrete,
            'observacao': m.observacao}


def rascunho_json(m, quem) -> dict:
    return {'k': m.pk, 'dados': _dados(m), 'resumo': m.resumo, 'por': _quem(m.criado_por),
            'alterado_por': (m.simulacao or {}).get('alterado_por', ''), 'meu': m.criado_por_id == quem.pk,
            'quando': timezone.localtime(m.criado_em).strftime('%d/%m %H:%M')}


def versao_do_quadro() -> str:
    """Muda quando alguém aplica, agenda ou cancela: a tela aberta dos outros sabe que ficou velha."""
    from django.db.models import Max
    x = (MovimentacaoHC.objects.filter(situacao__in=(MovimentacaoHC.APLICADA, MovimentacaoHC.AGENDADA))
         .aggregate(a=Max('aplicado_em'), i=Max('id')))
    return f"{x['a'].isoformat() if x['a'] else ''}|{x['i'] or 0}"


def _travar_rascunho(pk) -> MovimentacaoHC:
    """O rascunho, travado até o fim da transação; se outra pessoa já tratou, diz quem."""
    m = MovimentacaoHC.objects.select_for_update().filter(pk=pk).first()
    if not m:
        raise ErroQuadro('Este rascunho não existe mais.')
    if m.situacao != MovimentacaoHC.RASCUNHO:
        fim = 'recusou' if m.situacao == MovimentacaoHC.CANCELADA else 'confirmou'
        raise ErroQuadro(f'{_quem(m.cancelado_por if fim == "recusou" else m.aplicado_por or m.criado_por)} já {fim} esta movimentação.')
    return m


def salvar_rascunho(dados: dict, autor, pk=None) -> MovimentacaoHC:
    """Guarda ou altera o rascunho. Cada pessoa tem um só: quem chega depois altera o que já existe."""
    novo = ler_movimentacao(dados, autor)
    with transaction.atomic():
        if novo.colaborador_id:
            User.objects.select_for_update().filter(pk=novo.colaborador_id).values_list('pk', flat=True).first()
            outro = rascunhos().filter(colaborador_id=novo.colaborador_id).exclude(pk=pk).first()
            if outro:
                raise ErroQuadro(f'{novo.nome_origem} já está no rascunho de {_quem(outro.criado_por)}: {outro.resumo}. '
                                 'Altere aquele.')
        if not pk:
            novo.situacao = MovimentacaoHC.RASCUNHO
            novo.save()
            return novo
        m = _travar_rascunho(pk)
        m.colaborador = novo.colaborador
        for campo in CAMPOS_DA_MOVIMENTACAO:
            setattr(m, campo, getattr(novo, campo))
        m.simulacao = {'alterado_por': nome_completo(autor)} if m.criado_por_id != autor.pk else {}
        m.save()
        return m


def confirmar_rascunho(pk, autor, ip=None) -> MovimentacaoHC:
    """Grava o rascunho: aplica hoje (ou data passada) ou agenda. Lê o cadastro de novo, que pode ter mudado."""
    with transaction.atomic():
        m = _travar_rascunho(pk)
        novo = ler_movimentacao(_dados(m), autor)
        for campo in CAMPOS_DA_MOVIMENTACAO:
            setattr(m, campo, getattr(novo, campo))
        m.simulacao = sim = simular(m)
        if sim['agendar']:
            m.situacao = MovimentacaoHC.AGENDADA
            m.save()
        else:
            aplicar(m, autor, ip)
    _transferencia_no_acess(m)
    return m


def recusar_rascunho(pk, autor) -> MovimentacaoHC:
    """Nada muda no cadastro; fica no histórico como cancelada, com o nome de quem recusou."""
    with transaction.atomic():
        m = _travar_rascunho(pk)
        m.situacao, m.cancelado_por, m.cancelado_em = MovimentacaoHC.CANCELADA, autor, timezone.now()
        m.save(update_fields=['situacao', 'cancelado_por', 'cancelado_em'])
    return m


def descartar_rascunhos(autor) -> int:
    """Descarta só os que a própria pessoa montou."""
    return MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.RASCUNHO, criado_por=autor).update(
        situacao=MovimentacaoHC.CANCELADA, cancelado_por=autor, cancelado_em=timezone.now())


def _transferencia_no_acess(m):
    """Mudança de loja vira pedido em Solicitações do Acess (popup no dia para quem trata chamados).

    Nunca impede a movimentação: qualquer erro fica só no log.
    """
    if not (m.colaborador_id and m.novo_setor_id and not m.desligar):
        return
    try:
        from acess.servicos import solicitar_transferencia
        with transaction.atomic():
            solicitar_transferencia(m)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Transferência %s não foi para o Acess: %s', m.pk, exc)


def aplicar_agendada(m: MovimentacaoHC, autor, ip=None):
    if m.situacao != MovimentacaoHC.AGENDADA:
        raise ErroQuadro('Esta movimentação não está agendada.')
    return aplicar(m, autor, ip)


def cancelar(m: MovimentacaoHC, autor):
    if m.situacao != MovimentacaoHC.AGENDADA:
        raise ErroQuadro('Só dá para cancelar movimentação agendada.')
    m.situacao = MovimentacaoHC.CANCELADA
    m.cancelado_por = autor
    m.cancelado_em = timezone.now()
    m.save(update_fields=['situacao', 'cancelado_por', 'cancelado_em'])
    try:
        from acess.servicos import cancelar_transferencia
        with transaction.atomic():
            cancelar_transferencia(m, autor)
    except Exception as exc:  # noqa: BLE001
        logger.warning('Cancelamento da transferência %s não chegou ao Acess: %s', m.pk, exc)


# ---------------------------------------------------------------------------
# Lembretes (agendador diário, 08:00)
# ---------------------------------------------------------------------------
def _destinos(m):
    gente = list(User.objects.filter(is_active=True).filter(Q(hierarchy='SUPERADMIN') | Q(is_superuser=True)))
    if m.criado_por and m.criado_por.is_active and m.criado_por not in gente:
        gente.append(m.criado_por)
    return gente


def _avisar(m, titulo, mensagem):
    try:
        from notifications.services import NotificationChannel, NotificationType, notification_service
        canais = [NotificationChannel.IN_APP, NotificationChannel.PUSH]
        if notification_service.onesignal_enabled:
            canais.append(NotificationChannel.ONESIGNAL)
        notification_service.send_notification(
            _destinos(m), titulo, mensagem, notification_type=NotificationType.SYSTEM, channels=canais,
            action_url='/quadro-hc/?aba=futuras', icon='fas fa-people-arrows', extra_data={'movimentacao_hc': m.pk})
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning('Lembrete do Quadro de HC (%s) não foi enviado: %s', m.pk, exc)
        return False


def enviar_lembretes(hoje=None):
    """2 dias antes e no dia: avisa SUPERADMIN (e quem agendou) das movimentações agendadas."""
    hoje = hoje or timezone.localdate()
    agora = timezone.now()
    antes = dia = 0
    pendentes = MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.AGENDADA).select_related('criado_por')
    for m in pendentes.filter(lembrete_2d_em__isnull=True, data__gt=hoje,
                              data__lte=hoje + timedelta(days=LEMBRETE_DIAS_ANTES)):
        faltam = (m.data - hoje).days
        if _avisar(m, f'Quadro de HC: movimentação em {faltam} dia(s)', f'{m.data:%d/%m/%Y}: {m.resumo}'
                   + (f' Obs.: {m.observacao}' if m.observacao else '')):
            MovimentacaoHC.objects.filter(pk=m.pk).update(lembrete_2d_em=agora)
            antes += 1
    for m in pendentes.filter(lembrete_dia_em__isnull=True, data__lte=hoje):
        if _avisar(m, 'Quadro de HC: movimentação para aplicar hoje',
                   f'{m.data:%d/%m/%Y}: {m.resumo}. Abra o Quadro de HC para aplicar.'):
            MovimentacaoHC.objects.filter(pk=m.pk).update(lembrete_dia_em=agora)
            dia += 1
    return f'{antes} lembrete(s) de 2 dias e {dia} do dia enviados.'


# ---------------------------------------------------------------------------
# Carteiras (tela "Carteiras" e importação da planilha)
# ---------------------------------------------------------------------------
def salvar_carteira(dados, autor=None) -> Carteira:
    """Cria ou atualiza a carteira (nome, coordenação, ordem, lojas). Uma loja fica em uma carteira só."""
    from django.shortcuts import get_object_or_404

    pk = dados.get('id')
    carteira = get_object_or_404(Carteira, pk=pk) if pk else Carteira()
    nome = str(dados.get('nome') or '').strip()[:120]
    if not nome:
        raise ErroQuadro('Dê um nome à carteira.')
    carteira.nome = nome
    carteira.coordenador = User.objects.filter(pk=dados.get('coordenador') or 0).first()
    carteira.coordenador_nome = str(dados.get('coordenador_nome') or '').strip()[:120]
    try:
        carteira.ordem = int(dados.get('ordem') or 0)
    except (TypeError, ValueError):
        carteira.ordem = 0
    carteira.save()
    lojas = dados.get('lojas') or []
    if not isinstance(lojas, list):
        lojas = [lojas]
    ids = [int(x) for x in lojas if str(x).isdigit()]
    for outra in Carteira.objects.exclude(pk=carteira.pk).filter(lojas__in=ids).distinct():
        outra.lojas.remove(*ids)
    carteira.lojas.set(Sector.objects.filter(id__in=ids))
    return carteira


def gerentes_por_loja(hoje=None) -> dict:
    """{setor_id: [User]} — o(s) gerente(s) de cada loja pela regra do quadro.

    Gerente de vendas ou operacional (ordem 1 e 2): cargo, grupo GERENTES lotado na loja ou ajuste
    manual de função/loja. Usado pelo alerta semanal de faltas do ponto (25/11/2026).
    """
    pessoas, _fora, ajustes = pessoas_do_quadro(hoje)
    gerentes = ids_gerentes_por_grupo()
    saida = {}
    for u in pessoas:
        aj = ajustes.get(u.id)
        setor_id = aj.setor_id if aj and aj.setor_id else u.sector_id
        if setor_id and funcao_da_pessoa(u, aj, gerentes)[0] in (1, 2):
            saida.setdefault(setor_id, []).append(u)
    for lista in saida.values():
        lista.sort(key=lambda u: (funcao_da_pessoa(u, ajustes.get(u.id), gerentes)[0], _norm(nome_completo(u))))
    return saida


# ---------------------------------------------------------------------------
# Foto do dia (18/12/2026): todo dia às 23h o quadro vai para o banco, para o filtro de dia e mês
# ---------------------------------------------------------------------------
CAMPOS_PESSOA_FOTO = ('id', 'nome', 'cargo', 'grupo', 'ordem', 'login', 'contratacao', 'status', 'afastado',
                      'novo', 'sai_em', 'meta_rotulo', 'e_consultor', 'iniciais', 'desligado')
DATAS_FOTO = ('contratacao', 'sai_em', 'desligado')


def _pessoa_foto(p):
    linha = {k: p.get(k) for k in CAMPOS_PESSOA_FOTO if p.get(k) not in (None, '', False)}
    if p.get('afastado') and p.get('ajuste'):
        linha['afastamento'] = p['ajuste'].get('afastamento_nome') or ''
    for k in DATAS_FOTO:
        if linha.get(k):
            linha[k] = linha[k].isoformat()
    return linha


def resumo_para_foto(q) -> dict:
    """O ``montar_quadro(com_desligados=True)`` só com o que a foto precisa (cabe em ~60 KB por dia)."""
    def loja(b):
        return {'setor': {'id': b['setor'].id, 'name': b['setor'].name, 'adabas': getattr(b['setor'], 'adabas', '') or ''},
                'total': b['total'], 'resumo': [list(x) for x in b['resumo']], 'sem_gerente': b['sem_gerente'],
                'total_previsto': b['total_previsto'], 'falta': b['falta'], 'total_vagas': b['total_vagas'],
                'vagas': [v.cargo for v in b['vagas']] + [v['grupo'] for v in b['vagas_previstas']],
                'pessoas': [_pessoa_foto(p) for p in b['pessoas']],
                'desligados': [_pessoa_foto(p) for p in b.get('desligados', [])]}
    return {'carteiras': [{'id': c['id'], 'nome': c['nome'], 'coordenacao': c['coordenacao'], 'total': c['total'],
                           'vagas': c['vagas'], 'lojas': [loja(b) for b in c['lojas']]} for c in q['carteiras']],
            'sem_loja': [_pessoa_foto(p) for p in q['sem_loja']],
            'desligados_sem_loja': [_pessoa_foto(p) for p in q.get('desligados_sem_loja', [])],
            'total': q['total'], 'desligados': q.get('desligados', 0), 'vagas': q['vagas'],
            'lojas': q['lojas'], 'sem_gerente': q['sem_gerente']}


def salvar_foto(dia=None, origem='23H') -> FotoQuadroHC:
    """Grava (ou regrava) a foto do quadro de ``dia`` com o quadro de agora."""
    dia = dia or timezone.localdate()
    dados = resumo_para_foto(montar_quadro(dia, com_desligados=True))
    foto, _ = FotoQuadroHC.objects.update_or_create(
        dia=dia, defaults={'dados': dados, 'pessoas': dados['total'], 'origem': origem})
    return foto


def tarefa_foto_23h():
    """core/agendador_diario.py, às 23h: a foto de hoje."""
    foto = salvar_foto()
    return f'Foto do quadro de {foto.dia:%d/%m/%Y}: {foto.pessoas} pessoas'


def tarefa_foto_atrasada():
    """core/agendador_diario.py, de manhã: o agendador só acorda quando alguém logado abre o portal. Se
    ninguém abriu entre 23h e meia-noite, a foto de ontem sai agora, com o quadro de agora (marcada)."""
    ontem = timezone.localdate() - timedelta(days=1)
    if ontem < date(2026, 12, 18) or FotoQuadroHC.objects.filter(dia=ontem).exists():
        return 'nada a recuperar'
    foto = salvar_foto(ontem, origem='ATRASADA')
    return f'Foto de {foto.dia:%d/%m/%Y} salva atrasada: {foto.pessoas} pessoas'


def _reviver(p):
    p = dict(p)
    for k in DATAS_FOTO:
        if p.get(k):
            p[k] = date.fromisoformat(p[k])
    p.setdefault('afastado', False)
    return p


def ler_foto(foto: FotoQuadroHC, com_desligados=False) -> dict:
    """A foto pronta para a tela (datas de volta a ``date``; desligados só para o SUPERADMIN)."""
    d = foto.dados or {}
    # O quadro salvo guarda só quem era; o rosto vem do cadastro de hoje.
    fotos = {u.pk: miniatura.url(u) for u in User.objects.exclude(profile_picture='').exclude(profile_picture=None)
             .only('pk', 'profile_picture')}

    def reviver(lista):
        return [{**_reviver(p), 'foto': fotos.get(p.get('id'), '')} for p in lista]
    carteiras = []
    for c in d.get('carteiras', []):
        lojas = []
        for b in c.get('lojas', []):
            b = dict(b)
            b['pessoas'] = reviver(b.get('pessoas', []))
            b['desligados'] = reviver(b.get('desligados', [])) if com_desligados else []
            lojas.append(b)
        carteiras.append({**c, 'lojas': lojas})
    return {**d, 'carteiras': carteiras, 'sem_loja': reviver(d.get('sem_loja', [])),
            'desligados_sem_loja': reviver(d.get('desligados_sem_loja', [])) if com_desligados else [],
            'desligados': d.get('desligados', 0) if com_desligados else 0}
