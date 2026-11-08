"""F03: nenhuma reserva sem elegíveis; atomicidade e blocos históricos preservados."""
from unittest import mock
from django.db import transaction
from . import servicos
from .models import NumeracaoSemana, Recibo, SequenciaRecibo
from .tests import Base, SEMANA


class ReservaEmissaoTests(Base):
    def setUp(self):
        super().setUp()
        self.publicar()
        self.sequencia = SequenciaRecibo.objects.get(rede=self.rede)
        self.sequencia.modo = SequenciaRecibo.ROTEIRO
        self.sequencia.save()

    def estado(self):
        self.sequencia.refresh_from_db()
        return (self.sequencia.proximo, self.sequencia.history.count(), list(NumeracaoSemana.objects.values()),
                list(Recibo.objects.values('numero', 'dados', 'hash', 'status')))

    def test_sem_entregas_nao_reserva(self):
        antes = self.estado()
        self.assertEqual(servicos.emitir(self.rede, SEMANA, self.adm), ([], []))
        self.assertEqual(self.estado(), antes)

    def test_so_pendentes_nao_reserva(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.sem_nf_de_teste()
        antes = self.estado()
        feitos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual((len(feitos), len(pulados)), (0, 1))
        self.assertEqual(self.estado(), antes)

    def test_selecao_vazia_nao_reserva(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        antes = self.estado()
        self.assertEqual(servicos.emitir(self.rede, SEMANA, self.adm, entregas=[]), ([], []))
        self.assertEqual(self.estado(), antes)

    def test_sucesso_parcial_reserva_roteiro_inteiro_e_repeticao_nao_muda(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.beta, self.m['emei'], {self.alface: '5'})
        from .models import DocumentosSemana
        DocumentosSemana.objects.filter(modalidade=self.m['emei']).update(notas='')
        feitos, pulados = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual((len(feitos), len(pulados)), (1, 1))
        self.assertEqual(NumeracaoSemana.objects.get().quantidade, 4)
        self.assertEqual(self.estado()[0], 6509)
        antes = self.estado()
        feitos, _ = servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(feitos, [])
        self.assertEqual(self.estado(), antes)

    def test_falha_apos_primeiro_recibo_desfaz_tudo(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.gama, self.m['emef'], {self.alface: '5'})
        antes = self.estado()
        save = Recibo.save
        gravados = []

        def falhar(recibo, *args, **kwargs):
            if gravados:
                raise RuntimeError('falha sintética após iniciar gravação')
            save(recibo, *args, **kwargs)
            gravados.append(recibo.pk)

        with mock.patch.object(Recibo, 'save', falhar):
            with self.assertRaisesMessage(RuntimeError, 'falha sintética'):
                servicos.emitir(self.rede, SEMANA, self.adm)
        self.assertEqual(len(gravados), 1)
        self.assertEqual(self.estado(), antes)

    def test_validacao_antes_da_reserva_e_dentro_da_transacao(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        real = servicos.recibos_esperados
        checagens = []

        def revalidar(*args):
            self.assertTrue(transaction.get_connection().in_atomic_block)
            self.assertFalse(NumeracaoSemana.objects.exists())
            checagens.append(True)
            return real(*args)

        with mock.patch.object(servicos, 'recibos_esperados', revalidar):
            self.assertEqual(len(servicos.emitir(self.rede, SEMANA, self.adm)[0]), 1)
        self.assertEqual(checagens, [True])

    def test_variante_longa_sem_aceite_nao_reserva(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        esperado = servicos.recibos_esperados(self.rede, SEMANA)
        esperado['itens'][0]['avisos'] = ['variante longa sintética']
        antes = self.estado()
        with mock.patch.object(servicos, 'recibos_esperados', return_value=esperado):
            self.assertEqual(servicos.emitir(self.rede, SEMANA, self.adm)[0], [])
        self.assertEqual(self.estado(), antes)

    def test_anulacao_e_reemissao_preservam_bloco_e_snapshot(self):
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        [recibo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        snapshot, hash_original = recibo.dados, recibo.hash
        bloco = list(NumeracaoSemana.objects.values())
        servicos.anular(recibo, self.admin, 'Documento fictício substituído no teste')
        [novo], _ = servicos.emitir(self.rede, SEMANA, self.adm)
        recibo.refresh_from_db()
        self.assertEqual((recibo.dados, recibo.hash), (snapshot, hash_original))
        self.assertEqual(list(NumeracaoSemana.objects.values()), bloco)
        self.assertGreater(novo.numero, recibo.numero)
        self.assertEqual(novo.numero, 6509)
