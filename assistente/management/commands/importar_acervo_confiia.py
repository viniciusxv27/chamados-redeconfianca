"""Importa o Acervo_Gestao e as fichas do pacote Confi.IA para o conhecimento do assistente.

    manage.py importar_acervo_confiia ~/Downloads/ConfiIA_Conhecimento_Gestao.zip ~/Downloads/ConfiIA_Claude_Code_v3.zip

Aceita pastas ou .zip. O texto vai para o banco (só a gestão vê); os arquivos não entram no repositório.
Rodar de novo não duplica: texto igual é pulado e texto mudado guarda a versão anterior.
"""
from django.core.management.base import BaseCommand

from assistente.conhecimento import importar


class Command(BaseCommand):
    help = 'Importa o Acervo_Gestao e as fichas do Confi.IA (pastas ou .zip).'

    def add_arguments(self, parser):
        parser.add_argument('origens', nargs='+')

    def handle(self, *args, **opts):
        r = importar(list(opts['origens']))
        self.stdout.write(self.style.SUCCESS(
            f"Fontes: {r['fontes_novas']} nova(s), {r['fontes_atualizadas']} atualizada(s), {r['fontes_iguais']} igual(is); "
            f"{r['trechos']} trecho(s); fichas: {r['fichas_novas']} nova(s), {r['fichas_existentes']} já existia(m)."))
        for caminho, onde in r['ja_em_texto']:
            self.stdout.write(f'{caminho}: o conteúdo já está em "{onde}".')
        for aviso in r['avisos']:
            self.stdout.write(self.style.WARNING(aviso))
        if r['ignorados']:
            self.stdout.write('Fora (código, imagem ou configuração do projeto): ' + ', '.join(r['ignorados']))
