from django.core.management.base import BaseCommand
from fiscal.consultas import processar_lote


class Command(BaseCommand):
    help = 'Processa somente inscrições explícitas de consulta fiscal; não instala agendamento.'

    def add_arguments(self, parser):
        parser.add_argument('--limite', type=int, default=5)

    def handle(self, *args, **options):
        self.stdout.write(str(processar_lote(options['limite'])))
