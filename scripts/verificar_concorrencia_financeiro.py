"""
Corrida real entre duas threads no financeiro, num SQLite TEMPORÁRIO em arquivo (nunca no banco do sistema).

    .venv/bin/python scripts/verificar_concorrencia_financeiro.py

Cria um banco novo numa pasta temporária, aplica as migrações nele, roda as disputas e apaga tudo. Recusa rodar se
DJANGO_DB_PATH já estiver definido, para não haver chance de apontar para um banco de verdade.
Cada disputa tem de terminar com UM efeito e UMA recusa.
"""

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

if os.environ.get('DJANGO_DB_PATH'):
    sys.exit('DJANGO_DB_PATH está definido: este script só roda em banco temporário próprio. Desfaça a variável.')

pasta = tempfile.mkdtemp(prefix='coopema-concorrencia-')
os.environ.update(DJANGO_DB_PATH=f'{pasta}/db.sqlite3', DJANGO_MEDIA_ROOT=f'{pasta}/arquivos',
                  DJANGO_SECRET_KEY='verificacao-local', DJANGO_DEBUG='1', DJANGO_SETTINGS_MODULE='config.settings')
sys.path.insert(0, str(RAIZ))

import django  # noqa: E402

django.setup()

from datetime import date, timedelta  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth.models import User  # noqa: E402
from django.core.exceptions import ValidationError  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

call_command('migrate', verbosity=0)

from financeiro import servicos  # noqa: E402
from financeiro.models import Categoria, Conta, Movimento  # noqa: E402
from pedidos.models import MembroEquipe  # noqa: E402

usuario = User.objects.create_user('verificacao', password='x', is_staff=True)
MembroEquipe.objects.create(user=usuario, perfil='tesoureiro')
direcao = User.objects.create_user('direcao', password='x', is_staff=True)
MembroEquipe.objects.create(user=direcao, perfil='direcao')
conta = Conta.objects.create(nome='C', saldo_inicial=D('1000'), data_saldo=date.today() - timedelta(days=400))
categoria = Categoria.objects.get(chave='energia')
hoje = date.today()
falhas = []


def novo(**extra):
    dados = dict(tipo='despesa', descricao='x', categoria=categoria, valor=D('100'), data=hoje)
    dados.update(extra)
    return Movimento(**dados)


def corrida(nome, a, b, esperado, preparar=lambda: None):
    """`a` e `b` recebem o mesmo contexto; `esperado` é a lista ordenada de resultados."""
    contexto = preparar()
    barreira, resultados = threading.Barrier(2), []

    def rodar(acao):
        try:
            barreira.wait(timeout=20)
            acao(contexto)
            resultados.append('ok')
        except ValidationError:
            resultados.append('recusado')
        except Exception as erro:   # noqa: BLE001 - o script mostra o que aconteceu
            resultados.append(f'ERRO {type(erro).__name__}: {str(erro)[:80]}')
        finally:
            connection.close()

    threads = [threading.Thread(target=rodar, args=(acao,)) for acao in (a, b)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    final = sorted(resultados)
    marca = 'ok ' if final == sorted(esperado) else 'FALHOU'
    print(f'[{marca}] {nome}: {final}')
    if final != sorted(esperado):
        falhas.append(nome)


try:
    mov_aberto = lambda: servicos.lancar(novo(), usuario)[0]
    pago = lambda: servicos.baixar(mov_aberto(), usuario, data=hoje, conta=conta)

    corrida('baixar x baixar', lambda m: servicos.baixar(m, usuario, data=hoje, conta=conta),
            lambda m: servicos.baixar(m, usuario, data=hoje, conta=conta), ['ok', 'recusado'], mov_aberto)
    corrida('estornar x estornar', lambda m: servicos.estornar(m, usuario, 'x'), lambda m: servicos.estornar(m, usuario, 'x'),
            ['ok', 'recusado'], pago)
    corrida('cancelar x cancelar', lambda m: servicos.cancelar(m, usuario, 'x'), lambda m: servicos.cancelar(m, usuario, 'x'),
            ['ok', 'recusado'], mov_aberto)
    corrida('baixar x cancelar', lambda m: servicos.baixar(m, usuario, data=hoje, conta=conta),
            lambda m: servicos.cancelar(m, usuario, 'x'), ['ok', 'recusado'], mov_aberto)
    duplicado = lambda _: servicos.lancar(novo(valor=D('77'), documento='NF 777', contraparte='Fornecedor',
                                               vencimento=hoje + timedelta(days=3)), usuario)
    corrida('lançar x lançar (mesma duplicata)', duplicado, duplicado, ['ok', 'recusado'])
    por_direcao = lambda _: servicos.lancar(novo(valor=D('78'), documento='NF 778', contraparte='Fornecedor',
                                                 vencimento=hoje + timedelta(days=3)), direcao)
    corrida('lançar x lançar (direção, sem justificativa)', por_direcao, por_direcao, ['ok', 'recusado'])
    print('lançamentos com NF 777:', Movimento.objects.filter(documento='NF 777').count(), '(esperado 1)')
    if Movimento.objects.filter(documento='NF 777').count() != 1:
        falhas.append('contagem NF 777')
finally:
    connection.close()
    shutil.rmtree(pasta, ignore_errors=True)

print('\nTudo certo: cada disputa teve um efeito e uma recusa.' if not falhas else f'\nFALHAS: {falhas}')
sys.exit(1 if falhas else 0)
