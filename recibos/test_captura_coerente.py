"""Prova do mecanismo com kernel real e SQLite local; nenhum dado operacional."""
import json
import mmap
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest import mock

from deploy.captura_coerente import (MARCA_MIDIA, capturar, restaurar, sha, validar_conjunto)
from deploy.protecao_captura import CapturaRecusada, Protecao


class CapturaKernelTests(unittest.TestCase):
    def test_venv_excluido_mas_codigo_selecionado_protegido(self):
        venv = self.code / '.venv'
        venv.mkdir()
        (venv / 'python').symlink_to('/usr/bin/python3')
        resultado = capturar(self.db, self.media, self.code, self.release, self.contrato, self.backups, prazo=10)
        self.assertTrue(validar_conjunto(resultado['conjunto']))

    def test_symlink_em_ancestral_selecionado_recusado(self):
        (self.code / 'alias').symlink_to(self.code, target_is_directory=True)
        self.release['arquivos'] = {'alias/codigo.py': sha(self.code / 'codigo.py')}
        with self.assertRaises(CapturaRecusada):
            capturar(self.db, self.media, self.code, self.release, self.contrato, self.backups, prazo=10)

    def setUp(self):
        root = Path(os.environ['DJANGO_DB_PATH']).parent
        self.root = Path(tempfile.mkdtemp(prefix='captura-ficticia-', dir=root))
        self.addCleanup(shutil.rmtree, self.root)
        self.media = self.root / 'midia'
        self.code = self.root / 'codigo'
        self.backups = self.root / 'backups'
        for p in (self.media, self.code, self.backups):
            p.mkdir()
        (self.code / 'codigo.py').write_text('# VERSAO EXCLUSIVAMENTE FICTICIA\n')
        self.release = {'alvo': 'ficticio-1', 'arquivos': {'codigo.py': sha(self.code / 'codigo.py')}}
        (self.media / 'anexo.txt').write_bytes(b'ANEXO FICTICIO A\n')
        self.db = self.root / 'base.sqlite3'
        with sqlite3.connect(self.db) as c:
            c.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE django_migrations(app TEXT,name TEXT);
            INSERT INTO django_migrations VALUES ('ficticio','0001');
            CREATE TABLE documento(id INTEGER PRIMARY KEY,arquivo TEXT,valor INTEGER);
            INSERT INTO documento VALUES (1,'anexo.txt',0);
            CREATE TABLE recibos_recibo(rede_id INTEGER,numero INTEGER,dados TEXT,hash TEXT);
            CREATE TABLE recibos_numeracaosemana(rede_id INTEGER,inicio INTEGER,quantidade INTEGER,posicoes TEXT);
            CREATE TABLE recibos_sequenciarecibo(rede_id INTEGER,proximo INTEGER);
            ''')
        self.contrato = {'migracoes': [('ficticio','0001')], 'arquivos': [('documento','arquivo')]}
        self.legado = self.backups / 'db-ANTERIOR.sqlite3.gz'
        self.legado.write_bytes(b'LEGADO FICTICIO PRESERVADO')

    def capturar(self, **kwargs):
        return capturar(self.db, self.media, self.code, self.release, self.contrato, self.backups, **kwargs)

    def sem_publicacao(self):
        self.assertEqual(list(self.backups.glob('conjunto-*')), [])
        self.assertEqual(self.legado.read_bytes(), b'LEGADO FICTICIO PRESERVADO')

    def test_captura_restore_novo_completo_e_hashes(self):
        resultado = self.capturar()
        origem = Path(resultado['conjunto'])
        m = validar_conjunto(origem)
        self.assertEqual(m['release'], self.release)
        self.assertEqual(m['estado']['referencias_unicas'], 1)
        destino = self.root / 'restaurado'
        restaurar(origem, destino)
        self.assertEqual(sha(destino / 'banco.sqlite3'), sha(origem / 'banco.sqlite3'))
        self.assertEqual((destino / 'midia/anexo.txt').read_bytes(), b'ANEXO FICTICIO A\n')
        self.assertEqual(self.legado.read_bytes(), b'LEGADO FICTICIO PRESERVADO')
        with self.assertRaises(CapturaRecusada):
            restaurar(origem, destino)

    def test_varias_redes_normalizam_fronteira_json(self):
        with sqlite3.connect(self.db) as c:
            c.executemany('INSERT INTO recibos_sequenciarecibo VALUES (?,?)', [(2, 1), (10, 2)])
        m = validar_conjunto(self.capturar()['conjunto'])
        self.assertEqual(m['estado']['sequencias'], {'2': 1, '10': 2})

    def test_cli_independente_de_django_mesmo_mecanismo(self):
        import contextlib
        import io
        from deploy.captura_coerente import main
        release = self.root / 'release.json'
        contrato = self.root / 'contrato.json'
        release.write_text(json.dumps(self.release))
        contrato.write_text(json.dumps(self.contrato))
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            main(['capturar', '--banco', str(self.db), '--midia', str(self.media), '--codigo', str(self.code),
                  '--release', str(release), '--contrato', str(contrato), '--destino', str(self.backups)])
        resultado = json.loads(saida.getvalue())
        self.assertTrue(validar_conjunto(resultado['conjunto']))

    def test_sqlite_escritor_sem_lock_cooperativo_e_bloqueado(self):
        estados = []
        def concorrente():
            with sqlite3.connect(self.db, timeout=0.05) as c:
                try:
                    c.execute('UPDATE documento SET valor=1')
                except sqlite3.OperationalError:
                    estados.append('bloqueado')
        def etapa(nome):
            if nome == 'protegido':
                t = Thread(target=concorrente)
                t.start()
                t.join(timeout=2)
                self.assertFalse(t.is_alive())
        resultado = self.capturar(etapa=etapa)
        self.assertEqual(estados, ['bloqueado'])
        with sqlite3.connect(self.db) as c:
            c.execute('UPDATE documento SET valor=2')  # escrita volta após o corte
        with sqlite3.connect(Path(resultado['conjunto']) / 'banco.sqlite3') as c:
            self.assertEqual(c.execute('SELECT valor FROM documento').fetchone()[0], 0)

    def test_escritor_sqlite_preexistente_recusa_captura(self):
        with sqlite3.connect(self.db) as c:
            c.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError):
                self.capturar()
        self.sem_publicacao()

    def test_substituicao_do_arquivo_banco_e_recusada(self):
        def etapa(nome):
            if nome == 'protegido':
                self.db.rename(self.root / 'banco-movido.sqlite3')
                self.db.write_bytes(b'BANCO FICTICIO SUBSTITUTO')
        with self.assertRaises(CapturaRecusada):
            self.capturar(etapa=etapa)
        self.sem_publicacao()

    def test_filesystem_sem_lease_recusa_sem_fallback_cooperativo(self):
        import errno
        import fcntl
        original = fcntl.fcntl
        def recusar(fd, operacao, *args):
            if operacao == fcntl.F_SETLEASE:
                raise OSError(errno.EOPNOTSUPP, 'sem suporte fictício')
            return original(fd, operacao, *args)
        with mock.patch('deploy.protecao_captura.fcntl.fcntl', side_effect=recusar):
            with self.assertRaises(OSError):
                self.capturar()
        self.sem_publicacao()

    def test_nova_escrita_em_anexo_e_impedida_pelo_kernel_e_recusa_backup(self):
        tentativas = []
        def etapa(nome):
            if nome == 'protegido':
                try:
                    fd = os.open(self.media / 'anexo.txt', os.O_WRONLY | os.O_NONBLOCK)
                except BlockingIOError:
                    tentativas.append('recusada_kernel')
                else:
                    os.close(fd)
                    self.fail('escrita atravessou a lease')
        with self.assertRaises(CapturaRecusada):
            self.capturar(etapa=etapa)
        self.assertEqual(tentativas, ['recusada_kernel'])
        self.assertEqual((self.media / 'anexo.txt').read_bytes(), b'ANEXO FICTICIO A\n')
        self.sem_publicacao()

    def test_outro_processo_tambem_nao_atravessa_lease(self):
        def etapa(nome):
            if nome != 'protegido':
                return
            pid = os.fork()
            if pid == 0:
                try:
                    fd = os.open(self.media / 'anexo.txt', os.O_WRONLY | os.O_NONBLOCK)
                except BlockingIOError:
                    os._exit(0)
                except BaseException:
                    os._exit(2)
                else:
                    os.close(fd)
                    os._exit(1)
            _, status = os.waitpid(pid, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        with self.assertRaises(CapturaRecusada):
            self.capturar(etapa=etapa)
        self.sem_publicacao()
        # A limpeza restaurou locks/sinais: a fonte volta a aceitar escrita.
        (self.media / 'anexo.txt').write_bytes(b'FICTICIO DEPOIS DA RECUSA')

    def test_arquivo_ja_aberto_para_escrita_recusa_lease(self):
        with (self.media / 'anexo.txt').open('r+b'):
            with self.assertRaises(BlockingIOError):
                self.capturar()
        self.sem_publicacao()

    def test_mmap_escritor_preexistente_recusa_lease(self):
        with (self.media / 'anexo.txt').open('r+b') as f:
            mapa = mmap.mmap(f.fileno(), 0)
        try:
            with self.assertRaises(BlockingIOError):
                self.capturar()
        finally:
            mapa.close()
        self.sem_publicacao()

    def test_namespace_novo_remocao_e_substituicao_atomica(self):
        for acao in ('novo', 'remover', 'substituir'):
            with self.subTest(acao=acao):
                (self.media / 'anexo.txt').write_bytes(b'ANEXO FICTICIO A\n')
                def etapa(nome):
                    if nome != 'protegido':
                        return
                    if acao == 'novo':
                        (self.media / 'outro.txt').write_text('FICTICIO')
                    elif acao == 'remover':
                        (self.media / 'anexo.txt').unlink()
                    else:
                        p = self.media / 'novo.tmp'
                        p.write_text('FICTICIO ALTERADO')
                        p.replace(self.media / 'anexo.txt')
                with self.assertRaises(CapturaRecusada):
                    self.capturar(etapa=etapa)
                self.sem_publicacao()

    def test_falha_depois_banco_e_antes_publicacao_preserva_anteriores(self):
        for falha in ('banco_copiado', 'antes_publicacao'):
            def etapa(nome):
                if nome == falha:
                    raise OSError('falha fictícia de armazenamento')
            with self.subTest(falha=falha), self.assertRaises(OSError):
                self.capturar(etapa=etapa)
            self.sem_publicacao()

    def test_anexo_referenciado_ausente_recusa_publicacao(self):
        (self.media / 'anexo.txt').unlink()
        with self.assertRaises(CapturaRecusada):
            self.capturar()
        self.sem_publicacao()

    def test_release_ou_migracao_divergente_recusa_publicacao(self):
        self.release['arquivos']['codigo.py'] = '0' * 64
        with self.assertRaises(CapturaRecusada):
            self.capturar()
        self.release['arquivos']['codigo.py'] = sha(self.code / 'codigo.py')
        self.contrato['migracoes'] = [('ficticio', '0002')]
        with self.assertRaises(CapturaRecusada):
            self.capturar()
        self.sem_publicacao()

    def test_midia_ausente_alterada_extra_e_outro_conjunto(self):
        primeiro = Path(self.capturar()['conjunto'])
        (self.media / 'anexo.txt').write_bytes(b'ANEXO FICTICIO B\n')
        segundo = Path(self.capturar()['conjunto'])
        for caso in ('ausente', 'alterada', 'extra', 'outro'):
            with self.subTest(caso=caso):
                copia = self.root / caso
                shutil.copytree(primeiro, copia)
                if caso == 'ausente':
                    (copia / 'midia/anexo.txt').unlink()
                elif caso == 'alterada':
                    (copia / 'midia/anexo.txt').write_text('ADULTERADO FICTICIO')
                elif caso == 'extra':
                    (copia / 'midia/extra.txt').write_text('FICTICIO')
                else:
                    shutil.rmtree(copia / 'midia')
                    shutil.copytree(segundo / 'midia', copia / 'midia')
                with self.assertRaises(CapturaRecusada):
                    restaurar(copia, self.root / ('destino-' + caso))
                self.assertFalse((self.root / ('destino-' + caso)).exists())

    def test_backup_sem_marcador_e_manifesto_adulterado(self):
        original = Path(self.capturar()['conjunto'])
        incompleto = self.root / 'incompleto'
        shutil.copytree(original, incompleto)
        (incompleto / 'COMPLETO.json').unlink()
        with self.assertRaises(CapturaRecusada):
            validar_conjunto(incompleto)
        (original / 'manifesto.json').write_text('{}')
        with self.assertRaises(CapturaRecusada):
            validar_conjunto(original)

    def test_falha_restore_nao_publica_destino(self):
        original = Path(self.capturar()['conjunto'])
        with mock.patch('deploy.captura_coerente.shutil.copytree', side_effect=OSError('falha fictícia')):
            with self.assertRaises(OSError):
                restaurar(original, self.root / 'nao-publicado')
        self.assertFalse((self.root / 'nao-publicado').exists())

    def test_prazo_watch_perdido_e_overflow_recusam(self):
        with self.assertRaises(CapturaRecusada):
            self.capturar(prazo=0)
        with Protecao([self.media, self.code]) as protecao:
            # Evento IN_Q_OVERFLOW enfileirado pelo kernel tem wd=-1, mask=0x4000.
            import struct
            with mock.patch('deploy.protecao_captura.os.read', return_value=struct.pack('iIII', -1, 0x4000, 0, 0)):
                with self.assertRaises(CapturaRecusada):
                    protecao.checar()
        self.sem_publicacao()
