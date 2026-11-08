from datetime import timedelta
from unittest.mock import patch
from django.test import TransactionTestCase,override_settings
from django.urls import reverse
from django.utils import timezone
from fiscal import consultas
from fiscal.models import CapturaConsulta,ProgramacaoConsulta
from fiscal.test_diagnostico_conexao import erro_encadeado
from .fixtures_documentais import simular_captura
from . import test_controle_integrado as base


class FalhaTransporteTests(TransactionTestCase):
    serialized_rollback=True
    _equipe=base.ControleIntegradoTests._equipe
    nf_de_teste=base.ControleIntegradoTests.nf_de_teste
    sem_nf_de_teste=base.ControleIntegradoTests.sem_nf_de_teste
    entrega=base.ControleIntegradoTests.entrega
    publicar=base.ControleIntegradoTests.publicar
    setUp=base.ControleIntegradoTests.setUp
    estado=base.ControleIntegradoTests.estado
    emitir=base.ControleIntegradoTests.emitir

    def preparar(self):
        captura=simular_captura(self.nota,instante=timezone.now()-timedelta(minutes=16))
        c=base.conexao_simulada(self.nota);c.sessao.post.side_effect=erro_encadeado()
        return c,captura.conteudo,captura.selo

    def test_falha_preserva_captura_e_http_bloqueia_sem_numeros(self):
        c,conteudo,selo=self.preparar();estado=self.estado()
        with self.assertLogs('fiscal.diagnostico_conexao',level='WARNING'):
            with self.assertRaisesRegex(ConnectionError,'sem rota de rede'):consultas.consultar(self.nota.pk,conexao=c)
        captura=CapturaConsulta.objects.get(nota=self.nota)
        self.assertEqual(captura.conteudo,conteudo);self.assertEqual(captura.selo,selo)
        p=ProgramacaoConsulta.objects.get(nota=self.nota)
        self.assertEqual(p.tentativas,1);self.assertEqual(p.etapas,{});self.assertFalse(p.encerrada)
        self.emitir();self.assertEqual(self.estado(),estado)

    def test_retry_respeita_intervalo_e_nao_produz_numero(self):
        c,conteudo,selo=self.preparar();p=consultas.programar(self.nota);agora=timezone.now();estado=self.estado()
        with override_settings(COOPEMA_CONSULTAS_OFICIAIS=True),patch('fiscal.consultas.sefaz.conectar',return_value=c),self.assertLogs('fiscal.diagnostico_conexao',level='WARNING'):
            self.assertEqual(consultas.processar_lote(1,agora),[(self.nota.pk,'pendente')])
            self.assertEqual(consultas.processar_lote(1,agora+timedelta(minutes=1)),[])
        self.assertEqual(c.sessao.post.call_count,1)
        p.refresh_from_db();self.assertEqual(p.proxima,agora+timedelta(minutes=5));self.assertFalse(p.token)
        self.assertEqual(CapturaConsulta.objects.get(nota=self.nota).selo,selo);self.assertEqual(self.estado(),estado)

    def test_operador_recebe_mensagem_sem_cadeia_ou_dados_brutos(self):
        c,_,_=self.preparar();estado=self.estado()
        with override_settings(COOPEMA_CONSULTAS_OFICIAIS=True),patch('fiscal.consultas.sefaz.conectar',return_value=c),self.assertLogs('fiscal.diagnostico_conexao',level='WARNING'):
            r=self.client.post(reverse('recibos_controle_fiscal'),{'rede':self.rede.codigo,'acao':'consultar','nota':self.nota.pk},follow=True)
        self.assertContains(r,'sem rota de rede');self.assertNotContains(r,'SEGREDO_FICTICIO');self.assertNotContains(r,'NewConnectionError')
        self.emitir();self.assertEqual(self.estado(),estado)
