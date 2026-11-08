"""SQLite real descartável: duas conexões de escrita, nunca banco em memória/produção.

Executar somente com COOPEMA_TESTE_CONCORRENCIA=1 e TEST.NAME apontando a arquivo
isolado, por exemplo pelo harness externo rodar_testes.py --arquivo.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from django.db import connection, connections
from django.test import TransactionTestCase
from . import servicos
from .models import NumeracaoSemana, Recibo, Rede, SequenciaRecibo
from .tests import Base, SEMANA


@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA') == '1', 'Requer SQLite em arquivo descartável e conexões separadas.')
class EmissaoConcorrenciaTests(TransactionTestCase):
    serialized_rollback = True
    _equipe = Base._equipe
    nf_de_teste = Base.nf_de_teste
    sem_nf_de_teste = Base.sem_nf_de_teste
    entrega = Base.entrega
    publicar = Base.publicar

    def setUp(self):
        self.assertEqual(connection.vendor, 'sqlite')
        self.assertNotIn('memory', str(connection.settings_dict['NAME']))
        self.assertEqual(connection.cursor().execute('PRAGMA journal_mode').fetchone()[0].lower(), 'wal')
        Base.setUp(self)
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.gama, self.m['emef'], {self.alface: '7'})

    def corrida(self):
        barreira = Barrier(2)
        rede_id, user_id = self.rede.pk, self.adm.pk

        def emitir():
            from django.contrib.auth import get_user_model
            try:
                # Não compartilhar instâncias/cache ou conexão entre as threads.
                rede = Rede.objects.get(pk=rede_id)
                user = get_user_model().objects.get(pk=user_id)
                raw = connection.connection
                barreira.wait(timeout=20)
                feitos, _ = servicos.emitir(rede, SEMANA, user)
                return len(feitos), id(raw)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futuros = [pool.submit(emitir) for _ in range(2)]
            resultados = [f.result(timeout=45) for f in futuros]
        self.assertEqual(len({conn for _, conn in resultados}), 2)
        return sorted(n for n, _ in resultados)

    def test_duas_emissoes_reservam_um_bloco_e_nao_duplicam(self):
        self.assertEqual(self.corrida(), [0, 2])
        self.assertEqual(list(Recibo.objects.order_by('numero').values_list('numero', flat=True)), [6505, 6507])
        self.assertEqual(NumeracaoSemana.objects.count(), 1)
        s = SequenciaRecibo.objects.get(rede=self.rede)
        self.assertEqual(s.proximo, 6509)
        self.assertEqual(s.history.count(), 2)   # criação + uma emissão; repetição não grava

    def test_duas_tentativas_sem_elegiveis_nao_reservam(self):
        self.sem_nf_de_teste()
        self.assertEqual(self.corrida(), [0, 0])
        self.assertFalse(NumeracaoSemana.objects.exists())
        self.assertFalse(Recibo.objects.exists())
        s = SequenciaRecibo.objects.get(rede=self.rede)
        self.assertEqual(s.proximo, 6505)
        self.assertEqual(s.history.count(), 1)

    def test_sequencial_concorrente(self):
        s = SequenciaRecibo.objects.get(rede=self.rede)
        s.modo = SequenciaRecibo.SEQUENCIAL
        s.save()
        self.assertEqual(self.corrida(), [0, 2])
        self.assertEqual(list(Recibo.objects.order_by('numero').values_list('numero', flat=True)), [6505, 6506])
        self.assertFalse(NumeracaoSemana.objects.exists())
        s.refresh_from_db()
        self.assertEqual(s.proximo, 6507)
