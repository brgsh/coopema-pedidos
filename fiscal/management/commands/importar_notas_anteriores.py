"""
Importa notas autorizadas (XMLs do sistema anterior): viram notas do sistema, e delas saem as operações fiscais, os
destinatários, o NCM e a numeração. Pode rodar de novo (não duplica). Uso, como root:
  cd /opt/coopema-pedidos && sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py importar_notas_anteriores /caminho/*.zip"
"""

from django.core.management.base import BaseCommand, CommandError

from assembleias.models import Cooperativa
from fiscal import historico


class Command(BaseCommand):
    help = 'Importa XMLs de NF-e autorizadas (zips, pastas ou arquivos) como notas do sistema.'

    def add_arguments(self, parser):
        parser.add_argument('caminhos', nargs='*')

    def handle(self, *args, caminhos, **opcoes):
        cnpj = ''.join(c for c in Cooperativa.atual().cnpj if c.isdigit())
        if len(cnpj) != 14:
            raise CommandError('Informe o CNPJ da cooperativa em Atas e assembleias → Dados da cooperativa.')
        for chave, valor in historico.importar_tudo(caminhos, cnpj).items():
            self.stdout.write(f'{chave}: {valor}')
        self.stdout.write(self.style.SUCCESS('Pronto. As operações criadas ficam "a conferir pela contadora".'))
