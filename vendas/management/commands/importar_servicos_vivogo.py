"""Importa o relatório analítico de serviços do Vivo GO (CSV) como vendas de uma loja.

    manage.py importar_servicos_vivogo relatorio.csv --loja 26            # só mostra o que faria
    manage.py importar_servicos_vivogo relatorio.csv --loja 26 --gravar   # grava

Regras em vendas/importar_servicos.py. Venda já importada é pulada.
"""
from django.core.management.base import BaseCommand, CommandError

from users.models import Sector
from vendas.importar_servicos import importar


class Command(BaseCommand):
    help = 'Importa o relatório analítico de serviços do Vivo GO como vendas da loja (padrão: só simula).'

    def add_arguments(self, parser):
        parser.add_argument('arquivo')
        parser.add_argument('--loja', type=int, required=True, help='id do setor (loja)')
        parser.add_argument('--gravar', action='store_true')

    def handle(self, arquivo, loja, gravar, **_):
        setor = Sector.objects.filter(pk=loja).first()
        if not setor:
            raise CommandError(f'Loja {loja} não existe.')
        with open(arquivo, 'rb') as f:
            r = importar(f.read(), setor, gravar=gravar)
        self.stdout.write(f"{'GRAVADO' if gravar else 'SIMULAÇÃO'} · {setor.name}: {r['linhas']} linhas, "
                          f"{r['vendas']} vendas no arquivo, {r['novas']} novas ({r['servicos']} serviços), "
                          f"{r['puladas']} já importadas, {r['sem_data']} sem data, {r['improcedentes']} improcedentes")
        self.stdout.write(f"Por tipo: {dict(r['por_tipo'])}")
        self.stdout.write(f"Por vendedor: {dict(r['por_vendedor'])}")
        if r['sem_vendedor']:
            self.stdout.write(self.style.WARNING(f"Sem usuário pelo CPF: {dict(r['sem_vendedor'])}"))
