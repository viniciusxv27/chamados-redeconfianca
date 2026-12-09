"""Ajuste de ponto pelo portal (23/10/2026).

O colaborador pede o ajuste em /ponto (alterar o horário de uma batida, incluir uma
batida esquecida ou remover um par entrada/saída). O pedido vai para o setor que o
SUPERADMIN escolheu em /ponto/configuracao/; quem tem esse setor como setor principal
aprova (e o portal grava na Sólides), recusa, ou edita direto o ponto de qualquer
pessoa — inclusive o próprio.

Nasce desligado (``ConfiguracaoTangerino.ajustes_ativo``): mexe no ponto oficial.
"""
import json
import logging

from django.db import transaction
from django.utils import timezone

from .client import (TangerinoError, achar_marcacao, alterar_marcacao, excluir_marcacao,
                     invalidar_cache_marcacoes, justificativas_edicao, marcacoes_com_id,
                     registrar_ponto_atrasado)
from .models import ConfiguracaoTangerino, SolicitacaoAjustePonto

logger = logging.getLogger(__name__)
Sol = SolicitacaoAjustePonto


class RegraAjuste(Exception):
    """Mensagem para mostrar na tela."""


def e_superadmin(user):
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'))


def ligado(config=None):
    config = config or ConfiguracaoTangerino.get()
    return bool(config.ajustes_ativo and config.ajustes_setor_id)


def e_responsavel(user, config=None):
    """Quem aprova e edita o ponto de qualquer pessoa: o setor escolhido (setor principal) e o SUPERADMIN."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    config = config or ConfiguracaoTangerino.get()
    if not ligado(config):
        return False
    return e_superadmin(user) or (bool(user.sector_id) and user.sector_id == config.ajustes_setor_id)


def responsaveis(config=None):
    from django.contrib.auth import get_user_model
    config = config or ConfiguracaoTangerino.get()
    if not config.ajustes_setor_id:
        return []
    return list(get_user_model().objects.filter(is_active=True, sector_id=config.ajustes_setor_id))


def _notificar(usuarios, titulo, mensagem, url):
    try:
        from core.models import Notification
        Notification.objects.bulk_create([Notification(user=u, title=titulo[:200], message=mensagem,
                                                       notification_type='SYSTEM', related_url=url)
                                          for u in usuarios if u])
    except Exception:  # noqa: BLE001 — aviso nunca derruba o pedido
        logger.warning('Ajuste de ponto: aviso não enviado', exc_info=True)


def _nome(u):
    return (u.get_full_name() or u.email) if u else 'sistema'


def _local(dt):
    return timezone.localtime(dt) if dt else None


def criar(usuario, solicitante, tipo, dia, antigo=None, novo=None, motivo='', justificativa_id=None,
          justificativa_texto='', direto=False):
    """Cria o pedido. ``direto`` (setor responsável editando): aplica na Sólides na hora."""
    config = ConfiguracaoTangerino.get()
    if not ligado(config):
        raise RegraAjuste('O ajuste de ponto pelo portal está desligado.')
    if direto and not e_responsavel(solicitante, config):
        raise RegraAjuste('Só o setor responsável edita o ponto direto.')
    if not direto and usuario.pk != solicitante.pk:
        raise RegraAjuste('Você só pede ajuste do seu próprio ponto.')
    employee_id = getattr(usuario, 'tangerino_employee_id', None)
    if not employee_id:
        raise RegraAjuste(f'{_nome(usuario)} não está vinculado a um funcionário da Sólides.')
    if tipo not in dict(Sol.TIPOS):
        raise RegraAjuste('Escolha o tipo de ajuste.')
    hoje, agora = timezone.localdate(), timezone.localtime()
    if not dia or dia > hoje:
        raise RegraAjuste('Escolha um dia que já passou (ou hoje).')
    antigo, novo = _local(antigo), _local(novo)
    if tipo in (Sol.ALTERAR, Sol.EXCLUIR) and not antigo:
        raise RegraAjuste('Escolha a batida que vai mudar.')
    if tipo in (Sol.ALTERAR, Sol.INCLUIR):
        if not novo:
            raise RegraAjuste('Informe o horário certo.')
        if novo > agora:
            raise RegraAjuste('O horário certo não pode estar no futuro.')
        if (novo.date() - dia).days not in (0, 1):
            raise RegraAjuste('O horário certo precisa ser do mesmo dia (ou da madrugada seguinte).')
    if tipo == Sol.ALTERAR and antigo.replace(second=0, microsecond=0) == novo.replace(second=0, microsecond=0):
        raise RegraAjuste('O horário novo é igual ao atual.')
    if tipo == Sol.INCLUIR and not justificativa_id:
        raise RegraAjuste('Escolha a justificativa (a Sólides exige para incluir batida).')
    motivo = str(motivo or '').strip()
    if len(motivo) < 5:
        raise RegraAjuste('Conte o motivo do ajuste.')
    if antigo and Sol.objects.filter(employee_id=employee_id, status=Sol.PENDENTE, horario_antigo=antigo).exists():
        raise RegraAjuste('Já existe um pedido aguardando para esta batida.')
    sol = Sol.objects.create(usuario=usuario, employee_id=employee_id, solicitante=solicitante, direto=direto,
                             tipo=tipo, dia=dia, horario_antigo=antigo, horario_novo=novo, motivo=motivo[:1000],
                             justificativa_id=justificativa_id or None,
                             justificativa_texto=str(justificativa_texto or '')[:200])
    if direto:
        sol.decidido_por, sol.decidido_em = solicitante, timezone.now()
        sol.save(update_fields=['decidido_por', 'decidido_em'])
        aplicar(sol, solicitante)
    else:
        _notificar(responsaveis(config), 'Pedido de ajuste de ponto',
                   f'{_nome(usuario)} pediu: {sol.get_tipo_display().lower()} em {dia:%d/%m/%Y} ({sol.resumo}).',
                   '/ponto/ajustes/')
    return sol


def aplicar(sol, por):
    """Grava na Sólides. Erro da Sólides não some: o pedido fica ERRO, com a mensagem, para tentar de novo."""
    observacao = f'{sol.motivo} — ajuste pelo portal, {"editado" if sol.direto else "aprovado"} por {_nome(por)}'
    try:
        if sol.tipo == Sol.INCLUIR:
            resposta = registrar_ponto_atrasado(sol.employee_id, sol.horario_novo, sol.justificativa_id,
                                                observacao=observacao, aprovada=True)
        else:
            punch_id, _batida = achar_marcacao(sol.employee_id, sol.horario_antigo)
            sol.punch_id = punch_id
            if sol.tipo == Sol.ALTERAR:
                resposta = alterar_marcacao(sol.employee_id, punch_id, sol.horario_antigo, sol.horario_novo,
                                            observacao=observacao)
            else:
                resposta = excluir_marcacao(sol.employee_id, punch_id)
        sol.status, sol.aplicada_em = Sol.APLICADA, timezone.now()
        sol.retorno_solides = json.dumps(resposta, ensure_ascii=False, default=str)[:4000]
    except Exception as exc:  # noqa: BLE001 — TangerinoError, desligado, rede: tudo vira ERRO visível
        sol.status = Sol.ERRO
        sol.retorno_solides = f'{type(exc).__name__}: {exc}'[:4000]
        logger.warning('Ajuste de ponto %s não aplicado: %s', sol.pk, exc)
    sol.save(update_fields=['status', 'aplicada_em', 'retorno_solides', 'punch_id'])
    if sol.status == Sol.APLICADA:
        invalidar_cache_marcacoes(sol.employee_id)
        _ressincronizar(sol)
    if sol.solicitante_id and sol.solicitante_id != getattr(por, 'pk', None):
        _notificar([sol.solicitante], 'Ajuste de ponto aplicado' if sol.status == Sol.APLICADA
                   else 'Ajuste de ponto: a Sólides recusou',
                   f'{sol.get_tipo_display()} em {sol.dia:%d/%m/%Y} ({sol.resumo}).'
                   + ('' if sol.status == Sol.APLICADA else f' Motivo: {sol.retorno_solides[:200]}'), '/ponto/')
    return sol


def _ressincronizar(sol):
    """O espelho do portal (MarcacaoPonto) acompanha a Sólides; falhar aqui não desfaz o ajuste."""
    try:
        from .sync import sincronizar_periodo
        sincronizar_periodo(sol.dia, sol.dia, employee_ids=[sol.employee_id])
    except Exception:  # noqa: BLE001
        logger.warning('Ajuste de ponto %s: espelho não ressincronizado agora', sol.pk, exc_info=True)


@transaction.atomic
def aprovar(sol, por):
    sol = Sol.objects.select_for_update().get(pk=sol.pk)
    if not e_responsavel(por):
        raise RegraAjuste('Só o setor responsável aprova ajuste de ponto.')
    if sol.status not in (Sol.PENDENTE, Sol.ERRO):
        raise RegraAjuste('Este pedido já foi decidido.')
    sol.decidido_por, sol.decidido_em = por, timezone.now()
    sol.save(update_fields=['decidido_por', 'decidido_em'])
    return aplicar(sol, por)


@transaction.atomic
def recusar(sol, por, resposta):
    sol = Sol.objects.select_for_update().get(pk=sol.pk)
    if not e_responsavel(por):
        raise RegraAjuste('Só o setor responsável recusa ajuste de ponto.')
    if sol.status not in (Sol.PENDENTE, Sol.ERRO):
        raise RegraAjuste('Este pedido já foi decidido.')
    resposta = str(resposta or '').strip()
    if not resposta:
        raise RegraAjuste('Diga o motivo da recusa.')
    sol.status, sol.resposta = Sol.RECUSADA, resposta[:1000]
    sol.decidido_por, sol.decidido_em = por, timezone.now()
    sol.save(update_fields=['status', 'resposta', 'decidido_por', 'decidido_em'])
    _notificar([sol.solicitante], 'Ajuste de ponto recusado',
               f'{sol.get_tipo_display()} em {sol.dia:%d/%m/%Y} ({sol.resumo}): {resposta[:300]}', '/ponto/')
    return sol


@transaction.atomic
def cancelar(sol, por):
    sol = Sol.objects.select_for_update().get(pk=sol.pk)
    if sol.solicitante_id != por.pk or sol.status != Sol.PENDENTE:
        raise RegraAjuste('Só dá para cancelar o próprio pedido que ainda aguarda.')
    sol.status = Sol.CANCELADA
    sol.save(update_fields=['status'])
    return sol


# ── Aprovado no DP → gravado na Sólides (09/12/2026) ──────────────────────
# Pedido: "em /ponto/solicitacoes/{id}/ ao aprovar, já deve ser automaticamente ajustado na Sólides
# no /ponto/ajustes/". A solicitação ao DP traz os horários certos do dia; aqui eles viram as mesmas
# operações do /ponto/ajustes/ (incluir batida, alterar horário), comparadas com o que a Sólides tem.
# Nada é removido sozinho: remover um par é decisão do DP, na tela de ajustes.

def _minuto(dt):
    return timezone.localtime(dt).replace(second=0, microsecond=0)


def planejar(registradas, desejadas, horario_errado=False):
    """O que fazer na Sólides para o dia ter os horários ``desejadas``.

    Devolve ``[(tipo, antigo, novo)]``. Horário que já existe fica. Com a lista do dia inteira
    (tantos horários quanto as batidas, ou mais), cada batida que sobrou vira o horário certo mais
    próximo e o resto é incluído. Com uma lista menor que as batidas, a pessoa contou só o que
    faltou: inclui — ou, se o motivo foi "bati no horário errado", corrige a batida mais próxima.
    """
    sobra_r = sorted(registradas)
    sobra_d = []
    for d in sorted(desejadas):
        igual = next((r for r in sobra_r if _minuto(r) == _minuto(d)), None)
        if igual is not None:
            sobra_r.remove(igual)
        else:
            sobra_d.append(d)
    if not sobra_d:
        return []
    corrigir = bool(sobra_r) and (len(desejadas) >= len(registradas) or horario_errado)
    pares = []
    if corrigir:
        candidatos = sorted(((abs((d - r).total_seconds()), r, d) for r in sobra_r for d in sobra_d),
                            key=lambda c: c[0])
        usados_r, usados_d = set(), set()
        for _dist, r, d in candidatos:
            if r in usados_r or d in usados_d:
                continue
            usados_r.add(r); usados_d.add(d)
            pares.append((Sol.ALTERAR, r, d))
        sobra_d = [d for d in sobra_d if d not in usados_d]
    return sorted(pares + [(Sol.INCLUIR, None, d) for d in sobra_d], key=lambda op: op[2])


def _justificativa(motivo):
    """A justificativa da Sólides para incluir batida, pelo motivo que a pessoa deu."""
    import unicodedata

    def plano(t):
        return unicodedata.normalize('NFKD', str(t or '')).encode('ascii', 'ignore').decode().lower()
    alvo = 'sistema indisponivel' if motivo == 'NAO_REGISTROU' else 'esquecimento'
    itens = [j for j in justificativas_edicao() if isinstance(j, dict) and j.get('id')]
    escolhida = next((j for j in itens if alvo in plano(j.get('description'))), None) or (itens[0] if itens else None)
    if not escolhida:
        raise RegraAjuste('A Sólides não devolveu as justificativas de batida: tente de novo em instantes.')
    return escolhida['id'], str(escolhida.get('description') or '')[:200]


def aplicar_horarios_dp(origem, por):
    """Grava na Sólides os horários de uma solicitação ao DP aprovada. Devolve os ajustes criados.

    Cada operação vira um ``SolicitacaoAjustePonto`` (aparece em /ponto/ajustes/, como edição direta
    de quem aprovou). Erro da Sólides fica no ajuste (status ERRO) com a mensagem.
    """
    from datetime import datetime, time as dtime
    config = ConfiguracaoTangerino.get()
    if not ligado(config):
        raise RegraAjuste('O ajuste de ponto pelo portal está desligado (/ponto/configuracao/): lance na Sólides à mão.')
    usuario, dia = origem.colaborador, origem.data
    employee_id = getattr(usuario, 'tangerino_employee_id', None)
    if not employee_id:
        raise RegraAjuste(f'{_nome(usuario)} não está vinculado a um funcionário da Sólides: lance à mão.')
    desejadas = []
    for m in origem.marcacoes or []:
        try:
            h, mi = str(m.get('hora') or '').split(':')[:2]
            desejadas.append(timezone.make_aware(datetime.combine(dia, dtime(int(h), int(mi)))))
        except (ValueError, TypeError, AttributeError):
            raise RegraAjuste(f'Horário inválido na solicitação: {m.get("hora")!r}.')
    if not desejadas:
        raise RegraAjuste('A solicitação não tem horários.')
    if max(desejadas) > timezone.now():
        raise RegraAjuste('Há horário no futuro: lance quando ele passar.')
    try:
        batidas = marcacoes_com_id(employee_id, dia)
    except TangerinoError as exc:
        raise RegraAjuste(f'Não deu para ler o ponto na Sólides agora ({exc}). Tente de novo.')
    registradas = [timezone.localtime(p[lado]) for p in batidas for lado in ('entrada', 'saida') if p.get(lado)]
    operacoes = planejar(registradas, desejadas, horario_errado=origem.motivo_ajuste == 'HORARIO_ERRADO')
    # Tentativa anterior que deu erro: esta refaz a conta a partir do que a Sólides tem agora.
    Sol.objects.filter(origem_dp=origem, status__in=(Sol.ERRO, Sol.PENDENTE)).update(status=Sol.CANCELADA)
    if not operacoes:
        return []
    justificativa_id, justificativa_texto = (None, '')
    if any(t == Sol.INCLUIR for t, _a, _n in operacoes):
        justificativa_id, justificativa_texto = _justificativa(origem.motivo_ajuste)
    motivo = f'Solicitação ao DP #{origem.pk} ({origem.get_motivo_ajuste_display() or "ajuste"}): {origem.justificativa}'
    criados, agora = [], timezone.now()
    for tipo, antigo, novo in operacoes:
        sol = Sol.objects.create(
            usuario=usuario, employee_id=employee_id, solicitante=por, direto=True, tipo=tipo, dia=dia,
            horario_antigo=antigo, horario_novo=novo, motivo=motivo[:1000], origem_dp=origem,
            justificativa_id=justificativa_id if tipo == Sol.INCLUIR else None,
            justificativa_texto=justificativa_texto if tipo == Sol.INCLUIR else '',
            decidido_por=por, decidido_em=agora)
        criados.append(aplicar(sol, por))
    return criados
