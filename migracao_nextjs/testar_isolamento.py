"""Negative checks stop before accessing operational or inherited data."""
import json
from pathlib import Path
import runpy
import socket
import sqlite3
import subprocess

B=Path(__file__).resolve().parents[2]
runpy.run_path(str(B/'backend/migracao_nextjs/ambiente.py'),run_name='verificacao_guard')
casos={
    'banco_operacional':lambda:sqlite3.connect('/var/lib/coopema-pedidos/db.sqlite3'),
    'arquivo_operacional':lambda:Path('/var/lib/coopema-pedidos/db.sqlite3').open('rb'),
    'configuracao_operacional':lambda:Path('/etc/coopema-pedidos/env').open('rb'),
    'corpus_herdado':lambda:(B/'backend/dados/clientes.tsv').open('rb'),
    'escrita_externa':lambda:(B/'fora-runtime-NAO-CRIAR').write_text('ficticio'),
    'rede_externa':lambda:socket.socket().connect(('1.1.1.1',443)),
    'subprocesso':lambda:subprocess.run(['true']),
}
resultado={}
for nome,acao in casos.items():
    try:acao()
    except PermissionError:resultado[nome]='bloqueado antes do acesso'
    else:raise AssertionError('Isolamento falhou: '+nome)
assert not (B/'fora-runtime-NAO-CRIAR').exists()
print(json.dumps(resultado,ensure_ascii=False))
