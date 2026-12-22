"""Uma leitura do robô de conteúdos já criada, num processo só dela (assistente/robo_conteudos.py: pedir_varredura).

A busca completa leva vários minutos e o gunicorn recicla os processos do portal a cada 2.000 pedidos: numa thread dele,
ela morria no meio. Quem chama já pegou a trava e criou a VarreduraConteudo.
"""
import logging

from django.core.management.base import BaseCommand

from assistente import robo_conteudos as rc
from assistente.models import VarreduraConteudo

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Roda a varredura <pk> do robô de conteúdos (chamado pelo portal).'

    def add_arguments(self, parser):
        parser.add_argument('varredura', type=int)

    def handle(self, *args, varredura, **opcoes):
        # sempre termina com 0: o gunicorn (que adota este processo) desliga o portal se um filho sair com 3 ou 4
        v = VarreduraConteudo.objects.filter(pk=varredura, situacao=VarreduraConteudo.RODANDO).first()
        if v is None:
            return
        rc._em_segundo_plano(v.robo_id, v.pk)
