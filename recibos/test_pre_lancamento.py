"""Demonstração e banco exportado só com fixtures; não demonstra elegibilidade real."""
import hashlib,json,os,shutil,sqlite3
from pathlib import Path
from django.conf import settings
from django.test import TransactionTestCase,Client
from django.db import connection
from .test_documental import ControleDocumentalTests
from . import servicos,smed_servicos
from .models import Recibo

class PreLancamentoTests(TransactionTestCase):
    def test_demonstra_emissao_bloqueio_reimpressao_e_exporta_fixture(self):
        h=ControleDocumentalTests();h.client=Client();h.setUp();self.addCleanup(h.doCleanups)
        conf=smed_servicos.conferir_documentos(h.doc)[0]
        self.assertTrue(conf['conferida']);self.assertTrue(conf['cadastro_consistente']);self.assertTrue(conf['documentacao_verificada'])
        self.assertEqual(h.emitir_http().status_code,302)
        recibo=Recibo.objects.get();original=recibo.dados.copy();digest=recibo.hash
        pdf=servicos.pdf_emitidos([recibo]);self.assertTrue(pdf.startswith(b'%PDF'))
        antes=h.estado();h.nota.programa_entrega=None;h.nota.save()
        h.emitir_http();self.assertEqual(h.estado(),antes)
        recibo.refresh_from_db();self.assertEqual(recibo.dados,original);self.assertEqual(recibo.hash,digest)
        self.assertEqual(servicos.pdf_emitidos([recibo]),pdf)
        root=Path(os.environ['DJANGO_DB_PATH']).parent.parent
        fonte=root/'temp/fonte-backup-ficticia';fonte.mkdir(exist_ok=True)
        with sqlite3.connect(fonte/'banco.sqlite3') as dest:connection.connection.backup(dest)
        with sqlite3.connect(fonte/'banco.sqlite3') as dest:dest.execute('PRAGMA journal_mode=WAL')
        shutil.copytree(settings.MEDIA_ROOT,fonte/'midia',dirs_exist_ok=True)
        (root/'evidencias/recibo_pre_lancamento_FICTICIO.pdf').write_bytes(pdf)
        prova={'dados':'EXCLUSIVAMENTE FICTICIOS','rede_semana_comprador_programa_empenho_e_confianca_ficticia':True,
            'resposta_oficial_simulada':True,'prova_elegibilidade_real':False,'recibo_gravado':True,
            'tentativa_pendente_sem_reserva':True,'snapshot_hash_e_reimpressao_preservados':True,
            'pdf_sha256':hashlib.sha256(pdf).hexdigest(),'estado_final':h.estado()}
        (root/'evidencias/demonstracao_pre_lancamento.json').write_text(json.dumps(prova,ensure_ascii=False,indent=2))
