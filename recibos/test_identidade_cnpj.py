"""Identificadores e XML são fixtures; não representam prova documental oficial."""
import json
import os
from pathlib import Path
from django.urls import reverse
from fiscal.models import Nota
from . import smed_servicos
from .models import DocumentosSemana, NumeracaoSemana, Recibo, SequenciaRecibo
from .tests import Base, SEMANA

FASE=os.environ.get('COOPEMA_FASE_CNPJ','depois')


class ReproducaoSeparadaTests(Base):
    def setUp(self):
        super().setUp()
        self.publicar()
        self.entrega(self.alfa,self.m['emef'],{self.alface:'5'})
        self.client.force_login(self.adm)
        self.nota=Nota.objects.get(numero=32565541)
        self.comprador=self.rede.comprador
        self.comprador.documento='11111111000191';self.comprador.save()
        self.nota.participante.documento='11111111000191';self.nota.participante.save()
        from .fixtures_documentais import anexar_documento_ficticio
        anexar_documento_ficticio(self, self.nota)
        self.doc=DocumentosSemana.objects.get(rede=self.rede,data=SEMANA,modalidade=self.m['emef'])
        self.doc.fonte='Fonte FICTÍCIA do ensaio';self.doc.save()

    def estado(self):
        s=SequenciaRecibo.objects.get(rede=self.rede)
        return {'recibos':Recibo.objects.count(),'blocos':NumeracaoSemana.objects.count(),
                'proximo':s.proximo,'historico_sequencia':s.history.count()}

    def resultado(self,nome,esperado):
        self.doc.refresh_from_db()
        antes=self.estado()
        c=smed_servicos.conferir_documentos(self.doc)[0]
        self.assertEqual(c['conferida'],esperado)
        r=self.client.post(reverse('recibos_emitir'),{'rede':self.rede.codigo,'data':SEMANA.isoformat()})
        depois=self.estado()
        self.assertEqual(r.status_code,302)
        self.assertEqual(depois['recibos'],1 if esperado else 0)
        self.assertEqual(depois['blocos'],1 if esperado else 0)
        if not esperado:self.assertEqual(antes,depois)
        proof={'cenario':nome,'fase':FASE,'conferida':c['conferida'],'http':r.status_code,'antes':antes,'depois':depois,
               'xml_presente':bool(self.nota.xml_autorizado),'avisos':c.get('avisos',[]),'problemas':c['problemas'],
               'documentacao_verificada':c.get('documentacao_verificada','campo ausente antes do ajuste')}
        root=Path(os.environ.get('DJANGO_DB_PATH')).parent.parent
        (root/'evidencias'/f'{nome}_{FASE}.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2))
        return c

    def test_cnpj_divergente_com_mesmo_vinculo_e_xml_presente(self):
        # Os demais campos exigidos pelo gate anterior permanecem preenchidos.
        self.nota.participante.documento='22222222000191';self.nota.participante.save()
        from .fixtures_documentais import anexar_documento_ficticio
        anexar_documento_ficticio(self, self.nota)
        c=self.resultado('cnpj_divergente_xml_presente',False)
        if FASE!='antes':
            self.assertIn('CNPJ',' '.join(c['problemas']))
            self.assertIn('responsável fiscal',' '.join(c['problemas']))

    def test_xml_ausente_com_cnpj_coincidente(self):
        self.nota.xml_autorizado='';self.nota.xml='';self.nota.protocolo='';self.nota.save()
        c=self.resultado('xml_ausente_cnpj_igual',False)
        if FASE!='antes':self.assertFalse(c['documentacao_verificada'])


class IdentidadeCnpjTests(ReproducaoSeparadaTests):
    def test_equivalencia_apos_normalizacao(self):
        self.comprador.documento='11.111.111/0001-91';self.comprador.save()
        c=self.resultado('cnpj_normalizado',True)
        self.assertTrue(c['cnpj_comparado'])

    def test_identificadores_ausentes_explicam_comparacao_indisponivel(self):
        for lado in ('comprador','participante','ambos'):
            with self.subTest(lado=lado):
                from django.db import transaction
                with transaction.atomic():
                    if lado in ('comprador','ambos'):self.comprador.documento='';self.comprador.save()
                    if lado in ('participante','ambos'):self.nota.participante.documento='';self.nota.participante.save()
                    self.doc.refresh_from_db()
                    c=smed_servicos.conferir_documentos(self.doc)[0]
                    self.assertFalse(c['conferida'])  # Política adotada: sem identificação suficiente, bloquear.
                    self.assertFalse(c['cnpj_comparado'])
                    self.assertIn('CNPJ', ' '.join(c['problemas']))
                    self.assertFalse(c['documentacao_verificada'])
                    transaction.set_rollback(True)

    def test_formato_preenchido_invalido_bloqueia(self):
        from django.db import transaction
        for lado,valor in ((lado,valor) for lado in ('comprador','destinatario')
                           for valor in ('123','ABC','AA11111111000191','１１１１１１１１０００１９１')):
            with self.subTest(lado=lado,formato=valor):
                with transaction.atomic():
                    if lado=='comprador':self.comprador.documento=valor;self.comprador.save()
                    else:self.nota.participante.documento=valor;self.nota.participante.save()
                    self.doc.refresh_from_db()
                    c=smed_servicos.conferir_documentos(self.doc)[0]
                    self.assertFalse(c['conferida'])
                    antes=self.estado()
                    self.client.post(reverse('recibos_emitir'),{'rede':self.rede.codigo,'data':SEMANA.isoformat()})
                    self.assertEqual(self.estado(),antes)
                    transaction.set_rollback(True)

    def test_xml_inconsistente_nao_e_rotulado_como_verificado(self):
        self.nota.xml_autorizado='<xml>FICTÍCIO INCONSISTENTE</xml>';self.nota.save()
        c=self.resultado('xml_inconsistente_nao_homologado',False)
        self.assertEqual(c['escopo'],'cadastral_documental_e_consulta_previa')
        self.assertFalse(c['documentacao_verificada'])

    def test_tela_distingue_cadastro_e_documentacao(self):
        r=self.client.get(reverse('recibos_documentos'),{'data':SEMANA.isoformat()})
        self.assertContains(r,'Consistência cadastral')
        self.assertContains(r,'Situação externa e revogação não consultadas')
        self.assertNotContains(r,'✓ conferida')
