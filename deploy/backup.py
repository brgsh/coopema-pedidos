#!/usr/bin/env python3
"""
Cópia do banco SQLite (e dos arquivos enviados) feita com segurança mesmo com o sistema rodando.
Guarda os últimos 30 dias. Rodado todo dia pelo coopema-backup.timer.

Uso: backup.py <banco.sqlite3> <pasta de destino>
"""

import gzip
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

MANTER = 30

banco, destino = Path(sys.argv[1]), Path(sys.argv[2])
destino.mkdir(parents=True, exist_ok=True)

nome = destino / f'db-{datetime.now():%Y%m%d-%H%M}.sqlite3'
origem = sqlite3.connect(f'file:{banco}?mode=ro', uri=True)
copia = sqlite3.connect(nome)
with copia:
    origem.backup(copia)
origem.close()
copia.close()

with open(nome, 'rb') as entrada, gzip.open(f'{nome}.gz', 'wb') as saida:
    shutil.copyfileobj(entrada, saida)
nome.unlink()

for antigo in sorted(destino.glob('db-*.sqlite3.gz'))[:-MANTER]:
    antigo.unlink()

# Contratos assinados e AFs enviados (pasta "arquivos" ao lado do banco).
arquivos = banco.parent / 'arquivos'
if arquivos.is_dir():
    import tarfile
    with tarfile.open(destino / f'arquivos-{datetime.now():%Y%m%d-%H%M}.tar.gz', 'w:gz') as tar:
        tar.add(arquivos, arcname='arquivos')
    for antigo in sorted(destino.glob('arquivos-*.tar.gz'))[:-MANTER]:
        antigo.unlink()

print(f'Backup salvo em {nome}.gz')
