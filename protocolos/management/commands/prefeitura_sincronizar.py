"""Lê os processos da COOPEMA no portal da prefeitura (timer coopema-prefeitura, uma vez por dia)."""
from django.core.management.base import BaseCommand, CommandError

from protocolos import servicos
from protocolos.models import Importacao


class Command(BaseCommand):
    help = 'Entra no portal da Prefeitura de Gravataí e lê os processos e trâmites da COOPEMA (só leitura).'

    def handle(self, *args, **opcoes):
        if servicos.leitura_em_andamento():
            self.stdout.write('Já há uma leitura em andamento; nada a fazer.')
            return
        imp = servicos.sincronizar()
        self.stdout.write(f'{imp.get_situacao_display()}: {imp.resumo or imp.erro}')
        if imp.situacao == Importacao.ERRO:
            raise CommandError(imp.erro)
