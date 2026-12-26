"""Parcial diária das fibras no WhatsApp, no grupo "Gestão de Fibra" (/fibras/acompanhamento/).

Pedidos: 21/12/2026 "Pare as mensagens, mande somente 1 resumo diario"; 23/12/2026, em áudio: "uma parcial mais
estruturada e mais simples, com a quantidade de vendas canceladas, a quantidade de vendas agendadas do dia e, no dia
seguinte, pegar aquela quantidade de vendas agendadas do dia anterior que foram instaladas, que foram pra canceladas e
assim por diante [...] unindo as informações do dia anterior com um novo dia" e "pode ser as 18h no final do dia".

* **Uma mensagem por dia**, às 18h (``core.agendador_diario``, que garante uma execução por dia mesmo com vários
  servidores no mesmo banco). Nada sai na hora em que o status muda.
* **O que vai**: canceladas hoje, agendadas para hoje com o desfecho, as do último dia com agenda com o desfecho de
  agora, quantas estão agendadas para amanhã e o mês (26/12/2026): vendidas, instaladas, canceladas, agendadas e
  pendentes, com os tipos de pendente. Só números: sem cliente, sem documento.
* **Agendadas de um dia**: as que estão com aquela data (a que já tinha caído antes do dia não conta) e as que estavam
  e mudaram de data. A lista fica guardada em ``ParcialFibras`` porque a Esteira troca a data sem deixar histórico.
* Vale para todas as vendas do /fibras, de qualquer mês.
* Envio que falha levanta erro (o agendador registra). Canal: Evolution (``core.evolution.enviar_texto``), que já
  bloqueia processo de teste. Nos testes só roda com ``RC_TESTE_AVISO_FIBRAS=1``.
"""
import logging
import os
from collections import Counter
from datetime import date, timedelta

from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

GRUPO_PADRAO = '120363408977177102'
COMECA_EM = date(2026, 12, 24)       # em 23/12 o resumo antigo já tinha saído às 8h: não manda dois no mesmo dia
VESPERA_ATE = 10                     # quantos dias para trás procurar o último dia com agenda
PROXIMA_ATE = 10
DIAS = ('seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom')
MESES = ('janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro')


def grupo():
    gid = (getattr(settings, 'FIBRAS_GRUPO_ACOMPANHAMENTO', '') or GRUPO_PADRAO).strip()
    return gid if '@' in gid else f'{gid}@g.us'


def ligado():
    from core.utils import processo_de_teste
    return not processo_de_teste() or os.environ.get('RC_TESTE_AVISO_FIBRAS') == '1'


def _guardada(dia):
    """Os ids guardados para o dia. Sem a tabela (migração pendente), segue só com o cadastro."""
    from .models import ParcialFibras
    try:
        with transaction.atomic():
            return set(ParcialFibras.objects.filter(dia=dia).values_list('agendadas', flat=True).first() or [])
    except DatabaseError as exc:
        logger.warning('Parcial das fibras: agenda guardada de %s não lida: %s', dia, exc)
        return set()


def _guardar(dia, ids, **campos):
    from .models import ParcialFibras
    try:
        with transaction.atomic():
            ParcialFibras.objects.update_or_create(dia=dia, defaults={'agendadas': sorted(ids), **campos})
    except DatabaseError as exc:
        logger.warning('Parcial das fibras: agenda de %s não guardada: %s', dia, exc)


def agendadas_para(dia):
    """Ids das vendas que estavam agendadas para o dia, mesmo que depois tenham mudado de data ou de status."""
    from .models import Fibra, FibraStatusHistory
    desde = FibraStatusHistory.objects.filter(alterado_em__date__gte=dia)
    com_a_data = dict(Fibra.objects.filter(data_agendamento=dia).values_list('pk', 'status'))
    movidas = {}
    for pk, status in desde.filter(retorno__startswith=f'Agendamento alterado na lista: {dia:%d/%m/%Y} para') \
            .values_list('fibra_id', 'status_anterior'):
        movidas.setdefault(pk, status)
    ids = _guardada(dia) | {pk for pk, st in com_a_data.items() if st in (Fibra.STATUS_AGENDADO, Fibra.STATUS_INSTALADO)} \
        | {pk for pk, st in movidas.items() if st == Fibra.STATUS_AGENDADO}
    # As que caíram no dia ou depois ainda estavam na agenda; as que já tinham caído antes, não.
    duvida = (set(com_a_data) | set(movidas)) - ids
    return ids | set(desde.filter(fibra_id__in=duvida, status_anterior=Fibra.STATUS_AGENDADO)
                     .exclude(status_novo=Fibra.STATUS_AGENDADO).values_list('fibra_id', flat=True))


def desfecho(ids, dia):
    """Como estão agora as vendas que estavam agendadas para o dia."""
    from .models import Fibra
    contas = {'Instaladas': 0, 'Canceladas': 0, 'Reagendadas': 0, 'Pendentes': 0, 'Sem baixa': 0}
    for status, data in Fibra.objects.filter(pk__in=ids).values_list('status', 'data_agendamento'):
        if status == Fibra.STATUS_INSTALADO:
            chave = 'Instaladas'
        elif status == Fibra.STATUS_CANCELADO:
            chave = 'Canceladas'
        elif status == Fibra.STATUS_AGENDADO:
            chave = 'Reagendadas' if data and data != dia else 'Sem baixa'
        else:
            chave = 'Pendentes'
        contas[chave] += 1
    return contas


ICONE = {'Instaladas': '✅', 'Canceladas': '❌', 'Reagendadas': '🔁', 'Pendentes': '⏳', 'Sem baixa': '🕒'}


def _linhas(contas):
    """Instaladas e canceladas sempre; o resto só quando há."""
    return [f'{ICONE[k]} {k}: {n}' for k, n in contas.items() if n or k in ('Instaladas', 'Canceladas')]


def _com_dia(dia):
    return f'{DIAS[dia.weekday()]}, {dia:%d/%m}'


def do_mes(hoje):
    """Como estão agora as vendas feitas no mês (pela data da venda), com os pendentes por tipo."""
    from .acompanhamento import PENDENTES
    from .models import Fibra
    por_status = Counter(Fibra.objects.filter(data_da_venda__gte=hoje.replace(day=1), data_da_venda__lte=hoje)
                         .values_list('status', flat=True))
    tipos = {rotulo.replace('Pendente', '').strip(' ()').capitalize(): por_status[st]
             for st, rotulo in Fibra.STATUS_CHOICES if st in PENDENTES and por_status[st]}
    return {'vendidas': sum(por_status.values()), 'instaladas': por_status[Fibra.STATUS_INSTALADO],
            'canceladas': por_status[Fibra.STATUS_CANCELADO], 'agendadas': por_status[Fibra.STATUS_AGENDADO],
            'pendentes': sum(tipos.values()), 'problema': por_status[Fibra.STATUS_PROBLEMA],
            'tipos_de_pendente': dict(sorted(tipos.items(), key=lambda x: -x[1]))}


def _linhas_do_mes(mes, hoje):
    linhas = [f'📊 *Vendas de {MESES[hoje.month - 1]}: {mes["vendidas"]}*']
    if not mes['vendidas']:
        return linhas
    linhas += [f'✅ Instaladas: {mes["instaladas"]}', f'❌ Canceladas: {mes["canceladas"]}',
               f'📅 Agendadas: {mes["agendadas"]}', f'⏳ Pendentes: {mes["pendentes"]}']
    linhas += [f'   • {tipo}: {n}' for tipo, n in mes['tipos_de_pendente'].items()]
    if mes['problema']:
        linhas.append(f'⚠️ Com problema: {mes["problema"]}')
    return linhas


def montar(hoje):
    """(texto, contas, {dia: ids da agenda a guardar})."""
    from .models import Fibra, FibraStatusHistory
    canceladas = (Fibra.objects.filter(status=Fibra.STATUS_CANCELADO, pk__in=FibraStatusHistory.objects.filter(
        alterado_em__date=hoje, status_novo=Fibra.STATUS_CANCELADO).exclude(
        status_anterior=Fibra.STATUS_CANCELADO).values('fibra_id')).count())
    mes = do_mes(hoje)
    de_hoje = agendadas_para(hoje)
    linhas = [f'*Fibras · Parcial de {_com_dia(hoje)}*', '',
              f'❌ *Canceladas hoje: {canceladas}*', '',
              f'📅 *Agendadas para hoje: {len(de_hoje)}*']
    contas = {'canceladas': canceladas, 'canceladas_no_mes': mes['canceladas'], 'mes': mes,
              'agendadas': len(de_hoje)}
    if de_hoje:
        contas['hoje'] = desfecho(de_hoje, hoje)
        linhas += _linhas(contas['hoje'])

    for n in range(1, VESPERA_ATE + 1):
        vespera = hoje - timedelta(days=n)
        ids = agendadas_para(vespera)
        if ids:
            como_estao = desfecho(ids, vespera)
            contas['vespera'] = {'dia': vespera.isoformat(), 'agendadas': len(ids), **como_estao}
            quando = f'ontem ({vespera:%d/%m})' if n == 1 else f'último dia com agenda ({_com_dia(vespera)})'
            linhas += ['', f'↩️ *Agendadas {"de" if n == 1 else "do"} {quando}: {len(ids)}*', '_Como estão agora:_']
            linhas += _linhas(como_estao)
            break

    proximas = {}
    for dia, pk in Fibra.objects.filter(status=Fibra.STATUS_AGENDADO, data_agendamento__gt=hoje,
                                        data_agendamento__lte=hoje + timedelta(days=PROXIMA_ATE)) \
            .values_list('data_agendamento', 'pk'):
        proximas.setdefault(dia, set()).add(pk)
    amanha = hoje + timedelta(days=1)
    contas['amanha'] = len(proximas.get(amanha, ()))
    linhas += ['', f'➡️ *Agendadas para amanhã ({amanha:%d/%m}): {contas["amanha"]}*']
    if proximas and amanha not in proximas:
        dia = min(proximas)
        linhas.append(f'Próxima agenda ({_com_dia(dia)}): {len(proximas[dia])}')
    linhas += ['', *_linhas_do_mes(mes, hoje)]
    base = (getattr(settings, 'BASE_URL', '') or '').rstrip('/')
    linhas += ['', f'🔗 {base}/fibras/acompanhamento/']
    guardar = {hoje: de_hoje, amanha: proximas.get(amanha, set())}
    if proximas:
        guardar[min(proximas)] = proximas[min(proximas)]
    return '\n'.join(linhas), contas, guardar


def resumo_diario(hoje=None):
    """Manda a parcial do dia no grupo e guarda a agenda. Devolve as contas (ou None se desligado)."""
    if not ligado():
        return None
    from core.evolution import enviar_texto

    hoje = hoje or timezone.localdate()
    texto, contas, guardar = montar(hoje)
    for dia, ids in guardar.items():
        _guardar(dia, ids)
    if hoje < COMECA_EM:
        return {'guardada': contas['agendadas'], 'aviso': f'a parcial começa em {COMECA_EM:%d/%m/%Y}'}
    ok, detalhe = enviar_texto(grupo(), texto)
    if not ok:
        raise RuntimeError(f'A parcial das fibras não saiu: {(detalhe or "")[:200]}')
    _guardar(hoje, guardar[hoje], contas=contas, enviada_em=timezone.now())
    return contas
