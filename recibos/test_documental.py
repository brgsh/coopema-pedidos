"""Provas fictícias, sem consulta fiscal: validar o controle e o efeito HTTP/numeração."""
import copy
import json
import os
from pathlib import Path

from django.db import transaction
from django.test import override_settings
from django.urls import reverse
from lxml import etree

from fiscal import nfe
from fiscal.models import Nota
from . import servicos, smed_servicos
from .documentos import NS, conferir
from .models import DocumentosSemana, NumeracaoSemana, Recibo, SequenciaRecibo
from .tests import Base, SEMANA


class ControleDocumentalTests(Base):
    def setUp(self):
        super().setUp()
        self.publicar()
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.client.force_login(self.adm)
        self.nota = Nota.objects.get(numero=32565541)
        self.doc = DocumentosSemana.objects.get(rede=self.rede, data=SEMANA, modalidade=self.m['emef'])

    def estado(self):
        s = SequenciaRecibo.objects.get(rede=self.rede)
        return {'recibos': Recibo.objects.count(), 'historico_recibos': Recibo.history.count(),
                'blocos': NumeracaoSemana.objects.count(), 'sequencia': s.proximo, 'historico_sequencia': s.history.count()}

    def emitir_http(self):
        return self.client.post(reverse('recibos_emitir'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat()})

    def xml(self, caminho=None, valor=None, remover=False):
        raiz = etree.fromstring(self.nota.xml_autorizado.encode())
        if caminho:
            el = raiz.find(caminho, NS)
            self.assertIsNotNone(el)
            if remover:
                el.getparent().remove(el)
            else:
                el.text = valor
        self.nota.xml = ''  # Campo opcional: a fonte testada é o processo autorizado completo.
        self.nota.xml_autorizado = etree.tostring(raiz, encoding='unicode')
        self.nota.save()
        return raiz

    def bloqueado(self, rotulo):
        self.doc.refresh_from_db()
        antes = self.estado()
        c = smed_servicos.conferir_documentos(self.doc)[0]
        self.assertFalse(c['conferida'], rotulo)
        self.assertTrue(c['problemas'], rotulo)
        self.assertEqual(self.emitir_http().status_code, 302)
        self.assertEqual(antes, self.estado(), rotulo)
        return {'cenario': rotulo, 'bloqueado': True, 'http': 302, 'numeracao_e_historicos_intactos': True,
                'cadastro_consistente': c['cadastro_consistente'], 'documentacao_verificada': c['documentacao_verificada']}

    def test_documento_valido_e_http_snapshot_com_evidencia(self):
        c = smed_servicos.conferir_documentos(self.doc)[0]
        self.assertTrue(c['cadastro_consistente'])
        self.assertTrue(c['documentacao_verificada'], c['problemas'])
        self.assertTrue(c['conferida'])
        self.assertEqual(c['documental']['situacao_externa'], '100')
        self.assertEqual(self.emitir_http().status_code, 302)
        r = Recibo.objects.get()
        self.assertEqual(r.dados['comprovacao_documental'][0]['xml_sha256'], c['documental']['evidencia']['xml_sha256'])
        self.assertEqual(r.hash, servicos._hash(r.dados))
        self.assertEqual(self.estado(), {'recibos': 1, 'historico_recibos': 1, 'blocos': 1,
                                        'sequencia': 6509, 'historico_sequencia': 2})
        antes = self.estado()
        self.emitir_http()
        self.assertEqual(antes, self.estado())

    def test_matriz_documental_bloqueia_http_sem_consumir_numeros(self):
        casos = [
            ('xml_ausente', 'campo', 'xml_autorizado', ''),
            ('xml_invalido', 'campo', 'xml_autorizado', '<xml>'),
            ('xml_incompativel', 'campo', 'xml_autorizado', '<xml/>'),
            ('chave_ausente', 'campo', 'chave', ''),
            ('protocolo_cadastro_ausente', 'campo', 'protocolo', ''),
            ('protocolo_cadastro_divergente', 'campo', 'protocolo', '143260000000009'),
            ('autorizacao_data_ausente', 'campo', 'autorizada_em', None),
            ('status_interno_divergente', 'campo', 'status', Nota.CANCELADA),
            ('evento_cancelamento', 'campo', 'xml_cancelamento', '<evento/>'),
            ('xml_numero_divergente', 'xml', 'n:NFe/n:infNFe/n:ide/n:nNF', '123'),
            ('xml_serie_divergente', 'xml', 'n:NFe/n:infNFe/n:ide/n:serie', '2'),
            ('xml_ambiente_homologacao', 'xml', 'n:NFe/n:infNFe/n:ide/n:tpAmb', '2'),
            ('protocolo_ambiente_divergente', 'xml', 'n:protNFe/n:infProt/n:tpAmb', '2'),
            ('protocolo_chave_divergente', 'xml', 'n:protNFe/n:infProt/n:chNFe', '1' * 44),
            ('protocolo_negado', 'xml', 'n:protNFe/n:infProt/n:cStat', '110'),
            ('protocolo_resumo_divergente', 'xml', 'n:protNFe/n:infProt/n:digVal', 'AAAAAAAAAAAAAAAAAAAAAAAAAAA='),
            ('emitente_contraditorio', 'xml', 'n:NFe/n:infNFe/n:emit/n:CNPJ', '00000000000272'),
            ('destinatario_contraditorio', 'xml', 'n:NFe/n:infNFe/n:dest/n:CNPJ', '00000000000272'),
            ('valor_contraditorio', 'xml', 'n:NFe/n:infNFe/n:total/n:ICMSTot/n:vNF', '99.00'),
            ('protocolo_ausente', 'remover', 'n:protNFe', None),
            ('protocolo_sem_numero', 'remover', 'n:protNFe/n:infProt/n:nProt', None),
            ('protocolo_sem_assinatura', 'remover', 'n:protNFe/ds:Signature', None),
            ('nf_sem_assinatura', 'remover', 'n:NFe/ds:Signature', None),
            ('identidade_destinatario_ausente', 'remover', 'n:NFe/n:infNFe/n:dest/n:CNPJ', None),
        ]
        provas = []
        for nome, tipo, campo, valor in casos:
            with self.subTest(cenario=nome), transaction.atomic():
                self.nota.refresh_from_db()
                if tipo == 'campo':
                    setattr(self.nota, campo, valor)
                    self.nota.save()
                else:
                    self.xml(campo, valor, remover=tipo == 'remover')
                provas.append(self.bloqueado(nome))
                transaction.set_rollback(True)
        raiz = Path(os.environ['DJANGO_DB_PATH']).parent.parent
        (raiz / 'evidencias/documental_matriz.json').write_text(json.dumps(provas, ensure_ascii=False, indent=2))

    def test_certificados_embutidos_nao_criam_confianca(self):
        from fiscal.models import CapturaConsulta
        CapturaConsulta.objects.filter(nota=self.nota).delete()
        with override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS={}):
            self.bloqueado('sem_confianca_independente')

    def test_certificado_fora_da_validade_na_data_documental(self):
        from datetime import timedelta
        from .fixtures_documentais import anexar_documento_ficticio
        self.nota.emissao -= timedelta(days=500)
        anexar_documento_ficticio(self, self.nota)
        c = smed_servicos.conferir_documentos(self.doc)[0]
        self.assertIn('fora da validade', ' '.join(c['problemas']))
        self.bloqueado('certificado_fora_da_validade')

    def test_limite_de_tamanho_antes_de_parsear(self):
        from .documentos import MAX_XML
        self.nota.xml_autorizado = 'x' * (MAX_XML + 1)
        self.nota.save()
        self.bloqueado('xml_acima_do_limite')

    def test_confianca_so_no_emitente_nao_autoriza_protocolo(self):
        from fiscal.models import CapturaConsulta
        CapturaConsulta.objects.filter(nota=self.nota).delete()
        from .fixtures_documentais import confianca_ficticia
        confianca = confianca_ficticia()
        confianca['protocolos'] = {}
        with override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS=confianca):
            self.bloqueado('autoridade_nao_aprovada')

    def test_digest_e_assinatura_sao_verificados_separadamente(self):
        for caminho in ('n:NFe/ds:Signature/ds:SignedInfo/ds:Reference/ds:DigestValue',
                        'n:NFe/ds:Signature/ds:SignatureValue', 'n:protNFe/ds:Signature/ds:SignatureValue'):
            with self.subTest(caminho=caminho), transaction.atomic():
                self.nota.refresh_from_db()
                self.xml(caminho, 'AAAAAAAAAAAAAAAAAAAAAAAAAAA=')
                self.bloqueado('assinatura_ou_resumo_adulterado')
                transaction.set_rollback(True)

    def test_referencia_externa_e_transformacao_arbitraria_sao_recusadas(self):
        for caso in ('externa', 'transformacao'):
            with self.subTest(caso=caso), transaction.atomic():
                self.nota.refresh_from_db()
                raiz = etree.fromstring(self.nota.xml_autorizado.encode())
                if caso == 'externa':
                    raiz.find('n:NFe/ds:Signature/ds:SignedInfo/ds:Reference', NS).set('URI', 'https://invalid.example/doc')
                else:
                    raiz.find('n:NFe/ds:Signature/ds:SignedInfo/ds:Reference/ds:Transforms/ds:Transform', NS).set('Algorithm', 'urn:transformacao-nao-permitida')
                self.nota.xml = ''
                self.nota.xml_autorizado = etree.tostring(raiz, encoding='unicode')
                self.nota.save()
                self.bloqueado(caso)
                transaction.set_rollback(True)

    def test_dtd_entidades_e_identificadores_duplicados(self):
        for caso in ('dtd', 'duplicado'):
            with self.subTest(caso=caso), transaction.atomic():
                self.nota.refresh_from_db()
                if caso == 'dtd':
                    self.nota.xml_autorizado = '<!DOCTYPE nfeProc [<!ENTITY x SYSTEM "file:///inexistente">]><nfeProc>&x;</nfeProc>'
                else:
                    raiz = etree.fromstring(self.nota.xml_autorizado.encode())
                    raiz.append(copy.deepcopy(raiz.find('n:NFe', NS)))
                    self.nota.xml_autorizado = etree.tostring(raiz, encoding='unicode')
                self.nota.save()
                self.bloqueado(caso)
                transaction.set_rollback(True)

    def test_xml_do_registro_divergente_do_processo(self):
        self.nota.xml = self.nota.xml.replace('EMITENTE FICTICIO', 'EMITENTE ALTERADO')
        self.nota.save()
        self.bloqueado('xml_original_divergente')

    def test_colisoes_bloqueiam_sem_escolher_primeira_nota(self):
        for campo, valor in (('serie', 2), ('ambiente', 2)):
            with self.subTest(campo=campo), transaction.atomic():
                copia = Nota.objects.get(pk=self.nota.pk)
                copia.pk = None
                setattr(copia, campo, valor)
                copia.chave = ''  # Evita colisão da chave para testar a referência só por número.
                copia.save()
                self.bloqueado('colisao_' + campo)
                transaction.set_rollback(True)

    def test_identidade_emitente_ausente_bloqueia(self):
        from assembleias.models import Cooperativa
        Cooperativa.objects.update(cnpj='')
        self.bloqueado('emitente_sem_identificacao')

    def test_conferencia_positiva_nao_e_reutilizada_pela_emissao(self):
        self.assertTrue(smed_servicos.conferir_documentos(self.doc)[0]['conferida'])
        self.nota.xml_autorizado = ''
        self.nota.save()
        self.bloqueado('documento_retirado_apos_conferencia')

    def test_reimpressao_existente_preserva_snapshot_mesmo_apos_documento_pendente(self):
        self.emitir_http()
        recibo = Recibo.objects.get()
        antes = (copy.deepcopy(recibo.dados), recibo.hash, self.estado())
        pdf = servicos.pdf_emitidos([recibo])
        self.nota.xml_autorizado = ''
        self.nota.save()
        with override_settings(RECIBOS_CERTIFICADOS_CONFIAVEIS={}):
            r = self.client.get(reverse('recibos_imprimir'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat(), 'recibo': recibo.pk})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r['Content-Type'], 'application/pdf')
            self.assertEqual(r.content, pdf)
            self.emitir_http()
        recibo.refresh_from_db()
        self.assertEqual((recibo.dados, recibo.hash, self.estado()), antes)

    def test_nova_emissao_apos_anulacao_em_data_antiga_exige_documento(self):
        self.emitir_http()
        recibo = Recibo.objects.get()
        dados, hash_original = copy.deepcopy(recibo.dados), recibo.hash
        servicos.anular(recibo, self.adm, 'Anulação exclusivamente fictícia para testar nova emissão')
        self.nota.xml_autorizado = ''
        self.nota.save()
        self.bloqueado('nova_emissao_data_antiga')
        recibo.refresh_from_db()
        self.assertEqual((recibo.dados, recibo.hash, recibo.status), (dados, hash_original, Recibo.ANULADO))
