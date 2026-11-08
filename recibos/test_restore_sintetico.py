"""Restauração banco/anexo fictícios, distinta da leitura do backup operacional."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import time
from unittest import skipUnless

from django.core.files.base import ContentFile
from django.db import connection
from django.test import TransactionTestCase

from . import servicos
from .models import Importacao, NumeracaoSemana, Recibo, SequenciaRecibo
from .tests import Base, SEMANA


@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA') == '1', 'Requer SQLite sintético em arquivo isolado.')
class RestauracaoSinteticaTests(TransactionTestCase):
    serialized_rollback = True
    _equipe, nf_de_teste = Base._equipe, Base.nf_de_teste
    entrega, publicar = Base.entrega, Base.publicar

    def setUp(self):
        Base.setUp(self)
        self.publicar()

    def test_restauracao_conjunta_com_anulacao_reserva_e_snapshot(self):
        self.assertFalse(connection.in_atomic_block)
        self.assertNotIn('memory', str(connection.settings_dict['NAME']))
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.gama, self.m['emef'], {self.alface: '7'})
        feitos, _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(len(feitos), 2)
        servicos.anular(feitos[0], self.adm, 'Anulação fictícia para ensaio de recuperação')
        self.assertEqual(len(servicos.emitir(self.rede, SEMANA, self.adm)[0]), 1)
        conteudo = b'ANEXO EXCLUSIVAMENTE FICTICIO; SEM VALOR FISCAL\n'
        entrada = Importacao(rede=self.rede, tipo=Importacao.SMED, nome_original='ficticio.txt', criada_por=self.adm,
                             sha256=hashlib.sha256(conteudo).hexdigest())
        entrada.arquivo.save('restore-ficticio.txt', ContentFile(conteudo))
        nome = entrada.arquivo.name
        snapshots = list(Recibo.objects.order_by('numero').values_list('numero', 'dados', 'hash', 'status'))
        blocos = list(NumeracaoSemana.objects.values_list('inicio', 'quantidade', 'posicoes'))
        sequencia = SequenciaRecibo.objects.get(rede=self.rede).proximo
        raiz = Path(os.environ['DJANGO_DB_PATH']).parent.parent
        trabalho = Path(tempfile.mkdtemp(prefix='restore-sintetico-', dir=raiz / 'temp'))
        inicio = time.perf_counter()
        # Sem outro escritor: o teste não inicia threads durante a captura conjunta.
        db = trabalho / 'captura.sqlite3'
        with sqlite3.connect(db) as copia:
            connection.connection.backup(copia)
        banco_gz = trabalho / 'banco.sqlite3.gz'
        banco_gz.write_bytes(gzip.compress(db.read_bytes()))
        midia_tar = trabalho / 'midia.tar.gz'
        with tarfile.open(midia_tar, 'w:gz') as pacote:
            pacote.add(entrada.arquivo.path, arcname=nome)
        manifesto = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (banco_gz, midia_tar)}
        captura = time.perf_counter() - inicio
        restaurado = trabalho / 'novo'
        restaurado.mkdir()
        banco_novo = restaurado / 'banco.sqlite3'
        t = time.perf_counter()
        banco_novo.write_bytes(gzip.decompress(banco_gz.read_bytes()))
        with tarfile.open(midia_tar, 'r:gz') as pacote:
            for membro in pacote:
                self.assertTrue(membro.isfile())
                destino = restaurado / 'midia' / membro.name
                self.assertTrue(destino.resolve().is_relative_to((restaurado / 'midia').resolve()))
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_bytes(pacote.extractfile(membro).read())
        extracao = time.perf_counter() - t
        t = time.perf_counter()
        with sqlite3.connect(banco_novo) as ver:
            ver.execute('PRAGMA query_only=ON')
            self.assertEqual(ver.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(ver.execute('PRAGMA foreign_key_check').fetchall(), [])
            lidos = ver.execute('SELECT numero,dados,hash,status FROM recibos_recibo ORDER BY numero').fetchall()
            for (numero, dados, digest, status), esperado in zip(lidos, snapshots):
                dados = json.loads(dados)
                self.assertEqual((numero, dados, digest, status), esperado)
                self.assertEqual(servicos._hash(dados), digest)
            self.assertEqual(len(lidos), 3)
            self.assertEqual(ver.execute('SELECT proximo FROM recibos_sequenciarecibo WHERE rede_id=?', (self.rede.pk,)).fetchone()[0], sequencia)
            lidos_blocos = ver.execute('SELECT inicio,quantidade,posicoes FROM recibos_numeracaosemana').fetchall()
            self.assertEqual([(i, q, json.loads(p)) for i, q, p in lidos_blocos], blocos)
            ref = ver.execute('SELECT arquivo,sha256 FROM recibos_importacao WHERE id=?', (entrada.pk,)).fetchone()
            self.assertEqual(hashlib.sha256((restaurado / 'midia' / ref[0]).read_bytes()).hexdigest(), ref[1])
        verificacao = time.perf_counter() - t
        self.assertEqual(manifesto, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (banco_gz, midia_tar)})
        self.assertEqual(sequencia, 6510)
        resultado = {'tipo': 'exclusivamente sintético', 'recibos': 3, 'anulados': 1, 'blocos': 1,
                     'snapshots_hashes_referencias_sequencia': 'preservados', 'integridade': 'ok', 'fk_violacoes': 0,
                     'anexos': 1, 'sequencia': sequencia, 'corte': 'escritor único parado entre capturas, manifesto conjunto',
                     'bytes_banco': banco_novo.stat().st_size, 'bytes_anexo': len(conteudo),
                     'segundos': {'captura': captura, 'extracao': extracao, 'verificacao': verificacao},
                     'rpo_rto_operacional': 'não inferir deste ensaio sintético'}
        (raiz / 'evidencias/restore_sintetico.json').write_text(json.dumps(resultado, ensure_ascii=False, indent=2))
