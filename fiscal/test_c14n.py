"""Vetores conhecidos: valor esperado literal, independente do próprio assinador."""
import base64
import hashlib
import unittest
from lxml import etree
from . import nfe


class CanonicalizacaoTests(unittest.TestCase):
    def test_default_namespace_na_subarvore_nao_e_redefinido(self):
        raiz = etree.fromstring(b'<processo xmlns="urn:ficticio"><nota><info Id="X"><ide><numero>1</numero></ide></info></nota></processo>')
        esperado = b'<info xmlns="urn:ficticio" Id="X"><ide><numero>1</numero></ide></info>'
        self.assertEqual(nfe._c14n(raiz[0][0]), esperado)

    def test_prefixos_em_escopo_e_atributos_ordenados(self):
        raiz = etree.fromstring(b'<raiz xmlns="urn:a" xmlns:b="urn:b"><info z="2" a="1"><b:x/></info></raiz>')
        esperado = b'<info xmlns="urn:a" xmlns:b="urn:b" a="1" z="2"><b:x></b:x></info>'
        self.assertEqual(nfe._c14n(raiz[0]), esperado)

    def test_xml_lang_space_herdados_e_tail_fora_do_documento(self):
        raiz = etree.fromstring(b'<raiz xml:lang="pt" xml:space="preserve"><pai xml:lang="en"><info><x/></info>TAIL</pai></raiz>')
        esperado = b'<info xml:lang="en" xml:space="preserve"><x></x></info>'
        self.assertEqual(nfe._c14n(raiz[0][0]), esperado)

    def test_atributo_xml_proprio_sobrescreve_herdado(self):
        raiz = etree.fromstring(b'<r xml:lang="pt"><info xml:lang="en"/></r>')
        self.assertEqual(nfe._c14n(raiz[0]), b'<info xml:lang="en"></info>')

    def test_comentarios_excluidos_e_texto_escapado(self):
        raiz = etree.fromstring(b'<r><info b="&quot;">a&amp;b<!--IGNORAR--><x/></info></r>')
        self.assertEqual(nfe._c14n(raiz[0]), b'<info b="&quot;">a&amp;b<x></x></info>')

    def test_digest_do_assinador_contra_vetor_independente(self):
        from recibos.fixtures_documentais import certificado_ficticio
        raiz = etree.fromstring(('<NFe xmlns="' + nfe.NS + '"><infNFe Id="NFeX"><ide><nNF>1</nNF></ide></infNFe></NFe>').encode())
        esperado = ('<infNFe xmlns="' + nfe.NS + '" Id="NFeX"><ide><nNF>1</nNF></ide></infNFe>').encode()
        nfe.assinar(raiz, certificado_ficticio('00000000000191'))
        resumo = raiz.findtext('.//{%s}DigestValue' % nfe.DS)
        self.assertEqual(resumo, base64.b64encode(hashlib.sha1(esperado).digest()).decode())
