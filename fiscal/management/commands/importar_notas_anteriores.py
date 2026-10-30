"""
Importa as notas do sistema anterior e aprende com elas (regras, destinatários, NCM, numeração). Pode rodar de novo.
Uso, como root:
  cd /opt/coopema-pedidos && sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py importar_notas_anteriores /var/lib/coopema-pedidos/importar/*.zip"
"""

from django.core.management.base import BaseCommand, CommandError

from assembleias.models import Cooperativa
from fiscal import historico


class Command(BaseCommand):
    help = 'Importa XMLs de NF-e do sistema anterior (zips, pastas ou arquivos) e cria as regras fiscais a partir deles.'

    def add_arguments(self, parser):
        parser.add_argument('caminhos', nargs='+')

    def handle(self, *args, caminhos, **opcoes):
        cnpj = ''.join(c for c in Cooperativa.atual().cnpj if c.isdigit())
        if len(cnpj) != 14:
            raise CommandError('Informe o CNPJ da cooperativa em Atas e assembleias → Dados da cooperativa.')
        resumo = historico.importar(caminhos, cnpj)
        for chave, n in resumo.items():
            self.stdout.write(f'{chave}: {n}')
        criadas, atualizadas = historico.criar_regras()
        self.stdout.write(f'regras fiscais: {criadas} criadas, {atualizadas} atualizadas (todas a conferir pela contadora)')
        novos, total = historico.cadastrar_participantes()
        self.stdout.write(f'destinatários e remetentes: {total} ({novos} novos)')
        gravados, sem_par = historico.cadastrar_ncm()
        self.stdout.write(f'produtos com NCM gravado: {gravados}')
        if sem_par:
            self.stdout.write('nomes das notas sem produto igual no sistema: ' + ', '.join(sem_par[:40]))
        serie, proximo, ie = historico.acertar_numeracao()
        if ie:
            self.stdout.write(f'inscrição estadual da cooperativa: {ie}')
        self.stdout.write(self.style.SUCCESS(f'numeração: série {serie}, próxima nota {proximo}'))
