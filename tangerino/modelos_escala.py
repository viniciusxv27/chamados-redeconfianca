"""Modelos de escala ligados à Sólides (09/12/2026).

Pedido: "um novo campo, diretamente ligado à Sólides para criação de modelos de escala, podendo criar modelos
pré-definidos e definindo as pessoas que vão ter aquela escala; quando o coordenador for mexer em /ponto/escala
já deve estar pré-definido o modelo e ele só altera se quiser; se alterar, deve informar o Departamento Pessoal
(o setor que edita o ponto manualmente pelo portal na Sólides)".

Como funciona:

* **Modelo** (``ModeloEscala``): a semana-padrão com as opções da escala da Sólides — até 3 turnos por dia, o
  intervalo principal, intervalo pré-assinalado, ignorar feriado, intrajornada na folha, padrão da empresa e
  inativo. Pode ser criado no portal ou **importado da Sólides** (``GET /work-schedule``, só leitura), e fica
  ligado à escala de lá pelo id.
* **Quem segue** (``ModeloEscalaPessoa``): uma pessoa, um modelo. Dá para escolher à mão ou **puxar da Sólides**:
  cada funcionário de lá tem a escala atual (``currentWorkSchedule``); quem estiver numa escala importada entra
  no modelo correspondente.
* **Na /ponto/escala/**: a semana de quem tem modelo e ainda não tem escala já vem preenchida com o modelo. O
  coordenador só muda se quiser. Salvou diferente do modelo → vira um **pedido ao DP** (``PedidoEscalaDP``)
  com o que mudou, e o DP é avisado; quem ajusta a escala na Sólides é o DP, que marca o pedido como feito.
  Voltou a ficar igual ao modelo antes de o DP mexer → o pedido é cancelado sozinho.

O DP é o setor escolhido em /ponto/configuracao/ para o ajuste de ponto (``ConfiguracaoTangerino.ajustes_setor``,
o mesmo setor que edita o ponto na Sólides). Sem setor escolhido, os avisos vão para o SUPERADMIN.

O portal não grava escala na Sólides: só lê. Criar ou mudar a escala lá continua com o DP.
"""
import logging
import re
from datetime import time

from django.db import transaction

from .models import ConfiguracaoTangerino, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa, PedidoEscalaDP

logger = logging.getLogger(__name__)

DIAS_CURTOS = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
# A Sólides numera o dia como o Java: 1 = domingo … 7 = sábado. Aqui é 0 = segunda … 6 = domingo.
SOLIDES_PARA_DIA = {2: 0, 3: 1, 4: 2, 5: 3, 6: 4, 7: 5, 1: 6}


# ─── Quem é o DP ─────────────────────────────────────────────────────────────

def setor_dp():
    return ConfiguracaoTangerino.get().ajustes_setor


def e_superadmin(user):
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'))


def e_dp(user):
    """O setor que edita o ponto na Sólides (setor principal) ou o SUPERADMIN."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if e_superadmin(user):
        return True
    setor = ConfiguracaoTangerino.get().ajustes_setor_id
    return bool(setor and user.sector_id == setor)


def pessoas_do_dp():
    from django.contrib.auth import get_user_model
    U = get_user_model()
    setor = ConfiguracaoTangerino.get().ajustes_setor_id
    if setor:
        gente = list(U.objects.filter(is_active=True, sector_id=setor))
        if gente:
            return gente
    return list(U.objects.filter(is_active=True, hierarchy='SUPERADMIN'))


def _avisar(usuarios, titulo, mensagem, url):
    try:
        from core.models import Notification
        Notification.objects.bulk_create([Notification(user=u, title=titulo[:200], message=mensagem,
                                                       notification_type='SYSTEM', related_url=url)
                                          for u in usuarios])
    except Exception:  # noqa: BLE001 — o aviso nunca impede salvar a escala
        logger.exception('Escala: não deu para avisar o DP')


# ─── Texto ───────────────────────────────────────────────────────────────────

def _hm(t):
    return t.strftime('%H:%M') if t else ''


def texto_dia(folga=False, feriado=False, entrada=None, saida_almoco=None, volta_almoco=None, saida=None):
    if feriado:
        return 'Feriado'
    if folga or not (entrada or saida):
        return 'Folga'
    if saida_almoco and volta_almoco:
        return f'{_hm(entrada)}–{_hm(saida_almoco)} · {_hm(volta_almoco)}–{_hm(saida)}'
    return f'{_hm(entrada)}–{_hm(saida)}'


# ─── Modelos de quem ─────────────────────────────────────────────────────────

def modelos_das_pessoas(ids):
    """{colaborador_id: ModeloEscala (com os dias carregados)} — só modelos ativos."""
    ligacoes = (ModeloEscalaPessoa.objects.filter(colaborador_id__in=list(ids), modelo__inativo=False)
                .select_related('modelo').prefetch_related('modelo__dias'))
    return {l.colaborador_id: l.modelo for l in ligacoes}


def minutos_padrao():
    """Meta semanal de quem não está em grupo (EscalaConfig.horas_padrao; 44h se não houver)."""
    from .models import EscalaConfig
    return (EscalaConfig.get().horas_padrao or 44) * 60


def metas_por_pessoa(ids, data=None):
    """{colaborador_id: minutos da semana do grupo ativo} — quem não tem grupo fica de fora (usa o padrão).

    Com ``data``, a carga da semana do revezamento em que ela cai; sem, a média das semanas do grupo.
    """
    return {uid: (m.minutos_na_data(data) if data is not None else m.minutos_semana)
            for uid, m in modelos_das_pessoas(ids).items()}


def meta_da_escala(escala, metas, padrao=None):
    """Meta de uma semana: a gravada quando foi salva; senão a do grupo atual; senão o padrão."""
    if escala is not None and escala.meta_minutos is not None:
        return escala.meta_minutos
    uid = getattr(escala, 'colaborador_id', None) if escala is not None else None
    return metas.get(uid, minutos_padrao() if padrao is None else padrao)


def celula_do_modelo(modelo, data):
    """O dia ``data`` como o modelo manda, no formato das células da /ponto/escala/."""
    dia = modelo.dias_da_data(data).get(data.weekday())
    if dia is None:
        return {'folga': True, 'entrada': None, 'saida_almoco': None, 'volta_almoco': None, 'saida': None}
    return dia.para_escala()


def diferencas(modelo, planos):
    """O que a semana salva tem de diferente do modelo. ``planos`` = [(data, folga, feriado, (e, sa, va, s))].

    Feriado não conta como diferença: é a data que é feriado, não a escala que mudou.
    """
    saida = []
    for data, folga, feriado, horarios in planos:
        if feriado:
            continue
        esperado = celula_do_modelo(modelo, data)
        entrada, saida_almoco, volta_almoco, saida_ = horarios
        livre = folga or not (entrada or saida_)
        igual = (livre and esperado['folga']) or (
            not livre and not esperado['folga'] and entrada == esperado['entrada'] and saida_ == esperado['saida']
            and saida_almoco == esperado['saida_almoco'] and volta_almoco == esperado['volta_almoco'])
        if not igual:
            saida.append({'dia': f'{DIAS_CURTOS[data.weekday()]} {data:%d/%m}', 'data': data.isoformat(),
                          'modelo': texto_dia(**esperado),
                          'escala': texto_dia(folga=folga, entrada=entrada, saida_almoco=saida_almoco,
                                              volta_almoco=volta_almoco, saida=saida_)})
    return saida


def planos_da_escala(escala, semana_inicio):
    """Os 7 dias de uma ``Escala`` já gravada, no formato de ``diferencas``."""
    from datetime import timedelta
    por_data = {d.data: d for d in escala.dias.all()}
    planos = []
    for i in range(7):
        data = semana_inicio + timedelta(days=i)
        d = por_data.get(data)
        if d is None:
            planos.append((data, True, False, (None, None, None, None)))
        else:
            planos.append((data, d.folga, d.feriado, (d.entrada, d.saida_almoco, d.volta_almoco, d.saida)))
    return planos


def registrar_pedido(colaborador, semana_inicio, modelo, difs, solicitante):
    """Cria/atualiza o pedido ao DP da semana, ou cancela se a semana voltou a ser igual ao modelo.

    Devolve 'novo', 'atualizado', 'cancelado' ou None (nada a fazer).
    """
    from django.urls import reverse

    with transaction.atomic():
        pedido = (PedidoEscalaDP.objects.select_for_update()
                  .filter(colaborador=colaborador, semana_inicio=semana_inicio).first())
        if not difs:
            if pedido and pedido.status == PedidoEscalaDP.PENDENTE:
                pedido.status = PedidoEscalaDP.CANCELADO
                pedido.observacao = 'A escala voltou a ficar igual ao modelo.'
                pedido.save(update_fields=['status', 'observacao', 'atualizado_em'])
                return 'cancelado'
            return None
        if pedido and pedido.status == PedidoEscalaDP.PENDENTE and pedido.diferencas == difs:
            return None
        resultado = 'atualizado' if pedido else 'novo'
        if pedido is None:
            pedido = PedidoEscalaDP(colaborador=colaborador, semana_inicio=semana_inicio)
        pedido.modelo = modelo
        pedido.modelo_nome = modelo.nome[:120]
        pedido.diferencas = difs
        pedido.solicitante = solicitante
        pedido.status = PedidoEscalaDP.PENDENTE
        pedido.atendido_por, pedido.atendido_em, pedido.observacao = None, None, ''
        pedido.save()
    nome = colaborador.get_full_name() or colaborador.username
    quem = (solicitante.get_full_name() or solicitante.username) if solicitante else 'Alguém'
    resumo = '; '.join(f"{d['dia']}: {d['escala']} (modelo {d['modelo']})" for d in difs[:4])
    if len(difs) > 4:
        resumo += f'; e mais {len(difs) - 4} dia(s)'
    _avisar(pessoas_do_dp(), f'Escala fora do modelo: {nome}'[:200],
            f'{quem} mudou a escala de {nome} na semana de {semana_inicio:%d/%m/%Y} (modelo "{modelo.nome}"). '
            f'Ajuste na Sólides: {resumo}.', reverse('tangerino:escala_pedidos'))
    return resultado


# ─── Sólides (só leitura) ────────────────────────────────────────────────────

def _hora(millis):
    """Milissegundos desde o início do dia (como a Sólides manda) → time. 86400000 (24:00) vira 00:00."""
    if millis is None:
        return None
    minutos = (int(millis) // 60000) % (24 * 60)
    return time(minutos // 60, minutos % 60)


def escalas_da_solides():
    """As escalas cadastradas na Sólides (``GET /work-schedule``), da mais usada no nome para a menos."""
    from .client import EMPLOYER_BASE, _paginar
    return sorted(_paginar(EMPLOYER_BASE, '/work-schedule', {}), key=lambda e: (bool(e.get('inactive')),
                                                                                 (e.get('name') or '').upper()))


@transaction.atomic
def importar_da_solides(escala, autor=None):
    """Cria (ou atualiza) o molde (grupo sem loja) de uma escala da Sólides; devolve (molde, criado).

    Desde 09/12/2026 os grupos de loja ligados a esta escala também são atualizados: grupo ligado é, por
    definição, igual à escala da Sólides (mudar o horário dele desliga — ``desligar_se_mudou``).
    """
    modelo = ModeloEscala.objects.filter(tangerino_id=escala['id'], setor__isnull=True).first()
    criado = modelo is None
    if criado:
        modelo = ModeloEscala(tangerino_id=escala['id'], origem='solides', criado_por=autor)
    _aplicar_escala(modelo, escala, autor, nome=True)
    for grupo in ModeloEscala.objects.filter(tangerino_id=escala['id'], setor__isnull=False):
        _aplicar_escala(grupo, escala, autor, nome=False, ativo_da_loja=True)
    return modelo, criado


def _aplicar_escala(modelo, escala, autor, nome=True, ativo_da_loja=False):
    """Opções e dias de uma escala da Sólides em ``modelo`` (o nome só no molde).

    ``ativo_da_loja``: no grupo de loja o "inativo" é decisão da loja; a Sólides só desliga, nunca religa.
    """
    if nome or not modelo.nome:
        modelo.nome = (escala.get('name') or f"Escala {escala['id']}")[:120]
    modelo.padrao_empresa = bool(escala.get('standard'))
    modelo.ignorar_feriado = bool(escala.get('ignoreHoliday'))
    modelo.intervalo_pre_assinalado = bool(escala.get('preAssignedInterval'))
    modelo.intrajornada_na_folha = bool(escala.get('showIntradayInTimeSheet'))
    modelo.inativo = (modelo.inativo or bool(escala.get('inactive'))) if ativo_da_loja else bool(escala.get('inactive'))
    modelo.atualizado_por = autor
    modelo.semanas = 1  # a escala da Sólides é de uma semana só
    modelo.save()
    modelo.dias.all().delete()
    novos = []
    for linha in escala.get('workScheduleTimetableList') or []:
        dia = SOLIDES_PARA_DIA.get(linha.get('day'))
        if dia is None:
            continue
        novos.append(ModeloEscalaDia(
            modelo=modelo, dia_semana=dia,
            entrada1=_hora(linha.get('startShift1')), saida1=_hora(linha.get('endShift1')),
            entrada2=_hora(linha.get('startShift2')), saida2=_hora(linha.get('endShift2')),
            entrada3=_hora(linha.get('startShift3')), saida3=_hora(linha.get('endShift3')),
            intervalo_inicio=_hora(linha.get('startMainInterval')), intervalo_fim=_hora(linha.get('endMainInterval')),
            pre_assinalado_1_2=bool(linha.get('intervalPreAssigned1And2')),
            pre_assinalado_2_3=bool(linha.get('intervalPreAssigned2And3'))))
    ModeloEscalaDia.objects.bulk_create(novos)
    return modelo


def pessoas_pela_solides(autor=None, so_sem_modelo=True, sem_carga=None):
    """Liga cada pessoa ao modelo da escala que ela tem hoje na Sólides (``currentWorkSchedule``).

    Só entra quem tem o cadastro ligado ao funcionário da Sólides e cuja escala de lá já foi importada.
    Com ``so_sem_modelo``, quem já tem modelo escolhido no portal fica como está. Devolve quantos ligou.
    Escala da Sólides fora da carga exigida da loja não vira grupo (14/12/2026): o nome da pessoa vai para a
    lista ``sem_carga``, se vier uma.
    """
    from django.contrib.auth import get_user_model

    from .client import listar_funcionarios
    # Grupos por loja (09/12/2026): cada pessoa vai para o grupo da loja dela ligado à escala; se a loja ainda
    # não tem, ele nasce do molde (a escala importada, sem loja).
    moldes = {m.tangerino_id: m for m in ModeloEscala.objects.filter(setor__isnull=True).exclude(tangerino_id=None)}
    grupos = {(m.setor_id, m.tangerino_id): m for m in ModeloEscala.objects.filter(setor__isnull=False, inativo=False)
              .exclude(tangerino_id=None).order_by('-pk')}
    usuarios = {u.tangerino_employee_id: u for u in get_user_model().objects.filter(is_active=True)
                .exclude(tangerino_employee_id=None)}
    ja = set(ModeloEscalaPessoa.objects.values_list('colaborador_id', flat=True))
    ligados = 0
    for f in listar_funcionarios(usar_cache=False):
        u = usuarios.get(f.get('id'))
        escala = (f.get('currentWorkSchedule') or {}).get('id')
        if not u or not u.sector_id or (so_sem_modelo and u.pk in ja):
            continue
        modelo = grupos.get((u.sector_id, escala))
        if modelo is None:
            molde = moldes.get(escala)
            if molde is None:
                continue
            if erros_da_carga(molde, u.sector):
                if sem_carga is not None:
                    sem_carga.append(u.get_full_name() or u.username)
                continue
            modelo = _clonar(molde, u.sector_id, autor, tangerino_id=escala)
            grupos[(u.sector_id, escala)] = modelo
        ModeloEscalaPessoa.objects.update_or_create(colaborador=u, defaults={'modelo': modelo, 'definido_por': autor})
        ligados += 1
    return ligados


# ─── Gravação do modelo pela tela ────────────────────────────────────────────

def prefixo_da_semana(n):
    """Campos do formulário: a semana 1 mantém ``d<dia>_``; as do revezamento usam ``s<n>d<dia>_``."""
    return 'd' if n == 1 else f's{n}d'


def salvar_dias(modelo, post):
    """Lê os dias do formulário (``d<0..6>_*`` e, no revezamento, ``s<n>d<0..6>_*``) e grava.

    Grava as ``modelo.n_semanas`` semanas (as que sobrarem de antes são apagadas). Devolve a lista de erros
    (vazia = gravou).
    """
    from django.utils.dateparse import parse_time

    erros, novos = [], []
    n_semanas = modelo.n_semanas
    for semana in range(1, n_semanas + 1):
        pre_semana = prefixo_da_semana(semana)
        rotulo = f'Semana {semana} · ' if n_semanas > 1 else ''
        for dia, nome_dia in ModeloEscalaDia.DIAS:
            nome = rotulo + nome_dia
            p = f'{pre_semana}{dia}_'
            feriado = post.get(p + 'feriado') == 'on'  # só identifica o dia (11/12/2026)
            if post.get(p + 'folga') == 'on':
                novos.append(ModeloEscalaDia(modelo=modelo, semana=semana, dia_semana=dia, folga=True,
                                             feriado=feriado))
                continue
            campos = {c: parse_time(post.get(p + c) or '') for c in ('entrada1', 'saida1', 'entrada2', 'saida2',
                                                                        'entrada3', 'saida3', 'intervalo_inicio',
                                                                        'intervalo_fim')}
            for n in ('1', '2', '3'):
                if bool(campos['entrada' + n]) != bool(campos['saida' + n]):
                    erros.append(f'{nome}: o {n}º turno precisa de entrada e saída.')
            if campos['entrada2'] and not campos['entrada1']:
                erros.append(f'{nome}: preencha o 1º turno antes do 2º.')
            if campos['entrada3'] and not campos['entrada2']:
                erros.append(f'{nome}: preencha o 2º turno antes do 3º.')
            if bool(campos['intervalo_inicio']) != bool(campos['intervalo_fim']):
                erros.append(f'{nome}: o intervalo principal precisa de início e fim.')
            if not campos['entrada1']:
                novos.append(ModeloEscalaDia(modelo=modelo, semana=semana, dia_semana=dia, folga=True,
                                             feriado=feriado))
                continue
            novos.append(ModeloEscalaDia(modelo=modelo, semana=semana, dia_semana=dia, folga=False, feriado=feriado,
                                         pre_assinalado_1_2=post.get(p + 'pre_1_2') == 'on',
                                         pre_assinalado_2_3=post.get(p + 'pre_2_3') == 'on', **campos))
    if erros:
        return erros
    with transaction.atomic():
        modelo.dias.all().delete()
        ModeloEscalaDia.objects.bulk_create(novos)
    return []


def celula_curta(modelo, dia, semana=1):
    """Um dia do grupo para o cartão: {'dia': 'seg', 'folga': bool, 'texto': '08–17'} (horas cheias sem :00)."""
    x = modelo.dias_por_semana(semana).get(dia)
    if x is None or x.folga or not x.turnos():
        return {'dia': DIAS_CURTOS[dia], 'folga': True, 'texto': 'folga'}
    turnos = x.turnos()
    curto = lambda t: t.strftime('%H') if t.minute == 0 else t.strftime('%H:%M')  # noqa: E731
    return {'dia': DIAS_CURTOS[dia], 'folga': False, 'texto': f'{curto(turnos[0][0])}–{curto(turnos[-1][1])}',
            'inicio': curto(turnos[0][0]), 'fim': curto(turnos[-1][1]), 'horas': x.minutos / 60}


def resumo_semana(modelo, semana=None):
    """'seg–sex 08:00–17:00 · sáb 08:00–12:00 · dom folga' (dias iguais seguidos juntos).

    Revezamento sem ``semana`` escolhida: 'Semana 1: … | Semana 2: …'.
    """
    if semana is None:
        if modelo.n_semanas == 1:
            return resumo_semana(modelo, 1)
        return ' | '.join(f'Semana {n}: {resumo_semana(modelo, n)}' for n in range(1, modelo.n_semanas + 1))
    por_dia = modelo.dias_por_semana(semana)
    textos = []
    for d in range(7):
        x = por_dia.get(d)
        textos.append('folga' if (x is None or x.folga or not x.turnos())
                      else ' · '.join(f'{_hm(a)}–{_hm(b)}' for a, b in x.turnos()))
    partes, i = [], 0
    while i < 7:
        j = i
        while j + 1 < 7 and textos[j + 1] == textos[i]:
            j += 1
        dias = DIAS_CURTOS[i] if i == j else f'{DIAS_CURTOS[i]}–{DIAS_CURTOS[j]}'
        partes.append(f'{dias} {textos[i]}')
        i = j + 1
    return ' · '.join(partes)



# ─── Gravar na Sólides (09/12/2026) ──────────────────────────────────────────
# A API cria escala (POST /work-schedule/register; não altera nem apaga) e troca a escala de uma pessoa a
# partir de uma data (POST /employee-work-schedule/register). Nasce desligado
# (ConfiguracaoTangerino.escala_solides_ativo) e só o DP (ou o SUPERADMIN) grava. Tudo vai para o
# EnvioEscalaSolides, com o que foi mandado e o que voltou.

DIA_PARA_SOLIDES = {v: k for k, v in SOLIDES_PARA_DIA.items()}


def gravacao_ligada():
    return bool(ConfiguracaoTangerino.get().escala_solides_ativo)


def pode_gravar(user, setor_id=None):
    """Chave ligada e "Envio para a Sólides: editar" (DP, SUPERADMIN ou liberação) na loja do grupo.

    Sem loja (molde da Sólides), só quem tem o envio na rede toda.
    """
    if not gravacao_ligada():
        return False
    from .escala import TODAS, lojas_permitidas
    lojas = lojas_permitidas(user, 'solides', 'editar')
    return lojas == TODAS or (setor_id is not None and setor_id in lojas)


def _millis(t):
    return (t.hour * 60 + t.minute) * 60000 if t else None


def corpo_da_escala(modelo):
    """O modelo no formato do POST /work-schedule/register. Dia de folga não vai (é assim na Sólides).

    Só a semana 1: a Sólides recebe escala de uma semana (o revezamento não vai pela API).
    """
    dias = []
    for d in modelo.dias.filter(semana=1).order_by('dia_semana'):
        if d.folga or not d.turnos():
            continue
        linha = {'day': DIA_PARA_SOLIDES[d.dia_semana]}
        for n in (1, 2, 3):
            a, b = getattr(d, f'entrada{n}'), getattr(d, f'saida{n}')
            if a and b:
                linha[f'startShift{n}'], linha[f'endShift{n}'] = _millis(a), _millis(b)
        if d.intervalo_inicio and d.intervalo_fim:
            linha['startMainInterval'], linha['endMainInterval'] = _millis(d.intervalo_inicio), _millis(d.intervalo_fim)
        linha['intervalPreAssigned1And2'] = bool(d.pre_assinalado_1_2)
        linha['intervalPreAssigned2And3'] = bool(d.pre_assinalado_2_3)
        dias.append(linha)
    return {'name': modelo.nome, 'standard': bool(modelo.padrao_empresa), 'ignoreHoliday': bool(modelo.ignorar_feriado),
            'preAssignedInterval': bool(modelo.intervalo_pre_assinalado),
            'showIntradayInTimeSheet': bool(modelo.intrajornada_na_folha), 'workScheduleTimetableList': dias}


def _registrar(tipo, autor, modelo=None, colaborador=None, escala_id=None, inicio=None, ok=False, enviado=None,
               resposta=''):
    from .models import EnvioEscalaSolides
    return EnvioEscalaSolides.objects.create(tipo=tipo, autor=autor, modelo=modelo, colaborador=colaborador,
                                             tangerino_escala_id=escala_id, inicio=inicio, ok=ok,
                                             enviado=enviado or {}, resposta=str(resposta)[:4000])


def criar_na_solides(modelo, autor):
    """Cria na Sólides a escala do modelo e liga o modelo a ela. Devolve (ok, mensagem)."""
    from . import client
    from .models import EnvioEscalaSolides

    from .aprovacao_escala import trava_da_solides
    if trava_da_solides(modelo):
        return False, trava_da_solides(modelo)
    if not pode_gravar(autor, modelo.setor_id):
        return False, 'A gravação de escala na Sólides está desligada ou você não é do DP.'
    if modelo.tangerino_id:
        return False, 'Este modelo já está ligado a uma escala da Sólides (a API não altera escala existente).'
    if modelo.n_semanas > 1:
        return False, (f'Este grupo reveza {modelo.n_semanas} semanas e a API da Sólides só cria escala de uma '
                       'semana. Crie o revezamento direto na Sólides e ligue o grupo a ele.')
    dias = [d for d in modelo.dias.all() if not d.folga and d.turnos()]
    if not dias:
        return False, 'O modelo não tem nenhum dia de trabalho.'
    for d in dias:
        for a, b in d.turnos():
            if b <= a:
                return False, (f'{d.get_dia_semana_display()}: turno que passa da meia-noite. '
                               'Crie esta escala direto na Sólides e ligue o modelo a ela.')
    # Grupos de lojas diferentes com os mesmos horários usam a mesma escala da Sólides (09/12/2026).
    minha = assinatura(modelo)
    for outro in (ModeloEscala.objects.exclude(pk=modelo.pk).exclude(tangerino_id=None)
                  .prefetch_related('dias').order_by('setor_id', 'pk')):
        if assinatura(outro) == minha:
            ModeloEscala.objects.filter(pk=modelo.pk).update(tangerino_id=outro.tangerino_id, atualizado_por=autor)
            modelo.tangerino_id = outro.tangerino_id
            _registrar(EnvioEscalaSolides.CRIAR, autor, modelo, escala_id=outro.tangerino_id, ok=True,
                       enviado={'reaproveitada_de': outro.pk}, resposta='reaproveitada')
            return True, (f'Ligado à escala "{outro.nome}" da Sólides (#{outro.tangerino_id}), '
                          'que já tem estes horários.')
    try:
        existentes = {(e.get('name') or '').strip().upper(): e['id'] for e in escalas_da_solides()}
    except client.TangerinoError as exc:
        return False, f'Não consegui ler as escalas da Sólides: {exc}'
    if modelo.nome.strip().upper() in existentes:
        return False, (f'Já existe na Sólides uma escala chamada "{modelo.nome}" '
                       f'(#{existentes[modelo.nome.strip().upper()]}). Ligue o modelo a ela ou mude o nome.')
    corpo = corpo_da_escala(modelo)
    try:
        resposta = client.criar_escala(corpo)
    except client.TangerinoError as exc:
        _registrar(EnvioEscalaSolides.CRIAR, autor, modelo, enviado=corpo, resposta=exc)
        return False, f'A Sólides recusou: {exc}'
    novo_id = (resposta or {}).get('id') if isinstance(resposta, dict) else None
    _registrar(EnvioEscalaSolides.CRIAR, autor, modelo, escala_id=novo_id, ok=bool(novo_id), enviado=corpo,
               resposta=resposta)
    if not novo_id:
        return False, 'A Sólides respondeu sem o número da escala criada: confira lá antes de tentar de novo.'
    ModeloEscala.objects.filter(pk=modelo.pk).update(tangerino_id=novo_id, atualizado_por=autor)
    modelo.tangerino_id = novo_id
    return True, f'Escala "{modelo.nome}" criada na Sólides (#{novo_id}).'


def trocar_na_solides(modelo, inicio, autor):
    """Passa as pessoas do modelo para a escala dele na Sólides a partir de ``inicio``.

    Pula quem não tem cadastro ligado à Sólides e quem já está nessa escala. Devolve (trocadas, puladas, erros).
    """
    from django.utils import timezone as tz

    from . import client
    from .models import EnvioEscalaSolides

    from .aprovacao_escala import trava_da_solides
    if trava_da_solides(modelo):
        return 0, 0, [trava_da_solides(modelo)]
    if not pode_gravar(autor, modelo.setor_id):
        return 0, 0, ['A gravação de escala na Sólides está desligada ou você não é do DP.']
    if not modelo.tangerino_id:
        return 0, 0, ['O modelo ainda não tem escala na Sólides: crie ou ligue antes.']
    if inicio < tz.localdate():
        return 0, 0, ['A data de início não pode ser no passado (mexeria em folha já apurada).']
    try:
        atual = {f.get('id'): (f.get('currentWorkSchedule') or {}).get('id')
                 for f in client.listar_funcionarios(usar_cache=False)}
    except client.TangerinoError as exc:
        return 0, 0, [f'Não consegui ler os funcionários da Sólides: {exc}']
    trocadas, puladas, erros = 0, 0, []
    for ligacao in modelo.pessoas.select_related('colaborador'):
        u = ligacao.colaborador
        emp = u.tangerino_employee_id
        if not emp or atual.get(emp) == modelo.tangerino_id:
            puladas += 1
            continue
        enviado = {'employeeId': emp, 'workScheduleId': modelo.tangerino_id, 'startDate': inicio.isoformat()}
        try:
            resposta = client.trocar_escala_funcionario(emp, modelo.tangerino_id, inicio)
        except client.TangerinoError as exc:
            _registrar(EnvioEscalaSolides.TROCAR, autor, modelo, u, modelo.tangerino_id, inicio, False, enviado, exc)
            erros.append(f'{u.get_full_name() or u.username}: {exc}')
            continue
        _registrar(EnvioEscalaSolides.TROCAR, autor, modelo, u, modelo.tangerino_id, inicio, True, enviado,
                   resposta if not isinstance(resposta, dict) else {k: resposta.get(k) for k in ('id', 'startDate')})
        trocadas += 1
    return trocadas, puladas, erros


# ─── Grupos de escala por loja (09/12/2026) ─────────────────────────────────

# Cores dos grupos (10/12/2026): "grupos de colaboradores estabelecendo folgas conjuntas, identificados por
# cores diferentes". Dez tons fortes, legíveis com texto branco e no tema escuro.
PALETA = ['#0E7490', '#7C3AED', '#DB2777', '#EA580C', '#16A34A', '#2563EB', '#CA8A04', '#DC2626', '#0D9488',
          '#4F46E5']


def cor_livre(setor_id, ignorar_pk=None):
    """A primeira cor da paleta que nenhum grupo ativo da loja usa (todas usadas: a menos usada)."""
    qs = ModeloEscala.objects.filter(setor_id=setor_id, inativo=False)
    if ignorar_pk:
        qs = qs.exclude(pk=ignorar_pk)
    usadas = [m.cor_exibida for m in qs.only('id', 'cor')] if setor_id else []
    return min(PALETA, key=lambda c: (usadas.count(c), PALETA.index(c)))


def pessoas_elegiveis(setor_id):
    """Quem pode entrar num grupo da loja ``setor_id``: PADRÃO, ativo, com ela como setor principal.

    GG e GO entram também (10/12/2026): a folga deles fica na escala, como a de todo mundo.
    """
    from django.contrib.auth import get_user_model

    if not setor_id:
        return get_user_model().objects.none()
    return (get_user_model().objects.filter(hierarchy='PADRAO', is_active=True, sector_id=setor_id)
            .select_related('sector').distinct().order_by('first_name', 'last_name'))


def mudou_de_loja(modelo):
    """Ids das pessoas do grupo cujo setor principal não é mais a loja do grupo."""
    if not modelo.setor_id:
        return set()
    return set(modelo.pessoas.exclude(colaborador__sector_id=modelo.setor_id)
               .values_list('colaborador_id', flat=True))


@transaction.atomic
def copiar_para_lojas(modelo, setor_ids, autor, sem_carga=None):
    """Cria um grupo igual (dias e opções, sem pessoas e sem escala da Sólides) em cada loja.

    Pula a loja que já tem um grupo com o mesmo nome. Devolve (grupos criados, nomes das lojas puladas).
    A loja cuja carga exigida não é a deste grupo também fica sem a cópia (14/12/2026); o nome dela vai para a
    lista ``sem_carga``, se vier uma.
    """
    from users.models import Sector
    criados, pulados = [], []
    dias = list(modelo.dias.all())
    for setor in Sector.objects.filter(pk__in=list(setor_ids)).order_by('name'):
        if setor.pk == modelo.setor_id or ModeloEscala.objects.filter(setor=setor, nome__iexact=modelo.nome).exists():
            pulados.append(setor.name)
            continue
        if erros_da_carga(modelo, setor):
            if sem_carga is not None:
                sem_carga.append(setor.name)
            continue
        criados.append(_clonar(modelo, setor.pk, autor, dias=dias))
    return criados, pulados


def _clonar(modelo, setor_id, autor, tangerino_id=None, dias=None):
    """Um grupo igual a ``modelo`` (opções e dias, sem pessoas) na loja ``setor_id``."""
    novo = ModeloEscala.objects.create(
        nome=modelo.nome, descricao=modelo.descricao, setor_id=setor_id, tangerino_id=tangerino_id,
        origem='solides' if tangerino_id else 'portal',
        padrao_empresa=modelo.padrao_empresa, ignorar_feriado=modelo.ignorar_feriado,
        intervalo_pre_assinalado=modelo.intervalo_pre_assinalado,
        intrajornada_na_folha=modelo.intrajornada_na_folha, semanas=modelo.n_semanas,
        ciclo_inicio=modelo.ciclo_inicio, criado_por=autor, atualizado_por=autor)
    ModeloEscalaDia.objects.bulk_create([ModeloEscalaDia(
        modelo=novo, semana=d.semana or 1, dia_semana=d.dia_semana, folga=d.folga, feriado=d.feriado,
        entrada1=d.entrada1, saida1=d.saida1,
        entrada2=d.entrada2, saida2=d.saida2, entrada3=d.entrada3, saida3=d.saida3,
        intervalo_inicio=d.intervalo_inicio, intervalo_fim=d.intervalo_fim,
        pre_assinalado_1_2=d.pre_assinalado_1_2, pre_assinalado_2_3=d.pre_assinalado_2_3)
        for d in (dias if dias is not None else modelo.dias.all())])
    return novo


# Carga exigida das lojas (10/12/2026): "Lojas do ES 40 horas, lojas do RJ e SP 42 horas". O estado vem do
# ADABAS da loja (acess.servicos.uf_da_loja); loja sem ADABAS fica sem carga exigida.
CARGA_POR_UF = {'ES': 40, 'RJ': 42, 'SP': 42}
# Lojas novas de SP ainda sem ADABAS no cadastro (14/12/2026); com o ADABAS preenchido, é ele que vale.
UF_SEM_ADABAS = {'LOJA GRAJAU': 'SP', 'LOJA LARGO DO JAPONES': 'SP'}


def carga_exigida(setor):
    """(horas, UF) que a loja exige por semana, ou (None, '') quando o estado da loja não é conhecido."""
    from acess.servicos import norm, uf_da_loja
    uf = (uf_da_loja(setor) or UF_SEM_ADABAS.get(norm(setor.name), '')) if setor else ''
    return CARGA_POR_UF.get(uf), uf


def _hmin(minutos):
    h, m = divmod(abs(minutos), 60)
    return f'{h}h{m:02d}' if h and m else (f'{h}h' if h or not m else f'{m}min')


def erros_da_carga(modelo, setor=None):
    """O que falta para o grupo ter a carga exigida da loja, "nem mais e nem menos" (14/12/2026).

    Cada semana do revezamento precisa fechar a carga, no minuto: a média esconderia uma semana de 50h. Devolve
    uma frase por semana errada; vazio = certo, ou loja sem estado conhecido. ``setor``: compara com outra loja.
    """
    exigida, uf = carga_exigida(setor or modelo.setor)
    if not exigida:
        return []
    erros = []
    for n in range(1, modelo.n_semanas + 1):
        tem = modelo.minutos_da_semana(n)
        dif = tem - exigida * 60
        if dif:
            rotulo = f'Semana {n}: ' if modelo.n_semanas > 1 else ''
            erros.append(f'{rotulo}{_hmin(tem)}, {_hmin(dif)} a {"mais" if dif > 0 else "menos"} que as {exigida}h ({uf})')
    return erros


def horarios_do_grupo(modelo):
    """Os horários do grupo, semana a semana (sem a marca de feriado), para saber se a edição mexeu neles."""
    return modelo.n_semanas, sorted(
        (d.semana or 1, d.dia_semana, tuple(d.turnos()), d.intervalo_inicio, d.intervalo_fim)
        for d in modelo.dias.all() if (d.semana or 1) <= modelo.n_semanas and not d.folga and d.turnos())


def lojas_fechadas():
    """Ids das lojas que não existem mais: fora da escala (``EscalaConfig.lojas_fechadas``)."""
    from .models import EscalaConfig
    return set(EscalaConfig.lojas_fechadas.through.objects.values_list('sector_id', flat=True))


def assinatura(modelo):
    """Os horários e as opções do grupo (sem o nome), para comparar com outro grupo ou com o que era antes."""
    import json
    corpo = corpo_da_escala(modelo)
    corpo.pop('name', None)
    if modelo.n_semanas > 1:  # revezamento: as outras semanas e o início do ciclo também contam
        corpo['semanas'] = modelo.n_semanas
        corpo['ciclo_inicio'] = modelo.ciclo_inicio.isoformat() if modelo.ciclo_inicio else ''
        corpo['outras'] = [[d.dia_semana, d.semana, d.folga, *[str(getattr(d, c) or '') for c in (
            'entrada1', 'saida1', 'entrada2', 'saida2', 'entrada3', 'saida3', 'intervalo_inicio', 'intervalo_fim')]]
            for d in modelo.dias.filter(semana__gt=1).order_by('semana', 'dia_semana')]
    return json.dumps(corpo, sort_keys=True)


def desligar_se_mudou(modelo, antes, tangerino_antes, autor=None):
    """Grupo ligado à Sólides cujos horários/opções mudaram deixa de estar ligado (09/12/2026).

    Grupo ligado espelha a escala da Sólides; com horário diferente, "Trocar na Sólides" mandaria as pessoas
    para a escala errada. Só desliga se a ligação não foi trocada à mão no mesmo salvar. Devolve True se desligou.
    """
    if not modelo.tangerino_id or modelo.tangerino_id != tangerino_antes or antes is None:
        return False
    if assinatura(modelo) == antes:
        return False
    ModeloEscala.objects.filter(pk=modelo.pk).update(tangerino_id=None, atualizado_por=autor)
    modelo.tangerino_id = None
    return True


# Lojas sem escala e a escala unida da loja em /ponto/escala/grupos/ (11/12/2026). Pedido: "Mostre a quantidade e
# quais lojas ainda Não tem escalas, e monte uma visão para ver as escalas unidas dos grupos da mesma loja de forma
# dinamica interativa e moderna".
def e_loja(setor):
    """Loja = setor com ADABAS ou com nome começando por "Loja" (a mesma regra do Quadro de HC)."""
    from quadro_hc.servicos import e_loja as _e_loja
    return bool(setor) and _e_loja(setor)


def lojas_sem_escala(ver):
    """As lojas que ``ver`` alcança e que ainda não têm escala: nenhum grupo ativo com horário.

    Devolve {'total', 'com', 'sem': [{'loja', 'situacao', 'grupos', 'equipe'}], 'pct'} — ``situacao`` é
    'sem_grupo' (nenhum grupo ativo) ou 'sem_horario' (tem grupo, mas nenhum dia com horário); ``equipe`` é
    quem pode entrar num grupo da loja (as mesmas pessoas de ``pessoas_elegiveis``).
    """
    from django.contrib.auth import get_user_model
    from django.db.models import Count

    from users.models import Sector

    from .escala import TODAS

    setores = Sector.objects.exclude(pk__in=lojas_fechadas()).order_by('name')
    if ver != TODAS:
        setores = setores.filter(pk__in=ver or [])
    lojas = [s for s in setores if e_loja(s)]
    ids = [s.pk for s in lojas]
    grupos = dict(ModeloEscala.objects.filter(inativo=False, setor_id__in=ids).values('setor_id')
                  .annotate(n=Count('id')).values_list('setor_id', 'n'))
    com_horario = set(ModeloEscalaDia.objects.filter(modelo__inativo=False, modelo__setor_id__in=ids, folga=False,
                                                     entrada1__isnull=False, saida1__isnull=False)
                      .values_list('modelo__setor_id', flat=True).distinct())
    equipe = dict(get_user_model().objects.filter(hierarchy='PADRAO', is_active=True, sector_id__in=ids)
                  .values('sector_id').annotate(n=Count('id')).values_list('sector_id', 'n'))
    sem = [{'loja': s, 'nome': re.sub(r'^\s*loja\s+', '', s.name, flags=re.I) or s.name,
            'situacao': 'sem_horario' if grupos.get(s.pk) else 'sem_grupo', 'grupos': grupos.get(s.pk, 0),
            'equipe': equipe.get(s.pk, 0)} for s in lojas if s.pk not in com_horario]
    total = len(lojas)
    return {'total': total, 'com': total - len(sem), 'sem': sem,
            'n_sem_grupo': sum(1 for x in sem if x['situacao'] == 'sem_grupo'),
            'n_sem_horario': sum(1 for x in sem if x['situacao'] == 'sem_horario'),
            'pct': round(100 * (total - len(sem)) / total) if total else 0}


def _minutos(t):
    return t.hour * 60 + t.minute


def dados_visao_unida(modelos):
    """Os grupos ativos com loja e algum horário, prontos para a escala unida (JSON): horários em minutos do dia
    por semana do revezamento. Dia que não vem é folga. ``ciclo`` é a segunda-feira em que vale a semana 1.

    Usa o que já veio com os grupos (``dias`` e ``pessoas`` com colaborador): nenhuma consulta a mais.
    """
    from datetime import timedelta

    saida = []
    for m in modelos:
        if m.inativo or not m.setor_id:
            continue
        semanas, folga_de_feriado = {}, {}
        for d in m.dias.all():
            n = d.semana or 1
            if n > m.n_semanas:
                continue
            if d.folga or not d.turnos():
                if d.feriado:  # folga por ser feriado: o calendário diz "feriado", não "folga"
                    folga_de_feriado.setdefault(str(n), []).append(d.dia_semana)
                continue
            turnos = []
            for a, b in d.turnos():
                i, f = _minutos(a), _minutos(b)
                turnos.append([i, f + 1440 if f < i else f])  # virada da meia-noite segue no mesmo dia
            ii, fi = d.intervalo_inicio, d.intervalo_fim
            intervalo = None
            if ii and fi and fi > ii and any(a <= ii and fi <= b for a, b in d.turnos() if b > a):
                intervalo = [_minutos(ii), _minutos(fi)]
            semanas.setdefault(str(n), {})[str(d.dia_semana)] = {'t': turnos, 'i': intervalo}
            if d.feriado:
                semanas[str(n)][str(d.dia_semana)]['f'] = True
        if not semanas:  # grupo sem horário nenhum: só ocuparia uma linha de "folga" a semana toda
            continue
        base = m.ciclo_inicio or ModeloEscala.REFERENCIA_CICLO
        base = base - timedelta(days=base.weekday())
        membros = sorted((p.colaborador.get_full_name() or p.colaborador.username).strip() for p in m.pessoas.all())
        saida.append({'id': m.pk, 'nome': m.nome, 'cor': m.cor_exibida, 'loja': m.setor_id, 'loja_nome': m.setor.name,
                      'pessoas': len(membros), 'membros': membros, 'semanas': m.n_semanas, 'ciclo': base.isoformat(),
                      'horas': round(m.horas_semana, 1), 'dias': semanas, 'feriados': folga_de_feriado})
    return saida
