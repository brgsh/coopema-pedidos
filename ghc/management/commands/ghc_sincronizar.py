"""Lê o portal do GHC (rodado pelo timer coopema-ghc, duas vezes por dia). Sai com erro 1 se a leitura falhar."""
from django.core.management.base import BaseCommand, CommandError

from ghc import servicos
from ghc.models import Sincronizacao


class Command(BaseCommand):
    help = 'Lê o portal do fornecedor do GHC: AFMs, notas a pagar e pagas, retenções e tarefas do Workflow.'

    def add_arguments(self, parser):
        parser.add_argument('--rapido', action='store_true', help='Notas pagas só dos últimos 120 dias.')

    def handle(self, *args, rapido=False, **opcoes):
        if servicos.em_andamento():
            self.stdout.write('Já há uma leitura em andamento; nada a fazer.')
            return
        s = servicos.sincronizar(completo=not rapido)
        self.stdout.write(f'{s.get_situacao_display()}: {s.resumo}')
        if s.situacao == Sincronizacao.ERRO:
            raise CommandError(s.erro)
