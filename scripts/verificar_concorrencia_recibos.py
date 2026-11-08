"""
Corrida real entre duas threads nos recibos, num SQLite TEMPORÁRIO em arquivo (nunca no banco do sistema):
aprovar o mesmo lote da SMED duas vezes ao mesmo tempo e emitir a mesma semana duas vezes ao mesmo tempo.

    .venv/bin/python scripts/verificar_concorrencia_recibos.py

Recusa rodar se DJANGO_DB_PATH estiver definido. Esperado: um efeito, nenhuma duplicata, números únicos.
"""

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if os.environ.get('DJANGO_DB_PATH'):
    sys.exit('DJANGO_DB_PATH está definido: este script só roda em banco temporário próprio.')
pasta = tempfile.mkdtemp(prefix='coopema-concorrencia-recibos-')
os.environ.update(DJANGO_DB_PATH=f'{pasta}/db.sqlite3', DJANGO_MEDIA_ROOT=f'{pasta}/arquivos', DJANGO_SECRET_KEY='verificacao',
                  DJANGO_DEBUG='1', DJANGO_SETTINGS_MODULE='config.settings')
sys.path.insert(0, str(RAIZ))
import django  # noqa: E402

django.setup()
from datetime import date, datetime  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth.models import User  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

call_command('migrate', verbosity=0)
from pedidos.models import Produto  # noqa: E402
from recibos import servicos, smed_servicos as ss  # noqa: E402
from recibos.models import (DocumentosSemana, Escola, ItemEntrega, Modalidade, ModeloRecibo, PrecoRede, Recibo, Rede,  # noqa: E402
                            Rota, SequenciaRecibo, VinculoModalidade)
from recibos.test_smed import planilha_smed  # noqa: E402

u = User.objects.create_user('verificacao', is_staff=True, is_superuser=True)
rede = Rede.objects.get(codigo='MUNICIPAL_GRAVATAI')
emef = Modalidade.objects.get(rede=rede, codigo='emef')
emef.rotulos_planilha = ['EMEFS']
emef.save()
rota = Rota.objects.create(rede=rede, numero=1)
for n, nome in enumerate(['EMEF Alfa', 'EMEF Gama'], 1):
    e = Escola.objects.create(rede=rede, nome=nome, rota_padrao=rota)
    VinculoModalidade.objects.create(escola=e, modalidade=emef, ordem=n)
brocolis = Produto.objects.create(nome='BRÓCOLIS', unidade='kg')
PrecoRede.objects.create(rede=rede, produto=brocolis, unidade='KG', preco=D('10'), inicio=date(2026, 1, 1))
DocumentosSemana.objects.create(rede=rede, data=date(2026, 10, 26), modalidade=emef, empenhos='1/2026', notas='1')
# NF e programa fictícios deste banco temporário: o gate fiscal só emite com a NF conferida.
from django.utils import timezone  # noqa: E402
from fiscal.models import Nota, Participante, ProgramaEntrega, RegraFiscal  # noqa: E402
from fornecimentos.models import Comprador, Programa  # noqa: E402
rede.comprador = Comprador.objects.create(nome='COMPRADOR FICTÍCIO DA VERIFICAÇÃO', documento='00000000000000', programa=Programa.objects.first())
rede.save()
emef.programa_entrega = ProgramaEntrega.objects.create(nome='VERIFICAÇÃO EMEF')
emef.save()
nota_ficticia = Nota.objects.create(tipo=1, regra=RegraFiscal.objects.filter(tipo=1).first(), ambiente=1, numero=1, serie=1,
                    participante=Participante.objects.create(nome='COMPRADOR FICTÍCIO', documento='00000000000000', logradouro='Rua Ficticia',
                                                             bairro='Centro Ficticio', codigo_municipio='4309209', municipio='Gravataí',
                                                             cep='94000000', comprador=rede.comprador),
                    programa_entrega=emef.programa_entrega,
                    status=Nota.AUTORIZADA, empenho_numero='1/2026', emissao=timezone.now(), valor_total=D('100'))
# Documento assinado e confiança apenas fictícios, exclusivos deste processo.
from unittest import TestCase  # noqa: E402
from recibos.fixtures_documentais import anexar_documento_ficticio  # noqa: E402
caso_ficticio = TestCase()
caso_ficticio.alface = brocolis
anexar_documento_ficticio(caso_ficticio, nota_ficticia)
SequenciaRecibo.objects.create(rede=rede, proximo=100)
servicos.publicar_modelo(ModeloRecibo.objects.get(codigo='MUNICIPAL_GRAVATAI'), u)
lote, _ = ss.receber_lote(rede, date(2026, 10, 1), [('EMEFS BRÓCOLIS.xlsx', planilha_smed(grupo='EMEFS'))], u)
falhas = []


def corrida(nome, acao, esperado):
    barreira, resultados = threading.Barrier(2), []

    def rodar():
        try:
            barreira.wait(timeout=20)
            r = acao()
            resultados.append('ok' if r is None or not isinstance(r, tuple) or r[0] else 'nada a fazer')
        except ValidationError:
            resultados.append('recusado')
        except Exception as erro:   # noqa: BLE001
            resultados.append(f'ERRO {type(erro).__name__}: {str(erro)[:80]}')
        finally:
            connection.close()
    threads = [threading.Thread(target=rodar) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    marca = 'ok ' if sorted(resultados) == sorted(esperado) else 'FALHOU'
    print(f'[{marca}] {nome}: {sorted(resultados)}')
    if marca != 'ok ':
        falhas.append(nome)


try:
    corrida('aprovar o mesmo lote ×2', lambda: ss.aplicar_lote(lote, u), ['ok', 'recusado'])
    print('itens programados:', ItemEntrega.objects.count(), '(esperado 2)')
    if ItemEntrega.objects.count() != 2:
        falhas.append('itens duplicados')
    corrida('emitir a mesma semana ×2', lambda: servicos.emitir(rede, date(2026, 10, 26), u), ['nada a fazer', 'ok'])
    numeros = list(Recibo.objects.values_list('numero', flat=True))
    print('recibos:', sorted(numeros), '(esperado 2, únicos)')
    if len(numeros) != 2 or len(set(numeros)) != 2:
        falhas.append('recibos duplicados')
finally:
    caso_ficticio.doCleanups()
    connection.close()
    shutil.rmtree(pasta, ignore_errors=True)
print('\nTudo certo.' if not falhas else f'\nFALHAS: {falhas}')
sys.exit(1 if falhas else 0)
