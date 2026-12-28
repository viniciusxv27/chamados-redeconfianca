"""Tarefas que rodam uma vez por dia, num horário, sem cron.

Produção roda só gunicorn (sem cron nem celery), então o mesmo arranjo do
agendador do Tangerino (tangerino/agendador.py) vale aqui, só que genérico:

1. **Nunca segura o usuário.** A tarefa roda numa thread; a requisição segue.
2. **Roda uma vez só.** Quem ganha o dia é decidido por um UPDATE condicional
   no registro ``TarefaDiaria`` — só um worker vê uma linha afetada.
3. **Não pesa.** Cada processo só olha o banco uma vez por minuto.

Para incluir uma tarefa, acrescente-a em ``TAREFAS`` (as de horário escolhido na tela entram por
``todas_as_tarefas``). Para rodar à mão:
``python manage.py rodar_tarefa_diaria <chave>``.
"""
import importlib
import logging
import threading
from datetime import time

from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

# (chave, horário, função "modulo.funcao", descrição)
TAREFAS = [
    ('simulador_projecao', time(8, 0), 'simulator.projecao.gerar_projecao_diaria',
     'Projeção do simulador de cada pessoa'),
    ('quadro_hc_lembretes', time(8, 0), 'quadro_hc.servicos.enviar_lembretes',
     'Lembretes das movimentações do Quadro de HC'),
    ('fibras_acompanhamento', time(6, 15), 'fibras.acompanhamento.tarefa_diaria',
     'Fibras: cruzamento das canceladas e pendentes com o mês vigente'),
    ('fibras_acompanhamento_resumo', time(18, 0), 'fibras.aviso_acompanhamento.resumo_diario',
     'Fibras: parcial das 18h (canceladas e agendadas) no grupo "Gestão de Fibra" (WhatsApp)'),
    ('rotina_adm_lvut_espelho', time(6, 30), 'rotina_adm.espelho_auditoria.tarefa_diaria',
     'Rotina ADM: contagens LVUT dos últimos 45 dias no banco do sistema de auditoria'),
    ('quadro_hc_foto', time(23, 0), 'quadro_hc.servicos.tarefa_foto_23h',
     'Quadro de HC: foto do quadro do dia (filtro de dia e mês)'),
    ('quadro_hc_foto_atrasada', time(0, 5), 'quadro_hc.servicos.tarefa_foto_atrasada',
     'Quadro de HC: foto de ontem se ninguém abriu o portal entre 23h e meia-noite'),
    ('acess_desligamentos_do_dia', time(7, 30), 'acess.servicos.avisar_desligamentos_do_dia',
     'Acess: aviso dos desligamentos agendados para o dia'),
    ('evidencias_semana', time(8, 0), 'evidencias.servicos.tarefa_diaria',
     'Evidências: sorteio da semana e lembrete no dia do prazo (só com o módulo ligado)'),
    ('vendas_tabela_email', time(6, 0), 'vendas.tabela_email.tarefa_diaria',
     'Vendas: tabela de preços pelo e-mail (assunto "Tabela de Preços >>", anexo "Demais Canais")'),
    ('contestacao_resumo_whatsapp', time(8, 30), 'contestacao.resumo_whatsapp.tarefa_diaria',
     'Contestação: resumo do ciclo no WhatsApp (ciclo que fechou pelo prazo e envio interrompido)'),
    ('sap_renova_cobranca', time(15, 0), 'auditoria_sap.renova.tarefa_diaria',
     'Visão Renova: cobra no grupo da loja as vendas com Renova (ZVNB) sem chamado'),
    ('carreira_resultado', time(6, 30), 'carreira.resultado.tarefa_diaria',
     'Progresso: média dos 7 pilares nos últimos 6 meses, do comissionamento pós-contestação'),
    ('carreira_retratos', time(6, 45), 'carreira.retratos.tarefa_diaria',
     'Progresso: recalcula a jornada (os 7 requisitos) de todos os consultores do painel'),
    ('cameras_limpar_videos', time(3, 0), 'cameras.servicos.limpar_videos_antigos',
     'Câmeras: apaga os vídeos de alerta vencidos (falso alarme 30 dias, abertos 90, furto confirmado 1 ano)'),
    ('financeiro_recorrentes', time(5, 0), 'financeiro.servicos.tarefa_recorrentes',
     'Financeiro: lança as contas a pagar recorrentes (todo mês, no dia do vencimento) até o mês que vem'),
    ('core_limpar_acessos', time(3, 30), 'core.rastro_middleware.limpar_antigos',
     'Histórico: apaga os acessos a páginas mais velhos que ACESSOS_DIAS_GUARDADOS (padrão 400 dias)'),
]



def todas_as_tarefas():
    """TAREFAS mais as de horário configurável na tela (robô do Conteúdos Vivo e do Trade Marketing, 21/12/2026).

    Script de teste não leva o robô (ele leria os sites de verdade quando o teste roda o agendador sem thread); o teste
    do próprio robô liga com RC_TESTE_ROBO_CONTEUDOS=1 e troca o site por um falso.
    """
    import os

    from core.utils import processo_de_teste
    if processo_de_teste() and os.environ.get('RC_TESTE_ROBO_CONTEUDOS') != '1':
        return list(TAREFAS)
    try:
        from django.db import transaction

        from assistente.robo_conteudos import tarefas_agendadas
        with transaction.atomic():           # se a consulta falhar, não estraga a transação de quem chamou
            return TAREFAS + tarefas_agendadas()
    except Exception as exc:  # noqa: BLE001 — sem a tabela (migração pendente) o resto segue
        logger.warning('Agendador diário: tarefas do robô de conteúdos ignoradas: %s', exc)
        return list(TAREFAS)


_ultima_checagem = None
_intervalo_checagem = 60  # segundos
_trava = threading.Lock()


def _alvo(hora, agora):
    return timezone.make_aware(timezone.datetime.combine(timezone.localdate(agora), hora),
                               timezone.get_current_timezone())


def _funcao(caminho):
    modulo, nome = caminho.rsplit('.', 1)
    return getattr(importlib.import_module(modulo), nome)


def executar(chave):
    """Roda a tarefa agora (na thread atual) e grava o resultado."""
    from core.models import TarefaDiaria

    tarefa = next((t for t in todas_as_tarefas() if t[0] == chave), None)
    if not tarefa:
        raise ValueError(f'Tarefa diária desconhecida: {chave}')
    _, _hora, caminho, descricao = tarefa
    registro, _ = TarefaDiaria.objects.get_or_create(chave=chave, defaults={'descricao': descricao})
    try:
        resultado = _funcao(caminho)()
        sucesso, detalhe = True, str(resultado or 'ok')[:2000]
    except Exception as exc:  # noqa: BLE001 — nunca derruba a thread
        logger.exception('Tarefa diária %s quebrou', chave)
        sucesso, detalhe = False, f'{type(exc).__name__}: {exc}'[:2000]
    TarefaDiaria.objects.filter(pk=registro.pk).update(ultimo_fim=timezone.now(), sucesso=sucesso, detalhe=detalhe)
    return sucesso, detalhe


def _em_segundo_plano(chave):
    try:
        executar(chave)
    except Exception:  # noqa: BLE001 — a thread nunca derruba nada
        logger.exception('Tarefa diária %s não rodou', chave)
    finally:
        close_old_connections()


def disparar_tarefas_vencidas(agora=None, em_thread=True):
    """Chamado pelo middleware. Devolve as chaves que ESTA chamada disparou."""
    global _ultima_checagem
    agora = agora or timezone.now()
    with _trava:
        if _ultima_checagem is not None and (agora - _ultima_checagem).total_seconds() < _intervalo_checagem:
            return []
        _ultima_checagem = agora

    disparadas = []
    try:
        from core.models import TarefaDiaria

        for chave, hora, _caminho, descricao in todas_as_tarefas():
            alvo = _alvo(hora, agora)
            if agora < alvo:
                continue
            registro, _ = TarefaDiaria.objects.get_or_create(chave=chave, defaults={'descricao': descricao})
            ganhou = (TarefaDiaria.objects.filter(pk=registro.pk)
                      .filter(Q(ultima_execucao__lt=alvo) | Q(ultima_execucao__isnull=True))
                      .update(ultima_execucao=agora))
            if not ganhou:
                continue
            disparadas.append(chave)
            if em_thread:
                threading.Thread(target=_em_segundo_plano, args=(chave,), name=f'tarefa-{chave}',
                                 daemon=True).start()
            else:
                executar(chave)
            logger.info('Tarefa diária %s disparada.', chave)
    except Exception as exc:  # noqa: BLE001 — jamais quebra a página
        logger.warning('Agendador diário ignorado por erro: %s', exc)
    return disparadas


class TarefasDiariasMiddleware:
    """Acorda as tarefas diárias na primeira visita de alguém logado depois do horário."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = getattr(request, 'user', None)
        if usuario is not None and usuario.is_authenticated:
            import os

            from core.utils import processo_de_teste
            # Scripts de teste/manutenção não disparam nada (RC_SEM_TAREFAS_DIARIAS=1 desliga à mão).
            if not processo_de_teste() and os.environ.get('RC_SEM_TAREFAS_DIARIAS') != '1':
                disparar_tarefas_vencidas()
        return self.get_response(request)
