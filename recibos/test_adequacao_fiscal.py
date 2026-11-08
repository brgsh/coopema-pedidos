"""Formato permitido no MOC e caminho real do emissor; resposta apenas fictícia."""
import copy
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from django.conf import settings
from django.test import override_settings
from lxml import etree

from fiscal import nfe, sefaz
from . import smed_servicos
from .fixtures_documentais import EMITENTE_FICTICIO, certificado_ficticio, simular_captura
from .test_documental import ControleDocumentalTests


class AdequacaoFiscalTests(ControleDocumentalTests):
    # Herdar os controles negativos garante que a correção não enfraqueça o bloqueio.
    def resposta_emissor(self, *, assinatura=True, protocolo=None):
        raiz = etree.fromstring(self.nota.xml_autorizado.encode())
        prot = raiz.find('{%s}protNFe' % nfe.NS)
        if protocolo:
            inf = prot.find('{%s}infProt' % nfe.NS)
            inf.find('{%s}nProt' % nfe.NS).text = protocolo
            inf.set('Id', 'ID' + protocolo)
            prot.remove(prot.find('{%s}Signature' % nfe.DS))
            nfe.assinar(prot, certificado_ficticio('AUTORIDADE FICTICIA'), elemento=inf)
        if not assinatura:
            prot.remove(prot.find('{%s}Signature' % nfe.DS))
        # Método de produção persiste exatamente a representação recebida.
        # Não há conectar(), consulta, transmitir() ou transporte externo.
        sefaz._aplicar_protocolo(self.nota, prot)
        self.nota.refresh_from_db()
        if assinatura:
            simular_captura(self.nota)
        return smed_servicos.conferir_documentos(self.doc)[0]

    def test_formato_assinado_admitido_pelo_fluxo_real_do_emissor(self):
        c = self.resposta_emissor()
        self.assertTrue(c['conferida'], c['problemas'])
        self.assertEqual(self.emitir_http().status_code, 302)
        self.assertEqual(self.estado()['recibos'], 1)

    def test_protocolo_legitimo_sem_assinatura_e_pendente_de_procedencia(self):
        c = self.resposta_emissor(assinatura=False)
        raiz = etree.fromstring(self.nota.xml_autorizado.encode())
        self.assertEqual(nfe.validar(raiz, esquema=nfe.ESQUEMAS / 'procNFe_v4.00.xsd'), [])
        self.assertTrue(c['documental']['estrutura'])
        self.assertTrue(c['documental']['correspondencia'])
        self.assertFalse(c['conferida'])
        self.assertIn('mudou após consulta', ' '.join(c['problemas']))
        self.bloqueado('protocolo_admitido_sem_procedencia')

    def test_protocolo_de_17_digitos_admitido_no_schema_e_fluxo(self):
        c = self.resposta_emissor(protocolo='14326000000000001')
        self.assertTrue(c['conferida'], c['problemas'])

    def assinar_por_estabelecimento(self, titular):
        cert = certificado_ficticio(titular)
        raiz = etree.fromstring(self.nota.xml_autorizado.encode())
        nf = raiz.find('{%s}NFe' % nfe.NS)
        nf.remove(nf.find('{%s}Signature' % nfe.DS))
        nfe.assinar(nf, cert)
        self.nota.xml = etree.tostring(nf, encoding='unicode')
        self.nota.xml_autorizado = etree.tostring(raiz, encoding='unicode')
        self.nota.save()
        simular_captura(self.nota)
        confianca = copy.deepcopy(settings.RECIBOS_CERTIFICADOS_CONFIAVEIS)
        confianca['emitentes'][EMITENTE_FICTICIO] = [cert.cert.fingerprint(hashes.SHA256()).hex()]
        return confianca

    def test_mesma_empresa_outro_estabelecimento_com_digest_oficial(self):
        confianca = self.assinar_por_estabelecimento('00000000000272')
        with override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS=confianca):
            c = smed_servicos.conferir_documentos(self.doc)[0]
            self.assertTrue(c['conferida'], c['problemas'])
        # Sem consulta íntegra nenhum certificado embutido aprova a emissão.
        from fiscal.models import CapturaConsulta
        CapturaConsulta.objects.filter(nota=self.nota).delete()
        self.bloqueado('certificado_filial_sem_pin_independente')

    def test_outra_empresa_mesmo_com_pin_nao_pode_assinar(self):
        confianca = self.assinar_por_estabelecimento('99999999000191')
        with override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS=confianca):
            c = smed_servicos.conferir_documentos(self.doc)[0]
            self.assertIn('CNPJ-base', ' '.join(c['problemas']))
            self.bloqueado('outra_empresa')
