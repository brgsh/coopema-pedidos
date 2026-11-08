"""Captura/restore versionados; não substitui automaticamente backup.py ou timer.

SQLite WAL local. Publicação atômica apenas de conjuntos íntegros. Sem retenção
destrutiva; backups legados permanecem intocados. Nenhuma integração externa.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time
from uuid import uuid4

from .protecao_captura import CapturaRecusada, Protecao, exigir, relativo

MARCA_MIDIA = '.coopema-conjunto.json'


def bytes_json(dados):
    return json.dumps(dados, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def sha(caminho):
    h = hashlib.sha256()
    with Path(caminho).open('rb') as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b''):
            h.update(bloco)
    return h.hexdigest()


def inventariar(root):
    root = Path(root)
    exigir(root.is_dir() and not root.is_symlink(), 'diretório de mídia ausente/inválido')
    files = {}
    for p in sorted(root.rglob('*')):
        exigir(not p.is_symlink(), 'link em conjunto recusado')
        if p.is_dir():
            continue
        exigir(p.is_file() and p.stat().st_nlink == 1, 'arquivo especial/hardlink recusado')
        nome = p.relative_to(root).as_posix()
        relativo(nome)
        files[nome] = {'bytes': p.stat().st_size, 'sha256': sha(p)}
    return files


def _tabela(nome):
    exigir(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', nome), 'identificador SQL inválido')
    return '"' + nome + '"'


def verificar_banco(banco, midia, contrato):
    """Somente leitura; inventário de FileFields vem do registry Django/migrações.

    Manifesto completo contém fronteiras internas e nomes; deve ser protegido.
    Não é um inventário de eventos externos ainda não persistidos.
    """
    uri = Path(banco).resolve().as_uri() + '?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri, uri=True)) as c:
        c.execute('PRAGMA query_only=ON')
        exigir(c.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integridade SQLite inválida')
        exigir(not c.execute('PRAGMA foreign_key_check').fetchall(), 'chave estrangeira inválida')
        migracoes = sorted(c.execute('SELECT app,name FROM django_migrations').fetchall())
        exigir(migracoes == sorted(map(tuple, contrato['migracoes'])), 'migrações diferentes da versão capturada')
        referencias = set()
        for tabela, coluna in contrato['arquivos']:
            for (nome,) in c.execute(f'SELECT {_tabela(coluna)} FROM {_tabela(tabela)} WHERE {_tabela(coluna)} != ?', ('',)):
                relativo(nome)
                exigir((Path(midia) / nome).is_file(), 'anexo referenciado ausente')
                referencias.add(nome)
        tabelas = [x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        fronteira = {}
        for tabela in tabelas:
            cols = [x[1] for x in c.execute(f'PRAGMA table_info({_tabela(tabela)})')]
            campo = 'history_id' if 'history_id' in cols else 'id' if 'id' in cols else None
            quantidade = c.execute(f'SELECT COUNT(*) FROM {_tabela(tabela)}').fetchone()[0]
            ultimo = c.execute(f'SELECT MAX({_tabela(campo)}) FROM {_tabela(tabela)}').fetchone()[0] if campo else None
            fronteira[tabela] = {'quantidade': quantidade, 'ultimo_id': ultimo}
        ocupados = {}
        exigir(not c.execute('SELECT 1 FROM recibos_recibo GROUP BY rede_id,numero HAVING COUNT(*)>1 LIMIT 1').fetchall(),
                'número de recibo duplicado')
        for rede, numero, dados, digest in c.execute('SELECT rede_id,numero,dados,hash FROM recibos_recibo'):
            objeto = json.loads(dados)
            exigir(numero > 0, 'número de recibo inválido')
            calculado = hashlib.sha256(json.dumps(objeto, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            exigir(digest == calculado, 'snapshot inválido')
            ocupados[rede] = max(ocupados.get(rede, 0), numero)
        intervalos = {}
        for rede, inicio, quantidade, posicoes in c.execute('SELECT rede_id,inicio,quantidade,posicoes FROM recibos_numeracaosemana ORDER BY inicio'):
            pos = list(json.loads(posicoes).values())
            exigir(inicio > 0 and quantidade >= 0 and all(type(p) is int for p in pos)
                    and len(pos) == quantidade and sorted(pos) == list(range(quantidade)), 'posições da reserva inválidas')
            fim = inicio + quantidade - 1
            exigir(all(fim < a or inicio > b for a, b in intervalos.get(rede, [])), 'reservas sobrepostas')
            intervalos.setdefault(rede, []).append((inicio, fim))
            ocupados[rede] = max(ocupados.get(rede, 0), fim)
        sequencias = dict(c.execute('SELECT rede_id,proximo FROM recibos_sequenciarecibo'))
        exigir(all(rede in sequencias and sequencias[rede] > ultimo for rede, ultimo in ocupados.items()),
                'sequência não cobre números usados/reservados')
        return {'migracoes': migracoes, 'referencias_unicas': len(referencias), 'fronteira_tabelas': fronteira,
                'sequencias': {str(k): v for k, v in sequencias.items()},
                'limite_usado_reservado': {str(k): v for k, v in ocupados.items()},
                'eventos_externos': 'não inventariados; reconciliar antes de liberação real'}


def _duravel(root):
    for p in sorted(Path(root).rglob('*')):
        if p.is_file():
            with p.open('rb') as f:
                os.fsync(f.fileno())
    for p in sorted([Path(root), *[p for p in Path(root).rglob('*') if p.is_dir()]], key=lambda p: len(p.parts), reverse=True):
        fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def validar_conjunto(conjunto):
    root = Path(conjunto)
    exigir(root.is_dir() and not root.is_symlink(), 'conjunto inexistente')
    exigir((root / 'COMPLETO.json').is_file(), 'backup incompleto: sem marcador de conclusão')
    selo = json.loads((root / 'COMPLETO.json').read_text())
    manifesto = json.loads((root / 'manifesto.json').read_text())
    exigir(selo['manifesto_sha256'] == sha(root / 'manifesto.json'), 'manifesto alterado')
    exigir(selo['id'] == manifesto['id'], 'identidade do conjunto divergente')
    indice = json.loads((root / 'midia' / MARCA_MIDIA).read_text())
    exigir(indice == {'id': manifesto['id']}, 'mídia pertence a outro conjunto')
    atual = inventariar(root)
    atual.pop('COMPLETO.json', None)
    atual.pop('manifesto.json', None)
    exigir(atual == manifesto['arquivos'], 'arquivos ausentes, extras ou hashes divergentes')
    estado = verificar_banco(root / 'banco.sqlite3', root / 'midia', manifesto['contrato'])
    # JSON converte chaves de rede em strings. Comparação canônica evita tipos distintos.
    exigir(bytes_json(estado) == bytes_json(manifesto['estado']), 'fronteira restaurada diverge do manifesto')
    return manifesto


def capturar(banco, midia, codigo, release, contrato, destino, *, prazo=30, etapa=None):
    """Abre gate de escrita SQLite: é ação operacional quando fonte é operacional.

    etapa é callback de instrumentação/falhas somente do chamador de testes.
    Nenhum marcador booleano substitui a proteção real de kernel/SQLite.
    """
    inicio = time.monotonic()
    banco, midia, codigo, destino = map(lambda p: Path(p).resolve(), (banco, midia, codigo, destino))
    exigir(banco.is_file() and midia.is_dir() and codigo.is_dir(), 'fonte incompleta')
    exigir(not destino.is_relative_to(midia) and not destino.is_relative_to(codigo)
            and not banco.is_relative_to(destino), 'destino deve ser separado das fontes')
    exigir(release.get('alvo') and release.get('arquivos'), 'versão do código não identificada')
    exigir(contrato.get('migracoes') and contrato.get('arquivos'), 'contrato de migrações/anexos obrigatório')
    exigir(not (midia / MARCA_MIDIA).exists(), 'nome reservado existente na mídia original')
    destino.mkdir(parents=True, exist_ok=True, mode=0o700)
    ident = uuid4().hex
    temporario = Path(tempfile.mkdtemp(prefix='.incompleto-', dir=destino))
    final = destino / ('conjunto-' + ident)
    def notificar(nome):
        if etapa:
            etapa(nome)
    try:
        # Código: vigiar os ancestrais exatos do manifesto, sem percorrer venv,
        # estáticos coletados ou dados excluídos do release. Nenhum ancestral
        # selecionado pode ser symlink; todo arquivo selecionado mantém lease.
        diretorios = {codigo}
        for nome in release['arquivos']:
            relativo(nome)
            p = codigo / nome
            while p != codigo:
                exigir(not p.is_symlink(), 'link no caminho do código selecionado')
                p = p.parent
                diretorios.add(p)
        with Protecao([midia], prazo=prazo, diretorios_exatos=diretorios) as prot:
            prot.vigiar_identidade(banco)
            # Abrir RW apenas para o gate SQLite. Não efetua SQL de alteração.
            with closing(sqlite3.connect(banco, timeout=1, isolation_level=None)) as gate:
                exigir(gate.execute('PRAGMA journal_mode').fetchone()[0] == 'wal', 'somente SQLite WAL local homologado')
                gate.execute('BEGIN IMMEDIATE')
                try:
                    corte = datetime.now(timezone.utc).isoformat()
                    lista = sorted(p for p in midia.rglob('*') if p.is_file())
                    exigir(len(lista) <= 10000, 'quantidade de anexos acima do limite')
                    for p in lista:
                        prot.proteger(p)
                    for nome, esperado in sorted(release['arquivos'].items()):
                        relativo(nome)
                        p = codigo / nome
                        prot.proteger(p)
                        exigir(sha(p) == esperado, 'código diverge do release aprovado')
                    prot.checar()
                    notificar('protegido')
                    prot.checar()
                    # Leitura separada: backup() não usa a conexão com transação de escrita.
                    with closing(sqlite3.connect(banco.as_uri() + '?mode=ro', uri=True)) as leitor:
                        with closing(sqlite3.connect(temporario / 'banco.sqlite3')) as copia:
                            leitor.backup(copia, pages=128, progress=lambda *args: prot.checar())
                    notificar('banco_copiado')
                    prot.checar()
                    (temporario / 'midia').mkdir(mode=0o700)
                    for p in lista:
                        saida = temporario / 'midia' / p.relative_to(midia)
                        saida.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        fd = prot.fds[p][0]
                        os.lseek(fd, 0, os.SEEK_SET)
                        with saida.open('xb') as out:
                            while True:
                                prot.checar()
                                dados = os.read(fd, 1024 * 1024)
                                if not dados:
                                    break
                                out.write(dados)
                    prot.checar()
                    exigir(sorted(p for p in midia.rglob('*') if p.is_file()) == lista, 'inventário mudou')
                    (temporario / 'midia' / MARCA_MIDIA).write_bytes(bytes_json({'id': ident}))
                    estado = verificar_banco(temporario / 'banco.sqlite3', temporario / 'midia', contrato)
                    manifesto = {'formato': 1, 'id': ident, 'corte_utc': corte, 'release': release,
                                 'contrato': contrato, 'estado': estado, 'arquivos': inventariar(temporario)}
                    (temporario / 'manifesto.json').write_bytes(bytes_json(manifesto))
                    (temporario / 'COMPLETO.json').write_bytes(bytes_json({'id': ident, 'manifesto_sha256': sha(temporario / 'manifesto.json')}))
                    validar_conjunto(temporario)
                    _duravel(temporario)
                    notificar('antes_publicacao')
                    prot.checar()
                    exigir(not final.exists(), 'conjunto já existe')
                    temporario.rename(final)  # mesmo filesystem: só agora fica visível como concluído
                    fd = os.open(destino, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                finally:
                    gate.execute('ROLLBACK')
        return {'conjunto': str(final), 'id': ident, 'corte_utc': corte, 'manifesto_sha256': sha(final / 'manifesto.json'),
                'segundos': time.monotonic() - inicio}
    except BaseException:
        # Remover só o temporário desta tentativa; nenhum backup anterior é tocado.
        if temporario.exists():
            shutil.rmtree(temporario)
        raise


def restaurar(conjunto, destino):
    """Destino deve ser novo. Nunca inicia aplicação ou altera fonte/produção."""
    inicio = time.monotonic()
    conjunto, destino = Path(conjunto).resolve(), Path(destino).resolve()
    exigir(not destino.exists() and not destino.is_relative_to(conjunto), 'restauração exige destino novo separado')
    manifesto = validar_conjunto(conjunto)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = Path(tempfile.mkdtemp(prefix='.restore-incompleto-', dir=destino.parent))
    try:
        # Verificar a cópia novamente antes de publicar: fonte alterada entre
        # verificação e cópia não é aceita; fontes operacionais ficam protegidas.
        shutil.copytree(conjunto, temporario, dirs_exist_ok=True)
        validar_conjunto(temporario)
        _duravel(temporario)
        temporario.rename(destino)
        return {'id': manifesto['id'], 'segundos': time.monotonic() - inicio, 'destino': str(destino)}
    except BaseException:
        shutil.rmtree(temporario, ignore_errors=True)
        raise


def main(argv=None):
    """Entrada independente de Django, para procedimento manual futuro revisado."""
    import argparse
    parser = argparse.ArgumentParser(description='Captura/restore manual; captura impede escritas temporariamente.')
    sub = parser.add_subparsers(dest='acao', required=True)
    capture = sub.add_parser('capturar')
    for campo in ('banco', 'midia', 'codigo', 'release', 'contrato', 'destino'):
        capture.add_argument('--' + campo, required=True)
    capture.add_argument('--prazo', type=int, default=30)
    restore = sub.add_parser('restaurar')
    restore.add_argument('--conjunto', required=True)
    restore.add_argument('--destino', required=True)
    check = sub.add_parser('verificar')
    check.add_argument('--conjunto', required=True)
    args = parser.parse_args(argv)
    if args.acao == 'capturar':
        resultado = capturar(args.banco, args.midia, args.codigo, json.loads(Path(args.release).read_text()),
                             json.loads(Path(args.contrato).read_text()), args.destino, prazo=args.prazo)
    elif args.acao == 'restaurar':
        resultado = restaurar(args.conjunto, args.destino)
    else:
        m = validar_conjunto(args.conjunto)
        resultado = {'id': m['id'], 'verificado': True, 'corte_utc': m['corte_utc']}
    print(json.dumps(resultado))


if __name__ == '__main__':
    main()
