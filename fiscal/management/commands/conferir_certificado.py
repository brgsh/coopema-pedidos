"""
Confere o certificado A1 instalado no servidor e, com --sefaz, a conexão com a SEFAZ-RS (status do serviço, sem efeito
fiscal). Uso, como root:
  cd /opt/coopema-pedidos && sudo -u coopema bash -c "set -a; . /etc/coopema-pedidos/env; .venv/bin/python manage.py conferir_certificado --sefaz"
"""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from assembleias.models import Cooperativa
from fiscal import nfe, sefaz
from fiscal.models import Configuracao


class Command(BaseCommand):
    help = 'Confere o certificado digital da NF-e e, com --sefaz, a conexão com a SEFAZ-RS.'

    def add_arguments(self, parser):
        parser.add_argument('--sefaz', action='store_true', help='Também consulta o status do serviço na SEFAZ-RS.')

    def handle(self, *args, **opcoes):
        try:
            certificado = nfe.carregar_certificado()
        except ValidationError as erro:
            raise CommandError(' '.join(erro.messages))
        self.stdout.write(f'Titular:  {certificado.titular}')
        self.stdout.write(f'CNPJ:     {certificado.cnpj or "não identificado"}')
        self.stdout.write(f'Validade: {certificado.validade:%d/%m/%Y}')
        problemas = nfe.conferir_certificado(certificado, Cooperativa.atual().cnpj)
        for problema in problemas:
            self.stderr.write(f'PROBLEMA: {problema}')
        if not problemas:
            self.stdout.write(self.style.SUCCESS('Certificado em ordem para assinar as notas da cooperativa.'))
        if opcoes['sefaz']:
            ambiente = Configuracao.atual().ambiente
            nome = 'produção' if ambiente == 1 else 'homologação'
            try:
                codigo, mensagem = sefaz.status_servico(ambiente, sefaz.conectar(ambiente, certificado))
            except ValidationError as erro:
                raise CommandError(f'SEFAZ-RS ({nome}): ' + ' '.join(erro.messages))
            estilo = self.style.SUCCESS if codigo == '107' else self.style.WARNING
            self.stdout.write(estilo(f'SEFAZ-RS ({nome}) respondeu: {codigo} — {mensagem}'))
        if problemas:
            raise CommandError('Há problema no certificado.')
