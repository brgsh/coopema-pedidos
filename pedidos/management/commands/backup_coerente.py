"""Comando manual futuro; não instalado/agendado na produção nesta revisão."""
import json
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import models
from django.db.migrations.loader import MigrationLoader

from deploy.captura_coerente import capturar


def contrato_django():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    campos = set()
    for modelo in apps.get_models():
        for campo in modelo._meta.local_fields:
            if not isinstance(campo, models.FileField):
                continue
            campos.add((modelo._meta.db_table, campo.column))
            # django-simple-history converte FileField em TextField. Procurar
            # só instâncias FileField no registry omite referências históricas.
            if hasattr(modelo, 'history'):
                historico = modelo.history.model
                historico_campo = historico._meta.get_field(campo.name)
                campos.add((historico._meta.db_table, historico_campo.column))
    return {'migracoes': sorted(loader.disk_migrations), 'arquivos': sorted(campos)}


class Command(BaseCommand):
    help = 'Captura coerente manual: impede temporariamente escritas. Requer procedimento operacional aprovado.'

    def add_arguments(self, parser):
        parser.add_argument('--release', required=True, help='Manifesto revisado de código/alvo/patches')
        parser.add_argument('--destino', required=True)
        parser.add_argument('--prazo', type=int, default=30)

    def handle(self, *args, **opts):
        if settings.DATABASES['default']['ENGINE'] != 'django.db.backends.sqlite3':
            raise CommandError('Somente SQLite local foi homologado em staging.')
        release = json.loads(Path(opts['release']).read_text())
        git = Path(settings.BASE_DIR) / '.git'
        if not git.is_dir():
            raise CommandError('Release exige checkout identificado; worktree/export sem Git requer procedimento próprio.')
        head = (git / 'HEAD').read_text().strip()
        if head.startswith('ref: '):
            ref = Path(head[5:])
            if ref.is_absolute() or '..' in ref.parts:
                raise CommandError('Referência Git não permitida.')
            if not (git / ref).is_file():
                raise CommandError('Referência compactada: materializar versão revisada antes do procedimento.')
            head = (git / ref).read_text().strip()
        if release.get('alvo') != head:
            raise CommandError('HEAD difere do alvo declarado no release; recompor e revisar versão.')
        resultado = capturar(settings.DATABASES['default']['NAME'], settings.MEDIA_ROOT, settings.BASE_DIR,
                             release, contrato_django(), opts['destino'], prazo=opts['prazo'])
        self.stdout.write(json.dumps(resultado))
