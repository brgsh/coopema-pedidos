"""Roda a bateria de avaliação (assistente/avaliacao.py) contra o modelo real e mostra acertos e tempos."""
import json

from django.conf import settings
from django.core.management.base import BaseCommand

from assistente import avaliacao


class Command(BaseCommand):
    help = 'Avalia o assistente local com casos reais de texto (precisa do modelo no ar).'

    def add_arguments(self, parser):
        parser.add_argument('--url', help='Outro servidor do modelo (ex.: http://127.0.0.1:8091 para testar versão nova).')
        parser.add_argument('--tarefa', action='append', help='Só esta tarefa (pode repetir).')
        parser.add_argument('--json', help='Grava o resultado completo neste arquivo.')

    def handle(self, *args, **o):
        if o['url']:
            settings.ASSISTENTE_URL = o['url']

        def caso(tarefa, c):
            marca = 'ok ' if not c['errados'] and not c['erro'] else 'ERR'
            self.stdout.write(f"{marca} {tarefa} {c['segundos']:>6}s  {c['texto'][:60]}"
                              + (f"  errados={c['errados']} {c['campos']}" if c['errados'] else '')
                              + (f"  ({c['erro']})" if c['erro'] else ''))

        r = avaliacao.avaliar(o['tarefa'], caso)
        self.stdout.write('')
        for tarefa, t in r.items():
            tempos = sorted(t['tempos'])
            self.stdout.write(f"{tarefa}: {t['certos']}/{t['campos']} campos certos "
                              f"({round(100 * t['certos'] / t['campos'])}%), {t['falhas']} sem resposta, "
                              f"{t['repeticoes']} repetições por formato, mediana {tempos[len(tempos) // 2]} s, "
                              f"máx. {tempos[-1]} s")
        if o['json']:
            with open(o['json'], 'w') as f:
                json.dump(r, f, ensure_ascii=False, indent=1)
