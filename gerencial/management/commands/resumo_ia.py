"""Resumo do dia (e, às segundas, da semana) escrito pelo assistente local. Rodado pelo timer coopema-resumo."""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from assistente.models import Sugestao
from gerencial import resumo


class Command(BaseCommand):
    help = 'Gera o resumo diário (e o semanal às segundas) da Visão geral com o assistente local.'

    def add_arguments(self, parser):
        parser.add_argument('--tipo', choices=['diario', 'semanal'], help='Só este resumo (padrão: o do dia).')

    def handle(self, *args, tipo=None, **opcoes):
        tipos = [tipo] if tipo else ['diario'] + (['semanal'] if timezone.localdate().weekday() == 0 else [])
        erros = []
        for t in tipos:
            if resumo.gerando(t):
                self.stdout.write(f'{t}: já está sendo gerado.')
                continue
            s = resumo.gerar(t, sincrono=True)
            self.stdout.write(f'{t}: {s.get_status_display()} em {s.segundos} s')
            if s.status == Sugestao.ERRO:
                erros.append(f'{t}: {s.erro}')
        if erros:
            raise CommandError(' '.join(erros))
