"""Transforma os modelos de texto das categorias em formulários de abertura (tickets/formularios.py).

    manage.py formularios_chamado              # só mostra o que faria
    manage.py formularios_chamado --aplicar    # grava (só nas categorias ainda sem campos)
    manage.py formularios_chamado --sugerir 15 # mostra os campos que sairiam da Descrição Padrão
"""
from django.core.management.base import BaseCommand

from tickets.formularios import aplicar_modelos, sugerir_campos
from tickets.models import CampoFormulario, Category


class Command(BaseCommand):
    help = 'Transforma os modelos de texto das categorias em formulários de abertura de chamado.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true', help='Grava (sem isso, só mostra).')
        parser.add_argument('--sugerir', type=int, metavar='ID_CATEGORIA',
                            help='Mostra os campos sugeridos a partir da Descrição Padrão da categoria.')

    def handle(self, *args, **opts):
        if opts['sugerir']:
            categoria = Category.objects.get(pk=opts['sugerir'])
            for c in sugerir_campos(categoria.default_description):
                obrig = 'obrigatório' if c['obrigatorio'] else 'opcional'
                self.stdout.write(f"- {c['rotulo']} [{c['tipo']}, {obrig}] {', '.join(c['opcoes'])}")
            return
        feitas = aplicar_modelos(Category, CampoFormulario, simular=not opts['aplicar'], saida=self.stdout.write)
        verbo = 'Gravado' if opts['aplicar'] else 'Seria gravado (use --aplicar)'
        self.stdout.write(self.style.SUCCESS(f'{verbo}: {len(feitas)} categoria(s).'))
