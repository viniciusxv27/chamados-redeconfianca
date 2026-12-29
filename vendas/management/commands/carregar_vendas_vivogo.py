"""Traz as vendas do Vivo GO para /vendas/ (regras em vendas/carga_vivogo.py). Uma vez só; repetir pula o que já entrou.

    manage.py carregar_vendas_vivogo                                  # só conta, não grava
    manage.py carregar_vendas_vivogo --de 2026-11 --ate 2026-12       # só esses meses
    manage.py carregar_vendas_vivogo --gravar
"""
from datetime import datetime, timedelta

from django.core.management.base import BaseCommand, CommandError

from vendas import carga_vivogo as cg


def _mes(texto):
    try:
        return datetime.strptime(texto, '%Y-%m').date()      # o primeiro dia do mês
    except ValueError as exc:
        raise CommandError(f'Mês inválido: {texto} (use AAAA-MM).') from exc


class Command(BaseCommand):
    help = 'Traz as vendas do Vivo GO para /vendas/ (padrão: só conta, sem gravar).'

    def add_arguments(self, parser):
        parser.add_argument('--de', type=_mes, default=cg.PRIMEIRO_MES)
        parser.add_argument('--ate', type=_mes)
        parser.add_argument('--gravar', action='store_true')

    def handle(self, de, ate, gravar, **_):
        ate = ate and (ate + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        self.stdout.write('GRAVANDO' if gravar else 'SIMULAÇÃO: nada é gravado')
        t, apoio = cg.carregar(de, ate, valendo=gravar, diz=lambda s: self.stdout.write(s) or self.stdout.flush())
        self.stdout.write(f'Total: {t["vendas"]} vendas, {t["servicos"]} serviços (R$ {t["receita_servicos"] or 0:,.2f}), '
                          f'{t["produtos"]} produtos (R$ {t["receita_produtos"] or 0:,.2f})')
        self.stdout.write(f'Já no portal (ficam as do portal): {t["no_portal"]} vendas, R$ {t["no_portal_valor"] or 0:,.2f} · serviços que '
                          f'já vieram do relatório da Montserrat: {t["servicos_do_relatorio"]}')
        if gravar:
            self.stdout.write(f'Gravadas: {t["gravadas"]} · já carregadas antes: {t["ja_carregadas"]}')
        self.stdout.write(f'Sem loja no portal: {dict(apoio.sem_loja)}')
        self.stdout.write(f'Vendedores sem cadastro: {len(apoio.sem_cadastro)} pessoas em {sum(apoio.sem_cadastro.values())} vendas')
